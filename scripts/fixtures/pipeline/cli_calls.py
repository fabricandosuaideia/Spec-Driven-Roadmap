# Layer: maintainer
"""Every script call in a pipeline prompt is accepted by the real CLI of that script.

    cli_calls.py [FILE ...]     reads prompts from the FILEs (stdin when none) and runs every call it finds
    cli_calls.py --selftest

A stub test that only looks for a string in a prompt passes with a wrong flag, and the wrong flag then fails in the first real run, at the
price of a whole attempt. This helper finds each `python3 <dir>/scripts/<name>.py <args>` call of the nine scripts below, builds a throwaway
git repository (the gate's corpus laid in, a `.specify/` folder, one commit), replaces the call's `--root` value by it (and any other absolute
path, `$VAR` or `<placeholder>` by a file inside it: nothing outside the throwaway repository is ever an argument) and RUNS the real script.
A call fails when the script answers with an argparse error (`usage:`, `unrecognized arguments`, `invalid choice`, `required`, `expected`) or
when its subcommand is missing. Exit codes 0, 1 and 2-for-cannot-decide are all fine: the point is that the flags parse, not what the gate
decides on the fixture. The last line is `cli_calls: <n> calls accepted` (exit 0) or `cli_calls: <k> of <n> calls refused` (exit 1).
"""

import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile


