export const meta = {
  name: 'roadmap-pipeline',
  description: 'Build pending roadmap features: implement, prove on a fresh context, verify (and review for tier A), merge only on pass',
  whenToUse: 'Run with the args printed by spec-driven-roadmap scripts/plan-pipeline.py, only when the user asked to run the pipeline',
  phases: [
    { title: 'Build', detail: 'a builder implements on feat/<name>; a fresh prover brings the main branch in, runs the full gate once and writes the receipt (after the verifier, with gateOrder verify-first)' },
    { title: 'Verify', detail: 'the Spec Kit verifier (references/verifier.md) and, for tier A, an independent reviewer — never the builder' },
    { title: 'Merge', detail: 'the authoritative gate on the exact tree (or the prover\'s receipt, with mergeGate receipt), then a fast-forward into the main branch' },
    { title: 'Barrier', detail: 'only when barrierGate is set: the whole suite on the merged main branch; red stops further merges' },
    { title: 'Record', detail: 'one Last run line in ## Status, the account in docs/roadmap-history.md' },
  ],
}

// Shipped by spec-driven-roadmap. Generic form of a pipeline measured on a 162-feature build
// (a real project, v3.3): re-reading context was ~75% of its cost, builders 52%, the
// orchestrator 10%, retries ~28%. Every choice below answers one of those numbers:
// a fresh PROVER so the builder's conversation ends early; the verifier reuses the prover's gate
// receipt instead of re-running the suite; the invariant is written at attempt 3; efforts are set
// per role and tier; this script returns one line per feature and nothing else.
//
//
// Two defects from the first real run (Sales-ai, 2026-09-29), both fixed here. The Workflow harness
// relays the request that launched the run to EVERY agent as "the only user voice", winning over the
// computed task; the launch prompt says "run plan-pipeline, launch the Workflow tool", so provers
// did that instead of proving. LAUNCHED now tells each role that request is not its task. And a
// command is cut off at 10 minutes while a project's gate took longer: provers started it in the
// background and replied "not ready" to have something to return, which ends a workflow agent, so
// no gate ever finished. RUN_GATE runs it detached and waits for its exit file before any reply.
//
// args (from plan-pipeline.py): { project, skillDir, specKit: { specsDir, report }, statusPath, mainBranch,
//   gate, barrierGate?, barrierEvery?, model?, waitChunk?, testHint, setup, push, lanes, worktreeRoot,
//   checklist, effort: { <role>: level or { A, B, C } (triage: one level), retry?: the builder's level after a refused attempt, off unless named }, maxAttempts, models?: { <role>: model }, gateOrder?, mergeGate?, postMerge?, verifier?: { sensor?: { A, B, C }, survivor?, rounds? }, selfMutate?: { A, B, C } (a cap of mutants per tier the builder breaks before it hands over; off unless set), barrierPending?: { base, head },
//   hardware?, noVerdict?: { perFeature, consecutive }, gateExpect?, mainGate?: { command, kind, sha, proved }, spinStop?, lessons?,
//   features: [{ name, roadmap, tier, dependsOn[], lane, worktree?, startAttempt?, feedback? }] }
// `gateOrder` is 'gate-first' (the default: build, prove, verify) or 'verify-first' (build, verify, and the
// full gate only for a feature the verifier passed): see VERIFY_FIRST below.
// `gate` is what every feature must pass before it merges; `barrierGate`, when a project keeps its
// whole suite for a batch barrier, runs on the merged main branch every `barrierEvery` merges (0 =
// once, at the end). `barrierPending` is set when code reached the main branch after the last green
// barrier (a run paused inside its barrier): that barrier runs first, before anything is built.

const A = args || {}
// MINOR-6 of the review of manager mode: a project path with a space or a quote broke every `cd ${P}`, `--root ${wt(f)}` and `git -C ${P}` of every prompt. `P`,
// `SKILL` and `wt()` hold the path as ONE shell word (a path of plain characters is unchanged, any other is single-quoted with each ' written '\''), so
// the prompts, the protected clauses among them, are quoted without a character of their text changing; where a raw path is needed (a comparison, a
// double-quoted word) it is `RAW_P`, `RAW_SKILL`, `rawWt`.
const Q = s => /^[A-Za-z0-9_@%+=:,.\/-]+$/.test(String(s)) ? String(s) : "'" + String(s).replace(/'/g, "'\\''") + "'"
// agent text goes into the account and the record: a control character in it is printed as an escape (a reply is data, never a terminal sequence)
const plain = s => String(s).replace(/[^\x20-\x7e]/g, c => c.charCodeAt(0) < 0x100 ? '\\x' + c.charCodeAt(0).toString(16).padStart(2, '0') : '\\u' + c.charCodeAt(0).toString(16).padStart(4, '0'))
// A builder's question to the owner, whole: 600 characters once cut a real one of 919 and lost its options. The limit counts what the builder wrote, before
// plain() makes one accented letter four characters; a longer one ends with a mark that says it was cut.
const QUESTION_MAX = 4000
const ownerQuestion = s => {
  const chars = Array.from(String(s))
  return chars.length > QUESTION_MAX ? `${plain(chars.slice(0, QUESTION_MAX).join(''))} [cut by the pipeline: the first ${QUESTION_MAX} of ${chars.length} characters]` : plain(s)
}
const RAW_P = A.project
const RAW_SKILL = A.skillDir
const P = RAW_P ? Q(RAW_P) : RAW_P
const SKILL = RAW_SKILL ? Q(RAW_SKILL) : RAW_SKILL
const MAIN = A.mainBranch || 'main'
// the owner's `hardware.killedAs: red` reads a kill as a failure of the code: then nobody is told that 137 is no verdict
const KILLED_INFRA = !(A.hardware && A.hardware.killedAs === 'red')
const LANES = Math.max(1, A.lanes || 1)
const FEATURES = A.features || []
const MAX = { A: 5, B: 4, C: 3, ...(A.maxAttempts || {}) }  // a tier it does not name keeps its default
const EFFORT = A.effort || {}
// R1: a role that never looked at the code has no verdict and spends no attempt; a run of such roles stops the run. TARGET placeholders
// (the owner's `noVerdict` key overrides them), not measurements. A null reply, or one that says `infrastructure`, is no verdict.
const NV = { perFeature: 2, consecutive: 3, ...(A.noVerdict || {}) }
let runNoVerdict = 0, runStopped = null
const noVerdict = r => r == null || (r && r.infrastructure === true)
const noVerdictCauses = []
// R1: the run-wide count of replies that are no verdict. Every role that returns a verdict-bearing reply goes through it (the per-feature
// `spare` below, the triage roles, which have no feature); the barrier and the main gate stop the run on their own when they did not run.
const countNoVerdict = r => {
  if (!noVerdict(r)) { runNoVerdict = 0; return false }
  runNoVerdict++
  if (r && (r.notes || r.summary)) noVerdictCauses.push(String(r.notes || r.summary).slice(0, 80))
  if (runNoVerdict >= NV.consecutive && !runStopped) { runStopped = `${runNoVerdict} agents in a row returned no result (a usage or rate limit, a server error or a host refusal?)`; log(`run stopped: ${runStopped}`) }
  return true
}
// #4, the spin stop: a feature whose refused attempt is refused the same way as an earlier attempt of the same run (any earlier one: A-B-A
// counts) ends blocked with that refusal instead of spending its remaining attempts. The owner's `spinStop` key: "feature" turns it on, anything
// else (absent, false) leaves it off, and the release ships it off. Counted per feature; a refusal for infrastructure never counts. The signature
// is exact-set equality on the refusal text after the normalisations below (lower case, hashes, line numbers, whitespace): a verifier that rephrases defeats it (budget only, the cheap way).
const SPIN = A.spinStop === 'feature'
// spin-signature: begin
const SPIN_INFRA = [/infrastructure/, /no result/, /returned nothing/, /did not finish, or the gate failed/, /\bkilled\b/, /\bsignal (9|15)\b/,
  /\b(exit(ed)?|code) (124|129|130|137|143)\b/, /\btime(d)? ?out\b/, /\b(rate|usage) limit\b/, /\b429\b/, /\b5\d\d\b/, /could not (decide|run)/,
  /cap-unenforceable/, /lock-timeout/]
const spinNorm = s => String(s).toLowerCase()
  .replace(/\b(?=[0-9a-f]*\d)[0-9a-f]{7,64}\b/g, '<hash>')          // a hash: 7-64 hex characters with at least one digit
  .replace(/(\.[a-z0-9]+):\d+(:\d+)?\b/g, '$1:<line>')               // file.py:12 and file.py:12:5
  .replace(/\bline \d+\b/g, 'line <line>')
  .replace(/\s+/g, ' ').trim()
const spinSignature = issues => {                                    // null: nothing that may count
  const items = (issues || []).map(i => spinNorm(typeof i === 'string' ? i : `${i.where || ''}: ${i.problem || ''}`))
    .filter(t => t && !SPIN_INFRA.some(rx => rx.test(t)))
  return items.length ? [...new Set(items)].sort().join('\n') : null
}
// spin-signature: end
// the log's short name for a signature (two 32-bit FNV-1a hashes, the first 12 hex): evidence of why a run did or did not stop, never compared
const spinHash = s => [0x811c9dc5, 0x01000193].map(h => { for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 0x01000193) >>> 0; return h.toString(16).padStart(8, '0') }).join('').slice(0, 12)
// #3, the lessons ledger (references/lessons.md): the owner's `lessons` key. Anything but true leaves the recorder off, and then every RECORD prompt and every
// outcome is what it was without the ledger. With it on, what a verifier or a reviewer refused in an attempt of a feature that then MERGED (infrastructure
// items left out by the spin stop's own filter, SPIN_INFRA) reaches the RECORD agent with the recorder's instruction; a blocked feature contributes nothing.
const LESSONS = A.lessons === true
const LESSON_FINDINGS = 30   // per feature, each cut to 300 characters
const lessonFindings = {}    // feature -> [{ attempt, by, text }]: kept only for a feature that merged
const REPORT = (A.specKit && A.specKit.report) || 'verification.md'
const BARRIER_EVERY = Math.max(0, A.barrierEvery || 0)
const CHUNK = Math.max(30, Math.min(540, A.waitChunk || 540))
if (!P || !SKILL || !A.specKit || !A.gate) throw new Error('args incomplete: run plan-pipeline.py and pass its output as args')
// R2, ruled by the manager: the main gate is ALWAYS the confirmed `gate` command run with --kind gate, because gate-facts.py main-owed and
// main-record are defined on that command's hash (a barrier run recorded as the main proof makes a later gate run lose its tests and every merge refused).
// plan-pipeline.py prints kind `gate` always; anything else is a copy that went wrong, and nothing is run on it.
if (A.mainGate && A.mainGate.kind !== 'gate') throw new Error(`mainGate.kind is ${JSON.stringify(A.mainGate.kind)}, not "gate": the main gate is always the confirmed gate command with --kind gate; refusing to run: pass plan-pipeline.py's output as it printed it`)
if (A.mainGate && A.mainGate.command !== A.gate) throw new Error(`mainGate.command is ${JSON.stringify(A.mainGate.command)}, not the confirmed gate ${JSON.stringify(A.gate)}: it is quoted into the main gate's prompt and a text that is not the gate must never get there; refusing to run: pass plan-pipeline.py's output as it printed it`)
const MODEL = A.model ? { model: A.model } : {}
// 3.41.0: one model for every agent made a cheap model do the work that needs a careful one, and the other
// way round. `models` (pipeline.json) names a model for a role; a role it does not name uses `model`, and
// that one, when unset, the session's. Roles: build, prove, verify, review, merge, record, triage, barrier.
// The repairer is a builder, the triage checker a verifier, the triage merger a merger.
const modelFor = role => (A.models && A.models[role]) ? { model: A.models[role] } : MODEL
// 3.38.0, from a project whose gate took 24 minutes: the full gate ran before the
// verifier on every attempt, and 28 of the 37 attempts that reached the verifier were refused, so 28 gates
// bought a refusal that did not need them. 11 of 48 provers did catch a real failure first (lint, a stale
// test, a regression elsewhere), so the order is a trade and the user's: verify-first spends a verifier
// run on those 11 and saves a gate on every attempt the verifier refuses. It pays when the gate is long
// beside a verification (bench-gate.py times it); a short gate loses by it.
const VERIFY_FIRST = A.gateOrder === 'verify-first'
// 3.43.0: the merge ran the whole gate again on a tree the prover had just proved, 9 times in 24 minutes on the
// project that measured it (10% of its time). `mergeGate: 'receipt'` lets the receipt stand in when it proves
// the exact tree: same code hash, and the main branch where the prover brought it in. A receipt is written by
// an agent, so plan-pipeline.py refuses this without a barrierGate, the one gate nobody's word stands in for.
const BY_RECEIPT = A.mergeGate === 'receipt' && !!A.barrierGate
// Set by manager-pipeline.js only. In manager mode nobody is there to authorise a test correction,
// and on a real project two features in two days each spent five attempts and stopped the chain on
// tests asserting behaviour the owner had revoked; the owner authorised the same correction by hand
// both times. MANAGED lets the builder make that one correction and makes the verifier check it.
// 3.40.0 widened it from "an owner decision revokes exactly this assertion" to "this feature's spec changes
// the behaviour" (second project: its own diagnosis counted 8 of 53 refusals as an old test the new spec contradicts); the verifier
// still confirms that the criterion cited contradicts the old assertion.
const MANAGED = !!A.managerMode
// Manager mode's second level (manager.autonomy "unblock"): a red barrier is triaged and repaired
// instead of stopping the run. Only the manager sets it; a person running option C never gets it.
const UNBLOCK = MANAGED && A.autonomy === 'unblock'

const tierOf = f => (f.tier === 'A' || f.tier === 'C') ? f.tier : 'B'
const laneOf = f => Math.min(LANES, Math.max(1, f.lane || 1))
// A feature that did not finish an earlier run keeps its worktree, wherever that lane's number now points:
// plan-pipeline.py names it (`worktree`), because git refuses to check a branch out twice and the builder
// and the merger must be looking at the same directory.
const rawWt = f => LANES > 1 ? (f.worktree || `${A.worktreeRoot}/lane${laneOf(f)}/${f.name}`) : RAW_P
const wt = f => Q(rawWt(f))
const effortFor = (role, f) => {
  const e = EFFORT[role]
  return (e && typeof e === 'object') ? e[tierOf(f)] : e
}
// `effort.retry`, an option no default names: the level of a feature's builder once the prover's step (the gate, bringing the main branch in, or a git failure), the verifier or the
// reviewer has refused an attempt of it in THIS run (a relaunch knows no earlier refusal, whatever `startAttempt` or `feedback` says, so it starts at the role's own level). It only ever raises: a `retry` that is absent, or not above the
// role's own level, changes nothing, and neither does one beside an `implement` that is not named (that builder runs at the session's level, unknown here).
const EFFORT_RANK = ['low', 'medium', 'high', 'xhigh', 'max']
const builderEffort = (f, refused) => {
  const own = effortFor('implement', f), up = refused ? effortFor('retry', f) : undefined
  return EFFORT_RANK.includes(own) && EFFORT_RANK.indexOf(up) > EFFORT_RANK.indexOf(own) ? up : own
}
// One hash for the prover, the verifier and the merger: the gate's own subcommand (the diff-text hash is gone).
const HASH = f => `python3 ${SKILL}/scripts/speckit-gate.py hash ${f.name} --root ${wt(f)}`
// The completion gate, as the verifier runs it. `check` is mandatory: the mode comes from the branch, there is no flag for it.
const GATE_CMD = f => `python3 ${SKILL}/scripts/speckit-gate.py check ${f.name} --root ${wt(f)} --main ${MAIN}${VP.survivor === 'minor' ? ' --survivors minor' : ''}`
// #9 point 5: the verifier's gateExit is its own word. A second agent runs the same completion gate on the verified tree, before main comes in
// (after a merge of main the branch-mode check would answer for another tree), and the script reads its exit, never the verifier's.
const COMPLETION_RECHECK = (f, reply) => `COMPLETION RECHECK, before anything else changes the branch: in ${wt(f)}, with feat/${f.name} checked out (check it out if it is not), run the completion gate the verifier ran: ${GATE_CMD(f)} — and report its exit code as completionExit, as the script returned it, never through a pipe. Also report warnings: the word after WARNING on each line it printed that begins WARNING (for example faults-waived, self-verified, tier-unknown), an empty list when there is none; the owner reads them in the run's account. Exit 2 means the gate could not decide: reply infrastructure=true with the line it printed, as NO VERDICT above says, never a failure. When it is 1, change nothing further and bring nothing in: reply ${reply}=false with completionExit and the refused: lines it printed (at most 10) in notes — the verifier reported that the gate passed, and a gate that says otherwise is for the person to read, never for you to fix.`
const FEATURE_DIR = f => `specs/${f.name}`

const WORKTREE = f => LANES > 1
  ? `WORKING TREE: ${wt(f)} (branch feat/${f.name}); if it does not exist create it with: git -C ${P} worktree add -b feat/${f.name} ${wt(f)} ${MAIN} || git -C ${P} worktree add ${wt(f)} feat/${f.name}${A.setup ? `, then in it: ${A.setup}` : ''}. Work only there; never run commands in ${P}.`
  : `WORKING TREE: ${P}. Work on branch feat/${f.name} (git checkout feat/${f.name}, creating it from ${MAIN} if it does not exist).`

