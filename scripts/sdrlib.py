#!/usr/bin/env python3
"""sdrlib: the one module the shipped scripts share. A library, not a command (no CLI, no selftest).

Why one module: a fact written in two scripts drifts. The binding of a verification to the change it judged, the one git
wrapper, the locks, the atomic writes, the reader of a return code and the markdown readers are each written here once and
imported by every script that needs them. Its tests are `scripts/check-kernel.py`.

What is in it:

  exit codes   0 pass, 1 refused, 2 could not decide; `guard` turns an uncaught exception into 2, never into 1
  running      `run` starts one of our scripts and `run_command` a project's command; `read_rc` is the one reader of a
               return code (SIGKILL is infrastructure, never a red)
  capped       `run_capped`: a project's command in its own session, output to a log file, optionally in a memory-limited
               systemd scope (`find_enforcer` finds one by running it; a cap that cannot be enforced is refused, never ignored)
  git          one wrapper: fully qualified refs, no replace objects, a scrubbed environment, no hooks on a read
               `scrub_git_environ` and `git_isolation`: a script that starts git by hand, or builds scratch repositories, never reaches the caller's repository
  config       `pipeline.json` as the main branch has it (never the working tree's copy), and its `hardware` key
  bindings     B (the change) and T (the tree), the two exclusion lists, `code_hash`, `binding_status` in branch and frozen mode
  files        atomic canonical JSON, `append` (the one way to append to a shared file), locks that wait, a write-once publish
  markdown     fence, table and section readers, and `load_sibling`
  time         monotonic for every duration; the wall clock only for a day label (`SDR_TODAY` fixes it)

Python 3.11 or later, standard library only. A script imports it through the bootstrap block below and therefore also runs
under `python3 -I`.
"""

import contextlib
import datetime
import errno
import fractions
import hashlib
import importlib.util
import json
import math
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import unicodedata

sys.dont_write_bytecode = True

# ---------------------------------------------------------------------------
# The bootstrap block: byte-identical at the head of every script that imports this module (an invariant compares it
# with this constant). It puts the script's own directory on sys.path, imports this module and exits 2
# `cannot import sdrlib` on any failure (a syntax error in this file included).
# ---------------------------------------------------------------------------
BOOTSTRAP_BLOCK = '''# --- sdrlib bootstrap: byte-identical in every script that imports it, compared by check-consistency.py ---
import os as _os, sys as _sys
_sys.dont_write_bytecode = True
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
try:
    import sdrlib
except Exception as _exc:
    _sys.stderr.write("cannot import sdrlib: %s\\n" % _exc)
    _sys.exit(2)
# --- end bootstrap ---
'''

# Exit codes: 0 pass; 1 refused, not done, red; 2 could not decide (usage, not a repository, unreadable input,
# infrastructure). 2 is never read as a pass.
EXIT_OK = 0
EXIT_REFUSED = 1
EXIT_CANNOT = 2
EXIT_SIGINT = 130

STORE_NAME = "sdr"                          # the directory under the git common directory where scripts keep their records
CONFIG_PATH = "docs/process/pipeline.json"
MAIN_REF_FALLBACKS = ("main", "master")
# What a hash ignores: ARTIFACTS ONLY, never a directory. Each entry is a regular expression that must match a whole path
# (root-anchored, `/`-separated, case-sensitive); everything no entry names is code, including every script, hook, command, template
# and skill under `.specify/`, `.claude/`, `specs/` or `docs/` (an unattended pipeline RUNS those). The two lists are defined once here
# (an invariant fails a literal copy anywhere else in scripts/); `excluded` / `is_artifact` apply them.
# The tree key ignores the feature artifacts the verifier and the receipt write: the report and the other markdown of a feature, its
# checklists, and the receipt.
TREE_EXCLUDE = (
    r"specs/[^/]+/[^/]+\.md",
    r"specs/[^/]+/checklists/[^/]+\.md",
    r"specs/[^/]+/gate-receipt\.json",
)
# A code hash ignores those plus the project's markdown under docs/ (the roadmap and its history included), the pipeline's own json
# under docs/process/ (its gate command is bound by the main-gate record's commandSha256 and read from main's committed copy), the
# constitution (`.specify/memory/*.md`) and Spec Kit's untracked pointer.
CODE_EXCLUDE = (
    *TREE_EXCLUDE,
    r"docs/(?:[^/]+/)*[^/]+\.md",
    r"docs/process/[^/]+\.json",
    r"\.specify/memory/[^/]+\.md",
    r"\.specify/feature\.json",
)
NOTHING_TO_VERIFY = "nothing to verify"
EMPTY = "empty"
TODAY_ENV = "SDR_TODAY"
LOCK_ENV = "SDR_LOCK_FD"
LOCK_WAIT_S = 1800         # how long a lock waits by default (NOT MEASURED; the number was ported)
LOCK_WAIT_ENV = "SDR_LOCK_WAIT_S"
ABANDONED_NOTE = "; a descendant that left the process group (setsid) was left running and still holds the pipes"
KILL_GRACE_S = 3           # after a timeout's group kill, how long to wait for the pipes to close (a setsid descendant keeps them)

# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class SdrExit(Exception):
    """A script ends with `code` and says why. `state` names a reason that is not a verdict (`doubtful`, `lock-timeout`,
    `lock-unavailable`, `lock-forged`)."""

    def __init__(self, code, message, state=None):
        Exception.__init__(self, message)
        self.code = code
        self.message = message
        self.state = state


class Refusal(SdrExit):
    """Exit 1: refused, nothing written."""

    def __init__(self, message, state=None):
        SdrExit.__init__(self, EXIT_REFUSED, message, state)


class Cannot(SdrExit):
    """Exit 2: the evidence cannot be read or contradicts itself, or the infrastructure failed."""

    def __init__(self, message):
        SdrExit.__init__(self, EXIT_CANNOT, message, "doubtful")


class Terminated(BaseException):
    """Raised in the main thread by the handler `exit_on_signals` installs (SIGTERM, SIGHUP, SIGINT: a SIGINT is this, never a KeyboardInterrupt, so it is handled once). A BaseException, so no
    `except Exception` and no `except SystemExit` of a case swallows it: it unwinds through every `finally` and the process
    then exits 128 + `signum`."""

    def __init__(self, signum):
        BaseException.__init__(self, signum)
        self.signum = signum


def exit_on_signals(names=("SIGTERM", "SIGHUP", "SIGINT")):
    """Install a one-shot handler for each of `names`: the first signal restores the previous handlers (a second one is
    the default action again) and raises Terminated(signum) in the main thread. Returns a function that restores the previous
    handlers; called twice it does nothing the second time. Outside the main thread nothing is installed."""
    previous = {}

    def restore():
        while previous:
            sig, old = previous.popitem()
            try:
                signal.signal(sig, old)
            except (OSError, ValueError, TypeError):
                pass

    def handler(signum, _frame):
        restore()
        raise Terminated(signum)
    for name in names:
        sig = getattr(signal, name, None)
        if sig is None:
            continue
        try:
            previous[sig] = signal.signal(sig, handler)
        except (OSError, ValueError):  # not the main thread
            pass
    return restore


def other_thread_names():
    """The names of the live threads of this process other than the calling one, comma-joined: what a refusal that cannot hold a signal
    names. A thread the `threading` module does not know (started through `_thread`, or natively by an extension, an agent or a profiler)
    has no name: when the operating system lists more threads than `threading` names, the text says `a thread not started through threading`."""
    names = [t.name for t in threading.enumerate() if t is not threading.current_thread()]
    listed = _os_thread_count()
    if listed is not None and listed > len(threading.enumerate()):
        names.append("a thread not started through threading")
    return ", ".join(names)


def _os_thread_count():
    """The number of threads the operating system lists for this process (`/proc/self/task`), or None where there is no such listing."""
    if not os.path.isdir("/proc/self/task"):
        return None
    return len(os.listdir("/proc/self/task"))


def _one_os_thread():
    """False when the operating system lists more than one thread of this process (`/proc/self/task`); True where it lists one, or where there
    is no such listing (only the threads `threading` knows are then seen). It also sees a thread whose `join()` has returned and that is still
    exiting."""
    listed = _os_thread_count()
    return listed is None or listed == 1


def signals_holdable():
    """True when `signals_held` can hold a signal: the caller is the main thread, no other thread `threading` knows is alive, and the
    operating system lists one thread of this process (`/proc/self/task`: a thread started through `_thread` or natively is counted there).
    A per-thread mask does not hold a process-directed signal while another thread is alive (measured: the handler ran inside the block),
    so a caller that must not lose a record asks this before it starts the work the record is about. Where the system has no
    `/proc/self/task`, a thread not started through `threading` is not seen. A `Dummy-<n>` entry of `threading` (a thread started through
    `_thread` that called `threading.current_thread()`; Python never removes it, even after that thread ended) makes this False for the rest
    of the process: a refusal, the safe direction."""
    return threading.current_thread() is threading.main_thread() and threading.active_count() <= 1 and _one_os_thread()


@contextlib.contextmanager
def signals_held(names=("SIGTERM", "SIGHUP", "SIGINT")):
    """Hold the signals `names` back for the duration of the block (they stay pending and are delivered, so the handler runs, when the
    block ends). For a phase that writes a record and must finish it. Where the mask cannot be set nothing is held. It is a per-thread
    mask: called outside the main thread or while another thread of this process is alive (`signals_holdable` False) it refuses at entry,
    before anything is held, with Cannot (exit 2, state `doubtful`) naming the other live threads, instead of holding nothing in silence
    (where the system has no `/proc/self/task`, a thread not started through `threading` is not seen)."""
    if not signals_holdable():
        raise Cannot("signals cannot be held while another thread of this process is alive (%s): a per-thread mask lets the signal through "
                     "(measured)" % other_thread_names())
    sigs = {getattr(signal, n) for n in names if hasattr(signal, n)}
    try:
        old = signal.pthread_sigmask(signal.SIG_BLOCK, sigs)
    except (AttributeError, ValueError, OSError):
        yield
        return
    try:
        yield
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, old)


SPAWN_HELD = ("SIGINT", "SIGTERM", "SIGHUP")   # held by `_SpawnHold` from before a command's fork until its kill guard (#2)


