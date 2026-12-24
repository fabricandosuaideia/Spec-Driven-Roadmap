# Manager Mode — The Whole Backlog, Unattended, on the Owner's Delegation

An additional way of working, beside the seed's options A, B and C. Those build one roadmap and stop
at its end, because the seam between two sections is where a person re-plans. Manager mode is for an
owner who has decided nobody will be there: it takes every section still to do, in build order, and
for each one decomposes it, deciding what would otherwise be asked, and builds it with option C's
pipeline — section after section, until the backlog ends, a section the owner reserved comes up, or
something breaks that it must not build on.

**Claude Code only**: it is a Workflow script (`scripts/manager-pipeline.js`), and the Workflow tool
exists nowhere else. **Experimental**: first run on a real project on 2026-09-29. It walks
`docs/ROADMAP-INDEX.md`'s sections; a single-section project is one section, `docs/ROADMAP.md`, which
gets the same autonomy without the decomposing.

## Two levels — how much permission the owner gives

Like running an agent with narrower or wider permissions, the owner picks how far the manager may go
without them (`manager.autonomy` in `pipeline.json`):

- **`decide` — level 1, the default.** It answers the open questions itself (marked as its own), and
  in its builds it may update an existing test that asserts what the feature's spec changes. What breaks is left to the owner: a red
  batch barrier **stops** the run; a feature the Spec Kit completion gate cannot decide, or one that did not finish, holds its
  section and everything that depends on it, which **wait** for the owner while independent sections still run.
- **`unblock` — level 2, more permission.** Everything level 1 does, and it also **repairs what
  would stop it**:
  - **A red barrier is triaged, not just reported.** For each failing test `scripts/triage-probe.py`
    runs it on the main branch as it was before the merges being judged and as it is now: *regression*
    (it names the merged feature that broke it, by bisection — or none, when it broke after every merge), *preexisting* (it failed before them
    too — broken or flaky), *intermittent* (it failed on some runs of the main branch as it is now and on none before: no commit is
    named, because a bisect cannot be trusted on a test that does not fail every run), or *not reproduced*. That classification is the script's, never an
    agent's view. A fresh repairer fixes each at the root — a regression in the feature's code, never
    in its test; a preexisting failure at its cause, never by raising a timeout, loosening an assertion,
    skipping or retrying — and proves it ten runs in a row; an independent checker refuses any
    repair that loosens anything; the repair merges through the gate (and the project's `postMerge` command, if it has one: a
   repair that merged without it would meet the barrier with the environment behind the code, so a failure there stops the
   repair before the barrier) and the barrier runs again. At
    most two cycles; anything not reproduced or intermittent stops the run, as level 1 would: a second run explains a failure, it
    never turns it into a pass. A failing test is
    always named, never located by `file:line` — a repair that adds a line above it moves it, and the
    command would then find no test (the probe refuses such a command).
  - **A feature the gate cannot decide is classified, not held.** A fresh agent reads its report and
    decides done or build — when in doubt, build: rebuilding finished work costs a visible attempt,
    calling unfinished work done leaves a hole nothing revisits — and records it in `featureStatus`
    as the manager's decision. The classifier writes `docs/process/pipeline.json` and commits it on the main
    branch, so the manager does not take its word for what it changed: a fresh agent notes the main branch's tip
    before it runs, another runs `config-guard.py ... --allow featureStatus` after it, and a commit that changed
    any other key is not trusted — the run stops before it builds anything and names the keys, the tip it was at and
    how you can put it back (it never resets the main branch for you).

  Its price: more of the owner's calls are made for them, including changes to tests and to code
  outside the feature being built. Every one is recorded — decisions in the roadmaps and the run's
  record, repairs as commits named `TRIAGE <kind> <test>: <cause>` — for the owner to review after.
  What it will not do at any level: push, touch anything outside the project, or build on a red main
  branch it could not repair.

## What changes, and what does not

