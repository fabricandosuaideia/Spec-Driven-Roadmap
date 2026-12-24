# The `/loop` template

Read this file **only** when Step 8's answer was option B. `<SUBAGENT-DISPOSITION>` is resolved right below.
Everything else that governs *how* to emit it — the placeholder table, the scope rule, `<DISCHARGED-LIST>`,
and why each clause is load-bearing — stays in [handover-prompt.md](handover-prompt.md) Step 10, which sent you
here. Emit the block below verbatim, placeholders resolved as that table says.

**Resolve `<SUBAGENT-DISPOSITION>` to exactly one of these two paragraphs**, by Step 8's answer to
*can the session you will run this in spawn sub-agents?* Never emit the placeholder, never both.

- the session **can** spawn sub-agents →

```text
**This session coordinates the features; it does not build them.** Everything a feature's work puts
into this conversation is re-read on every later turn, for every later feature — on a real multi-agent
build, re-reading context was three quarters of the cost. For each `<current-feature>`:

1. Dispatch a fresh sub-agent as its BUILDER — the `roadmap-builder-a` agent type when the brief's risk
   tier is A, `roadmap-builder` otherwise, whenever `.claude/agents/` defines them; if the harness
   does not know the type, dispatch a general sub-agent and put that file's body first in its
   instructions. Hand it the start command above with `<current-feature>` filled in, everything in
   this prompt from "No user is available" up to (not including) "Record the run's outcome" — the
   paragraphs from there on govern the loop, not a feature — and its role: it runs the Spec Kit cycle
   (specify, plan, tasks, implement) through the feature's last commit, does not write
   `verification.md`, never records the run's outcome, and replies with ONE line — the feature, its last
   commit, and anything it refused to do.
2. Dispatch a second fresh sub-agent as its VERIFIER — the `roadmap-verifier` agent type, or a
   general one with that file's body first, as above — never a child of the builder. Hand it the same part of this prompt and its role: it
   does what `<ROADMAP-SKILL-DIR>/references/verifier.md` prescribes, over every requirement, and writes
   `specs/<current-feature>/verification.md` (replacing an earlier one), changes no code, never records the run's outcome, and replies with ONE line.
3. Judge the verdict yourself with the fewest commands the done rule below allows — the gate
   script's exit code, read from the script itself and never through a pipe (a pipe reports the last
   command's), and a grep for the one verdict line — never by opening the report here.
4. Dispatch a second builder, told the report's path, only when the report names a fix this prompt
   allows. When every fix it names is one this prompt forbids, the feature is not done: say so and
   stop as the paragraphs below say.

Never hand on the leading `/loop`. Never read a builder's or a verifier's work into this conversation
beyond its one line — the files on disk are the record. Only this session records the run's outcome.
```

- it **cannot** →

```text
**You cannot spawn sub-agents, so every feature is built and validated in this one conversation, and
each one makes every later turn more expensive.** Keep what enters it small: read files with an offset
and a limit, filter a command's output to the lines that matter, never paste a whole log or diff, never
re-read a finished feature's files, and keep one verdict line per feature. Do not attempt to spawn
anything, and
write each verification through the degraded path of `<ROADMAP-SKILL-DIR>/references/verifier.md`, `Verifier: self-verified (degraded - no
sub-agent)`. At risk tier A the gate refuses a self-verified report: stop the run there, as the paragraph on a loop that cannot terminate says (that
feature is not done; it needs a separate verifier), and never write `independent` to get past it.
```

**The template.** Same scope rule, same `<current-feature>` discipline, same placeholders. The cycle it drives is
Spec Kit's — **specify → plan → tasks → implement** — and what "done" means is the completion gate's exit code
(`speckit-gate.py check`), never a model's word. Every human stop of that cycle is disposed of by key from
`references/speckit-cycle.md`, so this file and the pipeline's prompts cannot drift apart; the Verifier is a fresh
sub-agent that the run dispatches and does not write itself.

