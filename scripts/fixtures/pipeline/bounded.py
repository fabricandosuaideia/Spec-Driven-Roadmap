# Layer: maintainer
"""Bounded subprocess runs that leave no descendant behind.

`subprocess.run(..., timeout=T)` kills only the DIRECT child when T passes. A planted installer that blocks on a pipe
(`diff -u` on a FIFO) runs under bash, which runs diff: killing bash left diff, and the shell around it, alive for hours
(0 CPU, blocked orphans: ten were found by hand in one day). Here every run starts in its OWN session (so its process
group is its own) and the whole group is killed on the bound, on any error, and after a normal exit too (a straggler
that outlived its parent is a leak as well). `sweep()` kills every group still registered; the suites call it in a
`finally`.

    run_group(argv, timeout=..., **subprocess.run keywords)   -> CompletedProcess, or TimeoutExpired after the kill
    popen_group(argv, **Popen keywords)                       -> Popen in its own session, registered for sweep()
    kill_group(proc)                                          -> SIGKILL to the proc's group, never an error
    sweep()                                                   -> kill_group on every registered proc still running
    selftest()                                                -> a grandchild blocked on a FIFO does not survive the bound

Run `python3 -B scripts/fixtures/pipeline/bounded.py --selftest`.
"""

import os
import signal
import subprocess
import sys
import tempfile
import time

LIVE = set()
WAIT_S = 30


def kill_group(proc):
    """SIGKILL to the whole process group of a child that was started with start_new_session (its pid is its pgid)."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def popen_group(argv, **kw):
    kw["start_new_session"] = True
    proc = subprocess.Popen(argv, **kw)
    LIVE.add(proc)
    return proc


def sweep():
    """Kill every group still registered and forget it. Returns how many were still running."""
    n = 0
    for proc in list(LIVE):
        if proc.poll() is None:
            n += 1
        kill_group(proc)
        try:
            proc.wait(timeout=WAIT_S)
        except subprocess.TimeoutExpired:
            pass
        LIVE.discard(proc)
    return n


def run_group(argv, timeout=None, check=False, capture_output=False, input=None, **kw):
    if capture_output:
        kw["stdout"], kw["stderr"] = subprocess.PIPE, subprocess.PIPE
    if input is not None:
        kw["stdin"] = subprocess.PIPE
    proc = popen_group(argv, **kw)
    try:
        try:
            out, err = proc.communicate(input, timeout=timeout)
        except subprocess.TimeoutExpired:
            kill_group(proc)
            try:
                out, err = proc.communicate(timeout=WAIT_S)
            except subprocess.TimeoutExpired:
                out = err = None
            raise subprocess.TimeoutExpired(argv, timeout, output=out, stderr=err)
        except BaseException:
            kill_group(proc)
            proc.wait()
            raise
        kill_group(proc)  # after a normal exit: whatever outlived the child
    finally:
        LIVE.discard(proc)
    if check and proc.returncode:
        raise subprocess.CalledProcessError(proc.returncode, argv, output=out, stderr=err)
    return subprocess.CompletedProcess(argv, proc.returncode, out, err)


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:  # a zombie is dead for this purpose
        with open("/proc/%d/stat" % pid, encoding="utf-8") as fh:
            return fh.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return True


def descendant_case(run=run_group):
    """(ok, detail): a bound run whose child spawns a grandchild that blocks on a FIFO hits the bound, and no pid of the tree survives."""
    tmp = tempfile.mkdtemp(prefix="bounded-selftest-")
    ids = []
    try:
        fifo, pids = os.path.join(tmp, "f"), os.path.join(tmp, "pids")
        os.mkfifo(fifo)
        script = 'sh -c \'echo $$ >> "$1"; exec cat "$2"\' x "%s" "%s" & echo $! >> "%s"; echo $$ >> "%s"; wait' % (pids, fifo, pids, pids)
        t0 = time.time()
        try:
            run(["sh", "-c", script], timeout=2, stdin=subprocess.DEVNULL, capture_output=True)
            return False, "no timeout"
        except subprocess.TimeoutExpired:
            pass
        waited = time.time() - t0
        time.sleep(0.3)
        ids = [int(x) for x in open(pids, encoding="utf-8").read().split()]
        left = [p for p in ids if alive(p)]
        return (len(ids) >= 2 and not left and waited < 20), "pids %s alive %s after %.1fs" % (ids, left, waited)
    finally:
        for pid in ids:  # only pids this case started (read from its own file): a planted run leaves them blocked
            if alive(pid):
                os.kill(pid, signal.SIGKILL)
        for name in ("f", "pids"):
            try:
                os.remove(os.path.join(tmp, name))
            except OSError:
                pass
        try:
            os.rmdir(tmp)
        except OSError:
            pass


def direct_child_only(argv, timeout=None, **kw):
    """The shape this module replaces (subprocess.run's own timeout): used by the selftest as its planted defect."""
    kw.setdefault("start_new_session", True)
    return subprocess.run(argv, timeout=timeout, **kw)


def selftest():
    bad = 0
    ok, why = descendant_case()
    print(("  ok   " if ok else "  FAIL ") + "a grandchild blocked on a FIFO does not survive the bound: " + why)
    bad += not ok
    planted_ok, planted_why = descendant_case(direct_child_only)
    # plant: killing only the direct child leaves the grandchild; the case must see it (and the plant cleans up after itself)
    print(("  ok   " if not planted_ok else "  FAIL ") + "the plant (direct child killed only) is seen by the case: " + planted_why)
    bad += planted_ok
    try:
        ids = []
        r = run_group(["sh", "-c", "sleep 300 >/dev/null 2>&1 & echo $!"], timeout=20, capture_output=True, text=True)
        ids = [int(r.stdout.strip())]
        time.sleep(0.3)
        left = [p for p in ids if alive(p)]
        print(("  ok   " if not left else "  FAIL ") + "a straggler that outlived its parent after a normal exit is killed: alive %s" % left)
        bad += bool(left)
    finally:
        sweep()
    proc = popen_group(["sleep", "300"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    n = sweep()
    time.sleep(0.2)
    ok = n == 1 and proc.poll() is not None and not LIVE
    print(("  ok   " if ok else "  FAIL ") + "sweep() kills a registered group that is still running and forgets it: swept %d, poll %s" % (n, proc.poll()))
    bad += not ok
    if proc.poll() is None:
        proc.kill()  # exactly the child this case started
        proc.wait()
    print("%d failed" % bad)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(selftest() if sys.argv[1:] == ["--selftest"] else 2)
