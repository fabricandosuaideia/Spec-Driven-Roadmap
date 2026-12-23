#!/usr/bin/env python3
"""speckit-seed: the only writer into Spec Kit's namespace. It prepares a project for a feature to be built with GitHub Spec Kit;
it never builds anything and never runs the install.

    speckit-seed.py preflight     --root R [--fix-gitignore] [--json]
    speckit-seed.py constitution  --root R [--check] [--json]
    speckit-seed.py pointer <feature> --root R [--json]
    speckit-seed.py pointer <feature> --root R --state [--json]
    speckit-seed.py owed          --root R [--json]
    speckit-seed.py --selftest [--only TEXT] [--quick] [--shard I/N]

Exit codes: 0 done (or `unchanged`); 1 refused (one `refused: <key>: <detail>` line per reason, every reason, never only the
first); 2 the seeder could not decide (not a git repository, a usage error, an unreadable kernel or lock). 2 is never a pass.

`preflight` judges the install and prints the pinned install command when `.specify/` is missing. It does not run it: the person
is asked first, and this script never touches the network. It refuses what the spike (lane S) showed breaks an unattended run: the
Spec Kit `git` extension (its hook creates and switches branches; tested by the files `.specify/extensions.yml` and
`.specify/extensions/git`, a `speckit-git*` skill directory, and `.specify/extensions.yml` holding anything beyond comments and empty keys:
an unknown shape is refused as `extensions-present`, never guessed at; never by a search for a hook name over the skills, whose prose mentions it in a clean install), a
`.specify/` or `.claude/skills/speckit-*` that git does not track (a lane worktree is cut from commits, so untracked means absent
there), a main branch that is a numbered feature branch, and a pointer file that is shared between worktrees.

`pointer` writes `.specify/feature.json`, Spec Kit's single global "which feature is active" file, as exactly one key. Because
the file is one per tree, parallel features need separate worktrees; the seeder detects a pointer that is shared (a symlink, a hard
link, or the same file as another worktree's) and refuses it. The file is untracked by design (`.specify/.gitignore` lists it), so
it is written again in every fresh worktree. It refuses to move off a feature that is in flight (`pointer-busy`); a feature already merged into
the main branch is not in flight, even from a feature branch, where the gate reads it as refused: the main branch's own tip is asked.
`pointer <feature> --state` asks that same rule about one feature and writes no file of the project: it prints one JSON line,
`{"feature": ..., "state": ...}`, then the summary line; the state is the gate's state for the feature, or `done` for a feature the gate
refuses on a feature branch that is already merged into the main branch and done there. While it asks the main branch it holds a throwaway
git worktree in the temporary folder: it is removed before the command ends, unless the command is killed (SIGKILL) or git cannot remove it. The seed's Step 1 and the conversion's work-in-flight list ask it about a `refused`
feature, so that a merged feature is not read as work in flight; a feature that failed, or that this tree changed, stays `refused`.

`constitution` writes only the managed region of `.specify/memory/constitution.md`: the settled, deferred and undecided rows of the
roadmap's Cross-Cutting Decisions ledger (a settled row that manager mode decided says so in its bullet, never "Settled by the owner"), the principles pack of `references/constitution-principles.md` (required: a missing or
broken pack is a refusal, never an empty section), the test command, and a version line. Text outside the two marker lines is
never touched, byte for byte; a file that holds anything but a clean pair of markers (two regions, a missing end marker, a link,
a directory, a FIFO) is refused and left alone. A pristine Spec Kit template is replaced by a skeleton with no placeholder token.
It reads nothing but the roadmap, `pipeline.json` as main has it, and the pack.

`owed` writes nothing: on exit 0, stdout holds only the paths the person's setup commit owes, one per line (nothing when nothing is
owed; its summary line goes to stderr), read from `git status` over Spec Kit's install, the root `.gitignore` and the roadmap files. Each of `.specify`, `.claude/skills` and `.gitignore`
that a listed path starts with is owed (`.specify/feature.json` never is); a roadmap file at the top of `docs/` (`ROADMAP.md`,
`ROADMAP-<name>.md`, `roadmap.txt`, `roadmap-<name>.txt`) is owed by its own path when it is new, deleted, or differs from HEAD outside its
`## Status` block, the block the seed's Step 5 and the loop's record step rewrite on every run and never commit (status-block.py's own cut).
A build order (`docs/roadmap*.txt`, read for the feature names that end the block) that is not a regular UTF-8 file is exit 2, never a
partial list, and so is a roadmap file whose name holds a control character (a newline included) or is not UTF-8: a printed line could
not name it.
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
import fnmatch
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import unicodedata

NAME = "speckit-seed"

# The release this skill is built against (lane S: v1.4.1 is the newest tag that was at least seven days old; its commit). The
# install command below pins it. INSTALL_COMMAND, the `uvx --from git+...` form, was run once exactly as printed (2026-11-27, a fresh
# git project, no model session: `specify init` exit 0, the pinned snapshot's files written; CHANGELOG 5.0.0, #19).
SPECKIT_PIN = "v1.4.1"
SPECKIT_PIN_COMMIT = "4b570b6"
INSTALL_ARGS = "specify init --here --force --non-interactive --integration claude --script sh --ignore-agent-tools"
INSTALL_COMMAND = "uvx --from git+https://github.com/github/spec-kit@%s %s" % (SPECKIT_PIN, INSTALL_ARGS)

# Where Spec Kit keeps what the seeder reads or writes, relative to the project root.
SPECIFY_DIR = ".specify"
FEATURE_JSON = ".specify/feature.json"
CONSTITUTION = ".specify/memory/constitution.md"
EXTENSIONS_YML = ".specify/extensions.yml"
EXTENSIONS_GIT = ".specify/extensions/git"
INIT_OPTIONS = ".specify/init-options.json"
SKILLS_DIR = ".claude/skills"
SKILL_PREFIX = ".claude/skills/speckit-"
SPECIFY_SKILL = ".claude/skills/speckit-specify/SKILL.md"
GITIGNORE_LINE = ".specify/feature.json"
SPECIFY_GITIGNORE = ".specify/.gitignore"
MEMORY_DIR = ".specify/memory"
POINTER_KEY = "feature_directory"
VERSION_KEYS = ("speckit_version", "version")  # NOT VERIFIED: the spike found init-options.json but did not record its keys

# Bounds (a limit this planner chose, not a measurement).
MAX_EXTENSIONS_BYTES = 1024 * 1024
MAX_FILE_BYTES = 4 * 1024 * 1024
SPECS_WALK_LIMIT = 20000

# A file named like a test, inside `specs/`, means the project keeps its own tests there and collides with Spec Kit's folders.
TEST_NAME_PATTERNS = ("test_*", "*_test.*", "*.spec.*", "*.test.*", "conftest.py")

SLUG_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
POINTER_RE = re.compile(r"specs/([A-Za-z0-9][A-Za-z0-9._-]*)/?")
HEADING_RE = re.compile(r"^###\s+`?([A-Za-z0-9][\w.-]*)`?\s*$")
FEATURE_BRANCH_RE = re.compile(r"(?:[0-9]{3,}|[0-9]{8}-[0-9]{6})-.+")  # the names Spec Kit's `git` extension gives a branch
# The only content of `.specify/extensions.yml` the seeder accepts: whole-line comments, blank lines and top-level keys with no value or an
# empty `[]` / `{}`. Any indented line, list item, quote, block scalar or value is "an extension or a hook may be configured here", which
# the seeder cannot tell apart from a hook that fires: refused as `extensions-present`. The real structure is NOT VERIFIED, so nothing is guessed.
EMPTY_KEY_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*:(?:[ \t]+(?:\[\]|\{\})?)?(?:[ \t]+#.*)?")
GIT_SKILL_PREFIX = "speckit-git"
MANDATORY_RE = re.compile(r"(?im)^\s*(?:-\s*)?['\"]?optional['\"]?\s*:\s*['\"]?(?:false|no|off|0)['\"]?\s*$")
CTRL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")

# Keys of preflight, in the order they are reported.
PREFLIGHT_KEYS = ("no-specify-dir", "specify-symlink", "constitution-missing", "specify-untracked", "specify-dirty", "no-skills", "skills-untracked",
                  "no-main-branch", "main-is-feature-branch", "git-extension", "mandatory-hook", "extensions-present", "extensions-unreadable",
                  "specs-collision", "pointer-unreadable", "pointer-elsewhere", "pointer-shared", "feature-json-tracked")

# The managed region of the constitution (Spec Kit's template is not ours; a project's own principles live outside the markers).
REGION_TAG = "spec-driven-roadmap:constitution"
BEGIN_MARK = "<!-- %s begin -->" % REGION_TAG
END_MARK = "<!-- %s end -->" % REGION_TAG
PACK_BEGIN = "<!-- principles:begin -->"
PACK_END = "<!-- principles:end -->"
PACK_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "references", "constitution-principles.md")
PACK_SHOWN = "references/constitution-principles.md"
PACK_HEADINGS = 5
LEDGER_HEADING = "## Cross-Cutting Decisions"
# A placeholder token of Spec Kit's template: `[PROJECT_NAME]`. The output of the seeder must hold none (PLACEHOLDER_RE). A file is a
# pristine template only when it equals the project's own copy of the template (see `is_pristine`): a project's own prose that happens to
# hold a `[PROJECT_NAME]` or a `[TODO_X]` is the project's, never replaced; with no usable copy no file is ever taken for the template.
PLACEHOLDER_RE = re.compile(r"\[[A-Z][A-Z0-9_]{2,}\]")
TEMPLATE_PATH = ".specify/templates/constitution-template.md"
TEMPLATE_HEADING = "# [PROJECT_NAME] Constitution"
# The four patterns of Spec Kit's own `.specify/.gitignore` (machine-local state it manages). A file that one of them ignores is local by
# design and is not counted as missing from a lane worktree; a file ignored by any other pattern, in that file or anywhere else, is.
SPECIFY_LOCAL_PATTERNS = ("feature.json", "extensions/*/local-config.yml", "integrations/packages/", "integrations/packages.json")
VERSION_LINE_RE = re.compile(r"\*\*Region version\*\*: 1\.([0-9]{1,9})\.0 \(([0-9a-f]{8})\)")

IN_FLIGHT_FREE = ("absent", "done")  # a feature in any other state has work in it that a pointer move must not orphan

# `owed`: what the person's setup commit takes (references/seed-phase.md Step 6 item 2c). The install's paths are owed whole; a roadmap
# file by its own path, only at the top of docs/ (git's `*` also matches a `/`, so a nested path is filtered out here).
OWED_TOPS = (SPECIFY_DIR, SKILLS_DIR, ".gitignore")
OWED_ROADMAP_SPECS = ("docs/ROADMAP.md", "docs/ROADMAP-*.md", "docs/roadmap.txt", "docs/roadmap-*.txt")
OWED_ROADMAP_RE = re.compile(r"docs/(?:ROADMAP(?:-[^/]+)?\.md|roadmap(?:-[^/]+)?\.txt)")
OWED_NAME_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")   # a control character, a newline and a tab included: one printed line per path cannot hold it


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def seed_cannot(message):
    """Exit 2: the message is the summary line."""
    return sdrlib.SdrExit(sdrlib.EXIT_CANNOT, message)


def clean(text, limit=200):
    """Text from a file or a path, safe to print: control characters and lone surrogates are made visible, long text cut."""
    s = CTRL_RE.sub("?", str(text)).encode("utf-8", "backslashreplace").decode("utf-8")
    return s if len(s) <= limit else s[:limit - 3] + "..."


def say(line, stream=None):
    """Print one line that cannot crash on the stream's encoding."""
    stream = stream or sys.stdout
    enc = getattr(stream, "encoding", None) or "utf-8"
    stream.write(line.encode(enc, "backslashreplace").decode(enc) + "\n")


