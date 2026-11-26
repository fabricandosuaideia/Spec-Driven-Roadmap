# Spec Kit snapshot

This directory is a byte-for-byte copy of the files that `specify init` writes in an empty project, for GitHub Spec Kit release v1.4.1
(https://github.com/github/spec-kit, commit 4b570b6e9758a12d8b10c0def8da6f1bf5f750f1), made with the command recorded in `PIN.json`. It is used only by
`scripts/run-benchmark.py` to give every benchmark run the same Spec Kit. Nothing in it is modified: `PIN.json` lists the sha256 and git mode of every file
and `run-benchmark.py snapshot-verify` refuses any difference. The top-level directories `.claude` and `.specify` are stored as `dot-claude` and `dot-specify`
because the repository's `.gitignore` ignores a directory named `.claude`. The upstream license is in `LICENSE` (MIT).
