# State scenarios — built, executed, and what they found

> **Built as of v3.19.0, rebuilt on Spec Kit.** `benchmark/fixture/state/` is the shared tree, three overlays
> give the scenarios their deltas, and `run-benchmark.py` knows them as `state-rerun`,
> `state-inflight` and `state-conversion` (and a fourth, `state-speckit`, with its own tree). The report is **ours now**: the gate parses it, so the
> old title forms are gone and the gate corpus (`scripts/fixtures/speckit/`) covers what it cannot parse. What follows is how the fixture was made and why, kept
> because the reasoning is what a later change has to respect.
>
> **How the past was manufactured.** The wave-1 roadmap was **generated** by running the skill on the
> Pauta PRD with `single-section confirmed` at the size re-raise — 17 features, oversize, carrying the
> record line the procedure prescribes. That is a real state a real team reaches, and it is the input
> the conversion scenario needs. The drift on top of it was **authored by hand from the measured
> shapes below**: 27 orphan directories under three dead prefixes, one `SUPERSEDED` entry absent from
> the `.txt`, four of the six title forms, one genuine FAIL, one uncited PASS, and a hand-written constitution
> outside the managed region. The split is the one this file argued for and it held.
>
> **Two things the build measured rather than assumed.** Generating wave 1 from an older tag would
> have unlocked the legacy-roadmap branches — except the ledger already exists in `v3.5.0`, the oldest
> tag here, so those branches stay unreachable and that is now written down instead of attempted. And
> the fixture's `check-roadmap.py` baseline is **1 failed, 1 warning on purpose**; a run that "fixes"
> either has repaired the fixture rather than done its job.

# The original analysis

The benchmark in [`README.md`](README.md) covers the four entry paths and the loop, and every one of
them starts from **input only**: a PRD, or a codebase with no scope document. Three scenarios cannot
be reached that way, because they need a project with a *past*:

| | needs |
|---|---|
| **Re-run over an existing roadmap** | a roadmap already written, features already named, a new wave arriving |
| **Seed with work in flight** | `specs/*` at mixed states, and a feature pointer naming one that is started and not passed |
| **Conversion over generated output** | a single-section roadmap whose names are frozen by directories on disk |

Nobody has run any of the three. This file records what a fixture for them must look like, and it is
grounded in a real project rather than imagined — which turned out to matter more than expected.

## What a real six-month project looks like

Read from one, at v3.5.0, mid-flight. **Structure only; none of its content is here or ever will be —
it is a private repository.** The shapes:

```
37 feature directories on disk, 9 features in the current ROADMAP.md        -> 30 orphans
4 distinct wave prefixes                                                    -> four waves
1 entry marked SUPERSEDED in the .md
3 lines of divergence between the .md and the .txt
~5,900 tokens                                                               -> nearly 2x the threshold
pointer: feature 6 of 8, Execute, T1-T3 done, Verifier pending
```

**Thirty of thirty-seven built features are not named by the current roadmap.** That is not neglect —
it is what four waves over six months produce, and it is the single most important shape a synthetic
fixture will not reproduce, because whoever writes one keeps the roadmap and the directories in step
without thinking about it.

## The finding that paid for reading it

The reports on disk carried **six distinct title forms** (they were written by another skill; the report is ours now, a single grammar the gate parses):

```
# <feature> Validation          # Validation Report — <feature>
# <feature> — Validação         # Validation: <feature>
# <feature> — Verifier Report   # Validação — <feature>
```

The first selection rule matched headings whose text *starts with* a word. **Four of the six
fail that test**, and the Portuguese one contains none of it. The rule had even
documented the trap — *"the word comes last"* — for one form, without noticing there were six.

The Verifier writes prose, and prose varies. A synthetic fixture would have carried one form, written
by whoever built it, six times over. Fixed in v3.16.0: the selection matches the word **anywhere** in
the heading and accepts the translated and `Verifier` spellings.

**The lesson generalises past this bug.** Anywhere the skill reads an artifact another skill wrote,
the template is a *sample*, not a spec. A fixture built from a template tests the happy path only.

## What the fixtures must carry

Build them over the existing Pauta domain in [`fixture/`](fixture/) — same PRD, same features, at
different points in time. Nothing new to invent, no second answer key, and the domain is fictional.

**Shared skeleton, per scenario:**

- `docs/ROADMAP.md` + `docs/roadmap.txt`, deliberately **not** in step — one `SUPERSEDED` entry in
  the `.md` and absent from the `.txt` is the real shape.
- `specs/<name>/` (spec, plan, tasks, `verification.md`) for the built ones, **with at least one genuine FAIL and one PASS with no
  `path.ext:NN` citation** — which the gate must read as not done (`evidence-missing`). The drift of title forms is no longer authored: the gate has one grammar.
- Feature directories that the roadmap no longer names, in a ratio near 3:1. Anything tidier is not
  what six months looks like.
