# Contributing

Setting up to work on the skill, and the two things about this repository that a clone does not tell
you.

**The operating rules are in [`CLAUDE.md`](CLAUDE.md), not here.** What to run and when, what is
never edited by hand, what is never changed without saying so — that file, and this one does not
repeat any of it. A second copy of a rule is a second thing to keep in sync, which is the failure
this repository has committed more than any other.

[`DECISIONS.md`](DECISIONS.md) lists questions that were asked and answered; open an issue only with new evidence.

---

## What a fresh clone is missing

Six paths are gitignored on purpose:

```
.claude/           local skills and agent definitions — NOT in the clone
.reference/        third-party material read while designing — not in the clone
.agents/           local skill-install bookkeeping — not in the clone
.scratch/          scratch files of a work tree — not in the clone
design/            the maintainer's local planning notes — not in the clone
CLAUDE.local.md    the maintainer's local standing rules for a session — not in the clone
```

**GitHub Spec Kit itself is not vendored here** (nothing in this repository installs or runs it at runtime; the one tracked copy is `benchmark/speckit-snapshot/`, a hashed snapshot of what the pinned release writes, kept so the benchmark runs offline). The skill seeds it in the projects it plans, and its pin is
one constant, `SPECKIT_PIN` in `scripts/speckit-seed.py`; `check-consistency.py` compares it with the
READMEs (the `docs_parity` plug-in, checks D3, D6 and D7), so a pin changed in one place and not in the
others fails. The installers carry no pin and read none: they print a pointer to
`speckit-seed.py preflight`, which prints the pinned install command, and the same checks fail if an
installer gains a pin, an install command or a pointer to a subcommand the seeder does not have. `benchmark/README.md` says how the benchmark obtains Spec Kit.
**Changing the pin is a deliberate step**, not a chore: rerun the benchmark and read the diff of the
files the new release generates before you commit it.

The ignored paths are here to be **read**, not shipped: the installers copy `SKILL.md`,
`references/` and the runtime `scripts/`, and nothing else.

Line endings are set by `.gitattributes`, not by your `core.autocrlf`: every text file is checked out with LF on every system, a few fixtures that carry a carriage return on purpose are marked `-text`, a new file that needs a carriage return must get its own `-text` line there, and there is one `.gitattributes`, at the root, or the consistency check fails. A new binary file whose bytes happen to hold a carriage return (0x0D), an image for instance, needs its own `-text` line in `.gitattributes`, written with the file's exact path: a glob such as `*.png -text` is refused by the consistency check, which accepts a `-text` rule only for one named file that really holds a carriage return.

## Turn the hook on

```bash
bash scripts/hooks/install.sh
```

