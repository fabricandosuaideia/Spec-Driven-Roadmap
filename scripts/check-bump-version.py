#!/usr/bin/env python3
# Layer: maintainer
"""Run `bump-version.sh` on a throwaway copy whose release gate is stubbed.

    python3 scripts/check-bump-version.py --selftest
    python3 scripts/check-bump-version.py --selftest --script <another bump-version.sh>

`bump-version.sh` decides what a release is, and until this file it had no test of its own: the only way to see it work was to cut
a release. The self-test builds a tree in its own temporary directory (a copy of the script, three minimal version declarations and
a STUB for each file `release_gate()` names, see below), so the real checks are not in that tree and do not run here: a stub records
that it was called and exits 0, or 1 when the case wants a red gate. The list of stubs is read from the script under test: the
`$REPO_ROOT/scripts/...` paths inside `release_gate` that end .py, .mjs, .js or .sh (scripts/windows-lane.sh: its stub logs its call like
the python one). A step of that form added to the gate later is stubbed too. Every throwaway tree is a git repository (`git init`, no
commit), because the gate's first statement asks git for the common directory its self-test logs go under; every run of the script sets
SDR_WIN_PY to a stub that answers `-3 -c "import sys"` with exit 0 and logs nothing, so the gate's Windows line is a gate line with a call
and no real Windows Python is ever started here. The python stub prints the one key STUB_KEY when asked `--coverage-keys` (what the gate's
coverage block asks), so the coverage line of the gate is called once, and it writes the gate run's directory (`.../sdr/selftest-logs/run.<random>/`) as `run.*/` in what it
logs and compares, so a call of one run can be turned red in another. A step that runs, unguarded, a file of another form under `$REPO_ROOT` finds no such file in the throwaway tree, and
the green cases fail when the gate counts that failure. A step that makes no stub call here (it is behind a file test the throwaway
tree does not satisfy, or it runs something that is not a stub): when its line ends `|| ok=1`, its own gate-line case fails (no
call is found for it, or the script does not end at one); written any other way (`|| { ok=1; }`, say) no case notices it. A program
from outside `$REPO_ROOT` runs for real either way.

A stub is red only for ONE call: the file name and the exact arguments it was started with. One stub can be started by several gate
lines (a python stub that sits directly in `scripts/` by its own line and by the self-test loop with `--selftest`; the stub of
`require_cases.py` by fourteen lines, one key each but for the PowerShell branch's, which names two), so a stub that was red by name
alone could be red on several gate lines at once and no case could tell one line from the other. The calls are read from a green run,
and each one is turned red in turn (the gate must exit 1). Then each gate line that ends `|| ok=1` (the `require_cases.py" check-pipeline`
line only where `node` exists, and of the two installer lines only the one the PATH takes) loses that suffix in a copy of the script,
and the call that
line makes is turned red: the script must still exit non-zero, which holds only while the gate is called plainly, with `set -e` in
force inside it (called on the left of `||`, such a line fails open and the script exits 0). Such a case also requires that the
script ENDED at the red call (it was the last call made and the gate's own last message was not printed), so a line that never ran
cannot pass on another line's call.

Every run of the script is a child in its own session, with its output in a file of the temporary directory (no pipe; one file per
throwaway tree, emptied at the start of each run). The test waits for that child without collecting it, and then, whether it ended,
passed its ceiling or the test was interrupted, sends SIGKILL to the child's process group and collects the child. On Linux it
first lists, through /proc, the other live processes of the child's SESSION. After a run that ended by itself, any such process
fails the case "no run of the script left a process of its own behind": the ones in the child's group were killed with it, the
ones that had left the group for another group of the same session are named with their pid and are NOT killed. The self-test stops
at the first run that passes its ceiling (one FAIL line that names such processes too, exit 1).

Signals. SIGTERM, SIGHUP and, when python's own handler is in place at the start, SIGINT are handled once the handlers are
installed (the first statement of `selftest`, which runs after the imports, the command line and the start-up refusals): the FIRST
one raises an exception that
unwinds to the removal of the temporary directory (by its exact path) and the exit status is 128 + its number (130 for SIGINT);
later ones are ignored until the removal is done. Then the previous handlers are put back, so a signal after that ends the process
the usual way (death by that signal) with the directory already gone. A signal after the summary line therefore gives one of three
outcomes: 128 + its number (it was the first, before the removal began), the cases' own exit (during the removal), or death by the
signal (after it).

NOT covered, and not claimed (this lists what is known; it does not claim to be complete):
- A signal before the handlers are installed (python starting, the imports, the command line): death by that signal, and for SIGINT
  python's own traceback; nothing exists yet to remove.
- A signal in the few statements between the handlers being installed and the `try` that removes: it ends the test with a traceback
  (nothing exists yet to remove).
- SIGKILL of the test: the directory stays, and a run of the script that was going on is left to end by itself.
- A process that leaves the child's session (`setsid`): it is not listed, not killed and not reported.
- A process that leaves the child's group but stays in its session: listed and reported as said above, never killed; when the test
  is interrupted it is not reported either.
- Any process that outlives its run (the two kinds above) can write into the temporary directory during the removal and leave the
  directory behind, and can write into the output file of a later run on the same tree.
- Without /proc the processes of the session are not listed: nothing is reported, the case above is not judged (a `--` line says
  so) and the summary can still be `0 failed`.
- A signal python delivers inside an object finalizer: python prints and drops the exception, the unwinding does not start, and since
  the first signal has then been used up the test ignores further ones until it ends by itself (each run still has its ceiling).
- A SIGINT when the test was started with SIGINT ignored or handled by something else: left as it was.
- A platform without `signal.pthread_sigmask`: a signal in the instant the directory, or a child, is being created can lose it.
- An interruption in the instant between a child being collected and python recording it: the group kill that follows is sent to a
  group number that may no longer be the child's.
- Without `node` the gate does not run its `require_cases.py" check-pipeline` line; that line's case prints a `--` line, is not run,
  the case that turns that call red alone is not run either, and the summary can still be `0 failed`.
- The gate's two installer lines are exclusive (the `if` on `pwsh` or `powershell` being on PATH): only the branch this machine's PATH
  takes is run. Where PowerShell is found the `require_cases.py" installers || ok=1` line (the branch without it) is not run; where
  neither is found the `require_cases.py" installers installers-powershell` line is not run. The line not run prints a `--` line, its
  case is NOT run, and the summary can still be `0 failed`.
- A gate that fails open only in bump mode, on a line after the first, is not noticed: the lines after the first are tried without
  their suffix in gate-only mode alone.
- "Writes nothing in the working tree" under `--gate-only` is judged by the sha256 of the files of the tree, `<git dir>/sdr/` left
  out, where the gate writes its run directory on purpose: a rewrite with the same bytes, a change of mode or time, an empty directory
  and a write outside the tree are not seen.
- After a bump only the three versions and the marketplace's own are read back; the rest of each file is not compared.
- That the gate runs after the three writes is judged on `SKILL.md` alone (what a python stub reads when it is called), not on the
  two manifests.
Started with SIGCHLD ignored the test refuses (exit 2): it could not wait for its children.
Exit codes: 0 every case passed, 1 a case failed, 2 usage or refused to start, 128 + the signal number when interrupted after the
handlers were installed (see above).
"""

