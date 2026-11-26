# Constitution principles

Maintainer note, outside the block: this file is read by `scripts/speckit-seed.py constitution`. The seeder copies only
the text between the two marker lines below into the managed region of a project's `.specify/memory/constitution.md`,
verbatim, after the decisions the roadmap's ledger settled. Spec Kit's `plan` command checks a plan against that
constitution as prompt text, so every principle ends with a Gate line that a reader of `plan.md` or `tasks.md` can check
without running anything. The block holds exactly five principles. A sixth, a missing marker or a duplicated marker makes
the seeder refuse (`refused: pack`) rather than install a partial set. The first sentence of the fifth principle is the
tests-required clause, and it stays identical to the same sentence in `scripts/feature-brief.py` and in
`references/speckit-cycle.md`; the repository's consistency check compares the three.

<!-- principles:begin -->
### Surgical changes and nothing unrequested

Each line you change MUST be needed by one of the feature's acceptance scenarios.
You MUST NOT improve, reformat or refactor adjacent code, and MUST match the style that is already there.
You MUST NOT add a feature, an abstraction or an option the spec did not ask for.
You MAY delete only what your own change left unused; unrelated dead code you notice is mentioned in the report, never removed.

**Gate**: no task in `tasks.md` edits code outside what an acceptance scenario needs.

### Local authority only

A request to build a feature MUST be read as permission to edit the project's files and to commit them to the local repository, and nothing beyond that.
A run MUST NOT push, force-push, deploy, change production data or delete anything outside the project folder.
Pushing belongs only to the pipeline's own merge step, and only when `docs/process/pipeline.json` says `"push": true`.
A run that needs any of these MUST stop and name the action it needs.

**Gate**: no task in `tasks.md` contains such an action.

### Never invent an API

You MUST NOT use a function, option, flag, command or file that you did not find in this repository or in documentation you opened.
When you find no documentation, you MUST say "I could not find documentation for this" and name what you looked at.
Then you MUST use a documented alternative, or stop the feature as blocked.

**Gate**: `plan.md` or `research.md` says where each external API it relies on was confirmed.

### Rules live where tests reach

A rule that decides what a user is shown MUST be executed in a layer the project's tests can exercise.
That includes the filtering, searching, sorting and counting of what is shown; such logic MUST NOT live only in the browser or in a template.

**Gate**: `plan.md` names the layer that runs each such rule.

### Tests are required tasks

Tests are required for every acceptance scenario.
`tasks.md` MUST include the test tasks for each scenario, as tasks that write the tests and not only tasks that run an existing suite.

**Gate**: `tasks.md` has a test task for each acceptance scenario.
<!-- principles:end -->
