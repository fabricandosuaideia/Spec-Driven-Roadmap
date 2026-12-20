#!/usr/bin/env python3
"""Record that the project's batch barrier passed on one commit of the main branch.

Why this exists: a run that stops inside its barrier leaves merges no green barrier proved, and the
next run must not build on top of them. plan-pipeline.py reads the commit recorded here to know
whether the barrier is owed. The barrier agent runs this on a green exit, and it is a script of its
own — not a flag of plan-pipeline.py — because the Workflow harness relays the request that launched
the run to every agent, and that request says to run plan-pipeline.py: a role told to run it too
cannot be told from one obeying the relay.

    python3 record-barrier.py --root <project> --sha <commit the barrier ran on>
    python3 record-barrier.py --selftest

The record lives inside the git directory (no commit, no HEAD moved, shared by every worktree). It
refuses a commit the main branch (`mainBranch` in docs/process/pipeline.json, default main) does not
contain. Exit codes: 0 recorded, 1 refused or --selftest failed, 2 usage, a record that could not be written or synced or a
pipeline.json that could not be read (one line; the barrier stays owed unless the record was already in place), or, on native
Windows, a pipeline.json spelled in another case on disk (`windows-case`). A limit: a pipeline.json that is valid JSON but not an
object is not handled here.
"""

import argparse
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))