import argparse
import hashlib
import importlib.util as _ilu
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

# sdrlib, loaded by path: this script is not one of its importers; it takes the library's git isolation (its throwaway trees are git
# repositories) and nothing else.
sys.dont_write_bytecode = True  # the library is loaded for its helper; no .pyc beside it
_sdrlib_spec = _ilu.spec_from_file_location("sdrlib", os.path.join(os.path.dirname(os.path.abspath(__file__)), "sdrlib.py"))
try:
    sdrlib = _ilu.module_from_spec(_sdrlib_spec)
    _sdrlib_spec.loader.exec_module(sdrlib)
except Exception as _exc:  # a missing or broken library is "could not run" (exit 2), never a traceback with the exit 1 that elsewhere means a finding
    sys.stderr.write("cannot import sdrlib: %s\n" % _exc)
    sys.exit(2)

DECLARATIONS = ("SKILL.md", os.path.join(".claude-plugin", "plugin.json"), os.path.join(".claude-plugin", "marketplace.json"))
RERUN = "bash scripts/bump-version.sh --gate-only"   # written out here on purpose: the test must not follow a reworded script
BUMPED = "The version was bumped"
COUNTED = "release check failed"                     # in the gate's own last message, both modes: printed when a red line was COUNTED and the gate went on to its end
MARKET_OWN_VERSION = "7.7.7"                         # the marketplace's own metadata.version: no bump may move it
STEP_TIMEOUT_S = 120                                 # the ceiling of one run of the script on stubs; a hang is a failure, not a wait

# What stands in for each python file the gate runs. It also writes down the version SKILL.md declares at the moment it is called (the real
# release-entry step reads the version the bump just wrote). The comment line carries the text the gate's scan looks for, so the self-test
# loop finds at least one script and runs it.
PY_STUB = """import os
import re
import sys
# add_argument("--selftest"
name = os.path.basename(__file__)
args = [re.sub(r"/sdr/selftest-logs/run\\.[^/]*/", "/sdr/selftest-logs/run.*/", a) for a in sys.argv[1:]]
log = os.environ.get("BUMP_STUB_LOG")
if log:
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(name + " " + " ".join(args) + "\\n")
if "--coverage-keys" in args:
    print("@STUB_KEY@")
seen, skill = os.environ.get("BUMP_STUB_SEEN"), os.environ.get("BUMP_STUB_SKILL")
if seen and skill:
    import re
    with open(skill, encoding="utf-8") as fh:
        m = re.search(r'^\\s*version: "([^"]+)"', fh.read(), re.M)
    with open(seen, "a", encoding="utf-8") as fh:
        fh.write((m.group(1) if m else "?") + "\\n")
red = os.environ.get("BUMP_STUB_RED") == name and os.environ.get("BUMP_STUB_RED_ARGS") == " ".join(args)
sys.exit(1 if red else 0)
"""
# What stands in for a shell file the gate runs (scripts/windows-lane.sh): it logs its call like the python stub and exits as the case asks.
SH_STUB = """#!/usr/bin/env bash
name="$(basename "$0")"
args="$*"
if [ -n "${BUMP_STUB_LOG:-}" ]; then printf '%s %s\\n' "$name" "$args" >> "$BUMP_STUB_LOG"; fi
if [ "${BUMP_STUB_RED:-}" = "$name" ] && [ "${BUMP_STUB_RED_ARGS:-}" = "$args" ]; then exit 1; fi
exit 0
"""
STUB_KEY = "windows-stub"     # the one key the python stub prints for --coverage-keys (written into the stub where make_tree writes it)
WIN_PY_STUB = "win-py-stub"   # SDR_WIN_PY of every run: one fixed file under the parent, exit 0 for `-3 -c "import sys"`, no log line
WIN_PY_TEXT = "#!/bin/sh\nexit 0\n"
JS_STUB = """import { appendFileSync } from "node:fs";
import { basename } from "node:path";
import { fileURLToPath } from "node:url";
const name = basename(fileURLToPath(import.meta.url));
const args = process.argv.slice(2).join(" ");
if (process.env.BUMP_STUB_LOG) appendFileSync(process.env.BUMP_STUB_LOG, name + " " + args + "\\n");
process.exit(process.env.BUMP_STUB_RED === name && process.env.BUMP_STUB_RED_ARGS === args ? 1 : 0);
"""
RED_STUB = "check-kernel.py"   # the stub the plain red-gate cases turn red, on the call of its own gate line (no argument): one failing step must be enough
GATE_SUFFIX = "|| ok=1"        # what makes a gate line count its failure instead of ending the script
ROOT_TOKEN = '"$REPO_ROOT"'    # how a gate line writes the tree's root: a logged argument equal to the root is compared as this
# The gate lines a PATH can leave unrun: the node suite's (behind `command -v node`) and the two branches of the PowerShell test (exactly one runs).
NODE_LINE = 'require_cases.py" check-pipeline || ok=1'
INSTALLERS_ALONE = 'require_cases.py" installers || ok=1'
INSTALLERS_BOTH = 'require_cases.py" installers installers-powershell || ok=1'
# The file whose presence makes the gate run the conversion guards: without it that gate line would never be called here.
GUARDS_FIXTURE = "scripts/fixtures/conversion/state/docs/ROADMAP.md"