def kind_of(path):
    """`absent`, `symlink`, `dir`, `file` or `other` (a FIFO, a socket, a device), without following a link."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return "absent"
    except OSError:
        return "other"
    mode = st.st_mode
    if sdrlib.is_link(st):
        return "symlink"
    if stat.S_ISDIR(mode):
        return "dir"
    return "file" if stat.S_ISREG(mode) else "other"


def windows_case(path, root):
    """The exit-2 message for a file read by its fixed name whose name on disk is spelled in another case (addendum C.2 (b)): native
    Windows opens `Feature.json` when `feature.json` is asked for, and git holds the other spelling. It names the first wrong component
    below `root`, a folder included (`.Specify` asked as `.specify`). Reached only where sdrlib.exact_name said no, which it never says
    on POSIX."""
    folder, want, on_disk = sdrlib.case_mismatch(path, root) or (os.path.dirname(path), os.path.basename(path), os.path.basename(path))
    return "windows-case: %s is not spelled %s; Windows matches names regardless of case and git does not: type the name as it is spelled on disk, or rename it with git mv" % (
        clean(os.path.join(folder, on_disk)), clean(want))


def read_small(path, root, limit=MAX_FILE_BYTES):
    """(text, None) for a regular UTF-8 text file within `limit` bytes; (None, why) otherwise. Opened without blocking and judged
    from the descriptor, so a FIFO is refused instead of waited for. A byte-order mark stays in the text. A name spelled in another
    case on disk, in any component below the project `root` (None: the last component only, for the skill's own file), is exit 2
    windows-case, never read (native Windows only)."""
    if os.path.lexists(path) and not sdrlib.exact_name(path, root):  # addendum C.2 (b)
        raise seed_cannot(windows_case(path, root))
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    except OSError as exc:
        return None, "cannot be opened: %s" % (exc.strerror or exc)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None, "is not a regular file"
        with os.fdopen(fd, "rb", closefd=False) as fh:
            data = fh.read(limit + 1)
    except OSError as exc:
        return None, "cannot be read: %s" % (exc.strerror or exc)
    finally:
        os.close(fd)
    if len(data) > limit:
        return None, "is larger than %d bytes" % limit
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None, "is not UTF-8 text"
    if "\x00" in text:
        return None, "is binary (it holds a NUL byte)"
    return text, None


def require_repo(root, verb):
    """Exit 2 unless `root` is the top of a git repository. A subdirectory of another repository is no project root."""
    r = sdrlib.git(root, "rev-parse", "--show-toplevel") if os.path.isdir(root) else None
    if r is None or r.rc != 0 or os.path.realpath(r.text) != os.path.realpath(root):
        raise seed_cannot("cannot %s: not a git repository: %s%s" % (verb, clean(root), sdrlib.repository_refusal(root)))


def seed_lock(root):
    """The seed lock: two seeds of one repository do not interleave. A wait that times out is exit 2."""
    return sdrlib.lock(sdrlib.lock_path(root, "seed"), sdrlib.lock_wait())


def tracked(root, rel):
    return sdrlib.git(root, "ls-files", "--error-unmatch", "--", rel, literal=True).rc == 0


TEMP_RE = re.compile(r"\.tmp-[0-9]+-[0-9a-f]{8}")  # the name `sdrlib.write_atomic` gives its temporary file
MAX_SHOWN = 3


def disk_files(root, tops):
    """The paths (relative, with `/`) of every entry under each top that is not a directory: a symlink counts as an entry and is never
    followed. A top that is itself a file or a link is one entry."""
    out = []
    for top in tops:
        kind = kind_of(os.path.join(root, *top.split("/")))
        if kind == "absent":
            continue
        if kind != "dir":
            out.append(top)
            continue
        for d, dirs, files in os.walk(os.path.join(root, *top.split("/")), followlinks=False):
            rel = os.path.relpath(d, root).replace(os.sep, "/")
            out += ["%s/%s" % (rel, n) for n in files]
            out += ["%s/%s" % (rel, n) for n in dirs if sdrlib.is_link(os.path.join(d, n))]
    return sorted(out)


def untracked_under(root, tops, skip=()):
    """([paths], [stale temporaries]): every file on disk under `tops` that git does not track, however it is ignored (a lane worktree
    is cut from commits, so an untracked file is absent there). Not counted: the pointer file and `skip`; a temporary file of the
    seeder's own pattern (listed apart: a killed write leaves one); a file that one of the four patterns of Spec Kit's own
    `.specify/.gitignore` (`SPECIFY_LOCAL_PATTERNS`) ignores. A file ignored by any other pattern (another line of that file included), and
    still untracked, counts."""
    r = sdrlib.git(root, "ls-files", "-z", "--", *tops, literal=True)
    if r.rc != 0:
        raise seed_cannot("git ls-files failed: %s" % clean(r.err))
    have = set(p.decode("utf-8", "surrogateescape") for p in r.out.split(b"\0") if p)
    loose, stale = [], []
    for p in disk_files(root, tops):
        if p in have or p == FEATURE_JSON or p in skip:
            continue
        if TEMP_RE.fullmatch(p.rsplit("/", 1)[-1]) and kind_of(os.path.join(root, *p.split("/"))) == "file":
            stale.append(p)
        else:
            loose.append(p)
    own = set()
    for i in range(0, len(loose), 200):
        chunk = loose[i:i + 200]
        r = sdrlib.git(root, "check-ignore", "-v", "-z", "--stdin", input=b"\0".join(c.encode("utf-8", "surrogateescape") for c in chunk) + b"\0")
        if r.rc not in (0, 1):
            raise seed_cannot("git check-ignore failed: %s" % clean(r.err))
        parts = r.out.split(b"\0")
        for j in range(0, len(parts) - 3, 4):
            if parts[j].decode("utf-8", "surrogateescape") == SPECIFY_GITIGNORE and parts[j + 2].decode("utf-8", "surrogateescape") in SPECIFY_LOCAL_PATTERNS:
                own.add(parts[j + 3].decode("utf-8", "surrogateescape"))
    return [p for p in loose if p not in own], stale


def shown(paths):
    """The first few paths, then how many more."""
    more = len(paths) - MAX_SHOWN
    return clean(", ".join(paths[:MAX_SHOWN])) + (" (and %d more)" % more if more > 0 else "")


def modified_files(root, rel):
    """The tracked files under `rel` with an uncommitted change."""
    r = sdrlib.git(root, "status", "--porcelain=v1", "-z", "--untracked-files=no", "--no-renames", "--", rel, literal=True)
    if r.rc != 0:
        raise seed_cannot("git status failed: %s" % clean(r.err))
    return [rec[3:].decode("utf-8", "replace") for rec in r.out.split(b"\0") if len(rec) > 3]


def ignored(root, rel):
    return sdrlib.git(root, "check-ignore", "-q", "--", rel).rc == 0


def rule_ignored(root, rel):
    """Whether an ignore RULE matches the path, tracked or not (`--no-index`: plain check-ignore says no for a tracked file)."""
    return sdrlib.git(root, "check-ignore", "--no-index", "-q", "--", rel).rc == 0


# ---------------------------------------------------------------------------
# preflight
# ---------------------------------------------------------------------------


def yml_text(text):
    """The text of extensions.yml without comments (a whole-line or a trailing one): a comment that says "no git hooks" is no signal."""
    return "\n".join(re.sub(r"(^|\s)#.*$", "", ln) for ln in text.splitlines())


def extension_findings(root):
    """[(key, detail)] for the git extension, a mandatory hook and an unreadable extensions.yml."""
    out = []
    if kind_of(os.path.join(root, EXTENSIONS_GIT)) != "absent":
        out.append(("git-extension", "%s exists: its hook creates and switches branches, and the roadmap's merge gate owns branches" % EXTENSIONS_GIT))
    path = os.path.join(root, EXTENSIONS_YML)
    if kind_of(path) == "absent":
        return out
    text, why = read_small(path, os.path.abspath(root), MAX_EXTENSIONS_BYTES)
    if why is not None:
        out.append(("extensions-unreadable", "%s %s, so the seeder cannot tell whether a hook would fire (refused: safe by default)" % (EXTENSIONS_YML, why)))
        return out
    body = yml_text(text)
    if "git" in body.lower():
        out.append(("git-extension", "%s names the git extension (a text match on `git`, comments left out; the structure of the file is NOT VERIFIED)" % EXTENSIONS_YML))
    if MANDATORY_RE.search(body):
        out.append(("mandatory-hook", "%s has a hook with `optional: false`: it would run in every unattended command" % EXTENSIONS_YML))
    if not yml_is_empty(text):
        out.append(("extensions-present", "%s holds more than comments and empty keys: an extension or a hook may be configured, and the seeder cannot tell one that fires from one that does not (refused: safe by default); inspect the file: the seeder supports a project with NO extensions (remove it or empty it down to comments), or open a change request if another extension is wanted" % EXTENSIONS_YML))
    return out


def yml_is_empty(text):
    """True when the file holds nothing but blank lines, whole-line comments and top-level keys with no value or an empty `[]` or `{}`
    (none of them naming git). Every other shape is "something may be configured": the rule is a whitelist, so an unknown form is refused."""
    for ln in text.splitlines():
        t = ln.rstrip()
        if not t or t.lstrip().startswith("#"):
            continue
        if not EMPTY_KEY_RE.fullmatch(t) or "git" in re.sub(r"(^|\s)#.*$", "", t).lower():
            return False
    return True


def test_like(names):
    return [n for n in names if any(fnmatch.fnmatchcase(n, p) for p in TEST_NAME_PATTERNS)]


def specs_findings(root):
    """[detail] for what in `specs/` is not a Spec Kit feature directory."""
    specs = os.path.join(root, "specs")
    kind = kind_of(specs)
    if kind == "absent":
        return []
    if kind != "dir":
        return ["specs is a %s, not a directory" % kind]
    out, budget = [], [SPECS_WALK_LIMIT]
    for name in sorted(os.listdir(specs)):
        path = os.path.join(specs, name)
        if kind_of(path) != "dir":
            out.append("specs/%s is a loose %s, not a feature directory" % (clean(name), kind_of(path)))
            continue
        if os.path.lexists(os.path.join(path, "spec.md")):
            continue
        hits = []
        for _d, dirs, files in os.walk(path):
            budget[0] -= len(dirs) + len(files)
            hits += test_like(files)
            if budget[0] < 0:
                hits = ["more than %d entries to judge" % SPECS_WALK_LIMIT]
                break
        if hits:
            out.append("specs/%s has no spec.md and holds %s: it looks like the project's own tests" % (clean(name), clean(", ".join(sorted(set(hits))[:3]))))
    return out


def pointer_state(root):
    """The state of `.specify/feature.json`: {"kind": absent|ok|unreadable|elsewhere|shared, "feature": slug or None, "text": the file
    as text or None, "detail": str}. A shared pointer is a symlink, a hard link, or the very same file another worktree has: Spec
    Kit's pointer is one file per tree, so two features would trample each other through it."""
    path = os.path.join(root, FEATURE_JSON)
    kind = kind_of(path)
    out = {"kind": "absent", "feature": None, "text": None, "detail": ""}
    if kind == "absent":
        return out
    if kind == "symlink":
        out.update(kind="shared", detail="%s is a symlink to %s" % (FEATURE_JSON, clean(os.readlink(path))))
        return out
    if kind != "file":
        out.update(kind="unreadable", detail="%s is a %s, not a file" % (FEATURE_JSON, kind))
        return out
    here = os.lstat(path)
    if here.st_nlink > 1:
        out.update(kind="shared", detail="%s has %d hard links: another path writes the same file" % (FEATURE_JSON, here.st_nlink))
        return out
    other = shared_with(root, here)
    if other:
        out.update(kind="shared", detail="%s is the same file as the one in worktree %s" % (FEATURE_JSON, clean(other)))
        return out
    text, why = read_small(path, os.path.abspath(root))
    if why is not None:
        out.update(kind="unreadable", detail="%s %s" % (FEATURE_JSON, why))
        return out
    out["text"] = text
    try:
        obj = json.loads(text)
    except ValueError as exc:
        out.update(kind="unreadable", detail="%s is not JSON: %s" % (FEATURE_JSON, clean(exc)))
        return out
    value = obj.get(POINTER_KEY) if isinstance(obj, dict) else None
    m = POINTER_RE.fullmatch(value) if isinstance(value, str) else None
    if not m:
        out.update(kind="elsewhere", detail="%s names %s, which is not a specs/<feature> of this project" % (FEATURE_JSON, clean(json.dumps(value, ensure_ascii=False))))
        return out
    out.update(kind="ok", feature=m.group(1))
    return out


def shared_with(root, here):
    """The path of another worktree of this repository whose feature.json is the very same file (device and inode), or None."""
    r = sdrlib.git(root, "worktree", "list", "--porcelain")
    if r.rc != 0:
        return None
    for ln in r.text.splitlines():
        if not ln.startswith("worktree "):
            continue
        wt = ln[len("worktree "):]
        if os.path.realpath(wt) == os.path.realpath(root):
            continue
        try:
            there = os.lstat(os.path.join(wt, FEATURE_JSON))
        except OSError:
            continue
        if (there.st_dev, there.st_ino) == (here.st_dev, here.st_ino):
            return wt
    return None


def fix_gitignore(root):
    """Append exactly the line `.specify/feature.json` to the root .gitignore when git does not already ignore the file. Returns a
    refusal detail or None. Written whole through the kernel's atomic write; what was there is kept byte for byte."""
    if rule_ignored(root, FEATURE_JSON):
        return None
    path = os.path.join(root, ".gitignore")
    kind = kind_of(path)
    if kind not in ("absent", "file"):
        return "cannot fix: .gitignore is a %s" % kind
    if os.path.lexists(path) and not sdrlib.exact_name(path, os.path.abspath(root)):  # addendum C.2 (b): exit 2 windows-case, never read nor rewritten
        raise seed_cannot(windows_case(path, os.path.abspath(root)))
    old = b""
    if kind == "file":
        try:
            with open(path, "rb") as fh:
                old = fh.read()
        except OSError as exc:
            return "cannot fix: .gitignore cannot be read: %s" % (exc.strerror or exc)
    sep = b"" if not old or old.endswith(b"\n") else b"\n"
    mode = existing_mode(path)
    sdrlib.write_atomic(path, old + sep + GITIGNORE_LINE.encode("ascii") + b"\n")
    restore_mode(path, mode)
    return None


def pin_lines(root):
    """([warnings], [notes]) about the installed Spec Kit release against the pin. A mismatch is a WARNING, never a refusal."""
    path = os.path.join(root, INIT_OPTIONS)
    if kind_of(path) == "absent":
        return [], ["pin: not checked (no version record found)"]
    text, why = read_small(path, os.path.abspath(root))
    obj = None
    if why is None:
        try:
            obj = json.loads(text)
        except ValueError:
            why = "is not JSON"
    if why is not None:
        return [], ["pin: not checked (%s %s)" % (INIT_OPTIONS, why)]
    found = next((obj[k] for k in VERSION_KEYS if isinstance(obj, dict) and isinstance(obj.get(k), str)), None)
    if found is None:
        return [], ["pin: not checked (no version record found)"]
    if found.removeprefix("v") != SPECKIT_PIN.removeprefix("v"):
        return [("pin", "%s records Spec Kit %s, this skill is built against %s (commit %s)" % (INIT_OPTIONS, clean(found), SPECKIT_PIN, SPECKIT_PIN_COMMIT))], []
    return [], []


def specify_findings(root, specify):
    """(refusals, warnings, notes, install) about the `.specify/` directory itself."""
    refusals, warnings, notes, install = [], [], [], None
    if specify == "absent":
        refusals.append(("no-specify-dir", "%s is missing: Spec Kit is not installed in this project" % SPECIFY_DIR))
        install = INSTALL_COMMAND
        notes.append("install: %s" % INSTALL_COMMAND)
        notes.append("install: the seeder does not run it; ask the person first (pinned release %s, commit %s)" % (SPECKIT_PIN, SPECKIT_PIN_COMMIT))
        return refusals, warnings, notes, install
    if specify != "dir":
        refusals.append(("specify-symlink" if specify == "symlink" else "no-specify-dir", "%s is a %s, not a directory of this project" % (SPECIFY_DIR, specify)))
        return refusals, warnings, notes, install
    problems = []
    if kind_of(os.path.join(root, CONSTITUTION)) == "absent":
        # a constitution that does not exist yet is not an untracked one: only `constitution` creates it, and it must be committed afterwards
        refusals.append(("constitution-missing", "%s does not exist yet: run `python3 scripts/speckit-seed.py constitution --root <R>` (it writes the file), then commit it together with .specify/ and .claude/skills/ (a lane worktree is cut from commits)" % CONSTITUTION))
    elif not tracked(root, CONSTITUTION):
        problems.append("%s is not tracked" % CONSTITUTION)
    loose, stale = untracked_under(root, [SPECIFY_DIR], skip=(CONSTITUTION,))
    if loose:
        problems.append("untracked (ignored or not): %s" % shown(loose))
    if stale:
        warnings.append(("stale-temp", "%s is left by a write that was killed; `constitution` removes the ones directly in %s/ and %s/ the next time it writes (delete any other by hand)" % (shown(stale), SPECIFY_DIR, MEMORY_DIR)))
    _copy, why = template_copy(root)
    if why is not None:
        warnings.append(("no-template-copy", "%s %s: `constitution` recognises the untouched template only by comparing with it, so without it a constitution that holds only placeholders is kept and the region is appended after it" % (TEMPLATE_PATH, why)))
    if problems:
        refusals.append(("specify-untracked", "%s: a lane worktree is cut from commits, so untracked means absent there; for each file choose: track it (`git add -f <path>` and commit) or delete it (a `.DS_Store` or a `__pycache__` is junk)" % "; ".join(problems)))
    edited = [p for p in modified_files(root, SPECIFY_DIR) if p != FEATURE_JSON]
    if edited:
        refusals.append(("specify-dirty", "uncommitted changes in %s: a lane worktree gets the committed copy, commit them first" % clean(", ".join(edited[:3]))))
    refusals += extension_findings(root)
    pin_warnings, notes = pin_lines(root)
    return refusals, warnings + pin_warnings, notes, install


def skills_findings(root):
    """[(key, detail)] about `.claude/skills/speckit-*`."""
    out, problems = [], []
    names = sorted(os.listdir(os.path.join(root, SKILLS_DIR))) if kind_of(os.path.join(root, SKILLS_DIR)) == "dir" else []
    gits = [n for n in names if n.lower().startswith(GIT_SKILL_PREFIX)]
    if gits:
        out.append(("git-extension", "%s/%s is a skill of the git extension (its hook creates and switches branches), even with no extension directory" % (SKILLS_DIR, clean(gits[0]))))
    if not os.path.isfile(os.path.join(root, SPECIFY_SKILL)):
        return out + [("no-skills", "%s is missing: the Spec Kit commands are not installed" % SPECIFY_SKILL)]
    if not tracked(root, SPECIFY_SKILL):
        problems.append("%s is not tracked" % SPECIFY_SKILL)
    tops = [SKILLS_DIR + "/" + n for n in names if n.startswith("speckit-")]
    loose, _stale = untracked_under(root, tops, skip=(SPECIFY_SKILL,))
    if loose:
        problems.append("untracked (ignored or not): %s" % shown(loose))
    if problems:
        out.append(("skills-untracked", "%s: a lane worktree is cut from commits, so untracked means absent there; for each file choose: track it (`git add -f <path>` and commit) or delete it (a `.DS_Store` or a `__pycache__` is junk)" % "; ".join(problems)))
    edited = [p for p in modified_files(root, SKILLS_DIR) if p.startswith(SKILL_PREFIX)]
    if edited:
        out.append(("specify-dirty", "uncommitted changes in %s: commit them first" % clean(", ".join(edited[:3]))))
    return out


def preflight(root, fix=False):
    """(refusals [(key, detail)] in PREFLIGHT_KEYS order, warnings [(word, detail)], notes [str], install command or None).
    Every failure is listed, not the first."""
    refusals = []
    if fix:
        why = fix_gitignore(root)
        if why:
            refusals.append(("feature-json-tracked", why))
    specify = kind_of(os.path.join(root, SPECIFY_DIR))
    more, warnings, notes, install = specify_findings(root, specify)
    refusals += more + skills_findings(root)
    try:
        main, current = sdrlib.main_branch(root), sdrlib.current_branch(root)
        if current is not None and current == main and FEATURE_BRANCH_RE.fullmatch(current):
            refusals.append(("main-is-feature-branch", "the main branch is `%s`, a numbered feature branch name: Spec Kit's git extension switched to it" % clean(current)))
    except sdrlib.SdrExit as exc:
        refusals.append(("no-main-branch", clean(exc.message)))
    refusals += [("specs-collision", why) for why in specs_findings(root)]
    st = pointer_state(root)
    if st["kind"] not in ("ok", "absent"):
        tail = "delete it and run `pointer` again" if st["kind"] == "unreadable" else "the pointer is global to the tree: parallel features need separate worktrees, each with its own file"
        refusals.append(("pointer-" + st["kind"], "%s; %s" % (st["detail"], tail)))
    if specify == "dir" and not any(k == "feature-json-tracked" for k, _d in refusals):
        if tracked(root, FEATURE_JSON):
            refusals.append(("feature-json-tracked", "%s is tracked by git: run `git rm --cached %s` yourself and commit; `--fix-gitignore` only adds the ignore line" % (FEATURE_JSON, FEATURE_JSON)))
        elif not rule_ignored(root, FEATURE_JSON):
            refusals.append(("feature-json-tracked", "git does not ignore %s: the pointer is per worktree and must stay untracked (`--fix-gitignore` adds the line)" % FEATURE_JSON))
    refusals.sort(key=lambda r: PREFLIGHT_KEYS.index(r[0]))
    return refusals, warnings, notes, install


def cmd_preflight(args):
    root = os.path.abspath(args.root)
    require_repo(root, "preflight")
    if args.fix_gitignore:
        with seed_lock(root):
            res = preflight(root, True)
    else:
        res = preflight(root, False)
    refusals, warnings, notes, install = res
    code = 1 if refusals else 0
    text = "preflight ok" if code == 0 else "preflight refused (%d)" % len(refusals)
    if args.json:
        say(sdrlib.canonical({"exit": code, "refused": [{"key": k, "detail": d} for k, d in refusals], "warnings": ["%s: %s" % w for w in warnings],
                              "notes": notes, "install": install}))
        say("%s: %s" % (NAME, text), sys.stderr)
        return code
    for k, d in refusals:
        say("refused: %s: %s" % (k, d))
    for w in warnings:
        say("WARNING %s: %s" % w)
    for n in notes:
        say(n)
    sdrlib.summary(NAME, text)
    return code


# ---------------------------------------------------------------------------
# pointer
# ---------------------------------------------------------------------------


def roadmap_files(root):
    docs = os.path.join(root, "docs")
    out = []
    if os.path.isdir(docs):
        for name in sorted(os.listdir(docs)):
            if re.fullmatch(r"ROADMAP(?:-.+)?\.md", name) and name != "ROADMAP-INDEX.md" and kind_of(os.path.join(docs, name)) == "file":
                out.append(os.path.join(docs, name))
    return out


def roadmap_slugs(root):
    """(set of feature names, [roadmap files read]): the `### <name>` headings of docs/ROADMAP.md and docs/ROADMAP-<section>.md, with
    fenced blocks hidden. A roadmap file that cannot be read is exit 2."""
    slugs, files = set(), roadmap_files(root)
    gate = sdrlib.load_sibling("speckit-gate.py", "speckit_gate") if files else None
    for path in files:
        text, why = read_small(path, os.path.abspath(root))
        if why is not None:
            raise seed_cannot("cannot read the roadmap: %s %s" % (clean(path), why))
        for _n, ln in gate.visible(text):  # the gate's one left-to-right scan: a heading inside a fence or an HTML comment is not an entry
            m = HEADING_RE.match(ln)
            if m:
                slugs.add(m.group(1))
    return slugs, files


def feature_state(root, feature):
    """The gate's `status` state of a feature (one parser: the gate's own). A feature with no directory under specs/ is not asked of
    the gate's `status`, which reads a project with no specs/ at all as a project it cannot gate: it is `absent`, unless git still has
    its spec.md (the gate's own `spec_in_git`: at HEAD, in the index or at the main branch's tip). Then the directory was deleted on
    disk or in a commit of this branch, or left out of a sparse checkout, and the feature is `refused`: the pointer does not move off it.

    What the pointer protects is UNMERGED work. On a feature branch the gate judges in branch mode, where a feature that was already
    merged into the main branch always reads `refused` (its Head is main's commit, not one of the branch's own: head-not-in-branch, and
    nothing-to-verify on a branch with no work yet). Such a feature is `done`: the gate says so on the main branch's tip, and this tree
    holds no change to it (`done_on_main`)."""
    if not os.path.isdir(os.path.join(root, "specs", feature)):
        return "refused" if sdrlib.load_sibling("speckit-gate.py", "speckit_gate").spec_in_git(root, feature) else "absent"
    gate = sdrlib.load_sibling("speckit-gate.py", "speckit_gate")
    st = gate.status_of(root, feature)
    if st["state"] == "refused" and st["mode"] == "branch" and done_on_main(root, feature, st["dir"], gate):
        return "done"
    return st["state"]


WORKTREE_PREFIX = "speckit-seed-main-"


def clear_stale_worktrees(root):
    """Removes, by exact path, the entries of `git worktree list` that are this seeder's own leftovers (`<tmp>/speckit-seed-main-*/tip`) and
    whose directory is gone (a run that was killed with SIGKILL, its scratch later cleaned). Never `git worktree prune`: it would take
    other tools' entries too. An entry whose directory still exists is left alone. A dangling symbolic link at the path counts as present
    and is left alone."""
    path = None
    for ln in sdrlib.git(root, "worktree", "list", "--porcelain").text.splitlines() + [""]:
        if ln.startswith("worktree "):
            path = ln[len("worktree "):]
        elif not ln and path is not None:
            if (os.path.basename(path) == "tip" and os.path.basename(os.path.dirname(path)).startswith(WORKTREE_PREFIX)
                    and not os.path.lexists(path)):
                sdrlib.git(root, "worktree", "remove", "--force", path)
            path = None


def hidden_by_the_index(root, dir_rel):
    """True when git was told not to look at a tracked file of `dir_rel` (`git update-index --assume-unchanged` or `--skip-worktree`: any tag
    of `git ls-files -v` other than the ordinary `H`), or when the list cannot be read. An edit of such a file is invisible to `git diff`, so
    nothing shows that the tree holds main's copy of it."""
    r = sdrlib.git(root, "ls-files", "-v", "-z", "--", dir_rel, literal=True)
    if r.rc != 0:
        return True
    return any(rec[:2] != b"H " for rec in r.out.split(b"\0") if rec)


def done_on_main(root, feature, dir_rel, gate):
    """True when the gate says `done` for the feature on the main branch's tip (frozen mode) AND git finds no change to `dir_rel` against
    that tip in any of the three places a change can live: the files on disk (an edit, a new file git does not ignore), the index (a
    change that is only staged, disk put back) and this branch's commits (a change that is only committed, disk and index put back).
    Anything else, and every doubt (no main branch, `.specify/` or the directory not tracked on main, git or the gate failing), is False:
    the pointer then stays refused. The index is not taken at its word either: a tracked file of the directory that git was told not to
    look at is a doubt (`hidden_by_the_index`), and so is a file the gate judges whose content on disk, as git reads it, is not the
    committed one, a new one that git ignores included (the gate's own `uncommitted_artifacts`). A new ignored file the gate does not
    judge (an editor's scratch file) is not work and changes nothing. KNOWN LIMITS, stated in the two references and not closed here: the
    files are compared as git reads them, so a git clean filter configured for a file of the directory hides an edit, and so do, for a
    file the gate does not judge, stat settings that make git skip a rewritten file of the same size and time (`core.checkStat=minimal`
    with `core.trustctime=false`; a file the gate judges is reread); an intent-to-add entry with no file on disk carries no content and is
    no change; trees equal to main's count as no change whatever the history between them; a stash is not read; a second round of the
    feature that changes only code, nothing under the directory, is not seen. This function is asked only about a feature the gate
    refuses in branch mode (`feature_state`): on the main branch, on a detached HEAD the gate reads in frozen mode, and for a feature
    that reads `absent` in this tree, the answer is the gate's own and none of the comparisons below is made.
    The gate reads a feature in the mode of the CHECKED-OUT branch, so main's verdict is asked of a detached, throwaway worktree of main's
    tip that holds only `.specify/` and the feature directory (a worktree that could not be made has no directory, so the checkout in it
    fails and the answer is False)."""
    try:
        tip = sdrlib.resolve(root, "refs/heads/" + sdrlib.main_branch(root))
        if tip is None:
            return False
        if hidden_by_the_index(root, dir_rel):
            return False
        if gate.uncommitted_artifacts(root, dir_rel):
            return False
        if sdrlib.git(root, "diff", "--quiet", "--no-ext-diff", "--cached", tip, "--", dir_rel, literal=True).rc != 0:  # the index against main's tip
            return False
        if sdrlib.git(root, "diff", "--quiet", "--no-ext-diff", tip, "HEAD", "--", dir_rel, literal=True).rc != 0:  # this branch's commits against main's tip
            return False
        if sdrlib.git(root, "diff", "--quiet", "--no-ext-diff", tip, "--", dir_rel, literal=True).rc != 0:
            return False
        if sdrlib.git(root, "ls-files", "--others", "--exclude-standard", "--", dir_rel, literal=True).text:
            return False
        clear_stale_worktrees(root)
        # SIGTERM, SIGHUP and SIGINT unwind through the `finally` below (Terminated is a BaseException: nothing here swallows it) and the
        # process then exits 128 + the signal (`entry`). SIGKILL cannot be handled: it leaves the directory and its entry in .git/worktrees,
        # and a later run clears the entry once the directory is gone (`clear_stale_worktrees`).
        restore = sdrlib.exit_on_signals()
        base = None
        try:
            base = tempfile.mkdtemp(prefix=WORKTREE_PREFIX)
            wt = os.path.join(base, "tip")
            sdrlib.git(root, "worktree", "add", "--detach", "--no-checkout", wt, tip)
            if sdrlib.git(wt, "checkout", tip, "--", SPECIFY_DIR, dir_rel, literal=True).rc != 0:
                return False
            return gate.status_of(wt, feature)["state"] == "done"
        finally:
            restore()
            if base is not None:
                sdrlib.git(root, "worktree", "remove", "--force", os.path.join(base, "tip"))
                sdrlib.remove_tree(base, NAME)
    except (sdrlib.SdrExit, OSError):
        return False


def pointer_text(feature):
    return sdrlib.canonical({POINTER_KEY: "specs/%s" % feature}) + "\n"


def name_refusal(feature):
    """[(key, detail)] for a word that is not shaped like a feature name; [] for one that is. On native Windows a name Windows cannot
    create as a directory (`x.` lands in `x`, `nul` is a device) is exit 2 windows-name, raised here before anything is written
    (#43; sdrlib.win_name_problem is None on POSIX, where it stays a name)."""
    if not SLUG_RE.fullmatch(feature or ""):
        return [("pointer-not-a-feature", "%s is not a feature name (letters, digits, dot, dash and underscore; no slash)" % clean(feature))]
    problem = sdrlib.win_name_problem(feature)
    if problem:
        raise seed_cannot("windows-name: %s cannot be a feature directory on native Windows, %s; nothing was written" % (clean(feature), problem))
    return []


def pointer_precheck(root, feature):
    """[(key, detail)] that stop a pointer before anything is read or written."""
    stop = name_refusal(feature)
    if stop:
        return stop
    slugs, files = roadmap_slugs(root)
    if not files:
        return [("pointer-no-roadmap", "no docs/ROADMAP.md or docs/ROADMAP-<section>.md under %s: a pointer names a feature of the roadmap" % clean(root))]
    if feature not in slugs:
        return [("pointer-not-a-feature", "%s is not a feature of the roadmap (no `### %s` entry)" % (clean(feature), clean(feature)))]
    specify = kind_of(os.path.join(root, SPECIFY_DIR))
    if specify != "dir":
        return [("specify-symlink" if specify == "symlink" else "no-specify-dir",
                 "%s is %s: the seeder never creates Spec Kit's directory (run `preflight`)" % (SPECIFY_DIR, "a symlink" if specify == "symlink" else "missing"))]
    return []


def print_feature_state(args, root, feature):
    """`pointer <feature> --state`: one JSON line with the state the pointer's own rule reads for `feature` (`feature_state`: the gate's
    state, and `done` for a feature the gate refuses in branch mode that `done_on_main` finds merged and done), then the summary line. It
    never writes the pointer nor any other file of the project, and takes no lock: main's verdict is asked of a throwaway worktree of its
    own (`done_on_main`), registered while the gate runs and removed before the answer unless the process is killed or git refuses. Exit 0 with the line, 1 for a name that is no feature name, 2 when the gate could not judge (never a `done`). A run ended by a signal prints no JSON line:
    only the summary line (`terminated by signal N`, on stdout like every summary line) and exits 128 + N."""
    stop = name_refusal(feature)
    if stop:
        return finish_pointer(args, stop, None)
    state = feature_state(root, feature)
    say(sdrlib.canonical({"feature": feature, "state": state}))
    say("%s: pointer %s state %s" % (NAME, feature, state), sys.stderr if args.json else sys.stdout)
    return 0


def cmd_pointer(args):
    root = os.path.abspath(args.root)
    require_repo(root, "point")
    feature = args.feature
    if args.state:
        return print_feature_state(args, root, feature)
    stop = pointer_precheck(root, feature)
    if stop:
        return finish_pointer(args, stop, None)
    with seed_lock(root):
        st = pointer_state(root)
        want = pointer_text(feature)
        if st["kind"] in ("unreadable", "elsewhere", "shared"):
            return finish_pointer(args, [("pointer-" + st["kind"], st["detail"])], None)
        if st["kind"] == "ok" and st["text"] == want:
            return finish_pointer(args, [], "unchanged")
        if st["kind"] == "ok" and st["feature"] != feature:
            state = feature_state(root, st["feature"])
            if state not in IN_FLIGHT_FREE:
                return finish_pointer(args, [("pointer-busy", "%s is in flight (%s)" % (st["feature"], state))], None)
        sdrlib.write_atomic(os.path.join(root, FEATURE_JSON), want)
    return finish_pointer(args, [], "written")


def finish_pointer(args, refusals, result):
    code = 1 if refusals else 0
    text = "pointer %s %s" % (args.feature, result) if code == 0 else "pointer refused (%s)" % refusals[0][0]
    if args.json:
        say(sdrlib.canonical({"exit": code, "feature": args.feature, "result": result, "refused": [{"key": k, "detail": d} for k, d in refusals]}))
        say("%s: %s" % (NAME, text), sys.stderr)
        return code
    for k, d in refusals:
        say("refused: %s: %s" % (k, d))
    if result:
        say(result)
    sdrlib.summary(NAME, text)
    return code


# ---------------------------------------------------------------------------
# constitution
# ---------------------------------------------------------------------------


class Refused(Exception):
    """A refusal with its key: `refused: <key>: <detail>`, exit 1."""

    def __init__(self, key, detail):
        Exception.__init__(self, detail)
        self.key, self.detail = key, detail


def one_line(text):
    """One line of markdown from a ledger cell: every kind of line break and control character becomes a space (`<br>` too), the
    region's own comment markers are defanged, and a bracketed upper-case token is escaped so the output holds no placeholder."""
    s = re.sub(r"(?i)<br\s*/?>", " ", str(text))
    s = "".join(" " if unicodedata.category(ch) in ("Cc", "Zl", "Zp") else ch for ch in s)
    s = s.replace("<!--", "&lt;!--").replace("-->", "--&gt;").replace(REGION_TAG, "spec-driven-roadmap constitution")
    s = PLACEHOLDER_RE.sub(lambda m: "\\[" + m.group(0)[1:-1] + "\\]", s)
    return re.sub(r"\s+", " ", s).strip()


def code_span(text):
    """`text` as an inline code span whose fence is longer than any backtick run inside it."""
    n = max([len(m) for m in re.findall(r"`+", text)] + [0]) + 1
    return "%s%s%s" % ("`" * n, (" %s " % text) if "`" in text else text, "`" * n)


def load_pack():
    """The principles pack: the text between its two markers. Raises Refused("pack") for a missing or unreadable file, a missing or
    duplicated marker, a block without exactly five `### ` headings, or one that holds a placeholder token or a region marker."""
    text, why = read_small(PACK_PATH, None)
    if why is not None:
        raise Refused("pack", "%s %s (it ships with the skill; there is no empty pack)" % (PACK_SHOWN, why))
    if text.count(PACK_BEGIN) != 1 or text.count(PACK_END) != 1:
        raise Refused("pack", "%s needs exactly one `%s` and one `%s` line (found %d and %d)" % (PACK_SHOWN, PACK_BEGIN, PACK_END, text.count(PACK_BEGIN), text.count(PACK_END)))
    b, e = text.index(PACK_BEGIN), text.index(PACK_END)
    if e < b:
        raise Refused("pack", "%s has its end marker before its begin marker" % PACK_SHOWN)
    block = text[b + len(PACK_BEGIN):e].replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    heads = [ln for ln in sdrlib.strip_fences(block) if ln.startswith("### ")]
    if len(heads) != PACK_HEADINGS:
        raise Refused("pack", "%s holds %d `### ` headings between its markers, expected %d" % (PACK_SHOWN, len(heads), PACK_HEADINGS))
    if PLACEHOLDER_RE.search(block) or REGION_TAG in block:
        raise Refused("pack", "%s holds a bracketed placeholder token or a region marker" % PACK_SHOWN)
    return block


def normalised(text):
    """`text` with CRLF and CR as LF, trailing whitespace off every line and trailing blank lines off the end: the comparison form."""
    return "\n".join(ln.rstrip() for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")).rstrip("\n")


def template_copy(root):
    """(normalised text, None) of the project's own copy of Spec Kit's constitution template, or (None, why) when it is absent, a link,
    not a regular file, over the size limit, not UTF-8, or not the template (it must open with the template heading and hold a
    placeholder token: a user who copied a constitution over it has no template there)."""
    path = os.path.join(root, *TEMPLATE_PATH.split("/"))
    kind = kind_of(path)
    if kind == "absent":
        return None, "is missing"
    if kind != "file":
        return None, "is a %s, not a regular file" % kind
    text, why = read_small(path, os.path.abspath(root))
    if why is not None:
        return None, why
    body = normalised(text)
    lines = [ln for ln in body.split("\n") if ln.strip()]
    if not lines or lines[0] != TEMPLATE_HEADING or not PLACEHOLDER_RE.search(body):
        return None, "is not Spec Kit's constitution template (no `%s` heading or no placeholder token)" % TEMPLATE_HEADING
    return body, None


def is_pristine(root, old):
    """True when `old` is nothing (no file, or only whitespace: that is lost) or equals, after the comparison form of `normalised`, the
    project's own readable copy of Spec Kit's template (`template_copy`). Without such a copy a file is NEVER pristine: its bytes stay
    and the region is appended after them (there is no structural guess: any test short of equality loses some text of a user)."""
    if old is None or not old.strip():
        return True
    ref, _why = template_copy(root)
    return ref is not None and normalised(old) == ref


def split_cells(line):
    """The cells of a table row, split on pipes that are not escaped; an escaped pipe is a pipe."""
    cells = re.split(r"(?<!\\)\|", line.strip().strip("|"))
    return [c.replace("\\|", "|").strip() for c in cells]


def ledger_rows(root):
    """([(state, theme, decision)], path relative to root) of the Cross-Cutting Decisions ledger. Raises Refused("no-ledger") when
    the roadmap file cannot be read, has no such block, or the block has no table rows or a row with no decision column."""
    index = os.path.join(root, "docs", "ROADMAP-INDEX.md")
    rel = "docs/ROADMAP-INDEX.md" if os.path.isfile(index) else "docs/ROADMAP.md"
    text, why = read_small(os.path.join(root, *rel.split("/")), os.path.abspath(root))
    if why is not None:
        raise Refused("no-ledger", "%s %s" % (rel, why))
    check = sdrlib.load_sibling("check-roadmap.py", "check_roadmap")
    block = check.block(text, LEDGER_HEADING)
    if block is None:
        raise Refused("no-ledger", "%s has no `%s` block" % (rel, LEDGER_HEADING))
    lines = block.splitlines()
    start = next((i + 1 for i in range(len(lines) - 1) if lines[i].strip().startswith("|") and sdrlib.is_separator(lines[i + 1])), None)
    rows, body = [], []
    for ln in (lines[start + 1:] if start is not None else []):
        if not ln.strip().startswith("|"):
            break
        body.append(ln)
    for ln in body:
        cells = split_cells(ln)
        if len(cells) < 2:
            raise Refused("no-ledger", "%s: a ledger row has no decision column: %s" % (rel, clean(ln, 80)))
        state = check.row_state(ln)
        decision = one_line(" | ".join(cells[1:]))
        if state == "decided" and not decision:
            state = "not decided"  # silence never promotes a row to a decision
        rows.append((state, one_line(cells[0]), decision))
    if not rows:
        raise Refused("no-ledger", "%s: the `%s` block has no table rows" % (rel, LEDGER_HEADING))
    return rows, rel


def existing_mode(path):
    """The permission bits of an existing file, or None: `sdrlib.write_atomic` makes the new file 0644, so a `.gitignore` or a constitution the person made 0600 would be widened."""
    try:
        return stat.S_IMODE(os.stat(path).st_mode)
    except OSError:
        return None


def restore_mode(path, mode):
    if mode is not None:
        os.chmod(path, mode)


def region_body(rows, rel, pack, cfg):
    """The lines of the region without its begin and end markers and without the version line (the version's hash is over these)."""
    manager_tail = "Decided by the manager under the owner's delegation, not by the owner: do not re-decide; the owner reviews it."

    def bullets(state, tail):
        # a decided row whose decision carries manager mode's mark is never attributed to the owner (#25); the theme is not read
        found = ["- **%s** — %s. Recorded in %s. %s" % (th, d.rstrip(". ") or d, rel, manager_tail if state == "decided" and "Decided by the manager" in d else tail)
                 for s, th, d in rows if s == state]
        return found or ["- none."]
    gate = cfg.get("gate")
    hint = cfg.get("testHint")
    if isinstance(gate, str) and gate.strip() and cfg.get("confirmed") is True:
        command = "The test command is %s." % code_span(one_line(gate))
        if isinstance(hint, str) and hint.strip():
            command += " " + one_line(hint)
    elif isinstance(gate, str) and gate.strip():
        # a guess is never written down as the project's test command: only the user's `confirmed: true` makes it one (this script never writes `confirmed`)
        command = "No test command is confirmed: `docs/process/pipeline.json` names a `gate` but `confirmed` is not true. The user confirms the gate; an agent never does."
    else:
        command = "No test command is confirmed: `docs/process/pipeline.json` has no `gate` on the main branch."
    return (["", "## Roadmap decisions", "",
             "Managed by the roadmap skill from %s. Edit the roadmap, not this region: the next run rewrites it." % rel, "",
             "### Settled decisions", ""]
            + bullets("decided", "Settled by the owner: do not re-decide.")
            + ["", "### Deferred", ""] + bullets("deferred", "Not settled here: a later feature decides it.")
            + ["", "### Not decided", ""] + bullets("not decided", "Do not assume it: stop and report it as a blocker.")
            + ["", "## Principles", ""] + pack.split("\n") + ["", "## Test command", "", command])


def digest8(lines):
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:8]


def find_region(text):
    """(start, end) of the managed region, the begin marker line to the end of the end marker line, or None when there is none.
    Anything but one clean pair (two regions, a missing end marker, a marker out of order, a marker that is not a whole line) is
    Refused("region-malformed")."""
    b, e = text.count(REGION_TAG + " begin"), text.count(REGION_TAG + " end")
    if (b, e) == (0, 0):
        return None
    gate = sdrlib.load_sibling("speckit-gate.py", "speckit_gate")
    outside = "\n".join(ln for _n, ln in gate.visible(text, False))
    if (outside.count(REGION_TAG + " begin"), outside.count(REGION_TAG + " end")) != (b, e):
        raise Refused("region-malformed", "a region marker sits inside a fenced block (or behind an unterminated one): the region would be written inside the user's code; the file was left alone")
    if (b, e) != (1, 1):
        raise Refused("region-malformed", "%d begin and %d end markers: expected one of each, or none; the file was left alone" % (b, e))
    mb = re.search(r"(?m)^" + re.escape(BEGIN_MARK) + r"[ \t]*(?=\r\n|\n|\r|\Z)", text)
    me = re.search(r"(?m)^" + re.escape(END_MARK) + r"[ \t]*(?=\r\n|\n|\r|\Z)", text)
    if not mb or not me or me.start() < mb.start():
        raise Refused("region-malformed", "the markers are not whole lines in order; the file was left alone")
    return mb.start(), me.end()


def constitution_file(root):
    """(path, old text or None). Raises Refused("constitution-unsafe") for a link or a directory in the way, and
    Refused("constitution-unreadable") for a file that cannot be read."""
    for rel in (SPECIFY_DIR, MEMORY_DIR):
        kind = kind_of(os.path.join(root, rel))
        if kind == "absent" and rel == MEMORY_DIR:
            break
        if kind != "dir":
            raise Refused("no-specify-dir" if kind == "absent" else "constitution-unsafe",
                          "%s is %s: the seeder never writes through a link and never creates Spec Kit's directory (run `preflight`)" % (rel, "missing" if kind == "absent" else "a " + kind))
    path = os.path.join(root, CONSTITUTION)
    kind = kind_of(path)
    if kind == "absent":
        return path, None
    if kind != "file":
        raise Refused("constitution-unsafe", "%s is a %s, not a file: it was left alone" % (CONSTITUTION, kind))
    text, why = read_small(path, os.path.abspath(root))
    if why is not None:
        raise Refused("constitution-unreadable", "%s %s: it was left alone" % (CONSTITUTION, why))
    return path, text


def plan_constitution(root):
    """The whole outcome of a `constitution` run without writing: {"path", "old", "new", "n", "hash", "state"} where state is
    `written`-to-be (`changed`), or `same`. Raises Refused."""
    path, old = constitution_file(root)
    problems = []
    pack = rows = None
    try:
        pack = load_pack()
    except Refused as r:
        problems.append((r.key, r.detail))
    try:
        rows, rel = ledger_rows(root)
    except Refused as r:
        problems.append((r.key, r.detail))
    region = None if old is None else find_region(old)
    if problems:
        raise Refused(problems[0][0], "; ".join("%s: %s" % p if i else p[1] for i, p in enumerate(problems)))
    body = region_body(rows, rel, pack, sdrlib.config(root))
    h = digest8(body)
    prev = None
    if region is not None:
        m = VERSION_LINE_RE.search(old[region[0]:region[1]])
        prev = (int(m.group(1)), m.group(2)) if m else None
    n = 1 if prev is None else (prev[0] if prev[1] == h else prev[0] + 1)
    eol = "\r\n" if old is not None and old.count("\r\n") * 2 > old.count("\n") else "\n"
    text = eol.join([BEGIN_MARK, "**Region version**: 1.%d.0 (%s)" % (n, h)] + body + [END_MARK])
    pristine = region is None and is_pristine(root, old)
    if region is not None:
        new = old[:region[0]] + text + old[region[1]:]
    elif pristine:
        day = sdrlib.today()
        new = eol.join(["# %s Constitution" % (one_line(os.path.basename(root)) or "Project"), "", text, "",
                        "**Version**: 1.0.0 | **Ratified**: %s | **Last Amended**: %s" % (day, day), ""])
    else:
        if sdrlib.load_sibling("speckit-gate.py", "speckit_gate").open_fence(old):
            raise Refused("region-malformed", "the file ends inside an unterminated fenced block: the region would be written inside the user's code; the file was left alone")
        lead = "" if old.endswith(("\n", "\r")) else eol
        new = old + lead + eol + text + eol
    return {"path": path, "old": old, "new": new, "n": n, "hash": h, "region": region is not None, "template": pristine and old is not None and bool(old.strip())}


def remove_stale_temps(directory):
    """Remove the temporaries a killed `write_atomic` left in `directory`: only names of its own pattern, only regular files (a link or a
    directory of that name is not ours), only directly inside `directory`. The seed lock is held, so no other seeder is mid-write."""
    for name in sorted(os.listdir(directory)):
        path = os.path.join(directory, name)
        if TEMP_RE.fullmatch(name) and kind_of(path) == "file":
            os.unlink(path)


def cmd_constitution(args):
    root = os.path.abspath(args.root)
    require_repo(root, "write the constitution")
    try:
        if args.check:
            plan = plan_constitution(root)
            if plan["old"] is None or not plan["region"]:
                raise Refused("constitution-stale", "%s has no managed region yet" % CONSTITUTION)
            if plan["new"] != plan["old"]:
                raise Refused("constitution-stale", "the region would change (the ledger, the pack, the test command or the file was edited)")
            return finish_constitution(args, None, plan, "unchanged")
        with seed_lock(root):
            plan = plan_constitution(root)
            os.makedirs(os.path.dirname(plan["path"]), exist_ok=True)  # `.specify/memory` may be absent (the check allows it): never a crash
            if plan["new"] == plan["old"]:
                return finish_constitution(args, None, plan, "unchanged")
            for directory in (os.path.dirname(plan["path"]), os.path.join(root, SPECIFY_DIR)):
                remove_stale_temps(directory)
            mode = existing_mode(plan["path"])
            sdrlib.write_atomic(plan["path"], plan["new"])
            restore_mode(plan["path"], mode)
        return finish_constitution(args, None, plan, "written")
    except Refused as r:
        return finish_constitution(args, r, None, None)


def finish_constitution(args, refused, plan, result):
    code = 1 if refused else 0
    version = None if plan is None else "1.%d.0 (%s)" % (plan["n"], plan["hash"])
    text = "constitution %s" % result if code == 0 else "constitution refused (%s)" % refused.key
    if args.json:
        say(sdrlib.canonical({"exit": code, "result": result, "version": version,
                              "refused": [] if refused is None else [{"key": refused.key, "detail": refused.detail}]}))
        say("%s: %s" % (NAME, text), sys.stderr)
        return code
    if refused:
        say("refused: %s: %s" % (refused.key, refused.detail))
    else:
        say("constitution: region version %s" % version)
        say(result)
        if plan is not None and plan["template"] and result == "written":
            say("%s was Spec Kit's untouched template (equal to %s): replaced by the skeleton" % (CONSTITUTION, TEMPLATE_PATH))
    sdrlib.summary(NAME, text)
    return code


# ---------------------------------------------------------------------------
# owed
# ---------------------------------------------------------------------------


def build_order_names(root):
    """The feature names of docs/roadmap*.txt, read as status-block.py reads them (one per line, blank and `#` lines aside, a byte-order mark
    dropped). A file that is not a regular UTF-8 text file (a FIFO is never opened for a wait, a directory, bytes that are not UTF-8) is
    exit 2: a list of owed paths built on a guess at the block's end would be a partial one."""
    names = set()
    for path in sorted(sdrlib.names_matching(os.path.join(root, "docs"), "roadmap*.txt")):
        rel = "docs/" + os.path.basename(path)
        text, why = read_small(path, root) if kind_of(path) == "file" else (None, "is not a regular file")
        if why is not None:
            raise seed_cannot("cannot list what is owed: the build order %s %s" % (clean(rel), why))
        names.update(ln.strip() for ln in re.split(r"\r\n|\r|\n", text.lstrip("\ufeff")) if ln.strip() and not ln.lstrip().startswith("#"))
    return names


def outside_status(text, root):
    """`text` with its `## Status` block taken out, cut by status-block.py's own rule (the block ends at the next `#`/`##` heading or at a
    feature's `###` entry, fence-aware), the feature names read from root's docs/roadmap*.txt; the whole text when it has no block."""
    sb = sdrlib.load_sibling("status-block.py", "status_block")
    lines = text.split("\n")
    start, end = sb.locate(lines, build_order_names(root))
    return "\n".join(lines if start is None else lines[:start] + lines[end:])


def roadmap_owed(root, rel, code):
    """Whether the roadmap file `rel`, which `git status` lists with the two-letter `code`, is owed: new, deleted, unreadable, or
    different from HEAD's copy outside its `## Status` block."""
    path = os.path.join(root, *rel.split("/"))
    if code == "??" or kind_of(path) != "file":
        return True
    head = sdrlib.git(root, "show", "HEAD:" + rel, literal=True)
    if head.rc != 0:
        return True
    text, why = read_small(path, root)
    if why is not None:
        return True
    try:
        old = head.out.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return outside_status(old, root) != outside_status(text, root)


def owed_paths(root):
    """The paths item 2c owes, in this order: OWED_TOPS that a listed path starts with, then the owed roadmap files, sorted."""
    r = sdrlib.git(root, "--no-optional-locks", "status", "--porcelain=v1", "-z", "--untracked-files=normal", "--no-renames", "--", *(OWED_TOPS + OWED_ROADMAP_SPECS))
    if r.rc != 0:
        raise seed_cannot("cannot list what is owed: git status failed: %s%s" % (clean(r.err), sdrlib.repository_refusal(root)))
    tops, roadmaps = set(), set()
    for entry in r.out.decode("utf-8", "surrogateescape").split("\0"):
        if len(entry) < 4:
            continue
        code, rel = entry[:2], entry[3:].rstrip("/")
        if rel == FEATURE_JSON:
            continue
        top = next((t for t in OWED_TOPS if rel == t or rel.startswith(t + "/")), None)
        if top is not None:
            tops.add(top)
            continue
        if not OWED_ROADMAP_RE.fullmatch(rel):
            continue
        shown = clean(rel.encode("utf-8", "surrogateescape").decode("utf-8", "backslashreplace").replace("\n", "\\n").replace("\t", "\\t"))
        if any("\udc80" <= ch <= "\udcff" for ch in rel):
            raise seed_cannot("cannot list what is owed: the roadmap file %s has a name that is not UTF-8: rename it" % shown)
        if OWED_NAME_CTRL_RE.search(rel):
            raise seed_cannot("cannot list what is owed: the roadmap file %s has a control character in its name: rename it" % shown)
        if roadmap_owed(root, rel, code):
            roadmaps.add(rel)
    return [t for t in OWED_TOPS if t in tops] + sorted(roadmaps)


def cmd_owed(args):
    root = os.path.abspath(args.root)
    require_repo(root, "list what is owed")
    owed = owed_paths(root)
    if args.json:
        say(sdrlib.canonical({"exit": 0, "owed": owed}))
    else:
        for rel in owed:
            say(rel)
    # the summary line goes to stderr: stdout holds the owed paths and nothing else (the seed's text reads every line as one)
    say("%s: %s" % (NAME, "owed: %d path(s)" % len(owed) if owed else "owed: nothing"), sys.stderr)
    return 0


# ---------------------------------------------------------------------------
# The command line
# ---------------------------------------------------------------------------


SHARD_RE = re.compile(r"([1-9][0-9]*)/([1-9][0-9]*)", re.ASCII)   # --shard I/N: plain decimal integers, no sign, no leading zero
SHARD_MAX = 16


def shard_arg(text):
    """(I, N) of `--shard I/N`: integers with 1 <= I <= N and 2 <= N <= SHARD_MAX; anything else is a usage error (exit 2)."""
    m = SHARD_RE.fullmatch(text or "")
    if not m or not (2 <= int(m.group(2)) <= SHARD_MAX and 1 <= int(m.group(1)) <= int(m.group(2))):
        raise seed_cannot("usage: --shard takes I/N, integers with 1 <= I <= N and 2 <= N <= %d, not %r" % (SHARD_MAX, clean(text)))
    return int(m.group(1)), int(m.group(2))


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise seed_cannot("usage: %s" % message)


def build_parser():
    ap = Parser(prog=NAME, description="Prepares a project for Spec Kit: preflight, the constitution's managed region, the feature pointer.")
    ap.add_argument("--selftest", action="store_true", help="run the self-test: every case and every planted defect")
    ap.add_argument("--only", default=None, help="with --selftest: only the cases whose name contains TEXT")
    ap.add_argument("--quick", action="store_true", help="with --selftest: skip running the planted defects (the plant table is still checked)")
    ap.add_argument("--shard", default=None, metavar="I/N", help="with --selftest (never with --only): run part I of N (2 <= N <= 16): the cases whose name hashes to I and the planted defects whose first killer is one of them, each with all its killers")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("preflight", help="judge the install; print the pinned install command when it is missing (never runs it)")
    p.add_argument("--root", default=".")
    p.add_argument("--fix-gitignore", action="store_true")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("constitution", help="write the managed region of the constitution")
    p.add_argument("--root", default=".")
    p.add_argument("--check", action="store_true")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("pointer", help="write .specify/feature.json")
    p.add_argument("feature")
    p.add_argument("--root", default=".")
    p.add_argument("--json", action="store_true")
    p.add_argument("--state", action="store_true", help="write no file of the project: print the state the pointer rule reads for the feature (a feature merged into the main branch and done there is `done`, even from a feature branch); while it runs it may hold a throwaway git worktree in the temporary folder, removed before it ends unless it is killed or git cannot remove it")
    p = sub.add_parser("owed", help="write nothing: on exit 0, stdout holds only the paths the person's setup commit owes, one per line (Spec Kit's install, the root .gitignore, the roadmap files that differ from HEAD outside ## Status); the summary line goes to stderr")
    p.add_argument("--root", default=".")
    p.add_argument("--json", action="store_true")
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.shard is not None:   # checked before anything runs: a shard is a fixed part of the whole self-test, never of a selection
        if not args.selftest:
            raise seed_cannot("usage: --shard needs --selftest (it chooses one part of the self-test)")
        if args.only is not None:
            raise seed_cannot("usage: --shard and --only cannot be given together (a shard is a fixed part of every case and planted defect)")
        args.shard = shard_arg(args.shard)
    if args.selftest:
        with sdrlib.git_isolation():  # the selftest's repositories are its own, whatever the caller's GIT_* and TMPDIR are
            return selftest(args)
    if args.cmd is None:
        raise seed_cannot("usage: a subcommand is required (preflight, constitution, pointer, owed)")
    if args.cmd == "preflight":
        return cmd_preflight(args)
    if args.cmd == "pointer":
        return cmd_pointer(args)
    if args.cmd == "owed":
        return cmd_owed(args)
    return cmd_constitution(args)


def entry(argv=None):
    """The process entry: main under the guard; a signal that unwound `done_on_main` ends the run with 128 + the signal."""
    try:
        return sdrlib.guard(NAME, main, argv)
    except sdrlib.Terminated as sig:
        sdrlib.summary(NAME, "terminated by signal %d" % sig.signum)
        return 128 + sig.signum


def plant_table_problems(plants, case_names):
    """The problems of a planted-defect table, in plant order (within one plant: an id used twice, no killer at all, a killer that is no case)."""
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

import contextlib
import io
import signal
import time
import subprocess
import types

MARKER_LINE = "#@@" + "SELFTEST" + "@@"
SELFTEST_FILE = os.path.abspath(__file__)
SCRIPTS_DIR = os.path.dirname(SELFTEST_FILE)

TEMPLATE = """# [PROJECT_NAME] Constitution
<!-- Example: Spec Constitution, TaskFlow Constitution, etc. -->

## Core Principles

### [PRINCIPLE_1_NAME]
<!-- Example: I. Library-First -->
[PRINCIPLE_1_DESCRIPTION]
<!-- Example: Every feature starts as a standalone library; Libraries must be self-contained, independently testable, documented; Clear purpose required - no organizational-only libraries -->

### [PRINCIPLE_2_NAME]
<!-- Example: II. CLI Interface -->
[PRINCIPLE_2_DESCRIPTION]
<!-- Example: Every library exposes functionality via CLI; Text in/out protocol: stdin/args → stdout, errors → stderr; Support JSON + human-readable formats -->

### [PRINCIPLE_3_NAME]
<!-- Example: III. Test-First (NON-NEGOTIABLE) -->
[PRINCIPLE_3_DESCRIPTION]
<!-- Example: TDD mandatory: Tests written → User approved → Tests fail → Then implement; Red-Green-Refactor cycle strictly enforced -->

### [PRINCIPLE_4_NAME]
<!-- Example: IV. Integration Testing -->
[PRINCIPLE_4_DESCRIPTION]
<!-- Example: Focus areas requiring integration tests: New library contract tests, Contract changes, Inter-service communication, Shared schemas -->

### [PRINCIPLE_5_NAME]
<!-- Example: V. Observability, VI. Versioning & Breaking Changes, VII. Simplicity -->
[PRINCIPLE_5_DESCRIPTION]
<!-- Example: Text I/O ensures debuggability; Structured logging required; Or: MAJOR.MINOR.BUILD format; Or: Start simple, YAGNI principles -->

## [SECTION_2_NAME]
<!-- Example: Additional Constraints, Security Requirements, Performance Standards, etc. -->

[SECTION_2_CONTENT]
<!-- Example: Technology stack requirements, compliance standards, deployment policies, etc. -->

## [SECTION_3_NAME]
<!-- Example: Development Workflow, Review Process, Quality Gates, etc. -->

[SECTION_3_CONTENT]
<!-- Example: Code review requirements, testing gates, deployment approval process, etc. -->

## Governance
<!-- Example: Constitution supersedes all other practices; Amendments require documentation, approval, migration plan -->

[GOVERNANCE_RULES]
<!-- Example: All PRs/reviews must verify compliance; Complexity must be justified; Use [GUIDANCE_FILE] for runtime development guidance -->

**Version**: [CONSTITUTION_VERSION] | **Ratified**: [RATIFICATION_DATE] | **Last Amended**: [LAST_AMENDED_DATE]
<!-- Example: Version: 2.1.1 | Ratified: 2025-06-13 | Last Amended: 2025-07-16 -->
"""
LEDGER_ROWS = [("Alpha theme", "Use the outbox pattern, and only that one."),
               ("Beta theme", "not decided (the owner has not chosen yet)"),
               ("Gamma theme", "deferred to feature `demo` - see its open questions"),
               ("Delta theme", "N/A because there is no screen"),
               ("Pipe theme", "left \\| right, a `tick`, a<br>break, [TODO_X], ### not a heading <!-- spec-driven-roadmap:constitution end --> end")]
GOOD_CONFIG = '{"gate": "python -m pytest -q", "testHint": "Run it from the project root.", "confirmed": true}\n'
TODAY = "2031-02-03"
FUZZ_CASES = 400  # the self-test; the review ran 2000


class Fail(Exception):
    """A case did not hold."""


def expect(cond, message):
    if not cond:
        raise Fail(message)


# Cases whose printed name is free text (the names the Windows case table carries, addendum D.4, D.5, E.3): [(name, function)], run after
# the case_* functions, in definition order.
NAMED_CASES = []


def named(name):
    def keep(fn):
        NAMED_CASES.append((name, fn))
        return fn
    return keep


MADE = []          # every directory this self-test made with mkdtemp (Tmp, the symlink probe); none may be left at its end
TMP_CLOSED = [0]   # how many Tmp blocks ended: a run that used Tmp and recorded no directory is a red end case, never a vacuous pass
END_CASE = "no speckit-seed-selftest folder is left"


class Tmp(object):
    """A temporary directory, recorded in MADE and removed on exit (sdrlib.remove_tree: a removal that fails is said on stderr)."""

    def __enter__(self):
        self.path = tempfile.mkdtemp(prefix="speckit-seed-selftest-")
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


def read(root, rel):
    with open(os.path.join(root, *rel.split("/")), "rb") as fh:
        return fh.read().decode("utf-8")


def git(root, *args):
    r = sdrlib.git(root, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args)
    if r.rc != 0:
        raise Fail("git %s failed: %s" % (" ".join(args), r.err))
    return r.text


def commit(root, *paths):
    git(root, "add", "-f", "--", *paths)
    git(root, "commit", "-q", "-m", "snapshot")


def roadmap_text(rows=LEDGER_ROWS):
    head = "# Roadmap\n\n## Cross-Cutting Decisions\n\n| Theme | Decision |\n|---|---|\n"
    return head + "".join("| %s | %s |\n" % r for r in rows) + "\n## Features\n\n### demo\n\n- **objective** - build it.\n\n### other\n\n- **objective** - build the other.\n"


def project(tmp, tracked=True, skill=True, ignore=True, specify=True, roadmap=None, config=GOOD_CONFIG, constitution=TEMPLATE, branch="main"):
    """A real git repository in tmp/proj: a Spec Kit install (tracked, unless told otherwise), a roadmap with a ledger of every
    state, a pipeline.json on main, and the pointer file ignored."""
    root = os.path.join(tmp, "proj")
    os.makedirs(root)
    git(root, "init", "-q", "-b", branch)
    paths = ["docs"]
    if specify:
        put(root, CONSTITUTION, constitution)
        put(root, TEMPLATE_PATH, TEMPLATE)  # a real install carries the template next to the constitution
    if skill:
        put(root, SPECIFY_SKILL, "Run the command. A hook named before_specify is mentioned in this prose.\n")
    put(root, "docs/ROADMAP.md", roadmap if roadmap is not None else roadmap_text())
    if config is not None:
        put(root, "docs/process/pipeline.json", config)
    if ignore:
        put(root, ".gitignore", GITIGNORE_LINE + "\n")
        paths.append(".gitignore")
    if tracked:
        paths += [p for p in (".specify", ".claude") if os.path.exists(os.path.join(root, p))]
    commit(root, *paths)
    return root


def run_main(argv):
    """(exit code, stdout, stderr) of main(argv) under the same guard the script runs in."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = sdrlib.guard(NAME, main, argv)
    return code, out.getvalue(), err.getvalue()


def seed(root, *argv):
    return run_main(list(argv) + ["--root", root])


def refused(out):
    return [ln.split(":")[1].strip() for ln in out.splitlines() if ln.startswith("refused: ")]


@contextlib.contextmanager
def patched(name, value):
    old = globals()[name]
    globals()[name] = value
    try:
        yield
    finally:
        globals()[name] = old


@contextlib.contextmanager
def environ(**kw):
    saved = {k: os.environ.get(k) for k in kw}
    os.environ.update({k: v for k, v in kw.items() if v is not None})
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


@contextlib.contextmanager
def watching():
    """Yields the list of everything the code under test starts that is not git: another process (`subprocess`, `os.system`,
    `os.popen`, `os.exec*`, `os.spawn*`, `os.posix_spawn*`) and every way to reach a network (`socket`, `urllib`, `http.client`). Each
    one is recorded and refused with an OSError, so a defect that reaches for one is caught and never really runs."""
    import socket
    import urllib.request
    import http.client
    events, saved = [], []

    def swap(obj, name, fn):
        saved.append((obj, name, getattr(obj, name)))
        setattr(obj, name, fn)

    def trap(label):
        def refuse(*_a, **_k):
            events.append(label)
            raise OSError("%s is not allowed here" % label)
        return refuse
    git_path, real_init = sdrlib.git_bin(), subprocess.Popen.__init__

    def popen_init(self, args, *a, **k):
        argv = list(args) if isinstance(args, (list, tuple)) else [args]
        if k.get("shell") or not argv or str(argv[0]) != git_path:
            events.append("subprocess: %s" % clean(argv[:2], 60))
            raise OSError("a process other than git is not allowed here")
        real_init(self, args, *a, **k)
    swap(subprocess.Popen, "__init__", popen_init)
    for name in dir(os):
        if name.startswith(("exec", "spawn", "posix_spawn")) or name in ("system", "popen"):
            swap(os, name, trap("os." + name))
    for obj, name in ((socket.socket, "connect"), (socket.socket, "connect_ex"), (socket, "create_connection"), (socket, "getaddrinfo"),
                      (urllib.request, "urlopen"), (http.client.HTTPConnection, "connect"), (http.client.HTTPConnection, "request")):
        swap(obj, name, trap("%s.%s" % (getattr(obj, "__name__", "socket"), name)))
    try:
        yield events
    finally:
        for obj, name, fn in reversed(saved):
            setattr(obj, name, fn)


@contextlib.contextmanager
def disk_dies_midway(root):
    """Yields the list of writes cut short. Every write to a file inside `root` (not the git directory) puts half its bytes down and
    then fails, as a killed process or a full disk does: through `os.write` and through a file opened by `open`. What a writer did
    to the file it was replacing is then what the case judges."""
    import builtins
    import errno
    hits = []
    real_write, real_open = os.write, builtins.open
    base = os.path.realpath(root) + os.sep

    def inside(path):
        p = os.path.realpath(path)
        return p.startswith(base) and (os.sep + ".git" + os.sep) not in p

    def write(fd, data):
        try:
            path = os.readlink("/proc/self/fd/%d" % fd)
        except OSError:
            path = ""
        if path and inside(path) and len(data) > 8:
            real_write(fd, bytes(data)[:len(data) // 2])
            hits.append(path)
            raise OSError(errno.EIO, "the disk died midway")
        return real_write(fd, data)

    class Dying(object):
        def __init__(self, fh):
            self.fh = fh

        def write(self, data):
            self.fh.write(data[:len(data) // 2])
            self.fh.flush()
            hits.append(self.fh.name)
            raise OSError(errno.EIO, "the disk died midway")

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.fh.close()

        def __getattr__(self, name):
            return getattr(self.fh, name)

    def opener(file, mode="r", *a, **k):
        fh = real_open(file, mode, *a, **k)
        if isinstance(file, (str, bytes, os.PathLike)) and set(mode) & set("wax+") and inside(os.fsdecode(file)):
            return Dying(fh)
        return fh
    os.write, builtins.open = write, opener
    try:
        yield hits
    finally:
        os.write, builtins.open = real_write, real_open


def with_project(fn, **kw):
    with Tmp() as tmp:
        return fn(project(tmp, **kw), tmp)


# ---------------------------------------------------------------------------
# preflight
# ---------------------------------------------------------------------------


def case_preflight_passes_a_good_project():
    def go(root, tmp):
        code, out, _e = seed(root, "preflight")
        expect(code == 0 and out.strip().endswith("speckit-seed: preflight ok") and not refused(out), "a good project gave %d: %s" % (code, out))
    with_project(go)


def case_preflight_specify_untracked():
    def go(root, tmp):
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and "specify-untracked" in refused(out) and "skills-untracked" in refused(out), "untracked .specify and skills gave %d %s" % (code, refused(out)))
    with_project(go, tracked=False)


def case_preflight_an_absent_constitution_is_its_own_key_and_the_order_ends_green():
    def go(root, tmp):
        git(root, "rm", "-q", CONSTITUTION)
        git(root, "commit", "-q", "-m", "no constitution yet")
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and refused(out) == ["constitution-missing"], "an absent constitution gave %d %s" % (code, refused(out)))
        expect("speckit-seed.py constitution" in out and "commit" in out and "not tracked" not in out, "the refusal does not say how to go on: %s" % out)
        code, out, _e = seed(root, "constitution")
        expect(code == 0 and os.path.isfile(os.path.join(root, CONSTITUTION)), "constitution did not write the file: %d %s" % (code, out))
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and refused(out) == ["specify-untracked"], "a written, uncommitted constitution is the untracked refusal: %d %s" % (code, refused(out)))
        git(root, "add", CONSTITUTION)
        git(root, "commit", "-q", "-m", "constitution")
        code, out, _e = seed(root, "preflight")
        expect(code == 0, "install check, constitution, commit, preflight did not end in exit 0: %d %s" % (code, out))
    with_project(go)


def case_preflight_skills_untracked_and_missing():
    def go(root, tmp):
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and refused(out) == ["no-skills"], "no skill file gave %d %s" % (code, refused(out)))
    with_project(go, skill=False)

    def untracked(root, tmp):
        put(root, ".claude/skills/speckit-plan/SKILL.md", "x\n")
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and refused(out) == ["skills-untracked"], "an untracked sibling skill gave %d %s" % (code, refused(out)))
    with_project(untracked)


def add_ignore(root, line):
    put(root, ".gitignore", read(root, ".gitignore") + line + "\n")
    commit(root, ".gitignore")


def case_preflight_ignored_and_untracked_install_files():
    """A file that an ignore rule hides from `git add` is still absent from a lane worktree: it is refused, with its path."""
    def scripts(root, tmp):
        put(root, ".specify/scripts/helper.sh", "echo\n")
        add_ignore(root, ".specify/scripts/")
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and refused(out) == ["specify-untracked"] and ".specify/scripts/helper.sh" in out, "an ignored, untracked .specify/scripts gave %d %s" % (code, out))
    with_project(scripts)

    def skill(root, tmp):
        put(root, ".claude/skills/speckit-plan/SKILL.md", "plan\n")
        add_ignore(root, ".claude/skills/speckit-plan/")
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and refused(out) == ["skills-untracked"] and "speckit-plan/SKILL.md" in out, "an ignored, untracked sibling skill gave %d %s" % (code, out))
    with_project(skill)

    def many(root, tmp):
        for i in range(6):
            put(root, ".specify/scripts/f%d.sh" % i, "x\n")
        add_ignore(root, ".specify/scripts/")
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and "(and 3 more)" in out, "only the first few paths are shown, with the rest counted: %s" % out)
    with_project(many)

    def a_link(root, tmp):
        put(tmp, "elsewhere.txt", "x\n")
        os.makedirs(os.path.join(root, ".specify", "scripts"), exist_ok=True)
        if not symlink_or_not_run(tmp, os.path.join(root, ".specify", "scripts", "linked-dir"), "preflight_ignored_and_untracked_install_files"):
            return
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and refused(out) == ["specify-untracked"] and "linked-dir" in out, "an untracked symlink to a directory gave %d %s" % (code, out))
    with_project(a_link)

    def tracked_but_ignored(root, tmp):
        put(root, ".specify/scripts/helper.sh", "echo\n")
        add_ignore(root, ".specify/scripts/")
        commit(root, ".specify/scripts")
        code, out, _e = seed(root, "preflight")
        expect(code == 0, "a tracked file that an ignore rule also matches is fine, gave %d %s" % (code, out))
    with_project(tracked_but_ignored)

    def spec_kits_own_ignore(root, tmp):
        put(root, ".specify/.gitignore", "integrations/packages/\nextensions/*/local-config.yml\n")
        commit(root, ".specify")
        put(root, ".specify/integrations/packages/p.txt", "x\n")
        put(root, ".specify/extensions/foo/local-config.yml", "x\n")
        code, out, _e = seed(root, "preflight")
        expect(code == 0, "what Spec Kit's own .specify/.gitignore keeps local is not refused, gave %d %s" % (code, out))
        put(root, ".specify/integrations/other.txt", "x\n")
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and refused(out) == ["specify-untracked"], "a file that is not ignored by it is refused: %d %s" % (code, out))
    with_project(spec_kits_own_ignore)

    def stale_temporary(root, tmp):
        put(root, ".specify/memory/.tmp-4242-0a1b2c3d", "half a write")
        code, out, _e = seed(root, "preflight")
        expect(code == 0 and "WARNING stale-temp: " in out and "directly in .specify/ and .specify/memory/" in out, "a leftover temporary of the seeder is a warning, not a refusal: %d %s" % (code, out))
        put(root, ".specify/memory/.tmp-notmine", "x")
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and refused(out) == ["specify-untracked"], "a file that is not the seeder's temporary pattern still counts: %d %s" % (code, out))
    with_project(stale_temporary)


def case_preflight_specify_gitignore_exempts_only_its_four_patterns():
    """Spec Kit's `.specify/.gitignore` is safe to edit: a line of the user's there must not hide an untracked file from the check."""
    variants = (("a star", "*\n"), ("a directory", "templates/\n"), ("a star and a negation", "*\n!templates/new.md\n"),
                ("the four patterns then a star", "\n".join(SPECIFY_LOCAL_PATTERNS) + "\n*\n"), ("a templates glob", "templates/*.md\n"))
    for label, content in variants:
        def go(root, tmp, content=content, label=label):
            put(root, ".specify/.gitignore", content)
            put(root, ".specify/templates/new.md", "x\n")
            git(root, "add", "-f", ".specify")
            git(root, "commit", "-q", "-m", "ignore")
            git(root, "rm", "-q", "--cached", "-r", ".specify/templates")
            git(root, "commit", "-q", "-m", "drop the templates from the index")
            code, out, _e = seed(root, "preflight")
            expect(code == 1 and refused(out) == ["specify-untracked"] and ".specify/templates/" in out, "%s: templates dropped from the index gave %d %s" % (label, code, out))
        with_project(go)

    def nested(root, tmp):
        put(root, ".specify/templates/.gitignore", "*\n")
        git(root, "add", "-f", ".specify")
        git(root, "commit", "-q", "-m", "x")
        git(root, "rm", "-q", "--cached", ".specify/templates/constitution-template.md")
        git(root, "commit", "-q", "-m", "drop")
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and refused(out) == ["specify-untracked"], "a nested .gitignore hid an untracked template: %d %s" % (code, out))
    with_project(nested)

    def info_exclude(root, tmp):
        git(root, "rm", "-q", "--cached", ".specify/templates/constitution-template.md")
        git(root, "commit", "-q", "-m", "drop")
        put(root, ".git/info/exclude", read(root, ".git/info/exclude") + "templates/\n")
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and refused(out) == ["specify-untracked"], "an exclude file hid an untracked template: %d %s" % (code, out))
    with_project(info_exclude)

    def each_of_the_four(root, tmp):
        put(root, ".specify/.gitignore", "\n".join(SPECIFY_LOCAL_PATTERNS) + "\n")
        git(root, "add", "-f", ".specify")
        git(root, "commit", "-q", "-m", "four")
        for rel in (".specify/extensions/x/local-config.yml", ".specify/integrations/packages/p.txt", ".specify/integrations/packages.json"):
            put(root, rel, "x\n")
        code, out, _e = seed(root, "preflight")
        expect(code == 0, "a file of one of the four patterns is local state, gave %d %s" % (code, out))
    with_project(each_of_the_four)


def case_preflight_untracked_junk_is_refused_with_its_name_and_the_choice():
    def go(root, tmp):
        put(root, ".specify/.DS_Store", "x")
        put(root, ".claude/skills/speckit-specify/__pycache__/a.pyc", "x")
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and refused(out) == ["specify-untracked", "skills-untracked"], "junk gave %d %s" % (code, refused(out)))
        expect(".specify/.DS_Store" in out and "__pycache__/a.pyc" in out, "the files are not named: %s" % out)
        expect(out.count("track it (`git add -f <path>` and commit) or delete it") == 2, "the choice is not offered for both: %s" % out)
    with_project(go)


def case_preflight_extensions_present_says_what_to_do():
    def go(root, tmp):
        put(root, EXTENSIONS_YML, "installed:\n  - foo\n")
        commit(root, ".specify")
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and refused(out) == ["extensions-present"], "gave %d %s" % (code, out))
        expect("inspect the file" in out and "NO extensions" in out and "change request" in out, "the refusal does not say what to do: %s" % out)
    with_project(go)


def case_preflight_warns_when_the_template_copy_is_unusable():
    def absent(root, tmp):
        os.remove(os.path.join(root, TEMPLATE_PATH))
        git(root, "rm", "-q", "--cached", TEMPLATE_PATH)
        git(root, "commit", "-q", "-m", "drop the copy")
        code, out, _e = seed(root, "preflight")
        expect(code == 0 and "WARNING no-template-copy: " in out and "only placeholders" in out, "a missing copy is a warning, not a refusal: %d %s" % (code, out))
    with_project(absent)

    def fine(root, tmp):
        code, out, _e = seed(root, "preflight")
        expect(code == 0 and "no-template-copy" not in out, "a healthy copy warned: %d %s" % (code, out))
    with_project(fine)

    def not_a_template(root, tmp):
        put(root, TEMPLATE_PATH, "# Our rules\nBe kind.\n")
        commit(root, ".specify")
        code, out, _e = seed(root, "preflight")
        expect(code == 0 and "WARNING no-template-copy: " in out and "is not Spec Kit's constitution template" in out, "a copy that is not the template gave %d %s" % (code, out))
    with_project(not_a_template)


def case_constitution_without_a_usable_template_copy_never_replaces():
    """No readable, regular, in-limit, UTF-8 copy that holds the heading and a token: nothing is pristine, the user's bytes stay."""
    if symlink_privilege_missing("constitution_without_a_usable_template_copy_never_replaces"):  # addendum D.4: machine-dependent
        return
    tokens = list(PLACEHOLDER_RE.findall(TEMPLATE))
    in_order = "\n".join([TEMPLATE_HEADING] + [t for t in dict.fromkeys(tokens) if t != "[PROJECT_NAME]"]) + "\n"
    users = (("the whole template", TEMPLATE), ("tokens in order with text after one", in_order.replace("[GOVERNANCE_RULES]", "[GOVERNANCE_RULES] Amend only by PR.")),
             ("the template with a user comment", TEMPLATE.replace("[PRINCIPLE_1_NAME]", "[PRINCIPLE_1_NAME]\n<!-- Example: never on Fridays -->")))

    def break_copy(how, root, tmp):
        path = os.path.join(root, *TEMPLATE_PATH.split("/"))
        if how == "absent":
            os.remove(path)
        elif how == "symlink":
            os.remove(path)
            put(tmp, "real-template.md", TEMPLATE)
            os.symlink(os.path.join(tmp, "real-template.md"), path)
        elif how == "huge":
            put(root, TEMPLATE_PATH, TEMPLATE + "x" * (MAX_FILE_BYTES + 1))
        elif how == "not utf8":
            put(root, TEMPLATE_PATH, TEMPLATE.encode("utf-8") + b"\xff\xfe")
        elif how == "no heading":
            put(root, TEMPLATE_PATH, TEMPLATE.replace(TEMPLATE_HEADING, "# Title"))
        elif how == "no token":
            put(root, TEMPLATE_PATH, "# [PROJECT_NAME] Constitution\nplain\n".replace("[PROJECT_NAME]", "Name"))
        elif how == "a directory":
            os.remove(path)
            os.makedirs(path)
    for how in ("absent", "symlink", "huge", "not utf8", "no heading", "no token", "a directory"):
        for label, text in users:
            def go(root, tmp, how=how, label=label, text=text):
                put(root, CONSTITUTION, text)
                break_copy(how, root, tmp)
                before = read_bytes(root, CONSTITUTION)
                code, out, _e = constitution(root)
                after = read_bytes(root, CONSTITUTION)
                expect(code == 0 and after.startswith(before) and after.count(BEGIN_MARK.encode()) == 1, "%s, copy %s: the user's bytes were not kept (code %d): %r" % (label, how, code, after[:80]))
            with_project(go)

    def user_copied_a_constitution_over_the_copy(root, tmp):
        mine = "# Acme rules\n\nRule 1: never push on Fridays.\n"
        put(root, TEMPLATE_PATH, mine)
        put(root, CONSTITUTION, mine)
        code, out, _e = constitution(root)
        expect(code == 0 and read(root, CONSTITUTION).startswith(mine + "\n" + BEGIN_MARK), "a constitution equal to a copy that is not the template was replaced: %r" % read(root, CONSTITUTION)[:80])
    with_project(user_copied_a_constitution_over_the_copy)

    def whitespace_only(root, tmp):
        for blank in ("   \n\n\t\n", "  \n", "\r\n\r\n"):
            put(root, CONSTITUTION, blank)
            code, out, _e = constitution(root)
            expect(code == 0 and read(root, CONSTITUTION).startswith("# proj Constitution") and "untouched template" not in out, "a whitespace-only constitution %r was not replaced by the skeleton: %d %s" % (blank, code, out))
    with_project(whitespace_only)

    def says_so(root, tmp):
        code, out, _e = constitution(root)
        expect(code == 0 and "was Spec Kit's untouched template" in out, "the output does not say the template was recognised: %s" % out)
        code, out, _e = constitution(root)
        expect("untouched template" not in out, "an unchanged run says it again: %s" % out)
    with_project(says_so)


def case_constitution_no_copy_fuzz():
    """The 3000 case run of the second review, kept at a size a self-test can afford: with no copy of the template, in every case the
    original bytes are an exact prefix of the output (nothing is pristine but whitespace)."""
    pieces = ["Rule 1: never push on Fridays.", "[PROJECT_NAME]", "[GOVERNANCE_RULES] Amend only by PR.", "[PRINCIPLE_1_NAME]", "[LAST_AMENDED_DATE]", "[TODO_X]", "## Core Principles",
              "## Governance", "### [PRINCIPLE_1_NAME]", "<!-- Example: II. CLI Interface -->", "<!-- Example: ours, kept -->", "# [PROJECT_NAME] Constitution", "", "  ", "café ✓"]
    with Tmp() as tmp:
        root = project(tmp)
        os.remove(os.path.join(root, *TEMPLATE_PATH.split("/")))
        for i in range(FUZZ_CASES * 2):
            lines = [pieces[(i * 7 + j * 5 + (i >> 3)) % len(pieces)] for j in range(1 + i % 9)]
            if i % 6 == 0:
                lines = lines + lines[:2]
            eol = "\r\n" if i % 3 == 1 else "\n"
            text = eol.join(lines) + ("" if i % 4 == 0 else eol)
            if i % 5 == 2:
                text = "﻿" + text
            put(root, CONSTITUTION, text)
            plan = plan_constitution(root)
            old_b, new_b = text.encode("utf-8"), plan["new"].encode("utf-8")
            expect(text.strip() == "" or new_b.startswith(old_b), "case %d: the user's bytes were changed: %r" % (i, text[:60]))
            expect(text.strip() != "" or not plan["template"], "case %d: whitespace is not a template" % i)


def case_preflight_untracked_constitution_and_skill_even_when_ignored():
    def constitution_file(root, tmp):
        git(root, "rm", "-q", "--cached", CONSTITUTION)
        git(root, "commit", "-q", "-m", "untrack")
        add_ignore(root, CONSTITUTION)
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and refused(out) == ["specify-untracked"] and CONSTITUTION in out, "an ignored, untracked constitution gave %d %s" % (code, out))
    with_project(constitution_file)

    def skill_file(root, tmp):
        git(root, "rm", "-q", "--cached", SPECIFY_SKILL)
        git(root, "commit", "-q", "-m", "untrack")
        add_ignore(root, SPECIFY_SKILL)
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and refused(out) == ["skills-untracked"] and SPECIFY_SKILL in out, "an ignored, untracked speckit-specify skill gave %d %s" % (code, out))
    with_project(skill_file)


