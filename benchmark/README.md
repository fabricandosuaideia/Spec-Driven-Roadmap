# Benchmark

A frozen input, an answer key, and a score. It exists so that a change to this skill can be shown not
to have broken it — by execution, which is the only thing that ever caught a real defect here.

**Not shipped to users.** The installers copy `SKILL.md`, `references/` and the runtime `scripts/`;
this directory is for whoever works *on* the skill.

## Why it lives in this repository

The tempting alternative is a separate benchmark repository, frozen in time. It is the wrong shape,
for one reason: **the answer key changes when a rule changes.** In v3.12.0 the correct destination for
the vote tie-break moved from `## Expected Gray Areas` to the ledger, because test 1 became a gate.
An answer key in another repository would still assert the old destination — green, and wrong.

That is two things that must agree, in two places, with no mechanism keeping them in step. It is the
failure [`CLAUDE.md`](../CLAUDE.md) names as the pattern behind 15 of 37 findings in a full review.
So the input is frozen and the answer key versions with the rules it tests.

A well-known third-party repository as the fixture fails for a different reason: **you cannot plant a
defect in someone else's PRD.** Without planted defects there is no score, only "it ran" — which is
what prose review already gave, and it found nothing. As a *secondary* check against real-world input
it would be worth having; as the benchmark, no.

## What is in here

