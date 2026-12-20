# Lessons from earlier features

A verifier that refuses the same kind of mistake in feature after feature costs an attempt each time, because the next builder
never hears what the last one was refused for. The lessons ledger carries that forward: one sentence per lesson, the file and line
of this project that show it, printed in the brief of every later feature. It is advice, never a rule: the header printed above the
lessons says it never overrides the spec, a criterion, a test or a check, and nothing reaches the constitution or Spec Kit's folders.

`scripts/lessons.py` is the only writer and the only reader; this file is its prose. Where the two disagree, the script's own
`--selftest` is what was executed.

## When the recorder records

**Only when the owner turns it on, and only from features that MERGED.** The pipeline's recorder (the RECORD agent of
`scripts/roadmap-pipeline.js`) writes lessons only when the main branch's `docs/process/pipeline.json` has `"lessons": true`; the
key is the owner's alone, and absent or `false` the run records nothing and every prompt and every account is what it was without
the ledger. With it on, the findings a verifier or a reviewer refused in an earlier attempt of a feature that then merged (at most
30 per feature, each cut to 300 characters, infrastructure items left out by the same filter the spin stop uses) are handed to the
recorder; a blocked, skipped or held feature contributes nothing, because what refused it was never shown to be fixable.

A person may run `lessons.py add` by hand on the main checkout; the same rules apply.

## The six signals

A lesson names the kind of refusal it comes from. Six, each a refusal the pipeline already reports, so the recorder never invents a
category:

| Signal | The refusal it comes from | Why it exists |
|---|---|---|
| `weak_test` | a verifier's mutant survived, or a fault the tests would not catch | the commonest refusal: a test that asserts less than its criterion |
| `unmet_criterion` | an acceptance criterion the verifier found not met | a criterion read too narrowly is read the same way by the next builder |
| `scope_deviation` | built outside the entry's scope, or short of it | the brief's scope words are read the same way twice |
| `test_edit` | an existing test edited to reach a pass (the TESTS rule, the existing-test guard) | a builder that edits a shared fixture will do it again |
| `contract_drift` | a boundary contract or a settled Cross-Cutting Decision not followed | a contract misread once is misread by every consumer |
| `gate_failure` | the full gate failed on what the feature's own tests passed (lint, another suite) | the project's gate checks more than a feature's tests |

## The rules

- **Cite or refuse.** Every lesson cites `<path>.<ext>:<line>`, relative to the project, naming a regular file of the working tree
  that has that line (nothing under `.git`, no symbolic link, no path through a linked directory). A lesson without a citable source
  is refused.
- **One line of plain advice, in English.** Lessons are written in English whatever the project's language: a text whose letters are
  not all ASCII is refused. From 20 to 240 bytes of UTF-8, no line break, control, format (zero-width) or separator character, no
  link (fullwidth forms and zero-width characters are normalised away before the link and weakening rules look), and never advice
  to skip, ignore, mark as xfail, weaken, relax, delete or loosen a test, an assertion or a check, to lower a threshold, a tolerance
  or a coverage, to raise or set a timeout, to retry or rerun the gate, to add a retry, or to rewrite an expected value.
- **That list cannot be complete.** It is a list of words, matched in either order within one clause; a sentence that means the same
  with other words passes it. It only keeps the ledger from advising a weaker test. What stops a builder that edits a test to pass is
  elsewhere and does not depend on these words: the protected `TESTS` clause of the pipeline's builder prompt, and in manager mode
  `scripts/test-edit-guard.py`, which the builder runs before it hands over, the verifier runs first and the merger runs again before it merges.
- **Confirmed by two distinct features.** A lesson is created a candidate. When a second, different feature records the same
  lesson (the same signal and the same text, case and spacing aside, or its id), it is confirmed. Two feature names that differ only
  by case are one feature; the same text under another signal is another lesson. Only confirmed lessons are
  printed. Promote after 2 distinct features: initial value, not measured.
- **Quarantined after two distinct harms.** `lessons.py penalize` records that a printed lesson harmed a feature (the builder
  followed it and that is what was refused). One feature counts once, however often it is said. A candidate cannot be penalized:
  no brief ever printed it. Quarantine after 2 distinct harm features: initial value, not measured.
- **Stale, never deleted.** A lesson with no new sighting for more than 45 days is stale and is not printed; a new sighting makes
  it current again. Staleness never deletes: `lessons.py prune` only writes which lessons are stale, for the view. Stale after 45
  days without a new sighting: initial value, not measured.
- **Limits.** At most 5 lessons per feature (a feature that already appears in 5 lessons is refused a sixth), and at most 5
  bullets in one printed brief, ordered by the number of distinct features that saw them, then the latest sighting, then the id.
  Each bullet is `- <id> [<signal>] <text> (seen in: <feature>, <feature>)`, at most two features, each cut to 40 characters; the
  block is at most 1,955 bytes (a header of at most 150 bytes and five 360-byte bullets at the caps: computed from the caps, and the
  selftest measures it).