class _Terminated(BaseException):
    """Raised by the signal handler: not an Exception, so `except Exception` does not stop it on its way to the removal."""

    def __init__(self, signum):
        BaseException.__init__(self, signum)
        self.signum = signum


class _Ceiling(Exception):
    """A run of the script passed STEP_TIMEOUT_S: the self-test stops here (see `_selftest`)."""


# The one piece of state the signal handling has. "handled": the signals `_exit_on_signals` took over, computed ONCE there (asking again later would
# no longer find python's own SIGINT handler, because ours replaced it). "unwinding": set by the handler when it raises, and by `selftest` before
# the removal; while it is set the handler returns without raising.
SIGNALS = {"handled": (), "unwinding": False}


def _exit_on_signals():
    """Takes over SIGTERM, SIGHUP where it exists, and SIGINT when python's own handler is in place. The first signal sets SIGNALS["unwinding"] and
    raises (_Terminated, or KeyboardInterrupt for SIGINT); while the flag is set later signals do nothing. So the handler raises once at most after
    this call (nothing in this file clears the flag), which is what the two places that must finish (`_run_group`'s ending of a child, `selftest`'s removal) rely on.
    Returns the function that puts the previous handlers back."""
    sigs = [signal.SIGTERM]
    if hasattr(signal, "SIGHUP"):
        sigs.append(signal.SIGHUP)
    if signal.getsignal(signal.SIGINT) is signal.default_int_handler:
        sigs.append(signal.SIGINT)
    previous = {}

    def restore():
        while previous:
            sig, old = previous.popitem()
            signal.signal(sig, old)

    def handler(signum, _frame):
        if SIGNALS["unwinding"]:
            return
        SIGNALS["unwinding"] = True
        if signum == signal.SIGINT:
            raise KeyboardInterrupt
        raise _Terminated(signum)
    SIGNALS["handled"], SIGNALS["unwinding"] = tuple(sigs), False
    for sig in sigs:
        previous[sig] = signal.signal(sig, handler)
    return restore


def _hold_signals():
    """Holds back the handled signals (they stay pending) and returns the mask to give to `_release_signals`; None where the platform has no mask."""
    if not hasattr(signal, "pthread_sigmask"):
        return None
    return signal.pthread_sigmask(signal.SIG_BLOCK, set(SIGNALS["handled"]))


def _release_signals(old):
    """Puts back the mask `_hold_signals` returned: a signal that came meanwhile is delivered, and its handler runs, here."""
    if old is not None:
        signal.pthread_sigmask(signal.SIG_SETMASK, old)


def gate_files(script_text):
    """The paths under scripts/ ending .py, .mjs, .js or .sh that `release_gate()` of the given script names (comments removed), sorted."""
    m = re.search(r"^release_gate\(\) \{\n(.*?)^\}\n", script_text, re.M | re.S)
    if not m:
        return []
    code = "\n".join(l for l in m.group(1).splitlines() if not l.lstrip().startswith("#"))
    return sorted(set(re.findall(r"\$REPO_ROOT/(scripts/[\w./-]+\.(?:py|mjs|js|sh))", code)))


def gate_lines(script_text):
    """The code lines of `release_gate()` that end GATE_SUFFIX, stripped, in order (comment lines are not code)."""
    m = re.search(r"^release_gate\(\) \{\n(.*?)^\}\n", script_text, re.M | re.S)
    if not m:
        return []
    return [l.strip() for l in m.group(1).splitlines() if not l.lstrip().startswith("#") and l.rstrip().endswith(GATE_SUFFIX)]


def may_make(line, call, root):
    """Whether the gate line could be the one that made the call (name, raw arguments): every argument of the call is written on the line, and the
    line names the file or starts a file it holds in a variable (`python3 "$scr" ...`). A superset on purpose: for the forms the gate has today the
    call the line really makes is in it, and any other call in it is counted by its own, untouched line. A line for which no call is found fails
    its case, and so does one whose own call is not among those found (the case requires that the script ended at a red call).
    Besides a token written as it is on the line: `"$REPO_ROOT"/<rest>` matches a line holding `"$REPO_ROOT/<rest>"`, STUB_KEY a line holding
    `"$wkey"`, a token holding the run directory (`/sdr/selftest-logs/run.*/`) a line holding `"$sdrlogs/`, `"$REPO_ROOT"/.git/sdr/windows-lane`
    a line holding `--git-common-dir)/sdr/windows-lane`, and the SDR_WIN_PY stub's path a line holding `"$winpy"`."""
    name, args = call
    tokens = args.replace(root, ROOT_TOKEN).split()   # the root first, whole: it may hold a space
    by_variable = re.search(r"(?:python3|node)(?: -\w+)* \"\$\w+\"", line) is not None
    return (name in line or by_variable) and all(_token_on(t, line) for t in tokens)


