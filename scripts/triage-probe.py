#!/usr/bin/env python3
"""Classify a failing test by where it fails: before the merges, after them, or neither. Writes nothing.

Why this exists: manager mode at level `unblock` repairs what would otherwise stop it — a red batch
barrier above all. Letting an agent turn a red barrier green is only safe if the call "this is a
regression" or "this was already broken" is not the agent's opinion. On a real project a barrier went
red three times on one test whose inputs were identical to a green run's; the evidence that settled it
was a comparison between two trees, and a comparison is a script's job.

It checks out BASE (the main branch before the merges being judged) and HEAD into temporary git
worktrees and runs the one test command RUNS times in each:

  regression      fails on HEAD every run, passes every run on BASE — the merges broke it. With --merged, the
                  main branch's state after each merge is tested and the first that fails names the
                  feature; its commits are bisected (RUNS runs per probe) when they are one line of
                  states, and otherwise that state is named with a note. A break after every merged
                  state names no feature. Without --merged, BASE..HEAD is bisected the same way. A test
                  the merges added is absent on BASE: that counts as passing there.
  preexisting     fails on BASE too — it was broken, or flaky, before these merges.
  intermittent    fails on HEAD in some runs and passes every run on BASE — no feature or commit is
                  named; a person looks.
  not-reproduced  passes every run on both — nothing here explains the red; a person looks.

`runs == 1` cannot produce `intermittent`: it needs at least two runs.

    python3 triage-probe.py --root <project> --base <commit> --test "<command>" [--head HEAD]
        [--runs 3] [--setup "<command>"] [--merged <feature>:<before>:<after> ...]
    python3 triage-probe.py --selftest

The test command must select by NAME (a pytest node id, `--grep` for Playwright, `-t` for jest and
vitest), never by `file:line`: a line moves when anyone adds one above it, and the command then runs no
test. A command with a `file.ext:LINE` selector is refused (exit 2) before anything runs.

Prints one JSON object on stdout. Exit codes: 0 classified, 1 --selftest failed, 2 usage or git failed, or the test
command did not run the test (it selected none on HEAD, or its runner or module is missing: nothing is classified).

The test and setup commands run under the gate's shell (`sdrlib.shell_argv`: /bin/sh on POSIX, Git for Windows' sh on native
Windows). On native Windows the test command's first word is looked up in that shell, in each tree before its first run: a word
that does not resolve, a bash or sh that is WSL's, or a Python that does not start is exit 2 and nothing is classified.
"""

import argparse
import contextlib
import io
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile

# sdrlib, loaded by path: this script is older than the library and is not one of its importers (the kernel's rules for importers
# do not apply to it); it takes the library's git isolation and nothing else.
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


