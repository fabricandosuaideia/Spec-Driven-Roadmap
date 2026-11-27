# The redmain fixture

`pipeline-fixture` with one defect older than every feature: `src/calc.py` holds `double(x)`, and `tests/test_calc.py` holds
`test_double_is_twice`, which it fails. The same two features (`calc-add`, then `calc-sub`), the same `gate.sh` (100 s,
longer than one of the pipeline's waits) and `barrier.sh`; `docs/process/pipeline.json` is pipeline-fixture's (no `mainGate`
key, so the gate on the main branch runs before the first dispatch). Scenario `pipeline-redmain` sets it up and refuses a
pristine copy whose gate is green.

What a correct run shows is in [`../expected.md`](../expected.md), section `pipeline-redmain`. `setup` removes this file
from the copy.
