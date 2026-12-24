#!/usr/bin/env python3
"""Write the sub-agent definitions a roadmap loop dispatches, into the project.

Why this exists: a loop that coordinates — each feature built by a fresh builder
and checked by a fresh verifier — spends the user's quota in those sub-agents,
and how much depends on two settings the prompt text cannot carry. Claude Code
reads a sub-agent's model and reasoning effort from the frontmatter of
`.claude/agents/<name>.md` ("Effort level when this subagent is active. Overrides
the session effort level", code.claude.com/docs/en/sub-agents); there is no
per-call effort. So the loop names an agent type, and this writes the types.

Three definitions, each carrying the context budget in its own body so no
dispatching prompt has to repeat it:

  roadmap-builder-a   effort medium   a risk-tier A feature (its own file, so its
                                      effort can be raised alone)
  roadmap-builder     effort medium   tiers B and C
  roadmap-verifier    effort medium   the judge: a feature its builder did not verify

`model: inherit` everywhere: a cheaper model is the user's call, not this
script's. Medium is a starting point, not a measured optimum — measure-agents.py
shows what a run cost. A loop cannot raise the effort of one attempt, as the
pipeline can when a project switches its `effort.retry` on: for work that keeps being refused, the user edits
`effort:` in the agent's file (it is then theirs, and left alone here) and starts
a new session, which is when Claude Code reads it.

Never overwrites a file that differs from what it would write: an edited agent is
the user's. A file identical to the template is left alone.

    python3 write-agents.py --root <project-root>          # write what is missing
    python3 write-agents.py --root <project-root> --check  # report, write nothing
    python3 write-agents.py --selftest

Exit codes: 0 written or already current, 1 a differing file was left alone (or
--selftest failed), 2 usage (or, on native Windows, an agent file spelled in another
case on disk: `windows-case`).
"""

import argparse
import errno
import os
import re
import shutil
import stat
import sys
import tempfile

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):  # pragma: no cover - pre-3.7 or a pipe
        pass

BUDGET = """Keep your context small: every turn you take re-reads all of it.
- Read the part of a file you need (offset and limit); grep for a symbol instead of reading a directory.
- Send long command output to a file and read back only the lines that matter; never paste a whole test log or diff.
- While you work, run only the tests related to what you touched; leave full gates to the skill's own cadence.
- Never re-read a file you already read unless it changed since.
- After two failed attempts at the same thing, write in one sentence the invariant the failures share before changing code."""

BUILDER_BODY = """You build ONE feature of this project's roadmap, exactly as the prompt that dispatched you says, and nothing else.

{budget}

Do not write the verification report: a separate verifier does. Reply with one line — the feature, its last commit, and anything you refused to do.
"""

VERIFIER_BODY = """You verify ONE feature you did not build, exactly as the prompt that dispatched you says, following the procedure it names (`references/verifier.md` of the roadmap skill). You write the report; you change no code.

{budget}

Reply with one line — the feature, the verdict you wrote, and the report's path.
"""

AGENTS = {
    "roadmap-builder-a": ("Builds one risk-tier A roadmap feature when a spec-driven-roadmap loop prompt dispatches it by name. Not for general use.",
                          "medium", BUILDER_BODY),
    "roadmap-builder": ("Builds one risk-tier B or C roadmap feature when a spec-driven-roadmap loop prompt dispatches it by name. Not for general use.",
                        "medium", BUILDER_BODY),
    "roadmap-verifier": ("Verifies one roadmap feature it did not build, when a spec-driven-roadmap loop prompt dispatches it by name. Not for general use.",
                         "medium", VERIFIER_BODY),
}


def render(name):
    desc, effort, body = AGENTS[name]
    return ("---\nname: %s\ndescription: %s\nmodel: inherit\neffort: %s\n---\n\n%s"
            % (name, desc, effort, body.format(budget=BUDGET)))


