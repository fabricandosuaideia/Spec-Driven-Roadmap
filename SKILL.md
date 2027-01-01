---
name: spec-driven-roadmap
description: 'Generates a dependency-ordered feature backlog (a ROADMAP.md plus a build-order .txt, or a ROADMAP-INDEX.md with one roadmap per section) and seeds GitHub Spec Kit so it can start building feature one. Sources the scope from a PRD, architecture doc or flowchart, from an interview, or from an existing codebase. Use when the user says "generate a roadmap", "create a roadmap", "plan product", "decompose this into features", "turn this PRD into a backlog", or "I do not know what to build yet"; to CHECK a roadmap it produced: "check my roadmap", "lint the roadmap"; to REFRESH its status after work: "update the roadmap status"; to MEASURE agent cost: "measure my agent cost", "where did my quota go"; to UPGRADE a project that uses it: "upgrade this project"; and, on the owner''s delegation, to BUILD every section unattended: "manager mode". Do NOT use for a feature''s spec, plan, tasks or code, for driving construction, or for "resume work" - those belong to Spec Kit.'
license: MIT
metadata:
  author: Fabricando Sua Ideia - github.com/fabricandosuaideia
  version: "6.0.0"
---

# Spec-Driven Roadmap

Turn a system's scope into a dependency-ordered feature backlog, ready for GitHub Spec Kit to
build one feature at a time. This skill **plans once and hands off once**: it locates or creates the
scope, decomposes it into vertical features, and seeds Spec Kit with the first feature to
build. It never builds anything itself.

```
PHASE 0            PHASE 1          PHASE 2            SEED        
scope + ask   →    index       →    decompose     →    durable Status in docs/
0a doc exists      (multi-           (per section,      + the constitution and
0b interview        section           or all at once     the feature pointer in
0c codebase         mode only)        if single)         .specify/, then this skill is done
```

**Precedence: when this file and a reference file disagree, the reference file wins.** This file is
a map; the procedures live in `references/`. Read the relevant reference completely before acting.

