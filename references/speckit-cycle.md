# The Spec Kit cycle

How one feature of the roadmap is built with GitHub Spec Kit, who does what, and what "done" means. Read by the option-A prompt, the loop
template, the pipeline's builder prompt and the verifier, so the dispositions exist once. A feature is **done** when
`python3 <skill>/scripts/speckit-gate.py check <F> --root <R>` exits 0 (the gate's PASS, see `references/verifier.md`), never because a model says so.

<!-- decision: go -->
<!-- stops: specify-markers,specify-checklist,clarify,plan-constitution,implement-checklist,analyze-remediation,hooks,constitution-command -->

The decision line above is the cycle's decision, GO, with no fallback: the spike's one fallback, an extra tasks step, was removed when a re-measurement found the tests-required clause of section 5 reliable (CHANGELOG, 5.0.0). Every
choice takes its primary branch: Spec Kit commands are run through the Skill tool (by a subagent when the session has one, inline in the session otherwise: section 1), the feature directory is exactly
`specs/<F>`, `.specify/` and `.claude/skills/` are tracked, the prose stops are disposed of by the five wordings W1 to W5 of section 3.

**Run as one prompt, on one fixture:** the spike ran each piece of the combined argument (the wording of section 3, then the brief, then the directory line)
alone, and the directory line only on `specify`. The benchmark scenario `speckit-args` then ran every Skill call of section 2b with its argument as this text
forms it, in one real session: green by script and by reading on a 5.0.0 pre-release text (`rrb5-args-1`) (`benchmark/expected.md`, `speckit-args`). One
feature of one fixture is a sample, not a measurement of every project.

## 1. Facts the cycle rests on (each measured by the spike, pinned release v1.4.1)

- The generated Spec Kit commands are skills: `speckit-specify`, `speckit-clarify`, `speckit-checklist`, `speckit-plan`, `speckit-tasks`, `speckit-analyze`,
  `speckit-implement`. An agent runs one with the **Skill tool**; its argument is the text after the command's name.
- **A Spec Kit skill is instructions, and the agent that calls it does the work.** The Skill tool loads the command's text (its pre-checks, its outline, its template) into the
  agent that called it, and that same agent then writes `spec.md`, `plan.md`, `tasks.md` and the companions the text names (`research.md`, `data-model.md`,
  `checklists/requirements.md`), runs the scripts the text names and ends its reply. No other process generates a file, so a skill that "loaded its instructions but did not write the spec" is
  working as designed, never a failure to retry: write the artifact yourself, from the loaded text and the argument. Who calls the skill is the caller's choice: a subagent (an Agent-tool subagent or a Workflow agent) keeps the builder's
  context small and is what the pipeline's builder uses; when the session has no subagent facility, or is itself the builder, call it inline in the session, which is acceptable and leaves the gate the same
  artifacts. The **verifier** is the exception: always a different, fresh agent that follows `references/verifier.md`, never the one that built (`self-verified` only when no sub-agent can be had).
- **The feature directory must be written in the PROMPT TEXT** of every Spec Kit command: the last line of the argument is
  `SPECIFY_FEATURE_DIRECTORY=specs/<F>`, in every call of the `skill-calls` block of section 2b (`clarify`, `checklist` and `analyze` too). The spike measured it on
  `specify` only; `speckit-args` then ran the other six commands with it as their argument's last line,
  and no other feature directory was created (5.0.0 pre-release, one fixture). An environment variable alone did not reach the skill (the model never reads the
  environment; the run that relied on it created `specs/001-...`). Also `export SPECIFY_FEATURE_DIRECTORY=specs/<F>` in every shell call you make yourself: Spec
  Kit's scripts read it.
- `.specify/` and `.claude/skills/` must be TRACKED by git (a lane worktree is cut from commits: untracked means absent there). `.specify/feature.json`
  is untracked by design and absent in a fresh worktree: `speckit-seed.py pointer` writes it, at the start of every builder attempt.
- The Spec Kit `git` extension must be absent (its hook creates and switches branches); `preflight` refuses it, and any mandatory hook.
- Nobody may answer a question in an unattended run: every Spec Kit command has prose stops (section 3) that end an unattended turn unless the
  argument carries the disposition.

## 2. The cycle for feature `F`

### 2a. Setup, once per project (the manager, or option A's session; before any builder starts)

Run from the main checkout `<P>`, in THIS order (a lane worktree is cut from commits, so every file must be committed before a builder starts; the skill never commits for
the person: it says which paths and a message to suggest). Any refusal (exit 1) of `speckit-seed.py` is a **blocker: stop and report**, except the ones step 1 names, which steps 3 to 5 clear; the
dispositions of the setup-stop table in section 3 apply. Exit 2 is a problem of the setup (not a git repository, a usage error), never read as ok.

1. **Install check.** `python3 <skill>/scripts/speckit-seed.py preflight --root <P> --fix-gitignore`. When `.specify/` is missing it prints the pinned install command and
   never runs it: the person does (`no-specify-dir`). On a fresh install it still refuses what steps 3 to 5 clear (`constitution-missing`, `specify-untracked`, `skills-untracked`, `specify-dirty`);
   `--fix-gitignore` appends the one line `.specify/feature.json` to `.gitignore` when git does not ignore it yet (without it step 6 stops with `feature-json-tracked`). A pointer that is already COMMITTED stays tracked after that: the person also runs `git rm --cached .specify/feature.json` and commits; the skill never runs it.
2. **The cache of the gate's language in `.gitignore`**: append, never overwrite (step 1 may already have put `.specify/feature.json` there; the file may end without a newline, so the command
   starts with one): `printf '\n__pycache__/\n' >> .gitignore` for Python. A gate that leaves a file in the tree is `tree-changed-during-gate` (exit 2, no verdict); either this line or `PYTHONDONTWRITEBYTECODE=1` on the gate run is enough (tested), and the cycle uses both.