class _SpawnHold(object):
    """Hold the signals `names` from before a child is created until it is bound to the caller's kill-on-exception guard (#2).

    `start()` (the constructor calls it unless `start=False`; the two callers bind the object first and call `start()` as the first
    statement of the `try` whose except releases, so no raise between the swap and that `try` can leave a recorder behind), in the main
    thread, swaps every named signal whose `signal.getsignal()` is callable (a Python handler: the default SIGINT handler,
    `exit_on_signals`' handler) for a recorder; a signal with no Python handler (SIG_DFL, SIG_IGN) is left alone, so an ignored signal
    stays inherited by the child and a default SIGTERM ends the process at once, as before. A `signal.signal` error (OSError, ValueError)
    holds nothing for that signal; such an error raised by another signal's handler while the recorders go in (an alarm handler raising
    TimeoutError) is not swallowed: it propagates and every recorder is released. In any other thread it holds nothing (no signal handler
    runs there). The signal mask is never touched, so the child starts with the caller's blocked and ignored sets.
    `release()` puts every swapped handler back (again in a `finally`, for each slot that still holds the recorder: a one-shot handler that
    ran mid-restore and put back its own previous handlers is not reinstalled), then raises each recorded signal once, in arrival order,
    de-duplicated. It is idempotent, and a call that was interrupted before every slot was back (at its entry, or in its `finally`) can
    be made again: the callers' guards call it again before they kill the group. Once `release()` has begun the recorder forwards a signal
    to the handler it replaced, so a slot that a second signal kept from being restored is never deaf; the replaced handler is stored
    before the recorder goes in, so a signal handled while the recorders go in cannot leave one installed and unknown. When one handler
    raises, the call ends with that exception and any other signal recorded in the same window is not raised (the caller is already
    unwinding through the group kill; a `Terminated(15)` may arrive as the `KeyboardInterrupt` of an earlier SIGINT).
    What is left: two handlers that raise within a few bytecodes of each other (one ending a `try`, the next landing before the `except`
    that would release) can still leave a recorder installed; one raising handler cannot (measured on the probes, not proven)."""

    def __init__(self, names=SPAWN_HELD, start=True):
        self.names = names
        self.releasing = False                           # release() has begun: the recorder forwards
        self.done = False                                # every slot is back: release() returns at once
        self.old = {}
        self.saved = {}                                  # the replaced handlers, kept after release() for the recorder to forward to
        self.got = []
        if start:
            self.start()

    def start(self):
        if threading.current_thread() is not threading.main_thread():
            return
        try:
            for name in self.names:
                sig = getattr(signal, name, None)
                if sig is None:
                    continue
                handler = signal.getsignal(sig)
                if not callable(handler):
                    continue
                self.old[sig] = self.saved[sig] = handler  # stored BEFORE the swap: a handler raising as the swap returns still has it put back
                try:
                    signal.signal(sig, self._record)
                except (OSError, ValueError):
                    if signal.getsignal(sig) == self._record:
                        raise                                  # a handler's own error after the swap: the outer except releases every recorder
                    self.old.pop(sig, None)
                    self.saved.pop(sig, None)
        except BaseException:  # a signal handled while the recorders go in: none of them stays installed
            self.release()
            raise

    def _record(self, signum, frame):
        if self.releasing and callable(self.saved.get(signum)):
            return self.saved[signum](signum, frame)       # release() has begun: the caller's handler, never a dead recorder
        self.got.append(signum)

    def release(self):
        if self.done:
            return
        self.releasing = True
        try:
            for sig, h in self.old.items():          # a real handler restored here may run (and raise) for a signal landing mid-loop
                signal.signal(sig, h)
        finally:
            for sig, h in self.old.items():          # every slot that still holds the recorder restored again, whatever raised above
                try:
                    if signal.getsignal(sig) == self._record:
                        signal.signal(sig, h)
                except (OSError, ValueError):
                    pass
            self.done = True                         # only once every slot is back: a call stopped before this line can be made again
            self.old = {}
        got, self.got = list(dict.fromkeys(self.got)), []
        for sig in got:                              # each recorded signal raised in arrival order; the first whose handler raises ends the call
            signal.raise_signal(sig)


# ---------------------------------------------------------------------------
# Time: every duration is time.monotonic() or a counter in the one process that ran it. The only wall-clock use is a
# label at day granularity, which honours SDR_TODAY.
# ---------------------------------------------------------------------------


def mono():
    return time.monotonic()


def today():
    """The day as YYYY-MM-DD: a label, never a duration."""
    v = os.environ.get(TODAY_ENV)
    if v:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            raise SdrExit(EXIT_CANNOT, "%s must be YYYY-MM-DD, got %r" % (TODAY_ENV, v))
        return v
    return datetime.date.today().isoformat()


# ---------------------------------------------------------------------------
# Output and the main wrapper
# ---------------------------------------------------------------------------


def summary(name, text):
    """Every script prints a summary line last: `<name>: <text>`. Returns the line."""
    line = "%s: %s" % (name, text)
    print(line)
    return line


def guard(name, fn, *args):
    """Run main(). An uncaught exception prints a line and exits 2 (a Python traceback exits 1, which a caller would
    read as a refusal); SIGINT exits 130 and writes nothing to the files."""
    try:
        return fn(*args)
    except SdrExit as exc:
        sys.stderr.write("%s\n" % exc.message)
        summary(name, "%s%s" % (exc.state + ": " if exc.state else "", exc.message))
        return exc.code
    except KeyboardInterrupt:
        summary(name, "interrupted")
        return EXIT_SIGINT
    except Exception as exc:  # noqa: a crash is never a refusal
        traceback.print_exc(file=sys.stderr)
        summary(name, "crashed: %s: %s" % (type(exc).__name__, exc))
        return EXIT_CANNOT


# ---------------------------------------------------------------------------
# The one return-code reader
# ---------------------------------------------------------------------------

TRACEBACK = "Traceback (most recent call last)"
SUMMARY_LINE_FAIL = "exit 1 without the script's summary line last"


class Reading(object):
    def __init__(self, code, reason=""):
        self.code = code
        self.reason = reason

    def __repr__(self):
        return "Reading(%r, %r)" % (self.code, self.reason)


def killed_by_sigkill(rc):
    return rc in (137, -signal.SIGKILL)


def is_infrastructure_rc(rc):
    """True for a return code that says the process was ended from outside, not that it judged anything: a negative number
    (Python's `-N`, killed by signal N), `128+N` for N in 1..64 (the shell's report of the same), and 124 (timeout(1)).
    A memory cap's kill shows up as 137 or as -15 (SIGTERM): both are the same fact, so both land here (INTERFACES-K-G
    section 3.1: lane H reads them through read_rc and never as a red). A process that merely exits 1 after catching its
    own MemoryError is NOT recognisable from a return code and stays an ordinary failure."""
    return isinstance(rc, int) and not isinstance(rc, bool) and (rc < 0 or 129 <= rc <= 192 or rc == 124)


def returncode_of(status):
    """The return code of a wait status: a negative signal number for a signalled child, else its exit code."""
    if os.WIFSIGNALED(status):
        return -os.WTERMSIG(status)
    if os.WIFEXITED(status):
        return os.WEXITSTATUS(status)
    return status


def read_rc(rc, kind="command", summary_ok=None, killed_as="infrastructure"):
    """The one function that turns a return code into an exit. No script reads a return code its own way.

    kind="command" (a gate, a barrier, a mutant, a set-up command): 0 pass; an infrastructure code (see
      is_infrastructure_rc: any negative number, 129..192, 124; SIGKILL 137/-9 and SIGTERM 143/-15 are the usual) is exit 2
      `infrastructure: killed`, never a red, unless the owner's `hardware.killedAs` is `red` (then 1); anything else
      non-zero is an ordinary failure, 1.
    kind="script" (one of our scripts): 0 passes; an exit 1 counts as a refusal only when the script's last output line
      was its summary line (summary_ok), else it is read as 2 (a syntax error, a truncated script and a traceback outside
      main() all exit 1); any other code, a signal's included, is 2."""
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


class RunResult(object):
    def __init__(self, argv, rc, out, err, timed_out, abandoned=False):
        self.abandoned = abandoned      # True: a descendant outside the killed process group still holds the pipes and was left running
        self.argv = argv
        self.rc = rc
        self.out = out
        self.err = err
        self.timed_out = timed_out
        self.code = EXIT_CANNOT
        self.reason = ""
        self.last_line = ""
        self.summary = False


def _last_line(text):
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return lines[-1].strip() if lines else ""


def _decode(b):
    return b.decode("utf-8", "replace") if isinstance(b, bytes) else (b or "")


def project_env(env=None):
    """The environment a PROJECT's own command (a gate, a barrier, a mutant, a set-up) starts with: the caller's, without the
    variables that point git at one repository (GIT_DIR, GIT_INDEX_FILE, GIT_WORK_TREE ... a hook exports them), which would make a
    test that runs plain git in its own temporary repository write into the caller's. GIT_CONFIG*, GIT_AUTHOR_* and the rest stay: they
    are the project's own business."""
    out = dict(env if env is not None else os.environ)
    for name in GIT_SCRUB:
        out.pop(name, None)
    return out


