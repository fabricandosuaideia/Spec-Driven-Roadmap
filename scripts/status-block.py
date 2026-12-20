#!/usr/bin/env python3
"""Rewrite the seed's `## Status` block, keeping it bounded; nothing is lost.

Why this exists: `## Status` is the block every handoff points agents at, so its
size is paid on every turn of every agent that opens it. On a real project it had
grown to 120 KB — 93% of it narrative that unattended `/loop` runs appended
("write the run's outcome into ## Status"), including `###` sub-headings. And the
seed could never shrink it: it replaced the body only up to the next heading of
ANY level, which stopped at the first `###` a run had added, so every run's
narrative survived every re-seed. A cut that has to tell a run's `###` apart from
a feature's `### <name>` entry, inside fenced code, is a rule a script does better
than prose.

Two operations. Each writes one file and the history file:

  --body FILE|-      the seed (references/seed-phase.md): replace the block's body.
                     The previous body is appended to docs/roadmap-history.md
                     first, verbatim, so nothing a run wrote is lost. The block's
                     `**Last run**:` line is carried over unless the body sets one. The new body
                     may not contain a heading — a heading inside it is exactly how
                     the old block escaped every rewrite.
  --last-run LINE    a loop run's outcome: set the block's single `**Last run**:`
     [--note FILE|-] line to LINE (one line), and append LINE plus the note — the
                     run's full account — to the history file.

The block ends at the next `#`/`##` heading, or at a `###` heading whose first
token is a feature name — listed in a docs/roadmap*.txt, or shaped like one
(`<prefix>-<kebab>`), with or without text after it (single-section roadmaps carry
their feature entries as `###` sections). Any other `###` inside is the block's
own and moves with it. Fence-aware. If the file has no `## Status`, the block is
inserted after the H1, or at the top when there is none.

A run killed between its temporary write and the rename leaves `<file>.tmp-status-block`; the next start removes it (a regular
file only: a link or a directory under that name stops the run, untouched).

The history file is a log for people. No prompt, handoff or reference ever points
an agent at it, which is what keeps its size off everyone's bill.

    python3 status-block.py docs/ROADMAP-INDEX.md --body new-status.md
    python3 status-block.py docs/ROADMAP.md --last-run "2026-09-28 - notes-list - PASS" --note run.md
    python3 status-block.py --selftest

Exit codes: 0 written, 1 refused (nothing written) or --selftest failed, 2 usage.
"""

import argparse
import datetime
import errno
import fnmatch
import glob
import os
import re
import shutil
import stat
import sys
import subprocess
import tempfile
import time

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):  # pragma: no cover - pre-3.7 or a pipe
        pass

STATUS = "## Status"
LAST_RUN = "**Last run**:"
HISTORY_NAME = "roadmap-history.md"
# references/seed-phase.md Step 7 prescribes this exact line for a delegated seed's report.
NEXT_STEP_8 = "Next: Step 8 — ask the user how to build (handover-prompt.md)"
# A `###` whose first token is a feature name, bare or followed by text (real
# roadmaps carry `### `name` — SUPERSEDED`). Feature names are `<prefix>-<kebab>`,
# so a hyphenated identifier counts even when no .txt lists it (a superseded entry
# is dropped from the .txt). The two errors are not symmetric: reading a run's
# heading as a feature leaves narrative in the block, which the next rewrite can
# still see; reading a feature as the block's own moves its entry out of the roadmap.
FEATURE_HEADING = re.compile(r"^###\s+`?([A-Za-z0-9][\w.-]*)`?(?:\s.*)?$")
KEBAB_NAME = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)+$")


def names_matching(directory, pattern):
    """sdrlib.names_matching, inline (this script imports no sdrlib): [join(directory, name)] for every name matching the shell pattern
    CASE-SENSITIVELY, as git and Linux read it (glob folds case on native Windows), with glob's hidden-name rule; [] when the directory
    cannot be listed. On POSIX it equals glob.glob(join(directory, pattern)) for a pattern with no directory part (the selftest compares)."""
    try:
        names = os.listdir(directory)
    except OSError:
        return []
    return [os.path.join(directory, n) for n in names if fnmatch.fnmatchcase(n, pattern) and (not n.startswith(".") or pattern.startswith("."))]


def feature_names(docs_dir):
    names = set()
    for path in names_matching(docs_dir, "roadmap*.txt"):
        with open(path, encoding="utf-8-sig") as fh:
            names.update(l.strip() for l in fh if l.strip() and not l.lstrip().startswith("#"))
    return names


def locate(lines, names):
    """(start, end) line indexes of the block body: start is the heading line."""
    fence, start = False, None
    for i, line in enumerate(lines):
        if line.lstrip().startswith("```"):
            fence = not fence
            continue
        if fence:
            continue
        if start is None:
            if line.rstrip() == STATUS:
                start = i
            continue
        if re.match(r"^#{1,2}\s", line):
            return start, i
        m = FEATURE_HEADING.match(line)
        if m and (m.group(1) in names or KEBAB_NAME.match(m.group(1))):
            return start, i
    return (start, len(lines)) if start is not None else (None, None)


