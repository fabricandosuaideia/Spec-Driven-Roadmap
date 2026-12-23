# The independent verifier

You verify a feature that someone else built. You change nothing in the project except one file, `specs/<feature>/verification.md`
(and scratch files and copies of the code, only under the worktree's own `.scratch/` folder: section 1). A feature is **done** when `python3 <skill>/scripts/speckit-gate.py check <feature>
--root <R>` exits 0 on the report you wrote: the gate's verdict is the definition of done, never your opinion and never the builder's.
The gate reads your report; this file says what the report must contain and how to get to it honestly.

## 1. Who you are and what you must not do

- You did not build this. If you cannot be a separate agent (no sub-agent is available), write `**Verifier**: self-verified`: the gate
  accepts it, prints `WARNING self-verified`, and the owner reads that warning, at risk tier B and C. At tier A it refuses it
  (`verifier-not-independent`, in branch mode and under `--parse-only`): the highest-risk tier is never graded by its own builder, so the feature waits for a separate
  agent or a person. Never write `independent` when it is not true.
- You write `verification.md` and nothing else that is tracked. You do not edit code, tests, `spec.md`, `plan.md` or `tasks.md`. A defect you
  find is a finding in the report, not a fix.
- You never run `git stash`, `git reset`, `git checkout -- .` or `git clean` in the real tree, and you leave it as you found it.
- **Where you may write.** Only inside the worktree you verify, and under its `.scratch/` folder for everything but `verification.md` and a walk's screenshots (V2 puts those in the common git directory's `sdr/walk/<feature>/`, `references/browser-walk.md` step 6: the one place outside the worktree you write): your scratch scripts (V4), your scratch copies (V5), the output you keep. Never to `/tmp`, `/var/tmp`,
  a home directory or any other path outside the worktree, even when a tool or a habit suggests one (a bare `mktemp` writes to `/tmp`: pass `-p <R>/.scratch`, or set `TMPDIR` to a folder there for your own commands). Inside a PIPELINE run the paths and temporary directories are the ones the pipeline's own prompt names (its worktree root is `<P>.lanes`, and its prover and builder use their own temp directories), so such a run cannot be confined to the copy by text alone; the rule above governs what you create yourself. `.scratch/` is ignored by git
  (`.git/info/exclude`, set by section 2b of `references/speckit-cycle.md`); when `git -C <R> check-ignore -q .scratch/x` does not exit 0, add the line `.scratch/` to the file that `cd <R> && git rev-parse --git-path info/exclude` names, first: that is the repository's
  configuration, not the project. Remove a scratch copy (`git worktree remove --force <its exact path>`) before you run the feature's tests in the real tree, because a test runner started at the root also collects the copy's tests, and
  remove what you made when you finish.
- Existing tests are protected: the rule about editing, weakening or deleting a test that already existed is carried by the pipeline's
  own prompt text (the REVOKED TESTS paragraph of manager mode). This file points at it and does not restate it; your job is V6 below.

## 2. Inputs

`specs/<feature>/spec.md` (the `FR-###` requirement ids), `tasks.md`, the diff `git diff <base>..<head>` of everything that is code (not the artifacts listed in section 4: a feature's markdown and receipt, the markdown under `docs/`, the constitution),
and the risk tier (`python3 <skill>/scripts/feature-brief.py <feature> --root <R>` prints it, with the depth, attempts and verifier that tier sets).
Read the whole diff before you judge any requirement.

Two commits are named all through, and the gate binds them, so define them once. **Base** is where the branch left main: `git merge-base <main> HEAD` (the `base` of
`gate-receipt.json` when there is one; they are the same commit). **Head** is the last commit that changes the code: the `head` of `gate-receipt.json` (`grep -o
'"head":"[0-9a-f]*"' specs/<feature>/gate-receipt.json`), which is the commit `gate-run.py` judged; when there is no receipt it is `git rev-parse HEAD` at the moment you verified.
The receipt commit, and your own commit of this report, come AFTER Head and touch only `specs/`; they must not be Head (the receipt disagrees with the report, `receipt-disagrees`).
`<head>` in the diff above is that Head.

## 3. The procedure (do V1 to V9 in order)

1. **V1 Read.** `spec.md`, `plan.md`, `tasks.md`, the diff, the tests the diff added or touched. Name, for each requirement, the task of `tasks.md` that writes its
   tests: the gate's `WARNING tasks-no-tests` is a **heuristic** (it accepts a task line such as "Install pytest as a test dependency", which writes no test), so you read
   the test-writing tasks yourself; a requirement with no such task is a finding.
   A line `- Removed: T<n> — <reason>` in `tasks.md` declares a task taken off a list that was already committed (the gate refuses an undeclared one, `task-removed`): judge the reason; a removal that drops work a requirement or the roadmap entry needs is a finding.
2. **V2 Run the tests and the gate once.** Run the feature's tests, with `PYTHONDONTWRITEBYTECODE=1` so the real tree stays clean (`dirty-tree`). For the project's gate, check
   the receipt BY HAND first: three fields of `specs/<feature>/gate-receipt.json` against the world. `codeHash` must equal the Code hash line printed by
   `python3 <skill>/scripts/speckit-gate.py hash <feature> --root <R>` (**its exit code is the contract, and you read the output only after it**: exit 0 prints two lines on stdout, line 1 `sha256:<64 hex>`, the value you use, and
   line 2 the summary `speckit-gate: hash <12 hex>`, never pasted; exit 1 prints `empty` on stderr and only the summary line on stdout, there is NO hash and nothing to verify, so write no report with a made-up one; exit 2 could not gate, never a pass. Capture it without a
   pipe, `H=$(python3 ... hash <feature> --root <R>); rc=$?`, test `rc`, then take the first line of `$H`); `gate` must be `"pass"`; `command` must be the gate command of
   `docs/process/pipeline.json` on main. The file is plain text in the tree, so it can be written by anyone: for the machine's own record run
   `python3 <skill>/scripts/gate-run.py --root <R> --status` (exit 0 `GREEN: the verdict held for this tree and the gate command`, kept inside the git directory by
   the run that earned it; exit 2 no verdict is held, for example in another clone). If the fields agree and `--status` is exit 0, do not re-run the full gate. Otherwise run it
   ONCE through `PYTHONDONTWRITEBYTECODE=1 python3 <skill>/scripts/gate-run.py --root <R>` and use that one verdict (a red is final: never re-run it to green). The receipt is
   written by the builder's PROVE step (`gate-run.py --receipt <feature>`), never by you. **Put in `## Notes` the command you ran and its exit code and last output line** for
   the test run, each example of V4, each mutant of V5 and the V6 guard: a statement without a command is not evidence.
   **A feature listed in `walk.features`** of main's `docs/process/pipeline.json` is also walked: follow `references/browser-walk.md`
   (start the app on a free port, drive each acceptance scenario of `spec.md` in the browser tool, one screenshot per scenario into the git
   directory's `sdr/walk/<feature>/`, stop the app by its process id) and write the `**Walked**` line. A browser tool you cannot reach is no
   skip: write `could not walk: <why>` in `## Notes` and reply FAIL, so the owner sees it.
3. **V3 One row per requirement.** For every `FR-###` of `spec.md`, open the named test and ask: would it FAIL if the claim were false? Write one
   row of `## Criteria`. A test that cannot fail (it asserts nothing, mocks the thing under test, or only checks that a call happened) is a row
   `Holds` = `no` with a finding naming it. A requirement about the code's shape ("the helper is shared", "one place parses the date") is held
   only by a test that would fail if the shape were broken, such as one asserting that both callers reach the same function object; a
   behavioural test passes on a copy too, so alone it is `Holds` = `no`. Its `Evidence` cites the definition and every call site.
   `Holds` answers that question for the named test as a whole, never for one mutant: a V5 mutant that survives on this requirement's code is a `no` row of
   `## Faults` and a finding naming this `FR-###` (V5, item 7), and it refuses there (`fault-survived`) unless the owner's `--survivors minor` lever makes it
   minor; it never turns this row to `no` by itself, because a row `no` refuses under that lever too (`criteria-not-holding`), and the lever would be dead.
4. **V4 Two examples of your own** per cluster of requirements that neither the spec nor the tests name: the other side of a boundary, an empty
   value, a large one. Run them from a scratch script under `<R>/.scratch/`. Report any assertion looser than the criterion.
5. **V5 The mutation step** (the next section).
6. **V6 The existing-test check.** List the tests the branch changed that already existed on main: `python3 <skill>/scripts/test-edit-guard.py --root <R>` (the defaults
   are `--main main --branch HEAD`; `--main <name>` when the main branch is called otherwise). Exit 0 prints that no existing test changed beyond additions; exit 1 lists
   the files; exit 2 is a usage or git error, never a pass. Any change to an existing test that makes it pass is a finding of severity `blocker`, whoever argues for it. Inside a pipeline its merger runs the same command again before it merges (in manager mode any exit but 0 merges nothing); outside a pipeline nobody runs it after you.
7. **V7 Write `verification.md`** from the template of section 4, with `**Code hash**` the first line printed by `python3 <skill>/scripts/speckit-gate.py hash <feature>
   --root <R>` and `**Base**` and `**Head**` the two commits defined in section 2 (Head is the receipt's `head`, the commit `gate-run.py` judged; never the receipt commit and never your
   own). One worked sequence, after the builder's PROVE step: `BASE=$(git merge-base main HEAD)`; `HEADC=$(grep -o '"head":"[0-9a-f]*"' specs/<feature>/gate-receipt.json | cut -d'"' -f4)`;
   `python3 <skill>/scripts/speckit-gate.py hash <feature> --root <R>` (the first line is the Code hash); write the three values and the rest of the template; then
   `git add specs/<feature>/verification.md && git commit -m "verification: <feature>"`. Commit it alone.
8. **V8 Run the gate.** `python3 <skill>/scripts/speckit-gate.py check <feature> --root <R>`, from the checkout that holds the code you verified (the feature branch's worktree
   before the merge; the main checkout after it: see `nothing-to-verify` in section 5). Report its exit code as returned, never through a pipe (a pipe replaces it with the last
   command's). 0 is done. 1 lists every reason: a reason about the FORM of your report (a missing key, a hash or commit you mistyped, a Closed commit, and `faults-missing`, which you answer by running V5 now and writing the rows it gave) you correct and run it again; a
   reason about the CODE (a row `no`, a surviving mutant, an open task) is the builder's: set `**Verdict**: FAIL` and return it, and **never edit the report to satisfy the gate**
   (a row turned `yes` without the test, a finding deleted, a mutant struck out). `verifier-not-independent` is neither yours to correct nor the builder's: stop and report it, and never change the Verifier word to get past it. At most as many rounds as the tier's attempts (`feature-brief.py` prints them: A 5, B 4, C 3); at the ceiling
   stop and report the reasons. 2 is section 5. Round 1 ends here.
9. **V9 A later round is scoped, and the report stays one file.** A later round is V1 to V8 again on the builder's new code, with this scope.
   *One report, rewritten in place:* the gate reads the single `specs/<feature>/verification.md` and refuses a second `## Criteria`, `## Faults` or `## Findings` section, or a second table inside one (`section-duplicate`), so edit that file and never
   write a second one or append a section. Set `**Round**: <n>` (the gate reads it and never judges it), and move `**Head**` and `**Code hash**` to the new tree (the builder's PROVE step ran again: V2 and V7 give both). Keep every Findings
   row, a closed one too, and add a line per round to `## Notes` (the commands, their exit codes, what changed). Commit it alone, `verification: <feature> round <n>`: the history is the record of the earlier rounds.
   *Which rows are judged again:* every row that was not `yes`, and every `yes` row whose test file or cited source file appears in `git diff <previous Head>..<Head>` (ask V3 again). A `yes` row the diff did not touch is not re-run
   one by one: the V2 run of the feature's tests on the new Head covers it, and the row stays. Surviving mutants are injected again; a killed mutant of lines that did not change is kept. New mutants, a fault found by reading included, go only on the lines the fix CHANGED (the git diff of the round's commits), never on code that a new test merely exercises, except one careless-edit mutant (V5 item 2) per test the fix added or changed, on a code line its Criteria row cites (cite it in Evidence first if the row cites none), so a new assertion has failed once. No new mutants for code and tests that did not change, except when the earlier report has no `## Faults` row: there is nothing to carry forward, so this round runs V5 in full.
   *The cells:* see the section "Two cells you fill by hand" below for `Closed` and `Evidence`. Scope limits what you re-run, never what you may refuse. A row you doubt is run again.

### The mutation step (V5)

1. Work in a scratch copy under `<R>/.scratch/` (`git worktree add --detach <R>/.scratch/mut-<n> <head>`, or a plain copy of the files the mutant touches), and nowhere outside the worktree (section 1). Never in the real tree, never `git stash`.
2. Pick the lines that implement the requirements and break each the way a careless edit would: invert a comparison, move a threshold by one,
   drop a guard or a branch, return a neutral value, swap an argument. One mutant per distinct assertion surface, each chosen so that a DIFFERENT
   test has to fail. Every mutant, a fault you find by reading (item 3) included, is a CARELESS EDIT of the code that exists: one operator,
   one constant or literal, one comparison, one removed, swapped or added statement (an added statement is one call or assignment with no condition of its own,
   such as a side effect the spec forbids), one dropped guard or swapped argument, one wrong variable, one returned value replaced by a neutral one. Never a new branch, a new condition, a new parameter or
   a special case for an input (`if x == 0 ...`, `... if a >= 0 else ...`); an added call that branches on its input, a call that does not branch replaced by one that does, or an argument added to one, such as `abs`, `max` or `min`, is a new branch too: that is a different program, not a careless edit, and a test that does
   not catch it is not weak.
3. The number of mutants is the cap of the pipeline's sensor policy when there is one; otherwise every assertion surface that carries a
   requirement, stopping once every requirement's test has failed once. No number is invented here. A fault you find BY READING that the
   tests would not catch (for example a palindrome input, which an in-place reversal leaves unchanged: the mutant adds `xs.reverse()` where the spec says the list is left unchanged), a
   careless edit as item 2 says, is run as a mutant, beyond that cap. If
   it cannot be run, it is a finding of severity `major`, never a `## Faults` row (item 9: a row you did not run is never written) and never
   `minor`; its `What` names its class and every `FR-###` as item 7 says. Two downgrades stand: under `--survivors minor` (item 7) such a fault
   is `minor`, like any survivor; and in a scoped later round (V9) this applies inside the scope only, while outside it the pipeline's scope
   rule (a weakness outside the scope is `minor`) wins.
4. Run the tests that name the mutated file first, then the feature's tests.
5. A **kill** is a test that fails by an ASSERTION (the run's output shows `AssertionError`, `assert`, `FAILED` or `expected ... got`). An import error, a syntax error or a collection error is no kill, and a
   mutant that crashes the code before any test asserts is not counted.
6. Clear or disable the build cache, the bytecode and any watch-mode runner for that run. When a mutant you expected to fail passes, check that
   the run saw the changed file before you call the test weak.
7. A survivor is a row `no` in `## Faults` and a finding. `--survivors minor` (the owner's `verifier.survivor` lever) lists a survivor of
   severity `minor` and does not refuse, when the minor finding names it (its `What` quotes the fault's `Fault` cell or cites the fault's first `path:NN`); the default refuses any survivor.
   A survivor's finding names, in its `What` cell, the CLASS (the kind of input or assertion the tests lack: an input the fault leaves unchanged,
   the value just past a boundary, an exact value where a range is asserted) and every `FR-###` whose tests share it, so the builder fixes the
   class and not the one test.
8. At the end the real tree is untouched: `git status --porcelain` prints nothing.
9. **At risk tier A and B the table is required** (the gate reads the tier itself, section 5, and refuses `faults-missing` in branch mode when the table has no row).
   When the change has no line a mutant can break (it only moves a file, or edits configuration that no code reads), write ONE row: `Fault` says why nothing could be
   mutated, `Killed` is `waived`, `Evidence` cites the file (`path.ext:NN`). The gate accepts it with `WARNING faults-waived`, and the owner reads that warning. A `waived`
   row beside any other row is a survivor (`fault-survived`), and a row you did not run is never written. A later round (V9) that writes any mutant row removes
   the `waived` row in the same rewrite: the new row shows that a line could be broken. Left beside it, the `waived` row is a survivor and the gate refuses.

## 4. The report

The gate reads English keys whatever the language of your prose. One key per line, bold key, colon, value. The template, then a worked example that
the gate passes (copy the template, never the example's values):

```verification-template
# <feature> Verification

**Verdict**: [PASS | FAIL]
**Verifier**: <independent | self-verified>
**Base**: <7 to 40 hex: the commit the change starts from>
**Head**: <7 to 40 hex: the last commit you verified>
**Code hash**: <the line printed by speckit-gate.py hash>
**Gate**: `<the gate command>` exit <n>
**Walked**: <only for a feature in walk.features: the URL> <n> scenarios, <m> screenshots
**Round**: <1>

## Criteria

| ID | Holds | Test | Evidence |
|---|---|---|---|
| FR-001 | <yes | no> | <test file::test name> | <path.ext:NN; path.ext:NN> |

## Faults

| Fault | Killed | Evidence |
|---|---|---|
| <the mutant, in words; or why nothing could be mutated> | <yes | no | waived> | <path.ext:NN; the test that failed> |

## Findings

| ID | Severity | What | Closed |
|---|---|---|---|
| F-1 | <blocker | major | minor> | <what is wrong, naming any FR row that is `no`> | <- or the commit that closed it> |

## Notes

Commands run, each with its exit code and last output line, then prose in any language.
```

```verification-example
# sample Verification

**Verdict**: PASS
**Verifier**: independent
**Base**: 3f2a9c1d0b7e4a55c6d8e9f01234567890abcdef
**Head**: 9a8b7c6d5e4f30211a2b3c4d5e6f708192a3b4c5
**Code hash**: sha256:0f1e2d3c4b5a69788796a5b4c3d2e1f00112233445566778899aabbccddeeff0
**Gate**: `python -m pytest -q` exit 0
**Round**: 1

## Criteria

| ID | Holds | Test | Evidence |
|---|---|---|---|
| FR-001 | yes | tests/test_notes.py::test_create_returns_201 | src/notes.py:42; tests/test_notes.py:10 |
| FR-002 | yes | tests/test_notes.py::test_blank_title_is_rejected | src/notes.py:57; tests/test_notes.py:31 |

## Faults

| Fault | Killed | Evidence |
|---|---|---|
| status 201 -> 200 | yes | src/notes.py:42; tests/test_notes.py:10 |

## Findings

| ID | Severity | What | Closed |
|---|---|---|---|
| F-1 | minor | the empty-title message names no field | - |

## Notes

Commands run: `python -m pytest -q` exit 0 (5 passed); mutant 1 (status 201 -> 200), `python -m pytest tests/test_notes.py -q` exit 1 (1 failed, an AssertionError). Prose in any language.
```

**Two cells you fill by hand.** `Closed` is `-` while a finding is open. When the builder's later commit fixed it, write that commit's hash (7 to 40 lowercase hex, `git log --format=%h`), never a branch or tag name, never the commit of your own report and never the
receipt's: the gate needs it to be a commit of this change, an ancestor of `**Head**` and newer than `**Base**` (Head itself is fine), so the fix is committed and Head moved past it (the PROVE step run again) before the cell can name it. A `minor`
finding may stay `-` (a warning); a `blocker` or `major` finding that stays `-` refuses. `Evidence` is read at `**Head**` and the gate checks one thing: each cited `path:NN` exists there (the file has at least NN lines, `evidence-dangling`); it cannot tell
whether that line still holds the code you mean. After a round that moved code, re-read every cell of every row you keep and update the numbers that moved: a number that still exists but points at other code passes the gate and is wrong.

Rules the gate enforces: exactly one `**Verdict**:` line (`PASS` or `FAIL`; both words, or the brackets of the template, is unfilled); every `FR-###` of
`spec.md` has a row; every row has `Holds` = `yes`, a `Test` that names a real test (not `-`, `none`, `n/a`, `tbd`, `todo`, `manual`), and an `Evidence` cell
with at least one `path.ext:NN`; a row `no` must be named by a finding; an open `blocker` or `major` finding refuses (an open `minor` is a warning); a
`Closed` commit must exist and be an ancestor of `**Head**`; a survived fault refuses; in branch mode a feature of risk tier A or B needs a Faults table with a row (`faults-missing`), and a tier A report written `self-verified` refuses (`verifier-not-independent`); the `**Gate**` line must exist with exit 0; the title names the
feature. Anything inside a fenced block or an HTML comment is not data. The code hash ignores ARTIFACTS only: `specs/<feature>/*.md`, `specs/<feature>/checklists/*.md`, `specs/<feature>/gate-receipt.json`, the markdown under `docs/`, the json of `docs/process/`, the constitution (`.specify/memory/*.md`) and `.specify/feature.json`.
Everything else is code and is in the hash: every script, template, extension and skill under `.specify/` and `.claude/` and any file that is not markdown under `specs/` or `docs/` (a script, a Makefile, a `conftest.py`), because an unattended pipeline runs those.
So the report's commit, the receipt's and the constitution's leave the hash unchanged, a commit that changes any code after the verification makes it `stale`, and a Spec Kit install or upgrade after the verification makes every verified feature `stale` on purpose: verify it again. A file your tests read that is one of the artifacts is outside the binding.

## 5. The gate's verdicts, exit codes and every refusal

`speckit-gate.py check` exits **0** done, **1** not done (one `refused: <key>: <detail>` line for EVERY reason, never only the first), **2** could not
gate (not a git repository without `--parse-only`, no `specs/` directory, no feature directory, no `.specify/`, a file that is unreadable, binary,
not UTF-8, larger than 4 MiB or not a regular file, git unable to answer, a roadmap file the risk tier is read from that is unreadable or malformed, usage). 2 is never a pass. The
last line is `speckit-gate: <feature> done (...)` or `speckit-gate: <feature> not done (<k> refusals)`; `--json` prints one object. `--parse-only`
skips what needs git and the install check, and says so on its first line; it is an offline reading of the files, so `status --parse-only` calls a passing report `built-unverified`, never `done`, and the last line of `check --parse-only` says the same (`speckit-gate: <feature> built-unverified (parse-only mode: ...)`, exit 0 on a clean reading)
(only a gate that bound the report to the code, `check` without the flag, or `status` without it in a repository, can say `done`). Flags: `--survivors blocker|minor`, `--require-faults` (an absent or empty
Faults table is `faults-missing` at every tier and in every mode; the project's gate command may add it), `--tier A|B|C` (raises the tier the gate reads; it never lowers it), `--main`.

**The risk tier.** In branch mode the gate reads the feature's risk tier itself, by the rule `feature-brief.py` prints (the floor from the
entry's size and dimensions, raised by a stated tier), from the roadmap files as the main branch has them committed and as the checkout has them, and takes the highest
of those and of `--tier`: a branch can raise its tier, never lower it. Under `--parse-only`, which asks git nothing, it reads the checkout's roadmap files and `--tier`
only. At tier A and B an absent or empty Faults table is `faults-missing`. At tier A a `self-verified` report is `verifier-not-independent`; at tier B and C it is accepted with `WARNING self-verified`. At tier C, and for a feature
no roadmap names, a missing Faults table does not block, and the sensor's survivors still block (`fault-survived`) whenever a table exists; when a roadmap file
exists and names no such entry, the gate says so with `WARNING tier-unknown`. Frozen mode reads no tier: a
report already in main's history keeps the verdict it was merged with, so `check` runs in branch mode before the merge (section 6).

The branch decides the mode. On the main branch (or a detached HEAD that is an ancestor of main) the gate is in **frozen mode**: the recorded
`Base..Head` is recomputed and must hash to the recorded `Code hash` (`hash-mismatch` otherwise), `Head` must be in main's history, `spec.md` and
`tasks.md` must exist at `Head` with every task done, the commit that first added `specs/<feature>` must be `Head` or its ancestor, and every `Closed`
commit must lie in `Base..Head`, and on a detached HEAD that is not main's own tip the directory `specs/<feature>` must be the very tree main's tip has;
a failure of any of these is `frozen-unverifiable`. A receipt can never make a report pass (it is forgeable from public
data). Anywhere else the gate is in **branch mode**: the hash is recomputed over the merge-base with main and `HEAD` (`stale` if the code changed
since), and uncommitted or untracked paths other than a feature's markdown, checklists and receipt under `specs/` are `dirty-tree`.

In BOTH modes the gate judges what a merge would bring, which is the COMMITTED state: every file it judges (`spec.md`, `plan.md`, `tasks.md`, `verification.md` and every file of `checklists/`) must be the
file HEAD has, byte for byte as git would commit it (an edit not committed, a staged one, a file that is untracked or ignored, or a file deleted from the working tree is `artifact-uncommitted`, exit 1). The
receipt is not judged, so `gate-run.py --receipt` may leave it uncommitted until the builder's last PROVE step commits it. So the order is: the task list alone (the cycle's step 5, `tasks: <feature>`), then the code, the specs and the ticked tasks in one commit, then `gate-run.py`, then
`gate-run.py --receipt`, then the receipt alone, then your report alone (V7), and only then `check`. Frozen mode judges the checked-out commit's files in the same way and re-reads `spec.md` and `tasks.md`
at the report's Head besides.

The refusal keys, one per line (the repository's consistency check compares this block with the gate's table in both directions):

```refusal-keys
no-spec
no-plan
no-tasks
tasks-open
tasks-empty
markers
checklist-open
no-report
fence-open
feature-mismatch
section-duplicate
verdict-missing
verdict-duplicate
verdict-unfilled
verdict-invalid
verdict-fail
verifier-missing
verifier-invalid
verifier-not-independent
commits-missing
hash-malformed
no-requirements
requirement-unreadable
criteria-missing
criteria-not-holding
test-missing
evidence-missing
finding-missing
finding-open
fault-survived
faults-missing
gate-not-recorded
receipt-disagrees
closed-unknown
closed-not-ancestor
stale
evidence-dangling
dirty-tree
artifact-uncommitted
nothing-to-verify
hash-mismatch
frozen-unverifiable
main-not-configured
head-not-in-branch
head-before-code-change
symlink-refused
walk-missing
task-removed
```

| key | what it means and what to do |
|---|---|
| `no-spec` `no-plan` `no-tasks` | the artifact is missing in an existing feature directory: the builder did not finish the cycle |
| `tasks-open` `tasks-empty` | a task-list line is open. A task-list line is a list item (any marker, number, `>` quote or `<li>`), or a table row whose first cell begins with a task id (`T` and three or more digits). It is done only when its box is exactly `[x]` or `[X]` at the head of the item, followed by a space or the end of the line, and it carries no blank `[ ]` anywhere else. Every other box form is open: `[x ]`, `[-]`, `[~]`, `[no]`, a symbol, an HTML checkbox (`<input type=checkbox>`, checked or not), a box after the id (`- T004 [ ] x`), inside emphasis (`- **[ ] T004**`), or in a table row (`\| T004 \| [ ] \|`); and so is a list item or row that BEGINS with a task id and has no box at its head (`- T004 pending`). Such a line (or a row with the id in a later cell) is a note about the task, not a task line, when it carries no box and no other bracket group of one to three characters, a `[1]` footnote included (Spec Kit's `[P]` and `[US1]` tags, a link and a reference definition aside), and the same id has a done line of its own outside fences and comments (`- [x] T004 ...`, the id first after the box): `- T001 blocks everything` under a ticked T001 passes, `- T004 pending` with no done line for T004 stays open. A line that only mentions an id in prose (`- depends on T004`, a paragraph) is not a task line, a `[1]` footnote in the middle of an item is not a box, and a code span hides its contents. A lone carriage return is a line break. `tasks.md` with no task line is `tasks-empty` |
| `markers` | a `[NEEDS CLARIFICATION` marker is left in `spec.md` or `plan.md` |
| `checklist-open` | `checklists/requirements.md` has an open item: the same rule as `tasks-open` (without its note exception), with any box that is not exactly `[x]` or `[X]` at the head of an item open (`[no]`, `[N/A]` and a symbol too), and a blank `[ ]` anywhere in an item |
| `no-report` | `verification.md` does not exist |
| `fence-open` | a fenced block or an HTML comment is never closed in a file the gate reads: the rest of the file would be hidden |
| `feature-mismatch` | the report's title is not `# <feature> Verification` |
| `section-duplicate` | a second Criteria, Faults or Findings section, or a second table inside one |
| `verdict-missing` `verdict-duplicate` `verdict-unfilled` `verdict-invalid` `verdict-fail` | no Verdict line; two Verdict lines; both words or the template's brackets; a value that is neither PASS nor FAIL (a translated word is invalid); the verdict is FAIL (the report is still read for the other keys) |
| `verifier-missing` `verifier-invalid` | no Verifier line; the value is not exactly `independent` or `self-verified`, with at most a remark in parentheses after it (`independent (a second agent)`); `independent-not-really`, `independent.` and `independent but the builder helped` are invalid |
| `verifier-not-independent` | branch mode or `--parse-only`, risk tier A: the Verifier is `self-verified`. Neither the verifier nor the builder corrects it: a separate agent, or a person, verifies the feature again (section 1) |
| `commits-missing` `hash-malformed` | Base or Head absent, not 7 to 40 lowercase hex, or (in branch mode) not a commit here; the Code hash is not `sha256:` plus 64 lowercase hex |
| `no-requirements` `requirement-unreadable` | `spec.md` has no `- **FR-###**` line. A requirement line is a list item (`-` or `*`, a space, then the id in bold: `**FR-` three or more digits `**`) and nothing else is one. A list item, a heading (`### FR-003 x`, one to six marks) or a table row (`| FR-003 | x |`) that BEGINS with an FR-looking id in any other form (`- FR-002: x`, `- **FR-002:** x`, `1. **FR-002**`, `- **FR-02**`, `- *FR-002*`, a quoted item, an id written with a non-breaking hyphen or another Unicode dash, or with fullwidth letters or digits, or any other Unicode decimal digits) is `requirement-unreadable` rather than a requirement that silently needs no row: write it as `- **FR-002**: x`, or word the item so that it does not begin with the id. A plain paragraph that mentions or begins with an id (`FR-002 is covered`), a heading or table row that does not begin with one (`### Functional requirements`, `| ID | Requirement |`) and a table row whose id is in a later cell are not refused and are not requirements (a paragraph that begins with a bold `**FR-003**: x` is the exception: it is read as a list item, because `*` is a list marker, and is refused as before). Not refused, because the gate reads only a line that begins with the id: a setext heading (`FR-003 x` then `===` or `---`), a table row with no leading pipe, a heading or row nested in a list (`- ### FR-003`), an id containing zero-width characters, and small-caps or ligature spellings. |
| `criteria-missing` `criteria-not-holding` `test-missing` `evidence-missing` | a requirement with no row; a row whose `Holds` is not `yes`; a row naming no real test; a row citing no `path.ext:NN`. The `Test` cell is the verifier's claim, and the gate does NOT check it against the repository: it refuses only a placeholder, a cell that is empty or opens with `-`, `none`, `n/a`, `na`, `tbd`, `todo`, `manual` or `manually` (so `manual test` and `TODO: write it` are placeholders and `manual/test_x.py::t` is a path), and never looks for the named file or test. Whether that test exists and would fail if the claim were false is V3, which only the verifier's own reading can settle (a cell may name a test that does not exist and pass the gate) |
| `finding-missing` `finding-open` | a row `no` that no finding names; a `blocker` or `major` finding whose `Closed` is `-` |
| `fault-survived` | a fault whose `Killed` is not `yes` (a `waived` row is the one exception, when it is the table's only row: V5, item 9); `--survivors minor` turns it into a printed note ONLY when a finding of severity `minor` names it (that finding's `What` quotes the fault's `Fault` cell, or cites the fault's first `path:NN`): a survivor that no minor finding names, however many unrelated minor findings there are, and one that only a `major` or `blocker` finding names, stays `fault-survived` |
| `faults-missing` | no Faults table, or one with no row, where one is required: risk tier A or B in branch mode or under `--parse-only` (section 5, "The risk tier"), or `--require-faults` in any mode. A reason about the FORM of the report: the verifier runs V5 and writes the rows it got (V8), never a row nobody ran; a table whose only row is `waived` satisfies it |
| `gate-not-recorded` | the `**Gate**` line is absent, is not `` `<command>` exit <n> ``, or its exit is not 0. The grammar: the command in backticks, `exit`, a number with no leading zero (`exit 0`; `exit 00` is not it), and after it nothing, or one parenthesis that opens with a digit, as `(5 passed)` or `(123 passed in 4.2s)`; a parenthesis that counts a failure or an error (`(2 passed, 1 failed)`) and any other text after the exit (`(but actually failed)`) is refused. Put prose in `## Notes` |
| `receipt-disagrees` | a `gate-receipt.json` exists and does not parse, has not exactly the 11 keys, or disagrees with the report; an absent receipt is fine |
| `closed-unknown` `closed-not-ancestor` | a `Closed` token that is not a commit of this repository (a hex-looking tag or branch name too); a Closed commit that is not an ancestor of Head, or (branch mode) is Base itself or older: a finding is closed by a commit of this change, `Base..Head` (Head itself is fine; frozen mode reports the same condition as `frozen-unverifiable`) |
| `stale` | branch mode: the code changed after it was verified; run V7 and V8 again on the new code |
| `evidence-dangling` | a cited `path:NN` does not exist at `Head` (the file is absent or has fewer than NN lines) |
| `dirty-tree` | branch mode: uncommitted or untracked paths other than a feature's markdown, checklists and receipt under `specs/`; commit, delete or ignore them (append `__pycache__/` to `.gitignore`, never overwrite it; run tests with `PYTHONDONTWRITEBYTECODE=1`) |
| `artifact-uncommitted` | either mode: a file the gate judged (`spec.md`, `plan.md`, `tasks.md`, `verification.md`, a file of `checklists/`) is not the committed one: it is modified or staged but not committed, untracked, ignored or deleted from the working tree. A merge brings the committed state, so commit it (the report alone, V7) or restore it; the receipt and a feature's other markdown are not judged |
| `nothing-to-verify` | the verified change touches nothing but artifacts (see section 4: no code). It is also what the same `check` says in the checkout of a feature branch AFTER a fast-forward merge (that checkout now equals main, so nothing differs): exit 1, while on the main checkout, in frozen mode, it says `done` and exits 0. Run `check` on main after a merge; this exit is not a failure of the feature |
| `hash-mismatch` | frozen mode: the recorded range does not hash to the recorded Code hash (a doctored record) |
| `main-not-configured` | `--main` named anything but the project's configured main branch (the checked-out feature branch, a tag, a remote ref, a sha, a ref spelled any other way; `main` and `refs/heads/main` are the same). The gate judges against the configured main and refuses. Frozen mode against a moved main would recompute only the recorded range, so code edited after the verification could pass |
| `head-not-in-branch` `head-before-code-change` | branch mode: the report's Head is not a commit of the branch's own range (it is main's commit, an older one, another branch's, or one a rebase left out of the history: verify again after a rebase); the code changed between Head and HEAD with the hash still matching (Head set too early). A commit after Head that touches only artifacts (the report, the receipt, a feature's markdown, the constitution) is free |
| `symlink-refused` | `specs/`, the feature directory, `checklists/` or one of the files the gate reads is a symbolic link: nothing is read through it. Replace it with a regular file |
| `frozen-unverifiable` | frozen mode: the report's Head is not in main's history, or the verified commits are gone, or the extra requirements above fail; for those the text says: merge with a fast-forward or `--no-ff`, or re-verify on main. A squash or a rebase-merge reads as not done, on purpose. Or the checkout is detached at an older commit of main and `specs/<feature>` there is not the tree main's tip has: the text then says to check out the main branch and ask the gate there (nothing is wrong with the feature; the gate was asked from a commit that no longer shows what main has) |
| `walk-missing` | main's `docs/process/pipeline.json` lists this feature in `walk.features` and the report has no `**Walked**` line, or the line is not `**Walked**: <url> <n> scenarios, <m> screenshots` with `<n>` a number of 1 or more and `<m>` equal to `<n>`. Walk it (V2) and write the line. The gate checks the line, never the screenshots: like `**Gate**`, the line is your claim, and the screenshots are the owner's evidence. A feature with no screen is taken out of `walk.features` by the owner, never by an agent |
| `task-removed` | either mode: a task id that a committed `tasks.md` of the judged range held (branch mode: merge-base..HEAD; frozen mode: Base..Head), or that the base held, is gone from the `tasks.md` the gate judged, and no line `- Removed: T<n> — <reason>` declares it. A task is ticked when it is done, never deleted; a renumbered list (T003 written as T004) reads as a removal. Put the line back and finish the task, or declare the removal with its reason, which the verifier judges (V1) |

Warnings never refuse and print as `WARNING <word>: <detail>`; the words, one per line:

```warning-words
self-verified
tasks-no-tests
criteria-extra
finding-open-minor
checklist-review-open
fault-survived
binding
hidden-open-row
faults-waived
tier-unknown
tasks-unrecorded
```

`self-verified` is the disclosed path of section 1; `tasks-no-tests` says no task line writes a test (a task that only runs the existing suite does not
count); `criteria-extra` is a row for an id `spec.md` does not have; `finding-open-minor` a minor finding still open; `checklist-review-open` an open
item of a reviewer-owned checklist; `fault-survived` a survivor that `--survivors minor` made a note; `binding` the kernel's note about the verified
commits (for example the base moved after a rebase); `hidden-open-row` a closed HTML comment hides an open box or a Findings row; `faults-waived` a Faults table whose only row says nothing could be mutated (V5, item 9);
`tier-unknown` a roadmap file exists but names no `### <feature>` entry for this feature, so no risk tier was read and the tier rules of section 5 did not apply (a renamed or
deleted entry, or a feature built outside the roadmap); rename the entry or the feature directory when that is wrong.
`tasks-unrecorded` no commit of the judged range holds `specs/<feature>/tasks.md` alone (a commit that changes nothing outside `specs/<feature>/`) before the first commit of the range that changes a path outside it, and the base holds none, so a task deleted before the code commit cannot be seen: the list is committed after the tasks step (`references/speckit-cycle.md` section 2b, step 5); a builder who squashes that commit into the code commit leaves only this warning.
A pass also prints
`Auto-decided: N`, the count of assumptions the builder decided alone, a list for the owner and never a refusal.

## 6. The honest limit

The gate proves that the report is complete, internally consistent, current, and cites things that exist. It does NOT prove that an agent ran the
tests or judged them well. The residuals, named so nobody reads a green exit as more than it is:

- A frozen `done` certifies the RECORDED RANGE `Base..Head`, not main's current code: a later breaking commit on main still passes, and code committed after `Head` and then merged with a
  fast-forward is `stale` in branch mode but not in frozen mode. Run `check` in branch mode on the exact tip that will be merged, before the merge.
- The same limit covers a LATER DELETION OR REVERT: after the merge, `git rm src/extra.py` (or a revert of the feature's commits) on main leaves the feature `done` in frozen mode. The gate does not compare that range's files with main's tip, because it cannot tell a revert from a later feature that legitimately edits, renames or removes the file, and refusing both would make every refactor a regression of the features before it. The barrier's full gate on main's tip (the project's own tests) is what catches a revert.
- A hand-rewritten report with a correct Code hash passes too: the hash is public data (anyone can compute it with `speckit-gate.py hash`), so it proves the report matches the code, not who wrote the report.
- A `**Verdict**: PASS` above a sentence in the notes that says the work is unfinished passes (the gate does not read prose; a corpus case records this on purpose).
- A forger who points Base and Head at real old commits can still pass frozen mode: the control for that is the separation of builder and verifier roles, not the gate.
- The scope of the hash is a list of artifacts, not a promise about directories: the markdown under `docs/`, the json of `docs/process/` and the constitution are outside it. The pipeline's own gate command is bound apart (the main-gate record's `commandSha256` and the committed copy on main), and a constitution edit after the verification is not in the hash. What is outside the hash is TEXT AN AGENT READS AND OBEYS, so instructions written there after the verification (a markdown payload under `docs/`, in `docs/process/` or in the constitution) leave the feature `done`: the control is the verifier's own reading of those files in the diff, never the gate. One part of that is no longer only a reading: a change to a KEY of `docs/process/pipeline.json` (the gate, `confirmed`, `mergeGate`, `verifier.survivor`, `manager.*` and the rest) is REFUSED at the merge by `scripts/config-guard.py`, which compares the file at the two commits and exits non-zero on any changed key, so a feature branch cannot change what the main branch's runners execute; a forged markdown payload under `docs/` or in the constitution is still the verifier's reading, and the guard sees commits only.
- A forgeable receipt: `gate-receipt.json` is a text file in the tree, and a builder who writes one can replace the verifier's own gate run at V2 (the gate takes an agreeing receipt as extra
  evidence and never as a pass, but V2 may skip the run on it). `gate-run.py --status` reads the machine's record, which the file cannot forge, but only in the repository where the gate ran.
  Only role separation controls the rest.
- A self-ticked checklist: W1 has the builder fill and tick `checklists/requirements.md` itself, and the gate cannot tell a ticked box from a true one.
- A by-hand PASS: a verifier who writes "verified by hand", with mutants run in a scratch copy that nobody can inspect, passes the gate the same as one who ran them. The control is the
  verifier's own execution, which V2 to V6 require with the command and its output in `## Notes`; the gate cannot check that they are there, so a skipped check (V4's own examples, a mutant, the V6 guard) passes the same. Only V6 is run again by a machine, and only inside a pipeline, by its merger.
- A citation of the wrong line: `Evidence` is checked for existence only (section 4, `evidence-dangling`), so a `path:NN` that names a real line of the right file but not the code or assertion the row claims passes. Only a reading of the report catches it.
- A table is not a mutant: at tier A and B the gate checks that a Faults row exists, not that anyone ran it. A `yes` row and a `waived` row are the verifier's claims,
  and the `faults-waived` warning is there for the owner to read.
- The tier is the roadmap's: the gate reads it from the entry's size, dimensions and stated tier, so an entry that understates the feature gives a lower tier, and only
  the roadmap's author catches it. A report merged without the branch-mode `check` (by hand) keeps its verdict on main, because frozen mode reads no tier.

A self-verified PASS is disclosed in the report and by the gate's warning, never silent, and at risk tier A it is refused.
