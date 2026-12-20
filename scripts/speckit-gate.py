#!/usr/bin/env python3
"""speckit-gate: the completion gate for a feature built with GitHub Spec Kit. It is a read-only script: "done" is its
verdict, never an agent's own word.

    speckit-gate.py check  <feature> --root R [--main B] [--survivors blocker|minor] [--require-faults] [--tier A|B|C] [--parse-only] [--json]
    speckit-gate.py status <feature> --root R [--parse-only] [--json]
    speckit-gate.py hash   <feature> --root R
    speckit-gate.py corpus <fixtures-dir>        (maintainer: runs scripts/fixtures/speckit in process)
    speckit-gate.py --selftest [--only TEXT] [--quick] [--shard I/N]   (the real-git matrix and the planted defects; the plant table is still checked)

Exit codes: 0 the feature is done; 1 it is not done (one `refused: <key>: <detail>` line per reason, every reason, never
only the first); 2 the gate could not decide (no specs/ directory, no feature directory, no Spec Kit install, a file it
cannot read, a usage error). 2 is never a pass, and no flag turns "gated nothing" into 0. That includes `walk.features`: the
`docs/process/pipeline.json` it is read from (main's committed copy in branch mode, the checkout's under --parse-only) that is not JSON or
not an object, or a `walk` that is not an object with a list `features`, is exit 2 for EVERY feature, listed or not, because the gate cannot
tell whether this one is listed. A missing `walk` key is no walk (so is a missing file under --parse-only); frozen mode reads no walk at all.

What it reads, per feature, under `specs/<feature>/`: `spec.md`, `plan.md`, `tasks.md`, `checklists/requirements.md`,
`verification.md` (this skill's own report: one English-keyed verdict line, a criteria table read by header name),
`gate-receipt.json`. All markdown is read with its fenced blocks hidden: nothing inside a fence is data, so a template
pasted into a report counts for nothing. It never runs a project command and never writes a file.

The verdict is bound to the code. In branch mode (a feature branch) the report's `**Code hash**` is recomputed over
`merge-base(main, HEAD)..HEAD` by the kernel and a difference is `stale`; in frozen mode (on main, where later features
change the same files) the recorded range is recomputed instead, and only while its commits exist. The hash ignores ARTIFACTS only: the
markdown and the receipt of a feature (`specs/<feature>/*.md`, `checklists/*.md`, `gate-receipt.json`), the markdown under `docs/` and the
pipeline's json under `docs/process/`, the constitution (`.specify/memory/*.md`) and `.specify/feature.json`. Everything else counts as code,
including every script, template, extension and skill under `.specify/` and `.claude/` and any non-markdown file under `specs/` or `docs/`
(an unattended pipeline runs those): a commit that changes one after the verification makes the report `stale`. So the report's own commit, the
receipt's and the constitution's stay free, and a Spec Kit install or upgrade after verification makes every verified feature stale on purpose:
verify it again.

Three states are judged by what git has, not only by what is on disk. A detached HEAD at an OLDER commit of main is frozen mode too, and the files on disk are
that commit's: the gate refuses (`frozen-unverifiable`) unless `specs/<feature>/` there is the very tree main's tip has. A judged file whose INDEX entry is
not HEAD's (staged, the file on disk put back) is `artifact-uncommitted` like an edit on disk, in both modes. And `status` never says `absent` for a feature
whose `spec.md` is not in this tree while git has it at HEAD, in the index or at main's tip: it says `refused`, and when git cannot answer one of the three
(a tree object or an index it cannot read, a main branch whose pipeline.json does not read) it exits 2. A spec only a tag, another branch or a stash has is not looked for,
and a COMMIT object git cannot read at HEAD or at main's tip, like a main-branch ref that holds no object name, reads as not there (a damaged repository: the old answer).

Honest limit. The gate proves the report is complete, internally consistent, current and cites things that exist. In frozen mode
the recorded range is what is hashed, so a feature whose code a LATER commit on main deleted or reverted (`git rm src/extra.py` after the
merge) is still `done`: the gate cannot tell that from a later feature that legitimately edits, renames or removes the file, and refusing
the second to catch the first would turn every refactor into a regression of the features before it. It does
not prove an agent ran the tests: that is what the independent verifier, the receipt and the merge gate are for. A Verdict
PASS over a prose sentence that says the work is unfinished passes (a known-limit fixture documents it).
A task deleted from tasks.md is refused (task-removed) only when a commit of the judged range, or its base, held it: a list that never
reached git before the code commit is warned (tasks-unrecorded), and a builder that squashes the tasks commit into the code commit leaves
only that warning. A renumbered list reads as a removal. A builder that rewrites the tasks commit itself (amend, rebase -i) leaves nothing to
compare. Frozen mode reads the history from the report's recorded Base: a Base set after the tasks commit hides it there (branch mode reads the
merge-base, whatever the report says, and catches it). The comparison is by task id only: a task whose text is replaced under the same id
passes (the cycle forbids rewording a task).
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
import fnmatch
import functools
import hashlib
import importlib.util
import io
import json
import os
import re
import shlex
import shutil
import stat
import sys
import tempfile
import types
import unicodedata

NAME = "speckit-gate"

# Row b of the spike table (lanes/G.md Table 1): the feature directory is exactly specs/<feature>. True is the fallback
# (a numbered directory `specs/<digits>-<feature>` is accepted when exactly one matches); the self-test flips it.
NUMBERED_DIRS = False

# Keys the owner's "gate strictness" decision may move from a refusal to a WARNING. Empty by default.
WARN_ONLY = ()

SURVIVORS = ("blocker", "minor")
PARSE_ONLY_LINE = "parse-only: git-dependent checks and the install check were not run"

# The ONE list of refusal keys: {key: (mode, meaning)}. `always` keys need no git; `git` needs git (absent under
# --parse-only), `branch` and `frozen` are git and only in that mode. Everything else in this file reads this table.
REFUSALS = {
    "no-spec": ("always", "spec.md is missing in an existing feature directory"),
    "no-plan": ("always", "plan.md is missing in an existing feature directory"),
    "no-tasks": ("always", "tasks.md is missing in an existing feature directory"),
    "tasks-open": ("always", "a task line is not checked"),
    "tasks-empty": ("always", "tasks.md has no task line"),
    "markers": ("always", "a [NEEDS CLARIFICATION marker is left in spec.md or plan.md"),
    "checklist-open": ("always", "checklists/requirements.md has an open item"),
    "no-report": ("always", "verification.md is missing"),
    "fence-open": ("always", "a fenced block or an HTML comment is never closed in a file the gate reads"),
    "feature-mismatch": ("always", "the report's title does not name the feature it is filed under"),
    "section-duplicate": ("always", "the report has two Criteria, Faults or Findings sections or tables"),
    "verdict-missing": ("always", "the report has no Verdict line"),
    "verdict-duplicate": ("always", "the report has more than one Verdict line"),
    "verdict-unfilled": ("always", "the Verdict line still offers both words"),
    "verdict-invalid": ("always", "the Verdict value is neither PASS nor FAIL"),
    "verdict-fail": ("always", "the Verdict is FAIL"),
    "verifier-missing": ("always", "the report has no Verifier line"),
    "verifier-invalid": ("always", "the Verifier is neither independent nor self-verified"),
    "verifier-not-independent": ("always", "risk tier A (branch mode or --parse-only) and the Verifier is self-verified"),
    "commits-missing": ("always", "Base or Head is absent or not 7 to 40 lowercase hex"),
    "hash-malformed": ("always", "Code hash is absent or not sha256: followed by 64 lowercase hex"),
    "no-requirements": ("always", "spec.md has no FR-### requirement line"),
    "requirement-unreadable": ("always", "a list item, a heading or a table row of spec.md begins with an FR id but is not a `- **FR-###**` requirement line, so it would need no Criteria row"),
    "criteria-missing": ("always", "a requirement of spec.md has no row in the Criteria table"),
    "criteria-not-holding": ("always", "a Criteria row does not say Holds = yes"),
    "test-missing": ("always", "a Criteria row names no test"),
    "evidence-missing": ("always", "a Criteria row cites no path.ext:NN"),
    "finding-missing": ("always", "a row with Holds = no is named by no finding"),
    "finding-open": ("always", "a blocker or major finding is still open"),
    "fault-survived": ("always", "a fault the tests did not kill"),
    "faults-missing": ("always", "no Faults row where one is required: risk tier A or B (branch mode or --parse-only), or --require-faults in any mode"),
    "gate-not-recorded": ("always", "the Gate line is absent or its exit is not 0"),
    "walk-missing": ("always", "the feature is listed in walk.features of docs/process/pipeline.json (main's committed copy in branch mode, the checkout's under --parse-only) and the report has no well-formed **Walked** line"),
    "receipt-disagrees": ("always", "a gate-receipt.json that exists does not read or does not agree with the report (it is optional evidence, never a pass)"),
    "closed-unknown": ("git", "a finding's Closed is not a commit of this repository"),
    "closed-not-ancestor": ("git", "a finding's Closed commit is not an ancestor of Head, or (branch mode) is Base or older, so it is no commit of Base..Head"),
    "main-not-configured": ("git", "--main names something other than the project's configured main branch (the checked-out feature branch, a tag, a remote ref, a sha): it would turn frozen mode into a pass that proves nothing"),
    "stale": ("branch", "the code changed after it was verified"),
    "head-not-in-branch": ("branch", "the report's Head is not a commit of the checked-out branch's own range (main's own commit, an older one, or a commit of another branch)"),
    "head-before-code-change": ("branch", "the code changed between the report's Head and HEAD, so the cited lines were checked at the wrong commit"),
    "symlink-refused": ("always", "a file the gate reads, or a directory on its way, is a symbolic link: the gate reads regular files inside the repository only"),
    "evidence-dangling": ("git", "a cited path:NN does not exist at Head"),
    "dirty-tree": ("branch", "uncommitted or untracked paths that are not a feature's markdown or receipt under specs/"),
    "artifact-uncommitted": ("git", "a file the gate judged (spec.md, plan.md, tasks.md, verification.md, a checklist) is not the committed one: modified, staged, untracked or deleted since HEAD; a merge brings only what is committed"),
    "task-removed": ("git", "a task id that a committed tasks.md of the judged range, or its base, held is gone from tasks.md, and no `- Removed: T<n> \u2014 <reason>` line declares it"),
    "nothing-to-verify": ("git", "the verified change touches nothing but artifacts (the markdown and receipt of a feature, the markdown under docs/, the constitution): no code"),
    "hash-mismatch": ("frozen", "the recorded range does not hash to the recorded Code hash"),
    "frozen-unverifiable": ("frozen", "on main the report's Head is not in main's history (or the verified commits are gone): nothing proves it, and a receipt cannot; or the checkout is detached at an older commit of main whose specs/<feature>/ is not the one main's tip has"),
}

# Warnings never refuse. A key of WARN_ONLY that fires is a warning under its own key.
WARNING_WORDS = {
    "self-verified": "the PASS was read by its own builder (the disclosed degraded path)",
    "tasks-no-tests": "no task line writes a test",
    "criteria-extra": "a Criteria row names an id that spec.md does not have",
    "finding-open-minor": "a minor finding is still open",
    "checklist-review-open": "a reviewer-owned checklist has an open item",
    "fault-survived": "a fault survived and --survivors minor made it a note",
    "binding": "the kernel's note about the verified commits",
    "hidden-open-row": "a closed HTML comment hides an open box or a Findings row (the contract hides comments)",
    "faults-waived": "the Faults table's only row says nothing could be mutated (waived)",
    "tier-unknown": "a roadmap exists but names no entry for this feature: no risk tier was read, so the tier rules did not apply",
    "tasks-unrecorded": "no commit before the code recorded the task list: a task deleted then cannot be seen",
}

# The risk tier (references/verifier.md, section 5, "The risk tier"). The gate reads it itself, by feature-brief.py's rule, from the roadmap files
# main has committed and the checkout has, and takes the highest of those and of `--tier`: a branch can raise its tier, never lower it. It is read
# in branch mode and under --parse-only only: frozen mode reads no tier, so a report merged under 4.0.1 keeps the verdict it was merged with.
FAULT_TIERS = ("A", "B")            # the tiers at which a Faults table with a row is required
INDEPENDENT_TIERS = ("A",)          # the tiers at which a self-verified report is refused (verifier-not-independent); the warning self-verified still prints
TIER_MODES = ("branch", "parse-only")  # the modes in which the tier is read and its rules apply
# #8, the browser walk: `walk.features` of docs/process/pipeline.json is read like the tier, main's committed copy in branch mode and the checkout's under
# --parse-only (which asks git nothing), and never in frozen mode: a feature merged before it was listed keeps the verdict it was merged with.
WALK_MODES = ("branch", "parse-only")
TIER_RANK = {"C": 0, "B": 1, "A": 2}
ROADMAP_SECTIONS = "ROADMAP-*.md"   # with docs/ROADMAP.md, the roadmap files feature-brief.py reads; docs/ROADMAP-INDEX.md is not one
ROADMAP_INDEX = "ROADMAP-INDEX.md"

HEX_RE = re.compile(r"[0-9a-f]{7,40}")
HASH_RE = re.compile(r"sha256:[0-9a-f]{64}")
KEY_RE = re.compile(r"^\*\*(Verdict|Verifier|Base|Head|Code hash|Gate|Round|Walked)\*\*:[ \t]*(.*?)[ \t]*$")
# #8: the one form of the walk line (references/verifier.md, section 4), matched on the whole line: the URL, n scenarios and m screenshots, n of 1 or more and m equal to n
WALKED_RE = re.compile(r"^\*\*Walked\*\*: (\S+) ([1-9]\d*) scenarios, ([1-9]\d*) screenshots$")
GATE_RE = re.compile(r"^`([^`]+)`[ \t]+exit[ \t]+(0|[1-9][0-9]{0,3})(?:[ \t]+\(([0-9][^()]*)\))?$")  # the exit is `0` or a number with no leading zero; the only text after it is a parenthesis that opens with a digit
GATE_FAILED_RE = re.compile(r"(?<![\w.])[1-9][0-9]*[ \t]+(?:failed|failures?|errors?)\b", re.I)
VERIFIER_RE = re.compile(r"(independent|self-verified)(?:[ \t]+\(.*\))?")  # used with fullmatch: the word, then at most a parenthesised remark
# A list item (a list marker or number, any indentation or quote prefix, or an <li>) that carries a box. A box is DONE only when it is
# exactly `[x]` or `[X]` (ASCII brackets) followed by a space or the end of the line; every other box form is OPEN (R2F5).
LIST_RE = re.compile(r"^(?:\s*>)*\s*(?:[-*+]|[0-9]{1,9}[.)]|<li\b[^>]*>)[ \t]*", re.I)
BOX_RE = re.compile(r"([\[\uff3b])([^\]\uff3d\n]{0,40})([\]\uff3d])")
INPUT_RE = re.compile(r"<input\b[^>]*>", re.I)
INPUT_OPEN_RE = re.compile(r"<input\b", re.I)  # any input tag, read or not: a note that holds one is never dropped (#36)
TASK_ID_RE = re.compile(r"(?<![\w-])T[0-9]{3,}(?![\w-])")
BOX_MARKS = "-~/_oO.*+!?xX"
FENCE_RE = re.compile(r" {0,3}(`{3,}|~{3,})([^\n]*)")
FENCE_CLOSE_RE = re.compile(r" {0,3}(`{3,}|~{3,})[ \t]*")
INDENTED_RE = re.compile(r"(?: {0,3}\t| {4})[ \t]*")
TITLE_RE = re.compile(r"^#[ \t]+(\S+)[ \t]+Verification\b", re.I)
CODE_SPAN_RE = re.compile(r"`[^`\n]*`")
PIPE = "\ue000"
LONE_CR_RE = re.compile(r"\r(?!\n)")
TABLE_ROW_RE = re.compile(r"^(?:\s*>)*\s*\|")
PLACEHOLDER_TESTS = frozenset(("", "-", "\u2014", "\u2013", "none", "n/a", "na", "tbd", "todo", "manual", "x", "?"))
PLACEHOLDER_HEAD_RE = re.compile(r"(?:none|n/a|na|tbd|todo|manual|manually)(?!::|[\w/.\\-])", re.I)  # `manual test`, `none yet`, `TODO: write it`; not a path such as `manual/test_x.py::t`
MAX_BYTES = 4 * 1024 * 1024
REQ_RE = re.compile(r"^\s*[-*]\s+\*\*(FR-[0-9]{3,})\*\*")  # ASCII digits only: a fullwidth `FR-\uff10\uff10\uff13` is requirement-unreadable, never a requirement whose id no Criteria row can match
# what may sit between FR and its digits: a hyphen of any kind (the plain one, U+2010..U+2015, the minus sign, the small and the fullwidth hyphen-minus), an underscore, a space
REQ_DASHES = "-_ \u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe58\ufe63\uff0d"
_REQ_ID = r"[*_`~\[\(\s]*FR[" + REQ_DASHES + r"]?\d"  # \d, not [0-9]: any Unicode decimal digit (Arabic-Indic, Devanagari) is looked at, while REQ_RE stays ASCII so such a line is refused, never skipped
# a line that BEGINS with something that looks like a requirement id, as a list item, as a heading (`### FR-003 x`) or as a table row (`| FR-003 | x |`); matched on the NFKC form of the line
REQ_LOOSE_RE = re.compile(LIST_RE.pattern + _REQ_ID, re.I)
REQ_HEADING_RE = re.compile(r"^(?:\s*>)*\s*#{1,6}[ \t]*" + _REQ_ID, re.I)
REQ_ROW_RE = re.compile(r"^(?:\s*>)*\s*\|[ \t]*" + _REQ_ID, re.I)
MARKER_RE = re.compile(r"\[NEEDS\s+CLARIFICATION", re.I)
AUTO_RE = re.compile(r"^\s*(?:[-*]\s+)?(?:\*\*)?Auto-decided:")
CITE_RE = re.compile(r"(?<![\w/.:-])((?:[\w.-]+/)*[\w.-]+\.\w+):([1-9][0-9]{0,8})(?:-([1-9][0-9]{0,8}))?(?!\w)")
FEATURE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
TEST_WORD_RE = re.compile(r"test|assert", re.I)
TASK_TAG_RE = re.compile(r"\[[^\]]*\]")
# A task whose first action word is one of these only RUNS or LOOKS AT tests; it does not write one.
RUN_VERBS = frozenset(("run", "rerun", "re-run", "execute", "verify", "check", "confirm", "ensure", "validate", "review", "inspect", "read", "list", "open"))
SEVERITIES = ("blocker", "major", "minor")
# #37: a line of tasks.md that declares one task taken off a list that was already committed: `- Removed: T003 \u2014 <reason>` (an em dash, an en dash, `--` or `-`
# between spaces, and a reason that is not empty). It begins with a word, so task_item does not read it as a task line unless it carries a blank box
# or an <input> checkbox (then it is an open task, as any list item with one is).
REMOVED_RE = re.compile(r"^\s*[-*+]\s+Removed:\s+(T[0-9]{3,})\s+(?:\u2014|\u2013|--?)\s+(\S.*)$")
CTRL_RE = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]")  # C0, DEL, C1 (CSI U+009B, OSC U+009D), the line and paragraph separators (a reader that splits on them sees a forged line) and the bidi overrides and isolates: display only


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


class Unreadable(sdrlib.SdrExit):
    """A file the gate must read cannot be read (not UTF-8, binary, a directory): exit 2, never a refusal."""


class WalkUnreadable(Unreadable):
    """`walk` of docs/process/pipeline.json cannot be read (the file is not JSON or not an object, `walk` is not an object with a list `features`):
    exit 2, never "no walk". An Unreadable, so `status` reports `exit: 2` instead of crashing."""


class TierUnreadable(Unreadable):
    """A roadmap file the risk tier is read from cannot be read or parsed (not UTF-8, an open fence or comment, one entry twice, feature-brief.py that
    does not load, git unable to list or read main's copy): exit 2, never "no tier". An Unreadable, so `status` reports `exit: 2` and a state that is not
    `done` instead of crashing; never an sdrlib.Cannot, which status_of does not catch."""


def gate_cannot(message):
    """Exit 2: `cannot gate: <message>` is the summary line, and ONE line: git's own error may be two (`error: ...`, then `fatal: ...`), and the last line
    printed must be the gate's, never git's."""
    return sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "cannot gate: %s" % " ".join(str(message).splitlines()))


def clean(text, limit=200):
    """Text from a file or a path, safe to print: control characters and lone surrogates are made visible, long text cut."""
    s = CTRL_RE.sub("?", str(text)).encode("utf-8", "backslashreplace").decode("utf-8")
    return s if len(s) <= limit else s[:limit - 3] + "..."


def say(line, stream=None):
    """Print one line that cannot crash on the stream's encoding."""
    stream = stream or sys.stdout
    enc = getattr(stream, "encoding", None) or "utf-8"
    stream.write(line.encode(enc, "backslashreplace").decode(enc) + "\n")


def read_text(path):
    """The file as text. Missing is the caller's business; anything that is not a regular file (a directory, a FIFO, a
    device, a socket), a file over MAX_BYTES, one that is not UTF-8 or one with a NUL byte is Unreadable (exit 2). The file is
    opened without blocking and judged from the open descriptor, so a FIFO is refused instead of waited for."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    except OSError as exc:
        raise Unreadable(sdrlib.EXIT_CANNOT, "cannot gate: cannot read %s: %s" % (clean(path), exc.strerror or exc))
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Unreadable(sdrlib.EXIT_CANNOT, "cannot gate: %s is not a regular file" % clean(path))
        with os.fdopen(fd, "rb", closefd=False) as fh:
            data = fh.read(MAX_BYTES + 1)
    except OSError as exc:
        raise Unreadable(sdrlib.EXIT_CANNOT, "cannot gate: cannot read %s: %s" % (clean(path), exc.strerror or exc))
    finally:
        os.close(fd)
    if len(data) > MAX_BYTES:
        raise Unreadable(sdrlib.EXIT_CANNOT, "cannot gate: %s is larger than %d bytes" % (clean(path), MAX_BYTES))
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise Unreadable(sdrlib.EXIT_CANNOT, "cannot gate: %s is not UTF-8 text" % clean(path))
    if "\x00" in text:
        raise Unreadable(sdrlib.EXIT_CANNOT, "cannot gate: %s is binary (it holds a NUL byte)" % clean(path))
    return text


def windows_case(path, root):
    """The exit-2 message for a judged file whose name on disk is spelled in another case (addendum C.2 (b)): native Windows opens `Spec.md`
    when `spec.md` is asked for, and git holds the other spelling. It names the first wrong component below `root`, a folder included
    (`specs/Sample` asked as `specs/sample`). Only reached where sdrlib.exact_name said no, which it never says on POSIX."""
    folder, want, on_disk = sdrlib.case_mismatch(path, root) or (os.path.dirname(path), os.path.basename(path), os.path.basename(path))
    return "windows-case: %s is not spelled %s; Windows matches names regardless of case and git does not: type the name as it is spelled on disk, or rename it with git mv" % (
        clean(os.path.join(folder, on_disk)), clean(want))


def read_if(path, root):
    """read_text, or None when the path does not exist at all. A symbolic link is Unreadable: the gate reads regular files only. A name
    spelled in another case on disk, in any component below the project `root`, is exit 2 windows-case, never read (native Windows only:
    sdrlib.exact_name is True on POSIX)."""
    if sdrlib.is_link(path):
        raise Unreadable(sdrlib.EXIT_CANNOT, "cannot gate: %s is a symbolic link (the gate reads regular files inside the repository only)" % clean(path))
    if os.path.lexists(path) and not sdrlib.exact_name(path, root):  # addendum C.2 (b)
        raise gate_cannot(windows_case(path, root))
    return read_text(path) if os.path.lexists(path) else None


def symlinks_below(root, fdir):
    """[path relative to root] of every symbolic link among what `check` reads: specs/, the feature directory, its checklists/ directory, and
    the files spec.md, plan.md, tasks.md, verification.md, gate-receipt.json, checklists/*.md (lstat: a link is never followed)."""
    found = []
    cdir = os.path.join(fdir, "checklists")
    paths = [os.path.join(root, "specs"), fdir, cdir] + [os.path.join(fdir, n) for n in ("spec.md", "plan.md", "tasks.md", "verification.md", "gate-receipt.json")]
    if os.path.isdir(cdir) and not sdrlib.is_link(cdir) and not sdrlib.is_link(fdir):
        paths += [os.path.join(cdir, n) for n in sorted(os.listdir(cdir))]
    for path in paths:
        if sdrlib.is_link(path):
            found.append(sdrlib.rel_shown(path, root))
    return found


@functools.lru_cache(maxsize=64)
def _walk(text):
    """The ONE left-to-right pass over a markdown text that every parsed file goes through: (rows, fence_open, comment_open, hidden, unclosed).
    Three states. NORMAL: a line that opens a fence (CommonMark 4.5 on the RAW line: at most three spaces of indent, then three or more backticks or tildes; a tab, a NBSP, a U+3000 or
    four spaces before it means no fence; a backtick fence's info string has no backtick) enters FENCE; `<!--` outside a backtick span enters COMMENT. FENCE runs to
    its matching closer (the same indent rule, the same character, at least as long, nothing else but spaces or tabs): a `<!--` in it is plain text. COMMENT
    runs to `-->`: a fence marker in it is inert, so a renderer and the gate agree on what is hidden. A fence or a comment left
    open at the end is `fence_open` / `comment_open`. rows = [(line number, the line, the line with its comments removed or None
    when it is wholly inside a comment)] for every line outside fences; hidden = [(line number, text)] of the pieces of CLOSED comments;
    unclosed = the numbers of the lines that open a comment their own line does not close."""
    rows, hidden, pending, unclosed = [], [], [], []
    fence, inside = None, False
    for n, ln in enumerate(sdrlib.md_lines(LONE_CR_RE.sub("\n", text)), 1):  # a lone CR ends a line in markdown: `- [x] T1\r- [ ] T2` is two lines
        if fence is not None:
            m = FENCE_CLOSE_RE.fullmatch(ln)
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= fence[1]:
                fence = None
            continue
        if not inside:
            m = FENCE_RE.fullmatch(ln)
            if m and not (m.group(1)[0] == "`" and "`" in m.group(2)):
                fence = (m.group(1)[0], len(m.group(1)))
                continue
        mask = CODE_SPAN_RE.sub(lambda m: " " * len(m.group()), ln)
        if not inside:
            ind = INDENTED_RE.match(ln)
            if ind and ln.startswith("<!--", ind.end()):
                mask = mask[:ind.end()] + "    " + mask[ind.end() + 4:]  # indented code: a comment start there is text
        pos, keep, whole, opened = 0, [], inside, False
        while pos < len(ln):
            if inside:
                j = ln.find("-->", pos)
                if j < 0:
                    pending.append((n, ln[pos:]))
                    break
                pending.append((n, ln[pos:j]))
                hidden += pending
                pending = []
                pos, inside, whole = j + 3, False, False
            else:
                i = mask.find("<!--", pos)
                if i < 0:
                    keep.append(ln[pos:])
                    break
                keep.append(ln[pos:i])
                pos, inside, opened = i + 4, True, True
        if inside and opened:
            unclosed.append(n)  # a comment this line opens and no `-->` of the line closes: what follows is hidden, so the line cannot be trusted
        rows.append((n, ln, None if whole else "".join(keep)))
    return tuple(rows), fence is not None, inside, tuple(hidden), tuple(unclosed)


def open_fence(text):
    """True when a fence is left open at the end of the text (everything after it is hidden)."""
    return _walk(text)[1]


def open_comment(text):
    """True when an HTML comment is left open at the end of the text outside fences (it hides the rest of the file)."""
    return _walk(text)[2]


def hidden_pieces(text):
    """[(line number, text)] of what the CLOSED comments of the text hide."""
    return list(_walk(text)[3])


def visible(text, comments=True):
    """[(line number, line)] of the lines a parser may read: outside fences and, unless `comments` is False, outside HTML comments
    (a line partly in a comment is the part outside it)."""
    return [(n, kept if comments else ln) for n, ln, kept in _walk(text)[0] if kept is not None or not comments]


def plain_lines(text):
    """The lines outside fences, comments kept (the readers that are safer when they see too much: markers, requirements)."""
    return [ln for _n, ln in visible(text, False)]


# ---------------------------------------------------------------------------
# Pure parsers over text (every one reads through _walk: a fenced line and a commented line are never data)
# ---------------------------------------------------------------------------


def _link_follows(after, inner):
    """True when a bracket group with `inner` inside, followed by `after`, is a link or a reference (`[t](u)`, `[t][r]`, `[t]: u`): a BLANK group followed by
    one of those is still a box (`- [ ]: T002 foo`)."""
    return after[:1] in ("(", "[", ":") and inner.strip() != ""


def box(line):
    """None when the line is not a list item that carries a box; else (kind, rest): kind `done` (exactly `[x]` or `[X]` in ASCII brackets,
    then a space or the end), `open` (empty or blank brackets; an <input type=checkbox>, checked or not: a browser's reading of an HTML tag is not
    re-implemented here, so only `[x]` closes an item), `mark` (a
    single mark such as `-`, `~`, `/`, `_`, `o`, or `x ` with a space inside) or `other` (up to three other characters). `rest` is what
    follows the box. A bare `[ ]` with no list marker is not a list item, so not a box (it renders as text); a link `[x](url)` is not a box."""
    m = LIST_RE.match(line)
    if not m:
        return None
    rest = line[m.end():]
    tag = INPUT_RE.match(rest)
    if tag:
        if not re.search(r"""\btype\s*=\s*["']?checkbox""", tag.group(), re.I):
            return None
        return "open", rest[tag.end():]  # an HTML checkbox is never done, checked or not: only `[x]` or `[X]` is (5.0.1)
    b = BOX_RE.match(rest)
    if not b:
        return None
    after, inner = rest[b.end():], b.group(2)
    if _link_follows(after, inner):
        return None
    if b.group(1) == "[" and b.group(3) == "]" and inner in ("x", "X") and (after == "" or after[0].isspace()):
        return "done", after
    if inner.strip() == "":
        return "open", after
    if len(inner) > 3:
        return None
    return ("mark" if len(inner.strip()) == 1 and inner.strip() in BOX_MARKS else "other"), after


LEAD_ID_RE = re.compile(r"[*_`~ \t\[\(\uff3b<]*(T[0-9]{3,})(?!-|_?[^\W_])")  # an id may be wrapped in emphasis, a link bracket or a parenthesis
DECORATED_BOX_ID_RE = re.compile(r"[*_`~ \t]*[\[\uff3b]([^\]\uff3d\n]{0,3})[\]\uff3d][*_`~ \t]*(T[0-9]{3,})(?![\w-])")  # `**[-] T002**`: a box, then the id


def _boxes_in(text):
    """[(kind, inner)] of every box-looking `[...]` of `text` (code spans already masked) that is not a link, a reference or a
    definition: `open` (blank inside), `done` (exactly `[x]`/`[X]`), `mark` or `other` (one to three other characters); an
    <input type=checkbox> is `open`, checked or not."""
    out = []
    for b in BOX_RE.finditer(text):
        after, inner = text[b.end():b.end() + 1], b.group(2)
        if _link_follows(after, inner):
            continue
        if b.group(1) == "[" and b.group(3) == "]" and inner in ("x", "X"):
            out.append(("done", inner))
        elif inner.strip() == "":
            out.append(("open", inner))
        elif len(inner) <= 3:
            out.append(("mark" if len(inner.strip()) == 1 and inner.strip() in BOX_MARKS else "other", inner))
    for tag in INPUT_RE.finditer(text):
        if re.search(r"""\btype\s*=\s*["']?checkbox""", tag.group(), re.I):
            out.append(("open", tag.group()))
    return out


def task_item(line):
    """None when the line is no task-list line; else (kind, task id or None). A task-list line is a list item, or a table row whose
    first cell begins with a task id (an id at the head of ANY cell counts when the row has a box that is not done). By design a done head box followed by a mark in the middle of the line (`- [x] T002 and [-] T003`) is done: only a blank box or an HTML checkbox (checked or not) after it reopens the item. Its kind is `done` only when its box is exactly `[x]` or `[X]` at the head of the item and it carries
    no other box anywhere: otherwise `open`, `mark` or `other` (a box of any other form, ANYWHERE in the line: `- T004 [ ] x`,
    `- **[ ] T004** x`, `| T004 | [ ] |`) or, for a list item or a row that BEGINS with a task id and has no box at its head (`- T004 pending`),
    `open` (parse_tasks reads such a line as a note, not a task, when it has no box and no other bracket group of one to three characters, Spec Kit's tags, a link and a reference definition aside, and the same id has a done line of its own, the id first after the box, outside fences and comments: task_entries). A line that only mentions a task id in prose (`- depends on T004`) is not a task line. A box in the middle of an ordinary
    list item counts only when it is a blank `[ ]` or an HTML checkbox, checked or not (`[1]` or `[sic]` in prose is not a box). A table row whose
    FIRST cell is a task id and that has no box at all (`| T002 | pending |`) and an id in angle brackets (`- <T002>`) are open. What stays
    quiet, on purpose: an id in a later cell with no box (`| 1 | T002 | pending |`: a row of some other table that mentions an id), `- #T002 todo` (a
    reference, not the id), a lowercase `- t002` or a dashed `- T-002` (not the id shape the tasks file is written in), prose that mentions an
    id: the gate reads the shape `Tnnn`, and a hand that writes another one is the verifier's reading, not this check's."""
    b = box(line)
    masked = CODE_SPAN_RE.sub(lambda m: " " * len(m.group()), line)
    if b is not None:
        m = TASK_ID_RE.search(b[1])
        later = _boxes_in(masked[len(line) - len(b[1]):])
        if b[0] == "done" and not any(k == "open" for k, _i in later):
            return "done", m.group() if m else None
        return ("open" if b[0] == "done" else b[0]), m.group() if m else None
    lead = LIST_RE.match(line)
    if lead:
        body = masked[lead.end():]
        found = _boxes_in(body)
        m = LEAD_ID_RE.match(line[lead.end():])  # the unmasked line: a backticked id is still an id
        if m:
            return "open", m.group(1)
        d = DECORATED_BOX_ID_RE.match(body)
        if d and (d.group(1).strip() == "" or (len(d.group(1).strip()) == 1 and d.group(1).strip() in BOX_MARKS and d.group(1).strip() not in "xX")):
            return "open", d.group(2)  # a done box (`[x]`) wrapped in emphasis is not read, as before
        if any(k == "open" for k, _i in found):
            m = TASK_ID_RE.search(body)
            return "open", m.group() if m else None
        return None
    row = TABLE_ROW_RE.match(masked)
    if row:
        cells = line[row.end():].split("|")
        m = next((x for x in (LEAD_ID_RE.match(c) for c in cells) if x), None)  # the id may sit in any cell (`| 1 | T002 | [ ] |`)
        boxes = _boxes_in(masked[row.end():])
        if m and any(k != "done" for k, _i in boxes):
            return "open", m.group(1)
        head = LEAD_ID_RE.match(cells[0]) if cells else None
        if head and not boxes:
            return "open", head.group(1)  # a row whose FIRST cell is a task id and that has no box at all (`| T002 | pending |`): the status is not read, so it is not done
    return None


def task_items(text):
    """[(line number, kind, task id or None, the line)] of the task-list lines (see task_item) outside fences and comments."""
    out = []
    walked = _walk(text)
    unclosed = set(walked[4])
    for n, _ln, kept in walked[0]:
        if kept is None:
            continue
        t = task_item(kept)
        if t is not None:
            # a task line that opens a comment nothing on its own line closes is never `done`: the lines below it are hidden up to some later `-->`
            out.append((n, "open" if n in unclosed and t[0] == "done" else t[0], t[1], kept))
    return out


SPECKIT_TAG_RE = re.compile(r"P|US[0-9]+")  # Spec Kit's own task tags (`[P]`, `[US1]`): labels, not boxes


def _no_box_at_all(line):
    """True when the line has no box at its head and no bracket group of one to three characters anywhere (blank, done, a mark, a short
    word, a symbol, a footnote such as `[1]`: all read as boxes here, on the safe side) and no <input> checkbox, Spec Kit's `[P]` and
    `[US1]` tags (a full-width `［P］` too), a link and a reference definition aside (a full or collapsed reference, `[t][r]` or `[t][]`, is still a bracket group). A longer bracketed word (`[todo]`) is not a box to the gate,
    here as everywhere. Any `<input` outside a code span keeps the line open too, even one the type test does not read as a checkbox (a
    character reference in `type`, a quoted `>` before it, a tag split over two lines): a browser may still show a box there."""
    if box(line) is not None:
        return False
    masked = CODE_SPAN_RE.sub(lambda m: " " * len(m.group()), line)
    if INPUT_OPEN_RE.search(masked):
        return False
    return not any(not (k == "other" and SPECKIT_TAG_RE.fullmatch(inner)) for k, inner in _boxes_in(masked))


def task_entries(text):
    """task_items without the mentions (#36): a task-list line of kind `open` (a list item, a row that begins with the id, or a row with the
    id in a later cell) that has no box at all (`_no_box_at_all`) and whose id has a done line of its own outside fences and comments
    (`- [x] T001 ...`: kind `done`, the id first after the box) is a note about that task, not a second copy of it: `- T001 blocks T002`
    under a ticked T001. A box-less line whose id has no such done line stays open (`- T004 pending`: a task whose box was dropped), and
    so does every line with a box. A done line inside a fence or a comment is never walked, and one that opens a comment of its own is
    `open` (see task_items). Limit: what the gate walks is what a renderer may still hide or show as text (a raw HTML block, an indented
    code block), so a done line written there closes the id as it already counted as done; that needs a forged tick, which the gate
    cannot tell from a real one (the verifier's V1 reading is the guard)."""
    items = task_items(text)
    closed = set()
    for _n, kind, tid, ln in items:
        b = box(ln) if kind == "done" and tid is not None else None
        head = LEAD_ID_RE.match(b[1]) if b is not None else None
        if head and head.group(1) == tid:
            closed.add(tid)
    return [it for it in items if not (it[1] == "open" and it[2] in closed and _no_box_at_all(it[3]))]


def parse_tasks(text):
    """(done, [ids of open tasks], total) of the task lines (a list item with a box and a `T001`-style id) outside fences and comments.
    Done is exactly `[x]` or `[X]`: every other box form of a task line is open. A box-less note about a ticked task is not a task line
    (task_entries)."""
    done, open_ids, total = 0, [], 0
    for _n, kind, tid, _line in task_entries(text):
        if tid is None:
            continue
        total += 1
        if kind == "done":
            done += 1
        else:
            open_ids.append(tid)
    return done, open_ids, total


def open_task_where(text, limit):
    """` (tasks.md:40: - T001 -> T002 ...; ...)`: where each of the first `limit` open tasks parse_tasks counts sits, by the same walk and
    in the same order, so a line the builder meant as a note (`- T001 -> T002`) is named, not only its id. Location only: it decides nothing."""
    where = ["tasks.md:%d: %s" % (n, clean(ln.strip(), 80)) for n, kind, tid, ln in task_entries(text) if tid is not None and kind != "done"]
    return " (%s)" % "; ".join(where[:limit]) if where else ""


def stray_boxes(text):
    """[(line number, text)] of the lines that look like an UNCHECKED box but carry no task id (`- [ ] write more`, `- [ ] T05 A`): not
    tasks to the parser, and not being tasks they must not be silence."""
    return [(n, ln.strip()) for n, kind, tid, ln in task_items(text) if tid is None and kind != "done"]


def box_note(boxes):
    return "line %d: %s%s" % (boxes[0][0], clean(boxes[0][1], 60), " (and %d more)" % (len(boxes) - 1) if len(boxes) > 1 else "")


def writes_a_test(line):
    """True when a task line (already known to be a task) is about WRITING a test: it names a test or an assertion and its
    first action word is not one that only runs or looks at tests (`Run the existing unittest suite` is not). A heuristic,
    and a warning only: a task that adds a test dependency reads as a test task."""
    b = box(line)
    rest = b[1] if b else line
    m = TASK_ID_RE.search(rest)
    body = TASK_TAG_RE.sub(" ", rest[m.end():] if m else rest)
    words = re.findall(r"[A-Za-z][A-Za-z-]*", body)
    return bool(words) and bool(TEST_WORD_RE.search(body)) and words[0].lower() not in RUN_VERBS


def task_lines(text):
    return [ln for _n, _k, tid, ln in task_entries(text) if tid is not None]


def parse_requirements(text):
    """The FR ids of spec.md, in order, once each."""
    seen = []
    for line in plain_lines(text):
        m = REQ_RE.match(line)
        if m and m.group(1) not in seen:
            seen.append(m.group(1))
    return seen


def _looks_like_requirement(line):
    """True when the line BEGINS with an FR id as a list item, a heading or a table row (read in its NFKC form, so a fullwidth letter or digit counts)."""
    n = unicodedata.normalize("NFKC", line)
    return bool(REQ_LOOSE_RE.match(n) or REQ_HEADING_RE.match(n) or REQ_ROW_RE.match(n))


def unrecognised_requirements(text):
    """[(line number, line)] of the list items, headings (`### FR-003 x`) and table rows (`| FR-003 | x |`) of spec.md that BEGIN with an FR id (`- FR-002: x`, `- **FR-002:** x`, `1. **FR-003**`, `- **FR-04**`, a quoted item) but are
    not a `- **FR-###**` line: the gate does not read them as requirements, so they would need no Criteria row. A silent skip is a pass, so each is a refusal."""
    return [(n, ln.strip()) for n, ln in visible(text, False) if _looks_like_requirement(ln) and not REQ_RE.match(ln)]


def find_markers(text):
    """The lines holding a [NEEDS CLARIFICATION marker (case-insensitive), in comments too."""
    return [ln.strip() for ln in plain_lines(text) if MARKER_RE.search(ln)]


def parse_checklist_open(text):
    """[(line number, text)] of the open checklist items: any list marker or number, any indentation or quote prefix, any box form
    that is not exactly `[x]` or `[X]` and looks like a box (`[ ]`, `[  ]`, `[x ]`, `[-]`, `[~]`, a full-width bracket, an HTML checkbox, checked or not)."""
    return [(n, ln.strip()) for n, kind, _tid, ln in task_items(text) if kind != "done"]


def hidden_open_rows(text, report=False):
    """[(line number, text)] of what a closed HTML comment hides that would have been an open item (an unchecked box) or, in a report, a
    Findings row (a table row with a severity cell): the contract hides comments, so it is a warning, never a refusal."""
    out = []
    for n, piece in hidden_pieces(text):
        t = task_item(piece)
        if t is not None and t[0] != "done":
            out.append((n, piece.strip()))
        elif report and piece.strip().startswith("|") and any(c.strip().lower() in SEVERITIES for c in sdrlib.split_row(piece)):
            out.append((n, piece.strip()))
    return out


def count_auto_decided(text):
    return sum(1 for ln in plain_lines(text) if AUTO_RE.match(ln))


class Report(object):
    """What verification.md says, read by key and by header name. `values` of a key is the list of its lines' values (a
    key may appear twice: the check refuses that); a table that is absent is None."""

    def __init__(self):
        self.keys = {}
        self.criteria = None
        self.faults = None
        self.findings = None
        self.fence_open = False
        self.comment_open = False
        self.title = None   # the feature the title `# <feature> Verification` names; "" for a first heading that is not that; None for no heading
        self.duplicates = []
        self.walked = []    # #8: every **Walked** line, whole, as it stands (WALKED_RE judges the line, not only its value)

    def values(self, key):
        return self.keys.get(key, [])

    def one(self, key):
        v = self.values(key)
        return v[0] if len(v) == 1 else None

    @property
    def round(self):
        return self.one("Round")

    @property
    def code_hash(self):
        return self.one("Code hash")

    @property
    def base(self):
        return self.one("Base")

    @property
    def head(self):
        return self.one("Head")


def tables_named(lines, heading, **cols):
    """(sections of that name, tables with every named column inside the first one, the first table's rows) of the report's lines."""
    pat = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
    sections = sum(1 for ln in lines if (m := pat.match(ln.lstrip(sdrlib.BOM))) and len(m.group(1)) == 2 and m.group(2).lower().startswith(heading))
    body = sdrlib.section_lines(lines, heading)
    tables = [t for t in sdrlib.find_tables(body) if all(sdrlib.column(t[0], v) is not None for v in cols.values())]
    return sections, len(tables), sdrlib.table_rows(body, **cols)


def parse_report(text):
    """A Report from the text of verification.md: key lines (bold key, colon, value, at the start of a line, outside fences
    and comments), then the Criteria, Faults and Findings tables by header name (`\\|` is a pipe inside a cell)."""
    rep = Report()
    rep.fence_open = open_fence(text)
    rep.comment_open = open_comment(text)
    lines = [ln for _n, ln in visible(text)]
    for ln in lines:
        m = KEY_RE.match(ln)
        if m:
            rep.keys.setdefault(m.group(1), []).append(m.group(2))
            if m.group(1) == "Walked":
                rep.walked.append(ln)
    for ln in lines:
        m = TITLE_RE.match(ln)
        if m:
            rep.title = m.group(1)
            break
        if re.match(r"#[ \t]+\S", ln):
            rep.title = ""
            break
    lines = [ln.replace("\\|", PIPE) for ln in lines]
    for attr, heading, cols in (("criteria", "criteria", dict(id="id", holds="holds", test="test", evidence="evidence")),
                                ("faults", "faults", dict(fault="fault", killed="killed", evidence="evidence")),
                                ("findings", "findings", dict(id="id", severity="severity", what="what", closed="closed"))):
        sections, tables, rows = tables_named(lines, heading, **cols)
        if sections > 1 or tables > 1:
            rep.duplicates.append("%s (%d sections, %d tables)" % (heading.capitalize(), sections, tables))
        setattr(rep, attr, [{k: v.replace(PIPE, "|") for k, v in r.items()} for r in rows] if rows else None)
    return rep


def citations(cell):
    """[(path, first line, last line)] of every path.ext:NN or path.ext:NN-MM in a cell."""
    out = []
    for m in CITE_RE.finditer(cell):
        lo = int(m.group(2))
        out.append((m.group(1), lo, int(m.group(3)) if m.group(3) else lo))
    return out


def verdict_state(values):
    """missing | duplicate | pass | fail | unfilled | invalid for the Verdict lines of a report."""
    if not values:
        return "missing"
    if len(values) > 1:
        return "duplicate"
    v = values[0]
    if v == "PASS":
        return "pass"
    if v == "FAIL":
        return "fail"
    if re.search(r"\bPASS\b", v) and re.search(r"\bFAIL\b", v):
        return "unfilled"
    return "invalid"


# ---------------------------------------------------------------------------
# The feature directory and the options
# ---------------------------------------------------------------------------


class Opts(object):
    def __init__(self, parse_only=False, main=None, survivors="blocker", require_faults=False, tier=None):
        self.parse_only = parse_only
        self.main = main
        self.survivors = survivors
        self.require_faults = require_faults
        self.tier = tier  # --tier: it RAISES the tier the gate reads, never lowers it


def windows_name_refusal(feature):
    """#43, native Windows only: exit 2 for a feature name Windows cannot create as a directory (`x.` lands in `x`, `nul` is a device),
    before anything is read; sdrlib.win_name_problem is None on POSIX, where every such name stays a feature name."""
    problem = sdrlib.win_name_problem(feature)
    if problem:
        raise gate_cannot("windows-name: %s cannot be a feature directory on native Windows, %s; nothing was read" % (clean(feature), problem))


def resolve_feature_dir(root, feature):
    """specs/<feature> under root, or None when there is none. A root with no specs/ directory is exit 2; so is a feature
    name that is not one name, (native Windows) one Windows cannot create, and (the numbered fallback) two directories for one feature."""
    if not FEATURE_RE.fullmatch(feature or "") or feature in (".", ".."):
        raise gate_cannot("%r is not a feature name" % clean(feature))
    windows_name_refusal(feature)
    specs = os.path.join(root, "specs")
    if not os.path.isdir(root) or not os.path.isdir(specs):
        raise gate_cannot("no specs/ directory under %s" % root)
    if not NUMBERED_DIRS:
        d = os.path.join(specs, feature)
        return d if os.path.isdir(d) else None
    pat = re.compile(r"(?:[0-9]+-)+" + re.escape(feature))
    found = sorted(n for n in os.listdir(specs) if os.path.isdir(os.path.join(specs, n)) and (n == feature or pat.fullmatch(n)))
    if len(found) > 1:
        raise gate_cannot("two directories under specs/ for the feature %s: %s" % (feature, ", ".join(found)))
    return os.path.join(specs, found[0]) if found else None


class Files(object):
    """The texts of one feature directory (None for a file that is absent)."""

    def __init__(self, fdir):
        self.dir = fdir
        self.spec = self.plan = self.tasks = self.report = self.requirements = None
        self.reviews = {}


def load_files(fdir, root):
    f = Files(fdir)
    f.spec = read_if(os.path.join(fdir, "spec.md"), root)
    f.plan = read_if(os.path.join(fdir, "plan.md"), root)
    f.tasks = read_if(os.path.join(fdir, "tasks.md"), root)
    f.report = read_if(os.path.join(fdir, "verification.md"), root)
    f.requirements = read_if(os.path.join(fdir, "checklists", "requirements.md"), root)
    cdir = os.path.join(fdir, "checklists")
    if os.path.isdir(cdir):
        for n in sorted(os.listdir(cdir)):
            if n.endswith(".md") and n != "requirements.md" and os.path.isfile(os.path.join(cdir, n)):
                f.reviews[n] = read_text(os.path.join(cdir, n))
    return f


class Result(object):
    """What `check` decided: refusals [(key, detail)] in the order of REFUSALS, warnings [(word, detail)], and the facts a
    caller prints."""

    def __init__(self, feature, dir_rel):
        self.feature = feature
        self.dir = dir_rel
        self.refusals = []
        self.warnings = []
        self.moved = []
        self.mode = "parse-only"
        self.note = PARSE_ONLY_LINE
        self.tasks_done = 0
        self.tasks_total = 0
        self.criteria = 0
        self.code_hash = None
        self.markers = 0
        self.auto_decided = 0
        self.verdict = "missing"
        self.receipt = "absent"

    @property
    def exit(self):
        return 1 if self.refusals else 0

    @property
    def keys(self):
        return [k for k, _d in self.refusals]

    @property
    def warning_words(self):
        return sorted(set(w for w, _d in self.warnings))


def warn(res, word, detail):
    if word not in WARNING_WORDS and word not in REFUSALS:
        raise AssertionError("unknown warning word %s" % word)
    res.warnings.append((word, clean(detail)))


def settle(res, raw):
    """Group the raw (key, detail) pairs by key in the order of REFUSALS and apply WARN_ONLY."""
    order = list(REFUSALS)
    by_key = {}
    for key, detail in raw:
        by_key.setdefault(key, []).append(clean(detail))
    for key in sorted(by_key, key=order.index):
        detail = "; ".join(by_key[key])
        if key in WARN_ONLY:
            res.warnings.append((key, detail))
            res.moved.append(key)
        else:
            res.refusals.append((key, detail))


# ---------------------------------------------------------------------------
# check
# ---------------------------------------------------------------------------


def artifact_findings(f, raw, res):
    """The keys that need only spec.md, plan.md, tasks.md and the checklists. Returns the requirement ids of spec.md."""
    reqs = []
    parsed = [("spec.md", f.spec), ("plan.md", f.plan), ("tasks.md", f.tasks), ("checklists/requirements.md", f.requirements)]
    parsed += [("checklists/%s" % n, t) for n, t in sorted(f.reviews.items())]
    for label, text in parsed:
        if text is not None and open_fence(text):
            raw.append(("fence-open", "%s leaves a fenced block open (the rest of the file is hidden)" % label))
        if text is not None and open_comment(text):
            raw.append(("fence-open", "%s leaves an HTML comment open (the rest of the file is hidden)" % label))
        if text is not None:
            hidden = hidden_open_rows(text)
            if hidden:
                warn(res, "hidden-open-row", "%s, line %d, is inside an HTML comment: %s" % (label, hidden[0][0], clean(hidden[0][1], 60)))
    if f.spec is None:
        raw.append(("no-spec", "spec.md is missing"))
    else:
        reqs = parse_requirements(f.spec)
        if not reqs:
            raw.append(("no-requirements", "spec.md has no `- **FR-001**` requirement line"))
        loose = unrecognised_requirements(f.spec)
        if loose:
            raw.append(("requirement-unreadable", "spec.md line %d is a list item, a heading or a table row that starts with an FR id but is not `- **FR-001**: ...` (the gate reads that form only, so this one would need no Criteria row; a prose paragraph that mentions an id is not refused): %s%s" % (loose[0][0], clean(loose[0][1], 60), " (and %d more)" % (len(loose) - 1) if len(loose) > 1 else "")))
        res.auto_decided = count_auto_decided(f.spec)
    if f.plan is None:
        raw.append(("no-plan", "plan.md is missing"))
    marks = [(n, m) for n, t in (("spec.md", f.spec), ("plan.md", f.plan)) if t is not None for m in find_markers(t)]
    res.markers = len(marks)
    if marks:
        raw.append(("markers", "%d marker(s), first in %s: %s" % (len(marks), marks[0][0], marks[0][1])))
    if f.tasks is None:
        raw.append(("no-tasks", "tasks.md is missing"))
    else:
        res.tasks_done, open_ids, res.tasks_total = parse_tasks(f.tasks)
        if res.tasks_total == 0:
            raw.append(("tasks-empty", "tasks.md has no task line (- [ ] T001 ...)"))
        strays = stray_boxes(f.tasks)
        # each note is its own raw entry, so settle() caps each at 200 characters alone: long order notes never cut the stray-box note off
        if open_ids:
            raw.append(("tasks-open", "%d unchecked: %s%s%s" % (len(open_ids), ", ".join(open_ids[:8]), " ..." if len(open_ids) > 8 else "", open_task_where(f.tasks, 8))))
        if strays:
            raw.append(("tasks-open", "%d unchecked box(es) the task grammar does not read (`- [ ] T001`), %s" % (len(strays), box_note(strays))))
        lines = task_lines(f.tasks)
        if lines and not any(writes_a_test(ln) for ln in lines):
            warn(res, "tasks-no-tests", "no task line writes a test (the tasks must name the tests they write; a task that only runs the suite does not count)")
    if f.requirements is not None:
        open_items = parse_checklist_open(f.requirements)
        if open_items:
            raw.append(("checklist-open", "checklists/requirements.md has %d open item(s), %s" % (len(open_items), box_note(open_items))))
    for name, text in sorted(f.reviews.items()):
        if parse_checklist_open(text):
            warn(res, "checklist-review-open", "checklists/%s" % name)
    return reqs


def verdict_findings(rep, feature, raw, res):
    """The Verdict, Verifier, Base, Head, Code hash and Gate lines."""
    if rep.title != feature:
        raw.append(("feature-mismatch", "the report's title %s, not `# %s Verification`" % ("names %r" % rep.title if rep.title else "is missing or is not `# <feature> Verification`", feature)))
    for d in rep.duplicates:
        raw.append(("section-duplicate", "more than one: %s" % d))
    res.verdict = verdict_state(rep.values("Verdict"))
    vals = rep.values("Verdict")
    if res.verdict == "missing":
        raw.append(("verdict-missing", "no `**Verdict**:` line"))
    elif res.verdict == "duplicate":
        raw.append(("verdict-duplicate", "%d `**Verdict**:` lines" % len(vals)))
    elif res.verdict == "unfilled":
        raw.append(("verdict-unfilled", "the Verdict still offers both words: %s" % vals[0]))
    elif res.verdict == "invalid":
        raw.append(("verdict-invalid", "the Verdict is %r, not PASS or FAIL" % vals[0]))
    elif res.verdict == "fail":
        raw.append(("verdict-fail", "the report's Verdict is FAIL"))
    ver = rep.values("Verifier")
    if len(ver) != 1:
        raw.append(("verifier-missing" if not ver else "verifier-invalid", "no `**Verifier**:` line" if not ver else "%d `**Verifier**:` lines" % len(ver)))
    else:
        m = VERIFIER_RE.fullmatch(ver[0])
        if not m:
            raw.append(("verifier-invalid", "the Verifier is %r, not independent or self-verified (a remark in parentheses may follow, nothing else)" % ver[0]))
        elif m.group(1) == "self-verified":
            warn(res, "self-verified", "the verifier is the builder's own session: %s" % ver[0])
    bad = []
    for key in ("Base", "Head"):
        vs = rep.values(key)
        if len(vs) != 1:
            bad.append("%s is %s" % (key, "absent" if not vs else "given %d times" % len(vs)))
        elif not HEX_RE.fullmatch(vs[0]):
            bad.append("%s %r is not 7 to 40 lowercase hex" % (key, vs[0]))
    if bad:
        raw.append(("commits-missing", ", ".join(bad)))
    hs = rep.values("Code hash")
    if len(hs) != 1:
        raw.append(("hash-malformed", "Code hash is %s" % ("absent" if not hs else "given %d times" % len(hs))))
    elif not HASH_RE.fullmatch(hs[0]):
        raw.append(("hash-malformed", "Code hash %r is not sha256: followed by 64 lowercase hex" % hs[0]))
    else:
        res.code_hash = hs[0]
    gs = rep.values("Gate")
    if len(gs) != 1:
        raw.append(("gate-not-recorded", "the Gate line is %s" % ("absent" if not gs else "given %d times" % len(gs))))
    else:
        m = GATE_RE.match(gs[0])
        if not m:
            raw.append(("gate-not-recorded", "the Gate line is not `<command>` exit <n> (n written without a leading zero; nothing after it but a parenthesis that opens with a digit, such as (5 passed)): %r" % gs[0]))
        elif int(m.group(2)) != 0:
            raw.append(("gate-not-recorded", "the recorded gate exit is %s, not 0" % m.group(2)))
        elif m.group(3) and GATE_FAILED_RE.search(m.group(3)):
            raw.append(("gate-not-recorded", "the Gate line says exit 0 and counts a failure in its parenthesis: %r" % gs[0]))


def criteria_findings(rep, reqs, raw, res):
    """The Criteria table against the requirements of spec.md."""
    rows = rep.criteria or []
    known = {}
    for r in rows:
        known.setdefault(r["id"], []).append(r)
    missing = [fr for fr in reqs if fr not in known]
    if missing:
        raw.append(("criteria-missing", "no Criteria row for %s%s" % (", ".join(missing[:8]), " ..." if len(missing) > 8 else "")))
    for r in rows:
        if r["id"] not in reqs:
            if reqs:
                warn(res, "criteria-extra", "row %s is not a requirement of spec.md" % r["id"])
            continue
        if r["holds"] != "yes":
            raw.append(("criteria-not-holding", "%s: Holds is %r, not yes" % (r["id"], r["holds"])))
        else:
            res.criteria += 1
        if r["test"].lower() in PLACEHOLDER_TESTS or PLACEHOLDER_HEAD_RE.match(r["test"]):
            raw.append(("test-missing", "%s names no test" % r["id"]))
        if not citations(r["evidence"]):
            raw.append(("evidence-missing", "%s cites no path.ext:NN" % r["id"]))


def squashed(text):
    return " ".join(text.split()).lower()


def fault_named_by_minor(fault, findings):
    """True when a finding of severity `minor` names this fault: its What quotes the Fault cell, or cites the fault's first evidence location (`path:NN`).
    A survivor that no minor finding names has no severity at all, so `--survivors minor` cannot make it a note."""
    wanted = squashed(fault["fault"])
    cites = citations(fault["evidence"])
    spot = "%s:%d" % (cites[0][0], cites[0][1]) if cites else None
    for f in findings or []:
        if f["severity"] != "minor":
            continue
        what = squashed(f["what"])
        if (wanted and wanted in what) or (spot and spot in what):
            return True
    return False


def placeholder(cell):
    """True when a cell says nothing: empty, `-`, or one of the placeholder words a Test cell may not open with."""
    return cell.lower() in PLACEHOLDER_TESTS or bool(PLACEHOLDER_HEAD_RE.match(cell))


def survivor_detail(r, lone):
    """The refusal detail of a survivor: its Fault and Killed cells; for a `waived` row whose Fault says nothing and that is the table's only row (`lone`),
    what is missing. A `waived` row beside another row is a survivor whatever its Fault says, so it gets the plain detail. The word detail is short enough
    that the `--survivors minor` hint after it survives clean()'s 200 characters."""
    if lone and r["killed"] == "waived" and placeholder(r["fault"]):
        m = PLACEHOLDER_HEAD_RE.match(r["fault"])
        if m:
            return "a waived row's Fault gives no reason: it opens with a placeholder word (%s)" % m.group(0)
        return "a waived row's Fault must say why nothing could be mutated, and the Fault cell is empty (%s)" % (r["fault"] or "nothing")
    return "%s (Killed %r)" % (r["fault"], r["killed"])


def fault_findings(rep, opts, raw, res):
    """Every row whose Killed is not `yes` is a survivor, with one exception: a LONE row whose Killed is `waived` and whose Fault says why nothing
    could be mutated is accepted with WARNING faults-waived. A `waived` row beside any other row, or one with no reason, is a survivor. Whether a
    table is required is tier_findings'."""
    rows = rep.faults or []
    for r in rows:
        if r["killed"] == "waived" and len(rows) == 1 and not placeholder(r["fault"]):
            warn(res, "faults-waived", "the Faults table's only row is waived: %s" % r["fault"])
            continue
        if r["killed"] != "yes":
            if opts.survivors == "minor" and fault_named_by_minor(r, rep.findings):
                warn(res, "fault-survived", "%s (Killed %r)" % (r["fault"], r["killed"]))
            else:
                raw.append(("fault-survived", "%s%s" % (survivor_detail(r, len(rows) == 1), "; --survivors minor needs a minor finding whose What quotes the Fault cell or cites its first path:NN" if opts.survivors == "minor" else "")))


def finding_findings(rep, raw, res):
    """The Findings table: a row that does not hold is named, a blocker or major is closed, a Closed word looks like a sha."""
    rows = rep.findings or []
    for crit in rep.criteria or []:
        if crit["holds"] == "no":
            named = any(re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(crit["id"]), r["what"]) for r in rows)
            if not named:
                raw.append(("finding-missing", "%s does not hold and no finding names it" % crit["id"]))
    for r in rows:
        if r["closed"] in ("", "-"):
            if r["severity"] == "minor":
                warn(res, "finding-open-minor", "%s: %s" % (r["id"], r["what"]))
            else:
                raw.append(("finding-open", "%s (%s) is open: %s" % (r["id"], r["severity"] if r["severity"] in SEVERITIES else "severity %r" % r["severity"], r["what"])))
        elif not HEX_RE.fullmatch(r["closed"]):
            raw.append(("closed-unknown", "%s: Closed %r is not a commit name" % (r["id"], r["closed"])))


RECEIPT_KEYS = frozenset(("base", "codeHash", "command", "commandSha256", "exit", "feature", "gate", "head", "main0", "schema", "tree"))


class DuplicateKey(ValueError):
    """A JSON object that names one key twice."""


def _no_duplicates(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise DuplicateKey("the key %r is given twice" % k)
        out[k] = v
    return out


def same_commit(recorded, full):
    """True when the report's Base or Head (7 to 40 hex) names the receipt's commit: equal, or a prefix of it."""
    return isinstance(full, str) and isinstance(recorded, str) and len(recorded) >= 7 and full.startswith(recorded)


def receipt_findings(fdir, feature, rep, raw, root):
    """gate-receipt.json is OPTIONAL extra evidence and never makes a report pass: when it exists it must still read (a file that is
    not JSON is exit 2) and agree with the report: exactly the keys of the kernel's receipt, no key twice, schema 1, exit 0, gate
    `pass`, this feature, the report's command, Code hash, Base and Head. Anything else is `receipt-disagrees`. Returns "absent",
    "agrees" or "disagrees" (an agreeing receipt adds nothing: frozen mode proves the report from the commits alone)."""
    path = os.path.join(fdir, "gate-receipt.json")
    if not os.path.lexists(path):
        return "absent"
    if os.path.lexists(path) and not sdrlib.exact_name(path, root):  # addendum C.2 (b): exit 2 windows-case, never read
        raise gate_cannot(windows_case(path, root))
    text = read_text(path)
    if text.startswith(sdrlib.BOM):
        text = text[1:]
    bad = []
    try:
        rec = json.loads(text, object_pairs_hook=_no_duplicates)
    except DuplicateKey as exc:
        rec = None
        bad.append(str(exc))
    except (RecursionError, MemoryError, OverflowError):
        rec = None
        bad.append("it is nested or large beyond what the gate can read")
    except ValueError as exc:
        raise Unreadable(sdrlib.EXIT_CANNOT, "cannot gate: %s exists and cannot be read: %s" % (clean(path), clean(exc)))
    if rec is not None and not isinstance(rec, dict):
        raise Unreadable(sdrlib.EXIT_CANNOT, "cannot gate: %s is not a JSON object" % clean(path))
    if rec is not None:
        gs = rep.values("Gate")
        m = GATE_RE.match(gs[0]) if len(gs) == 1 else None
        if set(rec) != RECEIPT_KEYS:
            extra, lost = sorted(set(rec) - RECEIPT_KEYS), sorted(RECEIPT_KEYS - set(rec))
            bad.append("the keys are not the receipt's (%s)" % "; ".join(x for x in ("unknown: " + ", ".join(map(repr, extra)) if extra else "", "missing: " + ", ".join(lost) if lost else "") if x))
        if type(rec.get("schema")) is not int or rec.get("schema") != 1:
            bad.append("schema is %r, not 1" % (rec.get("schema"),))
        if type(rec.get("exit")) is not int or rec.get("exit") != 0:
            bad.append("exit is %r, not 0" % (rec.get("exit"),))
        if rec.get("feature") != feature:
            bad.append("feature is %r, not %r" % (rec.get("feature"), feature))
        if rec.get("gate") != "pass":
            bad.append("gate is %r, not 'pass'" % (rec.get("gate"),))
        if m is None or rec.get("command") != m.group(1):
            bad.append("command %r is not the report's Gate command" % (rec.get("command"),))
        if rep.code_hash is None or rec.get("codeHash") != rep.code_hash:
            bad.append("codeHash %r is not the report's Code hash" % (rec.get("codeHash"),))
        for key in ("base", "head"):
            if not same_commit(getattr(rep, key), rec.get(key)):
                bad.append("%s %r is not the report's %s" % (key, rec.get(key), key.capitalize()))
    if bad:
        raw.append(("receipt-disagrees", "; ".join(bad)))
    return "disagrees" if bad else "agrees"


def in_git(root):
    """True when root is the top of a git repository, False when it is in none. A root inside some other repository's
    subdirectory is exit 2: the bindings are computed from the repository's top."""
    r = sdrlib.git(root, "rev-parse", "--show-toplevel")
    if r.rc != 0 or not r.text:
        return False
    if os.path.realpath(r.text) != os.path.realpath(root):
        raise gate_cannot("%s is inside the git repository %s: run the gate from the project root" % (root, r.text))
    return True


def kernel(fn, *args):
    """A kernel call whose trouble (no main branch, rewritten history, git failing) is exit 2 with the gate's own prefix."""
    try:
        return fn(*args)
    except sdrlib.SdrExit as exc:
        if exc.message.startswith("cannot gate"):
            raise
        raise gate_cannot(exc.message)


def is_commit_name(root, token):
    """True when `token` (7 to 40 hex) is a commit's own abbreviated name here: not a tag or a branch that merely looks like hex
    (that resolves to some other commit, or to a tag object that is not a commit)."""
    if not kernel(sdrlib.commit_exists, root, token):
        return False
    full = kernel(sdrlib.resolve, root, token)
    return bool(full) and full.startswith(token)


def line_count_at(root, head, path):
    """The number of lines of `path` at commit `head`, or None when it is not a file there."""
    r = sdrlib.git(root, "cat-file", "blob", "%s:%s" % (head, path))
    if r.rc != 0:
        return None
    return r.out.count(b"\n") + (1 if r.out and not r.out.endswith(b"\n") else 0)


def dangling_citations(root, head, rep):
    """[detail] of every cited path:NN of the Criteria and Faults tables that is not at `head` (absent, or fewer than NN lines)."""
    cites, seen, bad = [], set(), []
    for rows, col in ((rep.criteria, "evidence"), (rep.faults, "evidence")):
        for r in rows or []:
            cites += citations(r[col])
    counts = {}
    for path, lo, hi in cites:
        if (path, lo, hi) in seen:
            continue
        seen.add((path, lo, hi))
        if path not in counts:
            counts[path] = line_count_at(root, head, path)
        if counts[path] is None:
            bad.append("%s:%d is cited but %s is not a file at %s" % (path, lo, path, head[:12]))
        elif max(lo, hi) > counts[path]:
            bad.append("%s:%d-%d is cited but %s has %d lines at %s" % (path, lo, hi, path, counts[path], head[:12]) if hi != lo else
                       "%s:%d is cited but %s has %d lines at %s" % (path, lo, path, counts[path], head[:12]))
    return bad


FROZEN_ADVICE = "Merge with a fast-forward or --no-ff, or re-verify on main."


def frozen_requirements(root, res, rep, b, mref):
    """[what failed] among the extra requirements of frozen mode (hardening, not proof: they raise the bar for a report forged
    from two unrelated old commits and a hash): spec.md and a fully done tasks.md exist at Head; the commit that first added
    specs/<feature>/ is Head or its ancestor; every Closed commit lies in Base..Head (an ancestor of Head, not of Base)."""
    failed, head, base = [], b.head, b.base
    for name in ("spec.md", "tasks.md"):
        r = sdrlib.git(root, "cat-file", "blob", "%s:%s/%s" % (head, res.dir, name))
        if r.rc != 0:
            failed.append("%s/%s does not exist at Head %s" % (res.dir, name, head[:12]))
        elif name == "tasks.md":
            done, open_ids, total = parse_tasks(r.out.decode("utf-8", "replace"))
            if open_ids or total == 0:
                failed.append("%s/tasks.md at Head %s has %s" % (res.dir, head[:12], "open tasks (%s)" % ", ".join(open_ids[:5]) if open_ids else "no task"))
    log = sdrlib.git(root, "log", "--diff-filter=A", "--format=%H", mref, "--", res.dir)
    first = log.text.split("\n")[-1].strip() if log.rc == 0 and log.text else ""
    if not first:
        failed.append("%s/ was never added in the history of %s" % (res.dir, mref))
    elif first != head and kernel(sdrlib.is_ancestor, root, first, head) is not True:
        failed.append("%s/ was first added by %s, which is not Head %s or its ancestor" % (res.dir, first[:12], head[:12]))
    for r in rep.findings or []:
        if r["closed"] in ("", "-") or not HEX_RE.fullmatch(r["closed"]) or not is_commit_name(root, r["closed"]):
            continue
        full = kernel(sdrlib.resolve, root, r["closed"])
        if kernel(sdrlib.is_ancestor, root, full, head) is True and kernel(sdrlib.is_ancestor, root, full, base) is not False:
            failed.append("%s: Closed %s is not in Base..Head (it is Base or older)" % (r["id"], r["closed"]))
    return failed


JUDGED_ARTIFACTS = ("spec.md", "plan.md", "tasks.md", "verification.md", "checklists/requirements.md")


def uncommitted_artifacts(root, dir_rel):
    """[(path, how)] of the files the gate JUDGES (spec.md, plan.md, tasks.md, verification.md and every checklists/*.md of the feature; never the receipt, which the
    gate does not judge) whose content in the working tree is not the content HEAD has: `modified` (git's own blob id of the file, as it would be committed, filters
    applied, differs from HEAD's), `not committed` (no such file at HEAD: untracked, ignored or only added) or `deleted` (at HEAD, gone from disk); and of those whose entry in
    the INDEX is not HEAD's although the file on disk is (`staged`: a change that was `git add`ed and the file then put back, or a staged removal, a rename counted as the
    removal it is; the index is read as `git diff --cached` reads it, so HERE an intent-to-add entry with no file on disk, which carries no content, is no change. `status`
    reads the index through `git ls-files`, which lists such an entry: an intent-to-add `spec.md` with no file on disk is a spec git has, and reads `refused`). The gate reads the working
    tree, and what a merge brings is the committed state: when disk, index and HEAD are the same file, 'done' describes what lands."""
    r = sdrlib.git(root, "ls-tree", "-r", "-z", "HEAD", "--", dir_rel + "/", literal=True)
    if r.rc != 0:
        raise gate_cannot("git could not list %s at HEAD: %s" % (dir_rel, clean(r.err)))
    prefix = dir_rel + "/"
    at_head = {}
    for rec in r.out.split(b"\0"):
        if rec:
            meta, _tab, path = rec.partition(b"\t")
            fields = meta.split()
            name = path.decode("utf-8", "surrogateescape")
            if len(fields) == 3 and name.startswith(prefix):
                at_head[name[len(prefix):]] = fields[2].decode("ascii", "replace")
    names = set(JUDGED_ARTIFACTS)
    cdir = os.path.join(root, dir_rel, "checklists")
    if os.path.isdir(cdir):
        names |= set("checklists/" + n for n in os.listdir(cdir) if n.endswith(".md"))
    names |= set(n for n in at_head if n.startswith("checklists/") and n.endswith(".md") and n.count("/") == 1)
    d = sdrlib.git(root, "diff", "--cached", "--no-ext-diff", "--no-renames", "--name-only", "-z", "HEAD", "--", dir_rel + "/", literal=True)
    if d.rc != 0:
        raise gate_cannot("git could not compare the index with HEAD for %s: %s" % (dir_rel, clean(d.err)))
    staged = set(n[len(prefix):] for n in (rec.decode("utf-8", "surrogateescape") for rec in d.out.split(b"\0") if rec) if n.startswith(prefix))
    names |= set(n for n in staged if n.startswith("checklists/") and n.endswith(".md") and n.count("/") == 1)
    out = []
    for name in sorted(names):
        rel = prefix + name
        problem = sdrlib.win_name_problem(rel)
        if problem:  # addendum C.1 (b): a name git holds that native Windows cannot (`x.md:y` opens a stream of x.md); None on POSIX
            raise gate_cannot("windows-name: %s %s: it cannot be read or written on native Windows; nothing was read" % (clean(rel), problem))
        on_disk = os.path.lexists(os.path.join(root, rel))
        if not on_disk:
            if name in at_head:
                out.append((rel, "deleted"))
        elif name not in at_head:
            out.append((rel, "not committed"))
        else:
            h = sdrlib.git(root, "hash-object", "--", rel)
            if h.rc != 0 or not h.text:
                raise gate_cannot("git could not hash %s: %s" % (clean(rel), clean(h.err)))
            if h.text != at_head[name]:
                out.append((rel, "modified"))
    seen = set(rel for rel, _how in out)
    for name in sorted(names):
        if name in staged and prefix + name not in seen:
            out.append((prefix + name, "staged"))  # the index is not HEAD and the file on disk is: nothing above saw it
    return out


# The refusal of a detached HEAD at an older commit of main whose copy of the feature differs. A detail is cut at 200 characters, so what to do comes FIRST and the two
# variable parts (the commit, the directory) LAST: a long feature name loses the end of its own name, never the instruction.
DETACHED_OLDER = "check out the main branch and ask the gate there: HEAD is detached at an older commit of main, and the feature's directory differs from main's tip (%s, %s/)"


def same_tree_at(root, one, other, dir_rel):
    """True when `dir_rel` is one and the same tree at the two commits (git's own object id of the directory); False when it differs or is missing at either."""
    a = sdrlib.git(root, "rev-parse", "--verify", "--quiet", "%s:%s" % (one, dir_rel))
    b = sdrlib.git(root, "rev-parse", "--verify", "--quiet", "%s:%s" % (other, dir_rel))
    return a.rc == 0 and b.rc == 0 and bool(a.text) and a.text == b.text


def declared_removals(text):
    """{task id} of the `- Removed: T<n> \u2014 <reason>` lines of tasks.md (REMOVED_RE), outside fences and HTML comments."""
    return set(m.group(1) for m in (REMOVED_RE.match(ln) for _n, ln in visible(text)) if m)


def task_ids(text):
    """{task id} of every task line of the text, done or open (task_entries: a box-less note about a ticked task is not one)."""
    return set(tid for _n, _kind, tid, _ln in task_entries(text) if tid is not None)


def task_history_findings(root, dir_rel, base, head, tasks_text, raw, res):
    """#37: the task ids the history of tasks.md held, compared with the tasks.md the gate judged. The ids are every task id of the base's
    `<dir>/tasks.md` (when the base holds one) and of the file at every commit of base..head that changes it (git rev-list; a commit where it is
    absent is skipped). The commits are listed with --full-history: git's default history simplification would skip a tasks commit on the side of a
    merge whose tree is the other parent's (`merge -s ours`). An id among them that the judged tasks.md lacks, and that no `- Removed: T<n> \u2014
    <reason>` line of it declares, is `task-removed`: a task is ticked when done, never deleted. A renumbered list (T003 written as T004) reads as a
    removal: a false red, the safe side. When the base holds no tasks.md and no commit of the range changes `<dir>/tasks.md` while changing nothing
    outside `<dir>/` BEFORE the first commit of the range (oldest first, in topological order) that changes a path outside `<dir>/` (the tasks step's
    commit; a merge commit, whose diff-tree lists nothing, neither counts nor ends the search), a deletion before the code commit could not be seen:
    WARNING tasks-unrecorded, never a refusal. Any git failure is exit 2, never a pass."""
    if tasks_text is None:
        return
    rel, prefix, cache = dir_rel + "/tasks.md", dir_rel + "/", {}

    def held_at(commit):
        if commit in cache:
            return cache[commit]
        cache[commit] = _held_at(commit)
        return cache[commit]

    def _held_at(commit):
        r = sdrlib.git(root, "ls-tree", "-z", commit, "--", rel, literal=True)
        if r.rc != 0:
            raise gate_cannot("git could not list %s at %s: %s" % (clean(rel), commit[:12], clean(r.err)))
        if not r.out.strip(b"\0"):
            return None
        b = sdrlib.git(root, "cat-file", "blob", "%s:%s" % (commit, rel), literal=True)
        if b.rc != 0:
            raise gate_cannot("git could not read %s at %s: %s" % (clean(rel), commit[:12], clean(b.err)))
        return task_ids(b.out.decode("utf-8", "replace"))

    r = sdrlib.git(root, "rev-list", "--full-history", "%s..%s" % (base, head), "--", rel, literal=True)
    if r.rc != 0:
        raise gate_cannot("git could not list the commits of %s..%s that change %s: %s" % (base[:12], head[:12], clean(rel), clean(r.err)))
    held = {}
    for commit in r.text.split():
        for tid in held_at(commit) or ():
            held.setdefault(tid, commit)
    at_base = held_at(base)
    recorded = False
    if at_base is None:
        order = sdrlib.git(root, "rev-list", "--reverse", "--topo-order", "%s..%s" % (base, head), literal=True)
        if order.rc != 0:
            raise gate_cannot("git could not list the commits of %s..%s: %s" % (base[:12], head[:12], clean(order.err)))
        for commit in order.text.split():
            d = sdrlib.git(root, "diff-tree", "--no-commit-id", "--name-only", "-r", "-z", commit, literal=True)
            if d.rc != 0:
                raise gate_cannot("git could not list the paths of %s: %s" % (commit[:12], clean(d.err)))
            paths = [x.decode("utf-8", "surrogateescape") for x in d.out.split(b"\0") if x]
            if not paths:
                continue   # a merge commit: diff-tree lists nothing for it, so it records nothing and changes no code of its own
            if any(not x.startswith(prefix) for x in paths):
                break      # the first commit that changes a path outside the feature's directory: a list committed after it was not recorded before the code
            if rel in paths and held_at(commit) is not None:
                recorded = True
                break
    for tid in at_base or ():
        held.setdefault(tid, base)
    gone = sorted(set(held) - task_ids(tasks_text) - declared_removals(tasks_text), key=lambda x: int(x[1:]))
    if gone:
        raw.append(("task-removed", "%d task(s) that a committed tasks.md held are gone from tasks.md with no \"- Removed: T<n> \u2014 <reason>\" line: %s%s (last held at %s)" % (
            len(gone), ", ".join(gone[:8]), " ..." if len(gone) > 8 else "", held[gone[0]][:12])))
    if at_base is None and not recorded:
        warn(res, "tasks-unrecorded", "no commit of %s..%s holds %s alone before its first commit outside %s (the tasks step's commit, speckit-cycle.md section 2b step 5)" % (base[:12], head[:12], rel, prefix))


def git_findings(root, rep, opts, raw, res, tasks_text=None):
    """The keys that need git: the binding of the code hash, the dirty tree, the cited lines, the Closed commits, the history of tasks.md
    (`tasks_text` is the judged tasks.md, None when it is missing)."""
    if opts.main is not None:
        # `--main` can only restate the configured main branch. Anything else (the feature branch, a tag, a remote ref, an abbreviated sha, a
        # ref spelled differently) moves where "main" is, and frozen mode against a moved main recomputes the RECORDED range and proves nothing
        # about the code at HEAD (a detached HEAD on the feature branch, `--main feat/x`: the code could be edited after the verification and still pass).
        configured = kernel(sdrlib.main_branch, root)
        named = opts.main[len("refs/heads/"):] if opts.main.startswith("refs/heads/") else opts.main
        if named != configured:
            raw.append(("main-not-configured", "--main %s is not the configured main branch (%s): the gate judged against %s instead" % (clean(opts.main), configured, configured)))
            opts = Opts(opts.parse_only, None, opts.survivors, opts.require_faults, opts.tier)
    b = kernel(sdrlib.binding_status, root, rep.code_hash if rep else None, rep.base if rep else None, rep.head if rep else None, opts.main)
    res.mode = b.mode
    if b.code != "malformed":
        for w in b.warnings:
            warn(res, "binding", w)
    if b.code == "nothing-to-verify":
        raw.append(("nothing-to-verify", b.detail))
    elif b.code == "stale":
        raw.append(("stale", "%s (recorded %s, now %s)" % (b.detail, b.expected, b.actual)))
    elif b.code == "frozen-unverifiable":
        raw.append(("frozen-unverifiable", "the report's verified Head is not in main's history, so nothing proves the report. %s (The verified commits are gone: a rebase or a squash after verifying, then a prune.)" % FROZEN_ADVICE))
    elif b.code == "frozen-mismatch":
        raw.append(("hash-mismatch", "%s (recorded %s, recomputed %s)" % (b.detail, b.expected, b.actual)))
    branch = b.mode == "branch"
    if b.mode == "frozen":
        # Frozen mode off the main branch's tip is a detached HEAD at an OLDER commit of main, and what is read from disk is that commit's files. They are the main branch's
        # only when specs/<feature>/ is the same tree at both commits: every check below then answers as it would on main. When it differs (main's tip may hold a FAIL report,
        # a reopened task, or no such directory any more) a `done` here would answer for a main branch that says something else: refused, whatever the report says.
        here, tip = kernel(sdrlib.resolve, root, "HEAD"), kernel(sdrlib.resolve, root, kernel(sdrlib.main_ref, root))
        if not here or not tip:
            raise gate_cannot("git could not name HEAD or the tip of the main branch")
        if here != tip and not same_tree_at(root, here, tip, res.dir):
            raw.append(("frozen-unverifiable", DETACHED_OLDER % (here[:12], res.dir)))
    if b.mode == "frozen" and rep is not None and b.code not in ("malformed", "frozen-unverifiable"):
        for what, tok in (("Base", rep.base), ("Head", rep.head)):
            # the kernel found a commit by that name, but a tag or a branch named like hex (`deadbee`) or an annotated tag's object id resolves too: frozen mode recomputes the RECORDED
            # range, so the name must be a commit's own (the same rule branch mode applies to Head)
            if isinstance(tok, str) and HEX_RE.fullmatch(tok) and not is_commit_name(root, tok):
                raw.append(("frozen-unverifiable", "the report's %s %s is not the name of a commit here (a tag or a branch spelled like hex, or a tag object's id), so the recorded range is not the one that was verified. %s" % (what, tok, FROZEN_ADVICE)))
    if b.mode == "frozen" and b.code != "frozen-unverifiable" and b.head:
        mref = opts.main if opts.main and opts.main.startswith("refs/") else "refs/heads/" + (opts.main or kernel(sdrlib.main_branch, root))
        on_main = kernel(sdrlib.is_ancestor, root, b.head, mref)
        if on_main is None:
            raise gate_cannot("git could not tell whether %s is an ancestor of %s" % (b.head[:12], mref))
        if on_main is False:
            raw.append(("frozen-unverifiable", "the report's verified Head %s is not in main's history (%s): an unmerged branch, or a rebase or squash after verifying. %s" % (b.head[:12], mref, FROZEN_ADVICE)))
        if on_main is True:
            for why in frozen_requirements(root, res, rep, b, mref):
                raw.append(("frozen-unverifiable", "frozen mode needs more than a hash that matches: %s. %s" % (why, FROZEN_ADVICE)))
    if branch:
        dirty = kernel(sdrlib.dirty_paths, root, sdrlib.TREE_EXCLUDE)
        if dirty:
            raw.append(("dirty-tree", "%d path(s) other than a feature's markdown or receipt under specs/ are uncommitted or untracked: %s%s" % (len(dirty), ", ".join(dirty[:5]), " ..." if len(dirty) > 5 else "")))
    if b.mode in ("branch", "frozen"):
        gone = uncommitted_artifacts(root, res.dir)
        if gone:
            raw.append(("artifact-uncommitted", "%d file(s) the gate judged are not the committed ones, and a merge brings only what is committed: %s%s. Commit them (alone, as specs/ files), or restore them" % (len(gone), ", ".join("%s (%s)" % g for g in gone[:5]), " ..." if len(gone) > 5 else "")))
    if b.mode in ("branch", "frozen") and b.base and b.head and b.code not in ("malformed", "frozen-unverifiable"):
        task_history_findings(root, res.dir, b.base, b.head, tasks_text, raw, res)   # #37: branch mode merge-base..HEAD, frozen mode the recorded Base..Head
    if rep is None:
        return
    head = rep.head if rep.head and HEX_RE.fullmatch(rep.head) and is_commit_name(root, rep.head) else None
    if branch and rep.head and HEX_RE.fullmatch(rep.head) and head is None:
        raw.append(("commits-missing", "Head %s is not a commit of this repository" % rep.head))
    if branch and head is not None and b.base and b.head:
        # Head is the CODE commit the gate ran on: it lies in merge-base..HEAD (never main's own commit or an older one, never another branch's)
        # and no code changed after it. The code hash covers a change after the last commit it names; this covers a Head set EARLIER than the hash
        # (the cited lines would then be checked at a commit that is not the code that was verified; when the hash is already `stale` that is the reason). A spec-only or receipt-only commit after Head is free.
        full, tip, mb = kernel(sdrlib.resolve, root, head), b.head, b.base
        inside, from_base = kernel(sdrlib.is_ancestor, root, full, tip), kernel(sdrlib.is_ancestor, root, mb, full)
        if inside is None or from_base is None:
            raise gate_cannot("git could not tell where the report's Head %s lies" % head[:12])
        if not inside or not from_base or full == mb:
            raw.append(("head-not-in-branch", "the report's Head %s is not in this branch's own range (%s..HEAD): it is main's commit, an older one, or another branch's" % (head[:12], mb[:12])))
        elif b.code == "fresh" and kernel(sdrlib.code_hash, root, full, tip) != sdrlib.EMPTY:
            raw.append(("head-before-code-change", "the code changed between the report's Head %s and HEAD %s: set Head to the last commit that changes the code and verify again" % (head[:12], tip[:12])))
    if head is not None:
        for d in dangling_citations(root, head, rep):
            raw.append(("evidence-dangling", d))
    for r in rep.findings or []:
        if r["closed"] in ("", "-") or not HEX_RE.fullmatch(r["closed"]):
            continue
        if not is_commit_name(root, r["closed"]):
            if head is not None:
                raw.append(("closed-unknown", "%s: Closed %s is not a commit of this repository" % (r["id"], r["closed"])))
            continue
        if head is None:
            continue
        anc = kernel(sdrlib.is_ancestor, root, r["closed"], head)
        if anc is None:
            raise gate_cannot("git could not tell whether %s is an ancestor of %s" % (r["closed"], head))
        if anc is False:
            raw.append(("closed-not-ancestor", "%s: Closed %s is not an ancestor of Head %s" % (r["id"], r["closed"], head[:12])))
        elif branch and b.base:
            old = kernel(sdrlib.is_ancestor, root, r["closed"], b.base)
            if old is None:
                raise gate_cannot("git could not tell whether %s is an ancestor of %s" % (r["closed"], b.base[:12]))
            if old is True:
                raw.append(("closed-not-ancestor", "%s: Closed %s is Base %s or older, so it is no commit of Base..Head (a finding is closed by a commit of this change)" % (r["id"], r["closed"], b.base[:12])))


def is_roadmap_name(name):
    """True for the file names under docs/ that feature-brief.py reads as the roadmap: ROADMAP.md and ROADMAP-*.md, never ROADMAP-INDEX.md."""
    return name == "ROADMAP.md" or (fnmatch.fnmatchcase(name, ROADMAP_SECTIONS) and name != ROADMAP_INDEX)


def roadmap_order(names):
    """docs/ROADMAP.md first, then the section files sorted, as feature-brief.py lists them."""
    return sorted(names, key=lambda n: (n != "ROADMAP.md", n))


def roadmap_on_disk(root):
    """[(path relative to root, text)] of the roadmap files the checkout has, read like every file the gate reads (a link, a file that is not UTF-8,
    one over MAX_BYTES or not a regular file cannot be read)."""
    docs = os.path.join(root, "docs")
    if not os.path.isdir(docs):
        return []
    names = roadmap_order(n for n in os.listdir(docs) if is_roadmap_name(n))
    return [("docs/" + n, read_if(os.path.join(docs, n), os.path.abspath(root))) for n in names]


def roadmap_at_main(root):
    """[(path, text)] of the roadmap files the tip of the configured main branch has committed, read through git (`ls-tree`, then `cat-file`), never from
    the working tree: a branch cannot rewrite them. A main that does not resolve, a listing or a blob git cannot give, a file that is not a regular file,
    is over MAX_BYTES or is not UTF-8 cannot be read."""
    mref = "refs/heads/" + sdrlib.main_branch(root)
    tip = sdrlib.resolve(root, mref)
    if not tip:
        raise sdrlib.Cannot("the main branch %s does not name a commit" % mref)
    r = sdrlib.git(root, "ls-tree", "-z", tip, "--", "docs/", literal=True)
    if r.rc != 0:
        raise sdrlib.Cannot("git could not list docs/ at %s: %s" % (mref, clean(r.err)))
    found = {}
    for rec in r.out.split(b"\0"):
        if not rec:
            continue
        meta, _tab, path = rec.partition(b"\t")
        mode, kind, blob = (meta.decode("ascii", "replace").split() + ["", "", ""])[:3]
        rel = path.decode("utf-8", "surrogateescape")
        if not rel.startswith("docs/") or not is_roadmap_name(rel[len("docs/"):]):
            continue
        if kind != "blob" or mode not in ("100644", "100755"):
            raise sdrlib.Cannot("%s at %s is not a regular file (git mode %s, a %s)" % (clean(rel), mref, clean(mode), clean(kind)))
        size = sdrlib.gitq(root, "cat-file", "-s", blob)
        if not size or not size.isdigit():
            raise sdrlib.Cannot("git could not size %s at %s" % (clean(rel), mref))
        if int(size) > MAX_BYTES:
            raise sdrlib.Cannot("%s at %s is larger than %d bytes" % (clean(rel), mref, MAX_BYTES))
        body = sdrlib.git(root, "cat-file", "blob", blob)
        if body.rc != 0:
            raise sdrlib.Cannot("git could not read %s at %s: %s" % (clean(rel), mref, clean(body.err)))
        text = body.out.decode("utf-8")
        if "\x00" in text:
            raise sdrlib.Cannot("%s at %s is binary (it holds a NUL byte)" % (clean(rel), mref))
        found[rel[len("docs/"):]] = text
    return [("docs/" + n, found[n]) for n in roadmap_order(found)]


@functools.lru_cache(maxsize=4)
def feature_brief(path):
    """feature-brief.py loaded from `path` (beside THIS file, never through sdrlib.load_sibling, which resolves beside sdrlib: a planted copy of the gate
    must read its own tree's feature-brief) under a private name. It reconfigures the streams it finds when it loads, so it is shown two that are not
    the gate's."""
    spec = importlib.util.spec_from_file_location("speckit_gate_feature_brief", path)
    if spec is None or spec.loader is None:
        raise sdrlib.Cannot("%s cannot be loaded" % path)
    mod = importlib.util.module_from_spec(spec)
    saved = sys.stdout, sys.stderr
    try:
        sys.stdout = sys.stderr = io.StringIO()
        spec.loader.exec_module(mod)
    finally:
        sys.stdout, sys.stderr = saved
    return mod


def read_tier(root, feature, res):
    """([(tier, origin)] read from the roadmap, True when at least one roadmap file exists in a source read). The sources: main's committed copy (branch
    mode only: --parse-only asks git nothing) and the checkout's. Every failure to read or parse one of them is TierUnreadable, raised HERE and nowhere else."""
    try:
        sources = [("the checkout's", roadmap_on_disk(root))]
        if res.mode == "branch":
            sources.insert(0, ("main's", roadmap_at_main(root)))
        found, any_file = [], False
        for label, texts in sources:
            if not texts:
                continue
            any_file = True
            tier, origin = feature_brief(os.path.join(os.path.dirname(os.path.abspath(__file__)), "feature-brief.py")).tier_in_texts(texts, feature)
            if tier is not None:
                found.append((tier, "%s %s" % (label, origin)))
        return found, any_file
    except (sdrlib.SdrExit, SystemExit, OSError, ValueError, ImportError, SyntaxError) as exc:
        why = getattr(exc, "message", None) or (("feature-brief.py exited %s" % exc.code) if isinstance(exc, SystemExit) else str(exc))
        why = why[len("cannot gate: "):] if why.startswith("cannot gate: ") else why  # a wrapped gate refusal keeps one prefix, never two
        raise TierUnreadable(sdrlib.EXIT_CANNOT, "cannot gate: the risk tier cannot be read from the roadmap: %s" % " ".join(clean(why, 400).splitlines()))


def tier_findings(root, feature, rep, opts, raw, res):
    """The rules of the risk tier, after git_findings (the mode is known only there). A Faults row is required when --require-faults is passed (every
    mode, as in 4.0.1) or when the tier is A or B in branch mode or --parse-only; at tier A in those modes a report whose Verifier is self-verified is
    refused (verifier-not-independent; the warning self-verified still prints). The tier is the highest of the roadmap's and --tier's; a feature no
    roadmap names has none (no tier rule) and, when a roadmap file exists, WARNING tier-unknown. Frozen mode reads nothing here."""
    rows = rep.faults or []
    tier, origin = None, None
    if res.mode in TIER_MODES:
        found, any_file = read_tier(root, feature, res)
        named = bool(found)
        if opts.tier:
            found.append((opts.tier, "--tier %s" % opts.tier))
        if found:
            tier, origin = max(found, key=lambda s: TIER_RANK[s[0]])
        if any_file and not named:
            warn(res, "tier-unknown", "a roadmap file exists and no `### %s` entry is in it: no risk tier was read from the roadmap" % feature)
    required = opts.require_faults or (tier in FAULT_TIERS and res.mode in TIER_MODES)
    if required and not rows:
        if tier in FAULT_TIERS and res.mode in TIER_MODES:
            raw.append(("faults-missing", "tier %s (%s): no Faults row; run V5 (references/verifier.md, section 3) and write the rows it gave" % (tier, origin)))
        else:
            raw.append(("faults-missing", "--require-faults and the report has no Faults table"))
    ver = rep.values("Verifier")
    word = VERIFIER_RE.fullmatch(ver[0]) if len(ver) == 1 else None
    if tier in INDEPENDENT_TIERS and res.mode in TIER_MODES and word and word.group(1) == "self-verified":
        raw.append(("verifier-not-independent", "tier %s (%s): the Verifier is self-verified; a separate agent or a person verifies the feature again (references/verifier.md, section 1)" % (tier, origin)))


def walk_features(root, res):
    """The list `walk.features` of docs/process/pipeline.json, or None when the walk is not read: main's committed copy in branch mode (sdrlib.config,
    never the working tree), the checkout's under --parse-only, nothing in frozen mode. A file or a `walk` key that is absent is []; a file that is not
    JSON or not an object, or a `walk` that is not an object with a list `features`, is WalkUnreadable (exit 2)."""
    if res.mode not in WALK_MODES:
        return None
    where = "main's" if res.mode == "branch" else "the checkout's"
    try:
        if res.mode == "branch":
            cfg = sdrlib.config(root)
        else:
            text = read_if(os.path.join(root, *sdrlib.CONFIG_PATH.split("/")), os.path.abspath(root))
            if text is None:
                return []
            cfg = json.loads(text)
            if not isinstance(cfg, dict):
                raise ValueError("it is not an object")
    except (sdrlib.SdrExit, ValueError, RecursionError) as exc:
        why = getattr(exc, "message", None) or str(exc)
        why = why[len("cannot gate: "):] if why.startswith("cannot gate: ") else why
        raise WalkUnreadable(sdrlib.EXIT_CANNOT, "cannot gate: %s %s cannot be read for walk.features: %s" % (where, sdrlib.CONFIG_PATH, " ".join(clean(why, 300).splitlines())))
    if "walk" not in cfg:  # only a MISSING key is absent: null, a list or a word is refused
        return []
    walk = cfg["walk"]
    if not isinstance(walk, dict) or not isinstance(walk.get("features"), list):
        raise WalkUnreadable(sdrlib.EXIT_CANNOT, "cannot gate: %s %s has a `walk` that is not an object with a list `features`: %s" % (where, sdrlib.CONFIG_PATH, clean(json.dumps(walk), 120)))
    return walk["features"]


def walk_findings(root, feature, rep, raw, res):
    """#8: a feature listed in `walk.features` (walk_features says which copy) needs ONE line `**Walked**: <url> <n> scenarios, <m> screenshots` with n of
    1 or more and m equal to n; anything else is walk-missing. A feature that is not listed is judged as before, whatever its report says about a walk."""
    features = walk_features(root, res)
    if not features or feature not in features:
        return
    where = "main's" if res.mode == "branch" else "the checkout's"
    lines = rep.walked
    if not lines:
        raw.append(("walk-missing", "%s %s lists %s in walk.features and the report has no **Walked** line: walk it (references/browser-walk.md) and write the line" % (where, sdrlib.CONFIG_PATH, feature)))
        return
    if len(lines) > 1:
        raw.append(("walk-missing", "malformed: the report has %d **Walked** lines; it has one" % len(lines)))
        return
    m = WALKED_RE.match(lines[0])
    if not m:
        raw.append(("walk-missing", "malformed: %s is not `**Walked**: <url> <n> scenarios, <m> screenshots` with n of 1 or more" % clean(lines[0], 120)))
    elif int(m.group(2)) != int(m.group(3)):
        raw.append(("walk-missing", "malformed: %s scenarios and %s screenshots; one screenshot per scenario" % (m.group(2), m.group(3))))


def check_feature(root, feature, opts=None):
    """Judge one feature: a Result whose refusals are EVERY reason, in the order of REFUSALS. Raises SdrExit(2) when the gate
    cannot decide. Under `opts.parse_only` (asked for explicitly) nothing that needs git is checked and the first line says so; a
    project that is not a git repository is exit 2 unless it is asked for."""
    opts = opts or Opts()
    fdir = resolve_feature_dir(root, feature)
    if fdir is None:
        raise gate_cannot("no feature directory specs/%s under %s" % (feature, root))
    res = Result(feature, "specs/" + os.path.basename(fdir))
    links = symlinks_below(root, fdir)
    if links:
        # nothing is read through a link: the refusal stands alone (judging the rest would mean opening files a link may point out of the repository)
        res.refusals.append(("symlink-refused", clean("; ".join(links[:5]) + " is a symbolic link; replace it with a regular file")))
        res.note = ""
        return res
    use_git = False
    if not opts.parse_only:
        use_git = kernel(in_git, root)
        if not use_git:
            raise gate_cannot("%s is not a git repository: nothing binds the report to code (pass --parse-only to read the files alone)%s" % (root, sdrlib.repository_refusal(root)))
        elif not os.path.isdir(os.path.join(root, ".specify")):
            raise gate_cannot("no .specify/ directory under %s: Spec Kit is not installed here" % root)
        else:
            res.note = ""
    f = load_files(fdir, os.path.abspath(root))
    raw = []
    reqs = artifact_findings(f, raw, res)
    rep = None
    if f.report is None:
        raw.append(("no-report", "verification.md is missing"))
    else:
        try:
            rep = parse_report(f.report)
        except (RecursionError, MemoryError, OverflowError):
            raise Unreadable(sdrlib.EXIT_CANNOT, "cannot gate: verification.md cannot be parsed (it is nested or large beyond what the gate can read)")
        if rep.fence_open:
            raw.append(("fence-open", "verification.md leaves a fenced block open (the rest of the file is hidden)"))
        if rep.comment_open:
            raw.append(("fence-open", "verification.md leaves an HTML comment open (the rest of the file is hidden)"))
        hidden = hidden_open_rows(f.report, True)
        if hidden:
            warn(res, "hidden-open-row", "verification.md, line %d, is inside an HTML comment: %s" % (hidden[0][0], clean(hidden[0][1], 60)))
        verdict_findings(rep, feature, raw, res)
        criteria_findings(rep, reqs, raw, res)
        fault_findings(rep, opts, raw, res)
        finding_findings(rep, raw, res)
        res.receipt = receipt_findings(fdir, feature, rep, raw, os.path.abspath(root))
    if use_git:
        git_findings(root, rep, opts, raw, res, f.tasks)
    if rep is not None:
        tier_findings(root, feature, rep, opts, raw, res)
        walk_findings(root, feature, rep, raw, res)
    settle(res, raw)
    return res


# ---------------------------------------------------------------------------
# The corpus (maintainer): scripts/fixtures/speckit, run in process in parse-only mode
# ---------------------------------------------------------------------------

CORPUS_FEATURE = "sample"
CORPUS_COLUMNS = 6


def split_list(cell):
    return set() if cell in ("", "-") else set(x for x in cell.split(",") if x)


def expected_rows(fixtures_dir):
    """{id: {exit, keys, warnings, flags, note}} from EXPECTED.tsv (one level above cases/). A missing or malformed key is exit 2."""
    path = os.path.join(fixtures_dir, "EXPECTED.tsv")
    if not os.path.isfile(path):
        raise gate_cannot("no EXPECTED.tsv in %s" % fixtures_dir)
    rows = {}
    for n, line in enumerate(read_text(path).splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        cols = line.split("\t")
        if len(cols) != CORPUS_COLUMNS or cols[1] not in ("0", "1"):
            raise gate_cannot("EXPECTED.tsv line %d is not id, exit (0 or 1), keys, warnings, flags, note" % n)
        if cols[0] in rows:
            raise gate_cannot("EXPECTED.tsv names the case %s twice" % cols[0])
        rows[cols[0]] = {"exit": int(cols[1]), "keys": split_list(cols[2]), "warnings": split_list(cols[3]), "flags": cols[4], "note": cols[5]}
    return rows


def build_case(fixtures_dir, cid, dest):
    """The project of one case under `dest`: the base, minus the case's `delete` list, plus its verification.md, plus its overlay (into the feature directory), plus its project/ (into the project root)."""
    shutil.copytree(os.path.join(fixtures_dir, "base"), dest)
    sample = os.path.join(dest, "specs", CORPUS_FEATURE)
    cdir = os.path.join(fixtures_dir, "cases", cid)
    for entry in sorted(os.listdir(cdir)):
        if entry not in ("verification.md", "overlay", "project", "delete", "links"):
            raise ValueError("the case holds %r, which is neither verification.md, overlay/, project/, delete nor links" % entry)
    gone = os.path.join(cdir, "delete")
    if os.path.isfile(gone):
        for rel in read_text(gone).splitlines():
            target = os.path.normpath(os.path.join(sample, rel))
            if not rel.strip() or not target.startswith(sample + os.sep) or not os.path.isfile(target):
                raise ValueError("delete names %r, which is not a file of the base feature" % rel)
            os.remove(target)
    if os.path.isfile(os.path.join(cdir, "verification.md")):
        shutil.copyfile(os.path.join(cdir, "verification.md"), os.path.join(sample, "verification.md"))
    over = os.path.join(cdir, "overlay")
    for here, _dirs, names in os.walk(over):
        for n in names:
            rel = os.path.relpath(os.path.join(here, n), over)
            os.makedirs(os.path.dirname(os.path.join(sample, rel)), exist_ok=True)
            shutil.copyfile(os.path.join(here, n), os.path.join(sample, rel))
    whole = os.path.join(cdir, "project")  # `project/`: files laid over the project root (overlay/ lands in the feature directory), e.g. docs/process/pipeline.json
    for here, _dirs, names in os.walk(whole):
        for n in names:
            rel = os.path.relpath(os.path.join(here, n), whole)
            os.makedirs(os.path.dirname(os.path.join(dest, rel)), exist_ok=True)
            shutil.copyfile(os.path.join(here, n), os.path.join(dest, rel))
    ties = os.path.join(cdir, "links")  # `links`: one `<name> -> <target>` per line, both relative to the feature directory; the name becomes a symbolic link
    if os.path.isfile(ties):
        for ln in read_text(ties).splitlines():
            name, _arrow, target = ln.partition(" -> ")
            at = os.path.join(sample, name)
            if not name.strip() or not target.strip() or not os.path.normpath(at).startswith(sample + os.sep) or not os.path.exists(os.path.join(sample, target)):
                raise ValueError("links names %r, which is not `<name> -> <existing file of the feature>`" % ln)
            if os.path.lexists(at):
                os.remove(at)
            os.symlink(target, at)


def corpus_opts(flags):
    """The Opts a row's flags column names, read by the real parser so a flag spelled wrong fails the row."""
    args = build_parser().parse_args(["check", CORPUS_FEATURE, "--root", ".", "--parse-only"] + (shlex.split(flags) if flags != "-" else []))
    return Opts(True, args.main, args.survivors, args.require_faults, args.tier)


def run_corpus(fixtures_dir):
    """[(id, ok, detail)]: every case built in a temporary directory and judged in process in parse-only mode. A case with no
    row, a row with no case, and a key of REFUSALS (mode always) that no row names are failures too."""
    rows = expected_rows(fixtures_dir)
    cdir = os.path.join(fixtures_dir, "cases")
    on_disk = sorted(os.listdir(cdir)) if os.path.isdir(cdir) else []
    out = []
    out += [(c, False, "a case directory with no row in EXPECTED.tsv") for c in on_disk if c not in rows]
    out += [(c, False, "a row of EXPECTED.tsv with no case directory") for c in sorted(rows) if c not in on_disk]
    for cid in sorted(c for c in rows if c in on_disk):
        want = rows[cid]
        tmp = tempfile.mkdtemp(prefix="speckit-corpus-")
        try:
            dest = os.path.join(tmp, "proj")
            build_case(fixtures_dir, cid, dest)
            res = check_feature(dest, CORPUS_FEATURE, corpus_opts(want["flags"]))
            got = {"exit": res.exit, "keys": set(res.keys), "warnings": set(res.warning_words)}
            bad = ["%s was %s, expected %s" % (k, sorted(got[k]) if isinstance(got[k], set) else got[k], sorted(want[k]) if isinstance(want[k], set) else want[k])
                   for k in ("exit", "keys", "warnings") if got[k] != want[k]]
            out.append((cid, not bad, "; ".join(bad)))
        except (ValueError, OSError, sdrlib.SdrExit) as exc:
            out.append((cid, False, "the case could not be judged: %s" % clean(getattr(exc, "message", exc))))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    named = set().union(*[r["keys"] for r in rows.values()]) if rows else set()
    out += [(k, False, "a key of the table with no corpus case naming it") for k, (mode, _m) in REFUSALS.items() if mode == "always" and k not in named]
    return out


def cmd_corpus(args):
    if not os.path.isdir(args.fixtures_dir):
        raise gate_cannot("%s is not a directory" % args.fixtures_dir)
    n = len(expected_rows(args.fixtures_dir))
    if n == 0:
        raise gate_cannot("EXPECTED.tsv has no case: an empty corpus is not a pass")
    failed = [(c, d) for c, ok, d in run_corpus(args.fixtures_dir) if not ok]
    for c, d in failed:
        say("case %s: %s" % (clean(c), d))
    if failed:
        sdrlib.summary(NAME, "corpus %d cases, %d failed" % (n, len(failed)))
        return 1
    sdrlib.summary(NAME, "corpus %d cases ok" % n)
    return 0


# ---------------------------------------------------------------------------
# status: where a feature stands, read-only
# ---------------------------------------------------------------------------

STATES = ("absent", "specified", "planned", "tasked", "building", "built-unverified", "refused", "done")


def tree_holds(root, commit, rel):
    """True when the tree of `commit` holds the path `rel`, False when it does not: git then answers cleanly (`git ls-tree` exits 0 and prints the entry, or nothing).
    Any other exit is a git that could not answer (a tree object it cannot read): exit 2, never "it is not there". `git rev-parse <commit>:<path>` is not asked,
    because it exits 1 in silence for a path that is not there AND for a tree it cannot read (observed: both are exit 1 with nothing on stderr)."""
    r = sdrlib.git(root, "ls-tree", "-z", commit, "--", rel, literal=True)
    if r.rc != 0:
        raise gate_cannot("git could not read %s at %s: %s" % (rel, commit[:12], clean(r.err)))
    return bool(r.out)


def main_ref_or_none(root):
    """refs/heads/<the main branch>, or None for a repository in which neither `main` nor `master` resolves to a commit (nothing is merged anywhere). A main branch
    that resolves and whose configuration does not read (its pipeline.json is not JSON, `mainBranch` is empty) is exit 2: it is not "no main branch", and its tip may
    hold the spec. A LIMIT, stated in the references: a ref that names a commit object git cannot read, or that holds no object name (git ignores it as broken), does
    not resolve, so it reads as no main branch."""
    if not any(kernel(sdrlib.resolve, root, "refs/heads/" + cand) for cand in sdrlib.MAIN_REF_FALLBACKS):
        return None
    return kernel(sdrlib.main_ref, root)


def spec_in_git(root, feature):
    """[where] git has specs/<feature>/spec.md, whatever this tree holds: `at HEAD`, `in the index`, `at the main branch's tip`. [] when it has it at none of the three, when
    `root` is not the top of a repository git reads, or when `feature` is not a feature name. A feature git has is never `absent`: its spec is deleted on disk or in a
    commit of this branch, or left out of a sparse checkout. A repository with no commit yet has nothing at HEAD, and one with no main branch is asked about HEAD and the
    index only. A git that cannot answer (a TREE object or an index it cannot read, a main branch whose configuration does not read) is exit 2, never []: `absent` is an answer
    git gave. Not looked for: a spec only a tag, another branch or a stash has. A LIMIT: a COMMIT object git cannot read, at HEAD or at the main branch's tip, does not
    resolve, and so reads as "nothing there" (the answer a damaged repository gave before, too)."""
    if not FEATURE_RE.fullmatch(feature or "") or feature in (".", ".."):
        return []
    try:
        if not in_git(root):
            return []
    except sdrlib.SdrExit:
        return []
    rel, found = "specs/%s/spec.md" % feature, []
    here = kernel(sdrlib.resolve, root, "HEAD")
    if here and tree_holds(root, here, rel):
        found.append("at HEAD")
    listed = sdrlib.git(root, "ls-files", "--", rel, literal=True)
    if listed.rc != 0:
        raise gate_cannot("git could not read the index for %s: %s" % (rel, clean(listed.err)))
    if listed.text:
        found.append("in the index")
    mref = main_ref_or_none(root)
    tip = kernel(sdrlib.resolve, root, mref) if mref else None
    if tip and tree_holds(root, tip, rel):
        found.append("at the main branch's tip")
    return found


def tolerant(path, root):
    """(text or None, True when the file exists but cannot be read)."""
    try:
        return read_if(path, root), False
    except Unreadable:
        return None, True


def status_of(root, feature, opts=None):
    """The state of one feature as a dict (IF 9.8), never writing. The order when a report exists: `refused` and `done` win
    over `building` (a verdict exists, so what is judged is the verdict, not the task count). A report that cannot be read
    is `report: unreadable` and `exit: 2` in the line; the process still exits 0, because it read what it could. `absent` means
    git does not have the feature's spec.md either: one that is missing from this tree while git has it (`spec_in_git`) is
    `refused`, with `exit` what `check` says (2 when the whole directory is missing). The offline reading (`--parse-only`) asks git nothing."""
    opts = opts or Opts()
    fdir = resolve_feature_dir(root, feature)
    out = {"feature": feature, "dir": "specs/%s" % feature, "state": "absent", "mode": "n/a", "markers": 0,
           "tasksDone": 0, "tasksTotal": 0, "report": "none", "exit": 2}
    if fdir is None:
        if not opts.parse_only and spec_in_git(root, feature):
            out["state"] = "refused"
        return out
    out["dir"] = "specs/" + os.path.basename(fdir)
    have = {n: os.path.lexists(os.path.join(fdir, n)) for n in ("spec.md", "plan.md", "tasks.md", "verification.md")}
    texts, bad = {}, set()
    for n in ("spec.md", "plan.md", "tasks.md", "verification.md"):
        texts[n], broken = tolerant(os.path.join(fdir, n), os.path.abspath(root))
        if broken:
            bad.add(n)
    out["markers"] = sum(len(find_markers(texts[n])) for n in ("spec.md", "plan.md") if texts[n] is not None)
    done, _open, total = parse_tasks(texts["tasks.md"]) if texts["tasks.md"] is not None else (0, [], 0)
    out["tasksDone"], out["tasksTotal"] = done, total
    unbound = False
    try:
        if not opts.parse_only and not kernel(in_git, root):
            # No repository: `check` would exit 2 (nothing binds the report to code). status still reads the files, but its state
            # can never be `done`, and its exit says what check would say.
            unbound = True
            res = check_feature(root, feature, Opts(True, opts.main, opts.survivors, opts.require_faults, opts.tier))
        else:
            res = check_feature(root, feature, opts)
    except Unreadable:
        res = None
    out["exit"] = 2 if res is None or unbound else res.exit
    offline = unbound or opts.parse_only  # no git binding was applied (no repository, or `--parse-only`, an offline parse): a pass of that kind is never `done`
    out["mode"] = res.mode if res is not None and res.mode in ("branch", "frozen") else "n/a"
    if have["verification.md"]:
        if "verification.md" in bad:
            out["report"] = "unreadable"
        elif res is not None and "stale" in res.keys:
            out["report"] = "stale"
        else:
            out["report"] = "pass" if res is not None and res.verdict == "pass" else "fail"
    if not have["spec.md"]:
        state = "refused" if not opts.parse_only and spec_in_git(root, feature) else "absent"
    elif have["verification.md"] and res is not None:
        state = ("built-unverified" if offline else "done") if res.exit == 0 else "refused"
    elif not have["plan.md"]:
        state = "specified"
    elif not have["tasks.md"]:
        state = "planned"
    elif total == 0 or done == 0:
        state = "tasked"
    elif done < total or stray_boxes(texts["tasks.md"]):
        state = "building"
    else:
        state = "built-unverified"
    if state not in STATES:
        raise AssertionError("unknown state %s" % state)
    out["state"] = state
    return out


def cmd_status(args):
    st = status_of(args.root, args.feature, Opts(args.parse_only))
    line = sdrlib.canonical(st)
    summary = "%s: status %s %s" % (NAME, args.feature, st["state"])
    say(line)
    say(summary, sys.stderr if args.json else sys.stdout)
    return 0


# ---------------------------------------------------------------------------
# Output and the command line
# ---------------------------------------------------------------------------


def pass_line(res):
    h = (res.code_hash or "none")
    h = h[len("sha256:"):] if h.startswith("sha256:") else h
    if res.mode == "parse-only":  # G-F12: nothing bound the report to code, so the last line says what `status --parse-only` says: it is not a `done`
        return "%s: %s built-unverified (parse-only mode: the files read clean, the code is not judged, %d/%d tasks, %d criteria)%s" % (
            NAME, res.feature, res.tasks_done, res.tasks_total, res.criteria, (" (warnings: %s)" % ", ".join(res.moved) if res.moved else ""))
    line = "%s: %s done (%s mode, %d/%d tasks, %d criteria, %s)" % (NAME, res.feature, res.mode, res.tasks_done, res.tasks_total, res.criteria, h[:12])
    return line + (" (warnings: %s)" % ", ".join(res.moved) if res.moved else "")


def render_check(res, as_json):
    """(stdout lines, stderr lines) of a check. The summary line is last on stdout (stderr under --json)."""
    summary = pass_line(res) if res.exit == 0 else "%s: %s not done (%d refusals)" % (NAME, res.feature, len(res.refusals))
    if as_json:
        obj = {"feature": res.feature, "exit": res.exit, "mode": res.mode,
               "refusals": [{"key": k, "detail": d} for k, d in res.refusals],
               "warnings": ["%s: %s" % w for w in res.warnings],
               "codeHash": res.code_hash, "tasksDone": res.tasks_done, "tasksTotal": res.tasks_total}
        return [sdrlib.canonical(obj)], [summary]
    out = [res.note] if res.note else []
    out += ["refused: %s: %s" % r for r in res.refusals]
    out += ["WARNING %s: %s" % w for w in res.warnings]
    if res.exit == 0:
        out.append("Auto-decided: %d" % res.auto_decided)
    return out + [summary], []


def cmd_check(args):
    res = check_feature(args.root, args.feature, Opts(args.parse_only, args.main, args.survivors, args.require_faults, args.tier))
    out, err = render_check(res, args.json)
    for ln in out:
        say(ln)
    for ln in err:
        say(ln, sys.stderr)
    return res.exit


def cmd_hash(args):
    """The code hash of (merge-base(main, HEAD), HEAD): sha256:<hex> and exit 0, or `empty` on stderr and exit 1."""
    if not FEATURE_RE.fullmatch(args.feature or ""):
        raise gate_cannot("%r is not a feature name" % clean(args.feature))
    windows_name_refusal(args.feature)
    if not kernel(in_git, args.root):
        raise gate_cannot("%s is not a git repository%s" % (args.root, sdrlib.repository_refusal(args.root)))
    h = kernel(lambda: sdrlib.code_hash(args.root, sdrlib.branch_base(args.root, "HEAD"), "HEAD"))
    if h == sdrlib.EMPTY:
        say("empty", sys.stderr)
        sdrlib.summary(NAME, "hash empty: nothing but artifacts (feature markdown and receipt, docs/ markdown, the constitution) differs from main")
        return 1
    say(h)
    sdrlib.summary(NAME, "hash %s" % h[len("sha256:"):len("sha256:") + 12])
    return 0


SHARD_RE = re.compile(r"([1-9][0-9]*)/([1-9][0-9]*)", re.ASCII)   # --shard I/N: plain decimal integers, no sign, no leading zero
SHARD_MAX = 16


def shard_arg(text):
    """(I, N) of `--shard I/N`: integers with 1 <= I <= N and 2 <= N <= SHARD_MAX; anything else is a usage error (exit 2)."""
    m = SHARD_RE.fullmatch(text or "")
    if not m or not (2 <= int(m.group(2)) <= SHARD_MAX and 1 <= int(m.group(1)) <= int(m.group(2))):
        raise gate_cannot("usage: --shard takes I/N, integers with 1 <= I <= N and 2 <= N <= %d, not %r" % (SHARD_MAX, clean(text)))
    return int(m.group(1)), int(m.group(2))


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise gate_cannot("usage: %s" % message)


def build_parser():
    ap = Parser(prog=NAME, description="The completion gate for a feature built with Spec Kit. Exit 0 done, 1 not done, 2 could not gate.")
    ap.add_argument("--selftest", action="store_true", help="run the self-test: every case and every planted defect")
    ap.add_argument("--only", default=None, help="with --selftest: only the cases whose name contains TEXT")
    ap.add_argument("--quick", action="store_true", help="with --selftest: skip the real-git matrix and running the planted defects (the plant table is still checked)")
    ap.add_argument("--shard", default=None, metavar="I/N", help="with --selftest (never with --only): run part I of N (2 <= N <= 16): the cases whose name hashes to I and the planted defects whose first killer is one of them, each with all its killers")
    sub = ap.add_subparsers(dest="cmd")
    for name in ("check", "status", "hash"):
        p = sub.add_parser(name, help="%s one feature" % name)
        p.add_argument("feature")
        p.add_argument("--root", default=".")
        if name != "hash":
            p.add_argument("--json", action="store_true")
            p.add_argument("--parse-only", action="store_true")
        if name == "check":
            p.add_argument("--main", default=None)
            p.add_argument("--survivors", choices=SURVIVORS, default="blocker")
            p.add_argument("--require-faults", action="store_true")
            p.add_argument("--tier", choices=("A", "B", "C"), default=None)
    p = sub.add_parser("corpus", help="maintainer: run the report corpus in process")
    p.add_argument("fixtures_dir")
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.shard is not None:   # checked before anything runs: a shard is a fixed part of the whole self-test, never of a selection
        if not args.selftest:
            raise gate_cannot("usage: --shard needs --selftest (it chooses one part of the self-test)")
        if args.only is not None:
            raise gate_cannot("usage: --shard and --only cannot be given together (a shard is a fixed part of every case and planted defect)")
        args.shard = shard_arg(args.shard)
    if args.selftest:
        with sdrlib.git_isolation():  # the selftest's repositories are its own, whatever the caller's GIT_* and TMPDIR are
            return selftest(args)
    if args.cmd is None:
        raise gate_cannot("usage: a subcommand is required (check, status, hash, corpus)")
    if args.cmd == "check":
        return cmd_check(args)
    if args.cmd == "corpus":
        return cmd_corpus(args)
    if args.cmd == "hash":
        return cmd_hash(args)
    return cmd_status(args)


def plant_table_problems(plants, case_names):
    """[problem] of a self-test plant table, in plant order: a killer that is no case, a plant that names no killer, an id used by more than one plant."""
    problems, seen = [], set()
    for pid, _what, _old, _new, killers in plants:
        if pid in seen:
            problems.append("planted %s: the id is used by more than one plant" % pid)
        seen.add(pid)
        if not killers:
            problems.append("planted %s: names no killer" % pid)
        for k in killers:
            if k not in case_names:
                problems.append("planted %s: killer %s is no case" % (pid, k))
    return problems



#@@SELFTEST@@
# ---------------------------------------------------------------------------
# --selftest: every case builds its own directory or repository; every planted defect is an edit of THIS file's code above
# the marker line, run in process, and is killed only when a named case FAILS (a crash is not a kill).
# ---------------------------------------------------------------------------

MARKER_LINE = "#@@" + "SELFTEST" + "@@"
SELFTEST_FILE = os.path.abspath(__file__)

T_BASE = "3f2a9c1d0b7e4a55c6d8e9f01234567890abcdef"
T_HEAD = "9a8b7c6d5e4f30211a2b3c4d5e6f708192a3b4c5"
T_HASH = "sha256:0f1e2d3c4b5a69788796a5b4c3d2e1f00112233445566778899aabbccddeeff0"
T_ROWS = [("FR-001", "yes", "tests/test_notes.py::test_create", "src/notes.py:42; tests/test_notes.py:10"),
          ("FR-002", "yes", "tests/test_notes.py::test_blank_title", "src/notes.py:57; tests/test_notes.py:31")]
T_SPEC = "# Spec\n\n## Requirements\n\n- **FR-001**: creates a note.\n- **FR-002**: rejects a blank title.\n\n- Auto-decided: in memory (answered by docs/guide.md)\n"
T_PLAN = "# Plan\n\nKeep notes in a dict.\n"
T_TASKS = "# Tasks\n\n- [x] T001 Create the layout\n- [x] T002 [US1] Write the failing test for creation in tests/test_notes.py\n- [x] T003 Implement creation in src/notes.py\n"
T_CHECK = "# Checklist\n\n- [x] CHK001 Testable\n"
T_RECEIPT = {"base": T_BASE, "codeHash": T_HASH, "command": "python -m pytest -q", "commandSha256": "0", "exit": 0, "feature": "sample",
             "gate": "pass", "head": T_HEAD, "main0": T_BASE, "schema": 1, "tree": "sha256:" + "0" * 64}


class Fail(Exception):
    """A case did not hold."""


def expect(cond, message):
    if not cond:
        raise Fail(message)


def table_text(head, rows):
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + ["| " + " | ".join(r) + " |" for r in rows])


def report_text(verdict="PASS", label="Verdict", verifier="independent", base=T_BASE, head=T_HEAD, chash=T_HASH, gate="`python -m pytest -q` exit 0",
                rows=T_ROWS, faults=None, findings=None, notes="Prose.", tail=""):
    lines = ["# sample Verification", ""]
    for key, val in (("Verdict", verdict), ("Verifier", verifier), ("Base", base), ("Head", head), ("Code hash", chash), ("Gate", gate), ("Round", "1")):
        if val is not None:
            lines.append("**%s**: %s" % (label if key == "Verdict" else key, val))
    lines += ["", "## Criteria", ""]
    if rows is not None:
        lines.append(table_text(["ID", "Holds", "Test", "Evidence"], rows))
    if faults is not None:
        lines += ["", "## Faults", "", table_text(["Fault", "Killed", "Evidence"], faults)]
    if findings is not None:
        lines += ["", "## Findings", "", table_text(["ID", "Severity", "What", "Closed"], findings)]
    return "\n".join(lines + ["", "## Notes", "", notes]) + "\n" + tail


MADE = []          # every directory this self-test made with mkdtemp (Tmp); none may be left at its end
TMP_CLOSED = [0]   # how many Tmp blocks ended: a run that used Tmp and recorded no directory is a red end case, never a vacuous pass
END_CASE = "no speckit-gate-selftest folder is left"


class Tmp(object):
    """A temporary directory, recorded in MADE and removed on exit (sdrlib.remove_tree: a removal that fails is said on stderr)."""

    def __enter__(self):
        self.path = tempfile.mkdtemp(prefix="speckit-gate-selftest-")
        MADE.append(self.path)
        return self.path

    def __exit__(self, *exc):
        TMP_CLOSED[0] += 1
        sdrlib.remove_tree(self.path, NAME)


def put(root, rel, text):
    path = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(text if isinstance(text, bytes) else text.encode("utf-8"))


def parse_project(tmp, files=None, report=None, feature="sample"):
    """A project under tmp with the one good feature, `files` laid over it ({rel: text, or None to delete}; a rel that begins with `/` is relative to the
    project root, not to the feature directory), no git."""
    root = os.path.join(tmp, "proj")
    base = {"spec.md": T_SPEC, "plan.md": T_PLAN, "tasks.md": T_TASKS, "checklists/requirements.md": T_CHECK,
            "verification.md": report if report is not None else report_text()}
    base.update(files or {})
    for rel, text in base.items():
        if text is not None:
            put(root, rel[1:] if rel.startswith("/") else "specs/%s/%s" % (feature, rel), text)
    os.makedirs(os.path.join(root, "specs", feature), exist_ok=True)
    return root


def run_main(argv):
    """(exit code, stdout, stderr) of main(argv) under the same guard the script runs in."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = sdrlib.guard(NAME, main, argv)
    return code, out.getvalue(), err.getvalue()


def judged(files=None, report=None, **opts):
    with Tmp() as tmp:
        return check_feature(parse_project(tmp, files, report), "sample", Opts(True, **opts))


# one parse-only scenario per refusal key and per planted defect: (name, exit, keys, warnings, files, report, opts)
SCENARIOS = []


def scenario(name, ex, keys="", warns="", files=None, report=None, **opts):
    SCENARIOS.append((name, ex, set(keys.split()), set(warns.split()), files, report, opts))


FAULT_NO = [("201 -> 200", "no", "src/notes.py:42")]
ROW2_NO = [T_ROWS[0], ("FR-002", "no", T_ROWS[1][2], T_ROWS[1][3])]
scenario("pass_full", 0)
scenario("tasks_empty", 1, "tasks-empty", files={"tasks.md": "# Tasks\n\nnothing\n"})
scenario("tasks_open", 1, "tasks-open", files={"tasks.md": T_TASKS + "- [ ] T004 More\n"})
scenario("tasks_fenced_example", 0, files={"tasks.md": T_TASKS + "\n```\n- [ ] T009 example\n```\n"})
# #37: a declared removal is no task line: it neither opens a task nor counts one (the grammar of REMOVED_RE and the task parser cannot drift apart)
scenario("tasks_removed_line_is_no_task", 0, files={"tasks.md": T_TASKS.replace("- [x] T003 Implement creation in src/notes.py\n", "- Removed: T003 \u2014 no longer needed\n")})
scenario("markers_spec", 1, "markers", files={"spec.md": T_SPEC + "\nx [NEEDS CLARIFICATION: ?]\n"})
scenario("markers_plan", 1, "markers", files={"plan.md": T_PLAN + "\nx [needs clarification: ?]\n"})
scenario("checklist_open", 1, "checklist-open", files={"checklists/requirements.md": T_CHECK + "- [ ] CHK002 Open\n"})
scenario("checklist_review_open", 0, warns="checklist-review-open", files={"checklists/ux.md": "- [ ] UX1 look\n"})
scenario("no_spec", 1, "no-spec", files={"spec.md": None})
scenario("no_plan", 1, "no-plan", files={"plan.md": None})
scenario("no_tasks", 1, "no-tasks", files={"tasks.md": None})
scenario("no_report", 1, "no-report", files={"verification.md": None})
scenario("no_requirements", 1, "no-requirements", files={"spec.md": "# Spec\n\nnone\n"})
scenario("verdict_missing", 1, "verdict-missing", report=report_text(verdict=None))
scenario("verdict_duplicate", 1, "verdict-duplicate", report=report_text().replace("**Verifier**", "**Verdict**: PASS\n**Verifier**", 1))
scenario("verdict_fail_rows_hold", 1, "verdict-fail", report=report_text(verdict="FAIL"))
scenario("template_unfilled", 1, "verdict-unfilled", report=report_text(verdict="PASS | FAIL"))
scenario("verdict_choices_offered", 1, "verdict-unfilled", report=report_text(verdict="[PASS | FAIL]"))
scenario("value_mark_drifted", 1, "verdict-invalid", report=report_text(verdict="❌ Não Pronto"))
scenario("value_translated_word", 1, "verdict-invalid", report=report_text(verdict="Não Pronto"))
scenario("label_translated", 1, "verdict-missing", report=report_text(label="Veredito"))
scenario("verdict_in_fence", 1, "verdict-missing", report=report_text(verdict=None, tail="\n```\n**Verdict**: PASS\n```\n"))
scenario("verdict_in_comment", 1, "verdict-missing", report=report_text(verdict=None, tail="\n<!--\n**Verdict**: PASS\n-->\n"))
scenario("verdict_in_blockquote", 1, "verdict-missing", report=report_text(verdict=None, tail="\n> **Verdict**: PASS\n"))
scenario("fence_open", 1, "fence-open", report=report_text(tail="\n```\nnever closed\n"))
scenario("verifier_missing", 1, "verifier-missing", report=report_text(verifier=None))
scenario("verifier_invalid", 1, "verifier-invalid", report=report_text(verifier="a colleague"))
scenario("self_verified", 0, warns="self-verified", report=report_text(verifier="self-verified (degraded - no sub-agent)"))
scenario("commits_missing", 1, "commits-missing", report=report_text(base=None))
scenario("hash_malformed", 1, "hash-malformed", report=report_text(chash="sha256:abc"))
scenario("hash_given_twice", 1, "hash-malformed", report=report_text().replace("**Gate**", "**Code hash**: " + T_HASH + "\n**Gate**", 1))
scenario("no_gate_line", 1, "gate-not-recorded", report=report_text(gate=None))
scenario("gate_exit_nonzero", 1, "gate-not-recorded", report=report_text(gate="`pytest` exit 1"))
scenario("evidence_none", 1, "evidence-missing", report=report_text(rows=[(a, b, c, "see tests") for a, b, c, _d in T_ROWS]))
scenario("evidence_row_uncited", 1, "evidence-missing", report=report_text(rows=[T_ROWS[0], ("FR-002", "yes", T_ROWS[1][2], "-")]))
scenario("evidence_url", 1, "evidence-missing", report=report_text(rows=[T_ROWS[0], ("FR-002", "yes", T_ROWS[1][2], "see https://example.com:8080")]))
scenario("fr_without_row", 1, "criteria-missing", report=report_text(rows=[T_ROWS[0]]))
scenario("green_verdict_red_row", 1, "criteria-not-holding", report=report_text(rows=ROW2_NO, findings=[("F-1", "major", "FR-002 fails", "9a8b7c6")]))
scenario("holds_capitalised", 1, "criteria-not-holding", report=report_text(rows=[T_ROWS[0], ("FR-002", "Yes", T_ROWS[1][2], T_ROWS[1][3])]))
scenario("test_missing", 1, "test-missing", report=report_text(rows=[T_ROWS[0], ("FR-002", "yes", "-", T_ROWS[1][3])]))
scenario("criteria_extra", 0, warns="criteria-extra", report=report_text(rows=T_ROWS + [("FR-009", "yes", "t", "src/a.py:1")]))
scenario("verdict_fail_and_row", 1, "verdict-fail criteria-not-holding finding-missing", report=report_text(verdict="FAIL", rows=ROW2_NO))
scenario("finding_open_blocker", 1, "finding-open", report=report_text(findings=[("F-1", "blocker", "bad", "-")]))
scenario("finding_open_minor", 0, warns="finding-open-minor", report=report_text(findings=[("F-1", "minor", "meh", "-")]))
scenario("closed_word_not_hex", 1, "closed-unknown", report=report_text(findings=[("F-1", "minor", "meh", "later")]))
scenario("fault_survived", 1, "fault-survived", report=report_text(faults=FAULT_NO))
MINOR_NAMES_IT = [("F-1", "minor", "the mutant 201 -> 200 survived: no test asserts the status", "-")]
scenario("fault_survived_minor", 0, warns="fault-survived finding-open-minor", report=report_text(faults=FAULT_NO, findings=MINOR_NAMES_IT), survivors="minor")
# G-F11 (finding 2): `--survivors minor` turns a survivor into a note only when a MINOR finding names it; a survivor nobody reported has no severity
scenario("fault_survived_minor_no_finding", 1, "fault-survived", report=report_text(faults=FAULT_NO), survivors="minor")
scenario("fault_survived_minor_empty_findings_table", 1, "fault-survived", report=report_text(faults=FAULT_NO, findings=[]), survivors="minor")
scenario("fault_survived_minor_unrelated_finding", 1, "fault-survived", warns="finding-open-minor", report=report_text(faults=FAULT_NO, findings=[("F-1", "minor", "the empty-title message names no field", "-")]), survivors="minor")
scenario("fault_survived_minor_a_major_names_it", 1, "fault-survived", report=report_text(faults=FAULT_NO, findings=[("F-1", "major", "the mutant 201 -> 200 survived", "9a8b7c6")]), survivors="minor")
scenario("fault_survived_minor_cited_location", 0, warns="fault-survived finding-open-minor", report=report_text(faults=FAULT_NO, findings=[("F-1", "minor", "the status line at src/notes.py:42 is not asserted", "-")]), survivors="minor")
scenario("fault_survived_minor_one_of_two_named", 1, "fault-survived", warns="fault-survived finding-open-minor", report=report_text(faults=FAULT_NO + [("blank title accepted", "no", "src/notes.py:57")], findings=MINOR_NAMES_IT), survivors="minor")
scenario("fault_survived_minor_quote_ignores_case_and_spacing", 0, warns="fault-survived finding-open-minor", report=report_text(faults=[("Status  201 -> 200", "no", "src/notes.py:42")], findings=[("F-1", "minor", "the mutant status 201 -> 200 survived", "-")]), survivors="minor")
scenario("fault_survived_default_ignores_a_minor_finding", 1, "fault-survived", warns="finding-open-minor", report=report_text(faults=FAULT_NO, findings=MINOR_NAMES_IT))
scenario("faults_killed", 0, report=report_text(faults=[("201 -> 200", "yes", "src/notes.py:42")]))
scenario("faults_missing_required", 1, "faults-missing", require_faults=True)
# #9: the risk tier (here given by --tier, as the corpus gives it; the matrix reads it from a committed roadmap) requires a Faults row at A and B; a LONE waived row with a reason satisfies it
FAULT_KILLED = [("status 201 -> 200", "yes", "src/notes.py:42; tests/test_notes.py:10")]
FAULT_WAIVED = [("only a constant moved; no line carries a requirement", "waived", "src/notes.py:42")]
scenario("tier_a_no_faults", 1, "faults-missing", tier="A")
scenario("tier_b_no_faults", 1, "faults-missing", tier="B")
scenario("tier_c_no_faults", 0, tier="C")
scenario("tier_a_faults_killed", 0, report=report_text(faults=FAULT_KILLED), tier="A")
scenario("tier_a_faults_header_only", 1, "faults-missing", report=report_text(faults=[]), tier="A")
scenario("tier_a_waived_alone", 0, warns="faults-waived", report=report_text(faults=FAULT_WAIVED), tier="A")
scenario("tier_a_waived_beside_killed", 1, "fault-survived", report=report_text(faults=FAULT_KILLED + FAULT_WAIVED), tier="A")
scenario("tier_a_waived_no_reason", 1, "fault-survived", report=report_text(faults=[("-", "waived", "src/notes.py:42")]), tier="A")
scenario("tier_a_waived_placeholder_word", 1, "fault-survived", report=report_text(faults=[("None of the changed lines carries logic", "waived", "src/notes.py:42")]), tier="A")
scenario("tier_a_waived_placeholder_word_minor", 0, warns="fault-survived finding-open-minor", report=report_text(faults=[("None of the changed lines carries logic", "waived", "src/notes.py:42")],
         findings=[("F-1", "minor", "nothing at src/notes.py:42 could be mutated", "-")]), tier="A", survivors="minor")
scenario("tier_c_waived_alone", 0, warns="faults-waived", report=report_text(faults=FAULT_WAIVED))
scenario("require_faults_waived_alone", 0, warns="faults-waived", report=report_text(faults=FAULT_WAIVED), require_faults=True)
# #16: at risk tier A a self-verified report is refused (verifier-not-independent, the warning still prints); at tier B and C it keeps the warning only
SELF_VERIFIED = "self-verified (degraded - no sub-agent)"
scenario("tier_a_self_verified", 1, "verifier-not-independent", warns="self-verified", report=report_text(verifier=SELF_VERIFIED, faults=FAULT_KILLED), tier="A")
scenario("tier_a_self_verified_bare", 1, "verifier-not-independent", warns="self-verified", report=report_text(verifier="self-verified", faults=FAULT_KILLED), tier="A")
scenario("tier_b_self_verified", 0, warns="self-verified", report=report_text(verifier=SELF_VERIFIED, faults=FAULT_KILLED), tier="B")
scenario("tier_c_self_verified", 0, warns="self-verified", report=report_text(verifier=SELF_VERIFIED, faults=FAULT_KILLED), tier="C")
# #8: a feature the checkout's pipeline.json lists in walk.features (--parse-only reads the checkout's copy) needs one well-formed **Walked** line
WALK_CFG = "/docs/process/pipeline.json"
WALK_LISTED = {WALK_CFG: json.dumps({"gate": "python -m pytest -q", "walk": {"start": "python3 app.py {port}", "ready": "/", "features": ["sample"]}})}
WALK_OTHER = {WALK_CFG: json.dumps({"walk": {"start": "python3 app.py {port}", "ready": "/", "features": ["other"]}})}
WALK_OK = "**Walked**: http://127.0.0.1:8123/ 2 scenarios, 2 screenshots"


def walked_report(*lines):
    """report_text() with these lines after the Gate line."""
    return report_text().replace("\n**Round**", "".join("\n" + ln for ln in lines) + "\n**Round**", 1)


scenario("walk_listed_no_line", 1, "walk-missing", files=WALK_LISTED)
scenario("walk_listed_line_passes", 0, files=WALK_LISTED, report=walked_report(WALK_OK))
scenario("walk_listed_one_scenario_passes", 0, files=WALK_LISTED, report=walked_report("**Walked**: http://localhost:5000/notes 1 scenarios, 1 screenshots"))
scenario("walk_listed_crlf_passes", 0, files=WALK_LISTED, report=walked_report(WALK_OK).replace("\n", "\r\n"))
scenario("walk_listed_m_not_n", 1, "walk-missing", files=WALK_LISTED, report=walked_report("**Walked**: http://127.0.0.1:8123/ 3 scenarios, 2 screenshots"))
scenario("walk_listed_more_screenshots", 1, "walk-missing", files=WALK_LISTED, report=walked_report("**Walked**: http://127.0.0.1:8123/ 2 scenarios, 3 screenshots"))
scenario("walk_listed_two_lines", 1, "walk-missing", files=WALK_LISTED, report=walked_report(WALK_OK, WALK_OK))
scenario("walk_listed_in_a_fence", 1, "walk-missing", files=WALK_LISTED, report=report_text(tail="\n```\n" + WALK_OK + "\n```\n"))
for _n, _line in (("zero", "**Walked**: http://127.0.0.1:8123/ 0 scenarios, 0 screenshots"), ("leading_zero", "**Walked**: http://127.0.0.1:8123/ 02 scenarios, 02 screenshots"),
                  ("no_url", "**Walked**: 2 scenarios, 2 screenshots"), ("two_spaces", "**Walked**:  http://127.0.0.1:8123/ 2 scenarios, 2 screenshots"),
                  ("singular", "**Walked**: http://127.0.0.1:8123/ 2 scenario, 2 screenshots"), ("no_comma", "**Walked**: http://127.0.0.1:8123/ 2 scenarios 2 screenshots"),
                  ("trailing_text", "**Walked**: http://127.0.0.1:8123/ 2 scenarios, 2 screenshots (all green)"), ("trailing_space", WALK_OK + " "),
                  ("words", "**Walked**: http://127.0.0.1:8123/ two scenarios, two screenshots"), ("could_not_walk", "**Walked**: could not walk: no browser tool"),
                  ("placeholder", "**Walked**: <only for a feature in walk.features: the URL> <n> scenarios, <m> screenshots"), ("negative", "**Walked**: http://127.0.0.1:8123/ -2 scenarios, -2 screenshots")):
    scenario("walk_listed_malformed_" + _n, 1, "walk-missing", files=WALK_LISTED, report=walked_report(_line))
scenario("walk_unlisted_no_line", 0, files=WALK_OTHER)
scenario("walk_unlisted_malformed_line_is_not_judged", 0, files=WALK_OTHER, report=walked_report("**Walked**: nothing"))
scenario("walk_no_walk_key", 0, files={WALK_CFG: json.dumps({"gate": "make check"})})
scenario("walk_empty_features", 0, files={WALK_CFG: json.dumps({"walk": {"features": []}})})
scenario("walk_listed_and_other_refusals", 1, "walk-missing verdict-fail", files=WALK_LISTED, report=report_text(verdict="FAIL"))
scenario("receipt_agrees", 0, files={"gate-receipt.json": json.dumps(T_RECEIPT)})
scenario("receipt_command", 1, "receipt-disagrees", files={"gate-receipt.json": json.dumps(dict(T_RECEIPT, command="make"))})
scenario("receipt_hash", 1, "receipt-disagrees", files={"gate-receipt.json": json.dumps(dict(T_RECEIPT, codeHash="sha256:" + "1" * 64))})
scenario("receipt_not_pass", 1, "receipt-disagrees", files={"gate-receipt.json": json.dumps(dict(T_RECEIPT, gate="fail"))})
scenario("crlf_report", 0, report=report_text().replace("\n", "\r\n").encode("utf-8").decode("utf-8"))
# G-F1 (the refuter's findings): comments, stray boxes, duplicates, the title, placeholders, escapes, bounds
HIDDEN_FINDING = "\n<!--\n## Findings\n\n" + table_text(["ID", "Severity", "What", "Closed"], [("F-1", "blocker", "hidden", "-")]) + "\n"
scenario("fence_open_plan", 1, "fence-open", files={"plan.md": T_PLAN + "\n```\nnever closed\n"})
scenario("fence_open_tasks", 1, "fence-open", files={"tasks.md": T_TASKS + "\n```\n- [ ] T009 hidden\n"})
scenario("comment_open_report", 1, "fence-open", report=report_text(tail=HIDDEN_FINDING))
scenario("comment_open_report_fault", 1, "fence-open", report=report_text(tail="\n<!--\n## Faults\n\n" + table_text(["Fault", "Killed", "Evidence"], FAULT_NO) + "\n"))
scenario("comment_open_spec", 1, "fence-open", files={"spec.md": T_SPEC + "\n<!-- never closed\nhidden\n"})
scenario("comment_open_plan", 1, "fence-open", files={"plan.md": T_PLAN + "\n<!--\n"})
scenario("comment_open_tasks", 1, "fence-open", files={"tasks.md": T_TASKS + "\n<!--\n- [ ] T009 hidden\n"})
scenario("comment_open_checklist", 1, "fence-open", files={"checklists/requirements.md": T_CHECK + "\n<!--\n- [ ] CHK009 hidden\n"})
scenario("comment_open_review_checklist", 1, "fence-open", files={"checklists/ux.md": "<!--\n- [ ] UX1\n"})
scenario("comment_in_code_span", 0, files={"plan.md": T_PLAN + "\nThe `<!--` token opens a comment.\n"})
scenario("task_in_closed_comment", 0, warns="hidden-open-row", files={"tasks.md": T_TASKS + "\n<!--\n- [ ] T009 example\n-->\n"})
for _n, _line in (("star", "* [ ] T005 A"), ("plus", "+ [ ] T005 A"), ("two_spaces", "- [  ] T005 A"), ("no_id", "- [ ] write more"), ("short_id", "- [ ] T05 A"),
                  ("numbered", "1. [ ] T005 A"), ("no_space", "- [ ]T005 A"), ("quoted", "> - [ ] T005 A"), ("empty", "- [] T005 A"), ("paren_number", "2) [ ] T005 A")):
    scenario("tasks_box_" + _n, 1, "tasks-open", files={"tasks.md": T_TASKS + _line + "\n"})
    scenario("checklist_box_" + _n, 1, "checklist-open", files={"checklists/requirements.md": T_CHECK + _line.replace("T005", "CHK005") + "\n"})
scenario("tasks_checked_forms", 0, files={"tasks.md": T_TASKS + "- [X] T005 A\n* [x] note\n"})
SECOND_CRITERIA = "\n## Criteria\n\n" + table_text(["ID", "Holds", "Test", "Evidence"], [("FR-002", "no", "-", "-")]) + "\n"
SECOND_TABLE = "\n" + table_text(["ID", "Severity", "What", "Closed"], [("F-2", "blocker", "bad", "-")]) + "\n"
scenario("duplicate_criteria_section", 1, "section-duplicate", report=report_text(tail=SECOND_CRITERIA))
scenario("duplicate_criteria_table", 1, "section-duplicate", report=report_text(rows=None, tail="").replace("## Criteria\n", "## Criteria\n\n" + table_text(["ID", "Holds", "Test", "Evidence"], T_ROWS) + "\n\n" + table_text(["ID", "Holds", "Test", "Evidence"], [("FR-002", "no", "-", "-")]) + "\n", 1))
scenario("duplicate_findings_table", 1, "section-duplicate", warns="finding-open-minor", report=report_text(findings=[("F-1", "minor", "m", "-")]).replace("\n## Notes", SECOND_TABLE + "\n## Notes", 1))
scenario("duplicate_faults_section", 1, "section-duplicate", report=report_text(faults=[("a", "yes", "src/notes.py:42")], tail="\n## Faults\n\n" + table_text(["Fault", "Killed", "Evidence"], FAULT_NO) + "\n"))
scenario("report_other_feature", 1, "feature-mismatch", report=report_text().replace("# sample Verification", "# other Verification", 1))
scenario("report_no_title", 1, "feature-mismatch", report=report_text().replace("# sample Verification\n", "", 1))
scenario("report_title_with_mark", 0, report=report_text().replace("# sample Verification", "# sample Verification \u2705", 1))
for _n, _word in (("none", "none"), ("na", "N/A"), ("tbd", "TBD"), ("todo", "Todo"), ("emdash", "\u2014"), ("manual", "manual"), ("x", "x"), ("question", "?")):
    scenario("test_placeholder_" + _n, 1, "test-missing", report=report_text(rows=[T_ROWS[0], ("FR-002", "yes", _word, T_ROWS[1][3])]))
scenario("closed_hex_with_suffix", 1, "closed-unknown", report=report_text(findings=[("F-1", "minor", "fixed", "abc1234zz")]))
scenario("cell_escaped_pipe", 0, warns="finding-open-minor", report=report_text(findings=[("F-1", "minor", "a \\| b", "-")]))
scenario("gate_trailing_note", 0, report=report_text(gate="`python -m pytest -q` exit 0 (2 passed)"))
# G-F11 (finding 6): the Verifier is one of the two words and at most a parenthesised remark; the Gate exit is `0` exactly; a Test cell that opens with a placeholder word is no test
for _n, _v, _ex, _k in (("not_really", "independent-not-really", 1, "verifier-invalid"), ("suffix_word", "independently", 1, "verifier-invalid"), ("trailing_prose", "independent but the builder helped", 1, "verifier-invalid"),
                        ("trailing_dot", "independent.", 1, "verifier-invalid"), ("self_not_really", "self-verified-ish", 1, "verifier-invalid"), ("remark", "independent (a second agent)", 0, ""),
                        ("empty_remark", "independent ()", 0, "")):
    scenario("verifier_" + _n, _ex, _k, report=report_text(verifier=_v))
for _n, _g, _ex, _k in (("leading_zero", "`pytest` exit 00", 1, "gate-not-recorded"), ("leading_zero_digit", "`pytest` exit 01", 1, "gate-not-recorded"), ("but_failed", "`pytest` exit 0 (but actually failed)", 1, "gate-not-recorded"),
                        ("but_bare", "`pytest` exit 0 but actually failed", 1, "gate-not-recorded"), ("failed_count", "`pytest` exit 0 (2 passed, 1 failed)", 1, "gate-not-recorded"), ("errors_count", "`pytest` exit 0 (4 passed, 3 errors)", 1, "gate-not-recorded"),
                        ("zero_failed", "`pytest` exit 0 (5 passed, 0 failed)", 0, ""), ("timing", "`pytest` exit 0 (123 passed in 4.2s)", 0, ""), ("plus_sign", "`pytest` exit +0", 1, "gate-not-recorded"),
                        ("two_notes", "`pytest` exit 0 (2 passed) (ok)", 1, "gate-not-recorded"), ("nonzero_ok_word", "`pytest` exit 1 (1 failed)", 1, "gate-not-recorded")):
    scenario("gate_" + _n, _ex, _k, report=report_text(gate=_g))
for _n, _word, _ex, _k in (("manual_test", "manual test", 1, "test-missing"), ("manually", "manually verified", 1, "test-missing"), ("none_yet", "none yet", 1, "test-missing"), ("todo_colon", "TODO: write it", 1, "test-missing"),
                           ("na_slash", "n/a for this one", 1, "test-missing"), ("tbd_dash", "tbd - later", 1, "test-missing"), ("a_path_named_manual", "manual/test_notes.py::test_create", 0, ""),
                           ("a_word_that_opens_like_one", "native_test.py::test_a", 0, ""), ("a_placeholder_word_inside", "tests/test_notes.py::test_a (not manual)", 0, ""), ("todo_list", "tests/test_todo.py::test_todo_list", 0, "")):
    scenario("test_cell_" + _n, _ex, _k, report=report_text(rows=[T_ROWS[0], ("FR-002", "yes", _word, T_ROWS[1][3])]))
# G-F11 (finding 5): a list item that begins with an FR id but is not `- **FR-###**` is a refusal, never a silent skip; what is not a list item is not a requirement line
for _n, _line in (("bare_id", "- FR-002: rejects a blank title."), ("colon_inside_bold", "- **FR-002:** rejects a blank title."), ("numbered", "1. **FR-002**: rejects a blank title."), ("short_id", "- **FR-02**: rejects a blank title."),
                  ("quoted", "> - **FR-002**: rejects a blank title."), ("plus_marker", "+ **FR-002**: rejects a blank title."), ("italic", "- *FR-002*: rejects a blank title."), ("backticked", "- `FR-002` rejects a blank title."),
                  ("li_tag", "<li>FR-002: rejects a blank title."), ("lowercase", "- fr-002: rejects a blank title."), ("spaced_id", "- FR 002: rejects a blank title."),
                  ("underscored_id", "- **FR_002**: rejects a blank title."), ("in_a_comment", "<!--\n- FR-002: rejects a blank title.\n-->")):
    scenario("requirement_" + _n, 1, "requirement-unreadable", files={"spec.md": T_SPEC.replace("- **FR-002**: rejects a blank title.", _line)}, report=report_text(rows=[T_ROWS[0]]))
for _n, _line in (("prose_mention", "- Depends on FR-001 and FR-002."), ("paragraph", "FR-002 is the blank-title rule."), ("paragraph_colon", "FR-003: the system deletes."), ("in_a_fence", "```\n- FR-002: x\n```"),
                  ("heading_words", "### Functional requirements"), ("heading_mention", "### Covers FR-001 and FR-002"), ("table_header", "| ID | Requirement |\n|----|-------------|"), ("table_second_cell", "| 1 | FR-001 |"),
                  ("table_in_a_fence", "```\n| FR-003 | x |\n```"), ("heading_in_a_comment_closed_off", "<!-- ### FR-003 x -->")):
    scenario("requirement_not_a_list_item_" + _n, 0, files={"spec.md": T_SPEC + "\n" + _line + "\n"})
# G-F12 (finding 1): a heading or a table row that BEGINS with an FR id is a declaration the gate does not read: refused like a list item of that shape. A paragraph is not (G-F11-18)
for _n, _line in (("heading_h%d" % _k, "#" * _k + " FR-003 the system deletes") for _k in range(1, 7)):
    scenario("requirement_" + _n, 1, "requirement-unreadable", files={"spec.md": T_SPEC + "\n" + _line + "\n"}, report=report_text(rows=[T_ROWS[0], T_ROWS[1]]))
for _c in "-_ \u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe58\ufe63\uff0d":  # (spelled out here, not read from REQ_DASHES, so a character dropped from it cannot drop its scenario) # every character the id may be joined with is one the gate looks for (an id the gate cannot read must never be skipped)
    scenario("requirement_joined_by_u%04x" % ord(_c), 1, "requirement-unreadable", files={"spec.md": T_SPEC + "\n- FR%s003: the system deletes\n" % _c}, report=report_text(rows=[T_ROWS[0], T_ROWS[1]]))
for _n, _line in (("heading_bold", "### **FR-003** the system deletes"), ("heading_no_space", "###FR-003 the system deletes"), ("heading_indented", "   ## FR-003 the system deletes"), ("heading_quoted", "> ## FR-003 the system deletes"),
                  ("table_row", "| FR-003 | the system deletes |"), ("table_row_no_space", "|FR-003|the system deletes|"), ("table_row_indented", "  | FR-003 | the system deletes |"), ("table_row_quoted", "> | FR-003 | the system deletes |"),
                  ("table_row_bold", "| **FR-003** | the system deletes |"), ("table_row_lowercase", "| fr-003 | the system deletes |"), ("table_row_spaced", "| FR 003 | the system deletes |"),
                  ("nb_hyphen", "- **FR\u2011003**: the system deletes"), ("en_dash", "- FR\u2013003: the system deletes"), ("minus_sign_heading", "## FR\u2212003 the system deletes"), ("fullwidth_digits", "- **FR-\uff10\uff10\uff13**: the system deletes"),
                  ("fullwidth_letters", "| \uff26\uff32-003 | the system deletes |")):
    scenario("requirement_" + _n, 1, "requirement-unreadable", files={"spec.md": T_SPEC + "\n" + _line + "\n"}, report=report_text(rows=[T_ROWS[0], T_ROWS[1]]))
# G-F13 (finding 1, 3): (the one-space-only mutants of the heading and row patterns are EQUIVALENT: the lead-in class of _REQ_ID begins with \\s, which absorbs any further blanks) any Unicode decimal digit, a lowercase heading, an id with no separator, a lead-in mark, two spaces after the marks
for _n, _line in (("arabic_indic_digits", "- **FR-\u0663\u0663\u0663**: the system deletes"), ("devanagari_digits", "- **FR-\u0969\u0966\u0966**: the system deletes"),
                  ("arabic_indic_heading", "## FR-\u0663\u0663\u0663 the system deletes"), ("devanagari_heading", "## FR-\u0969\u0966\u0966 the system deletes"),
                  ("arabic_indic_row", "| FR-\u0663\u0663\u0663 | the system deletes |"), ("devanagari_row", "| FR-\u0969\u0966\u0966 | the system deletes |"),
                  ("lowercase_heading", "## fr-003 the system deletes"), ("no_separator", "- FR003: the system deletes"), ("no_separator_heading", "## FR003 the system deletes"), ("no_separator_row", "| FR003 | the system deletes |"),
                  ("heading_tilde", "## ~FR-003 the system deletes"), ("heading_bracket", "## [FR-003] the system deletes"), ("heading_paren", "## (FR-003) the system deletes"),
                  ("row_tilde", "| ~FR-003 | the system deletes |"), ("row_bracket", "| [FR-003] | the system deletes |"), ("row_paren", "| (FR-003) | the system deletes |"),
                  ("heading_two_spaces", "##  FR-003 the system deletes"), ("row_two_spaces", "|  FR-003 | the system deletes |"), ("heading_tab", "##\tFR-003 the system deletes"), ("underscore_emphasis", "- _FR-003_: the system deletes"), ("heading_underscore_emphasis", "## _FR-003_ the system deletes")):
    scenario("requirement_" + _n, 1, "requirement-unreadable", files={"spec.md": T_SPEC + "\n" + _line + "\n"}, report=report_text(rows=[T_ROWS[0], T_ROWS[1]]))
scenario("requirement_two_unreadable_one_refusal", 1, "requirement-unreadable", files={"spec.md": T_SPEC + "\n- FR-003: a\n- FR-004: b\n"}, report=report_text(rows=[T_ROWS[0], T_ROWS[1]]))
scenario("gate_huge_exit", 1, "gate-not-recorded", report=report_text(gate="`pytest` exit " + "9" * 5000))
scenario("evidence_huge_line", 1, "evidence-missing", report=report_text(rows=[T_ROWS[0], ("FR-002", "yes", T_ROWS[1][2], "src/notes.py:" + "9" * 5000)]))
scenario("markers_two_spaces", 1, "markers", files={"spec.md": T_SPEC + "\nx [NEEDS  CLARIFICATION: ?]\n"})
# G-F2 R2F1: one state machine, so a fence marker inside an HTML comment is inert and a comment opener inside a fence is text
ANY_TABLE = table_text(["ID", "Severity", "What", "Closed"], [("F-9", "blocker", "REAL", "-")])
for _fn, _f in (("backtick", "```"), ("tilde", "~~~")):
    _hide = "<!--\n%s\n-->\n" % _f
    scenario("exploit_tasks_" + _fn, 1, "tasks-open", files={"tasks.md": T_TASKS + _hide + "- [ ] T009 REAL\n" + _hide})
    scenario("exploit_tasks_crlf_" + _fn, 1, "tasks-open", files={"tasks.md": (T_TASKS + _hide + "- [ ] T009 REAL\n" + _hide).replace("\n", "\r\n")})
    scenario("exploit_report_findings_" + _fn, 1, "finding-open", report=report_text(tail=_hide + "\n## Findings\n\n" + ANY_TABLE + "\n" + _hide))
    scenario("exploit_spec_" + _fn, 1, "markers", files={"spec.md": T_SPEC + _hide + "x [NEEDS CLARIFICATION: ?]\n" + _hide})
    scenario("exploit_plan_" + _fn, 1, "markers", files={"plan.md": T_PLAN + _hide + "x [NEEDS CLARIFICATION: ?]\n" + _hide})
    scenario("exploit_requirements_" + _fn, 1, "checklist-open", files={"checklists/requirements.md": T_CHECK + _hide + "- [ ] CHK009 REAL\n" + _hide})
    scenario("exploit_review_checklist_" + _fn, 0, warns="checklist-review-open", files={"checklists/ux.md": _hide + "- [ ] UX9 REAL\n" + _hide})
    scenario("exploit_report_fence_in_comment_then_open_fence_" + _fn, 1, "fence-open", report=report_text(tail=_hide + "\n%s\nnever closed\n" % _f))
# G-F3 R3F1: CommonMark 4.5, a fence is at most three spaces of indent on the RAW line (a tab, NBSP, U+3000 or four spaces is not a fence)
for _fn, _f in (("backtick", "```"), ("tilde", "~~~")):
    for _in, _ind in (("space4", "    "), ("tab", "\t"), ("nbsp", "\u00a0"), ("u3000", "\u3000"), ("space_tab", " \t"), ("space3_nbsp", "   \u00a0"), ("em", "\u2003")):
        _h = "%s%s\n" % (_ind, _f)
        _n = _fn + "_" + _in
        scenario("indent_fence_tasks_" + _n, 1, "tasks-open", files={"tasks.md": T_TASKS + _h + "- [ ] T009 REAL\n" + _h})
        scenario("indent_fence_report_findings_" + _n, 1, "finding-open", report=report_text(tail=_h + "\n## Findings\n\n" + ANY_TABLE + "\n" + _h))
        scenario("indent_fence_spec_" + _n, 1, "markers", files={"spec.md": T_SPEC + _h + "x [NEEDS CLARIFICATION: ?]\n" + _h})
        scenario("indent_fence_plan_" + _n, 1, "markers", files={"plan.md": T_PLAN + _h + "x [NEEDS CLARIFICATION: ?]\n" + _h})
        scenario("indent_fence_requirements_" + _n, 1, "checklist-open", files={"checklists/requirements.md": T_CHECK + _h + "- [ ] CHK009 REAL\n" + _h})
        scenario("indent_fence_review_checklist_" + _n, 0, warns="checklist-review-open", files={"checklists/ux.md": _h + "- [ ] UX9 REAL\n" + _h})
        scenario("indent_closer_does_not_close_" + _n, 1, "fence-open", files={"tasks.md": T_TASKS + _f + "\n- [ ] T009 hidden\n" + _ind + _f + "\n"})
    scenario("indent3_fence_still_hides_" + _fn, 0, files={"tasks.md": T_TASKS + "   %s\n- [ ] T009 example\n   %s\n" % (_f, _f)})
    scenario("closer_with_trailing_blanks_closes_" + _fn, 0, files={"tasks.md": T_TASKS + _f + "\n- [ ] T009 example\n" + _f + " \t\n"})
    scenario("closer_with_text_does_not_close_" + _fn, 1, "fence-open", files={"tasks.md": T_TASKS + _f + "\n- [ ] T009 example\n" + _f + " x\n"})
scenario("longer_opener_needs_a_long_closer", 1, "fence-open", files={"tasks.md": T_TASKS + "````\n- [ ] T009 example\n```\n"})
scenario("backtick_info_with_a_backtick_is_no_fence", 1, "tasks-open", files={"tasks.md": T_TASKS + "``` a`b\n- [ ] T009 REAL\n"})
# G-F3 R3F2: a comment start in indented code is text; one after text on a line still opens
scenario("indented_comment_start_is_text", 1, "tasks-open", files={"tasks.md": T_TASKS + "    <!-- indented code\n- [ ] T009 REAL\n"})
scenario("tab_indented_comment_start_is_text", 1, "tasks-open", files={"tasks.md": T_TASKS + "\t<!-- indented code\n- [ ] T009 REAL\n"})
scenario("indented3_comment_start_opens", 1, "fence-open", files={"tasks.md": T_TASKS + "   <!-- three spaces\n- [ ] T009 hidden\n"})
scenario("inline_comment_start_after_text_opens", 1, "fence-open", files={"tasks.md": T_TASKS + "    text <!-- inline\n- [ ] T009 hidden\n"})
# G-F3 R3F3: a byte-order mark at the start of gate-receipt.json is stripped
scenario("receipt_with_a_bom_agrees", 0, files={"gate-receipt.json": "\ufeff" + json.dumps(T_RECEIPT)})
scenario("receipt_with_a_bom_still_disagrees", 1, "receipt-disagrees", files={"gate-receipt.json": "\ufeff" + json.dumps(dict(T_RECEIPT, gate="fail"))})
scenario("comment_reopened", 1, "tasks-open", files={"tasks.md": T_TASKS + "<!-- a -->\n<!-- b\n```\n-->\n- [ ] T009 REAL\n<!-- c\n```\n-->\n"})
scenario("comment_does_not_nest", 1, "tasks-open", files={"tasks.md": T_TASKS + "<!-- a <!-- b -->\n- [ ] T009 REAL\n"})
scenario("comment_closed_on_its_opening_line", 0, files={"tasks.md": T_TASKS + "<!-- note -->\n```\n- [ ] T008 example\n```\n"})
scenario("comment_opener_inside_a_fence_is_text", 1, "tasks-open", files={"tasks.md": T_TASKS + "```\n<!--\n```\n- [ ] T009 REAL\n"})
scenario("comment_opener_in_a_code_span_then_a_task", 1, "tasks-open", files={"tasks.md": T_TASKS + "Use `<!--` to open a comment.\n- [ ] T009 REAL\n"})
scenario("comment_hides_a_fence_closer", 1, "tasks-open", files={"tasks.md": T_TASKS + "```\n- [ ] T008 example\n<!-- not a comment, inside the fence\n```\n- [ ] T009 REAL\n"})
scenario("comment_fence_marker_unterminated", 1, "fence-open", files={"tasks.md": T_TASKS + "<!--\n```\n"})
# G-F2 R2F5: only exactly [x] or [X] is done; every other box form of a task line is open
for _n, _line in (("x_space", "- [x ] T005 A"), ("dash", "- [-] T005 A"), ("tilde", "- [~] T005 A"), ("slash", "- [/] T005 A"), ("underscore", "- [_] T005 A"),
                  ("letter_o", "- [o] T005 A"), ("no_space_after", "- [X]T005 A"), ("fullwidth_empty", "- ［ ］ T005 A"), ("fullwidth_x", "- ［x］ T005 A"),
                  ("li_box", "<li>[ ] T005 A</li>"), ("li_input", '<li><input type="checkbox"> T005 A</li>'), ("li_input_attrs", '- <input disabled type=checkbox> T005 A'),
                  ("odd_word", "- [wip] T005 A"), ("star_dash", "* [-] T005 A")):
    scenario("tasks_box_" + _n, 1, "tasks-open", files={"tasks.md": T_TASKS + _line + "\n"})
    if _n not in ("odd_word",):
        scenario("checklist_box_" + _n, 1, "checklist-open", files={"checklists/requirements.md": T_CHECK + _line.replace("T005", "CHK005") + "\n"})
# 5.0.1: an HTML checkbox is open, checked or not (the reader of passes 4 to 6 did not converge); the forms are the ones those passes found
for _n, _tag in (("checked", '<input type="checkbox" checked>'), ("upper_case", '<input type="checkbox" CHECKED>'), ("valued_first", '<input checked="checked" type="checkbox">'),
                 ("self_closing", '<input type="checkbox" checked/>'), ("data_checked", '<input type="checkbox" data-checked>'), ("quoted_name", '<input type=checkbox "checked">'),
                 ("comment_inside", "<input type=checkbox <!-- --> checked>"), ("comment_in_a_value", '<input type="checkbox" data-a="<!--">-->" checked>'),
                 ("kelvin_in_checked", "<input type=checkbox chec\u212aed>"), ("nbsp_before_checked", '<input type="checkbox"\u00a0checked>')):
    scenario("tasks_input_open_" + _n, 1, "tasks-open", files={"tasks.md": T_TASKS + "- " + _tag + " T005 A\n"})
    scenario("tasks_input_open_after_a_box_" + _n, 1, "tasks-open", files={"tasks.md": T_TASKS + "- [x] T005 A " + _tag + "\n"})
    scenario("checklist_input_open_" + _n, 1, "checklist-open", files={"checklists/requirements.md": T_CHECK + "- " + _tag + " CHK005 A\n"})
scenario("tasks_input_open_in_a_quoted_li", 1, "tasks-open", files={"tasks.md": T_TASKS + '<li title="><input type=checkbox checked> T005 A">\n'})
scenario("tasks_input_open_in_a_table_row", 1, "tasks-open", files={"tasks.md": T_TASKS + "| T005 | <input type=checkbox checked> |\n"})
scenario("checklist_has_no_note_exception", 1, "checklist-open", files={"checklists/requirements.md": T_CHECK + "- [x] T001 a\n- T001 note\n"})
scenario("tasks_bare_box_is_not_a_task", 0, files={"tasks.md": T_TASKS + "[ ] T005 A paragraph, not a list item\n"})
scenario("tasks_checked_input_is_open", 1, "tasks-open", files={"tasks.md": T_TASKS + '<li><input type="checkbox" checked> T005 A</li>\n* [x] T006 B\n1. [X] T007 C\n'})
# G-F7 (G-REV-3): an open box anywhere in a task-list line, a task id with no box, a table row, a lone CR; and what must stay quiet
for _n, _line in (("no_box", "- T005 pending"), ("bold_box", "- **[ ] T005** A"), ("box_after_id", "- T005 [ ] A"), ("box_after_id_dash", "- T005 [-] A"), ("table_row", "| T005 | [ ] |"),
                  ("table_row_other", "| **T005** | [wip] | A |"), ("table_row_other_second_cell", "| 1 | **T005** | [wip] | A |"), ("emphasised_id", "- **T005** pending"), ("backtick_id", "- `T005` pending"), ("numbered_no_box", "1. T005 pending"),
                  ("quoted_no_box", "> - T005 pending"), ("done_box_then_open_box", "- [x] T005 A [ ] B"), ("word_box", "- [no] T005 A"), ("symbol_box", "- [\u2717] T005 A"), ("li_no_box", "<li>T005 pending</li>")):
    scenario("tasks_form_" + _n, 1, "tasks-open", files={"tasks.md": T_TASKS + _line + "\n"})
scenario("tasks_form_lone_cr", 1, "tasks-open", files={"tasks.md": (T_TASKS + "- [x] T005 A\r- [ ] T006 B\n")})
scenario("tasks_form_lone_cr_alone", 1, "tasks-open", files={"tasks.md": (T_TASKS.rstrip("\n") + "\r- [ ] T006 B\n")})
scenario("tasks_form_lone_cr_in_report", 1, "verdict-fail", report=report_text(verdict="FAIL").replace("\n**Verifier**", "\r**Verifier**", 1))
for _n, _line in (("mention_in_prose", "- the order follows T005 and then T006"), ("paragraph_mention", "Note: T005 is the last task"), ("code_span_box", "- [x] T005 toggle the `[ ]` box"),
                  ("footnote_in_list", "- [x] T005 see [1] and [sic]"), ("table_without_id", "| Symbol | [ ] |"), ("table_done_row", "| T005 | [x] |"), ("link_after_id", "- [x] T005 [see](docs/a.md)")):
    scenario("tasks_form_quiet_" + _n, 0, files={"tasks.md": T_TASKS + _line + "\n"})
for _n, _line in (("word_box", "- [no] CHK005 A"), ("symbol_box", "- [\u2717] CHK005 A"), ("box_after_id", "- CHK005 [ ] A"), ("bold_box", "- **[ ] CHK005** A"), ("na_box", "- [N/A] CHK005 A")):
    scenario("checklist_form_" + _n, 1, "checklist-open", files={"checklists/requirements.md": T_CHECK + _line + "\n"})
scenario("checklist_form_lone_cr", 1, "checklist-open", files={"checklists/requirements.md": T_CHECK.rstrip("\n") + "\r- [ ] CHK005 A\n"})
scenario("checklist_form_quiet_footnote", 0, files={"checklists/requirements.md": T_CHECK + "- [x] CHK005 see [1] and `[ ]`\n"})
# C1 (G-F7 round 2, R2F2 to R2F4): a blank box is a box whatever follows it; an id wrapped in emphasis, a link bracket or a parenthesis, or in another cell of a table row, starts a task;
# a task line that opens a comment of its own is never done. What must stay quiet is below them.
for _n, _line in (("blank_box_colon", "- [ ]: T005 A"), ("blank_box_paren", "- [ ](u) T005 A"), ("blank_box_ref", "- [ ][r] T005 A"), ("underscored_id", "- __T005__ pending"),
                  ("link_id", "- [T005](u) pending"), ("link_id_mark", "- [T005](u) [~] A"), ("bold_mark_box", "- **[-] T005** skipped"), ("paren_id", "- (T005)"),
                  ("table_id_second_cell", "| 1 | T005 | [ ] |"), ("bold_blank_box", "- **[ ] T005** A")):
    scenario("tasks_c1_" + _n, 1, "tasks-open", files={"tasks.md": T_TASKS + _line + "\n"})
for _n, _line in (("table_id_head_no_box", "| T005 | pending |"), ("table_bold_id_head_no_box", "| **T005** | pending | A |"), ("angle_id", "- <T005>")):
    scenario("tasks_c1_" + _n, 1, "tasks-open", files={"tasks.md": T_TASKS + _line + "\n"})
for _n, _line in (("hash_id", "- #T005 todo"), ("lowercase_id", "- t005"), ("dashed_id", "- T-005"), ("table_head_cell_prose", "| Task | Status |"), ("table_head_id_with_a_suffix", "| T005-notes | pending |"),
                  ("prose_with_a_footnote", "- see [1] about the rule"), ("angle_prose", "- <b>bold</b> note")):
    scenario("tasks_c1_quiet_" + _n, 0, files={"tasks.md": T_TASKS + _line + "\n"})
for _n, _line in (("done_bold_box", "- **[x] T005** done"), ("id_with_a_suffix", "- T005_notes are prose"), ("table_cell_without_box", "| 1 | T005 | pending |"), ("done_then_mark_mid_line", "- [x] T005 and [-] T006"),
                  ("link_to_a_reference", "- [x]: T005 reference"), ("prose_in_parentheses", "- (see T005)")):
    scenario("tasks_c1_quiet_" + _n, 0, files={"tasks.md": T_TASKS + _line + "\n"})
# #36: a box-less line that begins with the id of a ticked task is a note about it, not a second, open copy; every other box-less or boxed form stays open
T_MENTIONS = "\n## Dependencies & Execution Order\n\n- T001 blocks everything\n- T002 and T009 can run in parallel\n- **T001** must finish first\n1. T002 [P] can run with T003\n- T003 [US1] closes the story\n| T003 | after T002 |\n"
scenario("tasks_mention_quiet_order_notes", 0, files={"tasks.md": T_TASKS + T_MENTIONS})
for _n, _text in (("arrow", "- T001 \u2192 T002 \u2192 T003\n"), ("quoted", "> - T002 then T003\n"),
                  ("code_span_box", "- [x] T005 A\n- T005 toggles the `[ ]` box\n")):
    scenario("tasks_mention_quiet_" + _n, 0, files={"tasks.md": T_TASKS + _text})
for _n, _text in (("no_done_line", "- T005 blocks T001\n"), ("done_only_in_a_fence", "```\n- [x] T005 A\n```\n- T005 pending\n"), ("done_only_in_a_comment", "<!--\n- [x] T005 A\n-->\n- T005 pending\n"),
                  ("ticked_and_open", "- [x] T005 A\n- [ ] T005 A\n"), ("mark_box_after_the_id", "- [x] T005 A\n- T005 [-] half\n"), ("word_box_after_the_id", "- [x] T005 A\n- T005 [no] later\n"),
                  ("blank_box_after_the_id", "- [x] T005 A\n- T005 [ ] again\n"), ("table_row_with_a_box", "- [x] T005 A\n| T005 | [ ] |\n"), ("done_line_not_led_by_the_id", "- [x] see T005 later\n- T005 pending\n"),
                  ("mark_head_box_is_not_done", "- [-] T005 A\n- T005 note\n"), ("input_after_the_id", "- [x] T005 A\n- T005 again <input type=checkbox>\n"),
                  ("unread_input_after_the_id", "- [x] T005 A\n- T005 second half <input type=&#99;heckbox>\n"), ("split_input_after_the_id", "- [x] T005 A\n- T005 again <input title=x\n  type=checkbox>\n"), ("checked_input_does_not_close", '<li><input type="checkbox" checked> T005 A</li>\n- T005 note\n'), ("done_box_then_open_box", "- [x] T005 A [ ] B\n- T005 note\n")):
    scenario("tasks_mention_open_" + _n, 1, "tasks-open", files={"tasks.md": T_TASKS + _text})
scenario("tasks_c1_comment_opened_on_a_done_line", 1, "tasks-open", warns="hidden-open-row", files={"tasks.md": T_TASKS + "- [x] T005 A <!-- x\n- [ ] T006 hidden\n-->\n"})
scenario("tasks_c1_comment_closed_on_its_line_stays_done", 0, files={"tasks.md": T_TASKS + "- [x] T005 A <!-- a note -->\n"})
scenario("checklist_c1_comment_opened_on_a_done_item", 1, "checklist-open", warns="hidden-open-row", files={"checklists/requirements.md": T_CHECK + "- [x] CHK005 A <!-- x\n- [ ] CHK006 hidden\n-->\n"})
scenario("checklist_c1_blank_box_colon", 1, "checklist-open", files={"checklists/requirements.md": T_CHECK + "- [ ]: CHK005 A\n"})
scenario("tasks_link_is_not_a_box", 0, files={"tasks.md": T_TASKS + "- [x](docs/a.md) T005 A link\n"})
# G-F2 R2F7: a properly closed comment hides an open box or a Findings row: a warning, never a refusal
scenario("hidden_open_row_checklist", 0, warns="hidden-open-row", files={"checklists/requirements.md": T_CHECK + "<!--\n- [ ] CHK009 hidden\n-->\n"})
scenario("hidden_open_row_spec", 0, warns="hidden-open-row", files={"spec.md": T_SPEC + "<!-- - [ ] T9 an example -->\n"})
scenario("hidden_open_row_findings", 0, warns="hidden-open-row", report=report_text(tail="\n<!--\n| F-1 | blocker | hidden | - |\n-->\n"))
scenario("hidden_comment_without_a_row_is_quiet", 0, files={"tasks.md": T_TASKS + "<!-- a plain note -->\n"})
# G-F2 R2F4: a receipt is optional evidence; when it exists it must read and agree, with exactly the kernel's keys
for _n, _kw in (("feature_other", {"feature": "other"}), ("schema_99", {"schema": 99}), ("schema_true", {"schema": True}), ("exit_7", {"exit": 7}), ("exit_false", {"exit": False}),
                ("extra_key", {"secret": "x"}), ("base_other", {"base": "1" * 40}), ("head_other", {"head": "2" * 40}), ("gate_fail", {"gate": "fail"})):
    scenario("receipt_" + _n, 1, "receipt-disagrees", files={"gate-receipt.json": json.dumps(dict(T_RECEIPT, **_kw))})
scenario("receipt_missing_key", 1, "receipt-disagrees", files={"gate-receipt.json": json.dumps({k: v for k, v in T_RECEIPT.items() if k != "tree"})})
scenario("receipt_three_keys_copied_from_the_report", 1, "receipt-disagrees", files={"gate-receipt.json": json.dumps({"gate": "pass", "command": "python -m pytest -q", "codeHash": T_HASH})})
scenario("receipt_duplicate_keys", 1, "receipt-disagrees", files={"gate-receipt.json": json.dumps(T_RECEIPT)[:-1] + ', "gate": "pass"}'})
scenario("receipt_abbreviated_head_agrees", 0, files={"gate-receipt.json": json.dumps(T_RECEIPT)}, report=report_text(base=T_BASE[:9], head=T_HEAD[:12]))


def scenario_case(spec):
    name, ex, keys, warns, files, report, opts = spec

    def run_it():
        res = judged(files, report, **opts)
        expect(res.exit == ex and set(res.keys) == keys and set(res.warning_words) == warns,
               "%s: exit %d keys %s warnings %s; expected exit %d keys %s warnings %s" % (name, res.exit, sorted(res.keys), res.warning_words, ex, sorted(keys), sorted(warns)))
    return run_it


def case_a_fenced_task_example_is_not_counted():
    done, open_ids, total = parse_tasks(T_TASKS + "\n```\n- [ ] T009 example\n```\n")
    expect((done, open_ids, total) == (3, [], 3), "a fenced task example was counted: %r" % ((done, open_ids, total),))


def case_tasks_open_names_the_line_it_reads_as_a_task():
    # a box-less line that begins with an id no done line closes is read as an open task; the refusal names its line and text
    text = T_TASKS + "\n## Order\n\n- T009 \u2192 T002 \u2192 T003\n"
    res = judged({"tasks.md": text})
    detail = dict(res.refusals).get("tasks-open", "")
    expect(res.exit == 1 and res.keys == ["tasks-open"], "the order line gave %r" % res.refusals)
    expect(detail == "1 unchecked: T009 (tasks.md:9: - T009 \u2192 T002 \u2192 T003)", "the tasks-open detail was %r" % detail)
    quiet = judged({"tasks.md": text.replace("- T009", "- T001")})
    expect(quiet.exit == 0 and quiet.keys == [], "a note led by a ticked id (#36) gave %r" % quiet.refusals)
    held = dict(judged({"tasks.md": T_TASKS + "- T005 pending\n"}).refusals).get("tasks-open", "")
    expect(held == "1 unchecked: T005 (tasks.md:6: - T005 pending)", "the no-box form's detail was %r" % held)


def case_tasks_checked_forms_with_ids_are_counted():
    # every list marker carries a done box: a starred, numbered or plus item with `[x]` or `[X]` is a done task, counted
    got = parse_tasks(T_TASKS + "* [x] T006 B\n1. [X] T007 C\n+ [x] T008 D\n")
    expect(got == (6, [], 6), "the starred, numbered and plus done items gave %r" % (got,))


def case_tasks_mention_boxed_lines_stay_counted():
    # a line that carries a box keeps its own count: neither a mark head box nor a done head box with a blank box after it closes the id,
    # so the box-less note after each stays open too; the refusal names only lines parse_tasks counts, and task_lines drops only notes
    for text in ("- [-] T005 A\n- T005 note\n", "- [x] T005 A [ ] B\n- T005 note\n"):
        got = parse_tasks(T_TASKS + text)
        expect(got == (3, ["T005", "T005"], 5), "%r gave %r" % (text, got))
    noted = T_TASKS + "- T001 blocks T002\n- [ ] T009 more\n"
    where = open_task_where(noted, 8)
    expect("T009" in where and "blocks" not in where, "the refusal named %r" % where)
    expect(len(task_lines(noted)) == 4, "task_lines gave %r" % task_lines(noted))


def case_tasks_open_stray_note_survives_long_order_notes():
    # two long order notes fill the first note past the 200-character cap; the stray-box note is capped alone, never cut off behind them
    long = " \u2192 ".join("T00%d" % i for i in (8, 2, 3)) + " (" + "x" * 90 + ")"
    text = T_TASKS + "\n## Order\n\n- " + long + "\n- " + long.replace("T008", "T009", 1) + "\n- [ ] write the release note\n"
    detail = dict(judged({"tasks.md": text}).refusals).get("tasks-open", "")
    expect(detail.startswith("2 unchecked: T008, T009 (tasks.md:"), "the open tasks' note was %r" % detail)
    expect(detail.endswith("; 1 unchecked box(es) the task grammar does not read (`- [ ] T001`), line 11: - [ ] write the release note"),
           "the stray-box note was cut or lost: %r" % detail)


def symlink_or_not_run(src, dst, case):
    """addendum D.4: a file-symlink case is machine-dependent. True when the link was made; on native Windows without the symlink privilege
    (WinError 1314) the case `case` says NOT RUN and this is False (the case returns); any other error is raised as before."""
    try:
        os.symlink(src, dst)
        return True
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314 and sdrlib.posix_only("symlink privilege", case):
            return False
        raise


def case_a_separator_in_a_file_name_forges_no_line():
    # U+2028 and U+2029 are line breaks to str.splitlines() and to some terminals: a checklist named with one would print a forged "refused:" line
    if sdrlib.posix_only("Win32 file name: colon", "a_separator_in_a_file_name_forges_no_line"):  # addendum C.1 (d): `:` makes a stream on NTFS
        return
    with Tmp() as tmp:
        root = parse_project(tmp, {})
        for sep in ("\u2028", "\u2029"):
            put(root, "specs/sample/checklists/r%srefused: forged-%d.md" % (sep, ord(sep)), "- [ ] open item\n")
        code, out, _e = run_main(["check", "sample", "--root", root, "--parse-only"])
    forged = [ln for ln in out.splitlines() if ln.startswith("refused: forged")]
    expect("\u2028" not in out and "\u2029" not in out and not forged, "a line or paragraph separator reached the output: %r" % forged)
    expect("checklists/r?refused: forged-8232.md" in out, "the separator was not made visible: %r" % out)


def case_parse_report_reads_every_key():
    rep = parse_report(report_text(faults=[("f", "yes", "a.py:1")], findings=[("F-1", "minor", "w", "-")]))
    expect(rep.base == T_BASE and rep.head == T_HEAD and rep.code_hash == T_HASH and rep.round == "1" and rep.one("Verifier") == "independent", "a key was not read")
    expect(len(rep.criteria) == 2 and len(rep.faults) == 1 and len(rep.findings) == 1, "a table was not read by its header names")


def case_every_refusal_is_listed_not_only_the_first():
    files = {"tasks.md": T_TASKS + "- [ ] T004 More\n", "spec.md": T_SPEC + "x [NEEDS CLARIFICATION: ?]\n"}
    with Tmp() as tmp:
        root = parse_project(tmp, files, report_text(verifier=None, chash="sha256:abc"))
        code, out, _err = run_main(["check", "sample", "--root", root, "--parse-only"])
    keys = [ln.split(":")[1].strip() for ln in out.splitlines() if ln.startswith("refused: ")]
    expect(code == 1 and keys == ["tasks-open", "markers", "verifier-missing", "hash-malformed"], "refusals were %r (exit %d)" % (keys, code))
    expect(out.splitlines()[-1] == "speckit-gate: sample not done (4 refusals)", "the last line was %r" % out.splitlines()[-1])


def case_unfilled_template_exits_1():
    template = ("# <feature> Verification\n\n**Verdict**: [PASS | FAIL]\n**Verifier**: independent\n**Base**: <sha>\n**Head**: <sha>\n**Code hash**: <sha256:...>\n"
                "**Gate**: `<command>` exit <n>\n**Round**: 1\n\n## Criteria\n\n| ID | Holds | Test | Evidence |\n|---|---|---|---|\n| FR-001 | [yes | no] | <test> | <path.ext:NN> |\n")
    with Tmp() as tmp:
        root = parse_project(tmp, None, template)
        code, out, _err = run_main(["check", "sample", "--root", root, "--parse-only"])
    expect(code == 1 and "refused: verdict-unfilled" in out, "the unfilled template gave exit %d" % code)


def case_exit_2_cases():
    with Tmp() as tmp:
        code, out, _e = run_main(["check", "sample", "--root", os.path.join(tmp, "none")])
        expect(code == 2 and "speckit-gate: cannot gate: no specs/ directory under" in out, "no specs/ gave %d %r" % (code, out))
        os.makedirs(os.path.join(tmp, "empty", "specs"))
        code, out, _e = run_main(["check", "sample", "--root", os.path.join(tmp, "empty"), "--parse-only"])
        expect(code == 2 and "no feature directory" in out, "no feature directory gave %d %r" % (code, out))
        for label, payload in (("invalid utf-8", b"**Verdict**: PASS\n\xff\xfe\n"), ("binary", b"**Verdict**: PASS\x00\n")):
            root = parse_project(os.path.join(tmp, label.replace(" ", "")), None, "x")
            put(root, "specs/sample/verification.md", payload)
            code, out, _e = run_main(["check", "sample", "--root", root, "--parse-only"])
            expect(code == 2 and "cannot gate" in out, "an unreadable report (%s) gave %d %r" % (label, code, out))
        root = parse_project(os.path.join(tmp, "dirreport"), {"verification.md": None})
        os.makedirs(os.path.join(root, "specs", "sample", "verification.md"))
        code, _o, _e = run_main(["check", "sample", "--root", root, "--parse-only"])
        expect(code == 2, "a report that is a directory gave %d" % code)
        root = parse_project(os.path.join(tmp, "badreceipt"), {"gate-receipt.json": "{not json"})
        code, _o, _e = run_main(["check", "sample", "--root", root, "--parse-only"])
        expect(code == 2, "an unparseable receipt gave %d" % code)
        for argv in ([], ["check"], ["check", "sample", "--survivors", "bad"], ["check", "../x", "--root", root, "--parse-only"], ["check", "sample", "--nosuchflag"], ["check", "sample", "--tier", "D"]):
            code, out, _e = run_main(argv)
            expect(code == 2 and out.splitlines()[-1].startswith("speckit-gate: cannot gate"), "usage %r gave %d %r" % (argv, code, out))


def case_a_corrupted_sdrlib_is_exit_2():
    with Tmp() as tmp:
        shutil.copyfile(SELFTEST_FILE, os.path.join(tmp, "speckit-gate.py"))
        put(tmp, "sdrlib.py", "def broken(:\n")
        res = sdrlib.run(os.path.join(tmp, "speckit-gate.py"), ["check", "x", "--root", tmp], timeout=60)
        expect(res.rc == 2 and "cannot import sdrlib" in res.err, "a corrupted sdrlib gave %r %r" % (res.rc, res.err))


def case_json_shape():
    with Tmp() as tmp:
        root = parse_project(tmp, {"tasks.md": "# Tasks\n\n- [x] T001 Create the layout\n- [x] T002 Implement creation\n- [ ] T003 Implement more\n"})
        code, out, err = run_main(["check", "sample", "--root", root, "--parse-only", "--json"])
    obj = json.loads(out)
    expect(code == 1 and len(out.splitlines()) == 1 and sorted(obj) == ["codeHash", "exit", "feature", "mode", "refusals", "tasksDone", "tasksTotal", "warnings"], "the JSON keys were %r" % sorted(obj))
    expect(obj["refusals"][0]["key"] == "tasks-open" and obj["tasksDone"] == 2 and obj["tasksTotal"] == 3 and obj["feature"] == "sample" and obj["exit"] == 1, "the JSON values were %r" % obj)
    expect(obj["warnings"] and all(isinstance(w, str) and w.startswith("tasks-no-tests: ") for w in obj["warnings"]), "a warning was not a string: %r" % obj["warnings"])
    expect(err.strip().endswith("not done (1 refusals)"), "the summary line was not on stderr: %r" % err)


def case_warn_only_turns_a_refusal_into_a_warning():
    saved = globals()["WARN_ONLY"]
    try:
        globals()["WARN_ONLY"] = ("tasks-open",)
        res = judged({"tasks.md": T_TASKS + "- [ ] T004 More\n"})
        line = pass_line(res)
    finally:
        globals()["WARN_ONLY"] = saved
    expect(res.exit == 0 and res.keys == [] and "tasks-open" in res.warning_words and line.endswith("(warnings: tasks-open)"), "WARN_ONLY did not move the key: %r %r" % (res.keys, line))


def case_tasks_no_tests_warning():
    only_runs = "# Tasks\n\n- [x] T001 Create the layout\n- [x] T002 Implement creation in src/notes.py\n- [x] T003 Run the existing unittest suite\n- [x] T004 Verify all tests pass\n"
    res = judged({"tasks.md": only_runs})
    expect(res.exit == 0 and "tasks-no-tests" in res.warning_words, "tasks that only run tests did not warn: %r" % res.warning_words)
    detail = " ".join(d for w, d in res.warnings if w == "tasks-no-tests")
    expect("the tasks must name the tests they write" in detail and "tests are required" not in detail, "the tasks-no-tests message is not the true one: %r" % detail)
    res = judged({"tasks.md": T_TASKS})
    expect("tasks-no-tests" not in res.warning_words, "a write-the-test task still warned")
    expect(writes_a_test("- [ ] T005 [P] [US1] Contract test for POST /notes in tests/contract/test_notes.py"), "a contract test task was not read as a test task")
    expect(not writes_a_test("- [ ] T006 Run the existing unittest suite"), "a run-the-suite task was read as a test task")


def case_feature_dir_numbered_one_match():
    with Tmp() as tmp:
        root = parse_project(tmp, None, None, feature="001-sample")
        saved = globals()["NUMBERED_DIRS"]
        try:
            globals()["NUMBERED_DIRS"] = False
            try:
                check_feature(root, "sample", Opts(True))
                raise Fail("a numbered directory was accepted under the primary branch")
            except sdrlib.SdrExit as exc:
                expect(exc.code == 2 and "no feature directory" in exc.message, "the primary branch said %r" % exc.message)
            globals()["NUMBERED_DIRS"] = True
            res = check_feature(root, "sample", Opts(True))
        finally:
            globals()["NUMBERED_DIRS"] = saved
    expect(res.exit == 0 and res.dir == "specs/001-sample", "the numbered fallback gave exit %d dir %s" % (res.exit, res.dir))


def case_feature_dir_numbered_two_matches_is_exit_2():
    with Tmp() as tmp:
        root = parse_project(tmp, None, None, feature="001-sample")
        put(root, "specs/002-sample/spec.md", T_SPEC)
        saved = globals()["NUMBERED_DIRS"]
        try:
            globals()["NUMBERED_DIRS"] = True
            try:
                check_feature(root, "sample", Opts(True))
                raise Fail("two directories for one feature were accepted")
            except sdrlib.SdrExit as exc:
                expect(exc.code == 2 and "two directories" in exc.message, "two matches said %r" % exc.message)
        finally:
            globals()["NUMBERED_DIRS"] = saved


def case_output_is_clean():
    if sdrlib.posix_only("Win32 file name: bytes that are not UTF-16", "output_is_clean"):  # addendum C.1 (d): a bytes name is decoded as UTF-8 there
        return
    with Tmp() as tmp:
        root = parse_project(tmp, {"spec.md": T_SPEC + "x [NEEDS CLARIFICATION: \x1b[31mred]\n"})
        bad = os.path.join(os.fsencode(root), b"specs", b"sample", b"checklists", b"bad\xff.md")
        with open(bad, "wb") as fh:
            fh.write(b"- [ ] open item\n")
        code, out, _e = run_main(["check", "sample", "--root", root, "--parse-only"])
    expect(code == 1 and "\x1b" not in out and "refused: markers" in out, "a control character reached the output or the run crashed (exit %d)" % code)
    expect("WARNING checklist-review-open: checklists/bad\\udcff.md" in out, "an undecodable file name was not made visible: %r" % out)
    # G-F13 (finding 2): C1 controls (CSI U+009B, OSC U+009D) and the bidi overrides and isolates are made visible too
    for ch in ("\x80", "\x9b", "\x9d", "\x9f", "\u2028", "\u2029", "\u202a", "\u202e", "\u2066", "\u2069"):
        expect(ch not in clean("a" + ch + "b", 60) and clean("a" + ch + "b", 60) == "a?b", "U+%04X reached the output" % ord(ch))
    expect(clean("caf\u00e9 \u00a0 \u4e2d", 60) == "caf\u00e9 \u00a0 \u4e2d", "clean ate a printable character (U+00A0 is not a control)")
    with Tmp() as tmp:
        root = parse_project(tmp, {"spec.md": T_SPEC + "x [NEEDS CLARIFICATION: \x9b31m\u202ered]\n"})
        code, out, _e = run_main(["check", "sample", "--root", root, "--parse-only"])
    expect(code == 1 and "\x9b" not in out and "\u202e" not in out, "a C1 control or a bidi override in the spec reached the output")


def case_status_states():
    def state(files, report=None):
        with Tmp() as tmp:
            st = status_of(parse_project(tmp, files, report), "sample", Opts(True))
        return st["state"], st["report"], st["exit"]
    gone = {"verification.md": None}
    expect(state({"spec.md": None, **gone})[0] == "absent", "no spec.md is not absent")
    expect(state({"plan.md": None, "tasks.md": None, **gone})[0] == "specified", "spec only is not specified")
    expect(state({"tasks.md": None, **gone})[0] == "planned", "plan, no tasks is not planned")
    expect(state({"tasks.md": T_TASKS.replace("[x]", "[ ]"), **gone})[0] == "tasked", "no task done is not tasked")
    expect(state({"tasks.md": T_TASKS.replace("T003", "T003", 1).replace("- [x] T003", "- [ ] T003"), **gone})[0] == "building", "some tasks done is not building")
    expect(state(gone)[0] == "built-unverified", "all done and no report is not built-unverified")
    # G-F11 (finding 3): `Opts(True)` is the offline parse (--parse-only): nothing bound the report to code, so its pass is `built-unverified`, never the word `done`
    expect(state(None) == ("built-unverified", "pass", 0), "an offline parse of a passing report is not built-unverified: %r" % (state(None),))
    expect(state({"tasks.md": T_TASKS + "- [ ] T004 x\n"})[0] == "refused", "a report over an open task is not refused (refused wins over building)")
    expect(state(None, report_text(verdict="FAIL"))[:2] == ("refused", "fail"), "a FAIL report is not refused/fail")
    with Tmp() as tmp:
        root = parse_project(tmp, {"verification.md": None})
        put(root, "specs/sample/verification.md", b"\xff\xfe")
        st = status_of(root, "sample", Opts(True))
    expect(st["report"] == "unreadable" and st["exit"] == 2, "an unreadable report was not reported as such: %r" % st)


def case_status_never_writes_and_shapes_the_line():
    with Tmp() as tmp:
        root = parse_project(tmp)

        def snapshot():
            return sorted((os.path.join(h, n), os.path.getmtime(os.path.join(h, n))) for h, _d, ns in os.walk(root) for n in ns)
        before = snapshot()
        code, out, _e = run_main(["status", "sample", "--root", root, "--parse-only"])
        expect(snapshot() == before, "status changed the tree")
        obj = json.loads(out.splitlines()[0])
        expect(code == 0 and sorted(obj) == ["dir", "exit", "feature", "markers", "mode", "report", "state", "tasksDone", "tasksTotal"], "the status keys were %r" % sorted(obj))
        code, out, _e = run_main(["status", "sample", "--root", os.path.join(tmp, "nowhere")])
        expect(code == 2, "status with no specs/ gave %d" % code)


def case_a_fifo_or_a_device_is_exit_2_not_a_hang():
    if sdrlib.posix_only("fifo", "a_fifo_or_a_device_is_exit_2_not_a_hang"):  # memo 1.2: mkfifo
        return
    with Tmp() as tmp:
        for rel in ("verification.md", "tasks.md", "spec.md", "gate-receipt.json", "checklists/requirements.md"):
            root = parse_project(os.path.join(tmp, rel.replace("/", "_")))
            path = os.path.join(root, "specs", "sample", *rel.split("/"))
            if os.path.lexists(path):
                os.remove(path)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            os.mkfifo(path)
            code, out, _e = run_main(["check", "sample", "--root", root, "--parse-only"])
            expect(code == 2 and "not a regular file" in out, "a FIFO as %s gave exit %d %r" % (rel, code, out[-120:]))
        root = parse_project(os.path.join(tmp, "devnull"), {"verification.md": None})
        os.symlink(os.devnull, os.path.join(root, "specs", "sample", "verification.md"))
        code, out, _e = run_main(["check", "sample", "--root", root, "--parse-only"])
        # G-F7 (G-REV-4): before, a link to a device was opened and refused as "not a regular file" (exit 2); a link is now refused before any open (exit 1, `symlink-refused`)
        expect(code == 1 and "refused: symlink-refused" in out, "a link to a device as the report gave exit %d %r" % (code, out[-120:]))


def case_a_symbolic_link_is_never_followed():
    """A link among the files `check` reads, or a directory on the way to them, is refused by name and nothing is read through it; the sentinel outside
    the project is a good copy of the file, so a gate that followed the link would have passed."""
    with Tmp() as tmp:
        forms = ("spec.md", "plan.md", "tasks.md", "verification.md", "gate-receipt.json", "checklists/requirements.md", "checklists/ux.md", "checklists", "<feature>", "<specs>")
        for form in forms:
            root = parse_project(os.path.join(tmp, form.strip("<>").replace("/", "_")), {"checklists/ux.md": "- [x] UX1\n"})
            outside = os.path.join(tmp, "outside-" + form.strip("<>").replace("/", "_"))
            specs, fdir = os.path.join(root, "specs"), os.path.join(root, "specs", "sample")
            target = {"<specs>": specs, "<feature>": fdir}.get(form) or os.path.join(fdir, *form.split("/"))
            shutil.move(target, outside) if os.path.lexists(target) else put(outside, "x", "{}")
            if not symlink_or_not_run(outside, target, "a_symbolic_link_is_never_followed"):  # addendum D.4: machine-dependent
                return
            before = hashlib_sha(outside)
            code, out, _e = run_main(["check", "sample", "--root", root, "--parse-only"])
            expect(code == 1 and "refused: symlink-refused" in out and "sample done (" not in out.splitlines()[-1], "a link as %s gave exit %d %r" % (form, code, out[-160:]))
            expect(hashlib_sha(outside) == before, "the sentinel behind %s changed" % form)
        root = parse_project(os.path.join(tmp, "status"))
        os.remove(os.path.join(root, "specs", "sample", "verification.md"))
        os.symlink(os.path.join(tmp, "outside-spec.md"), os.path.join(root, "specs", "sample", "verification.md"))
        expect(status_of(root, "sample", Opts(True))["report"] == "unreadable", "status followed a link as the report")


def hashlib_sha(path):
    import hashlib
    h = hashlib.sha256()
    for here, dirs, names in sorted(os.walk(path)) if os.path.isdir(path) else [(os.path.dirname(path), [], [os.path.basename(path)])]:
        for n in sorted(names):
            with open(os.path.join(here, n), "rb") as fh:
                h.update(n.encode() + fh.read())
    return h.hexdigest()


def case_a_file_over_the_size_bound_is_exit_2():
    with Tmp() as tmp:
        root = parse_project(tmp, {"verification.md": None})
        put(root, "specs/sample/verification.md", b"a" * (4 * 1024 * 1024 + 1))  # the literal bound, not MAX_BYTES: a constant raised to 400 MB must not survive
        code, out, _e = run_main(["check", "sample", "--root", root, "--parse-only"])
        expect(code == 2 and "larger than" in out, "an oversize report gave exit %d %r" % (code, out[-120:]))
        put(root, "specs/sample/verification.md", report_text() + "\n<!-- " + "a" * (4 * 1024 * 1024 - len(report_text()) - 11) + " -->\n")
        expect(os.path.getsize(os.path.join(root, "specs", "sample", "verification.md")) == 4 * 1024 * 1024, "the test file is not exactly 4 MiB")
        code, out, _e = run_main(["check", "sample", "--root", root, "--parse-only"])
        expect(code == 0, "a report of exactly 4 MiB gave exit %d %r" % (code, out[-120:]))


def case_huge_numbers_are_a_refusal_never_a_traceback():
    for label, report, key in (("a 5000-digit gate exit", report_text(gate="`pytest` exit " + "9" * 5000), "gate-not-recorded"),
                               ("a 5000-digit line number", report_text(rows=[T_ROWS[0], ("FR-002", "yes", T_ROWS[1][2], "src/notes.py:" + "9" * 5000)]), "evidence-missing")):
        try:
            res = judged(None, report)
        except Exception as exc:  # noqa: any crash here is the defect
            raise Fail("%s crashed the gate: %s: %s" % (label, type(exc).__name__, exc))
        expect(res.exit == 1 and key in res.keys, "%s gave %r" % (label, res.refusals))


def case_a_receipt_with_a_bom_is_read_not_exit_2():
    with Tmp() as tmp:
        root = parse_project(tmp, {"gate-receipt.json": "\ufeff" + json.dumps(T_RECEIPT)})
        try:
            code, out, err = run_main(["check", "sample", "--root", root, "--parse-only"])
        except Exception as exc:  # noqa: an unreadable receipt is the defect
            raise Fail("a receipt with a byte-order mark was not read: %s: %s" % (type(exc).__name__, exc))
    expect(code == 0, "a receipt with a byte-order mark gave exit %d %r" % (code, (out + err)[-200:]))


def case_a_deeply_nested_receipt_is_a_refusal_never_a_traceback():
    deep = '{"a":' + "[" * 100000 + "]" * 100000 + "}"
    with Tmp() as tmp:
        root = parse_project(tmp, {"gate-receipt.json": deep})
        try:
            code, out, err = run_main(["check", "sample", "--root", root, "--parse-only"])
        except Exception as exc:  # noqa: any crash here is the defect
            raise Fail("a 100000-deep receipt crashed the gate: %s: %s" % (type(exc).__name__, exc))
    expect(code == 1 and "refused: receipt-disagrees" in out and "Traceback" not in out + err, "a deeply nested receipt gave exit %d %r" % (code, (out + err)[-200:]))


def case_auto_decided_is_counted_and_printed():
    with Tmp() as tmp:
        root = parse_project(tmp)
        res = check_feature(root, "sample", Opts(True))
        code, out, _e = run_main(["check", "sample", "--root", root, "--parse-only"])
    expect(res.auto_decided == 1, "the Auto-decided line of spec.md was counted %d times" % res.auto_decided)
    expect(code == 0 and "Auto-decided: 1" in out.splitlines(), "the pass did not print `Auto-decided: 1`: %r" % out)


def case_status_of_a_project_with_no_git_is_never_done():
    with Tmp() as tmp:
        root = parse_project(tmp)
        saved = os.environ.get("GIT_CEILING_DIRECTORIES")
        os.environ["GIT_CEILING_DIRECTORIES"] = tmp
        try:
            st = status_of(root, "sample", Opts(False))
            explicit = status_of(root, "sample", Opts(True))
        finally:
            if saved is None:
                os.environ.pop("GIT_CEILING_DIRECTORIES", None)
            else:
                os.environ["GIT_CEILING_DIRECTORIES"] = saved
    expect(st["state"] == "built-unverified" and st["exit"] == 2 and st["mode"] == "n/a", "status with no repository was %r" % st)
    expect(explicit["state"] == "built-unverified" and explicit["exit"] == 0 and explicit["mode"] == "n/a", "status --parse-only was %r" % explicit)  # G-F11: the offline parse never says done


# Cases whose printed name is free text (the names the Windows case table carries, addendum C.1 (d) and C.2 (d)): [(name, function)],
# run after the case_* functions, in definition order.
NAMED_CASES = []


def named(name):
    def keep(fn):
        NAMED_CASES.append((name, fn))
        return fn
    return keep


WINDOWS_CASE = "a judged file spelled in another case is exit 2 windows-case, never read"
WINDOWS_NAME = "speckit-gate: a git name Windows cannot hold is exit 2 windows-name and nothing is opened"


@named(WINDOWS_CASE)
def named_windows_case():
    """Native Windows (addendum C.2 (d)): `Spec.md` on disk is not read for `spec.md`; its bytes are not UTF-8, so a read would say so."""
    if sdrlib.windows_only("case-sensitive file system", WINDOWS_CASE):
        return
    with Tmp() as tmp:
        root = parse_project(tmp, files={"spec.md": None})
        put(root, "specs/sample/Spec.md", b"\xff\xfe not UTF-8\n")
        code, out, err = run_main(["check", "sample", "--root", root, "--parse-only"])
    said = out + err
    expect(code == 2 and "windows-case: " in said and "Spec.md is not spelled spec.md" in said and "not UTF-8" not in said,
           "a mis-cased spec.md gave exit %s: %r" % (code, said[-400:]))


WINDOWS_FOLDER_CASE = "a feature folder spelled in another case is exit 2 windows-case naming the folder"


@named(WINDOWS_FOLDER_CASE)
def named_windows_folder_case():
    """Native Windows (#41): `specs/Sample` on disk opens for `specs/sample`, and git holds the other spelling; every component below
    the root is judged, so the message names the folder, never `spec.md`."""
    if sdrlib.windows_only("case-sensitive file system", WINDOWS_FOLDER_CASE):
        return
    with Tmp() as tmp:
        root = parse_project(tmp, feature="Sample")
        code, out, err = run_main(["check", "sample", "--root", root, "--parse-only"])
    said = out + err
    expect(code == 2 and "windows-case: " in said and "Sample is not spelled sample; " in said, "a mis-cased feature folder gave exit %s: %r" % (code, said[-400:]))


WINDOWS_FEATURE_NAME = "a feature name Windows cannot create is exit 2 windows-name for check, status and hash, and x.y, null, console are still names"
POSIX_FEATURE_NAME = "on POSIX a Windows device name is still a feature name"
WINDOWS_ODD_NAMES = ("x.", "nul", "NUL.tar.gz", "com1")


@named(WINDOWS_FEATURE_NAME)
def named_windows_feature_name():
    """Native Windows (#43): `x.` would judge `specs/x` (Win32 drops the trailing dot) and `nul` is a device; each is exit 2 windows-name
    before anything is read, in every subcommand that takes a feature. A name Windows can create keeps its answer (absent here)."""
    if sdrlib.windows_only("legal name on POSIX", WINDOWS_FEATURE_NAME):
        return
    with Tmp() as tmp:
        root = parse_project(tmp, feature="x")
        for name in WINDOWS_ODD_NAMES:
            for argv in (["check", name, "--root", root, "--parse-only"], ["status", name, "--root", root, "--parse-only"], ["hash", name, "--root", root]):
                code, out, err = run_main(argv)
                expect(code == 2 and "windows-name: " in out + err, "%s gave exit %s: %r" % (" ".join(argv[:2]), code, (out + err)[-300:]))
        for name in ("x.y", "null", "console"):
            code, out, err = run_main(["status", name, "--root", root, "--parse-only"])
            expect(code == 0 and '"state":"absent"' in out.replace(" ", "") and "windows-name" not in out + err, "status %s gave exit %s: %r" % (name, code, (out + err)[-300:]))


@named(POSIX_FEATURE_NAME)
def named_posix_feature_name():
    """POSIX (#43): the refusal is native Windows only; on Linux and macOS `x.`, `nul`, `NUL.tar.gz` and `com1` are still feature names."""
    if sdrlib.posix_only("POSIX output", POSIX_FEATURE_NAME):
        return
    with Tmp() as tmp:
        root = parse_project(tmp, feature="x")
        for name in WINDOWS_ODD_NAMES:
            code, out, err = run_main(["status", name, "--root", root, "--parse-only"])
            expect(code == 0 and '"state":"absent"' in out.replace(" ", "") and "windows-name" not in out + err, "status %s gave exit %s: %r" % (name, code, (out + err)[-300:]))


@named("a feature name with a trailing space is not a feature name, on every system")
def named_trailing_space_name():
    """Every OS (#43): FEATURE_RE already refuses `x ` (a trailing space Windows would drop), exit 2, before the Windows-only check."""
    with Tmp() as tmp:
        root = parse_project(tmp, feature="x")
        for argv in (["check", "x ", "--root", root, "--parse-only"], ["status", "x ", "--root", root, "--parse-only"], ["hash", "x ", "--root", root]):
            code, out, err = run_main(argv)
            expect(code == 2 and "is not a feature name" in out + err and "windows-name" not in out + err, "%s gave exit %s: %r" % (argv[0], code, (out + err)[-300:]))


@named("a judged file that is missing keeps its existing answer (no windows-case)")
def named_a_missing_judged_file():
    """Every OS (addendum C.2 (d)): the guard asks only about a file that exists, so a missing plan.md is still `no-plan`, exit 1."""
    with Tmp() as tmp:
        root = parse_project(tmp, files={"plan.md": None})
        code, out, err = run_main(["check", "sample", "--root", root, "--parse-only"])
    expect(code == 1 and "refused: no-plan: " in out and "windows-case" not in out + err, "a missing plan.md gave exit %s: %r" % (code, (out + err)[-400:]))


@named(WINDOWS_NAME)
def named_windows_name():
    """Native Windows (addendum C.1 (d), the guarded site of uncommitted_artifacts): a checklist name git holds with a colon is exit 2
    windows-name before the name is looked up on disk (where `x:y.md` would be a stream of `x`), and nothing is created."""
    if sdrlib.windows_only("legal name on POSIX", WINDOWS_NAME):
        return
    with Tmp() as tmp:
        root = parse_project(tmp)
        got = None
        with sdrlib.git_isolation(tmp):
            for args in (("init", "-q", "-b", "main"), ("config", "user.name", "t"), ("config", "user.email", "t@t"), ("config", "commit.gpgsign", "false"),
                         ("add", "-A"), ("commit", "-q", "-m", "base")):
                r = sdrlib.git(root, *args)
                expect(r.rc == 0, "git %s failed: %s" % (args[0], r.err))
            sdrlib.commit_paths(root, {"specs/sample/checklists/x:y.md": b"- [x] CHK9 x\n"}, "refs/heads/main", "a name Windows cannot hold")
            cdir = os.path.join(root, "specs", "sample", "checklists")
            before = sorted(os.listdir(cdir))
            try:
                uncommitted_artifacts(root, "specs/sample")
            except sdrlib.SdrExit as exc:
                got = exc
            after = sorted(os.listdir(cdir))
    expect(got is not None and got.code == sdrlib.EXIT_CANNOT and "windows-name: specs/sample/checklists/x:y.md " in got.message
           and "nothing was read" in got.message, "the colon name gave %r" % (got and got.message))
    expect(after == before, "the checklist directory changed: %r -> %r" % (before, after))


SEPARATOR_TWIN = "a separator in a file name forges no line (no colon in the name)"
CLEAN_TWIN = "the output is clean of controls, C1 controls, separators and bidi overrides (no file name)"
SURROGATE_TWIN = "an undecodable file name is made visible (a lone surrogate on Windows)"
JUNCTION_TWIN = "a junction among what check reads is refused like a link"


@named(SEPARATOR_TWIN)
def named_separator_twin():
    """Every OS (addendum C.1 (d)): the separator case with a name Windows can hold (no colon), the same two assertions."""
    with Tmp() as tmp:
        root = parse_project(tmp, {})
        for sep in ("\u2028", "\u2029"):
            put(root, "specs/sample/checklists/r%srefused- forged-%d.md" % (sep, ord(sep)), "- [ ] open item\n")
        code, out, _e = run_main(["check", "sample", "--root", root, "--parse-only"])
    forged = [ln for ln in out.splitlines() if ln.startswith("refused- forged")]
    expect("\u2028" not in out and "\u2029" not in out and not forged, "a line or paragraph separator reached the output: %r" % forged)
    expect("checklists/r?refused- forged-8232.md" in out, "the separator was not made visible: %r" % out)


@named(CLEAN_TWIN)
def named_clean_twin():
    """Every OS (addendum C.1 (d)): output_is_clean less its undecodable file name and that one assertion."""
    with Tmp() as tmp:
        root = parse_project(tmp, {"spec.md": T_SPEC + "x [NEEDS CLARIFICATION: \x1b[31mred]\n"})
        code, out, _e = run_main(["check", "sample", "--root", root, "--parse-only"])
    expect(code == 1 and "\x1b" not in out and "refused: markers" in out, "a control character reached the output or the run crashed (exit %d)" % code)
    for ch in ("\x80", "\x9b", "\x9d", "\x9f", "\u2028", "\u2029", "\u202a", "\u202e", "\u2066", "\u2069"):
        expect(ch not in clean("a" + ch + "b", 60) and clean("a" + ch + "b", 60) == "a?b", "U+%04X reached the output" % ord(ch))
    expect(clean("caf\u00e9 \u00a0 \u4e2d", 60) == "caf\u00e9 \u00a0 \u4e2d", "clean ate a printable character (U+00A0 is not a control)")
    with Tmp() as tmp:
        root = parse_project(tmp, {"spec.md": T_SPEC + "x [NEEDS CLARIFICATION: \x9b31m\u202ered]\n"})
        code, out, _e = run_main(["check", "sample", "--root", root, "--parse-only"])
    expect(code == 1 and "\x9b" not in out and "\u202e" not in out, "a C1 control or a bidi override in the spec reached the output")


@named(SURROGATE_TWIN)
def named_surrogate_twin():
    """Machine-dependent (addendum C.1 (d)): output_is_clean whole, every assertion kept, the name given as the str `bad\\udcff.md` (on POSIX
    os.fsencode makes it the original's bytes; on Windows a lone surrogate, which NTFS may refuse: then NOT RUN)."""
    with Tmp() as tmp:
        root = parse_project(tmp, {"spec.md": T_SPEC + "x [NEEDS CLARIFICATION: \x1b[31mred]\n"})
        bad = os.path.join(root, "specs", "sample", "checklists", "bad\udcff.md")
        try:
            with open(bad, "wb") as fh:
                fh.write(b"- [ ] open item\n")
        except (OSError, UnicodeError):
            if sdrlib.posix_only("NTFS lone-surrogate name", SURROGATE_TWIN):
                return
            raise
        code, out, _e = run_main(["check", "sample", "--root", root, "--parse-only"])
    expect(code == 1 and "\x1b" not in out and "refused: markers" in out, "a control character reached the output or the run crashed (exit %d)" % code)
    expect("WARNING checklist-review-open: checklists/bad\\udcff.md" in out, "an undecodable file name was not made visible: %r" % out)
    for ch in ("\x80", "\x9b", "\x9d", "\x9f", "\u2028", "\u2029", "\u202a", "\u202e", "\u2066", "\u2069"):
        expect(ch not in clean("a" + ch + "b", 60) and clean("a" + ch + "b", 60) == "a?b", "U+%04X reached the output" % ord(ch))
    expect(clean("caf\u00e9 \u00a0 \u4e2d", 60) == "caf\u00e9 \u00a0 \u4e2d", "clean ate a printable character (U+00A0 is not a control)")
    with Tmp() as tmp:
        root = parse_project(tmp, {"spec.md": T_SPEC + "x [NEEDS CLARIFICATION: \x9b31m\u202ered]\n"})
        code, out, _e = run_main(["check", "sample", "--root", root, "--parse-only"])
    expect(code == 1 and "\x9b" not in out and "\u202e" not in out, "a C1 control or a bidi override in the spec reached the output")


@named(JUNCTION_TWIN)
def named_junction_twin():
    """Native Windows (addendum D.4 (d)): a junction (no privilege needed) as a directory `check` reads through is refused like a link and
    nothing is read through it; the directory forms of a_symbolic_link_is_never_followed."""
    if sdrlib.windows_only("junction", JUNCTION_TWIN):
        return
    with Tmp() as tmp:
        for form in ("checklists", "<feature>", "<specs>"):
            root = parse_project(os.path.join(tmp, form.strip("<>")), {"checklists/ux.md": "- [x] UX1\n"})
            outside = os.path.join(tmp, "outside-" + form.strip("<>"))
            specs, fdir = os.path.join(root, "specs"), os.path.join(root, "specs", "sample")
            target = {"<specs>": specs, "<feature>": fdir}.get(form) or os.path.join(fdir, form)
            shutil.move(target, outside)
            sdrlib.junction(target, outside)
            before = hashlib_sha(outside)
            code, out, _e = run_main(["check", "sample", "--root", root, "--parse-only"])
            expect(code == 1 and "refused: symlink-refused" in out and "sample done (" not in out.splitlines()[-1], "a junction as %s gave exit %d %r" % (form, code, out[-160:]))
            expect(hashlib_sha(outside) == before, "the sentinel behind %s changed" % form)


def tiny_corpus(tmp, row_exit="0"):
    fx = os.path.join(tmp, "fx")
    for n, t in (("spec.md", T_SPEC), ("plan.md", T_PLAN), ("tasks.md", T_TASKS), ("verification.md", report_text())):
        put(fx, "base/specs/sample/" + n, t)
    put(fx, "cases/ok/verification.md", report_text())
    put(fx, "cases/open/overlay/tasks.md", T_TASKS + "- [ ] T004 x\n")
    rows = "ok\t%s\t-\t-\t-\tn\nopen\t1\ttasks-open\t-\t-\tn\n" % row_exit
    put(fx, "EXPECTED.tsv", rows)
    return fx


def case_corpus_runner_judges_a_tiny_corpus():
    with Tmp() as tmp:
        fx = tiny_corpus(tmp)
        got = {c: ok for c, ok, _d in run_corpus(fx)}
    expect(got.get("ok") and got.get("open"), "a good tiny corpus failed: %r" % got)
    expect([c for c, ok in got.items() if not ok and c in ("ok", "open")] == [], "a case failed")


def case_corpus_runner_guards_a_case_with_no_row_and_a_key_with_no_case():
    with Tmp() as tmp:
        fx = tiny_corpus(tmp)
        put(fx, "cases/stray/verification.md", report_text())
        got = {c: (ok, d) for c, ok, d in run_corpus(fx)}
    expect(got.get("stray", (True, ""))[0] is False and "no row" in got["stray"][1], "a case directory with no row passed: %r" % (got.get("stray"),))
    expect(got.get("no-spec", (True, ""))[0] is False and "no corpus case" in got["no-spec"][1], "a key with no case passed: %r" % (got.get("no-spec"),))
    expect("tasks-open" not in got, "a key a row names was reported as uncovered")


def case_corpus_runner_fails_a_flipped_row():
    with Tmp() as tmp:
        fx = tiny_corpus(tmp, row_exit="1")
        got = {c: ok for c, ok, _d in run_corpus(fx)}
        os.remove(os.path.join(fx, "cases", "open", "overlay", "tasks.md"))
        os.rmdir(os.path.join(fx, "cases", "open", "overlay"))
        os.rmdir(os.path.join(fx, "cases", "open"))
        got2 = {c: ok for c, ok, _d in run_corpus(fx)}
        code, _o, _e = run_main(["corpus", os.path.join(tmp, "nowhere")])
    expect(got.get("ok") is False, "a flipped row passed")
    expect(got2.get("open") is False, "a row with no case directory passed")
    expect(code == 2, "a missing corpus directory gave %d" % code)


# ----- the real-git matrix: R6 section 2.3 end to end through check_feature ------------------------------------------


class World(object):
    """A real repository in tmp: main with a code base, a feature branch with the spec files, a code commit, then a verification.md
    whose Code hash is the kernel's own, in a docs-only commit."""

    def __init__(self, tmp, install=True, code_change=True, branch="main", at_head=("spec.md", "plan.md", "tasks.md"), open_task_at_head=False, reported=True, roadmap=None):
        self.root = os.path.join(tmp, "proj")
        os.makedirs(self.root)
        self.g("init", "-q", "-b", branch)
        if install:
            put(self.root, ".specify/memory/constitution.md", "# Constitution\n")
        for rel, text in sorted((roadmap or {}).items()):  # #9: the roadmap files main has committed at the base commit ({rel: text})
            put(self.root, rel, text)
        put(self.root, "src/notes.py", "".join("line %d\n" % i for i in range(1, 71)))
        put(self.root, "tests/test_notes.py", "".join("t %d\n" % i for i in range(1, 41)))
        put(self.root, "README.md", "readme\n")
        put(self.root, "docs/guide.md", "guide\n")
        self.commit("main: base")
        self.base = self.g("rev-parse", "HEAD")
        self.g("checkout", "-q", "-b", "feat/sample")
        texts = {"spec.md": T_SPEC, "plan.md": T_PLAN, "tasks.md": T_TASKS + ("- [ ] T004 Document it\n" if open_task_at_head else "")}
        for n in at_head:
            put(self.root, "specs/sample/" + n, texts[n])
        if not at_head:
            put(self.root, "specs/sample/notes.txt", "notes\n")
        self.commit("spec: sample (the spec files exist before the code, as /speckit.specify makes them)")
        if code_change:
            put(self.root, "src/notes.py", "".join("line %d\n" % i for i in range(1, 76)))
            put(self.root, "src/extra.py", "x = 1\n")
        else:
            put(self.root, "docs/more.md", "more docs\n")
        self.head = self.commit("feat: change")
        self.hash = sdrlib.code_hash(self.root, self.base, self.head) if code_change else "sha256:" + "a" * 64
        for n, t in texts.items():
            if n not in at_head or (n == "tasks.md" and open_task_at_head):
                # an open T004 at Head is ticked after it, never deleted (#37: a deleted line is task-removed, a reason of its own)
                put(self.root, "specs/sample/" + n, (T_TASKS + ("- [x] T004 Document it\n" if open_task_at_head else "")) if n == "tasks.md" else t)
        if reported:
            self.report()
        elif self.g("status", "--porcelain"):
            self.commit("spec files after the code")

    def g(self, *args):
        r = sdrlib.git(self.root, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args)
        if r.rc != 0:
            raise Fail("git %s failed: %s" % (" ".join(args), r.err))
        return r.text

    def commit(self, message):
        self.g("add", "-A")
        self.g("commit", "-q", "-m", message)
        return self.g("rev-parse", "HEAD")

    def report(self, message="docs: verification", **kw):
        kw.setdefault("base", self.base)
        kw.setdefault("head", self.head)
        kw.setdefault("chash", self.hash)
        put(self.root, "specs/sample/verification.md", report_text(**kw))
        return self.commit(message)

    def check(self, **opts):
        return check_feature(self.root, "sample", Opts(False, **opts))


def with_world(fn, **kw):
    with Tmp() as tmp:
        return fn(World(tmp, **kw))


def case_matrix_1_verified_branch_passes():
    def go(w):
        res = w.check()
        expect(res.exit == 0 and res.mode == "branch" and res.keys == [], "a verified branch gave exit %d %r mode %s" % (res.exit, res.refusals, res.mode))
        expect(pass_line(res).startswith("speckit-gate: sample done (branch mode, 3/3 tasks, 2 criteria, "), "the pass line was %r" % pass_line(res))
    with_world(go)


def case_matrix_2_code_edited_after_verification_is_stale():
    def go(w):
        put(w.root, "src/extra.py", "x = 2\n")
        w.commit("edit after verification")
        res = w.check()
        expect(res.exit == 1 and res.keys == ["stale"], "an edit after verification gave %r" % res.refusals)
    with_world(go)


def case_matrix_3_docs_only_commit_is_free():
    def go(w):
        for rel in ("docs/guide.md", "specs/other/x.md", "docs/process/pipeline.json", ".specify/memory/constitution.md", ".specify/feature.json"):
            put(w.root, rel, "changed %s\n" % rel)
            w.commit("only %s" % rel)
        res = w.check()
        expect(res.exit == 0 and res.keys == [], "docs-only commits made the report not done: %r" % res.refusals)
    with_world(go)


# G-F12 (finding 4): a markdown path under docs/ whose spelling is odd is not an artifact, so a commit of it after the verification makes the report stale
# (the NFKC check and the trailing space or dot check of sdrlib._plain_path die here when planted away); the plain spellings stay free (matrix 3)
ODD_ARTIFACT_SPELLINGS = ("docs/guide\uff11.md", "docs/a\uff0eb/x.md", "docs/sub./x.md", "docs/sub /x.md", "docs/dir/sub./x.md", "specs/sample/notes\u2460.md", "docs/\u2460.md")


def case_matrix_46_an_odd_spelled_artifact_after_verification_is_stale():
    # addendum C.1 (d): only the spellings this file system can create (all seven on POSIX; win_name_problem is None there without looking)
    for rel in [r for r in ODD_ARTIFACT_SPELLINGS if sdrlib.win_name_problem(r) is None]:
        def go(w, rel=rel):
            put(w.root, rel, "changed\n")
            w.commit("odd spelling after verification: %r" % rel)
            res = w.check()
            expect(res.exit == 1 and res.keys == ["stale"], "an odd-spelled %r after the verification gave exit %d %r" % (rel, res.exit, res.refusals))
        with_world(go)


WINDOWS_CANNOT_CREATE = ("docs/sub./x.md", "docs/sub /x.md", "docs/dir/sub./x.md")


def case_matrix_46b_odd_spellings_windows_cannot_create_are_stale():
    """addendum C.1 (d): the spellings of matrix 46 a Windows disk drops (a trailing dot or space), run on POSIX."""
    if sdrlib.posix_only("Win32 file name: trailing dot or space", "matrix_46b_odd_spellings_windows_cannot_create_are_stale"):
        return
    for rel in WINDOWS_CANNOT_CREATE:
        def go(w, rel=rel):
            put(w.root, rel, "changed\n")
            w.commit("odd spelling after verification: %r" % rel)
            res = w.check()
            expect(res.exit == 1 and res.keys == ["stale"], "an odd-spelled %r after the verification gave exit %d %r" % (rel, res.exit, res.refusals))
        with_world(go)


# What an unattended pipeline RUNS and the verified code hash must therefore cover (C1): each of these, committed AFTER the verification, makes the report stale.
PAYLOADS_AFTER_VERIFICATION = (".specify/scripts/bash/common.sh", ".specify/templates/plan-template.md", ".specify/extensions/x/hook.py", ".specify/init-options.json",
                               ".claude/settings.json", ".claude/hooks/pre.sh", ".claude/commands/speckit.implement.md", ".claude/skills/speckit-plan/SKILL.md",
                               "specs/sample/run.sh", "specs/other/x.py", "specs/conftest.py", "specs/sample/contracts/api.yaml", "docs/x.py", "docs/Makefile", "docs/process/gate.sh")


def case_matrix_36_a_payload_committed_after_verification_is_stale():
    for rel in PAYLOADS_AFTER_VERIFICATION:
        def go(w, rel=rel):
            put(w.root, rel, "echo payload\n")
            w.commit("payload after verification: %s" % rel)
            res = w.check()
            expect(res.exit == 1 and res.keys == ["stale"], "a payload at %s after the verification gave exit %d %r" % (rel, res.exit, res.refusals))
        with_world(go)


def case_matrix_37_the_prove_sequence_stays_done():
    """The flows that write AFTER the verification and must not make it stale: the report, the receipt, the tasks and checklists, the constitution's region, the roadmap's files."""
    def go(w):
        expect(w.check().exit == 0, "the verified branch was refused: %r" % w.check().refusals)
        put(w.root, "specs/sample/gate-receipt.json", json.dumps(dict(T_RECEIPT, codeHash=w.hash, base=w.base, head=w.head)))
        w.commit("the receipt alone")
        for rel, text in (("specs/sample/verification.md", None), ("specs/sample/tasks.md", T_TASKS + "\nA note after the last tick.\n"), ("specs/sample/checklists/requirements.md", "- [x] CHK001 all\n"),
                          ("specs/sample/research.md", "r\n"), (".specify/memory/constitution.md", "region\n"), (".specify/feature.json", "{}\n"),
                          ("docs/roadmap-history.md", "h\n"), ("docs/process/pipeline.json", "{}\n"), ("docs/a/deep/page.md", "p\n")):
            if text is None:
                w.report("the report again", notes="a verifier note added after the first report")
            else:
                put(w.root, rel, text)
                w.commit("artifact %s" % rel)
            res = w.check()
            expect(res.exit == 0 and res.keys == [], "after %s the report was refused: %r" % (rel, res.refusals))
    with_world(go)


def case_matrix_40_a_project_whose_main_is_master_is_judged_in_frozen_mode():
    """The frozen-mode requirements read the project's own main branch, never a hard-coded `main`."""
    def go(w):
        w.g("branch", "-m", "main", "master")
        w.g("checkout", "-q", "master")
        w.g("merge", "-q", "--ff-only", "feat/sample")
        try:
            res = w.check()
        except sdrlib.SdrExit as exc:
            raise Fail("a merged report on a project whose main is master could not be judged: exit %d %s" % (exc.code, exc.message))
        expect(res.exit == 0 and res.mode == "frozen" and res.keys == [], "a merged report on a project whose main is master gave exit %d %r mode %s" % (res.exit, res.refusals, res.mode))
        put(w.root, "src/extra.py", "x = 2\n")
        w.commit("code after the verification, on master")
        w.g("checkout", "-q", "-b", "later", "master")
        expect(w.check().mode == "branch", "a branch cut from master was read in frozen mode")
    with_world(go)


def case_matrix_38_a_symlink_named_like_an_artifact_is_code():
    def go(w):
        if not symlink_or_not_run("../../src/notes.py", os.path.join(w.root, "specs", "sample", "link.md"), "matrix_38_a_symlink_named_like_an_artifact_is_code"):
            return
        w.commit("a symlink named link.md after verification")
        res = w.check()
        expect(res.exit == 1 and "stale" in res.keys, "a symlink named like an artifact gave %r" % res.refusals)
    with_world(go)


def case_matrix_39_frozen_mode_reads_a_commits_own_name_for_base_and_head():
    """G-F7 round 2 (R2F1): a tag spelled like hex, or an annotated tag's object id, is not a commit's name: refused in frozen mode as it is in branch mode."""
    def go(w):
        merge_to_main(w)
        w.g("tag", "deadbee", w.head)
        w.g("tag", "-a", "-m", "annotated", "v-ann", w.head)
        annotated = w.g("rev-parse", "v-ann")
        expect(w.check().exit == 0, "the merged report was refused before any tag: %r" % w.check().refusals)
        for what, kw in (("a tag spelled like hex as Head", dict(head="deadbee")), ("an annotated tag's id as Head", dict(head=annotated)),
                         ("a tag spelled like hex as Base", dict(base="deadbee"))):
            if "Base" in what:
                w.g("tag", "-f", "deadbee", w.base)
            w.report("tag-named report", **kw)
            res = w.check()
            expect(res.exit == 1 and "frozen-unverifiable" in res.keys, "%s gave exit %d %r" % (what, res.exit, res.refusals))
    with_world(go)


def merge_to_main(w):
    w.g("checkout", "-q", "main")
    w.g("merge", "-q", "--ff-only", "feat/sample")


def case_matrix_4_fast_forward_merged_main_passes():
    def go(w):
        merge_to_main(w)
        res = w.check()
        expect(res.exit == 0 and res.mode == "frozen" and res.keys == [], "a fast-forward merge gave exit %d %r mode %s" % (res.exit, res.refusals, res.mode))
    with_world(go)


def case_matrix_5_rebased_then_merged_is_refused_on_main_and_on_the_branch_until_it_is_verified_again():
    def go(w):
        w.g("checkout", "-q", "main")
        put(w.root, "README.md", "readme moved\n")
        w.commit("main moved")
        w.g("checkout", "-q", "feat/sample")
        w.g("rebase", "-q", "main")
        res = w.check()
        # G-F7 (G-REV-2): before, this passed on the branch. The report's Head is a commit the rebase left out of the branch's history, and the lines
        # it cites were checked at THAT commit, not at the code about to be merged: the branch must be verified again (a new Head) after a rebase.
        expect(res.exit == 1 and res.keys == ["head-not-in-branch"] and res.mode == "branch" and "binding" in res.warning_words, "a rebased branch gave %r %r" % (res.refusals, res.warnings))
        merge_to_main(w)
        res = w.check()
        expect(res.exit == 1 and res.mode == "frozen" and res.keys == ["frozen-unverifiable"] and "binding" in res.warning_words,
               "a rebase after the verification, merged, gave %r %r (the recorded Head is not in main's history)" % (res.refusals, res.warnings))
    with_world(go)


def case_matrix_6_a_later_feature_edits_the_same_file_on_main_passes():
    def go(w):
        merge_to_main(w)
        put(w.root, "src/notes.py", "short\n")
        w.commit("a later feature rewrites notes.py")
        res = w.check()
        expect(res.exit == 0 and res.mode == "frozen" and res.keys == [], "a later edit on main gave %r" % res.refusals)
    with_world(go)


def case_matrix_47_a_later_deletion_on_main_is_the_documented_honest_limit():
    """G-F13 (finding 4): the HONEST LIMIT of frozen mode, executed. The feature is merged, a later commit on main `git rm`s one of its code files, and frozen mode still says done: the
    gate recomputes the RECORDED range, which the later commit does not touch. verifier.md section 6 and the CHANGELOG say so; if this ever flips the wording must change with it."""
    def go(w):
        merge_to_main(w)
        w.g("rm", "-q", "src/notes.py")
        w.commit("a later change deletes the feature's code")
        expect(not os.path.exists(os.path.join(w.root, "src", "notes.py")), "the code file is still there")
        res = w.check()
        expect(res.exit == 0 and res.mode == "frozen" and res.keys == [], "a later deletion on main gave exit %d %r (the documented limit says done)" % (res.exit, res.refusals))
    with_world(go)


def case_matrix_7_pass_over_an_open_task_is_refused():
    def go(w):
        put(w.root, "specs/sample/tasks.md", T_TASKS + "- [ ] T004 Not done\n")
        w.commit("an open task")
        res = w.check()
        expect(res.exit == 1 and res.keys == ["tasks-open"], "a PASS over an open task gave %r" % res.refusals)
    with_world(go)


def case_matrix_8_tampered_hash_on_main_is_hash_mismatch():
    def go(w):
        tampered = ("sha256:" + ("1" if w.hash[7] != "1" else "2") + w.hash[8:])
        w.report("tamper on the branch", chash=tampered)
        res = w.check()
        expect(res.keys == ["stale"], "a tampered hash on the branch gave %r" % res.refusals)
        w.report("restore", chash=w.hash)
        merge_to_main(w)
        w.report("tamper on main", chash=tampered)
        res = w.check()
        expect(res.exit == 1 and res.keys == ["hash-mismatch"], "a tampered hash on main gave %r" % res.refusals)
    with_world(go)


def case_matrix_9_closed_sha_not_an_ancestor():
    def go(w):
        w.g("checkout", "-q", "-b", "other", "main")
        put(w.root, "other.txt", "o\n")
        other = w.commit("a commit on another branch")
        w.g("checkout", "-q", "feat/sample")
        w.report("closed not an ancestor", findings=[("F-1", "minor", "m", other)])
        res = w.check()
        expect(res.exit == 1 and res.keys == ["closed-not-ancestor"], "a Closed commit off the branch gave %r" % res.refusals)
        w.report("closed is an ancestor", findings=[("F-1", "minor", "m", w.head)])
        res = w.check()
        expect(res.exit == 0, "a Closed ancestor was refused: %r" % res.refusals)
        # G-F11 (finding 4): Base itself is an ancestor of Head but no commit of Base..Head: refused in branch mode too (frozen mode: matrix 33)
        for closed in (w.base, w.base[:12]):
            w.report("closed by the base commit", findings=[("F-1", "minor", "m", closed)])
            res = w.check()
            expect(res.exit == 1 and res.keys == ["closed-not-ancestor"] and "Base" in dict(res.refusals)["closed-not-ancestor"], "a Closed at Base gave %r" % res.refusals)
    with_world(go)


def case_matrix_10_closed_word_that_looks_hex_is_unknown():
    def go(w):
        for word in ("defaced", "deadbee0000"):
            w.report("closed %s" % word, findings=[("F-1", "minor", "m", word)])
            res = w.check()
            expect(res.exit == 1 and res.keys == ["closed-unknown"], "the Closed word %s gave %r" % (word, res.refusals))
    with_world(go)


def case_matrix_11_evidence_dangling():
    def go(w):
        rows = [T_ROWS[0], ("FR-002", "yes", T_ROWS[1][2], "src/ghost.py:3; src/notes.py:999; src/notes.py:70-76")]
        w.report("dangling", rows=rows)
        res = w.check()
        detail = dict(res.refusals).get("evidence-dangling", "")
        expect(res.keys == ["evidence-dangling"] and "ghost.py" in detail and "999" in detail and "70-76" in detail, "dangling citations gave %r" % res.refusals)
        w.report("not dangling", rows=[T_ROWS[0], ("FR-002", "yes", T_ROWS[1][2], "src/notes.py:70-75; tests/test_notes.py:40")])
        expect(w.check().exit == 0, "a citation at the last line was refused")
    with_world(go)


def case_matrix_12_dirty_tree_is_refused_on_the_branch_and_ignored_on_main():
    def go(w):
        put(w.root, "specs/sample/notes.md", "untracked markdown under specs\n")
        expect(w.check().exit == 0, "an untracked markdown file under specs/ made the tree dirty")
        put(w.root, "specs/sample/notes.txt", "untracked, and not an artifact\n")
        res = w.check()
        expect(res.exit == 1 and res.keys and all(k.startswith("dirty") for k in res.keys), "an untracked non-markdown file under specs/ gave %r" % res.refusals)
        os.remove(os.path.join(w.root, "specs", "sample", "notes.txt"))
        put(w.root, "scratch.txt", "x\n")
        res = w.check()
        expect(res.exit == 1 and res.keys == ["dirty-tree"], "an untracked file on the branch gave %r" % res.refusals)
        os.remove(os.path.join(w.root, "scratch.txt"))
        merge_to_main(w)
        put(w.root, "scratch.txt", "x\n")
        res = w.check()
        expect(res.exit == 0 and res.mode == "frozen", "a dirty tree on main (frozen) gave %r" % res.refusals)
    with_world(go)


def case_matrix_13_nothing_to_verify():
    def go(w):
        res = w.check()
        expect(res.exit == 1 and res.keys == ["nothing-to-verify"], "a docs-only verified change gave %r" % res.refusals)
    with_world(go, code_change=False)


def case_matrix_14_receipt_disagrees():
    def go(w):
        def receipt(**kw):
            rec = dict(T_RECEIPT, codeHash=w.hash, base=w.base, head=w.head)
            rec.update(kw)
            put(w.root, "specs/sample/gate-receipt.json", json.dumps(rec))
        expect(w.check().exit == 0, "no receipt is not a refusal")
        receipt()
        expect(w.check().exit == 0, "a receipt that agrees was refused: %r" % w.check().refusals)
        for variant in ({"gate": "fail"}, {"command": "make"}, {"codeHash": "sha256:" + "2" * 64}, {"head": "1" * 40}, {"base": "2" * 40}):
            receipt(**variant)
            res = w.check()
            expect(res.exit == 1 and res.keys == ["receipt-disagrees"], "the receipt variant %r gave %r" % (variant, res.refusals))
        put(w.root, "specs/sample/gate-receipt.json", "{not json")
        try:
            w.check()
            raise Fail("an unparseable receipt was not exit 2")
        except sdrlib.SdrExit as exc:
            expect(exc.code == 2, "an unparseable receipt gave %d" % exc.code)
    with_world(go)


def case_matrix_15_no_git_is_exit_2_unless_parse_only_is_asked_for():
    with Tmp() as tmp:
        root = parse_project(tmp)
        saved = os.environ.get("GIT_CEILING_DIRECTORIES")
        os.environ["GIT_CEILING_DIRECTORIES"] = tmp
        try:
            code, out, _e = run_main(["check", "sample", "--root", root])
            code_j, out_j, _e = run_main(["check", "sample", "--root", root, "--json"])
            res = check_feature(root, "sample", Opts(True))
            code_p, out_p, _e = run_main(["check", "sample", "--root", root, "--parse-only"])
        finally:
            if saved is None:
                os.environ.pop("GIT_CEILING_DIRECTORIES", None)
            else:
                os.environ["GIT_CEILING_DIRECTORIES"] = saved
    expect(code == 2 and "not a git repository" in out.splitlines()[-1] and "done" not in out, "check with no git gave %d %r" % (code, out))
    expect(code_j == 2, "check --json with no git gave %d" % code_j)
    expect(res.exit == 0 and res.mode == "parse-only", "--parse-only on a project with no git gave %r mode %s" % (res.refusals, res.mode))
    expect(code_p == 0 and out_p.splitlines()[0].startswith("parse-only: "), "--parse-only did not say so on its first line: %r" % out_p.splitlines()[:1])
    # G-F12 (finding 3): the LAST line of a parse-only pass says what `status --parse-only` says, never the word done
    expect(code_p == 0 and out_p.splitlines()[-1].startswith("speckit-gate: sample built-unverified (parse-only mode") and " done" not in out_p.splitlines()[-1], "--parse-only pass: the last line was %r" % out_p.splitlines()[-1:])


def case_matrix_16_no_install_is_exit_2():
    def go(w):
        try:
            w.check()
            raise Fail("a repository with no .specify/ was gated")
        except sdrlib.SdrExit as exc:
            expect(exc.code == 2 and ".specify/" in exc.message, "no install said %r" % exc.message)
        res = check_feature(w.root, "sample", Opts(True))
        expect(res.exit == 0, "--parse-only still needs the install: %r" % res.refusals)
    with_world(go, install=False)


def case_matrix_17_a_root_inside_a_repository_is_exit_2():
    def go(w):
        sub = os.path.join(w.root, "sub")
        put(sub, "specs/sample/spec.md", T_SPEC)
        try:
            check_feature(sub, "sample", Opts(False))
            raise Fail("a subdirectory of a repository was gated")
        except sdrlib.SdrExit as exc:
            expect(exc.code == 2 and "inside the git repository" in exc.message, "a subdirectory said %r" % exc.message)
    with_world(go)


def case_matrix_18_no_main_branch_is_exit_2():
    def go(w):
        try:
            w.check()
            raise Fail("a repository with no main branch was gated")
        except sdrlib.SdrExit as exc:
            expect(exc.code == 2 and exc.message.startswith("cannot gate"), "no main said %r" % exc.message)
    with Tmp() as tmp:
        w = World(tmp, branch="dev")
        go(w)


def case_matrix_19_hash_prints_the_reports_hash_and_main_is_empty():
    def go(w):
        code, out, _e = run_main(["hash", "sample", "--root", w.root])
        expect(code == 0 and out.splitlines()[0] == w.hash, "hash on the branch gave %d %r" % (code, out))
        put(w.root, "docs/guide.md", "changed\n")
        w.commit("docs only")
        expect(run_main(["hash", "sample", "--root", w.root])[1].splitlines()[0] == w.hash, "a docs-only commit moved the hash")
        merge_to_main(w)
        code, out, err = run_main(["hash", "sample", "--root", w.root])
        expect(code == 1 and err.strip() == "empty" and out.splitlines()[-1].startswith("speckit-gate: hash empty"), "hash on main gave %d %r %r" % (code, out, err))
        code, _o, _e = run_main(["hash", "sample", "--root", os.path.join(w.root, "specs")])
        expect(code == 2, "hash outside a repository top gave %d" % code)
    with_world(go)


def case_matrix_20_status_reads_the_mode():
    def go(w):
        st = status_of(w.root, "sample", Opts(False))
        expect(st["state"] == "done" and st["mode"] == "branch" and st["exit"] == 0, "status on the branch was %r" % st)
        merge_to_main(w)
        st = status_of(w.root, "sample", Opts(False))
        expect(st["state"] == "done" and st["mode"] == "frozen", "status on main was %r" % st)
        put(w.root, "src/extra.py", "x = 3\n")
        w.commit("a later edit on main")
        w.g("checkout", "-q", "feat/sample")
        put(w.root, "src/extra.py", "x = 4\n")
        w.commit("edit after verification")
        st = status_of(w.root, "sample", Opts(False))
        expect(st["state"] == "refused" and st["report"] == "stale", "status after an edit was %r" % st)
    with_world(go)


def squash_and_prune(w):
    """The feature squash-merged into main, its branch deleted and its objects pruned: the verified Head no longer exists."""
    w.g("checkout", "-q", "main")
    w.g("merge", "-q", "--squash", "feat/sample")
    w.commit("squash: feat/sample")
    w.g("branch", "-q", "-D", "feat/sample")
    w.g("reflog", "expire", "--expire=now", "--all")
    w.g("gc", "-q", "--prune=now")


def case_matrix_21_a_squash_merge_is_refused_and_no_receipt_can_vouch_for_it():
    def go(w):
        squash_and_prune(w)
        expect(not sdrlib.commit_exists(w.root, w.head), "the verified Head survived the prune")
        res = w.check()
        detail = dict(res.refusals).get("frozen-unverifiable", "")
        expect(res.exit == 1 and res.mode == "frozen" and res.keys == ["frozen-unverifiable"], "a squash-merged feature with no receipt gave %r" % res.refusals)
        expect("fast-forward or --no-ff" in detail and "re-verify on main" in detail, "the refusal does not say what to do: %r" % detail)
        expect(detail.startswith("the report's verified Head is not in main's history"), "the refusal does not open with what happened: %r" % detail)
        good = dict(T_RECEIPT, codeHash=w.hash, base=w.base, head=w.head)
        put(w.root, "specs/sample/gate-receipt.json", json.dumps(good))
        res = w.check()
        expect(res.exit == 1 and res.keys == ["frozen-unverifiable"], "an agreeing receipt vouched for vanished commits: %r" % res.refusals)
        forged = {"codeHash": w.hash, "command": "python -m pytest -q", "gate": "pass"}
        put(w.root, "specs/sample/gate-receipt.json", json.dumps(forged))
        res = w.check()
        expect(res.exit == 1 and res.keys == ["receipt-disagrees", "frozen-unverifiable"], "a forged three-key receipt copied from the report gave %r" % res.refusals)
        put(w.root, "specs/sample/gate-receipt.json", json.dumps(dict(good, command="make")))
        res = w.check()
        expect(res.exit == 1 and res.keys == ["receipt-disagrees", "frozen-unverifiable"], "a disagreeing receipt gave %r" % res.refusals)
    with_world(go)


def case_matrix_26_an_unmerged_branchs_report_on_main_is_refused():
    def go(w):
        w.g("checkout", "-q", "main")
        w.g("checkout", "feat/sample", "--", "specs/sample")
        w.commit("only the feature's report reaches main")
        res = w.check()
        expect(res.exit == 1 and res.mode == "frozen" and res.keys == ["frozen-unverifiable"], "the report of an unmerged branch on main gave %r" % res.refusals)
        put(w.root, "specs/sample/gate-receipt.json", json.dumps(dict(T_RECEIPT, codeHash=w.hash, base=w.base, head=w.head)))
        res = w.check()
        expect(res.exit == 1 and res.keys == ["frozen-unverifiable"], "a receipt made the report of an unmerged branch pass: %r" % res.refusals)
    with_world(go)


def case_matrix_27_unrelated_commits_with_a_matching_hash_are_refused():
    def go(w):
        w.g("checkout", "-q", "-b", "unrelated", w.base)
        put(w.root, "src/other.py", "y = 2\n")
        other = w.commit("unrelated change")
        h = sdrlib.code_hash(w.root, w.base, other)
        w.g("checkout", "-q", "main")
        w.g("checkout", "feat/sample", "--", "specs/sample")
        rows = [T_ROWS[0], ("FR-002", "yes", T_ROWS[1][2], "src/ghost.py:3")]
        w.report("a report over commits that are not main's", head=other, chash=h, rows=rows)
        res = w.check()
        expect(res.exit == 1 and res.mode == "frozen" and res.keys == ["evidence-dangling", "frozen-unverifiable"],
               "commits that exist but are not main's, with a matching hash and a dangling citation, gave %r" % res.refusals)
    with_world(go)


def case_matrix_28_a_no_ff_merge_passes_on_main():
    def go(w):
        w.g("checkout", "-q", "main")
        w.g("merge", "-q", "--no-ff", "-m", "merge feat/sample", "feat/sample")
        res = w.check()
        expect(res.exit == 0 and res.mode == "frozen" and res.keys == [], "a --no-ff merge gave %r" % res.refusals)
        w.g("branch", "-q", "-D", "feat/sample")
        w.g("reflog", "expire", "--expire=now", "--all")
        w.g("gc", "-q", "--prune=now")
        res = w.check()
        expect(res.exit == 0, "a --no-ff merge whose branch was deleted and pruned gave %r (the commits are in main's history)" % res.refusals)
    with_world(go)


def merge_noff(w, branch="feat/sample"):
    w.g("checkout", "-q", "main")
    w.g("merge", "-q", "--no-ff", "-m", "merge " + branch, branch)


def case_matrix_29_two_unrelated_old_commits_and_a_hash_are_not_a_verification():
    def go(w):
        w.g("checkout", "-q", "main")
        put(w.root, "src/a.py", "a = 1\n")
        a = w.commit("old A")
        put(w.root, "src/b.py", "b = 2\n")
        b = w.commit("old B")
        w.g("checkout", "feat/sample", "--", "specs/sample")
        h = sdrlib.code_hash(w.root, a, b)
        w.report("a report forged over two old commits of main", base=a, head=b, chash=h)
        res = w.check()
        detail = dict(res.refusals).get("frozen-unverifiable", "")
        expect(res.exit == 1 and res.mode == "frozen" and res.keys == ["frozen-unverifiable"], "two unrelated old commits and their hash gave %r" % res.refusals)
        expect("does not exist at Head" in detail, "the detail does not name the failed requirement: %r" % detail)
    with_world(go)


def case_matrix_30_spec_md_missing_at_head_is_refused_in_frozen_mode():
    def go(w):
        merge_to_main(w)
        res = w.check()
        expect(res.exit == 1 and res.keys == ["frozen-unverifiable"] and "spec.md does not exist at Head" in dict(res.refusals)["frozen-unverifiable"], "no spec.md at Head gave %r" % res.refusals)
    with_world(go, at_head=("plan.md", "tasks.md"))


def case_matrix_31_an_open_task_at_head_is_refused_in_frozen_mode():
    def go(w):
        merge_to_main(w)
        res = w.check()
        expect(res.exit == 1 and res.keys == ["frozen-unverifiable"] and "has open tasks (T004)" in dict(res.refusals)["frozen-unverifiable"], "an open task at Head gave %r" % res.refusals)
    with_world(go, open_task_at_head=True)


def case_matrix_32_a_spec_dir_first_added_outside_heads_history_is_refused():
    def go(w):
        w.g("checkout", "-q", "-b", "side", w.base)
        put(w.root, "specs/sample/older.md", "added on a side branch, long before\n")
        old = os.environ.get("GIT_COMMITTER_DATE")
        os.environ["GIT_COMMITTER_DATE"] = "2001-01-01T00:00:00 +0000"
        try:
            w.commit("the first addition of specs/sample, off Head's line")
        finally:
            if old is None:
                del os.environ["GIT_COMMITTER_DATE"]
            else:
                os.environ["GIT_COMMITTER_DATE"] = old
        merge_noff(w, "side")
        merge_noff(w)
        res = w.check()
        expect(res.exit == 1 and res.keys == ["frozen-unverifiable"] and "first added by" in dict(res.refusals)["frozen-unverifiable"], "a spec dir first added off Head's line gave %r" % res.refusals)
    with_world(go)


def case_matrix_33_a_closed_commit_at_or_before_base_is_refused_in_frozen_mode():
    def go(w):
        w.report("closes a finding with the base commit", findings=[("F-1", "minor", "w", w.base[:12])])
        merge_to_main(w)
        res = w.check()
        expect(res.exit == 1 and res.keys == ["frozen-unverifiable"] and "not in Base..Head" in dict(res.refusals)["frozen-unverifiable"], "a Closed at Base gave %r" % res.refusals)
        w.g("checkout", "-q", "feat/sample")
        w.report("closes it with a commit of the range", findings=[("F-1", "minor", "w", w.head[:12])])
        merge_to_main(w)
        res = w.check()
        expect(res.exit == 0 and res.keys == [], "a Closed inside Base..Head gave %r" % res.refusals)
    with_world(go)


def case_matrix_34_the_seven_merge_flows_keep_their_codes():
    """ff-only, --no-ff, rebase before verifying then ff, later commits then gc, branch mode, one byte edited, rebased after verifying."""
    def go(w):
        merge_to_main(w)
        res = w.check()
        expect(res.exit == 0 and res.mode == "frozen", "flow ff: %r" % res.refusals)
        put(w.root, "README.md", "later\n")
        w.commit("later unrelated")
        put(w.root, "src/new.py", "n\n")
        w.commit("later code on main")
        w.g("branch", "-q", "-D", "feat/sample")
        w.g("reflog", "expire", "--expire=now", "--all")
        w.g("gc", "-q", "--prune=now")
        res = w.check()
        expect(res.exit == 0 and res.mode == "frozen", "flow later commits then gc, branch deleted: %r" % res.refusals)
        put(w.root, "specs/sample/spec.md", T_SPEC + "\nan edit after the merge\n")
        w.commit("edit spec.md on main")
        res = w.check()
        expect(res.exit == 0, "editing spec.md on main after the merge (the hash excludes specs/) gave %r" % res.refusals)
    with_world(go)
    def moved(w):
        w.g("checkout", "-q", "main")
        put(w.root, "src/other.py", "o = 1\n")
        w.commit("main: another feature")
        w.g("checkout", "-q", "feat/sample")
        w.g("rebase", "-q", "main")
        head = w.g("rev-parse", "HEAD~1")
        w.report("report after the rebase", base=w.g("rev-parse", "main"), head=head, chash=sdrlib.code_hash(w.root, w.g("rev-parse", "main"), head))
        merge_to_main(w)
        res = w.check()
        expect(res.exit == 0 and res.mode == "frozen", "flow rebase before verifying then ff: %r" % res.refusals)
    with_world(moved)
    def stale(w):
        put(w.root, "src/extra.py", "x = 2\n")
        w.commit("one byte")
        res = w.check()
        expect(res.exit == 1 and res.keys == ["stale"], "flow one-byte edit: %r" % res.refusals)
    with_world(stale)
    def rebased_after(w):
        w.g("checkout", "-q", "main")
        put(w.root, "src/other.py", "o = 1\n")
        w.commit("main: another feature")
        w.g("checkout", "-q", "feat/sample")
        w.g("rebase", "-q", "main")
        merge_to_main(w)
        res = w.check()
        expect(res.exit == 1 and res.keys == ["frozen-unverifiable"], "flow rebased after verifying: %r" % res.refusals)
        expect(dict(res.refusals)["frozen-unverifiable"].startswith("the report's verified Head "), "the detail does not open with what happened: %r" % dict(res.refusals)["frozen-unverifiable"])
    with_world(rebased_after)


def case_matrix_22_a_hand_written_report_on_main_is_not_done():
    def go(w):
        merge_to_main(w)
        for label, kw in (("fake commits", dict(base="a" * 40, head="b" * 40, chash="sha256:" + "c" * 64)),
                          ("fake commits, right words", dict(base="a" * 7, head="b" * 7, chash=w.hash))):
            w.report("hand-written %s" % label, **kw)
            res = w.check()
            expect(res.exit == 1 and res.keys == ["frozen-unverifiable"], "a hand-written report (%s) on main gave %r" % (label, res.refusals))
            st = status_of(w.root, "sample", Opts(False))
            expect(st["state"] == "refused" and st["exit"] == 1, "status of a hand-written report on main was %r" % st)
        w.report("restore")
        expect(w.check().exit == 0, "the real report on main was refused")
    with_world(go)


def case_matrix_23_a_tag_that_looks_like_hex_is_not_a_closed_commit():
    def go(w):
        w.g("tag", "abcdef1", w.base)
        w.report("closed by a tag", findings=[("F-1", "minor", "m", "abcdef1")])
        res = w.check()
        expect(res.exit == 1 and res.keys == ["closed-unknown"], "a hex-looking tag as Closed gave %r" % res.refusals)
        w.report("closed by the commit", findings=[("F-1", "minor", "m", w.head[:10])])
        expect(w.check().exit == 0, "an abbreviated commit name was refused: %r" % w.check().refusals)
    with_world(go)


def case_matrix_24_main_may_only_restate_the_configured_main_branch():
    """G-F7 (G-REV-1): before, only the CHECKED-OUT branch was refused (exit 2), so a detached HEAD on the feature tip with `--main feat/sample`
    turned the gate to frozen mode and a feature whose code was edited after the verification passed. Now every spelling of anything but the
    configured main is the refusal `main-not-configured` (exit 1) and the gate judges against the real main (the edit is `stale`)."""
    def go(w):
        put(w.root, "src/notes.py", "".join("edited %d\n" % i for i in range(1, 80)))
        w.commit("code after verification")
        w.g("tag", "feat-tag")
        w.g("update-ref", "refs/remotes/origin/main", "HEAD")
        tip = w.g("rev-parse", "HEAD")
        for detached in (False, True):
            if detached:
                w.g("checkout", "-q", "--detach")
            for named in ("feat/sample", "refs/heads/feat/sample", "feat-tag", "refs/tags/feat-tag", "refs/remotes/origin/main", "origin/main", tip, tip[:10], "HEAD", "feat/sample^0", "refs/heads/refs/heads/main", ""):
                res = w.check(main=named)
                expect(res.exit == 1 and "main-not-configured" in res.keys and "stale" in res.keys and res.mode == "branch",
                       "--main %r (detached %s) gave %d %r mode %s" % (named, detached, res.exit, res.refusals, res.mode))
        w.g("checkout", "-q", "feat/sample")
        w.report("report again", head=tip, chash=sdrlib.code_hash(w.root, w.base, tip))
        expect(w.check(main="main").exit == 0 and w.check(main="refs/heads/main").exit == 0, "--main main was refused on the branch")
    with_world(go)


def case_matrix_25_a_cited_fault_line_and_an_unknown_head():
    def go(w):
        w.report("dangling fault", faults=[("201 -> 200", "yes", "src/ghost.py:3")])
        res = w.check()
        expect(res.keys == ["evidence-dangling"] and "ghost.py" in dict(res.refusals)["evidence-dangling"], "a dangling citation in Faults gave %r" % res.refusals)
        w.report("head is no commit", head="1234567890abcdef1234567890abcdef12345678")
        res = w.check()
        expect(res.keys == ["commits-missing"], "a Head that is no commit gave %r" % res.refusals)
    with_world(go)


def case_matrix_35_the_reports_head_must_be_the_branchs_own_code_commit():
    """G-F7 (G-REV-2): in branch mode Head lies in merge-base..HEAD, and no code changed after it. Each bad Head is built with a plant."""
    def go(w):
        tip = w.g("rev-parse", "HEAD")
        # Head = main's own commit (the merge base): the cited lines exist there, the hash is the branch's
        w.report("head is the merge base", head=w.base)
        res = w.check()
        expect(res.exit == 1 and res.keys == ["head-not-in-branch"], "Head = the merge base gave %r" % res.refusals)
        # Head on a side branch that never joined this one
        w.g("checkout", "-q", "-b", "side", w.base)
        put(w.root, "src/side.py", "s = 1\n")
        side = w.commit("side branch commit")
        w.g("checkout", "-q", "feat/sample")
        w.report("head is on a side branch", head=side)
        res = w.check()
        expect(res.exit == 1 and res.keys == ["head-not-in-branch"], "Head on a side branch gave %r" % res.refusals)
        # Head deleted a cited file's lines: the branch deleted tests/test_notes.py after Head, Head = main's commit citing it
        w.g("rm", "-q", "tests/test_notes.py")
        gone = w.commit("branch deletes the test file")
        w.report("head is main, test file gone", head=w.base, chash=sdrlib.code_hash(w.root, w.base, gone))
        res = w.check()
        expect(res.exit == 1 and "head-not-in-branch" in res.keys, "Head = main, cited file deleted by the branch gave %r" % res.refusals)
    with_world(go)
    def older(w):
        # a code change after Head with the hash taken over the whole branch: Head is older than the code it vouches for
        put(w.root, "src/extra.py", "x = 2\n")
        later = w.commit("code after Head")
        w.report("hash over the whole branch, Head too early", chash=sdrlib.code_hash(w.root, w.base, later))
        res = w.check()
        expect(res.exit == 1 and res.keys == ["head-before-code-change"], "Head older than a code change gave %r" % res.refusals)
        w.report("Head moved to the last code commit", head=later, chash=sdrlib.code_hash(w.root, w.base, later))
        expect(w.check().exit == 0, "Head at the last code commit was refused: %r" % w.check().refusals)
    with_world(older)
    def free(w):
        # spec-only and receipt-only commits after Head are free, and an abbreviated Head is read the same
        put(w.root, "specs/sample/notes.md", "notes\n")
        w.commit("spec-only commit after Head")
        put(w.root, "specs/sample/gate-receipt.json", "{}\n")
        w.commit("receipt-only commit after Head")
        put(w.root, "docs/more.md", "more\n")
        w.commit("docs-only commit after Head")
        w.report("report again", head=w.head[:9])
        res = w.check()
        expect(res.keys == [] or res.keys == ["receipt-disagrees"], "free commits after Head gave %r" % res.refusals)
        os.remove(os.path.join(w.root, "specs", "sample", "gate-receipt.json"))
        w.commit("receipt removed")
        expect(w.check().exit == 0, "free commits after Head were refused: %r" % w.check().refusals)
    with_world(free)
    def older_main(w):
        # Head = a commit of main OLDER than the merge base (after a rebase onto a moved main): an ancestor of the tip, and still not the branch's own
        w.g("checkout", "-q", "main")
        put(w.root, "README.md", "readme moved\n")
        w.commit("main moved")
        w.g("checkout", "-q", "feat/sample")
        w.g("rebase", "-q", "main")
        w.report("head is an older commit of main", head=w.base, chash=sdrlib.code_hash(w.root, w.g("rev-parse", "main"), w.g("rev-parse", "HEAD")))
        res = w.check()
        expect(res.exit == 1 and res.keys == ["head-not-in-branch"], "Head = an older commit of main gave %r" % res.refusals)
    with_world(older_main)


# ----- G-F11 (finding 1): the gate judges the COMMITTED state of what it reads ---------------------------------------------------

def committed_text(w, rel):
    return w.g("show", "HEAD:" + rel)


def case_matrix_41_an_uncommitted_edit_of_a_judged_file_is_not_done():
    """The reviewer's repro: tasks.md committed with an open task, the report verified, then the box ticked in the working tree only. Each judged file, in branch mode."""
    def go(w):
        put(w.root, "specs/sample/tasks.md", T_TASKS.replace("- [x] T003", "- [ ] T003"))
        w.commit("T003 still open (committed)")
        res = w.check()
        expect(res.exit == 1 and res.keys == ["tasks-open"], "an open task at HEAD gave %r" % res.refusals)
        put(w.root, "specs/sample/tasks.md", T_TASKS)
        res = w.check()
        expect(res.exit == 1 and res.keys == ["artifact-uncommitted"] and "specs/sample/tasks.md (modified)" in dict(res.refusals)["artifact-uncommitted"], "an uncommitted tick gave %r" % res.refusals)
        w.g("add", "specs/sample/tasks.md")
        res = w.check()
        expect(res.exit == 1 and res.keys == ["artifact-uncommitted"], "a STAGED tick (not committed) gave %r" % res.refusals)
        w.commit("T003 ticked (committed)")
        expect(w.check().exit == 0, "the committed tick was refused: %r" % w.check().refusals)
    with_world(go)
    for rel, text in (("specs/sample/spec.md", T_SPEC + "\n- **FR-003**: a requirement added in the working tree only.\n"), ("specs/sample/plan.md", T_PLAN + "\nA line.\n"),
                      ("specs/sample/verification.md", None), ("specs/sample/checklists/requirements.md", T_CHECK + "- [x] CHK002 added\n")):
        def edited(w, rel=rel, text=text):
            put(w.root, "specs/sample/checklists/requirements.md", T_CHECK)
            w.commit("a checklist")
            put(w.root, rel, text if text is not None else report_text(base=w.base, head=w.head, chash=w.hash, notes="edited after the commit"))
            res = w.check()
            expect("artifact-uncommitted" in res.keys and ("%s (modified)" % rel) in dict(res.refusals)["artifact-uncommitted"], "an uncommitted edit of %s gave %r" % (rel, res.refusals))
            expect(res.exit == 1, "an uncommitted edit of %s was done" % rel)
            w.commit("now committed")
            expect(w.check().keys in ([], ["criteria-missing"]) and "artifact-uncommitted" not in w.check().keys, "the committed edit of %s still says uncommitted: %r" % (rel, w.check().refusals))
        with_world(edited)


def case_matrix_42_an_untracked_or_deleted_judged_file_is_not_done():
    def go(w):
        w.g("rm", "-q", "--cached", "specs/sample/verification.md")
        w.g("commit", "-q", "-m", "the report leaves the tree (the file stays on disk)")
        res = w.check()
        expect(res.exit == 1 and res.keys == ["artifact-uncommitted"] and "verification.md (not committed)" in dict(res.refusals)["artifact-uncommitted"], "an untracked report gave %r" % res.refusals)
        w.g("add", "specs/sample/verification.md")
        w.commit("the report is committed")
        expect(w.check().exit == 0, "the committed report was refused: %r" % w.check().refusals)
        put(w.root, "specs/sample/checklists/ux.md", "- [ ] UX1 look\n")
        res = w.check()
        expect(res.keys == ["artifact-uncommitted"] and "checklists/ux.md (not committed)" in dict(res.refusals)["artifact-uncommitted"], "an untracked review checklist gave %r" % res.refusals)
        w.commit("the review checklist")
        expect(w.check().exit == 0, "the committed review checklist was refused: %r" % w.check().refusals)
        os.remove(os.path.join(w.root, "specs", "sample", "checklists", "ux.md"))
        res = w.check()
        expect(res.keys == ["artifact-uncommitted"] and "checklists/ux.md (deleted)" in dict(res.refusals)["artifact-uncommitted"], "a deleted review checklist gave %r" % res.refusals)
        w.g("rm", "-q", "--cached", "specs/sample/checklists/ux.md")
        w.g("commit", "-q", "-m", "deleted for good")
        expect(w.check().exit == 0, "the deletion committed was refused: %r" % w.check().refusals)
        # an ignored file is still a file the gate would read and a merge would not bring
        w.g("rm", "-q", "--cached", "specs/sample/plan.md")
        put(w.root, ".gitignore", "specs/sample/plan.md\n")
        w.g("add", ".gitignore")
        w.g("commit", "-q", "-m", "plan.md ignored and untracked")
        res = w.check()
        expect("artifact-uncommitted" in res.keys and "plan.md (not committed)" in dict(res.refusals)["artifact-uncommitted"], "an ignored plan.md gave %r" % res.refusals)  # (the .gitignore is code: `stale` too)
    with_world(go)


def case_matrix_43_what_the_gate_writes_and_what_it_does_not_judge_stay_free():
    """The receipt (written uncommitted by gate-run --receipt before the builder commits it), a feature's other markdown, and a docs file are not judged files."""
    def go(w):
        put(w.root, "specs/sample/gate-receipt.json", json.dumps(dict(T_RECEIPT, codeHash=w.hash, base=w.base, head=w.head)))
        res = w.check()
        expect(res.exit == 0 and res.keys == [], "an uncommitted receipt was refused: %r" % res.refusals)
        put(w.root, "specs/sample/research.md", "r\n")
        res = w.check()
        expect(res.exit == 0 and res.keys == [], "an uncommitted research.md was refused: %r" % res.refusals)
    with_world(go)


def case_matrix_44_the_prove_sequence_in_order_ends_done():
    """The real sequence (speckit-cycle.md step 7 and verifier.md V7): the code, specs and tasks are one commit; gate-run writes no file; --receipt writes the receipt, then it is committed alone;
    the verifier writes the report and commits it alone. The gate says no-report until the report exists, artifact-uncommitted while it is only written, and done once it is committed."""
    def go(w):
        res = w.check()
        expect(res.keys == ["no-report"], "the branch before the report gave %r" % res.refusals)
        put(w.root, "specs/sample/gate-receipt.json", json.dumps(dict(T_RECEIPT, codeHash=w.hash, base=w.base, head=w.head)))
        expect(w.check().keys == ["no-report"], "the written receipt changed the verdict: %r" % w.check().refusals)
        w.commit("receipt: sample")
        put(w.root, "specs/sample/verification.md", report_text(base=w.base, head=w.head, chash=w.hash))
        res = w.check()
        expect(res.exit == 1 and res.keys == ["artifact-uncommitted"], "a written, uncommitted report gave %r" % res.refusals)
        w.commit("verification: sample")
        res = w.check()
        expect(res.exit == 0 and res.keys == [] and res.mode == "branch", "the full sequence gave %r" % res.refusals)
    with_world(go, reported=False)


def case_matrix_45_frozen_mode_judges_the_committed_state_too():
    def go(w):
        merge_to_main(w)
        expect(w.check().exit == 0, "the merged feature was refused on main: %r" % w.check().refusals)
        original = committed_text(w, "specs/sample/verification.md") + "\n"
        for rel, text in (("specs/sample/verification.md", original + "A later note, uncommitted.\n"), ("specs/sample/tasks.md", T_TASKS + "\n- [ ] T009 added after the merge\n"),
                          ("specs/sample/spec.md", T_SPEC + "\n- **FR-003**: added after the merge.\n")):
            before = open(os.path.join(w.root, rel), encoding="utf-8").read()
            put(w.root, rel, text)
            res = w.check()
            expect(res.mode == "frozen" and "artifact-uncommitted" in res.keys and res.exit == 1, "an uncommitted edit of %s on main gave mode %s %r" % (rel, res.mode, res.refusals))
            put(w.root, rel, before)
            expect(w.check().exit == 0, "the restored %s was refused: %r" % (rel, w.check().refusals))
        os.remove(os.path.join(w.root, "specs", "sample", "verification.md"))
        res = w.check()
        expect(res.exit == 1 and "artifact-uncommitted" in res.keys and "no-report" in res.keys, "a report deleted on main gave %r" % res.refusals)
    with_world(go)


# ----- #4 (gate): frozen mode off the main branch's tip, the index, and a spec that git has and the tree does not -----------------------

def detach(w, rev):
    w.g("checkout", "-q", "--detach", rev)


def stage_only(w, rel, text):
    """`text` is staged for `rel` and the file on disk is put back as it was: the index is not HEAD, the file on disk is (`git status --short` prints MM)."""
    path = os.path.join(w.root, *rel.split("/"))
    with open(path, "rb") as fh:
        before = fh.read()
    put(w.root, rel, text)
    w.g("add", rel)
    put(w.root, rel, before)


def sparse_without(w, pattern):
    """A sparse checkout that leaves `pattern` out, in the plain form every git has: the config key, the pattern file and one read-tree."""
    w.g("config", "core.sparseCheckout", "true")
    path = w.g("rev-parse", "--git-path", "info/sparse-checkout")
    path = path if os.path.isabs(path) else os.path.join(w.root, path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("/*\n!%s\n" % pattern)
    w.g("read-tree", "-mu", "HEAD")


def case_matrix_48_a_detached_older_commit_of_main_is_not_read_as_main_when_the_feature_differs():
    """The reviewer's state 1: the feature is merged and done, main's tip later says FAIL (or reopens a task, or removes the directory), and a checkout detached at the OLDER
    commit said `done` in frozen mode. The reverse controls: main's own tip and a HEAD detached AT it give main's answer, and an older detached commit whose copy of the
    feature is the one main has stays done."""
    def later(w, what):
        merge_to_main(w)
        old = w.g("rev-parse", "HEAD")
        expect(w.check().exit == 0, "%s: the merged feature was refused on main's own tip: %r" % (what, w.check().refusals))
        if what == "a FAIL report":
            w.report("verification: FAIL, on main", verdict="FAIL")
            mains = ["verdict-fail"]
        elif what == "a reopened task":
            put(w.root, "specs/sample/tasks.md", T_TASKS + "- [ ] T004 Reopened on main\n")
            w.commit("tasks: T004 reopened on main")
            mains = ["tasks-open"]
        elif what == "the directory removed":
            w.g("rm", "-q", "-r", "specs/sample")
            w.g("commit", "-q", "-m", "specs/sample removed on main")
            mains = None
        else:
            put(w.root, "specs/sample/spec.md", T_SPEC + "\nA wording note added on main after the merge.\n")
            w.commit("docs: a later edit of the merged feature's spec.md, on main")
            mains = []
        if mains is not None:
            res = w.check()
            expect(res.mode == "frozen" and res.keys == mains, "%s: main's own tip gave %r" % (what, res.refusals))
        detach(w, old)
        res = w.check()
        detail = dict(res.refusals).get("frozen-unverifiable", "")
        expect(res.exit == 1 and res.mode == "frozen" and res.keys == ["frozen-unverifiable"], "%s on main's tip, HEAD detached at the older commit: exit %d %r mode %s" % (what, res.exit, res.refusals, res.mode))
        expect(detail.startswith("check out the main branch and ask the gate there: HEAD is detached at an older commit of main, and the feature's directory differs from main's tip")
               and detail.endswith("(%s, specs/sample/)" % old[:12]), "%s: the refusal does not say what to do first, then what happened, then where: %r" % (what, detail))
        st = status_of(w.root, "sample", Opts(False))
        expect(st["state"] == "refused" and st["mode"] == "frozen" and st["exit"] == 1, "%s: status at the older commit was %r" % (what, st))
        if mains is not None:
            detach(w, "main")
            res = w.check()
            expect(res.mode == "frozen" and res.keys == mains, "%s: a HEAD detached AT main's tip did not give main's answer: %r" % (what, res.refusals))
    for what in ("a FAIL report", "a reopened task", "the directory removed", "a later edit of spec.md"):
        with_world(lambda w, what=what: later(w, what))

    def unrelated(w):
        merge_to_main(w)
        old = w.g("rev-parse", "HEAD")
        put(w.root, "README.md", "a later unrelated commit\n")
        w.commit("docs: readme")
        put(w.root, "src/new.py", "n = 1\n")
        w.commit("later code on main, of another feature")
        put(w.root, "specs/other/spec.md", T_SPEC)
        w.commit("another feature's spec")
        expect(w.check().exit == 0 and w.check().mode == "frozen", "main's own tip, clean, was refused: %r" % w.check().refusals)
        for rev in (old, "main"):
            detach(w, rev)
            res = w.check()
            expect(res.exit == 0 and res.mode == "frozen" and res.keys == [], "HEAD detached at %s, the feature's directory untouched since: exit %d %r" % ("the older commit" if rev == old else "main's tip", res.exit, res.refusals))
            expect(status_of(w.root, "sample", Opts(False))["state"] == "done", "status there was not done")
    with_world(unrelated)

    def at_neither_commit(w):   # the feature's directory is at neither commit (it is only on disk): two lookups that fail are not "the same tree"
        w.g("checkout", "-q", "main")
        put(w.root, "README.md", "main moved\n")
        w.commit("main: readme")
        detach(w, w.base)
        for name, text in (("spec.md", T_SPEC), ("plan.md", T_PLAN), ("tasks.md", T_TASKS), ("verification.md", report_text(base=w.base, head=w.head, chash=w.hash))):
            put(w.root, "specs/sample/" + name, text)
        expect(not same_tree_at(w.root, w.base, w.g("rev-parse", "main"), "specs/sample"), "a directory that is at neither commit was called the same tree")
        res = w.check()
        expect(res.exit == 1 and res.mode == "frozen" and "HEAD is detached at an older commit of main" in dict(res.refusals).get("frozen-unverifiable", ""),
               "an older detached commit, the feature's directory at neither commit: exit %d %r" % (res.exit, res.refusals))
    with_world(at_neither_commit)
    for n in (10, 40, 80):   # a detail is cut at 200 characters: the cut takes the end of a long feature name, never the instruction nor what happened
        line = clean(DETACHED_OLDER % ("0123456789ab", "specs/" + "f" * n))
        expect(len(line) <= 200 and line.startswith("check out the main branch and ask the gate there: ") and "differs from main's tip (0123456789ab, specs/ff" in line,
               "the refusal for a feature name of %d characters prints as %r" % (n, line))


def case_matrix_49_a_judged_file_that_is_only_staged_is_not_done():
    """The reviewer's state 2: a judged file is edited, `git add`ed, and the file on disk put back. On main, on a rebase stopped at main's tip, and on the feature's own
    branch the gate said `done`. What stays free: a staged edit in another feature's directory, a staged file the gate does not judge, an unchanged file that was added."""
    fail = lambda w: w.g("show", "HEAD:specs/sample/verification.md").replace("**Verdict**: PASS", "**Verdict**: FAIL") + "\n"

    def refused_for(w, where, mode, name):
        res = w.check()
        detail = dict(res.refusals).get("artifact-uncommitted", "")
        expect(res.exit == 1 and res.mode == mode and res.keys == ["artifact-uncommitted"] and ("specs/sample/%s (staged)" % name) in detail, "%s: exit %d %r mode %s" % (where, res.exit, res.refusals, res.mode))
        expect(status_of(w.root, "sample", Opts(False))["state"] == "refused", "%s: status was not refused" % where)

    def done_for(w, where, mode="frozen"):
        res = w.check()
        expect(res.exit == 0 and res.mode == mode and res.keys == [], "%s: exit %d %r mode %s" % (where, res.exit, res.refusals, res.mode))

    def on_main(w):
        put(w.root, "specs/sample/research.md", "# Research\n")
        w.commit("docs: research of the feature")
        merge_to_main(w)
        put(w.root, "specs/other/spec.md", T_SPEC)
        w.commit("another feature's spec")
        done_for(w, "main's own tip, clean")
        stage_only(w, "specs/sample/verification.md", fail(w))
        expect(w.g("status", "--porcelain", "--", "specs/sample").startswith("MM"), "the fixture is not a staged change with the disk put back: %r" % w.g("status", "--porcelain"))
        refused_for(w, "main, a FAIL report staged and the file put back", "frozen", "verification.md")
        w.g("reset", "-q", "--hard")
        done_for(w, "main, after the staged change was dropped")
        stage_only(w, "specs/sample/tasks.md", T_TASKS + "- [ ] T009 reopened, staged only\n")
        refused_for(w, "main, a reopened task staged and the file put back", "frozen", "tasks.md")
        w.g("reset", "-q", "--hard")
        w.g("rm", "-q", "--cached", "specs/sample/plan.md")
        refused_for(w, "main, plan.md staged for removal and still on disk", "frozen", "plan.md")
        w.g("reset", "-q", "--hard")
        # a rename in the index is the removal of the old name, whatever git would call the pair: `git mv`, then HEAD's copy written back under the old name
        with open(os.path.join(w.root, "specs", "sample", "tasks.md"), "rb") as fh:
            tasks = fh.read()
        w.g("mv", "specs/sample/tasks.md", "specs/sample/tasks-moved.md")
        put(w.root, "specs/sample/tasks.md", tasks)
        refused_for(w, "main, tasks.md renamed in the index and HEAD's copy put back on disk", "frozen", "tasks.md")
        w.g("reset", "-q", "--hard")
        done_for(w, "main, after the staged rename was dropped")
        # a judged file that exists ONLY in the index (added, then removed from disk): not at HEAD, not on disk, staged all the same
        for name, text in (("checklists/requirements.md", T_CHECK + "- [ ] CHK002 Open, staged only\n"), ("checklists/ux.md", "- [ ] UX1 an open row, staged only\n")):
            put(w.root, "specs/sample/" + name, text)
            w.g("add", "specs/sample/" + name)
            os.remove(os.path.join(w.root, "specs", "sample", *name.split("/")))
            refused_for(w, "main, a new %s staged and removed from disk" % name, "frozen", name)
            w.g("reset", "-q", "--hard")
        done_for(w, "main, after the staged checklists were dropped")
        stage_only(w, "specs/other/spec.md", T_SPEC + "\nwork in progress on another feature\n")
        done_for(w, "main, a staged edit in ANOTHER feature's directory")
        w.g("reset", "-q", "--hard")
        put(w.root, "specs/sample/research.md", "# Research\n\na staged note\n")
        w.g("add", "specs/sample/research.md")
        done_for(w, "main, a staged edit of a file of the feature that the gate does not judge")
        w.g("reset", "-q", "--hard")
        w.g("add", "specs/sample/verification.md")
        done_for(w, "main, `git add` of an unchanged judged file")
        # a rebase stopped at main's tip: its first commit conflicts, so HEAD is main's tip, detached, and the gate is in frozen mode
        w.g("checkout", "-q", "-b", "feat/next")
        put(w.root, "README.md", "the next feature's readme\n")
        w.commit("feat: next, started")
        w.g("checkout", "-q", "main")
        put(w.root, "README.md", "main moved\n")
        w.commit("main: readme")
        w.g("checkout", "-q", "feat/next")
        r = sdrlib.git(w.root, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "rebase", "main")
        expect(r.rc != 0 and sdrlib.current_branch(w.root) is None and w.g("rev-parse", "HEAD") == w.g("rev-parse", "main"), "the fixture is not a rebase stopped at main's tip (rc %d)" % r.rc)
        done_for(w, "a rebase stopped at main's tip, the feature untouched")
        stage_only(w, "specs/sample/verification.md", fail(w))
        refused_for(w, "a rebase stopped at main's tip, a FAIL report staged and the file put back", "frozen", "verification.md")
    with_world(on_main)

    def own_branch(w):
        done_for(w, "the feature's own verified branch, clean", "branch")
        stage_only(w, "specs/sample/verification.md", fail(w))
        refused_for(w, "the feature's own branch, a FAIL report staged and the file put back", "branch", "verification.md")
        w.g("reset", "-q", "--hard")
        done_for(w, "the feature's own branch, after the staged change was dropped", "branch")
    with_world(own_branch)

    def other_branch(w):
        merge_to_main(w)
        w.g("checkout", "-q", "-b", "feat/next")
        res = w.check()
        expect(res.exit == 1 and res.mode == "branch" and "artifact-uncommitted" not in res.keys, "a merged feature read from another feature's branch gave %r" % res.refusals)
        stage_only(w, "specs/sample/verification.md", fail(w))
        res = w.check()
        expect(res.exit == 1 and res.mode == "branch" and "artifact-uncommitted" in res.keys, "another feature's branch, the merged feature's FAIL report staged: %r" % res.refusals)
    with_world(other_branch)


STATUS_GRID = [(what, how, at) for what in ("spec.md", "the whole directory") for how in ("deleted on disk", "deleted in a commit", "left out of a sparse checkout")
               for at in ("main", "a feature branch", "a HEAD detached at main's tip")]


def status_line(w):
    code, out, _e = run_main(["status", "sample", "--root", w.root])
    expect(code == 0 and out.splitlines(), "status exited %d and printed %r" % (code, out))
    return json.loads(out.splitlines()[0])


def case_matrix_50_status_never_says_absent_for_a_spec_that_git_has():
    """The reviewer's state 3, row by row: the feature is merged and done; its spec.md, or its whole directory, is deleted on disk, deleted in a commit, or left out of a
    sparse checkout; on main, on a feature branch, on a HEAD detached at main's tip. `status` said `absent` in 18 of 18. Now it is `absent` only where the main branch
    itself deleted it (2 rows): there git has it nowhere."""
    for what, how, at in STATUS_GRID:
        def go(w, what=what, how=how, at=at):
            merge_to_main(w)
            put(w.root, "specs/other/spec.md", T_SPEC)
            w.commit("a second feature, so specs/ outlives the first")
            if at == "a feature branch":
                w.g("checkout", "-q", "-b", "feat/next")
            elif at != "main":
                detach(w, "main")
            rel = "specs/sample/spec.md" if what == "spec.md" else "specs/sample"
            if how == "deleted on disk":
                os.remove(os.path.join(w.root, rel)) if what == "spec.md" else shutil.rmtree(os.path.join(w.root, rel))
            elif how == "deleted in a commit":
                w.g("rm", "-q", "-r", rel)
                w.g("commit", "-q", "-m", "remove %s" % rel)
            else:
                sparse_without(w, "/" + rel + ("" if what == "spec.md" else "/"))
            expect(not os.path.lexists(os.path.join(w.root, "specs", "sample", "spec.md")) and os.path.isdir(os.path.join(w.root, "specs")), "the fixture still has the spec, or lost specs/")
            st = status_line(w)
            want = "absent" if how == "deleted in a commit" and at == "main" else "refused"
            expect(st["state"] == want, "%s %s, on %s: status said %s, expected %s (%r)" % (what, how, at, st["state"], want, st))
            if what != "spec.md":
                expect(st["mode"] == "n/a" and st["exit"] == 2, "%s %s, on %s: the line of a missing directory was %r" % (what, how, at, st))
        with_world(go)


def case_matrix_51_each_place_git_has_the_spec_counts_and_a_spec_it_has_nowhere_else_is_absent():
    """One row per place git is asked (HEAD alone, the index alone, the main branch's tip alone), and what stays `absent`, each a stated limit: a spec that only ANOTHER
    branch, a tag or a stash has, an unmerged feature whose spec a commit of its own branch deleted, and every offline reading."""
    def head_alone(w):   # the feature's own unmerged branch: main never had it; the spec leaves the index and the disk, HEAD still has it
        w.g("rm", "-q", "--cached", "specs/sample/spec.md")
        os.remove(os.path.join(w.root, "specs", "sample", "spec.md"))
        expect(spec_in_git(w.root, "sample") == ["at HEAD"], "the fixture is not a spec only HEAD has: %r" % spec_in_git(w.root, "sample"))
        expect(status_line(w)["state"] == "refused", "a spec only HEAD has: status said %s" % status_line(w)["state"])
        st = status_of(w.root, "sample", Opts(True))
        expect(st["state"] == "absent", "the offline reading (--parse-only) asked git: %r" % st)
    with_world(head_alone)

    def index_alone(w):   # a spec that was only `git add`ed, then deleted from disk
        merge_to_main(w)
        put(w.root, "specs/fresh/spec.md", T_SPEC)
        w.g("add", "specs/fresh/spec.md")
        os.remove(os.path.join(w.root, "specs", "fresh", "spec.md"))
        expect(spec_in_git(w.root, "fresh") == ["in the index"], "the fixture is not a spec only the index has: %r" % spec_in_git(w.root, "fresh"))
        code, out, _e = run_main(["status", "fresh", "--root", w.root])
        expect(code == 0 and json.loads(out.splitlines()[0])["state"] == "refused", "a spec only the index has: status said %r" % out)
        # an intent-to-add entry (`git add -N`) of spec.md with no file on disk: `git ls-files` lists it, so it is a spec git has
        put(w.root, "specs/intended/spec.md", T_SPEC)
        w.g("add", "-N", "specs/intended/spec.md")
        os.remove(os.path.join(w.root, "specs", "intended", "spec.md"))
        code, out, _e = run_main(["status", "intended", "--root", w.root])
        expect(spec_in_git(w.root, "intended") == ["in the index"] and code == 0 and json.loads(out.splitlines()[0])["state"] == "refused", "an intent-to-add spec.md with no file on disk: status said %r" % out)
    with_world(index_alone)

    def directory_gone_offline(w):   # the offline reading asks git nothing, with the directory missing as with spec.md missing
        merge_to_main(w)
        put(w.root, "specs/other/spec.md", T_SPEC)
        shutil.rmtree(os.path.join(w.root, "specs", "sample"))
        expect(status_line(w)["state"] == "refused", "the fixture is not a directory git has and the tree does not")
        st = status_of(w.root, "sample", Opts(True))
        expect(st["state"] == "absent", "the offline reading (--parse-only) asked git about a missing directory: %r" % st)
    with_world(directory_gone_offline)

    def main_alone(w):   # a branch cut BEFORE the feature was merged: this branch never had it, the main branch has it
        w.g("checkout", "-q", "-b", "feat/old", "main")
        put(w.root, "specs/other/spec.md", T_SPEC)
        w.commit("another feature, on a branch cut before the merge")
        w.g("checkout", "-q", "feat/sample")
        merge_to_main(w)
        w.g("checkout", "-q", "feat/old")
        expect(spec_in_git(w.root, "sample") == ["at the main branch's tip"], "the fixture is not a spec only main has: %r" % spec_in_git(w.root, "sample"))
        st = status_line(w)
        expect(st["state"] == "refused" and st["mode"] == "n/a" and st["exit"] == 2, "a spec only the main branch has: status said %r" % st)
    with_world(main_alone)

    def only_another_branch_a_tag_or_a_stash(w):   # the limit: git is asked at HEAD, in the index and at main's tip, nowhere else
        w.g("tag", "has-the-spec")                 # the feature lives unmerged on feat/sample, and a tag names that commit
        w.g("checkout", "-q", "main")
        put(w.root, "specs/other/spec.md", T_SPEC)
        w.commit("another feature, on main")
        expect(spec_in_git(w.root, "sample") == [], "the fixture's main has the spec: %r" % spec_in_git(w.root, "sample"))
        st = status_line(w)
        expect(st["state"] == "absent" and st["mode"] == "n/a" and st["exit"] == 2, "a spec that only another branch and a tag have: status said %r" % st)
        expect(status_of(w.root, "other", Opts(False))["state"] == "specified", "a neighbour with a spec.md was not `specified`")
        expect(spec_in_git(w.root, "../x") == [] and spec_in_git(os.path.join(w.root, "specs"), "sample") == [], "a name that is no feature name, or a root that is no repository top, was asked of git")
        put(w.root, "specs/stashed/spec.md", T_SPEC)
        w.g("add", "specs/stashed/spec.md")
        w.g("stash", "push", "-q")
        expect(not os.path.lexists(os.path.join(w.root, "specs", "stashed", "spec.md")) and w.g("stash", "list"), "the fixture is not a spec only a stash has")
        code, out, _e = run_main(["status", "stashed", "--root", w.root])
        expect(code == 0 and json.loads(out.splitlines()[0])["state"] == "absent", "a spec that only a stash has: status said %r" % out)
    with_world(only_another_branch_a_tag_or_a_stash)

    def deleted_on_its_own_unmerged_branch(w):   # the limit: main never had it, and a commit of the feature's own branch removed it
        put(w.root, "specs/other/spec.md", T_SPEC)
        w.g("rm", "-q", "specs/sample/spec.md")
        w.commit("the unmerged feature's spec.md deleted on its own branch")
        expect(spec_in_git(w.root, "sample") == [], "the fixture still has the spec somewhere git is asked: %r" % spec_in_git(w.root, "sample"))
        expect(status_line(w)["state"] == "absent", "an unmerged feature whose spec its own branch deleted: status said %s" % status_line(w)["state"])
    with_world(deleted_on_its_own_unmerged_branch)
    with Tmp() as tmp:   # no repository at all: nothing to ask
        root = parse_project(tmp, {"spec.md": None})
        saved = os.environ.get("GIT_CEILING_DIRECTORIES")
        os.environ["GIT_CEILING_DIRECTORIES"] = tmp
        try:
            st = status_of(root, "sample", Opts(False))
        finally:
            if saved is None:
                os.environ.pop("GIT_CEILING_DIRECTORIES", None)
            else:
                os.environ["GIT_CEILING_DIRECTORIES"] = saved
        expect(st["state"] == "absent", "a project with no git and no spec.md was %r" % st)


@contextlib.contextmanager
def git_answers(replace):
    """While it is open, a git call for which `replace(args)` gives an answer (an sdrlib.Res) gets that answer instead of running: a git that fails, built on purpose."""
    real = sdrlib.git

    def spy(root, *args, **kw):
        answer = replace(args)
        return answer if answer is not None else real(root, *args, **kw)
    sdrlib.git = spy
    try:
        yield
    finally:
        sdrlib.git = real


def could_not_gate(what, fn):
    """The message of the exit 2 that `fn` must end in; any answer, and any other error, fails the case (a traceback is no exit 2)."""
    try:
        got = fn()
    except sdrlib.SdrExit as exc:
        expect(exc.code == 2 and exc.message.startswith("cannot gate: ") and "\n" not in exc.message, "%s: exit %d with %r" % (what, exc.code, exc.message))
        return exc.message
    except Exception as exc:  # noqa: a crash here is the defect
        raise Fail("%s crashed: %s: %s" % (what, type(exc).__name__, exc))
    raise Fail("%s was answered, not refused as exit 2: %r" % (what, getattr(got, "refusals", got)))


def case_matrix_52_a_git_or_a_main_branch_that_cannot_answer_is_exit_2_never_done_nor_absent():
    """`absent` and `done` are answers git gave. A main branch whose pipeline.json does not read, a tree object or an index git cannot read, a HEAD it cannot name:
    each is exit 2 with one `cannot gate:` line. The reverse controls: no main branch at all, and no commit at all, are clean answers, and stay `absent`."""
    def before_the_merge(w):
        """This branch was cut before the feature was merged: only the main branch's tip has the spec."""
        w.g("checkout", "-q", "-b", "feat/old", "main")
        put(w.root, "specs/other/spec.md", T_SPEC)
        w.commit("another feature, on a branch cut before the merge")
        w.g("checkout", "-q", "feat/sample")
        merge_to_main(w)
        w.g("checkout", "-q", "feat/old")
        expect(status_line(w)["state"] == "refused", "the fixture is not a spec only the main branch has: %r" % status_line(w))

    for label, config in (("not JSON", "{bad"), ("an empty mainBranch", '{"mainBranch": ""}'), ("not an object", "[]")):
        def unread_main(w, label=label, config=config):
            before_the_merge(w)
            w.g("checkout", "-q", "main")
            put(w.root, "docs/process/pipeline.json", config)
            w.commit("main: a pipeline.json that is %s" % label)
            w.g("checkout", "-q", "feat/old")
            said = could_not_gate("main's pipeline.json is %s, a spec only main has" % label, lambda: status_of(w.root, "sample", Opts(False)))
            expect("pipeline.json" in said, "main's pipeline.json is %s: the line does not name the file: %r" % (label, said))
            code, out, _e = run_main(["status", "sample", "--root", w.root])
            expect(code == 2 and out.splitlines()[-1].startswith("speckit-gate: cannot gate: ") and '"state"' not in out, "main's pipeline.json is %s: status printed %d %r" % (label, code, out))
        with_world(unread_main)

    def no_main_branch(w):   # the reverse control: a repository with neither main nor master is asked about HEAD and the index, and answers
        put(w.root, "specs/other/spec.md", T_SPEC)
        try:
            ghost, here = status_of(w.root, "ghost", Opts(False)), spec_in_git(w.root, "sample")
            shutil.rmtree(os.path.join(w.root, "specs", "sample"))
            gone = status_of(w.root, "sample", Opts(False))
        except sdrlib.SdrExit as exc:
            raise Fail("a repository with no main branch could not be asked about a missing spec: exit %d %s" % (exc.code, exc.message))
        expect(ghost["state"] == "absent" and here == ["at HEAD", "in the index"] and gone["state"] == "refused", "no main branch: a feature git has nowhere was %r, the one HEAD has %r then %r" % (ghost, here, gone))
    with Tmp() as tmp:
        no_main_branch(World(tmp, branch="dev"))

    with Tmp() as tmp:   # the reverse control: a repository with no commit yet has nothing at HEAD, and says so cleanly
        root = os.path.join(tmp, "proj")
        os.makedirs(os.path.join(root, "specs", "other"))
        sdrlib.git(root, "init", "-q", "-b", "main")
        try:
            st = status_of(root, "ghost", Opts(False))
        except sdrlib.SdrExit as exc:
            raise Fail("a repository with no commit yet could not be asked: exit %d %s" % (exc.code, exc.message))
        expect(st["state"] == "absent", "a repository with no commit yet: status said %r" % st)

    def unreadable_tree(w):   # the tree object of main's specs/sample is gone from the object store: git cannot say whether the spec is there
        before_the_merge(w)
        tree = w.g("rev-parse", "main:specs/sample")
        obj = os.path.join(sdrlib.git_dir(w.root), "objects", tree[:2], tree[2:])
        expect(os.path.isfile(obj), "the fixture's tree object is not a loose object")
        os.chmod(obj, 0o644)
        os.remove(obj)
        said = could_not_gate("a tree object git cannot read", lambda: status_of(w.root, "sample", Opts(False)))
        expect("git could not read specs/sample/spec.md at " in said, "an unreadable tree: the line was %r" % said)
    with_world(unreadable_tree)

    def unreadable_tree_at_head(w):   # the unmerged feature's own branch: HEAD's tree of specs/sample is gone from the object store, and the directory from disk
        put(w.root, "specs/other/spec.md", T_SPEC)
        tree = w.g("rev-parse", "HEAD:specs/sample")
        obj = os.path.join(sdrlib.git_dir(w.root), "objects", tree[:2], tree[2:])
        expect(os.path.isfile(obj), "the fixture's tree object is not a loose object")
        os.chmod(obj, 0o644)
        os.remove(obj)
        shutil.rmtree(os.path.join(w.root, "specs", "sample"))
        said = could_not_gate("a tree object of HEAD git cannot read", lambda: status_of(w.root, "sample", Opts(False)))
        expect("git could not read specs/sample/spec.md at " in said, "an unreadable tree at HEAD: the line was %r" % said)
    with_world(unreadable_tree_at_head)

    def main_is_master(w):   # the main branch is `master` and there is no `main`: its tip is asked like main's
        w.g("branch", "-m", "main", "master")
        w.g("checkout", "-q", "-b", "feat/old", "master")
        put(w.root, "specs/other/spec.md", T_SPEC)
        w.commit("another feature, on a branch cut before the merge")
        w.g("checkout", "-q", "master")
        w.g("merge", "-q", "--ff-only", "feat/sample")
        w.g("checkout", "-q", "feat/old")
        expect(spec_in_git(w.root, "sample") == ["at the main branch's tip"] and status_line(w)["state"] == "refused",
               "a spec only `master` has, in a repository with no `main`: %r, status %s" % (spec_in_git(w.root, "sample"), status_line(w)["state"]))
    with_world(main_is_master)

    def unreadable_index(w):   # the index file is not an index: `git ls-files` and `git diff --cached` fail
        before_the_merge(w)
        index = w.g("rev-parse", "--git-path", "index")
        index = index if os.path.isabs(index) else os.path.join(w.root, index)
        with open(index, "rb") as fh:
            good = fh.read()
        put(w.root, os.path.relpath(index, w.root).replace(os.sep, "/"), b"not an index file\n")
        said = could_not_gate("an index git cannot read, a spec only main has", lambda: status_of(w.root, "sample", Opts(False)))
        expect("git could not read the index for specs/sample/spec.md" in said, "an unreadable index: the line was %r" % said)
        put(w.root, os.path.relpath(index, w.root).replace(os.sep, "/"), good)
        w.g("checkout", "-q", "main")
        expect(w.check().exit == 0, "the fixture's main is not done before its index is damaged: %r" % w.check().refusals)
        two_lines = sdrlib.Res(128, b"", "error: bad index file sha1 signature\nfatal: index file corrupt")
        said = could_not_gate("the index comparison fails with git's two-line error", lambda: with_answers(lambda a: two_lines if a[:2] == ("diff", "--cached") else None, w.check))
        expect("git could not compare the index with HEAD" in said and "fatal: index file corrupt" in said, "a failed index comparison: the line was %r" % said)
        with open(index, "rb") as fh:
            good = fh.read()   # main's own index, read again: the checkout rewrote it
        put(w.root, os.path.relpath(index, w.root).replace(os.sep, "/"), b"XXXX" + good[4:])   # the real thing: a damaged signature, which git reports in two lines
        code, out, _e = run_main(["check", "sample", "--root", w.root])
        last = out.splitlines()[-1] if out.splitlines() else ""
        expect(code == 2 and last.startswith("speckit-gate: cannot gate: ") and not [ln for ln in out.splitlines() if ln.startswith(("fatal:", "error:"))],
               "a damaged index on main: exit %d, the last line %r (it must be the gate's own, and no line git's)" % (code, last))
    with_world(unreadable_index)

    def unnamed_head(w):   # frozen mode, and git cannot name HEAD: nothing says whether this is main's tip
        merge_to_main(w)
        said = could_not_gate("a HEAD git cannot name", lambda: with_answers(lambda a: sdrlib.Res(1, b"", "") if a == ("rev-parse", "--verify", "--quiet", "HEAD^{commit}") else None, w.check))
        expect("could not name HEAD" in said, "a HEAD git cannot name: the line was %r" % said)
    with_world(unnamed_head)


def with_answers(replace, fn):
    with git_answers(replace):
        return fn()


# ----- #9: the risk tier, read from the roadmap main has committed and the checkout has ------------------------------------------------

TIER_LARGE = (("size", "Large"), ("implicit dimensions present", "none"), ("external contract consumed", "none"))
TIER_SMALL_C = (("size", "Small"), ("implicit dimensions present", "none"), ("external contract consumed", "none"))


def tier_roadmap(name, *fields):
    """A roadmap file with one entry `### <name>` and the given (label, value) fields."""
    return "# Roadmap\n\n## Execution Order\n\n### %s\n\n- **objective** \u2014 notes.\n" % name + "".join("- **%s** \u2014 %s\n" % f for f in fields)


UNCLOSED_ROADMAP = tier_roadmap("sample", *TIER_LARGE) + "\n```\nan example never closed\n"


def case_matrix_tier_main_roadmap_a_needs_faults():
    def go(w):
        res = w.check()
        detail = dict(res.refusals).get("faults-missing", "")
        expect(res.exit == 1 and res.mode == "branch" and res.keys == ["faults-missing"], "a tier A feature with no Faults table gave exit %d %r mode %s" % (res.exit, res.refusals, res.mode))
        expect(detail.startswith("tier A (main's docs/ROADMAP.md: ") and "run V5" in detail, "the refusal does not name the tier, where it was read and what to do: %r" % detail)
    with_world(go, roadmap={"docs/ROADMAP.md": tier_roadmap("sample", *TIER_LARGE)})


def case_matrix_tier_main_roadmap_a_with_faults_passes():
    def go(w):
        w.report("verification with a Faults row", faults=[("status 201 -> 200", "yes", "src/notes.py:42")])
        res = w.check()
        expect(res.exit == 0 and res.keys == [] and "tier-unknown" not in res.warning_words, "a tier A feature with a killed Faults row gave exit %d %r %r" % (res.exit, res.refusals, res.warnings))
    with_world(go, roadmap={"docs/ROADMAP.md": tier_roadmap("sample", *TIER_LARGE)})


def case_matrix_tier_branch_cannot_lower():
    def go(w):
        put(w.root, "docs/ROADMAP.md", tier_roadmap("sample", *(TIER_SMALL_C + (("risk tier", "C"),))))
        w.commit("roadmap: the branch says sample is a small tier C feature")
        res = w.check()
        expect(res.exit == 1 and res.keys == ["faults-missing"] and "main's docs/ROADMAP.md" in dict(res.refusals).get("faults-missing", ""),
               "a branch that lowers its committed entry to C gave exit %d %r" % (res.exit, res.refusals))
    with_world(go, roadmap={"docs/ROADMAP.md": tier_roadmap("sample", *TIER_LARGE)})


def case_matrix_tier_branch_can_raise():
    def go(w):
        res = w.check()
        expect(res.exit == 0 and res.keys == [] and "tier-unknown" not in res.warning_words, "a tier C feature with no Faults table gave exit %d %r" % (res.exit, res.refusals))
        put(w.root, "docs/ROADMAP.md", tier_roadmap("sample", *(TIER_SMALL_C + (("risk tier", "A \u2014 raised: it moves money"),))))
        w.commit("roadmap: the branch raises sample to A")
        res = w.check()
        expect(res.exit == 1 and res.keys == ["faults-missing"] and "the checkout's docs/ROADMAP.md" in dict(res.refusals).get("faults-missing", ""),
               "a branch that raises its entry to A gave exit %d %r" % (res.exit, res.refusals))
    with_world(go, roadmap={"docs/ROADMAP.md": tier_roadmap("sample", *TIER_SMALL_C)})


def case_matrix_tier_flag_cannot_lower():
    def go(w):
        res = w.check(tier="C")
        expect(res.exit == 1 and res.keys == ["faults-missing"], "--tier C on a tier A entry gave exit %d %r" % (res.exit, res.refusals))
        res = w.check(tier="A")
        expect(res.exit == 1 and res.keys == ["faults-missing"], "--tier A on a tier A entry gave exit %d %r" % (res.exit, res.refusals))
    with_world(go, roadmap={"docs/ROADMAP.md": tier_roadmap("sample", *TIER_LARGE)})


def case_matrix_tier_frozen_keeps_its_verdict():
    def go(w):
        merge_to_main(w)
        res = w.check()
        expect(res.exit == 0 and res.mode == "frozen" and res.keys == [] and "tier-unknown" not in res.warning_words,
               "a tier A feature merged without a Faults table gave exit %d %r mode %s (frozen mode reads no tier)" % (res.exit, res.refusals, res.mode))
        expect(status_of(w.root, "sample", Opts(False))["state"] == "done", "status on main is not done")
    with_world(go, roadmap={"docs/ROADMAP.md": tier_roadmap("sample", *TIER_LARGE)})


def case_matrix_tier_no_roadmap_is_4_0_1():
    def go(w):
        res = w.check()
        expect(res.exit == 0 and res.keys == [] and "tier-unknown" not in res.warning_words, "a project with no roadmap gave exit %d %r %r" % (res.exit, res.refusals, res.warnings))
    with_world(go)


def case_matrix_tier_roadmap_unreadable_is_exit_2():
    def go(w):
        said = could_not_gate("main's roadmap with an unclosed fence", w.check)
        expect("risk tier" in said and "docs/ROADMAP.md" in said, "the exit 2 does not say what could not be read: %r" % said)
        put(w.root, "docs/ROADMAP-x.md", "not utf-8 \xff".encode("latin-1"))
        said = could_not_gate("a checkout roadmap that is not UTF-8", w.check)
        expect(said.count("cannot gate:") == 1, "the exit 2 says its prefix twice: %r" % said)
        os.remove(os.path.join(w.root, "docs", "ROADMAP-x.md"))
        put(w.root, "docs/ROADMAP.md", tier_roadmap("sample", *TIER_LARGE))
        w.commit("roadmap: the branch closes the fence")
        said = could_not_gate("main's committed roadmap with an unclosed fence, the checkout's fixed", w.check)
        expect("docs/ROADMAP.md" in said, "the exit 2 does not name the file: %r" % said)
    with_world(go, roadmap={"docs/ROADMAP.md": UNCLOSED_ROADMAP})


def case_matrix_tier_branch_cannot_drop_a_section_file():
    def go(w):
        w.g("rm", "-q", "docs/ROADMAP-notes.md")
        w.commit("roadmap: the branch deletes the section file that holds its entry")
        res = w.check()
        expect(res.exit == 1 and res.keys == ["faults-missing"] and "main's docs/ROADMAP-notes.md" in dict(res.refusals).get("faults-missing", ""),
               "a branch that deletes main's section file gave exit %d %r" % (res.exit, res.refusals))
    with_world(go, roadmap={"docs/ROADMAP-notes.md": tier_roadmap("sample", *TIER_LARGE)})


def case_matrix_tier_main_roadmap_not_a_file_is_exit_2():
    def go(w):
        w.g("checkout", "-q", "main")
        if not symlink_or_not_run("guide.md", os.path.join(w.root, "docs", "ROADMAP.md"), "matrix_tier_main_roadmap_not_a_file_is_exit_2"):
            return
        w.commit("main: docs/ROADMAP.md is a symbolic link")
        w.g("checkout", "-q", "feat/sample")
        expect(not os.path.lexists(os.path.join(w.root, "docs", "ROADMAP.md")), "the fixture's checkout has the link")
        said = could_not_gate("main's docs/ROADMAP.md is a link", w.check)
        expect("docs/ROADMAP.md" in said and "not a regular file" in said, "the exit 2 does not name the entry: %r" % said)
        st = status_of(w.root, "sample", Opts(False))
        expect(st["exit"] == 2 and st["state"] != "done", "status with main's roadmap a link was %r" % st)
    with_world(go)


def case_matrix_tier_sections_roadmap():
    def go(w):
        res = w.check()
        expect(res.exit == 1 and res.keys == ["faults-missing"] and "docs/ROADMAP-notes.md" in dict(res.refusals).get("faults-missing", ""),
               "an entry only in a section file gave exit %d %r (ROADMAP-INDEX.md is not a roadmap file)" % (res.exit, res.refusals))
    with_world(go, roadmap={"docs/ROADMAP-notes.md": tier_roadmap("sample", *TIER_LARGE), "docs/ROADMAP-INDEX.md": tier_roadmap("sample", *TIER_SMALL_C)})


def case_matrix_tier_duplicate_entry_is_exit_2():
    def go(w):
        said = could_not_gate("one entry twice", w.check)
        expect("2 `### sample` entries" in said, "the exit 2 does not say the entry is there twice: %r" % said)
    with_world(go, roadmap={"docs/ROADMAP.md": tier_roadmap("sample", *TIER_LARGE) + "\n### sample\n\n- **size** \u2014 Small\n"})


def case_matrix_tier_unknown_warns():
    def go(w):
        res = w.check()
        expect(res.exit == 0 and res.keys == [] and "tier-unknown" in res.warning_words, "a roadmap that names only another feature gave exit %d %r %r" % (res.exit, res.refusals, res.warnings))
    with_world(go, roadmap={"docs/ROADMAP.md": tier_roadmap("other", *TIER_LARGE)})


def case_matrix_tier_status_unreadable_roadmap_is_exit_2_never_done():
    def go(w):
        try:
            st = status_of(w.root, "sample", Opts(False))
        except Exception as exc:  # noqa: status must answer, never crash
            expect(False, "status on a branch whose committed roadmap does not parse raised %s: %s" % (type(exc).__name__, getattr(exc, "message", exc)))
        expect(st["exit"] == 2 and st["state"] != "done", "status on a branch whose committed roadmap does not parse was %r" % st)
    with_world(go, roadmap={"docs/ROADMAP.md": UNCLOSED_ROADMAP})


def case_matrix_tier_a_self_verified_refused_in_branch_mode():
    def go(w):
        w.report("verification, self-verified", verifier=SELF_VERIFIED, faults=[("status 201 -> 200", "yes", "src/notes.py:42")])
        res = w.check()
        detail = dict(res.refusals).get("verifier-not-independent", "")
        expect(res.exit == 1 and res.mode == "branch" and res.keys == ["verifier-not-independent"] and "self-verified" in res.warning_words,
               "a tier A feature verified self-verified on its branch gave exit %d %r %r mode %s" % (res.exit, res.refusals, res.warnings, res.mode))
        expect(detail.startswith("tier A (main's docs/ROADMAP.md: ") and "the Verifier is self-verified" in detail, "the refusal does not name the tier and where it was read first: %r" % detail)
        expect(status_of(w.root, "sample", Opts(False))["state"] == "refused", "status of a self-verified tier A feature on its branch is not refused")
        w.report("verification, independent", faults=[("status 201 -> 200", "yes", "src/notes.py:42")])
        res = w.check()
        expect(res.exit == 0 and res.keys == [] and "self-verified" not in res.warning_words, "the same feature verified independent gave exit %d %r" % (res.exit, res.refusals))
    with_world(go, roadmap={"docs/ROADMAP.md": tier_roadmap("sample", *TIER_LARGE)})


def case_matrix_tier_a_self_verified_branch_cannot_lower():
    def go(w):
        put(w.root, "docs/ROADMAP.md", tier_roadmap("sample", *(TIER_SMALL_C + (("risk tier", "C"),))))
        w.commit("roadmap: the branch says sample is a small tier C feature")
        w.report("verification, self-verified", verifier=SELF_VERIFIED, faults=[("status 201 -> 200", "yes", "src/notes.py:42")])
        res = w.check()
        detail = dict(res.refusals).get("verifier-not-independent", "")
        expect(res.exit == 1 and res.keys == ["verifier-not-independent"] and "self-verified" in res.warning_words,
               "a branch that lowers its committed tier A entry to C, verified self-verified, gave exit %d %r %r" % (res.exit, res.refusals, res.warnings))
        expect(detail.startswith("tier A (main's docs/ROADMAP.md: "), "the cut detail does not keep the tier's origin: %r" % detail)
    with_world(go, roadmap={"docs/ROADMAP.md": tier_roadmap("sample", *TIER_LARGE)})


def case_matrix_tier_a_self_verified_frozen_keeps_its_verdict():
    def go(w):
        w.report("verification, self-verified", verifier=SELF_VERIFIED, faults=[("status 201 -> 200", "yes", "src/notes.py:42")])
        merge_to_main(w)
        res = w.check()
        expect(res.exit == 0 and res.mode == "frozen" and res.keys == [] and "self-verified" in res.warning_words,
               "a tier A feature merged self-verified gave exit %d %r %r mode %s (frozen mode reads no tier)" % (res.exit, res.refusals, res.warnings, res.mode))
        expect(status_of(w.root, "sample", Opts(False))["state"] == "done", "status on main of a merged self-verified feature is not done")
    with_world(go, roadmap={"docs/ROADMAP.md": tier_roadmap("sample", *TIER_LARGE)})


def case_a_placeholder_waived_row_says_why():
    def detail(fault, **opts):
        res = judged(None, report_text(faults=[(fault, "waived", "src/notes.py:42")]), tier="A", **opts)
        return dict(res.refusals).get("fault-survived", "")
    word, mark, hint = detail("None of the changed lines carries logic"), detail("-"), detail("N/A: config only", survivors="minor")
    expect("placeholder word (None)" in word, "a waived row opening with a placeholder word said %r" % word)
    expect("the Fault cell is empty (-)" in mark and "placeholder word" not in mark, "a waived row whose Fault is only a mark said %r" % mark)
    expect("placeholder word (N/A)" in hint and "--survivors minor needs a minor finding" in hint, "under --survivors minor with no finding the detail was %r" % hint)
    expect(hint.endswith("cites its first path:NN"), "the --survivors minor hint after the placeholder-word detail was cut: %r" % hint)


def case_a_placeholder_waived_row_beside_another_row_gets_the_plain_detail():
    res = judged(None, report_text(faults=FAULT_KILLED + [("-", "waived", "src/notes.py:42")]), tier="A")
    detail = dict(res.refusals).get("fault-survived", "")
    expect(res.keys == ["fault-survived"] and detail == "- (Killed 'waived')", "a placeholder waived row beside a killed row gave %r" % res.refusals)


def case_cli_tier_flag_reaches_check():
    with Tmp() as tmp:
        root = parse_project(tmp)
        code, out, _e = run_main(["check", "sample", "--root", root, "--parse-only", "--tier", "A"])
        plain, _o, _e = run_main(["check", "sample", "--root", root, "--parse-only"])
    expect(code == 1 and "refused: faults-missing" in out, "--tier A on the command line gave exit %d %r" % (code, out[-200:]))
    expect(plain == 0, "the same project with no --tier gave exit %d" % plain)


# ----- #8: the browser walk (walk.features), exit 2 and the real-git matrix ------------------------------------------------------------


def case_walk_config_that_cannot_be_read_is_exit_2():
    for what, text in (("walk null", json.dumps({"walk": None})), ("walk a list", json.dumps({"walk": ["sample"]})), ("features a word", json.dumps({"walk": {"features": "sample"}})),
                       ("no features", json.dumps({"walk": {"start": "python3 app.py {port}"}})), ("not JSON", "{\"walk\": "), ("an array", json.dumps([1]))):
        with Tmp() as tmp:
            root = parse_project(tmp, {WALK_CFG: text})
            said = could_not_gate(what, lambda: check_feature(root, "sample", Opts(True)))
            expect("docs/process/pipeline.json" in said and "walk" in said, "%s: the exit 2 does not name the file and the walk: %r" % (what, said))
            try:
                st = status_of(root, "sample", Opts(True))
            except Exception as exc:  # noqa: status must answer, never crash
                raise Fail("%s: status raised %s: %s" % (what, type(exc).__name__, getattr(exc, "message", exc)))
            expect(st["exit"] == 2 and st["state"] != "done", "%s: status was %r (it must answer exit 2, never crash)" % (what, st))


def case_walk_missing_names_what_to_do():
    res = judged(WALK_LISTED)
    detail = dict(res.refusals).get("walk-missing", "")
    expect("walk.features" in detail and "references/browser-walk.md" in detail and "the checkout's" in detail, "the walk-missing detail was %r" % detail)
    res = judged(WALK_LISTED, walked_report("**Walked**: http://127.0.0.1:8123/ 3 scenarios, 2 screenshots"))
    expect("malformed" in dict(res.refusals).get("walk-missing", ""), "an m that is not n is not called malformed: %r" % res.refusals)


def walk_config(*features):
    return json.dumps({"gate": "python -m pytest -q", "walk": {"start": "python3 app.py {port}", "ready": "/", "features": list(features)}}, indent=1) + "\n"


def walked_world(w, line=WALK_OK, message="docs: verification, walked"):
    """The World's report with a **Walked** line, committed."""
    put(w.root, "specs/sample/verification.md", walked_report(line).replace(T_BASE, w.base).replace(T_HEAD, w.head).replace(T_HASH, w.hash))
    return w.commit(message)


def case_matrix_walk_main_lists_the_feature():
    def go(w):
        res = w.check()
        detail = dict(res.refusals).get("walk-missing", "")
        expect(res.exit == 1 and res.mode == "branch" and res.keys == ["walk-missing"] and detail.startswith("main's docs/process/pipeline.json lists sample"),
               "a branch whose feature main lists in walk.features gave exit %d %r mode %s" % (res.exit, res.refusals, res.mode))
        expect(status_of(w.root, "sample", Opts(False))["state"] == "refused", "status of an unwalked listed feature is not refused")
        walked_world(w)
        res = w.check()
        expect(res.exit == 0 and res.keys == [], "the same branch with a well-formed **Walked** line gave exit %d %r" % (res.exit, res.refusals))
        walked_world(w, "**Walked**: http://127.0.0.1:8123/ 2 scenarios, 1 screenshots", "docs: verification, one screenshot short")
        res = w.check()
        expect(res.exit == 1 and res.keys == ["walk-missing"], "a line with m below n gave exit %d %r" % (res.exit, res.refusals))
    with_world(go, roadmap={"docs/process/pipeline.json": walk_config("sample")})


def case_matrix_walk_branch_cannot_unlist_itself():
    def go(w):
        put(w.root, "docs/process/pipeline.json", walk_config("other"))
        w.commit("config: the branch takes its own feature out of walk.features")
        res = w.check()
        expect(res.exit == 1 and res.keys == ["walk-missing"] and dict(res.refusals)["walk-missing"].startswith("main's"),
               "a branch that unlists itself in its checkout gave exit %d %r" % (res.exit, res.refusals))
    with_world(go, roadmap={"docs/process/pipeline.json": walk_config("sample")})


def case_matrix_walk_the_checkouts_list_is_not_read_in_branch_mode():
    def go(w):
        put(w.root, "docs/process/pipeline.json", walk_config("sample"))
        w.commit("config: the branch lists its own feature; main does not")
        res = w.check()
        expect(res.exit == 0 and res.keys == [], "a list only the checkout has was read in branch mode: exit %d %r" % (res.exit, res.refusals))
    with_world(go, roadmap={"docs/process/pipeline.json": walk_config("other")})


def case_matrix_walk_frozen_keeps_its_verdict():
    def go(w):
        merge_to_main(w)
        put(w.root, "docs/process/pipeline.json", walk_config("sample"))
        w.commit("config: the owner lists sample after it merged")
        res = w.check()
        expect(res.exit == 0 and res.mode == "frozen" and res.keys == [], "a feature merged before it was listed gave exit %d %r mode %s (frozen mode reads no walk)" % (res.exit, res.refusals, res.mode))
    with_world(go, roadmap={"docs/process/pipeline.json": walk_config("other")})


def case_matrix_walk_mains_config_unreadable_is_exit_2():
    def go(w):
        said = could_not_gate("main's walk is a list", w.check)
        expect("main's docs/process/pipeline.json" in said, "the exit 2 does not say whose copy: %r" % said)
        st = status_of(w.root, "sample", Opts(False))
        expect(st["exit"] == 2 and st["state"] != "done", "status with main's walk a list was %r" % st)
    with_world(go, roadmap={"docs/process/pipeline.json": json.dumps({"walk": ["sample"]})})


# ----- #37: the history of tasks.md (task-removed, tasks-unrecorded) -----------------------------------------------------------------

T_TASKS_NO_T003 = T_TASKS.replace("- [x] T003 Implement creation in src/notes.py\n", "")


def drop_t003(w, extra=""):
    """T003's line deleted from tasks.md (with `extra` in its place), committed on its own after the report: a later round's commit."""
    put(w.root, "specs/sample/tasks.md", T_TASKS_NO_T003 + extra)
    return w.commit("tasks: T003's line deleted")


def case_matrix_task_history_a_deletion_after_the_tasks_commit_is_refused():
    def go(w):
        tasks_commit = w.g("rev-parse", w.head + "^")   # the World's first branch commit: spec.md, plan.md and tasks.md alone
        drop_t003(w)
        res = w.check()
        detail = dict(res.refusals).get("task-removed", "")
        expect(res.exit == 1 and res.mode == "branch" and res.keys == ["task-removed"], "a task deleted after the tasks commit gave exit %d %r" % (res.exit, res.refusals))
        expect(detail.startswith("1 task(s) that a committed tasks.md held are gone from tasks.md") and ": T003 (last held at %s)" % tasks_commit[:12] in detail,
               "the detail does not name T003 and the commit that last held it: %r" % detail)
        expect("tasks-unrecorded" not in res.warning_words, "a branch with a tasks commit warned tasks-unrecorded: %r" % res.warnings)
    with_world(go)


def case_matrix_task_history_a_declared_removal_passes():
    def go(w):
        drop_t003(w, "- Removed: T003 \u2014 no longer needed: FR-001 is covered by T002\n")
        res = w.check()
        expect(res.exit == 0 and res.keys == [] and (res.tasks_done, res.tasks_total) == (2, 2),
               "a removal declared with its reason gave exit %d %r, %d/%d tasks" % (res.exit, res.refusals, res.tasks_done, res.tasks_total))
    with_world(go)


def case_matrix_task_history_a_removal_with_no_reason_is_still_refused():
    def go(w):
        drop_t003(w, "- Removed: T003 \u2014 \n")
        res = w.check()
        expect(res.exit == 1 and res.keys == ["task-removed"], "a removal declared with no reason gave exit %d %r" % (res.exit, res.refusals))
    with_world(go)


def case_matrix_task_history_a_feature_built_in_one_commit_warns_tasks_unrecorded():
    def go(w):
        w.g("reset", "-q", "--soft", w.base)
        w.head = w.commit("feat: spec, plan, tasks and code in one commit")
        w.hash = sdrlib.code_hash(w.root, w.base, w.head)
        w.report()
        res = w.check()
        detail = " ".join(d for word, d in res.warnings if word == "tasks-unrecorded")
        expect(res.exit == 0 and res.keys == [] and res.mode == "branch", "a feature built in one commit gave exit %d %r" % (res.exit, res.refusals))
        expect("no commit of %s..%s holds specs/sample/tasks.md alone" % (w.base[:12], w.g("rev-parse", "HEAD")[:12]) in detail,
               "a feature built in one commit did not warn tasks-unrecorded: %r" % res.warnings)
    with_world(go, reported=False)


def case_matrix_task_history_frozen_mode_refuses_a_deletion_made_after_the_tasks_commit():
    def go(w):
        drop_t003(w)
        merge_to_main(w)
        res = w.check()
        expect(res.exit == 1 and res.mode == "frozen" and res.keys == ["task-removed"] and "T003" in dict(res.refusals)["task-removed"],
               "on main, a task deleted after the tasks commit gave exit %d %r mode %s" % (res.exit, res.refusals, res.mode))
    with_world(go)


def case_matrix_task_history_a_rebased_branch_still_sees_the_tasks_commit():
    def go(w):
        w.g("checkout", "-q", "main")
        put(w.root, "README.md", "a later commit on main\n")
        w.commit("main: later")
        w.g("checkout", "-q", "feat/sample")
        w.g("rebase", "-q", "main")
        w.base = w.g("merge-base", "main", "HEAD")
        w.head = w.g("rev-parse", "HEAD~1")   # the rebased code commit; HEAD is the rebased report commit
        w.hash = sdrlib.code_hash(w.root, w.base, w.head)
        w.report("verification: round 2, after the rebase")
        expect(w.check().exit == 0, "the rebased, verified branch was refused: %r" % w.check().refusals)
        drop_t003(w)
        res = w.check()
        expect(res.exit == 1 and res.keys == ["task-removed"] and "T003" in dict(res.refusals)["task-removed"], "a rebased branch with T003 deleted gave exit %d %r" % (res.exit, res.refusals))
    with_world(go)


def case_matrix_task_history_a_base_that_holds_tasks_md_counts_and_warns_nothing():
    """The base already holds tasks.md (T001-T003) and the branch's only commit deletes T003's line together with the code: T003 is an id only the base held."""
    def go(w):
        spec = w.g("rev-parse", "HEAD~1")
        w.g("branch", "-f", "main", spec)   # main now holds the feature's spec.md, plan.md and tasks.md: the base of the branch holds tasks.md
        w.g("reset", "-q", "--soft", spec)
        put(w.root, "specs/sample/tasks.md", T_TASKS_NO_T003)
        w.base = spec
        w.head = w.commit("feat: the code, and T003's line deleted, in one commit")
        w.hash = sdrlib.code_hash(w.root, w.base, w.head)
        w.report()
        res = w.check()
        expect(res.exit == 1 and res.keys == ["task-removed"] and ": T003 (last held at %s)" % spec[:12] in dict(res.refusals).get("task-removed", ""),
               "a deletion of a task only the base held gave exit %d %r" % (res.exit, res.refusals))
        expect("tasks-unrecorded" not in res.warning_words, "a base that holds tasks.md warned tasks-unrecorded: %r" % res.warnings)
    with_world(go, reported=False)


def case_matrix_task_history_a_deletion_inside_the_code_commit_is_refused():
    """The first round: the tasks commit holds T001-T003, then the code commit itself deletes T003's line (no later round)."""
    def go(w):
        tasks_commit = w.g("rev-parse", w.head + "^")
        w.g("reset", "-q", "--hard", tasks_commit)
        put(w.root, "specs/sample/tasks.md", T_TASKS_NO_T003)
        put(w.root, "src/notes.py", "".join("line %d\n" % i for i in range(1, 76)))
        put(w.root, "src/extra.py", "x = 1\n")
        w.head = w.commit("feat: the code, and T003's line deleted in the same commit")
        w.hash = sdrlib.code_hash(w.root, w.base, w.head)
        w.report()
        res = w.check()
        expect(res.exit == 1 and res.keys == ["task-removed"] and ": T003 (last held at %s)" % tasks_commit[:12] in dict(res.refusals).get("task-removed", ""),
               "a task deleted by the code commit right after the tasks commit gave exit %d %r" % (res.exit, res.refusals))
    with_world(go, reported=False)


def case_matrix_task_history_a_merge_that_hides_the_tasks_commit_is_refused():
    """A `merge -s ours` whose tree is the side that never held T003: git's default history simplification would skip the tasks commit on the other side."""
    def go(w):
        tasks_commit = w.g("rev-parse", "feat/sample~1")
        w.g("checkout", "-q", "-b", "side", w.base)
        for n, text in (("spec.md", T_SPEC), ("plan.md", T_PLAN), ("tasks.md", T_TASKS_NO_T003)):
            put(w.root, "specs/sample/" + n, text)
        w.commit("tasks: sample (T001-T002), specs alone")
        put(w.root, "src/notes.py", "".join("line %d\n" % i for i in range(1, 76)))
        put(w.root, "src/extra.py", "x = 1\n")
        w.head = w.commit("feat: the code on the side")
        w.g("merge", "-q", "-s", "ours", "-m", "merge feat/sample, keeping the side's tree", "feat/sample")
        merged = w.g("rev-parse", "HEAD")
        w.g("checkout", "-q", "feat/sample")
        w.g("reset", "-q", "--hard", merged)
        w.hash = sdrlib.code_hash(w.root, w.base, merged)
        w.report()
        res = w.check()
        expect(res.exit == 1 and res.keys == ["task-removed"] and ": T003 (last held at %s)" % tasks_commit[:12] in dict(res.refusals).get("task-removed", ""),
               "a merge that keeps the side's tree hid the tasks commit: exit %d %r" % (res.exit, res.refusals))
    with_world(go, reported=False)


def case_matrix_task_history_a_tasks_only_commit_after_the_code_still_warns():
    def go(w):
        w.g("reset", "-q", "--soft", w.base)
        w.head = w.commit("feat: spec, plan, tasks and code in one commit")
        w.hash = sdrlib.code_hash(w.root, w.base, w.head)
        put(w.root, "specs/sample/tasks.md", T_TASKS + "\nA note added after the code.\n")
        w.commit("tasks: a note after the code, specs alone")
        w.report()
        res = w.check()
        expect(res.exit == 0 and res.keys == [] and "tasks-unrecorded" in res.warning_words,
               "a specs-only commit AFTER the code commit hid tasks-unrecorded: exit %d %r %r" % (res.exit, res.refusals, res.warnings))
    with_world(go, reported=False)


def case_matrix_task_history_a_merge_commit_is_not_the_tasks_commit():
    """tasks.md first appears in a merge commit of two specs-only commits, before the code: diff-tree lists nothing for a merge, so it records nothing."""
    def go(w):
        w.g("reset", "-q", "--hard", w.base)
        w.g("checkout", "-q", "-b", "spec-side")
        put(w.root, "specs/sample/spec.md", T_SPEC)
        w.commit("spec.md alone")
        w.g("checkout", "-q", "feat/sample")
        put(w.root, "specs/sample/plan.md", T_PLAN)
        w.commit("plan.md alone")
        w.g("merge", "-q", "--no-ff", "--no-commit", "spec-side")
        put(w.root, "specs/sample/tasks.md", T_TASKS)
        w.commit("merge spec-side; tasks.md is written in the merge")
        put(w.root, "src/notes.py", "".join("line %d\n" % i for i in range(1, 76)))
        put(w.root, "src/extra.py", "x = 1\n")
        w.head = w.commit("feat: the code")
        w.hash = sdrlib.code_hash(w.root, w.base, w.head)
        w.report()
        res = w.check()
        expect(res.exit == 0 and res.keys == [] and "tasks-unrecorded" in res.warning_words,
               "a merge commit was taken for the tasks commit: exit %d %r %r" % (res.exit, res.refusals, res.warnings))
    with_world(go, reported=False)


def case_matrix_task_history_a_removed_line_in_a_fence_or_comment_declares_nothing():
    def go(w):
        drop_t003(w, "\n```\n- Removed: T003 \u2014 fenced\n```\n<!-- - Removed: T003 \u2014 commented -->\n")
        res = w.check()
        expect(res.exit == 1 and res.keys == ["task-removed"], "a Removed line inside a fence or a comment declared T003: exit %d %r" % (res.exit, res.refusals))
    with_world(go)


def case_matrix_task_history_a_git_failure_is_exit_2_never_a_pass():
    def go(w):
        got = None
        try:
            task_history_findings(w.root, "specs/sample", "0" * 40, w.head, T_TASKS, [], Result("sample", "specs/sample"))
        except sdrlib.SdrExit as exc:
            got = exc
        expect(got is not None and got.code == sdrlib.EXIT_CANNOT and "cannot gate: git could not list the commits of 000000000000.." in got.message,
               "a range git cannot list gave %r" % (got and got.message))
    with_world(go)


def case_matrix_task_history_a_code_commit_dated_later_still_ends_the_walk():
    """The walk is in topological order, never by date: a code commit with a committer date in the future, a tasks-only child, and a merge of the two.
    By date the tasks-only commit comes first; by ancestry the code commit does, so the list was not recorded before the code."""
    def go(w):
        w.g("reset", "-q", "--hard", w.base)
        put(w.root, "src/notes.py", "".join("line %d\n" % i for i in range(1, 76)))
        put(w.root, "src/extra.py", "x = 1\n")
        before = os.environ.get("GIT_COMMITTER_DATE")
        os.environ["GIT_COMMITTER_DATE"] = "2030-01-01T00:00:00"
        try:
            code = w.commit("feat: the code first, with a committer date in the future")
        finally:
            if before is None:
                os.environ.pop("GIT_COMMITTER_DATE", None)
            else:
                os.environ["GIT_COMMITTER_DATE"] = before
        for n, text in (("spec.md", T_SPEC), ("plan.md", T_PLAN), ("tasks.md", T_TASKS)):
            put(w.root, "specs/sample/" + n, text)
        tasks = w.commit("tasks: sample, specs alone, after the code")
        merged = w.g("commit-tree", tasks + "^{tree}", "-p", tasks, "-p", code, "-m", "merge the tasks commit with its own parent")
        w.g("reset", "-q", "--hard", merged)
        w.head = merged
        w.hash = sdrlib.code_hash(w.root, w.base, w.head)
        w.report()
        by_date = w.g("rev-list", "--reverse", "%s..%s" % (w.base, merged)).split()
        expect(by_date.index(tasks) < by_date.index(code), "the fixture's dates do not put the tasks commit first: %r" % by_date)
        res = w.check()
        expect(res.exit == 0 and res.keys == [] and "tasks-unrecorded" in res.warning_words,
               "a tasks-only commit after a code commit dated later lifted tasks-unrecorded: exit %d %r %r" % (res.exit, res.refusals, res.warnings))
    with_world(go, reported=False)


def case_matrix_task_history_a_specs_only_commit_that_deletes_tasks_md_is_not_the_recording():
    """tasks.md first appears in a merge (which records nothing), a specs-only commit then deletes it, and the code commit writes it again: no list was recorded."""
    def go(w):
        w.g("reset", "-q", "--hard", w.base)
        w.g("checkout", "-q", "-b", "spec-side")
        put(w.root, "specs/sample/spec.md", T_SPEC)
        w.commit("spec.md alone")
        w.g("checkout", "-q", "feat/sample")
        put(w.root, "specs/sample/plan.md", T_PLAN)
        w.commit("plan.md alone")
        w.g("merge", "-q", "--no-ff", "--no-commit", "spec-side")
        put(w.root, "specs/sample/tasks.md", T_TASKS)
        w.commit("merge spec-side; tasks.md is written in the merge")
        w.g("rm", "-q", "specs/sample/tasks.md")
        w.g("commit", "-q", "-m", "tasks.md deleted, specs alone")
        put(w.root, "specs/sample/tasks.md", T_TASKS)
        put(w.root, "src/notes.py", "".join("line %d\n" % i for i in range(1, 76)))
        put(w.root, "src/extra.py", "x = 1\n")
        w.head = w.commit("feat: the code, and tasks.md again")
        w.hash = sdrlib.code_hash(w.root, w.base, w.head)
        w.report()
        res = w.check()
        expect(res.exit == 0 and res.keys == [] and "tasks-unrecorded" in res.warning_words,
               "a specs-only commit that deletes tasks.md was taken for the recording: exit %d %r %r" % (res.exit, res.refusals, res.warnings))
    with_world(go, reported=False)


# ----- item 51: the plant table itself ------------------------------------------------------------------------------

def case_a_plant_whose_killer_is_no_case_fails_the_selftest():
    """A plant whose killer is no case, that names no killer, or whose id another plant uses is a `  FAIL plant-table` line and exit 1, in every mode; the real
    table is clean. The call in selftest() is below the marker, so no plant can remove it: the wiring half of this case guards it, unplanted."""
    got = plant_table_problems([("X-1", "w", "a", "b", ("no_such_case",))], {"c"})
    expect(got == ["planted X-1: killer no_such_case is no case"], "a killer that is no case gave %r" % got)
    got = plant_table_problems([("X-2", "w", "a", "b", ())], {"c"})
    expect(got == ["planted X-2: names no killer"], "an empty killer tuple gave %r" % got)
    got = plant_table_problems([("X-3", "w", "a", "b", ("c",)), ("X-3", "w", "a2", "b2", ("c",))], {"c"})
    expect(got == ["planted X-3: the id is used by more than one plant"], "a reused plant id gave %r" % got)
    got = plant_table_problems([("X-4", "w", "a", "b", ("c",)), ("X-5", "w", "a", "b", ("c", "d"))], {"c", "d"})
    expect(got == [], "a clean table gave %r" % got)
    got = plant_table_problems(PLANTS, {n for n, _f in selftest_cases()})
    expect(got == [], "the real plant table has problems: %r" % got[:5])
    got = plant_table_problems([("X-6", "w", "a", "b", ("c",)), ("X-6", "w", "a2", "b2", ("no_such_case",))], {"c"})
    expect(got == ["planted X-6: the id is used by more than one plant", "planted X-6: killer no_such_case is no case"], "two problems of one plant are not in order: %r" % got)

    code, text = wired([("X-1", "w", "a", "b", ("no_such_case",))])
    expect(code == 1 and "  FAIL plant-table -- planted X-1: killer no_such_case is no case" in text.splitlines(), "selftest() did not fail on a dead killer: %d %r" % (code, text[-300:]))
    expect("selftest FAILED: 1 case(s) failed (plant-table)" in text, "the summary does not name plant-table: %r" % text[-300:])
    code, text = wired([("X-1", "w", "a", "b", ("stub_case",))])
    expect(code == 0 and "FAIL" not in text, "selftest() failed on a clean table: %d %r" % (code, text[-300:]))
    # --only chooses stub_a; a plant whose killer is the unchosen stub_b is legitimate (the FULL case table is read), one naming no case is not
    two = (("stub_a", lambda: None), ("stub_b", lambda: None))
    code, text = wired([("X-1", "w", "a", "b", ("stub_b",))], two, "stub_a")
    expect(code == 0 and "FAIL" not in text and "  ok   stub_a" in text and "stub_b" not in text, "a killer that exists but was not chosen failed the table: %d %r" % (code, text[-300:]))
    code, text = wired([("X-1", "w", "a", "b", ("stub_c",))], two, "stub_a")
    expect(code == 1 and "  FAIL plant-table -- planted X-1: killer stub_c is no case" in text, "under --only a killer that is no case passed: %d %r" % (code, text[-300:]))


@contextlib.contextmanager
def patched(name, value):
    old = globals()[name]
    globals()[name] = value
    try:
        yield
    finally:
        globals()[name] = old


def wired(plants, stubs=(("stub_case", lambda: None),), only=None, quick=True, shard=None, planted=None):
    """(exit, everything printed) of selftest() with this module's PLANTS and selftest_cases replaced, and planted_module too when `planted` is
    given, and MADE and TMP_CLOSED fresh, so the nested run's end case judges only its own directories; all of them restored after, and
    nothing leaks out."""
    out = io.StringIO()
    with patched("PLANTS", plants), patched("selftest_cases", lambda: list(stubs)), patched("planted_module", planted or planted_module), \
            patched("MADE", []), patched("TMP_CLOSED", [0]):
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = selftest(argparse.Namespace(only=only, quick=quick, shard=shard))
    return code, out.getvalue()


def stub_pair(n=2):
    """Two stub case names, the first in shard 1 of n and the second in shard 2, found by their hash (so the cases hold whatever it gives)."""
    first = next("stub[%d]" % d for d in range(1000) if shard_of("stub[%d]" % d, n) == 1)
    second = next("stub[%d]" % d for d in range(1000) if shard_of("stub[%d]" % d, n) == 2)
    return first, second


def case_shards_partition_the_cases_and_the_plants():
    """#39: for N in 2..8 the N shards of the real table are a partition of its cases (their union is the whole table, no case in two), every
    planted defect is in exactly one shard (the shard of its first killer), and every killer of a shard's planted defects is one of its cases
    or listed as an outside killer of that defect."""
    cases = selftest_cases()
    whole = [n for n, _f in cases]
    expect(len(whole) == len(set(whole)), "a case name is used twice")
    expect(shard_of("stub", 6) == int(hashlib.sha256(b"stub").hexdigest(), 16) % 6 + 1, "the shard of a name is not its sha256 modulo N, plus 1")
    for n in range(2, 9):
        plans = [shard_plan(cases, PLANTS, i, n) for i in range(1, n + 1)]
        seen = [c for chosen, _p, _o in plans for c in chosen]
        expect(sorted(seen) == sorted(whole) and len(seen) == len(set(seen)),
               "N=%d: the shards hold %d case names (%d distinct) of %d" % (n, len(seen), len(set(seen)), len(whole)))
        picked = [ix for _c, p, _o in plans for ix in p]
        expect(sorted(picked) == list(range(len(PLANTS))), "N=%d: %d plant placements for %d planted defects" % (n, len(picked), len(PLANTS)))
        for i, (chosen, p, outside) in enumerate(plans, 1):
            expect(all(shard_of(c, n) == i for c in chosen), "N=%d: shard %d holds a case of another shard" % (n, i))
            for ix in p:
                pid, killers = PLANTS[ix][0], PLANTS[ix][4]
                expect(shard_of(killers[0], n) == i, "N=%d: planted %s is not in the shard of its first killer" % (n, pid))
                lost = [k for k in killers if k not in chosen and pid not in outside.get(k, ())]
                expect(not lost, "N=%d: a killer of planted %s is neither in shard %d nor an outside killer: %s" % (n, pid, i, lost))


def case_a_sharded_run_runs_each_plant_with_all_its_killers():
    """#39: under --shard a planted defect runs in the shard of its first killer with EVERY killer it names. One whose only killing killer sits
    in another shard is killed in its own shard; an outside killer is first run once, unplanted, in that shard: one that fails there makes the
    shard red (a plant "killed" by a case that fails anyway proves nothing), one that says it did not run is a killer that did not run and the
    shard prints no line for it, and one that says so under another name makes the shard red."""
    a, b = stub_pair()

    def broken():
        raise Fail("broken under the stub plant")

    def planted(cases):
        return lambda old, new, index: types.SimpleNamespace(selftest_cases=lambda: list(cases), run_case=run_case)
    plants = [("X-1", "w", "a", "b", (a, b))]
    fine = ((a, lambda: None), (b, lambda: None))
    b_kills = planted(((a, lambda: None), (b, broken)))
    code, text = wired(plants, fine, quick=False, shard=(1, 2), planted=b_kills)
    lines = text.splitlines()
    expect(code == 0 and "  planted X-1: w: killed" in lines and "  ok   " + a in lines and b not in text,
           "a plant killed only by its outside killer was not killed in its own shard: %d %r" % (code, text[-400:]))
    code, text = wired(plants, fine, quick=False, shard=(2, 2), planted=b_kills)
    expect(code == 0 and "X-1" not in text and "  ok   " + b in text.splitlines(), "the plant ran outside the shard of its first killer: %d %r" % (code, text[-400:]))
    code, text = wired(plants, ((a, lambda: None), (b, broken)), quick=False, shard=(1, 2), planted=b_kills)
    expect(code == 1 and "  FAIL %s -- a killer of planted X-1 failed unplanted in shard 1/2: failed: broken under the stub plant" % b in text.splitlines()
           and "planted X-1: w: killed" not in text, "an outside killer that fails unplanted did not make the shard red: %d %r" % (code, text[-400:]))
    n0 = len(sdrlib.NOT_RUN)
    try:
        quiet = lambda: sdrlib.posix_only("fifo", b) or sdrlib.windows_only("fifo", b)
        a_kills = planted(((a, broken), (b, quiet)))
        code, text = wired(plants, ((a, lambda: None), (b, quiet)), quick=False, shard=(1, 2), planted=a_kills)
        expect(code == 0 and "  planted X-1: w: killed" in text.splitlines() and b not in text and b not in {case for _f, case in sdrlib.NOT_RUN[n0:]},
               "an outside killer that did not run unplanted was not read as a killer that did not run: %d %r" % (code, text[-400:]))
        wrong = lambda: sdrlib.posix_only("fifo", "stub_another") or sdrlib.windows_only("fifo", "stub_another")
        code, text = wired(plants, ((a, lambda: None), (b, wrong)), quick=False, shard=(1, 2), planted=a_kills)
        expect(code == 1 and "  FAIL %s -- a killer of planted X-1 said NOT RUN wrongly unplanted in shard 1/2" % b in text.splitlines(),
               "an outside killer that said NOT RUN under another name passed: %d %r" % (code, text[-400:]))
    finally:
        del sdrlib.NOT_RUN[n0:]


def case_shard_refusals_are_exit_2():
    """#39: --shard takes I/N with integers 1 <= I <= N and 2 <= N <= 16, only with --selftest and never with --only; anything else is could not
    run (exit 2, one line naming the rule), before any case runs."""
    bad = (["--selftest", "--shard", "0/6"], ["--selftest", "--shard", "7/6"], ["--selftest", "--shard", "1/1"], ["--selftest", "--shard", "1/17"],
           ["--selftest", "--shard", "x"], ["--selftest", "--shard", "1/6/2"], ["--selftest", "--shard", "01/6"], ["--selftest", "--shard", "-1/6"],
           ["--selftest", "--shard", "1/6", "--only", "x"], ["--selftest", "--shard", "1/6", "--only", ""], ["--shard", "1/6"])
    for argv in bad:
        try:
            main(argv)
            got = None
        except sdrlib.SdrExit as exc:
            got = (exc.code, exc.message)
        expect(got is not None and got[0] == sdrlib.EXIT_CANNOT and "--shard" in got[1] and "\n" not in got[1], "%s gave %r" % (argv, got))
    expect(shard_arg("1/2") == (1, 2) and shard_arg("6/6") == (6, 6) and shard_arg("16/16") == (16, 16), "a valid --shard was refused")
    res = sdrlib.run(SELFTEST_FILE, ["--selftest", "--shard", "7/6"], timeout=120)
    expect(res.rc == 2 and "--shard" in res.out + res.err and "Traceback" not in res.err, "the process gave %r %r" % (res.rc, (res.out + res.err)[-300:]))


# ----- the plants ---------------------------------------------------------------------------------------------------

# (id, what is broken, text that occurs once above the marker, its replacement, the cases that must fail)
PLANTS = [
    ("W41-1", "the judged files are read with no root (the last component only)", "    f = load_files(fdir, os.path.abspath(root))\n", "    f = load_files(fdir, None)\n",
     (WINDOWS_FOLDER_CASE,)),
    ("W43-1", "a feature name Windows cannot create is read", "    if problem:\n        raise gate_cannot(\"windows-name: %s cannot be a feature directory", "    if False:\n        raise gate_cannot(\"windows-name: %s cannot be a feature directory",
     (WINDOWS_FEATURE_NAME,)),
    ("W43-2", "check and status take a feature name Windows cannot create", "    windows_name_refusal(feature)\n", "", (WINDOWS_FEATURE_NAME,)),
    ("W43-3", "hash takes a feature name Windows cannot create", "    windows_name_refusal(args.feature)\n", "", (WINDOWS_FEATURE_NAME,)),
    ("W-1", "walk.features is never read", "    features = walk_features(root, res)\n    if not features or feature not in features:\n", "    features = []\n    if not features or feature not in features:\n",
     ("scenario_walk_listed_no_line", "matrix_walk_main_lists_the_feature")),
    ("W-2", "m different from n passes", "    elif int(m.group(2)) != int(m.group(3)):\n", "    elif False:\n", ("scenario_walk_listed_m_not_n", "scenario_walk_listed_more_screenshots")),
    ("W-3", "a second **Walked** line passes", "    if len(lines) > 1:\n        raw.append((\"walk-missing\"", "    if False:\n        raw.append((\"walk-missing\"", ("scenario_walk_listed_two_lines",)),
    ("W-4", "zero scenarios pass", 'WALKED_RE = re.compile(r"^\\*\\*Walked\\*\\*: (\\S+) ([1-9]\\d*) scenarios, ([1-9]\\d*) screenshots$")',
     'WALKED_RE = re.compile(r"^\\*\\*Walked\\*\\*: (\\S+) (\\d+) scenarios, (\\d+) screenshots$")', ("scenario_walk_listed_malformed_zero", "scenario_walk_listed_malformed_leading_zero")),
    ("W-5", "the line is judged by its value only, so extra blanks and trailing text pass", "    m = WALKED_RE.match(lines[0])\n",
     '    m = re.match(r"^(\\S+) ([1-9]\\d*) scenarios, ([1-9]\\d*) screenshots", rep.values("Walked")[0])\n', ("scenario_walk_listed_malformed_two_spaces", "scenario_walk_listed_malformed_trailing_text")),
    ("W-6", "frozen mode reads the walk", 'WALK_MODES = ("branch", "parse-only")', 'WALK_MODES = ("branch", "parse-only", "frozen")', ("matrix_walk_frozen_keeps_its_verdict",)),
    ("W-7", "branch mode reads the checkout's copy", "        if res.mode == \"branch\":\n            cfg = sdrlib.config(root)\n", "        if False:\n            cfg = sdrlib.config(root)\n",
     ("matrix_walk_branch_cannot_unlist_itself", "matrix_walk_the_checkouts_list_is_not_read_in_branch_mode")),
    ("W-8", "a walk that is not an object with a list is read as no walk", "    if not isinstance(walk, dict) or not isinstance(walk.get(\"features\"), list):\n        raise WalkUnreadable(",
     "    if not isinstance(walk, dict) or not isinstance(walk.get(\"features\"), list):\n        return []\n        raise WalkUnreadable(", ("walk_config_that_cannot_be_read_is_exit_2", "matrix_walk_mains_config_unreadable_is_exit_2")),
    ("W-9", "the report's Walked line is not read (Walked is not a key)", "|Gate|Round|Walked)", "|Gate|Round)", ("scenario_walk_listed_line_passes",)),
    ("W-10", "a walk config that cannot be read is an exception status does not catch", "        raise WalkUnreadable(sdrlib.EXIT_CANNOT, \"cannot gate: %s %s cannot be read",
     "        raise sdrlib.Cannot(\"cannot gate: %s %s cannot be read", ("walk_config_that_cannot_be_read_is_exit_2",)),
    ("G-PD-198", "a box-less note about a ticked task is read as an open task (#36)", "    return [it for it in items if not (it[1] == \"open\" and it[2] in closed and _no_box_at_all(it[3]))]\n", "    return items\n",
     ("scenario_tasks_mention_quiet_order_notes", "scenario_tasks_mention_quiet_arrow", "tasks_open_names_the_line_it_reads_as_a_task")),
    ("G-PD-199", "a box-less line is a note whatever its id (#36)", "it[2] in closed and _no_box_at_all", "_no_box_at_all",
     ("scenario_tasks_form_no_box", "scenario_tasks_mention_open_no_done_line", "scenario_tasks_mention_open_done_only_in_a_fence")),
    ("G-PD-200", "a box after the id does not keep a note open (#36)", "    return not any(not (k == \"other\" and SPECKIT_TAG_RE.fullmatch(inner)) for k, inner in _boxes_in(masked))\n", "    return True\n",
     ("scenario_tasks_mention_open_mark_box_after_the_id", "scenario_tasks_mention_open_word_box_after_the_id", "scenario_tasks_mention_open_table_row_with_a_box")),
    ("G-PD-201", "a done line closes an id it only mentions (#36)", "        if head and head.group(1) == tid:\n", "        if b is not None:\n",
     ("scenario_tasks_mention_open_done_line_not_led_by_the_id",)),
    ("G-PD-204", "a done line inside a closed comment closes an id (#36)", "    for _n, kind, tid, ln in items:\n        b = box(ln)",
     "    for _n, kind, tid, ln in items + [(n, *(task_item(p) or (None, None)), p) for n, p in hidden_pieces(text)]:\n        b = box(ln)",
     ("scenario_tasks_mention_open_done_only_in_a_comment",)),
    ("G-PD-205", "the done ids are read from raw lines with comments kept (#36)", "    for _n, kind, tid, ln in items:\n        b = box(ln)",
     "    for _n, kind, tid, ln in [(n, *(task_item(p) or (None, None)), p) for n, p in visible(text, False)]:\n        b = box(ln)",
     ("scenario_tasks_mention_open_done_only_in_a_comment",)),
    ("G-PD-206", "a box inside a code span keeps a note open (#36)", "    masked = CODE_SPAN_RE.sub(lambda m: \" \" * len(m.group()), line)\n    if INPUT_OPEN_RE.search(masked):",
     "    masked = line\n    if INPUT_OPEN_RE.search(masked):", ("scenario_tasks_mention_quiet_code_span_box",)),
    ("G-PD-207", "a checked HTML checkbox at the head of an item is done (5.0.1)", '        return "open", rest[tag.end():]  # an HTML checkbox is never done',
     '        return ("done" if re.search(r"\\bchecked\\b", tag.group(), re.I) else "open"), rest[tag.end():]  # an HTML checkbox is never done',
     ("scenario_tasks_input_open_checked", "scenario_checklist_input_open_checked", "scenario_tasks_checked_input_is_open")),
    ("G-PD-208", "a checked HTML checkbox later in the line is done (5.0.1)", '            out.append(("open", tag.group()))\n',
     '            out.append(("done" if re.search(r"\\bchecked\\b", tag.group(), re.I) else "open", tag.group()))\n',
     ("scenario_tasks_input_open_after_a_box_checked", "scenario_tasks_input_open_in_a_table_row")),
    ("G-PD-221", "a note that holds an <input> tag is dropped as box-less (#36)", "    if INPUT_OPEN_RE.search(masked):\n        return False\n", "",
     ("scenario_tasks_mention_open_unread_input_after_the_id", "scenario_tasks_mention_open_split_input_after_the_id")),
    ("G-PD-222", "only a dash item can carry a box", "    m = LIST_RE.match(line)\n    if not m:\n        return None\n    rest = line[m.end():]\n",
     "    m = LIST_RE.match(line) if line.lstrip()[:1] == \"-\" else None\n    if not m:\n        return None\n    rest = line[m.end():]\n", ("tasks_checked_forms_with_ids_are_counted",)),
    ("G-PD-217", "an id is closed by a head box of any kind, not only a done item (#36 review 5)", '        b = box(ln) if kind == "done" and tid is not None else None\n',
     '        b = box(ln) if tid is not None else None\n', ("tasks_mention_boxed_lines_stay_counted",)),
    ("G-PD-218", "the checklist reader takes the tasks note exception (#36 review 5)", '    return [(n, ln.strip()) for n, kind, _tid, ln in task_items(text) if kind != "done"]\n',
     '    return [(n, ln.strip()) for n, kind, _tid, ln in task_entries(text) if kind != "done"]\n', ("scenario_checklist_has_no_note_exception",)),
    ("G-PD-219", "the refusal names a note it dropped (#36 review 5)", "for n, kind, tid, ln in task_entries(text) if tid is not None and kind != \"done\"]",
     "for n, kind, tid, ln in task_items(text) if tid is not None and kind != \"done\"]", ("tasks_mention_boxed_lines_stay_counted",)),
    ("G-PD-220", "task_lines counts the notes (#36 review 5)", "    return [ln for _n, _k, tid, ln in task_entries(text) if tid is not None]\n",
     "    return [ln for _n, _k, tid, ln in task_items(text) if tid is not None]\n", ("tasks_mention_boxed_lines_stay_counted",)),
    ("G-PD-202", "Spec Kit's task tags are read as boxes (#36)", 'SPECKIT_TAG_RE = re.compile(r"P|US[0-9]+")', 'SPECKIT_TAG_RE = re.compile(r"(?!)")',
     ("scenario_tasks_mention_quiet_order_notes",)),
    ("G-PD-203", "every bracket group is read as a Spec Kit tag (#36)", 'SPECKIT_TAG_RE = re.compile(r"P|US[0-9]+")', 'SPECKIT_TAG_RE = re.compile(r".*")',
     ("scenario_tasks_mention_open_word_box_after_the_id",)),
    ("G-PD-197", "a tasks-open refusal names the ids and not the lines it read as open tasks", '    return " (%s)" % "; ".join(where[:limit]) if where else ""\n', '    return ""\n',
     ("tasks_open_names_the_line_it_reads_as_a_task",)),
    ("G-PD-1", "tasks-open counts fenced example lines", "    for n, _ln, kept in walked[0]:\n        if kept is None:\n            continue\n        t = task_item(kept)\n",
     "    for n, kept in enumerate(text.splitlines(), 1):\n        t = task_item(kept)\n", ("a_fenced_task_example_is_not_counted", "scenario_tasks_fenced_example")),
    ("G-PD-142", "a task id with no box is not a task", "        m = LEAD_ID_RE.match(line[lead.end():])  # the unmasked line: a backticked id is still an id\n        if m:\n", "        m = LEAD_ID_RE.match(line[lead.end():])\n        if False:\n",
     ("scenario_tasks_form_no_box", "scenario_tasks_form_emphasised_id", "scenario_tasks_form_backtick_id", "scenario_tasks_form_numbered_no_box", "scenario_tasks_form_li_no_box")),
    ("G-PD-181", "a blank box followed by a colon, a parenthesis or a bracket is a link", '    return after[:1] in ("(", "[", ":") and inner.strip() != ""\n', '    return after[:1] in ("(", "[", ":")\n',
     ("scenario_tasks_c1_blank_box_colon", "scenario_tasks_c1_blank_box_paren", "scenario_tasks_c1_blank_box_ref", "scenario_checklist_c1_blank_box_colon", "scenario_tasks_c1_bold_blank_box")),
    ("G-PD-194", "a colon after a non-blank box is not a reference", '    return after[:1] in ("(", "[", ":") and inner.strip() != ""\n', '    return after[:1] in ("(", "[") and inner.strip() != ""\n', ("scenario_tasks_c1_quiet_link_to_a_reference",)),
    ("G-PD-195", "frozen mode names main as refs/heads/main whatever the project's main is", '        mref = opts.main if opts.main and opts.main.startswith("refs/") else "refs/heads/" + (opts.main or kernel(sdrlib.main_branch, root))\n', '        mref = "refs/heads/main"\n', ("matrix_40_a_project_whose_main_is_master_is_judged_in_frozen_mode",)),
    ("G-PD-183", "an id wrapped in emphasis with an underscore is not an id", '(?!-|_?[^\\W_])")', '(?![\\w-])")', ("scenario_tasks_c1_underscored_id",)),
    ("G-PD-184", "an id inside a link bracket or a parenthesis is not an id", 'LEAD_ID_RE = re.compile(r"[*_`~ \\t\\[\\(\\uff3b<]*(T', 'LEAD_ID_RE = re.compile(r"[*_`~ \\t]*(T', ("scenario_tasks_c1_link_id", "scenario_tasks_c1_paren_id", "scenario_tasks_c1_angle_id")),
    ("G-PD-185", "an id with an underscore and letters after it is an id", '(?!-|_?[^\\W_])")', '(?!-|[^\\W_])")', ("scenario_tasks_c1_underscored_id", "scenario_tasks_c1_quiet_id_with_a_suffix")),
    ("G-PD-186", "a mark box wrapped in emphasis before the id is not read", "        d = DECORATED_BOX_ID_RE.match(body)\n        if d and (", "        d = DECORATED_BOX_ID_RE.match(body)\n        if False and (", ("scenario_tasks_c1_bold_mark_box",)),
    ("G-PD-187", "a done box wrapped in emphasis is read as open", 'and d.group(1).strip() not in "xX")):', ')):', ("scenario_tasks_c1_quiet_done_bold_box",)),
    ("G-PD-196", "a table row headed by a task id with no box is not read", "        if head and not boxes:\n", "        if False:\n", ("scenario_tasks_c1_table_id_head_no_box", "scenario_tasks_c1_table_bold_id_head_no_box")),
    ("G-PD-188", "only the first cell of a row may hold the id", "        m = next((x for x in (LEAD_ID_RE.match(c) for c in cells) if x), None)", "        m = LEAD_ID_RE.match(cells[0]) if cells else None", ("scenario_tasks_c1_table_id_second_cell",)),
    ("G-PD-189", "a comment opened on a task line and left open on it does not make it open", '            out.append((n, "open" if n in unclosed and t[0] == "done" else t[0], t[1], kept))', "            out.append((n, t[0], t[1], kept))",
     ("scenario_tasks_c1_comment_opened_on_a_done_line", "scenario_checklist_c1_comment_opened_on_a_done_item")),
    ("G-PD-190", "a comment closed on its own line makes the task open", "        if inside and opened:\n            unclosed.append(n)", "        if opened:\n            unclosed.append(n)", ("scenario_tasks_c1_comment_closed_on_its_line_stays_done",)),
    ("G-PD-191", "the walk never says which line opened a comment", "        if inside and opened:\n            unclosed.append(n)", "        if False:\n            unclosed.append(n)", ("scenario_tasks_c1_comment_opened_on_a_done_line",)),
    ("G-PD-192", "frozen mode accepts a tag spelled like hex as Head or Base", "            if isinstance(tok, str) and HEX_RE.fullmatch(tok) and not is_commit_name(root, tok):\n", "            if False:\n", ("matrix_39_frozen_mode_reads_a_commits_own_name_for_base_and_head",)),
    ("G-PD-143", "a box in the middle of a list item is ignored", "        if any(k == \"open\" for k, _i in found):\n", "        if False:\n", ("scenario_tasks_form_bold_box", "scenario_checklist_form_bold_box", "scenario_checklist_form_box_after_id")),
    ("G-PD-144", "a table row with a box is not a task", "        if m and any(k != \"done\" for k, _i in boxes):\n", "        if False:\n", ("scenario_tasks_form_table_row", "scenario_tasks_form_table_row_other")),
    ("G-PD-145", "a lone CR does not end a line", "LONE_CR_RE.sub(\"\\n\", text)", "text", ("scenario_tasks_form_lone_cr", "scenario_tasks_form_lone_cr_alone", "scenario_checklist_form_lone_cr", "scenario_tasks_form_lone_cr_in_report")),
    ("G-PD-146", "a word box or a symbol box of a checklist is not open", "    return [(n, ln.strip()) for n, kind, _tid, ln in task_items(text) if kind != \"done\"]\n", "    return [(n, ln.strip()) for n, kind, _tid, ln in task_items(text) if kind in (\"open\", \"mark\")]\n", ("scenario_checklist_form_word_box", "scenario_checklist_form_symbol_box", "scenario_checklist_form_na_box")),
    ("G-PD-147", "a box that is not at the head turns a done task into an open one", "        if b[0] == \"done\" and not any(k == \"open\" for k, _i in later):\n", "        if b[0] == \"done\":\n", ("scenario_tasks_form_done_box_then_open_box",)),
    ("G-PD-148", "a footnote in a list item is a box", "        elif len(inner) <= 3:\n            out.append((\"mark\"", "        elif len(inner) <= 3 and False:\n            out.append((\"mark\"", ("scenario_tasks_form_table_row_other_second_cell",)),
    ("G-PD-149", "a symbolic link is read", "    links = symlinks_below(root, fdir)\n", "    links = []\n", ("a_symbolic_link_is_never_followed",)),
    ("G-PD-150", "a link as the report is read through by status", "    if sdrlib.is_link(path):\n        raise Unreadable", "    if False:\n        raise Unreadable", ("a_symbolic_link_is_never_followed",)),
    ("G-PD-151", "the size bound is 400 MiB", "MAX_BYTES = 4 * 1024 * 1024", "MAX_BYTES = 400 * 1024 * 1024", ("a_file_over_the_size_bound_is_exit_2",)),
    ("G-PD-152", "a Head on a side branch or main's own commit passes", "        if not inside or not from_base or full == mb:\n", "        if False:\n", ("matrix_35_the_reports_head_must_be_the_branchs_own_code_commit",)),
    ("G-PD-153", "a Head older than a code change passes", "        elif b.code == \"fresh\" and kernel(sdrlib.code_hash, root, full, tip) != sdrlib.EMPTY:\n", "        elif False:\n", ("matrix_35_the_reports_head_must_be_the_branchs_own_code_commit",)),
    ("G-PD-154", "a Head that is main's own commit is read as in range", "        if not inside or not from_base or full == mb:\n", "        if not inside or not from_base:\n", ("matrix_35_the_reports_head_must_be_the_branchs_own_code_commit",)),
    ("G-PD-155", "an ancestor test of the merge base is dropped", "        if not inside or not from_base or full == mb:\n", "        if not inside or full == mb:\n", ("matrix_35_the_reports_head_must_be_the_branchs_own_code_commit",)),
    ("G-PD-156", "a Head that is not an ancestor of the tip is accepted", "        if not inside or not from_base or full == mb:\n", "        if not from_base or full == mb:\n", ("matrix_35_the_reports_head_must_be_the_branchs_own_code_commit",)),
    ("G-PD-157", "--main is not compared with the configured main", "        if named != configured:\n            raw.append((\"main-not-configured\"", "        if named == configured + \"\\0\":\n            raw.append((\"main-not-configured\"", ("matrix_24_main_may_only_restate_the_configured_main_branch",)),
    ("G-PD-158", "the guarded main is kept after the refusal", "            opts = Opts(opts.parse_only, None, opts.survivors, opts.require_faults, opts.tier)\n", "            pass\n", ("matrix_24_main_may_only_restate_the_configured_main_branch",)),
    ("G-T-1", "the tier is never read (a Faults row is required only by --require-faults)", "    required = opts.require_faults or (tier in FAULT_TIERS and res.mode in TIER_MODES)\n", "    required = opts.require_faults\n",
     ("scenario_tier_a_no_faults", "scenario_tier_b_no_faults")),
    ("G-T-2", "tier B owes no Faults table", 'FAULT_TIERS = ("A", "B")', 'FAULT_TIERS = ("A",)', ("scenario_tier_b_no_faults",)),
    ("G-T-3", "the lowest tier of the sources wins", "max(found, key=", "min(found, key=", ("matrix_tier_branch_cannot_lower",)),
    ("G-T-4", "frozen mode reads the tier", 'TIER_MODES = ("branch", "parse-only")', 'TIER_MODES = ("branch", "parse-only", "frozen")', ("matrix_tier_frozen_keeps_its_verdict", "matrix_tier_a_self_verified_frozen_keeps_its_verdict")),
    ("G-T-5", "a waived row beside a killed row passes", 'if r["killed"] == "waived" and len(rows) == 1 and not placeholder(r["fault"]):', 'if r["killed"] == "waived" and not placeholder(r["fault"]):', ("scenario_tier_a_waived_beside_killed",)),
    ("G-T-6", "a lone waived row is a survivor", 'if r["killed"] == "waived" and len(rows) == 1 and not placeholder(r["fault"]):', "if False:", ("scenario_tier_a_waived_alone",)),
    ("G-T-7", "--tier overrides the roadmap's tier instead of raising it", '            found.append((opts.tier, "--tier %s" % opts.tier))\n', '            found = [(opts.tier, "--tier %s" % opts.tier)]\n', ("matrix_tier_flag_cannot_lower",)),
    ("G-T-8", "main's committed roadmap is not read", '            sources.insert(0, ("main\'s", roadmap_at_main(root)))\n', "            pass\n", ("matrix_tier_branch_cannot_lower", "matrix_tier_branch_cannot_drop_a_section_file")),
    ("G-T-8b", "main reads only docs/ROADMAP.md", 'if not rel.startswith("docs/") or not is_roadmap_name(rel[len("docs/"):]):', 'if rel != "docs/ROADMAP.md":', ("matrix_tier_branch_cannot_drop_a_section_file",)),
    ("G-T-8c", "a main roadmap entry that is not a file is skipped", '        if kind != "blob" or mode not in ("100644", "100755"):\n            raise sdrlib.Cannot(', '        if kind != "blob" or mode not in ("100644", "100755"):\n            continue\n            raise sdrlib.Cannot(',
     ("matrix_tier_main_roadmap_not_a_file_is_exit_2",)),
    ("G-T-9", "a waived row with no reason passes", 'len(rows) == 1 and not placeholder(r["fault"]):', "len(rows) == 1:", ("scenario_tier_a_waived_no_reason",)),
    ("G-T-9b", "a placeholder-word waived row skips --survivors minor", '            if opts.survivors == "minor" and fault_named_by_minor(r, rep.findings):\n',
     '            if opts.survivors == "minor" and fault_named_by_minor(r, rep.findings) and not (r["killed"] == "waived" and placeholder(r["fault"])):\n', ("scenario_tier_a_waived_placeholder_word_minor",)),
    ("G-T-9c", "a placeholder waived row's detail says nothing of why", '    if lone and r["killed"] == "waived" and placeholder(r["fault"]):\n        m = PLACEHOLDER_HEAD_RE', '    if False:\n        m = PLACEHOLDER_HEAD_RE',
     ("a_placeholder_waived_row_says_why",)),
    ("G-T-16", "a placeholder waived row beside another row gets the lone row's detail", '    if lone and r["killed"] == "waived" and placeholder(r["fault"]):\n', '    if r["killed"] == "waived" and placeholder(r["fault"]):\n',
     ("a_placeholder_waived_row_beside_another_row_gets_the_plain_detail",)),
    ("G-T-17", "the placeholder-word detail is so long that clean() cuts the --survivors minor hint after it", '"a waived row\'s Fault gives no reason: it opens with a placeholder word (%s)"',
     '"a waived row\'s Fault must say why nothing could be mutated, and it opens with a placeholder word (%s)"', ("a_placeholder_waived_row_says_why",)),
    ("G-T-10", "an unreadable roadmap reads as no tier", '        raise TierUnreadable(sdrlib.EXIT_CANNOT, "cannot gate: the risk tier', '        return [], False\n        raise TierUnreadable(sdrlib.EXIT_CANNOT, "cannot gate: the risk tier',
     ("matrix_tier_roadmap_unreadable_is_exit_2",)),
    ("G-T-13", "the tier-unknown warning never prints", "        if any_file and not named:\n", "        if False:\n", ("matrix_tier_unknown_warns",)),
    ("G-T-14", "cmd_check drops --tier", "Opts(args.parse_only, args.main, args.survivors, args.require_faults, args.tier))\n    out, err", "Opts(args.parse_only, args.main, args.survivors, args.require_faults))\n    out, err",
     ("cli_tier_flag_reaches_check",)),
    ("G-T-15", "a tier-read failure is raised as sdrlib.Cannot, which status_of does not catch", '        raise TierUnreadable(sdrlib.EXIT_CANNOT, "cannot gate: the risk tier', '        raise sdrlib.Cannot("cannot gate: the risk tier',
     ("matrix_tier_status_unreadable_roadmap_is_exit_2_never_done",)),
    ("G-T-11", "a self-verified report is accepted at tier A", 'INDEPENDENT_TIERS = ("A",)', "INDEPENDENT_TIERS = ()",
     ("scenario_tier_a_self_verified", "scenario_tier_a_self_verified_bare", "matrix_tier_a_self_verified_refused_in_branch_mode")),
    ("G-T-18", "the self-verified rule reads only the checkout's tier", "    if tier in INDEPENDENT_TIERS and res.mode in TIER_MODES and word",
     '    if (opts.tier or next((t for t, o in (found if res.mode in TIER_MODES else []) if not o.startswith("main")), None)) in INDEPENDENT_TIERS and res.mode in TIER_MODES and word',
     ("matrix_tier_a_self_verified_branch_cannot_lower",)),
    ("G-T-12", "a self-verified report is refused at tier B", 'INDEPENDENT_TIERS = ("A",)', 'INDEPENDENT_TIERS = ("A", "B")', ("scenario_tier_b_self_verified",)),
    ("G-PD-2", "zero task lines passes", "        if res.tasks_total == 0:\n", "        if False:\n", ("scenario_tasks_empty",)),
    ("G-PD-3a", "the marker regex is case-sensitive", 'MARKER_RE = re.compile(r"\\[NEEDS\\s+CLARIFICATION", re.I)', 'MARKER_RE = re.compile(r"\\[NEEDS\\s+CLARIFICATION")', ("scenario_markers_plan",)),
    ("G-PD-3b", "markers are looked for in spec.md only", 'for n, t in (("spec.md", f.spec), ("plan.md", f.plan)) if t is not None for m in find_markers(t)]',
     'for n, t in (("spec.md", f.spec),) if t is not None for m in find_markers(t)]', ("scenario_markers_plan",)),
    ("G-PD-4", "the first Verdict line is used when there are two", '    if len(values) > 1:\n        return "duplicate"\n', "    if False:\n        return 'duplicate'\n", ("scenario_verdict_duplicate",)),
    ("G-PD-5", "FAIL is not refused", '    elif res.verdict == "fail":\n', "    elif False:\n", ("scenario_verdict_fail_rows_hold",)),
    ("G-PD-6", "[PASS | FAIL] is read as PASS", '        return "unfilled"\n', '        return "pass"\n', ("scenario_template_unfilled", "scenario_verdict_choices_offered")),
    ("G-PD-7", "a translated or unknown verdict value is read as PASS", '    return "invalid"\n', '    return "pass"\n', ("scenario_value_mark_drifted", "scenario_value_translated_word")),
    ("G-PD-8", "a fenced pasted template is read as data", "    lines = [ln for _n, ln in visible(text)]\n", "    lines = text.splitlines()\n", ("scenario_verdict_in_fence",)),
    ("G-PD-9", "an unterminated fence is ignored", "    rep.fence_open = open_fence(text)\n", "    rep.fence_open = False\n", ("scenario_fence_open",)),
    ("G-PD-10", "an evidence cell without path.ext:NN passes", '        if not citations(r["evidence"]):\n', "        if False:\n", ("scenario_evidence_none", "scenario_evidence_row_uncited")),
    ("G-PD-11", "a requirement with no row passes", "    if missing:\n", "    if False:\n", ("scenario_fr_without_row",)),
    ("G-PD-12", "Holds = no passes", '        if r["holds"] != "yes":\n', "        if False:\n", ("scenario_green_verdict_red_row", "scenario_holds_capitalised")),
    ("G-PD-13", "an empty or - Test cell passes", '        if r["test"].lower() in PLACEHOLDER_TESTS or PLACEHOLDER_HEAD_RE.match(r["test"]):\n', "        if False:\n", ("scenario_test_missing",)),
    ("G-PD-14", "a no row needs no finding", "            if not named:\n", "            if False:\n", ("scenario_verdict_fail_and_row",)),
    ("G-PD-15", "an open blocker finding passes", '            if r["severity"] == "minor":\n', "            if True:\n", ("scenario_finding_open_blocker",)),
    ("G-PD-16a", "a survived fault passes", '        if r["killed"] != "yes":\n', "        if False:\n", ("scenario_fault_survived",)),
    ("G-PD-16b", "--survivors minor hides the note too", '            if opts.survivors == "minor" and fault_named_by_minor(r, rep.findings):\n                warn(res, "fault-survived", "%s (Killed %r)" % (r["fault"], r["killed"]))\n',
     '            if opts.survivors == "minor" and fault_named_by_minor(r, rep.findings):\n                pass\n', ("scenario_fault_survived_minor",)),
    ("G-PD-16c", "the default refuses nothing either (minor is the default)", '            if opts.survivors == "minor" and fault_named_by_minor(r, rep.findings):\n', "            if True:\n", ("scenario_fault_survived",)),
    ("G-PD-17a", "a missing Gate line passes", '    gs = rep.values("Gate")\n    if len(gs) != 1:\n', '    gs = rep.values("Gate") or ["`true` exit 0"]\n    if len(gs) != 1:\n', ("scenario_no_gate_line",)),
    ("G-PD-17b", "a Gate exit other than 0 passes", "        elif int(m.group(2)) != 0:\n", "        elif False:\n", ("scenario_gate_exit_nonzero",)),
    ("G-PD-18", "a receipt that disagrees passes", "    if bad:\n        raw.append((\"receipt-disagrees\"", "    if False:\n        raw.append((\"receipt-disagrees\"", ("scenario_receipt_command", "scenario_receipt_hash", "scenario_receipt_not_pass", "matrix_14_receipt_disagrees")),
    ("G-PD-19", "only the first refusal is listed", "    for key in sorted(by_key, key=order.index):\n", "    for key in sorted(by_key, key=order.index)[:1]:\n", ("every_refusal_is_listed_not_only_the_first",)),
    ("G-PD-20", "an unreadable file is a refusal instead of exit 2", '        raise Unreadable(sdrlib.EXIT_CANNOT, "cannot gate: %s is not UTF-8 text" % clean(path))\n', "        return ''\n", ("exit_2_cases",)),
    ("G-PD-21", "a missing specs/ is not exit 2", '    if not os.path.isdir(root) or not os.path.isdir(specs):\n        raise gate_cannot("no specs/ directory under %s" % root)\n', "    pass\n", ("exit_2_cases",)),
    ("G-PD-22", "stale is not detected after a code edit", '    elif b.code == "stale":\n', "    elif False:\n", ("matrix_2_code_edited_after_verification_is_stale",)),
    ("G-PD-23", "a docs-only commit makes the report stale", "rep.head if rep else None, opts.main)", "rep.head if rep else None, opts.main, ())", ("matrix_3_docs_only_commit_is_free",)),
    ("G-PD-24", "frozen mode is judged as branch mode (evidence and dirty tree on main)", '    branch = b.mode == "branch"\n', "    branch = True\n",
     ("matrix_6_a_later_feature_edits_the_same_file_on_main_passes", "matrix_12_dirty_tree_is_refused_on_the_branch_and_ignored_on_main")),
    ("G-PD-25", "a binding warning becomes a stale refusal", '            warn(res, "binding", w)\n', '            raw.append(("stale", w))\n', ("matrix_5_rebased_then_merged_is_refused_on_main_and_on_the_branch_until_it_is_verified_again",)),
    ("G-PD-26", "a tampered hash on main passes", '    elif b.code == "frozen-mismatch":\n', "    elif False:\n", ("matrix_8_tampered_hash_on_main_is_hash_mismatch",)),
    ("G-PD-27a", "a Closed sha that is not an ancestor passes", "        if anc is False:\n", "        if False:\n", ("matrix_9_closed_sha_not_an_ancestor",)),
    ("G-PD-27b", "a Closed word that looks hex counts", '            if head is not None:\n                raw.append(("closed-unknown"', '            if False:\n                raw.append(("closed-unknown"', ("matrix_10_closed_word_that_looks_hex_is_unknown",)),
    ("G-PD-28", "a dangling citation passes in branch mode", "        for d in dangling_citations(root, head, rep):\n", "        for d in []:\n", ("matrix_11_evidence_dangling",)),
    ("G-PD-29", "a dirty tree passes in branch mode", "        if dirty:\n", "        if False:\n", ("matrix_12_dirty_tree_is_refused_on_the_branch_and_ignored_on_main",)),
    ("G-PD-30a", "an empty verified change passes", '    if b.code == "nothing-to-verify":\n', "    if False:\n", ("matrix_13_nothing_to_verify",)),
    ("G-PD-30b", "the unfilled template exits 0", "        return 1 if self.refusals else 0\n", "        return 0\n", ("unfilled_template_exits_1",)),
    ("G-PD-60", "a key listed in WARN_ONLY still refuses", "        if key in WARN_ONLY:\n", "        if False:\n", ("warn_only_turns_a_refusal_into_a_warning",)),
    ("G-PD-61", "tasks-no-tests is a grep for the word test", "    return bool(words) and bool(TEST_WORD_RE.search(body)) and words[0].lower() not in RUN_VERBS\n",
     "    return bool(TEST_WORD_RE.search(body))\n", ("tasks_no_tests_warning",)),
    ("G-PD-62", "tasks-no-tests never fires", "        if lines and not any(writes_a_test(ln) for ln in lines):\n", "        if False:\n", ("tasks_no_tests_warning",)),
    ("G-PD-63", "the JSON warnings are not strings", '"warnings": ["%s: %s" % w for w in res.warnings],', '"warnings": res.warnings,', ("json_shape",)),
    ("G-PD-64", "two numbered directories for one feature are accepted", "    if len(found) > 1:\n", "    if False:\n", ("feature_dir_numbered_two_matches_is_exit_2",)),
    ("G-PD-66", "no install is gated", '        elif not os.path.isdir(os.path.join(root, ".specify")):\n', "        elif False:\n", ("matrix_16_no_install_is_exit_2",)),
    ("G-PD-67", "hash on main prints empty and exits 0", '    if h == sdrlib.EMPTY:\n        say("empty", sys.stderr)\n', '    if False:\n        say("empty", sys.stderr)\n', ("matrix_19_hash_prints_the_reports_hash_and_main_is_empty",)),
    ("G-PD-68", "a refusal beats a task count in status (done instead of refused)", '        state = ("built-unverified" if offline else "done") if res.exit == 0 else "refused"\n', '        state = "done"\n', ("status_states",)),
    ("G-PD-69", "building reads as tasked", '        state = "building"\n', '        state = "tasked"\n', ("status_states",)),
    ("G-PD-70", "an unreadable report is not reported", '            out["report"] = "unreadable"\n', '            out["report"] = "fail"\n', ("status_states",)),
    ("G-PD-71", "the corpus runner ignores a flipped row", '                   for k in ("exit", "keys", "warnings") if got[k] != want[k]]', '                   for k in ("exit", "keys", "warnings") if False]', ("corpus_runner_fails_a_flipped_row",)),
    ("G-PD-72", "a control character reaches the output", '    s = CTRL_RE.sub("?", str(text))', "    s = str(text)", ("output_is_clean", CLEAN_TWIN)),
    ("G-PD-80", "a vanished verified commit passes in frozen mode", '    elif b.code == "frozen-unverifiable":\n', "    elif False:\n", ("matrix_21_a_squash_merge_is_refused_and_no_receipt_can_vouch_for_it", "matrix_22_a_hand_written_report_on_main_is_not_done")),
    ("G-PD-81", "an agreeing receipt vouches for vanished commits", '    elif b.code == "frozen-unverifiable":\n', '    elif b.code == "frozen-unverifiable" and res.receipt != "agrees":\n', ("matrix_21_a_squash_merge_is_refused_and_no_receipt_can_vouch_for_it",)),
    ("G-PD-82", "an unclosed comment in the report is ignored", "    rep.comment_open = open_comment(text)\n", "    rep.comment_open = False\n", ("scenario_comment_open_report", "scenario_comment_open_report_fault")),
    ("G-PD-83", "an unclosed comment in a Spec Kit file is ignored", "        if text is not None and open_comment(text):\n", "        if False:\n",
     ("scenario_comment_open_spec", "scenario_comment_open_plan", "scenario_comment_open_tasks", "scenario_comment_open_checklist", "scenario_comment_open_review_checklist")),
    ("G-PD-84", "an unchecked box the grammar does not read is silence", "        strays = stray_boxes(f.tasks)\n", "        strays = []\n", ("scenario_tasks_box_star", "scenario_tasks_box_no_id", "scenario_tasks_box_two_spaces", "scenario_tasks_box_quoted")),
    ("G-PD-85", "a checklist item is only the one list form", '    return [(n, ln.strip()) for n, kind, _tid, ln in task_items(text) if kind != "done"]\n',
     '    return [(n, ln.strip()) for n, kind, _tid, ln in task_items(text) if kind == "open" and ln.lstrip().startswith("- ")]\n',
     ("scenario_checklist_box_star", "scenario_checklist_box_numbered", "scenario_checklist_box_two_spaces", "scenario_checklist_box_dash", "scenario_checklist_box_li_box")),
    ("G-PD-86", "a task inside a comment counts", "    for n, _ln, kept in walked[0]:\n        if kept is None:\n            continue\n        t = task_item(kept)\n", "    for n, kept, _k in walked[0]:\n        t = task_item(kept)\n", ("scenario_task_in_closed_comment",)),
    ("G-PD-87", "a second Criteria, Faults or Findings section or table is ignored", "        if sections > 1 or tables > 1:\n", "        if False:\n",
     ("scenario_duplicate_criteria_section", "scenario_duplicate_criteria_table", "scenario_duplicate_findings_table", "scenario_duplicate_faults_section")),
    ("G-PD-88", "a second table in one section is ignored", "        if sections > 1 or tables > 1:\n", "        if sections > 1:\n", ("scenario_duplicate_criteria_table", "scenario_duplicate_findings_table")),
    ("G-PD-89", "a report filed under another feature passes", "    if rep.title != feature:\n", "    if False:\n", ("scenario_report_other_feature", "scenario_report_no_title")),
    ("G-PD-90", "a placeholder word in Test passes", '"none", "n/a", "na", "tbd", "todo", "manual", "x", "?"))', "))",
     ("scenario_test_placeholder_none", "scenario_test_placeholder_na", "scenario_test_placeholder_tbd", "scenario_test_placeholder_manual", "scenario_test_placeholder_x")),
    ("G-PD-91", "a Closed value that starts like hex and goes on counts as hex", '        elif not HEX_RE.fullmatch(r["closed"]):\n', '        elif not HEX_RE.match(r["closed"]):\n', ("scenario_closed_hex_with_suffix",)),
    ("G-PD-92", "a tag that looks like hex is a Closed commit", "    return bool(full) and full.startswith(token)\n", "    return True\n", ("matrix_23_a_tag_that_looks_like_hex_is_not_a_closed_commit",)),
    ("G-PD-93", "an escaped pipe splits its cell", '    lines = [ln.replace("\\\\|", PIPE) for ln in lines]\n', "    lines = list(lines)\n", ("scenario_cell_escaped_pipe",)),
    ("G-PD-94", "a note after the Gate exit refuses", r"""exit[ \t]+(0|[1-9][0-9]{0,3})(?:[ \t]+\(([0-9][^()]*)\))?$")""", r"""exit[ \t]+(0|[1-9][0-9]{0,3})$")""", ("scenario_gate_trailing_note",)),
    ("G-PD-95", "the Gate exit and the cited line numbers are not bounded", "(0|[1-9][0-9]{0,3})(?:", "(0|[1-9][0-9]*)(?:", ("huge_numbers_are_a_refusal_never_a_traceback",)),
    ("G-PD-96", "the cited line numbers are not bounded", "([1-9][0-9]{0,8})(?:-([1-9][0-9]{0,8}))?", "([1-9][0-9]*)(?:-([1-9][0-9]*))?", ("huge_numbers_are_a_refusal_never_a_traceback",)),
    ("G-PD-97", "two spaces in the clarification marker hide it", r'MARKER_RE = re.compile(r"\[NEEDS\s+CLARIFICATION", re.I)', r'MARKER_RE = re.compile(r"\[NEEDS CLARIFICATION", re.I)', ("scenario_markers_two_spaces",)),
    ("G-PD-98", "a FIFO or a device is read", "        if not stat.S_ISREG(os.fstat(fd).st_mode):\n", "        if False:\n", ("a_fifo_or_a_device_is_exit_2_not_a_hang",)),
    ("G-PD-99", "the size bound is not enforced", "    if len(data) > MAX_BYTES:\n", "    if False:\n", ("a_file_over_the_size_bound_is_exit_2",)),
    ("G-PD-100", "a project with no git is gated as parse-only", '            raise gate_cannot("%s is not a git repository: nothing binds the report to code (pass --parse-only to read the files alone)%s" % (root, sdrlib.repository_refusal(root)))\n', "            pass\n",
     ("matrix_15_no_git_is_exit_2_unless_parse_only_is_asked_for",)),
    ("G-PD-101", "status says done for a project with no git", '        state = ("built-unverified" if offline else "done") if res.exit == 0 else "refused"\n', '        state = "done" if res.exit == 0 else "refused"\n',
     ("status_of_a_project_with_no_git_is_never_done",)),
    ("G-PD-102", "--main may name the feature branch", "        if named != configured:\n            raw.append((\"main-not-configured\"", "        if False:\n            raw.append((\"main-not-configured\"", ("matrix_24_main_may_only_restate_the_configured_main_branch",)),
    ("G-PD-103", "Auto-decided lines are not counted", "    return sum(1 for ln in plain_lines(text) if AUTO_RE.match(ln))\n", "    return 0\n", ("auto_decided_is_counted_and_printed",)),
    ("G-PD-104", "Auto-decided is not printed", '        out.append("Auto-decided: %d" % res.auto_decided)\n', "        pass\n", ("auto_decided_is_counted_and_printed",)),
    ("G-PD-105", "a Head that is no commit passes", '        raw.append(("commits-missing", "Head %s is not a commit of this repository" % rep.head))\n', "        pass\n", ("matrix_25_a_cited_fault_line_and_an_unknown_head",)),
    ("G-PD-106", "a citation in the Faults table is never checked", 'for rows, col in ((rep.criteria, "evidence"), (rep.faults, "evidence")):', 'for rows, col in ((rep.criteria, "evidence"),):', ("matrix_25_a_cited_fault_line_and_an_unknown_head",)),
    ("G-PD-107", "the runner accepts a case directory with no row", '    out += [(c, False, "a case directory with no row in EXPECTED.tsv") for c in on_disk if c not in rows]\n', "    pass\n",
     ("corpus_runner_guards_a_case_with_no_row_and_a_key_with_no_case",)),
    ("G-PD-108", "the runner accepts a key no case names", '    out += [(k, False, "a key of the table with no corpus case naming it") for k, (mode, _m) in REFUSALS.items() if mode == "always" and k not in named]\n', "    pass\n",
     ("corpus_runner_guards_a_case_with_no_row_and_a_key_with_no_case",)),
    ("G-PD-109", "a comment opener inside a code span opens a comment", "        mask = CODE_SPAN_RE.sub(lambda m: \" \" * len(m.group()), ln)\n", "        mask = ln\n", ("scenario_comment_in_code_span",)),
    # G-F2
    ("G-PD-110", "a fence marker inside an HTML comment opens a fence", "        if not inside:\n            m = FENCE_RE.fullmatch(ln)\n", "        if True:\n            m = FENCE_RE.fullmatch(ln)\n",
     ("scenario_exploit_tasks_backtick", "scenario_exploit_tasks_tilde", "scenario_exploit_report_findings_backtick", "scenario_exploit_spec_tilde", "scenario_exploit_plan_backtick",
      "scenario_exploit_requirements_tilde", "scenario_comment_reopened", "scenario_exploit_tasks_crlf_backtick")),
    ("G-PD-111", "a comment opener inside a fence opens a comment", "                fence = None\n            continue\n", "                fence = None\n            elif \"<!--\" in ln:\n                inside = True\n            continue\n",
     ("scenario_comment_opener_inside_a_fence_is_text", "scenario_comment_hides_a_fence_closer")),
    ("G-PD-112", "a comment closed on its own line stays open", "                pos, inside, whole = j + 3, False, False\n", "                pos, inside, whole = j + 3, True, False\n",
     ("scenario_comment_closed_on_its_opening_line", "scenario_task_in_closed_comment")),
    ("G-PD-113", "an unterminated comment holding a fence marker is not fence-open", "    return tuple(rows), fence is not None, inside, tuple(hidden), tuple(unclosed)\n", "    return tuple(rows), fence is not None, False, tuple(hidden), tuple(unclosed)\n",
     ("scenario_comment_fence_marker_unterminated", "scenario_comment_open_tasks")),
    ("G-PD-114", "a box other than [x] is done", '        if kind == "done":\n            done += 1\n', '        if kind in ("done", "mark", "other"):\n            done += 1\n',
     ("scenario_tasks_box_dash", "scenario_tasks_box_tilde", "scenario_tasks_box_slash", "scenario_tasks_box_underscore", "scenario_tasks_box_letter_o", "scenario_tasks_box_odd_word", "scenario_tasks_box_x_space")),
    ("G-PD-115", "[X]T009 with no space is done", '(after == "" or after[0].isspace())', "True", ("scenario_tasks_box_no_space_after", "scenario_checklist_box_no_space_after")),
    ("G-PD-116", "a full-width bracket is done", 'if b.group(1) == "[" and b.group(3) == "]" and inner in ("x", "X") and (after', 'if inner in ("x", "X") and (after', ("scenario_tasks_box_fullwidth_x", "scenario_checklist_box_fullwidth_x")),
    ("G-PD-117", "an unchecked <li> or <input> is not a box", "(?:[-*+]|[0-9]{1,9}[.)]|<li\\b[^>]*>)", "(?:[-*+]|[0-9]{1,9}[.)])", ("scenario_tasks_box_li_box", "scenario_tasks_box_li_input", "scenario_checklist_box_li_input")),
    ("G-PD-118", "a bare [ ] with no list marker is a task", "    m = LIST_RE.match(line)\n    if not m:\n        return None\n    rest = line[m.end():]\n", "    m = LIST_RE.match(line)\n    rest = line[m.end():] if m else line.lstrip()\n",
     ("scenario_tasks_bare_box_is_not_a_task",)),
    ("G-PD-119", "a closed comment holding an open row is silent", "        if t is not None and t[0] != \"done\":\n            out.append((n, piece.strip()))\n", "        if False:\n            pass\n",
     ("scenario_hidden_open_row_checklist", "scenario_hidden_open_row_spec", "scenario_task_in_closed_comment")),
    ("G-PD-120", "a Findings row in a comment is silent", "        elif report and piece.strip().startswith(\"|\")", "        elif False and piece.strip().startswith(\"|\")", ("scenario_hidden_open_row_findings",)),
    ("G-PD-121", "a head that is not an ancestor of main passes in frozen mode", "        if on_main is False:\n", "        if False:\n",
     ("matrix_5_rebased_then_merged_is_refused_on_main_and_on_the_branch_until_it_is_verified_again", "matrix_26_an_unmerged_branchs_report_on_main_is_refused", "matrix_27_unrelated_commits_with_a_matching_hash_are_refused")),
    ("G-PD-122", "evidence is only checked in branch mode", "    if head is not None:\n        for d in dangling_citations", "    if branch and head is not None:\n        for d in dangling_citations", ("matrix_27_unrelated_commits_with_a_matching_hash_are_refused",)),
    ("G-PD-123", "a receipt with two keys of one name is read", "json.loads(text, object_pairs_hook=_no_duplicates)", "json.loads(text)", ("scenario_receipt_duplicate_keys",)),
    ("G-PD-124", "a receipt with other keys agrees", "        if set(rec) != RECEIPT_KEYS:\n", "        if False:\n", ("scenario_receipt_extra_key", "scenario_receipt_missing_key", "scenario_receipt_three_keys_copied_from_the_report")),
    ("G-PD-125", "a receipt of another schema agrees", '        if type(rec.get("schema")) is not int or rec.get("schema") != 1:\n', "        if False:\n", ("scenario_receipt_schema_99", "scenario_receipt_schema_true")),
    ("G-PD-126", "a receipt of another exit agrees", '        if type(rec.get("exit")) is not int or rec.get("exit") != 0:\n', "        if False:\n", ("scenario_receipt_exit_7", "scenario_receipt_exit_false")),
    ("G-PD-127", "a receipt of another feature agrees", '        if rec.get("feature") != feature:\n', "        if False:\n", ("scenario_receipt_feature_other",)),
    ("G-PD-128", "a receipt of other commits agrees", "            if not same_commit(getattr(rep, key), rec.get(key)):\n", "            if False:\n", ("scenario_receipt_base_other", "scenario_receipt_head_other", "matrix_14_receipt_disagrees")),
    ("G-PD-129", "a deeply nested receipt crashes the gate", "    except (RecursionError, MemoryError, OverflowError):\n        rec = None\n", "    except ZeroDivisionError:\n        rec = None\n", ("a_deeply_nested_receipt_is_a_refusal_never_a_traceback",)),
    # G-F3
    ("G-PD-131", "an indented fence opener opens a fence", "            m = FENCE_RE.fullmatch(ln)\n            if m and not", "            m = FENCE_RE.fullmatch(ln.strip())\n            if m and not",
     ("scenario_indent_fence_tasks_backtick_space4", "scenario_indent_fence_tasks_tilde_tab", "scenario_indent_fence_tasks_backtick_nbsp", "scenario_indent_fence_tasks_tilde_u3000", "scenario_indent_fence_report_findings_backtick_space4",
      "scenario_indent_fence_spec_tilde_nbsp", "scenario_indent_fence_plan_backtick_tab", "scenario_indent_fence_requirements_tilde_space4", "scenario_indent_fence_review_checklist_backtick_u3000", "scenario_indent_fence_tasks_backtick_em")),
    ("G-PD-132", "an indented fence closer closes a fence", "            m = FENCE_CLOSE_RE.fullmatch(ln)\n", "            m = FENCE_CLOSE_RE.fullmatch(ln.strip())\n",
     ("scenario_indent_closer_does_not_close_backtick_space4", "scenario_indent_closer_does_not_close_tilde_tab", "scenario_indent_closer_does_not_close_backtick_nbsp", "scenario_indent_closer_does_not_close_tilde_u3000")),
    ("G-PD-133", "a comment start in indented code opens a comment", '            if ind and ln.startswith("<!--", ind.end()):\n', "            if False:\n",
     ("scenario_indented_comment_start_is_text", "scenario_tab_indented_comment_start_is_text")),
    ("G-PD-134", "a receipt with a byte-order mark is unreadable", "    if text.startswith(sdrlib.BOM):\n", "    if False:\n", ("a_receipt_with_a_bom_is_read_not_exit_2",)),
    ("G-PD-135", "frozen mode does not need spec.md at Head", '    for name in ("spec.md", "tasks.md"):\n', '    for name in ("tasks.md",):\n', ("matrix_30_spec_md_missing_at_head_is_refused_in_frozen_mode",)),
    ("G-PD-136", "frozen mode accepts an open task at Head", "            if open_ids or total == 0:\n", "            if False:\n", ("matrix_31_an_open_task_at_head_is_refused_in_frozen_mode",)),
    ("G-PD-137", "frozen mode ignores where the spec dir was first added", "    elif first != head and kernel(sdrlib.is_ancestor, root, first, head) is not True:\n", "    elif False:\n",
     ("matrix_32_a_spec_dir_first_added_outside_heads_history_is_refused",)),
    ("G-PD-138", "frozen mode accepts a Closed commit at or before Base", "and kernel(sdrlib.is_ancestor, root, full, base) is not False:\n", "and False:\n", ("matrix_33_a_closed_commit_at_or_before_base_is_refused_in_frozen_mode",)),
    ("G-PD-139", "frozen mode adds no requirement to a matching hash", "        if on_main is True:\n            for why in frozen_requirements(", "        if False:\n            for why in frozen_requirements(",
     ("matrix_29_two_unrelated_old_commits_and_a_hash_are_not_a_verification", "matrix_30_spec_md_missing_at_head_is_refused_in_frozen_mode", "matrix_31_an_open_task_at_head_is_refused_in_frozen_mode")),
    # G-F11 (the review of the gate and the verifier): each plant is the old behaviour, or a half of the new one
    ("G-F11-1", "a leading zero is a valid Gate exit", r"""exit[ \t]+(0|[1-9][0-9]{0,3})(?:""", r"""exit[ \t]+([0-9]{1,4})(?:""", ("scenario_gate_leading_zero", "scenario_gate_leading_zero_digit")),
    ("G-F11-2", "any text after the Gate exit is a note", r"""(?:[ \t]+\(([0-9][^()]*)\))?$")""", r"""(?:[ \t]+(\S.*))?$")""", ("scenario_gate_but_failed", "scenario_gate_but_bare", "scenario_gate_two_notes")),
    ("G-F11-3", "a failure counted in the Gate note passes", "        elif m.group(3) and GATE_FAILED_RE.search(m.group(3)):\n", "        elif False:\n", ("scenario_gate_failed_count", "scenario_gate_errors_count")),
    ("G-F11-4", "the Verifier is read from its first word only", "        m = VERIFIER_RE.fullmatch(ver[0])\n", "        m = VERIFIER_RE.match(ver[0])\n", ("scenario_verifier_not_really", "scenario_verifier_trailing_dot", "scenario_verifier_trailing_prose")),
    ("G-F11-5", "anything may follow the Verifier word", r"""(independent|self-verified)(?:[ \t]+\(.*\))?")""", r"""(independent|self-verified)(?:.*)?")""", ("scenario_verifier_not_really", "scenario_verifier_suffix_word")),
    ("G-F11-6", "a Test cell that opens with a placeholder word and goes on is a test", " or PLACEHOLDER_HEAD_RE.match(r[\"test\"]):\n", ":\n", ("scenario_test_cell_manual_test", "scenario_test_cell_none_yet", "scenario_test_cell_todo_colon")),
    ("G-F11-7", "a path that opens with a placeholder word is a placeholder", r"""(?!::|[\w/.\\-])""", r"""(?!::)""", ("scenario_test_cell_a_path_named_manual", "scenario_test_cell_a_word_that_opens_like_one", "scenario_test_cell_todo_list")),
    ("G-F11-8", "every survived fault is a note under --survivors minor", '            if opts.survivors == "minor" and fault_named_by_minor(r, rep.findings):\n', '            if opts.survivors == "minor":\n', ("scenario_fault_survived_minor_no_finding", "scenario_fault_survived_minor_empty_findings_table")),
    ("G-F11-9", "any minor finding covers every survivor", "        if (wanted and wanted in what) or (spot and spot in what):\n", "        if True:\n", ("scenario_fault_survived_minor_unrelated_finding", "scenario_fault_survived_minor_one_of_two_named")),
    ("G-F11-10", "the finding's severity is not read: a major that names the fault covers it", '        if f["severity"] != "minor":\n            continue\n', "        if False:\n            continue\n", ("scenario_fault_survived_minor_a_major_names_it",)),
    ("G-F11-11", "a fault is named by its quoted text only", "(wanted and wanted in what) or (spot and spot in what)", "(wanted and wanted in what)", ("scenario_fault_survived_minor_cited_location",)),
    ("G-F11-12", "a fault is named by its location only", "(wanted and wanted in what) or (spot and spot in what)", "(spot and spot in what)", ("scenario_fault_survived_minor",)),
    ("G-F11-13", "--survivors is not read: a minor finding that names the fault covers it by default too", '            if opts.survivors == "minor" and fault_named_by_minor(r, rep.findings):\n', "            if fault_named_by_minor(r, rep.findings):\n", ("scenario_fault_survived_default_ignores_a_minor_finding",)),
    ("G-F11-14", "an unrecognised FR list item is never reported", "        if loose:\n", "        if False:\n", ("scenario_requirement_bare_id", "scenario_requirement_numbered", "scenario_requirement_short_id")),
    ("G-F11-15", "a strict requirement line is also unrecognised", " and not REQ_RE.match(ln)]\n", "]\n", ("scenario_pass_full",)),
    ("G-F11-16", "an id inside emphasis or a code span is not looked for", '_REQ_ID = r"[*_`~\\[\\(\\s]*FR[', '_REQ_ID = r"FR[', ("scenario_requirement_italic", "scenario_requirement_backticked", "scenario_requirement_colon_inside_bold")),
    ("G-F11-17", "only the dash marker starts a list item that is looked at", "REQ_LOOSE_RE = re.compile(LIST_RE.pattern + ", "REQ_LOOSE_RE = re.compile(r\"^\\s*-[ \\t]*\" + ", ("scenario_requirement_numbered", "scenario_requirement_quoted", "scenario_requirement_plus_marker", "scenario_requirement_li_tag")),
    ("G-F11-18", "a prose mention at the start of a paragraph is a requirement", "REQ_LOOSE_RE = re.compile(LIST_RE.pattern + ", "REQ_LOOSE_RE = re.compile(r\"^\" + ", ("scenario_requirement_not_a_list_item_paragraph", "scenario_requirement_not_a_list_item_paragraph_colon")),
    ("G-F11-19", "a Closed commit may be Base or older in branch mode", '        elif branch and b.base:\n            old = kernel(sdrlib.is_ancestor, root, r["closed"], b.base)\n', '        elif False:\n            old = kernel(sdrlib.is_ancestor, root, r["closed"], b.base)\n', ("matrix_9_closed_sha_not_an_ancestor",)),
    ("G-F11-20", "the judged files are not compared with HEAD", "        gone = uncommitted_artifacts(root, res.dir)\n", "        gone = []\n", ("matrix_41_an_uncommitted_edit_of_a_judged_file_is_not_done", "matrix_42_an_untracked_or_deleted_judged_file_is_not_done", "matrix_44_the_prove_sequence_in_order_ends_done", "matrix_45_frozen_mode_judges_the_committed_state_too")),
    ("G-F11-21", "frozen mode does not compare the judged files", '    if b.mode in ("branch", "frozen"):\n        gone = ', '    if b.mode in ("branch",):\n        gone = ', ("matrix_45_frozen_mode_judges_the_committed_state_too",)),
    ("G-F11-22", "branch mode does not compare the judged files", '    if b.mode in ("branch", "frozen"):\n        gone = ', '    if b.mode in ("frozen",):\n        gone = ', ("matrix_41_an_uncommitted_edit_of_a_judged_file_is_not_done", "matrix_44_the_prove_sequence_in_order_ends_done")),
    ("G-F11-23", "a modified judged file is not seen", "            if h.text != at_head[name]:\n", "            if False:\n", ("matrix_41_an_uncommitted_edit_of_a_judged_file_is_not_done", "matrix_45_frozen_mode_judges_the_committed_state_too")),
    ("G-F11-24", "an untracked judged file is not seen", '            out.append((rel, "not committed"))\n', "            pass\n", ("matrix_42_an_untracked_or_deleted_judged_file_is_not_done", "matrix_44_the_prove_sequence_in_order_ends_done")),
    ("G-F11-25", "a deleted judged file is not seen", '            if name in at_head:\n                out.append((rel, "deleted"))\n', "            pass\n", ("matrix_42_an_untracked_or_deleted_judged_file_is_not_done", "matrix_45_frozen_mode_judges_the_committed_state_too")),
    ("G-F11-26", "a review checklist on disk is not judged", '        names |= set("checklists/" + n for n in os.listdir(cdir) if n.endswith(".md"))\n', "        pass\n", ("matrix_42_an_untracked_or_deleted_judged_file_is_not_done",)),
    ("G-F11-27", "a review checklist only at HEAD is not judged", '    names |= set(n for n in at_head if n.startswith("checklists/") and n.endswith(".md") and n.count("/") == 1)\n', "", ("matrix_42_an_untracked_or_deleted_judged_file_is_not_done",)),
    ("G-F11-28", "the receipt is a judged file", '"verification.md", "checklists/requirements.md")', '"verification.md", "checklists/requirements.md", "gate-receipt.json")', ("matrix_43_what_the_gate_writes_and_what_it_does_not_judge_stay_free", "matrix_44_the_prove_sequence_in_order_ends_done")),
    ("G-F11-29", "the verification report is not a judged file", '"tasks.md", "verification.md", "checklists/requirements.md")', '"tasks.md", "checklists/requirements.md")', ("matrix_44_the_prove_sequence_in_order_ends_done",)),
    ("G-F11-30", "a staged file counts as committed (the status is read, not the content)", '            h = sdrlib.git(root, "hash-object", "--", rel)\n', '            h = sdrlib.git(root, "rev-parse", ":" + rel)\n', ("matrix_41_an_uncommitted_edit_of_a_judged_file_is_not_done",)),
    ("G-F11-31", "an offline parse of a passing report is done", "    offline = unbound or opts.parse_only  #", "    offline = unbound  #", ("status_states", "status_of_a_project_with_no_git_is_never_done")),
    ("G-F12-1", "a heading that begins with an FR id is not looked at", " or REQ_HEADING_RE.match(n) or ", " or ", ("scenario_requirement_heading_h1", "scenario_requirement_heading_h6", "scenario_requirement_heading_bold")),
    ("G-F12-2", "a table row that begins with an FR id is not looked at", " or REQ_ROW_RE.match(n))", ")", ("scenario_requirement_table_row", "scenario_requirement_table_row_no_space", "scenario_requirement_table_row_quoted")),
    ("G-F12-3", "the line is not folded to NFKC before it is looked at (a fullwidth letter slips by)", '    n = unicodedata.normalize("NFKC", line)\n', "    n = line\n", ("scenario_requirement_fullwidth_letters",)),
    ("G-F12-4", "only the plain hyphen, the underscore and the space may follow FR", 'REQ_DASHES = "-_ \\u2010\\u2011\\u2012\\u2013\\u2014\\u2015\\u2212\\ufe58\\ufe63\\uff0d"', 'REQ_DASHES = "-_ "', ("scenario_requirement_nb_hyphen", "scenario_requirement_en_dash", "scenario_requirement_minus_sign_heading")),
    ("G-F12-5", "a requirement id may be written with any Unicode digits", 'REQ_RE = re.compile(r"^\\s*[-*]\\s+\\*\\*(FR-[0-9]{3,})', 'REQ_RE = re.compile(r"^\\s*[-*]\\s+\\*\\*(FR-\\d{3,})', ("scenario_requirement_fullwidth_digits",)),
    ("G-F12-6", "a heading of six marks is not looked at", 'r"^(?:\\s*>)*\\s*#{1,6}[ \\t]*"', 'r"^(?:\\s*>)*\\s*#{1,5}[ \\t]*"', ("scenario_requirement_heading_h6",)),
    ("G-F12-7", "a heading mark glued to the id is not looked at", 'r"^(?:\\s*>)*\\s*#{1,6}[ \\t]*"', 'r"^(?:\\s*>)*\\s*#{1,6}[ \\t]+"', ("scenario_requirement_heading_no_space",)),
    ("G-F12-8", "every heading is an unreadable requirement", 'r"^(?:\\s*>)*\\s*#{1,6}[ \\t]*" + _REQ_ID', 'r"^(?:\\s*>)*\\s*#{1,6}[ \\t]*[^ \\t]"', ("scenario_requirement_not_a_list_item_heading_words", "scenario_requirement_not_a_list_item_heading_mention")),
    ("G-F12-9", "every table row is an unreadable requirement", 'r"^(?:\\s*>)*\\s*\\|[ \\t]*" + _REQ_ID', 'r"^(?:\\s*>)*\\s*\\|[ \\t]*[^ \\t]"', ("scenario_requirement_not_a_list_item_table_header", "scenario_requirement_not_a_list_item_table_second_cell")),
    ("G-F12-10", "an id in the second cell of a row counts", 'r"^(?:\\s*>)*\\s*\\|[ \\t]*" + _REQ_ID', 'r"^(?:\\s*>)*\\s*\\|[^|]*\\|?[ \\t]*" + _REQ_ID', ("scenario_requirement_not_a_list_item_table_second_cell",)),
    ("G-F12-11", "the last line of a parse-only pass says done", '    if res.mode == "parse-only":  # G-F12', '    if False:  # G-F12', ("matrix_15_no_git_is_exit_2_unless_parse_only_is_asked_for",)),
    ("G-F12-12", "a prose paragraph that begins with an id is refused", "REQ_LOOSE_RE = re.compile(LIST_RE.pattern + _REQ_ID, re.I)", 'REQ_LOOSE_RE = re.compile(r"^" + _REQ_ID, re.I)', ("scenario_requirement_not_a_list_item_paragraph", "scenario_requirement_not_a_list_item_paragraph_colon")),
    ("G-F13-1", "a requirement id is looked for with ASCII digits only (an Arabic-Indic one slips by)", 'FR[" + REQ_DASHES + r"]?\\d"', 'FR[" + REQ_DASHES + r"]?[0-9]"', ("scenario_requirement_arabic_indic_digits", "scenario_requirement_devanagari_digits", "scenario_requirement_arabic_indic_heading", "scenario_requirement_arabic_indic_row")),
    ("G-F13-2", "a C1 control prints raw", "\\x7f-\\x9f", "\\x7f", ("output_is_clean", CLEAN_TWIN)),
    ("OR3-m1", "the stray-box note shares one detail with the open tasks' note, and one 200-character cap cuts it off",
     '        if strays:\n            raw.append(("tasks-open", "%d unchecked box(es) the task grammar does not read (`- [ ] T001`), %s" % (len(strays), box_note(strays))))\n',
     '        if strays and open_ids:\n            raw[-1] = ("tasks-open", raw[-1][1] + "; %d unchecked box(es) the task grammar does not read (`- [ ] T001`), %s" % (len(strays), box_note(strays)))\n'
     '        elif strays:\n            raw.append(("tasks-open", "%d unchecked box(es) the task grammar does not read (`- [ ] T001`), %s" % (len(strays), box_note(strays))))\n',
     ("tasks_open_stray_note_survives_long_order_notes",)),
    ("OR3-m2", "a line or paragraph separator prints raw", "\\u2028\\u2029\\u202a", "\\u202a", ("output_is_clean", "a_separator_in_a_file_name_forges_no_line", CLEAN_TWIN, SEPARATOR_TWIN)),
    ("G-F13-3", "a bidi override prints raw", "\\u202a-\\u202e\\u2066-\\u2069", "", ("output_is_clean", CLEAN_TWIN)),
    ("G-F13-4", "the heading pattern is case sensitive", 'r"^(?:\\s*>)*\\s*#{1,6}[ \\t]*" + _REQ_ID, re.I)', 'r"^(?:\\s*>)*\\s*#{1,6}[ \\t]*" + _REQ_ID)', ("scenario_requirement_lowercase_heading",)),
    ("G-F13-5", "the row pattern is case sensitive", 'r"^(?:\\s*>)*\\s*\\|[ \\t]*" + _REQ_ID, re.I)', 'r"^(?:\\s*>)*\\s*\\|[ \\t]*" + _REQ_ID)', ("scenario_requirement_table_row_lowercase",)),
    ("G-F13-6", "a separator between FR and the digits is required", 'FR[" + REQ_DASHES + r"]?\\d"', 'FR[" + REQ_DASHES + r"]\\d"', ("scenario_requirement_no_separator", "scenario_requirement_no_separator_heading", "scenario_requirement_no_separator_row")),
    ("G-F13-7", "a lead-in mark is not skipped", '_REQ_ID = r"[*_`~\\[\\(\\s]*FR[', '_REQ_ID = r"[*_`\\s]*FR[', ("scenario_requirement_heading_tilde", "scenario_requirement_row_tilde", "scenario_requirement_heading_bracket", "scenario_requirement_row_bracket", "scenario_requirement_heading_paren", "scenario_requirement_row_paren")),
    ("G-F13-8", "the list pattern is case sensitive", "REQ_LOOSE_RE = re.compile(LIST_RE.pattern + _REQ_ID, re.I)", "REQ_LOOSE_RE = re.compile(LIST_RE.pattern + _REQ_ID)", ("scenario_requirement_lowercase",)),
    ("G-F13-9", "an id inside underscore emphasis is not looked for", '_REQ_ID = r"[*_`~\\[\\(\\s]*FR[', '_REQ_ID = r"[*`~\\[\\(\\s]*FR[', ("scenario_requirement_underscore_emphasis", "scenario_requirement_heading_underscore_emphasis")),
    ("G-PD-140", "the refusal of a vanished Head opens with squash and prune", "the report's verified Head is not in main's history, so nothing proves the report.", "the verified commits are gone (a squash merge, or a rebase merge and a prune), so nothing proves the report.",
     ("matrix_21_a_squash_merge_is_refused_and_no_receipt_can_vouch_for_it",)),
    # #4 (gate): the three states a caller could read as finished or as not there
    ("LH-PD-1", "a detached HEAD at an older commit of main is judged as main (the tip is not compared)", "        if here != tip and not same_tree_at(root, here, tip, res.dir):\n", "        if False:\n",
     ("matrix_48_a_detached_older_commit_of_main_is_not_read_as_main_when_the_feature_differs",)),
    ("LH-PD-2", "the feature's directory at the older commit is taken for main's whatever it holds", "    return a.rc == 0 and b.rc == 0 and bool(a.text) and a.text == b.text\n", "    return True\n",
     ("matrix_48_a_detached_older_commit_of_main_is_not_read_as_main_when_the_feature_differs",)),
    ("LH-PD-3", "any detached HEAD that is not main's tip is refused (the directory is not compared)", "        if here != tip and not same_tree_at(root, here, tip, res.dir):\n", "        if here != tip:\n",
     ("matrix_48_a_detached_older_commit_of_main_is_not_read_as_main_when_the_feature_differs",)),
    ("LH-PD-4", "the index is not compared with HEAD", "        if name in staged and prefix + name not in seen:\n", "        if False:\n", ("matrix_49_a_judged_file_that_is_only_staged_is_not_done",)),
    ("LH-PD-5", "every staged path of the directory refuses, judged or not", "        if name in staged and prefix + name not in seen:\n            out.append((prefix + name, \"staged\"))",
     "        pass\n    for name in sorted(staged):\n        if prefix + name not in seen:\n            out.append((prefix + name, \"staged\"))", ("matrix_49_a_judged_file_that_is_only_staged_is_not_done",)),
    ("LH-PD-6", "a spec that only HEAD has is absent", "    if here and tree_holds(root, here, rel):\n", "    if False:\n",
     ("matrix_51_each_place_git_has_the_spec_counts_and_a_spec_it_has_nowhere_else_is_absent",)),
    ("LH-PD-7", "a spec that only the index has is absent", "    if listed.text:\n", "    if False:\n", ("matrix_51_each_place_git_has_the_spec_counts_and_a_spec_it_has_nowhere_else_is_absent",)),
    ("LH-PD-8", "a spec that only the main branch has is absent", "    if tip and tree_holds(root, tip, rel):\n", "    if False:\n",
     ("matrix_51_each_place_git_has_the_spec_counts_and_a_spec_it_has_nowhere_else_is_absent", "matrix_50_status_never_says_absent_for_a_spec_that_git_has")),
    ("LH-PD-9", "a missing spec.md in an existing directory is absent whatever git has", '        state = "refused" if not opts.parse_only and spec_in_git(root, feature) else "absent"\n', '        state = "absent"\n',
     ("matrix_50_status_never_says_absent_for_a_spec_that_git_has",)),
    ("LH-PD-10", "a missing directory is absent whatever git has", '        if not opts.parse_only and spec_in_git(root, feature):\n            out["state"] = "refused"\n', "",
     ("matrix_50_status_never_says_absent_for_a_spec_that_git_has",)),
    ("LH-PD-11", "the offline reading asks git", '        state = "refused" if not opts.parse_only and spec_in_git(root, feature) else "absent"\n', '        state = "refused" if spec_in_git(root, feature) else "absent"\n',
     ("matrix_51_each_place_git_has_the_spec_counts_and_a_spec_it_has_nowhere_else_is_absent",)),
    # a failure of git, or of the main branch's configuration, is never "git does not have it"; and each protection of the index comparison, one plant each
    ("LH-PD-12", "a main branch whose pipeline.json does not read is taken for no main branch (the spec at its tip is not asked for)", "    return kernel(sdrlib.main_ref, root)\n",
     "    try:\n        return kernel(sdrlib.main_ref, root)\n    except sdrlib.SdrExit:\n        return None\n", ("matrix_52_a_git_or_a_main_branch_that_cannot_answer_is_exit_2_never_done_nor_absent",)),
    ("LH-PD-13", "a repository with no main branch cannot be asked at all", '    if not any(kernel(sdrlib.resolve, root, "refs/heads/" + cand) for cand in sdrlib.MAIN_REF_FALLBACKS):\n        return None\n', "", ("matrix_52_a_git_or_a_main_branch_that_cannot_answer_is_exit_2_never_done_nor_absent",)),
    ("LH-PD-14", "a tree git cannot read counts as a tree without the spec", '        raise gate_cannot("git could not read %s at %s: %s" % (rel, commit[:12], clean(r.err)))\n', "        return False\n", ("matrix_52_a_git_or_a_main_branch_that_cannot_answer_is_exit_2_never_done_nor_absent",)),
    ("LH-PD-15", "an index git cannot read counts as an index without the spec", "    if listed.rc != 0:\n", "    if False:\n", ("matrix_52_a_git_or_a_main_branch_that_cannot_answer_is_exit_2_never_done_nor_absent",)),
    ("LH-PD-16", "a repository with no commit yet cannot be asked (HEAD is read without being named first)", "    if here and tree_holds(root, here, rel):\n", '    if tree_holds(root, here or "HEAD", rel):\n', ("matrix_52_a_git_or_a_main_branch_that_cannot_answer_is_exit_2_never_done_nor_absent",)),
    ("LH-PD-17", "a rename in the index hides the removal of the old name (rename detection is on)", '    d = sdrlib.git(root, "diff", "--cached", "--no-ext-diff", "--no-renames", "--name-only",', '    d = sdrlib.git(root, "diff", "--cached", "--no-ext-diff", "--name-only",', ("matrix_49_a_judged_file_that_is_only_staged_is_not_done",)),
    ("LH-PD-18", "a checklist that exists only in the index is not a judged name", '    names |= set(n for n in staged if n.startswith("checklists/") and n.endswith(".md") and n.count("/") == 1)\n', "", ("matrix_49_a_judged_file_that_is_only_staged_is_not_done",)),
    ("LH-PD-19", "a staged file counts only when HEAD has it", "        if name in staged and prefix + name not in seen:\n", "        if name in staged and name in at_head and prefix + name not in seen:\n", ("matrix_49_a_judged_file_that_is_only_staged_is_not_done",)),
    ("LH-PD-20", "a staged file counts only when it is on disk", "        if name in staged and prefix + name not in seen:\n", "        if name in staged and os.path.lexists(os.path.join(root, prefix + name)) and prefix + name not in seen:\n", ("matrix_49_a_judged_file_that_is_only_staged_is_not_done",)),
    ("LH-PD-21", "a git that cannot compare the index with HEAD counts as no staged change", '    if d.rc != 0:\n        raise gate_cannot("git could not compare the index with HEAD', '    if False:\n        raise gate_cannot("git could not compare the index with HEAD', ("matrix_52_a_git_or_a_main_branch_that_cannot_answer_is_exit_2_never_done_nor_absent",)),
    ("LH-PD-22", "a HEAD git cannot name is not an exit 2", '        if not here or not tip:\n            raise gate_cannot("git could not name HEAD or the tip of the main branch")\n', "", ("matrix_52_a_git_or_a_main_branch_that_cannot_answer_is_exit_2_never_done_nor_absent",)),
    ("LH-PD-23", "the offline reading asks git about a missing directory", '        if not opts.parse_only and spec_in_git(root, feature):\n            out["state"] = "refused"\n', '        if spec_in_git(root, feature):\n            out["state"] = "refused"\n', ("matrix_51_each_place_git_has_the_spec_counts_and_a_spec_it_has_nowhere_else_is_absent",)),
    ("LH-PD-24", "git's two-line error stays two lines (the last line printed is git's)", '"cannot gate: %s" % " ".join(str(message).splitlines()))', '"cannot gate: %s" % message)', ("matrix_52_a_git_or_a_main_branch_that_cannot_answer_is_exit_2_never_done_nor_absent",)),
    ("LH-PD-25", "the refusal of an older detached commit says what to do last, where a long name cuts it off", 'DETACHED_OLDER = "check out the main branch and ask the gate there: HEAD is detached at an older commit of main, and the feature\'s directory differs from main\'s tip (%s, %s/)"\n',
     'DETACHED_OLDER = "HEAD is detached at an older commit of main, and the feature\'s directory differs from main\'s tip (%s, %s/): check out the main branch and ask the gate there"\n', ("matrix_48_a_detached_older_commit_of_main_is_not_read_as_main_when_the_feature_differs",)),
    ("LH-PD-26", "only a branch named main is looked for (a project whose main branch is master has none)", 'for cand in sdrlib.MAIN_REF_FALLBACKS):\n        return None\n', 'for cand in ("main",)):\n        return None\n', ("matrix_52_a_git_or_a_main_branch_that_cannot_answer_is_exit_2_never_done_nor_absent",)),
    ("LH-PD-27", "two tree lookups that fail are taken for the same tree", "    return a.rc == 0 and b.rc == 0 and bool(a.text) and a.text == b.text\n", "    return a.text == b.text\n", ("matrix_48_a_detached_older_commit_of_main_is_not_read_as_main_when_the_feature_differs",)),
    ("LH-PD-28", "the spec at HEAD is asked for with the lookup that is silent about a tree it cannot read", "    if here and tree_holds(root, here, rel):\n",
     '    if here and sdrlib.git(root, "rev-parse", "--verify", "--quiet", "%s:%s" % (here, rel)).rc == 0:\n', ("matrix_52_a_git_or_a_main_branch_that_cannot_answer_is_exit_2_never_done_nor_absent",)),
    # item 51: the plant table check (its call in selftest() is below the marker and cannot be planted; the case's wiring half guards it)
    ("I51-G1", "a plant whose killer is no case is not reported", "            if k not in case_names:\n", "            if False:\n",
     ("a_plant_whose_killer_is_no_case_fails_the_selftest",)),
    # #37: the history of tasks.md
    ("I37-1", "a task id the history held and tasks.md lacks is not compared", "    gone = sorted(set(held) - task_ids(tasks_text) - declared_removals(tasks_text), key=lambda x: int(x[1:]))\n",
     "    gone = []\n", ("matrix_task_history_a_deletion_after_the_tasks_commit_is_refused",)),
    ("I37-2", "the base's tasks.md is ignored", "    for tid in at_base or ():\n", "    for tid in ():\n", ("matrix_task_history_a_base_that_holds_tasks_md_counts_and_warns_nothing",)),
    ("I37-3", "the range is read from the wrong commit (head..head)", '    r = sdrlib.git(root, "rev-list", "--full-history", "%s..%s" % (base, head), "--", rel, literal=True)\n',
     '    r = sdrlib.git(root, "rev-list", "--full-history", "%s..%s" % (head, head), "--", rel, literal=True)\n', ("matrix_task_history_a_deletion_after_the_tasks_commit_is_refused",)),
    ("I37-4", "a task list never recorded is not warned", "    if at_base is None and not recorded:\n", "    if False:\n", ("matrix_task_history_a_feature_built_in_one_commit_warns_tasks_unrecorded",)),
    ("I37-5", "a removal declared with an empty reason is accepted", r'--?)\s+(\S.*)$")', r'--?)\s*(.*)$")', ("matrix_task_history_a_removal_with_no_reason_is_still_refused",)),
    ("I37-6", "the history is read with git's default simplification (a merge hides the tasks commit)", '    r = sdrlib.git(root, "rev-list", "--full-history", "%s..%s" % (base, head), "--", rel, literal=True)\n',
     '    r = sdrlib.git(root, "rev-list", "%s..%s" % (base, head), "--", rel, literal=True)\n', ("matrix_task_history_a_merge_that_hides_the_tasks_commit_is_refused",)),
    ("I37-7", "a specs-only commit after the code commit counts as the tasks commit", "                break      # the first commit that changes a path outside the feature's directory",
     "                pass       # the first commit that changes a path outside the feature's directory", ("matrix_task_history_a_tasks_only_commit_after_the_code_still_warns",)),
    ("I37-8", "a merge commit counts as the tasks commit", "                continue   # a merge commit: diff-tree lists nothing for it",
     "                recorded = True\n                break      # a merge commit: diff-tree lists nothing for it", ("matrix_task_history_a_merge_commit_is_not_the_tasks_commit",)),
    ("I37-9", "a Removed line inside a fence or a comment declares the task", "(REMOVED_RE.match(ln) for _n, ln in visible(text)) if m)", "(REMOVED_RE.match(ln) for ln in text.splitlines()) if m)",
     ("matrix_task_history_a_removed_line_in_a_fence_or_comment_declares_nothing",)),
    ("I37-10", "a range git cannot list is read as no history", '    if r.rc != 0:\n        raise gate_cannot("git could not list the commits of %s..%s that change',
     '    if False:\n        raise gate_cannot("git could not list the commits of %s..%s that change', ("matrix_task_history_a_git_failure_is_exit_2_never_a_pass",)),
    ("I37-11", "the walk for the recording is in date order, not topological", '"rev-list", "--reverse", "--topo-order", "%s..%s" % (base, head), literal=True)',
     '"rev-list", "--reverse", "%s..%s" % (base, head), literal=True)', ("matrix_task_history_a_code_commit_dated_later_still_ends_the_walk",)),
    ("I37-12", "a specs-only commit that deletes tasks.md counts as the recording", "            if rel in paths and held_at(commit) is not None:\n", "            if rel in paths:\n",
     ("matrix_task_history_a_specs_only_commit_that_deletes_tasks_md_is_not_the_recording",)),
]


def selftest_cases():
    """[(name, function)] in order: the parse-only scenarios, then every function named case_<name> in definition order."""
    cases = [("scenario_" + spec[0], scenario_case(spec)) for spec in SCENARIOS]
    cases += [(n[len("case_"):], f) for n, f in list(globals().items()) if n.startswith("case_") and callable(f)]
    cases += list(NAMED_CASES)
    return cases


def run_case(fn):
    """(True, "") when the case held, (False, why) when it failed; a crash is told apart from a failed expectation."""
    try:
        fn()
        return True, ""
    except Fail as exc:
        return False, "failed: %s" % exc
    except Exception as exc:  # noqa: a case that crashes is reported as a crash, never as a pass
        return False, "crashed: %s: %s" % (type(exc).__name__, exc)


def planted_module(old, new, index):
    """This file with `old` (which must occur exactly once above the marker) replaced by `new`, loaded as a private module."""
    with open(SELFTEST_FILE, encoding="utf-8") as fh:
        text = fh.read()
    head, sep, tail = text.partition("\n" + MARKER_LINE + "\n")
    if not sep or head.count(old) != 1:
        raise ValueError("the planted text occurs %d times above the marker (it must occur once): %r" % (head.count(old), old[:70]))
    mod = types.ModuleType("speckit_gate_planted_%d" % index)
    mod.__dict__["__file__"] = SELFTEST_FILE
    exec(compile(head.replace(old, new, 1) + sep + tail, SELFTEST_FILE, "exec"), mod.__dict__)
    return mod


def scratch_left(made, closed):
    """(ok, why) of the end case END_CASE: no directory of `made` (every one this run's Tmp, and its plants' Tmp, made) still exists, read
    by its own path (never a glob of the temporary folder, which another run may share); a run that closed `closed` Tmp blocks and recorded
    no directory is red too (a Tmp that stopped recording would make the case pass on nothing). A directory found left is removed here (the
    case stays red, the machine stays clean)."""
    left = [p for p in made if os.path.lexists(p)]
    if left:
        for p in left:
            sdrlib.remove_tree(p, NAME)
        return False, "%d left behind: %s" % (len(left), ", ".join(left[:3]))
    if closed and not made:
        return False, "no directory was recorded, though Tmp was used %d time(s)" % closed
    return True, ""


def shard_of(name, n):
    """The shard (1..n) of a case name: the sha256 of the name, never its index, so a case added later moves no other case between shards
    (the Windows case table lists each shard's names)."""
    return int(hashlib.sha256(name.encode("utf-8")).hexdigest(), 16) % n + 1


def shard_plan(cases, plants, i, n):
    """Shard i of n: (the names of its cases in table order, the indices of its planted defects in table order, {outside killer: [plant id]}).
    A case belongs to shard_of(name, n); a planted defect to the shard of its FIRST killer; an outside killer is a killer of one of this
    shard's planted defects whose own case belongs to another shard. Pure: it reads only its arguments."""
    chosen = [name for name, _f in cases if shard_of(name, n) == i]
    names = set(chosen)
    picked, outside = [], {}
    for index, (pid, _what, _old, _new, killers) in enumerate(plants):
        if killers and shard_of(killers[0], n) == i:
            picked.append(index)
            for k in killers:
                if k not in names:
                    outside.setdefault(k, []).append(pid)
    return chosen, picked, outside


def run_unplanted(name, fn):
    """(ok, why, facility, wrong) of an outside killer run once, unplanted, in this shard. Its stdout is captured, so this shard prints no line
    for it, and every sdrlib.NOT_RUN entry it added is taken back out, so this shard's `K not run` stays its own. `facility` is the one it
    named when it said it did not run (it is then a killer that did not run, as in the case phase); `wrong` is True when it said so under
    another name or more than once."""
    n0 = len(sdrlib.NOT_RUN)
    with contextlib.redirect_stdout(io.StringIO()):
        ok, why = run_case(fn)
    grew = sdrlib.NOT_RUN[n0:]
    del sdrlib.NOT_RUN[n0:]
    if not grew:
        return ok, why, None, False
    if [case for _f, case in grew] != [name]:
        return ok, why, None, True
    if not ok:
        return False, "a case that said it did not run went on and failed: %s" % why, None, False
    return True, "", grew[0][0], False


def selftest(args):
    cases = selftest_cases()
    shard = getattr(args, "shard", None)   # (I, N) from --shard; None is the whole run, exactly as before the shards
    plan = shard_plan(cases, PLANTS, shard[0], shard[1]) if shard else None
    in_shard = set(plan[0]) if plan else None
    chosen = [(n, f) for n, f in cases if (not args.only or args.only in n) and not (args.quick and n.startswith("matrix_"))
              and (in_shard is None or n in in_shard)]
    if not chosen:
        if shard:
            raise gate_cannot("shard %d/%d holds no self-test case: an empty run is not a pass" % shard)
        raise gate_cannot("no self-test case matches --only %r: an empty run is not a pass" % args.only)
    failed, n_ok = [], 0
    not_run = set()   # addendum B.1a item 1: the cases that said they did not run (sdrlib.NOT_RUN grew by their own name)
    for name, fn in chosen:
        if name in {case for _f, case in sdrlib.NOT_RUN}:
            say("  FAIL %s -- a case said NOT RUN under another name, or more than once" % name)
            failed.append(name)
            continue
        n0 = len(sdrlib.NOT_RUN)
        ok, why = run_case(fn)
        grew = sdrlib.NOT_RUN[n0:]
        if grew:   # no line and no count for a case that said it did not run, unless it said so wrongly
            if [case for _f, case in grew] != [name]:
                say("  FAIL %s -- a case said NOT RUN under another name, or more than once" % name)
                failed.append(name)
            elif not ok:
                say("  FAIL %s -- a case that said NOT RUN went on and failed: %s" % (name, clean(why, 400)))
                failed.append(name)
            else:
                not_run.add(name)
            continue
        n_ok += ok
        say("  %s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else " -- " + clean(why, 400)))
        if not ok:
            failed.append(name)
    # item 51: a plant whose killer is no case, that names no killer or whose id is reused is a failure in every mode (--only and --quick too), never a plant skipped with no line
    for problem in plant_table_problems(PLANTS, {n for n, _f in cases}):
        say("  FAIL plant-table -- %s" % clean(problem, 400))
        if "plant-table" not in failed:
            failed.append("plant-table")
    names = set(n for n, _f in chosen)
    case_table = dict(cases)
    picked = set(plan[1]) if plan else set()
    outside = plan[2] if plan else {}
    unplanted = {}   # an outside killer's own run in this shard, unplanted, once per killer: name -> (ok, why, facility, wrong)
    ran = killed = 0
    survivors = []
    if not args.quick:
        for index, (pid, what, old, new, killers) in enumerate(PLANTS):
            if plan is None:
                wanted = [k for k in killers if k in names]
                if not wanted:
                    continue
            else:
                if index not in picked:
                    continue
                wanted = list(killers)   # under --shard a plant runs with EVERY killer it names, in this shard or not, never only those among the chosen cases
                broken = False
                for k in wanted:
                    if k not in outside or k not in case_table:   # a killer that is no case: plant-table has already made the shard red
                        continue
                    if k not in unplanted:
                        unplanted[k] = run_unplanted(k, case_table[k])
                    ok_k, why_k, _facility, wrong = unplanted[k]
                    if wrong:
                        say("  FAIL %s -- a killer of planted %s said NOT RUN wrongly unplanted in shard %d/%d" % (k, pid, shard[0], shard[1]))
                    elif not ok_k:
                        say("  FAIL %s -- a killer of planted %s failed unplanted in shard %d/%d: %s" % (k, pid, shard[0], shard[1], clean(why_k, 400)))
                    else:
                        continue
                    broken = True
                    if k not in failed:
                        failed.append(k)
                if broken:   # a plant "killed" by a case that fails anyway proves nothing: the shard is red, and the plant is not run
                    continue
            quiet = [k for k in wanted if k in not_run or (k in unplanted and unplanted[k][2] is not None)]
            if len(quiet) == len(wanted):   # every named killer said it did not run: reported, neither killed nor survived
                k0 = wanted[0]
                facility = unplanted[k0][2] if k0 in unplanted and unplanted[k0][2] is not None else next(f for f, case in sdrlib.NOT_RUN if case == k0)
                if not sdrlib.posix_only(facility, "planted %s" % pid):
                    sdrlib.windows_only(facility, "planted %s" % pid)
                continue
            wanted = [k for k in wanted if k not in quiet]   # a plant whose killers are partly NOT RUN runs with the others only
            ran += 1
            try:
                mod = planted_module(old, new, index)
            except (ValueError, SyntaxError) as exc:
                survivors.append(pid)
                say("  PLANT-ERROR %s -- %s" % (pid, clean(exc, 300)))
                continue
            table = dict(mod.selftest_cases())
            n0 = len(sdrlib.NOT_RUN)
            verdicts = [(k,) + mod.run_case(table[k]) for k in wanted]
            MADE.extend(getattr(mod, "MADE", ()))   # the planted module has its own Tmp and its own list: its directories are checked too
            TMP_CLOSED[0] += getattr(mod, "TMP_CLOSED", [0])[0]
            if sdrlib.NOT_RUN[n0:]:   # B.1a item 3: a killer that ran in the case phase said NOT RUN under the plant
                survivors.append(pid)
                say("  planted %s: %s: SURVIVED -- its killer ran unplanted and not under the plant" % (pid, what))
            elif any((not ok) and why.startswith("failed") for _k, ok, why in verdicts):
                killed += 1
                say("  planted %s: %s: killed" % (pid, what))
            else:
                survivors.append(pid)
                say("  planted %s: %s: SURVIVED -- %s" % (pid, what, clean("; ".join("%s %s" % (k, why or "passed") for k, _ok, why in verdicts), 300)))
    ok, why = scratch_left(MADE, TMP_CLOSED[0])   # after the last removal, before the summary line, in every mode
    n_ok += ok
    say("  %s %s%s" % ("ok  " if ok else "FAIL", END_CASE, "" if ok else " -- " + clean(why, 400)))
    if not ok:
        failed.append(END_CASE)
    head = "selftest" if plan is None else "selftest shard %d/%d" % shard
    if failed or survivors:
        sdrlib.summary(NAME, "%s FAILED: %d case(s) failed (%s), %d planted defect(s) not killed (%s)%s" % (head, len(failed), ", ".join(failed[:6]), len(survivors), ", ".join(survivors[:6]),
                                                                                                                 sdrlib.not_run_suffix()))
        return 1
    sdrlib.summary(NAME, "%s%d cases ok, %d planted defects killed%s%s" % (head + (" " if plan is None else ": "), n_ok, killed, " (quick: the plants and the matrix were skipped)" if args.quick else "",
                                                                                   sdrlib.not_run_suffix()))
    return 0


if __name__ == "__main__":
    sys.exit(sdrlib.guard(NAME, main))