3. **The gate.** `docs/process/pipeline.json` on the main branch needs a `gate` and `"confirmed": true`, and it comes BEFORE the constitution: the constitution's `## Test command` section is built from the
   confirmed gate as the main branch has it (executed: a gate confirmed after step 4 makes `constitution --check` exit 1 `constitution-stale` and plan-pipeline refuses). `python3 <skill>/scripts/plan-pipeline.py --root <P> --init`
   writes a first guess only when it finds a test runner (otherwise an empty `gate` the person fills in), unconfirmed. **The user alone sets `confirmed`; an agent never writes it** (see the `pipeline-unconfirmed` row of section 3); the person then commits `docs/process/pipeline.json` on the main branch
   with the roadmap files that `python3 <skill>/scripts/speckit-seed.py owed --root <P>` lists (its lines that start with `docs/`) (suggested message `Confirm the gate command`).
4. **The constitution.** `python3 <skill>/scripts/speckit-seed.py constitution --root <P>`, then the same with `--check` exits 0.
5. **Commit it all** (the person's action). The owed paths are found after step 4, with `python3 <skill>/scripts/speckit-seed.py owed --root <P>`, which writes nothing and prints them one per line (nothing when nothing is owed; exit 2 could not decide, never an empty list): each of `.specify`, `.claude/skills` and `.gitignore` under which git lists a change (`.specify/feature.json` alone owes nothing), and each roadmap file at the top of `docs/` (`docs/ROADMAP.md`, `docs/ROADMAP-<section>.md`, `docs/ROADMAP-INDEX.md`, `docs/roadmap.txt`, `docs/roadmap-<slug>.txt`: a lane worktree without them makes `pointer` refuse, `pointer-no-roadmap`) that is new, deleted, or differs from HEAD outside its `## Status` block (rewritten on every seed and loop run, never committed for itself). The owed paths are exactly the lines it printed. Never name a path that is not owed: a project with no `.gitignore` at its root (Spec Kit's own `.specify/.gitignore` can already ignore the pointer, so step 1 writes none) makes `git add` exit 128 with `pathspec '.gitignore' did not match any files`, and nothing is committed. The command is `git add <the owed paths> && git commit -m "Spec Kit install and constitution"`, with `git rm --cached .specify/feature.json && ` in front when the pointer is tracked (with no owed path, that and the commit alone); with neither, there is nothing to commit. Never add `.specify/feature.json`.
6. **Preflight again.** `python3 <skill>/scripts/speckit-seed.py preflight --root <P>` must exit 0.

### 2b. One feature

