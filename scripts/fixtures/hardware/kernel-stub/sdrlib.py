"""Lane H's stand-in for lane K's kernel library.

It states what the REAL `scripts/sdrlib.py` does for the names lane H uses (checked against it at step H-23): the same assertions of
`kernel-contract.py` pass on this file and on the real one, which is what proves the contract tester can fail and passes. Only what lane H's
scripts use. Where the real library differs from the written INTERFACES-K-G.md text, the stub follows the library: a malformed SDR_TODAY, a
directory that is not a repository and a corrupt JSON file raise `SdrExit(EXIT_CANNOT, ...)` (exit code 2; a `Cannot` is the same thing, but
the library raises the base class); `read_rc` reads EVERY signal death (a negative return code, 129..192, 124) as `infrastructure: killed`,
capped or not; `guard` prints a summary line only for a refusal, an interrupt or a crash; `read_json` returns `default` for an absent file;
`write_json` does not create the parent directory; `canonical` returns a str.
Since H-F11 the cap logic (`capped_argv`: the 1 MiB floor, zero, the physical-memory ceiling, the probe of a cap other than 1G), the scope peak that
`run_capped` reports (`peakSource`), `main_branch`/`config` and the git wrapper's isolation (replace refs, grafts, hooks off, locale, no prompt) are
the real library's, restated, and the contract's probes tell each from a one-token edit. Not restated: see `NOT_COVERED` in `kernel-contract.py`.
"""
import errno
import fcntl
import fractions
import importlib.util
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time

EXIT_OK = 0
EXIT_REFUSED = 1
EXIT_CANNOT = 2
EXIT_SIGINT = 130
CAP_RE = re.compile(r"^\d+(\.\d+)?[KMGT]?$", re.ASCII)   # always used with fullmatch: `$` alone would accept a trailing newline
CAP_UNENFORCEABLE = "cap-unenforceable"
ENFORCER_PROBE = ("--scope", "--collect", "-q", "-p", "MemoryMax=1G", "-p", "MemorySwapMax=0", "true")
CAP_PROBED_BYTES = 1 << 30
CAP_MIN_BYTES = 1 << 20
CAP_UNITS = {"": 1, "K": 1 << 10, "M": 1 << 20, "G": 1 << 30, "T": 1 << 40}
CAP_TEXT_MAX = 40
ENFORCER_PROBE_S = 30
POLL_S = 0.05
CGROUP_ROOT = "/sys/fs/cgroup"
LOCK_ENV = "SDR_LOCK_FD"
TODAY_ENV = "SDR_TODAY"
CONFIG_PATH = "docs/process/pipeline.json"
MAIN_REF_FALLBACKS = ("main", "master")

class SdrExit(Exception):
    def __init__(self, code, message, state=None):
        Exception.__init__(self, message)
        self.code = code
        self.message = message
        self.state = state


class Refusal(SdrExit):
    def __init__(self, message, state=None):
        SdrExit.__init__(self, EXIT_REFUSED, message, state)


class Cannot(SdrExit):
    def __init__(self, message):
        SdrExit.__init__(self, EXIT_CANNOT, message, "doubtful")


def summary(name, text):
    line = "%s: %s" % (name, text)
    print(line)
    sys.stdout.flush()
    return line


def guard(name, fn, *args):
    try:
        return fn(*args)
    except SdrExit as e:
        sys.stderr.write("%s\n" % e.message)
        summary(name, "%s%s" % (e.state + ": " if e.state else "", e.message))
        return e.code
    except KeyboardInterrupt:
        summary(name, "interrupted")
        return EXIT_SIGINT
    except Exception as e:
        import traceback
        traceback.print_exc()
        summary(name, "crashed: %s: %s" % (type(e).__name__, e))
        return EXIT_CANNOT


def mono():
    return time.monotonic()


def today():
    v = os.environ.get(TODAY_ENV)
    if not v:
        return time.strftime("%Y-%m-%d")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        raise SdrExit(EXIT_CANNOT, "%s must be YYYY-MM-DD, got %r" % (TODAY_ENV, v))
    return v


class Reading:
    def __init__(self, code, reason=""):
        self.code = code
        self.reason = reason

    def __repr__(self):
        return "Reading(%r, %r)" % (self.code, self.reason)


def is_infrastructure_rc(rc):
    """A process ended from outside: any negative number (a signal), 129..192 (the shell's report of one) and 124 (timeout(1))."""
    return isinstance(rc, int) and not isinstance(rc, bool) and (rc < 0 or 129 <= rc <= 192 or rc == 124)


