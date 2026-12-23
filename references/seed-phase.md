# The Seed — One-Time, Not a Loop

## Contents

- [Goal](#goal) — what this step writes and where
- [Downstream: GitHub Spec Kit](#downstream-github-spec-kit) — the one list of facts every step reads
- [When this runs](#when-this-runs)
- [Step 1 — Determine whether real work is in flight](#step-1--determine-whether-real-work-is-in-flight)
- [Step 2 — Determine which features are actually done](#step-2--determine-which-features-are-actually-done)
- [Step 3 — Build the roadmap status list](#step-3--build-the-roadmap-status-list)
- [Step 4 — Find the target feature and its remaining order](#step-4--find-the-target-feature-and-its-remaining-order)
- [Step 5 — Write the durable Status block (this skill's own file)](#step-5--write-the-durable-status-block-this-skills-own-file)
- [Step 6 — Seed Spec Kit](#step-6--seed-spec-kit)
- [Step 7 — Report the outcome](#step-7--report-the-outcome)
- [Steps 8-10 — handing over a prompt](#steps-8-10--handing-over-a-prompt) — in [handover-prompt.md](handover-prompt.md)

## Goal

After a roadmap closes, make GitHub Spec Kit able to start the first feature without re-deriving anything. That
takes **two surfaces**, because they have two different lifetimes:

1. **`## Status` in this skill's own roadmap file** — the durable backlog picture (every roadmap, what is done,
   the remaining build order). Rewritten freely on every seed; nothing else owns it. Written only through
   `scripts/status-block.py`.
2. **The Spec Kit seed** — exactly two files in Spec Kit's own namespace, each written only by
   `scripts/speckit-seed.py`: the managed region of `.specify/memory/constitution.md` (the roadmap's settled
   decisions) and `.specify/feature.json` (the one feature to build next). Nothing under `specs/` is ever
   written by this skill.

**Write (1) is unconditional. Write (2) is not.** It happens only when Spec Kit is installed and the seeder's
preflight passes. When it did not, Step 6 records why on the Status block and stops: Phase 2's output stands on
its own for a person or any agent, and nothing about it depends on which tool builds from it.

Then it hands the user **one prompt** to start construction with — one feature, a `/loop` run across one
roadmap, or a pipeline run — and stops.

**Steps 1-7 may run in a sub-agent; Step 8 never does.** Steps 1-7 read and write files, and a session that
hands them off keeps that reading out of its own context. Step 8 is a question to the user, and only the session
the user is talking to can ask it. So a prompt that delegates this procedure says that it ends at Step 7's
report, and the session that delegated asks Step 8 as soon as that report comes back, whenever Step 7's exit
list allows. A real run delegated "Steps 1-7 ONLY", relayed the report and stopped: the seed was written, and
nobody asked the user how to build.

This is the entire extent of this skill's involvement in construction — no waiting for a verdict, no advancing
to the next feature automatically, no re-invoking itself. Once this step reports, every `/speckit-*` command,
every pause and every verification belongs to Spec Kit's own flow, driven by the user or the general agent.

## Downstream: GitHub Spec Kit

This is the single place the downstream facts are written down. Steps 1, 2 and 6 and handover-prompt.md read
them from here instead of restating them. The cycle itself, the stops and the unattended wordings are in
[speckit-cycle.md](speckit-cycle.md); the report and the gate's refusal keys are in [verifier.md](verifier.md).

| Fact | Spec Kit |
|---|---|
| Install detection | `python3 <skill-dir>/scripts/speckit-seed.py preflight --root <root>`: exit `0` ready; exit `1` prints one `refused: <key>: <detail>` line per failure and the pinned install command (it never runs it); exit `2` a usage problem |
| Fresh-start trigger | `/speckit-specify`, with the output of `feature-brief.py <feature> --for specify` as its description and `SPECIFY_FEATURE_DIRECTORY=specs/<feature>` |
| Artifacts per feature | `specs/<feature>/` — `spec.md`, `plan.md`, `research.md`, `data-model.md`, `contracts/`, `checklists/`, `tasks.md`, then `verification.md` (and `gate-receipt.json` when a pipeline run wrote one) |
| Feature has been started | `python3 <skill-dir>/scripts/speckit-gate.py status <feature> --root <root>` prints one JSON line whose `state` is one of `absent`, `specified`, `planned`, `tasked`, `building`, `built-unverified`, `refused`, `done` |
| Report that says done | `specs/<feature>/verification.md` carrying one `**Verdict**: PASS` line, in the grammar of `verifier.md` |
| Completion gate | `python3 <skill-dir>/scripts/speckit-gate.py check <feature> --root <root> [--main <main>]`: exit `0` = the report was read and held up; exit `1` = not done (one `refused: <key>: <detail>` line per reason, the summary line last); exit `2` = could not gate — **also not done**, and never a pass |
| A feature with no `specs/<feature>/` | not done: there is nothing for the gate to read. No flag turns "nothing" into a pass |
| Verdict line | exactly one `**Verdict**: PASS` or `**Verdict**: FAIL`; both words, the template's brackets or a translated word are refused |
| Handoff (Spec Kit's own pause snapshot) | none. Spec Kit has no snapshot this skill writes into; the pointer file and the constitution are the whole seed. Not the `**Handoff**` line of `## Status`, which is this skill's own record of the seed's state (below) |
| Question-only feature is done when | the roadmap's `## Open Questions` shows its question `status: answered`; its entry carries the literal line `discharge: no code — answered open question` (decompose-phase Step 3) |
| Does it stop for a human? | yes, at the stops of `speckit-cycle.md`, named by their keys (`specify-markers`, `specify-checklist`, `clarify`, `plan-constitution`, `implement-checklist`, `analyze-remediation`, `hooks`, `constitution-command`); an unattended run puts the disposition in the command's argument |
| What a tier sets | `feature-brief.py` prints the feature's risk tier with the depth, the attempts, the verifier, the reviewer, the sensor and the batching it sets; follow it |

**Detect Spec Kit by reading the disk, never from memory:** run the preflight and say what it printed. A seed run
on its own — no Phase 0 in this session, which is normal for a re-seed — takes the answer from the preflight and
says in Step 7 that it was detected, not confirmed.

## When this runs

Only after Phase 2 closes a roadmap (its coverage table reads "uncovered: none", counting the
`deferred`/`pre-existing` dispositions as covered).

**Phase 1 does not trigger this step.** A newly indexed section has no `docs/roadmap-<slug>.txt` yet, so it is
`NOT YET DECOMPOSED` — a state Step 4 can never pick a target from, which would burn a write on nothing. After
Phase 1 extends an index, just report: *"next action: decompose section `<slug>`"*, and do not touch `.specify/`.

**One exception — the single-to-multi conversion.** Renaming the roadmap of a project whose `## Status` block
names the pre-conversion paths invalidates them, so the seed re-runs to rewrite those pointers — not to seed new
work. That re-run is mandatory: `Converting a single-section project to multi-section` in `index-phase.md` is
what orders it, and Step 1's work-in-flight test still applies in full. **Step 6 is not skipped by a conversion.** The
constitution's managed region cites the ledger's path, which the conversion changed, so the old region is stale
(`speckit-seed.py constitution --check` exits `1`, `constitution-stale`, until item 2b has rewritten it; run after a real
conversion). Only item 3, the pointer, is skipped when work is in flight (Step 6's own rule); Step 5 rewrites the `## Status`
pointers.

**A third trigger — somebody stopped mid-feature and the planning artifacts are stale.** A run asked to "bring
the artifacts up to date" after a pause found no documented way in: `SKILL.md` routes *resume work* to Spec Kit,
and the two triggers above are both about a roadmap that just closed. That situation **is** this step's
business, because `## Status` is this skill's own block and goes stale on its own. Enter here, run Steps 1-7 in
full, and expect Step 1 to find work in flight and Step 6's item 3 (the pointer) to be skipped — the point of the run is the durable
`## Status`, not a new pointer. What this step never does is resume the work itself; that belongs to Spec Kit, and
rule 10 has not moved.

Never run this speculatively "just to check" — it is a write step, not a status query. To answer "what's next?"
without writing, read `docs/roadmap*.txt` and run `speckit-gate.py status` directly.

## Step 1 — Determine whether real work is in flight

The question is **not** "is the pointer file empty?" — this skill's own earlier seed always leaves
`.specify/feature.json` non-empty, so an emptiness test would permanently block every later seed. Test for
**evidence of actual work** instead, with the gate:

```
python3 <skill-dir>/scripts/speckit-gate.py status <feature> --root <root>
```

Run it for the feature `.specify/feature.json` names (if the file exists and is readable) **and** for every
feature of every roadmap. Work is in flight if **any** of them has state `building`, `built-unverified` or
`refused`, or if the pointer's feature has state `specified`, `planned` or `tasked` (the seeder's pointer refuses to
move off such a feature: the states it leaves free are `absent` and `done`). A roadmap feature in state `absent`,
`specified`, `planned` or `tasked` that nobody has started building is not in flight on its own; Step 4's drift guard and
Step 7 name it. **The pointer's feature in state `absent` or `done` is not in flight either:** the pointer a previous seed
wrote, naming a feature nobody has specified yet (or a project with no `specs/` at all, where the table below counts every
feature `absent`), is the normal state after a seed and must never block the next one. A feature whose `spec.md` or
whole directory is missing from this tree while git still has it (at HEAD, in the index or at the main branch's tip:
deleted on disk or in a commit of this branch, or left out of a sparse checkout) does not read `absent`: the gate says
`refused`, and it is in flight like every other `refused`. One that a commit on the main branch itself deleted reads
`absent` and is read like a feature nobody has specified: that is the recoverable side, because Step 4 then targets
that feature itself and Step 7 names it. Where this paragraph and the
table seem to disagree, the table decides which state a feature has and this paragraph decides what that state means.
One `refused` is asked again before it counts, and only that one: the next paragraph.

**A `refused` read on a feature branch is asked once more, of the main branch.** On a feature branch the gate judges in
branch mode (its JSON line says `"mode":"branch"`), and there it cannot say `done` for a feature that is already merged
into the main branch: it says `refused`, the very word it has for work that failed and is still on its branch. A command
tells the two apart, never a guess. For every feature whose line says `"state":"refused"` together with
`"mode":"branch"`, run:

```
python3 <skill-dir>/scripts/speckit-seed.py pointer <feature> --root <root> --state
```

It writes no file of the working tree and no file of the project (git may refresh the stat data of its own index
file), and leaves nothing behind unless it is killed or git cannot remove the throwaway worktree it asks the main
branch through. It prints two lines on stdout: a JSON line,
`{"feature":"<feature>","state":"<state>"}`, then a summary line (`speckit-seed: pointer <feature> state <state>`). Read
the JSON line: its state is the one the seeder's own pointer rule reads for that feature (the rule of Step 6, item 3:
the gate says `done` on the main branch's own tip, and git finds no change to the feature's `specs/` directory in this
tree's files, in its index or in this branch's commits; its limits are under "what this test does not see", below).
When that line says `"state":"done"`, the feature is merged: **not in flight**. Keep its name, and say in Step 7, for
each one, that it was read from the branch `<branch>` and is done on the main branch (`<branch>` is what
`git branch --show-current` prints; when it prints nothing the checkout is detached: write `detached at <commit>`, with
what `git rev-parse --short HEAD` prints). **Every other answer leaves it `refused` and in flight:** `"state":"refused"`,
any other state, no JSON line, any exit code other than `0`. Nothing but that one `done` releases a `refused` feature, on
any branch; a line that says `"mode":"frozen"` is not asked again. **A frozen line is the main branch's own verdict
only when the checkout is the main branch** (`git branch --show-current` prints its name) **or stands at its tip**
(`git branch --show-current` prints nothing, and `git rev-parse HEAD` prints what `git rev-parse <main>` prints). On any
other detached HEAD the gate judged the older commit that is checked out, not the main branch: a `done` on a frozen
line is then NOT taken as done. Count every such feature in flight, and say in Step 7 that the seed ran on a
detached HEAD that is not the main branch's tip. Step 2 takes the same answer.

**Before the first `status`:** if `<root>/specs/` exists, run `find <root>/specs -maxdepth 1 -type l`. A symbolic link there
**stops the seed before Step 5**: the gate reads a link to a directory as that directory and a dangling one as `absent`
with exit `0`, so a feature it calls absent may exist. Name the link to the user and write nothing.

**When the command prints no JSON line, it exited `2` and says why on stderr. Read the message, then the one thing the
table says to look at; the first row that matches decides, and a message that matches no row counts as in flight.**

| The gate says | Look at | Reading |
|---|---|---|
| `cannot gate: no specs/ directory under <R>` | that `<R>` (the command prints it) is the project root: the directory that holds `.git` and `docs/`. A sub-directory or a wrong `--root` says the same words | `<R>` is the project root: never built, the typical first seed. **Not in flight, not done**; every feature counts as `absent` and the test goes on. `<R>` is not the project root: the test did not run; repeat it with the right root before anything else |
| `cannot gate: no .specify/ directory under <R>: Spec Kit is not installed here` | nothing: the gate looks for `.specify/` only after it found `specs/<feature>/`, so that feature's directory exists | **In flight** for that feature (real work with no install: a lane worktree or a fresh clone where `.specify/` was not committed). Say so in Step 7 and name the missing `.specify/`; Step 6's preflight refuses (`no-specify-dir`) and writes no pointer |
| `cannot gate: <R> is inside the git repository <G>: run the gate from the project root` | — | the root is wrong: the test did not run; **in flight** until repeated with the project root, and say so in Step 7 |
| any other message (`is not a feature name`, `two directories under specs/ for the feature`, one you do not recognise) | — | the test could not be run for that feature: **in flight**, because the recoverable error is to skip the pointer write and seed again; say in Step 7 which feature and what the gate said |

**What this test does not see, said here so a `not in flight` is not read as more than it is.** It answers one question
— *is any feature being built or refused right now?* — from the files on disk. It does not see work that lives only in
another worktree's uncommitted tree. This test and the `--state` answer above have the limits `speckit-cycle.md` states
for the pointer (step 0 of its section 2b), in the same words, and none of them shows as work in flight: a code-only
second round of a merged feature, with no change under its `specs/` directory, releases the pointer, which follows from
the design; a feature whose `spec.md` or whole directory was deleted by a commit on the main branch itself reads
`absent` and does not hold the pointer (one that is only missing from this tree, deleted on disk or in a commit of this
branch or left out of a sparse checkout, while git has its `spec.md` at HEAD, in the index or at the main branch's tip,
reads `refused` and holds it, and when git cannot answer, because of a tree object or an index it cannot read or a main
branch whose `pipeline.json` does not read, the gate and the seeder exit `2` and the pointer stays); an unmerged feature
whose `spec.md` or directory a commit of its own branch deleted reads `absent`, and so does one whose `spec.md` only a
tag, another branch or a stash has: git is asked at HEAD, in the index and at the main branch's tip, nowhere else; a
commit object git cannot read at HEAD or at the main branch's tip reads as not there, and so does a main-branch ref that
holds no object name (git treats it as broken and ignores it); when the whole `specs/` directory is missing from the
tree the gate cannot be asked (it exits `2`, which the seed reads as nothing built), and only the pointer still refuses
to move off a feature git has; the offline reading, `status --parse-only`, asks git nothing and still says `absent`; the
conversion to several sections lists only the feature directories that are on disk; on the main branch itself (frozen
mode) the answer is the gate's own, and a rebase stopped at the main branch's tip is read the same way: the gate
compares the files it judges with the commit and with the index, and does not see an uncommitted edit or a new file that
it does not judge; committed work on a branch that is not checked out is not seen from this checkout; trees equal to the
main branch's count as no change whatever the history between them (a revert pair, a `-s ours` merge); a new ignored
file the gate does not judge is not a change, nor is an intent-to-add entry (`git add -N`) with no file on disk, which
carries no content (the entry of `spec.md` itself is the exception: git lists it, and the feature reads `refused`); the
files are compared as git reads them, so a git clean filter configured for a file of that directory hides an edit, and
so do, for a file the gate does not judge, stat settings that make git skip a rewritten file of the same size and time
(`core.checkStat=minimal` with `core.trustctime=false`; a file the gate judges is reread); a stash is not read. What is
not a blind spot, for a `refused` read in branch mode: a change of that directory that is only staged, or only in a
commit of this branch, a file of it under `git update-index --assume-unchanged` or `--skip-worktree`, and a file the
gate judges that is, as git reads it, not the committed one, each keep the answer `refused` until it is put right. When
you write `## Status`, say which features the test looked at, so `not in flight` cannot be read as *nothing is being
built*.

If work is in flight → **do not run Step 6's pointer write.** Everything else still runs: Steps 2-5 are what
produce a truthful `## Status`, so run them — Step 5's block needs Step 3's counts and Step 4's remaining order
and target, and that file is this skill's own and reflects the roadmap, not the session. Then go to Step 7 and
report which feature is in flight and that the current position is unchanged — **except after a single-to-multi
conversion**, where the paths the `## Status` block names no longer exist: report the pointer as dead, name the
deleted path, and say the repair is a second seed once that feature is done (the constitution was already repaired by this run's Step 6, item 2b; `index-phase.md`, section `Converting a single-section project to multi-section`, subsection `Afterwards`). Step 7's
own exit list ends the procedure there, so no prompt is handed over.

If none hold, it is safe to write. Continue.

## Step 2 — Determine which features are actually done

"Done" means the completion gate says so, **not** the presence of a file. A `verification.md` can exist while
being empty, holding the template's unfilled `[PASS | FAIL]`, reporting FAIL, or asserting PASS with nothing
behind it. A genuine FAIL report normally contains per-criterion rows reading `PASS`, so **never substring-match
`PASS` across the whole file** — that reports failed work as done and makes the seed skip past it.

For each feature name of each roadmap, run:

```
python3 <skill-dir>/scripts/speckit-gate.py check <feature> --root <root> --main <main>
```

from the project root, where `<main>` is the project's main branch. Exit `0` = done. Exit `1` = not done, with one
exception, stated in the next paragraph and nowhere else. Exit `2` = it could not gate — **also not done, and never a
pass**. No flag exists that turns "gated nothing" into `0`, and none may be invented. One exit `0` is not the main
branch's: on a detached HEAD that is not the main branch's tip (Step 1 says how to tell) the gate judged the commit that
is checked out, so count the feature **not done** there and say so in Step 7.

**From a feature branch, a feature that is already merged into the main branch exits `1` here** (`head-not-in-branch`,
`stale` or `nothing-to-verify`: the gate is in branch mode, as in Step 1). Run `check` for it like for every other
feature. When it exits `1` **and** Step 1's `speckit-seed.py pointer <feature> --root <root> --state` answered
`"state":"done"` for that same feature, the feature **counts as done**: that answer is the gate's own, asked on the main
branch's tip, and it is on Step 1's list for Step 7. A `WARNING self-verified` line in that `check` output still applies
to it (below). **Every other exit `1` stays not done**, and so does every exit `2`: a `--state` answer of `refused` or of
any other state, a command that printed no JSON line, or a feature Step 1 did not ask about, changes nothing here.

**Every tie breaks toward `not done`, on purpose.** The two errors are not symmetric. Reading a finished feature
as unfinished re-targets the seed at built work — visible in the Step 7 report, and a person catches it in one
glance. Reading a failed feature as finished makes the seed skip past it, and the loop builds on top of work
that never passed; nothing downstream ever revisits it. Prefer the recoverable error, and say which one you
took.

**A self-verified PASS is a PASS — a disclosed one.** When the report's `**Verifier**:` line reads
`self-verified`, the verifier worked on its own documented path for a session that cannot spawn a sub-agent: the
gate prints `WARNING self-verified` and still exits `0` (in branch mode at risk tier A it refuses the report, `verifier-not-independent`, and the feature is not done). The feature counts as done, and Step 7 must name it and
say that its PASS was read by the builder's own session. Refusing these at every tier would leave every unattended run on a
CLI without sub-agents unable to finish even one feature; at tier A they are refused, because the highest-risk tier is never graded by its builder — but the acceptance is *visible*, never silent, and a `/loop` does not merge
such a feature: it stops after it, for a person to read the report and merge it (`references/loop.md`).

**A feature with no `specs/<feature>/` directory is not done — even when an internal version of this skill
built it without Spec Kit.** The gate has nothing to read for it. Name every such feature in Step 7 and say that
marking it done is the user's alone (`featureStatus` in `docs/process/pipeline.json`); this skill never marks one.

**One exception — question-only features.** Phase 2 may formalize a blocking open question as its own feature
(decompose-phase Step 3). It produces no code, so it can never earn a report and would block the seed forever.
Such a feature is **done** when the roadmap's `## Open Questions` shows its question `status: answered` — and
only then. Its roadmap entry carries the literal line `discharge: no code — answered open question`, and that
marker, and nothing else, selects this test instead of the gate. A feature without it takes the gate, whatever
its objective says.

**Reading a `.txt`, always:** one feature name per line. Skip blank lines and any line starting with `#`. Count
and target only feature-name lines.

## Step 3 — Build the roadmap status list

One line per roadmap, so the whole backlog shape is visible — not a single disconnected pointer.

- **Single-section mode:** one line for `docs/ROADMAP.md`: how many of its features are done (Step 2's test) out
  of the total in `docs/roadmap.txt`, with the same labels multi-section uses below (`DONE`, `IN PROGRESS`,
  `NOT STARTED`; `NOT YET DECOMPOSED` cannot occur here).
- **Multi-section mode:** walk the topological list in `docs/ROADMAP-INDEX.md`'s **Ordering** section — that is
  build order; the roadmaps table is not necessarily sorted. Locate it by that name, never by its position in
  the output shape: inserting one block renumbers every later one. For each section, read its **Build-order
  file** column to get the exact `.txt` filename (never reconstruct it from the slug), then classify:
  - all done → `DONE (X/X, gate passed)`
  - some done → `IN PROGRESS (N/M gate passed)`
  - none done, `.txt` exists → `NOT STARTED (0/M)`
  - no `.txt` yet → `NOT YET DECOMPOSED` — note what it depends on per the index. A section the index marks
    excluded (pure foundation / pure decision log) is not this state and is not reported at all: Phase 1
    excluded it from generation by design.

**A feature Step 2 counted on Step 1's merged answer is in these counts** (both modes). For it `gate passed` is the
main branch's gate, asked through the seeder, not the `check` of this run, which printed `refused:` lines for it from
this branch; the labels stay as they are, and Step 7 names each such feature.

## Step 4 — Find the target feature and its remaining order

**Pick the section first (multi-section mode), with an explicit precedence — do not assume only one section can
be active.** A user who builds out of index order produces several:

1. Any section marked `IN PROGRESS` wins. If more than one is, take the earliest in the index's Ordering list —
   and say in the report that others are also in progress.
2. If none is in progress, the first `NOT STARTED` in that same order.
3. If neither exists, every decomposed section is done → nothing to seed (see below).

Then walk that section's `.txt` (or `docs/roadmap.txt` in single-section mode) top to bottom. **The target is the
first name that is not done per Step 2** — not merely the first without a directory. The remaining build order is
every name from the target to the end of that file.

**Then check what the target section consumes, without changing the target.** *Multi-section mode only* — in
single-section mode `external contract consumed` is always `none`. Walk its features' `external contract
consumed` values; for each, open the boundary contract that item belongs to in `docs/ROADMAP-INDEX.md` and read
the producing section off its edge. If Step 3 classified that section `NOT YET DECOMPOSED`, record the contract
as a **provisional producer** — index-phase Step 4 makes those names provisional until that section is
decomposed. This blocks nothing and moves no target; it is what Steps 7 and 8 need in front of them.

**Guard against name drift.** If a roadmap name has no `specs/<name>/` directory but a similarly-named one
exists (`auth-login` vs. `auth-signin`), or a directory named `NNN-<name>` or `YYYYMMDD-HHMMSS-<name>` exists
(the numbered and dated names Spec Kit's own branch scheme produces), do not count the feature as unbuilt — that
is almost certainly the same feature built under a different name. Report the mismatch and stop, rather than
seeding a pointer that would rebuild shipped work. **A directory whose name is itself another entry of the
roadmaps is that entry, never drift:** `notes-list/` beside an unbuilt `notes-tag` is two features sharing a
prefix, and stopping on it would freeze every backlog whose names share one.

**Do not assert what you did not check.** If the target has partial work on disk (a `specs/<target>/` with a
`spec.md` or a `tasks.md` with unticked boxes) but is not done, say so — name its `status` state — rather than
writing `not started`: a confident falsehood on the durable surface is worse than a vague truth. If the target's
`verification.md` reads FAIL, do not treat it as unstarted either: name it as needing fixes.

If every feature in every decomposed roadmap is done, there is nothing to seed. Skip Step 6 — never point the
pointer at nothing, and never invent a "next" feature — but still write Step 5's `## Status` block (its
`**Handoff**` line records why nothing was seeded), then report at Step 7 and end there.

## Step 5 — Write the durable Status block (this skill's own file)

**The order is: compose the block from Steps 3 and 4, run Step 6, then write the block once.** The block's
`**Handoff**` line records what Step 6 did — the constitution's version and hash it printed, or the first line of the
preflight's refusal — and neither exists before Step 6 has run. The script archives every body it replaces, so
writing the block twice would fill `docs/roadmap-history.md` with a block that was never true. When Step 6 is
skipped (nothing to seed), there is nothing to wait for: write the block now. With work in flight Step 6 still runs
(items 1, 2 and 4); only item 3, the pointer, is skipped.

Insert or replace a `## Status` block in `docs/ROADMAP-INDEX.md` (multi-section) or `docs/ROADMAP.md`
(single-section). **Write it with the script**, from this skill's own `scripts/` (the directory the version
paragraph below locates):

```
python3 <this-skill-dir>/scripts/status-block.py <STATUS-PATH> --body <file holding the new body>
```

It replaces the body, appends the previous body verbatim to `docs/roadmap-history.md` first, carries the block's
`**Last run**:` line over, inserts the block after the H1 when it is missing, and refuses — writing nothing — a
body that contains a heading. **Why a script, and why the old rule failed.** The block ends at the next `#`/`##`
heading, or at a `###` heading whose first token is a feature name — listed in a `docs/roadmap*.txt` or shaped
like one (`<prefix>-<kebab>`), even with text after it, as a `— SUPERSEDED` entry has: single-section roadmaps
carry their feature entries as bare `### <feature-name>` sections with no `##` container, so a cut that stops only
at `##` would swallow them. The rule this replaced stopped at the next heading of **any** level, on the premise
that this block never contains a heading of its own — and on a real project unattended runs had written `###`
sub-headings and paragraphs of narrative into it, which that cut could never reach: the block stood at 120 KB,
and every agent pointed at it paid for all of it on every turn. `docs/roadmap-history.md` is a log for people;
nothing in this skill ever points an agent at it, and neither may you.

**No code-execution tool?** Apply the same rule by hand: the extent above (fence-aware), the previous body
appended under a dated `##` heading to `docs/roadmap-history.md` before you replace it, the `**Last run**:` line
kept, no heading in the new body — and say in Step 7 that the degraded path ran. Leave the rest of the file
untouched — `## Cross-Cutting Decisions` lives in this same file and is never yours to rewrite here.

```markdown
## Status

_Backlog position. Regenerated by spec-driven-roadmap v<version> on <YYYY-MM-DD>; feature status is derived
from `speckit-gate.py`, never hand-edited here._

- `docs/ROADMAP-<slugA>.md` — DONE (4/4, gate passed)
- `docs/ROADMAP-<slugB>.md` — IN PROGRESS (2/5 gate passed)
  - **Remaining** (build order): `<feature-3>` → `<feature-4>` → `<feature-5>` (closes the roadmap)
- `docs/ROADMAP-<slugC>.md` — NOT STARTED (0/6) — next after `<slugB>` per this index
- `docs/ROADMAP-<slugD>.md` — NOT YET DECOMPOSED (depends on `<slugC>`)

**Next feature**: `<target>` — see `docs/ROADMAP-<slugB>.md` for its objective, dependencies and
flagged dimensions.

**Handoff**: seeded — one of the states below

**Last run**: <carried over from the previous block; absent until a run has written one>
```

**`**Last run**:` is the loop's line, not yours** — one line, replaced by each run through
`status-block.py --last-run`, which sends the run's full account to `docs/roadmap-history.md` (handover-prompt.md
Step 10). The script carries it over when you rewrite the block; never write it yourself and never expand it. It
is the run's own claim, not a verdict: when it disagrees with the counts Step 2 produced (a run that recorded
PASS on a feature the gate refuses), the counts win — add one sub-bullet saying which feature it misstates, and
say it in Step 7.

**Two fields in that italic header line are resolved, not copied.** `<version>` is **this** skill's own version —
the `metadata.version` value in its own `SKILL.md` frontmatter, read at run time, never a number from memory.
**Resolve it from disk: read the frontmatter of this skill's own `SKILL.md`** — the file whose body is already in
your context, which sits in the **parent** of the directory holding these reference files, with `references/` and
`scripts/` as its siblings. Its frontmatter is what the installers stamp and what discovery reads, so it may not
be in context with the body — open the file rather than recalling the number. **If it cannot be located or read,
write `unknown` in the stamp and say so in Step 7's report.** A wrong number on disk is worse than `unknown`,
because it asserts a false provenance for the whole roadmap. `<YYYY-MM-DD>` is the date of the run that writes
the block. **`<name>` in other templates of this skill is the one placeholder that does not resolve** — it names a
path pattern, not a feature.

When every decomposed feature is done, write `**Next feature**: none — every decomposed roadmap is complete`
instead of naming a target. Single-section mode collapses the list to one line for `docs/ROADMAP.md` plus its
own **Remaining** sub-list.

**The `**Handoff**` line is where a skipped Step 6 becomes durable.** A pending seed announced only in chat dies
with the session, and a later run cannot tell "never seeded" from "seeded and since changed". Write the one
state that is actually true:

- `seeded — constitution v<ver> (<hash8>), pointer specs/<target>`
- `pending — Spec Kit not installed or refused: <first refused: line of the preflight>`
- `pending — constitution refused: <first refused: line>` — Step 6 item 2 refused (`constitution-stale`, `no-ledger`,
  `region-malformed` or any other key it prints)
- `pending — gate not confirmed: <what the person does>` — Step 6 item 2a: `docs/process/pipeline.json` on the main branch has
  no `gate` or no `"confirmed": true`; the person confirms and commits it, then the seed runs again
- `pending — waiting for your commit: <the paths>` — Step 6 item 2c: what `speckit-seed.py owed` lists is not committed (Spec
  Kit's install, the constitution, the roadmap files that differ from HEAD outside `## Status`); `<the paths>` are the owed
  paths, then `.specify/feature.json (git rm --cached)` when the pointer file is tracked (that alone when no path is owed)
- `pending — pointer refused: <first refused: line>` — Step 6 item 3 refused with a key other than `pointer-busy`
  (`pointer-busy` is the `not rewritten` state below)
- `pending — <preflight|constitution|pointer|owed> could not run: <the line it printed>` — exit `2` of any of the four
- `not rewritten this run — work in flight on <feature>` — and when the cause of the skip is a single-to-multi
  conversion, name the dead path too (`index-phase.md`, `Converting a single-section project to multi-section`, `Afterwards`)
- `not rewritten this run - conversion in progress; re-seed after it` — written by `convert-to-multi.py` itself (never by the seed) while a
  single-to-multi conversion runs: the state recorded before it still names the old `docs/ROADMAP.md`; the first seed after the conversion replaces it
- `not seeded — every decomposed feature is done`
- `blocked — <question>` — seeded, but the target's blocker (Step 6, item 4) must be answered first
- `superseded — decomposition invalidated this run (<category-5 gap on X | category-4 collision on Y>); do not act
  on this block until <the remedy>` — Step 9 writes this one at its re-run exit, and index-phase.md's conversion writes it
  when a forward dependency the old build order carried has a started dependent, or a started feature the dependent's move would carry (`Converting a single-section project to
  multi-section`, `Afterwards`), keeping in it the feature in flight and the dead path the replaced line named. The remedy for a category-5 gap is `Phase 2 re-runs and this skill's seed runs again from
  Step 1`; for a category-4 collision it is `the owner decides how the edge is resolved, then this skill's seed runs again
  from Step 1`: no re-run moves a started feature

**When two of these hold, write the first of them in this order:** `not rewritten this run — work in flight on <feature>`, then
`not seeded — every decomposed feature is done` (Step 6 does not run then), then a `pending —` state of Step 6, then `blocked — <question>`, then `seeded — ...` (`superseded` is written by
Step 9 and by index-phase.md's conversion collision exit, and the conversion's line by `convert-to-multi.py`, as their items say). This order wins over the state an item of Step 6 names. Step 7's report names
every other state that held: a gate still to confirm, or a blocker found while work is in flight, is the next action once that feature closes.

Step 6's commands tell you which of these is true: take `<ver>` and `<hash8>` from the line
`constitution: region version <ver> (<hash8>)` that `speckit-seed.py constitution` prints, and the pointer from the
`pointer` command's result; when Step 6 is skipped, Step 1's evidence test and Step 4's finding decide. One line,
regenerated on every seed, so it cannot go stale.

One exception to "counts, names and paths": up to three one-sentence sub-bullets, one per fact that applies,
under the line of the roadmap holding the target — the target is partly built (`notes-list on disk, state
refused`); the in-flight test looked at features other than the target (Step 1's honesty note); the `**Last
run**:` line misstates a feature (see that line's paragraph above). Those are facts about position, not feature
detail, and nothing else earns a sub-bullet. Keep it to counts, names and paths: never copy feature objectives or
task lists here.

## Step 6 — Seed Spec Kit

Skip the whole step when Step 4 found nothing to seed (the `**Handoff**` line says so). Otherwise run, in this
order, every command from this skill's own `scripts/` — with work in flight only item 3 is skipped. Writing
`## Status` (Step 5) comes after the last item you ran, and each item below says which `**Handoff**` state it
leaves for that write:

1. **Preflight.**

   ```
   python3 <this-skill-dir>/scripts/speckit-seed.py preflight --root <PROJECT-ROOT> --fix-gitignore
   ```

   `--fix-gitignore` appends the one line `.specify/feature.json` to `.gitignore` when git does not ignore it yet (it
   never commits and never touches anything else). A fresh `specify init` leaves its files uncommitted, so exit `1`
   is not always a stop: read the key of every `refused:` line.

   - Exit `0`: go on to item 2.
   - Exit `1` and every key is one of `constitution-missing`, `specify-untracked`, `skills-untracked`,
     `specify-dirty` or `feature-json-tracked`: a fresh or half-committed install, which item 2's commit clears. Keep
     the lines (item 2 shows them to the person) and go on to item 2. A `feature-json-tracked` line that says the
     file *is tracked by git* also needs the person's `git rm --cached .specify/feature.json`, which item 2 asks for
     with the commit; this skill never runs it.
   - Exit `1` and one of the `refused:` lines is `no-main-branch` (its action is added to the report of the bullet that covers the other keys): there is no `main` or `master` branch for the seeder to read (a repository with no commit yet, or a
     primary branch named something else; `mainBranch` in `docs/process/pipeline.json` only picks a branch that exists beside one of those two,
     so it cannot rescue this). The person makes the first commit, or renames the branch (`git branch -m <name> main`); this skill never runs
     either. The state is the same `pending — Spec Kit not installed or refused: <first refused: line>`; run the seed again afterwards.
   - Exit `1` with any other key (`no-specify-dir`, `no-skills`, `specify-symlink`, `git-extension`,
     `mandatory-hook` and the rest of `speckit-cycle.md`'s setup stops): the `**Handoff**` state is `pending — Spec Kit
     not installed or refused: <first refused: line>` (the first `refused:` line it printed); print the exact install
     command it printed when it printed one, ask the user, and **never run it**. Stop Step 6 here, then write Step 5's
     block with that state.
   - Exit `2` is a problem with the setup (not a git repository, a usage error): the state is `pending — preflight
     could not run: <the line it printed>`; report it, never read it as ready. Stop Step 6 here, then write Step 5's
     block with that state.
2. **The gate, the constitution and the commit** — in this order, because the constitution's `## Test command`
   section is built from the confirmed gate: a gate confirmed after the constitution was written makes it stale
   (`constitution-stale`) and plan-pipeline refuses it.

   **The gate's cache, once (`speckit-cycle.md` section 2a, step 2).** When `.gitignore` has no `__pycache__/` line yet, append it, never
   overwrite (the file may end without a newline, so the command starts with one): `printf '\n__pycache__/\n' >> .gitignore` for Python. A gate that
   leaves a file in the tree is `tree-changed-during-gate` (exit `2`, no verdict); either this line or `PYTHONDONTWRITEBYTECODE=1` on the gate run is
   enough. The line travels in item c's commit (`.gitignore` is one of its paths).

   **a. The gate.** Read `docs/process/pipeline.json` as the main branch has it (`git show <main-branch>:docs/process/pipeline.json`).
   When it has a `gate` that is not empty and `"confirmed": true`, go on to b. Otherwise write nothing yourself: when
   the file does not exist run `python3 <this-skill-dir>/scripts/plan-pipeline.py --root <PROJECT-ROOT> --init` (it
   writes a guess only when it finds a test runner, otherwise an empty gate the person fills in; either way unconfirmed, and it refuses to overwrite a file); then tell the person the gate command the file
   holds, that they read it, correct it, set `"confirmed": true` themselves (an agent never does), and commit the file
   on the main branch, with the roadmap files that `python3 <this-skill-dir>/scripts/speckit-seed.py owed --root <PROJECT-ROOT>`
   lists (its lines that start with `docs/`; `.specify`, `.claude/skills` and `.gitignore` wait for item c) (suggested message
   `Confirm the gate command`). The state is `pending — gate not confirmed:
   <what the person does>`; stop Step 6 here (b to d and items 3 and 4 do not run), then write Step 5's block with
   that state. Running this skill's seed again after the commit goes on from here.

   **b. The constitution.**

   ```
   python3 <this-skill-dir>/scripts/speckit-seed.py constitution --root <PROJECT-ROOT>
   ```

   It rewrites the managed region of `.specify/memory/constitution.md` from the roadmap's ledger; a `not decided`
   row never becomes a principle; text outside the region is never touched. `unchanged` is a normal answer, not
   a failure. A refusal (exit `1`: `constitution-stale`, `no-ledger` and the other keys of `speckit-cycle.md`'s setup
   stops) is a blocker: the state is `pending — constitution refused: <first refused: line>`; report the line, never
   edit the file by hand, and stop Step 6 here (items 3 and 4 do not run), then write Step 5's block with that state.
   Exit `2` leaves `pending — constitution could not run: <the line it printed>` and stops the same way.

   **c. The commit — the person's, never yours.** A builder's worktree is cut from commits, so Spec Kit's install, the
   constitution and the roadmap files must all be in a commit before a builder starts: a roadmap left uncommitted makes the
   builder's `pointer` refuse (`pointer-no-roadmap`). Say exactly which paths and a message to suggest. Find the paths now,
   after b, and every time this item runs (a run whose item 1 kept nothing and whose b printed `unchanged` can still owe a
   roadmap file), with `python3 <this-skill-dir>/scripts/speckit-seed.py owed --root <PROJECT-ROOT>`. It writes nothing and
   prints the owed paths, one per line, and nothing when nothing is owed: each of `.specify`, `.claude/skills` and `.gitignore`
   under which git lists a change (`.specify/feature.json` alone owes nothing), and each roadmap file at the top of `docs/`
   (`docs/ROADMAP.md`, `docs/ROADMAP-<section>.md`, `docs/ROADMAP-INDEX.md`, `docs/roadmap.txt`, `docs/roadmap-<slug>.txt`)
   that is new, deleted, or differs from HEAD outside its `## Status` block (Step 5 rewrites that block on every run, and a
   change there alone owes nothing; `docs/roadmap-history.md` is never listed). Exit `2` leaves `pending — owed could not run:
   <the line it printed>` and stops Step 6 the same way. The owed paths are exactly the lines it printed, each as it is
   spelled on disk (quote one that holds a space or a quote when you write the command). Never name a path that is not owed: a project with no
   `.gitignore` at its root (Spec Kit's own `.specify/.gitignore` can already ignore the pointer, so item 1 writes
   none) makes `git add` exit 128 with `pathspec '.gitignore' did not match any files`, and nothing is committed.
   Suggest `git add <the owed paths> && git commit -m "Spec Kit install and constitution"` (never
   `.specify/feature.json`), and, when item 1 said the pointer file is tracked, put
   `git rm --cached .specify/feature.json && ` in front of it (with no owed path, that and the commit alone). With
   no owed path and no tracked pointer file there is nothing to commit: go on to d. The state is `pending — waiting for your commit: <the paths>`, `<the paths>` being the owed paths, then
   `.specify/feature.json (git rm --cached)` when the pointer file is tracked (that alone when no path is owed): stop Step 6 here and write Step 5's block with it. When the person answers in this same session that
   it is committed, run `owed` again: when it prints nothing, go on to d; otherwise the next run of this seed starts again at item 1 and finds the commit.

   **d. Preflight again**, with no flag:

   ```
   python3 <this-skill-dir>/scripts/speckit-seed.py preflight --root <PROJECT-ROOT>
   ```

   It must exit `0`. Any refusal now is read as in item 1's last two bullets (the state `pending — Spec Kit not
   installed or refused: <first refused: line>`, or `pending — preflight could not run: <the line it printed>`), and
   Step 6 stops.
3. **The pointer** — only when Step 1 found nothing in flight:

   ```
   python3 <this-skill-dir>/scripts/speckit-seed.py pointer <target> --root <PROJECT-ROOT>
   ```

   It writes `.specify/feature.json` naming `<target>` and refuses when another feature is in flight (exit `1`,
   `pointer-busy`, writing nothing): record `not rewritten this run — work in flight on <feature>`. It takes no
   flag to override that. A feature already merged into the main branch is not in flight even from a feature branch: the seeder
   asks the main branch's own tip (the gate says `done` there, and git finds no change to its `specs/` directory in this tree: no change of that directory on this branch, committed or not, staged or not, no new file that git does not ignore, no file of it under `--assume-unchanged` or `--skip-worktree`, and every file the gate judges is, as git reads it, the committed one). It checks one thing: that the feature the pointer file ALREADY names is not in flight;
   work in flight on any other feature is Step 1's to find, before this item, and `pointer` does not look. Any other refusal key
   (`pointer-not-a-feature`, `pointer-no-roadmap`, `no-specify-dir`, `specify-symlink`) leaves `pending — pointer
   refused: <first refused: line>`, and exit `2` leaves `pending — pointer could not run: <the line it printed>`.
   After item 4, write Step 5's block.
4. **Blockers.** Check three sources in this order and stop at the first that fires; report that exact question
   in Step 7 and on the `**Handoff**` line (`blocked — <question>`), and set the next action to answering it —
   never write it to a file:
   1. The target's own `open questions` field has a `status: open` question.
   2. A boundary contract the target consumes has an unresolved marked-open item.
   3. `<STATUS-PATH>` `## Cross-Cutting Decisions` has a `not decided` row (decompose-phase Step 7a). A `deferred
      to feature <name>` row does not block; the build order already enforces it. Follow the row to the
      `cross-cutting` entry it names and read its `affects:` line: it blocks when `affects:` reads `all` or names
      the target. `needs pre-written context.md` does not gate this source.

   A question is resolved if its roll-up entry reads `status: answered`; for source 3 the proof is the row having
   become a decision. **Read `affects:`; never re-derive it** — judging here that a question "probably does not
   touch" the target is deciding an ambiguity from less information than Phase 2 had (rule 1). An entry with no
   `affects:` line is malformed: treat it as `all` and say so in Step 7. If `## Cross-Cutting Decisions` does not
   exist, the roadmap predates Step 7a — report that too, and never read its absence as "no open themes". An open
   cross-cutting question does not block a target its `affects:` line excludes.

**Resolve every path placeholder by mode** — an index path in single-section mode points at a file that does not
exist:

| Placeholder | Multi-section | Single-section |
|---|---|---|
| `<ROADMAP-PATH>` | `docs/ROADMAP-<slug>.md` | `docs/ROADMAP.md` |
| `<STATUS-PATH>` | `docs/ROADMAP-INDEX.md` | `docs/ROADMAP.md` |
| `<BUILD-ORDER-TXT>` | `docs/roadmap-<slug>.txt` (from the index's **Build-order file** column) | `docs/roadmap.txt` |
| `<ROADMAP-SKILL-DIR>` | this skill's own directory as installed — relative to the project root when it sits inside it (`.claude/skills/spec-driven-roadmap`), absolute otherwise | the same |
| `<PROJECT-ROOT>` | the directory holding `.git` and `docs/`, `.` from there | the same |

`<STATUS-PATH>` carries **both** project-level blocks — `## Status` and `## Cross-Cutting Decisions`
(decompose-phase Step 7a) — which is why one placeholder serves both. `<BUILD-ORDER-TXT>` is unused by the seed
itself; it lives here because Step 10 resolves its placeholders against this one table. `<ROADMAP-SKILL-DIR>` is
resolved from the path of this skill's own `SKILL.md` — the same file Step 5 reads the version from — never from
memory.

## Step 7 — Report the outcome

Tell the user, plainly:

- that roadmap generation is finished — this is the moment the planning work closes;
- which version of this skill produced the run — the `metadata.version` value from its own `SKILL.md`
  frontmatter, resolved as Step 5 prescribes and the same one Step 5 stamped into the roadmap's `## Status`
  block (`unknown` if it could not be read). This **repeats**, at the close, the version the Phase 0 preamble
  announced before the run's first question (scope-phase.md): a user who never opens the roadmap sees it only in
  chat, there and here;
- the roadmap status list from Step 3, one line each;
- **every feature counted done on a self-verified PASS** (Step 2), by name, with one sentence saying its PASS was
  read by the builder's own session and not by an independent one;
- **every feature built without Spec Kit** — a feature an internal version of this skill built, with no
  `specs/<feature>/` directory — by name, counted not done, with the sentence that marking it done is the user's
  alone (`featureStatus` in `docs/process/pipeline.json`);
- **every feature the in-flight test could not judge, or counted in flight because `.specify/` was missing**
  (Step 1's table), by name, with what the gate said; and, when one stopped the seed, the symbolic link in `specs/`;
- **that the seed ran on a detached HEAD that is not the main branch's tip**, when it did (Step 1): every `done` the
  gate printed there is the verdict of the commit that is checked out, and was counted in flight and not done;
- **every feature Step 1 read as merged from a feature branch** (its `--state` answer was `"state":"done"`), by name,
  with the branch the seed ran on and the sentence that it is done on the main branch and was counted done on that answer;
- which feature is next, and what Step 6 did: the constitution's version and hash, the `pointer` result, or why
  nothing was seeded (work in flight / nothing left to build / Spec Kit not installed or refused — in which case
  the target is still named, from Step 5's `## Status`). A seed written with a blocker is reported as
  seeded-but-blocked, not as not-seeded. When the blocker came from a `not decided` row, say so and name the
  other features its `affects:` line reaches: one answer unblocks all of them;
- any **provisional producers** Step 4 recorded, and which sections have to be decomposed before those names are
  firm;
- that construction from here on is Spec Kit's own job, through its own commands.

**When Step 8 follows, the report is not the end of the turn** — the same reply carries Step 8's question, so
the user never has to guess that a choice exists. When Steps 1-7 ran in a sub-agent, its report's last line is
`Next: Step 8 — ask the user how to build (handover-prompt.md)`, and the session that delegated asks it. The
script that writes the Status block prints the same reminder on every `--body` write, with a second line saying it
applies only when Step 8 follows; at an exit of the list below, the report does not end with it.

Then go to Step 8 — **unless** any of these hold, in which case there is no prompt to hand over and this
procedure ends here:

- **Nothing was seeded** (work in flight, or every feature already done). There is no target to build; offering
  a prompt would point at nothing. When the cause is work in flight, add that this is a pause rather than the end
  of the line. When `.specify/feature.json` names a feature other than the one in flight, say so by name: Spec Kit's
  commands run in this tree still open that feature, because they read `SPECIFY_FEATURE_DIRECTORY` first and the
  pointer file second, so whoever resumes the work in flight ends every Spec Kit command's argument with the line
  `SPECIFY_FEATURE_DIRECTORY=specs/<feature in flight>` and exports it in shell calls (`references/speckit-cycle.md`);
  Spec Kit's scripts then record it in `.specify/feature.json` themselves. This skill does not move the pointer while
  work is in flight (Step 1). Once that feature closes and this seed runs again, the user gets a choice between a
  command that builds one feature, a single `/loop` run across a whole roadmap, and — in Claude Code — a pipeline run
  over that roadmap. Say only that the choice will be there — no command and no template is handed over at this exit,
  because the prompt is Step 10's to emit and only after Step 8 has asked which one the user wants.
- **Spec Kit is not installed or its preflight refused, or Step 6 is waiting for the person** (`pending — gate not confirmed`, `pending — waiting for your commit`: say what they do, and the commit's paths and suggested message). Say the roadmap is complete and usable as it stands,
  name the target feature, point at Step 5's `## Status` for the backlog position, print the install command the
  preflight printed, and say that re-running this skill's seed afterwards completes the chain without re-running
  Phase 2. Name only the existence of the later choice — no prompt is handed over while Step 6 waits, even when Spec
  Kit is installed: not before the commit is made and not marked to be pasted after it (`references/handover-prompt.md`,
  Step 9 point 5, says the same for a re-run). When the person says in this same session that the commit is made, item 2c
  goes on from there (it runs `owed` again), and this exit no longer applies.

A blocker recorded in Step 6 does **not** end it here — Step 8 is still offered, because option B exists
precisely to close blocking questions.

---

## Steps 8-10 — handing over a prompt

They live in [handover-prompt.md](handover-prompt.md): Step 8 asks which prompt the user wants, Step 9 closes
every open question when they chose the loop, and Step 10 emits it and stops. Go there **only from Step 7**, and
only when its exit list did not end the procedure — with nothing seeded, or Spec Kit missing, there is no prompt
to hand over and this file is where the run finishes.