**Rule 1 changes, and only here.** Everywhere else this skill never decides a genuine ambiguity. In
manager mode the owner has delegated that, in writing, and the manager decides — taking the option the
procedure itself calls conservative, or the cheapest to reverse — and marks every such answer
**Decided by the manager (owner's delegation of <date>)**, so the owner can find and review each one.
An answer not marked that way would be indistinguishable from one the owner gave.

**Rule 10 changes, and only here.** The manager marches through sections, which the seed never does.
**Manager mode is the one exception the owner opts into**: a Workflow script, not a
conversation, that runs Spec Kit section after section through option C's pipeline — and even there
this skill authors no spec, plan or code.
What does not change: every feature is built with Spec Kit by option C's agents, with the same prover,
verifier, reviewer, merge gate and barrier.

**One test rule changes, and only here.** Everywhere else a builder never edits an existing test to
reach a pass: a test that is wrong stays red for a person to authorise. Nobody is there in manager
mode, and on real projects features spent all their attempts, and stopped the chain behind them, on
tests asserting behaviour that the feature's own spec had changed (one project's own diagnosis counts 8 of
53 refusals; a keyword count of its verifier reports finds fewer, 2 of 26 — not the same measure) — the
owner authorised the same correction by hand each time. So in manager mode an existing test is
**updated, not obeyed** when its assertion states a behaviour that this feature's spec changes — an
acceptance criterion, an answered question or a settled Cross-Cutting Decision states the new
behaviour and the old assertion contradicts it, **and was decided before the build**: it comes from
the roadmap behind the feature (what `feature-brief.py` prints), never from a spec, plan or check the
builder wrote on its own branch. The builder corrects **that assertion and only it**, as strong as
before, in a commit of its own whose **first line** is `REVOKED-TEST <file>:<test name>` and whose body
quotes the criterion or decision and where it is recorded. A test red for any other reason is a defect
in the builder's change: it fixes the code, not the test. The independent verifier checks every change
to an existing test on the branch (test sources, fixtures, conftest, test configuration, the gate
script), reads the criterion or decision cited, checks with `git log` that the branch did not write it,
and refuses the feature for any change that is not such a correction — an undeclared edit, a criterion
that the old assertion does not contradict or that the branch itself wrote, a weaker assertion, a skip
or an expected-failure mark, a deletion. A deletion is always refused, so a spec that removes a
behaviour stops the feature for the owner to settle: that is the safe direction, and a known limit. So does a correction
that conflicts with a change the main branch made to the same test: the builder's stop on a test conflict applies to it too,
every attempt up to the tier's ceiling, and the owner settles it (checked on blind agents before the first public release: 4 of 4 stopped, none settled it).

A script does the mechanical half of that check. `scripts/test-edit-guard.py` lists every existing test file whose net diff removes or
rewrites a line and for which no `REVOKED-TEST` commit names that exact path **and changes it**: a header on a commit that touches
something else declares nothing (a feature on a real project passed its verifier with exactly that). The builder runs it as the last
thing before it hands over, the verifier runs it first, and each undeclared line is a blocker at that file. The feature's merger runs it once more, after the main branch comes in and before the gate, and merges nothing when it does not exit 0. It proves only that a commit
which declares a file also changes it (a declaration is per file, not per edit, and its test name is not checked); it says nothing about whether the
correction is justified or still bites, and it does not see the gate script, an edit that is not committed or a line added to an existing test,
which the verifier still reads. The default patterns can be extended on its command line (`--pattern`, `--exclude`); `pipeline.json` cannot pass them yet.

The correction is **run, not only read**. A person who changes a test first understands what it protects and why the product
changed, then shows that it still bites; a test that was changed and never shown to fail is a regression waiting, and a verifier that
only reads "the new assertion is as strong" cannot tell a correction from a vacuous one. So the builder, before it hands over, runs
the corrected tests in a scratch copy of the branch (never the real tree, never `git stash`): with the main branch's production code
under them they must fail by an assertion, and with the line that implements the new behaviour broken the ones that cover it must fail
again. It writes one sentence on what the test protects and a `Proof:` line in the commit body. The verifier does not take that line
as evidence: it runs the same two experiments itself, and a corrected test that passes against the old behaviour, or when the new
behaviour is broken, is a blocker whatever the line says. The experiments are specified per distinct behaviour the corrections share, not
per test; what that costs on a feature with many corrections is not measured (one corrected test cost the builder 78 s without it and 123 s with it, on a toy project).

