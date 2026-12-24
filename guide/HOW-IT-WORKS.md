# How Spec-Driven Roadmap Works

*A plain-language guide for humans. If you want the exact rules the skill follows, read
[`SKILL.md`](../SKILL.md) for the map and [`references/`](../references/) for the procedures
themselves — where those two disagree, the reference file wins. This page is the friendly version.*

*Not sure which version you have installed? See
[**Which version do I have?**](../README.md#which-version-do-i-have) in the README.*

Other languages: [Português](HOW-IT-WORKS.pt-BR.md) · [Español](HOW-IT-WORKS.es.md)

## In one sentence

This skill figures out **what to build and in what order** — it never writes code, specs, or
tests. Think of it as the step that happens *before* you hand a feature to GitHub Spec Kit:
it turns whatever you have — a document, an idea, or an existing
codebase — into an ordered backlog, then gets out of the way.

## How to trigger it

Two ways, and both work the same:

**1. Just talk to Claude in plain language.** No special syntax needed. Any of these will trigger it:

- "generate a roadmap from docs/PRD.md"
- "plan product"
- "I don't know what to build yet, help me figure it out"
- "map this codebase into a roadmap source"
- "decompose this architecture into features"
- "check my roadmap" *(a read — see [Asking whether your roadmap is sound](#asking-whether-your-roadmap-is-sound))*

**2. Use the slash command**, if you'd rather be explicit:

- Installed as a plain skill (the `curl`/`install.ps1` method): `/spec-driven-roadmap`
- Installed as a plugin (`/plugin install`): `/spec-driven-roadmap:spec-driven-roadmap`

Either way, once it starts, you're just having a conversation — answer its questions and it does
the rest.

## The three ways to start (pick based on what you already have)

You never need to prepare a file in advance. Say what's true for you, or just start talking and it
will ask.

### A — "I already have a document"

You have a PRD, an architecture doc, a set of ADRs, or a flowchart export. Say something like
*"generate a roadmap from docs/PRD.md"*. The skill reads it, asks a couple of confirming questions
(whether Spec Kit is installed, whether you want one roadmap or several), and decomposes it.

### B — "I have nothing written down, and I'm not even sure what to build"

Say *"plan product"* or *"I don't know what to build yet"*. The skill interviews you — one
question at a time, never a wall of questions at once:

1. What are you building?
2. Who is it for, and what problem does it solve?
3. What's the smallest useful version?
4. What's explicitly out of scope for now?
5. Any hard constraints? *(optional)*
6. What tech stack, if you already know? *(optional)*

**It stops as soon as your vision, your users and the MVP boundaries are clear enough to decompose
from** — so not every run asks all six, and it skips anything you already answered earlier in the
conversation. Brief answers are fine; this document is allowed to be thin. It writes your answers
into `docs/PROJECT.md` for you — you never write this file by hand — then decomposes it, same as A.

### C — "I have code, but nothing describing what it does"

Say *"map this codebase into a roadmap source"*. The skill checks whether the `codenavi` skill is
installed and can map the code for it; if not, it does a light scan — just
enough to know what already exists and what's likely missing, not a deep architecture audit.

Then, in this order: it asks you directly what you want to add or change — a backlog is never
inferred from tech-debt observations, so that answer is its only source — puts two lists **in chat**
for you to correct (**Capabilities Already Built** and **Gaps / Likely Next Work**), and only once
you confirm them writes `docs/CODEBASE-SUMMARY.md`. Correcting those lists is worth the minute:
anything mis-filed as already built is excluded from the roadmap permanently, and the coverage table
can't catch it — the unit was never enumerated in the first place.

## One more question it asks, regardless of path

**One roadmap, or several?** For a small-to-medium project, one flat list
(`docs/ROADMAP.md`) is simpler. For a large system with real internal boundaries, splitting into
several roadmaps (`docs/ROADMAP-INDEX.md` + one file per section) lets you reason about — or build
— each part somewhat independently. The skill presents the trade-off and asks; you don't have to
decide this before you start. One exception: if the project already has a `docs/ROADMAP-INDEX.md`
or a `docs/ROADMAP.md`, the mode was fixed earlier and the run continues in it — it is not re-asked
at the start of the run. It comes back only if you ask to change shape (the FAQ below covers that
fork), or if the roadmap has grown big enough that the skill raises the question again; either way
the answer is yours, and "keep it as it is" is a valid one. If *both* files exist, that is a
contradiction — the run stops and asks you which one is authoritative.

## What you get, on disk

| File | When |
|---|---|
| `docs/ROADMAP.md` + `docs/roadmap.txt` | Always (single-roadmap mode) |
| `docs/ROADMAP-INDEX.md` + a `ROADMAP-<slug>.md`/`roadmap-<slug>.txt` pair per decomposed section | If you chose multiple roadmaps |
| `docs/PROJECT.md` | Only if you went through the interview (path B) |
| `docs/CODEBASE-SUMMARY.md` | Only if it mapped your codebase (path C) |
| `.specify/memory/constitution.md` (managed region only) and `.specify/feature.json` | Only when Spec Kit is installed and its preflight passes, and there is something to seed — six endings, below |
| `docs/roadmap-history.md` | Whenever the seed rewrites the Status block: the old one goes here, verbatim. A log for people; no agent is ever pointed at it |
| `.claude/agents/roadmap-*.md` | Only if you choose option B and your session can spawn sub-agents |
| `docs/process/pipeline.json` | When the seed finds none and Spec Kit's preflight passes, or refuses only what a fresh install leaves uncommitted (it writes a guess when it finds a test runner, otherwise an empty gate you fill in; you confirm it before anything is seeded), or when you choose option C (the pipeline); its gate command is always the one you confirmed |
| `docs/process/cost-baseline.json` | Only when you upgrade a project, or ask it to save a cost baseline |

The roadmap file itself contains, per feature: an objective, what it depends on, an honest task
estimate (≤8 tasks — if a feature needs more, it gets split), which "tricky" dimensions are
present (auth, persistence, external calls, etc.), a **risk tier** — A, B or C, derived from its size
and those dimensions, which sets how much verification and how many attempts it gets later — and any
open question it couldn't answer for you. It closes with a coverage table proving nothing was missed.

**Decomposition is lazy.** In multi-section mode only the section you asked for gets its
`.md`/`.txt` pair; the others sit in the index as `NOT YET DECOMPOSED`, and the skill just reports
the next action — *"decompose section `<slug>`"*. That's deliberate: a section decomposed weeks
before it's built goes stale. Adding a section to the index never triggers a seed either, because
a section with no `.txt` has no build order to pick a target from. And if you run the project in
waves, each wave can be its own section — the skill asks which way to go as the new scope arrives.

**Four things skip that last write**, and the skill records which one on the `Handoff` line of its
own Status block: Spec Kit not installed; Spec Kit installed but its preflight refuses (for example
`.specify/` not tracked by git); real work in flight; or nothing left to seed because every
decomposed feature is done.

**`docs/` is fixed, not configurable.** And the `.txt` files are machine-read: feature names only,
one per line, no comments and no status markers. The seed counts those lines to compute progress, so
anything else there would inflate the total and never match a feature. The human-readable build
order — increment markers and all — lives in the roadmap `.md` beside it.

## An illustrative example

Given a two-paragraph PRD for a tiny shared task tracker with no auth details specified, an
illustrative run produces something shaped like this (trimmed):

```markdown
# TinyTasks — Roadmap

### tt-create-task
- Objective: Let a team member create a task with a title and an assignee.
- Depends on: —
- Task estimate: 5
- Open questions:
  - How are teams and users (task assignees) identified for v1 — is there a
    pre-existing auth/team system, or does one need to be built here? — status: open

### tt-complete-task
- Depends on: tt-create-task
...

## Coverage
| Scope-unit | Disposition |
|---|---|
| S1 | tt-create-task |
| S2 | tt-complete-task |
| S3 | tt-list-open-tasks |
`uncovered: none (0 deferred, 0 pre-existing, listed above)`
```

Notice it didn't guess how team membership works — the PRD never said, so it recorded it as an open
question instead. That's by design: it never decides something ambiguous on your behalf.

**The seed still runs** — whenever there was one to run at all (see below). A blocking question is
listed in the constitution's "not decided" list, the `Next step` of `## Status` points at answering it
rather than at specifying the feature, and the run reports this as **seeded but blocked**, never as
"not seeded". What's held back is only the copy-and-paste start command, so you aren't handed one
that would start a feature that can't start cleanly.

## The questions it asks before finishing

Before closing the roadmap, it runs one short sweep of **project-wide decisions** — the ones that
would otherwise get re-decided, differently, inside every feature: soft or hard delete, the auth
model, what happens on a partial failure, retry and idempotency policy, what must never be logged.
It only asks about themes your roadmap actually touches, and each comes with a recommended default
you can accept in a word. The outcome goes into a `## Cross-Cutting Decisions` block that every
feature is then built against.

**Expect a ledger, not a list of answers.** That block carries exactly one row per theme in the
rubric — none absent, none twice — and a row reads in one of four ways: the decision plus a line of
reasoning; `N/A because <reason> (as of <roadmap>)` when nothing decomposed so far touches it; `not
decided`, pointing at the open question it became; or `deferred to feature <name>` when the question
got its own feature in the build order. So `N/A` rows are the block working, not something missing —
completeness is its whole value, since Spec Kit reads it, as part of the constitution, before every command,
so "not listed here" has to mean "this project has no such theme" and never "we forgot".

An unanswered theme lands in two places — the `not decided` row, plus an open question carrying an
`affects:` line naming what the answer would reach. That pair holds up the start command for the
features it actually reaches; answering it releases them.

It deliberately **does not** ask about everything. Decisions that live inside a single feature —
layout, response shape, error wording — are left to Spec Kit's plan step, which reads
the code and answers them better for it. Those are listed in an
`## Expected Gray Areas` block so you can see what's coming without having to decide it now.

## What happens next

**The "how do you want to build it" question only comes up when something was actually seeded and
Spec Kit is ready.** Otherwise the run ends with the report and the reason. Six endings
stop before the question: only Phase 1 ran, so a section is indexed but not decomposed; a roadmap
name drifted from a directory already on disk; real work is in flight; every decomposed feature is
already done; Spec Kit is not installed; or it is, but its preflight refuses. In
all six the roadmap is finished and usable as it stands — what's missing is the seed, not the
plan.

**If Spec Kit is not installed, it generates the roadmap anyway.** Phases 1 and 2 write only to
`docs/`, so you get the whole thing, and **nothing at all is created under `.specify/`**. The seed asks the
preflight what is wrong and prints the install command it would need; it installs nothing itself. The reason
goes durably onto the `Handoff` line of the Status block, so a later run can tell "never seeded" from
"seeded and since overwritten". Install Spec Kit, ask for the seed again, and the chain completes
**without re-running Phase 2**.

When there is a target and Spec Kit is ready, it says the planning work is finished and asks **how
you want to build it**. Two options — three in Claude Code:

**A — one feature at a time.** You get the command for the next feature only, run it, and come back
when it passes:

```
Build the feature `tt-create-task` with GitHub Spec Kit. First do the one-time setup of section 2a of
.claude/skills/spec-driven-roadmap/references/speckit-cycle.md, which starts with
`python3 .claude/skills/spec-driven-roadmap/scripts/speckit-seed.py preflight --root . --fix-gitignore` and goes on to
the gate I confirm, the constitution, the commit I make and a second preflight; stop if a step refuses.
Work in `specs/tt-create-task/` — that exact directory name — with SPECIFY_FEATURE_DIRECTORY=specs/tt-create-task in
every shell command, and follow .claude/skills/spec-driven-roadmap/references/speckit-cycle.md: /speckit-specify with the
description printed by `python3 .claude/skills/spec-driven-roadmap/scripts/feature-brief.py tt-create-task --for specify`, then,
with the human present, /speckit-clarify while questions remain, /speckit-plan with its `--for plan` output,
/speckit-tasks and /speckit-implement. The `## Cross-Cutting Decisions` of docs/ROADMAP.md are settled and are
in the project's constitution: do not re-decide what they answer. Tests are required for every acceptance
scenario. Do not open docs/ROADMAP.md whole; if the script cannot run, read only its `### tt-create-task` entry and
the lines naming tt-create-task.
```

The prompt names the preflight, the cycle's reference and the two `feature-brief.py` outputs, so the session needs nothing else from you. The
builder reads only its own feature's slice of the roadmap — on two real projects a median of about a
tenth of the files it would otherwise open — because every turn an agent takes re-reads everything
it has read.

**B — a whole roadmap in one loop.** You get a prompt that starts with `/loop` (your CLI's own loop
command — Claude Code, Cursor and OpenCode all have one) and doesn't stop until every feature in that
roadmap is verified, or until a feature needs you: one that cannot pass, one only the loop's own session
checked, or one it could not merge. It leaves each of those on its branch, and you merge only one whose
verification passed. Because a loop runs unattended with nobody to ask, this option requires a
roadmap with **zero open questions** — so the skill first reads the whole roadmap for gaps,
interviews you until every open question is answered, writes the answers back, then re-reads the
files from disk to confirm nothing is left open. Only then does it hand you the prompt. Those
answers stay in the file for good, as the record of what was decided and why — worth having, and
also the single biggest reason a roadmap grows from one wave to the next.

**The loop's own session only coordinates.** If the session you run it in can spawn sub-agents (the
skill asks), each feature is built by a fresh sub-agent and then verified by another — never the
builder's own child — and only one line per feature stays in the loop's conversation. That matters
because a conversation re-reads everything in it on every turn: on a real multi-agent build,
re-reading context was about three quarters of the cost. The skill writes the sub-agent definitions
into `.claude/agents/` so each role has its own effort setting (`medium` by default); the model stays yours to choose. Without
sub-agents, the whole build happens in the one conversation, and the skill tells you plainly that
option A in a fresh session per feature is then the cheaper path.

**What option B trades away is not "no questions left".** The loop doesn't eliminate the gray areas
the skill deliberately left to Spec Kit — it decides each one with what the code, a setting or the
roadmap already answers and **writes it down**: `/speckit-plan` resolves a lookup into its
`research.md`; a product-level default the agent had to take is written under `## Assumptions` as
`Auto-decided:`; a decision only you could make stops that feature. A roadmap entry that contradicts a principle you wrote
yourself in the constitution, outside its managed region, is not such a stop, in B, C or manager mode, security and data
rules included: it is built as asked and the plan's Complexity Tracking table says which principle and why. Read it.
A principle inside the managed region still stops the feature. Reviewing those afterwards is the
expected step, not extra work. The count in that roadmap's `## Expected Gray Areas` block sizes the trade up front,
and it's a **floor, not a ceiling** — it holds only what the planning sweep turned up, while each
feature's own plan step finds more on top of it.

**Two things the loop will not do, and one place it stops.** It never edits, weakens, skips or
deletes a test to reach a `PASS`, and it never records a feature as done while its suite is red — the
verified `PASS` is the only evidence the run produces, and a test bent to produce it destroys the
evidence instead of the defect. It also approves its own specs, plans and task lists, because
nobody is there to; it names what it self-approved in each feature's `## Assumptions`, so you can find them
afterwards, and its `PASS` means the suite was green and a second reader found nothing against the requirements, not that a person agreed. And if the same feature comes out of verification without a `PASS` twice, the run stops
and tells you rather than trying again or moving on — a feature that cannot pass is the one thing the
loop cannot settle by itself.

**One loop covers one roadmap.** If you split your product into section roadmaps, the loop builds the
section you're on — not the whole product. That's deliberate: what one section hands another stays
provisional until that section is actually built, so the gap between two sections is where the plan
meets what shipped. It's a checkpoint worth keeping a human in. When a section finishes, you come
back, the skill re-seeds, and the next section gets its own loop.

**C — a pipeline run, Claude Code only.** The same one roadmap, built by a Workflow script the skill
ships: per feature a builder, a fresh prover that gives your gate one verdict per tree and writes a receipt, the
skill's own verifier, whose report the gate reads — which by default reuses that receipt instead of re-running the suite — a reviewer
for risk-tier A features, and a merger that by default runs the gate on the exact tree before merging and refuses to merge a branch that changed `docs/process/pipeline.json` (`config-guard.py`). Attempts are
capped by tier, and the third is told to name the invariant its predecessors kept missing before it
writes code. The skill asks you once for the gate every feature must pass — your whole gate, or, if
your project keeps its whole suite for a batch barrier, your per-feature gate plus that barrier
(`barrierGate`), which then runs on the merged main branch and stops every later merge when it is
red — because every PASS the pipeline records rests on it, and can time that command for you. A gate
longer than one command's 10 minutes is run detached and waited for. Same precondition as B: zero
open questions.

**Option D, manager mode — experimental, and a different way of working.** A, B and C each build one roadmap and stop,
because the seam between two sections is where a person re-plans. When nobody will be there — a
build left running day and night — ask for *"manager mode"* in Claude
Code (a single-section project is one section). You write, once, what you delegate (`manager.delegation`) and which sections still need you
(`stopAt`). Then a Workflow — a script, not a conversation, so it cannot lose its mission to a
long context — takes each remaining section in build order, decomposes it just before building it,
answers the open questions itself (the conservative option, marked `Decided by the manager`), and
builds it with option C's pipeline. It stops before a reserved section or on a red barrier, and skips
anything that depends on a section that did not finish. Afterwards, the decisions are yours to review:
each one is marked in the roadmaps and listed in the run's record. You also pick how far it may go
without you: at `decide` it leaves what breaks to you (a red barrier stops the run, and a section it cannot
finish waits for you with what depends on it); at `unblock` it triages a red barrier — a
script decides whether the merges broke the test or it was broken before — repairs it without
loosening anything, and has the repair checked by an agent that did not write it.

⚠️ **Either way, run that prompt in a new chat session, with clean context** — not in the session
that generated the roadmap. The skill will tell you this too. In a fresh session **the prompt itself
is the channel**: Spec Kit's commands re-derive what they need from the paths in that prompt and the
files on disk; the constitution and `feature.json` carry what the prompt cannot — which is why the
prompt must be pasted intact, exact directory name and all. Reusing the planning session just risks the agent working from remembered conversation instead
of the written artifacts, and starts the build with the context budget already spent.

That prompt is the last thing this skill does. From there, the whole build cycle — spec, plan,
tasks, implementation, verification — belongs entirely to Spec Kit. Even in loop mode,
it's your CLI driving Spec Kit; this one has already stopped. It
won't intervene again until you ask it to generate or refresh a roadmap.

## How it knows what's already built

It never takes anyone's word for it, and the presence of a file proves nothing. It asks `speckit-gate.py`, a script, which reads the feature's `specs/<feature>/verification.md` and refuses (exit 1, every reason listed) when the report is missing, unfilled, failing, stale (the code changed after it was written), cites evidence that does not exist, or when a task is unchecked or was deleted from `tasks.md` without saying why; exit 2 means the script could not decide, which also counts as not done. Question-only features are the one exception: producing no code, they are done when their question is answered. And real work in flight is read from `speckit-gate.py status`, never from a note: while a feature is in flight the seed refreshes its own Status block, names the feature, and stops there. None of that fires once the feature has a real PASS — finished and then paused is not work in flight.

## What shows up in the file and might surprise you

- **A feature that builds nothing.** When one unresolved question gates several later features, it
  can get a small feature of its own whose only job is getting that answer. It carries the literal
  line `discharge: no code — answered open question`, verbatim, because three separate
  consumers key off it: the seed's done-test, its target pick, and the loop prompt's skip list.
- **A Status block at the top of your roadmap** (or of the index, in multi-section mode): counts,
  the remaining build order, the next feature, and whether the seed ran — or why not.
  Regenerated on every seed, so never hand-edit it; whatever was in it before moves to
  `docs/roadmap-history.md`. A loop run adds one `**Last run**:` line and puts its full account in
  that history, never in the block — every agent pointed at the block would pay for it.
- **English inside a non-English roadmap.** Prose comes out in the language you're working in, but
  feature names, prefixes, slugs, filenames and **every generated heading** stay English: they're
  machine-read keys, path components and directory names, and translating one breaks the seed,
  the `specs/<name>/` directories, or a cross-file lookup.

## Asking whether your roadmap is sound

You can ask this on its own, with no generating involved — *"check my roadmap"*, *"is my roadmap
sound"*. Nothing is written: the skill reads what it produced and tells you what it found.

It is the same list Phase 2 runs when it closes a roadmap, so this is for asking **later** — months
in, after several waves, when you want to know whether the file still hangs together. It checks that
no feature depends on one listed after it, that no name is used twice, that no feature is over the
eight-task budget, that every open question in a feature also appears in the roll-up *and the other
way round*, that the coverage table closes with nothing uncovered, that the build-order `.txt` still
matches the roadmap, and that no feature name collides with another roadmap or a directory under
`specs/`. It also flags the reverse: a feature you already built that no roadmap names any more,
which is what a rename looks like after the fact; and it warns when two names in `docs/` differ only by case,
which Windows and macOS read as one file.

Two things worth knowing. **A failure is a question, not a verdict** — you own the roadmap, and the
output is meant to be read before anything is changed. And it says when it *could not* judge
something rather than guessing, because a false alarm on a real backlog costs more than a missed one.

What it cannot check is the part that needs a human: whether an open question is phrased well enough
to answer, whether a feature is genuinely a vertical slice, and whether a coverage disposition is
honest. Those stay a read.

## Measuring what the agents cost, and upgrading a project

Ask *"measure my agent cost"* and the skill reads your project's own Claude Code transcripts and shows
where the tokens and the time went: by role, by retry, by the model and effort each role ran at, how long
each role's agents ran, how many ran at once, and how much of each conversation was context piling up turn
after turn. It edits nothing. Save a baseline before you
change how agents run and compare after; a saving nobody measured is a guess.

A project an earlier version planned gets the new behaviour by asking *"upgrade this project"* after
installing the new version there: it saves that baseline, lints the roadmap, re-runs the seed — which
empties the old Status block into `docs/roadmap-history.md` — offers to replace old bridge lines in
your `CLAUDE.md`, and asks how you want to build. It never regenerates the roadmap. Before reinstalling it runs the installer's `--check`, which lists any file you
patched in your own copy of the skill (a plain reinstall would replace it), and it validates
`docs/process/pipeline.json` and tells you what changed by default since the version your project came from.

## What it deliberately does *not* do

- It never writes `spec.md`, `plan.md`, `tasks.md`, or application code.
- It never marches through features on its own — no auto-advancing. It can *write you* a `/loop`
  prompt, but running it is your CLI's job, in your session, after this skill has stopped.
- It never guesses an ambiguity — it asks, or records it as an open question. That question holds
  back the **target feature's** start command, not the backlog: a feature's own question blocks that
  feature, and a project-wide one blocks only when its `affects:` line reads `all` or names the
  target. Blocking wider would freeze the whole backlog behind one project-wide question.
- It never re-derives what `codenavi` already mapped — if it is installed, the skill reuses that instead of scanning again.

## FAQ

**Do I need to create any file before using this?**
No. Not even the roadmap — that's what it produces. If you already have a document, it's optional
but helpful; if not, it interviews you instead.

**Is the roadmap the only required file?**
It's the only one the whole chain actually needs to get moving — and even that isn't strictly
required by Spec Kit (it can specify a feature from a plain conversation with no prior
file). The roadmap's value is deciding *what* and *in what order* upfront, instead of improvising
feature by feature.

**How do I know whether this skill or Spec Kit is currently active?**
By what it's doing: if it's deciding what to build and in what order, that's this skill. The
moment you see `spec.md`, `plan.md`, `tasks.md`, or actual code being written, that's Spec Kit —
this one has already stepped back.

**What if I already have a roadmap and just want to add more to it?**
Say so — "add this new section to the roadmap" or similar; it never regenerates what's there. Two
ways to land new scope exist, and the skill puts the choice to you as that scope arrives.

**Extend the roadmap you have** — right for a small, continuous addition. Feature names **and their
relative order freeze the moment a `specs/<name>/` directory exists** — not at a passing
verification, so a half-written spec or a failed run freezes its feature too. New scope appends after
that frozen block; an obsolete feature is marked superseded in place, never deleted, never renamed.

**Give the new wave its own section** — right when the new work is a distinct batch rather than a few
more items. The project converts to multi-section: what you have becomes one section roadmap, the new
wave becomes the next, and an index orders them. The exact procedure is
`Converting a single-section project to multi-section`, in `references/index-phase.md`. The
conversion is done by a small Python 3 script that ships with the skill, so a machine with no
`python3` cannot run it.

Why the choice matters: a roadmap only costs you what gets loaded. Builders no longer load it — they
read their feature's slice through `feature-brief.py` — but every planning run and every seed still
reads the roadmap it works on, so one that grows wave after wave is carried through all of them. A
finished section is never loaded whole again: progress is counted from its `.txt` and each feature's
report, while pinpoint reads into its body — the `discharge:` test, the `## Open Questions` roll-up —
still happen. Concretely: a roadmap starts at roughly 900 tokens and each feature adds roughly 200-250, so the skill
flags the size at around 2,000, about 5 features — naming how many are left before a split is needed — and
re-raises the one-or-several question past roughly 3,000, about 9 features. Converting renames
**files, not features**, so nothing already built is affected — with one caveat: the constitution's
region cites the ledger's path, so the seed is re-run afterwards. What it does while a feature is
mid-build is the seed's own rule, and the skill tells you.
