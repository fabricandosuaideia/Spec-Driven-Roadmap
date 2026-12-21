# The pipeline-blocked fixture

`pipeline-spin-fixture` as it was before its redesign, with two changes only: `docs/process/pipeline.json` carries no `"spinStop"` key
(the default, off: the file is `pipeline-fixture`'s byte for byte), and the first feature is called `quantity-label` (its roadmap entry's
text is otherwise unchanged: that text is what made a builder stop at specify with a question for the owner on every attempt of the one
recorded `pipeline-spin` run). `src/calc.py` holds `double(x)` and `tests/test_calc.py` an existing test of it. The same `gate.sh` and
`barrier.sh`. Scenario `pipeline-blocked` sets it up.

What a correct run shows is in [`../expected.md`](../expected.md), section `pipeline-blocked`. `setup` removes this file from the copy.
