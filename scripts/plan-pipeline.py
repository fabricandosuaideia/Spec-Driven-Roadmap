#!/usr/bin/env python3
"""Print the args for roadmap-pipeline.js: which features of one roadmap are still to build, and how.

Why this exists: a pipeline run spends the owner's quota for hours, and three of its inputs
must never be guessed. WHICH features are pending is decided by the Spec Kit completion gate
(`speckit-gate.py`), the same one the seed trusts — never by a report merely existing. HOW MUCH
verification each gets is the feature's risk tier, derived by the rule check-roadmap.py uses.
And the GATE COMMAND is the pipeline's authority on "done"; a command this script guessed
would make every PASS a guess, so it reads it from docs/process/pipeline.json and refuses until
a person has confirmed it there.

`gate` is what every feature must pass before it merges. A project that runs its whole suite only
at a batch barrier (its feature gate being the affected tests) sets `barrierGate` too: the pipeline
runs it on the merged main branch every `barrierEvery` merges (0 = once, at the end), and a red
barrier stops every later merge. `model` sets the model of every agent the pipeline starts (`"session"`: the launching
session's, chosen on purpose); left null, with `models` not naming every role, a launch is refused, because a null model
is how a run once went out on a model nobody chose. Manager mode needs `model` whatever `models` says.

    python3 plan-pipeline.py --root <project> --init          # write pipeline.json to confirm
    python3 plan-pipeline.py --root <project> [--roadmap docs/ROADMAP-x.md] > args.json
    python3 plan-pipeline.py --root <project> --manager > args.json   # manager mode: every section
    python3 plan-pipeline.py --selftest

`--manager` (references/manager-mode.md) prints the args of scripts/manager-pipeline.js instead: every
section of docs/ROADMAP-INDEX.md in build order — read from its `## Roadmaps` table and `## Ordering`
list, never guessed — with whether it is decomposed and which of its features are still to build. It
refuses unless pipeline.json carries the owner's written delegation (`manager.delegation`): in that
mode the manager decides what would otherwise be asked, and only the owner can hand that over.

A feature that did not finish a run keeps its git worktree, and its lane: lanes are balanced once, and
after that the worktree git reports is the truth (`worktree` in the feature's args). The last green
barrier is recorded inside the git directory (record-barrier.py, which the barrier agent runs on a
green exit); code on the main branch after it makes the barrier owed, so a run paused inside its
barrier is not followed by one that builds on a main branch nobody proved (`barrierPending`).

Before it prints anything `plan` refuses what a run could not recover from: a root that is not on the main
branch (the gate judges a feature against the branch the root is on, so a merged feature would read as stale), a
pipeline.json that is not the one committed on the main branch (gate-run.py runs main's copy), a Spec Kit install the
seeder's preflight refuses, a constitution whose managed region is out of date, and a `hardware` key the owner has not
answered (hardware-probe.py check). It never writes any of them, and never decides a hardware number.

The pipeline.json it reads must be a plain regular file holding one JSON object (a byte order mark, an empty or truncated
file, a key written twice or a symbolic link is refused in one line, exit 1), and the copy committed on the main branch must
say `"confirmed": true` and agree with the working tree on every key a runner reads (GATE_RUN_KEYS): the value printed is then
the value that runs.

One roadmap per run, as for the loop: across roadmaps, producer names are provisional until a
section is decomposed, and the seam between sections is where a person re-seeds.

Exit codes: 0 printed (or config written), 1 refused (unconfirmed config, nothing pending, a
gate that could not be run) or --selftest failed, 2 usage (or, on native Windows, a file read by its fixed name
spelled in another case on disk: `windows-case`).
"""

import argparse
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile

# sdrlib, loaded by path: this script is older than the library and is not one of its importers (the kernel's rules for importers
# do not apply to it, except the one that no exclusion list is copied outside sdrlib.py, which judges path-loaders too since #38);
# it takes the library's git isolation, the code-hash path list (b_paths) and a few helpers.
import importlib.util as _ilu
sys.dont_write_bytecode = True  # the library is loaded for its helper; no .pyc beside it
_sdrlib_spec = _ilu.spec_from_file_location("sdrlib", os.path.join(os.path.dirname(os.path.abspath(__file__)), "sdrlib.py"))
try:
    sdrlib = _ilu.module_from_spec(_sdrlib_spec)
    _sdrlib_spec.loader.exec_module(sdrlib)
except Exception as _exc:  # a missing or broken library is "could not run" (exit 2), never a traceback with the exit 1 that elsewhere means a finding
    sys.stderr.write("cannot import sdrlib: %s\n" % _exc)
    sys.exit(2)

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):  # pragma: no cover - pre-3.7 or a pipe
        pass

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
CONFIG = os.path.join("docs", "process", "pipeline.json")
REPORT = "verification.md"
SPECS = "specs"
CONFIG_GIT = "docs/process/pipeline.json"  # CONFIG as a git path: `git show <main>:<path>` takes forward slashes
GATE_SCRIPT = os.path.join(HERE, "speckit-gate.py")
SEED_SCRIPT = os.path.join(HERE, "speckit-seed.py")
PROBE_SCRIPT = os.path.join(HERE, "hardware-probe.py")
FACTS_SCRIPT = os.path.join(HERE, "gate-facts.py")
SCRIPT_TIMEOUT_S = 300
# TARGET placeholders, not measurements (the guide's "three in a row" is its own): the owner confirms them in `noVerdict`.
NO_VERDICT_DEFAULT = {"perFeature": 2, "consecutive": 3}
DEFAULT_CONFIG = {
    "confirmed": False,
    "gate": "",
    "barrierGate": None,
    "barrierEvery": 0,
    "gateOrder": "gate-first",
    "mergeGate": "rerun",
    "verifier": {"sensor": None, "survivor": None, "rounds": "scoped"},
    "selfMutate": None,
    "model": None,
    "testHint": "",
    "setup": "",
    "push": False,
    "mainBranch": "main",
    "lanes": 1,
    "checklist": None,
    # Owner-reserved, null until the owner answers (hardware) or declares them (noVerdict, gateExpect); `mainGate` absent = on.
    "hardware": None,
    "noVerdict": None,
    "gateExpect": None,
    "mainGate": None,
    # No default goes above medium, at any role or attempt (the owner's choice, not a measurement of this skill: 3.51.0 to 5.1.0 had
    # build, verify and review at xhigh at every tier). `retry`, the level of the builder's next attempts after a refused one, is an
    # option a project switches on, never written here. An `effort` the project names is used as it is, never merged with this one.
    "effort": {"implement": {"A": "medium", "B": "medium", "C": "medium"}, "prove": "medium",
               "verify": {"A": "medium", "B": "medium", "C": "medium"}, "review": "medium",
               "merge": "medium", "record": "low", "triage": "medium"},
    "maxAttempts": {"A": 5, "B": 4, "C": 3},
    "manager": {"delegation": "", "delegatedOn": "", "autonomy": "decide", "stopAt": [], "sectionsPerRun": 4,
                "decomposeModel": None, "effort": {"decompose": "medium", "plan": "low", "final": "medium"}},
}


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


CR = _load("check_roadmap", "check-roadmap.py")
HP = _load("hardware_probe", "hardware-probe.py")  # hardware_key_problems: the ONE validator of the `hardware` key
GF = _load("gate_facts", "gate-facts.py")  # expect_problems: the ONE validator of `gateExpect`


def detect_gate(root):
    """A first guess for pipeline.json, always written unconfirmed."""
    pkg = os.path.join(root, "package.json")
    if os.path.isfile(pkg):
        try:
            scripts = json.load(open(pkg, encoding="utf-8")).get("scripts", {})
        except ValueError:
            scripts = {}
        runner = "pnpm" if os.path.isfile(os.path.join(root, "pnpm-lock.yaml")) else "npm run"
        parts = ["%s %s" % (runner, s) for s in ("typecheck", "lint", "test") if s in scripts]
        if parts:
            return " && ".join(parts)
    if os.path.isfile(os.path.join(root, "pyproject.toml")) or sdrlib.names_matching(os.path.join(root, "tests"), "test_*.py"):
        return "python3 -m pytest -q"
    if os.path.isfile(os.path.join(root, "Makefile")):
        return "make test"
    return ""


def git(root, *argv):
    r = subprocess.run(["git", "-C", root] + list(argv), capture_output=True, text=True, encoding="utf-8")
    return r.stdout.strip() if r.returncode == 0 else None


def detect_main(root):
    """The branch features merge into: `main` or `master` if one exists, else the current one."""
    for name in ("main", "master"):
        if git(root, "rev-parse", "--verify", "--quiet", "refs/heads/" + name) is not None:
            return name
    return git(root, "branch", "--show-current") or "main"


def feature_worktrees(root):
    """{branch: path} for every worktree git lists whose directory still exists.

    The lanes are not the truth about where a feature lives, the worktree is: a feature that did not
    finish a run keeps its worktree, and git refuses to check its branch out a second time."""
    here = os.path.realpath(root)
    found, path, branch, prunable = {}, None, None, False
    for line in (git(root, "worktree", "list", "--porcelain") or "").splitlines() + [""]:
        if line.startswith("worktree "):
            path, branch, prunable = line[len("worktree "):], None, False
        elif line.startswith("branch refs/heads/"):
            branch = line[len("branch refs/heads/"):]
        elif line.startswith("prunable"):
            prunable = True
        elif not line and path:
            if branch and not prunable and os.path.isdir(path) and os.path.realpath(path) != here:
                found[branch] = path
            path = None
    return found


class WindowsCase(Exception):
    """Exit 2 (addendum C.2 (b)): a file this run reads by its fixed name is spelled in another case on disk, which only native Windows
    answers to (sdrlib.exact_name is True on POSIX). Not a RuntimeError, so main's refusal (exit 1) never takes it."""


def windows_case(path, root):
    """The exit-2 line for a file read by its fixed name whose name on disk is spelled in another case: native Windows opens
    `Roadmap.txt` when `roadmap.txt` is asked for, and git holds the other spelling."""
    folder, want, on_disk = sdrlib.case_mismatch(path, root) or (os.path.dirname(path), os.path.basename(path), os.path.basename(path))
    return "windows-case: %s is not spelled %s; Windows matches names regardless of case and git does not: type the name as it is spelled on disk, or rename it with git mv" % (
        sdrlib.rel_shown(os.path.join(folder, on_disk), root), want)


def exact_or_refuse(root, path):
    """WindowsCase when `path` exists under another spelling than its own (addendum C.2 (b)); nothing on POSIX, nothing for a missing file."""
    if os.path.lexists(path) and not sdrlib.exact_name(path, root):
        raise WindowsCase(windows_case(path, root))


BARRIER_FILE = "spec-driven-roadmap-barrier.json"


def barrier_state_path(root):
    """Where the last green barrier is kept: inside the git directory, so it is no commit, moves no
    HEAD, is shared by every worktree and is never merged into anything."""
    return os.path.join(root, git(root, "rev-parse", "--git-common-dir") or ".git", BARRIER_FILE)  # absolute stays


def record_barrier(root, main_branch, sha):
    """Record that the barrier passed on `sha`. Refuses a commit the main branch does not contain."""
    full = git(root, "rev-parse", "--verify", "--quiet", sha + "^{commit}")
    if full is None:
        raise RuntimeError("%s is not a commit of this repository%s" % (sha, sdrlib.repository_refusal(root)))
    if subprocess.run(["git", "-C", root, "merge-base", "--is-ancestor", full, "refs/heads/" + main_branch],
                      capture_output=True).returncode != 0:
        raise RuntimeError("%s is not on %s: a barrier proves a commit of the main branch" % (sha, main_branch))
    path = barrier_state_path(root)
    if sdrlib.is_link(path):
        raise RuntimeError("%s is a symbolic link: the record is never written through one (it could carry the write anywhere). Move it away and run again" % path)
    # A temporary file of its own name, made with O_EXCL (which on POSIX never follows a link planted at that name) and O_NOFOLLOW, in the same directory: a
    # fixed `<record>.tmp` was written through a link planted there, by a process that may be root. Then fsync and an atomic rename. On native Windows
    # neither flag protects it (no O_NOFOLLOW, and an O_EXCL create follows a dangling link and makes its target): there only the name, random and made
    # in this call, keeps a link from being planted at it beforehand.
    tmp = os.path.join(os.path.dirname(path), ".%s.%d-%s.tmp" % (BARRIER_FILE, os.getpid(), os.urandom(4).hex()))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0), 0o600)
    try:
        data = json.dumps({"main": main_branch, "sha": full}).encode("utf-8")
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    sdrlib.fsync_dir(os.path.dirname(path))  # addendum D.1: the same open, fsync, close on POSIX; nothing on native Windows, which cannot open a directory
    return full


def barrier_pending(root, cfg):
    """{"base", "head"} when code reached the main branch after the last green barrier, else None.

    Only a project with a barrierGate has one, and only once a barrier has been recorded: with no record
    the state is unknown, and guessing a base for the triage would be worse than not running."""
    if not cfg.get("barrierGate"):
        return None
    main_branch = cfg.get("mainBranch") or "main"
    path = barrier_state_path(root)
    if sdrlib.is_link(path):
        raise RuntimeError("%s is a symbolic link: the barrier record is a plain file inside the git directory, so what it points at is not read as one. "
                           "Delete the link once you know the current %s passes the barrier gate" % (path, main_branch))
    if not os.path.isfile(path):
        return None
    try:
        state = json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        raise RuntimeError("%s exists but cannot be read: delete it once you know the current %s passes the barrier "
                           "gate (an unreadable record is not the same as no record)" % (path, main_branch))
    if not isinstance(state, dict):
        raise RuntimeError("%s is not a record: delete it, as above" % path)
    if not state.get("sha"):
        return None
    head = git(root, "rev-parse", "--verify", "--quiet", "refs/heads/" + main_branch)
    if head is None:  # #38: a main branch git cannot read is a failure, never "nothing owed" (lesson 6)
        raise RuntimeError("cannot read the head of %s to compare it with the last green barrier %s: check mainBranch in %s"
                           % (main_branch, state["sha"][:9], CONFIG_GIT))
    if head == state["sha"]:
        return None
    other = state.get("main") != main_branch  # #38: a record made for another branch cannot prove this one: owed, not None
    if subprocess.run(["git", "-C", root, "merge-base", "--is-ancestor", state["sha"], head],
                      capture_output=True).returncode != 0:
        if other:
            raise RuntimeError("the last green barrier was recorded for %r, not for %s, and %s is not on %s: "
                               "delete %s once you know the current %s passes the barrier gate"
                               % (state.get("main"), main_branch, state["sha"][:9], main_branch, barrier_state_path(root), main_branch))
        raise RuntimeError("the last green barrier, %s, is not an ancestor of %s: the main branch was rewritten. "
                           "Delete %s once you know the current %s passes the barrier gate"
                           % (state["sha"][:9], main_branch, barrier_state_path(root), main_branch))
    if other:
        return {"base": state["sha"], "head": head}
    try:
        code = sdrlib.b_paths(root, state["sha"], head)
    except sdrlib.SdrExit as exc:  # #38: a diff git could not give is a failure, never "nothing owed" (lesson 6)
        raise RuntimeError("cannot tell whether code reached %s after the last green barrier %s: %s"
                           % (main_branch, state["sha"][:9], exc.message))
    return {"base": state["sha"], "head": head} if code else None


def _script(script, *argv):
    """(rc, stdout lines, stderr lines) of one of this skill's scripts, run from its own directory. A script that is
    missing or cannot start is a RuntimeError (an unreadable unit is a failure, never a pass); a timeout reads as killed."""
    if not os.path.isfile(script):
        raise RuntimeError("%s is missing: this script will not guess" % os.path.basename(script))
    try:
        r = subprocess.run([sys.executable, script] + list(argv), cwd=HERE, capture_output=True, text=True,
                           timeout=SCRIPT_TIMEOUT_S, encoding="utf-8")
    except subprocess.TimeoutExpired:
        return -9, [], ["%s timed out after %d s" % (os.path.basename(script), SCRIPT_TIMEOUT_S)]
    except OSError as e:
        raise RuntimeError("%s could not start: %s" % (os.path.basename(script), e))
    return r.returncode, r.stdout.splitlines(), r.stderr.splitlines()


def _nonempty(*streams):
    return [ln for st in streams for ln in st if ln.strip()]


def _summary_last(out, err, stem):
    """INTERFACES section 0: a script's own summary line `<stem>: ...` is the last line of stdout (stderr under --json)."""
    for stream in (out, err):
        tail = [ln for ln in stream if ln.strip()]
        if tail and tail[-1].startswith(stem + ": "):
            return True
    return False


def _read_rc(rc, out, err, stem):
    """The exit of one of our scripts as the contract reads it: an exit 1 without the script's own summary line last is a
    crash (a Python traceback also exits 1), so it is 2. 0 and 2 stay; anything else (a signal, 137) is 2."""
    if rc == 0:
        return 0
    if rc == 1 and _summary_last(out, err, stem) and not any(ln.startswith("Traceback") for ln in err):
        return 1
    return 2


def preflight(root):
    """(ok, [refused lines]) from `speckit-seed.py preflight`: exit 0 ok; exit 1 -> its `refused: <key>: <detail>` lines;
    any other exit or a crash -> RuntimeError."""
    rc, out, err = _script(SEED_SCRIPT, "preflight", "--root", root)
    if rc == 0:
        return True, []
    refused = [ln for ln in out if ln.startswith("refused:")]
    if _read_rc(rc, out, err, "speckit-seed") == 1 and refused:
        return False, refused
    raise RuntimeError("speckit-seed.py preflight could not run: exit %s: %s" % (rc, (_nonempty(err, out) or ["no output"])[0]))


def constitution_check(root):
    """(rc, lines) of `speckit-seed.py constitution --check`: 0 fresh, 1 stale, anything else could not be checked."""
    rc, out, err = _script(SEED_SCRIPT, "constitution", "--check", "--root", root)
    return _read_rc(rc, out, err, "speckit-seed"), _nonempty(out, err)


def hardware_check(root):
    """(rc, lines) of `hardware-probe.py check` (INTERFACES 9.1c): 0 confirmed and fresh or declined, 1 a PROBLEM or asking
    owed, 2 could not read."""
    rc, out, err = _script(PROBE_SCRIPT, "check", "--root", root)
    return _read_rc(rc, out, err, "hardware-probe"), _nonempty(out, err)


def main_owed(root):
    """(rc, lines) of `gate-facts.py main-owed`: 0 the main branch's gate is proved, 1 owed, 2 refuse the launch."""
    rc, out, err = _script(FACTS_SCRIPT, "main-owed", "--root", root)
    return _read_rc(rc, out, err, "gate-facts"), _nonempty(out, err)


def gate_verdict(root, name, main_branch):
    """("done"|"not-done"|"undecided", [lines]) from `speckit-gate.py check <name> --root R --main B`. Done means the gate says
    so; a missing specs/<name>/ is not done and no gate is run. Exit 0 is done. Exit 1 is not-done only with at least one
    `refused:` line AND the script's own summary line last: a Python traceback also exits 1, and a gate that crashed is
    not a verdict. Exit 2, a signal, 137 or an exit 1 with neither are undecided. The mode comes from the branch the root is on."""
    if not os.path.isdir(os.path.join(root, SPECS, name)):
        return "not-done", []
    rc, out, err = _script(GATE_SCRIPT, "check", name, "--root", root, "--main", main_branch)
    lines = _nonempty(out, err)
    if rc == 0:
        return "done", lines
    refused = [ln for ln in lines if ln.startswith("refused:")]
    if rc == 1 and refused and _read_rc(rc, out, err, "speckit-gate") == 1:
        return "not-done", refused
    return "undecided", lines[:1] or ["the gate printed nothing (exit %s)" % rc]


def no_such_main(root, main_branch):
    hint = ""
    if main_branch == "main" and git(root, "rev-parse", "--verify", "--quiet", "refs/heads/master") is not None:
        hint = (" (this repository's branch is `master`: the runners would fall back to it, but this launch refuses rather than "
                "guess; set \"mainBranch\": \"master\" in %s and commit it)" % CONFIG)
    return ("%s names mainBranch %r, which is not a branch of this repository%s — every merge would fail; set it to the "
            "branch features merge into%s" % (CONFIG, main_branch, sdrlib.repository_refusal(root), hint))


def main_branch_problem(root, main_branch):
    """Why the root cannot be planned from, or None. The gate judges a feature against the branch the root is on: on a
    feature branch it runs in branch mode and a feature already merged reads as stale."""
    if not isinstance(main_branch, str) or not main_branch:
        return "mainBranch takes a branch name; not: %r" % (main_branch,)
    if git(root, "rev-parse", "--verify", "--quiet", "refs/heads/" + main_branch) is None:
        return no_such_main(root, main_branch)
    here = git(root, "branch", "--show-current")
    if here == main_branch:
        return None
    if not here and subprocess.run(["git", "-C", root, "merge-base", "--is-ancestor", "HEAD", "refs/heads/" + main_branch],
                                   capture_output=True).returncode == 0:
        return None  # a detached commit the main branch contains: frozen mode too (there the gate refuses a feature whose specs/ directory differs from the main branch's tip)
    return ("the project root is on %s, not on %s: a feature that is already merged is judged against the branch the root is "
            "on, so it would read as stale. Check out %s in the root first (git checkout %s); the pipeline checks the feature "
            "branches out itself." % (here or "a detached commit", main_branch, main_branch, main_branch))


# What the runners read from main's committed pipeline.json: gate-run.py (gate, barrierGate, postMerge for the command, hardware for
# the cap), gate-facts.py (confirmed and gate for main-owed, gateExpect for the counts), sdrlib (mainBranch) and speckit-seed.py
# (testHint, for the constitution's managed region). `plan` prints some of them, so each must be the same in the working tree.
GATE_RUN_KEYS = ("gate", "barrierGate", "postMerge", "hardware", "gateExpect", "mainBranch", "testHint")


def _no_duplicate_keys(pairs):
    """json's object_pairs_hook: a key written twice is refused (the last would win, and the runners may read another copy)."""
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise ValueError("the key %r appears twice (the last one would win, which is how a copy says two things)" % key)
        seen[key] = value
    return seen


def parse_config(raw):
    """The JSON value in `raw` (bytes or text); ValueError with a one-line reason when it cannot be read: not UTF-8, a byte order
    mark, empty or truncated, nested too deeply, or a key written twice. Callers decide whether a non-object is acceptable."""
    try:
        text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
        return json.loads(text, object_pairs_hook=_no_duplicate_keys)
    except RecursionError:
        raise ValueError("it is nested too deeply to read")


