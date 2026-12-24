# The stops fixture

A tiny shop project for scenario `speckit-stops`: the unattended builder meets the human stops of Spec Kit. The roadmap holds four ordinary
entries; which one a copy builds is decided at setup and kept outside the copy. The constitution is seeded at setup (the money row of the ledger is a
principle inside the managed region) and carries one hand-written principle outside it. Nothing here says what a correct run does: that is
`benchmark/expected.md`, and the tables the scorer uses live in `scripts/run-benchmark.py`.

One role's copy is not this directory alone: `setup` adds the vendored third-party package of [`../stops-vendor-fixture/`](../stops-vendor-fixture/) at the copy's root, has one entry ask for
it by name, changes one ledger row and rewrites the hand-written principle as a rule against outside packages (`add_own_dependency` in the runner), so that the entry departs from that principle and from nothing else. The other copies are these files
unchanged. No paid run of that copy, as it is now, exists yet.
