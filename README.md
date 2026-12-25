# Spec-Driven-Roadmap

🌐 **Available in:** [English](README.md) · [Português](README.pt-BR.md) · [Español](README.es.md)

Roadmap and Product Plan Creator for GitHub Spec Kit.

A Claude Code skill that decides **what to build and in what order**, then hands off. It turns a
system's scope — an existing document, an interview when you don't have one, or an existing codebase
— into a dependency-ordered feature backlog, and seeds GitHub Spec Kit so it can
start building feature one.

It is a **prequel** to the build cycle. It never writes specs, plans, tasks, or code.

📖 **New here? Read the how-it-works guide first:**
[English](guide/HOW-IT-WORKS.md) · [Português](guide/HOW-IT-WORKS.pt-BR.md) · [Español](guide/HOW-IT-WORKS.es.md)

## Install

### As a plugin (recommended)

Works on every OS Claude Code runs on, and it is the **only install path with updating built in** —
the plain-skill path below has no self-update, so upgrading there means re-running the installer.
Install once, then `/plugin update` keeps it current:

```
/plugin marketplace add fabricandosuaideia/Spec-Driven-Roadmap
/plugin install spec-driven-roadmap@fabricandosuaideia
```

Either install path gives you this skill only; GitHub Spec Kit is installed per project (see Prerequisite).

### As a plain skill — macOS, Linux, WSL, Git Bash

> **On Windows, in a PowerShell terminal, do not use this block — jump to [Windows](#windows-powershell).**
> With WSL installed, `bash` in PowerShell is the *WSL launcher*: the pipe runs inside Linux and the
> terminal ends up in WSL. (And in Windows PowerShell 5.1, `curl` is an alias that rejects `-fsSL`.)

```bash
curl -fsSL https://raw.githubusercontent.com/fabricandosuaideia/Spec-Driven-Roadmap/main/install.sh | bash
```

Installs into `.claude/skills/spec-driven-roadmap/` in the current project.

With flags — note the `-s --`, which is required when piping into bash:

```bash
curl -fsSL .../install.sh | bash -s -- --global   # install to ~/.claude/skills/
curl -fsSL .../install.sh | bash -s -- --force    # overwrite an existing install
```

### Windows (PowerShell)

`install.sh` needs bash. For native PowerShell (5.1+, ships with Windows 10 and later) use
`install.ps1` instead — it needs no curl, tar, bash or WSL, and it stays in the terminal you are in:

```powershell
irm https://raw.githubusercontent.com/fabricandosuaideia/Spec-Driven-Roadmap/main/install.ps1 | iex
```

The piped form cannot take parameters. For `-Global` or `-Force`, download it first:

```powershell
irm https://raw.githubusercontent.com/fabricandosuaideia/Spec-Driven-Roadmap/main/install.ps1 -OutFile install.ps1
.\install.ps1 -Global -Force
```

The skill itself is markdown plus 21 Python 3 helper scripts (Python 3.11 or later, standard library only). They run on Linux,
in WSL 2 and on native Windows (see Platforms below), and are expected to run on macOS (not tested); only the installer
differs by OS. They convert a single-roadmap project into
section roadmaps, check a roadmap, measure what agent runs cost, print one feature's slice of the
roadmap for its builder, keep the roadmap's status block small, write the sub-agent definitions a loop
dispatches, plan a pipeline run, time your project's full gate, run one failing test before and after a batch of merges, record the commit a green barrier proved, list the edits to existing tests that manager mode requires a declaration for, and refuse to merge a branch that changed your `docs/process/pipeline.json` (`config-guard.py`), list the destructive steps a manager-mode delegation does not name (`destructive-scan.py`), and keep the ledger of lessons from earlier features that a later builder reads (`lessons.py`); they also judge whether a feature is done (`speckit-gate.py`), prepare a project for Spec Kit (`speckit-seed.py`), run your gate once per tree (`gate-run.py`), keep the test counts and the proof of main (`gate-facts.py`), and read your machine to propose worker and memory numbers that you confirm (`hardware-probe.py`, `bench-workers.py`); `sdrlib.py` is the library they share; each needs a working `python3` on PATH. On native Windows that `python3` must start Python 3.11 or later in Git Bash, where Claude Code runs commands, and the python.org installer creates `python.exe` and `py.exe`, not `python3.exe` (a `python3` in the WindowsApps folder is the Microsoft Store's shortcut, or the alias of a Python installed from the Store): make `python3` start Python 3.11+ in Git for Windows' sh, for instance with pyenv-win (`pyenv global <version>`) or a `python3.exe` copy or alias on the Windows PATH ahead of WindowsApps, or write your gate with `py -3`; if `python3` only opens the Microsoft Store, turn off its `python3` App execution alias in Windows Settings. `install.ps1` checks it and says so. A command of your own that exits with a code from 129 to 192 (or 124, or a negative code) is read as ended from outside, not as a failed test: make your test command use other exit codes to say that tests failed. In Claude Code the skill
also ships two Workflow scripts: one builds a roadmap with a fresh agent per role — builder, prover,
verifier, reviewer, merger — and the other runs manager mode over every section; each runs only when you ask for it. Inside WSL 2 use the distribution's python3 (3.11 or later).

