# The walk fixture

`pipeline-fixture`'s shape with one feature whose acceptance scenarios are on a page: `app.py <port>` serves the counter page with the
standard library's `http.server`, `src/page.py` renders it and `tests/test_page.py` is its existing test. `counter-button` adds a button
that adds one to the count. `docs/process/pipeline.json` is pipeline-fixture's byte for byte plus the owner's `walk` key, which lists
`counter-button`, so its verifier walks it in a browser (`references/browser-walk.md`) and the completion gate refuses its report without
a `**Walked**` line. The same `gate.sh` and `barrier.sh`. Scenario `pipeline-walk` sets it up.

What a correct run shows is in [`../expected.md`](../expected.md), section `pipeline-walk`. `setup` removes this file from the copy.
