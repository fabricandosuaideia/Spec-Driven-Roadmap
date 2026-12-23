#!/usr/bin/env python3
# Layer: maintainer
"""check-kernel: the tests of `scripts/sdrlib.py`, run on real git in repositories it builds and on real processes.

Maintainer tool. Not copied by the installers. Every case builds its own repository or process (a directory is never
reused). A case registers verdicts (`verdict`) and planted defects (`mutant`): a mutant is a private copy of the library
with one edit, and it is KILLED only when the named check fails on it, not when something else crashes.

The skip guard: the number of cases defined is the constant CASES_DEFINED below, compared with an `ast` count of this
file's `case_*` functions; the number executed is counted where each verdict is recorded. A case that registers and
records nothing, or raises, is exit 1, and so is a stray `.pyc` left in the tree.

    python3 scripts/check-kernel.py             every case
    python3 scripts/check-kernel.py --quick     only the cheap cases (what the pre-commit hook runs)
    python3 scripts/check-kernel.py --only S    only the cases whose name contains S (a partial run)
    python3 scripts/check-kernel.py --selftest  the harness's own planted defects (a defined case that is not executed, a
                                                case that swallows an exception, a mutant killed by a traceback, the skip
                                                guard with a deleted case, a stray .pyc): the line `cases defined N,
                                                executed N, mutants killed M of M` counts those scenarios

Exit codes: 0 every case held and every mutant was killed, 1 a case failed or a mutant survived, 2 could not run.
The last line is exactly `check-kernel: cases defined N, executed N, mutants killed M of M` (`partial run: ` after the
colon for `--only` and `--quick`).
"""

# --- sdrlib bootstrap: byte-identical in every script that imports it, compared by check-consistency.py ---
import os as _os, sys as _sys
_sys.dont_write_bytecode = True
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
try:
    import sdrlib
except Exception as _exc:
    _sys.stderr.write("cannot import sdrlib: %s\n" % _exc)
    _sys.exit(2)
# --- end bootstrap ---

import argparse
import ast
import contextlib
import glob
import importlib.util
import io
import json
import os
import random
import re
import shutil
import signal
import stat as stat_mod
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
NAME = "check-kernel"
CASES_DEFINED = 122         # the skip guard's constant: compared with the ast count of the case_* functions below
PY = sys.executable
# A case that asks "did the call return BEFORE the thing it must not wait for ended?" (a killed group's sleeper, a held lock) compares the wall it took with the length
# of that thing, never with a few seconds of its own: the machine is the owner's daily one and is never quiet (the maintainer's rule for time limits: they come from measured walls, never from a quiet machine; one such case took 5.5 s against
# a 5 s limit at load 50-70). The limit is RETURN_FRACTION of the length the call must not wait for (the correct code returns in a small part of it; the exact ratio is not measured), so a
# call that waits for the whole thing still fails and one that is merely slow does not.
RETURN_FRACTION = 0.8
GIT_IDENT = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
             "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
os.environ.update({k: v for k, v in GIT_IDENT.items() if k not in os.environ})


# ---------------------------------------------------------------------------
# The recorder: where each verdict is counted. A case that records no verdict was not executed.
# ---------------------------------------------------------------------------


class Recorder(object):
    def __init__(self):
        self.verdicts = 0
        self.failures = []
        self.mutants = 0
        self.killed = 0
        self.survivors = []
        self.per_case = {}
        self.current = None
        self.out = sys.stdout
        self.not_run = []    # the cases that could not judge for lack of the local list of retired names: counted apart, no verdict of theirs

    def skip(self, name):
        """The case `name` did not run for lack of the local list: one line, counted apart (it is not executed, and it is no failure)."""
        self.not_run.append(name)
        self.out.write("  NOT RUN (no local vocabulary): %s\n" % name)

    def _count(self):
        self.verdicts += 1
        if self.current is not None:
            self.per_case[self.current] = self.per_case.get(self.current, 0) + 1

    def verdict(self, name, ok, detail=""):
        self._count()
        self.out.write("  %s %s\n" % ("ok  " if ok else "FAIL", name))
        if not ok:
            self.failures.append("%s: %s" % (self.current, name))
            if detail:
                self.out.write("       %s\n" % str(detail)[:400])
        return ok

    def mutant(self, name, killed, detail=""):
        self._count()
        self.mutants += 1
        if killed:
            self.killed += 1
        else:
            self.survivors.append("%s: %s" % (self.current, name))
            self.failures.append("%s: mutant survived: %s" % (self.current, name))
        self.out.write("  %s mutant %s\n" % ("killed  " if killed else "SURVIVED", name))
        if not killed and detail:
            self.out.write("       %s\n" % str(detail)[:400])
        return killed


RUN = Recorder()


def verdict(name, ok, detail=""):
    return RUN.verdict(name, ok, detail)


def mutant(name, killed, detail=""):
    return RUN.mutant(name, killed, detail)


@contextlib.contextmanager
def scratch_recorder():
    """Verdicts recorded inside are kept apart and are not counted: used to prove a case FAILS when its mutation is
    neutralised."""
    global RUN
    outer = RUN
    inner = Recorder()
    inner.out = open(os.devnull, "w")
    inner.current = outer.current
    RUN = inner
    try:
        yield inner
    finally:
        RUN = outer
        inner.out.close()


class Tmp(object):
    root = None

    @classmethod
    def new(cls, tag):
        base = os.path.join(cls.root, re.sub(r"[^\w.-]+", "-", tag)[:40] + "-%d" % len(os.listdir(cls.root)))
        if os.path.exists(base):
            raise RuntimeError("a directory is never reused: %s" % base)
        os.makedirs(base)
        return base


# ---------------------------------------------------------------------------
# The library under test, and its planted copies
# ---------------------------------------------------------------------------


def load_lib(directory):
    """sdrlib.py of `directory` loaded as a private module (a planted copy never touches the real one)."""
    spec = importlib.util.spec_from_file_location("sdrlib_copy_%d" % random.getrandbits(32), os.path.join(directory, "sdrlib.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def mutated_scripts(edits, tag):
    """A copy of scripts/ with source edits [(file, old, new)]. An edit whose old text is not found exactly once makes
    the planted defect bookkeeping, and raises."""
    dst = os.path.join(Tmp.new("mut-" + tag), "scripts")
    shutil.copytree(HERE, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".scratch"))
    for fname, old, new in edits:
        path = os.path.join(dst, fname)
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        if text.count(old) != 1:
            raise RuntimeError("planted defect %s: %r occurs %d times in %s" % (tag, old[:60], text.count(old), fname))
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text.replace(old, new))
    return dst


def fresh_lib():
    """A private copy of the library (with its siblings beside it): a planted defect patches this copy, never the real module."""
    return load_lib(mutated_scripts([], "fresh"))


def lib_with(edits, tag):
    """A private copy of sdrlib.py with source edits [(old, new)] (each must occur exactly once), loaded as a module."""
    return load_lib(mutated_scripts([("sdrlib.py", o, n) for o, n in edits], tag))


def judge(lib, checks, *args):
    """{name: True | False | None}: each check is (name, fn(lib, *args)); None means it crashed (never a kill); the
    library's own SdrExit/Refusal/Cannot is a False."""
    out = {}
    for name, fn in checks:
        try:
            out[name] = bool(fn(lib, *args))
        except Exception as exc:  # noqa: a crashing check is reported, never counted as a pass or a kill
            # the library's own refusal (SdrExit, Refusal, Cannot) is a judgment; any other exception is a crash
            out[name] = False if type(exc).__name__ in ("SdrExit", "Refusal", "Cannot") else None
            DETAIL[name] = "%s: %s" % (type(exc).__name__, exc)
    return out


DETAIL = {}


def run_checks(checks, plants, *args, real=None):
    """Every check on the real library (or on `real`, a private copy of it, for a check that writes beside the module) is a verdict; every plant [(title, [(old, new)], check name)] is a mutant,
    killed only when the named check returns False on the planted copy."""
    names = [n for n, _f in checks]
    for _t, _e, want in plants:
        if want not in names:
            raise RuntimeError("a plant names the check %r, which does not exist" % want)
    for name, ok in judge(real or sdrlib, checks, *args).items():
        verdict(name, ok is True, DETAIL.get(name, ""))
    for title, edits, want in plants:
        got = judge(lib_with(edits, "p"), checks, *args)
        mutant("planted: %s is killed by `%s`" % (title, want), got.get(want) is False, "%s %s" % (got.get(want), DETAIL.get(want, "")))


# ---------------------------------------------------------------------------
# Small tools the cases share
# ---------------------------------------------------------------------------


def _g(root, *args):
    r = sdrlib.git(root, *args)
    if r.rc != 0:
        raise RuntimeError("git %s failed: %s" % (" ".join(args), r.err))
    return r.text


def _w(root, rel, content):
    full = os.path.join(root, rel)
    os.makedirs(os.path.dirname(full) or root, exist_ok=True)
    with open(full, "wb") as fh:
        fh.write(content.encode("utf-8") if isinstance(content, str) else content)


def _commit(root, msg):
    _g(root, "add", "-A")
    _g(root, "commit", "-q", "--allow-empty", "-m", msg)


def new_repo(tag, files=None):
    """A repository on `main` with one commit holding `files` {path: content}; never reused."""
    root = os.path.join(Tmp.new("repo-" + tag), "repo")
    os.makedirs(root)
    _g(root, "init", "-q", "-b", "main")
    _g(root, "config", "user.email", "t@example.com")
    _g(root, "config", "user.name", "T")
    _g(root, "config", "core.autocrlf", "false")
    _g(root, "config", "commit.gpgsign", "false")
    for p, c in (files or {"README.md": "readme\n"}).items():
        _w(root, p, c)
    _commit(root, "base")
    return root


def alive(pid):
    """True when the process exists and is not a zombie."""
    try:
        with open("/proc/%d/stat" % pid) as fh:
            return fh.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return False


def bytecode_files(root):
    """{path: mtime_ns} of the .pyc files and __pycache__ directories under root/scripts."""
    found = {}
    for base, dirs, files in os.walk(os.path.join(root, "scripts")):
        for d in dirs:
            if d == "__pycache__":
                found[os.path.join(base, d)] = os.stat(os.path.join(base, d)).st_mtime_ns
        for f in files:
            if f.endswith(".pyc"):
                found[os.path.join(base, f)] = os.stat(os.path.join(base, f)).st_mtime_ns
    return found


def stray_bytecode(root, before=None):
    """The bytecode this run left under root/scripts: every .pyc or __pycache__ that is new or was rewritten since the
    snapshot `before` (bytecode a command of someone else left earlier is not this run's doing)."""
    now = bytecode_files(root)
    before = before or {}
    # A __pycache__ directory's own mtime moves whenever anything inside it is created or replaced, which the .pyc entries
    # already say: a directory is this run's only when it is new. A .pyc is this run's when it is new or was rewritten.
    return sorted(p for p, m in now.items() if p not in before or (before[p] != m and not os.path.isdir(p)))


CASE_FNS = {}


def case(quick=False):
    """Register a case_* function under its name (without the prefix); `quick` marks the cheap ones."""
    def deco(fn):
        CASE_FNS[fn.__name__[len("case_"):]] = (fn, quick)
        return fn
    return deco


# ---------------------------------------------------------------------------
# K-2. Exit codes, output, the return-code reader, `run`
# ---------------------------------------------------------------------------

CHILD_HEAD = ("import sys, os, signal, time, json, importlib.util\n"
              "sys.dont_write_bytecode = True\n"
              "sys.path.insert(0, %r)\n"
              "import sdrlib as L\n")


def child_head(libdir=None):
    return CHILD_HEAD % (libdir or HERE)


def write_script(directory, name, body, libdir=None):
    path = os.path.join(directory, name)
    with open(path, "w") as fh:
        fh.write(child_head(libdir) + body)
    return path


RC_COMMAND_CHECKS = (
    ("0 passes", lambda L: L.read_rc(0).code == 0),
    ("1 is an ordinary failure, exit 1", lambda L: L.read_rc(1).code == 1),
    ("137 is exit 2 `infrastructure: killed`, never a red", lambda L: (L.read_rc(137).code, L.read_rc(137).reason) == (2, "infrastructure: killed")),
    ("-9 is exit 2 `infrastructure: killed`", lambda L: (L.read_rc(-9).code, L.read_rc(-9).reason) == (2, "infrastructure: killed")),
    ("killed_as=red reads 137 and -9 as 1", lambda L: L.read_rc(137, killed_as="red").code == 1 and L.read_rc(-9, killed_as="red").code == 1),
    ("an exit 2 or 255 of a command is an ordinary failure, 1", lambda L: L.read_rc(2).code == 1 and L.read_rc(255).code == 1),
    ("every signal's death is exit 2 `infrastructure: killed`: SIGTERM -15 and 143, SIGSEGV -11 and 139, SIGABRT -6, SIGINT 130 (K-A2-RF4)",
     lambda L: all((L.read_rc(c).code, L.read_rc(c).reason) == (2, "infrastructure: killed") for c in (-15, 143, -11, 139, -6, 134, 130, 129, 192, -1, -64))),
    ("124 (timeout(1)) is infrastructure (K-A2-RF4)", lambda L: (L.read_rc(124).code, L.read_rc(124).reason) == (2, "infrastructure: killed")),
    ("killed_as=red reads SIGTERM, 143 and 124 as 1 (a memory cap shows as 137 OR -15) (K-A2-RF4)", lambda L: all(L.read_rc(c, killed_as="red").code == 1 for c in (-15, 143, 124, 137, -9))),
    ("ordinary codes stay ordinary: 1, 2, 3, 99, 127, 128, 193, 255 are exit 1", lambda L: all(L.read_rc(c).code == 1 for c in (1, 2, 3, 99, 127, 128, 193, 255))),
    ("returncode_of: an exit code and a signal number", lambda L: L.returncode_of(3 << 8) == 3 and L.returncode_of(9) == -9 and L.returncode_of(0) == 0),
)
RC_COMMAND_PLANTS = (
    ("only SIGKILL is infrastructure (K-A2-RF4)", [("    return isinstance(rc, int) and not isinstance(rc, bool) and (rc < 0 or 129 <= rc <= 192 or rc == 124)", "    return rc in (137, -9)")],
     "every signal's death is exit 2 `infrastructure: killed`: SIGTERM -15 and 143, SIGSEGV -11 and 139, SIGABRT -6, SIGINT 130 (K-A2-RF4)"),
    ("124 is an ordinary failure (K-A2-RF4)", [(" or 129 <= rc <= 192 or rc == 124)", " or 129 <= rc <= 192)")], "124 (timeout(1)) is infrastructure (K-A2-RF4)"),
    ("a signal in the 129..192 range is an ordinary failure (K-A2-RF4)", [(" or 129 <= rc <= 192 or rc == 124)", " or rc == 124)")],
     "every signal's death is exit 2 `infrastructure: killed`: SIGTERM -15 and 143, SIGSEGV -11 and 139, SIGABRT -6, SIGINT 130 (K-A2-RF4)"),
    ("a killed command reads as an ordinary failure (K-PD-7)", [("        if is_infrastructure_rc(rc):\n            if killed_as", "        if False:\n            if killed_as")],
     "137 is exit 2 `infrastructure: killed`, never a red"),
    ("killed_as=red is ignored", [('            if killed_as == "red":', "            if False:")], "killed_as=red reads 137 and -9 as 1"),
    ("a signal is read as the signal number's exit code", [("    if os.WIFSIGNALED(status):\n        return -os.WTERMSIG(status)", "    if os.WIFSIGNALED(status):\n        return os.WTERMSIG(status)")],
     "returncode_of: an exit code and a signal number"),
)


@case(quick=True)
def case_rc_command_table():
    run_checks(RC_COMMAND_CHECKS, RC_COMMAND_PLANTS)


def _read(L, rc, ok=None):
    r = L.read_rc(rc, "script", ok)
    return r.code, r.reason


RC_SCRIPT_CHECKS = (
    ("0 stands", lambda L: _read(L, 0)[0] == 0),
    ("1 stands only with the summary line last", lambda L: _read(L, 1, True)[0] == 1),
    ("1 without the summary line is exit 2 with its reason", lambda L: _read(L, 1, False) == (2, "exit 1 without the script's summary line last") and _read(L, 1)[0] == 2),
    ("2 stays 2", lambda L: _read(L, 2)[0] == 2),
    ("3 is read as 2: there is no partial code", lambda L: _read(L, 3)[0] == 2),
    ("137 and -9 are 2", lambda L: _read(L, 137)[0] == 2 and _read(L, -9)[0] == 2),
    ("SIGTERM (-15, 143) and the other signals are 2 `infrastructure: killed` (K-A2-RF4)", lambda L: all(_read(L, c) == (2, "infrastructure: killed") for c in (-15, 143, -11, 139, 124))),
    ("any other code is 2", lambda L: _read(L, 255)[0] == 2 and _read(L, 4)[0] == 2),
)
RC_SCRIPT_PLANTS = (
    ("a script's SIGTERM carries no infrastructure reason (K-A2-RF4)", [("    if is_infrastructure_rc(rc):\n        return Reading(EXIT_CANNOT, \"infrastructure: killed\")\n    if rc == EXIT_CANNOT", "    if killed_by_sigkill(rc):\n        return Reading(EXIT_CANNOT, \"infrastructure: killed\")\n    if rc == EXIT_CANNOT")],
     "SIGTERM (-15, 143) and the other signals are 2 `infrastructure: killed` (K-A2-RF4)"),
    ("an exit 1 without the summary line stands (K-PD-8)", [("        if summary_ok:\n            return Reading(EXIT_REFUSED)", "        if True:\n            return Reading(EXIT_REFUSED)")],
     "1 without the summary line is exit 2 with its reason"),
    ("an exit 3 stands", [("    if rc == EXIT_CANNOT:\n        return Reading(EXIT_CANNOT)\n", "    if rc in (EXIT_CANNOT, 3):\n        return Reading(rc)\n")],
     "3 is read as 2: there is no partial code"),
    ("a kill of a script is read as 1", [("    if is_infrastructure_rc(rc):\n        return Reading(EXIT_CANNOT, \"infrastructure: killed\")\n    if rc == EXIT_CANNOT", "    if is_infrastructure_rc(rc):\n        return Reading(EXIT_REFUSED)\n    if rc == EXIT_CANNOT")],
     "137 and -9 are 2"),
)


@case(quick=True)
def case_rc_script_table():
    run_checks(RC_SCRIPT_CHECKS, RC_SCRIPT_PLANTS)


def _script_result(L, body, **kw):
    d = Tmp.new("run")
    return L.run(write_script(d, "x.py", body, os.path.dirname(L.__file__)), name="x", cwd=d, **kw)


RUN_SUMMARY_CHECKS = (
    ("a refusal with its summary line last stands as 1", lambda L: _script_result(L, "print('x: refused'); sys.exit(1)\n").code == 1),
    ("an exit 1 with no summary line (a traceback outside main) is read as 2", lambda L: _script_result(L, "raise SystemExit(1)\n").code == 2),
    ("a summary line that is not the last one does not count", lambda L: _script_result(L, "print('x: refused'); print('afterwards'); sys.exit(1)\n").code == 2),
    ("the summary line on stderr counts (--json)", lambda L: _script_result(L, "sys.stderr.write('x: refused\\n'); print('{}'); sys.exit(1)\n").code == 1),
    ("a script that prints its summary and then dies with an uncaught exception is 2, never a refusal (K-A2-RF5)",
     lambda L: (lambda r: r.code == 2 and "traceback" in r.reason and r.rc == 1)(_script_result(L, "print('x: progress'); raise ValueError('boom')\n"))),
    ("a refusal that wrote diagnostics (no traceback) to stderr still stands as 1", lambda L: _script_result(L, "sys.stderr.write('detail\\n'); print('x: refused'); sys.exit(1)\n").code == 1),
    ("a script that passes is 0", lambda L: _script_result(L, "print('x: ok')\n").code == 0),
    ("a timeout kills the group and reads as 2", lambda L: (lambda r: r.code == 2 and r.timed_out)(_script_result(L, "time.sleep(30)\n", timeout=0.5))),
)
RUN_SUMMARY_PLANTS = (
    ("a traceback after the summary is not looked for (K-A2-RF5)", [("    crashed_after = rc == EXIT_REFUSED and res.summary and not on_err and TRACEBACK in err", "    crashed_after = False")],
     "a script that prints its summary and then dies with an uncaught exception is 2, never a refusal (K-A2-RF5)"),
    ("an exit 1 stands whatever the last line says", [("    res.summary = res.last_line.startswith(prefix) or on_err", "    res.summary = True\n    crashed_after = False")],
     "an exit 1 with no summary line (a traceback outside main) is read as 2"),
)


@case(quick=True)
def case_run_summary_rule():
    run_checks(RUN_SUMMARY_CHECKS, RUN_SUMMARY_PLANTS)


def _group_survivor(L):
    """Run a shell that starts a background child with a short timeout; True when that child outlived the timeout."""
    d = Tmp.new("group")
    pidfile = os.path.join(d, "pid")
    res = L.run_command("sleep 12 >/dev/null 2>&1 & echo $! > %s; wait" % pidfile, timeout=1.5)
    pid = int(open(pidfile).read().strip())
    time.sleep(0.2)
    survived = alive(pid)
    if survived:
        os.kill(pid, signal.SIGKILL)
    return res.timed_out and res.code == 2 and not survived


def _setsid_escape(L):
    """A descendant that called setsid escaped the group kill and holds the pipes: the call must still be time-bounded."""
    t0 = time.monotonic()
    res = L.run_command("setsid sleep 30 & sleep 90", timeout=1, killed_as="infrastructure")
    return res.timed_out and res.code == 2 and time.monotonic() - t0 < 30 * RETURN_FRACTION


RUN_COMMAND_CHECKS = (
    ("after the timeout no process of the group survives", lambda L: _group_survivor(L)),
    ("a timeout is exit 2 even under killedAs=red (K-A2-RF11)", lambda L: (lambda r: r.timed_out and r.code == 2 and "timeout" in r.reason)(L.run_command("sleep 20", timeout=0.5, killed_as="red"))),
    ("a descendant that called setsid does not make run_command wait for it (K-A2-RF3)", lambda L: _setsid_escape(L)),
)
RUN_COMMAND_PLANTS = (
    ("a timeout is read through read_rc, so killedAs=red turns it into a red (K-A2-RF11)", [('    if timed_out:\n        res.code, res.reason = EXIT_CANNOT, "timeout after %ss" % timeout\n    else:\n        rd = read_rc(rc, "command"', '    if False:\n        pass\n    else:\n        rd = read_rc(rc, "command"')],
     "a timeout is exit 2 even under killedAs=red (K-A2-RF11)"),
    ("the wait after the group kill has no bound (K-A2-RF3)", [("            out, err = proc.communicate(timeout=KILL_GRACE_S)", "            out, err = proc.communicate()")],
     "a descendant that called setsid does not make run_command wait for it (K-A2-RF3)"),
    ("on timeout only the shell is killed, not its group (K-PD-9)",
     [("            os.killpg(proc.pid, signal.SIGKILL)  # a kill -9 of the parent alone would leave its children", "            proc.kill()")],
     "after the timeout no process of the group survives"),
)


@case(quick=True)
def case_run_command_timeout_kills_the_group():
    run_checks(RUN_COMMAND_CHECKS, RUN_COMMAND_PLANTS)


def _abandoned_result(L):
    return L.run_command("echo before-the-timeout; echo err-before >&2; setsid sleep 6 & sleep 60", timeout=1.0)


_ABANDONED = {}


def _abandoned_checks(L):
    if L.__name__ not in _ABANDONED:  # one real run per library copy: the run waits out a grace period
        r = _abandoned_result(L)
        _ABANDONED[L.__name__] = {"out": r.timed_out and "before-the-timeout" in r.out and "err-before" in r.err,
                             "report": r.abandoned is True and "left running" in r.reason and r.code == 2}
    return _ABANDONED[L.__name__]


ABANDON_CHECKS = (
    ("the output captured before the timeout is kept when a descendant outside the group holds the pipes (K-B0d)",
     lambda L: _abandoned_checks(L)["out"]),
    ("the result says a descendant was left running, in a field and in the reason (K-B0d)",
     lambda L: _abandoned_checks(L)["report"]),
    ("an ordinary timeout (the group dies, nothing is left) is not reported as abandoned (K-B0d)",
     lambda L: (lambda r: r.timed_out and r.abandoned is False and "left running" not in r.reason)(L.run_command("sleep 20", timeout=0.5))),
)
ABANDON_PLANTS = (
    ("the captured output is dropped on abandon (K-B0d)", [("            out, err = late.output, late.stderr\n", '            out, err = b"", b""\n')],
     "the output captured before the timeout is kept when a descendant outside the group holds the pipes (K-B0d)"),
    ("the abandon is not reported (K-B0d)", [("            abandoned = True\n", "            abandoned = False\n")],
     "the result says a descendant was left running, in a field and in the reason (K-B0d)"),
)


@case()
def case_run_command_abandoned_descendant_keeps_the_output_and_is_reported():
    run_checks(ABANDON_CHECKS, ABANDON_PLANTS)


def _guarded(L, fn):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = L.guard("x", fn)
    return rc, out.getvalue().strip().splitlines(), err.getvalue()


def _boom():
    raise ValueError("boom")


def _interrupt():
    raise KeyboardInterrupt()


GUARD_CRASH_CHECKS = (
    ("an uncaught exception is exit 2, never 1", lambda L: _guarded(L, _boom)[0] == 2),
    ("its summary line says crashed and names the exception", lambda L: _guarded(L, _boom)[1][-1] == "x: crashed: ValueError: boom"),
    ("the traceback goes to stderr", lambda L: "Traceback" in _guarded(L, _boom)[2]),
    ("a returned code passes through", lambda L: _guarded(L, lambda: 1)[0] == 1 and _guarded(L, lambda: 0)[0] == 0),
)
GUARD_CRASH_PLANTS = (
    ("an uncaught exception is exit 1 (K-PD-10)", [('        summary(name, "crashed: %s: %s" % (type(exc).__name__, exc))\n        return EXIT_CANNOT', '        summary(name, "crashed: %s: %s" % (type(exc).__name__, exc))\n        return EXIT_REFUSED')],
     "an uncaught exception is exit 2, never 1"),
)


@case(quick=True)
def case_guard_crash_is_exit_2_never_a_traceback_exit_1():
    run_checks(GUARD_CRASH_CHECKS, GUARD_CRASH_PLANTS)


GUARD_SIGINT_CHECKS = (
    ("a KeyboardInterrupt is 130 and the summary says interrupted", lambda L: (lambda r: r[0] == 130 and r[1][-1] == "x: interrupted")(_guarded(L, _interrupt))),
    ("an SdrExit prints its message and state and returns its code", lambda L: (lambda r: r[0] == 2 and r[1][-1] == "x: lock-timeout: late")(
        _guarded(L, lambda: (_ for _ in ()).throw(L.SdrExit(2, "late", "lock-timeout"))))),
)
GUARD_SIGINT_PLANTS = (
    ("an interrupt is a crash, exit 2", [("        summary(name, \"interrupted\")\n        return EXIT_SIGINT", "        summary(name, \"interrupted\")\n        return EXIT_CANNOT")],
     "a KeyboardInterrupt is 130 and the summary says interrupted"),
)


@case(quick=True)
def case_guard_sigint_is_130():
    run_checks(GUARD_SIGINT_CHECKS, GUARD_SIGINT_PLANTS)


def _with_today(value):
    def go(L):
        old = os.environ.get("SDR_TODAY")
        if value is None:
            os.environ.pop("SDR_TODAY", None)
        else:
            os.environ["SDR_TODAY"] = value
        try:
            return L.today()
        finally:
            if old is None:
                os.environ.pop("SDR_TODAY", None)
            else:
                os.environ["SDR_TODAY"] = old
    return go


def _raises_exit_2(fn, L):
    try:
        fn(L)
    except L.SdrExit as exc:
        return exc.code == 2
    except Exception:  # noqa: anything but the library's own exit 2 is not exit 2
        return False
    return False


TODAY_CHECKS = (
    ("SDR_TODAY fixes the label", lambda L: _with_today("2030-01-02")(L) == "2030-01-02"),
    ("a malformed SDR_TODAY is exit 2", lambda L: _raises_exit_2(_with_today("tomorrow"), L)),
    ("without it the label is a YYYY-MM-DD day", lambda L: re.fullmatch(r"\d{4}-\d{2}-\d{2}", _with_today(None)(L)) is not None),
    ("mono() is the monotonic clock", lambda L: 0 <= L.mono() <= L.mono()),
)
TODAY_PLANTS = (
    ("a malformed SDR_TODAY is accepted", [('        if not re.fullmatch(r"\\d{4}-\\d{2}-\\d{2}", v):', "        if False:")], "a malformed SDR_TODAY is exit 2"),
)


@case(quick=True)
def case_today_env_label():
    run_checks(TODAY_CHECKS, TODAY_PLANTS)


CANNOT_CHECKS = (
    ("Cannot is code 2, state doubtful, with its reason", lambda L: (L.Cannot("why").code, L.Cannot("why").state, L.Cannot("why").message) == (2, "doubtful", "why")),
    ("Refusal is code 1 and carries an optional state", lambda L: (L.Refusal("no").code, L.Refusal("no").state, L.Refusal("no", "s").state) == (1, None, "s")),
    ("guard prints the state of a Cannot before its reason", lambda L: _guarded(L, lambda: (_ for _ in ()).throw(L.Cannot("why")))[1][-1] == "x: doubtful: why"),
)
CANNOT_PLANTS = (
    ("a Cannot carries no state", [('SdrExit.__init__(self, EXIT_CANNOT, message, "doubtful")', "SdrExit.__init__(self, EXIT_CANNOT, message)")],
     "Cannot is code 2, state doubtful, with its reason"),
)


@case(quick=True)
def case_cannot_has_state_doubtful_and_the_reason():
    run_checks(CANNOT_CHECKS, CANNOT_PLANTS)


def carries_block(text):
    """True when `text` starts its imports with sdrlib's bootstrap block, byte for byte."""
    at = text.find(sdrlib.BOOTSTRAP_BLOCK)
    first = re.search(r"^(?:import|from) ", text, re.M)
    return at >= 0 and first is not None and first.start() == at + sdrlib.BOOTSTRAP_BLOCK.index("import os as _os")


@case(quick=True)
def case_bootstrap_block_is_in_this_file():
    with open(os.path.abspath(__file__), encoding="utf-8") as fh:
        own = fh.read()
    verdict("this file carries the bootstrap block byte-identically, before its first other import", carries_block(own))
    mutant("a block that differs by one byte is not the block", not carries_block(own.replace("_sys.dont_write_bytecode = True", "_sys.dont_write_bytecode = False", 1)))
    mutant("an import before the block is not the block", not carries_block(own.replace("# --- sdrlib bootstrap", "import json\n# --- sdrlib bootstrap", 1)))


# ---------------------------------------------------------------------------
# K-3. The git wrapper, main-only config, the hardware key reader, the small git functions
# ---------------------------------------------------------------------------


def pipeline(**kw):
    return {"docs/process/pipeline.json": json.dumps(kw)}


def _tag_world():
    root = new_repo("tag", pipeline(mainBranch="main", delegation="narrow"))
    main_sha = _g(root, "rev-parse", "refs/heads/main")
    _g(root, "checkout", "-q", "-b", "widen")
    _w(root, "docs/process/pipeline.json", json.dumps({"mainBranch": "main", "delegation": "WIDENED"}))
    _commit(root, "widened")
    _g(root, "tag", "main", _g(root, "rev-parse", "HEAD"))
    _g(root, "checkout", "-q", "main")
    return root, main_sha


TAG_CHECKS = (
    ("the wrapper resolves refs/heads/main, never the tag called main", lambda L, w: L.resolve(w[0], L.main_ref(w[0])) == w[1]),
    ("the configuration is read from the branch's commit, not the tag's", lambda L, w: L.config(w[0]).get("delegation") == "narrow"),
)
TAG_PLANTS = (
    ("the main ref is the bare name, so a tag named main wins", [('    return "refs/heads/" + main_branch(root)', "    return main_branch(root)")],
     "the configuration is read from the branch's commit, not the tag's"),
)


@case(quick=True)
def case_git_tag_named_main():
    w = _tag_world()
    verdict("the fixture is live: a tag named main shadows the bare name",
            sdrlib.git(w[0], "show", "main:docs/process/pipeline.json").text.find("WIDENED") >= 0)
    run_checks(TAG_CHECKS, TAG_PLANTS, w)


def _replace_world():
    root = new_repo("replace", pipeline(mainBranch="main", delegation="narrow"))
    blob = _g(root, "rev-parse", "refs/heads/main:docs/process/pipeline.json")
    fake = sdrlib.git(root, "hash-object", "-w", "--stdin", input=json.dumps({"delegation": "REPLACED"})).text
    return root, blob, fake, _g(root, "rev-parse", "refs/heads/main")


def _after_replace(fn):
    def go(L, w):
        root, blob, fake, _main = w
        _g(root, "replace", blob, fake)
        try:
            return fn(L, root, blob)
        finally:
            _g(root, "replace", "-d", blob)
    return go


def _graft_raises(L, w):
    graft = os.path.join(L.git_dir(w[0]), "info", "grafts")
    os.makedirs(os.path.dirname(graft), exist_ok=True)
    with open(graft, "w") as fh:
        fh.write("%s\n" % w[3])
    try:
        try:
            L.require_plain_history(w[0])
        except L.SdrExit as exc:
            return exc.code == 2 and "history is rewritten" in exc.message
        return False
    finally:
        os.remove(graft)


REPLACE_CHECKS = (
    ("without a replace object the history is plain", lambda L, w: not L.history_rewritten(w[0])),
    ("a replace object does not change what the wrapper reads", _after_replace(lambda L, root, blob: L.config(root).get("delegation") == "narrow")),
    ("the wrapper reads the real blob with --no-replace-objects", _after_replace(lambda L, root, blob: L.git(root, "cat-file", "-p", blob).text.find("narrow") >= 0)),
    ("a replace object is `repository history is rewritten`, exit 2", _after_replace(lambda L, root, blob: L.history_rewritten(root))),
    ("a graft file is `repository history is rewritten` too", _graft_raises),
)
REPLACE_PLANTS = (
    ("the wrapper honours refs/replace/ (K-PD-11)", [('    cmd = [git_bin(), "--no-replace-objects", "-C", root]', "    cmd = [git_bin(), \"-C\", root]"),
                                                     ('    env["GIT_NO_REPLACE_OBJECTS"] = "1"', "    pass")],
     "a replace object does not change what the wrapper reads"),
    ("history_rewritten ignores a replace object", [('    r = git(root, "for-each-ref", "--format=%(refname)", "refs/replace/")\n    return bool(r.out.strip())', "    return False")],
     "a replace object is `repository history is rewritten`, exit 2"),
    ("history_rewritten ignores a graft file", [('    if os.path.exists(os.path.join(gd, "info", "grafts")):', "    if False:")],
     "a graft file is `repository history is rewritten` too"),
)


@case(quick=True)
def case_git_replace_and_graft_refused():
    w = _replace_world()
    _g(w[0], "replace", w[1], w[2])
    plain = subprocess.run(["git", "-C", w[0], "cat-file", "-p", "refs/heads/main:docs/process/pipeline.json"], capture_output=True, text=True).stdout
    verdict("the fixture is live: a plain git call reads the replaced blob", "REPLACED" in plain)
    _g(w[0], "replace", "-d", w[1])
    run_checks(REPLACE_CHECKS, REPLACE_PLANTS, w)


def _rename_world():
    root = new_repo("rename", {"docs/process/gate.sh": "echo gate one\necho gate two\necho gate three\necho gate four\n"})
    _g(root, "checkout", "-q", "-b", "feat/f")
    _g(root, "mv", "docs/process/gate.sh", "moved_gate.sh")
    _commit(root, "rename the file away")
    tip = _g(root, "rev-parse", "HEAD")
    _g(root, "checkout", "-q", "main")
    return root, _g(root, "merge-base", "refs/heads/main", tip), tip


RENAME_CHECKS = (
    ("a file renamed away is still named: both the old and the new path", lambda L, w: sorted(p.decode() for p in L.diff_names(w[0], w[1], w[2])) == ["docs/process/gate.sh", "moved_gate.sh"]),
    ("a revision that looks like an option is refused", lambda L, w: _raises_exit_2(lambda LL: LL.diff_names(w[0], "--output=x", w[2]), L)),
)
RENAME_PLANTS = (
    ("diff_names follows renames (K-PD-13)", [('"diff", "--name-only", "-z", "--no-renames", "--ignore-submodules=none"', '"diff", "--name-only", "-z", "-M", "--ignore-submodules=none"')],
     "a file renamed away is still named: both the old and the new path"),
    ("a revision that looks like an option reaches git", [('    if not isinstance(rev, str) or not rev or rev.startswith("-"):', "    if not isinstance(rev, str) or not rev:")],
     "a revision that looks like an option is refused"),
)


@case(quick=True)
def case_git_rename_is_delete_plus_add():
    w = _rename_world()
    followed = subprocess.run(["git", "-C", w[0], "diff", "--name-only", "-z", "-M", w[1], w[2]], capture_output=True).stdout.split(b"\0")
    verdict("the fixture is live: rename detection hides the old path", b"docs/process/gate.sh" not in followed)
    run_checks(RENAME_CHECKS, RENAME_PLANTS, w)


def _exe(path, body):
    with open(path, "w") as fh:
        fh.write("#!/bin/sh\n" + body)
    os.chmod(path, 0o755)


def _scrub_world():
    """One repository for the wrapper checks: a hook, an fsmonitor and an external diff that each leave a mark, a branch
    ahead of main, and another repository whose objects an alternate would expose."""
    root = new_repo("scrub", {"src/a.py": "x = 1\n"})
    base = _g(root, "rev-parse", "HEAD")
    marks = Tmp.new("marks")
    _g(root, "checkout", "-q", "-b", "ahead")
    _w(root, "src/more.py", "x = 1\n")
    _commit(root, "ahead")
    ahead = _g(root, "rev-parse", "HEAD")
    _g(root, "checkout", "-q", "main")
    _exe(os.path.join(root, ".git", "hooks", "post-merge"), "echo hook > %s\n" % os.path.join(marks, "hook"))
    _exe(os.path.join(marks, "fsmon.sh"), "echo fsmonitor > %s\nexit 1\n" % os.path.join(marks, "fsmonitor"))
    _exe(os.path.join(marks, "ext.sh"), "echo diff > %s\nexit 0\n" % os.path.join(marks, "extdiff"))
    _g(root, "config", "core.fsmonitor", os.path.join(marks, "fsmon.sh"))
    _g(root, "config", "diff.external", os.path.join(marks, "ext.sh"))
    other = new_repo("scrub-other", {"only-there.txt": "another repository\n"})
    return {"root": root, "base": base, "ahead": ahead, "marks": marks, "other": other, "other_sha": _g(other, "rev-parse", "HEAD"),
            "main_sha": base}


def _marked(w, name):
    p = os.path.join(w["marks"], name)
    had = os.path.exists(p)
    if had:
        os.remove(p)
    return had


def _reset(w):
    _g(w["root"], "reset", "-q", "--hard", w["base"])


def _with_env(env, fn):
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        return fn()
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _hook_off(L, w):
    _reset(w)
    _marked(w, "hook")
    L.git(w["root"], "merge", "--ff-only", "ahead")
    return not _marked(w, "hook")


def _hook_on(L, w):
    _reset(w)
    _marked(w, "hook")
    L.git(w["root"], "merge", "--ff-only", "ahead", hooks=True)
    return _marked(w, "hook")


def _fsmon_off(L, w):
    _reset(w)
    _marked(w, "fsmonitor")
    L.git(w["root"], "status", "--porcelain")
    return not _marked(w, "fsmonitor")


def _extdiff_off(L, w):
    _marked(w, "extdiff")
    L.git(w["root"], "diff", w["base"], w["ahead"])
    return not _marked(w, "extdiff")


def _scrubbed(L, w):
    env = {"GIT_DIR": os.path.join(w["other"], ".git"),
           "GIT_OBJECT_DIRECTORY": os.path.join(w["other"], ".git", "objects"), "GIT_NAMESPACE": "x"}
    return _with_env(env, lambda: L.resolve(w["root"], "refs/heads/main") == w["main_sha"])


def _config_env(L, w):
    """A GIT_CONFIG_* of the caller that turns the project's hooks off must not reach a commit that keeps them."""
    env = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": os.devnull}
    _reset(w)
    _marked(w, "hook")
    _with_env(env, lambda: L.git(w["root"], "merge", "--ff-only", "ahead", hooks=True))
    return _marked(w, "hook")


def _index_env(L, w):
    """The caller's GIT_INDEX_FILE (another repository's index) must not decide what this repository's status says."""
    _reset(w)
    return _with_env({"GIT_INDEX_FILE": os.path.join(w["other"], ".git", "index")}, lambda: (lambda r: r.rc == 0 and r.text == "")(L.git(w["root"], "status", "--porcelain")))


def _alternate(L, w):
    return _with_env({"GIT_ALTERNATE_OBJECT_DIRECTORIES": os.path.join(w["other"], ".git", "objects")}, lambda: L.resolve(w["root"], w["other_sha"]) is None)


def _lockenv(L, w):
    """The lock descriptor number of the calling script must not reach git, nor a hook it runs (K-A2-RF11): an alias
    that prints SDR_LOCK_FD, run through L.git, prints nothing."""
    _reset(w)
    return _with_env({L.LOCK_ENV: "9"}, lambda: (lambda r: r.rc == 0 and r.text == "")(L.git(w["root"], "-c", "alias.zzenv=!printenv SDR_LOCK_FD; true", "zzenv")))


def _scrub_helper(L, w):
    """`scrub_git_environ` takes out what redirects git (GIT_DIR, GIT_WORK_TREE, GIT_INDEX_FILE, GIT_CONFIG_*) and nothing else."""
    spelled = ["GIT_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_WORK_TREE", "GIT_COMMON_DIR"]  # not read from the library: a name dropped from it must fail here
    config = ["GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM"]
    env = dict.fromkeys(spelled + config, "x")
    env.update({"GIT_AUTHOR_NAME": "n", "HOME": "h"})
    gone = L.scrub_git_environ(env)
    return sorted(env) == ["GIT_AUTHOR_NAME", "HOME"] and sorted(gone) == sorted(spelled + config)


def _isolation_helper(L, w):
    """Inside `git_isolation(scratch)` the repository above the scratch tree is not found, the caller's GIT_WORK_TREE is gone and the
    ceiling is the scratch tree's parent; after it the repository is found again and the environment is exactly what it was."""
    scratch = os.path.join(w["root"], "sub", "scratch")
    os.makedirs(scratch, exist_ok=True)

    def found():
        return L.git(scratch, "rev-parse", "--show-toplevel").rc == 0

    ceiling0 = os.environ.get("GIT_CEILING_DIRECTORIES")  # the suite itself runs under git_isolation: what it had is what it must get back

    def go():
        before = found()
        with L.git_isolation(scratch):
            during = (found(), "GIT_WORK_TREE" in os.environ, os.environ.get("GIT_CEILING_DIRECTORIES"))
        return before, during, (found(), os.environ.get("GIT_WORK_TREE"), os.environ.get("GIT_CEILING_DIRECTORIES"))
    before, during, after = _with_env({"GIT_WORK_TREE": "/nonexistent-work-tree"}, go)
    return (before is True and during == (False, False, os.path.realpath(os.path.join(w["root"], "sub")))
            and after == (True, "/nonexistent-work-tree", ceiling0))


def _isolation_without_ceiling(L, w):
    """A process that started with no GIT_CEILING_DIRECTORIES has none again after `git_isolation` (the suite itself runs under one, so
    this runs in a child that does not)."""
    code = ("import os, sys; sys.dont_write_bytecode = True; sys.path.insert(0, sys.argv[1]); import sdrlib\n"
            "assert 'GIT_CEILING_DIRECTORIES' not in os.environ\n"
            "with sdrlib.git_isolation(sys.argv[2]):\n    assert 'GIT_CEILING_DIRECTORIES' in os.environ\n"
            "print('GIT_CEILING_DIRECTORIES' in os.environ)\n")
    env = {k: v for k, v in os.environ.items() if k != "GIT_CEILING_DIRECTORIES"}
    p = subprocess.run([sys.executable, "-I", "-B", "-c", code, os.path.dirname(os.path.abspath(L.__file__)), w["root"]], env=env, capture_output=True, text=True)
    return p.returncode == 0 and p.stdout.strip() == "False"


def _project_env(L, w):
    """A project's own command (run_command, run_capped) does not inherit ANY of the seven variables that point git at one repository (spelled
    out here, not read from the library), and keeps the rest (GIT_AUTHOR_NAME is the project's business)."""
    seven = ["GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE"]
    env = dict(os.environ, GIT_AUTHOR_NAME="kept", **dict.fromkeys(seven, os.path.join(w["other"], "x")))
    show = "printf '%s|' " + " ".join('"${%s-}"' % v for v in seven) + " \"${GIT_AUTHOR_NAME-}\""
    seen = L.run_command(show, env=env, timeout=30)
    log = os.path.join(Tmp.new("project-env"), "log")
    L.run_capped(show, w["root"], env, None, 30, log)
    with open(log, encoding="utf-8", errors="replace") as fh:
        capped = fh.read().strip()
    want = "|" * len(seven) + "kept|"
    return seen.out == want and capped == want


def _refusal_note(L, w):
    """git's own refusal of a repository owned by someone else gets one plain note, and nothing else does."""
    refused = "fatal: detected dubious ownership in repository at '/x'\nTo add an exception for this directory, call:\n\tgit config --global --add safe.directory /x"
    note = L.git_refusal_note(refused)
    return ("safe.directory" in note and "ignored by design" in note and "\n" not in note
            and L.git_refusal_note("fatal: not a git repository") == "" and L.git_refusal_note("") == "")


SCRUB_CHECKS = (
    ("environment: SDR_LOCK_FD does not reach git or its hooks (K-A2-RF11)", _lockenv),
    ("isolation: scrub_git_environ removes what redirects git and nothing else", _scrub_helper),
    ("isolation: a process that had no ceiling has none after git_isolation", _isolation_without_ceiling),
    ("isolation: a project's command does not inherit any of the seven repository variables", _project_env),
    ("isolation: git's refusal of someone else's repository gets one plain note", _refusal_note),
    ("isolation: git_isolation hides the repository above its scratch tree and restores the environment", _isolation_helper),
    ("hooks: a read and a fast-forward run with the project's hooks off", _hook_off),
    ("hooks: a script's own commit keeps the project's hooks", _hook_on),
    ("fsmonitor: the project's core.fsmonitor command is never run", _fsmon_off),
    ("external diff: the project's diff.external is never run", _extdiff_off),
    ("environment: GIT_DIR, GIT_OBJECT_DIRECTORY and GIT_NAMESPACE of the caller do not reach git", _scrubbed),
    ("environment: GIT_CONFIG_* of the caller does not reach git", _config_env),
    ("environment: GIT_INDEX_FILE of the caller does not reach git", _index_env),
    ("environment: GIT_ALTERNATE_OBJECT_DIRECTORIES is scrubbed (another repository's commit is not resolvable)", _alternate),
    ("git is called by absolute path, replace objects and grafts are off", lambda L, w: os.path.isabs(L.git_bin()) and L.git_env().get("GIT_NO_REPLACE_OBJECTS") == "1" and L.git_env()["GIT_GRAFT_FILE"] == os.devnull),
)
SCRUB_PLANTS = (
    ("SDR_LOCK_FD reaches git (K-A2-RF11)", [("    env.pop(LOCK_ENV, None)  # git, and the hooks it runs, are not our scripts", "    pass  # git, and the hooks it runs, are not our scripts")],
     "environment: SDR_LOCK_FD does not reach git or its hooks (K-A2-RF11)"),
    ("scrub_git_environ keeps GIT_WORK_TREE", [('    return name in GIT_SCRUB or name.startswith("GIT_CONFIG")', '    return (name in GIT_SCRUB and name != "GIT_WORK_TREE") or name.startswith("GIT_CONFIG")')],
     "isolation: scrub_git_environ removes what redirects git and nothing else"),
    ("scrub_git_environ keeps GIT_CONFIG_*", [('    return name in GIT_SCRUB or name.startswith("GIT_CONFIG")', "    return name in GIT_SCRUB")],
     "isolation: scrub_git_environ removes what redirects git and nothing else"),
    ("git_isolation never pops a ceiling it set", [('        if self._saved[1] is None:\n            os.environ.pop("GIT_CEILING_DIRECTORIES", None)\n', "        if self._saved[1] is None:\n            pass\n")],
     "isolation: a process that had no ceiling has none after git_isolation"),
    ("GIT_NAMESPACE is dropped from GIT_SCRUB", [('"GIT_NAMESPACE", ', "")], "isolation: scrub_git_environ removes what redirects git and nothing else"),
    ("GIT_COMMON_DIR is dropped from GIT_SCRUB", [(', "GIT_COMMON_DIR")', ")")], "isolation: scrub_git_environ removes what redirects git and nothing else"),
    ("project_env keeps GIT_OBJECT_DIRECTORY", [('    for name in GIT_SCRUB:\n        out.pop(name, None)\n', '    for name in GIT_SCRUB:\n        if name != "GIT_OBJECT_DIRECTORY":\n            out.pop(name, None)\n')],
     "isolation: a project's command does not inherit any of the seven repository variables"),
    ("project_env keeps GIT_COMMON_DIR", [('    for name in GIT_SCRUB:\n        out.pop(name, None)\n', '    for name in GIT_SCRUB:\n        if name != "GIT_COMMON_DIR":\n            out.pop(name, None)\n')],
     "isolation: a project's command does not inherit any of the seven repository variables"),
    ("project_env keeps GIT_ALTERNATE_OBJECT_DIRECTORIES", [('    for name in GIT_SCRUB:\n        out.pop(name, None)\n', '    for name in GIT_SCRUB:\n        if name != "GIT_ALTERNATE_OBJECT_DIRECTORIES":\n            out.pop(name, None)\n')],
     "isolation: a project's command does not inherit any of the seven repository variables"),
    ("a project's command inherits the caller's GIT_DIR (run_command)", [("    env = project_env(env) if shell else dict(env if env is not None else os.environ)\n", "    env = dict(env if env is not None else os.environ)\n")],
     "isolation: a project's command does not inherit any of the seven repository variables"),
    ("a project's command inherits the caller's GIT_DIR (run_capped)", [("    env = project_env(env)\n    env.pop(LOCK_ENV, None)\n    load0", "    env = dict(env if env is not None else os.environ)\n    env.pop(LOCK_ENV, None)\n    load0")],
     "isolation: a project's command does not inherit any of the seven repository variables"),
    ("the dubious-ownership note is never given", [('    return DUBIOUS_NOTE if "dubious ownership" in low or "safe.directory" in low else ""', '    return ""')],
     "isolation: git's refusal of someone else's repository gets one plain note"),
    ("git_isolation sets no ceiling", [('        os.environ["GIT_CEILING_DIRECTORIES"] = self.ceiling\n', "")],
     "isolation: git_isolation hides the repository above its scratch tree and restores the environment"),
    ("git_isolation sets the ceiling at the scratch tree's grandparent", [("self.ceiling = os.path.realpath(tempfile.gettempdir()) if scratch is None else os.path.dirname(os.path.realpath(scratch))",
                                                                     "self.ceiling = os.path.realpath(tempfile.gettempdir()) if scratch is None else os.path.dirname(os.path.dirname(os.path.realpath(scratch)))")],
     "isolation: git_isolation hides the repository above its scratch tree and restores the environment"),
    ("git_isolation leaves the caller's GIT_* scrubbed after it", [("        os.environ.update({k: v for k, v in self._saved[0].items() if _redirects_git(k)})\n", "")],
     "isolation: git_isolation hides the repository above its scratch tree and restores the environment"),
    ("the caller's GIT_DIR reaches git (K-PD-12)", [('GIT_SCRUB = ("GIT_DIR", "GIT_INDEX_FILE",', 'GIT_SCRUB = ("GIT_INDEX_FILE",')],
     "environment: GIT_DIR, GIT_OBJECT_DIRECTORY and GIT_NAMESPACE of the caller do not reach git"),
    ("the caller's GIT_INDEX_FILE reaches git", [('GIT_SCRUB = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",', 'GIT_SCRUB = ("GIT_DIR", "GIT_OBJECT_DIRECTORY",')],
     "environment: GIT_INDEX_FILE of the caller does not reach git"),
    ("the caller's GIT_CONFIG_* reaches git", [(' and not k.startswith("GIT_CONFIG")}', "}")], "environment: GIT_CONFIG_* of the caller does not reach git"),
    ("GIT_ALTERNATE_OBJECT_DIRECTORIES is not scrubbed", [('"GIT_ALTERNATE_OBJECT_DIRECTORIES",\n', "\n")],
     "environment: GIT_ALTERNATE_OBJECT_DIRECTORIES is scrubbed (another repository's commit is not resolvable)"),
    ("a read runs the project's hooks", [('GIT_READ_CONFIG = ("-c", "core.hooksPath=/dev/null")', "GIT_READ_CONFIG = ()")],
     "hooks: a read and a fast-forward run with the project's hooks off"),
    ("a script's own commit loses the project's hooks", [("    if not hooks:\n        cmd += list(GIT_READ_CONFIG)", "    cmd += list(GIT_READ_CONFIG)")],
     "hooks: a script's own commit keeps the project's hooks"),
    ("core.fsmonitor is not neutralised", [('"-c", "core.fsmonitor=false", ', "")], "fsmonitor: the project's core.fsmonitor command is never run"),
    ("diff.external is not neutralised", [('"-c", "diff.external=", ', "")], "external diff: the project's diff.external is never run"),
)


@case()
def case_git_scrubbed_environment():
    w = _scrub_world()
    for what, argv in (("hook", ("merge", "--ff-only", "ahead")), ("fsmonitor", ("status", "--porcelain")), ("extdiff", ("diff", w["base"], w["ahead"]))):
        _reset(w)
        _marked(w, what)
        subprocess.run(["git", "-C", w["root"]] + list(argv), capture_output=True)
        verdict("the fixture is live: a plain git call runs the project's %s" % what, _marked(w, what))
    _reset(w)
    naive = _with_env({"GIT_DIR": os.path.join(w["other"], ".git")},
                      lambda: subprocess.run(["git", "-C", w["root"], "rev-parse", "refs/heads/main"], capture_output=True, text=True).stdout.strip())
    verdict("the fixture is live: an unscrubbed git call is redirected by GIT_DIR to another repository", naive != w["main_sha"])
    run_checks(SCRUB_CHECKS, SCRUB_PLANTS, w)


def _literal_world():
    return new_repo("literal", {":(top)x.py": "v\n", "x.py": "v\n", "d/y.py": "v\n"}), ":(top)x.py"


LITERAL_CHECKS = (
    ("literal=True reads `:(top)x.py` as a file name", lambda L, w: L.gitq(w[0], "ls-files", "--", w[1], literal=True) == w[1]),
    ("without it the same text is pathspec magic (the fixture is live)", lambda L, w: L.gitq(w[0], "ls-files", "--", w[1]) == "x.py"),
    ("a caller's GIT_LITERAL_PATHSPECS or GIT_NOGLOB_PATHSPECS never reaches a call without literal: `*.py` still matches",
     lambda L, w: all(_with_env({k: "1"}, lambda: L.gitq(w[0], "ls-files", "--", "*.py")) == ":(top)x.py\nd/y.py\nx.py" for k in ("GIT_LITERAL_PATHSPECS", "GIT_NOGLOB_PATHSPECS"))),
    ("a caller's GIT_GLOB_PATHSPECS never reaches a call: `*.py` still matches across a `/` (d/y.py)",
     lambda L, w: _with_env({"GIT_GLOB_PATHSPECS": "1"}, lambda: L.gitq(w[0], "ls-files", "--", "*.py")) == ":(top)x.py\nd/y.py\nx.py"),
    ("a caller's GIT_ICASE_PATHSPECS never reaches a call: `*.PY` matches nothing",
     lambda L, w: _with_env({"GIT_ICASE_PATHSPECS": "1"}, lambda: L.gitq(w[0], "ls-files", "--", "*.PY")) == ""),
)
LITERAL_PLANTS = (
    ("literal=True is ignored", [('    if literal:\n        env["GIT_LITERAL_PATHSPECS"] = "1"', "    if False:\n        env[\"GIT_LITERAL_PATHSPECS\"] = \"1\"")],
     "literal=True reads `:(top)x.py` as a file name"),
    ("the caller's GIT_LITERAL_PATHSPECS is inherited again", [(" and k not in GIT_PATHSPEC_ENV and ", " and ")],
     "a caller's GIT_LITERAL_PATHSPECS or GIT_NOGLOB_PATHSPECS never reaches a call without literal: `*.py` still matches"),
    ("the caller's GIT_ICASE_PATHSPECS is inherited again", [(" and k not in GIT_PATHSPEC_ENV and ", " and ")],
     "a caller's GIT_ICASE_PATHSPECS never reaches a call: `*.PY` matches nothing"),
    ("GIT_GLOB_PATHSPECS leaves the dropped variables", [('GIT_PATHSPEC_ENV = ("GIT_LITERAL_PATHSPECS", "GIT_GLOB_PATHSPECS", ', 'GIT_PATHSPEC_ENV = ("GIT_LITERAL_PATHSPECS", ')],
     "a caller's GIT_GLOB_PATHSPECS never reaches a call: `*.py` still matches across a `/` (d/y.py)"),
)


@case()
def case_git_literal_pathspec():
    w = _literal_world()
    plain = lambda var, spec: _with_env({var: "1"}, lambda: subprocess.run(["git", "-C", w[0], "ls-files", "--", spec], capture_output=True, text=True).stdout.strip())
    verdict("the caller's pathspec variables are live (plain git under them reads `*.py` as a name, `*.PY` as `*.py`, `*` as never crossing a `/`)",
            plain("GIT_LITERAL_PATHSPECS", "*.py") == "" and plain("GIT_ICASE_PATHSPECS", "*.PY") != "" and "d/y.py" not in plain("GIT_GLOB_PATHSPECS", "*.py"))
    run_checks(LITERAL_CHECKS, LITERAL_PLANTS, w)


def _config_world():
    root = new_repo("config", pipeline(gate="echo main-gate"))
    _g(root, "checkout", "-q", "-b", "feat/f")
    _w(root, "docs/process/pipeline.json", json.dumps({"gate": "echo branch-gate"}))
    _commit(root, "the branch changes the gate")
    _w(root, "docs/process/pipeline.json", json.dumps({"gate": "echo working-tree-gate"}))
    bad = new_repo("config-bad", {"docs/process/pipeline.json": "{not json"})
    arr = new_repo("config-array", {"docs/process/pipeline.json": "[1]"})
    none = new_repo("config-none")
    return root, bad, arr, none


CONFIG_CHECKS = (
    ("another branch checked out with its own gate and a dirty working tree: main's gate wins", lambda L, w: L.config(w[0]).get("gate") == "echo main-gate"),
    ("a repository whose main has no pipeline.json has an empty config", lambda L, w: L.config(w[3]) == {}),
    ("a pipeline.json that is not JSON is exit 2", lambda L, w: _raises_exit_2(lambda LL: LL.config(w[1]), L)),
    ("a pipeline.json that is not an object is exit 2", lambda L, w: _raises_exit_2(lambda LL: LL.config(w[2]), L)),
)
CONFIG_PLANTS = (
    ("config reads HEAD's copy (K-PD-14)", [("    return _config_at(root, main_ref(root))", '    return _config_at(root, "HEAD")')],
     "another branch checked out with its own gate and a dirty working tree: main's gate wins"),
    ("config reads the working tree's pipeline.json (K-PD-14)", [("    return _config_at(root, main_ref(root))", "    return json.load(open(os.path.join(root, CONFIG_PATH)))")],
     "another branch checked out with its own gate and a dirty working tree: main's gate wins"),
    ("a pipeline.json that is not an object is accepted", [('    if not isinstance(cfg, dict):\n        raise SdrExit(EXIT_CANNOT, "%s on %s is not an object" % (CONFIG_PATH, ref))', "    if False:\n        pass")],
     "a pipeline.json that is not an object is exit 2"),
)


@case(quick=True)
def case_config_is_main_copy_never_the_working_tree():
    run_checks(CONFIG_CHECKS, CONFIG_PLANTS, _config_world())


def _branch_world():
    trunk = new_repo("trunk", pipeline(mainBranch="trunk"))
    _g(trunk, "branch", "trunk")
    ghost = new_repo("ghost", pipeline(mainBranch="nowhere"))
    master = new_repo("master")
    _g(master, "branch", "-m", "main", "master")
    other = new_repo("other")
    _g(other, "branch", "-m", "main", "elsewhere")
    return trunk, ghost, master, other


def _raw_config_repo(tag, text):
    return new_repo(tag, {"docs/process/pipeline.json": text})


MAIN_CHECKS = (
    ("`mainBranch` in main's copy wins when that branch exists", lambda L, w: L.main_branch(w[0]) == "trunk" and L.main_ref(w[0]) == "refs/heads/trunk"),
    ("a `mainBranch` naming no branch falls back to main", lambda L, w: L.main_branch(w[1]) == "main"),
    ("master is the fallback when there is no main", lambda L, w: L.main_branch(w[2]) == "master"),
    ("neither main nor master is exit 2", lambda L, w: _raises_exit_2(lambda LL: LL.main_branch(w[3]), L)),
    ("a `mainBranch` that is not a non-empty string (a list, a number, null, an empty text) is exit 2, never a TypeError (K-A2-RF9)",
     lambda L, w: all(_raises_exit_2(lambda LL, r=_raw_config_repo("mb", '{"mainBranch": %s}' % v): LL.main_branch(r), L) for v in ('["x"]', "7", "null", '""', "{}"))),
)
MAIN_PLANTS = (
    ("a mainBranch that is not a string is not checked (K-A2-RF9)", [("            if not isinstance(name, str) or not name:", "            if False:")],
     "a `mainBranch` that is not a non-empty string (a list, a number, null, an empty text) is exit 2, never a TypeError (K-A2-RF9)"),
    ("the mainBranch key is ignored", [('            if name != cand and resolve(root, "refs/heads/" + name):', "            if False:")],
     "`mainBranch` in main's copy wins when that branch exists"),
    ("master is not a fallback", [('MAIN_REF_FALLBACKS = ("main", "master")', 'MAIN_REF_FALLBACKS = ("main",)')], "master is the fallback when there is no main"),
    ("a missing main branch is not an error", [('    raise SdrExit(EXIT_CANNOT, "no main branch (neither refs/heads/main nor refs/heads/master)%s" % repository_refusal(root))', '    return "main"')],
     "neither main nor master is exit 2"),
)


@case(quick=True)
def case_main_branch_key():
    run_checks(MAIN_CHECKS, MAIN_PLANTS, _branch_world())


def _hw_repo(tag, hw):
    return new_repo("hw-" + tag, pipeline(hardware=hw) if hw is not None else None)


def _hw_world():
    full = {"status": "confirmed", "workers": 4, "isolation": "scope", "memCap": {"gate": "2G", "barrier": "3G", "mutant": "1G", "setup": "512M"}, "killedAs": "red"}
    return {"full": _hw_repo("full", full), "absent": _hw_repo("absent", None), "badkill": _hw_repo("badkill", {"killedAs": "maybe"}),
            "notobj": _hw_repo("notobj", "x"), "badcap": _hw_repo("badcap", {"memCap": "1G"}),
            "partial": _hw_repo("partial", {"status": "declined"}), "null": _raw_config_repo("hw-null", '{"hardware": null}')}


DEFAULT_HW = {"status": None, "workers": "default", "isolation": "none", "memCap": {"gate": "none", "barrier": "none", "mutant": "none", "setup": "none"},
              "killedAs": "infrastructure"}
HARDWARE_CHECKS = (
    ("the key is read in its documented shape", lambda L, w: L.hardware(w["full"]) == {"status": "confirmed", "workers": 4, "isolation": "scope",
                                                                                    "memCap": {"gate": "2G", "barrier": "3G", "mutant": "1G", "setup": "512M"}, "killedAs": "red"}),
    ("an absent key gives the documented defaults", lambda L, w: L.hardware(w["absent"]) == DEFAULT_HW),
    ("a null key (what `plan-pipeline.py --init` writes until the owner answers) gives the documented defaults, as an absent one (5.0.2)",
     lambda L, w: L.hardware(w["null"]) == DEFAULT_HW),
    ("absent keys inside a present one give the defaults", lambda L, w: L.hardware(w["partial"]) == dict(DEFAULT_HW, status="declined")),
    ("a killedAs outside infrastructure|red is exit 2", lambda L, w: _raises_exit_2(lambda LL: LL.hardware(w["badkill"]), L)),
    ("a hardware key that is not an object is exit 2", lambda L, w: _raises_exit_2(lambda LL: LL.hardware(w["notobj"]), L)),
    ("a memCap that is not an object is exit 2", lambda L, w: _raises_exit_2(lambda LL: LL.hardware(w["badcap"]), L)),
    ("a falsy `hardware` that is not an object ([], 0, an empty text, false) is exit 2, not absent (K-A2-RF9; null is absent since 5.0.2)",
     lambda L, w: all(_raises_exit_2(lambda LL, r=_raw_config_repo("hwf", '{"hardware": %s}' % v): LL.hardware(r), L) for v in ("[]", "0", '""', "false"))),
    ("a falsy `memCap` that is not an object is exit 2 (K-A2-RF9)",
     lambda L, w: all(_raises_exit_2(lambda LL, r=_raw_config_repo("mcf", '{"hardware": {"memCap": %s}}' % v): LL.hardware(r), L) for v in ("[]", "0", "null", '""'))),
    ("a falsy `killedAs` ([], 0, null, an empty text) is exit 2, not the default (K-A2-RF9)",
     lambda L, w: all(_raises_exit_2(lambda LL, r=_raw_config_repo("kaf", '{"hardware": {"killedAs": %s}}' % v): LL.hardware(r), L) for v in ("[]", "0", "null", '""'))),
)
HARDWARE_PLANTS = (
    ("a falsy hardware is read as absent (K-A2-RF9)", [('    hw = cfg["hardware"] if cfg.get("hardware") is not None else {}', '    hw = cfg.get("hardware") or {}')],
     "a falsy `hardware` that is not an object ([], 0, an empty text, false) is exit 2, not absent (K-A2-RF9; null is absent since 5.0.2)"),
    ("a null hardware is refused again, so every gate-run of a project fresh from --init is exit 2 (5.0.2)",
     [('    hw = cfg["hardware"] if cfg.get("hardware") is not None else {}', '    hw = cfg["hardware"] if "hardware" in cfg else {}')],
     "a null key (what `plan-pipeline.py --init` writes until the owner answers) gives the documented defaults, as an absent one (5.0.2)"),
    ("a falsy memCap is read as absent (K-A2-RF9)", [('    cap = hw["memCap"] if "memCap" in hw else {}', '    cap = hw.get("memCap") or {}')], "a falsy `memCap` that is not an object is exit 2 (K-A2-RF9)"),
    ("a falsy killedAs is the default (K-A2-RF9)", [('    killed = hw["killedAs"] if "killedAs" in hw else KILLED_AS[0]', '    killed = hw.get("killedAs") or KILLED_AS[0]')],
     "a falsy `killedAs` ([], 0, null, an empty text) is exit 2, not the default (K-A2-RF9)"),
    ("any killedAs is accepted", [('    if killed not in KILLED_AS:', "    if False:")], "a killedAs outside infrastructure|red is exit 2"),
    ("the default killedAs is red", [('    killed = hw["killedAs"] if "killedAs" in hw else KILLED_AS[0]', '    killed = hw["killedAs"] if "killedAs" in hw else KILLED_AS[1]')], "an absent key gives the documented defaults"),
    ("a memCap kind is dropped", [('for k in ("gate", "barrier", "mutant", "setup")}', 'for k in ("gate", "barrier", "mutant")}')], "the key is read in its documented shape"),
)


@case()
def case_hardware_shape_and_killedas():
    run_checks(HARDWARE_CHECKS, HARDWARE_PLANTS, _hw_world())


def _status_world():
    return {s: _hw_repo("st-" + s, {"status": s, "workers": 2}) for s in ("confirmed", "declined", "proposed")}, _hw_repo("st-none", {"workers": 2})


STATUS_CHECKS = (
    ("`confirmed` comes back as written", lambda L, w: L.hardware(w[0]["confirmed"])["status"] == "confirmed"),
    ("`declined` comes back as written", lambda L, w: L.hardware(w[0]["declined"])["status"] == "declined"),
    ("the unstored value `proposed` comes back as written, never as confirmed (K-PD-71)", lambda L, w: L.hardware(w[0]["proposed"])["status"] == "proposed"),
    ("an absent status is None", lambda L, w: L.hardware(w[1])["status"] is None),
)
STATUS_PLANTS = (
    ("hardware rewrites a `proposed` status as confirmed (K-PD-71)", [('"status": hw.get("status"),', '"status": "confirmed" if hw.get("status") == "proposed" else hw.get("status"),')],
     "the unstored value `proposed` comes back as written, never as confirmed (K-PD-71)"),
    ("hardware turns an absent status into declined", [('"status": hw.get("status"),', '"status": hw.get("status") or "declined",')], "an absent status is None"),
)


@case()
def case_hardware_status_is_passed_through():
    run_checks(STATUS_CHECKS, STATUS_PLANTS, _status_world())


def _dirty_world():
    root = new_repo("dirty", {"README.md": "readme\n", "src/code.py": "x = 1\n", "docs/guide.md": "g\n"})
    _w(root, "a", "one-character path\n")
    _w(root, "src/new.py", "untracked\n")
    _w(root, "specs/f/spec.md", "free\n")
    _w(root, "docs/y.md", "docs are not free\n")
    _w(root, "packages/docs/x.py", "nested docs\n")
    _w(root, "specs/f/run.sh", "echo a payload an unattended run executes\n")
    os.symlink("../../src/code.py", os.path.join(root, "specs", "f", "link.md"))
    _w(root, "we ird\nname.txt", "a newline and a space\n")
    _w(root, "README.md", "edited\n")
    _w(root, "specs/f/run.md", "#!/bin/sh\necho an executable named like an artifact\n")
    os.chmod(os.path.join(root, "specs", "f", "run.md"), 0o755)
    os.chmod(os.path.join(root, "docs", "guide.md"), 0o755)  # a tracked file, content unchanged, only the execute bit
    return root


def _dirty(L, w, **kw):
    return L.dirty_paths(w, **kw)


DIRTY_CHECKS = (
    ("a one-character path is dirty", lambda L, w: "a" in _dirty(L, w)),
    ("an untracked file and an edited tracked file are dirty", lambda L, w: {"src/new.py", "README.md"} <= set(_dirty(L, w))),
    ("a feature artifact under the default exclusion (specs/f/spec.md) is free", lambda L, w: "specs/f/spec.md" not in _dirty(L, w)),
    ("a script under specs/ is dirty, and so is a symlink named like an artifact (the contract of excluded: ambiguity is code)", lambda L, w: {"specs/f/run.sh", "specs/f/link.md"} <= set(_dirty(L, w))),
    ("docs/ is not excluded by default: it is part of the tree key", lambda L, w: "docs/y.md" in _dirty(L, w)),
    ("an execute bit in the working tree makes a path code (untracked specs/f/run.md at 755, tracked docs/guide.md chmod +x, with default and with docs excluded)",
     lambda L, w: "specs/f/run.md" in _dirty(L, w) and "docs/guide.md" in _dirty(L, w, exclude=L.CODE_EXCLUDE) and "specs/f/run.md" in _dirty(L, w, exclude=L.CODE_EXCLUDE)),
    ("a nested packages/docs/x.py is not under docs/", lambda L, w: "packages/docs/x.py" in _dirty(L, w, exclude=(r"docs/[^/]+",))),
    ("exclude names exactly what it is told", lambda L, w: "docs/y.md" not in _dirty(L, w, exclude=(r"docs/[^/]+",)) and "specs/f/spec.md" in _dirty(L, w, exclude=())),
    ("a name with a newline and a space survives the -z parse", lambda L, w: "we ird\nname.txt" in _dirty(L, w)),
    ("the list is sorted", lambda L, w: _dirty(L, w) == sorted(_dirty(L, w))),
)
DIRTY_PLANTS = (
    ("the exclusion matches anywhere in the path", [("re.fullmatch(p, text) for p in patterns", "re.search(p, text) for p in patterns")],
     "a nested packages/docs/x.py is not under docs/"),
    ("a one-character path is dropped", [("        if len(rec) > 3:\n            name =", "        if len(rec) > 4:\n            name =")], "a one-character path is dirty"),
    ("the working tree's mode is not read (a symlink named like an artifact is free)", [("excluded(name, exclude, _worktree_mode(root, name) or REGULAR_FILE)", "excluded(name, exclude)")],
     "a script under specs/ is dirty, and so is a symlink named like an artifact (the contract of excluded: ambiguity is code)"),
    ("the exclusion of a feature artifact is dropped from the default", [("def dirty_paths(root, exclude=TREE_EXCLUDE):", "def dirty_paths(root, exclude=TREE_EXCLUDE[1:]):")],
     "a feature artifact under the default exclusion (specs/f/spec.md) is free"),
    ("nothing is excluded by default", [("def dirty_paths(root, exclude=TREE_EXCLUDE):", "def dirty_paths(root, exclude=()):")], "a feature artifact under the default exclusion (specs/f/spec.md) is free"),
    ("the working tree's execute bit is not read (an executable named like an artifact is free)", [("if stat.S_ISREG(st.st_mode) and not st.st_mode & 0o111 else", "if stat.S_ISREG(st.st_mode) else")],
     "an execute bit in the working tree makes a path code (untracked specs/f/run.md at 755, tracked docs/guide.md chmod +x, with default and with docs excluded)"),
    ("untracked files are not listed", [('"--untracked-files=all"', '"--untracked-files=no"')], "an untracked file and an edited tracked file are dirty"),
)


@case()
def case_dirty_paths_excludes_only_what_it_is_told():
    run_checks(DIRTY_CHECKS, DIRTY_PLANTS, _dirty_world())


def _exists_world():
    root = new_repo("exists", {"src/a.py": "x\n"})
    commit = _g(root, "rev-parse", "HEAD")
    tree = _g(root, "rev-parse", "HEAD^{tree}")
    return root, commit, tree


def _tag_named_main(L):
    root = new_repo("tagmain", {"src/a.py": "x\n"})
    _g(root, "tag", "main")
    return L.current_branch(root) == "main" and L._mode_of(root, "refs/heads/main") == "frozen"


EXISTS_CHECKS = (
    ("a commit's full and abbreviated names exist", lambda L, w: L.commit_exists(w[0], w[1]) and L.commit_exists(w[0], w[1][:9])),
    ("a made-up 40-hex name does not", lambda L, w: not L.commit_exists(w[0], "a" * 40)),
    ("a tree is not a commit", lambda L, w: not L.commit_exists(w[0], w[2])),
    ("a branch name, an option-looking text and an empty text do not", lambda L, w: not (L.commit_exists(w[0], "main") or L.commit_exists(w[0], "--all") or L.commit_exists(w[0], ""))),
    ("current_branch is the branch name", lambda L, w: L.current_branch(w[0]) == "main"),
    ("current_branch of a detached HEAD is None", lambda L, w: (_g(w[0], "checkout", "-q", "--detach"), L.current_branch(w[0]))[1] is None),
    ("a TAG named like the branch does not change its name (never `heads/main`): on main the mode is frozen (K-A2-RF1)", lambda L, w: _tag_named_main(L)),
)
EXISTS_PLANTS = (
    ("a tree counts as a commit", [('"cat-file", "-e", "%s^{commit}" % sha)', '"cat-file", "-e", "%s" % sha)')], "a tree is not a commit"),
    ("any text is looked up", [('    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{7,64}", sha):\n        return False\n', "")],
     "a branch name, an option-looking text and an empty text do not"),
    ("current_branch is read with --short (a tag of the branch's name makes it `heads/main`) (K-A2-RF1)",
     [('    ref = gitq(root, "symbolic-ref", "-q", "HEAD")  # never --short: with a TAG of the branch\'s name it prints `heads/main`\n    if ref and ref.startswith("refs/heads/"):\n        return ref[len("refs/heads/"):]\n    return None',
       '    return gitq(root, "symbolic-ref", "-q", "--short", "HEAD") or None')],
     "a TAG named like the branch does not change its name (never `heads/main`): on main the mode is frozen (K-A2-RF1)"),
    ("a detached HEAD is named HEAD", [('    if ref and ref.startswith("refs/heads/"):\n        return ref[len("refs/heads/"):]\n    return None', '    return gitq(root, "rev-parse", "--abbrev-ref", "HEAD")')], "current_branch of a detached HEAD is None"),
)


@case(quick=True)
def case_commit_exists_and_current_branch():
    run_checks(EXISTS_CHECKS, EXISTS_PLANTS, _exists_world())


# ---------------------------------------------------------------------------
# K-4. Files, locks, append, durability, the write-once publish (on real processes)
# ---------------------------------------------------------------------------


def libdir_of(L):
    return os.path.dirname(L.__file__)


def child(L, code, env=None, pass_fds=(), cwd=None):
    e = dict(os.environ)
    e.update(env or {})
    return subprocess.Popen([PY, "-c", child_head(libdir_of(L)) + code], env=e, pass_fds=pass_fds, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, cwd=cwd)


def finish(proc, timeout=120):
    out, err = proc.communicate(timeout=timeout)
    return proc.returncode, out, err


def wait_for_line(proc, text, timeout=30):
    limit = sdrlib.mono() + timeout
    buf = ""
    while sdrlib.mono() < limit:
        ch = proc.stdout.readline()
        buf += ch
        if text in buf:
            return True
        if ch == "" and proc.poll() is not None:
            return False
    return False


def attempt(fn):
    """fn() or False when it raises: a planted defect that crashes a check is a failure of that check."""
    try:
        return fn()
    except Exception:  # noqa: a crash is not the property being checked
        return False


# ---- files ------------------------------------------------------------------------------------------------------


def _interrupted_write(L, exc_type):
    d = Tmp.new("atomic")
    path = os.path.join(d, "f.txt")
    with open(path, "w") as fh:
        fh.write("old\n")
    real = os.replace

    def boom(a, b, *x, **k):
        raise exc_type()
    os.replace = boom
    try:
        try:
            L.write_atomic(path, "new\n")
        except (KeyboardInterrupt, OSError):
            pass
    finally:
        os.replace = real
    return open(path).read() == "old\n" and not [n for n in os.listdir(d) if n.startswith(".tmp-")]


ATOMIC_CHECKS = (
    ("an OSError from the rename leaves the old file and no temporary", lambda L: _interrupted_write(L, OSError)),
    ("a KeyboardInterrupt from the rename leaves the old file and no temporary (K-PD-15)", lambda L: _interrupted_write(L, KeyboardInterrupt)),
    ("a successful write replaces the file and leaves no temporary", lambda L: (lambda d: (L.write_atomic(os.path.join(d, "g"), b"bytes"), open(os.path.join(d, "g"), "rb").read() == b"bytes" and os.listdir(d) == ["g"])[1])(Tmp.new("atomic-ok"))),
)
ATOMIC_PLANTS = (
    ("write_atomic cleans up only after an OSError (K-PD-15)", [("        os.replace(tmp, path)\n    except BaseException:", "        os.replace(tmp, path)\n    except OSError:")],
     "a KeyboardInterrupt from the rename leaves the old file and no temporary (K-PD-15)"),
    ("write_atomic never removes its temporary", [("    except BaseException:\n        try:\n            os.unlink(tmp)\n        except OSError:\n            pass\n        raise\n    fsync_dir(d)\n\n\ndef write_json", "    except BaseException:\n        raise\n    fsync_dir(d)\n\n\ndef write_json")],
     "an OSError from the rename leaves the old file and no temporary"),
)


@case()
def case_files_write_atomic_interrupt_leaves_old_file_and_no_temporary():
    run_checks(ATOMIC_CHECKS, ATOMIC_PLANTS)


def _json_world():
    d = Tmp.new("json")
    bad, utf, dirp = os.path.join(d, "bad.json"), os.path.join(d, "utf.json"), os.path.join(d, "adir.json")
    with open(bad, "w") as fh:
        fh.write("{nope")
    with open(utf, "wb") as fh:
        fh.write(b"\xff\xfe")
    os.makedirs(dirp)
    good = os.path.join(d, "good.json")
    with open(good, "w") as fh:
        fh.write('{"a": 1}')
    return d, bad, utf, dirp, good


JSON_CHECKS = (
    ("an absent file is the default", lambda L, w: L.read_json(os.path.join(w[0], "none.json")) is None and L.read_json(os.path.join(w[0], "none.json"), {"d": 1}) == {"d": 1}),
    ("a readable file is parsed", lambda L, w: L.read_json(w[4]) == {"a": 1}),
    ("invalid JSON is exit 2, never the default", lambda L, w: _raises_exit_2(lambda LL: LL.read_json(w[1], {}), L)),
    ("invalid UTF-8 is exit 2", lambda L, w: _raises_exit_2(lambda LL: LL.read_json(w[2], {}), L)),
    ("a directory where the file should be is exit 2", lambda L, w: _raises_exit_2(lambda LL: LL.read_json(w[3], {}), L)),
    ("canonical form has sorted keys and no spaces and keeps non-ASCII", lambda L, w: L.canonical({"b": 1, "a": {"d": 1, "c": 2}, "z": "é"}) == '{"a":{"c":2,"d":1},"b":1,"z":"é"}'),
    ("write_json writes the canonical form and a newline, atomically", lambda L, w: (lambda p: (L.write_json(p, {"b": 1, "a": 2}), open(p).read() == '{"a":2,"b":1}\n')[1])(os.path.join(w[0], "out.json"))),
)
JSON_PLANTS = (
    ("read_json returns the default for an unreadable file", [('        raise SdrExit(EXIT_CANNOT, "%s exists and cannot be read: %s" % (path, exc))', "        return default")],
     "invalid JSON is exit 2, never the default"),
    ("canonical JSON with unsorted keys", [("sort_keys=True, separators", "sort_keys=False, separators")], "canonical form has sorted keys and no spaces and keeps non-ASCII"),
    ("canonical JSON escapes non-ASCII", [("separators=(\",\", \":\"), ensure_ascii=False)", "separators=(\",\", \":\"), ensure_ascii=True)")],
     "canonical form has sorted keys and no spaces and keeps non-ASCII"),
)


@case()
def case_files_read_json_absent_is_default_unreadable_is_exit_2():
    run_checks(JSON_CHECKS, JSON_PLANTS, _json_world())


def durability_checks(L):
    """The order of the durable writes: file fsync, then the rename or link, then the directory fsync."""
    import stat
    d = Tmp.new("durable")
    ev = []
    real = (os.fsync, os.replace, os.link)

    def fs(fd):
        ev.append("fsync-dir" if stat.S_ISDIR(os.fstat(fd).st_mode) else "fsync-file")
        return real[0](fd)

    def rp(a, b, *x, **k):
        ev.append("rename")
        return real[1](a, b, *x, **k)

    def ln(a, b, *x, **k):
        ev.append("link")
        return real[2](a, b, *x, **k)
    os.fsync, os.replace, os.link = fs, rp, ln
    try:
        L.write_atomic(os.path.join(d, "a.json"), "x")
        a = list(ev)
        del ev[:]
        L.publish_new(os.path.join(d, "b.json"), "y")
        b = list(ev)
        del ev[:]
        L.append(os.path.join(d, "c.log"), "l", lock_path=os.path.join(d, "c.lock"))
        c = list(ev)
    finally:
        os.fsync, os.replace, os.link = real
    return a, b, c


DURABLE_CHECKS = (
    ("write_atomic: the file is fsynced, renamed, then its directory is fsynced", lambda L: durability_checks(L)[0] == ["fsync-file", "rename", "fsync-dir"]),
    ("publish_new: the file is fsynced, linked, then its directory is fsynced", lambda L: durability_checks(L)[1] == ["fsync-file", "link", "fsync-dir"]),
    ("append: the line is fsynced", lambda L: durability_checks(L)[2].count("fsync-file") == 1),
)
DURABLE_PLANTS = (
    ("write_atomic never fsyncs the directory", [("        os.replace(tmp, path)\n    except BaseException:", "        os.replace(tmp, path)\n        return\n    except BaseException:")],
     "write_atomic: the file is fsynced, renamed, then its directory is fsynced"),
    ("publish_new never fsyncs the record",
     [("            os.fsync(fd)\n        finally:\n            os.close(fd)\n        try:\n            os.link(tmp, path)", "            pass\n        finally:\n            os.close(fd)\n        try:\n            os.link(tmp, path)")],
     "publish_new: the file is fsynced, linked, then its directory is fsynced"),
    ("publish_new never fsyncs the directory", [("    fsync_dir(d)\n    return True", "    return True")], "publish_new: the file is fsynced, linked, then its directory is fsynced"),
    ("append never fsyncs the line", [("            _write_all(fd, data)\n            os.fsync(fd)\n        finally:\n            os.close(fd)\n\n\ndef _append_lock", "            _write_all(fd, data)\n        finally:\n            os.close(fd)\n\n\ndef _append_lock")],
     "append: the line is fsynced"),
)


@case()
def case_files_durable_writes_fsync_in_order():
    run_checks(DURABLE_CHECKS, DURABLE_PLANTS)


# ---- append -----------------------------------------------------------------------------------------------------

APPEND_CHILD = ("path, n, who = sys.argv[1], int(sys.argv[2]), sys.argv[3]\n"
                "for i in range(n):\n    L.append(path, 'line %s %d xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx' % (who, i))\n")


def _append_race(L, per=120, writers=8):
    root = new_repo("append")
    path = os.path.join(root, "shared", "shared.log")
    procs = [subprocess.Popen([PY, "-c", child_head(libdir_of(L)) + APPEND_CHILD, path, str(per), "w%d" % i], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
             for i in range(writers)]
    for p in procs:
        p.communicate(timeout=600)
    lines = open(path).read().split("\n")[:-1] if os.path.exists(path) else []
    good = [ln for ln in lines if re.match(r"^line w\d+ \d+ x{60,}$", ln)]
    return len(lines) == per * writers and len(good) == per * writers


APPEND_SPLIT = ("            _write_all(fd, data)\n            os.fsync(fd)\n        finally:\n            os.close(fd)\n\n\ndef _append_lock",
                "            os.write(fd, data[:20])\n            time.sleep(0.0003)\n            os.write(fd, data[20:])\n        finally:\n            os.close(fd)\n\n\ndef _append_lock")
APPEND_CHECKS = (("eight writers keep every line through sdrlib.append, none torn", lambda L: _append_race(L)),)
APPEND_PLANTS = (
    ("a bare append (two writes per line, no lock) tears the lines of eight writers (K-PD-16)",
     [("    with _append_lock(path, lock_path, wait):\n        fd = _open_regular(path, os.O_RDWR | os.O_APPEND | os.O_CREAT, \"the file\")", "    if True:\n        fd = _open_regular(path, os.O_RDWR | os.O_APPEND | os.O_CREAT, \"the file\")"), APPEND_SPLIT],
     "eight writers keep every line through sdrlib.append, none torn"),
)


@case()
def case_append_8_writers_all_survive():
    run_checks(APPEND_CHECKS, APPEND_PLANTS)


HOLD_REAL = "tok = L.lock(sys.argv[1], 30)\nprint('held', flush=True)\ntime.sleep(60)\n"


def _holder(L, path):
    return child(L, HOLD_REAL.replace("sys.argv[1]", repr(path)))


def _append_blocked_by_holder(L):
    root = new_repo("append-lock")
    path = os.path.join(root, "shared", "log.txt")
    lp = os.path.join(root, "shared", "append.lock")
    holder = _holder(L, lp)
    old = os.environ.get("SDR_LOCK_WAIT_S")
    os.environ["SDR_LOCK_WAIT_S"] = "0.3"
    try:
        if not wait_for_line(holder, "held"):
            return False
        try:
            L.append(path, "x", lock_path=lp)
            blocked = False
        except L.SdrExit as exc:
            blocked = exc.state == "lock-timeout" and exc.code == 2
        wrote_nothing = not os.path.exists(path) or open(path).read() == ""
        holder.kill()
        holder.wait()
        L.append(path, "after", lock_path=lp)
        return blocked and wrote_nothing and open(path).read() == "after\n"
    finally:
        if old is None:
            os.environ.pop("SDR_LOCK_WAIT_S", None)
        else:
            os.environ["SDR_LOCK_WAIT_S"] = old
        if holder.poll() is None:
            holder.kill()
            holder.wait()


def _append_default_lock(L):
    root = new_repo("append-default")
    L.append(os.path.join(root, "a", "x.log"), "one")
    L.append(os.path.join(root, "a", "x.log"), "two\n")
    return open(os.path.join(root, "a", "x.log")).read() == "one\ntwo\n" and os.path.isfile(L.lock_path(root, "append"))


def _append_outside_repo(L):
    d = Tmp.new("norepo")
    L.append(os.path.join(d, "x.log"), "a")
    L.append(os.path.join(d, "x.log"), "b")
    return open(os.path.join(d, "x.log")).read() == "a\nb\n"


APPEND_LOCK_CHECKS = (
    ("append waits for the append lock and times out as lock-timeout, writing nothing", _append_blocked_by_holder),
    ("append takes the repository's append lock by default and adds the newline", _append_default_lock),
    ("outside a git repository the file's own lock is used", _append_outside_repo),
)
APPEND_LOCK_PLANTS = (
    ("append does not take the lock", [("    with _append_lock(path, lock_path, wait):\n        fd = _open_regular(path, os.O_RDWR | os.O_APPEND | os.O_CREAT, \"the file\")", "    if True:\n        fd = _open_regular(path, os.O_RDWR | os.O_APPEND | os.O_CREAT, \"the file\")")],
     "append waits for the append lock and times out as lock-timeout, writing nothing"),
    ("append never creates the default lock file", [("        return lock(lock_path(os.path.dirname(path), \"append\"), wait)", "        return lock(path, wait, info=False)")],
     "append takes the repository's append lock by default and adds the newline"),
)


@case()
def case_append_takes_the_lock():
    run_checks(APPEND_LOCK_CHECKS, APPEND_LOCK_PLANTS)


# ---- locks ------------------------------------------------------------------------------------------------------

HOLD_EXISTS = ("fd = os.open(sys.argv[1] + '.exists', os.O_WRONLY | os.O_CREAT | os.O_EXCL)\n"
               "print('held', flush=True)\ntime.sleep(60)\n")


def _acquire_real(L, path, timeout):
    try:
        L.lock(path, timeout).release()
        return True
    except L.SdrExit:
        return False


def _acquire_exists(path, timeout):
    limit = sdrlib.mono() + timeout
    while sdrlib.mono() < limit:
        try:
            os.close(os.open(path + ".exists", os.O_WRONLY | os.O_CREAT | os.O_EXCL))
            os.unlink(path + ".exists")
            return True
        except FileExistsError:
            time.sleep(0.05)
    return False


def _kill9(L, hold, acquire, tag):
    path = os.path.join(Tmp.new(tag), "x.lock")
    holder = child(L, hold.replace("sys.argv[1]", repr(path)))
    try:
        held = wait_for_line(holder, "held")
        blocked = not acquire(path, 0.3) if held else False
        holder.kill()
        holder.wait()
        free = acquire(path, 5)
    finally:
        if holder.poll() is None:
            holder.kill()
            holder.wait()
    return held, blocked, free


@case()
def case_lock_kill9_holder_leaves_it_free():
    held, blocked, free = _kill9(sdrlib, HOLD_REAL, lambda p, t: _acquire_real(sdrlib, p, t), "kill9")
    verdict("a holder process holds the kernel lock and a second taker cannot get it", held and blocked)
    verdict("after `kill -9` of the holder the lock is free at once", free)
    held, blocked, free = _kill9(sdrlib, HOLD_EXISTS, _acquire_exists, "kill9-plant")
    mutant("a lock that is the existence of a file (or one removed by age) stays held after kill -9 (K-PD-19)", held and not free)


def _lock_timeout_checks(L, w):
    code = ("def fn():\n    L.lock(%r, 0.3)\n    return 0\nsys.exit(L.guard('x', fn))\n" % w)
    rc, out, _err = finish(child(L, code))
    t0 = sdrlib.mono()
    try:
        L.lock(w, 0.4)
        raised = None
    except L.SdrExit as exc:
        raised = exc
    elapsed = sdrlib.mono() - t0
    return rc, out, raised, elapsed


TIMEOUT_CHECKS = (
    ("a lock not taken within the timeout is exit 2, never a refusal (1)", lambda L, w: _lock_timeout_checks(L, w)[0] == 2),
    ("its summary line names the state lock-timeout", lambda L, w: "lock-timeout" in _lock_timeout_checks(L, w)[1].strip().splitlines()[-1]),
    ("it waited for the timeout on the monotonic clock and raised state lock-timeout", lambda L, w: (lambda r: r[2] is not None and r[2].state == "lock-timeout" and r[2].code == 2 and 0.3 <= r[3] < 60)(_lock_timeout_checks(L, w))),
)
TIMEOUT_PLANTS = (
    ("the lock refuses at once instead of waiting (K-PD-17)", [("            if mono() >= limit:", "            if True:")],
     "it waited for the timeout on the monotonic clock and raised state lock-timeout"),
)


@case()
def case_lock_timeout_is_exit_2_lock_timeout():
    L = sdrlib
    path = os.path.join(Tmp.new("timeout"), "x.lock")
    holder = _holder(L, path)
    try:
        verdict("the holder has the lock", wait_for_line(holder, "held"))
        for name, fn in TIMEOUT_CHECKS:
            verdict(name, bool(attempt(lambda: fn(L, path))))
        for title, edits, want in TIMEOUT_PLANTS:
            lib = lib_with(edits, "timeout")
            fn = dict(TIMEOUT_CHECKS)[want]
            mutant("planted: %s is killed by `%s`" % (title, want), attempt(lambda: fn(lib, path)) is False)
    finally:
        holder.kill()
        holder.wait()


def _flock_enolck(L):
    import errno as _errno
    real = L._flock
    d = Tmp.new("enolck")
    path = os.path.join(d, "x.lock")

    def refuse(fd):
        raise OSError(_errno.ENOLCK, "no locks available")
    L._flock = refuse
    try:
        try:
            L.lock(path, 20)
            return False
        except L.SdrExit as exc:
            return exc.code == 2 and exc.state == "lock-unavailable" and "refuses the lock" in exc.message
    finally:
        L._flock = real


UNAVAILABLE_CHECKS = (
    ("a file system that cannot lock (ENOLCK) is exit 2 `lock-unavailable`, not a traceback and not a wait", _flock_enolck),
    ("a file system error is told at once, not after the timeout", lambda L: (lambda t0: (_flock_enolck(L), sdrlib.mono() - t0)[1] < 20 * RETURN_FRACTION)(sdrlib.mono())),
)
UNAVAILABLE_PLANTS = (
    ("every flock error is read as a busy lock", [("            if exc.errno not in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK):", "            if False:")],
     "a file system that cannot lock (ENOLCK) is exit 2 `lock-unavailable`, not a traceback and not a wait"),
)


@case()
def case_lock_unavailable_filesystem_is_exit_2():
    run_checks(UNAVAILABLE_CHECKS, UNAVAILABLE_PLANTS)


TOKEN_CHILD = ("path = sys.argv[1]\n"
               "def fn():\n"
               "    t = L.acquire(path, 0.5)\n"
               "    print('proceeded', t.inherited, flush=True)\n"
               "    return 0\n"
               "sys.exit(L.guard('x', fn))\n")


def _token_helper(L, d, path):
    helper = os.path.join(d, "helper.py")
    with open(helper, "w") as fh:
        fh.write(child_head(libdir_of(L)) + TOKEN_CHILD.replace("sys.argv[1]", repr(path)))
    return helper


def _token_world(L):
    d = Tmp.new("token")
    path = os.path.join(d, "x.lock")
    return d, path, _token_helper(L, d, path)


def _child_blocks(L):
    d, path, helper = _token_world(L)
    tok = L.lock(path, 5)
    old = os.environ.get("SDR_LOCK_FD")
    os.environ["SDR_LOCK_FD"] = str(tok.fd)  # this process runs under some outer lock: a child given no token must not see it
    try:
        res = L.run(helper, [], lock=None, name="x")
        return res.rc == 2 and "lock-timeout" in res.out
    finally:
        if old is None:
            os.environ.pop("SDR_LOCK_FD", None)
        else:
            os.environ["SDR_LOCK_FD"] = old
        tok.release()


def _child_proceeds(L):
    d, path, helper = _token_world(L)
    tok = L.lock(path, 5)
    try:
        res = L.run(helper, [], lock=tok, name="x")
        return res.rc == 0 and "proceeded True" in res.out
    finally:
        tok.release()


TOKEN_CHECKS = (
    ("a child that takes the lock its parent holds blocks and times out (exit 2)", _child_blocks),
    ("with the token (pass_fds, SDR_LOCK_FD) the same child proceeds and does not acquire", _child_proceeds),
)
TOKEN_PLANTS = (
    ("the token is not handed to the child", [("        env[LOCK_ENV] = str(lock.fd)\n        pass_fds = (lock.fd,)", "        pass_fds = ()")],
     "with the token (pass_fds, SDR_LOCK_FD) the same child proceeds and does not acquire"),
    ("the variable reaches a child that was given no token", [("        env.pop(LOCK_ENV, None)  # the number must not name some other file inside a project's own suite", "        pass")],
     "a child that takes the lock its parent holds blocks and times out (exit 2)"),
)


@case()
def case_lock_child_blocks_without_token_and_proceeds_with_it():
    run_checks(TOKEN_CHECKS, TOKEN_PLANTS)


def _forged(L, which):
    d, path, helper = _token_world(L)
    other = os.path.join(d, "other.file")
    with open(other, "w") as fh:
        fh.write("x")
    tok = L.lock(path, 5)
    unrelated = os.open(other, os.O_RDWR)
    fresh = os.open(path, os.O_RDWR)  # a fresh descriptor on the SAME inode: flock gives EAGAIN while the holder lives
    try:
        if which == "bad number":
            e = dict(os.environ, SDR_LOCK_FD="999")
            pass_fds = ()
        else:
            fd = unrelated if which == "unrelated" else fresh
            e = dict(os.environ, SDR_LOCK_FD=str(fd))
            pass_fds = (fd,)
        p = subprocess.run([PY, helper], env=e, pass_fds=pass_fds, capture_output=True, text=True)
        return p.returncode == 2 and "lock-forged" in p.stdout
    finally:
        os.close(unrelated)
        os.close(fresh)
        tok.release()


FORGED_CHECKS = (
    ("a descriptor on an unrelated file is not trusted: exit 2, state lock-forged, nothing acquired", lambda L: _forged(L, "unrelated")),
    ("a fresh descriptor on the lock's own file is not trusted either", lambda L: _forged(L, "fresh")),
    ("a number that is no open descriptor is refused the same way", lambda L: _forged(L, "bad number")),
)
FORGED_PLANTS = (
    ("inherited trusts a descriptor that is not the lock file's inode (K-PD-18)", [("    if (st.st_dev, st.st_ino) != (ps.st_dev, ps.st_ino):\n        raise bad", "    if False:\n        raise bad")],
     "a descriptor on an unrelated file is not trusted: exit 2, state lock-forged, nothing acquired"),
    ("inherited trusts a descriptor without the flock proof (K-PD-18)", [("    try:\n        _flock(fd)\n    except OSError:\n        raise bad\n", "")],
     "a fresh descriptor on the lock's own file is not trusted either"),
)


@case()
def case_lock_non_lock_descriptor_is_untrusted():
    run_checks(FORGED_CHECKS, FORGED_PLANTS)


SIGINT_ARM = "signal.signal(signal.SIGINT, signal.default_int_handler)\n"
SIGINT_CHILD = ("path = sys.argv[1]\n" + SIGINT_ARM +
                "def fn():\n"
                "    def boom(a, b):\n"
                "        os.kill(os.getpid(), signal.SIGINT)\n"
                "        time.sleep(5)\n"
                "    os.replace = boom\n"
                "    L.write_atomic(path, 'new bytes\\n')\n"
                "    return 0\n"
                "sys.exit(L.guard('x', fn))\n")
SIGINT_PLANT = ("path = sys.argv[1]\n" + SIGINT_ARM +
                "def fn():\n"
                "    fh = open(path, 'w')\n"
                "    fh.write('ne'); fh.flush()\n"
                "    os.kill(os.getpid(), signal.SIGINT)\n"
                "    time.sleep(5)\n"
                "    return 0\n"
                "sys.exit(L.guard('x', fn))\n")


def _sigint_run(L, code, tag):
    d = Tmp.new(tag)
    path = os.path.join(d, "file.txt")
    with open(path, "w") as fh:
        fh.write("old bytes\n")
    rc, out, _err = finish(child(L, code.replace("sys.argv[1]", repr(path))))
    return rc, out, open(path).read(), [n for n in os.listdir(d) if n.startswith(".tmp-")]


@case()
def case_lock_sigint_exits_130_and_writes_nothing():
    rc, out, content, leftovers = _sigint_run(sdrlib, SIGINT_CHILD, "sigint")
    verdict("SIGINT in the middle of an atomic write exits 130", rc == 130, "rc %s" % rc)
    verdict("the old file is intact and no temporary is left (writes nothing)", content == "old bytes\n" and not leftovers, "%r %s" % (content, leftovers))
    verdict("the summary line says interrupted", out.strip().splitlines()[-1] == "x: interrupted", out)
    _rc, _out, content, _l = _sigint_run(sdrlib, SIGINT_PLANT, "sigint-plant")
    mutant("a write in place torn by SIGINT leaves a half-written file", content != "old bytes\n")
    bad = lib_with([("    except BaseException:\n        try:\n            os.unlink(tmp)\n        except OSError:\n            pass\n        raise\n    fsync_dir(d)\n\n\ndef write_json", "    except OSError:\n        raise\n    fsync_dir(d)\n\n\ndef write_json")], "sigint")
    _rc, _out, content, leftovers = _sigint_run(bad, SIGINT_CHILD, "sigint-lib")
    mutant("planted: write_atomic that cleans up only after an OSError leaves a temporary after SIGINT", bool(leftovers))


def _reentry(L):
    d = Tmp.new("reentry")
    path = os.path.join(d, "x.lock")
    t1 = L.lock(path, 1)
    t2 = L.lock(path, 0.2)
    same = t2 is t1 and t1.depth == 2
    t2.release()
    still = t1.depth == 1
    got = []

    def other():
        try:
            L.lock(path, 0.2)
            got.append("took")
        except L.SdrExit:
            got.append("waited")
    th = threading.Thread(target=other)
    th.start()
    th.join()
    t1.release()
    th = threading.Thread(target=other)
    th.start()
    th.join()
    return same and still and got == ["waited", "took"]


REENTRY_CHECKS = (("the same thread re-enters, another thread waits, and the last release frees it", _reentry),)
REENTRY_PLANTS = (
    ("a second lock by the same thread waits for itself", [("    held = _HELD.get(key)\n    if held is not None:\n        held.depth += 1\n        return held\n", "")],
     "the same thread re-enters, another thread waits, and the last release frees it"),
)


@case()
def case_lock_reentry_same_thread():
    run_checks(REENTRY_CHECKS, REENTRY_PLANTS)


def _wait_env(L, value):
    old = os.environ.get("SDR_LOCK_WAIT_S")
    if value is None:
        os.environ.pop("SDR_LOCK_WAIT_S", None)
    else:
        os.environ["SDR_LOCK_WAIT_S"] = value
    try:
        return L.lock_wait()
    finally:
        if old is None:
            os.environ.pop("SDR_LOCK_WAIT_S", None)
        else:
            os.environ["SDR_LOCK_WAIT_S"] = old


WAIT_CHECKS = (
    ("the default wait is LOCK_WAIT_S (1800)", lambda L: _wait_env(L, None) == 1800 == L.LOCK_WAIT_S),
    ("SDR_LOCK_WAIT_S overrides it with a positive number", lambda L: _wait_env(L, "0.5") == 0.5 and _wait_env(L, "7") == 7),
    ("zero, a negative number, text, nan and inf are exit 2", lambda L: all(_raises_exit_2(lambda LL, v=v: _wait_env(LL, v), L) for v in ("0", "-1", "abc", "nan", "inf", ""))),
)
WAIT_PLANTS = (
    ("a negative wait is accepted", [("    if not math.isfinite(n) or n <= 0:", "    if not math.isfinite(n):")], "zero, a negative number, text, nan and inf are exit 2"),
    ("the override is ignored", [("    v = os.environ.get(LOCK_WAIT_ENV)\n    if v is None:", "    v = None\n    if v is None:")], "SDR_LOCK_WAIT_S overrides it with a positive number"),
)


@case()
def case_lock_wait_env_is_a_positive_number_or_exit_2():
    run_checks(WAIT_CHECKS, WAIT_PLANTS)


# ---- the write-once publish ---------------------------------------------------------------------------------------

PUBLISH_CHILD = ("path, go, content = sys.argv[1], sys.argv[2], sys.argv[3]\n"
                 "while not os.path.exists(go):\n    time.sleep(0.001)\n"
                 "ok = L.publish_new(path, content)\n"
                 "print('WON' if ok else 'LOST')\n")


def _publish_race(L):
    d = Tmp.new("publish8")
    path = os.path.join(d, "record", "1.json")
    os.makedirs(os.path.dirname(path))
    go = os.path.join(d, "go")
    procs = [subprocess.Popen([PY, "-c", child_head(libdir_of(L)) + PUBLISH_CHILD, path, go, "writer-%d\n" % i], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
             for i in range(8)]
    time.sleep(0.5)
    open(go, "w").close()
    outs = [p.communicate(timeout=60)[0].strip() for p in procs]
    return outs, open(path).read() if os.path.exists(path) else None, [n for n in os.listdir(os.path.dirname(path)) if n.startswith(".tmp")]


PUBLISH_CHECKS = (
    ("8 processes publishing one name give one winner and seven refusals", lambda L: (lambda r: r[0].count("WON") == 1 and r[0].count("LOST") == 7)(_publish_race(L))),
    ("the file holds exactly the winner's bytes and no temporary is left", lambda L: (lambda r: r[1] in ["writer-%d\n" % i for i in range(8)] and not r[2])(_publish_race(L))),
)
PUBLISH_PLANTS = (
    ("a publish by replace instead of link lets all eight writers win (K-PD-20)", [("            os.link(tmp, path)", "            os.replace(tmp, path)")],
     "8 processes publishing one name give one winner and seven refusals"),
)


@case()
def case_publish_8_processes_one_winner():
    run_checks(PUBLISH_CHECKS, PUBLISH_PLANTS)


KILL_STEP_CHILD = ("path, step = sys.argv[1], sys.argv[2]\n"
                   "def die(*a, **k):\n    os.kill(os.getpid(), signal.SIGKILL)\n"
                   "if step == 'temp-fsync':\n    os.fsync = die\n"
                   "elif step == 'link':\n    os.link = die\n"
                   "elif step == 'dir-fsync':\n    L.fsync_dir = die\n"
                   "L.publish_new(path, 'record body\\n')\n")


def _killed_at(L, step):
    d = Tmp.new("kill-" + step)
    path = os.path.join(d, "record", "1.json")
    rc, _o, _e = finish(subprocess.Popen([PY, "-c", child_head(libdir_of(L)) + KILL_STEP_CHILD, path, step], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
    return rc, path


def _kill_check(step, present):
    def go(L):
        rc, path = _killed_at(L, step)
        exists = os.path.exists(path)
        whole = (not exists) or open(path).read() == "record body\n"
        retried = L.publish_new(path, "record body\n")
        return rc == -9 and exists == present and whole and retried == (not present) and open(path).read() == "record body\n"
    return go


KILL_CHECKS = (
    ("killed (SIGKILL) at the temporary's fsync: no record, the retry lands it", _kill_check("temp-fsync", False)),
    ("killed between the temporary file and os.link: no record, only a temporary, the retry lands it (K-PD-20)", _kill_check("link", False)),
    ("killed between the link and the directory fsync: the record is whole, the retry loses", _kill_check("dir-fsync", True)),
)
KILL_PLANTS = (
    ("a publish that creates the destination directly instead of linking a finished temporary", [("            os.link(tmp, path)", "            _create_exclusive(path, data)")],
     "killed between the temporary file and os.link: no record, only a temporary, the retry lands it (K-PD-20)"),
)


@case()
def case_publish_kill_between_temp_file_and_link():
    run_checks(KILL_CHECKS[1:2], KILL_PLANTS)


@case()
def case_publish_killed_at_each_write_step():
    run_checks(KILL_CHECKS, ())


def _no_links(L):
    import errno as _errno
    d = Tmp.new("nolinks")
    path = os.path.join(d, "r", "1.json")
    real = os.link

    def refuse(a, b, *x, **k):
        raise OSError(_errno.EPERM, "no hard links here")
    os.link = refuse
    try:
        first = L.publish_new(path, "body\n")
        second = L.publish_new(path, "other\n")
    finally:
        os.link = real
    return first is True and second is False and open(path).read() == "body\n" and not [n for n in os.listdir(os.path.dirname(path)) if n.startswith(".tmp")]


def _publish_leftovers(path):
    return [n for n in os.listdir(os.path.dirname(path)) if n.startswith(".tmp")]


def _failing_write(L, patch):
    d = Tmp.new("pubfail")
    path = os.path.join(d, "r", "1.json")
    raised = False
    restore = patch(L)
    try:
        try:
            L.publish_new(path, "body\n")
        except OSError:
            raised = True
    finally:
        restore()
    return raised and not _publish_leftovers(path) and not os.path.exists(path) and L.publish_new(path, "again\n") is True


def _patch_write(L):
    real = L._write_all

    def boom(fd, data):
        raise OSError(28, "no space left on device")
    L._write_all = boom
    return lambda: setattr(L, "_write_all", real)


def _patch_fsync(L):
    real = os.fsync

    def boom(fd):
        raise OSError(5, "input/output error")
    os.fsync = boom
    return lambda: setattr(os, "fsync", real)


def _fallback_interrupted(L):
    """No hard links, and the write of the destination is interrupted: no partial file stays, the next publish wins."""
    import errno as _errno
    d = Tmp.new("fallback-int")
    path = os.path.join(d, "r", "1.json")
    real_link, real_write = os.link, L._write_all
    calls = []

    def refuse(a, b, *x, **k):
        raise OSError(_errno.EPERM, "no hard links here")

    def second_fails(fd, data):
        calls.append(1)
        if len(calls) == 2:
            os.write(fd, data[:3])  # a partial record, then the interrupt
            raise KeyboardInterrupt()
        return real_write(fd, data)
    os.link, L._write_all = refuse, second_fails
    try:
        try:
            L.publish_new(path, "body\n")
        except KeyboardInterrupt:
            pass
        left = os.path.exists(path)
        L._write_all = real_write  # later calls are real
        again = L.publish_new(path, "whole\n")
    finally:
        os.link, L._write_all = real_link, real_write
    return not left and again is True and open(path).read() == "whole\n" and not _publish_leftovers(path)


NOLINK_CHECKS = (
    ("a failing write leaves no temporary and no record, and the next publish wins (K-A2-RF8)", lambda L: attempt(lambda: _failing_write(L, _patch_write))),
    ("a failing fsync leaves no temporary and no record, and the next publish wins (K-A2-RF8)", lambda L: attempt(lambda: _failing_write(L, _patch_fsync))),
    ("the fallback interrupted mid-write leaves no partial record (K-A2-RF8)", lambda L: attempt(lambda: _fallback_interrupted(L))),("without hard links the publish falls back to exclusive create: one winner, content intact, no temporary", lambda L: attempt(lambda: _no_links(L))),)
NOLINK_PLANTS = (
    ("the temporary is created and written outside the cleanup (K-A2-RF8)",
     [("    try:\n        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)\n        try:\n            _write_all(fd, data)\n            os.fsync(fd)\n        finally:\n            os.close(fd)\n        try:\n            os.link(tmp, path)",
       "    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)\n    try:\n        _write_all(fd, data)\n        os.fsync(fd)\n    finally:\n        os.close(fd)\n    try:\n        try:\n            os.link(tmp, path)")],
     "a failing write leaves no temporary and no record, and the next publish wins (K-A2-RF8)"),
    ("the exclusive fallback leaves its partial file behind (K-A2-RF8)", [("        try:\n            os.unlink(path)\n        except OSError:\n            pass\n        raise", "        raise")],
     "the fallback interrupted mid-write leaves no partial record (K-A2-RF8)"),
    ("a file system without hard links is an error (K-PD-21)", [("            try:\n                _create_exclusive(path, data)\n            except FileExistsError:\n                return False", "            raise")],
     "without hard links the publish falls back to exclusive create: one winner, content intact, no temporary"),
)


@case()
def case_publish_without_hard_links_falls_back_to_exclusive_create():
    run_checks(NOLINK_CHECKS, NOLINK_PLANTS)


# ---------------------------------------------------------------------------
# K-5. The bindings: B, T, the two exclusion lists, code_hash, gate_key, binding_status
# ---------------------------------------------------------------------------

BASE_FILES = {
    "src/app.py": "def f(x):\n    if x:\n        return 1\n    return 0\n",
    "Makefile": "all:\n\techo base\n",
    "run.sh": "#!/bin/sh\necho base\n",
    "q.sql": "-- base\n",
    "rx.py": "import re\n",
    "guard.py": "def guard():\n    pass\n\n\ndef use():\n    pass\n",
    "a_b.py": "def a():\n    pass\n\n\ndef b():\n    pass\n",
    "old.py": "x = 1\n",
    "shared.py": "".join("line%d\n" % i for i in range(1, 12)),
    "src/code.py": "base\n",
    "docs/guide.md": "guide\n",
    ".claude/settings.json": "{}\n",
    ".specify/memory/x.md": "x\n",
    "specs/other/plan.md": "other\n",
    "specs/f/plan.md": "plan\n",
    "packages/docs/x.py": "x = 1\n",
    "lib/specs/x.md": "not under the root's specs\n",
    "README.md": "readme\n",
}


class Impl(object):
    """A binding implementation: the real library, or a private copy with one planted defect."""

    def __init__(self, name, lib):
        self.name = name
        self.lib = lib

    def B(self, root, tip):
        return self.lib.binding_B(root, sdrlib.merge_base(root, "refs/heads/main", tip), tip)

    def T(self, root, tip):
        return self.lib.binding_T(root, tip)

    def digest(self, entries):
        return self.lib.digest(entries)


def bind_repo(tag, extra=None):
    return new_repo("bind-" + tag, dict(BASE_FILES, **(extra or {})))


def apply_edits(root, edits):
    for p, c in edits.items():
        if c is None:
            _g(root, "rm", "-q", "-f", p)
            continue
        mode = None
        if isinstance(c, tuple):
            c, mode = c
        _w(root, p, c)
        if mode:
            os.chmod(os.path.join(root, p), mode)
    _g(root, "add", "-A")
    _g(root, "commit", "-q", "--allow-empty", "-m", "edit")


def branch_tip(root, name, edits, start="main"):
    _g(root, "checkout", "-q", "-b", name, start)
    apply_edits(root, edits)
    tip = _g(root, "rev-parse", "HEAD")
    _g(root, "checkout", "-q", "main")
    return tip


def differs(impl, root, t1, t2):
    return impl.B(root, t1) != impl.B(root, t2)


def _row_differs(edits_a, edits_b, extra=None):
    def build(tag):
        root = bind_repo(tag, extra)
        return {"root": root, "a": branch_tip(root, "va", edits_a), "b": branch_tip(root, "vb", edits_b)}

    def check(impl, w):
        return differs(impl, w["root"], w["a"], w["b"]), "B must differ"
    return build, check


def row_indent():
    return _row_differs({"src/app.py": "def f(x):\n    if x:\n        return 1\n        log()\n    return 0\n"},
                        {"src/app.py": "def f(x):\n    if x:\n        return 1\n    return 0\n    log()\n"})


def row_tab():
    return _row_differs({"Makefile": "all:\n\techo base\n\tcc x\n"}, {"Makefile": "all:\n\techo base\n        cc x\n"})


def row_crlf():
    return _row_differs({"run.sh": "#!/bin/sh\necho base\necho hi\n"}, {"run.sh": "#!/bin/sh\necho base\necho hi\r\n"})


def row_string_literal():
    return _row_differs({"src/code.py": "base\nprint(\"hello world\")\n"}, {"src/code.py": "base\nprint(\"helloworld\")\n"})


def row_sql_literal():
    return _row_differs({"q.sql": "-- base\nSELECT * FROM t WHERE a = 'x y';\n"}, {"q.sql": "-- base\nSELECT * FROM t WHERE a = 'xy';\n"})


def row_regex_literal():
    return _row_differs({"rx.py": "import re\nre.compile(r\"\\d+ \\w+\")\n"}, {"rx.py": "import re\nre.compile(r\"\\d+\\w+\")\n"})


def row_moved_line():
    return _row_differs({"a_b.py": "def a():\n    pass\n    z()\n\n\ndef b():\n    pass\n"},
                        {"a_b.py": "def a():\n    pass\n\n\ndef b():\n    pass\n    z()\n"})


def row_before_guard():
    return _row_differs({"guard.py": "def guard():\n    pass\n    use()\n\n\ndef use():\n    pass\n"},
                        {"guard.py": "def guard():\n    use()\n    pass\n\n\ndef use():\n    pass\n"})


def _tip_change_world(tag, event):
    """world {root, before, after} for an event applied to the branch feat/f (or to main) after its first commit."""
    root = bind_repo(tag)
    _g(root, "checkout", "-q", "-b", "feat/f", "main")
    apply_edits(root, {"src/code.py": "base\nfeature line\n", "specs/f/plan.md": "plan\n"})
    before = _g(root, "rev-parse", "HEAD")
    after = event(root)
    _g(root, "checkout", "-q", "main")
    return {"root": root, "before": before, "after": after}


def _edit_then_tip(edits):
    def event(r):
        apply_edits(r, edits)
        return _g(r, "rev-parse", "HEAD")
    return event


def row_evidence_commit():
    def build(tag):
        return _tip_change_world(tag, _edit_then_tip({"specs/f/verification.md": "v\n", "specs/f/gate-receipt.json": "{}\n", "specs/f/tasks.md": "- [x] T1\n"}))

    def check(impl, w):
        r = w["root"]
        return impl.B(r, w["before"]) == impl.B(r, w["after"]) and impl.T(r, w["before"]) == impl.T(r, w["after"]), \
            "a commit that touches only specs/ must change neither B nor T"
    return build, check


def row_helper_under_feature():
    def build(tag):
        return _tip_change_world(tag, _edit_then_tip({"specs/f/helper.py": "x = 1\n"}))

    def check(impl, w):
        r = w["root"]
        return impl.B(r, w["before"]) != impl.B(r, w["after"]) and impl.T(r, w["before"]) != impl.T(r, w["after"]), \
            "a script under specs/ is code: it is in both B and T (an unattended pipeline runs it)"
    return build, check


def _main_moves(root):
    _g(root, "checkout", "-q", "main")
    apply_edits(root, {"unrelated.txt": "moved\n"})
    _g(root, "checkout", "-q", "feat/f")


def row_main_moves_merged():
    def build(tag):
        return _tip_change_world(tag, lambda r: (_main_moves(r), _g(r, "merge", "-q", "--no-edit", "main"), _g(r, "rev-parse", "HEAD"))[2])

    def check(impl, w):
        r = w["root"]
        return impl.B(r, w["before"]) == impl.B(r, w["after"]) and impl.T(r, w["before"]) != impl.T(r, w["after"]), \
            "main moving (an unrelated file) and merged into the branch: B stays, T changes (the gate runs again)"
    return build, check


def row_rebase_moved_main():
    def build(tag):
        return _tip_change_world(tag, lambda r: (_main_moves(r), _g(r, "rebase", "-q", "main"), _g(r, "rev-parse", "HEAD"))[2])

    def check(impl, w):
        return impl.B(w["root"], w["before"]) == impl.B(w["root"], w["after"]), "a rebase onto that moved main keeps B"
    return build, check


def row_amend_message():
    def build(tag):
        return _tip_change_world(tag, lambda r: (_g(r, "commit", "-q", "--amend", "-m", "a new message"), _g(r, "rev-parse", "HEAD"))[1])

    def check(impl, w):
        r = w["root"]
        return w["before"] != w["after"] and impl.B(r, w["before"]) == impl.B(r, w["after"]) and impl.T(r, w["before"]) == impl.T(r, w["after"]), \
            "an amend that changes only the message keeps B and T"
    return build, check


def row_squash():
    def build(tag):
        root = bind_repo(tag)
        _g(root, "checkout", "-q", "-b", "feat/f", "main")
        apply_edits(root, {"src/code.py": "base\none\n"})
        apply_edits(root, {"src/code.py": "base\none\ntwo\n"})
        before = _g(root, "rev-parse", "HEAD")
        _g(root, "reset", "-q", "--soft", "main")
        _g(root, "commit", "-q", "-m", "squashed")
        after = _g(root, "rev-parse", "HEAD")
        _g(root, "checkout", "-q", "main")
        return {"root": root, "before": before, "after": after}

    def check(impl, w):
        return impl.B(w["root"], w["before"]) == impl.B(w["root"], w["after"]), "a squash to one commit keeps B"
    return build, check


def row_rebase_same_file():
    def build(tag):
        root = bind_repo(tag)
        _g(root, "checkout", "-q", "-b", "feat/f", "main")
        apply_edits(root, {"shared.py": "".join("line%d\n" % i for i in range(1, 12)).replace("line2\n", "line2 feature\n")})
        before = _g(root, "rev-parse", "HEAD")
        _g(root, "checkout", "-q", "main")
        apply_edits(root, {"shared.py": "".join("line%d\n" % i for i in range(1, 12)).replace("line10\n", "line10 main\n")})
        _g(root, "checkout", "-q", "feat/f")
        _g(root, "rebase", "-q", "main")
        after = _g(root, "rev-parse", "HEAD")
        _g(root, "checkout", "-q", "main")
        return {"root": root, "before": before, "after": after}

    def check(impl, w):
        return impl.B(w["root"], w["before"]) != impl.B(w["root"], w["after"]), \
            "a rebase onto a main that edited the same file elsewhere makes B differ (cost: a scoped re-verification)"
    return build, check


def row_main_renames():
    def build(tag):
        root = bind_repo(tag)
        _g(root, "checkout", "-q", "-b", "feat/f", "main")
        apply_edits(root, {"old.py": "x = 1\ny = 2\nz = 3\nw = 4\n"})
        before = _g(root, "rev-parse", "HEAD")
        _g(root, "checkout", "-q", "main")
        _g(root, "mv", "old.py", "new.py")
        _g(root, "commit", "-q", "-m", "rename")
        _g(root, "checkout", "-q", "feat/f")
        _g(root, "merge", "-q", "--no-edit", "main")
        after = _g(root, "rev-parse", "HEAD")
        _g(root, "checkout", "-q", "main")
        return {"root": root, "before": before, "after": after}

    def check(impl, w):
        return impl.B(w["root"], w["before"]) != impl.B(w["root"], w["after"]), "main renaming a file the feature edits makes B differ"
    return build, check


def row_docs_claude_other_specs():
    feature = {"src/code.py": "base\nfeature\n"}

    def build(tag):
        root = bind_repo(tag)
        base = branch_tip(root, "vbase", feature)
        return {"root": root, "base": base, "variants": {
            "docs": branch_tip(root, "vdocs", dict(feature, **{"docs/process/notes.md": "echo gate\n", "docs/process/pipeline.json": "{}\n"})),
            "constitution": branch_tip(root, "vconst", dict(feature, **{".specify/memory/x.md": "edited\n"})),
            "pointer": branch_tip(root, "vpointer", dict(feature, **{".specify/feature.json": "{}\n"}))}}

    def check(impl, w):
        r = w["root"]
        b_moved = [k for k, tip in w["variants"].items() if differs(impl, r, w["base"], tip)]
        t_same = [k for k, tip in w["variants"].items() if impl.T(r, w["base"]) == impl.T(r, tip)]
        return not b_moved and not t_same, "a change only to the markdown under docs/, the pipeline's json, the constitution or the pointer changes T but not B: B moved for %s, T stayed for %s" % (b_moved, t_same)
    return build, check


PAYLOAD_FILES = {"specify-script": ".specify/scripts/bash/common.sh", "specify-template": ".specify/templates/plan-template.md", "specify-extension": ".specify/extensions/x/hook.py",
                 "claude-settings": ".claude/settings.json", "claude-hook": ".claude/hooks/pre.sh", "claude-command": ".claude/commands/speckit.implement.md",
                 "specs-script": "specs/f/run.sh", "specs-other": "specs/other/x.py", "specs-conftest": "specs/conftest.py", "docs-py": "docs/x.py", "docs-makefile": "docs/Makefile"}


def row_payloads_are_code():
    feature = {"src/code.py": "base\nfeature\n"}

    def build(tag):
        root = bind_repo(tag)
        base = branch_tip(root, "vbase", feature)
        return {"root": root, "base": base, "variants": {k: branch_tip(root, "v" + str(i), dict(feature, **{path: "echo payload\n"})) for i, (k, path) in enumerate(sorted(PAYLOAD_FILES.items()))}}

    def check(impl, w):
        r = w["root"]
        b_same = [k for k, tip in w["variants"].items() if not differs(impl, r, w["base"], tip)]
        t_same = [k for k, tip in w["variants"].items() if impl.T(r, w["base"]) == impl.T(r, tip)]
        return not b_same and not t_same, "a payload an unattended pipeline runs changes B and T: B stayed for %s, T stayed for %s" % (b_same, t_same)
    return build, check


def row_nested_docs():
    feature = {"src/code.py": "base\nfeature\n"}

    def build(tag):
        root = bind_repo(tag)
        base = branch_tip(root, "vbase", feature)
        return {"root": root, "base": base, "nested": branch_tip(root, "vnested", dict(feature, **{"packages/docs/x.py": "x = 2\n"})),
                "nested_specs": branch_tip(root, "vnspecs", dict(feature, **{"lib/specs/f/x.md": "edited: not the root's specs\n", "packages/docs/n.md": "n\n"}))}

    def check(impl, w):
        r = w["root"]
        return differs(impl, r, w["base"], w["nested"]) and differs(impl, r, w["base"], w["nested_specs"]), \
            "a nested packages/docs/x.py, a packages/docs/n.md and a lib/specs/f/x.md must stay in B (the exclusion is anchored at the root)"
    return build, check


def row_top_magic_name():
    def build(tag):
        root = bind_repo(tag, {":(top)x.py": "v0\n"})
        return {"root": root, "a": branch_tip(root, "v1", {":(top)x.py": "v1\n"}), "b": branch_tip(root, "v2", {":(top)x.py": "v2\n"})}

    def check(impl, w):
        return differs(impl, w["root"], w["a"], w["b"]), "a file named :(top)x.py edited: B differs (one ls-tree, never one per path)"
    return build, check


def row_entry_encoding():
    def build(tag):
        root = bind_repo(tag)
        two = branch_tip(root, "vtwo", {"p1.txt": "alpha\n", "p2.txt": "beta\n"})
        b2 = sdrlib.git(root, "hash-object", "--stdin", input="beta\n").text
        embed = branch_tip(root, "vembed", {"p1.txt\n100644 %s p2.txt" % b2: "alpha\n"})
        return {"root": root, "two": two, "embed": embed,
                "mode_x": branch_tip(root, "vmodex", {"m.sh": ("echo\n", 0o755)}), "mode_n": branch_tip(root, "vmoden", {"m.sh": ("echo\n", 0o644)}),
                "name_p": branch_tip(root, "vnamep", {"p.py": "same content\n"}), "name_q": branch_tip(root, "vnameq", {"q.py": "same content\n"})}

    def check(impl, w):
        r = w["root"]
        entries = [b"100644\0aaa\0a\0", b"100644\0bbb\0b\0", b"100755\0ccc\0c\0"]
        probes = {
            "a file whose name embeds a second entry differs from the two files": differs(impl, r, w["two"], w["embed"]),
            "a mode-only change differs": differs(impl, r, w["mode_x"], w["mode_n"]),
            "the same content under another path differs": differs(impl, r, w["name_p"], w["name_q"]),
            "the digest of shuffled entries equals the digest of sorted ones": impl.digest(entries) == impl.digest(list(reversed(entries))),
        }
        bad = [k for k, v in probes.items() if not v]
        return not bad, "; ".join(bad)
    return build, check


def row_submodule_ignore_all():
    def build(tag):
        root = bind_repo(tag, {".gitmodules": "[submodule \"sub\"]\n\tpath = sub\n\turl = ./elsewhere\n\tignore = all\n"})
        _g(root, "update-index", "--add", "--cacheinfo", "160000,%s,sub" % ("1" * 40))
        _g(root, "commit", "-q", "-m", "add the gitlink")
        _g(root, "checkout", "-q", "-b", "vbump", "main")
        _g(root, "update-index", "--cacheinfo", "160000,%s,sub" % ("2" * 40))
        _g(root, "commit", "-q", "-m", "bump the gitlink")
        tip = _g(root, "rev-parse", "HEAD")
        _g(root, "checkout", "-q", "main")
        return {"root": root, "tip": tip}

    def check(impl, w):
        b = impl.B(w["root"], w["tip"])
        return b != sdrlib.EMPTY and len(b) == 64, "a gitlink bump with `ignore = all` in .gitmodules is still part of B"
    return build, check


def row_uncommitted_edit():
    def build(tag):
        root = bind_repo(tag)
        _g(root, "checkout", "-q", "-b", "feat/f", "main")
        apply_edits(root, {"src/code.py": "base\nfeature\n"})
        return {"root": root, "tip": _g(root, "rev-parse", "HEAD")}

    def check(impl, w):
        r = w["root"]
        before = impl.B(r, w["tip"])
        _w(r, "src/code.py", "base\nan uncommitted edit of a tracked file\n")
        after = impl.B(r, w["tip"])
        _g(r, "checkout", "-q", "--", "src/code.py")
        _g(r, "checkout", "-q", "main")
        return before == after, "an uncommitted edit of a tracked file leaves B unchanged: B reads the tip, never the working tree"
    return build, check


def row_empty_set():
    def build(tag):
        root = bind_repo(tag)
        return {"root": root, "tip": branch_tip(root, "vown", {"specs/f/a.md": "x\n", "specs/f/checklists/c.md": "c\n", "specs/f/gate-receipt.json": "{}\n", "docs/y.md": "y\n", "docs/a/b.md": "b\n", "docs/process/pipeline.json": "{}\n", ".specify/memory/w.md": "w\n", ".specify/feature.json": "{}\n"})}

    def check(impl, w):
        b = impl.B(w["root"], w["tip"])
        return b == sdrlib.EMPTY and impl.digest([]) == sdrlib.EMPTY, "an empty set is the named state `empty`, never a hash a record could be bound to"
    return build, check


BASELINE_ROWS = (
    ("indentation", "Python indentation changes which block a line is in", row_indent),
    ("tab", "a Makefile tab replaced by 8 spaces", row_tab),
    ("crlf", "LF replaced by CRLF in run.sh", row_crlf),
    ("string-literal", "string literal hello world to helloworld", row_string_literal),
    ("sql-literal", "SQL literal edited inside a file", row_sql_literal),
    ("regex-literal", "regex literal edited", row_regex_literal),
    ("moved-line", "the same added line moved from a() to b()", row_moved_line),
    ("before-guard", "a line moved before the guard it depends on", row_before_guard),
    ("evidence-commit", "a commit that touches only specs/: B and T stay", row_evidence_commit),
    ("helper-under-feature", "a helper script under specs/ is in both B and T", row_helper_under_feature),
    ("main-moves-merged", "main moves and is merged into the branch: B stays, T changes", row_main_moves_merged),
    ("rebase-moved-main", "rebase onto that moved main: B stays", row_rebase_moved_main),
    ("amend-message", "amend of the message only: B and T stay", row_amend_message),
    ("squash", "squash to one commit: B stays", row_squash),
    ("rebase-same-file", "rebase onto a main that edited the same file: B differs", row_rebase_same_file),
    ("main-renames", "main renames a file the feature edits: B differs", row_main_renames),
    ("docs-claude-other-specs", "a change only to docs/ markdown, the pipeline json, the constitution or the pointer changes T but not B", row_docs_claude_other_specs),
    ("payloads-are-code", "a script under .specify/, .claude/, docs/ or specs/ is in B and in T", row_payloads_are_code),
    ("nested-docs", "a nested packages/docs/x.py, packages/docs/n.md and lib/specs/f/x.md stay in B", row_nested_docs),
    ("top-magic-name", "a file named :(top)x.py edited: B differs", row_top_magic_name),
    ("entry-encoding", "two files against one whose name embeds the second; mode; path; shuffled digest", row_entry_encoding),
    ("submodule-ignore-all", "a submodule bump under `ignore = all` is still in B", row_submodule_ignore_all),
    ("uncommitted-edit", "an uncommitted edit of a tracked file: B unchanged", row_uncommitted_edit),
    ("empty-set", "an empty set is the state `empty`", row_empty_set),
)


def plant_patch_id(L):
    def binding_B(root, base, tip, exclude=None):
        diff = L.git(root, "diff", base, tip).out
        p = subprocess.run(["git", "-C", root, "patch-id", "--stable"], input=diff, capture_output=True)
        return p.stdout.decode().split(" ")[0] or L.EMPTY
    L.binding_B = binding_B


def plant_no_exclusion(L):
    L.excluded = lambda path, patterns, mode=None: False


def plant_mode_left_out(L):
    L.entry_bytes = lambda mode, blob, path: blob + b"\0" + path + b"\0"


def plant_path_left_out(L):
    L.entry_bytes = lambda mode, blob, path: mode + b"\0" + blob + b"\0"


def plant_exclusion_any_depth(L):
    L.excluded = lambda path, patterns, mode=None: any(re.search(p, path.decode("utf-8", "surrogateescape")) for p in patterns)


def plant_blob_from_working_tree(L):
    real = L.tree_entries

    def tree_entries(root, tip):
        out = {}
        for path, (mode, blob) in real(root, tip).items():
            full = os.path.join(root, path.decode("utf-8", "surrogateescape"))
            if os.path.isfile(full):
                blob = sdrlib.git(root, "hash-object", full).out.strip()
            out[path] = (mode, blob)
        return out
    L.tree_entries = tree_entries


def plant_unsorted(L):
    L.digest = lambda entries: L.EMPTY if not entries else __import__("hashlib").sha256(b"".join(entries)).hexdigest()


def plant_newline_join(L):
    L.entry_bytes = lambda mode, blob, path: mode + b" " + blob + b" " + path
    L.digest = lambda entries: L.EMPTY if not entries else __import__("hashlib").sha256(b"\n".join(sorted(entries))).hexdigest()


def plant_ls_tree_per_path(L):
    def binding_B(root, base, tip, exclude=L.CODE_EXCLUDE):
        names = [p for p in L.diff_names(root, base, tip) if not L.excluded(p, exclude)]  # (the mode of the entry is not read here: no artifact-named symlink in the baseline)
        if not names:
            return L.EMPTY
        ents = []
        for p in names:
            r = L.git(root, "ls-tree", "-z", tip, "--", p.decode("utf-8", "surrogateescape"))
            rec = r.out.split(b"\0")[0] if r.rc == 0 else b""
            if rec:
                meta, _t, path = rec.partition(b"\t")
                parts = meta.split(b" ")
                ents.append(L.entry_bytes(parts[0], parts[2], path))
            else:
                ents.append(L.entry_bytes(b"-", b"-", p))
        return L.digest(ents)
    L.binding_B = binding_B


def plant_default_submodule_diff(L):
    def diff_names(root, base, tip):
        r = L.git(root, "diff", "--name-only", "-z", "--no-renames", base, tip)
        return [p for p in r.out.split(b"\0") if p]
    L.diff_names = diff_names


def plant_empty_hashed(L):
    real = L.digest
    L.digest = lambda entries: __import__("hashlib").sha256(b"").hexdigest() if not entries else real(entries)


def plant_specs_in_b(L):
    real = L.binding_B
    L.binding_B = lambda root, base, tip, exclude=None: real(root, base, tip, L.CODE_EXCLUDE[1:])


def plant_t_ignores_docs(L):
    real = L.binding_T
    L.binding_T = lambda root, tip, exclude=None: real(root, tip, L.CODE_EXCLUDE)


def plant_directories_excluded(L):
    real_b, real_t = L.binding_B, L.binding_T
    broad = (r"(?:specs|docs|\.specify|\.claude)/.*",)
    L.binding_B = lambda root, base, tip, exclude=None: real_b(root, base, tip, broad)
    L.binding_T = lambda root, tip, exclude=None: real_t(root, tip, broad)


def plant_t_ignores_specs_dir(L):
    real = L.binding_T
    L.binding_T = lambda root, tip, exclude=None: real(root, tip, (r"specs/.*",))


def plant_t_includes_specs(L):
    real = L.binding_T
    L.binding_T = lambda root, tip, exclude=None: real(root, tip, ())


def plant_t_survives_tracked_change(L):
    L.binding_T = lambda root, tip, exclude=None: L.binding_B(root, L.merge_base(root, "refs/heads/main", tip), tip)


BINDING_PLANTS = (
    ("K-PD-22 a patch id", plant_patch_id, "indentation"),
    ("K-PD-23 no exclusion", plant_no_exclusion, "evidence-commit"),
    ("K-PD-24 the mode left out", plant_mode_left_out, "entry-encoding"),
    ("K-PD-25 the path left out", plant_path_left_out, "entry-encoding"),
    ("K-PD-26 the exclusion matched at any depth", plant_exclusion_any_depth, "nested-docs"),
    ("K-PD-27 the blob read from the working tree", plant_blob_from_working_tree, "uncommitted-edit"),
    ("K-PD-28 entries unsorted", plant_unsorted, "entry-encoding"),
    ("K-PD-29 entries joined by newline", plant_newline_join, "entry-encoding"),
    ("K-PD-30 one ls-tree per path (:(top)x.py)", plant_ls_tree_per_path, "top-magic-name"),
    ("K-PD-31 the default submodule diff (ignore = all)", plant_default_submodule_diff, "submodule-ignore-all"),
    ("K-PD-32 an empty set hashed", plant_empty_hashed, "empty-set"),
    ("K-PD-33 specs/ is part of B", plant_specs_in_b, "evidence-commit"),
    ("K-PD-34 a T that ignores a tracked file under docs/", plant_t_ignores_docs, "docs-claude-other-specs"),
    ("K-PD-S1 every file under .specify/, .claude/, docs/ and specs/ is an artifact (C1)", plant_directories_excluded, "payloads-are-code"),
    ("K-PD-S2 a T that ignores the whole of specs/ (C1)", plant_t_ignores_specs_dir, "helper-under-feature"),
    ("K-PD-35 a T that includes specs/ (the report's own commit changes the gate key)", plant_t_includes_specs, "evidence-commit"),
    ("K-PD-36 a T that survives a change of a tracked file", plant_t_survives_tracked_change, "main-moves-merged"),
)


class BindingMatrix(object):
    """Builds every baseline row once, judges the real library on every row and each planted library on the row that
    names it (a plant is killed when that row fails; the other rows say nothing about it)."""
    cache = None

    @classmethod
    def results(cls):
        if cls.cache is not None:
            return cls.cache
        plants = {}
        for title, plant, killer in BINDING_PLANTS:
            lib = fresh_lib()
            plant(lib)
            plants.setdefault(killer, []).append(Impl(title, lib))
        real = Impl("real", sdrlib)
        matrix = {}
        for rid, _title, factory in BASELINE_ROWS:
            build, check = factory()
            world = build(rid)
            for impl in [real] + plants.get(rid, []):
                try:
                    ok, detail = check(impl, world)
                except Exception as exc:  # a plant that crashes on a row is a failure of that row, not of the run
                    ok, detail = False, "%s: %s" % (type(exc).__name__, exc)
                matrix[(rid, impl.name)] = (bool(ok), detail)
        cls.cache = matrix
        return matrix


@case()
def case_binding_baseline_23():
    rows = BindingMatrix.results()
    verdict("there are 24 baseline rows", len(BASELINE_ROWS) == 24, str(len(BASELINE_ROWS)))
    for rid, title, _f in BASELINE_ROWS:
        ok, detail = rows[(rid, "real")]
        verdict("baseline %s: %s" % (rid, title), ok, detail)


@case()
def case_binding_planted_defects_15():
    rows = BindingMatrix.results()
    for title, _plant, killer in BINDING_PLANTS:
        ok, _d = rows[(killer, title)]
        mutant("planted defect `%s` is killed by the baseline row `%s`" % (title, killer), not ok)


def _bind_checks_world():
    root = bind_repo("encoding")
    tip = branch_tip(root, "vdel", {"old.py": None, "src/code.py": "base\nx\n", "docs/guide.md": "an excluded path\n"})
    keep = branch_tip(root, "vkeep", {"src/code.py": "base\nx\n"})
    return root, tip, keep


ENCODING_CHECKS = (
    ("an entry is `mode NUL blob NUL path NUL`", lambda L, w: L.entry_bytes(b"100644", b"a" * 40, b"src/x.py") == b"100644\0" + b"a" * 40 + b"\0src/x.py\0"),
    ("a path absent from the tip is `-`, `-`", lambda L, w: L.entry_bytes(b"-", b"-", b"gone.py") == b"-\0-\0gone.py\0"),
    ("the digest is the sha256 of the entries sorted by their raw bytes", lambda L, w: L.digest([b"b\0", b"a\0"]) == __import__("hashlib").sha256(b"a\0b\0").hexdigest()),
    ("an empty set is `empty`", lambda L, w: L.digest([]) == "empty" == L.EMPTY),
    ("a path the change deleted is named with `-`, `-` and B is the digest of exactly the paths that changed",
     lambda L, w: L.binding_B(w[0], "main", w[1]) == L.digest([L.entry_bytes(b"-", b"-", b"old.py"), L.entry_bytes(*(lambda e: (e[0], e[1], b"src/code.py"))(L.tree_entries(w[0], w[1])[b"src/code.py"]))])
     and L.binding_B(w[0], "main", w[1]) != L.binding_B(w[0], "main", w[2])),
    ("T reads every entry of the tree and the tip, not the working tree", lambda L, w: L.binding_T(w[0], w[1]) != L.binding_T(w[0], w[2])),
    ("B and T computed from a subdirectory equal the ones from the root", lambda L, w: L.binding_B(os.path.join(w[0], "src"), "main", w[1]) == L.binding_B(w[0], "main", w[1])
     and L.binding_T(os.path.join(w[0], "src"), w[1]) == L.binding_T(w[0], w[1])),
    ("require_verifiable refuses `empty` with exit 1 and passes a hash", lambda L, w: L.require_verifiable("abc") == "abc" and _refuses(L, L.require_verifiable, L.EMPTY, "nothing to verify")),
    ("code_hash is `sha256:` + B, or `empty`", lambda L, w: (lambda b, ch: ch == "sha256:" + b and len(b) == 64)(L.binding_B(w[0], "main", w[1]), L.code_hash(w[0], "main", w[1]))
     and L.code_hash(w[0], w[1], w[1]) == "empty"),
    ("b_paths lists the paths B covers, sorted, without the excluded ones", lambda L, w: L.b_paths(w[0], "main", w[1]) == ["old.py", "src/code.py"]),
    ("branch_base is the merge-base with main", lambda L, w: L.branch_base(w[0], w[1]) == _g(w[0], "rev-parse", "main") == L.branch_base(w[0], w[1], "main") == L.branch_base(w[0], w[1], "refs/heads/main")),
)


def _refuses(L, fn, arg, text):
    try:
        fn(arg)
    except L.Refusal as exc:
        return exc.code == 1 and text in exc.message
    return False


ENCODING_PLANTS = (
    ("a path absent from the tip is dropped instead of named", [('else entry_bytes(b"-", b"-", p) for p in names])', "else entry_bytes(b\"\", b\"\", p) for p in names])")],
     "a path the change deleted is named with `-`, `-` and B is the digest of exactly the paths that changed"),
    ("the code hash has no prefix", [('return EMPTY if b == EMPTY else "sha256:" + b', "return EMPTY if b == EMPTY else b")], "code_hash is `sha256:` + B, or `empty`"),
    ("require_verifiable lets `empty` through", [("    if h == EMPTY:\n        raise Refusal(NOTHING_TO_VERIFY)", "    if False:\n        raise Refusal(NOTHING_TO_VERIFY)")],
     "require_verifiable refuses `empty` with exit 1 and passes a hash"),
    ("b_paths forgets the exclusion", [("    names, _ents = _code_names(root, base, tip, exclude)\n    return sorted(", "    names = diff_names(root, base, tip)\n    return sorted(")],
     "b_paths lists the paths B covers, sorted, without the excluded ones"),
    ("branch_base is the tip itself", [("    return merge_base(root, _main_ref_of(root, main), tip)", "    return tip")], "branch_base is the merge-base with main"),
    ("ls-tree without --full-tree", [('"ls-tree", "-r", "-z", "--full-tree", _rev(tip)', '"ls-tree", "-r", "-z", _rev(tip)')],
     "B and T computed from a subdirectory equal the ones from the root"),
)


@case()
def case_binding_entry_encoding():
    run_checks(ENCODING_CHECKS, ENCODING_PLANTS, _bind_checks_world())


# The scope of a hash (C1): what is an artifact is a short, closed list; everything else under specs/, docs/, .specify/ and .claude/ is code.
ARTIFACTS = ("specs/f/verification.md", "specs/f/spec.md", "specs/f/checklists/requirements.md", "specs/f/gate-receipt.json", "docs/guide.md", "docs/a/b/c.md",
             "docs/process/pipeline.json", "docs/roadmap-history.md", ".specify/memory/constitution.md", ".specify/feature.json")
PAYLOADS = (".specify/scripts/bash/common.sh", ".specify/templates/plan-template.md", ".specify/extensions/x/hook.py", ".specify/integrations/claude/x.json", ".specify/init-options.json",
            ".specify/memory/x.sh", ".specify/memory/sub/x.md", ".specify/feature.json.bak", ".claude/settings.json", ".claude/hooks/pre.sh", ".claude/commands/speckit.implement.md",
            ".claude/skills/speckit-plan/SKILL.md", "specs/f/run.sh", "specs/other/x.py", "specs/conftest.py", "specs/conftest.md", "specs/f/gate-receipt.json.bak", "specs/f/contracts/api.yaml",
            "specs/f/checklists/x.py", "specs/f/g/h.md", "docs/x.py", "docs/Makefile", "docs/process/gate.sh", "docs/process/sub/x.json", "docs/site/build.js", "docs/img/a.png", "docs/.md",
            "docs/x.md.sh", "packages/docs/x.md", "lib/specs/f/x.md", "README.md", "src/a.md", "scripts/x.md")
ODD = ("Specs/f/a.md", "SPECS/f/a.md", "Docs/a.md", "DOCS/a.md", ".Specify/memory/c.md", "specs/f/a.MD", "specs /f/a.md", "specs/f/a.md ", "specs/f/a.md.", " specs/f/a.md", "specs\\f/a.md", "specs/f\\a.md",
       "specs\uff0ff/a.md", "docs\uff0fa.md", "specs/f/a\uff0eb.md/", "sp\u0435cs/f/a.md", "docs/a\u202e.md", "docs/a\u200b.md", "docs/a\nb.md", "docs/a\x00b.md", "docs/a:b.md", "docs/a.md:evil.py",
           "./docs/a.md", "docs/./a.md", "docs/../src/a.md", "../docs/a.md", "/docs/a.md", "docs//a.md", "docs/a.md/", "docs/", "docs", "specs/f/", "specs/f", "", ".specify/memory/..", "docs/a/../../x.py", "specs/f./a.md", "specs/f /a.md", "docs/a /b.md",
       "docs/a\uff0fb.md", "docs/a\uff0eb.md", "docs/a\uff3cb.md", "docs/a\uff11.md", "docs/\u2460.md", "specs/f/a\uff0eb.md", "docs/process/x\uff0ejson")
EXCLUDED_CHECKS = (
    ("every artifact is excluded, bytes or text", lambda L: all(L.is_artifact(a) and L.is_artifact(a.encode()) for a in ARTIFACTS)),
    ("every payload (a script, a hook, a command, a template, a skill, any non-markdown file) is code, bytes or text", lambda L: not any(L.is_artifact(a) or L.is_artifact(a.encode()) for a in PAYLOADS)),
    ("an odd spelling is code, never an artifact: case variants, a trailing space or dot, a backslash, a fullwidth slash, a look-alike letter, a control or format character, `..`, an absolute path",
     lambda L: not any(L.is_artifact(a) or L.is_artifact(a.encode("utf-8", "surrogateescape")) for a in ODD)),
    ("a path that is not UTF-8 is code", lambda L: not L.is_artifact(b"docs/\xff.md") and L.is_artifact("docs/gu\u00eda.md")),
    ("the exclusion is anchored at the root: packages/docs/x.md is not docs/x.md", lambda L: not L.excluded(b"packages/docs/x.md", L.CODE_EXCLUDE) and not L.excluded(b"lib/specs/f/x.md", L.CODE_EXCLUDE)),
    ("the mode decides: a symlink, an executable and a gitlink named like an artifact are code, a regular file is not",
     lambda L: not any(L.is_artifact("docs/x.md", m) for m in (b"120000", b"100755", b"160000", b"?")) and L.is_artifact("docs/x.md", b"100644") and L.is_artifact("docs/x.md", None)),
    ("the two lists are what the contract says: the tree key ignores only the feature artifacts, the code hash those and the project's markdown, the pipeline's json, the constitution and the pointer",
     lambda L: set(L.TREE_EXCLUDE) < set(L.CODE_EXCLUDE) and len(L.TREE_EXCLUDE) == 3 and len(L.CODE_EXCLUDE) == 7
     and all(L.excluded(a, L.TREE_EXCLUDE) for a in ARTIFACTS if a.startswith("specs/")) and not any(L.excluded(a, L.TREE_EXCLUDE) for a in ARTIFACTS if not a.startswith("specs/"))),
    ("no pattern, no exclusion", lambda L: not L.excluded(b"docs/x.md", ())),
)
EXCLUDED_PLANTS = (
    ("the exclusion matches anywhere in the path", [("re.fullmatch(p, text) for p in patterns", "re.search(p, text) for p in patterns")],
     "the exclusion is anchored at the root: packages/docs/x.md is not docs/x.md"),
    ("the spelling is not checked (an odd path is judged by its look)", [("    return _plain_path(path) is not None and (mode is None or mode == REGULAR_FILE)", "    return mode is None or mode == REGULAR_FILE")],
     "an odd spelling is code, never an artifact: case variants, a trailing space or dot, a backslash, a fullwidth slash, a look-alike letter, a control or format character, `..`, an absolute path"),
    ("the mode is not read (a symlink named x.md is an artifact)", [("    return _plain_path(path) is not None and (mode is None or mode == REGULAR_FILE)", "    return _plain_path(path) is not None")],
     "the mode decides: a symlink, an executable and a gitlink named like an artifact are code, a regular file is not"),
    ("a component a compatibility form changes (a fullwidth slash, dot or backslash, a compatibility digit) is tolerated", [('        if unicodedata.normalize("NFKC", comp) != comp:\n            return None\n', "")],
     "an odd spelling is code, never an artifact: case variants, a trailing space or dot, a backslash, a fullwidth slash, a look-alike letter, a control or format character, `..`, an absolute path"),
    ("a dot-dot component is tolerated", [('comp in ("", ".", "..") or comp[-1] in " ." or', 'comp in ("", ".") or comp[-1] in " " or')],
     "an odd spelling is code, never an artifact: case variants, a trailing space or dot, a backslash, a fullwidth slash, a look-alike letter, a control or format character, `..`, an absolute path"),
    ("a trailing space or dot of a component is tolerated", [('comp[-1] in " ." or ', "False or ")],
     "an odd spelling is code, never an artifact: case variants, a trailing space or dot, a backslash, a fullwidth slash, a look-alike letter, a control or format character, `..`, an absolute path"),
    ("a control or format character is tolerated", [('unicodedata.category(ch)[0] == "C"', 'unicodedata.category(ch)[0] == "Z"')],
     "an odd spelling is code, never an artifact: case variants, a trailing space or dot, a backslash, a fullwidth slash, a look-alike letter, a control or format character, `..`, an absolute path"),
    ("bytes that are not UTF-8 are replaced and judged", [('        except UnicodeDecodeError:\n            return None\n    else:\n        text = path', '        except UnicodeDecodeError:\n            text = path.decode("utf-8", "replace")\n    else:\n        text = path')],
     "a path that is not UTF-8 is code"),
    ("the whole of .specify/ is an artifact", [('    r"\\.specify/memory/[^/]+\\.md",\n', '    r"\\.specify/.*",\n')], "every payload (a script, a hook, a command, a template, a skill, any non-markdown file) is code, bytes or text"),
    ("the whole of .claude/ is an artifact", [('    r"\\.specify/feature\\.json",\n', '    r"\\.specify/feature\\.json",\n    r"\\.claude/.*",\n')], "every payload (a script, a hook, a command, a template, a skill, any non-markdown file) is code, bytes or text"),
    ("any file under docs/ is an artifact", [('    r"docs/(?:[^/]+/)*[^/]+\\.md",\n', '    r"docs/.*",\n')], "every payload (a script, a hook, a command, a template, a skill, any non-markdown file) is code, bytes or text"),
    ("any file under a feature directory is an artifact", [('    r"specs/[^/]+/[^/]+\\.md",\n', '    r"specs/[^/]+/[^/]+",\n')], "every payload (a script, a hook, a command, a template, a skill, any non-markdown file) is code, bytes or text"),
    ("the receipt is not an artifact", [('    r"specs/[^/]+/gate-receipt\\.json",\n', "")], "every artifact is excluded, bytes or text"),
    ("the checklists are not artifacts", [('    r"specs/[^/]+/checklists/[^/]+\\.md",\n', "")], "every artifact is excluded, bytes or text"),
    ("the pipeline's json is not an artifact", [('    r"docs/process/[^/]+\\.json",\n', "")], "every artifact is excluded, bytes or text"),
    ("the constitution is not an artifact", [('    r"\\.specify/memory/[^/]+\\.md",\n', "")], "every artifact is excluded, bytes or text"),
    ("the pointer is not an artifact", [('    r"\\.specify/feature\\.json",\n', "")], "every artifact is excluded, bytes or text"),
)


@case()
def case_binding_excluded_is_root_anchored():
    run_checks(EXCLUDED_CHECKS, EXCLUDED_PLANTS)


def _symlink_world():
    """base has a regular docs/real.md; the branch adds two SYMLINKS named like artifacts, then a commit removes one of them (A -> B), then another removes both and the regular one (A -> C)."""
    root = new_repo("symlink", {"src/code.py": "x\n", "docs/real.md": "r\n"})
    base = _g(root, "rev-parse", "HEAD")
    _g(root, "checkout", "-q", "-b", "feat/s")
    os.makedirs(os.path.join(root, "specs", "f"), exist_ok=True)
    os.symlink("../src/code.py", os.path.join(root, "docs", "link.md"))
    os.symlink("../../src/code.py", os.path.join(root, "specs", "f", "tasks.md"))
    _commit(root, "symlinks named like artifacts")
    a = _g(root, "rev-parse", "HEAD")
    os.remove(os.path.join(root, "specs", "f", "tasks.md"))
    _commit(root, "remove the spec symlink only")
    b = _g(root, "rev-parse", "HEAD")
    _g(root, "checkout", "-q", a)
    for rel in ("docs/link.md", "specs/f/tasks.md", "docs/real.md"):
        os.remove(os.path.join(root, *rel.split("/")))
    _commit(root, "remove both symlinks and the regular artifact")
    c = _g(root, "rev-parse", "HEAD")
    _g(root, "checkout", "-q", "main")
    return {"root": root, "base": base, "a": a, "b": b, "c": c}


SYMLINK_CHECKS = (
    ("a symlink named like an artifact is code: it is in B", lambda L, w: L.b_paths(w["root"], w["base"], w["a"]) == ["docs/link.md", "specs/f/tasks.md"]),
    ("a symlink named like a feature artifact is in the tree key: removing it changes T", lambda L, w: L.binding_T(w["root"], w["a"]) != L.binding_T(w["root"], w["b"])),
    ("deleting a symlink named like an artifact is code (judged by the base's mode), deleting a regular artifact is not",
     lambda L, w: L.b_paths(w["root"], w["a"], w["c"]) == ["docs/link.md", "specs/f/tasks.md"]),
)
SYMLINK_PLANTS = (
    ("B reads no mode (a symlink named x.md is an artifact)", [("    cand = [p for p in names if excluded(p, exclude)]\n", "    cand = []\n    names = [p for p in names if not excluded(p, exclude)]\n")],
     "a symlink named like an artifact is code: it is in B"),
    ("the tip's mode is not given to the exclusion", [("if ent is not None and excluded(p, exclude, ent[0]):", "if ent is not None and excluded(p, exclude):")], "a symlink named like an artifact is code: it is in B"),
    ("T reads no mode", [("if not excluded(p, exclude, m)])", "if not excluded(p, exclude)])")], "a symlink named like a feature artifact is in the tree key: removing it changes T"),
    ("a deleted path is judged by its name only", [("            old = tree_entries(root, base) if old is None else old\n            ent = old.get(p)", '            ent = (REGULAR_FILE, b"")')],
     "deleting a symlink named like an artifact is code (judged by the base's mode), deleting a regular artifact is not"),
)


@case()
def case_binding_a_symlink_named_like_an_artifact_is_code():
    run_checks(SYMLINK_CHECKS, SYMLINK_PLANTS, _symlink_world())


KEY_CHECKS = (
    ("the key is 16 lowercase hex digits", lambda L: re.fullmatch(r"[0-9a-f]{16}", L.gate_key("a" * 64, "make test")) is not None),
    ("the same tree and command give the same key (pure)", lambda L: L.gate_key("a" * 64, "make test") == L.gate_key("a" * 64, "make test")),
    ("another tree changes the key", lambda L: L.gate_key("a" * 64, "make test") != L.gate_key("b" * 64, "make test")),
    ("another command changes the key", lambda L: L.gate_key("a" * 64, "make test") != L.gate_key("a" * 64, "make  test")),
    ("the key is the first 16 hex of sha256(T + sha256(command))", lambda L: L.gate_key("t", "c") == __import__("hashlib").sha256(("t" + __import__("hashlib").sha256(b"c").hexdigest()).encode()).hexdigest()[:16]),
    ("the empty tree still has a key", lambda L: re.fullmatch(r"[0-9a-f]{16}", L.gate_key("empty", "c")) is not None),
    # K-F5 (R2F8): the kind is part of the key of a barrier and a postmerge; the gate's key is the one already published
    ("the gate kind is the default and keeps the published key", lambda L: L.gate_key("t", "c", "gate") == L.gate_key("t", "c")),
    ("a barrier, a postmerge and a gate of one command have three keys", lambda L: len({L.gate_key("t", "c"), L.gate_key("t", "c", "barrier"), L.gate_key("t", "c", "postmerge")}) == 3),
)
KEY_PLANTS = (
    ("the key ignores the command", [('digest = T + hashlib.sha256(command.encode("utf-8")).hexdigest() +', 'digest = T + "" +')], "another command changes the key"),
    ("the key is 12 digits", [(".hexdigest()[:16]", ".hexdigest()[:12]")], "the key is 16 lowercase hex digits"),
    ("the key ignores the tree", [("digest = T + hashlib", "digest = \"\" + hashlib")], "another tree changes the key"),
    ("the key ignores the kind (K-F5 R2F8)", [('("" if kind == "gate" else ":" + kind)', '""')], "a barrier, a postmerge and a gate of one command have three keys"),
    ("a default kind changes the gate's key (K-F5 R2F8)", [('def gate_key(T, command, kind="gate"):', 'def gate_key(T, command, kind="barrier"):')], "the gate kind is the default and keeps the published key"),
)


@case()
def case_gate_key_is_pure_and_changes_with_tree_or_command():
    run_checks(KEY_CHECKS, KEY_PLANTS)


# ---- binding_status: the branch/frozen matrix ---------------------------------------------------------------------


def feat_world(tag, edits=None):
    """A repository on a feature branch whose change was verified: {root, hash, base, head}."""
    root = new_repo("matrix-" + tag, {"src/code.py": "base\n", "docs/guide.md": "g\n", "README.md": "r\n", "specs/f/spec.md": "s\n"})
    _g(root, "checkout", "-q", "-b", "feat/f")
    apply_edits(root, edits or {"src/code.py": "base\nfeature\n"})
    head = _g(root, "rev-parse", "HEAD")
    base = sdrlib.branch_base(root, head)
    return {"root": root, "hash": sdrlib.code_hash(root, base, head), "base": base, "head": head}


def status(L, w, h=None, base=None, head=None, **kw):
    return L.binding_status(w["root"], w["hash"] if h is None else h, w["base"] if base is None else base, w["head"] if head is None else head, **kw)


def _codes(L, w, **kw):
    s = status(L, w, **kw)
    return s.code, s.mode, s.warnings


def _on_main_after(w, how):
    root = w["root"]
    _g(root, "checkout", "-q", "main")
    how(root)


M1_CHECKS = (
    ("a verified branch is fresh, in branch mode", lambda L, w: _codes(L, w)[:2] == ("fresh", "branch")),
    ("the fields say what was compared", lambda L, w: (lambda s: s.expected == w["hash"] == s.actual and s.head == w["head"] and s.base == w["base"])(status(L, w))),
)


@case()
def case_matrix_1_verified_branch_is_fresh():
    run_checks(M1_CHECKS, (), feat_world("m1"))


M2_CHECKS = (("code edited after verification is stale", lambda L, w: (apply_edits(w["root"], {"src/code.py": "base\nfeature\nmore\n"}), _codes(L, w))[1][:2] == ("stale", "branch")),)
M2_PLANTS = (("branch mode never compares (K-PD-38)", [('        if now == recorded_hash:\n            return Binding("fresh"', '        if True:\n            return Binding("fresh"')], "code edited after verification is stale"),)


@case()
def case_matrix_2_code_edited_after_verification_is_stale():
    run_checks(M2_CHECKS, M2_PLANTS, feat_world("m2"))


def _docs_only(path, text):
    def go(L, w):
        apply_edits(w["root"], {path: text})
        return _codes(L, w)[0] == "fresh"
    return go


def _stale_after(path, text):
    def go(L, _shared):
        w = feat_world("m3s-" + re.sub(r"[^a-z0-9]", "", path.lower()))  # its own world: an earlier payload would make every later check stale
        apply_edits(w["root"], {path: text})
        return _codes(L, w)[0] == "stale"
    return go


M3_CHECKS = (
    ("a docs/-only markdown commit after verification is fresh", _docs_only("docs/guide.md", "edited\n")),
    ("a specs/-only commit (the report, the checklist, the receipt) after verification is fresh", lambda L, w: (
        apply_edits(w["root"], {"specs/f/verification.md": "v\n", "specs/f/checklists/requirements.md": "- [x] ok\n", "specs/f/gate-receipt.json": "{}\n", "specs/f/tasks.md": "- [x] T1\n"}),
        _codes(L, w)[0])[1] == "fresh"),
    ("a commit of the constitution and of the roadmap's history and pipeline json after verification is fresh", lambda L, w: (
        apply_edits(w["root"], {".specify/memory/constitution.md": "c\n", "docs/roadmap-history.md": "h\n", "docs/process/pipeline.json": "{}\n"}), _codes(L, w)[0])[1] == "fresh"),
    ("a .claude/ hook after verification is stale", _stale_after(".claude/settings.json", "{\"hooks\": 1}\n")),
    ("a .specify/ script after verification is stale", _stale_after(".specify/scripts/bash/common.sh", "echo payload\n")),
    ("a .specify/ template after verification is stale", _stale_after(".specify/templates/plan-template.md", "payload\n")),
    ("a script under specs/ after verification is stale", _stale_after("specs/f/run.sh", "echo payload\n")),
    ("a Makefile under docs/ after verification is stale", _stale_after("docs/Makefile", "all:\n\techo payload\n")),
)
M3_PLANTS = (
    ("a docs-only commit changes B (K-PD-39)", [('    r"docs/(?:[^/]+/)*[^/]+\\.md",\n', "")], "a docs/-only markdown commit after verification is fresh"),
    ("a .claude/ hook is an artifact", [('    r"\\.specify/feature\\.json",\n', '    r"\\.specify/feature\\.json",\n    r"\\.claude/.*",\n')], "a .claude/ hook after verification is stale"),
    ("a .specify/ script is an artifact", [('    r"\\.specify/memory/[^/]+\\.md",\n', '    r"\\.specify/.*",\n')], "a .specify/ script after verification is stale"),
    ("a script under specs/ is an artifact", [('    r"specs/[^/]+/[^/]+\\.md",\n', '    r"specs/.*",\n')], "a script under specs/ after verification is stale"),
    ("a Makefile under docs/ is an artifact", [('    r"docs/process/[^/]+\\.json",\n', '    r"docs/.*",\n')], "a Makefile under docs/ after verification is stale"),
    ("the report's own commit changes B (K-PD-33)", [('    r"specs/[^/]+/[^/]+\\.md",\n', "")], "a specs/-only commit (the report, the checklist, the receipt) after verification is fresh"),
    ("the constitution's commit changes B", [('    r"\\.specify/memory/[^/]+\\.md",\n', "")], "a commit of the constitution and of the roadmap's history and pipeline json after verification is fresh"),
)


@case()
def case_matrix_3_docs_only_commit_after_verification_is_fresh():
    run_checks(M3_CHECKS, M3_PLANTS, feat_world("m3"))


def _ff(root):
    _g(root, "merge", "-q", "--ff-only", "feat/f")


M4_CHECKS = (
    ("a fast-forward merged gate, read on main, is frozen-ok with no warning", lambda L, w: _codes(L, w) == ("frozen-ok", "frozen", [])),
    ("the recomputation used the recorded range", lambda L, w: (lambda s: (s.base, s.head) == (w["base"], w["head"]))(status(L, w))),
)
M_FROZEN_PLANTS = (
    ("frozen mode recomputes against the current HEAD instead of the recorded range (K-PD-37)",
     [("    recorded_range = code_hash(root, base, head, exclude)", '    recorded_range = code_hash(root, branch_base(root, "HEAD", main), "HEAD", exclude)')],
     "a fast-forward merged gate, read on main, is frozen-ok with no warning"),
)


@case()
def case_matrix_4_fast_forward_merged_gate_on_main_is_frozen_ok():
    w = feat_world("m4")
    _on_main_after(w, _ff)
    run_checks(M4_CHECKS, M_FROZEN_PLANTS, w)


def _rebased_and_merged(root):
    _g(root, "checkout", "-q", "main")
    apply_edits(root, {"unrelated.txt": "main moved\n"})
    _g(root, "checkout", "-q", "feat/f")
    _g(root, "rebase", "-q", "main")
    _g(root, "checkout", "-q", "main")
    _g(root, "merge", "-q", "--ff-only", "feat/f")


M5_CHECKS = (
    ("a rebased-then-merged change is frozen-ok with the warning (the recorded head is not on main, the object exists)",
     lambda L, w: (lambda c: c[:2] == ("frozen-ok", "frozen") and "verified commits not in main history" in c[2])(_codes(L, w))),
    ("the recorded head is not an ancestor of main (the fixture is live)", lambda L, w: L.is_ancestor(w["root"], w["head"], "refs/heads/main") is False and L.commit_exists(w["root"], w["head"])),
)
M5_PLANTS = (("a record whose head is not on main is refused as a mismatch", [('    if is_ancestor(root, head, mref) is not True:\n        warnings.append("verified commits not in main history")', '    if is_ancestor(root, head, mref) is not True:\n        return Binding("frozen-mismatch", mode, recorded_hash)')],
              "a rebased-then-merged change is frozen-ok with the warning (the recorded head is not on main, the object exists)"),)


@case()
def case_matrix_5_rebased_then_merged_is_frozen_ok_with_the_warning():
    w = feat_world("m5")
    _rebased_and_merged(w["root"])
    run_checks(M5_CHECKS, M5_PLANTS, w)


def _prune(root):
    _g(root, "reflog", "expire", "--expire=now", "--all")
    _g(root, "gc", "-q", "--prune=now")


M5B_CHECKS = (
    ("the recorded head is gone from the repository (the fixture is live)", lambda L, w: not L.commit_exists(w["root"], w["head"])),
    ("a rebase-merged and pruned record is frozen-unverifiable with the warning, exit 0 family",
     lambda L, w: (lambda c: c[:2] == ("frozen-unverifiable", "frozen") and "frozen record: verified commits not in history" in c[2])(_codes(L, w))),
)
M5B_PLANTS = (("frozen mode refuses when the recorded commits are gone (K-PD-40)", [('    if not (commit_exists(root, base) and commit_exists(root, head)):\n        return Binding("frozen-unverifiable"', '    if not (commit_exists(root, base) and commit_exists(root, head)):\n        return Binding("frozen-mismatch"')],
               "a rebase-merged and pruned record is frozen-unverifiable with the warning, exit 0 family"),)


@case()
def case_matrix_5b_rebase_merged_and_pruned_is_frozen_unverifiable():
    w = feat_world("m5b")
    _rebased_and_merged(w["root"])
    _g(w["root"], "branch", "-q", "-D", "feat/f")
    _prune(w["root"])
    run_checks(M5B_CHECKS, M5B_PLANTS, w)


M6_CHECKS = (("a later feature edits the same file on main: the record is still frozen-ok", lambda L, w: _codes(L, w)[:2] == ("frozen-ok", "frozen")),)


@case()
def case_matrix_6_a_later_feature_edits_the_same_file_on_main_is_frozen_ok():
    w = feat_world("m6")
    _on_main_after(w, _ff)
    apply_edits(w["root"], {"src/code.py": "base\nfeature\nanother feature on top\n"})
    run_checks(M6_CHECKS, (("frozen mode recomputes against the current HEAD (K-PD-37)", M_FROZEN_PLANTS[0][1],
                            "a later feature edits the same file on main: the record is still frozen-ok"),), w)


def _flip(h):
    return h[:-1] + ("0" if h[-1] != "0" else "1")


M8_CHECKS = (
    ("a tampered recorded hash is frozen-mismatch on main", lambda L, w: (lambda c: c[:2] == ("frozen-mismatch", "frozen"))(_codes(L, w, h=_flip(w["hash"])))),
    ("the detail names the mismatch", lambda L, w: "does not hash" in status(L, w, h=_flip(w["hash"])).detail),
)
M8_PLANTS = (("frozen mode accepts a tampered recorded hash (K-PD-41)", [('    if recorded_range == recorded_hash:\n        return Binding("frozen-ok"', '    if True:\n        return Binding("frozen-ok"')],
              "a tampered recorded hash is frozen-mismatch on main"),)


@case()
def case_matrix_8_tampered_recorded_hash_is_mismatch_on_main_and_stale_on_the_branch():
    w = feat_world("m8")
    verdict("on the branch a tampered recorded hash is stale", _codes(sdrlib, w, h=_flip(w["hash"]))[:2] == ("stale", "branch"))
    _on_main_after(w, _ff)
    run_checks(M8_CHECKS, M8_PLANTS, w)


def _no_ff(root):
    _g(root, "merge", "-q", "--no-ff", "-m", "merge", "feat/f")


def _squash(root):
    _g(root, "merge", "-q", "--squash", "feat/f")
    _g(root, "commit", "-q", "-m", "squashed")


M9_CHECKS = (
    ("a no-ff merge: frozen-ok with no warning (the head is an ancestor of main)", lambda L, w: _codes(L, w[0]) == ("frozen-ok", "frozen", [])),
    ("a squash merge: frozen-ok with the warning (the head is not an ancestor, the object exists)",
     lambda L, w: (lambda c: c[:2] == ("frozen-ok", "frozen") and "verified commits not in main history" in c[2])(_codes(L, w[1]))),
)


@case()
def case_matrix_9_no_ff_merge_and_squash_merge():
    a, b = feat_world("m9a"), feat_world("m9b")
    _on_main_after(a, _no_ff)
    _on_main_after(b, _squash)
    run_checks(M9_CHECKS, (), (a, b))


M10_CHECKS = (
    ("a detached HEAD at a merged tip is frozen mode", lambda L, w: (_g(w[0]["root"], "checkout", "-q", "--detach", "main"), _codes(L, w[0])[:2])[1] == ("frozen-ok", "frozen")),
    ("a detached HEAD on a feature tip (main does not contain it) is branch mode", lambda L, w: (_g(w[1]["root"], "checkout", "-q", "--detach", "feat/f"), _codes(L, w[1])[:2])[1] == ("fresh", "branch")),
)
M10_PLANTS = (("the mode is decided by the branch name only (K-PD-43)", [('    anc = is_ancestor(root, "HEAD", mref)\n    if anc is None:\n        raise SdrExit(EXIT_CANNOT, "git could not tell whether HEAD is on %s" % mref)\n    return "frozen" if anc else "branch"', '    return "branch"')],
               "a detached HEAD at a merged tip is frozen mode"),)


@case()
def case_matrix_10_detached_head_at_a_merged_tip_is_frozen_and_on_a_feature_tip_is_branch():
    merged, unmerged = feat_world("m10a"), feat_world("m10b")
    _on_main_after(merged, _ff)
    _g(unmerged["root"], "checkout", "-q", "main")
    run_checks(M10_CHECKS, M10_PLANTS, (merged, unmerged))


def _empty_world():
    return feat_world("m11", {"docs/guide.md": "only docs\n", "specs/f/spec.md": "only specs\n"})


M11_CHECKS = (
    ("an empty change (only excluded paths) is nothing-to-verify", lambda L, w: (lambda s: s.code == "nothing-to-verify" and s.actual is None)(status(L, w, h="sha256:" + "0" * 64))),
    ("a hash that is not sha256: plus 64 lowercase hex is malformed", lambda L, w: all(status(L, w, h=h).code == "malformed" for h in ("sha256:xyz", "sha256:" + "A" * 64, "abc", "", "sha256:" + "0" * 63, "sha256:" + "0" * 65))),
    ("a hash that is not a string is malformed", lambda L, w: status(L, w, h=None).code == "malformed"),
    ("empty is never a hash a record could be bound to", lambda L, w: L.code_hash(w["root"], w["base"], w["head"]) == "empty"),
)
M11_PLANTS = (
    ("an empty B is hashed: a record over nothing verifies (K-PD-42)", [('return EMPTY if b == EMPTY else "sha256:" + b', 'return "sha256:" + (hashlib.sha256(b"").hexdigest() if b == EMPTY else b)')],
     "empty is never a hash a record could be bound to"),
    ("a malformed hash is accepted", [('HASH_RE = re.compile(r"sha256:[0-9a-f]{64}")', 'HASH_RE = re.compile(r"sha256:[0-9a-fA-F]*")')], "a hash that is not sha256: plus 64 lowercase hex is malformed"),
    ("an empty change is not recognised", [('        if now == EMPTY:\n            return Binding("nothing-to-verify"', '        if False:\n            return Binding("nothing-to-verify"')], "an empty change (only excluded paths) is nothing-to-verify"),
)


@case()
def case_matrix_11_empty_change_is_nothing_to_verify_and_malformed_hash_is_malformed():
    w = _empty_world()
    run_checks(M11_CHECKS, M11_PLANTS, w)
    m = feat_world("m11m")
    _on_main_after(m, _ff)
    verdict("on main a record with a base or head that is not a hexadecimal name is malformed",
            all(status(sdrlib, m, base=b, head=h).code == "malformed" for b, h in (("main", m["head"]), (m["base"], "--output=x"), (m["base"], 123), ("", m["head"]))))


def _limit_checks():
    def specs_free(L, w):
        before = (L.code_hash(w["root"], w["base"], "HEAD"), L.binding_T(w["root"], "HEAD"))
        apply_edits(w["root"], {"specs/f/tasks.md": "- [ ] T1\n", "specs/f/checklists/c.md": "- [ ] c\n", "specs/f/gate-receipt.json": "{}\n"})
        after_md = (L.code_hash(w["root"], w["base"], "HEAD"), L.binding_T(w["root"], "HEAD"))
        apply_edits(w["root"], {"specs/f/helper.py": "x = 1\n"})
        return before == after_md and after_md[0] != L.code_hash(w["root"], w["base"], "HEAD") and after_md[1] != L.binding_T(w["root"], "HEAD") and _codes(L, w)[0] == "stale"
    return (("a feature artifact under specs/ is in no hash and a helper script under specs/ is in both (B, T and the status)", specs_free),)


@case()
def case_matrix_12_a_file_under_specs_is_in_no_hash():
    run_checks(_limit_checks(), (("a helper under specs/ is in no hash", [('    r"specs/[^/]+/[^/]+\\.md",\n', '    r"specs/[^/]+/[^/]+",\n')],
                                 "a feature artifact under specs/ is in no hash and a helper script under specs/ is in both (B, T and the status)"),
                                ("a feature artifact under specs/ is in a hash", [('    r"specs/[^/]+/checklists/[^/]+\\.md",\n', "")],
                                 "a feature artifact under specs/ is in no hash and a helper script under specs/ is in both (B, T and the status)"),), feat_world("m12"))


# ---------------------------------------------------------------------------
# K-6. Markdown readers and load_sibling
# ---------------------------------------------------------------------------

TEMPLATE_REPORT = "# Report\n\n## Verdict\n\nNo verdict here.\n\n```markdown\n**Verdict**: PASS\n| id | status |\n|---|---|\n| T1 | pass |\n```\n\nafter\n"
OPEN_REPORT = "# Report\n\nbefore\n\n```\n**Verdict**: PASS\nstill inside a fence that never closes\n"

FENCE_CHECKS = (
    ("a fenced pasted template yields nothing", lambda L: not any("PASS" in ln or "T1" in ln for ln in L.strip_fences(TEMPLATE_REPORT))),
    ("the lines outside the fence are kept, in order", lambda L: L.strip_fences(TEMPLATE_REPORT) == ["# Report", "", "## Verdict", "", "No verdict here.", "", "", "after"]),
    ("a text with no fence comes back unchanged", lambda L: L.strip_fences("a\nb\n") == ["a", "b"]),
    ("fence_blocks returns the info string and the body of the fenced block", lambda L: L.fence_blocks(TEMPLATE_REPORT) == [("markdown", "**Verdict**: PASS\n| id | status |\n|---|---|\n| T1 | pass |")]),
)
FENCE_PLANTS = (
    ("strip_fences does not drop a fenced pasted template (K-PD-49)", [('if role == "text"]', 'if role in ("text", "body")]')],
     "a fenced pasted template yields nothing"),
)


@case(quick=True)
def case_md_strip_fences_drops_a_pasted_template():
    run_checks(FENCE_CHECKS, FENCE_PLANTS)


UNTERMINATED_CHECKS = (
    ("an unterminated fence hides the rest", lambda L: L.strip_fences(OPEN_REPORT) == ["# Report", "", "before", ""]),
    ("open_fence tells that a fence was left open", lambda L: L.open_fence(OPEN_REPORT) is True),
    ("open_fence is False for a closed fence and for none", lambda L: L.open_fence(TEMPLATE_REPORT) is False and L.open_fence("plain\n") is False and L.open_fence("") is False),
    ("an unterminated fence is not a block", lambda L: L.fence_blocks(OPEN_REPORT) == []),
    ("a longer fence closes only on a fence at least as long: a nested ``` inside ```` is body (K-A2-RF7)", lambda L: L.strip_fences("````\n```\ninner\n```\nstill\n````\nout\n") == ["out"] and L.fence_blocks("````md\n```\ninner\n```\n````\n") == [("md", "```\ninner\n```")]),
    ("a tilde fence is a fence, and only a tilde closes it (K-A2-RF7)", lambda L: L.strip_fences("~~~\nx\n~~~\ny\n") == ["y"] and L.strip_fences("```\n~~~\nx\n```\ny\n") == ["y"] and L.open_fence("~~~\nx\n```\n") is True and L.fence_blocks("~~~py\nx\n~~~\n") == [("py", "x")]),
    ("a backtick fence's info string has no backtick: inline code on a line is not a fence", lambda L: L.strip_fences("```x``` and more\nkept\n") == ["```x``` and more", "kept"]),
    ("two closed fences and one open: the third is open", lambda L: L.open_fence("```\na\n```\n```\nb\n```\n```\nc\n") is True),
)
UNTERMINATED_PLANTS = (
    ("any fence of three or more closes any fence (K-A2-RF7)", [('        if re.fullmatch(re.escape(ch) + "{%d,}" % n, s):', '        if re.fullmatch("[`~]{3,}", s):')],
     "a longer fence closes only on a fence at least as long: a nested ``` inside ```` is body (K-A2-RF7)"),
    ("the tilde is not a fence (K-A2-RF7)", [('_FENCE_OPEN = re.compile(r"(`{3,}|~{3,})(.*)")', '_FENCE_OPEN = re.compile(r"(`{3,})(.*)")')],
     "a tilde fence is a fence, and only a tilde closes it (K-A2-RF7)"),
    ("a backtick on the info string still opens a fence", [('            if m and not (m.group(1)[0] == "`" and "`" in m.group(2)):', "            if m:")],
     "a backtick fence's info string has no backtick: inline code on a line is not a fence"),
    ("open_fence never reports an open fence", [("    return _fence_walk(text)[1]", "    return False")],
     "open_fence tells that a fence was left open"),
    ("a fence opened and never closed does not hide the rest", [("                cur = (m.group(1)[0], len(m.group(1)))\n", "                cur = None\n")],
     "an unterminated fence hides the rest"),
)


@case(quick=True)
def case_md_unterminated_fence_hides_the_rest():
    run_checks(UNTERMINATED_CHECKS, UNTERMINATED_PLANTS)


TABLE_BY_NAME = ["| Status | Notes | ID |", "|---|---|---|", "| pass | fine | T1 |", "| fail | broke | T2 |", "", "| other | table |", "|---|---|", "| x | y |"]
TABLE_CHECKS = (
    ("a table is read by header name, not by position", lambda L: L.table_rows(TABLE_BY_NAME, id="id", status="status") == [{"id": "T1", "status": "pass"}, {"id": "T2", "status": "fail"}]),
    ("column finds the first header cell containing a name", lambda L: L.column(["a", "task id", "b"], "id") == 1 and L.column(["a"], "id") is None and L.column(["x", "y"], "nope", "y") == 1),
    ("the header is lowercased, the cells are not", lambda L: L.find_tables(TABLE_BY_NAME)[0][0] == ["status", "notes", "id"] and L.find_tables(TABLE_BY_NAME)[0][1][0] == ["pass", "fine", "T1"]),
    ("split_row trims and drops the outer pipes; is_separator tells the rule row", lambda L: L.split_row("|  a | b |") == ["a", "b"] and L.is_separator("|---|:--:|") and not L.is_separator("| a | b |")),
    ("a second table is found by its own header", lambda L: L.table_rows(TABLE_BY_NAME, o="other") == [{"o": "x"}]),
)
TABLE_PLANTS = (
    ("a table is read by position", [("            return [{k: (r[i] if i < len(r) else \"\") for k, i in idx.items()} for r in rows]", "            return [{k: (r[n] if n < len(r) else \"\") for n, k in enumerate(idx)} for r in rows]")],
     "a table is read by header name, not by position"),
    ("column matches only a whole header cell", [("            if n in cell:", "            if n == cell:")], "column finds the first header cell containing a name"),
)


@case(quick=True)
def case_md_tables_by_header_name_never_by_position():
    run_checks(TABLE_CHECKS, TABLE_PLANTS)


SECTIONS = ["# Title", "## Criteria", "intro", "### Sub", "deep", "## Faults", "fault", "# Top", "tail", "## criteria again"]
SECTION_CHECKS = (
    ("a level-2 section runs to the next heading of the same or a shallower level, subsections included", lambda L: L.section_lines(SECTIONS, "Criteria") == ["intro", "### Sub", "deep"]),
    ("the heading is matched by its start, case-insensitively, and only the first one counts", lambda L: L.section_lines(SECTIONS, "criteria") == ["intro", "### Sub", "deep"] and L.section_lines(SECTIONS, "Crit") == ["intro", "### Sub", "deep"]),
    ("level 3 stops at the next level-3 or shallower heading", lambda L: L.section_lines(SECTIONS, "Sub", level=3) == ["deep"]),
    ("a heading at another level is not the section", lambda L: L.section_lines(SECTIONS, "Sub") == [] and L.section_lines(SECTIONS, "Title", level=2) == []),
    ("a missing section is []", lambda L: L.section_lines(SECTIONS, "Nowhere") == [] and L.section_lines([], "x") == []),
)
SECTION_PLANTS = (
    ("a section stops at any heading, subsections included", [("            if inside and lv <= level:", "            if inside:")], "a level-2 section runs to the next heading of the same or a shallower level, subsections included"),
    ("the heading must match exactly", [("m.group(2).lower().startswith(heading.lower())", "m.group(2).lower() == heading.lower()")], "the heading is matched by its start, case-insensitively, and only the first one counts"),
)


@case(quick=True)
def case_md_section_lines_levels():
    run_checks(SECTION_CHECKS, SECTION_PLANTS)


MISSING_CHECKS = (
    ("a table without the named column gives []", lambda L: L.table_rows(TABLE_BY_NAME, id="id", nothere="zzz") == []),
    ("no table at all gives []", lambda L: L.table_rows(["no table", "here"], id="id") == [] and L.table_rows([], id="id") == []),
    ("a row shorter than the header gives an empty cell", lambda L: L.table_rows(["| a | b |", "|---|---|", "| 1 |"], a="a", b="b") == [{"a": "1", "b": ""}]),
    ("the first table with every column wins", lambda L: L.table_rows(["| id | v |", "|--|--|", "| 1 | one |", "", "| id | v |", "|--|--|", "| 2 | two |"], id="id", v="v") == [{"id": "1", "v": "one"}]),
)
MISSING_CHECKS = tuple((n, (lambda f: lambda L: attempt(lambda: f(L)))(f)) for n, f in MISSING_CHECKS)  # a crash in the reader is a failed check
MISSING_PLANTS = (
    ("table_rows returns the first table whatever its columns", [("        if all(i is not None for i in idx.values()):", "        if True:")], "a table without the named column gives []"),
    ("a short row is an IndexError", [('r[i] if i < len(r) else ""', "r[i]")], "a row shorter than the header gives an empty cell"),
)


@case(quick=True)
def case_md_table_rows_missing_column_is_empty_list():
    run_checks(MISSING_CHECKS, MISSING_PLANTS)


ONE_ROW = ["| a | b |", "|---|---|", "", "| only | header |", "", "| x | y |", "|---|---|", "| 1 | 2 |"]
ONEROW_CHECKS = (
    ("a header with its rule row and no data row is not a table", lambda L: [h for h, _r in L.find_tables(ONE_ROW)] == [["x", "y"]]),
    ("a lone pipe line is not a table", lambda L: L.find_tables(["| a | b |"]) == [] and L.find_tables([]) == []),
    ("a table at the end of the text is found", lambda L: len(L.find_tables(["| a |", "|---|", "| 1 |"])) == 1),
    ("is_separator is linear: a long run of spaces after a pipe is judged in well under a second, and is not a separator (K-A2-RF6)",
     lambda L: _timed_false(lambda: L.is_separator("|" + " " * 20000 + "-x"))),
    ("a row of single dashes (`| - | - |`, `none` in each cell) is data, not a separator (K-A2-RF7)",
     lambda L: L.find_tables(["| a | b |", "|---|---|", "| - | - |"]) == [(["a", "b"], [["-", "-"]])]),
    ("the separator forms: dashes (two or more) and the colon forms are separators; text is not", lambda L: all(L.is_separator(x) for x in ("|---|---|", "|--|--|", "| :-- | --: | :-: |", "--- | ---", "|:-|-:|")) and not any(L.is_separator(x) for x in ("| - | - |", "| a | --- |", "|   |   |", "", "---x---"))),
    ("a leading byte-order mark does not hide the first table or heading (K-A2-RF7)",
     lambda L: L.find_tables(["\ufeff| a | b |", "|---|---|", "| 1 | 2 |"]) == [(["a", "b"], [["1", "2"]])] and L.section_lines(["\ufeff## A", "x"], "A") == ["x"] and L.section_lines(L.strip_fences("\ufeff## A\nx\n"), "A") == ["x"] and L.strip_fences("\ufeff# H\n") == ["# H"]),
    ("a U+2028 inside a table cell does not split the row (K-A2-RF7)", lambda L: L.find_tables(L.strip_fences("| a | b |\n|---|---|\n| x\u2028y | z |\n")) == [(["a", "b"], [["x\u2028y", "z"]])]),
    ("a CRLF text reads like an LF one", lambda L: L.strip_fences("a\r\n```\r\nb\r\n```\r\nc\r\n") == ["a", "c"]),
)
def _timed_false(fn):
    t0 = time.monotonic()
    got = fn()
    return got is False and time.monotonic() - t0 < 1.5


ONEROW_PLANTS = (
    ("is_separator backtracks (the pattern of the first version) (K-A2-RF6)", [("    return all(_SEP_CELL.fullmatch(c) for c in cells)", '    return bool(re.match(r"^\\s*\\|?[\\s:|-]+\\|?\\s*$", line)) and "-" in line')],
     "is_separator is linear: a long run of spaces after a pipe is judged in well under a second, and is not a separator (K-A2-RF6)"),
    ("a single dash is a separator (K-A2-RF7)", [('_SEP_CELL = re.compile(r"(?:-{2,}|:-+:?|-+:)")', '_SEP_CELL = re.compile(r"(?:-+|:-+:?|-+:)")')],
     "a row of single dashes (`| - | - |`, `none` in each cell) is data, not a separator (K-A2-RF7)"),
    ("find_tables does not drop a byte-order mark (K-A2-RF7)", [("        stripped = ln.strip().lstrip(BOM).strip()", "        stripped = ln.strip()")],
     "a leading byte-order mark does not hide the first table or heading (K-A2-RF7)"),
    ("section_lines does not drop a byte-order mark (K-A2-RF7)", [("        m = pat.match(ln.lstrip(BOM))", "        m = pat.match(ln)")],
     "a leading byte-order mark does not hide the first table or heading (K-A2-RF7)"),
    ("md_lines keeps a byte-order mark (K-A2-RF7)", [("    if text.startswith(BOM):\n        text = text[1:]\n    parts", "    parts")],
     "a leading byte-order mark does not hide the first table or heading (K-A2-RF7)"),
    ("lines are split with splitlines, so U+2028 splits a cell (K-A2-RF7)", [('    parts = text.split("\\n")', "    parts = text.splitlines()")],
     "a U+2028 inside a table cell does not split the row (K-A2-RF7)"),
("a one-row table counts as a table", [("            if len(rows) >= 2:", "            if len(rows) >= 1:")], "a header with its rule row and no data row is not a table"),)


@case(quick=True)
def case_md_find_tables_ignores_one_row_tables():
    run_checks(ONEROW_CHECKS, ONEROW_PLANTS)


def _sibling_world(L):
    d = libdir_of(L)
    for name, body in (("zz-sibling.py", "LOADED = object()\n"), ("zz-broken.py", "def (:\n"), ("zz-exit.py", "import sys\nsys.exit(0)\n")):
        with open(os.path.join(d, name), "w") as fh:
            fh.write(body)
    return d


def _exit_2_even_on_systemexit(fn, L):
    try:
        return _raises_exit_2(fn, L)
    except SystemExit:  # the planted library lets the sibling's exit through: that is the failure, not a crash of the harness
        return False


SIBLING_CHECKS = (
    ("a sibling is loaded once: the same module object the second time", lambda L: (_sibling_world(L), L.load_sibling("zz-sibling.py", "zz_sibling") is L.load_sibling("zz-sibling.py", "zz_sibling"))[1]),
    ("its names are reachable", lambda L: L.load_sibling("zz-sibling.py", "zz_sibling").LOADED is not None),
    ("a broken sibling is exit 2 `cannot load`", lambda L: (_sibling_world(L), _raises_exit_2(lambda LL: LL.load_sibling("zz-broken.py", "zz_broken"), L))[1]),
    ("a sibling that calls sys.exit(0) at import is exit 2, never a pass (K-A2-RF9)", lambda L: (_sibling_world(L), _exit_2_even_on_systemexit(lambda LL: LL.load_sibling("zz-exit.py", "zz_exit"), L))[1]),
    ("a missing sibling is exit 2", lambda L: _raises_exit_2(lambda LL: LL.load_sibling("zz-nowhere.py", "zz_nowhere"), L)),
    ("a broken sibling is not remembered as loaded", lambda L: _raises_exit_2(lambda LL: LL.load_sibling("zz-broken.py", "zz_broken"), L) and "zz-broken.py" not in L._SIBLINGS),
)
SIBLING_PLANTS = (
    ("a sibling's SystemExit escapes load_sibling (K-A2-RF9)", [("        except (Exception, SystemExit) as exc:  # a sibling that calls sys.exit(0) at import is not a pass", "        except Exception as exc:")],
     "a sibling that calls sys.exit(0) at import is exit 2, never a pass (K-A2-RF9)"),
    ("a sibling is loaded again every time", [("    if filename not in _SIBLINGS:", "    if True:")], "a sibling is loaded once: the same module object the second time"),
    ("a broken sibling raises its own error", [("        except (Exception, SystemExit) as exc:  # a sibling that calls sys.exit(0) at import is not a pass\n            raise SdrExit(EXIT_CANNOT, \"cannot load %s: %s\" % (filename, exc))", "        except ZeroDivisionError as exc:\n            raise SdrExit(EXIT_CANNOT, \"cannot load %s: %s\" % (filename, exc))")],
     "a broken sibling is exit 2 `cannot load`"),
)


@case(quick=True)
def case_sibling_loads_once_and_a_broken_sibling_is_exit_2():
    run_checks(SIBLING_CHECKS, SIBLING_PLANTS, real=fresh_lib())


# ---------------------------------------------------------------------------
# K-7. The kernel self-checks: the files, not the functions
# ---------------------------------------------------------------------------

INVARIANTS = os.path.join(HERE, "invariants")


def load_module(path, tag):
    spec = importlib.util.spec_from_file_location("%s_%d" % (tag, random.getrandbits(32)), path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def plugin_with(name, edits, tag):
    """A private copy of scripts/invariants/<name> with source edits [(old, new)] (each must occur exactly once), loaded."""
    dst = mutated_scripts([("invariants/" + name, o, n) for o, n in edits], tag)
    return load_module(os.path.join(dst, "invariants", name), "plugin_" + tag)


def hostile_env():
    """Only what a launcher needs to find python: no PYTHONPATH, no HOME, nothing else the module could lean on."""
    return {"PATH": os.environ.get("PATH", "/usr/bin:/bin")}


def isolated_import_ok(directory):
    code = ("import sys, importlib.util\nsys.dont_write_bytecode = True\n"
            "s = importlib.util.spec_from_file_location('sdrlib', sys.argv[1])\nm = importlib.util.module_from_spec(s)\ns.loader.exec_module(m)\n"
            "print('sdrlib', len([n for n in dir(m) if not n.startswith('_')]))\n")
    p = subprocess.run([PY, "-I", "-c", code, os.path.join(directory, "sdrlib.py")], env=hostile_env(), cwd=Tmp.new("iso"), capture_output=True, text=True, timeout=60)
    return p.returncode == 0 and re.fullmatch(r"sdrlib \d+", p.stdout.strip()) is not None


ISOLATED_CHECKS = (("python3 -I imports sdrlib.py from the path it is given, with nothing from its directory or the environment", lambda L: isolated_import_ok(libdir_of(L))),)
ISOLATED_PLANTS = (
    ("sdrlib imports a module that is not there", [("import traceback\n", "import traceback\nimport zz_not_a_module\n")]),
    ("sdrlib needs an environment variable at import", [("sys.dont_write_bytecode = True\n\n# ---", "sys.dont_write_bytecode = True\nZZ_NEEDED = os.environ[\"ZZ_SDR_NEEDED\"]\n\n# ---")]),
    ("sdrlib needs a sibling module of its directory", [("import traceback\n", "import traceback\nimport check_zz_sibling\n")]),
)


@case(quick=True)
def case_isolated_import():
    for name, ok in judge(sdrlib, ISOLATED_CHECKS).items():
        verdict(name, ok is True)
    for title, edits in ISOLATED_PLANTS:
        d = mutated_scripts([("sdrlib.py", o, n) for o, n in edits], "iso")  # a copy that is only written, never imported in this process
        mutant("planted: %s is caught by the isolated import" % title, not isolated_import_ok(d))


KN = None


def kernel_names():
    global KN
    if KN is None:
        KN = load_module(os.path.join(INVARIANTS, "kernel_names.py"), "kernel_names")
    return KN


def _typo_copy(directory, name):
    src = os.path.join(directory, "sdrlib.py")
    dst = os.path.join(Tmp.new("typo"), name)
    with open(src, encoding="utf-8") as fh:
        text = fh.read()
    with open(dst, "w", encoding="utf-8") as fh:
        fh.write(text + "\n\ndef zz_typo(root):\n    return sdrlbi.git(root, 'status')\n")
    return dst


def importer_files(directory):
    """Names of the scripts of `directory` that import sdrlib (the one definition of an importer: kernel_bootstrap's)."""
    kb = load_module(os.path.join(INVARIANTS, "kernel_bootstrap.py"), "kernel_bootstrap")
    out = []
    for f in sorted(os.listdir(directory)):
        if f.endswith(".py") and f != "sdrlib.py":
            with open(os.path.join(directory, f), encoding="utf-8") as fh:
                try:
                    if kb.imports_sdrlib(ast.parse(fh.read())):
                        out.append(f)
                except SyntaxError:
                    out.append(f + " (does not parse)")
    return out


@case(quick=True)
def case_ast_names():
    kn = kernel_names()
    judged = ["sdrlib.py"] + [f for f in ("gate-run.py",) if os.path.isfile(os.path.join(HERE, f))] + [f for f in importer_files(HERE) if f != "gate-run.py"]
    for f in judged:
        verdict("%s has no unresolved name" % f, kn.unresolved_names(os.path.join(HERE, f)) == [])
    typo = _typo_copy(HERE, "sdrlib_typo.py")
    verdict("a planted copy calling sdrlbi.git (a typo of the module name) reports that name", [n for _ln, n in kn.unresolved_names(typo)] == ["sdrlbi"])
    blind = plugin_with("kernel_names.py", [("                loads.append((n.lineno, n.id))", "                pass")], "blind")
    mutant("an ast_names that reads no name passes a file with an unresolved name (K-PD-50)", blind.unresolved_names(typo) == [])
    lenient = plugin_with("kernel_names.py", [("    base = set(dir(builtins)) | set(MODULE_DUNDERS)", "    base = set(dir(builtins)) | set(MODULE_DUNDERS) | {'sdrlbi'}")], "lenient")
    mutant("an ast_names that counts the typo as bound passes it", lenient.unresolved_names(typo) == [])


def judge_importers(directory):
    """(names, problems): the importers of `directory`, each of which must carry the bootstrap block and answer
    `python3 -I <script> --help` with exit 0; an empty list is a problem."""
    names = importer_files(directory)
    problems = []
    if not names:
        problems.append("no script imports sdrlib: an empty list judged nothing")
    for f in names:
        path = os.path.join(directory, f)
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        if sdrlib.BOOTSTRAP_BLOCK not in text:
            problems.append("%s does not carry the bootstrap block" % f)
            continue
        p = subprocess.run([PY, "-I", path, "--help"], env=hostile_env(), cwd=Tmp.new("help"), capture_output=True, text=True, timeout=60)
        if p.returncode != 0:
            problems.append("%s --help under python3 -I exits %d: %s" % (f, p.returncode, (p.stderr or p.stdout).strip()[-200:]))
    return names, problems


def _importer_dir(files):
    d = os.path.join(Tmp.new("imp"), "scripts")
    os.makedirs(d)
    shutil.copy(os.path.join(HERE, "sdrlib.py"), d)
    for name, body in files.items():
        with open(os.path.join(d, name), "w") as fh:
            fh.write(body)
    return d


@case(quick=True)
def case_importers():
    names, problems = judge_importers(HERE)
    RUN.out.write("importers judged: %s\n" % ", ".join(names))
    verdict("every importer of sdrlib carries the bootstrap block and answers --help under python3 -I with exit 0", not problems, "; ".join(problems))
    verdict("check-kernel.py is among the importers judged", "check-kernel.py" in names)
    _n, bad = judge_importers(_importer_dir({}))
    mutant("importers passes when it judged no importer (K-PD-70)", bool(bad) and "no script imports sdrlib" in bad[0])
    _n, bad = judge_importers(_importer_dir({"zz.py": "import sdrlib\nprint('hi')\n"}))
    mutant("an importer with no bootstrap block is refused", any("zz.py does not carry the bootstrap block" in b for b in bad))
    ok_body = "# --- x ---\n" + sdrlib.BOOTSTRAP_BLOCK + "import sys\nsys.exit(1)\n"
    _n, bad = judge_importers(_importer_dir({"zz.py": ok_body}))
    mutant("an importer that answers --help with exit 1 is refused", any("exits 1" in b for b in bad))
    _n, bad = judge_importers(_importer_dir({"zz.py": sdrlib.BOOTSTRAP_BLOCK + "import sys\nsys.exit(0)\n"}))
    verdict("an importer with the block that answers --help with 0 is judged and passes", _n == ["zz.py"] and not bad, str(bad))
    _n, bad = judge_importers(_importer_dir({"zz.py": "import importlib\nimportlib.import_module('sdrlib')\n"}))
    verdict("a script that loads sdrlib by importlib is outside the judged set: the known limit of an ast import", _n == [] and bool(bad))


SUITE = []   # the loader's bookkeeping for the two vocabulary cases (one entry, made by main(): the list of the repository that holds this script)


def vocab():
    """The helper (WORDS, PATTERN, scan, scan_files) of the local list of retired names, or None after the case was recorded NOT RUN: this file
    holds no name, and on a machine without the list the two vocabulary cases cannot judge. A broken list raises (a failed case)."""
    if not SUITE:
        SUITE.append(load_module(os.path.join(INVARIANTS, "_vocab.py"), "vocab").Suite(out=lambda line: None))
    if SUITE[0].state == "broken":
        raise RuntimeError("the local list of retired names could not be judged: %s" % SUITE[0].why)
    if SUITE[0].vocab is None:
        RUN.skip(RUN.current)
        return None
    return SUITE[0].vocab.helper


def helper_with(edits, tag, words):
    """The helper built by a private copy of the loader with source edits [(old, new)] (each must occur exactly once), on the same words."""
    return plugin_with("_vocab.py", edits, tag).Helper(words)


def _strings(V):
    """The (text, must match) table, every word built from the helper's own words."""
    w = V.WORDS
    short, lib, joined, dotted, state = w[0], w[1], w[6], w[7], w[8]
    return [
        ("see `%s/x` for details" % dotted, True), ("path/%s/y" % dotted, True), ("(%s)" % dotted, True), (dotted, True), ("%s/" % dotted, True),
        ("see %s in the notes" % state, True), ("the %s skill" % short, True), ("%s.git(root)" % lib, True), ("%s(x)" % w[10], True),
        ("foo%s" % dotted, False), ("specs/sample/spec.md", False), ("the frozen mode", False), ("a cycle of work", False),
        ("my%sx" % state, False), ("a_%s" % lib, False), ("a %sfoo" % short, False), ("%s_x" % joined, False),
        ("%s_x" % short, True), ("%s2" % short, True), ("use %s_helper(x)" % short, True), (w[2].replace("-", "_"), True), (w[9].replace("-", "_"), True),
        ("a_%s" % short, False), ("%ss" % short, False),
    ]


def vocab_pattern_checks(V):
    """(the table, what is wrong): a row is named by its number, never written out (it is built from the list)."""
    table = _strings(V)
    bad = ["row %d: expected %s" % (i, "a match" if want else "no match") for i, (s, want) in enumerate(table) if bool(V.scan(s)) != want]
    return table, bad


@case(quick=True)
def case_vocabulary_pattern():
    V = vocab()
    if V is None:
        return
    table, bad = vocab_pattern_checks(V)
    verdict("the table of %d strings: every match is found and every non-match is not" % len(table), not bad, "; ".join(bad))
    with open(os.path.join(INVARIANTS, "_vocab.py"), encoding="utf-8") as fh:
        verdict("the helper's own source scans clean", V.scan(fh.read()) == [])
    verdict("the helper's file name scans clean", V.scan_files(os.path.dirname(HERE), ["scripts/invariants/_vocab.py"]) == (1, []))
    old = helper_with([('r"(?<![A-Za-z0-9_])(?:%s)(?![A-Za-z0-9_])"', 'r"\\b(?:%s)\\b"')], "wordbound", V.WORDS)
    mutant("the \\b form of the first draft misses a dot-led word after a backtick or a slash (K-PD-67)", bool(vocab_pattern_checks(old)[1]))
    mutant("a pattern that has no prefix form misses an identifier built on the first word (K-A2-RF10)",
           bool(vocab_pattern_checks(helper_with([('self.PATTERN = re.compile(_STRICT + "|" + _PREFIX, re.IGNORECASE)', "self.PATTERN = re.compile(_STRICT, re.IGNORECASE)")], "noprefix", V.WORDS))[1]))
    mutant("a pattern that keeps the hyphen strict misses the underscore form of a hyphenated word (K-A2-RF10)",
           bool(vocab_pattern_checks(helper_with([('"[-_]" if c in "-_" else re.escape(c)', "re.escape(c)")], "strictsep", V.WORDS))[1]))
    lax = helper_with([("re.IGNORECASE)", "0)")], "case", V.WORDS)
    mutant("a case-sensitive pattern misses an upper-case word", bool(vocab_pattern_checks(lax)[1]) or not lax.scan(V.WORDS[0].upper()))


def judge_scope(V, root, globs):
    n, hits = V.scan_files(root, globs)
    return n > 0 and not hits


@case(quick=True)
def case_vocabulary_scope():
    V = vocab()
    if V is None:
        return
    root = os.path.dirname(HERE)
    cl = load_module(os.path.join(INVARIANTS, "kernel_clean.py"), "kernel_clean")
    n, hits = V.scan_files(root, cl.NEW_SCOPE_GLOBS)
    verdict("the files this migration creates (%d scanned) carry no word of the removed vocabulary" % n, n > 0 and not hits, "; ".join("%s:%d: %s" % h for h in hits[:5]))
    verdict("the scope includes the kernel, the plug-ins and this file", n >= 3)
    mutant("a scope that matched no file is not a pass", not judge_scope(V, root, ("nowhere/*.py",)))
    d = Tmp.new("scope")
    with open(os.path.join(d, "x.txt"), "w") as fh:
        fh.write("a line\nsee %s/y here\n" % V.WORDS[7])
    mutant("a word in a scanned file is found, with its line", V.scan_files(d, ["*.txt"]) == (1, [("x.txt", 2, V.WORDS[7])]))
    with open(os.path.join(d, "bad-%s.txt" % V.WORDS[1]), "w") as fh:
        fh.write("clean text\n")
    mutant("a word in a file NAME is found (line 0)", (0, V.WORDS[1]) in [(h[1], h[2]) for h in V.scan_files(d, ["bad-*.txt"])[1]])



HOOK_PATH = os.path.join(HERE, "hooks", "pre-commit")
HOOK_STUB = ("import sys\nroot = sys.argv[sys.argv.index('--root') + 1]\n"
             "bad = 'BROKEN' in open(root + '/scripts/sdrlib.py').read()\n"
             "print('1 checks, %d failed' % bad)\nsys.exit(1 if bad else 0)\n")


HOOK_KERNEL_STUB = "print('check-kernel: partial run: cases defined 1, executed 1, mutants killed 0 of 0')\n"


def _hook_rc(hook_text, staged, worktree):
    """Run a pre-commit hook in a throw-away repository whose staged `scripts/sdrlib.py` says `staged` and whose working
    copy says `worktree`; the stub checker fails on the word BROKEN. Returns (exit code, temporary directories left)."""
    root = new_repo("hook", {"scripts/sdrlib.py": "good\n", "scripts/check-consistency.py": HOOK_STUB,
                                  "scripts/check-kernel.py": HOOK_KERNEL_STUB})
    tmp = Tmp.new("hook-tmp")
    hook = os.path.join(root, "scripts", "hooks", "pre-commit")
    _w(root, "scripts/hooks/pre-commit", hook_text)
    _w(root, "scripts/sdrlib.py", staged)
    _g(root, "add", "scripts/sdrlib.py")
    _w(root, "scripts/sdrlib.py", worktree)
    env = dict(os.environ, TMPDIR=tmp)
    p = subprocess.run(["bash", hook], cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
    return p.returncode, os.listdir(tmp)


@case(quick=True)
def case_hook_judges_the_staged_tree():
    """The pre-commit hook judges what is staged, not the working tree (K-A2-RF2)."""
    with open(HOOK_PATH, encoding="utf-8") as fh:
        text = fh.read()
    rc, left = _hook_rc(text, "BROKEN\n", "good\n")
    verdict("a defect staged and restored in the working tree is refused", rc == 1, "rc=%s" % rc)
    verdict("the temporary export is removed", left == [], str(left))
    rc2, _l = _hook_rc(text, "good, edited\n", "BROKEN\n")
    verdict("a clean staged tree is accepted whatever the working tree says", rc2 == 0, "rc=%s" % rc2)
    old = ('checker="$snap/scripts/check-consistency.py"\n\noutput="$(py "$checker" --root "$snap" 2>&1)"')
    new = ('checker="$repo/scripts/check-consistency.py"\n\noutput="$(python3 "$checker" --root "$repo" 2>&1)"')
    if text.count(old) != 1:
        raise RuntimeError("planted defect: the hook text changed, %d occurrences" % text.count(old))
    rc3, _l = _hook_rc(text.replace(old, new), "BROKEN\n", "good\n")
    mutant("a hook that runs the working tree's checker accepts the staged defect", rc3 == 0, "rc=%s" % rc3)


# ---------------------------------------------------------------------------
# K-9. The capped runner. Every real scope in these cases has a TINY cap (tens of MB) and a process that allocates a few
# MB, or one that overshoots by about a hundred: never a heavy workload.
# ---------------------------------------------------------------------------

FAKE_ENFORCER = ('echo "$@" >> %s\n'
                 'while [ $# -gt 0 ]; do case "$1" in --scope|--collect|-q|--user) shift;; -p) shift 2;; *) break;; esac; done\n'
                 'exec "$@"\n')


@contextlib.contextmanager
def fake_path(script_body=None, name="systemd-run", only=False):
    """PATH with a directory in front that holds an executable `name` running `script_body` (or no `name` at all when it is
    None); `only` makes that directory the whole PATH (nothing else can be found). Restored on every exit."""
    d = Tmp.new("fakebin")
    if script_body is not None:
        path = os.path.join(d, name)
        with open(path, "w") as fh:
            fh.write("#!/bin/sh\n" + script_body)
        os.chmod(path, 0o755)
    old = os.environ.get("PATH")
    os.environ["PATH"] = d if only else d + os.pathsep + (old or "")
    try:
        yield d
    finally:
        if old is None:
            os.environ.pop("PATH", None)
        else:
            os.environ["PATH"] = old


def _recording_enforcer():
    log = os.path.join(Tmp.new("fakelog"), "args")
    return FAKE_ENFORCER % log, log


def _cap_values(L):
    good = ("512M", "64M", "100M", "1024K", "0.5G", "1G", "1048576", "1.5M")
    bad = ("banana", "", "24g", "-1G", "1..5G", "G", "24GB", " ", "none", "1 G", "1e3", None, 12, True,
           "4G\n", " 4G", "4G ", "\u0664G", "\u0661\u0662M", "0", "0G", "0.0M", "00",
           "0.5", "1", "100", "64K", "1048575", "1.5", "1.0000001M", "99999999999999999999T", "9" * 60, "9999999T")
    ok_good, ok_bad = [], []
    body, _log = _recording_enforcer()
    with fake_path(body):
        for v in good:
            try:
                ok_good.append(L.capped_argv(v, ["true"]) is not None)
            except Exception:
                ok_good.append(False)
        for v in bad:
            try:
                L.capped_argv(v, ["true"])
                ok_bad.append(False)
            except ValueError:
                ok_bad.append(True)
            except Exception:
                ok_bad.append(False)
    return all(ok_good), all(ok_bad)


def _cap_regex(L):
    return (L.CAP_RE.pattern == r"^\d+(\.\d+)?[KMGT]?$"
            and all(L.CAP_RE.match(v) for v in ("24G", "512M", "1.5G", "7")) and not any(L.CAP_RE.match(v) for v in ("none", "24g", "banana", "")))


def _cap_is_size_is_total(L):
    """cap_is_size answers True or False for anything and never raises (a trailing newline reached float() in a library that matched
    with `match` instead of `fullmatch`, and raised: the same ValueError a caller expects from a refusal)."""
    for v in ("24G", "512M", "1.5G", "7", "0.5"):
        if L.cap_is_size(v) is not True:
            return False
    for v in ("4G\n", "G", "", "24g", "1 G", " 4G", "4G ", "\u0664G", "0", "0G", None, 12, True, "none", "1e3"):
        try:
            if L.cap_is_size(v) is not False:
                return False
        except Exception:
            return False
    return True


CAP_REGEX_CHECKS = (
    ("CAP_RE is the size pattern of lane H's contract, nothing else matches", lambda L: _cap_regex(L)),
    ("cap_is_size answers True or False and never raises: a trailing newline is not a size", lambda L: _cap_is_size_is_total(L)),
    ("every size is accepted by capped_argv", lambda L: _cap_values(L)[0]),
    ("`none`, an empty string, a lower-case or malformed size and a non-string raise ValueError (K-PD-58)", lambda L: _cap_values(L)[1]),
)
CAP_REGEX_PLANTS = (
    ("cap_is_size matches instead of fullmatching (a trailing newline reaches float())", [("CAP_RE.fullmatch(cap)", "CAP_RE.match(cap)")],
     "cap_is_size answers True or False and never raises: a trailing newline is not a size"),
    ("a cap below 1 MiB is accepted (K-F4 RF1)", [("    if n < CAP_MIN_BYTES:\n", "    if False:\n")],
     "`none`, an empty string, a lower-case or malformed size and a non-string raise ValueError (K-PD-58)"),
    ("a fraction of a byte is accepted (K-F4 RF1)", [("    if value.denominator != 1:\n", "    if False:\n")],
     "`none`, an empty string, a lower-case or malformed size and a non-string raise ValueError (K-PD-58)"),
    ("a cap beyond the machine's physical memory is accepted (K-F4 RF1)", [("    if ram is not None and n > ram:\n", "    if False:\n")],
     "`none`, an empty string, a lower-case or malformed size and a non-string raise ValueError (K-PD-58)"),
    ("capped_argv accepts a cap that is not a size (K-PD-58)", [("    if not cap_is_size(cap) or len(cap) > CAP_TEXT_MAX:\n", "    if False:\n")],
     "`none`, an empty string, a lower-case or malformed size and a non-string raise ValueError (K-PD-58)"),
    ("a zero cap is accepted (H-F1)", [('    return float(cap.rstrip("KMGT")) > 0', "    return True")],
     "cap_is_size answers True or False and never raises: a trailing newline is not a size"),
    ("Arabic-Indic digits are accepted: the pattern is not ASCII (H-F1)", [('[KMGT]?$", re.ASCII)', '[KMGT]?$")')],
     "`none`, an empty string, a lower-case or malformed size and a non-string raise ValueError (K-PD-58)"),
)


@case()
def case_capped_cap_regex_and_none():
    run_checks(CAP_REGEX_CHECKS, CAP_REGEX_PLANTS)


def _enforcer_when(body, only=False):
    with fake_path(body, only=only):
        return sdrlib_under_test.find_enforcer()


sdrlib_under_test = sdrlib   # run_checks swaps the library per check: the helpers below take it as an argument instead


def _enforcer_found(L):
    body, _log = _recording_enforcer()
    with fake_path(body) as d:
        got = L.find_enforcer()
    return got == [os.path.join(d, "systemd-run")]


def _broken_enforcer_is_none(L):
    # installed (shutil.which finds it) but cannot start a scope: exits 1 for the probe, with or without --user
    with fake_path("exit 1\n", only=True):
        return L.find_enforcer() is None


def _user_fallback(L):
    # a system scope is refused, a --user scope works: the prefix carries --user
    with fake_path('for a in "$@"; do [ "$a" = "--user" ] && exit 0; done\nexit 1\n', only=True) as d:
        return L.find_enforcer() == [os.path.join(d, "systemd-run"), "--user"]


def _absent_enforcer_is_none(L):
    with fake_path(None, only=True):
        return L.find_enforcer() is None


def _probe_is_the_documented_command(L):
    log = os.path.join(Tmp.new("probe"), "args")
    with fake_path('echo "$@" >> %s\nexit 0\n' % log):
        L.find_enforcer()
    with open(log) as fh:
        line = fh.readline().strip()
    return line == "--scope --collect -q -p MemoryMax=1G -p MemorySwapMax=0 true"


ENFORCER_CHECKS = (
    ("an installed systemd-run that starts a scope is the enforcer (its path is the prefix)", _enforcer_found),
    ("an installed systemd-run that cannot start a scope (exit 1) is NOT an enforcer: found by running it, not by which (K-PD-59)", _broken_enforcer_is_none),
    ("a systemd-run that works only with --user gives the prefix [exe, --user]", _user_fallback),
    ("no systemd-run at all is None", _absent_enforcer_is_none),
    ("the probe is the documented command `--scope --collect -q -p MemoryMax=1G -p MemorySwapMax=0 true`", _probe_is_the_documented_command),
)
ENFORCER_PLANTS = (
    ("find_enforcer trusts shutil.which without running anything (K-PD-59)", [('    for extra in ([], ["--user"]):\n        try:\n            p = subprocess.run([exe] + extra + list(ENFORCER_PROBE)',
                                                                           '    return [exe]\n    for extra in ([], ["--user"]):\n        try:\n            p = subprocess.run([exe] + extra + list(ENFORCER_PROBE)')],
     "an installed systemd-run that cannot start a scope (exit 1) is NOT an enforcer: found by running it, not by which (K-PD-59)"),
)


@case()
def case_capped_enforcer_found_by_running_it():
    run_checks(ENFORCER_CHECKS, ENFORCER_PLANTS)


def _unenforceable(L):
    out = []
    for only, body in ((True, None), (True, "exit 1\n")):
        with fake_path(body, only=only):
            try:
                L.capped_argv("1G", ["true"])
                out.append("returned")
            except RuntimeError as exc:
                out.append(str(exc))
            except Exception as exc:
                out.append(type(exc).__name__)
    return out == ["cap-unenforceable", "cap-unenforceable"]


def _unenforceable_runs_nothing(L):
    """run_capped with a cap that cannot be enforced raises before it starts anything: no log file, no process."""
    d = Tmp.new("unenf")
    mark = os.path.join(d, "ran")
    with fake_path("exit 1\n", only=True):
        try:
            L.run_capped("touch %s" % mark, d, None, "1G", 5, os.path.join(d, "log"))
        except RuntimeError as exc:
            return str(exc) == "cap-unenforceable" and not os.path.exists(mark) and not os.path.exists(os.path.join(d, "log"))
    return False


PROBING_ENFORCER = ('case "$*" in *MemoryMax=1G*) ;; *) exit 1;; esac\n'
                    'while [ $# -gt 0 ]; do case "$1" in --scope|--collect|-q|--user) shift;; -p) shift 2;; *) break;; esac; done\nexec "$@"\n')


def _cap_refused_by_the_enforcer(L):
    """An enforcer that starts a 1G scope (the probe find_enforcer runs) and fails any other cap, as systemd does for a value it
    finds out of range: capped_argv raises cap-unenforceable BEFORE a command is handed over, and run_capped starts nothing."""
    d = Tmp.new("capprobe")
    mark = os.path.join(d, "ran")
    out = []
    with fake_path(PROBING_ENFORCER):
        for cap in ("64M", "512M"):
            try:
                L.capped_argv(cap, ["true"])
                out.append("returned")
            except RuntimeError as exc:
                out.append(str(exc))
        try:
            L.run_capped("touch %s" % mark, d, None, "64M", 5, os.path.join(d, "log"))
            out.append("ran")
        except RuntimeError as exc:
            out.append(str(exc))
        ok_1g = L.capped_argv("1G", ["true"])[-1] == "true"
    return out == ["cap-unenforceable"] * 3 and not os.path.exists(mark) and ok_1g


def _cap_is_probed_as_itself(L):
    """The probe is `<enforcer> --scope --collect -q -p MemoryMax=<this cap> -p MemorySwapMax=0 true`, run once before the command
    (the 1G cap is the one find_enforcer already proved, and is not probed again)."""
    body, log = _recording_enforcer()
    with fake_path(body):
        L.capped_argv("64M", ["/bin/sh", "-c", "x"])
        with open(log) as fh:
            lines = [ln.strip() for ln in fh]
        L.capped_argv("1G", ["true"])
        with open(log) as fh:
            after_1g = [ln.strip() for ln in fh]
    return "--scope --collect -q -p MemoryMax=64M -p MemorySwapMax=0 true" in lines and len(after_1g) == len(lines) + 1 and after_1g[-1] == "--scope --collect -q -p MemoryMax=1G -p MemorySwapMax=0 true"


UNENFORCEABLE_CHECKS = (
    ("a cap the enforcer refuses (it starts the 1G probe and fails this one) raises cap-unenforceable before anything is run (K-F4 RF1)", _cap_refused_by_the_enforcer),
    ("a cap other than 1G is probed as itself with the scope arguments of the run, once, before the command (K-F4 RF1)", _cap_is_probed_as_itself),
    ("a cap with no enforcer (no systemd-run, or one that cannot start a scope) raises RuntimeError(\"cap-unenforceable\")", _unenforceable),
    ("run_capped with a cap that cannot be enforced starts nothing and writes no log", _unenforceable_runs_nothing),
)
UNENFORCEABLE_PLANTS = (
    ("the cap is not probed with the enforcer: its failure reads as the command's exit 1 (K-F4 RF1)", [("    if n != CAP_PROBED_BYTES:\n", "    if False:\n")],
     "a cap the enforcer refuses (it starts the 1G probe and fails this one) raises cap-unenforceable before anything is run (K-F4 RF1)"),
    ("the probe asks for the 1G cap whatever the cap is (K-F4 RF1)", [('            p = subprocess.run(prefix + ["true"],', '            p = subprocess.run(scope_argv(enforcer, "1G") + ["true"],')],
     "a cap the enforcer refuses (it starts the 1G probe and fails this one) raises cap-unenforceable before anything is run (K-F4 RF1)"),
    ("the 1G cap is probed again and every cap is probed with another command", [("    if n != CAP_PROBED_BYTES:\n", "    if True:\n")],
     "a cap other than 1G is probed as itself with the scope arguments of the run, once, before the command (K-F4 RF1)"),
    ("capped_argv runs uncapped when there is no enforcer", [('    if enforcer is None:\n        raise RuntimeError(CAP_UNENFORCEABLE)\n', '    if enforcer is None:\n        return list(argv)\n')],
     "a cap with no enforcer (no systemd-run, or one that cannot start a scope) raises RuntimeError(\"cap-unenforceable\")"),
)


@case()
def case_capped_argv_unenforceable_raises():
    run_checks(UNENFORCEABLE_CHECKS, UNENFORCEABLE_PLANTS)


def _argv_shape(L):
    body, log = _recording_enforcer()
    with fake_path(body) as d:
        got = L.capped_argv("512M", ["/bin/sh", "-c", "echo hi"])
    want = [os.path.join(d, "systemd-run"), "--scope", "--collect", "-q", "-p", "MemoryMax=512M", "-p", "MemorySwapMax=0", "/bin/sh", "-c", "echo hi"]
    return got == want


def _argv_is_what_the_scope_ran(L):
    """The fake enforcer records what run_capped handed it: the cap, swap at zero, then the shell and the command."""
    d = Tmp.new("argvrun")
    body, log = _recording_enforcer()
    with fake_path(body):
        res = L.run_capped("echo inside-the-scope", d, None, "64M", 20, os.path.join(d, "log"))
    if not os.path.exists(log):
        return False  # the enforcer was never invoked: the command ran without the scope
    with open(log) as fh:
        lines = [ln.strip() for ln in fh]
    with open(os.path.join(d, "log")) as fh:
        text = fh.read()
    return (res["rc"] == 0 and "inside-the-scope" in text
            and lines[-1] == "--scope --collect -q -p MemoryMax=64M -p MemorySwapMax=0 /bin/sh -c echo inside-the-scope")


ARGV_CHECKS = (
    ("capped_argv is the enforcer prefix, --scope --collect -q, MemoryMax=<cap>, MemorySwapMax=0, then the argv", _argv_shape),
    ("run_capped runs the command inside exactly that scope", _argv_is_what_the_scope_ran),
)
ARGV_PLANTS = (
    ("the scope is started without --collect: every kill leaves a failed unit (K-F4 RF5)", [('["--scope", "--collect", "-q", ', '["--scope", "-q", ')],
     "capped_argv is the enforcer prefix, --scope --collect -q, MemoryMax=<cap>, MemorySwapMax=0, then the argv"),
    ("swap is not limited", [('"-p", "MemorySwapMax=0"]\n\n\ndef capped_argv', ']\n\n\ndef capped_argv')], "capped_argv is the enforcer prefix, --scope --collect -q, MemoryMax=<cap>, MemorySwapMax=0, then the argv"),
    ("the cap is not placed", [('"-p", "MemoryMax=%s" % cap, ', "")], "capped_argv is the enforcer prefix, --scope --collect -q, MemoryMax=<cap>, MemorySwapMax=0, then the argv"),
    ("run_capped does not use capped_argv when it has a cap", [("    if cap is not None:\n        argv = capped_argv(cap, argv)\n", "")],
     "run_capped runs the command inside exactly that scope"),
)


@case()
def case_capped_argv_places_cap_and_swap_zero():
    run_checks(ARGV_CHECKS, ARGV_PLANTS)


RUN_CAPPED_KEYS = {"rc", "reading", "durationS", "timedOut", "peakRssKiB", "peakSource", "load", "logBytes"}


def _keys_and_log(L):
    d = Tmp.new("keys")
    work, logs = os.path.join(d, "work"), os.path.join(d, "logs")
    os.makedirs(work)
    os.makedirs(logs)
    log = os.path.join(logs, "run.log")
    res = L.run_capped("echo to-stdout; echo to-stderr >&2; python3 -c \"print('x' * 200000)\"", work, None, None, 30, log)
    with open(log, encoding="utf-8") as fh:
        text = fh.read()
    return (set(res) == RUN_CAPPED_KEYS and res["rc"] == 0 and res["reading"].code == 0 and res["timedOut"] is False
            and isinstance(res["durationS"], float) and res["logBytes"] == os.path.getsize(log) and res["logBytes"] > 200000
            and "to-stdout" in text and "to-stderr" in text)


def _nothing_else_written(L):
    """No verdict record, no history line, nothing in the working directory or beside the log: only the log file."""
    d = Tmp.new("nowrite")
    work, logs = os.path.join(d, "work"), os.path.join(d, "logs")
    os.makedirs(work)
    os.makedirs(logs)
    L.run_capped("true", work, None, None, 30, os.path.join(logs, "run.log"))
    return os.listdir(work) == [] and os.listdir(logs) == ["run.log"] and sorted(os.listdir(d)) == ["logs", "work"]


def _run_twice_is_not_refused(L):
    d = Tmp.new("again")
    logp = os.path.join(d, "run.log")
    a = L.run_capped("exit 1", d, None, None, 30, logp)
    b = L.run_capped("exit 1", d, None, None, 30, logp)
    return a["rc"] == b["rc"] == 1 and a["reading"].code == b["reading"].code == 1


def _env_is_the_callers(L):
    d = Tmp.new("envr")
    logp = os.path.join(d, "run.log")
    L.run_capped('echo "$SDR_CASE_VAR|${SDR_LOCK_FD-unset}"', d, dict(os.environ, SDR_CASE_VAR="mine", SDR_LOCK_FD="9"), None, 30, logp)
    with open(logp) as fh:
        return fh.read().strip() == "mine|unset"


KEYS_CHECKS = (
    ("run_capped returns exactly the eight documented keys, the output is in the log file and the log's size is logBytes", _keys_and_log),
    ("run_capped writes nothing but its log: no verdict record, no history line, nothing in the working directory (K-PD-62)", _nothing_else_written),
    ("run_capped refuses no re-run: the same failing command twice gives the same answer twice", _run_twice_is_not_refused),
    ("the child gets the caller's environment minus SDR_LOCK_FD", _env_is_the_callers),
)
KEYS_PLANTS = (
    ("no log file is written (K-PD-61)", [("stdout=logfh, stderr=subprocess.STDOUT,", "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,")],
     "run_capped returns exactly the eight documented keys, the output is in the log file and the log's size is logBytes"),
    ("the output is read into this process's memory and returned (K-PD-61)", [('"logBytes": _size_of(log_path)}', '"logBytes": _size_of(log_path), "out": open(log_path).read()}')],
     "run_capped returns exactly the eight documented keys, the output is in the log file and the log's size is logBytes"),
    ("a verdict record is written beside the log (K-PD-62)", [("    duration, load1 = mono() - t0, loadavg()\n", '    duration, load1 = mono() - t0, loadavg()\n    write_json(os.path.join(os.path.dirname(log_path), "verdict.json"), {"rc": rc})\n')],
     "run_capped writes nothing but its log: no verdict record, no history line, nothing in the working directory (K-PD-62)"),
    ("SDR_LOCK_FD reaches the child", [("    env.pop(LOCK_ENV, None)\n    load0, t0 = loadavg(), mono()", "    load0, t0 = loadavg(), mono()")], "the child gets the caller's environment minus SDR_LOCK_FD"),
)


@case()
def case_capped_run_capped_keys_and_log_only():
    run_checks(KEYS_CHECKS, KEYS_PLANTS)


def _timeout_group(L):
    d = Tmp.new("captimeout")
    pidfile = os.path.join(d, "pid")
    t0 = time.monotonic()
    res = L.run_capped("sleep 25 & echo $! > %s; echo before; wait" % pidfile, d, None, None, 1.0, os.path.join(d, "log"))
    took = time.monotonic() - t0
    pid = int(open(pidfile).read().strip())
    time.sleep(0.3)
    survived = alive(pid)
    if survived:
        os.kill(pid, signal.SIGKILL)
    with open(os.path.join(d, "log")) as fh:
        kept = "before" in fh.read()
    return (res["timedOut"] is True and res["reading"].code == 2 and "timeout" in res["reading"].reason and not survived
            and took < 25 * RETURN_FRACTION and kept and res["rc"] == -9)


def _no_timeout_not_flagged(L):
    d = Tmp.new("capnotimeout")
    res = L.run_capped("exit 3", d, None, None, 30, os.path.join(d, "log"))
    return res["timedOut"] is False and res["rc"] == 3 and res["reading"].code == 1


CAP_TIMEOUT_CHECKS = (
    ("on timeout the whole process group dies (a background child too), timedOut is set, the reading is 2 `timeout`, the log keeps what was written (K-PD-60)", _timeout_group),
    ("a command that ends in time is not flagged and an exit 3 reads as an ordinary failure", _no_timeout_not_flagged),
)
CAP_TIMEOUT_PLANTS = (
    ("on timeout only the shell is killed, not its group (K-PD-60)", [("                    timed_out = True\n                    try:\n                        os.killpg(proc.pid, signal.SIGKILL)",
                                                                       "                    timed_out = True\n                    try:\n                        proc.kill()"),
                                                                      ("                try:\n                    os.killpg(proc.pid, signal.SIGKILL)  # no descendant outlives the run, normal exit included\n                except OSError:\n                    pass\n", "")],
     "on timeout the whole process group dies (a background child too), timedOut is set, the reading is 2 `timeout`, the log keeps what was written (K-PD-60)"),
    ("a timed-out run is not flagged", [("                    timed_out = True\n                    try:\n                        os.killpg", "                    timed_out = False\n                    try:\n                        os.killpg")],
     "on timeout the whole process group dies (a background child too), timedOut is set, the reading is 2 `timeout`, the log keeps what was written (K-PD-60)"),
)


@case()
def case_capped_timeout_kills_the_group():
    run_checks(CAP_TIMEOUT_CHECKS, CAP_TIMEOUT_PLANTS)


ALLOC = "python3 -c \"x = bytearray(%d*1024); x[::4096] = b'a' * len(x[::4096])\""  # %d: KiB to allocate


def _peak_and_load(L):
    """A child's peak never reads below this process's resident size at the fork (wait_child's floor), and this process grows as the
    replay goes on (it once hid a fixed 120 MB allocation entirely). So the floor is measured first, with an empty command, and the
    allocation is the floor plus 120 MB: its peak must clear the floor by more than 100000 KiB."""
    d = Tmp.new("peak")
    quiet = L.run_capped("true", d, None, None, 60, os.path.join(d, "log2"))
    floor = quiet["peakRssKiB"] if isinstance(quiet["peakRssKiB"], int) else 0
    res = L.run_capped(ALLOC % (floor + 120 * 1024), d, None, None, 60, os.path.join(d, "log"))
    load = res["load"]
    return (res["rc"] == 0 and isinstance(res["peakRssKiB"], int) and res["peakRssKiB"] > 100000 and res["peakRssKiB"] > floor + 100000
            and isinstance(load, list) and len(load) == 2 and all(isinstance(v, float) for v in load) and L.loadavg() is not None)


def _loadavg_reader(L):
    d = Tmp.new("loadavg")
    import io as _io
    real_open = open
    L.open = lambda path, *a, **k: _io.StringIO("1.50 2.50 3.50 1/200 999\n") if path == "/proc/loadavg" else real_open(path, *a, **k)
    try:
        first_field = L.loadavg() == 1.5
    finally:
        del L.open
    return isinstance(L.loadavg(), float) and L.loadavg() >= 0 and (L.returncode_of(0) == 0) and first_field


PEAK_RECORDED = ("the peak resident set is recorded (an empty command's peak is the floor; an allocation of the floor plus 120 MB reads"
                 " above 100000 KiB and more than 100000 KiB above the floor) and the load is [before, after]")
PEAK_CHECKS = (
    (PEAK_RECORDED, _peak_and_load),
    ("loadavg() reads /proc/loadavg as a float", _loadavg_reader),
)
PEAK_PLANTS = (
    ("loadavg() reads the 5-minute field (s29)", [("float(fh.read().split()[0])", "float(fh.read().split()[1])")], "loadavg() reads /proc/loadavg as a float"),
    ("the peak is never recorded (K-PD-61)", [("            return proc.returncode, int(usage.ru_maxrss)", "            return proc.returncode, None")],
     PEAK_RECORDED),
    ("the load is never recorded", [('"load": [load0, load1] if load0 is not None and load1 is not None else None', '"load": None')],
     PEAK_RECORDED),
)


@case()
def case_capped_peak_and_load_recorded():
    run_checks(PEAK_CHECKS, PEAK_PLANTS)


def _killed_readings(L):
    """Under a (fake) cap a child that is killed shows up as SIGKILL (-9), SIGTERM (-15) or the shell's 137 and 143: every
    one reads code 2 `infrastructure: killed`, never a red. An ordinary exit 1 under the same cap is a red 1."""
    d = Tmp.new("killedcap")
    body, _log = _recording_enforcer()
    seen = {}
    with fake_path(body):
        for label, cmd in (("sigterm", "kill -TERM $$"), ("sigkill", "kill -KILL $$"), ("exit137", "exit 137"), ("exit143", "exit 143"), ("exit1", "exit 1")):
            res = L.run_capped(cmd, d, None, "64M", 30, os.path.join(d, label + ".log"))
            seen[label] = (res["rc"], res["reading"].code, res["reading"].reason)
    return (seen["sigterm"] == (-15, 2, "infrastructure: killed") and seen["sigkill"] == (-9, 2, "infrastructure: killed")
            and seen["exit137"] == (137, 2, "infrastructure: killed") and seen["exit143"] == (143, 2, "infrastructure: killed")
            and seen["exit1"][:2] == (1, 1))


def _killed_uncapped_too(L):
    d = Tmp.new("killeduncap")
    res = L.run_capped("kill -TERM $$", d, None, None, 30, os.path.join(d, "log"))
    return res["rc"] == -15 and res["reading"].code == 2 and "killed" in res["reading"].reason


KILLED_CHECKS = (
    ("under a cap, SIGTERM (-15), SIGKILL (-9), 137 and 143 read code 2 killed, an exit 1 reads 1 (lane H depends on both signals)", _killed_readings),
    ("uncapped, a SIGTERM death is code 2 killed too", _killed_uncapped_too),
)
KILLED_PLANTS = (
    ("only 137 and -9 are killed: a SIGTERM death reads as a red (the memory cap's other face)",
     [("    return isinstance(rc, int) and not isinstance(rc, bool) and (rc < 0 or 129 <= rc <= 192 or rc == 124)", "    return rc in (137, -9)")],
     "under a cap, SIGTERM (-15), SIGKILL (-9), 137 and 143 read code 2 killed, an exit 1 reads 1 (lane H depends on both signals)"),
    ("run_capped reads the return code its own way (a nonzero code is a red)",
     [('else read_rc(rc, "command")', 'else Reading(EXIT_OK if rc == 0 else EXIT_REFUSED, "exit %s" % rc)')],
     "under a cap, SIGTERM (-15), SIGKILL (-9), 137 and 143 read code 2 killed, an exit 1 reads 1 (lane H depends on both signals)"),
)


@case()
def case_capped_a_killed_child_reads_as_infrastructure():
    run_checks(KILLED_CHECKS, KILLED_PLANTS)


def _group_gone_after_normal_exit(L):
    d = Tmp.new("capnormal")
    pidfile = os.path.join(d, "pid")
    res = L.run_capped("sleep 25 & echo $! > %s" % pidfile, d, None, None, 30, os.path.join(d, "log"))
    pid = int(open(pidfile).read().strip())
    time.sleep(0.3)
    survived = alive(pid)
    if survived:
        os.kill(pid, signal.SIGKILL)
    return res["rc"] == 0 and not survived


def _group_gone_when_the_caller_raises(L):
    d = Tmp.new("capraise")
    pidfile = os.path.join(d, "pid")
    real = L.wait_child

    def boom(proc, timeout=None):
        for _ in range(100):  # let the shell write its child's pid first
            if os.path.exists(pidfile) and open(pidfile).read().strip():
                break
            time.sleep(0.05)
        raise KeyboardInterrupt()
    L.wait_child = boom
    raised = False
    try:
        L.run_capped("sleep 25 & echo $! > %s; sleep 25" % pidfile, d, None, None, 30, os.path.join(d, "log"))
    except KeyboardInterrupt:
        raised = True
    finally:
        L.wait_child = real
    pid = int(open(pidfile).read().strip())
    time.sleep(0.3)
    survived = alive(pid)
    if survived:
        os.kill(pid, signal.SIGKILL)
    return raised and not survived


def _stdin_is_dev_null(L):
    d = Tmp.new("capstdin")
    L.run_capped("readlink /proc/self/fd/0", d, None, None, 30, os.path.join(d, "log"))
    with open(os.path.join(d, "log")) as fh:
        return fh.read().strip() == "/dev/null"


def _sigterm_under_a_cap_without_timeout_is_killed(L):
    d = Tmp.new("capterm")
    body, _log = _recording_enforcer()
    with fake_path(body):
        res = L.run_capped("kill -TERM $$", d, None, "64M", 30, os.path.join(d, "log"))
    return res["timedOut"] is False and res["rc"] == -15 and (res["reading"].code, res["reading"].reason) == (2, "infrastructure: killed")


H_CHECKS = (
    ("the whole process group is killed after a normal exit: a background child does not survive (H-F1)", _group_gone_after_normal_exit),
    ("the whole process group is killed when the CALLER raises (H-F1)", _group_gone_when_the_caller_raises),
    ("the child's stdin is /dev/null (H-F1)", _stdin_is_dev_null),
    ("a SIGTERM death under a cap with timedOut false reads code 2 killed, never a red (H-F1)", _sigterm_under_a_cap_without_timeout_is_killed),
)
H_PLANTS = (
    ("no group kill after a normal exit (H-F1)", [("                try:\n                    os.killpg(proc.pid, signal.SIGKILL)  # no descendant outlives the run, normal exit included\n                except OSError:\n                    pass\n", "")],
     "the whole process group is killed after a normal exit: a background child does not survive (H-F1)"),
    ("no group kill when the caller raises (H-F1)", [("            except BaseException:\n                try:\n                    hold.release()  # idempotent: puts back a slot that a signal at release()'s entry kept from being restored\n"
                                                      "                finally:\n                    try:\n                        os.killpg(proc.pid, signal.SIGKILL)\n                    except OSError:\n                        pass\n                raise\n    except OSError as exc:",
                                                     "            except BaseException:\n                raise\n    except OSError as exc:")],
     "the whole process group is killed when the CALLER raises (H-F1)"),
    ("the child inherits stdin (H-F1)", [("stdin=subprocess.DEVNULL, stdout=logfh", "stdin=subprocess.PIPE, stdout=logfh")], "the child's stdin is /dev/null (H-F1)"),
)


@case()
def case_capped_group_stdin_and_sigterm_rules_of_lane_h():
    run_checks(H_CHECKS, H_PLANTS)


def _atomic_needs_its_directory(L):
    d = Tmp.new("atomicdir")
    missing = os.path.join(d, "not", "there", "f.json")
    try:
        L.write_atomic(missing, "x")
        return False
    except FileNotFoundError:
        return not os.path.exists(os.path.join(d, "not"))


ATOMIC_DIR_CHECKS = (("write_atomic does not create the parent directory: a missing one raises and nothing is created (H-F1)", _atomic_needs_its_directory),)
ATOMIC_DIR_PLANTS = (
    ("write_atomic creates the parent directory (H-F1)", [("    d = os.path.dirname(os.path.abspath(path))\n    tmp = _tmp_name(os.path.abspath(path))", "    d = os.path.dirname(os.path.abspath(path))\n    os.makedirs(d, exist_ok=True)\n    tmp = _tmp_name(os.path.abspath(path))")],
     "write_atomic does not create the parent directory: a missing one raises and nothing is created (H-F1)"),
)


@case()
def case_files_write_atomic_does_not_create_the_parent_directory():
    run_checks(ATOMIC_DIR_CHECKS, ATOMIC_DIR_PLANTS)


def _real_scope(L):
    """With a real enforcer: a 24M scope kills a process that wants about 120 MB (code 2 killed, never a red) and lets one
    that wants a few MB finish with its peak recorded. Both are tiny. Where no scope can be started the case says
    `NOT EXECUTED` by name and records no verdict for it."""
    d = Tmp.new("realscope")
    big = "python3 -c \"x = bytearray(120*1024*1024); x[::4096] = b'a' * len(x[::4096])\""
    small = "python3 -c \"x = bytearray(4*1024*1024); x[::4096] = b'a' * len(x[::4096])\""
    killed = L.run_capped(big, d, None, "24M", 60, os.path.join(d, "big.log"))
    fine = L.run_capped(small, d, None, "64M", 60, os.path.join(d, "small.log"))
    return (killed["reading"].code == 2 and "killed" in killed["reading"].reason and killed["rc"] != 0
            and fine["rc"] == 0 and fine["reading"].code == 0 and isinstance(fine["peakRssKiB"], int))


@case()
def case_capped_a_real_scope_enforces_a_tiny_cap():
    enforcer = sdrlib.find_enforcer()
    if enforcer is None:
        RUN.out.write("  NOT EXECUTED capped_a_real_scope_enforces_a_tiny_cap: no systemd scope can be started here (find_enforcer() is None)\n")
        verdict("find_enforcer() is None on this machine: the real-scope case was not executed, and says so", sdrlib.find_enforcer() is None)
        return
    verdict("a real systemd scope with a 24M cap kills a 120 MB allocation as infrastructure and runs a 4 MB one", _real_scope(sdrlib))
    mutant("a library that reads a killed child as a red does not pass the real-scope case",
           _real_scope(lib_with([('else read_rc(rc, "command")', 'else Reading(EXIT_OK if rc == 0 else EXIT_REFUSED, "exit %s" % rc)')], "realscope")) is False)


# ---------------------------------------------------------------------------
# K-14. The kernel's own scripts under a scrubbed environment (the idea of the old portability check, for gate-run.py and
# check-kernel.py only): no HOME, a C locale and a UTF-8 locale, and a stub that leaves a mark when anything imports `socket`.
# ---------------------------------------------------------------------------

SCRUBBED_SCRIPTS = ("gate-run.py", "check-kernel.py")


def _help_runs(scripts_dir, env, isolated=True):
    """[(script, exit code, a traceback was printed)] of `--help` for each importer, in a temporary working directory."""
    cwd = Tmp.new("scrub-cwd")
    out = []
    for name in SCRUBBED_SCRIPTS:
        argv = [PY] + (["-I"] if isolated else []) + [os.path.join(scripts_dir, name), "--help"]
        p = subprocess.run(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        out.append((name, p.returncode, b"Traceback" in p.stderr or b"cannot import" in p.stderr))
    return out


def _clean_env(**extra):
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin")}
    env.update(extra)
    return env


def _all_help_ok(runs):
    return len(runs) == len(SCRUBBED_SCRIPTS) and all(rc == 0 and not tb for _n, rc, tb in runs)


NO_HOME_ANCHOR = "sys.dont_write_bytecode = True\n\n# ---"


@case()
def case_scrubbed_environment_no_home():
    verdict("both importers answer --help with exit 0 under python3 -I with no HOME and nothing else in the environment",
            _all_help_ok(_help_runs(HERE, _clean_env())), str(_help_runs(HERE, _clean_env())))
    planted = mutated_scripts([("sdrlib.py", NO_HOME_ANCHOR, 'sys.dont_write_bytecode = True\nHOME_NEEDED = os.environ["HOME"]\n\n# ---')], "nohome")
    mutant("a library that needs HOME at import is caught", not _all_help_ok(_help_runs(planted, _clean_env())))


@case()
def case_scrubbed_environment_locales():
    ascii_env = _clean_env(LC_ALL="C", LANG="C", PYTHONUTF8="0", PYTHONCOERCECLOCALE="0", PYTHONIOENCODING="ascii:strict")
    utf_env = _clean_env(LC_ALL="C.UTF-8", LANG="C.UTF-8")
    verdict("both importers answer --help with exit 0 under a C locale with strict ASCII streams (python3 without -I, which would ignore the PYTHON* variables)", _all_help_ok(_help_runs(HERE, ascii_env, isolated=False)), str(_help_runs(HERE, ascii_env, isolated=False)))
    verdict("both importers answer --help with exit 0 under a UTF-8 locale", _all_help_ok(_help_runs(HERE, utf_env, isolated=False)), str(_help_runs(HERE, utf_env, isolated=False)))
    planted = mutated_scripts([("sdrlib.py", NO_HOME_ANCHOR, 'sys.dont_write_bytecode = True\nACCENT = sys.stdout.write("\\u00e9\\n")\n\n# ---')], "locale")
    mutant("a library that writes a non-ASCII letter through the locale's encoding is caught under a C locale", not _all_help_ok(_help_runs(planted, ascii_env, isolated=False)))
    mutant("the same library is fine under a UTF-8 locale (the plant is the locale, not the text)", _all_help_ok(_help_runs(planted, utf_env, isolated=False)))


@case()
def case_scrubbed_environment_socket_stub_is_never_imported():
    stub, marks = Tmp.new("scrub-stub"), Tmp.new("scrub-marks")
    with open(os.path.join(stub, "socket.py"), "w") as fh:
        fh.write("import os\nopen(os.path.join(os.environ['SDR_STUB_MARKS'], 'socket-imported'), 'w').close()\nraise ImportError('the scrubbed-environment stub')\n")
    env = _clean_env(PYTHONPATH=stub, SDR_STUB_MARKS=marks)
    runs = _help_runs(HERE, env, isolated=False)
    verdict("both importers answer --help with exit 0 with the stub on PYTHONPATH", _all_help_ok(runs), str(runs))
    verdict("the stub was never imported: no script opens a socket", os.listdir(marks) == [], str(os.listdir(marks)))
    planted = mutated_scripts([("gate-run.py", "import argparse\n", "import argparse\nimport socket\n")], "socket")
    runs2 = _help_runs(planted, env, isolated=False)
    mutant("a script that imports socket leaves the mark and is caught", os.listdir(marks) == ["socket-imported"] and not _all_help_ok(runs2))


def _hook_stage(hook_text, stage, extra=None, env=None):
    """Run a pre-commit hook in a throw-away repository that tracks a stub checker, `scripts/sdrlib.py` and the kernel stub
    (and `extra` {path: text}); `stage(root)` makes and stages the change under test. Returns (exit code, stderr text,
    temporary directories left)."""
    root = new_repo("hookx", dict({"scripts/sdrlib.py": "good\n", "scripts/check-consistency.py": HOOK_STUB,
                                   "scripts/check-kernel.py": HOOK_KERNEL_STUB}, **(extra or {})))
    tmp = Tmp.new("hookx-tmp")
    hook = os.path.join(root, "scripts", "hooks", "pre-commit")
    _w(root, "scripts/hooks/pre-commit", hook_text)
    stage(root)
    p = subprocess.run(["bash", hook], cwd=root, env=dict(os.environ, TMPDIR=tmp, **(env or {})), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
    return p.returncode, p.stderr.decode("utf-8", "replace"), os.listdir(tmp)


def _stage_delete(rel):
    return lambda root: _g(root, "rm", "-q", rel)


def _stage_symlink(rel):
    def go(root):
        os.remove(os.path.join(root, rel))
        os.symlink("nowhere-at-all", os.path.join(root, rel))
        _g(root, "add", rel)
    return go


def _stage_untrack(rel):
    return lambda root: _g(root, "rm", "-q", "--cached", rel)


@case(quick=True)
def case_hook_judges_deletions_and_type_changes():
    """A commit made only of deletions or type changes is judged (K-B0a): `--diff-filter=ACMR` skipped it."""
    with open(HOOK_PATH, encoding="utf-8") as fh:
        text = fh.read()
    verdict("the hook's filter names deletions and type changes (ACMRDT)", "--diff-filter=ACMRDT" in text)
    reverted = text.replace("--diff-filter=ACMRDT", "--diff-filter=ACMR")
    for label, stage in (("a commit that only deletes sdrlib.py", _stage_delete("scripts/sdrlib.py")),
                         ("a commit that only turns sdrlib.py into a link", _stage_symlink("scripts/sdrlib.py"))):
        rc, err, left = _hook_stage(text, stage)
        verdict("%s is refused (rc 1, the staged tree is judged)" % label, rc == 1, "rc=%s %s" % (rc, err[-300:]))
        verdict("%s leaves no temporary export" % label, left == [], str(left))
        rc2, _e, _l = _hook_stage(reverted, stage)
        mutant("a filter without D and T accepts %s" % label, rc2 == 0, "rc=%s" % rc2)
    rc, _e, _l = _hook_stage(text, lambda root: _w(root, "scripts/sdrlib.py", "good, edited\n") or _g(root, "add", "scripts/sdrlib.py"))
    verdict("an ordinary clean edit is still accepted", rc == 0, "rc=%s" % rc)


@case(quick=True)
def case_hook_refuses_a_commit_whose_staged_tree_has_no_checker():
    """The checker exists in HEAD or the working tree and not in the staged tree: refused with a sentence, never skipped (K-B0c)."""
    with open(HOOK_PATH, encoding="utf-8") as fh:
        text = fh.read()
    skip_new = ('if [[ ! -f "$snap/scripts/check-consistency.py" ]]; then')
    if not verdict("the hook refuses, in one place, a staged tree with no checker", text.count(skip_new) == 1):
        return
    start = text.index(skip_new)
    end = text.index("\nfi\n", start) + len("\nfi\n")
    silent = text[:start] + '[[ -f "$snap/scripts/check-consistency.py" ]] || exit 0\n' + text[end:]
    early_new = '[[ -f "$checker" ]] || git cat-file -e "HEAD:scripts/check-consistency.py" 2>/dev/null || exit 0\n'
    if not verdict("the hook's early test also asks HEAD for the checker", text.count(early_new) == 1):
        return
    early_old = text.replace(early_new, '[[ -f "$checker" ]] || exit 0\n')
    for label, stage, planted in (("`git rm --cached` of the checker (the file stays in the working tree)", _stage_untrack("scripts/check-consistency.py"), silent),
                                  ("`git rm` of the checker (the working tree loses it too)", _stage_delete("scripts/check-consistency.py"), early_old)):
        rc, err, left = _hook_stage(text, stage)
        verdict("%s is refused" % label, rc == 1, "rc=%s" % rc)
        verdict("%s: the refusal says why" % label, "not part of the staged tree" in err, err[-300:])
        rc2, _e, _l = _hook_stage(planted, stage)
        mutant("a hook that skips when the staged tree has no checker accepts %s" % label, rc2 == 0, "rc=%s" % rc2)
        verdict("%s leaves no temporary export" % label, left == [], str(left))


# ---------------------------------------------------------------------------
# K-10. The verdict store and the history reader
# ---------------------------------------------------------------------------

T1, T2 = "a" * 64, "b" * 64
PIPELINE = json.dumps({"gate": "echo gate", "barrierGate": "echo barrier", "postMerge": "echo post", "confirmed": True})


def _store_repo(tag):
    return new_repo("store-" + tag, {"docs/process/pipeline.json": PIPELINE, "src/a.py": "x = 1\n"})


def _stage(T, exit_code, **extra):
    """A whole stage record for the command `cmd` (the shape gate-run.py writes; a green is read only from a whole one)."""
    import hashlib
    return dict({"T": T, "exit": exit_code, "schema": 1, "key": sdrlib.gate_key(T, "cmd"), "cmd": "gate", "tip": "t" * 40, "main0": "m" * 40,
                 "commandSha256": hashlib.sha256(b"cmd").hexdigest(), "logSha256": "ab" * 32}, **extra)


def _hist(L, root, *rows, raw=None):
    path = L.gate_history_path(root)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        for r in rows:
            fh.write((json.dumps(r) + "\n").encode("utf-8"))
        if raw:
            fh.write(raw)
    return path


def _one_file_per_tree_and_command(L):
    root = _store_repo("paths")
    a, b = L.gate_stage_path(root, T1, "cmd"), L.gate_stage_path(root, T2, "cmd")
    c = L.gate_stage_path(root, T1, "other")
    same = L.gate_stage_path(root, T1, "cmd")
    inside = os.path.dirname(a) == os.path.join(L.store_dir(root), "gate") and re.match(r"^[0-9a-f]{16}\.json$", os.path.basename(a)) is not None  # the key is 16 hex and the file is <key>.json
    default = L.gate_stage_path(root, T1) == L.gate_stage_path(root, T1, "echo gate")
    # K-F5 (R2F8): the kind is part of the path now, so the explicit-command form names its kind too; and one command in two kinds is two files
    kinds = (L.gate_stage_path(root, T1, kind="barrier") == L.gate_stage_path(root, T1, "echo barrier", "barrier")
             and L.gate_stage_path(root, T1, kind="postmerge") == L.gate_stage_path(root, T1, "echo post", "postmerge")
             and L.gate_stage_path(root, T1, "echo x") != L.gate_stage_path(root, T1, "echo x", "barrier"))
    return len({a, b, c}) == 3 and a == same and inside and default and kinds and not os.path.exists(L.store_dir(root))


def _command_is_mains(L):
    root = _store_repo("cmdmain")
    _w(root, "docs/process/pipeline.json", json.dumps({"gate": "echo edited", "barrierGate": "x", "postMerge": "y"}))
    got = (L.gate_command(root), L.gate_command(root, "barrier"), L.gate_command(root, "postmerge"))
    none = _store_repo("nocmd")
    _g(none, "rm", "-q", "docs/process/pipeline.json")
    _g(none, "commit", "-q", "-m", "no config")
    try:
        L.gate_command(root, "nonsense")
        bad_kind = False
    except Exception as exc:
        bad_kind = type(exc).__name__ == "SdrExit"
    return got == ("echo gate", "echo barrier", "echo post") and L.gate_command(none) == "" and bad_kind


def _first_writer_wins(L):
    root = _store_repo("first")
    won1, path = L.write_gate_stage(root, _stage(T1, 0, who="first"), "cmd")
    won2, path2 = L.write_gate_stage(root, _stage(T1, 0, who="second"), "cmd")
    keep = L.read_gate_stage(root, T1, "cmd")["who"] == "first"
    r1, _p = L.write_gate_stage(root, _stage(T2, 1, who="first"), "cmd")
    r2, _p = L.write_gate_stage(root, _stage(T2, 1, who="second"), "cmd")
    return won1 is True and won2 is False and path == path2 and keep and r1 is True and r2 is False and L.read_gate_stage(root, T2, "cmd")["who"] == "first"


def _red_replaces_green(L):
    root = _store_repo("redgreen")
    L.write_gate_stage(root, _stage(T1, 0, who="green"), "cmd")
    won, _p = L.write_gate_stage(root, _stage(T1, 1, who="red"), "cmd")
    st = L.read_gate_stage(root, T1, "cmd")
    return won is False and st["who"] == "red" and st["exit"] == 1 and os.listdir(os.path.join(L.store_dir(root), "gate")) == [os.path.basename(L.gate_stage_path(root, T1, "cmd"))]


def _by_sequence(L):
    root = _store_repo("seq")
    out = {}
    for label, seq in (("gr", (0, 1)), ("rg", (1, 0)), ("gg", (0, 0)), ("rr", (1, 1))):
        T = hashlib_sha(label)
        for i, code in enumerate(seq):
            L.write_gate_stage(root, _stage(T, code, n=i), "cmd")
        out[label] = (L.read_gate_stage(root, T, "cmd")["exit"], L.read_gate_stage(root, T, "cmd")["n"])
    return out == {"gr": (1, 1), "rg": (1, 0), "gg": (0, 0), "rr": (1, 0)}


def hashlib_sha(text):
    import hashlib
    return hashlib.sha256(text.encode()).hexdigest()


def _stage_refusals(L):
    root = _store_repo("stagebad")
    try:
        L.write_gate_stage(root, {"exit": 0}, "cmd")
        nameless = False
    except Exception as exc:
        nameless = type(exc).__name__ == "Cannot"
    p = L.gate_stage_path(root, T1, "cmd")
    os.makedirs(os.path.dirname(p))
    with open(p, "w") as fh:
        fh.write("[1, 2]\n")
    try:
        L.read_gate_stage(root, T1, "cmd")
        notobj = False
    except Exception as exc:
        notobj = type(exc).__name__ == "Cannot"
    return nameless and notobj and L.read_gate_stage(root, T2, "cmd") is None


STAGE_CHECKS = (
    ("a verdict is one file per (tree, command) under <store>/gate/<key>.json; the default command is main's and each kind reads its own key", _one_file_per_tree_and_command),
    ("the command comes from main's pipeline.json, never the working tree's; none is the empty string; an unknown kind is exit 2", _command_is_mains),
    ("the first writer wins: two greens keep the first, two reds keep the first (K-PD-47)", _first_writer_wins),
    ("a later red replaces a green and the file holds the red (K-PD-48)", _red_replaces_green),
    ("by sequence: green then red is red, red then green is red, two greens keep the first, two reds keep the first (K-PD-47, K-PD-48)", _by_sequence),
    ("a stage without a tree is refused and a stage file that is not an object is exit 2", _stage_refusals),
)
STAGE_PLANTS = (
    ("a green replaces a red (K-PD-47)", [('    if obj.get("exit") != 0:\n        old = read_json(path)\n        if isinstance(old, dict) and old.get("exit") == 0:\n            write_atomic(path, data)\n',
                                           '    write_atomic(path, data)\n')],
     "by sequence: green then red is red, red then green is red, two greens keep the first, two reds keep the first (K-PD-47, K-PD-48)"),
    ("a red does not replace a green (K-PD-48)", [('if isinstance(old, dict) and old.get("exit") == 0:', 'if isinstance(old, dict) and old.get("exit") == -1:')],
     "a later red replaces a green and the file holds the red (K-PD-48)"),
    ("the verdict is one file for the tree whatever the command", [('    return os.path.join(store_dir(root), "gate", "%s.json" % gate_key(T, command, kind))', '    return os.path.join(store_dir(root), "gate", "%s.json" % gate_key(T, "", kind))')],
     "a verdict is one file per (tree, command) under <store>/gate/<key>.json; the default command is main's and each kind reads its own key"),
    ("barrier and postmerge read the gate key", [('    cmd = config(root).get(_gate_kind(kind))', '    cmd = config(root).get("gate")')],
     "the command comes from main's pipeline.json, never the working tree's; none is the empty string; an unknown kind is exit 2"),
)


@case()
def case_stage_is_one_file_per_tree_and_command():
    run_checks(STAGE_CHECKS[:2] + STAGE_CHECKS[5:], STAGE_PLANTS[2:] + ())


@case()
def case_stage_first_writer_wins():
    run_checks(STAGE_CHECKS[2:3], (("the verdict is replaced by every writer, not published once (K-PD-47)",
                                    [("    if publish_new(path, data):\n        return True, path\n", "    os.makedirs(os.path.dirname(path), exist_ok=True)\n    if write_atomic(path, data) is None:\n        return True, path\n")], STAGE_CHECKS[2][0]),))


@case()
def case_stage_a_later_red_replaces_a_green():
    run_checks(STAGE_CHECKS[3:4], STAGE_PLANTS[1:2])


@case()
def case_stage_writes_by_sequence():
    run_checks(STAGE_CHECKS[4:5], STAGE_PLANTS[0:1])


def _kind_rows(L):
    root = _store_repo("kindrows")
    key = L.gate_key(T1, "cmd")
    _hist(L, root, {"kind": "sweep", "key": key, "ran": 1}, {"key": key, "ran": 0, "cmd": "gate"}, {"key": key, "ran": None},
          {"key": key, "ran": 2, "killed": True}, {"key": key, "ran": True}, {"key": key, "ran": 0, "treeChanged": True})
    only_noise = L.red_in_history(root, key) is False
    # K-F5 (R2F1): a row whose gate changed the tree carries the gate's OWN exit in `ran`: when that is a red it is owed (it was `no red` before, which let a
    # red that touched the tree be retried until green); one whose gate passed (ran 0) is no red
    _hist(L, root, {"key": key, "ran": 1, "treeChanged": True, "exit": 2})
    touched_red = L.red_in_history(root, key) is True
    _hist(L, root, {"kind": "sweep", "key": key, "ran": 1}, {"key": key, "ran": 1, "cmd": "gate"})
    real = L.red_in_history(root, key) is True
    _hist(L, root, {"key": "0" * 16, "ran": 1})
    other = L.red_in_history(root, key) is False
    return only_noise and touched_red and real and other and L.red_in_history(_store_repo("nohist"), key) is False


def _cannot(fn):
    try:
        fn()
        return None
    except Exception as exc:
        return str(exc) if any(c.__name__ == "Cannot" for c in type(exc).__mro__) else "crash %s: %s" % (type(exc).__name__, exc)


def _is(fn, want):
    """fn() == want; a raise is not equal (a planted defect that raises is a False, not a crash of the check)."""
    try:
        return fn() == want
    except Exception:
        return False


def _corrupt_history(L):
    key = L.gate_key(T1, "cmd")
    res = {}
    for label, raw in (("utf8", b'\xff\xfe{"key": 1}\n'), ("nested", b"[" * 200000 + b"\n"), ("long", b"x" * (L.HISTORY_LINE_MAX + 10) + b"\n")):
        root = _store_repo("corrupt-" + label)
        _hist(L, root, raw=raw)
        res[label] = _cannot(lambda: L.red_in_history(root, key))
    root = _store_repo("corrupt-dir")
    os.makedirs(L.gate_history_path(root))
    res["dir"] = _cannot(lambda: list(L.history_rows(root)))
    root = _store_repo("corrupt-trunc")
    _hist(L, root, {"key": key, "ran": 0}, raw=b'{"key": "abc", "ra')
    trunc = _is(lambda: L.red_in_history(root, key), False)
    root = _store_repo("corrupt-before")
    _hist(L, root, {"key": key, "ran": 1}, raw=b"\xff\xff\n")
    before = _is(lambda: L.red_in_history(root, key), True)
    root = _store_repo("corrupt-after")
    _hist(L, root, {"key": key, "ran": 0}, raw=b"\xff\xff\n")
    after = _cannot(lambda: L.red_in_history(root, key))
    root = _store_repo("corrupt-middle")
    _hist(L, root, raw=('{"key": "%s", "ran": 0}\nnot json at all\n{"key": "%s", "ran": 1}\n' % (key, key)).encode("utf-8"))
    middle = _cannot(lambda: L.red_in_history(root, key))  # a line that is not JSON in the MIDDLE is no truncated append: the history is unreadable (K-F6 K-REV-2)
    try:
        L.red_in_history(root, key)
        said = None
    except Exception as exc:  # the mutated copy's classes are its own
        said = exc
    names_it = (said is not None and said.code == 2 and said.state == "history-corrupt" and "line 2 of" in said.message and L.gate_history_path(root) in said.message
                and "remove only that line" in said.message and "do not delete the file" in said.message)
    root = _store_repo("corrupt-trunc-red")
    _hist(L, root, {"key": key, "ran": 1}, raw=b'{"key": "abc", "ra')
    trunc_red = _is(lambda: L.red_in_history(root, key), True)  # the red before a truncated last line is still seen
    root = _store_repo("corrupt-trunc-ok")
    _hist(L, root, {"key": key, "ran": 1}, raw=b'{"key": "abc", "ran": 0}')
    whole_last = _is(lambda: list(L.history_rows(root))[-1], {"key": "abc", "ran": 0})  # a last line with no newline that IS JSON is a row
    root = _store_repo("corrupt-trunc-cut")
    _hist(L, root, raw=b'{"a": 1}\n{"k": "\xe2\x82')
    cut_utf8 = _is(lambda: list(L.history_rows(root)), [{"a": 1}])  # an append cut inside a multi-byte character is a truncated last line too
    reasons = all(isinstance(v, str) and v.startswith("gate history unreadable:") for v in list(res.values()) + [after, middle])
    stage = _store_repo("corrupt-stage")
    L.write_gate_stage(stage, _stage(T1, 0), "cmd")
    _hist(L, stage, raw=b"\xff\n")
    green_is_cannot = _cannot(lambda: L.read_gate_stage(stage, T1, "cmd")) is not None
    return reasons and trunc and before and green_is_cannot and middle is not None and names_it and trunc_red and whole_last and cut_utf8


def _history_red_wins(L):
    root = _store_repo("redwins")
    L.write_gate_stage(root, _stage(T1, 0), "cmd")
    _hist(L, root, {"key": L.gate_key(T1, "cmd"), "ran": 1})
    st = L.read_gate_stage(root, T1, "cmd")
    clean = _store_repo("redwins2")
    L.write_gate_stage(clean, _stage(T1, 0), "cmd")
    return st["exit"] == 1 and st.get("historyRed") is True and L.read_gate_stage(clean, T1, "cmd")["exit"] == 0


CORRUPT_CHECK = "an unreadable history is Cannot `gate history unreadable` (bad UTF-8, nesting, an overlong line, a directory); only a truncated LAST line (no newline) is skipped, a non-JSON line anywhere else is exit 2 `history-corrupt` naming the file and line; a red before a bad line is seen; a green after one is Cannot (K-PD-44, K-PD-45, K-F6 K-REV-2)"
HISTORY_CHECKS = (
    ("a row with a `kind` key, a killed run, a run with no int `ran` and a row of another key are no red; a real red is (K-PD-46)", _kind_rows),
    (CORRUPT_CHECK, _corrupt_history),
    ("a red in the history overrides a green stage file (K-PD-48)", _history_red_wins),
)
HISTORY_PLANTS = (
    ("a red whose gate changed the tree is no red (K-F5 R2F1)", [('                and isinstance(row.get("ran"), int)', '                and row.get("treeChanged") is not True and isinstance(row.get("ran"), int)')],
     "a row with a `kind` key, a killed run, a run with no int `ran` and a row of another key are no red; a real red is (K-PD-46)"),
    ("a non-JSON line in the middle of the file is skipped again (K-F6 K-REV-2)", [("                    if last_unterminated:\n                        return  # the truncated", "                    if True:\n                        continue  # the truncated")],
     CORRUPT_CHECK),
    ("a truncated last line is refused (K-F6 K-REV-2)", [("                    if last_unterminated:\n                        return  # the truncated", "                    if False:\n                        return  # the truncated")],
     CORRUPT_CHECK),
    ("history_rows swallows an unreadable line (K-PD-44)", [('                    raise HistoryCorrupt(path, lineno, why)', "                    continue")],
     CORRUPT_CHECK),
    ("the corrupt history is not state history-corrupt (K-F6 K-REV-2)", [('        self.state = "history-corrupt"', '        self.state = "doubtful"')],
     CORRUPT_CHECK),
    ("the corrupt line's number is wrong (K-F6 K-REV-2)", [("                lineno += 1\n", "                lineno += 2\n")],
     CORRUPT_CHECK),
    ("the repair advice is missing (K-F6 K-REV-2)", [("you cannot recover, remove only that line (do not delete", "you cannot recover, remove it (do not delete")],
     CORRUPT_CHECK),
    ("a red recorded before a bad line is forgotten (K-PD-45)", [('    for row in history_rows(root):\n        if (isinstance(row, dict) and "kind" not in row and row.get("key") == key',
                                                                   '    for row in list(history_rows(root)):\n        if (isinstance(row, dict) and "kind" not in row and row.get("key") == key')],
     CORRUPT_CHECK),
    ("a history row with a `kind` key counts as a gate run (K-PD-46)", [('isinstance(row, dict) and "kind" not in row and row.get("key") == key and row.get("killed") is not True',
                                                                       'isinstance(row, dict) and row.get("key") == key and row.get("killed") is not True')],
     "a row with a `kind` key, a killed run, a run with no int `ran` and a row of another key are no red; a real red is (K-PD-46)"),
    ("a green stage file hides the history's red", [('    if code == 0 and red_in_history(root, key):', '    if False:')],
     "a red in the history overrides a green stage file (K-PD-48)"),
    ("a killed run counts as a red", [('and row.get("killed") is not True\n                and isinstance(row.get("ran")', 'and isinstance(row.get("ran")')],
     "a row with a `kind` key, a killed run, a run with no int `ran` and a row of another key are no red; a real red is (K-PD-46)"),
)


@case()
def case_history_reader_skips_kind_rows():
    run_checks(HISTORY_CHECKS[:1], tuple(pl for pl in HISTORY_PLANTS if pl[2] != CORRUPT_CHECK and pl[2].startswith("a row with a `kind`")))


@case()
def case_history_corrupt_is_cannot_never_green():
    run_checks(HISTORY_CHECKS[1:2], tuple(pl for pl in HISTORY_PLANTS if pl[2] == CORRUPT_CHECK))


@case()
def case_history_red_overrides_a_green_stage_file():
    run_checks(HISTORY_CHECKS[2:3], tuple(pl for pl in HISTORY_PLANTS if pl[2].startswith("a red in the history overrides")))


HOOK_GATE_GOOD = "print('gate-run: selftest 3 cases ok, 0 planted defects killed')\n"
HOOK_GATE_BAD = "import sys\nprint('FAILED a quick case')\nprint('gate-run: selftest failed: a')\nsys.exit(1)\n"


def _stage_text(rel, text):
    def go(root):
        _w(root, rel, text)
        _g(root, "add", rel)
    return go


@case(quick=True)
def case_hook_runs_the_gate_runner_quick_selftest():
    """A commit that stages scripts/gate-run.py runs its quick self-test; a failing one stops the commit; a missing script is a
    sentence of its own, never a silent skip (K-B14, K-PD-72 for this tier)."""
    with open(HOOK_PATH, encoding="utf-8") as fh:
        text = fh.read()
    extra = {"scripts/gate-run.py": HOOK_GATE_GOOD}
    rc, err, left = _hook_stage(text, _stage_text("scripts/gate-run.py", HOOK_GATE_GOOD + "# edited\n"), extra)
    verdict("a staged gate-run.py with a passing quick self-test is accepted", rc == 0, "rc=%s %s" % (rc, err[-300:]))
    rc2, err2, left2 = _hook_stage(text, _stage_text("scripts/gate-run.py", HOOK_GATE_BAD), extra)
    verdict("a staged gate-run.py whose quick self-test fails stops the commit and the output names the failure", rc2 == 1 and "FAILED a quick case" in err2, "rc=%s %s" % (rc2, err2[-300:]))
    rc3, err3, _l = _hook_stage(text, _stage_delete("scripts/gate-run.py"), extra)
    verdict("a deleted gate-run.py is refused with its own sentence", rc3 == 1 and "gate-run.py is staged and does not exist" in err3, "rc=%s %s" % (rc3, err3[-300:]))
    verdict("no temporary export is left", left == [] and left2 == [])
    start = text.index("if staged_matches '^scripts/gate-run")
    end = text.index("if [[ $status -ne 0 ]]; then", start)
    without = text[:start] + text[end:]
    rc4, _e4, _l = _hook_stage(without, _stage_text("scripts/gate-run.py", HOOK_GATE_BAD), extra)
    mutant("a hook without the gate-run tier accepts a failing quick self-test", rc4 == 0, "rc=%s" % rc4)
    silent = text.replace('if [[ ! -f "$gate_script" ]]; then', "if false; then")
    rc5, e5, _l = _hook_stage(silent, _stage_delete("scripts/gate-run.py"), extra)
    mutant("a hook that does not look for a missing gate-run.py has no sentence of its own for it", "does not exist in the staged tree" not in e5, "rc=%s" % rc5)


# ---------------------------------------------------------------------------
# K-F4. The fixes of the refuter's pass on the capped runner and the verdict store (RF1..RF12): what lives in the library
# ---------------------------------------------------------------------------

def _whole_stage_only_is_a_green(L):
    """A green is read only from a whole record of THIS tree and command; a stage whose `exit` is not a number is Cannot; a red stands with its
    exit alone (fail closed)."""
    root = _store_repo("wholestage")
    path = L.gate_stage_path(root, T1, "cmd")
    os.makedirs(os.path.dirname(path))
    whole = _stage(T1, 0)
    bad = [{"T": T1, "exit": 0}, {"T": T1, "exit": "x"}, {"T": T1, "exit": True}, {"T": T1}, dict(whole, schema=2), dict(whole, T=T2), dict(whole, key="0" * 16),
           dict(whole, commandSha256="0" * 64), dict(whole, cmd="barrier"), {k: v for k, v in whole.items() if k != "tip"}, dict(whole, main0=""),
           {k: v for k, v in whole.items() if k != "logSha256"}, dict(whole, logSha256=""), dict(whole, key=L.gate_key(T1, "cmd", "barrier"))]
    refused = []
    for body in bad:
        with open(path, "w") as fh:
            json.dump(body, fh)
        refused.append(_cannot(lambda: L.read_gate_stage(root, T1, "cmd")) is not None)
    with open(path, "w") as fh:
        json.dump(whole, fh)
    green = L.read_gate_stage(root, T1, "cmd")["exit"] == 0
    with open(path, "w") as fh:
        json.dump({"T": T1, "exit": 1}, fh)
    red = L.read_gate_stage(root, T1, "cmd")["exit"] == 1
    # K-F5 (R2F8): a barrier's green is read under the barrier's own key, and the gate's key on it is a forgery
    bpath = L.gate_stage_path(root, T1, "cmd", "barrier")
    with open(bpath, "w") as fh:
        json.dump(dict(whole, cmd="barrier", key=L.gate_key(T1, "cmd", "barrier")), fh)
    barrier_ok = L.read_gate_stage(root, T1, "cmd", "barrier")["exit"] == 0
    with open(bpath, "w") as fh:
        json.dump(dict(whole, cmd="barrier", key=L.gate_key(T1, "cmd")), fh)
    barrier_bad = _cannot(lambda: L.read_gate_stage(root, T1, "cmd", "barrier")) is not None
    return all(refused) and green and red and barrier_ok and barrier_bad


WHOLE_STAGE_CHECK = "a green is read only from a whole record of this tree and command; an exit that is not a number is Cannot; a red stands with its exit alone (K-F4 RF11)"
WHOLE_STAGE_PLANTS = (
    ("a green is read from any record (K-F4 RF11)", [("    if code == 0:  # a red stands", "    if False:  # a red stands")], WHOLE_STAGE_CHECK),
    ("an exit that is not a number is read (K-F4 RF11)", [("    if not isinstance(code, int) or isinstance(code, bool):\n", "    if False:\n")], WHOLE_STAGE_CHECK),
    ("the schema of a green is not checked", [('    if st.get("schema") != 1:\n        return "schema is not 1"\n', "")], WHOLE_STAGE_CHECK),
    ("the tree of a green is not checked", [('    if st.get("T") != T:\n        return "T is not this tree\'s"\n', "")], WHOLE_STAGE_CHECK),
    ("the key of a green is not checked", [('    if st.get("key") != gate_key(T, command, kind):\n        return "key is not this tree and command\'s"\n', "")], WHOLE_STAGE_CHECK),
    ("the command hash of a green is not checked", [('    if st.get("commandSha256") != hashlib.sha256(command.encode("utf-8")).hexdigest():\n        return "commandSha256 is not this command\'s"\n', "")], WHOLE_STAGE_CHECK),
    ("the kind of a green is not checked", [('    if st.get("cmd") != kind:\n        return "cmd is not %s" % kind\n', "")], WHOLE_STAGE_CHECK),
    ("the tip and main0 of a green are not required", [('        if not isinstance(st.get(f), str) or not st[f]:\n            return "%s is missing" % f\n', "        pass\n")], WHOLE_STAGE_CHECK),
    ("the log hash of a green is not required (K-F5 R2F9)", [('("tip", "main0", "logSha256")', '("tip", "main0")')], WHOLE_STAGE_CHECK),
    ("the kind is not part of the key a green is read under (K-F5 R2F8)", [('    if st.get("key") != gate_key(T, command, kind):\n', '    if st.get("key") != gate_key(T, command):\n')], WHOLE_STAGE_CHECK),
)


@case()
def case_stage_a_green_is_read_only_from_a_whole_record():
    run_checks(((WHOLE_STAGE_CHECK, _whole_stage_only_is_a_green),), WHOLE_STAGE_PLANTS)


def _append_does_not_glue(L):
    d = Tmp.new("appendnl")
    path = os.path.join(d, "rows.jsonl")
    with open(path, "wb") as fh:
        fh.write(b'{"a": 1}\n{"b":')
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        L.append(path, '{"c": 3}')
    with open(path, "rb") as fh:
        raw = fh.read()
    torn = open(path + ".torn", "rb").read() if os.path.exists(path + ".torn") else None
    glued_free = raw == b'{"a": 1}\n{"c": 3}\n' and torn == b'{"b":\n'  # the fragment is moved aside, not glued and not left in the middle
    said = "no newline" in err.getvalue() and ".torn" in err.getvalue()
    whole = os.path.join(d, "whole.jsonl")  # a whole value that only lacks its newline keeps its row and gets the newline
    with open(whole, "wb") as fh:
        fh.write(b'{"w": 1}')
    with contextlib.redirect_stderr(io.StringIO()):
        L.append(whole, '{"x": 2}')
    whole_ok = open(whole, "rb").read() == b'{"w": 1}\n{"x": 2}\n' and not os.path.exists(whole + ".torn")
    # a complete file gets no extra newline and no warning; a new file neither
    quiet = io.StringIO()
    with contextlib.redirect_stderr(quiet):
        L.append(path, '{"d": 4}')
        L.append(os.path.join(d, "new.jsonl"), '{"e": 5}')
    with open(path, "rb") as fh:
        tail = fh.read()
    clean = tail.endswith(b'{"c": 3}\n{"d": 4}\n') and quiet.getvalue() == "" and open(os.path.join(d, "new.jsonl")).read() == '{"e": 5}\n'
    # and through the history reader: nothing is corrupt after the append, the new row is read
    root = _store_repo("appendrows")
    _hist(L, root, raw=b'{"key": "k", "ra')
    with contextlib.redirect_stderr(io.StringIO()):
        L.append(L.gate_history_path(root), json.dumps({"key": "k", "ran": 1}))
    rows = None
    try:
        rows = list(L.history_rows(root))
    except Exception:
        pass
    return glued_free and said and whole_ok and clean and rows == [{"key": "k", "ran": 1}]


F4_APPEND_CHECK = "an append to a file whose last line has no newline: a whole value gets its newline, a torn fragment is moved to <file>.torn and cut off (never left in the middle), it says so, and the row is read back (K-F4 RF2, K-F6 K-REV-2)"
F4_APPEND_PLANTS = (
    ("the row is glued onto a whole last row that lacks its newline (K-F4 RF2)", [('                        data = b"\\n" + data\n', "                        pass\n")], F4_APPEND_CHECK),
    ("a torn fragment stays in the file, in the middle (K-F6 K-REV-2)", [("                        os.ftruncate(fd, start)\n", "                        pass\n")], F4_APPEND_CHECK),
    ("a torn fragment is dropped and kept nowhere (K-F6 K-REV-2)", [("                            _write_all(torn, frag + b\"\\n\")\n", "                            pass\n")], F4_APPEND_CHECK),
    ("a partial last line is not said to be one", [('                        sys.stderr.write("%s: the last line of the file had no newline (a partial row', '                        (lambda *a: None)("%s: the last line of the file had no newline (a partial row')], F4_APPEND_CHECK),
    ("every append starts with a newline", [("                if os.read(fd, 1) != b\"\\n\":\n", "                if True:\n")], F4_APPEND_CHECK),
)


@case()
def case_files_append_does_not_glue_onto_a_partial_line():
    run_checks(((F4_APPEND_CHECK, _append_does_not_glue),), F4_APPEND_PLANTS)


def _sha_of(path):
    import hashlib
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def _exit2(fn):
    """The message of the library's exit-2 refusal (a Cannot or an SdrExit with code 2) fn raised, or None when it raised nothing else."""
    try:
        fn()
        return None
    except Exception as exc:  # the mutated copy's classes are its own
        return exc.message if getattr(exc, "code", None) == 2 else "crash %s: %s" % (type(exc).__name__, exc)


def _append_never_follows_a_link(L):
    """K-F7 R2F1: a symbolic link (or a hard link) planted at a name `append` opens is never written through. Only sentinels in the scratch directory:
    the byte-hash of each is taken before and after, and the history keeps its torn fragment (nothing was changed before the refusal)."""
    d = Tmp.new("appendlink")
    frag = b'{"a": 1}\n{"key":"b","ra'

    def sentinel(name):
        path = os.path.join(d, name)
        with open(path, "wb") as fh:
            fh.write(b"SENTINEL " + name.encode("ascii") + b"\n")
        return path, _sha_of(path)

    def history(name):
        path = os.path.join(d, name)
        with open(path, "wb") as fh:
            fh.write(frag)
        return path

    res = {}
    # 1. the torn-fragment file is a symlink to a sentinel
    sent, before = sentinel("s-torn.txt")
    hist = history("h1.jsonl")
    os.symlink(sent, hist + ".torn")
    with contextlib.redirect_stderr(io.StringIO()):
        msg = _exit2(lambda: L.append(hist, '{"c": 3}'))
    res["torn_symlink"] = (msg is not None and "torn-fragment file is a symbolic link" in msg and _sha_of(sent) == before and open(hist, "rb").read() == frag)
    # 2. the torn-fragment file shares its inode with a sentinel (a hard link)
    sent, before = sentinel("s-hard.txt")
    hist = history("h2.jsonl")
    os.link(sent, hist + ".torn")
    with contextlib.redirect_stderr(io.StringIO()):
        msg = _exit2(lambda: L.append(hist, '{"c": 3}'))
    res["torn_hardlink"] = (msg is not None and "not a regular file with one link" in msg and _sha_of(sent) == before and open(hist, "rb").read() == frag)
    # 3. the history itself is a symlink to a sentinel, through the writer and the reader
    sent, before = sentinel("s-hist.txt")
    root = _store_repo("linkhist")
    hist = L.gate_history_path(root)
    os.makedirs(os.path.dirname(hist), exist_ok=True)
    os.symlink(sent, hist)
    with contextlib.redirect_stderr(io.StringIO()):
        msg = _exit2(lambda: L.append(hist, '{"c": 3}'))
    res["history_symlink"] = msg is not None and "the file is a symbolic link" in msg and _sha_of(sent) == before
    sent, before = sentinel("s-hist2.txt")   # outside a repository the file's own lock is taken first: it refuses the link too
    hist = os.path.join(d, "h3.jsonl")
    os.symlink(sent, hist)
    with contextlib.redirect_stderr(io.StringIO()):
        msg = _exit2(lambda: L.append(hist, '{"c": 3}'))
    res["history_symlink_outside_a_repository"] = msg is not None and "symbolic link" in msg and _sha_of(sent) == before
    root = _store_repo("linkread")
    rows_target = os.path.join(d, "rows.jsonl")
    with open(rows_target, "wb") as fh:
        fh.write(b'{"key": "k", "ran": 1}\n')
    os.makedirs(os.path.dirname(L.gate_history_path(root)), exist_ok=True)
    os.symlink(rows_target, L.gate_history_path(root))
    res["reader_symlink"] = _cannot(lambda: list(L.history_rows(root))) is not None
    # 4. the append lock's file is a symlink to a sentinel (the lock writes its pid into the file it opens)
    sent, before = sentinel("s-lock.txt")
    root = _store_repo("linklock")
    hist = L.gate_history_path(root)
    os.makedirs(os.path.dirname(hist), exist_ok=True)
    os.symlink(sent, L.lock_path(os.path.dirname(hist), "append"))
    msg = _exit2(lambda: L.append(hist, '{"c": 3}'))
    res["lock_symlink"] = msg is not None and "symbolic link" in msg and _sha_of(sent) == before and not os.path.exists(hist)
    # 5. the torn-fragment file is a character device (a copy of the null device made in the scratch directory: writes to it are lost)
    dev = os.path.join(d, "h5.jsonl.torn")
    try:
        os.mknod(dev, 0o600 | stat_mod.S_IFCHR, os.makedev(1, 3))
    except (OSError, AttributeError):
        res["torn_device"] = True  # no permission to make a device: the sub-check cannot be run here
    else:
        hist = history("h5.jsonl")
        with contextlib.redirect_stderr(io.StringIO()):
            msg = _exit2(lambda: L.append(hist, '{"c": 3}'))
        res["torn_device"] = msg is not None and "not a regular file" in msg and open(hist, "rb").read() == frag
    DETAIL[LINK_CHECK] = ", ".join("%s=%s" % kv for kv in sorted(res.items()))
    return all(res.values())


LINK_CHECK = "append never writes through a symbolic or hard link at the history, its lock or its .torn file, and the reader never follows one: exit 2 in words, the sentinel unchanged (K-F7 R2F1)"
LINK_PLANTS = (
    ("the opens follow a symbolic link again (K-F7 R2F1)", [("flags | _NOFOLLOW | getattr(os, \"O_CLOEXEC\", 0), 0o644)", "flags | getattr(os, \"O_CLOEXEC\", 0), 0o644)")], LINK_CHECK),
    ("a hard-linked .torn file is written (K-F7 R2F1)", [("(one_link and st.st_nlink != 1)", "False")], LINK_CHECK),
    ("a .torn file that is no regular file is written (K-F7 R2F1)", [("if not stat.S_ISREG(st.st_mode) or (one_link", "if (one_link")], LINK_CHECK),
    ("the lock follows a symbolic link again (K-F7 R2F1)", [("os.O_RDWR | os.O_CREAT | _NOFOLLOW, 0o644)", "os.O_RDWR | os.O_CREAT, 0o644)")], LINK_CHECK),
    ("the reader follows a symbolic link again (K-F7 R2F1)", [("fd = os.open(path, os.O_RDONLY | _NONBLOCK | _NOFOLLOW | getattr(os, \"O_CLOEXEC\", 0))", "fd = os.open(path, os.O_RDONLY | _NONBLOCK)")], LINK_CHECK),
)


@case()
def case_k_f7_append_never_writes_through_a_link():
    run_checks(((LINK_CHECK, _append_never_follows_a_link),), LINK_PLANTS)


def _bounded(fn, secs=3.0, unblock=None):
    """(finished, outcome) of fn() run in a daemon thread for at most `secs` seconds. A reader that waits for a FIFO's writer is the defect
    this exists to see without hanging the check: `unblock` (a FIFO path) is then opened for writing without waiting, which lets the stuck
    open return and the thread end."""
    box = {}

    def go():
        try:
            box["value"] = fn()
        except Exception as exc:  # the mutated copy's classes are its own
            box["value"] = exc
    t = threading.Thread(target=go, daemon=True)
    t.start()
    t.join(secs)
    if t.is_alive():
        for _ in range(50):
            try:
                os.close(os.open(unblock, os.O_WRONLY | os.O_NONBLOCK))
                break
            except OSError:
                time.sleep(0.02)
        t.join(2)
        return False, None
    return True, box.get("value")


def _open_fds():
    """The descriptors this process has open, by asking each number (a listing of /proc/self/fd opens one of its own, which would be counted as a leak)."""
    found = set()
    for n in range(3, 256):
        try:
            os.fstat(n)
            found.add(n)
        except OSError:
            pass
    return found


def _non_regular_files_never_block_or_get_written(L):
    """K-F10 F3, F4: a hard link planted at the lock's name is refused before the pid line is written (the sentinel's bytes are unchanged), and a
    FIFO at the history or at a JSON file refuses in words in under 3 seconds instead of waiting for a writer forever. Sentinels and FIFOs only in
    the scratch directory."""
    d = Tmp.new("nonregular")
    res = {}
    fds_before = _open_fds()
    try:
        return _non_regular_files_body(L, d, res)
    finally:
        # a planted copy that accepts the lock keeps its descriptor (and its lock) open: more than eight leaked descriptors make the marker of
        # `run_capped` an fd number `sh` cannot name, and the next case fails for a reason that is not its own
        for n in _open_fds() - fds_before:
            try:
                os.close(n)
            except OSError:
                pass


def _non_regular_files_body(L, d, res):
    sent = os.path.join(d, "s-lock.txt")
    with open(sent, "wb") as fh:
        fh.write(b"SENTINEL lock\n")
    before = _sha_of(sent)
    lockfile = os.path.join(d, "hard.lock")
    os.link(sent, lockfile)
    msg = _exit2(lambda: L.lock(lockfile, 0.2))
    res["lock_hardlink"] = msg is not None and "not a regular file with one link" in msg and _sha_of(sent) == before
    fifo_lock = os.path.join(d, "fifo.lock")
    os.mkfifo(fifo_lock)
    done, out = _bounded(lambda: _exit2(lambda: L.lock(fifo_lock, 0.2)), unblock=fifo_lock)
    res["lock_fifo"] = done and out is not None and "not a regular file with one link" in out
    root = _store_repo("fifohist")
    hist = L.gate_history_path(root)
    os.makedirs(os.path.dirname(hist), exist_ok=True)
    os.mkfifo(hist)
    done, out = _bounded(lambda: _cannot(lambda: list(L.history_rows(root))), unblock=hist)
    res["history_fifo"] = done and out is not None and "not a regular file" in out
    fifo_json = os.path.join(d, "stage.json")
    os.mkfifo(fifo_json)
    done, out = _bounded(lambda: _exit2(lambda: L.read_json(fifo_json, {})), unblock=fifo_json)
    res["read_json_fifo"] = done and out is not None and "not a regular file" in out
    good = os.path.join(d, "good.json")
    with open(good, "w") as fh:
        fh.write('{"a": 1}')
    res["read_json_regular_still_parsed"] = _is(lambda: L.read_json(good), {"a": 1})
    res["read_json_absent_still_default"] = _is(lambda: L.read_json(os.path.join(d, "none.json"), 7), 7)
    DETAIL[NONREG_CHECK] = ", ".join("%s=%s" % kv for kv in sorted(res.items()))
    return all(res.values())


NONREG_CHECK = ("a hard link at the lock's name is refused before it is written, and a FIFO at the lock, the history or a JSON file is refused in words "
                "without waiting for a writer (K-F10 F3, F4)")
NONREG_PLANTS = (
    ("the lock accepts a hard link again (K-F10 F3)", [("    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:\n        # nothing was written yet", "    if False:\n        # nothing was written yet")], NONREG_CHECK),
    ("the lock accepts a FIFO again (K-F10 F3)", [("    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:\n        # nothing was written yet", "    if st.st_nlink != 1:\n        # nothing was written yet")], NONREG_CHECK),
    ("the history reader waits for a FIFO's writer again (K-F10 F4)", [("os.O_RDONLY | _NONBLOCK | _NOFOLLOW", "os.O_RDONLY | _NOFOLLOW")], NONREG_CHECK),
    ("the history reader reads a FIFO again (K-F10 F4)", [("            if not stat.S_ISREG(os.fstat(fd).st_mode):\n                raise OSError(", "            if False:\n                raise OSError(")], NONREG_CHECK),
    ("read_json waits for a FIFO's writer again (K-F10 F4)", [("os.open(path, os.O_RDONLY | _NONBLOCK | getattr(os, \"O_CLOEXEC\", 0))\n    except (FileNotFoundError", "os.open(path, os.O_RDONLY | getattr(os, \"O_CLOEXEC\", 0))\n    except (FileNotFoundError")], NONREG_CHECK),
    ("read_json reads a non-regular file again (K-F10 F4)", [("        if not stat.S_ISREG(os.fstat(fd).st_mode):\n            raise SdrExit", "        if False:\n            raise SdrExit")], NONREG_CHECK),
    ("read_json no longer returns the default for an absent file (K-F10 F4)", [("    except (FileNotFoundError, NotADirectoryError):\n        return default", "    except (NotADirectoryError):\n        return default")], NONREG_CHECK),
)


@case()
def case_k_f10_non_regular_files_never_block_or_get_written():
    run_checks(((NONREG_CHECK, _non_regular_files_never_block_or_get_written),), NONREG_PLANTS)


def _append_torn_file_and_edges(L):
    """K-F7 R2F3: a .torn file that is already there is appended to; a fragment nested past the recursion limit is moved, not an escape; a whole row
    that lacks its newline gets it and says so; the text is bytes-safe (a whole non-ASCII row is a row, a fragment cut inside a character is kept exactly)."""
    d = Tmp.new("appendtorn")
    res = {}
    path = os.path.join(d, "a.jsonl")
    with open(path, "wb") as fh:
        fh.write(b'{"a": 1}\n{"b":')
    with open(path + ".torn", "wb") as fh:
        fh.write(b"OLD\n")
    with contextlib.redirect_stderr(io.StringIO()):
        L.append(path, '{"c": 3}')
    res["torn_is_appended_never_truncated"] = open(path + ".torn", "rb").read() == b'OLD\n{"b":\n'
    deep = os.path.join(d, "deep.jsonl")
    with open(deep, "wb") as fh:
        fh.write(b'{"a": 1}\n' + b"[" * 100000)
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err):
            L.append(deep, '{"c": 3}')
        got = open(deep, "rb").read()
        res["deep_fragment_is_moved"] = got == b'{"a": 1}\n{"c": 3}\n' and open(deep + ".torn", "rb").read() == b"[" * 100000 + b"\n"
    except Exception as exc:  # a RecursionError that escapes is the defect
        res["deep_fragment_is_moved"] = False
        DETAIL[TORN_EDGE_CHECK] = "deep fragment raised %s" % type(exc).__name__
    whole = os.path.join(d, "w.jsonl")
    with open(whole, "wb") as fh:
        fh.write(b'{"w": 1}')
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        L.append(whole, '{"x": 2}')
    res["whole_row_gets_its_newline_and_says_so"] = (open(whole, "rb").read() == b'{"w": 1}\n{"x": 2}\n' and "w.jsonl" in err.getvalue() and "a whole row" in err.getvalue()
                                                    and "it got one" in err.getvalue())
    uni = os.path.join(d, "h\u00e9.jsonl")
    with open(uni, "wb") as fh:
        fh.write('{"k": "\u00e9"}'.encode("utf-8"))
    with contextlib.redirect_stderr(io.StringIO()):
        L.append(uni, '{"x": "\u00e9"}')
    res["non_ascii_whole_row_is_a_row"] = open(uni, "rb").read() == '{"k": "\u00e9"}\n{"x": "\u00e9"}\n'.encode("utf-8") and not os.path.exists(uni + ".torn")
    cut = os.path.join(d, "cut.jsonl")
    with open(cut, "wb") as fh:
        fh.write(b'{"a": 1}\n{"k": "\xe2\x82')
    with contextlib.redirect_stderr(io.StringIO()):
        L.append(cut, '{"x": 2}')
    res["a_fragment_cut_in_a_character_is_kept_exactly"] = open(cut + ".torn", "rb").read() == b'{"k": "\xe2\x82\n' and open(cut, "rb").read() == b'{"a": 1}\n{"x": 2}\n'
    DETAIL.setdefault(TORN_EDGE_CHECK, ", ".join("%s=%s" % kv for kv in sorted(res.items())))
    return all(res.values())


TORN_EDGE_CHECK = "a .torn file already there is appended to, a deeply nested fragment is moved (no RecursionError), a whole row without its newline gets it and says so, non-ASCII text survives byte for byte (K-F7 R2F3)"
TORN_EDGE_PLANTS = (
    ("a pre-existing .torn file is truncated by the next fragment (K-F7 R2F3)", [("os.O_WRONLY | os.O_APPEND | os.O_CREAT, \"the torn-fragment file\"", "os.O_WRONLY | os.O_TRUNC | os.O_CREAT, \"the torn-fragment file\"")], TORN_EDGE_CHECK),
    ("the append catch covers only ValueError (K-F7 R2F3)", [("                    except (ValueError, RecursionError):\n                        torn = _open_regular", "                    except ValueError:\n                        torn = _open_regular")], TORN_EDGE_CHECK),
    ("a whole row's newline is not said (K-F7 R2F3)", [("                        sys.stderr.write(\"%s: the last line of the file had no newline (a whole row)", "                        (lambda *a: None)(\"%s: the last line of the file had no newline (a whole row)")], TORN_EDGE_CHECK),
    ("a fragment is decoded as ASCII (K-F7 R2F3)", [("json.loads(frag.decode(\"utf-8\"))\n                        data = b\"\\n\" + data", "json.loads(frag.decode(\"ascii\"))\n                        data = b\"\\n\" + data")], TORN_EDGE_CHECK),
)


@case()
def case_k_f7_torn_file_and_edges():
    run_checks(((TORN_EDGE_CHECK, _append_torn_file_and_edges),), TORN_EDGE_PLANTS)


def _history_line_limits_bom_and_blank(L):
    """K-F7 R2F4, R2F5: the length limit (1 MiB, newline included) is for a TERMINATED line (an unterminated tail is the torn fragment, whatever its length, and
    append moves it), a byte-order mark and a blank line each get the advice that fits them."""
    res = {}
    mx = L.HISTORY_LINE_MAX
    res["the_limit_is_the_documented_1048576"] = mx == 1048576   # a literal, not the constant: moving the constant moves the documented boundary (K-F10 S01)
    row = lambda n: b'"' + b"x" * (n - 3) + b'"\n'   # a JSON string, n bytes with the newline
    root = _store_repo("limit-ok")
    _hist(L, root, raw=row(1048576))
    res["limit_itself_is_read"] = _is(lambda: [len(r) for r in L.history_rows(root)], [1048576 - 3])
    root = _store_repo("limit-over")
    _hist(L, root, {"a": 1}, raw=row(1048577))
    over = _exit2(lambda: list(L.history_rows(root)))
    res["one_byte_over_is_refused"] = over is not None and "longer than 1048576 bytes" in over and "line 2 of" in over
    root = _store_repo("limit-tail")
    _hist(L, root, {"a": 1}, raw=b"x" * (mx + 500))
    res["unterminated_tail_over_the_limit_is_a_torn_fragment"] = _is(lambda: list(L.history_rows(root)), [{"a": 1}])
    path = L.gate_history_path(root)
    with contextlib.redirect_stderr(io.StringIO()):
        L.append(path, '{"c": 3}')
    res["and_append_moves_it"] = (_is(lambda: list(L.history_rows(root)), [{"a": 1}, {"c": 3}]) and os.path.getsize(path + ".torn") == mx + 501)
    root = _store_repo("limit-tail-exact")
    _hist(L, root, {"a": 1}, raw=b"x" * (mx + 1))   # one byte over the limit, and no newline at all
    res["a_tail_of_exactly_limit_plus_one_is_skipped"] = _is(lambda: list(L.history_rows(root)), [{"a": 1}])
    root = _store_repo("bom")
    _hist(L, root, raw=b'\xef\xbb\xbf{"a": 1}\n{"b": 2}\n')
    msg = _exit2(lambda: list(L.history_rows(root)))
    res["bom_names_the_mark_and_keeps_the_row"] = (msg is not None and "byte-order mark" in msg and "line 1 of" in msg and "Strip the mark, keep the row" in msg
                                                   and "remove only that line" not in msg)
    root = _store_repo("bom-garbage")
    _hist(L, root, raw=b'\xef\xbb\xbfnot json\n{"b": 2}\n')
    msg = _exit2(lambda: list(L.history_rows(root)))
    res["a_mark_before_garbage_is_the_general_case"] = msg is not None and "byte-order mark" not in msg and "remove only that line" in msg
    for label, raw, line in (("middle", b'{"a": 1}\n\n{"b": 2}\n', 2), ("trailing", b'{"a": 1}\n\n', 2), ("spaces", b'{"a": 1}\n   \n{"b": 2}\n', 2)):
        root = _store_repo("blank-" + label)
        _hist(L, root, raw=raw)
        msg = _exit2(lambda: list(L.history_rows(root)))
        res["blank_" + label] = msg is not None and "the line is blank" in msg and "line %d of" % line in msg and "Remove the blank line" in msg and "remove only that line" not in msg
    root = _store_repo("limit-dir")   # a directory where the history should be is exit 2 and leaves no descriptor open (the check-kernel process leaked 8 of them)
    os.makedirs(L.gate_history_path(root))
    fds = lambda: len(os.listdir("/proc/self/fd")) if os.path.isdir("/proc/self/fd") else 0
    before = fds()
    shut = [_cannot(lambda: list(L.history_rows(root))) is not None for _ in range(3)]
    res["a_directory_for_a_history_is_exit_2_and_leaks_no_descriptor"] = all(shut) and fds() == before
    DETAIL[LIMITS_CHECK] = ", ".join("%s=%s" % kv for kv in sorted(res.items()))
    return all(res.values())


LIMITS_CHECK = ("the history line limit is 1048576 bytes with the newline (1048577 is refused) and applies to terminated lines only (an unterminated tail of any length is a torn "
                "fragment); a byte-order mark and a blank line are named with their own advice (K-F7 R2F4, R2F5)")
LIMITS_PLANTS = (
    ("the limit constant moves (K-F10 S01)", [("HISTORY_LINE_MAX = 1 << 20 ", "HISTORY_LINE_MAX = 1 << 21 ")], LIMITS_CHECK),
    ("the limit is off by one again (K-F7 R2F5)", [("                if len(raw) > HISTORY_LINE_MAX:\n", "                if len(raw) > HISTORY_LINE_MAX + 1:\n")], LIMITS_CHECK),
    ("the limit refuses the limit itself (K-F7 R2F5)", [("                if len(raw) > HISTORY_LINE_MAX:\n", "                if len(raw) >= HISTORY_LINE_MAX:\n")], LIMITS_CHECK),
    ("an unterminated tail over the limit is corrupt again (K-F7 R2F4)", [("                    while last_unterminated:\n", "                    while False:\n")], LIMITS_CHECK),
    ("a byte-order mark gets no word of its own (K-F7 R2F5)", [("                    if lineno == 1 and raw.startswith(UTF8_BOM) and _is_json(raw[len(UTF8_BOM):]):\n", "                    if False:\n")], LIMITS_CHECK),
    ("a mark before garbage gets the mark's advice (K-F7 R2F5)", [("raw.startswith(UTF8_BOM) and _is_json(raw[len(UTF8_BOM):]):", "raw.startswith(UTF8_BOM):")], LIMITS_CHECK),
    ("a blank line gets the general advice (K-F7 R2F5)", [("                    if not raw.strip():\n", "                    if False:\n")], LIMITS_CHECK),
    ("a directory for a history leaks the descriptor (K-F7)", [("        except OSError:\n            os.close(fd)\n            raise\n", "        except OSError:\n            raise\n")], LIMITS_CHECK),
    ("a blank line's advice is missing (K-F7 R2F5)", [('"Remove the blank line (it holds no row)"', '"Look at it"')], LIMITS_CHECK),
)


@case()
def case_k_f7_history_limits_bom_and_blank_lines():
    run_checks(((LIMITS_CHECK, _history_line_limits_bom_and_blank),), LIMITS_PLANTS)


def _run_capped_keeps_its_log_descriptor(L):
    """A command that deletes the log's directory cannot take the log away when the caller handed run_capped its own open file; the result says
    where the peak came from (`floor` uncapped) and the size is the descriptor's."""
    d = Tmp.new("logfd")
    logdir = os.path.join(d, "logs")
    os.makedirs(logdir)
    try:
        with open(os.path.join(logdir, "run.log"), "w+b") as fh:
            res = L.run_capped("echo before; rm -rf %s; echo after" % logdir, d, None, None, 30, fh)
            fh.seek(0)
            text = fh.read().decode("utf-8")
    except OSError:
        return False
    return (not os.path.exists(logdir) and text == "before\nafter\n" and res["logBytes"] == len(text) and res["rc"] == 0 and res["peakSource"] == "floor"
            and isinstance(res["peakRssKiB"], int))


RUN_FD_CHECK = "run_capped writes to the open file it is given, a deleted log directory cannot take it, and an uncapped peak is labelled floor (K-F4 RF11, RF12)"
RUN_FD_PLANTS = (
    ("the log's size is read by its path, which a command may have deleted", [("os.fstat(log.fileno()).st_size if hasattr(log, \"fileno\") else os.path.getsize(log)", "os.path.getsize(getattr(log, \"name\", log))")], RUN_FD_CHECK),
    ("a peak is always called a cgroup one", [('"peakSource": "cgroup" if scope else "floor"', '"peakSource": "cgroup"')], RUN_FD_CHECK),
)


@case()
def case_capped_run_capped_keeps_the_log_descriptor_and_labels_the_peak():
    run_checks(((RUN_FD_CHECK, _run_capped_keeps_its_log_descriptor),), RUN_FD_PLANTS)


def _failed_scopes():
    p = subprocess.run(["systemctl", "list-units", "--type=scope", "--state=failed", "--no-legend", "--plain"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                       stdin=subprocess.DEVNULL, timeout=60)
    return {ln.split()[0] for ln in p.stdout.decode("utf-8", "replace").splitlines() if ln.strip()}


def _real_scope_leaves_nothing_and_reads_its_peak(L):
    """ONE tiny kill (a 24M cap, a 60 MB allocation) leaves no `failed` scope unit behind (only a killed scope leaves one, and
    `--collect` is what drops it), and a scope that is not killed has its peak read from the cgroup (`memory.peak`)."""
    d = Tmp.new("realleave")
    prog = ("import sys; print(open('/proc/self/cgroup').read().strip()); sys.stdout.flush(); x = bytearray(60*1024*1024); x[::4096] = b'a' * len(x[::4096]); print('survived')")
    res = L.run_capped('python3 -c "%s"' % prog, d, None, "24M", 60, os.path.join(d, "kill.log"))
    with open(os.path.join(d, "kill.log")) as fh:
        text = fh.read()
    units = [ln.rsplit("/", 1)[1] for ln in text.splitlines() if ln.startswith("0::") and ln.endswith(".scope")]
    left = [u for u in units if u in _failed_scopes()]
    for u in left:  # a defect leaves its own unit behind: this case removes it again, and only it
        subprocess.run(["systemctl", "reset-failed", u], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
    killed = res["reading"].code == 2 and "survived" not in text
    small = "python3 -c \"import time; x = bytearray(6*1024*1024); x[::4096] = b'a' * len(x[::4096]); time.sleep(0.6)\""
    fine = L.run_capped(small, d, None, "64M", 60, os.path.join(d, "fine.log"))
    return (len(units) == 1 and killed and left == [] and fine["rc"] == 0 and fine["peakSource"] == "cgroup" and 5000 < fine["peakRssKiB"] <= 64 * 1024)


REAL_LEAVE_CHECK = "a killed 24M scope leaves no failed unit (--collect) and an unkilled scope's peak is the cgroup's, labelled cgroup (K-F4 RF5, RF12)"
REAL_LEAVE_PLANTS = (
    ("the scope is started without --collect", [('["--scope", "--collect", "-q", ', '["--scope", "-q", ')], REAL_LEAVE_CHECK),
    ("the cgroup peak is never read", [("        seen = scope_peak_kib(proc.pid)\n", "        seen = None\n")], REAL_LEAVE_CHECK),
)


@case()
def case_capped_a_real_kill_leaves_no_failed_unit_and_the_peak_is_the_cgroups():
    if sdrlib.find_enforcer() is None:
        RUN.out.write("  NOT EXECUTED capped_a_real_kill_leaves_no_failed_unit_and_the_peak_is_the_cgroups: no systemd scope can be started here\n")
        verdict("find_enforcer() is None on this machine: the failed-unit case was not executed, and says so", sdrlib.find_enforcer() is None)
        return
    run_checks(((REAL_LEAVE_CHECK, _real_scope_leaves_nothing_and_reads_its_peak),), REAL_LEAVE_PLANTS)


def _exit_on_signals_child(L):
    d = Tmp.new("onsignals")
    body = ("import sys\n"
            "restore = L.exit_on_signals()\n"
            "try:\n"
            "    try:\n"
            "        os.kill(os.getpid(), signal.SIGTERM)\n"
            "        time.sleep(5)\n"
            "        print('NOT-INTERRUPTED', flush=True)\n"
            "    except Exception:\n"
            "        print('SWALLOWED', flush=True)\n"
            "    except L.Terminated as t:\n"
            "        print('terminated', t.signum, flush=True)\n"
            "finally:\n"
            "    print('finally', flush=True)\n"
            "os.kill(os.getpid(), signal.SIGTERM)\n"
            "time.sleep(5)\n"
            "print('SURVIVED', flush=True)\n")
    path = write_script(d, "sig.py", body, libdir=os.path.dirname(L.__file__))
    p = subprocess.run([PY, path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=60)
    return p.stdout.decode() == "terminated 15\nfinally\n" and p.returncode == -signal.SIGTERM


SIGNALS_CHECK = "exit_on_signals: the first SIGTERM raises Terminated (not an Exception) through the finally blocks, and a second one has the default action (K-F4 RF7, RF8)"
SIGNALS_PLANTS = (
    ("the handler is not one-shot: a second SIGTERM raises again", [("    def handler(signum, _frame):\n        restore()\n        raise Terminated(signum)", "    def handler(signum, _frame):\n        raise Terminated(signum)")], SIGNALS_CHECK),
    ("Terminated is an Exception: a generic handler swallows it", [("class Terminated(BaseException):", "class Terminated(Exception):")], SIGNALS_CHECK),
)


@case()
def case_signals_exit_on_signals_unwinds_once():
    run_checks(((SIGNALS_CHECK, _exit_on_signals_child),), SIGNALS_PLANTS)


SIGHUP_CHECK = "exit_on_signals with its default names (SIGTERM, SIGHUP, SIGINT) ends the process on each: it raises Terminated(signum) once, and a SIGINT is never a KeyboardInterrupt (K-F5, K-F6 K-REV-1)"
SIGHUP_PLANTS = (
    ("SIGHUP is dropped from the default names", [('def exit_on_signals(names=("SIGTERM", "SIGHUP", "SIGINT", "SIGBREAK")):', 'def exit_on_signals(names=("SIGTERM", "SIGINT", "SIGBREAK")):')], SIGHUP_CHECK),
    ("SIGTERM is dropped from the default names", [('def exit_on_signals(names=("SIGTERM", "SIGHUP", "SIGINT", "SIGBREAK")):', 'def exit_on_signals(names=("SIGHUP", "SIGINT", "SIGBREAK")):')], SIGHUP_CHECK),
    ("SIGINT is dropped from the default names (K-REV-1)", [('def exit_on_signals(names=("SIGTERM", "SIGHUP", "SIGINT", "SIGBREAK")):', 'def exit_on_signals(names=("SIGTERM", "SIGHUP", "SIGBREAK")):')], SIGHUP_CHECK),
)


def _sighup_ends_the_process(L):
    d = Tmp.new("onsighup")
    body = ("restore = L.exit_on_signals()\n"
            "for sig in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT):\n"
            "    restore = L.exit_on_signals()\n"
            "    try:\n"
            "        os.kill(os.getpid(), sig)\n"
            "        time.sleep(5)\n"
            "        print('NOT-INTERRUPTED', int(sig), flush=True)\n"
            "    except L.Terminated as t:\n"
            "        print('terminated', t.signum, flush=True)\n"
            "    except KeyboardInterrupt:\n"
            "        print('KEYBOARD', int(sig), flush=True)\n"
            "    finally:\n"
            "        restore()\n")
    path = write_script(d, "sighup.py", body, libdir=os.path.dirname(L.__file__))
    p = subprocess.run([PY, path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=60)
    return p.stdout.decode() == "terminated 1\nterminated 15\nterminated 2\n" and p.returncode == 0


@case(quick=True)
def case_signals_sighup_is_in_the_default_names():
    run_checks(((SIGHUP_CHECK, _sighup_ends_the_process),), SIGHUP_PLANTS)


SCOPE_PEAK_CHECK = "scope_peak_kib trusts a memory.peak only when the command's cgroup is not the caller's own (an uncapped command inside a run-*.scope would report the caller's high-water mark) (K-F5 R2F4)"
SCOPE_PEAK_PLANTS = (
    ("the caller's own scope is read as the command's", [('or path == cgroup_path("self"):', ":")], SCOPE_PEAK_CHECK),
    ("no scope is ever read", [('        if not path.endswith(".scope") or "/run-" not in path', '        if True or not path.endswith(".scope") or "/run-" not in path')], SCOPE_PEAK_CHECK),
)


def _scope_peak_is_the_commands_own(L):
    d = Tmp.new("cgroups")
    for name, kib in (("run-gate.scope", 2048), ("run-caller.scope", 9999)):
        os.makedirs(os.path.join(d, "u.slice", name))
        with open(os.path.join(d, "u.slice", name, "memory.peak"), "w") as fh:
            fh.write("%d\n" % (kib * 1024))
    paths = {"111": "/u.slice/run-gate.scope", "222": "/u.slice/run-caller.scope", "self": "/u.slice/run-caller.scope", "444": "/u.slice/app.service"}
    saved = (L.CGROUP_ROOT, L.cgroup_path)
    L.CGROUP_ROOT, L.cgroup_path = d, lambda pid: paths.get(str(pid), "")
    try:
        own, same, plain = L.scope_peak_kib(111), L.scope_peak_kib(222), L.scope_peak_kib(444)
    finally:
        L.CGROUP_ROOT, L.cgroup_path = saved
    return own == 2048 and same is None and plain is None


@case(quick=True)
def case_capped_peak_is_not_the_callers_scope():
    run_checks(((SCOPE_PEAK_CHECK, _scope_peak_is_the_commands_own),), SCOPE_PEAK_PLANTS)


MARKER_CHECK = ("run_capped(marker=True) says whether the command began: `started` is False for an enforcer that fails the real start or runs nothing (exit 1 or 0), True for a command "
                "that ran (whatever its exit), the command inherits only the descriptors it was handed and the marker is not one of them (K-F5 R2F2, R2F7)")
MARKER_PLANTS = (
    ("started is always True", [('        res["started"] = os.fstat(mark.fileno()).st_size > 0\n', '        res["started"] = True\n')], MARKER_CHECK),
    ("the shell writes no marker", [("STARTED_SCRIPT = 'printf s >&%d || exit 126; exec", "STARTED_SCRIPT = 'true %d; exec")], MARKER_CHECK),
    ("the command inherits the marker descriptor", [("exec /bin/sh -c \"$1\" %d>&-'", "exec /bin/sh -c \"$1\"; : %d'")], MARKER_CHECK),
    ("the descriptors to hand down are not handed", [("start_new_session=True, pass_fds=tuple(pass_fds))", "start_new_session=True)")], MARKER_CHECK),
    ("the key `started` appears without the marker being asked for", [("    if mark is not None:\n        res[\"started\"]", "    if True:\n        res[\"started\"] = mark is not None and os.fstat(mark.fileno()).st_size > 0\n    if mark is not None:\n        res[\"started\"]")], MARKER_CHECK),
)


def _marker_says_the_command_began(L):
    d = Tmp.new("marker")
    log = lambda n: os.path.join(d, n)
    ran = L.run_capped("exit 3", d, None, None, 20, log("a.log"), marker=True)
    plain = L.run_capped("exit 3", d, None, None, 20, log("b.log"))
    saved = L.capped_argv
    try:
        L.capped_argv = lambda cap, argv: ["/bin/sh", "-c", "echo broke >&2; exit 1"]
        failed = L.run_capped("exit 0", d, None, "64M", 20, log("c.log"), marker=True)
        L.capped_argv = lambda cap, argv: ["/bin/sh", "-c", "exit 0"]
        nothing = L.run_capped("echo hi", d, None, "64M", 20, log("d.log"), marker=True)
    finally:
        L.capped_argv = saved
    fds = lambda marker: (L.run_capped("ls /proc/$$/fd | tr '\\n' ' '", d, None, None, 20, log("e.log"), marker=marker), open(log("e.log")).read())[1]
    handed = os.open(log("f.dat"), os.O_RDWR | os.O_CREAT)
    try:
        L.run_capped("echo through >&%d" % handed, d, None, None, 20, log("g.log"), pass_fds=(handed,))
        with open(log("f.dat")) as fh:
            through = fh.read()
    finally:
        os.close(handed)
    return (ran["started"] is True and ran["rc"] == 3 and "started" not in plain and failed["started"] is False and failed["rc"] == 1 and nothing["started"] is False
            and nothing["rc"] == 0 and fds(True) == fds(False) and through == "through\n")


@case(quick=True)
def case_capped_marker_says_whether_the_command_began():
    run_checks(((MARKER_CHECK, _marker_says_the_command_began),), MARKER_PLANTS)


HELD_CHECK = "signals_held keeps SIGTERM pending for the block and delivers it when the block ends; append(wait=) bounds its own lock wait (K-F5 R2F5)"
HELD_PLANTS = (
    ("signals_held holds nothing", [("        old = signal.pthread_sigmask(signal.SIG_BLOCK, sigs)\n", "        old = signal.pthread_sigmask(signal.SIG_BLOCK, set())\n")], HELD_CHECK),
    ("signals_held never lets them through again", [("        signal.pthread_sigmask(signal.SIG_SETMASK, old)\n", "        signal.pthread_sigmask(signal.SIG_BLOCK, set())\n")], HELD_CHECK),
    ("append ignores its own wait", [("    wait = lock_wait() if wait is None else wait", "    wait = lock_wait()")], HELD_CHECK),
)


def _signals_held_and_append_wait(L):
    d = Tmp.new("held")
    body = ("restore = L.exit_on_signals()\n"
            "try:\n"
            "    with L.signals_held():\n"
            "        os.kill(os.getpid(), signal.SIGTERM)\n"
            "        time.sleep(0.3)\n"
            "        print('held-and-running', flush=True)\n"
            "    print('NOT-DELIVERED', flush=True)\n"
            "except L.Terminated as t:\n"
            "    print('terminated', t.signum, flush=True)\n")
    path = write_script(d, "held.py", body, libdir=os.path.dirname(L.__file__))
    p = subprocess.run([PY, path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=60)
    held = p.stdout.decode() == "held-and-running\nterminated 15\n"
    target = os.path.join(d, "rows.jsonl")
    lockfile = os.path.join(d, "append.lock")
    taken, release = threading.Event(), threading.Event()

    def holder():
        tok = L.lock(lockfile, 5)
        taken.set()
        release.wait(6)
        tok.release()
    th = threading.Thread(target=holder)
    th.start()
    state = None
    try:
        taken.wait(5)
        t0 = time.monotonic()
        try:
            L.append(target, '{"a": 1}', lock_path=lockfile, wait=0.3)
            state = "appended"
        except L.SdrExit as exc:
            state = exc.state
        took = time.monotonic() - t0
    finally:
        release.set()
        th.join()
    return held and state == "lock-timeout" and took < 6 * RETURN_FRACTION  # the holder keeps the lock for 6 s


@case(quick=True)
def case_signals_held_back_and_a_bounded_append():
    run_checks(((HELD_CHECK, _signals_held_and_append_wait),), HELD_PLANTS)


# ---------------------------------------------------------------------------
# #2: a signal that lands between the fork and the kill guard of run_capped, run and run_command is held until the guard
# ---------------------------------------------------------------------------

# The child: sdrlib loaded in a fresh interpreter (the harness's own handlers are never touched), `subprocess.Popen` (the module object
# sdrlib uses) replaced by a wrapper that starts the real one, waits up to 5 s for the command's grandchild to write its pid, then sends
# this process a REAL signal and returns: the signal lands after the child exists and before the guard. Its last line is one JSON object.
K2_CHILD = r'''import subprocess, threading
mode, d, send = sys.argv[1], sys.argv[2], [getattr(signal, n) for n in sys.argv[3].split(",") if n]
pidfile = os.path.join(d, "pid")
REAL_POPEN, REAL_SIGNAL = subprocess.Popen, signal.signal
seen = []


def popen(*a, **k):
    p = REAL_POPEN(*a, **k)
    seen.append(signal.getsignal(signal.SIGINT) is signal.default_int_handler)
    if mode in ("thread", "mask"):
        return p
    deadline = time.monotonic() + 5
    while not (os.path.exists(pidfile) and open(pidfile).read().strip()):
        if time.monotonic() > deadline:
            raise RuntimeError("no pid file after 5 s")
        time.sleep(0.02)
    for s in send:
        os.kill(os.getpid(), s)
    return p


subprocess.Popen = popen
counts = {}


def counter(raises):
    def h(signum, _frame):
        counts[signum] = counts.get(signum, 0) + 1
        if raises:
            raise KeyboardInterrupt()
    return h


HELD = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
handlers = lambda: [signal.getsignal(s) for s in HELD]
mask = lambda: sorted(int(s) for s in signal.pthread_sigmask(signal.SIG_BLOCK, []))
CMD = "sleep 25 & echo $! > %s; wait" % pidfile
PROBE = ("%s -c \"import signal; print(sorted(int(s) for s in signal.pthread_sigmask(signal.SIG_BLOCK, [])), "
         "signal.getsignal(signal.SIGINT) == signal.SIG_IGN)\"" % sys.executable)
out = {"outcome": "returned"}
pre = handlers()
if mode == "term":
    L.exit_on_signals()
elif mode == "two":
    signal.signal(signal.SIGHUP, counter(False))
    signal.signal(signal.SIGINT, counter(True))
elif mode == "mask":
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGUSR1})
    L.exit_on_signals(("SIGTERM", "SIGHUP"))
elif mode in ("restore-term", "restore-int", "init-gap", "init-gap-direct", "finally-abort"):
    L.exit_on_signals(("SIGTERM", "SIGHUP"))
elif mode == "alarm-gap":
    def alarm(_signum, _frame):
        raise TimeoutError("the alarm handler's own error")
    signal.signal(signal.SIGALRM, alarm)
before, mask0 = handlers(), mask()
if mode in ("restore-term", "restore-int", "init-gap", "init-gap-direct", "finally-abort", "alarm-gap"):
    calls, fired = {}, []

    def patched(sig, h):
        calls[sig] = calls.get(sig, 0) + 1
        if mode == "finally-abort" and sig == signal.SIGTERM and fired and getattr(h, "__name__", "") != "_record":
            fired.append(2)
            os.kill(os.getpid(), signal.SIGINT)  # a SIGINT each time SIGTERM is put back (both release() calls, loop and finally): it never is
        r = REAL_SIGNAL(sig, h)
        if mode in ("init-gap", "init-gap-direct", "alarm-gap") and sig == signal.SIGINT and calls[sig] == 1 and not fired:
            fired.append(1)
            # as the swap of SIGINT returns, a signal whose handler raises: SIGTERM (not swapped yet), or SIGALRM raising TimeoutError (an OSError)
            os.kill(os.getpid(), signal.SIGALRM if mode == "alarm-gap" else signal.SIGTERM)
        elif mode not in ("init-gap", "init-gap-direct", "alarm-gap") and sig == signal.SIGINT and calls[sig] == 2 and not fired:  # the second set of SIGINT: release() putting it back
            fired.append(1)
            os.kill(os.getpid(), signal.SIGTERM if mode == "restore-term" else signal.SIGINT)
        return r
    signal.signal = patched
try:
    if mode in ("capped", "term", "two", "restore-term", "restore-int", "init-gap", "finally-abort", "alarm-gap"):
        L.run_capped(CMD, d, None, None, 5, os.path.join(d, "log"))
    elif mode == "init-gap-direct":
        L._SpawnHold()  # a hold constructed with start=True: start()'s own except must release
    elif mode == "marker":
        L.run_capped(CMD, d, None, None, 5, os.path.join(d, "log"), marker=True)
    elif mode == "command":
        L.run_command(CMD, cwd=d, timeout=5)
    elif mode == "run":
        L.run(os.path.join(d, "starter.py"), [pidfile], cwd=d, timeout=5)
    elif mode == "mask":
        L.run_capped(PROBE, d, None, None, 30, os.path.join(d, "log"))
        with open(os.path.join(d, "log")) as fh:
            out["capped"] = fh.read().strip()
        out["command"] = L.run_command(PROBE, cwd=d, timeout=30).out.strip()
        out["run"] = L.run(os.path.join(d, "show.py"), cwd=d, timeout=30).out.strip()
    elif mode == "thread":
        res = {}

        def work():
            try:
                r1 = L.run_capped("true", d, None, None, 30, os.path.join(d, "tlog"))
                r2 = L.run(os.path.join(d, "ok.py"), cwd=d, timeout=30)
                res["ok"] = r1["rc"] == 0 and r2.rc == 0
            except BaseException as exc:
                res["ok"] = "raised %r" % (exc,)
        th = threading.Thread(target=work)
        th.start()
        th.join(60)
        out["thread"] = res.get("ok") is True and seen == [True, True]
except KeyboardInterrupt:
    out["outcome"] = "KeyboardInterrupt"
except L.Terminated as t:
    out["outcome"], out["signum"] = "Terminated", t.signum
except TimeoutError:
    out["outcome"] = "TimeoutError"
except L.Cannot as exc:  # run_capped reports an OSError raised while the command starts as Cannot `the command could not start: ...`
    out["outcome"] = "Cannot: %s" % exc.message
except RuntimeError as exc:
    out["outcome"] = "crash: %s" % exc
signal.signal = REAL_SIGNAL
if mode in ("init-gap", "init-gap-direct", "finally-abort", "alarm-gap"):  # a later signal must reach the caller's handler: no slot is left deaf
    try:
        os.kill(os.getpid(), signal.SIGTERM if mode == "finally-abort" else signal.SIGINT)
        time.sleep(0.3)
        out["later"] = "nothing"
    except KeyboardInterrupt:
        out["later"] = "KeyboardInterrupt"
    except L.Terminated as t:
        out["later"] = "Terminated %d" % t.signum
time.sleep(0.3)  # a second delivery of a held signal would land here
after = handlers()
out["callers"] = all(a == b or a == c for a, b, c in zip(after, before, pre))
out["pre_restored"] = after == pre
out["same"] = after == before and mask() == mask0
out["counts"] = {str(int(k)): v for k, v in counts.items()}
print(json.dumps(out), flush=True)
'''
K2_STARTER = ("import os, subprocess, sys\n"
              "p = subprocess.Popen(['sleep', '25'])\n"
              "with open(sys.argv[1] + '.tmp', 'w') as fh:\n"
              "    fh.write(str(p.pid))\n"
              "os.rename(sys.argv[1] + '.tmp', sys.argv[1])\n"
              "p.wait()\n")
K2_SHOW = "import signal\nprint(sorted(int(s) for s in signal.pthread_sigmask(signal.SIG_BLOCK, [])), signal.getsignal(signal.SIGINT) == signal.SIG_IGN)\n"


def _k2(L, mode, send=""):
    """Run the #2 child in `mode` against the library `L` and return its JSON object, plus `rc` and `survived` (the command's grandchild
    still alive 0.3 s after the child ended: killed here by its pid). A pid file missing after 5 s raises RuntimeError: the signal could
    not be injected, so `judge` records a crash (None), never a kill."""
    d = Tmp.new("k2-" + mode)
    for name, text in (("starter.py", K2_STARTER), ("show.py", K2_SHOW), ("ok.py", "pass\n")):
        with open(os.path.join(d, name), "w") as fh:
            fh.write(text)
    path = write_script(d, "k2.py", K2_CHILD, libdir=os.path.dirname(L.__file__))
    pidfile = os.path.join(d, "pid")
    try:
        p = subprocess.run([PY, path, mode, d, send], stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=120)
    finally:
        survived = False
        if os.path.exists(pidfile):
            pid = int(open(pidfile).read().strip())
            time.sleep(0.3)
            survived = alive(pid)
            if survived:
                os.kill(pid, signal.SIGKILL)
    lines = p.stdout.decode("utf-8", "replace").splitlines()
    try:
        out = json.loads(lines[-1])
    except (IndexError, ValueError):
        out = {"outcome": "no JSON line: %s" % p.stderr.decode("utf-8", "replace")[-300:]}
    if str(out.get("outcome")).startswith("crash: no pid file"):
        raise RuntimeError("%s: the pid file was missing after 5 s, the signal could not be injected" % mode)
    out["rc"], out["survived"] = p.returncode, survived
    return out


def _k2_interrupted(L, mode):
    o = _k2(L, mode, "SIGINT")
    return o["rc"] == 0 and o["outcome"] == "KeyboardInterrupt" and not o["survived"]


def _k2_term(L):
    o = _k2(L, "term", "SIGTERM")
    return o["rc"] == 0 and o["outcome"] == "Terminated" and o.get("signum") == signal.SIGTERM and not o["survived"]


def _k2_untouched(L):
    o = _k2(L, "mask")
    return (o["rc"] == 0 and o["outcome"] == "returned" and o["same"] and o.get("capped", "").endswith(" True") and o.get("command", "").endswith(" True")
            and o.get("run") == "%s True" % [int(signal.SIGUSR1)])


def _k2_thread(L):
    o = _k2(L, "thread")
    return o["rc"] == 0 and o["outcome"] == "returned" and o.get("thread") is True


def _k2_two(L):
    o = _k2(L, "two", "SIGHUP,SIGHUP,SIGINT,SIGINT")
    return (o["rc"] == 0 and o["outcome"] == "KeyboardInterrupt" and o["counts"] == {str(int(signal.SIGHUP)): 1, str(int(signal.SIGINT)): 1}
            and not o["survived"])


def _k2_restore(L):
    """Two runs. A SIGTERM sent while release() puts SIGINT's handler back lands on SIGTERM's recorder, which forwards it to the caller's
    one-shot handler (Terminated reaches the caller), and the finally does not reinstall that spent handler (the slots end as it left them). A SIGINT sent at the same point lands on the restored handler, which raises mid-restore: the `finally` still puts every
    other handler back (KeyboardInterrupt reaches the caller). Both times no slot keeps a recorder and the command's group is gone."""
    a, b = _k2(L, "restore-term"), _k2(L, "restore-int")
    return (a["rc"] == 0 and a["outcome"] == "Terminated" and a.get("signum") == signal.SIGTERM and a["pre_restored"] and not a["survived"]
            and b["rc"] == 0 and b["outcome"] == "KeyboardInterrupt" and b["callers"] and b["same"] and not b["survived"])


K2_1 = "run_capped: a SIGINT that lands after the child exists and before the guard is raised inside the guard: the KeyboardInterrupt reaches the caller and no process of the command's group survives (#2)"
K2_3 = "run_command: a SIGINT at the same instant is raised inside the guard and the command's group is killed (#2)"
K2_6 = "with no signal the call leaves every handler and the signal mask as they were, and the command starts with the caller's blocked and ignored sets (#2)"
K2_8 = "two signals in the window are delivered once, and the exception still reaches the caller (#2)"
K2_9 = "a signal that lands while the handlers are put back leaves no recorder installed and reaches the caller (#2)"
K2_CHECKS = (
    (K2_1, lambda L: _k2_interrupted(L, "capped")),
    ("run_capped(marker=True): the same under the start marker (#2)", lambda L: _k2_interrupted(L, "marker")),
    (K2_3, lambda L: _k2_interrupted(L, "command")),
    ("run: a script started directly is killed by group when a SIGINT lands at the same instant (#2)", lambda L: _k2_interrupted(L, "run")),
    ("a SIGTERM at the same instant under exit_on_signals ends as Terminated(15), once, after the group is killed (#2)", _k2_term),
    (K2_6, _k2_untouched),
    ("run_capped and run called from a thread that is not the main one finish normally and hold nothing (#2)", _k2_thread),
    (K2_8, _k2_two),
    (K2_9, _k2_restore),
)
K2_PLANTS = (
    ("run_capped holds nothing (#2)", [("            hold = _SpawnHold(start=False)", "            hold = _SpawnHold((), start=False)")], K2_1),
    ("_spawn holds nothing (#2)", [("    held = _SpawnHold(start=False)", "    held = _SpawnHold((), start=False)")], K2_3),
    ("the hold is released before the guard, not inside it (#2)",
     [("            try:\n                hold.release()  # the first statement inside the guard", "            hold.release()\n            try:\n                pass  # the first statement inside the guard")], K2_1),
    ("a held signal is dropped, never raised again (#2)", [("            signal.raise_signal(sig)\n", "            pass\n")], K2_8),
    ("a held signal is raised once per arrival, not de-duplicated (#2)", [("        got, self.got = list(dict.fromkeys(self.got)), []\n", "        got, self.got = list(self.got), []\n")], K2_8),
    ("an ignored signal is held, so the child gets it at its default (#2)", [("                if not callable(handler):\n", "                if handler is None:\n")], K2_6),
    ("the finally puts back every slot, a spent one-shot handler included (#2)",
     [("                    if signal.getsignal(sig) == self._record:\n                        signal.signal(sig, h)\n",
       "                    if True:\n                        signal.signal(sig, h)\n")], K2_9),
    ("the restore is not in a finally: a handler that raises mid-restore leaves a recorder installed (#2)",
     [("        try:\n            for sig, h in self.old.items():          # a real handler restored here may run (and raise) for a signal landing mid-loop\n"
       "                signal.signal(sig, h)\n        finally:\n",
       "        for sig, h in self.old.items():\n            signal.signal(sig, h)\n        if True:\n")], K2_9),
)


@case()
def case_signals_a_signal_between_the_fork_and_the_guard_is_held_until_the_guard():
    """#2: a SIGINT, SIGTERM or SIGHUP that lands after `Popen` has forked and before the call's kill-on-exception guard used to unwind with no
    group kill, leaving the command running. The issue's literal test (a patched `Popen` that raises KeyboardInterrupt) is replaced by a REAL
    signal on purpose: a Python `raise` inside `Popen` cannot be held by any fix (the exception is already raised), while a real signal is what
    the hold exists for. Each check runs the library in a fresh child interpreter (`K2_CHILD`); a pid file missing after 5 s raises RuntimeError
    in the check, which `judge` records as a crash (None), never a kill. Full tier: it waits for child pid files."""
    run_checks(K2_CHECKS, K2_PLANTS)


THREADS_HELD_CHECK = ("signals_held refuses with Cannot (exit 2, state doubtful) naming the other live thread while it is alive and holds nothing then; "
                      "once the thread has ended it holds a SIGTERM for the block as before (#2)")
THREADS_HELD_PLANTS = (
    ("signals_held ignores other threads (#2)", [("    return threading.current_thread() is threading.main_thread() and threading.active_count() <= 1 and _one_os_thread()\n", "    return True\n")],
     THREADS_HELD_CHECK),
)
THREADS_HELD_CHILD = r'''import threading
ev = threading.Event()
th = threading.Thread(target=ev.wait, args=(30,), name="k2-waiter-thread")
th.start()
mask = lambda: sorted(int(s) for s in signal.pthread_sigmask(signal.SIG_BLOCK, []))
out = {"refused": None}
mask0 = mask()
try:
    with L.signals_held():
        out["inside"] = mask()
except L.Cannot as exc:
    out["refused"] = {"code": exc.code, "state": exc.state, "message": exc.message}
out["unchanged"] = mask() == mask0
ev.set()
th.join()
deadline = time.monotonic() + 5
while len(os.listdir("/proc/self/task")) > 1 and time.monotonic() < deadline:  # join() returns before the OS thread has exited
    time.sleep(0.01)
out["tasks"] = len(os.listdir("/proc/self/task"))
L.exit_on_signals()
try:
    with L.signals_held():
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(0.3)
        out["held"] = True
    out["delivered"] = False
except L.Terminated as t:
    out["delivered"] = t.signum
print(json.dumps(out), flush=True)
'''


def _signals_held_with_a_thread(L):
    d = Tmp.new("heldthreads")
    path = write_script(d, "threads.py", THREADS_HELD_CHILD, libdir=os.path.dirname(L.__file__))
    p = subprocess.run([PY, path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=60)
    o = json.loads(p.stdout.decode("utf-8", "replace").splitlines()[-1])
    DETAIL[THREADS_HELD_CHECK] = o
    ref = o.get("refused") or {}
    return (p.returncode == 0 and ref.get("code") == 2 and ref.get("state") == "doubtful" and "k2-waiter-thread" in ref.get("message", "")
            and "inside" not in o and o["unchanged"] and o.get("held") is True and o.get("delivered") == signal.SIGTERM)


@case()
def case_signals_held_refuses_while_another_thread_is_alive():
    """#2 (the owner's decision): a per-thread mask does not hold a process-directed signal while another thread is alive (measured), so
    `signals_held` refuses loudly then (exit 2, `doubtful`, the thread named) instead of holding nothing; with the thread gone it holds as before."""
    run_checks(((THREADS_HELD_CHECK, _signals_held_with_a_thread),), THREADS_HELD_PLANTS)


ALARM_GAP_CHECK = ("an OSError that another signal's handler raises as the swap of SIGINT returns (an alarm handler raising TimeoutError) reaches the "
                   "caller instead of being swallowed (run_capped reports it as Cannot `the command could not start`), and a later SIGINT is a KeyboardInterrupt again: no recorder is left installed and unknown (#2)")
INIT_GAP_CHECK = ("a signal whose handler raises as the recorders go in (the swap of SIGINT returning) leaves no recorder installed: the exception reaches "
                  "the caller and a later SIGINT is a KeyboardInterrupt again (#2)")
INIT_GAP_PLANTS = (
    ("the replaced handler is stored only after the swap (#2)",
     [("                self.old[sig] = self.saved[sig] = handler  # stored BEFORE the swap: a handler raising as the swap returns still has it put back\n"
       "                try:\n                    signal.signal(sig, self._record)\n",
       "                try:\n                    signal.signal(sig, self._record)\n                    self.old[sig] = self.saved[sig] = handler\n")], INIT_GAP_CHECK),
    ("a signal while the recorders go in does not release them (#2)",
     [("        except BaseException:  # a signal handled while the recorders go in: none of them stays installed\n            self.release()\n            raise\n",
       "        except BaseException:  # a signal handled while the recorders go in: none of them stays installed\n            raise\n")], INIT_GAP_CHECK),
    ("an OSError raised by another signal's handler after the swap is swallowed and the recorder forgotten (#2)",
     [("                    if signal.getsignal(sig) == self._record:\n                        raise                                  # a handler's own error",
       "                    if False:\n                        raise                                  # a handler's own error")], ALARM_GAP_CHECK),
)


def _k2_init_gap(L):
    """Through run_capped, and on a hold constructed directly (start=True: its own except releases)."""
    ok = True
    for mode in ("init-gap", "init-gap-direct"):
        o = _k2(L, mode)
        ok = ok and o["rc"] == 0 and o["outcome"] == "Terminated" and o.get("signum") == signal.SIGTERM and o.get("later") == "KeyboardInterrupt"
    return ok


def _k2_alarm_gap(L):
    o = _k2(L, "alarm-gap")
    passed_on = o["outcome"] == "TimeoutError" or o["outcome"] == "Cannot: the command could not start: the alarm handler's own error"
    return o["rc"] == 0 and passed_on and o.get("later") == "KeyboardInterrupt" and not o["survived"]


@case()
def case_signals_a_signal_while_the_recorders_go_in_leaves_none_installed():
    """#2: the replaced handler is stored before the recorder goes in, a raise while the recorders go in releases them, and an OSError that
    another signal's handler raises after a swap is passed on, so a handler that raises as `signal.signal` returns cannot leave a recorder that
    release() does not know (a deaf SIGINT). Deterministic: the child wraps `signal.signal` and sends a real SIGTERM, or a SIGALRM whose handler
    raises TimeoutError, as the swap of SIGINT returns."""
    run_checks(((INIT_GAP_CHECK, _k2_init_gap), (ALARM_GAP_CHECK, _k2_alarm_gap)), INIT_GAP_PLANTS)


FINALLY_ABORT_CHECK = ("a second signal that stops the finally of release() leaves no slot deaf: the recorders still installed forward a later SIGTERM to "
                       "the caller's handler (Terminated(15)), and the command's group is gone (#2)")
FINALLY_ABORT_PLANTS = (
    ("the recorder does not forward once release began (#2)", [("        if self.releasing and callable(self.saved.get(signum)):\n", "        if False:\n")], FINALLY_ABORT_CHECK),
)


def _k2_finally_abort(L):
    o = _k2(L, "finally-abort")
    return o["rc"] == 0 and o["outcome"] == "KeyboardInterrupt" and o.get("later") == "Terminated %d" % signal.SIGTERM and not o["survived"]


@case()
def case_signals_a_restore_interrupted_twice_leaves_no_slot_deaf():
    """#2: a SIGINT while release() puts SIGINT back raises mid-restore, and a second SIGINT as its finally puts SIGTERM back stops
    the finally too, so SIGTERM and SIGHUP keep the recorder; once release() has begun the recorder forwards to the handler it replaced, so a later
    SIGTERM still ends the caller. Deterministic: the child wraps `signal.signal` and sends each SIGINT as the named handler is put back."""
    run_checks(((FINALLY_ABORT_CHECK, _k2_finally_abort),), FINALLY_ABORT_PLANTS)


OS_THREAD_CHECK = ("signals_held refuses with Cannot (exit 2, state doubtful) while a thread started through _thread (unknown to threading) is alive, "
                   "and the message names `a thread not started through threading` (#2)")
OS_THREAD_PLANTS = (
    ("signals_holdable does not look at the operating system's threads (#2)",
     [("threading.active_count() <= 1 and _one_os_thread()\n", "threading.active_count() <= 1\n")], OS_THREAD_CHECK),
)
OS_THREAD_CHILD = r'''import _thread
gate = _thread.allocate_lock()
gate.acquire()
_thread.start_new_thread(gate.acquire, ())
deadline = time.monotonic() + 5
while len(os.listdir("/proc/self/task")) < 2 and time.monotonic() < deadline:
    time.sleep(0.01)
out = {"tasks": len(os.listdir("/proc/self/task")), "holdable": L.signals_holdable(), "refused": None}
try:
    with L.signals_held():
        out["inside"] = True
except L.Cannot as exc:
    out["refused"] = {"code": exc.code, "state": exc.state, "message": exc.message}
gate.release()
print(json.dumps(out), flush=True)
'''


def _signals_held_with_an_os_thread(L):
    d = Tmp.new("heldosthread")
    path = write_script(d, "osthread.py", OS_THREAD_CHILD, libdir=os.path.dirname(L.__file__))
    p = subprocess.run([PY, path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=60)
    o = json.loads(p.stdout.decode("utf-8", "replace").splitlines()[-1])
    DETAIL[OS_THREAD_CHECK] = o
    if o["tasks"] < 2:
        raise RuntimeError("the _thread thread was not listed in /proc/self/task: the case could not set itself up")
    ref = o.get("refused") or {}
    return (p.returncode == 0 and o["holdable"] is False and ref.get("code") == 2 and ref.get("state") == "doubtful"
            and "a thread not started through threading" in ref.get("message", "") and "inside" not in o)


@case()
def case_signals_held_refuses_a_thread_not_started_through_threading():
    """#2: `threading` does not know a thread started through `_thread` (or natively by an extension, an agent or a profiler); the
    operating system's list of the process's threads does, so signals_held refuses while one is alive instead of holding nothing."""
    run_checks(((OS_THREAD_CHECK, _signals_held_with_an_os_thread),), OS_THREAD_PLANTS)


# The edges of the hold: a handler of a signal the hold does not hold (an alarm whose handler raises TimeoutError) that raises as `start()`
# returns, or at the entry of `release()`, must not leave a recorder installed. The child wraps the method and sends a real SIGALRM there,
# for run_capped and for run_command, then sends a later SIGINT and SIGTERM: each must reach the caller's handler.
EDGES_CHILD = r"""mode, d = sys.argv[1], sys.argv[2]


def alarm(_signum, _frame):
    raise TimeoutError("the alarm handler's own error")


orig_start, orig_release = L._SpawnHold.start, L._SpawnHold.release
res = {}
for name, call in (("run_capped", lambda: L.run_capped("true", d, None, None, 10, os.path.join(d, "log"))),
                   ("run_command", lambda: L.run_command("true", cwd=d, timeout=10))):
    L.exit_on_signals(("SIGTERM", "SIGHUP"))
    signal.signal(signal.SIGINT, signal.default_int_handler)
    signal.signal(signal.SIGALRM, alarm)
    sent = []

    def start(self):
        orig_start(self)
        if self.old and not sent:
            sent.append(1)
            os.kill(os.getpid(), signal.SIGALRM)  # as start() returns, the recorders in

    def release(self):
        if self.old and not sent:
            sent.append(1)
            os.kill(os.getpid(), signal.SIGALRM)  # at the entry of release(), before its first statement
        return orig_release(self)
    if mode == "start-return":
        L._SpawnHold.start = start
    else:
        L._SpawnHold.release = release
    r = {}
    try:
        call()
        r["outcome"] = "returned"
    except TimeoutError as exc:
        r["outcome"] = "TimeoutError"
    except L.Cannot as exc:
        r["outcome"] = "Cannot: %s" % exc.message
    finally:
        L._SpawnHold.start, L._SpawnHold.release = orig_start, orig_release
    r["sent"] = bool(sent)
    for later, sig in (("later_int", signal.SIGINT), ("later_term", signal.SIGTERM)):
        try:
            os.kill(os.getpid(), sig)
            time.sleep(0.2)
            r[later] = "nothing"
        except KeyboardInterrupt:
            r[later] = "KeyboardInterrupt"
        except L.Terminated as t:
            r[later] = "Terminated %d" % t.signum
    res[name] = r
print(json.dumps(res), flush=True)
"""


def _edges(L, mode):
    d = Tmp.new("edges-" + mode)
    path = write_script(d, "edges.py", EDGES_CHILD, libdir=os.path.dirname(L.__file__))
    p = subprocess.run([PY, path, mode, d], stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=120)
    try:
        o = json.loads(p.stdout.decode("utf-8", "replace").splitlines()[-1])
    except (IndexError, ValueError):
        o = {"error": p.stderr.decode("utf-8", "replace")[-300:]}
    DETAIL[EDGE_START if mode == "start-return" else EDGE_RELEASE] = o
    passed_on = ("TimeoutError", "Cannot: the command could not start: the alarm handler's own error")
    return p.returncode == 0 and all(o.get(k, {}).get("sent") and o[k]["outcome"] in passed_on and o[k]["later_int"] == "KeyboardInterrupt"
                                     and o[k]["later_term"] == "Terminated %d" % signal.SIGTERM for k in ("run_capped", "run_command"))


EDGE_START = ("run_capped and run_command: a handler of a signal outside the hold raising as start() returns (the recorders in) reaches the caller "
              "and leaves no recorder installed: a later SIGINT and SIGTERM reach the caller's handlers (#2)")
EDGE_RELEASE = ("run_capped and run_command: a handler of a signal outside the hold raising at the entry of release() reaches the caller and leaves no "
                "recorder installed: the guard releases again, and a later SIGINT and SIGTERM reach the caller's handlers (#2)")
EDGE_PLANTS = (
    ("run_capped swaps the recorders in before the try whose except releases (#2)",
     [("            hold = _SpawnHold(start=False)  # bound before any swap: the swap runs inside the try whose except releases\n            try:\n                hold.start()\n",
       "            hold = _SpawnHold()\n            try:\n")], EDGE_START),
    ("_spawn swaps the recorders in before the try whose except releases (#2)",
     [("    held = _SpawnHold(start=False)  # bound before any swap: the swap runs inside the try whose except releases\n    try:\n        held.start()\n",
       "    held = _SpawnHold()\n    try:\n")], EDGE_START),
    ("run_capped's guard does not release again before the group kill (#2)",
     [("                try:\n                    hold.release()  # idempotent: puts back a slot that a signal at release()'s entry kept from being restored\n"
       "                finally:\n                    try:\n                        os.killpg(proc.pid, signal.SIGKILL)\n                    except OSError:\n                        pass\n",
       "                try:\n                    os.killpg(proc.pid, signal.SIGKILL)\n                except OSError:\n                    pass\n")], EDGE_RELEASE),
    ("_spawn's guard does not release again before the group kill (#2)",
     [("        try:\n            held.release()  # idempotent: puts back a slot that a signal at release()'s entry kept from being restored\n"
       "        finally:\n            try:\n                os.killpg(proc.pid, signal.SIGKILL)\n            except OSError:\n                pass\n",
       "        try:\n            os.killpg(proc.pid, signal.SIGKILL)\n        except OSError:\n            pass\n")], EDGE_RELEASE),
)


@case()
def case_signals_a_raising_handler_at_the_edges_of_the_hold_leaves_no_recorder():
    """#2: the hold is bound before any swap and `start()` is the first statement of the try whose except releases, and the guard calls the
    idempotent release() again before it kills the group, so a handler of a signal the hold does not hold, raising as the recorders go in or at the
    entry of release(), cannot leave the process deaf to SIGINT, SIGTERM and SIGHUP. Deterministic: the child wraps the method and sends a real
    SIGALRM at that point."""
    run_checks(((EDGE_START, lambda L: _edges(L, "start-return")), (EDGE_RELEASE, lambda L: _edges(L, "release-entry"))), EDGE_PLANTS)


PREFLIGHT_CHILD = r'''import threading
spec = importlib.util.spec_from_file_location("gate_run_preflight", os.path.join(L_DIR, "gate-run.py"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
ev = threading.Event()
th = threading.Thread(target=ev.wait, args=(30,), name="preflight-waiter-thread")
th.start()
out = {"raised": None}
try:
    mod.main(["--root", ROOT])
    out["raised"] = "returned"
except L.SdrExit as exc:
    out["raised"] = {"code": exc.code, "state": exc.state, "message": exc.message}
finally:
    ev.set()
    th.join()
print(json.dumps(out), flush=True)
'''


def _gate_run_preflight(scripts, tag):
    """gate-run's main() called in process (as its selftest calls it) from `scripts` while a waiting thread is alive: what it raised."""
    d = Tmp.new("preflight-" + tag)
    root = os.path.join(d, "root")
    os.makedirs(root)
    path = write_script(d, "pre.py", "L_DIR = %r\nROOT = %r\n" % (scripts, root) + PREFLIGHT_CHILD, libdir=scripts)
    p = subprocess.run([PY, path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=60)
    try:
        return json.loads(p.stdout.decode("utf-8", "replace").splitlines()[-1])["raised"], os.listdir(root)
    except (IndexError, ValueError, KeyError):
        return "no JSON line: %s" % p.stderr.decode("utf-8", "replace")[-300:], os.listdir(root)


def _preflight_refused(raised, left):
    return (isinstance(raised, dict) and raised.get("code") == 2 and raised.get("state") == "doubtful" and left == []
            and raised.get("message", "").startswith("gate-run: another thread of this process is alive (") and "preflight-waiter-thread" in raised.get("message", ""))


@case()
def case_gate_run_refuses_before_the_gate_while_another_thread_is_alive():
    """#2: gate-run's main(), called in process while another thread of the process is alive, refuses before the gate with exit 2, state `doubtful`,
    naming the thread, and writes nothing (its record phase could not hold a signal). The planted copy without the check goes on to run (here it
    stops later, for another reason)."""
    raised, left = _gate_run_preflight(HERE, "real")
    verdict("gate-run's main() refuses before the gate with exit 2 `doubtful`, naming the live thread, while another thread is alive (#2)",
            _preflight_refused(raised, left), "%s left=%s" % (raised, left))
    planted = mutated_scripts([("gate-run.py", "        if not args.status and not args.receipt and not sdrlib.signals_holdable():", "        if False:")], "preflight")
    raised2, left2 = _gate_run_preflight(planted, "mut")
    mutant("gate-run without its preflight goes on with another thread alive (#2)", not _preflight_refused(raised2, left2), "%s" % (raised2,))


@case()
def case_gate_run_main_called_in_process_passes_a_signal_on():
    """K-F5 (R2F3): a caller that installed `exit_on_signals` and calls gate-run's main() as a function (the self-test does, for every case) is ended by SIGTERM;
    main used to install a handler of its own, catch Terminated and return 143 to the caller, which went on. Real SIGTERM, a real sleeping gate, the process must
    exit 143 before the sleeping gate (30 s) would have ended by itself (RETURN_FRACTION of it), say `terminated` and leave no process."""
    root = new_repo("nested", {"README.md": "r\n", "docs/process/pipeline.json": json.dumps({"gate": "sleep 30", "barrierGate": "sleep 30", "postMerge": "sleep 30", "confirmed": True})})
    _g(root, "checkout", "-q", "-b", "feat")
    _w(root, "src/a.py", "x = 1\n")
    _commit(root, "feature")
    body = ("import importlib.util\n"
            "spec = importlib.util.spec_from_file_location('gate_run_nested', os.path.join(L_DIR, 'gate-run.py'))\n"
            "mod = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(mod)\n"
            "restore = L.exit_on_signals()\n"
            "try:\n"
            "    print('ready', flush=True)\n"
            "    rc = L.guard('gate-run', mod.main, ['--root', %r])\n"
            "    print('MAIN-RETURNED', rc, flush=True)\n"
            "except L.Terminated as t:\n"
            "    print('terminated', t.signum, flush=True)\n"
            "    sys.exit(128 + t.signum)\n" % root)

    def attempt(scripts, tag):
        d = Tmp.new("nested-" + tag)
        path = write_script(d, "nest.py", "L_DIR = %r\n" % scripts + body, libdir=scripts)
        token = "%08x" % random.getrandbits(32)
        p = subprocess.Popen([PY, path], env=dict(os.environ, SDR_F4_MARK=token), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline and not _marked_sleepers(token):
                if p.poll() is not None:
                    break
                time.sleep(0.05)
            t0 = time.monotonic()
            if p.poll() is None:
                p.send_signal(signal.SIGTERM)
            try:
                out = p.communicate(timeout=60)[0].decode("utf-8", "replace")
            except subprocess.TimeoutExpired:
                p.kill()
                out = p.communicate()[0].decode("utf-8", "replace") + " [still running after 60s]"
            took = time.monotonic() - t0
        finally:
            for pid in _marked_by_token(token):
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
        alive = _marked_by_token(token)
        return p.returncode, out, took, alive
    rc, out, took, alive = attempt(HERE, "real")
    verdict("a SIGTERM to a caller that runs main() in process ends the caller: exit 143 before the 30 s gate would have ended on its own (a fraction of it, not a few seconds: the machine is never quiet), `terminated`, nothing left running",
            rc == 143 and "terminated 15" in out and "MAIN-RETURNED" not in out and took < 30 * RETURN_FRACTION and alive == [], "rc=%s took=%.1f alive=%s out=%s" % (rc, took, alive, out[-300:]))
    planted = mutated_scripts([("gate-run.py", '    entry = __name__ == "__main__"\n', "    entry = True\n")], "nested-entry")
    rc2, out2, _t2, _a2 = attempt(planted, "mut")
    mutant("a main() that always installs its own handler returns 143 to its caller, which goes on", "MAIN-RETURNED" in out2, "rc=%s out=%s" % (rc2, out2[-200:]))
    planted3 = mutated_scripts([("gate-run.py", '        if not entry and getattr(exc, "signum", None):\n            raise sdrlib.Terminated(exc.signum)\n', "")], "nested-signum")
    rc3, out3, _t3, _a3 = attempt(planted3, "mut2")
    mutant("a main() that turns the signal into an exit code and does not pass it on returns to its caller", "MAIN-RETURNED" in out3, "rc=%s out=%s" % (rc3, out3[-200:]))


PREFIXES = {"check-consistency.py": ("sdr-consistency-selftest-", ["--selftest", "--root", "{root}"]),
            "gate-run.py": ("gate-run-selftest-", ["--selftest", "--only", "a_red_gate_is_exit_1"]),
            "check-kernel.py": ("check-kernel-", ["--only", "capped_cap_regex_and_none"])}


def _marked_by_token(token):
    """pids of the processes that carry `token` in their environment (this process excluded)."""
    needle = ("SDR_F4_MARK=%s" % token).encode()
    found = []
    for n in os.listdir("/proc"):
        if n.isdigit() and int(n) != os.getpid():
            try:
                with open("/proc/%s/environ" % n, "rb") as fh:
                    if needle in fh.read(1 << 20).split(b"\0"):
                        found.append(int(n))
            except OSError:
                continue
    return found


def _marked_sleepers(token):
    out = []
    for pid in _marked_by_token(token):
        try:
            with open("/proc/%d/cmdline" % pid, "rb") as fh:
                if b"sleep" in fh.read():
                    out.append(pid)
        except OSError:
            continue
    return out


def _sigterm_mid_selftest(scripts_dir, name, root, argv=None, sleeper=False):
    """Start `name` from `scripts_dir` with TMPDIR in a private directory, wait until its own temporary directory exists (or, with `sleeper`, until a
    `sleep` of its own tree runs), send a real SIGTERM, and return (exit code, leftover directories of its prefix, surviving processes of its tree)."""
    prefix, argv = PREFIXES[name][0], argv or PREFIXES[name][1]
    work = Tmp.new("sigterm-" + name.split(".")[0])
    token = "%08x" % random.getrandbits(32)
    env = dict(os.environ, TMPDIR=work, SDR_F4_MARK=token)
    p = subprocess.Popen([PY, os.path.join(scripts_dir, name)] + [a.replace("{root}", root) for a in argv], env=env, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline and not (_marked_sleepers(token) if sleeper else any(n.startswith(prefix) for n in os.listdir(work))):
            if p.poll() is not None:
                break
            time.sleep(0.05)
        if p.poll() is None:
            p.send_signal(signal.SIGTERM)
        try:
            p.wait(timeout=120)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
    finally:
        left = sorted(n for n in os.listdir(work) if n.startswith(prefix))
        alive_after = _marked_by_token(token)
        for _ in range(60):  # a process the kill has just ended may still be listed for a moment
            if not alive_after:
                break
            time.sleep(0.05)
            alive_after = _marked_by_token(token)
        for pid in alive_after:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
    return p.returncode, left, alive_after


@case()
def case_signals_a_sigterm_mid_selftest_leaves_no_directory_and_no_process():
    root = os.path.dirname(HERE)
    for name in PREFIXES:
        rc, left, alive_after = _sigterm_mid_selftest(HERE, name, root)
        verdict("%s: SIGTERM mid-run exits 143 and leaves no temporary directory and no process of its own" % name, rc == 143 and left == [] and alive_after == [], "rc=%s left=%s alive=%s" % (rc, left, alive_after))
        # the same script without its handler (planted) leaks: a mutant that is killed only when the leak is seen
        edits = {"check-consistency.py": ("    restore = _exit_on_signals()\n", "    restore = lambda: None\n"),
                 "gate-run.py": ("    restore = sdrlib.exit_on_signals()\n    try:\n        return _selftest(only, quick)", "    restore = lambda: None\n    try:\n        return _selftest(only, quick)"),
                 "check-kernel.py": ("    restore = sdrlib.exit_on_signals()  # before the temporary directory exists: a SIGTERM unwinds through the finally that removes it\n", "    restore = lambda: None\n")}[name]
        planted = mutated_scripts([(name,) + edits], "sigterm-" + name.split(".")[0])
        rc2, left2, alive2 = _sigterm_mid_selftest(planted, name, root)
        mutant("%s without its SIGTERM handler leaves its temporary directory" % name, left2 != [], "rc=%s left=%s" % (rc2, left2))
    # a SIGTERM while a case's own child (a `sleep` started by run_capped) is running: the child dies with it
    rc, left, alive_after = _sigterm_mid_selftest(HERE, "check-kernel.py", root, ["--only", "capped_timeout_kills_the_group"], sleeper=True)
    verdict("check-kernel.py: SIGTERM while a case's child runs exits 143 and leaves neither a directory nor a process", rc == 143 and left == [] and alive_after == [], "rc=%s left=%s alive=%s" % (rc, left, alive_after))
    planted = mutated_scripts([("check-kernel.py", "    restore = sdrlib.exit_on_signals()  # before the temporary directory exists: a SIGTERM unwinds through the finally that removes it\n", "    restore = lambda: None\n")], "sigterm-child")
    rc2, left2, alive2 = _sigterm_mid_selftest(planted, "check-kernel.py", root, ["--only", "capped_timeout_kills_the_group"], sleeper=True)
    mutant("check-kernel.py without its SIGTERM handler orphans the child of the case it was running", alive2 != [], "rc=%s alive=%s" % (rc2, alive2))


@case(quick=True)
def case_hook_judges_a_commit_whose_only_path_is_non_ascii_spaced_or_has_a_newline():
    """K-F5 (R2F6): `git diff --name-only` quotes `scripts/é.py` as "scripts/\\303\\251.py", `^scripts/` missed it and the commit passed with the hook skipped. The listing
    is NUL-separated and unquoted and split in Python, so these names are matched like any other."""
    with open(HOOK_PATH, encoding="utf-8") as fh:
        text = fh.read()
    names = ("scripts/é.py", "scripts/a b.py", "scripts/x\ny.py", "scripts/日本.py", "scripts/tab\there.py")
    broken = {"scripts/sdrlib.py": "BROKEN\n"}  # the base is already broken: only a hook that runs its checker can refuse a commit of the odd path alone
    for name in names:
        def stage(root, n=name):
            _w(root, n, "x = 1\n")
            _g(root, "add", "--", n)
        rc, err, left = _hook_stage(text, stage, extra=broken)
        verdict("a commit whose only staged path is %r is judged and refused" % name, rc == 1 and left == [], "rc=%s left=%s %s" % (rc, left, err[-200:]))
    rc, _e, _l = _hook_stage(text, lambda root: (_w(root, "docs/é notes.txt", "x\n"), _g(root, "add", "--", "docs/é notes.txt")), extra=broken)
    verdict("a commit of a non-ASCII path nothing reads is not checked (rc 0: the hook stays out of the way)", rc == 0, "rc=%s" % rc)
    reverted = text.replace("-c core.quotePath=false ", "").replace(" -z ", " ")
    rc2, _e2, _l2 = _hook_stage(reverted, lambda root: (_w(root, "scripts/é.py", "x\n"), _g(root, "add", "--", "scripts/é.py")), extra=broken)
    mutant("a hook that lists the staged names quoted and newline-separated lets the non-ASCII path through", rc2 == 0, "rc=%s" % rc2)
    # a listing of the staged names that FAILS is a match (the checks run), never a skip: a `git` whose `diff` fails, on a commit of a path nothing reads
    fake = Tmp.new("fakegit")
    with open(os.path.join(fake, "git"), "w") as fh:
        fh.write("#!/bin/sh\nfor a; do [ \"$a\" = diff ] && { echo boom >&2; exit 1; }; done\nexec %s \"$@\"\n" % sdrlib.git_bin())
    os.chmod(os.path.join(fake, "git"), 0o755)
    failing = lambda t: _hook_stage(t, lambda root: (_w(root, "docs/plain.txt", "x\n"), _g(root, "add", "--", "docs/plain.txt")), extra=broken, env={"PATH": fake + os.pathsep + os.environ["PATH"]})
    rc4, _e4, _l4 = failing(text)
    verdict("a staged-names listing that fails runs the checks instead of skipping them (rc 1 on a broken base)", rc4 == 1, "rc=%s" % rc4)
    rc5, _e5, _l5 = failing(text.replace('2>/dev/null)" || return 0', '2>/dev/null)" || return 1'))
    mutant("a hook that reads a failed listing as no match skips its checks", rc5 == 0, "rc=%s" % rc5)
    reverted2 = text.replace("    local verdict\n", "    local verdict\n    return 1\n")
    rc3, _e3, _l3 = _hook_stage(reverted2, lambda root: (_w(root, "scripts/a b.py", "x\n"), _g(root, "add", "--", "scripts/a b.py")), extra=broken)
    mutant("a hook whose matcher matches nothing lets any path through", rc3 == 0, "rc=%s" % rc3)


@case(quick=True)
def case_hook_judges_a_rename_as_the_deletion_it_is():
    """`git mv scripts/sdrlib.py elsewhere/` lists only the new path with rename detection and the hook found nothing under scripts/ (K-F4 RF9)."""
    with open(HOOK_PATH, encoding="utf-8") as fh:
        text = fh.read()
    # K-F5 (R2F6): the listing now carries `-z` and `core.quotePath=false`, so the phrase changed; the intent is the same: every listing of staged names is without rename detection
    verdict("the hook asks for the staged names without rename detection", text.count("diff --cached --no-renames --name-only -z --diff-filter=ACMRDT") == text.count("diff --cached") and "--no-renames" in text)
    stage = lambda root: _g(root, "mv", "scripts/sdrlib.py", "moved-away.py")
    rc, err, left = _hook_stage(text, stage)
    verdict("a commit that only moves scripts/sdrlib.py away is judged and refused (the staged tree has no sdrlib.py)", rc == 1, "rc=%s %s" % (rc, err[-300:]))
    verdict("the rename leaves no temporary export", left == [], str(left))
    reverted = text.replace("--no-renames ", "")
    rc2, _e, _l = _hook_stage(reverted, stage)
    mutant("a hook with rename detection accepts a commit that only moves a script away", rc2 == 0, "rc=%s" % rc2)





# ---------------------------------------------------------------------------
# The native Windows platform layer, seen from POSIX (K-W1..K-W4): every dispatch on `WINDOWS` takes its POSIX side here. The Windows side
# is scripts/check-windows.py's, which runs only on native Windows. These cases assert behaviour, never the source text.
# ---------------------------------------------------------------------------

KW1_CHECK = ("on POSIX the platform layer is the POSIX one: run_capped starts the command through /bin/sh in its own session and kills its "
             "group with killpg (K-W1)")
KW1_PLANTS = (
    ("WINDOWS forced True on POSIX", [('WINDOWS = os.name == "nt"   #', 'WINDOWS = True   #')], KW1_CHECK),
)


def _posix_layer_is_the_posix_one(L):
    if L.WINDOWS is not False:
        return False
    d = Tmp.new("kw1")
    facts = os.path.join(d, "facts")
    cmd = ('read -r p c s pp pg se rest < /proc/$$/stat; printf "%%s %%s %%s %%s\\n" "$$" "$pg" "$se" "$(readlink /proc/$$/exe)" > %s; '
           'sleep 60 & echo $! >> %s' % (facts, facts))
    res = L.run_capped(cmd, d, None, None, 60, os.path.join(d, "log"))
    with open(facts, encoding="utf-8") as fh:
        first, sleeper = fh.read().split("\n")[:2]
    pid, pgrp, sid, exe = first.split(" ", 3)
    gone = not alive(int(sleeper))
    if not gone:
        os.kill(int(sleeper), signal.SIGKILL)
    return (res["rc"] == 0 and res["reading"].code == 0 and pid == pgrp == sid and os.path.realpath(exe) == os.path.realpath("/bin/sh")
            and gone)


@case()
def case_windows_port_on_posix_the_platform_layer_is_the_posix_one():
    run_checks(((KW1_CHECK, _posix_layer_is_the_posix_one),), KW1_PLANTS)


KW2_CHECK = "the default signal names on POSIX are exactly SIGTERM, SIGHUP, SIGINT after the absent SIGBREAK is skipped (K-W2)"
KW2_PLANTS = (
    ("SIGBREAK resolved with a fallback number on POSIX", [("    for name in names:\n        sig = getattr(signal, name, None)",
                                                            "    for name in names:\n        sig = getattr(signal, name, 21 if name == \"SIGBREAK\" else None)")], KW2_CHECK),
)
KW2_CHILD = ("def mine(signum, frame):\n"
             "    pass\n"
             "catchable = []\n"
             "for s in sorted(signal.valid_signals()):\n"
             "    try:\n"
             "        signal.signal(s, mine)\n"
             "        catchable.append(s)\n"
             "    except (OSError, ValueError, RuntimeError):\n"
             "        pass\n"
             "before = {s: signal.getsignal(s) for s in catchable}\n"
             "restore = L.exit_on_signals()\n"
             "installed = sorted(int(s) for s in catchable if signal.getsignal(s) is not before[s])\n"
             "restore()\n"
             "with L.signals_held():\n"
             "    held = sorted(int(s) for s in signal.pthread_sigmask(signal.SIG_BLOCK, []))\n"
             "h = L._SpawnHold()\n"
             "swapped = sorted(int(s) for s in h.old)\n"
             "h.release()\n"
             "print(json.dumps([installed, held, swapped, sorted(int(s) for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)), hasattr(signal, 'SIGBREAK')]))\n")


def _default_signal_names(L):
    d = Tmp.new("kw2")
    path = write_script(d, "names.py", KW2_CHILD, libdir=os.path.dirname(L.__file__))
    p = subprocess.run([PY, path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=60)
    if p.returncode != 0:
        DETAIL[KW2_CHECK] = p.stderr.decode("utf-8", "replace")[-300:]
        return False
    installed, held, swapped, want, has_break = json.loads(p.stdout.decode())
    DETAIL[KW2_CHECK] = "installed %s, held %s, swapped %s, want %s" % (installed, held, swapped, want)
    return not has_break and installed == held == swapped == want


@case()
def case_windows_port_default_signal_names_skip_the_absent_sigbreak():
    run_checks(((KW2_CHECK, _default_signal_names),), KW2_PLANTS)


KW3_CHECK = ("on POSIX the name helpers are the POSIX behaviour: win_name_problem is None for every Windows-forbidden row (win_name_problem_any names "
             "each, and none of the accepted names), exact_name is True "
             "without listing the directory (given a root or not), case_mismatch is None, rel_shown equals os.path.relpath, names_matching equals glob.glob for names that differ only by case "
             "and for hidden names, posix_only returns False, prints nothing and leaves NOT_RUN empty, windows_only prints its NOT RUN on POSIX "
             "line once, appends its pair once and returns True on both calls, and not_run_suffix is the empty string whatever NOT_RUN holds (K-W3)")
KW3_PLANTS = (
    ("names_matching folds case on POSIX", [("fnmatch.fnmatchcase(n, pattern)", "fnmatch.fnmatchcase(n.lower(), pattern.lower())")], KW3_CHECK),
    ("win_name_problem active on POSIX", [("        return None   # win_name_problem: a POSIX name is never judged\n", "        pass\n")], KW3_CHECK),
    ("win_name_problem_any silent on POSIX", [("    return _win_name_problem(rel)   # win_name_problem_any: judged on every system\n",
                                               "    return win_name_problem(rel)   # win_name_problem_any: judged on every system\n")], KW3_CHECK),
    ("exact_name walks on POSIX", [("        return True   # exact_name: a POSIX name is exact\n", "        pass\n")], KW3_CHECK),
    ("case_mismatch walks on POSIX", [("        return None   # case_mismatch: a POSIX name is exact\n", "        pass\n")], KW3_CHECK),
    ("posix_only True on POSIX", [("        return False   # posix_only: on POSIX the case runs", "        return True   # posix_only: on POSIX the case runs")], KW3_CHECK),
    ("not_run_suffix printed on POSIX", [('        return ""   # not_run_suffix: the POSIX last line is unchanged',
                                          '        return ", %d not run on native Windows" % len(NOT_RUN)')], KW3_CHECK),
)
WINDOWS_FORBIDDEN_ROWS = ("a:b.md", 'q"x.md', "t\tab.md", "dot.", "sp ", "nul.md", "nul.tar.gz", "COM1", "CONIN$", "x/\udcff.md", b"x/\xff.md")


def _name_helpers_are_posix(L):
    d = Tmp.new("kw3")
    for n in ("Spec.md", "spec.md", "ROADMAP-app.md", "roadmap-history.md", "Roadmap-x.md", ".ROADMAP-hidden.md", "ROADMAP-B.md"):
        with open(os.path.join(d, n), "w", encoding="utf-8") as fh:
            fh.write("x\n")
    got = {"win_name_problem": all(L.win_name_problem(r) is None for r in WINDOWS_FORBIDDEN_ROWS),
           "win_name_problem_any": all(L.win_name_problem_any(r) for r in WINDOWS_FORBIDDEN_ROWS)
           and all(L.win_name_problem_any(r) is None for r in ("docs/sub/x.md", "a.b/c.md", "null.md", "x.y", "console")),
           "exact_name": L.exact_name(os.path.join(d, "no-such-directory", "Spec.md")) is True and L.exact_name(os.path.join(d, "SPEC.md")) is True
           and L.exact_name(os.path.join(d, "No-Such-Directory", "SPEC.md"), d) is True,
           "case_mismatch": L.case_mismatch(os.path.join(d, "No-Such-Directory", "SPEC.md"), d) is None,
           "rel_shown": L.rel_shown(os.path.join(d, "docs", "ROADMAP.md"), d) == os.path.relpath(os.path.join(d, "docs", "ROADMAP.md"), d),
           "names_matching": all(sorted(L.names_matching(d, pat)) == sorted(glob.glob(os.path.join(d, pat)))
                                 for pat in ("ROADMAP-*.md", "roadmap-*.md", "*.md", ".ROADMAP-*", "spec.md", "SPEC.md"))
           and L.names_matching(os.path.join(d, "no-such-directory"), "*") == []}
    del L.NOT_RUN[:]
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        first = L.posix_only("fifo", "K-W3 posix-only case")
    got["posix_only"] = first is False and out.getvalue() == "" and L.NOT_RUN == []
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        once, twice = L.windows_only("junction", "K-W3 windows-only twin"), L.windows_only("junction", "K-W3 windows-only twin")
    got["windows_only"] = (once is True and twice is True and out.getvalue() == "NOT RUN on POSIX (junction): K-W3 windows-only twin\n"
                           and L.NOT_RUN == [("junction", "K-W3 windows-only twin")])
    got["not_run_suffix"] = L.not_run_suffix() == ""
    del L.NOT_RUN[:]
    got["not_run_suffix with nothing held"] = L.not_run_suffix() == ""
    DETAIL[KW3_CHECK] = "failed: %s" % ", ".join(k for k, v in got.items() if not v)
    return all(got.values())


@case(quick=True)
def case_windows_port_name_helpers_are_the_posix_behaviour():
    run_checks(((KW3_CHECK, _name_helpers_are_posix),), KW3_PLANTS)


KW3W_CHECK = ("exact_name and case_mismatch with WINDOWS forced and a listing that ignores case, as NTFS answers (the walk on every system): with a "
              "root, specs/Feature/spec.md asked as specs/feature/spec.md or Specs/Feature/spec.md is False and case_mismatch names the folder and "
              "its spelling on disk, the exact path is True, a mis-cased file is False, a missing middle folder is False, a folder that cannot be "
              "listed is False and case_mismatch names it; with no root, or for a "
              "path outside the root, only the last component is judged (K-W3, #41)")
KW3W_PLANTS = (
    ("the walk judges the last component only", [("        folder, comps = root, rel.split(\"/\")\n",
                                                  "        folder, comps = os.path.dirname(path), [os.path.basename(path)]\n")], KW3W_CHECK),
    ("the spelling on disk is not looked up", [("            return folder, comp, next((n for n in names if n.lower() == comp.lower()), comp)\n",
                                                "            return folder, comp, comp\n")], KW3W_CHECK),
    ("a path outside the root is walked from the root", [("rel == \"..\" or rel.startswith(\"../\"):\n", "False:\n")], KW3W_CHECK),
    ("a folder that cannot be listed passes", [("        except OSError:\n            return folder, comp, comp\n",
                                                "        except OSError:\n            return None\n")], KW3W_CHECK),
)


def _name_walk_simulated(L):
    d = os.path.realpath(Tmp.new("kw3w"))
    os.makedirs(os.path.join(d, "specs", "Feature"))
    os.makedirs(os.path.join(d, "other"))
    with open(os.path.join(d, "specs", "Feature", "spec.md"), "w", encoding="utf-8") as fh:
        fh.write("x\n")
    real_listdir = os.listdir
    locked = set()   # folders whose listing is refused (a permission error), as a folder the user cannot read answers

    def folded(path):
        """os.listdir of a path below `d` with each component below `d` looked up regardless of case, as a case-insensitive file system answers."""
        if os.path.abspath(path) in locked:
            raise PermissionError(path)
        rel, here = os.path.relpath(path, d), d
        for comp in ([] if rel == os.curdir else rel.split(os.sep)):
            names = real_listdir(here)
            hit = comp if comp in names else next((n for n in names if n.lower() == comp.lower()), None)
            if hit is None:
                raise FileNotFoundError(path)
            here = os.path.join(here, hit)
        return real_listdir(here)
    at = lambda *parts: os.path.join(d, *parts)
    saved = L.WINDOWS
    L.WINDOWS, os.listdir = True, folded
    try:
        got = {"exact path": L.exact_name(at("specs", "Feature", "spec.md"), d) is True and L.case_mismatch(at("specs", "Feature", "spec.md"), d) is None,
               "a folder in another case": L.exact_name(at("specs", "feature", "spec.md"), d) is False
               and L.case_mismatch(at("specs", "feature", "spec.md"), d) == (at("specs"), "feature", "Feature"),
               "a top folder in another case": L.exact_name(at("Specs", "Feature", "spec.md"), d) is False
               and L.case_mismatch(at("Specs", "Feature", "spec.md"), d) == (d, "Specs", "specs"),
               "a file in another case": L.exact_name(at("specs", "Feature", "Spec.md"), d) is False
               and L.case_mismatch(at("specs", "Feature", "Spec.md"), d) == (at("specs", "Feature"), "Spec.md", "spec.md"),
               "a missing middle folder": L.exact_name(at("specs", "none", "spec.md"), d) is False,
               "no root: the last component only": L.exact_name(at("specs", "feature", "spec.md")) is True
               and L.exact_name(at("specs", "feature", "Spec.md")) is False,
               "outside the root: the last component only": L.exact_name(at("specs", "feature", "spec.md"), at("other")) is True}
        locked.add(at("specs", "Feature"))
        got["a folder that cannot be listed"] = (L.exact_name(at("specs", "Feature", "spec.md"), d) is False
                                                 and L.case_mismatch(at("specs", "Feature", "spec.md"), d) == (at("specs", "Feature"), "spec.md", "spec.md"))
    finally:
        L.WINDOWS, os.listdir = saved, real_listdir
    DETAIL[KW3W_CHECK] = "failed: %s" % ", ".join(k for k, v in got.items() if not v)
    return all(got.values())


@case(quick=True)
def case_windows_port_exact_name_walks_every_component_on_a_simulated_windows():
    run_checks(((KW3W_CHECK, _name_walk_simulated),), KW3W_PLANTS)


KW4_CHECK = ("a lock() that raises after taking the lock leaves it free (flock): the exception reaches the caller, a second lock(path, 0) in the same "
             "process takes it at once, and no token is left held (K-W4)")
KW4_PLANTS = (
    ("the release on raise removed", [("    except BaseException:  # lock(): a raise after the lock was taken releases it (flock)\n        _HELD.pop(key, None)\n"
                                       "        _unflock(fd)\n        os.close(fd)\n        raise\n",
                                       "    except BaseException:  # lock(): a raise after the lock was taken releases it (flock)\n        raise\n")], KW4_CHECK),
)


def _lock_released_on_raise(L):
    d = Tmp.new("kw4")
    path = os.path.join(d, "x.lock")
    key = (os.path.realpath(path), threading.get_ident())

    def boom():
        raise RuntimeError("K-W4: the info line failed")
    saved, L.boot_id = L.boot_id, boom
    reached = False
    try:
        try:
            L.lock(path, 5)
        except RuntimeError:
            reached = True
    finally:
        L.boot_id = saved
    no_token = key not in L._HELD
    try:
        tok = L.lock(path, 0)
    except L.SdrExit as exc:
        DETAIL[KW4_CHECK] = "the second lock(path, 0) was refused: %s %s" % (exc.state, exc.message)
        return False
    tok.release()
    DETAIL[KW4_CHECK] = "reached %s, no token %s" % (reached, no_token)
    return reached and no_token


@case(quick=True)
def case_lock_that_raises_after_taking_it_leaves_it_free():
    run_checks(((KW4_CHECK, _lock_released_on_raise),), KW4_PLANTS)


# ---------------------------------------------------------------------------
# The harness: the skip guard and the suite runner (planted against in --selftest)
# ---------------------------------------------------------------------------


def ast_case_names(path):
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    return [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("case_")]


def run_suite(cases, defined, ast_names, out=None, only=None, every=None):
    """Run `cases` ([(name, fn)], the whole list or a narrowed one). Returns (exit code, executed, recorder). A case that
    raises, or registers and records no verdict, is a failure and is not counted as executed. The guards: the constant
    CASES_DEFINED must equal the ast count of the case_* functions, the cases registered (`every`, the whole list even when
    `cases` is a quick subset) must be exactly those functions, and every case that was started must have been executed."""
    global RUN
    rec = Recorder()
    if out is not None:
        rec.out = out
    outer, RUN = RUN, rec
    executed = attempted = 0
    try:
        for name, fn in cases:
            if only and only not in name:
                continue
            attempted += 1
            rec.current = name
            rec.out.write("== %s ==\n" % name)
            t0 = sdrlib.mono()
            raised = False
            try:
                fn()
            except (Exception, SystemExit) as exc:  # a case that raises (or calls sys.exit: green, no summary) is a failed case
                raised = True
                rec.failures.append("%s raised %s: %s" % (name, type(exc).__name__, str(exc)[:200]))
                rec.out.write("  FAIL case raised %s: %s\n" % (type(exc).__name__, str(exc)[:300]))
            if not raised and rec.per_case.get(name, 0) == 0 and name in rec.not_run:
                pass   # the case said it could not judge for lack of the local list: neither executed nor failed, counted apart
            elif not raised and rec.per_case.get(name, 0) == 0:
                rec.failures.append("%s: the case registered and recorded no verdict (skipped, or an exception swallowed)" % name)
                rec.out.write("  FAIL the case recorded no verdict\n")
            elif not raised:
                executed += 1
            rec.out.write("  (%.1fs)\n" % (sdrlib.mono() - t0))
    finally:
        RUN = outer
    if only is not None and attempted == 0:
        rec.failures.append("--only %s matches no case: nothing ran (an empty green is not a pass)" % only)
    if defined != len(ast_names):
        rec.failures.append("the constant CASES_DEFINED is %d and the ast counts %d case_* functions" % (defined, len(ast_names)))
    names = sorted(n for n, _f in (cases if every is None else every))
    if names != sorted(ast_names):
        rec.failures.append("the cases registered are not the case_* functions of the file: %s" % sorted(set(names) ^ set(ast_names)))
    if executed + len(set(rec.not_run)) != attempted:
        rec.failures.append("%d cases started and %d executed" % (attempted, executed))
    return (1 if rec.failures else 0), executed, rec


def registered(quick=False):
    """[(function name, fn)] of the registered cases in file order, the cheap ones only when `quick`."""
    names = ast_case_names(os.path.abspath(__file__))
    out = []
    for fname in names:
        key = fname[len("case_"):]
        if key in CASE_FNS and (CASE_FNS[key][1] or not quick):
            out.append((key, CASE_FNS[key][0]))
    return out


def summary_line(defined, executed, killed, total, partial=False):
    return "cases defined %d, executed %d, mutants killed %d of %d" % (defined, executed, killed, total) if not partial else \
        "partial run: cases defined %d, executed %d, mutants killed %d of %d" % (defined, executed, killed, total)


def main(argv=None):
    ap = argparse.ArgumentParser(prog=NAME, description="the tests of scripts/sdrlib.py")
    ap.add_argument("--selftest", action="store_true", help="the harness's own planted defects")
    ap.add_argument("--quick", action="store_true", help="only the cheap cases (the pre-commit hook's tier)")
    ap.add_argument("--only", help="run only the cases whose name contains this (a partial run)")
    ap.add_argument("--list", action="store_true", help="list the case_* functions")
    ap.add_argument("--keep", action="store_true", help="keep the temporary repositories (say why in the same breath: they are evidence)")
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)
    if args.selftest:
        return selftest()
    if args.list:
        for n, _f in registered():
            print(n)
        return 0
    cases = registered(args.quick)
    snapshot = bytecode_files(os.path.dirname(HERE))
    t0 = sdrlib.mono()
    restore = sdrlib.exit_on_signals()  # before the temporary directory exists: a SIGTERM unwinds through the finally that removes it
    Tmp.root = None
    try:
        Tmp.root = tempfile.mkdtemp(prefix="check-kernel-")
        rc, executed, rec = run_suite(cases, CASES_DEFINED, [n[len("case_"):] for n in ast_case_names(os.path.abspath(__file__))],
                                      sys.stdout, args.only, registered())
    except sdrlib.Terminated as sig:
        return 128 + sig.signum
    finally:
        restore()
        if Tmp.root and args.keep:
            print("kept: %s" % Tmp.root)
        elif Tmp.root:
            shutil.rmtree(Tmp.root, ignore_errors=True)
    stray = stray_bytecode(os.path.dirname(HERE), snapshot)
    if stray:
        rec.failures.append("bytecode was written into the tree: %s" % ", ".join(sorted(stray)[:5]))
        rc = 1
    print()
    for f in rec.failures:
        print("FAILED: %s" % f)
    partial = bool(args.only or args.quick)
    if rec.not_run:   # counted on the line before the last one, which is the same in every state; in a release a case that did not run is a refusal
        print("NOT RUN (no local vocabulary): %d cases" % len(rec.not_run))
        if os.environ.get("SDR_RELEASE") == "1":
            print("FAILED: a release is never cut by a scanner that did not run")
            rc = 1
    print("%d verdicts in %.0fs" % (rec.verdicts, sdrlib.mono() - t0))
    sdrlib.summary(NAME, summary_line(CASES_DEFINED, executed, rec.killed, rec.mutants, partial))
    return rc


def selftest():
    """The harness's own planted defects, on fake suites (the real replay is the default run)."""
    failures, checks, killed = [], [0], [0]
    mutants = [0]
    sink = open(os.devnull, "w")

    def expect(name, ok, is_mutant=True):
        checks[0] += 1
        if is_mutant:
            mutants[0] += 1
            killed[0] += 1 if ok else 0
        print("  %s" % ("planted %s: killed" % name if ok and is_mutant else "ok  %s" % name if ok else "FAIL %s" % name))
        if not ok:
            failures.append(name)
    good = [("case_a", lambda: verdict("holds", True)), ("case_b", lambda: mutant("killed", True))]
    rc, executed, rec = run_suite(good, 2, ["case_a", "case_b"], sink)
    expect("a clean suite exits 0 with every case executed and every mutant killed", rc == 0 and executed == 2 and rec.killed == rec.mutants == 1, False)
    rc, executed, rec = run_suite(good[:1], 2, ["case_a", "case_b"], sink)
    expect("a defined case that is not executed makes the run exit 1 (K-PD-52)", rc == 1 and any("not the case_*" in f for f in rec.failures))

    def swallow():
        try:
            raise ValueError("x")
        except ValueError:
            pass
    rc, executed, rec = run_suite([("case_s", swallow)], 1, ["case_s"], sink)
    expect("a case that registers and swallows an exception makes the run exit 1", rc == 1 and executed == 0)

    def traceback_kill():
        verdict("before", True)
        raise ValueError("the mutant only crashed the check")
    rc, executed, rec = run_suite([("case_t", traceback_kill)], 1, ["case_t"], sink)
    expect("a mutant killed by a traceback does not count: the run exits 1 and the case is not executed", rc == 1 and executed == 0)
    rc, executed, rec = run_suite(good, 2, ["case_a", "case_b", "case_gone"], sink)
    expect("the skip guard with a deleted case: a case_* function that is not registered makes the run exit 1", rc == 1 and any("not the case_*" in f for f in rec.failures))
    rc, executed, rec = run_suite(good, 3, ["case_a", "case_b"], sink)
    expect("a CASES_DEFINED constant that differs from the ast count makes the run exit 1", rc == 1 and any("CASES_DEFINED" in f for f in rec.failures))

    def quits():
        verdict("before", True)
        sys.exit(0)
    rc, executed, rec = run_suite([("case_q", quits)], 1, ["case_q"], sink)
    expect("a case that calls sys.exit(0) is a failed case, never a green exit of the whole run", rc == 1 and executed == 0)
    rc, executed, rec = run_suite(good[:1] + [("case_n", lambda: RUN.skip("case_n"))], 2, ["case_a", "case_n"], sink)
    expect("a case that says it could not judge for lack of the local list is counted apart: not executed, not failed, the run is green", rc == 0 and executed == 1 and rec.not_run == ["case_n"], False)
    rc, executed, rec = run_suite(good[:1] + [("case_n", lambda: RUN.skip("another"))], 2, ["case_a", "case_n"], sink)
    expect("a case that records nothing and did not say so itself is still a failed case", rc == 1 and executed == 1)
    rc, executed, rec = run_suite(good, 2, ["case_a", "case_b"], sink, only="case_nowhere")
    expect("--only that matches no case is exit 1, not an empty green", rc == 1 and executed == 0)
    d = tempfile.mkdtemp(prefix="check-kernel-selftest-")
    try:
        os.makedirs(os.path.join(d, "scripts", "__pycache__"))
        with open(os.path.join(d, "scripts", "__pycache__", "x.pyc"), "wb") as fh:
            fh.write(b"\0")
        found = stray_bytecode(d)
        already = stray_bytecode(d, bytecode_files(d))
        os.remove(os.path.join(d, "scripts", "__pycache__", "x.pyc"))
        os.rmdir(os.path.join(d, "scripts", "__pycache__"))
        clean = stray_bytecode(d)
    finally:
        shutil.rmtree(d, ignore_errors=True)
    expect("a .pyc left behind in the tree is found", len(found) == 2)
    d2 = tempfile.mkdtemp(prefix="check-kernel-selftest-")
    try:
        pyc = os.path.join(d2, "scripts", "__pycache__", "sdrlib.cpython-312.pyc")
        os.makedirs(os.path.dirname(pyc))
        with open(pyc, "wb") as fh:
            fh.write(b"\0")
        snap = bytecode_files(d2)
        os.utime(os.path.dirname(pyc), (1, 1))          # the directory's mtime moves; no file in it was touched
        dir_only = stray_bytecode(d2, snap)
        os.utime(pyc, (2, 2))                           # a .pyc rewritten by the run is the run's
        rewritten = stray_bytecode(d2, snap)
        os.remove(pyc)
        os.rmdir(os.path.dirname(pyc))
        os.makedirs(os.path.dirname(pyc))               # a directory that is new since the snapshot is the run's
        new_dir = stray_bytecode(d2, {})
    finally:
        shutil.rmtree(d2, ignore_errors=True)
    expect("bytecode that already existed and was not rewritten is not this run's, whatever its directory's mtime says (K-B0e)", dir_only == [], False)
    expect("a .pyc rewritten during the run is found (K-B0e)", rewritten == [pyc])
    expect("a __pycache__ directory new since the snapshot is found (K-B0e)", new_dir == [os.path.dirname(pyc)])
    expect("a clean tree is clean and bytecode that was there before the run is not this run's", clean == [] and already == [], False)
    expect("the ast count of this file is the constant CASES_DEFINED", len(ast_case_names(os.path.abspath(__file__))) == CASES_DEFINED, False)
    sink.close()
    print()
    for f in failures:
        print("FAILED: %s" % f)
    sdrlib.summary(NAME, summary_line(checks[0], checks[0] - len(failures), killed[0], mutants[0]))
    return 1 if failures else 0


if __name__ == "__main__":
    with sdrlib.git_isolation():  # the suite's repositories are its own, whatever the caller's GIT_* and TMPDIR are
        sys.exit(sdrlib.guard(NAME, main))
