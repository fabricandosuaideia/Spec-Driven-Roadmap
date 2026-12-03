# Layer: maintainer
"""The case gate: a counted `0 failed` is not a pass unless the cases this lane added are among the lines that were counted.

    require_cases.py <key> [<key> ...] [--output-file F --rc N]
    require_cases.py --selftest

For each key, required-cases.json holds the command, the regex the LAST non-empty line of its output must match, the prefix of a
passing case's line and the list of required case names. The command runs in the repository root and must exit 0 with that last
line and every required `<prefix><name>` line. The last line printed is
`require_cases: <key>: <present> of <total> required cases present, <failed> failed`; exit 0 only when present equals total and
failed is 0; exit 2 for an unknown key or a JSON that cannot be read. `--output-file F --rc N` read a captured output instead of
running the command (the planted-defect runner uses them).

Several keys that share one command (`require_cases.py installers installers-powershell`) run it ONCE, within the largest budget among
them, and judge each key on that one output: one summary line per key, in the order given, so the last line is the last key's. Every
key named is judged; keys whose commands differ are refused (exit 2) and nothing runs. Before the summaries, every `  FAIL ` / `  ✗ `
line of the output judged is printed again (at most MAX_ECHO, then one line `... and N more FAIL lines`), so a red suite names its
failures without a second run; the summary line stays the last line, unchanged. No key of the table may run this script itself (a
judge that judges itself proves nothing; a selftest case holds the table to it).

The suite runs in a session of its own (bounded.py), so a signal sent to this process never reaches it: a SIGTERM (the ceiling of a
`timeout` around this script) or a SIGHUP (a closed terminal) used to end the judge and leave the whole suite running as an orphan. On
either, this script kills every process group it started (bounded.py's sweep) and exits 128 + the signal's number, as a shell reports a
death by that signal. A signal that was already ignored when this script started (SIG_IGN: `nohup` ignores SIGHUP) stays ignored.

A case that needs a retired name cannot run on a machine without the local list of them (scripts/invariants/_vocab.py). Such a case is
named a second time, under the key's `needsVocabulary`. Without the list, and only then, a required case with no ok line counts as NOT RUN
when the suite printed its line `NOT RUN (no local vocabulary): <name>` AND the table lists it; the last line then ends with
`, <K> not run (no local vocabulary)` and the exit code is 0 when present + K equals total. With the list, a NOT RUN line in the output is
a failure (the suite judged without the file this run holds); in a release (SDR_RELEASE=1) any K is one. A name under `needsVocabulary`
that is not a required case is a table that cannot be read (exit 2), and so is a broken list.
"""

import json
import os
import re
import signal
import subprocess
import sys


def _bounded():
    """The sibling bounded.py: a run killed at its bound takes its whole process group with it, not only the direct child."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("sdr_bounded", os.path.join(os.path.dirname(os.path.abspath(__file__)), "bounded.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_BOUNDED = _bounded()
run_group = _BOUNDED.run_group

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
TABLE = os.path.join(HERE, "required-cases.json")
TIMEOUT_S = 900
MAX_ECHO = 40   # the FAIL lines of a judged output printed again before the summary, at most


def load(path=TABLE):
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError("the table is not an object")
    return data


def budget(spec):
    """Seconds a key's command may run: its own `timeout` when the table gives one (an integer, never below the default), else TIMEOUT_S."""
    t = spec.get("timeout", TIMEOUT_S)
    return t if isinstance(t, int) and not isinstance(t, bool) and t >= TIMEOUT_S else TIMEOUT_S


def shared_spec(table, keys):
    """(the spec of the one run that serves every key, None) or (None, why the keys are refused): known keys, one command among them; the
    budget is the largest of theirs."""
    unknown = [k for k in keys if k not in table]
    if unknown:
        return None, "unknown key %s (known: %s)" % (", ".join(repr(k) for k in unknown), ", ".join(sorted(table)))
    commands = {json.dumps(table[k]["command"]) for k in keys}
    if len(commands) != 1:
        return None, "keys with different commands are refused (one run judges every key it is given): %s" % ", ".join(
            "%s: %s" % (k, " ".join(table[k]["command"])) for k in keys)
    return {"command": table[keys[0]]["command"], "timeout": max(budget(table[k]) for k in keys)}, None


