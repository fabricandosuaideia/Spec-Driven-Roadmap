# The tiers fixture

A tiny Python project for scenario `pipeline-tiers`, built with option C (`scripts/roadmap-pipeline.js`, launched with the args `scripts/plan-pipeline.py`
prints). Its single-section roadmap holds two small features of a shop's rules: `access-check` (which role may do which action) and `order-flow`
(the states an order moves through). `src/calc.py` and `tests/test_calc.py` are there so the project's gate has a test to run on the main branch.
`gate.sh` runs every test with `unittest`; `docs/process/pipeline.json` is pre-confirmed for the test, with `"model": "sonnet"` and the effort table
the other fixtures carry. `HISTORY.json` lists what `setup` builds into the copy's git history. What a correct run shows is in
[`../expected.md`](../expected.md), section `pipeline-tiers`; `setup` removes this file from the copy.
