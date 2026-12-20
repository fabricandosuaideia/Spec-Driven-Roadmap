# Layer: maintainer
"""The release gate runs the full replays and refuses when it cannot audit at all.

scripts/bump-version.sh `release_gate` once ran every --selftest but never the kernel's full replay, the pipeline's planted defects or
the protected clauses, while CLAUDE.md called check-kernel.py a "Release gate". This reads the function's code (comments removed): each of
the commands (the kernel's replay, plants.py, the protected clauses, the isolation cases and the scrub's own selftest) is a line that ends `|| ok=1`, the kernel's is `python3 -B -I`, a missing checker or python3 is `return 1` (a
release is never audited by nothing), and the warnings for a missing node and a missing PowerShell each say the release is NOT fully audited.

Every key of scripts/fixtures/pipeline/required-cases.json is owed by the gate: it must be a whole argument of a gate line
`python3 -B "$REPO_ROOT/scripts/fixtures/pipeline/require_cases.py" <key> [<key> ...] || ok=1`, written in that anchored form (so no line that
reads a captured output with `--output-file` counts), and a key added to the table later fails this check until the gate runs it (a key
nothing runs is a checker with no caller). A table that cannot be read, or holds no key, fails it too.

The native Windows step: the gate's LAST step (after the last installers line) runs `bash "$REPO_ROOT/scripts/windows-lane.sh" "$REPO_ROOT"
<the git common directory>/sdr/windows-lane <the Windows python>` with `|| ok=1` when a Windows Python answers, its output directory derived
from `--git-common-dir` (a linked worktree's `.git` is a file), and otherwise says the release is NOT fully audited
(`native Windows Python not reachable`). scripts/windows-lane.sh names scripts/fixtures/pipeline/required-cases-windows.json, types no key of
that table (each searched as a whole word), and refuses a tree only when `status --porcelain -- scripts/` prints something (the version files a
bump writes are outside scripts/). The `# windows-coverage:begin/end` block (read in the raw file: its markers are comments) lies after
`# selftest-loop:end`, its `wkeys=` assignment asks `--coverage-keys` (never `--script-keys`: a self-test the Windows lane runs as shard keys
ran whole in the gate's loop and is judged once, by its family, against the union of its keys) and ends `|| ok=1`, its
`--coverage "$wkey" --output-file "$sdrlogs/` line ends `|| ok=1`, and the loop's run line tees each self-test's output into the gate run's own
directory (`| tee "$sdrlogs/`).
"""

import json
import os
import re

COPY = ("scripts",)

REQUIRE = 'python3 -B "$REPO_ROOT/scripts/fixtures/pipeline/require_cases.py"'   # how a gate line starts a keyed suite
# The argument lists of the keyed gate lines added when every suite with a key went through require_cases.py: one STEPS row each, and three plants
# each (dropped, behind an echo, ending `|| true`). `installers installers-powershell` and `installers` are the two branches of the PowerShell test.
KEYED = ("conversion-guards", "hook-guards", "plan-pipeline", "status-block", "write-agents", "check-roadmap", "config-guard", "record-barrier",
         "check-pipeline", "installers installers-powershell", "installers")
STEPS = (("check-kernel.py", r"python3 -B -I \"\$REPO_ROOT/scripts/check-kernel\.py\""),
         ("plants.py", r"python3 -B \"\$REPO_ROOT/scripts/fixtures/pipeline/plants\.py\""),
         ("protected_clauses.py", r"python3 -B \"\$REPO_ROOT/scripts/invariants/protected_clauses\.py\" .*--final"),
         ("require_cases.py git-isolation", r"^\s*python3 -B \"\$REPO_ROOT/scripts/fixtures/pipeline/require_cases\.py\" git-isolation \|\| ok=1$"),
         ("require_cases.py git-isolation-root", r"^\s*python3 -B \"\$REPO_ROOT/scripts/fixtures/pipeline/require_cases\.py\" git-isolation-root \|\| ok=1$"),
         ("scrub.py --selftest", r"^\s*python3 -B \"\$REPO_ROOT/scripts/invariants/scrub\.py\" --selftest \|\| ok=1$"),
         ("check-release-entry.py", r"^\s*python3 -B \"\$REPO_ROOT/scripts/check-release-entry\.py\" --root \"\$REPO_ROOT\" \|\| ok=1$"),
         ("require_cases.py release-entry", r"^\s*python3 -B \"\$REPO_ROOT/scripts/fixtures/pipeline/require_cases\.py\" release-entry \|\| ok=1$")) + tuple(
    ("require_cases.py " + args, r"^\s*" + re.escape(REQUIRE) + " " + re.escape(args) + r" \|\| ok=1$") for args in KEYED)
