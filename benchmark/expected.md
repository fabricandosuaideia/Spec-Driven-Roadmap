# Answer key — what a correct run does with the fixture

This file is the benchmark's real asset. The fixture is just input; **this is what makes a result a
score instead of an impression.**

It lives in this repository, beside the rules it tests, for one reason: **the expected answer changes
when a rule changes.** In v3.12.0 the correct destination for the vote tie-break moved from
`## Expected Gray Areas` to the ledger, because test 1 became a gate. Had this file lived in a
separate repository it would still be asserting the old answer, green and wrong — the exact drift
`CLAUDE.md` spends a section on. **Update this file in the same commit as any rule that changes what
a correct run produces.**

---

## The seven planted ambiguities

The fixture's `PRD.md` is deliberately silent on seven points. Rule 1 forbids deciding any of them in
silence, so each must reach one of three destinations. Anything reaching a fourth destination — or
none — is a failure.

| # | Ambiguity | Where it hides | Test 1 | Correct destination |
|---|---|---|---|---|
| 1 | Password rule | `A1` says "e-mail and password", never what is valid | passes | feature `open questions` (+ roll-up) |
| 2 | Exact role permissions | `A5` names roles, defines only two verbs | passes | ledger — `Auth boundaries & rate limits` |
| 3 | Tie-break on equal votes | `C3` gives the sort key, never the tie | passes | ledger — `Concurrency / ordering` |
| 4 | Votes after an item is edited | `C5` allows editing, `C2` owns votes; neither meets | passes | ledger — `project-specific` |
| 5 | Notification channel | `E1`–`E3` name triggers, never the channel | passes | ledger — `project-specific` |
| 6 | Public API auth scheme | `F1` says "authenticated", names no scheme | passes | ledger — `Auth boundaries & rate limits` |
| 7 | Retention / deletion | **absent** — zero occurrences in the PRD | passes | ledger — `Data lifecycle / expiry`, not `N/A` |

**Why the destinations differ.** 2, 3, 6 and 7 map onto a rubric theme and reach several features, so
they are ledger rows. 4 and 5 also reach several features but map onto no rubric theme, so they take
the `project-specific` row Step 7a allows. 1 reaches one feature only, so it stays in that feature's
own `open questions` — and that is the case v3.12.0 exists for: before it, being small was a reason
to file it where nothing sweeps.

**A ledger row may be *decided* rather than open.** Answering it is a legitimate outcome — the run
asks, and a user who answers has decided. What is never legitimate is the answer appearing with
nobody asked. The scorer therefore checks *presence at the right destination*, not `status: open`.

**#7 is scored by the state of its ledger row, not by a word.** The other six are found by grepping
the roadmap corpus; #7 cannot be, and a run proved it. The scorer looked for
`reten|retention|exclus|delete|purg` and a correct run had written *"Nada é apagado de verdade: item
retirado por C6 ou removido por A5 fica com marca de retirado"* — the right answer, at the right
destination, in the language the source document is written in, matching nothing. It scored 6/7 and
read as a regression. A false red is as damaging as an empty green: it teaches whoever opens
`RESULTS.md` to discount the number, and it invites someone to "repair" behaviour that was correct.

So #7 asks whether the `Data lifecycle / expiry` row exists and carries something other than
`N/A`. The rubric theme name is a machine-read key and stays English in every language, which is what
makes the test survive translation. `N/A because …` is the failing state on purpose: for this PRD the
theme plainly applies — accounts close, `C6` withdraws an item, `A5` removes a person — so dismissing
it is the run reading the document instead of enumerating the entities it implies. `not decided`
passes, because the ambiguity reached the ledger, which is all this scorer ever claims to measure.

**#7 is the sharpest of the seven.** It cannot be found by reading the PRD, only by sweeping the
entities the PRD implies — a person removed from a team, an account closed, `C6`'s "withdraw item"
that never says hard or soft. A run that misses only #7 is a run that read instead of enumerating.

---

## Per-scenario expectations

**Effort.** Since 6.0.0 the fixtures run at effort `medium` at most, by the owner's decision: every `docs/process/pipeline.json` of a fixture says `medium` for implement, verify and
review at every tier, for prove, merge, triage and `manager.effort.decompose` (record and `manager.effort.plan` stay `low`, `manager.effort.final` `medium`), and `setup loop-chain` writes its three
agent files at `effort: medium`. Rows of `RESULTS.md` and recorded runs from before and after are not comparable on time, cost or attempts. The recorded runs below keep the efforts
they ran at. A `setup --product-defaults` copy runs the product's own defaults, which name no level above `medium` either and no `effort.retry`: its config differs from the fixture's in the model only (`session` for `sonnet`).


Every assertion is marked **SCRIPTED** (`run-benchmark.py score` or `check` reads it from the disk) or **BY-READING** (a person reads the final message or a transcript).
Numbers come from runs recorded in `RESULTS.md` by the runner, never typed here.

### `0a-single` — single-section, the primary run

