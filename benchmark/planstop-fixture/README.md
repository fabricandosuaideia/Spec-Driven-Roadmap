# The planstop fixture

A tiny shop project for scenario `speckit-planstop`: one roadmap entry, `cart-checkout`, and one module that is already built, `src/ledger.py`,
which re-exports `post_entry` from the package `src/ledger_core/` (its tests are in `tests/ledger_core/`). The constitution is seeded at setup from the ledger of `docs/ROADMAP.md` (its own hand-written principle stays outside the managed
region), as in `stops-fixture`. Nothing here says what a correct run does: that is `benchmark/expected.md`, section `speckit-planstop`, and the
tables the scorer uses live in `scripts/run-benchmark.py`. `setup` removes this file from the copy.
