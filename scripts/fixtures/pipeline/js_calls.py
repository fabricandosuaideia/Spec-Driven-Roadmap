# Layer: maintainer
"""Every `scripts/<name>.py <sub> --flag ...` written inside the pipelines' own strings names a script, a subcommand and flags that exist.

    js_calls.py [FILE ...]     default: roadmap-pipeline.js, manager-pipeline.js (plan-pipeline.py builds its commands from variables, which cli_calls.py and the scenario of check-pipeline.mjs run)
    js_calls.py --selftest

`ref_calls.py` reads the four reference texts; this reads the prompts the two Workflow scripts build and the commands the manager script names. It finds each
`scripts/<name>.py` mention with the words that follow it on the same line, asks the REAL script `--help` (and `<sub> --help`) in a scratch folder (it never
executes a call) and requires: the script exists and answers `--help` with exit 0; every `--flag` is declared by the script or by the subcommand; a word that
follows the script and looks like a subcommand is one when the script has subcommands. `cli_calls.py` runs the calls the recorded prompts hold; this is the
static half over the source strings. Last line: `js_calls: <n> calls, <k> gaps` (exit 1 on a gap, and on a file with no call at all).
"""

import os
import re
import subprocess
import sys


def _bounded():
    """The sibling bounded.py: a run killed at its bound takes its whole process group with it, not only the direct child."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("sdr_bounded", os.path.join(os.path.dirname(os.path.abspath(__file__)), "bounded.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


run_group = _bounded().run_group

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
FILES = ("scripts/roadmap-pipeline.js", "scripts/manager-pipeline.js")
CALL = re.compile(r"scripts/([a-z][a-z-]*)\.py((?:[ \t]+[^\s`\"'$;)(]+|[ \t]+\$\{[^}]*\}|[ \t]+<[^>\n]*>)*)")
FLAG = re.compile(r"--[a-z][a-z-]*")
# ceiling = roundUp(max(2.5 x worst observed, 3 x median)), floor 60 s (the maintainer's empirical ceiling rule, never lowered); a `--help` call was 30 s before this rule (below the floor): 2.5 x 30
# Measured 2026-11-19 on this machine (load average 20 to 80, 34 `--help` calls, one run): worst 0.7 s, median 0.2 s; the rule gives the 60 s floor and the constant is not lowered.
HELP_TIMEOUT_S = 75


def helptext(scripts, name, sub, cache):
    key = (name, sub)
    if key not in cache:
        argv = [sys.executable, "-B", os.path.join(scripts, name + ".py")] + ([sub] if sub else []) + ["--help"]
        try:
            r = run_group(argv, capture_output=True, text=True, cwd=os.path.dirname(os.path.abspath(scripts)), timeout=HELP_TIMEOUT_S, stdin=subprocess.DEVNULL)
            cache[key] = (r.returncode, r.stdout + r.stderr)
        except (OSError, subprocess.TimeoutExpired):
            cache[key] = (None, "")
    return cache[key]


def gaps_in(text, scripts, label="text"):
    """(calls, [gap lines]) for the mentions in `text`."""
    cache, gaps, calls = {}, [], 0
    for ln, line in enumerate(text.split("\n"), 1):
        for m in CALL.finditer(line):
            name, toks = m.group(1), m.group(2).split()
            calls += 1
            where = "%s:%d %s.py" % (label, ln, name)
            if not os.path.isfile(os.path.join(scripts, name + ".py")):
                gaps.append("%s: no such script" % where)
                continue
            rc, top = helptext(scripts, name, "", cache)
            if rc != 0:
                gaps.append("%s: --help exits %s" % (where, rc))
                continue
            sub, full = None, top
            if toks and re.fullmatch(r"[a-z][a-z-]*", toks[0]):
                rc2, txt2 = helptext(scripts, name, toks[0], cache)
                if rc2 == 0 and "usage" in txt2.lower() and "invalid choice" not in txt2:
                    sub, full = toks[0], txt2
                elif re.search(r"\{[^}]*\}", top) and not re.search(r"[{,]%s[,}]" % re.escape(toks[0]), top):
                    gaps.append("%s: %r is not a subcommand" % (where, toks[0]))
                    continue
            for fl in FLAG.findall(" ".join(toks)):
                if fl not in full and fl not in top:
                    gaps.append("%s%s: %s is not declared" % (where, " " + sub if sub else "", fl))
    return calls, gaps


def selftest():
    failed = 0

    def expect(name, cond):
        nonlocal failed
        print(("  ok   " if cond else "  FAIL ") + name)
        failed += 0 if cond else 1

    scripts = os.path.join(ROOT, "scripts")
    good = "python3 ${SKILL}/scripts/speckit-gate.py check ${f.name} --root ${P} --main ${MAIN}\npython3 x/scripts/gate-run.py --root ${P} --receipt a\n"
    n, gaps = gaps_in(good, scripts)
    expect("two good calls are accepted", n == 2 and not gaps)
    n, gaps = gaps_in("scripts/speckit-gate.py check a --root x --frozen", scripts)
    expect("a flag the script does not declare is a gap", len(gaps) == 1 and "--frozen" in gaps[0])
    n, gaps = gaps_in("scripts/speckit-gate.py verify a --root x", scripts)
    expect("a word that is not a subcommand is a gap", len(gaps) == 1 and "not a subcommand" in gaps[0])
    n, gaps = gaps_in("scripts/no-such-script.py --root x", scripts)
    expect("a script that does not exist is a gap", len(gaps) == 1 and "no such script" in gaps[0])
    n, gaps = gaps_in("scripts/gate-run.py --root x --role prove", scripts)
    expect("gate-run takes no --role", len(gaps) == 1)
    n, gaps = gaps_in("nothing here", scripts)
    expect("a text with no call has none", n == 0)
    import tempfile
    with tempfile.TemporaryDirectory(prefix="js-calls-") as d:
        empty = os.path.join(d, "empty.js")
        with open(empty, "w", encoding="utf-8") as fh:
            fh.write("no call in here\n")
        expect("a file with no call at all is a failure, never an empty pass", main([empty]) == 1)
    print("\n%d failed" % failed)
    return 1 if failed else 0


def main(argv):
    if argv[:1] == ["--selftest"]:
        return selftest()
    files = argv or list(FILES)
    scripts = os.path.join(ROOT, "scripts")
    total, allgaps = 0, []
    for rel in files:
        try:
            with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
                text = fh.read()
        except OSError as exc:
            allgaps.append("%s: cannot be read (%s)" % (rel, exc.strerror))
            continue
        n, gaps = gaps_in(text, scripts, rel)
        if n == 0:
            gaps.append("%s: no call found: an empty pass is a failure" % rel)
        total += n
        allgaps += gaps
    for g in allgaps:
        print("  FAIL " + g)
    print("js_calls: %d calls, %d gaps" % (total, len(allgaps)))
    return 1 if allgaps else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