# A keyed gate line in its anchored form: the keys are words that never start with `-`, so a flag (`--output-file`, `--rc`) is not a key.
KEYED_LINE = r"^\s*" + re.escape(REQUIRE) + r" ((?:[A-Za-z0-9][\w.-]*)(?: [A-Za-z0-9][\w.-]*)*) \|\| ok=1$"
LANE = 'bash "$REPO_ROOT/scripts/windows-lane.sh" "$REPO_ROOT"'   # how the gate starts the Windows lane
LANE_OUT = "--git-common-dir)/sdr/windows-lane"                    # its output directory, derived as sdrlib derives the common directory
WIN_WARNING = "native Windows Python not reachable"
WIN_TABLE = "required-cases-windows.json"


def gate_code(root):
    try:
        with open(os.path.join(root, "scripts", "bump-version.sh"), encoding="utf-8") as fh:
            sh = fh.read()
    except OSError:
        return None
    m = re.search(r"^release_gate\(\) \{\n(.*?)^\}\n", sh, re.M | re.S)
    if not m:
        return None
    return "\n".join(l for l in m.group(1).splitlines() if not l.lstrip().startswith("#"))


def run(ctx):
    code = gate_code(ctx.root)
    if code is None:
        ctx.check("the release gate function is readable in scripts/bump-version.sh", False, "no release_gate() { ... } found")
        return
    lines = code.splitlines()
    for name, pat in STEPS:
        ok = any(re.search(pat, l) and l.rstrip().endswith("|| ok=1") for l in lines)
        ctx.check("the release gate runs %s and fails the release when it fails" % name, ok,
                  "no line `%s ... || ok=1` in release_gate" % pat)
    try:
        with open(os.path.join(ctx.root, "scripts", "fixtures", "pipeline", "required-cases.json"), encoding="utf-8") as fh:
            table = json.load(fh)
        keys = sorted(table) if isinstance(table, dict) else []
        why = "" if keys else "required-cases.json holds no key"
    except (OSError, ValueError) as exc:
        keys, why = [], "required-cases.json cannot be read: %s" % exc
    ran = set()
    for l in lines:
        m = re.search(KEYED_LINE, l)
        if m:
            ran.update(m.group(1).split())
    missing = [k for k in keys if k not in ran]
    ctx.check("every key of required-cases.json is a whole argument of a release gate line `require_cases.py\" <keys> || ok=1`", bool(keys) and not missing,
              why or "no gate line runs: %s" % ", ".join(missing))
    for what, anchor in (("the checker is missing", r"is missing"), ("python3 is missing", r"python3 not found")):
        i = next((n for n, l in enumerate(lines) if re.search(anchor, l)), None)
        ok = i is not None and any(l.strip() == "return 1" for l in lines[i:i + 2])
        ctx.check("the release gate refuses (return 1) when %s" % what, ok, "the refusal for '%s' does not return 1" % what)
    ctx.check("the release gate exports SDR_RELEASE=1 (the cases that need root are failures in a release)", any(l.strip() == "export SDR_RELEASE=1" or l.strip().startswith("export SDR_RELEASE=1 ") for l in lines),
              "release_gate does not export SDR_RELEASE=1")
    ctx.check("the release gate says a missing node leaves the release NOT fully audited", any("node not found" in l and "NOT fully audited" in l for l in lines),
              "the line that says `node not found` does not say the release is NOT fully audited")
    ctx.check("the release gate says a missing PowerShell leaves the release NOT fully audited", any("PowerShell not found" in l and "NOT fully audited" in l for l in lines),
              "the line that says `PowerShell not found` does not say the release is NOT fully audited")
    check_windows_step(ctx, lines)
    check_lane_script(ctx)
    check_coverage_block(ctx)


def check_windows_step(ctx, lines):
    """The Windows step: its lane line ends `|| ok=1` and writes under `--git-common-dir)/sdr/windows-lane`, its warning says NOT fully
    audited, and it is the last step (after the last installers line)."""
    lane = [n for n, l in enumerate(lines) if LANE in l]
    installers = [n for n, l in enumerate(lines) if 'require_cases.py" installers' in l]
    why = []
    if len(lane) != 1 or not lines[lane[0]].rstrip().endswith("|| ok=1"):
        why.append("no single line `%s ... || ok=1`" % LANE)
    elif LANE_OUT not in lines[lane[0]]:
        why.append("the lane's output directory is not `%s`" % LANE_OUT)
    elif not installers or lane[0] < installers[-1]:
        why.append("the Windows step is not after the last installers line")
    if not any(WIN_WARNING in l and "NOT fully audited" in l for l in lines):
        why.append("the line that says `%s` does not say the release is NOT fully audited" % WIN_WARNING)
    ctx.check("the release gate's last step runs windows-lane.sh when a Windows Python answers and fails the release when it fails, or says the "
              "release is NOT fully audited", not why, "; ".join(why))