def case_preflight_dirty_install():
    def go(root, tmp):
        put(root, CONSTITUTION, TEMPLATE + "edited\n")
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and refused(out) == ["specify-dirty"], "an uncommitted edit of a tracked install file gave %d %s" % (code, refused(out)))
    with_project(go)


def case_preflight_git_extension():
    def go(root, tmp):
        put(root, ".specify/extensions/git/extension.yml", "name: x\n")
        commit(root, ".specify")
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and "git-extension" in refused(out), "the extensions/git directory gave %d %s" % (code, refused(out)))
    with_project(go)

    def yml(root, tmp):
        put(root, EXTENSIONS_YML, "installed:\n  - id: git\n")
        commit(root, ".specify")
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and "git-extension" in refused(out), "extensions.yml naming git gave %d %s" % (code, refused(out)))
    with_project(yml)

    def comment(root, tmp):
        put(root, EXTENSIONS_YML, "# no git extension here\ninstalled: []  # git is not installed\n")
        commit(root, ".specify")
        code, out, _e = seed(root, "preflight")
        expect(code == 0, "a comment that mentions git is no signal, gave %d %s" % (code, refused(out)))
    with_project(comment)


def case_preflight_mandatory_hook():
    def go(root, tmp):
        put(root, EXTENSIONS_YML, "hooks:\n  before_specify:\n    - command: x\n      optional: false\n")
        commit(root, ".specify")
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and refused(out) == ["mandatory-hook", "extensions-present"], "an optional: false hook gave %d %s" % (code, refused(out)))
    with_project(go)

    def optional(root, tmp):
        put(root, EXTENSIONS_YML, "hooks:\n  before_specify:\n    - command: x\n      optional: true\n")
        commit(root, ".specify")
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and refused(out) == ["extensions-present"], "a hook of any kind is configured content, refused as extensions-present, gave %d %s" % (code, refused(out)))
    with_project(optional)


EVASIONS = [("a quoted string escaped over two lines", 'hooks:\n  x: "g\\\n    it"\n'),
            ("git after a hash inside a block scalar", "hooks:\n  x: |\n    run # git\n"),
            ("githooks as a word", "githooks:\n"),
            ("speckit_git as a word", "speckit_git: {}\n"),
            ("a flow mapping with optional false", "hooks: {optional: false}\n"),
            ("a nested value", "installed:\n  - id: other\n"),
            ("a list item at the top", "- id: other\n"),
            ("a document marker", "---\ninstalled: []\n"),
            ("a key with a value", "installed: other\n"),
            ("a byte-order mark before a key", "\ufeffinstalled: []\n"),
            ("a hash with no space before it", "installed:# x\n"),
            ("an indented key", "  installed: []\n"),
            ("a quoted key", '"installed": []\n')]


def case_preflight_extensions_yml_is_judged_conservatively():
    for label, content in EVASIONS:
        def go(root, tmp, content=content, label=label):
            put(root, EXTENSIONS_YML, content)
            commit(root, ".specify")
            code, out, _e = seed(root, "preflight")
            want = ["git-extension", "extensions-present"] if "git" in content.lower() and label.endswith("as a word") else ["extensions-present"]
            expect(code == 1 and all(k in refused(out) for k in want), "%s gave %d %s, wanted %s" % (label, code, refused(out), want))
        with_project(go)
    for label, content in (("empty keys and comments", "# nothing\n\ninstalled: []\nhooks: {}   # none\nextra:\nmore: # c\n"), ("only comments", "# a\n   # b\n"), ("blank lines", "\n\n  \n")):
        def ok(root, tmp, content=content, label=label):
            put(root, EXTENSIONS_YML, content)
            commit(root, ".specify")
            code, out, _e = seed(root, "preflight")
            expect(code == 0, "%s is an extensions.yml with nothing configured, gave %d %s" % (label, code, refused(out)))
        with_project(ok)

    def git_skill(root, tmp):
        put(root, ".claude/skills/speckit-git-commit/SKILL.md", "x\n")
        commit(root, ".claude")
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and refused(out) == ["git-extension"], "a speckit-git-* skill with no extension directory gave %d %s" % (code, refused(out)))
    with_project(git_skill)


def case_preflight_ignores_hook_prose_in_skills():
    def go(root, tmp):
        expect("before_specify" in read(root, SPECIFY_SKILL), "the fixture skill must mention the hook name")
        code, out, _e = seed(root, "preflight")
        expect(code == 0, "prose in a skill about a hook is no extension, gave %d %s" % (code, refused(out)))
    with_project(go)


def case_preflight_extensions_unreadable():
    for label, content in (("binary", b"a\x00b"), ("not utf-8", b"\xff\xfe\xfd"), ("over 1 MB", b"#" * (MAX_EXTENSIONS_BYTES + 5))):
        def go(root, tmp, content=content, label=label):
            put(root, EXTENSIONS_YML, content)
            commit(root, ".specify")
            code, out, _e = seed(root, "preflight")
            expect(code == 1 and "extensions-unreadable" in refused(out), "%s extensions.yml gave %d %s" % (label, code, refused(out)))
        with_project(go)

    def empty(root, tmp):
        put(root, EXTENSIONS_YML, b"")
        commit(root, ".specify")
        code, out, _e = seed(root, "preflight")
        expect(code == 0, "an empty extensions.yml is allowed, gave %d %s" % (code, refused(out)))
    with_project(empty)

    def directory(root, tmp):
        os.makedirs(os.path.join(root, EXTENSIONS_YML))
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and "extensions-unreadable" in refused(out), "a directory named extensions.yml gave %d %s" % (code, refused(out)))
    with_project(directory)


