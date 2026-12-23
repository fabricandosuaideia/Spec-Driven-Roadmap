#!/usr/bin/env python3
"""The part of the kernel library that lane H uses, as a test. Fixture of lane H; not a shipped script.

    python3 scripts/fixtures/hardware/kernel-contract.py [--kernel-dir DIR] [--scripts-dir DIR]

DIR (default: scripts/ next to this file's grandparent) goes first on sys.path and `sdrlib` is imported from it. When that file is a stub (not
the real library of --scripts-dir) it is also the stub the behaviour block compares with the real library; otherwise the stub shipped under
--scripts-dir is. The names and
semantics are INTERFACES-K-G.md sections 2-4 and 3.1. Output: one `  ok   <case>`, `  FAIL <case>` or `  not executed <case>` line
per case, then `kernel-contract: <N> failed, <M> not executed`. Exit 0 when both are 0, 1 when a case failed, 2 when only a case could
not run (a memory-cap case on a machine with no enforcer is never a pass).
"""
import argparse
import ast
import contextlib
import errno
import fcntl
import importlib
import importlib.util
import io
import multiprocessing
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

# sdrlib, loaded by path (this script is not one of its importers): the git isolation, and nothing else.
import importlib.util as _ilu
sys.dont_write_bytecode = True  # the library is loaded for its helper; no .pyc beside it
_sdrlib_spec = _ilu.spec_from_file_location("sdrlib", os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "sdrlib.py"))
try:
    sdrlib = _ilu.module_from_spec(_sdrlib_spec)
    _sdrlib_spec.loader.exec_module(sdrlib)
except Exception as _exc:  # a missing or broken library is "could not run" (exit 2), never a traceback with the exit 1 that elsewhere means a finding
    sys.stderr.write("cannot import sdrlib: %s\n" % _exc)
    sys.exit(2)

RESULTS = []


def case(name, ok, detail=""):
    RESULTS.append((name, "ok" if ok else "FAIL"))
    print("  %s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "  [%s]" % detail))


def not_executed(name, why):
    RESULTS.append((name, "skip"))
    print("  not executed %s  [%s]" % (name, why))


def raises(exc, fn, *a, **kw):
    try:
        fn(*a, **kw)
    except exc as e:
        return e
    except (Exception, SystemExit):  # a different exception (a sys.exit too) is not the one the contract names
        return None
    return None


def exit2(m, fn, *a, says=None, **kw):
    """The exception `fn` raised when it is the kernel's exit 2: an SdrExit (the base class: the real library raises it, not always the `Cannot`
    subclass) whose code is EXIT_CANNOT, never a Refusal, and whose message contains `says`. None when it raised anything else or nothing."""
    e = raises(m.SdrExit, fn, *a, **kw)
    if e is None or e.code != m.EXIT_CANNOT or isinstance(e, m.Refusal) or (says is not None and says not in str(e)):
        return None
    return e


def alive(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return False


HARDWARE_SCRIPTS = ("hardware-probe.py", "bench-workers.py", "bench-gate.py", "gate-facts.py")   # the scripts lane H's ids run against the stub


def used_names(path):
    """The names a script takes from sdrlib: `sdrlib.<name>`, `getattr(sdrlib, "<name>")` and `from sdrlib import <name>`."""
    tree = ast.parse(open(path, encoding="utf-8").read(), path)
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "sdrlib":
            names.add(node.attr)
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "getattr" and len(node.args) >= 2
              and isinstance(node.args[0], ast.Name) and node.args[0].id == "sdrlib" and isinstance(node.args[1], ast.Constant)
              and isinstance(node.args[1].value, str)):
            names.add(node.args[1].value)
        elif isinstance(node, ast.ImportFrom) and node.module == "sdrlib":
            names.update(a.name for a in node.names)
    return names


def used_names_case(m, scripts_dir):
    """The drift guard: every name a hardware script takes from sdrlib exists on THIS library (the stub, or the real kernel). A script that
    cannot be read or parsed is a failure, never a skip."""
    missing, unread, total = [], [], 0
    for name in HARDWARE_SCRIPTS:
        try:
            used = used_names(os.path.join(scripts_dir, name))
        except (OSError, SyntaxError, ValueError) as exc:
            unread.append("%s (%s)" % (name, type(exc).__name__))
            continue
        total += len(used)
        missing += ["%s: sdrlib.%s" % (name, n) for n in sorted(used) if not hasattr(m, n)]
    case("every sdrlib name the hardware scripts use exists in this library", not missing and not unread and total > 0,
         "missing: %s; unreadable: %s; names found: %d" % (", ".join(missing), ", ".join(unread), total))


ISOLATION_NAMES = ("project_env", "_redirects_git", "scrub_git_environ", "git_isolation", "git_refusal_note", "repository_refusal")


def _isolation_forms(src, drop_name):
    """{name: normalised ast dump} of the isolation helpers in `src` (docstrings out, the tuple of variable names renamed `GIT_SCRUB`), and the tuple's values."""
    tree = ast.parse(src)
    forms, values = {}, None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == drop_name for t in node.targets):
            values = sorted(ast.literal_eval(node.value))
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in ISOLATION_NAMES:
            for n in ast.walk(node):
                if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.body and isinstance(n.body[0], ast.Expr) and isinstance(getattr(n.body[0], "value", None), ast.Constant) \
                        and isinstance(n.body[0].value.value, str):
                    n.body = n.body[1:] or [ast.Pass()]
                if isinstance(n, ast.Name) and n.id == drop_name:
                    n.id = "GIT_SCRUB"
            forms[node.name] = ast.dump(node)
    return forms, values


def _note_text(src):
    """The text of DUBIOUS_NOTE (the sentence the scripts print), or None."""
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "DUBIOUS_NOTE" for t in node.targets):
            try:
                return ast.literal_eval(node.value)
            except ValueError:
                return None
    return None


def isolation_drift(real_src, stub_src):
    """[what differs] between the real library's isolation helpers and the stub's copies: the definitions, the variables they scrub and the note's text."""
    real, real_values = _isolation_forms(real_src, "GIT_SCRUB")
    stub, stub_values = _isolation_forms(stub_src, "_GIT_ENV_DROP")
    out = [n for n in ISOLATION_NAMES if real.get(n) is None or real.get(n) != stub.get(n)]
    out += ["the variables scrubbed"] if real_values is None or real_values != stub_values else []
    return out + (["DUBIOUS_NOTE"] if _note_text(real_src) is None or _note_text(real_src) != _note_text(stub_src) else [])


def stub_drift_case(scripts_dir, stub_path=None):
    """The stub's copies of the isolation helpers are the real library's, and the check can fail (a copy without the ceiling is seen)."""
    real_path = os.path.join(scripts_dir, "sdrlib.py")
    stub_path = stub_path or os.path.join(scripts_dir, "fixtures", "hardware", "kernel-stub", "sdrlib.py")
    try:
        real, stub = open(real_path, encoding="utf-8").read(), open(stub_path, encoding="utf-8").read()
        drift = isolation_drift(real, stub)
        planted = isolation_drift(real, stub.replace('        os.environ["GIT_CEILING_DIRECTORIES"] = self.ceiling\n', "", 1))
        planted_note = isolation_drift(real, stub.replace("ignored by design", "ignored by accident", 1))
    except (OSError, SyntaxError, ValueError) as exc:
        case("the stub's isolation helpers are the real library's", False, "%s: %s" % (type(exc).__name__, exc))
        return
    case("the stub's isolation helpers are the real library's (scrub_git_environ, git_isolation, the variables)", not drift, "differ: %s" % ", ".join(drift))
    case("the drift check sees a stub whose git_isolation sets no ceiling", planted == ["git_isolation"], str(planted))
    case("the drift check sees a stub whose DUBIOUS_NOTE says something else", planted_note == ["DUBIOUS_NOTE"], str(planted_note))


# ---------------------------------------------------------------------------------------------------------------------------------------------
# The behaviour of the stub, compared with the real library's. Every probe runs against BOTH libraries and the answers must be identical:
# a drift in either is a failed case. A name counts as covered only when a probe reached it through the recording proxy.
# ---------------------------------------------------------------------------------------------------------------------------------------------