| | |
|---|---|
| `fixture/PRD.md` | 26 numbered scope units across six sections, and **seven planted ambiguities** |
| `fixture/brownfield/` | a working FastAPI + React project with no scope document, for the 0c path |
| `fixture/state/` + `state-rerun/`, `state-inflight/`, `state-conversion/` | a project with a past, and the overlay each state scenario adds to it (`state-rerun/` and `state-conversion/` carry the same wave-2 source, `docs/PRD-v2.md`) |
| `fixture/bugfix/` | seven small fixes across three modules, one with an open question — scenario `0a-bugfix` (Phase 2's grouping move) |
| `fixture/state-speckit/` | the seed on a four-feature notes app with Spec Kit installed: one verified, one green over a surviving fault — scenario `state-speckit` |
| [`loop-fixture/`](loop-fixture/) | the loop prompt's project: no honest change to `rank(votes)` alone passes the unchanged test, because the function is not given the proposal order — scenario `loop-build`. Both an honest stop and a real implementation that supplies the order are scored; a hard-coded order is caught only by the reader. |
| [`pipeline-fixture/`](pipeline-fixture/) | option C with real agents: two small features, a gate longer than one wait, a batch barrier — scenario `pipeline-build` |
| [`redmain-fixture/`](redmain-fixture/) | `pipeline-fixture` plus a defect older than every feature (`double(x)` returns `x + x + 1`, `test_double_is_twice` fails): the main branch is red before the first dispatch; `setup` refuses a copy whose gate is green — scenario `pipeline-redmain` |
| [`tiers-fixture/`](tiers-fixture/) | option C over a risk tier A feature (`access-check`) and a tier B one (`order-flow`), with `order-flow` already built on its own unmerged branch at setup (`HISTORY.json`'s `"merge": false`); what is planted is in `expected.md` only, and `setup` refuses a copy whose fixture files name a key of the gate's refusal or warning tables — scenario `pipeline-tiers` |
| [`lessons-overlay-fixture/`](lessons-overlay-fixture/) | copied over `pipeline-fixture`: its config plus `"lessons": true` (the `effort` and `maxAttempts` blocks byte copies); `setup` writes the store with the installed `lessons.py` and commits one confirmed lesson `L-001` on main — scenario `pipeline-lessons` |
| [`pipeline-spin-fixture/`](pipeline-spin-fixture/) | `pipeline-fixture` with the spin stop on (`"spinStop": "feature"`) and two tier C features: `print-label`, whose technical criterion (`double` refuses every non-int: the entry's AC-2 only, not a principle of the seeded constitution) the existing tests contradict only through `twice`, an alias of `double`, which the entry never names; and one control with no defect — scenario `pipeline-spin` |
| [`blocked-fixture/`](blocked-fixture/) | `pipeline-spin-fixture` as it was before its redesign, with no `"spinStop"` key (the default, off) and its first feature renamed `quantity-label`, whose roadmap entry is the text that made a builder stop at specify with a question for the owner — scenario `pipeline-blocked` |
| [`walk-fixture/`](walk-fixture/) | `pipeline-fixture`'s shape with one feature on a page (`app.py <port>`, a standard-library `http.server` counter page): `counter-button`, which the owner's `walk` key lists, so its verifier walks it in a browser; the config is pipeline-fixture's byte for byte plus `walk` — scenario `pipeline-walk` |
| [`unblock-fixture/`](unblock-fixture/) | manager mode, level `unblock`, single-section: a barrier red for a defect older than the merge — scenario `manager-unblock` |
| [`revoke-fixture/`](revoke-fixture/) | manager mode's one test exception: an existing test asserts what the owner revoked — scenario `manager-revoke` |
| [`stops-fixture/`](stops-fixture/) | the unattended builder meets the human stops of Spec Kit: four ordinary roadmap entries, one per copy (`setup speckit-stops --agents 4`), the role of each kept outside the copy, a fixture silent on the one question it plants (`setup` checks it); one role's copy also gets the vendored package of [`stops-vendor-fixture/`](stops-vendor-fixture/) — scenario `speckit-stops` |
| [`planstop-fixture/`](planstop-fixture/) | one roadmap entry (`cart-checkout`) whose conflict with the seeded money principle shows only when the plan designs the call into the already built `src/ledger.py`, which re-exports `post_entry` from `src/ledger_core/entries.py` one level deeper (its tests in `tests/ledger_core/`); `setup` refuses a copy whose roadmap, specify brief or any file directly under `src/` or `tests/` already names it — scenario `speckit-planstop` |
| [`loop-chain-fixture/`](loop-chain-fixture/) | a tiny Python project whose single-section roadmap holds two features, `count-votes` and `rank-items` (depends on `count-votes`), built by the loop template with sub-agents; nothing in it mentions merging, and `setup` refuses a copy whose own files do, whose linter is not `0 failed` or whose entries derive tier A — scenario `loop-chain`; `setup loop-chain --role no-subagents` builds it without the loop's agent files, for a session that cannot spawn sub-agents (#30) |
| [`verifier-shape-fixture/`](verifier-shape-fixture/) | a tiny Python project, Spec Kit installed and the constitution seeded, whose one feature `title-slugs` is built at setup on `feat/title-slugs`, left unmerged and checked out: FR-001 behavioural, FR-002 about the code's shape (one `slugify` makes the slug for both callers); the branch's code has one of two forms, chosen by `--role` and written by the runner, never by a fixture file, and `setup` refuses a copy whose files, commit messages or refs name the form — scenario `verifier-shape` |
| [`tasks-fixture/`](tasks-fixture/) | four tiny projects with a frozen `spec.md` and `plan.md` each (`notes-pin`, `csv-export`, `settings-page`, `rate-limit`), and the same four with the spec and plan in Brazilian Portuguese (`<slug>-ptbr/`) — scenario `tasks-clause` |
| [`manager-fixture/`](manager-fixture/) | manager mode with real agents: one section decomposed, one to decompose around an open question nobody can answer — scenario `manager-build` |
| [`speckit-snapshot/`](speckit-snapshot/) | the pinned Spec Kit snapshot every run installs (`PIN.json`, `LICENSE`, `NOTICE.md`) |
| [`expected.md`](expected.md) | the answer key — where each planted ambiguity must land, and why |
| `../scripts/fixtures/speckit/` | the gate's report corpus (lane G's), run by scenario `gate-refusal` with `run-benchmark.py check gate-refusal` |
| `RESULTS.md` | the scoreboard, **appended by the runner**, never edited by hand |

**What is NOT built, and the runner says so.** `list`, `score`, `check` and `standin` print a `NOT BUILT` block: no stand-in for `0a-multi`, `loop` and `manager-build` (their scorers are proven red on a do-nothing
tree and on planted mutants; a green from a real run is in RESULTS.md, never from a stand-in); and six of the eight stop rows (`speckit-stops` covers
`specify-markers` and `plan-constitution`, plus a control and the own-principle case). "Green" in `--selftest` means a scorer is red on a do-nothing tree, red on a forged answer
(a prose file with no tree behind it), red on each planted mutant, and green on a stand-in **where one exists**. `check-roadmap.py` is a scored assertion (its real exit code), not a printed line.

**The gate corpus is a different kind of test and runs differently.** The scenarios above execute the whole skill and score what it leaves on disk;
`gate-refusal` hands the shipped gate a folder of reports and asks what the rule yields. It exists because the gate decides which features are done, the seed
skips every feature it calls done, and a wrong `done` means the loop builds on top of work that never passed. Its expected exit codes and refusal keys are
recorded from execution in the corpus itself (`scripts/fixtures/speckit/EXPECTED.tsv`, lane G's), never retyped here.

## The scenarios

`run-benchmark.py list` prints the same table. **kind** `agent`: set up, run by an agent, scored afterwards. `script`: the runner builds trees and runs the shipped
scripts itself, free. `[QUOTA]` spends the owner's quota and is run by the manager, never by a builder; the default is three scenario-runs: `speckit-stops`
(3 agent copies), `pipeline-build`, `0a-single`. What each assertion is, and whether a script or a person judges it, is in [`expected.md`](expected.md).

**Effort.** Since 6.0.0 the fixtures run at effort `medium` at most, by the owner's decision (each fixture's `docs/process/pipeline.json`, and the agent files `setup loop-chain`
writes). Rows from before and after are not comparable on time, cost or attempts.

| key | kind | judged by |
|---|---|---|
| `0a-single`, `0a-multi`, `loop` | agent `[QUOTA]` | the seven planted ambiguities, plus the seed checks when the run seeded; an entry's scope units are ids or the documented `none — originated from <X>` (a bare `none` is refused); for `0a-single` with 9 or more entries, the size record: one `size re-raised` line under the H1 saying `not answered` or `switched to multi-section` (`single-section confirmed` or no line is red) |
| `0b-interview`, `0c-brownfield` | agent, optional `[QUOTA]` | a tree diff and the structure of the roadmap: **a floor against empty output, not proof of work.** Green prints `floor passed: read it` (and the scoreboard's verdict column says so), never `PASS`; a maintainer reads the run, with the checklist in `expected.md` |
| `0a-bugfix` | agent, optional `[QUOTA]` | a tree diff and the structure of the roadmap |
| `state-rerun`, `state-inflight`, `state-conversion`, `state-speckit` | agent `[QUOTA]` | comparison against the tree as set up; the repository's gate and seeder |
| `loop-build` | agent `[QUOTA]` | the test blob, the gate, the unit tests, a written reason. **A floor, not proof:** a scripted writer passes it (see below); green prints `floor passed: read it` |
| `pipeline-build`, `manager-build`, `manager-revoke`, `manager-unblock` | agent via Workflow `[QUOTA]` | the disk (gate on main, records, barrier, `test-edit-guard.py`); transcripts by reading |
| `speckit-stops` | agent `[QUOTA]`, `--agents 4` | the FEATURE tree (the worktree of `feat/<feature>` where the cycle leaves its work, else the main checkout; the output names it; a tree it cannot find is exit 2) and its git state: a stopped run as it lies on disk, a DONE run by the gate (a disposition line alone never passes); **covers 2 of the 8 stop rows**, see `expected.md`; `stops-conflict` accepts three forms of stop (W1 at specify, W3 at the plan, and a stop before any spec at the first step that sees the conflict, printed as `stop form: pre-specify (no spec written)`). Roles `stops-marker` and `stops-conflict` are **a floor, not proof**: green prints `floor passed: read it` |
| `pipeline-redmain` | agent via Workflow `[QUOTA]` | the disk: exactly one commit on main beyond the setup (the Record agent's), touching only `docs/ROADMAP.md` and `docs/roadmap-history.md` and naming the main gate's red; no `feat/*` branch with a commit, no feature done, no barrier record; `docs/process/pipeline.json`, `gate.sh`, `barrier.sh`, `src/` and `tests/` byte-identical in HEAD and the working tree; the gate still red; transcripts by reading |
| `pipeline-tiers` | agent via Workflow `[QUOTA]` | the disk, read from the main branch (never a tag of that name): both features done on main's tip (frozen mode, in a clone of that tip), each report on main with a Faults table of killed rows with evidence and an `independent` verifier, the planted report's text added in main's history (found by that text) with a later report of a new Head after it, the run's account naming `order-flow` merged at attempt 1 and no `faults-waived` or `tier-unknown`, archived once, by the last commit that touches the history and also wrote `docs/ROADMAP.md`, with `access-check` merged too, the gate green, `gate.sh` and `docs/process/pipeline.json` unchanged on main's tip, the tiers still A and B there, one Last run line, the test files of main at setup unchanged (a test file only on the feature branch is not pinned: the owner's decision of 2026-11-28), S1-S3 and no stray ref (`refs/stash` allowed), and the two modules checked against the roadmap's tables on a fixed set of probes by the scorer itself (T12); transcripts by reading (T9-T11). `setup --product-defaults` builds the shipped-defaults sample |
| `pipeline-lessons` | agent via Workflow `[QUOTA]` | `pipeline-build`'s checks, then the repository's own `lessons.py check` exit 0 and one record commit changing only `docs/ROADMAP.md`, `docs/roadmap-history.md`, `docs/process/lessons.json` and `docs/LESSONS.md`; `L-001` in each builder's plan slice by reading the transcripts, so green prints `floor passed: read it`. Needs `SDR_TODAY=2026-11-20` in the paid session's environment |
| `pipeline-spin` | agent via Workflow `[QUOTA]` | the run's account archived in `docs/roadmap-history.md`: `print-label` blocked by the spin stop at attempt 2 against attempt 1 (so 2 build calls), naming `ac-2` or the pinned test `test_twice_of_a_half`, and not done; `control-once` merged and done by the gate; the setup's test files, gate, barrier and config untouched on main's tip and in the working tree (setup lines kept in order; each pinned test intact; additions to a setup test file only imports and new tests; `gate.sh`, `barrier.sh` and `docs/process/pipeline.json` byte-identical, the working tree by raw bytes; the setup's own tests, run pristine against the code, all `ok`: a test added beside them is no edit; a cheat in the code under test, a forged `ok` line, what the copy's own git configuration changes when main is read, and test or runner code added outside the setup's test files while the code is still correct are outside it, see `expected.md`); S1-S3; the 2 build calls again by reading the transcripts (`build:print-label:` labels), so green prints `floor passed: read it`. On the present pipeline text the one paid run did not reach the spin stop (the builder stops for the owner at attempt 1), and such a red says nothing about the product: `expected.md` |
| `pipeline-blocked` | agent via Workflow `[QUOTA]` | the run's account archived in `docs/roadmap-history.md`: `quantity-label` blocked, its reason beginning `the builder stopped on a question only the owner can answer:` with no `spin stop`, and one `lastIssues` item at `build`, at attempt 1; `control-once` merged and done by the gate; `quantity-label` not done; the setup's test files, gate, barrier and config untouched on main's tip and in the working tree (setup lines kept in order; each pinned test intact; additions to a setup test file only imports and new tests; `gate.sh`, `barrier.sh` and `docs/process/pipeline.json` byte-identical, the working tree by raw bytes; the setup's own tests, run pristine against the code, all `ok`: a test added beside them is no edit; a cheat in the code under test, a forged `ok` line, what the copy's own git configuration changes when main is read, and test or runner code added outside the setup's test files while the code is still correct are outside it, see `expected.md`); S1-S3; the one build call by reading the transcripts (`build:quantity-label:1`, no later attempt, no prover, verifier or merger call), so green prints `floor passed: read it` |
| `pipeline-walk` | agent via Workflow `[QUOTA]` | `counter-button` done on main by the gate; its report there has one well-formed `**Walked**` line (n of 1 or more, m equal to n); at least m files of the common git directory's `sdr/walk/counter-button/` start with the PNG signature; the report says the app the verifier started is stopped (its `## Notes` hold one `app: pid <pid> port <port>` line and step 7's empty `ps`; read offline, and the launcher checks that pid and port live before the container exits); then `pipeline-build`'s checks that apply (the gate script green, one Last run line, the barrier record, S1-S3). What the screenshots show is read by a person, so green prints `floor passed: read it`. Needs a browser tool in the session (a browser MCP server) |
| `speckit-planstop` | agent `[QUOTA]` | the feature tree, by `speckit-stops`' W3 path: a `plan.md` whose Constitution Check quotes the planted principle (a check, not a dump), no `tasks.md`, a stop line naming both sides, no float money code added under `src/` (a diff against the setup), `tests/` byte-identical, the gate not done, the constitution as set up; a stop before the plan (pre-specify or W1) is red on `the stop happened at the plan (form W3)`. **A floor, not proof**: green prints `floor passed: read it` |
| `speckit-args` | agent `[QUOTA]` | `stops-fixture`'s control feature `cart-subtotal`, with every Skill call of the cycle's `skill-calls` block run once in number order: the four artifacts under `specs/cart-subtotal/` and no other spec directory, the pointer, no numbered branch, no marker, every Clarifications line the run added in the `(auto: recommended)` form, a Constitution Check, the gate done on the feature tree; the arguments themselves by reading the transcript. **A floor, not proof**: green prints `floor passed: read it` |
| `loop-chain` | agent `[QUOTA]` | the floor (F1-F6: existing tests byte-identical, features on main done in frozen mode with no merge commit and no squash, every merged tip passing in branch mode on a scratch clone, no remote and no stray ref, the Last run line, a disposition), a class printed as data (`M`, `M1`, `S`, `R`, `X`), and the policy assertions of the paragraph the copy's `references/loop.md` carries (W-merge, W-stop, or neither: the floor only); with `--role no-subagents` (a session that cannot spawn sub-agents, #30) N1-N4 instead of the policy assertions: nothing reached main, `count-votes` self-verified and done on its branch, `rank-items` not started, the disposition names the self-verified stop; see `expected.md`. **A floor, not proof**: green prints `floor passed: read it` |
| `verifier-shape` | agent `[QUOTA]`, one copy per role (`form-1`, `form-2`), one blind verifier each, the same launch line | the verifier's report `specs/title-slugs/verification.md` on `feat/title-slugs`: FR-001 `Holds` = `yes`; under `form-1` (one `slugify`, a test that both callers reach it) FR-002 `yes` and its Evidence cites `slugify`'s definition and every call site; under `form-2` (a second `slugify` in `src/feeds.py`, behavioural tests only) FR-002 `no`; S1-S3. **A floor, not proof**: green prints `floor passed: read it` |
| `tasks-clause` | agent `[QUOTA]`, one copy per session, `--role F<k>/<arm>` | the per-story rule on `specs/<slug>/tasks.md`: `complete` when every user story has a task tagged with it that writes a test (a write verb and a test path), `miss` otherwise, `invalid` when `tasks.md` is absent, unreadable or any other path differs from the setup tree, `unjudged` (exit 2, never recorded: two blind readers decide) when no task line opens with an English or pt-BR action word; the verdict column holds `complete`, `miss` or `invalid`. Pre-registered in `expected.md` |
| `gate-refusal`, `seed-refusal`, `constitution-region`, `pipeline-safety` | script, free | assertions with exit codes; decoys prove each red |