def _token_on(t, line):
    """Whether the logged argument `t` (the root already replaced) is written on the gate line, in any of the forms `may_make` lists."""
    if t in line:
        return True
    if t.startswith(ROOT_TOKEN + "/") and '"$REPO_ROOT/%s"' % t[len(ROOT_TOKEN) + 1:] in line:
        return True
    if t == STUB_KEY and '"$wkey"' in line:
        return True
    if "/sdr/selftest-logs/run.*/" in t and '"$sdrlogs/' in line:
        return True
    if t == ROOT_TOKEN + "/.git/sdr/windows-lane" and "--git-common-dir)/sdr/windows-lane" in line:
        return True
    return os.path.basename(t) == WIN_PY_STUB and '"$winpy"' in line


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def make_tree(parent, script, version, stubs, repository=True):
    """A fresh tree under parent: the script, the three declarations at `version`, one stub per gate file, and (unless `repository` is
    False) `git init`, with no commit: `rev-parse --git-common-dir` answers on an empty repository. Returns its real path (so `$REPO_ROOT`,
    git's absolute answer and the root the cases replace are one string)."""
    root = os.path.realpath(tempfile.mkdtemp(prefix="tree-", dir=parent))
    os.makedirs(os.path.join(root, "scripts"))
    shutil.copyfile(script, os.path.join(root, "scripts", "bump-version.sh"))
    _write(os.path.join(root, "SKILL.md"),
           "---\nname: x\nmetadata:\n  version: \"%s\"\n---\n\nThe prose may name 0.0.1 and it is not a declaration.\n" % version)
    _write(os.path.join(root, ".claude-plugin", "plugin.json"), "{\n  \"name\": \"x\",\n  \"version\": \"%s\"\n}\n" % version)
    _write(os.path.join(root, ".claude-plugin", "marketplace.json"),
           "{\n  \"metadata\": {\n    \"version\": \"%s\"\n  },\n  \"plugins\": [\n    {\n      \"name\": \"x\",\n      \"version\": \"%s\"\n    }\n  ]\n}\n"
           % (MARKET_OWN_VERSION, version))
    for rel in stubs:
        _write(os.path.join(root, *rel.split("/")), PY_STUB.replace("@STUB_KEY@", STUB_KEY) if rel.endswith(".py") else SH_STUB if rel.endswith(".sh") else JS_STUB)
    _write(os.path.join(root, *GUARDS_FIXTURE.split("/")), "# stub\n")
    if repository:
        subprocess.run(["git", "init", "-q", root], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, check=True)
    return root


def digests(root):
    """sha256 of every file of the tree, by relative path, `<root>/.git/sdr/` left out (the gate writes its run directory there by design;
    everything else of `.git` is compared): what `writes nothing in the working tree` is judged by (a new or missing file shows too)."""
    out = {}
    for base, dirs, files in os.walk(root):
        if os.path.relpath(base, root) == ".git" and "sdr" in dirs:
            dirs.remove("sdr")
        for f in files:
            p = os.path.join(base, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, root)] = hashlib.sha256(fh.read()).hexdigest()
    return out


def declared(root):
    """The version each of the three declarations carries now, in DECLARATIONS order, and the marketplace's own version."""
    texts = []
    for rel in DECLARATIONS:
        with open(os.path.join(root, rel), encoding="utf-8") as fh:
            texts.append(fh.read())
    skill = re.search(r"^\s*version: \"([^\"]+)\"", texts[0], re.M)
    plugin = re.search(r"\"version\": \"([^\"]+)\"", texts[1])
    market = re.findall(r"\"version\": \"([^\"]+)\"", texts[2])
    return [skill.group(1) if skill else None, plugin.group(1) if plugin else None, market[1] if len(market) == 2 else None], (market[0] if market else None)


def _session_others(pid):
    """The other live processes of the session `pid` leads, read from /proc (zombies left out), as two lists of pids: those in process group `pid`, and
    those in another group of that session. None when there is no /proc to read (not judged)."""
    if not os.path.isdir("/proc/self"):
        return None
    inside, outside = [], []
    for name in os.listdir("/proc"):
        if not name.isdigit() or int(name) == pid:
            continue
        try:
            with open("/proc/%s/stat" % name, encoding="utf-8", errors="replace") as fh:
                state, _ppid, pgrp, session = fh.read().rsplit(")", 1)[1].split()[:4]
        except (OSError, ValueError, IndexError):
            continue   # it ended while we were reading
        if int(session) == pid and state != "Z":
            (inside if int(pgrp) == pid else outside).append(int(name))
    return inside, outside


def _end_group(proc):
    """Ends what `_run_group` started: lists the other live processes of the child's session, sends SIGKILL to the child's process group, collects the
    child. Returns the listing of `_session_others` (None: not judged, or the child was already collected). The child leads its own session and group
    and has not been collected when the kill is sent (the wait in `_run_group` leaves it as it is; the one exception is the instant named in the
    module docstring), so the group number is still its own. What the kill reaches is that group only: a process the child started that moved to
    another group of the session, or left the session, is not signalled."""
    if proc.returncode is not None:
        return None
    others = _session_others(proc.pid)
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    proc.wait()
    return others