def load_by_path(path, modname):
    spec = importlib.util.spec_from_file_location(modname, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Rec(object):
    """A library seen through a proxy that records every name a probe takes from it (the coverage proof) and forwards assignments (a probe may patch)."""

    def __init__(self, mod, names):
        object.__setattr__(self, "_mod", mod)
        object.__setattr__(self, "names", names)

    def __getattr__(self, name):
        self.names.add(name)
        return getattr(self._mod, name)

    def __setattr__(self, name, value):
        setattr(self._mod, name, value)


def _plain(v, base):
    """A comparable text of a probe's answer: paths under `base` are named <T>, a Reading is its two fields."""
    if hasattr(v, "code") and hasattr(v, "reason") and not isinstance(v, BaseException):
        v = ("Reading", v.code, v.reason)
    return repr(v).replace(base, "<T>").replace(os.path.realpath(base), "<T>")


def _fake_open(content):
    def fake(path, *a, **kw):
        if path == "/proc/loadavg":
            if isinstance(content, BaseException):
                raise content
            return io.StringIO(content)
        return open(path, *a, **kw)
    return fake


def _fake_open_file(target, content):
    def fake(path, *a, **kw):
        if path == target:
            if isinstance(content, BaseException):
                raise content
            return io.StringIO(content)
        return open(path, *a, **kw)
    return fake


def _capture(fn, *a, **kw):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rv = fn(*a, **kw)
        except BaseException as exc:  # SystemExit and KeyboardInterrupt too: the answer is what was raised
            rv = ("raised", type(exc).__name__, getattr(exc, "code", None), getattr(exc, "state", None), str(exc))
    return rv, out.getvalue(), err.getvalue()


def probe_answers(mod, names, base, quick=False):
    """{probe: text} for one library. Nothing here is timed or machine-dependent: a duration and a load are checked by type."""
    os.makedirs(base)
    P = Rec(mod, names)
    A = {}

    A["constants"] = _plain((P.EXIT_OK, P.EXIT_REFUSED, P.EXIT_CANNOT, P.EXIT_SIGINT), base)
    A["is_infrastructure_rc"] = _plain([P.is_infrastructure_rc(rc) for rc in list(range(-70, 300)) + [True, False, None, "9", 1.5, 10 ** 6]], base)
    codes = (0, 1, 2, 3, 124, 125, 127, 128, 129, 130, 137, 143, 191, 192, 193, -1, -9, -15, 256)
    A["read_rc"] = _plain([(rc, kind, sok, ka, P.read_rc(rc, kind, sok, ka)) for rc in codes for kind in ("command", "script") for sok in (None, True, False)
                           for ka in ("infrastructure", "red")], base)
    A["read_rc defaults"] = _plain([P.read_rc(rc) for rc in codes], base)
    A["Reading"] = _plain((P.Reading(5, "why"), P.Reading(7).code), base)
    ex = (P.SdrExit(3, "m", "st"), P.SdrExit(4, "m"), P.Refusal("r", "s2"), P.Refusal("r"), P.Cannot("c"))
    A["exceptions"] = _plain([(e.code, e.message, e.state, str(e), isinstance(e, P.SdrExit), isinstance(e, P.Refusal), isinstance(e, P.Cannot)) for e in ex], base)

    def boom():
        raise KeyError("x")

    def interrupt():
        raise KeyboardInterrupt
    for label, fn in (("none", lambda: None), ("five", lambda: 5), ("refusal", lambda: (_ for _ in ()).throw(P.Refusal("nope"))),
                      ("refusal-state", lambda: (_ for _ in ()).throw(P.Refusal("nope", "st"))), ("cannot", lambda: (_ for _ in ()).throw(P.Cannot("cant"))),
                      ("exit7", lambda: (_ for _ in ()).throw(P.SdrExit(7, "seven"))), ("interrupt", interrupt)):
        rv, out, err = _capture(P.guard, "g-tool", fn)
        A["guard " + label] = _plain((rv, out, err if label != "interrupt" else ""), base)
    rv, out, err = _capture(P.guard, "g-tool", boom)
    A["guard crash"] = _plain((rv, out), base)
    rv, out, err = _capture(P.summary, "s-tool", "text")
    A["summary"] = _plain((rv, out), base)
    A["mono"] = _plain((isinstance(P.mono(), float), P.mono() >= 0), base)

    saved = os.environ.get("SDR_TODAY")
    try:
        for v in ("2031-02-03", "tomorrow", "2031-2-3", "2031-02-03\n", "203-02-03", " 2031-02-03", "20311-02-03"):
            os.environ["SDR_TODAY"] = v
            rv, out, err = _capture(P.today)
            A["today " + repr(v)] = _plain(rv, base)
        os.environ.pop("SDR_TODAY", None)
        A["today unset"] = _plain(bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", P.today())), base)
    finally:
        os.environ.pop("SDR_TODAY", None)
        if saved is not None:
            os.environ["SDR_TODAY"] = saved

    for i, content in enumerate(("0.11 0.22 0.33 1/2 3\n", "1.5 9 9", "x 1 2", "", OSError("gone"), "7 0.5 0.5")):
        mod.open = _fake_open(content)
        try:
            A["loadavg %d" % i] = _plain(P.loadavg(), base)
        finally:
            del mod.open
    A["loadavg real"] = _plain(P.loadavg() is None or isinstance(P.loadavg(), float), base)
    rt = os.path.join(base, "rt")  # remove_tree: a tree holding a read-only file is gone, and a missing path is True
    os.makedirs(os.path.join(rt, "d"))
    with open(os.path.join(rt, "d", "f"), "w") as fh:
        fh.write("x")
    os.chmod(os.path.join(rt, "d", "f"), 0o444)
    A["remove_tree"] = _plain((P.remove_tree(rt, "t"), os.path.lexists(rt), P.remove_tree(os.path.join(base, "absent"), "t")), base)
    A["returncode_of"] = _plain([P.returncode_of(s) for s in (0, 3 << 8, 9, 15, 139, 0x137f, 1 << 8, 255 << 8)], base)

    seven = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_WORK_TREE", "GIT_COMMON_DIR")
    env = {n: "/x/" + n for n in seven}
    env.update({"GIT_CONFIG_COUNT": "1", "GIT_AUTHOR_NAME": "a", "KEEP": "1", "GIT_CEILING_DIRECTORIES": "/c"})
    before = dict(env)
    A["project_env"] = _plain((sorted(P.project_env(env).items()), env == before), base)
    saved_env = dict(os.environ)
    try:
        os.environ.update(env)
        A["project_env default"] = _plain(sorted(k for k in P.project_env() if k.startswith("GIT_")), base)
    finally:
        os.environ.clear()
        os.environ.update(saved_env)

    cap_re = getattr(P.CAP_RE, "pattern", P.CAP_RE)
    A["CAP_RE"] = _plain([bool(re.match(cap_re, s)) for s in ("512M", "1.5G", "7", "64K", "2T", "none", "-1", "1X", "", "NaN", "1e3", "G", "1 G", "5P")], base)
    A["capped_argv malformed"] = _plain([_capture(P.capped_argv, c, ["true"])[0] for c in ("lots", "none", None, 5)], base)
    A["cap_is_size"] = _plain([P.cap_is_size(c) for c in ("1G", "0", "0M", "0.0", "00", "0.5K", "64M\n", " 64M", "\uff16\uff14M", "1X", "", None, 5)], base)

    def systemd(name, body):
        d = os.path.join(base, name)
        os.makedirs(d)
        with open(os.path.join(d, "systemd-run"), "w") as f:
            f.write("#!/bin/sh\n" + body + "\n")
        os.chmod(os.path.join(d, "systemd-run"), 0o755)
        return d
    saved_path = os.environ.get("PATH", "")
    try:
        for label, body in (("broken", "exit 1"), ("fine", "exit 0"), ("user", 'for a in "$@"; do [ "$a" = "--user" ] && exit 0; done; exit 1'),
                            ("collect", 'for a in "$@"; do [ "$a" = "--collect" ] && exit 0; done; exit 1')):
            os.environ["PATH"] = systemd("sd-" + label, body) + os.pathsep + "/usr/bin:/bin"
            A["find_enforcer " + label] = _plain(P.find_enforcer(), base)
            A["capped_argv " + label] = _plain(_capture(P.capped_argv, "64M", ["echo", "x"])[0], base)
        # every kind of cap, against an enforcer that starts any scope (nothing here asks the machine's own systemd)
        os.environ["PATH"] = systemd("sd-any", "exit 0") + os.pathsep + "/usr/bin:/bin"
        A["capped_argv caps"] = _plain([(c, _capture(P.capped_argv, c, ["echo", "x"])[0]) for c in (
            "64K", "512K", "1023K", "1024K", "1048576", "1048575", "0", "0M", "0.0G", "00", "0.5", "1.5M", "1.5K", "2.5G", "999999T", "999999999999T", "1T", "64M\n", "\uff16\uff14M",
            "0" * 37 + "64M", "0" * 38 + "64M", "1G", "1024M", "1.0G", "7P", "")], base)
        # the physical memory: sysconf, else /proc/meminfo, else unknown
        saved_sysconf = os.sysconf
        try:
            A["physical_memory_bytes"] = _plain(P.physical_memory_bytes() == saved_sysconf("SC_PAGE_SIZE") * saved_sysconf("SC_PHYS_PAGES"), base)
            for exc in (ValueError, OSError):
                def broken(name, exc=exc):
                    raise exc("no sysconf")
                os.sysconf = broken
                A["physical_memory_bytes without sysconf %s" % exc.__name__] = _plain(P.physical_memory_bytes(), base)
            os.sysconf = lambda name: (_ for _ in ()).throw(ValueError("no sysconf"))
            mod.open = _fake_open_file("/proc/meminfo", "MemTotal:       16384 kB\nMemFree: 1 kB\n")
            A["physical_memory_bytes meminfo"] = _plain(P.physical_memory_bytes(), base)
            mod.open = _fake_open_file("/proc/meminfo", "MemFree: 1 kB\n")
            A["physical_memory_bytes meminfo without MemTotal"] = _plain(P.physical_memory_bytes(), base)
            mod.open = _fake_open_file("/proc/meminfo", "MemTotal: lots kB\n")
            A["physical_memory_bytes meminfo garbage"] = _plain(P.physical_memory_bytes(), base)
            mod.open = _fake_open_file("/proc/meminfo", OSError("gone"))
            A["physical_memory_bytes meminfo unreadable"] = _plain(P.physical_memory_bytes(), base)
        finally:
            os.sysconf = saved_sysconf
            if "open" in vars(mod):
                del mod.open
        # the units against a memory of known size (600 GiB), and one that cannot be read
        saved_ram = P.physical_memory_bytes
        try:
            P.physical_memory_bytes = lambda: 600 * 2 ** 30
            A["capped_argv ram 600G"] = _plain([(c, _capture(P.capped_argv, c, ["echo", "x"])[0]) for c in (
                "9G", "400G", "600G", "601G", "614400M", "614401M", "0.5T", "0.75T", "1T", "0.009T", "629145600K", "629145601K", "0.5M", "0.75M", "1M", "1048576", "1048575")], base)
            P.physical_memory_bytes = lambda: None
            A["capped_argv ram unknown"] = _plain([(c, _capture(P.capped_argv, c, ["echo", "x"])[0]) for c in ("999999T", "1M", "512K")], base)
        finally:
            P.physical_memory_bytes = saved_ram
        # an enforcer that starts the 1G probe and refuses every other cap: a cap other than 1G is probed before it is handed out
        os.environ["PATH"] = systemd("sd-picky", 'for a in "$@"; do case "$a" in MemoryMax=1G) ;; MemoryMax=*) exit 1;; esac; done; exit 0') + os.pathsep + "/usr/bin:/bin"
        A["capped_argv picky"] = _plain([(c, _capture(P.capped_argv, c, ["echo", "x"])[0]) for c in ("1G", "1024M", "2G", "64M", "1.0G")], base)
        # an enforcer that hangs on a non-1G cap is refused after the probe's timeout (shortened here)
        saved_probe_s = P.ENFORCER_PROBE_S
        P.ENFORCER_PROBE_S = 1
        try:
            os.environ["PATH"] = systemd("sd-slow", 'for a in "$@"; do case "$a" in MemoryMax=1G) exit 0;; MemoryMax=*) sleep 6;; esac; done; exit 0') + os.pathsep + "/usr/bin:/bin"
            A["capped_argv slow"] = _plain(_capture(P.capped_argv, "64M", ["echo", "x"])[0], base)
        finally:
            P.ENFORCER_PROBE_S = saved_probe_s
        os.environ["PATH"] = "/nonexistent-dir-for-the-probe"
        A["capped_argv no systemd"] = _plain(_capture(P.capped_argv, "64M", ["echo", "x"])[0], base)
    finally:
        os.environ["PATH"] = saved_path

    r3 = P.wait_child(subprocess.Popen(["sh", "-c", "exit 3"]))
    r9 = P.wait_child(subprocess.Popen(["sh", "-c", "kill -9 $$"]))
    A["wait_child"] = _plain((r3[0], r9[0], isinstance(r3[1], int) or r3[1] is None), base)

    # run_capped: every answer but the two timings, with the repository variables set in the caller's environment
    log = os.path.join(base, "run.log")
    renv = dict(os.environ)
    renv.update(env)
    for label, cmd, tmo in (("echo", "echo D=[$GIT_DIR] I=[$GIT_INDEX_FILE] W=[$GIT_WORK_TREE] C=[$GIT_COMMON_DIR] N=[$GIT_CONFIG_COUNT] A=[$GIT_AUTHOR_NAME]", 20),
                            ("exit3", "exit 3", 20), ("kill9", "kill -9 $$", 20), ("kill15", "kill -15 $$", 20), ("term", "exit 143", 20),
                            ("timeout", "sleep 4", 0.5), ("noop", "true", None)):
        r = P.run_capped(cmd, base, renv, None, tmo, log)
        A["run_capped " + label] = _plain((sorted(r), r["rc"], r["reading"], r["timedOut"], isinstance(r["durationS"], float), r["logBytes"],
                                           r["peakRssKiB"] is None or isinstance(r["peakRssKiB"], int), open(log).read()), base)
    A["run_capped malformed cap"] = _plain(_capture(P.run_capped, "true", base, renv, "bogus", 5, log)[0], base)
    A["run_capped cap below 1 MiB"] = _plain(_capture(P.run_capped, "true", base, renv, "512K", 5, log)[0], base)
    A["run_capped no cwd"] = _plain(_capture(P.run_capped, "true", os.path.join(base, "no-such-cwd"), renv, None, 5, log)[0], base)
    A["run_capped no log dir"] = _plain(_capture(P.run_capped, "true", base, renv, None, 5, os.path.join(base, "no-such-dir", "x.log"))[0], base)
    A["run_capped lock variable"] = _plain((lambda r: open(log).read())(P.run_capped('echo "[$SDR_LOCK_FD]"', base, dict(renv, SDR_LOCK_FD="9"), None, 20, log)), base)

    def shaped(r):
        """Every field of a run_capped answer: the values that are the same on every machine as they are, the others by their type."""
        return (sorted(r), r["rc"], r["reading"], r["timedOut"], type(r["durationS"]).__name__, r["durationS"] > 0, type(r["peakRssKiB"]).__name__,
                r["peakSource"] if r["peakSource"] in ("cgroup", "floor") else "?", None if r["load"] is None else [type(x).__name__ for x in r["load"]],
                r["logBytes"], open(log).read())
    # a capped run through the machine's enforcer (if it has one: both libraries then raise the same refusal): the same fields and the SAME peakSource
    A["run_capped capped"] = _plain(_capture(lambda: shaped(P.run_capped("sleep 0.4; echo hi", base, renv, "64M", 30, log)))[0], base)
    A["run_capped capped timeout"] = _plain(_capture(lambda: shaped(P.run_capped("sleep 6", base, renv, "64M", 0.6, log)))[0], base)
    A["run_capped uncapped shape"] = _plain(shaped(P.run_capped("sleep 0.2; echo uncapped", base, renv, None, 30, log)), base)
    # the scope's peak, from a cgroup tree and a /proc view of our own (nothing of the machine's)
    cg = os.path.join(base, "cgroup")
    os.makedirs(os.path.join(cg, "run-u1.scope"))
    for fn, body in (("run-u1.scope", "5242880\n"),):
        with open(os.path.join(cg, fn, "memory.peak"), "w") as f:
            f.write(body)
    os.makedirs(os.path.join(cg, "run-u2.scope"))
    with open(os.path.join(cg, "run-u2.scope", "memory.peak"), "w") as f:
        f.write("garbage\n")
    os.makedirs(os.path.join(cg, "user.slice"))
    with open(os.path.join(cg, "user.slice", "memory.peak"), "w") as f:
        f.write("1048576\n")
    os.makedirs(os.path.join(cg, "run-u4.slice"))
    with open(os.path.join(cg, "run-u4.slice", "memory.peak"), "w") as f:
        f.write("1048576\n")
    os.makedirs(os.path.join(cg, "app.scope"))
    with open(os.path.join(cg, "app.scope", "memory.peak"), "w") as f:
        f.write("1048576\n")
    paths = {101: "/run-u1.scope", 102: "/user.slice", 103: "/run-u2.scope", 104: "/run-u3.scope", 105: "", 106: "/app.scope", 107: "/run-u4.slice", "self": "/run-u1.scope"}
    saved_cg, saved_root = P.cgroup_path, P.CGROUP_ROOT
    P.CGROUP_ROOT = cg
    P.cgroup_path = lambda pid: paths.get(pid, "")
    try:
        A["scope_peak_kib"] = _plain([P.scope_peak_kib(pid) for pid in (101, 102, 103, 104, 105, 106, 107, "self")], base)
        paths["self"] = "/user.slice"
        A["scope_peak_kib other self"] = _plain([P.scope_peak_kib(pid) for pid in (101, 102, 106, 107)], base)
    finally:
        P.cgroup_path, P.CGROUP_ROOT = saved_cg, saved_root
    A["cgroup_path"] = _plain((P.cgroup_path("self").__class__.__name__, P.cgroup_path(2 ** 30)), base)
    saved_peak = P.scope_peak_kib
    try:
        seq = iter([900, 100])
        P.scope_peak_kib = lambda pid: next(seq, 100)
        r = P.run_capped("sleep 1", base, renv, None, 30, log)
        A["run_capped scope peak"] = _plain((shaped(r), r["peakRssKiB"]), base)
        P.scope_peak_kib = lambda pid: 0
        r = P.run_capped("sleep 0.2", base, renv, None, 30, log)
        A["run_capped scope peak zero"] = _plain((r["peakSource"], type(r["peakRssKiB"]).__name__), base)
        P.scope_peak_kib = lambda pid: None
        r = P.run_capped("sleep 0.2", base, renv, None, 30, log)
        A["run_capped scope peak none"] = _plain((r["peakSource"], type(r["peakRssKiB"]).__name__), base)
    finally:
        P.scope_peak_kib = saved_peak
    saved_load = P.loadavg
    try:
        for label, seq in (("two readings", [1.0, 2.5]), ("the second unreadable", [1.0, None]), ("the first unreadable", [None, 2.5])):
            it = iter(seq)
            P.loadavg = lambda: next(it)
            A["run_capped load " + label] = _plain(P.run_capped("true", base, renv, None, 5, log)["load"], base)
    finally:
        P.loadavg = saved_load
    orphan = os.path.join(base, "orphan.pid")
    P.run_capped("sleep 30 >/dev/null 2>&1 </dev/null & echo $! > '%s'" % orphan, base, renv, None, 20, log)
    opid = int(open(orphan).read())
    gone = False
    for _ in range(100):
        if not alive(opid):
            gone = True
            break
        time.sleep(0.05)
    if not gone:
        os.kill(opid, signal.SIGKILL)
    A["run_capped orphan"] = _plain(gone, base)
    sleeper = subprocess.Popen(["sleep", "5"])
    try:
        try:
            P.wait_child(sleeper, 0.2)
            expired = None
        except BaseException as exc:
            expired = type(exc).__name__
    finally:
        sleeper.kill()
        sleeper.wait()
    A["wait_child timeout"] = _plain(expired, base)

    # git and what sits on it
    repo = os.path.join(base, "repo")
    os.makedirs(os.path.join(repo, "docs", "process"))
    ident = ["-c", "user.email=t@t", "-c", "user.name=t"]
    A["git init"] = _plain(P.git(repo, "init", "-q", "-b", "main").rc, base)
    with open(os.path.join(repo, "docs", "process", "pipeline.json"), "w") as f:
        f.write('{"gate": "g", "hardware": {"status": "confirmed", "workers": 3, "memCap": {"gate": "2G"}, "killedAs": "red"}}')
    P.git(repo, "add", "-A")
    A["git commit"] = _plain(P.git(repo, *ident, "commit", "-q", "-m", "x").rc, base)
    res = P.git(repo, "status", "--short")
    A["git result"] = _plain((res.rc, res.out, res.err, res.text, P.git(repo, "nope").rc != 0), base)
    A["gitq"] = _plain((P.gitq(repo, "rev-parse", "--abbrev-ref", "HEAD"), P.gitq(repo, "rev-parse", "no-such-ref")), base)
    A["git_dir"] = _plain((P.git_dir(repo), P.store_dir(repo)), base)
    os.makedirs(os.path.join(base, "plain"))
    A["git_dir outside"] = _plain(_capture(P.git_dir, os.path.join(base, "plain"))[0], base)
    A["git stderr"] = _plain((P.git(repo, "nope").err, P.git(repo, "nope").rc, P.git(repo, "rev-parse", "--verify", "-q", "no-such-ref").err), base)
    A["git input"] = _plain((P.git(repo, "hash-object", "--stdin", input="\u00e9\u4e2d").text, P.git(repo, "hash-object", "--stdin", input=b"abc").text,
                             P.git(repo, "hash-object", "--stdin", input=b"").text), base)  # never the caller's stdin: a live one blocks
    A["git too long an argument"] = _plain(_capture(P.git, repo, "log", "x" * 300000)[0], base)
    A["git_dir not a repository"] = _plain(_capture(P.git_dir, os.path.join(base, "plain", "deeper-absent"))[0], base)
    # what the wrapper hands to git: the environment seen from inside it (an alias that prints it), with variables that must not reach it set here
    show = "!printf '[%s][%s][%s][%s][%s][%s]' \"$LC_ALL\" \"$GIT_GRAFT_FILE\" \"$GIT_TERMINAL_PROMPT\" \"$GIT_LITERAL_PATHSPECS\" \"$SDR_LOCK_FD\" \"$GIT_CONFIG_COUNT\""
    saved_env = dict(os.environ)
    try:
        os.environ.update({"GIT_CONFIG_COUNT": "0", "SDR_LOCK_FD": "9", "LC_ALL": "de_DE.UTF-8", "GIT_LITERAL_PATHSPECS": "0", "GIT_TERMINAL_PROMPT": "1"})
        A["git environment"] = _plain((P.git(repo, "-c", "alias.e=" + show, "e").text, P.git(repo, "-c", "alias.e=" + show, "e", literal=True).text), base)
    finally:
        os.environ.clear()
        os.environ.update(saved_env)
    # hooks: off unless asked for (a hook that writes a marker is the proof; hook suppression is a safety property of every read)
    hrepo = os.path.join(base, "hookrepo")
    os.makedirs(hrepo)
    P.git(hrepo, "init", "-q", "-b", "main")
    marker = os.path.join(base, "hook-marker")
    hook = os.path.join(hrepo, ".git", "hooks", "pre-commit")
    with open(hook, "w") as f:
        f.write("#!/bin/sh\necho ran >> '%s'\n" % marker)
    os.chmod(hook, 0o755)
    P.git(hrepo, *ident, "commit", "-q", "--allow-empty", "-m", "a")
    off = os.path.exists(marker)
    P.git(hrepo, *ident, "commit", "-q", "--allow-empty", "-m", "b", hooks=True)
    on = open(marker).read() if os.path.exists(marker) else None
    P.git(hrepo, *ident, "commit", "-q", "--allow-empty", "-m", "c", hooks=False)
    A["git hooks"] = _plain((off, on, open(marker).read()), base)
    # a replace ref and a graft are never followed
    rrepo = os.path.join(base, "replrepo")
    os.makedirs(rrepo)
    P.git(rrepo, "init", "-q", "-b", "main")
    P.git(rrepo, *ident, "commit", "-q", "--allow-empty", "-m", "first")
    c1 = P.gitq(rrepo, "rev-parse", "HEAD")
    P.git(rrepo, *ident, "commit", "-q", "--allow-empty", "-m", "second")
    c2 = P.gitq(rrepo, "rev-parse", "HEAD")
    P.git(rrepo, "replace", c1, c2)
    A["git replace ref"] = _plain((P.git(rrepo, "cat-file", "-p", c1).text.splitlines()[-1], P.git(rrepo, "log", "--format=%s", c1).text), base)
    with open(os.path.join(rrepo, ".git", "info", "grafts"), "w") as f:
        f.write(c2 + "\n")
    g = P.git(rrepo, "rev-list", "--count", c2)
    A["git graft file"] = _plain((g.text, g.err, g.rc), base)
    A["main_branch main_ref config hardware"] = _plain((P.main_branch(repo), P.main_ref(repo), P.config(repo), P.hardware(repo)), base)
    def mb_repo(name, branch, text=None, extra=()):
        r = os.path.join(base, name)
        os.makedirs(os.path.join(r, "docs", "process"))
        P.git(r, "init", "-q", "-b", branch)
        if text is not None:
            with open(os.path.join(r, "docs", "process", "pipeline.json"), "w") as f:
                f.write(text)
        P.git(r, "add", "-A")
        P.git(r, *ident, "commit", "-q", "--allow-empty", "-m", "x")
        for b in extra:
            P.git(r, "branch", b)
        return r
    for label, args in (("both, main first", ("main", None, ("master",))), ("both, master first", ("master", None, ("main",))), ("only master", ("master", None, ())),
                        ("neither", ("other", None, ())), ("neither, config", ("other", '{"mainBranch": "other"}', ())),
                        ("redirected", ("main", '{"mainBranch": "trunk"}', ("trunk",))), ("redirect to a missing branch", ("main", '{"mainBranch": "ghost"}', ())),
                        ("redirect on master", ("master", '{"mainBranch": "trunk"}', ("trunk",))), ("both, redirect read from main", ("master", '{"mainBranch": "trunk"}', ("main", "trunk"))),
                        ("mainBranch itself", ("main", '{"mainBranch": "main"}', ())), ("mainBranch a number", ("main", '{"mainBranch": 5}', ())),
                        ("mainBranch empty", ("main", '{"mainBranch": ""}', ())), ("mainBranch null", ("main", '{"mainBranch": null}', ())),
                        ("not JSON", ("main", "{not json", ())), ("a list", ("main", "[1]", ())), ("no pipeline.json", ("main", None, ())), ("empty object", ("main", "{}", ()))):
        r = mb_repo("mb-" + label.replace(" ", "-").replace(",", ""), *args)
        A["main_branch " + label] = _plain(_capture(lambda: (P.main_branch(r), P.main_ref(r), P.config(r)))[0], base)
    A["canonical"] = _plain((P.canonical({"b": [1, 2], "a": "é中"}), P.canonical({"b": 1, "a": 2}) == P.canonical({"a": 2, "b": 1})), base)

    out = os.path.join(base, "out")
    os.makedirs(out)
    P.write_json(os.path.join(out, "rec.json"), {"b": 1, "a": [1, 2]})
    A["write_json read_json"] = _plain((open(os.path.join(out, "rec.json")).read(), P.read_json(os.path.join(out, "rec.json")), sorted(os.listdir(out)),
                                        P.read_json(os.path.join(out, "absent")), P.read_json(os.path.join(out, "absent"), {"d": 1})), base)
    with open(os.path.join(out, "bad.json"), "w") as f:
        f.write("{not json")
    A["read_json corrupt"] = _plain(_capture(P.read_json, os.path.join(out, "bad.json"))[0], base)
    missing_dir = _capture(P.fsync_dir, os.path.join(out, "absent"))[0]
    A["fsync_dir"] = _plain((_capture(P.fsync_dir, out)[0], missing_dir[1] if isinstance(missing_dir, tuple) else missing_dir), base)

    lockfile = os.path.join(base, "lk", "x.lock")
    contended = []
    with P.lock(lockfile, 5):  # the same thread would re-enter: another thread waits, and times out
        th = threading.Thread(target=lambda: contended.append(_capture(P.lock, lockfile, 0.2)[0]))
        th.start()
        th.join(30)
    A["lock held"] = _plain(contended, base)
    negative = []
    with P.lock(lockfile, 5):
        t_neg = time.monotonic()
        th = threading.Thread(target=lambda: negative.append(_capture(P.lock, lockfile, -3)[0]))
        th.start()
        th.join(30)
        negative.append(time.monotonic() - t_neg < 20)
    A["lock held, negative timeout"] = _plain(negative, base)
    real_flock = fcntl.flock

    def refuse_with(code):
        def flock(fd, op):
            if op & fcntl.LOCK_UN:
                return real_flock(fd, op)
            raise OSError(code, os.strerror(code))
        return flock
    try:
        for code in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK, errno.EPERM, errno.ENOLCK, errno.EINTR):
            fcntl.flock = refuse_with(code)
            t_lk = time.monotonic()
            got = _capture(P.lock, lockfile, 0.3)[0]
            A["lock flock %s" % errno.errorcode[code]] = _plain((got, time.monotonic() - t_lk < 20), base)
    finally:
        fcntl.flock = real_flock
    A["lock free"] = _plain(_capture(lambda: P.lock(lockfile, 0.2).release())[0], base)
    saved = os.environ.get("SDR_LOCK_WAIT_S")
    try:
        for v in (None, "7", "0.5", "0", "-1", "nan", "inf", "x"):
            if v is None:
                os.environ.pop("SDR_LOCK_WAIT_S", None)
            else:
                os.environ["SDR_LOCK_WAIT_S"] = v
            A["lock_wait %r" % v] = _plain(_capture(P.lock_wait)[0], base)
    finally:
        os.environ.pop("SDR_LOCK_WAIT_S", None)
        if saved is not None:
            os.environ["SDR_LOCK_WAIT_S"] = saved

    kdir = os.path.join(base, "kdir")
    os.makedirs(kdir)
    shutil.copy(mod.__file__, os.path.join(kdir, "sdrlib.py"))
    for fname, body in (("sib_ok.py", "VALUE = 7\n"), ("sib_raises.py", "raise RuntimeError('boom')\n"), ("sib_exits.py", "import sys\nsys.exit(0)\n")):
        with open(os.path.join(kdir, fname), "w") as f:
            f.write(body)
    K = Rec(load_by_path(os.path.join(kdir, "sdrlib.py"), "sdrlib_probe_copy"), names)
    sib = []
    for f in ("sib_raises.py", "sib_exits.py", "sib_absent.py"):
        e = _capture(K.load_sibling, f, "m_" + f)[0]
        sib.append(e)
    A["load_sibling"] = _plain((K.load_sibling("sib_ok.py", "sib_ok_mod").VALUE, K.load_sibling("sib_ok.py", "other") is K.load_sibling("sib_ok.py", "x"), sib), base)
    for i, text in enumerate(('{}', '{"hardware": []}', '{"hardware": {"memCap": "2G"}}', '{"hardware": {"killedAs": "green"}}', '{"hardware": null}')):
        A["hardware %d" % i] = _plain(_capture(lambda: P.hardware(_hw_repo(P, base, "hw%d" % i, text)))[0], base)

    # the isolation helpers
    d = {n: "v" for n in seven}
    d.update({"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "k", "GIT_AUTHOR_NAME": "a", "OTHER": "1"})
    removed = P.scrub_git_environ(d)
    A["scrub_git_environ"] = _plain((sorted(removed), sorted(d)), base)
    A["_redirects_git"] = _plain([P._redirects_git(n) for n in seven + ("GIT_CONFIG_X", "GIT_CONFIG", "GIT_AUTHOR_NAME", "PATH", "git_dir")], base)
    A["git_refusal_note"] = _plain([P.git_refusal_note(t) for t in ("fatal: detected dubious ownership in repository", "add safe.directory", "other", "", None)], base)
    A["repository_refusal"] = _plain((P.repository_refusal(os.path.join(base, "absent")), P.repository_refusal(os.path.join(base, "plain")), P.repository_refusal(repo)), base)
    saved_env = dict(os.environ)
    try:
        os.environ.update(env)
        os.environ["GIT_CEILING_DIRECTORIES"] = "/c"
        scratch = os.path.join(base, "scr", "one")
        os.makedirs(scratch)
        with P.git_isolation(scratch):
            inside = (sorted(k for k in os.environ if k.startswith("GIT_")), os.environ.get("GIT_CEILING_DIRECTORIES"))
        after = (sorted(k for k in os.environ if k.startswith("GIT_")), os.environ.get("GIT_CEILING_DIRECTORIES"))
        iso = P.git_isolation(scratch).start()
        iso.stop()
        iso.stop()
        A["git_isolation"] = _plain((inside, after, sorted(k for k in os.environ if k.startswith("GIT_")) == after[0]), base)
    finally:
        os.environ.clear()
        os.environ.update(saved_env)
    # is_link (gate-facts' link checks): a regular file, a symbolic link to it, a dangling link and a missing name, by path and by lstat
    ldir = os.path.join(base, "links")
    os.makedirs(ldir)
    with open(os.path.join(ldir, "file"), "w", encoding="utf-8", newline="\n") as f:
        f.write("x\n")
    os.symlink("file", os.path.join(ldir, "link"))
    os.symlink("absent", os.path.join(ldir, "dangling"))
    A["is_link"] = _plain([(P.is_link(os.path.join(ldir, n)), P.is_link(os.lstat(os.path.join(ldir, n))) if os.path.lexists(os.path.join(ldir, n)) else None)
                           for n in ("file", "link", "dangling", "missing")], base)
    # the native Windows layer's POSIX side (the four hardware scripts' dispatches, markers and roadmap-copy writes): WINDOWS, the NOT RUN list and
    # its two printers' POSIX answers, the replace retry's two numbers, and open_no_link on a file and on a symbolic link to it
    before = list(P.NOT_RUN)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        runs = P.posix_only("fifo", "a probe case")
    A["windows layer"] = _plain((P.WINDOWS, runs, list(P.NOT_RUN) == before, out.getvalue(), P.not_run_suffix(), P.REPLACE_RETRY_S, P.REPLACE_STEP_S), base)
    got = []
    for n in ("file", "link"):
        try:
            fd = P.open_no_link(os.path.join(ldir, n), os.O_RDONLY)
            try:
                got.append(os.read(fd, 16))
            finally:
                os.close(fd)
        except OSError as exc:
            got.append(("OSError", exc.errno))
    A["open_no_link"] = _plain(got, base)
    return A


def _hw_repo(P, base, name, text):
    repo = os.path.join(base, name)
    os.makedirs(os.path.join(repo, "docs", "process"))
    P.git(repo, "init", "-q", "-b", "main")
    with open(os.path.join(repo, "docs", "process", "pipeline.json"), "w") as f:
        f.write(text)
    P.git(repo, "add", "-A")
    P.git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "x")
    return repo


# Single-token edits of the stub: each must make some probe answer differ from the real library's (the contract tester can fail).
# Edits that are NOT here because no probe can tell them from the original (checked by reading, each equivalent): `mono` on time.time (a wall clock that
# does not step inside one probe), the `isinstance(rc, bool)` guard of is_infrastructure_rc (True is 1 and False is 0: neither is in a range), and
# `max(timeout, 0)` in lock (a negative limit is already past on the first look: the first attempt comes before the limit is read, as it does with 0).
# An edit must match EXACTLY once (a label that matches twice is not one token).
STUB_MUTANTS = (
    ("infrastructure upper bound 192 -> 191", "129 <= rc <= 192", "129 <= rc <= 191"),
    ("infrastructure lower bound 129 -> 130", "129 <= rc <= 192", "130 <= rc <= 192"),
    ("124 -> 125", "rc == 124", "rc == 125"),
    ("negative codes: rc < 0 -> rc < -1", "rc < 0 or", "rc < -1 or"),
    ("loadavg field [0] -> [1]", "float(f.read().split()[0])", "float(f.read().split()[1])"),
    ("loadavg ValueError no longer answered None", "except (OSError, ValueError, IndexError):\n        return None\n\n\ndef find_enforcer", "except (OSError, IndexError):\n        return None\n\n\ndef find_enforcer"),
    ("EXIT_SIGINT 130 -> 131", "EXIT_SIGINT = 130", "EXIT_SIGINT = 131"),
    ("EXIT_CANNOT 2 -> 3", "EXIT_CANNOT = 2", "EXIT_CANNOT = 3"),
    ("killedAs red comparison", 'if killed_as == "red":', 'if killed_as == "blue":'),
    ("a null hardware key is refused again (5.0.2)", 'if cfg.get("hardware") is not None else {}', 'if "hardware" in cfg else {}'),
    ("a script's exit 1 read as 2", "    if rc == EXIT_REFUSED:\n        if summary_ok:", "    if rc == EXIT_CANNOT:\n        if summary_ok:"),
    ("the killed reason text", '            return Reading(EXIT_CANNOT, "infrastructure: killed")\n        return Reading(EXIT_REFUSED, "exit %s" % rc)', '            return Reading(EXIT_CANNOT, "infrastructure: died")\n        return Reading(EXIT_REFUSED, "exit %s" % rc)'),
    ("the killed reason text (a script's exit)", '    if is_infrastructure_rc(rc):\n        return Reading(EXIT_CANNOT, "infrastructure: killed")\n    if rc == EXIT_CANNOT', '    if is_infrastructure_rc(rc):\n        return Reading(EXIT_CANNOT, "infrastructure: died")\n    if rc == EXIT_CANNOT'),
    ("guard's interrupt code", "return EXIT_SIGINT", "return EXIT_CANNOT"),
    ("signal sign in returncode_of", "return -os.WTERMSIG(status)", "return os.WTERMSIG(status)"),
    ("CAP_RE drops T", "[KMGT]?", "[KMG]?"),
    ("the swap limit of a capped argv", '"-p", "MemorySwapMax=0"]\n\n\ndef capped_argv', '"-p", "MemorySwapMax=1"]\n\n\ndef capped_argv'),
    ("the capped argv loses --collect", 'return list(enforcer) + ["--scope", "--collect", "-q"', 'return list(enforcer) + ["--scope", "-q"'),
    ("the timeout reading text", '"timeout after %ss" % timeout_s', '"timeout after %s s" % timeout_s'),
    ("project_env scrubs nothing (the repository variables reach the command)", "    for name in _GIT_ENV_DROP:\n        out.pop(name, None)", "    for name in ():\n        out.pop(name, None)"),
    ("run_capped does not call project_env", "    env = project_env(env)\n    env.pop(LOCK_ENV", "    env.pop(LOCK_ENV"),
    ("the variable tuple loses GIT_COMMON_DIR", '"GIT_NAMESPACE", "GIT_COMMON_DIR")', '"GIT_NAMESPACE")'),
    ("git_env inherits the caller's pathspec mode again", " and k not in _GIT_PATHSPEC_ENV and ", " and "),
    ("lock_wait accepts 0", "or n <= 0:", "or n < 0:"),
    ("lock timeout state", '"lock-timeout"', '"lock-time"'),
    ("git without --no-replace-objects", '[git_bin(), "--no-replace-objects", "-C", str(root)]', '[git_bin(), "-C", str(root)]'),
    ("git with LC_ALL C.UTF-8", 'env["LC_ALL"] = "C"', 'env["LC_ALL"] = "C.UTF-8"'),
    ("git hooks no longer disabled", '    if not hooks:\n        fixed +=', '    if hooks:\n        fixed +='),
    ("git with no graft file protection", '    env["GIT_GRAFT_FILE"] = os.devnull\n', ''),
    ("git without the graft advice off", ', "-c", "advice.graftFileDeprecated=false"', ''),
    ("git does not read the literal pathspecs flag", 'if literal:\n        env["GIT_LITERAL_PATHSPECS"] = "1"', 'if False:\n        env["GIT_LITERAL_PATHSPECS"] = "1"'),
    ("git lets the lock variable through", '    env.pop(LOCK_ENV, None)\n    if literal:', '    if literal:'),
    ("git stderr is not stripped", 'err.decode("utf-8", "replace").strip() if', 'err.decode("utf-8", "replace") if'),
    ("git OSError answered 127", 'raise SdrExit(EXIT_CANNOT, "git could not start: %s" % e)', 'return Res(127, b"", str(e))'),
    ("main before master", 'MAIN_REF_FALLBACKS = ("main", "master")', 'MAIN_REF_FALLBACKS = ("master", "main")'),
    ("the no-main-branch wording", "no main branch (neither", "no main or master branch (neither"),
    ("the not-JSON wording", "is not valid JSON", "is not JSON"),
    ("a non-object pipeline.json accepted", "    if not isinstance(cfg, dict):\n        raise SdrExit(EXIT_CANNOT, \"%s on %s is not an object\"", "    if False:\n        raise SdrExit(EXIT_CANNOT, \"%s on %s is not an object\""),
    ("mainBranch redirect ignored", "if name != cand and resolve(root, \"refs/heads/\" + name):", "if False:"),
    ("an empty mainBranch accepted", "if not isinstance(name, str) or not name:", "if not isinstance(name, str):"),
    ("load_sibling's message", '"cannot load %s: %s"', '"cannot load %s (%s)"'),
    ("lock: EACCES no longer a wait", "(errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK)", "(errno.EAGAIN, errno.EWOULDBLOCK)"),
    ("lock: the unavailable state's name", '"lock-unavailable"', '"lock-unavail"'),
    ("a 3-digit SDR_TODAY year accepted", 'r"\\d{4}-\\d{2}-\\d{2}", v', 'r"\\d{3,4}-\\d{2}-\\d{2}", v'),
    ("the minimum cap 1 MiB -> 512 KiB", "CAP_MIN_BYTES = 1 << 20", "CAP_MIN_BYTES = 1 << 19"),
    ("a zero cap is a size", "float(cap.rstrip(\"KMGT\")) > 0", "float(cap.rstrip(\"KMGT\")) >= 0"),
    ("a cap above the physical memory accepted", "if ram is not None and n > ram:", "if False:"),
    ("a fraction of a byte accepted", "if value.denominator != 1:", "if False:"),
    ("every cap probed, the 1G one too", "    if n != CAP_PROBED_BYTES:", "    if True:"),
    ("no cap but the proven one probed", "    if n != CAP_PROBED_BYTES:", "    if False:"),
    ("the cap text length limit 40 -> 41", "CAP_TEXT_MAX = 40", "CAP_TEXT_MAX = 41"),
    ("CAP_RE without ASCII", 'CAP_RE = re.compile(r"^\\d+(\\.\\d+)?[KMGT]?$", re.ASCII)', 'CAP_RE = re.compile(r"^\\d+(\\.\\d+)?[KMGT]?$")'),
    ("peakSource always floor", '"peakSource": "cgroup" if scope else "floor"', '"peakSource": "floor"'),
    ("the scope's peak not used", "    if scope:\n        peak = scope", "    if False:\n        peak = scope"),
    ("the scope peak is the last poll, not the largest", "max(seen, getattr(proc, \"scope_peak_kib\", 0))", "seen"),
    ("memory.peak in bytes, not KiB", "int(fh.read().strip()) // 1024", "int(fh.read().strip())"),
    ("the caller's own scope counts", ' or path == cgroup_path("self")', ''),
    ("a non-run scope counts", ' or "/run-" not in path', ''),
    ("a non-scope cgroup counts", 'not path.endswith(".scope") or ', ''),
    ("wait_child ignores the timeout", "if deadline is not None and mono() >= deadline:", "if False:"),
    ("run_capped does not kill the group after a normal exit", "                try:\n                    os.killpg(proc.pid, signal.SIGKILL)\n                except OSError:\n                    pass\n            except BaseException:", "                pass\n            except BaseException:"),
    ("an unstartable command is not exit 2", 'raise Cannot("the command could not start: %s" % exc)', 'raise'),
    ("the load is not [before, after]", '"load": [load0, load1] if load0 is not None and load1 is not None else None', '"load": [load1, load0] if load0 is not None and load1 is not None else None'),
    ("the K unit 1 << 10 -> 1 << 11", '"K": 1 << 10', '"K": 1 << 11'),
    ("the M unit 1 << 20 -> 1 << 21", '"M": 1 << 20', '"M": 1 << 21'),
    ("the G unit 1 << 30 -> 1 << 29", '"G": 1 << 30', '"G": 1 << 29'),
    ("the T unit 1 << 40 -> 2 << 40", '"T": 1 << 40', '"T": 2 << 40'),
    ("meminfo is in kB * 1025", "int(ln.split()[1]) * 1024", "int(ln.split()[1]) * 1025"),
    ("git's stdin encoded as utf-16", 'input.encode("utf-8") if isinstance(input, str)', 'input.encode("utf-16") if isinstance(input, str)'),
    ("logBytes not measured", '"logBytes": os.path.getsize(log_path)}', '"logBytes": 0}'),
)


NOT_COVERED = ("NOT covered: run_capped's `marker` and `pass_fds`, a lock taken twice by one thread (the real one re-enters), a lock file that is a link or has several links, "
               "SDR_LOCK_FD (`inherited`), git_dir's `--path-format` first try, and every name of the real library lane H does not use; the values of a duration, a load and a "
               "live peak are compared by type, and the peakSource of a real scope is whatever this machine's cgroup gives both")
_MUTANT_REAL = []   # the real library's answers, read by the worker processes the fork gives them


def _mutant_survives(job):
    i, label, mpath, tmp = job
    try:
        answers = probe_answers(load_by_path(mpath, "sdrlib_mutant_%d" % i), set(), os.path.join(tmp, "probe-mutant-%d" % i))
    except (Exception, SystemExit):
        return label, False  # a stub that no longer runs is seen
    return label, answers == _MUTANT_REAL[0]


def behaviour_cases(real_path, stub_path, scripts_dir, tmp):
    """The stub answers every probe as the real library does; every name the hardware scripts use is reached by a probe; and a stub edited by one token is seen."""
    names_real, names_stub = set(), set()
    try:
        real = probe_answers(load_by_path(real_path, "sdrlib_real_probe"), names_real, os.path.join(tmp, "probe-real"))
        stub = probe_answers(load_by_path(stub_path, "sdrlib_stub_probe"), names_stub, os.path.join(tmp, "probe-stub"))
    except (Exception, SystemExit) as exc:
        case("the stub and the real library answer every probe the same", False, "%s: %s" % (type(exc).__name__, exc))
        return
    differ = sorted(k for k in set(real) | set(stub) if real.get(k) != stub.get(k))
    case("the stub and the real library answer %d probes identically (%s)" % (len(real), NOT_COVERED), not differ and len(real) > 40,
         "differ: %s" % "; ".join("%s: real %s / stub %s" % (k, real.get(k, "-")[:90], stub.get(k, "-")[:90]) for k in differ[:6]))
    used = set()
    unread = []
    for name in HARDWARE_SCRIPTS:
        try:
            used |= used_names(os.path.join(scripts_dir, name))
        except (OSError, SyntaxError, ValueError) as exc:
            unread.append("%s (%s)" % (name, type(exc).__name__))
    uncovered = sorted(used - names_real - names_stub)
    case("every sdrlib name the hardware scripts use (%d) is reached by a probe" % len(used), used and not uncovered and not unread,
         "uncovered: %s; unreadable: %s" % (", ".join(uncovered), ", ".join(unread)))
    try:
        text = open(stub_path, encoding="utf-8").read()
    except OSError as exc:
        case("the single-token edits of the stub are seen", False, str(exc))
        return
    missed, unapplied, todo = [], [], []
    for i, (label, old, new) in enumerate(STUB_MUTANTS):
        if text.count(old) != 1:  # one token, in one place: an edit that matches twice or never is not the edit the label says
            unapplied.append(label)
            continue
        mpath = os.path.join(tmp, "mutant-%d.py" % i)
        with open(mpath, "w", encoding="utf-8") as f:
            f.write(text.replace(old, new, 1))
        todo.append((i, label, mpath))
    _MUTANT_REAL.append(real)
    try:
        with multiprocessing.get_context("fork").Pool(min(12, os.cpu_count() or 1)) as pool:  # one process each: a probe patches os.environ, fcntl and the library
            for label, survived in pool.map(_mutant_survives, [(i, label, mpath, tmp) for i, label, mpath in todo], chunksize=1):
                if survived:
                    missed.append(label)
    finally:
        _MUTANT_REAL.pop()
    case("the probes see each of %d single-token edits of the stub (survivors: none)" % len(STUB_MUTANTS), not missed and not unapplied,
         "survived: %s; edit did not apply: %s" % (", ".join(missed), ", ".join(unapplied)))


def stub_under_test(kernel_dir, scripts_dir, own_scripts_dir):
    """The stub the behaviour block compares with the real library: `<kernel_dir>/sdrlib.py` when --kernel-dir names a library that is not the
    real one (not the real library of --scripts-dir, nor of this file's own scripts/), else the stub shipped under --scripts-dir."""
    shipped = os.path.join(scripts_dir, "fixtures", "hardware", "kernel-stub", "sdrlib.py")
    chosen = os.path.join(kernel_dir, "sdrlib.py") if kernel_dir else shipped
    for real in (os.path.join(scripts_dir, "sdrlib.py"), os.path.join(own_scripts_dir, "sdrlib.py")):
        try:
            if os.path.samefile(chosen, real):
                return shipped
        except OSError:
            pass
    return chosen


def stub_selection_case(tmp):
    """--kernel-dir selects the stub under test: a stub directory is taken, the real library's directory (or none) means the shipped stub."""
    root = os.path.join(tmp, "select")
    for d in ("a/fixtures/hardware/kernel-stub", "b", "c"):
        os.makedirs(os.path.join(root, d))
    for f in ("a/sdrlib.py", "a/fixtures/hardware/kernel-stub/sdrlib.py", "b/sdrlib.py", "c/sdrlib.py"):
        with open(os.path.join(root, f), "w") as fh:
            fh.write("# %s\n" % f)
    a, b, c = (os.path.join(root, x) for x in ("a", "b", "c"))
    shipped = os.path.join(a, "fixtures", "hardware", "kernel-stub", "sdrlib.py")
    got = [stub_under_test(None, a, c), stub_under_test(a, a, c), stub_under_test(c, a, c), stub_under_test(b, a, c), stub_under_test(os.path.dirname(shipped), a, c)]
    case("--kernel-dir selects the stub under test (none or the real library's directory: the shipped stub; another directory: its sdrlib.py)",
         got == [shipped, shipped, shipped, os.path.join(b, "sdrlib.py"), shipped], str(got))


def _hardware_repo(m, tmp, name, text):
    repo = os.path.join(tmp, name)
    os.makedirs(os.path.join(repo, "docs", "process"))
    m.git(repo, "init", "-q", "-b", "main")
    if text is not None:
        with open(os.path.join(repo, "docs", "process", "pipeline.json"), "w") as f:
            f.write(text)
    m.git(repo, "add", "-A")
    m.git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "x")
    return repo


def _surface_cases(m, tmp):
    good = _hardware_repo(m, tmp, "hw-ok", '{"hardware": {"status": "confirmed", "workers": 3, "isolation": "scope", "memCap": {"gate": "2G"}, "killedAs": "red"}}')
    hw = m.hardware(good)
    case("hardware: the key as written, every memCap slot present (none when unset), killedAs kept",
         hw == {"status": "confirmed", "workers": 3, "isolation": "scope", "memCap": {"gate": "2G", "barrier": "none", "mutant": "none", "setup": "none"},
                "killedAs": "red"}, str(hw))
    hw = m.hardware(_hardware_repo(m, tmp, "hw-absent", "{}"))
    case("hardware: an absent key is status None and the defaults (workers default, isolation none, killedAs infrastructure)",
         hw["status"] is None and hw["workers"] == "default" and hw["isolation"] == "none" and hw["killedAs"] == "infrastructure"
         and set(hw["memCap"].values()) == {"none"}, str(hw))
    null_repo = _hardware_repo(m, tmp, "hw-null", '{"hardware": null}')
    refused = raises(m.SdrExit, m.hardware, null_repo)
    case("hardware: a null key (what plan-pipeline.py --init writes) is the absent key: the same answer, never exit 2 (5.0.2)",
         refused is None and m.hardware(null_repo) == hw, "refused: %s" % refused if refused is not None else str(m.hardware(null_repo)))
    case("hardware: a hardware key that is not an object is exit 2 (a list, 0, an empty text)",
         all(exit2(m, m.hardware, _hardware_repo(m, tmp, "hw-bad%d" % i, '{"hardware": %s}' % v)) is not None for i, v in enumerate(("[]", "0", '""'))))
    case("hardware: memCap that is not an object is exit 2",
         exit2(m, m.hardware, _hardware_repo(m, tmp, "hw-cap", '{"hardware": {"memCap": "2G"}}')) is not None)
    case("hardware: killedAs other than infrastructure or red is exit 2",
         exit2(m, m.hardware, _hardware_repo(m, tmp, "hw-kill", '{"hardware": {"killedAs": "green"}}'), says="killedAs") is not None)

    kdir = os.path.join(tmp, "kernel-copy")
    os.makedirs(kdir)
    shutil.copy(m.__file__, os.path.join(kdir, "sdrlib.py"))
    for fname, body in (("sib_ok.py", "VALUE = 7\n"), ("sib_raises.py", "raise RuntimeError('boom')\n"), ("sib_exits.py", "import sys\nsys.exit(0)\n")):
        with open(os.path.join(kdir, fname), "w") as f:
            f.write(body)
    spec = importlib.util.spec_from_file_location("sdrlib_sibling_copy", os.path.join(kdir, "sdrlib.py"))
    k = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(k)
    mod = k.load_sibling("sib_ok.py", "sib_ok_mod")
    case("load_sibling: loads the file next to the library, and loads it once (the same module object the second time)",
         mod.VALUE == 7 and k.load_sibling("sib_ok.py", "another_name") is mod)
    case("load_sibling: a sibling that raises at import is exit 2 naming the file", exit2(k, k.load_sibling, "sib_raises.py", "sib_raises_mod", says="sib_raises.py") is not None)
    case("load_sibling: a sibling that calls sys.exit(0) at import is exit 2, never a pass", exit2(k, k.load_sibling, "sib_exits.py", "sib_exits_mod") is not None)
    case("load_sibling: a sibling that is not there is exit 2", exit2(k, k.load_sibling, "sib_absent.py", "sib_absent_mod") is not None)


def names_case(m, scripts_dir):
    """Every name the hardware scripts take from sdrlib exists here. The list is READ from the scripts' ast (never kept by hand): what a script starts
    to use is checked at once, and the behaviour cases then fail on the name no probe reaches."""
    want, unread = set(), []
    for name in HARDWARE_SCRIPTS:
        try:
            want |= used_names(os.path.join(scripts_dir, name))
        except (OSError, SyntaxError, ValueError) as exc:
            unread.append("%s (%s)" % (name, type(exc).__name__))
    missing = sorted(n for n in want if not hasattr(m, n))
    case("every name lane H uses exists", want and not missing and not unread, "missing: %s; unreadable: %s" % (", ".join(missing), ", ".join(unread)))
    return bool(want) and not missing and not unread


def run_cases(m, tmp):
    cap_re = getattr(m.CAP_RE, "pattern", m.CAP_RE)
    good = ["512M", "1.5G", "7", "64K", "2T"]
    bad = ["none", "-1", "1X", "", "NaN", "1e3", "G", "1 G"]
    case("CAP_RE accepts sizes", all(re.match(cap_re, s) for s in good))
    case("CAP_RE refuses none, negatives, NaN and junk", not any(re.match(cap_re, s) for s in bad))

    r = m.read_rc(0)
    case("read_rc: 0 is code 0", r.code == 0)
    case("read_rc: 1 is code 1 for a command", m.read_rc(1).code == 1)
    r = m.read_rc(137)
    case("read_rc: 137 is code 2 'infrastructure: killed', never a red", r.code == 2 and "infrastructure: killed" in r.reason)
    r = m.read_rc(-9)
    case("read_rc: -9 is code 2 'infrastructure: killed'", r.code == 2 and "killed" in r.reason)
    case("read_rc: killed_as red turns 137 into 1", m.read_rc(137, killed_as="red").code == 1)
    sig = [(rc, m.read_rc(rc)) for rc in (-15, 143, -11, 139, -2, 124)]
    case("read_rc: EVERY signal death (-15, 143, -11, 139, -2) and 124 is code 2 'infrastructure: killed', capped or not, never a red",
         all(x.code == 2 and "infrastructure: killed" in x.reason for _rc, x in sig), str(sig))
    case("read_rc: killed_as red turns a SIGTERM (-15, 143) into 1 too", m.read_rc(-15, killed_as="red").code == 1 and m.read_rc(143, killed_as="red").code == 1)
    plain = [(rc, m.read_rc(rc)) for rc in (1, 2, 3, 127)]
    case("read_rc: an exit code with no signal behind it (1, 2, 3, 127) is code 1, never 2", all(x.code == 1 for _rc, x in plain), str(plain))
    case("read_rc: a script's 1 with its summary line last is 1", m.read_rc(1, "script", True).code == 1)
    case("read_rc: a script's 1 without it is 2", m.read_rc(1, "script", False).code == 2)
    case("read_rc: a script's 3 is 2", m.read_rc(3, "script", True).code == 2)

    case("summary returns '<name>: <text>' and prints it", _summary_ok(m))
    case("guard: a Refusal is 1, a Cannot is 2, an exception is 2 and never 1", _guard_ok(m))
    case("mono never goes backwards", _mono_ok(m))
    case("today honours SDR_TODAY and refuses a malformed one with exit 2 naming SDR_TODAY, through guard too", _today_ok(m))

    _git_cases(m, tmp)
    _json_cases(m, tmp)
    _surface_cases(m, tmp)

    case("capped_argv: a malformed cap is a ValueError", raises(ValueError, m.capped_argv, "lots", ["true"]) is not None
         and raises(ValueError, m.capped_argv, "none", ["true"]) is not None)
    saved = m.find_enforcer
    m.find_enforcer = lambda: None
    try:
        e = raises(RuntimeError, m.capped_argv, "1G", ["true"])
        case("capped_argv: no enforcer is RuntimeError('cap-unenforceable'), never silently uncapped", e is not None and "cap-unenforceable" in str(e))
    finally:
        m.find_enforcer = saved
    enf = m.find_enforcer()
    if enf:
        a = m.capped_argv("64M", ["echo", "x"])
        want = ["--scope", "--collect", "-q", "-p", "MemoryMax=64M", "-p", "MemorySwapMax=0", "echo", "x"]
        case("capped_argv: prefix + scope flags + argv", a[:len(enf)] == enf and a[len(enf):] == want, str(a))
    else:
        not_executed("capped_argv: prefix + scope flags + argv", "find_enforcer() is None here")
    la = m.loadavg()
    case("loadavg is a float or None", la is None or isinstance(la, float))
    case("returncode_of: an exit code is itself and a signal is the NEGATIVE signal number", m.returncode_of(3 << 8) == 3 and m.returncode_of(0) == 0
         and m.returncode_of(9) == -9 and m.returncode_of(15) == -15)
    r3 = m.wait_child(subprocess.Popen(["sh", "-c", "exit 3"]))
    r9 = m.wait_child(subprocess.Popen(["sh", "-c", "kill -9 $$"]))
    case("wait_child: (return code, peak KiB or None) of a child it waited for, a signal being negative; where os.wait4 exists the peak is a positive int",
         r3[0] == 3 and r9[0] == -9 and all((isinstance(x[1], int) and x[1] > 0) if hasattr(os, "wait4") else x[1] is None or isinstance(x[1], int)
                                             for x in (r3, r9)), "%s %s" % (r3, r9))
    _enforcer_cases(m, tmp)
    _run_cases(m, tmp, enf)


def _fake_systemd(tmp, name, body):
    d = os.path.join(tmp, name)
    os.makedirs(d)
    with open(os.path.join(d, "systemd-run"), "w") as f:
        f.write("#!/bin/sh\n" + body + "\n")
    os.chmod(os.path.join(d, "systemd-run"), 0o755)
    return d


def _enforcer_cases(m, tmp):
    """find_enforcer is FOUND BY RUNNING the scope command: a systemd-run that is on the PATH and cannot start one is not an enforcer."""
    saved = os.environ.get("PATH", "")
    try:
        broken = _fake_systemd(tmp, "sd-broken", "exit 1")
        os.environ["PATH"] = broken + os.pathsep + "/usr/bin:/bin"
        none = m.find_enforcer()
        fine = _fake_systemd(tmp, "sd-fine", "exit 0")
        os.environ["PATH"] = fine + os.pathsep + "/usr/bin:/bin"
        found = m.find_enforcer()
        user = _fake_systemd(tmp, "sd-user", 'for a in "$@"; do [ "$a" = "--user" ] && exit 0; done; exit 1')
        os.environ["PATH"] = user + os.pathsep + "/usr/bin:/bin"
        found_user = m.find_enforcer()
        needs = _fake_systemd(tmp, "sd-collect", 'for a in "$@"; do [ "$a" = "--collect" ] && exit 0; done; exit 1')
        os.environ["PATH"] = needs + os.pathsep + "/usr/bin:/bin"
        found_collect = m.find_enforcer()
    finally:
        os.environ["PATH"] = saved
    case("find_enforcer: a systemd-run that cannot start the scope is not an enforcer (None), found by running it, not by `which`", none is None, str(none))
    case("find_enforcer: a systemd-run that starts the scope is the prefix", found == [os.path.join(fine, "systemd-run")], str(found))
    case("find_enforcer: the probe scope carries --collect (a unit that ends non-zero must not stay behind as a failed scope)", found_collect == [os.path.join(needs, "systemd-run")], str(found_collect))
    case("find_enforcer: when only `--user` works the prefix ends in --user", found_user == [os.path.join(user, "systemd-run"), "--user"], str(found_user))


def _summary_ok(m):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        r = m.summary("x-tool", "hello")
    return r == "x-tool: hello" and buf.getvalue().strip() == "x-tool: hello"


def _guard_ok(m):
    def refuse():
        raise m.Refusal("no")

    def cannot():
        raise m.Cannot("can't")

    def boom():
        raise KeyError("x")
    out = []
    for fn in (lambda: 0, refuse, cannot, boom):
        buf, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            rc = m.guard("g-tool", fn)
        lines = buf.getvalue().strip().splitlines()
        out.append((rc, bool(lines) and lines[-1].startswith("g-tool: ")))
    # INTERFACES section 2: a normal return prints nothing of its own; a refusal, a Cannot and any other exception print the summary line last
    return [r for r, _l in out] == [0, 1, 2, 2] and [l for _r, l in out[1:]] == [True, True, True]


def _mono_ok(m):
    a = m.mono()
    b = m.mono()
    return isinstance(a, float) and b >= a


def _today_ok(m):
    old = os.environ.get("SDR_TODAY")
    try:
        os.environ["SDR_TODAY"] = "2031-02-03"
        ok = m.today() == "2031-02-03"
        for bad in ("tomorrow", "2031-2-3", "2031-02-03\n", "2031-02-03 "):
            os.environ["SDR_TODAY"] = bad
            ok = ok and exit2(m, m.today, says="SDR_TODAY") is not None
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                ok = ok and m.guard("t-tool", m.today) == 2
    finally:
        if old is None:
            os.environ.pop("SDR_TODAY", None)
        else:
            os.environ["SDR_TODAY"] = old
    return ok


def _git_cases(m, tmp):
    repo = os.path.join(tmp, "repo")
    os.makedirs(repo)
    ident = ["-c", "user.email=t@t", "-c", "user.name=t"]
    m.git(repo, "init", "-q", "-b", "main")
    os.makedirs(os.path.join(repo, "docs", "process"))
    with open(os.path.join(repo, "docs", "process", "pipeline.json"), "w") as f:
        f.write('{"gate": "committed-gate"}')
    m.git(repo, "add", "-A")
    r = m.git(repo, *ident, "commit", "-q", "-m", "x")
    case("git runs and a commit works", r.rc == 0, r.err)
    case("gitq returns text, or None when git fails", m.gitq(repo, "rev-parse", "--abbrev-ref", "HEAD") == "main"
         and m.gitq(repo, "rev-parse", "no-such-ref-xyz") is None)
    case("Res carries rc, out (bytes), err and text", isinstance(m.git(repo, "status").out, bytes) and m.git(repo, "nope").rc != 0)
    wt = os.path.join(tmp, "linked")
    m.git(repo, "worktree", "add", "-q", "--detach", wt)
    gd = m.git_dir(repo)
    case("git_dir is the COMMON git directory, the same from a linked worktree",
         gd == m.git_dir(wt) and os.path.realpath(gd) == os.path.realpath(os.path.join(repo, ".git")), gd)
    sd = m.store_dir(wt)
    case("store_dir is <git common dir>/sdr and is not created", sd == os.path.join(gd, "sdr") and not os.path.exists(sd), sd)
    os.makedirs(os.path.join(tmp, "plain"), exist_ok=True)
    case("git_dir outside a repository is exit 2 'not a git repository' (lane H reads that phrase)",
         exit2(m, m.git_dir, os.path.join(tmp, "plain"), says="not a git repository") is not None)
    case("main_branch and main_ref name the main branch", m.main_branch(repo) == "main" and m.main_ref(repo) == "refs/heads/main")
    with open(os.path.join(repo, "docs", "process", "pipeline.json"), "w") as f:
        f.write('{"gate": "edited-in-the-work-tree"}')
    case("config is main's committed copy, never the work tree's", m.config(repo).get("gate") == "committed-gate")
    m.git(repo, "checkout", "-q", "--", "docs/process/pipeline.json")
    m.git(repo, "checkout", "-q", "-b", "feature")
    with open(os.path.join(repo, "docs", "process", "pipeline.json"), "w") as f:
        f.write('{"gate": "committed-on-the-feature-branch"}')
    m.git(repo, "add", "-A")
    m.git(repo, *ident, "commit", "-q", "-m", "feature edit")
    case("config is MAIN's copy, not HEAD's, when HEAD is another branch that committed a different one",
         m.gitq(repo, "rev-parse", "--abbrev-ref", "HEAD") == "feature" and m.config(repo).get("gate") == "committed-gate", str(m.config(repo)))
    m.git(repo, "checkout", "-q", "main")
    os.remove(os.path.join(repo, "docs", "process", "pipeline.json"))
    m.git(repo, "rm", "-q", "--cached", "docs/process/pipeline.json")
    m.git(repo, *ident, "commit", "-q", "-m", "drop")
    case("config is {} when main has no pipeline.json", m.config(repo) == {})


def _json_cases(m, tmp):
    os.makedirs(os.path.join(tmp, "out"))  # write_atomic is not specified to create the directory: the caller does
    p = os.path.join(tmp, "out", "rec.json")
    m.write_json(p, {"b": 1, "a": [1, 2]})
    case("write_json then read_json round-trips", m.read_json(p) == {"b": 1, "a": [1, 2]})
    case("write_json writes canonical(obj) + a newline, and leaves no temp file", open(p, encoding="utf-8").read() == '{"a":[1,2],"b":1}\n'
         and os.listdir(os.path.join(tmp, "out")) == ["rec.json"], repr(open(p, encoding="utf-8").read()) + str(os.listdir(os.path.join(tmp, "out"))))
    q = os.path.join(tmp, "out", "bytes.bin")
    m.write_atomic(q, b"\x00\xffraw")
    m.write_atomic(q, "text")
    case("write_atomic takes bytes or str and replaces the file", open(q, "rb").read() == b"text")
    os.makedirs(os.path.join(tmp, "out", "adir"))
    failed = raises(OSError, m.write_atomic, os.path.join(tmp, "out", "adir"), "x")
    case("write_atomic that fails leaves the target as it was and no temp file beside it", failed is not None
         and sorted(os.listdir(os.path.join(tmp, "out"))) == ["adir", "bytes.bin", "rec.json"], str(sorted(os.listdir(os.path.join(tmp, "out")))))
    case("read_json of an absent file is None, or the `default` it is given", m.read_json(os.path.join(tmp, "absent.json")) is None
         and m.read_json(os.path.join(tmp, "absent.json"), {"d": 1}) == {"d": 1} and m.read_json(os.path.join(tmp, "absent.json"), default=[]) == [])
    bad = os.path.join(tmp, "bad.json")
    with open(bad, "w") as f:
        f.write("{not json")
    case("read_json of a corrupt file is exit 2 naming the file (never None, never the default)", exit2(m, m.read_json, bad, says=bad) is not None
         and exit2(m, m.read_json, bad, {"d": 1}, says=bad) is not None)
    c = m.canonical({"b": 1, "a": 2})
    case("canonical is key-order independent", c == m.canonical({"a": 2, "b": 1}))
    case("canonical is sorted, compact and does not escape non-ASCII (ensure_ascii=False)",
         m.canonical({"b": [1, 2], "a": "\u00e9\u4e2d"}) == '{"a":"\u00e9\u4e2d","b":[1,2]}', repr(m.canonical({"b": [1, 2], "a": "\u00e9\u4e2d"})))


def _run_cases(m, tmp, enf):
    log = os.path.join(tmp, "run.log")
    env = dict(os.environ)
    r = m.run_capped("echo hello; exit 0", tmp, env, None, 20, log)
    keys = {"rc", "reading", "durationS", "timedOut", "peakRssKiB", "load", "logBytes"}
    case("run_capped returns the seven keys", keys <= set(r), str(sorted(r)))
    case("run_capped: success is rc 0, code 0, output only in the log file",
         r["rc"] == 0 and r["reading"].code == 0 and not r["timedOut"] and r["logBytes"] == 6
         and open(log).read() == "hello\n", str(r))
    case("run_capped: durationS is a monotonic float and load is [before, after]",
         isinstance(r["durationS"], float) and r["durationS"] >= 0 and len(r["load"]) == 2)
    case("run_capped: peakRssKiB is an int or None", r["peakRssKiB"] is None or isinstance(r["peakRssKiB"], int))
    r = m.run_capped("exit 3", tmp, env, None, 20, log)
    case("run_capped: a non-zero exit is rc 3, code 1", r["rc"] == 3 and r["reading"].code == 1)
    r = m.run_capped("kill -9 $$", tmp, env, None, 20, log)
    case("run_capped: a command that kills itself is code 2 'killed', not 1", r["reading"].code == 2 and "killed" in r["reading"].reason, str(r["rc"]))
    r = m.run_capped("kill -15 $$", tmp, env, None, 20, log)
    case("run_capped: a SIGTERM with NO cap is rc -15, code 2 'killed' too (every signal death is infrastructure)",
         r["rc"] == -15 and r["reading"].code == 2 and "killed" in r["reading"].reason and not r["timedOut"], str((r["rc"], r["reading"])))
    pidfile = os.path.join(tmp, "child.pid")
    t = time.monotonic()
    r = m.run_capped("sleep 60 & echo $! > %s; wait" % pidfile, tmp, env, None, 1, log)
    took = time.monotonic() - t
    case("run_capped: a timeout sets timedOut, reads as killed and returns promptly",
         r["timedOut"] and r["reading"].code == 2 and took < 15, "%s %.1fs" % (r["timedOut"], took))
    child = int(open(pidfile).read().strip()) if os.path.exists(pidfile) else 0
    for _i in range(100):  # up to 5 s for the group's death to be seen: a fixed 0.3 s failed once under load
        if child <= 0 or not alive(child):
            break
        time.sleep(0.05)
    case("run_capped: a timeout leaves no process of the group alive", child > 0 and not alive(child), "child %s" % child)
    held_open, writer = os.pipe()  # a stdin that never reaches EOF: only a child given /dev/null gets past `cat`
    saved_fd0 = os.dup(0)
    os.dup2(held_open, 0)
    try:
        t0 = time.monotonic()
        r = m.run_capped("cat > /dev/null", tmp, env, None, 4, log)
        took_cat = time.monotonic() - t0
    finally:
        os.dup2(saved_fd0, 0)
        os.close(saved_fd0)
        os.close(held_open)
        os.close(writer)
    case("run_capped: the command's stdin is /dev/null (a `cat` ends at once, not at the timeout)", r["rc"] == 0 and not r["timedOut"] and took_cat < 3,
         "rc %s timedOut %s %.1fs" % (r["rc"], r["timedOut"], took_cat))
    pidfile2 = os.path.join(tmp, "orphan.pid")
    r = m.run_capped("sleep 30 & echo $! > %s" % pidfile2, tmp, env, None, 20, log)
    orphan = int(open(pidfile2).read().strip()) if os.path.exists(pidfile2) else 0
    for _i in range(20):
        if not alive(orphan):
            break
        time.sleep(0.05)
    case("run_capped: a process the command left running after a NORMAL exit does not outlive the call (the group is killed)",
         r["rc"] == 0 and orphan > 0 and not alive(orphan), "orphan %s" % orphan)
    if orphan > 0 and alive(orphan):
        os.kill(orphan, 9)
    pidfile3 = os.path.join(tmp, "exc.pid")
    import signal as _signal

    def boom(_sig, _frm):
        raise KeyboardInterrupt
    old = _signal.signal(_signal.SIGALRM, boom)
    main_id = threading.get_ident()
    stop_poking = threading.Event()

    def poke():
        """The interrupt lands only once the command has started (its pid file exists) AND the caller is waiting for it (a frame named wait_child is on the main
        thread's stack): a timer would land inside Popen on a loaded machine, where there is no group to kill yet, and a loaded machine is not the thing tested."""
        while not stop_poking.is_set():
            f = sys._current_frames().get(main_id)
            waiting = False
            while f is not None:
                if f.f_code.co_name == "wait_child":
                    waiting = True
                    break
                f = f.f_back
            if waiting and os.path.exists(pidfile3) and open(pidfile3).read().strip():
                os.kill(os.getpid(), _signal.SIGALRM)
                return
            time.sleep(0.02)
    poker = threading.Thread(target=poke, daemon=True)
    poker.start()
    try:
        m.run_capped("sleep 30 & echo $! > %s; wait" % pidfile3, tmp, env, None, 60, log)
        interrupted = False
    except KeyboardInterrupt:
        interrupted = True
    finally:
        stop_poking.set()
        poker.join(10)
        _signal.signal(_signal.SIGALRM, old)
    held = int(open(pidfile3).read().strip()) if os.path.exists(pidfile3) else 0
    for _i in range(100):
        if held <= 0 or not alive(held):
            break
        time.sleep(0.05)
    case("run_capped: an exception raised in the caller while the command runs kills the command's group before it propagates",
         interrupted and held > 0 and not alive(held), "interrupted %s child %s" % (interrupted, held))
    if held > 0 and alive(held):
        os.kill(held, 9)
    case("run_capped: it writes no verdict or history file in the working directory", sorted(os.listdir(tmp)).count("verdicts") == 0)
    if enf:
        prog = "b = bytearray(300 * 2**20); b[::4096] = b'1' * (len(b) // 4096)"
        r = m.run_capped("python3 -c \"%s\"" % prog, tmp, env, "64M", 30, log)
        case("run_capped: a 300 MB allocation under cap 64M is code 2 'killed' (rc %s)" % r["rc"],
             r["reading"].code == 2 and "killed" in r["reading"].reason, "code %s reason %s rc %s" % (r["reading"].code, r["reading"].reason, r["rc"]))
    else:
        not_executed("run_capped: a 300 MB allocation under cap 64M is killed", "find_enforcer() is None here")
    e = raises((ValueError, RuntimeError), m.run_capped, "true", tmp, env, "bogus", 5, log)
    case("run_capped: a malformed cap is refused, never run uncapped", e is not None)


def lock_cases(m, tmp):
    """`lock`: exclusive between processes (a second process does not get it while the first holds it, and waits instead of refusing), released on exit of the
    block, and `lock_wait` honours the SDR_LOCK_WAIT_S override. Used by gate-facts `main-record` so that two writers never lower the baseline."""
    import subprocess
    path = os.path.join(tmp, "lockdir", "x.lock")
    child = ("import sys; sys.dont_write_bytecode = True; sys.path.insert(0, sys.argv[1]); import sdrlib\n"
             "try:\n    with sdrlib.lock(sys.argv[2], float(sys.argv[3])):\n        print('got')\nexcept sdrlib.SdrExit as e:\n    print('exit', e.code, e.state)\n")
    def second(wait):
        r = subprocess.run([sys.executable, "-I", "-c", child, os.path.dirname(os.path.abspath(m.__file__)), path, str(wait)], capture_output=True, text=True, timeout=10)
        return r.stdout.strip()
    with m.lock(path, 5):
        held = second(0.3)
    case("lock: a second process cannot take a held lock: exit 2, state lock-timeout", held == "exit 2 lock-timeout", held)
    case("lock: it is free again when the block ends", second(0.3) == "got")
    old = os.environ.get("SDR_LOCK_WAIT_S")
    try:
        os.environ["SDR_LOCK_WAIT_S"] = "7"
        ok7 = m.lock_wait() == 7.0
        os.environ["SDR_LOCK_WAIT_S"] = "nan"
        bad = exit2(m, m.lock_wait)
    finally:
        os.environ.pop("SDR_LOCK_WAIT_S", None)
        if old is not None:
            os.environ["SDR_LOCK_WAIT_S"] = old
    d = os.path.join(tmp, "lockdir")
    case("fsync_dir: a directory is synced without an exception, a missing one is an OSError", raises(OSError, m.fsync_dir, os.path.join(tmp, "absent-dir")) is not None
         and raises(OSError, m.fsync_dir, d) is None)
    case("lock_wait: SDR_LOCK_WAIT_S is honoured and a malformed one is exit 2", ok7 and bad is not None)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    own_scripts = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
    ap.add_argument("--kernel-dir", default=own_scripts,
                    help="the library the contract exercises; when it is a stub (not the real library) it is also the stub the behaviour block compares with the real one")
    ap.add_argument("--scripts-dir", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."),
                    help="where the hardware scripts are, scanned for the sdrlib names they use")
    a = ap.parse_args()
    sys.dont_write_bytecode = True
    sys.path.insert(0, os.path.abspath(a.kernel_dir))
    try:
        m = importlib.import_module("sdrlib")
    except Exception as exc:
        print("cannot import sdrlib from %s: %s" % (a.kernel_dir, exc))
        print("kernel-contract: cannot import sdrlib")
        return 2
    tmp = tempfile.mkdtemp(prefix="kernel-contract-")
    try:
        used_names_case(m, a.scripts_dir)
        stub_path = stub_under_test(a.kernel_dir, a.scripts_dir, own_scripts)
        stub_drift_case(a.scripts_dir, stub_path)
        stub_selection_case(tmp)
        if names_case(m, a.scripts_dir):
            behaviour_cases(os.path.join(a.scripts_dir, "sdrlib.py"), stub_path, a.scripts_dir, tmp)
            run_cases(m, tmp)
            lock_cases(m, tmp)
    except (Exception, SystemExit) as exc:  # a missing or wrongly-shaped name, or an exit from inside the library, is a failed case, not a crash or a silent 0
        case("the contract runs to the end without an exception", False, "%s: %s" % (type(exc).__name__, exc))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    failed = sum(1 for _n, s in RESULTS if s == "FAIL")
    skipped = sum(1 for _n, s in RESULTS if s == "skip")
    print("kernel-contract: %d failed, %d not executed" % (failed, skipped))
    return 1 if failed else (2 if skipped else 0)


if __name__ == "__main__":
    with sdrlib.git_isolation():  # its repositories are its own, whatever the caller's GIT_* and TMPDIR are
        sys.exit(main())
