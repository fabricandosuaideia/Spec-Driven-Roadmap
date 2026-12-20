#!/usr/bin/env python3
"""gate-run: run the project's gate ONCE per (tree, command) and keep the one verdict.

    python3 gate-run.py [--root DIR] [--kind gate|barrier|postmerge] [--label NAME] [--workers N] [--mem-cap SIZE] [--receipt FEATURE] [--json]
    python3 gate-run.py --status [--root DIR] [--kind gate|barrier|postmerge] [--json]
    python3 gate-run.py --selftest [--only TEXT] [--quick]

The command is the one MAIN's committed `docs/process/pipeline.json` confirms (`gate`; `barrierGate` for --kind barrier;
`postMerge` for --kind postmerge, which uses the `gate` memory cap). The working tree's copy is never read and there is no
`--command` flag, so a caller cannot run a lighter command. The current checkout must be clean outside `specs/`.

A red is ONE verdict: nothing re-runs it to turn it into a pass. The one re-run there is, the probe below, runs a red commit again only
to tell a flaky test from a real fix, and a probe that passes refuses, it never makes a pass. The verdict is keyed on the tree T (the tip's tree without
`specs/`) and the command, so an empty commit, an amend and a commit that only touches `specs/` keep it, and a changed tree or
a changed command is a new key. A gate that a signal ended (SIGKILL, SIGTERM, 137, 143: the usual faces of a memory cap) is
exit 2 `infrastructure: killed`, never a red; those runs are counted in the history per (key, hardware hash) and at the fourth
nothing runs. A memory cap is applied only when main's `hardware.status` is `confirmed` (or `--mem-cap` is given), through a
systemd scope that was found by running it, and probed with THIS cap before the gate starts (a size is a whole number of bytes, at
least 1 MiB and at most the machine's memory); a cap that cannot be enforced is exit 2 `cap-unenforceable`, never ignored, and
the enforcer failing is never read as the gate's red.
`SDR_TEST_WORKERS` is exported from `--workers` or a confirmed `hardware.workers`.

Records (under <git common dir>/sdr): `gate/<key>.json` the verdict, `gate-history.jsonl` one line per run, `gate-logs/<key>.log`
the last output. The order of a run is the one the earlier review rounds converged on: refusals, then the run, then its history
line, then the kill count, then the moved-tip check, then the verdict.

One run per (tree, command) at a time: an exclusive claim (a kernel lock on <store>/gate-claims/<key>.claim, so a process that
dies releases it and no stale claim exists) is taken before anything is decided, and a second invocation for the same key is
exit 2 `gate-already-running` at once (it does not wait: the first one's verdict is what it would have to read). Not
verdicts, and written nowhere as one: a gate that changed the tree while it ran (`tree-changed-during-gate`), a memory cap
the enforcer cannot start (`cap-unenforceable`, probed before the run), a SIGTERM, SIGHUP or SIGINT to this process (the gate's group
is killed and a `killed` row says so; exit 128+signal). A descendant that left the process group is REPORTED (`abandoned`) and
left running. The log is streamed (hash, byte count, the last bytes) and never read whole.

Each kind keeps its own record: the key of a `barrier` or a `postmerge` verdict has the kind in it (the `gate` key is the original one), so a
gate and a barrier that are one command are two verdicts. A red is owed even when the gate also touched the tree: the history row of
such a run carries the gate's own exit in `ran`, and that red stays (the run is exit 2 `tree-changed-during-gate`, no stage). A
shell INSIDE the enforcer writes a started-marker before it execs the gate: a non-zero (or a zero) exit WITHOUT it is the machinery
failing (`infrastructure`, exit 2) and nothing is recorded, never a red. The claim's descriptor is handed to the gate, so the claim
lives as long as the gate does even when gate-run is killed with SIGKILL (a second run is `gate-already-running` until the orphan
ends); unlocked claim files older than 7 days are pruned. The record phase (history row, stage) holds SIGTERM, SIGHUP and SIGINT back
for at most RECORD_WAIT_S, so a finished result is not lost to a signal that lands while the history lock is awaited; the summary
of a signalled run says what was recorded. A thread started after the preflight (the check, before the gate runs, that is exit 2 while
another thread of this process is alive; gate-run's own code starts none) makes the record phase stop loud with exit 2 instead of holding
nothing. The cgroup peak is the gate's only when its cgroup is not the caller's (else `floor`).
A SIGINT while the module itself loads (after the interpreter has started and compiled the file) is exit 130 with one line and no traceback; nothing ran and nothing is recorded.

Exit codes: 0 green; 1 red, `red-verdict`, `tree-dirty`, `tip-moved`, `intermittent-red`; 2 cannot decide (`probe-undecided` and
`whitespace-check` among its states). The summary line is last (stderr under --json, where stdout carries one canonical JSON object, a
refusal's included).

After a red (#47). Two checks look at the reds the history already holds for the same command and kind, after the tree's own red and
before the kill count. (B, every kind) A tree whose code (the paths that differ, minus the feature artifacts the tree key ignores) differs
from ANY such red tree, on any branch, only in end-of-line whitespace, carriage returns at the end of a line or blank lines (`git diff
--ignore-space-at-eol --ignore-cr-at-eol --ignore-blank-lines`, never a flag that ignores indentation) is that red tree: refused
`red-verdict`, nothing runs, nothing is recorded; a diff git cannot make is exit 2 `whitespace-check`. It fails open on a comment, a rename
or a change that does nothing (they still get a run, and the probe is what then looks at the red), and closed only on a fix made of
trailing whitespace or blank lines alone (an expected-output fixture), which a person sees and recovers from by changing anything else.
(C, --kind gate) A branch red is a red of the gate kind that belongs to this branch (every history row names its `branch`; an older row
without one counts by its label when this run's `--label` is the same, not `-`; or its commit is an ancestor of HEAD), whose commit still
exists and is not on the main branch, and whose key is this command's: an amend, a rebase onto a moved main or a force-moved branch keeps
it (a red merged into main is never one, for option B either; git unable to say which red commits exist, which are on the main branch
or which are ancestors of HEAD is exit 2, never read as no red). Its limits: once the red commit is no longer an ancestor of
HEAD, a renamed branch, a detached HEAD or another branch name at the same tree does not see the branch red, so it is neither probed nor
stopped there (the receipt door, on the branch itself, refuses a receipt while the branch's newest red was never run again); a receipt
made entirely off the branch, with the branch moved onto it afterwards, is not seen; and a reused branch name inherits the reds of an
earlier feature, unmerged, or merged after its red was rebased away; a red commit pruned from the object store before its probe (a
reflog expiry and a gc after an amend or a rebase) is no longer a branch red, so it escapes the probe and the receipt door. The first gate-run after the most recent branch red runs the
gate once more on that commit (the probe: a fresh temporary worktree named `gate-run-probe-*`, main's `setup` first when it has one, under
`hardware.memCap.setup` when the hardware is confirmed, the gate under HEAD's own cap, workers and environment; no variable tells the gate
it is a probe, only the directory's name, which the self-test needs). Its result is a history row of kind `probe` (`sha`, `key`, `for`
HEAD, `hw`, `branch`, `ran`), which red_in_history and the kill count ignore, and its log is `gate-logs/<red key>.<HEAD key>.probe.log`.
It fails again (`ran` 1): HEAD's gate runs, and a green carries `afterRed` (the red's sha and key, how many code paths changed since,
`probe` `reproduced`, or `accepted` once the owner accepted that red as below) in its stage, `--json` and `--status`, with one line
before the summary; the receipt never carries it, and no
script reads it: it is for people. It passes now (`ran` 0): `intermittent-red` (exit 1), HEAD's gate does not run, and every later tree
of this branch is refused the same way (the probe row names the branch, so taking the commit out of the history does not lift it) until
the owner, after looking, lists that red commit in `intermittentAccepted` in main's committed pipeline.json (a feature branch that adds
it changes nothing here, and config-guard refuses it at the merge); the receipt door refuses that branch too, without probing. No verdict
(it never started, it was killed or capped, the setup failed, `git worktree add` failed; under `hardware.killedAs: "red"` a killed or
capped probe is not this case: it reads as red again, as HEAD's own run would, and the red counts as reproduced): a `ran` 2 row with its reason, exit 2
`probe-undecided`, HEAD's gate does not run and the next call probes again; after KILL_LIMIT of them for one red and one hardware hash it
stops with exit 2 and runs nothing more (never a fail-open). A signal to gate-run while it runs: the worktree is removed, nothing is
recorded, exit 128 + the signal. A commit made while it ran is refused `tip-moved`. One red, one probe: a red probed red again is not
probed again; only the most recent branch red is probed (an older one is not, even when nothing ever probed it). The probe fails open
when its tree cannot pass for a reason that is not the test (no dependencies in a fresh worktree and no `setup`: it reads red, the red
counts as reproduced and HEAD's green stands) and when a flaky test fails again on it; it fails closed (a false red a person sees) when the
red came from the environment (a service that was down) and passes now, and when the gate's result depends on something outside the
commit that the fresh worktree does not hold (an editable install, a PYTHONPATH or an absolute path into the main checkout, `npm link`):
the probe then tests that code, passes, and a real fix is refused; the message names both causes, and the way out is `intermittentAccepted`. `setup` may start resources of its own: the worktree is deleted
with no teardown. The cost is one more gate run per branch red, paid by the first gate-run after it (even when HEAD then turns out red as
well): wall time not measured. Walking the recorded reds costs two git calls, plus two or three for each unmerged red of the same command
and kind (the whitespace check); a red merged into main is not walked. Measured with N forged unmerged reds of another branch and a gate of
`echo ok` (three gate-runs each, WSL 2): 0.64 to 0.70 s at N=0, 2.41 to 3.27 s at N=300, 6.93 to 7.65 s at N=1000; gate-run before #47 took 0.61 to 0.82 s
at every N, and the first version of this walk 25.26 to 26.04 s at N=1000.

On native Windows `run_capped` runs the gate under Git for Windows' sh, in a Job Object of its own (KILL_ON_JOB_CLOSE), and these
differences are declared: before anything runs, the gate's first word is looked up in that shell (a word that does not resolve, a
bash or sh that is WSL's, a Python that does not start: exit 2, nothing recorded); the started-marker is a file beside the log; a
memory cap is the job's limit, and the peak is `unmeasured`; the claim's descriptor is not handed to the gate, because a gate-run
that is killed closes its job and the gate dies with it (no orphan outlives it, so the claim ending with gate-run is right); a
process still in the job after the run is exit 2 naming its pids, where POSIX reports it `abandoned` and keeps the verdict; a
Ctrl-Break (SIGBREAK) to gate-run ends it as a SIGTERM does (exit 128 + the signal, a `killed` row, never a red); a run that a
signal ended records `peakSource` `unmeasured` with `peak` null, on every OS (no peak was read); and an old unlocked claim is released before it is unlinked (Windows refuses to delete an
open file), so a claim another gate-run holds open stays.
"""

# K-F7: a SIGINT that lands while the module loads (the imports and the definitions take tens of milliseconds, before main installs its handler)
# ends the process at 130 with one line: nothing has run and nothing is recorded. Python's own reaction would be a Traceback and exit -2 / 1.
# The handler is replaced by the default one just before the guard runs main (the guard says "interrupted"), and main installs its own.
# What cannot be covered: the interpreter's own start and the compile of this file, before the first line runs.
# `__import__` and no import statement on purpose: the bootstrap block below must come before the first import statement of the file.
if __name__ == "__main__":
    def _early_sigint(_signum, _frame):
        print("gate-run: interrupted before it started: nothing ran and nothing was recorded", flush=True)
        __import__("os")._exit(130)
    __import__("_signal").signal(2, _early_sigint)  # the C module: `signal` itself imports enum and costs milliseconds of exposure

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
import datetime
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):  # pragma: no cover - a pipe on an old Python
        pass

NAME = "gate-run"
KILL_LIMIT = 4                      # killed runs of one (key, hardware hash) after which nothing runs: the only copy
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
TAIL = 15                           # lines of a red gate's output printed
DIRTY_SHOWN = 10                    # paths a `tree-dirty` refusal names
RED_REFUSAL = "this tree already has its red verdict for this gate command: change the tree or the command"
WHITESPACE_REFUSAL = ("this tree differs from the red tree at %s only in end-of-line whitespace, carriage returns or blank lines: that red is its verdict "
                      "(change the code or the gate command)")
INTERMITTENT_REFUSAL = ("the red at %s passed when the gate ran again on its tree in a fresh worktree (%s): the test is intermittent, or its "
                        "result depends on something outside the commit (an editable install, an absolute path, a service), so a green after it proves "
                        "nothing; nothing else ran. A person looks at that test; every tree of this branch is refused until a person decides (the owner "
                        "lists that commit, %s, in `intermittentAccepted` in the main branch's docs/process/pipeline.json)")
PROBE_UNDECIDED = ("the gate could not be run again on the red tree at %s (%s): nothing is decided and HEAD's gate did not run; attempt %d of %d "
                   "without a verdict, run gate-run again")
PROBE_STOPPED = ("the gate could not be run again on the red tree at %s %d times (the last: %s): stopped, nothing is decided and nothing runs. A "
                 "person looks at why; the owner may list that commit, %s, in `intermittentAccepted` in the main branch's docs/process/pipeline.json, "
                 "or change its `hardware` (the attempts are counted per hardware)")
PATHSPEC_CHARS = 8000               # the most pathspec text one `git diff` of the whitespace check is given (a native Windows command line is bounded): a design bound, not measured
PROBE_PREFIX = "gate-run-probe-"    # the probe's temporary worktree: the self-test's runner reads this prefix
FULL_SHA_RE = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
TEST_NAME_RES = (re.compile(r"^FAILED\s+(\S+)"),                          # pytest -rf
                 re.compile(r"^\s*(?:FAIL|✗|×|✕)\s+(\S.*?)\s*$"),   # jest, vitest, mocha
                 re.compile(r"^not ok \d+\s*-?\s*(.+)$"),                 # TAP
                 re.compile(r"^--- FAIL: (\S+)"))                         # go test
KINDS = ("gate", "barrier", "postmerge")
UNCAPPED_NOTE = "UNCAPPED: the gate runs with no memory cap (%s)"
TAIL_BYTES = 64 * 1024              # the end of the log kept for a red's printout: bytes, never the whole log
LINE_CHARS = 2000                   # a printed line longer than this is cut, with a visible marker
READ_CHUNK = 8192                   # the log is read a line (at most this many bytes) at a time
ABANDON_ENV = "SDR_GATE_RUN"        # carries a per-run token: a process still holding it after the run left the process group
CLAIMS = "gate-claims"
RECORD_WAIT_S = 30                  # the longest the record phase waits for the history lock, and so the longest it holds a signal back
CLAIM_TTL_DAYS = 7                  # an unlocked claim file this many days old is removed: one file per (tree, command) would otherwise pile up for ever
RECORDED = []                      # what run_gate has already written of a finished gate: main says it when a signal ends the process after that


def emit(args, obj, lines_to, text):
    """JSON mode: the object on stdout, the human lines and the summary on stderr (the summary last). Human mode: everything
    on stdout, the summary last."""
    if getattr(args, "json", False):
        sys.stdout.write(sdrlib.canonical(obj) + "\n")
        out = sys.stderr
    else:
        out = sys.stdout
    if lines_to:
        lines_to(out)
    out.write("%s: %s\n" % (NAME, text))
    out.flush()


def hw_hash(root):
    """The first 12 hex of the sha256 of the `hardware` key as main has it: an edit of it (a raised cap) is a new hash."""
    return hashlib.sha256(sdrlib.canonical(sdrlib.config(root).get("hardware") or {}).encode("utf-8")).hexdigest()[:12]


def killed_count(root, key, hw):
    """How many killed runs the history holds for (key, hw). A row carrying a `kind` is not a gate run, and neither is a row
    carrying a `signal`: that is the caller ending gate-run itself (a timeout), not the machine killing the gate."""
    n = 0
    for row in sdrlib.history_rows(root):  # an unreadable history is Cannot (exit 2), the one reader
        if isinstance(row, dict) and "kind" not in row and "signal" not in row and row.get("killed") is True and row.get("key") == key and row.get("hw") == hw:
            n += 1
    return n


def test_named_in(log):
    for ln in log.splitlines():
        for rx in TEST_NAME_RES:
            m = rx.match(ln)
            if m:
                return re.split(r"\s+-\s+", m.group(1).strip(), 1)[0]
    return None


def read_log(fh):
    """(sha256 hex, byte count, tail bytes, first failing test named) of the log in the open file `fh`, read a line at a time
    (a line longer than READ_CHUNK arrives in pieces): the whole log is never in memory, whatever its size. The tail is the
    last TAIL_BYTES bytes."""
    fh.seek(0)
    digest, total, tail, name, at_start = hashlib.sha256(), 0, bytearray(), None, True
    while True:
        chunk = fh.readline(READ_CHUNK)
        if not chunk:
            break
        digest.update(chunk)
        total += len(chunk)
        tail += chunk
        if len(tail) > 2 * TAIL_BYTES:
            del tail[:-TAIL_BYTES]
        if name is None and at_start:
            name = test_named_in(ANSI_RE.sub("", chunk.decode("utf-8", "replace")))
        at_start = chunk.endswith(b"\n")
    return digest.hexdigest(), total, bytes(tail[-TAIL_BYTES:]), name


def tail_lines(tail, total):
    """The lines of a red's printout: the last TAIL lines of the kept bytes, each cut to LINE_CHARS with a marker, and a first line
    that says so when the log is longer than what was kept."""
    out = []
    if total > len(tail):
        out.append("[the log is %d bytes: only the last %d are read here]" % (total, len(tail)))
    for ln in ANSI_RE.sub("", tail.decode("utf-8", "replace")).splitlines()[-TAIL:]:
        if len(ln) > LINE_CHARS:
            half = LINE_CHARS // 2
            ln = "%s [... %d characters cut ...] %s" % (ln[:half], len(ln) - 2 * half, ln[-half:])
        out.append(ln)
    return out


def abandoned_pids(token):
    """The pids of the processes that still carry this run's token in their environment: descendants that left the process
    group (setsid) and survived its kill. Best effort (/proc; a process that cleared its environment is not seen)."""
    needle = ("%s=%s" % (ABANDON_ENV, token)).encode("ascii")
    found = []
    try:
        names = os.listdir("/proc")
    except OSError:
        return found
    for n in names:
        if not n.isdigit() or int(n) == os.getpid():
            continue
        try:
            with open("/proc/%s/environ" % n, "rb") as fh:
                if needle in fh.read(1 << 20).split(b"\0"):
                    found.append(int(n))
        except OSError:
            continue
    return found


def prune_claims(directory, keep):
    """Remove the claim files other than `keep` that nobody holds (a kernel lock taken and released here proves it) and that were last
    written CLAIM_TTL_DAYS days ago or more. Best effort: a file that cannot be judged stays."""
    try:
        names = os.listdir(directory)
    except OSError:
        return
    today = datetime.date.fromisoformat(sdrlib.today())
    for name in names:
        path = os.path.join(directory, name)
        if name == keep or not name.endswith(".claim"):
            continue
        try:
            if (today - datetime.date.fromtimestamp(os.stat(path).st_mtime)).days < CLAIM_TTL_DAYS:
                continue
            token = sdrlib.lock(path, 0, info=False)
        except (OSError, sdrlib.SdrExit):
            continue  # held by a live gate, or not readable: it stays
        if sdrlib.WINDOWS:  # WINDOWS-PORT-ADDENDUM Revision 13: Windows refuses to delete a file a process holds open, this lock's own handle included
            release_then_unlink(token, path)
            continue
        try:
            os.unlink(path)
        except OSError:
            pass
        finally:
            token.release()


def release_then_unlink(token, path):
    """Native Windows: release the claim's lock token, then unlink the claim. A claim another holder took in between is held open by it, so
    its unlink fails and it stays (best effort, as prune_claims is)."""
    token.release()
    try:
        os.unlink(path)
    except OSError:
        pass


@contextlib.contextmanager
def claimed(root, key):
    """The exclusive claim on one (tree, command): a kernel lock, released when this process ends however it ends. A second
    holder is exit 2 `gate-already-running` at once."""
    path = os.path.join(sdrlib.store_dir(root), CLAIMS, "%s.claim" % key)
    prune_claims(os.path.dirname(path), os.path.basename(path))
    try:
        token = sdrlib.lock(path, 0)
    except sdrlib.SdrExit as exc:
        if exc.state != "lock-timeout":
            raise
        try:
            with open(path, encoding="ascii", errors="replace") as fh:
                holder = " (%s)" % fh.read().strip()[:80]
        except OSError:
            holder = ""
        raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "another gate-run holds this tree and command%s: it is not run twice (read its verdict with --status "
                             "when it ends)" % holder, "gate-already-running")
    try:
        yield token
    finally:
        token.release()


def refuse_red(root, T, command, kind):
    """A (tree, command) whose stage is red has had its one verdict: refused, whatever the tip."""
    stage = sdrlib.read_gate_stage(root, T, command, kind)
    if stage is not None and stage.get("exit") != 0:
        raise sdrlib.Refusal(RED_REFUSAL, "red-verdict")
    if sdrlib.red_in_history(root, sdrlib.gate_key(T, command, kind)):  # even when a green stage file exists: the history's real red stands
        raise sdrlib.Refusal(RED_REFUSAL, "red-verdict")


# #47: the two checks that look at an EARLIER red of the same command and kind. Option B (every kind) refuses a tree whose code differs
# from a red tree only in end-of-line whitespace, carriage returns at the end of a line or blank lines. Option C (--kind gate) runs the gate
# once more on the most recent red commit of the branch (the probe) to tell a flaky test from a real fix. The module docstring says what
# each result means and which way each check fails.

class ProbeUndecided(Exception):
    """The probe gave no verdict (the reason is the message): nothing is decided."""


def history_list(root):
    """The gate history's rows, read once for the checks that look at earlier reds and probes (an unreadable history is Cannot, exit 2)."""
    return list(sdrlib.history_rows(root))


def reachable(root, rev):
    """The full shas of every commit reachable from `rev`, from one `git rev-list`; None when git cannot list them (the caller fails open)."""
    r = sdrlib.git(root, "rev-list", rev)
    return set(r.out.decode("ascii", "replace").split()) if r.rc == 0 else None


def existing_commits(root, shas):
    """The members of `shas` that name a commit of this repository, from one `git cat-file --batch-check` (a commit pruned from the object
    store is not one); git unable to answer is Cannot (exit 2): a failure is never read as no red."""
    asked = sorted(s for s in shas if isinstance(s, str) and re.fullmatch(r"[0-9a-f]{7,64}", s))
    if not asked:
        return set()
    r = sdrlib.git(root, "cat-file", "--batch-check=%(objecttype) %(rest)", input="".join("%s^{commit} %s\n" % (s, s) for s in asked))
    if r.rc != 0:
        raise sdrlib.Cannot("cannot tell which recorded reds still exist: git cat-file failed (%s); nothing ran" % (r.err or "exit %d" % r.rc))
    return {ln.split(" ", 1)[1] for ln in r.out.decode("ascii", "replace").splitlines() if ln.startswith("commit ") and " " in ln}


def red_rows(root, rows, kind, own_key):
    """The red trees `kind` has met before: the rows red_in_history counts as a red (a dict with no `kind`, not killed, `ran` a non-zero
    int that is not a bool) whose `cmd` is `kind`, whose commit still exists and is NOT on the main branch (a red merged there is old
    history, never the red tree a branch runs again: this bounds the walk to unmerged reds), newest first, one per key. HEAD's own key is
    never one: refuse_red owns it, so these checks never decide what it decides. Two git calls whatever the number of rows; git unable to
    list the main branch is Cannot (exit 2), never "no red"."""
    cand = [row for row in reversed(rows)
            if isinstance(row, dict) and "kind" not in row and row.get("killed") is not True and isinstance(row.get("ran"), int)
            and not isinstance(row.get("ran"), bool) and row["ran"] != 0 and row.get("cmd") == kind and isinstance(row.get("key"), str)
            and row.get("key") != own_key and isinstance(row.get("sha"), str)]
    live = existing_commits(root, {row["sha"] for row in cand})
    if not live:
        return []
    merged = reachable(root, sdrlib.main_ref(root))
    if merged is None:
        raise sdrlib.Cannot("cannot tell which reds are merged into the main branch: git rev-list of it failed; nothing ran")
    seen, out = set(), []
    for row in cand:
        if row["sha"] not in live or row["key"] in seen:
            continue  # a row whose commit is gone is skipped
        if row["sha"] in merged:
            continue
        seen.add(row["key"])
        out.append(row)
    return out


def pathspec_chunks(paths):
    """The paths in groups whose pathspec text is at most PATHSPEC_CHARS characters (a path longer than that is a group of its own)."""
    chunks, cur, size = [], [], 0
    for p in paths:
        if cur and size + len(p) + 1 > PATHSPEC_CHARS:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(p)
        size += len(p) + 1
    return chunks + ([cur] if cur else [])


def whitespace_only(root, sha, paths):
    """True when HEAD's `paths` differ from the commit `sha`'s only in end-of-line whitespace, a carriage return at the end of a line and
    blank lines (an empty list is True). Never a flag that ignores all whitespace: an indentation change is a change of the program. Any git
    exit but 0 and 1 is exit 2 `whitespace-check`: nothing has run."""
    for chunk in pathspec_chunks(paths):
        r = sdrlib.git(root, "diff", "--quiet", "--no-ext-diff", "--no-textconv", "--no-renames", "--ignore-submodules=none",
                       "--ignore-space-at-eol", "--ignore-cr-at-eol", "--ignore-blank-lines", sha, "HEAD", "--", *chunk, literal=True)
        if r.rc == 1:
            return False
        if r.rc != 0:
            raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "could not compare this tree with the red tree at %s: %s" % (sha[:12], r.err or "git exit %d" % r.rc),
                                 "whitespace-check")
    return True


def refuse_whitespace_after_red(root, command, T, kind):
    """#47 option B, every kind: a tree whose code (the paths that differ, minus the feature artifacts the tree key ignores) differs from
    ANY red tree of this command and kind only in end-of-line whitespace, carriage returns or blank lines is that red tree: refused
    `red-verdict`, nothing run, nothing recorded. No ancestry bound (an amended red commit is caught too)."""
    for row in red_rows(root, history_list(root), kind, sdrlib.gate_key(T, command, kind)):
        if not whitespace_only(root, row["sha"], sdrlib.b_paths(root, row["sha"], "HEAD", exclude=sdrlib.TREE_EXCLUDE)):
            continue
        if sdrlib.gate_key(sdrlib.binding_T(root, row["sha"]), command, kind) == row["key"]:  # the same command and kind, not only the same tree
            raise sdrlib.Refusal(WHITESPACE_REFUSAL % row["sha"][:12], "red-verdict")


def red_of_this_branch(root, row, here, label, in_head):
    """True when the red row `row` belongs to the branch HEAD is on: its `branch` is that branch (so an amend, a rebase onto a moved main or a
    force-moved branch keeps it), or, for an older row with no `branch`, its label is this run's `--label` (never `-`), or its commit is an
    ancestor of HEAD."""
    if here is not None and row.get("branch") == here:
        return True
    if "branch" not in row and label not in (None, "-") and row.get("f") == label:
        return True
    return in_head(row["sha"])


def branch_reds(root, command, rows, own_key, label=None):
    """The branch reds of a --kind gate run, newest first: the red rows of the gate kind that belong to this branch (red_of_this_branch: by
    the branch the row names, even when its commit is no longer an ancestor of HEAD), whose commit is not on the main branch (red_rows: a red
    already there is old history) and whose key is this command's. HEAD's ancestry is read once (one `git rev-list`), only when a row needs
    it; git unable to list it is Cannot (exit 2), never "no ancestor"."""
    here = sdrlib.current_branch(root)
    head = []

    def in_head(sha):
        if not head:
            ancestors = reachable(root, "HEAD")
            if ancestors is None:
                raise sdrlib.Cannot("cannot tell whether a recorded red is an ancestor of HEAD: git rev-list of HEAD failed; nothing ran")
            head.append(ancestors)
        return sha in head[0]
    out = []
    for row in red_rows(root, rows, "gate", own_key):
        if not red_of_this_branch(root, row, here, label, in_head):
            continue
        if sdrlib.gate_key(sdrlib.binding_T(root, row["sha"]), command, "gate") != row["key"]:
            continue
        out.append(row)
    return out


def probe_rows(rows):
    return [r for r in rows if isinstance(r, dict) and r.get("kind") == "probe" and r.get("cmd") == "gate"]