def _spawn(argv, cwd, env, timeout, lock, shell, input_text):
    """Start `argv` in its own session and wait for it; on an exception once the child is bound to the guard its process group is killed
    (a signal outside SIGINT/SIGTERM/SIGHUP whose Python handler raises as Popen returns leaves the child running, as before). SIGINT, SIGTERM and SIGHUP with a
    Python handler are held (`_SpawnHold`) from before the fork until the kill guard, then delivered inside it, so the group is killed;
    nothing is held in a thread that is not the main one, nor for a signal with no Python handler (a default SIGTERM ends the process at once
    and leaves the starting child running, as before)."""
    pass_fds = ()
    env = project_env(env) if shell else dict(env if env is not None else os.environ)
    if lock is not None:
        env[LOCK_ENV] = str(lock.fd)
        pass_fds = (lock.fd,)
    else:
        env.pop(LOCK_ENV, None)  # the number must not name some other file inside a project's own suite
    held = _SpawnHold(start=False)  # bound before any swap: the swap runs inside the try whose except releases
    try:
        held.start()
        proc = subprocess.Popen(argv, cwd=cwd, env=env, shell=shell, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, pass_fds=pass_fds, start_new_session=True)
    except BaseException:
        held.release()  # not bound to the guard yet: a signal outside SIGINT/SIGTERM/SIGHUP whose Python handler raises as Popen returns leaves the child running, as before
        raise
    timed_out = abandoned = False
    try:
        held.release()  # the first statement inside the guard: a signal held since before the fork unwinds through the group kill
        out, err = proc.communicate(input=input_text.encode("utf-8") if input_text else None, timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            os.killpg(proc.pid, signal.SIGKILL)  # a kill -9 of the parent alone would leave its children
        except OSError:
            pass
        try:
            out, err = proc.communicate(timeout=KILL_GRACE_S)
        except subprocess.TimeoutExpired as late:
            # a descendant that called setsid escaped the group kill and still holds the pipes: do not wait for it, and keep
            # what was captured up to now (the exception carries it): the output before the timeout is the evidence
            abandoned = True
            out, err = late.output, late.stderr
            for f in (proc.stdin, proc.stdout, proc.stderr):
                try:
                    f.close()
                except (OSError, ValueError, AttributeError):
                    pass
            try:
                proc.kill()
                proc.wait(timeout=KILL_GRACE_S)
            except (OSError, subprocess.TimeoutExpired):
                pass
    except BaseException:
        try:
            held.release()  # idempotent: puts back a slot that a signal at release()'s entry kept from being restored
        finally:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                pass
        raise
    return proc.returncode, _decode(out), _decode(err), timed_out, abandoned


def run(script, args=(), cwd=None, env=None, timeout=None, lock=None, name=None, input_text=None):
    """Start one of our scripts (python3 <script> <args>) and read its exit with read_rc(kind="script").

    The summary rule: an exit 1 stands only when the script's last output line is its summary line (`<stem>: ...`, on
    stdout or, under --json, on stderr). `lock` is a LockToken: its descriptor is passed (pass_fds, SDR_LOCK_FD). A
    timeout (monotonic) kills the process group and reads as 2."""
    stem = name or re.sub(r"\.py$", "", os.path.basename(script))
    argv = [sys.executable, script] + list(args)
    rc, out, err, timed_out, abandoned = _spawn(argv, cwd, env, timeout, lock, False, input_text)
    res = RunResult(argv, rc, out, err, timed_out, abandoned)
    res.last_line = _last_line(out)
    prefix = stem + ": "
    on_err = _last_line(err).startswith(prefix)
    res.summary = res.last_line.startswith(prefix) or on_err
    crashed_after = rc == EXIT_REFUSED and res.summary and not on_err and TRACEBACK in err
    if timed_out:
        res.code, res.reason = EXIT_CANNOT, "timeout after %ss" % timeout
    elif crashed_after:
        # the summary was printed and the script then died: a traceback on stderr is a crash, never a refusal
        res.code, res.reason = EXIT_CANNOT, "exit 1 with a traceback on stderr after the summary line (a crash, not a refusal)"
    else:
        rd = read_rc(rc, "script", res.summary)
        res.code, res.reason = rd.code, rd.reason
    if abandoned and timed_out:
        res.reason += ABANDONED_NOTE
    return res


def run_command(command, cwd=None, env=None, timeout=None, killed_as="infrastructure"):
    """Start a project's command (a gate, a barrier, a mutant, a set-up) through the shell and read its exit with
    read_rc(kind="command"). It never receives SDR_LOCK_FD."""
    rc, out, err, timed_out, abandoned = _spawn(command, cwd, env, timeout, None, True, None)
    res = RunResult(command, rc, out, err, timed_out, abandoned)
    if timed_out:
        res.code, res.reason = EXIT_CANNOT, "timeout after %ss" % timeout
    else:
        rd = read_rc(rc, "command", killed_as=killed_as)
        res.code, res.reason = rd.code, rd.reason
    if abandoned and timed_out:
        res.reason += ABANDONED_NOTE
    return res


# ---------------------------------------------------------------------------
# The capped runner (lane H's contract and gate-run.py's: the cap logic is defined here once)
# ---------------------------------------------------------------------------

CAP_RE = re.compile(r"^\d+(\.\d+)?[KMGT]?$", re.ASCII)   # always used with fullmatch: `$` alone would accept a trailing newline
CAP_UNENFORCEABLE = "cap-unenforceable"
ENFORCER_PROBE = ("--scope", "--collect", "-q", "-p", "MemoryMax=1G", "-p", "MemorySwapMax=0", "true")
CAP_PROBED_BYTES = 1 << 30        # the cap ENFORCER_PROBE already proved: any other cap is probed by capped_argv before a run
CAP_MIN_BYTES = 1 << 20           # a scope below 1 MiB cannot hold a shell: refused before systemd is asked
CAP_UNITS = {"": 1, "K": 1 << 10, "M": 1 << 20, "G": 1 << 30, "T": 1 << 40}
CAP_TEXT_MAX = 40
ENFORCER_PROBE_S = 30
POLL_S = 0.05


def loadavg():
    """The 1-minute load average from /proc/loadavg, or None where it cannot be read."""
    try:
        with open("/proc/loadavg", encoding="ascii") as fh:
            return float(fh.read().split()[0])
    except (OSError, ValueError, IndexError):
        return None


def find_enforcer():
    """An argv prefix that can start a memory-limited scope, or None. Found by RUNNING it (`systemd-run [--user] --scope
    -q -p MemoryMax=1G -p MemorySwapMax=0 true`): a `systemd-run` that is installed and cannot start a scope here is not an
    enforcer, and `shutil.which` cannot tell the two apart."""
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
    """True for a memory cap that is a size: CAP_RE fullmatch (ASCII digits, no surrounding space or newline) with a value above zero."""
    if not isinstance(cap, str) or not CAP_RE.fullmatch(cap):
        return False
    return float(cap.rstrip("KMGT")) > 0


def physical_memory_bytes():
    """The machine's physical memory in bytes (sysconf, else MemTotal), or None where neither can be read."""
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
    """The whole number of bytes a size cap names (K, M, G, T are powers of 1024, as systemd reads them). ValueError, with
    the reason, for what is not a size (cap_is_size), a size that is not a whole number of bytes (`0.5`), one below
    CAP_MIN_BYTES (1 MiB) and one above the machine's physical memory: systemd itself refuses such values with an error that
    a caller would read as its command's own failure."""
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
    """The enforcer's prefix for a scope limited to `cap` with swap at zero. `--collect` makes systemd drop the unit when it
    ends: without it every scope the kernel killed stays behind as a `failed` unit (349 of them after the first runs)."""
    return list(enforcer) + ["--scope", "--collect", "-q", "-p", "MemoryMax=%s" % cap, "-p", "MemorySwapMax=0"]


def capped_argv(cap, argv):
    """`argv` run inside a scope limited to `cap` of memory with swap at zero. `cap` is a size (CAP_RE: `24G`, `512M`,
    `1.5G`) that cap_bytes accepts; anything else raises ValueError. A machine that cannot start a scope raises
    RuntimeError("cap-unenforceable"), and so does one whose enforcer refuses THIS cap: any cap other than the 1G that
    find_enforcer proved is probed here (`systemd-run <scope args> true`) before a command is handed to it, because a failure of the
    enforcer itself reads as the command's exit 1. A cap is enforced or refused, never run without. The cap `none` is not
    handled here (a caller that runs uncapped says so)."""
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


CGROUP_ROOT = "/sys/fs/cgroup"      # where cgroup v2 is mounted (a test points it at a directory of its own)


def cgroup_path(pid):
    """The cgroup v2 path of `pid` (`0::<path>`), or "" when it cannot be read."""
    try:
        with open("/proc/%s/cgroup" % pid, encoding="utf-8") as fh:
            return next((ln[3:].strip() for ln in fh if ln.startswith("0::")), "")
    except OSError:
        return ""


def scope_peak_kib(pid):
    """The peak memory in KiB that the kernel recorded for the systemd scope process `pid` is in (cgroup v2 `memory.peak`), or
    None when it is not in a scope, when that scope is THIS process's own (a command run uncapped inside a `run-*.scope` shares the
    caller's cgroup, and its high-water mark is the caller's, not the command's) or when the file cannot be read. Read while the scope
    exists: systemd removes it when the last process leaves."""
    try:
        path = cgroup_path(pid)
        if not path.endswith(".scope") or "/run-" not in path or path == cgroup_path("self"):
            return None
        with open("%s%s/memory.peak" % (CGROUP_ROOT, path), encoding="ascii") as fh:
            return int(fh.read().strip()) // 1024
    except (OSError, ValueError):
        return None


def wait_child(proc, timeout=None):
    """(return code, peak resident set in KiB or None) of `proc`, reaped with wait4 so the child's rusage is read: the
    largest resident set of any process it waited for (a lower bound: the kernel starts a child with the resident size of the
    process that started it, so a peak below this process's own size reads as that size). While the child runs it is polled
    every POLL_S: when it is inside a systemd scope the scope's own `memory.peak` is read each time and the last reading is left
    in `proc.scope_peak_kib` (the scope's own number, which does not include this process's resident size). With `timeout`
    (seconds, monotonic) an unfinished child raises subprocess.TimeoutExpired and is NOT reaped: the caller kills it and waits
    again. Without wait4 (not POSIX) the peak is None."""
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


def _size_of(log):
    return os.fstat(log.fileno()).st_size if hasattr(log, "fileno") else os.path.getsize(log)


STARTED_SCRIPT = 'printf s >&%d || exit 126; exec /bin/sh -c "$1" %d>&-'


def run_capped(cmd, cwd, env, cap, timeout_s, log_path, marker=False, pass_fds=()):
    """Run the shell command `cmd` (through /bin/sh -c) in its own session, its output (stdout and stderr) going to the file
    `log_path` and never into this process's memory, inside a memory-limited scope when `cap` is a size (`cap` None runs
    it uncapped: the caller said so). `log_path` may also be a binary file object opened for writing (and reading): the
    caller then keeps the descriptor, so a command that deletes the log's directory cannot take the log away. On `timeout_s`
    (monotonic; None for no limit) the whole process group is killed with SIGKILL and `timedOut` is set. Returns {"rc",
    "reading", "durationS", "timedOut", "peakRssKiB", "peakSource", "load", "logBytes"}: `reading` is read_rc("command"), so a
    killed child (137, -9, SIGTERM -15, 143: a memory cap delivers either) is code 2 `infrastructure: killed` and never a red; a
    timeout is code 2 `timeout after Ns`. `peakSource` says what `peakRssKiB` is: `cgroup` (the scope's memory.peak, as the
    last poll saw it) or `floor` (wait4's largest resident set, which is never below this process's own size). `load` is
    [before, after] or None. It writes no verdict record and no history line and refuses no re-run: the one-verdict policy is
    the caller's. A cap that is malformed or cannot be enforced raises before anything runs (capped_argv).
    `marker=True` (opt-in: the result then also carries `started`): a shell INSIDE the enforcer writes one byte to a private unlinked
    file, which only this process holds open, before it execs the command, so `started` False says the command never began (an
    enforcer that passed its probe and failed the real start, or exited 0 without running anything): the caller reads that as
    infrastructure, never as the command's exit. `pass_fds` are descriptors the command inherits (a lock held for as long as the
    command lives, even when this process is killed).
    SIGINT, SIGTERM and SIGHUP with a Python handler are held (`_SpawnHold`) from before the fork until the kill guard, then delivered
    inside it, so the command's process group is killed; nothing is held in a thread that is not the main one, nor for a signal with no
    Python handler (a default SIGTERM ends the process at once and leaves the starting command running, as before)."""
    argv = ["/bin/sh", "-c", cmd]
    mark = None
    if marker:
        mark = tempfile.TemporaryFile()
        argv = ["/bin/sh", "-c", STARTED_SCRIPT % (mark.fileno(), mark.fileno()), "sh", cmd]
        pass_fds = tuple(pass_fds) + (mark.fileno(),)
    if cap is not None:
        argv = capped_argv(cap, argv)
    env = project_env(env)
    env.pop(LOCK_ENV, None)
    load0, t0 = loadavg(), mono()
    timed_out = False
    try:
        with (contextlib.nullcontext(log_path) if hasattr(log_path, "fileno") else open(log_path, "wb")) as logfh:
            hold = _SpawnHold(start=False)  # bound before any swap: the swap runs inside the try whose except releases
            try:
                hold.start()
                proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=logfh, stderr=subprocess.STDOUT,
                                        start_new_session=True, pass_fds=tuple(pass_fds))
            except BaseException:
                hold.release()  # not bound to the guard yet: a signal outside SIGINT/SIGTERM/SIGHUP whose Python handler raises as Popen returns leaves the child running, as before
                raise
            try:
                hold.release()  # the first statement inside the guard: a signal held since before the fork unwinds through the group kill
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
                    os.killpg(proc.pid, signal.SIGKILL)  # no descendant outlives the run, normal exit included
                except OSError:
                    pass
            except BaseException:
                try:
                    hold.release()  # idempotent: puts back a slot that a signal at release()'s entry kept from being restored
                finally:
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
    res = {"rc": rc, "reading": reading, "durationS": duration, "timedOut": timed_out, "peakRssKiB": peak,
           "peakSource": "cgroup" if scope else "floor",
           "load": [load0, load1] if load0 is not None and load1 is not None else None, "logBytes": _size_of(log_path)}
    if mark is not None:
        res["started"] = os.fstat(mark.fileno()).st_size > 0
        mark.close()
    return res


