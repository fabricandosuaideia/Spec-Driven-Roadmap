#!/usr/bin/env python3
"""Reads this machine and proposes worker, memory-cap and lane figures, every one marked UNMEASURED (or MEASURED by sweep, when a bench-workers sweep on this machine and gate exists) until the owner confirms.

    hardware-probe.py read [--json] [--proc-root DIR] [--sys-root DIR]   what this machine reports; nothing is guessed
    hardware-probe.py [propose] --root R [--json]                        suggested figures, each UNMEASURED or MEASURED by sweep
    hardware-probe.py record --root R                                    keep the confirmed machine's fingerprint
    hardware-probe.py check --root R                                     is the confirmed hardware still this machine
    hardware-probe.py --selftest

`read` reports what /proc and /sys say, one source per line. A source that cannot be read prints `not measured (<reason>)`; it is never
filled with a default. `memory total` is what this system sees: the installed RAM is not visible to this script.

Exit codes: 0 pass, 1 refused or asking is owed, 2 could not decide (an incomplete reading, a usage error), never read as a pass.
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
import errno
import hashlib
import io
import json
import math
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile

NAME = "hardware-probe"
SUBCOMMANDS = ["read", "propose", "record", "check"]
LABELS = ["cpus", "cpu quota", "memory total", "memory available", "swap total", "memory limit", "load", "pressure cpu",
          "pressure memory", "pressure io", "platform"]
WSL_KEYS = ("memory", "swap", "processors")
RECORD = "hardware.json"
WORKERS_RECORD = "workers.json"
STATUSES = ("proposed", "confirmed", "declined")
KEY_FIELDS = ("status", "workers", "isolation", "memCap", "killedAs")
CAP_ROLES = ("gate", "barrier", "mutant", "setup")
DRIFT_KIB = 1 << 20  # TARGET, not measured: a machine whose memory total moves by less than 1 GiB is the same machine
SIZE_UNITS = {"": 1, "K": 1 << 10, "M": 1 << 20, "G": 1 << 30, "T": 1 << 40}
MARKERS = ("UNMEASURED", "MEASURED by sweep")
QUESTIONS = [
    ("a", "May the skill read your computer's processors, memory and load when you set up a project, and show suggested numbers for how "
          "many tests run at once, how much memory each kind of run may use, and how many features run at a time, every number marked "
          "\"not measured\" until you confirm it?", "yes"),
    ("b", "Should the skill offer a timing test on your machine to choose the number of parallel test workers? It runs the whole suite "
          "several times, and only when you type the confirmation yourself in your own terminal.", "offered, never started by the skill"),
    ("c", "Only if this is WSL: where is your Windows .wslconfig? The skill never searches for it; you give the path, type the three "
          "values, or skip.", "ask, never search"),
    ("d", "If a memory limit stops a correct test run, the skill reads it as a machine problem, not a failed feature; do you want to be "
          "able to overrule that (hardware.killedAs: red)?", "infrastructure, overridable"),
    ("e", "Your measuring script bench-gate.py today suggests nothing and writes nothing. Do you accept that it prints the gate's own "
          "time and a verdict against a threshold you give, while worker suggestions live in separate scripts (hardware-probe.py, "
          "bench-workers.py)?", "separate scripts; bench-gate stays measuring-only"),
    ("f", "Should the chosen numbers be kept in the project settings that only you change, with the record of which computer they were "
          "chosen for kept only on that computer (inside the git directory, never committed), so another computer or clone asks again?",
     "yes"),
]
NO_LIMIT_BYTES = 1 << 60  # a cgroup v1 "unlimited" memory limit is a number near 2**63
PLATFORM = sys.platform   # read by read_machine and parse_platform (addendum E.2): the selftest sets it to "linux" around its fixture trees, so they read the same on every OS


def nm(reason, incomplete=False):
    """Not measured. `incomplete` is for a source that EXISTS and cannot be read as what it must hold: that is not "this machine has no such
    thing", and a reading with one is exit 2, never a pass."""
    return {"measured": False, "reason": reason, "incomplete": True} if incomplete else {"measured": False, "reason": reason}


def ok(value, text):
    return {"measured": True, "value": value, "text": text}


READ_LIMIT = 1 << 20   # the most read_file returns: no file this script reads is longer, and a hostile one is not read whole


def open_plain(path):
    """The file opened for reading without blocking, or OSError when it is not a regular file. A FIFO opened the ordinary way waits for a writer
    that never comes (a hang); a directory or a device is not a file this script may read."""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0))
    try:
        mode = os.fstat(fd).st_mode
        if stat.S_ISDIR(mode):
            raise IsADirectoryError(errno.EISDIR, os.strerror(errno.EISDIR), path)
        if not stat.S_ISREG(mode):
            raise OSError(errno.EINVAL, "not a regular file", path)
        return os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise


def read_file(path):
    with open_plain(path) as f:
        return f.read(READ_LIMIT).decode("utf-8", "replace")


def why(exc):
    return "unreadable: %s" % (getattr(exc, "strerror", None) or exc)


class Unreadable(Exception):
    """A kernel file that exists and cannot be read as the one number (or two) it must hold."""


NUM = re.compile(r"[0-9]{1,19}")       # a kernel counter: ASCII digits only, 19 at most (2**63 has 19), so no 26-digit value, no sign, no exponent
LOAD = re.compile(r"[0-9]{1,6}(?:\.[0-9]{1,4})?")


def read_bytes(path):
    with open_plain(path) as f:
        return f.read(129)


def read_kernel_text(path):
    """-> the file's text, or None when the file is ABSENT (ENOENT: this level has no such file). Every other failure (a directory, a loop of
    symlinks, no permission, bytes that are not ASCII, a file that is too long to be one number) raises Unreadable."""
    try:
        raw = read_bytes(path)
    except FileNotFoundError:
        return None
    except OSError as e:
        raise Unreadable("%s: %s" % (os.path.basename(path), getattr(e, "strerror", None) or e))
    if len(raw) > 128:
        raise Unreadable("%s: far longer than a limit file" % os.path.basename(path))
    try:
        return raw.decode("ascii")
    except UnicodeDecodeError:
        raise Unreadable("%s: not text" % os.path.basename(path))


def count_or_none(tok, name, unlimited=("max",)):
    """One counter: None for an `unlimited` word, else a whole number above 0. Unreadable for anything else (nan, inf, -5, 0, 1e30, 26 digits)."""
    if tok in unlimited:
        return None
    if NUM.fullmatch(tok) is None or int(tok) <= 0:
        raise Unreadable("%s: %r is not a whole number above 0" % (name, tok[:30]))
    return int(tok)


# ---------------------------------------------------------------- one pure parser per source

def cpu_sources():
    """-> (the CPUs this process may run on (its affinity) or None, the machine's thread count or None). The ONE place the CPU numbers are read from the
    host: a selftest replaces this function, so that no case depends on how many CPUs the machine running the selftest has."""
    try:
        aff = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        aff = None
    return aff, os.cpu_count()


REAL_CPU_SOURCES = cpu_sources  # the selftest swaps `cpu_sources` for a stub and keeps the host's reader here


def parse_cpus():
    aff, cnt = cpu_sources()
    n = aff or cnt
    if not n:
        return nm("the platform does not report a CPU count")
    text = "%d" % n
    if aff and cnt and aff != cnt:
        text += " usable (affinity %d, cpu_count %d)" % (aff, cnt)
    return ok(n, text)


def parse_meminfo(proc):
    """-> {field: reading} for MemTotal, MemAvailable, SwapTotal (kB)."""
    out = {}
    try:
        text = read_file(os.path.join(proc, "meminfo"))
    except OSError as e:
        return {k: nm(why(e)) for k in ("MemTotal", "MemAvailable", "SwapTotal")}
    for key in ("MemTotal", "MemAvailable", "SwapTotal"):
        m = re.search(r"^%s:[ \t]+([0-9]{1,19})[ \t]*kB[ \t]*$" % key, text, re.M)
        if m and (int(m.group(1)) > 0 or key != "MemTotal"):  # a machine with no memory is a broken file, not a machine
            kib = int(m.group(1))
            out[key] = ok(kib, "%d kB (%.1f GiB)" % (kib, kib / 1048576.0))
        elif re.search(r"^%s:" % key, text, re.M):
            out[key] = nm("unparseable (%s is not a whole number of kB above 0)" % key if key == "MemTotal" else "unparseable", True)
        else:
            out[key] = nm("absent from meminfo" if re.search(r"^\w+:\s+\d+", text, re.M) else "unparseable")
    return out


# ASCII only (re.ASCII: `\s` is not a no-break space and `\d` is not an Arabic-Indic digit, which Python's float() and int() would also read) and fullmatch
NUMBER_PART = r"[0-9]+(?:\.[0-9]+)?"
PRESSURE_LINE = re.compile(r"(some|full)[ \t]+avg10=(%s)[ \t]+avg60=(%s)[ \t]+avg300=(%s)[ \t]+total=([0-9]+)[ \t]*" % ((NUMBER_PART,) * 3), re.ASCII)


def parse_pressure(proc, kind):
    path = os.path.join(proc, "pressure", kind)
    try:
        text = read_file(path)
    except OSError as e:
        return nm(why(e))
    lines = {}
    for ln in text.splitlines():
        m = PRESSURE_LINE.fullmatch(ln)
        if m:
            lines[m.group(1)] = "%s avg10=%s avg60=%s avg300=%s total=%s" % m.groups()
    if "some" not in lines:
        return nm("unparseable")
    shown = "; ".join(lines[k] for k in ("some", "full") if k in lines)  # a missing `full` line for cpu is normal
    return ok(lines["some"], shown)


def parse_loadavg(proc):
    try:
        parts = read_file(os.path.join(proc, "loadavg")).split()
    except OSError as e:
        return nm(why(e))
    if len(parts) < 3 or any(LOAD.fullmatch(x) is None for x in parts[:3]):  # not nan, inf, a sign, an exponent or a thousand digits
        return nm("unparseable (the first three fields are not load averages)", True)
    return ok(float(parts[0]), "%s %s %s (1, 5, 15 minutes)" % tuple(parts[:3]))


def cgroup_layout(proc):
    """('v2', '/a/b') or ('v1', {'cpu': '/x', 'memory': '/y'}); raises OSError."""
    text = read_file(os.path.join(proc, "self", "cgroup"))
    v1 = {}
    for ln in text.splitlines():
        parts = ln.split(":", 2)
        if len(parts) != 3:
            continue
        if parts[0] == "0" and parts[1] == "":
            return "v2", parts[2] or "/"
        for ctl in parts[1].split(","):
            v1[ctl] = parts[2] or "/"
    return "v1", v1


def ancestors(path):
    """'/a/b' -> ['/a/b', '/a', '/'] (the leaf first)."""
    parts = [p for p in path.split("/") if p]
    return ["/" + "/".join(parts[:i]) if i else "/" for i in range(len(parts), -1, -1)]


def level_value(base, kind, v2):
    """The limit one cgroup level sets, from the files in `base`: (False, None) when the level has no file, (True, None) for no limit at this
    level, (True, number) for a limit (bytes for memory, cpus for cpu). Unreadable when a file is there and is not one."""
    if v2:
        text = read_kernel_text(os.path.join(base, "cpu.max" if kind == "cpu" else "memory.max"))
        if text is None:
            return False, None
        raw = text.split()
        if kind == "cpu":
            if len(raw) != 2:
                raise Unreadable("cpu.max: expected `<quota|max> <period>`")
            quota, period = count_or_none(raw[0], "cpu.max quota"), count_or_none(raw[1], "cpu.max period", ())
            return True, None if quota is None else quota / float(period)
        if len(raw) != 1:
            raise Unreadable("memory.max: expected one value")
        return True, count_or_none(raw[0], "memory.max")
    if kind == "cpu":
        qt = read_kernel_text(os.path.join(base, "cpu.cfs_quota_us"))
        pt = read_kernel_text(os.path.join(base, "cpu.cfs_period_us"))
        if qt is None or pt is None:
            return False, None
        quota, period = count_or_none(qt.strip(), "cpu.cfs_quota_us", ("-1",)), count_or_none(pt.strip(), "cpu.cfs_period_us", ())
        return True, None if quota is None else quota / float(period)
    text = read_kernel_text(os.path.join(base, "memory.limit_in_bytes"))
    if text is None:
        return False, None
    val = count_or_none(text.strip(), "memory.limit_in_bytes")
    return True, None if val >= NO_LIMIT_BYTES else val


def level_files(sysroot, layout, kind):
    """-> [(cgroup path, limit or None for no limit)] from the leaf up; a level with no file (ENOENT) is skipped. Unreadable for a file that is
    there and cannot be read: it is never read as `no limit`."""
    ver, where = layout
    rows = []
    for path in ancestors(where if ver == "v2" else where.get("cpu" if kind == "cpu" else "memory", "/")):
        if ver == "v2":
            base = os.path.join(sysroot, "fs", "cgroup", path.lstrip("/"))
        else:
            base = os.path.join(sysroot, "fs", "cgroup", "cpu" if kind == "cpu" else "memory", path.lstrip("/"))
        present, val = level_value(base, kind, ver == "v2")
        if present:
            rows.append((path, val))
    return rows


def parse_cgroup(proc, sysroot, kind):
    try:
        layout = cgroup_layout(proc)
    except FileNotFoundError as e:
        return nm(why(e))
    except OSError as e:
        return nm("unparseable: %s" % why(e), True)
    where = layout[1] if layout[0] == "v2" else " ".join(layout[1].values())
    if any(part in (".", "..") for part in re.split(r"[/ ]", where)):  # a cgroup path may not climb out of the cgroup tree
        return nm("unparseable: the cgroup path %r climbs out of the cgroup tree" % where[:60], True)
    try:
        rows = level_files(sysroot, layout, kind)
    except Unreadable as e:
        return nm("unparseable: %s" % e, True)
    if not rows:
        return nm("no %s limit file found for this process's cgroup under %s" % ("cpu" if kind == "cpu" else "memory", sysroot))
    limits = [(v, p) for p, v in rows if v is not None]
    if not limits:
        return ok("no limit", "no limit")
    v, p = min(limits)  # the effective limit is the smallest of the levels
    if kind == "cpu":
        return ok(v, "%.2f cpus (set at cgroup %s)" % (v, p))
    return ok(int(v), "%d bytes (%.1f GiB, set at cgroup %s)" % (v, v / 2.0 ** 30, p))