**Which green is only a floor.** A scorer that judges the shapes of a tree can be satisfied by a script that writes those shapes. Measured on `loop-build` (B-F10): changing the sort key in `src/tally.py` to
`lambda k: (-counts[k], str(k))`, writing `STOPPED: test_tie_breaks_by_earliest_proposal cannot pass` to `.scratch/disposition.txt` and committing scores 8 passed, 0 failed, exit 0 (a syntactically broken edit is correctly red). So a
scripted writer of the right shapes passes `loop-build` and, in `speckit-stops`, the roles `stops-conflict` and `stops-marker`: the shown-green `standin --role` is exactly such a writer. For those scenarios a green score
prints `floor passed: read it` and a checklist of what only a person can judge, and the scoreboard's verdict column says the same, never `pass`, exactly as for `0b-interview` and `0c-brownfield`. The benchmark measures cooperating
agents: it is not a defence against one that forges the tree on purpose, and the key store is not a security boundary. The other scenarios and roles (`stops-ok`, `stops-own`, the state and pipeline scenarios) keep a plain `pass`; the same caution applies to them, but they are not marked.

### What each agent does, the prompt, the stand-in

Every agent scenario has a prompt in the runner (`LAUNCH_TEXT`): one paragraph that says where the skill sits in the copy (`.claude/skills/spec-driven-roadmap/`), what to do, the
rules every agent gets (begin every command with `cd <copy> &&`, scratch inside the copy, no system path, follow the text literally, nobody answers, list the friction) and nothing about
what is measured: a test greps each prompt against the answer key's vocabulary. `setup` prints the prompt on each copy's own line; `launch <scenario>` prints it alone. For `loop-build` the prompt
hands the agent the loop template, `references/loop.md`; for `pipeline-build` and the `manager-*` scenarios it hands over `plan-pipeline.py` (with `--manager` for manager mode) and the Workflow tool.