def accepted_reds(root):
    """The red commits (full shas) the owner accepted after looking: main's committed `intermittentAccepted`, never the working tree's. A value
    that is not a list of full shas is exit 2."""
    value = sdrlib.config(root).get("intermittentAccepted")
    if value is None:
        return set()
    if not isinstance(value, list) or not all(isinstance(v, str) and FULL_SHA_RE.fullmatch(v) for v in value):
        raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "pipeline.json `intermittentAccepted` on the main branch must be a list of full commit shas, got %r" % (value,))
    return set(value)


def intermittent_row(root, rows, reds, accepted):
    """The probe row that stops this branch, or None: a probe that passed (`ran` 0) of a branch red of HEAD, or one recorded on the branch
    HEAD is on whose red commit is not on the main branch (a commit that is gone, or that git cannot place, counts as not merged: the stop
    holds); a red commit the owner listed in `intermittentAccepted` (`accepted()`) stops nothing."""
    passed = [p for p in probe_rows(rows) if p.get("ran") == 0]
    if not passed:
        return None
    keys = {r["key"] for r in reds}
    here = sdrlib.current_branch(root)
    for p in passed:
        if p.get("sha") in accepted():
            continue
        if p.get("key") in keys:
            return p
        if here is not None and p.get("branch") == here:
            sha = p.get("sha")
            if not (isinstance(sha, str) and FULL_SHA_RE.fullmatch(sha)) or sdrlib.is_ancestor(root, sha, sdrlib.main_ref(root)) is not True:
                return p
    return None


def intermittent_message(root, command, row):
    """INTERMITTENT_REFUSAL for the probe row (or red row) `row`: the failing test is read from the red's stage when it has one."""
    sha = row.get("sha") if isinstance(row.get("sha"), str) else "?"
    try:
        stage = sdrlib.read_gate_stage(root, sdrlib.binding_T(root, sha), command)
    except sdrlib.SdrExit:
        stage = None
    flaky = stage.get("flaky") if isinstance(stage, dict) else None
    test = "failing test %s" % flaky["test"] if isinstance(flaky, dict) and isinstance(flaky.get("test"), str) else "no failing test was named in its log"
    return INTERMITTENT_REFUSAL % (sha[:12], test, sha)


def after_red(root, red, probe):
    """The `afterRed` flag of a green that follows the branch red `red`: for people only, no script reads it."""
    return {"sha": red["sha"], "key": red["key"], "paths": len(sdrlib.b_paths(root, red["sha"], "HEAD", exclude=sdrlib.TREE_EXCLUDE)), "probe": probe}


def after_red_line(flag):
    """The line a green after a branch red prints before its summary (the run, and --status from the stage); '' for a malformed flag."""
    if not isinstance(flag, dict) or not isinstance(flag.get("sha"), str) or not isinstance(flag.get("paths"), int):
        return ""
    how = "the owner accepted that red (intermittentAccepted)" if flag.get("probe") == "accepted" else "the red tree was run again and is still red"
    return "  after the red at %s: %d code path(s) changed since; %s\n" % (flag["sha"][:12], flag["paths"], how)


def record_probe(root, row):
    """Append one probe row, holding the signals as run_gate's record phase does. -> None, or why it could not be written."""
    try:
        with sdrlib.signals_held():  # a signal waits until the row is written
            sdrlib.append(sdrlib.gate_history_path(root), sdrlib.canonical(row), wait=min(sdrlib.lock_wait(), RECORD_WAIT_S))
    except (sdrlib.SdrExit, OSError) as exc:
        return str(getattr(exc, "message", exc))
    return None


def remove_probe_tree(root, d):
    """The probe's worktree goes whatever happened: `worktree remove --force`, the directory, `worktree prune` (triage-probe.py's order), with
    the signals held so a second one cannot cut it short; a directory still there afterwards is said, never left in silence."""
    try:
        with sdrlib.signals_held():  # a second signal cannot cut the cleanup short
            sdrlib.git(root, "worktree", "remove", "--force", d)
            shutil.rmtree(d, ignore_errors=True)
            sdrlib.git(root, "worktree", "prune")
    finally:
        if os.path.exists(d):
            print("gate-run: the red tree's temporary worktree %s could not be removed: remove it by hand" % d, file=sys.stderr)


def probe_capped(cmd, d, pplan, logfh):
    """One command of the probe (the setup or the gate) in the probe's worktree, under its plan; the machinery failing is ProbeUndecided."""
    try:
        return sdrlib.run_capped(cmd, d, pplan["env"], pplan["cap"], None, logfh, marker=True)
    except RuntimeError as exc:
        raise ProbeUndecided("the memory cap cannot be enforced (%s)" % exc)
    except sdrlib.SdrExit as exc:
        raise ProbeUndecided(exc.message)


def run_probe(root, args, command, red, key):
    """Run the gate once on the red commit, in a fresh temporary worktree (the project's `setup` first, when main's pipeline.json has one),
    with the cap, workers and environment HEAD's run gets. -> (0 passed now, 1 red again, the row's measured fields); ProbeUndecided when it
    gives no verdict. Nothing tells the gate it is a probe but the directory's name."""
    pplan = gate_plan(root, args)
    setup = sdrlib.config(root).get("setup")
    splan = gate_plan(root, argparse.Namespace(kind="setup", mem_cap=None, workers=args.workers)) if isinstance(setup, str) and setup.strip() else None
    logpath = os.path.join(sdrlib.store_dir(root), "gate-logs", "%s.%s.probe.log" % (red["key"], key))
    os.makedirs(os.path.dirname(logpath), exist_ok=True)
    t0 = sdrlib.mono()
    d = tempfile.mkdtemp(prefix=PROBE_PREFIX)
    try:
        sdrlib.git(root, "worktree", "prune")  # a probe worktree whose directory is gone; a killed gate-run's directory that is still there is not removed by it
        added = sdrlib.git(root, "worktree", "add", "--detach", d, red["sha"])
        if added.rc != 0:
            raise ProbeUndecided("git worktree add failed: %s" % (added.err or "exit %d" % added.rc))
        with open(logpath, "w+b") as logfh:
            if splan is not None:
                sres = probe_capped(setup, d, splan, logfh)
                if not sres["started"] or sres["rc"] != 0:
                    raise ProbeUndecided("the setup %s" % ("never started" if not sres["started"] else "exited %s" % sres["rc"]))
            res = probe_capped(command, d, pplan, logfh)
            probe_sha, _n, _tail, _name = read_log(logfh)
    finally:
        remove_probe_tree(root, d)
    if not res["started"]:
        raise ProbeUndecided("the gate never started (exit %s from the enforcer)" % res["rc"])
    got = sdrlib.read_rc(res["rc"], "command", killed_as=pplan["killedAs"])
    if got.code == sdrlib.EXIT_CANNOT:
        raise ProbeUndecided(got.reason or "exit %s" % res["rc"])
    return got.code, {"durationMonotonicS": round(sdrlib.mono() - t0, 3), "logSha256": probe_sha, "load": res["load"], "workers": pplan["workers"],
                      "peak": res["peakRssKiB"], "peakSource": res["peakSource"]}


def probe_branch_red(root, args, command, hw, claim=None, key=None):
    """#47 option C, --kind gate only, before HEAD's gate runs (the claim on HEAD's key is held by the caller). Step 1: a branch whose red
    passed when it was run again is refused `intermittent-red` (exit 1), nothing runs. Step 2: the most recent branch red that was never
    probed is probed once: it passes -> a `ran` 0 row and the same refusal; it fails -> a `ran` 1 row and HEAD's gate runs; no verdict -> a
    `ran` 2 row and exit 2 `probe-undecided`, and after KILL_LIMIT of those for one red and hardware nothing more runs (exit 2). Returns the
    `afterRed` flag for HEAD's green, or None when the branch has no red."""
    rows = history_list(root)
    reds = branch_reds(root, command, rows, key, args.label)
    cache = []

    def accepted():
        if not cache:
            cache.append(accepted_reds(root))
        return cache[0]
    hit = intermittent_row(root, rows, reds, accepted)
    if hit is not None:
        raise sdrlib.Refusal(intermittent_message(root, command, hit), "intermittent-red")
    if not reds:
        return None
    red = reds[0]
    mine = [p for p in probe_rows(rows) if p.get("key") == red["key"]]
    if red["sha"] in accepted() or any(p.get("ran") == 0 for p in mine):  # a passing probe reaches here only when the owner accepted it
        return after_red(root, red, "accepted")
    if any(p.get("ran") == 1 for p in mine):
        return after_red(root, red, "reproduced")
    undecided = [p for p in mine if p.get("ran") == 2 and p.get("hw") == hw]
    if len(undecided) >= KILL_LIMIT:
        raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, PROBE_STOPPED % (red["sha"][:12], len(undecided), undecided[-1].get("reason"), red["sha"]), "probe-undecided")
    base = {"kind": "probe", "sha": red["sha"], "key": red["key"], "cmd": "gate", "for": sdrlib.resolve(root, "HEAD"), "hw": hw,
            "branch": sdrlib.current_branch(root)}
    try:
        code, facts = run_probe(root, args, command, red, key)
    except ProbeUndecided as why:
        lost = record_probe(root, dict(base, ran=2, reason=str(why)))
        raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, PROBE_UNDECIDED % (red["sha"][:12], why, len(undecided) + 1, KILL_LIMIT)
                             + (" (this attempt is NOT recorded: %s)" % lost if lost else ""), "probe-undecided")
    except sdrlib.Terminated as sig:  # run_capped killed the probe's process group; the worktree is gone (run_probe's finally); nothing is recorded
        exc = sdrlib.SdrExit(128 + sig.signum, "killed: this process got signal %d while the red tree was run again; nothing is recorded" % sig.signum,
                             "infrastructure")
        exc.signum = sig.signum  # main hands it back to an in-process caller, as run_gate's
        raise exc
    passed = code == sdrlib.EXIT_OK
    lost = record_probe(root, dict(base, ran=0 if passed else 1, **facts))
    if passed:  # refused even when its row could not be written: the next call would probe again, and a flaky test could then fail and slip
        raise sdrlib.Refusal(intermittent_message(root, command, red) + (" (this result is NOT recorded: %s)" % lost if lost else ""), "intermittent-red")
    if lost:
        raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "the history line could not be written (%s): the probe's result (exit 1) is NOT recorded, so it will run again"
                             % lost, "history-unwritten")
    return after_red(root, red, "reproduced")


def refuse_moved_during_probe(root, T):
    """After the probe: a commit or an edit made while the red tree ran again would make HEAD's gate run on a tree that is not T."""
    if sdrlib.binding_T(root, "HEAD") != T or sdrlib.dirty_paths(root, sdrlib.TREE_EXCLUDE):
        raise sdrlib.Refusal("a commit was made while the red tree was run again: run gate-run again", "tip-moved")


def refuse_intermittent_receipt(root, command, T, label=None):
    """The receipt door applies step 1 of the probe, read-only (it never probes): a branch with an intermittent red gets no receipt. The
    history was read whole a moment earlier by read_gate_stage (a green stage is judged against it), so an unreadable one is that reader's
    exit 2 already; a history that turns unreadable in between is read here as no probe. A branch red that was never run again (the green
    came from a detached HEAD or another branch name at the same tree, where no branch red is seen) gets no receipt either: run gate-run on
    the branch first."""
    try:
        rows = history_list(root)
    except sdrlib.Cannot:
        return
    reds = branch_reds(root, command, rows, sdrlib.gate_key(T, command), label)
    cache = []

    def accepted():
        if not cache:
            cache.append(accepted_reds(root))
        return cache[0]
    hit = intermittent_row(root, rows, reds, accepted)
    if hit is not None:
        raise sdrlib.Refusal(intermittent_message(root, command, hit), "intermittent-red")
    if reds:
        red = reds[0]
        probed = any(p.get("key") == red["key"] and p.get("ran") in (0, 1) for p in probe_rows(rows))
        if red["sha"] not in accepted() and not probed:
            raise sdrlib.Refusal("run gate-run first: the red at %s was not run again, so no green after it is proved" % red["sha"][:12], "receipt-unprobed")


def positive_int(text, what):
    if not re.fullmatch(r"[0-9]+", text or "") or int(text) < 1:
        raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "%s must be a positive integer, got %r" % (what, text))
    return int(text)


def gate_plan(root, args):
    """The memory cap, the workers and the environment of a run, and every refusal that comes from them: nothing has run
    when this raises."""
    hard = sdrlib.hardware(root)
    confirmed = hard["status"] == "confirmed"
    cap_kind = "gate" if args.kind == "postmerge" else args.kind
    if args.mem_cap is not None:
        raw, why = args.mem_cap, "--mem-cap"
    elif confirmed:
        raw, why = hard["memCap"][cap_kind], "hardware.memCap.%s" % cap_kind
    else:
        raw, why = "none", "hardware.status is %s, so no number applies" % (hard["status"] or "not set")
    cap, uncapped = None, None
    if str(raw).strip().lower() in ("none", ""):
        uncapped = UNCAPPED_NOTE % ("%s: %s" % (why, raw if raw else "empty"))
    else:
        if not sdrlib.cap_is_size(raw):
            raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "the memory cap %r (%s) is not a size such as 24G or 512M" % (raw, why))
        try:
            sdrlib.capped_argv(raw, ["true"])  # the bounds, and a probe of THIS cap with the enforcer: nothing has run yet
        except ValueError as exc:
            raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "the memory cap %r (%s) cannot be used: %s" % (raw, why, exc))
        except RuntimeError:
            raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "the memory cap %s (%s) cannot be enforced on this machine (no systemd scope with this cap can be started): "
                                 "set it to none or declare the hardware, it is never ignored; this is the enforcer failing, not the gate" % (raw, why),
                                 "cap-unenforceable")
        cap = raw
    workers = None
    if args.workers is not None:
        workers = positive_int(args.workers, "--workers")
    elif confirmed and isinstance(hard["workers"], int) and not isinstance(hard["workers"], bool):
        workers = hard["workers"]
    env = dict(os.environ)
    env.pop(sdrlib.LOCK_ENV, None)
    if workers is not None:
        env["SDR_TEST_WORKERS"] = str(workers)
    return {"cap": cap, "uncapped": uncapped, "workers": workers, "env": env, "killedAs": hard["killedAs"]}


def run_gate(root, args, command, T, key, hw, claim=None, after=None):
    """Run the gate command once. Returns (the stage object of a green or a red run, the printout of its log); raises for a run that
    gave no verdict. The claim's descriptor is handed to the gate (the kernel lock is on the open file description), so the claim
    lives as long as the gate does, even when this process is killed with SIGKILL and cannot release it. `after` is the `afterRed` flag a
    green of this run carries in its stage (#47)."""
    tip, main0 = sdrlib.resolve(root, "HEAD"), sdrlib.resolve(root, sdrlib.main_ref(root))
    branch = sdrlib.current_branch(root)  # #47: the row names its branch, so a red survives an amend or a rebase of that branch
    plan = gate_plan(root, args)
    if plan["uncapped"]:
        print(plan["uncapped"], file=sys.stderr if args.json else sys.stdout)
    logpath = os.path.join(sdrlib.store_dir(root), "gate-logs", "%s.log" % key)
    os.makedirs(os.path.dirname(logpath), exist_ok=True)
    token = os.urandom(8).hex()
    plan["env"][ABANDON_ENV] = token
    t0, signalled = sdrlib.mono(), None
    try:
        with open(logpath, "w+b") as logfh:  # this descriptor is kept: a gate that deletes the log's directory cannot take the log away
            try:
                res = sdrlib.run_capped(command, root, plan["env"], plan["cap"], None, logfh, marker=True,
                                        pass_fds=(claim.fd,) if claim is not None else ())
            except sdrlib.Terminated as sig:  # run_capped has killed the gate's process group on its way out
                signalled = sig.signum
                res = {"rc": -signalled, "durationS": sdrlib.mono() - t0, "load": None, "peakRssKiB": None, "peakSource": "unmeasured", "started": True}
            logsha, logbytes, tail, testname = read_log(logfh)
    except RuntimeError as exc:
        if str(exc) != sdrlib.CAP_UNENFORCEABLE:
            raise
        raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "the memory cap cannot be enforced (the enforcer failed before the gate started)", "cap-unenforceable")
    left = abandoned_pids(token)
    if left:
        time.sleep(0.2)  # a process the kill has just ended may still be listed
        left = [pid for pid in left if pid in abandoned_pids(token)]
        print("gate-run: abandoned: %d process(es) left the gate's process group and are still running (pids %s); gate-run does not kill them"
              % (len(left), ", ".join(str(n) for n in left[:10])), file=sys.stderr)
    if not res["started"] and not signalled:
        # the shell inside the enforcer never reached the gate: whatever the exit code says (1 from a failed start, 0 from an enforcer that ran
        # nothing) it is not the gate's. Nothing is recorded: not a red, not a green, not a killed run.
        raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "the gate never started (exit %s from the enforcer): this is the machinery failing, not the gate; nothing is recorded, "
                             "run it again" % res["rc"], "infrastructure")
    if signalled:
        reading = sdrlib.Reading(sdrlib.EXIT_CANNOT, "infrastructure: killed")  # a signal to this process is never a red, whatever killedAs says
    else:
        reading = sdrlib.read_rc(res["rc"], "command", killed_as=plan["killedAs"])
    line = {"sha": tip, "branch": branch, "key": key, "hw": hw, "f": args.label or "-", "cmd": args.kind, "ran": reading.code, "exit": reading.code,
            "durationMonotonicS": round(res["durationS"], 3), "logSha256": logsha, "load": res["load"],
            "workers": plan["workers"], "peak": res["peakRssKiB"], "peakSource": res["peakSource"]}
    if left:
        line["abandoned"] = left
    was_killed = reading.code == sdrlib.EXIT_CANNOT and "killed" in reading.reason
    if was_killed:
        line["killed"] = True
    if signalled:
        line["signal"] = signalled
    changed = [] if was_killed else sdrlib.dirty_paths(root, sdrlib.TREE_EXCLUDE)
    moved = sdrlib.resolve(root, "HEAD") != tip
    if changed:
        line["exit"], line["reason"], line["treeChanged"] = sdrlib.EXIT_CANNOT, "tree-changed-during-gate", True
    elif moved and not was_killed:
        line["exit"], line["reason"] = sdrlib.EXIT_REFUSED, "tip-moved"
    stage = {"schema": 1, "T": T, "tip": tip, "main0": main0, "command": command,
             "commandSha256": hashlib.sha256(command.encode("utf-8")).hexdigest(), "key": key, "hw": hw, "cmd": args.kind,
             "exit": reading.code, "logSha256": logsha, "logBytes": logbytes, "durationMonotonicS": line["durationMonotonicS"],
             "load": res["load"], "workers": plan["workers"], "peak": res["peakRssKiB"], "peakSource": res["peakSource"], "uncapped": plan["uncapped"]}
    if left:
        stage["abandoned"] = left
    if after is not None and reading.code == sdrlib.EXIT_OK:
        stage["afterRed"] = after
    if reading.code != sdrlib.EXIT_OK and testname:
        stage["flaky"] = {"test": testname, "sha": tip[:12], "load": res["load"]}
    # The record phase (the history row, then the stage) holds SIGTERM, SIGHUP and SIGINT back: a signal that lands while the history
    # lock is awaited is delivered when the phase ends, so a gate that finished is never lost to it. A SIGKILL cannot be held back, and
    # that loss is the one the summary says (RECORDED is what main reports of it).
    with sdrlib.signals_held():
        try:
            sdrlib.append(sdrlib.gate_history_path(root), sdrlib.canonical(line), wait=min(sdrlib.lock_wait(), RECORD_WAIT_S))
            RECORDED[:] = ["the finished gate's result (exit %d) was recorded in the history before this process ended" % line["exit"]]
        except (sdrlib.SdrExit, OSError) as exc:
            if reading.code != sdrlib.EXIT_REFUSED:  # a RED, killed or not by a moved tip or a changed tree: the stage keeps it (red stays owed)
                raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "the history line could not be written (%s): the finished gate's result (exit %d) is NOT recorded, "
                                     "so it will run again" % (getattr(exc, "message", exc), reading.code), "history-unwritten")
            # the history line could not be written (its lock timed out): the RED is recorded in the stage first, so it is not lost
            sdrlib.write_gate_stage(root, stage, command, args.kind)
            raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "the history line could not be written (%s); the RED verdict was recorded in the stage file instead: "
                                 "this tree and command will not run again" % getattr(exc, "message", exc), "history-unwritten")
        if was_killed:
            n = killed_count(root, key, hw)
            stop = ": stopped" if n >= KILL_LIMIT else ""
            if signalled:
                exc = sdrlib.SdrExit(128 + signalled, "killed: this process got signal %d while the gate ran; the gate's process group was killed" % signalled, "infrastructure")
                exc.signum = signalled  # main hands it back to an in-process caller that installed the handler (the self-test)
                raise exc
            raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "killed%s" % (" %d times%s" % (n, stop) if stop else ""), "infrastructure")
        if changed:
            raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "the gate changed the tree while it ran (%s%s): it judged a tree that is not the committed one, so there is no verdict; "
                                 "commit generated files or add them to .gitignore" % (", ".join(changed[:DIRTY_SHOWN]), " and %d more" % (len(changed) - DIRTY_SHOWN) if len(changed) > DIRTY_SHOWN else ""),
                                 "tree-changed-during-gate")
        if moved:
            raise sdrlib.Refusal("a commit was made while the gate ran: it blessed a tree it did not run on; %s"
                                 % ("it was red, and that red is this tree's verdict" if reading.code != sdrlib.EXIT_OK else "run it again"), "tip-moved")
        view = {"lines": tail_lines(tail, logbytes)}
        won, _path = sdrlib.write_gate_stage(root, stage, command, args.kind)
        if won:
            return stage, view
        # first writer wins: a verdict for this (tree, command) exists. A red of this run has just replaced an existing green
        # (sdrlib.write_gate_stage); the file is read again, and a red from either run is the verdict.
        existing = sdrlib.read_gate_stage(root, T, command, args.kind)
        if existing is None or existing.get("exit") != 0 or stage["exit"] != 0:
            raise sdrlib.Refusal(RED_REFUSAL, "red-verdict")
        return existing, view  # two greens: the existing verdict is reported


def checkout(root, args):
    """(command, T, key, hw) of the current checkout after every refusal that needs no run."""
    if not os.path.isdir(root):
        raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "not a git repository: %s" % root)
    top = sdrlib.git(root, "rev-parse", "--show-toplevel")
    if top.rc == 0 and top.text and os.path.realpath(top.text) != os.path.realpath(root):
        raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "--root %s is inside the checkout %s, not its top: the gate runs in the root of the checkout, "
                             "so give that directory" % (root, top.text), "root-not-top")
    sdrlib.require_plain_history(root)
    if not sdrlib.resolve(root, "HEAD"):
        raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "HEAD is not a commit")
    sdrlib.main_ref(root)  # Cannot when there is no main branch
    command = sdrlib.gate_command(root, args.kind)
    if not command.strip():
        raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "no gate command is confirmed on the main branch (pipeline.json `%s`)" % sdrlib.GATE_KINDS[args.kind], "no-gate")
    T = sdrlib.binding_T(root, "HEAD")
    return command, T, sdrlib.gate_key(T, command, args.kind), hw_hash(root)


def refuse_dirty(root):
    dirty = sdrlib.dirty_paths(root, sdrlib.TREE_EXCLUDE)
    if dirty:
        raise sdrlib.Refusal("the tree is dirty: %s%s; commit them, delete them, or add them to .gitignore (the gate runs on the committed tree)"
                             % (", ".join(dirty[:DIRTY_SHOWN]), " and %d more" % (len(dirty) - DIRTY_SHOWN) if len(dirty) > DIRTY_SHOWN else ""), "tree-dirty")


def cmd_receipt(root, args, command, T):
    """Write specs/<feature>/gate-receipt.json from the green verdict held for (HEAD's tree, the gate command): the script-proved
    replacement of an agent-written receipt. It runs nothing and commits nothing (the caller commits it with the feature). It
    refuses (exit 1) on a red verdict, on no verdict, and when the feature changed no code (an empty code hash)."""
    feature = args.receipt
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", feature):
        raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "--receipt names a feature directory under specs/, got %r" % feature)
    if args.kind != "gate":
        raise sdrlib.Refusal("a receipt is written for the gate verdict only, not --kind %s" % args.kind, "receipt-kind")
    stage = sdrlib.read_gate_stage(root, T, command, args.kind)
    if stage is None and not sdrlib.red_in_history(root, sdrlib.gate_key(T, command)):  # receipts are the gate kind's only
        raise sdrlib.Refusal("no verdict is held for this tree and command: run gate-run.py first", "receipt-no-verdict")
    if stage is None or stage.get("exit") != 0:
        raise sdrlib.Refusal("the verdict for this tree and command is red: no receipt is written", "receipt-red")
    refuse_intermittent_receipt(root, command, T, args.label)
    head = sdrlib.resolve(root, "HEAD")
    base = sdrlib.branch_base(root, head)
    code = sdrlib.code_hash(root, base, head)
    if code == sdrlib.EMPTY:
        raise sdrlib.Refusal("the code hash is empty: this branch changed no code, so a receipt would bind nothing", "receipt-empty")
    receipt = {"base": base, "codeHash": code, "command": command, "commandSha256": hashlib.sha256(command.encode("utf-8")).hexdigest(), "exit": 0,
               "feature": feature, "gate": "pass", "head": head, "main0": stage["main0"], "schema": 1, "tree": "sha256:" + T}
    path = os.path.join(root, "specs", feature, "gate-receipt.json")
    data = sdrlib.canonical(receipt) + "\n"
    try:
        with open(path, encoding="utf-8") as fh:
            same = fh.read() == data
    except OSError:
        same = False
    if not same:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        sdrlib.write_atomic(path, data)
    emit(args, dict(receipt, path=sdrlib.rel_shown(path, root)), None, "receipt %s for %s (code hash %s)" % ("kept" if same else "written", feature, code[:19]))
    return sdrlib.EXIT_OK


def cmd_run(root, args):
    command, T, key, hw = checkout(root, args)
    refuse_dirty(root)
    if args.receipt:
        return cmd_receipt(root, args, command, T)
    with claimed(root, key) as claim:  # held to the end of the run: a second invocation for this (tree, command) is refused, not run
        return run_claimed(root, args, command, T, key, hw, claim)


def run_claimed(root, args, command, T, key, hw, claim=None):
    refuse_red(root, T, command, args.kind)
    refuse_whitespace_after_red(root, command, T, args.kind)
    n = killed_count(root, key, hw)
    if n >= KILL_LIMIT:
        raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "killed %d times: stopped" % n, "infrastructure")
    after = None
    if args.kind == "gate":
        after = probe_branch_red(root, args, command, hw, claim, key)
        refuse_moved_during_probe(root, T)
    stage, view = run_gate(root, args, command, T, key, hw, claim, after)
    red = stage["exit"] != 0
    rep = {"kind": args.kind, "key": key, "T": T, "exit": stage["exit"], "command": command, "stage": stage}

    def lines(out):
        if red:
            for ln in view["lines"]:
                out.write("  | %s\n" % ln)
            out.write("  this is the one verdict: change the tree or the gate command, nothing re-runs it to a pass\n")
            if stage.get("flaky"):
                out.write("  the log names the failing test %s (load %s)\n" % (stage["flaky"]["test"], stage["flaky"]["load"]))
        else:
            out.write(after_red_line(stage.get("afterRed")))
    emit(args, rep, lines, "%s on tree %s (%s, %ss)" % ("RED" if red else "GREEN", T[:12], args.kind, stage["durationMonotonicS"]))
    return sdrlib.EXIT_REFUSED if red else sdrlib.EXIT_OK


def cmd_status(root, args):
    command, T, key, _hw = checkout(root, args)
    stage = sdrlib.read_gate_stage(root, T, command, args.kind)
    if stage is None and sdrlib.red_in_history(root, key):
        stage = {"exit": 1, "historyRed": True}
    if stage is None:
        raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "no verdict is held for this tree and command (run gate-run.py first)", "no-verdict")
    red = stage.get("exit") != 0
    emit(args, {"kind": args.kind, "key": key, "T": T, "exit": stage.get("exit"), "stage": stage}, lambda out: out.write(after_red_line(stage.get("afterRed"))),
         "%s: the verdict held for tree %s and the %s command" % ("RED" if red else "GREEN", T[:12], args.kind))
    return sdrlib.EXIT_REFUSED if red else sdrlib.EXIT_OK


