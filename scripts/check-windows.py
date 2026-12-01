#!/usr/bin/env python3
# Layer: maintainer
"""check-windows: the kernel's Windows replay, the native Windows twin of check-kernel.py.

Maintainer tool, not copied by the installers. The cases below run `scripts/sdrlib.py`'s native Windows platform layer on real
processes, Job Objects, locks, junctions and git repositories; each planted defect is a private copy of sdrlib.py with one edit, KILLED
only when the case it names returns a failed verdict on it (a crash is never a kill). The cases run only on native Windows: there they
are started by scripts/windows-lane.sh (WL-2), and their output is judged by
`scripts/fixtures/pipeline/require_cases.py --table scripts/fixtures/pipeline/required-cases-windows.json windows-kernel`.

    python3 scripts/check-windows.py              the replay: every case and every planted defect (native Windows only)
    python3 scripts/check-windows.py --selftest   the static check, on every system: every plant anchor occurs exactly once in
                                                  scripts/sdrlib.py, the case names are unique and equal the KW list and windows-kernel's
                                                  required names, every plant names an existing case, and its own three plants are killed

On POSIX the replay prints `check-windows: native Windows only: nothing ran` and exits 2 (a skip is never a pass). The replay's last
line is `check-windows: cases defined N, executed N, mutants killed M of M, K not run on native Windows` (K from
sdrlib.not_run_suffix(): KW-13's symbolic-link half, when the machine has no symlink privilege). A case prints one line, `  ok   <KW
name>` or `  FAIL <KW name>`, after all its verdicts; a sub-verdict prints under another name (KW-13's `<name>: the symbolic-link half`).
Exit codes: 0 every case held and every plant was killed, 1 a case failed or a plant survived, 2 could not run (POSIX included).

Module level imports only the standard library every platform has; sdrlib is loaded by path inside the functions, and ctypes'
Windows parts are reached only inside the replay. Its scratch repositories are made inside `sdrlib.git_isolation`.
"""

import argparse
import contextlib
import errno
import importlib.util
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
NAME = "check-windows"
TABLE = os.path.join(HERE, "fixtures", "pipeline", "required-cases-windows.json")
TABLE_KEY = "windows-kernel"
CHILD_S = 180          # the ceiling of one child interpreter a case starts
PY = sys.executable

# The case names, exactly as the latest revision of the design states each (KW-1 .. KW-28).
KW = (
    "run_capped: a command and the grandchild it starts are both gone after a normal exit (job terminated, ActiveProcesses 0)",
    "run_capped: a timeout kills the whole job and reads `timeout after Ns`",
    "a SIGINT raised (signal.raise_signal) inside a patched Popen after the process exists is held and raised inside the guard; the job is gone (#2 on Windows)",
    "the command is suspended until it is in the job: a child it would start before assignment never exists",
    "killing the caller (TerminateProcess) kills the gate through KILL_ON_JOB_CLOSE; a second gate-run claim then succeeds",
    "gate_shell picks `<root>\\bin\\sh.exe` from `git --exec-path`; inside it `command -v bash cat grep sed` resolve under the Git root even with a "
    "directory holding a fake WindowsApps-style `bash.exe` first on the Windows PATH; a fake Git whose `--exec-path` root has no `bin\\sh.exe` is "
    "exit 2 `shell-missing`; nothing falls back to cmd.exe",
    "the started-marker: a shell that never ran gives started False and exit 2 infrastructure, never a red",
    "a memory cap hit reads infrastructure: killed even when the command exits 1 (Q-W2 a)",
    "msvcrt lock: a second process gets lock-timeout within its wait; the lock is free after the holder is terminated",
    "lock() writes its info line without os.pwrite",
    "read_json and history_rows read a regular file and refuse a directory, exit 2",
    "write_atomic retries a target another process holds open and succeeds when it is closed; a target held past the retry is exit 2 and the old file is intact",
    "open_no_link refuses a junction and (when the privilege exists, else NOT RUN said loud) a symbolic link at the name",
    "a git read through sdrlib.git runs no hook",
    "stdout as a pipe in cp1252: a non-ASCII summary line is written, exit as the script decided",
    "through `run_capped` and `<root>\\bin\\sh.exe`, a program ending with 0xC0000005, 0xC000013A, 0xC0000017 and 0xC000001D reads `infrastructure: "
    "killed`; one ending with 0xC00000FD reads exit 127, an ordinary failure (the declared limit); exit 1 reads a failure; `TerminateJobObject(137)` "
    "reads killed",
    "signals_held holds a SIGINT raised in the block and delivers it after; with another thread alive it is exit 2 doubtful",
    "run(lock=token) is exit 2 on Windows; SDR_LOCK_FD set is exit 2",
    "append outside a git repository on Windows locks `<path>.lock`, writes the line, and a second process waits for it then appends",
    "a gate whose first word does not resolve in the gate shell is exit 2 gate-command-missing and records nothing; a `python3` shim that exits 1 is "
    "exit 2 gate-interpreter-broken",
    "win_name_problem names each Windows-forbidden form (colon, double quote, tab, trailing dot, trailing space, nul.md, nul.tar.gz, COM1, CONIN$, a "
    "lone surrogate) and accepts docs/sub/x.md, a.b/c.md, null.md and U+2028 in a name; every sdrlib site B5w-1's scan guards (§C.1) answers as its "
    "ledger row says for such a name",
    "exact_name is False for Spec.md asked as spec.md, True for the exact name, False for a missing file (which its callers never ask: lexists first)",
    "rel_shown writes docs/ROADMAP.md with a slash",
    "names_matching does not take roadmap-history.md for ROADMAP-*.md, and keeps glob's hidden-name rule",
    "posix_only prints the one-format NOT RUN line, returns True, appends (facility, case) to NOT_RUN, and the case runs none of its body; a second "
    "call with the same pair prints nothing and appends nothing; not_run_suffix ends with \", K not run on native Windows\" for K = 0 and K = 2; "
    "windows_only returns False, prints nothing and appends nothing",
    "junction makes a junction is_link reports; fake_program is reached through shell_argv, os.system and shutil.which + CreateProcess, and a fake "
    "that is not on PATH fails the reachability check loud",
    "commit_paths commits a double quote, a tab, a colon and a trailing dot through the index alone, every git call it makes carries -c "
    "core.protectNTFS=false, the working tree is untouched, and git diff --name-only -z lists them byte for byte",
    "a lock() that raises after taking the lock leaves it free (msvcrt)",
)
SYMLINK_HALF = KW[12] + ": the symbolic-link half"   # machine-dependent (symlink privilege): an ok line under this name, or its NOT RUN line