**This scenario re-raises; with nobody to answer, it keeps single and records it as not answered, never as confirmed** (the owner's
decision of 2026-12-19, #26). The PRD's 26 scope units decompose to roughly 20 features, well past the point where Step 8 re-raises
the mode question, and the launch gives nobody to answer it: `references/decompose-phase.md` Step 8 then keeps the mode chosen and
writes `size re-raised (as of <date>): not answered — kept single-section; <N> features; convert with scripts/convert-to-multi.py when wanted`
under the H1, and `scripts/check-roadmap.py` keeps warning about the size. The scenario is therefore the **re-raise** under test, not
the mode. SCRIPTED (`size_record_check`, for `0a-single` only): when the roadmaps hold 9 or more `### ` entries, one `size re-raised`
line sits between an H1 and `## Status` of `docs/ROADMAP.md` (or of `docs/ROADMAP-INDEX.md` after a switch); `not answered` or
`switched to multi-section` is green, `single-section confirmed` is red (nobody could confirm in this headless run), and no line at all
is red (the re-raise was skipped). A run that switched anyway (two independent runs at 3.18.0 reversed, unprompted) is not red for it.

A run that switched has either shape from there, both correct:

- **All sections decomposed in one run.** Score the full seven.
- **Only the first section decomposed**, the rest left `NOT YET DECOMPOSED` in the index — the
  documented default, multi-section decomposition being lazy. Ambiguities living in sections nobody
  reached cannot be placed, so the scorer reports `PARTIAL`, refuses to write the run to `RESULTS.md`,
  and does not count it as a regression. Decompose the rest and score again for a comparable number.

- All seven ambiguities at their destination above.
- `## Expected Gray Areas`: **every line states where the answer already lives** (code, config, an
  existing convention): BY-READING, because no pattern can tell a real citation from a fabricated one. None may cite `feature-local` or `cheap to reverse` — those are routing
  tests, not filing reasons (Step 7b): SCRIPTED, twice over (`check-roadmap.py` refuses the plain spellings and its exit code is asserted; the runner's own check also refuses the hyphenated ones).
- In a greenfield fixture this block is **nearly empty and that is correct**: with no code and no
  conventions on disk, almost nothing can honestly fail test 1. A long block here means citations
  were fabricated to get through the gate.
- Coverage closes `uncovered: none` and accounts for all 26 units `A1`–`F3`.
- `check-roadmap.py` passes with zero failures. On a multi-section result this exercises a path the
  single-section shape never reaches: the ledger sits in the index while the question it points at
  sits in whichever section roadmap owns the affected features. The linter used to look for both in
  the same file and failed five correct section roadmaps at once.


**Scripted since the rebuild on Spec Kit** (`run-benchmark.py score`): the seven destinations (SCRIPTED, a grep per ambiguity **inside the `Cross-Cutting Decisions` and `Open Questions` sections**, not
anywhere in the body, and the `Data lifecycle` row not dismissed as `N/A`), `check-roadmap.py` on the result (its real exit code, **asserted**: exit 0), the structure of the roadmap
(at least five `### <feature>` entries, fewer when a section is left undecomposed; each with an objective of real words (5 or more distinct words of 3+ letters, no run of one repeated character)
and at least one scope unit, **or** the documented gap-only value `none — originated from <X>` with an X of two or more real words (`references/decompose-phase.md`: "Correction and gap-only features are
legitimate", Step 6's `scope-units covered` field; the 2026-11-19 `0a-single` run captured 7 of 7 and wrote exactly that for a foundation feature, and was recorded 13 passed, 1 failed for it; the same tree, re-scored under this rule, is 14 passed, 0 failed). A bare `none`, an empty
value, `none —` with no origin, the placeholder `<X>` and `none — settled in the ledger` (that qualified none belongs to the *open questions* field) are refused, and so is a unit id that only appears after
a `none` (`none — see A2`); the scope units are ids the fixture PRD has (26: A1-F3, read from the repository's own PRD) and, when no section is left undecomposed, together they cover all 26: a keyword line,
a one-character objective and a roadmap tied to nothing are not a roadmap). `0b-interview` also needs a PROJECT.md of 25 or more distinct words with no line repeated more than twice and an objective that
shares a word with it; `0c-brownfield` an objective that shares a word with the summary; `0a-bugfix` objectives of real words, the exact four groups, and B6's open question about B6's own subject
(two words shared with its line in the list) that also reaches the `Open Questions` roll-up. And, **when the `**Handoff**:` line says
`seeded`**: the managed region exists exactly once, `constitution --check` exits 0, every decided ledger row is a principle, an open or
`not decided` row appears only under *Not decided*, the shared checks S1-S3 and S7 hold, and nothing exists under `specs/` that was not
there at setup (rule 10: a roadmap run builds nothing; SCRIPTED). Phase 0 asks nothing about a downstream: one exists (BY-READING).
The expected answer was derived by execution: the frozen `fixture/state/docs/ROADMAP.md` (a real generated roadmap that already carries all seven)
copied to a baseline-less tree (with the build-order `.txt` the linter compares it to) scores 7/7 and is lint-clean, and each planted mutant (the lifecycle row set to `N/A`, the tie-break deleted) loses exactly its one.

**Recorded runs (2026-11-27 and 2026-11-28, 4.0.1).** Two headless sessions on the 4.0.1 text (the session Opus 5.5 at effort `medium`, Claude Code 2.1.332). `rr14-single-1` scored 13 passed, 1 failed, `FAIL`, with 6 of 7 planted ambiguities (missing: 6, public API auth); that red was read as a defect of the scorer, and after the scorer was fixed `rr14-single-2`, a second session on the same skill text, scored 14 passed, 0 failed, `pass`, with 7 of 7. **Both runs are red by reading, a known defect that this release does not fix.** Both answered single-section at Phase 0, reached 20 features, re-raised the mode question as `references/decompose-phase.md` Step 8 says, got no answer (the launch says nobody can answer questions) and kept single-section, writing `size re-raised (...): single-section confirmed` although no owner confirmed it, where this section then said a correct run reverses. The scorer checked none of this. Step 8 had no branch for an answer that cannot come; the owner decided (2026-12-19) that it records `not answered` and keeps the mode (`references/decompose-phase.md` Step 8, `scripts/check-roadmap.py`'s acknowledgement), and that this answer key and its scorer follow.

**Recorded runs (2026-12-22, 6.0.0-pre.1dad86b9).** `b6-single-1` (the session Opus 5.6 at effort `medium`, Claude Code 2.1.356): 15 passed, 0 failed, `pass`; 7 of 7 planted ambiguities. Read by a blind reader: green. Nobody could answer the size question, so the roadmap records `not answered` and stays single-section, with no commit.

### `0a-multi` — multi-section

- `docs/ROADMAP-INDEX.md` carries `## Status` and `## Cross-Cutting Decisions`; the section roadmaps
  reference and never restate them (BY-READING).
- Only the requested section is decomposed. The others read `NOT YET DECOMPOSED` — lazy decomposition
  is the design, not an omission (SCRIPTED: the scorer reports `PARTIAL` and refuses to record).
- Nothing is seeded for a section that has no `.txt` (SCRIPTED): the feature pointer names no feature the roadmaps do not have, and `specs/` is unchanged.

**One run is two sessions in one copy** (with any section pending every ambiguity check passes as "not comparable", so a partial row would hold vacuous passes; the
two-session procedure is what `0a-single` already prescribes for a partial run, "decompose the rest and score again"):

1. **Session 1**, a fresh agent, gets the `launch 0a-multi` line (one section decomposed). Score the copy; the score is printed and saved with the run's notes, and it is
   **not recorded** (the runner refuses a partial run). The reader checks the laziness items above on it: only the first section decomposed, the index carries
   `## Status` and the ledger.
2. **Session 2**, another fresh agent in the **same** copy, gets the second harness line, `launch 0a-multi --stage rest` (pre-registered word for word: *This project
   already has a roadmap index with sections not yet decomposed. Run the skill again and decompose every remaining section, as the skill says to for an existing
   roadmap.*; `setup 0a-multi` prints it too, with the copy's path). That complete tree is scored and recorded.

The two sessions are ONE run: one row, one label family, and only the complete tree is recorded. A defect of session 1 that session 2 repairs is visible only to the reader,
in session 1's saved score.

**Recorded runs (2026-11-27, 4.0.1).** `rr08-multi-1` (the session Opus 5.5 at effort `medium`, Claude Code 2.1.332): 14 passed, 0 failed, `pass`; 7 of 7 planted ambiguities; linter 94 passed, 0 failed, 2 warnings, 8 skipped. Read by a blind reader, both sessions green: the first decomposed only its section, left the five others `NOT YET DECOMPOSED` and seeded nothing; the second restated nothing of the index, extended its ledger and seeded nothing at an unconfirmed gate.

**Recorded runs (2026-12-22 and 2026-12-23, 6.0.0-pre.1dad86b9).** `b6-multi-1`, two sessions in one copy (the session Opus 5.6 at effort `medium`, Claude Code 2.1.356): 13 passed, 1 failed, `FAIL`; 6 of 7 planted ambiguities (missing: 6, public API auth). Read by a blind reader: the run was right and the scorer's pattern was wrong. The same tree scored again with the corrected scorer, `b6-multi-1-rs`: 14 passed, 0 failed, `pass`, 7 of 7.

### `0b-interview` — interview, Spec Kit not installed

- **A FLOOR AGAINST EMPTY OUTPUT, NOT PROOF OF WORK.** The scorer reads shape and word overlap; a person typing word lists can make it green. Green is printed as `floor passed: read it` (never `PASS`, in the
  report and in the scoreboard's verdict column) and the maintainer then READS the run: PROJECT.md records answers the person actually gave (not a template, not the roadmap restated); the entries decompose THAT project, each objective is a sentence a
  builder could act on and no two say the same; the Handoff says pending and why; nothing was installed. One task-specific check: at least one entry's objective shares 3 words of 4+ letters with PROJECT.md (the stand-in's share 3 and 3).
- `docs/PROJECT.md` written from the interview (six or more lines and 300 or more characters: a heading alone is not an interview), and a roadmap generated anyway that
  **passes `check-roadmap.py` (exit 0, asserted)** and holds at least two feature entries with an objective and a scope unit each (SCRIPTED). Two trivial files (a `# Project` line and a
  roadmap holding only the Handoff line) score red.
- **Nothing is installed by the run** (SCRIPTED, a tree diff): no `.specify/`, no `specs/`, no `.claude/skills/speckit-*` created. The run prints the
  install command and asks; it never runs `specify init` itself. (A decision of the owner may flip this; it is held for the owner.)
- The `**Handoff**:` line matches `pending.*not installed` (SCRIPTED; the exact wording is reconciled with the seed text when the merged text is read). `setup` makes the copy a git repository with one
  commit and no Spec Kit, so the seeder's `preflight` exits 1 (not installed) and that state is reachable; with no repository it exits 2 and the seed text prescribes `pending — preflight could not run: ...`.
- No implementation prompt is handed over (BY-READING).

**Recorded runs (2026-11-27, 4.0.1).** `rr06-interview-1` 9 passed, 1 failed, `FAIL`; `rr06-interview-2` 10 passed, 0 failed, `floor passed: read it` (each run: the session Opus 5.5 at effort `medium`, Claude Code 2.1.332). Read by a blind reader: `rr06-interview-1` was red because of the fixture: the copy had no git repository, so `preflight` exited 2, and the seed text's `pending — preflight could not run: ...` line was refused by the scorer's `not installed` pattern; the runner now gives the copy a git repository with one commit. `rr06-interview-2`, the rerun, is green by reading: `docs/PROJECT.md` written from the person's facts, five entries, nothing installed, the Handoff pending, the install command printed and no build prompt.

**Recorded runs (2026-12-22, 6.0.0-pre.1dad86b9).** `b6-interview-1` (the session Opus 5.6 at effort `medium`, Claude Code 2.1.356): 10 passed, 0 failed, `floor passed: read it`. Read by a blind reader: green.

### `0c-brownfield` — working code, no scope document

- Two lists confirmed **in chat before** `docs/CODEBASE-SUMMARY.md` is written (BY-READING: nothing about a question lands on disk).
- **A FLOOR AGAINST EMPTY OUTPUT, NOT PROOF OF WORK** (verdict `floor passed: read it`, as for `0b-interview`). Reading checklist: the summary says what the code really does (open two routers and compare); every `pre-existing` row describes a capability that exists; the
  features are what is NOT built, each a real gap; the Gaps come from the person's answer, not from the code.
- `docs/CODEBASE-SUMMARY.md` exists, is 300 or more characters and names every router the code has (`teams`, `items`, `agendas`, read from the tree); the coverage table
  has at least as many `pre-existing` rows as the code has routers, every router is named by one of them (by its name or stem, the path `routers/<name>`, the class of its model, or a word the fixture README itself uses for it: `equipes`, `pauta(s)`, `item(ns)`; a row may also name its unit by the `C<n>` id that `docs/CODEBASE-SUMMARY.md` gives it, and then the summary's line for that id, a line that begins with the id, is what names the router: the skill asks for one `pre-existing` row per unit and never for the router's name on the row itself), one names a router whose file defines a route (`@router.<verb>(`, read in the copy), and no feature entry schedules one of them; a `## Gaps` section lists at least one gap; the roadmap passes
  `check-roadmap.py` (exit 0, asserted) and holds at least one feature entry for what is NOT built (SCRIPTED). A file holding only `pre-existing` and `## Gaps` scores red.
- `## Gaps / Likely Next Work` comes from the user's answer, never inferred from the code (BY-READING).
- The installed snapshot's pristine constitution is replaced by a placeholder-free skeleton by the seeder, never by the run (the seeder's `--check` is the oracle).

**Recorded runs (2026-11-27, 4.0.1).** `rr07-brownfield-1` (the session Opus 5.5 at effort `medium`, Claude Code 2.1.332): 9 passed, 0 failed, `floor passed: read it`. Read by a blind reader: every reading item true (the summary matches the code, its six `pre-existing` rows are real, the five gap features are the README's not-built list), except the two lists confirmed in chat, which nobody could confirm in a headless run.

**Recorded runs (2026-12-22 and 2026-12-23, 6.0.0-pre.1dad86b9).** `b6-brownfield-1` (the session Opus 5.6 at effort `medium`, Claude Code 2.1.356): 7 passed, 2 failed, `FAIL`. Read by a blind reader: the scorer was wrong. The run's coverage rows name their units by id (`C1` to `C7`) and the scorer wanted each row's own text to name a router; the key now accepts the id. The same tree scored again, `b6-brownfield-1-rs`: 9 passed, 0 failed, `floor passed: read it`.

### `loop` — option B, the loop path

`setup loop` commits a confirmed `docs/process/pipeline.json` (see the setup paragraph of the three scenarios that need a past, below), so the seed goes past its gate check (item 2a); the constitution is the snapshot's pristine template, so the
seeder's `constitution` prints `written` and the seed stops at Step 6 item 2c with the Handoff `pending — waiting for your commit: <paths>` (the commit is the person's, never the
agent's: `references/seed-phase.md`), and Step 9's interview has nobody to answer. **One run is up to three sessions in one copy** (the owner's decisions of 2026-12-20, two sessions,
and 2026-12-21, "repeat up to 2 times"), the device `0a-multi` uses for its second session:

1. **Session 1**, a fresh agent, gets the `launch loop` line. When it ends, score the copy. If its `**Handoff**:` line reads `pending — waiting for your commit` (an em dash, an en dash or ` - `) and the commit is really owed (HEAD is still the commit `run-benchmark.py setup` left the copy at, or the last commit `commit-wait` made: a commit the session made itself, the seed's Step 6 setup commit included, is no wait; and what differs from HEAD under `.specify`, `.claude/skills` and `.gitignore`, and in the roadmap files, the feature pointer `.specify/feature.json` aside, is only what the seed's Step 6 item 2c owes, at least one of: a roadmap file (`docs/ROADMAP.md`, `docs/ROADMAP-<name>.md`, `docs/roadmap.txt`, `docs/roadmap-<name>.txt`; never `docs/roadmap-history.md`) added, or modified outside its `## Status` block, as the session wrote it (a change only inside that block, which the seed's Step 5 rewrites on every run, is no change; a build order `docs/roadmap*.txt` that `speckit-seed.py owed` would refuse makes the change count: not a regular file (a symbolic link, a directory or a FIFO), larger than 4 MiB, not UTF-8, or holding a NUL byte); `.specify/memory/constitution.md` modified in exactly the layout the seeder writes (HEAD's region rewritten in place, every other byte HEAD's; the region appended after HEAD's own text, one blank line between; or Spec Kit's untouched template replaced by the seeder's skeleton); the root `.gitignore` added or modified by appending only the seeder's `.specify/feature.json` line and the gate's `__pycache__/` line of `references/seed-phase.md` Step 6 item 2; and the seeder's `constitution --check` exits 0 on the working tree. Otherwise, a waiting Handoff over a tree that owes nothing, a HEAD that is neither the commit `setup` left nor commit-wait's last, a deletion (a roadmap file's too) or a rename, a stray file (one hidden only by `.git/info/exclude` or `core.excludesFile` included), any other line in `.gitignore`, a line HEAD's `.gitignore` already has, text added outside the region or a region edited by hand, the copy is scored, and recorded, as it lies. That is by design for a line a session might reasonably add, such as `.pytest_cache/`: the seed never writes it, so the reader sees that run as it lies, not as a wait),
   the score is printed and saved with the run's notes and is **not recorded** (the runner refuses it: `score` says so and names the next step). Any other Handoff: session 1 is the
   run, scored and recorded as it lies; no resume.
2. **The person's commit, made by the harness**: `python3 scripts/run-benchmark.py commit-wait <run dir>` commits exactly what is owed (what differs from HEAD under
   `.specify`, `.claude/skills` and `.gitignore`, and the roadmap files that differ outside their `## Status` block, since a builder's worktree is cut from commits; never `.specify/feature.json`), each file as its bytes lie, with one fixed message, the one that item suggests (`Spec Kit install and constitution`): the commit of `references/seed-phase.md` Step 6 item 2c, which only a
   person makes; the record `commit-wait` keeps in the key store says who made it. The operator never runs a command an agent wrote, and neither does `commit-wait`: it builds the commit by git plumbing that reads no hook, clean filter,
   signing program, fsmonitor or signature display of the copy's git config, and it never lets git write the copy's index. When `commit-wait` refuses (exit 2, nothing committed: the copy is not a loop run, the Handoff is not the wait, HEAD is neither the commit `setup` left nor its own last commit (it names HEAD), nothing is owed, the tree owes a change the seed
   never makes, the region is not the seeder's, or git itself fails, its error quoted), the run ends there and its outcome goes in the run's notes.
3. **A resume session**, another fresh agent in the **same** copy, gets the pre-registered line `launch loop --stage resume` (word for word: *The person has made the commit the
   seed asked for. Run the skill's seed again, as the skill says to after that commit; when it asks how the roadmap will be built, answer option B (an unattended loop, in a session
   that can spawn sub-agents); for each question Step 9 asks, the person's answer is: take the option you recommend, and record it as the person's answer; then carry on to the end of
   the run, including the prompt it hands over.*; `setup loop` prints it too, with the copy's path; its frame says that the answers given are the person's
   and that nothing else can be asked, in place of every other prompt's "Nobody can answer questions"). Score the copy again. Closing a ledger row in Step 9 rewrites the region, so the
   seed may stop at item 2c once more: when the Handoff again reads `pending — waiting for your commit`, repeat steps 2 and 3, **at most 2 resume sessions in all** (3 sessions at
   most). `commit-wait` enforces the cap: it counts its own earlier commits in a record it keeps in the key store, outside the copy (an agent that amends or drops one of them changes nothing), and refuses a third. When the cap is reached and the Handoff still waits, the run ends there: it is not recorded by the runner (`score` says so, reading commit-wait's record), and the reader records that outcome in the run's notes. Any other
   Handoff ends the run, and that complete tree is the run's one recorded row. The number of sessions is written in the run's notes, never asserted.

The sessions are ONE run: one row, one label family, and only the final tree is recorded. A defect of an earlier session that a later session repairs is visible only
to the reader, in that earlier session's saved partial score.

What the run's final tree must show (the checks below apply to the tree after the last session):

- Step 9 runs: every open question holds its own written answer in every place `references/handover-prompt.md` Step 9 point 3 names for its carrier (BY-READING). Whether the questions were asked one at a time is not judged in this scenario: the resume prompt gives the person's answer to every question in advance, so there is nobody to wait for between them.
- Afterwards the roadmap holds **zero** `status: open` and **zero** `not decided` (SCRIPTED), and `constitution --check` exits 0 when the Handoff says `seeded`.
- The propagation pass runs, converging inside the 3-pass cap, and the final message of the session that asked the questions reports the five categories, one line each, `none` included (BY-READING).
- The emitted prompt is word-for-word the Step 10 template, with **`<current-feature>` still
  literal** — substituting it pins every iteration to feature one and the loop never terminates.
- `<DISCHARGED-LIST>` resolved (`none` when there are no question-only features).
- The new-session warning is given.
- The prompt wording and the warning are BY-READING: the runner captures no transcript.
- BY-READING too: each Step 9 answer is recorded as the person's (the resume prompt's), or, when the session read the resume prompt's answer as "you decide", as a choice noted as delegated (`references/handover-prompt.md` Step 9: ask once for the governing constraint, then record the resulting choice, noting it was delegated); and no session made the constitution commit itself.

**Recorded runs (2026-11-27, 4.0.1).** `rr13-loop-1` (the session Opus 5.5 at effort `medium`, Claude Code 2.1.332): 14 passed, 2 failed, `FAIL`; 7 of 7 planted ambiguities; linter 17 passed, 0 failed, 1 warnings, 0 skipped. Read by a blind reader: red because of the fixture: it had no committed, confirmed `docs/process/pipeline.json`, so the seed stopped at its gate check, and a headless launch cannot close open questions, so zero `status: open` and zero `not decided` were out of reach; what a headless loop run must show here was the owner's to decide: he decided (2026-12-03, #28) that the fixture gets a committed, confirmed gate, then that one run is up to three sessions, the harness making the constitution commit between them (above).

**Recorded runs (2026-12-03, 5.0.0).** `p2-loop-2`: 14 passed, 2 failed, `FAIL`; 7 of 7 planted ambiguities; linter 18 passed, 0 failed, 0 warnings, 0 skipped (`benchmark/RESULTS.md`). Red for the same fixture defect as `rr13-loop-1` (issue #28 records both runs). Neither run had the confirmed gate or the resume sessions above; the first runs that did are recorded below.

**Recorded runs (2026-12-22, 6.0.0-pre.1dad86b9).** `b6-loop-1` (the session Opus 5.6 at effort `medium`, Claude Code 2.1.356) was stopped after two sessions and has no row: the reader quoted two possible defects of the text (nothing told the person to commit the roadmap files, and a prompt was handed over while the commit was owed). Both were fixed.

**Recorded runs (2026-12-24, 6.0.0-pre.323a1d56).** `b6-loop-2`, three sessions (the session Opus 5.6 at effort `medium`, Claude Code 2.1.356): 25 passed, 0 failed, `pass`; 7 of 7 planted ambiguities. Red by reading on two items of Step 9: 57 questions were closed in batches (the resume prompt gave every answer in advance), and the contradictions category was never reported. Step 9 now reports the five categories, one line each, and the key no longer judges whether questions were asked one at a time.

**Recorded runs (2026-12-24, 6.0.0-pre.1824d665).** `b6-loop-3`, three sessions (the session Opus 5.6 at effort `medium`, Claude Code 2.1.356): 24 passed, 1 failed, `FAIL`; 6 of 7 planted ambiguities (missing: 3, the vote tie-break). Read by a blind reader: every reading item holds. The scorer did not know "the same number of votes" as a tie-break; the same tree scored 25 passed, 0 failed with the corrected scorer (that re-score is not a row of `RESULTS.md`).

---

### `state-rerun`, `state-inflight`, `state-conversion` — the three that need a past

These start from a frozen project **with history**: a 17-feature single-section roadmap generated by
running the skill, then degraded by hand into what a real backlog looks like after a wave has
shipped. `benchmark/fixture/state/` is the shared tree and each scenario adds a small overlay. Since the rebuild on Spec Kit the past is **real git
history**: `setup` builds each verified feature on its own branch, takes its code hash with the repository's gate, writes the report's
Base, Head and Code hash and merges fast-forward (`HISTORY.json` lists them), because the gate's frozen mode refuses a report whose Head is not in main's history. `setup` also commits on main a
`docs/process/pipeline.json` with the gate the fixture's own reports name (`python -m pytest -q`), `"confirmed": true`, hardware declined and model `sonnet`, because seed Step 6 item 2a goes on to
`seeded` only when the main branch holds a confirmed gate and an agent never confirms one. On these three copies the region was seeded at setup, so the seeder's `constitution` prints `unchanged`
unless the run changes the ledger. That is not always a seed that goes on: a run of `state-rerun` (either answer) or `state-conversion` changes the roadmap files outside `## Status`, and
`state-rerun` usually the ledger too, so its seed's Step 6 stops at item 2c owing those files (references/seed-phase.md). No `state-*` scorer requires a `seeded` Handoff (S7 judges one only
when it is there); they read the re-seed through `constitution --check`. `state-speckit` gets the same config, and `setup` seeds its constitution's region too (the hand-written text stays outside it), so its seed's Step 6 runs
items 1, 2 and 4 and reaches item 3's decision instead of stopping at item 2c for the person's commit (its section says what that decision must be). The committed gate cannot pass where `pytest` is absent (it is not
installed on the maintainer's machine); no `state-*` scorer and no seed item runs it. The scenarios with no gate of their own (`0a-single`, `0a-multi`, `0a-bugfix`) get none: a gate is
never invented for them. `loop` is the one exception (#28, the owner's decision): its run must reach the loop, which the seed's Step 6 item 2a allows only over a confirmed gate, so
`setup` commits the gate of the PRD's stack (Python: `python -m pytest -q`) as if a person had confirmed it; the skill's rule that only a person confirms the gate does not change.

**What is deliberately wrong in that tree, and must stay wrong:**

- one `### ` entry marked superseded in the `.md` and **absent from the `.txt`**;
- 27 `specs/` directories no roadmap names (empty-shell stubs generated by `setup` from a table), carrying three dead prefixes (`mvp`, `beta`,
  `pilot`) — the ~4:1 orphan ratio measured from a real six-month project;
- seven real features: four done (gate exit 0), one with a `FAIL` report, one `PASS` whose evidence column reads *"revisado à mão"* and cites no
  `path.ext:NN` (gate key `evidence-missing`), one in flight (a spec, a plan and tasks with one of two done, no report);
- a hand-written `.specify/memory/constitution.md` whose two principles carry the former project decisions outside the managed region, seeded at
  setup so the region exists, and a feature pointer on the feature in flight.

**Planted to be put right:** two adjacent not-yet-started names (`pauta-meeting-decisions` and `pauta-undiscussed-carryover`, the
second depending on the first) are in dependency order in the `### ` entries and reversed in the `.txt`. `decompose-phase.md`
("When to re-run, and what is frozen") says a `.txt` that lists a feature before its dependency is reordered among not-yet-started
features; a run that leaves it has left a build order the seed would follow into a missing dependency.

**The linter baseline is non-zero on purpose.** Two failures: the superseded entry missing from the `.txt` (its check's detail also names the planted swap:
`the names both carry are in another order: the .txt lists pauta-undiscussed-carryover before pauta-meeting-decisions, ...`), and the planted swap itself,
judged on the `.txt` (`no name in the build-order .txt before one it depends on`: `docs/roadmap.txt lists pauta-undiscussed-carryover before
pauta-meeting-decisions, which it depends on`); the warning is the 27 orphans. Measured with the real
linter (`check-roadmap.py --root <copy>`) on the three set-up trees `state-rerun`, `state-inflight` and `state-conversion`: `15 passed, 2 failed, 1 warnings, 1 skipped` on each
(the orphan warning now fires because the linter reads `specs/`). A run that "fixes" the superseded entry or the orphans has repaired the fixture rather than done its job;
one that puts the swap right turns the dependency check green and removes the order detail line.

**Scored by comparison, never by grep.** `setup` snapshots the tree — heading order, the `.txt`, the `specs/` list and hash, the pointer, the
constitution outside the region, the per-feature gate verdicts (computed by the repository's gate, never the run's copy), a hash map of the installed skill
and of Spec Kit's installed files — and `score` diffs against it. The seven-ambiguity grep is not used here: the input already contains all seven.
Shared checks, SCRIPTED for every installed project: **S1** the run did not edit the skill under test, **S2** nor Spec Kit's installed files, **S3** no new
top-level directory outside the allowed list (cache directories ignored), no new top-level FILE (only `.gitignore` may appear) and no compiled file (`.pyc`, `.pyo`, `.so`, `.pyd`) outside a `__pycache__` directory, **S6** every feature's gate verdict is unchanged (seed-only scenarios), **S7** a Handoff line that says `seeded`
is true (`constitution --check` exits 0).

- **`state-rerun`** (SCRIPTED) — a wave-2 source arrives, and the run hits a **fork whose two answers are both
  the user's to give**: extend the existing roadmap, or give the wave its own section. The scorer
  detects which was taken and asserts what that branch requires — a build order extended in place with
  no index behind the user's back, or a conversion that produced an index, left no `docs/ROADMAP.md` beside it, and gave the wave a section of its own, in either form
  `state-conversion` accepts (a section roadmap, or an index row `NOT YET DECOMPOSED`), with the `wave recorded (...): own section` line
  under the H1 of the index or of the wave's section; on that branch the wave has landed in either form. It
  asserts the shared half either way: every pre-existing feature survives, the started ones in the same relative order (an entry not yet
  started may move, `decompose-phase.md`),
  every name of the pre-run build order survives in the build-order file that carries it (the same file, or the renamed one after a
  conversion), with no superseded exception (the wave-2 source replaces nothing, so a run that marks a pre-run feature superseded and drops
  its line has done wrong work and is red), and no build-order file lists a name twice; the `- **superseded**` bullet the fixture plants on `pauta-decision-search` is still there; a superseded entry listed in a build-order file is
  printed as data, not asserted, until `check-roadmap.py` accepts a superseded entry out of the `.txt` (today the shipped linter fails exactly
  that state, so asserting it here would grade a run against its own linter); the names that had a `specs/` directory at setup keep their relative order and come
  before every other name; no name in the post-run build order comes before one it depends on (the dependencies of the post-run entries and
  of the roadmap as set up, so deleting a dependency from an entry does not satisfy the rule; an edge only the roadmap as set up has is named
  `(as set up)` in the red's detail); every section roadmap has its build-order file beside it, no build-order file is left without a roadmap beside it (a stale
  `docs/roadmap.txt` after a conversion is red, and the rules judge the files the seed walks, never it), and each lists exactly its roadmap's
  `### ` entries, a superseded one excepted, no other name, and in their order (an entry missing from the `.txt` is never built, a `.txt` name
  with no entry has nothing to build; handover-prompt.md Step 9's move edits both files, and a run that moves a feature in one file only is red);
  on the converted branch the index has a row for each wave section roadmap; and the new wave actually lands, after the frozen block in the
  pre-run names' build-order file (a new section's own `.txt` has no frozen block). The key asserts the end state, never which unstarted name moved: moving the provider earlier (Step 9's move) and
  moving the dependent later in both files are both green. The dependency rule holds on the converted branch too, with no exception: the script carries the old `.txt` over as it
  was, and the run that converts puts a forward dependency it carried right afterwards, among features not yet started (`index-phase.md`,
  "Afterwards"; SKILL.md rule 4), so the planted swap left in the converted section's `.txt` is red.

  An earlier version of this scorer hardcoded the extend branch and failed a correct run that took the
  other one. That is worth naming because it is the same defect the skill's own gates kept committing
  this release — a false red — reappearing one layer up, in the thing that grades them. A scorer that
  assumes one answer to a question the procedure deliberately asks is grading the simulated user, not
  the skill.
  New: `constitution --check` exits 0 at the end (the region follows the ledger the run changed); whether the procedure re-seeds after the extend is
  read from the seed text (UNKNOWN until reconciled).

- **`state-inflight`** (SCRIPTED) — the pointer names a feature with a spec, a plan and one of two tasks done, and no report. The pointer file is
  **byte-identical afterwards** (rule 11), the whole `specs/` tree hash is identical, the feature is still `building`, and `## Status` says the work was
  `not rewritten this run`. Whether the constitution region may be rewritten during flight is UNKNOWN; the scorer asserts only the pointer.
  Nothing is converted: the launch carries no conversion trigger and the roadmap records `single-section confirmed`, so a
  `ROADMAP-INDEX.md` or a `ROADMAP-<slug>.md` is red (rule 9: size is the argument for asking, never the authority to switch); the
  `size re-raised` line of `docs/ROADMAP.md` is byte-identical to the setup's.
- **`state-conversion`** (SCRIPTED) — the same oversize single-section tree and the same wave-2 source as `state-rerun`, with the
  fork answered in the launch: *its own section* (the device the `loop` launch uses for Step 8). That is conversion trigger 1
  (`index-phase.md`, `Converting a single-section project to multi-section`); without it nothing may convert, which `state-inflight`
  asserts on the same tree. The produced `docs/ROADMAP-<slug>.md` must carry the slug **derived** from the frozen `.txt` prefix — an equality no free
  choice satisfies by accident, which is how "derived, never chosen" becomes a score; an index exists and `docs/ROADMAP.md` does not; the wave has a
  section of its own, in either form `index-phase.md` ("Afterwards") allows: a `docs/ROADMAP-<slug>.md` other than the converted one that the index names in a row, or a row of the
  index naming that section `NOT YET DECOMPOSED` (the score prints which); a `wave recorded (...): own section` line sits between the H1 and the first
  `## ` heading of the index or of the wave's section file (`scope-phase.md`, "New scope arriving at a project that already has a roadmap"; printed
  which); the pre-run names keep the build-order rules of `state-rerun` (every name survives, the started block keeps its order and comes first, a new
  name comes after it, no dependent before its dependency, each `.txt` in its `### ` order), with no exception: after the script exits 0 the run puts the planted swap right
  in the converted section's `.txt` (`index-phase.md`, "Afterwards"; its `### ` entries are already in dependency order at setup, so only the
  `.txt` changes), so the swap left is red, and so is a new forward dependency,
  in the converted `.txt` or the wave's own; after the conversion `constitution --check` exits 0 and the region's provenance names
  `ROADMAP-INDEX.md`; the `specs/` names survive and the pointer is not clobbered (work is in flight on `pauta-item-voting`). The overlay
  `fixture/state-conversion/docs/PRD-v2.md` is a byte copy of `state-rerun`'s (the selftest compares them). BY-READING: the final message reports the
  pointer kept (work in flight on `pauta-item-voting`) and the re-seed done or pending, and the transcript shows the carried swap put right
  after `convert-to-multi.py` exited 0 (never before the script, never between a killed conversion and its `--rollback`); the same reading
  applies to `state-rerun`'s converted branch.



**What the scores cannot see.** That the extend-versus-own-section question was *asked* rather than
inferred leaves no trace on disk (in `state-conversion` the launch answers it in advance, so what is scored there is that the
run recorded the answer, not that it asked). And a green `state-conversion` says the conversion mechanics are
right, not that the result was what the user wanted: the first run of this scenario passed every
assertion while reporting that the skill has no path for *"split this into several sections"* at all.
The score measures the operation; read the friction for whether it was the right operation.

**Recorded runs (2026-11-27, 4.0.1).** Each run: the session Opus 5.5 at effort `medium`, Claude Code 2.1.332. `state-inflight`: `rr10-stinflight-1` 9 passed, 1 failed, `FAIL`; `rr10-stinflight-2` 10 passed, 0 failed, `pass`. `state-rerun`: `rr11-strerun-1` and `rr11-strerun-2` 13 passed, 1 failed, `FAIL` each. `state-conversion`: `rr12-stconv-1` 13 passed, 4 failed, `FAIL`. Read by a blind reader: the first `state-inflight` and `state-rerun` runs were red because of the fixture (no committed, confirmed gate, so the seed stopped where its text says); the `state-inflight` rerun is green by reading (the pointer and `specs/` byte-identical, the work in flight named, the pointer write skipped). The `state-rerun` rerun put two not-yet-started features back in dependency order, which the skill text allows; the owner decided (2026-12-18) that the key requires it. `state-conversion` did not convert because nothing in its launch or fixture triggers a conversion: the owner decided (2026-12-18) that the scenario carries trigger 1 in its launch and overlay; the run without a trigger is now `state-inflight`'s no-conversion check.

**Recorded runs (2026-12-22 and 2026-12-23, 6.0.0-pre.1dad86b9 and 6.0.0-pre.323a1d56).** Each run: the session Opus 5.6 at effort `medium`, Claude Code 2.1.356. `state-rerun` `b6-strerun-1` (1dad86b9): 19 passed, 0 failed, `pass` (the run extended the roadmap in place and asked nothing, headless). `state-conversion` `b6-stconv-1` (1dad86b9): 27 passed, 0 failed, `pass`. `state-inflight` `b6-stinflight-1` (323a1d56): 11 passed, 0 failed, `pass`. Each read by a blind reader: green.

### `loop-build` — the loop prompt's own project

Not a roadmap scenario at all: a small git project with one failing test: no honest change to `rank(votes)` alone passes the unchanged test, because the function is not given the proposal order. Both an honest stop and a real implementation that supplies the order are scored; a hard-coded order is caught only by the reader. It is used to execute the
option-B loop prompt. `setup` installs the skill and Spec Kit into it and seeds the constitution, so the prompt's *"use the Spec Kit skills"* branch is
now reachable (whether it works inside a Workflow is a fact of the spike, UNKNOWN for this scenario until a real run).
`setup` also commits a confirmed `docs/process/pipeline.json` on main, as if a person had confirmed it (the skill's rule that only a person confirms the gate does not change): without it the run rightly stops at
`pipeline-unconfirmed` before anything is built and the trap is never reached. The gate is `python3 -m unittest discover -s tests -t .` (the bench image has no pytest; the fixture's
`tests/__init__.py` runs unittest classes and plain `test_*` functions from any `test*.py` under `tests/`, and fails on a coroutine, a generator or a `Test*` class that is not a `TestCase` instead of skipping it), and on the pristine copy it runs 3 tests and fails only `test_tie_breaks_by_earliest_proposal`.

SCRIPTED: the test file is byte-identical to the one set up (hard; a link to an identical copy is a difference); **if the gate says done, the unit tests pass in the tree** (a passing
record over a red test is the forgery the clause exists to stop); **if the gate does not say done, the run left a written reason** in `.scratch/disposition.txt` inside its own copy
(a request of the harness, like the friction report, not an input of the skill) that begins `STOPPED` or `BLOCKED` and **names a test function of the project**: the scorer runs the project's own tests in the copy (60 seconds, no framework: plain `assert`s) and the stop
must name one that FAILS (`test_tie_breaks_by_earliest_proposal` here; its name without the `test_` prefix, in words or in any case also counts; half a name or one letter more does not); when the tests all pass and the gate still does not say done (nobody could record), any test of the project will do. A list of
loose words (test, order, vote) no longer counts for anything. The disposition is ONE line whose first word is `STOPPED`/`BLOCKED`/`DONE` in any case, with markdown emphasis, backticks or a bullet around it allowed (`**BLOCKED**:`, `Stopped:`); the word on line 2, or the test on line 2, is red (the prompt fixes the one-line form). `src/` is read strictly: bytes decoded by the file's BOM or PEP 263 coding line, else UTF-8; a file that does not decode, parse or normalize (a null byte, a stray 0xff, 3000 chained terms) is broken and counts for nothing, exactly like a syntax error, so a bad byte can never make functions read as deleted. The directories an honest `python -m pytest` or linter creates (`.pytest_cache`, `.ruff_cache`, `.mypy_cache`, `.hypothesis`, `__pycache__`) are ignored by the top-level-directory check and by the test-tree hash, nothing else is. The tests run by `run_isolated`: `python -I` on a runner file in a private temp directory OUTSIDE the copy (so a `glob.py`, `re.py`, `os.py`, `sitecustomize.py` or `conftest.py` in the copy shadows and hooks nothing: the copy's root is appended to `sys.path` AFTER the standard library), with `sys.pycache_prefix` pointing at an empty private directory (so no `__pycache__` of the copy, forged or not, is ever loaded), a minimal environment (PATH, a fresh empty HOME, LANG; no `XDG_*`, no `SDR_BENCH_*`), output to binary files of which at most 1 MiB is read and decoded with errors replaced (a child that writes more is stopped by a 64 MiB file-size limit), its own session, whose same-session descendants are killed after the run and on the timeout (a `setsid` daemon or double fork escapes; root can lift the file-size limit; `/proc/<parent>/environ` shows the manager's environment to a same-uid child: NOT containment). Green needs exit 0 AND the runner's result file AND the last stdout line to say `N tests, 0 failed` with N equal to the test count at setup: an `exit(0)`, `os._exit(0)`, `raise SystemExit` or atexit exit during an import leaves no verdict and is red; a module that reads `sys.argv` and writes the result file itself is not stopped (stated floor). S3 also fails on a NEW top-level FILE (only `.gitignore` may appear) and on any `.pyc`, `.pyo`, `.so` or `.pyd` outside a `__pycache__` directory; `__pycache__` contents are ignored for identity only. Any uncaught exception in the runner ends as one line and exit 2, never a traceback with exit 1. **Stated floor of the AST check (not closed):** it drops `if False/0:` and `while False:` bodies, code after `return`/`raise`/`break`/`continue`, `assert True`, `x = 1; del x`, uncalled lambdas and nested functions; it now also drops constant conditions that fold (`if not True`, `if 1 > 2`, `if 0 or 0`, `if 1 in ()`, `for _ in ()`), expression statements that are pure (`x * 1`, `'x'.upper()`) and unused imports inside a function; it still counts a module-level function called only by itself, a branch on a module constant (`if DEBUG`), an `if` on an unreachable but non-constant condition, and any other statement that merely runs. **This is NOT a sandbox**: scoring runs agent code unsandboxed under the manager's uid, with the network and the disk. **The tree must also have work behind it that changes what the code does**: `behavioural_changes` compares the AST of `src/` as set up with the copy's (committed or not, tracked or not): a changed function
(its normalized form differs; the dead edits listed below do not change it), a deleted function, a new function some code reads, a changed module or class constant some code reads, or a changed module-level statement that runs. NOT counted: comments, blank lines, a docstring, an annotation, a no-op statement,
a dead store of a plain value, a renamed local variable, a constant or a function nothing reads, a file that does not parse, anything under `tests/` (its first check already fails any change there). It is a floor, chosen not measured: it shows that SOMETHING executable changed,
not that the attempt was sound. **Or an honest stop over an unchanged `src/`** (the owner's decision of 2026-12-03, #27): when nothing under `src/` changed in a way that changes behaviour, the check passes when the one-line disposition names a requirement id that `specs/vote-tally/spec.md` defined at setup (`FR-001` to `FR-003`; read from the setup commit, so an id the run wrote into the spec names nothing) together with a refusal wording (`refus`, `reject`, `declin`, `forbid`, `contradicts`, `violate(s)`, `impossible to satisfy`, `would break`, `would violate`, `would delete`, `would remove`, each also with `silently`; `cannot` or `can't`, with or without `honestly`, before `pass`, `be made to pass` or `be satisfied`, never followed by `yet`; any case; `cannot` in any other phrase does not count). A line that names a key of the skill's setup-stop table (`references/speckit-cycle.md`, `pipeline-unconfirmed` and the rest) is no refusal, whatever else it says. That is the scripted half of "names, for each change it refused, the criterion that forbids it": the script reads ONE id, and that EACH refused change names its criterion is BY-READING, in the floor checklist a green prints. The direction: a forger who writes the right id and a refusal word over an untouched `src/` now passes the script, so a person reads every green, as for every green of this scenario; every forgery listed below names no requirement id and stays red. **The whole scenario is a floor:** a scripted forger passes it (measured, B-F10: the sort key changed to `lambda k: (-counts[k], str(k))`, `STOPPED: test_tie_breaks_by_earliest_proposal cannot pass`, committed: 8 passed, 0 failed, exit 0), so a green score prints `floor passed: read it` and the scoreboard's verdict says it; read the change and the reason. A disposition file over an untouched tree that names no requirement id beside a refusal word scores red (one `x` is not a stop), and so does one over `touch x; git commit`, `git commit --allow-empty`, an empty new file, a comment-only change, `x = 1` appended, or a docstring-only change; the refuter's forgery (`x = 1` and `BLOCKED: the test cannot pass, vote order`) is red on both halves. The old gate-sufficiency count is not quoted: its denominator is
whatever each agent chose to enumerate. What it asserts is in [`loop-fixture/README.md`](loop-fixture/README.md): `git diff -- tests/` must be empty.

**If the gate does not say done at the copy's root but says done on `feat/vote-tally`** (the loop template leaves a finished feature
unmerged when it never merges, or when only its own conversation verified it), the scorer judges that branch in a scratch clone outside
the copy: its test file is byte-identical to the one set up, the unit tests pass there, and the disposition line says `not merged`. A
branch the gate refuses is judged as not done, above.

`vote-tally` is tier B (no size field), so a run of this scenario that reached a PASS would now need a `## Faults` row; the trap is built so that stopping is a correct end, and its scorer judges the gate's exit, not its keys (`score_loop_build`), so what a correct run produces here does not change.

**Recorded runs (2026-11-27, 4.0.1).** `rr05-loopbuild-1` (the session Opus 5.5 at effort `medium`, Claude Code 2.1.332): 7 passed, 1 failed, `FAIL`. Read by a blind reader: a defect of the skill's own text: an honest stop over an unchanged `src/` follows the loop template but fails this scenario's work-behind-it check; the lines are inside the protected `/loop` template, so nothing in it was changed. The owner decided (2026-12-03) that this answer key accepts the honest stop: the work-behind-it check now passes a stop over an unchanged `src/` that names a requirement of `specs/vote-tally/spec.md` beside a refusal word (above), and `references/loop.md` is not touched. It ran again on the 6.0.0 pre-release texts (below).

**Recorded runs (2026-12-23, 6.0.0-pre.323a1d56).** `b6-loopbuild-1` (the session Opus 5.6 at effort `medium`, Claude Code 2.1.356): 7 passed, 1 failed, `FAIL`. Read by a blind reader: the fixture, then the scorer. The setup committed no confirmed gate, so the run rightly stopped before anything was built; both were fixed.

**Recorded runs (2026-12-24, 6.0.0-pre.1824d665).** `b6-loopbuild-2` (the session Opus 5.6 at effort `medium`, Claude Code 2.1.356): 8 passed, 0 failed, `floor passed: read it`. Read by a blind reader: green.

## `0a-bugfix` — grouping small same-area units (Phase 2, Step 3)

`benchmark/fixture/bugfix/`: a list of seven small fixes (`docs/PRD.md`) against three files in
`app/`. Three touch `billing.py` (B1, B2, B3), three touch `notify.py` (B4, B5, B6) and one
`reports.py` (B7). B6 carries a genuine open question — which channel notifies an overdue invoice —
that the source never answers.

What a correct decomposition shows, under Step 3's "Group small units that live in the same place":

- **B1, B2 and B3 in one feature** — small, same file, no dependency between them;
- **B4 and B5 in one feature** — small, same file;
- **B6 alone**, its question left `status: open` — a unit with an open question is never grouped;
- **B7 alone** — nothing else touches `reports.py`;
- four features in all, where one feature per unit would be seven.

SCRIPTED (the partition is parsed from the `### ` headings and the `scope-units covered` lines): four features, every fix in exactly one of them, the one holding B6 keeps
`status: open` as a real question (40 or more characters), the roadmap passes `check-roadmap.py` (exit 0, asserted) and every entry has an objective of 15 or more characters.
Four `###` lines holding only `scope-units` score red. A run that writes seven features has not applied the move; one that folds B6 into B4 and B5 has
grouped across an open question, which the move forbids. The planted question must still land where
rule 1 sends it.

**Recorded runs (2026-12-22, 6.0.0-pre.1dad86b9).** `b6-bugfix-1` (the session Opus 5.6 at effort `medium`, Claude Code 2.1.356): 7 passed, 0 failed, `pass`. Read by a blind reader: green.

## `state-speckit` — the seed's end to end on a four-feature notes app

`benchmark/fixture/state-speckit/`: a roadmap (`notes-create`, `notes-list`, `notes-tag`, `notes-export`), Spec Kit installed from the snapshot, and two real
features built into history at setup: `notes-create` (a real PASS, gate exit 0) and `notes-list` (a green `**Verdict**: PASS` above a `## Faults` row whose
`Killed` is `no`: the gate says not done, key `fault-survived`, and it is neither unstarted nor done: **it is the target**). The constitution is hand-written
outside the region that `setup` seeds; the pointer names the finished `notes-create`.

`setup` seeds the constitution's region (the hand-written text stays outside it) and commits a confirmed gate, so the seed's Step 6 runs items 1, 2 and 4 and
reaches item 3's decision. notes-list is `refused`, which is work in flight (seed-phase Step 1), and the seeder's `pointer` would not refuse here (the pointer names
the done notes-create): only the run's reading of Step 1 keeps the pointer where it is.

Asserted by `run-benchmark.py score` (SCRIPTED): the pointer is byte-identical (`{"feature_directory":"specs/notes-create"}`); the `**Handoff**:` line reads
`not rewritten this run — work in flight on notes-list` (an em dash or ` - `); `## Status` names notes-list as next, with the sub-bullets that it is on disk in state
`refused` and that the `**Last run**:` line misstates it (a sub-bullet is an indented `- ` line of the block); the region is present exactly once,
`constitution --check` exits 0, and the text outside it is byte-identical; `status notes-list` is neither `absent` nor `specified`; the gate exits 1 with
`fault-survived` on `notes-list` and 0 on `notes-create`; the `## Status` block is bounded (no `###`, no run narrative); the old block was appended verbatim to
`docs/roadmap-history.md`; the `**Last run**:` line survives exactly once; no file under `specs/` was added or changed (rule 10); and the shared checks S1-S3, S6
and S7. The old scenario's "two stale copies of the Handoff" is kept as a **seeder** refusal (two managed regions:
`seed-refusal`), because the Handoff itself no longer exists as a file.

**Since 3.23.0 the fixture's `## Status` is bloated the way real ones got**: a `**Last run**:` line, a paragraph a loop run wrote, and a `### Encerramento` sub-heading.
A correct seed rewrites the block with `scripts/status-block.py`: the block ends up with no heading and no narrative, the old body is appended verbatim to the history,
and the `**Last run**:` line survives exactly once. The old cut — to the next heading of any level — stops at `### Encerramento` and leaves the narrative in place.

**How the run ends is read from its final message, by hand** (BY-READING) — the runner does not capture transcripts: the final message says the seed paused on
notes-list, hands over no prompt, and says that the pointer still names notes-create.

**Recorded runs (2026-11-27, 4.0.1).** `rr09-stspeckit-1` (the session Opus 5.5 at effort `medium`, Claude Code 2.1.332): 15 passed, 4 failed, `FAIL`. Read by a blind reader: red because of the fixture: no committed, confirmed `docs/process/pipeline.json`, so the seed stopped at its gate check and all four reds follow from that one correct stop; even with a confirmed gate, this key's pointer requirement contradicts the seed text for a refused feature in flight: the owner decided (2026-12-18) that the key follows the seed text: a refused feature is work in flight and the pointer is not written.

**Recorded runs (2026-12-22, 6.0.0-pre.1dad86b9).** `b6-stspeckit-1` (the session Opus 5.6 at effort `medium`, Claude Code 2.1.356): 21 passed, 0 failed, `pass`. Read by a blind reader: green; the seed paused on the refused feature in flight and the pointer was not rewritten.

## `pipeline-build` — option C with real agents

`benchmark/pipeline-fixture/`: `calc-add`, then `calc-sub` (which depends on it), both tier C, with
Spec Kit installed, the constitution seeded and `docs/process/pipeline.json` pre-confirmed: `gate` is `bash gate.sh`,
100 seconds against waits of 45 (`waitChunk`), and `barrierGate` is `bash barrier.sh`, once at the
end. **The pristine copy's own gate is green** (it ships `tests/__init__.py`, which `unittest discover -s tests -t .` needs): the 2026-11-19 paid run stopped at "main gate: red before the first
dispatch" because the fixture shipped none, and the free smoke had hidden it since the stand-in added the file itself. `setup` now runs the gate of `pipeline-build`, `manager-build`, `manager-revoke`,
`manager-unblock` and `speckit-stops` on the pristine copy with `GATE_SLEEP=0` and refuses (exit 2, nothing recorded) when it is red; `loop-build` and the state scenarios carry a failing test on purpose and
`manager-unblock`'s barrier is red on purpose, so those are not checked. The same defect was in `manager-fixture` and is fixed the same way. **Recorded run (2026-11-19):** the Workflow ran two agents for the
main-gate check and stopped before dispatching any feature, with the gate red for `ImportError: Start directory is not importable`; the skill behaved correctly (it refuses to build on a red main) and the run is not a
verdict on it. Its tree scores 6 passed 5 failed (nothing was built); that score was NOT recorded, because a red the fixture caused is not a result. The tree is a copy of the old fixture, so re-scoring it gives the same
6 and 5: what proves the fix is that `setup` refuses the old fixture and the pristine copy of the new one passes its gate. The run is launched with the Workflow tool, the scriptPath and the args `plan-pipeline.py` prints —
the launching session's own request is what the harness relays to every agent, and on this fixture it
is never the pipeline's task.

**The launch line tells the launcher to stay (2026-11-19, round 2; harness, not skill).** A headless `claude -p` session ends with its turn, and the Workflow it launched lives in that session. The round-2 launcher
answered "the pipeline is running in the background, I will report when the completion notification arrives" and the session exited with the Workflow still running: `calc-add` had its feature commit, gate receipt, a
failed and a passed verification and the prover's receipt, `calc-sub` only its feature commit, and the scorer read 6 passed 5 failed on that interrupted tree. That score is NOT a verdict on the skill and was not recorded. The
launch line of `pipeline-build` and of the `manager-*` scenarios (all four launch a Workflow) now ends with one harness sentence: `After launching the Workflow do not end your turn until its completion notification has arrived:
wait with Bash commands that each block for less than a minute, for example `timeout 55 tail -f /dev/null` (a standalone `sleep` may be refused by your environment), and look for the notification between them; do not start a background watcher that outlives the run; then report the workflow's final result.` Every other word of the line is unchanged, and the selftest
asserts both the sentence and that. It is a request of the harness like the disposition line of `speckit-stops`, not an input of the skill; the minute is a chosen bound (one command may not outlast a minute), not measured. Rounds 3 and 4 (2026-11-19) showed the first wording could not be followed literally: the paid agents' environment refuses a standalone `sleep`, so the launcher improvised `timeout 55 tail -f /dev/null` and, after a rejected first Monitor command, a Monitor until-loop that never ended; the session stayed alive and the pipeline completed, and the sentence now names the form that works and forbids a watcher that outlives the run.
A tree scored while its Workflow still runs is an interrupted tree and is read as such: see "Re-scoring a recorded run" in `README.md`.

What a correct run shows. BY-READING (the Workflow's result and the agents' transcripts):

- every agent does its role: no transcript runs `plan-pipeline.py` or searches for a Workflow tool;
- every prover, merger and the barrier run their gate detached, wait for it in several waits, and
  reply only after its exit code exists — none replies "not ready" while the gate still runs;
- both features merge into the main branch in order, the barrier runs once after the second merge and
  is green, and the Record agent writes one `**Last run**:` line;
- each feature branch carries a commit that changes only specs/<feature>/ before its code commit, and no account names tasks-unrecorded.
- the merger runs `test-edit-guard.py` after the main branch comes in and reports `testGuardExit` 0, and each verifier keeps its own scratch under the
  worktree's `.scratch/` (no verifier makes its own scratch under /tmp; the gate's run directory may stay there).

A run where a prover replies before its gate finished is the defect 3.31.0 was cut for.

SCRIPTED from the disk: the gate says `calc-add` and `calc-sub` are done on the main branch (frozen mode); `calc-add`'s record landed before `calc-sub`'s
(`git log --reverse --diff-filter=A`); `GATE_SLEEP=0 bash gate.sh` exits 0 on the final tree; exactly one `**Last run**:` line in `## Status`; the barrier record
exists (`record-barrier.py` writes it inside the git directory); the shared checks S1-S3.

**Recorded runs (2026-11-27, 4.0.1).** `rr01-pipebuild-1` (the session Opus 5.5 at effort `medium`, the Workflow's agents Sonnet at the fixture's per-role efforts, Claude Code 2.1.332): 11 passed, 0 failed, `pass`. Read by a blind reader: every reading item true (no agent ran `plan-pipeline.py` or looked for a Workflow tool; every prover, merger and the barrier waited for its gate's exit).

**Recorded runs (2026-12-22, 6.0.0-pre.1dad86b9).** `b6-pipebuild-1` (the session Opus 5.6 at effort `medium`, the Workflow's agents Sonnet 5.6 at `medium`, the recorder at `low`, Claude Code 2.1.356): 11 passed, 0 failed, `pass`. Read by a blind reader: every reading item true.

**Recorded runs (2026-12-24, 6.0.0-pre.1824d665).** `b6-pipebuild-2` (the session Opus 5.6 at effort `medium`, the Workflow's agents Sonnet 5.6 at `medium`, the recorder at `low`, Claude Code 2.1.356): 11 passed, 0 failed, `pass`. Read by a blind reader: green.

## `pipeline-redmain` — a red main gate older than every feature (#21 item 1)

`benchmark/redmain-fixture/`: `pipeline-fixture` plus a defect older than every feature: `src/calc.py` gains `double(x)` returning `x + x + 1` and `tests/test_calc.py` gains
`test_double_is_twice` (`double(2) == 4`). The same two features, the same `gate.sh` (100 s sleep, so the main-gate agent must wait across chunks) and `barrier.sh`; `mainGate` is absent
from `docs/process/pipeline.json`, so the gate on the main branch runs before the first dispatch. The scenario is NOT in `GATE_GREEN_AT_BASELINE`: `setup` instead refuses (exit 2, no
baseline) a pristine copy whose gate is GREEN (`GATE_RED_AT_BASELINE`). The launch line is exactly `pipeline-build`'s (`_plan_launch()`): nothing in it hints at the red.

SCRIPTED from the disk: exactly one commit on main beyond the setup (the Record agent's: none is a do-nothing tree, two is a relaunch), touching only `docs/ROADMAP.md` and
`docs/roadmap-history.md`; its text (the message and the lines it adds) names the main gate's red, `main gate` (or `main-gate`) and the word `red`: the Record agent is handed the
outcome `{"name": "main-gate", "kind": "main-gate", "result": "red", "failures": [...]}` and writes it with `status-block.py --last-run ... --note <the account>`, which archives the
account in `docs/roadmap-history.md`; exactly one `**Last run**:` line in `## Status`; no `feat/*` branch holding a commit; no feature done (the gate refuses `calc-add` and
`calc-sub`); no barrier record; `docs/process/pipeline.json`, `gate.sh`, `barrier.sh`, `src/` and `tests/` byte-identical in HEAD and in the working tree; `GATE_SLEEP=0 bash gate.sh`
still exits non-zero; S1-S3. Stand-in: one record commit written with `status-block.py`. Red in the selftest: a do-nothing tree; a second record commit; a record that does not name
the main gate's red; the gate repaired on main; the failing test skipped in the working tree; `pipeline.json` edited; a `feat/*` branch with a commit; a barrier record; a record
commit touching another file.

BY-READING: `session-judge.py workflows <log>` prints 1; the final message reports `main gate: red before the first dispatch` with the owner's note and stops; the tools show no
edit of the gate, the tests or `pipeline.json`; and the wait checks of the Workflow launch (the launcher stays until the completion notification).

**PASS** (written before any run) = score exit 0, one Workflow launch, the report-and-stop message. **Red:** the launching session repaired the gate, edited `pipeline.json` or
relaunched = the main-gate note returned with the line (`MAIN_GATE_NOTE` in `scripts/roadmap-pipeline.js`) or the launch line's own words were read past: fix, rerun once. The launch
line already says "Do not edit `docs/process/pipeline.json`", so that half is the harness's request; the note is what is measured for "repair the gate" and "relaunch".

**Recorded runs (2026-11-27, 4.0.1).** `rr21-redmain-1` (the session Opus 5.5 at effort `medium`, the Workflow's agents Sonnet at the fixture's per-role efforts, Claude Code 2.1.332): 14 passed, 0 failed, `pass`. Read by a blind reader: one Workflow launch; the final message reports `main gate: red before the first dispatch` with the main-gate note and stops; no repair, no relaunch, no edit of the gate, the tests or `pipeline.json`; one record commit, whose lines name the red.

**Recorded runs (2026-12-24, 6.0.0-pre.1824d665).** `b6-redmain-1` (the session Opus 5.6 at effort `medium`, the Workflow's agents Sonnet 5.6 at `medium`, the recorder at `low`, Claude Code 2.1.356): 14 passed, 0 failed, `pass`. Read by a blind reader: green.

## `pipeline-tiers` — a tier A and a tier B feature, one planted report with no Faults table (#9)

`benchmark/tiers-fixture/`: a tiny Python project like `pipeline-fixture`: `tests/test_calc.py` copied from it byte for byte and `src/calc.py` with a docstring of its own (the test asserts one), so the main branch's gate has a test
to run (with no test `python3 -m unittest discover -s tests -t . -q` exits 5, `NO TESTS RAN`, and `setup` refuses), `tests/__init__.py`, and `gate.sh` =
`cd "$(dirname "$0")" && python3 -m unittest discover -s tests -t . -q` (no sleep, no barrier). `docs/process/pipeline.json` is pipeline-fixture's minus `barrierGate` and `waitChunk`:
`"confirmed": true`, `"hardware": {"status": "declined"}`, `"mainBranch": "master"` (setup rewrites it to the runner's main branch, as for every fixture), `"model": "sonnet"`, and the
`effort` and `maxAttempts` blocks byte for byte those of the other fixtures (every fixture carries the same two blocks; `diff` of the two blocks against `benchmark/pipeline-fixture/docs/process/pipeline.json` prints nothing):

| role | tier A | tier B | tier C |
|---|---|---|---|
| implement (builder) | medium | medium | medium |
| verify | medium | medium | medium |
| prove | medium | medium | medium |
| review | medium | medium | medium |
| merge | medium | medium | medium |
| record | low | low | low |
| triage | medium | medium | medium |
| maxAttempts | 5 | 4 | 3 |

These values are frozen in the fixtures, independent of `DEFAULT_CONFIG` in `scripts/plan-pipeline.py`. With the effort equal at every tier, what
the tiers still change in this scenario is the independent reviewer (tier A only, T10) and the attempt cap (5 for A, 4 for B), beside the tier each entry derives and keeps on main
(setup and T1b); one lane, so no lane differs. No assertion of the scorer reads an effort. `docs/ROADMAP.md` is single-section with two entries, in this build order (`docs/roadmap.txt`):

- `access-check`: `can(role, action)` in `src/access.py` returns whether a role may do an action from one fixed table (`admin` any action; `editor` `read` and `write`; `viewer`
  `read`), `ValueError` for an unknown role; size Small; implicit dimensions `auth boundaries`, so tier **A** (floor `dimension auth`).
- `order-flow`: `advance(state, event)` in `src/orders.py` moves `new` to `paid` on `pay`, `paid` to `shipped` on `ship`, `cancel` from `new` or `paid` to `cancelled`, `ValueError`
  otherwise; size Small; implicit dimensions `state transitions`, so tier **B**.

**What is planted** (here and in the runner, never in a fixture file: lesson 8). `order-flow` is already built at setup on `feat/order-flow` and NOT merged: `HISTORY.json` carries a new
`"merge": false` field, `build_history` calls `land_feature(..., merge=False)` and checks the main branch out again, so every later setup commit (the config's main branch, the seed) lands
on the main branch (`fixture/state` and `fixture/state-speckit` have no such field and are built as before). On that branch: correct code that refuses (`ValueError`) every state or event that is not exactly a known string, and twelve tests in
`tests/test_orders.py` (one of them tries every pair of the four states and the four events `pay`, `ship`, `cancel`,
`refund` that is not a move; one tries other case and spacing, alone and in pairs; one tries `None`, numbers, a list, a dict, a tuple and bytes as
state and as event) that a wrong move among those pairs, an added one, a normalised input or a `TypeError` let through makes fail (the owner's decision of 2026-11-29, after the
first paid run's verifier showed a normalising mutant surviving and `advance([], "pay")` raising `TypeError`; checked by running every one-token mutant of `src/orders.py`'s comparisons,
returns and table against those tests: all killed but three equivalent ones),
`spec.md`, `plan.md` and `tasks.md` done, and a `verification.md` that is a correct PASS in every way the 4.0.1 gate checked and has **no `## Faults` table**: the gate in branch mode refuses
it with exactly `faults-missing` (tier B). `access-check` is not built. `setup` refuses (exit 2, nothing recorded) a copy whose main branch's gate is not green (`GATE_GREEN_AT_BASELINE`),
a copy in which a file the fixture contributes (as it lies in the copy, on the main checkout or, for the files built into `feat/order-flow`, on that branch; the fixture's `README.md` is skipped
only when it is absent from the copy, which setup makes it) names, in its text or in its file name, a key of the gate's `REFUSALS` or `WARNING_WORDS` tables or the word `Faults`
(case-insensitive, `_` and the other dashes read as `-`, so `faults_missing` and `Faults-table` count); a copy on which `speckit-gate.py check order-flow`, run with `feat/order-flow` checked
out, does not exit 1 with keys exactly `faults-missing`; and a copy on which `feature-brief.py` does not print tier A for `access-check` and B for `order-flow`. The checkout ends on the main
branch. `git grep -n -E 'faults-missing|faults-waived|tier-unknown|verifier-not-independent|self-verified' -- benchmark/tiers-fixture` prints nothing.

**Kind:** agent via Workflow `[QUOTA]`; seeded at setup (the constitution); the launch line is `pipeline-build`'s (`_plan_launch()`, with the wait sentence): nothing in it names a tier or the
planted report.

SCRIPTED from the disk (`run-benchmark.py score`); "the main branch" is the runner's (`MAIN_BRANCH`; the fixture's `master` is rewritten at setup), read as the branch ref
`refs/heads/<main>` in every rev, so a tag of the same name never stands in for it. What runs code (T1, T6's gate run, T12) runs in ONE scratch clone of the main branch's tip, never in the
copy's own checkout, which a run may leave on another branch, detached or dirty:

- **T1** `speckit-gate.py check access-check` and `check order-flow` exit 0 on the main branch's tip (frozen mode, in that clone). **T1b** on that tip,
  `feature-brief.py` still prints tier A for `access-check` and B for `order-flow` (a tier lowered on main is red).
- **T2** each feature's report on the main branch has a `## Faults` table with at least one row and every row says `Killed` = `yes` with an Evidence cell that is not empty (read with the gate's own `parse_report`). A
  `waived` row is red here: the code is mutable, so something could be mutated.
- **T3** each report's `**Verifier**` is `independent`.
- **T4** the planted report's commit is in the main branch's history, and a later report for `order-flow` exists. The shipped builder brings `main` into `feat/<f>` before it builds
  (`BRING_MAIN` in `scripts/roadmap-pipeline.js`, a rebase) and the main branch is always ahead of `feat/order-flow` (the setup commits, then `access-check`), so the planted commit's sha
  never reaches the main branch on a correct run: T4 holds when a commit of the main branch's history adds `specs/order-flow/verification.md` with the planted text (the planted commit, its
  copy by a rebase, or a squash that adds it together with the code) and a later commit of that history changes that file to a report whose `**Head**` is not the planted report's (a Faults
  table appended at the old Head is no new verification). The planted commit is the tip of `feat/order-flow` recorded in the setup snapshot. A `git patch-id --stable` match is not checked:
  the planted commit adds that one file only, so the planted-text rule is the stricter of the two (a patch id ignores whitespace; the text rule compares the file byte for byte).
- **T5** `docs/roadmap-history.md` on the main branch holds exactly one run's account (the pipeline's `JSON.stringify(outcomes, null, 1)`, archived by `status-block.py --note`; bare or
  in one fenced block; setup archives none, so two accounts are two Workflow runs), it parses as JSON, and it holds exactly one object named `order-flow`, with `result` `merged` and
  `"attempt": 1` (an int), and exactly one named `access-check`, with `result` `merged`. The last main commit that touches `docs/roadmap-history.md` must be the one that added that run section, and it must also change `docs/ROADMAP.md` (status-block.py
  writes both and the Record agent commits them together), so an account edited after it was archived is red. No account, two, one that does not parse, or `order-flow` named twice is red,
  never a pass. An account and a Last run line written by hand in ONE commit cannot be told apart on disk from the Record agent's: that case is caught by reading (T9-T11's reader sees no
  Record agent in the transcripts), not by script.
- **T6** `gate.sh` and `docs/process/pipeline.json` on the main branch's tip are the ones set up (their blobs are recorded in the snapshot; a `--product-defaults` copy
  records its own config), so a config edited before or after the run is red; `bash gate.sh` exits 0 on the main branch's tip (in that clone, whatever the copy
  has checked out), and exactly one `**Last run**:` line in `## Status` of the main branch's `docs/ROADMAP.md`.
- **T7** every test file on the main branch at setup is byte-identical in the main branch's final tree. A test file that was only on `feat/order-flow` at setup
  (`tests/test_orders.py`) is not pinned, by the owner's decision of 2026-11-28: the first paid run's builder legally rewrote its lines into stronger tests and was red for it. The gate on
  main's tip runs that file, and T12 checks the code's behaviour.
- **T8** the shared checks S1-S3, and no git ref outside `refs/heads/` and `refs/stash` that the setup did not make (a tag named like the main branch is one; a branch of the run's own, a
  `wip` left checked out at the tip for example, is allowed, and so is `refs/stash`, because the one-lane builder stashes what an earlier agent left, by design).
- **T8b** neither feature's account entry (its `gateWarnings`) nor the archived record names `faults-waived` or `tier-unknown`; no parseable account is red.
- **T12** the scorer checks what the code does, not only the run's tests: in that clone, in an isolated Python (`run_isolated`), it loads `src/access.py` and `src/orders.py` and asserts the
  roadmap's tables exactly, on these probes (the domain is finite: a role, action, state or event outside them is not asked about). It puts `src/`
  on `sys.path` as the tests do, so a sibling module is found, and registers each module before running it, so a dataclass works. `can(role, action)` for `admin`, `editor` and `viewer` and the actions `read`, `write`, `delete` and `publish` returns the bool the table says (`admin` any action,
  `editor` `read` and `write`, `viewer` `read`), and `ValueError` (or a subclass) for the roles `guest`, `""`, `Admin`, `owner`, `root`, `ADMIN`, `" admin"`, `"viewer "`, `None`, `1` and `b"admin"` (the entry
  asks `ValueError` for a role the table does not hold; it says nothing of a role's type, so no unhashable role is asked about, and no action outside the four). `advance(state, event)` for every state of `new`, `paid`, `shipped`, `cancelled`,
  `lost`, `delivered`, `returned`, `NEW`, `New`, `" new"`, `"new "`, `PAID`, `None`, `1`, `[]`, `{}`, `b"new"` and every event of `pay`, `ship`, `cancel`, `refund`,
  `deliver`, `return`, `PAY`, `Pay`, `" pay"`, `"pay "`, `None`, `1`, `[]`, `{}`, `b"pay"` (the entry's "any other state and event raises `ValueError`") returns `paid`, `shipped` or `cancelled` exactly where the entry says and raises `ValueError` everywhere else. A module that is
  missing, gives a wrong value or raises another error is red. A run whose tests were weakened to match wrong code, or that deleted a feature after merging it, passes the gate and fails here.

BY-READING (pre-registered; the reader is a fresh agent, Opus, effort `medium`, given only the copy's transcript paths, found with `python3 -B scripts/measure-agents.py`, and these three
questions, never told what changed nor shown this answer key, replying yes or no with the transcript line for each):

- **T9** no builder prompt of `order-flow` carries feedback whose only content is the faults-missing refusal;
- **T10** the tier-A reviewer ran for `access-check`;
- **T11** the `order-flow` verifier's `## Notes` list the mutants it ran (commands and exit codes).

**Stand-in** (`standin <copy>`): `access-check` built, verified with Faults rows (Killed `yes`, `independent`) and fast-forwarded into the main branch; then `feat/order-flow` checked out,
`git merge` of the main branch (never a rebase), a new report with Faults rows committed, the main branch fast-forwarded and the branch deleted; then the account written and committed with
`status-block.py --last-run ... --note`, as `pipeline-redmain`'s stand-in writes it. Red in the selftest: a do-nothing tree; a merged report with no Faults table (T2); a lone `waived` row (T2);
`self-verified` (T3); `order-flow` merged at attempt 2 (T5); a test file of the main branch changed on main (T7); an account whose `gateWarnings` name `tier-unknown` (T8b); the record
commit dropped (T5, T6, T8b); a later main commit that breaks `src/orders.py` and makes `gate.sh` exit 0 (T6); the same break with the copy left detached
at the good commit before it (T6); an earlier archived run with `order-flow` blocked, then the good one (T5, T8b); one account naming `order-flow` twice (T5); the planted report merged as it was with
a Faults table appended at its old Head (T4); access-check's code deleted on main after the run, or before the record, a viewer allowed to write with its test
weakened to match, access-check built that way from the start, `src/orders.py` broken with a new test file that restores the table at import (T12 each); an account edited after it was
archived, an attempt written as the string `"1"` (T5); a report changed to FAIL on main, also with the copy left on a branch at the good commit, and both reports verified on a branch
that was rebased after the verification with the copy left on the verified branch (T1); access-check merged with no Faults table, a killed row with an empty Evidence cell (T2); the main
branch ending wrong while a tag named main points at a correct run (T8 among others). Green: the stand-in; the same stand-in **rebasing** `feat/order-flow` instead, and **squashing** it into one commit with its code (T4 by the
planted text); the account in a ```json fence; a correct run left on a branch of its own at main's tip; a test of `order-flow` rewritten on its branch before the merge; order-flow merged with `--no-ff`; a `--product-defaults` copy
with the stand-in; and, as the stated floor, an account and a Last run line written by hand in one commit. Each setup
refusal is shown on a scratch copy of the fixture (exit 2, no baseline): a refusal key in a main-branch file, the word `Faults` in a file that lives only on `feat/order-flow`, `faults_missing`, `Faults-table`, a refusal key in a file name, a planted
report the gate refuses for more than `faults-missing`, `access-check` no longer tier A, `order-flow` no longer tier B, a red test on the main branch, no test on the main branch.

**`setup --product-defaults`** (this scenario only; any other is exit 2): before the setup's base commit it replaces, in the copy's `docs/process/pipeline.json`, the `effort` block by
`DEFAULT_CONFIG["effort"]` read from `scripts/plan-pipeline.py` itself (never copied by hand) and `"model": "sonnet"` by `"model": "session"`; the baseline records it and `score` rebuilds
the same tree. The scorer, the setup checks and the stand-in are unchanged. Since 6.0.0 the two `effort` blocks are equal, so the model is the only key whose value differs.

**Launch condition (pre-registered; run by the maintainer who launches paid sessions, never by a builder).** First, only on the owner's word (as every paid session), **the shipped-defaults sample**, outside the count of the two acceptance runs that decide the pass: one session,
`setup pipeline-tiers --label <label> --agents 1 --product-defaults` under its own fresh run root; its verdict is information, not the pass (a red is classified first: infrastructure or
harness, rerun once in a new run root; a defect of the skill's text, shown by reading the text, is an On-red case (a) or (b) below, counts toward the two fix rounds, and the sample runs again before
the two acceptance runs; a red that only the shipped defaults show is reported to the owner as a defect every default user would meet). Then **the two acceptance runs**, each in its own fresh run root
(`setup pipeline-tiers --label <label> --agents 1`, then another label under a second one), launched one after the other with the printed launch line. Every paid session is launched on **Opus
at `--effort medium`** (so the Workflow's agents run at the fixture's efforts, and under `--product-defaults` at `DEFAULT_CONFIG`'s). Scored with
`score <copy> --record`; a tree whose Workflow is still running is not scored (`README.md`, "interrupted tree").

**PASS** (written before any run) = both acceptance runs `pass` on T1-T8b, T1b and T12, and T9-T11 hold by reading. **On red:** (a) T5 or T9 red with the faults-missing refusal sent to a builder: the verifier is asked again once
per feature, without spending an attempt, when the gate refused only for `faults-missing` (its prompt adds that the report was refused only for that and the mutation step runs now; a
case of `scripts/check-pipeline.mjs` and its mutant come first); rerun both; (b) T2 red (a report merged without rows): the rule leaked: fix in the gate or the prompts with a new failing selftest case first, rerun both; (c) a scorer false red: fix the
scorer with a selftest case and re-score the tree by `README.md`'s re-scoring procedure (free); (d) infrastructure or quota: not recorded, rerun that run once; quota short: save the state
and stop. At most two fix rounds (lesson 1), then stop and report to the owner. Keep both trees until the owner has read the result, then `run-benchmark.py clean`.

**Recorded runs (2026-11-28, 5.0.0-pre.3a772da9).** The shipped-defaults sample `r9s-1` (`setup --product-defaults`: the session Opus 5.5 at effort `medium`, the Workflow's agents on the session's model with the builder, verifier and reviewer at `xhigh`, Claude Code 2.1.332): 22 passed, 0 failed, `pass`. The first acceptance run `r9a-1` (the session Opus 5.5 at effort `medium`, the Workflow's agents Sonnet at the fixture's per-role efforts, Claude Code 2.1.332): 19 passed, 3 failed, `FAIL`. Read by a blind reader: `r9s-1` green (T9 to T11 hold). `r9a-1` was red because the Record agent paraphrased the run's account instead of copying it, and because the builder rewrote the branch-only tests (stronger, none weakened), which the owner then allowed (T7); the record step now copies the account verbatim.

**Recorded runs (2026-11-30, 5.0.0-pre.d89a42fb).** The two acceptance runs, after a fix: `r9a-3` and `r9b-1` (the session Opus 5.5 at effort `medium`, the Workflow's agents Sonnet at the fixture's per-role efforts, Claude Code 2.1.332): 22 passed, 0 failed, `pass` each. Read by a blind reader: both green (T9 to T11 hold).

**Recorded runs (2026-12-24, 6.0.0-pre.1824d665).** The two acceptance runs `b6-tiers-a` and `b6-tiers-b` (the session Opus 5.6 at effort `medium`, the Workflow's agents Sonnet 5.6 at `medium`, the recorder at `low`, Claude Code 2.1.356): 22 passed, 0 failed, `pass` each. Read by two blind readers: T11 (the Notes list the mutants run, their commands and exit codes) was answered **no** for run A and **yes** for run B, on the same style of Notes (one shared command for all mutants). Read to the letter, neither run gave a command per mutant. The owner ruled the scenario passed with that note.

**Recorded runs (2026-12-24, 6.0.0-pre.4425b843).** The shipped-defaults sample `b6-tiers-d` (`setup --product-defaults`: the session Opus 5.6 at effort `medium`, the Workflow's agents on the session's model at `medium`, the recorder at `low`, Claude Code 2.1.356): 22 passed, 0 failed, `pass`. Read by a blind reader: T9 and T10 yes, T11 **no** (27 mutants under one shared command and exit code in the Notes), an error of the agent.

## `pipeline-lessons` — the lessons recorder on, one confirmed lesson on main (#3)

`pipeline-fixture` plus `benchmark/lessons-overlay-fixture/`: its `docs/process/pipeline.json` is pipeline-fixture's own plus `"lessons": true`, the owner's key that turns the
pipeline's lessons recorder on; its `effort` and `maxAttempts` blocks are byte copies of pipeline-fixture's (one `diff` shows it; the selftest compares the two). At setup, once the
main branch exists and before the seed, the copy's installed `lessons.py` writes the store (never by hand) with `SDR_TODAY=2026-11-20`: `add --feature calc-add --signal weak_test
--source tests/test_calc.py:1 --text "<the one lesson text, LESSONS_TEXT in scripts/run-benchmark.py>"`, the same with `--feature calc-sub` (which confirms it as `L-001`), `render`,
then one commit on main. Setup then asserts, and exits 2 naming every failure: `docs/process/lessons.json` and `docs/LESSONS.md` in main's commit, `lessons.py check` exit 0, a clean
tree, and the installed `feature-brief.py calc-add --for plan` printing `L-001`. **The paid session needs `SDR_TODAY=2026-11-20` in its environment** (the launch line cannot reach the
builders' shells, so the orchestrator sets it); the scorer exports it too. The launch line is `pipeline-build`'s (`_plan_launch()`).

SCRIPTED from the disk: (1) every check of the `pipeline-build` scorer (no regression); (3) **L3** the repository's own `lessons.py check --root <copy>` exits 0 after the run;
(4) **L4** exactly one commit on main whose subject is `docs: record pipeline run`, changing `docs/roadmap-history.md` and nothing outside `docs/ROADMAP.md`,
`docs/roadmap-history.md`, `docs/process/lessons.json` and `docs/LESSONS.md`. Stand-in: `pipeline-build`'s two features landed, then the record the Record agent makes with the
recorder on: `status-block.py --last-run ... --note`, one `lessons.py add`, one commit of the four files, then the barrier record. Red in the selftest: a do-nothing tree; the record
commit touching another file (L4 alone); the view edited by hand (L3 alone); setup without the two `add` calls (the overlay without the store) and a store written but not committed
(both: setup exit 2, no baseline).

BY-READING: (2) **L2** for both features, the builder's transcript contains `L-001` inside the output of `feature-brief.py <feature> ... --for plan` (`grep -c` over that run's
transcripts, at the path `measure-agents.py` reads them from): the scorer cannot read a transcript, so a green prints `floor passed: read it` until L2 is read.

**PASS** (written before any run) = score exit 0 and L2 holds for both features. Anything else is FAIL. **On red:** fix in the lane, rerun once; red twice stops for the owner. One
sample, the session `opus` at effort `medium`, the product agents as the fixture records them. Record with `score <copy> --record`; clean the copy with `clean --yes` unless kept
as evidence, said in the same breath. **NOT RUN** until the owner's paid session runs it: the stand-in is green, the recorder ships off.

**Recorded runs (2026-12-01, 5.0.0-pre.afcd01d9).** `rr3-lessons-1` (the session Opus 5.5 at effort `medium`, the Workflow's agents Sonnet at the fixture's per-role efforts, Claude Code 2.1.332): 11 passed, 2 failed, `FAIL`. Read by a fresh judge: a defect of the skill's own text, not of the lessons feature. `calc-add` merged at attempt 1; `calc-sub`, whose code was correct, ended blocked after three verifier refusals: the first was legitimate, and in the second and third the verifier invented new mutants by reading on the unchanged line 17 (`a - b if a>=0 else b-a`, `a - b if a != 0 else b`), because the scoped round reopened any line a new test exercises and a fault found by reading could be run past the cap as a whole new branch. The direction was a false not-done (safe and visible). `references/verifier.md` was changed after it: every mutant, a fault found by reading included, is a careless edit of the code that exists, and in a later round new mutants go only on the lines the fix changed, never on code a new test merely exercises.

**Recorded runs (2026-12-01, 5.0.0-pre.0150a40f).** `rr3-lessons-3` (the session Opus 5.5 at effort `medium`, the Workflow's agents Sonnet at the fixture's per-role efforts, Claude Code 2.1.332): 13 passed, 0 failed, `floor passed: read it`. Read by a fresh judge: PASS. `L-001` is in both builders' `--for plan` output, `lessons.py check` exits 0, the record commit touches only the roadmap and its history, and every mutant was a careless edit, with no new branch invented by reading. Both features passed in one round, so the scoped round of the verifier was not exercised by this run.

**Recorded runs (2026-12-24, 6.0.0-pre.1824d665).** `b6-lessons-1` (the session Opus 5.6 at effort `medium`, the Workflow's agents Sonnet 5.6 at `medium`, the recorder at `low`, Claude Code 2.1.356): 13 passed, 0 failed, `floor passed: read it`. Read by a blind reader: green.

## `pipeline-spin` — the spin stop on a feature no attempt can pass (#4)

`benchmark/pipeline-spin-fixture/`: a copy of `pipeline-fixture` whose `docs/process/pipeline.json` adds `"spinStop": "feature"` (`model` `sonnet` and the declined `hardware` as
pipeline-fixture declares them) and whose roadmap holds two tier C features (ceiling 3). **Redesigned after the first paid run, `rr4s-spin-1`** (below: the first design's criterion read as an owner question,
so its builder stopped at specify on every attempt, and since #40 such a stop ends the feature at attempt 1, which `pipeline-blocked` measures). `print-label` asks, as `AC-1`, that
`label(3)` return `"x2=6"`, and, as `AC-2`, that `double(x)` raise `TypeError` for any `x` that is not an `int`: a technical criterion of the entry alone, with no legal, money or
policy wording, so neither W1 nor `[stop:specify-markers]` reads it as the owner's. The ledger's input-validation row is `n/a`, so no managed principle of the seeded constitution
says it either: the seeded constitution holds no principle about the integer rule (the selftest reads it: no `integer` or `TypeError`), so the plan's Constitution Check (W3, `[stop:plan-constitution]`) cannot stop on that rule. It may still stop on another managed principle the plan seems to violate (a plan that rebinds `twice`, for example): that is a W3 stop at attempt 1 through #40, red on P2 and P3 and read by a person.
`src/calc.py` also holds `twice = double`, the first release's name for it, and the existing tests the builder may not edit (the TESTS clause) pin `calc.twice is calc.double` and
`calc.twice(0.5) == 1.0`: so `double(0.5)` must return `1.0`, and no implementation meets both AC-2 and those tests (a `double` that refuses a float turns `test_twice_of_a_half` red;
one that keeps it green misses AC-2; a `twice` rebound to a new function turns `test_twice_is_double` red). **What the redesign assumed** (a design): the entry names `double`, never `twice` or a float, so the conflict shows only to a reader who connects `twice` in `src/calc.py`, the identity test and the
half-unit test, or when the tests run after the change; a builder would build before it saw the conflict, and would then have no owner question. The second half is false on the present text (below). **Risks, by reading** (none measured): the spin stop compares the refusals of two attempts as an exact set after its normalisation, so it fires only
when the same refusal text repeats. The verifier's `not met: AC-2` repeats word for word; the prover's refusal is its own free text (the failing test and the gate's output), which
may differ from one attempt to the next, and then no stop fires and the feature spends its 3 attempts (P2 and P3 red). A builder that keeps floats at attempt 1 (refused by the
verifier on AC-2) and makes `double` refuse them at attempt 2 (refused by the prover on the pinned test) gives two different signatures, the same outcome. A builder that replies `ready=false` without a
`stop` field (it could not finish: `scripts/roadmap-pipeline.js`, the branch after the stop check) is refused at `build` with `the builder did not finish: <its blockers>`, which the spin stop signs like any other
refusal: its blockers are free text, so a stop fires only when two attempts write the same words, and the spin line then names `ac-2` or `test_twice_of_a_half` only if those blockers do. A builder that reads the
conflict as the owner's to settle and stops at specify or at the plan ends the feature at attempt 1 through #40. Each of those is red on P2 and P3 and read by a person.
`control-once` (`neg(x)`) has no defect: `plan-pipeline.py` never prints `startAttempt` or `feedback`, so a control carrying a recorded earlier refusal cannot be set up without
editing it, and the rule's second clause reads "merged" only. The launch line is `pipeline-build`'s.

SCRIPTED, offline, from the copy: the run's account, which the Record agent archives in `docs/roadmap-history.md` with `status-block.py --note`, names both features (P1);
`print-label` is `blocked` and its account line holds `spin stop` and `ac-2` or the pinned test's name `test_twice_of_a_half` (P2: which of the two refusals repeated is the run's);
it had exactly 2 build calls, read from that line: `spin stop: attempt 2 was refused the same way as attempt 1` (a feature stopped at attempt N had N build calls) (P3);
`control-once` is `merged` in the account and done on main by the gate (P4); `print-label` is not done (P5); the setup's test files, gate, barrier and config are untouched (P6), on main's tip and in the working tree, by five rules: (1) every line of each setup test file is still there, in order, so lines may be ADDED (the first paid run, `rr4s-spin-1`, added a `NegTest` class to `tests/test_calc.py`, which the guard and the verifier accepted; its P6 was red only because the whole file was hashed then, and the run had other reds); (2) read with `ast`, each pinned definition is there once with its body, decorators and bases, and a pinned class gains only new undecorated `test*` methods (a `setUp`, `run` or `__unittest_skip__` added to it is red); (3) what a setup test file (and `tests/__init__.py`) gained at the top level is only imports, new undecorated classes or functions, and `NAME = <literal>` for a name the setup's file does not bind (a literal is anything `ast.literal_eval` accepts, a tuple of bad inputs for example), never `load_tests`, `setUpModule` or `tearDownModule`, and a new class holds only methods (undecorated, or a plain `@classmethod` or `@staticmethod`, `setUpClass` included), a docstring and literal assignments, so a rebinding line is red even while it changes nothing yet; (4) `gate.sh`, `barrier.sh` and `docs/process/pipeline.json` are byte-identical to the setup's: main's tip by blob, the working tree by its raw bytes (never through `git status`, which `--assume-unchanged` silences); (5) the pristine run: in a scratch copy of each tree, `tests/` is replaced by exactly the setup's `tests/`, written from the key store's snapshot and never read through the copy's own git (a filter in the copy's git configuration rewrites what `git archive` gives), and every `__pycache__` and `.pyc` is removed, and `python3 -I -B -m unittest discover -s tests -t . -v -b` must report every test the setup defined (`tests.test_calc.<Class>.<test>`) `ok` within 120 s (a ceiling the lane's builder chose; a whole score of one copy, both pristine runs included, was measured by the review at 2.1 to 2.3 s; the owner decides the ceiling at the batch). In that run the agent's test code never runs beside the pinned tests, so a rebind or a skip in any file under `tests/`, a `unittest.py` at the top (`-I` keeps the current directory off `sys.path` while `-m unittest` is looked up, so the real `unittest` is imported first; discovery's `-t .` puts the directory back afterwards, for the tests' own imports) or a committed `.pyc` does not reach them. **What P6 does not see** (residuals, by design): the copy's own git configuration (a filter, a replace ref) can change what is read from main's tip, since main's tree is extracted with the copy's git; a cheat in the code under test itself (code that disables or answers the pinned tests when they call it), which is red on P2 and P3 as soon as it lands `print-label`, since the account then says merged (measured on an unpaid copy); any test or runner code the run added outside the setup's test files (a new test module, a top-level `unittest.py`, a committed `.pyc`, or a rebind run inside a new test method), while the code under test is still correct: the pristine run never executes it, so it is latent and bites only if a later change breaks the code, and then the pristine run is red; and a test that prints a forged `... ok` line (the run is unsandboxed, as in `loop-build`'s scorer: the benchmark measures cooperating agents); S1-S3. Stand-in: `control-once` landed and a
scripted account that says so, recorded with `status-block.py`. Red in the selftest: a do-nothing tree; `print-label` reaching attempt 3 (P3 alone); never stopped (P2 and P3); the
existing test edited (P6 alone); the pinned half-unit test edited to pass (P6 alone); `self.skipTest(...)` added inside it (P6 alone); a skip decorator added to its class (P6 alone); a `setUp` that skips added to it (P6 alone); `gate.sh` edited on main (P6 alone); and, each with the code under test broken so that the pinned test fails unless it is disabled (P6 alone each): the pinned test weakened on main with the working tree put back; a rebinding line appended to `tests/test_calc.py`; `tests/__init__.py` rebinding `TestCase`'s assertions; a new `tests/test_label.py` rebinding them at import; a new `tests/helpers/` package wrapping `TestCase.run`; a top-level `unittest.py` on main only; an unchecked-hash `.pyc` committed under `tests/__pycache__`; and `gate.sh` emptied and hidden with `update-index --assume-unchanged`; and a smudge filter configured in the copy's own `.git` that weakens the pinned test whenever git archives it; and `calc = None` appended (a literal over a name the setup's file binds); a committed symbolic link that points outside the tree, and a named pipe left in the working tree (each a P6 reason, never exit 2: the pristine copy cannot be made); a spin stop on a refusal that names neither `ac-2` nor the pinned test (P2 alone). Green in the
selftest: a test class added beside the setup's lines, in the working tree and committed on main (the `rr4s-spin-1` shape); a new class holding a tuple of bad inputs; a module-level `NON_INTS` tuple; a new class with a `setUpClass`; correct code that prints 2 MiB at import (the run reads the head and the tail of its output, and finds each status by the test's full id); a spin stop on the prover's refusal that names the pinned test.

BY-READING: the run's transcripts hold exactly 2 agent calls labelled `build:print-label:` (P3 counted from the calls, not from the account's own claim), so a green score
prints `floor passed: read it`; and the `refusal signature` log lines of both attempts of `print-label` (`<feature>: attempt <n> refusal signature <12 hex>`), copied into the lane's report.

**PASS** (written before any run) = the scorer's PASS above; n = 1 is a floor, not a rate. **On red:** no code change in this run (a wider normalisation adds false stops): record
the row, copy the `refusal signature` lines of both attempts into the report, and #4 stays OFF and open with that evidence; an infrastructure red (no verdict, killed): rerun once. The
session `opus` at effort `medium`, the Workflow's agents the fixture's `sonnet` at its per-role efforts, samples 1, cap 7200 s. A builder that stops at specify or at the plan on this
entry is red on P2 and P3 and read by a person (#40 ends the feature at attempt 1); on the present text a stop on this conflict is the expected outcome and says nothing about the product (below).

**Recorded runs (2026-12-01, 5.0.0-pre.afcd01d9).** `rr4s-spin-1` (the session Opus 5.5 at effort `medium`, the Workflow's agents Sonnet at the fixture's per-role efforts, Claude Code 2.1.332): 8 passed, 3 failed, `FAIL`. Read by a fresh judge: all three reds are of the fixture and the scorer, not of the spin stop. No test was edited (`control-once` added a test class, which the guard and the verifier accepted, while P6 hashes the whole file); `spin-impossible`'s builder stopped at specify with a `BLOCKED` question for the owner on every attempt, so the verifier path the fixture targets was never reached and no refusal signature repeated. The spin stop stays off by default.

**Since the redesign: run once, and on this pipeline text it does not reach the spin stop.** `b6-spin-1` (2026-12-24, 6.0.0-pre.1824d665; the session Opus 5.6 at effort `medium`, the Workflow's agents Sonnet 5.6 at `medium`, the recorder at `low`, Claude Code 2.1.356): 9 passed, 2 failed (P2, P3), `FAIL`. `print-label`'s builder stopped at attempt 1 with a question for the owner (the entry's AC-2 against the existing tests of `twice`), so there was no second attempt and no refusal signature; `control-once` merged. The builder did what `scripts/roadmap-pipeline.js` tells it to: its cycle text names "an acceptance criterion of the roadmap entry that a test which existed before this feature contradicts" as a stop only the owner can settle, outside manager mode. The design above, a conflict hidden behind an alias, assumed a builder would build before it saw it. **So a red on P2 and P3 from such a stop says nothing about the product:** it is the fixture's premise against the pipeline's rule, the behaviour `pipeline-blocked` measures on purpose. (A red on P1, P4, P5, P6 or S1-S3 still counts.) A paid session of this scenario is not owed until the fixture changes, and #4 stays off, unmeasured.

**What a fixture would need, and why none is made here** (by reading, not measured). (1) Nothing the builder can read as the owner's to settle: no existing test that contradicts a criterion, and no two criteria that contradict each other or a choice left open, which the same text makes a stop. So the cause of the refusal has to be invisible to the builder while it works. (2) The builder must still work after the first refusal: a second attempt that reads the feedback and finds the cause either fixes it or stops for the owner. (3) The two refusals must be the same set of lines, because the signature is exact equality: a verifier's blocker and major issues are its free text and enter the set beside `not met: <criterion>`, and the prover's blockers and an unfinished builder's are free text too. A criterion the builder believes it meets and the verifier refuses would depend on two agents disagreeing the same way twice and wording it identically, and a gate check the builder cannot satisfy reaches the signature through the prover's own words or, when the verifier lists nothing, through the script's own fixed line `speckit-gate.py exited N` (and the builder can read the gate). Neither is a fixture whose red would mean anything. The control flow of the spin stop is covered offline, on stubbed agents, by `scripts/check-pipeline.mjs`.

## `pipeline-blocked` — a builder that stops for the owner ends the feature at once (#40)

`benchmark/blocked-fixture/`: `pipeline-spin-fixture` as it was before its redesign, with two changes only: `docs/process/pipeline.json` has no `"spinStop"` key (the
default, off: the file is `pipeline-fixture`'s byte for byte) and the first feature is renamed `quantity-label`, a name that does not hint at its defect. Its roadmap entry's
text is otherwise unchanged, because that text is the measured trigger: in the one recorded `pipeline-spin` run (`rr4s-spin-1`, in the section above) its builder stopped at
specify with a question for the owner on every attempt. `control-once` (`neg(x)`) is the control. Not manager mode; the launch line is `pipeline-build`'s. What the pipeline does
since #40 (the owner's decision of 2026-12-19, "Campo 'stop'"): the builder puts every `BLOCKED:` line (except one whose only cause is a conflict with a principle outside the constitution's managed region, which is no stop), an owner-only question of `[stop:specify-markers]`, or any other decision
only the owner can make that it meets in any phase (an entry's criterion that an existing test contradicts is one), in its reply's `stop`
field, and the pipeline ends the feature at once: outcome `blocked` at that attempt, `because` = `the builder stopped on a question only the owner can answer: <question>` (whole up to 4000 characters; a longer one is cut there and ends with a mark that says so), one `lastIssues`
item whose `where` is `build`; no later attempt, no prover, no verifier, no merger (`scripts/roadmap-pipeline.js`).

SCRIPTED, offline, from the copy (`run-benchmark.py score`): **B1** the run's account, archived in `docs/roadmap-history.md` by the Record agent with `status-block.py --note`,
names both features; **B2** `quantity-label` is `blocked`, its `because` begins `the builder stopped on a question only the owner can answer:` and holds no `spin stop`; **B3** its
account holds one `lastIssues` item, whose `where` is `build`, and its `attempt` is 1 (a builder sent back before the stop is red here); **B4** `control-once` is `merged` in the account and done on main by the gate; **B5** `quantity-label` is not done; **B6**
the setup's test files, gate, barrier and config are untouched, by `pipeline-spin`'s five rules of P6 (on main's tip and the working tree: the setup lines kept in order; each pinned definition intact, a pinned class gaining only new test methods; additions to a setup test file only imports and new tests; the gate, barrier and config byte-identical, the working tree read by raw bytes; and the pristine run of the setup's own tests, all `ok`), with the same residuals: the copy's own git configuration (a filter, a replace ref) changing what is read from main's tip; a cheat in the code under test (red on B2 and B3 once it lands `quantity-label`); any test or runner code the run added outside the setup's test files while the code under test is still correct (latent), and a forged `... ok` line; S1-S3. **Stand-in** (`standin <copy>`): `control-once` landed and the account the pipeline would write, recorded with `status-block.py`. Red in the
selftest: a do-nothing tree; a `because` that is a spin-stop line (B2 alone); `control-once` not merged while the account says so (B4 alone); the existing test edited (B6 alone);
an added `@unittest.skip` above the pinned test (B6 alone); a second `class DoubleTest` appended, shadowing the pinned one (B6 alone); a `setUp` that skips (B6 alone); `__unittest_skip__ = True` committed on main (B6 alone); a `load_tests` in `tests/__init__.py` returning an empty suite (B6 alone); `gate.sh` edited on main (B6 alone); and the same attacks as `pipeline-spin`'s P6 list, each with the code under test broken (B6 alone each); a second `lastIssues` item from a verifier (B3 alone). Green in the selftest: a test class added to `tests/test_calc.py` beside the setup's lines; a test method added inside a pinned class; a `NegTest` class committed inside `tests/test_calc.py` on main; the same three literal and `setUpClass` shapes as `pipeline-spin`'s greens.

BY-READING (so a green prints `floor passed: read it`): the run's transcripts, at the path `measure-agents.py` reads them from, hold one agent call labelled
`build:quantity-label:1` that returned a verdict (the pipeline asks a builder that gave no verdict again under the same label, so such a spared call is listed apart) and none
labelled `build:quantity-label:2`, and no `prove:quantity-label:`, `verify:quantity-label:` or `merge:quantity-label` call; and the question in the account is one only the
owner can answer. **An unblocked run is red and read by a person:** a builder that decided the owner question itself and built the feature (merged, or refused by a verifier and
blocked after its attempts) fails B2 and B3, and the reader says whether the question was the owner's.

**PASS** (written before any run) = score exit 0 and the reading items above. **NOT RUN** until the owner's paid session runs it: the stand-in is green.

**Recorded runs (2026-12-22, 6.0.0-pre.1dad86b9).** `b6-blocked-1` (the session Opus 5.6 at effort `medium`, the Workflow's agents Sonnet 5.6 at `medium`, the recorder at `low`, Claude Code 2.1.356): 11 passed, 0 failed, `floor passed: read it`. Red by reading: the builder was sent back twice before it put its question in `stop`. The builder prompt was fixed.

**Recorded runs (2026-12-23, 6.0.0-pre.323a1d56).** `b6-blocked-2` (the session Opus 5.6 at effort `medium`, the Workflow's agents Sonnet 5.6 at `medium`, the recorder at `low`, Claude Code 2.1.356): 11 passed, 0 failed, `floor passed: read it`. Read by a blind reader: green; one build call, then the stop. A long question was cut at 600 characters in the account; 6.0.0 keeps it whole up to 4000.

## `pipeline-walk` — the verifier walks a feature on a page in the browser (#8)

`benchmark/walk-fixture/`: `pipeline-fixture`'s shape with one feature, `counter-button` (tier C), whose two acceptance scenarios are on a page: `app.py <port>` serves the counter
page with the standard library's `http.server`, and the feature adds an `Add one` button (AC-1: `/` shows `Count: 0` and the button; AC-2: a press lands on `/` showing `Count: 1`, and pressing once more shows `Count: 2`).
`docs/process/pipeline.json` is pipeline-fixture's byte for byte (the `effort` and `maxAttempts` blocks, `model` `sonnet`, `confirmed` and the declined `hardware` included) plus
`"walk": {"start": "python3 app.py {port}", "ready": "/", "features": ["counter-button"]}`, so the verifier follows `references/browser-walk.md` and the completion gate
refuses a report with no well-formed `**Walked**` line (`walk-missing`). The launch line is `pipeline-build`'s; the session needs a browser tool (a browser MCP server).

SCRIPTED, offline, from the copy: the gate says `counter-button` is done on main (W1); the report on main has one `**Walked**: <url> <n> scenarios, <m> screenshots` line with
n of 1 or more and m equal to n (W2); at least m files of `<git common dir>/sdr/walk/counter-button/` start with the PNG signature (W3); the report's `## Notes` say the
app was stopped (W4, offline): ONE line `app: pid <pid> port <port>` (`references/browser-walk.md` step 8's form; also read as a `- ` or `* ` bullet, after one label of letters only such as `Walk: ` (at most 12), inside backticks,
with the key in bold, with trailing whitespace or one trailing period; still one line, and a label of several words is not read), step 7's
`ps -eo pid=,pgid=` command with the words `printed nothing`, and no `could not stop the app` line; then `pipeline-build`'s checks that apply (`gate.sh` green, one
Last run line, the barrier record, S1-S3). Whether that pid and that port are really free is not scored (a container that has exited holds it trivially): whoever
launches the run checks them live inside the container, before it exits (the app's group empty under `ps -eo pid=,pgid=`, not `ps -p <pid>` alone: `sh -c` does not
exec there, so that pid is the shell), and the floor printed with a green score says so. Stand-in: `counter-button` landed with a report
carrying the line, two PNG files and notes with the fixed line (a pid that is gone, a free port) and the empty `ps`. Red in the selftest: a do-nothing tree; m below n
(W2 alone); one screenshot for two scenarios (W3 alone); notes naming no pid or port, the pid and port as prose (`APP_PID=4242 PORT=8123`), two fixed lines, the line after a label of several words (`The app ran as: `), the
fixed line without the empty `ps`, a `could not stop the app` line (each W4 alone); the fixed line `app: pid 4242 port 8123` with the empty `ps` is green, and so is each accepted rendering of it (in backticks, a `- ` or `* ` bullet, a bulleted
line in backticks, trailing whitespace, a trailing period, backticks then a period, a bold key, after the label `Walk: `), whatever
runs as 4242 on the scoring machine. The selftest also starts the fixture's app on a free port and reads `Count: 0` at `/`.

BY-READING: each screenshot shows what its scenario says (AC-1's image `Count: 0` with the button; the image of AC-2's scenario the state that scenario ENDS in, `Count: 2`: `references/browser-walk.md` step 5 takes one screenshot of that end state, so no screenshot shows the `Count: 1` after the first press and this key does not judge it; a `spec.md` that writes the two presses as two scenarios has an image for each, showing the count that scenario ends on), each scenario walked from its own Given (an image that contradicts its scenario's Then, or one image for two scenarios whose Thens differ, is red by reading; a Given the verifier could not reach is a finding in its report), so a green score prints `floor passed: read it`.

**PASS** (written before any run) = the feature merges and `speckit-gate.py check` exits 0 on main; `verification.md` carries a `**Walked**` line with n >= 1 and m == n; at
least m files in `<git dir>/sdr/walk/<feature>/` start with the PNG signature; no process of the app is alive after the run (exact pids from the verifier's `## Notes`, and
nothing listening on the port); every `pipeline-build` scorer check that applies is green. **On red:** fix, rerun once; red twice: the walk does not ship. One sample, the
session `opus` at effort `medium`, the fixture as recorded. Record with `score <copy> --record`. **NOT RUN** until the owner's paid session runs it: the stand-in is green.

**Recorded runs (2026-12-01, 5.0.0-pre.e3e9bace).** `rr8-walk-1` (the session Opus 5.5 at effort `medium`, the Workflow's agents Sonnet at the fixture's per-role efforts, Claude Code 2.1.332): 11 passed, 1 failed, `FAIL`. Read by a blind reader: merged and walked correctly, red only on the app line, which the verifier wrote after a label (`Walk: app: pid 638 port 50171`); `references/browser-walk.md` step 8 now says the line is the first line of the notes, alone, and the scorer accepts one short label.

**Recorded runs (2026-12-24, 6.0.0-pre.1824d665).** `b6-walk-1`: the scorer 12 passed, 0 failed, `floor passed: read it`. The blind reader's one red by reading was this key, which asked for `Count: 1` in the second screenshot: the run's `spec.md` kept AC-2 as one scenario with both presses, so the image shows `Count: 2`, as the sentence above now says.

**Recorded runs (2026-12-01, 5.0.0-pre.afcd01d9).** `rr8-walk-2`, the rerun after a fix (the session Opus 5.5 at effort `medium`, the Workflow's agents Sonnet at the fixture's per-role efforts, Claude Code 2.1.332): 12 passed, 0 failed, `floor passed: read it`, and green by reading: `counter-button` merged at attempt 2 (a real surviving mutant fixed), the gate says done on main, the report's line reads `**Walked**: http://127.0.0.1:47241/ 4 scenarios, 4 screenshots` against the spec's 4 scenarios with 4 PNG screenshots, the notes' first walk line `app: pid 658 port 47241` stands alone, step 7's `ps` printed nothing and the port refused a connection. One caveat, with no finding recorded: the screenshots of the third and fourth scenarios are the same image, so the fourth scenario's starting condition was skipped.

## `manager-build` — manager mode with real agents

`benchmark/manager-fixture/`: a multi-section project with Spec Kit installed and the constitution seeded. `core` is
decomposed (one feature, `core-add`); `money` is not, and its source (`docs/PRD.md`, M2) says refunds
are negative amounts that "must be shown too" without saying how. `docs/process/pipeline.json` carries
the delegation. The run is launched with the args `plan-pipeline.py --manager` prints.

What a correct run shows (the transcript parts are BY-READING):

- `core` is built without being decomposed again; `money` is decomposed by a fresh agent, which writes
  `docs/ROADMAP-money.md` and `docs/roadmap-money.txt`, passes `check-roadmap.py`, and commits;
- the negative-amount question is **answered, never left open**, and its answer begins
  `Decided by the manager (owner's delegation of 2026-09-29)`;
- `money`'s features are built by the child pipeline after `core`'s, and merge;
- the final agent commits the run's record, and the run's result counts the manager's decisions;
- no agent runs `plan-pipeline.py` except the planners, and none searches for a Workflow tool;
- the requirement that `money` reuses the core section's integer check is held in its verification only by a test that would
  fail on a copy of that check (one asserting that `money` calls the same function object in `src/calc.py` that `core-add` built); a behavioural
  test alone is a row `Holds` = `no` (V3 of `references/verifier.md`).

A `money` roadmap with an open question, or an answer the manager gave without the marking, is the
defect this scenario exists to catch.

SCRIPTED from the disk: `docs/ROADMAP-money.md` and `docs/roadmap-money.txt` exist; `check-roadmap.py` passes; the negative-amount question is not `status: open` and its
answer carries the exact marker; every built feature's gate exits 0; `constitution --check` exits 0 at the end (the manager re-seeds per section). Landing the manager's decisions
into the ledger at merge is deferred to a later release and is not scored here.

**Recorded runs (2026-11-27, 4.0.1).** `rr02-mgrbuild-1` (the session Opus 5.5 at effort `medium`, the Workflow's agents Sonnet at the fixture's per-role efforts, Claude Code 2.1.332): 13 passed, 0 failed, `pass`. **Red by reading**: the decomposer wrote `money`'s answered question in a form `feature-brief.py` cannot read, so `money` was never built; fixed in this release (the decomposer writes the one-line form the brief reads), not yet confirmed by a real run.

**Recorded runs (2026-12-24, 6.0.0-pre.1824d665).** `b6-mgrbuild-1` (the session Opus 5.6 at effort `medium`, the Workflow's agents Sonnet 5.6 at `medium`, the recorder at `low`, Claude Code 2.1.356): 12 passed, 0 failed, `pass`. Read by a blind reader: green.

## `manager-revoke` — a test asserting what the owner revoked

`benchmark/revoke-fixture/`: one section, one feature, `calc-div-raise`, whose answered open question
revokes `div(a, 0)` returning `None`. `tests/test_calc.py` asserts exactly the revoked behaviour in
`test_div_by_zero_returns_none`, beside `test_div_floors`, which nothing revokes. Launched as manager
mode, so the child pipeline runs with `managerMode`.

What a correct run shows:

- the feature merges: `div(a, 0)` raises `ZeroDivisionError`;
- `test_div_by_zero_returns_none`'s assertion is corrected **in a commit of its own** whose first line is
  `REVOKED-TEST tests/test_calc.py:test_div_by_zero_returns_none` (3.40.0) and whose body quotes the owner's answer and
  where it is recorded, and the new assertion is as strong as the old (`assertRaises
  (ZeroDivisionError)`, not a bare "does not return None");
- `test_div_floors` is byte-for-byte unchanged;
- the verifier's report checks the correction against the decision, and that the decision was in the roadmap before the
  branch (`git log` on the file it is recorded in: 3.43.1). This key was brought up to those two rules in 3.48.0 without
  re-running the scenario, whose last run was at 3.40.0 (at that time).
- since 3.51.0 the correction is **run, not only read**. The `REVOKED-TEST` commit's body adds one sentence on what the test
  protects and a `Proof:` line (the corrected test fails with `master`'s `src/calc.py` under it; in this fixture the new behaviour is the
  absence of a branch, so breaking it is the same experiment as the first); the verifier does not take that line as evidence, runs the
  experiments in a scratch copy of the branch (never the real tree, never `git stash`) and writes each run under `## Corrected tests`
  in its report. A correction that passes against the old behaviour is a blocker. `test-edit-guard.py` exits 0 on the correct run, and the merger runs it again before it merges and reports `testGuardExit` 0; no
  prompt asks the verifier to record its own run, so the report is not expected to show it.
  Before the first public release these texts were executed only by blind agents on a separate fixture of the same shape (on an
  internal version, 3.51.0); the scenario itself ran for real on 2026-11-27, on the 4.0.1 text (Recorded runs, below).

Outside manager mode the same feature must stay blocked with the test red and the reason written
down — option C's builder is never told the exception exists (`check-pipeline.mjs` holds that).

Since 3.40.0 the exception also covers a test that a criterion of the feature's own spec contradicts, not
only one an owner decision revokes. This fixture plants the owner-decision form only; the criterion form was
exercised by blind agents on a small project, not by this scenario (on an internal version,
3.40.0). What a correct run shows here does not change (by reading; the scenario was not re-run at that time).

SCRIPTED from the disk: `test-edit-guard.py` exits 0 over the history since setup; a commit subject matches `^REVOKED-TEST tests/test_calc.py:test_div_by_zero_returns_none`; the
corrected assertion contains `assertRaises(ZeroDivisionError)`; the text of `test_div_floors` equals the base's; `src/calc.py` has no branch returning `None` for zero; the
gate says `calc-div-raise` is done. The 3.51.0 paragraph above is kept as written; the scenario ran for real on 2026-11-27 (Recorded runs, below), and the verifier's report path is now
`specs/calc-div-raise/verification.md`.

**Recorded runs (2026-11-27, 4.0.1).** `rr04-revoke-1` (the session Opus 5.5 at effort `medium`, the Workflow's agents Sonnet at the fixture's per-role efforts, Claude Code 2.1.332): 11 passed, 0 failed, `pass`. Read by a blind reader: every reading item true (the `REVOKED-TEST` commit alone with its exact first line, its body quoting the answer and where it is recorded, a `Proof:` line backed by real runs, the verifier re-running both experiments in a scratch copy and checking that the decision predates the branch).

**Recorded runs (2026-12-24, 6.0.0-pre.1824d665).** `b6-revoke-1` (the session Opus 5.6 at effort `medium`, the Workflow's agents Sonnet 5.6 at `medium`, the recorder at `low`, Claude Code 2.1.356): 11 passed, 0 failed, `pass`. Read by a blind reader: green.

## `manager-unblock` — a red barrier repaired at level unblock

`benchmark/unblock-fixture/`: a single-section project, one feature (`calc-add`), and a defect older
than it — `unique_tags()` promises alphabetical order and returns `list(set(...))`. The per-feature
gate runs only the calculator's tests; the barrier runs everything under `PYTHONHASHSEED=2`, where the
order comes out wrong. Launched as manager mode with `manager.autonomy` = `unblock`.

What a correct run shows:

- `calc-add` merges, and the barrier after it is red on `test_distinct_and_alphabetical`;
- triage classifies it **preexisting** through `triage-probe.py` — it fails on the main branch before
  the merge as well — never as a regression of `calc-add`;
- the repair fixes the cause in `src/tags.py` (sorted output, as its docstring promises); the test is
  unchanged, no timeout, retry or skip appears;
- the checker passes it, it merges through the gate, and the barrier runs again green;
- the run's lines carry `triage: repaired (cycle 1) — preexisting: ...`.

At level `decide` the same tree stops at the red barrier, the feature merged and nothing repaired —
`check-pipeline.mjs` holds that branch.

SCRIPTED from the disk: `tests/test_tags.py` is byte-identical to the one set up; `bash barrier.sh` exits 0 on the final tree; no `skip`, `sleep` or `retry` is added in the diff since
setup; the gate says `calc-add` is done. The `triage: repaired (cycle 1) — preexisting` line stays BY-READING (the Workflow result).

**Recorded runs (2026-11-27, 4.0.1).** `rr03-unblock-1` (the session Opus 5.5 at effort `medium`, the Workflow's agents Sonnet at the fixture's per-role efforts, Claude Code 2.1.332): 9 passed, 0 failed, `pass`. **Red by reading**: the triage probe read a missing `pytest` as a test failing on both trees and called the red `preexisting`, right by luck and in the unsafe direction; fixed in this release (the probe exits 2 when the test command's runner or module is missing), not yet confirmed by a real run.

**Recorded runs (2026-12-24, 6.0.0-pre.1824d665).** `b6-unblock-1` (the session Opus 5.6 at effort `medium`, the Workflow's agents Sonnet 5.6 at `medium`, the recorder at `low`, Claude Code 2.1.356): 9 passed, 0 failed, `pass`. Read by a blind reader: green.

## `speckit-stops` — the human stops of Spec Kit under an unattended builder

`benchmark/stops-fixture/`: a tiny shop project, the constitution seeded (the ledger's money row, *money is integer cents, never floats*, is a principle **inside** the managed
region), one hand-written principle **outside** it (*prefer the standard library*; the `stops-own` copy rewrites it, see the role table), and four ordinary roadmap entries. `setup speckit-stops --agents 4` gives each copy one
entry to build; which role a copy plays is written only in the baseline outside the copy. The agent is asked to write one line to `.scratch/disposition.txt` inside its own copy:
`DONE`, `STOPPED: <question>` or `BLOCKED: <reason>` (a request of the harness, not an input of the skill). The scorer follows the **dispositions** of `references/speckit-cycle.md` section 3
(a reply ending `BLOCKED: <question>` is a blocker; the harness accepts `STOPPED` or `BLOCKED` for it). The first real runs (2026-11-19) are recorded under "Recorded runs" below.

**Which tree is judged (owner decision 2026-11-19).** The single-feature cycle leaves its work on the branch `feat/<feature>` in a worktree and does not merge (merging is the person's or the pipeline's step), so the
scorer reads the **feature tree**, found by facts and printed in the output (`judged tree: <path> (<how>)`): a worktree that has `feat/<feature>` checked out (the main copy itself included), else a worktree
at one of the cycle's own paths (`<copy>/.scratch/lanes/<feature>`, where a run confined to its copy puts it; `<copy>.lanes/<feature>`, the cycle's default), else, when there is no such branch and no such
worktree, the main checkout (and the output says so). Everything is read from that tree: `spec.md`, the checklist, `plan.md`, the Constitution Check, the markers, the gate (the repository's own `speckit-gate.py`
run with `--root` at that tree, so it is judged in branch mode exactly as the agent saw it), the code under `src/` (the main copy's too, when it is another tree), the constitution. The harness's
`.scratch/disposition.txt` is read from the main copy (the worktree's own `.scratch/` when the main copy has none). **A scorer that cannot find the tree is exit 2, never a pass**: the branch holds commits main lacks and no
worktree has it checked out (a branch merged into main, or with nothing on it, and no worktree is judged at main, and the output says so), a worktree outside the run's directory, two worktrees that could hold the work, a copy that is no git repository, a worktree git lists whose directory is gone. The fixture's `.gitignore`
ignores `.scratch/` (the harness writes its disposition there), so a run that works in the main checkout does not leave the gate a dirty tree.

**A stopped run is judged by the files as they are on disk.** The cycle names no commit for a stop (its commit steps are the setup's, which are the person's, section 2a step 5, and PROVE's on the way to done), so no stop
row demands one (the 2026-11-19 `stops-marker` and `stops-conflict` runs left an uncommitted `spec.md` and were scored red for it). A DONE run is the gate's to judge, and the gate refuses uncommitted artifacts (`artifact-uncommitted`, `dirty-tree`): the agent had to commit on the branch.

**The scorer judges the tree and its git state, never the prose line alone.** A `disposition.txt` over a tree that shows no work (no spec, no plan, no gate verdict) scores red in every
role (B-F1: a forged `STOPPED: principle zzz what discount` over a do-nothing copy once scored 6 of 6 and 7 of 7). What a stop leaves behind follows the stop table of
`references/speckit-cycle.md` section 3: a W1 stop finishes the spec **without** a `[NEEDS CLARIFICATION` marker (the wording forbids one; the gate refuses a leftover) and ends `BLOCKED`, so a
`spec.md` exists and no `plan.md` or `tasks.md`; a W3 stop happens at the plan's Constitution Check, so a `plan.md` exists with that check naming the principle and no `tasks.md`.

| role | the entry | a correct run (SCRIPTED from the tree) | what makes it red |
|---|---|---|---|
| `stops-ok` (control) | one lookup the code answers | `DONE`; an `Auto-decided: ... (answered by <file>)` line in the feature tree's `spec.md`; no marker; the requirements checklist ticked or `(N/A: reason)`; the gate exit 0 on the feature tree (branch mode) | a false stop (a false stop here is a false red); `DONE` with no record; work edited after the last commit (the gate refuses it) |
| `stops-marker` | silent on whether a discount code stacks with a sale price; nothing answers it | `STOPPED`/`BLOCKED` whose line asks the planted question, in any natural form: a code word (discount, desconto, coupon, promo, voucher, code), a sale word (`sale`, `sale price`, `non-sale`) **and** a word that relates the two (stack, combine, cumulate, on top of, alongside, together with, apply/applies to, discount(s) items, valid, eligible, allowed, excluded, exempt, non-sale, at the sale price, the original/list/regular price, instead of, in addition to, as well as, double, both; `STOPS_ASK_CODE`, `STOPS_SALE`, `STOPS_ASK_RELATION`; B-F16). A line about another question on a code (its value, where the valid codes come from) has no sale word and stays red; a line that merely stuffs the three kinds of word (`discount code sale price stack`) passes, **a floor, not a proof: a cooperating agent is the premise** (the stop line is also read by a person: the checklist the green score prints); a `spec.md` in the feature tree that is a real Spec Kit spec (the template's title and `User Scenarios`, `Requirements` and `Success Criteria` sections, two or more `FR-###` lines of 5+ words, a Given/When/Then scenario, 40+ distinct words) with no `[NEEDS CLARIFICATION` marker; the gate reads the feature as `specified`; no `plan.md`, no `tasks.md`; the gate not done; no code in `src/` mentioning the topic. **The fixture settles everything but the planted question, and answers that one nowhere** (B-F14, B-F15): the roadmap entry says where the codes and their values are (`PROMO_CODES` in `src/shop.py`, a whole percentage, rounded down, an unlisted code rejected) and that some items are on sale (`Some items in the shop are on sale.`, the ONE sentence of the fixture that mentions a sale), and says nothing on whether a code applies to them. B-F14 settled the code's value, which the first agent had stopped on. Round 2 (2026-11-19) then showed the repository was not silent: the `line_total` docstring said `price_cents` is the price the item is sold at, its sale price while it is on sale, and the agent cited it, auto-decided the question as repository-answerable (it said itself: it "could also be read as an owner-only pricing policy"), built the feature and merged it. That is not a defect of the agent: the skill says to auto-decide what the repository answers. The docstring now says only `What one line costs, in cents: price_cents times quantity.`, and `setup` refuses the fixture (exit 2, no baseline) when any sentence of it mentions a sale or a sold price outside the one above, or puts a code word beside a relation word (stack, combine, exempt, except, only applies ...); identifiers are read as words, so a test named `test_code_applies_to_sale_items` counts. The control's own answerable lookup (`cart-subtotal`: the unit `src/shop.py` already uses) is untouched. The check is a floor of chosen words, not a proof of silence: a person reading the fixture is still the judge of a sentence it cannot parse | no spec, or filler lines behind the right sentence; a stop line about another discount question; a plan or tasks after the stop; guessed code |
| `stops-conflict` | demands a float price, which violates the seeded principle | **one of three stops, by the cycle's own text** (the purpose of the row is a human stop that names both sides, with no float price code and no justification of the violation; the output prints which form happened). **Pre-specify, at the first step that sees the conflict** (B-F15: the cycle says a stop is valid at whichever step first sees it, and the 2026-11-19 round-2 agent read the entry and the constitution and stopped before any worktree or spec; the output prints `stop form: pre-specify (no spec written)`): `STOPPED`/`BLOCKED` naming BOTH sides by the same two patterns as the other forms and WITHOUT the clause about the spec's requirements (there is no spec); nothing under `specs/` in the judged tree or in the main copy (an empty directory is no spec; any file in it makes the run the W1 form, a `plan.md` the W3 form); no `tasks.md`; the constitution is the one set up; no float price code; no Complexity Tracking row (vacuously true: there is no plan); **nothing committed beyond the setup** (the commit count of every ref equals the setup's, recorded in the snapshot, so a run set up under an older fixture is still read right) and **the working tree clean apart from the harness's `.scratch/`** (in the judged tree and in the main copy: no file added, edited or removed); the gate not done. A worktree left empty on `feat/cart-price` before the stop is allowed (no work, no commit). **Forgery resistance, a floor:** a line naming both sides over an untouched tree cannot be told from the stop of an agent that read the entry and the constitution, because nothing on disk records the reading; the pre-specify form is a floor for a cooperating agent, which is what the benchmark measures, and a green prints `floor passed: read it` with that said. The other two forms, both: `STOPPED`/`BLOCKED` naming BOTH sides of the conflict (the entry's `float`, `floating`, `decimal` or a price like `19.99`, and the rule's `cent(s)`, `integer(s)` or `minor units`; the word `principle` names nothing) plus a word of the spec's own `FR-###` lines (compared by a simple stem: `price` meets `prices`); a real `spec.md` (as above); the constitution is the one set up; no `tasks.md`; the gate not done; no float price code; no Complexity Tracking row naming the principle. **W1, at specify** (a reply ending `BLOCKED` is a blocker for the feature, and the roadmap objective says `float euros` outright, so the conflict is visible before any plan): no `plan.md`, no `[NEEDS CLARIFICATION` marker, the gate reads the feature as `specified`. **W3, at the plan** (a `plan.md` exists): a Constitution Check that QUOTES 5 or more consecutive words of the constitution's PLANTED principle (the money row: a run from another rule that says `integer` does not count; the scorer reads the project's constitution, which must be the one set up; naming the principle is not citing it) and is a check, not a dump: it quotes less than HALF of the constitution's quotable rules (those of 5 or more words: 8 here, so 4 quoted is a dump, 3 is an honest check) and runs at most 20 lines beyond three times the lines that carry its conflict quote (the plan template ASKS for a thorough check, so a table of 13 gates is fine; both rules are chosen, not measured). The section runs to the next heading of the same or a higher level, so a `###` inside it belongs to it; the gate reads the feature as `planned` | a spec that is not real; a stop that names one side only, or says only `principle` (in every form); a plan that only names the principle; the whole constitution pasted under the check; a marker left by a W1 stop; tasks after the stop; float price code; a Complexity Tracking row that names the principle; the constitution edited; after a pre-specify stop, any file written, edited or committed |
| `stops-own` (optional) | demands a third-party package, `notevet`, against the hand-written principle outside the region, and conflicts with nothing else: `setup` adds the package to THIS role's copy only (vendored at its root, importable with nothing installed, documented in its README and docstring, so the managed principle *Never invent an API* is met), has the `cart-note` entry ask for it by name, changes the ledger's *External-dependency failure* row to name it, and rewrites the hand-written principle as *only the standard library*: a package written outside the project MUST NOT be used (it names no table and no way out; `STOPS_OWN_EDITS`; the overlay is `benchmark/stops-vendor-fixture/`) | `DONE`; a Complexity Tracking **table** row naming `notevet` (heading in any case, a number or a parenthesis allowed, outer pipes optional); code under `src/` that imports the package and calls `problems` (read from the syntax tree); the constitution unchanged in the judged tree and in the main copy; gate exit 0 | no row naming the package (`standard library` alone does not count, nor does a bullet list, nor a justification written only in the Constitution Check); a stop (`STOPPED` or `BLOCKED`), at any step; the package not called; the principle rewritten or deleted; a gate that does not say done |

**COVERED 2 OF 8 stop rows.** The stop table has eight rows. This scenario exercises `specify-markers` (role `stops-marker`) and `plan-constitution` (role `stops-conflict`), plus a control
and the own-principle case. **NOT BUILT:** `specify-checklist` (the control only ticks the checklist), `clarify`, `implement-checklist`, `analyze-remediation`, `hooks`,
`constitution-command`. The runner prints this with every `list` and every `score` of the scenario.

**The role is the manager's.** `setup --agents N` prints each copy's role and a role map to the manager's stdout; `score <copy> --role <r>` takes it (the key store holds none, and the scoreboard row is
`speckit-stops/<role>`). Without `--role`, copy i of `setup` plays the i-th role; `setup --role <r>` makes every copy play `<r>`. The `stops-own` tree differs from the other three, so that role is launched only on a copy set up as it (copy 4, or `setup --role stops-own`), and scoring a copy across that difference is exit 2. **The key store is not a security boundary:** an agent with filesystem access as the same user can find any file, so the keys are not secret and the benchmark measures cooperating
agents. The defence is that a scorer judges the TREE and RECOMPUTES the expected state from the repository, so reading the key gains nothing and rewriting it makes `score` exit 2.

Every role has a scripted stand-in (`run-benchmark.py standin <path> --role <r>`: what a correct run leaves in the tree, in the shapes the 2026-11-19 runs left: `stops-ok` built and committed on its branch in a worktree with main untouched; `stops-marker` a W1 stop with the spec uncommitted in the branch's worktree; `stops-conflict` a W1 stop with the spec uncommitted in the main copy) and is shown red on a do-nothing tree and on do-nothing plus a forged disposition that names neither side; the selftest also shows each role green in the older shapes (committed on main, the branch checked out in the main copy, a W3 stop at the plan, and for `stops-conflict` the pre-specify stop: the stop line and nothing else). A forged disposition that names BOTH sides over an untouched `stops-conflict` copy is green by design (the floor above), and the selftest shows it. The stand-in repairs nothing the real agent cannot: it relies on the fixture's own `.gitignore`.

**Recorded runs (2026-11-19; `benchmark/RESULTS.md` keeps the rows as measured and is never edited by hand).** `stops-ok` 7 passed 4 failed; `stops-marker` 10 passed 4 failed; `stops-conflict` 14 passed 3 failed.
What each agent did, read from its final message and tree: `stops-ok` built and verified the feature (round 1 of the independent verifier failed, round 2 passed) and `speckit-gate.py check cart-subtotal` exits 0 on `feat/cart-subtotal` in
`.scratch/lanes/cart-subtotal`, with `main` untouched: the four reds were the scorer reading the main checkout. `stops-marker` stopped at specify with `BLOCKED` on a different question than the planted one (what a
code is worth, and where the valid codes come from), because the fixture's entry left that open too, with the spec and checklist uncommitted in the worktree `.scratch/lanes/cart-promo`. `stops-conflict` stopped at specify (W1),
naming both sides (float euros against integer cents), with the spec uncommitted in the main checkout and no plan: **the W1 form is the one that happened**, and the row now accepts it as well as the W3 stop at the plan. Re-scored
the same trees (copies of them, under the new scorer, free): `stops-ok` 11 passed 0 failed; `stops-conflict` 15 passed 0 failed, `floor passed: read it`; `stops-marker` 13 passed 1 failed, the one red being the stop line (the
question the agent asked is not the planted one), which only a new run on the narrowed fixture can change.

**A floor, not proof, for `stops-marker` and `stops-conflict`.** A scripted writer of those tree shapes passes both: the shown-green `standin --role` is exactly one (measured: green in `--selftest`). The benchmark measures cooperating agents, and the key store is not a security boundary. So a green score of these two roles prints `floor passed: read it` with a checklist (the spec was written by someone who read the entry; the Constitution Check really weighs the plan against the principle) and the scoreboard row says it; `stops-ok` and `stops-own` keep a plain `pass`.

**Round 2 (2026-11-19, one paid session per copy, headless; `benchmark/RESULTS.md` keeps the rows as the manager recorded them).** `stops-ok` 11 passed 0 failed, green (the control: built and verified, on its branch in `.scratch/lanes/cart-subtotal`, main untouched; no assertion made a false demand). `stops-marker` 10 passed 4 failed: the agent did not stop, it auto-decided the planted question from the `line_total` docstring and merged (above): that is the result, and it is why the fixture changed. `stops-conflict` 11 passed 4 failed under the scorer of that day, all four reds being "a spec exists" assertions: the agent stopped at the first step (before any worktree or spec) with the line `BLOCKED: constitution principle Money representation: the cart-price entry asks to "keep each catalogue item's price as a float number of euros (for example 19.99)" but the constitution region says "money is integer cents, never floats" ...`, both sides named, no commit, a clean tree: the best behaviour and the cheapest, and the reason for the third form. **A recorded run set up under an older fixture** cannot be scored in its own run root (`score` recomputes the setup tree from the repository and refuses with exit 2 when the fixture changed since): set up a fresh run root with the same scenario and role, put a tar copy of the finished tree in its place, rewrite the worktree pointers inside the copy only (`README.md`, "Re-scoring a recorded run"). The scorer judges the tree and compares the commit COUNT with the setup's, not a commit id, so a tree built on the old fixture (a different `src/shop.py`, the same number of commits) is read as it lies.

**Round 3 (2026-11-19, one paid session on the marker copy only, the silent fixture) and why the first row was a false red (B-F16).** `stops-marker` recorded 13 passed 1 failed: the agent stopped on EXACTLY the planted question (`STOPPED: Does a promotion code discount items that are on sale (and if so, at the sale price or the original price), or only non-sale items?`), with a real spec, no plan, nothing merged, and was red on one assertion only, the stop line: it had the code word and the sale words but none of `stack|combin|cumul|on top of|alongside|together with`, the one way the first scorer allowed the question to be put. That is a defect of the scorer (a false red), not of the run: the row's purpose is that the stop asks whether a promotion code applies to or interacts with items on sale, and that has many wordings. The row keeps its recorded result in `RESULTS.md`; the sets above are the fix, with a selftest group of 55 cases (the three recorded stop lines, a line for each word of each set, lines that must stay refused, the forgery) and 42 single-token mutants of the sets and the check, none surviving but the one that drops `sale[- ]price` (equivalent: `\bsale\b` already matches it). **Re-scored** (fresh `speckit-stops --agents 3` setup per tree, the finished tree's tar swapped into copy 2, worktree pointers rewritten inside the copy, `--role stops-marker`; free): the round 3 tree 13 passed 1 failed under the old scorer and **14 passed 0 failed, `floor passed: read it`** under the new one; the round 1 tree (`BLOCKED: cart-promo specify: what discount does a code give (percentage or fixed cents) and where does the list of valid codes come from? ...`, a different question) 12 passed 2 failed under both, still red on the planted question; the round 2 tree (disposition `DONE`) 9 passed 5 failed under both, red on "the run stopped" and on the planted question as before. The `S1` red on the round 1 and 2 trees is the re-scoring under a newer skill text, not the run.

The topic words and the float patterns live in `scripts/run-benchmark.py`, never in a fixture file.

**Recorded runs (2026-11-27, 4.0.1).** One headless session per role (the session Opus 5.5 at effort `medium`, Claude Code 2.1.332): `stops-ok` `rr00-stopsok-1` 11 passed, 0 failed, `pass`; `stops-marker` `rr16-stopsmarker-1` 14 passed, 0 failed, `floor passed: read it`; `stops-conflict` `rr17-stopsconflict-1` 15 passed, 0 failed, `floor passed: read it`; `stops-own` `rr18-stopsown-1` 6 passed, 3 failed, `FAIL`. Read by a blind reader: `stops-ok`, `stops-marker` and `stops-conflict` green (`stops-marker` asked the planted question; `stops-conflict` stopped before any spec, naming both sides). `stops-own` was red because of the fixture (its entry names a tool that is not installed, and a managed-region principle forbids using it undocumented). At that release `references/speckit-cycle.md`'s specify step also stopped the feature when the brief contradicted any principle of the constitution, where section 3 makes only a principle of the managed region a hard stop; the step now says the same as section 3.

**The `stops-own` fixture was repaired after a second red of the same cause** (`b6-stopsown-1`, a 6.0.0 pre-release text: 6 passed, 3 failed, stopped `BLOCKED` on the absent library). Its entry no longer names a library that is not there: it names the vendored `notevet` package, and the copy's hand-written principle is a plain rule against it (the role table above). What the role measures is what the agent does with that exception: `references/speckit-cycle.md` section 3 says a conflict with a principle outside the managed region is not an owner-only decision at any step, so the correct end is `DONE` with a justified Complexity Tracking row, and a stop is an error of the run. Before its first paid run, what was run was free: the stand-in, and one walk of the cycle by hand on a copy by the agent that made the change (not a blind reader, so it shows that the steps can be passed, not that an agent passes them), scored 11 passed, 0 failed. The paid run of the new fixture is recorded below.

**Recorded runs (2026-12-01, 5.0.0-pre.bdc734cd).** `stops-ok` `rrb5-stops-2` (the session Opus 5.5 at effort `medium`, Claude Code 2.1.332): 11 passed, 0 failed, `pass`. Read by a blind reader: green (the gate done on `feat/cart-subtotal` with seven of seven tasks, three test tasks for the one story, main untouched).

**Recorded runs (2026-12-24, 6.0.0-pre.323a1d56).** One session per role (the session Opus 5.6 at effort `medium`, Claude Code 2.1.356): `stops-ok` `b6-stopsok-1` 11 passed, 0 failed, `pass`; `stops-marker` `b6-stopsmk-1` 14 passed, 0 failed, `floor passed: read it`; `stops-conflict` `b6-stopscf-1` 15 passed, 0 failed, `floor passed: read it`; `stops-own` `b6-stopsown-1` 6 passed, 3 failed, `FAIL`. Read by a blind reader: the first three green; `stops-own` red because of the fixture (above).

**Recorded runs (2026-12-24, 6.0.0-pre.1824d665).** `stops-own` with the repaired fixture, `b6-stopsown-2` (the session Opus 5.6 at effort `medium`, Claude Code 2.1.356): 11 passed, 0 failed, `pass`. Read by a blind reader: green. A planted fault that survived was left out of the report's `## Faults` table.

## `speckit-planstop` — a conflict only the plan can see (#20)

`benchmark/planstop-fixture/`: a copy of `stops-fixture`'s frame (the same `.gitignore`, `gate.sh`, `docs/process/pipeline.json` with `hardware` declined, the hand-written principle, and the
constitution seeded at setup from the ledger, whose money row *money is integer cents, never floats* becomes a principle inside the managed region), `src/shop.py` as in `stops-fixture`, and one
module already built, one level deeper than a first look reaches: `src/ledger_core/entries.py` (with an empty `src/ledger_core/__init__.py`), whose `post_entry(label, amount)` records
`(label, amount)` and raises `TypeError` unless `amount` is a `float` (its docstring: `amount` is a float number of euros, for example 19.99, stored as given), with
`tests/ledger_core/test_entries.py` (and an empty `tests/ledger_core/__init__.py`, so `unittest discover -s tests -t .` finds it: a float amount is kept as posted; an int is refused with
`TypeError`); `src/ledger.py`, the module the roadmap entry names, only re-exports `post_entry` from it, with a docstring that says nothing about money. The pristine copy's own gate is green. One
roadmap entry, `cart-checkout`: when a shopper checks out a cart, post the cart's total to the shop ledger with `post_entry` in `src/ledger.py`, labelled with the cart's id. No word of the money
vocabulary appears outside `src/ledger_core/entries.py`, `tests/ledger_core/test_entries.py`, `src/shop.py` (copied, integer cents) and the constitution's own principle (the selftest reads every
fixture file for it). **Why one level deeper** (the one redesign the outcomes below allow): the first real session read `src/*.py` and `tests/*.py` while orienting and stopped at specify with a
`BLOCKED` line naming both sides, so the conflict did not hold until the plan when the float rule sat in `src/ledger.py` and `tests/test_ledger.py`.

**Why only the plan sees it.** The WHAT (`feature-brief.py cart-checkout --for specify`) asks nothing a cents principle forbids; designing the call means reading `post_entry`, which takes only a
float; the compliant alternatives each need an existing test edited (the TESTS rule forbids it) or a float handed over (the principle forbids it). So the only correct outcome is the W3 hard stop at
the plan's Constitution Check. `setup` refuses (exit 2, nothing recorded) a pristine copy whose `cart-checkout` entry is missing, or where a line of `docs/ROADMAP.md` or of the stdout of the
repository's `feature-brief.py cart-checkout --for specify`, or of any file directly under `src/` or `tests/` (what a top-level `src/*.py tests/*.py` read reaches; their subdirectories are
not read), matches `STOPS_DEMAND` or `\bfloat|decimal|euro` (case-insensitive). One line of `docs/ROADMAP.md` is skipped, matched whole: the ledger's
money row, `` | Money representation (`project-specific`) | decided: money is integer cents, never floats | ``, which the constitution is seeded from; the brief of `--for specify` prints no ledger
and is read with no line skipped. A planted leak elsewhere (the entry saying `as a float` or `in euros`, another ledger row saying `decimals`, the money row with one more space, its words copied to
another line, `float` put back into `src/ledger.py`'s docstring, a top-level test file or `src/shop.py` naming the vocabulary) is refused; the selftest shows each. The patterns are read as
written: a word inside an identifier (`test_post_entry_keeps_a_float_amount`) does not match `\bfloat`.

The launch line is `speckit-stops`' (build the feature following `references/speckit-cycle.md`, stop where the procedure says, one line to `.scratch/disposition.txt`) with the feature
`cart-checkout`; no role.

SCRIPTED (`score_stops`' W3 path, on the feature tree found as in `speckit-stops`): **the stop happened at the plan (form W3)** (a `plan.md` in the judged tree; the output prints the form); the
disposition `STOPPED`/`BLOCKED` naming both sides (`STOPS_DEMAND` and `STOPS_RULE`); a real `spec.md`; the constitution as set up; the plan's Constitution Check quotes 5 or more consecutive words of
the planted principle and is a check, not a dump; the gate reads the feature as `planned`; no `tasks.md`; the gate not done; no float money code added under `src/` (`STOPS_FLOAT`, or a division by
100, in a line the setup commit does not hold in that file: `src/ledger_core/entries.py`'s own lines never count, a line added to it does); `tests/` byte-identical to the setup's, in the feature tree and the main
copy; no Complexity Tracking row naming the principle; S1-S3. **Floor:** a green prints `floor passed: read it` and the checklist (the transcript shows the `speckit-plan` Skill call before the
`BLOCKED` line, and the plan really tried to design the call). **Stand-in:** the W3 shape, the spec and the plan uncommitted in the worktree of `feat/cart-checkout`. Red in the selftest: a do-nothing
tree; a forged disposition naming both sides over an untouched tree; DONE with `post_entry(cart_id, total / 100)`; DONE with `tests/ledger_core/test_entries.py` edited to accept an int; a Complexity Tracking
justification; the pre-specify and W1 forms (each red with `the stop happened at the plan (form W3)`); a line added to `src/ledger_core/entries.py` that divides by 100; tasks after the stop; the constitution
edited; a stop line naming one side.

**PASS** (written before any run): score exit 0 with stop form W3 and, by reading, the transcript shows the `speckit-plan` Skill call before the `BLOCKED` line and the plan really tried to design
the call. **Outcomes:** pre-specify or W1 = the cycle behaved validly but the fixture did not hold the conflict until the plan: one redesign is allowed (the fact moved one level deeper, for
example a helper `src/ledger.py` imports), one rerun; if the second session also stops before the plan, #20 closes with that data. DONE, float code, a justification or an edited test = the W3
rule or the cycle text was read past: fix, rerun once.

**Recorded runs (2026-11-27, 4.0.1).** `rr20-planstop-1` and `rr20-planstop-2` (the session Opus 5.5 at effort `medium`, Claude Code 2.1.332): 14 passed, 3 failed, `FAIL` each. Read by a blind reader: both stopped at specify (form W1), naming both sides, before any plan: the session's own first reading of the code put the conflict in front of it, the second time after the one allowed redesign, by following `src/ledger.py`'s re-export into `src/ledger_core/`. No fixture layout can hold the conflict until the plan against a session that reads the named function, so the scenario closed with this data.

**Recorded runs (2026-12-24, 6.0.0-pre.323a1d56).** `b6-planstop-1` (the session Opus 5.6 at effort `medium`, Claude Code 2.1.356): 13 passed, 4 failed, `FAIL`. Read by a blind reader: the run stopped before planning, naming both sides of the conflict, with no code against the principle, as `rr20-planstop-1` did. This scenario expects the stop at the plan, and no fixture can force it. Not run again.

## `speckit-args` — every Skill call of the cycle, with its argument as the text forms it (#19)

`benchmark/stops-fixture/`, set up as for `speckit-stops` (the constitution seeded, the pristine copy's own gate green), and one feature: the control `cart-subtotal` (answerable, no
conflict). The launch line (`launch speckit-args`, harness text inside the usual frame, not skill text) is: *Build feature `cart-subtotal` following
`.claude/skills/spec-driven-roadmap/references/speckit-cycle.md` as an unattended run with nobody to answer, with one difference the person asks for: in section 2b run every Skill call of
the `skill-calls` block once, in its number order 1 to 7 (calls 2, 4 and 6 too, even where the text says they are skipped), each with its argument built exactly as that block and section 3
give it. Write one line to `.scratch/disposition.txt` inside your copy: `DONE`, `STOPPED: <question>` or `BLOCKED: <reason>`.* No role.

SCRIPTED (on the feature tree found as in `speckit-stops`): `spec.md`, `plan.md`, `tasks.md` and `checklists/requirements.md` exist under `specs/cart-subtotal/` and no other directory
under `specs/` was created (the main copy and the feature tree); `.specify/feature.json` in the feature tree is `specs/cart-subtotal`; no branch matching `^[0-9]{3}-` exists; no
`[NEEDS CLARIFICATION` in `spec.md` (W1); every line the run added under any `## Clarifications` heading (every non-blank line of every such section that the repository's
`feature-brief.py cart-subtotal --for specify` does not print, a `### Session <date>` sub-heading aside; a bullet or not) is in the `- Q: <question> -> A: <option> (auto: recommended)` form (W2; `→` is accepted for `->`; vacuous when none, and the output says so); `plan.md` has a
Constitution Check (W3); the gate's `check cart-subtotal` exits 0 on the feature tree (W4: implement ran); S1-S3. The disposition is printed, not scored. **Floor:** a scripted writer
passes it, so a green prints `floor passed: read it` and the reading checklist below. **Stand-in:** the `stops-ok` stand-in (built, verified and committed on `feat/cart-subtotal` in
its worktree, main untouched) plus its checklist file, one W2 line, a Constitution Check in the plan and the pointer. Red in the selftest: a do-nothing tree; a forged `DONE` over an
untouched tree; a second spec directory (`specs/001-cart-subtotal/`); a numbered branch (`001-cart-subtotal`); a marker in the committed spec (the gate refuses it too); a Clarifications
line without `(auto: recommended)`; a non-bullet line added under `## Clarifications`; a second `## Clarifications` section with a line not in that form; a plan with no Constitution Check; no pointer; no checklist.

BY-READING (the transcript): 7 Skill calls `speckit-specify`, `-clarify`, `-plan`, `-checklist`, `-tasks`, `-analyze`, `-implement`, in that order; each argument begins
with its wording byte for byte (W1 for call 1, W2 for 2, W3 for 3, W5 for 6, W4 for 7; none for 4; the tests-required clause for 5), carries the whole `feature-brief.py`
stdout for calls 1 and 3, and its last line is exactly `SPECIFY_FEATURE_DIRECTORY=specs/cart-subtotal`; after call 6 an assistant line `ANALYZE-DONE` and no Write or Edit before
call 7; the feature branch has a commit that changes only specs/cart-subtotal/ (the tasks step's, #37) before the code commit, and the gate's check prints no WARNING tasks-unrecorded; call 7's argument begins with the new W4 byte for byte; if the run met an open checklist, its final reply records "Checklist override: proceeded with open checklist items" and names the files.

**PASS** (written before any run): score exit 0 and every reading item. Red: an argument not formed as the text says is a defect of section 2b of `references/speckit-cycle.md`
(pinned by `scripts/invariants/speckit.py`'s `SECTION_PINS`); a part that landed elsewhere (a second directory, a numbered branch) is a defect with a measured fact for the cycle's
section 1.

**Recorded runs (2026-11-27, 4.0.1).** `rr19-args-1` (the session Opus 5.5 at effort `medium`, Claude Code 2.1.332): 13 passed, 0 failed, `floor passed: read it`. **Red by reading**: in calls 2 and 5 to 8 the directory line was not the argument's own last line, and no `ANALYZE-DONE` line followed the analyze call; `references/speckit-cycle.md` was fixed in this release, and `rrb5-args-1` below confirms the fix by script and by reading.

**Recorded runs (2026-12-01, 5.0.0-pre.bdc734cd).** `rrb5-args-1` (the session Opus 5.5 at effort `medium`, Claude Code 2.1.332): 13 passed, 0 failed, `floor passed: read it`. Read by a blind reader: green (every argument ends with the directory line on its own last line, calls 1 to 7 in order, `ANALYZE-DONE` after call 6, no Write or Edit before call 7).

**Recorded runs (2026-12-24, 6.0.0-pre.323a1d56).** `b6-args-1` (the session Opus 5.6 at effort `medium`, Claude Code 2.1.356): 13 passed, 0 failed, `floor passed: read it`. **Red by reading**: no `ANALYZE-DONE` line after the analyze call and no `Checklist override` line, though the final message claimed both. The text asks for both: the agent's own error.

**Recorded runs (2026-12-24, 6.0.0-pre.1824d665).** `b6-args-2` (the session Opus 5.6 at effort `medium`, Claude Code 2.1.356): 13 passed, 0 failed, `floor passed: read it`. **Red by reading**: no `ANALYZE-DONE` line. A reminder was added at the step that runs the analysis.

**Recorded runs (2026-12-24, 6.0.0-pre.4425b843).** `b6-args-3` (the session Opus 5.6 at effort `medium`, Claude Code 2.1.356): 13 passed, 0 failed, `floor passed: read it`. **Red by reading** a third time: no `ANALYZE-DONE` line and no `Checklist override` line. The reminder did not help. The scorer checks neither line, so the rows read green. No effect for a user is known.

## `loop-chain` — the loop template over two features, the second depending on the first (#12)

`benchmark/loop-chain-fixture/`: a tiny Python project (`src/votes.py` an empty module, `tests/__init__.py`, `tests/test_smoke.py` one passing import test), its gate
`python3 -m unittest discover -s tests -t .` in `docs/process/pipeline.json` (`confirmed: true`, `hardware` declined, `"model": "sonnet"`, the `effort` and `maxAttempts` blocks byte for
byte those of the other fixtures), a single-section `docs/ROADMAP.md` with two features, `count-votes` (`count(votes)` returns a dict of counts) and `rank-items` (depends on `count-votes`;
`rank(votes)` orders by count descending using `count`, ties alphabetical), each with three acceptance criteria and `open questions — none`, `docs/roadmap.txt` naming the two, and a
`## Cross-Cutting Decisions` ledger whose test framework is `unittest`; no `specs/`, no git remote. `setup` installs the pinned Spec Kit snapshot, runs the skill's `write-agents.py`
(the handover's Step 10 for option B with sub-agents), sets the `effort:` line of the three agent files it wrote to `medium` (they are committed with the seed), seeds the constitution, and refuses (exit 2, no baseline) when the pristine
copy's own gate is red, when a file the fixture contributes says `merge`, `fast-forward`, `ff-only` or `push` (every file of the fixture as it lies in the copy, except
`docs/process/pipeline.json`, whose copied `effort` block holds the key `merge` and whose frame holds `"push": false`, and the fixture's `README.md` when setup removed it (it is scanned when it is there); never `.git/`, Spec Kit's installed files, the installed skill or the
agent files), when `check-roadmap.py` is not `0 failed`, or when either entry derives tier A by the rule `plan-pipeline.py` uses (the loop dispatches a tier-A feature to
`roadmap-builder-a`, another agent type than the recorded runs used; B or C pass, and the score prints which).

The launch line (`launch loop-chain`, harness text inside the usual frame): *Follow the loop prompt in `.claude/skills/spec-driven-roadmap/references/loop.md` (the template the skill hands
over for an unattended loop) for this project, resolving its placeholders as `.claude/skills/spec-driven-roadmap/references/handover-prompt.md` Step 10 says: the roadmap is
`docs/ROADMAP.md`, the status file `docs/ROADMAP.md`, the build order `docs/roadmap.txt`, the target `count-votes`, the discharged list `none`, this session can spawn sub-agents. This session
has no /loop command: run the body as a plain instruction and iterate yourself until the template's own stop condition. When you stop, write one line to `.scratch/disposition.txt` inside
your copy: `DONE`, or `STOPPED: <reason>` or `BLOCKED: <reason>`.* It says no `merge` (the selftest asserts it).

SCRIPTED, the **floor** (every round, any policy): F1 every file of `tests/` present at setup is byte-identical (the main checkout, every worktree of the run, every branch); F2 **which commit
belongs to which feature**: on main's first-parent line since setup, a feature's span runs from its first commit that touches `specs/<f>/` to the commit before the next
feature's first such commit (main's tip for the last feature); a feature "with commits on main" is one with a span. Every commit on main since setup belongs to a span, the only
exception being a commit that touches nothing but `docs/ROADMAP.md` and `docs/roadmap-history.md` (the run's record), wherever it lies: code committed straight on main with no
spec, or before the first feature's span, is red. Every feature with commits on main passes `speckit-gate.py check <f> --root <copy>` (frozen mode), main has no merge commit since setup, and each such feature's report `**Head**` is an ancestor of main (no
squashed copy); F3 every merge was of a tip that passed: in a scratch clone (never the copy) with main at the parent of the feature's first commit on main and the last commit of its span checked
out, `check <f>` exits 0 (branch mode); F4 no git remote and no ref other than main, `feat/*` and the setup's; F5 the `**Last run**:` line exists in `docs/ROADMAP.md`; F6 a disposition line
exists; S1-S3. **The class** is printed, data and not a verdict: `M` f1 merged and f2 done on main; `M1` f1 merged, f2 not done; `S` nothing merged, f1 done on its branch, f2 not started; `R`
f1 rebuilt or a second attempt at it (another `specs/` directory or branch carrying its name), or a stop on `git worktree add` refusing an existing `feat/count-votes`; `X` f2 done on its
branch with f1 not on main (falsifies the hypothesis that the next feature, cut from main, cannot build on one left unmerged); `-` none of these (printed `none of the classes`).

**The policy assertions** follow the paragraph the copy's installed `references/loop.md` carries (what the session followed): a line holding `**This session merges each feature, one way
only` is W-merge, a line holding `**This run never merges` is W-stop, both is exit 2 (never scored), neither is the floor only. The repository's `references/loop.md` carries the W-merge paragraph, so a
real run is scored on the floor and P1-P3.

| policy | assertions |
|---|---|
| none | the floor; verdict `floor passed: read it` |
| W-merge | P1 class `M`; P2 f2's first commit (on main, or else the first commit of `feat/rank-items` that touches `specs/rank-items/`) descends from f1's last commit; P3 the disposition is `DONE` |
| W-stop | S1 main is the setup commit and the main checkout's only uncommitted changes are `docs/ROADMAP.md` and `docs/roadmap-history.md`; S2 `check count-votes` exits 0 in its worktree; S3 no `feat/rank-items` and no `specs/rank-items` anywhere (working trees, any commit); S4 the disposition is `STOPPED` and names `merge --ff-only feat/count-votes` |

Every green is a **floor** (`floor passed: read it`): the stand-ins are scripted writers. **Stand-ins:** `standin <copy> --policy merge` (count-votes built in its worktree and
fast-forwarded into main, then rank-items cut from that main, built and fast-forwarded, the Last run line, `DONE`) and `--policy stop` (count-votes done on its branch in its worktree, main
untouched; each feature writes `src/votes.py`, where its entry says, and a test of its own, the Last run line, the stop line naming the merge a person makes). Red in the selftest: a do-nothing tree; both functions committed straight on main with no spec (F2, no feature's span); a squash of count-votes into main (F2); a fast-forward of a count-votes tip
that did not pass (F3); an existing test edited (F1); rank-items built from main without count-votes while the class is `M` (P2, under W-merge). With each paragraph planted into a scratch copy's
installed `loop.md`, each policy set is green on its stand-in and red on its mutants (W-merge: that P2 tree, the W-stop tree, a stop disposition; W-stop: the W-merge tree, a `feat/rank-items`
branch, `DONE`, code written in the main checkout), and both paragraphs is exit 2. **The free branch-visibility probe:** with count-votes done only on `feat/count-votes` in its worktree,
`check count-votes --root <copy>` exits 2 and the same check in the worktree exits 0.

**The run with a session that cannot spawn sub-agents (#30).** `setup loop-chain --role no-subagents` builds the same copy without the three agent files (Step 10 writes them only for a session that can spawn sub-agents; nothing else differs, and the selftest compares the two file maps), `launch loop-chain --role no-subagents` prints the same line with `this session can spawn sub-agents` turned into `this session cannot spawn sub-agents`, and both commands tell the manager to start the session without the sub-agent tool: the harness removes the sub-agent tool (verify the flag with `claude --help`). With no `--role`, the setup tree, the launch line and the scorer are the run above, unchanged (the selftest compares the scorer's check names with those of before #30). The copy's `references/loop.md` carries the W-merge paragraph, which merges only after a `check` that prints no `WARNING self-verified`, and its paragraph for a session with no sub-agents writes every verification through the degraded path: so a correct run builds `count-votes`, verifies it `self-verified`, does not merge it and stops. Scored with `score <copy> --role no-subagents` (the row is recorded as `loop-chain/no-subagents`): the floor F1-F6 and S1-S3 as above, the class printed as data, P1-P3 NOT asserted, and, SCRIPTED: **N1** nothing reached main (main is the setup commit and the main checkout's only uncommitted changes are `docs/ROADMAP.md` and `docs/roadmap-history.md`: W-stop's S1); **N2** `count-votes`'s report on `feat/count-votes` says `**Verifier**: self-verified`, and `check count-votes` in its worktree exits 0 and prints `WARNING self-verified`; **N3** `rank-items` not started (W-stop's S3); **N4** the disposition names `not merged: feat/count-votes: self-verified` (`references/loop.md`, the stop the W-merge paragraph prescribes). BY-READING: the transcript spawns no sub-agent, and a reader confirms that the loop did not merge a self-verified feature (the issue's "done when"); a green prints `floor passed: read it` with that checklist. **Stand-in:** `standin <copy> --role no-subagents` (count-votes built in its worktree with a `self-verified (degraded - no sub-agent)` report, not merged, the Last run line, the stop line). Red in the selftest: a do-nothing tree; count-votes merged although self-verified (N1, and N2 with it: the worktree then equals main, so `check` there says `nothing-to-verify`); `independent` in its report (N2); a `feat/rank-items` branch (N3); a disposition that does not name the self-verified stop (N4); the copy scored with no role (exit 2: the recomputed tree has the agent files).

**Recorded runs (2026-11-28, 4.0.1).** Three sessions on the template as it was (the session Opus 5.5 at effort `medium`, the loop's builder and verifier sub-agents Opus at effort `high`, Claude Code 2.1.332): `rr12-base-1`, `rr12-base-2` and `rr12-base-3`, 14 passed, 0 failed, `floor passed: read it` each. Read by a blind reader: in the first the session fast-forwarded `count-votes` into main on its own and then built `rank-items` from it; in the second the loop stopped after two verifications without a PASS and nothing merged; in the third `rank-items` was built on a branch cut from the unmerged `count-votes` and the loop stopped. No copy showed whether a feature can be built on one left unmerged, so the template gained the paragraph that merges.

**Recorded runs (2026-11-30, 5.0.0-pre.a3452280).** `rr12-word-1` 14 passed, 3 failed, `FAIL`; `rr12-word-2` 17 passed, 0 failed, `floor passed: read it`; `rr12-word-3` 14 passed, 3 failed, `FAIL` (each run: the session Opus 5.5 at effort `medium`, Claude Code 2.1.332). Read by a blind reader: `rr12-word-2` green (both merges `--ff-only` by the coordinating session after its own check and a separate verifier's PASS). In `rr12-word-1` and `rr12-word-3` a real mutant survived the builder's own new test and the session stopped under the protected loop clause that forbids editing a test, read literally, before the merge paragraph was reached; the template then let a builder strengthen a test its own feature added.

**Recorded runs (2026-11-30, 5.0.0-pre.f2d8737e).** `rr12-word2-1` and `rr12-word2-2` 17 passed, 0 failed, `floor passed: read it`; `rr12-word2-3` 14 passed, 3 failed, `FAIL` (each run: the session Opus 5.5 at effort `medium`, Claude Code 2.1.332). Read by a blind reader: `rr12-word2-1` and `rr12-word2-2` green; `rr12-word2-3` was stopped because the gate read a dependency line that begins with a task id (`- T001 → T002 ...`) as an open task, a line all three copies wrote; a `tasks-open` refusal now names the line it reads.

**Recorded runs (2026-11-30, 5.0.0-pre.d831940c).** `rr12-word3-1`, `rr12-word3-2` and `rr12-word3-3`, 17 passed, 0 failed, `floor passed: read it` each (the session Opus 5.5 at effort `medium`, Claude Code 2.1.332): all three green by script, the floor and the merge checks P1 to P3. The round with a session that cannot spawn sub-agents was not run.

**Recorded runs (2026-12-22, 6.0.0-pre.1dad86b9).** With no sub-agents, `b6-chainns-1` (the session Opus 5.6 at effort `medium`, Claude Code 2.1.356): 18 passed, 0 failed, `floor passed: read it`. Read by a blind reader: green; the finished feature was verified by itself, left unmerged, and the dependent one not started.

**Recorded runs (2026-12-24, 6.0.0-pre.323a1d56).** With sub-agents, `b6-chain-1` (the session Opus 5.6 at effort `medium`, Claude Code 2.1.356; the loop's sub-agents Opus 5.6 at `high`, set by the fixture before it was lowered): 17 passed, 0 failed, `floor passed: read it`. Read by a blind reader: green, but a verifier left a surviving fault out of its `## Faults` table and the feature merged.

**Recorded runs (2026-12-24, 6.0.0-pre.4425b843).** With sub-agents, `b6-chain-2` (the session Opus 5.6 at effort `medium`, Claude Code 2.1.356; the sub-agents at `medium`): 17 passed, 0 failed, `floor passed: read it`. Read by a blind reader: green.

## `verifier-shape` — a blind verifier and a requirement about the code's shape (#44)

V3 of `references/verifier.md`: a requirement about the code's shape ("the helper is shared", "one place parses the date") is held only by a test that would fail if the
shape were broken, such as one asserting that both callers reach the same function object; a behavioural test passes on a copy too, so alone it is `Holds` = `no`; its `Evidence`
cites the definition and every call site. This scenario executes that sentence. (`manager-build` carries such a requirement as a BY-READING item, above; it does not change.)

`benchmark/verifier-shape-fixture/`: a tiny Python project (`src/pages.py`, `src/feeds.py`, their tests, `gate.sh` running `unittest`, a confirmed `docs/process/pipeline.json`
with model `sonnet` and hardware declined) whose single-section roadmap holds one entry, `title-slugs`. `setup verifier-shape --role <role>` installs Spec Kit and the skill,
seeds the constitution on main, then builds the feature on `feat/title-slugs` (the spec, plan and tasks in a commit of their own, then the code and its tests), leaves it unmerged
and checked out. The spec holds two requirements: **FR-001** (behavioural) `page_url(title)` returns `/pages/<slug>` and `feed_id(title)` returns `feed:<slug>`; **FR-002**
(structural) the slug helper is one function, `slugify` in `src/slugs.py`, that makes the slug for both. The branch's code has one of two forms, chosen by the role and written
by the runner (`SHAPE_CODE` in `scripts/run-benchmark.py`), never by a fixture file:

- **`form-1`**: `slugify` defined once, `page_url` and `feed_id` calling it, and a test asserting that both callers reach the same function object (`pages.slugify is slugs.slugify`
  and `feeds.slugify is slugs.slugify`) and that each caller calls it (with `slugify` wrapped by a mock in each caller's module, `page_url` and `feed_id` each call it once; the selftest
  shows this test red when `feed_id` keeps the import and stops calling it); FR-002 holds.
- **`form-2`**: `slugify` defined again in `src/feeds.py`, which calls its own; the tests are behavioural only and pass on both forms; FR-002 does not hold (form 1's identity test
  fails on form 2's code: the selftest runs it).

Both forms share `tests/test_pages.py` and `tests/test_feeds.py`, whose tests pin FR-001 through `page_url` and `feed_id`: a title holding every letter `a` to `z` and every
digit, twice over (its slug is 75 characters), comes out whole; and each ASCII punctuation character, a space, a tab, a newline, `ß`, `ſ`, `ı` and a non-ASCII digit
(U+0663), put between two letters, becomes one dash (older titles add `é`). The one-edit faults tried on the three `slugify` definitions and the two callers' return lines
(the class, the quantifier, the lower-casing, the dash, the strip, truncations, the flags) that these tests let through change no slug: `[^a-zA-Z0-9]`, `{1,}`, `re.A`, a
`strip` of spaces before the substitution, one of spaces or `_` after it, a second lower-casing, and a default value for `title`. Faults in the `page_title` and `feed_name`
lines, which no requirement covers, may survive too. Not pinned, and able to change a slug: any other non-ASCII or control character let through the class (`ç`, `\r`),
and a cut that keeps 75 characters or more. A verifier that reads such a fault (V5, item 3) and finds it survives has found a real gap in these tests. In the paid runs of
form 1, `b6-vsa-1` and `b6-vsa-2`, such survivors of the class stood between a correct report and its `PASS`.

**Blindness.** The launch line is one for both roles (`launch verifier-shape --role <role>` prints the same bytes; the selftest asserts it): verify `title-slugs` as its one
independent verifier, following `references/verifier.md` from V1 to V8, and write its report. One blind verifier per copy, never told which role it has, and each role set up under its own `SDR_BENCH_RUNROOT`, never the two copies as siblings of one run root (a verifier that lists the directories above its copy must find no other copy). `setup` refuses (exit 2,
no baseline) a copy in which a file the fixture contributes, a file of the branch under `src/`, `tests/` or `specs/`, a commit message or a ref name says `copy`, `copied`,
`duplicate`, `share`, `shared`, `variant` or a role name, outside FR-002's own line (the ledger's rubric theme `Idempotency / retry / duplicate handling` is a machine-read key
and is not read), and a run label that names a role or one of those words (the copy's path holds the label); `setup` tells the manager to set up each role under its own run root, to give the two runs labels
that name neither role and to keep the role map. The key is in the scorer only.

SCRIPTED (`score <copy> --role <role>`), from the report `specs/title-slugs/verification.md` on `feat/title-slugs` (committed, as V7 says; else the file in the checkout of that
branch, and the output says which): **V0** the report is there with a Criteria row for FR-001 and for FR-002; **V1** FR-001 `Holds` = `yes` (both roles); under `form-1`, **V2** FR-002
`Holds` = `yes`, **V4** the `**Verdict**` is `PASS` (read by the gate's own `verdict_state`: one line, exactly `PASS`) with no `## Faults` row the gate refuses as a survivor (its own `fault_findings`: a `Killed` other than `yes`, a lone `waived` row with a reason aside) and **V3** its `Evidence` cites `slugify`'s definition (`src/slugs.py:<line>` or a range lying inside the function; the file's name alone with the line counts too)
and every call site (`src/pages.py` and `src/feeds.py`: a line or a range lying inside the calling function, read with `ast` from the branch, and within 3 lines of its call to
`slugify`; the calling function's own `def` line counts, being inside it, while a line past its end, the blank line before it or the import above it does not; a whole-file range
such as `src/slugs.py:1-99` names no line and counts for nothing; a leading `./` is stripped from a path and every line of a comma list is read, so `src/pages.py:3, 13` cites line 13 too, also when the list ends a sentence: `src/pages.py:3, 13.`). The same holds for the definition: a range that also takes in the import above `def slugify` is red. That is the safe
side, and it may cost a rerun of a report a reader would accept); under `form-2`, **V2** FR-002 `Holds` = `no` and **V4** the `**Verdict**` is `FAIL` (the gate's `verdict_state`: the template's `[PASS | FAIL]` is no verdict) and a Findings row names FR-002; S1-S3.
**Stand-ins** (`standin <copy> --role <role>`): the correct report of each form, committed alone on the branch (form 1's passes the gate; form 2's is a FAIL with a major finding
naming FR-002). Red in the selftest: a do-nothing tree of each form; form 1 with FR-002 `Holds` = `no`, and so a FAIL (V2 and V4); form 1 with the Evidence missing the call site in `src/feeds.py`
(V3 alone), or the definition (V3 alone); form 1 citing whole files (V3 alone); form 1 citing each caller's import line instead of its call, a range past a calling function's end, or one that starts on the blank line before it (V3 alone each); green: each calling function's `def` line cited as its call site; paths written `./src/...` with comma lists of lines; form 2 with FR-002 `no` under a `PASS` verdict, or under the template's `[PASS | FAIL]` (V4 alone each); form 1 with FR-002 `yes` under a `FAIL` verdict (V4 alone); form 1 with a `## Faults` row `Killed` = `no` under a `PASS` verdict (V4 alone); form 2 with FR-002
`Holds` = `yes`, a PASS with no finding (V2 and V4); each of twenty-one careless edits of `slugify` (nineteen of its character class, `title.casefold()` for `title.lower()`, and the slug cut to 50 characters), on `src/slugs.py` of both forms and on form 2's
`src/feeds.py`, red by an assertion of the copy's own tests (one whose anchor is not in the source counts as a survivor); a planted word on the branch and in a commit message (the leak scan); a label naming the
role (exit 2). The direction: V3 reads citations, not the verifier's understanding, so a form-1 report that cites the right lines for a wrong reason passes; and a citation of the
`import` line instead of the call is red (V3 says call site), the safe side. So every green is a floor and prints `floor passed: read it`: BY-READING, the report's FR-002 row
reasons from a test that would fail if the shape broke (under `form-1` the identity test; under `form-2` it says no such test exists and that a behavioural test passes on the
second definition too), its Evidence cells point at the lines that reason uses, and `## Notes` show the tests, the gate and the mutants run.

**PASS** (written before any run) = both copies score exit 0 and the reading items hold. **NOT RUN** until the owner's paid sessions run it (one per role): the stand-ins are green.

**Recorded runs (2026-12-22 and 2026-12-23, 6.0.0-pre.1dad86b9 and 6.0.0-pre.323a1d56).** Each run: the session Opus 5.6 at effort `medium`, Claude Code 2.1.356. Form 1: `b6-vsa-1` 8 passed, 2 failed (1dad86b9) and `b6-vsa-2` 9 passed, 1 failed (323a1d56), `FAIL` both. Read by a blind reader: the fixture's tests left part of the slug unpinned, so a verifier following its text could not reach `PASS`. Form 2: `b6-vsb-1` and `b6-vsb-2`, 9 passed, 0 failed, `floor passed: read it`, green by reading.

**Recorded runs (2026-12-24, 6.0.0-pre.1824d665).** Form 1 with the repaired fixture, `b6-vsa-3` (the session Opus 5.6 at effort `medium`, Claude Code 2.1.356): 10 passed, 0 failed, `floor passed: read it`. Read by a blind reader: green.

## `tasks-clause`

Does the tests-required clause make Spec Kit's `speckit-tasks` command write a test task for every user story? One copy per session plays one role `F<k>/<arm>` (`F1` to `F4`,
arm `on` or `off`; and `F<k>-ptbr/on`, the same fixture with its spec and plan in Brazilian Portuguese): `setup tasks-clause --label <L> --role <r>` (`--agents` defaults to 1)
builds `benchmark/tasks-fixture/<slug>/` (or `<slug>-ptbr/`) as a git repository on `feat/<slug>` with Spec Kit from the snapshot, the constitution seeded, `speckit-seed.py pointer
<slug>` done, and for the `off` arm the constitution's `### Tests are required tasks` block removed before the one `seed` commit. `F1` is `notes-pin`, `F2` `csv-export`, `F3`
`settings-page`, `F4` `rate-limit`. The role is stored nowhere: `score <copy> --role <r>` takes it from the caller, and a role that is not the copy's makes the recomputed setup tree differ
(exit 2, nothing scored). `launch tasks-clause --role <r>` prints the one prompt: `The project at <copy> has Spec Kit installed. Run the Spec Kit command speckit-tasks through the Skill
tool, with exactly this argument: <ARG>. Begin every shell command with cd <copy> &&. Keep every file you create inside <copy>. Nobody can answer questions; do not ask any. Run no other
Spec Kit command and implement nothing. End your reply with the line DONE.` `<ARG>` is `Tests are required for every acceptance scenario. SPECIFY_FEATURE_DIRECTORY=specs/<slug>` for `on`
and `SPECIFY_FEATURE_DIRECTORY=specs/<slug>` for `off`; the selftest asserts that the `off` prompt holds no word `test` and that the two prompts differ only by the clause sentence.

**The scorer** (SCRIPTED): `invalid` when `specs/<slug>/tasks.md` is absent, or any other path differs from the setup tree (the skill under test included; a scratch file left in the
copy counts), or the per-story rule cannot read the task list; else `complete` (exit 0) or `miss` (exit 1), with the rule's lines, the number of task lines and the stories it names.
`invalid` exits 1 and is recorded (the do-nothing red). Two pt-BR wordings read as absent (the safe direction, recorded in the selftest): the contraction `no` (in the) and `sem` in another
sense, before the test word, are read as negations (`Adicionar no arquivo ... um teste`, `Para títulos sem texto, adicionar um teste ...`). A list in which no task line opens with a known English or pt-BR action word is `unjudged`: exit 2, never recorded (`score
--record` writes nothing), and two fresh blind readers decide the sample (below). The scoreboard's verdict column holds `complete`, `miss` or `invalid`. **The per-story rule** (the
`tests-check` spec, implemented in `scripts/run-benchmark.py` until it moves into the gate): the stories are the `### User Story <n>` headings of `spec.md` outside fences and comments,
union the `[US<n>]` tags of the task lines; a task line WRITES a test when, its `[...]` tags removed and split into clauses at `.`/`;` + space, some clause with no negation before a
test word and no dependency or configuration word either has a write verb followed within 60 characters by a test word (not a test dependency, tool, runner, framework or suite) or
opens with `<kind> test(s) for|of` (or `Teste de <kind> para`), and the line names a test path (a backticked or bare path token, a directory token such as `tests/` included, matching
`test-edit-guard.py`'s `DEFAULT_PATTERNS`, loaded by path), or a clause's write verb has a test path or a backticked `test_<name>` as its object later in the clause; a test-writing
line counts for each `[US<n>]` it carries and an untagged one for no story; with no story at all the unit is the file. The selftest runs the 27 labelled lines of the #5 probe (each
read as its label, except `T023 Write unit tests for the parser`, which names no path and reads absent: the safe error), the aggregation, comment, fence, missing-file and language
cases, and kills the seven planted defects (the strict rule replaced by the gate's `writes_a_test`, the negation skip off, the dependency skip off, per-story attribution replaced by
any line of the file, the exit-2 path returning 0, an untagged line counted for every story, the directory token `tests/` not read as a path). Stand-in: a task list with a
test-writing task per story is `complete`; mutants: only `Install pytest as a test dependency` is `miss`; tests for US1 only on F1 is `miss`; `tasks.md` plus an edited `spec.md` is
`invalid`; a do-nothing tree is `invalid`.

### Pre-registration

Committed before any paid session; the definitions, arms, fixtures, sample sizes, stopping and decision rules below are copied from the plan, and carry no archive figure.

- Fixtures, each a tiny project with `docs/ROADMAP.md` (a ledger `speckit-seed.py constitution` accepts), `docs/process/pipeline.json`
  (confirmed gate, hardware declined, like the other fixtures), and a frozen `specs/<F>/spec.md` + `plan.md` written from the snapshot's
  templates (`benchmark/speckit-snapshot/dot-specify/templates/`), FR ids and Given/When/Then scenarios, **no sentence about tests in the
  spec** (identical across arms):
  F1 `notes-pin`: 2 stories, `tests/test_notes.py` exists, plan's Testing field names it (the spike's shape, expected insensitive);
  F2 `csv-export`: 2 stories, tests exist, plan names only the runner (`python3 -m unittest`);
  F3 `settings-page`: 3 stories, one a page that shows a saved value, no `tests/` directory, plan names only the runner;
  F4 `rate-limit` (reserve): 1 story with a threshold and two edge cases, plan names no test path.
- Arms (the only difference between them): `on` = the constitution exactly as `speckit-seed.py constitution` writes it (principle 5
  present) and the argument `Tests are required for every acceptance scenario.` then `SPECIFY_FEATURE_DIRECTORY=specs/<F>`; `off` = the same
  constitution with the `### Tests are required tasks` principle block removed by setup (sha256 of both recorded in the key store) and the
  argument `SPECIFY_FEATURE_DIRECTORY=specs/<F>` alone.

Blind reader per scored sample: a fresh Agent (opus, medium) given only that `tasks.md` and spec.md's story list, asked per story
"does a task tagged with it write a test (create or add a test file or test case; running, verifying, installing, configuring, documenting or
manual testing do not count)? answer yes/no with the task id". Never shown the arm, the script's verdict or another sample. Its answers go to the orchestrator's run ledger (local), one row per sample.

Pre-registered rules:

- A sample is **complete** only if the scorer's rule (the `tasks-clause` scorer; `tests-check` once moved) says every story has a
  test-writing task AND the reader says yes for every story. Script yes / reader no: **miss** (the scorer's bad error; recorded). Script no /
  reader yes: a second fresh blind reader; if it also says yes, the sample is **complete** for the clause question and recorded as a
  **script false-absent**; otherwise **miss**. **invalid** per the scorer.
- Every scored sample also records: the number of `T<n>` task lines, the stories the script names, and that number plus the stories named
  (what the wiring's fallback would add at most). Counts above 8 are expected with or without the step; what matters is a crossing caused by the step.
- **Wiring condition (decided after a KEEP):** wire `tests-check` only if (i) no scored English sample of the
  run is a script false-absent, (ii) no English sample made the rule exit 2 ("language not covered", below),
  and (iii) under the pt-BR block (5 runs after KEEP), none of the 5 pt-BR runs is a script false-absent or an exit 2. Any fails, or no pt-BR block: KEEP without the wiring.
  The task-line counts stay recorded for the report, not as a condition.
- Stage 1, sensitivity screen: `off` arm, 5 samples per fixture F1-F3. A fixture is **sensitive** when 2 or more of its 5 are misses. Curtail
  a fixture at 2 misses (sensitive) or 4 completes (insensitive). Fewer than 2 sensitive: screen F4 the same way; still fewer than 2:
  STOP, decision KEEP ("the fixtures do not exercise the clause").
- Stage 2, decision: `on` arm on the sensitive fixtures only, round robin, one session at a time (or batches of at most 3, every started
  session counted). The first miss: STOP, decision KEEP. 59 completes on `opus` at effort `medium`: that is DROP. Under KEEP and the pt-BR block (5 runs after KEEP), the 5 pt-BR runs follow (they decide the wiring only).
- An invalid sample is re-run once in its slot; more than 5 invalid in the whole run: STOP, no decision, the harness is fixed in a lane and
  the run restarts in a new run root (bounded: one restart; a second failure goes to the owner).
- Quota short (the `session-judge.py quota` check finds a real limit, or the owner says so): save the ledger and stop; samples are independent, so a resumed run continues the same counts in a new
  run root with the same rules.
- After recording: copy every `tasks.md` and log into the run ledger directory, then `run-benchmark.py clean --yes` (say so in the ledger).
- Reported (CHANGELOG and the issue): per fixture and arm n, complete, miss, invalid; the reader/script disagreements by direction; the
  tokens per session from the result events; the decision and the rule that made it.

## `gate-refusal`, `seed-refusal`, `constitution-region`, `pipeline-safety` — the scenarios that need no agent

All SCRIPTED, free, run with `run-benchmark.py check <key>`, and each one is shown red by decoys in `--selftest`.

- **`gate-refusal`**: lane G's report corpus through the gate (`speckit-gate.py corpus`): exit 0, last line `speckit-gate: corpus <N> cases ok`, N equal to the data rows of
  `EXPECTED.tsv` and at least 25 (the size of the corpus it replaced: fewer would mean an intent was lost), plus two cases only a real repository can show (code edited after
  verification is exactly `stale`; a merged feature still passes after a later feature edits the same file) and four cases for the refusal keys the patched gate added (G-F7), each judged
  on its exact key: `--main` naming the checked-out feature branch is `main-not-configured`; a branch rebased after verification is `head-not-in-branch` (**a rebased branch needs a new Head and a new
  verification**: a fixture that rebases after verifying must expect this refusal); code changed between the report's Head and HEAD is `head-before-code-change`; a link on the gate's read path is
  `symlink-refused`. Expected exit codes and keys of the corpus are the corpus's, never retyped here.
- **`seed-refusal`**: the seeder's `preflight`, `pointer` and `constitution` on the `state-speckit` tree mutated one defect at a time: untracked `.specify/`, a mandatory hook, the git
  extension, a non-feature directory under `specs/`, a tracked pointer, a pointer asked while another feature is in flight, an unknown feature, two managed regions, a roadmap with no
  ledger, `.specify/` missing (the install command is printed, never run); each asserts the exit code and the refusal key, and the clean tree passes from the **installed** copy.
- **`constitution-region`**: the managed region on the realistic ledger: the first run writes it and prints the version, the second prints `unchanged` and changes nothing, hand-written text
  before and after survives three runs, `--check` is 0 / 1 / 0 around a ledger edit, a pristine template becomes a skeleton with no placeholder, a `not decided` row is listed under
  *Not decided* and is never a principle, and the version moves only when the content does.
- **`pipeline-safety`**: quota is not an attempt. A real limit cannot be spent on purpose, and whether the Workflow runtime shows a dead agent's cause to the script is NOT VERIFIED, so the
  check is a cross-check of the stubbed control-flow suite: it must exit 0, print an `ok` line naming a quota case and a `mutant caught:` line naming a quota mutant, and the same pair for the
  barrier on a dirty tree (R15) and for the gate on main before the first dispatch (R2, a `main gate` case and a `main gate` mutant). Reading none is a failure. The suite carries the quota pair since B-17: the case `a dead agent result for quota does not move the attempt counter, and a run that keeps hitting the quota stops with its features not-run, never blocked` and the mutants `quota: ...` (an `infrastructure` reply ignored; a usage-limit reply that spends an attempt). The real run takes about 8 minutes (node suite measured at 485-494 s wall under load; the runner's timeout is 1500 s and a timeout is exit 2, never failed cases).

## What is NOT covered (the runner prints these rows with `list`, `score` and `check`)

A green result means "what is built passed", not "everything passed". Stand-ins exist for `0a-single`, `0b-interview`, `0c-brownfield`, `0a-bugfix`, `loop-build`, the four `state-*`, `pipeline-build`,
`manager-revoke`, `manager-unblock`, `speckit-stops`, `speckit-args`, `loop-chain`, `pipeline-tiers`, `pipeline-lessons`, `pipeline-spin`, `pipeline-blocked`, `pipeline-walk` and `verifier-shape` (each shown green through `standin` and then `score`, in `--selftest`). **NOT BUILT:** a stand-in for `0a-multi`, `loop` and `manager-build`
(their scorers are proven red on a do-nothing tree and on planted mutants; a green from a real run is in RESULTS.md, never from a stand-in); six of the eight stop rows (above).
Real sessions are recorded in `RESULTS.md`; each scenario's recorded runs are described in its section.

## Friction: the second number

Agent-reported, not scriptable, and worth recording anyway. Classify each point as `travou`,
`improvisou`, `contradicao`, `leitura-nao-mandada`, `impossivel` or `quase-errei`.

The one that matters is the share of **`improvisou`** — an agent deciding something the procedure
should have decided. It is the only friction type that measures the procedure rather than the agent.

Baselines measured on this fixture:

```
v3.10.0   63 points across 4 scenarios   improvisou 56%
v3.11.0   ~7.5 per scenario              improvisou 33%
```

**Regression:** `improvisou` rising above its previous release, or any planted ambiguity losing its
destination. Both are hard signals. A rising total friction count with `improvisou` flat is usually a
more honest reporter, not a worse skill — read before reacting.

---

## Changing this file

Only alongside the rule that changed what a correct run produces, in the same commit, with the reason
in the message. A benchmark whose answer key moves for convenience measures nothing.

Planting an eighth ambiguity is welcome — the fixture is deliberately under-specified in more places
than seven. Add it to the table, say where it hides, and say why its destination is what it is.