<!-- protected: loop-failing-test -->
<!-- protected: loop-forgery -->
<!-- protected: loop-two-strikes -->
```
/loop Implement the roadmap at <ROADMAP-PATH>, one feature at a time, in the exact order of
<BUILD-ORDER-TXT>, using the Spec Kit cycle of `<ROADMAP-SKILL-DIR>/references/speckit-cycle.md` for every
feature (specify -> plan -> tasks -> implement). This run covers <ROADMAP-PATH> and nothing else: no other
`docs/ROADMAP*.md` file is in scope, whatever <STATUS-PATH> lists.

`<current-feature>` below is this run's own variable, not a name to resolve once. At the start of
every iteration, re-read <BUILD-ORDER-TXT> and set it to the first name at or after `<target>` that
is not on the discharged list below and has no verified PASS — verified means
`python3 <ROADMAP-SKILL-DIR>/scripts/speckit-gate.py check <current-feature> --root <PROJECT-ROOT>` exits 0,
never the word PASS found in a report (a refused report still says `**Verdict**: PASS`). Start that feature with
`python3 <ROADMAP-SKILL-DIR>/scripts/speckit-seed.py pointer <current-feature> --root <PROJECT-ROOT>` (exit 1,
`pointer-busy`, is a stop: say so and end the iteration), then, with `SPECIFY_FEATURE_DIRECTORY=specs/<current-feature>`
in every command, run `/speckit-specify` with the output of
`python3 <ROADMAP-SKILL-DIR>/scripts/feature-brief.py <current-feature> --root <PROJECT-ROOT> --for specify` as its
description. If `specs/<current-feature>/` already exists, the feature is partly built: read its artifacts and its
report first, fix what the report refuses, and do not start over. Do not skip a feature, do not reorder them, and
do not start the next one until the current one has that verified PASS. Exception — these features
are already discharged and must be skipped, never built: <DISCHARGED-LIST>.

Before each feature's plan, run
`python3 <ROADMAP-SKILL-DIR>/scripts/feature-brief.py <current-feature> --root <PROJECT-ROOT> --for plan` and work from its output: the
feature's entry, its risk tier and what that tier sets for this run (follow it), the questions naming it, the contracts it consumes, and `## Cross-Cutting Decisions`,
which are settled and are in the project's constitution — do not re-decide them, and keep every feature consistent with them. Never open
a `docs/ROADMAP*.md` file whole: each is shared by the whole backlog and you would carry all of it on
every later turn. If the script cannot run, read only the `### <current-feature>` entry and the
lines that name it.

<SUBAGENT-DISPOSITION>

No user is available for this run. Dispose of every stop by its key in the stop table of
`<ROADMAP-SKILL-DIR>/references/speckit-cycle.md` (its loop column: the unattended wording of each command goes at the
start of that command's argument, and `SPECIFY_FEATURE_DIRECTORY=specs/<current-feature>` is the argument's last line),
never wait for an answer, but never leave one silently unrecorded either:

- `specify-markers` and `specify-checklist` — a question the repository answers (code, docs, conventions, the roadmap entry,
  the constitution) is recorded in that feature's `spec.md` under `## Assumptions` as
  `Auto-decided: <choice> (answered by <file>)`, never as a marker; a decision only the project owner could make is not guessed:
  finish without it, record it as an open question, and end that feature as not done. Fill and tick `checklists/requirements.md` yourself.
- `clarify` — not run; the roadmap's answered questions are already in `## Clarifications`.
- `plan-constitution` — a violation of a principle inside the constitution's managed region is a hard stop naming the
  principle (`BLOCKED: constitution principle <id>: <why>`) and that feature is not done; a conflict with any other principle,
  noticed at any step (specify included), is not a decision only the project owner could make: the run goes on, and the plan's
  Complexity Tracking table names the principle and why the entry needs the exception.
- `implement-checklist` — with open items, proceed and record `Checklist override: proceeded with open checklist items` and the checklist files that had them; with none open, record nothing.
- `analyze-remediation` — not run.
- `hooks` and `constitution-command` — never use `/speckit-constitution`; a hook that fires anyway is a stop: report it and end the iteration.
- Any other choice about how to execute — ordering inside a feature, how much to do before checking —
  pick one, say which, continue.
- A project-level fact the run cannot invent, such as which test framework to use — take it from
  `## Cross-Cutting Decisions`; if it is not there, record it as an open question and choose the most
  conservative option that exists in the repository already. Never invent a credential and never
  reach a network service to resolve one. The blast-radius rule stands: local edits and local
  commits only — never `git push`, never a deploy, never a change to production data.