def case_preflight_feature_json():
    def go(root, tmp):
        os.remove(os.path.join(root, ".gitignore"))
        git(root, "rm", "-q", "--cached", ".gitignore")
        git(root, "commit", "-q", "-m", "drop the ignore line")
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and refused(out) == ["feature-json-tracked"], "a pointer file git does not ignore gave %d %s" % (code, refused(out)))
    with_project(go)

    def tracked_file(root, tmp):
        put(root, FEATURE_JSON, '{"feature_directory":"specs/demo"}\n')
        commit(root, FEATURE_JSON)
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and refused(out) == ["feature-json-tracked"], "a tracked pointer file gave %d %s" % (code, refused(out)))
        expect("is tracked by git" in out and "git rm --cached .specify/feature.json" in out and "adds the line" not in out, "the tracked detail is wrong: %s" % out)
        before = read(root, ".gitignore")
        code, out, _e = seed(root, "preflight", "--fix-gitignore")
        expect(code == 1 and refused(out) == ["feature-json-tracked"] and out.count("is tracked by git") == 1, "after --fix-gitignore a tracked file gave %d %s" % (code, out))
        code, out, _e = seed(root, "preflight", "--fix-gitignore")
        expect(read(root, ".gitignore").count(".specify/feature.json") == 1, "a second --fix-gitignore appended again: %r" % read(root, ".gitignore"))
        git(root, "rm", "-q", "--cached", FEATURE_JSON)
        git(root, "commit", "-q", "-m", "untrack the pointer")
        code, out, _e = seed(root, "preflight")
        expect(code == 0, "an untracked, ignored pointer file gave %d %s" % (code, out))
    with_project(tracked_file)

    def tracked_not_ignored(root, tmp):
        os.remove(os.path.join(root, ".gitignore"))
        git(root, "rm", "-q", "--cached", ".gitignore")
        put(root, FEATURE_JSON, '{"feature_directory":"specs/demo"}\n')
        commit(root, FEATURE_JSON)
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and refused(out) == ["feature-json-tracked"] and "is tracked by git" in out, "tracked and not ignored gave %d %s" % (code, out))
        code, out, _e = seed(root, "preflight", "--fix-gitignore")
        expect(code == 1 and "is tracked by git" in out and "does not ignore" not in out, "after --fix-gitignore: %d %s" % (code, out))
        expect(read(root, ".gitignore").count(".specify/feature.json") == 1, "the ignore line was not added exactly once")
    with_project(tracked_not_ignored)

    def untracked_not_ignored(root, tmp):
        os.remove(os.path.join(root, ".gitignore"))
        git(root, "rm", "-q", "--cached", ".gitignore")
        git(root, "commit", "-q", "-m", "drop the ignore line")
        put(root, FEATURE_JSON, '{"feature_directory":"specs/demo"}\n')
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and "does not ignore" in out and "(`--fix-gitignore` adds the line)" in out and "is tracked by git" not in out, "untracked, not ignored gave %d %s" % (code, out))
        code, out, _e = seed(root, "preflight", "--fix-gitignore")
        expect(code == 0, "--fix-gitignore did not clear an untracked pointer file: %d %s" % (code, out))
    with_project(untracked_not_ignored)

    def untracked_ignored(root, tmp):
        put(root, FEATURE_JSON, '{"feature_directory":"specs/demo"}\n')
        code, out, _e = seed(root, "preflight")
        expect(code == 0 and refused(out) == [], "an ignored untracked pointer file gave %d %s" % (code, out))
    with_project(untracked_ignored)


def case_a_rewritten_file_keeps_its_permission_bits():
    """G-F7 (G-REV-8): sdrlib.write_atomic makes a 0644 file; the .gitignore and the constitution keep what they had (a 0600 file is not widened)."""
    if sdrlib.posix_only("POSIX permission bits", "a_rewritten_file_keeps_its_permission_bits"):  # addendum E.3
        return
    def go(root, tmp):
        put(root, ".gitignore", "build/\n")
        commit(root, ".gitignore")
        os.chmod(os.path.join(root, ".gitignore"), 0o600)
        os.chmod(os.path.join(root, *CONSTITUTION.split("/")), 0o600)
        code, out, _e = seed(root, "preflight", "--fix-gitignore")
        expect(code == 0 and stat.S_IMODE(os.stat(os.path.join(root, ".gitignore")).st_mode) == 0o600, "--fix-gitignore changed the mode of .gitignore: %o" % stat.S_IMODE(os.stat(os.path.join(root, ".gitignore")).st_mode))
        code, out, _e = seed(root, "constitution")
        expect(code == 0 and "written" in out and stat.S_IMODE(os.stat(os.path.join(root, *CONSTITUTION.split("/"))).st_mode) == 0o600,
               "the constitution's mode changed: %o %s" % (stat.S_IMODE(os.stat(os.path.join(root, *CONSTITUTION.split("/"))).st_mode), out))
    with_project(go, ignore=False)


def case_fix_gitignore_writes_one_line():
    def go(root, tmp):
        put(root, ".gitignore", "build/\nnode_modules")
        commit(root, ".gitignore")
        code, out, _e = seed(root, "preflight", "--fix-gitignore")
        expect(code == 0, "--fix-gitignore did not make the project pass: %d %s" % (code, out))
        expect(read(root, ".gitignore") == "build/\nnode_modules\n.specify/feature.json\n", "the .gitignore is %r" % read(root, ".gitignore"))
        before = read(root, ".gitignore")
        code, out, _e = seed(root, "preflight", "--fix-gitignore")
        expect(code == 0 and read(root, ".gitignore") == before, "a second --fix-gitignore changed the file or failed: %d" % code)
    with_project(go, ignore=False)


def case_fix_gitignore_refuses_a_link():
    if symlink_privilege_missing("fix_gitignore_refuses_a_link"):  # addendum D.4: machine-dependent
        return
    def go(root, tmp):
        sentinel = os.path.join(tmp, "sentinel.txt")
        put(tmp, "sentinel.txt", "keep me\n")
        os.symlink(sentinel, os.path.join(root, ".gitignore"))
        code, out, _e = seed(root, "preflight", "--fix-gitignore")
        expect(code == 1 and refused(out) == ["feature-json-tracked"] and "cannot fix: .gitignore is a" in out, "a .gitignore that is a link gave %d %s" % (code, refused(out)))
        expect(sdrlib.is_link(os.path.join(root, ".gitignore")) and open(sentinel, encoding="utf-8").read() == "keep me\n", "the link or its target was changed")
    with_project(go, ignore=False)


def case_no_command_starts_a_process_or_reaches_a_network():
    def good(root, tmp):
        with watching() as events:
            for argv in (["preflight"], ["preflight", "--fix-gitignore"], ["preflight", "--json"], ["pointer", "demo"], ["constitution"], ["constitution", "--check"]):
                code, out, _e = seed(root, *argv)
                expect(code in (0, 1), "%s gave %d %s" % (argv, code, out))
        expect(not events, "a command started a process other than git, or reached for a network: %s" % events)
    with_project(good)

    def bare(root, tmp):
        with watching() as events:
            code, out, _e = seed(root, "preflight")
        expect(code == 1 and "no-specify-dir" in refused(out) and not events, "the install path started something: %d %s %s" % (code, events, out))
    with_project(bare, specify=False, skill=False)


def lock_holder(lock_file, scripts_dir=SCRIPTS_DIR):
    """A child that takes the lock at `lock_file` with the sdrlib of `scripts_dir`, prints `ready` and holds it until its stdin closes. `-B`:
    under `-I` Python ignores PYTHONDONTWRITEBYTECODE, and without it the child's import wrote scripts/__pycache__/sdrlib.*.pyc."""
    code = ("import sys; sys.path.insert(0, %r); import sdrlib; sdrlib.lock(sys.argv[1], 30); print('ready', flush=True); sys.stdin.read()" % scripts_dir)
    return subprocess.Popen([sys.executable, "-B", "-I", "-c", code, lock_file], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")


@named("the lock child writes no bytecode cache")
def named_lock_child_writes_no_bytecode_cache():
    """A native Windows run found scripts/__pycache__/sdrlib.cpython-3xx.pyc after the self-tests: the lock child imported sdrlib under -I with no -B. The child here
    imports a copy of sdrlib.py from a directory of its own, takes a lock there, and is ended: no __pycache__ may appear beside the copy."""
    with Tmp() as tmp:
        shutil.copy(os.path.join(SCRIPTS_DIR, "sdrlib.py"), os.path.join(tmp, "sdrlib.py"))
        child = lock_holder(os.path.join(tmp, "held.lock"), scripts_dir=tmp)
        try:
            expect(child.stdout.readline().strip() == "ready", "the child did not take the lock")
        finally:
            child.stdin.close()
            child.wait(10)
            child.stdout.close()
        cache = os.path.join(tmp, "__pycache__")
        expect(not os.path.lexists(cache), "the lock child wrote a bytecode cache: %s" % (sorted(os.listdir(cache)) if os.path.isdir(cache) else cache))


def case_fix_gitignore_takes_the_lock():
    def go(root, tmp):
        put(root, ".gitignore", "build/\n")
        commit(root, ".gitignore")
        lock_file = sdrlib.lock_path(root, "seed")
        child = lock_holder(lock_file)
        try:
            expect(child.stdout.readline().strip() == "ready", "the child did not take the lock")
            before = read(root, ".gitignore")
            with environ(SDR_LOCK_WAIT_S="0.4"):
                rc, out, _e = seed(root, "preflight", "--fix-gitignore")
            expect(rc == 2 and "lock" in out and read(root, ".gitignore") == before, "--fix-gitignore wrote while another seed held the lock: %d %s" % (rc, out))
        finally:
            child.stdin.close()
            child.wait(10)
        rc, out, _e = seed(root, "preflight", "--fix-gitignore")
        expect(rc == 0 and read(root, ".gitignore").endswith(GITIGNORE_LINE + "\n"), "--fix-gitignore failed once the lock was free: %d %s" % (rc, out))
    with_project(go, ignore=False)


def temp_files(root):
    return [os.path.join(d, n) for d, _s, files in os.walk(root) if os.sep + ".git" not in d + os.sep for n in files if TEMP_RE.fullmatch(n)]


def case_writes_are_atomic_old_or_new_never_half():
    if sdrlib.posix_only("/proc", "writes_are_atomic_old_or_new_never_half"):  # memo 1.2: disk_dies_midway reads /proc/self/fd
        return
    def constitution_write(root, tmp):
        put(root, CONSTITUTION, "mine\n")
        commit(root, ".specify")
        new = plan_constitution(root)["new"]
        with disk_dies_midway(root) as hits:
            code, out, _e = constitution(root)
        got = read(root, CONSTITUTION)
        expect(hits and code != 0, "the constitution write was not cut short (code %d): the case proves nothing" % code)
        expect(got in ("mine\n", new), "a write that died midway left the constitution half written: %r" % got[:80])
        expect(not temp_files(root), "a temporary file was left: %s" % temp_files(root))
    with_project(constitution_write)

    def pointer_write(root, tmp):
        with disk_dies_midway(root) as hits:
            code, out, _e = seed(root, "pointer", "demo")
        path = os.path.join(root, FEATURE_JSON)
        expect(hits and code != 0, "the pointer write was not cut short (code %d)" % code)
        expect(not os.path.exists(path) or read(root, FEATURE_JSON) == pointer_text("demo"), "a write that died midway left the pointer half written: %r" % (read(root, FEATURE_JSON) if os.path.exists(path) else None))
        expect(not temp_files(root), "a temporary file was left: %s" % temp_files(root))
    with_project(pointer_write)

    def gitignore_write(root, tmp):
        put(root, ".gitignore", "build/\n")
        commit(root, ".gitignore")
        with disk_dies_midway(root) as hits:
            code, out, _e = seed(root, "preflight", "--fix-gitignore")
        got = read(root, ".gitignore")
        expect(hits and code != 0, "the .gitignore write was not cut short (code %d)" % code)
        expect(got in ("build/\n", "build/\n" + GITIGNORE_LINE + "\n"), "a write that died midway left the .gitignore half written: %r" % got)
        expect(not temp_files(root), "a temporary file was left: %s" % temp_files(root))
    with_project(gitignore_write, ignore=False)


def symlink_privilege_missing(case):
    """addendum D.4: a file-symlink case is machine-dependent. It attempts a symbolic link first, in a scratch directory of its own; only on
    WinError 1314 (native Windows without the symlink privilege) the case says NOT RUN through posix_only and this is True (the case
    returns). On POSIX the link is made and this is False."""
    probe = tempfile.mkdtemp(prefix="speckit-seed-symlink-probe-")
    MADE.append(probe)
    try:
        os.symlink(os.path.join(probe, "target"), os.path.join(probe, "link"))
        return False
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            return sdrlib.posix_only("symlink privilege", case)
        raise
    finally:
        sdrlib.remove_tree(probe, NAME)


def symlink_or_not_run(src, dst, case):
    """addendum D.4, where only one part of a case makes a link: True when the link was made; on native Windows without the privilege
    (WinError 1314) the case says NOT RUN and this is False (that part returns); any other error is raised as before."""
    try:
        os.symlink(src, dst)
        return True
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314 and sdrlib.posix_only("symlink privilege", case):
            return False
        raise


def reachable(name, mark):
    """addendum D.5 (b): the fake `name` is run through each launcher the code under test could use, and each must leave its mark (removed
    after): the gate shell, os.system, shutil.which + a process start, and the bare argv on POSIX (on native Windows CreateProcess does not
    reach `<name>.cmd` from a bare argv; that launch is covered by the process spy of no_command_starts_a_process_or_reaches_a_network).
    Raises Fail when one does not reach it: a fake the test cannot reach would let the case pass on any behaviour."""
    launchers = [("the gate shell", lambda: subprocess.run(sdrlib.shell_argv(name), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)),
                 ("os.system", lambda: os.system(name)),
                 ("shutil.which", lambda: subprocess.run([shutil.which(name) or name], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))]
    if sdrlib.WINDOWS:
        say("reachability: a bare argv cannot reach %s.cmd on native Windows; that launch is covered by the process spy" % name)
    else:
        launchers.append(("a bare argv", lambda: subprocess.run([name], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)))
    for label, launch in launchers:
        try:
            launch()
        except OSError:
            pass
        ran = os.path.exists(mark)
        if ran:
            os.remove(mark)
        if not ran:
            raise Fail("the fake is not reachable, so the case would prove nothing: %s did not run %s" % (label, name))


def case_preflight_never_runs_the_install():
    def go(root, tmp):
        fake = os.path.join(tmp, "fakebin")
        mark = os.path.join(tmp, "MARK")
        os.makedirs(fake)
        with environ(PATH=fake + os.pathsep + os.environ.get("PATH", "")):
            for exe in ("specify", "uvx", "uv"):  # addendum D.5: sdrlib.fake_program, then every launcher must reach it
                try:
                    sdrlib.fake_program(fake, exe, mark)
                except sdrlib.Cannot as exc:
                    raise Fail("the fake is not reachable, so the case would prove nothing: %s" % exc.message)
                reachable(exe, mark)
            code, out, _e = seed(root, "preflight")
        expect(code == 1 and "no-specify-dir" in refused(out), "a project without .specify gave %d %s" % (code, refused(out)))
        expect(("install: uvx --from git+https://github.com/github/spec-kit@%s %s" % (SPECKIT_PIN, INSTALL_ARGS)) in out, "the pinned install command is not printed: %s" % out)
        expect("--non-interactive --integration claude --script sh --ignore-agent-tools" in out, "the install flags are not printed")
        expect(not os.path.exists(mark), "preflight ran the install (a fake specify on PATH left a mark)")
    with_project(go, specify=False, skill=False)


@named("a fake that is not on PATH fails the case, never passes it")
def named_a_fake_not_on_path():
    """Every OS (addendum D.5 (d)): a fake written to a directory that is not on PATH is refused by sdrlib.fake_program (Cannot) and by the
    reachability check (Fail), so a case built on it fails; neither ever lets it pass."""
    with Tmp() as tmp:
        fake, mark = os.path.join(tmp, "not-on-path"), os.path.join(tmp, "MARK")
        os.makedirs(fake)
        name = "sdr-fake-not-on-path-%d" % os.getpid()
        try:
            sdrlib.fake_program(fake, name, mark)
            helper = "found"
        except sdrlib.Cannot as exc:
            helper = exc.message
        try:
            reachable(name, mark)
            check = "passed"
        except Fail as exc:
            check = str(exc)
    expect(helper.startswith("fake_program: %s is not reached" % name), "fake_program accepted a fake that is not on PATH: %s" % helper)
    expect(check.startswith("the fake is not reachable, so the case would prove nothing"), "the reachability check passed a fake that is not on PATH: %s" % check)
    expect(not os.path.exists(mark), "a fake that is not on PATH ran")


def case_preflight_specs_collision():
    def go(root, tmp):
        put(root, "specs/notes.txt", "loose\n")
        put(root, "specs/mytests/test_a.py", "x\n")
        put(root, "specs/mytests/conftest.py", "x\n")
        put(root, "specs/feature/spec.md", "# ok\n")
        put(root, "specs/feature/calc.test.js", "a feature directory may hold anything\n")
        put(root, "specs/emptydir/readme.md", "no test-like file and no spec: fine\n")
        code, out, _e = seed(root, "preflight")
        details = [ln for ln in out.splitlines() if ln.startswith("refused: specs-collision")]
        expect(code == 1 and len(details) == 2, "expected two collisions, got %d %s" % (code, details))
        expect(any("specs/notes.txt" in d for d in details) and any("specs/mytests" in d for d in details), "the details do not name the culprits: %s" % details)
    with_project(go)

    def good(root, tmp):
        put(root, "specs/feature/spec.md", "# ok\n")
        code, out, _e = seed(root, "preflight")
        expect(code == 0, "a specs/ with only a feature directory passed? gave %d %s" % (code, refused(out)))
    with_project(good)


def case_preflight_main_branch():
    def go(root, tmp):
        put(root, "docs/process/pipeline.json", '{"mainBranch": "001-x"}\n')
        commit(root, "docs")
        git(root, "checkout", "-q", "-b", "001-x")
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and "main-is-feature-branch" in refused(out), "a numbered feature branch configured as main gave %d %s" % (code, refused(out)))
    with_project(go)

    def plain(root, tmp):
        git(root, "checkout", "-q", "-b", "001-x")
        code, out, _e = seed(root, "preflight")
        expect(code == 0, "a feature branch while main is main is allowed (lane worktrees), gave %d %s" % (code, refused(out)))
    with_project(plain)

    def nomain(root, tmp):
        git(root, "checkout", "-q", "-b", "work")
        git(root, "branch", "-q", "-m", "main", "base")
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and "no-main-branch" in refused(out), "no main or master branch gave %d %s" % (code, refused(out)))
    with_project(nomain)


def case_preflight_pointer_shared_and_foreign():
    def foreign(root, tmp):
        put(root, FEATURE_JSON, '{"feature_directory": "%s"}' % "/no-such-place-for-the-test/x")
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and refused(out) == ["pointer-elsewhere"], "a pointer outside specs/ gave %d %s" % (code, refused(out)))
        expect("separate worktrees" in out, "the refusal does not say why (a global pointer needs separate worktrees)")
    with_project(foreign)

    def symlinked(root, tmp):
        put(tmp, "other-pointer.json", '{"feature_directory":"specs/demo"}\n')
        if not symlink_or_not_run(os.path.join(tmp, "other-pointer.json"), os.path.join(root, FEATURE_JSON), "preflight_pointer_shared_and_foreign"):
            return
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and refused(out) == ["pointer-shared"], "a pointer that is a symlink gave %d %s" % (code, refused(out)))
    with_project(symlinked)

    def hardlinked(root, tmp):
        put(tmp, "other-pointer.json", '{"feature_directory":"specs/demo"}\n')
        os.link(os.path.join(tmp, "other-pointer.json"), os.path.join(root, FEATURE_JSON))
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and refused(out) == ["pointer-shared"], "a pointer with two hard links gave %d %s" % (code, refused(out)))
    with_project(hardlinked)

    def unreadable(root, tmp):
        put(root, FEATURE_JSON, "not json")
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and refused(out) == ["pointer-unreadable"], "a pointer that is not JSON gave %d %s" % (code, refused(out)))
    with_project(unreadable)

    def good(root, tmp):
        put(root, FEATURE_JSON, '{"feature_directory":"specs/demo"}\n')
        code, out, _e = seed(root, "preflight")
        expect(code == 0, "a pointer naming specs/demo is fine, gave %d %s" % (code, refused(out)))
    with_project(good)


def case_preflight_specify_is_a_link():
    if symlink_privilege_missing("preflight_specify_is_a_link"):  # addendum D.4: machine-dependent
        return
    def go(root, tmp):
        real = os.path.join(tmp, "real-specify")
        shutil.move(os.path.join(root, SPECIFY_DIR), real)
        os.symlink(real, os.path.join(root, SPECIFY_DIR))
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and "specify-symlink" in refused(out), ".specify as a symlink gave %d %s" % (code, refused(out)))
    with_project(go, tracked=False)


SPECIFY_JUNCTION = "a .specify that is a junction is refused like a link"


@named(SPECIFY_JUNCTION)
def named_specify_junction():
    """Native Windows (addendum D.4: a directory link gets a junction twin; a junction needs no privilege): preflight_specify_is_a_link with
    `.specify` a junction."""
    if sdrlib.windows_only("junction", SPECIFY_JUNCTION):
        return

    def go(root, tmp):
        real = os.path.join(tmp, "real-specify")
        shutil.move(os.path.join(root, SPECIFY_DIR), real)
        sdrlib.junction(os.path.join(root, SPECIFY_DIR), real)
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and "specify-symlink" in refused(out), ".specify as a junction gave %d %s" % (code, refused(out)))
    with_project(go, tracked=False)


SPECIFY_FOLDER_CASE = "a file read under a .specify spelled in another case is exit 2 windows-case naming the folder"


@named(SPECIFY_FOLDER_CASE)
def named_specify_folder_case():
    """Native Windows (#41): `.Specify` on disk opens for `.specify`, and git holds the other spelling; every component below the root
    is judged, so preflight's first read names the folder, never the file."""
    if sdrlib.windows_only("case-sensitive file system", SPECIFY_FOLDER_CASE):
        return

    def go(root, tmp):
        put(root, INIT_OPTIONS, '{"speckit_version": "1.2.0"}\n')
        os.rename(os.path.join(root, SPECIFY_DIR), os.path.join(root, ".Specify"))
        code, out, err = seed(root, "preflight")
        said = out + err
        expect(code == 2 and ".Specify is not spelled .specify; " in said and "windows-case: " in said, "a mis-cased .specify gave %d %r" % (code, said[-400:]))
    with_project(go, tracked=False)


def case_preflight_pin_mismatch_is_a_warning_never_a_refusal():
    def mismatch(root, tmp):
        put(root, INIT_OPTIONS, '{"speckit_version": "1.2.0"}\n')
        commit(root, ".specify")
        code, out, _e = seed(root, "preflight")
        expect(code == 0 and "WARNING pin: " in out and "1.2.0" in out, "a mismatching version gave %d %s" % (code, out))

    def same(root, tmp):
        put(root, INIT_OPTIONS, '{"speckit_version": "v%s"}\n' % SPECKIT_PIN.lstrip("v"))
        commit(root, ".specify")
        code, out, _e = seed(root, "preflight")
        expect(code == 0 and "pin" not in out.replace("preflight", ""), "the pinned version gave %d %s" % (code, out))

    def absent(root, tmp):
        code, out, _e = seed(root, "preflight")
        expect(code == 0 and "pin: not checked (no version record found)" in out, "no version record is told, not silent: %s" % out)

    def unreadable(root, tmp):
        put(root, INIT_OPTIONS, "{")
        commit(root, ".specify")
        code, out, _e = seed(root, "preflight")
        expect(code == 0 and "pin: not checked" in out, "an unreadable record is told, not silent: %s" % out)
    for fn in (mismatch, same, absent, unreadable):
        with_project(fn)


def case_preflight_pin_takes_one_v_only():
    def go(root, tmp):
        put(root, INIT_OPTIONS, '{"speckit_version": "vvv%s"}\n' % SPECKIT_PIN.lstrip("v"))
        commit(root, ".specify")
        code, out, _e = seed(root, "preflight")
        expect(code == 0 and "WARNING pin: " in out, "a version with three v's is not the pin: %d %s" % (code, out))
        put(root, INIT_OPTIONS, '{"speckit_version": "%s"}\n' % SPECKIT_PIN.lstrip("v"))
        commit(root, ".specify")
        code, out, _e = seed(root, "preflight")
        expect(code == 0 and "WARNING pin" not in out, "the pin without its v is the pin: %d %s" % (code, out))
    with_project(go)


def case_preflight_every_failure_is_listed_not_only_the_first():
    def go(root, tmp):
        put(root, EXTENSIONS_YML, "hooks:\n  x:\n    optional: false\n    id: git\n")
        put(root, "specs/loose.txt", "x\n")
        put(root, FEATURE_JSON, "not json")
        os.remove(os.path.join(root, ".gitignore"))
        git(root, "rm", "-q", "--cached", ".gitignore")
        git(root, "commit", "-q", "-m", "x")
        code, out, _e = seed(root, "preflight")
        got = refused(out)
        for key in ("specify-untracked", "git-extension", "mandatory-hook", "specs-collision", "pointer-unreadable", "feature-json-tracked"):
            expect(key in got, "%s is missing from %s" % (key, got))
        expect(code == 1 and out.strip().endswith("preflight refused (%d)" % len(got)), "the summary does not count %d: %s" % (len(got), out))
    with_project(go)


def case_not_a_git_repository_is_exit_2():
    with Tmp() as tmp:
        plain = os.path.join(tmp, "plain")
        os.makedirs(plain)
        for what, root in (("a missing directory", os.path.join(tmp, "nonexistent-dir-for-g")), ("a plain directory", plain)):
            for sub in ("preflight", "constitution"):
                code, out, _e = seed(root, sub)
                expect(code == 2 and "not a git repository" in out.splitlines()[-1], "%s with %s gave %d %s" % (what, sub, code, out))
            code, out, _e = seed(root, "pointer", "demo")
            expect(code == 2 and "not a git repository" in out.splitlines()[-1], "%s with pointer gave %d %s" % (what, code, out))
        inner = os.path.join(project(tmp), "docs")
        code, out, _e = seed(inner, "preflight")
        expect(code == 2, "a subdirectory of a repository is no project root: gave %d" % code)
        proc = subprocess.run([sys.executable, "-I", SELFTEST_FILE, "preflight", "--root", "/nonexistent-dir-for-g"], capture_output=True, text=True, encoding="utf-8")
        expect(proc.returncode == 2 and "speckit-seed: cannot preflight: not a git repository" in proc.stdout and "Traceback" not in proc.stderr, "the real process gave %d %s" % (proc.returncode, proc.stdout))


# ---------------------------------------------------------------------------
# pointer
# ---------------------------------------------------------------------------


def case_pointer_exact_content_and_unchanged():
    def go(root, tmp):
        code, out, _e = seed(root, "pointer", "demo")
        path = os.path.join(root, FEATURE_JSON)
        expect(code == 0 and read(root, FEATURE_JSON) == '{"feature_directory":"specs/demo"}\n', "pointer wrote %r (rc %d %s)" % (read(root, FEATURE_JSON), code, out))
        expect(list(json.loads(read(root, FEATURE_JSON))) == ["feature_directory"], "the file holds more than one key")
        ino = os.stat(path).st_ino
        code, out, _e = seed(root, "pointer", "demo")
        expect(code == 0 and "unchanged" in out.splitlines() and os.stat(path).st_ino == ino, "a second pointer was not `unchanged` or rewrote the file: %d %s" % (code, out))
        put(root, FEATURE_JSON, '{"feature_directory":"specs/demo","extra":1}\n')
        code, out, _e = seed(root, "pointer", "demo")
        expect(code == 0 and read(root, FEATURE_JSON) == '{"feature_directory":"specs/demo"}\n', "a pointer with an extra key was not rewritten to one key: %r" % read(root, FEATURE_JSON))
        expect(not [n for n in os.listdir(os.path.join(root, SPECIFY_DIR)) if n.startswith(".") and "tmp" in n], "a temporary file was left behind")
    with_project(go)


def half_ticked(root, feature):
    put(root, "specs/%s/spec.md" % feature, "# Spec\n\n- **FR-001**: x.\n")
    put(root, "specs/%s/plan.md" % feature, "# Plan\n")
    put(root, "specs/%s/tasks.md" % feature, "# Tasks\n\n- [x] T001 Write the test\n- [ ] T002 Implement it\n")


def case_pointer_busy_refusal():
    def go(root, tmp):
        half_ticked(root, "other")
        put(root, FEATURE_JSON, '{"feature_directory":"specs/other"}\n')
        before = read(root, FEATURE_JSON)
        code, out, _e = seed(root, "pointer", "demo")
        expect(code == 1 and "refused: pointer-busy: other is in flight (building)" in out, "an in-flight feature was not protected: %d %s" % (code, out))
        expect(read(root, FEATURE_JSON) == before, "the refused pointer wrote the file")
    with_project(go)


def case_pointer_allowed_after_done_or_when_the_other_is_absent():
    def done(root, tmp):
        half_ticked(root, "other")
        put(root, FEATURE_JSON, '{"feature_directory":"specs/other"}\n')
        with patched("feature_state", lambda r, f: "done"):
            code, out, _e = seed(root, "pointer", "demo")
        expect(code == 0 and read(root, FEATURE_JSON) == '{"feature_directory":"specs/demo"}\n', "a done feature should not hold the pointer: %d %s" % (code, out))
    with_project(done)

    def absent(root, tmp):
        put(root, FEATURE_JSON, '{"feature_directory":"specs/ghost"}\n')
        code, out, _e = seed(root, "pointer", "demo")
        expect(code == 0 and read(root, FEATURE_JSON) == '{"feature_directory":"specs/demo"}\n', "a pointer naming a feature with no directory should be replaced: %d %s" % (code, out))
    with_project(absent)


SAMPLE_POINTER = '{"feature_directory":"specs/sample"}\n'
DEMO_POINTER = '{"feature_directory":"specs/demo"}\n'


def merged_world(tmp, wrong_hash=None, extra=None):
    """The topology of paid round 3 (r3-pb): `sample` was built on its branch, verified and merged into main, where the gate says `done`; the next
    feature's branch (`feat/demo`) is cut from main; the pointer file, untracked and ignored, still names `sample`. `wrong_hash`: the report merged
    carries that Code hash instead (main's gate then refuses it too). `extra`: {path: text} committed on the feature's branch before the merge."""
    gate = sdrlib.load_sibling("speckit-gate.py", "speckit_gate")
    w = gate.World(tmp)
    if extra:
        for rel, text in extra.items():
            put(w.root, rel, text)
        w.commit("docs: more files of the feature")
    if wrong_hash:
        w.report(message="docs: a report whose hash is wrong", chash=wrong_hash)
    gate.merge_to_main(w)
    put(w.root, "docs/ROADMAP.md", roadmap_text())
    put(w.root, ".gitignore", GITIGNORE_LINE + "\n*.scratch\n")
    w.commit("docs: roadmap")
    w.g("checkout", "-q", "-b", "feat/demo")
    put(w.root, FEATURE_JSON, SAMPLE_POINTER)
    return w


@contextlib.contextmanager
def git_calls(replace=None):
    """Yields the list of the argument tuples of every git call the code under test makes; `replace(args)` may answer one itself (a Res, or it raises)."""
    calls, real = [], sdrlib.git

    def spy(root, *args, **kw):
        calls.append(args)
        answer = replace(args) if replace else None
        return answer if answer is not None else real(root, *args, **kw)
    sdrlib.git = spy
    try:
        yield calls
    finally:
        sdrlib.git = real


def worktrees(root):
    return [ln for ln in sdrlib.git(root, "worktree", "list", "--porcelain").text.splitlines() if ln.startswith("worktree ")]


def case_pointer_is_released_by_a_feature_merged_into_main():
    """P-F29: after the pipeline merged calc-add, every builder of calc-sub was told `pointer-busy: calc-add is in flight (refused)`: on a branch cut
    from main the gate reads a merged feature in branch mode (head-not-in-branch; nothing-to-verify on a branch with no work yet), and a
    refused feature held the pointer for ever."""
    gate = sdrlib.load_sibling("speckit-gate.py", "speckit_gate")
    with Tmp() as tmp:
        w = merged_world(tmp)
        root = w.root
        there = gate.status_of(root, "sample")
        expect(there["state"] == "refused" and there["mode"] == "branch", "the fixture is not the topology of the paid run: the gate says %r on the branch" % there)
        w.g("checkout", "-q", "main")
        on_main = gate.status_of(root, "sample")
        expect(on_main["state"] == "done" and on_main["mode"] == "frozen", "the fixture's feature is not done on main: %r" % on_main)
        w.g("checkout", "-q", "feat/demo")
        code, out, _e = seed(root, "pointer", "demo")
        expect(code == 0 and "written" in out.splitlines() and read(root, FEATURE_JSON) == DEMO_POINTER, "a feature merged into main held the pointer on a branch with no work yet: %d %s" % (code, out))
        expect(len(worktrees(root)) == 1, "the throwaway worktree is still registered: %s" % worktrees(root))
        # the same, with the next feature's own commits on the branch, and an ignored file lying in the merged feature's directory
        put(w.root, "src/demo.py", "x = 1\n")
        w.commit("feat: demo, started")
        put(root, "specs/sample/notes.scratch", "an ignored file is not work\n")
        put(root, FEATURE_JSON, SAMPLE_POINTER)
        code, out, _e = seed(root, "pointer", "demo")
        expect(code == 0 and read(root, FEATURE_JSON) == DEMO_POINTER, "a branch with its own commits and an ignored file in the merged feature's directory kept the pointer: %d %s" % (code, out))