# ---------------------------------------------------------------------------
# The one git wrapper
# ---------------------------------------------------------------------------

GIT_SCRUB = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
             "GIT_NAMESPACE", "GIT_WORK_TREE", "GIT_COMMON_DIR")
GIT_BASE_CONFIG = ("-c", "core.fsmonitor=false", "-c", "diff.external=", "-c", "advice.graftFileDeprecated=false")
GIT_READ_CONFIG = ("-c", "core.hooksPath=/dev/null")
_GIT_PATH = []


def git_bin():
    """git by absolute path, found once."""
    if not _GIT_PATH:
        found = shutil.which("git")
        if not found:
            raise SdrExit(EXIT_CANNOT, "git is not installed")
        _GIT_PATH.append(os.path.abspath(found))
    return _GIT_PATH[0]


def git_env(literal=False):
    env = {k: v for k, v in os.environ.items() if k not in GIT_SCRUB and not k.startswith("GIT_CONFIG")}
    env["GIT_NO_REPLACE_OBJECTS"] = "1"
    env["GIT_GRAFT_FILE"] = os.devnull
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["LC_ALL"] = "C"
    env.pop(LOCK_ENV, None)  # git, and the hooks it runs, are not our scripts
    if literal:
        env["GIT_LITERAL_PATHSPECS"] = "1"
    return env


DUBIOUS_NOTE = ("git refused this repository as 'dubious ownership' (safe.directory). GIT_CONFIG* variables are ignored by design: "
                "set safe.directory in your git config (git config --global --add safe.directory <the repository>).")


def git_refusal_note(text):
    """DUBIOUS_NOTE when git's own message `text` is the refusal of a repository owned by someone else, else ''. A script whose git
    call failed prints it as one plain line, because the scrub (GIT_CONFIG_COUNT and friends) takes away the one way a caller used
    to say `safe.directory` without touching a config file."""
    low = (text or "").lower()
    return DUBIOUS_NOTE if "dubious ownership" in low or "safe.directory" in low else ""


def _redirects_git(name):
    return name in GIT_SCRUB or name.startswith("GIT_CONFIG")


def scrub_git_environ(environ=None):
    """Remove from `environ` (default: this process's) every variable that points git at another repository or object
    store or injects configuration (`GIT_SCRUB`, `GIT_CONFIG*`), so a child that starts git by hand cannot reach the
    caller's repository (a hook runs with GIT_DIR and GIT_INDEX_FILE set). Returns what was removed."""
    env = os.environ if environ is None else environ
    return {k: env.pop(k) for k in [k for k in env if _redirects_git(k)]}


class git_isolation(object):
    """The one way a script's scratch repositories are kept apart from the caller's: the scrub above, and
    GIT_CEILING_DIRECTORIES set to the parent of `scratch` (default: the directory scratch trees are made in, the
    `tempfile` one), so a scratch tree below another repository (a TMPDIR inside the project) is never discovered as
    part of it. `with git_isolation(tmp):`, or `.start()` and `.stop()` where the body is long; everything is restored
    on exit."""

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


class Res(object):
    def __init__(self, rc, out, err):
        self.rc = rc
        self.out = out
        self.err = err

    @property
    def text(self):
        return self.out.decode("utf-8", "replace").strip()


def git(root, *args, hooks=False, input=None, literal=False):
    """git -C root <args>, never through a shell. Reads run with hooks off (hooks=False, the default); a script's own
    commit passes hooks=True and keeps the project's. literal=True: pathspecs are literal (`:(top)x.py` is a file name)."""
    cmd = [git_bin(), "--no-replace-objects", "-C", root] + list(GIT_BASE_CONFIG)
    if not hooks:
        cmd += list(GIT_READ_CONFIG)
    cmd += list(args)
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=git_env(literal),
                           input=input.encode("utf-8") if isinstance(input, str) else input)
    except OSError as exc:
        raise SdrExit(EXIT_CANNOT, "git could not start: %s" % exc)
    return Res(p.returncode, p.stdout, p.stderr.decode("utf-8", "replace").strip())


def gitq(root, *args, **kw):
    """The stripped text of a git read, or None when git exits non-zero."""
    r = git(root, *args, **kw)
    return r.text if r.rc == 0 else None


def repository_refusal(root):
    """DUBIOUS_NOTE (after a semicolon) when `root` is a repository git refuses as someone else's, else ''. Every `not a git repository` /
    `not a commit` this library or a script reports adds it: git's own message is the cause, and the script's words hide it."""
    if not os.path.isdir(root):
        return ""
    r = git(root, "rev-parse", "--git-dir")
    return "; " + git_refusal_note(r.err) if r.rc != 0 and git_refusal_note(r.err) else ""


def git_dir(root):
    """The git directory records live in: `git rev-parse --path-format=absolute --git-common-dir` (git 2.31 or later;
    otherwise the path is resolved against the call's -C directory), so records of every worktree never split."""
    r = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if r.rc == 0 and r.text and os.path.isabs(r.text):
        return os.path.realpath(r.text)
    r = git(root, "rev-parse", "--git-common-dir")
    if r.rc != 0 or not r.text:
        raise SdrExit(EXIT_CANNOT, "not a git repository: %s%s" % (root, repository_refusal(root)))
    return os.path.realpath(r.text if os.path.isabs(r.text) else os.path.join(root, r.text))


def store_dir(root):
    """<git common directory>/sdr, where scripts keep their records. Not created here."""
    return os.path.join(git_dir(root), STORE_NAME)


def history_rewritten(root):
    """True when a graft file or a `git replace` object exists: ancestry and the bindings would move."""
    gd = git_dir(root)
    if os.path.exists(os.path.join(gd, "info", "grafts")):
        return True
    r = git(root, "for-each-ref", "--format=%(refname)", "refs/replace/")
    return bool(r.out.strip())


def require_plain_history(root):
    if history_rewritten(root):
        raise SdrExit(EXIT_CANNOT, "repository history is rewritten")


def resolve(root, rev):
    """The full commit sha of rev, or None."""
    return gitq(root, "rev-parse", "--verify", "--quiet", "%s^{commit}" % rev)


def is_ancestor(root, anc, tip):
    """True, False, or None when git could not tell (128: an unreadable object in a shallow clone or after a gc)."""
    rc = git(root, "merge-base", "--is-ancestor", anc, tip).rc
    return True if rc == 0 else False if rc == 1 else None


def commit_exists(root, sha):
    """True when `sha` (a hexadecimal object name, as a report writes it) names a commit that is in this repository."""
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{7,64}", sha):
        return False
    return git(root, "cat-file", "-e", "%s^{commit}" % sha).rc == 0


def current_branch(root):
    """The checked-out branch's name, or None for a detached HEAD."""
    ref = gitq(root, "symbolic-ref", "-q", "HEAD")  # never --short: with a TAG of the branch's name it prints `heads/main`
    if ref and ref.startswith("refs/heads/"):
        return ref[len("refs/heads/"):]
    return None


def _rev(rev):
    """A revision handed to git: refused when it could be read as an option."""
    if not isinstance(rev, str) or not rev or rev.startswith("-"):
        raise SdrExit(EXIT_CANNOT, "not a revision: %r" % (rev,))
    return rev


def merge_base(root, ref, tip):
    r = git(root, "merge-base", _rev(ref), _rev(tip))
    if r.rc != 0 or not r.text:
        raise SdrExit(EXIT_CANNOT, "no merge-base between %s and %s" % (ref, tip[:12]))
    return r.text


def diff_names(root, base, tip):
    """The paths (bytes) that differ between base and tip: --name-only -z --no-renames --ignore-submodules=none, so a
    renamed-away file is still named and `ignore = all` cannot hide a gitlink bump."""
    r = git(root, "diff", "--name-only", "-z", "--no-renames", "--ignore-submodules=none", _rev(base), _rev(tip))
    if r.rc != 0:
        raise SdrExit(EXIT_CANNOT, "git diff failed for %s..%s: %s" % (base[:12], tip[:12], r.err))
    return [p for p in r.out.split(b"\0") if p]


REGULAR_FILE = b"100644"


def _plain_path(path):
    """The path as text when it is plain enough to be judged by its spelling, else None (the caller then counts it as code): valid
    UTF-8, no empty, `.` or `..` component, no backslash or colon, no control, format, surrogate or unassigned character, no component
    ending in a space or a dot (a platform strips those, so the name is not what it looks like), no component a compatibility form changes
    (NFKC: a fullwidth slash, dot or backslash, a compatibility digit: a platform or a reader may fold it into the plain character)."""
    if isinstance(path, bytes):
        try:
            text = path.decode("utf-8")
        except UnicodeDecodeError:
            return None
    else:
        text = path
    for comp in text.split("/"):
        if comp in ("", ".", "..") or comp[-1] in " ." or "\\" in comp or ":" in comp:
            return None
        if any(unicodedata.category(ch)[0] == "C" for ch in comp):
            return None
        if unicodedata.normalize("NFKC", comp) != comp:
            return None
    return text