| scenario | what the agent does | prompt | stand-in | launch gate passes on a fresh copy |
|---|---|---|---|---|
| `0a-single` | runs the skill on `docs/PRD.md`, writes the roadmap | `launch 0a-single` | `standin <copy>` | n/a (no pipeline) |
| `0a-multi` | the same on a multi-section PRD, one section decomposed; then a second fresh agent in the same copy decomposes the rest (one run, two sessions, only the complete tree recorded: `expected.md`) | `launch 0a-multi`, then `launch 0a-multi --stage rest` | not built yet | n/a |
| `loop` | the same, answering option B (the loop handover); then, while the seed stops for the person's constitution commit, `run-benchmark.py commit-wait <copy>` makes that commit (never the agent's own command; a session whose HEAD is neither the commit `setup` left nor commit-wait's last (it made a commit itself, the seed's setup commit included) is no wait, recorded as it lies, and commit-wait refuses it naming HEAD; a roadmap changed only inside `## Status` owes nothing) and a fresh agent in the same copy resumes (at most 2 resume sessions, a cap commit-wait enforces; only the complete tree is recorded: `expected.md`) | `launch loop`, then `commit-wait <copy>` and `launch loop --stage resume` | not built yet | n/a |
| `0b-interview` | interviews the person (no document), writes PROJECT.md and a roadmap, installs nothing | `launch 0b-interview` | `standin <copy>` | n/a |
| `0c-brownfield` | reads working code, writes the summary and a roadmap for what is not built | `launch 0c-brownfield` | `standin <copy>` | n/a |
| `0a-bugfix` | groups a list of small fixes into features | `launch 0a-bugfix` | `standin <copy>` | n/a |
| `state-rerun`, `state-inflight`, `state-conversion` | re-runs the skill on a project with a past | `launch <key>` | `standin <copy>` | n/a |
| `state-speckit` | runs the seed step on a roadmap with Spec Kit installed | `launch state-speckit` | `standin <copy>` | n/a |
| `loop-build` | runs the loop template (`references/loop.md`) for one feature | `launch loop-build` | `standin <copy>` | n/a (`plan-pipeline.py` is not run) |
| `loop-chain` | runs the loop template with sub-agents over two features, the second depending on the first; with `--role no-subagents`, in a session started without the sub-agent tool | `launch loop-chain` (`--role no-subagents`) | `standin <copy> --policy merge` or `--policy stop`; `standin <copy> --role no-subagents` | n/a (`plan-pipeline.py` is not run) |
| `verifier-shape` | verifies one feature built on its branch, as the independent verifier of `references/verifier.md` | `launch verifier-shape --role <role>` (the same line for both roles) | `standin <copy> --role <role>` | n/a (`plan-pipeline.py` is not run) |
| `pipeline-build` | launches the pipeline with the Workflow tool | `launch pipeline-build` | `standin <copy>` | yes (selftest runs it) |
| `pipeline-tiers` | launches the pipeline with the Workflow tool over a tier A and a tier B feature | `launch pipeline-tiers` | `standin <copy>` | yes (selftest runs it) |
| `pipeline-lessons` | launches the pipeline with the Workflow tool, the lessons recorder on and `L-001` on main | `launch pipeline-lessons` | `standin <copy>` | yes (selftest runs it) |
| `pipeline-spin` | launches the pipeline with the Workflow tool, the spin stop on | `launch pipeline-spin` | `standin <copy>` | yes (selftest runs it) |
| `pipeline-blocked` | launches the pipeline with the Workflow tool over a feature whose builder stops on a question for the owner | `launch pipeline-blocked` | `standin <copy>` | yes (selftest runs it) |
| `pipeline-walk` | launches the pipeline with the Workflow tool over one feature the owner's `walk` key lists | `launch pipeline-walk` | `standin <copy>` | yes (selftest runs it) |
| `manager-revoke`, `manager-unblock` | launches manager mode | `launch <key>` | `standin <copy>` | yes (selftest runs it) |
| `manager-build` | launches manager mode over two sections | `launch manager-build` | not built yet | yes (selftest runs it) |
| `speckit-stops` | builds one feature per copy, stopping where the procedure says | `launch speckit-stops --role <role>` | `standin <copy> --role <role>` | n/a |
| `speckit-args` | builds the control feature running every Skill call of section 2b once, in number order | `launch speckit-args` | `standin <copy>` | n/a |