def case_pointer_stays_refused_while_the_feature_has_work_this_tree_holds():
    def edit_tasks(w):
        put(w.root, "specs/sample/tasks.md", read(w.root, "specs/sample/tasks.md") + "- [ ] T005 Rework it\n")

    def rework_spec(w):
        put(w.root, "specs/sample/spec.md", "# Spec\n\nreworked on this branch\n")
        w.commit("rework: sample's spec")

    def new_file(w):
        put(w.root, "specs/sample/extra.md", "a new file of the merged feature\n")

    def drop_plan(w):
        os.remove(os.path.join(w.root, "specs/sample/plan.md"))

    def edit_research(w):  # tracked, not judged by the gate, not staged: only the comparison of the FILES with main's tip sees it
        put(w.root, "specs/sample/research.md", "# Research\n\nreworked, not committed\n")

    for label, mutate in (("an uncommitted edit of its tasks", edit_tasks), ("a committed rework of its spec", rework_spec),
                          ("a new untracked file in its directory", new_file), ("a deleted file of its directory", drop_plan),
                          ("an uncommitted edit of a file of its directory that the gate does not judge", edit_research)):
        with Tmp() as tmp:
            w = merged_world(tmp, extra={"specs/sample/research.md": "# Research\n"})
            mutate(w)
            code, out, _e = seed(w.root, "pointer", "demo")
            expect(code == 1 and "refused: pointer-busy: sample is in flight (refused)" in out, "%s did not keep the pointer: %d %s" % (label, code, out))
            expect(read(w.root, FEATURE_JSON) == SAMPLE_POINTER, "%s: the refused pointer wrote the file" % label)
            expect(len(worktrees(w.root)) == 1, "%s: a worktree is left registered: %s" % (label, worktrees(w.root)))
    # main's own verdict is `refused` too (the merged report's hash is wrong): on the branch and on main the feature is in flight
    wrong = "sha256:" + "0" * 64
    with Tmp() as tmp:
        w = merged_world(tmp, wrong_hash=wrong)
        code, out, _e = seed(w.root, "pointer", "demo")
        expect(code == 1 and "pointer-busy: sample is in flight (refused)" in out, "a merged feature that main's gate refuses was released: %d %s" % (code, out))
    # a feature that was never merged: main has no such directory
    gate = sdrlib.load_sibling("speckit-gate.py", "speckit_gate")
    with Tmp() as tmp:
        w = gate.World(tmp)
        put(w.root, "src/notes.py", "changed after the verification\n")
        put(w.root, "docs/ROADMAP.md", roadmap_text())
        w.commit("feat: more code, after the verification (the report is stale now)")
        put(w.root, FEATURE_JSON, SAMPLE_POINTER)
        expect(gate.status_of(w.root, "sample")["state"] == "refused", "the fixture's unmerged feature is not refused")
        code, out, _e = seed(w.root, "pointer", "demo")
        expect(code == 1 and "pointer-busy: sample is in flight (refused)" in out, "an unmerged feature with a stale report was released: %d %s" % (code, out))


def case_pointer_asks_main_only_from_a_feature_branch_and_fails_closed():
    wrong = "sha256:" + "0" * 64
    with Tmp() as tmp:
        w = merged_world(tmp, wrong_hash=wrong)
        w.g("checkout", "-q", "main")
        with git_calls() as calls:
            code, out, _e = seed(w.root, "pointer", "demo")
        expect(code == 1 and "pointer-busy" in out, "a refused feature on main gave %d %s" % (code, out))
        expect(not [c for c in calls if c[:2] == ("worktree", "add")], "on main the gate's own verdict is main's, and a second one was asked of a worktree: %s" % [c for c in calls if c[:2] == ("worktree", "add")])
    with Tmp() as tmp:
        w = merged_world(tmp)
        for label, replace in (("a worktree that cannot be added", lambda a: sdrlib.Res(1, b"", "no") if a[:2] == ("worktree", "add") else None),
                               ("a checkout that fails", lambda a: sdrlib.Res(1, b"", "no") if a[:1] == ("checkout",) else None),
                               ("git itself failing", lambda a: (_ for _ in ()).throw(sdrlib.SdrExit(2, "git could not start")) if a[:2] == ("worktree", "add") else None)):
            with git_calls(replace):
                code, out, _e = seed(w.root, "pointer", "demo")
            expect(code == 1 and "pointer-busy: sample is in flight (refused)" in out and read(w.root, FEATURE_JSON) == SAMPLE_POINTER, "%s did not leave the pointer refused: %d %s" % (label, code, out))
            expect(len(worktrees(w.root)) == 1, "%s: a worktree is left registered: %s" % (label, worktrees(w.root)))


def state_line(root, feature, *more):
    """(exit code, the object of the first line of stdout or None, stdout, stderr) of `pointer <feature> --state`."""
    code, out, err = seed(root, "pointer", feature, "--state", *more)
    try:
        obj = json.loads(out.splitlines()[0])
    except (ValueError, IndexError):
        obj = None
    return code, obj, out, err


def case_pointer_state_reads_and_never_writes():
    """`pointer <feature> --state` is a question: no pointer file is made, moved or rewritten, and a feature that is not in the roadmap can be asked about."""
    def go(root, tmp):
        pointer = os.path.join(root, FEATURE_JSON)
        code, obj, out, _e = state_line(root, "demo")
        expect(code == 0 and obj == {"feature": "demo", "state": "absent"}, "a feature nobody specified gave %d %s" % (code, out))
        expect(not os.path.lexists(pointer), "--state wrote the pointer file")
        expect(out.splitlines()[-1] == "speckit-seed: pointer demo state absent", "the summary line was %r" % out.splitlines()[-1:])
        half_ticked(root, "other")
        code, obj, out, _e = state_line(root, "other")
        expect(code == 0 and obj == {"feature": "other", "state": "building"}, "a half-built feature gave %d %s" % (code, out))
        code, obj, out, _e = state_line(root, "ghost")
        expect(code == 0 and obj == {"feature": "ghost", "state": "absent"}, "a name the roadmap does not have gave %d %s" % (code, out))
        expect(not os.path.lexists(pointer), "--state wrote the pointer file")
        put(root, FEATURE_JSON, '{"feature_directory":"specs/other"}\n')
        code, obj, out, _e = state_line(root, "demo")
        expect(code == 0 and read(root, FEATURE_JSON) == '{"feature_directory":"specs/other"}\n', "--state moved the pointer off a feature in flight: %d %s" % (code, out))
        code, out, _e = seed(root, "pointer", "a/b", "--state")
        expect(code == 1 and refused(out) == ["pointer-not-a-feature"], "a word that is no feature name gave %d %s" % (code, out))
        code, out, err = seed(root, "pointer", "other", "--state", "--json")
        expect(code == 0 and out == '{"feature":"other","state":"building"}\n' and "pointer other state building" in err, "--state --json gave %d %r %r" % (code, out, err))
    with_project(go)


WINDOWS_FEATURE_NAME = "a feature name Windows cannot create is exit 2 windows-name for pointer and --state, nothing is written, and x.y, null, console are still names"
POSIX_FEATURE_NAME = "on POSIX a Windows device name is still a feature name"
WINDOWS_ODD_NAMES = ("x.", "nul", "NUL.tar.gz", "com1")


@named(WINDOWS_FEATURE_NAME)
def named_windows_feature_name():
    """Native Windows (#43): `x.` would point at `specs/x` (Win32 drops the trailing dot) and `nul` is a device; each is exit 2
    windows-name before anything is written. A name Windows can create keeps its answer."""
    if sdrlib.windows_only("legal name on POSIX", WINDOWS_FEATURE_NAME):
        return

    def go(root, tmp):
        for name in WINDOWS_ODD_NAMES:
            for argv in (("pointer", name), ("pointer", name, "--state")):
                code, out, err = seed(root, *argv)
                expect(code == 2 and "windows-name: " in out + err, "%s gave %d %r" % (" ".join(argv), code, (out + err)[-300:]))
            expect(not os.path.lexists(os.path.join(root, FEATURE_JSON)), "a refused name wrote the pointer")
        for name in ("x.y", "null", "console"):
            code, obj, out, _e = state_line(root, name)
            expect(code == 0 and obj == {"feature": name, "state": "absent"}, "a name Windows can create (%s) gave %d %s" % (name, code, out))
    with_project(go)


@named(POSIX_FEATURE_NAME)
def named_posix_feature_name():
    """POSIX (#43): the refusal is native Windows only; on Linux and macOS `x.`, `nul`, `NUL.tar.gz` and `com1` are still feature names."""
    if sdrlib.posix_only("POSIX output", POSIX_FEATURE_NAME):
        return

    def go(root, tmp):
        for name in WINDOWS_ODD_NAMES:
            code, obj, out, _e = state_line(root, name)
            expect(code == 0 and obj == {"feature": name, "state": "absent"}, "%s gave %d %s" % (name, code, out))
    with_project(go)


@named("a feature name with a trailing space is not a feature name, on every system")
def named_trailing_space_name():
    """Every OS (#43): SLUG_RE already refuses `x ` (a trailing space Windows would drop), before the Windows-only check."""
    def go(root, tmp):
        for argv in (("pointer", "x "), ("pointer", "x ", "--state")):
            code, out, err = seed(root, *argv)
            expect(code == 1 and refused(out) == ["pointer-not-a-feature"] and "windows-name" not in out + err, "%s gave %d %r" % (" ".join(argv), code, (out + err)[-300:]))
        expect(not os.path.lexists(os.path.join(root, FEATURE_JSON)), "a refused name wrote the pointer")
    with_project(go)


def case_pointer_state_says_done_for_a_feature_merged_into_main():
    """Issue 4: read from a feature branch, a feature already merged into the main branch is `refused` for the gate, and the seed's Step 1 and
    the conversion's list counted it as work in flight. `--state` gives the pointer rule's answer, and changes nothing."""
    gate = sdrlib.load_sibling("speckit-gate.py", "speckit_gate")
    with Tmp() as tmp:
        w = merged_world(tmp)
        root = w.root

        def picture():
            return (read(root, FEATURE_JSON), w.g("status", "--porcelain", "--ignored"), w.g("rev-parse", "HEAD"), sorted(os.listdir(os.path.join(root, SPECIFY_DIR))), worktrees(root))
        before = picture()
        there = gate.status_of(root, "sample")
        expect(there["state"] == "refused" and there["mode"] == "branch", "the fixture is not a merged feature read on a feature branch: %r" % there)
        code, obj, out, _e = state_line(root, "sample")
        expect(code == 0 and obj == {"feature": "sample", "state": "done"}, "a feature merged into main and done there gave %d %s" % (code, out))
        expect(picture() == before, "--state changed the tree, the pointer or the worktree list: %r -> %r" % (before, picture()))
        w.g("checkout", "-q", "main")
        code, obj, out, _e = state_line(root, "sample")
        expect(code == 0 and obj == {"feature": "sample", "state": "done"}, "the same feature on main (the gate's own done) gave %d %s" % (code, out))


def case_pointer_state_keeps_refused_for_work_that_failed_or_that_this_tree_changed():
    """The direction that must not happen: `refused` is also the state of work that really failed and is still on its branch. No answer of
    `--state` is `done` for it, from its own branch, from a branch on top of it, from another feature branch, or from main."""
    gate = sdrlib.load_sibling("speckit-gate.py", "speckit_gate")

    def never_done(root, where, want="refused"):
        code, obj, out, _e = state_line(root, "sample")
        expect(code == 0 and obj == {"feature": "sample", "state": want}, "%s: --state gave %d %s (wanted %s)" % (where, code, out, want))
    # a feature that the verifier failed, never merged
    with Tmp() as tmp:
        w = gate.World(tmp)
        w.report("docs: the verifier's FAIL", verdict="FAIL")
        expect(gate.status_of(w.root, "sample")["state"] == "refused", "the fixture's failed feature is not refused on its own branch")
        never_done(w.root, "a failed feature on its own branch")
        w.g("checkout", "-q", "-b", "feat/next")
        never_done(w.root, "a failed feature read from a branch cut on top of it")
        put(w.root, "src/next.py", "y = 2\n")
        w.commit("feat: next, started on top of the failed feature")
        never_done(w.root, "a failed feature under another feature's commits")
        w.g("checkout", "-q", "main")
        never_done(w.root, "a failed feature that main does not hold", want="absent")
    # a feature that was merged although main's own gate refuses it (the merged report's hash is wrong)
    with Tmp() as tmp:
        w = merged_world(tmp, wrong_hash="sha256:" + "0" * 64)
        never_done(w.root, "a merged feature that main's gate refuses, from a feature branch")
        w.g("checkout", "-q", "main")
        never_done(w.root, "a merged feature that main's gate refuses, from main")
    # a feature that is done on main, with work this tree holds in its directory
    with Tmp() as tmp:
        w = merged_world(tmp)
        put(w.root, "specs/sample/tasks.md", read(w.root, "specs/sample/tasks.md") + "- [ ] T005 Rework it\n")
        never_done(w.root, "a merged feature whose tasks this tree edited")
    # main's verdict cannot be asked: every doubt stays refused
    with Tmp() as tmp:
        w = merged_world(tmp)
        with git_calls(lambda a: sdrlib.Res(1, b"", "no") if a[:2] == ("worktree", "add") else None):
            never_done(w.root, "a worktree of main that cannot be added")
        expect(len(worktrees(w.root)) == 1, "a worktree is left registered: %s" % worktrees(w.root))


def case_pointer_is_kept_for_a_feature_missing_from_this_tree_that_git_has():
    """Issue 4, the gate's part: a feature whose spec.md, or whole directory, is not in this tree read `absent`, and `absent` frees the pointer. Row by row (the gate's own
    grid): deleted on disk, deleted in a commit, left out of a sparse checkout; on a feature branch, on main, on a HEAD detached at main's tip. The pointer stays, and
    `--state` says `refused`, wherever git still has the spec; where the main branch itself deleted it git has it nowhere, and it is `absent` as before."""
    gate = sdrlib.load_sibling("speckit-gate.py", "speckit_gate")
    for what in ("the whole directory", "spec.md"):
        for how in ("deleted on disk", "deleted in a commit", "left out of a sparse checkout"):
            for at in ("a feature branch", "main", "a HEAD detached at main's tip"):
                with Tmp() as tmp:
                    w = merged_world(tmp)
                    if at == "main":
                        w.g("checkout", "-q", "main")
                    elif at != "a feature branch":
                        w.g("checkout", "-q", "--detach", "main")
                    rel = "specs/sample/spec.md" if what == "spec.md" else "specs/sample"
                    if how == "deleted on disk":
                        os.remove(os.path.join(w.root, rel)) if what == "spec.md" else shutil.rmtree(os.path.join(w.root, rel))
                    elif how == "deleted in a commit":
                        w.g("rm", "-q", "-r", rel)
                        w.g("commit", "-q", "-m", "remove %s" % rel)
                    else:
                        gate.sparse_without(w, "/" + rel + ("" if what == "spec.md" else "/"))
                    label = "%s %s, on %s" % (what, how, at)
                    expect(not os.path.lexists(os.path.join(w.root, "specs", "sample", "spec.md")) and read(w.root, FEATURE_JSON) == SAMPLE_POINTER, "%s: the fixture still has the spec, or lost the pointer" % label)
                    gone_on_main = how == "deleted in a commit" and at == "main"
                    code, obj, out, _e = state_line(w.root, "sample")
                    expect(code == 0 and obj == {"feature": "sample", "state": "absent" if gone_on_main else "refused"}, "%s: --state gave %d %s" % (label, code, out))
                    code, out, _e = seed(w.root, "pointer", "demo")
                    if gone_on_main:
                        expect(code == 0 and read(w.root, FEATURE_JSON) == DEMO_POINTER, "%s (git has the spec nowhere): the pointer was held: %d %s" % (label, code, out))
                    else:
                        expect(code == 1 and "refused: pointer-busy: sample is in flight (refused)" in out and read(w.root, FEATURE_JSON) == SAMPLE_POINTER, "%s: the pointer was released: %d %s" % (label, code, out))
                    expect(len(worktrees(w.root)) == 1, "%s: a worktree is left registered: %s" % (label, worktrees(w.root)))
    # the whole specs/ gone from disk: the gate's `status` cannot gate there, and the pointer still holds a feature git has
    with Tmp() as tmp:
        w = merged_world(tmp)
        shutil.rmtree(os.path.join(w.root, "specs"))
        code, out, _e = seed(w.root, "pointer", "demo")
        expect(code == 1 and "pointer-busy: sample is in flight (refused)" in out and read(w.root, FEATURE_JSON) == SAMPLE_POINTER, "specs/ deleted on disk: the pointer was released: %d %s" % (code, out))
    # the main branch's pipeline.json does not read, so git cannot be asked what main's tip has: exit 2 and the pointer stays, never `absent`
    for config in ("{bad", '{"mainBranch": ""}'):
        with Tmp() as tmp:
            w = merged_world(tmp)
            w.g("checkout", "-q", "main")
            put(w.root, "docs/process/pipeline.json", config)
            w.commit("main: a pipeline.json that does not read")
            w.g("checkout", "-q", "feat/demo")
            shutil.rmtree(os.path.join(w.root, "specs", "sample"))
            code, out, _e = seed(w.root, "pointer", "demo")
            expect(code == 2 and "pipeline.json" in out and read(w.root, FEATURE_JSON) == SAMPLE_POINTER, "main's pipeline.json is %r, the directory missing: pointer gave %d %s" % (config, code, out))
            code, obj, out, _e = state_line(w.root, "sample")
            expect(code == 2 and obj is None, "main's pipeline.json is %r, the directory missing: --state gave %d %s" % (config, code, out))
    # the reverse control: a name git has nowhere is absent, and the pointer moves off it
    with Tmp() as tmp:
        w = merged_world(tmp)
        put(w.root, FEATURE_JSON, '{"feature_directory":"specs/ghost"}\n')
        code, obj, out, _e = state_line(w.root, "ghost")
        expect(code == 0 and obj == {"feature": "ghost", "state": "absent"}, "a feature git has nowhere gave %d %s" % (code, out))
        code, out, _e = seed(w.root, "pointer", "demo")
        expect(code == 0 and read(w.root, FEATURE_JSON) == DEMO_POINTER, "a pointer naming a feature git has nowhere was held: %d %s" % (code, out))


def case_pointer_does_not_take_the_index_at_its_word():
    """Review of issue 4: `git diff` sees no edit of a file under `--assume-unchanged` or `--skip-worktree`, and no new file that git ignores. The
    release then spoke for a tree it had not looked at; since issue 4 the seed counts a feature done on that answer, so each is now a doubt."""
    research = "specs/sample/research.md"  # a tracked file of the feature that the gate does not judge

    def hide(flag, rel, edit):
        def go(w):
            w.g("update-index", flag, rel)
            put(w.root, rel, edit(read(w.root, rel)))
        return go

    def ignored_checklist(w):
        exclude = ".git/info/exclude"  # ignored without a tracked file saying so
        put(w.root, exclude, (read(w.root, exclude) if os.path.isfile(os.path.join(w.root, ".git", "info", "exclude")) else "") + "specs/sample/checklists/\n")
        put(w.root, "specs/sample/checklists/extra.md", "# Checklist\n\n- [ ] CHK001 Not checked\n")

    for label, mutate in (("tasks.md with an open task under --assume-unchanged", hide("--assume-unchanged", "specs/sample/tasks.md", lambda t: t + "- [ ] T005 Rework it\n")),
                          ("a report edited to FAIL under --skip-worktree", hide("--skip-worktree", "specs/sample/verification.md", lambda t: t.replace("**Verdict**: PASS", "**Verdict**: FAIL"))),
                          ("a file the gate does not judge, edited under --assume-unchanged", hide("--assume-unchanged", research, lambda t: t + "reworked\n")),
                          ("a file the gate does not judge, edited under --skip-worktree", hide("--skip-worktree", research, lambda t: t + "reworked\n")),
                          ("a new checklist that git ignores", ignored_checklist)):
        with Tmp() as tmp:
            w = merged_world(tmp, extra={research: "# Research\n"})
            code, obj, out, _e = state_line(w.root, "sample")
            expect(code == 0 and obj == {"feature": "sample", "state": "done"}, "%s: the fixture is not released before the edit: %d %s" % (label, code, out))
            mutate(w)
            unseen = sdrlib.git(w.root, "diff", "--quiet", "main", "--", "specs/sample").rc == 0 and not sdrlib.git(w.root, "ls-files", "--others", "--exclude-standard", "--", "specs/sample").text
            expect(unseen, "%s: git diff or the untracked list sees the fixture's edit, so it does not test what the index hides" % label)
            code, obj, out, _e = state_line(w.root, "sample")
            expect(code == 0 and obj == {"feature": "sample", "state": "refused"}, "%s: --state gave %d %s" % (label, code, out))
            code, out, _e = seed(w.root, "pointer", "demo")
            expect(code == 1 and "pointer-busy: sample is in flight (refused)" in out and read(w.root, FEATURE_JSON) == SAMPLE_POINTER, "%s: the pointer was released: %d %s" % (label, code, out))
            expect(len(worktrees(w.root)) == 1, "%s: a worktree is left registered: %s" % (label, worktrees(w.root)))
    with Tmp() as tmp:  # the flags cannot be read: a doubt, never a clean index
        w = merged_world(tmp)
        with git_calls(lambda a: sdrlib.Res(1, b"", "no") if a[:2] == ("ls-files", "-v") else None):
            code, obj, out, _e = state_line(w.root, "sample")
        expect(code == 0 and obj == {"feature": "sample", "state": "refused"}, "a list of index flags that cannot be read gave %d %s" % (code, out))


def case_pointer_looks_at_the_index_and_at_this_branchs_commits_not_only_at_the_files():
    """Review pass 2 of issue 4: with main's bytes on disk, a change that lives only in the INDEX (staged, disk put back) or only in a COMMIT of
    this branch answered `done`: the files were compared with HEAD and with main's tip, the index and HEAD never with main's tip. The next commit
    then carried a FAIL report past a seed that had counted the feature done."""
    research, tasks, report = "specs/sample/research.md", "specs/sample/tasks.md", "specs/sample/verification.md"

    def back(w, rel, ref="HEAD"):
        put(w.root, rel, sdrlib.git(w.root, "show", "%s:%s" % (ref, rel)).out)

    def staged(rel, edit):
        def go(w):
            put(w.root, rel, edit(read(w.root, rel)))
            w.g("add", "--", rel)
            back(w, rel)
        return go

    def staged_then_deleted(rel, text):
        def go(w):
            put(w.root, rel, text)
            w.g("add", "--", rel)
            os.remove(os.path.join(w.root, *rel.split("/")))
        return go

    def merge_in_progress(w):
        w.g("checkout", "-q", "-b", "side")
        put(w.root, tasks, read(w.root, tasks) + "- [ ] T005 Rework it\n")
        w.commit("side: an open task")
        w.g("checkout", "-q", "feat/demo")
        w.g("merge", "-q", "--no-ff", "--no-commit", "side")
        back(w, tasks)

    def committed_disk_back(w):
        put(w.root, research, "# Research\n\nreworked on this branch\n")
        w.commit("rework: research")
        back(w, research, "main")

    def committed_then_revert_staged(w):
        put(w.root, research, "# Research\n\nreworked on this branch\n")
        w.commit("rework: research")
        w.g("checkout", "main", "--", research)  # the index and the file are main's again; the commit is not undone

    for label, mutate in (("a FAIL report staged, the file put back", staged(report, lambda t: t.replace("**Verdict**: PASS", "**Verdict**: FAIL"))),
                          ("an open task staged, the file put back", staged(tasks, lambda t: t + "- [ ] T005 Rework it\n")),
                          ("a new unchecked checklist staged, then deleted from disk", staged_then_deleted("specs/sample/checklists/extra.md", "# Checklist\n\n- [ ] CHK001 Not checked\n")),
                          ("a new file the gate does not judge staged, then deleted from disk", staged_then_deleted("specs/sample/notes.md", "notes\n")),
                          ("a merge in progress whose index holds a side branch's open task, the file put back", merge_in_progress),
                          ("a file the gate does not judge changed in a commit of this branch, the file put back unstaged", committed_disk_back),
                          ("the same commit, with main's version staged over it (only the commit holds the change)", committed_then_revert_staged)):
        with Tmp() as tmp:
            w = merged_world(tmp, extra={research: "# Research\n"})
            code, obj, out, _e = state_line(w.root, "sample")
            expect(code == 0 and obj == {"feature": "sample", "state": "done"}, "%s: the fixture is not released before the change: %d %s" % (label, code, out))
            mutate(w)
            on_disk = sdrlib.git(w.root, "diff", "--quiet", "main", "--", "specs/sample").rc == 0 and not sdrlib.git(w.root, "ls-files", "--others", "--exclude-standard", "--", "specs/sample").text
            expect(on_disk, "%s: the files on disk are not main's, so the fixture does not test the index or the commits" % label)
            code, obj, out, _e = state_line(w.root, "sample")
            expect(code == 0 and obj == {"feature": "sample", "state": "refused"}, "%s: --state gave %d %s" % (label, code, out))
            code, out, _e = seed(w.root, "pointer", "demo")
            expect(code == 1 and "pointer-busy: sample is in flight (refused)" in out and read(w.root, FEATURE_JSON) == SAMPLE_POINTER, "%s: the pointer was released: %d %s" % (label, code, out))
            expect(len(worktrees(w.root)) == 1, "%s: a worktree is left registered: %s" % (label, worktrees(w.root)))


def case_pointer_leaves_no_scratch_behind():
    with Tmp() as tmp:
        w = merged_world(tmp)
        scratch = os.path.join(tmp, "scratch")
        os.makedirs(scratch)
        old = tempfile.tempdir
        tempfile.tempdir = scratch
        try:
            code, out, _e = seed(w.root, "pointer", "demo")
            expect(code == 0, "the release gave %d %s" % (code, out))
            put(w.root, FEATURE_JSON, SAMPLE_POINTER)
            put(w.root, "specs/sample/extra.md", "work\n")
            code, out, _e = seed(w.root, "pointer", "demo")
            expect(code == 1, "the refusal gave %d %s" % (code, out))
        finally:
            tempfile.tempdir = old
        expect(os.listdir(scratch) == [], "the seeder left scratch behind: %s" % os.listdir(scratch))
        expect(len(worktrees(w.root)) == 1, "the seeder left a worktree registered: %s" % worktrees(w.root))


@contextlib.contextmanager
def gate_spy(on_worktree):
    """Replaces the gate's `status_of` by a spy: a call on a tree other than the real one (the throwaway worktree) is handed to `on_worktree(path)`
    first; its answer, if not None, is the gate's. The real answer otherwise."""
    gate = sdrlib.load_sibling("speckit-gate.py", "speckit_gate")
    real = gate.status_of

    def spy(path, feature, *a, **kw):
        if "speckit-seed-main-" in path:
            answer = on_worktree(path)
            if answer is not None:
                return answer
        return real(path, feature, *a, **kw)
    gate.status_of = spy
    try:
        yield
    finally:
        gate.status_of = real


def case_pointer_signal_in_the_gate_leaves_nothing_and_exits_by_the_convention():
    """R22: a SIGTERM during the gate run left the `speckit-seed-main-*` directory and its entry in .git/worktrees."""
    seen = {}

    def slow_gate(path):
        seen["base"] = os.path.dirname(path)
        signal.raise_signal(signal.SIGTERM)
        time.sleep(5)  # the handler raises in this thread at once; a run that is not interrupted gets here and the case fails on the answer
        return {"state": "done", "mode": "frozen"}
    with Tmp() as tmp:
        w = merged_world(tmp)
        scratch = os.path.join(tmp, "scratch")
        os.makedirs(scratch)
        old, before = tempfile.tempdir, signal.getsignal(signal.SIGTERM)
        tempfile.tempdir = scratch
        ignored = []
        outer = signal.signal(signal.SIGTERM, lambda *_a: ignored.append(1))  # the caller's own: a run with no handler of its own does not end, and says so below
        try:
            with gate_spy(slow_gate):
                try:
                    seed(w.root, "pointer", "demo")
                    raised = None
                except sdrlib.Terminated as sig:
                    raised = sig.signum
                expect(raised == signal.SIGTERM, "a SIGTERM during the gate was swallowed (raised %r)" % raised)
                expect("base" in seen, "the spy never ran: the fixture did not reach the gate in the worktree")
                expect(os.listdir(scratch) == [] and len(worktrees(w.root)) == 1, "a SIGTERM left scratch %s or worktrees %s" % (os.listdir(scratch), worktrees(w.root)))
                expect(signal.getsignal(signal.SIGTERM) not in (before, signal.SIG_DFL) and signal.getsignal(signal.SIGTERM).__name__ == "<lambda>", "the caller's handler was not put back after the signal")
                try:
                    code = entry(["pointer", "demo", "--root", w.root])
                except sdrlib.Terminated:
                    code = "Terminated escaped the entry"
                expect(code == 128 + signal.SIGTERM, "the process entry exited %r on a SIGTERM, not 143" % code)
                expect(os.listdir(scratch) == [] and len(worktrees(w.root)) == 1, "the entry's SIGTERM left scratch %s or worktrees %s" % (os.listdir(scratch), worktrees(w.root)))
            expect(read(w.root, FEATURE_JSON) == SAMPLE_POINTER, "a terminated run wrote the pointer")
        finally:
            signal.signal(signal.SIGTERM, outer)
            tempfile.tempdir = old
    expect(signal.getsignal(signal.SIGTERM) == before, "the handler was left installed after the run")


def case_pointer_handler_is_removed_after_a_normal_run():
    if sdrlib.posix_only("SIGHUP", "pointer_handler_is_removed_after_a_normal_run"):  # memo 1.2: no SIGHUP on Windows
        return
    with Tmp() as tmp:
        w = merged_world(tmp)
        before = [signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)]
        seed(w.root, "pointer", "demo")
        expect([signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)] == before, "a normal run left a signal handler installed")


def case_pointer_clears_its_own_stale_worktree_entry_and_nothing_else():
    """A SIGKILL cannot be handled: it leaves an entry whose directory the temp cleaner later removes. The next run clears that entry by exact path."""
    with Tmp() as tmp:
        w = merged_world(tmp)
        stale_base = os.path.join(tmp, "speckit-seed-main-stale")
        other_base = os.path.join(tmp, "other-tool-stale")
        live_base = os.path.join(tmp, "speckit-seed-main-live")
        paths = {}
        for name, base in (("other", other_base), ("live", live_base), ("stale", stale_base)):  # the stale one last: the list's last block counts
            paths[name] = os.path.join(base, "tip")
            w.g("worktree", "add", "-q", "--detach", "--no-checkout", paths[name], "HEAD")
        shutil.rmtree(stale_base)
        shutil.rmtree(other_base)  # not this seeder's name: its entry stays; the live one has its directory: it stays
        expect(len(worktrees(w.root)) == 4, "the fixture did not register three extra worktrees: %s" % worktrees(w.root))
        code, out, _e = seed(w.root, "pointer", "demo")
        expect(code == 0, "the release gave %d %s" % (code, out))
        left = worktrees(w.root)
        expect(not any("speckit-seed-main-stale" in x for x in left), "the stale entry of this seeder stayed: %s" % left)
        expect(any("other-tool-stale" in x for x in left), "an entry that is not this seeder's was removed: %s" % left)
        expect(any("speckit-seed-main-live" in x for x in left), "an entry whose directory exists was removed: %s" % left)
        expect(os.path.isdir(live_base), "a live directory was removed")


def case_pointer_leaves_alone_a_stale_worktree_entry_whose_path_is_a_dangling_link():
    """A leftover entry of this seeder whose path is a symbolic link to a name that does not exist counts as present: it is left alone. git
    itself refuses to remove such an entry (it finds no `.git` behind the link), so the entry staying registered cannot tell `lexists` from
    `exists`: what does is that the removal is never asked of git."""
    if symlink_privilege_missing("pointer_leaves_alone_a_stale_worktree_entry_whose_path_is_a_dangling_link"):  # addendum D.4: machine-dependent
        return
    def go(root, tmp):
        path = os.path.join(tmp, "speckit-seed-main-dangling", "tip")
        missing = os.path.join(tmp, "no-such-name")  # inside this case's own temporary tree, and never created
        git(root, "worktree", "add", "-q", "--detach", "--no-checkout", path, "HEAD")
        shutil.rmtree(path)
        os.symlink(missing, path)
        expect(sdrlib.is_link(path) and not os.path.exists(path) and len(worktrees(root)) == 2, "the fixture is not a registered entry behind a dangling link: %s" % worktrees(root))
        with git_calls() as calls:
            clear_stale_worktrees(root)
        expect(("worktree", "list", "--porcelain") in calls, "the function did not read the worktree list: %s" % calls)
        asked = [c for c in calls if c[:2] == ("worktree", "remove")]
        expect(not asked, "the removal of an entry whose path is a dangling link was asked of git: %s" % asked)
        left = worktrees(root)
        expect(len(left) == 2 and any("speckit-seed-main-dangling" in x for x in left), "the entry behind a dangling link is no longer registered: %s" % left)
        target = os.readlink(path) if sdrlib.is_link(path) else ""
        if target.startswith("\\\\?\\"):  # native Windows answers readlink with the \\?\ prefix (a dangling target has no realpath to compare)
            target = target[4:]
        expect(sdrlib.is_link(path) and os.path.normcase(target) == os.path.normcase(missing) and not os.path.lexists(missing),
               "the link or its missing target was touched")
    with_project(go)


def case_pointer_refuses_when_the_diff_of_the_feature_directory_errors():
    """`git diff --quiet` exits 1 on a difference and 128 on an error: only 0 is `equal` (mutant: `rc == 1` counted an error as equal). Each of
    the three comparisons (the files, the index, this branch's commits) errs alone, so none hides behind another."""
    for label, mine in (("the files against main's tip", lambda a: "--cached" not in a and "HEAD" not in a),
                        ("the index against main's tip", lambda a: "--cached" in a),
                        ("this branch's commits against main's tip", lambda a: "HEAD" in a)):
        with Tmp() as tmp:
            w = merged_world(tmp)
            with git_calls(lambda a: sdrlib.Res(128, b"", "fatal: bad") if a[:2] == ("diff", "--quiet") and mine(a) else None) as calls:
                code, out, _e = seed(w.root, "pointer", "demo")
            expect([c for c in calls if c[:2] == ("diff", "--quiet") and mine(c)], "the fixture never reached the comparison of %s" % label)
            expect(code == 1 and "pointer-busy: sample is in flight (refused)" in out and read(w.root, FEATURE_JSON) == SAMPLE_POINTER,
                   "a git error on the comparison of %s counted as equal: %d %s" % (label, code, out))