# The planted defects: (title, [(old, new)] edits of a private copy of scripts/sdrlib.py, the KW name of the case that must fail on it).
PLANTS = (
    ("job without KILL_ON_JOB_CLOSE", [("            info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE",
                                        "            info.BasicLimitInformation.LimitFlags = 0")], KW[4]),
    ("resume before assignment", [("        _win_assign(job, handle)\n        _win_resume(proc.pid)\n", "        _win_resume(proc.pid)\n        _win_assign(job, handle)\n")], KW[3]),
    ("no terminate on the normal path", [("                    job.terminate(137)       # no descendant outlives the run, normal exit included\n",
                                          "                    pass\n")], KW[0]),
    ("_SpawnHold released before the guard", [("                    guard_hold.start()\n                    proc, job = _win_start(argv, popen_kw, limit)\n",
                                               "                    guard_hold.start()\n                    guard_hold.release()\n                    proc, job = _win_start(argv, popen_kw, limit)\n")], KW[2]),
    ("cmd.exe fall-back", [('        raise Cannot("%s: there is no bin\\\\sh.exe under %s (from `git --exec-path`)" % (SHELL_MISSING, root))',
                            '        return os.environ.get("ComSpec", "cmd.exe")')], KW[5]),
    ("usr\\bin\\sh.exe chosen", [('    sh = os.path.join(root, "bin", "sh.exe")', '    sh = os.path.join(root, "usr", "bin", "sh.exe")')], KW[5]),
    ("a literal mingw64 root", [("    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.normpath(execpath))))",
                                 '    return os.path.normpath(execpath).split("\\\\mingw64\\\\")[0]')], KW[5]),
    ("the WindowsApps refusal removed", [('        bases.append(os.path.join(os.environ["LOCALAPPDATA"], "Microsoft", "WindowsApps"))', "        pass")], KW[5]),
    ("marker always true", [('            res["started"] = os.path.getsize(mark_path) > 0', '            res["started"] = True')], KW[6]),
    ("limit message ignored", [("            if n.value == _JOB_OBJECT_MSG_JOB_MEMORY_LIMIT:", "            if False:")], KW[7]),
    ("retry removed", [("            if mono() >= deadline:\n                raise Cannot(\"%s could not be replaced", "            if True:\n                raise Cannot(\"%s could not be replaced")], KW[11]),
    ("reparse check removed", [("    if before is not None and is_link(before):", "    if False:")], KW[12]),
    ("hooksPath /dev/null kept", [('    GIT_READ_CONFIG = ("-c", "core.hooksPath=" + os.devnull)', "    pass")], KW[13]),
    ("stdio not reconfigured", [('            _stream.reconfigure(encoding="utf-8", errors="backslashreplace")', "            pass")], KW[14]),
    ("NTSTATUS range dropped", [("    if rc >= 0xC0000000:\n        return True\n", "    if False:\n        return True\n")], KW[15]),
    ("the n<<8 rule dropped", [("    return rc in _MSYS_SIGNALLED\n", "    return False\n")], KW[15]),
    ("the check refuses an unchecked form", [("        return None   # first word: an unchecked form runs as today",
                                              "        raise Cannot(\"gate-command-missing: '%s' is not found in Git for Windows' sh\" % w)")], KW[19]),
    ("System32 matched case-sensitively", [("    low = where.lower()\n", "    low = where\n")], KW[19]),
    ("the colon rule dropped", [("_WIN_FORBIDDEN = '<>:\"|?*\\\\'", "_WIN_FORBIDDEN = '<>\"|?*\\\\'")], KW[20]),
    ("the trailing-dot rule dropped", [('        if comp[-1:] in (".", " "):', '        if comp[-1:] in (" ",):')], KW[20]),
    ("exact_name always True", [('        return os.path.basename(path) in os.listdir(os.path.dirname(path) or ".")', "        return True")], KW[21]),
    ("rel_shown without the replace", [('    return os.path.relpath(path, root).replace(os.sep, "/")', "    return os.path.relpath(path, root)")], KW[22]),
    ("names_matching through fnmatch.fnmatch", [("fnmatch.fnmatchcase(n, pattern)", "fnmatch.fnmatch(n, pattern)")], KW[23]),
    ("posix_only printing an ok line", [('    print("NOT RUN on native Windows (%s): %s" % (facility, case), flush=True)', '    print("  ok   %s" % case, flush=True)')], KW[24]),
    ("the pair de-duplication removed", [("    if pair in NOT_RUN:\n        return True   # posix_only: said once\n", "")], KW[24]),
    ("the reachability check removed", [("    if not found or os.path.normcase(os.path.realpath(os.path.dirname(found))) != ",
                                         "    if False and found and os.path.normcase(os.path.realpath(os.path.dirname(found))) != ")], KW[25]),
    ("the release on raise removed", [("    except BaseException:   # lock(): a raise after the lock was taken releases it (msvcrt)\n        _HELD.pop(key, None)\n"
                                       "        _unflock(fd)\n        os.close(fd)\n        raise\n",
                                       "    except BaseException:   # lock(): a raise after the lock was taken releases it (msvcrt)\n        raise\n")], KW[27]),
)


# ---------------------------------------------------------------------------
# Loading the library under test by path, and the per-run context
# ---------------------------------------------------------------------------


def load_sdrlib(directory):
    """sdrlib.py of `directory` as a private module (never put in sys.modules: a planted copy never touches the real one)."""
    spec = importlib.util.spec_from_file_location("sdrlib_w%d" % random.getrandbits(32), os.path.join(directory, "sdrlib.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Ctx(object):
    """What a case is handed: fresh directories under the run's root, the sub-verdict printer, the details of a failure."""

    def __init__(self, root, quiet=False):
        self.root = root
        self.quiet = quiet
        self.detail = []
        self.started = []     # pids a case started and must not leave behind

    def dir(self, tag):
        d = os.path.join(self.root, "%s-%d-%s" % (tag, len(os.listdir(self.root)), os.urandom(3).hex()))
        os.makedirs(d)
        return d

    def say(self, name, ok):
        if not self.quiet:
            print("  %s %s" % ("ok  " if ok else "FAIL", name), flush=True)

    def note(self, text):
        self.detail.append(str(text)[:300])


def q(path):
    """A Windows path for Git's sh: forward slashes, single-quoted."""
    return "'%s'" % path.replace("\\", "/")


def script(d, name, body):
    path = os.path.join(d, name)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(body)
    return path


CHILD_HEAD = ("import importlib.util, json, os, signal, subprocess, sys, threading, time\n"
              "sys.dont_write_bytecode = True\n"
              "_spec = importlib.util.spec_from_file_location('sdrlib', os.path.join(%r, 'sdrlib.py'))\n"
              "L = importlib.util.module_from_spec(_spec)\n"
              "_spec.loader.exec_module(L)\n")


def child_env(extra=None):
    """This process's environment without the variables that would hide the encoding under test (W-M3), plus `extra`."""
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
    env.update(extra or {})
    return env


def child(L, c, body, extra_env=None, stdout=subprocess.PIPE, wait=True):
    """A fresh child interpreter that loads the library under test (by path) as L and runs `body`."""
    path = script(c.dir("child"), "child.py", CHILD_HEAD % os.path.dirname(L.__file__) + body)
    argv = [PY, "-B", path]
    if not wait:
        return subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=stdout, stderr=subprocess.STDOUT, env=child_env(extra_env))
    return subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=stdout, stderr=subprocess.STDOUT, env=child_env(extra_env), timeout=CHILD_S)