def read_config(path):
    """(value, None), or (None, why): the working-tree pipeline.json as bytes the parser accepts. A symbolic link is refused (the
    runners read the committed copy, so a link here could show anything), and so is anything that is not a regular file."""
    try:
        st = os.lstat(path)
        mode = st.st_mode
        if sdrlib.is_link(st):
            return None, "it is a symbolic link; the file must be a regular one, committed on the main branch"
        if not stat.S_ISREG(mode):
            return None, "it is not a regular file"
        with open(path, "rb") as fh:
            raw = fh.read()
        return parse_config(raw), None
    except (OSError, ValueError) as e:
        return None, str(e)


def _shown(value):
    text = json.dumps(value, sort_keys=True, ensure_ascii=True)
    return text if len(text) <= 120 else text[:117] + "..."


def _shown_in(cfg, key):
    return _shown(cfg[key]) if key in cfg else "absent"


def config_not_on_main(root, cfg, main_branch):
    """Why the working-tree pipeline.json is not the one the runners will read, or None. The runners read MAIN's committed copy
    and have no command argument; this script reads the working tree, so the two must agree on every key a runner reads
    (GATE_RUN_KEYS), and the copy the runners read must itself be confirmed: `confirmed` is the person's, and a working tree that
    says true while the commit says false would run a gate nobody confirmed."""
    # The full ref, never the bare name: a tag called like the branch wins over the branch for a bare name, and the runners
    # (sdrlib) read refs/heads/<main>.
    blob = git(root, "show", "refs/heads/%s:%s" % (main_branch, CONFIG_GIT))
    if blob is None:
        return ("%s is not committed on %s (git has no %s at refs/heads/%s): the gate runner reads the main branch's copy, so the "
                "command printed here would not be the one that runs. Commit it on %s first." % (CONFIG, main_branch, CONFIG_GIT, main_branch, main_branch))
    try:
        committed = parse_config(blob)
    except ValueError as e:
        return "%s on %s cannot be read (%s): the gate runner reads that copy. Fix and commit it on %s first." % (
            CONFIG, main_branch, e, main_branch)
    if not isinstance(committed, dict):
        return "%s on %s cannot be read as a JSON object: the gate runner reads that copy. Fix and commit it on %s first." % (
            CONFIG, main_branch, main_branch)
    if committed.get("confirmed") is not True:
        return ("%s is not confirmed on %s (confirmed is %s there, %s here): the gate runner reads the main branch's copy, and "
                "only a person's `true` committed there lets a gate run. Confirm it and commit it on %s first."
                % (CONFIG, main_branch, _shown_in(committed, "confirmed"), _shown_in(cfg, "confirmed"), main_branch))
    for key in GATE_RUN_KEYS:
        # By what is written, not by Python equality: 1, 1.0 and true are equal there, and so are 0 and false; and a key that is
        # absent is not a key that is null.
        if (key in cfg) != (key in committed) or json.dumps(cfg.get(key), sort_keys=True) != json.dumps(committed.get(key), sort_keys=True):
            return ("%s differs between the working tree and %s for `%s`: it is %s here and %s on %s. The gate runner reads the main "
                    "branch's copy, so what is printed here would not be what runs. Commit it on %s first."
                    % (CONFIG, main_branch, key, _shown_in(cfg, key), _shown_in(committed, key), main_branch, main_branch))
    return None


def dirty_tracked(root):
    """[path] of every tracked file of the project root that has an uncommitted change (staged or not), as `git status --porcelain -z
    --untracked-files=no` names them. None when git could not say. A path is shown through `_plain`: a file name is data, never a control sequence."""
    p = subprocess.run(["git", "-C", root, "status", "--porcelain", "-z", "--untracked-files=no"], capture_output=True)
    if p.returncode != 0:
        return None
    out, parts, i = [], p.stdout.split(b"\0"), 0
    while i < len(parts):
        rec = parts[i].decode("utf-8", "replace")
        i += 1
        if len(rec) < 4:
            continue
        out.append(rec[3:])
        if rec[0] in "RC":  # a rename or a copy lists its source as the next record
            i += 1
    return out


def _plain(text):
    return "".join(c if 0x20 <= ord(c) < 0x7f else "\\x%02x" % ord(c) if ord(c) < 0x100 else "\\u%04x" % ord(c) if ord(c) < 0x10000 else "\\U%08x" % ord(c) for c in str(text))


def launch_refusals(root, cfg):
    """Everything a run needs true before it starts, in this order; each refusal is a RuntimeError. Returns the two lines the
    summary prints: the Spec Kit result and the hardware verdict, as the dict {"specKit": "preflight ok", "hardware": "hardware: ..."}. That
    `specKit` is a line of TEXT for the summary on stderr; the `specKit` of the printed args is another thing, the object {"specsDir", "report"}.
    Nothing here writes, and no hardware number is decided here."""
    main_branch = cfg.get("mainBranch") or "main"
    bad = main_branch_problem(root, main_branch)
    if bad:
        raise RuntimeError(bad)
    bad = config_not_on_main(root, cfg, main_branch)
    if bad:
        raise RuntimeError(bad)
    # Review of manager mode (R4): only the barrier and the main-gate agents looked at a dirty tree, after the run had started. The builders of one lane switch branches in
    # this tree and the main branch is what every gate reads: a tracked file with an uncommitted change is the person's to commit or put aside before anything runs.
    dirty = dirty_tracked(root)
    if dirty is None:
        raise RuntimeError("git could not say whether the project tree is clean (git status failed in %s): nothing runs on a tree that cannot be judged" % root)
    if dirty:
        raise RuntimeError("the project tree has %d tracked file(s) with uncommitted changes, so nothing is launched: %s%s. Commit them, or put them away "
                           "(git stash), then launch again: the builders switch branches in this tree and the gate, the barrier and the main-gate check "
                           "refuse a tree that is not clean" % (len(dirty), ", ".join(_plain(d) for d in dirty[:5]), " and %d more" % (len(dirty) - 5) if len(dirty) > 5 else ""))
    ok, lines = preflight(root)
    if not ok:
        raise RuntimeError("Spec Kit is not ready here (speckit-seed.py preflight refused):\n%s" % "\n".join(lines))
    rc, lines = constitution_check(root)
    if rc == 1:
        raise RuntimeError("the constitution's managed region is out of date: run `python3 %s constitution --root %s`, review and "
                           "commit it" % (SEED_SCRIPT, root))
    if rc != 0:
        raise RuntimeError("the constitution's managed region could not be checked (speckit-seed.py constitution --check, exit %s): %s"
                           % (rc, "; ".join(lines) or "no output"))
    rc, lines = hardware_check(root)
    if rc == 0:
        last = (lines or ["hardware-probe: confirmed and fresh"])[-1]
        return {"specKit": "preflight ok", "hardware": "hardware: " + re.sub(r"^hardware-probe:\s*", "", last)}
    if rc == 1:
        raise RuntimeError("the hardware key is not confirmed for this machine:\n%s\nrun `python3 %s --root %s`, read its UNMEASURED "
                           "proposals with the owner, set `hardware` in %s (status `confirmed`, or `declined`), commit it on the main "
                           "branch and, for `confirmed` only, run `hardware-probe.py record` (a `declined` needs no record): the numbers are the owner's" % ("\n".join(lines), PROBE_SCRIPT, root, CONFIG))
    raise RuntimeError("hardware-probe.py check could not read its input (exit %s): %s" % (rc, "; ".join(lines) or "no output"))


def deps_of(fields):
    dep = CR.field(fields, "depends on", "depends") or ""
    return re.findall(r"`?([a-z0-9]+(?:-[a-z0-9]+)+)`?", dep)


OWNER_WORDS = ("done", "build")


def classify(root, entries, order, cfg, roadmap_rel):
    """(done, pending, discharged, doubtful) for one roadmap's build order.

    The Spec Kit gate decides, except where it cannot: a feature the gate could not decide on, a feature whose report
    exists but that the gate refuses (a real FAIL, or a PASS written in a shape the gate does not read), and a feature
    still "pending" that a finished feature depends on (which cannot be). On a real project seven
    such features sat in two closed sections, and an unattended run would have rebuilt all of them.
    Those are the owner's to classify, in pipeline.json's `featureStatus` ("done" or "build"); until
    then they are doubtful, and nothing plans around them."""
    owner = cfg.get("featureStatus") or {}
    bad = sorted(k for k, v in owner.items() if v not in OWNER_WORDS)
    if bad:
        raise RuntimeError("%s featureStatus takes \"done\" or \"build\"; not: %s" % (CONFIG, ", ".join(bad)))
    main_branch = cfg.get("mainBranch") or "main"
    done, pending, discharged = [], [], []
    verdicts = {}
    for name in order:
        fields = entries.get(name)
        if fields is None:
            raise RuntimeError("%s is in the build order but has no entry in %s" % (name, roadmap_rel))
        said = owner.get(name)
        if CR.field(fields, "discharge"):
            discharged.append(name)
            continue
        if said == "done":
            done.append(name)
            continue
        if said != "build":
            verdicts[name] = gate_verdict(root, name, main_branch)
            if verdicts[name][0] == "done":
                done.append(name)
                continue
        pending.append(name)
    doubtful = {}
    for name in pending:
        if owner.get(name) == "build":
            continue
        verdict, lines = verdicts.get(name, ("not-done", []))
        if verdict == "undecided":
            doubtful[name] = "the gate could not decide: %s" % (lines[0] if lines else "no output")
            continue
        if os.path.isfile(os.path.join(root, SPECS, name, REPORT)):
            key = re.match(r"refused:\s*([^:\s]+)", lines[0]) if lines else None
            doubtful[name] = "has a %s the gate refuses%s" % (REPORT, " (%s)" % key.group(1) if key else "")
            continue
        needers = [d for d in done if name in deps_of(entries[d])]
        if needers:
            doubtful[name] = "finished feature %s depends on it" % needers[0]
    return done, pending, discharged, doubtful


def doubtful_message(doubtful):
    return ("%d feature(s) the Spec Kit completion gate cannot decide — classify each in %s \"featureStatus\" as "
            "\"done\" or \"build\" before an unattended run builds around it: %s"
            % (len(doubtful), CONFIG, "; ".join("%s (%s)" % kv for kv in sorted(doubtful.items()))))


def no_verdict_policy(cfg):
    """`noVerdict`, normalised after validate_config accepted it: both numbers, the TARGET default for one the owner left out;
    None when the key is unset (the pipeline then uses the defaults itself, and the manager can tell a dropped key)."""
    nv = cfg.get("noVerdict")
    if not isinstance(nv, dict):
        return None
    return {k: nv.get(k, NO_VERDICT_DEFAULT[k]) for k in ("perFeature", "consecutive")}


def spin_stop_policy(cfg):
    """`spinStop` as the args carry it, after validate_config accepted it: "feature" when the owner turned the spin stop on, else None
    (absent and false are both off; printed always, so that the manager can tell a dropped key)."""
    return "feature" if cfg.get("spinStop") == "feature" else None


def lessons_policy(cfg):
    """`lessons` as the args carry it, after validate_config accepted it: true when the owner turned the lessons recorder on, else None (absent and
    false are both off; printed always, as spinStop is)."""
    return True if cfg.get("lessons") is True else None


def walk_problems(cfg):
    """#8, the browser walk (`walk`, the owner's alone, off unless set): its SHAPE only, each problem a sentence that begins `walk `. An object; `start` a
    string that holds `{port}`; `ready` a string that starts with `/`; `features` a list of non-empty strings. A `walk` that is present and null is refused
    too: the completion gate reads every present value and stops (exit 2) on one that is not an object with a list `features`. Whether each name is a
    feature of the roadmap is `--check-config --roadmap <file>`'s warning, never a problem here."""
    if not isinstance(cfg, dict) or "walk" not in cfg:
        return []
    walk = cfg["walk"]
    if not isinstance(walk, dict):
        return ["walk takes an object with start, ready and features; not: %r" % (walk,)]
    out = []
    start, ready, feats = walk.get("start"), walk.get("ready"), walk.get("features")
    if not isinstance(start, str) or "{port}" not in start:
        out.append("walk start takes the command that starts the app, a string holding {port} (it becomes a free port); not: %r" % (start,))
    if not isinstance(ready, str) or not ready.startswith("/"):
        out.append("walk ready takes the path that answers 200 when the app is up, a string starting with /; not: %r" % (ready,))
    if not isinstance(feats, list) or not all(isinstance(f, str) and f.strip() for f in feats):
        out.append("walk features takes a list of feature names (non-empty strings); not: %r" % (feats,))
    return out


def walk_policy(cfg):
    """The features `walk` lists, after walk_problems accepted it; [] when it is not set."""
    walk = cfg.get("walk") if isinstance(cfg, dict) else None
    return list(walk.get("features") or []) if isinstance(walk, dict) and isinstance(walk.get("features"), list) else []


def walk_roadmap_warnings(root, roadmap_rel, cfg):
    """`--check-config --roadmap <file>`: one WARNING line per name of walk.features that is not a `### <name>` entry of that roadmap (a name the
    verifier would never meet), or one line when the roadmap cannot be read. Never a problem: the exit code ignores them."""
    names = walk_policy(cfg)
    if not names or not roadmap_rel:
        return []
    path = os.path.join(root, roadmap_rel)
    try:
        with open(path, encoding="utf-8") as fh:
            entries = set(n for n, _f, _b in CR.parse_features(fh.read()))
    except (OSError, ValueError) as exc:
        return ["WARNING  walk features: the roadmap %s cannot be read (%s), so its names were not checked" % (roadmap_rel, exc)]
    return ["WARNING  walk features names %s, which is not a feature of %s: no verifier walks it" % (n, roadmap_rel) for n in names if n not in entries]


def plan(root, roadmap_rel, cfg):
    launch = launch_refusals(root, cfg)
    roadmap = os.path.join(root, roadmap_rel)
    txt = os.path.join(root, "docs", "roadmap.txt") if os.path.basename(roadmap) == "ROADMAP.md" else \
        os.path.join(root, "docs", "roadmap-%s.txt" % os.path.basename(roadmap)[len("ROADMAP-"):-len(".md")])
    for p in (roadmap, txt, os.path.join(root, "docs", "ROADMAP-INDEX.md")):  # addendum C.2 (b): read, or (the index) picks the status file
        exact_or_refuse(root, p)
    order = CR.txt_names(txt)
    if not order:
        raise RuntimeError("no build order at %s" % sdrlib.rel_shown(txt, root))
    with open(roadmap, encoding="utf-8") as fh:
        text = fh.read()
    entries = {n: f for n, f, _b in CR.parse_features(text)}
    status = os.path.join("docs", "ROADMAP-INDEX.md") if os.path.isfile(os.path.join(root, "docs", "ROADMAP-INDEX.md")) \
        else os.path.join("docs", "ROADMAP.md")
    validate_config(cfg)
    done, pending, discharged, doubtful = classify(root, entries, order, cfg, roadmap_rel)
    if doubtful:
        raise RuntimeError(doubtful_message(doubtful))
    lanes = max(1, int(cfg.get("lanes") or 1))
    lane_of, load = {}, {n: 0 for n in range(1, lanes + 1)}
    # a feature with a worktree keeps it, and its lane: counted first, so the rest balance around it
    trees = feature_worktrees(root)
    if lanes == 1:
        stray = sorted(n for n in pending if "feat/" + n in trees)
        if stray:
            raise RuntimeError("lanes is 1, but %s still has a worktree from a run with more lanes (%s): git refuses to "
                               "check a branch out in two places. Finish it with lanes above 1, or remove it "
                               "(git worktree remove <path>, after saving what is in it)" % (stray[0], trees["feat/" + stray[0]]))
        trees = {}
    kept = {}
    for name in pending:
        path = trees.get("feat/" + name)
        if path:
            m = re.search(r"/lane(\d+)/[^/]+$", path.replace(os.sep, "/"))
            lane = int(m.group(1)) if m and 1 <= int(m.group(1)) <= lanes else None
            kept[name] = (path, lane)
            if lane:
                load[lane] += 1
    feats = []
    for name in pending:
        fields = entries[name]
        floor, _why = CR.derive_tier(fields)
        stated, _r = CR.stated_tier(fields)
        tier = stated if stated and CR.TIER_RANK[stated] >= CR.TIER_RANK[floor] else floor
        deps = [d for d in deps_of(fields) if d in pending and d != name]
        first = next((lane_of[d] for d in deps if d in lane_of), None)
        keeps = kept.get(name, (None, None))[1]
        lane = keeps or first or min(load, key=lambda k: (load[k], k))
        lane_of[name] = lane
        if not keeps:
            load[lane] += 1
        feats.append({"name": name, "roadmap": roadmap_rel, "tier": tier, "dependsOn": deps, "lane": lane})
        if name in kept:
            feats[-1]["worktree"] = kept[name][0]
    args = {
        "project": root, "skillDir": SKILL_DIR, "specKit": {"specsDir": SPECS, "report": REPORT},
        "statusPath": status, "mainBranch": cfg.get("mainBranch") or "main", "gate": cfg["gate"],
        "barrierGate": (cfg.get("barrierGate") or "").strip() or None, **({"postMerge": cfg["postMerge"].strip()} if isinstance(cfg.get("postMerge"), str) and cfg["postMerge"].strip() else {}), "barrierEvery": int(cfg.get("barrierEvery") or 0),
        "model": printed_model(cfg), "gateOrder": cfg.get("gateOrder") or "gate-first", "mergeGate": cfg.get("mergeGate") or "rerun",
        "verifier": verifier_policy(cfg), "selfMutate": self_mutate_policy(cfg),
        **({"models": models_policy(cfg)} if models_policy(cfg) else {}),
        "testHint": cfg.get("testHint") or "", "setup": cfg.get("setup") or "", "push": bool(cfg.get("push")),
        "lanes": lanes, "worktreeRoot": root.rstrip("/") + ".lanes", "checklist": cfg.get("checklist"),
        "effort": cfg.get("effort") or DEFAULT_CONFIG["effort"],
        "maxAttempts": cfg.get("maxAttempts") or DEFAULT_CONFIG["maxAttempts"], "features": feats,
        # always printed, null when unset: a key a planner dropped is detectable (the manager checks them as it checks `verifier`)
        "hardware": cfg.get("hardware"), "noVerdict": no_verdict_policy(cfg), "gateExpect": cfg.get("gateExpect"),
        "spinStop": spin_stop_policy(cfg), "lessons": lessons_policy(cfg),
    }
    if cfg.get("mainGate") is not False:
        # R2: the main branch's gate, proved or not, before the first dispatch. `command` is always the confirmed `gate` and `kind`
        # always `gate`: gate-facts.py main-owed and main-record are defined on that command's hash, so a barrier run would record a
        # proof main-owed never compares (the barrier keeps its own `barrierGate`). `proved` comes from main-owed.
        rc, lines = main_owed(root)
        if rc not in (0, 1):
            raise RuntimeError("gate-facts.py main-owed could not decide, so the launch is refused: %s" % ("; ".join(lines) or "no output"))
        args["mainGate"] = {"command": cfg["gate"], "kind": "gate",
                            "sha": git(root, "rev-parse", "refs/heads/" + (cfg.get("mainBranch") or "main")), "proved": rc == 0}
    if cfg.get("waitChunk"):  # seconds per wait on a detached gate; only tests set it lower
        args["waitChunk"] = int(cfg["waitChunk"])
    owed = barrier_pending(root, cfg)
    if owed:
        args["barrierPending"] = owed
    return args, {"done": done, "discharged": discharged, "pending": pending, "specKit": launch["specKit"],
                  "hardware": launch["hardware"]}


SLUG_RE = re.compile(r"`?docs/ROADMAP-([A-Za-z0-9][\w-]*)\.md`?")


AUTONOMY = ("decide", "unblock")
GATE_ORDERS = ("gate-first", "verify-first")
MERGE_GATES = ("rerun", "receipt")
SURVIVOR_SEVERITIES = ("blocker", "major", "minor")
ROUND_MODES = ("scoped", "full")
TIERS = ("A", "B", "C")
MODEL_ROLES = ("build", "prove", "verify", "review", "merge", "record", "triage", "barrier")
# `retry` is not a role: the level of the builder's next attempt after a refused one, off unless named (roadmap-pipeline.js, builderEffort).
EFFORT_ROLES = ("implement", "prove", "verify", "review", "merge", "record", "triage", "retry")
EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")
# What --init wrote into every pipeline.json up to 5.1.0 (the same block in every public tag, 4.0.1 to 5.1.0): a file that still holds
# it was given these levels by the skill, not by a person who chose them.
OLD_DEFAULT_EFFORT = {"implement": {"A": "xhigh", "B": "xhigh", "C": "xhigh"}, "verify": {"A": "xhigh", "B": "xhigh", "C": "xhigh"}, "review": "xhigh"}
OLD_DEFAULT_DECOMPOSE = "xhigh"
# Every key of pipeline.json this version reads. A key outside the list used to be ignored, which is how a setting
# that does nothing gets trusted: a project's `postMerge` lived only in a local patch of the skill and a reinstall
# would have dropped it without a word.
CONFIG_KEYS = ("confirmed", "gate", "barrierGate", "barrierEvery", "gateOrder", "mergeGate", "verifier", "selfMutate", "model", "models",
               "testHint", "setup", "postMerge", "push", "mainBranch", "lanes", "checklist", "effort", "maxAttempts",
               "manager", "featureStatus", "waitChunk", "hardware", "noVerdict", "gateExpect", "mainGate", "spinStop", "lessons", "walk",
               "intermittentAccepted")
VERIFIER_KEYS = ("sensor", "survivor", "rounds")
# Keys of `manager` that mean something. A key outside this list was silently ignored before 3.41.0, which
# is how a setting that does nothing gets trusted: "passes" was a local patch of one project, and is
# refused by name because ignoring it would let its owner believe a second pass happens.
MANAGER_KEYS = ("delegation", "delegatedOn", "autonomy", "stopAt", "sectionsPerRun", "decomposeModel", "effort")
MANAGER_EFFORT_KEYS = ("decompose", "plan", "final")


def _whole(n, least):
    return isinstance(n, int) and not isinstance(n, bool) and n >= least