def _run_group(argv, env, cwd, out_path):
    """Run argv in its own session, its output (both streams) in the file out_path. Returns (exit code or None at the ceiling, the output, what
    `_end_group` returned).
    The handled signals are held back in THIS process from before the child is started until `proc` is assigned and the outer `try` is entered;
    the child gets the previous mask back (`preexec_fn`), so it is not deaf to them. The child is waited for WITHOUT being collected (`WNOWAIT`),
    polled every 10 ms. `_end_group` runs in the `finally` of that `try`. If the one exception the handler can raise arrives inside `_end_group`,
    it is run once more: that exception cannot come twice."""
    proc, others, ended = None, None, False
    old = _hold_signals()
    try:
        try:
            with open(out_path, "wb") as sink:
                proc = subprocess.Popen(argv, env=env, cwd=cwd, stdin=subprocess.DEVNULL, stdout=sink, stderr=subprocess.STDOUT, start_new_session=True,
                                        preexec_fn=None if old is None else (lambda: signal.pthread_sigmask(signal.SIG_SETMASK, old)))
        finally:
            _release_signals(old)   # a signal that came meanwhile is delivered here, inside the outer `try`
        end = time.monotonic() + STEP_TIMEOUT_S
        while not ended and time.monotonic() < end:
            ended = os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None
            if not ended:
                time.sleep(0.01)
    finally:
        if proc is not None:
            try:
                others = _end_group(proc)
            except (_Terminated, KeyboardInterrupt):
                _end_group(proc)
                raise
    with open(out_path, encoding="utf-8", errors="replace") as fh:
        out = fh.read()
    if not ended:
        return None, "timed out after %d s\n%s" % (STEP_TIMEOUT_S, out[-400:]), others
    return proc.returncode, out, others


def run_script(root, parent, args, red=False, win_py=None):
    """Run the tree's copy of the script. Returns (exit code, stdout + stderr, the names of the stubs the gate called, in order). `red` is False (a green
    gate), True (the call RED_STUB's own gate line makes) or one call (name, raw arguments). The calls themselves are kept in LAST_CALLS.
    SDR_WIN_PY is always set: to the parent's stub (WIN_PY_STUB), or to `win_py` (a case's missing file): never a real Windows Python."""
    log = os.path.join(parent, "stub-calls-%s.log" % os.path.basename(root))
    if os.path.exists(log):
        os.remove(log)
    seen = os.path.join(parent, "stub-seen-%s.log" % os.path.basename(root))
    if os.path.exists(seen):
        os.remove(seen)
    env = dict(os.environ, BUMP_STUB_LOG=log, BUMP_STUB_SEEN=seen, BUMP_STUB_SKILL=os.path.join(root, DECLARATIONS[0]),
               SDR_WIN_PY=win_py if win_py is not None else os.path.join(parent, WIN_PY_STUB))
    env.pop("BUMP_STUB_RED", None)
    env.pop("BUMP_STUB_RED_ARGS", None)
    if red:
        env["BUMP_STUB_RED"], env["BUMP_STUB_RED_ARGS"] = (RED_STUB, "") if red is True else red
    rc, out, others = _run_group(["bash", os.path.join(root, "scripts", "bump-version.sh")] + list(args), env, root, os.path.join(parent, "output-%s.txt" % os.path.basename(root)))
    left = "" if not others or not others[1] else "; of its session, outside that group and NOT killed: pid %s" % ", ".join(str(x) for x in others[1])
    if rc is None:
        raise _Ceiling("bump-version.sh %s: %s (its process group was sent SIGKILL%s)" % (" ".join(args), out, left))
    RUNS["all"] += 1
    if others is None:
        RUNS["not judged"] += 1
    elif others[0] or others[1]:
        RUNS["left a process"].append("bump-version.sh %s: after it ended, %d other process(es) in its group (killed with it)%s" % (" ".join(args), len(others[0]), left))
    del LAST_SEEN[:]
    if os.path.exists(seen):
        with open(seen, encoding="utf-8") as fh:
            LAST_SEEN.extend(fh.read().split())
    del LAST_CALLS[:]
    if os.path.exists(log):
        with open(log, encoding="utf-8") as fh:
            LAST_CALLS.extend((l.split(" ", 1) + [""])[:2] for l in fh.read().splitlines() if l.strip())
    return rc, out, [c[0] for c in LAST_CALLS]


LAST_CALLS = []   # the [name, raw arguments] of every stub call of the last run_script, in order
LAST_SEEN = []    # the version SKILL.md declared at each python stub call of the last run_script, in order
RUNS = {"all": 0, "not judged": 0, "left a process": []}   # what run_script saw of the runs that ended by themselves


def _selftest(parent, script):
    """The cases; the failed ones' names. A run of the script that passes its ceiling ends them at once, as one failed case: a script that hung once is taken to hang again, and each time would cost the ceiling."""
    failures = []
    _write(os.path.join(parent, WIN_PY_STUB), WIN_PY_TEXT)
    os.chmod(os.path.join(parent, WIN_PY_STUB), 0o755)
    try:
        _cases(parent, script, failures)
    except _Ceiling as e:
        name = "every run of the script ends inside its ceiling of %d s (the self-test stops at the first that does not; the cases after it were NOT run)" % STEP_TIMEOUT_S
        print("  FAIL " + name + "\n       " + str(e))
        failures.append(name)
    return failures