- **Refusals.** Every refusal is one line `refused: <key>: <detail>` per reason, every reason, and nothing is written; a `record` of
  several lessons is all or nothing. The keys: `source`, `feature`, `signal`, `text-short`, `text-long`, `text-multiline`,
  `text-url`, `text-test-weakening`, `text-language`, `scope` (an id that names no lesson or another signal, a penalize of a
  candidate, a sixth lesson for one feature, a store whose highest id is already `L-999`, a `record --findings` item whose feature
  is not a key of the findings file).

## The store

Two files of the project, both artifacts outside the code hash: `docs/process/lessons.json` (the data, canonical JSON) and
`docs/LESSONS.md` (the view, rendered from the data; never edit it by hand). Nothing else in the tree is ever written; the lock
lives in the git directory, so `--root` must be a git repository.

- The writers (`add`, `record`, `penalize`, `prune`, `render`) and `check`, `list` and `status` read the working tree: they run on
  the main checkout, by the recorder or by a person.
- `brief`, and `feature-brief.py`, which prints the lessons in the whole brief and in the `--for plan` slice (never in
  `--for specify`, whose text becomes requirements), read the store from the MAIN branch's commit only, never the working tree.
- `config-guard.py` refuses a feature branch that changes either file (`refused: config-edited: file <path>: <old> -> <new>`;
  `docs/LESSONS.md` only once the main branch turns the recorder on or holds `docs/process/lessons.json`): only the run's recorder
  writes the store, on the main branch.
- An unreadable store is never an empty one: `check`, the writers and `brief` exit 2, and a brief prints one visible line instead
  of the lessons and still exits 0.

## The recorder's instruction

The RECORD prompt of `scripts/roadmap-pipeline.js` carries the text between these markers byte for byte (a check of the repository
compares the two); the command that runs `lessons.py record --findings` follows it in the prompt, so only a feature whose findings the
prompt holds (one that merged) can be given a lesson.

<!-- recorder:begin -->
LESSONS (the owner turned the recorder on): the findings below were refused by a verifier or a reviewer in an earlier attempt of a feature that then merged. From them, write the lessons a later builder of this project should read before its plan, at most 5 per feature: one line each, from 20 to 240 bytes, general advice about this project (what its verifier keeps refusing), never the fix of one feature and never advice to skip, ignore, weaken, delete or loosen a test or a check, to lower a threshold or a coverage, to raise a timeout or to add a retry. Write every lesson in English, whatever the language of the project or of the findings. Each cites one file and line of the merged code or tests where it shows, as path.ext:line, and that file must exist on the main branch now. Give each one signal: weak_test (a mutant survived, or a fault the tests would not catch), unmet_criterion (a criterion found not met), scope_deviation (built outside the entry's scope, or short of it), test_edit (an existing test edited to pass), contract_drift (a boundary contract or a settled decision not followed) or gate_failure (the full gate failed on what the feature's own tests passed). A finding that holds no lesson for another feature gives none: when no finding holds one, run nothing. A lesson that says what docs/LESSONS.md already lists is that lesson: give its id. Write them as a JSON array of objects with the keys feature, signal, source, text and, for an existing lesson, id, to a temporary file outside the project (the lessons file); write the findings below, byte for byte, to a second temporary file outside the project (the findings file): a lesson whose feature is not one of its keys is refused. Run the command below on the two files. Every refused: line it prints names what to change: fix that lesson or drop it, and run the command again; when it still refuses, drop the lessons it names. Never edit docs/process/lessons.json or docs/LESSONS.md yourself.
<!-- recorder:end -->

## Why the ledger is the skill's own

Spec Kit has community extensions that keep notes across features. They are not reused: the skill refuses any configured
extension (`extensions-present`, `speckit-seed.py preflight`), because it cannot tell one that fires a hook from one that does not,
so a ledger that lived in an extension would turn the whole pipeline off. The ledger lives in two files the skill already treats as
artifacts, and nothing new enters Spec Kit's folders.

## Commands

```
python3 scripts/lessons.py add --root . --feature F --signal S --source path.ext:N --text "..." [--id L-###]
python3 scripts/lessons.py record --root . --from lessons.json [--findings findings.json]
                                     # a JSON array of {feature, signal, source, text, id?} (- reads stdin); --findings: {feature: [...]}
python3 scripts/lessons.py penalize --root . --id L-### --feature F --source path.ext:N
python3 scripts/lessons.py prune --root . [--today YYYY-MM-DD]
python3 scripts/lessons.py check --root .                            # the store parses, its facts hold, the view is its rendering
python3 scripts/lessons.py render --root .
python3 scripts/lessons.py list --root .
python3 scripts/lessons.py status --root .                           # the counts, and whether the recorder is on
python3 scripts/lessons.py brief --root . [--feature F]              # the block a brief prints, from the main branch
```