def excluded(path, patterns, mode=None):
    """True when `path` (bytes or str, relative to the root) is an artifact: some entry of `patterns` (regular expressions, see
    CODE_EXCLUDE) matches the whole of it. Ambiguity is never an artifact: a path that is not plain (`_plain_path`), and a path whose git
    `mode` is given and is not a regular, non-executable file (a symlink, a gitlink, an executable), are code. `mode=None` judges the
    spelling alone (the caller has no mode); `packages/docs/x.md` is not `docs/x.md`."""
    if not patterns:
        return False
    text = path.decode("utf-8", "surrogateescape") if isinstance(path, bytes) else path
    if not any(re.fullmatch(p, text) for p in patterns):
        return False
    return _plain_path(path) is not None and (mode is None or mode == REGULAR_FILE)


def is_artifact(path, mode=None):
    """The question the code hash asks of every path: is it one of the artifacts the report, the receipt and the project's markdown
    are made of (CODE_EXCLUDE), and nothing that runs."""
    return excluded(path, CODE_EXCLUDE, mode)


def _worktree_mode(root, path):
    """The `mode` of a path in the working tree for `excluded`: REGULAR_FILE for a plain, non-executable file reached through no symlink,
    b"?" for anything else that exists (a symlink anywhere on the way, a directory, a socket, a file with an execute bit: committed it is
    100755, which is code), None for a path that is gone."""
    full = root
    parts = path.split("/")
    for i, comp in enumerate(parts):
        full = os.path.join(full, comp)
        try:
            st = os.lstat(full)
        except OSError:
            return None
        if stat.S_ISLNK(st.st_mode) or (i < len(parts) - 1 and not stat.S_ISDIR(st.st_mode)):
            return b"?"
    return REGULAR_FILE if stat.S_ISREG(st.st_mode) and not st.st_mode & 0o111 else b"?"


def dirty_paths(root, exclude=TREE_EXCLUDE):
    """The uncommitted or untracked paths (porcelain v1 -z, every untracked file, no rename detection) that are not artifacts
    (`excluded`, the mode read from the working tree: a symlink is code), sorted."""
    r = git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames")
    if r.rc != 0:
        raise SdrExit(EXIT_CANNOT, "git status failed: %s" % r.err)
    paths = []
    for rec in r.out.split(b"\0"):
        if len(rec) > 3:
            name = rec[3:].decode("utf-8", "surrogateescape")
            if not (excluded(name, exclude) and excluded(name, exclude, _worktree_mode(root, name) or REGULAR_FILE)):
                paths.append(name)
    return sorted(paths)


# ---------------------------------------------------------------------------
# Config from the main branch: the owner's keys are read only from main's committed copy
# ---------------------------------------------------------------------------


def _config_at(root, ref):
    r = git(root, "show", "%s:%s" % (ref, CONFIG_PATH))
    if r.rc != 0:
        return {}
    try:
        cfg = json.loads(r.out.decode("utf-8"))
    except ValueError as exc:
        raise SdrExit(EXIT_CANNOT, "%s on %s is not valid JSON: %s" % (CONFIG_PATH, ref, exc))
    if not isinstance(cfg, dict):
        raise SdrExit(EXIT_CANNOT, "%s on %s is not an object" % (CONFIG_PATH, ref))
    return cfg


def main_branch(root):
    """The main branch's name: pipeline.json `mainBranch` read from main's own copy (default main; master when there is
    no main). Exits 2 (the base SdrExit with EXIT_CANNOT, not the Cannot subclass) when neither branch exists."""
    for cand in MAIN_REF_FALLBACKS:
        if resolve(root, "refs/heads/" + cand):
            cfg = _config_at(root, "refs/heads/" + cand)
            name = cfg["mainBranch"] if "mainBranch" in cfg else cand  # only a MISSING key is absent
            if not isinstance(name, str) or not name:
                raise SdrExit(EXIT_CANNOT, "%s `mainBranch` must be a branch name (a non-empty string), got %r" % (CONFIG_PATH, name))
            if name != cand and resolve(root, "refs/heads/" + name):
                return name
            return cand
    raise SdrExit(EXIT_CANNOT, "no main branch (neither refs/heads/main nor refs/heads/master)%s" % repository_refusal(root))


def main_ref(root):
    return "refs/heads/" + main_branch(root)


def config(root):
    """docs/process/pipeline.json as main has it ({} when it has none). The working tree's copy is never read."""
    return _config_at(root, main_ref(root))


KILLED_AS = ("infrastructure", "red")


def hardware(root):
    """The `hardware` key of main's pipeline.json: {status, workers, isolation, memCap{gate,barrier,mutant,setup},
    killedAs}. `status` is returned exactly as written (`proposed`, `confirmed`, `declined`, None when the key is absent or null):
    applying the numbers is the consumer's rule. An absent key gives each runner's defaults, and so does a null one (5.0.2):
    `plan-pipeline.py --init` writes `"hardware": null` until the owner answers, and plan-pipeline and hardware-probe read null as
    not set."""
    cfg = config(root)
    hw = cfg["hardware"] if cfg.get("hardware") is not None else {}  # absent and null are "not answered"; [], 0, "" and false are refused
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


# ---------------------------------------------------------------------------
# Files: atomic canonical JSON, the one append, the write-once publish
# ---------------------------------------------------------------------------


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def fsync_dir(path):
    if os.name == "nt":
        return
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _tmp_name(path):
    return os.path.join(os.path.dirname(path) or ".", ".tmp-%d-%s" % (os.getpid(), os.urandom(4).hex()))


def _write_all(fd, data):
    view = memoryview(data)
    while view:
        n = os.write(fd, view)
        view = view[n:]


def write_atomic(path, data):
    """Replace path with data (bytes or str): temporary file, fsync, rename, fsync of the directory. Interrupted (SIGINT
    included) it leaves the old file and removes its temporary. It does NOT create the parent directory: the caller does
    (a missing directory raises FileNotFoundError, which `guard` reports as exit 2)."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    d = os.path.dirname(os.path.abspath(path))
    tmp = _tmp_name(os.path.abspath(path))
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        try:
            _write_all(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    fsync_dir(d)


def write_json(path, obj):
    write_atomic(path, canonical(obj) + "\n")


def read_json(path, default=None):
    """The parsed file; `default` when it is absent; exit 2 when it exists and cannot be read (an unreadable unit is a
    failure, never a silence)."""
    try:
        # O_NONBLOCK and a judgement on the OPEN descriptor: a FIFO at the name must not make the read wait for a writer (F4)
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0))
    except (FileNotFoundError, NotADirectoryError):
        return default
    except OSError as exc:
        raise SdrExit(EXIT_CANNOT, "%s exists and cannot be opened: %s" % (path, exc))
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise SdrExit(EXIT_CANNOT, "%s exists and cannot be read: it is not a regular file" % path)
        with os.fdopen(fd, "r", encoding="utf-8") as fh:
            fd = -1
            return json.load(fh)
    except (OSError, ValueError) as exc:
        raise SdrExit(EXIT_CANNOT, "%s exists and cannot be read: %s" % (path, exc))
    finally:
        if fd >= 0:
            os.close(fd)


def _create_exclusive(path, data):
    """The fallback of a publish where hard links are not available: O_EXCL, then the content. Not atomic against a
    SIGKILL (a hard kill between the create and the last byte leaves a partial file: that window does not exist where
    hard links do); an exception or an interrupt that Python can see removes the file it created, so it never stays as a
    partial record that makes every later publish lose."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    try:
        try:
            _write_all(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)
    except BaseException:
        try:
            os.unlink(path)
        except OSError:
            pass
        raise