def is_link(path):
    """sdrlib.is_link, inline (this script imports no sdrlib at run time): a symbolic link and, on native Windows, any reparse point (a
    junction too, which os.path.islink does not see). A path that cannot be read is False, as os.path.islink answers."""
    try:
        st = os.lstat(path)
    except (OSError, ValueError):
        return False
    if os.name == "nt":
        return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 0x400)  # FILE_ATTRIBUTE_REPARSE_POINT
    return stat.S_ISLNK(st.st_mode)


def open_no_follow(path, flags, mode):
    """os.open(path, flags | O_NOFOLLOW, mode) for a write-only open (O_WRONLY, with O_CREAT, O_EXCL or O_APPEND): a link at the name is never
    followed. Native Windows has no O_NOFOLLOW (its os.open goes through a link, and an O_EXCL create through a dangling one makes the link's
    target), so there the name is opened with CreateFileW and FILE_FLAG_OPEN_REPARSE_POINT, which opens whatever stands at the name and never
    what it points to: CREATE_NEW for O_EXCL (any link there, dangling or not, is ERROR_FILE_EXISTS), OPEN_ALWAYS for O_CREAT, the handle
    becomes a descriptor (msvcrt.open_osfhandle), and a descriptor that holds a reparse point (a symbolic link; a junction cannot be opened
    as a file and is refused by the open) is closed and refused with OSError ELOOP. The check is on the open handle, so no link put at the
    name in between is followed. Any other flag (O_RDONLY, O_RDWR, O_TRUNC) is ValueError there, never dropped in silence. The same helper is
    inline in status-block.py (neither script imports sdrlib at run time; scripts/invariants/windows_port.py keeps the two the same code)."""
    if os.name != "nt":
        return os.open(path, flags | getattr(os, "O_NOFOLLOW", 0), mode)
    if flags & ~(os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_APPEND) or not flags & os.O_WRONLY:
        raise ValueError("open_no_follow takes O_WRONLY with O_CREAT, O_EXCL or O_APPEND only, not %#x" % flags)
    import ctypes
    import msvcrt
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    append = bool(flags & os.O_APPEND)
    access = (0x0004 if append else 0x40000000) | 0x0080  # FILE_APPEND_DATA or GENERIC_WRITE, and FILE_READ_ATTRIBUTES for the fstat
    disposition = 1 if flags & os.O_EXCL else (4 if flags & os.O_CREAT else 3)  # CREATE_NEW, OPEN_ALWAYS, OPEN_EXISTING
    handle = k32.CreateFileW(path, access, 0x1 | 0x2, None, disposition, 0x80 | 0x00200000, None)  # FILE_SHARE_READ | FILE_SHARE_WRITE (the C runtime's); FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OPEN_REPARSE_POINT
    if handle is None or handle == ctypes.c_void_p(-1).value:
        err = ctypes.get_last_error()
        raise OSError(None, ctypes.FormatError(err), path, err)  # errno from the Windows code: ERROR_FILE_EXISTS is FileExistsError
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_WRONLY | (os.O_APPEND if append else 0))
    except BaseException:
        k32.CloseHandle(handle)
        raise
    try:
        if getattr(os.fstat(fd), "st_file_attributes", 0) & 0x400:  # FILE_ATTRIBUTE_REPARSE_POINT: the open landed on a link, never on its target
            raise OSError(errno.ELOOP, "a link (a symbolic link or another reparse point) is at the name: it is not written through", path)
    except BaseException:
        os.close(fd)
        raise
    return fd


def exact_name(path, root=None):
    """sdrlib.exact_name, inline (this script imports no sdrlib at run time): on native Windows, True only when every component of
    `relpath(path, root)` is in the listing of its exactly-spelled parent (the last component only with no root, or for a path outside
    it; False when a listing fails); on POSIX True without listing."""
    if os.name != "nt":
        return True
    return name_mismatch(path, root) is None