#### Platforms

| | Linux | WSL 2 | Windows (native) | macOS |
|---|---|---|---|---|
| Installer | `install.sh`: tested | `install.sh`: tested | `install.ps1`: tested on Windows PowerShell 5.1.26100.10248 and PowerShell 7.6.11 (2026-12-22 and 23), and on PowerShell 7 (Linux); PowerShell 7 refuses to install from a folder under `\\wsl.localhost` (use Windows PowerShell 5.1) | `install.sh`: not tested |
| Helper scripts | Python 3.11+ (tested on 3.12) | Python 3.11+ (tested on 3.12) | Python 3.12.10 and 3.13.6: tested (2026-12-10 to 2026-12-25); 3.11.9 partly tested; the gate runs under Git for Windows' `sh` (Git for Windows is required); memory caps limit committed memory, not resident memory; needs `python3` in Git Bash (see above) | not tested |
| A Claude Code session | the benchmark's real sessions, which the maintainer ran in WSL 2 (their results: the 5.0.0 and 6.0.0 entries of [`CHANGELOG.md`](CHANGELOG.md); `benchmark/RESULTS.md`) | the benchmark's real sessions (the same records) | tested once: option A, one feature, on an earlier tree of the port (2026-12-08, Claude Code 2.1.332) | not tested |

On native Windows: there is no load average, so `bench-gate.py` cannot tell whether the machine was busy while it timed your gate (its row says `load unmeasured`); `status-block.py`'s lock is a file in your user's temporary folder, not the directory itself, so two different Windows users writing one status file are not kept apart; a link swapped in while a script is writing a file is a race that POSIX does not have; and a process that a system service starts runs outside the Job Object that holds a run's commands, so it is not killed with them. And when a gate command crashes with a stack overflow, a fast fail or some other abnormal end, Git for Windows' `sh` reports it as exit code `127`, which the scripts read as an ordinary failure of the gate (a red, final like any other), not as a crash: nothing tells you it crashed. `measure-agents.py` names a project's transcript folder by the rule Claude Code uses on Linux, which was not checked against Claude Code on Windows: it says where it looked, and `--transcripts` adds a folder to read. `bench-gate.py` and `hardware-probe.py` read the machine's CPU count, not the CPUs the process is allowed to use. The temporary worktree `speckit-seed.py` uses for the feature pointer is only as private as your user's temporary folder: POSIX permission bits are not checked on Windows. Option C, manager mode, the `/loop` template and the browser walk have not run on native Windows; the prompts of option C (which manager mode runs too) and of the browser walk give POSIX shell recipes (`nohup`, `tail --pid`; `set -m`), and the `/loop` template gives none. The refusal and rollback paths of the single-to-section conversion (`convert-to-multi.py`) were tested only on Linux: on native Windows it ran its `--help` and one conversion.