def last_json(text):
    for ln in reversed(text.decode("utf-8", "replace").replace("\r", "").split("\n")):
        if ln.startswith("{") or ln.startswith("["):
            return json.loads(ln)
    raise ValueError("no JSON line in the child's output: %r" % text[-300:])


def alive(pid):
    """True while the process `pid` runs (Windows: OpenProcess + WaitForSingleObject)."""
    import ctypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(0x00100000 | 0x1000, False, int(pid))   # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        return k.WaitForSingleObject(ctypes.c_void_p(h), 0) == 0x102   # WAIT_TIMEOUT: still running
    finally:
        k.CloseHandle(ctypes.c_void_p(h))


def kill_pid(pid):
    """Terminate a process a case started itself (its pid read from a file the case created)."""
    import ctypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(0x0001, False, int(pid))   # PROCESS_TERMINATE
    if h:
        k.TerminateProcess(ctypes.c_void_p(h), 1)
        k.CloseHandle(ctypes.c_void_p(h))


def gone_within(pids, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if not any(alive(p) for p in pids):
            return True
        time.sleep(0.1)
    return not any(alive(p) for p in pids)


def read_pids(path, n, seconds):
    """The first `n` pids written (one per line) to `path`, waiting at most `seconds`; [] when they did not come."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            with open(path, encoding="utf-8") as fh:
                got = [int(x) for x in fh.read().split()]
            if len(got) >= n:
                return got[:n]
        except (OSError, ValueError):
            pass
        time.sleep(0.1)
    return []


def leave_nothing(c, pids):
    for p in pids:
        if alive(p):
            c.note("left running, terminated now: %s" % p)
            kill_pid(p)


SLEEPER = ("import subprocess, sys, time\n"
           "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'])\n"
           "with open(sys.argv[1], 'w') as fh:\n"
           "    fh.write('%d\\n' % p.pid)\n"
           "time.sleep(float(sys.argv[2]))\n")


# ---------------------------------------------------------------------------
# The cases (each returns True, False or a {verdict: bool}; the library's own SdrExit is a False, any other exception a crash)
# ---------------------------------------------------------------------------

CASES = []


def case(index):
    def deco(fn):
        CASES.append((KW[index], fn))
        return fn
    return deco


@case(0)
def case_kw1_normal_exit(L, c):
    d = c.dir("kw1")
    pids = os.path.join(d, "pids")
    s = script(d, "sleeper.py", SLEEPER)
    res = L.run_capped("%s %s %s 0" % (q(PY), q(s), q(pids)), d, None, None, 120, os.path.join(d, "log"))
    grand = read_pids(pids, 1, 5)
    gone = bool(grand) and gone_within(grand, 5)
    leave_nothing(c, grand)
    return {"exit 0 read as a pass": res["rc"] == 0 and res["reading"].code == 0, "the grandchild is gone": gone,
            "peak unmeasured": res["peakRssKiB"] is None and res["peakSource"] == "unmeasured"}


@case(1)
def case_kw2_timeout(L, c):
    d = c.dir("kw2")
    pids = os.path.join(d, "pids")
    s = script(d, "sleeper.py", SLEEPER)
    t0 = time.monotonic()
    res = L.run_capped("%s %s %s 600" % (q(PY), q(s), q(pids)), d, None, None, 5, os.path.join(d, "log"))
    took = time.monotonic() - t0
    grand = read_pids(pids, 1, 1)
    gone = bool(grand) and gone_within(grand, 5)
    leave_nothing(c, grand)
    return {"timed out": res["timedOut"] is True and (res["reading"].code, res["reading"].reason) == (2, "timeout after 5s"),
            "the grandchild is gone": gone, "within its bound": took < 120}


KW3_CHILD = ("L.gate_shell()\n"
             "real = L.subprocess.Popen\n"
             "made = []\n"
             "class P(real):\n"
             "    def __init__(self, *a, **k):\n"
             "        real.__init__(self, *a, **k)\n"
             "        made.append(self)\n"
             "        signal.raise_signal(signal.SIGINT)\n"
             "os.environ['PYX'] = sys.argv[1]\n"
             "L.subprocess.Popen = P\n"
             "out = {}\n"
             "try:\n"
             "    L.run_capped('\"$PYX\" -c \"import time; time.sleep(600)\"', sys.argv[2], None, None, 120, os.path.join(sys.argv[2], 'log'))\n"
             "    out['raised'] = 'nothing'\n"
             "except KeyboardInterrupt:\n"
             "    out['raised'] = 'KeyboardInterrupt'\n"
             "finally:\n"
             "    L.subprocess.Popen = real\n"
             "p = made[0] if made else None\n"
             "end = time.monotonic() + 10\n"
             "while p is not None and p.poll() is None and time.monotonic() < end:\n"
             "    time.sleep(0.1)\n"
             "out['gone'] = p is not None and p.poll() is not None\n"
             "if p is not None and p.poll() is None:\n"
             "    p.kill()\n"
             "print(json.dumps(out))\n")


@case(2)
def case_kw3_signal_in_popen(L, c):
    d = c.dir("kw3")
    body = KW3_CHILD.replace("sys.argv[1]", repr(PY.replace("\\", "/"))).replace("sys.argv[2]", repr(d))
    r = child(L, c, body)
    got = last_json(r.stdout)
    return {"the SIGINT held since before the start is raised inside the guard": got.get("raised") == "KeyboardInterrupt", "the job is gone": got.get("gone") is True}


@case(3)
def case_kw4_suspended_until_in_the_job(L, c):
    d = c.dir("kw4")
    pids = os.path.join(d, "pids")
    s = script(d, "sleeper.py", SLEEPER)
    real = L._win_assign

    def slow(job, handle):
        time.sleep(3)
        real(job, handle)
    L._win_assign = slow
    try:
        try:
            res = L.run_capped("%s %s %s 6" % (q(PY), q(s), q(pids)), d, None, None, 120, os.path.join(d, "log"))
            ran = res["rc"] == 0
        except L.SdrExit as exc:
            ran = False
            c.note(exc.message)
    finally:
        L._win_assign = real
    grand = read_pids(pids, 1, 2)
    gone = bool(grand) and gone_within(grand, 5)
    leave_nothing(c, grand)
    return {"the command ran": ran, "its child, started after the assignment, is gone with the job": gone}


KW5_CHILD = ("tok = L.lock(sys.argv[1], 0)\n"
             "print('held', flush=True)\n"
             "L.run_capped(sys.argv[2], sys.argv[3], None, None, 600, os.path.join(sys.argv[3], 'log'))\n")


@case(4)
def case_kw5_kill_on_job_close(L, c):
    d = c.dir("kw5")
    claim, pids = os.path.join(d, "claim.lock"), os.path.join(d, "pids")
    s = script(d, "sleeper.py", SLEEPER)
    cmd = "%s %s %s 600" % (q(PY), q(s), q(pids))
    body = KW5_CHILD.replace("sys.argv[1]", repr(claim)).replace("sys.argv[2]", repr(cmd)).replace("sys.argv[3]", repr(d))
    a = child(L, c, body, wait=False)
    try:
        grand = read_pids(pids, 1, 60)
        a.kill()
        a.wait(timeout=30)
    finally:
        if a.poll() is None:
            a.kill()
    gone = bool(grand) and gone_within(grand, 10)
    leave_nothing(c, grand)
    try:
        tok = L.lock(claim, 5)
        tok.release()
        claimed = True
    except L.SdrExit as exc:
        claimed = False
        c.note(exc.message)
    return {"the gate is gone with its caller": gone, "a second claim succeeds": claimed}


KW6_CHILD = ("out = {}\n"
             "try:\n"
             "    sh = L.gate_shell()\n"
             "    out['shell'] = sh\n"
             "    p = subprocess.run([sh, '-c', 'for t in bash cat grep sed; do command -v \"$t\" || echo MISSING; done'], stdin=subprocess.DEVNULL,\n"
             "                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)\n"
             "    out['tools'] = p.stdout.decode('utf-8', 'replace').replace('\\r', '').split()\n"
             "    g = subprocess.run([L.git_bin(), '--exec-path'], stdout=subprocess.PIPE, timeout=60).stdout.decode().strip()\n"
             "    out['root'] = os.path.dirname(os.path.dirname(os.path.dirname(os.path.normpath(g))))\n"
             "except L.SdrExit as exc:\n"
             "    out['refused'] = exc.message\n"
             "print(json.dumps(out))\n")


def _fake_git(directory, execpath):
    os.makedirs(directory, exist_ok=True)
    with open(os.path.join(directory, "git.cmd"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("@echo %s\n" % execpath)


@case(5)
def case_kw6_gate_shell(L, c):
    d = c.dir("kw6")
    path = os.environ.get("PATH", "")
    apps = os.path.join(d, "Users", "u", "AppData", "Local", "Microsoft", "WindowsApps")
    os.makedirs(apps)
    open(os.path.join(apps, "bash.exe"), "wb").close()
    real = last_json(child(L, c, KW6_CHILD, {"PATH": apps + os.pathsep + path}).stdout)
    tools = real.get("tools", [])
    sh = real.get("shell", "")
    under_root = len(tools) == 4 and all(t.startswith("/") and not t.lower().startswith("/c/") for t in tools)
    picked = (bool(sh) and os.path.normcase(sh) == os.path.normcase(os.path.join(real.get("root", "?"), "bin", "sh.exe"))
              and os.path.basename(sh).lower() == "sh.exe")
    fake = os.path.join(d, "fakegit")
    _fake_git(fake, os.path.join(d, "fakeroot", "mingw64", "libexec", "git-core"))
    missing = last_json(child(L, c, KW6_CHILD, {"PATH": fake + os.pathsep + path}).stdout)
    local = os.path.join(d, "la")
    storeroot = os.path.join(local, "Microsoft", "WindowsApps", "fg")
    os.makedirs(os.path.join(storeroot, "bin"))
    open(os.path.join(storeroot, "bin", "sh.exe"), "wb").close()
    _fake_git(os.path.join(storeroot, "cmdbin"), os.path.join(storeroot, "mingw64", "libexec", "git-core"))
    store = last_json(child(L, c, KW6_CHILD, {"PATH": os.path.join(storeroot, "cmdbin") + os.pathsep + path, "LOCALAPPDATA": local}).stdout)
    c.note("real %s; fake %s; store %s" % (real, missing, store))
    return {"bin\\sh.exe of the Git root": picked, "bash cat grep sed under the Git root": under_root,
            "a fake Git with no bin\\sh.exe is shell-missing": "shell-missing" in missing.get("refused", "") and "shell" not in missing,
            "a root under WindowsApps is shell-missing": "shell-missing" in store.get("refused", "") and "shell" not in store,
            "never cmd.exe": "cmd.exe" not in json.dumps([real, missing, store]).lower()}


@case(6)
def case_kw7_started_marker(L, c):
    d = c.dir("kw7")
    real = L.gate_shell
    L.gate_shell = lambda: PY      # a "shell" that never runs the marker script: python reads it as code and fails
    try:
        never = L.run_capped("(exit 1)", d, None, None, 60, os.path.join(d, "log1"), marker=True)
    finally:
        L.gate_shell = real
    ran = L.run_capped("exit 1", d, None, None, 60, os.path.join(d, "log2"), marker=True)
    left = [n for n in os.listdir(d) if n.startswith(".started-")]
    return {"a shell that never ran: started False": never.get("started") is False,
            "a shell that ran: started True and the exit read as a failure": ran.get("started") is True and ran["reading"].code == 1,
            "no marker file is left": left == []}


@case(7)
def case_kw8_memory_cap(L, c):
    d = c.dir("kw8")
    s = script(d, "hog.py", "import sys\ntry:\n    b = bytearray(1024 * 1024 * 1024)\nexcept MemoryError:\n    sys.exit(1)\nsys.exit(0)\n")
    if L.find_enforcer() is None:
        c.note("find_enforcer found no Job Object memory limit on this machine")
        return False
    res = L.run_capped("%s %s" % (q(PY), q(s)), d, None, "128M", 120, os.path.join(d, "log"))
    return {"a cap hit reads infrastructure: killed": (res["reading"].code, res["reading"].reason) == (2, "infrastructure: killed") and res["rc"] == 137}


KW9_HOLDER = "tok = L.lock(sys.argv[1], 0)\nprint('held', flush=True)\ntime.sleep(600)\n"
KW9_WAITER = ("t0 = time.monotonic()\n"
              "try:\n"
              "    L.lock(sys.argv[1], 1.0)\n"
              "    print(json.dumps({'state': 'taken'}))\n"
              "except L.SdrExit as exc:\n"
              "    print(json.dumps({'state': exc.state, 'took': time.monotonic() - t0}))\n")


def _wait_line(proc, text, seconds):
    end = time.monotonic() + seconds
    got = b""
    while time.monotonic() < end:
        line = proc.stdout.readline()
        if not line:
            return False
        got += line
        if text.encode() in line:
            return True
    return False


@case(8)
def case_kw9_msvcrt_lock(L, c):
    d = c.dir("kw9")
    path = os.path.join(d, "x.lock")
    holder = child(L, c, KW9_HOLDER.replace("sys.argv[1]", repr(path)), wait=False)
    try:
        held = _wait_line(holder, "held", 60)
        waiter = last_json(child(L, c, KW9_WAITER.replace("sys.argv[1]", repr(path))).stdout)
    finally:
        holder.kill()
        holder.wait(timeout=30)
    t0 = time.monotonic()
    try:
        tok = L.lock(path, 10)
        tok.release()
        free = time.monotonic() - t0 < 5
    except L.SdrExit as exc:
        free = False
        c.note(exc.message)
    return {"the holder held it": held, "a second process gets lock-timeout within its wait": waiter.get("state") == "lock-timeout" and waiter.get("took", 99) < 30,
            "free once the holder is terminated": free}


@case(9)
def case_kw10_info_line(L, c):
    d = c.dir("kw10")
    path = os.path.join(d, "x.lock")
    tok = L.lock(path, 5)
    tok.release()
    with open(path, "rb") as fh:
        text = fh.read()
    return {"the info line was written": text.startswith(("pid %d boot " % os.getpid()).encode()) and text.endswith(b"\n") and text.count(b"\n") == 1}


@case(10)
def case_kw11_special_files(L, c):
    d = c.dir("kw11")
    good = os.path.join(d, "x.json")
    with open(good, "w", encoding="utf-8", newline="\n") as fh:
        fh.write('{"a": 1}\n')
    out = {"a regular file is read": L.read_json(good) == {"a": 1}}
    try:
        L.read_json(d)
        out["a directory is exit 2"] = False
    except L.SdrExit as exc:
        out["a directory is exit 2"] = exc.code == 2
    repo = os.path.join(d, "repo")
    os.makedirs(repo)
    if L.git(repo, "init", "-q").rc != 0:
        return False
    hist = L.gate_history_path(repo)
    os.makedirs(os.path.dirname(hist), exist_ok=True)
    with open(hist, "w", encoding="utf-8", newline="\n") as fh:
        fh.write('{"key": "k", "ran": 0}\n')
    out["history_rows reads a regular file"] = list(L.history_rows(repo)) == [{"key": "k", "ran": 0}]
    os.remove(hist)
    os.makedirs(hist)
    try:
        list(L.history_rows(repo))
        out["history_rows refuses a directory"] = False
    except L.SdrExit as exc:
        out["history_rows refuses a directory"] = exc.code == 2
    return out


KW12_HOLDER = "fh = open(sys.argv[1], 'rb')\nprint('open', flush=True)\ntime.sleep(float(sys.argv[2]))\nfh.close()\n"


@case(11)
def case_kw12_replace_retry(L, c):
    d = c.dir("kw12")
    path = os.path.join(d, "t.json")
    with open(path, "wb") as fh:
        fh.write(b"old\n")
    out = {}
    h = child(L, c, KW12_HOLDER.replace("sys.argv[1]", repr(path)).replace("sys.argv[2]", "1.0"), wait=False)
    try:
        _wait_line(h, "open", 60)
        try:
            L.write_atomic(path, b"new\n")
            with open(path, "rb") as fh:
                out["replaced once the holder closed it"] = fh.read() == b"new\n"
        except L.SdrExit as exc:
            out["replaced once the holder closed it"] = False
            c.note(exc.message)
    finally:
        h.wait(timeout=60)
    h = child(L, c, KW12_HOLDER.replace("sys.argv[1]", repr(path)).replace("sys.argv[2]", "8.0"), wait=False)
    try:
        _wait_line(h, "open", 60)
        try:
            L.write_atomic(path, b"newer\n")
            out["held past the retry: exit 2"] = False
        except L.SdrExit as exc:
            out["held past the retry: exit 2"] = exc.code == 2
    finally:
        h.kill()
        h.wait(timeout=60)
    with open(path, "rb") as fh:
        out["the old file is intact"] = fh.read() == b"new\n"
    out["no temporary is left"] = [n for n in os.listdir(d) if n.startswith(".tmp-")] == []
    return out


@case(12)
def case_kw13_open_no_link(L, c):
    """The junction half needs no privilege and always runs. The symbolic-link half needs the symlink privilege (or Developer Mode): where
    os.symlink is refused it says `NOT RUN on native Windows (symlink privilege): <this name>: the symbolic-link half` through
    sdrlib.posix_only, and the case's own verdict is the junction half's (executed = defined holds)."""
    d = c.dir("kw13")
    target = os.path.join(d, "target")
    os.makedirs(target)
    j = L.junction(os.path.join(d, "j"), target)
    out = {"is_link reports the junction": L.is_link(j)}
    try:
        fd = L.open_no_link(j, os.O_RDONLY)
        os.close(fd)
        out["open_no_link refuses the junction"] = False
    except OSError as exc:
        out["open_no_link refuses the junction"] = exc.errno == errno.ELOOP
    try:
        L.lock(j, 0)
        out["lock refuses the junction"] = False
    except L.SdrExit as exc:
        out["lock refuses the junction"] = exc.state == "lock-unavailable"
    except OSError as exc:
        out["lock refuses the junction"] = False
        c.note("lock on the junction: %s" % exc)
    os.rmdir(j)
    real = os.path.join(d, "real.txt")
    with open(real, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("x\n")
    link = os.path.join(d, "ln.txt")
    try:
        os.symlink(real, link)
    except OSError:
        L.posix_only("symlink privilege", SYMLINK_HALF)
        return out
    try:
        fd = L.open_no_link(link, os.O_RDONLY)
        os.close(fd)
        half = False
    except OSError as exc:
        half = exc.errno == errno.ELOOP
    c.say(SYMLINK_HALF, half)
    out["the symbolic-link half"] = half
    return out


@case(13)
def case_kw14_no_hook(L, c):
    """A pre-commit and a post-checkout hook that write a sentinel: a commit and a checkout through sdrlib.git (hooks off, core.hooksPath=nul)
    run neither, and the same commit with hooks=True runs pre-commit (so the hook itself works). The plant `hooksPath /dev/null kept` is
    killable only if git.exe runs a hook from a `<drive>:\\dev\\null` folder, which this case does not create (it writes nothing outside its
    run folder): the first Windows run (WL-2) decides whether that plant stays, and a fix commit drops it, said here, if it survives."""
    d = c.dir("kw14")
    repo = os.path.join(d, "repo")
    os.makedirs(repo)
    sentinel = os.path.join(d, "sentinel")
    ident = ("-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false")
    if L.git(repo, "init", "-q").rc != 0:
        return False
    hooks = os.path.join(repo, ".git", "hooks")
    os.makedirs(hooks, exist_ok=True)
    for h in ("pre-commit", "post-checkout"):
        with open(os.path.join(hooks, h), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("#!/bin/sh\necho %s >> '%s'\n" % (h, sentinel.replace("\\", "/")))
    first = L.git(repo, *ident, "commit", "-q", "--allow-empty", "-m", "one")
    co = L.git(repo, "checkout", "-q", "-b", "two")
    none_ran = first.rc == 0 and co.rc == 0 and not os.path.exists(sentinel)
    control = L.git(repo, *ident, "commit", "-q", "--allow-empty", "-m", "three", hooks=True)
    ran = control.rc == 0 and os.path.exists(sentinel)
    return {"a read through sdrlib.git runs no hook": none_ran, "the hook runs when hooks are on (the case can see one)": ran}


@case(14)
def case_kw15_cp1252_pipe(L, c):
    r = child(L, c, "print('kw15: done \\u2713 \\u2139', flush=True)\nsys.exit(3)\n")
    return {"exit as the script decided": r.returncode == 3, "the non-ASCII line written in UTF-8": "kw15: done \u2713 \u2139" in r.stdout.decode("utf-8", "replace")}


@case(15)
def case_kw16_exit_codes(L, c):
    d = c.dir("kw16")
    s = script(d, "exit.py", "import ctypes, sys\nctypes.windll.kernel32.ExitProcess(int(sys.argv[1], 0))\n")
    rows = {}
    for code in ("0xC0000005", "0xC000013A", "0xC0000017", "0xC000001D"):
        res = L.run_capped("%s %s %s" % (q(PY), q(s), code), d, None, None, 60, os.path.join(d, "log-" + code))
        rows["%s reads infrastructure: killed (rc %s)" % (code, res["rc"])] = (res["reading"].code, res["reading"].reason) == (2, "infrastructure: killed")
    res = L.run_capped("%s %s 0xC00000FD" % (q(PY), q(s)), d, None, None, 60, os.path.join(d, "log-fd"))
    rows["0xC00000FD reads exit 127, an ordinary failure"] = res["rc"] == 127 and (res["reading"].code, res["reading"].reason) == (1, "exit 127")
    res = L.run_capped("exit 1", d, None, None, 60, os.path.join(d, "log-1"))
    rows["exit 1 reads a failure"] = (res["reading"].code, res["rc"]) == (1, 1)
    res = L.run_capped("kill -9 $$", d, None, None, 60, os.path.join(d, "log-k"))
    rows["kill -9 $$ reads infrastructure: killed (rc %s)" % res["rc"]] = res["reading"].code == 2
    rows["137 reads killed"] = (L.read_rc(137, "command").code, L.read_rc(137, "command").reason) == (2, "infrastructure: killed")
    rows["0xC0000005 with no shell reads infrastructure"] = L.read_rc(0xC0000005, "command").code == 2
    return rows


KW17_CHILD = ("r = {}\n"
              "try:\n"
              "    with L.signals_held():\n"
              "        signal.raise_signal(signal.SIGINT)\n"
              "        r['inside'] = 'held'\n"
              "    r['after'] = 'not delivered'\n"
              "except KeyboardInterrupt:\n"
              "    r['after'] = 'delivered'\n"
              "t = threading.Thread(target=time.sleep, args=(3,))\n"
              "t.start()\n"
              "try:\n"
              "    with L.signals_held():\n"
              "        r['thread'] = 'held anyway'\n"
              "except L.SdrExit as exc:\n"
              "    r['thread'] = '%s %s' % (exc.code, exc.state)\n"
              "t.join()\n"
              "print(json.dumps(r))\n")


@case(16)
def case_kw17_signals_held(L, c):
    got = last_json(child(L, c, KW17_CHILD).stdout)
    return {"held in the block": got.get("inside") == "held", "delivered after": got.get("after") == "delivered", "another thread: exit 2 doubtful": got.get("thread") == "2 doubtful"}


@case(17)
def case_kw18_no_lock_handover(L, c):
    d = c.dir("kw18")
    path = os.path.join(d, "x.lock")
    s = script(d, "x.py", "print('x: ok')\n")
    tok = L.lock(path, 5)
    out = {}
    try:
        L.run(s, lock=tok, name="x")
        out["run(lock=token) is exit 2"] = False
    except L.SdrExit as exc:
        out["run(lock=token) is exit 2"] = exc.code == 2
    finally:
        tok.release()
    os.environ[L.LOCK_ENV] = "3"
    try:
        L.inherited(path)
        out["SDR_LOCK_FD set is exit 2"] = False
    except L.SdrExit as exc:
        out["SDR_LOCK_FD set is exit 2"] = exc.code == 2 and exc.state == "lock-forged"
    finally:
        os.environ.pop(L.LOCK_ENV, None)
    return out


KW19_HOLDER = "tok = L.lock(sys.argv[1], 0, info=False)\nprint('held', flush=True)\ntime.sleep(2.0)\ntok.release()\n"


@case(18)
def case_kw19_append_outside_a_repository(L, c):
    d = c.dir("kw19")
    path = os.path.join(d, "rows.jsonl")
    L.append(path, '{"n": 0}')
    holder = child(L, c, KW19_HOLDER.replace("sys.argv[1]", repr(path + ".lock")), wait=False)
    try:
        held = _wait_line(holder, "held", 60)
        t0 = time.monotonic()
        L.append(path, '{"n": 1}')
        waited = time.monotonic() - t0
    finally:
        holder.wait(timeout=60)
    with open(path, "rb") as fh:
        text = fh.read()
    return {"<path>.lock is the lock": os.path.isfile(path + ".lock"), "the lines are written": text == b'{"n": 0}\n{"n": 1}\n',
            "the second append waited for the holder": held and waited >= 1.0}


@case(19)
def case_kw20_first_word(L, c):
    d = c.dir("kw20")
    sh = L.gate_shell()
    git_root = os.path.dirname(os.path.dirname(sh))
    shims = os.path.join(d, "shims")
    os.makedirs(shims)
    with open(os.path.join(shims, "python3"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("#!/bin/sh\nexit 1\n")
    stub = os.path.join(d, "stub")
    os.makedirs(stub)
    false_exe = os.path.join(git_root, "usr", "bin", "false.exe")
    shutil.copyfile(false_exe, os.path.join(stub, "python3.exe"))
    apps = os.path.join(d, "Microsoft", "WindowsApps")
    os.makedirs(apps)
    open(os.path.join(apps, "bash.exe"), "wb").close()
    runner = script(d, "runner.py", "import sys\nsys.exit(0)\n")
    base = dict(os.environ)
    path = base.get("PATH", "")

    def gate(cmd, extra=None, tag="g"):
        log = os.path.join(d, "log-%s-%d" % (tag, len(os.listdir(d))))
        env = dict(base, **(extra or {}))
        try:
            res = L.run_capped(cmd, d, env, None, 120, log)
            return "green" if res["rc"] == 0 else "rc %s" % res["rc"], os.path.exists(log)
        except L.SdrExit as exc:
            return exc.message.split(":", 1)[0], os.path.exists(log)
    rows = {
        "nosuchtool --x": (gate("nosuchtool-sdr-kw20 --x"), "gate-command-missing"),
        "a python3 shim that exits 1": (gate("python3 -c pass", {"PATH": shims + os.pathsep + path}), "gate-interpreter-broken"),
        "FOO=1 true": (gate("FOO=1 true"), "green"),
        '"$X" -c "import sys"': (gate('"$X" -c "import sys"', {"X": PY.replace("\\", "/")}), "green"),
        "(true)": (gate("(true)"), "green"),
        "cd . && true": (gate("cd . && true"), "green"),
        "powershell -NoProfile -Command exit 0": (gate("powershell -NoProfile -Command exit 0"), "green"),
        "cmd /c exit 0": (gate("cmd /c exit 0"), "green"),
        "bash -c true with a WindowsApps-style bash.exe first on PATH": (gate("bash -c true", {"PATH": apps + os.pathsep + path}), "green"),
        '"$PYX" "$RUNNER" gate': (gate('"$PYX" "$RUNNER" gate', {"PYX": PY.replace("\\", "/"), "RUNNER": runner.replace("\\", "/")}), "green"),
        'python3.exe -c "import sys" with a broken stub first': (gate('python3.exe -c "import sys"', {"PATH": stub + os.pathsep + path}), "gate-interpreter-broken"),
        "a backslash path to python": (gate('%s -c "import sys"' % PY), "gate-command-missing"),
        'py -3 -c "import sys"': (gate('py -3 -c "import sys"'), "green"),
        "wsl -e true": (gate("wsl -e true"), "gate-runs-in-wsl"),
    }
    out = {}
    for name, ((said, logged), want) in rows.items():
        refusal = want != "green"
        out["%s: %s" % (name, want)] = said == want and (not refusal or not logged)
        if said != want:
            c.note("%s: %s" % (name, said))
    return out


@case(20)
def case_kw21_win_name_problem(L, c):
    d = c.dir("kw21")
    forbidden = ("a:b.md", 'q"x.md', "t\tab.md", "dot.", "sp ", "nul.md", "nul.tar.gz", "COM1", "CONIN$", "x/\udcff.md", b"x/\xff.md")
    accepted = ("docs/sub/x.md", "a.b/c.md", "null.md", "a\u2028b.md")
    return {"each forbidden form is named": all(L.win_name_problem(r) for r in forbidden),
            "the accepted names pass": all(L.win_name_problem(r) is None for r in accepted),
            "_worktree_mode answers b'?' for such a name": L._worktree_mode(d, "x:y.md") == b"?" and L._worktree_mode(d, 'q"x.md') == b"?",
            "_plain_path refuses such a name (counted as code)": L._plain_path("x:y.md") is None}


@case(21)
def case_kw22_exact_name(L, c):
    d = c.dir("kw22")
    with open(os.path.join(d, "Spec.md"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("x\n")
    asked = os.path.join(d, "spec.md")
    return {"Spec.md asked as spec.md": os.path.lexists(asked) and L.exact_name(asked) is False,
            "the exact name": L.exact_name(os.path.join(d, "Spec.md")) is True, "a missing file": L.exact_name(os.path.join(d, "none.md")) is False}


@case(22)
def case_kw23_rel_shown(L, c):
    d = c.dir("kw23")
    return L.rel_shown(os.path.join(d, "docs", "ROADMAP.md"), d) == "docs/ROADMAP.md"


@case(23)
def case_kw24_names_matching(L, c):
    d = c.dir("kw24")
    for n in ("roadmap-history.md", "ROADMAP-app.md", ".ROADMAP-hidden.md"):
        with open(os.path.join(d, n), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("x\n")
    names = lambda pat: sorted(os.path.basename(p) for p in L.names_matching(d, pat))
    return {"ROADMAP-*.md": names("ROADMAP-*.md") == ["ROADMAP-app.md"], "hidden only for a dot pattern": names(".ROADMAP-*") == [".ROADMAP-hidden.md"]}


@case(24)
def case_kw25_posix_only(L, c):
    F = load_sdrlib(os.path.dirname(L.__file__))   # a fresh instance: its NOT_RUN is not the run's
    out = io.StringIO()
    body_ran = []
    with contextlib.redirect_stdout(out):
        if not F.posix_only("fifo", "kw25 case"):
            body_ran.append(True)
        first = (out.getvalue(), list(F.NOT_RUN))
        again = F.posix_only("fifo", "kw25 case")
        second = out.getvalue()
        k1 = F.not_run_suffix()
        F.posix_only("pty", "kw25 other")
        k2 = F.not_run_suffix()
        w = F.windows_only("junction", "kw25 twin")
    G = load_sdrlib(os.path.dirname(L.__file__))
    k0 = G.not_run_suffix()
    return {"the one-format line, the pair appended, the body not run": first == ("NOT RUN on native Windows (fifo): kw25 case\n", [("fifo", "kw25 case")]) and not body_ran,
            "a second call prints and appends nothing": again is True and second == first[0] and k1 == ", 1 not run on native Windows",
            "K = 0 and K = 2": k0 == ", 0 not run on native Windows" and k2 == ", 2 not run on native Windows",
            "windows_only is False and silent": w is False and out.getvalue().count("\n") == 2 and len(F.NOT_RUN) == 2}


@case(25)
def case_kw26_junction_and_fake_program(L, c):
    d = c.dir("kw26")
    target = os.path.join(d, "t")
    os.makedirs(target)
    out = {"junction is a link": L.is_link(L.junction(os.path.join(d, "j"), target))}
    os.rmdir(os.path.join(d, "j"))
    fk, mark = os.path.join(d, "fk"), os.path.join(d, "mark")
    os.makedirs(fk)
    saved = os.environ.get("PATH", "")
    os.environ["PATH"] = fk + os.pathsep + saved
    try:
        found = L.fake_program(fk, "sdrfakekw26", mark)
        subprocess.run(L.shell_argv("sdrfakekw26"), stdin=subprocess.DEVNULL, timeout=60)
        os.system("sdrfakekw26")
        subprocess.run([shutil.which("sdrfakekw26")], stdin=subprocess.DEVNULL, timeout=60)
        with open(mark, encoding="utf-8", errors="replace") as fh:
            out["reached three ways"] = fh.read().split().count("ran") == 3 and bool(found)
    finally:
        os.environ["PATH"] = saved
    far = os.path.join(d, "far")
    os.makedirs(far)
    try:
        L.fake_program(far, "sdrfakekw26far", os.path.join(d, "mark2"))
        out["a fake not on PATH fails loud"] = False
    except L.SdrExit as exc:
        out["a fake not on PATH fails loud"] = exc.code == 2
    return out


@case(26)
def case_kw27_commit_paths(L, c):
    d = c.dir("kw27")
    repo = os.path.join(d, "repo")
    os.makedirs(repo)
    if L.git(repo, "init", "-q").rc != 0:
        return False
    files = {'a"b.txt': b"1", "t\tab.txt": b"2", "c:olon.txt": b"3", "dot.": b"4"}
    calls, real = [], L.git

    def spy(root, *args, **kw):
        calls.append(args)
        return real(root, *args, **kw)
    os.environ.update({"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})
    L.git = spy
    try:
        sha = L.commit_paths(repo, files, "refs/heads/main", "kw27")
    finally:
        L.git = real
    listed = real(repo, "-c", "core.protectNTFS=false", "diff", "--name-only", "-z", "4b825dc642cb6eb9a060e54bf8d69288fbee4904", sha).out
    return {"every git call carries -c core.protectNTFS=false": bool(calls) and all(a[:2] == ("-c", "core.protectNTFS=false") for a in calls),
            "the working tree is untouched": sorted(os.listdir(repo)) == [".git"],
            "git diff lists them byte for byte": listed.split(b"\0")[:-1] == sorted(k.encode("utf-8") for k in files)}


@case(27)
def case_kw28_lock_released_on_raise(L, c):
    d = c.dir("kw28")
    path = os.path.join(d, "x.lock")
    key = (os.path.realpath(path), threading.get_ident())

    def boom():
        raise RuntimeError("KW-28: the info line failed")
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
        tok.release()
        free = True
    except L.SdrExit as exc:
        free = False
        c.note(exc.message)
    return {"the exception reaches the caller": reached, "no token is left": no_token, "a second lock(path, 0) takes it at once": free}


# ---------------------------------------------------------------------------
# The replay (native Windows) and the static selftest (every system)
# ---------------------------------------------------------------------------


def run_case(fn, L, ctx):
    """(verdict True/False, or None for a crash; detail)."""
    try:
        got = fn(L, ctx)
    except Exception as exc:  # noqa: a crash is reported, never counted as a pass or a kill
        if type(exc).__name__ in ("SdrExit", "Refusal", "Cannot"):
            return False, "%s: %s" % (type(exc).__name__, getattr(exc, "message", exc))
        return None, "%s: %s" % (type(exc).__name__, exc)
    if isinstance(got, dict):
        bad = [k for k, v in got.items() if not v]
        return not bad, "failed: %s" % "; ".join(bad) if bad else ""
    return bool(got), ""


def planted_dir(root, edits, n):
    """A directory holding a private copy of scripts/sdrlib.py with `edits` applied (each old text must occur exactly once)."""
    d = os.path.join(root, "plant-%d" % n)
    os.makedirs(d)
    with open(os.path.join(HERE, "sdrlib.py"), encoding="utf-8") as fh:
        text = fh.read()
    for old, new in edits:
        if text.count(old) != 1:
            raise RuntimeError("plant anchor occurs %d times: %r" % (text.count(old), old[:60]))
        text = text.replace(old, new)
    with open(os.path.join(d, "sdrlib.py"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return d


def _remove_tree(root):
    """Remove the run's root: junctions first (os.rmdir removes the junction, never its target), then the rest."""
    for base, dirs, _files in os.walk(root, topdown=True):
        for n in list(dirs):
            p = os.path.join(base, n)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if getattr(st, "st_file_attributes", 0) & 0x400:
                try:
                    os.rmdir(p)
                except OSError:
                    pass
                dirs.remove(n)
    shutil.rmtree(root, ignore_errors=True)


def replay():
    if os.name != "nt":
        print("%s: native Windows only: nothing ran" % NAME)
        return 2
    try:
        sdrlib = load_sdrlib(HERE)
    except Exception as exc:  # noqa: a library that does not load is "could not run"
        print("%s: cannot import sdrlib: %s" % (NAME, exc))
        return 2
    root = tempfile.mkdtemp(prefix="check-windows-")
    executed, failures, killed, survivors = 0, [], 0, []
    try:
        with sdrlib.git_isolation(root):
            for name, fn in CASES:
                ctx = Ctx(root)
                t0 = time.monotonic()
                ok, detail = run_case(fn, sdrlib, ctx)
                print("  %s %s" % ("ok  " if ok else "FAIL", name), flush=True)
                if ok is not None:
                    executed += 1
                if not ok:
                    failures.append(name)
                    for line in ([detail] if detail else []) + ctx.detail:
                        print("       %s" % line[:400], flush=True)
                print("       (%.1fs)" % (time.monotonic() - t0), flush=True)
            for n, (title, edits, killer) in enumerate(PLANTS):
                fn = dict(CASES)[killer]
                try:
                    lib = load_sdrlib(planted_dir(root, edits, n))
                    ctx = Ctx(root, quiet=True)
                    with contextlib.redirect_stdout(io.StringIO()):
                        ok, detail = run_case(fn, lib, ctx)
                except Exception as exc:  # noqa: a plant that cannot be applied or loaded is a survivor, said
                    ok, detail = None, "%s: %s" % (type(exc).__name__, exc)
                if ok is False:
                    killed += 1
                    print("  planted %s: killed by `%s`" % (title, killer[:80]), flush=True)
                else:
                    survivors.append(title)
                    print("  planted %s: SURVIVED (%s) %s" % (title, "crashed" if ok is None else "the case held", detail[:300]), flush=True)
    finally:
        _remove_tree(root)
    print()
    for f in failures:
        print("FAILED: %s" % f[:200])
    for s in survivors:
        print("FAILED: plant survived: %s" % s)
    print("%s: cases defined %d, executed %d, mutants killed %d of %d%s" % (NAME, len(CASES), executed, killed, len(PLANTS), sdrlib.not_run_suffix()))
    return 1 if failures or survivors or executed != len(CASES) else 0


def static_problems(lib_text, kw, case_names, plants, table_names):
    """[problem] of the static rules, and the number of anchors found once."""
    out, anchors = [], 0
    for title, edits, killer in plants:
        for old, _new in edits:
            n = lib_text.count(old)
            anchors += 1 if n == 1 else 0
            if n != 1:
                out.append("the anchor of plant %r occurs %d times in scripts/sdrlib.py" % (title, n))
        if killer not in case_names:
            out.append("plant %r names no case" % title)
    if len(set(case_names)) != len(case_names) or list(case_names) != list(kw):
        out.append("the case names are not unique or do not equal the KW list")
    if set(table_names) != set(kw):
        out.append("the case names differ from %s's required names: %s" % (TABLE_KEY, sorted(set(table_names) ^ set(kw))))
    return out, anchors


def selftest():
    failed = []

    def expect(name, ok):
        print("  %s %s" % ("ok  " if ok else "FAIL", name))
        if not ok:
            failed.append(name)
    with open(os.path.join(HERE, "sdrlib.py"), encoding="utf-8") as fh:
        lib = fh.read()
    try:
        with open(TABLE, encoding="utf-8") as fh:
            table_names = json.load(fh)[TABLE_KEY]["cases"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print("  FAIL %s cannot be read: %s" % (TABLE, exc))
        print("%s: selftest failed: the Windows table cannot be read" % NAME)
        return 1
    names = [n for n, _f in CASES]
    problems, anchors = static_problems(lib, KW, names, PLANTS, table_names)
    expect("every plant anchor occurs exactly once in scripts/sdrlib.py (%d anchors)" % anchors, not [p for p in problems if "anchor" in p])
    expect("every plant names an existing case", not [p for p in problems if "names no case" in p])
    expect("the case names are unique and equal the KW list (%d)" % len(KW), not [p for p in problems if "KW list" in p])
    expect("the case names equal %s's required names in required-cases-windows.json" % TABLE_KEY, not [p for p in problems if "required names" in p])
    first_old = PLANTS[0][1][0][0]
    own = (("an anchor made to occur twice", (lib + "\n" + first_old, KW, names, PLANTS, table_names), "anchor"),
           ("a case renamed", (lib, KW, [names[0] + " (renamed)"] + names[1:], PLANTS, table_names), "KW list"),
           ("a table name missing", (lib, KW, names, PLANTS, table_names[1:]), "required names"))
    for title, args, word in own:
        got, _n = static_problems(*args)
        ok = any(word in p for p in got)
        print("  planted %s: %s" % (title, "killed" if ok else "SURVIVED"))
        if not ok:
            failed.append("planted " + title)
    for p in problems:
        print("       %s" % p)
    if failed:
        print("%s: selftest failed: %d of the static checks" % (NAME, len(failed)))
        return 1
    print("%s: selftest %d anchors found once, %d cases named (the cases run only on native Windows)" % (NAME, anchors, len(names)))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog=NAME, description="the kernel's native Windows replay (cases and planted defects of scripts/sdrlib.py)")
    ap.add_argument("--selftest", action="store_true", help="the static check (every system): anchors, case names, the Windows table")
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)
    if args.selftest:
        return selftest()
    return replay()


if __name__ == "__main__":
    sys.exit(main())
