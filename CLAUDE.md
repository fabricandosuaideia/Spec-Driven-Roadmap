# CLAUDE.md — how work is done in this repository

> **Speak the user's language.** Reply in whatever language the person is writing to you in —
> Portuguese, Spanish, English or anything else — without being asked and without switching back.
> This repository is written in English and stays that way; that is a convention for the *files*,
> never an instruction about the *conversation*.
>
> Keep the two apart, because they have different rules. What the skill **generates** follows
> `references/scope-phase.md`: the language of the source document, or of the conversation when
> there is no source, with feature names, slugs, filenames and every generated section heading
> staying in English because they are machine-read keys. What you **say** follows the person in
> front of you.

This file does not describe *what* the skill does — that is [`README.md`](README.md),
[`SKILL.md`](SKILL.md) and [`references/`](references/). It records **how work is done here**:
techniques tested in this repository that held up, so they are not rediscovered every session.

Each lesson carries the evidence that made it credible. The numbers come from real runs of internal versions,
whose entries are not in the public `CHANGELOG.md`, not from opinion — and several of them are defects the maintainer
shipped and measured afterwards. They are here because the pattern is more useful than the modesty.

Origin: the release sequence from v3.4.0 to v3.13.0. The lessons generalise; the evidence is local.

---

## Working here: what to run, and when

Before the lessons, the mechanics. Everything below is a command; none of it is optional.

