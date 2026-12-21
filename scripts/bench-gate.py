#!/usr/bin/env python3
"""Measure the project's full gate, serial against its parts run at once. Writes nothing.

Why this exists: the pipeline runs the full gate a fixed number of times per feature (the prover
once, the merger once), so its duration is paid on every feature. On one measured project,
running typecheck, lint and tests at the same time took 47-48 s against ~112 s in series — but
that is one project's number, and the same guide records three ways a timing lies: a command that
failed was timed as if it had worked, a single run in a busy minute was taken as the truth, and
the order of runs was not alternated. So this never prints a number to adopt; it measures yours,
refuses to compare runs that failed, alternates the order, and records the machine's load.

It reads the gate from docs/process/pipeline.json (or --gate). A gate of the form `a && b && c` is
run as written, and as its parts at once; parts must not depend on each other's output — that is
yours to know, and the report says so. How many workers your test runner should use is not
measured here: it is a flag of your runner, and on the project behind the guide the runner's own
default was the best or tied every time; measure it paired against that default (bench-workers.py
does that, only when you type its confirmation yourself).

    python3 bench-gate.py --root <project> --timeout-s 600 --cap 8G [--runs 2] [--gate "<command>"]
    python3 bench-gate.py --root <project> --timeout-s 600 --cap 8G --lanes 2     # can N features be proved at once here?
    python3 bench-gate.py --root <project> --timeout-s 600 --cap 8G --warmup 1 --threshold-s 120 --json
    python3 bench-gate.py --root <project> --timeout-s 600 --allow-uncapped            # on purpose, with no memory cap
    python3 bench-gate.py --selftest

It REFUSES (exit 2, nothing runs) to measure a gate with no memory cap and no timeout: an uncapped gate once reached 100 GB of memory and crashed WSL twice,
and a hung gate hangs the measurement. A run needs a memory cap (`--cap SIZE`, or, when the project's `hardware` key is `confirmed`, its `memCap.gate`, which is
read from the main branch's pipeline.json exactly as the pipeline reads it and which `--cap` overrides) or, to run with none on purpose, `--allow-uncapped` AND
`--timeout-s`. `--cap none` is the same uncapped run and needs the same two flags. A capped run with no `--timeout-s` still says `no timeout: a hung gate hangs this
measurement`. Nothing in the project's `hardware` key names a timeout, so `--timeout-s` is always yours to give.

`--lanes N` answers the question the pipeline's `lanes` setting depends on and nothing else can: can
this project run its gate N times at once on this machine? It checks out HEAD into N temporary git
worktrees, runs the project's `setup` in each (pipeline.json), runs the gate once alone and then in
all N at the same time, and reports each exit and duration. One failure among the N is the answer: the
gate shares something it does not isolate per run — a database, a port, a queue, a pool — and lanes
above 1 would turn that into failed proofs and retries. That limit is the project's, not the
pipeline's; this reports it and changes nothing.

A run that was killed (signal 9, exit 137: a memory cap, the kernel) or timed out is not a red and not
a timing: nothing could be measured, and the answer is `infrastructure: killed` or `infrastructure:
timeout`. `--timeout-s` has no default (a limit is a number you choose); `--cap SIZE` runs every
command under a memory limit and refuses to run uncapped when the machine cannot enforce it;
`--threshold-s` has no default either: with it, `--json` also says whether the serial time is over it. A run whose load (read before or after it) was above the
CPU count this process may use (its affinity) is NOISY: every report counts them and says so (`noisyRuns` in `--json`), and a serial time over the
threshold that rests on a noisy run is `unmeasured` (`noisy: no verdict`), never `order-first`: a loaded machine makes any gate look slow. A load that could not be
read (native Windows has no load average) is NOT noisy: the run's row says `load unmeasured` (WINDOWS-PORT-ADDENDUM Revision 13).
Limits of the noise check, stated so nobody trusts it for more: (1) the CPU count is the process's AFFINITY, not the cgroup's cpu quota, so a container limited to
fewer CPUs than its affinity shows can be loaded without this noticing (hardware-probe's `effective_cpus` reads the quota; this does not); (2) `noisyRuns` counts
EVERY row, the parallel ones and the ones that failed included, while the verdict looks only at the SERIAL rows that passed: a noisy parallel run alone gives
`order-first` here, and `gate-facts.py speed` then refuses the same time because `noisyRuns` is above 0 (it fails closed, and it can look contradictory: measure again
on a quiet machine); (3) a load that is not a finite number (`nan` in /proc/loadavg) counts as noisy; exactly the CPU count does not.
(4) What the flag means, and what it does not. It compares the 1-minute load average (runnable plus uninterruptible tasks, damped over a minute) with the CPU count,
so it reads "the machine had at least as much work queued as CPUs", not "this timing is wrong". On a 32-CPU machine it almost never fires (a load of 31 is quiet while a
video call and a build compete for the same cores); on a 2-CPU laptop it fires whenever anything else runs. A quiet flag therefore does not make a timing clean, and a
noisy one does not make it useless. What stops a wrong conclusion is not this flag but the rest of the method: the runs alternate their order, the verdict reads the
MEDIAN of the serial runs, a run that failed, was killed or timed out is never compared, and bench-workers.py only suggests a worker count when the gap beats the runs'
own spread by a stated number of standard errors (it was run on seeded noise: identical candidates gave a suggestion in under 2 percent of the trials). The flag exists
to say "measure again when the machine is quieter", nothing more.

A signal sent to this script (SIGTERM, SIGHUP, SIGINT, SIGQUIT, SIGUSR1, SIGUSR2) kills every process it started, removes the temporary worktrees,
and exits 128+signal; only the FIRST signal is acted on (the later ones are ignored while it cleans up). The report names how many processes it killed
and any that survived. A process that left the run's process tree (`setsid`, a double fork) is still found as long as it kept the environment variable
SDR_BENCH_GATE_TOKEN that every command of the run inherits; one that left AND cleared its environment is not seen, and the report says so. SIGKILL cannot
be handled: a `kill -9` of this script leaves the gate's session, its temporary directory /tmp/bench-gate-lanes-* and its git worktrees running or on disk; remove
them yourself (`git worktree prune` and `rm -r` that directory).

Exit codes: 0 measured, 1 a run failed or --selftest failed, 2 usage or a run was killed or timed out.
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
import contextlib
import io
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):  # pragma: no cover - pre-3.7 or a pipe
        pass

NAME = "bench-gate"
CONFIG = os.path.join("docs", "process", "pipeline.json")
PRESSURE_FILE = "/proc/pressure/cpu"
INFRA = ("killed", "timeout")
CAP_SIZE = re.compile(r"([0-9]+(?:\.[0-9]+)?)([KMGT]?)")  # fullmatch only: `$` accepts a trailing newline and `\d` accepts Arabic-Indic digits
MODE = {"json": False}  # read by the signal handler: where the summary line goes
MAX_LANES = 16  # decided here, not measured: each lane is a full checkout and a full set-up of the project
GUARDED_SIGNALS = tuple(getattr(signal, n) for n in ("SIGTERM", "SIGHUP", "SIGINT", "SIGQUIT", "SIGUSR1", "SIGUSR2") if hasattr(signal, n))
TOKEN_VAR = "SDR_BENCH_GATE_TOKEN"  # in the environment of every command of a run: how a process that left the process tree is still found


def cap_syntax_problem(cap):
    """None when `cap` is a size such as 512M or 4G (ASCII digits, the whole string, a value above 0), else why not. Imported by bench-workers.py."""
    m = CAP_SIZE.fullmatch(cap) if isinstance(cap, str) else None
    if m is None:
        return "%r is not a size such as 512M or 4G" % (cap,)
    if float(m.group(1)) <= 0:
        return "%r is not above 0: a memory limit of nothing kills every run, which would read as a machine problem" % (cap,)
    return None


def load():
    try:
        return round(os.getloadavg()[0], 1)
    except (AttributeError, OSError):  # Windows has no load average
        return None


def usable_cpus():
    """The CPUs this process may run on (its affinity; the machine's count when the platform has no affinity). The ONE count both bench-gate and
    bench-workers judge a run's load against: a load above it means other work competed for the CPUs the measurement had."""
    try:
        return len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        return os.cpu_count() or 1


def noisy_run(row, cpus):
    """True when a run's load, read before or after it, was above `cpus` or is not a finite number (a `nan` in /proc/loadavg parses as a float
    and `nan > cpus` is false): the other work on the machine may have slowed it. Exactly `cpus` is NOT noisy. A load that could not be read (None: native
    Windows has no load average) is NOT noisy either: it is unmeasured, and the run's row says `load unmeasured` (WINDOWS-PORT-ADDENDUM Revision 13); that holds
    for both shapes of it, `[None, None]` and a `load` that is None as a whole (what sdrlib.run_capped returns on native Windows: Revision 14). The
    count is the AFFINITY (`usable_cpus`), not the cgroup's cpu quota: a container limited to fewer CPUs than its affinity shows can be loaded without this
    noticing (hardware-probe's `effective_cpus` knows the quota)."""
    return any(x is not None and (not math.isfinite(x) or x > cpus) for x in (row["load"] or ()))


def load_shown(pair):
    """The load of a run's row as printed: `load <before> -> <after>`, or `load unmeasured` when neither could be read (native Windows), one
    unreadable side shown as `unmeasured`. A row with both loads read prints exactly what it always printed."""
    if pair[0] is None and pair[1] is None:
        return "load unmeasured"
    return "load %s -> %s" % tuple("unmeasured" if x is None else x for x in pair)


def noisy_count(rows, cpus):
    return sum(1 for r in rows if noisy_run(r, cpus))


def pressure(path=PRESSURE_FILE):
    """`some avg10` of the CPU pressure file, or None when it cannot be read (most platforms, many containers)."""
    try:
        with open(path, encoding="utf-8") as f:
            for ln in f:
                if ln.startswith("some "):
                    for tok in ln.split():
                        if tok.startswith("avg10=") and NUMBER.fullmatch(tok[len("avg10="):]):
                            return float(tok[len("avg10="):])
    except (OSError, ValueError):
        pass
    return None


def process_table():
    """{pid: (ppid, pgid)} of every process /proc lists; {} where there is no /proc."""
    table = {}
    try:
        names = os.listdir("/proc")
    except OSError:
        return table
    for name in names:
        if not name.isdigit():
            continue
        try:
            with open("/proc/%s/stat" % name, encoding="utf-8") as f:
                rest = f.read().rsplit(")", 1)[1].split()
            table[int(name)] = (int(rest[1]), int(rest[2]))
        except (OSError, IndexError, ValueError):
            continue
    return table


def descendants(root_pid):
    """Every live process below root_pid, children first found first. -> [(pid, pgid)]"""
    table = process_table()
    found, frontier = [], [root_pid]
    while frontier:
        parent = frontier.pop()
        for pid, (ppid, pgid) in table.items():
            if ppid == parent and pid not in [x for x, _g in found]:
                found.append((pid, pgid))
                frontier.append(pid)
    return found


ENVIRON_LIMIT = 16 << 20  # the most of one process's environment that is read; a longer one is `unreadable`, never half-read (the kernel allows at most about 6 MiB)


def read_environ(pid):
    """The bytes of /proc/<pid>/environ, read in chunks up to ENVIRON_LIMIT. None when it is longer than that: the token may sit in the part not
    read, so the answer is `unreadable`, not `absent`. Raises OSError when the file cannot be opened."""
    chunks, total = [], 0
    with open("/proc/%d/environ" % pid, "rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                return b"".join(chunks)
            total += len(chunk)
            if total > ENVIRON_LIMIT:
                return None
            chunks.append(chunk)


def marked_pids(token, unreadable=None):
    """The live processes (other than this one) whose environment carries TOKEN_VAR=token: they inherited it from this run, wherever they went
    since. [] where /proc cannot be read. A process that cleared its environment is not found. A process whose environment is longer than
    ENVIRON_LIMIT cannot be searched: its pid is appended to the list `unreadable`, when one is given, so the caller can report it."""
    want = ("%s=%s" % (TOKEN_VAR, token)).encode()
    found = []
    try:
        names = os.listdir("/proc")
    except OSError:
        return found
    for name in names:
        if not name.isdigit() or int(name) == os.getpid():
            continue
        try:
            env = read_environ(int(name))
        except OSError:
            continue
        if env is None:
            if unreadable is not None:
                unreadable.append(int(name))
            continue
        if want in env.split(b"\0"):
            found.append(int(name))
    return found


def environ_has(pid, token):
    """True when the process's CURRENT environment (read now) carries exactly TOKEN_VAR=token. False when it cannot be read or is longer than ENVIRON_LIMIT."""
    want = ("%s=%s" % (TOKEN_VAR, token)).encode()
    try:
        env = read_environ(pid)
    except OSError:
        return False
    return env is not None and want in env.split(b"\0")


def ancestors_of(pid):
    """The pids above `pid` (its parent, that one's parent, ...), from the process table."""
    table, out, cur = process_table(), set(), pid
    while cur in table and table[cur][0] not in out and table[cur][0] > 0:
        cur = table[cur][0]
        out.add(cur)
    return out


def owned(pid):
    """True when the process belongs to the user running this one."""
    try:
        return os.stat("/proc/%d" % pid).st_uid == os.geteuid()
    except OSError:
        return False


def may_kill_marked(pid, token, skip):
    """Whether a process found only by the token may be killed: never this process or one in `skip` (our ancestors), only one of our own user,
    and only when its environment STILL carries the token when asked (read again here, just before the kill, so a pid that was reused or a
    process that changed since the scan is left alone)."""
    if pid == os.getpid() or pid in skip:
        return False
    if not owned(pid):
        return False
    return environ_has(pid, token)


def is_alive(pid):
    try:
        with open("/proc/%d/stat" % pid, encoding="utf-8") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return False


def kill_descendants():
    """SIGKILL every process this one started, and every process group they lead, then every process that still carries this run's token
    (one that left the tree by `setsid` or a double fork) and is of our own user, is not an ancestor of this process and still carries it when
    re-read just before the kill. Residual, not removed: a process of ours that copied the exact token into its environment is killed even if it
    is no descendant (the token is a secret of this run only as long as nobody copies it), and a pid reused between the re-read and the kill is
    still a race of microseconds. The capped runner starts each command in a session of its own, so a signal sent to
    this process never reaches it: this is the only thing that stops a `sleep` it left running. -> (how many processes it signalled, [pids
    still alive afterwards], which include the processes whose environment was too long to search and were therefore NOT killed).
    Native Windows: every command this script starts runs through sdrlib.run_capped, whose Job Object is terminated when the command ends and
    whose leftover check is exit 2 naming the pids (memo 2.1), so nothing is left for this function to find: it walks no /proc and
    signals nothing, and answers what the POSIX body answers when it finds nothing, (0, [])."""
    if sdrlib.WINDOWS:
        return 0, []
    mine = os.getpgrp()
    token = os.environ.get(TOKEN_VAR)
    seen, unread = set(), set()
    for _round in range(3):  # a process killed in one round may have forked in the meantime
        found = descendants(os.getpid())
        skip = ancestors_of(os.getpid()) if token else set()
        more = []
        extra = [(p, None) for p in (marked_pids(token, more) if token else []) if p not in [x for x, _g in found]]
        unread.update(p for p in more if p not in [x for x, _g in found] and owned(p))
        if not found and not extra:
            break
        for pid, pgid in found + extra:
            if pgid is None and not may_kill_marked(pid, token, skip):
                continue
            seen.add(pid)
            if pgid is not None and pgid != mine:
                try:
                    os.killpg(pgid, signal.SIGKILL)
                except OSError:
                    pass
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
    seen |= {p for p in unread if is_alive(p)}  # an environment too long to search is reported as still running, never skipped in silence
    left = []
    for _wait in range(20):  # the kernel needs a moment to reap them
        left = [p for p in sorted(seen) if is_alive(p)]
        if not left:
            break
        threading.Event().wait(0.05)
    return len(seen), left


def kill_sentence(signum, killed, survivors):
    """What the guard says after the kill. It claims only what it checked: the processes it found are gone, or these are still running."""
    head = "interrupted by signal %d: " % signum
    if survivors:
        return head + "%d process(es) this run started were killed, but %d are still running (pid %s): stop them yourself" % (
            killed - len(survivors), len(survivors), ", ".join(str(p) for p in survivors))
    return head + "%d process(es) this run started were killed and none is left (a process that left the session AND cleared its environment is not seen)" % killed


def install_signal_guard(report):
    """The first of SIGTERM, SIGHUP, SIGINT, SIGQUIT, SIGUSR1 or SIGUSR2 kills every process this one started, says what it did with
    report(text), and exits 128+signal (130 for ^C): the exit unwinds through the callers' `finally`, so temporary worktrees are removed. Later
    signals are ignored while it cleans up (a second one used to interrupt the cleanup and crash it). Only for a real command line: never in a
    selftest."""
    state = {"fired": False}
    os.environ[TOKEN_VAR] = "%d-%s" % (os.getpid(), os.urandom(6).hex())

    def handler(signum, _frame):
        if state["fired"]:
            return
        state["fired"] = True
        for sig in GUARDED_SIGNALS:
            try:
                signal.signal(sig, signal.SIG_IGN)
            except (ValueError, OSError):
                pass
        try:
            killed, survivors = kill_descendants()
            report(kill_sentence(signum, killed, survivors))
        except Exception:  # nothing may stop the exit
            pass
        raise SystemExit(128 + signum)
    for sig in GUARDED_SIGNALS:
        try:
            signal.signal(sig, handler)
        except (ValueError, OSError):  # not the main thread, or a signal this platform lacks
            pass


def run_one(cmd, cwd, timeout_s=None, cap=None):
    """One command through the kernel's capped runner. Its output goes nowhere (it was never read)."""
    return sdrlib.run_capped(cmd, cwd, dict(os.environ), cap, timeout_s, os.devnull)


def run_many(jobs, timeout_s=None, cap=None):
    """[(cmd, cwd)] all at once, one thread each. -> list of run_capped results in the order given."""
    results = [None] * len(jobs)

    def work(i, cmd, cwd):
        try:
            results[i] = run_one(cmd, cwd, timeout_s, cap)
        except BaseException as exc:  # a thread must not die silently: the caller re-raises
            results[i] = exc
    threads = [threading.Thread(target=work, args=(i, c, w), daemon=True) for i, (c, w) in enumerate(jobs)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    for r in results:
        if isinstance(r, BaseException):
            raise r
    return results


def is_killed(r, cap=None):
    """One run_capped result: the memory cap (or the kernel) killed it. The kernel's reading says so (read_rc: EVERY signal death, 129..192 and 124
    are `infrastructure: killed`, with a cap or without); a signal death in rc itself (sdrlib.is_infrastructure_rc: the library's one definition) is read
    here as killed too, so that a library that read one as a plain failure could not turn a kill into a red. `cap` is unused and kept for the
    callers. Imported by bench-workers.py."""
    return r["reading"].code == sdrlib.EXIT_CANNOT or (not r["timedOut"] and sdrlib.is_infrastructure_rc(r["rc"]))


def classify(results, cap=None):
    """ok | failed | killed | timeout for one run (one result, or the parts of a parallel run). A timeout wins over a kill, a kill over a failure."""
    if any(r["timedOut"] for r in results):
        return "timeout"
    if any(is_killed(r, cap) for r in results):
        return "killed"
    if any(r["rc"] != 0 for r in results):
        return "failed"
    return "ok"


def run_serial(cmd, cwd, timeout_s=None, cap=None):
    t = sdrlib.mono()
    r = run_one(cmd, cwd, timeout_s, cap)
    return sdrlib.mono() - t, [r["rc"]], classify([r], cap)


def run_parallel(parts, cwd, timeout_s=None, cap=None):
    t = sdrlib.mono()
    rs = run_many([(p, cwd) for p in parts], timeout_s, cap)
    return sdrlib.mono() - t, [r["rc"] for r in rs], classify(rs, cap)


def run_in_trees(cmd, trees, timeout_s=None, cap=None):
    t = sdrlib.mono()
    rs = run_many([(cmd, wt) for wt in trees], timeout_s, cap)
    return sdrlib.mono() - t, [r["rc"] for r in rs], classify(rs, cap)


def make_trees(root, n, setup="", ref="HEAD", timeout_s=None):
    """N detached worktrees of `ref` in a new temporary directory, the project's setup run in each. -> (base directory, [trees]).
    The caller owns the cleanup: cleanup_trees(root, base, trees). Imported by bench-workers.py."""
    base = tempfile.mkdtemp(prefix="bench-gate-lanes-")
    trees = []
    try:
        for i in range(n):
            wt = os.path.join(base, "lane%d" % (i + 1))
            r = sdrlib.git(root, "worktree", "add", "--detach", wt, ref)
            if r.rc != 0:
                raise RuntimeError("git worktree add failed: %s" % r.err.strip())
            trees.append(wt)
            if setup and run_one(setup, wt, timeout_s)["rc"] != 0:
                raise RuntimeError("the project's setup failed in a worktree: %s" % setup)
    except BaseException:
        cleanup_trees(root, base, trees)
        raise
    return base, trees


def cleanup_trees(root, base, trees):
    for wt in trees:
        sdrlib.git(root, "worktree", "remove", "--force", wt)
    shutil.rmtree(base, ignore_errors=True)


def bench_lanes_full(root, cmd, lanes, setup="", timeout_s=None, cap=None):
    """(alone seconds, alone exit, together seconds, together exits, load before/after, class of the worst run)."""
    base, trees = make_trees(root, lanes, setup, "HEAD", timeout_s)
    try:
        alone, codes, c1 = run_serial(cmd, trees[0], timeout_s, cap)
        before = load()
        together, tcodes, c2 = run_in_trees(cmd, trees, timeout_s, cap)
        cls = next((c for c in ("timeout", "killed") if c in (c1, c2)), "failed" if "failed" in (c1, c2) else "ok")
        return alone, codes[0], together, tcodes, [before, load()], cls
    finally:
        cleanup_trees(root, base, trees)


def bench_lanes(root, cmd, lanes, setup=""):
    """(alone seconds, alone exit, together seconds, together exits, load before/after)."""
    return bench_lanes_full(root, cmd, lanes, setup)[:5]


def report_lanes(lanes, alone, alone_exit, together, codes, loads):
    print("alone     %7.2f s   exit %s" % (alone, alone_exit))
    print("%d at once %7.2f s   exits %s   %s" % (lanes, together, codes, load_shown(loads)))
    if alone_exit != 0:
        print("\nThe gate fails even alone, so nothing about lanes can be concluded. Fix it first.")
        return 1
    bad = [i + 1 for i, c in enumerate(codes) if c != 0]
    if bad:
        print("\n%d of %d gates run at once failed (lane %s). This project cannot prove %d features at once "
              "as it stands: its gate shares something it does not isolate per run (a database, a port, a "
              "queue, a pool). Keep \"lanes\" at 1, or make the gate isolate it and measure again."
              % (len(bad), lanes, ", ".join(map(str, bad)), lanes))
        return 1
    print("\nAll %d passed at once. Each took about %.1fx its time alone, so %d lanes prove independent "
          "features in about %.0f%% of the time one lane takes — for features that do not depend on each "
          "other; a chain gains nothing. One measurement says little about flakiness under load: run it "
          "again before relying on it." % (lanes, together / alone if alone else 0, lanes,
                                           100.0 * together / (alone * lanes) if alone else 0))
    return 0


def split_gate(cmd):
    return [p.strip() for p in cmd.split("&&") if p.strip()]


def bench(cmd, cwd, runs, timeout_s=None, cap=None, warmup=0):
    """Alternating serial/parallel rounds. A killed or timed-out run ends the measurement: the rows so far are returned."""
    parts = split_gate(cmd)
    for _ in range(warmup):  # untimed, and never part of the rows
        run_serial(cmd, cwd, timeout_s, cap)
    rows = []
    for i in range(runs):  # alternate: S P, P S, ...
        order = ("serial", "parallel") if i % 2 == 0 else ("parallel", "serial")
        for kind in order:
            if kind == "parallel" and len(parts) < 2:
                continue
            before, p0 = load(), pressure()
            secs, codes, cls = run_serial(cmd, cwd, timeout_s, cap) if kind == "serial" else run_parallel(parts, cwd, timeout_s, cap)
            rows.append({"kind": kind, "seconds": round(secs, 2), "codes": codes, "load": [before, load()],
                         "pressure": [p0, pressure()], "class": cls})
            if cls in INFRA:
                return parts, rows
    return parts, rows


def infra_class(rows):
    return next((r["class"] for r in rows if r["class"] in INFRA), None)


def median(xs):
    xs = sorted(xs)
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2.0


def verdict(rows, threshold_s, cpus=None):
    """-> (verdict, reason, serial median or None): unmeasured | no-threshold | order-first | ok. `order-first` says the gate is too slow, and a loaded machine
    makes any gate look slow: when a serial run it rests on was noisy (load above `cpus`, default usable_cpus(), or not a finite number; an unreadable load is not
    noisy) the answer is `unmeasured`
    with a reason that begins `noisy: no verdict`, never `order-first`."""
    cpus = usable_cpus() if cpus is None else cpus
    bad = [r for r in rows if r["class"] != "ok"]
    ser = [r["seconds"] for r in rows if r["kind"] == "serial" and r["class"] == "ok"]
    if not rows or bad or not ser:
        why = ("a run was %s" % bad[0]["class"]) if bad else "no run was measured"
        return "unmeasured", why, None
    med = round(median(ser), 2)
    nz = sum(1 for r in rows if r["kind"] == "serial" and r["class"] == "ok" and noisy_run(r, cpus))
    if threshold_s is None:
        return "no-threshold", "no --threshold-s was given: the gate's own time is measured and compared with nothing%s" % (
            "; %d serial run(s) were noisy, so the time is not a clean measurement" % nz if nz else ""), med
    if med > threshold_s and nz:
        return "unmeasured", ("noisy: no verdict: the serial median %.2f s exceeds the threshold %.2f s, but %d of %d serial run(s) ran with the load above the "
                              "%s CPUs (or not a finite number), and a loaded machine makes a gate look slow: measure again when it is quieter"
                              % (med, threshold_s, nz, len(ser), cpus)), med
    if med > threshold_s:
        return "order-first", "the serial median %.2f s exceeds the threshold %.2f s you gave" % (med, threshold_s), med
    return "ok", "the serial median %.2f s is within the threshold %.2f s you gave" % (med, threshold_s), med


def report(parts, rows, cpus, warmup=0):
    infra = infra_class(rows)
    if infra:  # nothing could be measured: no timing line, no comparison
        print("infrastructure: %s: the gate was %s before it finished, so no timing is compared and this is not a failed gate. "
              "Check the memory cap, the timeout and the machine, then measure again."
              % (infra, "stopped by the timeout" if infra == "timeout" else "killed (signal 9 / exit 137)"))
        return 2
    for r in rows:
        print("%-8s %7.2f s   exit %-12s %s" % (r["kind"], r["seconds"], r["codes"], load_shown(r["load"])))
    nz = noisy_count(rows, cpus)
    if nz:  # before every early return: a one-command gate and a failed run are measured on the same machine
        print("The machine's load exceeded its CPU count (%s) or was not a finite number during %d run(s): treat the numbers as noisy "
              "and measure again when it is quieter." % (cpus, nz))
    if sdrlib.WINDOWS and any(None in r["load"] for r in rows):  # Revision 13: there is no load average there; an unmeasured load is said, never judged noisy
        print("The load average is not available on native Windows: the runs' load is unmeasured, and an unmeasured load is not judged noisy.")
    if warmup == 0:
        print("(no --warmup: run 1 may include a cold start)")
    failed = [r for r in rows if any(c != 0 for c in r["codes"])]
    if failed:
        print("\nA run failed, so no timing is compared: a failed command's duration says nothing about "
              "a passing one. Fix the gate (or the environment) and measure again.")
        return 1
    if len(parts) < 2:
        print("\nThe gate is one command, so there is nothing to run at once. Its duration is the number above.")
        return 0
    ser = [r["seconds"] for r in rows if r["kind"] == "serial"]
    par = [r["seconds"] for r in rows if r["kind"] == "parallel"]
    print("\nserial   %s   parallel %s   (%d CPUs)" % (ser, par, cpus))
    if len(ser) < 2 or len(par) < 2:
        print("One run of each says nothing about noise: measure with --runs 2 or more before comparing.")
        return 0
    # The gain has to beat the runs' own spread, or it is noise rather than a result. No fixed
    # threshold: a number chosen here would be one more unmeasured number.
    gain = min(ser) - max(par)
    spread = (max(ser) - min(ser)) + (max(par) - min(par))
    if gain > spread:
        print("Running the %d parts at once was faster in every run, by more than the runs varied among "
              "themselves (%.2f s against %.2f s of spread). If they do not depend on each other's output, a "
              "gate that runs them concurrently and fails when any fails is worth putting in %s — yours to "
              "write and confirm; this script changes nothing." % (len(parts), gain, spread, CONFIG))
    else:
        print("The difference (%.2f s) is within the runs' own spread (%.2f s): no case for changing the gate."
              % (gain, spread))
    return 0


def json_report(cmd, rows, cpus, threshold_s):
    v, why, med = verdict(rows, threshold_s, cpus)
    runs = [{"kind": r["kind"], "seconds": r["seconds"], "codes": r["codes"], "load": r["load"], "pressure": r["pressure"],
             "class": r["class"]} for r in rows]
    return {"gate": cmd, "runs": runs, "serialMedianS": med, "cpus": cpus, "noisyRuns": noisy_count(rows, cpus),
            "verdict": v, "reason": why}


# ---------------------------------------------------------------- selftest

MADE = []  # every directory this selftest makes with mkdtemp, recorded on the line after it; none may be left at its end (never a glob of the temporary folder)


class Tally:
    def __init__(self):
        self.ok = 0
        self.failed = 0
        self.skipped = 0
        self.killed = 0
        self.retries = 0  # timing assertions that failed once and were run again: printed at the end, so a host that is always stalling is visible
        self.kit = None

    def case(self, name, cond, detail=""):
        if said_not_run(name[:-len(RETRY_NOTE)] if name.endswith(RETRY_NOTE) else name):  # addendum B.1a item 2: a case that said NOT RUN prints no ok line
            if cond:
                return
            detail = NOT_RUN_FAILED
        if cond:
            self.ok += 1
            print("  ok   " + name)
        else:
            self.failed += 1
            print("  FAIL %s%s" % (name, "  [%s]" % detail if detail else ""))

    def timed(self, name, attempt):
        """A case that measures real time: `attempt()` -> (logic_ok, timing_ok, detail); only a failed timing assertion is run once more (hardware-probe.retry_timing)."""
        passed, used, detail = self.kit.retry_timing(attempt)
        self.retries += used
        self.case(name + (RETRY_NOTE if used else ""), passed, detail)

    def skip(self, name, why):
        if sdrlib.WINDOWS:  # addendum D.7: on native Windows a skip names no facility, so it is a failure, never an rc-2 `not executed`
            return self.case(name + " (skipped on native Windows with no facility named)", False, why)
        self.skipped += 1
        print("  not executed %s  [%s]" % (name, why))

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
        print("\n%d failed, %d not executed, %d timing retries used" % (self.failed, self.skipped, self.retries))
        sdrlib.summary(NAME, "selftest %d cases ok, %d planted-defect assertions held (scenario assertions, not source mutations)%s" % (self.ok, self.killed, sdrlib.not_run_suffix()))
        return 1 if self.failed else (2 if self.skipped else 0)


RETRY_NOTE = "  (timing retry used)"  # what Tally.timed appends to a case's name; Tally.case looks a name up without it (addendum B.2's normalisation)
NOT_RUN_FAILED = "a case that said NOT RUN went on and failed"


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


SELFTEST = {"flags": False}  # True while the selftest runs: run_main then adds the two flags every case that is not about them would otherwise have to carry


def selftest_flags(argv):
    """The flags a selftest case gets for free so that the refusal to measure with no cap and no timeout does not stop it: `--allow-uncapped` unless the case
    names a cap or says it itself, and `--timeout-s 120` unless the case names a timeout. A case about the refusal itself calls run_main(argv, inject=False)."""
    pre = []
    if "--cap" not in argv and "--allow-uncapped" not in argv:
        pre.append("--allow-uncapped")
    if "--timeout-s" not in argv:
        pre += ["--timeout-s", "120"]
    return pre + list(argv)


def run_main(argv, inject=True):
    """Run main() in this process; -> (rc, stdout, stderr)."""
    if SELFTEST["flags"] and inject:
        argv = selftest_flags(argv)
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = guarded(argv)
    return rc, out.getvalue(), err.getvalue()


def alive(pid):
    try:
        with open("/proc/%d/stat" % pid, encoding="utf-8") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return False


def _orphan(code, token_value, name=TOKEN_VAR):
    """Start `python -c code` with name=token_value in its environment as an orphan (sh starts it in the background and exits), so it is no
    descendant of this process. -> its pid."""
    env = dict(os.environ)
    env.pop(TOKEN_VAR, None)
    env[name] = token_value
    p = subprocess.run(["sh", "-c", "\"$0\" -c \"$1\" </dev/null >/dev/null 2>&1 & echo $!", sys.executable, code], env=env, stdout=subprocess.PIPE, timeout=30)
    return int(p.stdout.decode().strip())


# Every case name and plant label of _selftest_f3's decoy block, as a root Linux run prints them (addendum D.7): each one reads /proc (`alive`, the scan) and
# starts its decoys with `sh -c ... &`, so on native Windows each says NOT RUN (/proc), one line per name, before any of the block runs.
F3_PROC_CASES = (
    "a same-user process that is no descendant and carries the exact token is killed",
    "plant held: H-F3-R2F5a",
    "processes carrying a near-miss token (a longer value, a shorter one, another variable name, an empty value) are not touched",
    "plant held: H-F3-R2F5b",
    "a process of ANOTHER user that carries the exact token is not killed (and is not reported as killed)",
    "plant held: H-F3-R2F5c",
    "a pid the scan listed whose environment no longer carries the token is not killed (re-read just before the kill)",
    "plant held: H-F3-R2F5d",
    "the killer never kills itself or an ancestor that carries the token (two shells above it)",
    "plant held: H-F3-R2F5e",
    "the decoy's environment is over 1 MiB and the token is its last entry (so the test can tell a 1 MiB read from a full one)",
    "a process whose environment is over 1 MiB with the token last is found by the scan and by the re-read",
    "plant held: H-F4-R2F3a",
    "an environment longer than the limit is not read half: it is in the `unreadable` list and not in the found list",
    "the killer reports a process it could not search as still running, and does not kill it",
    "plant held: H-F4-R2F3b",
    "with the real limit the killer kills the process whose environment is over 1 MiB and does not list it as running",
    "plant held: H-F4-R2F3c",
)


def f3_said_not_run():
    """True on native Windows, after one sdrlib.posix_only("/proc", <name>) for every name of F3_PROC_CASES (all of them: a list, not a generator that
    stops at the first); False on POSIX, where posix_only prints nothing and the block runs."""
    return any([sdrlib.posix_only("/proc", name) for name in F3_PROC_CASES])


def _selftest_f3(t, expect, py, tmp):
    """H-F3 R2F5: the token killer's limits, with decoys that carry the exact token or only look like it. Every decoy is a `sleep`-like python we
    started here and kill by its exact pid at the end."""
    if not f3_said_not_run():  # addendum D.7: on native Windows every case of this block says NOT RUN (/proc) before any of it runs
        tok = "f3-%d-%s" % (os.getpid(), os.urandom(4).hex())
        old = os.environ.get(TOKEN_VAR)
        os.environ[TOKEN_VAR] = tok
        sleeper = "import time; time.sleep(120)"
        nobody = "import os,time; os.setuid(65534); time.sleep(120)"
        pids = []

        def wait_for(cond, secs=5.0):
            end = sdrlib.mono() + secs
            while sdrlib.mono() < end:
                if cond():
                    return True
                threading.Event().wait(0.05)
            return cond()
        try:
            same = _orphan(sleeper, tok)
            near = [_orphan(sleeper, tok + "x"), _orphan(sleeper, tok[:-1]), _orphan(sleeper, tok, TOKEN_VAR + "X"), _orphan(sleeper, "")]
            other = _orphan(nobody, tok) if os.geteuid() == 0 else None
            pids = [same, other] + near
            wait_for(lambda: all(p is None or os.path.isdir("/proc/%d" % p) for p in pids))
            if other is not None:
                wait_for(lambda: os.stat("/proc/%d" % other).st_uid == 65534)
            threading.Event().wait(0.2)
            killed, left = kill_descendants()
            expect("a same-user process that is no descendant and carries the exact token is killed", wait_for(lambda: not alive(same), 3.0), "pid %d" % same)
            t.plant("H-F3-R2F5a", not alive(same))
            expect("processes carrying a near-miss token (a longer value, a shorter one, another variable name, an empty value) are not touched",
                   all(alive(p) for p in near), str([(p, alive(p)) for p in near]))
            t.plant("H-F3-R2F5b", all(alive(p) for p in near))
            if other is None:
                t.skip("a process of another user that carries the token is not killed", "not running as root: no second user to start one as")
            else:
                expect("a process of ANOTHER user that carries the exact token is not killed (and is not reported as killed)", alive(other) and other not in left,
                       "pid %d alive %s" % (other, alive(other)))
                t.plant("H-F3-R2F5c", alive(other))
            # the pid of a process WITHOUT the token handed to the killer as if the scan had found it (a pid reused since): the re-read refuses it
            saved = globals()["marked_pids"]
            globals()["marked_pids"] = lambda token, unreadable=None: [near[0]]
            try:
                kill_descendants()
            finally:
                globals()["marked_pids"] = saved
            expect("a pid the scan listed whose environment no longer carries the token is not killed (re-read just before the kill)", alive(near[0]))
            t.plant("H-F3-R2F5d", alive(near[0]))
            # never an ancestor, never itself: two shells above a process that carries the token and runs the killer
            probe = ("import importlib.util,os,sys\n"
                     "spec = importlib.util.spec_from_file_location('bg', sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
                     "up = [os.getppid()]\n"
                     "up.append(m.process_table()[up[0]][0])\n"
                     "m.kill_descendants()\n"
                     "import time; time.sleep(0.3)\n"
                     "print('self-alive ancestors', [m.is_alive(p) for p in up])\n")
            pf = os.path.join(tmp, "f3-probe.py")
            with open(pf, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(probe)
            cmd = "sh -c '\"$0\" \"$1\" \"$2\"; true' \"$0\" \"$1\" \"$2\"; true"
            pr = subprocess.run(["sh", "-c", cmd, sys.executable, pf, os.path.abspath(__file__)], env=dict(os.environ), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
            got = pr.stdout.decode("utf-8", "replace")
            expect("the killer never kills itself or an ancestor that carries the token (two shells above it)", "self-alive ancestors [True, True]" in got, got[-300:])
            t.plant("H-F3-R2F5e", "self-alive ancestors [True, True]" in got)
            # an environment over 1 MiB with the token LAST (the scan used to read the first 1 MiB only): found and killed; over the limit: reported, never skipped
            launcher = ("import os,subprocess,sys\n"
                        "env = {'PAD%d' % i: 'x' * 100000 for i in range(12)}\n"
                        "env['PATH'] = os.environ['PATH']\n"
                        "env[sys.argv[1]] = sys.argv[2]\n"
                        "p = subprocess.Popen([sys.executable, '-c', sys.argv[3]], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,\n"
                        "                     start_new_session=True)\n"
                        "print(p.pid)\n")
            bigs = []
            for _i in range(2):
                bigs.append(int(subprocess.run([sys.executable, "-c", launcher, TOKEN_VAR, tok, sleeper], stdout=subprocess.PIPE, timeout=30).stdout.decode().strip()))
            pids += bigs
            wait_for(lambda: all(os.path.exists("/proc/%d/environ" % p) for p in bigs))
            threading.Event().wait(0.2)
            with open("/proc/%d/environ" % bigs[0], "rb") as fh:
                env_big = fh.read()
            expect("the decoy's environment is over 1 MiB and the token is its last entry (so the test can tell a 1 MiB read from a full one)",
                   len(env_big) > (1 << 20) and env_big.rstrip(b"\0").split(b"\0")[-1] == ("%s=%s" % (TOKEN_VAR, tok)).encode(), "%d bytes" % len(env_big))
            saved_limit = globals()["ENVIRON_LIMIT"]
            try:
                expect("a process whose environment is over 1 MiB with the token last is found by the scan and by the re-read",
                       bigs[0] in marked_pids(tok) and environ_has(bigs[0], tok), str(marked_pids(tok)))
                t.plant("H-F4-R2F3a", bigs[0] in marked_pids(tok))
                globals()["ENVIRON_LIMIT"] = 512 * 1024  # now the decoys are longer than what may be read
                more = []
                found = marked_pids(tok, more)
                expect("an environment longer than the limit is not read half: it is in the `unreadable` list and not in the found list",
                       bigs[0] in more and bigs[0] not in found and not environ_has(bigs[0], tok), "found %s unreadable %s" % (found, more))
                killed, left = kill_descendants()
                expect("the killer reports a process it could not search as still running, and does not kill it",
                       bigs[0] in left and alive(bigs[0]) and str(bigs[0]) in kill_sentence(signal.SIGTERM, killed, left), "left %s" % left)
                t.plant("H-F4-R2F3b", bigs[0] in left and alive(bigs[0]))
            finally:
                globals()["ENVIRON_LIMIT"] = saved_limit
            killed, left = kill_descendants()
            expect("with the real limit the killer kills the process whose environment is over 1 MiB and does not list it as running",
                   wait_for(lambda: not alive(bigs[0]), 3.0) and bigs[0] not in left, "left %s alive %s" % (left, alive(bigs[0])))
            t.plant("H-F4-R2F3c", not alive(bigs[0]))
        finally:
            for p in pids:
                if p:
                    try:
                        os.kill(p, signal.SIGKILL)
                    except OSError:
                        pass
            if old is None:
                os.environ.pop(TOKEN_VAR, None)
            else:
                os.environ[TOKEN_VAR] = old
    # numbers written with `_` or spaces are not numbers
    for flag, val in (("--runs", "1_0"), ("--lanes", "1_0"), ("--warmup", " 1"), ("--runs", "\u0661"), ("--timeout-s", "1_0"), ("--threshold-s", "1_0"), ("--timeout-s", " 5")):
        p = subprocess.run([sys.executable, os.path.abspath(__file__), "--root", tmp, "--gate", "true", flag, val], stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        expect("%s %r is refused, exit 2, before anything runs" % (flag, val), p.returncode == 2 and b"serial" not in p.stdout, "rc %s %s" % (p.returncode, p.stdout[-200:]))
    p = subprocess.run([sys.executable, os.path.abspath(__file__), "--root", tmp, "--gate", "true", "--runs", "1_0"], stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
    t.plant("H-F3-R2F4c", p.returncode == 2 and b"serial" not in p.stdout)
    p = subprocess.run([sys.executable, os.path.abspath(__file__), "--root", tmp, "--gate", "true", "--timeout-s", "1_0"], stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
    t.plant("H-F3-R2F4d", p.returncode == 2 and b"serial" not in p.stdout)
    pf = os.path.join(tmp, "pressure")
    with open(pf, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("some avg10=1_0 avg60=0.00 avg300=0.00 total=0\n")
    t.plant("H-F3-R2F4e", pressure(pf) is None)


_ABSENT = object()  # os_swapped: the marker of a name this platform's `os` does not have


@contextlib.contextmanager
def os_swapped(**fakes):
    """Replace functions of `os` for one case and put back exactly what was there (addendum D.3): each name is saved with getattr(os, name, _ABSENT), and
    a name the platform does not have (os.sched_getaffinity on native Windows) is removed again with delattr, so the injected cases run there too."""
    saved = {name: getattr(os, name, _ABSENT) for name in fakes}
    try:
        for name, fake in fakes.items():
            setattr(os, name, fake)
        yield
    finally:
        for name, old in saved.items():
            if old is _ABSENT:
                if hasattr(os, name):
                    delattr(os, name)
            else:
                setattr(os, name, old)


def _selftest_noise(expect, t, tmp, slow, cpus):
    """H-REV-3 and H-REV-4: a loaded machine gives no `order-first`, every report counts its noisy runs, and the CPU count is the usable one."""
    def row(sec, load, kind="serial"):
        return {"kind": kind, "seconds": sec, "codes": [0], "load": load, "pressure": [None, None], "class": "ok"}
    quiet, loud = [row(1.0, [0.1, 0.2]), row(1.1, [0.2, 0.2])], [row(1.0, [0.1, 0.2]), row(1.1, [99.0, 99.0])]
    expect("verdict: quiet slow serial runs are `order-first`", verdict(quiet, 0.5, 4)[0] == "order-first" and noisy_count(quiet, 4) == 0)
    v, why, _m = verdict(loud, 0.5, 4)
    expect("verdict: a noisy serial run under a slow median is `unmeasured` with `noisy: no verdict`, not `order-first`",
           v == "unmeasured" and why.startswith("noisy: no verdict") and "1 of 2" in why, "%s %s" % (v, why))
    t.plant("H-REV-3a", v != "order-first" and noisy_count(loud, 4) == 1)
    expect("verdict: a fast median stays `ok` under load, and no threshold still reports the time",
           verdict(loud, 5.0, 4)[0] == "ok" and verdict(loud, None, 4)[0] == "no-threshold" and "noisy" in verdict(loud, None, 4)[1])
    # WINDOWS-PORT-ADDENDUM Revision 13 (every OS): a load that could not be read (native Windows has no load average) is unmeasured, never noisy
    unread = [row(1.0, [None, None]), row(1.1, [None, None])]
    with contextlib.redirect_stdout(io.StringIO()) as out:
        report(["only"], unread, 4)
    expect("noisy_run: a run whose load is unmeasured (None) is not noisy, the verdict stays `order-first`, and its row says `load unmeasured`",
           not noisy_run(row(1.0, [None, None]), 4) and noisy_count(unread, 4) == 0 and verdict(unread, 0.5, 4)[0] == "order-first"
           and json_report("g", unread, 4, 0.5)["noisyRuns"] == 0 and "load unmeasured" in out.getvalue() and "exceeded its CPU count" not in out.getvalue()
           and noisy_run(row(1.0, [None, 99.0]), 4) and not noisy_run({"load": None}, 4), out.getvalue())
    one = [row(0.4, [0.1, 0.1]), row(0.4, [50.0, 50.0])]
    with contextlib.redirect_stdout(io.StringIO()) as out:
        rc = report(["only"], one, 4)
    expect("report: a one-command gate prints the noisy note too", rc == 0 and "exceeded its CPU count (4)" in out.getvalue() and "during 1 run(s)" in out.getvalue(), out.getvalue())
    t.plant("H-REV-3b", "exceeded its CPU count" in out.getvalue())
    doc = json_report("g", loud, 4, 0.5)
    expect("--json: noisyRuns and the noisy verdict are in the object", doc["noisyRuns"] == 1 and doc["verdict"] == "unmeasured" and doc["cpus"] == 4, str(doc))
    t.plant("H-REV-3c", doc["noisyRuns"] == 1)
    expect("an error document carries noisyRuns 0 and the usable CPU count", error_doc("x")["noisyRuns"] == 0 and error_doc("x")["cpus"] == usable_cpus())
    # H-REV-4: the count is the affinity, not the machine's: a box limited to 2 of 12 CPUs trips at load 3
    with os_swapped(sched_getaffinity=lambda _pid: {0, 1}, cpu_count=lambda: 12):
        limited = usable_cpus()
    expect("usable_cpus: affinity of 2 on a 12-CPU machine is 2, so a load of 3 is noisy (os.cpu_count would say 12 and never trip)",
           limited == 2 and noisy_run(row(1.0, [3.0, 3.0]), limited) and not noisy_run(row(1.0, [3.0, 3.0]), 12))
    t.plant("H-REV-4", limited == 2)
    with os_swapped(sched_getaffinity=lambda _pid: (_ for _ in ()).throw(OSError("no affinity")), cpu_count=lambda: 12):
        fallback = usable_cpus()
    expect("usable_cpus: without affinity it falls back to the machine's count", fallback == 12)
    # H-F7: exactly the CPU count is NOT noisy, a load that is not a finite number is, and `main` judges against usable_cpus(), not os.cpu_count()
    expect("noisy_run: a load exactly equal to the CPU count is quiet, a hair above it is noisy",
           not noisy_run(row(1.0, [4.0, 4.0]), 4) and noisy_run(row(1.0, [4.0, 4.01]), 4) and noisy_run(row(1.0, [4.01, 0.1]), 4))
    t.plant("H-F7-bg-ge", not noisy_run(row(1.0, [4.0, 4.0]), 4) and verdict([row(1.0, [4.0, 4.0])], 0.5, 4)[0] == "order-first")
    expect("verdict: a slow serial median at a load exactly equal to the CPU count is `order-first`, not `unmeasured`",
           verdict([row(1.0, [4.0, 4.0]), row(1.1, [4.0, 4.0])], 0.5, 4)[0] == "order-first")
    expect("noisy_run: nan and infinity are noisy (`nan > cpus` is false, so a bare comparison would call them quiet)",
           noisy_run(row(1.0, [float("nan"), 0.1]), 4) and noisy_run(row(1.0, [0.1, float("inf")]), 4) and noisy_run(row(1.0, [float("-inf"), 0.1]), 4))
    t.plant("H-F7-R2F7", noisy_run(row(1.0, [float("nan"), 0.1]), 4))
    saved_load = globals()["load"]
    globals()["load"] = lambda: 3.0
    try:
        with os_swapped(sched_getaffinity=lambda _pid: {0, 1}, cpu_count=lambda: 12):
            rc_t, out_t, _e = run_main(["--root", tmp, "--gate", slow, "--runs", "1"])
            rc_j, out_j, _e = run_main(["--root", tmp, "--gate", slow, "--runs", "1", "--json", "--threshold-s", "0.01"])
    finally:
        globals()["load"] = saved_load
    try:
        dj = json.loads(out_j)
    except ValueError:
        dj = {}
    expect("main: the report and the --json object judge the load against the usable CPUs (2 here), not os.cpu_count() (12): the note names 2 and the run is noisy",
           rc_t == 0 and "exceeded its CPU count (2)" in out_t and "during 1 run(s)" in out_t and dj.get("cpus") == 2 and dj.get("noisyRuns") == 1
           and dj.get("verdict") == "unmeasured", "%s\n%s\n%s" % (rc_t, out_t, out_j))
    t.plant("H-F7-bg-main-cpu", "exceeded its CPU count (2)" in out_t and dj.get("noisyRuns") == 1)
    rc, out, err = run_main(["--root", tmp, "--gate", slow, "--runs", "1", "--json", "--threshold-s", "0.01"])
    try:
        d = json.loads(out)
    except ValueError:
        d = {}
    expect("--json end to end: noisyRuns is an integer and a slow gate is `order-first` only when no run was noisy",
           isinstance(d.get("noisyRuns"), int) and d.get("cpus") == usable_cpus() and (d.get("verdict") == "order-first") == (d.get("noisyRuns") == 0), out)


QUIET_LOAD = 0.1  # the load average the selftest's cases see: a fact they inject, never the host's own (a busy or a small machine made 3 of 3 runs fail)


def selftest():
    """Every case runs in the sandbox of hardware-probe.py (scratch outside any git repository whatever TMPDIR is) with a quiet load average injected: no case
    reads the host's CPU count or load. The cases that measure real time (a sleep) assert an ORDER with a margin, and are run once more when only that fails."""
    kit = sdrlib.load_sibling("hardware-probe.py", "hardware_probe")
    t = Tally()
    t.case(*tally_rule_two())  # item 3 review m2: every OS
    t.kit = kit
    saved_load = globals()["load"]
    globals()["load"] = lambda: QUIET_LOAD
    SELFTEST["flags"] = True
    try:
        with kit.selftest_sandbox():
            _selftest_body(t)
    finally:
        SELFTEST["flags"] = False
        globals()["load"] = saved_load
    left = [d for d in MADE if os.path.lexists(d)]
    for d in left:  # a folder found left is removed here: the case stays red, the machine stays clean
        sdrlib.remove_tree(d, NAME)
    t.case("no bench-gate-selftest folder is left", bool(MADE) and not left,
           ("left behind: %s" % ", ".join(left[:3])) if left else "no directory was recorded")
    return t.finish()


def _selftest_body(t):
    fx = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "hardware")
    tmp = tempfile.mkdtemp(prefix="bench-gate-selftest-")
    MADE.append(tmp)
    t.kit.sandbox_case(t, tmp)
    py = sys.executable.replace("\\", "/")
    slow = '"%s" -c "import time; time.sleep(0.4)"' % py
    bad = '"%s" -c "raise SystemExit(3)"' % py
    cpus = usable_cpus()

    def expect(name, cond, detail=""):
        t.case(name, cond, detail)
    half = '"%s" -c "import time; time.sleep(0.5)"' % py  # three parts of 0.5 s: in series 1.5 s, at once about 0.5 s, so the order holds with 1 s to spare

    def at_once():
        parts_, rows_ = bench("%s && %s && %s" % (half, half, half), tmp, 2)
        ser_ = [r["seconds"] for r in rows_ if r["kind"] == "serial"]
        par_ = [r["seconds"] for r in rows_ if r["kind"] == "parallel"]
        with contextlib.redirect_stdout(io.StringIO()) as out_:
            rc_ = report(parts_, rows_, cpus)
        order = [r["kind"] for r in rows_] == ["serial", "parallel", "parallel", "serial"]
        return order, max(par_) < min(ser_) and rc_ == 0 and "changes nothing" in out_.getvalue(), "serial %s parallel %s\n%s" % (ser_, par_, out_.getvalue())
    t.timed("the order of runs alternates, and three independent parts run at once faster than in series (and a faster parallel run is reported, nothing is written)", at_once)
    parts, rows = bench("%s && %s" % (slow, slow), tmp, 2)
    kinds = [r["kind"] for r in rows]
    expect("the order of runs alternates (two parts)", kinds == ["serial", "parallel", "parallel", "serial"])
    parts, rows = bench("%s && %s" % (slow, bad), tmp, 1)
    with contextlib.redirect_stdout(io.StringIO()) as out:
        rc = report(parts, rows, cpus)
    expect("a failed run is never compared", rc == 1 and "no timing is compared" in out.getvalue())
    parts, rows = bench(slow, tmp, 1)
    expect("a one-command gate is only run serially", [r["kind"] for r in rows] == ["serial"])
    noisy = [{"kind": "serial", "seconds": 0.04, "codes": [0], "load": [None, None], "class": "ok"},
             {"kind": "parallel", "seconds": 0.02, "codes": [0, 0], "load": [None, None], "class": "ok"},
             {"kind": "parallel", "seconds": 0.03, "codes": [0, 0], "load": [None, None], "class": "ok"},
             {"kind": "serial", "seconds": 0.05, "codes": [0], "load": [None, None], "class": "ok"}]
    with contextlib.redirect_stdout(io.StringIO()) as out:
        report(["a", "b"], noisy, 4)
    expect("a gain inside the runs' own spread is called noise", "within the runs' own spread" in out.getvalue())

    # --lanes: a gate that isolates nothing passes at once; one holding a shared lock does not
    repo = tempfile.mkdtemp(prefix="bench-gate-lanes-selftest-")
    MADE.append(repo)
    lock = os.path.join(tempfile.gettempdir(), "bench-gate-selftest-lock-%d" % os.getpid())
    try:
        sdrlib.git(repo, "init", "-q")
        with open(os.path.join(repo, "ok.sh"), "w", encoding="utf-8", newline="\n") as f:
            f.write("sleep 1\n")  # alone 1 s, two at once about 1 s: the margin against `twice alone` is a whole second
        with open(os.path.join(repo, "shared.sh"), "w", encoding="utf-8", newline="\n") as f:
            f.write("mkdir %s 2>/dev/null || exit 7\nsleep 2\nrmdir %s\n" % (lock.replace("\\", "/"), lock.replace("\\", "/")))  # the two runs overlap unless one starts 2 s after the other
        sdrlib.git(repo, "add", "-A")
        sdrlib.git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x")
        def isolated():
            a_, ae_, tg_, codes_, loads_ = bench_lanes(repo, "bash ok.sh", 2)
            with contextlib.redirect_stdout(io.StringIO()) as out_:
                rc_ = report_lanes(2, a_, ae_, tg_, codes_, loads_)
            return ae_ == 0 and codes_ == [0, 0], rc_ == 0 and tg_ < 2 * a_, "alone %.2f together %.2f %s" % (a_, tg_, codes_)
        t.timed("a gate that isolates its runs passes at once, faster than twice alone (a timing failure is run once more; a failed exit is not)", isolated)

        def shared():
            a_, ae_, tg_, codes_, loads_ = bench_lanes(repo, "bash shared.sh", 2)
            with contextlib.redirect_stdout(io.StringIO()) as out_:
                rc_ = report_lanes(2, a_, ae_, tg_, codes_, loads_)
            return True, rc_ == 1 and 7 in codes_ and "cannot prove 2 features at once" in out_.getvalue(), "%s %s" % (rc_, codes_)
        t.timed("a gate sharing something it does not isolate fails at once, and lanes are refused (the two runs must overlap: a timing failure is run once more)", shared)
        wts = sdrlib.git(repo, "worktree", "list").out.decode()
        expect("the temporary worktrees are removed", wts.count("\n") == 1)
        rc, out, err = run_main(["--root", repo, "--lanes", "2", "--gate", "kill -9 $$"])
        expect("lanes: a killed gate is infrastructure, exit 2, no verdict about lanes",
               rc == 2 and "infrastructure: killed" in out and "cannot prove" not in out, out)
    finally:
        sdrlib.remove_tree(repo, NAME)
        if os.path.isdir(lock):
            os.rmdir(lock)

    # killed is not a red, and a hung gate is stopped
    killed_root = os.path.join(fx, "project-killed")
    rc, out, err = run_main(["--root", killed_root, "--runs", "1"])
    expect("a gate that kills itself is `infrastructure: killed`, exit 2, and no timing line",
           rc == 2 and "infrastructure: killed" in out and " s   exit" not in out, out)
    t.plant("H-PD-21", rc == 2 and "infrastructure: killed" in out and " s   exit" not in out)
    rc, out, err = run_main(["--root", killed_root, "--json", "--runs", "1"])
    try:
        doc = json.loads(out)
    except ValueError:
        doc = {}
    expect("--json on a killed gate: verdict unmeasured, class killed, exit 2, the sentence on stderr",
           rc == 2 and doc.get("verdict") == "unmeasured" and doc["runs"][0]["class"] == "killed" and "infrastructure: killed" in err, out + err)
    t.plant("H-PD-22", rc == 2 and doc.get("verdict") == "unmeasured")
    pidfile = os.path.join(tmp, "child.pid")
    hung = "sleep 60 & echo $! > %s; wait" % pidfile
    t0 = sdrlib.mono()
    rc, out, err = run_main(["--root", tmp, "--gate", hung, "--runs", "1", "--timeout-s", "1"])
    took = sdrlib.mono() - t0
    expect("a gate sleeping past --timeout-s is `timeout`, exit 2, returned promptly",
           rc == 2 and "infrastructure: timeout" in out and took < 20, "%s %.1fs %s" % (rc, took, out))
    child = int(open(pidfile, encoding="utf-8").read().strip()) if os.path.exists(pidfile) else 0
    if not any([sdrlib.posix_only("/proc", name) for name in ("after a timeout no process of the gate's group survives", "plant held: H-PD-16")]):  # memo 1.2: alive() reads /proc
        for _ in range(20):
            if not alive(child):
                break
            threading.Event().wait(0.1)
        expect("after a timeout no process of the gate's group survives", child > 0 and not alive(child), "child %s" % child)
        t.plant("H-PD-16", child > 0 and not alive(child))
    # a signal sent to the command stops what the gate started (the capped runner puts each command in a session of its own)
    # memo 1.2 (bench-gate's SIGHUP/QUIT/USR1/USR2 row; alive() reads /proc): on native Windows each signal case and its plants say NOT RUN under
    # their Linux names (a list, so every name says it)
    signal_cases = [("signal %d sent to the command: its exit is %d, it says so, and the gate's `sleep` is dead" % (n, 128 + n), fac)
                    for n, fac in ((15, "/proc"), (1, "SIGHUP"), (2, "/proc"), (3, "SIGQUIT SIGUSR1 SIGUSR2"), (10, "SIGQUIT SIGUSR1 SIGUSR2"), (12, "SIGQUIT SIGUSR1 SIGUSR2"))]
    signal_cases += [("plant held: H-A-RF1", "/proc"), ("every signal the guard names is one of TERM, HUP, INT, QUIT, USR1, USR2", "SIGQUIT SIGUSR1 SIGUSR2"),
                     ("plant held: H-A-R2F1", "SIGQUIT SIGUSR1 SIGUSR2")]
    if not any([sdrlib.posix_only(fac, name) for name, fac in signal_cases]):
        survivors = []
        for sig in GUARDED_SIGNALS:
            pidfile = os.path.join(tmp, "sig-%d.pid" % sig)
            proc = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--root", tmp, "--runs", "1", "--timeout-s", "100", "--allow-uncapped", "--gate",
                                     "sleep 8 & echo $! > %s; wait" % pidfile], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            for _ in range(100):
                if os.path.exists(pidfile) and open(pidfile, encoding="utf-8").read().strip():
                    break
                threading.Event().wait(0.1)
            child = int(open(pidfile, encoding="utf-8").read().strip()) if os.path.exists(pidfile) and open(pidfile, encoding="utf-8").read().strip() else 0
            proc.send_signal(sig)
            try:
                sout, _serr = proc.communicate(timeout=20)
                code = proc.returncode
            except subprocess.TimeoutExpired:
                proc.kill()
                sout, code = proc.communicate()[0], None
            for _ in range(30):
                if not alive(child):
                    break
                threading.Event().wait(0.1)
            if child <= 0 or alive(child):
                survivors.append(sig)
                if child > 0:
                    os.kill(child, signal.SIGKILL)
            expect("signal %d sent to the command: its exit is %d, it says so, and the gate's `sleep` is dead" % (sig, 128 + sig),
                   code == 128 + sig and b"interrupted by signal %d" % sig in sout and child > 0 and not alive(child), "%s %s" % (code, sout))
        t.plant("H-A-RF1", not survivors)
        expect("every signal the guard names is one of TERM, HUP, INT, QUIT, USR1, USR2",
               set(GUARDED_SIGNALS) == {signal.SIGTERM, signal.SIGHUP, signal.SIGINT, signal.SIGQUIT, signal.SIGUSR1, signal.SIGUSR2})
        t.plant("H-A-R2F1", signal.SIGQUIT in GUARDED_SIGNALS and signal.SIGUSR1 in GUARDED_SIGNALS and signal.SIGUSR2 in GUARDED_SIGNALS and not survivors)
    # a process that left the session (setsid) is found by the token it inherited, killed, and the report says what was found
    if not any([sdrlib.posix_only("/proc", name) for name in (  # memo 1.2: os.fork and setsid in the gate, alive() reads /proc
            "a process that left the session by setsid is killed on SIGTERM and the report says what it found", "plant held: H-A-R2F2")]):
        escape = os.path.join(tmp, "escape.pid")
        prog = ("import os,time\nif os.fork() == 0:\n os.setsid()\n open(%r,'w').write(str(os.getpid()))\n time.sleep(30)\n" % escape).replace('"', '\\"')
        proc = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--root", tmp, "--runs", "1", "--timeout-s", "100", "--allow-uncapped", "--gate",
                                 "\"%s\" -c \"%s\"; sleep 30" % (py, prog)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        for _ in range(100):
            if os.path.exists(escape) and open(escape, encoding="utf-8").read().strip():
                break
            threading.Event().wait(0.1)
        escapee = int(open(escape, encoding="utf-8").read().strip()) if os.path.exists(escape) and open(escape, encoding="utf-8").read().strip() else 0
        was_alive = escapee > 0 and alive(escapee)
        proc.send_signal(signal.SIGTERM)
        try:
            sout, _serr = proc.communicate(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
            sout = proc.communicate()[0]
        for _ in range(30):
            if not alive(escapee):
                break
            threading.Event().wait(0.1)
        gone = escapee > 0 and not alive(escapee)
        if escapee > 0 and not gone:
            os.kill(escapee, signal.SIGKILL)
        expect("a process that left the session by setsid is killed on SIGTERM and the report says what it found", was_alive and gone and b"were killed and none is left" in sout, "%s %s %s" % (was_alive, gone, sout))
        t.plant("H-A-R2F2", was_alive and gone)
    _selftest_f3(t, expect, py, tmp)
    expect("the report names survivors and never says none is left when one is",
           "still running (pid 41, 42)" in kill_sentence(15, 3, [41, 42]) and "none is left" not in kill_sentence(15, 3, [41, 42])
           and "none is left" in kill_sentence(15, 3, []) and "1 process(es) this run started were killed, but 2" in kill_sentence(15, 3, [41, 42]))
    # one-shot, deterministically: a second signal that arrives while the first is being handled does not run the handler again
    if not any([sdrlib.posix_only("SIGHUP", name) for name in (  # memo 1.2: the probe sends SIGTERM and SIGHUP to itself
            "a second and a third signal during the handling of the first do not run the handler again (it kills once, exits 143)", "plant held: H-A-R2F3b")]):
        probe = ("import importlib.util,os,signal,sys,time\n"
                 "spec = importlib.util.spec_from_file_location('bg', sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
                 "calls = []\n"
                 "def slow():\n"
                 "    calls.append(1); os.kill(os.getpid(), signal.SIGTERM); os.kill(os.getpid(), signal.SIGHUP); time.sleep(0.3); return 0, []\n"
                 "m.kill_descendants = slow\n"
                 "m.install_signal_guard(lambda text: None)\n"
                 "try:\n"
                 "    os.kill(os.getpid(), signal.SIGTERM); time.sleep(5)\n"
                 "except SystemExit as e:\n"
                 "    print('calls', len(calls), 'code', e.code)\n")
        pr = subprocess.run([sys.executable, "-c", probe, os.path.abspath(__file__)], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        expect("a second and a third signal during the handling of the first do not run the handler again (it kills once, exits 143)",
               b"calls 1 code 143" in pr.stdout, pr.stdout.decode("utf-8", "replace")[-300:])
        t.plant("H-A-R2F3b", b"calls 1 code 143" in pr.stdout)
    # six SIGTERMs in a row: only the first acts, the cleanup is not interrupted, every worktree and directory is gone
    if not any([sdrlib.posix_only("SIGTERM from another process", name) for name in (  # memo 1.2: SIGTERM sent to another process is TerminateProcess on Windows
            "six SIGTERMs in a row, five times over: exit 143 each time, no traceback, no worktree or directory left", "plant held: H-A-R2F3")]):
        rrepo = tempfile.mkdtemp(prefix="bench-gate-signal-repo-")
        MADE.append(rrepo)
        ltmp = tempfile.mkdtemp(prefix="bench-gate-signal-tmp-")
        MADE.append(ltmp)
        crashed, leftovers = [], []
        try:
            sdrlib.git(rrepo, "init", "-q")
            with open(os.path.join(rrepo, "hold.sh"), "w", encoding="utf-8", newline="\n") as f:
                f.write("touch \"$1\"\nsleep 20\n")
            sdrlib.git(rrepo, "add", "-A")
            sdrlib.git(rrepo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x")
            for k in range(5):
                mark = os.path.join(ltmp, "started-%d" % k)
                env = dict(os.environ, TMPDIR=ltmp)
                proc = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--root", rrepo, "--lanes", "2", "--timeout-s", "60", "--allow-uncapped", "--gate", "bash hold.sh %s" % mark],
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
                for _ in range(150):
                    if os.path.exists(mark):
                        break
                    threading.Event().wait(0.1)
                for _ in range(6):
                    try:
                        proc.send_signal(signal.SIGTERM)
                    except OSError:
                        break
                    threading.Event().wait(0.1)  # spread over the cleanup, which takes about half a second
                try:
                    sout, serr = proc.communicate(timeout=30)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    sout, serr = proc.communicate()
                if proc.returncode != 128 + signal.SIGTERM or b"Traceback" in serr or b"FileNotFoundError" in serr:
                    crashed.append((k, proc.returncode, serr[-200:]))
                left = [n for n in os.listdir(ltmp) if n.startswith("bench-gate-lanes-")]
                if left or sdrlib.git(rrepo, "worktree", "list").out.decode().count("\n") != 1:
                    leftovers.append((k, left))
                    sdrlib.git(rrepo, "worktree", "prune")
        finally:
            sdrlib.remove_tree(rrepo, NAME)
            sdrlib.remove_tree(ltmp, NAME)
        expect("six SIGTERMs in a row, five times over: exit 143 each time, no traceback, no worktree or directory left", not crashed and not leftovers, "%s %s" % (crashed, leftovers))
        t.plant("H-A-R2F3", not crashed and not leftovers)
    saved_cap = sdrlib.capped_argv
    sdrlib.capped_argv = lambda cap, argv: list(argv)  # a capped run with no timeout, on a host with or without an enforcer: the message, not the cap, is judged
    try:
        rc, out, err = run_main(["--root", tmp, "--gate", slow, "--runs", "1", "--cap", "4G"], inject=False)
    finally:
        sdrlib.capped_argv = saved_cap
    expect("a capped run without --timeout-s still says a hung gate hangs this measurement", rc == 0 and "no timeout: a hung gate hangs this measurement" in out + err, out + err)
    rc, out, err = run_main(["--root", tmp, "--gate", slow, "--runs", "1"])
    expect("an uncapped run (--allow-uncapped and --timeout-s) says UNCAPPED, once, and has the timeout", rc == 0 and "no timeout" not in out + err
           and (out + err).count("UNCAPPED: the gate runs with no memory cap on this machine") == 1, out + err)

    # the memory cap
    if sdrlib.find_enforcer():
        prog = "b = bytearray(300 * 2**20); b[::4096] = b'1' * (len(b) // 4096)"
        rc, out, err = run_main(["--root", tmp, "--gate", '"%s" -c "%s"' % (py, prog), "--runs", "1", "--cap", "64M", "--timeout-s", "30"])
        expect("--cap 64M with a gate allocating 300 MB is `killed`, not a failed gate", rc == 2 and "infrastructure: killed" in out, out + err)
    elif sdrlib.WINDOWS:  # addendum D.7: machine-dependent there (the Job Object's memory limit), never a `not executed`
        sdrlib.posix_only("memory cap enforcer", "--cap 64M with a gate allocating 300 MB is `killed`, not a failed gate")
    else:
        t.skip("--cap 64M with a gate allocating 300 MB is `killed`", "find_enforcer() is None on this machine")
    # the kernel's rule: a signal death (rc -15, 143, -9, 137...) is `killed`, capped or not; an exit code with no signal behind it is a failure.
    # H must never turn the kernel's `killed` into a failure or an ok, and must not read a kill as a red even from a library that read it plain.
    saved_rc = sdrlib.run_capped
    holder = {"rc": -15, "plain": False}

    def fake_run(cmd, cwd, env, cap, timeout_s, log_path):
        r = dict(saved_rc("true", cwd, env, None, timeout_s, log_path))
        rc = holder["rc"]
        r.update(rc=rc, timedOut=False, reading=(sdrlib.Reading(sdrlib.EXIT_OK, "ok") if holder["plain"] == "ok" else sdrlib.Reading(sdrlib.EXIT_REFUSED, "exit %s" % rc))
                 if holder["plain"] else sdrlib.read_rc(rc, "command"))
        return r
    sdrlib.run_capped = fake_run
    seen = {}
    try:
        for rc_, plain_ in ((-15, False), (143, False), (-9, False), (-15, True), (-15, "ok"), (1, False), (0, False)):
            holder.update(rc=rc_, plain=plain_)
            for cap_ in (None, "64M"):
                one = fake_run("x", tmp, dict(os.environ), cap_, 5, os.devnull)
                seen[(rc_, plain_, cap_)] = (classify([one], cap_), run_serial("x", tmp, 5, cap_)[2])
    finally:
        sdrlib.run_capped = saved_rc
    sig_ok = all(seen[(rc_, p_, c_)] == ("killed", "killed") for rc_, p_ in ((-15, False), (143, False), (-9, False), (-15, True), (-15, "ok")) for c_ in (None, "64M"))
    plain_ok = all(seen[(1, False, c_)] == ("failed", "failed") and seen[(0, False, c_)] == ("ok", "ok") for c_ in (None, "64M"))
    expect("a signal death (rc -15, 143, -9) is `killed` with a cap AND with none, even from a library that read it as a plain failure or as ok; a plain exit 1 is `failed` and 0 is `ok`",
           sig_ok and plain_ok, str(seen))
    t.plant("H-A-RF12", sig_ok and plain_ok)
    saved = sdrlib.find_enforcer
    sdrlib.find_enforcer = lambda: None
    try:
        rc, out, err = run_main(["--root", tmp, "--gate", slow, "--runs", "1", "--cap", "64M"])
    finally:
        sdrlib.find_enforcer = saved
    expect("--cap with no enforcer is exit 2 `cap-unenforceable`, never silently uncapped",
           rc == 2 and "cap-unenforceable" in out + err and " s   exit" not in out, out + err)
    rc, out, err = run_main(["--root", tmp, "--gate", slow, "--runs", "1", "--cap", "lots"])
    expect("--cap with a malformed size is exit 2 `cap-unenforceable`", rc == 2 and "cap-unenforceable" in out + err, out + err)

    ran = os.path.join(tmp, "cap-ran.log")
    refused = ["0", "0G", "0.0M", "4G\n", "\u0664G", " 4G", "4g", "4GB", ".5G"]
    results = []
    for badcap in refused:
        rc, out, err = run_main(["--root", tmp, "--gate", "echo x >> %s" % ran.replace("\\", "/"), "--runs", "1", "--cap", badcap])
        results.append(rc == 2 and "cap-unenforceable" in out + err and " s   exit" not in out and not os.path.exists(ran) and "Traceback" not in err)
    expect("--cap %s is exit 2, a usage error naming the cap, and the gate never ran" % ", ".join(repr(c) for c in refused), all(results), str(results))
    t.plant("H-A-RF6", all(results))
    rc, out, err = run_main(["--root", tmp, "--gate", slow, "--runs", "1", "--cap", "none", "--allow-uncapped", "--timeout-s", "60"], inject=False)
    expect("--cap none with --allow-uncapped and --timeout-s is the explicit uncapped run (UNCAPPED, exit 0)", rc == 0 and "UNCAPPED" in out, out + err)

    # --json: a copy of the confirmed fixture whose gate names the running interpreter (never a `python3` on PATH: native Windows may have none that starts)
    conf = os.path.join(tmp, "project-confirmed")
    shutil.copytree(os.path.join(fx, "project-confirmed"), conf)
    conf_json = os.path.join(conf, "docs", "process", "pipeline.json")
    with open(conf_json, encoding="utf-8") as f:
        conf_doc = json.load(f)
    conf_doc["gate"] = '"%s" -c "import time; time.sleep(0.2)"' % py
    with open(conf_json, "w", encoding="utf-8", newline="\n") as f:
        json.dump(conf_doc, f, indent=2)
        f.write("\n")
    for label, extra, want in (("a threshold below the serial time", ["--threshold-s", "0.01"], "order-first"),
                               ("a threshold above it", ["--threshold-s", "3600"], "ok"), ("no threshold", [], "no-threshold")):
        rc, out, err = run_main(["--root", conf, "--json", "--runs", "1"] + extra)
        try:
            doc = json.loads(out)
        except ValueError:
            doc = {}
        expect("--json: %s gives verdict %s" % (label, want), rc == 0 and doc.get("verdict") == want and '"verdict": "%s"' % want in out, out + err)
    rc, out, err = run_main(["--root", conf, "--json", "--runs", "1", "--threshold-s", "0.01"])
    try:
        doc = json.loads(out)
        one = isinstance(doc, dict) and set(doc) == {"gate", "runs", "serialMedianS", "cpus", "noisyRuns", "verdict", "reason"} and out.strip().startswith("{") \
            and out.strip().endswith("}")
    except ValueError:
        one = False
    expect("--json: stdout parses as ONE JSON object with the seven keys, the last stderr line starts `bench-gate: `",
           one and err.strip().splitlines()[-1].startswith("bench-gate: "), out + err)
    t.plant("H-PD-39", one and "UNCAPPED" not in out and "gate:" not in out.replace('"gate":', ""))
    rc, out, err = run_main(["--root", tmp, "--gate", bad, "--json", "--runs", "1"])
    expect("--json on a failed gate: exit 1, verdict unmeasured", rc == 1 and json.loads(out)["verdict"] == "unmeasured", out)
    log = os.path.join(tmp, "warm.log")
    rc, out, err = run_main(["--root", tmp, "--gate", "echo x >> %s" % log.replace("\\", "/"), "--runs", "1", "--warmup", "2"])
    expect("--warmup 2 runs the gate twice more, untimed, and the report does not warn of a cold start",
           rc == 0 and open(log, encoding="utf-8").read().count("x") == 3 and "cold start" not in out, out)
    expect("without --warmup the report says run 1 may include a cold start", "run 1 may include a cold start" in
           run_main(["--root", tmp, "--gate", slow, "--runs", "1"])[1])

    log = os.path.join(tmp, "kill.log")
    rc, out, err = run_main(["--root", tmp, "--gate", "echo x >> %s; kill -9 $$" % log.replace("\\", "/"), "--runs", "3"])
    expect("a killed run ends the measurement: the gate ran once, not three times", rc == 2 and open(log, encoding="utf-8").read().count("x") == 1, out)
    mixed = [{"kind": "serial", "seconds": 1.0, "codes": [0], "load": [0.1, 0.1], "class": "ok"},
             {"kind": "parallel", "seconds": 0.5, "codes": [3, 0], "load": [0.1, 0.1], "class": "failed"}]
    expect("verdict: one failed run among good ones makes it unmeasured, with a reason", verdict(mixed, 0.1)[0] == "unmeasured"
           and "failed" in verdict(mixed, 0.1)[1] and verdict(mixed[:1], 0.1)[0] == "order-first")
    _selftest_noise(expect, t, tmp, slow, cpus)

    for lanes in ("-1", str(MAX_LANES + 1), "1000"):
        rc, out, err = run_main(["--root", tmp, "--gate", slow, "--lanes", lanes])
        expect("--lanes %s is exit 2 (the limit is %d), nothing runs and nothing is checked out" % (lanes, MAX_LANES),
               rc == 2 and "Traceback" not in err and " s   exit" not in out and "--lanes must be from 0 to %d" % MAX_LANES in out + err, out + err)
    t.plant("H-A-RF9", rc == 2)
    # under --json stdout is ONE JSON object on every error path too
    bad_json = []
    for label, argv in (("a usage error", ["--root", tmp, "--gate", slow, "--timeout-s", "-1"]), ("a missing root", ["--gate", slow]),
                        ("a refused cap", ["--root", tmp, "--gate", slow, "--cap", "0"]), ("an unknown flag", ["--root", tmp, "--no-such-flag"]),
                        ("--json with --lanes", ["--root", tmp, "--gate", slow, "--lanes", "2"]), ("no gate command", ["--root", tmp])):
        rc, out, err = run_main(argv + ["--json"])
        try:
            doc = json.loads(out)
            good = (rc == 2 and isinstance(doc, dict) and set(doc) == {"gate", "runs", "serialMedianS", "cpus", "noisyRuns", "verdict", "reason"} and doc["verdict"] == "unmeasured"
                    and bool(doc["reason"]) and out.strip().startswith("{") and out.strip().endswith("}"))
        except ValueError:
            good = False
        bad_json.append(label if not good else None)
        expect("--json on %s: stdout is ONE JSON object with verdict unmeasured and a reason, exit 2" % label, good, repr(out) + err)
    t.plant("H-A-RF11", not any(bad_json))
    # limits that are not numbers are usage errors
    for flag, val in (("--timeout-s", "-1"), ("--timeout-s", "nan"), ("--timeout-s", "0"), ("--threshold-s", "-5"), ("--threshold-s", "nan"),
                      ("--warmup", "-1"), ("--runs", "0")):
        rc, out, err = run_main(["--root", tmp, "--gate", slow, flag, val])
        expect("%s %s is exit 2, nothing runs" % (flag, val), rc == 2 and " s   exit" not in out, out + err)
    expect("pressure() reads `some avg10` from a pressure file and is None for a missing or garbage one",
           pressure(os.path.join(fx, "proc-ok", "pressure", "cpu")) == 0.10 and pressure(os.path.join(tmp, "absent")) is None
           and pressure(os.path.join(fx, "proc-meminfo-garbage", "meminfo")) is None)
    expect("every run row carries the pressure reading", all("pressure" in r for r in bench(slow, tmp, 1)[1]))
    _selftest_refusal(expect, t, tmp, slow, fx)
    sdrlib.remove_tree(tmp, NAME)


def _selftest_refusal(expect, t, tmp, slow, fx):
    """H-F8: a gate is never measured with no memory cap and no timeout, and a confirmed hardware key gives the cap."""
    ran = os.path.join(tmp, "refusal-ran.log")
    marker = '"%s" -c "open(%r, \'a\').write(\'x\')"' % (sys.executable.replace("\\", "/"), ran.replace("\\", "/"))  # memo R4.5: Git's sh strips backslashes

    def attempt(extra, **kw):
        if os.path.exists(ran):
            os.remove(ran)
        res = run_main(["--root", tmp, "--gate", marker, "--runs", "1"] + extra, inject=False, **kw)
        return res + (os.path.exists(ran),)
    saved_cap = sdrlib.capped_argv
    sdrlib.capped_argv = lambda cap, argv: list(argv)  # no enforcer is needed to judge what is refused and what is let through
    try:
        rc, out, err, did = attempt([])
        expect("no --cap and no --timeout-s is exit 2 naming --timeout-s, --cap and --allow-uncapped, and the gate never ran",
               rc == 2 and all(f in out + err for f in ("--timeout-s", "--cap", "--allow-uncapped", "100 GB")) and not did and " s   exit" not in out, "%s %s%s" % (rc, out, err))
        t.plant("H-F8-uncapped", rc == 2 and not did)
        rc, out, err, did = attempt(["--timeout-s", "30"])
        expect("a timeout with no cap is exit 2 (the memory is what ran away), naming --cap and --allow-uncapped, and the gate never ran",
               rc == 2 and "--cap" in out + err and "--allow-uncapped" in out + err and not did, "%s %s%s" % (rc, out, err))
        rc, out, err, did = attempt(["--allow-uncapped"])
        expect("--allow-uncapped without --timeout-s is exit 2 naming --timeout-s, and the gate never ran", rc == 2 and "--timeout-s" in out + err and not did, "%s %s%s" % (rc, out, err))
        t.plant("H-F8-uncapped-timeout", rc == 2 and not did)
        rc, out, err, did = attempt(["--cap", "none", "--timeout-s", "30"])
        expect("--cap none is the same uncapped run: refused without --allow-uncapped", rc == 2 and "--allow-uncapped" in out + err and not did, "%s %s%s" % (rc, out, err))
        rc, out, err, did = attempt(["--allow-uncapped", "--timeout-s", "30"])
        expect("--allow-uncapped with --timeout-s runs, says UNCAPPED, and the gate ran", rc == 0 and "UNCAPPED" in out and did, "%s %s%s" % (rc, out, err))
        rc, out, err, did = attempt(["--cap", "4G", "--timeout-s", "30"])
        expect("a cap and a timeout run, and nothing says UNCAPPED", rc == 0 and did and "UNCAPPED" not in out + err, "%s %s%s" % (rc, out, err))
        t.plant("H-F8-capped-runs", rc == 0 and did)
        rc, out, err, did = attempt(["--cap", "4G", "--allow-uncapped", "--timeout-s", "30"])
        expect("--cap with --allow-uncapped contradict: exit 2, the gate never ran", rc == 2 and "contradict" in out + err and not did, "%s %s%s" % (rc, out, err))
        rc, out, err, did = attempt(["--json"])
        try:
            doc = json.loads(out)
        except ValueError:
            doc = {}
        expect("--json on the refusal: exit 2, ONE object with verdict unmeasured and the refusal as its reason", rc == 2 and doc.get("verdict") == "unmeasured"
               and "--allow-uncapped" in str(doc.get("reason")) and not did, "%s %s%s" % (rc, out, err))
        rc, out, err, did = attempt(["--lanes", "2"])
        expect("--lanes is refused the same way (no cap, no timeout)", rc == 2 and "--timeout-s" in out + err and not did, "%s %s%s" % (rc, out, err))

        # the project's confirmed hardware key gives the cap: read by sdrlib.hardware, from the main branch's committed pipeline.json
        def project(name, hardware):
            repo = os.path.join(tmp, name)
            os.makedirs(os.path.join(repo, "docs", "process"))
            sdrlib.git(repo, "init", "-q", "-b", "main")
            cfg = {"confirmed": True, "gate": "true"}
            if hardware is not None:
                cfg["hardware"] = hardware
            with open(os.path.join(repo, CONFIG), "w", encoding="utf-8", newline="\n") as f:
                json.dump(cfg, f)
            sdrlib.git(repo, "add", "-A")
            sdrlib.git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x")
            return repo
        caps = {"gate": "4G", "barrier": "none", "mutant": "none", "setup": "none"}
        confirmed = project("hw-confirmed", {"status": "confirmed", "memCap": caps})
        rc, out, err = run_main(["--root", confirmed, "--gate", "true", "--runs", "1", "--timeout-s", "30"], inject=False)
        expect("a confirmed hardware key gives its memCap.gate as the cap: the run starts capped, says where the cap came from, and does not say UNCAPPED",
               rc == 0 and "cap: 4G, from hardware.memCap.gate" in out and "UNCAPPED" not in out, "%s %s%s" % (rc, out, err))
        t.plant("H-F8-hw-default", rc == 0 and "cap: 4G, from hardware.memCap.gate" in out)
        rc, out, err = run_main(["--root", confirmed, "--gate", "true", "--runs", "1"], inject=False)
        expect("...with no timeout too: the cap alone lets it run, and it says a hung gate hangs", rc == 0 and "no timeout" in out, "%s %s%s" % (rc, out, err))
        rc, out, err = run_main(["--root", confirmed, "--gate", "true", "--runs", "1", "--cap", "8G", "--timeout-s", "30"], inject=False)
        expect("--cap overrides the project's cap: no `from hardware` line", rc == 0 and "from hardware" not in out, "%s %s%s" % (rc, out, err))
        rc, out, err = run_main(["--root", confirmed, "--gate", "true", "--runs", "1", "--allow-uncapped", "--timeout-s", "30"], inject=False)
        expect("--allow-uncapped is the owner's word for this run: uncapped, whatever the key holds", rc == 0 and "UNCAPPED" in out and "from hardware" not in out, "%s %s%s" % (rc, out, err))
        rc, out, err = run_main(["--root", confirmed, "--gate", "true", "--runs", "1", "--cap", "none", "--timeout-s", "30"], inject=False)
        expect("--cap none is not overridden by the key: refused without --allow-uncapped", rc == 2 and "--allow-uncapped" in out + err, "%s %s%s" % (rc, out, err))
        for label, hw, word in (("a proposed key", {"status": "proposed", "memCap": caps}, "proposed"), ("a declined key", {"status": "declined"}, "declined"),
                                ("no hardware key", None, "not set"), ("a confirmed key whose memCap.gate is none", {"status": "confirmed", "memCap": dict(caps, gate="none")}, "memCap.gate `none`"),
                                ("a confirmed key whose memCap.gate is not a size", {"status": "confirmed", "memCap": dict(caps, gate="lots")}, "unusable")):
            repo = project("hw-" + label.replace(" ", "-"), hw)
            rc, out, err = run_main(["--root", repo, "--gate", "true", "--runs", "1", "--timeout-s", "30"], inject=False)
            expect("%s gives no cap: exit 2, the refusal says why (%s)" % (label, word), rc == 2 and word in out + err and "--cap" in out + err and "UNCAPPED" not in out,
                   "%s %s%s" % (rc, out, err))
            if label == "a proposed key":
                t.plant("H-F8-hw-proposed", rc == 2)
        rc, out, err = run_main(["--root", tmp, "--gate", "true", "--runs", "1", "--timeout-s", "30"], inject=False)
        expect("a root that is no repository gives no cap and says the key was not read", rc == 2 and "was not read" in out + err, "%s %s%s" % (rc, out, err))
    finally:
        sdrlib.capped_argv = saved_cap


NUMBER = re.compile(r"-?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,4})?")  # fullmatch only; ASCII: float() also takes `1_0` (10), spaces, non-ASCII digits
WHOLE = re.compile(r"-?[0-9]{1,9}")  # int() also takes `1_0`, spaces and non-ASCII digits


def whole(text):
    """argparse `type=` for a whole number: ASCII digits and an optional minus sign, nothing else."""
    if WHOLE.fullmatch(text) is None:
        raise argparse.ArgumentTypeError("%r is not a whole number written with digits only" % (text,))
    return int(text)


def finite_positive(v, name, zero_ok=False):
    if not isinstance(v, str) or NUMBER.fullmatch(v) is None:
        raise sdrlib.Cannot("%s must be a finite number above %s, written with digits only (no `_`, no spaces, no nan or inf), not %r" % (name, "or equal to 0" if zero_ok else "0", v))
    try:
        x = float(v)
    except ValueError:
        raise sdrlib.Cannot("%s must be a number, not %r" % (name, v))
    if not math.isfinite(x) or x < 0 or (x == 0 and not zero_ok):
        raise sdrlib.Cannot("%s must be a finite number above %s, not %r" % (name, "or equal to 0" if zero_ok else "0", v))
    return x


def say(text, as_json):
    """The summary line: the last line of stdout, or of stderr under --json."""
    if as_json:
        with contextlib.redirect_stdout(sys.stderr):
            sdrlib.summary(NAME, text)
    else:
        sdrlib.summary(NAME, text)


def hardware_gate_cap(root):
    """-> (cap or None, why not). The `hardware.memCap.gate` of the project when its hardware key is `confirmed` and that cap is a size: read by sdrlib.hardware, the
    reader the pipeline uses (the main branch's committed pipeline.json, never the working tree), not a second parser. A root that is no repository, a key that does not
    read, a status other than `confirmed` (`proposed` is not the owner's number, `declined` means no cap was chosen) or a `none` is no default, and says why."""
    try:
        hw = sdrlib.hardware(root)
    except sdrlib.SdrExit as e:
        return None, "the project's hardware key was not read (%s)" % e
    if hw["status"] != "confirmed":
        return None, "the project's hardware key is %s, so it gives no cap" % ("not set" if hw["status"] is None else "`%s`, not `confirmed`" % hw["status"])
    gate = hw["memCap"]["gate"]
    if gate == "none":
        return None, "the project's confirmed hardware key has memCap.gate `none`"
    bad = cap_syntax_problem(gate)
    if bad:
        return None, "the project's hardware.memCap.gate is unusable: %s" % bad
    return gate, None


def uncapped_refusal(cap, allow_uncapped, timeout_s, hw_note=None):
    """None when the run may start, else the sentence of the refusal (exit 2): a run with no memory cap needs `--allow-uncapped` AND `--timeout-s`, and a cap
    and `--allow-uncapped` together contradict. `cap` is the resolved cap (a size or None); `hw_note` says why the project's hardware key gave none."""
    if cap is not None:
        if allow_uncapped:
            return "--allow-uncapped and --cap %s contradict each other: choose a capped run or an uncapped one (nothing was run)" % cap
        return None
    why = (" (%s)" % hw_note) if hw_note else ""
    if not allow_uncapped:
        return ("refused: no memory cap%s%s: give --timeout-s <seconds> and --cap <size> (for example --timeout-s 600 --cap 8G); an uncapped gate once reached "
                "100 GB of memory and crashed WSL twice. To measure with no cap on purpose, pass --allow-uncapped together with --timeout-s (nothing was run)"
                % (why, " and no --timeout-s" if timeout_s is None else ""))
    if timeout_s is None:
        return "refused: --allow-uncapped needs --timeout-s <seconds>: with no cap and no timeout a hung or runaway gate has nothing to stop it (nothing was run)"
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", help="the project root")
    ap.add_argument("--gate", help="the gate command (default: docs/process/pipeline.json's)")
    ap.add_argument("--runs", type=whole, default=2, help="alternating rounds (default 2)")
    ap.add_argument("--lanes", type=whole, default=0, help="run the gate N times at once in N worktrees of HEAD")
    ap.add_argument("--timeout-s", help="stop any single run after S seconds (no default)")
    ap.add_argument("--cap", help="run every command under this memory limit, for example 8G; refused when it cannot be enforced (default: the confirmed "
                                  "hardware.memCap.gate of the project; `none` is an uncapped run and needs --allow-uncapped and --timeout-s)")
    ap.add_argument("--allow-uncapped", action="store_true", help="measure with NO memory cap, on purpose; needs --timeout-s")
    ap.add_argument("--threshold-s", help="the serial time above which --json says order-first (no default)")
    ap.add_argument("--warmup", type=whole, default=0, help="untimed warm-up runs of the whole gate before the first (default 0)")
    ap.add_argument("--json", action="store_true", help="one JSON object on stdout; the text and the summary line go to stderr")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    MODE["json"] = bool(a.json)
    if a.selftest:
        with sdrlib.git_isolation():  # the selftest's repositories are its own, whatever the caller's GIT_* and TMPDIR are
            return selftest()
    if a.json and a.lanes:
        raise sdrlib.Cannot("--json is for the timing report, not for --lanes")
    if not a.root or not os.path.isdir(a.root):
        raise sdrlib.Cannot("give --root <project-root>")
    if a.lanes < 0 or a.lanes > MAX_LANES:
        raise sdrlib.Cannot("--lanes must be from 0 to %d, not %d: every lane is a full checkout and set-up" % (MAX_LANES, a.lanes))
    if a.runs < 1 or a.warmup < 0:
        raise sdrlib.Cannot("--runs must be at least 1 and --warmup 0 or more")
    timeout_s = finite_positive(a.timeout_s, "--timeout-s") if a.timeout_s is not None else None
    threshold = finite_positive(a.threshold_s, "--threshold-s", zero_ok=True) if a.threshold_s is not None else None
    cmd = a.gate
    if not cmd:
        path = os.path.join(a.root, CONFIG)
        if not os.path.isfile(path):
            raise sdrlib.Cannot("no --gate and no %s" % CONFIG)
        try:
            with open(path, encoding="utf-8") as f:
                cmd = json.load(f).get("gate") or ""
        except (OSError, ValueError, AttributeError) as e:
            raise sdrlib.Cannot("cannot read %s: %s" % (path, e))
    if not cmd:
        raise sdrlib.Cannot("the gate command is empty")
    cap = None if a.cap in (None, "none") else a.cap
    root = os.path.abspath(a.root)
    cap_from = "--cap"
    hw_note = None
    if a.cap is None and not a.allow_uncapped:
        cap, hw_note = hardware_gate_cap(root)
        cap_from = "hardware.memCap.gate"
    refusal = uncapped_refusal(cap, a.allow_uncapped, timeout_s, hw_note)
    if refusal:
        raise sdrlib.Cannot(refusal)
    stream = sys.stderr if a.json else sys.stdout
    with contextlib.redirect_stdout(stream):
        if cap is not None:
            bad = cap_syntax_problem(cap)
            if bad:
                raise sdrlib.Cannot("cap-unenforceable: --cap %s (a usage error: nothing was run)" % bad)
            try:
                sdrlib.capped_argv(cap, ["true"])
            except (ValueError, RuntimeError) as e:
                raise sdrlib.Cannot("cap-unenforceable: %s" % e)
            if cap_from != "--cap":
                print("cap: %s, from %s of the project's confirmed hardware key (--cap overrides it)" % (cap, cap_from))
        else:
            print("UNCAPPED: the gate runs with no memory cap on this machine")
        if timeout_s is None:
            print("no timeout: a hung gate hangs this measurement")
        print("gate: %s\n" % cmd)
        if a.lanes and a.lanes > 1:
            setup = ""
            path = os.path.join(root, CONFIG)
            if os.path.isfile(path):
                with open(path, encoding="utf-8") as f:
                    setup = json.load(f).get("setup") or ""
            try:
                res = bench_lanes_full(root, cmd, a.lanes, setup, timeout_s, cap)
            except RuntimeError as e:
                print(str(e), file=sys.stderr)
                say("lanes could not be measured", False)
                return sdrlib.EXIT_CANNOT
            if res[5] in INFRA:
                print("infrastructure: %s: a run was %s, so nothing about lanes can be concluded and this is not a failed gate."
                      % (res[5], "stopped by the timeout" if res[5] == "timeout" else "killed (signal 9 / exit 137)"))
                say("infrastructure: %s" % res[5], False)
                return sdrlib.EXIT_CANNOT
            rc = report_lanes(a.lanes, *res[:5])
            say("lanes %s" % ("ok" if rc == 0 else "refused"), False)
            return rc
        parts, rows = bench(cmd, root, a.runs, timeout_s, cap, a.warmup)
        rc = report(parts, rows, usable_cpus(), a.warmup)
    v, _why, _med = verdict(rows, threshold, usable_cpus())
    if a.json:
        print(json.dumps(json_report(cmd, rows, usable_cpus(), threshold), indent=2))
    say(v, a.json)
    return rc


def error_doc(reason):
    """The one JSON object an error path prints under --json: the same seven keys as a report, verdict `unmeasured`, the reason in words."""
    return {"gate": None, "runs": [], "serialMedianS": None, "cpus": usable_cpus(), "noisyRuns": 0, "verdict": "unmeasured", "reason": reason}


def guarded(argv):
    """sdrlib.guard around main. Under --json stdout carries ONE JSON object and nothing else on EVERY path: an error path (a usage error, a
    refused cap, a signal) prints the guard's summary line on stderr and an object with verdict `unmeasured` and the reason on stdout."""
    if "--json" not in argv or "--selftest" in argv:
        return sdrlib.guard(NAME, main, argv)
    cap = io.StringIO()
    rc = sdrlib.EXIT_CANNOT
    with contextlib.redirect_stdout(cap):
        try:
            rc = sdrlib.guard(NAME, main, argv)
        except SystemExit as e:  # argparse's own refusal, or the signal guard
            rc = e.code if isinstance(e.code, int) else sdrlib.EXIT_CANNOT
    text = cap.getvalue()
    try:
        is_object = isinstance(json.loads(text), dict)
    except ValueError:
        is_object = False
    if is_object:
        sys.stdout.write(text)
        return rc
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    sys.stderr.write("".join(ln + "\n" for ln in lines))
    reason = re.sub(r"^%s: " % NAME, "", lines[-1]) if lines else "exit %d" % rc
    sys.stdout.write(json.dumps(error_doc(reason), indent=2) + "\n")
    return rc


def cli():
    install_signal_guard(lambda text: say(text, MODE["json"]))
    return guarded(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(cli())