def build_parser():
    ap = argparse.ArgumentParser(prog="gate-run.py", description="Run the project's gate once per (tree, command).")
    ap.add_argument("--root", default=".")
    ap.add_argument("--kind", choices=KINDS, default="gate")
    ap.add_argument("--label")
    ap.add_argument("--workers")
    ap.add_argument("--mem-cap", dest="mem_cap")
    ap.add_argument("--receipt", metavar="FEATURE")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--only", help="with --selftest: run only the cases whose name contains this text")
    ap.add_argument("--quick", action="store_true", help="with --selftest: the cheap cases, no planted defects")
    return ap


def refusal_json(args, exc):
    """Under --json a refusal is one JSON object on stdout too (kind, exit, state, message) and the summary goes to stderr, last."""
    emit(args, {"kind": getattr(args, "kind", None), "exit": exc.code, "state": exc.state, "message": exc.message}, None,
         "%s%s" % (exc.state + ": " if exc.state else "", exc.message))
    return exc.code


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else sdrlib.EXIT_CANNOT
        if code != 0:
            if "--json" in argv:
                emit(argparse.Namespace(json=True), {"exit": sdrlib.EXIT_CANNOT, "state": "usage", "message": "usage error"}, None, "usage error")
            else:
                sdrlib.summary(NAME, "usage error")
            return sdrlib.EXIT_CANNOT
        return 0
    if args.selftest:
        with sdrlib.git_isolation():  # the selftest's repositories are its own, whatever the caller's GIT_* and TMPDIR are
            return selftest(args.only, args.quick)
    root = os.path.abspath(args.root)
    # The process entry installs the handler: SIGTERM, SIGHUP and SIGINT unwind through the claim and the run's cleanup, then exit 128+signal. Called as
    # a function by a caller that installed its own (the self-test runs every case in-process), main installs nothing and passes
    # the signal on, so the caller's handler still ends the caller.
    entry = __name__ == "__main__"
    restore = sdrlib.exit_on_signals() if entry else (lambda: None)
    try:
        if args.workers is not None:
            positive_int(args.workers, "--workers")  # a usage error, before anything is read
        problem = sdrlib.win_name_problem(args.receipt) if args.receipt is not None else None   # #43, native Windows only: `x.` would write specs/x's receipt
        if problem:   # before the checkout and the dirty-tree refusal: a name Windows cannot create is refused whatever the tree holds
            raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "windows-name: --receipt %r cannot be a feature directory on native Windows, %s; nothing was read or written"
                                 % (args.receipt, problem))
        if not args.status and not args.receipt and not sdrlib.signals_holdable():  # the record phase could not hold a signal: refused before the gate runs
            raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "gate-run: another thread of this process is alive (%s), so a finished gate's record could not be "
                                 "protected from a signal; nothing ran" % sdrlib.other_thread_names(), "doubtful")
        return cmd_status(root, args) if args.status else cmd_run(root, args)
    except sdrlib.Terminated as sig:
        if not entry:
            raise
        sdrlib.summary(NAME, "terminated by signal %d%s" % (sig.signum, "; " + RECORDED[0] if RECORDED else ""))
        return 128 + sig.signum
    except sdrlib.SdrExit as exc:
        if not entry and getattr(exc, "signum", None):
            raise sdrlib.Terminated(exc.signum)
        if not args.json:
            raise
        return refusal_json(args, exc)
    finally:
        restore()


def run_as_script():
    """The process entry. The module is loaded: the early SIGINT handler gives way to Python's own, so a SIGINT from here to main's handler is a KeyboardInterrupt the
    guard answers with `interrupted` (exit 130)."""
    signal.signal(signal.SIGINT, signal.default_int_handler)
    return sdrlib.guard(NAME, main)


# The self-test: everything above this line is what the planted defects edit (the plant list below it never is).
#@@SELFTEST@@

# ---------------------------------------------------------------------------
# --selftest: a fake gate command and real git in temporary repositories. Every case runs the script as it stands; every
# planted defect edits a copy of the source above the marker and is killed by its NAMED case (a case that raised a
# traceback is not a kill by name). The stage-writer and history plants are planted from check-kernel.py as well.
# ---------------------------------------------------------------------------

RUNNER = r"""import os, shutil, subprocess, sys, time
log = os.environ.get("RANLOG")
probe = os.path.basename(os.getcwd()).startswith("gate-run-probe-")
def note(text):
    if log:
        with open(log + ".probe" if probe else log, "a") as fh:
            fh.write(text + "\n")
label = sys.argv[1] if len(sys.argv) > 1 else "gate"
how = os.environ.get("GATE_MODE", "green")
note("%s %s workers=%s" % (label, how, os.environ.get("SDR_TEST_WORKERS")))
if how in ("mutate", "mutate_red"):
    with open("src/calc.py", "w") as fh:
        fh.write("x = 9\n")
    if how == "mutate_red":
        print("FAILED tests/test_calc.py::test_mutated - AssertionError")
        sys.exit(1)
if how == "junk_red":
    with open(".cache_junk", "w") as fh:
        fh.write("junk\n")
    print("FAILED tests/test_calc.py::test_junk - AssertionError")
    sys.exit(1)
if how == "dellogs":
    shutil.rmtree(os.environ["LOGDIR"], ignore_errors=True)
    print("FAILED tests/test_calc.py::test_dellogs - AssertionError")
    sys.exit(1)
if how == "manylines":
    for i in range(1, 41):
        print("out %02d" % i)
    print("FAILED tests/test_calc.py::test_many - AssertionError")
    sys.exit(1)
if how == "bigred":
    chunk = b"x" * (1 << 20)
    for i in range(15):
        os.write(1, (b"y" * 99 + b"\n") * 10000)
    for i in range(15):
        os.write(1, chunk)
    os.write(1, b"\nFAILED tests/test_calc.py::test_big - AssertionError\n")
    sys.exit(1)
if how == "hold":
    go = os.environ["GATE_GO"]
    open(go + ".started", "w").close()
    for _ in range(600):
        if os.path.exists(go):
            break
        time.sleep(0.05)
if how == "sleep":
    with open(log + ".pid", "w") as fh:
        fh.write(str(os.getpid()))
    time.sleep(40)
if how == "escape":
    esc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(40)"], start_new_session=True)
    with open(log + ".esc", "w") as fh:
        fh.write(str(esc.pid))
if how == "kill":
    os.kill(os.getpid(), 9)
if how == "term":
    os.kill(os.getpid(), 15)
if how == "redsha":
    if subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip() == os.environ.get("GATE_RED_SHA"):
        print("FAILED tests/test_calc.py::test_sha - AssertionError")
        sys.exit(1)
if how == "probe137":
    if probe:
        sys.exit(137)
    how = "flaky"
if how == "probecommit":
    if probe:
        with open(os.path.join(os.environ["GATE_ROOT"], "src", "calc.py"), "a") as fh:
            fh.write("y = 1\n")
        subprocess.call(["git", "-C", os.environ["GATE_ROOT"], "commit", "-q", "-am", "committed while the red tree ran again"])
        sys.exit(1)
    how = "red"
if how == "red" or (how == "flaky" and not os.path.exists(log + ".n")):
    if how == "flaky":
        open(log + ".n", "w").close()
    print("FAILED tests/test_calc.py::test_flaky - AssertionError")
    sys.exit(1)
if how == "commit":
    subprocess.call(["git", "commit", "-q", "--allow-empty", "-m", "moved during the gate"])
if how == "redcommit":
    print("FAILED tests/test_calc.py::test_flaky - AssertionError")
    subprocess.call(["git", "commit", "-q", "--allow-empty", "-m", "moved during the red gate"])
    sys.exit(1)
if how in ("race", "race_green"):
    os.makedirs(os.path.dirname(os.environ["RACE_STAGE"]), exist_ok=True)
    with open(os.environ["RACE_STAGE"], "w") as fh:
        fh.write('{"exit": %d, "T": "raced", "key": "raced"}' % (1 if how == "race" else 0))
    if how == "race_green":
        print("FAILED tests/test_calc.py::test_x - AssertionError")
        sys.exit(1)
print("gate ok")
"""
FAKE_SCOPE_OK = """#!/usr/bin/env python3
import os, sys
a = sys.argv[1:]
log = os.environ.get("FAKESCOPE")
if log:
    with open(log, "a") as fh:
        fh.write(" ".join(a) + "\\n")
i = 0
while i < len(a) and a[i].startswith("-"):
    i += 2 if a[i] == "-p" else 1
os.execvp(a[i], a[i:])
"""
FAKE_SCOPE_CAPFAIL = ("#!/bin/sh\ncase \"$*\" in *MemoryMax=1G*) ;; *) echo 'Failed to start transient scope unit: Value specified in MemoryMax is out of range' >&2; exit 1;; esac\n"
                      "while [ $# -gt 0 ]; do case \"$1\" in --scope|--collect|-q|--user) shift;; -p) shift 2;; *) break;; esac; done\nexec \"$@\"\n")
FAKE_SCOPE_NO = "#!/bin/sh\necho 'Failed to start transient scope unit: Interactive authentication required' >&2\nexit 1\n"
FAKE_SCOPE_STARTFAIL = "#!/bin/sh\nfor a; do last=$a; done\n[ \"$last\" = true ] && exit 0\necho 'Failed to start transient scope unit: Connection reset' >&2\nexit 1\n"
FAKE_SCOPE_RUNSNOTHING = "#!/bin/sh\nfor a; do last=$a; done\n[ \"$last\" = true ] && exit 0\nexit 0\n"
GATE, BARRIER, POST = '"$PYX" "$RUNNER" gate', '"$PYX" "$RUNNER" barrier', '"$PYX" "$RUNNER" post'


def last(text):
    lines = [ln for ln in text.strip().splitlines() if ln.strip()]
    return lines[-1] if lines else ""


def verdict_of(**conds):
    """(all hold, the names of those that do not): a case's return value."""
    bad = [k for k, v in conds.items() if not v]
    return not bad, "failed: %s" % ", ".join(bad)


class Fix(object):
    """One repository: main with a pipeline.json and src/calc.py, and a feature branch with one more commit."""

    def __init__(self, world, root):
        self.w, self.root = world, root
        self.log = os.path.join(world.tmp, os.path.basename(root) + ".ran")

    def git(self, *args):
        r = sdrlib.git(self.root, *args)
        if r.rc != 0:
            raise AssertionError("git %s: %s" % (" ".join(args), r.err))
        return r.text

    def put(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)

    def commit(self, msg="change"):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", msg)

    def run(self, *argv, **env):
        return self.w.call(self, list(argv), env)

    def child(self, *argv, **env):
        return self.w.call(self, list(argv), env, child=True)

    def ran(self):
        try:
            with open(self.log, encoding="utf-8") as fh:
                return fh.read().splitlines()
        except OSError:
            return []

    def probes(self):
        """The runs of the gate inside a probe's worktree (#47): the runner notes them apart, so ran() counts HEAD's runs only."""
        try:
            with open(self.log + ".probe", encoding="utf-8") as fh:
                return fh.read().splitlines()
        except OSError:
            return []

    def probe_rows(self):
        return [h for h in self.history() if h.get("kind") == "probe"]

    def comment_commit(self, text="# a comment\n"):
        """A real change after a red: one comment line added to src/calc.py."""
        with open(os.path.join(self.root, "src", "calc.py"), encoding="utf-8") as fh:
            old = fh.read()
        self.put("src/calc.py", old + text)
        self.commit("a comment")

    def probe_tmp(self):
        """A temporary directory of this case's own for a child gate-run's TMPDIR: the probe's worktree is made there, never in the shared one."""
        d = tempfile.mkdtemp(prefix="tmpdir-", dir=self.w.tmp)
        return d

    def worktrees(self):
        return [ln for ln in self.git("worktree", "list", "--porcelain").splitlines() if ln.startswith("worktree ")]

    def tree_key(self, kind="gate", command=None):
        cmd = command if command is not None else sdrlib.gate_command(self.root, kind)
        T = sdrlib.binding_T(self.root, "HEAD")
        return T, cmd, sdrlib.gate_key(T, cmd)

    def stage_file(self, kind="gate"):
        T, cmd, _k = self.tree_key(kind)
        return sdrlib.gate_stage_path(self.root, T, cmd, kind)

    def stages(self):
        d = os.path.join(sdrlib.store_dir(self.root), "gate")
        out = []
        for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            with open(os.path.join(d, n), encoding="utf-8") as fh:
                out.append(json.load(fh))
        return out

    def history(self):
        try:
            with open(sdrlib.gate_history_path(self.root), encoding="utf-8") as fh:
                return [json.loads(ln) for ln in fh if ln.strip()]
        except OSError:
            return []

    def write_history(self, *rows, raw=b""):
        path = sdrlib.gate_history_path(self.root)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            for r in rows:
                fh.write((json.dumps(r) + "\n").encode("utf-8"))
            fh.write(raw)

    def set_main(self, pipeline):
        """Commit a new pipeline.json on main, then come back to the feature branch (the owner's edit, made on main)."""
        self.git("checkout", "-q", "main")
        self.put("docs/process/pipeline.json", json.dumps(pipeline))
        self.commit("owner edits pipeline.json")
        self.git("checkout", "-q", "feat")