| | |
|---|---|
| `scripts/check-consistency.py` | Checks (it prints the count) over the invariants that keep this repo's duplicated facts in step: its core plus the plug-ins in `scripts/invariants/`. **Run after any edit to `SKILL.md`, `references/` or `scripts/`.** `--only NAME` runs one plug-in, `--selftest` plants one drift per rail invariant in a temporary copy, `--timing` says what each plug-in costs. |
| `scripts/check-roadmap.py` | Lints a roadmap the skill produced, and the names in `docs/` (two files that differ only by case). Shipped to users; Phase 2 runs it; has a `--selftest`. |
| `scripts/check-conversion-guards.py` | Every path on which the conversion must refuse. Builds and deletes its own trees. Called by the release gate, and by the hook when the conversion or its fixture changes. |
| `scripts/run-benchmark.py` | Sets up an isolated run and scores it. See [`benchmark/`](benchmark/). |
| `scripts/convert-to-multi.py` | Shipped to users. The single→multi conversion. |
| `scripts/measure-agents.py` | Shipped to users. Reads a project's Claude Code transcripts and decomposes token cost by class, role, retry, model/effort and orchestrator, and wall-clock time by workflow role, with the run's parallelism, the verifications passed or refused and the stage each other refusal came from. Read-only. |
| `scripts/feature-brief.py` | Shipped to users. Prints one feature's slice of the roadmap for its builder (entry, questions, contracts, ledger, risk tier). Read-only. |
| `scripts/status-block.py` | Shipped to users. The only writer of `## Status`; archives every body it replaces to `docs/roadmap-history.md`. |
| `scripts/write-agents.py` | Shipped to users. Writes `.claude/agents/roadmap-*.md` (option B); never overwrites a changed file. |
| `scripts/plan-pipeline.py` | Shipped to users. Prints the pipeline's args; refuses until `docs/process/pipeline.json`'s gate is confirmed by the user. |
| `scripts/roadmap-pipeline.js` | Shipped to users. The option C Workflow script. |
| `scripts/manager-pipeline.js` | Shipped to users. Manager mode's Workflow script: every section in build order, decomposed under the owner's delegation, then built by `roadmap-pipeline.js` as a child workflow. |
| `scripts/triage-probe.py` | Shipped to users. Manager mode level `unblock`: runs one failing test on the main branch before a batch of merges and after it, and says regression (bisected to the merged feature), preexisting, intermittent (fails on some runs of the main branch after the merges and on none before; no commit named) or not reproduced; exit 2, nothing classified, when the command did not run the test (it selects none on HEAD, or its runner or module is missing). Writes nothing. |
| `scripts/record-barrier.py` | Shipped to users. Records the main-branch commit a green barrier proved (inside the git directory); `plan-pipeline.py` reads it to know whether a barrier is owed. Its own script because no barrier agent may be told to run `plan-pipeline.py`. |
| `scripts/bench-gate.py` | Shipped to users. Times the project's full gate; writes nothing. |
| `scripts/sdrlib.py` | Shipped to users. The kernel library every script after the Spec Kit swap imports: one exit-code convention, one git wrapper, locks, atomic writes, the code-hash bindings, and `scrub_git_environ` / `git_isolation` (the helper a script that starts git by hand, or builds scratch repositories, calls so it never reaches the caller's repository; `scripts/invariants/git_isolation.py` checks it). No command line. |
| `scripts/check-kernel.py` | Maintainer. The kernel's replay on real git with planted defects. Release gate runs the full replay (`python3 -B -I`, alone), not only `--selftest`; so it does `scripts/fixtures/pipeline/plants.py` and `scripts/invariants/protected_clauses.py` in its final mode. |
| `scripts/check-windows.py` | Maintainer. The kernel's Windows replay: the cases and planted defects of `sdrlib.py`'s native Windows platform layer, run only on native Windows (by `scripts/windows-lane.sh`); on POSIX it says nothing ran and exits 2. Its `--selftest` is the static check that runs everywhere (plant anchors, case names, the Windows case table), in the release gate's self-test loop. |
| `scripts/gate-run.py` | Shipped to users. Runs the project's gate once per tree and command: one verdict, a red is final, killed runs are counted, memory capped when the machine can enforce it. |
| `scripts/speckit-gate.py` | Shipped to users. The completion gate for a feature built with Spec Kit: reads the verification report, the tasks and git; exit 0 done, 1 not done (every reason listed), 2 could not gate. Read-only. |
| `scripts/speckit-seed.py` | Shipped to users. The only writer into Spec Kit's folders: preflight, the managed region of the constitution, the feature pointer. |
| `scripts/hardware-probe.py` | Shipped to users. Reads the machine and proposes workers, memory caps and lanes, all marked UNMEASURED; keeps a per-machine fingerprint in the git directory, never in a commit. |
| `scripts/bench-workers.py` | Shipped to users. A worker-count sweep over the confirmed gate, bounded in memory and time, started only by a person's typed yes at a terminal; writes one record in the git directory. |
| `scripts/gate-facts.py` | Shipped to users. Counts tests in a gate log whatever the runner, compares them with main's last green, records the proof of main, and gives the gate-speed verdict; writes only records in the git directory. |
| `scripts/test-edit-guard.py` | Shipped to users. Lists the existing tests a branch edited with no `REVOKED-TEST` commit that changes that file (a header on a commit that does not is no declaration); the builder runs it before it hands over, the verifier first, and every pipeline's feature merger again before it merges (in manager mode any exit but 0 merges nothing; otherwise the run's account names the existing test files the branch changed beyond adding lines (at most five)). Read-only; has a `--selftest`. |
| `scripts/config-guard.py` | Shipped to users. Every pipeline: compares `docs/process/pipeline.json` at two commits (read through git, never the working tree) key by key and exits 1 on every changed key (`refused: config-edited: <key>: <old> -> <new>`), 2 when it cannot decide; the builder and the verifier run it and **the merger runs it before it merges**, so a feature branch cannot change the gate, `confirmed` or any key the runners read from the main branch; it also refuses a branch that changes the lessons store (`refused: config-edited: file <path>: <old> -> <new>`), which `--allow` cannot allow; manager mode runs it after the classifier (`--allow featureStatus`). Read-only; has a `--selftest`. |
| `scripts/destructive-scan.py` | Shipped to users. Manager mode: lists the destructive steps (five kinds: `rm -r`/`-f`, `docker volume rm`, `docker system prune`, an image or volume prune, `compose down -v`) written inside code in a roadmap, plan or task list; a hit stops the section unless the delegation names its kind. Warns, never refuses (exit 1 only with `--strict`); reads main's committed `pipeline.json` for the delegation. Has a `--selftest`. |
| `scripts/lessons.py` | Shipped to users. The project's ledger of lessons from earlier features (`docs/process/lessons.json`, rendered to `docs/LESSONS.md`): cite or refuse, a candidate confirmed by a second distinct feature, quarantined after two distinct harms, stale after 45 days and never deleted for it; `brief` reads the store from the main branch's commit only, never the working tree, and feature-brief.py prints its confirmed lessons in the whole brief and the plan slice (never the specify slice). The pipeline's RECORD agent runs `record` only when the owner sets `"lessons": true`. Has a `--selftest`. |
| `scripts/fixtures/pipeline/isolation_cases.py` | Maintainer. Starts the shipped scripts inside another git repository (GIT_DIR and TMPDIR pointing at it, a config injected, a repository owned by another user, no `sdrlib.py` beside the script) and requires that they pass, name git's own refusal, and leave that repository byte for byte unchanged. `--full` adds the four slow selftests. Registered as `git-isolation` in `required-cases.json`; the release gate runs it. |
| `scripts/check-installers.py` | Maintainer. Runs `install.sh` and, when PowerShell exists, `install.ps1` against release archives built from the working tree: `--check`, the list of files a project changed in its own copy of the skill, `--force`, a non-interactive refusal, what each installer prints about Spec Kit (a pointer to the seeder's `preflight`, never a pin or an install command) and the import seam of the scripts that import `sdrlib.py`. Release gate. |
| `scripts/check-release-entry.py` | Maintainer. Refuses a release while the changelog entry of the version `SKILL.md` declares still carries a left placeholder for a measured figure (a draft says where a number goes until a run fills it). Release gate; has a `--selftest`. |
| `scripts/check-pipeline.mjs` | Maintainer. The pipeline's control flow on stubbed agents, plus planted defects. Release gate, when `node` exists. |
| `scripts/fixtures/pipeline/plants.py` | Maintainer (not shipped; it lives with the pipeline fixtures). The planted-defect runner: every script-check row of its planted-defect table (the rows of the pipeline fixtures' table, in that file) is a mutated copy of the repository that the named check must fail on; prints `plants: N of N killed` and exits 1 on a survivor. `--full` adds the rows whose check is a whole suite (`check-installers.py`, the node suite, bench-workers' selftest: minutes each); `--selftest` runs its own plants. |
| `scripts/fixtures/pipeline/js_calls.py` | Maintainer (not shipped). Reads the script, subcommand and flag commands written inside the two Workflow scripts' own strings and asks each real script `--help` that the script, the subcommand and every flag exist. Read-only; has a `--selftest`. |
| `scripts/clauses/check-clauses.py` | Maintainer. Verifies the clause files in `scripts/clauses/` (`scripts/clauses/R*.md`, one per change of the Spec Kit migration to the pipeline scripts) against the files they were applied to. Every clause has been applied; the clause files and the tool stay, because `scripts/invariants/approved_text.py` reads the R27 and R36 clause texts and requires each, exactly once, in `references/handover-prompt.md`. Has a `--selftest`. |
| `scripts/hooks/pre-commit` | Runs the consistency check before a commit that touches an invariant, and the scrub (`scripts/invariants/scrub.py`, on the staged tree) before every other commit when the local list of retired names is on the machine (without it the scrub does not run, and the hook says so on every commit). It also runs `check-consistency.py --selftest` when the checker or a plug-in of `scripts/invariants/` is staged, `check-kernel.py --quick` when `sdrlib.py` or `check-kernel.py` is, and `gate-run.py --selftest --quick` when `gate-run.py` is. Install once: `bash scripts/hooks/install.sh`. |
| `scripts/bump-version.sh` | Writes all three version declarations **and runs the release gate** (`release_gate()` in that script), refusing the release when it fails. `--gate-only` runs the same gate and writes nothing in the working tree (the self-tests' logs go to a run directory under the git directory, removed at the gate's end); a failed gate prints that command. |
| `scripts/check-bump-version.py` | Maintainer. Runs `bump-version.sh` on a throwaway copy with the gate stubbed: the bump, the same-version and divergence refusals, `--gate-only`. Release gate (it has a `--selftest`). |
| `scripts/windows-lane.sh` | Maintainer. The Windows lane: from WSL, runs `check-windows.py` and the shipped self-tests on HEAD under the native Windows Python (3.13 and 3.12), each judged by `scripts/fixtures/pipeline/required-cases-windows.json`; the release gate's last step when a Windows Python answers (the two longest self-tests, those of `scripts/speckit-gate.py` and `scripts/speckit-seed.py`, run there as shards, one key per shard (`--shard I/N`); `SDR_WIN_PY` set to a path that does not exist skips it, with the gate's not-fully-audited warning). |