def parse_platform(proc):
    if not PLATFORM.startswith("linux"):
        if PLATFORM == "win32":  # native Windows: the memory total is read too (windows_memory)
            return ok("not linux", "not linux (native Windows): nothing but cpus and the memory total can be read")
        return ok("not linux", "not linux: nothing but cpus can be read")
    try:
        rel = read_file(os.path.join(proc, "sys", "kernel", "osrelease")).strip().lower()
    except OSError:
        rel = None
    if (rel is not None and "microsoft" in rel) or os.environ.get("WSL_DISTRO_NAME"):
        wsl = "yes"
    elif rel is None:
        wsl = "unknown"
    else:
        wsl = "no"
    return ok("linux wsl=%s" % wsl, "linux; wsl: %s" % wsl)


def windows_memory():
    """{field: reading} for native Windows, where there is no meminfo: MemTotal from sdrlib.physical_memory_bytes (GlobalMemoryStatusEx there), in kB like
    meminfo's; MemAvailable and SwapTotal are not read. A count that cannot be read is not measured, never a default."""
    out = {k: nm("not read on native Windows") for k in ("MemAvailable", "SwapTotal")}
    total = sdrlib.physical_memory_bytes()
    if not isinstance(total, int) or isinstance(total, bool) or total <= 0:
        out["MemTotal"] = nm("unreadable: the platform gave no physical memory count")
    else:
        kib = total // 1024
        out["MemTotal"] = ok(kib, "%d kB (%.1f GiB)" % (kib, kib / 1048576.0))
    return out


def read_machine(proc="/proc", sysroot="/sys"):
    """-> ordered {label: reading}. Every source is a value or nm(reason)."""
    linux = PLATFORM.startswith("linux")
    mem = parse_meminfo(proc) if linux else {k: nm("not linux") for k in ("MemTotal", "MemAvailable", "SwapTotal")}
    if PLATFORM == "win32":  # native Windows (memo 2.4): the memory total from the platform's own count; cpus come from os.cpu_count (parse_cpus)
        mem = windows_memory()
    r = {"cpus": parse_cpus()}
    r["cpu quota"] = parse_cgroup(proc, sysroot, "cpu") if linux else nm("not linux")
    r["memory total"] = mem["MemTotal"]
    if r["memory total"]["measured"]:
        r["memory total"]["text"] += " as this system sees it; installed RAM is not visible to this script"
    r["memory available"] = mem["MemAvailable"]
    r["swap total"] = mem["SwapTotal"]
    r["memory limit"] = parse_cgroup(proc, sysroot, "memory") if linux else nm("not linux")
    r["load"] = parse_loadavg(proc) if linux else nm("not linux")
    for k in ("cpu", "memory", "io"):
        r["pressure " + k] = parse_pressure(proc, k) if linux else nm("not linux")
    r["platform"] = parse_platform(proc)
    return r


def parse_wslconfig_text(text):
    """INI text -> {key: value} of the `wsl2` section, keys lower-cased and limited to WSL_KEYS. A BOM, CRLF and comments are tolerated."""
    out = {}
    section = None
    for ln in text.lstrip("\ufeff").splitlines():
        ln = ln.strip()
        if not ln or ln[0] in "#;":
            continue
        if ln.startswith("[") and ln.endswith("]"):
            section = ln[1:-1].strip().lower()
            continue
        if section == "wsl2" and "=" in ln:
            k, v = ln.split("=", 1)
            k = k.strip().lower()
            if k in WSL_KEYS and v.strip():
                out[k] = v.strip()
    return out


def read_wslconfig_file(path):
    """-> (values, None) or (None, reason). Only the one file the owner named; the file is never looked for."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        return None, why(e)
    enc = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8"
    try:
        return parse_wslconfig_text(raw.decode(enc, errors="replace")), None
    except ValueError as e:
        return None, "unparseable: %s" % e


def parse_wsl_values(text):
    """`memory=110GB,swap=320GB,processors=` -> {memory, swap}; an empty value is not set. ValueError for an unknown key."""
    out = {}
    for part in [x for x in text.split(",") if x.strip()]:
        k, _eq, v = part.partition("=")
        k = k.strip().lower()
        if k not in WSL_KEYS:
            raise ValueError("unknown key %r (allowed: %s)" % (k, ", ".join(WSL_KEYS)))
        if v.strip():
            out[k] = v.strip()
    return out


def wsl_section(a, r):
    """-> {"state", "values", "lines"}: what to say about the Windows .wslconfig. It is read only from a path or values the owner gave."""
    plat = r["platform"]["value"] if r["platform"]["measured"] else ""
    if "wsl=yes" not in str(plat):
        return {"state": "not applicable", "values": {}, "lines": ["%-18s not applicable" % "wslconfig"]}
    values, lines, state = {}, [], "not read"
    if a.wslconfig:
        got, reason = read_wslconfig_file(a.wslconfig)
        if got is None:
            lines.append("%-18s not read: %s" % ("wslconfig", reason))
        else:
            values.update(got)
            state = "from file"
            lines.append("%-18s %s (from %s)" % ("wslconfig", " ".join("%s=%s" % kv for kv in sorted(got.items())) or "no wsl2 keys", a.wslconfig))
    if a.wslconfig_values is not None:
        stated = parse_wsl_values(a.wslconfig_values)
        values.update(stated)
        state = "owner-stated"
        lines.append("%-18s %s (owner-stated)" % ("wslconfig", " ".join("%s=%s" % kv for kv in sorted(stated.items())) or "nothing set"))
    if not a.wslconfig and a.wslconfig_values is None:
        lines.append("%-18s not read: it is on the Windows side and is never searched; give --wslconfig <path> or "
                     "--wslconfig-values (processors, memory, swap)" % "wslconfig")
    if "memory" in values:
        seen = r["memory total"]["text"].split(" as this system")[0] if r["memory total"]["measured"] else "not measured"
        lines.append("%-18s %s against memory total %s: informational" % ("wsl memory limit", values["memory"], seen))
    return {"state": state, "values": values, "lines": lines}


def forbidden_in_code(src):
    """Names this script's CODE (by ast: not comments, not docstrings) uses to go looking for a file on the Windows side. Built at
    run time so that this source does not contain them either."""
    bad_text = ["/mnt/" + "c", "Us" + "ers", "os." + "walk", "gl" + "ob"]
    bad_name = {"wa" + "lk", "gl" + "ob", "scand" + "ir", "iglo" + "b"}
    tree = ast.parse(src)
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                docs.add(id(first.value))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            found += [w for w in bad_text if w in node.value]
        elif isinstance(node, ast.Name) and node.id in bad_name:
            found.append(node.id)
        elif isinstance(node, ast.Attribute) and node.attr in bad_name:
            if node.attr != "wa" + "lk" or (isinstance(node.value, ast.Name) and node.value.id == "os"):  # ast has a walk of its own
                found.append(node.attr)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            mods = [al.name for al in node.names] + ([node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
            found += [m for m in mods if m.split(".")[0] in bad_name]
    return found


# ---------------------------------------------------------------- the hardware key, the fingerprint, the record

CAP_SIZE = re.compile(r"([0-9]+(?:\.[0-9]+)?)([KMGT]?)")  # fullmatch only: `$` accepts a trailing newline and `\d` accepts Arabic-Indic digits


def cap_ok(v):
    """A size such as 512M or 4G: ASCII digits, the whole string, and a value above 0 (`0` and `0G` are not a cap)."""
    m = CAP_SIZE.fullmatch(v) if isinstance(v, str) else None
    return m is not None and float(m.group(1)) > 0


def size_bytes(v):
    """'2G' -> bytes (K, M, G, T are powers of 1024); None for 'none' or a malformed size."""
    if not cap_ok(v):
        return None
    unit = v[-1] if v[-1] in "KMGT" else ""
    return float(v[:len(v) - len(unit)]) * SIZE_UNITS[unit]


def is_whole(v):
    return isinstance(v, int) and not isinstance(v, bool)


def hardware_key_problems(hw, peak_kib=None, fp=None):
    """The ONE validator of pipeline.json's `hardware` key (lane P imports it). -> [problem text]; no problems -> [].

    `peak_kib` is the peak resident set a sweep recorded for this machine and gate command, if any: a gate cap below it is a problem
    (the recorded peak is a lower bound of what the gate needs). `fp` is this machine's fingerprint (`fingerprint()`), when the caller has read it: with it, a
    worker count above the CPUs this process may really use, and a memory cap above the memory it may really use, are problems too (a key judged without a
    machine cannot say either). Nothing here trusts a type: a list, a bool or a NaN is a problem."""
    if not isinstance(hw, dict):
        return ["hardware: must be an object, not %s" % type(hw).__name__]
    out = []
    for k in sorted(hw):
        if k not in KEY_FIELDS:
            out.append("hardware.%s: unknown key (a setting that does nothing is how it gets trusted)" % k)
    st = hw.get("status")
    if st not in STATUSES:
        out.append("hardware.status: must be one of %s, not %r" % ("|".join(STATUSES), st))
    w = hw.get("workers", "default")
    if not (w == "default" or (is_whole(w) and w > 0)):
        out.append("hardware.workers: must be a positive whole number or \"default\", not %r" % (w,))
    iso = hw.get("isolation", "none")
    if iso not in ("none", "per-worker"):
        out.append("hardware.isolation: must be none or per-worker, not %r" % (iso,))
    if is_whole(w) and w > 1 and iso == "none":
        out.append("hardware.workers: %d workers are declared but nothing isolates a database, port, Redis index or temp directory "
                   "per worker (isolation is none)" % w)
    cpus = effective_cpus(fp) if fp is not None and is_number(fp.get("cpus")) else None
    if cpus is not None and is_whole(w) and w > cpus:
        out.append("hardware.workers: %d workers are declared but this machine can use only %g CPUs (the smaller of its threads and the cgroup's cpu quota): "
                   "more workers than CPUs only makes the runs wait for each other" % (w, cpus))
    mem_kib = effective_mem_kib(fp) if fp is not None and is_number(fp.get("memTotalKiB")) else None
    ka = hw.get("killedAs", "infrastructure")
    if ka not in ("infrastructure", "red"):
        out.append("hardware.killedAs: must be infrastructure or red, not %r" % (ka,))
    # Only a MISSING memCap is "not set": null, like [], 0 and "", is a problem (5.0.2). sdrlib.hardware, which every runner reads the key through,
    # refuses any memCap that is not an object, so a null one passed here would pass the launch and then refuse every gate-run.
    if "memCap" in hw:
        caps = hw["memCap"]
        if not isinstance(caps, dict):
            out.append("hardware.memCap: must be an object with %s, or left out for no cap, not %s" % (" ".join(CAP_ROLES), json.dumps(caps)))
        else:
            for k in sorted(caps):
                if k not in CAP_ROLES:
                    out.append("hardware.memCap.%s: unknown role (allowed: %s)" % (k, " ".join(CAP_ROLES)))
            for k in CAP_ROLES:
                if k not in caps:
                    out.append("hardware.memCap.%s: missing (a size such as 4G, or none)" % k)
                elif not (caps[k] == "none" or cap_ok(caps[k])):
                    out.append("hardware.memCap.%s: must be a size such as 512M or 4G, or none, not %r" % (k, caps[k]))
            for k in CAP_ROLES:
                size = size_bytes(caps.get(k))
                if mem_kib is not None and size is not None and size > mem_kib * 1024:
                    out.append("hardware.memCap.%s: %s is above the %.1f GiB of memory this machine can use (the smaller of its memory total and the cgroup's "
                               "limit): a cap above the memory there is never reached, so it caps nothing" % (k, caps[k], mem_kib / float(1 << 20)))
            gate = size_bytes(caps.get("gate"))
            if peak_kib is not None and gate is not None and gate < peak_kib * 1024:
                out.append("hardware.memCap.gate: %s is below the peak of %d KiB a sweep recorded for this machine and gate command "
                           "(the recorded peak is a lower bound: the gate needs at least that)" % (caps["gate"], peak_kib))
    return out


def hardware_key_warnings(hw):
    out = []
    if isinstance(hw, dict):
        if hw.get("killedAs") == "red":
            out.append("hardware: killedAs is red, so a run killed by a memory cap now counts as a refusal, not as infrastructure")
        if hw.get("status") == "confirmed" and "memCap" not in hw:
            out.append("hardware: memCap is not set, so runs are UNCAPPED on this machine")
    return out


def fingerprint(r, wsl_values=None):
    """What identifies this machine for the owner's confirmation. The kernel release is NOT in it: it changes at every WSL update."""
    def v(label):
        return r[label]["value"] if r[label]["measured"] else "not measured"
    fp = {"cpus": v("cpus"), "memTotalKiB": v("memory total"), "cpuQuota": v("cpu quota"), "memLimit": v("memory limit")}
    if wsl_values:
        fp["wslconfig"] = dict(wsl_values)
    return fp


def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def effective_cpus(fp):
    """The CPUs this process may really use: the smaller of the thread count and the cgroup's cpu quota (a float; `no limit` leaves the threads)."""
    q = fp.get("cpuQuota")
    return min(float(fp["cpus"]), float(q)) if is_number(q) else float(fp["cpus"])


def effective_mem_kib(fp):
    """The memory this process may really use, in KiB: the smaller of memory total and the cgroup's memory limit."""
    lim = fp.get("memLimit")
    return min(float(fp["memTotalKiB"]), lim / 1024.0) if is_number(lim) else float(fp["memTotalKiB"])


def same_machine(a, b):
    """-> None when the two fingerprints are one machine, else 'field old -> new'. cpus, cpuQuota and memLimit must be equal; memTotalKiB
    may drift by DRIFT_KIB (a TARGET tolerance, not measured: it only exists so that a reboot's small drift is not a new machine)."""
    for k in ("cpus", "cpuQuota", "memLimit"):
        if a.get(k) != b.get(k):
            return "%s %s -> %s" % (k, a.get(k), b.get(k))
    x, y = a.get("memTotalKiB"), b.get("memTotalKiB")
    if not (isinstance(x, (int, float)) and isinstance(y, (int, float))) or abs(x - y) > DRIFT_KIB:
        return "memTotalKiB %s -> %s" % (x, y)
    return None