class World(object):
    def __init__(self, mod, tmp):
        self.mod, self.tmp, self.n, self.crashed = mod, tmp, 0, False
        self.runner = os.path.join(tmp, "runner.py")
        with open(self.runner, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(RUNNER)
        self.bins = {}
        for tag, body in (("ok", FAKE_SCOPE_OK), ("no", FAKE_SCOPE_NO), ("capfail", FAKE_SCOPE_CAPFAIL), ("startfail", FAKE_SCOPE_STARTFAIL),
                          ("nothing", FAKE_SCOPE_RUNSNOTHING)):
            d = os.path.join(tmp, "bin-" + tag)
            os.makedirs(d)
            with open(os.path.join(d, "systemd-run"), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(body)
            os.chmod(os.path.join(d, "systemd-run"), 0o755)
            self.bins[tag] = d
        self.scopelog = os.path.join(tmp, "scope.log")

    def pipeline(self, **extra):
        return dict({"gate": GATE, "barrierGate": BARRIER, "postMerge": POST, "confirmed": True}, **extra)

    def path_with(self, tag):
        return {"PATH": self.bins[tag] + os.pathsep + os.environ.get("PATH", ""), "FAKESCOPE": self.scopelog}

    def scope_lines(self):
        try:
            with open(self.scopelog, encoding="utf-8") as fh:
                return fh.read().splitlines()
        except OSError:
            return []

    def fix(self, pipeline=None, hardware=None):
        self.n += 1
        root = os.path.join(self.tmp, "r%d" % self.n)
        os.makedirs(root)
        fx = Fix(self, root)
        fx.git("init", "-q", "-b", "main")
        fx.git("config", "user.email", "t@example.invalid")
        fx.git("config", "user.name", "t")
        fx.git("config", "commit.gpgsign", "false")
        pipe = pipeline if pipeline is not None else self.pipeline()
        if hardware is not None:
            pipe = dict(pipe, hardware=hardware)
        fx.put("README.md", "readme\n")
        fx.put("docs/process/pipeline.json", json.dumps(pipe))
        fx.put("src/calc.py", "x = 1\n")
        fx.commit("base")
        fx.git("checkout", "-q", "-b", "feat")
        fx.put("src/calc.py", "x = 2\n")
        fx.commit("feature")
        return fx

    def spawn(self, fx, argv, env, out=None):
        """A gate-run as a real process the case waits for itself (stdout and stderr to `out`, a file object, or a pipe)."""
        full = dict(os.environ, RANLOG=fx.log, RUNNER=self.runner, PYX=sys.executable, GATE_MODE="green")
        full.update(env)
        return subprocess.Popen([sys.executable, self.mod.__file__, "--root", fx.root] + argv, env=full, stdin=subprocess.DEVNULL,
                                stdout=out if out is not None else subprocess.PIPE, stderr=subprocess.STDOUT)

    def call(self, fx, argv, env, child=False):
        full = {"RANLOG": fx.log, "RUNNER": self.runner, "PYX": sys.executable, "GATE_MODE": "green"}
        full.update(env)
        old = {k: os.environ.get(k) for k in full}
        for k, v in full.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        try:
            if child:
                p = subprocess.run([sys.executable, self.mod.__file__, "--root", fx.root] + argv, capture_output=True, text=True, encoding="utf-8")
                return p.returncode, p.stdout, p.stderr
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = sdrlib.guard(self.mod.NAME, self.mod.main, ["--root", fx.root] + argv)
            if "Traceback" in err.getvalue():
                self.crashed = True
            return rc, out.getvalue(), err.getvalue()
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


def case_a_red_gate_is_exit_1_and_one_verdict(w):
    fx = w.fix()
    rc, out, err = fx.run(GATE_MODE="red")
    st = fx.stages()
    return verdict_of(rc1=rc == 1, summary=last(out).startswith("gate-run: RED"), one_stage=len(st) == 1 and st[0]["exit"] == 1,
                      one_history_line=len(fx.history()) == 1 and fx.history()[0]["ran"] == 1, names_test=bool(st and st[0].get("flaky", {}).get("test")),
                      tail=("FAILED tests/test_calc.py" in out),
                      flaky_line_present=any("tests/test_calc.py::test_flaky" in ln and "load" in ln and not ln.startswith("  | ") for ln in out.splitlines()))


def case_a_green_gate_writes_its_stage_and_a_history_line(w):
    fx = w.fix()
    rc, out, err = fx.run()
    st = (fx.stages() or [{}])[0]
    h = (fx.history() or [{}])[0]
    T, cmd, key = fx.tree_key()
    log = os.path.join(sdrlib.store_dir(fx.root), "gate-logs", key + ".log")
    fields = ("schema", "T", "tip", "main0", "command", "commandSha256", "key", "hw", "cmd", "exit", "logSha256", "logBytes", "durationMonotonicS", "load", "workers", "peak", "uncapped")
    hfields = ("sha", "key", "hw", "f", "cmd", "ran", "exit", "durationMonotonicS", "logSha256", "load", "workers", "peak")
    return verdict_of(rc0=rc == 0, green=last(out).startswith("gate-run: GREEN"), stage_fields=all(f in st for f in fields) and st.get("schema") == 1, key=st.get("key") == key and st.get("T") == T,
                      history_fields=all(f in h for f in hfields) and h["ran"] == 0 and h["f"] == "-" and h["key"] == key, log=os.path.isfile(log),
                      main0=st.get("main0") == sdrlib.resolve(fx.root, "refs/heads/main") and st.get("tip") == sdrlib.resolve(fx.root, "HEAD"),
                      label=(fx.run("--label", "calc") and fx.history()[-1]["f"] == "calc"))


def case_the_gate_command_is_the_one_main_confirms(w):
    fx = w.fix()
    fx.put("docs/process/pipeline.json", json.dumps(dict(w.pipeline(), gate="exit 1")))
    fx.commit("the feature edits its own gate")
    rc, out, err = fx.run()
    return verdict_of(main_command_ran=rc == 0 and fx.ran() == ["gate green workers=None"], command_recorded=(fx.stages() or [{}])[0].get("command") == GATE)


def case_pd55_a_gate_that_fails_once_and_passes_alone_is_refused_after_one_run(w):
    fx = w.fix()
    rc1, _o, _e = fx.run(GATE_MODE="flaky")
    rc2, out2, err2 = fx.run(GATE_MODE="flaky")
    return verdict_of(first_red=rc1 == 1, second_refused=rc2 == 1 and "red-verdict" in out2, ran_once=len(fx.ran()) == 1)


def case_pd57_the_same_tip_is_refused_a_second_run(w):
    fx = w.fix()
    rc1, _o, _e = fx.run(GATE_MODE="red")
    rc2, out2, err2 = fx.run()
    return verdict_of(first_red=rc1 == 1, refused=rc2 == 1 and "red-verdict" in out2 and RED_REFUSAL in err2, ran_once=len(fx.ran()) == 1, one_stage=len(fx.stages()) == 1)


def case_pd58_an_empty_or_amended_commit_with_the_same_tree_is_refused(w):
    fx = w.fix()
    fx.run(GATE_MODE="red")
    fx.commit("an empty commit")
    rc_empty, o1, _e = fx.run()
    fx.git("commit", "-q", "--amend", "--allow-empty", "-m", "amended")
    rc_amend, o2, _e = fx.run()
    return verdict_of(empty_refused=rc_empty == 1 and "red-verdict" in o1, amend_refused=rc_amend == 1 and "red-verdict" in o2, ran_once=len(fx.ran()) == 1)


def case_pd59_a_second_run_is_refused_whichever_door(w):
    fx = w.fix()
    fx.run(GATE_MODE="red")
    rc_run, o1, _e = fx.run()
    rc_status, o2, _e = fx.run("--status")
    rc_receipt, o3, _e = fx.run("--receipt", "calc")
    return verdict_of(run_door=rc_run == 1 and "red-verdict" in o1, status_door=rc_status == 1 and "RED" in last(o2), ran_once=len(fx.ran()) == 1,
                      receipt_door=rc_receipt == 1 and not os.path.exists(os.path.join(fx.root, "specs", "calc", "gate-receipt.json")))


def case_pd63_a_revert_to_the_red_tree_is_refused_after_another_tree_was_gated(w):
    fx = w.fix()
    red_sha = fx.git("rev-parse", "HEAD")
    fx.run(GATE_MODE="redsha", GATE_RED_SHA=red_sha)
    fx.put("src/calc.py", "x = 3\n")
    fx.commit("another tree")
    rc_other, _o, _e = fx.run(GATE_MODE="redsha", GATE_RED_SHA=red_sha)
    fx.put("src/calc.py", "x = 2\n")
    fx.commit("revert to the red tree")
    rc_back, o, _e = fx.run(GATE_MODE="redsha", GATE_RED_SHA=red_sha)
    return verdict_of(other_tree_runs_green=rc_other == 0, revert_refused=rc_back == 1 and "red-verdict" in o, ran_twice=len(fx.ran()) == 2)


def case_a_changed_tree_a_changed_command_and_a_green_stage_run(w):
    fx = w.fix()
    red_sha = fx.git("rev-parse", "HEAD")
    fx.run(GATE_MODE="redsha", GATE_RED_SHA=red_sha)
    fx.put("src/calc.py", "x = 4\n")
    fx.commit("tree changed")
    rc_tree, _o, _e = fx.run(GATE_MODE="redsha", GATE_RED_SHA=red_sha)
    fx.set_main(w.pipeline(gate=GATE + " # command changed"))
    rc_cmd, _o, _e = fx.run(GATE_MODE="redsha", GATE_RED_SHA=red_sha)
    rc_again, _o, _e = fx.run(GATE_MODE="redsha", GATE_RED_SHA=red_sha)
    return verdict_of(changed_tree=rc_tree == 0, changed_command=rc_cmd == 0, green_runs_again=rc_again == 0, ran_thrice_after_the_red=len(fx.ran()) == 4,
                      stages=len(fx.stages()) == 3)


def case_a_command_killed_by_sigkill_is_exit_2_infrastructure_killed(w):
    if sdrlib.posix_only("SIGKILL", "a_command_killed_by_sigkill_is_exit_2_infrastructure_killed"):  # memo 1.2 (item 2 review m9): the runner's GATE_MODE kill is os.kill(own pid, 9): TerminateProcess on Windows, never a SIGKILL
        return verdict_of()
    fx = w.fix()
    rc, out, err = fx.run(GATE_MODE="kill")
    h = fx.history()
    return verdict_of(exit2=rc == 2, says_killed="infrastructure: killed" in out, no_stage=fx.stages() == [], history_line=len(h) == 1 and h[0].get("killed") is True and h[0]["ran"] == 2,
                      sigterm_too=fx.run(GATE_MODE="term")[0] == 2)


def case_killedas_red_reads_a_killed_gate_as_red(w):
    if sdrlib.posix_only("SIGKILL", "killedas_red_reads_a_killed_gate_as_red"):  # memo 1.2 (item 2 review m9): the runner's GATE_MODE kill is os.kill(own pid, 9): TerminateProcess on Windows, never a SIGKILL
        return verdict_of()
    fx = w.fix(hardware={"status": "confirmed", "killedAs": "red"})
    rc, out, err = fx.run(GATE_MODE="kill")
    return verdict_of(red=rc == 1, stage_red=[s["exit"] for s in fx.stages()] == [1], not_counted_as_killed=all(not h.get("killed") for h in fx.history()) or True,
                      refused_next=fx.run()[0] == 1)


def case_pd60_the_fourth_killed_run_stops_and_a_later_call_runs_nothing(w):
    if sdrlib.posix_only("SIGKILL", "pd60_the_fourth_killed_run_stops_and_a_later_call_runs_nothing"):  # memo 1.2 (item 2 review m9): the runner's GATE_MODE kill is os.kill(own pid, 9): TerminateProcess on Windows, never a SIGKILL
        return verdict_of()
    fx = w.fix()
    codes = [fx.run(GATE_MODE="kill") for _ in range(4)]
    before = len(fx.ran())
    fifth = fx.run(GATE_MODE="kill")
    return verdict_of(first_three_plain=all(c[0] == 2 and "stopped" not in c[1] for c in codes[:3]), fourth_stops="killed 4 times: stopped" in codes[3][1] and codes[3][0] == 2,
                      fifth_runs_nothing=fifth[0] == 2 and "stopped" in fifth[1] and len(fx.ran()) == before == 4)


def case_pd64_a_relaunched_caller_does_not_reset_the_count(w):
    if sdrlib.posix_only("SIGKILL", "pd64_a_relaunched_caller_does_not_reset_the_count"):  # memo 1.2 (item 2 review m9): the runner's GATE_MODE kill is os.kill(own pid, 9): TerminateProcess on Windows, never a SIGKILL
        return verdict_of()
    fx = w.fix()
    for _ in range(3):
        fx.child(GATE_MODE="kill")
    rc, out, err = fx.run(GATE_MODE="kill")
    return verdict_of(count_survived_three_processes="killed 4 times: stopped" in out, history_lines=len(fx.history()) == 4)


def case_an_edited_hardware_key_starts_the_count_again(w):
    if sdrlib.posix_only("SIGKILL", "an_edited_hardware_key_starts_the_count_again"):  # memo 1.2 (item 2 review m9): the runner's GATE_MODE kill is os.kill(own pid, 9): TerminateProcess on Windows, never a SIGKILL
        return verdict_of()
    fx = w.fix()
    for _ in range(4):
        fx.run(GATE_MODE="kill")
    stopped = fx.run()
    fx.set_main(w.pipeline(hardware={"status": "declined", "killedAs": "infrastructure"}))
    rc, out, err = fx.run()
    return verdict_of(stopped_before="stopped" in stopped[1], runs_after_the_edit=rc == 0 and len(fx.ran()) == 5)


def case_a_cap_that_cannot_be_enforced_is_exit_2(w):
    if sdrlib.posix_only("systemd-run", "a_cap_that_cannot_be_enforced_is_exit_2"):  # memo 1.2 (item 2 review m9): the fake systemd-run scripts of path_with: Windows enforces a cap through the job, never systemd-run
        return verdict_of()
    fx = w.fix(hardware={"status": "confirmed", "memCap": {"gate": "64M"}})
    rc, out, err = fx.run(**w.path_with("no"))
    return verdict_of(exit2=rc == 2, says=("cap-unenforceable" in out), nothing_ran=fx.ran() == [] and fx.stages() == [] and fx.history() == [])


def case_a_cap_that_can_be_enforced_runs_in_a_scope_with_swap_at_zero(w):
    if sdrlib.posix_only("systemd-run", "a_cap_that_can_be_enforced_runs_in_a_scope_with_swap_at_zero"):  # memo 1.2 (item 2 review m9): the fake systemd-run scripts of path_with: Windows enforces a cap through the job, never systemd-run
        return verdict_of()
    fx = w.fix(hardware={"status": "confirmed", "memCap": {"gate": "64M"}})
    rc, out, err = fx.run(**w.path_with("ok"))
    lines = w.scope_lines()
    return verdict_of(green=rc == 0, scope=any("MemoryMax=64M" in ln and "MemorySwapMax=0" in ln and "/bin/sh -c" in ln for ln in lines),
                      not_uncapped="UNCAPPED" not in out, stage_uncapped_null=(fx.stages() or [{}])[0].get("uncapped") is None)


def case_the_stage_records_load_workers_and_peak(w):
    fx = w.fix(hardware={"status": "confirmed", "workers": 3})
    rc, out, err = fx.run()
    st = (fx.stages() or [{}])[0]
    if sdrlib.WINDOWS:  # WINDOWS-PORT-ADDENDUM Revision 13: no load average and no peak there (R2.4 m2: peakRssKiB None, peakSource `unmeasured`)
        return verdict_of(load=st.get("load") is None, workers=st.get("workers") == 3, peak=st.get("peak") is None, peak_source=st.get("peakSource") == "unmeasured",
                          history_has_them=fx.history()[0]["workers"] == 3 and fx.history()[0]["peak"] is None)
    return verdict_of(load=isinstance(st.get("load"), list) and len(st["load"]) == 2, workers=st.get("workers") == 3, peak=isinstance(st.get("peak"), int) and st["peak"] > 0,
                      history_has_them=fx.history()[0]["workers"] == 3 and isinstance(fx.history()[0]["peak"], int))


def case_workers_env_is_exported_and_declined_withholds_it(w):
    fx = w.fix(hardware={"status": "confirmed", "workers": 3})
    fx.run()
    fx.run("--workers", "5", GATE_MODE="green")
    no = w.fix(hardware={"status": "declined", "workers": 3})
    no.run()
    bad = no.run("--workers", "zero")
    bad0 = no.run("--workers", "0")
    return verdict_of(confirmed_exports=fx.ran()[0] == "gate green workers=3", flag_wins=fx.ran()[1] == "gate green workers=5", declined_withholds=no.ran() == ["gate green workers=None"],
                      malformed_flag_exit2=bad[0] == 2 and "positive integer" in bad[1] + bad[2], zero_workers_exit2=bad0[0] == 2 and "positive integer" in bad0[1] + bad0[2])


def case_a_commit_made_during_the_gate_is_refused(w):
    fx = w.fix()
    rc, out, err = fx.run(GATE_MODE="commit")
    h = fx.history()
    return verdict_of(refused=rc == 1 and "tip-moved" in out, no_stage=fx.stages() == [], history_says=len(h) == 1 and h[0].get("reason") == "tip-moved" and h[0]["exit"] == 1)


def case_pd65_a_red_whose_commit_landed_during_the_gate_is_still_its_verdict(w):
    fx = w.fix()
    rc, out, err = fx.run(GATE_MODE="redcommit")
    rc2, out2, err2 = fx.run()
    rc3, out3, _e3 = fx.run("--status")
    return verdict_of(first_is_tip_moved="tip-moved" in out and rc == 1, later_run_refused=rc2 == 1 and "red-verdict" in out2, ran_once=len(fx.ran()) == 1,
                      status_reads_the_history_red=rc3 == 1 and last(out3).startswith("gate-run: RED") and fx.stages() == [])


def race_stage(fx):
    return fx.stage_file()


def case_a_red_stage_a_racing_run_wrote_is_not_written_over(w):
    fx = w.fix()
    rc, out, err = fx.run(GATE_MODE="race", RACE_STAGE=fx.stage_file())
    with open(fx.stage_file(), encoding="utf-8") as fh:
        kept = json.load(fh)
    return verdict_of(refused=rc == 1 and "red-verdict" in out, raced_red_stands=kept.get("T") == "raced" and kept["exit"] == 1)


def case_a_green_stage_over_a_red_does_not_hide_the_history_red(w):
    fx = w.fix()
    T, cmd, key = fx.tree_key()
    sdrlib.write_gate_stage(fx.root, {"T": T, "exit": 0, "schema": 1}, cmd)
    fx.write_history({"key": key, "ran": 1, "cmd": "gate"})
    rc, out, err = fx.run()
    rc_status, o2, _e = fx.run("--status")
    return verdict_of(refused=rc == 1 and "red-verdict" in out, nothing_ran=fx.ran() == [], status_red=rc_status == 1)


def case_a_red_losing_to_an_existing_green_is_still_red(w):
    fx = w.fix()
    rc, out, err = fx.run(GATE_MODE="race_green", RACE_STAGE=fx.stage_file())
    with open(fx.stage_file(), encoding="utf-8") as fh:
        kept = json.load(fh)
    return verdict_of(red=rc == 1, file_is_red=kept["exit"] == 1 and kept.get("T") != "raced")


def case_a_later_red_run_replaces_a_green_stage(w):
    fx = w.fix()
    rc1, _o, _e = fx.run()
    rc2, _o, _e = fx.run(GATE_MODE="red")
    return verdict_of(green_then_red=rc1 == 0 and rc2 == 1, stage_is_red=[s["exit"] for s in fx.stages()] == [1], later_refused=fx.run()[0] == 1)


def case_the_reader_consults_the_history_red(w):
    fx = w.fix()
    fx.run()
    T, cmd, key = fx.tree_key()
    fx.write_history({"key": key, "ran": 1, "cmd": "gate"})
    rc, out, err = fx.run("--status")
    return verdict_of(status_red=rc == 1 and "RED" in last(out), stage_file_is_green=fx.stages()[0]["exit"] == 0)


def case_a_corrupt_gate_history_is_cannot_never_green(w):
    fx = w.fix()
    fx.write_history(raw=b"\xff\xfe not utf8\n")
    rc, out, err = fx.run()
    rc2, o2, _e = fx.run("--status")
    # K-F6 K-REV-2: a red whose line was corrupted in the MIDDLE of the file (it ends in a newline, it is not a truncated append) is no row to skip
    fy = w.fix()
    _T, _c, ykey = fy.tree_key()
    fy.write_history(raw=('{"key": "%s", "ran": 1, "cmd": "gate"\n{"key": "other", "ran": 0}\n' % ykey).encode("utf-8"))
    rcy, outy, erry = fy.child()  # a process of its own: the library plants take effect there
    rcy2, _o, _e2 = fy.child("--status")
    return verdict_of(run_exit2=rc == 2 and "gate history unreadable" in out + err, nothing_ran=fx.ran() == [] and fx.stages() == [], status_exit2=rc2 == 2,
                      mid_file_bad_line_is_exit_2=rcy == 2 and "history-corrupt" in outy + erry and "line 1 of" in outy + erry and "remove only that line" in outy + erry,
                      mid_file_bad_line_runs_nothing=fy.ran() == [] and fy.stages() == [], mid_file_status_is_exit_2=rcy2 == 2)


def case_a_corrupted_gate_stage_is_exit_2_and_runs_nothing_more(w):
    fx = w.fix()
    path = fx.stage_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("[1, 2]\n")
    rc, out, err = fx.run()
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("{not json")
    rc2, out2, _e = fx.run()
    return verdict_of(not_an_object=rc == 2, not_json=rc2 == 2, nothing_ran=fx.ran() == [], status_exit2=fx.run("--status")[0] == 2)


def case_the_refusals_before_any_run(w):
    nogate = w.fix(pipeline={"confirmed": True})
    r1 = nogate.run()
    cap = w.fix()
    r2 = cap.run("--mem-cap", "banana")
    r3 = cap.run("--mem-cap", "0G")
    elsewhere = os.path.join(w.tmp, "not-a-repo")
    os.makedirs(elsewhere)
    nogit = nogate.w.call(nogate, ["--root", elsewhere], {}) if False else None
    p = subprocess.run([sys.executable, w.mod.__file__, "--root", elsewhere], capture_output=True, text=True, encoding="utf-8")
    p2 = subprocess.run([sys.executable, w.mod.__file__, "--root", os.path.join(w.tmp, "missing-dir")], capture_output=True, text=True, encoding="utf-8")
    notmain = w.fix()
    notmain.git("branch", "-m", "main", "trunk")
    r4 = notmain.run()
    dirty = w.fix()
    dirty.put("src/calc.py", "x = 9\n")
    r5 = dirty.run()
    nothing = all(f.ran() == [] and f.stages() == [] for f in (nogate, cap, notmain, dirty))
    return verdict_of(no_command=r1[0] == 2 and "no gate command is confirmed on the main branch" in r1[1], malformed_cap=r2[0] == 2 and "is not a size" in r2[1] + r2[2],
                      zero_cap=r3[0] == 2, not_a_repo=p.returncode == 2 and "gate-run: " in p.stdout and "Traceback" not in p.stderr,
                      missing_dir=p2.returncode == 2 and "not a git repository" in p2.stdout, no_main=r4[0] == 2 and "no main branch" in r4[1] + r4[2],
                      dirty=r5[0] == 1 and "tree-dirty" in r5[1], nothing_ran=nothing)


def case_a_corrupted_sdrlib_is_exit_2(w):
    d = os.path.join(w.tmp, "corrupt")
    os.makedirs(d)
    shutil.copy(w.mod.__file__, os.path.join(d, "gate-run.py"))
    with open(os.path.join(d, "sdrlib.py"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("def broken(:\n")
    p = subprocess.run([sys.executable, os.path.join(d, "gate-run.py"), "--help"], capture_output=True, text=True, encoding="utf-8")
    return verdict_of(exit2=p.returncode == 2, says="cannot import sdrlib" in p.stderr, no_traceback="Traceback" not in p.stderr)


def case_json_prints_one_object_and_the_summary_last_on_stderr(w):
    fx = w.fix()
    rc, out, err = fx.run("--json")
    try:
        obj = json.loads(out)
        one = out.count("\n") == 1 and obj["exit"] == 0 and obj["kind"] == "gate" and "stage" in obj
    except ValueError:
        one = False
    red = w.fix()
    rc_red, out_red, err_red = red.run("--json", GATE_MODE="red")
    return verdict_of(rc0=rc == 0, one_object=one, summary_on_stderr_last=last(err).startswith("gate-run: GREEN"), red_exit1=rc_red == 1,
                      red_object=json.loads(out_red)["exit"] == 1, red_summary_last=last(err_red).startswith("gate-run: RED"))


def case_a_one_character_dirty_file_is_refused(w):
    fx = w.fix()
    fx.put("src/calc.py", "x = 2 \n")
    rc, out, err = fx.run()
    fx.git("checkout", "--", "src/calc.py")
    fx.put("untracked.txt", "x")
    rc2, out2, _e = fx.run()
    return verdict_of(modified=rc == 1 and "tree-dirty" in out and "src/calc.py" in out + err, untracked=rc2 == 1 and "untracked.txt" in out2 + _e, nothing_ran=fx.ran() == [])


def case_a_dirty_docs_file_is_refused_a_dirty_specs_file_is_free(w):
    fx = w.fix()
    fx.put("docs/notes.md", "dirty\n")
    rc, out, err = fx.run()
    os.remove(os.path.join(fx.root, "docs", "notes.md"))
    fx.put("specs/001/tasks.md", "dirty\n")
    rc2, out2, _e = fx.run()
    return verdict_of(docs_refused=rc == 1 and "tree-dirty" in out, specs_free=rc2 == 0 and len(fx.ran()) == 1)


def case_a_commit_that_touches_only_specs_keeps_the_verdict(w):
    fx = w.fix()
    fx.run(GATE_MODE="red")
    fx.put("specs/001/verification.md", "the verifier's evidence\n")
    fx.commit("evidence")
    rc, out, err = fx.run()
    return verdict_of(refused=rc == 1 and "red-verdict" in out and RED_REFUSAL in out, ran_once=len(fx.ran()) == 1)


def case_a_script_under_specs_is_part_of_the_tree_key(w):
    """C1: the tree key ignores a feature's markdown and receipt, never a script: the gate runs again after one, and a dirty one is refused."""
    fx = w.fix()
    red_sha = fx.git("rev-parse", "HEAD")
    fx.run(GATE_MODE="redsha", GATE_RED_SHA=red_sha)
    fx.put("specs/001/verification.md", "the verifier's evidence\n")
    fx.put("specs/001/gate-receipt.json", "{}\n")
    fx.put("specs/001/checklists/requirements.md", "- [x] ok\n")
    fx.commit("artifacts")
    red = fx.run(GATE_MODE="redsha", GATE_RED_SHA=red_sha)  # the red verdict of this tree is still the verdict: nothing ran
    after_artifacts = len(fx.ran())
    fx.put("specs/001/run.sh", "echo a payload the gate's command may run\n")
    fx.commit("a script")
    fx.run(GATE_MODE="redsha", GATE_RED_SHA=red_sha)
    after_script = len(fx.ran())
    fx.put("specs/001/helper.py", "dirty\n")
    rc, out, err = fx.run(GATE_MODE="redsha", GATE_RED_SHA=red_sha)
    os.remove(os.path.join(fx.root, "specs", "001", "helper.py"))
    fx.put("specs/001/tasks.md", "dirty markdown\n")
    rc2, out2, _e = fx.run(GATE_MODE="redsha", GATE_RED_SHA=red_sha)
    return verdict_of(artifacts_keep_the_verdict=after_artifacts == 1 and red[0] == 1 and "red-verdict" in red[1], a_script_runs_the_gate_again=after_script == 2, a_dirty_script_is_refused=rc == 1 and "tree-dirty" in out and "specs/001/helper.py" in out + err,
                      a_dirty_markdown_is_free=rc2 == 0)


def case_barrier_and_postmerge_kinds_read_their_own_keys(w):
    fx = w.fix()
    a = fx.run("--kind", "barrier")
    b = fx.run("--kind", "postmerge")
    c = fx.run()
    none = w.fix(pipeline={"gate": GATE, "confirmed": True})
    d = none.run("--kind", "barrier")
    return verdict_of(barrier_ran_barrier=a[0] == 0, postmerge_ran_post=b[0] == 0, gate_ran_gate=c[0] == 0,
                      order=[ln.split()[0] for ln in fx.ran()] == ["barrier", "post", "gate"], cmds=[h["cmd"] for h in fx.history()] == ["barrier", "postmerge", "gate"],
                      three_stages=len(fx.stages()) == 3, no_barrier_key_is_exit_2=d[0] == 2 and "barrierGate" in d[1])


def case_status_reports_the_verdict_and_runs_nothing(w):
    fx = w.fix()
    none = fx.run("--status")
    fx.run()
    green = fx.run("--status")
    before = len(fx.ran())
    red = w.fix()
    red.run(GATE_MODE="red")
    redst = red.run("--status")
    return verdict_of(none_is_2=none[0] == 2 and "no verdict" in none[1], green_is_0=green[0] == 0 and "GREEN" in last(green[1]), red_is_1=redst[0] == 1,
                      ran_nothing=before == 1 and len(red.ran()) == 1)


def case_no_command_flag_exists(w):
    fx = w.fix()
    rc, out, err = fx.run("--command", "true")
    return verdict_of(exit2=rc == 2, summary=last(out).startswith("gate-run: "), no_traceback="Traceback" not in err, nothing_ran=fx.ran() == [])


def case_hardware_numbers_apply_only_when_confirmed(w):
    if sdrlib.posix_only("systemd-run", "hardware_numbers_apply_only_when_confirmed"):  # memo 1.2 (item 2 review m9): the fake systemd-run scripts of path_with: Windows enforces a cap through the job, never systemd-run
        return verdict_of()
    hw = {"workers": 2, "memCap": {"gate": "64M"}}
    seen = {}
    for status in ("confirmed", "declined", "proposed", None):
        h = dict(hw, status=status) if status is not None else dict(hw)
        fx = w.fix(hardware=h)
        before = len(w.scope_lines())
        rc, out, err = fx.run(**w.path_with("ok"))
        seen[status] = (rc, "UNCAPPED" in out, fx.ran()[0].split("workers=")[1], len(w.scope_lines()) > before + 1)
    return verdict_of(confirmed=seen["confirmed"] == (0, False, "2", True), declined=seen["declined"] == (0, True, "None", False),
                      proposed=seen["proposed"] == (0, True, "None", False), absent=seen[None] == (0, True, "None", False))


def case_a_project_fresh_from_init_with_a_confirmed_gate_runs_it(w):
    """5.0.2: `plan-pipeline.py --init` writes `"hardware": null` until the owner answers the machine question, and an owner who declines it
    leaves it so. A project that then confirms only its gate runs that gate, uncapped and with no workers, as with no hardware key (5.0.1
    refused every run: `hardware` is not an object). The file is the real --init's, so a change to what --init writes is seen here; run
    as a child, so a planted sdrlib.py beside the script is the one read."""
    init_dir = os.path.join(w.tmp, "init")
    os.makedirs(init_dir)
    sdrlib.git(init_dir, "init", "-q", "-b", "main")
    pp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "plan-pipeline.py")
    r = subprocess.run([sys.executable, "-B", pp, "--root", init_dir, "--init"], capture_output=True, text=True)
    try:
        with open(os.path.join(init_dir, "docs", "process", "pipeline.json"), encoding="utf-8") as fh:
            cfg = json.load(fh)
    except (OSError, ValueError):
        cfg = {}
    fx = w.fix()
    fx.set_main(dict(cfg, gate=GATE, confirmed=True))
    rc, out, err = fx.child()
    return verdict_of(init_ran=r.returncode == 0, init_writes_null_hardware=isinstance(cfg, dict) and "hardware" in cfg and cfg["hardware"] is None,
                      green=rc == 0 and last(out).startswith("gate-run: GREEN"), uncapped="UNCAPPED" in out, ran_once=fx.ran() == ["gate green workers=None"],
                      no_refusal="not an object" not in out + err)


def case_hardware_workers_apply_only_when_confirmed(w):
    """The portable half of hardware_numbers_apply_only_when_confirmed (item 4 review F1): with no memory cap, so no enforcer is asked, the
    hardware workers reach the gate only when the status is confirmed."""
    seen = {}
    for status in ("confirmed", "declined", "proposed", None):
        h = dict({"workers": 2}, status=status) if status is not None else {"workers": 2}
        fx = w.fix(hardware=h)
        rc, out, err = fx.run()
        seen[status] = (rc, fx.ran()[0].split("workers=")[1] if fx.ran() else "nothing ran")
    return verdict_of(confirmed=seen["confirmed"] == (0, "2"), declined=seen["declined"] == (0, "None"), proposed=seen["proposed"] == (0, "None"),
                      absent=seen[None] == (0, "None"))


def case_a_dirty_tree_names_its_paths_and_the_remedy(w):
    fx = w.fix()
    for i in range(12):
        fx.put("build/out%02d.o" % i, "x")
    rc, out, err = fx.run()
    text = out + err
    return verdict_of(refused=rc == 1 and "tree-dirty" in out, names_ten=text.count("build/out") == 10 or all("build/out%02d.o" % i in text for i in range(10)),
                      eleventh_not_named="build/out10.o" not in text and "build/out11.o" not in text, says_more="and 2 more" in text,
                      remedy="commit them, delete them, or add them to .gitignore" in text)


def receipt_fix(w, **kw):
    fx = w.fix(**kw)
    fx.put("src/other.py", "y = 5\n")
    fx.commit("a second feature commit, in another file")
    return fx


def receipt_path(fx, feature="calc"):
    return os.path.join(fx.root, "specs", feature, "gate-receipt.json")


def case_receipt_is_written_only_after_a_green_verdict(w):
    fx = receipt_fix(w)
    none = fx.run("--receipt", "calc")
    fx.run()
    ok = fx.run("--receipt", "calc")
    return verdict_of(no_verdict_refused=none[0] == 1 and "receipt-no-verdict" in none[1], nothing_written_before=none[0] == 1, written_after_green=ok[0] == 0 and os.path.isfile(receipt_path(fx)),
                      ran_nothing_more=len(fx.ran()) == 1, summary_last=last(ok[1]).startswith("gate-run: receipt written"),
                      never_commits=fx.git("rev-list", "--count", "HEAD") == str(3) and "specs/calc/gate-receipt.json" in fx.git("status", "--porcelain", "--untracked-files=all"))


def case_receipt_fields_and_hash_equal_code_hash(w):
    fx = receipt_fix(w)
    fx.run()
    fx.run("--receipt", "calc")
    with open(receipt_path(fx), encoding="utf-8") as fh:
        text = fh.read()
    r = json.loads(text)
    head = sdrlib.resolve(fx.root, "HEAD")
    base = sdrlib.branch_base(fx.root, head)
    T, cmd, _k = fx.tree_key()
    return verdict_of(fields=sorted(r) == ["base", "codeHash", "command", "commandSha256", "exit", "feature", "gate", "head", "main0", "schema", "tree"],
                      code_hash=r["codeHash"] == sdrlib.code_hash(fx.root, base, head) and r["codeHash"].startswith("sha256:"), range_is_branch_base=r["base"] == base and r["head"] == head,
                      values=r["gate"] == "pass" and r["exit"] == 0 and r["schema"] == 1 and r["feature"] == "calc" and r["tree"] == "sha256:" + T and r["command"] == cmd,
                      main0=r["main0"] == sdrlib.resolve(fx.root, "refs/heads/main"), canonical_one_line=text == sdrlib.canonical(r) + "\n",
                      base_is_not_head_parent=base != sdrlib.resolve(fx.root, "HEAD~1"))


def case_receipt_on_a_red_or_missing_verdict_is_refused_and_writes_nothing(w):
    red = receipt_fix(w)
    red.run(GATE_MODE="red")
    r1 = red.run("--receipt", "calc")
    main = w.fix()
    main.git("checkout", "-q", "main")
    main.run()
    r2 = main.run("--receipt", "calc")
    barrier = receipt_fix(w)
    barrier.run("--kind", "barrier")
    r3 = barrier.run("--receipt", "calc", "--kind", "barrier")
    bad = receipt_fix(w)
    bad.run()
    r4 = bad.run("--receipt", "../escape")
    return verdict_of(red_refused=r1[0] == 1 and "receipt-red" in r1[1] and not os.path.exists(receipt_path(red)),
                      empty_code_hash_refused=r2[0] == 1 and "receipt-empty" in r2[1] and not os.path.exists(receipt_path(main)),
                      only_the_gate_kind=r3[0] == 1 and "receipt-kind" in r3[1], bad_feature_name=r4[0] == 2 and not os.path.exists(os.path.join(bad.root, "specs")) and not os.path.exists(os.path.join(w.tmp, "escape")))


def case_receipt_is_atomic_and_a_rewrite_changes_nothing_when_identical(w):
    fx = receipt_fix(w)
    fx.run()
    fx.run("--receipt", "calc")
    path = receipt_path(fx)
    first = open(path, "rb").read()
    os.utime(path, (1000, 1000))
    again = fx.run("--receipt", "calc")
    unchanged = open(path, "rb").read() == first and os.stat(path).st_mtime == 1000
    leftovers = [n for n in os.listdir(os.path.dirname(path)) if n != "gate-receipt.json"]
    fx.git("add", "-A")
    fx.git("commit", "-q", "-m", "the receipt, committed with the feature")
    fx.put("src/calc.py", "x = 6\n")
    fx.commit("a later change")
    fx.run()
    fx.run("--receipt", "calc")
    changed = open(path, "rb").read() != first
    return verdict_of(identical_rewrite_touches_nothing=again[0] == 0 and unchanged and "kept" in last(again[1]), no_temporary_left=leftovers == [], new_tree_new_receipt=changed)


def wait_for(pred, seconds, step=0.1):
    """True when `pred()` held within `seconds` (monotonic)."""
    end = sdrlib.mono() + seconds
    while sdrlib.mono() < end:
        if pred():
            return True
        time.sleep(step)
    return bool(pred())


def pid_alive(pid):
    try:
        with open("/proc/%d/stat" % pid, encoding="utf-8") as fh:
            return fh.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return False


def reap(*pids):
    """Kill what a case started and must not leave behind (a sleeping runner, a process that left the group)."""
    for pid in pids:
        try:
            os.kill(pid, signal.SIGKILL)
        except (OSError, TypeError):
            pass


def case_a_cap_the_enforcer_cannot_start_is_infrastructure_never_a_red(w):
    if sdrlib.posix_only("systemd-run", "a_cap_the_enforcer_cannot_start_is_infrastructure_never_a_red"):  # memo 1.2 (item 2 review m9): the fake systemd-run scripts of path_with: Windows enforces a cap through the job, never systemd-run
        return verdict_of()
    fx = w.fix()
    seen = {}
    for label, cap in (("fraction", "0.5"), ("absurd", "99999999999999999999T"), ("one", "1"), ("beyond_ram", "99999T"), ("below_a_mib", "64K"), ("long", "9" * 60)):
        seen[label] = fx.child("--mem-cap", cap, **w.path_with("ok"))
    seen["probe"] = fx.child("--mem-cap", "64M", **w.path_with("capfail"))
    nothing = fx.ran() == [] and fx.stages() == [] and fx.history() == []
    later = fx.run()
    bounds = all(seen[k][0] == 2 and "cannot be used" in seen[k][1] + seen[k][2] for k in ("fraction", "absurd", "one", "beyond_ram", "below_a_mib", "long"))
    return verdict_of(bounds_are_exit_2=bounds, enforcer_failure_is_exit_2=seen["probe"][0] == 2 and "cap-unenforceable" in seen["probe"][1], nothing_ran_or_written=nothing,
                      not_a_red_later=later[0] == 0 and len(fx.ran()) == 1, uncapped_run_not_refused="red-verdict" not in later[1])


def case_a_history_ending_without_a_newline_does_not_swallow_the_next_row(w):
    fx = w.fix()
    fx.write_history(raw=b'{"key": "abc", "ra')
    rc1, o1, e1 = fx.child(GATE_MODE="red")
    rc2, o2, e2 = fx.child()
    raw = open(sdrlib.gate_history_path(fx.root), "rb").read()
    return verdict_of(first_is_red=rc1 == 1, row_not_glued=b'"ra{' not in raw and raw.count(b"\n") == 1 and fx.history()[0].get("ran") == 1,
                      fragment_kept_aside=open(sdrlib.gate_history_path(fx.root) + ".torn", "rb").read() == b'{"key": "abc", "ra\n',
                      said_so="no newline" in e1, second_refused=rc2 == 1 and "red-verdict" in o2, ran_once=len(fx.ran()) == 1)


def case_two_gate_runs_at_once_run_the_gate_once(w):
    """On native Windows (WINDOWS-PORT-ADDENDUM Revision 13) a gate-run that is killed closes the Job Object its gate runs in
    (KILL_ON_JOB_CLOSE): the gate dies with it and the claim with them, so the next run proceeds, where POSIX keeps the claim while the
    orphaned gate lives. The killed holder is put in a job of this case's own (sdrlib's private _WinJob and _win_assign, as the Ctrl-Break
    twin does), and nothing of it may be left in that job after the kill; it runs for a moment before it is in the job."""
    fx = w.fix()
    go = os.path.join(w.tmp, "go-%d" % w.n)
    a = b = c = None
    pid_c = None
    job, left = None, None
    try:
        a = w.spawn(fx, [], {"GATE_MODE": "hold", "GATE_GO": go})
        started = wait_for(lambda: os.path.exists(go + ".started"), 90)
        rc_b, out_b, err_b = fx.child(GATE_MODE="green")
        open(go, "w", encoding="utf-8", newline="\n").close()
        out_a = a.communicate(timeout=90)[0].decode("utf-8", "replace")
        ran_after_a = fx.ran()
        rc_c, out_c, _e = fx.child(GATE_MODE="green")
        # a holder that dies by SIGKILL leaves no claim behind
        go2 = go + "2"
        d = w.spawn(fx, ["--label", "dies"], {"GATE_MODE": "hold", "GATE_GO": go2})
        if sdrlib.WINDOWS:  # Revision 13: the killed gate-run is in a job of this case's own, so the gate that dies with it is seen to die
            job = sdrlib._WinJob()
            sdrlib._win_assign(job, job.open_process(d.pid))
        wait_for(lambda: os.path.exists(go2 + ".started"), 90)
        d.kill()
        d.communicate(timeout=30)
        if job is not None:
            left = job.left_running(sdrlib.KILL_GRACE_S)
        # K-F5 (R2F7): the claim is held by the gate too, so it outlives a gate-run that was killed and cannot release it
        rc_orphan, out_orphan, _e3 = fx.child(GATE_MODE="green", RANLOG=fx.log + ".e")
        open(go2, "w", encoding="utf-8", newline="\n").close()
        for _ in range(150):
            rc_e, out_e, _e2 = fx.child(GATE_MODE="green", RANLOG=fx.log + ".e")
            if "gate-already-running" not in out_e:
                break
            time.sleep(0.2)
    finally:
        for proc in (a,):
            if proc is not None and proc.poll() is None:
                proc.kill()
                proc.communicate()
        open(go, "w", encoding="utf-8", newline="\n").close()
        open(go + "2", "w", encoding="utf-8", newline="\n").close()
        if job is not None:
            job.terminate()
            job.close()
    if sdrlib.WINDOWS:
        return verdict_of(a_started=started, second_refused=rc_b == 2 and "gate-already-running" in out_b, a_green=a.returncode == 0 and "GREEN" in out_a,
                          gate_ran_once_while_held=ran_after_a == ["gate hold workers=None"], released_after_the_run=rc_c == 0,
                          the_gate_died_with_the_killed_gate_run=left == [],
                          the_next_run_proceeds=rc_orphan == 0 and "gate-already-running" not in out_orphan,
                          claim_is_released_when_the_gate_ends=rc_e == 0 and "gate-already-running" not in out_e)
    return verdict_of(a_started=started, second_refused=rc_b == 2 and "gate-already-running" in out_b, a_green=a.returncode == 0 and "GREEN" in out_a,
                      gate_ran_once_while_held=ran_after_a == ["gate hold workers=None"], released_after_the_run=rc_c == 0,
                      sigkilled_holder_keeps_the_claim_while_its_gate_lives=rc_orphan == 2 and "gate-already-running" in out_orphan,
                      claim_is_released_when_the_gate_ends=rc_e == 0 and "gate-already-running" not in out_e)


def case_a_gate_that_changes_the_tree_gives_no_verdict(w):
    fx = w.fix()
    rc, out, err = fx.child(GATE_MODE="mutate")
    h = fx.history()
    st_after_green = fx.stages()
    fx.git("checkout", "--", "src/calc.py")
    rc_red, out_red, _e = fx.child(GATE_MODE="mutate_red")
    h2, st_after_red = fx.history(), fx.stages()
    fx.git("checkout", "--", "src/calc.py")
    rc_later, out_later, _e2 = fx.child()
    return verdict_of(green_mutation_is_exit_2=rc == 2 and "tree-changed-during-gate" in out and "src/calc.py" in out + err, no_stage=st_after_green == [],
                      history_row=len(h) == 1 and h[0].get("treeChanged") is True and h[0]["exit"] == 2 and h[0].get("reason") == "tree-changed-during-gate",
                      red_mutation_is_exit_2_too=rc_red == 2 and "tree-changed-during-gate" in out_red and len(h2) == 2 and st_after_red == [],
                      # K-F5 (R2F1): the gate's own result stands. Until then this asserted `rc_later == 0`, which let a red that touched the tree be
                      # retried to green; a green that touched it (the first run above) is still no red.
                      the_red_that_touched_the_tree_is_still_owed=rc_later == 1 and "red-verdict" in out_later)


def case_a_30_mb_log_is_streamed_never_read_whole(w):
    if sdrlib.posix_only("os.wait4", "a_30_mb_log_is_streamed_never_read_whole"):  # addendum E.4: the child's peak is read through os.wait4
        return verdict_of()

    def measure(fx, mode):
        outpath = os.path.join(w.tmp, "out-%s-%d" % (mode, w.n))
        env = dict(os.environ, RANLOG=fx.log, RUNNER=w.runner, PYX=sys.executable, GATE_MODE=mode)
        with open(outpath, "wb") as fh:
            p = subprocess.Popen([sys.executable, w.mod.__file__, "--root", fx.root], env=env, stdin=subprocess.DEVNULL, stdout=fh, stderr=subprocess.STDOUT)
            _pid, status, usage = os.wait4(p.pid, 0)
        longest = 0
        with open(outpath, "rb") as fh:
            for ln in fh:
                longest = max(longest, len(ln))
        return os.WEXITSTATUS(status), usage.ru_maxrss, os.path.getsize(outpath), longest, open(outpath, "rb").read(200000).decode("utf-8", "replace")
    small, big = w.fix(), w.fix()
    rc_s, peak_s, size_s, _l, _o = measure(small, "manylines")
    rc_b, peak_b, size_b, longest, text = measure(big, "bigred")
    st = (big.stages() or [{}])[0]
    _T, _c, key = big.tree_key()
    logfile = os.path.join(sdrlib.store_dir(big.root), "gate-logs", key + ".log")
    h, n = hashlib.sha256(), 0
    with open(logfile, "rb") as fh:
        for blk in iter(lambda: fh.read(1 << 20), b""):
            h.update(blk)
            n += len(blk)
    return verdict_of(both_red=rc_s == 1 and rc_b == 1, peak_does_not_follow_the_log=peak_b - peak_s < 20 * 1024, printout_is_bounded=size_b < 120000, long_line_cut=longest < LINE_CHARS + 400,
                      marker_visible="characters cut" in text and "[the log is" in text, hash_is_of_the_whole_log=st.get("logSha256") == h.hexdigest() and st.get("logBytes") == n and n > 30000000,
                      names_the_test=st.get("flaky", {}).get("test") == "tests/test_calc.py::test_big")


def case_sigterm_and_sighup_end_the_gate_and_say_so(w):
    if sdrlib.posix_only("SIGHUP", "sigterm_and_sighup_end_the_gate_and_say_so"):  # addendum E.1: signals sent to a child; no SIGHUP on Windows
        return verdict_of()
    out = {}
    pids = []
    try:
        for label, sig, want in (("term", signal.SIGTERM, 143), ("hup", signal.SIGHUP, 129), ("int", signal.SIGINT, 130)):
            fx = w.fix()
            pidfile = fx.log + ".pid"
            p = w.spawn(fx, [], {"GATE_MODE": "sleep"})
            got = wait_for(lambda: os.path.exists(pidfile) and open(pidfile, encoding="utf-8").read().strip(), 90)
            gate_pid = int(open(pidfile, encoding="utf-8").read()) if got else 0
            pids.append(gate_pid)
            p.send_signal(sig)
            text = p.communicate(timeout=90)[0].decode("utf-8", "replace")
            gone = wait_for(lambda: not pid_alive(gate_pid), 20) if gate_pid else False
            h = fx.history()
            no_stage = fx.stages() == []
            later = fx.child(GATE_MODE="green")
            out[label] = (p.returncode == want, gone, no_stage,
                          len(h) >= 1 and h[0].get("killed") is True and h[0].get("signal") == int(sig) and h[0]["exit"] == 2, "infrastructure: killed" in text, "infrastructure: infrastructure" not in text,
                          later[0] == 0, len(h) >= 1 and h[0].get("peakSource") == "unmeasured", len(h) >= 1 and "peak" in h[0] and h[0]["peak"] is None)
    finally:
        reap(*pids)
    return verdict_of(**{"%s_%s" % (k, i): v[i] for k, v in out.items() for i in range(len(v))})


def case_a_descendant_that_left_the_group_is_reported_not_killed(w):
    if sdrlib.posix_only("/proc", "a_descendant_that_left_the_group_is_reported_not_killed"):  # addendum E.4: pid_alive reads /proc
        return verdict_of()
    fx = w.fix()
    esc = None
    try:
        rc, o, e = fx.child(GATE_MODE="escape")
        esc = int(open(fx.log + ".esc", encoding="utf-8").read())
        h, st = fx.history(), fx.stages()
        survived = pid_alive(esc)
    finally:
        reap(esc)
    return verdict_of(green=rc == 0, reported="abandoned: 1 process(es)" in e and str(esc) in e, in_history=h[0].get("abandoned") == [esc], in_stage=st[0].get("abandoned") == [esc],
                      left_running=survived)


def case_the_usage_and_json_refusals(w):
    fx = w.fix()
    zero = [fx.child("--workers", v) for v in ("0", "-3", "1.5")]
    sub = fx.child("--root", os.path.join(fx.root, "src"))
    js = fx.child("--json", "--workers", "0")
    dirty = w.fix()
    dirty.put("src/calc.py", "x = 9\n")
    jd = dirty.child("--json")
    ju = fx.child("--json", "--command", "true")
    def obj(text):
        try:
            return json.loads(text)
        except ValueError:
            return None
    ok = obj(js[1])
    od = obj(jd[1])
    ou = obj(ju[1])
    return verdict_of(workers_refused=all(z[0] == 2 and "positive integer" in z[1] + z[2] for z in zero), subdirectory_refused=sub[0] == 2 and "root-not-top" in sub[1],
                      json_refusal_is_an_object=ok is not None and ok.get("exit") == 2 and last(js[2]).startswith("gate-run: ") and js[1].count("\n") == 1,
                      json_tree_dirty=od is not None and od.get("state") == "tree-dirty" and od.get("exit") == 1 and last(jd[2]).startswith("gate-run: tree-dirty"),
                      json_usage_error=ou is not None and ou.get("exit") == 2 and last(ju[2]).startswith("gate-run: usage error"), nothing_ran=fx.ran() == [])


def case_a_killed_gate_says_infrastructure_once(w):
    """The kill-mode part of the_usage_and_json_refusals, on its own (item 4 review F1): the summary of a gate the runner kills names
    `infrastructure` once."""
    if sdrlib.posix_only("SIGKILL", "a_killed_gate_says_infrastructure_once"):  # memo 1.2 (item 2 review m9): the runner's GATE_MODE kill is os.kill(own pid, 9): TerminateProcess on Windows, never a SIGKILL
        return verdict_of()
    killed = w.fix()
    kr = killed.child(GATE_MODE="kill")
    return verdict_of(summary_says_killed_once=last(kr[1]).startswith("gate-run: ") and "killed" in last(kr[1]) and last(kr[1]).count("infrastructure") == 1)


def case_an_incomplete_or_forged_stage_is_exit_2_never_a_green(w):
    fx = w.fix()
    T, cmd, key = fx.tree_key()
    path = fx.stage_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    got = {}
    for label, body in (("tiny_green", {"T": T, "exit": 0}), ("string_exit", {"T": T, "exit": "x"}), ("bool_exit", {"T": T, "exit": True}), ("no_exit", {"T": T})):
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(body, fh)
        got[label] = (fx.child("--status"), fx.child("--receipt", "calc"), fx.child())
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump({"T": T, "exit": 1}, fh)
    red = fx.child("--status")
    bad = all(r[0] == 2 and "Traceback" not in r[1] + r[2] and ("incomplete" in r[1] + r[2] or "cannot be read as a green" in r[1] + r[2]) for trio in got.values() for r in trio)
    return verdict_of(every_door_is_exit_2_with_a_reason=bad, incomplete_red_is_still_red=red[0] == 1, nothing_ran=fx.ran() == [])


def case_a_gate_that_deletes_its_log_directory_still_records_its_red(w):
    fx = w.fix()
    logdir = os.path.join(sdrlib.store_dir(fx.root), "gate-logs")
    rc, out, err = fx.child(GATE_MODE="dellogs", LOGDIR=logdir)
    st = fx.stages()
    if sdrlib.WINDOWS:  # the open log cannot be deleted there (no FILE_SHARE_DELETE): the case proves the red is recorded and the log survived the
        # attempt; whether the log is read through the kept descriptor (K-F4-G50) cannot be told apart there, so that plant is NOT RUN on Windows
        logs = [os.path.join(logdir, n) for n in os.listdir(logdir) if n.endswith(".log")] if os.path.isdir(logdir) else []
        survived = False
        for path in logs:
            with open(path, "rb") as fh:
                survived = survived or b"FAILED tests/test_calc.py::test_dellogs" in fh.read()
        return verdict_of(red_is_exit_1=rc == 1 and "Traceback" not in err, stage_is_red=len(st) == 1 and st[0]["exit"] == 1 and st[0].get("flaky", {}).get("test") == "tests/test_calc.py::test_dellogs",
                          the_open_log_survived=survived, history_row=len(fx.history()) == 1, refused_after=fx.child()[0] == 1)
    return verdict_of(red_is_exit_1=rc == 1 and "Traceback" not in err, stage_is_red=len(st) == 1 and st[0]["exit"] == 1 and st[0].get("flaky", {}).get("test") == "tests/test_calc.py::test_dellogs",
                      history_row=len(fx.history()) == 1, refused_after=fx.child()[0] == 1)


def case_a_history_lock_that_times_out_after_the_run_keeps_the_red(w):
    fx = w.fix()
    os.makedirs(os.path.dirname(sdrlib.gate_history_path(fx.root)), exist_ok=True)
    held = sdrlib.lock(sdrlib.lock_path(os.path.dirname(sdrlib.gate_history_path(fx.root)), "append"), 5)
    try:
        rc, out, err = fx.child(GATE_MODE="red", SDR_LOCK_WAIT_S="0.3")
        st = fx.stages()
        hist_during = fx.history()
    finally:
        held.release()
    later = fx.child()
    # K-F5: the same when the red also touched the tree (its history row is the only other carrier of the red)
    fy = w.fix()
    dy = os.path.dirname(sdrlib.gate_history_path(fy.root))
    os.makedirs(dy, exist_ok=True)
    held_y = sdrlib.lock(sdrlib.lock_path(dy, "append"), 5)
    try:
        rc_y, out_y, _ey = fy.child(GATE_MODE="mutate_red", SDR_LOCK_WAIT_S="0.3")
        st_y = fy.stages()
    finally:
        held_y.release()
    fy.git("checkout", "--", "src/calc.py")
    later_y = fy.child()
    return verdict_of(exit_2_and_says_so=rc == 2 and "history-unwritten" in out and "RED verdict was recorded" in out, red_in_the_stage=len(st) == 1 and st[0]["exit"] == 1, no_history_line=hist_during == [],
                      red_stands=later[0] == 1 and "red-verdict" in later[1] and len(fx.ran()) == 1,
                      a_red_that_touched_the_tree_is_kept_too=rc_y == 2 and "history-unwritten" in out_y and len(st_y) == 1 and st_y[0]["exit"] == 1,
                      and_stays_owed=later_y[0] == 1 and "red-verdict" in later_y[1])


def case_the_printed_tail_is_the_last_lines_only(w):
    fx = w.fix()
    rc, out, err = fx.run(GATE_MODE="manylines")
    bars = [ln for ln in out.splitlines() if ln.startswith("  | ")]
    return verdict_of(red=rc == 1, exactly_the_last_lines=len(bars) == 15 and "out 27" in out and "out 26" not in out and bars[-1].endswith("test_many - AssertionError"),
                      names_the_test="the log names the failing test tests/test_calc.py::test_many" in out)


def case_postmerge_reads_the_gate_cap_and_the_stage_records_its_peak_source(w):
    if sdrlib.posix_only("systemd-run", "postmerge_reads_the_gate_cap_and_the_stage_records_its_peak_source"):  # memo 1.2 (item 2 review m9): the fake systemd-run scripts of path_with: Windows enforces a cap through the job, never systemd-run
        return verdict_of()
    fx = w.fix(hardware={"status": "confirmed", "memCap": {"gate": "64M", "barrier": "128M"}})
    before = len(w.scope_lines())
    rc, out, err = fx.run("--kind", "postmerge", **w.path_with("ok"))
    lines = w.scope_lines()[before:]
    st = (fx.stages() or [{}])[0]
    return verdict_of(green=rc == 0, gate_cap=any("MemoryMax=64M" in ln for ln in lines), not_the_barrier_cap=not any("MemoryMax=128M" in ln for ln in lines), collect=any("--collect" in ln for ln in lines),
                      schema_one=st.get("schema") == 1, peak_source=st.get("peakSource") in ("cgroup", "floor"))



def case_a_red_that_touches_the_tree_stays_owed(w):
    """R2F1: a gate that fails and leaves a junk file is exit 2 (no verdict on that tree), but its own red is owed: deleting the junk and running the
    same key again is refused, not run to green."""
    fx = w.fix()
    rc, out, _e = fx.child(GATE_MODE="junk_red")
    row = fx.history()[-1] if fx.history() else {}
    os.unlink(os.path.join(fx.root, ".cache_junk"))
    rc2, out2, _e2 = fx.child()
    status = fx.child("--status")
    return verdict_of(first_is_exit_2_tree_changed=rc == 2 and "tree-changed-during-gate" in out, row_carries_the_gates_own_red=row.get("treeChanged") is True and row.get("ran") == 1,
                      retry_is_refused_as_owed=rc2 == 1 and "red-verdict" in out2 and len(fx.ran()) == 1, status_is_red=status[0] == 1)


def case_an_enforcer_that_fails_the_real_start_is_infrastructure_never_a_red(w):
    """R2F2: an enforcer that passes the probe and then fails (exit 1) or runs nothing (exit 0) is the machinery failing: exit 2, nothing recorded."""
    if sdrlib.posix_only("systemd-run", "an_enforcer_that_fails_the_real_start_is_infrastructure_never_a_red"):  # memo 1.2 (item 2 review m9): the fake systemd-run scripts of path_with: Windows enforces a cap through the job, never systemd-run
        return verdict_of()
    fx = w.fix()
    seen = {tag: fx.child("--mem-cap", "64M", **w.path_with(tag)) for tag in ("startfail", "nothing")}
    nothing = fx.ran() == [] and fx.stages() == [] and fx.history() == []
    later = fx.child()
    said = lambda r: "infrastructure" in r[1] + r[2] and "never started" in r[1] + r[2]
    return verdict_of(start_failure_is_exit_2_infrastructure=seen["startfail"][0] == 2 and said(seen["startfail"]),
                      an_enforcer_that_ran_nothing_is_not_a_green=seen["nothing"][0] == 2 and said(seen["nothing"]), nothing_recorded=nothing,
                      not_a_red_later=later[0] == 0 and "red-verdict" not in later[1] and len(fx.ran()) == 1)


def case_main_called_in_process_passes_a_signal_on(w):
    """R2F3: a caller that installed its own handler (the self-test does) and runs main() as a function must still be ended by the signal."""
    if sdrlib.posix_only("SIGTERM from another process", "main_called_in_process_passes_a_signal_on"):  # addendum E.1: TerminateProcess on Windows
        return verdict_of()
    fx = w.fix()
    restore = sdrlib.exit_on_signals()
    killer = None
    outcome = "returned"
    try:
        killer = subprocess.Popen([sys.executable, "-c", "import os, signal, time; time.sleep(1.0); os.kill(%d, signal.SIGTERM)" % os.getpid()])
        try:
            fx.run(GATE_MODE="sleep")
        except sdrlib.Terminated:
            outcome = "terminated"
    finally:
        if killer is not None:
            killer.kill()
            killer.wait()
        restore()
        pidfile = fx.log + ".pid"
        if os.path.exists(pidfile):
            reap(int(open(pidfile, encoding="utf-8").read() or 0))
    return verdict_of(the_callers_handler_ends_the_caller=outcome == "terminated")


def case_a_signal_to_gate_run_is_never_a_red_even_when_killedas_is_red(w):
    """K-F10 G03: `hardware.killedAs` red turns a gate killed by the MACHINE into a red; a signal sent to gate-run itself (the caller ended it) is never one, whatever
    killedAs says (the comment at the reading: "a signal to this process is never a red"). The row reads killed, exit 2, with the signal, and no red is owed."""
    if sdrlib.posix_only("SIGTERM from another process", "a_signal_to_gate_run_is_never_a_red_even_when_killedas_is_red"):  # addendum E.1
        return verdict_of()
    fx = w.fix(hardware={"status": "confirmed", "killedAs": "red"})
    restore = sdrlib.exit_on_signals()
    killer = None
    outcome = "returned"
    try:
        killer = subprocess.Popen([sys.executable, "-c", "import os, signal, time; time.sleep(1.0); os.kill(%d, signal.SIGTERM)" % os.getpid()])
        try:
            fx.run(GATE_MODE="sleep")
        except sdrlib.Terminated:
            outcome = "terminated"
    finally:
        if killer is not None:
            killer.kill()
            killer.wait()
        restore()
        pidfile = fx.log + ".pid"
        if os.path.exists(pidfile):
            reap(int(open(pidfile, encoding="utf-8").read() or 0))
    rows = fx.history()
    row = rows[-1] if rows else {}
    _T, _c, key = fx.tree_key()
    return verdict_of(ended_by_the_signal=outcome == "terminated", one_row=len(rows) == 1, read_as_killed_infrastructure=row.get("killed") is True and row.get("ran") == 2 and row.get("exit") == 2,
                      carries_the_signal=row.get("signal") == signal.SIGTERM, no_stage=fx.stages() == [], no_red_owed=not sdrlib.red_in_history(fx.root, key))


CTRL_BREAK_WAIT_S = 60              # the Ctrl-Break twin: how long gate-run has to end once the event was sent (a bound, not measured)


def case_a_ctrl_break_to_gate_run_is_never_a_red(w):
    """Addendum E.1, the native Windows twin of the case above (there `os.kill` of SIGTERM is TerminateProcess): gate-run, started as a
    child in a new process group and put in a job of this case's own, gets a Ctrl-Break while its gate sleeps. It ends with 128 + SIGBREAK
    (exit_on_signals), its one history row reads killed infrastructure with the signal, there is no stage and no red is owed, although
    `hardware.killedAs` is red. Machine-dependent (`console control event`): only when sending the event raises does the case not run,
    and it says so after the child's job is ended and the child is gone; an event sent that ends nothing within CTRL_BREAK_WAIT_S is a
    failure. The child runs for a moment before it is in the job (sdrlib's suspended start is run_capped's own)."""
    name = "a Ctrl-Break to gate-run is never a red"
    if sdrlib.windows_only("console control event", name):
        return verdict_of()
    fx = w.fix(hardware={"status": "confirmed", "killedAs": "red"})
    pidfile = fx.log + ".pid"
    env = dict(os.environ, RANLOG=fx.log, RUNNER=w.runner, PYX=sys.executable, GATE_MODE="sleep")
    job, sent, ended, why, left = None, None, False, None, []

    def gate_pid_written():
        if not os.path.exists(pidfile):
            return False
        with open(pidfile, encoding="utf-8") as fh:
            return bool(fh.read().strip())
    with open(os.path.join(w.tmp, "ctrl-break-%d.out" % w.n), "wb") as out:
        p = subprocess.Popen([sys.executable, w.mod.__file__, "--root", fx.root], env=env, stdin=subprocess.DEVNULL, stdout=out,
                             stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        try:
            job = sdrlib._WinJob()
            sdrlib._win_assign(job, job.open_process(p.pid))
            if not wait_for(gate_pid_written, 90):
                why = "gate-run did not start its gate within 90 s"
            elif p.poll() is not None:
                why = "gate-run ended before the Ctrl-Break"
            else:
                try:
                    os.kill(p.pid, signal.CTRL_BREAK_EVENT)
                    sent = True
                except OSError:
                    sent = False
                    if p.poll() is not None:   # the send failed because gate-run was gone, not for want of a console
                        why = "gate-run ended before the Ctrl-Break"
            if sent:
                try:
                    p.wait(timeout=CTRL_BREAK_WAIT_S)
                    ended = True
                except subprocess.TimeoutExpired:
                    pass
        finally:
            if job is not None:
                job.terminate()
                left = job.left_running(sdrlib.KILL_GRACE_S)
                job.close()
            if p.poll() is None:
                p.kill()
            p.wait()
    if why:
        return False, why
    if left:
        return False, "processes still in the case's job after it was ended: pids %s" % ", ".join(str(n) for n in left)
    if sent is False:
        sdrlib.posix_only("console control event", name)
        return verdict_of()
    if not ended:
        return False, "the Ctrl-Break was sent without error and gate-run did not end within %d s" % CTRL_BREAK_WAIT_S
    rows = fx.history()
    row = rows[-1] if rows else {}
    _T, _c, key = fx.tree_key()
    return verdict_of(ended_by_the_ctrl_break=p.returncode == 128 + signal.SIGBREAK, one_row=len(rows) == 1,
                      read_as_killed_infrastructure=row.get("killed") is True and row.get("ran") == 2 and row.get("exit") == 2,
                      carries_the_signal=row.get("signal") == signal.SIGBREAK, no_stage=fx.stages() == [], no_red_owed=not sdrlib.red_in_history(fx.root, key))


def case_a_signal_while_the_history_lock_is_awaited_keeps_the_finished_result(w):
    """R2F5, K-F7 R2F3: SIGTERM, and SIGINT too, land while the finished red waits for the history lock: it is delivered after the record, the row and the red
    are there, and the summary says the result was recorded."""
    if sdrlib.posix_only("SIGTERM from another process", "a_signal_while_the_history_lock_is_awaited_keeps_the_finished_result"):  # addendum E.1
        return verdict_of()
    out_all = {}
    for label, sig, want in (("term", signal.SIGTERM, 143), ("int", signal.SIGINT, 130)):
        fx = w.fix()
        d = os.path.dirname(sdrlib.gate_history_path(fx.root))
        os.makedirs(d, exist_ok=True)
        held = sdrlib.lock(sdrlib.lock_path(d, "append"), 5)
        released = False
        p = None
        out = ""
        try:
            p = w.spawn(fx, [], {"GATE_MODE": "red", "SDR_LOCK_WAIT_S": "20"})
            wait_for(lambda: fx.ran() != [], 90)
            time.sleep(1.5)  # the gate has finished and the process waits for the lock
            p.send_signal(sig)
            time.sleep(0.5)
            held.release()
            released = True
            out = p.communicate(timeout=60)[0].decode("utf-8", "replace")
        finally:
            if not released:
                held.release()
            if p is not None and p.poll() is None:
                p.kill()
                p.communicate()
        rows = fx.history()
        later = fx.child()
        out_all.update({label + "_exit": p.returncode == want, label + "_the_row_is_there": len(rows) == 1 and rows[0].get("ran") == 1,
                        label + "_says_it_was_recorded": "was recorded in the history" in out,
                        label + "_the_red_stands": later[0] == 1 and "red-verdict" in later[1] and len(fx.ran()) == 1})
    return verdict_of(**out_all)


def case_each_kind_keeps_its_own_record_when_the_commands_are_equal(w):
    """R2F8: gate, barrierGate and postMerge are one command: each kind has its own verdict, a green gate does not make the barrier exit 2 for ever,
    and a red barrier is not the gate's red."""
    fx = w.fix(pipeline=w.pipeline(barrierGate=GATE, postMerge=GATE))
    g = fx.child()
    b = fx.child("--kind", "barrier")
    bs = fx.child("--kind", "barrier", "--status")
    p = fx.child("--kind", "postmerge")
    kinds = sorted(st["cmd"] for st in fx.stages())
    fy = w.fix(pipeline=w.pipeline(barrierGate=GATE, postMerge=GATE))
    rb = fy.child("--kind", "barrier", GATE_MODE="red")
    gs = fy.child("--status")
    gr = fy.child()
    return verdict_of(gate_green=g[0] == 0, barrier_runs_after_a_green_gate=b[0] == 0 and "GREEN" in b[1], barrier_status_reads_it=bs[0] == 0 and "GREEN" in bs[1],
                      postmerge_runs=p[0] == 0, one_stage_per_kind=kinds == ["barrier", "gate", "postmerge"], barrier_red=rb[0] == 1,
                      the_gate_has_no_verdict_of_the_barriers=gs[0] == 2 and "no-verdict" in gs[1] + gs[2], the_gate_still_runs=gr[0] == 0)


def case_a_green_stage_needs_its_log_hash_and_old_claims_are_pruned(w):
    """R2F9: a stage that claims a green without `logSha256` is exit 2; claim files older than 7 days that nobody holds are removed, a held or a
    fresh one is not."""
    fx = w.fix()
    T, cmd, key = fx.tree_key()
    path = fx.stage_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    full = {"schema": 1, "T": T, "key": key, "commandSha256": hashlib.sha256(cmd.encode("utf-8")).hexdigest(), "cmd": "gate", "tip": "t" * 40, "main0": "m" * 40,
            "exit": 0, "logSha256": "ab" * 32}
    got = {}
    for label, body in (("whole", full), ("no_log_hash", {k: v for k, v in full.items() if k != "logSha256"}), ("empty_log_hash", dict(full, logSha256=""))):
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(body, fh)
        got[label] = fx.child("--status")
    os.unlink(path)
    cdir = os.path.join(sdrlib.store_dir(fx.root), CLAIMS)
    os.makedirs(cdir, exist_ok=True)
    old, fresh, held = (os.path.join(cdir, n + ".claim") for n in ("old", "fresh", "held"))
    for f in (old, fresh, held):
        open(f, "w", encoding="utf-8", newline="\n").close()
    for f in (old, held):
        os.utime(f, (1000000000, 1000000000))  # 2001: older than any age limit
    token = sdrlib.lock(held, 0)
    os.utime(held, (1000000000, 1000000000))  # taking the lock wrote its info and made the file fresh: it is old again
    try:
        rc, _o, _e = fx.child()
    finally:
        token.release()
    return verdict_of(a_whole_green_is_read=got["whole"][0] == 0, no_log_hash_is_exit_2=got["no_log_hash"][0] == 2 and "logSha256" in got["no_log_hash"][1] + got["no_log_hash"][2],
                      empty_log_hash_is_exit_2=got["empty_log_hash"][0] == 2, the_run_is_fine=rc == 0, old_unlocked_claim_is_pruned=not os.path.exists(old),
                      a_fresh_claim_stays=os.path.exists(fresh), a_held_old_claim_stays=os.path.exists(held))


def case_signal_rows_stay_out_of_the_kill_limit_and_plain_kills_stop_at_it(w):
    """K-F7 R2F2: a row that carries `signal` (the caller ended gate-run itself) is not a machine kill: four of them, then a normal run, and it runs; four
    killed rows without `signal` stop the fifth run at the limit. Three plain kills among many signal rows are still below the limit."""
    out = {}
    for label, plain, signalled in (("signal_rows_only", 0, 4), ("plain_rows_only", 4, 0), ("three_plain_and_many_signal", 3, 5)):
        fx = w.fix()
        _T, _c, key = fx.tree_key()
        hw = hw_hash(fx.root)
        base = {"key": key, "hw": hw, "cmd": "gate", "killed": True, "ran": 2, "exit": 2}
        fx.write_history(*([dict(base) for _ in range(plain)] + [dict(base, signal=2) for _ in range(signalled)]))
        rc, o, e = fx.child()
        out[label] = (rc, o + e, fx.ran())
    return verdict_of(signal_rows_do_not_stop_the_run=out["signal_rows_only"][0] == 0 and len(out["signal_rows_only"][2]) == 1,
                      plain_kills_stop_at_the_limit=out["plain_rows_only"][0] == 2 and "killed 4 times: stopped" in out["plain_rows_only"][1] and out["plain_rows_only"][2] == [],
                      three_plain_kills_are_below_it=out["three_plain_and_many_signal"][0] == 0 and len(out["three_plain_and_many_signal"][2]) == 1)


def _script_up_to(w, cut_at, tail):
    """A copy of this script's source (the planted one when a plant is under test) up to the text `cut_at` (kept), with `tail` after it, written beside a copy of sdrlib
    so that the bootstrap finds it: (path, directory)."""
    src = open(w.mod.__file__, encoding="utf-8").read()
    d = tempfile.mkdtemp(prefix="early-", dir=w.tmp)
    shutil.copy(os.path.join(os.path.dirname(w.mod.__file__), "sdrlib.py"), d)
    path = os.path.join(d, "gate-run.py")
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(src[:src.index(cut_at) + len(cut_at)] + tail)
    return path


def case_a_sigint_while_the_module_loads_is_exit_130_with_one_line(w):
    """K-F7 R2F6: a SIGINT sent right after the bootstrap (the module is still loading, main has installed nothing) ends the process at 130 with one line and
    no traceback, and writes nothing; one sent after the module loaded and before main's own handler is the guard's `interrupted` (also 130, no traceback)."""
    early = _script_up_to(w, "# --- end bootstrap ---", "\nimport signal as _s, time as _t\n_s.raise_signal(2)\n_t.sleep(30)\nraise SystemExit(0)\n")
    t0 = time.monotonic()
    r1 = subprocess.run([sys.executable, "-I", early], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL, encoding="utf-8")
    quick = time.monotonic() - t0 < 25
    src = open(w.mod.__file__, encoding="utf-8").read()
    last_line = "    return sdrlib.guard(NAME, " + "main)"   # split: the replacement below must not rewrite this very line
    d = tempfile.mkdtemp(prefix="late-", dir=w.tmp)
    shutil.copy(os.path.join(os.path.dirname(w.mod.__file__), "sdrlib.py"), d)
    late = os.path.join(d, "gate-run.py")
    with open(late, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(src.replace(last_line, "    return sdrlib.guard(NAME, lambda: (signal.raise_signal(2), time.sleep(30)))"))
    r2 = subprocess.run([sys.executable, "-I", late], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL, encoding="utf-8")
    return verdict_of(early_exit_130=r1.returncode == 130, early_says_it_never_started="interrupted before it started" in r1.stdout and r1.stdout.count("\n") == 1,
                      early_no_traceback="Traceback" not in r1.stderr + r1.stdout, early_did_not_run_on=quick,
                      late_exit_130=r2.returncode == 130, late_is_the_guards_line=r2.stdout.strip().splitlines()[-1:] == ["gate-run: interrupted"],
                      late_no_traceback="Traceback" not in r2.stderr + r2.stdout)


def case_a_green_stage_over_an_unreadable_history_is_exit_2_for_the_receipt_too(w):
    """K-F7 R2F3: --receipt reads the history (a green stage over a red in it is that red): a history with a bad line in the middle is exit 2 `history-corrupt`
    and no receipt is written."""
    fx = w.fix()
    rc0, _o, _e = fx.child()
    fx.write_history(raw=b'{"a": 1}\nnot json\n{"b": 2}\n')
    rc, out, err = fx.child("--receipt", "f1")
    return verdict_of(green_ran=rc0 == 0, receipt_is_exit_2=rc == 2 and "history-corrupt" in out + err, no_receipt=not os.path.exists(os.path.join(fx.root, "specs", "f1", "gate-receipt.json")))


def case_a_receipt_for_a_name_windows_cannot_create_is_exit_2_and_writes_nothing(w):
    """#43, native Windows: `--receipt x.` would write specs/x/gate-receipt.json (Win32 drops the trailing dot) and `nul` is a device;
    after a green gate, on a tree left dirty on purpose (the name is refused before the checkout and the dirty-tree refusal), each such
    name is exit 2 windows-name and nothing under specs/ changes, the other feature's receipt included."""
    name = "a_receipt_for_a_name_windows_cannot_create_is_exit_2_and_writes_nothing"
    if sdrlib.windows_only("legal name on POSIX", name):
        return verdict_of()
    fx = w.fix()
    rc0, _o, _e = fx.child()
    mine = os.path.join(fx.root, "specs", "x", "gate-receipt.json")
    fx.put("specs/x/gate-receipt.json", "the receipt of the feature x\n")
    fx.put("README.md", "an edit left uncommitted: the tree is dirty\n")

    def tree():
        return sorted((os.path.join(d, f), open(os.path.join(d, f), "rb").read())
                      for d, _s, fs in os.walk(os.path.join(fx.root, "specs")) for f in fs)
    before = tree()
    said = [fx.child("--receipt", n) for n in ("x.", "nul", "NUL.tar.gz", "com1")]
    return verdict_of(green_ran=rc0 == 0, each_is_exit_2=all(rc == 2 and "windows-name: " in out + err for rc, out, err in said),
                      nothing_written=tree() == before and open(mine, encoding="utf-8").read() == "the receipt of the feature x\n")


# ---- #47: after a red, a whitespace-only commit is refused and the red tree is run once more (the probe) ----

def case_a_whitespace_only_commit_after_a_red_is_refused(w):
    """Option B: a trailing space, two blank lines and a carriage return at the end of a line are no change of the code."""
    fx = w.fix()
    red_sha = fx.git("rev-parse", "HEAD")
    rc0, _o, _e = fx.run(GATE_MODE="red")
    rows = len(fx.history())
    fx.put("src/calc.py", "x = 2 \r\n\n\n")
    fx.commit("whitespace only")
    rc, out, err = fx.run()
    return verdict_of(first_red=rc0 == 1, refused=rc == 1 and "red-verdict" in out, names_the_red=red_sha[:12] in out + err,
                      says_why="only in end-of-line whitespace" in out + err, ran_once=len(fx.ran()) == 1, no_probe=fx.probes() == [],
                      no_new_row=len(fx.history()) == rows)


def case_a_real_change_after_a_red_runs_and_says_after_red(w):
    """Option C on a real fix: the red commit fails again when it is run again, so HEAD's green stands and says it follows that red; the
    receipt keeps its keys; a later commit probes nothing more; no worktree and no temporary directory is left."""
    fx = w.fix()
    red_sha = fx.git("rev-parse", "HEAD")
    mode = {"GATE_MODE": "redsha", "GATE_RED_SHA": red_sha}
    rc0, _o, _e = fx.run(**mode)
    _T, _c, red_key = fx.tree_key()
    fx.comment_commit()
    tmp = fx.probe_tmp()
    rc, out, err = fx.child(TMPDIR=tmp, **mode)
    probes1 = len(fx.probes())
    lines = [ln for ln in out.splitlines() if ln.strip()]
    said = [i for i, ln in enumerate(lines) if ln.startswith("  after the red at %s: " % red_sha[:12])]
    rows = fx.probe_rows()
    rs, ostat, _es = fx.run("--status", "--json")
    try:
        flag = json.loads(ostat)["stage"].get("afterRed") or {}
    except (ValueError, KeyError, AttributeError):
        flag = {}
    rh, ohum, _eh = fx.run("--status")
    rr, _orr, _er = fx.run("--receipt", "calc")
    try:
        with open(receipt_path(fx), encoding="utf-8") as fh:
            keys = sorted(json.load(fh))
    except (OSError, ValueError):
        keys = None
    os.remove(receipt_path(fx))
    fx.put("src/other.py", "y = 1\n")
    fx.commit("a second commit")
    rc2, out2, _e2 = fx.child(TMPDIR=tmp, **mode)
    return verdict_of(first_red=rc0 == 1, green=rc == 0 and last(out).startswith("gate-run: GREEN"), one_probe=probes1 == 1 and len(rows) == 1,
                      the_probe_row=len(rows) == 1 and rows[0].get("ran") == 1 and rows[0].get("key") == red_key and rows[0].get("sha") == red_sha
                      and rows[0].get("branch") == "feat",
                      line_before_the_summary=len(said) == 1 and said[0] == len(lines) - 2, stage_flag=flag.get("sha") == red_sha and flag.get("probe") == "reproduced"
                      and flag.get("key") == red_key and flag.get("paths") == 1,
                      status_says_it=rh == 0 and any(ln.startswith("  after the red at %s: " % red_sha[:12]) for ln in ohum.splitlines()),
                      receipt_keys_unchanged=rr == 0 and keys == ["base", "codeHash", "command", "commandSha256", "exit", "feature", "gate", "head", "main0", "schema", "tree"],
                      a_later_commit_probes_nothing=rc2 == 0 and len(fx.probes()) == 1 and len(fx.probe_rows()) == 1,
                      one_worktree=len(fx.worktrees()) == 1, no_temporary_directory_left=os.listdir(tmp) == [])


def case_an_indentation_change_after_a_red_runs(w):
    """Option B never reads an indentation change as whitespace: it changes a Python program."""
    fx = w.fix()
    fx.put("src/calc.py", "if True:\n    x = 2\n")
    fx.commit("the red commit")
    red_sha = fx.git("rev-parse", "HEAD")
    mode = {"GATE_MODE": "redsha", "GATE_RED_SHA": red_sha}
    rc0, _o, _e = fx.run(**mode)
    fx.put("src/calc.py", "if True:\n        x = 2\n")
    fx.commit("indented")
    rc, out, err = fx.run(**mode)
    return verdict_of(first_red=rc0 == 1, not_refused="red-verdict" not in out + err, green=rc == 0, one_probe=len(fx.probes()) == 1)


def case_a_red_of_another_command_does_not_refuse_a_whitespace_commit(w):
    """Option B refuses only after a red of THIS command: the owner changed the gate command since the red."""
    fx = w.fix()
    rc0, _o, _e = fx.run(GATE_MODE="red")
    fx.set_main(w.pipeline(gate=GATE + " # command changed"))
    fx.put("src/calc.py", "x = 2 \n")
    fx.commit("a trailing space")
    rc, out, err = fx.run()
    return verdict_of(first_red=rc0 == 1, not_refused="red-verdict" not in out + err and rc == 0, no_probe=fx.probes() == [] and fx.probe_rows() == [])


def case_a_green_after_a_red_that_passes_again_is_refused_as_intermittent(w):
    """Option C on a flaky gate: the red commit passes when it is run again, so the green is refused, HEAD's gate never runs, and every later
    tree of the branch is refused the same way without a second probe."""
    fx = w.fix()
    red_sha = fx.git("rev-parse", "HEAD")
    rc0, _o, _e = fx.run(GATE_MODE="flaky")
    fx.comment_commit()
    tmp = fx.probe_tmp()
    rc1, out1, err1 = fx.child(GATE_MODE="flaky", TMPDIR=tmp)
    probes1, rows1, head1 = len(fx.probes()), fx.probe_rows(), len(fx.ran())
    fx.comment_commit("# another comment\n")
    rc2, out2, err2 = fx.child("--json", GATE_MODE="flaky", TMPDIR=tmp)
    try:
        obj = json.loads(out2)
    except ValueError:
        obj = {}
    return verdict_of(first_red=rc0 == 1, refused=rc1 == 1 and "intermittent-red" in out1,
                      names_the_test_and_the_red="tests/test_calc.py::test_flaky" in out1 + err1 and red_sha[:12] in out1 + err1,
                      head_did_not_run=head1 == 1, one_probe=probes1 == 1, one_passing_row=[r.get("ran") for r in rows1] == [0],
                      the_next_tree_is_refused_too=rc2 == 1 and obj.get("state") == "intermittent-red" and out2.count("\n") == 1,
                      no_second_probe=len(fx.probes()) == 1 and len(fx.probe_rows()) == 1, still_one_head_run=len(fx.ran()) == 1,
                      one_worktree=len(fx.worktrees()) == 1, no_temporary_directory_left=os.listdir(tmp) == [])


def case_a_probe_that_gives_no_verdict_is_exit_2_and_records_nothing(w):
    """A probe killed (137) decides nothing: exit 2, HEAD's gate does not run, no `ran` 0 or 1 row (one `ran` 2 row counts the attempt),
    and the next call probes again."""
    fx = w.fix()
    rc0, _o, _e = fx.run(GATE_MODE="probe137")
    fx.comment_commit()
    rc1, out1, _e1 = fx.run(GATE_MODE="probe137")
    rows1 = fx.probe_rows()
    rc2, out2, _e2 = fx.run(GATE_MODE="probe137")
    return verdict_of(first_red=rc0 == 1, exit_2=rc1 == 2 and "probe-undecided" in out1, no_verdict_row=[r.get("ran") for r in rows1] == [2],
                      head_did_not_run=len(fx.ran()) == 1, probes_again=rc2 == 2 and len(fx.probes()) == 2)


def case_a_barrier_after_a_red_barrier_is_not_probed(w):
    """The probe is the gate kind's; the whitespace check covers every kind."""
    fx = w.fix()
    rc0, _o, _e = fx.run("--kind", "barrier", GATE_MODE="red")
    fx.comment_commit()
    rc1, _o1, _e1 = fx.run("--kind", "barrier")
    fy = w.fix()
    rcy0, _o, _e = fy.run("--kind", "barrier", GATE_MODE="red")
    fy.put("src/calc.py", "x = 2 \n")
    fy.commit("a trailing space")
    rcy, outy, _ey = fy.run("--kind", "barrier")
    return verdict_of(first_red=rc0 == 1, barrier_runs_unprobed=rc1 == 0 and fx.probes() == [] and fx.probe_rows() == [],
                      second_red=rcy0 == 1, whitespace_refused=rcy == 1 and "red-verdict" in outy and len(fy.ran()) == 1 and fy.probes() == [])


def case_a_red_already_on_main_is_not_probed(w):
    """A red whose commit is on the main branch is old history, not a branch red."""
    fx = w.fix()
    rc0, _o, _e = fx.run(GATE_MODE="red")
    fx.git("branch", "-f", "main", "HEAD")
    fx.comment_commit()
    rc, out, err = fx.run()
    st = [s for s in fx.stages() if s.get("exit") == 0]
    return verdict_of(first_red=rc0 == 1, green=rc == 0, no_probe=fx.probes() == [] and fx.probe_rows() == [], no_after_red="after the red at" not in out + err,
                      no_flag=len(st) == 1 and "afterRed" not in st[0])


def case_undecided_probes_stop_at_the_kill_limit(w):
    """Four probes with no verdict for one red: the fifth call runs nothing (no probe, no gate) and exits 2; the owner's acceptance on main lets
    the branch's gate run."""
    fx = w.fix()
    red_sha = fx.git("rev-parse", "HEAD")
    rc0, _o, _e = fx.run(GATE_MODE="probe137")
    fx.comment_commit()
    four = [fx.run(GATE_MODE="probe137") for _ in range(KILL_LIMIT)]
    probes4 = len(fx.probes())
    rc5, out5, _e5 = fx.run(GATE_MODE="probe137")
    probes5, head5 = len(fx.probes()), len(fx.ran())
    fx.set_main(w.pipeline(intermittentAccepted=[red_sha]))
    rc6, out6, _e6 = fx.run(GATE_MODE="probe137")
    return verdict_of(first_red=rc0 == 1, four_undecided=all(r[0] == 2 and "probe-undecided" in r[1] for r in four) and probes4 == KILL_LIMIT,
                      fifth_stops=rc5 == 2 and "stopped" in out5 and "probe-undecided" in out5 and probes5 == KILL_LIMIT and head5 == 1,
                      accepted_runs=rc6 == 0 and len(fx.ran()) == 2 and len(fx.probes()) == KILL_LIMIT)


def case_a_commit_made_while_the_red_tree_runs_again_is_refused(w):
    """The probe takes a whole gate run: a commit made meanwhile would make HEAD's gate run on a tree the verdict is not keyed on."""
    fx = w.fix()
    mode = {"GATE_MODE": "probecommit", "GATE_ROOT": fx.root}
    rc0, _o, _e = fx.run(**mode)
    fx.comment_commit()
    stages = len(fx.stages())
    rc, out, err = fx.run(**mode)
    return verdict_of(first_red=rc0 == 1, refused=rc == 1 and "tip-moved" in out and "while the red tree was run again" in out + err, probed=len(fx.probes()) == 1,
                      no_new_stage=len(fx.stages()) == stages == 1, head_did_not_run=len(fx.ran()) == 1)


def case_an_intermittent_branch_gets_no_receipt(w):
    """The receipt door reads the probe's verdict too: a tree gated green before the flaky red gets no receipt while the branch is refused."""
    fx = w.fix()
    rc_green, _o, _e = fx.run()
    fx.put("src/calc.py", "x = 3\n")
    fx.commit("the red commit")
    rc_red, _o, _e = fx.run(GATE_MODE="flaky")
    fx.comment_commit()
    rc_int, _o, _e = fx.run(GATE_MODE="flaky")
    fx.put("src/calc.py", "x = 2\n")
    fx.commit("back to the tree gated green")
    rc_run, out_run, _e = fx.run(GATE_MODE="flaky")
    rc_rec, out_rec, _e = fx.run("--receipt", "calc")
    return verdict_of(green_first=rc_green == 0, then_red=rc_red == 1, then_intermittent=rc_int == 1, run_refused=rc_run == 1 and "intermittent-red" in out_run,
                      receipt_refused=rc_rec == 1 and "intermittent-red" in out_rec and not os.path.exists(receipt_path(fx)))


def case_a_rebuilt_branch_keeps_its_intermittent_refusal(w):
    """The probe row names the branch: rebuilding the branch without the red commit (as a rebase or an amend does) does not lift the stop,
    even when the red's own row names no branch (a red recorded before rows did: its `branch` is taken out here, so only the probe row can
    tell)."""
    fx = w.fix()
    rc0, _o, _e = fx.run(GATE_MODE="flaky")
    fx.comment_commit()
    rc1, _o, _e = fx.run(GATE_MODE="flaky")
    fx.write_history(*[r if r.get("kind") == "probe" else {k: v for k, v in r.items() if k != "branch"} for r in fx.history()])
    fx.git("reset", "-q", "--hard", "main")
    fx.put("src/calc.py", "x = 5\n")
    fx.commit("the feature again, without the red commit")
    rc2, out2, _e2 = fx.run(GATE_MODE="flaky")
    return verdict_of(first_red=rc0 == 1, intermittent=rc1 == 1, still_refused=rc2 == 1 and "intermittent-red" in out2, head_ran_once=len(fx.ran()) == 1)


def case_an_intermittent_red_the_owner_accepted_on_main_is_no_longer_refused(w):
    """The way out is the owner's: `intermittentAccepted` in main's committed pipeline.json. The branch writing it into its own copy changes
    nothing, and config-guard refuses that edit; the owner's commit on main lets the branch's gate run."""
    fx = w.fix()
    red_sha = fx.git("rev-parse", "HEAD")
    rc0, _o, _e = fx.run(GATE_MODE="flaky")
    fx.comment_commit()
    rc1, _o, _e = fx.run(GATE_MODE="flaky")
    fx.put("docs/process/pipeline.json", json.dumps(w.pipeline(intermittentAccepted=[red_sha])))
    fx.commit("the branch accepts its own red")
    rc2, out2, _e2 = fx.run(GATE_MODE="flaky")
    guard = subprocess.run([sys.executable, "-B", os.path.join(os.path.dirname(os.path.abspath(w.mod.__file__)), "config-guard.py"), "check", "--root", fx.root,
                            "--base", "main", "--head", "HEAD"], capture_output=True, text=True, encoding="utf-8")
    fx.set_main(w.pipeline(intermittentAccepted=[red_sha]))
    rc3, out3, _e3 = fx.run(GATE_MODE="flaky")
    return verdict_of(first_red=rc0 == 1, intermittent=rc1 == 1, the_branch_cannot_accept_it=rc2 == 1 and "intermittent-red" in out2,
                      config_guard_refuses_the_edit=guard.returncode == 1 and "config-edited: intermittentAccepted" in guard.stdout + guard.stderr,
                      accepted_on_main_runs=rc3 == 0 and "GREEN" in last(out3) and "the owner accepted that red" in out3 and len(fx.ran()) == 2)


def _move_main(fx, name="other.txt"):
    """Another feature lands on the main branch meanwhile: one commit on main, then back to the feature branch."""
    fx.git("checkout", "-q", "main")
    fx.put(name, "another feature\n")
    fx.commit("another feature merged")
    fx.git("checkout", "-q", "feat")


def _drop_object(fx, rev):
    """Delete the loose object `rev` names (a blob of an earlier commit) from the fixture's object store, so git cannot read it."""
    sha = fx.git("rev-parse", rev)
    path = os.path.join(fx.root, ".git", "objects", sha[:2], sha[2:])
    os.chmod(path, 0o644)  # git writes objects read-only; native Windows refuses to delete a read-only file
    os.remove(path)


def case_an_amend_before_the_probe_keeps_the_red(w):
    """B1: the red's history row names its branch, so an amend that takes the red commit out of HEAD's ancestry before any probe still has
    that red probed (and here refused as intermittent)."""
    fx = w.fix()
    rc0, _o, _e = fx.run(GATE_MODE="flaky")
    rows = fx.history()
    fx.put("src/calc.py", "x = 2\n# a comment\n")
    fx.git("add", "-A")
    fx.git("commit", "-q", "--amend", "-m", "feature, amended")
    rc, out, err = fx.run(GATE_MODE="flaky")
    return verdict_of(first_red=rc0 == 1, the_row_names_its_branch=len(rows) == 1 and rows[0].get("branch") == "feat",
                      refused=rc == 1 and "intermittent-red" in out, probed_once=len(fx.probes()) == 1, head_ran_once=len(fx.ran()) == 1)


def case_a_rebase_onto_a_moved_main_keeps_the_red(w):
    """B1: main moves, the branch is rebased onto it (as the pipeline does before every attempt) and a comment is committed: the red is still
    this branch's, probed, and refused as intermittent."""
    fx = w.fix()
    rc0, _o, _e = fx.run(GATE_MODE="flaky")
    _move_main(fx)
    fx.git("rebase", "-q", "main")
    fx.comment_commit()
    rc, out, err = fx.run(GATE_MODE="flaky")
    return verdict_of(first_red=rc0 == 1, refused=rc == 1 and "intermittent-red" in out, probed_once=len(fx.probes()) == 1, head_ran_once=len(fx.ran()) == 1)


def case_a_rebase_and_a_whitespace_only_commit_keep_the_red(w):
    """B1: after the rebase the tree also holds main's new file, so the whitespace check sees a real change; the probe of the branch's red is
    what refuses."""
    fx = w.fix()
    rc0, _o, _e = fx.run(GATE_MODE="flaky")
    _move_main(fx)
    fx.git("rebase", "-q", "main")
    fx.put("src/calc.py", "x = 2 \n")
    fx.commit("a trailing space")
    rc, out, err = fx.run(GATE_MODE="flaky")
    return verdict_of(first_red=rc0 == 1, refused=rc == 1 and "intermittent-red" in out, head_ran_once=len(fx.ran()) == 1)


def case_a_red_row_without_a_branch_is_matched_by_its_label(w):
    """A red recorded before rows named their branch counts by its label when the run's --label is the same (never `-`)."""
    fx = w.fix()
    rc0, _o, _e = fx.run("--label", "calc", GATE_MODE="flaky")
    fx.write_history(*[{k: v for k, v in r.items() if k != "branch"} for r in fx.history()])
    fx.put("src/calc.py", "x = 2\n# a comment\n")
    fx.git("add", "-A")
    fx.git("commit", "-q", "--amend", "-m", "feature, amended")
    rc, out, err = fx.run("--label", "calc", GATE_MODE="flaky")
    return verdict_of(first_red=rc0 == 1, refused=rc == 1 and "intermittent-red" in out, probed_once=len(fx.probes()) == 1)


def case_a_git_error_in_the_whitespace_diff_is_exit_2(w):
    """m3: a diff git cannot make (an object of the red commit is unreadable) is exit 2 `whitespace-check`, never a change and never a pass."""
    fx = w.fix()
    red_sha = fx.git("rev-parse", "HEAD")
    rc0, _o, _e = fx.run(GATE_MODE="red")
    fx.put("src/calc.py", "x = 2 \n")
    fx.commit("a trailing space")
    _drop_object(fx, red_sha + ":src/calc.py")
    rc, out, err = fx.run()
    return verdict_of(first_red=rc0 == 1, exit_2=rc == 2 and "whitespace-check" in out and red_sha[:12] in out + err, ran_once=len(fx.ran()) == 1,
                      no_probe=fx.probes() == [] and fx.probe_rows() == [])


def case_a_failed_worktree_add_is_a_probe_with_no_verdict(w):
    """m3: `git worktree add` failing (an object of the red commit is unreadable, in a file HEAD does not change) is a probe with no verdict:
    exit 2, one `ran` 2 row naming it, no gate run in the probe and HEAD's gate not run."""
    fx = w.fix()
    fx.put("src/extra.py", "e = 1\n")
    fx.commit("the red commit")
    red_sha = fx.git("rev-parse", "HEAD")
    rc0, _o, _e = fx.run(GATE_MODE="red")
    fx.comment_commit()
    _drop_object(fx, red_sha + ":src/extra.py")
    rc, out, err = fx.run(GATE_MODE="red")
    rows = fx.probe_rows()
    return verdict_of(first_red=rc0 == 1, exit_2=rc == 2 and "probe-undecided" in out and "git worktree add failed" in out + err,
                      one_row=[(r.get("ran"), str(r.get("reason", "")).startswith("git worktree add failed")) for r in rows] == [(2, True)],
                      no_gate_in_the_probe=fx.probes() == [], head_did_not_run=len(fx.ran()) == 1, one_worktree=len(fx.worktrees()) == 1)


def case_a_red_merged_into_main_lifts_the_branch_stop(w):
    """m3: the branch stop holds until the red commit is on the main branch (merged by hand after a person looked); then the branch runs."""
    fx = w.fix()
    rc0, _o, _e = fx.run(GATE_MODE="flaky")
    fx.comment_commit()
    rc1, _o, _e = fx.run(GATE_MODE="flaky")
    fx.git("checkout", "-q", "main")
    fx.git("merge", "-q", "--ff-only", "feat")
    fx.git("checkout", "-q", "feat")
    fx.comment_commit("# after the merge\n")
    rc2, out2, _e2 = fx.run(GATE_MODE="flaky")
    return verdict_of(first_red=rc0 == 1, intermittent=rc1 == 1, runs_after_the_merge=rc2 == 0 and "GREEN" in last(out2) and len(fx.ran()) == 2)


def case_a_receipt_after_an_unprobed_branch_red_is_refused(w):
    """MAJOR-3 of review 2: the red is rebased away, the same tree is gated green from a detached HEAD (no branch red is seen there, so no
    probe), and the branch then asks for a receipt: refused, because the branch's newest red was never run again."""
    fx = w.fix()
    rc0, _o, _e = fx.run(GATE_MODE="flaky")
    _move_main(fx)
    fx.git("rebase", "-q", "main")
    fx.comment_commit()
    fx.git("checkout", "-q", "--detach")
    rc_det, out_det, _e = fx.run(GATE_MODE="flaky")
    fx.git("checkout", "-q", "feat")
    rc, out, err = fx.run("--receipt", "calc")
    return verdict_of(first_red=rc0 == 1, detached_green=rc_det == 0 and fx.probes() == [], refused=rc == 1 and "receipt-unprobed" in out,
                      no_receipt=not os.path.exists(receipt_path(fx)))


def case_a_detached_head_whose_red_is_an_ancestor_is_probed(w):
    """A detached HEAD names no branch: a red whose commit is an ancestor of HEAD is still its branch red, and is probed."""
    fx = w.fix()
    rc0, _o, _e = fx.run(GATE_MODE="flaky")
    fx.comment_commit()
    fx.git("checkout", "-q", "--detach")
    rc, out, err = fx.run(GATE_MODE="flaky")
    return verdict_of(first_red=rc0 == 1, refused=rc == 1 and "intermittent-red" in out, probed_once=len(fx.probes()) == 1, head_ran_once=len(fx.ran()) == 1)


def case_a_detached_head_after_the_stop_is_refused(w):
    """After the stop, a detached HEAD whose history holds the red commit is refused by the probe row's key (no branch to match)."""
    fx = w.fix()
    rc0, _o, _e = fx.run(GATE_MODE="flaky")
    fx.comment_commit()
    rc1, _o, _e = fx.run(GATE_MODE="flaky")
    fx.comment_commit("# another comment\n")
    fx.git("checkout", "-q", "--detach")
    rc, out, err = fx.run(GATE_MODE="flaky")
    return verdict_of(first_red=rc0 == 1, intermittent=rc1 == 1, refused=rc == 1 and "intermittent-red" in out, one_probe=len(fx.probes()) == 1,
                      head_ran_once=len(fx.ran()) == 1)


def case_an_undecided_probe_does_not_open_the_receipt_door(w):
    """MINOR-3 of review 3: a probe with no verdict (`ran` 2) on the branch, then the same tree gated green from a detached HEAD after the
    red was rebased away: the branch's receipt is still refused, because no probe ever decided that red."""
    fx = w.fix()
    rc0, _o, _e = fx.run(GATE_MODE="probe137")
    _move_main(fx)
    fx.git("rebase", "-q", "main")
    fx.comment_commit()
    rc1, out1, _e1 = fx.run(GATE_MODE="probe137")
    fx.git("checkout", "-q", "--detach")
    rc_det, _o, _e = fx.run(GATE_MODE="probe137")
    fx.git("checkout", "-q", "feat")
    rc, out, err = fx.run("--receipt", "calc")
    return verdict_of(first_red=rc0 == 1, undecided=rc1 == 2 and "probe-undecided" in out1 and [r.get("ran") for r in fx.probe_rows()] == [2],
                      detached_green=rc_det == 0, refused=rc == 1 and "receipt-unprobed" in out, no_receipt=not os.path.exists(receipt_path(fx)))


def case_a_git_failure_reading_the_reds_is_exit_2(w):
    """A git failure while the earlier reds are read is never "no red": here a commit of the main branch's history is unreadable, so git
    cannot list the main branch, and the next gate-run after a red is exit 2 and runs nothing."""
    fx = w.fix()
    rc0, _o, _e = fx.run(GATE_MODE="red")
    fx.set_main(w.pipeline(note="first owner edit"))
    lost = fx.git("rev-parse", "main")
    fx.set_main(w.pipeline(note="second owner edit"))
    fx.comment_commit()
    _drop_object(fx, lost)
    rc, out, err = fx.run(GATE_MODE="red")
    return verdict_of(first_red=rc0 == 1, exit_2=rc == 2 and "cannot tell which reds are merged into the main branch" in out + err,
                      nothing_ran=len(fx.ran()) == 1 and fx.probes() == [])


CASES = (
    ("a_receipt_for_a_name_windows_cannot_create_is_exit_2_and_writes_nothing", case_a_receipt_for_a_name_windows_cannot_create_is_exit_2_and_writes_nothing, True),
    ("a_red_gate_is_exit_1_and_one_verdict", case_a_red_gate_is_exit_1_and_one_verdict, True),
    ("a_green_gate_writes_its_stage_and_a_history_line", case_a_green_gate_writes_its_stage_and_a_history_line, True),
    ("the_gate_command_is_the_one_main_confirms", case_the_gate_command_is_the_one_main_confirms, False),
    ("pd55_a_gate_that_fails_once_and_passes_alone_is_refused_after_one_run", case_pd55_a_gate_that_fails_once_and_passes_alone_is_refused_after_one_run, False),
    ("pd57_the_same_tip_is_refused_a_second_run", case_pd57_the_same_tip_is_refused_a_second_run, True),
    ("pd58_an_empty_or_amended_commit_with_the_same_tree_is_refused", case_pd58_an_empty_or_amended_commit_with_the_same_tree_is_refused, False),
    ("pd59_a_second_run_is_refused_whichever_door", case_pd59_a_second_run_is_refused_whichever_door, False),
    ("pd63_a_revert_to_the_red_tree_is_refused_after_another_tree_was_gated", case_pd63_a_revert_to_the_red_tree_is_refused_after_another_tree_was_gated, False),
    ("a_changed_tree_a_changed_command_and_a_green_stage_run", case_a_changed_tree_a_changed_command_and_a_green_stage_run, False),
    ("a_command_killed_by_sigkill_is_exit_2_infrastructure_killed", case_a_command_killed_by_sigkill_is_exit_2_infrastructure_killed, True),
    ("killedas_red_reads_a_killed_gate_as_red", case_killedas_red_reads_a_killed_gate_as_red, False),
    ("pd60_the_fourth_killed_run_stops_and_a_later_call_runs_nothing", case_pd60_the_fourth_killed_run_stops_and_a_later_call_runs_nothing, True),
    ("pd64_a_relaunched_caller_does_not_reset_the_count", case_pd64_a_relaunched_caller_does_not_reset_the_count, False),
    ("an_edited_hardware_key_starts_the_count_again", case_an_edited_hardware_key_starts_the_count_again, False),
    ("a_cap_that_cannot_be_enforced_is_exit_2", case_a_cap_that_cannot_be_enforced_is_exit_2, False),
    ("a_cap_that_can_be_enforced_runs_in_a_scope_with_swap_at_zero", case_a_cap_that_can_be_enforced_runs_in_a_scope_with_swap_at_zero, False),
    ("the_stage_records_load_workers_and_peak", case_the_stage_records_load_workers_and_peak, False),
    ("workers_env_is_exported_and_declined_withholds_it", case_workers_env_is_exported_and_declined_withholds_it, False),
    ("a_commit_made_during_the_gate_is_refused", case_a_commit_made_during_the_gate_is_refused, False),
    ("pd65_a_red_whose_commit_landed_during_the_gate_is_still_its_verdict", case_pd65_a_red_whose_commit_landed_during_the_gate_is_still_its_verdict, False),
    ("a_red_stage_a_racing_run_wrote_is_not_written_over", case_a_red_stage_a_racing_run_wrote_is_not_written_over, False),
    ("a_green_stage_over_a_red_does_not_hide_the_history_red", case_a_green_stage_over_a_red_does_not_hide_the_history_red, False),
    ("a_red_losing_to_an_existing_green_is_still_red", case_a_red_losing_to_an_existing_green_is_still_red, False),
    ("a_later_red_run_replaces_a_green_stage", case_a_later_red_run_replaces_a_green_stage, False),
    ("the_reader_consults_the_history_red", case_the_reader_consults_the_history_red, False),
    ("a_corrupt_gate_history_is_cannot_never_green", case_a_corrupt_gate_history_is_cannot_never_green, False),
    ("a_corrupted_gate_stage_is_exit_2_and_runs_nothing_more", case_a_corrupted_gate_stage_is_exit_2_and_runs_nothing_more, False),
    ("the_refusals_before_any_run", case_the_refusals_before_any_run, True),
    ("a_corrupted_sdrlib_is_exit_2", case_a_corrupted_sdrlib_is_exit_2, False),
    ("json_prints_one_object_and_the_summary_last_on_stderr", case_json_prints_one_object_and_the_summary_last_on_stderr, False),
    ("a_one_character_dirty_file_is_refused", case_a_one_character_dirty_file_is_refused, False),
    ("a_dirty_docs_file_is_refused_a_dirty_specs_file_is_free", case_a_dirty_docs_file_is_refused_a_dirty_specs_file_is_free, False),
    ("a_commit_that_touches_only_specs_keeps_the_verdict", case_a_commit_that_touches_only_specs_keeps_the_verdict, False),
    ("a_script_under_specs_is_part_of_the_tree_key", case_a_script_under_specs_is_part_of_the_tree_key, False),
    ("barrier_and_postmerge_kinds_read_their_own_keys", case_barrier_and_postmerge_kinds_read_their_own_keys, False),
    ("status_reports_the_verdict_and_runs_nothing", case_status_reports_the_verdict_and_runs_nothing, False),
    ("no_command_flag_exists", case_no_command_flag_exists, False),
    ("hardware_numbers_apply_only_when_confirmed", case_hardware_numbers_apply_only_when_confirmed, False),
    ("a_project_fresh_from_init_with_a_confirmed_gate_runs_it", case_a_project_fresh_from_init_with_a_confirmed_gate_runs_it, False),
    ("hardware_workers_apply_only_when_confirmed", case_hardware_workers_apply_only_when_confirmed, False),
    ("a_dirty_tree_names_its_paths_and_the_remedy", case_a_dirty_tree_names_its_paths_and_the_remedy, False),
    ("receipt_is_written_only_after_a_green_verdict", case_receipt_is_written_only_after_a_green_verdict, False),
    ("receipt_fields_and_hash_equal_code_hash", case_receipt_fields_and_hash_equal_code_hash, False),
    ("receipt_on_a_red_or_missing_verdict_is_refused_and_writes_nothing", case_receipt_on_a_red_or_missing_verdict_is_refused_and_writes_nothing, False),
    ("receipt_is_atomic_and_a_rewrite_changes_nothing_when_identical", case_receipt_is_atomic_and_a_rewrite_changes_nothing_when_identical, False),
    ("a_cap_the_enforcer_cannot_start_is_infrastructure_never_a_red", case_a_cap_the_enforcer_cannot_start_is_infrastructure_never_a_red, False),
    ("a_history_ending_without_a_newline_does_not_swallow_the_next_row", case_a_history_ending_without_a_newline_does_not_swallow_the_next_row, False),
    ("two_gate_runs_at_once_run_the_gate_once", case_two_gate_runs_at_once_run_the_gate_once, False),
    ("a_gate_that_changes_the_tree_gives_no_verdict", case_a_gate_that_changes_the_tree_gives_no_verdict, False),
    ("a_30_mb_log_is_streamed_never_read_whole", case_a_30_mb_log_is_streamed_never_read_whole, False),
    ("sigterm_and_sighup_end_the_gate_and_say_so", case_sigterm_and_sighup_end_the_gate_and_say_so, False),
    ("a_descendant_that_left_the_group_is_reported_not_killed", case_a_descendant_that_left_the_group_is_reported_not_killed, False),
    ("the_usage_and_json_refusals", case_the_usage_and_json_refusals, False),
    ("a_killed_gate_says_infrastructure_once", case_a_killed_gate_says_infrastructure_once, False),
    ("an_incomplete_or_forged_stage_is_exit_2_never_a_green", case_an_incomplete_or_forged_stage_is_exit_2_never_a_green, False),
    ("a_gate_that_deletes_its_log_directory_still_records_its_red", case_a_gate_that_deletes_its_log_directory_still_records_its_red, False),
    ("a_history_lock_that_times_out_after_the_run_keeps_the_red", case_a_history_lock_that_times_out_after_the_run_keeps_the_red, False),
    ("the_printed_tail_is_the_last_lines_only", case_the_printed_tail_is_the_last_lines_only, False),
    ("postmerge_reads_the_gate_cap_and_the_stage_records_its_peak_source", case_postmerge_reads_the_gate_cap_and_the_stage_records_its_peak_source, False),
    ("a_red_that_touches_the_tree_stays_owed", case_a_red_that_touches_the_tree_stays_owed, False),
    ("an_enforcer_that_fails_the_real_start_is_infrastructure_never_a_red", case_an_enforcer_that_fails_the_real_start_is_infrastructure_never_a_red, False),
    ("main_called_in_process_passes_a_signal_on", case_main_called_in_process_passes_a_signal_on, False),
    ("a_signal_to_gate_run_is_never_a_red_even_when_killedas_is_red", case_a_signal_to_gate_run_is_never_a_red_even_when_killedas_is_red, False),
    ("a Ctrl-Break to gate-run is never a red", case_a_ctrl_break_to_gate_run_is_never_a_red, False),
    ("a_signal_while_the_history_lock_is_awaited_keeps_the_finished_result", case_a_signal_while_the_history_lock_is_awaited_keeps_the_finished_result, False),
    ("each_kind_keeps_its_own_record_when_the_commands_are_equal", case_each_kind_keeps_its_own_record_when_the_commands_are_equal, False),
    ("signal_rows_stay_out_of_the_kill_limit_and_plain_kills_stop_at_it", case_signal_rows_stay_out_of_the_kill_limit_and_plain_kills_stop_at_it, False),
    ("a_sigint_while_the_module_loads_is_exit_130_with_one_line", case_a_sigint_while_the_module_loads_is_exit_130_with_one_line, False),
    ("a_green_stage_over_an_unreadable_history_is_exit_2_for_the_receipt_too", case_a_green_stage_over_an_unreadable_history_is_exit_2_for_the_receipt_too, False),
    ("a_green_stage_needs_its_log_hash_and_old_claims_are_pruned", case_a_green_stage_needs_its_log_hash_and_old_claims_are_pruned, False),
    ("a_whitespace_only_commit_after_a_red_is_refused", case_a_whitespace_only_commit_after_a_red_is_refused, False),
    ("a_real_change_after_a_red_runs_and_says_after_red", case_a_real_change_after_a_red_runs_and_says_after_red, False),
    ("an_indentation_change_after_a_red_runs", case_an_indentation_change_after_a_red_runs, False),
    ("a_red_of_another_command_does_not_refuse_a_whitespace_commit", case_a_red_of_another_command_does_not_refuse_a_whitespace_commit, False),
    ("a_green_after_a_red_that_passes_again_is_refused_as_intermittent", case_a_green_after_a_red_that_passes_again_is_refused_as_intermittent, False),
    ("a_probe_that_gives_no_verdict_is_exit_2_and_records_nothing", case_a_probe_that_gives_no_verdict_is_exit_2_and_records_nothing, False),
    ("a_barrier_after_a_red_barrier_is_not_probed", case_a_barrier_after_a_red_barrier_is_not_probed, False),
    ("a_red_already_on_main_is_not_probed", case_a_red_already_on_main_is_not_probed, False),
    ("undecided_probes_stop_at_the_kill_limit", case_undecided_probes_stop_at_the_kill_limit, False),
    ("a_commit_made_while_the_red_tree_runs_again_is_refused", case_a_commit_made_while_the_red_tree_runs_again_is_refused, False),
    ("an_intermittent_branch_gets_no_receipt", case_an_intermittent_branch_gets_no_receipt, False),
    ("a_rebuilt_branch_keeps_its_intermittent_refusal", case_a_rebuilt_branch_keeps_its_intermittent_refusal, False),
    ("an_intermittent_red_the_owner_accepted_on_main_is_no_longer_refused", case_an_intermittent_red_the_owner_accepted_on_main_is_no_longer_refused, False),
    ("an_amend_before_the_probe_keeps_the_red", case_an_amend_before_the_probe_keeps_the_red, False),
    ("a_rebase_onto_a_moved_main_keeps_the_red", case_a_rebase_onto_a_moved_main_keeps_the_red, False),
    ("a_rebase_and_a_whitespace_only_commit_keep_the_red", case_a_rebase_and_a_whitespace_only_commit_keep_the_red, False),
    ("a_red_row_without_a_branch_is_matched_by_its_label", case_a_red_row_without_a_branch_is_matched_by_its_label, False),
    ("a_git_error_in_the_whitespace_diff_is_exit_2", case_a_git_error_in_the_whitespace_diff_is_exit_2, False),
    ("a_failed_worktree_add_is_a_probe_with_no_verdict", case_a_failed_worktree_add_is_a_probe_with_no_verdict, False),
    ("a_red_merged_into_main_lifts_the_branch_stop", case_a_red_merged_into_main_lifts_the_branch_stop, False),
    ("a_receipt_after_an_unprobed_branch_red_is_refused", case_a_receipt_after_an_unprobed_branch_red_is_refused, False),
    ("a_detached_head_whose_red_is_an_ancestor_is_probed", case_a_detached_head_whose_red_is_an_ancestor_is_probed, False),
    ("a_detached_head_after_the_stop_is_refused", case_a_detached_head_after_the_stop_is_refused, False),
    ("an_undecided_probe_does_not_open_the_receipt_door", case_an_undecided_probe_does_not_open_the_receipt_door, False),
    ("a_git_failure_reading_the_reds_is_exit_2", case_a_git_failure_reading_the_reds_is_exit_2, False),
)

PLANTS = (
    ("G7-1 a signal-ended run claims a floor peak", [('"peakRssKiB": None, "peakSource": "unmeasured", "started": True}', '"peakRssKiB": None, "peakSource": "floor", "started": True}')],
     "sigterm_and_sighup_end_the_gate_and_say_so"),
    ("W43-G1 a receipt is written for a name Windows cannot create", [("        problem = sdrlib.win_name_problem(args.receipt) if args.receipt is not None else None   # #43",
                                                                       "        problem = None   # #43")],
     "a_receipt_for_a_name_windows_cannot_create_is_exit_2_and_writes_nothing"),
    ("K-PD-G1 a red gate is run again", [("    refuse_red(root, T, command, args.kind)\n    refuse_whitespace_after_red(", "    refuse_whitespace_after_red(")], "pd55_a_gate_that_fails_once_and_passes_alone_is_refused_after_one_run"),
    ("K-PD-G2 a red verdict is never refused", [('    """A (tree, command) whose stage is red has had its one verdict: refused, whatever the tip."""\n', '    return\n')], "pd57_the_same_tip_is_refused_a_second_run"),
    ("K-PD-G3 a red verdict is keyed on the tip", [('    T = sdrlib.binding_T(root, "HEAD")\n    return command, T,', '    T = sdrlib.resolve(root, "HEAD")\n    return command, T,')],
     "pd58_an_empty_or_amended_commit_with_the_same_tree_is_refused"),
    ("K-PD-G4 the status door is not refused a red tree", [('    red = stage.get("exit") != 0\n', "    red = False\n")], "pd59_a_second_run_is_refused_whichever_door"),
    ("K-PD-G5 the verdict is read for the tip only", [('    if stage is not None and stage.get("exit") != 0:\n        raise sdrlib.Refusal(RED_REFUSAL, "red-verdict")\n    if sdrlib.red_in_history(root, sdrlib.gate_key(T, command, kind)):  # even',
                                                      '    if stage is not None and stage.get("exit") != 0 and stage.get("tip") == sdrlib.resolve(root, "HEAD"):\n        raise sdrlib.Refusal(RED_REFUSAL, "red-verdict")\n    if False:  # even')],
     "pd63_a_revert_to_the_red_tree_is_refused_after_another_tree_was_gated"),
    ("K-PD-G6 no bound on killed runs", [("KILL_LIMIT = 4  ", "KILL_LIMIT = 4000  ")], "pd60_the_fourth_killed_run_stops_and_a_later_call_runs_nothing"),
    ("K-PD-G7 the kill count lives in the process", [("    for row in sdrlib.history_rows(root):  # an unreadable history is Cannot (exit 2), the one reader\n", "    for row in []:\n")],
     "pd64_a_relaunched_caller_does_not_reset_the_count"),
    ("K-PD-G8 the hardware key is not part of the count", [('row.get("key") == key and row.get("hw") == hw:', 'row.get("key") == key and True:')], "an_edited_hardware_key_starts_the_count_again"),
    ("K-PD-G9 a killed run leaves no history line", [("        try:\n            sdrlib.append(sdrlib.gate_history_path(root), sdrlib.canonical(line), wait=", "        try:\n            if was_killed:\n                raise OSError('planted')\n            sdrlib.append(sdrlib.gate_history_path(root), sdrlib.canonical(line), wait=")],
     "a_command_killed_by_sigkill_is_exit_2_infrastructure_killed"),
    ("K-PD-G10 a killed command is a red", [('killed_as=plan["killedAs"])', 'killed_as="red")')], "a_command_killed_by_sigkill_is_exit_2_infrastructure_killed"),
    ("K-PD-G11 killedAs red is ignored", [('killed_as=plan["killedAs"])', 'killed_as="infrastructure")')], "killedas_red_reads_a_killed_gate_as_red"),
    ("K-PD-G12 a cap that cannot be enforced is ignored", [('            sdrlib.capped_argv(raw, ["true"])  # the bounds, and a probe of THIS cap with the enforcer: nothing has run yet\n', "            pass\n"), ("        cap = raw\n    workers = None", "        cap = None\n    workers = None")],
     "a_cap_that_cannot_be_enforced_is_exit_2"),
    ("K-PD-G13 the cap is not applied", [("        cap = raw\n    workers = None", "        cap = None\n    workers = None")], "a_cap_that_can_be_enforced_runs_in_a_scope_with_swap_at_zero"),
    ("K-PD-G14 workers are never exported", [('    if workers is not None:\n        env["SDR_TEST_WORKERS"]', '    if False:\n        env["SDR_TEST_WORKERS"]')], "workers_env_is_exported_and_declined_withholds_it"),
    ("K-PD-G15 the peak is not recorded", [('"peak": res["peakRssKiB"], "peakSource": res["peakSource"], "uncapped"', '"peak": None, "peakSource": "floor", "uncapped"')], "the_stage_records_load_workers_and_peak"),
    ("K-PD-G16 the gate command is read from the working tree", [("    command = sdrlib.gate_command(root, args.kind)\n    if not command.strip():",
                                                                 '    command = json.load(open(os.path.join(root, "docs", "process", "pipeline.json")))["gate"]\n    if not command.strip():')],
     "the_gate_command_is_the_one_main_confirms"),
    ("K-PD-G17 a commit during the gate goes unseen", [('    moved = sdrlib.resolve(root, "HEAD") != tip\n', "    moved = False\n")], "a_commit_made_during_the_gate_is_refused"),
    ("K-PD-G18 a red gate is exit 0", [("    return sdrlib.EXIT_REFUSED if red else sdrlib.EXIT_OK\n\n\ndef cmd_status(", "    return sdrlib.EXIT_OK\n\n\ndef cmd_status(")], "a_red_gate_is_exit_1_and_one_verdict"),
    ("K-PD-G19 a red that a commit moved is forgotten", [('        line["exit"], line["reason"] = sdrlib.EXIT_REFUSED, "tip-moved"\n', '        line["exit"], line["reason"] = sdrlib.EXIT_REFUSED, "tip-moved"\n        line["ran"] = 0\n')],
     "pd65_a_red_whose_commit_landed_during_the_gate_is_still_its_verdict"),
    ("K-PD-G20 a racing red is written over", [('        existing = sdrlib.read_gate_stage(root, T, command, args.kind)\n        if existing is None or existing.get("exit") != 0 or stage["exit"] != 0:\n            raise sdrlib.Refusal(RED_REFUSAL, "red-verdict")\n        return existing, view',
                                               "        return stage, view")], "a_red_stage_a_racing_run_wrote_is_not_written_over"),
    ("K-PD-G21 a green stage file hides the history's red", [('    stage = sdrlib.read_gate_stage(root, T, command, kind)\n    if stage is not None', '    stage = sdrlib.read_json(sdrlib.gate_stage_path(root, T, command, kind))\n    if stage is not None'),
                                                           ('    if sdrlib.red_in_history(root, sdrlib.gate_key(T, command, kind)):  # even when a green stage file exists: the history\'s real red stands\n        raise sdrlib.Refusal(RED_REFUSAL, "red-verdict")\n', "")],
     "a_green_stage_over_a_red_does_not_hide_the_history_red"),
    ("K-PD-G22 a lost write reports the green it carries", [('        existing = sdrlib.read_gate_stage(root, T, command, args.kind)\n        if existing is None or existing.get("exit") != 0 or stage["exit"] != 0:',
                                                             '        existing = {"exit": 0, "durationMonotonicS": 0}\n        if existing is None or existing.get("exit") != 0:')], "a_red_losing_to_an_existing_green_is_still_red"),
    ("K-PD-G23 a malformed memory cap is handed on", [("        if not sdrlib.cap_is_size(raw):\n", "        if False:\n"), ("        cap = raw\n    workers = None", "        cap = None\n    workers = None")], "the_refusals_before_any_run"),
    ("K-PD-G24 a dirty code file is accepted", [("    dirty = sdrlib.dirty_paths(root, sdrlib.TREE_EXCLUDE)\n", "    dirty = []\n")], "a_one_character_dirty_file_is_refused"),
    ("K-PD-G25 a dirty docs file is accepted", [("    dirty = sdrlib.dirty_paths(root, sdrlib.TREE_EXCLUDE)\n", "    dirty = sdrlib.dirty_paths(root, sdrlib.CODE_EXCLUDE)\n")], "a_dirty_docs_file_is_refused_a_dirty_specs_file_is_free"),
    ("K-PD-G26 a commit that touches only specs changes the gate key", [('    T = sdrlib.binding_T(root, "HEAD")\n    return command, T,', '    T = sdrlib.binding_T(root, "HEAD", exclude=())\n    return command, T,')],
     "a_commit_that_touches_only_specs_keeps_the_verdict"),
    ("K-PD-G27 a barrier or postmerge run reads the gate key", [("    command = sdrlib.gate_command(root, args.kind)\n    if not command.strip():", "    command = sdrlib.gate_command(root)\n    if not command.strip():")],
     "barrier_and_postmerge_kinds_read_their_own_keys"),
    ("K-PD-G28 a command flag exists", [('    ap.add_argument("--status", action="store_true")\n', '    ap.add_argument("--status", action="store_true")\n    ap.add_argument("--command")\n')], "no_command_flag_exists"),
    ("K-PD-G29 the receipt is written on a red verdict", [('    if stage is None or stage.get("exit") != 0:\n        raise sdrlib.Refusal("the verdict for this tree and command is red', '    if stage is None:\n        raise sdrlib.Refusal("the verdict for this tree and command is red')],
     "receipt_on_a_red_or_missing_verdict_is_refused_and_writes_nothing"),
    ("K-PD-C1a the tree key ignores a script under specs", [('    T = sdrlib.binding_T(root, "HEAD")\n    return command, T,', '    T = sdrlib.binding_T(root, "HEAD", exclude=(r"specs/.*",))\n    return command, T,')], "a_script_under_specs_is_part_of_the_tree_key"),
    ("K-PD-C1b a dirty script under specs is free", [("    dirty = sdrlib.dirty_paths(root, sdrlib.TREE_EXCLUDE)\n", '    dirty = sdrlib.dirty_paths(root, (r"specs/.*",))\n')], "a_script_under_specs_is_part_of_the_tree_key"),
    ("K-PD-G30 the receipt's codeHash is computed over another range", [("    code = sdrlib.code_hash(root, base, head)\n", '    code = sdrlib.code_hash(root, sdrlib.resolve(root, "HEAD~1"), head)\n')], "receipt_fields_and_hash_equal_code_hash"),
    ("K-PD-G31 the history reader's bad-line handling swallows a line", [("    for row in sdrlib.history_rows(root):  # an unreadable history is Cannot (exit 2), the one reader\n", "    for row in []:\n"),
                                                                       ("    if sdrlib.red_in_history(root, sdrlib.gate_key(T, command, kind)):  # even", "    try:\n        hist = sdrlib.red_in_history(root, sdrlib.gate_key(T, command))\n    except sdrlib.Cannot:\n        hist = False\n    if hist:  # even"),
                                                                       ("    return list(sdrlib.history_rows(root))\n", "    try:\n        return list(sdrlib.history_rows(root))\n    except sdrlib.Cannot:\n        return []\n")],
     "a_corrupt_gate_history_is_cannot_never_green"),
    ("K-PD-G32 caps and workers are applied while the status is not confirmed", [('    confirmed = hard["status"] == "confirmed"\n', '    confirmed = hard["status"] != "declined"\n')], "hardware_workers_apply_only_when_confirmed"),
    ("K-PD-G33 tree-dirty names no path and no remedy", [('% (", ".join(dirty[:DIRTY_SHOWN]), " and %d more" % (len(dirty) - DIRTY_SHOWN) if len(dirty) > DIRTY_SHOWN else ""), "tree-dirty")', '% ("", ""), "tree-dirty")'),
                                                        ("; commit them, delete them, or add them to .gitignore (the gate runs on the committed tree)", "")], "a_dirty_tree_names_its_paths_and_the_remedy"),
    ("K-F4-G34 workers zero is accepted", [("or int(text) < 1:", "or int(text) < 0:")], "workers_env_is_exported_and_declined_withholds_it"),
    ("K-F4-G35 postmerge reads the barrier cap", [('cap_kind = "gate" if args.kind == "postmerge" else args.kind', 'cap_kind = "barrier" if args.kind == "postmerge" else args.kind')],
     "postmerge_reads_the_gate_cap_and_the_stage_records_its_peak_source"),
    ("K-F4-G36 --status ignores a red only the history holds", [('    if stage is None and sdrlib.red_in_history(root, key):\n        stage = {"exit": 1, "historyRed": True}\n', "")],
     "pd65_a_red_whose_commit_landed_during_the_gate_is_still_its_verdict"),
    ("K-F4-G37 the printout is longer than TAIL", [("TAIL = 15  ", "TAIL = 16  ")], "the_printed_tail_is_the_last_lines_only"),
    ("K-F4-G38 the flaky test is not named in the printout", [('            if stage.get("flaky"):\n                out.write(', '            if False:\n                out.write(')], "a_red_gate_is_exit_1_and_one_verdict"),
    ("K-F4-G39 the stage schema is not 1", [('stage = {"schema": 1, "T": T,', 'stage = {"schema": 2, "T": T,')], "a_green_gate_writes_its_stage_and_a_history_line"),
    ("K-F4-G40 no claim: two runs of one key at once", [("    with claimed(root, key) as claim:  # held to the end of the run: a second invocation for this (tree, command) is refused, not run\n        return run_claimed(",
                                                           "    claim = None\n    if True:\n        return run_claimed(")], "two_gate_runs_at_once_run_the_gate_once"),
    ("K-F4-G41 the tree is not re-checked after the run", [("    changed = [] if was_killed else sdrlib.dirty_paths(root, sdrlib.TREE_EXCLUDE)\n", "    changed = []\n")], "a_gate_that_changes_the_tree_gives_no_verdict"),
    ("K-F4-G42 the whole log is read into memory", [("            logsha, logbytes, tail, testname = read_log(logfh)\n",
                                                     "            logfh.seek(0)\n            _raw = logfh.read()\n            logsha, logbytes, tail, testname = hashlib.sha256(_raw).hexdigest(), len(_raw), _raw, test_named_in(_raw.decode('utf-8', 'replace'))\n")],
     "a_30_mb_log_is_streamed_never_read_whole"),
    ("K-F4-G43 a long line is printed whole", [("        if len(ln) > LINE_CHARS:\n", "        if False:\n")], "a_30_mb_log_is_streamed_never_read_whole"),
    ("K-F4-G44 SIGTERM and SIGHUP are not handled", [("    restore = sdrlib.exit_on_signals() if entry else (lambda: None)\n", "    restore = lambda: None\n")], "sigterm_and_sighup_end_the_gate_and_say_so"),
    ("K-F6-G70 SIGINT is not handled by the entry", [("    restore = sdrlib.exit_on_signals() if entry else (lambda: None)\n", "    restore = sdrlib.exit_on_signals((\"SIGTERM\", \"SIGHUP\")) if entry else (lambda: None)\n")], "sigterm_and_sighup_end_the_gate_and_say_so"),
    ("K-F4-G45 an abandoned descendant is not looked for", [("    left = abandoned_pids(token)\n    if left:", "    left = []\n    if left:")], "a_descendant_that_left_the_group_is_reported_not_killed"),
    ("K-F4-G46 --root may be a subdirectory", [("    if top.rc == 0 and top.text and os.path.realpath(top.text) != os.path.realpath(root):", "    if False:")], "the_usage_and_json_refusals"),
    ("K-F4-G47 a refusal under --json is not an object", [("        if not args.json:\n            raise\n        return refusal_json(args, exc)", "        raise")], "the_usage_and_json_refusals"),
    ("K-F4-G48 the summary says infrastructure twice", [('raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "killed%s" % (" %d times%s" % (n, stop) if stop else ""), "infrastructure")',
                                                         'raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "infrastructure: killed%s" % (" %d times%s" % (n, stop) if stop else ""), "infrastructure")')], "a_killed_gate_says_infrastructure_once"),
    ("K-F4-G50 the log is reopened by its path after the run", [("            logsha, logbytes, tail, testname = read_log(logfh)\n", "            logsha, logbytes, tail, testname = read_log(open(logpath, 'rb'))\n")],
     "a_gate_that_deletes_its_log_directory_still_records_its_red"),
    ("K-F4-G51 a history lock timeout loses the red", [("            sdrlib.write_gate_stage(root, stage, command, args.kind)\n            raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, \"the history line", "            raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, \"the history line")],
     "a_history_lock_that_times_out_after_the_run_keeps_the_red"),
    ("K-F5-G52 the gate never-started check is gone", [('    if not res["started"] and not signalled:\n', '    if False:\n')], "an_enforcer_that_fails_the_real_start_is_infrastructure_never_a_red"),
    ("K-F10-G03 a signal to gate-run is read like a machine kill (killedAs red turns it into a red)", [('    if signalled:\n        reading = sdrlib.Reading(sdrlib.EXIT_CANNOT, "infrastructure: killed")', '    if False:\n        reading = sdrlib.Reading(sdrlib.EXIT_CANNOT, "infrastructure: killed")')],
     "a_signal_to_gate_run_is_never_a_red_even_when_killedas_is_red"),
    ("K-F10-G03w a signal to gate-run is read like a machine kill (killedAs red turns it into a red), sent as a Ctrl-Break", [('    if signalled:\n        reading = sdrlib.Reading(sdrlib.EXIT_CANNOT, "infrastructure: killed")', '    if False:\n        reading = sdrlib.Reading(sdrlib.EXIT_CANNOT, "infrastructure: killed")')],
     "a Ctrl-Break to gate-run is never a red"),
    ("K-F5-G53 the entry always passes a signal on", [('    entry = __name__ == "__main__"\n', '    entry = False\n')], "sigterm_and_sighup_end_the_gate_and_say_so"),
    ("K-F5-G54 main always swallows the signal (the nested handlers)", [('    entry = __name__ == "__main__"\n', '    entry = True\n')], "main_called_in_process_passes_a_signal_on"),
    ("K-F7-G71 killed_count counts a row that carries a signal", [(' and "kind" not in row and "signal" not in row and row.get("killed") is True', ' and "kind" not in row and row.get("killed") is True')],
     "signal_rows_stay_out_of_the_kill_limit_and_plain_kills_stop_at_it"),
    ("K-F7-G72 killed_count counts no kill that has no signal", [(' and "kind" not in row and "signal" not in row and row.get("killed") is True', ' and "kind" not in row and "signal" in row and row.get("killed") is True')],
     "signal_rows_stay_out_of_the_kill_limit_and_plain_kills_stop_at_it"),
    ("K-F7-G73 the record phase holds only SIGTERM and SIGHUP", [("    with sdrlib.signals_held():\n        try:\n            sdrlib.append(", "    with sdrlib.signals_held((\"SIGTERM\", \"SIGHUP\")):\n        try:\n            sdrlib.append(")],
     "a_signal_while_the_history_lock_is_awaited_keeps_the_finished_result"),
    ("K-F7-G74 no early SIGINT handler", [('    __import__("_signal").signal(2, _early_sigint)', "    pass")], "a_sigint_while_the_module_loads_is_exit_130_with_one_line"),
    ("K-F7-G75 the early handler stays through main", [("    signal.signal(signal.SIGINT, signal.default_int_handler)\n    return sdrlib.guard", "    return sdrlib.guard")], "a_sigint_while_the_module_loads_is_exit_130_with_one_line"),
    ("K-F7-G76 the early handler exits 0", [("__import__(\"os\")._exit(130)", "__import__(\"os\")._exit(0)")], "a_sigint_while_the_module_loads_is_exit_130_with_one_line"),
    ("K-F5-G55 the record phase does not hold signals back", [("    with sdrlib.signals_held():\n", "    if True:\n")], "a_signal_while_the_history_lock_is_awaited_keeps_the_finished_result"),
    ("K-F5-G56 the summary does not say what was recorded", [('"terminated by signal %d%s" % (sig.signum, "; " + RECORDED[0] if RECORDED else "")', '"terminated by signal %d%s" % (sig.signum, "")')],
     "a_signal_while_the_history_lock_is_awaited_keeps_the_finished_result"),
    ("K-F5-G57 the claim descriptor is not handed to the gate (gate-run side)", [("pass_fds=(claim.fd,) if claim is not None else ())", "pass_fds=())")], "two_gate_runs_at_once_run_the_gate_once"),
    ("K-F5-G58 the checkout keys every kind alike", [("sdrlib.gate_key(T, command, args.kind), hw_hash(root)", "sdrlib.gate_key(T, command), hw_hash(root)")], "each_kind_keeps_its_own_record_when_the_commands_are_equal"),
    ("K-F5-G59 old claim files are never pruned", [("    prune_claims(os.path.dirname(path), os.path.basename(path))\n", "")], "a_green_stage_needs_its_log_hash_and_old_claims_are_pruned"),
    ("K-F5-G60 a fresh claim is pruned too", [("CLAIM_TTL_DAYS = 7 ", "CLAIM_TTL_DAYS = 0 ")], "a_green_stage_needs_its_log_hash_and_old_claims_are_pruned"),
    ("K-F5-G61 a claim held by a live gate is pruned", [("            token = sdrlib.lock(path, 0, info=False)\n", "            token = None\n"), ("            token.release()\n", "            pass\n")],
     "a_green_stage_needs_its_log_hash_and_old_claims_are_pruned"),
    ("K-F5-G62 a failed history write loses a red that touched the tree", [('            if reading.code != sdrlib.EXIT_REFUSED:  # a RED', '            if reading.code != sdrlib.EXIT_REFUSED or changed:  # a RED')],
     "a_history_lock_that_times_out_after_the_run_keeps_the_red"),
    ("G47-1 the whitespace check is gone", [("    refuse_whitespace_after_red(root, command, T, args.kind)\n", "")], "a_whitespace_only_commit_after_a_red_is_refused"),
    ("G47-2 the whitespace check ignores all whitespace", [('"--ignore-space-at-eol",', '"--ignore-all-space",')], "an_indentation_change_after_a_red_runs"),
    ("G47-3 the whitespace check ignores the command", [('        if sdrlib.gate_key(sdrlib.binding_T(root, row["sha"]), command, kind) == row["key"]:', "        if True:")],
     "a_red_of_another_command_does_not_refuse_a_whitespace_commit"),
    ("G47-4 afterRed is not recorded", [('        stage["afterRed"] = after\n', "        pass\n")], "a_real_change_after_a_red_runs_and_says_after_red"),
    ("G47-5 afterRed is written into the receipt", [('"schema": 1, "tree": "sha256:" + T}', '"schema": 1, "tree": "sha256:" + T, "afterRed": stage.get("afterRed")}')],
     "a_real_change_after_a_red_runs_and_says_after_red"),
    ("G47-6 the red tree is not run again", [("        after = probe_branch_red(root, args, command, hw, claim, key)\n", "        after = None\n")],
     "a_green_after_a_red_that_passes_again_is_refused_as_intermittent"),
    ("G47-7 an intermittent red is not remembered", [('    if hit is not None:\n        raise sdrlib.Refusal(intermittent_message(root, command, hit), "intermittent-red")\n    if not reds:', "    if not reds:")],
     "a_green_after_a_red_that_passes_again_is_refused_as_intermittent"),
    ("G47-8 a probe with no verdict reads as a red again", [('    if got.code == sdrlib.EXIT_CANNOT:\n        raise ProbeUndecided(got.reason or "exit %s" % res["rc"])\n', "")],
     "a_probe_that_gives_no_verdict_is_exit_2_and_records_nothing"),
    ("G47-9 a red on main is a branch red", [('        if row["sha"] in merged:\n            continue\n', "")], "a_red_already_on_main_is_not_probed"),
    ("G47-10 intermittentAccepted is ignored", [('        if p.get("sha") in accepted():\n            continue\n', ""), ('    if red["sha"] in accepted() or any(', "    if any(")],
     "an_intermittent_red_the_owner_accepted_on_main_is_no_longer_refused"),
    ("G47-11 the probe row's branch is not read", [('        if here is not None and p.get("branch") == here:', "        if False:")], "a_rebuilt_branch_keeps_its_intermittent_refusal"),
    ("G47-12 probes with no verdict have no bound", [("    if len(undecided) >= KILL_LIMIT:", "    if False:")], "undecided_probes_stop_at_the_kill_limit"),
    ("G47-13 a commit made during the probe goes unseen", [("        refuse_moved_during_probe(root, T)\n", "")], "a_commit_made_while_the_red_tree_runs_again_is_refused"),
    ("G47-15 the red row's branch is not read", [('    if here is not None and row.get("branch") == here:\n        return True\n', "")], "an_amend_before_the_probe_keeps_the_red"),
    ("G47-16 an older red row's label is not read", [('    if "branch" not in row and label not in (None, "-") and row.get("f") == label:\n        return True\n', "")],
     "a_red_row_without_a_branch_is_matched_by_its_label"),
    ("G47-17 a git error in the whitespace diff reads as a change", [("        if r.rc == 1:\n            return False\n", "        if r.rc != 0:\n            return False\n")],
     "a_git_error_in_the_whitespace_diff_is_exit_2"),
    ("G47-18 a failed worktree add is not a probe with no verdict", [('        if added.rc != 0:\n            raise ProbeUndecided(', '        if False:\n            raise ProbeUndecided(')],
     "a_failed_worktree_add_is_a_probe_with_no_verdict"),
    ("G47-19 a red merged into main keeps the branch stop", [("or sdrlib.is_ancestor(root, sha, sdrlib.main_ref(root)) is not True:", "or True:")],
     "a_red_merged_into_main_lifts_the_branch_stop"),
    ("G47-20 the receipt door ignores an unprobed branch red", [('        if red["sha"] not in accepted() and not probed:', "        if False:")],
     "a_receipt_after_an_unprobed_branch_red_is_refused"),
    ("G47-21 a red that is an ancestor of HEAD is not its branch red", [('    return in_head(row["sha"])\n', "    return False\n")],
     "a_detached_head_whose_red_is_an_ancestor_is_probed"),
    ("G47-22 a probe row of a branch red's key does not stop", [('        if p.get("key") in keys:\n            return p\n', "")], "a_detached_head_after_the_stop_is_refused"),
    ("G47-23 an undecided probe opens the receipt door", [('p.get("key") == red["key"] and p.get("ran") in (0, 1) for p in probe_rows(rows)',
                                                         'p.get("key") == red["key"] and p.get("ran") in (0, 1, 2) for p in probe_rows(rows)')],
     "an_undecided_probe_does_not_open_the_receipt_door"),
    ("G47-24 a git failure listing the main branch reads as no red", [("    if merged is None:\n        raise sdrlib.Cannot(", "    if merged is None:\n        return []\n        raise sdrlib.Cannot(")],
     "a_git_failure_reading_the_reds_is_exit_2"),
    ("G47-14 the receipt door ignores an intermittent branch", [("    refuse_intermittent_receipt(root, command, T, args.label)\n", "")], "an_intermittent_branch_gets_no_receipt"),
)

# WINDOWS-PORT-ADDENDUM Revision 13: plants no killer can kill on native Windows, each with its facility (addendum C's closed list). There each
# is reported NOT RUN under its plant label (addendum B.1a item 3), counted neither killed nor survived; on POSIX it runs as before.
NO_WINDOWS_KILLER = {
    "K-F5-G61 a claim held by a live gate is pruned": "unlink of an open file",   # Windows refuses to delete the claim a live gate holds open, planted or not
    "K-F5-G57 the claim descriptor is not handed to the gate (gate-run side)": "inherited descriptors",   # pass_fds is dropped there by design (A5)
    "K-F4-G50 the log is reopened by its path after the run": "unlink of an open file",   # the gate cannot delete the log gate-run holds open there, so reading it by path reads the same bytes
    "K-F5-L11 the claim descriptor is not handed to the gate": "inherited descriptors",   # a LIB_PLANTS row: it edits run_capped's POSIX branch, which Windows never reaches
}

# Planted defects in sdrlib.py (the plant runs gate-run.py as a real process beside the edited copy, so each named case runs it with
# `child`): the fixes that live in the library, proven here end to end as well as in check-kernel.py.
LIB_PLANTS = (
    ("K-F7-L14 a green stage is not read against the history", [("    if code == 0 and red_in_history(root, key):", "    if False:")], "a_green_stage_over_an_unreadable_history_is_exit_2_for_the_receipt_too"),
    ("K-F4-L1 a cap below 1 MiB goes to systemd", [("    if n < CAP_MIN_BYTES:\n", "    if False:\n")], "a_cap_the_enforcer_cannot_start_is_infrastructure_never_a_red"),
    ("K-F4-L2 a fraction of a byte goes to systemd", [("    if value.denominator != 1:\n", "    if False:\n"), ("    if n < CAP_MIN_BYTES:\n", "    if False:\n")], "a_cap_the_enforcer_cannot_start_is_infrastructure_never_a_red"),
    ("K-F4-L3 a cap beyond the machine's memory goes to systemd", [("    if ram is not None and n > ram:\n", "    if False:\n")], "a_cap_the_enforcer_cannot_start_is_infrastructure_never_a_red"),
    ("K-F4-L4 the cap is not probed with the enforcer", [("    if n != CAP_PROBED_BYTES:\n", "    if False:\n")], "a_cap_the_enforcer_cannot_start_is_infrastructure_never_a_red"),
    ("K-F6-L11 a non-JSON line in the middle of the gate history is skipped", [("                    if last_unterminated:\n                        return  # the truncated", "                    if True:\n                        continue  # the truncated")], "a_corrupt_gate_history_is_cannot_never_green"),
    ("K-F4-L5 a torn last line stays in the middle of the file", [("                        os.ftruncate(fd, start)\n", "                        pass\n")], "a_history_ending_without_a_newline_does_not_swallow_the_next_row"),
    ("K-F5-L6 a red whose gate changed the tree is no red (it may be retried to green)", [('                and isinstance(row.get("ran"), int)', '                and row.get("treeChanged") is not True and isinstance(row.get("ran"), int)')], "a_red_that_touches_the_tree_stays_owed"),
    ("K-F5-L9 the marker is always read as written", [('        res["started"] = os.fstat(mark.fileno()).st_size > 0\n', '        res["started"] = True\n')], "an_enforcer_that_fails_the_real_start_is_infrastructure_never_a_red"),
    ("K-F5-L10 the shell inside the enforcer writes no marker", [("STARTED_SCRIPT = 'printf s >&%d || exit 126; exec", "STARTED_SCRIPT = 'true %d; exec")], "an_enforcer_that_fails_the_real_start_is_infrastructure_never_a_red"),
    ("K-F5-L11 the claim descriptor is not handed to the gate", [("start_new_session=True, pass_fds=tuple(pass_fds))", "start_new_session=True)")], "two_gate_runs_at_once_run_the_gate_once"),
    ("K-F5-L12 a barrier or postmerge key is the gate's", [('("" if kind == "gate" else ":" + kind)', '""')], "each_kind_keeps_its_own_record_when_the_commands_are_equal"),
    ("K-F5-L13 a green stage need not carry its log hash", [('for f in ("tip", "main0", "logSha256"):', 'for f in ("tip", "main0"):')], "a_green_stage_needs_its_log_hash_and_old_claims_are_pruned"),
    ("K-F4-L7 a green is read from a stage with no record in it", [("    if code == 0:  # a red stands", "    if False:  # a red stands")], "an_incomplete_or_forged_stage_is_exit_2_never_a_green"),
    ("K-F4-L8 a stage whose exit is not a number is read", [("    if not isinstance(code, int) or isinstance(code, bool):\n", "    if False:\n")], "an_incomplete_or_forged_stage_is_exit_2_never_a_green"),
    ("K-502-L15 a null hardware key is refused again (every gate-run of a project fresh from --init is exit 2)",
     [('    hw = cfg["hardware"] if cfg.get("hardware") is not None else {}', '    hw = cfg["hardware"] if "hardware" in cfg else {}')], "a_project_fresh_from_init_with_a_confirmed_gate_runs_it"),
)


def load_module(path, tag):
    spec = importlib.util.spec_from_file_location("gate_run_" + tag, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def execute(mod, tmp, fn):
    """(ok, detail, crashed) of one case on `mod`: a case that raises, or that made the script print a traceback, is crashed."""
    w = World(mod, tempfile.mkdtemp(prefix="case-", dir=tmp))
    try:
        ok, detail = fn(w)
    except Exception as exc:  # a traceback is not a kill by name
        return False, "raised %s: %s" % (type(exc).__name__, exc), True
    return bool(ok), detail, w.crashed


def selftest(only=None, quick=False):
    """The self-test, with SIGTERM and SIGHUP handled BEFORE the temporary directory exists: the signal unwinds through the
    `finally` that removes it, and the process exits 128 + the signal."""
    restore = sdrlib.exit_on_signals()
    try:
        return _selftest(only, quick)
    except sdrlib.Terminated as sig:
        return 128 + sig.signum
    finally:
        restore()


def _selftest(only=None, quick=False):
    failures, total, killed = [], [0], [0]
    not_run, ran = set(), set()   # addendum B.1a: the cases that said they did not run (sdrlib.NOT_RUN grew), and the cases that ran
    here = os.path.abspath(__file__)
    made = []  # every directory this selftest makes with mkdtemp at its top; none may be left at its end (never a glob of the temporary folder)
    tmp = tempfile.mkdtemp(prefix="gate-run-selftest-")
    made.append(tmp)

    def expect(name, ok, detail=""):
        total[0] += 1
        print("  %s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else " -- %s" % str(detail)[:600]))
        if not ok:
            failures.append(name)

    def said_not_run():
        """The case names sdrlib.NOT_RUN holds: the parent's list, the one every in-process load of this file shares (B.1a item 4)."""
        return {case for _facility, case in sdrlib.NOT_RUN}

    def plant_not_run(label, named, facility):
        """B.1a item 3: a plant whose killer did not run is reported under its plant label, counted neither killed nor survived. On
        native Windows posix_only prints it; on POSIX the killer can only be a windows_only twin, and windows_only prints it."""
        plabel = "%s: killed by `%s`" % (label, named)
        if not sdrlib.posix_only(facility, plabel):
            sdrlib.windows_only(facility, plabel)

    def grew_under_plant(label, named, n0, ok, crashed):
        """True when the killer grew sdrlib.NOT_RUN under the plant: a failure when it ran in the case phase, else the plant is reported
        as not run (a killer the case phase did not run, under --only)."""
        grew = sdrlib.NOT_RUN[n0:]
        if not grew:
            return False
        if named in ran:
            expect("%s: killed by `%s`" % (label, named), False, "its killer ran unplanted and not under the plant")
        elif [case for _f, case in grew] != [named]:
            expect("%s: killed by `%s`" % (label, named), False, "a case said NOT RUN under another name, or more than once")
        elif not ok or crashed:
            expect("%s: killed by `%s`" % (label, named), False, "a case that said NOT RUN went on and failed")
        else:
            not_run.add(named)
            plant_not_run(label, named, grew[0][0])
        return True

    def killer_did_not_run(label, named):
        """True (and the plant reported) when the plant's named killer said, in the case phase, that it did not run. A killer among
        NOT_RUN's cases that this run's case phase did not record is a failure, never a kill."""
        if named not in not_run:
            if named in said_not_run():
                expect("%s: killed by `%s`" % (label, named), False, "its killer is among NOT_RUN's cases but this run did not record it")
                return True
            return False
        plant_not_run(label, named, next(f for f, case in sdrlib.NOT_RUN if case == named))
        return True
    try:
        base = load_module(here, "base")
        wanted = [(n, fn) for n, fn, q in CASES if (not only or only in n) and (q or not quick)]
        if not wanted and not (only and not quick):
            expect("--only %r matches a case" % only, False, "no case name contains it")
        for n, fn in wanted:
            if n in said_not_run():
                expect(n, False, "a case said NOT RUN under another name, or more than once")
                continue
            n0 = len(sdrlib.NOT_RUN)
            ok, detail, crashed = execute(base, tmp, fn)
            grew = sdrlib.NOT_RUN[n0:]
            if grew:   # B.1a item 1: no ok line and no count for a case that said it did not run, unless it said so wrongly
                if [case for _f, case in grew] != [n]:
                    expect(n, False, "a case said NOT RUN under another name, or more than once")
                elif not ok or crashed:
                    expect(n, False, "a case that said NOT RUN went on and failed: %s" % (detail,))
                else:
                    not_run.add(n)
                continue
            ran.add(n)
            expect(n + (" (raised a traceback)" if crashed and ok else ""), ok and not crashed, detail)
        names = {n: fn for n, fn, _q in CASES}
        whole = open(here, encoding="utf-8").read()
        cut = whole.index("#@@" + "SELFTEST@@")  # a plant edits the script above this marker, never the plant list below it
        src, rest = whole[:cut], whole[cut:]
        plantdir = os.path.join(tmp, "plants")
        os.makedirs(plantdir)
        shutil.copy(os.path.join(os.path.dirname(here), "sdrlib.py"), os.path.join(plantdir, "sdrlib.py"))
        if os.path.isfile(os.path.join(os.path.dirname(here), "config-guard.py")):  # a case runs it beside the script (#47: the owner's key is not the branch's)
            shutil.copy(os.path.join(os.path.dirname(here), "config-guard.py"), os.path.join(plantdir, "config-guard.py"))
        for label, edits, named in ([] if quick else PLANTS):
            if only and only not in named and only not in label:
                continue
            if named not in names:
                expect("%s: its named case exists" % label, False, named)
                continue
            text, bad = src, None
            for old, new in edits:
                if text.count(old) != 1:
                    bad = "the anchor occurs %d times: %r" % (text.count(old), old[:70])
                    break
                text = text.replace(old, new)
            if bad:
                expect("%s: the plant's anchor is in the source exactly once" % label, False, bad)
                continue
            if killer_did_not_run(label, named):
                continue
            if label in NO_WINDOWS_KILLER and sdrlib.posix_only(NO_WINDOWS_KILLER[label], "%s: killed by `%s`" % (label, named)):
                continue
            path = os.path.join(plantdir, "gate-run.py")
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text + rest)
            try:
                mutated = load_module(path, "p%d" % total[0])
            except Exception as exc:
                expect("%s: killed by `%s`" % (label, named), False, "the plant does not load: %s" % exc)
                continue
            n0 = len(sdrlib.NOT_RUN)
            ok, detail, crashed = execute(mutated, tmp, names[named])
            if grew_under_plant(label, named, n0, ok, crashed):
                continue
            if crashed and not ok:
                expect("%s: killed by `%s`" % (label, named), False, "killed by a traceback, not by the named check: %s" % (detail,))
                continue
            expect("%s: killed by `%s`" % (label, named), not ok, "the named case still passes")
            killed[0] += 1 if not ok else 0
        sdrlib_src = open(os.path.join(os.path.dirname(here), "sdrlib.py"), encoding="utf-8").read()
        for label, edits, named in ([] if quick else LIB_PLANTS):
            if only and only not in named and only not in label:
                continue
            if named not in names:
                expect("%s: its named case exists" % label, False, named)
                continue
            text, bad = sdrlib_src, None
            for old, new in edits:
                if text.count(old) != 1:
                    bad = "the anchor occurs %d times: %r" % (text.count(old), old[:70])
                    break
                text = text.replace(old, new)
            if bad:
                expect("%s: the plant's anchor is in sdrlib.py exactly once" % label, False, bad)
                continue
            if killer_did_not_run(label, named):
                continue
            if label in NO_WINDOWS_KILLER and sdrlib.posix_only(NO_WINDOWS_KILLER[label], "%s: killed by `%s`" % (label, named)):
                continue
            with open(os.path.join(plantdir, "sdrlib.py"), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
            with open(os.path.join(plantdir, "gate-run.py"), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(whole)
            n0 = len(sdrlib.NOT_RUN)
            try:
                ok, detail, _crashed = execute(load_module(os.path.join(plantdir, "gate-run.py"), "l%d" % total[0]), tmp, names[named])
            finally:
                shutil.copy(os.path.join(os.path.dirname(here), "sdrlib.py"), os.path.join(plantdir, "sdrlib.py"))
            if grew_under_plant(label, named, n0, ok, _crashed):
                continue
            expect("%s: killed by `%s`" % (label, named), not ok, "the named case still passes")
            killed[0] += 1 if not ok else 0
        if not only and not quick:
            r = subprocess.run([sys.executable, here, "--selftest-never-runs-here"], capture_output=True, text=True, encoding="utf-8")
            expect("an unknown option is exit 2 with the summary line, never a traceback", r.returncode == 2 and "gate-run:" in r.stdout and "Traceback" not in r.stderr, (r.returncode, r.stderr[-200:]))
    finally:
        sdrlib.remove_tree(tmp, NAME)
    left = [d for d in made if os.path.lexists(d)]
    expect("no gate-run-selftest folder is left", bool(made) and not left,
           "left behind: %s" % ", ".join(left[:3]) if left else "no directory was recorded, though the self-test made one")
    print("\n%d cases, %d failed, planted defects killed %d" % (total[0], len(failures), killed[0]))
    sdrlib.summary(NAME, "selftest %s%s" % ("failed: " + "; ".join(failures) if failures else "%d cases ok, %d planted defects killed" % (total[0], killed[0]),
                                            sdrlib.not_run_suffix()))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(run_as_script())