The unblock repairer keeps the **narrow** form (an owner decision recorded in the roadmap revokes exactly
that assertion), because a regression belongs to a feature whose own spec did not change; it may also
fix a test that is wrong about timing, ordering or shared state at that cause, never by loosening.

This is wider than the exception's first form, in an internal version, which asked that an owner decision
revoke exactly the assertion. In manager mode the manager writes the feature's criteria and answers its
questions under the owner's delegation, so the wider rule would let it correct a test against its own
criterion; that is why the criterion must predate the branch, each correction is declared in its own
commit, and a verifier that did not write it checks both. **Review them after a run** with
`git log main --grep=REVOKED-TEST`: a correction the owner would not have made is a change request, not
a wording fix.

**Why a script and not a prompt.** A manager that is a conversation grows with every section: on a
measured multi-agent build the coordinator went from 41k to 88k tokens of context in 25 turns, and a
conversation that runs for a day is compacted — which is where a mission gets lost. This manager's
mission is its code and the files on disk. Every agent it starts is fresh and reads only what its role
needs; the session that launches it receives one line per section.

**Why each section is decomposed right before it is built**, not all at once up front: a section's plan
names code, and every section built before it changes that code. Decomposing just in time plans each
section against the code as the previous ones left it.

## Before the first run

1. **The pipeline's config.** `docs/process/pipeline.json` must exist and be confirmed — the gate every
   feature passes, the batch barrier if the project keeps one, the model. If it does not, do option C's
   config first: [handover-prompt.md](handover-prompt.md), Step 10, "Option C — the pipeline", step 1.
2. **The delegation — the one thing only the owner writes.** Show the owner what the manager will
   decide on their behalf: every open question of every section it decomposes, and any row of the
   `## Cross-Cutting Decisions` ledger those sections raise. Then ask, in the conversation's language,
   what they delegate, and write **their words** into `manager.delegation` and today's date into
   `manager.delegatedOn`. Never write it yourself, and never paraphrase it into something broader:
   `plan-pipeline.py --manager` refuses to run without it, and the decomposer quotes it verbatim.
3. **Where to stop.** Ask which sections need the owner whatever happens — live validation with real
   users, a vendor or paid-service choice, anything irreversible or outward-facing — and write their
   slugs into `manager.stopAt`. The manager stops before the first of them. Each must be a section's slug exactly
   (`money`, not `Money` or `docs/ROADMAP-money.md`): `plan-pipeline.py --manager` refuses one that matches no section, because the
   section it was meant to reserve would otherwise be built unattended. A section left in `stopAt` after it was finished still
   stops every later run until the owner removes it.
4. **How much per run.** `manager.sectionsPerRun` (default 4): a Workflow run caps its agents at 1000,
   and a section of ten tier-A features can use up to about two hundred (five attempts of four agents each). The manager stops at the cap and says so;
   launching again continues.