def git(root, *argv):
    r = subprocess.run(["git", "-C", root] + list(argv), capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        note = sdrlib.git_refusal_note(r.stderr)
        raise RuntimeError("git %s failed: %s%s" % (argv[0], r.stderr.strip(), "\ntriage-probe: " + note if note else ""))
    return r.stdout.strip()


# A test named by file and line moves when anyone adds a line above it, and then selects nothing.
TEST_EXT = "py|pyi|pyx|js|jsx|ts|tsx|mjs|cjs|vue|coffee|rb|go|rs|java|kt|php|cs|c|cpp|exs?|swift|jl|feature|sh|bats"
LINE_SELECTOR = re.compile(r"\S+\.(?:%s):[0-9]+(?::[0-9]+)*" % TEST_EXT, re.I)


def line_selector(test):
    """The `path/file.ext:LINE` argument of a test command, or None. Judged token by token, so a quoted
    test name that happens to contain `a.ts:5`, a URL, an option's value or an env assignment is not one."""
    try:
        tokens = shlex.split(test)
    except ValueError:
        tokens = test.split()
    for tok in tokens:
        if tok.startswith("-") or "=" in tok or "://" in tok or re.search(r"\s", tok):
            continue
        m = LINE_SELECTOR.fullmatch(tok)
        if m:
            return m
    return None


def remove_tree(path):
    """Remove a tree, and say on stderr when any of it is left (errors ignored in silence once left folders behind).

    On native Windows git writes the object files of a repository read-only, and `rmtree` cannot delete a read-only file:
    a failed unlink or rmdir clears the read-only bit (never through a symbolic link or a junction) and is retried once.
    Any other failed step is not retried. True when nothing is left (or nothing was there); False, after one stderr line
    naming the path, when something is."""
    if not os.path.lexists(path):
        return True
    seen = {"first": None, "retry": None}

    def handler(func, p, exc):
        try:
            if seen["first"] is None:
                seen["first"] = exc if sys.version_info >= (3, 12) else exc[1]
            if func in (os.unlink, os.remove, os.rmdir):  # compared at call time, so a patched os.unlink still matches
                st = os.lstat(p)
                if not sdrlib.is_link(st):  # a symbolic link, or on native Windows any reparse point (a junction too)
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
        print("triage-probe: could not remove %s entirely: %s" % (path, why if why is not None else "unknown"), file=sys.stderr)
        return False
    return True


class Trees:
    """Temporary detached worktrees, removed on exit whatever happens."""

    def __init__(self, root, setup=""):
        self.root, self.setup = root, setup
        self.made = []

    def at(self, commit):
        # Each tree is its own mkdtemp directory: a project that derives the names of its resources from
        # the basename of the directory it runs in must not see the same basename twice, here or in a
        # probe running beside this one.
        wt = tempfile.mkdtemp(prefix="triage-probe-")
        self.made.append(wt)
        git(self.root, "worktree", "add", "--detach", wt, commit)
        if self.setup and subprocess.run(sdrlib.shell_argv(self.setup), cwd=wt, env=sdrlib.user_environ(), stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL).returncode != 0:
            raise RuntimeError("the project's setup failed at %s" % commit)
        return wt

    def close(self):
        for wt in self.made:
            subprocess.run(["git", "-C", self.root, "worktree", "remove", "--force", wt], capture_output=True)
            remove_tree(wt)
        subprocess.run(["git", "-C", self.root, "worktree", "prune"], capture_output=True)


NOTHING_RAN = re.compile(r"No tests found|no tests ran|collected 0 items|Ran 0 tests|no test files? found", re.I)
NO_MODULE = re.compile(r"No module named '?([A-Za-z_][\w.]*)'?")
SEGMENT_OPS = ("&&", ";", "||", "|")
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=.*", re.S)
PYTHON = re.compile(r"python[0-9.]*")
JOINED_M = re.compile(r"-[A-Za-z]+m")           # -Bm X: the module is the next word
INLINE_M = re.compile(r"-m([A-Za-z_][\w.]*)")    # -mpytest: the module is in the word
PROJECT_RUNNERS = ("uv", "poetry", "pipenv", "pdm", "hatch")
FAILED_TO_SPAWN = re.compile(r"[^\n]*Failed to spawn[^\n]*")


def command_runs(test):
    """What the command itself runs: (the modules, whether a `uv run` starts a segment).

    The command is split into segments on `&&`, `;`, `||` and `|`. In each, these words before the interpreter are
    skipped: a leading `(`, `NAME=value` words, `env`, `exec`, `command`, `nice` (with `-n N`), `timeout` with its
    options (`-s SIG`, `-k D`) and its duration, and `uv run` / `poetry run` / `pipenv run` / `pdm run` / `hatch run`
    with their `--` options that take no value. Then, for an interpreter named `python[0-9.]*`, its own options are
    skipped (any `-` word, and the value of a separate `-W`/`-X`) up to the module: `-m X`, `-<letters>m X` (`-Bm X`)
    or `-mX`. NOT covered, a declared limit: a `sh -c`/`bash -c` string, a console script whose own module is
    missing, any wrapper not listed here, a wrapper option whose value is a separate word (other than `timeout -s/-k`
    and `nice -n`, e.g. `env -u NAME`, `timeout --kill-after 5`, `nice --adjustment 5`, `uv run --with X`), and
    `uv run -m` / `uv run --module`."""
    try:
        lex = shlex.shlex(test, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:
        tokens = test.split()
    segments, cur = [], []
    for tok in tokens:
        if tok in SEGMENT_OPS:
            segments.append(cur)
            cur = []
        else:
            cur.append(tok)
    segments.append(cur)
    mods, uv_run = set(), False
    for seg in segments:
        i, n = 0, len(seg)
        while i < n:
            w = os.path.basename(seg[i])
            if seg[i] == "(" or ASSIGNMENT.fullmatch(seg[i]) or w in ("env", "exec", "command"):
                i += 1
            elif w == "nice":
                i += 1
                while i < n and seg[i].startswith("-"):
                    i += 2 if seg[i] == "-n" else 1
            elif w == "timeout":
                i += 1
                while i < n and seg[i].startswith("-"):
                    i += 2 if seg[i] in ("-s", "-k") else 1
                i += 1  # the duration
            elif w in PROJECT_RUNNERS and i + 1 < n and seg[i + 1] == "run":
                uv_run = uv_run or w == "uv"
                i += 2
                while i < n and seg[i].startswith("--"):
                    i += 1
            else:
                break
        if i >= n or not PYTHON.fullmatch(os.path.basename(seg[i])):
            continue
        i += 1
        while i < n:
            word = seg[i]
            if word == "-m" or JOINED_M.fullmatch(word):
                if i + 1 < n:
                    mods.add(seg[i + 1])
                break
            m = INLINE_M.fullmatch(word)
            if m:
                mods.add(m.group(1))
                break
            if word in ("-W", "-X"):
                i += 2
            elif word.startswith("-"):
                i += 1
            else:
                break
    return mods, uv_run


def runner_missing(test, rc, output):
    """The text that shows this run never reached the test because its runner or module is missing, or None.
    Only a non-zero exit, and then: `No module named X` where X is, exactly, a module the command runs with `-m`
    (`command_runs`); `uv run` exiting 2 with `Failed to spawn` (the only runner-specific text); or exit 126 or 127,
    which the shell gives when it could not start the command (a test that exits 127 itself is read the same way).
    A `No module named` for any other module, a package above the `-m` module included, is a failing test: a
    regression that deleted it keeps its repair."""
    if rc == 0:
        return None
    mods, uv_run = command_runs(test)
    for m in NO_MODULE.finditer(output):
        if m.group(1).rstrip(".") in mods:
            return m.group(0)
    if uv_run and rc == 2:
        m = FAILED_TO_SPAWN.search(output)
        if m:
            return m.group(0).strip()[:200]
    if rc in (126, 127):
        lines = [ln.strip() for ln in output.splitlines() if ln.strip()]
        return (lines[-1][:200] if lines else "no output")
    return None


MISSING_RUNNER = ("the test command did not run the test: its runner or module is missing (exit %d: %s): select the test with "
                  "a runner the project already has")


def fails(tree, test, runs, absent=None):
    """How many of `runs` runs of the test failed in this tree. A command that selected no test is not
    a failing test: it exits non-zero on every tree, and counting that as a failure would call a test
    that never ran 'preexisting'. On HEAD that is a broken selector and an error. On a tree from before
    the test existed (`absent` given) it is a state that does not fail it: the merges being judged added
    the test, and the old probe stopped there with a misleading "fix its selector" (review of 3.48.0's draft).
    A command whose runner or module is missing did not run the test either: it is an error on every tree."""
    n = 0
    sdrlib.check_first_word(test, tree, None)  # native Windows (R4.5): the first word, in the gate shell, in this tree; POSIX: None
    for _ in range(runs):
        r = subprocess.run(sdrlib.shell_argv(test), cwd=tree, env=sdrlib.user_environ(), capture_output=True, text=True, errors="replace", encoding="utf-8")
        missing = runner_missing(test, r.returncode, r.stdout + r.stderr)
        if missing is not None:
            raise RuntimeError(MISSING_RUNNER % (r.returncode, missing))
        if r.returncode != 0 and NOTHING_RAN.search(r.stdout + r.stderr):
            if absent is not None:
                absent.append(tree)
                return 0
            raise RuntimeError("the test command selected no test (the runner said so): fix its selector — by name, "
                               "not by file and line — before the result means anything")
        n += r.returncode != 0
    return n


def classify(root, base, head, test, runs, setup="", merged=()):
    trees = Trees(root, setup)
    try:
        base_sha, head_sha = git(root, "rev-parse", base), git(root, "rev-parse", head)
        specs = [spec.split(":", 2) for spec in merged]
        if any(len(sp) != 3 for sp in specs):
            raise RuntimeError("--merged takes <feature>:<before>:<after>")
        afters = [git(root, "rev-parse", sp[2]) for sp in specs]
        for x, y, sx, sy in zip(afters, afters[1:], specs, specs[1:]):
            # the bisect over these states assumes the order the main branch had them in (review of 3.48.0's draft)
            if subprocess.run(["git", "-C", root, "merge-base", "--is-ancestor", x, y]).returncode != 0:
                raise RuntimeError("--merged must be given in merge order: %s's state is not an ancestor of %s's" % (sx[0], sy[0]))
        on_head = fails(trees.at(head_sha), test, runs)
        absent = []
        on_base = fails(trees.at(base_sha), test, runs, absent)
        out = {"test": test, "base": base_sha, "head": head_sha, "runs": runs,
               "failedOnHead": on_head, "failedOnBase": on_base}
        if absent:
            out["absentOnBase"] = True  # the test came with these merges
        if on_base:
            out["kind"] = "preexisting"
        elif 0 < on_head < runs:
            # #15: a test that does not fail every run on HEAD cannot be bisected with a RUNS-run probe per state: a failing
            # state can pass all its runs and the wrong commit is named. No commit, no feature: the pipeline stops on it.
            out["kind"] = "intermittent"
            out["note"] = "failed %d of %d runs on HEAD and 0 of %d on BASE: a bisect cannot be trusted on it" % (on_head, runs, runs)
        elif on_head:
            out["kind"] = "regression"

            def first_failing(states):
                """Index of the first state that fails, when the last one fails and the history before it passed."""
                lo, hi = 0, len(states) - 1
                while lo < hi:
                    mid = (lo + hi) // 2
                    if fails(trees.at(states[mid]), test, runs, []):
                        hi = mid
                    else:
                        lo = mid + 1
                return lo

            def line_of_states(a, b):
                """The commits of a..b that descend from a, oldest first, when each is built on the one before —
                a merge of the main branch into a feature branch qualifies, its other parent being older than a.
                None when two branches that ran side by side both lie inside: their trees are not one sequence,
                and a bisect over them can blame either."""
                rows = [r.split() for r in git(root, "rev-list", "--reverse", "--topo-order", "--parents",
                                               "--ancestry-path", "%s..%s" % (a, b)).splitlines()]
                inside, prev, line = {r[0] for r in rows}, git(root, "rev-parse", a), []
                for c, *parents in rows:
                    if [p for p in parents if p in inside or p == prev] != [prev]:
                        return None
                    line.append(c)
                    prev = c
                return line

            def bisect(a, b):
                """The first failing commit of a..b, b failing and a passing; or b, with the reason, when the
                stretch is not one line of states."""
                line = line_of_states(a, b)
                if line is None:
                    return git(root, "rev-parse", b), ("branches that ran side by side merged between %s and %s, so "
                                                        "no commit inside is named: the one given is the last state" % (a[:9], b[:9]))
                if not line:
                    return git(root, "rev-parse", b), ("no commit lies on a path from %s to %s (the same commit, or not built on it): "
                                                        "the one given is the last state" % (a[:9], b[:9]))
                return line[first_failing(line)], None

            # 3.48.0: the main branch's own states first. A feature branch that took the main branch by a merge
            # (roadmap-pipeline.js, BRING_MAIN) lands with commits forked before BASE, whose trees lack what BASE had:
            # a commit-by-commit bisect then blamed a feature merged earlier, or ran a test those trees did not have yet
            # (review of 3.47.0). The tree each merge left the main branch in is a state it really had; the first one
            # that fails names the feature, and the stretch inside it is bisected only when it is one line of states.
            # The last state is tested, never assumed: in a second triage cycle the first cycle's repair is merged
            # after every one of them, and a break it made belongs to no feature (review of 3.48.0's draft).
            note = None
            if specs and (afters[-1] == head_sha or fails(trees.at(afters[-1]), test, runs, [])):
                name, before, after = specs[first_failing(afters)]
                out["feature"] = name
                culprit, note = bisect(before, after)
            elif specs:
                culprit, note = bisect(afters[-1], head_sha)
                note = "every merged state passes: it broke after them" + ("; " + note if note else "")
            else:
                culprit, note = bisect(base_sha, head_sha)
            if note:
                out["note"] = note
            out["commit"] = culprit
            out["subject"] = git(root, "log", "-1", "--format=%s", culprit)
        else:
            out["kind"] = "not-reproduced"
        return out
    finally:
        trees.close()


# --------------------------------------------------------------------------- selftest

def selftest():
    failures = []
    shims, path0 = None, os.environ.get("PATH", "")

    def expect(name, cond):
        if name in {case for _f, case in sdrlib.NOT_RUN}:  # addendum B.1a item 2: a case that said it did not run prints no ok line
            if not cond:
                print("  FAIL %s -- a case that said NOT RUN went on and failed" % name)
                failures.append(name)
            return
        print(("  ok   " if cond else "  FAIL ") + name)
        if not cond:
            failures.append(name)
    made = []  # every directory this selftest makes with mkdtemp; none may be left at its end
    repo = tempfile.mkdtemp(prefix="triage-probe-selftest-")
    made.append(repo)
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@t")

    def commit(msg, files):
        for path, body in files.items():
            with open(os.path.join(repo, path), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(body)
        subprocess.run(["git", "-C", repo, "add", "-A"], check=True, env=env)
        subprocess.run(["git", "-C", repo, "commit", "-qm", msg], check=True, env=env)
        return git(repo, "rev-parse", "HEAD")
    try:
        if sdrlib.WINDOWS:  # addendum D.5: Git's sh starts this Python as python3 (and python3.<minor>), first on PATH
            shims = tempfile.mkdtemp(prefix="triage-probe-selftest-shim-")
            made.append(shims)
            drive, rest = os.path.splitdrive(sys.executable)
            for shim in ("python3", "python%d.%d" % sys.version_info[:2]):
                with open(os.path.join(shims, shim), "w", encoding="utf-8", newline="\n") as fh:
                    fh.write('#!/bin/sh\nexec "/%s%s" "$@"\n' % (drive.rstrip(":").lower(), rest.replace("\\", "/")))
            os.environ["PATH"] = shims + os.pathsep + path0
        subprocess.run(["git", "init", "-q", repo], check=True)
        test = "python3 -c \"import calc,sys; sys.exit(0 if calc.add(2,2)==4 else 1)\""
        c0 = commit("base", {"calc.py": "def add(a, b):\n    return a + b\n", "notes.txt": "0\n"})
        a1 = commit("feat(a): notes", {"notes.txt": "1\n"})
        b1 = commit("feat(b): tidy add", {"calc.py": "def add(a, b):\n    return a + b + 1\n"})
        b2 = commit("feat(b): comment", {"notes.txt": "2\n"})
        merged = ["feature-a:%s:%s" % (c0, a1), "feature-b:%s:%s" % (a1, b2)]
        r = classify(repo, c0, "HEAD", test, 2, merged=merged)
        expect("a test the merges broke is a regression", r["kind"] == "regression"
               and r["failedOnHead"] == 2 and r["failedOnBase"] == 0)
        expect("bisection names the first failing commit", r.get("commit") == b1)
        expect("and the merged feature that owns it", r.get("feature") == "feature-b")
        expect("a test that fails every run of HEAD is still a regression",
               r["kind"] == "regression" and r["failedOnHead"] == r["runs"])
        # #15: a test that fails on its first call only. Its counter lives outside the repository, so both trees share it:
        # HEAD runs first and fails once in three, BASE passes every run.
        flaky = tempfile.mkdtemp(prefix="triage-probe-selftest-flaky-")
        made.append(flaky)
        try:
            once = ("python3 -c \"import os,sys; p=os.path.join(%r,'calls'); first=not os.path.exists(p); "
                    "open(p,'a').close(); sys.exit(1 if first else 0)\"" % flaky.replace(os.sep, "/"))
            r = classify(repo, c0, "HEAD", once, 3, merged=merged)
            expect("a test that fails on some runs of HEAD and none of BASE is intermittent, and names no commit",
                   r["kind"] == "intermittent" and r["failedOnHead"] == 1 and r["failedOnBase"] == 0
                   and "commit" not in r and "feature" not in r)
        finally:
            remove_tree(flaky)
        # 3.48.0, the review of 3.47.0's repository: feature b's branch forked at c0, broke add() in b1, then took the
        # main branch (feature a, merged meanwhile) by a merge before it fast-forwarded. The old bisect blamed feature a.
        repo2 = tempfile.mkdtemp(prefix="triage-probe-selftest-merge-")
        made.append(repo2)
        try:
            g = lambda *a: subprocess.run(["git", "-C", repo2] + list(a), check=True, env=env, capture_output=True)
            subprocess.run(["git", "init", "-q", "-b", "main", repo2], check=True)
            def put(path, body, msg):
                with open(os.path.join(repo2, path), "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(body)
                g("add", "-A"); g("commit", "-qm", msg)
                return git(repo2, "rev-parse", "HEAD")
            m0 = put("calc.py", "def add(a, b):\n    return a + b\n", "base")
            g("checkout", "-qb", "feat/b")
            put("calc.py", "def add(a, b):\n    return a + b + 1\n", "feat(b): tidy add")
            g("checkout", "-q", "main")
            ma = put("notes.txt", "a\n", "feat(a): notes")
            g("checkout", "-q", "feat/b"); g("merge", "-q", "--no-edit", "main")
            mb = git(repo2, "rev-parse", "HEAD")
            g("checkout", "-q", "main"); g("merge", "-q", "--ff-only", "feat/b")
            r = classify(repo2, m0, "HEAD", test, 2, merged=["feature-a:%s:%s" % (m0, ma), "feature-b:%s:%s" % (ma, mb)])
            expect("after a branch that took main by a merge, the regression is its feature's, not the one merged before it",
                   r["kind"] == "regression" and r.get("feature") == "feature-b" and r.get("commit") == mb)
            # The review of 3.48.0's draft: an earlier run whose feature b forked before it and took main by a merge
            # is still one line of states from its base (b's own first commit lies outside), so a commit inside
            # the run is named — here feature a's, which broke add() before b merged.
            g("checkout", "-q", "main"); mB = put("calc.py", "def add(a, b):\n    return a + b\n", "run base: add fixed")
            g("checkout", "-qb", "feat/d", m0); put("d.txt", "d\n", "feat(d): file")
            g("checkout", "-q", "main"); a1x = put("calc.py", "def add(a, b):\n    return a * b + 1\n", "feat(c): rewrite add")
            put("notes.txt", "c\n", "feat(c): notes")
            g("checkout", "-q", "feat/d"); g("merge", "-q", "--no-edit", "main"); put("d.txt", "d2\n", "feat(d): more")
            g("checkout", "-q", "main"); g("merge", "-q", "--ff-only", "feat/d"); rec = put("STATUS", "x\n", "docs: record pipeline run")
            r = classify(repo2, mB, "HEAD", test, 2, merged=["earlier-run:%s:%s" % (mB, rec)])
            expect("an earlier run with a merge from main inside it is bisected to the commit that broke it",
                   r.get("feature") == "earlier-run" and r.get("commit") == a1x and "note" not in r)
            # Two branches built side by side from the run's base, then merged: their trees are not one sequence.
            mC = put("calc.py", "def add(a, b):\n    return a + b\n", "fix add")
            g("checkout", "-qb", "feat/e"); put("e.txt", "e\n", "feat(e): file")
            g("checkout", "-q", "main"); put("calc.py", "def add(a, b):\n    return 0\n", "feat(f): break add")
            g("checkout", "-q", "feat/e"); g("merge", "-q", "--no-edit", "main"); me = git(repo2, "rev-parse", "HEAD")
            g("checkout", "-q", "main"); g("merge", "-q", "--ff-only", "feat/e")
            r = classify(repo2, mC, "HEAD", test, 2, merged=["earlier-run:%s:%s" % (mC, me)])
            expect("two branches side by side inside the stretch: the last state is named, and the note says why",
                   r.get("commit") == me and "side by side" in r.get("note", ""))
        finally:
            remove_tree(repo2)
        # The review of 3.48.0's draft, three more paths, in a repository of their own.
        repo3 = tempfile.mkdtemp(prefix="triage-probe-selftest-order-")
        made.append(repo3)
        try:
            h = lambda *a: subprocess.run(["git", "-C", repo3] + list(a), check=True, env=env, capture_output=True)
            subprocess.run(["git", "init", "-q", "-b", "main", repo3], check=True)
            def put3(path, body, msg):
                with open(os.path.join(repo3, path), "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(body)
                h("add", "-A"); h("commit", "-qm", msg)
                return git(repo3, "rev-parse", "HEAD")
            t3 = "sh -c 'if [ -f t.txt ]; then grep -q ok t.txt; else echo \"no tests ran\"; exit 5; fi'"
            q0 = put3("x.txt", "0\n", "base, before the test exists")
            q1 = put3("t.txt", "bad\n", "feat(t): add its test, failing")
            q2 = put3("x.txt", "1\n", "feat(u): other")
            r = classify(repo3, q0, "HEAD", t3, 2, merged=["feature-t:%s:%s" % (q0, q1), "feature-u:%s:%s" % (q1, q2)])
            expect("a failing test the merges added is absent on BASE, and the feature that added it is named",
                   r["kind"] == "regression" and r.get("absentOnBase") and r.get("feature") == "feature-t" and r.get("commit") == q1)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = main(["--root", repo3, "--base", q0, "--test", t3, "--merged", "feature-u:%s:%s" % (q1, q2),
                           "--merged", "feature-t:%s:%s" % (q0, q1)])
            expect("--merged out of merge order is refused, not answered wrong", rc == 2 and "merge order" in err.getvalue())
            h("checkout", "-qb", "side", q0); qs = put3("x.txt", "s\n", "side"); h("checkout", "-q", "main")
            r = classify(repo3, qs, "main", t3, 2)
            expect("a BASE the head is not built on names the head, and says why",
                   r.get("commit") == q2 and r.get("note", "").startswith("no commit lies on a path"))
        finally:
            remove_tree(repo3)
        r = classify(repo, c0, "HEAD", test, 2, merged=["feature-a:%s:%s" % (c0, a1)])
        expect("a break after every merged state (a second cycle's repair) is pinned on no feature",
               r["kind"] == "regression" and "feature" not in r and r.get("commit") == b1
               and r.get("note", "").startswith("every merged state passes"))
        r = classify(repo, a1, "HEAD", "python3 -c \"import sys; sys.exit(1)\"", 2)
        expect("a test failing before the merges too is preexisting", r["kind"] == "preexisting")
        r = classify(repo, c0, a1, test, 2)
        expect("a test passing on both is not reproduced", r["kind"] == "not-reproduced")
        expect("every temporary worktree is removed",
               git(repo, "worktree", "list").count("\n") == 0)
        # 3.36.0: a project that derives the names of its resources (a compose project, a port, a
        # database) from the basename of the directory it runs in collides with a probe running beside
        # it when every probe's trees are called t0, t1
        one, two = Trees(repo), Trees(repo)
        try:
            names = [os.path.basename(x) for x in (one.at(c0), one.at(a1), two.at(c0))]
        finally:
            one.close()
            two.close()
        expect("no two temporary worktrees share a basename, and none is a bare t<n>",
               len(set(names)) == 3 and not any(re.fullmatch(r"t\d+", n) for n in names))
        for sel in ("yarn playwright test e2e/setup-checklist.spec.ts:157", "bundle exec rspec spec/a_spec.rb:12:3",
                    "go test ./... -run x pkg/a_test.go:40", "pytest tests/A_TEST.PY:9", "rspec spec/a_spec.rb:12", "run src/a.vue:5"):
            expect("a line-number selector is refused: %s" % sel, line_selector(sel) is not None)
        for ok in ("yarn playwright test e2e/a.spec.ts -g \"renders a.ts:5\"", "jest -t 'a.js:3 works'", 
                   "FOO=a.go:5 pytest a.py::t", "curl http://x.io/a.py:8080 && pytest a.py::t", "pytest 'f.py::test[a.py:1]'",
                   "yarn playwright test e2e/a.spec.ts -g \"setup checklist\"", "python3 -m pytest tests/test_x.py::test_y",
                   "yarn vitest run a.test.ts -t name", "BASE=http://example.com:8080 pytest tests/test_x.py::t",
                   "curl 127.0.0.1:3000 && pytest a.py::b"):
            expect("a name selector is accepted: %s" % ok, line_selector(ok) is None)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = main(["--root", repo, "--base", c0, "--test", "yarn playwright test e2e/a.spec.ts:157"])
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = main(["--root", repo, "--base", c0, "--test", "python3 -c \"print('No tests found'); raise SystemExit(1)\""])
        expect("a command whose runner says it selected no test is not a failing test", rc == 2 and "selected no test" in err.getvalue())
        # A paid run: pytest was not installed, every run printed `No module named pytest`, and the probe called the test preexisting.
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = main(["--root", repo, "--base", c0, "--head", a1, "--test", "python3 -m no_such_runner_for_selftest"])
        # Review of the fix: a module the test imports, or the package above the `-m` module, that the head deleted is a
        # regression, never a missing runner.
        repo4 = tempfile.mkdtemp(prefix="triage-probe-selftest-module-")
        made.append(repo4)
        try:
            k = lambda *a: subprocess.run(["git", "-C", repo4] + list(a), check=True, env=env, capture_output=True)
            subprocess.run(["git", "init", "-q", "-b", "main", repo4], check=True)
            os.makedirs(os.path.join(repo4, "mypkg"))
            for path, body in (("mypkg/__init__.py", ""), ("mypkg/check.py", "raise SystemExit(0)\n"),
                               ("helper.py", "OK = True\n"),
                               ("test_imp.py", "import unittest\nimport helper\n\n\nclass T(unittest.TestCase):\n"
                                               "    def test_ok(self):\n        self.assertTrue(helper.OK)\n")):
                with open(os.path.join(repo4, path), "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(body)
            k("add", "-A"); k("commit", "-qm", "base")
            p0 = git(repo4, "rev-parse", "HEAD")
            k("rm", "-rq", "mypkg", "helper.py"); k("commit", "-qm", "feat(x): drop mypkg and helper")
            p1 = git(repo4, "rev-parse", "HEAD")
            def judged(cmd):
                try:
                    return classify(repo4, p0, "HEAD", cmd, 2)
                except RuntimeError as exc:  # the wrong answer this case exists for: a FAIL line, never a traceback
                    return {"kind": "error: %s" % exc}
            r = judged("python3 -B -m unittest test_imp")
            r2 = judged("python3 -m mypkg.check")
        finally:
            remove_tree(repo4)
        expect("a test command whose runner is missing is not a failing test, and never reads preexisting",
               rc == 2 and out.getvalue() == "" and "preexisting" not in err.getvalue()
               and (MISSING_RUNNER % (1, "No module named no_such_runner_for_selftest")) in err.getvalue()
               and r["kind"] == "regression" and r.get("commit") == p1)
        expect("a -m module whose package the head deleted is a regression, not a missing runner",
               r2["kind"] == "regression" and r2.get("commit") == p1)
        # WINDOWS-PORT-ADDENDUM Revision 13: the version-named shape runs as it is and is NAMED with a fixed label, so the case name is one on every Python
        for label, shape in (("cd . && python3 -m no_such_runner_for_selftest",) * 2,
                             ("python3.X -m no_such_runner_for_selftest", "python%d.%d -m no_such_runner_for_selftest" % sys.version_info[:2]),
                             ("python3 -B -m no_such_runner_for_selftest",) * 2, ("VAR=1 python3 -m no_such_runner_for_selftest",) * 2,
                             ("env python3 -m no_such_runner_for_selftest",) * 2):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = main(["--root", repo, "--base", c0, "--head", a1, "--test", shape])
            expect("a missing runner is not a failing test whatever the command's shape: %s" % label,
                   rc == 2 and out.getvalue() == "" and "preexisting" not in err.getvalue()
                   and "its runner or module is missing (exit 1: No module named no_such_runner_for_selftest)" in err.getvalue())
        # Review 2 of the fix: wrappers, joined flags, a subshell and a pipe, end to end (each of these tools exists wherever the
        # selftest runs: sh, coreutils, python3).
        for shape in ("timeout -k 5 -s TERM 60 python3 -m no_such_runner_for_selftest", "nice -n 5 python3 -m no_such_runner_for_selftest",
                      "exec python3 -m no_such_runner_for_selftest", "command python3 -m no_such_runner_for_selftest",
                      "(python3 -m no_such_runner_for_selftest)", "python3 -Bm no_such_runner_for_selftest",
                      "python3 -mno_such_runner_for_selftest", "true | python3 -m no_such_runner_for_selftest",
                      "python3 -W ignore -m no_such_runner_for_selftest"):
            name = "a missing runner is not a failing test whatever the command's shape: %s" % shape
            if shape.startswith("timeout ") and shutil.which("timeout") is None:
                print("  skip  %s (no timeout here)" % name)
                continue
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = main(["--root", repo, "--base", c0, "--head", a1, "--test", shape])
            expect(name,
                   rc == 2 and out.getvalue() == "" and "preexisting" not in err.getvalue()
                   and "its runner or module is missing (exit 1: No module named no_such_runner_for_selftest)" in err.getvalue())
        # The project runners are not installed here: their parse is judged directly, and `uv run` through a stand-in uv that
        # behaves as uv does (it runs an existing command, and exits 2 with "Failed to spawn" for a missing one).
        for shape in ("uv run --frozen python3 -m pytest", "poetry run python3 -m pytest", "pipenv run python3 -m pytest",
                      "pdm run python3 -m pytest", "hatch run --quiet python3 -m pytest"):
            expect("the module behind a project runner is read: %s" % shape, command_runs(shape)[0] == {"pytest"})
        fake = tempfile.mkdtemp(prefix="triage-probe-selftest-uv-")
        made.append(fake)
        try:
            uv = os.path.join(fake, "uv")
            with open(uv, "w", encoding="utf-8", newline="\n") as fh:
                fh.write("#!/bin/sh\nshift\nwhile [ \"${1#--}\" != \"$1\" ]; do shift; done\n"
                         "command -v \"$1\" >/dev/null 2>&1 && exec \"$@\"\n"
                         "echo \"error: Failed to spawn: \\`$1\\`\" >&2\nexit 2\n")
            os.chmod(uv, 0o755)
            ufake, uvx = fake.replace(os.sep, "/"), uv.replace(os.sep, "/")  # addendum D.5: the path as Git's sh reads it
            for shape, said in (("%s run --frozen no_such_pytest_for_selftest -q" % uvx, "exit 2: error: Failed to spawn"),
                                ("%s run --frozen python3 -m no_such_runner_for_selftest" % uvx,
                                 "exit 1: No module named no_such_runner_for_selftest")):
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    rc = main(["--root", repo, "--base", c0, "--head", a1, "--test", shape.replace(uvx, '"%s"' % uvx, 1)])
                expect("a missing runner behind uv run is not a failing test: %s" % shape.replace(ufake, "<dir>"),
                       rc == 2 and out.getvalue() == "" and "preexisting" not in err.getvalue() and said in err.getvalue())
        finally:
            remove_tree(fake)
        if not sdrlib.posix_only("/bin/sh", "a command the shell cannot start (exit 127) is not a failing test"):  # addendum Revision 11 (1)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = main(["--root", repo, "--base", c0, "--head", a1, "--test", "no_such_runner_for_selftest -q"])
            expect("a command the shell cannot start (exit 127) is not a failing test",
                   rc == 2 and out.getvalue() == "" and "its runner or module is missing (exit 127: " in err.getvalue())
        # Addendum Revision 11 (2): `cd . &&` is a form R4.5 does not check, so the shell's 127 is read on every system.
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = main(["--root", repo, "--base", c0, "--head", a1, "--test", "cd . && no_such_runner_for_selftest -q"])
        expect("a command the shell cannot start after `cd . &&` (exit 127) is not a failing test, on every system",
               rc == 2 and out.getvalue() == "" and "its runner or module is missing (exit 127: " in err.getvalue())
        # Addendum Revision 11 (3): on native Windows the first-word check refuses the bare word before the shell runs it.
        missing = "a command whose first word the gate shell cannot find is exit 2 gate-command-missing (native Windows)"
        if not sdrlib.windows_only("first-word check R4.5", missing):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = main(["--root", repo, "--base", c0, "--head", a1, "--test", "no_such_runner_for_selftest -q"])
            expect(missing, rc == 2 and out.getvalue() == "" and err.getvalue().startswith("gate-command-missing"))
        expect("a passing run that prints `No module named` for its own -m module is no error",
               runner_missing("python3 -m pytest", 0, "No module named pytest") is None
               and runner_missing("python3 -m pytest", 1, "No module named pytest") == "No module named pytest")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = main(["--root", repo, "--base", c0, "--test", "yarn playwright test e2e/a.spec.ts:157"])
        expect("the probe refuses a line-number command before running anything", rc == 2 and "line" in err.getvalue())
        # on native Windows git writes object files read-only and rmtree cannot delete them; a patched os.unlink that
        # refuses a file without the write bit makes this system behave the same way.
        real_unlink = os.unlink
        rm1 = tempfile.mkdtemp(prefix="triage-probe-selftest-rm-")
        made.append(rm1)
        os.mkdir(os.path.join(rm1, "sub"))
        ro = os.path.join(rm1, "sub", "ro.txt")
        with open(ro, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("read-only\n")
        os.chmod(ro, stat.S_IREAD)

        def guarded(path, *, dir_fd=None):
            if not os.stat(path, dir_fd=dir_fd, follow_symlinks=False).st_mode & stat.S_IWRITE:
                raise PermissionError(13, "read-only", path)
            return real_unlink(path, dir_fd=dir_fd)
        removed = False
        os.unlink = guarded
        try:
            removed = remove_tree(rm1) and not os.path.lexists(rm1)
        finally:
            os.unlink = real_unlink
            if os.path.lexists(rm1):  # a red run (or the plant) leaves no tree behind either
                remove_tree(rm1)
        expect("the tree remover makes a read-only file writable and removes the whole tree", removed)
        rm2 = tempfile.mkdtemp(prefix="triage-probe-selftest-rm2-")
        made.append(rm2)
        with open(os.path.join(rm2, "stuck.txt"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("stuck\n")

        def refuse(path, *, dir_fd=None):
            if os.path.basename(path) == "stuck.txt":
                raise PermissionError(13, "refused by the selftest", path)
            return real_unlink(path, dir_fd=dir_fd)
        kept, err = None, io.StringIO()
        os.unlink = refuse
        try:
            with contextlib.redirect_stderr(err):
                kept = remove_tree(rm2)
        finally:
            os.unlink = real_unlink
        gone = remove_tree(rm2) and not os.path.lexists(rm2)
        expect("a tree the remover cannot remove is named on stderr, never silent",
               kept is False and "triage-probe: could not remove " in err.getvalue() and rm2 in err.getvalue()
               and "refused by the selftest" in err.getvalue() and gone)
    finally:
        remove_tree(repo)
        if shims is not None:
            os.environ["PATH"] = path0
            remove_tree(shims)
    expect("no triage-probe-selftest folder is left in TMP", not [d for d in made if os.path.lexists(d)])
    print("\n%d failed%s" % (len(failures), sdrlib.not_run_suffix()))
    return 1 if failures else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root")
    ap.add_argument("--base", help="the main branch's commit before the merges being judged")
    ap.add_argument("--head", default="HEAD")
    ap.add_argument("--test", help="one command that runs the failing test and exits non-zero on failure")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--setup", default="", help="run in each temporary worktree first (pipeline.json setup)")
    ap.add_argument("--merged", action="append", default=[], help="<feature>:<before>:<after>, repeatable, in merge order")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        with sdrlib.git_isolation():  # the selftest's repositories are its own, whatever the caller's GIT_* and TMPDIR are
            return selftest()
    sdrlib.scrub_git_environ()  # a hook's GIT_DIR or GIT_INDEX_FILE is no reason to read another repository
    if not (a.root and a.base and a.test):
        print("give --root, --base and --test", file=sys.stderr)
        return 2
    sel = line_selector(a.test)
    if sel:
        print("the test command selects by file and line (%s): a line moves when anyone adds one above it and "
              "the command then runs no test. Select by name: a pytest node id (file.py::test_name), "
              "--grep/-g for Playwright, -t for jest and vitest" % sel.group(0), file=sys.stderr)
        return 2
    try:
        print(json.dumps(classify(os.path.abspath(a.root), a.base, a.head, a.test, max(1, a.runs), a.setup, a.merged)))
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 2
    except sdrlib.SdrExit as e:  # sdrlib's Cannot (the gate shell, the test's first word on native Windows) is not a RuntimeError
        print(e.message, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