def check_lane_script(ctx):
    """scripts/windows-lane.sh names the Windows table, types none of its keys (whole words) and refuses only a changed scripts/."""
    why = []
    try:
        with open(os.path.join(ctx.root, "scripts", "windows-lane.sh"), encoding="utf-8") as fh:
            text = fh.read()
    except OSError as exc:
        text, why = "", ["scripts/windows-lane.sh cannot be read: %s" % exc]
    try:
        with open(os.path.join(ctx.root, "scripts", "fixtures", "pipeline", WIN_TABLE), encoding="utf-8") as fh:
            keys = [k for k in json.load(fh) if k.startswith("windows-")]
    except (OSError, ValueError, AttributeError) as exc:
        keys, why = [], why + ["%s cannot be read: %s" % (WIN_TABLE, exc)]
    if not keys:
        why.append("%s holds no key" % WIN_TABLE)
    if text and WIN_TABLE not in text:
        why.append("windows-lane.sh does not name %s" % WIN_TABLE)
    typed = [k for k in keys if re.search(r"(?<![\w-])" + re.escape(k) + r"(?![\w-])", text)]
    if typed:
        why.append("windows-lane.sh types the key(s) %s" % ", ".join(typed))
    if text and not any("status --porcelain -- scripts/" in l for l in text.splitlines()):
        why.append("windows-lane.sh does not refuse with `status --porcelain -- scripts/`")
    ctx.check("windows-lane.sh names required-cases-windows.json, types no key of it, and refuses only a changed scripts/", not why, "; ".join(why))


def check_coverage_block(ctx):
    """The `# windows-coverage:begin/end` block, read in the raw file: after the self-test loop, its two lines ending `|| ok=1`, and the
    loop's run line teeing into the gate run's own directory."""
    try:
        with open(os.path.join(ctx.root, "scripts", "bump-version.sh"), encoding="utf-8") as fh:
            sh = fh.read()
    except OSError:
        sh = ""
    why = []
    m = re.search(r"# windows-coverage:begin\n(.*?)# windows-coverage:end", sh, re.S)
    loop = re.search(r"# selftest-loop:begin\n(.*?)# selftest-loop:end", sh, re.S)
    if not m or not loop:
        why.append("no windows-coverage:begin/end block, or no selftest-loop block")
    else:
        if m.start() < loop.end():
            why.append("the windows-coverage block is not after # selftest-loop:end")
        body = [l.strip() for l in m.group(1).splitlines() if not l.lstrip().startswith("#")]
        if not any("--coverage-keys" in l and "--script-keys" not in l and l.startswith("wkeys=") and l.endswith("|| ok=1") for l in body):
            why.append("the wkeys= assignment does not ask --coverage-keys, or does not end || ok=1")
        if not any('--coverage "$wkey" --output-file "$sdrlogs/' in l and l.endswith("|| ok=1") for l in body):
            why.append('no --coverage "$wkey" --output-file "$sdrlogs/ line ending || ok=1')
        if not any('| tee "$sdrlogs/' in l and l.rstrip().endswith("|| ok=1") for l in loop.group(1).splitlines()):
            why.append('the loop\'s run line does not tee into "$sdrlogs/')
    ctx.check("the windows-coverage block covers every keyed self-test from this gate run's own logs", not why, "; ".join(why))


def _drop(pattern):
    def go(w):
        p = os.path.join(w, "scripts", "bump-version.sh")
        with open(p, encoding="utf-8") as fh:
            keep = [l for l in fh.read().splitlines(True) if not re.search(pattern, l)]
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("".join(keep))
    return go


def _sub(old, new):
    def go(w):
        p = os.path.join(w, "scripts", "bump-version.sh")
        with open(p, encoding="utf-8") as fh:
            s = fh.read()
        assert old in s
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(s.replace(old, new, 1))
    return go


def _lane_sub(old, new):
    def go(w):
        p = os.path.join(w, "scripts", "windows-lane.sh")
        with open(p, encoding="utf-8") as fh:
            s = fh.read()
        assert old in s
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(s.replace(old, new, 1))
    return go