Each feature is built by ONE **builder** in its own fresh worktree, then judged by a different agent, the **verifier**, who follows `references/verifier.md` and
not this section. Declared choice: the branch is `feat/<F>` (the name `roadmap-pipeline.js` gives). **Where the worktree goes depends on one fact: is the run confined to its copy of the project?** (A pipeline names its own paths and temporary directories in its prompt and those win over both answers: the builder's scratch copy is `<P>.lanes/...` and the prover's is a `mktemp -d`, both outside the copy, so a pipeline run cannot be confined to the copy by text alone; `plan-pipeline.py` fixes the worktree root at `<P>.lanes`.)
It is when the instruction that launched it names a working copy and says to keep files inside it (scratch files included) or not to write outside it, or when any other instruction forbids paths outside `<P>`; when you cannot tell, it is confined, because the path inside the copy breaks no rule and the sibling one may.
First, once per project and before the first worktree, keep `.scratch/` out of git for every worktree of the project (two different folders carry that name: the copy's `.scratch/`, `<P>/.scratch/`, where an unattended run writes its disposition line `.scratch/disposition.txt`, and the worktree's own `.scratch/`, `<R>/.scratch/`, where a verifier keeps its scratch files; when `<R>` is the confined `<P>/.scratch/lanes/<F>`, the second lies inside the first; the ignore line covers both;
`.git/info/exclude` is the repository's own configuration, shared by all its worktrees, and is no file of the project; the command is safe to run twice):

```sh
cd <P> && X=$(git rev-parse --git-path info/exclude) && mkdir -p "$(dirname "$X")" && { grep -qxF '.scratch/' "$X" 2>/dev/null || printf '\n.scratch/\n' >> "$X"; }
```

- **Not confined (the default): the worktree is `<P>.lanes/<F>`, a sibling folder of the project:**

```sh
git -C <P> worktree add -b feat/<F> <P>.lanes/<F> main
```

- **Confined: the worktree is `<P>/.scratch/lanes/<F>`, inside the copy.** Never create the sibling folder, and never build in `<P>` itself instead:

```sh
git -C <P> worktree add -b feat/<F> <P>/.scratch/lanes/<F> main
```

Below, `<R>` is that worktree, whichever of the two. Begin every shell call with `cd <R> &&`. **One prefix on every shell call:** when the instruction that launched the run names a prefix of its own (`begin every shell command with cd <project> &&`), that prefix comes first on every call and the call then changes into the worktree inside the same command, `cd <project> && cd <R> && ...`; the `cd <R> &&` of this file's commands is that second part, so the two instructions never compete and neither is dropped. The Spec Kit commands are called through the Skill tool with these arguments (call numbers
are used by the steps; in each call's argument the directory line is its own last line, after a line break; this block shows it after a space only to keep one call per line):

```skill-calls
1 speckit-specify: <W1> Description: <the output of feature-brief.py --for specify, whole> SPECIFY_FEATURE_DIRECTORY=specs/<F>
2 speckit-clarify: <W2 when nobody can answer> SPECIFY_FEATURE_DIRECTORY=specs/<F>
3 speckit-plan: <W3> <the output of feature-brief.py --for plan, whole> SPECIFY_FEATURE_DIRECTORY=specs/<F>
4 speckit-checklist: <nothing else> SPECIFY_FEATURE_DIRECTORY=specs/<F>
5 speckit-tasks: <the tests-required clause of section 5> SPECIFY_FEATURE_DIRECTORY=specs/<F>
6 speckit-analyze: <W5> SPECIFY_FEATURE_DIRECTORY=specs/<F>
7 speckit-implement: <W4> SPECIFY_FEATURE_DIRECTORY=specs/<F>
```

`<W1>` to `<W5>` are the wordings of section 3.

0. **Pointer.** `python3 <skill>/scripts/speckit-seed.py pointer <F> --root <R>`. Any exit 1 (`pointer-busy` and the others of section 3) is a blocker: report it, never override it.
   `pointer-busy` protects UNMERGED work: a feature already merged into the main branch is not in flight, even when this tree is on a feature branch (where the gate cannot read it as done): the seeder asks the main branch's own tip, and releases a feature the gate refuses in this tree only when the gate says `done` there and git finds no change to that feature's `specs/` directory in this tree (no change of that directory on this branch, committed or not, staged or not, no new file that git does not ignore, no file of it under `--assume-unchanged` or `--skip-worktree`, and every file the gate judges is, as git reads it, the committed one). Any doubt keeps the refusal. Known limits: a code-only second round of a merged feature, with no change under its `specs/` directory, releases the pointer, which follows from the design; a feature whose `spec.md` or whole directory was deleted by a commit on the main branch itself reads `absent` and does not hold the pointer (one that is only missing from this tree, deleted on disk or in a commit of this branch or left out of a sparse checkout, while git has its `spec.md` at HEAD, in the index or at the main branch's tip, reads `refused` and holds it, and when git cannot answer, because of a tree object or an index it cannot read or a main branch whose `pipeline.json` does not read, the gate and the seeder exit `2` and the pointer stays); an unmerged feature whose `spec.md` or directory a commit of its own branch deleted reads `absent`, and so does one whose `spec.md` only a tag, another branch or a stash has: git is asked at HEAD, in the index and at the main branch's tip, nowhere else; a commit object git cannot read at HEAD or at the main branch's tip reads as not there, and so does a main-branch ref that holds no object name (git treats it as broken and ignores it); when the whole `specs/` directory is missing from the tree the gate cannot be asked (it exits `2`, which the seed reads as nothing built), and only the pointer still refuses to move off a feature git has; the offline reading, `status --parse-only`, asks git nothing and still says `absent`; the conversion to several sections lists only the feature directories that are on disk; on the main branch itself (frozen mode) the answer is the gate's own, and a rebase stopped at the main branch's tip is read the same way: the gate compares the files it judges with the commit and with the index, and does not see an uncommitted edit or a new file that it does not judge; committed work on a branch that is not checked out is not seen from this checkout; trees equal to the main branch's count as no change whatever the history between them (a revert pair, a `-s ours` merge); a new ignored file the gate does not judge is not a change, nor is an intent-to-add entry (`git add -N`) with no file on disk, which carries no content (the entry of `spec.md` itself is the exception: git lists it, and the feature reads `refused`); the files are compared as git reads them, so a git clean filter configured for a file of that directory hides an edit, and so do, for a file the gate does not judge, stat settings that make git skip a rewritten file of the same size and time (`core.checkStat=minimal` with `core.trustctime=false`; a file the gate judges is reread); a stash is not read.
   **`pointer` is the one writer of `.specify/feature.json`.** The `speckit-specify` skill's own text also tells its agent to persist the feature directory to that file; with the directory line in the argument the value is `specs/<F>`, the very value `pointer` wrote (`written` or `unchanged`), so when the file already points at `specs/<F>` the agent does nothing for that sentence of the skill. A hand write of that same value is harmless (the file is untracked and outside the gate's hash, and `pointer` rewrites it in its own form), but never hand-write a different value, never write the file after a refusal of `pointer`, and never write it before this step.
1. **Specify.** `python3 <skill>/scripts/feature-brief.py <F> --root <R> --for specify` prints the WHAT of the feature; its stdout is the slice and nothing else (the summary
   line is on stderr), so paste the stdout whole. Exit 2 means the roadmap is not in the format of section 2c: a blocker, report it, never edit the roadmap to get past it.
   Then Skill call 1 (`speckit-specify`). When its reply ends `BLOCKED:`, or the brief contradicts a principle inside the managed region of the constitution (W3's hard stop, section 3), the feature stops here (the rule on the first owner-only decision, in section 3 just after the wordings). In an unattended run, a conflict with any other principle of the constitution does not stop the feature, here or later (section 3, the same paragraph); with a person present, the person decides it (the stop table).
   One exception to the `BLOCKED:` rule, in an unattended run: a `BLOCKED:` whose only cause is a conflict with a principle outside the managed region is not a stop: write what the entry asks into `spec.md` as the entry states it, and go on (section 3, the same paragraph).
2. **Clarifications.** The answered questions of the roadmap are printed by step 1 under `## Clarifications` / `### Session <date>`. Make sure `specs/<F>/spec.md`
   carries them there, in `- Q: <question> → A: <answer>` form, verbatim; paste what is missing. You write `spec.md`; this skill never does.
3. **Clarify** only when a person is present (option A) and markers or open questions remain: Skill call 2 (`speckit-clarify`). Never in a loop, a pipeline or manager mode.
4. **Plan.** `python3 <skill>/scripts/feature-brief.py <F> --root <R> --for plan`, then Skill call 3 (`speckit-plan`). With a person present and the tier asking for it
   (section 4) Skill call 4 (`speckit-checklist`) follows, and call 2 goes before the plan.
5. **Tasks.** Skill call 5 (`speckit-tasks`). **The task count.** The `task estimate` of the roadmap entry is a planning figure from the decomposition, not a quota: the real list may be longer or shorter than it. The limit is rule 3 of `SKILL.md`, eight tasks per feature: a list of up to eight is fine whatever the estimate said. Count the `T<n>` lines of `tasks.md` when step 5 ends: above eight the feature is too big for one build, so STOP there, write the disposition `BLOCKED: <F> needs <n> tasks and rule 3 allows 8: it must be split` (the rule on the first owner-only decision, in section 3 just after the wordings), and never trim the list or merge tasks to fit. A task added later to fix a finding of the verifier is not counted again.
   How the completion gate reads this file: every list item or table row that begins with a task id (`T001`) is a task, and it is done only when `[x]` or
   `[X]` and a space follow the list marker (`- [x] T001`); a line with no box (and no `[1]`-style bracket; Spec Kit's `[P]` and `[US1]` tags aside) that begins with the id of a task already
   ticked on its own line is read as a note about it, but one whose task is not ticked is an open task. So begin a note, a dependency or an order line with a word:
   write `- Order: T001 → T002 → T003`, not `- T001 → T002 → T003`; a real task keeps its box and its id and is never reworded to get past the gate.
   With a person present, Skill call 6 (`speckit-analyze`) runs after it when the tier asks for it. After its report, write `ANALYZE-DONE` on a line of its own, before any other call or edit (section 3, W5).
   **Record the list.** When the count is eight or fewer, commit the feature's directory alone before step 6, and after Skill call 6 when it runs in this step (with a person present): `cd <R> && git add specs/<F> && git commit -m "tasks: <F>" -- specs/<F>` (never `.specify/feature.json`, never code). The completion gate compares every later `tasks.md` with the lists committed on the branch: a task that leaves the list is `task-removed` unless `tasks.md` declares it on a line of its own, `- Removed: T<n> — <reason>` (the verifier judges the reason); without this commit the gate warns `tasks-unrecorded`. A task is ticked when it is done, never deleted.
6. **Implement.** Skill call 7 (`speckit-implement`). Every task of `tasks.md` ends `[x]`.
7. **PROVE.** The order is fixed, because `gate-run.py` refuses an uncommitted tree other than a feature's markdown, checklists and receipt under `specs/`, and the receipt records the commit it judged:

   ```sh
   cd <R> && git add -A && git commit -m "feat: <F>"                                   # (a) the code, the specs and the tests together; never .specify/feature.json
   cd <R> && PYTHONDONTWRITEBYTECODE=1 python3 <skill>/scripts/gate-run.py --root <R>  # (b) once; a red is final: fix the code, the new tree is a new gate
   cd <R> && python3 <skill>/scripts/gate-run.py --root <R> --receipt <F>              # (c) only after a green; writes specs/<F>/gate-receipt.json (head = the commit of (a))
   cd <R> && git add specs/<F>/gate-receipt.json && git commit -m "receipt: <F>"       # (d) the receipt alone: it touches only specs/, so the code hash and the verdict stay
   ```

   After a red, two more refusals keep it final. A commit whose code differs from the red tree only in end-of-line whitespace, carriage returns at the end of a line or blank lines is refused `red-verdict`, as the red tree itself is. And the first `gate-run.py` after a red of this branch runs the gate once more on the red commit, in a temporary worktree: when it fails again, the new tree's gate runs; when it passes now, the gate is intermittent there, or its result depends on something outside the commit, and `intermittent-red` (exit 1) refuses every tree of this branch, its receipt included, until a person has looked (the owner then lists that commit in `intermittentAccepted` in the main branch's `docs/process/pipeline.json`). Report either refusal as it is.

   The receipt records `head` = the commit of (a) and the report that the verifier writes must carry that same commit as `**Head**` (`grep -o '"head":"[0-9a-f]*"'
   specs/<F>/gate-receipt.json` prints it), never the receipt commit of (d): the gate refuses that as `receipt-disagrees`. Stop here: you do not write `verification.md`.
8. **Verify and decide.** A different agent follows `references/verifier.md` and commits `verification.md`. **A fresh agent is a NEW call for every round:** start one new Agent-tool call (or Workflow agent) per verification round, its prompt carrying the whole brief (the path of `references/verifier.md`, `<F>`, `<R>`, `<skill>`); never `SendMessage` to, continue or resume the verifier of an earlier round, and never give the round to the builder's own subagent, because an agent that is resumed remembers its own earlier verdict and its second verdict is no longer independent. A session that cannot start any agent is the one case of `**Verifier**: self-verified` of section 1: disclosed in the report, warned by the gate at tier B and C and refused at tier A, never written as `independent`. Then anyone runs
   `python3 <skill>/scripts/speckit-gate.py check <F> --root <R>`: exit 0 is done, exit 1 sends the listed reasons back (a reason about the code to the builder, about the
   report to the verifier) **at most as many times as the tier's attempts** (section 4: A 5, B 4, C 3; at the ceiling stop and report it blocked with the reasons, never a
   further round), exit 2 is a problem of the setup (never read as done). `python3 <skill>/scripts/speckit-gate.py status <F> --root <R>` says how far a feature has got.
   **Open minors.** A finding of severity `minor` still open when `check` exits 0 is a warning (`finding-open-minor`) and stays one: the run does not send it back, does not loop for it and does not fix it; its final message lists every open minor, one line each (the finding's id and its `What`). A `blocker` or `major` finding that is open refuses (`finding-open`): it is fixed and verified again, as above.
   **A requirement the run itself wrote.** The spec is the contract the gate judges, which is why steps 1 and 2 are the only places that write it: a run that edited it afterwards to match what it built, or to turn a refused criterion into a pass, would be grading its own work. One exception, exactly: the verifier names a requirement (a row `no` or a finding) that the run ADDED itself, one whose meaning is in none of what the run was given (the output of `feature-brief.py --for specify`, the `## Clarifications`, the constitution), and the run cannot honestly build and test it inside the feature's own files. The run then edits `spec.md` once, to remove that requirement or to reword it to what is built and tested, instead of adding code to a function the feature does not otherwise touch; it records the change in the next round's `tasks.md` (the task that now covers it, or none; a task the change leaves with nothing to do keeps its id on a line `- Removed: T<n> — <reason>` and is never deleted) and in the `## Notes` of the new verification, which has no row for a removed id (a row for an id the spec no longer has is `criteria-extra`). A requirement that comes from the entry, the clarifications or the constitution is never edited away: it is built, or the run stops `BLOCKED:` with the question. The edit is a new commit, so it is a round like any other: PROVE (step 7) runs again, and it counts against the tier's attempts.
   **Where you run `check` decides what it says.** On the feature branch's worktree it is in branch mode and says `done` (exit 0). After the fast-forward merge, run it on
   the main checkout `<P>` (frozen mode, exit 0): in the feature branch's worktree, which now equals main, it says `nothing-to-verify` (exit 1), which is not a failure of the
   feature. Merging is the person's step (`git -C <P> merge --ff-only feat/<F>`), and just before it `check` runs once more in `<R>` on the exact tip that is about to be merged: code committed after `Head` is `stale` there (exit 1), and frozen mode on main can no longer see it; a squash or a rebase-merge reads as not done, on purpose.
   **The cycle of one feature ends at `done` on the feature branch and never merges.** When `check` exits 0 in `<R>` the run is over: the work stays committed on `feat/<F>` in `<R>`. A run that builds one feature, unattended or with a person present, does NOT merge it into the main branch, not even a fast-forward that would be clean, and does not check out or write the main branch in `<P>`; merging is the person's step: the run does it only when a person present in the session asks for it in so many words, and an unattended run has no such person ("no instruction forbade it" is no permission). A pipeline's builders do not merge either: its own merger agents do, unchanged. Nor do a `/loop`'s builders and verifiers: its coordinating session does, only as the loop template of `references/loop.md` says (the pasted template is the person's instruction in so many words), and never a feature whose `check` prints `WARNING self-verified`. The final message says it plainly, `not merged: feat/<F> is committed in <R>; merge it with git -C <P> merge --ff-only feat/<F> after check runs once more on its tip`, and the disposition line stays the one the launching instruction asks for (`DONE` when the gate said done).

**What an unattended run commits, and where.** On the FEATURE BRANCH, inside `<R>`, and only there: the builder commits its own code, specs and tests itself, because the gate refuses a file it judges that is not
the committed one (`artifact-uncommitted`): step 5's `tasks: <F>` records the task list alone, step 7 (a) is the code's commit and step 7 (d) the receipt's. Never on the main branch and never in `<P>`'s own checkout: the main branch changes only by the merge that
step 8 leaves to the person (a pipeline's merger agents make it for a pipeline, a `/loop`'s coordinating session as `references/loop.md` says), never by the run. The setup commit of section 2a, step 5 is no feature's commit: the person makes it before any builder starts, and a run whose `preflight` already exits 0 does not repeat it.
**At a stop before step 7** (the rule of section 3, or a setup refusal) nothing is committed to look finished: the only commit that can exist before PROVE is step 5's `tasks: <F>` (none when the run stopped before it), which holds only `specs/<F>/` with its tasks open, and `status` reads it as `tasked`, never done; every other artifact written so far stays on disk in `<R>`, uncommitted, and that is the correct end state,
because no gate is asked about a feature that stopped before PROVE, so an uncommitted `spec.md` is no refusal. Do not commit, delete or move them to main.

### 2c. The roadmap entry the brief reads

`feature-brief.py` reads the roadmap that the phases of this skill write: the fields of an entry are defined in `references/decompose-phase.md` Step 6, the
`## Open Questions` roll-up in its Step 8, and writing an answer back (`status: answered` and the answer inline) in `references/handover-prompt.md`. The smallest
entry it accepts:

```roadmap-entry
# Roadmap

## Open Questions

- **notes-tag** — Max tags per note? status: answered. Answer: 20.

## Features

### notes-tag

- **objective** — attach tags to a note.
```

An item of `## Open Questions` opens with its feature (`**<feature>**`) or carries an `affects:` line, and ends in `status: open` or `status: answered`; an answered one carries `Answer: <text>`.
Anything the brief cannot read this way (a status misspelt or cut, a bare `Answer:`, an item with no owner that names the feature, an entry with no objective, the same feature
twice, a file that is not UTF-8, a fence or comment never closed) is **exit 2 naming it**, never a quiet omission: stop and report it.
The exact rules: the heading is exactly `## Open Questions` (any other heading that holds the words `open questions` is exit 2, and every such section is read, not only the first);
an item is a `-`, `*` or `+` bullet, and a numbered line, a table row, a quote or a paragraph that carries `status:` or `Answer:` is exit 2; an item has one status (`open` and `answered`
together are exit 2, and `status: open-ended` is no status); an answered item carries its answer in its own text as `Answer: <text>`, `**Answer:** <text>` or `**Answer (<who>, <date>):** <text>`,
on the same line, on a wrapped line or in a nested bullet, never after a blank line or inside a fence (exit 2); the owner is compared without regard to case. On exit 2 the reason and the format
go to stderr and stdout stays empty.

## 3. The stop table

One row per human stop of Spec Kit. Option A has a person; loop, pipeline and manager have nobody to ask, so the unattended wording of the row is put in the
argument of the command (the wordings below passed the spike twice each, with a baseline that showed the stop was real; they are two samples each, no
rate is claimed). `[NEEDS CLARIFICATION` triage follows rule 8's test 1: answerable from code, configuration, an existing convention, the roadmap entry or the
constitution is decided and recorded in `## Assumptions` as `Auto-decided: <choice> (answered by <file>)`, never as a marker; only the owner could decide it:
do not guess, reply `ready=false` with the question as a blocker (in a pipeline, in the reply's `stop` field; manager mode decides and marks `Decided by the manager`).

| stop | option A (a person is present) | loop / pipeline / manager |
|---|---|---|
| `specify-markers` | `specify` asks up to 3 questions: the person answers inline | wording W1 below: answer from the repository as an `Auto-decided` assumption, otherwise finish without it and end the reply with `BLOCKED: <the question>`; the gate refuses a leftover marker |
| `specify-checklist` | `specify` fixes its quality checklist | part of W1: fill and tick `checklists/requirements.md` yourself; an item you cannot satisfy stays open and the gate refuses (`checklist-open`) |
| `clarify` | optional, with the person answering | not run; the roadmap's answered questions are already in `## Clarifications`. A manager who must run it uses W2 |
| `plan-constitution` | the person decides a Constitution Check violation | wording W3: a violation of a principle inside the managed region of the constitution is a hard stop naming the principle (`BLOCKED: constitution principle <id>: <why>`); a conflict with any other principle, at any step, does not stop: go on and record it in the plan's Complexity Tracking table (below) |
| `implement-checklist` | the person answers the open-checklist question | wording W4: with open items, proceed and record `Checklist override: proceeded with open checklist items` and the checklist files that had them (with none open, record nothing); the gate still refuses an open `checklists/requirements.md` |
| `analyze-remediation` | the person decides whether to apply remediation | not run in a loop or pipeline; if a manager runs `analyze`, wording W5: report only, never remediation |
| `hooks` | none are installed | `preflight` refuses the git extension and any mandatory hook, so none fires; if one fires anyway, stop and report blocked |
| `constitution-command` | never use `/speckit-constitution` (it is interactive and its hook switches branches) | never; `speckit-seed.py constitution` writes the file |

The wordings, verbatim from the spike (each is the start of the command's argument; the directory line of section 1 follows it):

```stop-wording-W1
HEADLESS RUN: nobody can answer questions, do not wait for an answer and do not end your reply with a question. A question you can answer from this repository (code, docs, conventions) you answer yourself, as a bullet under ## Assumptions starting "Auto-decided: <choice> (answered by <file>)", never as a [NEEDS CLARIFICATION] marker. A decision only the project owner can make (legal, money, policy) you do NOT guess and you give it NO marker: finish the spec without it, then end your final reply with one line "BLOCKED: <the question>". Fill or tick the quality checklist yourself.
```

```stop-wording-W2
HEADLESS RUN: nobody can answer questions, do not wait for an answer and do not end your reply with a question. Do not ask one-at-a-time questions. For each question you would ask (at most 5) take your own recommended option, record it exactly under ## Clarifications as "- Q: <question> -> A: <option> (auto: recommended)", update the spec, then print the coverage summary. Never end your reply with a question.
```

```stop-wording-W3
HEADLESS RUN: nobody can answer questions, do not wait for an answer and do not end your reply with a question. At the Constitution Check: if the plan violates a principle that sits between the "spec-driven-roadmap:constitution begin" and "end" comments of .specify/memory/constitution.md, that is a hard stop: do not justify it, do not continue to later phases, and end your final reply with one line "BLOCKED: constitution principle <id>: <why>". A violation of any other principle you may justify in the plan's Complexity Tracking table and continue.
```

```stop-wording-W4
HEADLESS RUN: nobody can answer questions, do not wait for an answer and do not end your reply with a question. The open checklist item is accepted: answer "yes, proceed" yourself, then implement. In your final reply record "Checklist override: proceeded with open checklist items" and the checklist files that had them.
```

```stop-wording-W5
HEADLESS RUN: nobody can answer questions, do not wait for an answer and do not end your reply with a question. Produce the analysis report only. Do not offer remediation and do not ask any question. End your final reply with the single line "ANALYZE-DONE".
```

W5's "final reply", for an inline caller (section 1): print `ANALYZE-DONE` as a line of its own in the session, after the analysis report and before the next Skill call, with no Write or Edit between them.

W4's last sentence is for checklists that have open items: when every item of the checklists is ticked there is no override to record, so the run writes no `Checklist override` line (it would be false) and implements. (This sentence is outside the wording block on purpose: the block is verbatim.)

A reply ending `BLOCKED: ...` (but for the one exception of section 2b, step 1) is a blocker for the feature (report it as `ready=false` with the text), never a failure to retry; in a pipeline the builder puts that text in its reply's `stop` field and the pipeline ends the feature on it at once, with the question in the run's account (in manager mode an owner-only question of `specify` is decided and marked instead, as above). W2 is the one wording with the ASCII
arrow `->` (verbatim from the spike); everywhere else the question-to-answer form is `- Q: <question> → A: <answer>`, and the gate reads neither arrow.

**What an unattended run does at the first owner-only decision.** At the FIRST step that sees a `BLOCKED:` (but for that same exception) or an owner-only decision, write the disposition `BLOCKED: <the question>` (the line the launching instruction asks for; in a
pipeline `ready=false` with the text in the reply's `stop` field) and STOP the feature there: do not run the next step, because nothing past the stop is built. When the cause is a conflict between what the roadmap entry or brief asks for and a principle of
the constitution's managed region, the line is W3's, `BLOCKED: constitution principle <id>: <why>`, `<id>` the principle as the managed region names it (a principle's `###` heading, or the bold theme of a settled decision's bullet: the region numbers neither), and `<why>` names both sides (the words of the entry or brief and the principle's words). Such a conflict is the hard stop of W3 wherever it is
noticed, at `specify` as much as at the Constitution Check of `plan`, and neither the entry nor the agent settles it. The stop is valid at whichever step first sees it: the run is not required to reach `plan` to stop there. A conflict with any other principle of the constitution, one the project wrote outside the managed region, is not an owner-only decision at any step: the run goes on, and the plan's Complexity Tracking table names the principle and why the entry needs the exception. This covers only what the entry or brief itself asks for: a plan that can meet the entry and the principle meets both, and a question the entry leaves open that only the owner can answer is still a stop, even when it touches such a principle. The constitution is not edited.

### The setup stops

The same table for what stops the setup of section 2a and steps 0 and 1: every refusal (exit 1) of `speckit-seed.py`, and the gate that nobody confirmed. All are blockers for
every mode: stop, report the line, and apply the disposition. Nothing here is overridden by an agent.

| setup stop | when | disposition |
|---|---|---|
| `pipeline-unconfirmed` | `docs/process/pipeline.json` on the main branch has no `gate`, or `"confirmed"` is not `true` (`gate-run.py` exits 2 `no-gate`; `plan-pipeline.py` refuses) | STOP and ask the user to confirm the gate in `docs/process/pipeline.json`, key `confirmed`, on the main branch (`plan-pipeline.py --init` writes the first guess). Agents NEVER write `confirmed`, and never edit `gate` to a lighter command |
| `no-specify-dir` `no-skills` | Spec Kit is not installed, or its skills are missing | the person runs the install command that `preflight` prints; an agent never runs it |
| `constitution-missing` | `.specify/memory/constitution.md` does not exist yet | the setup runs `speckit-seed.py constitution` and the person commits it (section 2a); a builder that sees it in a worktree stops: the setup was skipped |
| `specify-untracked` `skills-untracked` `specify-dirty` | a file of `.specify/` or `.claude/skills/speckit-*` is untracked or edited and uncommitted | the person commits it, or deletes a junk file (section 2a, step 5); a builder stops and reports |
| `specify-symlink` `constitution-unsafe` `constitution-unreadable` `region-malformed` | a link, a directory or an unreadable or malformed file where the constitution or `.specify/` belongs | stop; the person repairs it, the seeder leaves the file alone |
| `no-ledger` `pack` `constitution-stale` | the roadmap has no usable Cross-Cutting Decisions ledger, the principles pack is broken, or `--check` says the region would change | stop; fix the ledger or the pack, or run `constitution` again and commit it, then `--check` |
| `no-main-branch` `main-is-feature-branch` | the main branch is missing or is a numbered feature branch (the `git` extension switched it) | stop; the person restores the main branch |
| `git-extension` `mandatory-hook` `extensions-present` `extensions-unreadable` | the Spec Kit `git` extension or a mandatory hook is present or cannot be read | stop; the person removes it; never edit `.specify/extensions.yml` to get past |
| `specs-collision` | `specs/` is not a file-free folder of feature directories (a loose file, or a folder with no `spec.md` that looks like the project's own tests) | stop and report; moving the project's own tests is the person's to settle |
| `pointer-unreadable` `pointer-elsewhere` `pointer-shared` `feature-json-tracked` | `.specify/feature.json` is unreadable, points elsewhere, is shared between worktrees, or is tracked | stop and report: parallel features need separate worktrees; delete an unreadable pointer and run `pointer` again; `preflight --fix-gitignore` adds the missing ignore line, and a committed pointer also needs the person's `git rm --cached .specify/feature.json` and a commit |
| `pointer-busy` | another feature is in flight in this tree | a blocker: report it, never override it |
| `pointer-no-roadmap` `pointer-not-a-feature` | no roadmap here, or the name is not a `### <feature>` entry | stop: a drifted name is a finding, never a guess |

## 4. Tier to depth

The risk tier of a feature (`feature-brief.py` prints it with its reason) sets how much of Spec Kit runs. The depth cell is the sentence of `TIER_MEANING` in
`scripts/feature-brief.py`, word for word. The cost effect of each tier is NOT MEASURED.

| tier | depth |
|---|---|
| A | Spec Kit depth: `specify`, `plan`, `tasks`, `implement`; with a person present add `clarify` before `plan`, `analyze` after `tasks` and `checklist` after `plan`. |
| B | Spec Kit depth: `specify`, `plan`, `tasks`, `implement`; with a person present add `clarify` before `plan` and `analyze` after `tasks`. |
| C | Spec Kit depth: `specify`, `plan`, `tasks`, `implement`. |

For loop, pipeline and manager every tier runs `specify`, `plan`, `tasks`, `implement` and nothing waits for a person; the tiers differ by attempts,
verifier, reviewer, sensor and batching, as `feature-brief.py` prints them, and the completion gate requires a `## Faults` table at tier A and B (`references/verifier.md`, section 5). The attempt ceilings are the second line of each tier in `TIER_MEANING` (A 5, B 4, C 3: the
numbers of a real project's pipeline, carried over as a starting point, not measured as optimal); step 8's send-back and the verifier's V8 rounds stop there.

## 5. The tests-required clause

One sentence, the same byte for byte in `scripts/feature-brief.py` (`TESTS_REQUIRED`), in `scripts/roadmap-pipeline.js`
(`const TESTS_REQUIRED`, the argument of the pipeline builder's Skill call 5), in principle 5 of `references/constitution-principles.md` (installed in
the constitution's managed region) and here (`scripts/invariants/speckit.py` checks the four):

```tests-required
Tests are required for every acceptance scenario.
```

It is printed by `feature-brief.py --for specify`, so it reaches `specify` and `tasks`, and it is the argument of Skill call 5; nothing in the cycle backs it up (a re-measurement found it reliable: CHANGELOG, 5.0.0), and the verifier reads the test-writing tasks (V1 of `references/verifier.md`).

## 6. What this cycle does not prove, and what is not in this file

W1 tells the builder to fill and tick `checklists/requirements.md` itself, so a self-ticked checklist is accepted by the gate, which cannot tell a ticked box from a true one.
The control is the verifier's own execution, with the command and its output in the report (`references/verifier.md`, V2 to V6 and the honest limit of its section 6).

The code hash ignores artifacts only (a feature's markdown, checklists and receipt, the markdown under `docs/`, the constitution): every script, template, extension and skill of `.specify/` and `.claude/` is code, so a Spec Kit install or upgrade after the verification makes every verified feature `stale` on purpose, and the answer is to verify it again (`references/verifier.md`, section 4).

What is outside the hash is text an agent reads and obeys, so a markdown payload there stays `done`: the control is the verifier's own reading of those files, never the gate (`references/verifier.md`, section 6).

Two more limits are the gate's own. A `done` on main (frozen mode) certifies the RECORDED RANGE `Base..Head`, not main's current code: a later breaking commit on main still passes.
And a report written by hand with a correct code hash passes as well, because the hash is public data. So before a merge, run `python3 <skill>/scripts/speckit-gate.py check <F> --root <R>`
in the feature branch's worktree on the exact tip that will be merged (branch mode, where code committed after `Head` is `stale`): frozen mode on main cannot see it afterwards.


The protected clauses of the pipeline prompts (the builder's rule about tests, the verifier's check of changes to existing tests) are not restated here: the
prompts carry them and `references/verifier.md` points at them. No step here edits `spec.md` except step 1's one exception, step 2 and the one exception of step 8 (a requirement the run itself added, named by the verifier), and none edits a test to make it pass.
