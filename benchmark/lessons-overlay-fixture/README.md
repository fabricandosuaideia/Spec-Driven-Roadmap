# The lessons overlay

Copied over `pipeline-fixture` by scenario `pipeline-lessons`: its one file is `docs/process/pipeline.json`, pipeline-fixture's own
config plus `"lessons": true` (the owner's key that turns the pipeline's lessons recorder on). Its `effort` and `maxAttempts` blocks are
byte copies of pipeline-fixture's. The lesson store is not here: `setup` writes it with the installed `lessons.py add`, twice (features
`calc-add` and `calc-sub`, so the one lesson `L-001` is confirmed), renders the view and commits both on the main branch, because the brief
reads the store from main's commit only.

What a correct run shows is in [`../expected.md`](../expected.md), section `pipeline-lessons`. `setup` removes this file from the copy.