def case_pointer_worktree_holds_only_what_the_gate_needs_and_is_private():
    """Only `.specify/**`, `specs/<feature>/**` and the `.git` file are materialised (--no-checkout), and the directory is mkdtemp's: random and 0700."""
    if sdrlib.posix_only("POSIX permission bits", "pointer_worktree_holds_only_what_the_gate_needs_and_is_private"):  # addendum E.3
        return
    seen = []

    def look(path):
        files = []
        for top, dirs, names in os.walk(path):
            files += [os.path.relpath(os.path.join(top, n), path) for n in names if not (top == path and n == ".git")]
        base = os.path.dirname(path)
        seen.append((files, os.path.basename(base), stat.S_IMODE(os.stat(base).st_mode), os.path.isfile(os.path.join(path, ".git"))))
        return None
    with Tmp() as tmp:
        w = merged_world(tmp)
        put(w.root, "docs/other.md", "outside the two directories\n")
        put(w.root, "src/more.py", "y = 2\n")
        w.commit("docs: more files on the branch")
        w.g("checkout", "-q", "main")
        put(w.root, "docs/other.md", "outside the two directories\n")
        put(w.root, "src/more.py", "y = 2\n")
        w.commit("docs: more files on main")
        w.g("checkout", "-q", "feat/demo")
        with gate_spy(look):
            for _i in range(2):
                put(w.root, FEATURE_JSON, SAMPLE_POINTER)
                code, out, _e = seed(w.root, "pointer", "demo")
                expect(code == 0, "the release gave %d %s" % (code, out))
    expect(len(seen) == 2, "the gate ran %d times in the worktree, not 2" % len(seen))
    for files, _name, _mode, dotgit in seen:
        expect(files and all(f.startswith(".specify" + os.sep) or f.startswith(os.path.join("specs", "sample") + os.sep) for f in files),
               "the worktree materialised more than .specify and the feature directory: %s" % [f for f in files if not f.startswith((".specify", "specs"))][:5])
        expect(dotgit, "the worktree has no .git file")
    expect(seen[0][1] != seen[1][1] and seen[0][1].startswith("speckit-seed-main-") and len(seen[0][1]) > len("speckit-seed-main-") + 5, "the scratch name is predictable: %s %s" % (seen[0][1], seen[1][1]))
    expect(all(mode == 0o700 for _f, _n, mode, _d in seen), "the scratch directory is not private: %s" % [oct(m) for _f, _n, m, _d in seen])


@named("the pointer worktree holds only what the gate needs")
def named_pointer_worktree_holds_only_what_the_gate_needs():
    """Every OS (addendum E.3): pointer_worktree_holds_only_what_the_gate_needs_and_is_private less its POSIX mode assertion (on native
    Windows the scratch directory is as private as the user's temporary folder: declared, not checked)."""
    seen = []

    def look(path):
        files = []
        for top, dirs, names in os.walk(path):
            files += [os.path.relpath(os.path.join(top, n), path) for n in names if not (top == path and n == ".git")]
        base = os.path.dirname(path)
        seen.append((files, os.path.basename(base), os.path.isfile(os.path.join(path, ".git"))))
        return None
    with Tmp() as tmp:
        w = merged_world(tmp)
        put(w.root, "docs/other.md", "outside the two directories\n")
        put(w.root, "src/more.py", "y = 2\n")
        w.commit("docs: more files on the branch")
        w.g("checkout", "-q", "main")
        put(w.root, "docs/other.md", "outside the two directories\n")
        put(w.root, "src/more.py", "y = 2\n")
        w.commit("docs: more files on main")
        w.g("checkout", "-q", "feat/demo")
        with gate_spy(look):
            for _i in range(2):
                put(w.root, FEATURE_JSON, SAMPLE_POINTER)
                code, out, _e = seed(w.root, "pointer", "demo")
                expect(code == 0, "the release gave %d %s" % (code, out))
    expect(len(seen) == 2, "the gate ran %d times in the worktree, not 2" % len(seen))
    for files, _name, dotgit in seen:
        expect(files and all(f.startswith(".specify" + os.sep) or f.startswith(os.path.join("specs", "sample") + os.sep) for f in files),
               "the worktree materialised more than .specify and the feature directory: %s" % [f for f in files if not f.startswith((".specify", "specs"))][:5])
        expect(dotgit, "the worktree has no .git file")
    expect(seen[0][1] != seen[1][1] and seen[0][1].startswith("speckit-seed-main-") and len(seen[0][1]) > len("speckit-seed-main-") + 5, "the scratch name is predictable: %s %s" % (seen[0][1], seen[1][1]))


def case_pointer_refuses_a_feature_that_is_not_in_the_roadmap():
    def go(root, tmp):
        for bad in ("nope", "../x", "a/b", ".hidden", "x y", "demo.", ""):
            code, out, _e = seed(root, "pointer", bad)
            expect(code in (1, 2) and not os.path.exists(os.path.join(root, FEATURE_JSON)), "%r gave %d and wrote a pointer: %s" % (bad, code, out))
        code, out, _e = seed(root, "pointer", "nope")
        expect(code == 1 and refused(out) == ["pointer-not-a-feature"], "an unknown feature gave %d %s" % (code, out))
    with_project(go)

    def noroadmap(root, tmp):
        os.remove(os.path.join(root, "docs", "ROADMAP.md"))
        code, out, _e = seed(root, "pointer", "demo")
        expect(code == 1 and refused(out) == ["pointer-no-roadmap"] and not os.path.exists(os.path.join(root, FEATURE_JSON)), "no roadmap gave %d %s" % (code, out))
    with_project(noroadmap)

    def sections(root, tmp):
        os.remove(os.path.join(root, "docs", "ROADMAP.md"))
        put(root, "docs/ROADMAP-notif.md", "# Notifications\n\n### notif-send\n\n- **objective** - x\n")
        put(root, "docs/ROADMAP-INDEX.md", "# Index\n\n### not-a-feature-of-any-section\n")
        code, out, _e = seed(root, "pointer", "notif-send")
        expect(code == 0, "a feature of a section roadmap is a roadmap feature: %d %s" % (code, out))
        code, out, _e = seed(root, "pointer", "not-a-feature-of-any-section")
        expect(code == 1, "the index lists no features: %d" % code)
    with_project(sections)


def case_pointer_ignores_headings_in_comments_and_fences():
    def go(root, tmp):
        text = roadmap_text() + "\n<!--\n### only-in-comment\n-->\n\n```\n### only-in-fence\n```\n\n<!-- ### same-line-comment -->\n"
        put(root, "docs/ROADMAP.md", text)
        commit(root, "docs")
        for slug in ("only-in-comment", "only-in-fence", "same-line-comment"):
            code, out, _e = seed(root, "pointer", slug)
            expect(code == 1 and refused(out) == ["pointer-not-a-feature"] and not os.path.exists(os.path.join(root, FEATURE_JSON)), "a heading only in a comment or a fence (%s) gave %d %s" % (slug, code, out))
        code, out, _e = seed(root, "pointer", "demo")
        expect(code == 0, "a real entry still works: %d %s" % (code, out))
    with_project(go)


def case_pointer_refuses_a_bad_existing_file_and_a_missing_install():
    if sdrlib.posix_only("fifo", "pointer_refuses_a_bad_existing_file_and_a_missing_install"):  # memo 1.2: mkfifo
        return
    def go(root, tmp):
        sentinel = os.path.join(tmp, "sentinel.txt")
        put(tmp, "sentinel.txt", '{"feature_directory":"specs/demo"}\n')
        os.symlink(sentinel, os.path.join(root, FEATURE_JSON))
        code, out, _e = seed(root, "pointer", "demo")
        expect(code == 1 and refused(out) == ["pointer-shared"], "a symlinked pointer gave %d %s" % (code, out))
        expect(sdrlib.is_link(os.path.join(root, FEATURE_JSON)) and open(sentinel, encoding="utf-8").read() == '{"feature_directory":"specs/demo"}\n', "the link or its target was changed")
        os.remove(os.path.join(root, FEATURE_JSON))
        os.mkfifo(os.path.join(root, FEATURE_JSON))
        code, out, _e = seed(root, "pointer", "demo")
        expect(code == 1 and refused(out) == ["pointer-unreadable"], "a FIFO pointer gave %d %s (it must not hang)" % (code, out))
        os.remove(os.path.join(root, FEATURE_JSON))
        os.makedirs(os.path.join(root, FEATURE_JSON))
        code, out, _e = seed(root, "pointer", "demo")
        expect(code == 1 and refused(out) == ["pointer-unreadable"], "a directory pointer gave %d %s" % (code, out))
        os.rmdir(os.path.join(root, FEATURE_JSON))
        put(root, FEATURE_JSON, '{"feature_directory":"%s"}' % "/no-such-place-for-the-test/x")
        code, out, _e = seed(root, "pointer", "demo")
        expect(code == 1 and refused(out) == ["pointer-elsewhere"], "a foreign pointer gave %d %s" % (code, out))
    with_project(go)

    def noinstall(root, tmp):
        code, out, _e = seed(root, "pointer", "demo")
        expect(code == 1 and refused(out) == ["no-specify-dir"] and not os.path.exists(os.path.join(root, SPECIFY_DIR)), "no .specify gave %d %s (the seeder never creates it)" % (code, out))
    with_project(noinstall, specify=False, skill=False)


def case_seed_takes_the_lock():
    def go(root, tmp):
        lock_file = sdrlib.lock_path(root, "seed")
        child = lock_holder(lock_file)
        try:
            expect(child.stdout.readline().strip() == "ready", "the child did not take the lock")
            with environ(SDR_LOCK_WAIT_S="0.4"):
                rc, out, _e = seed(root, "pointer", "demo")
                expect(rc == 2 and "lock" in out, "pointer did not wait for the held lock and time out as exit 2: %d %s" % (rc, out))
                expect(not os.path.exists(os.path.join(root, FEATURE_JSON)), "the pointer was written while another seed held the lock")
                rc, out, _e = seed(root, "constitution")
                expect(rc == 2 and "lock" in out and read(root, CONSTITUTION) == TEMPLATE, "constitution did not wait for the held lock: %d %s" % (rc, out))
        finally:
            child.stdin.close()
            child.wait(10)
        rc, out, _e = seed(root, "pointer", "demo")
        expect(rc == 0, "pointer failed once the lock was free: %d %s" % (rc, out))
    with_project(go)


# ---------------------------------------------------------------------------
# constitution
# ---------------------------------------------------------------------------


def constitution(root, *extra):
    return seed(root, "constitution", *extra)


def region_of(text):
    s = text.index(BEGIN_MARK)
    e = text.index(END_MARK) + len(END_MARK)
    return text[s:e]


def case_constitution_has_no_placeholder():
    def go(root, tmp):
        with environ(SDR_TODAY=TODAY):
            code, out, _e = constitution(root)
        text = read(root, CONSTITUTION)
        expect(code == 0, "constitution gave %d %s" % (code, out))
        expect(not PLACEHOLDER_RE.search(text), "the output keeps a placeholder token: %s" % PLACEHOLDER_RE.search(text))
        expect(text.startswith("# proj Constitution\n"), "the skeleton title is %r" % text[:30])
        expect(text.rstrip().endswith("**Version**: 1.0.0 | **Ratified**: %s | **Last Amended**: %s" % (TODAY, TODAY)), "the skeleton closing line is missing: %r" % text[-120:])
    with_project(go)


def case_constitution_pristine_template_becomes_a_skeleton_and_prose_is_not_a_template():
    def go(root, tmp):
        put(root, CONSTITUTION, "# Our rules\n\nSee [TODO] and [RFC] before you start.\n\nBe kind.")
        commit(root, ".specify")
        code, out, _e = constitution(root)
        text = read(root, CONSTITUTION)
        expect(code == 0 and text.startswith("# Our rules\n\nSee [TODO] and [RFC] before you start.\n\nBe kind.\n\n" + BEGIN_MARK), "a project's own text with brackets was replaced: %r" % text[:120])
    with_project(go)


def no_marker_samples():
    """(label, text) of files with no marker that are the user's, whatever tokens or template fragments they hold."""
    first = TEMPLATE.split("\n", 1)[1]
    return [("a token in prose", "We call the product [PROJECT_NAME] in docs.\nRule 1: never push on Fridays.\n"),
            ("an underscore token as prose", "[TODO_X] fix before release.\nRule 2: tests first.\n"),
            ("the template with a rule line added", TEMPLATE.replace("## Governance", "## Governance\nRule 3: review every merge.")),
            ("the template with an example comment rewritten", TEMPLATE.replace("<!-- Example: I. Library-First -->", "<!-- Example: I. Never push on Fridays -->", 1).replace("[PROJECT_NAME]", "[PROJECT_NAME] and our rule")),
            ("the template body with its heading changed", "# Our Constitution\n" + first),
            ("the template without its last token", TEMPLATE.replace("[LAST_AMENDED_DATE]", "today")),
            ("the template with a comment of the user's rules added", TEMPLATE.replace("## Governance", "<!-- Rule 5: never push on Fridays -->\n## Governance")),
            ("the template with two of its tokens swapped", TEMPLATE.replace("[PRINCIPLE_1_NAME]", "@@").replace("[PRINCIPLE_2_NAME]", "[PRINCIPLE_1_NAME]").replace("@@", "[PRINCIPLE_2_NAME]")),
            ("a bom and a token", "\ufeff" + TEMPLATE),
            ("crlf prose", "# Mine\r\nRule [PROJECT_NAME]\r\n"),
            ("no trailing newline", "Rule 1: [GOVERNANCE_RULES] decides"),
            ("a fragment of the template", first[:200])]


def case_constitution_no_marker_prose_is_never_replaced():
    for label, content in no_marker_samples():
        def go(root, tmp, content=content, label=label):
            put(root, CONSTITUTION, content)
            commit(root, ".specify")
            before = read_bytes(root, CONSTITUTION)
            code, out, _e = constitution(root)
            after = read_bytes(root, CONSTITUTION)
            expect(code == 0 and after.startswith(before) and BEGIN_MARK.encode() in after[len(before):], "%s: the user's bytes were not kept in front of the region (code %d): %r" % (label, code, after[:100]))
            expect(after.count(BEGIN_MARK.encode()) == 1, "%s: the region is not written once" % label)
        with_project(go)

    def own_template_copy(root, tmp):
        put(root, TEMPLATE_PATH, "# [PROJECT_NAME] Constitution\n\n[PRINCIPLE_1_NAME]\n")
        put(root, CONSTITUTION, "# [PROJECT_NAME] Constitution  \r\n\r\n[PRINCIPLE_1_NAME]\r\n\r\n")
        commit(root, ".specify")
        code, out, _e = constitution(root)
        text = read(root, CONSTITUTION)
        expect(code == 0 and text.startswith("# proj Constitution") and not PLACEHOLDER_RE.search(text), "a file equal to the project's own template copy (CRLF, trailing spaces) was not seen as pristine: %r" % text[:80])
    with_project(own_template_copy)

    def edited_next_to_a_template_copy(root, tmp):
        put(root, TEMPLATE_PATH, TEMPLATE)
        mine = TEMPLATE.replace("[GOVERNANCE_RULES]", "Rule 4: never push on Fridays.")
        put(root, CONSTITUTION, mine)
        commit(root, ".specify")
        code, out, _e = constitution(root)
        expect(code == 0 and read(root, CONSTITUTION).startswith(mine), "a template the user filled in was replaced (code %d)" % code)
    with_project(edited_next_to_a_template_copy)

    def whole_template_without_a_copy(root, tmp):
        os.remove(os.path.join(root, *TEMPLATE_PATH.split("/")))
        code, out, _e = constitution(root)
        expect(code == 0 and read(root, CONSTITUTION).startswith(TEMPLATE + "\n" + BEGIN_MARK), "the untouched template, with no copy of it in the project, is the user's file and was not kept: %d %s" % (code, out))
    with_project(whole_template_without_a_copy)


def case_constitution_no_marker_fuzz():
    """The user's bytes survive in front of the region in every no-marker case that is not the template: a deterministic mix of prose,
    tokens, template lines, CRLF, a byte-order mark and a missing final newline, each built from fixed pieces."""
    pieces = ["Rule 1: never push on Fridays.", "We call it [PROJECT_NAME] here.", "[TODO_X]", "[RFC]", "## Governance", "### [PRINCIPLE_1_NAME]",
              "<!-- Example: II. CLI Interface -->", "**Version**: [CONSTITUTION_VERSION] | **Ratified**: [RATIFICATION_DATE]", "", "  ", "# [PROJECT_NAME] Constitution", "caf\u00e9 \u2713"]
    with Tmp() as tmp:
        root = project(tmp)
        n = checked = 0
        for i in range(FUZZ_CASES):
            k = 1 + i % 7
            lines = [pieces[(i * 7 + j * 5 + (i >> 3)) % len(pieces)] for j in range(k)]
            eol = "\r\n" if i % 3 == 1 else "\n"
            text = eol.join(lines) + ("" if i % 4 == 0 else eol)
            if i % 5 == 2:
                text = "\ufeff" + text
            put(root, CONSTITUTION, text)
            plan = plan_constitution(root)
            n += 1
            if is_pristine(root, text):
                expect(not text.strip() or normalised(text) == normalised(TEMPLATE), "case %d was taken for the template: %r" % (i, text[:60]))
                continue
            checked += 1
            old_b, new_b = text.encode("utf-8"), plan["new"].encode("utf-8")
            expect(new_b.startswith(old_b), "case %d: the user's bytes were changed (sha %s vs %s)" % (i, hashlib.sha256(old_b).hexdigest()[:12], hashlib.sha256(new_b[:len(old_b)]).hexdigest()[:12]))
        expect(n == FUZZ_CASES and checked > FUZZ_CASES // 2, "the fuzz ran %d cases and judged %d" % (n, checked))


def case_constitution_idempotent():
    def go(root, tmp):
        code, out, _e = constitution(root)
        expect(code == 0 and "written" in out.splitlines(), "the first run gave %d %s" % (code, out))
        path = os.path.join(root, CONSTITUTION)
        first, ino = read(root, CONSTITUTION), os.stat(path).st_ino
        code, out, _e = constitution(root)
        expect(code == 0 and "unchanged" in out.splitlines() and read(root, CONSTITUTION) == first and os.stat(path).st_ino == ino,
               "a second run was not `unchanged` or rewrote the file: %d %s" % (code, out))
        code, out, _e = constitution(root, "--check")
        expect(code == 0 and "unchanged" in out.splitlines(), "--check after a write gave %d %s" % (code, out))
    with_project(go)


def user_texts():
    return {"before": "My own rule: always say hello.\n", "after": "\nAnother of my rules, after the region.\n"}


def case_constitution_outside_text_survives():
    def written(root, tmp):
        before, after = user_texts()["before"], user_texts()["after"]
        code, _o, _e = constitution(root)
        text = read(root, CONSTITUTION)
        s = text.index(BEGIN_MARK)
        e = text.index(END_MARK) + len(END_MARK)
        put(root, CONSTITUTION, before + "## Roadmap decisions\n(a heading of mine that looks like the region's)\n" + text[s:e] + after)
        keep = read(root, CONSTITUTION)
        put(root, "docs/ROADMAP.md", roadmap_text(LEDGER_ROWS[:1]))
        commit(root, "docs")
        code, out, _e = constitution(root)
        new = read(root, CONSTITUTION)
        expect(code == 0 and "written" in out.splitlines(), "the changed ledger was not written: %d %s" % (code, out))
        expect(new.startswith(keep[:keep.index(BEGIN_MARK)]) and new.endswith(keep[keep.index(END_MARK) + len(END_MARK):]), "text outside the markers changed:\n%r\n%r" % (keep[:80], new[:80]))
        expect(region_of(new) != region_of(keep), "the region did not change with the ledger")
    with_project(written)

    def crlf(root, tmp):
        put(root, CONSTITUTION, "# Mine\r\n\r\nrule one\r\n")
        commit(root, ".specify")
        code, out, _e = constitution(root)
        text = read(root, CONSTITUTION)
        expect(code == 0 and text.startswith("# Mine\r\n\r\nrule one\r\n\r\n" + BEGIN_MARK + "\r\n"), "a CRLF file was not kept CRLF at the join: %r" % text[:80])
        expect("\n" not in text.replace("\r\n", ""), "the region mixes line endings")
        put(root, CONSTITUTION, text + "tail after the region")
        put(root, "docs/ROADMAP.md", roadmap_text(LEDGER_ROWS[:2]))
        commit(root, "docs")
        code, out, _e = constitution(root)
        new = read(root, CONSTITUTION)
        expect(code == 0 and new.startswith("# Mine\r\n\r\nrule one\r\n\r\n") and new.endswith("\r\ntail after the region") and "\n" not in new.replace("\r\n", ""), "CRLF file after a rewrite: %r" % new[-80:])
    with_project(crlf)

    def no_newline(root, tmp):
        put(root, CONSTITUTION, "no trailing newline here")
        commit(root, ".specify")
        code, out, _e = constitution(root)
        text = read(root, CONSTITUTION)
        expect(code == 0 and text.startswith("no trailing newline here\n\n" + BEGIN_MARK), "a file with no trailing newline was not joined cleanly: %r" % text[:60])
        code, out, _e = constitution(root)
        expect(code == 0 and "unchanged" in out.splitlines(), "an appended region is not idempotent: %s" % out)
    with_project(no_newline)

    def own_constitution(root, tmp):
        mine = "# Project rules\n\nWrite tests first.\nNever ship on Fridays.\n"
        put(root, CONSTITUTION, mine)
        commit(root, ".specify")
        code, out, _e = constitution(root)
        text = read(root, CONSTITUTION)
        expect(code == 0 and text.startswith(mine + "\n" + BEGIN_MARK) and text.endswith(END_MARK + "\n"), "a project's own constitution was not kept whole: %r" % text[:100])
    with_project(own_constitution)


def case_constitution_refuses_malformed_regions():
    block = BEGIN_MARK + "\nold\n" + END_MARK + "\n"
    for label, content in (("two regions", "a\n" + block + "b\n" + block),
                           ("a missing end marker", "a\n" + BEGIN_MARK + "\nold\n"),
                           ("a missing begin marker", "a\n" + END_MARK + "\n"),
                           ("end before begin", END_MARK + "\n" + BEGIN_MARK + "\n"),
                           ("an inline marker", "see " + BEGIN_MARK + " and " + END_MARK + "\n"),
                           ("a marker behind a byte-order mark", "\ufeff" + block)):
        def go(root, tmp, content=content, label=label):
            put(root, CONSTITUTION, content)
            commit(root, ".specify")
            code, out, _e = constitution(root)
            expect(code == 1 and refused(out) == ["region-malformed"], "%s gave %d %s" % (label, code, out))
            expect(read(root, CONSTITUTION) == content, "%s: the file was changed" % label)
            code, out, _e = constitution(root, "--check")
            expect(code == 1 and read(root, CONSTITUTION) == content, "%s: --check gave %d" % (label, code))
        with_project(go)


def case_constitution_refuses_markers_inside_a_fence():
    block = BEGIN_MARK + "\nold\n" + END_MARK + "\n"
    for label, content in (("a region inside a fenced block", "mine\n\n```\n" + block + "```\n"),
                           ("a region behind an unterminated fence", "mine\n~~~\n" + block),
                           ("no region and an unterminated fence", "mine\n\n```python\nprint(1)\n")):
        def go(root, tmp, content=content, label=label):
            put(root, CONSTITUTION, content)
            commit(root, ".specify")
            code, out, _e = constitution(root)
            expect(code == 1 and refused(out) == ["region-malformed"] and read(root, CONSTITUTION) == content, "%s gave %d %s (the file must stay as it was)" % (label, code, out))
            code, out, _e = constitution(root, "--check")
            expect(code == 1 and read(root, CONSTITUTION) == content, "%s: --check gave %d" % (label, code))
        with_project(go)

    def closed_fence_is_fine(root, tmp):
        content = "mine\n\n```\nexample\n```\n"
        put(root, CONSTITUTION, content)
        commit(root, ".specify")
        code, out, _e = constitution(root)
        expect(code == 0 and read(root, CONSTITUTION).startswith(content + "\n" + BEGIN_MARK), "a closed fence of the user's is allowed: %d %s" % (code, out))
    with_project(closed_fence_is_fine)


def case_constitution_removes_its_own_stale_temporaries_only():
    if symlink_privilege_missing("constitution_removes_its_own_stale_temporaries_only"):  # addendum D.4: machine-dependent
        return
    def go(root, tmp):
        mem = os.path.join(root, ".specify", "memory")
        put(root, ".specify/memory/.tmp-4242-0a1b2c3d", "half a write")
        put(root, ".specify/memory/.tmp-notmine", "keep")
        put(root, ".specify/memory/.tmp-1-0a1b2c3dd", "keep (nine hex)")
        put(root, ".specify/memory/notes.txt", "keep")
        put(tmp, "sentinel.txt", "sentinel\n")
        os.symlink(os.path.join(tmp, "sentinel.txt"), os.path.join(mem, ".tmp-7-aaaaaaaa"))
        os.makedirs(os.path.join(mem, ".tmp-8-bbbbbbbb"))
        put(root, ".specify/.tmp-5-aabbccdd", "half a pointer write")
        os.symlink(os.path.join(tmp, "sentinel.txt"), os.path.join(root, ".specify", ".tmp-6-aabbccdd"))
        put(root, ".specify/deeper/.tmp-5-aabbccdd", "keep: not directly in .specify")
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and "stale-temp" in out and ".tmp-4242-0a1b2c3d" in out, "the stale temporary is named as a warning: %d %s" % (code, out))
        code, out, _e = constitution(root, "--check")
        expect(code == 1 and os.path.exists(os.path.join(mem, ".tmp-4242-0a1b2c3d")), "--check is read-only: it must not remove a temporary: %d %s" % (code, out))
        code, out, _e = constitution(root)
        expect(code == 0 and "written" in out.splitlines(), "constitution gave %d %s" % (code, out))
        left = sorted(os.listdir(mem))
        expect(left == [".tmp-1-0a1b2c3dd", ".tmp-7-aaaaaaaa", ".tmp-8-bbbbbbbb", ".tmp-notmine", "constitution.md", "notes.txt"], "the wrong files were removed: %s" % left)
        expect(open(os.path.join(tmp, "sentinel.txt"), encoding="utf-8").read() == "sentinel\n", "a link's target was touched")
        spec = os.path.join(root, ".specify")
        expect(not os.path.exists(os.path.join(spec, ".tmp-5-aabbccdd")), "the pointer's stale temporary in .specify/ was not swept")
        expect(sdrlib.is_link(os.path.join(spec, ".tmp-6-aabbccdd")) and os.path.exists(os.path.join(spec, "deeper", ".tmp-5-aabbccdd")), "a link or a deeper file was removed from .specify/")
    with_project(go, tracked=False)

    def a_link_is_not_a_stale_temporary(root, tmp):
        put(tmp, "sentinel.txt", "sentinel\n")
        os.symlink(os.path.join(tmp, "sentinel.txt"), os.path.join(root, ".specify", ".tmp-6-aabbccdd"))
        code, out, _e = seed(root, "preflight")
        expect(code == 1 and refused(out) == ["specify-untracked"] and "stale-temp" not in out, "an untracked link named like a temporary is not a stale temporary: %d %s" % (code, out))
    with_project(a_link_is_not_a_stale_temporary)

    def preflight_passes(root, tmp):
        put(root, ".specify/memory/.tmp-4242-0a1b2c3d", "half a write")
        code, out, _e = seed(root, "preflight")
        expect(code == 0, "a stale temporary of the seeder's own must not refuse a preflight: %d %s" % (code, out))
    with_project(preflight_passes)


def case_constitution_refuses_unsafe_files():
    if sdrlib.posix_only("fifo", "constitution_refuses_unsafe_files"):  # memo 1.2: mkfifo
        return
    def link(root, tmp):
        put(tmp, "sentinel.md", "sentinel text\n")
        os.remove(os.path.join(root, CONSTITUTION))
        os.symlink(os.path.join(tmp, "sentinel.md"), os.path.join(root, CONSTITUTION))
        code, out, _e = constitution(root)
        expect(code == 1 and refused(out) == ["constitution-unsafe"], "a constitution that is a link gave %d %s" % (code, out))
        expect(sdrlib.is_link(os.path.join(root, CONSTITUTION)) and open(os.path.join(tmp, "sentinel.md"), encoding="utf-8").read() == "sentinel text\n", "the link or its target was changed")
    with_project(link, tracked=False)

    def fifo(root, tmp):
        os.remove(os.path.join(root, CONSTITUTION))
        os.mkfifo(os.path.join(root, CONSTITUTION))
        code, out, _e = constitution(root)
        expect(code == 1 and refused(out) == ["constitution-unsafe"], "a FIFO constitution gave %d %s (it must not hang)" % (code, out))
    with_project(fifo, tracked=False)

    def directory(root, tmp):
        os.remove(os.path.join(root, CONSTITUTION))
        os.makedirs(os.path.join(root, CONSTITUTION))
        code, out, _e = constitution(root)
        expect(code == 1 and refused(out) == ["constitution-unsafe"] and os.path.isdir(os.path.join(root, CONSTITUTION)), "a directory constitution gave %d %s" % (code, out))
    with_project(directory, tracked=False)

    def memory_link(root, tmp):
        real = os.path.join(tmp, "elsewhere")
        os.makedirs(real)
        shutil.rmtree(os.path.join(root, SPECIFY_DIR, "memory"))
        os.symlink(real, os.path.join(root, SPECIFY_DIR, "memory"))
        code, out, _e = constitution(root)
        expect(code == 1 and refused(out) == ["constitution-unsafe"] and os.listdir(real) == [], "a memory directory that is a link gave %d %s" % (code, out))
    with_project(memory_link, tracked=False)

    def no_specify(root, tmp):
        code, out, _e = constitution(root)
        expect(code == 1 and refused(out) == ["no-specify-dir"] and not os.path.exists(os.path.join(root, SPECIFY_DIR)), "no .specify gave %d %s" % (code, out))
    with_project(no_specify, specify=False, skill=False)

    for label, content in (("binary", b"a\x00b"), ("not utf-8", b"\xff\xfe\xfd")):
        def unreadable(root, tmp, content=content, label=label):
            put(root, CONSTITUTION, content)
            code, out, _e = constitution(root)
            expect(code == 1 and refused(out) == ["constitution-unreadable"] and read_bytes(root, CONSTITUTION) == content, "a %s constitution gave %d %s" % (label, code, out))
        with_project(unreadable)


def read_bytes(root, rel):
    with open(os.path.join(root, *rel.split("/")), "rb") as fh:
        return fh.read()


def sections_of(text):
    """{heading: [bullets]} of the three decision sections of the region."""
    out, cur = {}, None
    for ln in region_of(text).splitlines():
        if ln.startswith("### "):
            cur = ln[4:]
            out[cur] = []
        elif ln.startswith("## "):
            cur = None
        elif cur is not None and ln.startswith("- "):
            out[cur].append(ln)
    return out


def case_constitution_not_decided_never_settled():
    def go(root, tmp):
        code, out, _e = constitution(root)
        secs = sections_of(read(root, CONSTITUTION))
        expect(code == 0, "constitution gave %d %s" % (code, out))
        settled = " ".join(secs["Settled decisions"])
        expect("Alpha theme" in settled and "Pipe theme" in settled, "a decided row is missing from the settled list: %s" % settled[:200])
        expect("Beta theme" not in settled and "Gamma theme" not in settled and "Delta theme" not in settled, "a row that is not decided is a settled decision: %s" % settled[:300])
        expect(len(secs["Not decided"]) == 1 and "Beta theme" in secs["Not decided"][0] and "do not assume" in secs["Not decided"][0].lower(), "the not-decided row is not listed as such: %s" % secs["Not decided"])
        expect(len(secs["Deferred"]) == 1 and "Gamma theme" in secs["Deferred"][0], "the deferred row is not listed under Deferred: %s" % secs["Deferred"])
        expect("Delta theme" not in read(root, CONSTITUTION), "an N/A row was not omitted")
        expect("Settled by the owner: do not re-decide." in secs["Settled decisions"][0] and "docs/ROADMAP.md" in secs["Settled decisions"][0], "a settled bullet lacks its sentences: %s" % secs["Settled decisions"][0])
    with_project(go)

    def empty_decision(root, tmp):
        put(root, "docs/ROADMAP.md", roadmap_text([("Empty theme", ""), ("Real theme", "Do it this way.")]))
        commit(root, "docs")
        code, out, _e = constitution(root)
        secs = sections_of(read(root, CONSTITUTION))
        expect(code == 0 and "Empty theme" in " ".join(secs["Not decided"]) and "Empty theme" not in " ".join(secs["Settled decisions"]), "a decided row with no decision text was settled: %s" % secs)
    with_project(empty_decision)


def case_constitution_a_manager_decided_row_is_never_settled_by_the_owner():
    """#25: a ledger row the manager decided under the owner's delegation became a bullet saying both "Decided by the manager" and "Settled by
    the owner". It keeps "do not re-decide" and drops only the false attribution; an owner row keeps the owner tail."""
    def go(root, tmp):
        put(root, "docs/ROADMAP.md", roadmap_text([("Money", "integer cents - the owner answered on 2026-09-20"),
                                                   ("Time zones", "**Decided by the manager (owner's delegation of 2026-09-29)**: store UTC, render local - cheapest to reverse")]))
        commit(root, "docs")
        code, out, _e = constitution(root)
        expect(code == 0, "constitution gave %d %s" % (code, out))
        settled = sections_of(read(root, CONSTITUTION))["Settled decisions"]
        money = [b for b in settled if "**Money**" in b]
        zones = [b for b in settled if "**Time zones**" in b]
        expect(len(money) == 1 and money[0].endswith("Settled by the owner: do not re-decide."), "the owner's row lost its tail: %s" % money)
        expect(len(zones) == 1 and zones[0].endswith("Decided by the manager under the owner's delegation, not by the owner: do not re-decide; the owner reviews it."),
               "the manager's row does not end with its own tail: %s" % zones)
        expect("do not re-decide" in zones[0] and "Settled by the owner" not in zones[0], "the manager's row says it was settled by the owner, or lost do not re-decide: %s" % zones[0])
        code, out, _e = constitution(root, "--check")
        expect(code == 0 and "unchanged" in out.splitlines(), "--check after the write gave %d %s" % (code, out))
    with_project(go)


def case_constitution_check_is_read_only_and_sees_staleness():
    def go(root, tmp):
        before = read(root, CONSTITUTION)
        code, out, _e = constitution(root, "--check")
        expect(code == 1 and refused(out) == ["constitution-stale"] and read(root, CONSTITUTION) == before, "--check before any region gave %d %s (it must not write)" % (code, out))
        constitution(root)
        written = read(root, CONSTITUTION)
        code, out, _e = constitution(root, "--check")
        expect(code == 0 and "unchanged" in out.splitlines() and read(root, CONSTITUTION) == written, "--check after a write gave %d %s" % (code, out))
        put(root, "docs/ROADMAP.md", roadmap_text([LEDGER_ROWS[0][0:1] + ("Use the outbox pattern, and also that one.",)] + LEDGER_ROWS[1:]))
        commit(root, "docs")
        code, out, _e = constitution(root, "--check")
        expect(code == 1 and refused(out) == ["constitution-stale"] and read(root, CONSTITUTION) == written, "--check after a ledger edit gave %d %s (stale, and no write)" % (code, out))
    with_project(go)