def _cases(parent, script, failures):
    def expect(name, cond, detail=""):
        print(("  ok   " if cond else "  FAIL ") + name)
        if not cond:
            failures.append(name)
            if detail:
                print("       " + detail.strip().replace("\n", "\n       "))

    with open(script, encoding="utf-8") as fh:
        stubs = gate_files(fh.read())
    expect("the gate of the script under test names files to stub, the consistency check and the kernel replay among them",
           "scripts/check-consistency.py" in stubs and "scripts/" + RED_STUB in stubs, "found: %s" % stubs)
    if failures:
        return

    def tree(version="1.2.3", repository=True):
        return make_tree(parent, script, version, stubs, repository)

    # A bump: all three written, the marketplace's own version left alone, and the gate run AFTER the writes (each python stub saw the new version).
    root = tree()
    rc, out, called = run_script(root, parent, ["1.2.4"])
    now, own = declared(root)
    expect("a bump writes all three files", rc == 0 and now == ["1.2.4"] * 3, "rc=%s declared=%s\n%s" % (rc, now, out))
    expect("a bump whose gate is green does not print the re-run command", RERUN not in out, out)
    expect("a bump leaves the marketplace's own version alone", own == MARKET_OWN_VERSION, "own=%s" % own)
    expect("a bump runs the gate (the consistency stub and the red-capable stub were called)",
           "check-consistency.py" in called and RED_STUB in called, "called=%s" % called)
    expect("a bump runs the gate after the writes: SKILL.md declared the new version at each python stub call",
           bool(LAST_SEEN) and set(LAST_SEEN) == {"1.2.4"}, "versions seen, in order: %s" % LAST_SEEN)

    # The same version again, on the tree the bump left.
    before = digests(root)
    rc, out, called = run_script(root, parent, ["1.2.4"])
    expect("the same version again is refused and writes nothing", rc == 1 and digests(root) == before and not called and "not greater" in out and RERUN not in out,
           "rc=%s called=%s\n%s" % (rc, called, out))

    # A lower version, a malformed one.
    rc, out, called = run_script(root, parent, ["1.2.3"])
    expect("a lower version is refused and writes nothing", rc == 1 and digests(root) == before and not called, "rc=%s\n%s" % (rc, out))
    rc, out, called = run_script(root, parent, ["v1.3.0"])
    expect("a version that is not bare MAJOR.MINOR.PATCH is refused and writes nothing", rc == 1 and digests(root) == before and not called, "rc=%s\n%s" % (rc, out))

    # Diverging declarations: each of the three in turn is the one that differs (a refusal that compares only two of them misses one of these).
    def diverged(which):
        r = tree()
        p = os.path.join(r, DECLARATIONS[which])
        with open(p, encoding="utf-8") as fh:
            s = fh.read()
        assert s.count("1.2.3") == 1, "the throwaway %s names its version once" % DECLARATIONS[which]
        _write(p, s.replace("1.2.3", "1.2.2"))
        return r
    for which, rel in enumerate(DECLARATIONS):
        root = diverged(which)
        before = digests(root)
        rc, out, called = run_script(root, parent, ["2.0.0"])
        expect("diverging declarations are refused and nothing is written (%s differs)" % rel.replace(os.sep, "/"),
               rc == 1 and "already disagree" in out and "1.2.2" in out and digests(root) == before and not called and RERUN not in out,
               "rc=%s called=%s\n%s" % (rc, called, out))

    # A bump whose gate is red: the files are written (that is what a bump is), the exit is 1 and the re-run command is printed.
    root = tree()
    rc, out, called = run_script(root, parent, ["1.3.0"], red=True)
    expect("a bump on a red stub gate exits 1, says the version was bumped and prints the re-run command",
           rc == 1 and declared(root)[0] == ["1.3.0"] * 3 and BUMPED in out and COUNTED in out and RERUN in out, "rc=%s\n%s" % (rc, out))

    # --gate-only, green.
    root = tree()
    before = digests(root)
    tree_root_of_green = root
    rc, out, called = run_script(root, parent, ["--gate-only"])
    after = digests(root)
    expect("--gate-only leaves the three files byte-identical and exits 0 on a green stub gate",
           rc == 0 and all(after.get(d) == before[d] for d in DECLARATIONS) and BUMPED not in out and RERUN not in out, "rc=%s\n%s" % (rc, out))
    expect("--gate-only writes nothing in the working tree (every file of the tree outside <git dir>/sdr/ has the sha256 it had, none added, none removed)", after == before,
           "changed: %s" % sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k)))
    expect("--gate-only runs the gate (the consistency stub and the red-capable stub were called)",
           "check-consistency.py" in called and RED_STUB in called, "called=%s" % called)
    green_calls = [tuple(c) for c in LAST_CALLS]
    expect("no stub is called twice the same way by a green gate (so one call can be turned red alone)", len(set(green_calls)) == len(green_calls) > 0,
           "calls=%s" % green_calls)

    # --gate-only, red.
    root = tree()
    before = digests(root)
    rc, out, called = run_script(root, parent, ["--gate-only"], red=True)
    expect("--gate-only on a red stub gate exits 1, says a release check failed and prints the re-run command", rc == 1 and COUNTED in out and RERUN in out, "rc=%s\n%s" % (rc, out))
    expect("--gate-only on a red stub gate does not say a version was bumped, and wrote nothing in the working tree", BUMPED not in out and digests(root) == before, out)
    expect("a red gate still runs the steps after the red one", [RED_STUB, ""] in LAST_CALLS and LAST_CALLS.index([RED_STUB, ""]) < len(LAST_CALLS) - 1, "calls=%s" % LAST_CALLS)

    # The gate's self-test logs: one run directory under <git common dir>/sdr/selftest-logs, removed at the gate's end, green or red; a tree
    # that is not a git repository is refused before the first step.
    root = tree(repository=False)
    before = digests(root)
    rc, out, called = run_script(root, parent, ["--gate-only"])
    expect("--gate-only in a tree that is not a git repository is refused before the first step: exit 1, the re-run command printed, no stub called, nothing written",
           rc == 1 and RERUN in out and not called and digests(root) == before, "rc=%s called=%s\n%s" % (rc, called, out[-400:]))
    logs_dir = os.path.join(tree_root_of_green, ".git", "sdr", "selftest-logs")
    cov = [c for c in green_calls if "--coverage" in c[1].split()]   # the --coverage <key> call, never the --coverage-keys one
    green_left = sorted(os.listdir(logs_dir)) if os.path.isdir(logs_dir) else None
    root = tree()
    rc_red, out_red, _called = run_script(root, parent, ["--gate-only"], red=True)
    red_dir = os.path.join(root, ".git", "sdr", "selftest-logs")
    red_left = sorted(os.listdir(red_dir)) if os.path.isdir(red_dir) else None
    expect("the gate's self-test logs go to one run directory under <git common dir>/sdr/selftest-logs, which the gate removes at its end, green or red "
           "(the coverage call's --output-file is under it, and the directory holds no entry after the run)",
           len(cov) == 1 and (tree_root_of_green + "/.git/sdr/selftest-logs/run.*/stub.log") in cov[0][1].split() and green_left == [] and rc_red == 1 and red_left == [],
           "coverage calls %s; left after green %s, after red %s" % (cov, green_left, red_left))

    # The Windows step: the lane stub is called with the repository, the lane's directory under the git common directory and the Windows python;
    # a missing Windows python is a warning, never a refusal; a bump runs it too; a linked worktree's directory is the common one.
    lane = [c for c in green_calls if c[0] == "windows-lane.sh"]
    expect("the gate's last step starts windows-lane.sh with the repository, <git common dir>/sdr/windows-lane and the Windows python (SDR_WIN_PY) when it answers",
           len(lane) == 1 and lane[0][1].split() == [tree_root_of_green, tree_root_of_green + "/.git/sdr/windows-lane", os.path.join(parent, WIN_PY_STUB)]
           and green_calls[-1] == lane[0], "calls=%s" % green_calls[-3:])
    root = tree()
    rc, out, called = run_script(root, parent, ["--gate-only"], win_py=os.path.join(parent, "no-such-windows-python"))
    expect("with SDR_WIN_PY a missing file the Windows lane does not run, the gate says the release is NOT fully audited, and the other steps decide (exit 0)",
           rc == 0 and "windows-lane.sh" not in called and "native Windows Python not reachable" in out and "NOT fully audited" in out, "rc=%s\n%s" % (rc, out[-400:]))
    root = tree()
    rc, out, called = run_script(root, parent, ["9.9.9"])
    expect("a bump (not --gate-only) runs the Windows lane stub too and ends green with the three declarations written",
           rc == 0 and "windows-lane.sh" in called and declared(root)[0] == ["9.9.9"] * 3, "rc=%s called=%s\n%s" % (rc, called, out[-400:]))
    main_tree = tree()
    ident = ["-c", "user.name=x", "-c", "user.email=x@x", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", "-C", main_tree] + ident + ["add", "-A"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, check=True)
    subprocess.run(["git", "-C", main_tree] + ident + ["commit", "-q", "-m", "throwaway"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, check=True)
    linked = os.path.join(parent, "linked-%s" % os.path.basename(main_tree))
    subprocess.run(["git", "-C", main_tree, "worktree", "add", "-q", linked], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, check=True)
    common = subprocess.run(["git", "-C", linked, "rev-parse", "--path-format=absolute", "--git-common-dir"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL).stdout.decode("utf-8", "replace").strip()
    rc, out, called = run_script(linked, parent, ["--gate-only"])
    lane = [c for c in LAST_CALLS if c[0] == "windows-lane.sh"]
    expect("in a linked worktree the Windows lane's directory is exactly <git common dir>/sdr/windows-lane (an existing common directory, not the worktree's .git file)",
           rc == 0 and os.path.isdir(common) and len(lane) == 1 and lane[0][1].split()[1:2] == [common + "/sdr/windows-lane"]
           and not os.path.isdir(os.path.join(linked, ".git")), "rc=%s common=%s lane=%s\n%s" % (rc, common, lane, out[-300:]))

    # Every call of a green gate, red alone: the gate exits 1 and prints the re-run command. A stub that is red on one call is green on its other ones.
    root = tree()
    for call in green_calls:
        rc, out, called = run_script(root, parent, ["--gate-only"], red=(call[0], call[1].replace(tree_root_of_green, root)))
        shown = (call[0] + " " + call[1].replace(tree_root_of_green, ROOT_TOKEN)).strip()
        expect("--gate-only exits 1 and prints the re-run command when only this call is red: %s" % shown,
               rc == 1 and RERUN in out and COUNTED in out and len(LAST_CALLS) == len(green_calls), "rc=%s calls=%d of %d\n%s" % (rc, len(LAST_CALLS), len(green_calls), out[-400:]))

    # Every gate line without its suffix, in a copy of the script, and the call that line makes red: the script must exit non-zero and print the re-run
    # command. That is the gate called plainly (`set -e` in force inside it); called on the left of `||`, the script exits 0 here.
    with open(script, encoding="utf-8") as fh:
        text = fh.read()
    lines = gate_lines(text)
    expect("the gate of the script under test has lines that end `%s`, one per stubbed file at least in kind (found %d)" % (GATE_SUFFIX, len(lines)),
           len(lines) >= 8 and len(set(lines)) == len(lines), "lines=%s" % lines)
    powershell = shutil.which("pwsh") is not None or shutil.which("powershell") is not None
    for n, line in enumerate(lines):
        if NODE_LINE in line and shutil.which("node") is None:
            print("  --   node not found: the gate line `%s` is not run here, so its case was NOT run" % line[:110])
            continue
        if (INSTALLERS_ALONE in line and powershell) or (INSTALLERS_BOTH in line and not powershell):
            print("  --   PowerShell %s: the gate line `%s` is the branch not taken here, so its case was NOT run" % ("found" if powershell else "not found", line))
            continue
        made = [c for c in green_calls if may_make(line, c, tree_root_of_green)]
        mutated = text.replace(line, line[:-len(GATE_SUFFIX)].rstrip(), 1)
        results = []
        for name, args in made:
            for mode in ((["--gate-only"],) if n else (["--gate-only"], ["9.9.9"])):   # the first line is run in bump mode too, each bump on a tree of its own
                root = tree()
                _write(os.path.join(root, "scripts", "bump-version.sh"), mutated)
                raw = [name, args.replace(tree_root_of_green, root)]
                rc, out, called = run_script(root, parent, mode, red=tuple(raw))
                results.append((name, args.replace(tree_root_of_green, ROOT_TOKEN), mode[0], rc, RERUN in out, bool(LAST_CALLS) and LAST_CALLS[-1] == raw and COUNTED not in out))
        what = re.sub(r"\s+", " ", line[:-len(GATE_SUFFIX)]).strip()
        # `any(... r[5])`: for one red call at least the script ended AT that call (it is the last call made, and the gate did not reach its own last
        # message, which a counted red line reaches: the one-call cases above assert it), which only the line under test, now without its suffix, can do. Without it a line
        # that never ran would pass on the calls of other, untouched lines (the last gate line's call is the last call of a green run).
        expect("a gate line without `%s` and a red stub still ends the script non-zero, with the re-run command: %s" % (GATE_SUFFIX, what[:110]),
               mutated != text and bool(made) and all(r[3] not in (0, None) and r[4] for r in results) and any(r[5] for r in results),
               "calls tried (name, args, mode, rc, re-run printed, the script ended at this call): %s" % results)

    # --gate-only, the gate refusing before its first step (the checker is missing): the re-run command is printed on that path too.
    root = tree()
    os.remove(os.path.join(root, "scripts", "check-consistency.py"))
    rc, out, called = run_script(root, parent, ["--gate-only"])
    expect("--gate-only with the consistency check missing exits 1 and prints the re-run command", rc == 1 and RERUN in out and not called,
           "rc=%s called=%s\n%s" % (rc, called, out))

    # --gate-only, diverging: each of the three in turn.
    for which, rel in enumerate(DECLARATIONS):
        root = diverged(which)
        before = digests(root)
        rc, out, called = run_script(root, parent, ["--gate-only"])
        expect("--gate-only with diverging declarations is refused, the gate does not run and the re-run command is not printed (%s differs)" % rel.replace(os.sep, "/"),
               rc == 1 and "already disagree" in out and "1.2.2" in out and digests(root) == before and not called and RERUN not in out,
               "rc=%s called=%s\n%s" % (rc, called, out))

    # --gate-only works whatever the version is.
    root = tree("0.0.9")
    rc, out, called = run_script(root, parent, ["--gate-only"])
    expect("--gate-only works on another version", rc == 0 and bool(called), "rc=%s\n%s" % (rc, out))

    # Usage.
    root = tree()
    before = digests(root)
    for flag in ("--help", "-h"):
        rc, out, called = run_script(root, parent, [flag])
        expect("%s exits 0 and names --gate-only" % flag, rc == 0 and "--gate-only" in out and not called, "rc=%s\n%s" % (rc, out))
    rc, out, called = run_script(root, parent, ["--no-such"])
    expect("an unknown option exits 2", rc == 2 and not called, "rc=%s\n%s" % (rc, out))
    rc, out, called = run_script(root, parent, [])
    expect("no argument exits 2", rc == 2 and not called, "rc=%s\n%s" % (rc, out))
    rc, out, called = run_script(root, parent, ["--gate-only", "1.2.4"])
    expect("--gate-only with another argument exits 2", rc == 2 and not called, "rc=%s\n%s" % (rc, out))
    rc, out, called = run_script(root, parent, ["--resume"])
    expect("there is no resume mode (--resume exits 2)", rc == 2 and not called, "rc=%s\n%s" % (rc, out))
    expect("the usage cases wrote nothing", digests(root) == before)
    rc, out, called = run_script(root, parent, ["--no-such"])
    expect("a usage error does not print the re-run command (an exit before the gate is not a failed gate)", rc == 2 and RERUN not in out, "rc=%s\n%s" % (rc, out))

    # A release script that leaves a process running after it ended is a defect, whatever its exit code was.
    if RUNS["not judged"]:
        print("  --   %d of %d runs of the script were NOT judged for a process left behind (no /proc on this platform)" % (RUNS["not judged"], RUNS["all"]))
    else:
        expect("no run of the script left a process of its own behind", not RUNS["left a process"],
               "%d of %d runs did:\n%s" % (len(RUNS["left a process"]), RUNS["all"], "\n".join(RUNS["left a process"][:5])))


def selftest(script):
    """The cases, the removal of the temporary directory, the exit code. The handler raises once at most and sets SIGNALS["unwinding"] when it does,
    so on the three ways into the outer `finally` (the cases ended; the handler raised and its exception was caught below; something else raised and
    the inner `finally` ran) the flag is set, and no signal raises inside the removal. The previous handlers are put back after it."""
    restore = _exit_on_signals()
    parent, rc = None, 1
    try:
        try:
            try:
                old = _hold_signals()   # held back while the directory is made, so that it is not made without its path being kept
                try:
                    parent = tempfile.mkdtemp(prefix="check-bump-version-selftest-")
                finally:
                    _release_signals(old)
                with sdrlib.git_isolation(parent):
                    failures = _selftest(parent, script)
                print("\n%d failed" % len(failures), flush=True)
                rc = 1 if failures else 0
            finally:
                SIGNALS["unwinding"] = True
        except _Terminated as sig:
            rc = 128 + sig.signum
        except KeyboardInterrupt:
            rc = 130
    finally:
        if parent is not None:
            shutil.rmtree(parent, ignore_errors=True)   # the exact path this run created
        restore()
    return rc


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--selftest", action="store_true", help="run the cases on a throwaway tree (the only mode)")
    ap.add_argument("--script", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "bump-version.sh"),
                    help="the bump-version.sh to test (default: the one beside this file)")
    a = ap.parse_args(argv)
    if not a.selftest:
        ap.error("nothing to do without --selftest")
    if hasattr(signal, "SIGCHLD") and signal.getsignal(signal.SIGCHLD) == signal.SIG_IGN:
        print("check-bump-version: started with SIGCHLD ignored: the test could not wait for its children, so it does not start", file=sys.stderr)
        return 2
    if not os.path.isfile(a.script):
        print("check-bump-version: no such script: %s" % a.script, file=sys.stderr)
        return 2
    return selftest(os.path.abspath(a.script))


if __name__ == "__main__":
    sys.exit(main())
