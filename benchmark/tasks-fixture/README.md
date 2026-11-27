# The tasks fixtures

Four tiny projects for scenario `tasks-clause`, one folder each, named by the feature they hold: `notes-pin` (F1), `csv-export` (F2),
`settings-page` (F3) and `rate-limit` (F4). Each has `docs/ROADMAP.md` with a ledger the seeder accepts, a pre-confirmed
`docs/process/pipeline.json`, and a frozen `specs/<slug>/spec.md` and `plan.md` written from the pinned Spec Kit templates. The folders
`<slug>-ptbr/` are the same projects with the spec and the plan in Brazilian Portuguese (the headings, the story and requirement ids, the
slug and the paths stay in English). `setup tasks-clause --role <role>` copies one folder (this file is never copied); which role a copy
plays is passed by the caller and kept outside the copy. F3 (`settings-page`, and its `-ptbr` copy) has no `tests/`
directory, so its gate (`bash gate.sh`, `unittest discover -s tests`) cannot pass; `tasks-clause` never runs the gate. What a run is judged by is `benchmark/expected.md`, section `tasks-clause`.