Some of the scripts' own test cases create symbolic links, which Windows allows a normal user only with Developer Mode on (Settings > System > Advanced > For developers); without it, those cases print `NOT RUN`. [`CONTRIBUTING.md`](CONTRIBUTING.md) has the detail for maintainers.

Python 3.9 and 3.10 are not supported (both are past end of life); a run of the scripts' tests on them is recorded in the changelog.

### Is my roadmap sound?

Ask — *"check my roadmap"* — and the skill runs its own sanity checks over what it generated,
including a roadmap that has grown across several waves. It reports what failed, what it warns about,
and what it could not judge; nothing is edited.

It covers forward dependencies, duplicate names, the eight-task budget, the two-way agreement between
each feature's open questions and the roll-up, one ledger row per theme, `uncovered: none`, every
feature's risk tier at or above its floor, the build-order `.txt` agreeing with the roadmap and listing no feature before one it depends on, size thresholds, and name uniqueness against every other
roadmap and every `specs/` directory — including a built feature no roadmap names any more —
and a warning for two names in `docs/` that differ only by case, and, on every operating system, a warning for a feature or section name Windows cannot create as a directory, and, on native Windows only, an exit 2 with a `windows-case:` line when the build-order `.txt` or `ROADMAP-INDEX.md` beside a roadmap exists under another spelling of its name or of a folder above it (eight other scripts give the same exit 2 for a file they read by a fixed name, `pipeline.json` or `spec.md` for instance, seven of them also for a folder above it). A failure is a question for you, not a verdict.

Phase 2 runs the same checks whenever it closes a roadmap, so this is for asking later.

### Where did my quota go?

Ask — *"measure my agent cost"* — and the skill reads this project's own Claude Code transcripts and
shows where the tokens and the time went: by role, by retry, how long each role's agents ran, how many ran
at once, and how much of each conversation is context piling up turn after turn. It edits nothing and runs nothing else. Save a baseline before you change how
agents run, and compare after: a saving nobody measured is a guess.

### Which version do I have?

The version lives in the `metadata.version` field of the skill's own `SKILL.md` frontmatter.

If you installed **the plugin**, the answer is `/plugin update` — the one install path that updates
itself.

If you installed **the plain skill** (`install.sh` or `install.ps1`), compare your copy against the
one published on `main`:

```bash
gh_version=$(curl -fsSL https://raw.githubusercontent.com/fabricandosuaideia/Spec-Driven-Roadmap/main/SKILL.md | sed -n 's/^ *version: *//p' | head -1 | tr -d '"')
printf 'installed: %s\ngithub:    %s\n' \
  "$(for f in .claude/skills/spec-driven-roadmap/SKILL.md ~/.claude/skills/spec-driven-roadmap/SKILL.md; do [ -f "$f" ] && { sed -n 's/^ *version: *//p' "$f" | head -1 | tr -d '"'; break; }; done || echo 'not installed')" \
  "${gh_version:-unreachable}"
```

It prints two lines — for example, a copy left behind on an older release:

```
installed: 4.0.1
github:    4.1.0
```

Those numbers are illustrative. What tells you anything is the comparison between the two lines, not
the values themselves.

The command checks the **project** install first and falls back to the **global** one — the same
precedence Claude Code applies when both exist — and prints `not installed` on the first line when
it finds neither. A second line reading `unreachable` means the download failed rather than that
you are current — check the network and run it again. On Windows, run it from Git Bash or WSL. When
the two lines differ, follow "Upgrading a project that already uses the skill" below: the installer with `--check`
(`-Check` for `install.ps1`) first, then `--force` (`-Force`).

A project install lives in `.claude/skills/spec-driven-roadmap/` and a global one in
`~/.claude/skills/`; the two can sit at different versions at the same time, and the version that
counts is always the copy Claude Code loaded.

[`CHANGELOG.md`](CHANGELOG.md) is the record of what changed in each version.

## Prerequisite