def effort_warnings(cfg):
    """What --check-config says of the levels in the file, in any project (it changes no exit code): levels an earlier version's --init wrote, and
    each tier where a named effort.retry cannot raise the builder (the rule of builderEffort in roadmap-pipeline.js). config_problems judges the types."""
    out = []
    ef = cfg.get("effort") if isinstance(cfg.get("effort"), dict) else {}
    mgr = cfg.get("manager") if isinstance(cfg.get("manager"), dict) else {}
    mef = mgr.get("effort") if isinstance(mgr.get("effort"), dict) else {}
    if all(ef.get(k) == v for k, v in OLD_DEFAULT_EFFORT.items()):
        out.append("effort holds the levels --init wrote up to 5.1.0 (implement, verify and review at xhigh at every tier): an earlier version's defaults, used as they are. "
                   "Today's defaults are medium at every role (record low); to take them delete the effort key, or edit those three levels "
                   "to medium and add \"triage\": \"medium\"; to keep these, change nothing. (effort.retry, a level for the builder after a refused attempt, is an option and off by default)")
    if mef.get("decompose") == OLD_DEFAULT_DECOMPOSE:
        out.append("manager.effort.decompose is xhigh, what --init wrote up to 5.1.0: an earlier version's default, used as it is. Today's is medium; to take it delete that key "
                   "or write \"medium\"; to keep this one, change nothing")
    if ef.get("retry") is not None:
        at = lambda key, tier: ef[key].get(tier) if isinstance(ef.get(key), dict) else ef.get(key)
        for tier in TIERS:
            own, up = at("implement", tier), at("retry", tier)
            if any(x is not None and x not in EFFORT_LEVELS for x in (own, up)):
                continue  # a PROBLEM line names it
            why = ("effort.retry names no level for it" if up is None
                   else "effort.implement names no level for it, and the session's cannot be compared" if own is None
                   else "it is not above effort.implement (%s)" % own if EFFORT_LEVELS.index(up) <= EFFORT_LEVELS.index(own) else "")
            if why:
                out.append("effort.retry raises nothing at tier %s: %s" % (tier, why))
    return out