def has_heading(text):
    fence = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fence = not fence
            continue
        if not fence and re.match(r"^#{1,6}\s", line):
            return True
    return False


TMP_SUFFIX = ".tmp-status-block"


def clear_stale_tmp(path):
    """None when the write may go on, else the refusal. A run killed between its write and its rename leaves `<file>.tmp-status-block`
    behind; the next start removes it, but only a regular file: a link or a directory under that name is not ours, is never
    followed or removed, and stops the run before anything is written."""
    tmp = path + TMP_SUFFIX
    try:
        mode = os.lstat(tmp).st_mode
    except FileNotFoundError:
        return None
    except OSError as e:
        return "refused: %s cannot be inspected (%s)" % (tmp, e)
    if not stat.S_ISREG(mode):
        return ("refused: %s exists and is not a regular file (a link or a directory): this script neither follows nor removes it; "
                "look at it, remove it yourself and run again" % tmp)
    os.remove(tmp)
    print("removed %s, left by an earlier run that was killed between its write and its rename" % tmp, file=sys.stderr)
    return None


BEFORE_OPEN = None  # a test seam: called with the temporary name just before it is created, to plant what a race would
SEEN = {}  # path -> (mtime_ns, size, inode) of the file as split_file read it: write_atomic refuses to replace a file that changed since
LOCK_WAIT_ENV = "STATUS_BLOCK_LOCK_WAIT_S"
LOCK_WAIT_S = 3.0


class LockTimeout(Exception):
    """Another run of this script holds the directory (or, on native Windows, its lock file cannot be opened without going through a link);
    nothing was written. main() answers it with exit 2 (could not act now), never exit 1."""


