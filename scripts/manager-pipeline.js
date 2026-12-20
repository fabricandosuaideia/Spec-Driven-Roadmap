export const meta = {
  name: 'manager-pipeline',
  description: 'Manager mode: every section of a multi-section roadmap in build order — decompose it, deciding under the owner\'s delegation, then build it with roadmap-pipeline',
  whenToUse: 'Run with the args printed by spec-driven-roadmap scripts/plan-pipeline.py --manager, only when the owner asked for manager mode and delegated its decisions in writing',
  phases: [
    { title: 'Decompose', detail: 'a fresh agent runs Phase 2 for a section not yet decomposed, deciding every question under the delegation and marking each decision as the manager\'s' },
    { title: 'Plan', detail: 'a fresh agent runs plan-pipeline.py for the section and returns its args' },
    { title: 'Build', detail: 'roadmap-pipeline.js as a child workflow: builder, prover, verifier, reviewer, merger, barrier, record' },
    { title: 'Final', detail: 'the seed refreshes ## Status; the run and every decision the manager made are recorded' },
  ],
}

// Shipped by spec-driven-roadmap: manager mode (references/manager-mode.md). A manager that is a
// conversation grows with every section it runs — on a measured multi-agent build the coordinator
// went from 41k to 88k tokens of context in 25 turns — and is compacted, which is where a mission
// gets lost. This manager is a script: its mission is the code below and the files on disk, every
// agent it starts is fresh and reads only what its role needs, and the session that launched it
// receives one line per section.
//
// args (from plan-pipeline.py --manager): { project, skillDir, specKit: { specsDir, report }, statusPath,
//   mainBranch, pipelineScript, model?, decomposeModel?, autonomy?, delegation, delegatedOn, stopAt[],
//   sectionsPerRun, effort: { decompose, plan, final },
//   sections: [{ slug, roadmap, txt, dependsOn[], decomposed, pending[], doubtful{} }],   (build order)
//   barrierPending?: { base, head } }
// `barrierPending` is set when code reached the main branch after the last green barrier: a finished
// section is then not "already done" until the barrier it owes has run, because the next section would be
// built on a main branch nobody proved.
// `doubtful` lists features the Spec Kit completion gate cannot decide (a report it refuses, or a pending
// feature a finished one depends on). They are the owner's to classify in pipeline.json's
// `featureStatus`; until then the section is not built, and neither is anything depending on it.