def _plan():
    spec = importlib.util.spec_from_file_location("plan_pipeline", os.path.join(HERE, "plan-pipeline.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class WindowsCase(Exception):
    """Exit 2 (addendum C.2 (b)): pipeline.json is spelled in another case on disk, which only native Windows answers to. Not a
    RuntimeError, so main's refusal (exit 1) never takes it."""


class CouldNotRead(Exception):
    """Exit 2: docs/process/pipeline.json could not be read or parsed. Not a RuntimeError, so main's refusal (exit 1) never takes it."""


def record(root, sha):
    plan = _plan()
    cfg_path = os.path.join(root, plan.CONFIG)
    if os.path.lexists(cfg_path) and not plan.sdrlib.exact_name(cfg_path, root):  # addendum C.2 (b): its mainBranch decides the barrier's branch
        raise WindowsCase(plan.windows_case(cfg_path, root))
    cfg = {}
    if os.path.isfile(cfg_path):
        try:
            with open(cfg_path, encoding="utf-8") as fh:
                cfg = json.load(fh)
        except (OSError, ValueError, RecursionError) as exc:  # could not read is exit 2, never a traceback with the refusal's exit 1
            raise CouldNotRead("record-barrier: could not read %s: %s" % (plan.CONFIG_GIT, exc))
    return plan.record_barrier(root, cfg.get("mainBranch") or "main", sha)


def selftest(sdrlib):
    """`sdrlib` is the one instance main() loaded through plan-pipeline (addendum B.1): every helper call goes through it."""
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
    made = []  # every directory this selftest makes with mkdtemp; none may be left at its end (never a glob of the temporary folder)
    repo = tempfile.mkdtemp(prefix="record-barrier-selftest-")
    made.append(repo)
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    try:
        def git(*a):
            return subprocess.run(["git", "-C", repo] + list(a), capture_output=True, text=True, env=env, check=True, encoding="utf-8").stdout.strip()
        subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)
        git("commit", "-q", "--allow-empty", "-m", "one")
        h1 = git("rev-parse", "HEAD")
        git("commit", "-q", "--allow-empty", "-m", "two")
        plan = _plan()
        expect("nothing is recorded to begin with", not os.path.isfile(plan.barrier_state_path(repo)))
        rc = main(["--root", repo, "--sha", h1])
        expect("a commit of the main branch is recorded", rc == 0 and json.load(open(plan.barrier_state_path(repo), encoding="utf-8"))["sha"] == h1)
        orphan = git("commit-tree", "-m", "orphan", git("rev-parse", "HEAD^{tree}"))
        rc = main(["--root", repo, "--sha", orphan])
        expect("a commit the main branch does not contain is refused, and the old record stands",
               rc == 1 and json.load(open(plan.barrier_state_path(repo), encoding="utf-8"))["sha"] == h1)
        expect("a name that is no commit is refused", main(["--root", repo, "--sha", "nope"]) == 1)
        expect("the record is no tracked file", git("status", "--porcelain") == "")
        # review of manager mode (R4, MINOR-1): the write went to a fixed `<record>.tmp` and followed a link planted at that name. A sentinel in a directory of its own
        # stands for "anything else on the machine": nothing may write to it.
        sentinel_dir = tempfile.mkdtemp(prefix="record-barrier-sentinel-")
        made.append(sentinel_dir)
        try:
            sentinel = os.path.join(sentinel_dir, "victim.txt")
            with open(sentinel, "w", encoding="utf-8", newline="\n") as fh:
                fh.write("untouched\n")
            seen = hashlib.sha256(open(sentinel, "rb").read()).hexdigest()
            record = plan.barrier_state_path(repo)
            gitdir = os.path.dirname(record)
            fixed_tmp = record + ".tmp"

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
            planted = link_or_not_run(sentinel, fixed_tmp, "a link planted at the old fixed temporary name is not written through: the sentinel is unchanged and the record is made")
            if planted:
                rc = main(["--root", repo, "--sha", h1])
                expect("a link planted at the old fixed temporary name is not written through: the sentinel is unchanged and the record is made",
                       rc == 0 and hashlib.sha256(open(sentinel, "rb").read()).hexdigest() == seen and json.load(open(record, encoding="utf-8"))["sha"] == h1)
            # memo 1.2 (Permissions: only the read-only bit exists on Windows) and 2.8 (declared): the owner-only bits cannot be read there
            if not sdrlib.posix_only("POSIX permission bits", "the record is a regular file readable by its owner only, and no temporary file is left in the git directory"):
                expect("the record is a regular file readable by its owner only, and no temporary file is left in the git directory",
                       stat.S_ISREG(os.lstat(record).st_mode) and (os.lstat(record).st_mode & 0o077) == 0
                       and not [n for n in os.listdir(gitdir) if n.startswith("." + os.path.basename(record)) and n.endswith(".tmp")])
            # item 4 review F2: the portable part of the case above, on every OS
            expect("the record is a regular file and no temporary file is left in the git directory",
                   stat.S_ISREG(os.lstat(record).st_mode) and not sdrlib.is_link(record)
                   and not [n for n in os.listdir(gitdir) if n.startswith("." + os.path.basename(record)) and n.endswith(".tmp")])
            if planted:
                os.unlink(fixed_tmp)
            os.unlink(record)
            if link_or_not_run(sentinel, record, "a link at the record itself is refused (exit 1), the sentinel is unchanged and the link is still a link"):
                rc = main(["--root", repo, "--sha", h1])
                expect("a link at the record itself is refused (exit 1), the sentinel is unchanged and the link is still a link",
                       rc == 1 and hashlib.sha256(open(sentinel, "rb").read()).hexdigest() == seen and sdrlib.is_link(record))
                try:
                    plan.barrier_pending(repo, {"barrierGate": "make all"})
                    read_refused = False
                except RuntimeError as e:
                    read_refused = "symbolic link" in str(e)
                expect("and a link at the record is not read as one either", read_refused)
                os.unlink(record)
            else:
                sdrlib.posix_only("symlink privilege", "and a link at the record is not read as one either")
            rc = main(["--root", repo, "--sha", h1])
            expect("with the link gone the record is made again", rc == 0 and json.load(open(record, encoding="utf-8"))["sha"] == h1)
            exists = []
            real_open = os.open

            def watch(path, flags, *rest, **kw):
                if str(path).endswith(".tmp"):
                    exists.append((flags & os.O_EXCL, flags & getattr(os, "O_NOFOLLOW", 0)))
                return real_open(path, flags, *rest, **kw)
            os.open = watch
            try:
                main(["--root", repo, "--sha", h1])
            finally:
                os.open = real_open
            expect("the temporary file is made with O_EXCL and O_NOFOLLOW", exists and all(e and (f or not hasattr(os, "O_NOFOLLOW")) for e, f in exists))

            def run_captured():
                """main() on h1 with stderr captured: (rc, the stderr lines); an escaped exception (a traceback) is rc None."""
                err = io.StringIO()
                try:
                    with contextlib.redirect_stderr(err):
                        rc = main(["--root", repo, "--sha", h1])
                except Exception:
                    rc = None
                return rc, err.getvalue().splitlines()
            # an OSError while writing the record was a traceback with exit 1, the code of a refusal
            name = "a record that cannot be written (its path is a directory) is exit 2 with one line, no traceback, and no temporary file is left"
            os.unlink(record)
            os.mkdir(record)
            rc, lines = run_captured()
            ok = (rc == 2 and len(lines) == 1 and lines[0].startswith("record-barrier: could not write or sync the record: ") and os.path.isdir(record)
                  and not [n for n in os.listdir(gitdir) if n.startswith("." + os.path.basename(record)) and n.endswith(".tmp")])
            os.rmdir(record)
            rc_after = main(["--root", repo, "--sha", h1])
            expect(name, ok and rc_after == 0)
            # a pipeline.json that does not parse (or nests deeper than the parser's recursion limit) was a traceback with exit 1 too
            name = "a pipeline.json that cannot be read is exit 2 with one line naming it, and nothing is recorded"
            os.unlink(record)
            docs = os.path.join(repo, "docs")
            os.makedirs(os.path.join(docs, "process"))
            ok = True
            for body in ("{bad", "[" * 200000):
                with open(os.path.join(docs, "process", "pipeline.json"), "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(body)
                rc, lines = run_captured()
                ok = ok and (rc == 2 and len(lines) == 1 and lines[0].startswith("record-barrier: could not read docs/process/pipeline.json: ")
                             and not os.path.lexists(record))
            shutil.rmtree(docs)
            rc_after = main(["--root", repo, "--sha", h1])
            expect(name, ok and rc_after == 0)
            # the directory sync after the rename fails: the record is already in place, and the exit is 2 with one line all the same
            name = "a record whose directory cannot be synced after the rename is exit 2 with one line, and the record is in place"
            real_plan = _plan

            def plan_no_dir_sync():
                mod = real_plan()

                def refuse(_path):
                    raise OSError(5, "directory sync refused by the selftest")
                mod.sdrlib.fsync_dir = refuse  # this load's own library instance: nothing outside this call sees it
                return mod
            os.unlink(record)
            globals()["_plan"] = plan_no_dir_sync  # record() looks _plan up at call time
            try:
                rc, lines = run_captured()
            finally:
                globals()["_plan"] = real_plan
            ok = (rc == 2 and len(lines) == 1 and lines[0].startswith("record-barrier: could not write or sync the record: ")
                  and os.path.isfile(record) and json.load(open(record, encoding="utf-8"))["sha"] == h1)
            expect(name, ok and main(["--root", repo, "--sha", h1]) == 0)
            name = "pipeline.json under a folder spelled in another case is exit 2 windows-case naming the folder, and nothing is recorded"  # #41
            if not sdrlib.windows_only("case-sensitive file system", name):
                os.unlink(record)
                os.makedirs(os.path.join(repo, "Docs", "process"))
                with open(os.path.join(repo, "Docs", "process", "pipeline.json"), "w", encoding="utf-8", newline="\n") as fh:
                    fh.write('{"mainBranch": "main"}\n')
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    rc = main(["--root", repo, "--sha", h1])
                expect(name, rc == 2 and "windows-case: Docs is not spelled docs; " in err.getvalue() and not os.path.lexists(record))
        finally:
            sdrlib.remove_tree(sentinel_dir, "record-barrier")
    finally:
        sdrlib.remove_tree(repo, "record-barrier")
    left = [d for d in made if os.path.lexists(d)]
    expect("no record-barrier-selftest folder is left", not left)
    if left:
        print("       left behind: %s" % ", ".join(left[:3]))
    print("\n%d failed%s" % (len(failures), sdrlib.not_run_suffix()))  # addendum B.1a item 5
    return 1 if failures else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root")
    ap.add_argument("--sha", help="the main-branch commit the barrier ran on and passed")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    sdrlib = _plan().sdrlib  # plan-pipeline.py loads the library; this script takes the git isolation from it
    if a.selftest:
        with sdrlib.git_isolation():  # the selftest's repositories are its own, whatever the caller's GIT_* and TMPDIR are
            return selftest(sdrlib)
    sdrlib.scrub_git_environ()  # a hook's GIT_DIR or GIT_INDEX_FILE is no reason to record on another repository
    if not (a.root and a.sha and os.path.isdir(a.root)):
        print("give --root <project-root> and --sha <commit>", file=sys.stderr)
        return 2
    try:
        print("recorded: the barrier passed on %s" % record(os.path.abspath(a.root), a.sha)[:9], file=sys.stderr)
    except WindowsCase as e:  # addendum C.2 (b): exit 2, never the refusal below
        print(str(e), file=sys.stderr)
        return 2
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 1
    except CouldNotRead as e:  # nothing recorded, the barrier stays owed
        print(str(e), file=sys.stderr)
        return 2
    except OSError as e:  # the write failed (its temporary file removed: the barrier stays owed), or git could not start, or the
        # directory sync after the rename failed (the record is then in place); exit 2, one line, never the refusal's exit 1
        print("record-barrier: could not write or sync the record: %s" % e, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