def case_constitution_version_rule():
    def go(root, tmp):
        def version():
            m = VERSION_LINE_RE.search(read(root, CONSTITUTION))
            return int(m.group(1)), m.group(2)
        constitution(root)
        n1, h1 = version()
        expect(n1 == 1, "the first write is 1.1.0, got 1.%d.0" % n1)
        constitution(root)
        expect(version() == (1, h1), "an unchanged run moved the version: %s" % (version(),))
        put(root, "docs/ROADMAP.md", roadmap_text(LEDGER_ROWS[:2]))
        commit(root, "docs")
        constitution(root)
        n2, h2 = version()
        expect(n2 == 2 and h2 != h1, "a ledger change gave 1.%d.0 (%s), expected 1.2.0 with a new hash" % (n2, h2))
        constitution(root)
        expect(version() == (2, h2), "a second unchanged run moved the version: %s" % (version(),))
        put(root, "docs/process/pipeline.json", '{"gate": "make test"}\n')
        commit(root, "docs")
        constitution(root)
        expect(version()[0] == 3, "a changed test command did not bump the version: %s" % (version(),))
    with_project(go)


def case_constitution_missing_ledger_is_exit_1():
    for label, text in (("no roadmap file", None), ("no ledger block", "# Roadmap\n\n### demo\n"), ("a ledger with no rows", "# R\n\n## Cross-Cutting Decisions\n\nnothing yet\n"),
                        ("a row with no decision column", "# R\n\n## Cross-Cutting Decisions\n\n| Theme | Decision |\n|---|---|\n| lonely |\n")):
        def go(root, tmp, text=text, label=label):
            if text is None:
                os.remove(os.path.join(root, "docs", "ROADMAP.md"))
            else:
                put(root, "docs/ROADMAP.md", text)
            before = read(root, CONSTITUTION)
            code, out, _e = constitution(root)
            expect(code == 1 and refused(out) == ["no-ledger"] and read(root, CONSTITUTION) == before, "%s gave %d %s" % (label, code, out))
        with_project(go)


def broken_pack(tmp, text):
    path = os.path.join(tmp, "pack.md")
    put(tmp, "pack.md", text)
    return path


def good_pack_text():
    with open(PACK_PATH, encoding="utf-8") as fh:
        return fh.read()


def case_constitution_refuses_a_broken_pack():
    good = good_pack_text()
    variants = (("a missing begin marker", good.replace(PACK_BEGIN, "")), ("a missing end marker", good.replace(PACK_END, "")),
                ("a duplicated begin marker", good.replace(PACK_BEGIN, PACK_BEGIN + "\n" + PACK_BEGIN)), ("end before begin", PACK_END + "\n" + good.replace(PACK_END, "")),
                ("four headings", good.replace("### Rules live where tests reach", "Rules live where tests reach")), ("six headings", good.replace(PACK_END, "### A sixth\n\nx\n" + PACK_END)),
                ("a placeholder token", good.replace("### Surgical", "[SOME_TOKEN]\n### Surgical")), ("a region marker", good.replace("### Surgical", BEGIN_MARK + "\n### Surgical")),
                ("an empty file", ""), ("an empty block", PACK_BEGIN + "\n" + PACK_END))
    for label, text in variants:
        def go(root, tmp, text=text, label=label):
            before = read(root, CONSTITUTION)
            with patched("PACK_PATH", broken_pack(tmp, text)):
                code, out, _e = constitution(root)
                chk, _o, _e = constitution(root, "--check")
            expect(code == 1 and refused(out) == ["pack"], "%s gave %d %s" % (label, code, out))
            expect(chk == 1 and read(root, CONSTITUTION) == before, "%s: --check gave %d or the file changed" % (label, chk))
        with_project(go)

    def binary(root, tmp):
        path = os.path.join(tmp, "pack.md")
        put(tmp, "pack.md", b"\x00\x01")
        with patched("PACK_PATH", path):
            code, out, _e = constitution(root)
        expect(code == 1 and refused(out) == ["pack"], "a binary pack gave %d %s" % (code, out))
    with_project(binary)


def case_constitution_refuses_without_pack():
    def go(root, tmp):
        before = read(root, CONSTITUTION)
        with patched("PACK_PATH", os.path.join(tmp, "no-such-pack.md")):
            code, out, _e = constitution(root)
        expect(code == 1 and refused(out) == ["pack"] and "no empty pack" in out and read(root, CONSTITUTION) == before, "a missing pack gave %d %s" % (code, out))
    with_project(go)


def case_constitution_pack_edit_makes_check_stale():
    def go(root, tmp):
        path = os.path.join(tmp, "pack.md")
        put(tmp, "pack.md", good_pack_text())
        with patched("PACK_PATH", path):
            code, _o, _e = constitution(root)
            expect(code == 0, "writing with the copied pack gave %d" % code)
            chk, _o, _e = constitution(root, "--check")
            expect(chk == 0, "--check right after a write gave %d" % chk)
            put(tmp, "pack.md", good_pack_text().replace("Local authority only", "Local authority alone"))
            chk, out, _e = constitution(root, "--check")
            expect(chk == 1 and refused(out) == ["constitution-stale"], "after one word of the pack changed, --check gave %d %s" % (chk, out))
            constitution(root)
            expect("Local authority alone" in read(root, CONSTITUTION), "the edited pack was not written")
    with_project(go)


def case_constitution_region_holds_the_pack_verbatim():
    def go(root, tmp):
        constitution(root)
        text = read(root, CONSTITUTION)
        pack = good_pack_text()
        block = pack[pack.index(PACK_BEGIN) + len(PACK_BEGIN):pack.index(PACK_END)].strip("\n")
        region = region_of(text)
        expect(block in region, "the pack block is not in the region verbatim")
        heads = [ln for ln in region.splitlines() if ln.startswith("### ")]
        for name in ("Surgical changes and nothing unrequested", "Local authority only", "Never invent an API", "Rules live where tests reach", "Tests are required tasks"):
            expect("### " + name in heads, "the principle %r is missing from the region" % name)
        expect("Tests are required for every acceptance scenario." in region, "the tests-required clause is not in the region")
        expect(text.count(BEGIN_MARK) == 1 and text.count(END_MARK) == 1, "the region markers are not one pair")
    with_project(go)


def case_constitution_bullets_are_one_line_and_cannot_break_the_region():
    def go(root, tmp):
        code, out, _e = constitution(root)
        text = read(root, CONSTITUTION)
        pipe = [ln for ln in sections_of(text)["Settled decisions"] if "Pipe theme" in ln]
        expect(code == 0 and len(pipe) == 1, "the pipe row is not one bullet: %s" % pipe)
        expect("left | right" in pipe[0] and "`tick`" in pipe[0] and "a break" in pipe[0], "the row text was damaged: %s" % pipe[0])
        expect("<br>" not in pipe[0] and "<!--" not in pipe[0] and text.count(END_MARK) == 1 and text.count("\n### not a heading") == 0, "the row text broke the region or made a heading")
        expect(not PLACEHOLDER_RE.search(text), "a bracketed token from the ledger survived: %s" % PLACEHOLDER_RE.search(text))
        expect("\\[TODO_X\\]" in pipe[0], "the token was not escaped: %s" % pipe[0])
        code, out, _e = constitution(root)
        expect("unchanged" in out.splitlines(), "a region with escaped text is not idempotent")
    with_project(go)


def case_constitution_test_command_line():
    def go(root, tmp):
        constitution(root)
        text = read(root, CONSTITUTION)
        expect("The test command is `python -m pytest -q`. Run it from the project root." in text, "the test command line is wrong: %s" % text[-400:])
        put(root, "docs/process/pipeline.json", '{"gate": "make test", "confirmed": true}\n')
        constitution(root)
        expect("`make test`" not in read(root, CONSTITUTION) and "pytest" in read(root, CONSTITUTION), "the working-tree pipeline.json (not main's committed copy) was read")
        commit(root, "docs")
        constitution(root)
        expect("The test command is `make test`." in read(root, CONSTITUTION), "main's committed gate was not read")
    with_project(go)

    def nogate(root, tmp):
        constitution(root)
        expect("No test command is confirmed" in read(root, CONSTITUTION), "a project with no gate is not told so")
    with_project(nogate, config=None)

    # G-F7 (G-REV-6): a gate that nobody confirmed is a guess and is never written down as the test command
    for label, cfg in (("confirmed false", '{"gate": "echo guess", "confirmed": false}\n'), ("confirmed absent", '{"gate": "echo guess"}\n'),
                       ("confirmed the string true", '{"gate": "echo guess", "confirmed": "true"}\n'), ("confirmed 1", '{"gate": "echo guess", "confirmed": 1}\n')):
        def unconfirmed(root, tmp, label=label):
            constitution(root)
            text = read(root, CONSTITUTION)
            expect("echo guess" not in text and "The test command is" not in text and "`confirmed` is not true" in text and "The user confirms the gate" in text,
                   "%s: the constitution names a guess or does not say who confirms: %s" % (label, text[-300:]))
        with_project(unconfirmed, config=cfg)


def case_constitution_reads_no_later_release_artefact():
    with open(SELFTEST_FILE, encoding="utf-8") as fh:
        head = fh.read().partition("\n" + MARKER_LINE + "\n")[0]
    for name in ("tier" + "-depth", "les" + "sons"):
        expect(name not in head, "the seeder's code mentions %r: it must read no later-release artefact" % name)

    def go(root, tmp):
        for n in os.listdir(os.path.join(root, "docs")):
            expect("tier" not in n and "lesson" not in n, "the fixture project holds %s" % n)
        code, out, _e = constitution(root)
        expect(code == 0, "a project with no tier table and no lessons file gave %d %s" % (code, out))
    with_project(go)


def case_json_shape():
    def go(root, tmp):
        for argv, keys in ((["preflight"], {"exit", "refused", "warnings", "notes", "install"}), (["constitution"], {"exit", "result", "version", "refused"}), (["pointer", "demo"], {"exit", "feature", "result", "refused"})):
            code, out, err = seed(root, *(argv + ["--json"]))
            obj = json.loads(out.strip().splitlines()[-1])
            expect(code == 0 and set(obj) == keys and len(out.strip().splitlines()) == 1, "%s --json gave %d %r" % (argv[0], code, out))
            expect(err.strip().startswith("speckit-seed: "), "the summary line is not on stderr under --json: %r" % err)
    with_project(go)


def case_usage_errors_are_exit_2():
    for argv in ([], ["bogus"], ["pointer"], ["preflight", "--no-such-flag"]):
        code, out, _e = run_main(argv)
        expect(code == 2 and "usage" in out, "%r gave %d %s" % (argv, code, out))


def case_a_corrupted_sdrlib_is_exit_2():
    with Tmp() as tmp:
        shutil.copy(SELFTEST_FILE, os.path.join(tmp, "speckit-seed.py"))
        put(tmp, "sdrlib.py", "def broken(:\n")
        proc = subprocess.run([sys.executable, "-I", os.path.join(tmp, "speckit-seed.py"), "preflight", "--root", tmp], capture_output=True, text=True, encoding="utf-8")
        expect(proc.returncode == 2 and "cannot import sdrlib" in proc.stderr and "Traceback" not in proc.stderr, "a corrupted kernel gave %d %r" % (proc.returncode, proc.stderr))


def case_a_plant_whose_killer_is_no_case_fails_the_selftest():
    """Item 51: a planted defect whose killer names no case (a typo, a renamed case) vanished from the plant loop with no line and exit 0.
    The table is now checked against the FULL case table in every mode, and each problem is a FAIL line."""
    names = {"c"}
    got = plant_table_problems([("X-1", "w", "a", "b", ("no_such_case",))], names)
    expect(got == ["planted X-1: killer no_such_case is no case"], "a killer that is no case gave %r" % got)
    got = plant_table_problems([("X-2", "w", "a", "b", ())], names)
    expect(got == ["planted X-2: names no killer"], "an empty killer tuple gave %r" % got)
    got = plant_table_problems([("X-3", "w", "a", "b", ("c",)), ("X-3", "w", "a2", "b2", ("c",))], names)
    expect(got == ["planted X-3: the id is used by more than one plant"], "an id used twice gave %r" % got)
    got = plant_table_problems([("X-4", "w", "a", "b", ("c",)), ("X-5", "w", "a2", "b2", ("c",))], names)
    expect(got == [], "a clean table gave %r" % got)
    real = plant_table_problems(PLANTS, {n for n, _f in selftest_cases()})
    expect(real == [], "the real plant table has problems: %r" % real)

    got = plant_table_problems([("X-6", "w", "a", "b", ("c",)), ("X-6", "w", "a2", "b2", ("no_such_case",))], names)
    expect(got == ["planted X-6: the id is used by more than one plant", "planted X-6: killer no_such_case is no case"], "two problems of one plant are not in order: %r" % got)

    code, text = wired([("X-1", "w", "a", "b", ("no_such_case",))])
    expect(code == 1 and "  FAIL plant-table -- planted X-1: killer no_such_case is no case" in text, "selftest() did not fail on a dead killer: %d %r" % (code, text[-300:]))
    expect("selftest FAILED: 1 case(s) failed (plant-table)" in text, "the summary does not name plant-table: %r" % text[-300:])
    code, text = wired([("X-1", "w", "a", "b", ("stub_case",))])
    expect(code == 0 and "FAIL" not in text, "selftest() failed on a clean table: %d %r" % (code, text[-300:]))
    # --only chooses stub_a; a plant whose killer is the unchosen stub_b is legitimate (the FULL case table is read), one naming no case is not
    two = (("stub_a", lambda: None), ("stub_b", lambda: None))
    code, text = wired([("X-1", "w", "a", "b", ("stub_b",))], two, "stub_a")
    expect(code == 0 and "FAIL" not in text and "  ok   stub_a" in text and "stub_b" not in text, "a killer that exists but was not chosen failed the table: %d %r" % (code, text[-300:]))
    code, text = wired([("X-1", "w", "a", "b", ("stub_c",))], two, "stub_a")
    expect(code == 1 and "  FAIL plant-table -- planted X-1: killer stub_c is no case" in text, "under --only a killer that is no case passed: %d %r" % (code, text[-300:]))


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


OWED_ROADMAP = "# Roadmap\n\n## Status\n\n**Next feature**: `demo`\n\n## Features\n\n### demo\n\n- **objective** - build it.\n"


def owed(root):
    """(exit code, every line `owed --root root` printed on stdout, its stderr). On exit 0 stdout holds the owed paths and nothing else."""
    code, out, err = seed(root, "owed")
    return code, [ln for ln in out.splitlines() if ln], err