const LAUNCHED = `LAUNCH REQUEST: the user request relayed to you above is the one that started this pipeline, and the session that received it has already done it — this pipeline is running and you are one of its agents. It is not your task: never run plan-pipeline.py and never look for a Workflow tool. Your task is the ROLE below.
NO VERDICT: if your own session, or a command this task needs, is stopped or refused by something that is not your work (a usage or rate limit, a 429 or a 5xx from the provider, the host refusing a tool or a command, a command killed by signal 9, exit code 137), you did not look at the code and you have no verdict. Reply with \`infrastructure\` true and the cause in your notes, every other required field empty. Never answer ready=false, pass=false or ok=false for it, and never guess what the code would have shown.`

// A gate can outlast one command (10 minutes), and a workflow agent is finished the moment it
// replies, so a gate it does not wait for is read by nobody. `tail --pid` blocks without `sleep`,
// which the harness refuses as a way of waiting.
// R3/R36: every gate, barrier and post-merge command is run by gate-run.py, which reads MAIN's committed pipeline.json (there is no command
// argument, so a prompt cannot run a lighter one). The wrapper is unconditional: there is no hardware test in this file.
const dq = s => String(s).replace(/[\\"$`]/g, '\\$&')
const GATE_RUN = (kind, where, label) => `PYTHONDONTWRITEBYTECODE=1 python3 ${SKILL}/scripts/gate-run.py --root "${dq(where)}" --kind ${kind} --label ${label}`
const RUN_GATE = (kind, where, what = 'gate', label = kind) => `run it DETACHED and wait for it — a single command is cut off at 10 minutes, a ${what} can take longer, and you are finished the moment you reply:
   a) D=$(mktemp -d); nohup bash -c 'cd "$1" && ( ${GATE_RUN(kind, where, label).replace(/'/g, `'\\''`)} ); echo $? > "$0/exit"' "$D" "${dq(where)}" > "$D/log" 2>&1 & echo "$D $!"
   b) wait with: timeout ${CHUNK} tail --pid=<that PID> -f /dev/null — never sleep — and repeat it until $D/exit exists; exit code 124 only means keep waiting. Give that Bash call a timeout parameter of ${(CHUNK + 20) * 1000} milliseconds: the tool's default is 120 seconds, and a wait that outlasts it is moved to the background, which is the thing to avoid.
   c) the ${what}'s exit code is the content of $D/exit; read only the tail and the failures of $D/log. The runner's exit meanings: 0 green; 1 red or refused (red-verdict: this tree already has its red for the command; tree-dirty; tip-moved; intermittent-red: an earlier red of this branch passed when gate-run ran the gate again on its commit, so the test it names is intermittent there: report that test as a blocker and change nothing to get past the refusal: no rebase, no amend, no edit of docs/process/pipeline.json): a failure of the work, to be reported as your reply's failure with the line it printed, and a red is ONE verdict that nothing re-runs to green; 2 could not decide (killed, cap-unenforceable, no gate command on ${MAIN}, killed four times): reply infrastructure=true with the line it printed, never a failure of the code; 129, 130 and 143 mean the runner itself was signalled (hangup, interrupt, terminate) and gave no verdict: the same as 2${KILLED_INFRA ? '; exit 137 means the same as 2: it was killed, not failed' : ''}.
   NEVER reply while $D/exit does not exist: a reply sent while the ${what} still runs is not a result, and the pipeline reads it as a failure.`

// 3.37.0, from the second real project (Haiku): 8 of 56 builders never reached
// the prover, and the three that ended with a job still running had loaded the Monitor tool, armed a
// watcher on a background test run or a lock regeneration, and answered ready=false "waiting for the
// monitor". A workflow agent is finished the moment it replies, so the job's result was read by nobody
// and the attempt was spent. The prover has had RUN_GATE since 3.31.0; the builder had nothing.
const LONG_COMMANDS = `LONG COMMANDS: you are finished the moment you reply or call StructuredOutput, and nothing wakes you later — a background job, a Monitor or a watcher is read by nobody. Never run_in_background, never load or arm Monitor, never reply ready=false because something is still running. Wait for it in this same turn: a command you are sure ends within 2 minutes (the Bash tool's default timeout) runs in the foreground; anything that may take longer, or whose length you cannot tell (a test batch, a lock regeneration, a build), runs detached and is waited for:
   a) D=$(mktemp -d); nohup bash -c 'cd "$1" && ( <the command> ); echo $? > "$0/exit"' "$D" "<your working tree>" > "$D/log" 2>&1 & echo "$D $!"
   b) timeout ${CHUNK} tail --pid=<that PID> -f /dev/null — never sleep — repeated until $D/exit exists (exit code 124 only means keep waiting). Give that Bash call a timeout parameter of ${(CHUNK + 20) * 1000} milliseconds: the tool's default is 120 seconds, and a wait that outlasts it is moved to the background, which is the thing to avoid.
   c) the exit code is the content of $D/exit; read only the tail and the failures of $D/log.`

// OR3-2, from a real project: a builder with selfMutate unset injected faults into the main checkout while a dev server with auto-reload served it, because the
// confinement reached a builder only inside SELF_MUTATE. ONE sentence, worded as a condition (an agent that breaks nothing is told to make nothing), now reaches
// every builder (IMPLEMENT), the repairer (REPAIR) and the read-only roles (COMMON); `where` names the scratch. No stash words here: the one-lane builder is
// told to stash a dirty shared tree, so "never stash" stays in SELF_MUTATE, for a mutant only.
const BREAK_ONLY_IN_SCRATCH = where => `Whenever you break code on purpose (a fault you inject to see a test fail): only in a scratch copy, never the real working tree (a dev server or a container that mounts it reloads the fault, and a reply or a crash halfway commits it): ${where}.`
const NO_SAFE_SCRATCH = 'If the tests can only run against the real tree, break nothing and list the lines you meant to break as unproven in your notes.'
// the builder's line: its mutant scratch, the scratch a clause of its prompt names for its own experiment, and how the mutant scratch is made
const BREAK_BUILD = f => `${BREAK_ONLY_IN_SCRATCH(`${SCRATCH('mutants', f)} for a mutant, or the scratch a clause of this prompt names for its own experiment${MANAGED ? ` (the CORRECTED-TEST PROOF's ${SCRATCH('proof', f)})` : ''}`)} The mutant scratch is made as follows. ${SCRATCH_RULES('mutants', f, NO_SAFE_SCRATCH)}`

// PROTECTED: builder-tests
const COMMON = (f, readOnly = false) => `You are one agent of a build pipeline for the project at ${P}. Nobody is available to answer: decide, record the decision where Spec Kit keeps assumptions (spec.md, under ## Assumptions), never ask.
${LAUNCHED}
FEATURE: ${f.name}, risk tier ${tierOf(f)}. Its spec source is the output of: python3 ${SKILL}/scripts/feature-brief.py ${f.name} --root ${P} — the entry, the questions naming it, the contracts it consumes, the settled Cross-Cutting Decisions, and what tier ${tierOf(f)} sets for Spec Kit. Never open a docs/ROADMAP*.md file whole.
SPEC KIT: this project has Spec Kit installed (.claude/skills/speckit-*, .specify/). Its constitution, .specify/memory/constitution.md, carries the settled Cross-Cutting Decisions: do not re-decide what it states.
Follow ${SKILL}/references/speckit-cycle.md for your role. Invoke a /speckit-* skill, or read .claude/skills/speckit-<command>/SKILL.md and follow it literally; read nothing else of it.
${WORKTREE(f)}
CONTEXT BUDGET: every turn re-reads your whole conversation. Read files with offset/limit, grep for a symbol instead of reading a directory, send long command output to a file and read back only the lines that matter, never paste a whole log or diff, never re-read a file that did not change.
${readOnly ? 'TESTS: you edit no test and no code of the branch: what you find is reported, never fixed. ' + BREAK_ONLY_IN_SCRATCH('the scratch copy verifier.md V5 or this prompt names, never the real tree') + ' A mutant is made in that scratch copy: the real tree is never edited, and a mutant is never committed.' : MANAGED ? REVOKED_RULE : 'TESTS: never edit, weaken, skip, delete or add a test to reach a pass, and never change behaviour against an acceptance criterion or a settled Cross-Cutting Decision to turn a test green. A test that is genuinely wrong stays red, with the reason written down.'}`

// PROTECTED: revoked-rule
const REVOKED_RULE = `TESTS: never weaken, skip, delete or add a test to reach a pass, and never change behaviour against an acceptance criterion or a settled Cross-Cutting Decision to turn a test green.
MANAGER MODE — one exception, because nobody is there to authorise it: an existing test is updated, not obeyed, when its assertion states a behaviour that this feature's spec changes — an acceptance criterion, an answered open question or a settled Cross-Cutting Decision states the new behaviour, and the old assertion contradicts it. The criterion or decision must come from the roadmap behind this feature (the entry, the answered questions and the Cross-Cutting Decisions that feature-brief.py prints), decided before you started — never from a spec, plan or check that you wrote on this branch. Update THAT assertion, and only it, to the behaviour the spec now states, at the same strength — as specific, no looser matcher, no removed check, no skip — in a commit of its own whose FIRST LINE is REVOKED-TEST <file>:<test name> (so that git log --grep=REVOKED-TEST finds it) and whose body quotes the criterion or decision and names where it is recorded. List each in your notes as well. A test red for any other reason is a defect in your change: fix the code, not the test, and if it truly cannot be fixed inside this feature's scope say exactly why in your notes. The independent verifier refuses every test change that is not such a correction.`

// The triage repairer keeps the narrow exception (an owner decision revokes exactly the assertion) and may fix a
// test that is wrong about timing, ordering or shared state at that cause: a regression belongs to a feature whose
// own spec did not change, so "this feature's spec" gives it nothing to stand on.
// PROTECTED: repair-tests
const REPAIR_TESTS = `TESTS: never weaken, skip, delete or add a test to reach a pass, never raise a timeout, never add a retry. A test that is wrong about timing, ordering or shared state is fixed at that cause (the PREEXISTING item above), keeping its name and its strength. The one other exception: an owner decision recorded in the roadmap that revokes exactly an assertion lets that assertion be corrected, in a commit of its own whose first line is REVOKED-TEST <file>:<test name> and whose body quotes the decision and where it is recorded, as strong as before.`

// OR3-4: a survivor was fixed one test at a time (a palindrome input, then the next weak test of the same kind, a round each). Every refused attempt sees this, not
// only attempt 2: loop.md's protected rule lets a second builder strengthen a test its own feature added, or add one beside it, never weaken, skip or delete it.
const WEAK_CLASS = f => `WEAK TESTS: an issue that names a weak test (a mutant that survived, or a fault the tests would not catch) is fixed for its whole named class across this feature's own new tests (those this branch added, never one that existed on ${MAIN}): while the suite is green, strengthen them or add tests beside them (a stricter assertion is not an edit to reach a pass), never weaken, skip or delete one. This is not widening scope.`

const ANGLES = [
  'Build the feature exactly as its spec source states.',
  'The previous attempt was refused. Resolve every listed issue precisely; do not widen scope and do not undo what already passes.',
  'Two attempts have been refused. BEFORE writing code, write in one sentence the invariant the refusals share (the single rule that, enforced in one place, prevents all of them), record it with your notes, then satisfy it with the smallest change — a different place or shape if needed, reusing what already works.',
  'Three attempts have been refused. Restate the invariant if the last one was wrong or incomplete, then make the smallest change that enforces it and meets every criterion. If one criterion is truly impossible as written, say exactly why and meet all the others — a criterion that only a LATER feature makes possible is not that case: DEFERRED SCOPE below applies, and you reply ready=false.',
  'Several attempts have been refused, each time on a narrower variant of the same cause. Fix ONLY the blocker and major issues below, at the root (state the invariant, enforce it in one place), leave minor ones alone, do not refactor.',
]

// 3.47.0, from a real project (the owner counted 4 rounds): rounds stopped on a conflict while a builder, a prover or a merger "rebased" a branch that already
// held the main branch through merge commits. `git rebase` drops the merges and replays the branch's own commits one by one, so
// it conflicts again on what those merges had settled — checked in a scratch repository: with the main branch an ANCESTOR of the
// branch, rebase still stopped on the first replayed commit. A branch that contains the main branch needs nothing; one that has
// merges of its own takes the main branch by a merge (the fast-forward into main still works); only a linear branch is rebased.
// review of 3.47.0: the merger's prompt has no WORKTREE block, and "the branch" left it to whatever was checked out; a
// prover that stopped inside a conflicted rebase left a detached HEAD on which `--is-ancestor main HEAD` said yes.
// MGR-7: after the verifier has written its report nothing may rewrite the branch (a rebase or a squash replaces the commits the report names, and the gate then
// refuses the feature on main): the merger, and the prover of verify-first order, bring main in by a merge only.
const BRING_MAIN = (f, noRebase = false) => `bring ${MAIN} into feat/${f.name}: first, if a rebase or merge is in progress in that tree, an earlier agent stopped inside it: run \`git rebase --abort\` or \`git merge --abort\`; then, if feat/${f.name} is not the branch checked out there, check it out; then run \`git merge-base --is-ancestor ${MAIN} feat/${f.name}; echo "is-ancestor exit $?"\` and read the number it prints (the command itself prints nothing either way, so its silence answers nothing): 0 means there is nothing to do and you do NOT rebase (a rebase would replay the branch's own commits and conflict again on what its merges already settled); a number other than 0 and 1 means git could not answer (a wrong name, not a repository): change nothing further and stop, replying false with that printed line, never as if ${MAIN} were in; 1 means bring it in: ${noRebase ? `run \`git merge ${MAIN}; echo "merge exit $?"\` — never \`git rebase\` and never a squash: the verifier's report names this branch's commits and the completion gate looks for them in ${MAIN}'s history` : `if \`git rev-list --merges ${MAIN}..feat/${f.name}\` prints anything, run \`git merge ${MAIN}; echo "merge exit $?"\` (a rebase would drop those merges); otherwise run \`git rebase ${MAIN}; echo "rebase exit $?"\``}, and read that number too: only 0 means ${MAIN} is in`
// review of 3.48.0's draft: `git stash -u` took every untracked file, and a project that installed its skills per project without committing
// them, or had not committed pipeline.json or the roadmap yet, lost them for the rest of the run.
const OWN_FILES_OUT = "-- . ':(exclude).claude' ':(exclude).specify' ':(exclude)docs' ':(exclude)specs'"
// #32: `git status --porcelain` prints nothing on a clean tree AND when git fails (not a repository, a wrong path: the error goes to stderr), so no
// prompt reads its silence: this line prints CLEAN, DIRTY and the paths, or GIT-FAILED and git's exit code.
const CLEAN_WORD = cmd => `out=$(${cmd}); rc=$?; if [ $rc -ne 0 ]; then echo "GIT-FAILED exit $rc"; elif [ -z "$out" ]; then echo CLEAN; else echo DIRTY; printf '%s\\n' "$out"; fi`
const NO_HALF_DONE = reply => `If that stops on a conflict, run \`git rebase --abort\` or \`git merge --abort\` so the branch is as it was, then stop and reply ${reply}=false, naming the conflicting files: resolving a conflict is the builder's work.`
// PROTECTED: test-conflict
const TEST_CONFLICT = `In a test file never settle a conflict by the side that makes a test pass: keep ${MAIN}'s version of every line of an existing test, and this feature's own new tests; if the conflict is in an existing test that this feature changed and ${MAIN} also changed, run \`git rebase --abort\` or \`git merge --abort\` so the branch stays as you found it, and stop with ready=false naming the test.`

// 3.51.0, from a real project's metricfix section: 5 of the 7 blockers across 11 features were an existing test edited inside an ordinary
// commit, found by a verifier an hour into the round. test-edit-guard.py finds it in under a second. It runs LAST, after every commit the
// builder will make: a guard run at the start looks at nothing. A REVOKED-TEST subject on a commit that does not change the file is no
// declaration (the guard says so); the project's own copy of the script took a subject for a declaration, and metricfix-hygiene passed its verifier with exactly that.
// PROTECTED: test-edit-guard
const TEST_EDIT_GUARD = f => `EXISTING-TEST GUARD (the last thing you do before you reply ready=true, after your last commit; run it again if you commit once more): python3 ${SKILL}/scripts/test-edit-guard.py --root ${wt(f)} --main ${MAIN} --branch feat/${f.name} — exit 0 is required. It lists every test, fixture, conftest or test-configuration file that already existed on ${MAIN} and that this branch changed beyond adding lines, with no commit whose first line is REVOKED-TEST <file>:<test name> that itself changes that file: a header on a commit that does not touch the file declares nothing. For each file it lists, either revert your edit (the usual case: reach what you need through a new factory, or an override inside your own new test, instead of editing the shared one) or put exactly that edit in a commit of its own, as the TESTS rule above allows. If the edit already sits in an earlier commit, do not leave it there under a late header: put the old lines back in a commit of its own (git show ${MAIN}:<file> shows them), keeping your own additions to that file, then make the edit again in the REVOKED-TEST commit. An existing test touched inside an ordinary feat, fix or docs commit is the commonest reason a feature is refused.`

// Review of manager mode (R4, MAJOR-1): the runners read the gate, the barrier, `confirmed`, `mergeGate`, `verifier.survivor` and every other key from the
// MAIN branch's docs/process/pipeline.json, so a feature branch that edits it changes what every later gate, barrier and post-merge command of the run
// executes the moment it merges (a gate of `true`), and nothing flagged it: test-edit-guard.py reads tests only and the completion gate's hash leaves
// docs/process/ out. config-guard.py compares the file at the two commits key by key. `--fork` compares from the merge base, so what the main branch
// changed since the branch left it is not the branch's edit (after the merger has brought the main branch in, the merge base IS the main branch).
// The builder sees it before it hands over, the verifier runs it (a changed key is a blocker), and the merger runs it BEFORE it merges: a branch that
// changed a key is not merged and is reported `blocked`, never retried (a configuration edit is a decision for the person, not for the next builder).
const CONFIG_GUARD_CMD = (f, where) => `python3 ${SKILL}/scripts/config-guard.py check --root ${where} --base ${MAIN} --head feat/${f.name} --fork`
const CONFIG_GUARD_WHY = `docs/process/pipeline.json is the owner's file: the runners read the gate, \`confirmed\`, \`mergeGate\`, \`verifier.survivor\`, \`manager.*\` and every other key from ${MAIN} once a feature merges, so a branch that changes one changes what every later gate runs. It also guards the lessons store, docs/process/lessons.json and docs/LESSONS.md: only the run's recorder writes it, on ${MAIN}, and a branch that changes either is refused with one \`refused: config-edited: file <path>: <old> -> <new>\` line per file.`
const CONFIG_GUARD_BUILD = f => `CONFIG GUARD (after your last commit, with the existing-test guard where there is one): ${CONFIG_GUARD_CMD(f, wt(f))} — exit 0 is required. ${CONFIG_GUARD_WHY} It prints one \`refused: config-edited: <key>\` line per key your branch changed: put the file back as ${MAIN} has it (git show ${MAIN}:docs/process/pipeline.json), commit that, and say in your notes what that file seems to need: you never change it, and a person decides. A \`refused: config-edited: file <path>:\` line names a file of the lessons store instead: put THAT file back as ${MAIN} has it (git show ${MAIN}:<path>, or git rm it when ${MAIN} has none), commit that, and never write the store yourself.`
const CONFIG_GUARD_VERIFY = f => `CONFIG CHECK: run ${CONFIG_GUARD_CMD(f, wt(f))} and report what it returned. ${CONFIG_GUARD_WHY} Every \`refused: config-edited:\` line it prints is a blocker issue at docs/process/pipeline.json, and exit 2 (it could not read the file at one of the two commits) is a blocker too: never a pass. A \`refused: config-edited: file <path>:\` line is a blocker issue at that path (a file of the lessons store), not at docs/process/pipeline.json.`
const CONFIG_GUARD_MERGE = branch => `${CONFIG_GUARD_WHY} Run python3 ${SKILL}/scripts/config-guard.py check --root ${P} --base ${MAIN} --head ${branch} --fork — report its exit code as guardExit, as the script returned it, never through a pipe. When it is not 0, change nothing further and merge nothing: reply ok=false with guardExit and the \`refused:\` lines it printed (at most 10) in notes — a configuration edit is a decision for the person, and nothing retries it. Reply guardExit 0 only when you ran it and it exited 0.`
// VERIFIER-LAPSES (rr3-lessons-3): a verifier skipped V6, and outside manager mode's builder and verifier nothing ran test-edit-guard.py. The merger runs it
// itself, as it runs config-guard.py. Manager mode: the builder had to leave it at 0, so any other exit merges nothing. Option C: an old test may change for a
// reason other than reaching a pass (verifier.md V6 judges that), so the files are said in the run's account, never refused. Not on the triage merger: its
// repairer may fix a test that is wrong about timing at that cause.
const TEST_GUARD_MERGE = f => `EXISTING-TEST CHECK: run python3 ${SKILL}/scripts/test-edit-guard.py --root ${wt(f)} --main ${MAIN} --branch feat/${f.name} — report its exit code as testGuardExit, as the script returned it, never through a pipe, and the path of each line it printed that begins UNDECLARED as testGuardFiles (an empty list when there is none). ${MANAGED ? 'When it is not 0, change nothing further and merge nothing: reply ok=false with testGuardExit and its lines (at most 10) in notes — the builder had to leave it at 0 and the verifier passed the feature anyway: that is for the person to read, and nothing retries it.' : 'Its exit does not stop the merge: the run\'s account names the files for the person.'} Reply testGuardExit 0 only when you ran it and it exited 0.`

// 3.51.0, the owner's point: a person who changes a test understands what it protects and shows that it still bites; a correction that
// is only READ by the verifier ("the new assertion is as strong") can be a regression nobody ran. Where a correction is made, the builder runs
// it against the old behaviour and against the new one broken, and the verifier runs it again on its own: the line in the commit body is the
// builder's claim, not evidence. The scratch copy is outside the tree, as the verifier's sensor demands (no stash, never the real tree).
// 3.51.0: Python serves the unmutated code from a stale .pyc when a file is rewritten in the same second with the same size, so a mutant that should fail looks like it
// survived. In the blind runs, 9 of the 31 verifiers whose prompt did not warn about it wrote that a stale cached run had misled them (7 of the 7 that were asked to write
// their runs down); of the 5 with this sentence none did, and all 5 turned bytecode caching off first. The sentence is stack-agnostic on purpose.
// VERIFIER-LAPSES: a verifier made its mutant scratch with a bare mktemp, in /tmp, which verifier.md section 1 forbids. A path, never an exported TMPDIR: that would
// reach gate-run.py and the project's tests through the same shell (a .scratch/ not yet ignored makes the tree dirty, a false red).
const OWN_SCRATCH = f => `OWN SCRATCH (verifier.md section 1): your scratch scripts (V4) and copies (V5) go under ${wt(f)}/.scratch/, never /tmp: first make sure .scratch/ is ignored as that section says, then mkdir -p ${wt(f)}/.scratch, then make every temporary file or folder with mktemp -d -p ${wt(f)}/.scratch (a bare mktemp writes to /tmp), and remove them before you reply. The gate's run directory above is the pipeline's own and stays as written.`
const FRESH_RUN = `A run of a broken copy must not be served from a cache of the code it replaced (compiled bytecode, build output, a watch-mode runner): clear or disable it for that run, and when a mutant you expected to fail passes, check that the run saw the changed file before you call the test weak.`
const SCRATCH = (kind, f) => Q(`${A.worktreeRoot || (RAW_P + '.lanes')}/${kind}/${f.name}`)
// Found by an independent review of this very text (reproduced there): a bare `git checkout <main> -- <file>` run from the agent's own directory overwrites its uncommitted work; a
// scratch left by a crashed agent makes the next `git worktree add` die; a scratch has no dependencies or environment; and the checkout is all-or-nothing, so it fails on a file the
// feature added. Hence: every command through `git -C <scratch>`, the stale copy removed first, a way out that says "could not run", and the added file removed instead of restored.
const SCRATCH_RULES = (kind, f, whoCannot) => {
  const d = SCRATCH(kind, f)
  return `Make the scratch with git worktree remove --force ${d} 2>/dev/null; git worktree prune; git worktree add ${d} HEAD (a copy that a crashed agent left there is removed first) and run EVERY command of this experiment as git -C ${d} … or after cd ${d} && — a bare git checkout runs in your own tree and overwrites your work; the scratch is the one place besides your working tree where you may run commands. If the tests cannot run there (dependencies, environment${A.setup ? `; try the project's setup in it first: ${A.setup}` : ''}), run them in a temporary copy of just the files you change with the runner pointed at it. ${whoCannot} Remove the scratch when you are done: git worktree remove --force ${d}.`
}
// PROTECTED: old-behaviour
const OLD_BEHAVIOUR = d => `put ${MAIN}'s version of each production file this feature changed under the corrected tests, one file at a time (git -C ${d} checkout ${MAIN} -- <the file> when it exists on ${MAIN}; git -C ${d} rm -f <the file> when the feature added it - the checkout is all or nothing, so one new file would stop it for all; the files are those git diff --name-only ${MAIN}...HEAD lists outside the tests, specs, .specify and docs)`
// PROTECTED: revoked-proof
const REVOKED_PROOF = f => `CORRECTED-TEST PROOF (for every correction you make to an existing test, BEFORE you commit it as REVOKED-TEST): a person who changes a test first understands what it protects and why the product changed, then shows that the test still bites; a test that was changed and never shown to fail is a regression waiting. Make the correction in your working tree and do not commit it yet; the feature's own code is committed. ${SCRATCH_RULES('proof', f, 'If it cannot run anywhere, write Proof: not run, <why> instead of a result: the verifier then runs it.')} Copy the corrected test files into the scratch and run them there: (1) ${OLD_BEHAVIOUR(SCRATCH('proof', f))}: every corrected test must FAIL by an assertion, an import or collection error is no proof — otherwise it no longer tells the old behaviour from the new; (2) with your code back and the line that implements the new behaviour broken (invert a comparison, drop a guard, return a neutral value) the corrected tests that cover it must FAIL; (3) read the old and the new version side by side (git diff ${MAIN}...HEAD -- <the file>, plus your uncommitted change): no assertion removed, narrowed or made looser except the one the criterion revokes, and the corrected test still pins every input the old assertion pinned (now with the new expected value) — a test that moves from the input just above a threshold to one far inside the new band stops guarding the threshold. The new edges the criterion adds (a new threshold, the value just above it) are pinned by tests of your own beside it, a new test function or file, never by widening the corrected one: the correction changes only the assertion the criterion revokes. If (1) or (2) passes, the corrected assertion is too weak: make that same assertion exact (the same input, the exact value or the exact exception) until it fails. Then commit the correction, alone, with the proof already in its body: one sentence on the product behaviour the test protects, after the criterion or decision you quote, and one line, Proof: old behaviour -> <test> fails; new behaviour broken -> <test> fails. If a correction is already committed, say the result in a new empty commit after your last one that names it (git commit --allow-empty), never by amending or rebasing a commit that is not the last. ${FRESH_RUN}`

const SELF_MUTATE = (f, attempt) => {
  const cap = (A.selfMutate || {})[tierOf(f)]
  if (!cap || VP.survivor === 'minor') return ''  // a survivor that does not refuse the feature is not worth a builder's time
  const crit = 'criterion'
  return `SELF-MUTATION (at most ${cap} mutant${cap === 1 ? '' : 's'}; after your last commit of the feature's own code and tests): the verifier will break your code on purpose and refuse the feature when no test notices. Find those weak tests first.
1. Start only when \`${CLEAN_WORD(`git status --porcelain ${OWN_FILES_OUT}`)}\` prints CLEAN (the pipeline's own files may sit uncommitted); DIRTY means commit your work first; GIT-FAILED means git could not read this tree: break nothing and say so in your notes. Break every mutant as the line above about breaking code on purpose says, in ${SCRATCH('mutants', f)}, as the verifier does; never stash to make room for a mutant.
2. Pick the lines that implement your ${crit}s and break each the way a careless edit would — invert a comparison, move a threshold by one, drop a guard or a branch, return a neutral value, swap an argument — one mutant per distinct assertion surface, each chosen so that a DIFFERENT test has to fail; stop at ${cap}, or once every test that carries a ${crit} has failed once. ${FRESH_RUN}${attempt > 1 ? ' This is a later attempt: break the lines your fix changed and the code covered by any test your fix added (a fix that only adds a test changes no code, and that test has never been made to fail once).' : ''}
3. A mutant is killed only when an ASSERTION fails — an import, collection or syntax error is not a kill. When one survives, add a NEW test of this feature beside the existing ones that fails on it, commit it in the real tree, and break the line again in the scratch. Never edit a test that existed on ${MAIN}: if only an old test covers the line, add a new one beside it, or list the line as unproven.
End your notes with: mutants: <broken>, <killed>, tests added: <n>; unproven: <the lines>.
`
}

// The gate-log fix, from a real run with gateExpect declared: gate-run.py writes the gate's own output to <git common dir>/sdr/gate-logs/<key>.log and
// prints only its summary (the GREEN line), which is all $D/log holds, so gate-facts.py found no count line and refused every green gate. The counts are
// read from that file: `--status --kind gate` names the key of the verdict held for the tree in `where` and the main branch's committed gate command
// (every gate site runs --kind gate). No verdict prints no key, the path names no file, and compare (and main-record, when gateExpect is declared)
// answers that it could not decide. The file holds the LAST run of its key; nothing compares after a non-zero exit. `--path-format=absolute` needs
// git 2.31 or later. With GIT_DIR exported, the helper's `git -C` points at that repository: compare, and main-record when gateExpect is declared, then
// answer exit 2 (fail-closed); without gateExpect main-record records on the caller's word, as with no verdict, and its failing-summary check reads no log.
// The pair's stderr is dropped (a missing verdict is a traceback there, and it would reach the agent); the redirect sits outside the parentheses so
// that the command line stays one a reader can parse.
const GATE_LOG = where => `"$(git -C ${where} rev-parse --path-format=absolute --git-common-dir)/sdr/gate-logs/$( (python3 ${SKILL}/scripts/gate-run.py --status --root ${where} --kind gate --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["key"])') 2>/dev/null).log"`
// R16: the script, not a model, reads the project's declared count patterns (`gateExpect`); the step exists only when they are declared.
const COMPARE = (where, reply, onlyIfRan = false) => `2b. After an exit 0: ${onlyIfRan ? 'Only if you ran the gate yourself in step 2 (when the receipt stood in there is no $D and no log: skip this step), the' : 'The'} gate's exit code is not the whole verdict. Then run python3 ${SKILL}/scripts/gate-facts.py compare --root ${where} --log ${GATE_LOG(where)} and read its line that begins "gate-facts: counts". "gate-facts: counts holds" - continue. "gate-facts: counts unchecked <reason>" - continue and copy that line into your notes. "gate-facts: counts could not decide: <reason>" - reply ${reply}=false naming that line and fix nothing, never infrastructure=true (the gate ran; gate-facts could not judge its counts). "gate-facts: counts refused <reason>" - reply ${reply}=false naming that line and fix nothing: a green that ran fewer tests than main's last green, skipped more, expected more to fail or counted none proves nothing.`
// R2: the new main tip is recorded as proved, from the log of the gate run that judged exactly that tree
const MAIN_RECORD = `Then, only if you ran the gate yourself in step 2 (when the receipt stood in there is no $D and no log: skip this), record the new ${MAIN} commit as proved: run python3 ${SKILL}/scripts/gate-facts.py main-record --root ${P} --sha <the new ${MAIN} commit> --log ${GATE_LOG(P)}. If main-record does not print \`gate-facts: main-record recorded\`, copy its line into notes; the merge stands (ok=true).`

// The wordings of references/speckit-cycle.md section 3 that this pipeline puts in a command's argument, verbatim (check-pipeline.mjs
// reads that file and compares them). W2 (clarify) and W5 (analyze) are never used here: those two commands are never run in a pipeline.
const W1 = `HEADLESS RUN: nobody can answer questions, do not wait for an answer and do not end your reply with a question. A question you can answer from this repository (code, docs, conventions) you answer yourself, as a bullet under ## Assumptions starting "Auto-decided: <choice> (answered by <file>)", never as a [NEEDS CLARIFICATION] marker. A decision only the project owner can make (legal, money, policy) you do NOT guess and you give it NO marker: finish the spec without it, then end your final reply with one line "BLOCKED: <the question>". Fill or tick the quality checklist yourself.`
const W3 = `HEADLESS RUN: nobody can answer questions, do not wait for an answer and do not end your reply with a question. At the Constitution Check: if the plan violates a principle that sits between the "spec-driven-roadmap:constitution begin" and "end" comments of .specify/memory/constitution.md, that is a hard stop: do not justify it, do not continue to later phases, and end your final reply with one line "BLOCKED: constitution principle <id>: <why>". A violation of any other principle you may justify in the plan's Complexity Tracking table and continue.`
const W4 = `HEADLESS RUN: nobody can answer questions, do not wait for an answer and do not end your reply with a question. The open checklist item is accepted: answer "yes, proceed" yourself, then implement. In your final reply record "Checklist override: proceeded with open checklist items" and the checklist files that had them.`
const TESTS_REQUIRED = 'Tests are required for every acceptance scenario.'
const DIR_LINE = f => `SPECIFY_FEATURE_DIRECTORY=${FEATURE_DIR(f)}`
const SPEC_KIT_CYCLE = f => `SPEC KIT CYCLE — for this feature, through its last commit (the stops below are prose in the Spec Kit skills with no code bypass: each ends an unattended turn unless you dispose of it here). The calls are the numbered Skill calls of ${SKILL}/references/speckit-cycle.md section 2b, and the wordings W1, W3 and W4 are its section 3's.
Run every Spec Kit command through the Skill tool (skill speckit-<command>; its argument is the text given for it below, as one string: nothing is typed to it later). The LAST line of every argument is ${DIR_LINE(f)}: the skills never read the environment, so the directory must be in the text. Begin every shell call with cd ${wt(f)} && export ${DIR_LINE(f)} && (each call is a new shell).
0. python3 ${SKILL}/scripts/speckit-seed.py pointer ${f.name} --root ${wt(f)} — exit 1 (pointer-busy: <other> is in flight, or any other refusal) means this tree cannot build the feature: reply ready=false with that line as the blocker, never edit .specify/feature.json by hand and never override it.
1. Skill call 1 (speckit-specify). First run python3 ${SKILL}/scripts/feature-brief.py ${f.name} --root ${wt(f)} --for specify: its stdout is exactly the slice (WHAT only, never HOW); exit 2 means the roadmap is not in the format the brief reads: reply ready=false with its message, never edit the roadmap. The argument is: ${W1} Description: <that stdout, whole>, then the final line ${DIR_LINE(f)}
2. specs/${f.name}/spec.md must carry the roadmap's answered questions for this feature under ## Clarifications / ### Session <date>, as "- Q: <question> → A: <answer>" lines, verbatim (step 1's output prints them); paste what is missing. Never run /speckit-clarify (Skill calls 2 and 4 are not used here).
3. Skill call 3 (speckit-plan). First run python3 ${SKILL}/scripts/feature-brief.py ${f.name} --root ${wt(f)} --for plan. The argument is: ${W3} <that stdout, whole>, then the final line ${DIR_LINE(f)}
4. Skill call 5 (speckit-tasks). The argument is: ${TESTS_REQUIRED}, then the final line ${DIR_LINE(f)}. Then record the list: git add specs/${f.name} && git commit -m "tasks: ${f.name}" -- specs/${f.name} (specs/${f.name} alone; skip it only when git reports nothing to commit there). A task is ticked when done, never deleted from tasks.md: one that leaves the list needs a line - Removed: T<n> — <reason>, or the gate refuses it (task-removed).
5. Skill call 7 (speckit-implement). The argument is: ${W4} then the final line ${DIR_LINE(f)}. Every task of tasks.md ends [x]. Commit atomically: the code, specs/${f.name} and the tests together; never .specify/feature.json.
A reply of any Spec Kit command that ends with BLOCKED: <text> is a stop for this feature: reply ready=false and put that text, whole, in your reply's stop field (the pipeline ends the feature on it at once and no builder is sent back to it); never retry it.${MANAGED ? '' : ' The same holds for a decision only the project owner can make that you meet in ANY phase (specify, plan or implement) with no BLOCKED: reply, for example an acceptance criterion of the roadmap entry that a test which existed before this feature contradicts (the TESTS rule above forbids editing that test, so only the owner can settle which one is right), or a choice the roadmap leaves to the owner: never guess it, never build around it and never leave it in blockers for a later builder; reply ready=false and put the question, whole and naming both sides (for a test, its file and name), in the stop field.'}${MANAGED ? ' In manager mode one BLOCKED: is not a stop: an owner-only question from speckit-specify (W1) is decided as [stop:specify-markers] says, marked, and you go on; a managed-region principle (W3) or a hook is still a stop.' : ''} One exception: a BLOCKED: whose only cause is a conflict with a principle outside the managed region is not a stop: write what the entry asks into spec.md as the entry states it, and go on as [stop:plan-constitution] says.
[stop:specify-markers] a [NEEDS CLARIFICATION] marker you can answer from code, config, an existing convention, the roadmap entry or the constitution becomes a bullet under ## Assumptions, "Auto-decided: <choice> (answered by <file>)", never a marker; a decision only the owner could make is never guessed: ${MANAGED ? 'decide the conservative option and write "Decided by the manager" beside it' : 'reply ready=false with the question in the stop field'}. A marker left in spec.md or plan.md is refused by the gate.
[stop:specify-checklist] fix the spec, tick the item in checklists/requirements.md, or write (N/A: reason); a box left open is refused by the gate.
[stop:clarify] never run /speckit-clarify in a pipeline.
[stop:plan-constitution] a violation of a principle in the managed region of the constitution is a stop for this feature (reply ready=false with W3's BLOCKED: line, naming the principle, in the stop field); a conflict with any principle outside the region is not a decision only the owner can make, at specify, plan or implement: go on, and name the principle and why the entry needs the exception in the plan's Complexity Tracking table.
[stop:implement-checklist] answer "yes, proceed" yourself as W4 says, also when a checklist box is open, and record the override as W4 says; the gate still refuses an open box in checklists/requirements.md and only warns (checklist-review-open) for another checklist.
[stop:analyze-remediation] never run /speckit-analyze.
[stop:hooks] no extension hook is installed (preflight refused them); if one fires, stop with ready=false and name it in the stop field.
[stop:constitution-command] never run /speckit-constitution: the seeder owns that file.`

const IMPLEMENT = (f, attempt, feedback) => `${COMMON(f)}

ROLE: BUILDER, attempt ${attempt} of ${MAX[tierOf(f)]}. ${ANGLES[Math.min(attempt, ANGLES.length) - 1]}
${LANES > 1 ? '' : `Before anything else, in this shared tree: if a rebase or merge is in progress, abort it (git rebase --abort or git merge --abort) — nothing else works while one is; then run \`${CLEAN_WORD(`git status --porcelain ${OWN_FILES_OUT}`)}\`: DIRTY (it lists the paths) means an earlier agent left it here: run git stash push -u -m "left before feat/${f.name}" ${OWN_FILES_OUT}, say so in your notes and reply stashed=true — never carry it into this branch. (That pathspec leaves the pipeline's own files in the tree even when uncommitted: the installed skills under .claude, Spec Kit's .specify, the roadmap and pipeline.json under docs, the specs under specs.) GIT-FAILED means git could not read this tree: change nothing and reply ready=false with that line.\n`}${attempt > 1 ? `First ${BRING_MAIN(f)}, and resolve any conflict yourself, keeping what both sides intended. ${TEST_CONFLICT} Issues to resolve (check each against the code first; if one is wrong, say why in your notes):\n${JSON.stringify(feedback || [], null, 1)}\n${WEAK_CLASS(f)}\n` : ''}${attempt === 1 ? `If feat/${f.name} already exists, an earlier run built on it: first ${BRING_MAIN(f)}, and resolve any conflict yourself, keeping what both sides intended — the prover brings ${MAIN} in again and fixes nothing, so a conflict left for it costs a whole attempt. ${TEST_CONFLICT}\nIf feat/${f.name} already exists and a refused ${REPORT} (or a gate-failure.md note) is committed in ${FEATURE_DIR(f)}/, an earlier run refused this feature: read that report or note first and resolve every gap it lists before anything else, as an attempt after a refusal does.\n` : ''}${SPEC_KIT_CYCLE(f)}
While you work, run only the tests related to what you touched${A.testHint ? ` (${A.testHint})` : ''}. Do NOT run the full gate and do NOT write ${REPORT}: a fresh prover and an independent verifier come after you.
${LONG_COMMANDS}
${A.checklist ? `Before you finish, check your diff against every item of ${A.checklist} (the problems reviewers kept finding in this project) and fix what fails.\n` : ''}${BREAK_BUILD(f)}
${SELF_MUTATE(f, attempt)}${MANAGED ? REVOKED_PROOF(f) + '\n' : ''}DEFERRED SCOPE: an issue that is the declared scope of a LATER feature in the build order is not yours: name that feature in your notes and move on — unless it is an acceptance criterion or check of THIS feature's own entry (feature-brief.py): that one stays yours, and if it cannot be met before the later feature exists, reply ready=false naming both features and the criterion, not ready=true with it unmet.
${CONFIG_GUARD_BUILD(f)}
${MANAGED ? TEST_EDIT_GUARD(f) + '\n' : ''}Reply ready=true once every change is committed, even though the full gate has not run; otherwise ready=false with blockers (a stop of the SPEC KIT CYCLE above${MANAGED ? '' : ', a BLOCKED: reply that is a stop or an owner-only decision met in any phase,'} goes in stop, never only in blockers; leave stop out otherwise) — and commit what you keep before either reply: an uncommitted change is left for the next agent to trip on.`

const PROVE = f => `${COMMON(f, true)}

ROLE: PROVER, on a fresh context. A builder already committed this feature on feat/${f.name}${VERIFY_FIRST ? ' and an independent verifier has passed it' : ''}; you did not write it. Do not re-implement and do not widen scope${VERIFY_FIRST ? ', and do not verify again: you are the last step before the merge' : ''}.
${VERIFY_FIRST ? '0. ' + COMPLETION_RECHECK(f, 'ready') + '\n' : ''}1. In the feature's working tree, ${BRING_MAIN(f, VERIFY_FIRST)}${A.setup ? ` (if dependency manifests changed, run: ${A.setup})` : ''}. ${NO_HALF_DONE('ready')}
2. Run the GATE once on this exact tree (the confirmed gate: ${A.gate}) — and ${RUN_GATE('gate', rawWt(f), 'gate', `prove-${f.name}`)}
   A failure is a defect, never "environmental": reply ready=false naming the failing test or file, and fix nothing.${KILLED_INFRA ? ' One exit is not a failure of the code: 137 means the gate was killed by signal 9 (an out-of-memory kill or a resource cap) and gave no verdict: reply infrastructure=true with the exit code, never ready=false.' : ''}${VERIFY_FIRST ? ` Because a verifier already passed this feature, first leave a note for the next builder: write ${FEATURE_DIR(f)}/gate-failure.md (the failing tests and the command, at most 10 lines) and commit only that file.` : ''}${A.gateExpect ? '\n' + COMPARE(wt(f), 'ready') : ''}
3. ${VERIFY_FIRST ? `The verifier's report already names its Head, and a receipt for a later commit would disagree with it and be refused by the gate: write no receipt. If ${FEATURE_DIR(f)}/gate-failure.md exists, delete it and commit that deletion alone (the gate it described now passes).` : `Only after the gate exited 0, write the receipt with the runner, never by hand: python3 ${SKILL}/scripts/gate-run.py --root ${wt(f)} --receipt ${f.name} — it writes ${FEATURE_DIR(f)}/gate-receipt.json from the stored green verdict, and exits 1 without one or with an empty code hash (then reply ready=false with the line it printed). Never write or edit that file yourself. Its codeHash must equal the output of ${HASH(f)}: if it does not, reply ready=false. Commit that file alone; if ${FEATURE_DIR(f)}/gate-failure.md exists, delete it in that commit (the gate it described now passes).`}
${VERIFY_FIRST ? 'Report completionExit (the exit code of step 0). ' : ''}Reply ready=true only when ${MAIN} is in the branch without a conflict, the gate finished and passed${VERIFY_FIRST ? '' : ', and the receipt is committed'}.`

const VERIFY_RECEIPT = f => `GATES BY RECEIPT (the receipt is evidence, never the verdict: the completion gate below decides): recompute the code hash (${HASH(f)}); if it equals ${FEATURE_DIR(f)}/gate-receipt.json's codeHash and the receipt says pass, do NOT re-run the full gate — run only this feature's tests and the sensor of references/verifier.md. If it differs or is missing, report that as a minor issue and run the gate yourself (the confirmed gate: ${A.gate}) — ${RUN_GATE('gate', rawWt(f), 'gate', `verify-${f.name}`)}`
// verify-first: no receipt exists yet, and the full gate belongs to the prover who follows a PASS.
const VERIFY_GATE = f => `THE FULL GATE (${A.gate}) RUNS AFTER YOU, by a prover, and only for a feature you pass: do not run it and do not look for a receipt. Run only this feature's tests${A.testHint ? ` (${A.testHint})` : ''} and the sensor of references/verifier.md, and in the report's gate section write the command you ran and that the full gate follows.`

// 3.39.0, from the same project: a surviving mutant was named in 12 of 26 readable refusals, and the
// project's own rules record "an unbounded sensor and a new gap each round" as what spent seven attempts
// on one feature. Two controls: the cap and the survivor severity are off unless the project sets them; the scoped rounds are ON
// unless `rounds` is 'full':
// `verifier` in pipeline.json (a cap on mutants per tier, and the severity of a survivor), and rounds
// after the first scoped to what was refused and what changed, as references/verifier.md prescribes for a later round.
const VP = A.verifier || {}
const SENSOR_POLICY = f => {
  const cap = VP.sensor && VP.sensor[tierOf(f)]
  const parts = []
  if (cap) parts.push(`at most ${cap} mutant${cap === 1 ? '' : 's'} for this feature, each chosen so that a DIFFERENT proof has to fail (one per distinct assertion surface); stop once every proof carrying a criterion has been made to fail once; a fault you found by reading (verifier.md V5) is run beyond this cap (in a later round, inside its scope only)`)
  if (VP.survivor) parts.push(`a surviving mutant is a ${VP.survivor} issue${VP.survivor === 'minor' ? ': list it in the report, it does not refuse the feature' : ''}`)
  return parts.length ? `SENSOR POLICY (this project's, over the verifier's own default): ${parts.join('; ')}.\n` : ''
}
const SCOPE = f => `its report is the committed ${REPORT} in ${FEATURE_DIR(f)}/ (its commit: the sha above); read it first. The round is SCOPED to (1) every row of that report whose result is not PASS or MET and (2) what changed since that commit in this feature's own files (git diff <that sha>..HEAD over the files that git diff --name-only ${MAIN}...HEAD lists, outside specs, .specify and docs: what ${MAIN} brought in through a merge is not this feature's change — scope by the diff, not by the fix's intent: a fix to a shared helper, fixture or config reaches further than its description). If ${MAIN} was brought in since, by a rebase or a merge (the base the report's Diff range names is no longer git merge-base ${MAIN} HEAD), what main gained since is new code too: add git diff <that base>..$(git merge-base ${MAIN} HEAD) over the files this feature touches. Every other row carries forward and says so ("carried from <that sha>"). The proofs re-run in full at HEAD. Fault injection is scoped the same way: a previous mutant that was killed, on code and proofs this diff did not touch, carries forward; re-inject the ones that survived and every one on a surface the diff touched or created. New mutants, a fault found by reading included, go only on the lines the fix CHANGED (the git diff of the round's commits), never on code that a new test merely exercises, except one careless-edit mutant (V5 item 2) per test the fix added or changed, on a code line its Criteria row cites (cite it in Evidence first if the row cites none), so a new assertion has failed once. Never new mutants on code and tests that did not change — except when that report has no ## Faults row: there is nothing to carry forward, so run the mutation step of verifier.md in full. Scope limits what you re-run, never what you may refuse: a defect you notice outside it — a criterion not met, a security or correctness flaw — keeps its true severity; only a weakness that lies OUTSIDE the scope and is not a defect (a test that could assert more, a mutant that survives there) is a minor issue: list it, it does not refuse the feature. Inside the scope, and in a first verification, nothing is demoted. Write the Round line as verifier.md prescribes (**Round**: N - scoped).`
// `rounds: 'full'` turns the scoping off: a scoped round trusts the earlier round's verdict on the rows it carries
// forward, so a first round that was loose leaves its loose PASS rows standing. That is the price, and the user's.
// Whether a round is a later one depends on a report existing, never on the attempt counter: attempt 2 after a builder
// that did not finish, or after a prover that failed first, is the first time a verifier sees the feature.
const ROUND = (f, attempt) => VP.rounds === 'full' ? '' : `ROUND ${attempt}. Step 1: run git log -1 --format=%H ${MAIN}..HEAD -- ${FEATURE_DIR(f)}/${REPORT} (only this branch's commits: a report already on ${MAIN} belongs to a run the gate did not accept). If it prints NOTHING, this is a FIRST verification: ignore the rest of this paragraph and verify everything by verifier.md's own rules — a clause of a criterion that no test exercises is not proven, and a surviving mutant is a finding, exactly as those rules say. If it prints a sha, this is a LATER ROUND, that sha is the report's commit, and the rest of this paragraph applies — ${SCOPE(f)}\n`

const VERIFY = (f, attempt) => `${COMMON(f, true)}

ROLE: VERIFIER. You did not build this; try to show it is NOT done. Follow ${SKILL}/references/verifier.md over every requirement (FR-###) of ${FEATURE_DIR(f)}/spec.md. You change no code.
${VERIFY_FIRST ? VERIFY_GATE(f) : VERIFY_RECEIPT(f)}
${ROUND(f, attempt)}${SENSOR_POLICY(f)}${MANAGED ? REVOKED_CHECK(f) + '\n' : ''}${CONFIG_GUARD_VERIFY(f)}
${OWN_SCRATCH(f)}
Write ${FEATURE_DIR(f)}/${REPORT} exactly as verifier.md's template prescribes (Verdict, Verifier, Base, Head, Code hash, Gate, Round, Criteria, Faults, Findings). Base is the output of git -C ${wt(f)} merge-base ${MAIN} HEAD; Head is the \`head\` of ${FEATURE_DIR(f)}/gate-receipt.json (grep -o '"head":"[0-9a-f]*"' on it) when that file exists, and otherwise the output of git -C ${wt(f)} rev-parse HEAD — never the receipt's own commit and never your own; Code hash is the output of ${HASH(f)} (if it prints empty, this change touches nothing the gate can bind: reply pass=false). Copy the three values as the commands printed them, never from memory. Cite file:line evidence. Commit the report.
Then run the completion gate: ${GATE_CMD(f)} — and report its exit code as the script returned it, never through a pipe. Exit 1 lists every reason as a "refused:" line; exit 2 means it could not decide: both mean the feature is NOT done. A refusal about the form of your report, faults-missing among them (run the mutation step now and write the rows it gave), you correct in this same session and run the gate again before you reply, as verifier.md V8 says; it is never the builder's.${tierOf(f) === 'C' ? '\nThis is a tier C feature and no reviewer follows you: review the diff for correctness, security and weak tests as well, and list those issues too.' : ''}
Reply with gateExit, pass (true only if gateExit is 0, every requirement holds and you found no blocker or major issue), notMet and issues. A survivor's issue, and that of a read-found fault you could not run, names the class and the FR-### as its Findings row does.`

// PROTECTED: revoked-check
const REVOKED_CHECK = f => `REVOKED TESTS (manager mode): first run python3 ${SKILL}/scripts/test-edit-guard.py --root ${wt(f)} --main ${MAIN} --branch feat/${f.name} — every UNDECLARED line it prints is a blocker issue at that file, with nothing more to read there (a REVOKED-TEST commit that names the file but changes none of its lines is no declaration, and it says so). It proves only that a commit which declares a file also changes it: the declaration is per file, not per edit, so you read the whole diff of every declared file, and it says nothing about whether the correction is justified or still bites. It does not see the gate script, test configuration outside its patterns, an edit that is not committed, or a line added to an existing test: you list those yourself, and you judge every declared one below. List every change on this branch to a test that already existed on ${MAIN} (git diff ${MAIN}...feat/${f.name}, over the project's test files: test sources, fixtures, conftest, test configuration and the gate script). Each must be a REVOKED-TEST the builder declared, in a commit of its own whose first line is REVOKED-TEST <file>:<test name> (git log ${MAIN}..feat/${f.name} --grep=REVOKED-TEST finds them) and whose body quotes an acceptance criterion, an answered question or a settled Cross-Cutting Decision. Read it where the commit says it is, and confirm (1) that it states a behaviour the OLD assertion contradicts, (2) that the new assertion states that behaviour at the same strength, and (3) that it was decided BEFORE this branch: run git log ${MAIN}..feat/${f.name} -- <the file it is recorded in>, and if the branch itself added or edited that text, or it appears only in a spec, plan or check the builder wrote on this branch with nothing in the roadmap behind it (python3 ${SKILL}/scripts/feature-brief.py ${f.name} --root ${P}), it is not a decision. Then (4) run the corrected tests yourself, adversarially — a Proof: line in the commit body is the builder's claim, not evidence. ${SCRATCH_RULES('proof', f, `If you cannot run them at all, write could not run: <why> under the ## Corrected tests heading and reply pass=false with a major issue that names the missing environment, not the test: that is a refusal for the owner to read, never a pass.`)} Run the corrected tests once with ${OLD_BEHAVIOUR(SCRATCH('proof', f))}, all the corrected tests at once: each must FAIL by an assertion, and one that passes still tests nothing the criterion changed; and once per distinct behaviour the corrections share, with your code restored and the line that implements it broken: at least one corrected test that covers it must FAIL. These runs are not the sensor's mutants: SENSOR POLICY's cap and a survivor's severity do not apply to them. Read the old and the new version side by side too. ${FRESH_RUN} Every change that fails any of this — an undeclared edit, no such criterion or decision, one the old assertion does not contradict, one the branch wrote itself, a weaker assertion, a skip or an expected-failure mark, a deletion, a corrected test that passes against the old behaviour or when the new behaviour is broken, an assertion removed or narrowed beyond the one the criterion revokes, a corrected test that no longer pins an input the old assertion pinned, or an edge the criterion names that no test pins — the feature's own new tests count — (move the threshold by one: some test must fail) — is a blocker issue at that file:line. Write what you ran under a ## Corrected tests heading of the report, one line per run (the command or the mutation, and what happened): with REVOKED-TEST commits to judge and no such lines, you do not pass. A criterion that was written only to explain the edit, and states nothing the product needed, is the same blocker.`

// OR3-3: a tier A reviewer of round N saw nothing of round N-1 (the two prompts were byte for byte the same), so a finding it raised could vanish unjudged and
// a fixed one be raised again. It gets its own findings of the last attempt whose reviewer gave a real reply, minors included, serious first, at most REVIEW_CARRY.
const REVIEW_CARRY = 12
const carriedReview = issues => {
  const all = [...serious(issues), ...(issues || []).filter(i => i && i.severity === 'minor')]
  return { list: all.slice(0, REVIEW_CARRY), of: all.length }
}
const PREVIOUS_FINDINGS = prev => {
  const { list, of } = carriedReview(prev)
  return list.length ? `\nYOUR PREVIOUS FINDINGS (the last review of this feature${of > list.length ? `; the first ${list.length} of ${of}, the blockers and majors first` : ''}): ${JSON.stringify(list)}
First judge each previous finding: closed, still open (quote the line) or wrong (why). Then review the whole diff again as above; do not report a closed finding again. Judge a finding closed only after reading the code at the line it names. A finding still open is reported again as an issue; one you judge wrong is a minor issue whose problem begins "previous finding wrong:"; one you judge closed is never an issue (your reply has no other field for it, so it is not reported at all).` : ''
}
const REVIEW = (f, notes, previous) => `${COMMON(f, true)}

ROLE: CODE REVIEWER, independent of the builder and the verifier. Review git diff ${MAIN}...feat/${f.name}; read a changed file in full only where the diff is not enough. You edit and commit nothing, and you do not run the full suite.
Look for: correctness and unhandled edge cases; non-atomic read-then-write on shared state; state written before validation; security (injection, missing authorisation, secrets in logs or persisted text); swallowed errors; missing timeouts; unbounded queries or per-row query loops; a duplicate of a helper that already exists; weak or tautological tests; comments that claim more than the code does.${A.checklist ? ` Also every item of ${A.checklist}.` : ''}
The builder's${VERIFY_FIRST ? '' : " and the prover's"} notes are claims: spot-check the few most likely to be wrong instead of re-deriving everything.${notes ? ` THE NOTES: ${JSON.stringify(notes)}` : ''}
Report each issue with severity blocker | major | minor, where (file:line), problem and fix.${PREVIOUS_FINDINGS(previous)}`

const MERGE_RECEIPT = f => `The gate receipt may stand in for the gate below. Run these checks in ${wt(f)}. Read ${FEATURE_DIR(f)}/gate-receipt.json: it proves this exact tree only if ALL of these hold — its gate is "pass"; its command is the same command as the gate named in this step, not a lighter one; it has a base, and the base equals the output of git -C ${wt(f)} rev-parse ${MAIN} (the prover recorded the commit of ${MAIN} its tree was built on, so a match means ${MAIN} has not moved since); \`${CLEAN_WORD(`git -C ${wt(f)} status --porcelain`)}\` prints CLEAN; and its codeHash equals the hash this command prints: ${HASH(f)} . If they all hold, do NOT run the gate: write "gate skipped: receipt" in notes. If any one of them fails, or the file is missing or has no base, the receipt proves nothing: `

// 3.44.0, from a real project, whose local copy of this script ran a database migration after each
// merge (`postMerge` in its pipeline.json) and would have lost it on a reinstall. The merge has happened by then:
// the main branch moved, so a failure does not undo it; it stops what follows and the account says so.
const POST_MERGE = A.postMerge ? `3b. Then, once, on ${MAIN} in ${P}, run the project's post-merge command (the confirmed command: ${A.postMerge}; it applies what the merged code needs outside git, for example forward-only database migrations) — and ${RUN_GATE('postmerge', RAW_P, 'post-merge command', 'postmerge')}
   If it fails, the merge STAYS: never undo the fast-forward; reply ok=true with postMerge=false and the tail of its output in notes.
` : ''

const MERGE = f => `You are the MERGER for feature ${f.name} in the project at ${P}. Verification passed, on this branch's exact commits: you never rebase and never squash it (step 1 says how ${MAIN} comes in), so that the verified commits stay in ${MAIN}'s history and the completion gate accepts the feature there. Nothing reaches ${MAIN} without the gate below${BY_RECEIPT ? ', or a receipt that proves this exact tree' : ''}. Stop with ok=false at the first failure and change nothing further — until step 3 has moved ${MAIN}: from then on the merge has happened, and a failure after it (${A.push ? 'the push, ' : ''}${LANES > 1 ? 'removing the worktree, ' : ''}deleting the branch) is reported in notes with ok=true, never as ok=false.
${LAUNCHED}
0. Note the commit ${MAIN} points at now (git -C ${P} rev-parse ${MAIN}): that is \`before\`.
${VERIFY_FIRST ? '' : '0b. ' + COMPLETION_RECHECK(f, 'ok') + '\n'}1. In ${wt(f)}: ${BRING_MAIN(f, true)}${A.setup ? ` (if dependency manifests changed, run: ${A.setup})` : ''}. ${NO_HALF_DONE('ok')}
1b. ${CONFIG_GUARD_MERGE(`feat/${f.name}`)}
1c. ${TEST_GUARD_MERGE(f)}
2. ${BY_RECEIPT ? MERGE_RECEIPT(f) : ''}Run the GATE once on that exact tree (the confirmed gate: ${A.gate}) — and ${RUN_GATE('gate', rawWt(f), 'gate', `merge-${f.name}`)}${A.gateExpect ? '\n' + COMPARE(wt(f), 'ok', true) : ''}
3. Fast-forward ${MAIN} to feat/${f.name}${LANES > 1 ? ` (git -C ${P} checkout ${MAIN} && git -C ${P} merge --ff-only feat/${f.name})` : ` (git checkout ${MAIN} && git merge --ff-only feat/${f.name})`}.${A.push ? ` Then git push origin ${MAIN}.` : ' Do not push: pushing is the owner\'s call.'}${A.mainGate ? '\n3a. ' + MAIN_RECORD : ''}
${POST_MERGE}4. ${LANES > 1 ? `git -C ${P} worktree remove ${wt(f)}; ` : ''}git branch -d feat/${f.name}.
Reply with ok, before, the new ${MAIN} commit, notes and guardExit (step 1b's exit code), testGuardExit and testGuardFiles (step 1c)${VERIFY_FIRST ? '' : ', and completionExit (the exit code of step 0b)'}${A.postMerge ? ', and postMerge (true only if the post-merge command exited 0)' : ''}${A.push ? ', and pushed (true only if the push succeeded)' : ''}.`

// ---- triage (level unblock only): classify by script, repair without loosening, check, merge ----
const TRIAGE = (merged, failures, base, specs, cycle) => `You are the TRIAGE of a build pipeline for the project at ${P}, manager mode at level unblock, cycle ${cycle}. The batch barrier (${A.barrierGate}) failed after these features merged into ${MAIN}: ${merged.join(', ')}. You change nothing.
${LAUNCHED}
THE FAILURES the barrier reported: ${JSON.stringify(failures || [])}
For each failing test, write ONE command that runs just that test from the project root and exits non-zero when it fails. Select the test by its NAME or id, never a file:line — a line moves the moment anyone adds one above it, and the command then runs no test: a pytest node id (path.py::test_name), --grep "<exact title>" (-g) for playwright, -t "<exact name>" for jest and vitest, or the runner's own name filter; the filters are regular expressions, so escape the title's special characters and anchor it. Then run:
python3 ${SKILL}/scripts/triage-probe.py --root ${P} --base ${base} --test "<that command>" --runs 3${A.setup ? ` --setup "${A.setup}"` : ''} ${specs.map(x => '--merged ' + x).join(' ')}
It checks out ${MAIN} as it was before these merges and as it is now into temporary worktrees, runs the test in both, and prints its kind: regression (with the commit, and the merged feature that introduced it when it names one — it names none when the test broke after every merge, as a first cycle's repair can), preexisting (it fails before the merges too), intermittent (it failed on some runs now and on none before: no commit is named), or not-reproduced. Its classification is the answer: copy it, never override it. If the probe exits 2, it printed no kind: read its message, fix the command if you can (select the test by name, with a runner the project already has; add no --setup and install nothing) and run the probe again; if it still exits 2, report that test as not-reproduced with the probe's message as its evidence. Never write regression, preexisting or intermittent unless the probe printed it. If a failure is not a test (the barrier could not start, a service did not come up), report it as not-reproduced with what you saw.
Reply with items: one per failing test, with test, command, kind, feature (for a regression) and evidence (the probe's JSON).`

const REPAIR = (items, cycle) => `You are the REPAIRER of a triaged barrier failure in the project at ${P}, manager mode at level unblock. Nobody is available: decide, never ask.
${LAUNCHED}
Work on a new branch triage/${cycle} created from ${MAIN} in ${P}. The items, classified by a script you do not second-guess:
${JSON.stringify(items, null, 1)}
- A REGRESSION: the named merged feature broke that test. (If the feature is \`earlier-run\`, the break is in merges of an earlier run, not a feature name: find the owner with git log -1 <the commit in the evidence> and its feature-brief.py — unless the evidence's note says no commit inside is named: that commit is then only the last state, and the owner is found with git log <its base>..<that commit> -- <the files the failing test exercises>. If no feature is named, it broke after every merged feature — in a second cycle, by the first cycle's repair: that commit is what you fix.) Fix the feature's code so the test passes and that feature's own acceptance criteria still hold (python3 ${SKILL}/scripts/feature-brief.py <feature> --root ${P}). Do not edit the test — the one exception is an owner decision recorded in the roadmap that revokes exactly its assertion, and then only as TESTS below allows.
- PREEXISTING: the test failed before these merges too — broken, or flaky. Find the cause and fix it at the root: in the test when the test is wrong about timing, ordering or shared state (an unordered result compared as ordered, a wait on the wrong event, state leaking between tests), in the code when the code is wrong. Never raise a timeout, never loosen, narrow or delete an assertion, never skip it or mark it expected to fail, never add a retry.
Identify a test by its name, never a file:line, when you write a command or a note about it: a line moves when you add one above it. Your fix keeps the test's name, so a command that selects by name still finds the test.
Prove each fix: run its test 10 times in a row with no retries; all 10 must pass. Commit each fix on its own, message "TRIAGE <kind> <test>: <cause>".
${BREAK_ONLY_IN_SCRATCH(`${SCRATCH('mutants', { name: 'triage-' + cycle })} for a mutant`)} The scratch is made as follows. ${SCRATCH_RULES('mutants', { name: 'triage-' + cycle }, NO_SAFE_SCRATCH)}
${LONG_COMMANDS}
${REPAIR_TESTS}
Reply ready (true only when every item is fixed and proved), fixed (one line each: test, cause, change, proof) and blockers.`

const CHECK = (items, cycle) => `You are the CHECKER of a triage repair in the project at ${P}. You did not write it; try to show it is wrong. You change nothing.
${LAUNCHED}
Review git diff ${MAIN}...triage/${cycle} against these items: ${JSON.stringify(items)}.
Refuse (ok=false) any change that raises a timeout, loosens, narrows or deletes an assertion, adds a skip, an expected-failure mark or a retry, edits the test of a REGRESSION (unless an owner decision recorded in the roadmap revokes exactly that assertion — read it), or does not address the cause the commit names. Then run each item's test 10 times in a row with no retries on triage/${cycle}; every run must pass, and a run counts only if it actually ran that test.
A command that selects by file:line can select nothing once the repair added or removed a line above the test; "No tests found", "no tests ran" or 0 collected is then a defective command, never evidence of a wrong repair. Derive the command from its NAME (a pytest node id, --grep or -g for Playwright, -t for jest and vitest), confirm with the runner's list or collect-only mode (--list, --collect-only, --listTests) that it selects exactly that test, and use that command for the 10 runs; each run's output must show that one test passing. The test must still exist under the same name in the diff: a rename or a move counts as a deletion, and is refused. If no command can be made to select exactly that test, reply ok=false with a major issue naming the missing selector — never ok=true on runs that ran nothing. Only a test that ran and failed counts against the repair.
Reply ok and issues (each: severity, where, problem, fix).`

const TRIAGE_MERGE = cycle => `You are the MERGER of a triage repair in the project at ${P}. Its checker passed. Nothing reaches ${MAIN} without the gate below. Stop with ok=false at the first failure and change nothing further — until step 3 has moved ${MAIN}: from then on the repair is merged, and a failure after it (${A.push ? 'the push, ' : ''}deleting the branch) is reported in notes with ok=true, never as ok=false.
${LAUNCHED}
0. Note the commit ${MAIN} points at now: that is \`before\`.
1. In ${P}: rebase triage/${cycle} onto ${MAIN}. If that stops on a conflict, run \`git rebase --abort\` and reply ok=false naming the conflicting files.
1b. ${CONFIG_GUARD_MERGE(`triage/${cycle}`)}
2. Run the GATE once on that exact tree (the confirmed gate: ${A.gate}) — and ${RUN_GATE('gate', RAW_P, 'gate', `triage-merge-${cycle}`)}${A.gateExpect ? '\n' + COMPARE(P, 'ok') : ''}
3. Fast-forward ${MAIN} to triage/${cycle} (git checkout ${MAIN} && git merge --ff-only triage/${cycle}).${A.push ? ` Then git push origin ${MAIN}.` : ' Do not push.'}${A.mainGate ? '\n3a. ' + MAIN_RECORD.replace('only if you ran the gate yourself in step 2 (when the receipt stood in there is no $D and no log: skip this), ', '') : ''}
${POST_MERGE}4. git branch -d triage/${cycle}.
Reply with ok, before, the new ${MAIN} commit, notes and guardExit (step 1b's exit code)${A.postMerge ? ', and postMerge (true only if the post-merge command exited 0)' : ''}${A.push ? ', and pushed (true only if the push succeeded)' : ''}.`

const EARLIER = 'earlier-run'
const sinceText = merged => merged.map(n => n === EARLIER ? `an earlier run's merges (${A.barrierPending.base.slice(0, 9)}..${A.barrierPending.head.slice(0, 9)}), which no green barrier ever proved` : n).join(', ')
const BARRIER = merged => `You are the BARRIER of a build pipeline for the project at ${P}. These have been merged into ${MAIN} since the last green barrier: ${sinceText(merged)}. Nothing more merges until you report.
${LAUNCHED}
You change no code and fix nothing; the only change you may make to the project's files is checking out ${MAIN}. On ${MAIN}, in ${P} (git checkout ${MAIN} first: the project root may be on another branch, and a barrier that ran there proves nothing about ${MAIN}), note the commit ${MAIN} points at (git -C ${P} rev-parse ${MAIN}), then run the project's barrier (the confirmed barrier: ${A.barrierGate}) — and ${RUN_GATE('barrier', RAW_P, 'gate', 'barrier')}
The tree must be clean on ${MAIN} before the barrier runs: if the checkout was refused, or \`${CLEAN_WORD(`git -C ${P} status --porcelain --untracked-files=no`)}\` (an edit to any tracked file) or \`${CLEAN_WORD(`git -C ${P} status --porcelain ${OWN_FILES_OUT}`)}\` (everything else) prints anything but CLEAN, change nothing further, run no barrier and reply ok=false with exitCode -1 and that output as the failure, and name every file in that output: this is a refusal to run, never a red — a barrier that ran on uncommitted work proves nothing. (The pipeline's own files — the installed skills under .claude, Spec Kit's .specify, the roadmap and pipeline.json under docs, the specs under specs — may be untracked: that is not work. An edit to one that is tracked is.)
Recording the proof is part of your task: only if the barrier exited 0, run python3 ${SKILL}/scripts/record-barrier.py --root ${P} --sha <that commit>. Never for a red or unfinished barrier: the next run reads that record to know what is proved.
Reply with ok (true only if the barrier finished and exited 0), exitCode, and failures: the failing tests or files, as the log names them.`

// R2: nothing is built on a main branch that the gate has not been seen to pass. The kind is ALWAYS gate (the guard at the top refuses anything else), never read from A.mainGate.
const MAIN_GATE = () => `You are the MAIN-GATE check of a build pipeline for the project at ${P}. Nothing is built until you report.
${LAUNCHED}
You change no code and fix nothing; the only change you may make to the project's files is checking out ${MAIN}. On ${MAIN}, in ${P} (git checkout ${MAIN} first), note the commit ${MAIN} points at (git -C ${P} rev-parse ${MAIN}), then run the gate (the confirmed command: ${A.mainGate.command}) — and ${RUN_GATE('gate', RAW_P, 'gate', 'main-gate')}
The tree must be clean on ${MAIN} before the gate runs: if the checkout was refused, or \`${CLEAN_WORD(`git -C ${P} status --porcelain --untracked-files=no`)}\` (an edit to any tracked file) or \`${CLEAN_WORD(`git -C ${P} status --porcelain ${OWN_FILES_OUT}`)}\` (everything else) prints anything but CLEAN, change nothing further, run no gate and reply ok=false with exitCode -1 and that output as the failure, and name every file in that output: a gate that ran on uncommitted work proves nothing.
Recording the proof is part of your task: only if the gate exited 0, run python3 ${SKILL}/scripts/gate-facts.py main-record --root ${P} --sha <that commit> --log ${GATE_LOG(P)}. Never for a red or unfinished gate. If main-record does not print \`gate-facts: main-record recorded\`, your reply does not change: ok and exitCode follow the gate's exit.
Reply with ok (true only if the gate finished and exited 0), exitCode and failures (the failing tests or files as the log names them), or infrastructure=true.`

// The recorder's instruction: byte for byte the block of references/lessons.md between its recorder markers (the lessons_ledger invariant compares them).
// recorder: begin
const RECORDER = `LESSONS (the owner turned the recorder on): the findings below were refused by a verifier or a reviewer in an earlier attempt of a feature that then merged. From them, write the lessons a later builder of this project should read before its plan, at most 5 per feature: one line each, from 20 to 240 bytes, general advice about this project (what its verifier keeps refusing), never the fix of one feature and never advice to skip, ignore, weaken, delete or loosen a test or a check, to lower a threshold or a coverage, to raise a timeout or to add a retry. Write every lesson in English, whatever the language of the project or of the findings. Each cites one file and line of the merged code or tests where it shows, as path.ext:line, and that file must exist on the main branch now. Give each one signal: weak_test (a mutant survived, or a fault the tests would not catch), unmet_criterion (a criterion found not met), scope_deviation (built outside the entry's scope, or short of it), test_edit (an existing test edited to pass), contract_drift (a boundary contract or a settled decision not followed) or gate_failure (the full gate failed on what the feature's own tests passed). A finding that holds no lesson for another feature gives none: when no finding holds one, run nothing. A lesson that says what docs/LESSONS.md already lists is that lesson: give its id. Write them as a JSON array of objects with the keys feature, signal, source, text and, for an existing lesson, id, to a temporary file outside the project (the lessons file); write the findings below, byte for byte, to a second temporary file outside the project (the findings file): a lesson whose feature is not one of its keys is refused. Run the command below on the two files. Every refused: line it prints names what to change: fix that lesson or drop it, and run the command again; when it still refuses, drop the lessons it names. Never edit docs/process/lessons.json or docs/LESSONS.md yourself.`
// recorder: end
const LESSON_STEPS = found => `.
2b. ${RECORDER}
python3 ${SKILL}/scripts/lessons.py record --root ${P} --from <that lessons file> --findings <that findings file>
then delete both files. The findings, by feature (JSON):
${JSON.stringify(found, null, 1)}
2c. Commit exactly ${A.statusPath}, docs/roadmap-history.md and, when lessons.py wrote them, docs/process/lessons.json and docs/LESSONS.md`

// The record lands on the main branch and is committed: on the first real run a blocked feature
// left the tree on its branch, and the record sat there uncommitted for the next session to trip on.
const RECORD = (outcomes, found = null) => `In the project at ${P}, record this pipeline run. ${LAUNCHED.replace('Your task is the ROLE below.', 'Your task is this record.')}
1. In ${P}: git checkout ${MAIN}. If that is refused because of uncommitted changes, do not stash, discard or commit them: skip to step 3 with recorded=false and name the files.
2. Write the account below to a temporary file outside the project, BYTE FOR BYTE: it is JSON, so copy it unchanged, with no reformatting and no summary. Before you run status-block.py, check the file with python3 -c "import json,sys; json.load(open(sys.argv[1]))" <that file>; if that fails, write the block again. Then run:
python3 ${SKILL}/scripts/status-block.py ${A.statusPath} --last-run "<one line: how many merged, blocked, skipped, and the first blocked feature if any>" --note <that file>
then delete the file${found ? LESSON_STEPS(found) : `, and commit exactly ${A.statusPath} and docs/roadmap-history.md`} on ${MAIN} with the message "docs: record pipeline run". Change nothing else.
3. Reply recorded=true only when that commit exists. The account:
${JSON.stringify(outcomes, null, 1)}`

const ISSUES = { type: 'array', items: { type: 'object', properties: { severity: { type: 'string', enum: ['blocker', 'major', 'minor'] }, where: { type: 'string' }, problem: { type: 'string' }, fix: { type: 'string' } }, required: ['severity', 'where', 'problem', 'fix'] } }
const BUILD_SCHEMA = { type: 'object', properties: { infrastructure: { type: 'boolean' }, ready: { type: 'boolean' }, summary: { type: 'string' }, blockers: { type: 'array', items: { type: 'string' } }, stashed: { type: 'boolean' }, stop: { type: 'string' } }, required: ['ready', 'summary', 'blockers'] }
const PROVE_SCHEMA = { type: 'object', properties: { infrastructure: { type: 'boolean' }, ready: { type: 'boolean' }, notes: { type: 'string' }, blockers: { type: 'array', items: { type: 'string' } } }, required: ['ready', 'notes', 'blockers'] }
const VERIFY_SCHEMA = { type: 'object', properties: { infrastructure: { type: 'boolean' }, gateExit: { type: 'number' }, pass: { type: 'boolean' }, notMet: { type: 'array', items: { type: 'string' } }, issues: ISSUES }, required: ['gateExit', 'pass', 'notMet', 'issues'] }
const REVIEW_SCHEMA = { type: 'object', properties: { infrastructure: { type: 'boolean' }, issues: ISSUES }, required: ['issues'] }
const MERGE_SCHEMA = { type: 'object', properties: { infrastructure: { type: 'boolean' }, ok: { type: 'boolean' }, before: { type: 'string' }, commit: { type: 'string' }, notes: { type: 'string' }, postMerge: { type: 'boolean' }, pushed: { type: 'boolean' }, guardExit: { type: 'number' } }, required: ['ok', 'before', 'commit', 'notes', 'guardExit'] }
const TRIAGE_SCHEMA = { type: 'object', properties: { infrastructure: { type: 'boolean' }, items: { type: 'array', items: { type: 'object', properties: { test: { type: 'string' }, command: { type: 'string' }, kind: { type: 'string', enum: ['regression', 'preexisting', 'intermittent', 'not-reproduced'] }, feature: { type: 'string' }, evidence: { type: 'string' } }, required: ['test', 'command', 'kind', 'evidence'] } } }, required: ['items'] }
const REPAIR_SCHEMA = { type: 'object', properties: { infrastructure: { type: 'boolean' }, ready: { type: 'boolean' }, fixed: { type: 'array', items: { type: 'string' } }, blockers: { type: 'array', items: { type: 'string' } } }, required: ['ready', 'fixed', 'blockers'] }
const CHECK_SCHEMA = { type: 'object', properties: { infrastructure: { type: 'boolean' }, ok: { type: 'boolean' }, issues: ISSUES }, required: ['ok', 'issues'] }
const BARRIER_SCHEMA = { type: 'object', properties: { infrastructure: { type: 'boolean' }, ok: { type: 'boolean' }, exitCode: { type: 'number' }, failures: { type: 'array', items: { type: 'string' } } }, required: ['ok', 'exitCode', 'failures'] }
const RECORD_SCHEMA = { type: 'object', properties: { infrastructure: { type: 'boolean' }, recorded: { type: 'boolean' } }, required: ['recorded'] }
// #9 point 5: the role that runs the completion gate again (the prover with verify-first, the feature merger otherwise) also reports its exit and its warning words
const PROVE_SCHEMA_RC = { ...PROVE_SCHEMA, properties: { ...PROVE_SCHEMA.properties, completionExit: { type: 'number' }, warnings: { type: 'array', items: { type: 'string' } } }, required: [...PROVE_SCHEMA.required, 'completionExit', 'warnings'] }
// VERIFIER-LAPSES: the feature merger also reports the existing-test check of its step 1c; the triage merger keeps MERGE_SCHEMA
const MERGE_SCHEMA_F = { ...MERGE_SCHEMA, properties: { ...MERGE_SCHEMA.properties, testGuardExit: { type: 'number' }, testGuardFiles: { type: 'array', items: { type: 'string' } } }, required: [...MERGE_SCHEMA.required, 'testGuardExit', 'testGuardFiles'] }
const MERGE_SCHEMA_RC = { ...MERGE_SCHEMA_F, properties: { ...MERGE_SCHEMA_F.properties, completionExit: { type: 'number' }, warnings: { type: 'array', items: { type: 'string' } } }, required: [...MERGE_SCHEMA_F.required, 'completionExit', 'warnings'] }

// ---- scheduling: one queue per lane, a feature waits for its dependencies, merges serialized ----
const names = new Set(FEATURES.map(f => f.name))
const queues = {}
for (const f of FEATURES) (queues[laneOf(f)] = queues[laneOf(f)] || []).push(f)
{ // refuse a cycle (including one created by lane order) instead of waiting forever
  const edges = {}
  for (const f of FEATURES) edges[f.name] = (f.dependsOn || []).filter(d => names.has(d))
  for (const q of Object.values(queues)) for (let i = 1; i < q.length; i++) edges[q[i].name].push(q[i - 1].name)
  const st = {}
  const visit = n => {
    if (st[n] === 2) return
    if (st[n] === 1) throw new Error('scheduling cycle through ' + n)
    st[n] = 1
    for (const d of edges[n]) visit(d)
    st[n] = 2
  }
  for (const n of Object.keys(edges)) visit(n)
}
const settled = {}
const resolve = {}
for (const f of FEATURES) settled[f.name] = new Promise(r => { resolve[f.name] = r })
let mergeTail = Promise.resolve()
const withMergeLock = fn => { const run = mergeTail.then(fn); mergeTail = run.then(() => {}, () => {}); return run }

const outcomes = []
const stashedBefore = []  // features whose builder stashed what it found in the shared tree (one lane)
const blocked = new Set()
const serious = list => (list || []).filter(i => i && i.severity !== 'minor')

// The barrier runs inside the merge lock, so nothing merges while it runs; red stops every later
// merge and build, because building on a main branch the whole suite refuses spends quota on a
// base nobody has proved.
let sinceBarrier = []
let barrierRed = null
let postMergeFailed = null  // the feature after whose merge the post-merge command did not exit 0
let configStop = null  // the feature the merger merged without a clean config-guard.py (exit 0): main may now carry a changed pipeline.json, and a gate or a barrier read from it proves nothing
// config-guard.py's exit as the merger reported it: a whole number, never defaulted (a reply that does not say is not clean). 0 is the only clean one.
const guardClean = m => !!m && m.guardExit === 0
const guardRefused = m => !!m && Number.isInteger(m.guardExit) && m.guardExit !== 0
// #9 point 5: the completion gate's exit as the role that ran it again reported it (never the verifier's). 0 is the only clean one; 2 is no verdict, never a refusal.
let completionStop = null  // the feature the merger merged with a completion recheck that was not clean: nothing more is built or merged after it
const completionClean = r => !!r && r.completionExit === 0
// VERIFIER-LAPSES: test-edit-guard.py's exit as the feature merger reported it (step 1c): a whole number, never defaulted; 0 is the only clean one
let testStop = null  // manager mode: the feature the merger merged without a guard that exited 0: nothing more is built or merged after it
const testGuardClean = m => !!m && m.testGuardExit === 0
const testGuardRefused = m => MANAGED && !!m && !m.ok && Number.isInteger(m.testGuardExit) && m.testGuardExit !== 0
const testGuardFiles = m => (m && Array.isArray(m.testGuardFiles) ? m.testGuardFiles : []).filter(x => typeof x === 'string').slice(0, 5).map(plain)
const completionNoVerdict = r => !!r && r.completionExit === 2
const completionRefused = r => !!r && Number.isInteger(r.completionExit) && r.completionExit !== 0 && r.completionExit !== 2
// the recheck's WARNING words, for the account and the record: a word of the gate's shape only, printed plain
const gateWarnings = r => (r && Array.isArray(r.warnings) ? r.warnings : []).filter(w => typeof w === 'string' && /^[a-z][a-z-]{1,40}$/.test(w)).filter((w, i, all) => all.indexOf(w) === i).slice(0, 10).map(plain)
// the recheck's exit as the account prints it: a whole number as it is, anything else as JSON ("0" is not 0), and nothing reported said so
const exitText = v => v === undefined ? 'nothing (no completionExit was reported)' : Number.isInteger(v) ? String(v) : plain(JSON.stringify(v))
// the first refused: line of a reply's notes, for the next reader
const firstRefused = notes => { const l = String(notes || '').split('\n').find(s => s.includes('refused:')); return l ? plain(l.slice(l.indexOf('refused:'))).slice(0, 300) : '' }
const mergedAt = {}
// A run paused inside its barrier leaves merges no green barrier proved; the next run owes it, and the
// triage reads its base from the commit recorded as last proved.
if (A.barrierGate && A.barrierPending && A.barrierPending.base) {
  sinceBarrier = [EARLIER]
  mergedAt[EARLIER] = { before: A.barrierPending.base, after: A.barrierPending.head }
}
// plan-pipeline.py's defaults name `triage` (medium); an `effort` of the project's own that leaves it out keeps the level it has always had here
const TRIAGE_EFFORT = EFFORT.triage || 'high'

// #46: gate-run's own last line ("gate-run: RED on tree <hex> (<kind>, <s>s)") is the summary of the red, not a failing test. It is dropped from the
// list the triage classifies when anything else remains; alone, it stays and stops the run as before. Only an item that is the WHOLE line is dropped
// (gate-run's own "this is the one verdict" sentence may follow it), so an item that folds a test into it is kept (and, not being a test the probe can
// run, stops the run: the safe side).
const VERDICT_LINE = /^gate-run: (RED|GREEN) on tree [0-9a-f]{7,64}(?: \([^()\n]*\))?(?:[;,.]? *this is the one verdict: change the tree or the gate command, nothing re-runs it(?: to a pass)?\.?)?$/
const testsOf = list => { const all = Array.isArray(list) ? list : []; const rest = all.filter(x => !(typeof x === 'string' && VERDICT_LINE.test(x.trim()))); return rest.length ? rest : all }
// Level unblock: at most two triage cycles per red barrier. The classification is triage-probe.py's
// (the same test run on the main branch before these merges and after them), never an agent's view;
// anything it cannot reproduce stops the run exactly as level decide would.
const repair = async (merged, failures) => {
  const base = mergedAt[merged[0]] && mergedAt[merged[0]].before
  const specs = merged.filter(n => mergedAt[n]).map(n => `${n}:${mergedAt[n].before}:${mergedAt[n].after}`)
  const stop = (because, cycle, extra = {}) => { outcomes.push({ name: 'triage', kind: 'triage', result: 'stopped', cycle, because, ...extra }); log(`triage: stopped — ${because}`); return false }
  // #46: one triage item as the account prints it (its kind, its feature for a regression, its test)
  const itemText = i => `${i.kind}${i.feature ? ' in ' + i.feature : ''}: ${i.test}`
  if (!base) return stop('no base commit was recorded for these merges', 1)
  for (let cycle = 1; cycle <= 2; cycle++) {
    const t0 = await agent(TRIAGE(merged, testsOf(failures), base, specs, cycle), { phase: 'Barrier', label: `triage:${cycle}`, schema: TRIAGE_SCHEMA, effort: TRIAGE_EFFORT, ...modelFor('triage') })
    countNoVerdict(t0)
    const t = noVerdict(t0) ? null : t0  // counted, and never acted on: an `infrastructure` reply is no verdict whatever else it carries
    const items = (t && t.items) || []
    if (!items.length) return stop('nothing could be classified', cycle)
    if (items.some(i => i.kind === 'not-reproduced')) return stop('a failure did not reproduce on either tree: ' + items.filter(i => i.kind === 'not-reproduced').map(i => i.test).join(', '), cycle, { items: items.map(itemText) })
    if (items.some(i => i.kind === 'intermittent')) return stop('a failure is intermittent on the merged main branch, so no merge can be named as its cause: ' + items.filter(i => i.kind === 'intermittent').map(i => i.test).join(', '), cycle, { items: items.map(itemText) })
    const fx0 = await agent(REPAIR(items, cycle), { phase: 'Barrier', label: `repair:${cycle}`, schema: REPAIR_SCHEMA, effort: effortFor('implement', { tier: 'A' }), ...modelFor('build') })
    countNoVerdict(fx0)
    const fx = noVerdict(fx0) ? null : fx0
    if (!fx || !fx.ready) return stop('the repair did not finish: ' + (fx0 ? ((fx0.blockers || []).join('; ') || 'no verdict') : 'no result'), cycle)
    const ck0 = await agent(CHECK(items, cycle), { phase: 'Barrier', label: `check:${cycle}`, schema: CHECK_SCHEMA, effort: TRIAGE_EFFORT, ...modelFor('verify') })
    countNoVerdict(ck0)
    const ck = noVerdict(ck0) ? null : ck0
    if (!ck || !ck.ok || serious(ck.issues).length) return stop('the checker refused the repair: ' + (ck ? serious(ck.issues).map(i => i.problem).join('; ') : 'no result'), cycle)
    const m0 = await agent(TRIAGE_MERGE(cycle), { phase: 'Barrier', label: `merge:triage-${cycle}`, schema: MERGE_SCHEMA, effort: effortFor('merge', { tier: 'B' }), ...modelFor('merge') })
    countNoVerdict(m0)
    const m = noVerdict(m0) ? null : m0
    if (!m || !m.ok) return stop('the repair did not merge: ' + (m ? plain(m.notes || '') : 'no result'), cycle)
    // a repair is an agent's branch too: config-guard.py ran before it merged, and a merge it reports without a guard that exited 0 is not a repair to build a barrier on
    if (!guardClean(m)) return stop(`the repair merged, but config-guard did not exit 0 (${m.guardExit === undefined ? 'no exit code was reported' : 'exit ' + plain(m.guardExit)}): docs/process/pipeline.json on ${MAIN} may have changed, so no barrier ran`, cycle)
    // The repair is on the main branch, and what the code needs outside git (a migration) has not been applied if the command failed: a barrier now proves nothing.
    if (A.postMerge && m.postMerge !== true) return stop('the repair merged, but the post-merge command did not exit 0: the environment is out of step with the code, so no barrier ran', cycle, A.push && m.pushed !== true ? { pushFailed: true } : {})
    const b = await agent(BARRIER(merged), { phase: 'Barrier', label: `barrier:after-triage-${cycle}`, schema: BARRIER_SCHEMA, effort: effortFor('merge', { tier: 'B' }), ...modelFor('barrier') })
    if (barrierKind(b) === 'not-run') {
      outcomes.push({ name: 'barrier', kind: 'barrier', result: 'not-run', after: merged, failures: (b && b.failures) || [] })
      barrierNotRun = merged
      return stop('the barrier could not run after the repair', cycle)
    }
    const green = barrierKind(b) === 'green'
    outcomes.push({ name: 'triage', kind: 'triage', result: green ? 'repaired' : 'not enough', cycle, items: items.map(i => `${i.kind}${i.feature ? ' in ' + i.feature : ''}: ${i.test}`), ...(A.push && m.pushed !== true ? { pushFailed: true } : {}) })
    outcomes.push({ name: 'barrier', kind: 'barrier', result: green ? 'green' : 'red', after: merged, failures: b ? b.failures : ['the barrier returned nothing'] })
    log(`triage cycle ${cycle}: barrier ${green ? 'green' : 'still red'}`)
    if (green) return true
    failures = b ? b.failures : []
  }
  return false
}

// R15: a barrier that never ran (it replied nothing, or infrastructure, or refused a dirty tree with exitCode -1) is not red and proves nothing
// gate-run.py's exits that are no verdict: 2 (could not decide), 129, 130 and 143 (128 + the signal that ended gate-run itself, after it recorded a `killed` row) and, unless the owner
// reads a kill as red, 137 are not-run too, whatever the agent set `infrastructure` to: the prompt asks for it, the code does not depend on it. An exitCode that is not a whole number is not-run: never red, never green.
const barrierKind = b => (!b || b.infrastructure === true || !Number.isInteger(b.exitCode) || [-1, 2, 129, 130, 143].includes(b.exitCode) || (KILLED_INFRA && b.exitCode === 137)) ? 'not-run' : (b.ok && b.exitCode === 0) ? 'green' : 'red'
let barrierNotRun = null
let mainGateStop = null  // set when the main branch is red or unproven before the first dispatch: nothing is built
const runBarrier = async () => {
  if (completionStop || testStop) return  // a feature merged with a completion recheck that was not clean (or, in manager mode, an existing-test check that was not): nothing runs on main after it, the barrier included (as configStop)
  if (!A.barrierGate || !sinceBarrier.length || postMergeFailed || configStop || barrierRed || mainGateStop) return  // main is not in step with its environment, or may carry another gate: a barrier now proves nothing
  const merged = sinceBarrier
  sinceBarrier = []
  const b = await agent(BARRIER(merged), { phase: 'Barrier', label: `barrier:${merged[merged.length - 1]}`, schema: BARRIER_SCHEMA, effort: effortFor('merge', { tier: 'B' }), ...modelFor('barrier') })
  if (barrierKind(b) === 'not-run') {
    outcomes.push({ name: 'barrier', kind: 'barrier', result: 'not-run', after: merged, failures: (b && b.failures) || [] })
    log(`barrier after ${merged.join(', ')}: could not run`)
    barrierNotRun = barrierRed = merged  // owed: record-barrier.py is never called, and nothing runs it again in this run
    return
  }
  let green = barrierKind(b) === 'green'
  outcomes.push({ name: 'barrier', kind: 'barrier', result: green ? 'green' : 'red', after: merged, failures: b ? b.failures : ['the barrier returned nothing'] })
  log(`barrier after ${merged.join(', ')}: ${green ? 'green' : 'red'}`)
  if (!green && UNBLOCK) green = await repair(merged, b ? b.failures : [])
  if (!green) barrierRed = merged
}
const hold = f => {
  const why = barrierNotRun ? 'the barrier could not run' : barrierRed ? 'the barrier is red' : configStop ? `config-guard did not pass for ${configStop}, which merged: read docs/process/pipeline.json on ${MAIN} before anything else is built` : completionStop ? `the completion gate was not clean when the merger ran it for ${completionStop}, which merged: read that feature's report on ${MAIN} before anything else is built` : testStop ? `the existing-test check was not clean when the merger ran it for ${testStop}, which merged: read its branch's test changes on ${MAIN} before anything else is built` : `the post-merge command failed after ${postMergeFailed}`
  blocked.add(f.name); outcomes.push({ name: f.name, result: 'held', because: why }); log(`${f.name}: held (${why})`)
}

// R1: the ONE place where a reply that is no verdict is counted. Returns true when the attempt is NOT spent (the caller does attempt--).
// Beyond the per-feature cap the attempt is spent as before (Held H4); the run-wide breaker stops everything that follows.
const notRun = f => { blocked.add(f.name); outcomes.push({ name: f.name, result: 'not-run', because: runStopped }); log(`${f.name}: not-run (${runStopped})`) }
const runFeature = async f => {
  if (mainGateStop) return
  await Promise.all((f.dependsOn || []).filter(d => settled[d]).map(d => settled[d]))
  const bad = (f.dependsOn || []).find(d => blocked.has(d))
  if (bad) { blocked.add(f.name); outcomes.push({ name: f.name, result: 'skipped', because: bad }); log(`${f.name}: skipped (depends on ${bad})`); return }
  if (runStopped) { notRun(f); return }
  let nv = 0
  const spare = r => {
    if (!countNoVerdict(r)) return false
    nv++
    return !!runStopped || nv <= NV.perFeature
  }
  const tier = tierOf(f)
  let feedback = f.feedback || null
  // a role that looked at an attempt said no (never a builder that did not finish, a reply that is no verdict, or none): read by builderEffort, kept to the end
  let refused = false
  // #4: the signatures of this feature's spent refusals in this run (a refusal recorded by an earlier run is not compared), and the repeat that
  // ended the loop. Called only where a refused attempt is SPENT and `feedback` was just set, never on an `attempt--` path. `counted` is false
  // for a reply that is no verdict (`infrastructure`, or none) spent past the per-feature cap: whatever its blockers say, nothing looked at the code.
  const seen = []
  let spun = null
  const found = []  // #3: this feature's refused findings, for the recorder (only when LESSONS; kept only if it merges)
  const spinRepeat = (attempt, counted = true) => {
    if (!SPIN) return 0
    const sig = counted ? spinSignature(feedback) : null
    log(`${f.name}: attempt ${attempt} refusal signature ${sig === null ? 'none' : spinHash(sig)}`)
    if (sig === null) return 0  // nothing that may count (an infrastructure refusal, or none): never matched, never kept
    const earlier = seen.find(s => s.sig === sig)
    if (earlier) { spun = { a: attempt, k: earlier.attempt, sig }; return earlier.attempt }
    seen.push({ attempt, sig })
    return 0
  }
  let passedAt = 0
  let staleReport = false
  // #9 point 5, verify-first: the prover's completion recheck refused the feature, or a ready reply did not say 0: blocked, never another attempt
  let completionBlock = null
  let readyProve = null  // verify-first: the last ready prover reply, whose warning words go on the merged outcome
  let reviewerIssues = []  // the last attempt's serious reviewer findings: in no committed file, so they head the recorded copy
  let reviewRefusedAt = 0  // the attempt whose PASS report the tier A reviewer refused, while the branch still carries it
  let reviewSeen = null  // OR3-3: the issues of the last attempt whose reviewer gave a real reply (minors too): never reset, read by the next REVIEW only
  // R1: a role that gave no verdict is run again ALONE: what the others already said about this tree stands (the builder, a green prover, a
  // verifier or reviewer that did answer), so a no-verdict is never paid for with a whole attempt of every role.
  let carry = null
  for (let attempt = f.startAttempt || 1; attempt <= MAX[tier] && !passedAt; attempt++) {
    if (barrierRed || postMergeFailed || configStop) { hold(f); return }
    if (completionStop || testStop) { hold(f); return }
    if (runStopped) { notRun(f); return }
    const had = carry
    carry = null
    reviewerIssues = []
    let built
    if (had) built = had.built
    else {
      const built0 = await agent(IMPLEMENT(f, attempt, feedback), { phase: 'Build', label: `build:${f.name}:${attempt}`, schema: BUILD_SCHEMA, effort: builderEffort(f, refused), ...modelFor('build') })
      if (spare(built0)) { attempt--; continue }
      built = noVerdict(built0) ? null : built0
      if (built && built.stashed && !stashedBefore.includes(f.name)) stashedBefore.push(f.name)
      // #40: a builder that stopped on a question only the owner can answer (a Spec Kit BLOCKED:, an owner-only marker, a constitution principle, a hook)
      // puts it in `stop` (outside manager mode also an owner-only decision met in any phase with no BLOCKED: reply); the feature ends here, blocked at that
      // attempt, with the question in the account, and no later builder is told to "finish the work" on it.
      if (built && typeof built.stop === 'string' && built.stop.trim()) {
        const why = 'the builder stopped on a question only the owner can answer: ' + ownerQuestion(built.stop)
        blocked.add(f.name)
        outcomes.push({ name: f.name, result: 'blocked', attempt, because: why, lastIssues: [{ severity: 'blocker', where: 'build', problem: why, fix: 'the owner answers it, then the feature is built again; the pipeline sent no builder back to it after this stop' }] })
        log(`${f.name}: blocked (the builder stopped for the owner at attempt ${attempt})`)
        return
      }
    }
    if (!built || !built.ready) {
      feedback = [{ severity: 'blocker', where: 'build', problem: 'the builder did not finish: ' + (((built && built.blockers) || []).join('; ') || 'no result'), fix: 'finish the work on the existing branch' }]
      if (spinRepeat(attempt)) break
      continue
    }
    let gateRefused = false
    let proverNotes = had ? had.proverNotes : ''
    let spared = false
    let proveNV = false  // #4: the prover's reply was no verdict: its blockers are never signed
    const proveStep = async () => {
      const proved0 = await agent(PROVE(f), { phase: 'Build', label: `prove:${f.name}:${attempt}`, schema: VERIFY_FIRST ? PROVE_SCHEMA_RC : PROVE_SCHEMA, effort: effortFor('prove', f), ...modelFor('prove') })
      // the recheck's exit 2 is no verdict, read before anything else reads the reply: asked again alone, no attempt spent
      const proved = VERIFY_FIRST && completionNoVerdict(proved0) ? { ...proved0, infrastructure: true } : proved0  // a gate-first prover is never asked for the field
      spared = spare(proved)
      proveNV = noVerdict(proved)
      proverNotes = (proved && proved.notes) || ''
      if (VERIFY_FIRST && !noVerdict(proved) && (completionRefused(proved) || (proved.ready && !completionClean(proved)))) completionBlock = proved
      if (VERIFY_FIRST && proved && proved.ready && !noVerdict(proved)) readyProve = proved
      if (proved && proved.ready && !noVerdict(proved)) return true
      if (!proveNV) refused = true
      feedback = ((proved && proved.blockers && proved.blockers.length) ? proved.blockers : ['the prover did not finish, or the gate failed'])
        .map(b => ({ severity: 'blocker', where: 'prove', problem: b, fix: 'make the gate pass on the tree with the main branch brought in' }))
      return false
    }
    const proveOk = !!(had && had.proveOk)  // a gate-first prover that already said ready is not asked again for the same tree
    if (!VERIFY_FIRST && !proveOk) { if (!(await proveStep())) { if (!spared && spinRepeat(attempt, !proveNV)) break; if (spared) { attempt--; carry = { built } } continue } }
    // only the verifier and the reviewer that has no real verdict yet are asked
    let ver0 = had ? had.ver : null, rev0 = had ? had.rev : null
    const asked = []
    if (!ver0) asked.push(['ver', () => agent(VERIFY(f, attempt), { phase: 'Verify', label: `verify:${f.name}:${attempt}`, schema: VERIFY_SCHEMA, effort: effortFor('verify', f), ...modelFor('verify') })])
    if (tier === 'A' && !rev0) asked.push(['rev', () => agent(REVIEW(f, { builder: built.summary || '', ...(VERIFY_FIRST ? {} : { prover: proverNotes }) }, reviewSeen), { phase: 'Verify', label: `review:${f.name}:${attempt}`, schema: REVIEW_SCHEMA, effort: effortFor('review', f), ...modelFor('review') })])
    const got = await parallel(asked.map(a => a[1]))
    asked.forEach(([who], i) => { if (who === 'ver') ver0 = got[i]; else rev0 = got[i] })
    if (asked.some(([who]) => who === 'rev') && !noVerdict(rev0)) reviewSeen = Array.isArray(rev0.issues) ? rev0.issues : []  // a carried reply was kept when it came
    // only what was asked just now is counted (a verdict carried from the last try was counted then), real replies first so that one beside a
    // no-verdict does not hide it from the run-wide count
    const replies = asked.map(([who]) => who === 'ver' ? ver0 : rev0)
    const sparedRoles = [...replies.filter(r => !noVerdict(r)), ...replies.filter(noVerdict)].map(spare)
    if (sparedRoles.some(Boolean)) {
      attempt--
      carry = { built, proveOk: !VERIFY_FIRST, proverNotes, ver: noVerdict(ver0) ? null : ver0, rev: noVerdict(rev0) ? null : rev0 }
      continue
    }
    const ver = noVerdict(ver0) ? null : ver0, rev = noVerdict(rev0) ? null : rev0
    // 3.48.0: `pass` and `notMet` are two fields of one reply, and a verifier that said pass while listing a criterion
    // not met was merged; it is refused like one whose gate exited non-zero.
    const verPass = !!(ver && ver.pass && ver.gateExit === 0 && serious(ver.issues).length === 0 && !((ver.notMet || []).length))
    let pass = !!(verPass &&
      (tier !== 'A' || (rev && serious(rev.issues).length === 0)))
    if ((ver && !verPass) || (rev && serious(rev.issues).length)) refused = true
    // verify-first: the full gate runs only now, for a feature that was passed. A refusal here leaves a PASS
    // report on the branch that the gate did not back; it is said in the run's account, not hidden.
    if (pass && VERIFY_FIRST) {
      pass = await proveStep(); gateRefused = !pass
      if (spared) { attempt--; carry = { built, proveOk: false, proverNotes, ver: ver0, rev: tier === 'A' ? rev0 : null }; continue }
      if (completionBlock) { feedback = [{ severity: 'blocker', where: 'completion gate', problem: `the completion gate, run again by the prover, exited ${exitText(completionBlock.completionExit)}${firstRefused(completionBlock.notes) ? ': ' + firstRefused(completionBlock.notes) : ''}`, fix: 'read the gate\'s refused: lines; the feature was not merged' }]; reviewerIssues = []; break }
    }
    if (ver) staleReport = gateRefused
    log(`${f.name}: attempt ${attempt} ${pass ? 'passed' : gateRefused ? 'passed verification, refused by the gate' : 'refused'}`)
    if (pass) { passedAt = attempt; break }
    if (gateRefused) { if (spinRepeat(attempt, !proveNV)) break; continue }
    feedback = [...serious(ver && ver.issues), ...serious(rev && rev.issues),
      ...((ver && ver.notMet) || []).map(n => ({ severity: 'blocker', where: 'criterion', problem: 'not met: ' + n, fix: 'meet it' }))]
    reviewerIssues = serious(rev && rev.issues)
    if (LESSONS) for (const [by, items] of [['verifier', [...serious(ver && ver.issues), ...((ver && ver.notMet) || []).map(n => ({ where: 'criterion', problem: 'not met: ' + n }))]], ['reviewer', serious(rev && rev.issues)]]) {
      for (const i of items) {
        const text = plain(typeof i === 'string' ? i : `${i.where || ''}: ${i.problem || ''}`).slice(0, 300)
        if (found.length < LESSON_FINDINGS && !SPIN_INFRA.some(rx => rx.test(spinNorm(text)))) found.push({ attempt, by, text })
      }
    }
    if (ver && ver.gateExit !== 0 && !feedback.length) feedback.push({ severity: 'blocker', where: 'gate', problem: `speckit-gate.py exited ${ver.gateExit}`, fix: 'read the report the verifier wrote' })
    if (!ver) feedback.push({ severity: 'blocker', where: 'verify', problem: 'the verifier returned nothing', fix: 're-run verification' })
    if (tier === 'A' && !rev) feedback.push({ severity: 'blocker', where: 'review', problem: 'the reviewer returned nothing', fix: 'nothing to change for it: the next attempt reviews again' })
    if (!feedback.length) feedback.push({ severity: 'blocker', where: 'verify', problem: `the verifier refused without a blocker, a major or an unmet criterion`, fix: `read ${FEATURE_DIR(f)}/${REPORT} and resolve what it refuses` })
    if (ver) reviewRefusedAt = ver.pass && tier === 'A' && rev && serious(rev.issues).length ? attempt : 0  // a new report replaces the old
    if (spinRepeat(attempt)) break
  }
  if (!passedAt) {
    blocked.add(f.name)
    const out = { name: f.name, result: 'blocked', lastIssues: [...reviewerIssues, ...(feedback || []).filter(i => !reviewerIssues.includes(i))].slice(0, 5),
      ...(staleReport ? { because: `branch feat/${f.name} carries a PASS report that the gate refused` }
        : reviewRefusedAt ? { because: `branch feat/${f.name} carries a PASS report the tier A reviewer refused in attempt ${reviewRefusedAt}${reviewRefusedAt === MAX[tier] ? ' (its findings are lastIssues in docs/roadmap-history.md)' : ''}` } : {}) }
    if (completionBlock) out.because = `the completion gate, run again by the prover, exited ${exitText(completionBlock.completionExit)}, so the feature was not merged`
    // #4: stopped by the spin stop, the reason comes first and the other reasons that still hold follow it; the result stays blocked, never done
    if (spun) out.because = `spin stop: attempt ${spun.a} was refused the same way as attempt ${spun.k}: ` + plain(spun.sig).slice(0, 200) + (out.because ? '; ' + out.because : '')
    outcomes.push(out)
    log(spun ? `${f.name}: blocked by the spin stop at attempt ${spun.a}` : `${f.name}: blocked after ${MAX[tier]} attempts`)
    return
  }
  const doMerge = async () => {
    if (barrierRed || postMergeFailed || configStop) return { held: true }
    if (completionStop || testStop) return { held: true }
    const m00 = await agent(MERGE(f), { phase: 'Merge', label: `merge:${f.name}`, schema: VERIFY_FIRST ? MERGE_SCHEMA_F : MERGE_SCHEMA_RC, effort: effortFor('merge', f), ...modelFor('merge') })
    // the recheck's exit 2 is no verdict, whatever ok says, read before anything else reads the reply: nothing is counted as merged, merge-failed, retried by the next run
    const m0 = !VERIFY_FIRST && completionNoVerdict(m00) ? { ...m00, infrastructure: true } : m00  // a verify-first merger is never asked for the field
    spare(m0)  // counted for the run-wide breaker; a merge is never retried here
    const m = noVerdict(m0) ? { ok: false, notes: 'the merger returned no verdict (infrastructure): no verdict; verify main before retrying (it may or may not have moved)' } : m0
    // the merger ran config-guard.py before it merged and a key of docs/process/pipeline.json had changed (or it could not read the file): nothing was merged
    if (m && !m.ok && guardRefused(m)) return { ok: false, configEdited: true, guardExit: m.guardExit, notes: m.notes }
    // manager mode: the merger ran test-edit-guard.py after the main branch came in and it did not exit 0: nothing was merged, and nothing retries it
    if (testGuardRefused(m)) return { ok: false, testsEdited: true, testGuardExit: m.testGuardExit, notes: m.notes }
    // the merger ran the completion gate again before main came in and it refused the feature: nothing was merged, and nothing retries it
    if (!VERIFY_FIRST && m && !m.ok && completionRefused(m)) return { ok: false, completionRefused: true, completionExit: m.completionExit, notes: m.notes }
    if (m && m.ok) {
      const configUnclean = !guardClean(m)  // it says it merged, without a guard that exited 0: the merge cannot be undone here, so it is said and nothing more is merged
      const completionUnclean = !VERIFY_FIRST && m.ok && !completionClean(m)  // gate-first: it says it merged, without a recheck that exited 0 (verify-first merge replies carry none)
      const testUnclean = !testGuardClean(m)  // it says it merged, without an existing-test check that exited 0: said in the account; in manager mode nothing more is merged
      const edited = testUnclean ? testGuardFiles(m) : []
      const warned = gateWarnings(VERIFY_FIRST ? readyProve : m)
      const postFailed = !!A.postMerge && m.postMerge !== true  // anything but an explicit true is a failure: it is the safe reading
      // a failed push leaves the merge in place (the next push carries it) but must not vanish from the account
      const pushFailed = !!A.push && m.pushed !== true
      outcomes.push({ name: f.name, result: 'merged', attempt: passedAt, commit: m.commit, ...(/gate skipped/i.test(m.notes || '') ? { gateSkipped: true } : {}), ...(postFailed ? { postMergeFailed: true } : {}), ...(pushFailed ? { pushFailed: true } : {}), ...(completionUnclean ? { completionUnclean: true } : {}), ...(warned.length ? { gateWarnings: warned } : {}), ...(testUnclean ? { testGuardUnclean: true, ...(edited.length ? { testGuardFiles: edited } : {}) } : {}), ...(configUnclean ? { configUnclean: true } : {}) })
      mergedAt[f.name] = { before: m.before, after: m.commit }
      if (LESSONS && found.length) lessonFindings[f.name] = found
      log(`${f.name}: merged`)
      sinceBarrier.push(f.name)
      if (configUnclean) { configStop = f.name; log(`${f.name}: merged, but config-guard did not exit 0 (${m.guardExit === undefined ? 'no exit code was reported' : 'exit ' + plain(m.guardExit)})`) }
      if (completionUnclean) { completionStop = f.name; log(`${f.name}: merged, but the completion recheck did not exit 0 (exit ${exitText(m.completionExit)})`) }
      if (testUnclean && MANAGED) { testStop = f.name; log(`${f.name}: merged, but the existing-test check did not exit 0`) }
      if (postFailed) { postMergeFailed = f.name; log(`${f.name}: merged, but the post-merge command did not exit 0`) }
      else if (configUnclean) { /* nothing more runs on a main branch that may carry another gate */ }
      else if (BARRIER_EVERY && sinceBarrier.length >= BARRIER_EVERY) await runBarrier()
    }
    return m
  }
  const m = await withMergeLock(doMerge)
  if (m && m.held) { hold(f); return }
  if (m && m.ok) return
  blocked.add(f.name)
  if (m && m.configEdited) {
    // a decision for the person: the feature is blocked with the guard's own lines, and no builder is sent back to it
    // the guard names a file of the lessons store as `config-edited: file <path>:`; the account says which file, so nobody restores the wrong one
    const storeOnly = /config-edited: file /.test(m.notes || '') && !/config-edited: (?!file )/.test(m.notes || '')
    const what = storeOnly ? 'the lessons store (docs/process/lessons.json, docs/LESSONS.md)' : 'docs/process/pipeline.json'
    const why = `its branch changed ${what} (config-guard.py exit ${m.guardExit}): ${plain(m.notes || '').slice(0, 600)}`
    outcomes.push({ name: f.name, result: 'blocked', because: why, lastIssues: [{ severity: 'blocker', where: storeOnly ? 'docs/process/lessons.json' : 'docs/process/pipeline.json', problem: why, fix: storeOnly ? `restore the store files as ${MAIN} has them; only the run's recorder writes them; the feature was not merged` : `restore the file as ${MAIN} has it, or change it yourself on ${MAIN}; the feature was not merged` }] })
    log(`${f.name}: blocked (config-guard refused the merge)`)
    return
  }
  if (m && m.testsEdited) {
    // manager mode: the builder had to leave the guard at 0 and the verifier passed the feature anyway: for the person to read, never for the next builder
    const why = `the merger's existing-test check exited ${m.testGuardExit}: ${plain(m.notes || '').slice(0, 600)}`
    outcomes.push({ name: f.name, result: 'blocked', because: why, lastIssues: [{ severity: 'blocker', where: 'existing tests', problem: why, fix: 'read the files the guard lists; a test that already existed changes only in a REVOKED-TEST commit of its own; the feature was not merged' }] })
    log(`${f.name}: blocked (the existing-test check refused the merge)`)
    return
  }
  if (m && m.completionRefused) {
    // the verifier reported that the gate passed and the gate, run again, says otherwise: for the person to read, never for the next builder
    const why = `the completion gate, run again by the merger before ${MAIN} came in, exited ${exitText(m.completionExit)} while the verifier reported 0: ${plain(String(m.notes || '')).slice(0, 600)}`
    outcomes.push({ name: f.name, result: 'blocked', lastIssues: [{ severity: 'blocker', where: 'completion gate', problem: why, fix: 'read the gate\'s refused: lines; the feature was not merged' }], because: why })
    log(`${f.name}: blocked (the completion recheck refused the merge)`)
    return
  }
  outcomes.push({ name: f.name, result: 'merge-failed', notes: m ? m.notes : 'no result' })
  log(`${f.name}: merge failed`)
}

// The launching session reads only this returned line, so the rule for it travels with the line.
const MAIN_GATE_NOTE = 'The owner decides: report this and stop; do not repair the gate, edit docs/process/pipeline.json or relaunch.'
// R2: the gate runs once on main before the first dispatch, unless gate-facts.py already holds the proof for this tip (`proved`)
if (A.mainGate && !A.mainGate.proved) {
  const g = await agent(MAIN_GATE(), { phase: 'Barrier', label: 'barrier:main-gate', schema: BARRIER_SCHEMA, effort: effortFor('merge', { tier: 'B' }), ...modelFor('barrier') })
  const kind = barrierKind(g)
  if (kind !== 'green') {
    mainGateStop = kind
    outcomes.push({ name: 'main-gate', kind: 'main-gate', result: kind, failures: (g && g.failures) || [] })
    log(`main gate: ${kind === 'red' ? 'red before the first dispatch' : 'not-run'}`)
  }
}
await withMergeLock(runBarrier)

await parallel(Object.values(queues).map(q => async () => {
  for (const f of q) { try { await runFeature(f) } finally { resolve[f.name]() } }
}))

await withMergeLock(runBarrier)

// With one lane the first builder works in the owner's own tree: what it stashed may be the owner's uncommitted work,
// and an account that does not say so reads as lost work.
if (stashedBefore.length) outcomes.push({ name: 'stashed', stash: stashedBefore })  // told apart by `stash`, never by a name a feature can have

phase('Record')
const rec = await agent(RECORD(outcomes, LESSONS && Object.keys(lessonFindings).length ? lessonFindings : null), { phase: 'Record', label: 'record', schema: RECORD_SCHEMA, effort: effortFor('record', { tier: 'B' }), ...modelFor('record') })
const account = outcomes.map(o => o.stash
  ? `stashed: before ${o.stash.join(', ')} — uncommitted changes found in the shared tree are in git stash list ("left before feat/<name>"); none was carried into a branch`
  : o.kind === 'main-gate'
  ? (o.result === 'red' ? `main gate: red before the first dispatch — ${(o.failures || []).slice(0, 5).join('; ')}` : `main gate: not-run — ${(o.failures || []).slice(0, 5).join('; ') || 'the main-gate check returned nothing'}`) + ` | ${MAIN_GATE_NOTE}`
  : o.kind === 'barrier'
  ? `barrier: ${o.result} after ${o.after.join(', ')}${o.result === 'red' ? ' — ' + (o.failures || []).slice(0, 5).join('; ') : o.result === 'not-run' ? ' — ' + ((o.failures || []).slice(0, 5).join('; ') || 'the barrier returned nothing') : ''}`
  : o.kind === 'triage'
  ? `triage: ${o.result} (cycle ${o.cycle})${o.pushFailed ? ' [push failed]' : ''}${o.because ? ' — ' + o.because : ''}${o.items ? ' — ' + o.items.join('; ') : ''}`
  : `${o.name}: ${o.result}${o.attempt ? ' (attempt ' + o.attempt + ')' : ''}${o.gateSkipped ? ' [gate skipped: receipt]' : ''}${o.postMergeFailed ? ' [post-merge command failed]' : ''}${o.pushFailed ? ' [push failed]' : ''}${o.configUnclean ? ' [config-guard not clean]' : ''}${o.completionUnclean ? ' [completion gate not clean]' : ''}${o.testGuardUnclean ? (o.testGuardFiles && o.testGuardFiles.length ? ' [existing tests edited: ' + o.testGuardFiles.join(', ') + ']' : ' [existing-test check not clean]') : ''}${o.gateWarnings && o.gateWarnings.length ? ' [gate warnings: ' + o.gateWarnings.join(', ') + ']' : ''}${o.result === 'skipped' ? ' — depends on ' + o.because : o.because ? ' — ' + o.because : ''}`)
// RECORD's reply was discarded, so a record that did not happen (main not checked out, an uncommitted change in the way) left the account
// in nowhere: the returned lines carry no findings. Said, with what the owner would otherwise lose (review of 3.49.0).
if (runStopped) account.push(`infrastructure: stopped after ${runStopped.split(" ")[0]} roles ended with no verdict - ${[...new Set(noVerdictCauses)].slice(0, 3).join('; ') || 'no cause was given'}; nothing was refused`)
if (!(rec && rec.recorded)) {
  account.push('record: not written — docs/roadmap-history.md and ## Status were not updated by this run; what follows is the only copy of what is blocked or failed to merge')
  for (const o of outcomes.filter(o => o.result === 'blocked' && o.lastIssues))
    for (const i of o.lastIssues) account.push(`  ${o.name}: ${i.severity} ${i.where} — ${i.problem}`)
  for (const o of outcomes.filter(o => o.result === 'merge-failed')) account.push(`  ${o.name}: merge-failed — ${o.notes}`)
}
return account