const A = args || {}
// MINOR-6 of the review of manager mode: a project path with a space or a quote broke every `git -C ${P}` and `--root ${P}` of every prompt. `P` and `SKILL` hold the path as
// ONE shell word (a path of plain characters is unchanged, any other is single-quoted with each ' written '\''); a comparison uses `RAW_P`.
const Q = s => /^[A-Za-z0-9_@%+=:,.\/-]+$/.test(String(s)) ? String(s) : "'" + String(s).replace(/'/g, "'\\''") + "'"
// a thrown message or an agent's line goes into the account: a control character in it is printed as an escape (data, never a terminal sequence)
const plain = s => String(s).replace(/[^\x20-\x7e]/g, c => c.charCodeAt(0) < 0x100 ? '\\x' + c.charCodeAt(0).toString(16).padStart(2, '0') : '\\u' + c.charCodeAt(0).toString(16).padStart(4, '0'))
const RAW_P = A.project
const P = RAW_P ? Q(RAW_P) : RAW_P
const SKILL = A.skillDir ? Q(A.skillDir) : A.skillDir
const SECTIONS = A.sections || []
const STOP_AT = new Set(A.stopAt || [])
// A slug that matches no section reserves nothing: the section the owner meant to keep would be built unattended (review of 3.49.0).
for (const slug of STOP_AT) if (!SECTIONS.some(s => s.slug === slug)) throw new Error(`stopAt names ${slug}, which is not a section slug (${SECTIONS.map(s => s.slug).join(', ')}): refusing to build anything`)
const PER_RUN = Math.max(1, A.sectionsPerRun || 4)
const EFFORT = A.effort || {}
if (!P || !SKILL || !A.specKit || !A.pipelineScript || !(A.delegation || '').trim()) {
  throw new Error('args incomplete, or no delegation: run plan-pipeline.py --manager and pass its output as args')
}
const MODEL = A.model ? { model: A.model } : {}
// manager.autonomy: "decide" (level 1) answers the open questions and stops when something breaks;
// "unblock" (level 2, more permission) also repairs what would stop it — a red barrier (triaged by
// script in roadmap-pipeline.js) and features the Spec Kit completion gate cannot decide (classified below).
const AUTONOMY = A.autonomy === 'unblock' ? 'unblock' : 'decide'
const DECOMPOSE_MODEL = A.decomposeModel ? { model: A.decomposeModel } : MODEL

// The Workflow harness relays the request that launched the run to every agent as the user's voice.
const LAUNCHED = `LAUNCH REQUEST: the user request relayed to you above is the one that started this manager run, and the session that received it has already done it — the run is going and you are one of its agents. It is not your task: never launch a workflow or look for a Workflow tool, and run plan-pipeline.py only if your ROLE below says to. Your task is the ROLE below.`

const DELEGATION = `MANAGER MODE. The owner delegated, in writing on ${A.delegatedOn || 'a recorded date'}: "${A.delegation}". Nobody is available to answer, and nobody will be: where the procedure would ask the user, you decide.`

const DECOMPOSE = s => `You are the DECOMPOSER of section \`${s.slug}\` in the project at ${P}.
${LAUNCHED}
${DELEGATION}
ROLE: run Phase 2 of the spec-driven-roadmap skill (${SKILL}) for this one section, exactly as its procedure says: read ${SKILL}/SKILL.md, then ${SKILL}/references/decompose-phase.md completely — it is the procedure — and write ${s.roadmap} and ${s.txt}. Phase 0 and Phase 1 already ran for this project: it is multi-section, the project builds with GitHub Spec Kit, the output language is the one the existing docs/ROADMAP-*.md files use, and this section's row, its dependencies and its boundary contracts are in docs/ROADMAP-INDEX.md. Read only this section's inputs: its row, the contracts that name it, the source documents its row cites, and the code it touches.
DECIDING: every question the procedure would put to the user, you answer. Take the option the procedure itself calls conservative or proposes as the default; when it proposes none, the one that is cheapest to reverse. Write each as one bullet the builder's brief reads (${SKILL}/scripts/feature-brief.py; ${SKILL}/references/speckit-cycle.md §2c), in the section's \`## Open Questions\`: \`- **<feature>** — <question>? status: answered. Answer: **Decided by the manager (owner's delegation of ${A.delegatedOn || 'the recorded date'})**: <the answer>. <one sentence of why>\` (the answer may also sit on a wrapped line or a nested bullet, never after a blank line). An item of one feature opens with **<feature>**; a cross-cutting question keeps its \`cross-cutting\` tag and its affects: line (decompose-phase.md Step 7a); either way an answered item carries Answer: as above. An item of a feature that neither opens with **<feature>** nor carries an affects: line, or an answered one with no Answer:, stops that feature's builder before it starts. The owner reviews every one of these later, and an answer not marked this way is indistinguishable from one the owner gave. Never leave a question open: a section built unattended has nobody to ask. The Cross-Cutting Decisions ledger in docs/ROADMAP-INDEX.md follows the same marking rule (its rows keep the forms of decompose-phase.md Step 7a).
Then run python3 ${SKILL}/scripts/check-roadmap.py --root ${P} and fix what it fails in this section's files until it reports 0 failed. On ${A.mainBranch}, commit only this section's files and docs/ROADMAP-INDEX.md, message "docs(roadmap-${s.slug}): decompose (manager mode)".
Reply ok (true only when the files are committed and the linter reports 0 failed), features (the names in build order), decided (one line per decision: the question, then the answer).`

const CLASSIFY = s => `You are the CLASSIFIER of section \`${s.slug}\` in the project at ${P}, manager mode at level unblock.
${LAUNCHED}
${DELEGATION}
The Spec Kit completion gate cannot decide these features: ${JSON.stringify(s.doubtful)}. For each, read its report under specs/<name>/ in full, run python3 ${SKILL}/scripts/speckit-gate.py status <name> --root ${P}, read its entry in ${s.roadmap}, and decide:
- done — the report shows the feature finished and verified by someone other than its builder, and only the report's shape is what the gate cannot read;
- build — anything else: a FAIL verdict, a criterion not met, no independent verification, or you are not sure. Rebuilding finished work costs an attempt that anyone can see; calling unfinished work done leaves a hole nothing ever revisits. When in doubt, build.
Never edit a report. Write your decisions into docs/process/pipeline.json under "featureStatus" (add only these features, change nothing else) and commit on ${A.mainBranch}, message "chore(process): classify doubtful features of ${s.slug} (manager mode)".
Reply ok (true only when that commit exists) and decided (one line each: feature → done or build, Decided by the manager (owner's delegation of ${A.delegatedOn || 'the recorded date'}): why).`

// 3.47.0, from a real project: 12 of 57 planner replies (Haiku) were unusable, and every one blocked its section and the
// sections after it. Eight parsed as objects that DESCRIBE the output ({"note":"stdout copied verbatim from /tmp/..."},
// {"status":"ran on branch main, exit 0"}) and JSON.parse accepts those; four were not JSON. What the child pipeline needs
// from the args is checked here, the planner is asked again with the reason, and a block names what was missing.
const ARGS_NEEDED = ['project', 'skillDir', 'specKit', 'statusPath', 'mainBranch', 'gate', 'lanes', 'worktreeRoot', 'effort', 'maxAttempts', 'features']
const PLAN_TRIES = 3
const ARGS_ALWAYS = ['gateOrder', 'mergeGate', 'verifier', 'selfMutate', 'hardware', 'noVerdict', 'gateExpect', 'spinStop']
// The review of 3.47.0 ran a reply that dropped keys the check did not name (the recorder got `status-block.py undefined`)
// and one that carried another section's plan, which the child then built; both are refused here. `barrierGate` is always
// printed, null when there is none, so its absence means a dropped key; `postMerge` is printed only when set and cannot be
// told from a dropped one.
// `mainGate` is the one key plan-pipeline.py leaves out on purpose (only when the owner set it to false), so its absence cannot be told from a
// dropped key by the args alone: the planner also says, from the stdout FILE, whether the key is there (`mainGateKey`), and the two must agree.
// LIMIT, documented and not closed: `mainGateKey` is the planner's own word. A planner that drops the key AND says `false` passes this check (nothing
// in the manager reads the stdout file); the cross-check catches a planner that drops it by accident and says what the file has, not one that lies.
const argsProblem = (o, s, p = {}) => {
  if (!o || typeof o !== 'object' || Array.isArray(o)) return 'it is not a JSON object'
  const lacks = ARGS_NEEDED.filter(k => o[k] === undefined || o[k] === null || o[k] === '')
  if (!('barrierGate' in o)) lacks.push('barrierGate')
  // plan-pipeline.py always prints these; an LLM planner that drops one turns the lever off in silence (selfMutate, verifier, hardware, noVerdict, gateExpect and spinStop print null when unset)
  for (const k of ARGS_ALWAYS) if (!(k in o)) lacks.push(k)
  if (lacks.length) return `it lacks ${lacks.join(', ')}`
  if (typeof p.mainGateKey !== 'boolean') return 'its mainGateKey is not true or false (it says whether the stdout file has a "mainGate" key)'
  if (('mainGate' in o) !== p.mainGateKey) return p.mainGateKey ? 'it lacks mainGate, which the stdout file carries (a dropped key turns the main-gate check off in silence)' : 'it carries a mainGate that the stdout file does not have'
  // the child refuses the same two things (roadmap-pipeline.js, top): a plan that fails them would only come back as 'blocked - the pipeline did not run'
  if ('mainGate' in o && (!o.mainGate || typeof o.mainGate !== 'object' || o.mainGate.kind !== 'gate')) return `its mainGate is not an object with kind "gate": the main gate is always the confirmed gate command run with --kind gate`
  if ('mainGate' in o && o.mainGate.command !== o.gate) return `its mainGate.command is not its gate (${JSON.stringify(o.mainGate.command)} against ${JSON.stringify(o.gate)}): that text is quoted into the main gate's prompt, so it must be the confirmed gate and nothing else`
  if (o.project !== RAW_P) return `its project is ${o.project}, not ${RAW_P}`
  const other = (Array.isArray(o.features) ? o.features : []).filter(f => !f || f.roadmap !== s.roadmap).map(f => f && f.name)
  if (other.length) return `it plans features of another roadmap than ${s.roadmap}: ${other.join(', ')}`
  // plan-pipeline.py prints `features: []` with `barrierPending` when only a barrier is owed, and the child pipeline runs it
  return Array.isArray(o.features) && (o.features.length || o.barrierPending) ? '' : 'features is not a list with at least one feature'
}

const PLAN = (s, why) => `You are the PLANNER of section \`${s.slug}\` in the project at ${P}.
${LAUNCHED}
ROLE: on ${A.mainBranch}, first re-seed the constitution (the ledger grows with every section decomposed, and the child pipeline refuses a constitution that is out of date): run python3 ${SKILL}/scripts/speckit-seed.py constitution --root ${P}; it prints \`unchanged\` when nothing needed to change, and when git -C ${P} status --porcelain -- .specify/memory/constitution.md prints anything commit exactly that file, message "chore(spec-kit): re-seed constitution", and say reseeded=true. Then run python3 ${SKILL}/scripts/plan-pipeline.py --root ${P} --roadmap ${s.roadmap} with its stdout to a temporary file and its stderr to another, and keep its exit code. Change nothing else.
Reply reseeded, exitCode, line (what it printed to stderr, verbatim: one line, or two when a barrier is owed), argsJson (the whole stdout, verbatim — it is JSON; empty when the exit code is not 0) and mainGateKey (true when that stdout file has a "mainGate" key, false when it has none: run grep -c '"mainGate"' on the file itself, never answer from memory of what you pasted).${why ? `
A previous reply of yours was rejected because ${why}. argsJson must be the CONTENT of the stdout file itself — read it with cat and paste it whole — never a description of it, its path or a status.` : ''}`

const FINAL = (lines, decisions) => `You are the FINAL agent of a manager run in the project at ${P}.
${LAUNCHED}
1. Run the spec-driven-roadmap seed: ${SKILL}/references/seed-phase.md, Steps 1-7, entering by its third trigger. This is manager mode: at Step 7 stop — Step 8's question has nobody to answer it.
2. Write the account below to a temporary file outside the project, then run: python3 ${SKILL}/scripts/status-block.py ${A.statusPath} --last-run "<one line: manager run — sections built, blocked, stopped, and why it stopped>" --note <that file>. Delete the file.
3. On ${A.mainBranch}, commit what steps 1 and 2 wrote, message "docs: manager run".
Reply recorded (true only when that commit exists) and summary (one line).
THE ACCOUNT — the run's lines, then every decision the manager made, for the owner to review:
${JSON.stringify({ lines, decisions }, null, 1)}`

const DECOMPOSE_SCHEMA = { type: 'object', properties: { ok: { type: 'boolean' }, features: { type: 'array', items: { type: 'string' } }, decided: { type: 'array', items: { type: 'string' } } }, required: ['ok', 'features', 'decided'] }
// Review of manager mode (R4, MAJOR-2): the classifier writes docs/process/pipeline.json and commits it on the main branch, and the runners read the gate, `confirmed`,
// `mergeGate` and every other key from there. It is told to add featureStatus entries and nothing else; nothing checked it. A fresh agent notes the main branch's tip
// BEFORE the classifier runs and another runs config-guard.py AFTER it (`--allow featureStatus`, the one key the classifier owns), so the verdict is not the classifier's own word
// and not that of an agent that read the reports it was classifying. A commit the guard refuses is not trusted and the run stops before it builds anything.
const MAIN_TIP = s => `You are a RECORDER in a manager run, for section \`${s.slug}\` of the project at ${P}.
${LAUNCHED}
ROLE: run git -C ${P} rev-parse refs/heads/${A.mainBranch} and reply sha: the 40 hexadecimal characters it printed, copied from its output, nothing else. You change nothing.`
const CLASSIFY_GUARD = (s, before) => `You are the CONFIG CHECKER of section \`${s.slug}\` in the project at ${P}. A classifier has just committed on ${A.mainBranch}.
${LAUNCHED}
ROLE: run python3 ${SKILL}/scripts/config-guard.py check --root ${P} --base ${before} --head refs/heads/${A.mainBranch} --allow featureStatus — and reply guardExit: its exit code, as the script returned it, never through a pipe (0 is the only clean one), and lines: the lines it printed that begin "refused:", verbatim, at most 10. You read, you run that one command, you change nothing and you decide nothing: a classifier may change featureStatus and no other key of docs/process/pipeline.json.`
// #14: before a section is planned, destructive-scan.py reads its roadmap and the plan and task list of each pending feature (inside code only) for five
// kinds of destructive step; a hit the delegation does not name (`destructive: <kind>`) stops the section for the owner. After the child pipeline the same
// command over the merged features' files is reported, never a stop. The script decides, not the recorder, and its reply is checked for shape (fails closed).
// LIMIT, declared: a plan or task list written during the build is read only after it, and a recorder can still forge a consistent JSON.
const FEATURE_NAME = /^[a-z0-9][a-z0-9-]*$/
const SCAN_SHOWN = 5
const scanPaths = names => names.flatMap(f => [`specs/${f}/plan.md`, `specs/${f}/tasks.md`])
const SCAN = (s, label, paths) => `You are a RECORDER in a manager run, for section \`${s.slug}\` of the project at ${P} (${label}).
${LAUNCHED}
ROLE: run python3 ${SKILL}/scripts/destructive-scan.py --root ${P} --delegation --json ${Q(s.roadmap)} ${paths.map(x => '--if-present ' + Q(x)).join(' ')} — and reply exitCode: its exit code, as the script returned it, never through a pipe, and json: what it printed on stdout, verbatim (one JSON object; empty when it printed nothing). You run that one command, you change nothing and you decide nothing.`
const SCAN_SCHEMA = { type: 'object', properties: { exitCode: { type: 'integer' }, json: { type: 'string' } }, required: ['exitCode', 'json'] }
// [which, parsed]: `which` is '' only when every shape check holds (a skipped command or a cheap forgery is refused).
const scanRead = (r, s, paths) => {
  if (!r || typeof r !== 'object') return ['no reply', null]
  if (r.exitCode !== 0) return [`destructive-scan.py exit ${plain(r.exitCode)}`, null]
  let j = null
  try { j = JSON.parse(r.json) } catch (e) { return ['its JSON does not parse', null] }
  if (!j || typeof j !== 'object' || Array.isArray(j)) return ['its JSON is not one object', null]
  if (!(Array.isArray(j.scanned) && j.scanned.includes(s.roadmap))) return [`it does not list ${s.roadmap} as scanned`, null]
  const absent = Array.isArray(j.absent) ? j.absent : []
  const lost = paths.filter(x => !j.scanned.includes(x) && !absent.includes(x))
  if (lost.length) return [`it lists ${lost.map(plain).join(', ')} neither as scanned nor as absent`, null]
  if (!Number.isInteger(j.uncovered)) return ['its uncovered count is not an integer', null]
  if (!(Array.isArray(j.hits) && j.hits.every(h => h && typeof h === 'object') && j.uncovered === j.hits.filter(h => !h.covered).length)) return ['its uncovered count does not match its hits', null]
  return ['', j]
}
const scanList = (hits, sep) => hits.slice(0, SCAN_SHOWN).map(h => `${plain(h.path)}:${plain(h.line)}${sep}${plain(h.class)}`).join(', ') + (hits.length > SCAN_SHOWN ? `, and ${hits.length - SCAN_SHOWN} more` : '')
const TIP_SCHEMA = { type: 'object', properties: { sha: { type: 'string' } }, required: ['sha'] }
const GUARD_SCHEMA = { type: 'object', properties: { guardExit: { type: 'number' }, lines: { type: 'array', items: { type: 'string' } } }, required: ['guardExit', 'lines'] }
const CLASSIFY_SCHEMA = { type: 'object', properties: { ok: { type: 'boolean' }, decided: { type: 'array', items: { type: 'string' } } }, required: ['ok', 'decided'] }
const PLAN_SCHEMA = { type: 'object', properties: { reseeded: { type: 'boolean' }, exitCode: { type: 'number' }, line: { type: 'string' }, argsJson: { type: 'string' }, mainGateKey: { type: 'boolean' } }, required: ['exitCode', 'line', 'argsJson', 'mainGateKey'] }
const FINAL_SCHEMA = { type: 'object', properties: { recorded: { type: 'boolean' }, summary: { type: 'string' } }, required: ['recorded', 'summary'] }

const lines = []
const decisions = []
const blockedSections = new Set()
let built = 0
let stopped = null
let barrierOwed = !!A.barrierPending

for (const s of SECTIONS) {
  if (STOP_AT.has(s.slug)) { stopped = `${s.slug} needs the owner (stopAt)`; break }
  if (s.decomposed && !(s.pending || []).length && !barrierOwed) { lines.push(`${s.slug}: already done`); continue }
  const bad = (s.dependsOn || []).find(d => blockedSections.has(d))
  if (bad) { blockedSections.add(s.slug); lines.push(`${s.slug}: skipped — depends on ${bad}, which did not finish`); log(`${s.slug}: skipped`); continue }
  const doubt = Object.keys(s.doubtful || {})
  if (doubt.length && AUTONOMY === 'unblock') {
    const tip = await agent(MAIN_TIP(s), { phase: 'Plan', label: `tip:${s.slug}`, schema: TIP_SCHEMA, effort: EFFORT.plan, ...MODEL })
    const before = tip && typeof tip.sha === 'string' && /^[0-9a-f]{40}$/.test(tip.sha.trim()) ? tip.sha.trim() : null
    if (!before) { blockedSections.add(s.slug); lines.push(`${s.slug}: needs the owner — the tip of ${A.mainBranch} could not be noted before classifying ${doubt.join(', ')}, so nothing was classified`); continue }
    const c = await agent(CLASSIFY(s), { phase: 'Plan', label: `classify:${s.slug}`, schema: CLASSIFY_SCHEMA, effort: EFFORT.decompose, ...DECOMPOSE_MODEL })
    if (c && c.ok) {
      const g = await agent(CLASSIFY_GUARD(s, before), { phase: 'Plan', label: `guard:${s.slug}`, schema: GUARD_SCHEMA, effort: EFFORT.plan, ...MODEL })
      if (!(g && g.guardExit === 0)) {
        // the commit is NOT trusted and nothing is built; the manager never resets the main branch for the owner
        const why = g && Number.isInteger(g.guardExit) ? `config-guard.py exit ${g.guardExit}` : 'config-guard.py was not run or its exit code was not reported'
        lines.push(`${s.slug}: stopped — the classifier changed docs/process/pipeline.json beyond featureStatus (${why}): ${((g && g.lines) || []).slice(0, 10).map(plain).join(' | ') || 'no line was reported'}`)
        lines.push(`  ${s.slug} ${A.mainBranch} was at ${before} before the classifier ran and its commit is NOT trusted: nothing was built. To undo it, review git -C ${P} log ${before}..${A.mainBranch} and, if nothing else was committed meanwhile, reset ${A.mainBranch} to ${before} yourself`)
        blockedSections.add(s.slug)
        stopped = `the classifier of ${s.slug} changed docs/process/pipeline.json beyond featureStatus: read ${A.mainBranch} before anything runs again`
        break
      }
      for (const x of c.decided || []) decisions.push(`${s.slug}: ${x}`)
    } else { blockedSections.add(s.slug); lines.push(`${s.slug}: needs the owner — classifying ${doubt.join(', ')} did not finish`); continue }
  } else if (doubt.length) { blockedSections.add(s.slug); lines.push(`${s.slug}: needs the owner — the gate cannot decide ${doubt.join(', ')}; classify each in featureStatus`); log(`${s.slug}: needs the owner`); continue }
  if (built >= PER_RUN) { stopped = `sectionsPerRun (${PER_RUN}) reached — launch again to continue`; break }

  let d = null
  if (!s.decomposed) {
    d = await agent(DECOMPOSE(s), { phase: 'Decompose', label: `decompose:${s.slug}`, schema: DECOMPOSE_SCHEMA, effort: EFFORT.decompose, ...DECOMPOSE_MODEL })
    if (!d || !d.ok) { blockedSections.add(s.slug); lines.push(`${s.slug}: blocked — decomposition did not finish`); log(`${s.slug}: decomposition failed`); continue }
    for (const x of d.decided || []) decisions.push(`${s.slug}: ${x}`)
    log(`${s.slug}: decomposed, ${(d.features || []).length} features, ${(d.decided || []).length} decisions`)
  }

  // #14, before the plan: the features decomposed in this run, else the section's pending ones
  const scanNames = d ? d.features : (s.pending || [])
  const badName = Array.isArray(scanNames) ? scanNames.find(f => typeof f !== 'string' || !FEATURE_NAME.test(f)) : 'the feature list'
  if (badName !== undefined) { blockedSections.add(s.slug); lines.push(`${s.slug}: needs the owner — the destructive-step scan could not be read: feature name ${plain(badName)} is not a roadmap name`); log(`${s.slug}: needs the owner`); continue }
  const scanBefore = scanPaths(scanNames)
  const scan = await agent(SCAN(s, 'before the plan', scanBefore), { phase: 'Plan', label: `scan:${s.slug}`, schema: SCAN_SCHEMA, effort: EFFORT.plan, ...MODEL })
  const [unread, scanned] = scanRead(scan, s, scanBefore)
  if (unread) { blockedSections.add(s.slug); lines.push(`${s.slug}: needs the owner — the destructive-step scan could not be read: ${unread}`); log(`${s.slug}: needs the owner`); continue }
  const uncovered = scanned.hits.filter(h => !h.covered)
  if (scanned.uncovered > 0) { blockedSections.add(s.slug); lines.push(`${s.slug}: needs the owner — destructive step(s) the delegation does not name: ${scanList(uncovered, ' ')}`); log(`${s.slug}: needs the owner`); continue }

  let pargs = null, p = null, why = ''
  for (let t = 0; t < PLAN_TRIES && !pargs; t++) {
    p = await agent(PLAN(s, why), { phase: 'Plan', label: `plan:${s.slug}`, schema: PLAN_SCHEMA, effort: EFFORT.plan, ...MODEL })
    if (!(p && p.exitCode === 0)) break  // plan-pipeline.py's own refusal is its answer, not a copy that went wrong
    let o = null
    try { o = JSON.parse(p.argsJson) } catch (e) { why = 'it is not valid JSON'; continue }
    why = argsProblem(o, s, p)
    if (!why) pargs = o
  }
  if (!pargs) {
    if (p && p.exitCode === 1 && / 0 to build /.test(p.line || '')) { lines.push(`${s.slug}: already done`); continue }
    blockedSections.add(s.slug)
    lines.push(`${s.slug}: blocked — ${p && p.exitCode === 0 ? `the planner's reply was unusable after ${PLAN_TRIES} tries: ${why}` : `planning failed: ${p ? p.line : 'no result'}`}`)
    continue
  }

  built++
  let out, raw, ran = true
  // managerMode lets a builder correct a test asserting behaviour the owner revoked, and makes the
  // verifier check every test change; option C, run by a person, never gets it.
  try { raw = await workflow({ scriptPath: A.pipelineScript }, { ...pargs, managerMode: true, autonomy: AUTONOMY }) } catch (e) { ran = false; lines.push(`${s.slug}: blocked — the pipeline stopped with an error: check ${A.mainBranch} before re-running (it may have merged features): ${plain((e && e.message) || e)}`) }
  // The child returns one text line per outcome. Anything else is read as no account at all, and said so: a result the manager
  // cannot read must not block its section silently (a line that is not text used to crash the run before its final record).
  out = Array.isArray(raw) && raw.every(l => typeof l === 'string') ? raw : []
  if (ran && !out.length) lines.push(`${s.slug}: blocked — the pipeline returned ${Array.isArray(raw) ? (raw.length ? 'lines that are not text' : 'no lines') : raw == null ? 'nothing' : 'a ' + typeof raw}, so what it merged is unknown: read git log on ${A.mainBranch}`)
  // The run's own lines are read by their exact shape: a feature called `barrier` writes `barrier: merged (attempt 1)`.
  const isBarrier = l => /^barrier: (green|red|not-run) after /.test(l)
  // a barrier that could not run proves nothing: it stays owed, and the run stops below
  const lastBarrier = [...out].reverse().find(isBarrier)
  // owed until a barrier ran green (a not-run or red one stops the run below, so nothing reads the flag after it)
  if (lastBarrier && lastBarrier.startsWith('barrier: green')) barrierOwed = false
  // A feature line is `<name>: <result>`, so the match is anchored: barrier and triage lines carry test names and failure
  // text (`…: skipped rows`, `…: merged_totals`), and an unanchored one counted them as features (review of 3.47.0).
  const merged = out.filter(l => /^[^\s:]+: merged\b/.test(l)).length
  const unfinished = out.filter(l => !isBarrier(l) && /^[^\s:]+: (blocked|skipped|held|merge-failed|not-run)\b/.test(l))
  const postMergeFailed = out.find(l => /^[^\s:]+: merged\b.*\[post-merge command failed\]/.test(l))
  // the child merged a feature without a config-guard.py that exited 0: main may carry another gate, and the next section would be built and judged by it
  const configUnclean = out.find(l => /^[^\s:]+: merged\b.*\[config-guard not clean\]/.test(l))
  // #9 point 5: the child merged a feature whose completion recheck was not clean: the next section must not be built on it
  const completionUnclean = out.find(l => /^[^\s:]+: merged\b.*\[completion gate not clean\]/.test(l))
  // VERIFIER-LAPSES: the child merged a feature whose existing-test check (test-edit-guard.py, run by its merger) was not clean: the next section must not be built on it
  const testUnclean = out.find(l => /^[^\s:]+: merged\b.*\[(existing tests edited: [^\]]*|existing-test check not clean)\]/.test(l))
  // The last barrier line decides: at level unblock a red barrier can be repaired and run again
  // green, and a real run stopped on the first, red line after its triage had fixed the cause.
  const red = lastBarrier
  const stillRed = red && red.startsWith('barrier: red') ? red : null
  const barrierNotRun = red && red.startsWith('barrier: not-run') ? red : null
  // the child's R2 line: the main branch was red or unproven before anything was built
  const mainGate = out.find(l => l.startsWith('main gate: '))
  const triaged = out.filter(l => /^triage: (repaired|not enough|stopped) \(cycle \d+\)/.test(l))
  if (out.length) lines.push(`${s.slug}: ${merged} merged${unfinished.length ? ', ' + unfinished.length + ' not finished (' + unfinished.map(l => l.split(':')[0]).join(', ') + ')' : ''}${stillRed || barrierNotRun ? ' — ' + (stillRed || barrierNotRun) : ''}`)
  // #14, after the build: the merged features' plans and task lists exist now; what they hold is reported, never a stop
  const mergedNames = out.filter(l => /^[^\s:]+: merged\b/.test(l)).map(l => l.split(':')[0])
  if (mergedNames.length) {
    const afterBad = mergedNames.find(f => !FEATURE_NAME.test(f))
    if (afterBad !== undefined) lines.push(`${s.slug}: the destructive-step scan after the build could not be read: feature name ${plain(afterBad)} is not a roadmap name`)
    else {
      const scanAfter = scanPaths(mergedNames)
      const sa = await agent(SCAN(s, 'after the build', scanAfter), { phase: 'Plan', label: `scan-after:${s.slug}`, schema: SCAN_SCHEMA, effort: EFFORT.plan, ...MODEL })
      const [afterUnread, afterScan] = scanRead(sa, s, scanAfter)
      if (afterUnread) lines.push(`${s.slug}: the destructive-step scan after the build could not be read: ${afterUnread}`)
      else if (afterScan.hits.length) lines.push(`${s.slug}: built with destructive step(s): ${scanList(afterScan.hits, ': ')}`)
    }
  }
  for (const t of triaged) lines.push(`  ${s.slug} ${t}`)
  // what a builder stashed and a push that failed are the owner's to know; the child says them, the manager passes them on
  for (const l of out.filter(l => l.startsWith('stashed: before ') || /^[^\s:]+: merged\b.*(\[push failed\]|\[gate warnings:)/.test(l))) lines.push(`  ${s.slug} ${l}`)
  // and a record that was not written takes its blocked features' last issues with it: the child lists them under its line
  const rec = out.findIndex(l => l.startsWith('record: not written'))
  if (rec >= 0) for (const l of [out[rec], ...out.slice(rec + 1).filter(l => l.startsWith('  '))]) lines.push(`  ${s.slug} ${l.trim()}`)
  if (!out.length || unfinished.length) blockedSections.add(s.slug)
  if (mainGate) { lines.push(`  ${s.slug} ${mainGate}`); stopped = `the main branch is red or unproven before ${s.slug}`; break }
  // the child stopped because consecutive agents gave no verdict (a usage limit, a server error): the next section would only repeat it
  const infraStop = out.find(l => l.startsWith('infrastructure: stopped '))
  if (infraStop) { lines.push(`  ${s.slug} ${infraStop}`); stopped = `${s.slug} stopped for infrastructure — ${infraStop.slice('infrastructure: stopped '.length)}`; break }
  if (stillRed) { stopped = `the barrier is red after ${s.slug}`; break }
  if (barrierNotRun) { stopped = `the barrier could not run after ${s.slug}`; break }
  // The child held what followed a failed post-merge command and ran no barrier; the next section would be built on an
  // environment out of step with the code (handover-prompt.md Step 10 says nothing runs after it).
  if (configUnclean) { stopped = `config-guard did not pass after ${configUnclean.split(':')[0]}, in ${s.slug}: read docs/process/pipeline.json on ${A.mainBranch} before anything runs again`; break }
  if (completionUnclean) { stopped = `the completion gate was not clean when the merger ran it for ${completionUnclean.split(':')[0]}, in ${s.slug}: read that feature's report on ${A.mainBranch} before anything runs again`; break }
  if (testUnclean) { stopped = `the existing-test check was not clean when the merger ran it for ${testUnclean.split(':')[0]}, in ${s.slug}: read its branch's test changes on ${A.mainBranch} before anything runs again`; break }
  if (postMergeFailed) { stopped = `the post-merge command failed after ${postMergeFailed.split(':')[0]}, in ${s.slug}`; break }
}

phase('Final')
if (stopped) lines.push(`stopped: ${stopped}`)
const fin = await agent(FINAL(lines, decisions), { phase: 'Final', label: 'final', schema: FINAL_SCHEMA, effort: EFFORT.final, ...MODEL })
lines.push(`decisions made by the manager: ${decisions.length}${fin && fin.recorded ? ' — recorded in docs/roadmap-history.md' : ' — NOT recorded; they are listed in this run\'s result'}`)
if (!(fin && fin.recorded)) lines.push(...decisions)
return lines