The roadmap hands each feature to [GitHub Spec Kit](https://github.com/github/spec-kit), which does the actual building. Spec Kit is an open-source project (MIT, GitHub, Inc.); this skill is independent of it. It needs Python 3.11+ and [`uv`](https://docs.astral.sh/uv/). The skill's preflight (below) prints the install command and asks before anything is installed; neither it nor the installer ever runs it for you. In your project, the pinned release is:

```bash
uvx --from git+https://github.com/github/spec-kit@v1.4.1 specify init --here --force --non-interactive --integration claude --script sh --ignore-agent-tools
```

That is the release this skill was built against (v1.4.1). The printed command was run once, exactly as printed, on 2026-11-27, in a fresh git project inside a container: `specify init` ended with exit 0, every file the pinned snapshot lists (`benchmark/speckit-snapshot/PIN.json`, 29 files) was written identical (install timestamps and key order aside), the command `preflight` prints is the one that was run, and `preflight` then passed; the flags after `specify init` are the ones it ran. Whether `--force` overwrites a constitution you already wrote was not verified: commit `.specify/memory/constitution.md` first, or run this in a project that has none. Commit `.specify/` and `.claude/skills/` afterwards, with the roadmap files in `docs/` — the pipeline's lane worktrees are cut from commits and need them tracked; `speckit-seed.py owed` prints what your commit still owes. To check the install:

```bash
python3 .claude/skills/spec-driven-roadmap/scripts/speckit-seed.py preflight
```

If it refuses with `feature-json-tracked`, `.specify/feature.json` (the pointer to the feature being built, one per worktree) is committed or not ignored by git; it must stay untracked. Run `python3 .claude/skills/spec-driven-roadmap/scripts/speckit-seed.py preflight --root . --fix-gitignore` to add it to `.gitignore`; the flag only adds that line. When the file was already committed, run `git rm --cached .specify/feature.json` yourself, then commit both changes.

Without Spec Kit installed, the roadmap is still generated — only the seeding step is skipped, and it tells you so.

## Use

Three entry points, depending on what you already have:

| You have | Say | It produces |
|---|---|---|
| A PRD, architecture doc, ADRs, flowchart export | `generate a roadmap from docs/PRD.md` | the roadmap directly |
| Nothing, and no clear idea yet | `plan product` / `I don't know what to build yet` | `docs/PROJECT.md` via interview, then the roadmap |
| An existing codebase, no scope doc | `map this codebase into a roadmap source` | `docs/CODEBASE-SUMMARY.md`, then the roadmap |

Output lands in `docs/` — a `ROADMAP.md` plus a machine-readable `roadmap.txt` build order (or a
`ROADMAP-INDEX.md` with one roadmap per section, if you pick multi-section mode). Every feature carries
a risk tier — A, B or C, derived from its size and what it touches — that sets how much verification
and how many attempts it gets. At tier A and B the verifier must record the faults it planted in the
code, and at tier A it must be an agent other than the builder: a session that cannot start one marks
its report `self-verified`, which the gate accepts with a warning at tier B and C and refuses at tier
A. Backlog position lives in a `## Status` block the skill rewrites on every seed and keeps small:
whatever earlier runs wrote into it moves, verbatim, to
`docs/roadmap-history.md`. The seed also writes two things Spec Kit reads: the managed region of `.specify/memory/constitution.md` (your settled project-wide decisions, the test command, fixed process rules) and `.specify/feature.json` (the feature to build next). Text you wrote in the constitution outside the region is never touched.

**What needs Claude Code.** A "yes" below was read in the file the row names. "not tested" means that nobody ran that part in another tool: it is neither a promise that it runs there nor a statement that it fails there.

| Part | Needs Claude Code | Needs | Evidence |
|---|---|---|---|
| The interview and the roadmap (`scripts/check-roadmap.py` lints it) | not tested | `python3` for the linter | `scripts/check-roadmap.py` |
| The `## Status` block and the gate scripts | not tested | `python3` | `scripts/status-block.py`, `scripts/gate-run.py` |
| The Spec Kit seed and its preflight | not tested | `python3`, and the Spec Kit commands installed at `.claude/skills/speckit-specify/SKILL.md` | `scripts/speckit-seed.py` |
| Option A | not tested | a session that can run the `/speckit-specify` family of commands | `references/speckit-cycle.md` |
| Option B | not tested | a session with a `/loop` command of its own, and sub-agents for each role to run apart | `references/handover-prompt.md` |
| Option C | yes | the Workflow tool | `references/handover-prompt.md` |
| Manager mode | yes | the Workflow tool | `references/manager-mode.md` |
| `scripts/write-agents.py` | not tested | `python3`, and a tool that reads `.claude/agents/roadmap-*.md` | `scripts/write-agents.py` |
| `scripts/measure-agents.py` | yes | `python3`, and the project's Claude Code transcripts | `scripts/measure-agents.py` |
| The paid part of the benchmark | yes | a headless `claude -p` session | `benchmark/README.md` |
| The installers | not tested | `curl` and `tar` for `install.sh`, PowerShell for `install.ps1`; both write `.claude/skills/spec-driven-roadmap/` | `install.sh`, `install.ps1` |

When the run finishes, the skill asks how you want to build and hands you a prompt with the names and
paths already resolved. Paste it into a fresh session.

- **A — one feature at a time.** It reads:

  ```
  Build the feature `<name>` with GitHub Spec Kit. First do the one-time setup of section 2a of
  .claude/skills/spec-driven-roadmap/references/speckit-cycle.md, which starts with
  `python3 .claude/skills/spec-driven-roadmap/scripts/speckit-seed.py preflight --root . --fix-gitignore` and goes on to
  the gate I confirm, the constitution, the commit I make and a second preflight; stop if a step refuses.
  Work in `specs/<name>/` — that exact directory name — with SPECIFY_FEATURE_DIRECTORY=specs/<name> in
  every shell command, and follow .claude/skills/spec-driven-roadmap/references/speckit-cycle.md: /speckit-specify with the
  description printed by `python3 .claude/skills/spec-driven-roadmap/scripts/feature-brief.py <name> --for specify`, then,
  with the human present, /speckit-clarify while questions remain, /speckit-plan with its `--for plan` output,
  /speckit-tasks and /speckit-implement. The `## Cross-Cutting Decisions` of docs/ROADMAP.md are settled and are
  in the project's constitution: do not re-decide what they answer. Tests are required for every acceptance
  scenario. Do not open docs/ROADMAP.md whole; if the script cannot run, read only its `### <name>` entry and
  the lines naming <name>.
  ```

  The builder reads only its feature's slice of the roadmap, never the whole file: every turn of an
  agent re-reads what it has already read.
- **B — one `/loop` over one roadmap**, unattended. The loop's own session only coordinates: each
  feature is built by a fresh sub-agent and verified by another, and the skill writes
  `.claude/agents/roadmap-*.md` so each role has its own effort setting (`medium` by default). Every open question in that
  roadmap is closed with you first, because nobody is there to answer later.
- **C — a pipeline run, Claude Code only.** A Workflow script the skill ships builds the roadmap with a
  fresh agent per role — builder, a prover that gives your gate one verdict per tree, the verifier, a reviewer for
  risk tier A, a merger, and your batch barrier (`barrierGate`) if you keep the whole suite for one —
  and returns one line per feature. You confirm the gate commands once; a gate longer than one
  command's 10 minutes is run detached and waited for; `bench-gate.py` can time it for you. Spec Kit has no done-signal of its own: the skill ships `speckit-gate.py`, a read-only gate that refuses a feature whose report is missing, stale (the code changed after it was written), or whose tasks are not all checked, or lack a task that an earlier committed `tasks.md` had.

**A principle you wrote yourself no longer stops an unattended run.** When a roadmap entry asks for something that a
principle of your constitution, outside the managed region, forbids, B, C and manager mode build what the entry asks and
record the principle and the reason in the plan's Complexity Tracking table. That includes security and data rules. Read
that table. A principle inside the managed region still stops the feature.

The [guide](guide/HOW-IT-WORKS.md) explains what each option trades away.

**Hardware check.** Before a pipeline run, `hardware-probe.py` reads what the machine reports and proposes worker, memory-cap and lane numbers, every one marked unmeasured until you confirm them; the answer lives under the `hardware` key of `docs/process/pipeline.json`, which is yours alone. `bench-workers.py` can replace a guess by a measured sweep, and only when you start it at a terminal. The plan step reports whether the confirmation is still true of this machine, refuses to print a launch while the `hardware` key is unanswered, and never decides a number itself.

**Manager mode — the whole backlog, unattended.** In Claude Code, you can
ask for *"manager mode"*: a Workflow walks every section still to do, in build order, decomposes each
one just before building it — **deciding the open questions itself and marking every decision
`Decided by the manager`** for you to review — and builds it with option C's pipeline. It runs only
on your written delegation (`manager.delegation` in `docs/process/pipeline.json`), stops before the
sections you reserve (`stopAt`), on a red barrier, and never builds on a section that did not finish.
Outside manager mode the skill never decides for you. Two levels, like narrower or wider
permissions: `decide` leaves what breaks to you (a red barrier stops the run; a section that cannot finish
waits for you, with everything that depends on it); `unblock` also triages a red
barrier by script and repairs it, with an independent checker before anything merges. Experimental.

## Upgrading a project that already uses the skill

New projects need nothing here. A project an earlier version planned gets the new behaviour in one
run:

1. Install the new version in that project — re-run the installer, or `/plugin update` for a plugin. First run
   the installer with `--check` (`-Check` for `install.ps1`): it changes nothing and lists the files of your
   installed copy that differ from the release it claims to be, because a fix you once patched in locally is
   replaced by a plain reinstall, and the setting that depended on it stops working.
2. In that project, ask *"upgrade this project"* (or type `/spec-driven-roadmap upgrade this project`).

The skill then saves a cost baseline from the project's own transcripts
(`docs/process/cost-baseline.json`), lints the roadmap, re-runs its seed — which moves the old
`## Status` into `docs/roadmap-history.md` — offers to replace old bridge lines
in your `CLAUDE.md` (only on your yes), checks `docs/process/pipeline.json`, tells you what changed by default since your
version, and asks how you want to build. It never regenerates the roadmap or renames a feature. Open a **new Claude Code
session** between the two steps: a session that already read the old version keeps its text, so asking for both in one
sentence (*"reinstall spec-driven-roadmap in this project, then upgrade this project"*) runs the old route. Once a few features are built, ask
*"measure my agent cost"* again: the comparison with that baseline is the only proof the upgrade saved
anything.

Two things to know. Sub-agent types in `.claude/agents/` load when a session starts in the project,
so start a new session after option B writes them. And a `CLAUDE_CODE_EFFORT_LEVEL` set in your
environment overrides the effort each of them sets.

## Working on the skill itself

[`CONTRIBUTING.md`](CONTRIBUTING.md) — environment setup, and the two directories a clone does not
get. [`CLAUDE.md`](CLAUDE.md) — the operating rules an agent follows here. [`benchmark/`](benchmark/)
— a frozen fixture with seven planted ambiguities, an answer key, and a scoreboard per version.

## How it fits with Spec Kit

The two own different files and never collide:

- **This skill** owns `docs/` — the roadmaps, the build order, the backlog status, its history
  (`docs/roadmap-history.md`) and the pipeline's config (`docs/process/pipeline.json`: the gate you confirm, and option C's settings). With
  option B and sub-agents it also writes `.claude/agents/roadmap-*.md`.
- **Spec Kit** owns `specs/` and `.specify/`: specs, plans, tasks, verification reports.

The only writes into Spec Kit's namespace are the constitution's managed region and `feature.json`, through `speckit-seed.py`. A feature is done when `speckit-gate.py` says so from its `specs/<feature>/verification.md`, never tracked by hand.