def _bounded():
    """The sibling bounded.py: a run killed at its bound takes its whole process group with it, not only the direct child."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("sdr_bounded", os.path.join(os.path.dirname(os.path.abspath(__file__)), "bounded.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


run_group = _bounded().run_group

HERE = os.path.dirname(os.path.abspath(__file__))

# sdrlib, loaded by path (this fixture is not one of its importers): the git isolation, and nothing else.
import importlib.util as _ilu
sys.dont_write_bytecode = True  # the library is loaded for its helper; no .pyc beside it
_sdrlib_spec = _ilu.spec_from_file_location("sdrlib", os.path.join(HERE, "..", "..", "sdrlib.py"))
try:
    sdrlib = _ilu.module_from_spec(_sdrlib_spec)
    _sdrlib_spec.loader.exec_module(sdrlib)
except Exception as _exc:  # a missing or broken library is "could not run" (exit 2), never a traceback with the exit 1 that elsewhere means a finding
    sys.stderr.write("cannot import sdrlib: %s\n" % _exc)
    sys.exit(2)
SCRIPTS = os.path.abspath(os.path.join(HERE, "..", ".."))
CORPUS = os.path.join(HERE, "..", "speckit", "base")
NAMES = ("speckit-gate", "speckit-seed", "gate-run", "gate-facts", "hardware-probe", "feature-brief", "status-block", "record-barrier",
         "destructive-scan", "test-edit-guard", "config-guard", "lessons")
CALL = re.compile(r"python3 +(?:-I +)?\S*?scripts/(%s)\.py(?=[\s\"'`]|$)" % "|".join(re.escape(n) for n in NAMES))
PLACEHOLDER = re.compile(r"<[^<>\n]*>")
ARGPARSE = re.compile(r"(^|\n)usage: |unrecognized arguments|invalid choice|the following arguments are required|: error: ")
# ceiling = roundUp(max(2.5 x worst observed, 3 x median)), floor 60 s (the maintainer's empirical ceiling rule, never lowered); a `--help`-sized call whose worst under load was ~60 s: 2.5 x 60
# Measured 2026-11-19 on this machine (load average 20 to 80, 50 calls of the nine scripts, one run): worst 1.5 s, median 0.3 s; the rule gives the 60 s floor and the constant is not lowered.
TIMEOUT_S = 150


def end_of_call(text):
    """Index in `text` (the part of a line after the script name) where the arguments end: the first delimiter outside quotes."""
    quote = None
    i = 0
    while i < len(text):
        c = text[i]
        if quote:
            if c == quote:
                quote = None
        elif c in "\"'":
            quote = c
        elif c in "\n`;)|&><":
            return i
        elif text.startswith(" — ", i) or text.startswith(" (", i):
            return i
        elif c in ".,:" and (i + 1 == len(text) or text[i + 1] in " \n"):
            return i
        elif text.startswith(" and ", i) or text.startswith(" then ", i):
            return i
        i += 1
    return len(text)


def calls_in(text):
    """[(script name, [args])] for every call of a known script in `text` (lines are scanned one by one)."""
    found = []
    for raw in text.split("\n"):
        line = PLACEHOLDER.sub("x", raw)
        for m in CALL.finditer(line):
            rest = line[m.end():]
            args_text = rest[:end_of_call(rest)].strip()
            try:
                args = shlex.split(args_text)
            except ValueError:
                args = args_text.split()
            found.append((m.group(1), args))
    return found


def make_repo(tmp):
    repo = os.path.join(tmp, "repo")
    shutil.copytree(CORPUS, repo)
    os.makedirs(os.path.join(repo, ".specify", "memory"))
    with open(os.path.join(repo, ".specify", "memory", "constitution.md"), "w", encoding="utf-8") as fh:
        fh.write("# Constitution\n")
    with open(os.path.join(repo, "placeholder.log"), "w", encoding="utf-8") as fh:
        fh.write("ran 1\n")
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull, HOME=tmp)
    for cmd in (["git", "init", "-q", "-b", "main"], ["git", "config", "user.email", "t@example.invalid"], ["git", "config", "user.name", "t"],
                ["git", "add", "-A"], ["git", "commit", "-q", "-m", "base"]):
        run_group(cmd, cwd=repo, env=env, check=True, capture_output=True, timeout=TIMEOUT_S)
    return repo, env


def rewrite(args, repo):
    """The call's arguments with every path of the outside world replaced by the throwaway repository's."""
    out = []
    for i, a in enumerate(args):
        prev = args[i - 1] if i else ""
        if prev == "--root":
            out.append(repo)
        elif prev == "--sha":
            out.append("deadbeef")
        elif a.startswith("/") or "$" in a or a.startswith("~"):
            out.append(os.path.join(repo, "placeholder.log"))
        else:
            out.append(a)
    return out


def refused(name, args, repo, env):
    """None when the real script accepted the call's shape, else the first line of what it said."""
    if name in ("speckit-gate", "speckit-seed", "gate-facts", "config-guard") and (not args or args[0].startswith("-")):
        if not (args and args[0] in ("--selftest", "-h", "--help")):
            return "the subcommand is missing"
    argv = ["python3", os.path.join(SCRIPTS, name + ".py")] + rewrite(args, repo)
    try:
        res = run_group(argv, cwd=repo, env=env, capture_output=True, text=True, timeout=TIMEOUT_S, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return "timed out after %d s" % TIMEOUT_S
    if res.returncode == 2 and ARGPARSE.search(res.stderr + "\n" + res.stdout):
        lines = [ln for ln in (res.stderr + res.stdout).split("\n") if "error" in ln or "usage" in ln]
        return (lines[-1] if lines else "argparse refused the arguments").strip()
    return None


def check(text):
    """(accepted, refusals) over the unique calls of `text`."""
    seen, todo = set(), []
    for name, args in calls_in(text):
        key = (name, tuple(args))
        if key not in seen:
            seen.add(key)
            todo.append((name, args))
    bad = []
    with tempfile.TemporaryDirectory(prefix="cli-calls-") as tmp:
        repo, env = make_repo(tmp)
        for name, args in todo:
            why = refused(name, args, repo, env)
            if why:
                bad.append("%s %s -> %s" % (name, " ".join(args), why))
    return len(todo), bad


GOOD = """\
python3 .claude/skills/spec-driven-roadmap/scripts/speckit-gate.py check a --root /p --main main --survivors minor — and report
python3 s/scripts/speckit-gate.py status a --root /p --json
python3 s/scripts/speckit-gate.py hash a --root /p
python3 s/scripts/speckit-seed.py preflight --root /p --fix-gitignore
python3 s/scripts/speckit-seed.py constitution --root /p --check
python3 s/scripts/speckit-seed.py pointer a --root /p — exit 1 means stop
python3 s/scripts/gate-run.py --root "/p" --kind gate --label prove:a:1 ); echo $?
python3 s/scripts/gate-run.py --root /p --kind gate --receipt a
python3 s/scripts/gate-facts.py compare --root /p --log $D/log
python3 s/scripts/gate-facts.py main-owed --root /p
python3 s/scripts/gate-facts.py main-record --root /p --sha <that commit> --log $D/log
python3 s/scripts/hardware-probe.py check --root /p
python3 s/scripts/feature-brief.py a --root /p --for specify
python3 s/scripts/status-block.py docs/ROADMAP.md --last-run "<one line: how many merged, blocked>" --note <that file>
python3 s/scripts/record-barrier.py --root /p --sha <that commit>
python3 s/scripts/test-edit-guard.py --root /p --main main --branch feat/a — exit 0 is required
python3 s/scripts/config-guard.py check --root /p --base main --head feat/a --fork — exit 0 is required
python3 s/scripts/config-guard.py check --root /p --base 0123456789abcdef0123456789abcdef01234567 --head refs/heads/main --allow featureStatus — and reply
"""
BAD = [
    ("speckit-gate.py a --root /p", "a gate call without its subcommand"),
    ("speckit-gate.py check a --root /p --frozen", "the --frozen flag does not exist"),
    ("speckit-gate.py check a --root /p --allow-empty", "the --allow-empty flag does not exist"),
    ("speckit-seed.py pointer a --root /p --unattended", "pointer takes no --unattended"),
    ("gate-run.py --root /p --role prove", "gate-run takes no --role"),
    ("gate-run.py --root /p --kind lighter", "gate-run's kind is gate, barrier or postmerge"),
    ("gate-run.py --root /p -- make check", "gate-run takes no command argument"),
    ("speckit-seed.py --root /p", "a seeder call without its subcommand"),
    ("config-guard.py check --root /p --base main --head feat/a --frozen", "the --frozen flag does not exist"),
    ("config-guard.py --root /p --base main --head feat/a", "a config-guard call without its check action"),
    ("config-guard.py check --root /p --base main", "a config-guard call without --head"),
]


def vocab_suite():
    """The loader's bookkeeping for the cases that need a retired name (scripts/invariants/_vocab.py of this repository, by path)."""
    import importlib.util
    here = os.path.dirname(os.path.abspath(__file__))
    spec = importlib.util.spec_from_file_location("sdr_cli_calls_vocab", os.path.join(here, "..", "..", "invariants", "_vocab.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.Suite()


def selftest():
    cases, failures = 0, []

    def expect(name, cond):
        nonlocal cases
        cases += 1
        if not cond:
            failures.append(name)

    found = calls_in(GOOD)
    expect("every line of the good sample yields one call", len(found) == len(GOOD.strip().split("\n")))
    expect("a call ends at an em dash", ("speckit-gate", ["check", "a", "--root", "/p", "--main", "main", "--survivors", "minor"]) in found)
    expect("a quoted argument stays one token", any(n == "status-block" and a[1:2] == ["--last-run"] and len(a) == 5 for n, a in found))
    expect("a call ends at a closing parenthesis", ("gate-run", ["--root", "/p", "--kind", "gate", "--label", "prove:a:1"]) in found)
    expect("a script that is not in the table is not a call", calls_in("python3 s/scripts/plan-pipeline.py --root /p") == [])
    accepted, bad = check(GOOD)
    expect("every good call is accepted by the real script (%s)" % "; ".join(bad), accepted == len(found) and not bad)
    for text, why in BAD:
        accepted, bad = check("python3 s/scripts/" + text)
        expect("refused: " + why, accepted == 1 and len(bad) == 1)
    # One more refused call needs a retired name (the option of the removed seed step): it is read from the local list of them, and the case is
    # NOT RUN on a machine that has none. The parser must not KNOW the option: any other argparse error (an option that exists and lacks its
    # value) is not this refusal, so the text `unrecognized arguments` is required.
    suite = vocab_suite()
    retired = "refused: status-block takes no flag of the removed seed step"
    vocab = suite.need(retired)
    if vocab is not None:
        accepted, bad = check("python3 s/scripts/status-block.py docs/ROADMAP.md " + vocab.name("oldFlag"))
        expect(retired, accepted == 1 and len(bad) == 1 and "unrecognized arguments" in bad[0])
    for f in failures:
        print("  FAIL " + f)
    if suite.close():
        failures.append("a release without the local list")
    print("cli_calls: selftest %d cases ok" % (cases - len(failures)) if not failures else "cli_calls: selftest %d of %d cases failed" % (len(failures), cases))
    return 1 if failures else 0


def main(argv):
    if argv[:1] == ["--selftest"]:
        return selftest()
    if any(a.startswith("-") for a in argv):
        print("usage: cli_calls.py [FILE ...] | --selftest", file=sys.stderr)
        return 2
    try:
        text = "\n".join(open(f, encoding="utf-8").read() for f in argv) if argv else sys.stdin.read()
    except OSError as exc:
        print("cli_calls: cannot read the prompts: %s" % exc, file=sys.stderr)
        return 2
    n, bad = check(text)
    if n == 0:
        print("cli_calls: no call of a known script found: refusing an empty pass")
        return 1
    for b in bad:
        print("  FAIL " + b)
    print("cli_calls: %d calls accepted" % n if not bad else "cli_calls: %d of %d calls refused" % (len(bad), n))
    return 1 if bad else 0


if __name__ == "__main__":
    with sdrlib.git_isolation():  # the throwaway repository is its own, whatever the caller's GIT_* and TMPDIR are
        sys.exit(main(sys.argv[1:]))