5. **Speed.** The same six levers as option C, with the same prices — handover-prompt.md, Step 10,
   "Option C — the pipeline": `lanes` (measure first with `bench-gate.py --lanes 2`), the effort of each
   role, `gateOrder` (whether the full gate runs before or after the verifier),
   `mergeGate` (whether the merge runs the gate again; `receipt` needs a `barrierGate` and a
   `barrierEvery` of at least 1) and `verifier` (a cap on the sensor's mutants, what a survivor is, and
   `rounds`, scoped or full) and `selfMutate` (a cap of mutants per tier that the builder breaks and kills in a scratch
   copy before it hands over; off unless set). A seventh happens by itself: Phase 2 groups small same-area units into one feature
   (decompose-phase.md Step 3), so a section of small fixes pays the per-feature cycle fewer times.
   **Effort.** Every role of the pipeline defaults to `medium` (the recorder to `low`), a builder sent back after a refusal included. `effort.retry`, a higher
   level for that builder's next attempts, is an option, off by default; handover-prompt.md, Step 10, says when it acts, when it may be worth its time and
   tokens, and what speaks for a higher level for the verifier and the reviewer. These are defaults: a
   `pipeline.json` with no `effort` key, or an empty one, plans with them, and one that names some roles is NOT
   merged with them, so a builder, verifier or reviewer it leaves out runs at the session's effort, triage and its checker (level `unblock`), left out, run at `high`,
   and with no `retry` in it nothing is raised.
   `plan-pipeline.py --check-config` is where a manager project is told (the planner prints nothing, because the launching session reads one line from
   it): a WARNING for each of those three roles, and each tier, left out of such an `effort` (the reviewer counts at tier A only, the only tier it runs
   at), and one at level `unblock` for a left-out `triage`. A level the file names is the owner's; the check only says when `effort`, or `manager.effort.decompose`, still holds the `xhigh` that `--init` wrote
   up to 5.1.0, and how to take today's default. The decomposer and the classifier run at `manager.effort.decompose`, `medium` by default.
   **Four more keys the owner confirms**, each described with its price in handover-prompt.md, Step 10:
   `hardware` (what the machine may do: workers, memory cap, lanes, from the probe's proposals marked "not measured"; a launch with
   it unanswered (`null`) is refused, an owner's no is written as `{"status": "declined"}` and runs uncapped, and the numbers are the
   owner's, never the skill's); `noVerdict` (a role stopped by something that is not the
   work spends no attempt, and a run of such stops ends the run: a flaky host ends a run early instead of burning each feature's attempts);
   `mainGate` (the main branch's own gate runs first when no run proved that commit: one extra gate run at each launch whose main
   commit is unproved); and `spinStop` (off unless set to `"feature"`: a feature refused twice the same way ends
   blocked instead of spending its remaining attempts; the price is a feature stopped that the next attempt might have passed).
   One more key, `gateExpect`, is declared by the owner alone and stays `null` unless they do: how to count what the gate ran and skipped
   (`{"format": "unittest"|"node-test"|"pytest"}` or a `ran` and a `skipped` pattern), so that a green with fewer tests than the last proved run is noticed;
   `plan-pipeline.py` prints it as it is (`null` or the object) and refuses a malformed one. A last key, `intermittentAccepted`, is written by the owner alone and only after looking: a list of the full shas of red commits that `gate-run.py` refused as `intermittent-red` (the red passed when the gate ran again on its commit), which then stop nothing. It is read from the main branch's committed copy, `config-guard.py` refuses a feature branch that changes it, and `plan-pipeline.py` refuses a value that is not such a list. The completion gate (`speckit-gate.py check`) reads each feature's risk tier itself, from the roadmap: at tier A and B an absent or empty `## Faults` table is refused
   (`faults-missing`, which the verifier answers by running its mutation step, never the builder); at tier C it does not block `done`, and
   `speckit-gate.py check <feature> --root <R> --require-faults` asks for it at every tier. At tier A a `self-verified` report is refused too; in manager mode the verifier is always a separate agent, so this never stops a run.
6. **The level.** `manager.autonomy`: `decide` (the default) or `unblock` — ask, with the price of each
   as "Two levels — how much permission the owner gives" above states it, and write the owner's answer; never raise it yourself.
7. **Optionally, a stronger model for the decisions.** `manager.decomposeModel` sets the model of the
   decomposer and of the classifier; the planner and the final recorder take `model`. Decomposition is where the manager decides; the builders follow what it wrote.
8. **A clean tree on the main branch**, and nothing else running in that folder: with one lane, the
   pipeline's builders switch branches in it.

Then run:

```
python3 <this-skill-dir>/scripts/plan-pipeline.py --root <project-root> --manager
```

It prints the Workflow's args (JSON) on stdout when there is something to launch, which the prompt
below obtains again, so leave them aside (on exit 1 it prints none); show the owner what it prints on
stderr: the summary line that begins `manager (autonomy` (which sections have work left, which need
decomposing, where it will stop) and, when they apply, the line about a barrier owed and the line
about features needing the owner.

**Features the gate cannot decide.** The line may name features "needing the owner": a feature with a
`specs/<name>/verification.md` the Spec Kit completion gate refuses — a real FAIL, or a PASS written in a shape the gate does not
read; `speckit-gate.py status <name>` says which state it is in — or a feature still pending that a finished one depends on. The manager never builds a section
holding one, nor any section depending on it, because it cannot tell finished work from unfinished
there: on a real project six features of a closed section had PASS reports the script could not read,
and an unattended run would have rebuilt all of them. For each, read its report with the owner and
write the owner's word into `pipeline.json`: `"featureStatus": {"<feature>": "done"}` when the report
really says it is finished, `"build"` when it must be built again. Never edit the report itself — it
is the verifier's record, not this skill's.

## The prompt

Hand over this prompt, `<PROJECT-ROOT>` and `<ROADMAP-SKILL-DIR>` resolved as in seed-phase.md
Step 6's table, for a new session:

```
Run the project in manager mode. First run
`python3 <ROADMAP-SKILL-DIR>/scripts/plan-pipeline.py --root <PROJECT-ROOT> --manager`
and read only the one line it prints to stderr; if it exits non-zero, report that line and stop.
Otherwise launch the Workflow tool with the absolute scriptPath that line names and the JSON the
command printed as args. I am asking you to
run this workflow. Do not arm a monitor on its events and do not comment on them while it runs — each
notification you answer re-reads this whole conversation. When it returns, report its lines.
This request is for the session that launches the workflow. Every agent the workflow starts —
decomposer, planner, builder, prover, verifier, reviewer, merger, barrier, recorder — has already
been launched by it: it does the role task it was given, and never runs plan-pipeline.py or looks
for a Workflow tool.
```

Say beside it, as for option C: open a new session for it; it merges into the main branch locally and
pushes only if `pipeline.json` says `"push": true`.

## What a run does

For each section in `## Ordering`'s order:

- **Already done** (decomposed, every feature passing the Spec Kit completion gate): skipped, at no cost.
- **In `stopAt`**: the run stops there.
- **Depends on a section that did not finish** in this run (a feature blocked, held or not merged):
  skipped — never built on a base nobody proved. A section that does not depend on it still runs.
- **A barrier an earlier run never finished** (code on the main branch after the last green barrier,
  which `plan-pipeline.py` reads from the commit each green barrier records): a finished section is
  not called done until that barrier has run, and it runs before anything new is built; red stops the
  run, as above, and level `unblock` triages it from the last proved commit.
- **Not decomposed**: a fresh decomposer runs Phase 2 for it (decompose-phase.md, the whole
  procedure), decides every question, marks each decision, runs `check-roadmap.py` to 0 failed and
  commits.
- **Then** a fresh planner **re-seeds the constitution** — the decomposer's decisions may have changed the
  roadmap's ledger, so it runs `python3 <skill>/scripts/speckit-seed.py constitution --root <project-root>`
  and commits the result — and only then runs `plan-pipeline.py` for that roadmap (which refuses a stale
  managed region); `roadmap-pipeline.js` builds it as a child workflow — the whole of option C, barrier
  included. A feature merges into the main branch by merge only (a fast-forward or a merge commit): after
  its verification nothing rebases or squashes it, so the verified commits stay in the main branch's
  history and the completion gate can still read them there.
- **A red barrier** stops the run: the main branch is red.

At the end a fresh agent runs the seed (`seed-phase.md`, Steps 1-7; Step 8 has nobody to ask) and records the run — its
lines and **every decision the manager made** — in `docs/roadmap-history.md` through the `**Last run**:`
line, and commits. The run's result lists the same decisions when that record could not be written.

## What a feature may not change

**A feature never changes the owner's configuration.** `docs/process/pipeline.json` holds what the runners execute — the gate, the
barrier, `confirmed`, `mergeGate`, `verifier.survivor`, `manager.*`, `hardware` — and they read it from the MAIN branch, so a feature
branch that edited it would change what every later gate, barrier and post-merge command of the run executes the moment it merged (a gate
of `true`), and nothing else saw it: the completion gate's hash leaves `docs/process/` out and `test-edit-guard.py` reads tests only.
`scripts/config-guard.py check --root <R> --base <main> --head <feat/name> --fork` compares the file at the two commits key by key (the
order of keys and the whitespace do not count) and exits 1 on every changed key, with one `refused: config-edited: <key>: <old> -> <new>`
line per key, or 2 when it cannot decide (a symbolic link, a file too large, not JSON, a key written twice): never a pass. The builder runs it
before it hands over, the verifier runs it and a changed key is a blocker, and **the merger runs it before it merges**: a branch that changed a key
is not merged, it is reported `blocked` with the guard's lines in the run's account and in `docs/roadmap-history.md`, and no builder is sent
back to it — a configuration edit is a decision for the person. The same guard runs before a barrier repair (level `unblock`) merges. If a merger
reports that it merged without a guard that exited 0, the account says `[config-guard not clean]`, nothing more is merged or run on that
main branch, and the manager stops: read `docs/process/pipeline.json` on the main branch yourself. It also refuses a branch that changes the lessons store (`docs/process/lessons.json`, `docs/LESSONS.md`; `docs/LESSONS.md` only once the main branch turns the recorder on or holds `docs/process/lessons.json`): only
the run's recorder writes it, on the main branch. Its limits: it reads commits (an uncommitted edit
cannot merge either); it does not judge a change, only says the file the owner confirmed is not the file of the branch; the decomposer's, the
planner's and the final agent's own commits on the main branch are not guarded, and it cannot make an agent run it — the pipeline asks, and
the merger's reply says what it returned.