| Phase | Reference | What it does |
|---|---|---|
| 0 | [references/scope-phase.md](references/scope-phase.md) | Locate a source doc (0a), interview to create one (0b), or derive one from the codebase (0c). Runs Spec Kit's preflight, fixes the output language, and decides single-vs-multi mode. |
| 1 | [references/index-phase.md](references/index-phase.md) | Multi-section mode only: section map, dependency graph, boundary contracts. |
| 2 | [references/decompose-phase.md](references/decompose-phase.md) | Slice into vertical features with full coverage, open questions, and a build order. Then pre-empt the cross-cutting gray areas, and record the ones left to `/speckit-plan`. |
| Seed | [references/seed-phase.md](references/seed-phase.md) | Write the durable `## Status` block through `scripts/status-block.py`, then — only when Spec Kit is installed and its preflight passes — seed its constitution and the feature pointer through `scripts/speckit-seed.py`. Its report (Step 7) ends the procedure only when nothing was seeded; otherwise the same reply asks Step 8's question. **Also its own entry, on a project with a roadmap:** *"update the roadmap status"*, *"refresh the status"*, *"re-seed"*, *"what's next"* after work was done — run it from its third trigger through to Step 8's question whenever Step 7 allows — asking how to build is part of the seed, and the user may decline it. Steps 1-7 may be handed to a sub-agent; Step 8 never — it is a question, so the session the user talks to asks it when the report comes back. Never answer such a request by editing `## Status` yourself. |
| Upgrade | [references/upgrade-project.md](references/upgrade-project.md) | Its own entry, for a project a previous version already planned: first see what an install would replace (the installer's `--check` lists files the project changed in its own copy of the skill), baseline the cost, validate `pipeline.json` (`plan-pipeline.py --check-config`) and say what changed by default (`references/upgrade-notes.md`), lint, re-run the seed (which empties `## Status` into `docs/roadmap-history.md`), offer the current bridge lines, then Steps 8-10 as usual. Never regenerates the roadmap; never reinstalls over a local change without a yes. |
| Manager | [references/manager-mode.md](references/manager-mode.md) | Its own entry, and option D (experimental) at the seed's Step 8 — Claude Code only, two levels (`decide` leaves what breaks to the owner — a red barrier stops the run, an unfinished section waits; `unblock` also triages and repairs a red barrier and classifies a feature the gate cannot decide): *"manager mode"*, *"modo gestor"*, *"build everything unattended"*. On the owner's written delegation, a Workflow walks every remaining section in build order — decomposes it just before building it, deciding what would otherwise be asked and marking each decision as the manager's, then builds it with option C's pipeline. Stops where the owner reserved a section, on a red barrier, and never builds on a section that did not finish. |
| Handover | [references/handover-prompt.md](references/handover-prompt.md) | Reached only from the seed's Step 7. Asks how the user wants to build — a single feature, a `/loop` over one roadmap (which first requires every open question in it closed) or, in Claude Code, the pipeline (option C) or manager mode (option D) — and emits the prompt for it. The `/loop` template is in [loop.md](references/loop.md); read it only for a loop. |

## Version and model

**The canonical version of this skill is the `metadata.version` value in this file's frontmatter.**
There is no top-level `version` field in a `SKILL.md` — the [Agent Skills
spec](https://agentskills.io/specification) defines six keys (`name`, `description`, `license`,
`compatibility`, `metadata`, `allowed-tools`), and its own example nests `author` and `version`
under `metadata`, which is what this file does. The installers copy `SKILL.md`, `references/` and
the runtime `scripts/`, so this frontmatter is the single version stamp that ever reaches the
user's disk.

**Announce that version before the first question of any run.** State the version read from this
file's frontmatter — **open the file and read that frontmatter at run time; never fill the number
from memory or inference**. The frontmatter is what the installers stamp and what discovery reads,
so it may not be in context alongside this body, and a wrong number asserts a false provenance for
the whole run. If it cannot be read, announce `unknown` rather than dropping the line. State too
where to check the latest published one, decided by the path this file resolved from: under a
plugins directory → `/plugin update`; under
`.claude/skills/spec-driven-roadmap/`, project or home → **the installer's `--check` is the check**
(`-Check` for `install.ps1`): it prints the installed and the available version, and the files the project
changed in its own copy, and changes nothing. Never send them to the README — the installers
copy `SKILL.md`, `references/` and `scripts/`, and two runs pointed a user at a file they lacked; anywhere else, such as a repository checkout → say where it is running from and that
neither update route applies. One line, delivered as an announcement — never as a question, so it
costs no turn (scope-phase.md, preamble).

**Model and effort are a recommendation this skill states and never applies itself.** A run here
freezes build order, scope boundaries and feature names into files Spec Kit's whole build cycle
then obeys, and rule 1 turns on recognising a genuine ambiguity instead of filling the gap. Running
on the strongest available model, at its default effort (`medium` on Opus 5.6 and Sonnet 5.6), is
therefore recommended; `high` or `xhigh` is for an exceptionally hard roadmap, and the same level name
is not the same effort on different models. The user sets
both with `/model` and `/effort` **before** starting. This skill never switches them on its own: a
frontmatter `model` would hold for the current turn only — *"The override applies for the rest of
the current turn and is not saved to settings; the session model resumes on your next prompt"* — and
this skill is multi-turn by design. And any field outside the spec's six breaks packaging and upload
for claude.ai and the Skills API: *"If you include any field the spec doesn't allow, packaging or
upload fails with a hard error instead of ignoring the field"*, with the documented error naming the
allowed set — *"Unexpected key(s) in SKILL.md frontmatter: argument-hint. Allowed properties are:
allowed-tools, compatibility, description, license, metadata, name"*. All three quotations from the
[Claude Code skills documentation](https://code.claude.com/docs/en/skills), consulted 2026-08-07 —
the `model` one from its frontmatter reference table, the two on packaging from its
`Using skill frontmatter outside Claude Code` section.

## Checking an existing roadmap

The user can ask for this on its own — *"check my roadmap"*, *"is my roadmap sound"* — with no
generation involved. It is a read, so no phase runs and nothing is written:

```
python3 <skill-dir>/scripts/check-roadmap.py --root <project-root>
```

`<skill-dir>` is the directory holding this file, resolved from disk the same way seed-phase.md's
Step 5 resolves the version. **You run it, not the user** — they asked a question, and the answer is
what the output means for their backlog, not a command to type. Report what failed, what it warns
about, and what it explicitly could not judge; a failure is a question for them to answer, never a
verdict, and the script never edits. If the file is not on disk, the install predates it: say so,
point at the README's reinstall path, and fall back to decompose-phase.md's written sanity checks.

Phase 2 runs it too, as its own closing check — see decompose-phase.md, "Sanity checks".

## Measuring what the agent runs cost

Also standalone, also a read: *"measure my agent cost"*, *"where did my quota go"*, *"why is the build
so slow"*.

```
python3 <skill-dir>/scripts/measure-agents.py --project <project-root> [--since YYYY-MM-DD]
```

It reads the project's own Claude Code transcripts and prints shares — token classes, cost by role
(from each agent's label), context at the first turn and how much of it is growth, retries, and how
many notifications the orchestrator processed — and **time**: the wall-clock each workflow role took
and its share, how many agents ran at once on the run's own clock, how many verifications passed or
were refused, and which stage the other refusals came from (a builder that did not finish, a prover
that refused, a reviewer's blocker or major, a failed merge). Tokens and time are different prices (on one project the prover and the merger, which run the gate, were
about 60% of the agent time and about 13% of the relative cost), so look at both before choosing a lever. **You run it; report what it points at, in the
user's language, and never read its unit as money or quota** — the script says why. Save a baseline
with `--save-baseline` before a change to how agents run and compare with `--baseline` after it: a
lever with no before/after measurement is a hypothesis, and must be reported as one. Exit `2` means
nothing was measured (no transcripts, or none in the window) — say that, never "zero cost".

## Non-negotiable rules

1. **Never decide a genuine ambiguity.** A missing technology choice, an undefined business rule, a
   source that just does not say — record it in the feature's `open questions` field, citing where
   it is unresolved. Never guess, never pick a silent default. An ambiguity belonging to no single
   feature has a home too: the `## Open Questions` roll-up, tagged `cross-cutting` and carrying an
   `affects:` line naming the features it reaches (Phase 2 Step 7a). "There was no feature to put it
   in" is never a reason it goes unrecorded. **The one exception is manager mode**
   ([references/manager-mode.md](references/manager-mode.md)), which exists only on the owner's
   written delegation: there the manager decides what would have been asked, and marks every such
   answer as its own for the owner to review. Nowhere else does anyone decide for the user.
2. **Vertical slices only.** A feature is route + service + persistence + test for one coherent
   capability. Never slice by architectural layer. *One bounded exception:* a genuinely shared
   foundation consumed by three or more later features may be its own slice, and must name its
   consumers (see decompose-phase Step 3).
3. **Eight tasks per feature, maximum.** Over budget means split and say why. Never pad.
4. **No forward dependencies.** A feature may only depend on one listed earlier in the same roadmap.
   Cross-section needs are boundary contracts, never "depends on".
5. **Full coverage, exactly once.** Every scope-unit maps to exactly one feature, or to an explicit
   `deferred` / `pre-existing` disposition. The coverage table must close with `uncovered: none`.
6. **Globally unique feature names.** Check every `docs/ROADMAP-*.md`, `docs/ROADMAP.md`, and every
   existing `specs/*` directory before naming anything.
7. **Flag implicit-requirement dimensions** per feature: persistence/state, external calls, auth,
   payments, concurrency, state transitions. Any present, or any open question still `status: open`,
   sets "needs pre-written context.md" to yes — an *answered* question does not, which is what lets
   the field flip back after an interview closes one. These six are this skill's own dimension list:
   they set the risk-tier floor (decompose-phase Step 6) and predict that `/speckit-specify` or
   `/speckit-clarify` will meet a decision only the user can make. They are not rule 8's rubric; the
   two lists overlap but are not interchangeable. The field name is a machine-read key and does not
   change.
8. **Pre-empt only the gray areas Spec Kit cannot see.** Flagging predicts *that* a decision only the
   user can make is coming; it says nothing about *what* it will be. Phase 2's Step 7 closes that gap
   against this skill's own **rubric** of nine themes — a different, longer list than rule 7's six
   dimensions — and splits by a three-part test: only-the-user-decides, spans two or more features,
   expensive to reverse. **Test 1 is a gate, not a peer.** Fail it — the code, config or conventions
   can answer — and it was never a rule 1 ambiguity: it is a lookup, and it goes to
   `## Expected Gray Areas` for `/speckit-plan`, which answers it better with the code in front of it.
   Pass it and it is recorded as a question, always; tests 2 and 3 decide only *where*. Three
   destinations, exactly one each: passes all three **and answered** → that theme's row in
   `## Cross-Cutting Decisions`, which the seed carries into Spec Kit's constitution; passes all three
   but left **unanswered** → a `cross-cutting` question in `## Open Questions` plus a `not decided` row
   in that same ledger, because silence never promotes a proposed default into a decision; passes test
   1 but fails 2 or 3 → the carrying feature's own `open questions` field, which reaches that feature's
   spec as a clarification. A decision only the user can make never lands in
   `## Expected Gray Areas`, whatever its blast radius — that block is swept by nothing, so putting one
   there is rule 1's silent default wearing rule 8's clothes. Never sweep everything: a question asked
   here that the built code would have answered later spends the user's attention twice.
9. **Ask how the scope is shaped.** Single unified roadmap versus multiple section roadmaps is the
   user's call, made explicitly in Phase 0. Never infer it from how big the source looks. Exception:
   an existing `docs/ROADMAP-INDEX.md` or `docs/ROADMAP.md` already fixed the mode — continue in it.
   If *both* exist, that is a contradiction: stop and ask which is authoritative. Section roadmaps
   (`docs/ROADMAP-<slug>.md`) present with **no** `docs/ROADMAP-INDEX.md` beside them are the same
   class of contradiction — a single-to-multi conversion that stopped half-way, leaving orphaned
   section roadmaps: stop and ask before writing anything. That glob is a filename pattern, not a
   proof: a `docs/ROADMAP-*.md` carrying no feature entries and named by no index is some other
   document that happens to match, so proceed and record having checked.
10. **Delegate, never author, never loop.** Never write `spec.md`, `plan.md`, `tasks.md`,
    `research.md`, `data-model.md`, `contracts/`, `checklists/`, `verification.md`, or application
    code. Never re-invoke this skill to march through features. Phase 0's own modes write
    only to `docs/` — never into Spec Kit's namespace (`specs/`, `.specify/`); the two writes rule 11
    names are the only exceptions. Handing the user a `/loop` prompt at the seed is not an exception:
    this skill emits that text and stops. The loop is the user's CLI driving Spec Kit, never this skill
    running itself. **Manager mode is the one exception the owner opts into**: a Workflow script, not a
    conversation, that runs Spec Kit section after section through option C's pipeline — and even there
    this skill authors no spec, plan or code.
11. **Seed only what Spec Kit reads, and never clobber real work.** Write the durable backlog status
    to this skill's own `docs/` file, and into Spec Kit's namespace exactly two things, each through
    `scripts/speckit-seed.py` and by no other route: the managed region of
    `.specify/memory/constitution.md` — rewritten whole between its two marker comments, text outside
    them never touched — and `.specify/feature.json`, which names the one feature to build next.
    Never anything under `specs/`. Both writes are safe to repeat, which is sometimes required: the
    seed's loop interview can move the target, and neither may contradict the prompt handed over.
    Stop if work is genuinely in flight — tested by evidence (`scripts/speckit-gate.py status`), not by
    whether a pointer file is empty; the pointer write refuses on its own.
12. **Interview and Brownfield modes need explicit confirmation.** Enter them only when a check for
    a source came back empty **and** the user confirmed there is none. An empty `docs/` folder alone
    is never sufficient.
13. **Reuse existing project knowledge before generating any.** Check for `codenavi`, and for a
    `.specify/memory/constitution.md` this skill did not write — the principles in it are decisions
    the project already made — before interviewing or scanning. Read them; never overwrite them (rule
    11 confines this skill's writes to its own marked region).

## Where this writes

**`## Status` is written only by `scripts/status-block.py`, from the seed's Step 5 (or its `--last-run`
from a loop) — never by hand, whatever the request says.** A hand edit is what bloated it to 120 KB on
one project and is what the script exists to prevent; a request to "update the status" is a request to
run the seed.

- `docs/PROJECT.md` — Phase 0b only, when an interview created the scope.
- `docs/CODEBASE-SUMMARY.md` — Phase 0c only, when the codebase was the source.
- `docs/ROADMAP-INDEX.md` — Phase 1, multi-section mode only. Carries the `## Status` and
  `## Cross-Cutting Decisions` blocks.
- `docs/ROADMAP.md` / `docs/ROADMAP-<slug>.md` — Phase 2 feature lists, coverage tables, the
  `## Open Questions` and `## Expected Gray Areas` roll-ups. In single-section mode `ROADMAP.md` also
  carries `## Status` and `## Cross-Cutting Decisions` — exactly one of each exists per project.
- `docs/roadmap.txt` / `docs/roadmap-<slug>.txt` — build order, one feature name per line.
- `.claude/agents/roadmap-builder-a.md`, `roadmap-builder.md`, `roadmap-verifier.md` — Step 10, option
  B with sub-agents only, through `scripts/write-agents.py`: the agent types a loop dispatches, with
  their effort and context budget. Never overwrites a file the user changed.
- `docs/process/pipeline.json` — through `scripts/plan-pipeline.py --init`, by the seed's Step 6 item 2a when the file is
  missing (every option: the gate is confirmed before anything is seeded) or by Step 10's option C: the
  pipeline's config. Its gate commands — per feature, and the batch barrier when the project has one —
  are confirmed by the user, never by this skill; so are manager mode's delegation and `featureStatus`,
  the user's word on a feature the completion gate cannot decide — except that manager mode at level `unblock`
  writes `featureStatus` under that delegation, recorded as its own decision (manager-mode.md).
- `docs/process/lessons.json` and `docs/LESSONS.md` — the lessons ledger, through `scripts/lessons.py` only
  ([references/lessons.md](references/lessons.md)): the pipeline's RECORD agent writes it on the main branch when the owner set
  `"lessons": true` in `docs/process/pipeline.json`, or a person runs it by hand; never edited by hand, and `config-guard.py` refuses a
  feature branch that changes it. A builder's brief prints its confirmed lessons, read from the main branch.
- `docs/roadmap-history.md` — append-only, through `scripts/status-block.py`: every `## Status` body the seed
  replaces and each loop run's account. A log for people; no prompt points an agent at it.
  That is what keeps `## Status` small, and `## Status` is what every handoff points agents at.
- `.specify/memory/constitution.md` (the managed region only) and `.specify/feature.json` — the only writes
  into Spec Kit's namespace, through `scripts/speckit-seed.py`: the region is rewritten whole, the pointer is one key;
  text outside the region is never touched, nothing under `specs/` is ever written. Only when Phase 0 confirmed Spec
  Kit is installed; otherwise nothing under `.specify/` is created.

Output directory is `docs/`. This is fixed, not configurable.

## Relationship to other skills

- **Spec Kit, the build engine.** GitHub Spec Kit does all specify, plan, tasks, implement and verify work and owns
  `specs/` and `.specify/` (except the two writes rule 11 names). This skill never substitutes for it, never decides what it
  would ask, and never re-invokes itself. After the seed, building a feature is Spec Kit's own flow. Spec Kit is an
  open-source project (MIT, GitHub, Inc.) that this skill does not vendor or modify.
- **Optional: `codenavi`.** The code-navigation skill. Phase 0c delegates exploration to it when it is installed, and
  rule 13 names it as project knowledge to reuse.
- **Not a decomposition-planning skill.** Skills with similar names plan monolith-to-microservices
  extraction — sprints, story points, coupling analysis. Different domain entirely.