Every top-level `scripts/*.py` with a `--selftest` has it run by the release gate's loop, which finds them on disk (`scripts/bump-version.sh` types no name; `check-consistency.py` reads that loop); a nested tool's self-test runs only through another gate line (for instance `scrub.py`'s own line, the isolation cases or `plants.py`), so a new nested tool needs one. `check-consistency.py --selftest` plants one drift per rail invariant in a temporary copy, and the hook runs it when that file or an invariant plug-in is staged. Every `scripts/*` file is shipped (in `REQUIRED_SCRIPTS`) or says `Layer: maintainer` in its header. A new invariant is one new file in `scripts/invariants/`: a `# Layer:` line in its first 40 lines, a `COPY` tuple of the paths its planted-defect copies need, a `run(ctx)` that registers at least one check and a `plants(ctx)` whose every tuple must be killed; `Ctx` and `load_plugins` in `scripts/check-consistency.py` are the contract.

**The loop for any change:**

1. Read the reference you are about to edit **completely**. `SKILL.md` says so and it is not
   ceremony — the contradictions found here lived 300 lines from the edit, or in another file.
2. Make the change.
3. `python3 scripts/check-consistency.py` — must report `0 failed`. The pre-commit hook runs
   this for you once installed; running it yourself is faster than finding out at commit time.
4. **If the change alters what a correct run produces, run the benchmark** ([`benchmark/README.md`](benchmark/README.md))
   and update [`benchmark/expected.md`](benchmark/expected.md) **in the same commit**. A rule and its
   answer key drifting apart is the failure this repository has committed most often.
5. Add the `CHANGELOG.md` entry **before** bumping — the gate checks the entry exists for the new
   version.
6. `bash scripts/bump-version.sh <version>` — it runs the release gate (`release_gate()` in that script) and exits non-zero if anything fails; `bash scripts/bump-version.sh --gate-only` runs the same gate and writes nothing in the working tree.

**One agent, one copy. Non-negotiable.** Every agent in a test gets its own freshly created copy of
the fixture, under its own parent directory. Never point two agents at one tree, never reuse a tree a
previous run wrote to, and never score a run whose directory you did not create for it. That includes
scratch space: sub-agents inherit the launcher's scratchpad, so tell each to keep its scratch files
inside its own copy. And the shell: a sub-agent's starts every call in the launcher's working directory —
this repository — so tell each to begin every command with `cd <its copy> &&` (3.48.0: one that did not ran
a `git checkout -b` here). And whatever scores a run — the hashes it will be judged by — lives outside the copies, never beside
`proj/`: 3.50.0's harness kept a `facts.json` next to it and two agents read it (they used nothing from it, and said so). Use
`scripts/run-benchmark.py setup --agents N`, which builds N isolated copies and refuses to reuse a
path; hand-rolling the setup is where this goes wrong every time.

**And clean up after a run, for the same reason.** A finished tree left on disk is the next session's
contamination: it gets reused, an agent reads a previous run's answers out of it, or a score is taken
from a directory nobody created for that run. `scripts/run-benchmark.py clean` lists what it will
remove and needs `--yes`. Keeping a tree is fine when you mean to — say why, in the same breath, so
the next person knows it is evidence and not debris.

The escape hatch exists and is narrow: **shared state is allowed only when the interference is the
thing being measured** — two agents racing for the same lock, a conversion running against a tree
another process is writing. Say so out loud when you take it, and say what you expect to see.

This rule has been broken three times here, each time by someone who knew it. Seven finished runs
under one parent, any able to `ls ..` and read another's answers. An answer key sitting beside the
fixtures it grades, which an executor grepped into its own context. Three agents handed one directory,
overwriting each other's work until the run was unattributable and had to be thrown away. It is
lesson 9 below, and being a lesson was not enough — which is why it is a rule up here instead.

**Ask before committing, tagging or pushing.** Every release here is a public artifact with a tag;
none of it is yours to decide unprompted.

**Never edit by hand:** `benchmark/RESULTS.md` (the runner appends it), and the three version
declarations (`bump-version.sh` writes them together, and refuses when they already disagree). In a
user's project the skill's own equivalents: `## Status` and `docs/roadmap-history.md` are
`status-block.py`'s, and `docs/process/pipeline.json`'s `"confirmed"`, `"featureStatus"`,
`"manager.delegation"`, `"manager.autonomy"`, `"mergeGate"`, `"verifier.survivor"`, `"hardware"`, `"noVerdict"`, `"gateExpect"`, `"mainGate"`, `"spinStop"`, `"lessons"`, `"walk"` and `"intermittentAccepted"` (`mergeGate` and `verifier.survivor` trade a
guarantee for speed) are the user's alone — the one exception being manager
mode at level `unblock` writing `featureStatus` under that delegation, recorded as its own decision.

**What is never touched without saying so:** the 13 non-negotiable rules in `SKILL.md`, the prompt
templates Step 10 emits — options A and C in `references/handover-prompt.md` and the `/loop` template in `references/loop.md` —
and the report grammar and refusal keys in `references/verifier.md`, which `scripts/speckit-gate.py` reads (a check keeps the two equal).
Four rule changes have happened in this repository's history, all in internal versions (the public
`CHANGELOG.md` starts after them): the third gave rules 1 and 10 manager mode's
exception, the fourth reworded rules 6, 7, 8, 10, 11 and 13 for GitHub Spec Kit. Two prompt clauses of `scripts/roadmap-pipeline.js` are protected the same way even though they are
not among the 13 — the `TESTS` clause of the builder and of the unblock repairer (3.33.0, widened in 3.40.0 and
bounded in 3.43.1) and the verifier's check of every change to an existing test: loosening either lets an
unattended agent edit a test to pass. Since 3.47.0 the builder's test-conflict clause is protected for the same reason: a
conflict in an existing test is never settled by the side that makes it pass.