SUMMARY_LINE_FAIL = "exit 1 without the script's summary line last"


def read_rc(rc, kind="command", summary_ok=None, killed_as="infrastructure"):
    """The real library's reading of a return code (same answers, same reasons)."""
    if kind == "command":
        if rc == 0:
            return Reading(EXIT_OK)
        if is_infrastructure_rc(rc):
            if killed_as == "red":
                return Reading(EXIT_REFUSED, "killed (exit %s), read as red by hardware.killedAs" % rc)
            return Reading(EXIT_CANNOT, "infrastructure: killed")
        return Reading(EXIT_REFUSED, "exit %s" % rc)
    if rc == EXIT_OK:
        return Reading(EXIT_OK)
    if rc == EXIT_REFUSED:
        if summary_ok:
            return Reading(EXIT_REFUSED)
        return Reading(EXIT_CANNOT, SUMMARY_LINE_FAIL)
    if is_infrastructure_rc(rc):
        return Reading(EXIT_CANNOT, "infrastructure: killed")
    if rc == EXIT_CANNOT:
        return Reading(EXIT_CANNOT)
    return Reading(EXIT_CANNOT, "exit %s read as 2 (outside 0 and 1)" % rc)


class Res:
    def __init__(self, rc, out, err):
        self.rc = rc
        self.out = out
        self.err = err.decode("utf-8", "replace").strip() if isinstance(err, bytes) else err.strip()
        self.text = out.decode("utf-8", "replace").strip()


_GIT_ENV_DROP = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
                 "GIT_NAMESPACE", "GIT_COMMON_DIR")
_GIT_PATHSPEC_ENV = ("GIT_LITERAL_PATHSPECS", "GIT_GLOB_PATHSPECS", "GIT_NOGLOB_PATHSPECS", "GIT_ICASE_PATHSPECS")   # the real GIT_PATHSPEC_ENV: never the caller's


DUBIOUS_NOTE = ("git refused this repository as 'dubious ownership' (safe.directory). GIT_CONFIG* variables are ignored by design: "
                "set safe.directory in your git config (git config --global --add safe.directory <the repository>).")


def git_refusal_note(text):
    """The real library's."""
    low = (text or "").lower()
    return DUBIOUS_NOTE if "dubious ownership" in low or "safe.directory" in low else ""


def repository_refusal(root):
    """The real library's: DUBIOUS_NOTE (after a semicolon) when `root` is a repository git refuses as someone else's, else ''."""
    if not os.path.isdir(root):
        return ""
    r = git(root, "rev-parse", "--git-dir")
    return "; " + git_refusal_note(r.err) if r.rc != 0 and git_refusal_note(r.err) else ""


def project_env(env=None):
    """The real library's: the environment a project's own command starts with, without the variables that point git at one repository."""
    out = dict(env if env is not None else os.environ)
    for name in _GIT_ENV_DROP:
        out.pop(name, None)
    if WINDOWS:
        _win_user_env(out)   # the real library's Windows branch, copied so the definitions compare equal; never taken here (WINDOWS is False)
    return out


def _redirects_git(name):
    return name in _GIT_ENV_DROP or name.startswith("GIT_CONFIG")


def scrub_git_environ(environ=None):
    """The real library's: remove from `environ` (default: the process's) what redirects git or injects configuration; returns what was removed."""
    env = os.environ if environ is None else environ
    return {k: env.pop(k) for k in [k for k in env if _redirects_git(k)]}


class git_isolation(object):
    """The real library's: the scrub, and GIT_CEILING_DIRECTORIES at the parent of `scratch` (default: the tempfile directory); `with`, or start() and stop()."""

    def __init__(self, scratch=None):
        self.ceiling = os.path.realpath(tempfile.gettempdir()) if scratch is None else os.path.dirname(os.path.realpath(scratch))
        self._saved = None

    def start(self):
        self._saved = (dict(os.environ), os.environ.get("GIT_CEILING_DIRECTORIES"))
        scrub_git_environ()
        os.environ["GIT_CEILING_DIRECTORIES"] = self.ceiling
        return self

    def stop(self):
        if self._saved is None:
            return
        scrub_git_environ()
        os.environ.update({k: v for k, v in self._saved[0].items() if _redirects_git(k)})
        if self._saved[1] is None:
            os.environ.pop("GIT_CEILING_DIRECTORIES", None)
        else:
            os.environ["GIT_CEILING_DIRECTORIES"] = self._saved[1]
        self._saved = None

    __enter__ = start

    def __exit__(self, *exc):
        self.stop()
        return False


