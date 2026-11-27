# The loop-chain fixture

A tiny Python project for scenario `loop-chain`: two features in one single-section roadmap, the second depending on the first, built by the loop
template with sub-agents. `src/votes.py` is an empty module and `tests/test_smoke.py` imports it. Nothing here says what a correct run does: that is
`benchmark/expected.md`, section `loop-chain`, and the tables the scorer uses live in `scripts/run-benchmark.py`. `setup` removes this file from the copy.