**Spec Kit in this repository.** Spec Kit itself is not vendored: nothing here installs or runs it at runtime, and the skill only seeds it in the projects it plans. What is tracked is `benchmark/speckit-snapshot/`, a hashed, byte-for-byte copy of what the pinned release's `specify init` writes, so the benchmark runs offline (`benchmark/README.md` says how it is verified and regenerated); the pin is one constant in `scripts/speckit-seed.py` and the seeder is its only source: the READMEs quote it and a check compares them (D3, D6, D7), while the installers hold no pin and print only a pointer to `speckit-seed.py preflight`, which prints the pinned install command; the installers never run the seeder. Raising the pin is a deliberate step: rerun the benchmark and read the diff of the generated files first.

---

## 1. A prose change is worth nothing until it has been executed

**The most expensive lesson here.** Nine consecutive releases of prose review — adversarial reading,
cross-checking, counts verified — found none of what **a single execution** found.

Worse: every time a prose fix shipped without being executed, the next execution found a defect in
it. Including in fixes made to fix defects:

```
3.6.1   closed 3 grave defects  ->  created 2
3.10.0  closed 4                ->  created 1, caught by the re-run
3.12.0  closed 1                ->  created 2, one of them breaking the rule it was fixing
```

**So:** when editing a procedure, a specification, a prompt — anything another person or agent will
*execute* — plan the execution alongside the edit. "I re-read it and it is correct" is not
verification; it is exactly what preceded each of the cases above.

