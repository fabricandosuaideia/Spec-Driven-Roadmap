# The pipeline-spin fixture

`pipeline-fixture` with two other features, both risk tier C (at most 3 attempts), and the owner's spin stop on
(`"spinStop": "feature"` in `docs/process/pipeline.json`; the rest of that file, `model` and the declined `hardware` included, is
pipeline-fixture's). `src/calc.py` holds `double(x)` and `twice`, the first release's name for it, and `tests/test_calc.py` existing tests of
both: `double(2)` is 4, `twice` is `double`, and `twice(0.5)` is 1.0. The same `gate.sh` and `barrier.sh`. Scenario `pipeline-spin` sets it up.

What a correct run shows, and why the first feature cannot pass, is in [`../expected.md`](../expected.md), section `pipeline-spin`. `setup`
removes this file from the copy.