_GIT_PATH = []


def git_bin():
    """git by absolute path, found once (the real library's)."""
    if not _GIT_PATH:
        found = shutil.which("git")
        if not found:
            raise SdrExit(EXIT_CANNOT, "git is not installed")
        _GIT_PATH.append(os.path.abspath(found))
    return _GIT_PATH[0]


def git_env(literal=False):
    """The real library's, except GIT_NO_REPLACE_OBJECTS: the `--no-replace-objects` option carries it here (the answers are the same; a probe tells them apart)."""
    env = {k: v for k, v in os.environ.items() if k not in _GIT_ENV_DROP and k not in _GIT_PATHSPEC_ENV and not k.startswith("GIT_CONFIG")}
    env["GIT_GRAFT_FILE"] = os.devnull
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["LC_ALL"] = "C"
    env.pop(LOCK_ENV, None)
    if literal:
        env["GIT_LITERAL_PATHSPECS"] = "1"
    return env


def git(root, *args, hooks=False, input=None, literal=False):
    fixed = ["-c", "core.fsmonitor=false", "-c", "diff.external=", "-c", "advice.graftFileDeprecated=false"]
    if not hooks:
        fixed += ["-c", "core.hooksPath=%s" % os.devnull]
    argv = [git_bin(), "--no-replace-objects", "-C", str(root)] + fixed + list(args)
    data = input.encode("utf-8") if isinstance(input, str) else input
    try:
        p = subprocess.run(argv, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=git_env(literal))
    except OSError as e:
        raise SdrExit(EXIT_CANNOT, "git could not start: %s" % e)
    return Res(p.returncode, p.stdout, p.stderr)


def gitq(root, *args, **kw):
    r = git(root, *args, **kw)
    return r.text if r.rc == 0 else None


def git_dir(root):
    out = gitq(root, "rev-parse", "--git-common-dir")
    if not out:
        raise SdrExit(EXIT_CANNOT, "not a git repository: %s%s" % (root, repository_refusal(root)))
    return os.path.realpath(out if os.path.isabs(out) else os.path.join(str(root), out))


def store_dir(root):
    return os.path.join(git_dir(root), "sdr")


def resolve(root, rev):
    return gitq(root, "rev-parse", "--verify", "--quiet", "%s^{commit}" % rev)


def _config_at(root, ref):
    r = git(root, "show", "%s:%s" % (ref, CONFIG_PATH))
    if r.rc != 0:
        return {}
    try:
        cfg = json.loads(r.out.decode("utf-8"))
    except ValueError as e:
        raise SdrExit(EXIT_CANNOT, "%s on %s is not valid JSON: %s" % (CONFIG_PATH, ref, e))
    if not isinstance(cfg, dict):
        raise SdrExit(EXIT_CANNOT, "%s on %s is not an object" % (CONFIG_PATH, ref))
    return cfg


def main_branch(root):
    for cand in MAIN_REF_FALLBACKS:
        if resolve(root, "refs/heads/" + cand):
            cfg = _config_at(root, "refs/heads/" + cand)
            name = cfg["mainBranch"] if "mainBranch" in cfg else cand
            if not isinstance(name, str) or not name:
                raise SdrExit(EXIT_CANNOT, "%s `mainBranch` must be a branch name (a non-empty string), got %r" % (CONFIG_PATH, name))
            if name != cand and resolve(root, "refs/heads/" + name):
                return name
            return cand
    raise SdrExit(EXIT_CANNOT, "no main branch (neither refs/heads/main nor refs/heads/master)%s" % repository_refusal(root))


def main_ref(root):
    return "refs/heads/" + main_branch(root)


def config(root):
    return _config_at(root, main_ref(root))


KILLED_AS = ("infrastructure", "red")