- `.specify/memory/constitution.md` with the project's own principles **outside** the managed region, and `.specify/feature.json` naming the feature in flight.
- `git init` and real history, built by the runner rather than stored (a verified feature is built on its own branch and merged fast-forward, because the gate's frozen mode refuses a report whose Head is not in main's history), so the conversion script's
  `git mv` path is exercised. Its `--rollback` unstages, and that branch has never run against a
  fixture with history.

**Per scenario, on top of that:**

1. **Re-run** — two wave prefixes, the second wave's scope arriving as a new source. Expected: the
   roadmap is extended, never regenerated; existing names unchanged, the started ones in their relative order; the
   user is asked extend-versus-new-section.
2. **Work in flight** — the pointer names a feature with a spec and no report. Expected: the
   seed writes `## Status`, the `**Handoff**` line records
   `not rewritten this run`, the pointer is untouched, and no prompt is handed over.
3. **Conversion** — single-section, over threshold, names frozen by directories. Expected: the slug is
   *derived* from the existing prefix and never chosen; `## Status` and `## Cross-Cutting Decisions`
   move to the index; a mandatory re-seed; and with work in flight, the documented exit taken rather
   than a silent skip.

## Build them in this order, and generate the interiors

Worked out by reading the three scenarios against the code that executes them. Recorded because the
reasoning is expensive to redo and none of it is visible from the files themselves.

**1. Re-run.** It builds the shared skeleton the other two consume, and both route through the same
upstream fork — `scope-phase.md`'s extend-versus-own-section question, answered *extend* here and
*own section* for the conversion, off the same disk state and the same wave-2 source. Its scoring
needs only snapshot-and-diff, no git semantics. Derive the wave-2 source from the four capabilities
`fixture/PRD.md` already defers: a source's own out-of-scope statements are never scope-units, so
promoting two or three of them into a `docs/PRD-v2.md` is realistic and needs no second answer key.

**2. Work in flight.** Cheapest marginal cost — a pointer variant on the tree scenario 1
built, plus one feature directory with a spec and no report. It cannot come first: the
seed never self-triggers, so it needs a Phase 2 run above it. Its central claim is also the most
mechanically decidable in the set: the pointer's bytes and the `specs/` tree hash are identical.

**3. Conversion.** Last because it needs the most new machinery, not because it is hardest to
justify — it would execute more never-run code than the other two combined: the `git mv` path, the
`--rollback` unstage against real history, and the whole work-in-flight exit procedure. Built third, it composes two already-scored states.

### Generate the artifact interiors; author the drift by hand

Do **not** hand-write the `specs/` artifacts wholesale, and do not try to generate them wholesale
either. The two failure modes are different and the split is clean.

Hand-writing fails on **interiors** — things that are byproducts of a process, not of a template, and
that a fixture author would invent and then test their own invention against:

- the task-completion marking convention, which the gate keys on (`[x]` in `tasks.md`) and which a template only samples;
- a genuine FAIL report whose rows still hold, which is the trap the gate's verdict line closes;
- two `**Verdict**:` lines, which the gate refuses as `verdict-duplicate`;
- `path.ext:NN` citations that resolve to lines that exist at the recorded Head (`evidence-dangling` otherwise).

Generation cannot produce what only **time** produces, so author these deliberately: the ~3:1 orphan ratio, the `.md`/`.txt` divergence, the `SUPERSEDED` entry. One
generation is one model, on one day, under one Spec Kit version — a real `specs/` is layered
across several. **A template is a sample, not a spec**: one real generated interior (`spec.md`, `plan.md`, `tasks.md` from a real run) is still owed, and every dialect difference with the hand-built interiors becomes a corpus row.

**Two cautions.** Run one feature as a spike before committing to the full build; it answers what
completion marking the model actually writes, whether the loop prompt survives the approval gates,
and how much persistence the stub routers need. And keep the generation run and the scored runs
**separate and labelled** — generating a fixture by running the skill that the fixture then scores
is the benchmark grading its own output.

### What the runner still needs

- Scenario keys for the three, each fixture tree owning its own `docs/PRD.md` (`cmd_setup` copies
  with `copytree` and no `dirs_exist_ok`).
- `git init` plus one commit at the end of `cmd_setup`, which is what makes the central assertions
  mechanical.
- A pre-run snapshot at setup — heading order, the `.txt`, the orphan list, the ledger rows — so
  scoring is a diff rather than a grep.
- **Their own scorer.** `cmd_score`'s seven-ambiguity grep is meaningless on a pre-populated tree;
  the baseline subtraction added in 3.18.0 keeps it honest but a state scenario needs different
  assertions, not a discounted version of these.
- The expected **non-zero** `check-roadmap.py` baseline recorded by failing-check name, because the
  prescribed `.md`/`.txt` divergence is deliberate and will otherwise read as a regression.

## Why this is not a separate repository

Same reason the current benchmark is not: **the answer key changes when a rule changes**, and a
fixture in another repository keeps asserting the old expectation — green and wrong. Multiple
scenarios, one repository, one answer key versioned with the rules it tests.

The private project stays untouched and unreferenced. It was read once, for shapes. It is a live
environment with work in flight, and running a seed or a conversion against it would write over real
progress — the conversion script would refuse, but that refusal is not something to verify on
somebody's production backlog.