def publish_new(path, data):
    """Create `path` with exactly `data`, once: a temporary file, fsync, os.link to the name (which fails when the name
    exists, so a second writer loses instead of replacing), then fsync of the directory. Returns True for the winner,
    False when the name exists. A kill between the temporary and the link leaves no `path`. The temporary is removed on
    every exit, a failed write or fsync included."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    tmp = _tmp_name(os.path.abspath(path))
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        try:
            _write_all(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)
        try:
            os.link(tmp, path)
        except FileExistsError:
            return False
        except OSError:  # no hard links here: exclusive creation is the same refusal
            try:
                _create_exclusive(path, data)
            except FileExistsError:
                return False
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    fsync_dir(d)
    return True


def lock_wait():
    """How long a lock waits: LOCK_WAIT_S, or the positive number of the SDR_LOCK_WAIT_S override (a test uses a short
    wait). A malformed override is exit 2."""
    v = os.environ.get(LOCK_WAIT_ENV)
    if v is None:
        return LOCK_WAIT_S
    try:
        n = float(v)
    except ValueError:
        n = float("nan")
    if not math.isfinite(n) or n <= 0:
        raise SdrExit(EXIT_CANNOT, "%s must be a positive number of seconds, got %r" % (LOCK_WAIT_ENV, v))
    return n


def lock_path(root, name):
    """<store_dir>/<name>.lock: the lock file of the repository `root` belongs to."""
    return os.path.join(store_dir(root), name + ".lock")


def _last_newline_end(fd, size):
    """The offset just after the last newline of the file open as `fd` (0 when there is none): read backwards in blocks."""
    block = 1 << 16
    end = size
    while end > 0:
        begin = max(0, end - block)
        os.lseek(fd, begin, os.SEEK_SET)
        chunk = os.read(fd, end - begin)
        at = chunk.rfind(b"\n")
        if at >= 0:
            return begin + at + 1
        end = begin
    return 0


_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)   # where there is no such flag (Windows) a link is not told apart


def _open_regular(path, flags, what, one_link=False):
    """os.open(`path`) that never follows a symbolic link (the process may run as root: a link planted at the name must not be written
    through) and returns a descriptor on a regular file only (and, with `one_link`, one nobody else has a hard link to). Anything
    else is exit 2, said in words, before anything was written."""
    try:
        fd = os.open(path, flags | _NOFOLLOW | getattr(os, "O_CLOEXEC", 0), 0o644)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise Cannot("%s is a symbolic link: it is not written through (%s). Move it away and run again" % (what, path))
        raise
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or (one_link and st.st_nlink != 1):
        os.close(fd)
        raise Cannot("%s is not a regular file%s (%s). Move it away and run again" % (what, " with one link" if one_link else "", path))
    return fd


def append(path, line, lock_path=None, wait=None):
    """Append `line` (a newline is added when missing; several lines are one write) to a shared file under the append
    lock (a file whose last line has no newline: a whole JSON value gets one, a torn fragment is moved to <path>.torn and cut off, and either is said on stderr): concurrent O_APPEND writers lose lines on a Windows drive seen from WSL (measured for the design: 477 of
    2,400 bare, 2,400 through a lock). Outside a git repository the file's own lock is used. `wait` (seconds) replaces lock_wait() for
    this append: a caller that holds signals back while it writes bounds how long it can be held.
    The file, its lock and <path>.torn are opened without following a symbolic link and must be regular files (the torn file also with one
    link): otherwise exit 2 and nothing is written (K-F7). <path>.torn is evidence for a human: it is appended to, never truncated, and no
    code reads or removes it."""

    data = (line if line.endswith("\n") else line + "\n").encode("utf-8")
    path = os.path.abspath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with _append_lock(path, lock_path, wait):
        fd = _open_regular(path, os.O_RDWR | os.O_APPEND | os.O_CREAT, "the file")
        try:
            size = os.fstat(fd).st_size
            if size:
                os.lseek(fd, size - 1, os.SEEK_SET)  # O_APPEND moves every write to the end again
                if os.read(fd, 1) != b"\n":
                    # the last line has no newline (a killed append). A whole JSON value that only lacks its newline gets one. A torn
                    # fragment is moved to <path>.torn (nothing is lost) and cut off the file, so that the next row does not glue onto it
                    # and no reader meets a bad line in the MIDDLE of the file (history_rows skips only an unterminated LAST line)
                    start = _last_newline_end(fd, size)
                    os.lseek(fd, start, os.SEEK_SET)
                    frag = os.read(fd, size - start)
                    try:
                        json.loads(frag.decode("utf-8"))
                        data = b"\n" + data
                        sys.stderr.write("%s: the last line of the file had no newline (a whole row): it got one\n" % os.path.basename(path))
                    except (ValueError, RecursionError):
                        torn = _open_regular(path + ".torn", os.O_WRONLY | os.O_APPEND | os.O_CREAT, "the torn-fragment file", one_link=True)
                        try:
                            _write_all(torn, frag + b"\n")
                            os.fsync(torn)
                        finally:
                            os.close(torn)
                        os.ftruncate(fd, start)
                        sys.stderr.write("%s: the last line of the file had no newline (a partial row of %d bytes): it was moved to %s.torn "
                                         "and the new row follows the last whole one\n" % (os.path.basename(path), len(frag), os.path.basename(path)))
            _write_all(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)


def _append_lock(path, held_by, wait=None):
    wait = lock_wait() if wait is None else wait
    if held_by:
        return lock(held_by, wait)
    try:
        return lock(lock_path(os.path.dirname(path), "append"), wait)
    except SdrExit as exc:
        if exc.state in ("lock-timeout", "lock-unavailable"):
            raise
        return lock(path, wait, info=False)  # not in a repository: the file's own lock


# ---------------------------------------------------------------------------
# Locks: a kernel lock that waits; the holder passes the descriptor
# ---------------------------------------------------------------------------

if os.name == "nt":  # pragma: no cover - the msvcrt branch is never run here
    import msvcrt

    def _flock(fd):
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise BlockingIOError(errno.EAGAIN, str(exc))

    def _unflock(fd):
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
else:
    import fcntl

    def _flock(fd):
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unflock(fd):
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass

_HELD = {}


class LockToken(object):
    """The open descriptor that holds a lock. The holder passes it to every script it starts (run(lock=token))."""

    def __init__(self, path, fd, inherited=False):
        self.path = path
        self.fd = fd
        self.inherited = inherited
        self.depth = 1
        self.key = None

    def release(self):
        if self.inherited:
            return
        self.depth -= 1
        if self.depth > 0:
            return
        _HELD.pop(self.key, None)
        _unflock(self.fd)
        try:
            os.close(self.fd)
        except OSError:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.release()
        return False


def boot_id():
    try:
        with open("/proc/sys/kernel/random/boot_id") as fh:
            return fh.read().strip()
    except OSError:
        return "unknown"


def lock(path, timeout, info=True):
    """Take the kernel lock on `path` and WAIT (monotonic `timeout` seconds) instead of refusing. A timeout is exit 2,
    state `lock-timeout`, never a refusal of the work. The same thread taking it again re-enters (a script that holds a
    lock may append); another thread waits. The file holds a pid and boot id for the log only and is never removed by age."""
    path = os.path.abspath(path)
    key = (os.path.realpath(path), threading.get_ident())
    held = _HELD.get(key)
    if held is not None:
        held.depth += 1
        return held
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT | _NOFOLLOW, 0o644)  # a link planted at the lock's name is never written through (K-F7)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise SdrExit(EXIT_CANNOT, "the lock file %s is a symbolic link: it is not opened. Move it away and run again" % path, "lock-unavailable")
        raise
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        # nothing was written yet: a hard link to another file would have its content replaced by the pid line below (F3)
        os.close(fd)
        raise SdrExit(EXIT_CANNOT, "the lock file %s is not a regular file with one link: it is not opened. Move it away and run again" % path, "lock-unavailable")
    limit = mono() + max(timeout, 0)
    while True:
        try:
            _flock(fd)
            break
        except OSError as exc:
            if exc.errno not in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK):
                os.close(fd)
                raise SdrExit(EXIT_CANNOT, "the file system refuses the lock %s: %s" % (path, exc), "lock-unavailable")
            if mono() >= limit:
                os.close(fd)
                raise SdrExit(EXIT_CANNOT, "lock %s not taken within %ss" % (path, timeout), "lock-timeout")
            time.sleep(0.02)
    if info:
        try:
            os.ftruncate(fd, 0)
            os.pwrite(fd, ("pid %d boot %s\n" % (os.getpid(), boot_id())).encode("ascii"), 0)
        except OSError:
            pass
    tok = LockToken(path, fd)
    tok.key = key
    _HELD[key] = tok
    return tok


def inherited(path):
    """The proof for a script started under a lock: SDR_LOCK_FD must be a descriptor on THIS lock file (same device and
    inode) AND flock(LOCK_EX|LOCK_NB) on it must succeed (the inherited descriptor passes; a fresh descriptor on the same
    inode gets EAGAIN while the holder lives; a descriptor on an unrelated file passes the flock and fails the inode
    test). None when the variable is absent. Anything else is exit 2, never an acquire."""
    v = os.environ.get(LOCK_ENV)
    if v is None:
        return None
    bad = SdrExit(EXIT_CANNOT, "%s=%s is not this lock's own descriptor" % (LOCK_ENV, v), "lock-forged")
    try:
        fd = int(v)
        st = os.fstat(fd)
        ps = os.stat(path)
    except (ValueError, OSError):
        raise bad
    if (st.st_dev, st.st_ino) != (ps.st_dev, ps.st_ino):
        raise bad
    try:
        _flock(fd)
    except OSError:
        raise bad
    return LockToken(os.path.abspath(path), fd, inherited=True)


def acquire(path, timeout):
    """For a script that accepts either: the inherited descriptor when there is a proven one (no new acquire), else the lock."""
    tok = inherited(path)
    return tok if tok is not None else lock(path, timeout)


# ---------------------------------------------------------------------------
# The bindings B (the change) and T (the tree)
# ---------------------------------------------------------------------------


def entry_bytes(mode, blob, path):
    """One entry: `mode NUL blob NUL path NUL`. A path absent from the tip is `-`, `-`. A NUL cannot occur in a path, so a
    newline in a name cannot forge a collision."""
    return mode + b"\0" + blob + b"\0" + path + b"\0"


def digest(entries):
    """sha256 of the entries sorted by their raw bytes; an empty set is the named state `empty`, never a hash."""
    if not entries:
        return EMPTY
    return hashlib.sha256(b"".join(sorted(entries))).hexdigest()


def tree_entries(root, tip):
    """{path: (mode, blob)} of every entry of tip's tree, from ONE `git ls-tree -r -z --full-tree <tip>` (never one per
    path, whose pathspec magic reads `:(top)x.py` as deleted)."""
    r = git(root, "ls-tree", "-r", "-z", "--full-tree", _rev(tip))
    if r.rc != 0:
        raise SdrExit(EXIT_CANNOT, "git ls-tree failed for %s: %s" % (tip, r.err))
    out = {}
    for rec in r.out.split(b"\0"):
        if not rec:
            continue
        meta, _tab, path = rec.partition(b"\t")
        parts = meta.split(b" ")
        if len(parts) != 3:
            raise SdrExit(EXIT_CANNOT, "unreadable ls-tree entry for %s" % tip)
        out[path] = (parts[0], parts[2])
    return out


def binding_T(root, tip, exclude=TREE_EXCLUDE):
    """T, the tree: the same encoding over every entry of the tip's tree minus the artifacts (an entry's own mode decides: a symlink,
    an executable or a gitlink named like an artifact is code)."""
    ents = tree_entries(root, tip)
    return digest([entry_bytes(m, b, p) for p, (m, b) in ents.items() if not excluded(p, exclude, m)])


def _code_names(root, base, tip, exclude):
    """([path bytes in B], {path: (mode, blob)} of the tip's tree or None): the paths of the diff that are not artifacts. A path whose
    NAME is an artifact's is looked up (one ls-tree of the tip, one of the base only for a path the tip no longer has): a symlink, an
    executable, a gitlink or a path no tree knows is code."""
    names = diff_names(root, base, tip)
    cand = [p for p in names if excluded(p, exclude)]
    if not cand:
        return names, None
    ents = tree_entries(root, tip)
    old = None
    free = set()
    for p in cand:
        ent = ents.get(p)
        if ent is None:
            old = tree_entries(root, base) if old is None else old
            ent = old.get(p)
        if ent is not None and excluded(p, exclude, ent[0]):
            free.add(p)
    return [p for p in names if p not in free], ents


def b_paths(root, base, tip, exclude=CODE_EXCLUDE):
    """The sorted paths B covers (bytes decoded, surrogateescape for odd names)."""
    names, _ents = _code_names(root, base, tip, exclude)
    return sorted(p.decode("utf-8", "surrogateescape") for p in names)


def binding_B(root, base, tip, exclude=CODE_EXCLUDE):
    """B, the change: the paths of the diff from base to tip minus the artifacts, each read AT THE TIP (never the working tree) from
    one ls-tree, absent paths as `-`."""
    names, ents = _code_names(root, base, tip, exclude)
    if not names:
        return EMPTY
    ents = tree_entries(root, tip) if ents is None else ents
    return digest([entry_bytes(ents[p][0], ents[p][1], p) if p in ents else entry_bytes(b"-", b"-", p) for p in names])


def code_hash(root, base, tip, exclude=CODE_EXCLUDE):
    """The string a report and a receipt carry: `sha256:<B>`, or `empty` when nothing is in B."""
    b = binding_B(root, base, tip, exclude)
    return EMPTY if b == EMPTY else "sha256:" + b


def branch_base(root, tip, main=None):
    """Where the branch left main: merge_base(main's ref, tip). `main` is a branch name or a full ref; default the
    main branch."""
    return merge_base(root, _main_ref_of(root, main), tip)


def require_verifiable(h):
    """A change whose hash is `empty` is refused `nothing to verify`."""
    if h == EMPTY:
        raise Refusal(NOTHING_TO_VERIFY)
    return h


def gate_key(T, command, kind="gate"):
    """The key of a verdict: the first 16 hex of sha256(T + sha256(command)) for the `gate` kind, and the same with the kind's
    name appended for `barrier` and `postmerge`: when `gate` and `barrierGate` are one command each kind keeps its own record (a green
    gate is not a barrier's verdict, and a barrier's red is not the gate's). The `gate` key is the one the first release published. Pure."""
    digest = T + hashlib.sha256(command.encode("utf-8")).hexdigest() + ("" if kind == "gate" else ":" + kind)
    return hashlib.sha256(digest.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# The verdict store: one verdict per (tree, command), a red is final (lane K step K-10)
# ---------------------------------------------------------------------------

GATE_KINDS = {"gate": "gate", "barrier": "barrierGate", "postmerge": "postMerge"}   # kind -> the key of main's pipeline.json
HISTORY_LINE_MAX = 1 << 20      # a verdict record is a few hundred bytes; a TERMINATED line longer than this, its newline included, is not one (K-F7)


def _gate_kind(kind):
    if kind not in GATE_KINDS:
        raise SdrExit(EXIT_CANNOT, "unknown gate kind %r (one of %s)" % (kind, ", ".join(sorted(GATE_KINDS))))
    return GATE_KINDS[kind]


def gate_command(root, kind="gate"):
    """The command main's committed pipeline.json confirms for `kind` (`gate`, `barrierGate` for `barrier`, `postMerge` for
    `postmerge`): '' when there is none. The working tree's copy is never read."""
    cmd = config(root).get(_gate_kind(kind))
    return cmd if isinstance(cmd, str) else ""


def gate_stage_path(root, T, command=None, kind="gate"):
    """<store>/gate/<key>.json for (T, command); `command` defaults to the one main confirms for `kind`."""
    if command is None:
        command = gate_command(root, kind)
    return os.path.join(store_dir(root), "gate", "%s.json" % gate_key(T, command, kind))


def gate_history_path(root):
    return os.path.join(store_dir(root), "gate-history.jsonl")


class HistoryCorrupt(Cannot):
    """Exit 2, state `history-corrupt`: the gate history cannot be read as a whole (K-F6 K-REV-2). It is a Cannot, so every reader that
    already fails closed on Cannot does the same here. `advice` is what a person should do to THAT defect (K-F7: the general advice, to remove
    the line, would delete a real row for a byte-order mark)."""

    def __init__(self, path, lineno, why, advice=None):
        advice = advice or ("Inspect that line; if it is a record you cannot recover, remove only that line (do not delete the file: its other "
                            "rows hold reds that must stay owed)")
        Cannot.__init__(self, "gate history unreadable: %s (line %d of %s). %s" % (why, lineno, path, advice))
        self.state = "history-corrupt"


UTF8_BOM = b"\xef\xbb\xbf"


def history_rows(root):
    """THE reader of gate-history.jsonl: yields each line's parsed JSON value in order. The ONE line that may be skipped is the LAST
    one when it has no trailing newline and is not JSON: a killed append left it, so it was never a whole record (`append` moves it to
    <file>.torn, evidence for a human that no code reads or removes). That holds whatever its length: the length limit below applies to
    TERMINATED lines only. A line that is not JSON anywhere else (a record corrupted in the middle of the file, which could be a red
    whose stage was never written) makes the history UNREADABLE, like invalid UTF-8, a line nested past the recursion limit, a
    terminated line longer than HISTORY_LINE_MAX bytes (its newline included: 1048576 is read, 1048577 is refused), a blank line
    (the advice is to remove the blank line), a byte-order mark at the start of the file (the advice is to strip the mark, not the
    row), a history that is a symbolic link (never followed), an I/O error other than a missing file or a directory where the file
    should be: it raises HistoryCorrupt (a Cannot, state `history-corrupt`) naming the file and the 1-based line number, where it is
    met: the rows before it were already yielded, so a red recorded before the bad line is seen, and nothing after it is trusted (fail
    closed, never a green)."""
    path = gate_history_path(root)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | _NOFOLLOW | getattr(os, "O_CLOEXEC", 0))  # a FIFO at the name never waits for a writer (F4)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError(errno.EINVAL, "%s is not a regular file (a FIFO, a device or a directory): move it away" % path)  # closed below, said by the outer handler
            handle = os.fdopen(fd, "rb")  # refuses a directory (IsADirectoryError): the descriptor is then still ours to close
        except OSError:
            os.close(fd)
            raise
        with handle as fh:
            lineno = 0
            while True:
                raw = fh.readline(HISTORY_LINE_MAX + 1)  # bytes: a bad byte is one line's problem, not the file's
                if not raw:
                    return
                lineno += 1
                last_unterminated = not raw.endswith(b"\n")
                if len(raw) > HISTORY_LINE_MAX:
                    # longer than the limit: terminated (refused) or the unterminated tail of a killed append (a torn fragment: skipped).
                    # The rest of the line is read in pieces, never held.
                    while last_unterminated:
                        more = fh.readline(HISTORY_LINE_MAX)
                        if not more:
                            return
                        last_unterminated = not more.endswith(b"\n")
                    raise HistoryCorrupt(path, lineno, "a line is longer than %d bytes" % HISTORY_LINE_MAX,
                                         "Inspect that line; if it is not a record, remove only that line (do not delete the file: its other rows hold reds that must stay owed)")
                try:
                    row = json.loads(raw.decode("utf-8"))
                except RecursionError:
                    raise HistoryCorrupt(path, lineno, "a line is nested too deeply to read")
                except ValueError as exc:  # not JSON, or invalid UTF-8 (UnicodeDecodeError is a ValueError)
                    if lineno == 1 and raw.startswith(UTF8_BOM) and _is_json(raw[len(UTF8_BOM):]):
                        raise HistoryCorrupt(path, lineno, "the line starts with a byte-order mark", "Strip the mark, keep the row (do not remove the line: it is a real record)")
                    if last_unterminated:
                        return  # the truncated last line of a killed append: no complete record, and nothing follows it
                    if not raw.strip():
                        raise HistoryCorrupt(path, lineno, "the line is blank", "Remove the blank line (it holds no row)")
                    why = ("invalid UTF-8 (%s)" % exc.reason) if isinstance(exc, UnicodeDecodeError) else "a line is not JSON"
                    raise HistoryCorrupt(path, lineno, why)
                yield row
    except OSError as exc:
        if getattr(exc, "errno", None) == errno.ENOENT:
            return  # no history yet
        if getattr(exc, "errno", None) == errno.ELOOP:
            raise Cannot("gate history unreadable: %s is a symbolic link, which is never followed. Move it away" % path)
        raise Cannot("gate history unreadable: %s" % exc)


def _is_json(raw):
    try:
        json.loads(raw.decode("utf-8"))
        return True
    except (ValueError, RecursionError):
        return False


def red_in_history(root, key):
    """True when the history holds a real red for `key`: the gate ran (`ran` is an int) and exited non-zero, was not killed,
    and the row carries no `kind` key (a row that does is another writer's, such as a worker sweep). A `treeChanged` row counts
    like any other: its `ran` is the gate's OWN exit, so a gate that failed and also touched the tree is red (a red that
    touches the tree must not be retriable until it is green), and one that passed has `ran` 0 and is no red at all. A red whose
    stage file was never written (a commit moved the tip) or was written over still counts."""
    for row in history_rows(root):
        if (isinstance(row, dict) and "kind" not in row and row.get("key") == key and row.get("killed") is not True
                and isinstance(row.get("ran"), int) and not isinstance(row.get("ran"), bool) and row["ran"] != 0):
            return True  # a red recorded before any bad line is seen: the scan stops here
    return False


def stage_problem(st, T, command, kind):
    """What is wrong with a stage object that claims a green for (T, command, kind), or None: the fields a green is read
    from (`schema` 1, its own `T`, `key`, `commandSha256` and `cmd`, and the `tip` and `main0` it ran at) must be there and be true of
    this tree and command."""
    if st.get("schema") != 1:
        return "schema is not 1"
    if st.get("T") != T:
        return "T is not this tree's"
    if st.get("key") != gate_key(T, command, kind):
        return "key is not this tree and command's"
    if st.get("commandSha256") != hashlib.sha256(command.encode("utf-8")).hexdigest():
        return "commandSha256 is not this command's"
    if st.get("cmd") != kind:
        return "cmd is not %s" % kind
    for f in ("tip", "main0", "logSha256"):
        if not isinstance(st.get(f), str) or not st[f]:
            return "%s is missing" % f
    return None


def read_gate_stage(root, T, command=None, kind="gate"):
    """THE reader of the verdict for (T, command): the stage object, or None when there is none. A file that is not a JSON
    object is exit 2. A green stage over a red in the history reads as that red (`exit` 1, `historyRed` true): one verdict,
    and a red is final."""
    if command is None:
        command = gate_command(root, kind)
    st = read_json(gate_stage_path(root, T, command, kind))
    if st is None:
        return None
    key = gate_key(T, command, kind)
    if not isinstance(st, dict):
        raise Cannot("the gate stage of %s is not a JSON object" % key)
    code = st.get("exit")
    if not isinstance(code, int) or isinstance(code, bool):
        raise Cannot("the gate stage of %s is incomplete: `exit` is not a number" % key)
    if code == 0 and red_in_history(root, key):
        return dict(st, exit=1, historyRed=True)
    if code == 0:  # a red stands with its exit alone; a GREEN must be a whole record of THIS tree and command
        why = stage_problem(st, T, command, kind)
        if why:
            raise Cannot("the gate stage of %s cannot be read as a green: %s" % (key, why))
    return st


def write_gate_stage(root, obj, command=None, kind="gate"):
    """THE writer of the verdict: the key is made from obj["T"] and the command. Exclusive publish: the first writer of a
    (tree, command) wins and a later one, green or red, finds its file and loses, so a red is never erased by a green that
    raced it. The one exception runs the other way: a RED that loses to an existing GREEN replaces it (write_atomic), because a
    red is final for its key; two greens keep the first, two reds keep the first. Returns (won, path); won is False whenever a
    file existed, and the file then holds the verdict."""
    if not isinstance(obj, dict) or not obj.get("T"):
        raise Cannot("a gate stage names the tree T it ran on")
    path = gate_stage_path(root, obj["T"], command, kind)
    data = canonical(obj) + "\n"
    if publish_new(path, data):
        return True, path
    if obj.get("exit") != 0:
        old = read_json(path)
        if isinstance(old, dict) and old.get("exit") == 0:
            write_atomic(path, data)
    return False, path


# ---------------------------------------------------------------------------
# binding_status: is a recorded code hash still true of the code in front of us?
# ---------------------------------------------------------------------------

HASH_RE = re.compile(r"sha256:[0-9a-f]{64}")
SHA_RE = re.compile(r"[0-9a-f]{7,64}")


class Binding(object):
    """The verdict of binding_status: `code` (malformed, nothing-to-verify, fresh, stale, frozen-ok, frozen-unverifiable,
    frozen-mismatch), `mode` (branch or frozen), the recorded hash (`expected`), the recomputed one (`actual`), the
    commits the recomputation used, `warnings` and one human sentence."""

    def __init__(self, code, mode, expected, actual=None, base=None, head=None, warnings=None, detail=""):
        self.code = code
        self.mode = mode
        self.expected = expected
        self.actual = actual
        self.base = base
        self.head = head
        self.warnings = list(warnings or [])
        self.detail = detail

    def __repr__(self):
        return "Binding(%r, %r)" % (self.code, self.mode)


def _main_ref_of(root, main):
    if main is None:
        return main_ref(root)
    return main if main.startswith("refs/") else "refs/heads/" + main


def _mode_of(root, mref):
    """frozen when the checked-out branch is main, or HEAD is detached at a commit that is an ancestor of main; else branch."""
    cur = current_branch(root)
    if cur is not None:
        return "frozen" if "refs/heads/" + cur == mref else "branch"
    anc = is_ancestor(root, "HEAD", mref)
    if anc is None:
        raise SdrExit(EXIT_CANNOT, "git could not tell whether HEAD is on %s" % mref)
    return "frozen" if anc else "branch"


def binding_status(root, recorded_hash, base, head, main=None, exclude=CODE_EXCLUDE):
    """Is `recorded_hash` (with the `base` and `head` the report names) still the hash of the code?

    Branch mode (on a feature branch): recompute over merge_base(main, HEAD)..HEAD: `fresh` or `stale`. Frozen mode (on
    main, or detached at a commit main contains): recompute over the RECORDED base..head while both commits exist
    (`frozen-ok` or `frozen-mismatch`), and say `frozen-unverifiable` when either is gone (a rebase-merge plus a prune).
    A recorded hash that is not `sha256:` + 64 lowercase hex, or a base or head that is not a hexadecimal object name, is
    `malformed`. No main branch, rewritten history or a git failure raises the base SdrExit with EXIT_CANNOT (exit 2; not the Cannot subclass, so `except Cannot` misses it): those are
    not judgments."""
    require_plain_history(root)
    mref = _main_ref_of(root, main)
    if resolve(root, mref) is None:
        raise SdrExit(EXIT_CANNOT, "no branch %s" % mref)
    mode = _mode_of(root, mref)
    if not isinstance(recorded_hash, str) or not HASH_RE.fullmatch(recorded_hash):
        return Binding("malformed", mode, recorded_hash, detail="the recorded code hash is not sha256: followed by 64 lowercase hex digits")
    if mode == "branch":
        tip = resolve(root, "HEAD")
        if tip is None:
            raise SdrExit(EXIT_CANNOT, "HEAD is not a commit")
        mb = merge_base(root, mref, tip)
        now = code_hash(root, mb, tip, exclude)
        warnings = ["base moved"] if isinstance(base, str) and base and not mb.startswith(base) else []
        if now == EMPTY:
            return Binding("nothing-to-verify", mode, recorded_hash, None, mb, tip, detail="the branch changes nothing outside the excluded paths")
        if now == recorded_hash:
            return Binding("fresh", mode, recorded_hash, now, mb, tip, warnings, "the code is the code that was verified")
        return Binding("stale", mode, recorded_hash, now, mb, tip, warnings, "the code changed after it was verified")
    for what, sha in (("base", base), ("head", head)):
        if not isinstance(sha, str) or not SHA_RE.fullmatch(sha):
            return Binding("malformed", mode, recorded_hash, detail="the recorded %s is not a hexadecimal object name: %r" % (what, sha))
    if not (commit_exists(root, base) and commit_exists(root, head)):
        return Binding("frozen-unverifiable", mode, recorded_hash, None, base, head, ["frozen record: verified commits not in history"],
                       "the verified commits are gone, so the record cannot be recomputed")
    base, head = resolve(root, base), resolve(root, head)
    warnings = []
    if is_ancestor(root, head, mref) is not True:
        warnings.append("verified commits not in main history")
    recorded_range = code_hash(root, base, head, exclude)
    if recorded_range == EMPTY:
        return Binding("nothing-to-verify", mode, recorded_hash, None, base, head, warnings, "the recorded range changes nothing outside the excluded paths")
    if recorded_range == recorded_hash:
        return Binding("frozen-ok", mode, recorded_hash, recorded_range, base, head, warnings, "the recorded range hashes to the recorded hash")
    return Binding("frozen-mismatch", mode, recorded_hash, recorded_range, base, head, warnings, "the recorded range does not hash to the recorded hash")


# ---------------------------------------------------------------------------
# Markdown readers: a pasted template is never data, a table is read by header name, never by position
# ---------------------------------------------------------------------------


def split_row(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


_SEP_CELL = re.compile(r"(?:-{2,}|:-+:?|-+:)")
_FENCE_OPEN = re.compile(r"(`{3,}|~{3,})(.*)")
BOM = "\ufeff"


def is_separator(line):
    """A table's separator row: every cell is dashes with at least TWO, or the colon form (`:-`, `-:`, `:-:`), so a data
    row of `| - | - |` (a dash meaning `none`) is data. Linear in the length of the line (a cell is tested whole, never
    scanned for backtracking)."""
    s = line.strip().lstrip(BOM).strip()
    if "-" not in s:
        return False
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    cells = [c.strip() for c in s.split("|")]
    return all(_SEP_CELL.fullmatch(c) for c in cells)


def md_lines(text):
    """The lines of a markdown text: split on the line feed only (a U+2028, a form feed or a vertical tab is part of its
    line, never a split of a table cell), a carriage return before the feed dropped, a leading byte-order mark dropped."""
    if text.startswith(BOM):
        text = text[1:]
    parts = text.split("\n")
    if parts and parts[-1] == "":
        parts.pop()  # a final line feed ends the last line, it does not start another
    return [ln[:-1] if ln.endswith("\r") else ln for ln in parts]


def _fence_walk(text):
    """[(line, role, info)] for every line, role one of `text` (outside a fence), `open`, `body`, `close`. A fence is three
    or more backticks or tildes (a backtick fence's info string has no backtick); it closes only on a line of the SAME
    character, at least as long, with nothing else on it, so a shorter fence inside is body. An unterminated fence runs to
    the end."""
    out, cur = [], None
    for ln in md_lines(text):
        s = ln.strip()
        if cur is None:
            m = _FENCE_OPEN.fullmatch(s)
            if m and not (m.group(1)[0] == "`" and "`" in m.group(2)):
                cur = (m.group(1)[0], len(m.group(1)))
                out.append((ln, "open", m.group(2).strip()))
            else:
                out.append((ln, "text", ""))
            continue
        ch, n = cur
        if re.fullmatch(re.escape(ch) + "{%d,}" % n, s):
            cur = None
            out.append((ln, "close", ""))
        else:
            out.append((ln, "body", ""))
    return out, cur is not None


def strip_fences(text):
    """The lines OUTSIDE fenced blocks: a report that pasted the template must not be read as data. An unterminated
    fence hides the rest (see open_fence)."""
    return [ln for ln, role, _i in _fence_walk(text)[0] if role == "text"]


def open_fence(text):
    """True when a fence is left open at the end of the text (everything after it was hidden by strip_fences)."""
    return _fence_walk(text)[1]


def fence_blocks(text):
    """[(info string, body)] of every closed fenced block (the reader the stripped text above hides)."""
    blocks, cur, info = [], None, ""
    for ln, role, i in _fence_walk(text)[0]:
        if role == "open":
            cur, info = [], i
        elif role == "close":
            blocks.append((info, "\n".join(cur)))
            cur = None
        elif role == "body":
            cur.append(ln)
    return blocks


def find_tables(lines):
    """[(header cells lowercased, [data rows])] for every table: a header and at least one data row."""
    tables, buf = [], []
    for ln in list(lines) + [""]:
        stripped = ln.strip().lstrip(BOM).strip()
        if stripped.startswith("|"):
            buf.append(stripped)
            continue
        if buf:
            rows = [split_row(r) for r in buf if not is_separator(r)]
            if len(rows) >= 2:
                tables.append(([c.lower() for c in rows[0]], rows[1:]))
            buf = []
    return tables


def column(header, *names):
    """The index of the first header cell that contains one of `names`; None when there is none."""
    for i, cell in enumerate(header):
        for n in names:
            if n in cell:
                return i
    return None


def section_lines(lines, heading, level=2):
    """The lines under the `#`*level heading whose text starts with `heading` (case-insensitive), up to the next
    heading of the same or a shallower level. [] when there is none."""
    out, inside = [], False
    pat = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
    for ln in lines:
        m = pat.match(ln.lstrip(BOM))
        if m:
            lv = len(m.group(1))
            if inside and lv <= level:
                break
            if not inside and lv == level and m.group(2).lower().startswith(heading.lower()):
                inside = True
                continue
        if inside:
            out.append(ln)
    return out


def table_rows(lines, **cols):
    """Rows of the first table whose header has every named column: [{key: cell}], the keys being the keyword names and
    the values the header substrings to look for (`id="id"`). [] when no table has them all."""
    for header, rows in find_tables(lines):
        idx = {k: column(header, v) for k, v in cols.items()}
        if all(i is not None for i in idx.values()):
            return [{k: (r[i] if i < len(r) else "") for k, i in idx.items()} for r in rows]
    return []


_SIBLINGS = {}


def load_sibling(filename, modname):
    """Load a script that sits next to this module as a module, once (one parser, not two that drift). A sibling that
    cannot be loaded is exit 2."""
    if filename not in _SIBLINGS:
        here = os.path.dirname(os.path.abspath(__file__))
        spec = importlib.util.spec_from_file_location(modname, os.path.join(here, filename))
        try:
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        except (Exception, SystemExit) as exc:  # a sibling that calls sys.exit(0) at import is not a pass
            raise SdrExit(EXIT_CANNOT, "cannot load %s: %s" % (filename, exc))
        _SIBLINGS[filename] = mod
    return _SIBLINGS[filename]