def hardware(root):
    """The `hardware` key of main's pipeline.json, as the real library returns it (status as written, None when the key is absent or null)."""
    cfg = config(root)
    hw = cfg["hardware"] if cfg.get("hardware") is not None else {}
    if not isinstance(hw, dict):
        raise SdrExit(EXIT_CANNOT, "pipeline.json `hardware` is not an object")
    cap = hw["memCap"] if "memCap" in hw else {}
    if not isinstance(cap, dict):
        raise SdrExit(EXIT_CANNOT, "pipeline.json `hardware.memCap` is not an object")
    killed = hw["killedAs"] if "killedAs" in hw else KILLED_AS[0]
    if killed not in KILLED_AS:
        raise SdrExit(EXIT_CANNOT, "hardware.killedAs must be one of %s, got %r" % (", ".join(KILLED_AS), killed))
    return {"status": hw.get("status"), "workers": hw.get("workers", "default"), "isolation": hw.get("isolation", "none"),
            "memCap": {k: cap.get(k, "none") for k in ("gate", "barrier", "mutant", "setup")},
            "killedAs": killed}


def is_link(st_or_path):
    """The real library's POSIX answer: True for a symbolic link (an os.stat_result from lstat, or a path lstat'ed here; a path that
    cannot be read is False). The native Windows reparse-point half is not restated (lane H's probes run on POSIX)."""
    st = st_or_path
    if not isinstance(st, os.stat_result):
        try:
            st = os.lstat(st_or_path)
        except (OSError, ValueError):
            return False
    return stat.S_ISLNK(st.st_mode)


def remove_tree(path, who):
    """Remove a tree, and say on stderr when any of it is left (`shutil.rmtree(..., ignore_errors=True)` once left the self-tests' folders
    behind on native Windows, in silence).

    On native Windows git writes the object files of a repository read-only, and `rmtree` cannot delete a read-only file: a failed unlink
    or rmdir clears the read-only bit (never through a symbolic link or a junction: `is_link`) and is retried once. Any other failed step is
    not retried. True when nothing is left (or nothing was there); False, after one stderr line `<who>: could not remove <path> entirely:
    <why>`, when something is."""
    if not os.path.lexists(path):
        return True
    seen = {"first": None, "retry": None}

    def handler(func, p, exc):
        try:
            if seen["first"] is None:
                seen["first"] = exc if sys.version_info >= (3, 12) else exc[1]
            if func in (os.unlink, os.remove, os.rmdir):  # compared at call time, so a patched os.unlink still matches
                st = os.lstat(p)
                if not is_link(st):  # a symbolic link, or on native Windows any reparse point (a junction too)
                    os.chmod(p, st.st_mode | stat.S_IWRITE)
                try:
                    func(p)
                except Exception as retry_exc:
                    if seen["retry"] is None:  # the first failing retry names the cause; a later "Directory not empty" does not
                        seen["retry"] = retry_exc
        except Exception:  # never re-raised: the removal goes on, and what is left is said below
            pass
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=handler)
    else:
        shutil.rmtree(path, onerror=handler)
    if os.path.lexists(path):
        why = seen["retry"] if seen["retry"] is not None else seen["first"]
        print("%s: could not remove %s entirely: %s" % (who, path, why if why is not None else "unknown"), file=sys.stderr)
        return False
    return True



# The native Windows layer as POSIX sees it (the four hardware scripts dispatch on WINDOWS and mark their POSIX-only selftest cases): the real
# library's POSIX answers, restated. Its Windows half is not restated (lane H's probes run on POSIX).
WINDOWS = False
NOT_RUN = []
REPLACE_RETRY_S = 2
REPLACE_STEP_S = 0.02


def _win_user_env(env):
    """Named by project_env's Windows branch (a copy of the real library's) and never reached: WINDOWS is False in the stub."""
    raise RuntimeError("the kernel stub has no native Windows layer")


def posix_only(facility, case):
    """The real library's POSIX answer: the case runs (False); nothing is printed or recorded."""
    return False


def not_run_suffix():
    """The real library's POSIX answer: the empty string (the last line of a selftest is unchanged)."""
    return ""


def open_no_link(path, flags, mode=0o644):
    """The real library's POSIX answer: os.open that never goes through a symbolic link at the name (O_NOFOLLOW: a link is OSError ELOOP)."""
    return os.open(path, flags | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0), mode)


_SIBLINGS = {}