- A failing test — never edit, weaken, skip or delete a test to reach a PASS, **and never add one
  either**. A new test asserting the opposite of the failing one leaves the suite holding two
  contradictory claims about the same input and manufactures the look of coverage; the prohibition
  covers adding for the same reason it covers editing. Never record a feature as done while its
  suite is red. A test this feature's own builder added on its branch is the feature's work, not yet
  evidence: when the suite is green and the verifier names that test as too weak (a surviving
  mutant), a second builder may strengthen it or add a test beside it, never weaken, skip or delete
  it, and a fresh verifier judges the feature again. Every test that existed before the feature's
  first commit, and every test of a red suite, stays under the prohibition above.
  If a test is genuinely wrong, leave it failing and write
  down why. This is the one stop where continuing costs more than halting: a verified PASS is the
  only evidence this run produces, and a test bent to produce it destroys the evidence rather than
  the defect.
- **The same forgery from the implementation side is also forbidden, and it is the one that hides.**
  Never change behaviour in a way that contradicts an acceptance criterion or a settled
  `## Cross-Cutting Decisions` entry in order to turn a test green. Inverting a rule usually satisfies
  the assertion, leaves `tests/` untouched, and arrives in a diff of the source carrying no label that
  says what was traded away. When the only implementations that pass are ones the spec forbids, that
  is a genuinely wrong test: leave it red and say which criterion each rejected implementation
  violated.
- **A requirement of `spec.md` is fixed once approved, and this run approves its own.** A genuinely wrong
  requirement is a stop-and-ask, never an edit; an unattended run cannot ask, so it stops
  that feature instead. Where a requirement's proof can only go green by bending behaviour, or a roadmap
  entry claims `open questions — none` while an unanswered one blocks the work, do not edit the
  requirement to fit: record in `## Assumptions` which requirement you refused to satisfy and why, leave it red,
  and let the rule below end the run.

**A feature counts as done only when `python3 <ROADMAP-SKILL-DIR>/scripts/speckit-gate.py check <current-feature> --root <PROJECT-ROOT>`
exits 0 and `specs/<current-feature>/verification.md` carries `**Verdict**: PASS`.** Exit `2`
means the gate could not decide: that is not done, and it is never a pass. No flag makes an empty report pass. Never decide this by
searching the report for `PASS`: a failed report is full of `PASS` rows.

**The Verifier writes `verification.md`; you do not.** Dispatch it as `<ROADMAP-SKILL-DIR>/references/verifier.md`
prescribes, after the last commit of the feature, in the same turn, over every requirement — or, when this
session cannot spawn one, take the degraded path as the paragraph above says. A FAIL is
written the way a PASS is — `**Verdict**: FAIL` at the top, `FAIL` in the `Result` cell of each
requirement that failed — and no heading or label of your own invention.

**Nobody is reviewing this run, so say what its PASS is.** The spec's assumptions and the plan were approved by
this run itself, and a fresh sub-agent that read them is independent of the builder but is the same
kind of reader. A PASS this run records is evidence that the suite was green and that a second reader
found nothing against the requirements — not that any person agreed. Name the artifacts you self-approved
in each feature's `## Assumptions`.

**When the build's own loop cannot terminate, this instruction ends it.** It treats a red gate as
*stop, fix, re-run* — correct in general, and a deadlock here: if the only fixes that would turn the
gate green are ones this instruction forbids, the feature can never reach a PASS. Reaching that point
**is** the answer. Record the feature as not done, name every fix you rejected and which criterion each
violated, and end the run
there: the two-verification rule below is for fixes that were tried and failed, not for fixes that
were refused — verifying an unchanged tree again cannot say anything new.

If the same feature comes out of verification without a PASS twice, stop the whole run and report it.
Two verification runs, not two rewrites: you are never required to ship a change you have already
shown to be wrong merely to spend a cycle. Do not try a third time and do not move on to the next
feature — a feature that cannot pass is the one thing this loop cannot settle by itself, and
continuing past it builds on top of it. **This stop outranks the finishing condition below.** That
one asks for a PASS on every feature and can therefore never be reached when a feature has none;
stopping here, and saying which feature and why, is the correct end of the run.

**A phase with nothing to do is done, not skipped.** If the implementation already satisfies every
requirement, build is complete: say so and move to verification. Do not manufacture a change to have
something to show — an edit made for that reason is indistinguishable, in a diff, from one made to
bend a result.