One `git config` for this clone, pointing at the tracked `scripts/hooks/`. `pre-commit` then runs
`check-consistency.py` whenever a commit stages a path on the trigger list, and that list is written in one place only: the
first regular expression passed to `staged_matches` in `scripts/hooks/pre-commit` (the later ones start the extra checks [`CLAUDE.md`](CLAUDE.md)'s hook row lists). Any other staged path gets only the scrub, a few seconds (measured: 3 to 4 s under load), so a retired name cannot
come back through a path the full check does not read; a commit that stages nothing runs nothing.

**The scanner for retired names, and the file a clone does not have.** `scripts/invariants/scrub.py` is a scanner for retired names: it fails the consistency check, the hook and the release
gate when one appears in a file, a file name or a link. The mechanism is in the repository (the rules, with placeholders where a name would stand, and a list of invented tokens that tests
them in every clone); the list of names is not: it is a local file, and `scripts/invariants/_vocab.py` is its one loader and says where it is looked for. Without that file the scanner says so
and does not run: each check that needs a name prints `NOT RUN (no local vocabulary): <its name>`, the verdict line, or the line just before it, carries the count of what did not run, the hook prints one line on every
commit, and everything else runs and must pass as usual. A file that is there and cannot be judged (a link, another content than the sealed one) is a failure, never "no list".
Whoever holds the file changes the list on purpose: edit the file, run `python3 scripts/invariants/_vocab.py --seal`, put the value it prints in `SEAL` of that script, commit; every other
worktree of the same clone needs that commit before its checks judge again.

It exists because the release gate was too rare a point. `bump-version.sh` already refuses to cut a
release on a failing check, but between two releases somebody can commit twenty times with nothing
looking at the invariants — and a fact edited in one file and left stale in another is a per-commit
failure, not a per-release one.

`git commit --no-verify` bypasses it. That is fair on a work-in-progress branch and not on `main`,
where the release gate will catch it later anyway — louder, and further from the change that caused
it.

## Requirements

`python3` 3.11 or later for the scripts ([`DECISIONS.md`](DECISIONS.md), 2026-11-27), `bash` for the installer, `git` — the conversion guards and the state
scenarios both build throwaway repositories to run against, and delete them afterwards. `node` is optional: it runs
`scripts/check-pipeline.mjs` (the pipeline's control flow on stubbed agents), and without it the release gate
warns that the release is not fully audited and skips that one check; without `python3` the gate refuses the release.
What the gate runs is `release_gate()` in `scripts/bump-version.sh`. `uv` and Python 3.11 or later only if you run the Spec Kit CLI yourself (the benchmark's README says when). No package to install, no virtualenv, no
build. The scripts are standard library only, which is deliberate — a benchmark that needs a
dependency is a benchmark that stops running.

PowerShell if you intend to touch `install.ps1`. It was first executed in an internal version before 4.0.1, on
Windows PowerShell 5.1 — fresh install, reinstall, `-Force`, `-Global`, the non-interactive overwrite
guard, and version reporting including the `unknown` degradation. All passed. **The run found a
different bug**: the shipped Python scripts crashed on Windows the moment they printed a failure
marker, because the console encoding has no `✗`. From WSL2 you can drive the host directly —
`powershell.exe -NoProfile -ExecutionPolicy Bypass -File <path>` — which is how that was found.

Native Windows, if you intend to run the scripts' Windows cases (`scripts/check-windows.py` and the `windows-*` keys of
`scripts/fixtures/pipeline/required-cases-windows.json`; from WSL, `scripts/windows-lane.sh` runs them under the Windows
Python; the `windows-speckit-gate-*` and `windows-speckit-seed-*` keys are shards of one suite each, `--selftest --shard I/N`): Python 3.12 and 3.13 from python.org (`py -3.12`, `py -3.13`; the lane runs both), and Git for Windows, whose `sh` runs the gate. Some cases create
symbolic links; Windows lets a normal user do that only with **Developer Mode** on, and without it those cases print `NOT RUN`
(the table says which: `machineDependentCases` with `symlink privilege`). To turn it on, in Windows 11:
**Settings > System > Advanced > For developers > Developer Mode** (on older builds: **Settings > Privacy & security > For developers**),
then confirm the dialog. Check it with
`reg query "HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\AppModelUnlock" /v AllowDevelopmentWithoutDevLicense` (`0x1` = on). Run the
cases as your normal user, never from an administrator window: an elevated run is not needed once Developer Mode is on, and it was
measured 1.45 to 2.61 times slower here: the wall time of each of the 11 suite runs that passed in both the maintainer's administrator run of the symbolic-link suites and the normal-user run of the same tree (five suites under both interpreters, and `lessons.py` under Python 3.13 on its second attempt), taken from the two runs' summaries. The administrator run also ran the symbolic-link cases, which the normal-user run printed as `NOT RUN`, and three suites timed out in it, so the cause is not proved. Some `check-windows.py` cases
start copies of Git's `false.exe` planted outside Git's folder, which cannot load; it sets its process error mode before it starts
anything, so a plain PowerShell or cmd window shows no `System Error` dialog waiting for a click.

## Layout

| | |
|---|---|
| `SKILL.md` | the map, and the 13 non-negotiable rules |
| `references/` | the procedures — this is the skill; `SKILL.md` is a map to it |
| `scripts/` | the ones in `install.sh`'s `REQUIRED_SCRIPTS` ship to users (`convert-to-multi.py`, `check-roadmap.py`, `measure-agents.py`, `feature-brief.py`, `status-block.py`, `write-agents.py`, `plan-pipeline.py`, `roadmap-pipeline.js`, `manager-pipeline.js`, `triage-probe.py`, `record-barrier.py`, `bench-gate.py`, `test-edit-guard.py`, `config-guard.py`, `sdrlib.py`, `gate-run.py`, `speckit-gate.py`, `speckit-seed.py`, `hardware-probe.py`, `bench-workers.py`, `gate-facts.py`, `destructive-scan.py`, `lessons.py`); the rest are maintainer-only ([`CLAUDE.md`](CLAUDE.md) lists them all) |
| `benchmark/` | frozen fixture, answer key, scoreboard — see [`benchmark/README.md`](benchmark/README.md) |
| `guide/` | the human guide, in three languages, kept at structural parity |
| `install.sh` / `install.ps1` | must stay behaviourally identical (a check enforces the payload, and `check-installers.py` runs both); `--diff` is a unified diff in one and PowerShell's line comparison in the other |

**Where the skill actually lives.** `references/` holds the procedures an agent executes. `SKILL.md`
says outright that when the two disagree, **the reference wins** — so a change made only in
`SKILL.md` changes nothing.

## Testing a change

[`benchmark/README.md`](benchmark/README.md), in full, before the first run. The short version:

```bash
python3 scripts/run-benchmark.py setup 0a-single
#   ... a fresh agent executes the skill in the printed path ...
python3 scripts/run-benchmark.py score <path> --record
```

The part that decides whether a result means anything is **how the agent is launched** — fresh, not
told what changed, following the text literally, treating friction as the output. Those four rules
are in that README and they are not stylistic.

Running more than one agent? `setup <scenario> --agents N` gives each its own copy. One agent, one
copy is a hard rule here — [`CLAUDE.md`](CLAUDE.md) states it and says why it is not a preference.

## The three languages

`guide/HOW-IT-WORKS.md` and the READMEs exist in English, Portuguese and Spanish at **exact
structural parity**: same headings in the same order, same code spans, same table rows.
`check-consistency.py` measures the headings and the code spans, not the prose — a change to one is a change to three,
and reading the other two is the only check of what they say.

Paths, field names, trigger phrases and code-block contents are **never translated** — they are keys
the skill locates by exact name, and translating one breaks the handoff.

`CLAUDE.md` is the deliberate exception: English only, no variants. It instructs an agent rather than
being read as documentation, and its first paragraph tells that agent to answer in whatever language
the person is writing in.

## Releasing

`bash scripts/bump-version.sh <version>` writes the three declarations and then runs the release gate,
which is `release_gate()` in that script. `bash scripts/bump-version.sh --gate-only` runs the same gate and
writes nothing in the working tree, and a failed gate prints that command. Write the `CHANGELOG.md` entry first — the gate checks it exists for the version being cut.
A release can only be cut by someone who holds the local list of retired names: the gate sets `SDR_RELEASE=1`, and with it a check that did not run for lack of the list is a failure
(`a release is never cut by a scanner that did not run`).

Then a tag: `git tag -a v<version>` and push it. Every public release has one.

## Two things worth knowing before you propose one

**A written procedure cannot be run against a test case.** Four rules in this repository became
scripts for that reason, and one of them was rejected three rounds running as prose before it was
correct as code. If what you are adding has an order of operations, a rollback path, or a derived
value, consider writing it as a check rather than a paragraph.

**The scoreboard is the argument.** `benchmark/RESULTS.md` records what each version captured out of
the seven planted ambiguities. A change that drops that number is a regression regardless of how good
the reasoning is, and a change that raises it needs no advocacy.