**3.18.0 measured the same shape inside one change**, by executing one rule six times against a
frozen corpus, three or four blind agents per round:

```
shipped            5/10   ->  6 defects found by reading the fix back
1st fix           10/10   ->  3 more, 2 of them able to change a verdict
2nd fix           10/10   ->  1 more, plus 2 wrong answers reasoned to with no fixture for them
3rd fix           12/12   ->  the branch the fix was written for had never been executed
4th fix           13/13   ->  every remaining friction pointed at a wrong `done`
5th, whole rule   13/13
5th, bullets only 12/13   ->  three facts were governing bullets from twenty lines away
6th, bullets only 13/13   ->  unanimous, 4-0 on every file
```

Every round was unanimous except the one that mattered most. No round ever regressed an answer, and
every round introduced something the next one found. **Six executions to converge on a rule that
looked finished after the first** — and the fourth, at a perfect score, was the one it would have
been most tempting to ship.

**What made it converge was scoring the *direction* of each error, not the count.** This test decides
whether a feature is done; reading finished work as unfinished re-targets the seed at built work and
a person sees it, while reading failed work as finished makes a loop build on top of it and nothing
ever revisits it. Once the two were separated, several proposed fixes were refused outright — one of
them was correct in the abstract and would have converted a recoverable error into an unrecoverable
one. **Ask which way a rule fails before asking how often.**

## 2. When a rule can become a script, make it one

Four times in this repository a written rule became code, always for the same reason: **a written
procedure cannot be run against a test case.**

