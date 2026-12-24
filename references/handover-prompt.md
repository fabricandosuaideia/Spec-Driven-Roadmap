# Handover — Which Prompt, and Emitting It

The seed's last act, split out of [seed-phase.md](seed-phase.md) because it has a different
trigger and a different reader. Steps 1-7 run on every seed; these three run only when Step 7 did
**not** end the procedure — and its exit list ends it whenever nothing was seeded or Spec Kit was not
there. An agent that only needs to refresh a `## Status` block has no reason to carry the loop
prompt's rules, so they live here.

**Enter here from seed-phase.md Step 7, never on your own.** Everything these steps rely on —
the target feature, the remaining build order, the blocker, the mode's resolved paths — is what
Steps 1-6 produced. Running them against anything else emits a prompt pointing at nothing.

**Run them in the session the user is talking to.** Steps 1-7 may have run in a sub-agent; these three
never do. Steps 8 and 9 are questions, and a sub-agent has nobody to put them to — handed the whole
procedure, it can only stop at the question or answer it itself, and either way the user never chose.

**How step numbers read here.** A bare `Step 1`-`Step 7` is [seed-phase.md](seed-phase.md)'s —
the numbering is continuous across the two files because it is one procedure. A bare `Step 8`-`Step
10` is this file's. Any other file's steps are named with it, as they already are elsewhere
(`index-phase Step 4`, `decompose-phase Step 7`). Nothing is renumbered by the split.

Step 6's placeholder table is the authority on `<ROADMAP-PATH>`, `<STATUS-PATH>` and
`<BUILD-ORDER-TXT>`; Step 10 resolves all three against it. `<SUBAGENT-DISPOSITION>` is Step 8's
answer, and the paragraph it resolves to is in [loop.md](loop.md), beside the
template it goes into — a run that emits no loop never needs it.

## Contents