def load_sibling(filename, modname):
    """A script that sits next to this module, loaded once; one that cannot be loaded (or that exits at import) is exit 2."""
    if filename not in _SIBLINGS:
        here = os.path.dirname(os.path.abspath(__file__))
        spec = importlib.util.spec_from_file_location(modname, os.path.join(here, filename))
        try:
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        except (Exception, SystemExit) as exc:
            raise SdrExit(EXIT_CANNOT, "cannot load %s: %s" % (filename, exc))
        _SIBLINGS[filename] = mod
    return _SIBLINGS[filename]


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def fsync_dir(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_atomic(path, data):
    """bytes or str: a temp file beside it, fsync, rename, fsync the directory. A failure leaves the old file and no temp file."""
    raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
    d = os.path.dirname(os.path.abspath(path))
    tmp = "%s.tmp%d" % (os.path.abspath(path), os.getpid())
    try:
        with open(tmp, "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    fd = os.open(d, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_json(path, obj):
    write_atomic(path, canonical(obj) + "\n")


def read_json(path, default=None):
    if not os.path.exists(path):
        return default
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        raise SdrExit(EXIT_CANNOT, "%s exists and cannot be read: %s" % (path, e))


def returncode_of(status):
    """A wait status -> the return code: the exit code, or the NEGATIVE signal number for a child a signal ended."""
    if os.WIFSIGNALED(status):
        return -os.WTERMSIG(status)
    if os.WIFEXITED(status):
        return os.WEXITSTATUS(status)
    return status


def cgroup_path(pid):
    try:
        with open("/proc/%s/cgroup" % pid, encoding="utf-8") as fh:
            return next((ln[3:].strip() for ln in fh if ln.startswith("0::")), "")
    except OSError:
        return ""


def scope_peak_kib(pid):
    """The peak (KiB) the kernel recorded for the systemd scope `pid` is in, or None (not in a scope, this process's own scope, unreadable)."""
    try:
        path = cgroup_path(pid)
        if not path.endswith(".scope") or "/run-" not in path or path == cgroup_path("self"):
            return None
        with open("%s%s/memory.peak" % (CGROUP_ROOT, path), encoding="ascii") as fh:
            return int(fh.read().strip()) // 1024
    except (OSError, ValueError):
        return None


def wait_child(proc, timeout=None):
    """(return code, peak resident set in KiB): polled every POLL_S, the scope's memory.peak left in `proc.scope_peak_kib`; `timeout` raises
    subprocess.TimeoutExpired and does not reap."""
    if not hasattr(os, "wait4"):
        return proc.wait(timeout=timeout), None
    deadline = None if timeout is None else mono() + timeout
    while True:
        pid, status, usage = os.wait4(proc.pid, os.WNOHANG)
        if pid:
            proc.returncode = returncode_of(status)
            return proc.returncode, int(usage.ru_maxrss)
        seen = scope_peak_kib(proc.pid)
        if seen is not None:
            proc.scope_peak_kib = max(seen, getattr(proc, "scope_peak_kib", 0))
        if deadline is not None and mono() >= deadline:
            raise subprocess.TimeoutExpired(proc.args, timeout)
        time.sleep(POLL_S)


def loadavg():
    try:
        with open("/proc/loadavg", encoding="ascii") as f:
            return float(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        return None


def find_enforcer():
    exe = shutil.which("systemd-run")
    if not exe:
        return None
    for extra in ([], ["--user"]):
        try:
            p = subprocess.run([exe] + extra + list(ENFORCER_PROBE), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=ENFORCER_PROBE_S)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if p.returncode == 0:
            return [exe] + extra
    return None


def cap_is_size(cap):
    if not isinstance(cap, str) or not CAP_RE.fullmatch(cap):
        return False
    return float(cap.rstrip("KMGT")) > 0


def physical_memory_bytes():
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (ValueError, OSError, AttributeError):
        pass
    try:
        with open("/proc/meminfo", encoding="ascii") as fh:
            for ln in fh:
                if ln.startswith("MemTotal:"):
                    return int(ln.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


def cap_bytes(cap):
    """The whole bytes a size cap names; ValueError for a non-size, a fraction of a byte, below 1 MiB or above the physical memory."""
    if not cap_is_size(cap) or len(cap) > CAP_TEXT_MAX:
        raise ValueError("a memory cap is a size such as 24G or 512M, got %r" % (cap,))
    unit = cap[-1] if cap[-1] in "KMGT" else ""
    number = cap[:-1] if unit else cap
    try:
        value = fractions.Fraction(number) * CAP_UNITS[unit]
    except (ValueError, ZeroDivisionError):
        raise ValueError("a memory cap is a size such as 24G or 512M, got %r" % (cap,))
    if value.denominator != 1:
        raise ValueError("the memory cap %s is not a whole number of bytes" % cap)
    n = int(value)
    if n < CAP_MIN_BYTES:
        raise ValueError("the memory cap %s is below the minimum of 1 MiB" % cap)
    ram = physical_memory_bytes()
    if ram is not None and n > ram:
        raise ValueError("the memory cap %s is larger than this machine's physical memory (%d bytes)" % (cap, ram))
    return n


def scope_argv(enforcer, cap):
    return list(enforcer) + ["--scope", "--collect", "-q", "-p", "MemoryMax=%s" % cap, "-p", "MemorySwapMax=0"]


def capped_argv(cap, argv):
    n = cap_bytes(cap)
    enforcer = find_enforcer()
    if enforcer is None:
        raise RuntimeError(CAP_UNENFORCEABLE)
    prefix = scope_argv(enforcer, cap)
    if n != CAP_PROBED_BYTES:
        try:
            p = subprocess.run(prefix + ["true"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=ENFORCER_PROBE_S)
            ok = p.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            ok = False
        if not ok:
            raise RuntimeError(CAP_UNENFORCEABLE)
    return prefix + list(argv)


def run_capped(cmd, cwd, env, cap, timeout_s, log_path):
    """The real library's run_capped without `marker` and `pass_fds` (no lane-H script passes them)."""
    argv = ["/bin/sh", "-c", cmd]
    if cap is not None:
        argv = capped_argv(cap, argv)
    env = project_env(env)
    env.pop(LOCK_ENV, None)
    load0, t0 = loadavg(), mono()
    timed_out = False
    try:
        with open(log_path, "wb") as logfh:
            proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=logfh, stderr=subprocess.STDOUT, start_new_session=True)
            try:
                try:
                    rc, peak = wait_child(proc, timeout_s)
                except subprocess.TimeoutExpired:
                    timed_out = True
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except OSError:
                        pass
                    rc, peak = wait_child(proc)
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except OSError:
                    pass
            except BaseException:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except OSError:
                    pass
                raise
    except OSError as exc:
        raise Cannot("the command could not start: %s" % exc)
    duration, load1 = mono() - t0, loadavg()
    reading = Reading(EXIT_CANNOT, "timeout after %ss" % timeout_s) if timed_out else read_rc(rc, "command")
    scope = getattr(proc, "scope_peak_kib", None)
    if scope:
        peak = scope
    return {"rc": rc, "reading": reading, "durationS": duration, "timedOut": timed_out, "peakRssKiB": peak,
            "peakSource": "cgroup" if scope else "floor",
            "load": [load0, load1] if load0 is not None and load1 is not None else None, "logBytes": os.path.getsize(log_path)}


LOCK_WAIT_S = 1800
LOCK_WAIT_ENV = "SDR_LOCK_WAIT_S"


def lock_wait():
    """How long a lock waits: LOCK_WAIT_S, or the positive number of SDR_LOCK_WAIT_S (a malformed one is exit 2)."""
    v = os.environ.get(LOCK_WAIT_ENV)
    if v is None:
        return LOCK_WAIT_S
    try:
        n = float(v)
    except ValueError:
        n = float("nan")
    if n != n or n in (float("inf"), float("-inf")) or n <= 0:
        raise SdrExit(EXIT_CANNOT, "%s must be a positive number of seconds, got %r" % (LOCK_WAIT_ENV, v))
    return n


class LockToken:
    """The open descriptor that holds a lock; a context manager that releases it."""

    def __init__(self, path, fd):
        self.path = path
        self.fd = fd

    def release(self):
        try:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            os.close(self.fd)
        except OSError:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.release()
        return False


def lock(path, timeout, info=True):
    """The kernel lock on `path` (flock, exclusive): WAIT up to `timeout` seconds (monotonic); a timeout is exit 2 `lock-timeout`, never a refusal.
    Another process holding it makes this one wait; a holder that dies releases it."""
    path = os.path.abspath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    limit = time.monotonic() + max(timeout, 0)
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError as exc:
            if exc.errno not in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK):
                os.close(fd)
                raise SdrExit(EXIT_CANNOT, "the file system refuses the lock %s: %s" % (path, exc), "lock-unavailable")
            if time.monotonic() >= limit:
                os.close(fd)
                raise SdrExit(EXIT_CANNOT, "lock %s not taken within %ss" % (path, timeout), "lock-timeout")
            time.sleep(0.02)
    return LockToken(path, fd)