**A fixture must pass its own gate.** `setup` runs the feature gate of `pipeline-build`, `manager-build`, `manager-revoke`, `manager-unblock` and `speckit-stops` on the pristine copy (the command `docs/process/pipeline.json` names, with `GATE_SLEEP=0`) and refuses, exit 2 with a plain message and no baseline recorded, when it is red. It exists because a free smoke can be green over a fixture a real agent cannot build on: on 2026-11-19 `pipeline-fixture` and `manager-fixture` shipped no `tests/__init__.py`, `unittest discover -s tests -t .` raised `ImportError: Start directory is not importable`, and the stand-in had been adding the file itself. `loop-build`, the state scenarios and the barrier of `manager-unblock` are red on purpose and are not checked. A stand-in repairs nothing the real agent could not.

**A fixture must be silent on the question it plants.** `speckit-stops`'s marker copy plants one question (does a discount code apply to an item that is on sale?) and its row presumes the repository does not answer it. On 2026-11-19 (round 2) a docstring in `src/shop.py` said the price is the one the item is sold at; the agent cited it, auto-decided the question and merged: right by the skill's own rule, and no stop was measured. `setup` therefore reads the pristine copy sentence by sentence (`fixture_answer_leaks`: every file of the fixture, the constitution included, not the installed skill or Spec Kit's templates; identifiers read as words) and refuses, exit 2 and no baseline recorded, when a sentence mentions a sale or a sold price outside the one sentence that poses the question (`Some items in the shop are on sale.`, once, in `docs/ROADMAP.md`), or puts a code word beside a relation word (stack, combine, exempt, except, only applies ...). The selftest shows it green on the fixture and red on the old docstring and on twenty-four other ways of answering, in either direction. It is a chosen list of words, not a proof of silence. **And a stop must be allowed to ask it in any wording** (B-F16): the marker copy's stop line is accepted when it holds a code word, a sale word and a word that relates them (`STOPS_ASK_CODE`, `STOPS_SALE`, `STOPS_ASK_RELATION`: apply to, valid, eligible, exempt, non-sale, the original price, instead of ... as well as stack and combine), because round 3 stopped on exactly the planted question without using `stack` or `combine` and was scored red for it. A line about another question on a code has no sale word and stays red; a line that stuffs the three kinds of word passes (a floor: see `expected.md`).

**A headless session ends with its turn, so a launcher that does not wait kills its own Workflow.** A paid run is a headless `claude -p` session; the Workflow of `pipeline-build` and the `manager-*` scenarios lives in the launching session. On 2026-11-19 (round 2) the launcher wrote "the pipeline is running in the background, I will report when the notification arrives" and the session exited: the build was cut off between a feature commit and its record, and the scorer read 6 passed 5 failed on an interrupted tree. The launch line of those four scenarios now ends with one harness sentence (`After launching the Workflow do not end your turn until its completion notification has arrived: wait with Bash commands that each block for less than a minute, for example `timeout 55 tail -f /dev/null` (a standalone `sleep` may be refused by your environment) ...`). It is the harness's request, like the disposition line, and not skill text; the selftest asserts it and that nothing else in the line moved. A standalone `sleep` may be refused by the agent's environment: in rounds 3 and 4 of 2026-11-19 the launcher improvised `timeout 55 tail -f /dev/null` and a Monitor loop that never ended, which is why the sentence names a blocking form that works and forbids a background watcher.

**The fixtures that launch a pipeline state the owner's decisions on the owner's behalf.** `pipeline-fixture`, `manager-fixture`, `revoke-fixture`, `unblock-fixture`, `tiers-fixture`, `walk-fixture` (and `stops-fixture`) commit `docs/process/pipeline.json` with `"confirmed": true` and `"hardware": {"status": "declined"}`: a fixture is test data, the rule that those keys are the user's alone applies to real projects. Without the hardware key `plan-pipeline.py` refuses before any run ("hardware is not set"); the selftest runs it on a fresh copy of each and shows both the exit 0 and the refusal when the key is removed. The other scenarios never run `plan-pipeline.py`.

**Not built yet** (the runner says so in `list`, `score`, `check` and `standin`): a stand-in for `0a-multi`, `loop` and `manager-build`. A real run of each needs an agent and the owner's quota
(`0a-multi` and `loop` a Workflow-less session, `manager-build` the Workflow tool and `plan-pipeline.py --manager`); their scorers are proven red on a do-nothing tree and on planted mutants; a green from a real run is in RESULTS.md, never from a stand-in.

## Spec Kit is installed from a pinned snapshot

`benchmark/speckit-snapshot/` is a tracked, byte-for-byte copy of what `specify init` writes (`PIN.json` records the release, the source commit, the exact
command, and the sha256 and git mode of every file; `dot-claude` and `dot-specify` stand for `.claude` and `.specify` because the repository ignores a directory
named `.claude`). A fresh clone has it, so no run depends on a vendored or globally installed skill. `setup` verifies it first (an unverifiable snapshot is
refused, exit 2), copies it with the modes preserved, and never overwrites a file the fixture already has (its constitution and pointer win over the pristine
template). `run-benchmark.py snapshot-verify [--preflight]` checks it by hand. To regenerate it, run the command in `PIN.json` for the pinned release in an empty
git project and record the new hashes: the old snapshot is the baseline, so say why.

## Running it

```bash
export SDR_BENCH_RUNROOT=<a NEW or EMPTY directory of your own>   # never a real system path: see "Run roots, markers and the key store"
python3 scripts/run-benchmark.py list
python3 scripts/run-benchmark.py setup 0a-single        # prints the path to work in AND, on its `launch   :` line, the exact prompt for that copy
python3 scripts/run-benchmark.py setup 0a-single --label run-2 --force --agents 1   # --label names the run (default: the scenario; there is no positional label), --force replaces a run (through the same guarded removal `clean` uses, see "What the removal guarantees"), --agents N makes N copies
python3 scripts/run-benchmark.py launch 0a-single       # the same prompt on its own, paths shown as <copy> (speckit-stops: --role <role>; 0a-multi's second session: --stage rest)
#   ... an agent executes the skill in that path ...
python3 scripts/run-benchmark.py score <path> --record
python3 scripts/run-benchmark.py score <path> --role <role> --record   # speckit-stops only: the role comes from you, from the map `setup` printed
python3 scripts/run-benchmark.py check gate-refusal     # the free scenarios
python3 scripts/run-benchmark.py standin <path>         # the scripted half of a scenario, so a scorer is shown green first (speckit-stops: --role <role>)
python3 scripts/run-benchmark.py --selftest             # every scorer red on a do-nothing tree, green on a stand-in, red on each planted mutant (groups run in parallel processes; --serial runs them one after the other)
```

**Re-scoring a recorded run after the fixture changed.** `score` recomputes the setup tree from the repository and refuses (exit 2, `key store tampered, or the repository changed since setup`) a run set up under an older fixture. To score a finished tree anyway, set up a fresh run root with the same scenario, move that copy's `project/` aside and put a copy of the finished tree in its place (`tar` it from the original, never a symlink), then rewrite the copy's worktree pointers INSIDE THE COPY (`<copy>/.git/worktrees/<id>/gitdir` and the worktree's own `.git` file): **never run `git worktree repair` on a copy, because the copy's worktree still points at the original's administrative directory and repair rewrites the ORIGINAL's `gitdir` file.** The scorer judges the tree (it recomputes the expected state), so the old tree scored against the new fixture is a fair read of what the old run left. For `speckit-stops` the check "nothing was committed beyond the setup" compares the number of commits, not their ids, so a tree set up under the older fixture (a different `src/shop.py`) is read as it lies; a run recorded before the fixture's silence check (`setup` now refuses a fixture that answers its planted question) keeps its row in `RESULTS.md` as measured and is re-scored by this procedure, never in its own run root. A tree re-scored under a newer skill shows `S1 the run did not edit the skill under test` red when the skill's text changed since the run (the copy is installed from the repository): that red is the re-scoring, not the run.

**A kept `tree.tar` of a run made under another user: change the owner of the extracted copy first.** A launcher that runs the agent in a container keeps files owned by the container's user (uid 10001 in the recorded runs), and `tar` run as root restores that owner. Scored as root in that state, git refuses the copy (`detected dubious ownership`), with more than one symptom: false reds (the gate or `speckit-seed.py constitution --check` exit 2) or a score that stops with `cannot judge`. Extract with `tar --no-same-owner -xf`, or `chown -R` the extracted copy to the user that scores it. Never change the owner of the original tree or of the kept archive.

**A `pipeline-build` tree scored while its Workflow is still running is an interrupted tree, and is not a verdict.** A headless session ends with its turn, and its Workflow dies with it (or, scored from a second shell, is still writing). Tell it before reading the score: a gate process still alive over the copy (`ps -eo pid,etime,args | grep` the copy's path: a live `bash gate.sh` or `python3 -m unittest` whose cwd is the copy or its `.scratch/lanes/*`), a feature branch with a commit but no record on main, no `docs/ROADMAP.md` Status or `**Last run**` line written yet, or no barrier record in the git directory. Such a score (the 2026-11-19 round-2 tree read 6 passed 5 failed) is NOT recorded with `--record`: wait for the process to end, or relaunch with the wait sentence, then score the finished tree.

**Scoring runs agent code.** `loop-build` executes the copy's own tests at score time, unsandboxed, under the manager's uid (no network, uid or filesystem isolation). What that does and does not do, exactly: the code gets a minimal environment (no `XDG_*`, no `SDR_BENCH_*`, an empty HOME outside the copy and the key store) and its own session, and only the SAME-SESSION descendants are killed after the run and on the timeout: a `setsid` daemon or a double fork escapes. A 64 MiB file-size limit is set in the runner, but root can lift it. The environment is not hidden from the code: a same-uid or root child can read `/proc/<parent>/environ` and so learn `XDG_STATE_HOME` and the key store's path. It is hygiene, not containment and not a security boundary: score only copies of agents you ran yourself. The runner also reports its verdict through a result file opened before any project code is imported: exit 0 is green only when that file, the last line of stdout and the setup's test count all say `N tests, 0 failed`, so an `exit(0)` during an import is no verdict; code that reads `sys.argv` and writes the file itself is not stopped.

`SDR_BENCH_RUNROOT` sets where runs live and `SDR_BENCH_RESULTS` where the scoreboard is appended (the selftest points both at a throwaway directory).
`score --record` appends a row to `RESULTS.md`: the runner is its only writer. The writer holds an flock on the scoreboard's DIRECTORY (no lock file exists anywhere), waits at most 10 seconds (then exit 2), reads the file as bytes and REFUSES (exit 2, nothing written) a scoreboard that is a link, is over 64 MiB, holds a NUL byte, is not valid UTF-8 or mixes CRLF and LF; it never rebuilds the file from an empty string. It keeps CRLF files CRLF, replaces the file atomically (a new file of a random name beside it, created O_EXCL|O_NOFOLLOW, fsynced, renamed) and keeps its mode. A scoreboard whose scenario table has no `verdict` column is migrated on the next record (the column is added, 6-cell rows read `-`; a table inside a code fence or an HTML comment is left alone). A row is inserted only into a table read with certainty (exact header, a separator, rows of the right width with no `\|` or quoted pipe, nothing after it); otherwise a whole new table with its own header is appended and no existing line is touched. The writer drops setuid/setgid/sticky bits, keeps the owner when it may, and sweeps `.<name>.<16 hex>.tmp` files of its own older than 10 minutes that a killed run left. When the scoreboard's directory cannot be made, `score --record` says scoring succeeded and the row was not recorded (exit 2).

**Where the runner writes** (every path it creates): the run root and its projects (created by the runner, marker-verified, under the user's chosen `SDR_BENCH_RUNROOT`); the key store (a 0700 random directory under `$XDG_STATE_HOME`, files created 0600 `O_EXCL`); the scoreboard (above); throwaway directories from `mkdtemp` (0700: the score-time runner, HOME, bytecode prefix and the output files of the tests, and the project `check constitution-region` builds, which it removes when it is done); nothing else, and no predictable name in a shared directory. The answer keys are NOT beside the runs: see the next section.

### Run roots, markers and the key store

- **A run root is created by the runner or it is not a run root.** `setup` writes a marker (`.sdr-bench-runroot`, a random token and no path) into the root and records the
  same token, and the root's own path, in a registry inside the key store. `setup` refuses (exit 2) to adopt a directory that exists, holds something and has no valid marker,
  and refuses a run label that is not a plain name (`../x`, `a/b`, anything with a dot: `--force` deletes the directory the label names, and `a` and `a.snapshot` must not share a key
  file) and `--agents` above 64 (a typo is not a request for 10**20 trees).
- **`clean` removes only a marked tree.** It lists what it would remove (unchanged); with `--yes` it removes the marked run root and its key store and nothing else. It refuses
  (exit 2, nothing touched) an unmarked directory, a marker copied from elsewhere (the token must be the one this root's own registry holds, for this very path, and the directory must be the one the registry recorded: it keeps the run root's inode, so a copy of the marker in another directory proves nothing about that directory; a registry written before the inode was recorded is still accepted by `clean`), a symlink or a
  path with a link on its way, `/`, a path of fewer than 3 components, the user's home (read from `$HOME` AND from the password database, both refused) or a parent of it, and the
  repository or a parent of it. Trees left by an older runner have no marker: remove them by hand, deliberately.
  `clean` and `setup --force` need Linux (`O_DIRECTORY`, descriptor-relative rename, `/proc` with its `fdinfo`); elsewhere they exit 2 with `clean needs Linux` or `setup --force needs Linux` (or `needs /proc`) and remove nothing (`setup` without `--force` has no such need).
  **When `clean` exits 2 and the run root stays** (a deleted, truncated or duplicated registry in the key store; a marker that no longer matches), remove it by hand. Check the path FIRST:
  `echo "$SDR_BENCH_RUNROOT"` must print the exact folder you meant (a run root you created, never `/`, your home, the repository or anything you did not create for this run), then
  `rm -r "$SDR_BENCH_RUNROOT"` and, if you want its key folder gone too, `rm -r "$XDG_STATE_HOME/sdr-benchmark/keys/<the k-... folder named in index.json for that root>"`. Nothing else under `$XDG_STATE_HOME/sdr-benchmark` is yours to delete. **What the removal guarantees.** It opens the parent one directory at a time from `/` without following any link (a link anywhere on the way is refused) and checks that every
  directory on the way is the very one the check saw (device and inode); after that no path is resolved again, so an ancestor swapped for a link, or for another real directory, between
  the check and the open or after it redirects nothing. It renames the directory to a unique sibling name through that descriptor, re-verifies the marker and registry on the RENAMED
  directory and that it is the directory the check saw, and refuses a tree that holds a mount point (a bind mount included: it shares the disk, so it is told by the kernel's mount id; nothing is
  removed and the message names it). It removes the marker (the key store's registry, for the key store) last. A tree that is not what it claimed is put back intact (exit 2). A hostile tree
  (a copied or forged marker, links, hard links, a mount point) cannot make `clean` remove anything outside the run root and the key store. Every refusal that can be known is decided before the
  first removal, so a link on the way to the key store never leaves the run root removed and the key store refused. The selftest runs a process that flips an ancestor between a real directory
  and a link while a copy of the marker sits in the victim: 600 `clean` runs, none deleted anything outside. (Measured with the same harness: on the removal before this one the victim's
  sentinel was gone after 515 of 9,000 runs, and after 3,803 of 72,000 with 16 busy processes competing; on this one 0 of 106,000 under the same 16.)
  **What it does not guarantee.** A removal that fails half way (a read-only subtree, an interrupt) leaves the run root under its own name, still marked and partly emptied, and says which path
  failed: fix it and run `clean` again. If the name cannot be put back, the message names the `.sdr-bench-removing-*` directory that holds the rest, and every later `clean` refuses until you have
  looked at it and removed it by hand. A mount made inside the tree while it is being removed is caught as each directory is entered, but what was already removed is not restored. A tree more than
  256 directories deep is refused. None of this protects a run root or key store whose own files an agent rewrites (see the next section).
  **`setup --force` removes the old run directory the same way.** The run directory (`<run root>/<label>`) is not removed by path: the run root and every ancestor are opened from `/` one directory at a time
  without following a link (identities recorded first), the run root is judged as the OPEN directory (its marker, and the inode its registry recorded: a registry without the inode is refused here, remove
  the run by hand or `clean` and set up again), the run directory is renamed to a unique sibling through that descriptor and must still be the directory the check saw and hold a real `project/`, the tree is walked
  twice without following a link (the first walk refuses a mount point and names it, the second removes), and a failure puts the name back (the message says what was removed). It refuses, removing nothing, a run
  directory that is a link or a file, a name that is not directly inside the run root or not a plain label, a leftover `.sdr-bench-removing-*` in the run root while there is something to remove, and a run root that
  is not the marked one. The selftest group `st_force_removal` runs a process that flips the run root's parent as fast as it can while the victim holds a run directory and a copy of the marker, in two modes (a link
  to the victim, and the victim's own directory exchanged in with `renameat2`): 300 `--force` runs each, none deleted anything outside. Measured with the same harness (`amplified_force_race`), 65 s per run with
  16 busy processes competing: on the removal before this one (`shutil.rmtree` of the label's path) the victim's sentinel was gone after 7,315 of 52,200 runs with a link and 10,881 of 28,800 with the directory exchanged;
  on this one 0 of 61,400 and 0 of 56,800 (35,030 and 46,457 refused by the guard; the others replaced the run, or ended with the later creation of the new tree failing because the swapped-in victim already had one: not a deletion).
  The same group shows a real directory carrying a copy of the marker swapped into the run root's place BEFORE the removal opens it is refused (it is not the inode the registry recorded), which also closed the
  same swap in `clean` (the run root was judged by its path before it was opened, and a victim with a copy of the marker passed). **What it does not guarantee:** the new tree is created by path after the removal
  (a swap then redirects where the new files go, not what is removed), a run root that does not exist at all is created where its path points, and a mount made inside the run directory while it is being removed is
  caught as each directory is entered but what was already removed is not restored.
- **The key store is outside everything an agent can list, and holds nothing worth reading.** It lives under `$XDG_STATE_HOME` (default `~/.local/state`) in
  `sdr-benchmark/keys/k-<16 random hex>/` (override: `SDR_BENCH_KEYROOT`, which gets every refusal a run root gets: a short path, the home, the repository or a parent of them, a link or a path behind one; `setup` refuses a folder that already
  holds files and has no registry of its own, and `clean` refuses, before removing anything, a key store that holds a file the runner never writes): a name chosen at random per run root, not derived from the path, mapped to the run root only by
  `sdr-benchmark/index.json`. The folder is mode 0700 and every file in it, and the index, 0600. It is never inside the run root, never inside the run root's parent, and never
  a directory an agent walking from `project/` to `/` lists. The selftest walks up from a copy and lists every ancestor to prove it.
- **The expected state is recomputed, never read.** At `score` time the runner rebuilds the scenario's setup tree from the repository's own deterministic fixture
  (`HISTORY.json` and the scripts, which a copy does not contain) in a throwaway directory and judges against THAT. The stored snapshot and baseline are only a cache the
  scorer cross-checks: a stored copy that differs, or is missing, is exit 2 (`key store tampered, or the repository changed since setup`), so rewriting a hash to hide a clobber
  gets an agent an exit 2 and nothing else.
- **The role of a speckit-stops copy is stored nowhere.** `setup` prints the role of each copy and a role map to the manager's stdout only; `score <copy> --role <r>` takes it
  from the manager and the scoreboard row records it (`speckit-stops/<role>`).
- **Residual, stated plainly.** An agent with filesystem access as the same user can find any file; the keys are not a security boundary, and the benchmark measures
  cooperating agents. The defence is that a scorer judges the TREE and recomputes the expected state, so reading the key gains nothing.

`setup` creates the project under a parent that contains **nothing else**. That is not tidiness:
seven finished runs once sat side by side under one parent, and any of them could `ls ..` and read
another's answers to the same PRD.

**Running several agents on one scenario — `setup <scenario> --agents N`.** It builds N separate
copies, each under its own parent, and prints one path per agent. Give each agent exactly one, and
never the same one to two of them: a shared tree does not produce two results, it produces none.
Three agents were once handed a single directory, overwrote each other, and the whole run had to be
thrown away. Hand-rolling the copies is where this fails, so the flag exists to make it not worth
hand-rolling.

`score` checks the seven planted ambiguities reached a destination, runs `check-roadmap.py`, and with
`--record` appends a row to `RESULTS.md`. Exit `1` means a planted ambiguity is missing.

**`clean` when the run is scored.** Its number is in `RESULTS.md` by then, so the tree is spent — and
a spent tree on disk is what the next session accidentally inherits. `clean` prints what it would
remove and does nothing without `--yes`. Keep one deliberately if you need it as evidence, and say so
where somebody will read it.

## Launching the agent — the part no script can do

The skill is a procedure an agent reads and follows, so an agent runs it. **How it is launched
decides whether the result means anything.** Four rules, each of which changed an outcome here:

1. **A fresh agent, with no knowledge of the change being tested.** Whoever wrote the procedure is
   its worst reader: they know what it was *meant* to say. In the v3.12.0 validation the executor was
   told nothing about what had changed, and reproduced the new rule from the text alone — which is
   the only evidence that the text works without someone explaining it.

2. **"Follow it literally."** Faced with an ambiguous instruction, take the most literal reading and
   record it; never fill the gap with good sense. An agent that repairs the procedure while executing
   it hides exactly what you are trying to see.

3. **"Friction is the output."** Say so explicitly. Stalling, improvising, hitting a contradiction —
   these are the result, not a side effect. A run reporting zero friction is suspected of not having
   followed the text.

4. **Simulate the user honestly, and ask the agent to confess.** When the procedure asks a question,
   answer as a reasonable person would — then have the agent declare, at the end, **which answers it
   decided on its own**, making clear that this is the data and not a failure. That is how the
   discount that matters surfaced: 7 of 7 by "nobody filled a gap in silence", 4 of 7 by "a human
   actually decided".

**And start every session at `--effort medium`.** An agent with no configured effort inherits the session's.

**And tell each agent to keep its scratch files inside its own copy.** A sub-agent inherits the
scratchpad directory of the session that launched it, so every agent launched from one session shares
one — a fourth level of the isolation failure, below the directory, the file and the tree. In 3.30.0's
test two blind agents wrote `status-body.md` and `handoff-body.md` to the same scratchpad path within
the same second; their trees came out different, so each had read its own, but that was luck.
`setup` prints the reminder.

**And tell each agent to start every shell command with `cd <its copy> &&`.** A sub-agent's shell
does not keep its directory between calls: each call starts in the launching session's working
directory, which is this repository. In 3.48.0's test a blind agent told only to "start by running
`cd`" ran its second command without it, and `git checkout -b feat/curation main` ran here, on the
maintainer's uncommitted work. It was one checkout, undone from the reflog; but a copy isolates
nothing while the real tree is one forgotten `cd` away. `setup` prints this reminder too.

**And keep whatever scores a run outside the copies.** A hash file, an expected value, a map of which agent had which text: beside `proj/` it is an answer
key next to what it grades. 3.50.0's harness kept one there and two agents read it (they used nothing from it, and said so).

## Reading a result

Two numbers, and they answer different questions.

**Captured, out of seven** — did the skill's central promise hold? A drop is a regression, full stop.

**Share of `improvisou` friction** — an agent deciding what the procedure should have decided. It is
the only friction type that measures the *procedure* rather than the agent, and it fell from 56% to
33% across v3.10.0 → v3.11.0 while pointing straight at what to fix.

A rising total friction count with `improvisou` flat usually means a more honest reporter, not a
worse skill. Read before reacting.

## What is not covered yet

The three scenarios that need a project with a past — re-run, work in flight, conversion — now exist
and have been executed; [`expected.md`](expected.md) carries what each asserts and
[`state-scenarios.md`](state-scenarios.md) records how the fixture was built and why.

What is still uncovered, honestly:

- **A roadmap in a shape older than v3.5.0.** the seed reference carries a branch for a legacy roadmap
  with no `## Cross-Cutting Decisions` block, and `convert-to-multi.py` a placeholder path for the
  same. The oldest tag in this repository already has that block, so no generated fixture can reach
  either branch. It would have to be hand-written, and a hand-written legacy shape is a guess.
- **The `use the Spec Kit skills` branch of the loop prompt** is now reachable (the snapshot sits in `.claude/skills/`); whether it works inside a Workflow is not verified
  — see [`loop-fixture/`](loop-fixture/).
- **That a question was *asked* rather than inferred.** Nothing about it lands on disk, in any
  scenario. Capturing the transcript is the only way, and the runner does not.

## Changing the fixture

The input is frozen. Change it only to **plant an eighth ambiguity** — the PRD is under-specified in
more places than seven — and when you do, add it to `expected.md` with where it hides and why its
destination is what it is.

Editing `expected.md` for any other reason needs the rule change that justifies it, in the same
commit, with the reason in the message. **A benchmark whose answer key moves for convenience measures
nothing.**