If the child pipeline of a section stops with an error (it throws), the section is reported `blocked — the pipeline stopped with an error: check the
main branch before re-running (it may have merged features)`, with the message: it may have merged some features before it threw, so read the main
branch before launching again.

## Afterwards

- **Review the decisions.** They are the price of the run: search the roadmaps for `Decided by the
  manager`, or read the run's account in `docs/roadmap-history.md`. The builders' own decisions are not in that
  account: they sit in each feature's `## Assumptions`, merged or not, so also run
  `git grep -n "Decided by the manager" $(git for-each-ref --format='%(refname:short)' refs/heads/) -- specs/`
  (every local branch: the main branch and the `feat/*` branches of features that did not merge). Nothing promotes
  them to the ledger: one that should hold for later features is a row you add to `## Cross-Cutting Decisions`
  yourself; then run `python3 <this-skill-dir>/scripts/speckit-seed.py constitution --root <project-root>` and
  commit the constitution before the next run. A decision the owner would have
  made differently is a change request against built code, not a wording fix — say so when reporting.
- **Review the test corrections.** `git log main --grep=REVOKED-TEST` lists every existing test a builder
  updated because its feature's spec changed what it asserts, each with the criterion it quoted.
- **Continue** by launching again: decomposed sections and passing features are read from disk, so a
  new run starts where the last one stopped.
- **Destructive steps.** Before a section is planned, `scripts/destructive-scan.py` reads its roadmap and the plans and task lists of its pending features, inside code only, for five kinds of step: `rm -r`/`rm -f`, `docker volume rm`, `docker system prune`, an image or volume prune, and `docker compose down -v`. A hit stops that section for you unless your delegation holds a line `destructive: <kind>` naming it (`rm-recursive`, `docker-volume-rm`, `docker-system-prune`, `docker-image-or-volume-prune`, `compose-down-volumes`). It warns; it is not a guard: before a build only the roadmap and the plans and task lists that already exist are read (a feature planned in this run has none yet, so its plan and task list are read after the build), and a step written any other way is not seen. A `destructive:` line is part of the delegation, so every agent of the run reads it. A `destructive:` line frees its kind for every target: what must never be deleted, write it in your own words in the delegation.
- **Measure** with *"measure my agent cost"*: every agent is labelled by role, so the cost of deciding
  (decomposers) and of building shows separately.