def link_refusal(path, history):
    """None, or the refusal, when the status file or the history is a symbolic link: replacing a link by a regular file (or appending through it)
    would change something that is not the roadmap, so nothing is written, archived or replaced. Nothing is followed and nothing is removed."""
    for what, p in (("the status file", path), ("the history file", history)):
        if is_link(p):
            return ("refused: %s %s is a symbolic link: this script neither writes through it nor replaces it by a regular file; "
                    "nothing was written. Point it at the real file, or replace the link yourself" % (what, p))
    return None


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
    inline in write-agents.py (neither script imports sdrlib at run time; scripts/invariants/windows_port.py keeps the two the same code)."""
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


class dir_lock(object):
    """A non-blocking flock on the status file's directory, retried for a short while: two runs of this script (a seed and a loop's --last-run)
    that read the same file and rename over each other lose one of the two edits, so the second one waits and then refuses (LockTimeout). On
    native Windows, where there is no fcntl, the same wait and refusal take an msvcrt lock on a file in the temporary folder named after the
    directory (sdr-status-block-<16 hex of the sha256 of its normcase'd realpath>.lock), never a file in the project, which would dirty the
    tree. Declared: two different Windows users writing one status file are not excluded from each other (their temporary folders differ);
    the changed-while-working check in write_atomic still stands behind the lock on every system."""

    def __init__(self, path):
        self.dir = os.path.dirname(os.path.abspath(path))
        self.fd = None

    def __enter__(self):
        if os.name == "nt":
            return self._win_enter()
        try:
            import fcntl
        except ImportError:
            return self
        try:
            wait = float(os.environ.get(LOCK_WAIT_ENV, LOCK_WAIT_S))
        except ValueError:
            wait = LOCK_WAIT_S
        self.fd = os.open(self.dir, os.O_RDONLY)
        end = time.monotonic() + max(wait, 0)
        while True:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError:
                if time.monotonic() >= end:
                    os.close(self.fd)
                    self.fd = None
                    raise LockTimeout("another run of this script holds %s (waited %.1f s): nothing was written; run again when it has finished" % (self.dir, wait))
                time.sleep(0.05)

    def _win_enter(self):
        """native Windows (R2.7): the lock file in the temporary folder, locked with msvcrt, waited for and refused like the flock."""
        import hashlib
        import msvcrt
        try:
            wait = float(os.environ.get(LOCK_WAIT_ENV, LOCK_WAIT_S))
        except ValueError:
            wait = LOCK_WAIT_S
        key = hashlib.sha256(os.fsencode(os.path.normcase(os.path.realpath(self.dir)))).hexdigest()[:16]
        lock = os.path.join(tempfile.gettempdir(), "sdr-status-block-%s.lock" % key)
        try:  # never through a link at the lock's name (a dangling one would make its target): write-only is enough for msvcrt.locking
            self.fd = open_no_follow(lock, os.O_WRONLY | os.O_CREAT, 0o600)
        except OSError as exc:
            raise LockTimeout("the lock file %s cannot be opened without going through a link (%s): nothing was written; remove it and run again"
                              % (lock, exc))
        end = time.monotonic() + max(wait, 0)
        while not self._win_try(msvcrt):
            if time.monotonic() >= end:
                os.close(self.fd)
                self.fd = None
                raise LockTimeout("another run of this script holds %s (waited %.1f s): nothing was written; run again when it has finished" % (self.dir, wait))
            time.sleep(0.05)
        return self

    def _win_try(self, msvcrt):
        os.lseek(self.fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(self.fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    def __exit__(self, *exc):
        if os.name == "nt" and self.fd is not None:
            import msvcrt
            os.lseek(self.fd, 0, os.SEEK_SET)
            try:
                msvcrt.locking(self.fd, msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None


def write_atomic(path, text, archive=None):
    """None when `path` now holds `text`, else the refusal. Order: the new text goes to the temporary name first (a refusal there
    leaves the history untouched), then `archive()` writes the old body to the history, then the rename. A rename that fails after
    the archive leaves one history entry for a rewrite that did not happen; a retry writes it again (a duplicate, never a loss)."""
    tmp = path + TMP_SUFFIX
    if BEFORE_OPEN:
        BEFORE_OPEN(tmp)
    # O_EXCL | O_NOFOLLOW: whatever stands at the temporary name now (a link planted since the check, dangling or not) is refused, never written through.
    try:
        fd = open_no_follow(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
    except OSError as e:
        return "refused: %s appeared or cannot be created (%s): this script does not write through it; nothing was written" % (tmp, e)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        seen = SEEN.get(path)
        if seen is not None and file_stamp(path) != seen:
            raise OSError("it changed while this script was working on it (another editor or run): re-run so that the edit is not lost")
        if archive:
            archive()
        os.replace(tmp, path)
    except OSError as e:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return "refused: %s was not rewritten (%s)" % (path, e)
    return None


def file_stamp(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size, st.st_ino)


def append_history(history, title, body):
    body = body.strip("\n")
    if not body.strip():
        return
    new = not os.path.isfile(history)
    # O_NOFOLLOW: a link planted at the history's name since the check is never written through
    fd = open_no_follow(history, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o666)
    with os.fdopen(fd, "a", encoding="utf-8", newline="\n") as fh:
        if new:
            fh.write("# Roadmap history\n\n_Written by status-block.py. Old `## Status` bodies and "
                     "each run's account, newest last. A log for people: no prompt points an agent here._\n")
        fh.write("\n## %s\n\n%s\n" % (title, body))


def now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


def split_file(path, names):
    SEEN[path] = file_stamp(path)
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    lines = text.split("\n")
    start, end = locate(lines, names)
    if start is None:
        h1 = next((i for i, l in enumerate(lines) if re.match(r"^#\s", l)), None)
        at = h1 + 1 if h1 is not None else 0
        lines[at:at] = ([""] if h1 is not None else []) + [STATUS, ""]
        start, end = at + (1 if h1 is not None else 0), at + (3 if h1 is not None else 2)
    return lines, start, end


def replace_body(path, body, history):
    if has_heading(body):
        return "refused: the new body contains a heading, which is how a block escapes every rewrite"
    linked = link_refusal(path, history)
    if linked:
        return linked
    stale = clear_stale_tmp(path)
    if stale:
        return stale
    names = feature_names(os.path.dirname(path))
    lines, start, end = split_file(path, names)
    old = "\n".join(lines[start + 1:end])
    new = [""] + body.strip("\n").split("\n") + [""]
    # The last run's one line is the loop's, not the seed's: carry it over unless
    # the new body sets its own.
    carried = next((l for l in lines[start + 1:end] if l.startswith(LAST_RUN)), None)
    if carried and not any(l.startswith(LAST_RUN) for l in new):
        new[-1:-1] = ["", carried]
    lines[start + 1:end] = new
    return write_atomic(path, "\n".join(lines),
                        lambda: append_history(history, "%s - `## Status` as it stood before this rewrite" % now(), old))


def set_last_run(path, line, note, history):
    if "\n" in line.strip():
        return "refused: --last-run takes one line; put the account in --note"
    linked = link_refusal(path, history)
    if linked:
        return linked
    stale = clear_stale_tmp(path)
    if stale:
        return stale
    names = feature_names(os.path.dirname(path))
    lines, start, end = split_file(path, names)
    body = lines[start + 1:end]
    entry = "%s %s" % (LAST_RUN, line.strip())
    idx = next((i for i, l in enumerate(body) if l.startswith(LAST_RUN)), None)
    if idx is None:
        while body and not body[-1].strip():
            body.pop()
        body += ["", entry, ""]
    else:
        body[idx] = entry
    lines[start + 1:end] = body
    return write_atomic(path, "\n".join(lines),
                        lambda: append_history(history, "%s - run: %s" % (now(), line.strip()), note or "(no account given)"))


# --------------------------------------------------------------------------- selftest

BLOATED = """# Notes Roadmap

## Status

_Backlog position. Regenerated by spec-driven-roadmap v3.20.0 on 2026-09-01._

- `docs/ROADMAP.md` - IN PROGRESS (1/2)

Execucao autonoma do /loop, um paragrafo inteiro que ninguem pediu.

### Encerramento - 2026-09-02

Mais narrativa de uma execucao.

```
### notes-list
```

## Cross-Cutting Decisions

| Theme | State |
|---|---|

## Execution Order

### notes-create

- **objective** - create.

### notes-list

- **objective** - list.
"""

SUPERSEDED_NEXT = """# Notes Roadmap

## Status

old status line

### `notes-old` — SUPERSEDED (2026-08-07)

- **objective** - replaced by notes-list.
"""

SINGLE_NO_CONTAINER = """# Notes Roadmap

## Status

old status line

### notes-create

- **objective** - create.
"""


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
    tmp = tempfile.mkdtemp(prefix="status-block-selftest-")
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
        docs = os.path.join(tmp, "docs")
        os.makedirs(docs)
        with open(os.path.join(docs, "roadmap.txt"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("notes-create\nnotes-list\n")
        rm = os.path.join(docs, "ROADMAP.md")
        hist = os.path.join(docs, HISTORY_NAME)
        with open(rm, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(BLOATED)
        err = replace_body(rm, "_Regenerated on 2026-09-28._\n\n**Next feature**: `notes-list`\n", hist)
        text = open(rm, encoding="utf-8").read()
        h = open(hist, encoding="utf-8").read()
        expect("the rewrite succeeds", err is None)
        expect("a run's ### sub-heading is part of the block and leaves it", "Encerramento" not in text)
        expect("a run's narrative leaves the block", "Execucao autonoma" not in text)
        expect("the new body is in place", "**Next feature**: `notes-list`" in text)
        expect("the next ## block is untouched", "## Cross-Cutting Decisions" in text and "| Theme |" in text)
        expect("feature entries survive", "- **objective** - create." in text and "- **objective** - list." in text)
        expect("the old body is kept verbatim in the history", "Encerramento" in h and "Execucao autonoma" in h)
        expect("a fenced ### inside the old block did not end it early", "```\n### notes-list\n```" in h)
        err = replace_body(rm, "fine\n### sneaky\n", hist)
        expect("a body carrying a heading is refused", err is not None)
        expect("a refused body writes nothing", "sneaky" not in open(rm, encoding="utf-8").read())

        err = set_last_run(rm, "2026-09-28 - notes-list - PASS", "the whole account", hist)
        err2 = set_last_run(rm, "2026-09-29 - notes-list - FAIL twice, stopped", "second account", hist)
        text = open(rm, encoding="utf-8").read()
        h = open(hist, encoding="utf-8").read()
        expect("last-run succeeds", err is None and err2 is None)
        expect("there is exactly one Last run line, the newest",
               text.count(LAST_RUN) == 1 and "FAIL twice" in text and "2026-09-28 - notes-list - PASS" not in text)
        expect("each run's account goes to the history", "the whole account" in h and "second account" in h)
        expect("the account never enters the block", "whole account" not in text)
        expect("a multi-line last-run is refused", set_last_run(rm, "a\nb", "", hist) is not None)
        replace_body(rm, "_Regenerated again._\n", hist)
        text = open(rm, encoding="utf-8").read()
        expect("a seed rewrite carries the Last run line over", text.count(LAST_RUN) == 1 and "FAIL twice" in text)

        with open(rm, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(SINGLE_NO_CONTAINER)
        replace_body(rm, "new status\n", hist)
        text = open(rm, encoding="utf-8").read()
        expect("a feature's bare ### entry ends the block", "### notes-create" in text and "new status" in text
               and "old status line" not in text)

        with open(rm, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(SUPERSEDED_NEXT)
        replace_body(rm, "new status\n", hist)
        text = open(rm, encoding="utf-8").read()
        expect("a superseded entry absent from the .txt still ends the block (it is never archived away)",
               "### `notes-old` — SUPERSEDED" in text and "replaced by notes-list" in text)

        with open(rm, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("# Title\n\nintro\n\n### notes-create\n\n- x\n")
        replace_body(rm, "inserted\n", hist)
        text = open(rm, encoding="utf-8").read()
        expect("a missing block is inserted after the H1",
               text.index("## Status") < text.index("intro") and "inserted" in text)


        # P-2: the three cases that prove the old second block is gone and the reminder moved to --body.
        me = os.path.abspath(__file__)

        def cli(*a):
            return subprocess.run([sys.executable, me] + list(a), capture_output=True, text=True, encoding="utf-8")
        with open(rm, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(BLOATED)
        newbody = os.path.join(tmp, "body.md")
        with open(newbody, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("_Regenerated._\n")
        no_option = "--zz-not-an-option"  # an option this parser does not have
        r = cli(rm, no_option, newbody)
        expect(no_option + " is an unrecognised option (exit 2)", r.returncode == 2 and "unrecognized arguments" in r.stderr)
        before_hist = open(hist, encoding="utf-8").read()
        r = cli(rm, "--body", newbody)
        expect("--body prints the Step 8 reminder", r.returncode == 0 and NEXT_STEP_8 in r.stdout.splitlines())
        r2 = cli(rm, "--last-run", "2026-09-30 - notes-list - PASS")
        expect("--last-run does not print the Step 8 reminder", r2.returncode == 0 and NEXT_STEP_8 not in r2.stdout)
        gained = open(hist, encoding="utf-8").read()[len(before_hist):]
        word = "Handoff"
        expect("the history file never gains a " + word + " entry", word not in gained and word not in open(hist, encoding="utf-8").read().split("\n")[2])

        # exactly one of --body and --last-run: both, or neither, is a usage error and writes nothing
        with open(rm, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(BLOATED)
        snap = (open(rm, encoding="utf-8").read(), open(hist, encoding="utf-8").read())
        r_both = cli(rm, "--body", newbody, "--last-run", "2026-10-01 - notes-list - PASS")
        r_none = cli(rm)
        expect("--body together with --last-run is a usage error (exit 2) and writes nothing",
               r_both.returncode == 2 and "exactly one" in r_both.stderr and snap == (open(rm, encoding="utf-8").read(), open(hist, encoding="utf-8").read()))
        expect("neither --body nor --last-run is a usage error (exit 2) and writes nothing",
               r_none.returncode == 2 and "exactly one" in r_none.stderr and snap == (open(rm, encoding="utf-8").read(), open(hist, encoding="utf-8").read()))

        # a run killed between the temporary write and the rename leaves `<file>.tmp-status-block`
        stale = rm + TMP_SUFFIX
        with open(stale, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("half a status file from a killed run\n")
        r = cli(rm, "--body", newbody)
        expect("a stale temporary file of this script's own pattern is removed on the next start and the run succeeds",
               r.returncode == 0 and not os.path.lexists(stale) and "removed" in r.stderr and "half a status file" not in open(rm, encoding="utf-8").read()
               and "_Regenerated._" in open(rm, encoding="utf-8").read())
        sentinel_dir = os.path.join(tmp, "sentinel")
        os.makedirs(sentinel_dir)
        sentinel = os.path.join(sentinel_dir, "victim.txt")
        with open(sentinel, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("the victim, never to change\n")
        sentinel_hash = open(sentinel, "rb").read()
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
        linkable = link_or_not_run(sentinel, stale, "a symbolic link at the temporary name is refused, never followed, written through or removed, and nothing else is written")
        snap = (open(rm, encoding="utf-8").read(), open(hist, encoding="utf-8").read())
        if linkable:
            r = cli(rm, "--body", newbody)
            r2 = cli(rm, "--last-run", "2026-10-02 - notes-list - PASS")
            expect("a symbolic link at the temporary name is refused, never followed, written through or removed, and nothing else is written",
                   r.returncode == 1 and r2.returncode == 1 and "not a regular file" in r.stderr and is_link(stale)
                   and open(sentinel, "rb").read() == sentinel_hash and snap == (open(rm, encoding="utf-8").read(), open(hist, encoding="utf-8").read()))
            os.remove(stale)
        os.makedirs(stale)
        r = cli(rm, "--body", newbody)
        expect("a directory at the temporary name is refused and left alone",
               r.returncode == 1 and os.path.isdir(stale) and snap == (open(rm, encoding="utf-8").read(), open(hist, encoding="utf-8").read()))
        os.rmdir(stale)

        # a link planted AFTER the check, between it and the open (the seam stands where a race would): refused, nothing written, no history
        global BEFORE_OPEN
        snap = (open(rm, encoding="utf-8").read(), open(hist, encoding="utf-8").read())
        name = "a link planted after the check is refused with a message, no traceback, and neither the victim, the file nor the history changes"
        if linkable or not sdrlib.posix_only("symlink privilege", name):
            BEFORE_OPEN = lambda t: os.symlink(sentinel, t)
            try:
                e1 = replace_body(rm, "raced body\n", hist)
                os.remove(stale)
                e2 = set_last_run(rm, "2026-10-03 - raced", "raced account", hist)
            finally:
                BEFORE_OPEN = None
            expect("a link planted after the check is refused with a message, no traceback, and neither the victim, the file nor the history changes",
                   e1 is not None and e2 is not None and "appeared or cannot be created" in e1 and open(sentinel, "rb").read() == sentinel_hash
                   and snap == (open(rm, encoding="utf-8").read(), open(hist, encoding="utf-8").read()))
            os.remove(stale)
        # the same race with a DANGLING link: an exclusive create that followed it (native Windows' CREATE_NEW does) would make its target
        name = "a dangling link planted at the temporary name after the check is refused, its target is never created and nothing else is written"
        if linkable or not sdrlib.posix_only("symlink privilege", name):
            ghost = os.path.join(sentinel_dir, "never-created.txt")
            snap = (open(rm, encoding="utf-8").read(), open(hist, encoding="utf-8").read())
            BEFORE_OPEN = lambda t: os.symlink(ghost, t)
            try:
                e7 = replace_body(rm, "dangling raced body\n", hist)
            finally:
                BEFORE_OPEN = None
            expect("a dangling link planted at the temporary name after the check is refused, its target is never created and nothing else is written",
                   e7 is not None and "appeared or cannot be created" in e7 and not os.path.lexists(ghost) and is_link(stale)
                   and snap == (open(rm, encoding="utf-8").read(), open(hist, encoding="utf-8").read()))
            if os.path.lexists(stale):  # a create that followed the link renamed it over the status file: no traceback on that failure
                os.remove(stale)
        # a symbolic link where the status file or the history stands: refused up front, nothing followed, nothing replaced, nothing archived
        real = os.path.join(tmp, "real-roadmap.md")
        shutil.copy(rm, real)
        linked_rm = os.path.join(docs, "LINKED.md")
        name = "a symbolic link as the status file is refused (exit 1) for --body and --last-run: still a link, the target and the history unchanged"
        if linkable or not sdrlib.posix_only("symlink privilege", name):
            os.symlink(real, linked_rm)
            snap_real, snap_hist = open(real, encoding="utf-8").read(), open(hist, encoding="utf-8").read()
            r1 = cli(linked_rm, "--body", newbody)
            r2 = cli(linked_rm, "--last-run", "2026-10-04 - linked")
            expect("a symbolic link as the status file is refused (exit 1) for --body and --last-run: still a link, the target and the history unchanged",
                   r1.returncode == 1 and r2.returncode == 1 and "symbolic link" in r1.stderr and is_link(linked_rm)
                   and open(real, encoding="utf-8").read() == snap_real and open(hist, encoding="utf-8").read() == snap_hist)
            os.remove(linked_rm)
        name = "a symbolic link as the history file is refused for both writes: the file, the link and its target are unchanged"
        if linkable or not sdrlib.posix_only("symlink privilege", name):
            saved_hist = hist + ".saved"
            os.rename(hist, saved_hist)
            os.symlink(sentinel, hist)
            snap_rm = open(rm, encoding="utf-8").read()
            r1 = cli(rm, "--body", newbody)
            r2 = cli(rm, "--last-run", "2026-10-05 - linked history", "--note", newbody)
            expect("a symbolic link as the history file is refused for both writes: the file, the link and its target are unchanged",
                   r1.returncode == 1 and r2.returncode == 1 and "history file" in r1.stderr and is_link(hist)
                   and open(sentinel, "rb").read() == sentinel_hash and open(rm, encoding="utf-8").read() == snap_rm)
            os.remove(hist)
            os.rename(saved_hist, hist)
        # a link planted at the history's name AFTER the check, before the archive: the append never follows it, the rename does not happen
        name = "a history link planted after the check is not written through and the status file is not replaced"
        if linkable or not sdrlib.posix_only("symlink privilege", name):
            BEFORE_OPEN = lambda t: (os.remove(hist), os.symlink(sentinel, hist))
            try:
                e5 = replace_body(rm, "history raced\n", hist)
            finally:
                BEFORE_OPEN = None
            expect("a history link planted after the check is not written through and the status file is not replaced",
                   e5 is not None and open(sentinel, "rb").read() == sentinel_hash and open(rm, encoding="utf-8").read() == snap_rm and not os.path.lexists(stale))
        os.remove(hist)
        with open(hist, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("# Roadmap history\n")
        # an edit between the read and the rename (another editor, a run that did not take the lock) is refused, never lost
        BEFORE_OPEN = lambda t: open(rm, "a", encoding="utf-8", newline="\n").write("an editor's line\n")
        try:
            e6 = replace_body(rm, "overwrites the editor\n", hist)
        finally:
            BEFORE_OPEN = None
        expect("a file that changed after it was read is refused and keeps the edit; no temporary file is left and nothing is archived",
               e6 is not None and "changed while" in e6 and "an editor's line" in open(rm, encoding="utf-8").read() and "overwrites the editor" not in open(rm, encoding="utf-8").read()
               and not os.path.lexists(stale) and open(hist, encoding="utf-8").read() == "# Roadmap history\n")
        # two processes: the lock of the directory
        holder = dir_lock(rm)
        holder.__enter__()
        try:
            env = dict(os.environ, **{LOCK_WAIT_ENV: "0.3"})
            snap_rm = open(rm, encoding="utf-8").read()
            t0 = time.monotonic()
            r = subprocess.run([sys.executable, me, rm, "--last-run", "2026-10-06 - held"], capture_output=True, text=True, env=env, encoding="utf-8")
            waited = time.monotonic() - t0
        finally:
            holder.__exit__(None, None, None)
        expect("a second run while another holds the directory waits, then is refused with exit 2 and writes nothing",
               r.returncode == 2 and "holds" in r.stderr and open(rm, encoding="utf-8").read() == snap_rm and waited < LOCK_WAIT_S)
        r = cli(rm, "--last-run", "2026-10-06 - after the release")
        expect("and once the first has finished the same call succeeds", r.returncode == 0 and "after the release" in open(rm, encoding="utf-8").read())
        # native Windows: the lock file in the temporary folder is opened without following a link (a dangling one would make its target)
        name = "a dangling link at the Windows lock file's name is refused with exit 2, its target is never created and nothing is written"
        if not sdrlib.windows_only("an msvcrt lock file in the temporary folder", name) and (linkable or not sdrlib.posix_only("symlink privilege", name)):
            import hashlib
            key = hashlib.sha256(os.fsencode(os.path.normcase(os.path.realpath(os.path.dirname(os.path.abspath(rm)))))).hexdigest()[:16]
            lock = os.path.join(tempfile.gettempdir(), "sdr-status-block-%s.lock" % key)
            if os.path.lexists(lock) and not is_link(lock):
                os.remove(lock)   # this selftest's own lock file, released: the link takes its name
            lock_ghost = os.path.join(sentinel_dir, "lock-never-created")
            os.symlink(lock_ghost, lock)
            snap = (open(rm, encoding="utf-8").read(), open(hist, encoding="utf-8").read())
            try:
                r = cli(rm, "--last-run", "2026-10-06 - through a linked lock")
            finally:
                linked_lock = is_link(lock)
                if linked_lock:
                    os.unlink(lock)
            expect("a dangling link at the Windows lock file's name is refused with exit 2, its target is never created and nothing is written",
                   r.returncode == 2 and "link" in r.stderr and linked_lock and not os.path.lexists(lock_ghost)
                   and snap == (open(rm, encoding="utf-8").read(), open(hist, encoding="utf-8").read()))
        # two writers at once: every --last-run lands, exactly one Last run line remains, each run's account is in the history
        procs = [subprocess.Popen([sys.executable, me, rm, "--last-run", "2026-10-07 - writer %d run %d" % (w, i), "--note", newbody],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, encoding="utf-8") for w in range(2) for i in range(4)]
        codes = [pp.wait() for pp in procs]
        for pp in procs:
            pp.stderr.close()
        expect("eight concurrent --last-run calls all succeed, leave one Last run line and archive every run",
               codes == [0] * 8 and open(rm, encoding="utf-8").read().count(LAST_RUN) == 1 and open(hist, encoding="utf-8").read().count("run: 2026-10-07 - writer") == 8)
        # a rename that fails after the temporary write: the file is as it was and the temporary file is gone
        snap = (open(rm, encoding="utf-8").read(), open(hist, encoding="utf-8").read())
        real_replace = os.replace
        os.replace = lambda a, b: (_ for _ in ()).throw(OSError("no space left"))
        try:
            e3 = replace_body(rm, "never lands\n", hist)
        finally:
            os.replace = real_replace
        expect("a rename that fails is a refusal, the file is unchanged and no temporary file is left",
               e3 is not None and "no space left" in e3 and open(rm, encoding="utf-8").read() == snap[0] and not os.path.lexists(stale))
        n0 = open(hist, encoding="utf-8").read().count("as it stood before this rewrite")
        e4 = replace_body(rm, "lands after all\n", hist)
        expect("the history entry is written before the rename, so a rewrite that lands has its old body archived",
               e4 is None and open(hist, encoding="utf-8").read().count("as it stood before this rewrite") == n0 + 1
               and "lands after all" in open(rm, encoding="utf-8").read())
        # R2.7 (amendment R1), every OS: POSIX through the flock, native Windows through the msvcrt lock
        holder = dir_lock(rm)
        holder.__enter__()
        try:
            first = set_last_run(rm, "2026-10-08 - first run", "first account", hist)
            env = dict(os.environ, **{LOCK_WAIT_ENV: "0.3"})
            t0 = time.monotonic()
            second = subprocess.run([sys.executable, me, rm, "--last-run", "2026-10-08 - second run", "--note", newbody],
                                    capture_output=True, text=True, encoding="utf-8", env=env)
            waited = time.monotonic() - t0
            held = open(rm, encoding="utf-8").read()
        finally:
            holder.__exit__(None, None, None)
        again = cli(rm, "--last-run", "2026-10-08 - second run", "--note", newbody)
        expect("two runs on one status file: the second waits, then refuses, and no edit is lost",
               first is None and second.returncode == 2 and "holds" in second.stderr and waited >= 0.3
               and "first run" in held and "second run" not in held and again.returncode == 0 and "2026-10-08 - second run" in open(rm, encoding="utf-8").read()
               and "first account" in open(hist, encoding="utf-8").read() and open(hist, encoding="utf-8").read().count("run: 2026-10-08 - second run") == 1)
        # addendum C.2, every OS: the inline names_matching (this script imports no sdrlib) against glob, and its case-sensitivity
        d = os.path.join(tmp, "names")
        os.makedirs(d)
        for n in ("roadmap-a.txt", "roadmap.txt", ".roadmap-h.txt", "notes.txt", "roadmap.md"):
            open(os.path.join(d, n), "w", encoding="utf-8", newline="\n").close()
        expect("the inline names_matching equals glob.glob on names that differ by more than case, hidden names included",
               len(names_matching(d, "roadmap*.txt")) == 2 and all(
                   sorted(os.path.basename(p) for p in names_matching(d, pat)) == sorted(os.path.basename(p) for p in glob.glob(os.path.join(d, pat)))
                   for pat in ("roadmap*.txt", ".roadmap*.txt", "*")))
        d = os.path.join(tmp, "names-case")
        os.makedirs(d)
        for n in ("ROADMAP-B.txt", "roadmap-a.txt"):
            open(os.path.join(d, n), "w", encoding="utf-8", newline="\n").close()
        expect("the inline names_matching does not take ROADMAP-B.txt for roadmap*.txt",
               [os.path.basename(p) for p in names_matching(d, "roadmap*.txt")] == ["roadmap-a.txt"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n%d failed%s" % (len(failures), sdrlib.not_run_suffix()))  # addendum B.1a item 5
    return 1 if failures else 0


def read_arg(value):
    if value is None:
        return None
    if value == "-":
        return sys.stdin.read()
    with open(value, encoding="utf-8") as fh:
        return fh.read()


def main(argv=None):
    if os.name == "nt":  # sdrlib's import-time line, inline: this script imports no sdrlib (UTF-8 on a Windows pipe, a lone surrogate as \udcff)
        for _stream in (sys.stdout, sys.stderr):
            try:
                _stream.reconfigure(encoding="utf-8", errors="backslashreplace")
            except (AttributeError, ValueError):  # a redirected stream (a selftest's StringIO) has no reconfigure
                pass
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("status_file", nargs="?", help="docs/ROADMAP-INDEX.md or docs/ROADMAP.md")
    ap.add_argument("--body", help="file holding the new body, or - for stdin")
    ap.add_argument("--last-run", help="one line: date - feature - state - reason")
    ap.add_argument("--note", help="file holding the run's full account, or - for stdin")
    ap.add_argument("--history", help="default: roadmap-history.md beside the status file")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    if not args.status_file or not os.path.isfile(args.status_file):
        print("give the file to rewrite (docs/ROADMAP-INDEX.md or docs/ROADMAP.md); %r is not a file"
              % args.status_file, file=sys.stderr)
        return 2
    if sum(bool(x) for x in (args.body, args.last_run)) != 1:
        print("give exactly one of --body or --last-run", file=sys.stderr)
        return 2
    before = os.path.getsize(args.status_file)
    history = args.history or os.path.join(os.path.dirname(os.path.abspath(args.status_file)), HISTORY_NAME)
    hist_before = os.path.getsize(history) if os.path.isfile(history) else 0
    body_text = read_arg(args.body) if args.body else None
    note_text = None if args.body else read_arg(args.note)
    try:
        with dir_lock(args.status_file):
            if args.body:
                err = replace_body(args.status_file, body_text, history)
            else:
                err = set_last_run(args.status_file, args.last_run, note_text, history)
    except LockTimeout as exc:
        print("status-block: %s" % exc, file=sys.stderr)
        return 2
    if err:
        print(err, file=sys.stderr)
        return 1
    kept = os.path.isfile(history) and os.path.getsize(history) > hist_before
    print("%s: %d -> %d bytes; %s"
          % (args.status_file, before, os.path.getsize(args.status_file),
             "previous content kept in %s" % history if kept else "there was no previous content to keep"))
    if args.body:
        # The one step a delegated seed has dropped: Steps 1-7 ran in a sub-agent,
        # its report came back, and nobody asked the user how to build. The seed's
        # write (--body) prints it; the loops' write (--last-run) does not.
        # Step 7's exit list ends the seed with no Step 8; --body cannot tell, so the second line says when it applies.
        print(NEXT_STEP_8)
        print("  only when Step 7 goes on to Step 8 (none of the exits Step 7 of seed-phase.md lists holds): the session the user "
              "is talking to asks it after Step 7's report, and a sub-agent that ran this ends its report with the line above "
              "and never answers it; at an exit of Step 7's list, neither")
    return 0


if __name__ == "__main__":
    sys.exit(main())