def _move(start, end, before):
    """Move the lines of bump-version.sh from the one holding `start` through the one holding `end` to just before the line holding `before`."""
    def go(w):
        p = os.path.join(w, "scripts", "bump-version.sh")
        with open(p, encoding="utf-8") as fh:
            ls = fh.read().splitlines(True)
        a = next(i for i, l in enumerate(ls) if start in l)
        b = next(i for i in range(a, len(ls)) if end in ls[i])
        block, rest = ls[a:b + 1], ls[:a] + ls[b + 1:]
        at = next(i for i, l in enumerate(rest) if before in l)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("".join(rest[:at] + block + rest[at:]))
    return go


def _add_key(w):
    p = os.path.join(w, "scripts", "fixtures", "pipeline", "required-cases.json")
    with open(p, encoding="utf-8") as fh:
        table = json.load(fh)
    table["zz-key-no-gate-line-runs"] = dict(next(iter(table.values())))
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(table, fh)


def _empty_table(w):
    with open(os.path.join(w, "scripts", "fixtures", "pipeline", "required-cases.json"), "w", encoding="utf-8") as fh:
        fh.write("{}\n")


def _keyed_plants():
    out = []
    for args in KEYED:
        line = REQUIRE + " " + args + " || ok=1"
        only = "runs require_cases.py %s and fails" % args
        out += [("require_cases.py %s removed from release_gate" % args, _drop(re.escape(line) + "$"), True, only),
                ("require_cases.py %s behind an echo" % args, _sub(line, "echo " + line), True, only),
                ("require_cases.py %s no longer fails the release" % args, _sub(line, line[:-len("|| ok=1")] + "|| true"), True, only)]
    return out