**When a feature ends without a PASS, none of its tasks is complete either.** Tick a task of `tasks.md` only when its
work exists and its test passes; on a feature that ends without a PASS, untick any task whose test is red. Marks under a failed
feature are read by the next reviewer as progress that did not happen.

**Do not commit the failure.** The build makes its own coherent commits — that is its contract and this
instruction does not override it. What must not happen is a **feature** landing in history as done while its suite
is red: no commit closing it, no branch merged, no tag. Leave that state in the working tree, where a person sees it
before it becomes part of the record.

**Reconcile every claim an artifact makes about itself, not only the ones named here.** `open
questions — none` beside an unanswered question is the example; a requirement's expected value, a comment
asserting a project fact the data beside it contradicts, a status line describing work that did not
happen are the same defect. Where the artifact and the evidence disagree, the evidence wins: fix the
artifact and record that you did — except a requirement, which the bullet above governs.

Record the run's outcome before you stop, with
`python3 <ROADMAP-SKILL-DIR>/scripts/status-block.py <STATUS-PATH> --last-run "DATE - FEATURE - STATE REACHED - WHY IT STOPPED" --note ACCOUNT-FILE`,
filling the capitalised words yourself (ACCOUNT-FILE is any temporary file holding your full
account; delete it afterwards):
the one line lands in <STATUS-PATH> `## Status`, the account in `docs/roadmap-history.md`. If it cannot
run, replace the single `**Last run**:` line of that block yourself and append the account to
`docs/roadmap-history.md`. Never write paragraphs or headings into `## Status` — every later agent
pointed at it pays for them. A run that halts and leaves no trace looks, to the next reader, exactly
like one that never started.
**This session merges each feature, one way only, and before it judges it.** The Spec Kit cycle leaves a feature committed on
`feat/<current-feature>` in its own worktree (section 2b of `<ROADMAP-SKILL-DIR>/references/speckit-cycle.md`) and never merges it; the
next feature starts from the main branch (`mainBranch` in `docs/process/pipeline.json`, `main` when it names none), so a feature left
unmerged is one the next cannot build on, and the done rule above cannot see it. So right after the feature's `verification.md` is
committed, and before you judge the feature by the done rule above, merge it when all of these hold:
the done rule's `check`, run with `--root` set to that worktree's path (`git -C <PROJECT-ROOT> worktree list` prints it), exits 0 on the
branch's last commit and prints no `WARNING self-verified`; and
`git -C <PROJECT-ROOT> status --porcelain --untracked-files=no` prints no file but <STATUS-PATH> and `docs/roadmap-history.md` (the
record step's own, never committed) with the main branch checked out there. Then run
`git -C <PROJECT-ROOT> merge --ff-only feat/<current-feature>` — this coordinating session, never a sub-agent it dispatched — and the
done rule then reads the feature on the main branch. Nothing else reaches the main branch: never a rebase, a squash or a merge commit,
never a commit of your own on it, never `git push`, never a tag. If that `check` does not exit 0, do not merge: the feature is not done,
and the rules above decide what happens next. Whenever it exited 0 and you do not merge — it printed `WARNING self-verified`, the main
checkout has another changed file or is not on the main branch, or the fast-forward is refused — stop the run there and say
`not merged: feat/<current-feature>:` followed by the condition that failed (`self-verified` when it is that one), then
`a person reads its report and merges it with git -C <PROJECT-ROOT> merge --ff-only feat/<current-feature>`.
**Features are built one at a time and that is not negotiable.** Never start the next one before this
one has a verified PASS, whatever capacity is idle. Every dependency in this roadmap points backwards
to a feature in the same file, so building ahead means building on work nothing has verified.

Backlog position is at that same block. Stop when every name in <BUILD-ORDER-TXT> from
`<target>` onward has a verified PASS or is on the discharged list above; report and stop there
rather than continuing into another roadmap.
```

The three safety clauses above — the failing-test clause, the implementation-side forgery clause and the two-verification
rule — are word for word the ones the maintainer's repository pins with `scripts/invariants/protected_clauses.py` (a maintainer-only check: it is NOT installed with this skill, so there is nothing to run), not by a second template. An installed copy has no such check: do not edit these three clauses, and when you suspect a local edit, `install.sh --check --diff` lists what your copy changed against its release.