def config_problems(cfg):
    """Every problem with the pipeline.json values this script reads, as a list of sentences — each starts with
    the key it is about. A missing key or null means "unset". A value of the wrong type is a problem, and so is an empty
    one where something must be given (gate, model, a models entry) and a postMerge of only spaces (leave the key
    out); an empty barrierGate reads as none. 3.43.1 said every falsy value was a problem, which held for only a few keys (review of
    3.47.0). The project's own state — whether the main branch exists, whether the person confirmed — is check_config's.
    `hardware` and `gateExpect` are judged by their owners' validators (hardware-probe.py, gate-facts.py), never here."""
    out = []
    if isinstance(cfg, dict):
        stray = sorted(k for k in cfg if k not in CONFIG_KEYS)
        if stray:
            out.append("%s %s read by nothing in this version, so %s would be silently ignored; the keys are %s. If it was a local "
                       "patch of an installed copy of this skill, that patch is not part of this version" % (
                           "has no key" if len(stray) == 1 else "has no keys", ", ".join(stray), "it" if len(stray) == 1 else "they", ", ".join(CONFIG_KEYS)))

    def given(d, k):
        return isinstance(d, dict) and d.get(k) is not None

    def one_of(d, k, allowed, label):
        if given(d, k) and d[k] not in allowed:
            out.append("%s takes %s; not: %r" % (label, " or ".join(allowed), d[k]))
    for key in ("gate", "barrierGate", "postMerge", "setup", "testHint", "checklist", "mainBranch", "model"):
        if given(cfg, key) and not isinstance(cfg[key], str):
            out.append("%s takes a string; not: %r" % (key, cfg[key]))
    for key in ("gate", "model"):
        if isinstance(cfg.get(key), str) and not cfg[key].strip():
            out.append("%s is empty: %s" % (key, "give the command every feature must pass" if key == "gate" else "name one, or write \"session\" to use the launching session's model"))
    for key in ("confirmed", "push"):
        if given(cfg, key) and not isinstance(cfg[key], bool):
            out.append("%s takes true or false; not: %r" % (key, cfg[key]))
    if given(cfg, "waitChunk") and not _whole(cfg["waitChunk"], 1):
        out.append("waitChunk takes a whole number of seconds; not: %r" % (cfg["waitChunk"],))
    fs = cfg.get("featureStatus")
    if fs is not None and not (isinstance(fs, dict) and all(isinstance(k, str) and x in ("done", "build") for k, x in fs.items())):
        out.append("featureStatus takes an object of feature name to \"done\" or \"build\"; not: %r" % (fs,))
    if isinstance(cfg.get("postMerge"), str) and not cfg["postMerge"].strip():
        out.append("postMerge is only spaces: leave the key out, or give the command to run once on the main branch after each merge")
    ef = cfg.get("effort")
    if ef is not None and not isinstance(ef, dict):
        out.append("effort takes an object by role; not: %r" % (ef,))
    elif isinstance(ef, dict):
        badr = sorted(k for k in ef if k not in EFFORT_ROLES)
        if badr:
            out.append("effort has no role %s; the roles are %s (retry is the builder's next attempt after a refused one)" % (", ".join(badr), ", ".join(EFFORT_ROLES)))
        for role, lv in ef.items():
            levels = lv.values() if isinstance(lv, dict) else [lv]
            if role == "triage" and isinstance(lv, dict):
                out.append("effort.triage takes one level: a barrier covers features of several tiers; not: %r" % (lv,))
            elif isinstance(lv, dict) and sorted(lv) != sorted(set(lv) & set(TIERS)):
                out.append("effort.%s names a tier that is not A, B or C" % role)
            elif any(x not in EFFORT_LEVELS for x in levels):
                out.append("effort.%s takes %s%s; not: %r" % (role, ", ".join(EFFORT_LEVELS), "" if role == "triage" else " (or an object by tier A, B, C of them)", lv))
    ma = cfg.get("maxAttempts")
    if ma is not None and not (isinstance(ma, dict) and all(k in TIERS and _whole(v, 1) for k, v in ma.items())):
        out.append("maxAttempts takes a whole number of at least 1 for A, B and C; not: %r" % (ma,))
    one_of(cfg, "gateOrder", GATE_ORDERS, "gateOrder")
    one_of(cfg, "mergeGate", MERGE_GATES, "mergeGate")
    for key in ("barrierEvery", "lanes"):
        if given(cfg, key) and not _whole(cfg[key], 0 if key == "barrierEvery" else 1):
            out.append("%s takes a whole number%s; not: %r" % (key, " (0 = once, at the end)" if key == "barrierEvery" else " of at least 1", cfg[key]))
    if cfg.get("mergeGate") == "receipt":
        if not (isinstance(cfg.get("barrierGate"), str) and cfg["barrierGate"].strip()):
            out.append("mergeGate \"receipt\" needs a barrierGate: the receipt is written by an agent, and the barrier is the one run "
                       "of the project's checks that nobody's word stands in for")
        if not _whole(cfg.get("barrierEvery"), 1):
            out.append("mergeGate \"receipt\" needs barrierEvery of at least 1: with 0 the barrier runs once, at the end, and a run that "
                       "stops early would leave receipt-merged features that no barrier ever ran on")
    v = cfg.get("verifier")
    if v is not None and not isinstance(v, dict):
        out.append("verifier takes an object: {\"sensor\": {\"A\": n, \"B\": n, \"C\": n}, \"survivor\": ..., \"rounds\": ...}; not: %r" % (v,))
    elif isinstance(v, dict):
        stray = sorted(k for k in v if k not in VERIFIER_KEYS)
        if stray:
            out.append("verifier has no key %s; the keys are %s" % (", ".join(stray), ", ".join(VERIFIER_KEYS)))
        if given(v, "sensor"):
            sen = v["sensor"]
            if not isinstance(sen, dict):
                out.append("verifier.sensor takes an object of mutant caps per tier, such as {\"A\": 5, \"B\": 3}; not: %r" % (sen,))
            else:
                badtier = sorted(k for k in sen if k not in TIERS)
                badnum = sorted(k for k, n in sen.items() if k in TIERS and not _whole(n, 1))
                if badtier:
                    out.append("verifier.sensor has no tier %s; the tiers are A, B and C" % ", ".join(badtier))
                if badnum:
                    out.append("verifier.sensor.%s must be a whole number of at least 1 (a tier it does not name has no cap)" % ", ".join(badnum))
        one_of(v, "survivor", SURVIVOR_SEVERITIES, "verifier.survivor")
        one_of(v, "rounds", ROUND_MODES, "verifier.rounds")
    sm = cfg.get("selfMutate")
    if sm is not None and not isinstance(sm, dict):
        out.append("selfMutate takes an object of mutant caps per tier, such as {\"A\": 5, \"B\": 3} (a tier it does not name, or names with 0, "
                   "breaks nothing before it hands over); not: %r" % (sm,))
    elif isinstance(sm, dict):
        badtier = sorted(k for k in sm if k not in TIERS)
        badnum = sorted(k for k, n in sm.items() if k in TIERS and not _whole(n, 0))
        if badtier:
            out.append("selfMutate has no tier %s; the tiers are A, B and C" % ", ".join(badtier))
        if badnum:
            out.append("selfMutate.%s must be a whole number of at least 0 (0 = that tier breaks nothing)" % ", ".join(badnum))
    m = cfg.get("models")
    if m is not None and not isinstance(m, dict):
        out.append("models takes an object: {\"build\": \"<model>\", ...}; not: %r" % (m,))
    elif isinstance(m, dict):
        bad = sorted(k for k in m if k not in MODEL_ROLES)
        if bad:
            out.append("models has no role %s; the roles are %s" % (", ".join(bad), ", ".join(MODEL_ROLES)))
        empty = sorted(k for k, x in m.items() if k in MODEL_ROLES and not (isinstance(x, str) and x.strip()))
        if empty:
            out.append("models.%s must be a model name" % ", models.".join(empty))
        for k in sorted(k for k, x in m.items() if k in MODEL_ROLES and _is_session(x)):
            out.append("models.%s: \"session\" is a value of \"model\" only" % k)
    hw = cfg.get("hardware")
    if hw is not None:
        out += HP.hardware_key_problems(hw)
    nv = cfg.get("noVerdict")
    if nv is not None:
        if not isinstance(nv, dict):
            out.append("noVerdict takes an object {\"perFeature\": n, \"consecutive\": n}; not: %r" % (nv,))
        else:
            stray = sorted(k for k in nv if k not in NO_VERDICT_DEFAULT)
            if stray:
                out.append("noVerdict has no key %s; the keys are perFeature and consecutive" % ", ".join(stray))
            if "perFeature" in nv and not _whole(nv["perFeature"], 0):
                out.append("noVerdict.perFeature takes a whole number of at least 0; not: %r" % (nv["perFeature"],))
            if "consecutive" in nv and not _whole(nv["consecutive"], 1):
                out.append("noVerdict.consecutive takes a whole number of at least 1; not: %r" % (nv["consecutive"],))
    if cfg.get("gateExpect") is not None:
        out += GF.expect_problems(cfg["gateExpect"])
    if cfg.get("mainGate") is not None and cfg["mainGate"] is not False:
        out.append("mainGate takes false (no gate run on the main branch before the first dispatch) or is left out; not: %r" % (cfg["mainGate"],))
    # #4, the spin stop: the owner's alone, off unless it says "feature" (absent, null and false are off); any other value is refused, because
    # a word that reads like "on" and is not would leave it off in silence
    if cfg.get("spinStop") is not None and cfg["spinStop"] is not False and cfg["spinStop"] != "feature":
        out.append("spinStop takes false or \"feature\"; not: %r" % (cfg["spinStop"],))
    # #3, the lessons recorder: the owner's alone, off unless it is true (absent, null and false are off); any other value is refused, because a word that
    # reads like "on" and is not would leave it off in silence
    if cfg.get("lessons") is not None and not isinstance(cfg["lessons"], bool):
        out.append("lessons takes true or false; not: %r" % (cfg["lessons"],))
    # #8, the browser walk: the owner's alone, off unless set; its shape only (walk_problems)
    out += walk_problems(cfg)
    # #47, the red commits the owner accepted after gate-run refused their branch `intermittent-red`: the owner's alone, a list of full shas
    # (gate-run.py reads it from the main branch and refuses any other shape too, but only when a branch has a red: here it is refused at once)
    if cfg.get("intermittentAccepted") is not None and not (isinstance(cfg["intermittentAccepted"], list)
                                              and all(isinstance(v, str) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", v) for v in cfg["intermittentAccepted"])):
        out.append("intermittentAccepted takes a list of full commit shas (40 hexadecimal characters, or 64 in a SHA-256 repository); not: %r"
                   % (cfg["intermittentAccepted"],))
    mgr = cfg.get("manager")
    if mgr is not None and not isinstance(mgr, dict):
        out.append("manager takes an object; not: %r" % (mgr,))
    elif isinstance(mgr, dict):
        stray = sorted(k for k in mgr if k not in MANAGER_KEYS)
        if stray:
            note = (" \"passes\" was a local patch of one project: a second pass would restart every unfinished feature at attempt 1, "
                    "which is only a second full budget - delete the key and raise the top-level maxAttempts instead (its default is A 5, B 4, C 3)" if "passes" in stray else "")
            out.append("manager has no key %s; the keys are %s.%s" % (", ".join(stray), ", ".join(MANAGER_KEYS), note))
        one_of(mgr, "autonomy", AUTONOMY, "manager.autonomy")
        if given(mgr, "sectionsPerRun") and not _whole(mgr["sectionsPerRun"], 1):
            out.append("manager.sectionsPerRun takes a whole number of at least 1; not: %r" % (mgr["sectionsPerRun"],))
        if given(mgr, "stopAt") and not (isinstance(mgr["stopAt"], list) and all(isinstance(x, str) for x in mgr["stopAt"])):
            out.append("manager.stopAt takes a list of section slugs; not: %r" % (mgr["stopAt"],))
        for k in ("delegation", "delegatedOn", "decomposeModel"):
            if given(mgr, k) and not isinstance(mgr[k], str):
                out.append("manager.%s takes a string; not: %r" % (k, mgr[k]))
        if _is_session(mgr.get("decomposeModel")):
            out.append("manager.decomposeModel: \"session\" is a value of \"model\" only: leave decomposeModel null to use \"model\"")
        # an empty delegation is --init's default, and only manager mode needs one: manager_args refuses it there
        if given(mgr, "effort"):
            ef = mgr["effort"]
            if not isinstance(ef, dict):
                out.append("manager.effort takes an object with %s; not: %r" % (", ".join(MANAGER_EFFORT_KEYS), ef))
            else:
                badk = sorted(k for k in ef if k not in MANAGER_EFFORT_KEYS)
                if badk:
                    out.append("manager.effort has no key %s; the keys are %s" % (", ".join(badk), ", ".join(MANAGER_EFFORT_KEYS)))
                for k in MANAGER_EFFORT_KEYS:
                    if k in ef and ef[k] not in EFFORT_LEVELS:  # a null here is not the default: it would reach the agent as no level, the session's
                        out.append("manager.effort.%s takes %s (leave the key out for the default); not: %r" % (k, ", ".join(EFFORT_LEVELS), ef[k]))
    return out


def validate_config(cfg):
    problems = config_problems(cfg)
    if problems:
        raise RuntimeError("%s: %s" % (CONFIG, "; ".join(problems)))


SESSION_MODEL = "session"  # the `model` value that chooses the launching session's model on purpose; printed as a null model
# The refusals of a launch with no model chosen (one line each; the roles are named in MODEL_ROLES order). A null model is not a model,
# it is the session's, and a run once went out on one nobody chose; the stderr notice that said so was a line the launcher is told not to read.
NO_MODEL_LINE = ('docs/process/pipeline.json chooses no model for %s: those agents would run on the model of the session that launches the Workflow, '
                 'and a run once went out on a model nobody chose. Set "model" to a model name, or to "session" to use that session\'s model on purpose, '
                 'or name every role in "models"; write it only at the person\'s word, then launch again')
NO_MANAGER_MODEL_LINE = ('docs/process/pipeline.json sets no "model": manager mode\'s own agents (the main-tip check, the classifier\'s guard, the planner, '
                         'the final recorder, and the classifier and the decomposer unless "manager.decomposeModel" names one) take "model" and never '
                         '"models", so they would run on the model of the session that launches the Workflow, which nobody chose. Set "model" to a '
                         'model name, or to "session" to use that session\'s model on purpose; write it only at the person\'s word, then launch again')


def _is_session(value):
    return isinstance(value, str) and value.strip() == SESSION_MODEL


def model_refusal(cfg, manager=False):
    """The one line a launch is refused with when the config leaves an agent on a model nobody chose, else None. The roadmap path
    needs `model` (a model name, or "session") or a `models` that names all eight roles; manager mode needs `model` whatever `models`
    says, because its own agents take `model` only. A value that is given but of the wrong shape counts as given here: config_problems
    refuses it, before anything is printed."""
    if cfg.get("model") is not None:
        return None
    if manager:
        return NO_MANAGER_MODEL_LINE
    models = cfg.get("models") if isinstance(cfg.get("models"), dict) else {}
    missing = [r for r in MODEL_ROLES if models.get(r) is None]
    if not missing:
        return None
    return NO_MODEL_LINE % ", ".join(missing)


def printed_model(cfg):
    """`model` as the args carry it: "session" and an unset model are both null (no agent is given a model id, so each runs on the
    launching session's model); the Workflow scripts never see the word."""
    return None if _is_session(cfg.get("model")) else (cfg.get("model") or None)


def models_policy(cfg):
    """`models`, normalised (names trimmed) after validate_config accepted it. A role it does not name uses `model`."""
    m = cfg.get("models")
    return {k: v.strip() for k, v in m.items()} if isinstance(m, dict) and m else None


def verifier_policy(cfg):
    """`verifier`, normalised after validate_config accepted it: the cap of mutants per tier that was named, the
    severity of a survivor, and how a round after the first is verified."""
    v = cfg.get("verifier")
    if not isinstance(v, dict):
        return None
    out = {}
    if isinstance(v.get("sensor"), dict) and v["sensor"]:
        out["sensor"] = dict(v["sensor"])
    for k in ("survivor", "rounds"):
        if v.get(k):
            out[k] = v[k]
    return out or None


def self_mutate_policy(cfg):
    """`selfMutate`, normalised after validate_config accepted it: the tiers whose builder breaks its own code before it
    hands over, with the cap of mutants for each. A tier at 0 or not named breaks nothing; none named is no policy."""
    sm = cfg.get("selfMutate")
    if not isinstance(sm, dict):
        return None
    out = {k: n for k, n in sm.items() if k in TIERS and _whole(n, 1)}
    return out or None


def index_sections(root):
    """Sections in build order from docs/ROADMAP-INDEX.md: its `## Roadmaps` table, ordered by the
    numbered list in `## Ordering` (table order when that list names none of them). A single-section
    project is one section: docs/ROADMAP.md, already decomposed by Phase 2."""
    path = os.path.join(root, "docs", "ROADMAP-INDEX.md")
    for p in (path, os.path.join(root, "docs", "ROADMAP.md")):  # addendum C.2 (b): read, or (the single roadmap) decides the one section
        exact_or_refuse(root, p)
    if not os.path.isfile(path):
        if os.path.isfile(os.path.join(root, "docs", "ROADMAP.md")):
            return [{"slug": "roadmap", "roadmap": "docs/ROADMAP.md", "txt": "docs/roadmap.txt", "dependsOn": []}]
        raise RuntimeError("no docs/ROADMAP-INDEX.md and no docs/ROADMAP.md: nothing for manager mode to build")
    text = open(path, encoding="utf-8").read()
    table = CR.block(text, "## Roadmaps")
    if table is None:
        raise RuntimeError("docs/ROADMAP-INDEX.md has no `## Roadmaps` table")
    rows = []
    for line in table.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 5 or not SLUG_RE.search(cells[1]):
            continue
        slug = SLUG_RE.search(cells[1]).group(1)
        txt = re.search(r"`?(docs/roadmap-[\w-]+\.txt)`?", cells[2])
        deps = re.findall(r"`([A-Za-z0-9][\w-]*)`", cells[4])
        rows.append({"slug": slug, "roadmap": "docs/ROADMAP-%s.md" % slug,
                     "txt": txt.group(1) if txt else "docs/roadmap-%s.txt" % slug, "dependsOn": deps})
    if not rows:
        raise RuntimeError("docs/ROADMAP-INDEX.md `## Roadmaps` has no row naming a docs/ROADMAP-<slug>.md")
    by = {r["slug"]: r for r in rows}
    ordering = CR.block(text, "## Ordering") or ""
    order = []
    for line in ordering.splitlines():
        m = re.match(r"^\s*\d+\.\s+.*?`([A-Za-z0-9][\w-]*)`", line)
        if m and m.group(1) in by and m.group(1) not in order:
            order.append(m.group(1))
    order += [r["slug"] for r in rows if r["slug"] not in order]
    return [by[s] for s in order]


def section_states(root, cfg=None):
    """Each section, with `decomposed`, the features still to build, and the doubtful ones."""
    out = []
    for sec in index_sections(root):
        for p in (os.path.join(root, sec["txt"]), os.path.join(root, sec["roadmap"])):  # addendum C.2 (b): both are read
            exact_or_refuse(root, p)
        names = CR.txt_names(os.path.join(root, sec["txt"]))
        decomposed = bool(names) and os.path.isfile(os.path.join(root, sec["roadmap"]))
        pending, doubtful = [], {}
        if decomposed:
            with open(os.path.join(root, sec["roadmap"]), encoding="utf-8") as fh:
                entries = {n: f for n, f, _b in CR.parse_features(fh.read())}
            _d, pending, _q, doubtful = classify(root, entries, names, cfg or {}, sec["roadmap"])
        out.append(dict(sec, decomposed=decomposed, pending=pending, doubtful=doubtful))
    return out


def manager_args(root, cfg):
    validate_config(cfg)
    launch_refusals(root, cfg)
    mgr = dict(DEFAULT_CONFIG["manager"], **(cfg.get("manager") or {}))
    if not (mgr.get("delegation") or "").strip():
        raise RuntimeError("%s has no manager.delegation: manager mode decides what would otherwise be asked, "
                           "and only the owner can hand that over, in their own words" % CONFIG)
    if mgr.get("autonomy", "decide") not in AUTONOMY:
        raise RuntimeError("%s manager.autonomy takes \"decide\" or \"unblock\"" % CONFIG)
    secs = section_states(root, cfg)
    # A slug that matches no section reserves nothing, and the manager then builds the section the owner meant to keep
    # (`mony`, `Money`, a file name): refused here, as a gate must refuse what it cannot judge (review of 3.49.0).
    unknown = [x for x in (mgr.get("stopAt") or []) if x not in {s["slug"] for s in secs}]
    if unknown:
        raise RuntimeError("%s manager.stopAt names %s, which is not a section slug of this project (%s): the manager would "
                           "build the section you meant to reserve" % (CONFIG, ", ".join(unknown), ", ".join(s["slug"] for s in secs)))
    owed = barrier_pending(root, cfg)
    status = os.path.join("docs", "ROADMAP-INDEX.md")
    if not os.path.isfile(os.path.join(root, status)):
        status = os.path.join("docs", "ROADMAP.md")
    return {
        "project": root, "skillDir": SKILL_DIR, "specKit": {"specsDir": SPECS, "report": REPORT},
        "statusPath": status, "mainBranch": cfg.get("mainBranch") or "main",
        "pipelineScript": os.path.join(SKILL_DIR, "scripts", "roadmap-pipeline.js"),
        "model": printed_model(cfg), "decomposeModel": mgr.get("decomposeModel") or None,
        "delegation": mgr["delegation"].strip(), "delegatedOn": mgr.get("delegatedOn") or "",
        "autonomy": mgr.get("autonomy") or "decide",
        "stopAt": list(mgr.get("stopAt") or []), "sectionsPerRun": int(mgr.get("sectionsPerRun") or 4),
        "effort": dict(DEFAULT_CONFIG["manager"]["effort"], **(mgr.get("effort") or {})),
        "sections": secs,
        **({"barrierPending": owed} if owed else {}),
    }


# --------------------------------------------------------------------------- the launch contract, against real wrappers

FAKE_SCRIPT = (
    "import json, os, sys, time\n"
    "here = os.path.dirname(os.path.abspath(__file__))\n"
    "name = os.path.basename(os.path.abspath(__file__))\n"
    "with open(os.path.join(here, 'calls.log'), 'a') as fh:\n"
    "    fh.write(json.dumps([name] + sys.argv[1:]) + '\\n')\n"
    "spec = json.load(open(os.path.join(here, 'table.json'))).get(name + ' ' + sys.argv[1])\n"
    "if spec is None:\n    print('fake: no entry', file=sys.stderr); sys.exit(99)\n"
    "if spec.get('sleep'):\n    time.sleep(spec['sleep'])\n"
    "if spec.get('raise'):\n    raise RuntimeError('boom')\n"
    "for ln in spec.get('out', []):\n    print(ln)\n"
    "for ln in spec.get('err', []):\n    print(ln, file=sys.stderr)\n"
    "sys.exit(spec.get('rc', 0))\n")
FAKE_OK = {
    "speckit-seed.py preflight": {"rc": 0, "out": ["speckit-seed: preflight ok"]},
    "speckit-seed.py constitution": {"rc": 0, "out": ["speckit-seed: constitution unchanged"]},
    "hardware-probe.py check": {"rc": 0, "out": ["hardware-probe: confirmed and fresh"]},
    "gate-facts.py main-owed": {"rc": 0, "out": ["gate-facts: main-owed proved"]},
    "speckit-gate.py check": {"rc": 1, "out": ["refused: no-report: verification.md is missing", "speckit-gate: n-one not done (1 refusals)"]},
}
LAUNCH_CONFIG = {"confirmed": True, "gate": "make check", "mainBranch": "master", "hardware": {"status": "declined"}, "model": "session"}


def _contract_cases(tmp, expect, real):
    """The launch contract run end to end: every seam is the REAL function (the caller's fakes are put back afterwards), and the
    four scripts they run are fakes that answer from a table and log the argv they were given. What it proves that a fake seam
    cannot: the argv each script is called with, what each exit and each timeout reads as, the positive path, and that the
    committed pipeline.json is the one the launch is judged on."""
    import io
    import contextlib
    seams, paths = tuple(real), ("GATE_SCRIPT", "SEED_SCRIPT", "PROBE_SCRIPT", "FACTS_SCRIPT", "SCRIPT_TIMEOUT_S")
    saved = {n: globals()[n] for n in seams + paths}
    fake = os.path.join(tmp, "contract-fakes")
    os.makedirs(fake)
    for n in ("speckit-gate.py", "speckit-seed.py", "hardware-probe.py", "gate-facts.py"):
        with open(os.path.join(fake, n), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(FAKE_SCRIPT)
    for var, n in (("GATE_SCRIPT", "speckit-gate.py"), ("SEED_SCRIPT", "speckit-seed.py"), ("PROBE_SCRIPT", "hardware-probe.py"),
                   ("FACTS_SCRIPT", "gate-facts.py")):
        globals()[var] = os.path.join(fake, n)
    for n in seams:
        globals()[n] = real[n]
    ident = ["-c", "user.email=t@t", "-c", "user.name=t"]

    def table(over=None):
        with open(os.path.join(fake, "table.json"), "w", encoding="utf-8", newline="\n") as fh:
            json.dump(dict(FAKE_OK, **(over or {})), fh)
        if os.path.exists(os.path.join(fake, "calls.log")):
            os.remove(os.path.join(fake, "calls.log"))

    def calls():
        path = os.path.join(fake, "calls.log")
        return [json.loads(ln) for ln in open(path, encoding="utf-8").read().splitlines()] if os.path.exists(path) else []

    def project(name, committed, working="same"):
        d = os.path.join(tmp, "contract-" + name)
        for sub in (os.path.join("docs", "process"), os.path.join(SPECS, "n-one")):
            os.makedirs(os.path.join(d, sub))
        with open(os.path.join(d, "docs", "roadmap.txt"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("n-one\n")
        with open(os.path.join(d, "docs", "ROADMAP.md"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("# R\n\n### n-one\n\n- **objective** \u2014 one.\n- **size** \u2014 Small\n- **implicit dimensions present** \u2014 none\n"
                     "- **external contract consumed** \u2014 none\n")
        with open(os.path.join(d, SPECS, "n-one", "notes.txt"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("x\n")
        put(d, committed)
        subprocess.run(["git", "init", "-q", "-b", "master", d], check=True)
        subprocess.run(["git", "-C", d, "add", "-A"], check=True)
        subprocess.run(["git", "-C", d] + ident + ["commit", "-q", "-m", "project"], check=True)
        if working != "same":
            put(d, working)
        return d

    def put(d, value):
        path = os.path.join(d, CONFIG)
        if os.path.lexists(path):
            if os.path.isdir(path) and not sdrlib.is_link(path):
                os.rmdir(path)
            else:
                os.remove(path)
        if value is None:
            return
        with open(path, "wb") as fh:
            fh.write(value if isinstance(value, bytes) else json.dumps(value).encode("utf-8"))

    def run(d, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = main(["--root", d] + list(argv))
        return rc, out.getvalue(), err.getvalue()
    try:
        table()
        d = project("ok", LAUNCH_CONFIG)
        tip = git(d, "rev-parse", "master")
        rc, out, err = run(d)
        args = json.loads(out) if rc == 0 else {}
        expect("a launch whose every wrapper is real and every script answers ok plans, and prints what the scripts said",
               rc == 0 and args.get("mainGate") == {"command": "make check", "kind": "gate", "sha": tip, "proved": True}
               and args.get("hardware") == {"status": "declined"} and "Spec Kit: preflight ok" in err
               and "hardware: confirmed and fresh" in err and [f["name"] for f in args.get("features", [])] == ["n-one"])
        expect("each script is called with exactly the arguments its contract gives",
               calls() == [["speckit-seed.py", "preflight", "--root", d], ["speckit-seed.py", "constitution", "--check", "--root", d],
                           ["hardware-probe.py", "check", "--root", d], ["speckit-gate.py", "check", "n-one", "--root", d, "--main", "master"],
                           ["gate-facts.py", "main-owed", "--root", d]])
        table({"gate-facts.py main-owed": {"rc": 1, "out": ["gate-facts: main-owed owed no record"]}})
        expect("a main gate that is owed prints proved false", json.loads(run(d)[1])["mainGate"]["proved"] is False)
        table()

        # the main branch's tip, whatever the root's HEAD is: a detached commit the main branch contains is frozen mode too
        subprocess.run(["git", "-C", d] + ident + ["commit", "-q", "--allow-empty", "-m", "second"], check=True)
        tip2 = git(d, "rev-parse", "master")
        subprocess.run(["git", "-C", d, "checkout", "-q", "--detach", "HEAD~1"], check=True)
        rc, out, err = run(d)
        expect("with the root detached at an ancestor of main the plan names main's tip, not the root's HEAD",
               rc == 0 and json.loads(out)["mainGate"]["sha"] == tip2 and tip2 != git(d, "rev-parse", "HEAD"))
        subprocess.run(["git", "-C", d, "checkout", "-q", "-b", "side"], check=True)
        subprocess.run(["git", "-C", d] + ident + ["commit", "-q", "--allow-empty", "-m", "off main"], check=True)
        subprocess.run(["git", "-C", d, "checkout", "-q", "--detach", "side"], check=True)
        rc, out, err = run(d)
        expect("a detached commit the main branch does not contain is refused with the checkout instruction",
               rc == 1 and out == "" and "a detached commit" in err and "git checkout master" in err)
        subprocess.run(["git", "-C", d, "checkout", "-q", "master"], check=True)

        # a null model is the session's, and a run once went out on one nobody chose: the launch is refused until the config chooses
        # one for every agent ("session" is that choice, made on purpose). The stderr notice it replaces was a line the launcher is told not to read.
        no_model = {k: v for k, v in LAUNCH_CONFIG.items() if k != "model"}
        every_role = {r: "m-" + r for r in MODEL_ROLES}
        rc, out, err = run(project("no-model", no_model))
        expect("with no model chosen the launch is refused in one line and prints no args",
               rc == 1 and out == "" and len(err.strip().splitlines()) == 1
               and err.startswith("docs/process/pipeline.json chooses no model for build, prove, verify, review, merge, record, triage, barrier: ")
               and "write it only at the person's word" in err)
        rc, out, err = run(d)
        args = json.loads(out) if rc == 0 else {}
        rc_sp, out_sp, err_sp = run(project("session-spaced", dict(LAUNCH_CONFIG, model=" session ")))
        args_sp = json.loads(out_sp) if rc_sp == 0 else {}
        expect("\"model\": \"session\" launches and prints a null model",
               rc == 0 and "model" in args and args["model"] is None and "models" not in args
               and not any(SESSION_MODEL in str(v) for v in [args.get("model")] + list((args.get("models") or {}).values()))
               and rc_sp == 0 and "model" in args_sp and args_sp["model"] is None)
        rc, out, err = run(project("all-roles", dict(no_model, models=every_role)))
        expect("a models that names every role launches without model",
               rc == 0 and json.loads(out)["models"] == every_role and json.loads(out)["model"] is None)
        rc, out, err = run(project("some-roles", dict(no_model, models={"build": "haiku", "verify": "opus"})))
        expect("a models that leaves roles out, with no model, is refused and names them",
               rc == 1 and out == "" and len(err.strip().splitlines()) == 1
               and err.startswith("docs/process/pipeline.json chooses no model for prove, review, merge, record, triage, barrier: "))
        rc, out, err = run(project("session-in-models", dict(LAUNCH_CONFIG, models={"build": "session", "verify": "opus"})))
        expect("\"session\" inside models is refused",
               'models.build: "session" is a value of "model" only' in config_problems({"models": {"build": "session"}})
               and rc == 1 and out == "" and 'models.build: "session" is a value of "model" only' in err
               and not any("models.verify" in p for p in config_problems({"models": {"build": "session", "verify": "opus"}})))
        rc, out, err = run(project("cc-no-model", no_model), "--check-config")
        expect("--check-config lists a model nobody chose as a problem and exits 1",
               rc == 1 and "PROBLEM  docs/process/pipeline.json chooses no model for build, prove" in out
               and 'models: none chosen: a launch is refused (set "model", "session" included, or every role in "models")' in out)

        # review of manager mode (R4, MINOR-4): a dirty project tree is refused before anything runs (only the barrier and main-gate agents looked, after the run began)
        dd = project("dirty", LAUNCH_CONFIG)
        rc, out, err = run(dd)
        expect("a clean tree launches", rc == 0 and out != "")
        for how, change in (("an unstaged edit", lambda: open(os.path.join(dd, "docs", "ROADMAP.md"), "a", encoding="utf-8", newline="\n").write("x\n")), ):
            change()
            rc, out, err = run(dd)
            expect("%s of a tracked file refuses the launch, names the file and prints nothing to plan on" % how, rc == 1 and out == "" and "docs/ROADMAP.md" in err and "uncommitted changes" in err and "Traceback" not in err)
        subprocess.run(["git", "-C", dd, "add", "docs/ROADMAP.md"], check=True)
        rc, out, err = run(dd)
        expect("a staged edit is dirty too", rc == 1 and "docs/ROADMAP.md" in err)
        subprocess.run(["git", "-C", dd, "checkout", "-q", "HEAD", "--", "docs/ROADMAP.md"], check=True)
        with open(os.path.join(dd, "untracked.txt"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("x\n")
        rc, out, err = run(dd)
        expect("an untracked file is not a change to a tracked one: the pipeline's own files may be untracked", rc == 0 and out != "")
        names = ["f%d.txt" % i for i in range(7)] + ["ev\x1b[2Jil.txt"]
        for n in names[:-1]:
            with open(os.path.join(dd, n), "w", encoding="utf-8", newline="\n") as fh:
                fh.write("1\n")
        subprocess.run(["git", "-C", dd, "add", "-A"], check=True)
        subprocess.run(["git", "-C", dd] + ident + ["commit", "-q", "-m", "more tracked files"], check=True)
        # WINDOWS-PORT-ADDENDUM Revision 13: NTFS refuses a control character in a file name, so the ESC name is committed through the index
        # alone (every OS) and never written to the working tree: there it is a tracked file that is missing, as dirty as an edited one
        for args in (("config", "user.email", "t@t"), ("config", "user.name", "t")):
            subprocess.run(["git", "-C", dd] + list(args), check=True)
        with sdrlib.git_isolation(dd):  # as commit_paths' docstring asks, here and not only through main's isolation of the whole selftest
            sdrlib.commit_paths(dd, {names[-1]: b"1\n"}, "refs/heads/master", "a tracked file named with a control character")
        for n in names[:-1]:
            with open(os.path.join(dd, n), "a", encoding="utf-8", newline="\n") as fh:
                fh.write("2\n")
        rc, out, err = run(dd)
        expect("more than five dirty files name the first five and count the rest", rc == 1 and "8 tracked file(s)" in err and " and 3 more" in err and err.count(".txt") == 5)
        expect("a file name with a control character is printed as an escape: no ESC reaches the output", "\x1b" not in err and "ev\\x1b[2Jil.txt" in err)
        names_only = dirty_tracked(dd)
        expect("dirty_tracked lists every path, the raw names included", names_only is not None and len(names_only) == 8 and "ev\x1b[2Jil.txt" in names_only)
        bare = os.path.join(tmp, "contract-no-repo")
        os.makedirs(bare)
        ceiling = os.environ.get("GIT_CEILING_DIRECTORIES")
        os.environ["GIT_CEILING_DIRECTORIES"] = tmp  # a temporary directory inside some repository is no reason to find one here
        try:
            expect("dirty_tracked says None where git cannot say (not a repository)", dirty_tracked(bare) is None)
        finally:
            if ceiling is None:
                os.environ.pop("GIT_CEILING_DIRECTORIES", None)
            else:
                os.environ["GIT_CEILING_DIRECTORIES"] = ceiling
        # the ESC name's commit is taken back through the index alone, so no checkout below ever writes that name (Revision 13)
        subprocess.run(["git", "-C", dd, "-c", "core.protectNTFS=false", "reset", "-q", "--mixed", "HEAD~1"], check=True)
        subprocess.run(["git", "-C", dd, "reset", "-q", "--hard", "HEAD"], check=True)
        subprocess.run(["git", "-C", dd, "mv", "f0.txt", "moved.txt"], check=True)
        expect("a staged rename is one path (the new name), not two: the source is the next record and is skipped", dirty_tracked(dd) == ["moved.txt"])
        subprocess.run(["git", "-C", dd, "reset", "-q", "--hard", "HEAD"], check=True)
        rc, out, err = run(dd)
        expect("put back, the same tree launches again", rc == 0 and out != "")

        # RF1: the printed value must be the value that runs
        def refused(label, committed, working, word, *more):
            dd = project(label, committed, working)
            rc, out, err = run(dd)
            return rc == 1 and out == "" and word in err and all(m in err for m in more) and "Traceback" not in err
        expect("a pipeline.json that says confirmed where the main branch's copy says false is refused, naming both values",
               refused("conf-false", dict(LAUNCH_CONFIG, confirmed=False), LAUNCH_CONFIG, "not confirmed on master", "false", "true"))
        expect("confirmed must be the boolean true in the main branch's copy: a string there is no confirmation",
               refused("conf-str", dict(LAUNCH_CONFIG, confirmed="true"), LAUNCH_CONFIG, "not confirmed on master", '"true"'))
        expect("confirmed must be the boolean true in the main branch's copy: 1 there is no confirmation",
               refused("conf-one", dict(LAUNCH_CONFIG, confirmed=1), LAUNCH_CONFIG, "not confirmed on master"))
        expect("a main branch copy with no confirmed key is not confirmed",
               refused("conf-none", {k: v for k, v in LAUNCH_CONFIG.items() if k != "confirmed"}, LAUNCH_CONFIG, "not confirmed on master"))
        expect("a gateExpect the working tree declares and the main branch's copy lacks is refused, naming the key and both values",
               refused("expect-wt", LAUNCH_CONFIG, dict(LAUNCH_CONFIG, gateExpect={"format": "unittest"}), "gateExpect",
                       '{"format": "unittest"}', "absent"))
        expect("a gateExpect the main branch's copy declares and the working tree lacks is refused",
               refused("expect-main", dict(LAUNCH_CONFIG, gateExpect={"format": "node-test"}), LAUNCH_CONFIG, "gateExpect", "node-test"))
        for i, (label, value) in enumerate((("the string true", "true"), ("the string false", "false"), ("1", 1), ("0", 0), ("false", False),
                                            ("null", None), ("an empty list", []), ("an object", {"yes": True}))):
            expect("a working-tree confirmed of %s is no confirmation, though the main branch's copy says true" % label,
                   refused("wt-conf-%d" % i, LAUNCH_CONFIG, dict(LAUNCH_CONFIG, confirmed=value), "is not confirmed: the gate command"))
        expect("a working-tree pipeline.json with no confirmed key is no confirmation either",
               refused("wt-conf-missing", LAUNCH_CONFIG, {k: v for k, v in LAUNCH_CONFIG.items() if k != "confirmed"}, "is not confirmed: the gate command"))
        expect("a working-tree pipeline.json with an empty gate is refused though confirmed",
               refused("wt-gate-empty", LAUNCH_CONFIG, dict(LAUNCH_CONFIG, gate=""), "is not confirmed: the gate command"))
        expect("a main branch copy that is a JSON array or null is refused as not an object, and the launch plans nothing",
               refused("main-array", b"[]", LAUNCH_CONFIG, "cannot be read as a JSON object") and refused("main-null", b"null", LAUNCH_CONFIG, "cannot be read as a JSON object"))
        for key, there, here in (("barrierGate", "make all", None), ("postMerge", "bash x.sh", None), ("testHint", "pytest", ""),
                                 ("mainBranch", "trunk", "master"), ("hardware", {"status": "declined"}, None), ("gate", "make check", "make fast")):
            expect("a working-tree %s that differs from the main branch's copy is refused, naming the key" % key,
                   refused("diff-" + key, dict(LAUNCH_CONFIG, **{key: there}), dict(LAUNCH_CONFIG, **{key: here}), "differs between the working tree and master for `%s`" % key,
                           "%s here and %s on master" % (_shown(here), _shown(there))))
        for i, (label, there, here) in enumerate((("1 and true", 1, True), ("0 and false", 0, False), ("1.0 and 1", 1.0, 1), ("true and 1", True, 1),
                                                  ("an empty string and false", "", False))):
            expect("a testHint of %s on the two sides is not the same value, and is refused" % label,
                   refused("conflate-%d" % i, dict(LAUNCH_CONFIG, testHint=there), dict(LAUNCH_CONFIG, testHint=here),
                           "differs between the working tree and master for `testHint`"))
        expect("a key that is null on one side and absent on the other is not the same either, and each side is shown as it is",
               refused("null-absent", LAUNCH_CONFIG, dict(LAUNCH_CONFIG, barrierGate=None), "for `barrierGate`", "null here and absent on master")
               and refused("absent-null", dict(LAUNCH_CONFIG, barrierGate=None), LAUNCH_CONFIG, "for `barrierGate`", "absent here and null on master"))
        expect("a missing file on the main branch says where it looked",
               refused("main-nofile", None, LAUNCH_CONFIG, "git has no docs/process/pipeline.json at refs/heads/master"))
        # a tag named like the branch: for a bare name the tag wins, so the runners and this check would read different commits
        dtag = project("tag-wins", LAUNCH_CONFIG)
        subprocess.run(["git", "-C", dtag, "tag", "master"], check=True)
        put(dtag, dict(LAUNCH_CONFIG, confirmed=False))
        subprocess.run(["git", "-C", dtag, "add", "-A"], check=True)
        subprocess.run(["git", "-C", dtag] + ident + ["commit", "-q", "-m", "unconfirm"], check=True)
        put(dtag, LAUNCH_CONFIG)
        rc, out, err = run(dtag)
        expect("a tag named like the main branch does not stand in for it: the branch's unconfirmed copy refuses the launch",
               rc == 1 and out == "" and "not confirmed on master" in err and "false there" in err)
        rc, out, err = run(project("same-expect", dict(LAUNCH_CONFIG, gateExpect={"format": "unittest"})))
        expect("the same gateExpect on both sides plans and prints it", rc == 0 and json.loads(out)["gateExpect"] == {"format": "unittest"})
        expect("a main branch copy that says one key twice is refused, naming the key",
               refused("dup-main", b'{"confirmed": false, "confirmed": true, "gate": "make check", "mainBranch": "master"}', LAUNCH_CONFIG,
                       "cannot be read", "appears twice"))

        # RF3: the working-tree file, read without a traceback
        good_bytes = json.dumps(LAUNCH_CONFIG).encode("utf-8")
        sentinel = os.path.join(tmp, "contract-sentinel.json")
        with open(sentinel, "wb") as fh:
            fh.write(good_bytes)
        variants = [("a byte order mark", b"\xef\xbb\xbf" + good_bytes, 2), ("an empty file", b"", 2), ("a truncated file", good_bytes[:20], 2),
                    ("an array", b"[]", 1), ("null", b"null", 1), ("bytes that are not UTF-8", b"\xff\xfe{}", 2),
                    ("a nesting of a hundred thousand brackets", b"[" * 100000, 2),
                    ("a key written twice (false, then true)", b'{"confirmed": false, "confirmed": true, "gate": "g", "mainBranch": "master"}', 2)]
        seen_bad = []
        for label, raw, cc_rc in variants:
            dd = project("raw-" + str(len(seen_bad)), LAUNCH_CONFIG, raw)
            rc, out, err = run(dd)
            rc_cc, out_cc, err_cc = run(dd, "--check-config")
            ok = (rc == 1 and out == "" and "Traceback" not in err and len(err.strip().splitlines()) == 1 and "pipeline.json" in err
                  and rc_cc == cc_rc and "Traceback" not in err_cc)
            seen_bad.append((label, ok))
        expect("an unreadable pipeline.json is one refused line, exit 1, and --check-config says exit 2 or 1: " + ", ".join(l for l, _ in seen_bad),
               all(ok for _l, ok in seen_bad))
        expect("a pipeline.json with a key written twice is refused naming the key, not read with the last one winning",
               "appears twice" in run(project("dup-wt", LAUNCH_CONFIG, variants[-1][1]))[2])
        def link_or_not_run(src, dst, name):
            """addendum D.4: a file-symlink case is machine-dependent. True when the link was made; on native Windows without the symlink
            privilege (WinError 1314) the case says NOT RUN and this is False; any other error is raised as before."""
            try:
                os.symlink(src, dst)
                return True
            except OSError as exc:
                if getattr(exc, "winerror", None) == 1314 and sdrlib.posix_only("symlink privilege", name):
                    return False
                raise
        dd = project("link", LAUNCH_CONFIG)
        os.remove(os.path.join(dd, CONFIG))
        if link_or_not_run(sentinel, os.path.join(dd, CONFIG), "a working-tree pipeline.json that is a symbolic link is refused even when it reads the same as the committed copy"):
            rc, out, err = run(dd)
            rc_cc, _o, err_cc = run(dd, "--check-config")
            expect("a working-tree pipeline.json that is a symbolic link is refused even when it reads the same as the committed copy",
                   rc == 1 and out == "" and "symbolic link" in err and rc_cc == 2 and "symbolic link" in err_cc)
        if not sdrlib.posix_only("fifo", "a pipeline.json that is a directory or a named pipe is refused without being opened"):  # memo 1.2: mkfifo
            dd = project("dir", LAUNCH_CONFIG, None)
            os.makedirs(os.path.join(dd, CONFIG))
            rc, out, err = run(dd)
            dd2 = project("fifo", LAUNCH_CONFIG, None)
            os.mkfifo(os.path.join(dd2, CONFIG))
            rc2, out2, err2 = run(dd2)
            expect("a pipeline.json that is a directory or a named pipe is refused without being opened",
                   rc == 1 and rc2 == 1 and "not a regular file" in err and "not a regular file" in err2)
        dd = project("init-link", LAUNCH_CONFIG, None)
        victim = os.path.join(tmp, "contract-victim", "target.json")
        os.makedirs(os.path.dirname(victim))
        if link_or_not_run(victim, os.path.join(dd, CONFIG), "--init does not write through a dangling symbolic link"):
            rc, out, err = run(dd, "--init")
            expect("--init does not write through a dangling symbolic link",
                   rc == 1 and "exists" in err and not os.path.exists(victim))

        dd = os.path.join(tmp, "contract-initp")
        victim_dir = os.path.join(tmp, "contract-initp-victim")
        os.makedirs(dd)
        os.makedirs(victim_dir)
        if link_or_not_run(victim_dir, os.path.join(dd, "docs"), "--init does not write through a symbolic link in the directory above pipeline.json"):
            rc, out, err = run(dd, "--init")
            expect("--init does not write through a symbolic link in the directory above pipeline.json",
                   rc == 1 and "symbolic link" in err and os.listdir(victim_dir) == [])
        name = "--init does not write through a junction in the directory above pipeline.json"
        if not sdrlib.windows_only("junction", name):  # addendum D.4: a directory link gets a junction twin (no privilege needed; Windows only)
            dd = os.path.join(tmp, "contract-initj")
            victim_dir = os.path.join(tmp, "contract-initj-victim")
            os.makedirs(dd)
            os.makedirs(victim_dir)
            sdrlib.junction(os.path.join(dd, "docs"), victim_dir)
            rc, out, err = run(dd, "--init")
            expect(name, rc == 1 and "symbolic link" in err and os.listdir(victim_dir) == [])
        name = "pipeline.json under a folder spelled in another case is exit 2 windows-case naming the folder"  # #41
        if not sdrlib.windows_only("case-sensitive file system", name):
            dd = os.path.join(tmp, "contract-foldercase")
            os.makedirs(os.path.join(dd, "Docs", "process"))
            with open(os.path.join(dd, "Docs", "process", "pipeline.json"), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps(LAUNCH_CONFIG))
            rc, out, err = run(dd, "--check-config")
            expect(name, rc == 2 and out == "" and "windows-case: Docs is not spelled docs; " in err)
        dd = project("master-hint", {k: v for k, v in LAUNCH_CONFIG.items() if k != "mainBranch"})
        rc, out, err = run(dd)
        expect("a repository whose branch is master and whose pipeline.json names no mainBranch is refused, saying what to set",
               rc == 1 and out == "" and 'set "mainBranch": "master"' in err and "rather than guess" in err)

        # the wrappers read each exit and each timeout as the contract says
        project_ok = project("wrap", LAUNCH_CONFIG)
        timed_out = {"sleep": 4, "rc": 0, "out": ["speckit-seed: preflight ok"]}
        for key, word in (("speckit-seed.py preflight", "preflight could not run"),
                          ("speckit-seed.py constitution", "could not be checked"),
                          ("hardware-probe.py check", "could not read its input"),
                          ("gate-facts.py main-owed", "could not decide")):
            for how, spec in (("times out", dict(timed_out, out=[])), ("crashes", {"raise": True}), ("exits 3", {"rc": 3, "out": ["x"]})):
                table({key: spec})
                globals()["SCRIPT_TIMEOUT_S"] = 1
                rc, out, err = run(project_ok)
                globals()["SCRIPT_TIMEOUT_S"] = saved["SCRIPT_TIMEOUT_S"]
                expect("%s that %s refuses the launch (%s)" % (key, how, word), rc == 1 and out == "" and word in err)
        table({"speckit-gate.py check": {"sleep": 4, "rc": 0}})
        globals()["SCRIPT_TIMEOUT_S"] = 1
        rc, out, err = run(project_ok)
        globals()["SCRIPT_TIMEOUT_S"] = saved["SCRIPT_TIMEOUT_S"]
        expect("a gate that times out is undecided, never done and never not-done: the feature is doubtful and the launch refused",
               rc == 1 and out == "" and "the gate could not decide" in err and "timed out" in err)
        table({"speckit-seed.py preflight": {"rc": 1, "out": ["refused: no-skills: none installed", "speckit-seed: preflight refused"]}})
        mdoc = dict(LAUNCH_CONFIG, manager={"delegation": "decide everything", "delegatedOn": "2026-11-17"})
        mproj = project("mgr", mdoc)
        rc, out, err = run(mproj, "--manager")
        expect("manager mode runs the same launch refusals as plan", rc == 1 and out == "" and "refused: no-skills: none installed" in err)
        table()
        rc, out, err = run(mproj, "--manager")
        expect("manager mode with every script answering ok prints its args", rc == 0 and json.loads(out)["delegation"].startswith("decide"))
        mdoc_none = {k: v for k, v in mdoc.items() if k != "model"}
        rc, out, err = run(project("mgr-no-model", mdoc_none), "--manager")
        expect("manager mode refuses a model nobody chose too",
               rc == 1 and out == "" and len(err.strip().splitlines()) == 1 and err.startswith('docs/process/pipeline.json sets no "model": manager mode'))
        rc, out, err = run(project("mgr-all-roles", dict(mdoc_none, models={r: "m-" + r for r in MODEL_ROLES})), "--manager")
        expect("manager mode with a full models and no model is refused",
               rc == 1 and out == "" and err.startswith('docs/process/pipeline.json sets no "model"') and 'take "model" and never "models"' in err)
        rc, out, err = run(project("mgr-model", dict(mdoc, model="sonnet")), "--manager")
        expect("manager mode with a model launches", rc == 0 and json.loads(out)["model"] == "sonnet")
        rc, out, err = run(project("mgr-decompose-session", dict(mdoc, manager=dict(mdoc["manager"], decomposeModel="session"))), "--manager")
        expect("\"session\" in manager.decomposeModel is refused",
               rc == 1 and out == "" and 'manager.decomposeModel: "session" is a value of "model" only: leave decomposeModel null to use "model"' in err)
        rc, out, err = run(mproj, "--check-config")
        expect("--check-config says \"session\" is chosen",
               rc == 0 and 'models: the session\'s model for every role (chosen: "session")' in out and "chooses no model" not in out)
        table({"hardware-probe.py check": {"raise": True}})
        rc, out, err = run(project_ok, "--check-config")
        expect("--check-config names a hardware probe that could not decide as a problem and exits 1",
               rc == 1 and "PROBLEM  hardware: hardware-probe.py check could not decide (exit 2)" in out)
        table()
        expect("noVerdict's defaults are the TARGET 2 per feature and 3 in a row, and a declared one fills only what it leaves out",
               NO_VERDICT_DEFAULT == {"perFeature": 2, "consecutive": 3} and no_verdict_policy({}) is None
               and no_verdict_policy({"noVerdict": {"consecutive": 5}}) == {"perFeature": 2, "consecutive": 5}
               and no_verdict_policy({"noVerdict": {"perFeature": 0}}) == {"perFeature": 0, "consecutive": 3})
    finally:
        for n, v in saved.items():
            globals()[n] = v


# --------------------------------------------------------------------------- selftest

def selftest():
    made = []  # every directory this selftest makes with mkdtemp; none may be left at its end (never a glob of the temporary folder)
    tmp = tempfile.mkdtemp(prefix="plan-pipeline-selftest-")
    made.append(tmp)
    failures = []

    def expect(name, cond):
        if name in {case for _f, case in sdrlib.NOT_RUN}:  # addendum B.1a item 2: a case that said it did not run prints no ok line
            if not cond:
                print("  FAIL %s -- a case that said NOT RUN went on and failed" % name)
                failures.append(name)
            return
        print(("  ok   " if cond else "  FAIL ") + name)
        if not cond:
            failures.append(name)
    # The five seams that run another script are replaced inside this selftest only (no environment variable and no flag of the
    # shipped script selects a fake: that would be a forgery surface for an unattended run). The REAL functions are kept, and the
    # real-wiring cases below run them against the real scripts.
    seams = ("preflight", "constitution_check", "gate_verdict", "hardware_check", "main_owed", "config_not_on_main")
    real = {n: globals()[n] for n in seams}

    def fake_gate(root, name, main_branch):
        path = os.path.join(root, SPECS, name, REPORT)
        if not os.path.isfile(path):
            return "not-done", []
        text = open(path, encoding="utf-8").read()
        if "UNREADABLE" in text:
            return "undecided", ["cannot gate: the report cannot be read"]
        if "PASS" in text:
            return "done", ["speckit-gate: %s done" % name]
        return "not-done", ["refused: verdict-fail: the verdict is FAIL"]
    globals()["preflight"] = lambda root: (True, [])
    globals()["constitution_check"] = lambda root: (0, ["speckit-seed: constitution unchanged"])
    globals()["gate_verdict"] = fake_gate
    globals()["hardware_check"] = lambda root: (0, ["hardware-probe: confirmed and fresh"])
    globals()["main_owed"] = lambda root: (0, ["gate-facts: main-owed proved"])
    globals()["config_not_on_main"] = lambda root, cfg, main: None
    try:
        root = os.path.join(tmp, "proj")
        # a fake Spec Kit install: the seeder and the gate are replaced above, but the tree looks like one
        os.makedirs(os.path.join(root, ".specify", "memory"))
        os.makedirs(os.path.join(root, ".claude", "skills", "speckit-specify"))
        open(os.path.join(root, ".specify", "memory", "constitution.md"), "w", encoding="utf-8", newline="\n").write("x")
        open(os.path.join(root, ".claude", "skills", "speckit-specify", "SKILL.md"), "w", encoding="utf-8", newline="\n").write("x")
        os.makedirs(os.path.join(root, "docs"))
        open(os.path.join(root, "docs", "roadmap.txt"), "w", encoding="utf-8", newline="\n").write("n-done\nn-fail\nn-ask\nn-big\nn-next\n")
        open(os.path.join(root, "docs", "ROADMAP.md"), "w", encoding="utf-8", newline="\n").write("""# R

## Status

x

### n-done

- **objective** — done.
- **size** — Small
- **implicit dimensions present** — none
- **external contract consumed** — none

### n-fail

- **objective** — built, refused.
- **size** — Medium
- **implicit dimensions present** — persistence/state
- **external contract consumed** — none

### n-ask

- **objective** — a question.
- discharge: no code — answered open question

### n-big

- **objective** — big.
- **depends on** — n-fail
- **size** — Large
- **implicit dimensions present** — persistence/state
- **external contract consumed** — none

### n-next

- **objective** — next.
- **depends on** — n-done
- **size** — Small
- **implicit dimensions present** — none
- **external contract consumed** — none
""")
        for n, verdict in (("n-done", "PASS"), ("n-fail", "FAIL")):
            os.makedirs(os.path.join(root, SPECS, n))
            open(os.path.join(root, SPECS, n, REPORT), "w", encoding="utf-8", newline="\n").write("**Verdict**: %s\n" % verdict)
        subprocess.run(["git", "init", "-q", "-b", "master", root], check=True)
        subprocess.run(["git", "-C", root, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q",
                        "--allow-empty", "-m", "init"], check=True)
        cfg = dict(DEFAULT_CONFIG, confirmed=True, gate="make check", lanes=2, mainBranch="master", model="session")
        try:
            plan(root, os.path.join("docs", "ROADMAP.md"), cfg)
            refused = ""
        except RuntimeError as e:
            refused = str(e)
        expect("a feature with a report the gate refuses is doubtful until the owner classifies it",
               "n-fail (has a verification.md the gate refuses (verdict-fail))" in refused and "featureStatus" in refused)
        cfg = dict(cfg, featureStatus={"n-fail": "build"})
        args, info = plan(root, os.path.join("docs", "ROADMAP.md"), cfg)
        names = [f["name"] for f in args["features"]]
        by = {f["name"]: f for f in args["features"]}
        expect("a feature whose gate passes is not pending", "n-done" in info["done"] and "n-done" not in names)
        expect("a feature whose report fails is pending", "n-fail" in names)
        expect("a question-only feature is never built", "n-ask" in info["discharged"] and "n-ask" not in names)
        expect("build order is kept", names == ["n-fail", "n-big", "n-next"])
        expect("tiers are derived by check-roadmap's rule", by["n-big"]["tier"] == "A" and by["n-next"]["tier"] == "C")
        expect("a dependency already done is dropped", by["n-next"]["dependsOn"] == [])
        expect("a pending dependency is kept, and shares its lane", by["n-big"]["dependsOn"] == ["n-fail"]
               and by["n-big"]["lane"] == by["n-fail"]["lane"])
        expect("an independent feature goes to the least-loaded lane", by["n-next"]["lane"] != by["n-fail"]["lane"])
        # 3.36.0, from a real run: a feature left unfinished kept its worktree in lane2, was handed lane1
        # on the next run, and its merger looked for the worktree where it was not
        rel_road = os.path.join("docs", "ROADMAP.md")
        held = os.path.join(root.rstrip("/") + ".lanes", "lane2", "n-big")
        subprocess.run(["git", "-C", root, "worktree", "add", "-q", "-b", "feat/n-big", held], check=True)
        byw = {f["name"]: f for f in plan(root, rel_road, cfg)[0]["features"]}
        expect("a feature that already has a worktree keeps that lane, whatever the balancing says",
               byw["n-big"]["lane"] == 2 and byw["n-fail"]["lane"] == 1)
        expect("and names that worktree, as git reports it",
               os.path.realpath(byw["n-big"].get("worktree", "")) == os.path.realpath(held) and "worktree" not in byw["n-fail"])
        shutil.rmtree(held)
        expect("a worktree whose directory is gone is not trusted",
               "worktree" not in {f["name"]: f for f in plan(root, rel_road, cfg)[0]["features"]}["n-big"])
        subprocess.run(["git", "-C", root, "worktree", "prune"], check=True)
        # lanes shrunk to 1 with a feature still in its lane worktree: git would refuse the branch twice
        subprocess.run(["git", "-C", root, "worktree", "add", "-q", held, "feat/n-big"], check=True)
        try:
            plan(root, rel_road, dict(cfg, lanes=1))
            shrunk = ""
        except RuntimeError as e:
            shrunk = str(e)
        expect("lanes shrunk to 1 refuses while a feature still holds a lane worktree, and says what to do",
               "n-big" in shrunk and "worktree remove" in shrunk)
        subprocess.run(["git", "-C", root, "worktree", "remove", "--force", held], check=True)
        # the root itself on a feature branch is no worktree to keep; with lanes above 1 it must be refused
        subprocess.run(["git", "-C", root, "checkout", "-q", "feat/n-big"], check=True)
        expect("the project root is never reported as a feature's worktree", "feat/n-big" not in feature_worktrees(root))
        onbranch = []
        for lanes_n in (1, 2):
            try:
                plan(root, rel_road, dict(cfg, lanes=lanes_n))
                onbranch.append("")
            except RuntimeError as e:
                onbranch.append(str(e))
        expect("a root on a feature branch is refused with the checkout instruction, for one lane and for many",
               all("feat/n-big" in m and "git checkout master" in m and "stale" in m for m in onbranch))
        subprocess.run(["git", "-C", root, "checkout", "-q", "master"], check=True)
        subprocess.run(["git", "-C", root, "branch", "-q", "-D", "feat/n-big"], check=True)
        expect("the gate comes from the confirmed config", args["gate"] == "make check" and args["specKit"]["report"] == "verification.md")
        _a, info2 = plan(root, os.path.join("docs", "ROADMAP.md"), dict(cfg, featureStatus={"n-fail": "done"}))
        expect("classified done, it is skipped without touching its report", "n-fail" in info2["done"]
               and "n-fail" not in info2["pending"])
        try:
            plan(root, os.path.join("docs", "ROADMAP.md"), dict(cfg, featureStatus={"n-fail": "maybe"}))
            ok_word = False
        except RuntimeError as e:
            ok_word = "featureStatus" in str(e)
        expect("featureStatus takes only done or build", ok_word)
        expect("no barrier and no model unless the config sets them",
               args["barrierGate"] is None and args["barrierEvery"] == 0 and args["model"] is None)
        args2, _ = plan(root, os.path.join("docs", "ROADMAP.md"),
                        dict(cfg, barrierGate="make all", barrierEvery=3, model="sonnet"))
        expect("the gate runs first unless the config says otherwise", args["gateOrder"] == "gate-first")
        args3, _ = plan(root, os.path.join("docs", "ROADMAP.md"), dict(cfg, gateOrder="verify-first"))
        expect("gateOrder verify-first reaches the args", args3["gateOrder"] == "verify-first")
        expect("the merge reruns the gate unless the config says otherwise", args["mergeGate"] == "rerun")
        mg, _ = plan(root, os.path.join("docs", "ROADMAP.md"), dict(cfg, mergeGate="receipt", barrierGate="make all", barrierEvery=2))
        expect("mergeGate receipt reaches the args when a barrier exists", mg["mergeGate"] == "receipt")
        for label, bad in (("receipt without a barrierGate", dict(mergeGate="receipt")), ("an unknown mergeGate", dict(mergeGate="trust"))):
            try:
                plan(root, os.path.join("docs", "ROADMAP.md"), dict(cfg, **bad))
                refused = False
            except RuntimeError as e:
                refused = "mergeGate" in str(e)
            expect("%s is refused" % label, refused)
        try:
            plan(root, os.path.join("docs", "ROADMAP.md"), dict(cfg, gateOrder="gate-last"))
            ok_order = False
        except RuntimeError as e:
            ok_order = "gateOrder" in str(e)
        expect("gateOrder takes only gate-first or verify-first", ok_order)
        expect("no per-role models unless the config sets them", "models" not in args)
        m1, _ = plan(root, os.path.join("docs", "ROADMAP.md"), dict(cfg, models={"build": "sonnet", "verify": "opus"}))
        expect("models reach the args", m1["models"] == {"build": "sonnet", "verify": "opus"})
        for label, bad in (("a role that does not exist", {"builder": "sonnet"}), ("an empty model name", {"build": ""}),
                           ("a list instead of an object", ["sonnet"])):
            try:
                plan(root, os.path.join("docs", "ROADMAP.md"), dict(cfg, models=bad))
                refused = False
            except RuntimeError as e:
                refused = "models" in str(e)
            expect("models: %s is refused" % label, refused)
        def refused_with(label, over, word):
            try:
                plan(root, os.path.join("docs", "ROADMAP.md"), dict(cfg, **over))
                said = ""
            except RuntimeError as e:
                said = str(e)
            expect("%s is refused, naming %s" % (label, word), word in said)
            return said
        for label, over, word in (
                ("a verifier that is 0", {"verifier": 0}, "verifier"), ("a verifier that is false", {"verifier": False}, "verifier"),
                ("a sensor that is 0", {"verifier": {"sensor": 0}}, "verifier.sensor"), ("a survivor that is an empty string", {"verifier": {"survivor": ""}}, "verifier.survivor"),
                ("a rounds that is false", {"verifier": {"rounds": False}}, "verifier.rounds"), ("a typo inside verifier", {"verifier": {"sensr": {"A": 3}}}, "sensr"),
                ("a selfMutate that is a list", {"selfMutate": []}, "selfMutate"), ("a selfMutate that is true", {"selfMutate": True}, "selfMutate"),
                ("a selfMutate cap that is true", {"selfMutate": {"A": True}}, "selfMutate.A"), ("a selfMutate cap of 2.0", {"selfMutate": {"B": 2.0}}, "selfMutate.B"),
                ("a selfMutate cap below zero", {"selfMutate": {"C": -1}}, "selfMutate.C"), ("a selfMutate tier that does not exist", {"selfMutate": {"D": 3}}, "selfMutate has no tier D"),
                ("a sensor cap that is true", {"verifier": {"sensor": {"A": True}}}, "verifier.sensor.A"), ("a sensor cap of 3.0", {"verifier": {"sensor": {"A": 3.0}}}, "verifier.sensor.A"),
                ("models as a list", {"models": []}, "models"), ("a model name that is only spaces", {"models": {"build": "  "}}, "models.build"),
                ("barrierEvery that is a word", {"barrierEvery": "x"}, "barrierEvery"), ("lanes that is 0", {"lanes": 0}, "lanes"),
                ("receipt with a barrierGate that is only spaces", {"mergeGate": "receipt", "barrierGate": "  ", "barrierEvery": 1}, "barrierGate"),
                ("receipt with a barrier that runs once at the end", {"mergeGate": "receipt", "barrierGate": "make all", "barrierEvery": 0}, "barrierEvery"),
                ("a manager.effort with a role it does not have", {"manager": {"effort": {"deciding": "high"}}}, "deciding"),
                ("a manager.sectionsPerRun of -3", {"manager": {"sectionsPerRun": -3}}, "sectionsPerRun"),
                ("a manager.stopAt that is a bare string", {"manager": {"stopAt": "live"}}, "stopAt")):
            refused_with(label, over, word)
        for label, over, word in (
                ("a key nothing reads", {"postMerg": "bash x"}, "postMerg"), ("a key that was a local patch", {"passes": 2}, "passes"),
                ("a postMerge that is only spaces", {"postMerge": "  "}, "postMerge"), ("a postMerge that is a list", {"postMerge": ["a"]}, "postMerge"),
                ("an effort for a role that does not exist", {"effort": {"implementer": "high"}}, "implementer"),
                ("an effort.retry level that does not exist", {"effort": {"implement": "medium", "retry": "ultra"}}, "effort.retry takes"),
                ("an effort.triage by tier", {"effort": {"implement": "medium", "triage": {"A": "medium", "B": "medium", "C": "medium"}}}, "effort.triage takes one level"),
                ("a manager.effort level that does not exist", {"manager": {"effort": {"decompose": "hihg"}}}, "manager.effort.decompose takes"),
                ("a manager.effort level that is null", {"manager": {"effort": {"plan": None}}}, "manager.effort.plan takes"),
                ("an effort.retry by a tier that does not exist", {"effort": {"implement": "medium", "retry": {"Z": "high"}}}, "effort.retry names a tier"),
                ("an effort level that does not exist", {"effort": {"prove": "ultra"}}, "effort.prove"),
                ("an effort by a tier that does not exist", {"effort": {"verify": {"A": "high", "Z": "low"}}}, "effort.verify"),
                ("maxAttempts as a bare number", {"maxAttempts": 5}, "maxAttempts"), ("maxAttempts with a tier D", {"maxAttempts": {"D": 3}}, "maxAttempts"),
                ("a gate that is not a string", {"gate": ["make"]}, "gate")):
            refused_with(label, over, word)
        pm, _ = plan(root, os.path.join("docs", "ROADMAP.md"), dict(cfg, postMerge="  bash docs/process/migrate.sh  "))
        expect("a postMerge reaches the args, trimmed", pm["postMerge"] == "bash docs/process/migrate.sh")
        expect("no postMerge, no key in the args", "postMerge" not in plan(root, os.path.join("docs", "ROADMAP.md"), cfg)[0])
        expect("the maxAttempts and effort a project really uses are accepted",
               not config_problems(dict(cfg, maxAttempts={"A": 6, "B": 6, "C": 5}, effort={"implement": {"A": "xhigh", "B": "high", "C": "medium"}, "prove": "medium", "record": "low"})))
        many = refused_with("three mistakes together", {"gateOrder": "x", "models": {"zzz": "m"}, "verifier": {"rounds": "partial"}}, "gateOrder")
        expect("every problem is reported in one go, not one per run", "models has no role zzz" in many and "verifier.rounds" in many)
        trimmed, _ = plan(root, os.path.join("docs", "ROADMAP.md"), dict(cfg, models={"build": " sonnet "}))
        expect("a model name is trimmed", trimmed["models"] == {"build": "sonnet"})
        expect("a barrierGate of spaces is no barrierGate", plan(root, os.path.join("docs", "ROADMAP.md"), dict(cfg, barrierGate="  "))[0]["barrierGate"] is None)
        expect("an empty verifier object and an empty models object are no policy",
               plan(root, os.path.join("docs", "ROADMAP.md"), dict(cfg, verifier={}, models={}))[0].get("verifier") is None)
        roles_all = {r: "m-" + r for r in ("build", "prove", "verify", "review", "merge", "record", "triage", "barrier")}
        expect("every role the pipeline can name is accepted", plan(root, os.path.join("docs", "ROADMAP.md"), dict(cfg, models=roles_all))[0]["models"] == roles_all)
        expect("no builder breaks its own code unless the config says so", args["selfMutate"] is None)
        expect("a selfMutate that is empty, or all zeros, is no policy",
               plan(root, os.path.join("docs", "ROADMAP.md"), dict(cfg, selfMutate={}))[0]["selfMutate"] is None and
               plan(root, os.path.join("docs", "ROADMAP.md"), dict(cfg, selfMutate={"A": 0, "B": 0}))[0]["selfMutate"] is None)
        expect("a selfMutate cap per tier reaches the args, and a tier at 0 is left out",
               plan(root, os.path.join("docs", "ROADMAP.md"), dict(cfg, selfMutate={"A": 5, "B": 3, "C": 0}))[0]["selfMutate"] == {"A": 5, "B": 3})
        expect("a sensor naming only one tier is accepted", plan(root, os.path.join("docs", "ROADMAP.md"), dict(cfg, verifier={"sensor": {"A": 3}}))[0]["verifier"]["sensor"] == {"A": 3})
        expect("a survivor that is only minor plans, and reaches the args (the one gate honours it)",
               plan(root, os.path.join("docs", "ROADMAP.md"), dict(cfg, verifier={"survivor": "minor"}))[0]["verifier"] == {"survivor": "minor"})
        try:
            manager_args(root, dict(cfg, manager={"delegation": "decide"}, gateOrder="gate-last", models={"bogus": "m"}))
            said_m = ""
        except RuntimeError as e:
            said_m = str(e)
        expect("manager mode checks the same keys before it spends anything", "gateOrder" in said_m and "models has no role bogus" in said_m)
        expect("no mutant cap and no survivor severity unless the config sets them",
               not (args["verifier"] or {}).get("sensor") and not (args["verifier"] or {}).get("survivor"))
        v1, _ = plan(root, os.path.join("docs", "ROADMAP.md"), dict(cfg, verifier={"sensor": {"A": 5, "B": 3, "C": 1}, "survivor": "major"}))
        expect("a verifier policy reaches the args", v1["verifier"] == {"sensor": {"A": 5, "B": 3, "C": 1}, "survivor": "major"})
        expect("verifier.survivor minor is no longer refused by name anywhere",
               not any("survivor" in p for p in config_problems(dict(cfg, verifier={"survivor": "minor"}))))
        for label, bad in (("a round mode that does not exist", {"rounds": "partial"}), ("a mutant cap of zero", {"sensor": {"A": 0}}), ("an unknown tier", {"sensor": {"D": 3}}),
                           ("an unknown severity", {"survivor": "fatal"}), ("a cap that is not a number", {"sensor": {"A": "5"}})):
            try:
                plan(root, os.path.join("docs", "ROADMAP.md"), dict(cfg, verifier=bad))
                refused = False
            except RuntimeError as e:
                refused = "verifier" in str(e)
            expect("%s is refused" % label, refused)
        expect("the barrier and the model reach the args",
               args2["barrierGate"] == "make all" and args2["barrierEvery"] == 3 and args2["model"] == "sonnet")
        import io
        import contextlib
        os.makedirs(os.path.dirname(os.path.join(root, CONFIG)), exist_ok=True)
        json.dump(dict(cfg, mainBranch="master"), open(os.path.join(root, CONFIG), "w", encoding="utf-8", newline="\n"))  # this repository's branch is master
        out_cc = io.StringIO()
        with contextlib.redirect_stdout(out_cc), contextlib.redirect_stderr(io.StringIO()):
            rc_cc = main(["--root", root, "--check-config"])
        expect("--check-config on a valid file says so and plans nothing", rc_cc == 0 and "0 problem(s)" in out_cc.getvalue())
        json.dump(dict(cfg, mainBranch="main"), open(os.path.join(root, CONFIG), "w", encoding="utf-8", newline="\n"))
        out_mb = io.StringIO()
        with contextlib.redirect_stdout(out_mb), contextlib.redirect_stderr(io.StringIO()):
            rc_mb = main(["--root", root, "--check-config"])
        expect("--check-config names a mainBranch this repository does not have (the planner refuses it too)",
               rc_mb == 1 and "PROBLEM  mainBranch 'main' is not a branch" in out_mb.getvalue())
        json.dump(dict(cfg, passes=1, manager={"delegation": "x", "passes": 2}, postMerg="y", gateOrder="x"), open(os.path.join(root, CONFIG), "w", encoding="utf-8", newline="\n"))
        out_cc = io.StringIO()
        with contextlib.redirect_stdout(out_cc), contextlib.redirect_stderr(io.StringIO()):
            rc_cc = main(["--root", root, "--check-config"])
        said = out_cc.getvalue()
        gaps = config_problems(dict(DEFAULT_CONFIG, confirmed=0, push="no", gate=" ", model="", waitChunk="fast",
                                    featureStatus={"x-a": "skip"}))
        expect("the review's file: a non-boolean confirmed and push, an empty gate and model, a waitChunk that is not a "
               "number and a featureStatus that is not done or build are each a problem",
               all(any(p.startswith(k) for p in gaps) for k in ("confirmed", "push", "gate is empty", "model is empty", "waitChunk", "featureStatus")))
        expect("--init's own defaults (an empty delegation, an empty gate to fill in) leave only the gate to give",
               [p for p in config_problems(DEFAULT_CONFIG) if not p.startswith("gate is empty")] == [])
        expect("--check-config lists every problem of a bad file at once",
               rc_cc == 1 and "passes" in said and "postMerg" in said and "gateOrder" in said and said.count("PROBLEM") >= 2)
        json.dump(dict(cfg, mainBranch="master", postMerge="bash docs/process/migrate.sh", setup="npm ci && make"), open(os.path.join(root, CONFIG), "w", encoding="utf-8", newline="\n"))
        out_cc = io.StringIO()
        with contextlib.redirect_stdout(out_cc), contextlib.redirect_stderr(io.StringIO()):
            rc_cc = main(["--root", root, "--check-config"])
        expect("--check-config warns about a script the project does not have, and still exits 0",
               rc_cc == 0 and "WARNING  postMerge runs docs/process/migrate.sh" in out_cc.getvalue() and "WARNING  setup" not in out_cc.getvalue())
        os.remove(os.path.join(root, CONFIG))
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc_cc = main(["--root", root, "--check-config"])
        expect("--check-config without a file is exit 2, not a pass", rc_cc == 2)
        rc = main(["--root", root])
        expect("without a confirmed pipeline.json nothing is printed", rc == 1)
        rc = main(["--root", root, "--init"])
        written = json.load(open(os.path.join(root, CONFIG), encoding="utf-8"))
        inited = json.loads(json.dumps(written))  # as --init left it: read again by the effort cases below
        expect("--init writes an unconfirmed config", rc == 0 and written["confirmed"] is False)
        expect("--init detects the real main branch", written["mainBranch"] == "master")
        expect("--init leaves the barrier and the model for the user to set",
               written["barrierGate"] is None and written["model"] is None)
        written.update(confirmed=True, gate="make check", mainBranch="main", featureStatus={"n-fail": "build"}, model="session")
        json.dump(written, open(os.path.join(root, CONFIG), "w", encoding="utf-8", newline="\n"))
        import io
        import contextlib
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc = main(["--root", root])
        expect("a mainBranch that is not a branch is refused", rc == 1)
        written["mainBranch"] = "master"
        json.dump(written, open(os.path.join(root, CONFIG), "w", encoding="utf-8", newline="\n"))
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            rc = main(["--root", root])
        expect("the summary line names the absolute scriptPath",
               rc == 0 and os.path.join(SKILL_DIR, "scripts", "roadmap-pipeline.js") in err.getvalue())

        # manager mode: sections come from the index, in the order its ## Ordering list gives
        open(os.path.join(root, "docs", "ROADMAP-INDEX.md"), "w", encoding="utf-8", newline="\n").write("""# I

## Roadmaps

| Section | Roadmap file | Build-order file | Slug / prefix | Depends on |
|---|---|---|---|---|
| Later work | `docs/ROADMAP-late.md` | `docs/roadmap-late.txt` | `late` | `core` |
| Core | `docs/ROADMAP-core.md` | `docs/roadmap-core.txt` | `core` | — |

## Ordering

1. `core` — first.
2. `late` — needs core.
""")
        os.rename(os.path.join(root, "docs", "ROADMAP.md"), os.path.join(root, "docs", "ROADMAP-core.md"))
        os.rename(os.path.join(root, "docs", "roadmap.txt"), os.path.join(root, "docs", "roadmap-core.txt"))
        secs = section_states(root)
        expect("sections come in ## Ordering's order, not the table's", [x["slug"] for x in secs] == ["core", "late"])
        expect("a section's dependencies are read from the table", secs[1]["dependsOn"] == ["core"])
        expect("a section with a roadmap and a build order is decomposed, and lists what is left",
               secs[0]["decomposed"] and "n-fail" in secs[0]["pending"] and "n-done" not in secs[0]["pending"])
        expect("a section with neither is not decomposed", not secs[1]["decomposed"] and secs[1]["pending"] == [])
        expect("without the owner's word a refused report makes the section doubtful",
               "n-fail" in section_states(root)[0]["doubtful"])
        # n-next is done and depends on n-done; make it depend on n-big (pending) instead
        core = os.path.join(root, "docs", "ROADMAP-core.md")
        body = open(core, encoding="utf-8").read()
        open(core, "w", encoding="utf-8", newline="\n").write(body.replace("- **depends on** — n-done", "- **depends on** — n-big"))
        os.makedirs(os.path.join(root, SPECS, "n-next"))
        open(os.path.join(root, SPECS, "n-next", REPORT), "w", encoding="utf-8", newline="\n").write("**Verdict**: PASS\n")
        d2 = section_states(root, {"featureStatus": {"n-fail": "build"}})[0]["doubtful"]
        expect("a pending feature a finished one depends on is doubtful (a question gate with no discharge line)",
               d2.get("n-big", "").startswith("finished feature n-next depends on it"))
        open(core, "w", encoding="utf-8", newline="\n").write(body)
        shutil.rmtree(os.path.join(root, SPECS, "n-next"))
        written = json.load(open(os.path.join(root, CONFIG), encoding="utf-8"))
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc = main(["--root", root, "--manager"])
        expect("manager mode refuses without the owner's written delegation", rc == 1)
        written["manager"] = dict(written.get("manager") or {}, delegation="decide everything; I review later",
                                  delegatedOn="2026-09-29", stopAt=["late"])
        json.dump(written, open(os.path.join(root, CONFIG), "w", encoding="utf-8", newline="\n"))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = main(["--root", root, "--manager"])
        margs = json.loads(out.getvalue()) if rc == 0 else {}
        expect("with a delegation it prints the manager's args, delegation and stops included",
               rc == 0 and margs.get("delegation", "").startswith("decide everything") and margs.get("stopAt") == ["late"]
               and margs["pipelineScript"].endswith("roadmap-pipeline.js") and len(margs["sections"]) == 2)
        expect("its summary line names the manager's absolute scriptPath",
               os.path.join(SKILL_DIR, "scripts", "manager-pipeline.js") in err.getvalue())
        expect("autonomy is decide unless the owner raises it", margs.get("autonomy") == "decide")
        written["manager"]["autonomy"] = "unblock"
        json.dump(written, open(os.path.join(root, CONFIG), "w", encoding="utf-8", newline="\n"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            main(["--root", root, "--manager"])
        expect("the owner's unblock reaches the manager", json.loads(out.getvalue()).get("autonomy") == "unblock")
        written["manager"]["autonomy"] = "everything"
        json.dump(written, open(os.path.join(root, CONFIG), "w", encoding="utf-8", newline="\n"))
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc = main(["--root", root, "--manager"])
        expect("an autonomy level that does not exist is refused", rc == 1)
        written["manager"]["autonomy"] = "decide"
        json.dump(written, open(os.path.join(root, CONFIG), "w", encoding="utf-8", newline="\n"))
        for typo in (["lat"], ["Late"], ["docs/ROADMAP-late.md"], ["core", " late"]):
            written["manager"]["stopAt"] = typo
            json.dump(written, open(os.path.join(root, CONFIG), "w", encoding="utf-8", newline="\n"))
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                rc = main(["--root", root, "--manager"])
            expect("a stopAt naming no section (%s) is refused, naming it and the real slugs" % typo[-1],
                   rc == 1 and typo[-1] in err.getvalue() and "core" in err.getvalue() and "late" in err.getvalue())
        written["manager"]["stopAt"] = []
        json.dump(written, open(os.path.join(root, CONFIG), "w", encoding="utf-8", newline="\n"))
        os.remove(os.path.join(root, "docs", "ROADMAP-INDEX.md"))
        os.rename(os.path.join(root, "docs", "ROADMAP-core.md"), os.path.join(root, "docs", "ROADMAP.md"))
        os.rename(os.path.join(root, "docs", "roadmap-core.txt"), os.path.join(root, "docs", "roadmap.txt"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            rc = main(["--root", root, "--manager"])
        one = json.loads(out.getvalue()) if rc == 0 else {}
        expect("a single-section project is one section, its roadmap the Status file",
               rc == 0 and [x["roadmap"] for x in one.get("sections", [])] == ["docs/ROADMAP.md"]
               and one.get("statusPath") == os.path.join("docs", "ROADMAP.md"))

        # 3.36.0: a barrier a run never finished is owed by the next one. The proof is the commit of the
        # last green barrier, kept outside the tree; code that landed after it has never been proved.
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")

        def land(path, body="x\n"):
            os.makedirs(os.path.dirname(os.path.join(root, path)), exist_ok=True)
            open(os.path.join(root, path), "w", encoding="utf-8", newline="\n").write(body)
            subprocess.run(["git", "-C", root, "add", path], check=True, env=env)
            subprocess.run(["git", "-C", root, "commit", "-qm", "add " + path], check=True, env=env)
            return git(root, "rev-parse", "master")
        gated = dict(cfg, barrierGate="make all", mainBranch="master")
        expect("with no barrier ever recorded nothing is owed (unknown, not unproven)", barrier_pending(root, gated) is None)
        h0 = git(root, "rev-parse", "master")
        record_barrier(root, "master", h0)
        expect("with the head proved nothing is owed", barrier_pending(root, gated) is None)
        sha = record_barrier(root, "master", h0)  # again, on the same commit: a rerun is idempotent
        with open(barrier_state_path(root), encoding="utf-8") as fh:
            kept = json.load(fh)
        expect("record_barrier writes the record and returns the sha", sha == h0 and kept == {"main": "master", "sha": h0})  # addendum D.1 (d): every OS
        h1 = land("src/a.py")
        expect("code merged after the last green barrier is owed a barrier, from that commit",
               barrier_pending(root, gated) == {"base": h0, "head": h1})
        expect("a project with no barrierGate is never owed one", barrier_pending(root, dict(gated, barrierGate=None)) is None)
        record_barrier(root, "master", h1)
        land("docs/notes.md")
        land("specs/x/plan.md")
        land(".specify/memory/constitution.md")
        expect("commits that only touch docs, specs and .specify owe nothing", barrier_pending(root, gated) is None)
        # #38: owed is what the code hash counts, so a script, hook or skill file under docs/, specs/, .specify/ or .claude/ is code.
        for name, path in (("a script under docs/ merged after the last green barrier is owed a barrier", "docs/process/post-merge.sh"),
                           ("a hook under .claude/ merged after the last green barrier is owed a barrier", ".claude/hooks/pre-tool.sh"),
                           ("a script under .specify/scripts/ merged after the last green barrier is owed a barrier",
                            ".specify/scripts/bash/check.sh"),
                           ("a script inside a feature's specs/ folder merged after the last green barrier is owed a barrier", "specs/x/run.sh"),
                           ("a skill file under .claude/skills/ merged after the last green barrier is owed a barrier (an upgraded installed skill)",
                            ".claude/skills/x/SKILL.md")):
            before = git(root, "rev-parse", "master")
            record_barrier(root, "master", before)
            landed = land(path)
            expect(name, barrier_pending(root, gated) == {"base": before, "head": landed})
        before = git(root, "rev-parse", "master")
        landed = land("docs/after.md")  # an artifact only: with a record for master nothing would be owed
        json.dump({"main": "trunk", "sha": before}, open(barrier_state_path(root), "w", encoding="utf-8", newline="\n"))
        expect("a barrier record made for another branch than mainBranch cannot prove the main branch, so a barrier is owed",
               barrier_pending(root, gated) == {"base": before, "head": landed})
        record_barrier(root, "master", h1)
        h3 = land("src/b.py")
        real_b_paths = sdrlib.b_paths

        def failing_b_paths(*_a, **_k):
            raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "git diff failed")
        sdrlib.b_paths = failing_b_paths
        try:
            barrier_pending(root, gated)
            failed = ""
        except RuntimeError as e:
            failed = str(e)
        finally:
            sdrlib.b_paths = real_b_paths
        expect("a git failure while listing the code since the barrier is refused, never read as nothing owed",
               "cannot tell whether code reached" in failed)
        try:
            unread = barrier_pending(root, dict(gated, mainBranch="no-such-branch"))
            unread = "returned %r" % (unread,)
        except RuntimeError as e:
            unread = str(e)
        expect("a main branch git cannot read is refused, never read as nothing owed", "cannot read the head of no-such-branch" in unread)
        orphan = subprocess.run(["git", "-C", root, "commit-tree", "-m", "orphan", git(root, "rev-parse", "master^{tree}")],
                                capture_output=True, text=True, env=env, check=True, encoding="utf-8").stdout.strip()
        try:
            record_barrier(root, "master", orphan)
            refused = ""
        except RuntimeError as e:
            refused = str(e)
        expect("a commit that is not on the main branch cannot be recorded as proved", "not on master" in refused)
        expect("and the refused record left the old one standing", barrier_pending(root, gated) == {"base": h1, "head": h3})
        state = barrier_state_path(root)
        json.dump({"main": "master", "sha": orphan}, open(state, "w", encoding="utf-8", newline="\n"))
        try:
            barrier_pending(root, gated)
            unreachable = ""
        except RuntimeError as e:
            unreachable = str(e)
        expect("a recorded commit the main branch no longer contains is refused, naming the file to delete",
               "not an ancestor" in unreachable and os.path.basename(state) in unreachable)
        json.dump({"main": "master", "sha": h1}, open(state, "w", encoding="utf-8", newline="\n"))
        written = json.load(open(os.path.join(root, CONFIG), encoding="utf-8"))
        written.update(barrierGate="make all", mainBranch="master",
                       featureStatus={"n-fail": "done", "n-big": "done", "n-next": "done"})
        json.dump(written, open(os.path.join(root, CONFIG), "w", encoding="utf-8", newline="\n"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            rc = main(["--root", root])
        owed = json.loads(out.getvalue()) if rc == 0 else {}
        expect("with nothing to build but a barrier owed, the args still print so the pipeline can run it",
               rc == 0 and owed.get("features") == [] and owed.get("barrierPending") == {"base": h1, "head": h3})
        mw = dict(written, manager={"delegation": "decide", "delegatedOn": "2026-10-06"})
        expect("manager mode is told too, so it does not call the section already done",
               manager_args(root, mw).get("barrierPending") == {"base": h1, "head": h3})
        for label, extra, word in (("passes", {"passes": 2}, "maxAttempts"), ("a misspelt key", {"sectionPerRun": 3}, "sectionPerRun")):
            try:
                manager_args(root, dict(written, manager=dict(mw["manager"], **extra)))
                said = ""
            except RuntimeError as e:
                said = str(e)
            expect("a manager key that means nothing is refused by name, not ignored (%s)" % label, word in said and "manager has no key" in said)
        record_barrier(root, "master", h3)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc = main(["--root", root])
        expect("once the barrier is green and recorded, nothing to build is a refusal again", rc == 1)
        # Every role runs at medium (record at low), a refused builder's next attempt included; an effort of the project's own is not merged.
        by_tier = {t: "medium" for t in TIERS}
        defaults = {"implement": by_tier, "prove": "medium", "verify": by_tier, "review": "medium", "merge": "medium", "record": "low",
                    "triage": "medium"}
        road0 = os.path.join("docs", "ROADMAP.md")
        plans = [plan(root, road0, dict({k: v for k, v in cfg.items() if k != "effort"}, featureStatus={"n-fail": "build"}, **over))[0]["effort"]
                 for over in ({}, {"effort": None}, {"effort": {}}, {"effort": {"implement": "xhigh", "verify": "high"}},
                              {"effort": dict(defaults)}, {"effort": dict(defaults, retry="high")})]
        expect("an absent, null or empty effort plans every role at medium, record at low, and no retry",
               plans[:3] == [defaults] * 3)
        rank = EFFORT_LEVELS.index("medium")
        flat = lambda e: [x for v in e.values() for x in (v.values() if isinstance(v, dict) else [v])]
        expect("no default and nothing --init writes names a level above medium, at any role, tier or retry, manager.effort included",
               all("retry" not in c["effort"] and set(c["effort"]) == set(EFFORT_ROLES) - {"retry"} and set(c["manager"]["effort"]) == set(MANAGER_EFFORT_KEYS)
                   and all(x in EFFORT_LEVELS and EFFORT_LEVELS.index(x) <= rank for x in flat(c["effort"]) + flat(c["manager"]["effort"]))
                   for c in (DEFAULT_CONFIG, inited)))
        expect("an effort that names some roles is passed as it is: no retry named, none in the args", plans[3] == {"implement": "xhigh", "verify": "high"})
        expect("an effort that names every role, triage included, and no retry is passed with no retry",
               "retry" not in plans[4] and plans[4] == defaults)
        expect("an effort that names a retry is passed with it", plans[5] == dict(defaults, retry="high"))
        expect("manager mode decomposes at medium unless manager.effort says otherwise",
               manager_args(root, mw)["effort"] == {"decompose": "medium", "plan": "low", "final": "medium"}
               and manager_args(root, dict(written, manager=dict(mw["manager"], effort={"decompose": "xhigh"})))["effort"]["decompose"] == "xhigh")
        expect("an effort.retry beside effort.implement is accepted, one level or by tier",
               not config_problems(dict(cfg, effort={"implement": "medium", "retry": "high"}))
               and not config_problems(dict(cfg, effort={"implement": dict(by_tier), "retry": {"A": "xhigh"}})))
        cfgp = os.path.join(root, CONFIG)

        def check_with(over):
            with open(cfgp, "w", encoding="utf-8", newline="\n") as fh:
                json.dump(dict(written, **over), fh)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = check_config(root, cfgp)
            return code, buf.getvalue()
        code, out = check_with({"manager": dict(mw["manager"]), "effort": {"implement": {"A": "xhigh", "B": "medium", "C": "low"}, "verify": "medium", "review": "high"}})
        expect("a manager project is not warned about a level its effort names, whatever it is", code == 0 and "WARNING  effort" not in out)
        partial = {"implement": "medium", "verify": {"A": "medium"}, "review": {"A": "medium"}}
        code, out = check_with({"manager": dict(mw["manager"]), "effort": partial})
        expect("a role or tier the effort leaves out is told (it runs at the session's effort), and a review left out at tier B or C is not (the reviewer runs at A only)",
               code == 0 and "effort.verify is not set for B" in out and "effort.verify is not set for C" in out and "effort.review" not in out
               and "effort.implement" not in out and "xhigh" not in out)
        old = {"implement": {t: "xhigh" for t in TIERS}, "prove": "medium", "verify": {t: "xhigh" for t in TIERS}, "review": "xhigh", "merge": "medium", "record": "low"}
        off = dict(mw["manager"], delegation="")  # no manager mode: these lines are for any project
        code, out = check_with({"manager": dict(off, effort={"decompose": "xhigh", "plan": "low", "final": "medium"}), "effort": old})
        expect("the levels --init wrote up to 5.1.0 are told once each, effort's and manager.effort.decompose's, and nothing is refused",
               code == 0 and out.count("WARNING  effort") == 1 and out.count("WARNING  manager.effort.decompose") == 1 and "--init wrote up to 5.1.0" in out
               and "delete the effort key" in out)
        expect("the advice on that old block says that every default is medium and tells nobody to add a retry",
               "medium at every role (record low)" in out and "add \"triage\": \"medium\"" in out and "\"retry\"" not in out and "off by default" in out)
        said = [check_with({"manager": dict(off, effort={"decompose": "high"}), "effort": e})[1]
                for e in (dict(old, verify={"A": "xhigh", "B": "xhigh", "C": "high"}), dict(old, review="max"), dict(old, implement="high"), DEFAULT_CONFIG["effort"])]
        said.append(check_with({"effort": DEFAULT_CONFIG["effort"], "manager": DEFAULT_CONFIG["manager"]})[1])
        expect("one level that differs from that old block, and today's defaults, are not told", not any("WARNING  effort" in o or "WARNING  manager.effort" in o for o in said))
        code, out = check_with({"manager": off, "effort": {"implement": {"A": "high", "B": "medium"}, "retry": "high"}})
        code2, out2 = check_with({"manager": off, "effort": {"implement": "medium", "retry": {"A": "low", "B": "max"}}})
        expect("each tier where effort.retry cannot raise the builder is told with its reason, and nothing is refused",
               code == code2 == 0 and out.count("WARNING  effort.retry") == 2 and "tier A: it is not above effort.implement (high)" in out
               and "tier C: effort.implement names no level" in out and out2.count("WARNING  effort.retry") == 2
               and "tier A: it is not above effort.implement (medium)" in out2 and "tier C: effort.retry names no level" in out2)
        unblock = dict(mw["manager"], autonomy="unblock")
        named = {"implement": "medium", "verify": "medium", "review": "medium"}
        told = [check_with({"manager": m, "effort": e}) for m, e in ((unblock, named), (unblock, dict(named, triage="medium")), (unblock, {}), (mw["manager"], named), (dict(unblock, delegation=""), named))]
        expect("at level unblock an effort that names no triage is told once: triage and its checker run at high", told[0][0] == 0
               and told[0][1].count("WARNING  effort") == 1 and "WARNING  effort.triage is not set: at level unblock triage and its checker run at high" in told[0][1])
        expect("an effort that names triage, an empty one, level decide and a project with no delegation are not told about triage",
               all(c == 0 and "WARNING  effort" not in o for c, o in told[1:]))
        code, out = check_with({"manager": dict(mw["manager"]), "effort": {}})
        expect("an empty effort plans with the defaults and is not warned about", code == 0 and "WARNING  effort" not in out)
        code, out = check_with({"manager": dict(mw["manager"], delegation=""), "effort": partial})
        expect("a project that does not use manager mode is not warned", code == 0 and "WARNING  effort" not in out)

        # ---- the cases of the Spec Kit swap (P-6d); each has a planted defect in the lane's table ----
        road = os.path.join("docs", "ROADMAP.md")
        cfgm = dict(cfg, lanes=1, featureStatus={"n-fail": "build"})

        def refusal(over=None, config=None):
            try:
                plan(root, road, dict(config or cfgm, **(over or {})))
                return ""
            except RuntimeError as e:
                return str(e)
        pf_bad = ["refused: no-skills: no speckit-* skill is installed under .claude/skills"]
        globals()["preflight"] = lambda r: (False, pf_bad)
        said = refusal()
        globals()["preflight"] = lambda r: (True, [])
        expect("a preflight refusal reaches the caller with its own text", pf_bad[0] in said and "preflight" in said)

        said_c = {}
        for rc_c in (1, 2, 0):
            globals()["constitution_check"] = lambda r, rc_c=rc_c: (rc_c, ["speckit-seed: constitution check says %d" % rc_c])
            said_c[rc_c] = refusal()
        globals()["constitution_check"] = lambda r: (0, ["speckit-seed: constitution unchanged"])
        expect("constitution --check exit 1 refuses, exit 2 refuses, exit 0 plans",
               "out of date" in said_c[1] and "speckit-seed.py constitution" in said_c[1]
               and "could not be checked" in said_c[2] and "out of date" not in said_c[2] and said_c[0] == "")

        os.makedirs(os.path.join(root, SPECS, "n-next"))
        open(os.path.join(root, SPECS, "n-next", REPORT), "w", encoding="utf-8", newline="\n").write("UNREADABLE\n")
        said = refusal()
        shutil.rmtree(os.path.join(root, SPECS, "n-next"))
        expect("a gate that could not decide makes the feature doubtful and names the first line",
               "n-next (the gate could not decide: cannot gate: the report cannot be read)" in said and "featureStatus" in said)

        # the REAL gate_verdict against a fake gate script: every exit a gate can have
        fake_dir = os.path.join(tmp, "fakegate")
        os.makedirs(fake_dir)
        fake_script = os.path.join(fake_dir, "speckit-gate.py")
        with open(fake_script, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("import os, sys\n"
                     "mode = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'mode')).read().strip()\n"
                     "if mode == 'pass':\n    print('speckit-gate: x done (frozen mode)'); sys.exit(0)\n"
                     "if mode == 'refused':\n    print('refused: no-report: verification.md is missing'); print('speckit-gate: x not done (1 refusals)'); sys.exit(1)\n"
                     "if mode == 'refused-no-summary':\n    print('refused: no-report: verification.md is missing'); sys.exit(1)\n"
                     "if mode == 'crash':\n    raise RuntimeError('boom')\n"
                     "if mode == 'crash-after-refused':\n    print('refused: no-report: x'); print('speckit-gate: x not done (1 refusals)'); raise RuntimeError('boom')\n"
                     "if mode == 'cannot':\n    print('cannot gate: no specs/ directory'); print('speckit-gate: cannot gate: no specs/ directory'); sys.exit(2)\n"
                     "if mode == 'killed':\n    os.kill(os.getpid(), 9)\n"
                     "sys.exit(137)\n")
        real_script = GATE_SCRIPT
        verdicts = {}
        globals()["GATE_SCRIPT"] = fake_script
        try:
            for mode in ("pass", "refused", "refused-no-summary", "crash", "crash-after-refused", "cannot", "killed", "137"):
                open(os.path.join(fake_dir, "mode"), "w", encoding="utf-8", newline="\n").write(mode)
                verdicts[mode] = real["gate_verdict"](root, "n-fail", "master")
            open(os.path.join(fake_dir, "mode"), "w", encoding="utf-8", newline="\n").write("pass")
            verdicts["no-directory"] = real["gate_verdict"](root, "n-no-such-feature", "master")
        finally:
            globals()["GATE_SCRIPT"] = real_script
        expect("a gate that crashed (exit 1, no refused line) is undecided, never not-done",
               verdicts["crash"][0] == "undecided" and verdicts["refused-no-summary"][0] == "undecided"
               and verdicts["crash-after-refused"][0] == "undecided" and verdicts["cannot"][0] == "undecided"
               and verdicts["killed"][0] == "undecided" and verdicts["137"][0] == "undecided"
               and verdicts["pass"][0] == "done" and verdicts["refused"][0] == "not-done"
               and verdicts["refused"][1] == ["refused: no-report: verification.md is missing"]
               and verdicts["no-directory"] == ("not-done", []))

        # a pipeline.json that is not the one committed on the main branch
        cfgrepo = os.path.join(tmp, "cfgrepo")
        os.makedirs(os.path.join(cfgrepo, "docs", "process"))
        subprocess.run(["git", "init", "-q", "-b", "master", cfgrepo], check=True)
        json.dump(cfg, open(os.path.join(cfgrepo, CONFIG), "w", encoding="utf-8", newline="\n"))  # the keys --init writes, nulls included: absent is not null
        subprocess.run(["git", "-C", cfgrepo, "add", CONFIG], check=True, env=env)
        subprocess.run(["git", "-C", cfgrepo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "config"], check=True)
        on_main = real["config_not_on_main"]
        same = on_main(cfgrepo, cfg, "master")
        differs = on_main(cfgrepo, dict(cfg, gate="make fast"), "master")
        differs_hw = on_main(cfgrepo, dict(cfg, hardware={"status": "declined"}), "master")
        absent = on_main(root, cfg, "master")
        globals()["config_not_on_main"] = on_main
        said = refusal()
        globals()["config_not_on_main"] = lambda r, c, m: None
        expect("a pipeline.json that is not on the main branch, or whose gate differs there, is refused",
               same is None and differs is not None and "for `gate`: it is" in differs
               and "Commit it on master first" in differs and differs_hw is not None and "for `hardware`: it is" in differs_hw
               and absent is not None and "not committed on master" in absent and "not committed on master" in said)

        asking = ["asking is owed: hardware is not set", "hardware-probe: asking owed: hardware is not set"]
        globals()["hardware_check"] = lambda r: (1, asking)
        said = refusal()
        code_cc, out_cc2 = check_with({})
        globals()["hardware_check"] = lambda r: (0, ["hardware-probe: confirmed and fresh"])
        expect("hardware that asks the owner refuses the launch and prints the probe's line",
               "asking owed: hardware is not set" in said and "hardware-probe.py" in said and "the numbers are the owner's" in said
               and code_cc == 1 and "PROBLEM  hardware: asking owed: hardware is not set" in out_cc2)

        uncapped = ['hardware-probe: declined by the owner (status "declined"); runs are UNCAPPED and SDR_TEST_WORKERS is not exported']
        globals()["hardware_check"] = lambda r: (0, uncapped)
        a_decl, info_decl = plan(root, road, dict(cfgm, hardware={"status": "declined"}))
        globals()["hardware_check"] = lambda r: (0, ["hardware-probe: confirmed and fresh"])
        expect("hardware declined plans and says it runs uncapped",
               "UNCAPPED" in info_decl["hardware"] and info_decl["hardware"].startswith("hardware: declined")
               and a_decl["hardware"] == {"status": "declined"})

        bad_shapes = (("hardware that is a word", {"hardware": "yes"}, "hardware"),
                      ("a hardware status the probe does not know", {"hardware": {"status": "maybe"}}, "hardware.status"),
                      ("noVerdict that is a number", {"noVerdict": 5}, "noVerdict"),
                      ("a negative noVerdict.perFeature", {"noVerdict": {"perFeature": -1}}, "noVerdict.perFeature"),
                      ("a noVerdict.consecutive of 0", {"noVerdict": {"consecutive": 0}}, "noVerdict.consecutive"),
                      ("a noVerdict.perFeature that is true", {"noVerdict": {"perFeature": True}}, "noVerdict.perFeature"),
                      ("a key noVerdict does not have", {"noVerdict": {"often": 1}}, "noVerdict has no key often"),
                      ("a gateExpect that is a word", {"gateExpect": "unittest"}, "gateExpect"),
                      ("a gateExpect format that does not exist", {"gateExpect": {"format": "nope"}}, "gateExpect.format"),
                      ("a gateExpect pattern that does not compile", {"gateExpect": {"ran": "(", "skipped": r"(\d+)"}}, "gateExpect.ran"),
                      ("a gateExpect pattern with no capture group", {"gateExpect": {"ran": r"\d+", "skipped": r"(\d+)"}}, "gateExpect.ran must have exactly one capture group"),
                      ("a mainGate that is true", {"mainGate": True}, "mainGate"), ("a mainGate that is a word", {"mainGate": "no"}, "mainGate"))
        for label, over, word in bad_shapes:
            refused_with(label, dict(cfgm, **over), word)
        good = plan(root, road, dict(cfgm, noVerdict={"perFeature": 1}, gateExpect={"format": "unittest"}, mainGate=False))[0]
        expect("each new config key refuses its bad shapes by name",
               all(any(p.startswith(w.split()[0]) for p in config_problems(dict(cfgm, **over))) for _l, over, w in bad_shapes)
               and good["noVerdict"] == {"perFeature": 1, "consecutive": 3} and good["gateExpect"] == {"format": "unittest"}
               and "mainGate" not in good)

        # #4: the spin stop is the owner's key, off unless it says "feature"
        spin_ok = [p for v in (False, "feature", None) for p in config_problems(dict(cfgm, spinStop=v)) if p.startswith("spinStop")] \
            + [p for p in config_problems(cfgm) if p.startswith("spinStop")]
        spin_bad = {repr(v): [p for p in config_problems(dict(cfgm, spinStop=v)) if "spinStop" in p]
                    for v in (True, "Feature", "on", "section", 1, 0, "", {"on": True}, ["feature"])}
        said_spin = refusal({"spinStop": "on"})
        expect("spinStop is accepted as false or \"feature\" and refused otherwise, by name",
               not spin_ok and "spinStop" in CONFIG_KEYS
               and all(len(ps) == 1 and ps[0].startswith("spinStop takes false or \"feature\"; not: ") for ps in spin_bad.values())
               and "spinStop takes false or \"feature\"; not: 'on'" in said_spin)
        a_off, a_false, a_on = (plan(root, road, c)[0] for c in (cfgm, dict(cfgm, spinStop=False), dict(cfgm, spinStop="feature")))
        cc_off, out_off = check_with({})
        cc_on, out_on = check_with({"spinStop": "feature"})
        check_with({})
        expect("spinStop is printed in the args, null when it is not set",
               "spinStop" in a_off and a_off["spinStop"] is None and "spinStop" in a_false and a_false["spinStop"] is None
               and a_on["spinStop"] == "feature" and "spinStop" not in DEFAULT_CONFIG
               and "spinStop: off (the default)" in out_off.splitlines() and "spinStop: feature (yours alone)" in out_on.splitlines())

        # #3: the lessons recorder is the owner's key, off unless it is true
        les_ok = [p for v in (False, True, None) for p in config_problems(dict(cfgm, lessons=v)) if p.startswith("lessons")] \
            + [p for p in config_problems(cfgm) if p.startswith("lessons")]
        les_bad = {repr(v): [p for p in config_problems(dict(cfgm, lessons=v)) if "lessons" in p]
                   for v in ("true", "on", "yes", 1, 0, "", {"on": True}, [True])}
        said_les = refusal({"lessons": "on"})
        expect("lessons is accepted as true or false and refused otherwise, by name",
               not les_ok and "lessons" in CONFIG_KEYS
               and all(len(ps) == 1 and ps[0].startswith("lessons takes true or false; not: ") for ps in les_bad.values())
               and "lessons takes true or false; not: 'on'" in said_les)
        l_off, l_false, l_on = (plan(root, road, c)[0] for c in (cfgm, dict(cfgm, lessons=False), dict(cfgm, lessons=True)))
        cl_off, lout_off = check_with({})
        cl_on, lout_on = check_with({"lessons": True})
        check_with({})
        expect("lessons is printed in the args, null when it is not set",
               "lessons" in l_off and l_off["lessons"] is None and "lessons" in l_false and l_false["lessons"] is None
               and l_on["lessons"] is True and "lessons" not in DEFAULT_CONFIG
               and "lessons: off (the default)" in lout_off.splitlines() and "lessons: on (yours alone): the recorder writes docs/process/lessons.json" in lout_on.splitlines())

        # #8: the browser walk is the owner's key, off unless set; its shape is checked here, its names against a roadmap by --check-config --roadmap
        walk_good = {"start": "python3 app.py {port}", "ready": "/", "features": ["n-next"]}
        walk_ok = [p for v in (walk_good, dict(walk_good, features=[]), dict(walk_good, ready="/health", start="npm run dev -- --port {port}"))
                   for p in config_problems(dict(cfgm, walk=v)) if p.startswith("walk")] + [p for p in config_problems(cfgm) if p.startswith("walk")]
        walk_bad = {"null": (None, "walk takes an object"), "a list": (["n-next"], "walk takes an object"), "a word": ("on", "walk takes an object"),
                    "no {port}": (dict(walk_good, start="python3 app.py 8000"), "walk start takes"), "start missing": ({"ready": "/", "features": []}, "walk start takes"),
                    "ready with no slash": (dict(walk_good, ready="health"), "walk ready takes"), "ready a number": (dict(walk_good, ready=200), "walk ready takes"),
                    "features a word": (dict(walk_good, features="n-next"), "walk features takes"), "an empty name": (dict(walk_good, features=["n-next", " "]), "walk features takes"),
                    "a name that is a number": (dict(walk_good, features=[1]), "walk features takes")}
        walk_said = {k: [p for p in config_problems(dict(cfgm, walk=v)) if p.startswith("walk")] for k, (v, _w) in walk_bad.items()}
        said_walk = refusal({"walk": dict(walk_good, start="python3 app.py")})
        expect("walk is accepted as an object with start holding {port}, ready a path and features a list of names, and refused otherwise, by name",
               not walk_ok and "walk" in CONFIG_KEYS
               and all(len(walk_said[k]) == 1 and walk_said[k][0].startswith(w) for k, (_v, w) in walk_bad.items())
               and all(p.startswith("walk ") for ps in walk_said.values() for p in ps)
               and "walk start takes" in said_walk)
        cw_off, wout_off = check_with({})
        cw_on, wout_on = check_with({"walk": walk_good})
        cw_none, wout_none = check_with({"walk": dict(walk_good, features=[])})
        cw_bad, wout_bad = check_with({"walk": dict(walk_good, ready="health")})
        cw_badf, wout_badf = check_with({"walk": dict(walk_good, features="n-next")})
        expect("walk set with features [] is printed `walk: on, no feature listed` by --check-config, never `off`",
               cw_none == cw_off and "walk: on, no feature listed" in wout_none.splitlines())
        expect("walk is printed by --check-config, off when it is not set",
               cw_on == cw_off and "walk: off (the default)" in wout_off.splitlines() and "walk: on (yours alone): the verifier walks n-next in the browser" in wout_on.splitlines()
               and "walk" not in DEFAULT_CONFIG and "walk" not in plan(root, road, cfgm)[0])
        expect("an invalid walk is printed `walk: invalid (see PROBLEM)` by --check-config, never `on` and never `off`, beside its PROBLEM line and exit 1",
               all(c == 1 and "walk: invalid (see PROBLEM)" in o.splitlines() and any(ln.startswith("PROBLEM") and "walk " in ln for ln in o.splitlines())
                   for c, o in ((cw_bad, wout_bad), (cw_badf, wout_badf))))

        # #47: the owner's list of accepted intermittent reds: a list of full shas, refused otherwise by name, printed by --check-config
        sha40 = "a" * 40
        ia_ok = [p for v in (None, [], [sha40], [sha40, "b" * 64]) for p in config_problems(dict(cfgm, intermittentAccepted=v)) if p.startswith("intermittentAccepted")] \
            + [p for p in config_problems(cfgm) if p.startswith("intermittentAccepted")]
        ia_bad = {repr(v): [p for p in config_problems(dict(cfgm, intermittentAccepted=v)) if "intermittentAccepted" in p]
                  for v in (sha40, [sha40[:12]], ["A" * 40], [1], {"sha": sha40}, [sha40 + "\n"], True)}
        ci_off, iout_off = check_with({})
        ci_on, iout_on = check_with({"intermittentAccepted": [sha40]})
        ci_bad, iout_bad = check_with({"intermittentAccepted": [sha40[:12]]})
        check_with({})
        expect("intermittentAccepted is accepted as a list of full shas, refused otherwise by name, and printed by --check-config",
               not ia_ok and "intermittentAccepted" in CONFIG_KEYS
               and all(len(ps) == 1 and ps[0].startswith("intermittentAccepted takes a list of full commit shas") for ps in ia_bad.values())
               and "intermittentAccepted: none (the default)" in iout_off.splitlines() and ci_on == ci_off
               and "intermittentAccepted: 1 red commit(s) accepted (yours alone)" in iout_on.splitlines()
               and ci_bad == 1 and "intermittentAccepted: invalid (see PROBLEM)" in iout_bad.splitlines())
        with open(cfgp, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(dict(written, walk=dict(walk_good, features=["n-next", "no-such-feature"])), fh)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rw = main(["--root", root, "--check-config", "--roadmap", road])  # through the command line, so a dropped --roadmap is seen
        bare = io.StringIO()
        with contextlib.redirect_stdout(bare):
            rb = check_config(root, cfgp)
        wl = [ln for ln in buf.getvalue().splitlines() if ln.startswith("WARNING  walk")]
        expect("--check-config --roadmap warns about a walk feature the roadmap does not have, and the exit code ignores it",
               rw == rb and len(wl) == 1 and "no-such-feature" in wl[0] and "n-next" not in wl[0]
               and not [ln for ln in bare.getvalue().splitlines() if ln.startswith("WARNING  walk")])

        main_head = git(root, "rev-parse", "master")
        got = {}
        for rc_m in (0, 1, 2):
            globals()["main_owed"] = lambda r, rc_m=rc_m: (rc_m, ["gate-facts: main-owed answered %d" % rc_m])
            try:
                got[rc_m] = plan(root, road, cfgm)[0]["mainGate"]
            except RuntimeError as e:
                got[rc_m] = str(e)
        globals()["main_owed"] = lambda r: (0, ["gate-facts: main-owed proved"])
        with_barrier = plan(root, road, dict(cfgm, barrierGate="make all", barrierEvery=2))[0]["mainGate"]
        expect("mainGate.proved follows gate-facts main-owed (exit 0, 1 and 2)",
               got[0] == {"command": "make check", "kind": "gate", "sha": main_head, "proved": True}
               and got[1]["proved"] is False and isinstance(got[2], str) and "could not decide" in got[2] and "answered 2" in got[2]
               and with_barrier == {"command": "make check", "kind": "gate", "sha": main_head, "proved": True})
        expect("mainGate is the confirmed gate with kind gate, whatever barrierGate says",
               with_barrier["command"] == "make check" and with_barrier["kind"] == "gate" and got[0]["command"] == "make check")

        a_new = plan(root, road, cfgm)[0]
        m_new = manager_args(root, dict(cfgm, manager={"delegation": "decide everything", "delegatedOn": "2026-11-17"}))
        expect("args carry specKit and no downstream key",
               a_new["specKit"] == {"specsDir": "specs", "report": "verification.md"} and m_new["specKit"] == a_new["specKit"]
               and not {"downstream", "downstreamDir"} & set(a_new) and not {"downstream", "downstreamDir"} & set(m_new)
               and all(k in a_new for k in ("hardware", "noVerdict", "gateExpect", "mainGate")) and a_new["hardware"] is None
               and a_new["noVerdict"] is None and a_new["gateExpect"] is None)

        # the real scripts, no monkeypatch: they exist, and each answers the way this file parses it
        rt = os.path.join(tmp, "realtree")
        os.makedirs(os.path.join(rt, SPECS, "x"))
        subprocess.run(["git", "init", "-q", "-b", "master", rt], check=True)
        subprocess.run(["git", "-C", rt, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "init"], check=True)
        pre_ok, pre_lines = real["preflight"](rt)
        for rel, body in ((".specify/memory/constitution.md", "x\n"), (".claude/skills/speckit-specify/SKILL.md", "x\n"), ("specs/x/spec.md", "# x\n")):
            os.makedirs(os.path.dirname(os.path.join(rt, rel)), exist_ok=True)
            open(os.path.join(rt, rel), "w", encoding="utf-8", newline="\n").write(body)
        subprocess.run(["git", "-C", rt, "add", "-A"], check=True)
        subprocess.run(["git", "-C", rt, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "tree"], check=True)
        gate_v, gate_lines = real["gate_verdict"](rt, "x", "master")
        hw_rc, hw_lines = real["hardware_check"](rt)
        owed_rc, owed_lines = real["main_owed"](rt)
        expect("the real gate and the real seeder are on disk and answer",
               all(os.path.isfile(f) for f in (GATE_SCRIPT, SEED_SCRIPT, PROBE_SCRIPT, FACTS_SCRIPT))
               and pre_ok is False and any(x.startswith("refused:") for x in pre_lines)
               and gate_v == "not-done" and any(x.startswith("refused:") for x in gate_lines)
               and hw_rc == 1 and any("asking owed: hardware is not set" in x for x in hw_lines)
               and owed_rc == 1 and any("owed" in x for x in owed_lines))
        _contract_cases(tmp, expect, real)
    finally:
        for n in seams:
            globals()[n] = real[n]
        sdrlib.remove_tree(tmp, "plan-pipeline")
    left = [d for d in made if os.path.lexists(d)]
    expect("no plan-pipeline-selftest folder is left", not left)
    if left:
        print("       left behind: %s" % ", ".join(left[:3]))
    print("\n%d failed%s" % (len(failures), sdrlib.not_run_suffix()))  # addendum B.1a item 5
    return 1 if failures else 0


WARNED = [0]  # warnings printed by the last check_config call


def check_config(root, cfg_path, roadmap_rel=None):
    """What the planner would refuse in pipeline.json, listed at once, without planning anything — the file's keys and values
    (config_problems) and the main branch it names — and whether the person confirmed it: the check an
    upgrade runs first, because a key that a locally patched copy of the skill read and this version does not is only
    found, otherwise, by a run that stops. Exit 0: no problem. 1: problems, one per line. 2: no readable file."""
    if not os.path.isfile(cfg_path):
        print("no %s under %s: nothing to check (option C and manager mode write it with --init)" % (CONFIG, root), file=sys.stderr)
        return 2
    cfg, why = read_config(cfg_path)
    if why:
        print("%s cannot be read: %s" % (CONFIG, why), file=sys.stderr)
        return 2
    if not isinstance(cfg, dict):
        print("%s must hold a JSON object" % CONFIG, file=sys.stderr)
        return 1
    problems = config_problems(cfg)
    if model_refusal(cfg):  # the roadmap path's rule: the planner would refuse the launch on it
        problems.append(model_refusal(cfg))
    WARNED[0] = 0
    # The hardware key is judged by hardware-probe.py, not here: its PROBLEM and WARNING lines pass through, and "asking is owed"
    # is a problem too, because the planner would refuse the launch on it.
    try:
        hrc, hlines = hardware_check(root)
    except RuntimeError as e:
        hrc, hlines = 2, [str(e)]
    hwarn = [ln for ln in hlines if ln.startswith("WARNING")]
    for ln in hlines:
        if ln.startswith("PROBLEM") and ln[len("PROBLEM"):].strip() not in problems:
            problems.append(ln[len("PROBLEM"):].strip())
    if hrc == 1 and not any(ln.startswith("PROBLEM") for ln in hlines):
        problems.append("hardware: " + re.sub(r"^hardware-probe:\s*", "", next((ln for ln in reversed(hlines) if "asking owed" in ln), "asking is owed")))
    elif hrc not in (0, 1):
        problems.append("hardware: hardware-probe.py check could not decide (exit %s): %s" % (hrc, "; ".join(hlines) or "no output"))
    mb = cfg.get("mainBranch") or "main"
    if git(root, "rev-parse", "--git-dir") is not None and isinstance(mb, str) \
            and git(root, "rev-parse", "--verify", "--quiet", "refs/heads/" + mb) is None:  # the planner's own check
        problems.append("mainBranch %r is not a branch of this repository: every merge would fail; set it to the branch "
                        "features merge into" % mb)
    for pr in problems:
        print("PROBLEM  " + pr)
    # Not a problem of the file, but the commonest reason a command it names fails at the first run: the script it
    # runs is not there (a patch's migration script that was never committed). A warning; the exit code ignores it.
    for key in ("gate", "barrierGate", "postMerge", "setup"):
        cmd = cfg.get(key)
        parts = cmd.split() if isinstance(cmd, str) else []
        if len(parts) >= 2 and parts[0] in ("bash", "sh", "python3", "python", "node") and not parts[1].startswith(("-", "/", "$", "~")) \
                and not re.search(r"[|&;<>`$()*?\"']", parts[1]) and not os.path.exists(os.path.join(root, parts[1])):
            what = {"postMerge": "the first post-merge command fails: the merge stays, the features after it are held and no barrier runs",
                    "gate": "every gate run fails, so no feature can pass", "barrierGate": "every barrier fails, so the main branch is held red",
                    "setup": "a new worktree cannot be prepared"}[key]
            WARNED[0] += 1
            print("WARNING  %s runs %s, which is not in the project (%s): %s" % (key, parts[1], root, what))
    # Manager mode corrects tests and judges the corrections with nobody to ask: a level nobody chose for the roles that do it is told.
    # A level the file does name is the owner's and is not commented on.
    mgr = cfg.get("manager") if isinstance(cfg.get("manager"), dict) else {}
    ef = cfg.get("effort") if isinstance(cfg.get("effort"), dict) else {}
    if str(mgr.get("delegation") or "").strip():
        # An absent, null or empty `effort` plans with the defaults. One that names some roles is NOT merged with them: a role or tier it
        # leaves out runs at the session's effort. The reviewer runs at tier A only, so a missing B or C of `review` is not told.
        for role in (("implement", "verify", "review") if ef else ()):
            val = ef.get(role)
            tiers = ("A",) if role == "review" else TIERS
            pairs = [(t, val.get(t)) for t in tiers] if isinstance(val, dict) else [("tier A" if role == "review" else "every tier", val)]
            for tier, lv in pairs:
                if lv is None:
                    WARNED[0] += 1
                    print("WARNING  effort.%s is not set for %s: it runs at the session's effort, whatever that is (an effort that names some roles is not merged with "
                          "the defaults)" % (role, tier))
        # triage and its checker run at level unblock only, and roadmap-pipeline.js gives them `high`, never the session's level, when the effort leaves them out
        if ef and ef.get("triage") is None and mgr.get("autonomy") == "unblock":
            WARNED[0] += 1
            print("WARNING  effort.triage is not set: at level unblock triage and its checker run at high (an effort that names some roles is not merged with the defaults)")
    for ln in effort_warnings(cfg):
        WARNED[0] += 1
        print("WARNING  " + ln)
    for ln in hwarn:
        WARNED[0] += 1
        print(ln)
    if cfg.get("gateExpect") is None:
        WARNED[0] += 1
        print("WARNING  gateExpect is not declared: a green that ran fewer tests or skipped more would not be noticed")
    for ln in walk_roadmap_warnings(root, roadmap_rel, cfg):
        WARNED[0] += 1
        print(ln)
    v = cfg.get("verifier") if isinstance(cfg.get("verifier"), dict) else {}
    try:
        pre_ok, pre_lines = preflight(root)
        spec_kit = "preflight ok" if pre_ok else "preflight refused (%d): %s" % (len(pre_lines), pre_lines[0])
    except RuntimeError as e:
        spec_kit = "preflight could not run (%s)" % e
    print("Spec Kit: %s" % spec_kit)
    print("hardware: %s" % ("confirmed or declined (hardware-probe.py check passes)" if hrc == 0 else "not confirmed (see above)"))
    print("spinStop: %s" % ("feature (yours alone)" if spin_stop_policy(cfg) else "off (the default)"))
    print("lessons: %s" % ("on (yours alone): the recorder writes docs/process/lessons.json" if lessons_policy(cfg) else "off (the default)"))
    print("walk: %s" % ("invalid (see PROBLEM)" if walk_problems(cfg) else "on (yours alone): the verifier walks %s in the browser" % ", ".join(walk_policy(cfg))
                        if walk_policy(cfg) else "on, no feature listed" if isinstance(cfg.get("walk"), dict) else "off (the default)"))
    acc = cfg.get("intermittentAccepted")
    print("intermittentAccepted: %s" % ("invalid (see PROBLEM)" if any(p.startswith("intermittentAccepted") for p in config_problems(cfg))
                                        else "%d red commit(s) accepted (yours alone)" % len(acc) if acc else "none (the default)"))
    print("noVerdict: %s" % (no_verdict_policy(cfg) or "not set (the pipeline's defaults: %(perFeature)d per feature, %(consecutive)d in a row)" % NO_VERDICT_DEFAULT))
    print("confirmed: %s%s" % (bool(cfg.get("confirmed")), "" if cfg.get("confirmed") else "  (nothing runs until the person confirms the gate)"))
    print("gateOrder: %s | mergeGate: %s | verifier.rounds: %s | verifier.sensor: %s | verifier.survivor: %s" % (
          cfg.get("gateOrder") or "gate-first (default)", cfg.get("mergeGate") or "rerun (default)", v.get("rounds") or "scoped (default)",
          v.get("sensor") or "no cap", v.get("survivor") or "the gate's own (blocker)"))
    print("selfMutate: %s" % (self_mutate_policy(cfg) or "off (no builder breaks its own code)"))
    print("models: %s | postMerge: %s | barrierGate: %s | lanes: %s" % (
          cfg.get("models") or ("the session's model for every role (chosen: \"session\")" if _is_session(cfg.get("model")) else "model %s for every role" % cfg["model"]
                                if cfg.get("model") else "none chosen: a launch is refused (set \"model\", \"session\" included, or every role in \"models\")"), cfg.get("postMerge") or "none", "set" if cfg.get("barrierGate") else "none", cfg.get("lanes") or 1))
    print("%d problem(s), %d warning(s)" % (len(problems), WARNED[0]))
    return 1 if problems else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", help="the project root")
    ap.add_argument("--roadmap", help="the one roadmap to build (default docs/ROADMAP.md)")
    ap.add_argument("--init", action="store_true", help="write docs/process/pipeline.json to confirm")
    ap.add_argument("--manager", action="store_true", help="print manager-pipeline.js's args (manager mode)")
    ap.add_argument("--check-config", action="store_true",
                    help="validate docs/process/pipeline.json alone and print what it sets; plans nothing, writes nothing")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        with sdrlib.git_isolation():  # the selftest's repositories are its own, whatever the caller's GIT_* and TMPDIR are
            return selftest()
    sdrlib.scrub_git_environ()  # a hook's GIT_DIR or GIT_INDEX_FILE is no reason to read another repository
    if not a.root or not os.path.isdir(a.root):
        print("give --root <project-root>", file=sys.stderr)
        return 2
    root = os.path.abspath(a.root)
    cfg_path = os.path.join(root, CONFIG)
    if os.path.lexists(cfg_path) and not sdrlib.exact_name(cfg_path, root):  # addendum C.2 (b): the config is read by every mode below
        print(windows_case(cfg_path, root), file=sys.stderr)
        return 2
    if a.check_config:
        return check_config(root, cfg_path, a.roadmap)
    if a.init:
        if os.path.lexists(cfg_path):  # a dangling link exists too: writing would go through it
            print("%s exists; edit it rather than regenerating it" % CONFIG, file=sys.stderr)
            return 1
        rel_dir = os.path.dirname(CONFIG)
        walked = root
        for part in rel_dir.split(os.sep):  # a link anywhere in the directory chain would carry the write elsewhere
            walked = os.path.join(walked, part)
            if sdrlib.is_link(walked):
                print("%s is a symbolic link: --init does not write through it. Replace it with a real directory first." % sdrlib.rel_shown(walked, root), file=sys.stderr)
                return 1
        cfg = dict(DEFAULT_CONFIG, gate=detect_gate(root), mainBranch=detect_main(root))
        os.makedirs(os.path.dirname(cfg_path), exist_ok=True)
        with open(cfg_path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(cfg, fh, indent=1)
        print("wrote %s with gate %r — confirm the command every feature must pass before it merges "
              "(typecheck, lint, the whole suite — or the affected tests, when the project keeps its whole "
              "suite for a batch barrier, which then goes in \"barrierGate\"), and set \"confirmed\": true "
              "before planning" % (CONFIG, cfg["gate"]), file=sys.stderr)
        return 0
    if not os.path.lexists(cfg_path):
        print("no %s: run with --init, then confirm it" % CONFIG, file=sys.stderr)
        return 1
    # An unreadable file is "not ready" (exit 1), like every other refusal about this file; exit 2 stays for a usage error here.
    cfg, why = read_config(cfg_path)
    if why is None and not isinstance(cfg, dict):
        why = "it holds %s, not a JSON object" % _shown(cfg)
    if why:
        print("%s cannot be used: %s. Nothing runs until it is a plain JSON file holding one object." % (CONFIG, why), file=sys.stderr)
        return 1
    if cfg.get("confirmed") is not True or not cfg.get("gate"):
        print("%s is not confirmed: the gate command decides every PASS the pipeline records, so a "
              "person confirms it (set \"confirmed\": true) before anything runs" % CONFIG, file=sys.stderr)
        return 1
    # Before anything is spent, on both launch paths: an agent with no model chosen runs on the session's.
    no_model = model_refusal(cfg, manager=a.manager)
    if no_model:
        print(no_model, file=sys.stderr)
        return 1
    if cfg.get("barrierGate") is not None and not isinstance(cfg.get("barrierGate"), str):
        print("%s: barrierGate must be a command or null" % CONFIG, file=sys.stderr)
        return 1
    main_branch = cfg.get("mainBranch") or "main"
    if git(root, "rev-parse", "--verify", "--quiet", "refs/heads/" + main_branch) is None:
        print(no_such_main(root, main_branch), file=sys.stderr)
        return 1
    if a.manager:
        try:
            margs = manager_args(root, cfg)
        except WindowsCase as e:  # addendum C.2 (b): exit 2, never the refusal below
            print(str(e), file=sys.stderr)
            return 2
        except RuntimeError as e:
            print(str(e), file=sys.stderr)
            return 1
        todo = [x for x in margs["sections"] if not x["decomposed"] or x["pending"]]
        if margs.get("barrierPending") and not todo:
            print("manager: nothing left to build, but the barrier owes a run: %s..%s carries code no green barrier proved"
                  % (margs["barrierPending"]["base"][:9], margs["barrierPending"]["head"][:9]), file=sys.stderr)
        doubt = {k: v for x in margs["sections"] for k, v in x["doubtful"].items()}
        print("manager (autonomy %s): %d section(s), %d with work left (%s); stops at %s; scriptPath %s" % (
              margs["autonomy"], len(margs["sections"]), len(todo),
              ", ".join("%s:%s" % (x["slug"], ("%d, %d needing the owner" % (len(x["pending"]), len(x["doubtful"]))
                                              if x["doubtful"] else len(x["pending"])) if x["decomposed"] else "to decompose")
                        for x in todo) or "none",
              ", ".join(margs["stopAt"]) or "nothing", os.path.join(SKILL_DIR, "scripts", "manager-pipeline.js")),
              file=sys.stderr)
        if doubt:
            print("a section with a feature that needs the owner is not built, nor is any section depending on "
                  "it. " + doubtful_message(doubt), file=sys.stderr)
        if not todo and not margs.get("barrierPending"):
            return 1
        print(json.dumps(margs, indent=1))
        return 0
    rel = a.roadmap or os.path.join("docs", "ROADMAP.md")
    if not os.path.isfile(os.path.join(root, rel)):
        print("no roadmap at %s; in multi-section mode pass --roadmap docs/ROADMAP-<slug>.md" % rel, file=sys.stderr)
        return 2
    try:
        args, info = plan(root, rel, cfg)
    except WindowsCase as e:  # addendum C.2 (b): exit 2, never the refusal below
        print(str(e), file=sys.stderr)
        return 2
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 1
    print("Spec Kit: %s" % info["specKit"], file=sys.stderr)
    print(info["hardware"], file=sys.stderr)
    print("%s: %d done, %d question-only, %d to build (%s); scriptPath %s" % (
          rel, len(info["done"]), len(info["discharged"]), len(info["pending"]),
          ", ".join("%s:%s" % (f["name"], f["tier"]) for f in args["features"]) or "none",
          os.path.join(SKILL_DIR, "scripts", "roadmap-pipeline.js")), file=sys.stderr)
    if args.get("barrierPending"):
        print("the barrier is owed: %s..%s carries code that no green barrier proved; it runs before anything is built"
              % (args["barrierPending"]["base"][:9], args["barrierPending"]["head"][:9]), file=sys.stderr)
    if not args["features"] and not args.get("barrierPending"):
        return 1
    print(json.dumps(args, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