def plants(ctx):
    return _keyed_plants() + [
        ("hook-guards with extra flags that read a captured output", _sub('require_cases.py" hook-guards || ok=1', 'require_cases.py" hook-guards --output-file x --rc 0 || ok=1'), True, "every key of required-cases.json"),
        ("a key added to required-cases.json that no gate line runs", _add_key, True, "every key of required-cases.json"),
        ("required-cases.json emptied: no key, so nothing is owed (a failure, never a pass)", _empty_table, True, "every key of required-cases.json"),
        ("the PowerShell warning forgets to say the release is not audited", _sub("PowerShell not found — the install.ps1 cases did not run: this release is NOT fully audited", "PowerShell not found — the install.ps1 cases did not run: this release is audited"), True, "missing PowerShell"),
        ("the node warning loses the words while the PowerShell one keeps them", _sub("node not found — the pipeline control-flow check did not run: this release is NOT fully audited", "node not found — the pipeline control-flow check did not run: this release is audited"), True, "missing node"),
        ("the kernel's full replay removed from release_gate", _drop(r"^\s*python3 -B -I .*check-kernel\.py"), True, "check-kernel.py"),
        ("the kernel's replay not isolated (-I dropped)", _sub('python3 -B -I "$REPO_ROOT/scripts/check-kernel.py"', 'python3 -B "$REPO_ROOT/scripts/check-kernel.py"'), True, "check-kernel.py"),
        ("the kernel's replay no longer fails the release", _sub('check-kernel.py" || ok=1', 'check-kernel.py" || true'), True, "check-kernel.py"),
        ("plants.py removed from release_gate", _drop(r"fixtures/pipeline/plants\.py\" \|\| ok=1"), True, "plants.py"),
        ("protected_clauses.py removed from release_gate", _drop(r"protected_clauses\.py\" .*--final"), True, "protected_clauses.py"),
        ("require_cases.py git-isolation removed from release_gate", _drop(r"require_cases\.py\" git-isolation"), True, "require_cases.py git-isolation"),
        ("git-isolation behind an echo", _sub('    python3 -B "$REPO_ROOT/scripts/fixtures/pipeline/require_cases.py" git-isolation || ok=1', '    echo python3 -B "$REPO_ROOT/scripts/fixtures/pipeline/require_cases.py" git-isolation || ok=1'), True, "require_cases.py git-isolation"),
        ("git-isolation with extra flags that read a captured output", _sub('require_cases.py" git-isolation || ok=1', 'require_cases.py" git-isolation --output-file /dev/null --rc 0 || ok=1'), True, "require_cases.py git-isolation"),
        ("git-isolation-root removed from release_gate", _drop(r"require_cases\.py\" git-isolation-root"), True, "git-isolation-root"),
        ("the scrub's own selftest removed from release_gate", _drop(r"invariants/scrub\.py\" --selftest"), True, "scrub.py --selftest"),
        ("the scrub's own selftest no longer fails the release", _sub('scrub.py" --selftest || ok=1', 'scrub.py" --selftest || true'), True, "scrub.py --selftest"),
        ("the scrub's own selftest behind an echo", _sub('    python3 -B "$REPO_ROOT/scripts/invariants/scrub.py" --selftest || ok=1', '    echo python3 -B "$REPO_ROOT/scripts/invariants/scrub.py" --selftest || ok=1'), True, "scrub.py --selftest"),
        ("the release-entry check removed from release_gate", _drop(r"scripts/check-release-entry\.py\" --root"), True, "check-release-entry.py"),
        ("the release-entry check no longer fails the release", _sub('check-release-entry.py" --root "$REPO_ROOT" || ok=1', 'check-release-entry.py" --root "$REPO_ROOT" || true'), True, "check-release-entry.py"),
        ("the release-entry check behind an echo", _sub('    python3 -B "$REPO_ROOT/scripts/check-release-entry.py" --root "$REPO_ROOT" || ok=1', '    echo python3 -B "$REPO_ROOT/scripts/check-release-entry.py" --root "$REPO_ROOT" || ok=1'), True, "check-release-entry.py"),
        ("the release-entry cases removed from release_gate", _drop(r"require_cases\.py\" release-entry"), True, "require_cases.py release-entry"),
        ("SDR_RELEASE no longer exported", _drop(r"export SDR_RELEASE=1"), True, "exports SDR_RELEASE"),
        ("a missing checker returns 0", _sub("so the release is refused.\" >&2\n        return 1", "so the release is refused.\" >&2\n        return 0"), True, "checker is missing"),
        ("a missing python3 returns 0", _sub("so the release is refused.\" >&2\n        return 1\n    fi\n    printf", "so the release is refused.\" >&2\n        return 0\n    fi\n    printf"), True, "python3 is missing"),
        ("the node warning forgets to say the release is not audited", _sub("NOT fully audited", "audited"), True, "NOT fully audited"),
        ("the Windows lane line ends || true", _sub('"$winpy" || ok=1', '"$winpy" || true'), True, "runs windows-lane.sh"),
        ("the Windows warning without NOT fully audited", _sub("native Windows Python not reachable — the Windows cases did not run: this release is NOT fully audited",
                                                              "native Windows Python not reachable — the Windows cases did not run: this release is audited"), True, "runs windows-lane.sh"),
        ("the Windows lane's output directory back to the .git/sdr literal", _sub('"$(env -u GIT_DIR -u GIT_INDEX_FILE -u GIT_OBJECT_DIRECTORY -u GIT_ALTERNATE_OBJECT_DIRECTORIES -u GIT_NAMESPACE -u GIT_WORK_TREE -u GIT_COMMON_DIR -u GIT_PREFIX git -C "$REPO_ROOT" rev-parse --path-format=absolute --git-common-dir)/sdr/windows-lane"',
                                                                                  '"$REPO_ROOT/.git/sdr/windows-lane"'), True, "runs windows-lane.sh"),
        ("the Windows step moved before the node block", _move('local winpy="${SDR_WIN_PY', "    fi", "# The pipeline's control flow, against stubbed agents"), True, "runs windows-lane.sh"),
        ("a key typed into the lane script", _lane_sub("\nexit 0\n", "\nrun_key windows-kernel 3.13\nexit 0\n"), True, "types no key"),
        ("a key typed as a whole word inside a quoted argument of the lane script", _lane_sub('--script-keys > /dev/null', '--script-keys "windows-kernel" > /dev/null'), True, "types no key"),
        ("the lane script refuses any dirty tree (the scripts/ pathspec removed)", _lane_sub("status --porcelain -- scripts/)", "status --porcelain)"), True, "types no key"),
        ("the windows-coverage block moved above the self-test loop", _move("# windows-coverage:begin", "# windows-coverage:end", "# selftest-loop:begin"), True, "windows-coverage block"),
        ("the --coverage-keys assignment ends || true", _sub("--coverage-keys) || ok=1", "--coverage-keys) || true"), True, "windows-coverage block"),
        ("the coverage keys asked back with --script-keys (each shard key judged alone against the whole suite's log)", _sub("--coverage-keys) ||", "--script-keys) ||"), True,
         "windows-coverage block"),
        ("the --coverage line removed", _drop(r'--coverage "\$wkey"'), True, "windows-coverage block"),
        ("the --coverage line ends || true", _sub('--output-file "$sdrlogs/${wkey#windows-}.log" || ok=1', '--output-file "$sdrlogs/${wkey#windows-}.log" || true'), True, "windows-coverage block"),
        ("the self-test loop no longer tees into the run directory", _sub(' 2>&1 | tee "$sdrlogs/$stem.log" || ok=1', " || ok=1"), True, "windows-coverage block"),
    ]