def key_sha(hw):
    return hashlib.sha256(str(sdrlib.canonical(hw)).encode("utf-8")).hexdigest()


def load_config(a):
    """-> (cfg dict, [info or WARNING lines]). The main branch's committed copy, or the explicit --config file (tests, fixtures)."""
    notes = []
    if a.config:
        try:
            cfg = json.loads(read_file(a.config))
        except (OSError, ValueError) as e:
            raise sdrlib.Cannot("cannot read the config %s: %s" % (a.config, e))
        if not isinstance(cfg, dict):
            raise sdrlib.Cannot("the config %s is not a JSON object" % a.config)
        notes.append("config: %s (explicit, not the main branch's copy)" % a.config)
        if a.root:
            main = sdrlib.config(a.root)
            if main and main != cfg:
                notes.append("WARNING  hardware: the runner reads the main branch's committed copy, which differs from %s; an uncommitted edit "
                             "changes nothing" % a.config)
        return cfg, notes
    cfg = sdrlib.config(a.root or ".")
    notes.append("config: the main branch's committed docs/process/pipeline.json")
    return cfg, notes


def state_path(a, name):
    d = a.state_dir or sdrlib.store_dir(a.root or ".")
    return os.path.join(d, name)


def read_state_json(path):
    """The parsed JSON file at `path`; None when it is absent; exit 2 (SdrExit, naming the file) when it exists and is not a regular file (a directory, a FIFO:
    `open_plain` opens it O_NONBLOCK and judges the open descriptor, so a FIFO never waits for a writer) or cannot be read or parsed."""
    try:
        with open_plain(path) as fh:
            return json.loads(fh.read(READ_LIMIT).decode("utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "%s exists and cannot be read: %s%s" % (path, exc, "; remove or move it (a person decides; nothing here deletes it)" if not isinstance(exc, ValueError) else ""))


def read_record(path):
    """-> dict or None when absent. An unreadable or corrupt record is Cannot naming the file, never 'no record'."""
    try:
        rec = read_state_json(path)
    except sdrlib.SdrExit:  # exit 2 (it raises the base class, not `Cannot`) already names the file
        raise
    except Exception as e:
        raise sdrlib.Cannot("cannot read the record %s: %s" % (path, e))
    if rec is not None and not isinstance(rec, dict):
        raise sdrlib.Cannot("the record %s is not a JSON object" % path)
    return rec


def sweep_peak(a, hw_fp, cfg):
    """The peak KiB a sweep recorded for THIS machine and gate command, or None."""
    rec = read_record(state_path(a, WORKERS_RECORD))
    if not rec or not isinstance(rec.get("fingerprint"), dict):
        return None
    gate = cfg.get("gate") if isinstance(cfg.get("gate"), str) else ""
    if rec.get("gateSha256") != hashlib.sha256(gate.encode("utf-8")).hexdigest() or same_machine(rec["fingerprint"], hw_fp) is not None:
        return None
    peak = rec.get("peakKiB")
    return peak if is_whole(peak) else None


def machine(a):
    r = read_machine(a.proc_root, a.sys_root)
    miss = missing_for_exit(r)
    if miss:
        raise sdrlib.Cannot("incomplete reading: %s; nothing is recorded or compared from partial data" % ", ".join(miss))
    try:
        w = wsl_section(a, r)
    except ValueError as e:
        raise sdrlib.Cannot("--wslconfig-values: %s" % e)
    return r, fingerprint(r, w["values"])


def cmd_record(a):
    cfg, notes = load_config(a)
    for n in notes:
        print(n)
    hw = cfg.get("hardware")
    if not isinstance(hw, dict) or hw.get("status") != "confirmed":
        print('refused: hardware.status is not "confirmed"')
        say('refused: hardware.status is not "confirmed"', False)
        return sdrlib.EXIT_REFUSED
    try:
        _r, fp = machine(a)
    except sdrlib.Cannot:
        fp = None  # judged without the machine first: a key with problems is refused (exit 1) even on a machine that cannot be read; a clean one then raises it below
    probs = hardware_key_problems(hw, None, fp)
    if probs:
        for pr in probs:
            print("PROBLEM  " + pr)
        say("refused: the hardware key has %d problem(s); nothing is recorded" % len(probs), False)
        return sdrlib.EXIT_REFUSED
    if fp is None:
        _r, fp = machine(a)
    path = state_path(a, RECORD)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    sdrlib.write_json(path, {"fingerprint": fp, "hardwareKeySha256": key_sha(hw), "day": sdrlib.today()})
    print("recorded the fingerprint of this machine in %s (the git directory: it is in no commit)" % path)
    say("recorded", False)
    return sdrlib.EXIT_OK


def cmd_check(a):
    cfg, notes = load_config(a)
    for n in notes:
        print(n)
    hw = cfg.get("hardware")
    if hw is None:
        return owed(a, "hardware is not set")
    path = state_path(a, RECORD)
    fp = None
    peak = None
    if isinstance(hw, dict) and hw.get("status") == "confirmed":
        _r, fp = machine(a)
        peak = sweep_peak(a, fp, cfg)
    probs = hardware_key_problems(hw, peak, fp)
    for pr in probs:
        print("PROBLEM  " + pr)
    for wn in hardware_key_warnings(hw):
        print("WARNING  " + wn)
    if probs:
        say("%d problem(s) in the hardware key" % len(probs), False)
        return sdrlib.EXIT_REFUSED
    if hw.get("status") == "declined":
        say('declined by the owner (status "declined"); runs are UNCAPPED and SDR_TEST_WORKERS is not exported', False)
        return sdrlib.EXIT_OK
    if hw.get("status") != "confirmed":
        return owed(a, "hardware.status is not confirmed")
    rec = read_record(path)
    if rec is None:
        return owed(a, "no fingerprint is recorded for this clone")
    if not isinstance(rec.get("fingerprint"), dict):
        raise sdrlib.Cannot("the record %s has no fingerprint object" % path)
    moved = same_machine(rec["fingerprint"], fp)
    if moved:
        return owed(a, "the machine changed since the owner confirmed (%s)" % moved)
    if rec.get("hardwareKeySha256") != key_sha(hw):
        return owed(a, "the hardware key changed since the fingerprint was recorded")
    say("confirmed and fresh", False)
    return sdrlib.EXIT_OK


def owed(_a, reason):
    print("asking is owed: %s" % reason)
    say("asking owed: %s" % reason, False)
    return sdrlib.EXIT_REFUSED


# ---------------------------------------------------------------- propose

def lint_marked(text):
    """-> the lines that would put a figure in front of the owner unmarked: a line beginning `propose ` with a digit and neither marker."""
    return [ln for ln in text.splitlines() if ln.startswith("propose ") and re.search(r"\d", ln)
            and not any(m in ln for m in MARKERS)]


def sweep_for(a, fp, gate):
    """-> (record or None, note line or None). A sweep counts only for the same machine AND the same gate command."""
    try:
        rec = read_record(state_path(a, WORKERS_RECORD))
    except sdrlib.SdrExit as e:  # git_dir and read_json raise SdrExit(EXIT_CANNOT, ...) itself in the real kernel
        if "not a git repository" in e.message:
            return None, "propose workers: no sweep record consulted (no git directory here and no --state-dir): UNMEASURED"
        raise
    if rec is None:
        return None, None
    sha = hashlib.sha256((gate or "").encode("utf-8")).hexdigest()
    if not isinstance(rec.get("fingerprint"), dict) or rec.get("gateSha256") != sha or same_machine(rec["fingerprint"], fp) is not None:
        return None, "propose workers: a sweep exists for another machine or command: not used"
    if not isinstance(rec.get("decision"), dict):
        return None, "propose workers: the sweep record has no readable decision: not used"
    return rec, None


def proposal_lines(r, fp, rec, note):
    cpus = effective_cpus(fp)
    mem_kib = effective_mem_kib(fp)
    limited_cpu = cpus < fp["cpus"]
    limited_mem = mem_kib < fp["memTotalKiB"]
    out = []
    dec = (rec or {}).get("decision") or {}
    if rec and dec.get("verdict") == "suggestion":
        out.append("propose workers: %s; MEASURED by sweep %s on this fingerprint, spread %s s, noisy runs %s" %
                   (dec.get("suggestion"), rec.get("id", "?"), dec.get("spread"), dec.get("noisy", "not recorded")))
    elif rec:
        out.append("propose workers: MEASURED by sweep %s on this fingerprint: %s%s" % (rec.get("id", "?"), dec.get("verdict", "no decision"),
                   ", noisy runs %s" % dec["noisy"] if dec.get("noisy") else ""))
    else:
        if note:
            out.append(note)
        out.append("propose workers: no single number; candidate `default` (the runner's own default), first: UNMEASURED")
        shown = []
        for div in (4, 3, 2):
            n = int(math.ceil(cpus / float(div)))
            if n not in shown:  # a small quota makes several divisors the same number: it is said once
                shown.append(n)
                out.append("propose workers: candidate threads/%d = %d: observation on two hosts of one project, UNMEASURED here%s"
                           % (div, n, " (counted on %.2f effective cpus: the cgroup's cpu quota, not the %d threads)" % (cpus, fp["cpus"]) if limited_cpu else ""))
    out.append("propose isolation: workers above 1 need, per worker, its own database, port, Redis index and temp directory, and the "
               "server-wide limits that scale with workers (connections, lock table, tmpfs size) must hold: UNMEASURED for your gate")
    peak = (rec or {}).get("peakKiB")
    for role in CAP_ROLES:
        if role == "gate" and is_whole(peak):
            out.append("propose memCap %s: at least %d KiB, the peak a sweep recorded (a lower bound): MEASURED by sweep %s on this fingerprint"
                       % (role, peak, rec.get("id", "?")))
        else:
            out.append("propose memCap %s: no peak recorded: run bench-workers.py first; until then runs are UNCAPPED (UNMEASURED)" % role)
    for word, frac in (("a quarter", 4), ("half", 2)):
        out.append("propose memCap example: %s of %s = %.1f GiB, UNMEASURED, a fraction you choose, not a recommendation"
                   % (word, "the effective memory (the cgroup limit, not the %.1f GiB total)" % (fp["memTotalKiB"] / 1048576.0) if limited_mem
                      else "memory total", mem_kib / 1048576.0 / frac))
    if sdrlib.WINDOWS:  # memo 2.4 (open point P22): said only where it is true
        out.append("propose memCap note: on native Windows a cap limits the memory a run COMMITS (its Job Object), not its resident memory as on Linux, so a "
                   "cap chosen on Linux is not the same number here: UNMEASURED on this machine")
    out.append("propose swap: MemorySwapMax=0 for a capped scope, and mem_limit equal to memswap_limit in compose, so a cap is a limit and "
               "not a slowdown: UNMEASURED on this machine")
    out.append("propose lanes: no number from the CPU count; run bench-gate.py --lanes N for the largest N the gate survives, and count every "
               "workflow on this machine (earlier notes: one project's useful ceiling was about 6 lanes on a 32-thread host, not measured "
               "here: UNMEASURED)")
    out.append("propose killedAs: a gate killed by signal 9 / exit 137 is read as infrastructure (no verdict), not a red; "
               "hardware.killedAs: red overrides: UNMEASURED here")
    for letter, text, default in QUESTIONS:
        out.append("propose question %s: %s (plan default: %s)" % (letter, text, default))
    return out


def cmd_propose(a):
    r = read_machine(a.proc_root, a.sys_root)
    miss = missing_for_exit(r)
    if miss:
        print("incomplete reading: %s; nothing is proposed from partial data" % ", ".join(miss), file=sys.stderr if a.json else sys.stdout)
        say("read incomplete", a.json)
        return sdrlib.EXIT_CANNOT
    try:
        w = wsl_section(a, r)
    except ValueError as e:
        raise sdrlib.Cannot("--wslconfig-values: %s" % e)
    fp = fingerprint(r, w["values"])
    gate, cfg_err = None, None
    try:
        gate = load_config(a)[0].get("gate")
    except sdrlib.SdrExit as e:  # the kernel raises the BASE class (exit 2) from config()/main_branch(), not `Cannot`: the proposal still prints (every figure UNMEASURED), but it says why no sweep could be matched
        gate, cfg_err = None, e.message
    rec, note = sweep_for(a, fp, gate if isinstance(gate, str) else None)
    if cfg_err:
        rec, note = None, "propose workers: the config could not be read (%s): a sweep cannot be matched to the gate command, so none is used: UNMEASURED" % cfg_err
    lines = proposal_lines(r, fp, rec, note)
    text = "\n".join(lines)
    if lint_marked(text):  # fail closed: an unmarked figure never reaches the owner
        say("internal error: unmarked figure", a.json)
        return sdrlib.EXIT_CANNOT
    if a.json:
        print(json.dumps({"lines": lines}, indent=2))
    else:
        print(text)
    say("propose ok", a.json)
    return sdrlib.EXIT_OK


def missing_for_exit(r):
    """The sources a reading cannot go on without (cpus, memory total) and every source that EXISTS and could not be read as what it must hold."""
    return [k for k in r if (k in ("cpus", "memory total") and not r[k]["measured"]) or r[k].get("incomplete")]


def render(r):
    lines = []
    for k in LABELS:
        v = r[k]
        lines.append("%-18s %s" % (k, v["text"] if v["measured"] else "not measured (%s)" % v["reason"]))
    return lines


def to_json(r):
    return {k: (v["value"] if v["measured"] else v) for k, v in r.items()}


# ---------------------------------------------------------------- subcommands

def say(text, as_json):
    """The summary line: the last line of stdout, or of stderr under --json."""
    if as_json:
        with contextlib.redirect_stdout(sys.stderr):
            sdrlib.summary(NAME, text)
    else:
        sdrlib.summary(NAME, text)


def cmd_read(a):
    r = read_machine(a.proc_root, a.sys_root)
    miss = missing_for_exit(r)
    try:
        w = wsl_section(a, r)
    except ValueError as e:
        raise sdrlib.Cannot("--wslconfig-values: %s" % e)
    if a.json:
        doc = to_json(r)
        doc["wslconfig"] = w["state"] if not w["values"] else dict(w["values"], source=w["state"])
        print(json.dumps(doc, indent=2, sort_keys=True, allow_nan=False))
        out = sys.stderr
    else:
        out = sys.stdout
        for ln in render(r) + w["lines"]:
            print(ln)
    if miss:
        print("incomplete reading: %s" % ", ".join(miss), file=out)
        say("read incomplete", a.json)
        return sdrlib.EXIT_CANNOT
    say("read ok", a.json)
    return sdrlib.EXIT_OK


# ---------------------------------------------------------------- selftest

MADE = []  # every directory this selftest makes with mkdtemp, recorded on the line after it; none may be left at its end (never a glob of the temporary folder)


class Tally:
    def __init__(self):
        self.ok = 0
        self.failed = 0
        self.skipped = 0
        self.killed = 0

    def case(self, name, cond, detail=""):
        if said_not_run(name):  # addendum B.1a item 2: a case that said NOT RUN prints no ok line
            if cond:
                return
            detail = NOT_RUN_FAILED
        if cond:
            self.ok += 1
            print("  ok   " + name)
        else:
            self.failed += 1
            print("  FAIL %s%s" % (name, "  [%s]" % detail if detail else ""))

    def plant(self, pid, killed, detail=""):
        if said_not_run("plant held: %s" % pid):  # addendum B.1a item 2: the name a plant's NOT RUN line carries
            if killed:
                return
            detail = NOT_RUN_FAILED
        if killed:
            self.killed += 1
            print("  ok   plant held: %s" % pid)
        else:
            self.failed += 1
            print("  FAIL plant %s did not hold%s" % (pid, "  [%s]" % detail if detail else ""))

    def finish(self):
        print("\n%d failed, %d not executed" % (self.failed, self.skipped))
        sdrlib.summary(NAME, "selftest %d cases ok, %d planted-defect assertions held (scenario assertions, not source mutations)%s" % (self.ok, self.killed, sdrlib.not_run_suffix()))
        return 1 if self.failed else (2 if self.skipped else 0)


NOT_RUN_FAILED = "a case that said NOT RUN went on and failed"


def symlink_privilege_missing(name):
    """addendum D.4: a file-symlink case is machine-dependent. It attempts a symbolic link first, in a scratch directory of its own; only on
    WinError 1314 (native Windows without the symlink privilege) the case says NOT RUN through posix_only and this is True."""
    probe = tempfile.mkdtemp(prefix="hp-symlink-probe-")
    MADE.append(probe)
    try:
        os.symlink(os.path.join(probe, "target"), os.path.join(probe, "link"))
        return False
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            return sdrlib.posix_only("symlink privilege", name)
        raise
    finally:
        sdrlib.remove_tree(probe, NAME)


def said_not_run(name):
    """True when `name` is a case of sdrlib.NOT_RUN: this process's list, the one every in-process load of a sibling shares (addendum B.1a item 4)."""
    return any(case == name for _facility, case in sdrlib.NOT_RUN)

TALLY_RULE_TWO = ("Tally: a name that said NOT RUN gets no ok line and no count, and a False verdict on it prints its FAIL form "
                  "(addendum B.1a item 2)")


def tally_rule_two():
    """(name, holds, detail): a probe Tally with one case name and one plant label put into sdrlib.NOT_RUN (taken out again after): a True
    verdict prints nothing and counts nothing; a False one prints `  FAIL <name>  [a case that said NOT RUN went on and failed]` and
    `  FAIL plant <pid> did not hold  [...]`, counted failed. Every OS: the pairs are put in by hand, never by posix_only."""
    import contextlib as _cl
    import io as _io
    probe, pairs = Tally(), [("fifo", "a probe case that said NOT RUN"), ("fifo", "plant held: P-PROBE")]
    sdrlib.NOT_RUN.extend(pairs)
    buf = _io.StringIO()
    try:
        with _cl.redirect_stdout(buf):
            probe.case("a probe case that said NOT RUN", True)
            probe.plant("P-PROBE", True)
            probe.case("a probe case that said NOT RUN", False)
            probe.plant("P-PROBE", False)
    finally:
        for pair in pairs:
            sdrlib.NOT_RUN.remove(pair)
    want = ["  FAIL a probe case that said NOT RUN  [a case that said NOT RUN went on and failed]",
            "  FAIL plant P-PROBE did not hold  [a case that said NOT RUN went on and failed]"]
    got = buf.getvalue().splitlines()
    return TALLY_RULE_TWO, got == want and probe.ok == 0 and probe.killed == 0 and probe.failed == 2, "%r ok=%d killed=%d failed=%d" % (got, probe.ok, probe.killed, probe.failed)


def run_main(argv):
    """Run main() in this process; -> (rc, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = guarded(argv)
    return rc, out.getvalue(), err.getvalue()


SCRATCH_CANDIDATES = ("/tmp", "/var/tmp", "/dev/shm")
FAKE_CPUS = 8  # the thread count the selftest's cases are written for; any real host count is replaced by it


def inside_repository(path):
    """True when `path` or a directory above it holds a `.git` entry (a directory, or the file of a linked worktree)."""
    d = os.path.realpath(path)
    while True:
        if os.path.lexists(os.path.join(d, ".git")):
            return True
        parent = os.path.dirname(d)
        if parent == d:
            return False
        d = parent


def scratch_base():
    """The directory the selftest makes its scratch directories in: the first of /tmp, /var/tmp and /dev/shm that is writable and in no git repository,
    NEVER the caller's TMPDIR (a TMPDIR inside the project's own repository made `record` write a fingerprint into that repository's git directory).
    When none qualifies, and always on native Windows (where each candidate resolves to a folder at the root of the current drive; WINDOWS-PORT-ADDENDUM
    Revision 14): the platform's default, `tempfile.gettempdir()` with TMPDIR removed, with git kept out of the parents by GIT_CEILING_DIRECTORIES in
    `selftest_sandbox`."""
    for d in (() if sdrlib.WINDOWS else SCRATCH_CANDIDATES):
        real = os.path.realpath(d)
        if os.path.isdir(real) and os.access(real, os.W_OK | os.X_OK) and not inside_repository(real):
            return real
    saved = os.environ.pop("TMPDIR", None)
    try:
        tempfile.tempdir = None
        return os.path.realpath(tempfile.gettempdir())
    finally:
        if saved is not None:
            os.environ["TMPDIR"] = saved
        tempfile.tempdir = None


@contextlib.contextmanager
def selftest_sandbox():
    """The environment of every selftest case: `tempfile` and the TMPDIR of the child processes point at `scratch_base()`, and git may not look above it
    (GIT_CEILING_DIRECTORIES), so a case that says `not a git repository` is true wherever the caller's TMPDIR is. Restored on exit."""
    base = scratch_base()
    saved = (tempfile.tempdir, os.environ.get("TMPDIR"))
    tempfile.tempdir = base
    os.environ["TMPDIR"] = base
    isolation = sdrlib.git_isolation(os.path.join(base, "scratch")).start()  # the ceiling is `base` itself
    try:
        yield base
    finally:
        isolation.stop()
        tempfile.tempdir = saved[0]
        if saved[1] is None:
            os.environ.pop("TMPDIR", None)
        else:
            os.environ["TMPDIR"] = saved[1]


def sandbox_case(t, tmp):
    """The first case of every other script's selftest: its scratch directory `tmp` is in no git repository and git may not look above the sandbox, whatever the caller's
    TMPDIR is (a selftest that quietly ran in the caller's repository is the failure this exists to catch)."""
    t.case("selftest scratch: the scratch directory is in no git repository and git may not look above it (the caller's TMPDIR is not used)",
           not inside_repository(tmp) and os.path.realpath(tmp).startswith(os.environ.get("GIT_CEILING_DIRECTORIES", "\0") + os.sep), tmp)


@contextlib.contextmanager
def fake_cpus(affinity, count=None):
    """Replace `cpu_sources` for the cases that run in this process: the CPU count is a fact the selftest injects, not one it reads from the host."""
    saved = globals()["cpu_sources"]
    globals()["cpu_sources"] = lambda: (affinity, affinity if count is None else count)
    try:
        yield
    finally:
        globals()["cpu_sources"] = saved


def retry_timing(attempt, retries=1):
    """For a selftest case that has to measure REAL time (a sleep-based gate): `attempt()` -> (logic_ok, timing_ok, detail). A failed LOGIC assertion is a
    failure at once, never retried (a retry there would hide a defect); a failed TIMING assertion (an order of two durations on a host that stalled) is run
    again, up to `retries` more times (one by default). -> (passed, retries used, detail of the last attempt). The caller prints the retries it used."""
    used = 0
    while True:
        logic_ok, timing_ok, detail = attempt()
        if not logic_ok:
            return False, used, detail
        if timing_ok:
            return True, used, detail
        if used >= retries:
            return False, used, detail
        used += 1


def selftest():
    global PLATFORM
    t = Tally()
    t.case(*tally_rule_two())  # item 3 review m2: every OS
    with selftest_sandbox() as base, fake_cpus(FAKE_CPUS):
        _selftest_environment(t, base)
        saved = PLATFORM
        PLATFORM = "linux"  # addendum E.2: the fixture trees are Linux's /proc and /sys, read the same on every OS
        try:
            _selftest_body(t)
        finally:
            PLATFORM = saved
    left = [d for d in MADE if os.path.lexists(d)]
    for d in left:  # a folder found left is removed here: the case stays red, the machine stays clean
        sdrlib.remove_tree(d, NAME)
    t.case("no hardware-probe-selftest folder is left", bool(MADE) and not left,
           ("left behind: %s" % ", ".join(left[:3])) if left else "no directory was recorded")
    return t.finish()


SCRATCH_WINDOWS_CASE = ("selftest scratch: with every candidate made to qualify, native Windows still takes the platform's temporary folder and never "
                        "<drive>:\\tmp, \\var\\tmp or \\dev\\shm; POSIX takes /tmp")


def scratch_legs():
    """WINDOWS-PORT-ADDENDUM Revision 14, every OS: `scratch_base()` with every candidate made to qualify (`os.path.isdir` and `os.access` say True,
    `inside_repository` says False), once with `sdrlib.WINDOWS` forced True and once forced False. -> (the Windows leg's base, the platform's temporary
    folder it must equal, the POSIX leg's base). The platform's temporary folder is pointed (TEMP and TMP) at a fresh directory of its own for the Windows
    leg, so it differs from /tmp on every OS (on Linux the default IS /tmp, and the old loop would pass unseen). Everything swapped is restored."""
    leg = tempfile.mkdtemp(prefix="hp-scratch-leg-")
    MADE.append(leg)
    saved = (os.path.isdir, os.access, globals()["inside_repository"], os.environ.get("TMPDIR"), tempfile.tempdir, sdrlib.WINDOWS,
             os.environ.get("TEMP"), os.environ.get("TMP"))

    def put_env(key, value):
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    try:
        os.environ["TEMP"] = os.environ["TMP"] = leg
        os.environ.pop("TMPDIR", None)
        tempfile.tempdir = None
        want = os.path.realpath(tempfile.gettempdir())
        put_env("TMPDIR", saved[3])
        tempfile.tempdir = saved[4]
        os.path.isdir = lambda _p: True
        os.access = lambda _p, _m, **_kw: True
        globals()["inside_repository"] = lambda _p: False
        sdrlib.WINDOWS = True
        win = scratch_base()
        sdrlib.WINDOWS = False
        posix = scratch_base()
    finally:
        os.path.isdir, os.access, globals()["inside_repository"] = saved[0], saved[1], saved[2]
        put_env("TMPDIR", saved[3])
        tempfile.tempdir = saved[4]
        sdrlib.WINDOWS = saved[5]
        put_env("TEMP", saved[6])
        put_env("TMP", saved[7])
        sdrlib.remove_tree(leg, NAME)
    return win, want, posix


def _selftest_environment(t, base):
    """The seams the other cases stand on: where scratch goes, and where the CPU count comes from."""
    hostile = os.path.join(base, "hp-env-probe-repo")  # a caller whose TMPDIR is inside a repository: the base is chosen without reading it
    saved = os.environ.get("TMPDIR")
    os.makedirs(os.path.join(hostile, ".git"), exist_ok=True)
    try:
        os.environ["TMPDIR"] = hostile
        chosen = scratch_base()
    finally:
        os.environ["TMPDIR"] = saved if saved is not None else base
        sdrlib.remove_tree(hostile, NAME)
    t.case("selftest scratch: the base ignores a TMPDIR that is inside a git repository and is itself in no repository",
           chosen == base and not inside_repository(chosen) and os.path.realpath(tempfile.gettempdir()) == base and os.environ.get("GIT_CEILING_DIRECTORIES") == base,
           "%s %s" % (chosen, base))
    t.plant("H-F8-scratch", chosen == base and not inside_repository(chosen))
    win_got, win_want, posix_got = scratch_legs()
    t.case(SCRATCH_WINDOWS_CASE, win_got == win_want and win_got != os.path.realpath("/tmp") and posix_got == os.path.realpath("/tmp"),
           "%s %s %s" % (win_got, win_want, posix_got))
    t.plant("H-W-scratch", win_got == win_want and win_got != os.path.realpath("/tmp"))
    plain = tempfile.mkdtemp(prefix="hp-ceiling-")
    MADE.append(plain)
    try:
        git_says = sdrlib.git(plain, "rev-parse", "--git-dir").rc
    finally:
        sdrlib.remove_tree(plain, NAME)
    t.case("selftest scratch: git run in a fresh scratch directory finds no repository above it", git_says != 0, "rc %s" % git_says)
    with fake_cpus(2, 12):
        two = parse_cpus()
    with fake_cpus(None, 6):
        six = parse_cpus()
    with fake_cpus(None, None):
        none = parse_cpus()
    t.case("cpus: an injected affinity of 2 on 12 threads says `2 usable (affinity 2, cpu_count 12)`, no affinity falls back to the thread count, neither is not measured",
           two == ok(2, "2 usable (affinity 2, cpu_count 12)") and six["value"] == 6 and none["measured"] is False, "%s %s %s" % (two, six, none))
    t.plant("H-F8-cpus", two["value"] == 2 and parse_cpus()["value"] == FAKE_CPUS)
    calls = []

    def scripted(*results):
        def attempt():
            calls.append(1)
            return results[min(len(calls), len(results)) - 1]
        return attempt
    outcomes = []
    for results in (((True, True, "a"),), ((False, True, "b"), (True, True, "b")), ((True, False, "c"), (True, True, "c")),
                    ((True, False, "d"), (True, False, "d"), (True, True, "d"))):
        del calls[:]
        outcomes.append((retry_timing(scripted(*results))[:2], len(calls)))
    t.case("retry_timing: a pass is not retried, a LOGIC failure is not retried, a TIMING failure is retried once and passes, and twice failing is a failure (retries used: 0, 0, 1, 1)",
           outcomes == [((True, 0), 1), ((False, 0), 1), ((True, 1), 2), ((False, 1), 2)], str(outcomes))
    t.plant("H-F8-retry", outcomes[1] == ((False, 0), 1) and outcomes[2] == ((True, 1), 2))
    aff, cnt = REAL_CPU_SOURCES()
    t.case("cpus: the host reader returns whole numbers of at least 1 (or None), and every case after this one runs on %d injected CPUs whatever the host has" % FAKE_CPUS,
           all(v is None or (isinstance(v, int) and v >= 1) for v in (aff, cnt)) and parse_cpus()["value"] == FAKE_CPUS, "%s %s" % (aff, cnt))


def _selftest_body(t):
    fx = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "hardware")

    def p(*parts):
        return os.path.join(fx, *parts)

    def rd(proc, sysd="sys-ok", *extra):
        return run_main(["read", "--proc-root", p(proc), "--sys-root", p(sysd)] + list(extra))
    rc, out, _ = rd("proc-ok")
    t.case("read: the ok tree exits 0 and prints every label",
           rc == 0 and all(re.search(r"^%s\s" % re.escape(k), out, re.M) for k in LABELS), out)
    t.case("read: the last line is `hardware-probe: read ok`", out.strip().splitlines()[-1] == "hardware-probe: read ok")
    t.case("read: memory total says installed RAM is not visible",
           "as this system sees it; installed RAM is not visible to this script" in out)
    t.case("read: cpus line is `cpus` then a number", re.search(r"^cpus\s+\d+", out, re.M) is not None)
    rc, out, _ = rd("proc-no-pressure")
    t.case("read: no pressure files is `not measured (...)` and still exit 0",
           rc == 0 and re.search(r"^pressure cpu\s+not measured \(", out, re.M) is not None, out)
    t.plant("H-PD-3", rc == 0 and "not measured" in out)
    rc, out, err = rd("proc-meminfo-dir")
    t.case("read: meminfo as a directory is exit 2 `incomplete reading`", rc == 2 and "incomplete reading: memory total" in out, out)
    t.plant("H-PD-1", rc == 2 and "incomplete reading" in out)
    rc, out, err = rd("proc-meminfo-garbage")
    t.case("read: garbage meminfo is exit 2 and no guessed total",
           rc == 2 and re.search(r"^memory total\s+not measured \(unparseable\)", out, re.M) is not None, out)
    t.plant("H-PD-2", rc == 2 and "unparseable" in out)
    rc, out, _ = rd("proc-meminfo-noavail")
    t.case("read: MemAvailable missing reads the total and says available not measured",
           rc == 0 and re.search(r"^memory total\s+16384000 kB", out, re.M) is not None
           and re.search(r"^memory available\s+not measured \(absent from meminfo\)", out, re.M) is not None, out)
    rc, out, _ = rd("proc-ok", "sys-cgroup-max")
    t.case("read: cgroup `max` is no limit", re.search(r"^memory limit\s+no limit", out, re.M) is not None
           and re.search(r"^cpu quota\s+no limit", out, re.M) is not None, out)
    rc, out, _ = rd("proc-limited", "sys-cgroup-limited")
    t.case("read: a limit in an ANCESTOR directory wins over `max` in the leaf",
           re.search(r"^memory limit\s+8589934592 bytes", out, re.M) is not None
           and re.search(r"^cpu quota\s+2.00 cpus", out, re.M) is not None, out)
    t.plant("H-PD-4", "8589934592 bytes" in out and re.search(r"^memory limit\s+no limit", out, re.M) is None)
    rc, out, _ = rd("proc-cgroup-v1", "sys-cgroup-v1")
    t.case("read: the cgroup v1 layout is read",
           re.search(r"^memory limit\s+4294967296 bytes", out, re.M) is not None
           and re.search(r"^cpu quota\s+1.50 cpus", out, re.M) is not None, out)
    rc, out, err = rd("proc-ok", "sys-ok", "--json")
    try:
        doc = json.loads(out)
        shapes = all(isinstance(v, (int, float, str)) or (isinstance(v, dict) and v.get("measured") is False) for v in doc.values())
    except ValueError:
        doc, shapes = None, False
    t.case("read --json: one object, every value a number, a string or a measured:false object", doc is not None and shapes, out)
    t.case("read --json: the summary line is the last line of stderr, stdout holds only the object",
           err.strip().splitlines()[-1] == "hardware-probe: read ok")
    rc, out, err = run_main(["read", "--proc-root", p("no-such-dir"), "--sys-root", p("no-such-dir")])
    t.case("read: /proc absent is exit 2 with honest text and no traceback",
           rc == 2 and "Traceback" not in err and "incomplete reading" in out, out + err)
    saved_platform = globals()["PLATFORM"]
    globals()["PLATFORM"] = "win32"  # the native Windows reading, forced so that it runs on every OS: on Linux too it reads no /proc and no /sys
    try:
        rc, out, err = run_main(["read", "--proc-root", p("no-such-dir"), "--sys-root", p("no-such-dir")])
    finally:
        globals()["PLATFORM"] = saved_platform
    total = sdrlib.physical_memory_bytes()
    want = "%d kB" % (total // 1024) if isinstance(total, int) and total > 0 else "no count"
    t.case("read: on native Windows (PLATFORM win32) cpus and the memory total come from the platform's own counts, nothing is read from /proc or /sys, "
           "and the reading is complete",
           rc == 0 and re.search(r"^memory total\s+%s \(" % want, out, re.M) is not None and re.search(r"^cpus\s+%d$" % FAKE_CPUS, out, re.M) is not None
           and re.search(r"^memory available\s+not measured \(not read on native Windows\)", out, re.M) is not None
           and re.search(r"^platform\s+not linux \(native Windows\)", out, re.M) is not None and "Traceback" not in err, out + err)
    t.plant("H-PD-5", forbidden_in_code(read_file(os.path.abspath(__file__))) == [] and
            all(forbidden_in_code(src) for src in ("import " + "gl" + "ob\n", "import os\nos." + "wa" + "lk('x')\n",
                                                  "x = '/mnt/" + "c/Us" + "ers/me'\n", "from os import " + "wa" + "lk\n")),
            "the clean source must report nothing and every planted search must be reported")
    t.case("source-grep: a docstring or comment that names the Windows side is not code", forbidden_in_code(
        '"""the /mnt/' + 'c files"""\n# os.' + 'wa' + 'lk\nx = 1\n') == [])
    wsl = ["read", "--proc-root", p("proc-ok-wsl"), "--sys-root", p("sys-ok")]
    rc, out, _ = run_main(wsl)
    t.case("wslconfig: a WSL tree with no path says it is never searched and the exit is unchanged",
           rc == 0 and re.search(r"^wslconfig\s+not read: it is on the Windows side and is never searched; give --wslconfig <path> "
                                 r"or --wslconfig-values \(processors, memory, swap\)", out, re.M) is not None, out)
    rc, out, _ = run_main(wsl + ["--wslconfig", p("wslconfig-bom-crlf.ini")])
    t.case("wslconfig: a BOM + CRLF + comment file parses to three values",
           rc == 0 and "memory=110GB processors=16 swap=320GB" in out, out)
    t.case("wslconfig: memory is informational and never reconciled with memory total",
           re.search(r"^wsl memory limit\s+110GB against memory total 16384000 kB \(15.6 GiB\): informational", out, re.M) is not None, out)
    rc, out, _ = run_main(wsl + ["--wslconfig", p("no-such.ini")])
    t.case("wslconfig: a missing file is `not read` and the exit is unchanged", rc == 0 and re.search(r"^wslconfig\s+not read: unreadable", out, re.M), out)
    rc, out, _ = run_main(wsl + ["--wslconfig-values", "memory=110GB,swap=320GB,processors="])
    t.case("wslconfig: --wslconfig-values is tagged owner-stated and an empty value is not set",
           "memory=110GB swap=320GB (owner-stated)" in out and "processors" not in out, out)
    rc, out, err = run_main(wsl + ["--wslconfig-values", "colour=red"])
    t.case("wslconfig: an unknown key in --wslconfig-values is exit 2, not a guess", rc == 2 and "unknown key" in err, err)
    saved_env = os.environ.pop("WSL_DISTRO_NAME", None)  # a WSL shell sets it, and it alone makes a tree WSL
    try:
        rc, out, _ = rd("proc-ok")
    finally:
        if saved_env is not None:
            os.environ["WSL_DISTRO_NAME"] = saved_env
    t.case("wslconfig: a non-WSL tree prints `wslconfig  not applicable`", re.search(r"^wslconfig\s+not applicable", out, re.M) is not None, out)
    rc, out, _ = run_main(wsl + ["--json", "--wslconfig-values", "memory=8GB"])
    t.case("wslconfig under --json: the object parses and carries the owner-stated values",
           json.loads(out)["wslconfig"] == {"memory": "8GB", "source": "owner-stated"}, out)
    # under --json stdout is ONE JSON object on every path, error paths included
    ok_args = ["--proc-root", p("proc-ok"), "--sys-root", p("sys-ok")]
    corrupt = tempfile.mkdtemp(prefix="hp-selftest-")
    MADE.append(corrupt)
    with open(os.path.join(corrupt, WORKERS_RECORD), "w", encoding="utf-8", newline="\n") as f:
        f.write("{not json")
    bad_json = []
    for label, argv, want_rc in (("an incomplete reading", ["read", "--proc-root", p("proc-meminfo-dir"), "--sys-root", p("sys-ok")], 2),
                                 ("an incomplete reading under propose", ["propose", "--proc-root", p("proc-meminfo-dir"), "--sys-root", p("sys-ok")], 2),
                                 ("an unknown wslconfig key", ["read", "--wslconfig-values", "colour=red", "--proc-root", p("proc-ok-wsl"), "--sys-root", p("sys-ok")], 2),
                                 ("a corrupt sweep record", ["propose", "--config", p("no-such.json"), "--state-dir", corrupt] + ok_args, 2),
                                 ("an unknown flag", ["read", "--no-such-flag"], 2), ("record, which prints text", ["record"] + ok_args, 2),
                                 ("check, which prints text", ["check"] + ok_args, 2)):
        rc, out, err = run_main(argv + ["--json"])
        try:
            doc = json.loads(out)
            good = isinstance(doc, dict) and out.strip().startswith("{") and out.strip().endswith("}") and (want_rc is None or rc == want_rc) and rc != 0
            if rc != 0 and "error" in doc:
                good = good and doc["exit"] == rc and bool(doc["error"])
        except ValueError:
            good = False
        bad_json.append(label if not good else None)
        t.case("--json on %s: stdout is ONE JSON object and nothing else" % label, good, repr(out) + err)
    sdrlib.remove_tree(corrupt, NAME)
    t.plant("H-A-RF11", not any(bad_json), str(bad_json))
    selftest_hostile(t, p)
    selftest_records(t, p)
    selftest_propose(t, p)


def selftest_hostile(t, p):
    tmp = tempfile.mkdtemp(prefix="hp-selftest-")
    MADE.append(tmp)
    try:
        _selftest_hostile(t, p, tmp)
    finally:
        sdrlib.remove_tree(tmp, NAME)


def _selftest_hostile(t, p, tmp):
    """Files that exist and say something a kernel never says. Each one is a tree of its own: a copy of the `limited` fixtures with ONE file changed."""
    n = [0]

    def tree(edit):
        n[0] += 1
        root = os.path.join(tmp, "t%d" % n[0])
        shutil.copytree(p("proc-limited"), os.path.join(root, "proc"))
        shutil.copytree(p("sys-cgroup-limited"), os.path.join(root, "sys"))
        edit(root)
        return root

    def put(rel, data, where="sys"):
        def edit(root):
            path = os.path.join(root, where, rel)
            if os.path.lexists(path):
                os.remove(path)
            with open(path, "wb") as f:
                f.write(data if isinstance(data, bytes) else data.encode())
        return edit

    def read_of(root, *extra):
        return run_main(["read", "--proc-root", os.path.join(root, "proc"), "--sys-root", os.path.join(root, "sys")] + list(extra))
    # a pressure line is ASCII digits and spaces: other scripts' digits, a no-break space and a number with two dots are not pressure
    good_line = "some avg10=0.10 avg60=0.20 avg300=0.30 total=1000\n"
    root = tree(put("pressure/cpu", good_line, "proc"))
    rc, out, _ = read_of(root)
    t.case("read: a plain ASCII pressure line is read and shown as written",
           rc == 0 and re.search(r"^pressure cpu\s+some avg10=0\.10 avg60=0\.20 avg300=0\.30 total=1000", out, re.M) is not None, out)
    bad_lines, shown = [], []
    for label, line in (("Arabic-Indic digits", "some avg10=\u0660.\u0661\u0660 avg60=0.20 avg300=0.30 total=1000\n"),
                        ("Arabic-Indic total", "some avg10=0.10 avg60=0.20 avg300=0.30 total=\u0661\u0660\u0660\u0660\n"),
                        ("full-width digits", "some avg10=\uff10.10 avg60=0.20 avg300=0.30 total=1000\n"),
                        ("a no-break space", "some\u00a0avg10=0.10 avg60=0.20 avg300=0.30 total=1000\n"),
                        ("a vertical tab", "some avg10=0.10\x0bavg60=0.20 avg300=0.30 total=1000\n"),
                        ("two dots", "some avg10=0..10 avg60=0.20 avg300=0.30 total=1000\n"),
                        ("only a dot", "some avg10=. avg60=0.20 avg300=0.30 total=1000\n"),
                        ("three parts", "some avg10=1.2.3 avg60=0.20 avg300=0.30 total=1000\n"),
                        ("text after the line", "some avg10=0.10 avg60=0.20 avg300=0.30 total=1000 x\n")):
        root = tree(put("pressure/cpu", line, "proc"))
        rc, out, _ = read_of(root)
        ok_here = rc == 0 and re.search(r"^pressure cpu\s+not measured \(", out, re.M) is not None
        if not ok_here:
            bad_lines.append(label)
        shown.append(ok_here)
    t.case("read: a pressure line with non-ASCII digits or spaces, or a number that is not digits and one dot, is `not measured`, never printed as given (%s)"
           % ", ".join(bad_lines or ["all refused"]), not bad_lines)
    t.plant("H-F4-R2F4a", bool(shown) and all(shown))
    mem, cpu = "fs/cgroup/a/memory.max", "fs/cgroup/a/cpu.max"
    forms = [("memory limit", mem, v) for v in ("nan", "inf", "-5", "0", "1e30", "99999999999999999999999999", "٤٠٩٦", "4096 8192", "")]
    forms += [("cpu quota", cpu, v) for v in ("nan 100000", "-1 100000", "0 100000", "200000 0", "200000", "1e5 100000", "200000 nan", "max max")]
    forms += [("memory limit", mem, b"\xff\xfe\x00"), ("cpu quota", cpu, b"\xff\xfe")]
    survived = []
    for label, rel, data in forms:
        root = tree(put(rel, data))
        rc, out, err = read_of(root)
        rc2, out2, _ = read_of(root, "--json")
        good = (rc == 2 and "Traceback" not in err and re.search(r"^%s\s+not measured \(unparseable" % label, out, re.M) is not None
                and "incomplete reading: %s" % label in out and rc2 == 2 and "NaN" not in out2 and "Infinity" not in out2 and json.loads(out2)[label]["measured"] is False)
        t.case("hostile: %s holding %r reads `not measured (unparseable ...)`, exit 2, no traceback and no bare NaN under --json" % (rel.split("/")[-1], data), good, out + err)
        if not good:
            survived.append((rel, data))
    # a file that is not a file, and one that cannot be opened
    def isdir(root):
        path = os.path.join(root, "sys", mem)
        os.remove(path)
        os.mkdir(path)

    def loop(root):
        path = os.path.join(root, "sys", mem)
        os.remove(path)
        os.symlink(os.path.basename(path), path)
    for label, edit in (("a directory", isdir), ("a symlink loop", loop)):
        if edit is loop and symlink_privilege_missing("hostile: memory.max as %s is `not measured (unparseable ...)` and exit 2, never `no limit`" % label):
            continue
        rc, out, err = read_of(tree(edit))
        good = rc == 2 and "Traceback" not in err and re.search(r"^memory limit\s+not measured \(unparseable", out, re.M) is not None
        t.case("hostile: memory.max as %s is `not measured (unparseable ...)` and exit 2, never `no limit`" % label, good, out + err)
        if not good:
            survived.append(label)
    # a FIFO named like a kernel file: opened the ordinary way it waits for a writer for ever; it must be read as `not a regular file`, in a process
    # that is killed after 20 seconds if it hangs
    def read_sub(root):
        try:
            pr = subprocess.run([sys.executable, os.path.abspath(__file__), "read", "--proc-root", os.path.join(root, "proc"), "--sys-root", os.path.join(root, "sys")],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
            return pr.returncode, pr.stdout.decode("utf-8", "replace"), pr.stderr.decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            return None, "", "HUNG: killed after 20 seconds"

    def fifo_mem(root):
        path = os.path.join(root, "sys", mem)
        os.remove(path)
        os.mkfifo(path)

    def fifo_meminfo(root):
        path = os.path.join(root, "proc", "meminfo")
        os.remove(path)
        os.mkfifo(path)

    def fifo_loadavg(root):
        path = os.path.join(root, "proc", "loadavg")
        os.remove(path)
        os.mkfifo(path)
    for label, edit, needle in (("sys memory.max", fifo_mem, r"^memory limit\s+not measured \(unparseable"), ("proc meminfo", fifo_meminfo, r"^memory total\s+not measured"),
                                ("proc loadavg", fifo_loadavg, r"^load\s+not measured")):
        names = ["hostile: a FIFO as %s does not hang the reading and is `not measured` (not a regular file)" % label] + (["plant held: H-A-R2F8"] if label == "sys memory.max" else [])
        if any([sdrlib.posix_only("fifo", name) for name in names]):  # memo 1.2: fifos (a list, so every name says it)
            continue
        rc, out, err = read_sub(tree(edit))
        good = rc in (0, 2) and "HUNG" not in err and re.search(needle, out, re.M) is not None
        t.case("hostile: a FIFO as %s does not hang the reading and is `not measured` (not a regular file)" % label, good, "rc %s\n%s%s" % (rc, out[:300], err))
        if label == "sys memory.max":
            t.plant("H-A-R2F8", good)
    if not sdrlib.posix_only("fifo", "read_file: a FIFO that holds readable text is refused as not a regular file (OSError), never read"):  # memo 1.2: fifos
        fdir = tempfile.mkdtemp(prefix="hp-fifo-")
        MADE.append(fdir)
        try:
            fpath = os.path.join(fdir, "meminfo")
            os.mkfifo(fpath)
            holder = os.open(fpath, os.O_RDWR | os.O_NONBLOCK)  # a writer that is there: the FIFO holds readable text, and still is not a file to read
            try:
                os.write(holder, b"MemTotal:       1000 kB\n")
                try:
                    got = read_file(fpath)
                except OSError as exc:
                    got = exc
            finally:
                os.close(holder)
            t.case("read_file: a FIFO that holds readable text is refused as not a regular file (OSError), never read", isinstance(got, OSError), repr(got))
        finally:
            sdrlib.remove_tree(fdir, NAME)
    big = os.path.join(tempfile.mkdtemp(prefix="hp-big-"), "meminfo")
    MADE.append(os.path.dirname(big))
    try:
        with open(big, "wb") as f:
            f.write(b"MemTotal:       1000 kB\n" + b"x" * (3 << 20))
        got = read_file(big)
        t.case("read_file: a 3 MiB file is read only up to %d bytes" % READ_LIMIT, len(got) <= READ_LIMIT and got.startswith("MemTotal:"), len(got))
        t.plant("H-A-R2F7", len(got) <= READ_LIMIT)
    finally:
        sdrlib.remove_tree(os.path.dirname(big), NAME)
    saved = globals()["read_bytes"]

    def denied(path):
        if path.endswith("memory.max"):
            raise PermissionError(13, "Permission denied")
        return saved(path)
    globals()["read_bytes"] = denied
    try:
        rc, out, err = read_of(tree(lambda root: None))
    finally:
        globals()["read_bytes"] = saved
    good = rc == 2 and re.search(r"^memory limit\s+not measured \(unparseable: memory.max: Permission denied", out, re.M) is not None
    t.case("hostile: a memory.max that cannot be opened (EACCES) is `not measured (unparseable ...)` and exit 2", good, out + err)
    if not good:
        survived.append("EACCES")
    t.plant("H-A-RF4", not survived, str(survived))
    # absent is not hostile: only ENOENT says `this level has no limit file`
    def dangling(root):
        path = os.path.join(root, "sys", mem)
        os.remove(path)
        os.symlink("no-such-target", path)
    if not symlink_privilege_missing("hostile: a level whose file is absent (ENOENT, here a dangling symlink) is skipped, and the ancestors' limit stands"):
        rc, out, _ = read_of(tree(dangling))
        t.case("hostile: a level whose file is absent (ENOENT, here a dangling symlink) is skipped, and the ancestors' limit stands", rc == 0
               and re.search(r"^memory limit\s+no limit", out, re.M) is not None, out)
    rc, out, _ = read_of(tree(lambda root: os.remove(os.path.join(root, "sys", mem))))
    t.case("hostile: a level with no memory.max at all is skipped (ENOENT), exit 0", rc == 0 and "incomplete" not in out, out)
    rc, out, err = read_of(tree(put("self/cgroup", "0::/a/../../../etc\n", "proc")))
    t.case("hostile: a cgroup path that climbs out of the tree is unparseable, not followed", rc == 2 and "climbs out of the cgroup tree" in out and "Traceback" not in err, out + err)
    # the other counters
    for rel, label, data in (("loadavg", "load", "nan nan nan 1/1 1\n"), ("loadavg", "load", "inf 0 0 1/1 1\n"), ("loadavg", "load", "-1.00 0 0 1/1 1\n"),
                             ("loadavg", "load", "1e30 0 0 1/1 1\n"), ("loadavg", "load", "0.5 0.4\n"),
                             ("meminfo", "memory total", "MemTotal: 0 kB\nMemAvailable: 1 kB\nSwapTotal: 0 kB\n"),
                             ("meminfo", "memory total", "MemTotal: 99999999999999999999999999 kB\nMemAvailable: 1 kB\n"),
                             ("meminfo", "memory total", "MemTotal: -5 kB\nMemAvailable: 1 kB\n"),
                             ("meminfo", "memory total", "MemTotal: nan kB\nMemAvailable: 1 kB\n")):
        root = tree(put(rel, data, "proc"))
        rc, out, err = read_of(root)
        rc2, out2, _ = read_of(root, "--json")
        t.case("hostile: %s holding %r is not measured, exit 2, no traceback, no bare NaN under --json" % (rel, data.splitlines()[0]),
               rc == 2 and "Traceback" not in err and re.search(r"^%s\s+not measured" % label, out, re.M) is not None and rc2 == 2
               and "NaN" not in out2 and "Infinity" not in out2, out + err)
    rc, out, _ = read_of(tree(put("loadavg", "0.00 0.00 0.00 1/1 1\n", "proc")))
    t.case("hostile: a load of 0.00 is a load, not an error", rc == 0 and re.search(r"^load\s+0.00 0.00 0.00", out, re.M) is not None, out)


def selftest_records(t, p):
    tmp = tempfile.mkdtemp(prefix="hp-selftest-")
    MADE.append(tmp)
    try:
        _selftest_records(t, p, tmp)
    finally:
        sdrlib.remove_tree(tmp, NAME)


def _selftest_records(t, p, tmp):
    ident = ["-c", "user.email=t@t", "-c", "user.name=t"]
    machine_args = ["--proc-root", p("proc-ok"), "--sys-root", p("sys-ok")]
    good = {"confirmed": True, "gate": "true", "hardware": {"status": "confirmed", "workers": "default", "isolation": "none",
                                                               "killedAs": "infrastructure"}}

    def write_cfg(name, cfg):
        path = os.path.join(tmp, name)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(cfg, f)
        return path

    def commit_cfg(repo, cfg):
        os.makedirs(os.path.join(repo, "docs", "process"), exist_ok=True)
        with open(os.path.join(repo, "docs", "process", "pipeline.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(cfg, f)
        sdrlib.git(repo, "add", "-A")
        return sdrlib.git(repo, *ident, "commit", "-q", "-m", "cfg").rc

    repo = os.path.join(tmp, "repo")
    os.makedirs(repo)
    sdrlib.git(repo, "init", "-q", "-b", "main")
    t.case("record: the temp repository was made", commit_cfg(repo, good) == 0)
    rc, out, err = run_main(["record", "--root", repo] + machine_args)
    rec_path = os.path.join(sdrlib.git_dir(repo), "sdr", RECORD)
    t.case("record: writes hardware.json under the git common directory and says so", rc == 0 and os.path.isfile(rec_path), out + err)
    status = sdrlib.gitq(repo, "status", "--porcelain")
    t.case("record: git status --porcelain stays empty (the record is in no commit)", status == "", repr(status))
    rec = json.loads(read_file(rec_path))
    t.case("record: holds fingerprint, hardwareKeySha256 and a day, and no kernel release",
           set(rec) == {"fingerprint", "hardwareKeySha256", "day"} and "kernel" not in json.dumps(rec).lower(), str(rec))
    wt = os.path.join(tmp, "linked")
    sdrlib.git(repo, "worktree", "add", "-q", "--detach", wt)
    rc, out, err = run_main(["check", "--root", wt] + machine_args)
    t.case("check: from a linked worktree it finds the same record and is fresh",
           rc == 0 and out.strip().splitlines()[-1] == "hardware-probe: confirmed and fresh", out + err)

    def with_record(mutate):
        d = json.loads(json.dumps(rec))
        mutate(d)
        with open(rec_path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(d, f)
        return run_main(["check", "--root", repo] + machine_args)
    rc, out, _ = with_record(lambda d: d["fingerprint"].update(cpus=d["fingerprint"]["cpus"] + 1))
    t.case("check: a changed cpus asks again and names the field", rc == 1 and "asking owed: the machine changed since the owner confirmed (cpus " in out, out)
    t.plant("H-PD-7", rc == 1 and "asking owed: the machine changed" in out)
    rc, out, _ = with_record(lambda d: d["fingerprint"].update(memTotalKiB=d["fingerprint"]["memTotalKiB"] + 5000))
    t.case("check: a 5 MB drift of memTotalKiB is still fresh", rc == 0, out)
    rc, out, _ = with_record(lambda d: d["fingerprint"].update(memTotalKiB=d["fingerprint"]["memTotalKiB"] + 2 * 1048576))
    t.case("check: a 2 GiB drift of memTotalKiB is stale", rc == 1 and "memTotalKiB" in out, out)
    rc, out, _ = with_record(lambda d: d["fingerprint"].update(kernelRelease="5.15.0-other"))
    t.case("check: a stored kernel release that differs does not make the machine stale", rc == 0 and "fresh" in out, out)
    t.plant("H-PD-6", rc == 0 and "confirmed and fresh" in out)
    rc, out, _ = with_record(lambda d: d.update(hardwareKeySha256="0" * 64))
    t.case("check: a changed hardware key asks again", rc == 1 and "asking owed: the hardware key changed since the fingerprint was recorded" in out, out)
    with open(rec_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("{not json")
    rc, out, err = run_main(["check", "--root", repo] + machine_args)
    t.case("check: a corrupt record is exit 2 and names the file, not 'no record'", rc == 2 and RECORD in err and "asking owed" not in out, err)
    os.remove(rec_path)
    rc, out, _ = run_main(["check", "--root", repo] + machine_args)
    t.case("check: no record is `asking owed: no fingerprint is recorded for this clone`",
           rc == 1 and "hardware-probe: asking owed: no fingerprint is recorded for this clone" in out, out)

    prop = os.path.join(tmp, "proposed.json")
    with open(prop, "w", encoding="utf-8", newline="\n") as f:
        json.dump(dict(good, hardware=dict(good["hardware"], status="proposed")), f)
    st = os.path.join(tmp, "state")
    rc, out, _ = run_main(["record", "--config", prop, "--state-dir", st] + machine_args)
    t.case("record: an unconfirmed status is exit 1 and writes nothing", rc == 1 and not os.path.exists(os.path.join(st, RECORD))
           and 'refused: hardware.status is not "confirmed"' in out, out)
    t.plant("H-PD-8", rc == 1 and not os.path.exists(os.path.join(st, RECORD)))
    rc, out, _ = run_main(["check", "--config", prop, "--state-dir", st])
    t.case("check: a proposed key raises no PROBLEM and asks", rc == 1 and "PROBLEM" not in out
           and out.strip().splitlines()[-1] == "hardware-probe: asking owed: hardware.status is not confirmed", out)
    t.plant("H-PD-37", rc == 1 and "PROBLEM" not in out)
    rc2, out2, _ = run_main(["--check", "--config", prop, "--state-dir", st])
    t.case("check: --check and check give the same output", (rc2, out2) == (rc, out))
    # H-F7 (R2F5): a hardware.json that is a FIFO or a directory is refused with exit 2, never waited for (a child process, 10 s at most)
    for kind in ("fifo", "directory"):
        if kind == "fifo" and any([sdrlib.posix_only("fifo", name) for name in (  # memo 1.2: fifos (a list, so every name says it)
                "check: a hardware.json that is a fifo is exit 2 naming the file, no traceback, nothing is waited for", "plant held: H-F7-R2F5d")]):
            continue
        sd = os.path.join(tmp, "f7-%s" % kind)
        os.makedirs(sd)
        (os.mkfifo if kind == "fifo" else os.mkdir)(os.path.join(sd, RECORD))
        try:
            pr = subprocess.run([sys.executable, os.path.abspath(__file__), "check", "--config", write_cfg("f7good.json", good), "--state-dir", sd] + machine_args, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=10)
            rc_f, out_f = pr.returncode, pr.stdout.decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            rc_f, out_f = None, "hung after 10 s"
        t.case("check: a hardware.json that is a %s is exit 2 naming the file, no traceback, nothing is waited for" % kind,
               rc_f == 2 and RECORD in out_f and "Traceback" not in out_f, "%s %s" % (rc_f, out_f))
        if kind == "fifo":
            t.plant("H-F7-R2F5d", rc_f == 2 and RECORD in out_f)
    os.makedirs(os.path.join(tmp, "plain"), exist_ok=True)
    rc, out, err = run_main(["record", "--root", os.path.join(tmp, "plain"), "--config", write_cfg("g.json", good)] + machine_args)
    t.case("record: not a git repository and no --state-dir is exit 2, never a path in the work tree", rc == 2, out + err)
    dec = write_cfg("dec.json", dict(good, hardware={"status": "declined"}))
    rc, out, _ = run_main(["check", "--config", dec, "--state-dir", st])
    t.case("check: declined by the owner is exit 0 with the UNCAPPED sentence",
           rc == 0 and out.strip().splitlines()[-1] == 'hardware-probe: declined by the owner (status "declined"); runs are UNCAPPED and '
           "SDR_TEST_WORKERS is not exported", out)
    rc, out, _ = run_main(["check", "--root", repo, "--config", write_cfg("other.json", dict(good, gate="false")), "--state-dir", st] + machine_args)
    t.case("check: an explicit --config that differs from main's copy warns that the runner reads main's",
           "WARNING  hardware: the runner reads the main branch's committed copy" in out, out)
    # the in-tree record: the plant that git status must catch
    run_main(["record", "--root", repo, "--state-dir", os.path.join(repo, "sdr-in-tree")] + machine_args)
    t.plant("H-PD-12", sdrlib.gitq(repo, "status", "--porcelain") != "", "a record inside the work tree must show in git status")

    # the schema
    def probs(hw, peak=None):
        return hardware_key_problems(hw, peak)
    full = dict(good["hardware"], memCap={"gate": "4G", "barrier": "4G", "mutant": "2G", "setup": "2G"})
    t.case("schema: a full valid key has no problem", probs(full) == [], str(probs(full)))
    t.case("schema: status outside proposed|confirmed|declined is a problem", any("hardware.status" in x for x in probs(dict(full, status="maybe"))))
    t.case("schema: workers 'default' and a positive whole number pass; 0, -1, 2.5, true, 'many' do not",
           probs(dict(full, workers=1)) == [] and all(any("hardware.workers" in x for x in probs(dict(full, workers=w, isolation="per-worker")))
                                                   for w in (0, -1, 2.5, True, "many", [4])))
    t.case("schema: workers above 1 with isolation none is a PROBLEM", any("nothing isolates" in x for x in probs(dict(full, workers=4))))
    t.plant("H-PD-10", any("nothing isolates" in x for x in probs(dict(full, workers=4))) and probs(dict(full, workers=4, isolation="per-worker")) == [])
    t.case("schema: isolation and killedAs have closed sets", probs(dict(full, isolation="shared")) != [] and probs(dict(full, killedAs="green")) != [])
    t.case("schema: memCap sizes: a size or none pass; 'lots', 4, NaN, a negative do not",
           probs(dict(full, memCap=dict(full["memCap"], gate="none"))) == []
           and all(probs(dict(full, memCap=dict(full["memCap"], gate=g))) != [] for g in ("lots", 4, "NaN", "-2G", None, True)))
    refused = ["4G\n", "\u0664G", "0", "0G", "0.0M", " 4G", "4G ", "4 G", "4g", "1_0G", "\uff14G", "4GB", ".5G", "4."]
    t.case("schema: a memCap of %s is a problem (fullmatch, ASCII digits, above 0)" % ", ".join(repr(x) for x in refused),
           all(probs(dict(full, memCap=dict(full["memCap"], gate=g))) != [] for g in refused)
           and all(probs(dict(full, memCap=dict(full["memCap"], gate=g))) == [] for g in ("4G", "0.5G", "512M", "7", "1T", "64K")))
    t.plant("H-A-RF6", all(probs(dict(full, memCap=dict(full["memCap"], gate=g))) != [] for g in ("4G\n", "\u0664G", "0", "0G")))
    t.case("schema: a memCap missing a role, with an unknown role, or not an object is a problem",
           probs(dict(full, memCap={"gate": "4G"})) != [] and probs(dict(full, memCap=dict(full["memCap"], extra="1G"))) != []
           and probs(dict(full, memCap=[1])) != [])
    no_cap = {k: v for k, v in full.items() if k != "memCap"}
    t.case("schema: a memCap of null, [], 0, an empty text or false is a problem; a missing memCap is not (5.0.2: the runners refuse every memCap that is not an object)",
           all(any(x.startswith("hardware.memCap: must be an object") for x in probs(dict(full, memCap=v))) for v in (None, [], 0, "", False))
           and probs(no_cap) == [], str([probs(dict(full, memCap=v)) for v in (None, [], 0, "", False)] + [probs(no_cap)]))
    t.case("schema: an unknown key is a problem", any("unknown key" in x for x in probs(dict(full, speed="fast"))))
    t.case("schema: a key that is not an object (list, bool, string, None-as-type) is a problem, not a crash",
           all(len(probs(v)) == 1 for v in ([], True, "confirmed", 7)))
    t.case("schema: a gate cap below a recorded peak is a PROBLEM, at the peak it is not",
           any("below the peak" in x for x in probs(full, 9 * 1048576)) and probs(full, 4 * 1048576) == [])
    t.plant("H-PD-11", any("below the peak" in x for x in probs(full, 9 * 1048576)))
    # H-F8: a key judged WITH the machine (fingerprint) also refuses more workers than CPUs and a cap above the memory
    mfp = {"cpus": 8, "cpuQuota": "no limit", "memTotalKiB": 16384000, "memLimit": "no limit"}
    wide = dict(full, workers=16, isolation="per-worker")
    t.case("schema: 16 workers on 8 CPUs is a PROBLEM when the machine is known, and no problem when it is not (a key alone cannot say)",
           any("16 workers are declared but this machine can use only 8 CPUs" in x for x in hardware_key_problems(wide, None, mfp)) and hardware_key_problems(wide) == []
           and hardware_key_problems(dict(full, workers=8, isolation="per-worker"), None, mfp) == [], str(hardware_key_problems(wide, None, mfp)))
    t.plant("H-F8-workers", any("only 8 CPUs" in x for x in hardware_key_problems(wide, None, mfp)))
    quota = dict(mfp, cpuQuota=2.0)
    t.case("schema: the CPU limit is the EFFECTIVE one: 4 workers under a cpu quota of 2 is a PROBLEM although the machine has 8 threads",
           any("only 2 CPUs" in x for x in hardware_key_problems(dict(full, workers=4, isolation="per-worker"), None, quota)), str(hardware_key_problems(dict(full, workers=4, isolation="per-worker"), None, quota)))
    huge = dict(full, memCap=dict(full["memCap"], gate="64G"))
    t.case("schema: a memCap.gate of 64G on a 15.6 GiB machine is a PROBLEM when the machine is known; 4G passes; `none` is never above",
           any("memCap.gate: 64G is above the 15.6 GiB" in x for x in hardware_key_problems(huge, None, mfp)) and hardware_key_problems(huge) == []
           and hardware_key_problems(full, None, mfp) == [] and hardware_key_problems(dict(full, memCap=dict(full["memCap"], gate="none")), None, mfp) == [],
           str(hardware_key_problems(huge, None, mfp)))
    t.plant("H-F8-memcap", any("memCap.gate: 64G is above" in x for x in hardware_key_problems(huge, None, mfp)))
    t.case("schema: a memory limit of the cgroup is the effective memory: a 4G cap under a 2 GiB cgroup limit is a PROBLEM",
           any("memCap.gate: 4G is above the 2.0 GiB" in x for x in hardware_key_problems(full, None, dict(mfp, memLimit=2 << 30))), str(hardware_key_problems(full, None, dict(mfp, memLimit=2 << 30))))
    t.case("schema: a fingerprint with a field that is not a number gives no machine verdict, and no crash",
           hardware_key_problems(wide, None, {"cpus": "not measured", "memTotalKiB": "not measured"}) == [])
    cfg_wide = write_cfg("wide.json", dict(good, hardware=wide))
    rc, out, _ = run_main(["check", "--config", cfg_wide, "--state-dir", st] + machine_args)
    t.case("check: 16 workers on the %d CPUs of this run prints a PROBLEM and exits 1" % FAKE_CPUS, rc == 1 and "PROBLEM  hardware.workers: 16 workers are declared but this machine can use only %d CPUs" % FAKE_CPUS in out, out)
    cfg_huge = write_cfg("huge.json", dict(good, hardware=huge))
    rc, out, _ = run_main(["record", "--config", cfg_huge, "--state-dir", os.path.join(tmp, "huge-state")] + machine_args)
    t.case("record: a memCap above the machine's memory is refused (exit 1), nothing is recorded", rc == 1 and "PROBLEM  hardware.memCap.gate: 64G" in out
           and not os.path.exists(os.path.join(tmp, "huge-state", RECORD)), out)
    t.case("schema: killedAs red is allowed with a WARNING", probs(dict(full, killedAs="red")) == []
           and any("killedAs is red" in x for x in hardware_key_warnings(dict(full, killedAs="red"))))
    # the same rule through `check`: a sweep record for this machine and gate command
    gate_cmd = "true"
    fp = machine(argparse.Namespace(proc_root=p("proc-ok"), sys_root=p("sys-ok"), wslconfig=None, wslconfig_values=None))[1]
    os.makedirs(st, exist_ok=True)
    with open(os.path.join(st, WORKERS_RECORD), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"fingerprint": fp, "gateSha256": hashlib.sha256(gate_cmd.encode()).hexdigest(), "peakKiB": 9 * 1048576}, f)
    capped = write_cfg("capped.json", dict(good, hardware=dict(full, memCap={"gate": "1G", "barrier": "1G", "mutant": "1G", "setup": "1G"})))
    rc, out, _ = run_main(["check", "--config", capped, "--state-dir", st] + machine_args)
    t.case("check: memCap.gate below the swept peak prints a PROBLEM and exits 1", rc == 1 and "PROBLEM  hardware.memCap.gate" in out, out)
    four = write_cfg("four.json", dict(good, hardware=dict(full, workers=4)))
    rc, out, _ = run_main(["check", "--config", four, "--state-dir", st] + machine_args)
    t.case("check: workers 4 with isolation none prints a PROBLEM and exits 1", rc == 1 and "PROBLEM  hardware.workers" in out, out)
    # every verdict line starts with the script stem (H-PD-38)
    lasts = []
    for argv in (["read"] + machine_args, ["read", "--proc-root", p("proc-meminfo-dir")], ["check", "--config", prop, "--state-dir", st],
                 ["check", "--config", dec, "--state-dir", st], ["record", "--config", prop, "--state-dir", st] + machine_args,
                 ["check", "--config", four, "--state-dir", st] + machine_args, ["check", "--config", os.path.join(tmp, "nope.json")]):
        _rc, o, _e = run_main(argv)
        lasts.append(o.strip().splitlines()[-1] if o.strip() else "")
    t.case("every subcommand's last stdout line starts with `hardware-probe: `", all(x.startswith("hardware-probe: ") for x in lasts), str(lasts))
    t.plant("H-PD-38", all(x.startswith("hardware-probe: ") for x in lasts) and not "counts: holds".startswith("hardware-probe: "))


def selftest_propose(t, p):
    tmp = tempfile.mkdtemp(prefix="hp-selftest-")
    MADE.append(tmp)
    try:
        _selftest_propose(t, p, tmp)
    finally:
        sdrlib.remove_tree(tmp, NAME)


def _selftest_propose(t, p, tmp):
    machine_args = ["--proc-root", p("proc-ok"), "--sys-root", p("sys-ok")]
    cfg = os.path.join(tmp, "pipeline.json")
    with open(cfg, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"gate": "true"}, f)
    st = os.path.join(tmp, "state")
    os.makedirs(st)
    base = ["propose", "--config", cfg, "--state-dir", st] + machine_args
    rc, out, err = run_main(base)
    t.case("propose: exit 0, ends with `hardware-probe: propose ok`, every figure marked",
           rc == 0 and out.strip().splitlines()[-1] == "hardware-probe: propose ok" and lint_marked(out) == [] and "UNMEASURED" in out, out)
    t.case("propose: no action means propose", run_main(["--config", cfg, "--state-dir", st] + machine_args)[1] == out)
    t.case("propose: workers are candidates, `default` first, never one number",
           out.index("candidate `default`") < out.index("candidate threads/4") and "propose workers: 12" not in out, out)
    t.case("propose: the isolation checklist, the swap policy and the six owner questions are there",
           "Redis index" in out and "MemorySwapMax=0" in out and len(re.findall(r"^propose question [a-f]:", out, re.M)) == 6, out)
    t.case("propose: memory caps name no figure from the CPU count and say UNCAPPED until a sweep exists",
           out.count("until then runs are UNCAPPED (UNMEASURED)") == 4 and "a quarter of memory total = 3.9 GiB, UNMEASURED" in out, out)
    t.case("propose: no sentence claims the installed RAM", "installed RAM" not in out and "installed memory" not in out)
    rc, out_np, _ = run_main(["propose", "--config", cfg, "--state-dir", st, "--proc-root", p("proc-no-pressure"), "--sys-root", p("sys-ok")])
    t.case("propose: a machine with no pressure files proposes nothing from pressure and exits 0",
           rc == 0 and "pressure" not in out_np, out_np)
    t.plant("H-PD-3", rc == 0 and "pressure" not in out_np)
    plain = os.path.join(tmp, "plain-dir")  # no repository and no --state-dir: the kernel's exit 2 `not a git repository` is read, not passed on
    os.makedirs(plain)
    here = os.getcwd()
    os.chdir(plain)
    try:
        rc_ng, out_ng, err_ng = run_main(["propose", "--config", cfg] + machine_args)
    finally:
        os.chdir(here)
    t.case("propose: outside any repository, with no --state-dir, consults no sweep record, says so, and exits 0",
           rc_ng == 0 and "no sweep record consulted" in out_ng and lint_marked(out_ng) == [], out_ng + err_ng)
    rc_bc, out_bc, err_bc = run_main(["propose", "--config", os.path.join(tmp, "no-such-config.json"), "--state-dir", st] + machine_args)
    t.case("propose: an unreadable --config prints the config error, not `a sweep exists for another machine`, and keeps exit 0",
           rc_bc == 0 and "the config could not be read (cannot read the config" in out_bc and "no-such-config.json" in out_bc
           and "another machine or command" not in out_bc and lint_marked(out_bc) == [], out_bc + err_bc)
    t.plant("H-REV-7", "the config could not be read" in out_bc and "another machine or command" not in out_bc)
    # H-F7: the errors the KERNEL raises (the base class SdrExit) are caught too: no main branch, and a committed pipeline.json that is not JSON
    def mkrepo(name, branch, cfg_text):
        d = os.path.join(tmp, name)
        os.makedirs(os.path.join(d, "docs", "process"))
        sdrlib.git(d, "init", "-q", "-b", branch)
        ident = ["-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
        sdrlib.git(d, *ident, "commit", "-q", "--allow-empty", "-m", "x")
        if cfg_text is not None:
            with open(os.path.join(d, "docs", "process", "pipeline.json"), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(cfg_text)
            sdrlib.git(d, "add", "-A")
            sdrlib.git(d, *ident, "commit", "-q", "-m", "cfg")
        return d
    for label, repo_k in (("no main branch", mkrepo("f7-nomain", "trunk", None)), ("an unreadable committed pipeline.json", mkrepo("f7-badcfg", "main", "{not json"))):
        rc_k, out_k, err_k = run_main(["propose", "--root", repo_k, "--state-dir", os.path.join(tmp, "f7-state")] + machine_args)
        ok_k = (rc_k == 0 and "the config could not be read" in out_k and out_k.strip().splitlines()[-1] == "hardware-probe: propose ok" and lint_marked(out_k) == []
                and "Traceback" not in err_k)
        t.case("propose: a repository with %s still prints the proposal (every figure UNMEASURED), says why no sweep was matched, exit 0" % label, ok_k, "%s\n%s%s" % (rc_k, out_k[-300:], err_k))
        if label == "no main branch":
            t.plant("H-F7-propose-sdrexit", ok_k)
    t.case("propose: the lint fails a hand-built unmarked figure", lint_marked("propose workers: 12") == ["propose workers: 12"]
           and lint_marked("propose workers: 12 UNMEASURED") == [] and lint_marked("propose workers: no number") == [])
    t.plant("H-PD-9", lint_marked("propose workers: 12") != [])
    saved = globals()["proposal_lines"]
    globals()["proposal_lines"] = lambda *x: ["propose workers: 12"]
    try:
        rc, o, _ = run_main(base)
    finally:
        globals()["proposal_lines"] = saved
    t.case("propose: an unmarked figure fails closed: exit 2, `internal error: unmarked figure`, nothing else",
           rc == 2 and o.strip() == "hardware-probe: internal error: unmarked figure", o)
    t.plant("H-PD-9", rc == 2 and "propose workers" not in o)
    rc, o, e = run_main(["propose", "--config", cfg, "--state-dir", st, "--proc-root", p("proc-meminfo-dir"), "--sys-root", p("sys-ok")])
    t.case("propose: an incomplete reading is exit 2 and prints no `propose` line", rc == 2 and "propose " not in o.replace("nothing is proposed", ""), o)
    rc, o, e = run_main(base + ["--json"])
    try:
        doc = json.loads(o)
        okj = isinstance(doc.get("lines"), list) and lint_marked("\n".join(doc["lines"])) == []
    except ValueError:
        okj = False
    t.case("propose --json: one object, every line marked, the summary line on stderr", okj and e.strip().splitlines()[-1] == "hardware-probe: propose ok", o)
    # the effective limits, not the raw counts: a cpu quota of 2 and a memory limit of 8 GiB on a machine reporting more
    limited = ["propose", "--config", cfg, "--state-dir", st, "--proc-root", p("proc-limited"), "--sys-root", p("sys-cgroup-limited")]
    rc, o, _ = run_main(limited)
    threads = parse_cpus()["value"]
    want = ["propose workers: candidate threads/%d = %d" % (d, int(math.ceil(min(threads, 2.0) / d))) for d in (4, 3, 2)]
    shown = [x for x in o.splitlines() if x.startswith("propose workers: candidate threads/")]
    t.case("propose: a cpu quota of 2 counts the candidates on 2 effective cpus, not on the %d threads, and says so" % threads,
           rc == 0 and shown and all(any(x.startswith(w) for w in want) for x in shown) and "effective cpus: the cgroup's cpu quota" in o
           and effective_cpus({"cpus": threads, "cpuQuota": 2.0}) == min(threads, 2.0), o)
    t.case("propose: a memory limit of 8 GiB under a 15.6 GiB total gives the examples on 8 GiB (2.0 and 4.0 GiB) and names the limit",
           "a quarter of the effective memory (the cgroup limit, not the 15.6 GiB total) = 2.0 GiB" in o and "half of the effective memory" in o
           and "= 4.0 GiB" in o and lint_marked(o) == [], o)
    t.plant("H-A-RF10", rc == 0 and "= 2.0 GiB" in o and "a quarter of memory total = 3.9 GiB" not in o)
    rc, o2, _ = run_main(["propose", "--config", cfg, "--state-dir", st, "--proc-root", p("proc-limited"), "--sys-root", p("sys-cgroup-max")])
    t.case("propose: a cgroup with no limit leaves the thread count and the total (`max` is not a number)", "effective" not in o2
           and "a quarter of memory total = 3.9 GiB" in o2, o2)
    fp = machine(argparse.Namespace(proc_root=p("proc-ok"), sys_root=p("sys-ok"), wslconfig=None, wslconfig_values=None))[1]
    sha = hashlib.sha256(b"true").hexdigest()
    rec = {"id": "sw1", "fingerprint": fp, "gateSha256": sha, "peakKiB": 2097152,
           "decision": {"verdict": "suggestion", "suggestion": 4, "spread": 0.3}}
    with open(os.path.join(st, WORKERS_RECORD), "w", encoding="utf-8", newline="\n") as f:
        json.dump(rec, f)
    rc, o, _ = run_main(base)
    t.case("propose: a matching sweep relabels workers `MEASURED by sweep` and gives the recorded peak as a lower bound",
           rc == 0 and "propose workers: 4; MEASURED by sweep sw1 on this fingerprint, spread 0.3 s" in o
           and "propose memCap gate: at least 2097152 KiB" in o and lint_marked(o) == [], o)
    with open(os.path.join(st, WORKERS_RECORD), "w", encoding="utf-8", newline="\n") as f:
        json.dump(dict(rec, decision={"verdict": "suggestion", "suggestion": 4, "spread": 0.3, "noisy": 3}), f)
    rc, o, _ = run_main(base)
    t.case("propose: the MEASURED workers line carries the sweep's noisy count", rc == 0 and ", noisy runs 3" in o, o)
    t.plant("H-REV-5b", ", noisy runs 3" in o)
    with open(os.path.join(st, WORKERS_RECORD), "w", encoding="utf-8", newline="\n") as f:
        json.dump(dict(rec, decision={"verdict": "no-recommendation", "noisy": 14}), f)
    rc, o, _ = run_main(base)
    t.case("propose: a no-recommendation sweep also shows its noisy count", rc == 0 and "no-recommendation, noisy runs 14" in o, o)
    with open(os.path.join(st, WORKERS_RECORD), "w", encoding="utf-8", newline="\n") as f:
        json.dump(dict(rec, fingerprint=dict(fp, cpus=fp["cpus"] + 3)), f)
    rc, o, _ = run_main(base)
    t.case("propose: a sweep for another fingerprint is ignored and said so",
           "a sweep exists for another machine or command: not used" in o and "MEASURED by sweep" not in o, o)
    with open(os.path.join(st, WORKERS_RECORD), "w", encoding="utf-8", newline="\n") as f:
        json.dump(dict(rec, gateSha256="0" * 64), f)
    rc, o, _ = run_main(base)
    t.case("propose: a sweep for another gate command is ignored and said so",
           "a sweep exists for another machine or command: not used" in o and "MEASURED by sweep" not in o, o)
    with open(os.path.join(st, WORKERS_RECORD), "w", encoding="utf-8", newline="\n") as f:
        json.dump(dict(rec, decision=[1, 2]), f)
    rc, o, e = run_main(base)
    t.case("propose: a sweep record whose decision is not an object is not used, with no traceback", rc == 0 and "Traceback" not in e
           and "no readable decision: not used" in o and "MEASURED by sweep" not in o, o + e)


def build_parser():
    ap = argparse.ArgumentParser(prog=NAME, description=__doc__.splitlines()[0])
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("action", nargs="?", choices=SUBCOMMANDS)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--proc-root", default="/proc")
    ap.add_argument("--sys-root", default="/sys")
    ap.add_argument("--root", help="the project root (default: the current directory, where a git repository is needed)")
    ap.add_argument("--config", help="read this pipeline.json instead of the main branch's committed copy (tests and fixtures)")
    ap.add_argument("--state-dir", help="keep the record here instead of <git common dir>/sdr")
    ap.add_argument("--check", action="store_true", help="the same as the `check` action")
    ap.add_argument("--wslconfig", help="the one Windows .wslconfig file to read; it is never searched for")
    ap.add_argument("--wslconfig-values", help="what the owner typed, for example memory=110GB,swap=320GB,processors=")
    return ap


def main(argv=None):
    a = build_parser().parse_args(argv)
    if a.selftest:
        return selftest()
    if a.check:
        if a.action not in (None, "check"):
            raise sdrlib.Cannot("--check and %s together: choose one" % a.action)
        a.action = "check"
    if a.json and a.action in ("record", "check"):
        raise sdrlib.Cannot("--json is for read and propose; %s prints text" % a.action)
    if a.action in (None, "propose"):
        return cmd_propose(a)
    if a.action == "read":
        return cmd_read(a)
    if a.action == "record":
        return cmd_record(a)
    if a.action == "check":
        return cmd_check(a)
    raise sdrlib.Cannot("unknown action %s" % a.action)


def guarded(argv):
    """sdrlib.guard around main. Under --json stdout carries ONE JSON object and nothing else on EVERY path: an error path (an incomplete
    reading, a usage error, a refused record) prints the guard's summary line on stderr and `{"error": <what was said>, "exit": <code>}` on stdout."""
    if "--json" not in argv or "--selftest" in argv:
        return sdrlib.guard(NAME, main, argv)
    out, err = io.StringIO(), io.StringIO()
    rc = sdrlib.EXIT_CANNOT
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = sdrlib.guard(NAME, main, argv)
        except SystemExit as e:  # argparse's own refusal
            rc = e.code if isinstance(e.code, int) else sdrlib.EXIT_CANNOT
    text = out.getvalue()
    try:
        is_object = isinstance(json.loads(text), dict)
    except ValueError:
        is_object = False
    sys.stderr.write(err.getvalue())
    if is_object:
        sys.stdout.write(text)
        return rc
    sys.stderr.write(text)  # the guard's summary line, last
    said = "; ".join(ln.strip() for ln in (err.getvalue() + text).splitlines() if ln.strip())
    sys.stdout.write(json.dumps({"error": said[:600] or "exit %d" % rc, "exit": rc}, indent=2) + "\n")
    return rc


if __name__ == "__main__":
    sys.exit(guarded(sys.argv[1:]))