- [Step 8 — Ask which implementation prompt to hand over](#step-8--ask-which-implementation-prompt-to-hand-over)
- [Step 9 — Loop option only: close every open question first](#step-9--loop-option-only-close-every-open-question-first)
- [Step 10 — Hand over the prompt, warn about the session, stop](#step-10--hand-over-the-prompt-warn-about-the-session-stop)

---

## Step 8 — Ask which implementation prompt to hand over

The roadmap is done and the user now has to actually build from it. There are two legitimate ways to
drive that — three in Claude Code, and a fourth there, experimental — and **which one is the user's call — never pick for them, and never
default to the loop because it looks faster.** Ask, in the confirmed output language:

- **Option A — one feature at a time.** They get the prompt for `<target>` only, run it, and come
  back for the next feature when it passes. Full control, a checkpoint per feature.
- **Option B — one `/loop` run over one roadmap.** The build does not stop until every feature in
  *that roadmap* is verified PASS, or until a feature needs the user: one that cannot pass, one only the loop's own conversation
  verified (a CLI without sub-agents), or one it could not merge; it leaves each of those unmerged on its branch. **A loop covers exactly one roadmap file**, so say which:
  - *Single-section mode:* `docs/ROADMAP.md` — that is the whole backlog, so B finishes the product.
  - *Multi-section mode:* the target section's `docs/ROADMAP-<slug>.md` alone, the one Step 4 picked.
    Name that section, name every other section as not covered, and say what happens when it ends:
    they come back, this skill re-seeds, and the next section gets its own loop. Give the reason or
    it reads as a limitation — a boundary contract's producer names are *"provisional until that
    section is decomposed"* (index-phase Step 4; Step 10's scope rule carries the same reason in
    full — keep the two in step), so the gap between two sections is where a plan meets what
    actually shipped. That is a checkpoint, not a step a loop can take unattended.

  State the precondition up front: **that roadmap must have zero open questions**, because a loop has
  no one to ask. If any remain, you will interview them closed first, and only then produce the prompt.

  **When Step 4 recorded a provisional producer, say so here and do not present option B as the
  default** — every feature that consumes one would be built unattended against names that can still
  move. Option A is unaffected, because a human is present. The user may still choose B; then Step 10
  names the provisional producers beside the prompt, in the surrounding message.

- **Option C — a pipeline run, Claude Code only.** The same one roadmap, built by a Workflow script
  this skill ships (`scripts/roadmap-pipeline.js`) instead of one long conversation: per feature a
  builder, a fresh prover that runs the project's gate once and writes a receipt, the verifier
  (`references/verifier.md`) — plus an independent reviewer for risk tier A — and a serialized merge; efforts set per
  role and tier; up to 5/4/3 attempts by tier, the third told to write the invariant first; and, for
  a project that keeps its whole suite for a batch barrier, that barrier on the merged main branch.
  Offer it only when the session is Claude Code (the Workflow tool exists nowhere else) and name what
  it costs to set up: the project's gate command has to be confirmed once, because every PASS the
  pipeline records rests on it. Same precondition as B — zero open questions — and the same scope,
  one roadmap. Say why it spends less than a loop without sub-agents: every role is a short fresh
  conversation, by default the verifier reuses the prover's receipt instead of re-running the suite
  (Step 10's speed levers change that order and what the merge re-runs), and this session only
  receives one line per feature at the end.

- **Option D — manager mode, experimental; Claude Code only.** Not one roadmap but every section still
  to do, in build order, unattended: a Workflow decomposes each section just before building it and
  builds it with option C's pipeline, section after section ([manager-mode.md](manager-mode.md)); in a
  single-section project, the one roadmap with the same autonomy. Say plainly what the user trades:
  **nobody asks them anything** — the manager answers every open question itself, taking the
  conservative option and marking each answer as its own for them to review afterwards, and it runs
  only on a delegation they write in their own words. Name its **two levels**, like narrower or wider
  permissions for an agent: **decide** leaves what breaks to them (a red barrier stops the run; a feature the gate
  cannot decide, or one that did not finish, holds its section and what depends on it until they answer); **unblock** also triages and repairs a red barrier and classifies a feature the gate cannot decide — by script where it
  classifies, with an independent checker before anything merges — at the price of more calls made
  for them, test and code repairs included; a feature that did not finish waits for them at both levels. At **both** levels a builder may also update an existing
  test whose assertion the feature's own spec changes: declared in a commit of its own whose first
  line is `REVOKED-TEST`, and checked by a verifier that did not write it — the user reviews those
  commits afterwards. Say that it is experimental: first run on a real project on 2026-09-29.

Everywhere below, **"the roadmap"** means that one file and its build order — `<ROADMAP-PATH>` and
`<BUILD-ORDER-TXT>` exactly as Step 6's table resolves them for the target section.

**Say what option B actually trades away — it is not "no questions left".** Closing the roadmap's
open questions does not close the gray areas Phase 2 Step 7b deliberately left for the plan step. In a
loop those are resolved by `/speckit-plan` into `research.md` (Decision / Rationale / Alternatives), and a
product-level default lands in the spec's `## Assumptions` as `Auto-decided: <choice> (answered by <file>)`
for the user to review afterwards. A decision only the user could make is not defaulted: it **stops that
feature** with its question. That is a legitimate trade, but it is the user's to make knowingly: option B
means *"the roadmap has no gaps, and the implementation-shape calls inside each feature get decided for you
and written down"*. Name the count from that roadmap's `## Expected Gray Areas` so the size of the trade is
concrete rather than abstract — and say it is a floor, not a ceiling: that block holds only what Phase 2's own
sweep turned up (decompose-phase Step 7b), while each feature's plan generates its own on top of it. A roadmap
that omits the block has none, not an error. Under option A those same gray areas are put to the user in
context, with the code in front of them — which is the better answer whenever a human is available.

**Option B is also the path of greatest accumulation** — a cost that only surfaces after several
waves of work over the same roadmap. Step 9 closes *every* open question in that roadmap before the
prompt exists, and decompose-phase Step 8 requires the results to stay: *"Answered entries stay —
never deleted"*, because the answer itself is the record. Each loop therefore deposits a full set of
answered questions that never leaves the file — in the `## Open Questions` roll-up, and in each
carrying feature's own `open questions` field. Across successive waves aimed at one roadmap that is
the single largest driver of its growth, and it is why a new wave usually reads better as its own
section than as an extension of the one already there —
see `New scope arriving at a project that already has a roadmap` in scope-phase.md. That is a cost
to name, not a veto: option B remains the user's to choose, exactly as this step already frames it.

If Step 6 recorded a blocker, say so here: option A cannot give a clean start command until that
question is answered, and option B's sweep is what answers it.

**Option B only — one more question, and it is about capability, not preference:** *can the session
they will run this in spawn sub-agents?* Claude Code can; other CLIs vary, and the same CLI varies
with how it was started. The answer decides how the loop spends the user's quota, so it is asked, never
assumed, and Step 10 emits the matching paragraph from the loop file.

**Say what the answer buys, in numbers the user can check.** A loop is one conversation, and every turn
of a conversation re-reads everything already in it: on a real multi-agent build, re-reading context
was about three quarters of the cost, and every agent's context grew by roughly 2.5k tokens a turn.
A loop that builds feature after feature in that one conversation therefore pays for feature one's
work again on every turn of feature ten. Told **yes**, the prompt makes this session a coordinator:
each feature is built by a fresh sub-agent and verified by another fresh one — never the builder's
child, which is also what `references/verifier.md` requires of a verifier — and only one verdict line per
feature stays here. Told **no**, the work stays in the one conversation under a strict budget on what
enters it; say plainly that on a long roadmap this is the expensive path, and that option A — each
feature in its own fresh session — costs less than a sub-agent-less loop, at the price of starting
each one by hand. Neither answer makes the loop faster: features are still built one at a time, and
the next never starts before this one has a verified PASS — that ordering is the dependency
guarantee, not a scheduling choice.

Option A → skip to Step 10. Option B or C → Step 9. Option D → [manager-mode.md](manager-mode.md),
"Before the first run", which asks the level — Step 9 does not apply, because the manager answers the open questions
itself, and manager-mode.md carries its own prompt.

## Step 9 — Loop option only: close every open question first

*Only when the user chose option B or C* — both run unattended, so both need every question closed.

A loop runs unattended. Every ambiguity rule 1 refused to guess is a place the run would either stall
or silently guess — so all of them get closed **before** the prompt exists. Announce that first: say
you will read the roadmap for gaps, and that the roadmap must be complete before you can hand over a
loop prompt.

**1. Sweep the roadmap the loop will actually run, in full.** Not just the target feature — the loop
runs past every feature in that file without stopping. Scope the sweep to exactly what the loop
covers and no wider: a question about a section this loop will not build is asked weeks early,
against a decomposition that "When to re-run, and what is frozen" expects to move before it is built.

- Single-section mode: `docs/ROADMAP.md`.
- Multi-section mode: the target section's `docs/ROADMAP-<slug>.md` **only** — plus, in
  `docs/ROADMAP-INDEX.md`, the **Marked-open** items of every boundary contract on an edge into this
  section that a feature here cites in its `external contract consumed` field. Those are open
  questions living in no roll-up, and Step 6's blocker rule checks them for the target feature
  only; the loop runs past every other feature that consumes one.

Read each file top to bottom. Collect open questions from **both** places they live: each feature's
`open questions` field, and the `## Open Questions` roll-up. They can disagree — a question present
in one and missing from the other is still an open question, and the roll-up is the half the loop
prompt's reader is least likely to check.

Also read `## Cross-Cutting Decisions` (in `docs/ROADMAP.md`, or `docs/ROADMAP-INDEX.md` in
multi-section mode), for three things. Its `not decided` rows are the project-level index of
unanswered themes, and they are **in scope for this interview even when their entry lives in a file
this sweep does not cover** — decomposition is lazy, so a theme first raised by a sibling section
keeps its one roll-up entry there (decompose-phase Step 7a). For each `not decided` row: open the
`<roadmap-path>` it names, read only that file's `## Open Questions`, and if the entry's `affects:`
line reads `all` or names any feature in this roadmap, ask it here and write it back per point 3.
Repair a mismatch before anything else, because it is exactly the shape that reaches the build
unnoticed: an entry with no row → add the `not decided` row naming it; a row whose named path holds
no such entry → create the entry in this roadmap's `## Open Questions`, tagged `cross-cutting` with
`affects: all`, and ask it here too. Point 4's propagation check tests every new
answer against the decided rows. And a theme sitting there as an `N/A because` row whose reason no
longer holds is a gap the sweep must close: a decomposed roadmap now touches it, so ask it in this
interview like any other open question and write the answer over the row (decompose-phase Step 7a's
supersession rule). A loop cannot ask it later. A ``deferred to feature`` row is neither of those and
is not swept: its question is carried by a feature in the build order, so this sweep already meets it
in that feature's own `open questions` field.

**Do not sweep `## Expected Gray Areas`.** Those were deliberately left to `/speckit-plan` (decompose-phase
Step 7b) — they failed **test 1**, meaning the code, config or an existing convention already answers them and
the plan step resolves them better with the code in front of them. Step 10's prompt is what tells the run how to handle
them unattended; re-asking them here is the exact waste decompose-phase Step 7 exists to prevent.

**No section but the target's is covered by this loop** — decomposed or not, and for two different
reasons. A `NOT YET DECOMPOSED` section has no build order to run, and decomposing it is a Phase 2
run this skill never marches into on its own (rule 10). A decomposed sibling is excluded by Step 10's
scope rule instead. Either way, name every uncovered section explicitly, so the user does not read
"loop until done" as "loop until the whole product exists".

**2. Interview them closed, one at a time, in build order** — earliest-blocking question first, so an
answer that reshapes later questions arrives before them. For each: quote the question, cite where
the source leaves it unresolved (the field already carries that citation), and wait for the answer.
Never batch them into one wall of questions, and never answer one yourself.

If the user replies "you decide": ask once for the single constraint that actually governs the
choice, then record the resulting choice as the answer, noting it was delegated. Never leave a
question effectively unanswered while tagging it `answered`.

If the user abandons the interview or defers a question, **option B is off the table.** Say so, and
fall back to option A at the first still-open question. Never emit a loop prompt over a roadmap with
a known gap.

**3. Write each answer back, everywhere its carrier lives.** Which writes those are depends on what
carries the question (decompose-phase Step 8), and the carriers do not take the same set.

**Feature-carried — two writes.** Retag that feature's `open questions` line `status: answered` and
write the answer inline; do the same on that question's `## Open Questions` entry. Answered entries
are never deleted. Then re-evaluate that feature's **needs pre-written context.md** — it stays `yes`
if any implicit dimension is still present, and flips to `no` only when the open question was its
sole cause.

**`cross-cutting` — two writes, and neither is a feature's field.** The carrier is the entry's own
`affects:` line, so there is no `open questions` line to retag and you must not create one.

- Retag the `## Open Questions` entry `status: answered` and write the answer inline. **Leave
  `affects:` in place** — it records what the answer reached, and point 4 reads it to know where to
  look for propagation.
- Promote that theme's `not decided` row in `## Cross-Cutting Decisions` to the real decision, with
  one line of rationale. This is a state change, not a third copy: the roll-up keeps the answered
  question as the record of where the decision came from, and the row is the standing rule the build
  obeys — Step 6's constitution, Step 10's prompts and the `CLAUDE.md` bridge all point at the
  ledger and never at the roll-up. An answer that lands only in `## Open Questions` was collected and
  then dropped on the floor; a row still reading `not decided` beside an answered question tells the
  build to re-decide what the user just settled.
- Touch no feature's **needs pre-written context.md**. A cross-cutting question never set that flag —
  it is computed from the feature's own dimensions and its own field — so answering one cannot
  clear it, and flipping it here would claim a prediction went away that was never made.

**A marked-open boundary-contract item is written back where it lives** — in `docs/ROADMAP-INDEX.md`'s
contract for that edge, the answer replacing the question while keeping the question text as the
record of what was decided and why. It has no roll-up entry; the contract is its only home.

**Stay inside the question.** An answer never re-opens scope-units, sizing, or task estimates — those
are Phase 2's, and no answer makes them this step's to edit. It can legitimately reach two other
things: an edge between features that already exist, and the coverage table. **Both route through
point 4's categories 4 and 5, and only there** — never decide either here, or one trigger gets two
answers. Never quietly patch a decomposition inside this step.

**4. Re-read from disk, and check what the answers set off.** When the last answer is written, read
every swept roadmap file again, top to bottom, from disk — not from your memory of the interview. Do
not report "no gaps" on the strength of having asked the questions; report it on the strength of
having re-read the files.

The re-read does two things at once. First, the obvious one: confirm no `status: open` survives
anywhere, in either place. If one turns up — the usual cause is a roll-up and a feature field that
were out of sync — close it and start the pass over.

Second, and this is what the pass is really for: **an answer is not inert.** It can create work
somewhere else in the roadmap that nobody wrote down, and the loop will not notice. Test each answer
just given against this fixed list, in the other features, not only in the one that carried the
question:

1. **It adds a dimension elsewhere.** "Payments retry automatically" gives the orders feature
   idempotency/dedup that was never flagged on it.
2. **It creates a question elsewhere.** "Soft delete, always" forces "do reports count
   soft-deleted rows?" onto a feature that had no open question at all.
3. **It contradicts an earlier answer** — including a `## Cross-Cutting Decisions` entry, or an
   `N/A because <reason>` whose reason the answer just invalidated.
4. **It adds or moves an edge between features that already exist.** "Every write is audited" makes
   the orders feature depend on the audit-log feature already in this roadmap, listed after it because
   nothing needed it first. Coverage does not change; the order does.
5. **It requires a capability no feature provides.** "Auth through an external IdP" needs config and
   secrets handling no feature's objective or scope-units deliver. `uncovered: none` is now false.

Report all five in the final message, one line each, `none` included: a category you do not report was
not tested.

**Categories 4 and 5 arrive looking identical** — both read as *"something has to exist before X"*.
Tell them apart on the **coverage table**, never on the dependency graph. Name the capability the
answer requires, then look for its owner:

- A feature in this roadmap delivers it (its objective or `scope-units covered` say so), or a row
  already reads `covered by reference to …`, `deferred to …`, or `pre-existing` → **4**.
- Nothing delivers it and no row claims it → **5**.

The self-check: **a 4 never edits the coverage table.** If the repair needs a new row, a changed
disposition, or a new feature, it is a 5 — and a 5 is not yours to repair.

**Route categories 1–3 as questions.** Each becomes a new question, asked the same way, written back
the same way, and then the whole pass runs again, because the new answers propagate too.

**Route category 4 as a bounded repair, not a question.** Rule 4's no-forward-dependencies makes the
fix forced, so there is nothing genuine to put to the user; applying an invariant is not deciding an
ambiguity. Establish the movable window first: list `specs/`. **Every name with a directory
on disk is frozen in place** — decompose-phase freezes names and relative order at directory
existence, not at PASS, so a FAIL or a half-written spec freezes its feature too. The rest of the
build-order file is movable (*"Its order may change only among not-yet-started features"* — decompose-phase.md, "When to re-run, and what is frozen"). Then:

- **The edge already points backwards** — the provider is listed earlier. Nothing moves. Write the
  dependent's `depends on` field and touch no other file.
- **Otherwise move the provider**, not the dependents, to the latest position still before every
  feature that depends on it and still after everything it depends on. Use this move whenever that
  position exists: moving one feature earlier leaves every other position intact. The next bullet
  moves the dependent later only when this position does not exist, because moving a dependent carries
  its own dependents with it and can cross an increment boundary the user never moved.
- **When that position does not exist** (the provider is frozen, would cross a frozen feature, or
  something it depends on sits after the dependent) **and the dependent has no `specs/<name>/`
  directory**, move the dependent later instead, to the earliest position still after the provider and after everything else it
  depends on, by the same writes. Decompose-phase lets any feature not yet started move. A feature that
  depends on the moved one and would now come before it moves after it the same way; if one of those
  is frozen, this case is the stop below.
- **Stop only when the dependent itself is frozen** (it has a `specs/<name>/` directory, so neither
  move is legal), when a feature the dependent's move carries with it is frozen, or when the provider
  is not in this roadmap at all. Report the edge and what it
  collides with: something already built, or already delegated elsewhere, now needs something planned
  after it. No reordering fixes that, and renaming around it is forbidden; how the edge is resolved is
  the owner's decision. Option B is off the table — and so is option A:
  the recorded order still carries the dependency this pass just proved it cannot legally satisfy,
  so follow **What follows either re-run exit** below.

A legal move writes exactly four things: the `depends on` field, the roadmap's execution-order block
(keep its increment markers where they are: a feature moved across one now belongs to the other
increment, and the report names it and the increment it moved to), the `.txt` (names only, one per line), and each moved feature's `### ` entry (the provider's, or the
dependent's and every feature its move carries), moved to the same place among the entries, so the `.txt` keeps the order of the `### ` entries (decompose-phase.md,
"When to re-run, and what is frozen"). Editing anything else means you misread the case. Then run the pass again — the re-read is what proves rule 4 still holds
everywhere after the move.

**Route category 5 as a stop.** Never invent the missing feature here; decompose-phase Step 7c
refuses the same move for the same reason. Keep the answer (point 3's writes already landed it) and
append one clause to its `## Open Questions` entry naming the capability that has no owner. Then take
option B off the table and follow **What follows either re-run exit** below. The answer is not lost:
that answered entry is what the re-run reads instead of putting the same question to the user twice.

**What follows either re-run exit.** Three paths reach here: a category-5 stop, a category-4
collision no legal move repairs, and the same collision met after a conversion to several sections (index-phase.md,
"Afterwards": a forward dependency the old build order carried, whose dependent, or a feature its move would carry, is already started). Hand over no prompt — not option B, and not option A: the target
came out of a decomposition you have just proved wrong, and a re-run may reorder any feature that has
no `specs/<name>/` directory yet, which the target by definition has not. Answers already
written back stay on disk; they are correct and the re-run extends around them. On the conversion path
no question was asked and no answer written: what is proved wrong is the build order the conversion carried
over, and the converted section is what stays on disk. Say explicitly that
the `## Status` block written in Step 5 and the seed written in Step 6 describe the pre-answer decomposition
and must not be acted on until the remedy below is done and this seed runs again from Step 1 — Step 1's
evidence test is what makes that second run safe.

Make it durable before stopping — a warning that lives only in chat dies with the session (Step 5).
Rewrite the `**Handoff**` line of the `## Status` block to its `superseded` state, naming the cause and
the remedy: for a category-5 gap, `re-run Phase 2 for <ROADMAP-PATH>, then re-run this skill's seed`; for a category-4
collision, `the owner decides how the edge is resolved, then re-run this skill's seed` — no re-run moves a started
feature, so a Phase 2 re-run alone cannot repair it. Then stop.

**Cap it at three passes.** If a third pass still produces a new question or a category-4 move, stop
and say so plainly: a set of answers that keeps generating more work is evidence the scope is not
settled, and that is information the user needs — not something to grind out.

Write down what the capped pass found before falling back — dropping it is rule 1's silent default
with extra steps. Each question the last pass turned up and did not ask takes point 3's
feature-carried shape, minus the answer: the carrying feature's `open questions` field,
`status: open`, plus its matching `## Open Questions` entry — and set that feature's
`needs pre-written context.md` to `yes`, which is what that field then derives to. A category-4 edge
left unapplied is written the same way, as a question on the dependent feature naming the provider
and what the move collided with. A question no feature carries takes point 3's `cross-cutting` shape
instead — the roll-up entry with its `affects:` line **and** its `not decided` row, since the row is
the half Step 6's Blockers source 3 reads. This does not restart the pass: the cap has already taken
option B off the table, and option A is the path that tolerates a recorded open question.

Option B is off the table in that case; fall back to option A and report where it kept branching —
through point 5, whose re-run of Steps 2-6 is what promotes any of these that reaches the target into
the seed's blocker, so Step 10's blocker branch reports the question instead of handing
over a command. An uncapped fixpoint is how a check designed to protect an unattended run becomes an
unattended run of its own.

**5. Recompute the seed if anything moved.** Closing a question can discharge a question-only feature
(Step 2's exception), which changes the target and the remaining order — and it clears the Step 6
blocker. If any question was closed or any feature moved, re-run Steps 2–6 before emitting
the prompt, so the `## Status` block and the seed cannot contradict the prompt you are about to
hand over. Re-running Step 6 re-reads the ledger: a `not decided` row point 3 failed to promote will
re-block here, which is the check working, not a new problem. **A blocker surviving this re-run takes
option B off the table** — emit no loop prompt, name the question and the file its entry lives in,
and fall back to option A's blocker branch (Step 10).

**A re-run that leaves Step 6 waiting for the person hands over no prompt at all.** When the re-run stops at
Step 6 item 2a or 2c (`pending — gate not confirmed`, or `pending — waiting for your commit: <the paths>`, as it does
when it rewrote the constitution's region or found a roadmap file owed), Step 10 does not run while it waits:
emit no option A, B or C prompt, not even one marked to be pasted after the commit, because a run pasted before the
commit starts from commits that lack what the commit adds. Say what the person does (the paths and the message item 2c
printed, or the gate to confirm). When the person says in this same session that the commit is made, item 2c goes on
(it runs `speckit-seed.py owed` again) and Step 10 follows once Step 6 is done; otherwise running this skill's seed
again afterwards completes Step 6 and hands over the prompt then (`references/seed-phase.md`, Step 7).

**If that re-run reaches Step 4's "nothing to seed", there is no loop to hand over.** Discharging the
last unbuilt feature finishes the backlog. Say so plainly: the questions just closed are written into
the roadmap, Step 5's `## Status` block is current, and no prompt follows — Step 6 is skipped along
with Step 10, because a pointer to nothing and a loop prompt with an empty `<target>` are the
same error in two files. Do not fall back to option A either; it has no target for the same reason.

## Step 10 — Hand over the prompt, warn about the session, stop

Give the prompt **verbatim, in one copy-paste block** — Spec Kit is entered by the user
pasting it, so a paraphrase is a broken handoff. Resolve the placeholders exactly as the
table below prescribes — Step 6's table defines only five of the nine, and one of the nine must
not be resolved at all. Write the prose in the confirmed output language, but keep trigger phrases,
feature names and file paths exactly as they are on disk.

**Placeholders — resolve eight, leave the ninth exactly as written.** Capitalised run-time words in
the templates (`DATE`, `FEATURE`, `ACCOUNT-FILE`) are not placeholders: the run fills them, and they
stay as written. The two templates use one kind
of placeholder they do not share, and mixing them up is the one way to emit a prompt that looks right
and cannot work:

| Placeholder | Emit as | Value |
|---|---|---|
| `<target>` | substituted | Step 4's target feature name |
| `<ROADMAP-PATH>` | substituted | Step 6's table |
| `<STATUS-PATH>` | substituted | Step 6's table |
| `<BUILD-ORDER-TXT>` | substituted | Step 6's table |
| `<ROADMAP-SKILL-DIR>` | substituted | Step 6's table — where this skill lives on the builder's disk, for the brief, seed and status scripts |
| `<DISCHARGED-LIST>` | substituted | resolved below; `none` when there are none |
| `<SUBAGENT-DISPOSITION>` | substituted | the loop file's paragraph for Step 8's answer — option B only |
| `<PROJECT-ROOT>` | substituted | Step 6's table — the project root's absolute path |
| `<current-feature>` | **literal — type the angle brackets** | nothing. It is the loop run's own per-iteration variable, defined inside the prompt itself |

`<current-feature>` is the only placeholder that survives into the pasted text, and it survives on
purpose. Substituting it — with `<target>` or anything else — pins every iteration to one feature:
the run re-specifies feature one forever and gates every later feature on feature one's
`verification.md`. The loop then never terminates and nothing past the first feature is ever built.
If a placeholder is not in this table, do not invent a value: stop and say which one.

Spec Kit's fresh-start trigger is `/speckit-specify`; the prompts below carry it, with the feature's
directory, in their own words. A prompt that names a trigger Spec Kit does not answer to is inert.

**Option A — one feature:**

```
Build the feature `<target>` with GitHub Spec Kit. First do the one-time setup of section 2a of
<ROADMAP-SKILL-DIR>/references/speckit-cycle.md, which starts with
`python3 <ROADMAP-SKILL-DIR>/scripts/speckit-seed.py preflight --root <PROJECT-ROOT> --fix-gitignore` and goes on to
the gate I confirm, the constitution, the commit I make and a second preflight; stop if a step refuses.
Work in `specs/<target>/` — that exact directory name — with SPECIFY_FEATURE_DIRECTORY=specs/<target> in
every shell command, and follow <ROADMAP-SKILL-DIR>/references/speckit-cycle.md: /speckit-specify with the
description printed by `python3 <ROADMAP-SKILL-DIR>/scripts/feature-brief.py <target> --for specify`, then,
with the human present, /speckit-clarify while questions remain, /speckit-plan with its `--for plan` output,
/speckit-tasks and /speckit-implement. The `## Cross-Cutting Decisions` of <STATUS-PATH> are settled and are
in the project's constitution: do not re-decide what they answer. Tests are required for every acceptance
scenario. Do not open <ROADMAP-PATH> whole; if the script cannot run, read only its `### <target>` entry and
the lines naming <target>.
```

The directory-name clause is not redundant with Step 6. This prompt is pasted into a **fresh**
session, and the seed's pointer names the feature but not its directory: this prompt is the only place
the exact name reaches a fresh start. One drifted directory name makes verified work look unbuilt to the
next seed.

**When Step 4 found the target partly built** (`speckit-gate.py status` says so), add to the prompt that
`specs/<target>/` already exists: the builder reads its artifacts and its report first, fixes what the report
refuses, and does not start over.

*Unless Step 6 recorded a blocker.* Then give no command at all: report the question that has to be
answered first, so the user is not handed a command that would start a feature that cannot start
cleanly.

The brief prints `## Cross-Cutting Decisions` itself, so no separate pointer to it is needed — and on
a **legacy roadmap generated before Step 7 existed** it prints that the block is missing, which is
true. That is the only way the block is absent, since decompose-phase's sanity check forces it to exist (all-`N/A` at
minimum) and Phase 1 pre-creates the heading in multi-section mode. Check the file before omitting;
do not reason your way into this branch. The brief is what makes decompose-phase Step 7a reach
the build, and a prompt that sends the builder to the roadmap file instead hands it the whole backlog
to carry on every turn to use one entry of it.

**Option B — one roadmap in one loop.** *(The one template is in [loop.md](loop.md) — see
"Where the templates are" below.)*

**When Step 8's answer was that the session can spawn sub-agents, write their definitions first:**

```
python3 <this-skill-dir>/scripts/write-agents.py --root <project-root>
```

It writes `.claude/agents/roadmap-builder-a.md`, `roadmap-builder.md` and `roadmap-verifier.md` —
the agent types the loop's coordinator dispatches — each with `model: inherit`, an effort of its own
(`medium` in all three) and the context budget in its body. Claude Code
reads a sub-agent's effort only from that frontmatter; a prompt cannot set it, so the loop has no equivalent of
option C's optional `"retry"` level. It never overwrites a
file that differs from its template (files an earlier version wrote keep the effort they have). Tell the user it wrote them, and four things beside the
prompt: that for features that keep being refused they can raise `effort:` in an agent's file themselves (tier A has a builder file of its
own) and start a new session, which is when it is read; that the loop's own session only coordinates, so `/effort medium` before pasting is enough
for it; that a `CLAUDE_CODE_EFFORT_LEVEL` set in their environment overrides these efforts; and that
the model stays theirs to choose — a cheaper one shrinks everything but cache reads, which on the
current price list cost the same on Opus 5.5 and Sonnet 5.5 and were most of a measured build's cost.
Harnesses that do not read `.claude/agents/` ignore the files; the loop then dispatches general
sub-agents. Tell the user first that `/loop` must be the literal first
thing in the message — it is their CLI's own loop command (Claude Code, Cursor, OpenCode all have
one), and it is already baked into the front of the template, so it must be pasted as-is, not
retyped after a greeting. This skill never runs that loop itself; it only writes the prompt.

**Scope rule — one loop, one roadmap, in both modes.** `<ROADMAP-PATH>` and `<BUILD-ORDER-TXT>` are
single files: Step 6's table resolves them to the target section's pair, and that is exactly right.
Never widen this to every decomposed section, and never emit a list of pairs — there is one template
because there is one roadmap per loop.

The reason is structural, not tidiness. Inside one roadmap every dependency points backwards to a
feature in the same file (rule 4), so the whole order is knowable when the prompt is written. Across
roadmaps it is not: cross-section needs are boundary contracts whose producer names are *"provisional
until that section is decomposed"* (index-phase Step 4), decomposition is lazy by design, and a
section decomposed early is the one most likely to be built against names that have since moved. A
loop crossing that seam builds the next section against a plan the previous section's shipping has
already invalidated, with no one present to notice — and the loop's only evidence, a per-feature
PASS, cannot detect it. The seam is where the user re-seeds: this procedure re-runs from Step 1,
Step 3 recounts what is really done, and the next section gets its own loop over a roadmap that can
be corrected first.

Say all of this in the same breath as the prompt: which roadmap the loop builds, which sections it
does not, and that the next one is one re-seed away.

Say, too, what the loop does with each finished feature: when a separate verifier passed it, it fast-forwards the main branch of this
clone to it after the completion gate says done on its branch, and never pushes; a feature verified by the loop's own conversation,
one it could not merge, or one it could not finish stays on its branch for the user, who merges only one the completion gate says is
done there.

**Where the templates are.** The one `/loop` template lives in [loop.md](loop.md), so a run loads it only
when it emits it. Read it, emit its block verbatim, and read it under no other option. What follows here
applies to it.

Five clauses in the template are load-bearing and easy to "tidy" into breakage. The
`<current-feature>` resume rule replaces a literal `Start at <target>`, because `/loop` re-reads the
whole prompt every iteration and a fixed start restarts at the same feature forever. The stop
condition says *"or is on the discharged list"* because a question-only feature can never earn a PASS
— without that clause the run either spins on it or fabricates a verdict.

**The two-strikes rule is the loop's only termination guarantee**, and it is easy to read as
pessimism and cut. The template forbids starting the next feature before this one has a verified
PASS, and stops only when every name has one; a feature that cannot pass therefore satisfies neither
condition and the loop re-enters it for as long as it is allowed to run. Nothing else in the prompt
bounds that.

**The failing-test clause is the one place where "never stop to ask" would be actively harmful.** Spec Kit
halts and asks when something looks wrong; telling an unattended run never to stop, without saying what to do
instead, leaves rewriting the test as the available improvisation — and the loop's whole notion of *done* is
the verdict that test feeds. Every other disposition in that list can be audited afterwards from the
artifacts on disk. This one cannot, because it destroys the artifact that would have shown it.

And the scope sentence
matters most in multi-section mode, where `<STATUS-PATH>` **is** `docs/ROADMAP-INDEX.md`, the file
listing every other roadmap: without it a diligent run finds the rest of the backlog and keeps going.
In single-section mode that clause is vacuously true and costs one line — keep it rather than
emitting a conditional template.

What the unattended run does at each human stop of Spec Kit is not restated here: the template disposes of
every stop by its key in the stop table of [speckit-cycle.md](speckit-cycle.md) (`specify-markers`,
`specify-checklist`, `clarify`, `plan-constitution`, `implement-checklist`, `analyze-remediation`, `hooks`,
`constitution-command`), so this file and the pipeline's prompts cannot drift apart. A decision only the user
could make ends that feature with its question; it is never defaulted.

**Resolve `<DISCHARGED-LIST>` before emitting, or the loop cannot terminate.** Phase 2 may formalize
a blocking open question as its own feature (decompose-phase Step 3). It is a normal feature name in
`<BUILD-ORDER-TXT>`, but it *"produces no code, so it can never earn a PASS `verification.md`"* — it is
discharged by its question reading `status: answered`, which is exactly what Step 9 just did to every
question. Left unnamed, the prompt orders the run to wait for a PASS that can never exist: it either
spins on that feature or fabricates a verdict to get past it. Walk `<BUILD-ORDER-TXT>` against Step
2's question-only test. `<BUILD-ORDER-TXT>` supplies the **name set**: **one** file, as Step 6's table
resolved it, from `<target>` to its end. It carries names only — no comments, no markers
(decompose-phase Step 8) — so look each name up in `<ROADMAP-PATH>` and keep the ones whose entry
carries Step 2's `discharge:` line; write `none` when there are none. It is singular in both modes
because the loop is (scope rule above). Names before `<target>` are behind the run, and names from
another section's `.txt` are not in this file and the run never reaches them — listing either only
sends the run looking for a feature it has no order for.

Point at the paths; never paste the roadmap's contents into the prompt — the files are on disk and
the run will read them, and an inlined copy goes stale the moment anything is edited. The sections
this loop does not cover are named in the surrounding message, never inside the prompt: the prompt is
an instruction to one run over one roadmap, and a list of roadmaps it must not touch is an invitation
to touch them. If the user's tool has no `/loop`, the body still works as a plain instruction — say
so, and say the run will then need supervising.

**Say where the loop's own decisions will be waiting.** Each gray area the cross-cutting ledger has
not already settled gets the run's default, recorded with its rationale in that feature's
`specs/<name>/spec.md`, under its `## Assumptions` section as `Auto-decided: <choice> (answered by <file>)`
— one spec per feature the loop builds. Tell the user, in the surrounding message, that reading those sections once
the loop ends is the next step this handoff expects and not extra work option B created: they are
where every call made on the user's behalf comes back, each with the reason it was made. Say it out
here only — the prompt already carries the instruction that writes them, and reviewing them is the
user's job after the run, not an instruction the run can act on.

**Option C — the pipeline.** Two things happen here before the prompt, because the prompt cannot do
them for an unattended run:

1. Write the config, then ask the one question that is the user's:

   ```
   python3 <this-skill-dir>/scripts/plan-pipeline.py --root <project-root> --init
   ```

   It writes `docs/process/pipeline.json` with a guessed gate command and `"confirmed": false`.
   When the file already exists (the seed's Step 6 item 2a wrote it, and the person confirmed its gate), `--init` exits 1 and
   writes nothing: read that file instead, and ask the four things below about it (its gate is confirmed already: show it, and
   change it only on the user's word). A gate changed after the constitution was written makes it stale (`constitution-stale`):
   plan-pipeline refuses until `speckit-seed.py constitution` is run again and the constitution committed.
   Show the user the guess and ask four things, in this order:
   - **The command every feature must pass before it merges** (`"gate"`) — typecheck, lint and the
     whole suite, unless the project runs its whole suite only at a batch barrier, in which case this
     is the project's own per-feature gate (its affected tests). Read the project's own rules
     (`CLAUDE.md`, its test conventions) before asking, and ask about what they already say rather
     than proposing the whole suite over it: a real run confirmed a 13-minute whole-suite command as
     the per-feature gate of a project whose own rules keep it for the barrier.
   - **The barrier, if the project has one** (`"barrierGate"`, and `"barrierEvery"`: how many merges
     between barriers, `0` for once at the end). The pipeline runs it on the merged main branch, and a
     red barrier stops every later merge. Leave it `null` when every feature already passes the whole
     suite. Each green barrier records the commit it proved (inside the git directory, never in a
     commit); if a run stops inside its barrier, the next one runs that barrier first, before it
     builds anything, instead of building on a main branch nobody proved. With no barrier ever
     recorded the state is unknown and nothing is forced: run the barrier once by hand on a main
     branch you trust and record it with `python3 <this-skill-dir>/scripts/record-barrier.py --root
     <project-root> --sha <commit>`.
   - **The model** (`"model"`), for every agent the pipeline starts. `plan-pipeline.py` refuses a launch until it
     is chosen: a model name, or `"session"` when the user wants every agent to run on the model of the session that
     launches the Workflow — then say which one that is: a real run went out on a model nobody chose.
     **A model per role** (`"models"`, optional): `{"build": "<model>", "verify": "<model>", ...}` over
     the roles `build`, `prove`, `verify`, `review`, `merge`, `record`, `triage` and `barrier` — `build`
     here where `"effort"` says `implement`; a role it does not name uses `"model"`. A `"models"` that
     names all eight roles is a choice on its own for one section's pipeline; one that names fewer, and
     manager mode always, also needs `"model"`. The repairer is a
     builder, the triage checker a verifier, the triage merger a merger. It covers the agents of one
     section's pipeline only: manager mode's decomposer and classifier take
     `manager.decomposeModel` or `"model"`, its planner and final recorder `"model"`. The roles do not need the same care: `prove`, `merge`, `record` and `barrier` only
     run a command and report, while `build` and `verify` decide. Which split costs less without costing
     quality is not established (the one comparison there is, below, cannot separate the model) — say that,
     and offer `measure-agents.py` to compare. `plan-pipeline.py`
     refuses a role it does not know instead of ignoring it.
     **A cheaper model is cheaper only if it does not cost attempts**, because every attempt pays the gate
     and a fresh context; that follows from how an attempt is priced, not from the comparison. The one
     comparison measured, on a real project, ran the pipeline with `claude-haiku-5-5` in every role
     (9 features integrated, 3.2 agent-hours each) and then, after its owner patched a local copy of the skill,
     with `claude-sonnet-5-5` for `build`, `verify` and `review` and Haiku for the rest (13 integrated, 0.65
     each, the run still going when measured; 1.4 if the three features the first runs left unfinished are
     charged to the second). Of the 2.6 hours saved per feature, 1.9 (72%) were in `prove` and `merge`, which
     wait for the suite and which the builder's model does not touch: the project made its own suite several
     times faster and its merger skipped its gate on a receipt. The other 0.7 changed with the model, the
     verifier's depth, the test rule, the attempt ceilings and the features themselves at once, and the builder
     ending without finishing (8 of 56 attempts, then 1 of 31) is not a model signal either: three of the eight
     were the old test rule working as designed, two waited on a background command and three needed an owner
     decision or a permission. Say that, and say it was one project.
   - **Speed — six levers, each with its price, all the user's to choose:**
     - **Lanes** (`"lanes"`): how many features are proved at once, each in its own git worktree. It
       only helps features that do not depend on each other; a chain gains nothing. Before setting it
       above 1, run `python3 <this-skill-dir>/scripts/bench-gate.py --root <project-root> --lanes 2`:
       it runs the gate twice at once, and a failure means the gate shares something it does not
       isolate per run (a database, a port, a queue, a pool) — then lanes stay at 1 until the project
       fixes that. More load also surfaces flaky tests; say so.
       **What a lane's resources must satisfy, and say it to the user before they set it.** `setup`
       runs once, when a worktree is created, and nothing runs when a feature merges, is held, is
       skipped or the run stops; a feature that does not finish keeps its worktree (and its lane) into
       the next run. So a project that starts something per lane — a Docker stack, a database, a
       dev server — leaks it: on a real project seven idle lane stacks were up among 32 Docker networks, which
       exhausted its network pool and made the barrier's own `make smoke` fail. The contract:
       **`setup` is idempotent** (running it twice in one worktree changes nothing); **the gate owns
       the resources** — it starts what it needs and tears it down before it exits, pass or fail, so
       nothing stays up between gates; and anything a name or port is derived from comes from the
       worktree's own directory, which is unique per feature. The pipeline has no teardown hook, by
       choice: a hook would be one more thing for every project to get right, and the gate already
       runs at every point a lane's resources are needed.
     - **The effort of each role** (`"effort"`: a level, or one per tier, for `"implement"`, `"prove"`, `"verify"`, `"review"`, `"merge"`
       and `"record"`; one level only for `"triage"`, because a barrier covers features of several tiers). By default every role runs at `"medium"` (`"record"` at `"low"`), a builder sent back after a refusal included.
       `"retry"` is an option, off by default (no default names it): `"retry": "high"` raises the **builder**, and only it, from its next attempt on once the prover's step (the gate, or bringing the main branch in, a conflict included), the verifier or the reviewer refused an attempt of that feature in this run. A builder that did not finish, or a role
       stopped by something that is not the work, raises nothing; a relaunched pipeline does not know what an earlier run refused, so its first builder
       runs at its own level; and `"retry"` never lowers a level. An `"effort"` the file already names is used exactly as it is, never
       merged with the defaults: without `"retry"` in it nothing is raised (`"retry"` acts only at a tier where it is above a named `"implement"`; `--check-config` names each tier where it
       cannot), without `"triage"` triage and its checker run at `"high"`, and any other role it leaves out runs at the session's effort.
       After writing or changing `"effort"`, run `plan-pipeline.py --check-config` and tell the user each WARNING. A file that `--init` wrote up to 5.1.0
       names `"xhigh"` for `"implement"`, `"verify"` and `"review"` though nobody chose it: `--check-config` says so, and how to take today's defaults; the change is the user's.
       Which level is right depends on the model and the level together (the same name is not the same effort on two models). Anthropic's page on
       [effort](https://platform.claude.com/docs/en/build-with-claude/effort) says to start Opus 5.6 and Sonnet 5.6 at `medium` and test other levels on your own tasks;
       its [Claude Code page](https://code.claude.com/docs/en/model-config) puts work where verification matters or edge cases are likely at `high`, which is the case for raising
       `"verify"` and `"review"`. Neither gives a figure for an agent that verifies another's work. Where the time goes differs by project: builders were 52% of the cost on one
       (one real project, measured by tokens) and 24% of the agent time on another (another real project,
       where a 24-minute gate made the prover and the merger about 60% of it), so run
       `measure-agents.py` and look before choosing. What a level does to quality and to refused attempts is not
       measured by this skill — say that, and offer to compare with `measure-agents.py` after a few features.
       `"retry"` may be worth switching on when features keep being refused at `medium`; a higher level costs more time and tokens. Anthropic's
       [cost page](https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence), on running failed tasks again at `high` (its own
       measurement, Opus 5.5 on a coding benchmark), says "Most of the small lift is the second attempt": failures of a `high` run tried again at `high` scored about the same, for more money; it gives no figure for a retry at `medium`.
     - **When the full gate runs** (`"gateOrder"`: `"gate-first"`, the default, or `"verify-first"`).
       Gate-first runs the whole gate before the verifier, so a feature the gate refuses never costs a
       verification. Verify-first runs the verifier first and the gate only on a feature it passed, so
       a feature the verifier refuses never costs a gate. Which wins depends on two numbers of the
       project: how long the gate takes beside a verification (`bench-gate.py` times the gate), and how
       often each refuses. On one measured project (gate 24 minutes, a verification 7) 28 of 37
       attempts were refused (26 by the verifier, 2 more by the tier A reviewer) and the gate refused
       11 of 48, so verify-first spends one extra verification on each of those 11 and saves a gate on
       the attempts that are refused; with a gate of a few minutes it loses. Recommend verify-first
       only when the gate is long beside a verification, and say it was measured on one project.
       Its prices: a feature the verifier passed and the gate then refuses leaves a PASS report on its
       branch that the gate did not back (the run's account says so, the prover leaves a short
       `gate-failure.md` for the next builder, and the next verification is a later round scoped by
       the diff); and with several lanes the verifier sees the tree before the prover brings the main branch into it, and
       another lane may have moved that branch meanwhile, so only the gate sees the merged result.
     - **Whether the merge runs the gate again** (`"mergeGate"`: `"rerun"`, the default, or `"receipt"`).
       The merger brings the main branch into the branch by a merge only (nothing when it already holds it; it never rebases or squashes a branch a verifier has judged, because the report names that branch's commits) and runs the whole gate on the exact tree before it fast-forwards
       the main branch; the prover already ran it on the same tree a moment earlier. With `"receipt"`
       the merger skips it when the prover's receipt proves that tree: gate `pass`, the same command as the
       pipeline's gate, a clean tree, the same code hash, and the main branch exactly at the commit the
       prover's tree was built on. On
       one measured project the merges were 9 runs of ~24 minutes, 10% of the time; with several
       lanes `main` often moves between the prover and the merge, and then the receipt does not match
       and the gate runs, so the saving shrinks. The price: a receipt is written by an agent (the
       Status of one real project records a branch whose receipt was written
       by hand), so the second gate was a check on the prover, and what replaces it is the barrier
       **after** the merge, not before it. `plan-pipeline.py` therefore refuses `"receipt"` without a
       `barrierGate` and a `barrierEvery` of at least 1. If the barrier question above was answered
       "none", this lever means adding one — the whole suite, run every few merges — and the saving is
       the merge gates minus those barrier runs. Say all of that, and leave it to the user.
     - **How hard the verifier's sensor pushes** (`"verifier"`: `"sensor"`, a cap of mutants per tier,
       `{"A": n, "B": n, "C": n}` or only the tiers to cap; `"survivor"`, the severity of a mutant that
       survives, `blocker`, `major` or `minor`; and `"rounds"`). The first two are unset by default,
       and then the verifier follows the depth of `references/verifier.md`. On one measured project a
       surviving mutant was named in 12 of the 26 refusals the verifiers themselves returned, and that
       project's own rules record "an unbounded sensor and a new gap each round" as what spent seven
       attempts on one feature. Capping the mutants bounds the first; `"survivor": "minor"` turns a
       survivor into a listed note that does not refuse the feature — which gives up the guarantee
       that every assertion can fail, so say so and leave it to the user.
       `"rounds"` is `"scoped"` (the default) or `"full"`: every verification after the first is scoped
       to the rows the last report did not pass and to what changed since (and to what bringing the main
       branch in brought), as `references/verifier.md` prescribes, so a refusal fixed in one
       round is not followed by a fresh sweep that finds something new elsewhere. A defect noticed
       outside the scope keeps its true severity; only a weakness that is not a defect is minor. The
       price is on the other side: a scoped round trusts the earlier round's verdict on the rows it
       carries forward, so a first round that was loose leaves its loose PASS rows standing. Say so,
       and offer `"full"` to a user who prefers to re-verify everything each time at the cost of the
       loop.
     - **Whether the builder breaks its own code before it hands over** (`"selfMutate"`: `{"A": n, "B": n, "C": n}`, a cap of mutants per tier; off unless set,
       and a tier at 0 or not named breaks nothing). The sensor refuses a feature whose tests do not notice a deliberate break; this moves the discovery to
       the builder, in a scratch copy of the branch and never the real tree, instead of a refused round of build, verify and prove (0.74 agent-hours per round on the
       one project measured, the mean over the 12 rounds whose findings were all weak tests or undeclared test edits; classified by keyword, so a rough figure). What the builder pays was
       measured only on a toy project: a cap of five added 47 seconds (+45%) to a builder that took 104, and its tests already killed 16 of 16 hidden mutants without it, so that
       run could not show a gain. On the real project a builder's test batch took 74 seconds at the 75th percentile and 89 at the 90th (333 calls in the transcripts of that run,
       not reproducible from this repository). The cap is the price and the reason it is a cap: that project's features had 9 to 37 acceptance criteria
       (mean 26), so "a mutant per criterion" would have cost about 26 per feature. Set it near `verifier.sensor` for the same tier. It says nothing when
       `verifier.survivor` is `minor` (a survivor that refuses nothing). It cannot save more than the rounds that were refused only for weak tests: on that project 10 of 17 refusals, across 11 features (2 more also held undeclared test edits, which `test-edit-guard.py` catches, and 5 held something else, such as a real bug).
       Where mutants kept surviving in this project (a threshold's other side, every caller of a shared function, a failure path that must not persist) belongs in
       `"checklist"`, the file every builder checks its diff against, not in the skill. Say it is one project, and measure with `measure-agents.py` before and after.

   Only if the project's own rules mention such a step, also ask what the merged code needs **outside git**
   (`"postMerge"`): a command run once on the main branch after each fast-forward (a feature's, and in manager mode at level `unblock` a barrier repair's), such as a forward-only
   database migration. The merge stays if it fails; the features after it are held, no barrier runs, the
   account says so, and manager mode stops there instead of starting the next section. `plan-pipeline.py` refuses any key of `pipeline.json` that this version does not read, so a
   setting that exists only in a locally patched copy of the skill is named instead of silently ignored.

   **The machine** (`hardware`). Ask, in plain words, whether you may read the computer's processors, memory and load to suggest how many tests run at once, how much memory each kind of run may use and how many features run at a time. On no, their no is the answer: write `"hardware": {"status": "declined"}` into `pipeline.json` the way `confirmed` is written, skip the rest of this step, and say nothing is tuned (every run is uncapped and no worker count is set); a launch refuses while `hardware` is still `null`, which means nobody asked. On yes, run `python3 <this-skill-dir>/scripts/hardware-probe.py read`; on WSL ask for the path of the Windows `.wslconfig` file, or for the values the owner types, or let them skip it, and never search for the file. Then run `python3 <this-skill-dir>/scripts/hardware-probe.py --root <project-root>` and show every proposal marked "not measured": none of them has been measured on this computer and none is chosen for the owner. Offer the worker-count sweep only as a command the OWNER runs in their own terminal (`python3 <this-skill-dir>/scripts/bench-workers.py run --root <project-root> ...`, which refuses anything but a person at a terminal and asks them to type a confirmation), and, before they decide, run `python3 <this-skill-dir>/scripts/bench-workers.py plan --root <project-root> --run-timeout-s <S> --budget-min <M> --cap <SIZE>` with the numbers the owner gives (it runs nothing) and tell them the worst case in minutes it prints. Ask whether a memory limit that stops a correct test run should be read as a problem of the machine and not as a failed feature (the default), or as a failure. Write the owner's confirmed answers into `hardware` of `pipeline.json` the way `confirmed` is written, from their answers and never chosen by the skill, then run `python3 <this-skill-dir>/scripts/hardware-probe.py record --root <project-root>`. When a later check says `asking owed`, ask again: the computer, or the numbers, changed.

   Two guards cost extra calls, and the owner sets both. **No verdict** (`"noVerdict"`: `{"perFeature": n, "consecutive": n}`, 2 and 3 by default — TARGET values, not measurements): a role stopped by something that is not the work (a usage limit, a 429, a kill by signal) has not looked at the code, so up to `perFeature` such stops on one feature spend no attempt, and `consecutive` of them in a row stop the run: the later features are not run and the account says why. The price: a host that keeps failing ends the run early instead of burning each feature's attempts, and past `perFeature` the attempt is spent as an ordinary unfinished build. **The main branch's own gate first** (`"mainGate"`, on unless set to `false`): before the first builder starts, the pipeline runs the confirmed gate once on the main branch when no earlier run proved that commit (`gate-facts.py main-owed`), and builds nothing on a red one. The price: one extra gate run at each launch whose main commit is unproved, and none when it is already proved.

   **Spin stop** (`"spinStop"`, off unless set to `"feature"`; the owner's alone): a feature whose refused attempt is refused the same way as an earlier attempt of the same run ends there, reported blocked with that refusal, instead of spending its remaining attempts. "The same way" is the same set of refusal lines after lower-casing and replacing hashes and line numbers written file.ext:N or line N; a finding about infrastructure (a kill, a timeout, a limit, no reply) never counts. The price: a feature that the next attempt would have passed is stopped for a person to relaunch. Refusals recorded by an earlier run are not compared; a finding that quotes a server error number (a 5xx) is read as infrastructure and never counts. The signature also drops any finding in which a number from 500 to 599 stands as a word of its own (a line number written file.ext:N or line N is replaced first, so it is kept; one written any other way, such as Makefile:512 or T.cs(512,7), is neither replaced nor kept), or that holds any of: infrastructure, no result, returned nothing, did not finish, or the gate failed, killed, signal 9 or 15, exit or code 124, 129, 130, 137 or 143, timeout or timed out, rate or usage limit, 429, could not decide or could not run, cap-unenforceable, lock-timeout (even inside a word, for no result), and folds any word of 7 to 64 hexadecimal characters that holds a digit as a hash; it also collapses runs of whitespace, and compares nothing else of the text. A gate that could not decide (speckit-gate exit 2) is read as a refusal and can count. How often a feature is stopped that way is not measured.

   **Lessons from earlier features** (`"lessons"`, off unless set to `true`; the owner's alone): with it on, the findings a verifier or a reviewer refused in an earlier attempt of a feature that then merged are handed to the run's RECORD agent, which writes lessons with `lessons.py record` into `docs/process/lessons.json` and `docs/LESSONS.md` on the main branch, and a lesson two distinct features confirmed is printed in every later feature's brief and plan slice ([lessons.md](lessons.md)). The price: one more step for the RECORD agent and up to five bullets (about 2,000 bytes with its heading) in every later brief and plan slice, which a builder pays for on every turn after it reads them; whether a lesson saves an attempt is not measured. Off, nothing is recorded; a store already committed on the main branch is still printed.

   **Walking a page in the browser** (`"walk"`, off unless set; the owner's alone): `{"start": "<command; {port} becomes a free port>", "ready": "<path that answers 200 when the app is up>", "features": ["<name>", ...]}`. Offer it only when a feature has a page a person looks at, and list only such features: a feature with no screen is left out by the owner, never by an agent. The verifier of a listed feature starts the app on a free port, walks each acceptance scenario of its `spec.md` in a browser tool, keeps one screenshot per scenario in the git directory's `sdr/walk/<feature>/` and stops the app by its process id ([browser-walk.md](browser-walk.md)); the completion gate refuses a listed feature whose report has no `**Walked**` line (`walk-missing`), reading the list from the main branch's committed copy. The price: the session needs a browser tool the verifier can reach (a browser MCP server; one it cannot reach fails the feature, never skips it), and every verification round of a listed feature starts the app and drives the browser once per scenario; how long that takes on a real project is not measured. `plan-pipeline.py --check-config --roadmap <file>` warns about a listed name that is not a feature of that roadmap.

   **What the gate must have run** (`"gateExpect"`, optional, the owner's alone). Declare it only when the owner wants a green that ran fewer tests, or skipped more, than the last proved run to be noticed: `{"format": "unittest"}`, `"node-test"` or `"pytest"` (a built-in way of counting the gate's log), or `{"ran": "<regex with one capture group>", "skipped": "<the same>"}` for another runner. It is read from the main branch's committed copy, like the gate; left out (`null`), `plan-pipeline.py` prints `"gateExpect": null` and `--check-config` warns that the counts are not compared; declared, it prints the object and refuses one that does not validate, or that differs between the working tree and the main branch.

   **Accepting an intermittent red** (`"intermittentAccepted"`, never offered at setup; the owner's alone): when `gate-run.py` refuses a branch `intermittent-red` (a red of that branch passed when the gate ran again on its commit), the owner may, after looking at the test, list that red commit's full sha here, in the main branch's committed copy; a feature branch that writes it is refused by `config-guard.py`. Leave it out until then.
   Write their answers and `"confirmed": true` into the file. If `plan-pipeline.py` then refuses
   with features the gate "cannot decide" — a report the gate refuses, or a pending feature a
   finished one depends on — read each report with the user and write their word into
   `"featureStatus"` (`"done"` or `"build"`), never into the report; manager-mode.md, "Features the
   gate cannot decide", says why.
   Never confirm it yourself: `plan-pipeline.py` refuses an unconfirmed config because every PASS the
   pipeline records is that command's verdict. A gate may take longer than one command's 10 minutes:
   the pipeline runs every gate detached and waits for it, so that is not a reason to pick a shorter
   one. Then ask, in the conversation's language and through the selector, how long one feature's gate may take before speeding it up deserves a feature of its own: a number of seconds, theirs, never a default. Then offer, once, to time it with
`python3 <this-skill-dir>/scripts/bench-gate.py --root <project-root> --runs 2 --timeout-s <TIMEOUT-S> --cap <SIZE> --threshold-s <T> --json`
(it runs the confirmed gate as written and, when it is `a && b && c`, with its parts at once, alternating the order, recording the machine's load and refusing to compare a run that failed; the script changes nothing), or let them state a figure instead: a stated figure is UNMEASURED and says so. Then run
`python3 <this-skill-dir>/scripts/gate-facts.py speed --seconds <S> --source <measured|stated> [--noisy-runs <N>] --threshold-s <T> --name <section-slug>-gate-speed`
(S is the `serialMedianS` of the timing or the figure they typed, N is that timing's `noisyRuns` and goes with a measured figure only, T is their number) and read its verdict. On `refused`, the timing was taken on a loaded machine: offer to measure again later, or to use a figure they state. When the timing's own verdict is `unmeasured` and its reason begins `noisy: no verdict`, the machine was loaded while it ran: state no speed, ask them to run the timing again on a quiet machine, or to give a figure of their own (UNMEASURED). On `ok`, say nothing more. On `no-threshold`, they have not said how long is too long: ask again once. On `order-first`, offer through the selector to insert the entry it printed FIRST in the build order, and say that the entry carries an open question only they can answer (which form fits their suite) and, when the project declared `gateExpect`, that the count check of the gate stops the entry from "speeding up" the suite by removing tests; when it declared none, say plainly that nothing counts the tests, so the entry's promise not to remove any rests on the reviewer alone. Insert it only on their yes, and run the roadmap check on the result. By default the gate runs twice per feature
   (the prover and the merger), so its duration is paid on every feature; the script changes nothing —
   adopting a faster form is theirs. **No lever above shortens the gate itself**, and when the gate is
   long beside a verification that is where the time is: on the one project measured (a 24-minute gate)
   `prove` and `merge` were about 60% of the agent time, and after the project made its own suite parallel (one
   database per worker, the tests that measure real time kept serial) the prover's median fell from 23.8
   to 4.5 minutes and 56% of the time saved per feature was in the prover (another 17% in the merger, which is
   the `mergeGate` lever above). That work is the project's, not the
   pipeline's, and which form fits is theirs to find; say it once when `bench-gate.py` shows a long gate,
   and do not promise the same figure to a project that has not measured its own.
2. If the session can spawn sub-agents at all, nothing else is needed; the pipeline sets each role's
   effort itself (`effort` in `pipeline.json`, per role and tier) and does not use the agent files.

Then hand over this prompt, placeholders resolved from the table above:

<!-- protected: option-c-prompt -->
```
Run the roadmap pipeline for <ROADMAP-PATH>. First run
`python3 <ROADMAP-SKILL-DIR>/scripts/plan-pipeline.py --root <PROJECT-ROOT> --roadmap <ROADMAP-PATH>`
and read only the one line it prints to stderr; if it exits non-zero, report that line and stop.
Otherwise launch the Workflow tool with the absolute scriptPath that line names and the JSON the
command printed as args. I am asking you to
run this workflow. Do not arm a monitor on its events and do not comment on them while it runs — each
notification you answer re-reads this whole conversation. When it returns, report its lines, and
for every blocked feature name the issue it was blocked on.
This request is for the session that launches the workflow. Every agent the workflow starts —
builder, prover, verifier, reviewer, merger, barrier, recorder — has already been launched by it:
it does the role task it was given, and never runs plan-pipeline.py or looks for a Workflow tool.
```

**Why the prompt ends with that paragraph.** The Workflow harness relays the request that launched a
run to every agent it starts, as the user's own voice, winning over the task the script computed. On
the first real run this prompt had no such paragraph, and every prover ran `plan-pipeline.py` and
searched for a Workflow tool instead of proving; the pipeline's own prompts now say the same thing, so
neither side depends on the other.

Say, beside it: the pipeline merges into the main branch locally and pushes only if `pipeline.json`
says `"push": true`; it never merges a feature whose branch changed `docs/process/pipeline.json` (the gate,
`confirmed` and every other key are the person's: the merger runs `config-guard.py` before it merges and reports
such a feature as blocked, with the keys it changed, and it runs `test-edit-guard.py` too: outside manager mode the run's account then names the existing test files the branch changed beyond adding lines (at most five)); blocked features and their last issues land in `docs/roadmap-history.md` through
the Last run line; and `scripts/measure-agents.py` afterwards shows what it cost, by role — the
before/after that tells them whether the levers worked on their project. A run that returns `main gate: red before the first dispatch`
has refused, not failed (`plan-pipeline.py` printing `"proved": false` for `mainGate` and exiting 0 only says the gate is owed and the workflow
runs it first): this is what you can tell the person about the launching session: the returned line itself ends with the rule it must follow (`The owner decides: report this and stop; do not repair the gate, edit docs/process/pipeline.json or relaunch.`), so it reports the refusal to the owner and stops, and does not repair the gate, the tests or the project, edit `pipeline.json` or launch it again on its own. The pasted option C block does not carry that rule; the pipeline's returned line does.

**Then the session warning — every option, every time, unconditionally.** Do not omit it because the
option looked simple or the session felt short. Render it prominently, in the confirmed output
language:

> ⚠️ **Open a new chat session before running this prompt.** Paste it into a fresh session with clean
> context — not this one. This session is full of scope and decomposition reasoning that construction
> does not need; Spec Kit re-derives everything it needs from the paths in this prompt, the
> roadmap files on disk and `.specify/memory/constitution.md`. Building here risks the agent working from remembered conversation instead of the
> written artifacts, and it starts the build with the context budget already spent.

**Optional bridge, offered as text — never written automatically.** Spec Kit reaches `docs/` only if
something points it there, and the seed's pointer names one feature at a time. So offer these lines every time,
and let what is on disk decide only where they go: if the project has a `CLAUDE.md`, offer them to paste into
it; if it has none, name the file their agent auto-loads at project root — `CLAUDE.md` for Claude Code, the
equivalent for whatever tool they use — and hand them the same lines to put there. A missing `CLAUDE.md` changes
the destination, never whether the offer is made. Either way this is output and nothing else: create no file,
edit no file, and leave the paste to them (their file, their call).

```markdown
- `docs/ROADMAP-INDEX.md` `## Status` — current backlog position and the next feature to build.
- Settled decisions live in `.specify/memory/constitution.md` (the roadmap's `## Cross-Cutting Decisions`, carried in by the seed).
- Before specifying a feature, run `python3 <ROADMAP-SKILL-DIR>/scripts/feature-brief.py <feature> --for specify`:
  it prints that feature's roadmap entry, the questions naming it, and the project-wide
  `## Cross-Cutting Decisions` — settled; keep every feature consistent with them. Do not open the
  `docs/ROADMAP*.md` files whole.
```

In single-section mode both blocks are in `docs/ROADMAP.md`; adjust the paths accordingly, and resolve
`<ROADMAP-SKILL-DIR>` from Step 6's table — these lines are pasted as they are, so a placeholder left in
them is a command nobody can run. `<feature>` in them is the one exception: it is the reader's own
variable, filled each time a feature starts, and stays as written. This
bridge is the durable half of the delivery: the seed's pointer names the next feature only, while these
lines make the roadmap reach every feature after it.

**Say what declining costs, so the choice is an informed one.** The constitution carries the settled
decisions, but nothing left in the project points a hand-started session at the roadmap's
`## Cross-Cutting Decisions` block itself or at the brief, so a later feature can begin blind to a decision
already made with the user and re-ask it, answered inconsistently. Under option B the loop prompt carries its
own pointer to that block for as long as that loop runs; a session started by hand afterwards, or instead of
it, carries none. Say this once, as the reason the lines are worth pasting, and then accept whatever they
decide.

Then stop. Do not wait, do not poll `verification.md`, do not check back in — including under option B,
where the loop is the user's CLI running Spec Kit, not this skill continuing. If asked to
seed again later, this procedure simply re-runs from Step 1, and Step 1's evidence test is what keeps
it from clobbering real progress.