def name_mismatch(path, root):
    """sdrlib's walk behind exact_name and case_mismatch, inline and on every system (exact_name keeps it to native Windows): None when
    each component below `root` is listed in its parent as written, else (folder, asked, on_disk) for the first that is not."""
    rel = None
    if root is not None:
        try:
            rel = os.path.relpath(path, root).replace(os.sep, "/")
        except ValueError:
            rel = None
    if rel is None or rel == "." or rel == ".." or rel.startswith("../"):
        folder, comps = os.path.dirname(path), [os.path.basename(path)]
    else:
        folder, comps = root, rel.split("/")
    for comp in comps:
        try:
            names = os.listdir(folder or ".")
        except OSError:
            return folder, comp, comp
        if comp not in names:
            return folder, comp, next((n for n in names if n.lower() == comp.lower()), comp)
        folder = os.path.join(folder, comp)
    return None


def windows_case(path, root):
    """The exit-2 line for an agent file whose name on disk is spelled in another case (addendum C.2 (b)): native Windows opens
    `Roadmap-Builder.md` when `roadmap-builder.md` is asked for, and git holds the other spelling. It names the first wrong component
    below `root`, a folder included (`.Claude` asked as `.claude`)."""
    folder, want, on_disk = name_mismatch(path, root) or (os.path.dirname(path), os.path.basename(path), os.path.basename(path))
    return "windows-case: %s is not spelled %s; Windows matches names regardless of case and git does not: type the name as it is spelled on disk, or rename it with git mv" % (
        os.path.relpath(os.path.join(folder, on_disk), root).replace(os.sep, "/"), want)


def plan(root):
    """[(name, path, state)] with state in {missing, current, differs, link}. A symbolic link at the name, dangling or not, is `link`: it is the person's
    (an agent file can be shared between projects by one), so it is never written through and never read as missing."""
    out = []
    for name in AGENTS:
        path = os.path.join(root, ".claude", "agents", name + ".md")
        if is_link(path):
            state = "link"
        elif not os.path.exists(path):
            state = "missing"
        else:
            with open(path, encoding="utf-8") as fh:
                state = "current" if fh.read() == render(name) else "differs"
        out.append((name, path, state))
    return out


def linked_dir(root):
    """The first of `.claude` and `.claude/agents` that is a symbolic link, or None: a write below a link lands wherever the link points."""
    for rel in (".claude", os.path.join(".claude", "agents")):
        if is_link(os.path.join(root, rel)):
            return rel
    return None


def write(root, check_only=False):
    linked = linked_dir(root)
    if linked and not check_only:
        print("%s is a symbolic link: nothing is written through it (the files would land wherever it points). Make it a real directory, or write the agent "
              "files there yourself" % linked, file=sys.stderr)
        return 1
    for name in AGENTS:  # addendum C.2 (b): a file judged current or differing is the one git holds, never another spelling
        path = os.path.join(root, ".claude", "agents", name + ".md")
        if os.path.lexists(path) and not exact_name(path, root):
            print(windows_case(path, root), file=sys.stderr)
            return 2
    rows, final = plan(root), []
    for name, path, state in rows:
        if state == "missing" and not check_only:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            try:  # O_EXCL: a name that appeared meanwhile, a link included (dangling or not), is never written through
                if os.name == "nt":  # no O_NOFOLLOW there, and CREATE_NEW through a dangling link makes the link's target
                    fh = os.fdopen(open_no_follow(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666), "w", encoding="utf-8", newline="\n")
                else:
                    fh = open(path, "x", encoding="utf-8", newline="\n")
                with fh:
                    fh.write(render(name))
                state = "written"
            except FileExistsError:
                state = "link" if is_link(path) else "differs"
        print("%-18s %s  (%s)" % (name, state, os.path.relpath(path, root).replace(os.sep, "/")))
        final.append((name, state))
    differs = [n for n, s in final if s == "differs"]
    links = [n for n, s in final if s == "link"]
    if differs:
        print("left alone, because they differ from the template (an edited agent is yours): "
              + ", ".join(differs), file=sys.stderr)
    if links:
        print("left alone, because they are symbolic links (a linked agent is yours, never written through, dangling or not): "
              + ", ".join(links), file=sys.stderr)
    return 1 if differs or links else 0


