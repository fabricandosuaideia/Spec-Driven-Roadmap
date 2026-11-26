# Decisions

Questions that were raised, weighed and answered by the maintainer. Each line says what was decided and when it would be reopened.
A decision listed here is not a bug report waiting for a fix; open an issue only with new evidence (an incident, a measurement).

| Date | Question | Decision | Reopen when |
|---|---|---|---|
| 2026-11-24 | `SKILL.md` says to announce the version "before the first question"; a run that asks no question announces nothing. | Keep the wording. | A person is confused about which version ran. |
| 2026-11-24 | The repository's own scanner for retired names has declared blind spots. | Keep it as a tripwire with its misses listed as selftest cases; do not widen it. | A retired name reaches a release. |
| 2026-11-24 | Where does the word list of the scanner for retired names live? | The repository's scanner for retired names reads its word list from a local file that is not part of the repository; without the file it says so and does not run, and a release is refused. | A contributor without the file is stopped by a check that should have run, or a retired name reaches a release. |
| 2026-11-24 | Should the roadmap linter warn when an entry says it will "fix the existing tests"? | No lint rule. | An unattended run edits an existing test because a roadmap entry asked for it. |
| 2026-11-24 | A spend cap in a delegation, and a "confirmed live" note for features that touch paid or real-data systems. | Not built; a section that spends money or touches real data goes in the stop list (`manager.stopAt`). | Manager mode has a real run that shows the stop list is not enough. |
| 2026-11-24 | An opt-in installer flag that would install and initialise Spec Kit. | Not built; the installers print a pointer and run nothing. | Both the PowerShell 5.1 run and the `uvx` install form have been executed for real. |
| 2026-11-24 | The completion gate's hash leaves out a closed list of markdown and JSON files. | Keep the list; the limit is stated in `references/verifier.md`. | An edit to one of those files lets wrong work stay `done`. |
| 2026-11-24 | A feature with an open checklist item. | The gate keeps refusing it (`checklist-open`). | - |
| 2026-11-24 | A time ceiling for a whole pipeline run. | None. | A run is left going for a reason a ceiling would have caught. |
| 2026-11-24 | The Spec Kit pin. | One constant in `scripts/speckit-seed.py`; raising it is a deliberate step with a benchmark run. | - |
| 2026-11-24 | In frozen mode a later revert on the main branch leaves a feature `done`. | Keep; the barrier's full gate on the main branch is the control. | A reverted feature is shipped as done. |
| 2026-11-24 | The gate reads only requirement lines that begin with an id; five spellings are neither read nor refused. | Keep as a declared limit (the changelog names the spellings). | A real spec uses one of them. |
| 2026-11-24 | A project command that exits 129 to 192 on purpose is read as "killed", not as a failure. | Keep (it errs toward asking again); the README says which exit codes to avoid. | A project cannot change its runner's exit code. |
| 2026-11-24 | On a machine that is always busy, `bench-gate.py` never gives a quiet timing. | Keep; the way out is a stated figure, recorded as UNMEASURED. | The refusal blocks a person who has no figure to state. |