The decisive case: a destructive migration procedure was **rejected three rounds running** by
adversarial review. Rewritten as a script, the first execution exposed a fourth defect none of the
three reviews could see, and a fourth round against 54 fixtures found five more — two of which only
appeared when real `git` commands ran.

**Signs a rule should be a script:** it has an order of operations; it has a rollback path; it
derives a value from somewhere else; it is verifiable by comparison. If you are writing "never do X
before Y" in prose, a function does that better.

## 3. A checker with no caller is a decoration

A consistency script existed for two releases with **zero callers**: not in the installers, named in
no document, and there is no CI here. It ran only when someone remembered — and memory failing is
precisely the disease it exists to catch.

> A checker nobody invokes is **worse** than none: it produces the belief in a net without the net.

**So:** when you create a check, decide in the same commit **where it is invoked**, and pick a point
the process cannot route around.

**And check that the point is frequent enough**, which is the half this lesson learned late. The
first one chosen here was `bump-version.sh` — you cannot cut a release without bumping, so it is
genuinely unavoidable. It is also *rare*: between two releases somebody can commit twenty times with
nothing looking at the invariants, and a fact edited in one file and left stale in another is a
per-commit failure. The check now runs at both — `scripts/hooks/pre-commit` on every commit that
touches an invariant, and the release gate as the backstop for anything bypassed with `--no-verify`.

A hook that fires on *every* commit is a hook people learn to bypass, so it stays out of the way of
commits that touch nothing it reads.

## 4. A declared constant with no reader rots

Two declarative tables shipped with **zero readers**. One of them held a **wrong** fact — seven
entries where the canonical number is six — sitting in the tree, invisible, because nothing consulted
it.

It became an automated check: *every module-level constant must be read somewhere in its own file.*
It is the only check here aimed at the disease rather than a symptom.

## 5. Verify the remedy, not just the finding

Measured across three batches in this repository:

```
6 remedies refuted  ->  26 of 31 needed correcting  ->  5 of 7 rejected in triage
```

A wrong remedy, applied, **introduces a defect while looking like progress**. Real examples caught
before anything was written: a fix that would have made a propagation pass loop forever; a clause
that would have refused to seed a section under construction; a check that invented an artifact which
does not exist.

**So:** between "finding confirmed" and "apply", insert a phase answering **two separate** questions —
*(a) does the defect still exist today?* and *(b) does the proposed remedy break something else?* —
by re-reading the whole passage the fix touches. Discarding is a legitimate outcome, and the list of
discards is usually more informative than the list of applications.

## 6. In a gate, a silent skip is worse than a failure

A linter carried the principle "skip rather than guess" — right for an unparseable file, **wrong**
for an unparseable item: it turned a total parse failure into a pass. A roadmap with a circular
dependency and a 40-task feature came out with `0 failed`, exit 0.

**Rule:** if the unit you were supposed to judge could not be read, that is a **failure**, not
silence. An empty green is the worst result a gate can give, because it switches off the attention of
whoever reads it.

**And test the failure path on every platform, not just the happy one.** The same linter printed `✓`
fine on Windows and died on the first `✗` — the console encoding has no such character. It therefore
worked on a clean roadmap and crashed on a defective one, which is the only case anybody runs a
linter for. A gate is exercised by its failures; a green run proves almost nothing about it.

## 7. Measure before proposing; never invent a number

Two numbers were published here without measuring — "300 lines" and "29 findings" — and both were
wrong. The first was wrong **in kind**: the real distance was not within a file but between files, so
a proximity-based tool would have caught 1 case out of 7.

Measuring also reversed a design decision. Counting the duplicated facts (64 candidates, and the
enumeration had not saturated) proved a hand-maintained registry would cover ~13% and become one more
thing that drifts. The correct conclusion was **not to build** the proposed mechanism.

**So:** every quantitative claim comes from a command you ran. If you did not measure, write "not
measured" — it is more useful than an estimate that looks like data.

## 8. To test execution, use agents with no history

Whoever wrote the procedure is its **worst possible reader**: they know what it was *meant* to say.

Instructions that made the difference in the tests here:

- **"Follow it literally."** Faced with ambiguity, take the most literal reading and record it — never
  fill the gap with good sense. An agent that repairs the procedure while executing it hides exactly
  what you are trying to see.
- **"Friction is the output."** State that stalling, improvising and finding contradictions are the
  *result*, not a side effect. A run reporting zero friction is suspected of not having followed the
  text.