def case_owed_lists_the_install_and_the_new_roadmap_files():
    """Step 6 item 2c's owed paths: the install's tops a listed path starts with, and each roadmap file at the top of docs/ by its own
    path; never the pointer file, docs/roadmap-history.md or another file of docs/; and `owed` writes nothing."""
    with Tmp() as tmp:
        root = os.path.join(tmp, "proj")
        os.makedirs(root)
        git(root, "init", "-q", "-b", "main")
        git(root, "commit", "-q", "--allow-empty", "-m", "empty")
        for rel in (CONSTITUTION, SPECIFY_SKILL, ".gitignore", FEATURE_JSON, "docs/ROADMAP.md", "docs/roadmap.txt", "docs/ROADMAP-pay.md",
                    "docs/roadmap-pay.txt", "docs/roadmap-history.md", "docs/PRD.md", "docs/process/pipeline.json"):
            put(root, rel, "x\n")
        before = sdrlib.git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all").out
        code, got, err = owed(root)
        expect(code == 0 and got == [SPECIFY_DIR, SKILLS_DIR, ".gitignore", "docs/ROADMAP-pay.md", "docs/ROADMAP.md", "docs/roadmap-pay.txt", "docs/roadmap.txt"],
               "owed gave %r %r %r" % (code, got, err[-200:]))
        expect(sdrlib.git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all").out == before, "owed changed the tree")
        commit(root, SPECIFY_DIR, ".claude", ".gitignore", "docs")
        put(root, FEATURE_JSON, '{"feature_directory": "specs/demo"}\n')
        code, got, err = owed(root)
        expect(code == 0 and got == [] and "owed: nothing" in err, "a committed tree with only the pointer file changed owed %r %r" % (got, err[-200:]))


def case_owed_skips_a_roadmap_changed_only_in_its_status_block():
    """A committed roadmap whose only change is inside `## Status` (Step 5 and the loop's record step rewrite it every run, and never commit
    it) is owed nothing; a change outside the block, or a deleted roadmap file, is owed."""
    with Tmp() as tmp:
        root = project(tmp, roadmap=OWED_ROADMAP)
        put(root, "docs/roadmap.txt", "demo\n")
        commit(root, "docs")
        put(root, "docs/ROADMAP.md", OWED_ROADMAP.replace("**Next feature**: `demo`\n", "**Next feature**: `demo`\n\n**Last run**: 2031-02-03 - demo - done\n"))
        code, got, err = owed(root)
        expect(code == 0 and got == [], "a change inside ## Status owed %r %r" % (got, err[-200:]))
        put(root, "docs/ROADMAP.md", OWED_ROADMAP.replace("build it.", "build it well."))
        code, got, _err = owed(root)
        expect(got == ["docs/ROADMAP.md"], "a change outside ## Status owed %r" % got)
        os.remove(os.path.join(root, "docs", "roadmap.txt"))
        code, got, _err = owed(root)
        expect(got == ["docs/ROADMAP.md", "docs/roadmap.txt"], "a deleted roadmap file was not owed: %r" % got)


def case_owed_never_lists_a_nested_docs_path():
    """git's `*` matches a `/`, so `docs/ROADMAP-*.md` also lists docs/ROADMAP-x/notes.md: only a file at the top of docs/ is a roadmap file."""
    with Tmp() as tmp:
        root = project(tmp)
        put(root, "docs/ROADMAP-x/notes.md", "x\n")
        put(root, "docs/roadmap-old/order.txt", "x\n")
        code, got, err = owed(root)
        expect(code == 0 and got == [], "a nested docs path was owed: %r %r" % (got, err[-200:]))


def case_owed_outside_a_repository_is_exit_2():
    """`owed` asks git; outside a repository it could not decide (exit 2), never an empty list read as nothing owed."""
    with Tmp() as tmp:
        code, got, said = owed(tmp)
        expect(code == sdrlib.EXIT_CANNOT and not [ln for ln in got if not ln.startswith(NAME + ":")] and "not a git repository" in said,
               "outside a repository: %r %r %r" % (code, got, said[-200:]))


def case_owed_prints_only_the_paths_on_stdout():
    """The seed's text reads every line `owed` prints as an owed path: as a process, stdout holds the paths and nothing else (nothing at all
    when nothing is owed), and the summary line is on stderr."""
    with Tmp() as tmp:
        root = project(tmp)
        res = sdrlib.run(SELFTEST_FILE, ["owed", "--root", root], timeout=120)
        expect(res.rc == 0 and res.out == "" and "owed: nothing" in res.err, "a clean tree gave %r %r %r" % (res.rc, res.out, res.err[-200:]))
        code, got, err = owed(root)   # in process too, so a planted copy of this file is judged
        expect(code == 0 and got == [] and "owed: nothing" in err, "in process, a clean tree printed %r on stdout" % got)
        put(root, "docs/ROADMAP-pay.md", "x\n")
        res = sdrlib.run(SELFTEST_FILE, ["owed", "--root", root], timeout=120)
        expect(res.rc == 0 and res.out.splitlines() == ["docs/ROADMAP-pay.md"] and "owed: 1 path(s)" in res.err, "one owed file gave %r %r %r" % (res.rc, res.out, res.err[-200:]))


def case_owed_refuses_a_build_order_it_cannot_read():
    """A build order that is a directory or not UTF-8 is exit 2 with a line naming it, never a partial list: the block's end is read from it."""
    for what, make in (("a directory", lambda r: os.makedirs(os.path.join(r, "docs", "roadmap-pay.txt"))),
                       ("not UTF-8", lambda r: put(r, "docs/roadmap-pay.txt", b"\xff\xfe\x00demo\n"))):
        with Tmp() as tmp:
            root = project(tmp, roadmap=OWED_ROADMAP)
            put(root, "docs/ROADMAP.md", OWED_ROADMAP.replace("build it.", "build it well."))
            make(root)
            code, got, err = owed(root)
            expect(code == sdrlib.EXIT_CANNOT and not [ln for ln in got if not ln.startswith(NAME + ":")] and "docs/roadmap-pay.txt" in err,
                   "a build order that is %s gave %r %r %r" % (what, code, got, err[-200:]))


def case_owed_never_waits_on_a_build_order_that_is_a_fifo():
    """A FIFO named like a build order is refused (exit 2) without being opened for a wait."""
    if sdrlib.posix_only("fifo", "owed_never_waits_on_a_build_order_that_is_a_fifo"):  # memo 1.2: mkfifo
        return
    with Tmp() as tmp:
        root = project(tmp, roadmap=OWED_ROADMAP)
        put(root, "docs/ROADMAP.md", OWED_ROADMAP.replace("build it.", "build it well."))
        os.mkfifo(os.path.join(root, "docs", "roadmap.txt"))
        res = sdrlib.run(SELFTEST_FILE, ["owed", "--root", root], timeout=60)
        expect(res.rc == 2 and "docs/roadmap.txt" in res.out + res.err and "docs/ROADMAP.md" not in res.out.splitlines(), "a FIFO build order gave %r %r %r" % (res.rc, res.out, res.err[-200:]))


def case_owed_reads_a_staged_rename_as_a_deletion_and_a_new_file():
    """A roadmap file renamed with `git mv` owes both paths (the old one deleted, the new one added): renames are never paired, so no path
    is read out of git's second field."""
    with Tmp() as tmp:
        root = project(tmp, roadmap=OWED_ROADMAP)
        git(root, "mv", "docs/ROADMAP.md", "docs/ROADMAP-core.md")
        code, got, err = owed(root)
        expect(code == 0 and got == ["docs/ROADMAP-core.md", "docs/ROADMAP.md"], "a staged rename gave %r %r %r" % (code, got, err[-200:]))


def case_owed_ignores_the_callers_pathspec_variables():
    """A caller's GIT_LITERAL_PATHSPECS (or NOGLOB) made `docs/ROADMAP-*.md` a file name that matches nothing, and the section roadmaps were
    silently not owed: sdrlib's git never passes those variables on."""
    with Tmp() as tmp:
        root = project(tmp)
        put(root, "docs/ROADMAP-pay.md", "x\n")
        for var in ("GIT_LITERAL_PATHSPECS", "GIT_NOGLOB_PATHSPECS"):
            old = os.environ.get(var)
            os.environ[var] = "1"
            try:
                code, got, err = owed(root)
            finally:
                if old is None:
                    os.environ.pop(var, None)
                else:
                    os.environ[var] = old
            expect(code == 0 and got == ["docs/ROADMAP-pay.md"], "%s=1 gave %r %r %r" % (var, code, got, err[-200:]))


def case_owed_refuses_a_roadmap_name_with_a_control_character():
    """A roadmap file whose name holds a newline or a tab is exit 2 before anything is printed, naming it with the character escaped: one
    printed line per path could not name it."""
    if sdrlib.posix_only("Win32 file name: tab", "owed_refuses_a_roadmap_name_with_a_control_character"):
        return
    for name in ("ROADMAP-a\nb.md", "roadmap-a\tb.txt"):
        with Tmp() as tmp:
            root = project(tmp)
            put(root, "docs/" + name, "x\n")
            code, got, err = owed(root)
            want = "docs/" + name.replace("\n", "\\n").replace("\t", "\\t")
            expect(code == sdrlib.EXIT_CANNOT and not [ln for ln in got if not ln.startswith(NAME + ":")] and want in err and "control character" in err,
                   "%r gave %r %r %r" % (name, code, got, err[-300:]))


def case_owed_refuses_a_roadmap_name_that_is_not_utf8():
    """A roadmap file whose name is not UTF-8 is exit 2 before anything is printed, naming it with the bytes escaped."""
    if sdrlib.posix_only("Win32 file name: bytes that are not UTF-16", "owed_refuses_a_roadmap_name_that_is_not_utf8"):
        return
    with Tmp() as tmp:
        root = project(tmp)
        with open(os.path.join(os.fsencode(root), b"docs", b"ROADMAP-\xff.md"), "wb") as fh:
            fh.write(b"x\n")
        code, got, err = owed(root)
        expect(code == sdrlib.EXIT_CANNOT and not [ln for ln in got if not ln.startswith(NAME + ":")] and "docs/ROADMAP-\\xff.md" in err and "not UTF-8" in err,
               "a non-UTF-8 name gave %r %r %r" % (code, got, err[-300:]))


def case_owed_never_rewrites_the_index():
    """`owed` reads; it never refreshes git's index (`--no-optional-locks`), even when a tracked file's stat information is stale."""
    with Tmp() as tmp:
        root = project(tmp)
        index = os.path.join(root, ".git", "index")
        later = time.time() + 120
        os.utime(os.path.join(root, "docs", "ROADMAP.md"), (later, later))
        with open(index, "rb") as fh:
            before = fh.read()
        code, _got, err = owed(root)
        with open(index, "rb") as fh:
            after = fh.read()
        expect(code == 0 and after == before, "owed changed .git/index (%r %r)" % (code, err[-200:]))
        sdrlib.git(root, "status", "--porcelain")
        with open(index, "rb") as fh:
            expect(fh.read() != before, "the fixture is not live: a plain git status did not refresh the stale index either")


# ---------------------------------------------------------------------------
# The planted defects: (id, what is broken, text above the marker, its replacement, the cases that must FAIL). Each text occurs
# exactly once above the marker. G-PD-n are lanes/G.md's; S-PD-n are this pass's own.
# ---------------------------------------------------------------------------

PLANTS = [
    ("OW-1", "owed counts a roadmap file changed only inside ## Status", "    return \"\\n\".join(lines if start is None else lines[:start] + lines[end:])",
     "    return \"\\n\".join(lines)", ("owed_skips_a_roadmap_changed_only_in_its_status_block",)),
    ("OW-2", "owed lists a nested docs path that git's * matched", "        if not OWED_ROADMAP_RE.fullmatch(rel):\n            continue\n",
     "        if not re.match(r\"docs/(?:ROADMAP|roadmap)\", rel):\n            continue\n", ("owed_never_lists_a_nested_docs_path",)),
    ("OW-3", "owed lists the pointer file's top for a pointer-only change", "        if rel == FEATURE_JSON:\n            continue\n", "",
     ("owed_lists_the_install_and_the_new_roadmap_files",)),
    ("OW-4", "owed lets git pair a rename and reads its second field as an entry", '"--untracked-files=normal", "--no-renames", "--", *(OWED_TOPS', '"--untracked-files=normal", "--", *(OWED_TOPS',
     ("owed_reads_a_staged_rename_as_a_deletion_and_a_new_file",)),
    ("OW-5", "owed prints its summary line on stdout, among the paths", '    say("%s: %s" % (NAME, "owed: %d path(s)" % len(owed) if owed else "owed: nothing"), sys.stderr)',
     '    say("%s: %s" % (NAME, "owed: %d path(s)" % len(owed) if owed else "owed: nothing"))', ("owed_prints_only_the_paths_on_stdout",)),
    ("OW-6", "owed skips a build order it cannot read and lists on a guess", '            raise seed_cannot("cannot list what is owed: the build order %s %s" % (clean(rel), why))', "            continue",
     ("owed_refuses_a_build_order_it_cannot_read",)),
    ("OW-8", "owed prints a roadmap name that holds a newline", "        if OWED_NAME_CTRL_RE.search(rel):\n", "        if False:\n",
     ("owed_refuses_a_roadmap_name_with_a_control_character",)),
    ("OW-9", "owed prints a roadmap name that is not UTF-8", '        if any("\\udc80" <= ch <= "\\udcff" for ch in rel):\n', "        if False:\n",
     ("owed_refuses_a_roadmap_name_that_is_not_utf8",)),
    ("OW-7", "owed lets git status refresh the index", 'sdrlib.git(root, "--no-optional-locks", "status",', 'sdrlib.git(root, "status",', ("owed_never_rewrites_the_index",)),
    ("W43-S1", "a feature name Windows cannot create is pointed at", "    problem = sdrlib.win_name_problem(feature)\n    if problem:\n        raise seed_cannot(",
     "    problem = None\n    if problem:\n        raise seed_cannot(", (WINDOWS_FEATURE_NAME,)),
    ("G-PD-31", "preflight accepts an untracked .specify/", '    if problems:\n        refusals.append(("specify-untracked",', '    if False:\n        refusals.append(("specify-untracked",', ("preflight_specify_untracked",)),
    ("G-PD-32a", "preflight accepts a git extension named in extensions.yml", '    if "git" in body.lower():\n', "    if False:\n", ("preflight_git_extension",)),
    ("G-PD-32b", "preflight accepts the extensions/git directory", '    if kind_of(os.path.join(root, EXTENSIONS_GIT)) != "absent":\n', "    if False:\n", ("preflight_git_extension",)),
    ("G-PD-32c", "preflight accepts a mandatory hook", "    if MANDATORY_RE.search(body):\n", "    if False:\n", ("preflight_mandatory_hook",)),
    ("G-PD-33a", "preflight accepts a pointer file git does not ignore", '        elif not rule_ignored(root, FEATURE_JSON):', "        elif False:", ("preflight_feature_json",)),
    ("G-F8-a", "a tracked pointer file is accepted", '        if tracked(root, FEATURE_JSON):\n            refusals', '        if False:\n            refusals', ("preflight_feature_json",)),
    ("G-F8-b", "the tracked detail promises --fix-gitignore clears it", "yourself and commit; `--fix-gitignore` only adds the ignore line", "yourself and commit; `--fix-gitignore` adds the line", ("preflight_feature_json",)),
    ("G-F8-c", "the tracked detail drops the git rm command", "run `git rm --cached %s` yourself and commit", "run the fix yourself and commit", ("preflight_feature_json",)),
    ("G-F8-d", "fix-gitignore appends again for a tracked file (ignore rule not seen)", "    if rule_ignored(root, FEATURE_JSON):\n        return None\n    path", "    if ignored(root, FEATURE_JSON):\n        return None\n    path", ("preflight_feature_json",)),
    ("G-F8-f", "one refusal turns into two when the fix already refused", '    if specify == "dir" and not any(k == "feature-json-tracked" for k, _d in refusals):', '    if specify == "dir":', ("fix_gitignore_refuses_a_link",)),
    ("G-F8-e", "the untracked detail is replaced by the tracked one", "git does not ignore %s: the pointer is per worktree", "%s is tracked by git: the pointer is per worktree", ("preflight_feature_json",)),
    ("G-PD-175", "a rewritten .gitignore is widened to 0644", "    restore_mode(path, mode)\n    return None", "    return None", ("a_rewritten_file_keeps_its_permission_bits",)),
    ("G-PD-176", "a rewritten constitution is widened to 0644", '            restore_mode(plan["path"], mode)\n        return finish_constitution(args, None, plan, "written")', '        return finish_constitution(args, None, plan, "written")', ("a_rewritten_file_keeps_its_permission_bits",)),
    ("G-PD-177", "an unconfirmed gate is written as the test command", 'isinstance(gate, str) and gate.strip() and cfg.get("confirmed") is True:', 'isinstance(gate, str) and gate.strip():', ("constitution_test_command_line",)),
    ("G-PD-178", "a gate that is truthy but not true is confirmed", 'cfg.get("confirmed") is True:', 'cfg.get("confirmed"):', ("constitution_test_command_line",)),
    ("G-PD-33b", "--fix-gitignore writes the line twice", 'sdrlib.write_atomic(path, old + sep + GITIGNORE_LINE.encode("ascii") + b"\\n")',
     'sdrlib.write_atomic(path, old + sep + GITIGNORE_LINE.encode("ascii") + b"\\n" + GITIGNORE_LINE.encode("ascii") + b"\\n")', ("fix_gitignore_writes_one_line",)),
    ("G-PD-34", "preflight runs the install", '        notes.append("install: %s" % INSTALL_COMMAND)\n', '        notes.append("install: %s" % INSTALL_COMMAND)\n        os.system("specify init --here")\n', ("preflight_never_runs_the_install",)),
    ("G-PD-35a", "a loose file in specs/ is accepted", '        if kind_of(path) != "dir":\n            out.append(', '        if False:\n            out.append(', ("preflight_specs_collision",)),
    ("G-PD-35b", "a test-like file in a directory with no spec.md is accepted", "        if hits:\n", "        if False:\n", ("preflight_specs_collision",)),
    ("G-PD-36", "pointer clobbers an in-flight feature", "            if state not in IN_FLIGHT_FREE:\n", "            if False:\n", ("pointer_busy_refusal",)),
    ("G-PD-37a", "pointer writes more than one key", 'return sdrlib.canonical({POINTER_KEY: "specs/%s" % feature}) + "\\n"', 'return sdrlib.canonical({POINTER_KEY: "specs/%s" % feature, "extra": 1}) + "\\n"', ("pointer_exact_content_and_unchanged",)),
    ("G-PD-37b", "pointer rewrites an identical file", '        if st["kind"] == "ok" and st["text"] == want:\n', "        if False:\n", ("pointer_exact_content_and_unchanged",)),
    ("G-PD-38", "the region is not idempotent", '            if plan["new"] == plan["old"]:\n                return finish_constitution(args, None, plan, "unchanged")\n            for directory in (os.path.dirname(plan["path"]), os.path.join(root, SPECIFY_DIR)):\n                remove_stale_temps(directory)\n            mode = existing_mode(plan["path"])\n            sdrlib.write_atomic',
     '            if False:\n                return finish_constitution(args, None, plan, "unchanged")\n            mode = existing_mode(plan["path"])\n            sdrlib.write_atomic', ("constitution_idempotent",)),
    ("G-PD-39a", "text outside the markers is overwritten when a region exists", "        new = old[:region[0]] + text + old[region[1]:]\n", "        new = text + eol\n", ("constitution_outside_text_survives",)),
    ("G-PD-39b", "text outside the markers is overwritten when there is no region", "        new = old + lead + eol + text + eol\n", "        new = text + eol\n", ("constitution_outside_text_survives",)),
    ("G-PD-40", "a row that is not decided becomes a settled principle", "for s, th, d in rows if s == state]", 'for s, th, d in rows if s in (state, "not decided")]', ("constitution_not_decided_never_settled",)),
    ("G-PD-41", "a bracketed token from the ledger survives", r'''    s = PLACEHOLDER_RE.sub(lambda m: "\\[" + m.group(0)[1:-1] + "\\]", s)''', "    s = s", ("constitution_has_no_placeholder", "constitution_bullets_are_one_line_and_cannot_break_the_region")),
    ("G-PD-42a", "--check writes the file", "        if args.check:\n            plan = plan_constitution(root)\n", '        if args.check:\n            plan = plan_constitution(root)\n            sdrlib.write_atomic(plan["path"], plan["new"])\n', ("constitution_check_is_read_only_and_sees_staleness",)),
    ("G-PD-42b", "--check does not see a changed ledger", '            if plan["new"] != plan["old"]:\n', "            if False:\n", ("constitution_check_is_read_only_and_sees_staleness",)),
    ("G-PD-43a", "the version moves on every run", "    n = 1 if prev is None else (prev[0] if prev[1] == h else prev[0] + 1)\n", "    n = 1 if prev is None else prev[0] + 1\n", ("constitution_version_rule", "constitution_idempotent")),
    ("G-PD-43b", "the version never moves", "    n = 1 if prev is None else (prev[0] if prev[1] == h else prev[0] + 1)\n", "    n = 1 if prev is None else prev[0]\n", ("constitution_version_rule",)),
    ("G-PD-44", "a missing ledger block is accepted", '    if block is None:\n        raise Refused("no-ledger"', '    if False:\n        raise Refused("no-ledger"', ("constitution_missing_ledger_is_exit_1",)),
    ("G-PD-45a", "a pack with a missing or duplicated marker is accepted", "    if text.count(PACK_BEGIN) != 1 or text.count(PACK_END) != 1:\n", "    if False:\n", ("constitution_refuses_a_broken_pack",)),
    ("G-PD-45b", "a pack without five headings is accepted", "    if len(heads) != PACK_HEADINGS:\n", "    if False:\n", ("constitution_refuses_a_broken_pack",)),
    ("G-PD-46a", "two pointers interleave (no lock)", "    with seed_lock(root):\n        st = pointer_state(root)\n", "    if True:\n        st = pointer_state(root)\n", ("seed_takes_the_lock",)),
    ("G-PD-46b", "two constitution writes interleave (no lock)", "        with seed_lock(root):\n            plan = plan_constitution(root)\n", "        if True:\n            plan = plan_constitution(root)\n", ("seed_takes_the_lock",)),
    ("G-PD-65", "a missing pack is accepted and the principles part is empty", '        raise Refused("pack", "%s %s (it ships with the skill; there is no empty pack)" % (PACK_SHOWN, why))\n', '        return ""\n', ("constitution_refuses_without_pack",)),
    ("G-PD-66", "a pack edit does not reach the region", '+ pack.split("\\n") +', "+ [] +", ("constitution_pack_edit_makes_check_stale", "constitution_region_holds_the_pack_verbatim")),
    ("S-PD-1", "a pointer that is a symlink is accepted", '    if kind == "symlink":\n        out.update(kind="shared"', '    if False:\n        out.update(kind="shared"', ("preflight_pointer_shared_and_foreign",)),
    ("S-PD-2", "a pointer outside specs/ is accepted", "    if not m:\n        out.update(kind=\"elsewhere\"", "    if False:\n        out.update(kind=\"elsewhere\"", ("preflight_pointer_shared_and_foreign",)),
    ("S-PD-3", "a feature that is not in the roadmap gets a pointer", "    if feature not in slugs:\n", "    if False:\n", ("pointer_refuses_a_feature_that_is_not_in_the_roadmap",)),
    ("S-PD-4", "preflight lists only the first refusal", "    refusals.sort(key=lambda r: PREFLIGHT_KEYS.index(r[0]))\n", "    refusals.sort(key=lambda r: PREFLIGHT_KEYS.index(r[0]))\n    refusals = refusals[:1]\n", ("preflight_every_failure_is_listed_not_only_the_first",)),
    ("S-PD-5", "a feature branch configured as main is accepted", "        if current is not None and current == main and FEATURE_BRANCH_RE.fullmatch(current):\n", "        if False:\n", ("preflight_main_branch",)),
    ("S-PD-6", "untracked skills are accepted", '    if problems:\n        out.append(("skills-untracked"', '    if False:\n        out.append(("skills-untracked"', ("preflight_specify_untracked", "preflight_skills_untracked_and_missing")),
    ("S-PD-7", "a constitution that is a link is followed", '    if kind != "file":\n        raise Refused("constitution-unsafe"', '    if False:\n        raise Refused("constitution-unsafe"', ("constitution_refuses_unsafe_files",)),
    ("S-PD-8", "an unreadable constitution is accepted", '    if why is not None:\n        raise Refused("constitution-unreadable"', '    if False:\n        raise Refused("constitution-unreadable"', ("constitution_refuses_unsafe_files",)),
    ("S-PD-9", "a pristine template is appended to, not replaced", "    pristine = region is None and is_pristine(root, old)\n", "    pristine = old is None or not old.strip()\n", ("constitution_has_no_placeholder",)),
    ("S-PD-11", "two regions are accepted", "    if (b, e) != (1, 1):\n", "    if False:\n", ("constitution_refuses_malformed_regions",)),
    ("S-PD-12", "a .gitignore that is a link is followed", '    if kind not in ("absent", "file"):\n', "    if False:\n", ("fix_gitignore_refuses_a_link",)),
    ("S-PD-13", "a binary extensions.yml is accepted", '    if why is not None:\n        out.append(("extensions-unreadable"', '    if False:\n        out.append(("extensions-unreadable"', ("preflight_extensions_unreadable",)),
    ("S-PD-14", "the region markers inside a ledger cell are not defanged", '.replace(REGION_TAG, "spec-driven-roadmap constitution")', "", ("constitution_bullets_are_one_line_and_cannot_break_the_region",)),
    ("S-PD-15", "a pin mismatch is not reported", '    if found.removeprefix("v") != SPECKIT_PIN.removeprefix("v"):\n', "    if False:\n", ("preflight_pin_mismatch_is_a_warning_never_a_refusal",)),
    ("S-PD-16", "a subdirectory of a repository is taken for a project root", " or os.path.realpath(r.text) != os.path.realpath(root):", ":", ("not_a_git_repository_is_exit_2",)),
    ("F4-PD-3", "an ignored and untracked file under .specify/ is accepted", "        if p in have or p == FEATURE_JSON or p in skip:\n            continue\n", "        if True:\n            continue\n", ("preflight_ignored_and_untracked_install_files",)),
    ("F6-PD-1", "an absent constitution is called untracked, as before", '    if kind_of(os.path.join(root, CONSTITUTION)) == "absent":\n', "    if False:\n", ("preflight_an_absent_constitution_is_its_own_key_and_the_order_ends_green",)),
    ("F6-PD-2", "a constitution written into an absent .specify/memory crashes", '            os.makedirs(os.path.dirname(plan["path"]), exist_ok=True)', '            os.makedirs(os.path.dirname(plan["path"] + "x"), exist_ok=True) if False else None', ("preflight_an_absent_constitution_is_its_own_key_and_the_order_ends_green",)),
    ("F4-PD-4", "an ignored and untracked constitution is accepted", "    elif not tracked(root, CONSTITUTION):\n", "    elif False:\n", ("preflight_untracked_constitution_and_skill_even_when_ignored",)),
    ("F4-PD-5", "an ignored and untracked speckit-specify skill is accepted", "    if not tracked(root, SPECIFY_SKILL):\n", "    if False:\n", ("preflight_untracked_constitution_and_skill_even_when_ignored",)),
    ("F4-PD-6", "only the speckit-specify skill is walked, a sibling skill may stay untracked", "    tops = [SKILLS_DIR + \"/\" + n for n in names if n.startswith(\"speckit-\")]\n", "    tops = [SPECIFY_SKILL]\n", ("preflight_ignored_and_untracked_install_files",)),
    ("F4-PD-7", "what Spec Kit's own .specify/.gitignore keeps local is refused (a false refusal on every real install)", "            if parts[j].decode(\"utf-8\", \"surrogateescape\") == SPECIFY_GITIGNORE and ", "            if False and ", ("preflight_ignored_and_untracked_install_files",)),
    ("F4-PD-8", "a leftover temporary of the seeder blocks every later preflight", "        if TEMP_RE.fullmatch(p.rsplit(\"/\", 1)[-1]) and kind_of(os.path.join(root, *p.split(\"/\"))) == \"file\":\n", "        if False:\n", ("preflight_ignored_and_untracked_install_files",)),
    ("F4-PD-9", "any content of extensions.yml is accepted", "    if not yml_is_empty(text):\n", "    if False:\n", ("preflight_extensions_yml_is_judged_conservatively", "preflight_mandatory_hook")),
    ("F4-PD-10", "the whitelist of extensions.yml lets any line through", '        if not EMPTY_KEY_RE.fullmatch(t) or "git" in re.sub(r"(^|\\s)#.*$", "", t).lower():\n            return False\n', "        if False:\n            return False\n", ("preflight_extensions_yml_is_judged_conservatively",)),
    ("F4-PD-11", "a git word glued to another word in extensions.yml is not seen", '        if not EMPTY_KEY_RE.fullmatch(t) or "git" in re.sub(r"(^|\\s)#.*$", "", t).lower():\n', "        if not EMPTY_KEY_RE.fullmatch(t):\n", ("preflight_extensions_yml_is_judged_conservatively",)),
    ("F4-PD-12", "a speckit-git-* skill with no extension directory is accepted", "    if gits:\n", "    if False:\n", ("preflight_extensions_yml_is_judged_conservatively",)),
    ("F4-PD-13", "a heading inside an HTML comment of the roadmap is a feature", "        for _n, ln in gate.visible(text):", "        for ln in sdrlib.strip_fences(text):", ("pointer_ignores_headings_in_comments_and_fences",)),
    ("F4-PD-14", "any number of v's before the pin is accepted", '    if found.removeprefix("v") != SPECKIT_PIN.removeprefix("v"):', '    if found.lstrip("v") != SPECKIT_PIN.lstrip("v"):', ("preflight_pin_takes_one_v_only",)),
    ("F4-PD-15", "a region marker inside a user's fence still defines the region", "    if (outside.count(REGION_TAG + \" begin\"), outside.count(REGION_TAG + \" end\")) != (b, e):\n", "    if False:\n", ("constitution_refuses_markers_inside_a_fence",)),
    ("F4-PD-16", "the region is appended inside the user's unterminated fence", '        if sdrlib.load_sibling("speckit-gate.py", "speckit_gate").open_fence(old):\n', "        if False:\n", ("constitution_refuses_markers_inside_a_fence",)),
    ("F4-PD-17", "a stale temporary is never removed", '            for directory in (os.path.dirname(plan["path"]), os.path.join(root, SPECIFY_DIR)):\n                remove_stale_temps(directory)\n', "            pass\n", ("constitution_removes_its_own_stale_temporaries_only",)),
    ("F4-PD-18", "every .tmp file is removed, links and other names too", '        if TEMP_RE.fullmatch(name) and kind_of(path) == "file":\n            os.unlink(path)\n', '        if name.startswith(".tmp-"):\n            shutil.rmtree(path, ignore_errors=True) if os.path.isdir(path) else os.unlink(path)\n', ("constitution_removes_its_own_stale_temporaries_only",)),
    ('F4-PD-19', '--fix-gitignore takes no lock', '    if args.fix_gitignore:\n        with seed_lock(root):\n            res = preflight(root, True)\n', '    if args.fix_gitignore:\n        if True:\n            res = preflight(root, True)\n', ('fix_gitignore_takes_the_lock',)),
    ('F4-PD-20', 'the constitution is written in place, not atomically', '            sdrlib.write_atomic(plan["path"], plan["new"])\n            restore_mode(plan["path"], mode)\n        return', '            open(plan["path"], "w", encoding="utf-8", newline="").write(plan["new"])\n        return', ('writes_are_atomic_old_or_new_never_half',)),
    ('F4-PD-21', 'the pointer is written in place, not atomically', '        sdrlib.write_atomic(os.path.join(root, FEATURE_JSON), want)\n', '        open(os.path.join(root, FEATURE_JSON), "w", encoding="utf-8").write(want)\n', ('writes_are_atomic_old_or_new_never_half',)),
    ('F4-PD-22', 'the .gitignore is written in place, not atomically', '    sdrlib.write_atomic(path, old + sep + GITIGNORE_LINE.encode("ascii") + b"\\n")\n    restore_mode(path, mode)\n    return None', '    open(path, "wb").write(old + sep + GITIGNORE_LINE.encode("ascii") + b"\\n")\n    restore_mode(path, mode)\n    return None', ('writes_are_atomic_old_or_new_never_half',)),
    ('F4-PD-23', 'the constitution is written through a bare os.open and os.write, no temporary', '            sdrlib.write_atomic(plan["path"], plan["new"])\n            restore_mode(plan["path"], mode)\n        return', '            os.write(os.open(plan["path"], os.O_WRONLY | os.O_TRUNC), plan["new"].encode("utf-8"))\n        return', ('writes_are_atomic_old_or_new_never_half',)),
    ('F4-PD-24', 'preflight runs a process through subprocess', '    refusals = []\n    if fix:\n        why = fix_gitignore(root)\n', '    refusals = []\n    import subprocess as _sp\n    _sp.run(["echo", "x"])\n    if fix:\n        why = fix_gitignore(root)\n', ('no_command_starts_a_process_or_reaches_a_network',)),
    ('F4-PD-25', 'preflight runs a shell command through os.system', '    refusals = []\n    if fix:\n        why = fix_gitignore(root)\n', '    refusals = []\n    os.system("true")\n    if fix:\n        why = fix_gitignore(root)\n', ('no_command_starts_a_process_or_reaches_a_network',)),
    ('F4-PD-26', 'preflight runs a command through os.popen', '    refusals = []\n    if fix:\n        why = fix_gitignore(root)\n', '    refusals = []\n    os.popen("true").read()\n    if fix:\n        why = fix_gitignore(root)\n', ('no_command_starts_a_process_or_reaches_a_network',)),
    ('F4-PD-27', 'preflight opens a socket', '    refusals = []\n    if fix:\n        why = fix_gitignore(root)\n', '    refusals = []\n    import socket as _s\n    _s.socket().connect(("127.0.0.1", 9))\n    if fix:\n        why = fix_gitignore(root)\n', ('no_command_starts_a_process_or_reaches_a_network',)),
    ('F4-PD-28', 'preflight fetches a URL with urllib', '    refusals = []\n    if fix:\n        why = fix_gitignore(root)\n', '    refusals = []\n    import urllib.request as _u\n    _u.urlopen("http://127.0.0.1:9/")\n    if fix:\n        why = fix_gitignore(root)\n', ('no_command_starts_a_process_or_reaches_a_network',)),
    ('F4-PD-29', 'preflight reaches a host with http.client', '    refusals = []\n    if fix:\n        why = fix_gitignore(root)\n', '    refusals = []\n    import http.client as _h\n    _h.HTTPConnection("127.0.0.1", 9).request("GET", "/")\n    if fix:\n        why = fix_gitignore(root)\n', ('no_command_starts_a_process_or_reaches_a_network',)),
    ('F4-PD-30', 'preflight replaces itself with another program through os.execv', '    refusals = []\n    if fix:\n        why = fix_gitignore(root)\n', '    refusals = []\n    os.execv("/bin/true", ["true"])\n    if fix:\n        why = fix_gitignore(root)\n', ('no_command_starts_a_process_or_reaches_a_network',)),
    ("F4-PD-33", "an untracked symlink to a directory is not seen", '            out += ["%s/%s" % (rel, n) for n in dirs if sdrlib.is_link(os.path.join(d, n))]\n', "            pass\n", ("preflight_ignored_and_untracked_install_files",)),
    ("F4-PD-34", "--check removes the stale temporary (it must be read-only)", "        if args.check:\n            plan = plan_constitution(root)\n            if plan[\"old\"] is None", "        if args.check:\n            remove_stale_temps(os.path.dirname(os.path.join(root, CONSTITUTION)))\n            plan = plan_constitution(root)\n            if plan[\"old\"] is None", ("constitution_removes_its_own_stale_temporaries_only",)),
    ('F5-PD-1', 'no usable copy: any file that holds a token is taken for the template (the old fallback)', '    return ref is not None and normalised(old) == ref\n', '    return (ref is None and PLACEHOLDER_RE.search(old) is not None) or (ref is not None and normalised(old) == ref)\n', ('constitution_without_a_usable_template_copy_never_replaces',)),
    ('F5-PD-2', 'a template copy that is a link is followed and trusted', '    if kind != "file":\n        return None, "is a %s, not a regular file" % kind\n', '    if False:\n        return None, "is a %s, not a regular file" % kind\n', ('constitution_without_a_usable_template_copy_never_replaces',)),
    ('F5-PD-3', 'a copy that is not the template (no heading, no token) is trusted', '    if not lines or lines[0] != TEMPLATE_HEADING or not PLACEHOLDER_RE.search(body):\n', '    if False:\n', ('constitution_without_a_usable_template_copy_never_replaces', 'preflight_warns_when_the_template_copy_is_unusable')),
    ('F5-PD-4', 'a whitespace-only constitution is kept and appended to instead of replaced', '    if old is None or not old.strip():\n        return True\n    ref, _why', '    if old is None:\n        return True\n    ref, _why', ('constitution_without_a_usable_template_copy_never_replaces',)),
    ('F5-PD-5', 'any file is the template when a copy exists', '    return ref is not None and normalised(old) == ref\n', '    return ref is not None\n', ('constitution_no_marker_prose_is_never_replaced',)),
    ('F5-PD-6', 'the .specify/.gitignore exemption covers any pattern of that file', ' and parts[j + 2].decode("utf-8", "surrogateescape") in SPECIFY_LOCAL_PATTERNS:', ':', ('preflight_specify_gitignore_exempts_only_its_four_patterns',)),
    ('F5-PD-7', 'a star counts among the four patterns', '"integrations/packages.json")\n', '"integrations/packages.json", "*", "templates/")\n', ('preflight_specify_gitignore_exempts_only_its_four_patterns',)),
    ('F5-PD-8', 'the refusal for .specify offers no choice and names no junk', 'refusals.append(("specify-untracked", "%s: a lane worktree is cut from commits, so untracked means absent there; for each file choose: track it (`git add -f <path>` and commit) or delete it (a `.DS_Store` or a `__pycache__` is junk)"', 'refusals.append(("specify-untracked", "%s: a lane worktree is cut from commits, so untracked means absent there"', ('preflight_untracked_junk_is_refused_with_its_name_and_the_choice',)),
    ('F5-PD-9', 'the refusal for the skills offers no choice', 'out.append(("skills-untracked", "%s: a lane worktree is cut from commits, so untracked means absent there; for each file choose: track it (`git add -f <path>` and commit) or delete it (a `.DS_Store` or a `__pycache__` is junk)"', 'out.append(("skills-untracked", "%s: a lane worktree is cut from commits, so untracked means absent there"', ('preflight_untracked_junk_is_refused_with_its_name_and_the_choice',)),
    ('F5-PD-10', "the pointer's stale temporary in .specify/ is not swept", '            for directory in (os.path.dirname(plan["path"]), os.path.join(root, SPECIFY_DIR)):\n', '            for directory in (os.path.dirname(plan["path"]),):\n', ('constitution_removes_its_own_stale_temporaries_only',)),
    ('F5-PD-11', 'an untracked link named like a temporary is counted as a stale temporary', '        if TEMP_RE.fullmatch(p.rsplit("/", 1)[-1]) and kind_of(os.path.join(root, *p.split("/"))) == "file":\n', '        if TEMP_RE.fullmatch(p.rsplit("/", 1)[-1]):\n', ('constitution_removes_its_own_stale_temporaries_only',)),
    ('F5-PD-12', 'no warning when the template copy is unusable', '    if why is not None:\n        warnings.append(("no-template-copy"', '    if False:\n        warnings.append(("no-template-copy"', ('preflight_warns_when_the_template_copy_is_unusable',)),
    ('F5-PD-13', 'extensions-present says nothing about what to do', 'inspect the file: the seeder supports a project with NO extensions (remove it or empty it down to comments), or open a change request if another extension is wanted', '', ('preflight_extensions_present_says_what_to_do',)),
    ('F5-PD-14', 'a recognised template is not said out loud', '        if plan is not None and plan["template"] and result == "written":\n', '        if False:\n', ('constitution_without_a_usable_template_copy_never_replaces',)),
    ('F5-PD-15', 'whitespace is announced as a recognised template', '"template": pristine and old is not None and bool(old.strip())}', '"template": pristine and old is not None}', ('constitution_without_a_usable_template_copy_never_replaces', 'constitution_no_copy_fuzz')),
    ('F5-PD-16', 'the stale-temp warning promises a sweep of every directory', 'removes the ones directly in %s/ and %s/ the next time it writes (delete any other by hand)', 'removes it the next time it writes (delete any other by hand)', ('preflight_ignored_and_untracked_install_files',)),
    ('P29-PD-1', "a refused feature on a branch is judged again by main's verdict only when it is NOT refused", 'if st["state"] == "refused" and st["mode"]', 'if st["state"] != "refused" and st["mode"]', ('pointer_is_released_by_a_feature_merged_into_main',)),
    ('P29-PD-2', "main's verdict is asked even when this tree is on main (a second judge of the same tree)", 'and st["mode"] == "branch" and done_on_main', 'and st["mode"] and done_on_main', ('pointer_asks_main_only_from_a_feature_branch_and_fails_closed',)),
    ('P29-PD-3', 'a refused feature is called done without asking main', 'and done_on_main(root, feature, st["dir"], gate):', 'and True:', ('pointer_stays_refused_while_the_feature_has_work_this_tree_holds',)),
    ('P29-PD-4', "the answer when main's verdict is done is `refused` again", '        return "done"\n    return st["state"]', '        return "refused"\n    return st["state"]', ('pointer_is_released_by_a_feature_merged_into_main',)),
    ('P29-PD-5', 'a project with a main branch is taken for one without', '        if tip is None:\n            return False\n', '        if tip is not None:\n            return False\n', ('pointer_is_released_by_a_feature_merged_into_main',)),
    ('P29-PD-6', "a change this tree holds to the feature's directory is not looked for", '"--no-ext-diff", tip, "--", dir_rel, literal=True).rc != 0:', '"--no-ext-diff", tip, "--", dir_rel, literal=True).rc < 0:', ('pointer_stays_refused_while_the_feature_has_work_this_tree_holds',)),
    ('P29-PD-7', "this branch's commits are compared with HEAD itself, not with main's tip (a committed rework passes; since the index and the commits are compared too, the same swap on the comparison of the files changes nothing)", '"--no-ext-diff", tip, "HEAD", "--"', '"--no-ext-diff", "HEAD", "HEAD", "--"', ('pointer_looks_at_the_index_and_at_this_branchs_commits_not_only_at_the_files',)),
    ('P29-PD-8', "an untracked new file in the feature's directory is not work", '"--", dir_rel, literal=True).text:\n            return False\n        clear', '"--", dir_rel, literal=True).text and False:\n            return False\n        clear', ('pointer_stays_refused_while_the_feature_has_work_this_tree_holds',)),
    ('P29-PD-9', "an ignored file in the feature's directory holds the pointer", '"ls-files", "--others", "--exclude-standard", "--"', '"ls-files", "--others", "--"', ('pointer_is_released_by_a_feature_merged_into_main',)),
    ('P29-PD-10', 'the throwaway worktree gets no .specify/ (the gate cannot run there)', '"--", SPECIFY_DIR, dir_rel, literal=True).rc != 0:', '"--", dir_rel, literal=True).rc != 0:', ('pointer_is_released_by_a_feature_merged_into_main',)),
    ('P29-PD-11', 'the throwaway worktree gets no feature directory', '"--", SPECIFY_DIR, dir_rel, literal=True).rc != 0:', '"--", SPECIFY_DIR, literal=True).rc != 0:', ('pointer_is_released_by_a_feature_merged_into_main',)),
    ('P29-PD-12', "a feature that main's gate refuses is called done", 'return gate.status_of(wt, feature)["state"] == "done"', 'return gate.status_of(wt, feature)["state"] != "absent"', ('pointer_stays_refused_while_the_feature_has_work_this_tree_holds',)),
    ('P29-PD-13', 'the worktree is left registered', '                sdrlib.git(root, "worktree", "remove", "--force", os.path.join(base, "tip"))\n', '                pass\n', ('pointer_leaves_no_scratch_behind', 'pointer_stays_refused_while_the_feature_has_work_this_tree_holds')),
    ('P29-PD-14', 'the scratch directory is left behind', '                sdrlib.remove_tree(base, NAME)\n', '                pass\n', ('pointer_leaves_no_scratch_behind',)),
    ('P29-PD-15', 'git failing while main is asked crashes the pointer instead of refusing it', '    except (sdrlib.SdrExit, OSError):\n        return False\n', '    except OSError:\n        return False\n', ('pointer_asks_main_only_from_a_feature_branch_and_fails_closed',)),
    ('P29-PD-16', 'the worktree is removed without --force (a partial checkout is dirty: it stays)', '"worktree", "remove", "--force", os.path.join(base, "tip"))', '"worktree", "remove", os.path.join(base, "tip"))', ('pointer_leaves_no_scratch_behind', 'pointer_stays_refused_while_the_feature_has_work_this_tree_holds')),
    ('P29-PD-17', "main's verdict is asked of a worktree at this branch's tip, not main's", '"worktree", "add", "--detach", "--no-checkout", wt, tip)', '"worktree", "add", "--detach", "--no-checkout", wt, "HEAD")', ('pointer_is_released_by_a_feature_merged_into_main',)),
    ('P30-PD-1', 'no signal handler around the throwaway worktree (a SIGTERM leaves it)', 'restore = sdrlib.exit_on_signals()\n        base = None', 'restore = lambda: None\n        base = None', ('pointer_signal_in_the_gate_leaves_nothing_and_exits_by_the_convention',)),
    ('P30-PD-2', 'only SIGINT is handled', 'restore = sdrlib.exit_on_signals()\n        base = None', 'restore = sdrlib.exit_on_signals(("SIGINT",))\n        base = None', ('pointer_signal_in_the_gate_leaves_nothing_and_exits_by_the_convention',)),
    ('P30-PD-3', 'the signal is swallowed by the guard that turns every doubt into False', '    except (sdrlib.SdrExit, OSError):\n        return False\n\n\ndef pointer_text', '    except BaseException:\n        return False\n\n\ndef pointer_text', ('pointer_signal_in_the_gate_leaves_nothing_and_exits_by_the_convention',)),
    ('P30-PD-4', 'the handler stays installed after the run', '        finally:\n            restore()\n', '        finally:\n            pass\n', ('pointer_handler_is_removed_after_a_normal_run',)),
    ('P30-PD-5', 'a terminated run exits 1, not 128 + the signal', '        return 128 + sig.signum', '        return 1', ('pointer_signal_in_the_gate_leaves_nothing_and_exits_by_the_convention',)),
    ('P30-PD-6', 'the entry does not catch the signal', 'except sdrlib.Terminated as sig:\n        sdrlib.summary(NAME, "terminated', 'except ZeroDivisionError as sig:\n        sdrlib.summary(NAME, "terminated', ('pointer_signal_in_the_gate_leaves_nothing_and_exits_by_the_convention',)),
    ('P30-PD-7', 'a stale entry of an earlier killed run is never cleared', '        clear_stale_worktrees(root)\n        # SIGTERM', '        pass\n        # SIGTERM', ('pointer_clears_its_own_stale_worktree_entry_and_nothing_else',)),
    ('P30-PD-8', 'an entry whose directory still exists is cleared too', 'and not os.path.lexists(path)):', 'and True):', ('pointer_clears_its_own_stale_worktree_entry_and_nothing_else',)),
    ('P30-PD-8b', 'a dangling symbolic link at the path counts as gone (its entry is asked to be removed)', 'not os.path.lexists(path)', 'not os.path.exists(path)', ('pointer_leaves_alone_a_stale_worktree_entry_whose_path_is_a_dangling_link',)),
    ('P30-PD-9', "another tool's entry is cleared too", 'os.path.basename(os.path.dirname(path)).startswith(WORKTREE_PREFIX)', 'os.path.basename(os.path.dirname(path)).startswith("")', ('pointer_clears_its_own_stale_worktree_entry_and_nothing_else',)),
    ('P30-PD-10', 'a git error on the diff counts as equal (rc 128)', '"--no-ext-diff", tip, "--", dir_rel, literal=True).rc != 0:', '"--no-ext-diff", tip, "--", dir_rel, literal=True).rc == 1:', ('pointer_refuses_when_the_diff_of_the_feature_directory_errors',)),
    ('P30-PD-11', 'the throwaway worktree is checked out in full (no --no-checkout)', '"worktree", "add", "--detach", "--no-checkout", wt, tip)', '"worktree", "add", "--detach", wt, tip)', ('pointer_worktree_holds_only_what_the_gate_needs_and_is_private',)),
    ('P30-PD-12', 'the scratch path is fixed, not unpredictable', 'tempfile.mkdtemp(prefix=WORKTREE_PREFIX)', 'os.path.join(tempfile.gettempdir(), WORKTREE_PREFIX + "fixed")', ('pointer_worktree_holds_only_what_the_gate_needs_and_is_private',)),
    ('P30-PD-13', 'the scratch directory is world-readable', 'base = tempfile.mkdtemp(prefix=WORKTREE_PREFIX)\n', 'base = tempfile.mkdtemp(prefix=WORKTREE_PREFIX); os.chmod(base, 0o755)\n', ('pointer_worktree_holds_only_what_the_gate_needs_and_is_private',)),
    ('I4-PD-1', '`pointer --state` goes on and writes the pointer', '    if args.state:\n        return print_feature_state(args, root, feature)\n', '    if args.state:\n        print_feature_state(args, root, feature)\n', ('pointer_state_reads_and_never_writes',)),
    ('I4-PD-2', "`pointer --state` gives the gate's own state and never asks the main branch", '    state = feature_state(root, feature)\n    say(', '    state = sdrlib.load_sibling("speckit-gate.py", "speckit_gate").status_of(root, feature)["state"] if os.path.isdir(os.path.join(root, "specs", feature)) else "absent"\n    say(', ('pointer_state_says_done_for_a_feature_merged_into_main',)),
    ('I4-PD-3', '`pointer --state` calls every refused feature done (the one-sentence fix)', '    state = feature_state(root, feature)\n    say(', '    state = feature_state(root, feature)\n    state = "done" if state == "refused" else state\n    say(', ('pointer_state_keeps_refused_for_work_that_failed_or_that_this_tree_changed',)),
    ('I4-PD-4', 'a tracked file that git was told not to look at is not a doubt', '        if hidden_by_the_index(root, dir_rel):\n', '        if False:\n', ('pointer_does_not_take_the_index_at_its_word',)),
    ('I4-PD-5', 'only --skip-worktree is a doubt: an edit under --assume-unchanged passes', 'rec[:2] != b"H "', 'rec[:2] == b"S "', ('pointer_does_not_take_the_index_at_its_word',)),
    ('I4-PD-6', 'a file the gate judges that is not the committed one (a new ignored one included) is not looked for', '        if gate.uncommitted_artifacts(root, dir_rel):\n', '        if False:\n', ('pointer_does_not_take_the_index_at_its_word',)),
    ('I4-PD-7', 'index flags that cannot be read count as a clean index', '    if r.rc != 0:\n        return True\n    return any(rec', '    if r.rc != 0:\n        return False\n    return any(rec', ('pointer_does_not_take_the_index_at_its_word',)),
    ('I4-PD-8', 'a change that is only staged (the file put back) is not looked for', '"--no-ext-diff", "--cached", tip, "--", dir_rel, literal=True).rc != 0:', '"--no-ext-diff", "--cached", tip, "--", dir_rel, literal=True).rc < 0:', ('pointer_looks_at_the_index_and_at_this_branchs_commits_not_only_at_the_files',)),
    ('I4-PD-9', 'a change that only a commit of this branch holds is not looked for', '"--no-ext-diff", tip, "HEAD", "--", dir_rel, literal=True).rc != 0:', '"--no-ext-diff", tip, "HEAD", "--", dir_rel, literal=True).rc < 0:', ('pointer_looks_at_the_index_and_at_this_branchs_commits_not_only_at_the_files',)),
    ('I4-PD-10', 'a git error on the comparison of the index counts as equal (rc 128)', '"--no-ext-diff", "--cached", tip, "--", dir_rel, literal=True).rc != 0:', '"--no-ext-diff", "--cached", tip, "--", dir_rel, literal=True).rc == 1:', ('pointer_refuses_when_the_diff_of_the_feature_directory_errors',)),
    ('I4-PD-11', "a git error on the comparison of this branch's commits counts as equal (rc 128)", '"--no-ext-diff", tip, "HEAD", "--", dir_rel, literal=True).rc != 0:', '"--no-ext-diff", tip, "HEAD", "--", dir_rel, literal=True).rc == 1:', ('pointer_refuses_when_the_diff_of_the_feature_directory_errors',)),
    ('LH-PD-1', 'a feature whose directory is missing from this tree is absent whatever git has (the pointer moves off it)', '        return "refused" if sdrlib.load_sibling("speckit-gate.py", "speckit_gate").spec_in_git(root, feature) else "absent"\n', '        return "absent"\n', ('pointer_is_kept_for_a_feature_missing_from_this_tree_that_git_has',)),
    ("I51-S1", "a plant whose killer is no case is not reported", "            if k not in case_names:\n", "            if False:\n", ("a_plant_whose_killer_is_no_case_fails_the_selftest",)),
    ("I25-S1", "a manager-decided row is settled by the owner", '"Decided by the manager" in d', "False", ("constitution_a_manager_decided_row_is_never_settled_by_the_owner",)),
]


def selftest_cases():
    """[(name, function)] in definition order: every function named case_<name>, then the free-text names of NAMED_CASES."""
    return [(n[len("case_"):], f) for n, f in list(globals().items()) if n.startswith("case_") and callable(f)] + list(NAMED_CASES)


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
    mod = types.ModuleType("speckit_seed_planted_%d" % index)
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
    chosen = [(n, f) for n, f in cases if (not args.only or args.only in n) and (in_shard is None or n in in_shard)]
    if not chosen:
        if shard:
            raise seed_cannot("shard %d/%d holds no self-test case: an empty run is not a pass" % shard)
        raise seed_cannot("no self-test case matches --only %r: an empty run is not a pass" % args.only)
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
    table_problems = plant_table_problems(PLANTS, {n for n, _f in selftest_cases()})   # the FULL case table, in every mode
    for problem in table_problems:
        say("  FAIL plant-table -- %s" % clean(problem, 400))
    if table_problems:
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
    sdrlib.summary(NAME, "%s%d cases ok, %d planted defects killed%s%s" % (head + (" " if plan is None else ": "), n_ok, killed, " (quick: the planted defects were skipped)" if args.quick else "",
                                                                                   sdrlib.not_run_suffix()))
    return 0


if __name__ == "__main__":
    sys.exit(entry())