def fail_echo(output):
    """The `  FAIL ` / `  ✗ ` lines of a judged output, at most MAX_ECHO of them, then one line that counts the rest."""
    fails = [ln for ln in output.split("\n") if ln.startswith("  FAIL ") or ln.startswith("  ✗ ")]
    return fails[:MAX_ECHO] + (["... and %d more FAIL lines" % (len(fails) - MAX_ECHO)] if len(fails) > MAX_ECHO else [])


def summary(key, present, total, failed, skipped):
    """The last line printed for one key (plants.py and the chain read it: its words do not change)."""
    return "require_cases: %s: %d of %d required cases present, %d failed%s" % (key, present, total, failed, ", %d not run (no local vocabulary)" % skipped if skipped else "")


def verdict(table, keys, output, rc, state="present", release=False):
    """(the lines to print, exit code) for one judged output and the keys it serves: the FAIL echo, then per key its problems and its summary."""
    out, code = fail_echo(output), 0
    for key in keys:
        present, total, failed, problems, skipped = judge(key, table[key], output, rc, state, release)
        out += problems + [summary(key, present, total, failed, skipped)]
        code = code if present + skipped == total and failed == 0 else 1
    return out, code


def on_signal(signum, _frame):
    """SIGTERM / SIGHUP: kill the suite's process group (and any other group this process started), then exit 128 + n."""
    _BOUNDED.sweep()
    raise SystemExit(128 + signum)


def install_handlers():
    """The handler for SIGTERM and, where the platform has it, SIGHUP; main() installs it before anything runs. A signal the caller set to
    be ignored (nohup) is left ignored."""
    for sig in (signal.SIGTERM, getattr(signal, "SIGHUP", None)):
        if sig is not None and signal.getsignal(sig) != signal.SIG_IGN:
            signal.signal(sig, on_signal)


def execute(spec):
    """(output, exit code) of a key's command in the repository root, within the key's budget."""
    p = run_group(spec["command"], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=budget(spec))
    return p.stdout.decode("utf-8", "replace"), p.returncode


NOT_RUN = "NOT RUN (no local vocabulary)"      # the loader's fixed text (main() refuses a loader that says otherwise)
RELEASE_SENTENCE = "a release is never cut by a scanner that did not run"