- **Do not say what changed.** To validate a change, the executor must not know which one it is. If
  the text only works with someone explaining it, it does not work.

The most useful metric this produced: the share of friction of the kind **"improvised"** — an agent
deciding something the procedure should have decided. It fell from 56% to 33% and pointed straight at
what to fix.

## 9. Isolate the test environment — and the granularity keeps getting finer

Three occurrences, each one a level below the last, each committed by someone who already knew the
rule:

```
directory   7 finished runs under one parent; any could `ls ..` and read another's answers
file        the answer key beside the fixtures it grades — an executor grepped it into context
agent       3 agents given one directory; they overwrote each other and the run was unusable
```

**So:** the test project's parent directory contains **only it**, the answer key lives outside the
directory it grades, and every agent gets its own copy. And archive the previous state before
cleaning — it is the baseline for everything measured, and deleting it costs you the "before" of
every number.

**What each occurrence taught that the previous one had not.** The first says isolate the runs. The
second says the *grader* is part of the environment, not an observer of it. The third says the unit
of isolation is not the run, it is the **reader** — anything that reads or writes the tree needs its
own, and two agents sharing one tree do not produce two results, they produce none.

Stated as a hard rule at the top of this file, because being lesson 9 was not enough to stop the
third. And made mechanical in `run-benchmark.py setup --agents N`, because a rule that requires
remembering is a rule that fails on the day you are busy — which is lesson 2 pointed at this one.

## 10. Plant known defects so quality becomes a score

> Standardised as [`benchmark/`](benchmark/): frozen fixture, answer key, and a runner that isolates
> the run and scores it. Read [`benchmark/README.md`](benchmark/README.md) before testing a change —
> especially the four rules for launching the agent, which are what make a result mean anything.


The test PRD carried **seven deliberately planted ambiguities**. That turned "does the never-decide-an-
ambiguity rule work?" from an impression into a score: **5 of 7 → 7 of 7**.

Without planted defects there is no way to know whether a fix worked. With them the answer is a
number, and regression becomes visible.

**A companion worth copying:** ask the executor to **declare when it decided something silently**,
making clear that this is the data and not a failure on its part. That is how the discount that
matters surfaced — 7 of 7 by the metric "nobody filled a gap in silence", but 4 of 7 by the metric "a
human actually decided".

---

## The pattern running through all of it

**Accretion without reconciliation.** Every time a release added a fact in one place, the places that
**write**, **audit** and **document** that fact stayed on the previous version. It explained 15 of 37
findings in a full review, and then happened again two releases later, committed while fixing
something else.

Duplicating a fact on purpose — so each file is self-sufficient for the agent reading it — is a
defensible choice. Having no mechanism to keep the copies in step is not. While that depends on the
maintainer's memory, the memory will fail; here it failed on at least five distinct facts across two
releases, which is why `scripts/check-consistency.py` exists.

## What did not work

Recorded so it is not attempted again:

- **A hand-maintained fact registry** (`facts.yaml` and the like) for keeping copies in step.
  Measured: covers ~13% of the normative sentences, needs manual upkeep, and the registry itself
  drifts — this repository's two declarative tables rotted within weeks.
- **A release gate resting on LLM judgement**, with no determinism. No CI, no hook, and a cost per
  release: it becomes theatre, producing an artifact that *resembles* verification.
- **Clauses for the reviewer, tested on fixtures** (3.46.0): a severity scale, "grep who else reads what the diff writes", "list every major in one
  pass". Fourteen blind Sonnet reviewers, on a five-file repo and on a 55-file repo with three readers outside the diff: every one found every planted
  defect with and without the clauses, so fixtures of that size cannot show a gain in recall, and the clauses only moved severity — the mean of blockers plus majors
  fell from 8.0 to 6.25 on the small repo and rose from 7.0 to 8.0 on the large one. What loops tier A is a large diff the reviewer does not exhaust in one pass; build that fixture before
  writing the clause again. The change that did pay was the one whose failure is a plain omission (the builder's first attempt never rebased an existing
  branch: 0 of 3 finished controls did, 10 of 10 with the sentence), because there the control shows the defect. And count a `git merge` as what it is: an
  ancestor test cannot tell it from a rebase.
- **Splitting a file by size.** Splitting worked only where there was a real seam — two triggers and
  two readers in one file. Cutting by line count is the kind of surgery that introduced defects three
  times.