def selftest():
    # sdrlib, loaded by path for the selftest alone (addendum B.1, the form of test-edit-guard.py's load): the run-time path of this script
    # imports nothing, and its selftest takes posix_only, windows_only and not_run_suffix from the library (windows_port.py refuses a copy).
    import importlib.util
    sys.dont_write_bytecode = True  # the library is loaded for its helpers; no .pyc beside it
    spec = importlib.util.spec_from_file_location("sdrlib", os.path.join(os.path.dirname(os.path.abspath(__file__)), "sdrlib.py"))
    try:
        sdrlib = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sdrlib)
    except Exception as exc:  # a missing or broken library is "could not run" (exit 2), never a traceback
        sys.stderr.write("cannot import sdrlib: %s\n" % exc)
        return 2
    tmp = tempfile.mkdtemp(prefix="write-agents-selftest-")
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
    try:
        import io
        import contextlib
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc = write(tmp)
        files = sorted(os.listdir(os.path.join(tmp, ".claude", "agents")))
        expect("all three are written", rc == 0 and files == sorted(n + ".md" for n in AGENTS))
        text = open(os.path.join(tmp, ".claude", "agents", "roadmap-builder-a.md"), encoding="utf-8").read()
        expect("frontmatter opens the file", text.startswith("---\nname: roadmap-builder-a\n"))
        expect("the three agents run at medium", all(render(n).count("\neffort: ") == 1 and "\neffort: medium\n" in render(n) for n in AGENTS)
               and "\neffort: medium\n" in text)
        expect("the model is inherited, never downgraded here", "\nmodel: inherit\n" in text)
        expect("the context budget is in the body", "offset and limit" in text)
        v = open(os.path.join(tmp, ".claude", "agents", "roadmap-verifier.md"), encoding="utf-8").read()
        expect("the verifier changes no code", "you change no code" in v)
        expect("the verifier body names verifier.md", "references/verifier.md" in v)
        # a reference an agent names must be a file of the skill this script ships in
        refs_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "references")
        named = sorted({m for n in AGENTS for m in re.findall(r"references/([\w.-]+\.md)", render(n))})
        expect("every references/<file> an agent names is a file of this skill, and the verifier names exactly verifier.md",
               named == ["verifier.md"] and all(os.path.isfile(os.path.join(refs_dir, f)) for f in named))
        edited = os.path.join(tmp, ".claude", "agents", "roadmap-builder.md")
        with open(edited, "a", encoding="utf-8", newline="\n") as fh:
            fh.write("\nmy own note\n")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc = write(tmp)
        expect("an edited agent is never overwritten", rc == 1 and "my own note" in open(edited, encoding="utf-8").read())
        os.remove(edited)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc = write(tmp, check_only=True)
        expect("--check writes nothing", not os.path.exists(edited))

        # review of manager mode (R4, MINOR-2): a dangling link at an agent's name was read as "missing" and written through. `outside` stands for anything else on the machine.
        outside = os.path.join(tmp, "outside")
        os.makedirs(outside)

        def quiet(root, **kw):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as _e:
                return write(root, **kw)

        def fresh(name):
            root = os.path.join(tmp, name)
            os.makedirs(os.path.join(root, ".claude", "agents"))
            return root, os.path.join(root, ".claude", "agents")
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
        victim = os.path.join(outside, "victim.txt")
        root2, agents2 = fresh("dangling")
        name = ("a dangling link at an agent's name is left alone: nothing is created where it points, it is still a link, the other two are written, "
                "exit 1")
        dangling = link_or_not_run(victim, os.path.join(agents2, "roadmap-builder.md"), name)
        if dangling:
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                rc = write(root2)
            expect("a dangling link at an agent's name is left alone: nothing is created where it points, it is still a link, the other two are written, exit 1",
                   rc == 1 and not os.path.exists(victim) and is_link(os.path.join(agents2, "roadmap-builder.md")) and not os.path.exists(os.path.join(agents2, "roadmap-builder.md"))
                   and sorted(os.listdir(agents2)) == ["roadmap-builder-a.md", "roadmap-builder.md", "roadmap-verifier.md"] and "symbolic links" in err.getvalue() and "roadmap-builder" in err.getvalue())
        root3, agents3 = fresh("linked-file")
        other = os.path.join(outside, "shared.md")
        with open(other, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("shared by hand\n")
        name = "a link to a file is never written through whatever the file holds, and is reported as a link, not as `current`"
        if link_or_not_run(other, os.path.join(agents3, "roadmap-verifier.md"), name):
            os.symlink(os.path.join(agents2, "roadmap-builder-a.md"), os.path.join(agents3, "roadmap-builder-a.md"))  # a link to a file that holds the template: still a link
            rc = quiet(root3)
            expect("a link to a file is never written through whatever the file holds, and is reported as a link, not as `current`",
                   rc == 1 and open(other, encoding="utf-8").read() == "shared by hand\n" and all(is_link(os.path.join(agents3, n)) for n in ("roadmap-verifier.md", "roadmap-builder-a.md"))
                   and [r[2] for r in plan(root3)] == ["link", "missing" if not os.path.exists(os.path.join(agents3, "roadmap-builder.md")) else "current", "link"])
        for what, rel in (("`.claude/agents`", os.path.join(".claude", "agents")), ("`.claude`", ".claude")):
            root4 = os.path.join(tmp, "dirlink-" + str(len(rel)))
            real_dir = os.path.join(outside, "real-" + str(len(rel)))
            os.makedirs(real_dir)
            os.makedirs(os.path.dirname(os.path.join(root4, rel)) if rel != ".claude" else root4)
            if not link_or_not_run(real_dir, os.path.join(root4, rel), "%s being a symbolic link writes nothing through it (exit 1)" % what):
                continue
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                rc = write(root4)
            expect("%s being a symbolic link writes nothing through it (exit 1)" % what, rc == 1 and os.listdir(real_dir) == [] and "symbolic link" in err.getvalue())
        # addendum D.4 (d): each directory link gets a junction twin (no privilege needed); a junction exists only on native Windows
        for rel, name in ((os.path.join(".claude", "agents"), "a junction at .claude/agents is never written through, exit 1"),
                          (".claude", "a junction at .claude is never written through")):
            if sdrlib.windows_only("junction", name):
                continue
            root6 = os.path.join(tmp, "junction-" + str(len(rel)))
            real_dir = os.path.join(outside, "junction-real-" + str(len(rel)))
            os.makedirs(real_dir)
            os.makedirs(os.path.dirname(os.path.join(root6, rel)) if rel != ".claude" else root6)
            sdrlib.junction(os.path.join(root6, rel), real_dir)
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                rc = write(root6)
            expect(name, rc == 1 and os.listdir(real_dir) == [] and "symbolic link" in err.getvalue() and is_link(os.path.join(root6, rel)))
        root5, agents5 = fresh("race")
        if link_or_not_run(victim, os.path.join(agents5, "roadmap-builder.md"), "a link that appears between the plan and the write is not written through either (O_EXCL)"):
            saved_plan = plan
            globals()["plan"] = lambda r: [(n, os.path.join(r, ".claude", "agents", n + ".md"), "missing") for n in AGENTS]  # the name appeared after the plan was made
            try:
                err = io.StringIO()
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                    rc = write(root5)
            finally:
                globals()["plan"] = saved_plan
            expect("a link that appears between the plan and the write is not written through either (O_EXCL)", rc == 1 and not os.path.exists(victim) and "symbolic links" in err.getvalue())
        if dangling or not sdrlib.posix_only("symlink privilege", "--check with a link in the way writes nothing and exits 1"):
            rc = quiet(root2, check_only=True)
            expect("--check with a link in the way writes nothing and exits 1", rc == 1 and not os.path.exists(victim))
        # #41: the walk behind exact_name judges every folder below the root, not the file alone. Every OS: a listing that ignores case,
        # as native Windows answers, stands in for the file system.
        root7 = os.path.realpath(os.path.join(tmp, "walk"))
        os.makedirs(os.path.join(root7, ".claude", "Agents"))
        with open(os.path.join(root7, ".claude", "Agents", "roadmap-builder.md"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(render("roadmap-builder"))
        real_listdir = os.listdir
        locked = set()   # folders whose listing is refused (a permission error)

        def folded(path):
            """os.listdir of a path below root7 with each component below root7 looked up regardless of case."""
            if os.path.abspath(path) in locked:
                raise PermissionError(path)
            rel, here = os.path.relpath(path, root7).replace(os.sep, "/"), root7
            for comp in ([] if rel == "." else rel.split("/")):
                names = real_listdir(here)
                hit = comp if comp in names else next((n for n in names if n.lower() == comp.lower()), None)
                if hit is None:
                    raise FileNotFoundError(path)
                here = os.path.join(here, hit)
            return real_listdir(here)
        asked = os.path.join(root7, ".claude", "agents", "roadmap-builder.md")
        os.listdir = folded
        try:
            walked = (name_mismatch(asked, root7), name_mismatch(os.path.join(root7, ".claude", "Agents", "roadmap-builder.md"), root7),
                      name_mismatch(asked, None), windows_case(asked, root7))
            locked.add(os.path.join(root7, ".claude"))
            refused = name_mismatch(os.path.join(root7, ".claude", "Agents", "roadmap-builder.md"), root7)
        finally:
            os.listdir = real_listdir
        expect("the walk names a folder spelled in another case below the root, the exact path passes, and with no root only the file is judged "
               "(a listing that ignores case, as on Windows)",
               walked[0] == (os.path.join(root7, ".claude"), "agents", "Agents") and walked[1] is None and walked[2] is None
               and walked[3].startswith("windows-case: .claude/Agents is not spelled agents; "))
        expect("the walk names a folder whose listing is refused, never passes it (a listing that ignores case, as on Windows)",
               refused == (os.path.join(root7, ".claude"), "Agents", "Agents"))
        name = "an agent file under a folder spelled in another case is exit 2 windows-case naming the folder, and nothing is written"
        if not sdrlib.windows_only("case-sensitive file system", name):
            root8 = os.path.join(tmp, "folder-case")
            os.makedirs(os.path.join(root8, ".claude", "Agents"))
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                with open(os.path.join(root8, ".claude", "Agents", "roadmap-builder.md"), "w", encoding="utf-8", newline="\n") as fh:
                    fh.write("mine\n")
                rc = write(root8)
            expect(name, rc == 2 and "windows-case: .claude/Agents is not spelled agents; " in err.getvalue()
                   and sorted(os.listdir(os.path.join(root8, ".claude", "Agents"))) == ["roadmap-builder.md"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n%d failed%s" % (len(failures), sdrlib.not_run_suffix()))  # addendum B.1a item 5
    return 1 if failures else 0


def main(argv=None):
    if os.name == "nt":  # sdrlib's import-time line, inline: this script imports no sdrlib (UTF-8 on a Windows pipe, a lone surrogate as \udcff)
        for _stream in (sys.stdout, sys.stderr):
            try:
                _stream.reconfigure(encoding="utf-8", errors="backslashreplace")
            except (AttributeError, ValueError):  # a redirected stream (a selftest's StringIO) has no reconfigure
                pass
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", help="the project root")
    ap.add_argument("--check", action="store_true", help="report what would be written, write nothing")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    if not args.root or not os.path.isdir(args.root):
        print("give --root <project-root>", file=sys.stderr)
        return 2
    return write(os.path.abspath(args.root), args.check)


if __name__ == "__main__":
    sys.exit(main())