def loader():
    """scripts/invariants/_vocab.py of this repository, by path."""
    import importlib.util
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("sdr_require_vocab", os.path.join(ROOT, "scripts", "invariants", "_vocab.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def stray_needs(spec):
    """The names under `needsVocabulary` that are not required cases: a table in which the two lists say different things."""
    return sorted(set(spec.get("needsVocabulary", ())) - set(spec["cases"]))


def judge(key, spec, output, rc, state="present", release=False):
    """(present, total, failed, problems, not run) for one captured output. `state` is the local list's for this run (present, absent)."""
    lines = output.split("\n")
    nonempty = [ln for ln in lines if ln.strip()]
    prefix, names, needs = spec["prefix"], list(spec["cases"]), set(spec.get("needsVocabulary", ()))
    said = set(ln.strip()[len(NOT_RUN) + 2:] for ln in lines if ln.strip().startswith(NOT_RUN + ": "))
    present, skipped, problems = 0, 0, []
    for n in names:
        if (prefix + n) in lines:
            present += 1
        elif state == "absent" and n in needs and n in said:
            skipped += 1
        else:
            problems.append("missing case: " + n)
    failed = sum(1 for ln in lines if ln.startswith("  FAIL ") or ln.startswith("  ✗ "))
    if state != "absent" and any(NOT_RUN in ln for ln in lines):
        failed += 1
        problems.append("the suite printed a %s line while the local vocabulary is %s: it judged without the file this run holds" % (NOT_RUN, state))
    if skipped and release:
        failed += 1
        problems.append("refused: %s" % RELEASE_SENTENCE)
    if rc != 0:
        failed += 1
        problems.append("the command exited %s, not 0" % rc)
    if not nonempty or not re.search(spec["final"], nonempty[-1]):
        failed += 1
        problems.append("the last line %r does not match %s" % (nonempty[-1] if nonempty else "", spec["final"]))
    return present, len(names), failed, problems, skipped


def main(argv):
    if argv[:1] == ["--selftest"]:
        return selftest()
    install_handlers()
    out_file = rc_given = None
    args = list(argv)
    if "--output-file" in args:
        i = args.index("--output-file")
        out_file = args[i + 1] if i + 1 < len(args) else None
        del args[i:i + 2]
    if "--rc" in args:
        i = args.index("--rc")
        rc_given = args[i + 1] if i + 1 < len(args) else None
        del args[i:i + 2]
    if not args or any(a.startswith("-") for a in args):
        print("usage: require_cases.py <key> [<key> ...] [--output-file F --rc N] | --selftest", file=sys.stderr)
        return 2
    keys = args
    try:
        table = load()
    except (OSError, ValueError) as exc:
        print("require_cases: cannot read %s: %s" % (TABLE, exc), file=sys.stderr)
        return 2
    try:
        spec, why = shared_spec(table, keys)
    except (KeyError, TypeError) as exc:
        spec, why = None, "the table cannot be read for these keys: %s: %s" % (type(exc).__name__, exc)
    if spec is None:
        print("require_cases: %s" % why, file=sys.stderr)
        return 2
    for key in keys:
        if stray_needs(table[key]):
            print("require_cases: %s: `needsVocabulary` names what `cases` does not: %s" % (key, "; ".join(stray_needs(table[key]))), file=sys.stderr)
            return 2
    try:
        L = loader()
        if (L.NOT_RUN, L.RELEASE_SENTENCE) != (NOT_RUN, RELEASE_SENTENCE):
            raise ValueError("this tool and the loader disagree on the two fixed texts")
        state, why = L.export(ROOT)   # the repository that holds this script, never the working directory; the suite it starts inherits the path
    except Exception as exc:  # noqa: BLE001 - a loader that cannot say is "could not judge"
        state, why = "broken", "%s: %s" % (type(exc).__name__, exc)
    if state == "broken":
        print("require_cases: cannot judge: the local vocabulary could not be judged: %s" % why, file=sys.stderr)
        return 2
    if out_file is not None:
        try:
            with open(out_file, encoding="utf-8") as fh:
                output = fh.read()
            rc = int(rc_given if rc_given is not None else 0)
        except (OSError, ValueError) as exc:
            print("require_cases: cannot read the captured output: %s" % exc, file=sys.stderr)
            return 2
    else:
        try:
            output, rc = execute(spec)
        except (OSError, subprocess.TimeoutExpired) as exc:
            print("require_cases: the command could not run: %s" % exc, file=sys.stderr)
            return 2
    lines, code = verdict(table, keys, output, rc, state, L.release())
    for ln in lines:
        print(ln)
    return code


SIGNAL_CHILD = r"""
import importlib.util, signal, sys
spec = importlib.util.spec_from_file_location("sdr_require_child", sys.argv[1])
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
signal.signal(signal.SIGHUP, signal.SIG_IGN if sys.argv[3] == "nohup" else signal.SIG_DFL)   # never what the caller left (nohup ignores it)
m.load = lambda path=None: {"sleeper": {"command": ["sh", "-c", 'sleep 300 & echo $! > "$1"; wait', "x", sys.argv[2]], "final": "^0 failed$",
                                        "prefix": "  ok   ", "cases": ["a"]}}
sys.exit(m.main(["sleeper"]))
"""


def signal_case(sig, nohup=False):
    """(ok, detail): a child runs this script's main() on a one-key table (load() replaced) whose command starts a `sleep` (in the suite's own
    session) and writes its pid; `sig` is sent to the child, never to the sleep; the child must exit 128 + sig and the sleep must be gone.
    With `nohup` the child starts with SIGHUP ignored: a SIGHUP first must change nothing (child and sleep alive a second later), then `sig`.
    Every pid this case started is killed by exact pid in the end, whatever happened."""
    import tempfile
    import time
    tmp = tempfile.mkdtemp(prefix="require-cases-signal-")
    pidfile = os.path.join(tmp, "sleep.pid")
    child = subprocess.Popen([sys.executable, "-B", "-c", SIGNAL_CHILD, os.path.abspath(__file__), pidfile, "nohup" if nohup else "-"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    pid = None
    try:
        deadline = time.time() + 30
        while time.time() < deadline and pid is None:
            try:
                with open(pidfile, encoding="utf-8") as fh:
                    text = fh.read().strip()
                pid = int(text) if text else None
            except (OSError, ValueError):
                pid = None
            time.sleep(0.05)
        if pid is None:
            return False, "the sleep never wrote its pid (child exit %s)" % child.poll()
        if nohup:
            child.send_signal(signal.SIGHUP)
            time.sleep(1.0)
            if child.poll() is not None or not _BOUNDED.alive(pid):
                return False, "an ignored SIGHUP ended the run: child exit %s, the sleep %s" % (child.poll(), "alive" if _BOUNDED.alive(pid) else "gone")
        child.send_signal(sig)
        try:
            rc = child.wait(timeout=60)
        except subprocess.TimeoutExpired:
            return False, "the child did not exit within 60 s of the signal"
        deadline = time.time() + 10
        while time.time() < deadline and _BOUNDED.alive(pid):
            time.sleep(0.05)
        left = _BOUNDED.alive(pid)
        return rc == 128 + sig and not left, "exit %s, the sleep (pid %d) %s" % (rc, pid, "still alive" if left else "gone")
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
        if pid is not None and _BOUNDED.alive(pid):
            os.kill(pid, signal.SIGKILL)
        for name in ("sleep.pid",):
            try:
                os.remove(os.path.join(tmp, name))
            except OSError:
                pass
        try:
            os.rmdir(tmp)
        except OSError:
            pass


def selftest():
    global TIMEOUT_S
    failed = 0

    def expect(name, cond):
        nonlocal failed
        print(("  ok   " if cond else "  FAIL ") + name)
        failed += 0 if cond else 1

    spec = {"command": ["true"], "final": r"^0 failed$", "prefix": "  ok   ", "cases": ["a case", "b case"]}
    good = "  ok   a case\n  ok   b case\n\n0 failed\n"
    expect("all cases present and a final 0 failed passes", judge("k", spec, good, 0)[:3] == (2, 2, 0))
    expect("a required case missing is counted", judge("k", spec, "  ok   a case\n\n0 failed\n", 0)[:3] == (1, 2, 0))
    expect("a missing final 0 failed line is a failure", judge("k", spec, "  ok   a case\n  ok   b case\n", 0)[2] == 1)
    expect("a non-zero exit is a failure", judge("k", spec, good, 1)[2] == 1)
    expect("a FAIL line is counted", judge("k", spec, good.replace("  ok   b case", "  FAIL b case"), 0)[2] >= 1)
    expect("empty output is a failure, not a pass", judge("k", spec, "", 0)[:3] == (0, 2, 1))
    # a case that needs a retired name: every state is an argument here, so no case depends on what the caller's environment holds
    spec3 = dict(spec, needsVocabulary=["b case"])
    mark = "  %s: b case\n" % NOT_RUN
    absent = "  ok   a case\n" + mark + "%s: 1 cases\n\n0 failed\n" % NOT_RUN
    expect("without the list a listed case that printed its NOT RUN line is counted as not run, and the key passes", judge("k", spec3, absent, 0, "absent") == (1, 2, 0, [], 1))
    expect("without the list a case that printed NOT RUN and is NOT listed is a missing case", judge("k", spec, absent, 0, "absent")[::2] == (1, 0, 0) and judge("k", spec, absent, 0, "absent")[3] == ["missing case: b case"])
    expect("without the list a listed case that printed nothing at all is a missing case", judge("k", spec3, "  ok   a case\n\n0 failed\n", 0, "absent")[3:] == (["missing case: b case"], 0))
    expect("with the list a NOT RUN line is a failure, never a count", judge("k", spec3, absent, 0, "present")[2:] == (1, ["missing case: b case", judge("k", spec3, absent, 0, "present")[3][1]], 0)
           and "while the local vocabulary is present" in judge("k", spec3, absent, 0, "present")[3][1])
    expect("with the list a listed case that ran is a present case like any other", judge("k", spec3, good, 0, "present") == (2, 2, 0, [], 0))
    expect("without the list in a release a not-run case is a failure with the sentence", judge("k", spec3, absent, 0, "absent", True)[2] == 1 and RELEASE_SENTENCE in judge("k", spec3, absent, 0, "absent", True)[3][-1])
    expect("a name under needsVocabulary that is not a required case is found", stray_needs(dict(spec, needsVocabulary=["c case"])) == ["c case"] and stray_needs(spec3) == [])
    try:
        strays = {k: stray_needs(v) for k, v in load().items() if stray_needs(v)}
        expect("in the table every name under needsVocabulary is a required case of its key", not strays)
    except (OSError, ValueError, KeyError):
        expect("the table can be read for its needsVocabulary lists", False)
    expect("a key's own timeout is its budget", budget({"timeout": 2400}) == 2400)
    expect("a timeout below the default, a string or a boolean is ignored", budget({"timeout": 5}) == TIMEOUT_S and budget({"timeout": "9999"}) == TIMEOUT_S and budget({"timeout": True}) == TIMEOUT_S)
    expect("no timeout is the default", budget({}) == TIMEOUT_S)
    kept, TIMEOUT_S = TIMEOUT_S, 1
    nap = [sys.executable, "-c", "import time; time.sleep(3); print('done')"]
    try:
        expect("a command that outlives the default budget but not its own runs to the end", execute({"command": nap, "timeout": 10}) == ("done\n", 0))
        try:
            execute({"command": nap})
            outlived = False
        except subprocess.TimeoutExpired:
            outlived = True
        expect("and one with no budget of its own is stopped at the default", outlived)
    finally:
        TIMEOUT_S = kept
    for sig, name in ((signal.SIGTERM, "SIGTERM"), (getattr(signal, "SIGHUP", None), "SIGHUP")):
        if sig is None or os.name != "posix":
            continue
        ok, why = signal_case(sig)
        expect("%s to this script while it runs a suite kills the suite's process group and exits %d" % (name, 128 + sig), ok)
        if not ok:
            print("       " + why)
    if os.name == "posix" and getattr(signal, "SIGHUP", None) is not None:
        ok, why = signal_case(signal.SIGTERM, nohup=True)
        expect("a SIGHUP ignored when the script started (nohup) stays ignored, and a SIGTERM still kills the suite's group and exits 143", ok)
        if not ok:
            print("       " + why)
    # several keys, one run: the table is an argument here, so no case depends on what the real table holds
    two = {"k1": dict(spec), "k2": dict(spec, cases=["b case"], timeout=1800), "other": dict(spec, command=["false"])}
    shared, why = shared_spec(two, ["k1", "k2"])
    lines, code = verdict(two, ["k1", "k2"], good, 0)
    expect("several keys with one command run it once and judge each",
           why is None and shared == {"command": ["true"], "timeout": 1800} and code == 0
           and lines == [summary("k1", 2, 2, 0, 0), summary("k2", 1, 1, 0, 0)]
           and verdict(two, ["k1", "k2"], "  ok   a case\n\n0 failed\n", 0)[1] == 1)
    refused, why = shared_spec(two, ["k1", "other"])
    expect("keys with different commands are refused", refused is None and "different commands" in (why or "")
           and shared_spec(two, ["k1", "k3"])[0] is None and "unknown key" in shared_spec(two, ["k1", "k3"])[1])
    red = good.replace("  ok   b case", "  FAIL b case")
    lines, code = verdict(two, ["k1"], red, 0)
    expect("a FAIL line of the output is printed before the summary",
           code == 1 and "  FAIL b case" in lines and lines.index("  FAIL b case") < len(lines) - 1
           and verdict(two, ["k1"], "".join("  FAIL f%d\n" % i for i in range(MAX_ECHO + 3)) + good, 0)[0][MAX_ECHO:MAX_ECHO + 1] == ["... and 3 more FAIL lines"])
    expect("with FAIL lines echoed the summary is still the last line, unchanged",
           lines[-1] == summary("k1", *[judge("k1", spec, red, 0)[i] for i in (0, 1, 2, 4)])
           == "require_cases: k1: 1 of 2 required cases present, 1 failed"
           and verdict(two, ["k1"], good, 0)[0][-1] == "require_cases: k1: 2 of 2 required cases present, 0 failed")
    try:
        table = load()
        expect("no required-cases key runs require_cases.py", bool(table) and not [k for k, v in table.items()
               if any("require_cases" in str(part) for part in v["command"])])
        expect("the PowerShell key, which runs the whole installer suite again, has its own larger budget", budget(table["installers-powershell"]) >= 1800)
        expect("the table has the seven keys", set(table) >= {"check-pipeline", "plan-pipeline", "status-block", "write-agents", "check-roadmap", "conversion-guards", "installers"})
    except (OSError, ValueError):
        expect("the table can be read", False)
    print("\n%d failed" % failed)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
