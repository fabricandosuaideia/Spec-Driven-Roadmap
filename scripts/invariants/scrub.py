#!/usr/bin/env python3
# Layer: maintainer
"""The scrub: no file, no file name and no link of this repository carries a retired name.

One small judge, and the only one: it reads every file `git ls-files -co --exclude-standard` lists (or every file under a root
that is not a work tree), normalises the text, and applies the word rules W1-W4, the artefact rules A1-A6, the phrase rules P1-P4
and, on every path, the name rules F1 and F2. No CHANGELOG entry is exempt: every line of CHANGELOG.md is judged like a line of any
other file, whatever version heading it stands under. Two things are left out, and only these: a root design/ folder (in a work tree
only while it is untracked; `--scan-design` judges it) and the content of a binary file, which is counted (its name is still judged).
One more finding, V1: a file that is a copy of a list of retired names (its name, its schema or its hash).

The mechanism is here; the names are not. The rule templates below hold placeholders (`@k4@`), and the words that fill them are the
components of a local list that is not part of the repository (scripts/invariants/_vocab.py is its one loader). Three states:
  the list is present   the scan runs; the last line of stdout is `scrub: <N> found in <F> files (mode=<mode>)`: N is the number of
                        finding lines (one per file line, with every rule id that matched it, and one per path), F the files scanned.
  there is no list      nothing is scanned, loudly: the last line is `scrub: NOT RUN (no local vocabulary): <F> files were not scanned`,
                        exit 0; with SDR_RELEASE=1 a line holding `a release is never cut by a scanner that did not run`, exit 1.
  the list is broken    `scrub: cannot judge: ...`, last line `scrub: NOT JUDGED (the local vocabulary is broken): ...`, exit 2.
The selftest runs every group on a SYNTHETIC list of invented tokens (defined in the loader, in every clone) and, where the local list
is, on that list too; the group `states` runs the three states. Nothing of a retired name is typed in this file.

    python3 scripts/invariants/scrub.py [--root DIR] [--mode warn|fail] [--summary] [--list] [--paths-only]
                                        [--selftest [--group NAME]]

Exit codes: 0 clean (or --mode warn with findings, or no list outside a release), 1 --mode fail with findings (or no list in a release),
2 the scan could not judge (no file scanned, a file that could not be read, a text file that holds NUL bytes, a file that is neither a
file nor a link nor a directory, git missing or failing on a work tree, a broken list). Standard library only.

The plug-in glue for scripts/check-consistency.py is `run(ctx)` and `plants(ctx)` at the end. The plug-in has ONE mode, fail: its check
passes only on a tree with no finding, and it also runs this file's own selftest (a second check), so a scanner weakened by one token is
refused by the gate. `--mode warn` exists on the command line for diagnostics only (a count without a failing exit code); nothing in the
plug-in path reads it, and DEFAULT_MODE (fail) is the command line's default.

What a git work tree is judged on: the files as they are in the WORKTREE (tracked, plus untracked and not ignored). The staged content is
judged by the pre-commit hook, which exports the index to a directory and scans that export (a file staged with a mention and restored in
the worktree is refused there, not here): the hook is the authority for what a commit holds, the command line for what the tree shows.
"""

import argparse
import bisect
import concurrent.futures
import contextlib
import functools
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unicodedata

sys.dont_write_bytecode = True

DEFAULT_MODE = "fail"        # the command line's default mode. The plug-in does not read it: the gate's check is always fail

ALN = r"[^\W_]"              # a Unicode letter or digit, no underscore: a neighbour that makes the match part of a longer word
SEP_ONE = r"(?:[\s>#*/_.'\"`\\|-]|<[^<>]{1,40}>)"    # one piece between the words of a name: space, quote and comment marks, slash, underscore, dot,
#                                                      hyphen, a quote, a backtick, a backslash, a pipe (a name wrapped in code, in a table, behind
#                                                      a line continuation) and an HTML tag such as <br> or </b>
SEP = SEP_ONE + "*"          # what may sit between the words of a name, or nothing at all (a slug or a camelCase name: the words glued together)
NOT_PROFILE_PREFIX = r"(?<![A-Za-z]-)"   # keeps `spec-<word>`, `test-<word>` compounds out of the profile rules

# (id, template, flags). `@id@` is replaced by a component of the list (`@id|any@`: every letter of it in both cases; `@id|head@`: its first letter
# in upper case and the others in both cases), ALN and SEP by the two placeholders above. No template holds a word of a retired name.
RULES = (
    ("W1", r"(?<!ALN)@k0|any@s?(?![a-z])|(?<=[a-z])@k0|head@(?:s?(?![A-Za-z0-9+/=])|(?=[A-Z][a-z]))", 0),
    ("W2", r"@k1@SEP@k2@?SEP@k3@", re.I),
    ("W3", r"@k17@SEP@k18@SEP@k4@", re.I),
    ("W4", r"(?:\.cache/|@k19@\s+(?:@[\w.-]+/)?)@k5@[-_]@k6@", re.I),
    ("A1", r"(?<!ALN)\.@k7@(?!ALN)", re.I),
    ("A2", r"(?<!ALN)@k8@\.md(?!ALN)", re.I),
    ("A3", r"@k9@_(?:@k8@|verification)(?![A-Za-z0-9_])", re.I),
    ("A4", r"\b@k10@\s+@k11@\b(?!\s+(?:requirements?|behaviou?rs?|details?|scope|flags?|toggles?|gates?)\b)", re.I),
    ("A5", r"(?<!ALN)(?:@k12@|@k13@)\.md(?!ALN)", re.I),
    ("A6", r"(?<!ALN)@k14@\.md(?!ALN)", 0),
    ("P1", r"NOT_PROFILE_PREFIX\b(?:@k15@|@k16@)\s+(?:profile|downstream|project|skill|one)\b", re.I),
    ("P2", r"\b(?:profile|downstream)\s*[:=]\s*['\"`]?(?:@k15@|@k16@|standard|light)\b", re.I),
    ("P3", r"@k15@_DOWNSTREAM", re.I),
)
# P4 is line-scoped: a line that holds a profile word AND one of the names both worlds use.
PHRASE_PROFILE = r"NOT_PROFILE_PREFIX\b(?:@k15@|@k16@)\b"
PHRASE_ARTEFACT = r"(?<!ALN)(?:spec|plan|tasks|verification)\.md(?!ALN)"
RULE_IDS = tuple(r[0] for r in RULES) + ("P4",)
PATH_RULE_IDS = ("F1", "F2", "V1")

# F1 and F2 judge the NAME of a path. Names that make a path a finding on their own, besides W1, W2, W3 and A3 inside a component:
BASENAMES_ANY_CASE = ("@k8@.md", "@k12@.md", "@k13@.md")
BASENAME_EXACT_CASE = "@k14@.md"
DOT_DIR = ".@k7@"
FAMILY_PREFIX = r"(?:spec|test|data|event|model|domain)-$"   # `spec-<token>` and friends are ordinary compounds, not profile names
TOKEN_RE = r"(?<![^/\-_.])(?:@k15@|@k16@)(?![^/\-_.])"

INVISIBLE_EXTRA = ("\u034f", "\ufe00-\ufe0f", "\U000e0000-\U000e007f", "\U000e0100-\U000e01ef",
                   "\u180b-\u180d", "\u180f", "\u17b4\u17b5", "\u115f\u1160", "\u3164", "\uffa0", "\u2800", "\u2028")   # besides every character of Unicode category Cf
#                                                  (Mongolian selectors, Khmer inherent vowels, the Hangul fillers, the braille blank and the line separator draw nothing)
FOLD_RANGES = ((0x80, 0x20000), (0xE0000, 0xE0200))   # where Unicode has characters of category Cf or Pd (planes 0, 1 and 14); the selftest scans every plane to prove it
BINARY_PROBE = 8192          # a NUL byte in the first 8 KiB makes a file with no text extension binary: the path is scanned, the content is not
TEXT_EXTS = (".md", ".py", ".js", ".mjs", ".sh", ".ps1", ".json", ".tsv", ".txt", ".yml", ".yaml", ".toml", ".cfg", ".html", ".htm", ".css", ".ts",
             ".csv", ".xml", ".ini", ".rst", ".svg", ".tsx", ".jsx", ".lock", ".gitignore", ".gitattributes", ".editorconfig", ".env",
             ".tsv", ".tex")   # a file with one of these is text: a NUL byte in it is a problem (or UTF-16), never a binary skip
ROOT_SKIP = "design"         # the private planning directory: skipped at the root only (a nested one is scanned), and in a work tree only while untracked
MAX_TEXT = 70                # characters of the matched text a finding line shows
SELFTEST_GROUPS = ("rules", "paths", "changelog", "modes", "mutants", "self")
MUTANT_TIMEOUT_S = 180
MUTANT_JOBS = 6              # mutant children run at once
SELFTEST_TIMEOUT_S = 900     # the plug-in's own selftest check: about 3 s on a quiet machine; the ceiling is for a loaded one (a hang is a failure, not a wait)
SELFTEST_FLOOR_PRESENT = 658   # the selftest reports at least this many passed cases where the local list is (both lists and the group `states`);
SELFTEST_FLOOR_ABSENT = 352    # and at least this many where there is none (the synthetic list and `states`). Two floors, each what a full run passes
#                              in that state where links and FIFOs can be made: a group or a case that quietly stopped running is not a pass
LIST_CASE_KEYS = ("helper", "residue", "docsExtra", "docsTe5", "benchmark")   # the lists other checks forbid by: the group `self` holds each against these rules


def _load_loader():
    """The loader that sits beside this file (scripts/invariants/_vocab.py), by path; None when it is missing or does not import."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_vocab.py")
    try:
        spec = importlib.util.spec_from_file_location("sdr_scrub_vocab", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except (Exception, SystemExit):  # noqa: BLE001 - a scanner without its loader cannot judge: main() says so with exit 2
        return None


LOADER = _load_loader()


class RuleSet(object):
    """The rules compiled for one table of components: the local list's, or the synthetic one of the selftest."""

    def __init__(self, components):
        self.c = c = dict(components)
        self.rx = {rid: re.compile(self.expand(tpl), fl) for rid, tpl, fl in RULES}
        self.profile_rx = re.compile(self.expand(PHRASE_PROFILE), re.I)
        self.artefact_rx = re.compile(self.expand(PHRASE_ARTEFACT), re.I)
        self.token_rx = re.compile(self.expand(TOKEN_RE), re.I)
        self.family_rx = re.compile(FAMILY_PREFIX, re.I)
        # A rule can only match a text that holds one of its literal pieces, so a rule is tried only on a text that has one (the common case
        # is a file with none). A piece is lower case and searched in the lower-cased text, except for A6, which is searched as it is.
        self.keys = {"W1": (c["k0"],), "W2": (c["k1"],), "W3": (c["k4"],), "W4": (c["k5"],), "A1": ("." + c["k7"],), "A2": (c["k8"] + ".md",),
                     "A3": (c["k9"] + "_",), "A4": (c["k10"],), "A5": (c["k12"] + ".md", c["k13"] + ".md"), "A6": (c["k14"] + ".md",),
                     "P1": (c["k15"], c["k16"]), "P2": ("profile", "downstream"), "P3": (c["k15"] + "_",)}
        self.dot_dir = self.expand(DOT_DIR)
        self.basenames_any_case = tuple(self.expand(b) for b in BASENAMES_ANY_CASE)
        self.basename_exact_case = self.expand(BASENAME_EXACT_CASE)

    def _piece(self, match):
        word, how = self.c[match.group(1)], match.group(2)
        if how is None:
            return word
        classes = ["[%s%s]" % (ch.upper(), ch.lower()) for ch in word]
        if how == "head":
            classes[0] = word[0].upper()
        return "".join(classes)

    def expand(self, template):
        """A rule template as a regex source: the components, ALN, SEP and the profile prefix filled in."""
        text = re.sub(r"@(\w+)(?:\|(any|head))?@", self._piece, template)
        return text.replace("NOT_PROFILE_PREFIX", NOT_PROFILE_PREFIX).replace("ALN", ALN).replace("SEP", SEP)


RULESET = None               # the rules in force: main() sets the local list's, the selftest one list at a time
WORLD = "local"              # which list the selftest is running on: "local" or "synthetic"
LOCAL = None                 # the local Vocabulary while the selftest runs on it


@contextlib.contextmanager
def _use(rules):
    """`rules` in force for the block; what was in force before is restored on every path."""
    global RULESET
    saved, RULESET = RULESET, rules
    try:
        yield rules
    finally:
        RULESET = saved


class ScanError(Exception):
    """The scan could not judge: the verdict is exit 2, never a pass."""


# ----------------------------------------------------------------------------------------------------------- normaliser

@functools.lru_cache(maxsize=None)
def _fold():
    """(pattern, invisible characters): the pattern holds the characters the normaliser touches, the invisible ones (deleted: every
    character of Unicode category Cf, which holds the zero-width, the bidirectional and the tag characters, plus U+034F, the variation
    selectors and the tag block) and every dash (category Pd) and U+2212 (a hyphen). A substitution that rarely matches is much faster
    than a translation table over every character."""
    invisible, dashes = [], ["\u2212"]
    for lo, hi in FOLD_RANGES:
        for cp in range(lo, hi):
            cat = unicodedata.category(chr(cp))
            if cat == "Cf":
                invisible.append(chr(cp))
            elif cat == "Pd":
                dashes.append(chr(cp))
    extra = "".join(INVISIBLE_EXTRA)
    return re.compile("[" + re.escape("".join(invisible + dashes)) + extra + "]"), frozenset(invisible)


_EXTRA_RX = re.compile("[" + "".join(INVISIBLE_EXTRA) + "]")


def _is_invisible(ch):
    return ch in _fold()[1] or _EXTRA_RX.fullmatch(ch) is not None


def normalise(text):
    """NFKC, then the invisible characters deleted, then every dash a hyphen. It never adds or removes a newline, so a line of the
    normalised text is the line of the file. Pure ASCII has nothing to fold and is returned as it is."""
    if text.isascii():
        return text
    return _fold()[0].sub(lambda m: "" if _is_invisible(m.group(0)) else "-", unicodedata.normalize("NFKC", text))


def _shown(text):
    """The matched text for a finding line: ASCII only, no raw control character, cut at MAX_TEXT."""
    out = "".join(c if 32 <= ord(c) < 127 else c.encode("unicode_escape").decode("ascii") for c in text)
    return out if len(out) <= MAX_TEXT else out[:MAX_TEXT - 3] + "..."


# --------------------------------------------------------------------------------------------------------------- rules

def scan_text(raw):
    """{line: ([rule ids in table order], first matched text)} for one file's text (decoded, not yet normalised)."""
    norm = normalise(raw)
    found, starts = {}, []

    def line_of(m):
        if not starts:       # the offsets of the newlines, built at the first match only: most files have none
            starts.extend(x.start() for x in re.finditer("\n", norm))
            starts.append(len(norm) + 1)
        return bisect.bisect_left(starts, m.start()) + 1

    def add(rid, m):
        ids, _text = found.setdefault(line_of(m), ([], m.group(0)))
        if rid not in ids:
            ids.append(rid)

    low = norm.lower()
    for rid, _tpl, _fl in RULES:
        if any(k in (norm if rid == "A6" else low) for k in RULESET.keys[rid]):
            for m in RULESET.rx[rid].finditer(norm):
                add(rid, m)
    if RULESET.keys["P1"][0] in low or RULESET.keys["P1"][1] in low:
        profile_lines = {line_of(m) for m in RULESET.profile_rx.finditer(norm)}
        for m in (RULESET.artefact_rx.finditer(norm) if profile_lines else ()):
            if line_of(m) in profile_lines:
                add("P4", m)
    for ids, _text in found.values():
        ids.sort(key=RULE_IDS.index)
    return found


def scan_path(rel):
    """[(rule id, shown text)] for the NAME of one path (relative, `/`-separated): F1 for a component that is a word, the old
    spec directory or one of the old file names, F2 for a profile token that is not a plain compound, V1 for the name of the local list."""
    norm = normalise(rel)
    parts = norm.split("/")
    hits = []
    for comp in parts:
        why = next((rid for rid in ("W1", "W2", "W3", "A3") if RULESET.rx[rid].search(comp)), None)
        if why or comp.lower() == RULESET.dot_dir:
            hits.append(("F1", comp))
            break
    base = parts[-1]
    if LOADER is not None and base == LOADER.FILE_NAME:
        hits.append(("V1", base))     # a file named like the local list: a copy of it has no place in the tree
    if not hits and (base.lower() in RULESET.basenames_any_case or base == RULESET.basename_exact_case):
        hits.append(("F1", base))
    for m in RULESET.token_rx.finditer(norm):
        if not RULESET.family_rx.search(norm[:m.start()]):
            hits.append(("F2", m.group(0)))
            break
    return hits


def _byte_char(match):
    """The character of one byte that is not UTF-8: Windows-1252 where it defines the byte (0x96 is an en dash), else latin-1."""
    byte = ord(match.group(0)) - 0xdc00
    try:
        return bytes([byte]).decode("cp1252")
    except UnicodeDecodeError:
        return chr(byte)


def _lossless(data):
    """UTF-8 text; a byte that is not UTF-8 becomes the character of Windows-1252 (latin-1 where it has none), never a replacement
    character: nothing is dropped, a soft hyphen or a smart hyphen in a legacy-encoded file is still one, and a line of the text is a
    line of the file."""
    text = data.decode("utf-8", "surrogateescape")
    if text.isascii():
        return text
    return re.sub("[\udc80-\udcff]", _byte_char, text)


def _wide(data, widths):
    """The text of `data` read as UTF-32 or UTF-16 (little or big endian, no byte order mark) when it decodes strictly and holds nothing but
    printable characters and white space, at least half of them ASCII: how a text file in a wide encoding looks. None when it is anything else (a real binary does not)."""
    for width, codecs_ in ((4, ("utf-32-le", "utf-32-be")), (2, ("utf-16-le", "utf-16-be"))):
        if width not in widths or len(data) % width:
            continue
        for codec in codecs_:
            try:
                text = data.decode(codec)
            except UnicodeDecodeError:
                continue
            if text and all(c.isprintable() or c in "\t\n\r" for c in text) and 2 * sum(c.isascii() for c in text) >= len(text):
                return text
    return None


def decode_content(rel, data):
    """(text or None, problem or None) for the bytes of one file. A UTF-16 file (a byte order mark, or NULs in a text file that decode as
    UTF-16) is decoded; a file with a text extension that holds NUL bytes and is not UTF-16 is a PROBLEM and is still scanned (the NULs read
    as spaces); a file with another name and a NUL byte in its first BINARY_PROBE bytes is binary: (None, None), the caller counts it."""
    if data[:4] in (b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff"):     # a UTF-32 byte order mark (checked first: the little-endian one begins like UTF-16's)
        try:
            return data.decode("utf-32"), None
        except UnicodeDecodeError:
            pass                                          # a UTF-16 file whose first character is a NUL: the UTF-16 branch judges it
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return data.decode("utf-16"), None
        except UnicodeDecodeError:
            if not rel.lower().endswith(TEXT_EXTS):     # a binary that happens to start with those two bytes
                return None, None
            return _lossless(data).replace("\0", " "), "%s starts with a UTF-16 byte order mark and is not valid UTF-16" % rel
    text_name = rel.lower().endswith(TEXT_EXTS)
    nul = b"\0" in data if text_name else b"\0" in data[:BINARY_PROBE]
    if not nul:
        return _lossless(data), None
    if not text_name:
        wide = _wide(data, (4, 2))              # UTF-32 or UTF-16 with no byte order mark and no text extension: still text
        return (wide, None) if wide is not None else (None, None)
    wide = _wide(data, (4,))
    if wide is not None:
        return wide, None
    if len(data) % 2 == 0 and data.count(b"\0") * 4 >= len(data):
        try:
            return data.decode("utf-16-le" if data[1:2] == b"\0" else "utf-16-be"), None
        except UnicodeDecodeError:
            pass
    return _lossless(data).replace("\0", " "), "%s is a text file that holds NUL bytes and is not valid UTF-16: it is judged as text and is a problem, never skipped as binary" % rel


# ------------------------------------------------------------------------------------------------------------ the scan

class Result:
    """What one scan found: finding lines, path findings and why a verdict is impossible."""

    def __init__(self):
        self.lines = []      # (path, line, [rule ids], text)
        self.paths = []      # (path, rule id, text)
        self.scanned = 0
        self.binary = 0
        self.problems = []   # one text per thing that could not be judged

    def found(self):
        return len(self.lines) + len(self.paths)

    def per_rule(self):
        counts = {rid: 0 for rid in RULE_IDS + PATH_RULE_IDS}
        for _p, _n, ids, _t in self.lines:
            for rid in ids:
                counts[rid] += 1
        for _p, rid, _t in self.paths:
            counts[rid] += 1
        return counts


def _clean_env():
    """The environment without git's own variables: a hook's GIT_DIR or GIT_INDEX_FILE must not redirect the listing."""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _kind(full):
    """link, dir, file (a regular file) or other (a FIFO, a socket, a device: never opened, a read of one can hang)."""
    mode = os.lstat(full).st_mode
    return "link" if stat.S_ISLNK(mode) else "dir" if stat.S_ISDIR(mode) else "file" if stat.S_ISREG(mode) else "other"


def _walk_failed(exc):
    raise ScanError("cannot list %s: %s" % (exc.filename, exc.strerror or exc))


def _git_names(root, *args):
    """The NUL-separated names `git ls-files ARGS` prints, as a set. git missing or failing is a ScanError."""
    try:
        proc = subprocess.run(["git", "-C", root, "ls-files"] + list(args) + ["-z"], capture_output=True, env=_clean_env())
    except OSError as exc:
        raise ScanError("git cannot be run (%s): a work tree cannot be listed without it" % exc)
    if proc.returncode != 0:
        raise ScanError("git ls-files failed (%d): %s" % (proc.returncode, proc.stderr.decode("utf-8", "replace").strip()[:200]))
    return set(proc.stdout.decode("utf-8", "surrogateescape").split("\0")) - {""}


def list_entries(root, scan_design=False):
    """[(relative path, kind)] sorted: the files git lists when `root` holds a .git (tracked, plus untracked and not ignored), else
    everything under `root` (without `.git`). A directory is listed only when it is empty (a non-empty one is judged through its files).
    The root-only ROOT_SKIP directory is left out: in a work tree only while untracked (a tracked one is repository content), in any other
    tree always, unless `scan_design`. Nothing else is skipped: a `__pycache__` that is tracked or sits in a snapshot is judged like any
    directory. git missing or failing, or a directory that cannot be listed, is a ScanError."""
    entries = []
    if os.path.lexists(os.path.join(root, ".git")):
        tracked = _git_names(root, "-c")
        for name in sorted(tracked | _git_names(root, "-o", "--exclude-standard")):
            full = os.path.join(root, name)
            if not os.path.lexists(full):    # an index entry whose file is gone is not content
                continue
            if name.split("/")[0] == ROOT_SKIP and name not in tracked and not scan_design:
                continue
            entries.append((name, _kind(full)))
        return entries
    for top, dirs, files in os.walk(root, onerror=_walk_failed):
        dirs[:] = sorted(d for d in dirs if d != ".git")
        rel_top = os.path.relpath(top, root).replace(os.sep, "/")
        rel_top = "" if rel_top == "." else rel_top
        for d in list(dirs):
            if os.path.islink(os.path.join(top, d)):
                dirs.remove(d)
                entries.append(((rel_top + "/" + d).lstrip("/"), "link"))
        names = sorted(files)
        entries += [((rel_top + "/" + f).lstrip("/"), _kind(os.path.join(top, f))) for f in names]
        if not dirs and not names and rel_top:
            entries.append((rel_top, "dir"))
    entries.sort()
    return [(rel, kind) for rel, kind in entries if scan_design or rel.split("/")[0] != ROOT_SKIP]


def read_bytes(path):
    """The bytes of a regular file (the caller has checked the kind: opening a FIFO would wait for ever)."""
    with open(path, "rb") as fh:
        return fh.read()


def scan_tree(root, reader=None, content=True, scan_design=False):
    """Scan every entry `list_entries` gives under `root` (it leaves a root design/ out, see there): the name of each, and every line of
    each text file, no entry of CHANGELOG.md excepted; the content of a binary file is not read and is counted. `reader(full_path) -> bytes`
    is injectable (the selftest makes it fail). `content=False` judges the names only. `scan_design` judges a root design/ too."""
    reader = reader or read_bytes
    res = Result()
    for rel, kind in list_entries(root, scan_design):
        full = os.path.join(root, rel)
        res.scanned += 1
        res.paths += [(rel, rid, _shown(text)) for rid, text in scan_path(rel)]
        if kind == "dir" or not content:
            continue
        if kind == "other":
            res.problems.append("%s is not a regular file, a link or a directory: it is never opened" % rel)
            continue
        try:
            data = os.readlink(full).encode("utf-8", "surrogateescape") if kind == "link" else reader(full)
        except OSError as exc:
            res.problems.append("cannot read %s: %s" % (rel, exc))
            continue
        if kind == "link":
            text, why = _lossless(data), None
        else:
            text, why = decode_content(rel, data)
        if why:
            res.problems.append(why)
        if kind == "file" and LOADER is not None and LOADER.looks_like_a_list(data):
            res.lines.append((rel, 1, ["V1"], "a copy of a list of retired names"))
            continue
        if text is None:
            res.binary += 1
            continue
        found = scan_text(text)
        for line in sorted(found):
            ids, shown = found[line]
            res.lines.append((rel, line, ids, _shown(shown)))
    return res


def exit_code(res, mode):
    """2 when nothing could be judged, 1 in fail mode with findings, else 0."""
    if res.problems or res.scanned == 0:
        return 2
    return 1 if (mode == "fail" and res.found()) else 0


def report(res, mode, summary=False, listing=False):
    """The text of one scan, last line included."""
    out = []
    files = sorted({p for p, _n, _i, _t in res.lines} | {p for p, _r, _t in res.paths})
    if listing:
        out += files
    elif summary:
        out += ["%s %d" % (rid, n) for rid, n in res.per_rule().items() if n]
        if res.binary:
            out.append("binary-skipped %d" % res.binary)
    else:
        out += ["%s:%d: %s: %s" % (p, n, "+".join(ids), t) for p, n, ids, t in res.lines]
        out += ["%s:0: %s: %s" % p_r_t for p_r_t in res.paths]
    out += ["scrub: cannot judge: " + why for why in res.problems]
    if res.scanned == 0 and not res.problems:
        out.append("scrub: cannot judge: no file was scanned")
    out.append("scrub: %d found in %d files (mode=%s)" % (res.found(), res.scanned, mode))
    return "\n".join(out)


# ------------------------------------------------------------------------------------------------------------------ cli

def _local_rules(root):
    """(state, reason, RuleSet or None) of the local list for `root`: the tree a scan was given."""
    if LOADER is None:
        return "broken", "its loader scripts/invariants/_vocab.py is missing or does not import", None
    try:
        return LOADER.PRESENT, "", RuleSet(LOADER.load(root).components)
    except LOADER.Absent:
        return LOADER.ABSENT, "", None
    except LOADER.Broken as exc:
        return LOADER.BROKEN, str(exc), None


def _not_scanned(root, state, why, design):
    """The lines and the exit code of a scan that has no list to judge with. The entries are still LISTED (the F of the last line); no file is read.
    Never a line that begins `scrub: <digits> found`: a scanner that did not run found nothing and says nothing of the kind."""
    try:
        files = len(list_entries(root, design))
    except ScanError as exc:
        print("scrub: cannot judge: %s" % exc)
        files, state, why = 0, "broken", why or "the tree could not be listed"
    if state == "absent":
        refused = LOADER.release()
        if refused:
            print("scrub: refused: %s" % LOADER.RELEASE_SENTENCE)
        print("scrub: %s: %d files were not scanned" % (LOADER.NOT_RUN, files))
        return 1 if refused else 0
    print("scrub: cannot judge: the local vocabulary could not be judged: %s" % why)
    print("scrub: NOT JUDGED (the local vocabulary is broken): %d files were not scanned" % files)
    return 2


def main(argv=None, reader=None, ruleset=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=".")
    ap.add_argument("--mode", choices=("warn", "fail"), default=DEFAULT_MODE, help="warn: findings are counted and the exit code stays 0 (a diagnostic; the gate always runs fail)")
    ap.add_argument("--summary", action="store_true", help="the per-rule counts and the last line only")
    ap.add_argument("--list", action="store_true", help="only the paths with findings, one per line, and the last line")
    ap.add_argument("--paths-only", action="store_true", help="judge the names (F1, F2) and read no file")
    ap.add_argument("--scan-design", action="store_true", help="judge a root design/ too (the pre-commit hook uses it when the commit tracks one)")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--group", choices=SELFTEST_GROUPS + ("states",), help="with --selftest: one group of cases")
    ap.add_argument("--world", choices=("local", "synthetic"), help=argparse.SUPPRESS)    # a mutant's child runs its group on ONE list: the parent passes it
    args = ap.parse_args(argv)
    root = os.path.abspath(args.root)
    if args.selftest:
        return selftest(args.group, args.world)
    if ruleset is None:
        state, why, ruleset = _local_rules(root)
        if ruleset is None:
            return _not_scanned(root, state, why, args.scan_design)
    try:
        with _use(ruleset):
            res = scan_tree(root, reader=reader, content=not args.paths_only, scan_design=args.scan_design)
    except ScanError as exc:
        print("scrub: cannot judge: %s" % exc)
        print("scrub: 0 found in 0 files (mode=%s)" % args.mode)
        return 2
    print(report(res, args.mode, args.summary, args.list))
    return exit_code(res, args.mode)


# ---------------------------------------------------------------------------------------------------------- the plug-in

def _scan_check(ctx):
    """The gate's first check: no mention outside design/. ONE mode, fail: the check passes only on a tree
    with no finding, and a scan that could not judge fails it too (an unjudged tree is not a pass). Nothing here reads DEFAULT_MODE.
    The list comes through the checker's one door: without it this check is NOT RUN, counted by the checker, never a pass."""
    name = "scrub: no mention of the dropped skills outside design/"
    vocab = ctx.vocab(name)
    if vocab is None:
        return
    try:
        with _use(RuleSet(vocab.components)):
            res = scan_tree(ctx.root)
    except ScanError as exc:
        ctx.check(name, False, "the scan could not judge: %s" % exc)
        return
    if res.problems or res.scanned == 0:
        ctx.check(name, False, "the scan could not judge: %s" % ("; ".join(res.problems) or "no file was scanned"))
        return
    shown = ["%s:%d: %s: %s" % (p, n, "+".join(ids), t) for p, n, ids, t in res.lines[:20]]
    shown += ["%s: %s: %s" % p_r_t for p_r_t in res.paths[:max(0, 20 - len(shown))]]
    detail = "scrub: %d found in %d files (mode=fail)\n%s" % (res.found(), res.scanned, "\n".join(shown))
    ctx.check(name, not res.found(), detail.strip())


def _selftest_check(ctx, argv=None):
    """The gate's second check: this file's own selftest, in a child process of its own, judged by what it prints and not by its exit code
    alone: the last line must say no case failed and at least the floor of the run's state passed, and every group must have run on every
    list of that state. The pattern of the last line is the STATE's: while the checker has the list, a child that says `not run` is a failed
    check (it judged without the file its parent holds); without the list the child must say exactly one not-run item per group, this check
    passes on the synthetic list, and the local half is registered as one NOT RUN item."""
    name = "scrub: the scanner's own selftest passes (every group ran, no case failed)"
    absent = ctx.vocab_state == "absent"
    floor = SELFTEST_FLOOR_ABSENT if absent else SELFTEST_FLOOR_PRESENT
    argv = argv or [sys.executable, "-B", "-I", os.path.abspath(__file__), "--selftest"]
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=SELFTEST_TIMEOUT_S, env=_clean_env(), stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        ctx.check(name, False, "the selftest did not run to its end: %s" % exc)
        return
    lines = proc.stdout.strip().splitlines()
    pattern = r"selftest: (\d+) passed, (\d+) failed" + (r", (\d+) not run \(no local vocabulary\)" if absent else "")
    verdict = re.fullmatch(pattern, lines[-1]) if lines else None
    ran = {g: int(n) for g, n in re.findall(r"(?m)^selftest group (\w+(?: \(synthetic\))?): (\d+) cases$", proc.stdout)}
    wanted = [g + " (synthetic)" for g in SELFTEST_GROUPS] + ["states"] + ([] if absent else list(SELFTEST_GROUPS))
    idle = [g for g in wanted if ran.get(g, 0) < 1]
    counted = bool(verdict) and (not absent or int(verdict.group(3)) == len(SELFTEST_GROUPS))
    ok = bool(verdict) and proc.returncode == 0 and verdict.group(2) == "0" and int(verdict.group(1)) >= floor and counted and not idle
    why = "no verdict line of this state (%s)" % ("no list" if absent else "the list is here") if not verdict else "rc %d, %s passed, %s failed" % (proc.returncode, verdict.group(1), verdict.group(2))
    if verdict and int(verdict.group(1)) < floor:
        why += ", fewer than the %d the floor asks" % floor
    if verdict and not counted:
        why += ", not one not-run item per group"
    if idle:
        why += ", groups that ran no case: " + ", ".join(idle)
    ctx.check(name, ok, "%s\n%s" % (why, "\n".join(proc.stdout.strip().splitlines()[-12:]) + proc.stderr.strip()[-300:]) if not ok else why)
    if absent:
        ctx.not_run("scrub: the scanner's own selftest on the local vocabulary")


def run(ctx):
    """The plug-in: the scan of the tree and this file's own selftest, two checks. Both always judge in fail mode."""
    _scan_check(ctx)
    _selftest_check(ctx)


def plants(ctx):
    """Planted copies of the tree: each hides a mention a different way, or weakens the scanner or its loader. Every one must
    fail a check of this plug-in. A plant that expects a pass cannot be killed, so there is none: the mode is not a choice. A plant that
    hides a mention needs the list (`ctx.vocab_plant`): without it the row is NOT RUN, never built on an invented token."""
    scan = "scrub: no mention"

    def write(rel, text, mode="a"):
        def go(w):
            path = os.path.join(w, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, mode + ("b" if isinstance(text, bytes) else ""), **({} if isinstance(text, bytes) else {"encoding": "utf-8", "newline": ""})) as fh:
                fh.write(text)
        return go

    def mutate(anchor, replacement, more=(), rel="scrub.py"):
        def go(w):
            path = os.path.join(w, "scripts", "invariants", rel)
            with open(path, encoding="utf-8") as fh:
                src = fh.read()
            for old, new in ((anchor, replacement),) + tuple(more):
                assert src.count(old) == 1, "the anchor is not in %s exactly once" % rel
                src = src.replace(old, new)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(src)
        return go

    def hide(name, build):
        def edit(v):
            c = v.components
            return build(c, " ".join(c[k] for k in ("k1", "k2", "k3")))
        return ctx.vocab_plant(name, edit, True, "scrub:")

    copy = LOADER.synthetic_document() if LOADER is not None else b"{}"
    return [
        hide("a name wrapped across two lines appended to a document", lambda c, n3: write("CONTRIBUTING.md", "\nBuilt on the %s %s\n%s of skills.\n" % (c["k1"], c["k2"], c["k3"]))),
        hide("a JSON file with the acronym as a key", lambda c, n3: write("scripts/fixtures/zz-scrub-plant.json", '{"%s": 1}\n' % c["k0"], "w")),
        hide("a file whose name carries the acronym", lambda c, n3: write("references/loop-%s-spec-%s.md" % (c["k0"], c["k15"]), "x\n", "w")),
        hide("a mention in the 4.0.0 entry of a root CHANGELOG", lambda c, n3: write("CHANGELOG.md", "# Changelog\n\n## 4.0.0 - x\n\n%s\n" % n3, "w")),
        hide("a mention in a nested CHANGELOG below an old heading", lambda c, n3: write("docs/CHANGELOG.md", "## 3.1.0 - x\n\n%s\n" % n3, "w")),
        hide("a name split by quotes of a string concatenation in code", lambda c, n3: write("scripts/zz-scrub-plant.py", '\nx = ("%s %s "\n     "%s")\n' % (c["k1"], c["k2"], c["k3"]), "w")),
        hide("a UTF-16 document with a mention", lambda c, n3: write("docs/zz-scrub-plant.md", ("﻿%s\n" % n3).encode("utf-16"), "w")),
        ("a text file with a NUL byte (never skipped as binary)", write("docs/zz-scrub-plant.txt", b"clean text\0more text\n", "w"), True, scan),
        hide("a mention under an older version heading of the root CHANGELOG (no entry is exempt)",
             lambda c, n3: write("CHANGELOG.md", "# Changelog\n\n## 4.0.0 - x\n\nclean\n\n## 3.1.0 - old\n\n%s\n" % n3, "w")),
        ("the scanner's normaliser removed (its own selftest must fail)", mutate("    return _fold()" "[0].sub(", "    return text; _fold()" "[0].sub("), True, "own selftest"),
        ("the scanner leaves the root CHANGELOG unread (its own selftest must fail)", mutate("found = scan_" "text(text)", 'found = {} if rel == "CHANGELOG.md" else scan_' "text(text)"), True, "own selftest"),
        ("the scanner's default mode flipped to warn (its own selftest must fail)", mutate('DEFAULT_MODE = ' '"fail"', 'DEFAULT_MODE = ' '"warn"'), True, "own selftest"),
        ("a copy of a list of retired names committed as a file (the scan finds it by its schema)", write("docs/zz-list-copy.json", copy, "w"), True, scan),
        ("the scanner no longer looks for a copy of a list (its own selftest must fail)", mutate("LOADER.looks_like_" "a_list(data)", "False"), True, "own selftest"),
        ("the loader reads a variable that names nothing as no list (the scanner's own selftest must fail)",
         mutate('        if not os.path.lexists(path):\n            return BROKEN, path, "the variable %s names a path that does not exist" % ENV\n', "", rel="_vocab.py"), True, "own selftest"),
        ("the loader skips the seal (the scanner's own selftest must fail)",
         mutate("    if hashlib.sha256(data).hexdigest() != (SEAL if seal is None else seal):", "    if False:", rel="_vocab.py"), True, "own selftest"),
        ("the loader skips the schema check (the scanner's own selftest must fail)",
         mutate('    if body.get("schema") != SCHEMA or body.get("version") != VERSION or isinstance(body.get("version"), bool):', "    if False:", rel="_vocab.py"), True, "own selftest"),
        ("the loader resolves a relative gitdir against the process's directory (the scanner's own selftest must fail)",
         mutate("gitdir = os.path.normpath(named if os.path.isabs(named) else os.path.join(root, named))", "gitdir = os.path.normpath(named)", rel="_vocab.py"), True, "own selftest"),
        ("the loader reads the list through a symbolic link (the scanner's own selftest must fail)",
         mutate('    if stat.S_ISLNK(mode):\n        raise Broken("the list is a symbolic link")\n    if not stat.S_ISREG(mode):\n        raise Broken("the list is not a regular file")\n    try:\n        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) |',
                '    try:\n        fd = os.open(path, os.O_RDONLY |', rel="_vocab.py"), True, "own selftest"),
        ("the loader walks up from a root that is no work tree (the scanner's own selftest must fail)",
         mutate("    except FileNotFoundError:\n        return None\n", "    except FileNotFoundError:\n        return _common_dir(os.path.dirname(root)) if os.path.dirname(root) != root else None\n", rel="_vocab.py"), True, "own selftest"),
    ]


# -------------------------------------------------------------------------------------------------------------- selftest

class _Cases:
    """The tally of one selftest run."""

    def __init__(self):
        self.passed = 0
        self.failed = []
        self.skipped = []
        self.tag = ""        # what stands before a case's name while the cases run on the synthetic list
        self.redact = None   # the components of the local list while the cases run on it: a failed case shows ids, never a value

    def ok(self, case, cond, detail=""):
        if cond:
            self.passed += 1
        else:
            self.failed.append(self.tag + case)
            print("FAIL %s%s: %s" % (self.tag, case, _redact(str(detail), self.redact)))

    def skip(self, case, why):
        """A case that could not run here, said out loud and counted apart: a skip is not a pass."""
        self.skipped.append(case)
        print("skipped %s: %s" % (case, why))

    def guard(self, case, fn):
        """Run fn(); an exception is a failed case with its text, never a crash of the whole selftest."""
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 - a case that raised is a failed case
            self.ok(case, False, "raised %s: %s" % (type(exc).__name__, exc))


def _template(text):
    """A case's text as a message may show it: the template with its ids, or a note when the text was built from the list (never the built string)."""
    return repr(text) if "{" in text else "(a string built from the list)"


def _redact(text, components):
    """`text` with every component of the list replaced by its id in angle brackets, whatever its case (the longest first): what a failed case
    prints. A message built from a loaded value shows where the value comes from, never the value."""
    for key, word in sorted((components or {}).items(), key=lambda kv: -len(kv[1])):
        text = re.sub(re.escape(word), lambda _m, key=key: "<%s>" % key, text, flags=re.I)
    return text


@contextlib.contextmanager
def _tree(files=None, links=None, dirs=None):
    """A temporary tree: {path: text or bytes}, {link path: target text}, [empty directory]. Removed by its exact path."""
    root = tempfile.mkdtemp(prefix="scrub-selftest-")
    try:
        for rel, data in (files or {}).items():
            path = os.path.join(root, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(data if isinstance(data, bytes) else data.encode("utf-8"))
        for rel in dirs or ():
            os.makedirs(os.path.join(root, rel), exist_ok=True)
        for rel, target in (links or {}).items():
            os.makedirs(os.path.dirname(os.path.join(root, rel)) or root, exist_ok=True)
            os.symlink(target, os.path.join(root, rel))
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _words():
    """The strings the cases are built from, by the id of each component of the list in force (nothing of them is typed in this file).
    Derived: K0 the short name in upper case and K0c capitalised, n3 the three-word name with spaces and n3h with hyphens, k2s the second
    word without its last letter, K<n>c a component capitalised, K14 one in upper case."""
    c = RULESET.c
    ns = dict(c, K0=c["k0"].upper(), K0c=c["k0"].capitalize(), n3=" ".join(c[k] for k in ("k1", "k2", "k3")), n3h="-".join(c[k] for k in ("k1", "k2", "k3")),
              k2s=c["k2"][:-1], K14=c["k14"].upper())
    for k in ("k1", "k2", "k3", "k4", "k14", "k16", "k17", "k18"):
        ns["K%sc" % k[1:]] = c[k].capitalize()
    return ns


def _line_cases(t, ns, tag, name, rows):
    """rows: [(text, expected rule id or None)]. Every row is one line of one file; the rows are judged by line."""
    with _tree({name: "\n".join(text.format(**ns) for text, _r in rows) + "\n"}) as root:
        got = {n: set(ids) for _p, n, ids, _t in scan_tree(root).lines}
        for i, (text, rid) in enumerate(rows, 1):
            case = "%s line %d" % (tag, i)
            if rid is None:
                t.ok(case, not got.get(i), "a look-alike was flagged: %s -> %s" % (_template(text), sorted(got.get(i, ()))))
            else:
                t.ok(case, rid in got.get(i, ()), "expected %s on %s, got %s" % (rid, _template(text), sorted(got.get(i, ()))))


def _group_rules(t):
    ns = _words()
    fp = [("FP-1", "a.md", [("spec.md plan.md tasks.md verification.md", None), ("| spec.md | plan.md | tasks.md |", None)]),
          ("FP-2", "a.md", [("{k7}/001-x/spec.md", None), (".{k10}/memory/constitution.md", None), ("/speckit-{k10}", None),
                            ("{k10} init --here", None)]),
          ("FP-3", "a.md", [("{K14}.md", None)]),
          ("FP-4", "a.md", [("spec-{k16} development", None), ("Spec {K16c} Roadmap", None), ("test-{k16}", None), ("event-{k16}", None),
                            ("data-{k16}", None)]),
          ("FP-5", "a.md", [("keep it {k15}", None), ("a {k15} startup", None), ("{k15} on this", None)]),
          ("FP-6", "a.md", [("the {k1} lead approves", None), ("{k1} {k2} review", None)]),
          ("FP-7", "a.md", [("set{k0}comp", None), ("a{k0}x", None), ("SET{K0}", None), ("\xe6{k0}", None),
                            ("0123456789abcdef0123456789abcdef01234567", None), ("set{k0} here", None)]),
          ("FP-8", "a.md", [("my.{k7}.ts", None)]),
          ("FP-9", "a.md", [("{k10} {k11}s and {k10} {k11} flags", None)]),
          ("FP-10", "a.md", [("{k9}_{k8}_machine", None), ("{k9}_{k8}fully", None)]),
          ("FP-11", "a.md", [("e{k8}.md", None), ("{k8}_MD", None)]),
          ("FP-12", "a.md", [("{k5}-{k6} registry", None)]),
          ("FP-13", "a.md", [("```", None), ("uv tool install {k10}-cli", None), ("{k10} init", None), ("```", None)]),
          ("FP-15 base64 and SRI shapes", "a.md", [("sha512-xx9{K0}==", None), ("data:image/png;base64,iVBORa{K0c}/AAA", None), ("x{k0}s{k15} a{K0}Q here", None),
                                                  ("{k0}something {K0c}foo {K0}x", None), ("sha512-" + "AbCdEfGh" * 11 + "==", None),
                                                  ("a digit-led form is not flagged (a contract question): 0{k0} and 9{K0} here", None)])]
    for tag, name, rows in fp:
        _line_cases(t, ns, tag, name, rows)
    with _tree({"design/notes.md": "{k0} {n3}\n".format(**ns)}) as root:
        t.ok("FP-14", scan_tree(root).found() == 0, "a file under the root design/ was scanned")
    W1, W2, A1, A2, A3, A4, A5, A6, P1, P2, P3, P4 = ("W1", "W2", "A1", "A2", "A3", "A4", "A5", "A6", "P1", "P2", "P3", "P4")
    pd = [("PD-1 py", "a.py", [("# uses the old {k0}-spec-{k15} layout", W1)]),
          ("PD-1 js", "a.js", [("// {K0} rules", W1)]),
          ("PD-3", "a.json", [('{{"{k0}": 1,', W1), ('"v": "{k0}"}}', W1)]),
          ("PD-4", "a.md", [("[repo](https://github.com/{n3h}/x)", W2), ("https://github.com/{n3h}/x", W2), ("[{k0}](#x)", W1)]),
          ("PD-6", "a.md", [("{K0}", W1), ("{K0c}-Spec-{k16}", W1), ((ns["k8"] + ".md").upper(), A2), (("." + ns["k7"] + "/").upper(), A1),
                            ((ns["k13"] + ".md").upper(), A5), ("is{K0c}Skill", W1), ("{K0}{K16c}", W1)]),
          ("PD-7", "a.md", [("{k0}\u2011spec\u2011{k15}", W1), ("{k1}\u2013{k2}\u2013{k3}", W2), (ns["k0"][:2] + "\xad" + ns["k0"][2:], W1),
                            (ns["k0"][0] + "\u200b" + ns["k0"][1:], W1), ("".join(chr(ord(ch) + 0xFEE0) for ch in ns["K0"]), W1), ("{k1}\u2212{k2}\u2012{k3}", W2)]),
          ("PD-10", "a.md", [(".{k7}/features/x/plan.md", A1), ("{k9}_verification.py", A3), ("{k10} {k11} <x>", A4), ("{k12}.md", A5),
                             ("{k14}.md", A6), ("{k15}_DOWNSTREAM", P3), ("Profile: {k15}", P2), ("a {k15} project", P1), ("downstream = '{k16}'", P2), ("{k19} {k5}-{k6} add x", "W4"), ("{k19} @scope/{k5}_{k6}", "W4"), ("~/.cache/{k5}-{k6}/x", "W4")]),
          ("PD-11", "a.md", [("{k15} mode uses plan.md only", P4), ("the {k16} flow writes spec.md", P4), ("only spec.md here", None)]),
          ("PD-9 structure", "a.md", [("<!-- {k0} -->", W1), ("```", None), ("{k0} in a fence", W1), ("```", None), ("| a | {k0} |", W1),
                                      ("---", None), ("name: {k0}-spec-{k15}", W1), ("**{K1c} {K2c}** {K3c}", W2), ("{K1c} **{K2c}** {K3c}", W2)]),
          ("PD-20 separators and glued forms", "a.md", [("{K1c} {k2s} {K3c}", W2), ("{k1}<br>{k2}<br/>{k3}", W2), ("<b>{K1c}</b> {k2} <i>{k3}</i>", W2),
                                                        ('x = "{k1}" "{k2}" "{k3}"', W2), ("`{k1}` `{k2}` `{k3}`", W2), ("| {k1} | {k2} | {k3} |", W2),
                                                        ("{k1}.{k2}.{k3}", W2), ("{k1}{k2}{k3}", W2), ("{K1c}{K2c}{K3c}", W2),
                                                        ("{k1}\u200b{k2}\u200b{k3}", W2), ("{k1}\xa0{k2}\xa0{k3}", W2), ("{k1}\\{k2}\\{k3}", W2),
                                                        ("{K17c}{K18c}{K4c}", "W3"), ("{k17}-{k18}-{k4}", "W3"), ("{k17} {k18} {k4}", "W3"),
                                                        ("the {K0}s skills", W1), ("{k0}2", W1), ("{k0}s2", W1), ("is{K0c}Skill", W1), ("a {k1}, {k2} and {k3}", None),
                                                        ("{k1} {k2}s", None), ("{k1}nology {k2} {k3}s", None)]),
          ("PD-26 A6 is lowercase only", "a.md", [("{k14}.md", A6), (ns["k14"].upper() + ".md", None), (ns["k14"].capitalize() + ".md", None), (ns["k14"][:2].upper() + ns["k14"][2:] + ".md", None)]),
          ("PD-21 invisible characters", "a.md", [(ns["k0"][0] + "\u200e" + ns["k0"][1:], W1), (ns["k0"][0] + "\u034f" + ns["k0"][1:], W1),
                                                  (ns["k0"][0] + "\ufe0f" + ns["k0"][1:], W1), (ns["k0"][0] + "\U000e0041" + ns["k0"][1:], W1),
                                                  (ns["k0"][0] + "\u202c" + ns["k0"][1:], W1), (ns["k0"][0] + "\u2064" + ns["k0"][1:], W1)]
                                                 + [(ns["k0"][0] + ch + ns["k0"][1:], W1) for ch in ("\u180b", "\u180c", "\u180d", "\u180f", "\u17b4", "\u17b5", "\u115f",
                                                                                                  "\u1160", "\u3164", "\uffa0", "\u2800", "\u2028")])]
    for tag, name, rows in pd:
        _line_cases(t, ns, tag, name, rows)
    wraps = [("PD-8 plain", "{K1c} {K2c}\n{K3c}\n"), ("PD-8 quote", "> {K1c} {K2c}\n> {K3c}\n"), ("PD-8 comment", "# {k1}-{k2}-\n# {k3}\n"),
             ("PD-8 crlf", "{K1c} {K2c}\r\n{K3c}\r\n"), ("PD-8 blank-free star", " * {K1c} {K2c}\n * {K3c}\n"),
             ("PD-8 string concatenation", 'x = ("{k1} {k2} "\n     "{k3}")\n'), ("PD-8 backslash continuation", 'x = "{k1} {k2} \\\n{k3}"\n'),
             ("PD-8 html break", "{K1c} {K2c}<br>\n{K3c}\n"), ("PD-8 table cells", "| {K1c} {K2c} |\n| {K3c} |\n")]
    for tag, body in wraps:
        with _tree({"a.md": body.format(**ns)}) as root:
            t.ok(tag, [(n, ids) for _p, n, ids, _x in scan_tree(root).lines] == [(1, ["W2"])], "a wrapped name must be found at its first line")
    with _tree({"bom.md": b"\xef\xbb\xbf" + ("%s\n" % ns["k0"]).encode(), "nonl.md": ns["k0"].encode(),
                "latin.md": b"caf\xe9 " + ns["k0"].encode() + b"\n", "long.md": b"x" * 2000000 + b" " + ns["k0"].encode() + b"\n",
                "crlfbom.md": b"\xef\xbb\xbf" + ("%s\r\n%s\r\n" % (ns["K1c"], "x")).encode(), "mid.md": ("a " * 50000 + ns["n3"] + " b").encode()}) as root:
        got = {p for p, _n, _i, _t in scan_tree(root).lines}
        t.ok("PD-12", got == {"bom.md", "nonl.md", "latin.md", "long.md", "mid.md"}, "found %s" % sorted(got))
    acr, pub1, pub2, pub3 = ns["k0"], ns["k1"], ns["k2"], ns["k3"]
    u16 = lambda text, bom=True: (b"\xff\xfe" if bom else b"") + text.encode("utf-16-le")   # noqa: E731
    enc = {"u16.md": u16("%s here\n" % acr), "u16le.md": u16("%s here\n" % acr, False), "u16be.txt": ("%s here\n" % acr).encode("utf-16-be"),
           "soft.md": (acr[:2] + "\xad" + acr[2:] + "\n").encode("latin-1"), "smart.md": ("%s\x96%s\x96%s\n" % (pub1, pub2, pub3)).encode("latin-1"),
           "mixed.md": b"caf\xe9 \xe2\x80\x93 " + ("%s\xe2\x80\x93%s\xe2\x80\x93%s\n" % (pub1, pub2, pub3)).encode("latin-1")}
    with _tree(enc) as root:
        res = scan_tree(root)
        t.ok("PD-22 UTF-16 (with and without a byte order mark) and legacy 8-bit text are decoded and found", {p for p, _n, _i, _t in res.lines} == set(enc) and not res.problems,
             "found %s, problems %s" % (sorted({p for p, _n, _i, _t in res.lines}), res.problems))
    with _tree({"nul.md": b"clean\0more\n", "nul-hit.md": ("a\0 %s\n" % acr).encode(), "late.md": b"x" * 9000 + b"\0\n" + acr.encode() + b"\n",
                "bad16.md": b"\xff\xfe\x00\xd8", "img.png": b"\x89PNG\0\0" + acr.encode(), "blob.bin": b"\xff\xfe\x00\xd8"}) as root:
        res = scan_tree(root)
        named = {p: any(p in why for why in res.problems) for p in ("nul.md", "nul-hit.md", "late.md", "bad16.md", "img.png", "blob.bin")}
        t.ok("PD-23 a text file with a NUL byte or broken UTF-16 is a problem (exit 2) and is still judged; only a real binary is skipped, and counted",
             named == {"nul.md": True, "nul-hit.md": True, "late.md": True, "bad16.md": True, "img.png": False, "blob.bin": False} and exit_code(res, "fail") == 2
             and res.binary == 2 and {p for p, _n, _i, _t in res.lines} == {"nul-hit.md", "late.md"}, "problems %s, binary %s, lines %s" % (res.problems, res.binary, res.lines))
    u32 = lambda text, bom=None, order="le": (bom or b"") + text.encode("utf-32-" + order)   # noqa: E731
    wide = {"u16-noext": u16("%s here\n" % acr, False), "u16be-noext": ("%s here\n" % acr).encode("utf-16-be"), "u32-bom-noext": b"\xff\xfe\x00\x00" + ("%s here\n" % acr).encode("utf-32-le"),
            "u32be-bom": u32("%s here\n" % acr, b"\x00\x00\xfe\xff", "be"), "u32le-noext": u32("%s here\n" % acr), "u32be-noext": u32("%s here\n" % acr, None, "be"),
            "u32.md": u32("%s here\n" % acr), "u32bom.txt": b"\xff\xfe\x00\x00" + ("%s here\n" % acr).encode("utf-32-le")}
    with _tree(wide) as root:
        res = scan_tree(root)
        got = {p for p, _n, _i, _t in res.lines}
        t.ok("PD-27 UTF-32 (with or without a byte order mark) and UTF-16 with no mark and no extension are decoded and found, not skipped as binary", got == set(wide) and not res.problems and not res.binary,
             "missing %s, problems %s, binary %s" % (sorted(set(wide) - got), res.problems, res.binary))
    nul_exts = [".svg", ".tsx", ".jsx", ".lock", ".gitignore", ".gitattributes", ".editorconfig", ".env", ".ini", ".csv", ".tsv", ".rst", ".tex", ".xml", ".css", ".html", ".htm", ".ts"]
    with _tree({"f" + ext: b"clean\0more\n" for ext in nul_exts}) as root:
        res = scan_tree(root)
        silent = [ext for ext in nul_exts if not any(("f" + ext) in why for why in res.problems)]
        t.ok("PD-27 a NUL byte in a file with any of these text extensions is a problem, never a binary skip", not silent and not res.binary, "no problem for %s, binary %s" % (silent, res.binary))
    real = {"x.png": b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x10", "z.zip": b"PK\x03\x04\x14\x00\x00\x00\x08\x00" + b"\x00\x01\x02\x03" * 5, "blob": b"\x7fELF\x02\x01\x01\x00" * 3,
            "zeros": b"\x00" * 16}
    with _tree(real) as root:
        res = scan_tree(root)
        t.ok("PD-27 a real binary (PNG, zip, ELF, zeros) stays skipped and is counted", res.binary == len(real) and not res.problems and not res.lines, "binary %s, problems %s" % (res.binary, res.problems))
    if hasattr(os, "mkfifo"):
        with _tree({"a.md": "x\n"}) as root:
            os.mkfifo(os.path.join(root, "pipe.md"))
            opened = []

            def guard(path):
                opened.append(path)
                return b""
            res = scan_tree(root, reader=guard)
            t.ok("PD-24 a FIFO is a problem and is never opened (a read of one waits for ever)", not any(x.endswith("pipe.md") for x in opened) and any("pipe.md" in why for why in res.problems)
                 and exit_code(res, "fail") == 2, "opened %s, problems %s" % (opened, res.problems))
    probe = tempfile.mkdtemp(prefix="scrub-selftest-")
    try:
        os.symlink("a-target-that-is-not-there", os.path.join(probe, "l"))
        can_link = True
    except OSError as exc:          # ONLY the creation of a link can excuse the cases: a scanner error inside them is a failed case
        can_link = False
        t.skip("PD-9 symlink cases", "this platform cannot create a symbolic link: %s" % exc)
    finally:
        shutil.rmtree(probe, ignore_errors=True)
    if can_link:
        def links():
            with _tree({"a.md": "x\n", "sub/b.md": "%s\n" % ns["k0"]}, links={"lnk": "../%s-notes" % ns["k0"], "ln-%s" % ns["k0"]: "a.md", "dirlink": "sub"}) as root:
                res = scan_tree(root)
                t.ok("PD-9 symlink target", any(p == "lnk" and "W1" in ids for p, _n, ids, _x in res.lines), "a link target text was not scanned")
                t.ok("a link to a directory is not followed", not any(p.startswith("dirlink") for p, _n, _i, _x in res.lines), "the target directory was read through the link")
                t.ok("PD-9 symlink name", any(p == "ln-%s" % ns["k0"] and r == "F1" for p, r, _x in res.paths), "a link name was not judged")
            with _tree(links={"dangling": "nowhere-%s" % ns["k0"]}) as root:
                res = scan_tree(root)
                t.ok("PD-9 a dangling symlink is listed and its target text judged (lstat, never stat)", [(p, ids) for p, _n, ids, _x in res.lines] == [("dangling", ["W1"])] and not res.problems,
                     "lines %s, problems %s" % (res.lines, res.problems))
        t.guard("PD-9 symlink cases", links)


def _group_paths(t):
    ns = _words()
    cases = [("PD-2 loop", "references/loop-{k0}-spec-{k15}.md", "F1"), ("PD-2 old dir", "fixture/.{k7}/x.md", "F1"),
             ("PD-2 report", "reports/{k15}-pass.md", "F2"), ("state file", "x/{k8}.MD", "F1"), ("checks file", "x/{k12}.md", "F1"),
             ("validation file", "x/{k13}.md", "F1"), ("design file", "x/{k14}.md", "F1"), ("driven token", "x/{k16}_y/z.md", "F2"),
             ("publisher dir", "x/{n3h}/y.md", "F1"), ("unattended skill", "x/{k17}-{k18}-{k4}.md", "F1"),
             ("old validator", "x/{k9}_verification.py", "F1"), ("case", "x/{K0}-x/y", "F1")]
    for tag, rel, rid in cases:
        with _tree({rel.format(**ns): "x\n"}) as root:
            t.ok(tag, any(r == rid for _p, r, _x in scan_tree(root).paths), "%s: no %s on %s" % (tag, rid, rel))
    legal = ["{k7}/001-x/spec.md", ".{k10}/memory/constitution.md", "{K14}.md", "x/spec-{k16}/y.md", "x/test-{k16}.md", "x/event-{k16}/y",
             "x/model-{k16}/y", "x/domain-{k16}/y", "x/data-{k16}/y", "x/e{k8}.md", "x/set{k0}comp.md", "x/spec.md", "x/verification.md",
             "x/{K14c}.md", "x/{k15}er.md", "x/{k16}ness.md", "x/de{k15}.md"]
    for rel in legal:
        with _tree({rel.format(**ns): "x\n"}) as root:
            t.ok("legal name " + rel, not scan_tree(root).paths, "flagged %s" % rel)
    with _tree(dirs=[".{k7}".format(**ns)]) as root:
        t.ok("PD-2 empty dir", [r for _p, r, _x in scan_tree(root).paths] == ["F1"], "an empty directory with the old name must be found")
    with _tree({"design/x.md": "{k0}\n".format(**ns), "x/design/y.md": "{k0}\n".format(**ns)}) as root:
        t.ok("PD-14", [p for p, _n, _i, _t in scan_tree(root).lines] == ["x/design/y.md"], "root design/ is skipped, x/design/ is scanned")
    with _tree({"a.md": "x\n", "b/{k15}-c.md".format(**ns): "{k0}\n".format(**ns)}) as root:
        res = scan_tree(root, content=False)
        t.ok("paths-only reads no file", not res.lines and [r for _p, r, _x in res.paths] == ["F2"], "names only")
    with _tree({"x/" + LOADER.FILE_NAME: "clean\n"}) as root:
        t.ok("a file named like the list is a finding (V1)", [r for _p, r, _x in scan_tree(root).paths] == ["V1"], "the name of the local list was not found")


def _group_changelog(t):
    """CHANGELOG.md has no exemption: a mention is found on whatever line it stands, under whatever version heading, in the root file
    and in a nested one."""
    ns = _words()
    hit, head = ns["n3"], "# Changelog\n\n"
    cases = [("PD-16 an entry under an older version heading", {"CHANGELOG.md": head + "## 4.0.0\n\nclean\n\n## 3.1.0\n\n%s\n" % hit}, [("CHANGELOG.md", 9)]),
             ("PD-16 the newest entry", {"CHANGELOG.md": head + "## 4.0.0\n\n%s\n\n## 3.1.0\n\nold\n" % hit}, [("CHANGELOG.md", 5)]),
             ("PD-16 the preface", {"CHANGELOG.md": "%s\n\n## 3.1.0\n\nold\n" % hit}, [("CHANGELOG.md", 1)]),
             ("PD-16 every entry of the file", {"CHANGELOG.md": head + "## 4.0.0\n\n%s\n\n## 3.1.0\n\n%s\n\n## 3.0.0\n\n%s\n" % (hit, hit, hit)},
              [("CHANGELOG.md", 5), ("CHANGELOG.md", 9), ("CHANGELOG.md", 13)]),
             ("PD-16 a nested file", {"docs/CHANGELOG.md": head + "## 3.1.0\n\n%s\n" % hit, "CHANGELOG.md": "x\n"}, [("docs/CHANGELOG.md", 5)]),
             ("PD-17 a dated older heading", {"CHANGELOG.md": head + "## 3.51.0 \u2014 2026-11-02\n\n%s\n" % hit}, [("CHANGELOG.md", 5)]),
             ("PD-17 a bracketed older heading", {"CHANGELOG.md": head + "## [3.51.0]\n\n%s\n" % hit}, [("CHANGELOG.md", 5)]),
             ("PD-17 an older heading with a v", {"CHANGELOG.md": head + "## v3.51.0\n\n%s\n" % hit}, [("CHANGELOG.md", 5)]),
             ("PD-17 an older heading, CRLF and a byte order mark", {"CHANGELOG.md": ("\ufeff" + head + "## 3.1.0\n\n%s\n" % hit).replace("\n", "\r\n")}, [("CHANGELOG.md", 5)])]
    for tag, files, want in cases:
        with _tree(files) as root:
            res = scan_tree(root)
            got = [(p, n) for p, n, _i, _x in res.lines]
            t.ok(tag, got == want and not res.problems, "found %s, wanted %s, problems %s" % (got, want, res.problems))
    with _tree({"CHANGELOG.md": head + "## 4.0.0\n\nclean\n\n## 3.1.0\n\n%s\n" % hit}) as root:
        rc, out = _cli(["--root", root])
        t.ok("PD-16 the command line refuses a mention under an older version heading (exit 1)", rc == 1 and "CHANGELOG.md:9: W2" in out
             and out.splitlines()[-1] == "scrub: 1 found in 1 files (mode=fail)", "rc=%s out=%r" % (rc, out))
        checks = _scan_checks(root)
        t.ok("PD-16 the plug-in's scan check fails on it too", len(checks) == 1 and checks[0][1] is False and "CHANGELOG.md:9: W2" in checks[0][2], str(checks))


def _cli(argv, reader=None):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = main(argv, reader=reader, ruleset=RULESET)
    return rc, buf.getvalue()


class _Ctx:
    """What the plug-in is handed, reduced to what it uses: the root and a list of the checks it registered."""

    def __init__(self, root, state="present"):
        self.root = root
        self.checks = []
        self.skipped = []
        self.vocab_state = state

    def check(self, name, ok, detail=""):
        self.checks.append((name, ok, detail))

    def vocab(self, _name):
        """The list in force in the selftest, as the checker's door would hand it."""
        return self

    @property
    def components(self):
        return RULESET.c

    def not_run(self, name):
        self.skipped.append(name)


@contextlib.contextmanager
def _env(**changes):
    """os.environ with the given variables set (None removes one), restored on every path."""
    saved = {k: os.environ.get(k) for k in changes}
    try:
        for k, v in changes.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _git_repo(files, commit=True):
    """A throw-away git work tree (HOME and git's config redirected into it); (root, git function). The caller removes the root."""
    root = tempfile.mkdtemp(prefix="scrub-selftest-")
    env = dict(_clean_env(), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, HOME=root)

    def git(*args):
        return subprocess.run(["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@example.invalid"] + list(args), capture_output=True, env=env)
    if git("init", "-q").returncode != 0:
        return root, None
    for rel, text in files.items():
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
    git("add", "-A", "-f")
    if commit:
        git("commit", "-q", "-m", "x")
    return root, git


def _group_modes(t):
    ns = _words()
    last = re.compile(r"(?m)^scrub: \d+ found in \d+ files \(mode=(warn|fail)\)$")
    with _tree({"a.md": "{k0}\n".format(**ns), "b.md": "clean\n"}) as root:
        rc, out = _cli(["--root", root, "--mode", "warn"])
        t.ok("PD-15 warn with findings is 0", rc == 0 and "a.md:1: W1:" in out, "rc=%s out=%r" % (rc, out))
        rc, out = _cli(["--root", root, "--mode", "fail"])
        t.ok("PD-15 fail with findings is 1", rc == 1 and out.splitlines()[-1] == "scrub: 1 found in 2 files (mode=fail)", "rc=%s out=%r" % (rc, out))
        rc, out = _cli(["--root", root, "--mode", "fail", "--list"])
        t.ok("--list prints the paths, then the last line", out.splitlines() == ["a.md", "scrub: 1 found in 2 files (mode=fail)"], repr(out))
        rc, out = _cli(["--root", root, "--mode", "warn", "--summary"])
        t.ok("--summary prints the per-rule counts", "W1 1" in out.splitlines() and bool(last.search(out)), repr(out))
        rc, out = _cli(["--root", root, "--mode", "fail", "--paths-only"])
        t.ok("--paths-only on clean names is 0", rc == 0 and out.splitlines()[-1] == "scrub: 0 found in 2 files (mode=fail)", "rc=%s out=%r" % (rc, out))

        def boom(path):
            if path.endswith("b.md"):
                raise OSError("injected")
            return read_bytes(path)
        rc, out = _cli(["--root", root, "--mode", "warn"], reader=boom)
        t.ok("PD-15 an unreadable file is 2 and named", rc == 2 and "cannot read b.md: injected" in out, "rc=%s out=%r" % (rc, out))
    with _tree() as root:
        rc, out = _cli(["--root", root, "--mode", "warn"])
        t.ok("PD-15 a root with no file is 2", rc == 2 and "no file was scanned" in out, "rc=%s out=%r" % (rc, out))
    with _tree({"a.md": "clean\n"}) as root:
        rc, out = _cli(["--root", root, "--mode", "fail"])
        t.ok("a clean tree is 0 with the last line", rc == 0 and bool(last.search(out)), "rc=%s out=%r" % (rc, out))
    with _tree({"bin.dat": b"\0" + ns["k0"].encode() + b"\n", "ok.md": "x\n"}) as root:
        res = scan_tree(root)
        t.ok("a binary file is counted and its content skipped", res.binary == 1 and not res.lines, "binary=%s lines=%s" % (res.binary, res.lines))
    gitroot = tempfile.mkdtemp(prefix="scrub-selftest-")
    try:
        env = dict(_clean_env(), GIT_CONFIG_NOSYSTEM="1", HOME=gitroot)
        git = lambda *a: subprocess.run(["git", "-C", gitroot] + list(a), capture_output=True, env=env)  # noqa: E731
        if git("init", "-q").returncode == 0:
            for rel, text in (("tracked.md", "{k0}\n"), ("gone.md", "{k0}\n"), (".gitignore", "ignored.md\n")):
                with open(os.path.join(gitroot, rel), "w", encoding="utf-8") as fh:
                    fh.write(text.format(**ns))
            git("add", "tracked.md", "gone.md", ".gitignore")
            os.remove(os.path.join(gitroot, "gone.md"))
            for rel in ("ignored.md", "untracked.md"):
                with open(os.path.join(gitroot, rel), "w", encoding="utf-8") as fh:
                    fh.write(ns["k0"] + "\n")
            res = scan_tree(gitroot)
            got = sorted({p for p, _n, _i, _t in res.lines})
            t.ok("a work tree: tracked and untracked files, not ignored ones, not an entry whose file is gone", got == ["tracked.md", "untracked.md"] and not res.problems,
                 "%s %s" % (got, res.problems))
            os.rename(os.path.join(gitroot, ".git"), os.path.join(gitroot, ".git-moved"))
            with open(os.path.join(gitroot, ".git"), "w", encoding="utf-8") as fh:
                fh.write("gitdir: /nonexistent-scrub-selftest\n")
            rc, out = _cli(["--root", gitroot, "--mode", "warn"])
            t.ok("a failing git on a work tree is 2", rc == 2 and "scrub: cannot judge: git ls-files failed" in out, "rc=%s out=%r" % (rc, out))
        else:
            t.ok("git is available for the work-tree cases", False, "git init failed")
    finally:
        shutil.rmtree(gitroot, ignore_errors=True)
    _modes_more(t, ns)


def _scan_checks(root):
    ctx = _Ctx(root)
    _scan_check(ctx)
    return ctx.checks


def _modes_more(t, ns):
    acr = ns["k0"]
    with _tree({"docs/copy.json": LOADER.synthetic_document(), "ok.md": "x\n"}) as root:
        rc, out = _cli(["--root", root])
        t.ok("a copy of a list is a finding (V1) and the scan exits 1", rc == 1 and "docs/copy.json:1: V1" in out, "rc=%s out=%r" % (rc, out))
    # The command line's default is fail; a path alone is a finding that counts toward the exit code.
    with _tree({"a.md": "%s\n" % acr, "b.md": "clean\n"}) as root:
        rc, out = _cli(["--root", root])
        t.ok("the default mode is fail (no --mode: a finding is exit 1)", rc == 1 and out.splitlines()[-1] == "scrub: 1 found in 2 files (mode=fail)", "rc=%s out=%r" % (rc, out))
    with _tree({"%s-notes/b.md" % acr: "clean\n"}) as root:
        rc, out = _cli(["--root", root, "--mode", "fail"])
        t.ok("a finding on a path alone counts toward the exit code", rc == 1 and "scrub: 1 found" in out.splitlines()[-1], "rc=%s out=%r" % (rc, out))
        t.ok("...and --mode warn still exits 0 for it", _cli(["--root", root, "--mode", "warn"])[0] == 0, "warn must not fail")
    # The plug-in's scan check: always fail, whatever the constant says; an empty or unreadable tree is a failed check.
    global DEFAULT_MODE
    with _tree({"a.md": "%s\n" % acr}) as root, _tree({"a.md": "clean\n"}) as clean, _tree() as empty:
        saved = DEFAULT_MODE
        try:
            DEFAULT_MODE = "warn"
            dirty = _scan_checks(root)
        finally:
            DEFAULT_MODE = saved
        t.ok("the plug-in's scan check fails on a finding whatever DEFAULT_MODE says", len(dirty) == 1 and dirty[0][1] is False and "mode=fail" in dirty[0][2], str(dirty))
        good = _scan_checks(clean)
        t.ok("the plug-in's scan check passes on a clean tree", len(good) == 1 and good[0][1] is True and "mode=fail" in good[0][2], str(good))
        none = _scan_checks(empty)
        t.ok("the plug-in's scan check fails on a tree with no file", len(none) == 1 and none[0][1] is False and "no file was scanned" in none[0][2], str(none))
    with _tree({"nul.md": b"clean text here\0more text\n"}) as root:
        bad = _scan_checks(root)
        t.ok("the plug-in's scan check fails on a tree it could not judge", len(bad) == 1 and bad[0][1] is False and "could not judge" in bad[0][2], str(bad))
    # The plug-in's selftest check: judged by what the child prints, not by its exit code alone, with the pattern of the checker's state.
    both = "".join("selftest group %s: 5 cases\n" % g for g in SELFTEST_GROUPS)
    synthetic = "".join("selftest group %s (synthetic): 5 cases\n" % g for g in SELFTEST_GROUPS) + "selftest group states: 5 cases\n"
    groups = both + synthetic

    def stub(text, rc=0, sleep=0):
        return [sys.executable, "-c", "import sys, time; time.sleep(%d); sys.stdout.write(%r); sys.exit(%d)" % (sleep, text, rc)]
    good_out = groups + "selftest: %d passed, 0 failed\n" % SELFTEST_FLOOR_PRESENT
    absent_out = synthetic + "selftest: %d passed, 0 failed, %d not run (no local vocabulary)\n" % (SELFTEST_FLOOR_ABSENT, len(SELFTEST_GROUPS))
    variants = [("a clean run", stub(good_out), True), ("a failed case", stub(groups + "selftest: %d passed, 1 failed\n" % SELFTEST_FLOOR_PRESENT, 1), False),
                ("a good verdict line with a failing exit code", stub(good_out, 1), False), ("no verdict line", stub(groups), False),
                ("a verdict line just under the floor", stub(groups + "selftest: %d passed, 0 failed\n" % (SELFTEST_FLOOR_PRESENT - 1)), False),
                ("a verdict line far under the floor", stub(groups + "selftest: 1 passed, 0 failed\n"), False),
                ("a group that ran no case", stub(groups.replace("group mutants: 5", "group mutants: 0") + "selftest: %d passed, 0 failed\n" % SELFTEST_FLOOR_PRESENT), False),
                ("a group that never reported", stub(groups.replace("selftest group self: 5 cases\n", "") + "selftest: %d passed, 0 failed\n" % SELFTEST_FLOOR_PRESENT), False),
                ("a group that never ran on the synthetic list", stub(groups.replace("selftest group paths (synthetic): 5 cases\n", "") + "selftest: %d passed, 0 failed\n" % SELFTEST_FLOOR_PRESENT), False),
                ("no group states", stub(groups.replace("selftest group states: 5 cases\n", "") + "selftest: %d passed, 0 failed\n" % SELFTEST_FLOOR_PRESENT), False),
                ("a child that says `not run` while the checker has the list (it judged without the file its parent holds)", stub(absent_out), False),
                ("a command that does not exist", ["/nonexistent-scrub-selftest-command"], False)]
    for tag, argv, want in variants:
        ctx = _Ctx(".")
        t.guard("selftest check: " + tag, lambda: _selftest_check(ctx, argv))
        t.ok("selftest check: " + tag, len(ctx.checks) == 1 and ctx.checks[0][1] is want and not ctx.skipped, str(ctx.checks))
    absent_variants = [("without the list, a clean run of the synthetic list passes and the local half is one NOT RUN item", stub(absent_out), True),
                       ("without the list, a last line with no not-run count", stub(synthetic + "selftest: %d passed, 0 failed\n" % SELFTEST_FLOOR_PRESENT), False),
                       ("without the list, a not-run count that is not one per group", stub(absent_out.replace("%d not run" % len(SELFTEST_GROUPS), "1 not run")), False),
                       ("without the list, a count under the floor of that state", stub(absent_out.replace("selftest: %d passed" % SELFTEST_FLOOR_ABSENT, "selftest: %d passed" % (SELFTEST_FLOOR_ABSENT - 1))), False)]
    for tag, argv, want in absent_variants:
        ctx = _Ctx(".", "absent")
        t.guard("selftest check: " + tag, lambda: _selftest_check(ctx, argv))
        t.ok("selftest check: " + tag, len(ctx.checks) == 1 and ctx.checks[0][1] is want and len(ctx.skipped) == 1, "%s %s" % (ctx.checks, ctx.skipped))
    global SELFTEST_TIMEOUT_S
    ctx, saved = _Ctx("."), SELFTEST_TIMEOUT_S
    try:
        SELFTEST_TIMEOUT_S = 1
        t.guard("selftest check: a hang", lambda: _selftest_check(ctx, stub(good_out, 0, 30)))
    finally:
        SELFTEST_TIMEOUT_S = saved
    t.ok("selftest check: a hang is a failed check, not a wait", len(ctx.checks) == 1 and ctx.checks[0][1] is False and "did not run to its end" in ctx.checks[0][2], str(ctx.checks))
    # git's own variables never redirect the listing; git missing is exit 2; design/ and __pycache__ in a work tree.
    with _env(GIT_DIR="/nonexistent-scrub-selftest", GIT_INDEX_FILE="/nonexistent-scrub-selftest.idx", GIT_WORK_TREE="/nonexistent-scrub-selftest"):
        t.ok("_clean_env drops every GIT_ variable", not [k for k in _clean_env() if k.startswith("GIT_")] and "PATH" in _clean_env(), "a GIT_ variable survived")
    root, git = _git_repo({"tracked.md": "%s\n" % acr, "design/t.md": "%s\n" % acr, "x/__pycache__/c.md": "%s\n" % acr, "gone.md": "%s\n" % acr})
    decoy, _g2 = _git_repo({"decoy.md": "clean\n"})
    try:
        if git is None:
            t.ok("git is available for the work-tree cases", False, "git init failed")
        else:
            with open(os.path.join(root, "design", "u.md"), "w", encoding="utf-8") as fh:
                fh.write("%s\n" % acr)
            os.makedirs(os.path.join(root, "design", "sub"), exist_ok=True)
            os.remove(os.path.join(root, "gone.md"))
            with _env(GIT_DIR=os.path.join(decoy, ".git"), GIT_INDEX_FILE=os.path.join(decoy, ".git", "index"), GIT_WORK_TREE=decoy):
                res = scan_tree(root)
                got = sorted({p for p, _n, _i, _t in res.lines})
            t.ok("a work tree: a TRACKED root design/ is scanned, an untracked one is not, __pycache__ is not skipped, a gone entry is not content, and the caller's GIT_ variables "
                 "do not redirect the listing", got == ["design/t.md", "tracked.md", "x/__pycache__/c.md"] and not res.problems, "found %s, problems %s" % (got, res.problems))
            with _env(GIT_DIR=os.path.join(decoy, ".git"), GIT_INDEX_FILE=os.path.join(decoy, ".git", "index")):
                entries = [e for e, _k in list_entries(root, scan_design=True)]
            t.ok("scan_design also judges an untracked root design/", "design/u.md" in entries and "design/t.md" in entries, str(entries))
            rc, out = _cli(["--root", root, "--scan-design"])
            t.ok("--scan-design on the command line", rc == 1 and "design/u.md:1: W1" in out, "rc=%s out=%r" % (rc, out))
            # git missing from PATH: exit 2 and named, never a traceback.
            def no_git():
                with _env(PATH=decoy):
                    rc, out = _cli(["--root", root])
                t.ok("git missing from PATH on a work tree is exit 2, named", rc == 2 and "git cannot be run" in out, "rc=%s out=%r" % (rc, out))
            t.guard("git missing from PATH on a work tree is exit 2, named", no_git)
    finally:
        shutil.rmtree(root, ignore_errors=True)
        shutil.rmtree(decoy, ignore_errors=True)
    # A directory that cannot be listed is a ScanError, not a silent skip (as root a permission cannot be taken away, so the walk is made to fail).
    real_walk = os.walk

    def failing_walk(top, topdown=True, onerror=None, followlinks=False):
        if onerror:
            onerror(PermissionError(13, "Permission denied", top))
        return iter(())
    with _tree({"a.md": "x\n"}) as root:
        os.walk = failing_walk
        try:
            try:
                list_entries(root)
                refused = False
            except ScanError as exc:
                refused = "cannot list" in str(exc)
        finally:
            os.walk = real_walk
        t.ok("a directory that cannot be listed is a ScanError", refused, "the walk's error was swallowed")
    with _tree({"x/__pycache__/c.md": "%s\n" % acr, "design/d.md": "%s\n" % acr}) as root:
        t.ok("in a tree that is not a work tree __pycache__ is judged, the root design/ is not", [p for p, _n, _i, _t in scan_tree(root).lines] == ["x/__pycache__/c.md"], "wrong skip")
        t.ok("...and scan_design judges the root design/ there too", sorted(p for p, _n, _i, _t in scan_tree(root, scan_design=True).lines) == ["design/d.md", "x/__pycache__/c.md"], "scan_design ignored")


def _stale_entries(wider, held):
    """The indexes of the entries of the wider list that no other list holds any more."""
    return [i for i, w in enumerate(wider) if w not in held]


def _caught_words(words):
    """The words a rule here catches."""
    return [w for w in words if scan_text("see %s here\n" % w)]


def _group_lists(t):
    """Other checks forbid by lists of their own (the helper's, the residue tool's, the documents' two, the benchmark's). They are held against
    this scanner: every entry is caught by a rule here or is an entry of `lists.wider` (what those checks forbid for reasons of their own), and
    no entry of `lists.wider` is stale or caught by a rule. A failure names the list and the index, never the entry."""
    wider = LOCAL.list("wider")
    held = set()
    t.ok("an entry of the wider list that no list holds is stale, one that a list holds is not", _stale_entries(("zzz",), set()) == [0] and _stale_entries(("zzz",), {"zzz"}) == [],
         "the stale test is wrong")
    t.ok("a word that a rule catches is reported as caught, one that none catches is not", _caught_words([RULESET.c["k0"]]) == [RULESET.c["k0"]] and _caught_words(["zzz"]) == [],
         "the caught test is wrong")
    for key in LIST_CASE_KEYS:
        words = LOCAL.list(key)
        t.ok("the entries of lists.%s can be read" % key, bool(words), "the list is empty")
        held |= set(words)
        missed = ["lists.%s[%d]" % (key, i) for i, w in enumerate(words) if not scan_text("see %s here\n" % w) and w not in wider]
        t.ok("every entry of lists.%s is caught by a rule here or is an entry of lists.wider" % key, not missed, "not caught and not declared: %s" % ", ".join(missed))
    stale = _stale_entries(wider, held)
    t.ok("every entry of lists.wider is held by one of the lists", not stale, "no list holds: %s" % ", ".join("lists.wider[%d]" % i for i in stale))
    caught = [i for i, w in enumerate(wider) if scan_text("see %s here\n" % w)]
    t.ok("no entry of lists.wider is caught by a rule here (it would belong to the rules)", not caught, "a rule catches: %s" % ", ".join("lists.wider[%d]" % i for i in caught))


def _group_self(t):
    ns = _words()
    if WORLD == "local":
        _group_lists(t)
        with open(os.path.abspath(__file__), "rb") as fh:
            src = fh.read().decode("utf-8")
        with _tree({"scrub.py": src}) as root:
            res = scan_tree(root)
            t.ok("PD-18 the tool's own source has no finding", not res.found(), "%d finding(s), the first at line %s" % (res.found(), [n for _p, n, _i, _x in res.lines[:1]]))
        words = [ns["k0"], ns["k4"], "." + ns["k7"], ns["k3"], ns["k8"] + ".md", ns["k9"] + "_" + ns["k8"]]
        leaked = [i for i, w in enumerate(words) if re.search(r"(?i)(?<![A-Za-z])%s(?![A-Za-z])" % re.escape(w), src)]
        t.ok("PD-18 none of the distinctive words is in clear", not leaked, "found %d of them (by position in the case's list: %s)" % (len(leaked), leaked))
    outside = [cp for cp in range(0x80, 0x110000) if unicodedata.category(chr(cp)) in ("Cf", "Pd") and not any(lo <= cp < hi for lo, hi in FOLD_RANGES)]
    t.ok("every character of category Cf or Pd lies inside FOLD_RANGES (this Python's Unicode data)", not outside, "outside: %s" % [hex(cp) for cp in outside[:10]])
    head, rest = ns["k0"][0], ns["k0"][1:]
    misses = ["x = '%s' + '%s'" % (head, rest), "&#%d;%s" % (ord(head), rest), "%%%02x%s" % (ord(head), rest),
              "т%s" % rest, "т%s-%s-%s" % (ns["k1"][1:], ns["k2"], ns["k3"]), '{"\\u%04x%s": 1}' % (ord(head), rest)]
    for i, text in enumerate(misses, 1):
        with _tree({"a.md": text + "\n"}) as root:
            t.ok("PD-19 known miss %d stays a miss" % i, scan_tree(root).found() == 0, "an improvement must be noticed (miss %d)" % i)


def _mutate(src, anchor, replacement):
    if src.count(anchor) != 1:
        return None
    return src.replace(anchor, replacement)


# (id, anchor in this file, its replacement, group that must catch it, case that must fail). The anchors are written as two adjacent
# literals so that this table is not itself an occurrence of the text it points at.
MUTANTS = (
    ("M1", "norm = normalise" "(raw)", "norm = raw", "rules", "PD-7"),
    ("M2", 'SEP = SEP_ONE ' '+ "*"', 'SEP = r" "', "rules", "PD-8"),
    ("M3", "res.paths += [(rel, rid, _shown(text)) " "for rid, text in scan_path(rel)]", "res.paths += []", "paths", "PD-2"),
    ("M4", "return 1 if (mode == " '"fail" and res.found()) else 0', "return 0", "modes", "PD-15"),
    ("M5", "if res.problems or res.scanned " "== 0:\n        return 2", "if res.problems:\n        return 2", "modes", "PD-15"),
    ("M7", 'if scan_design or rel.split("/")[0] != ' "ROOT_SKIP", 'if scan_design or ROOT_SKIP not in rel.split(' '"/")[:-1]', "paths", "PD-14"),
    ("M8", 'DEFAULT_MODE = ' '"fail"', 'DEFAULT_MODE = ' '"warn"', "modes", "the default mode is fail"),
    ("M9", "ctx.check(name, not res.found(), " "detail.strip())", "ctx.check(name, True, detail.strip())", "modes", "the plug-in's scan check fails on a finding"),
    ("M10", "if res.problems or res.scanned == 0:\n        ctx.check", "if res.problems:\n        ctx.check", "modes", "the plug-in's scan check fails on a tree with no file"),
    ("M11", "return len(self.lines) + len(" "self.paths)", "return len(self.lines)", "modes", "a finding on a path alone"),
    ("M12", "if not k.startswith(" '"GIT_")}', "if True}", "modes", "_clean_env drops every GIT_ variable"),
    ("M13", "@k2@?" "SEP@k3@", "@k2@" "SEP@k3@", "rules", "PD-20 separators and glued forms line 1"),
    ("M14", '@k17@' 'SEP@k18@SEP@k4@', "@k17@SEP@k18@SEPzz", "rules", "PD-20 separators and glued forms line 13"),
    ("M15", "unicodedata.normalize(" '"NFKC", text)', "text", "rules", "PD-7"),
    ("M16", 'else "-", ' "unicodedata", 'else m.group(0), ' "unicodedata", "rules", "PD-7"),
    ("M17", 'if cat == ' '"Cf":', "if False:", "rules", "PD-21 invisible characters line 1"),
    ("M18", 'extra = "".join(' "INVISIBLE_EXTRA)", 'extra = ""', "rules", "PD-21 invisible characters line 2"),
    ("M19", "return ch in " "_fold()[1] or ", "return False or ", "rules", "PD-21 invisible characters line 1"),
    ("M23", "nul = b" '"\\0" in data if text_name else', "nul = b" '"\\0" in data[:BINARY_PROBE] if text_name else', "rules", "PD-23"),
    ("M24", "    if not text_name:\n        wide = " "_wide(data, (4, 2))", "    if True:\n        return None, None\n        wide = " "_wide(data, (4, 2))", "rules", "PD-22"),
    ("M25", 'if data[:2] in (b"\\xff\\xfe", ' 'b"\\xfe\\xff"):', "if False:", "rules", "PD-22"),
    ("M26", "_byte_char, " "text)", 'lambda m: "?", text)', "rules", "PD-22"),
    ("M27", '"other"' "\n", '"file"\n', "rules", "PD-24"),
    ("M28", 'raise ScanError("git cannot be ' 'run (%s)', 'raise RuntimeError("git cannot be run (%s)', "modes", "git missing from PATH"),
    ("M29", "and name not in " "tracked and not scan_design", "and not scan_design", "modes", "a work tree: a TRACKED root design/"),
    ("M30", 'if d != ' '".git")', 'if d not in (".git", "__pycache__"))', "modes", "in a tree that is not a work tree __pycache__"),
    ("M31", "os.walk(root, " "onerror=_walk_failed)", "os.walk(root)", "modes", "a directory that cannot be listed"),
    ("M32", "scan_design=args." "scan_design)", "scan_design=False)", "modes", "--scan-design on the command line"),
    ("M35", "proc.returncode == 0 " "and verdict.group(2)", "verdict.group(2)", "modes", "selftest check: a good verdict line with a failing exit code"),
    ("M36", "and not " "idle\n", "\n", "modes", "selftest check: a group that ran no case"),
    ("M37", "int(verdict.group(1)) >= " "floor", "True", "modes", "selftest check: a verdict line far under the floor"),
    ("M38", "except (OSError, subprocess." "TimeoutExpired)", "except OSError", "modes", "selftest check: a hang"),
    ("M39", "@k0|any@" "s?(?![a-z])", "@k0|any@(?![a-z])", "rules", "PD-20 separators and glued forms line 16"),
    ("M40", "(?<=[a-z])" "@k0|head@", "(?<=[a-z0-9])@k0|head@", "rules", "FP-15 base64 and SRI shapes line 6"),
    ("M41", "(?![A-Za-z0-9" "+/=])", "(?![A-Za-z0-9])", "rules", "FP-15 base64 and SRI shapes line 2"),
    ("M42", "|<[^<>]{1,40}" ">)", ")", "rules", "PD-20 separators and glued forms line 2"),
    ("M43", "`\\\\|-]", "-]", "rules", "PD-20 separators and glued forms line 5"),
    ("M45", "mode = os." "lstat(full).st_mode", "mode = os." "stat(full).st_mode", "rules", "PD-9 symlink cases"),
    ("M48", '"\\uffa0", "\\u2800", ' '"\\u2028")   # besides', '"\\uffa0", "\\u2028")   # besides', "rules", "PD-21 invisible characters line 17"),
    ("M49", "wide = _wide(data, " "(4,))", "wide = None", "rules", "PD-27"),
    ("M50", "return data.decode(" '"utf-32"), None', "return None, None", "rules", "PD-27"),
    ("M44", "_.'" '\\"', "_.", "rules", "PD-20 separators and glued forms line 4"),
    ("M52", "found = scan_" "text(text)", 'found = {} if rel == "CHANGELOG.md" else scan_' "text(text)", "changelog", "PD-16 an entry under an older version heading"),
    ("M53", "LOADER.looks_like_" "a_list(data)", "False", "modes", "a copy of a list is a finding (V1) and the scan exits 1"),
    ("M54", "base == LOADER." "FILE_NAME", "False", "paths", "a file named like the list is a finding (V1)"),
    ("M55", 'classes[0] = word[0]' '.upper()', 'classes[0] = classes[0]', "rules", "FP-7 line 6"),
)


def _run_mutant(tmp, src, loader_src, mutant_row):
    """(mutant id, case, group, CompletedProcess or None, problem text) for one mutant: its source is written, with the loader beside it, and its
    group of the selftest run in a child on the list the parent is on."""
    mid, anchor, repl, group, case = mutant_row
    mutant = _mutate(src, anchor, repl)
    if mutant is None:
        return mid, case, group, None, "the anchor %r is not in the source exactly once" % anchor
    home = os.path.join(tmp, mid.lower())
    os.makedirs(home)
    path = os.path.join(home, "scrub.py")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(mutant)
    with open(os.path.join(home, "_vocab.py"), "w", encoding="utf-8") as fh:
        fh.write(loader_src)
    try:
        proc = subprocess.run([sys.executable, "-B", "-I", path, "--selftest", "--group", group, "--world", WORLD], capture_output=True, text=True,
                              timeout=MUTANT_TIMEOUT_S, env=_clean_env())
    except subprocess.TimeoutExpired:
        return mid, case, group, None, "the mutant's selftest did not end in %d s" % MUTANT_TIMEOUT_S
    return mid, case, group, proc, ""


def _group_mutants(t):
    """Every mutant in a child of its own, MUTANT_JOBS at a time (the children are independent: each has its own folder), judged in table order."""
    with open(os.path.abspath(__file__), encoding="utf-8") as fh:
        src = fh.read()
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "_vocab.py"), encoding="utf-8") as fh:
        loader_src = fh.read()
    tmp = tempfile.mkdtemp(prefix="scrub-mutant-")
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=MUTANT_JOBS) as pool:
            rows = list(pool.map(lambda row: _run_mutant(tmp, src, loader_src, row), MUTANTS))
        for mid, case, group, proc, problem in rows:
            if proc is None:
                t.ok(mid, False, problem)
                continue
            t.ok("%s survived?" % mid, proc.returncode == 1 and ("FAIL " + t.tag + case) in proc.stdout,
                 "the mutant %s was not caught by %s of group %s (rc=%s)" % (mid, case, group, proc.returncode))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _cli_state(argv, **env):
    """(exit code, output) of the command line with NO rule set handed in, so it resolves the local list itself, under an environment in which
    BOTH variables are what the case says (None removes one): a case of the three states never inherits the caller's."""
    changes = {"SDR_VOCABULARY": None, "SDR_RELEASE": None}
    changes.update(env)
    buf = io.StringIO()
    with _env(**changes), contextlib.redirect_stdout(buf):
        rc = main(argv)
    return rc, buf.getvalue()


@contextlib.contextmanager
def _cwd(path):
    saved = os.getcwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(saved)


def _group_states(t):
    """The three states of the local list, in every clone: no case here needs a real name (a file that `load` accepts cannot be made by a test).
    What the scanner says without a list and with a broken one, where the loader looks and where it never looks, the schema check under an
    injected seal, a copy of a list as a finding, and what a failing case may print."""
    L = LOADER
    doc = L.synthetic_document()
    found = re.compile(r"(?m)^scrub: \d+ found")
    with _tree({"a.md": "clean\n", "b.md": "x\n"}) as root, _tree({"list.json": doc, "cut.json": doc[:40], "empty.json": b"{}\n"}, dirs=["adir"]) as junk:
        rc, out = _cli_state(["--root", root])
        last = "scrub: %s: 2 files were not scanned" % L.NOT_RUN
        t.ok("no list: exit 0, and the last line says NOT RUN with the number of files that were not scanned", rc == 0 and out.splitlines()[-1:] == [last], "rc=%s out=%r" % (rc, out))
        t.ok("no list: no line begins `scrub: <digits> found`", not found.search(out), repr(out))
        rc, out = _cli_state(["--root", root, "--summary", "--mode", "warn"])
        t.ok("no list: --summary and --mode warn change nothing of it", rc == 0 and out.splitlines()[-1:] == [last] and not found.search(out), "rc=%s out=%r" % (rc, out))
        rc, out = _cli_state(["--root", root], SDR_RELEASE="1")
        t.ok("no list in a release: exit 1 and the sentence, the last line still NOT RUN", rc == 1 and L.RELEASE_SENTENCE in out and out.splitlines()[-1:] == [last], "rc=%s out=%r" % (rc, out))
        rc, out = _cli_state(["--root", root], SDR_RELEASE="0")
        t.ok("SDR_RELEASE set to anything but 1 is no release", rc == 0 and L.RELEASE_SENTENCE not in out, "rc=%s out=%r" % (rc, out))
        forms = [("a path that does not exist", os.path.join(junk, "none.json"), "does not exist"), ("a directory", os.path.join(junk, "adir"), "not a regular file"),
                 ("cut JSON", os.path.join(junk, "cut.json"), "sealed"), ("an empty object", os.path.join(junk, "empty.json"), "sealed"),
                 ("a well-formed list that is not the sealed one", os.path.join(junk, "list.json"), "sealed"), ("a relative path", "list.json", "absolute path"),
                 ("an empty value", "", "absolute path")]
        try:
            os.symlink(os.path.join(junk, "list.json"), os.path.join(junk, "link.json"))
            forms.append(("a symbolic link", os.path.join(junk, "link.json"), "symbolic link"))
        except OSError as exc:
            t.skip("states: a symbolic link as the list", "this platform cannot create a symbolic link: %s" % exc)
        if hasattr(os, "mkfifo"):
            os.mkfifo(os.path.join(junk, "fifo.json"))
            forms.append(("a FIFO (never opened: a read of one waits for ever)", os.path.join(junk, "fifo.json"), "not a regular file"))
        for label, value, word in forms:
            for release in (None, "1"):
                rc, out = _cli_state(["--root", root], SDR_VOCABULARY=value, SDR_RELEASE=release)
                t.ok("a broken list (%s)%s: exit 2, says why, never `found`, never NOT RUN" % (label, " in a release" if release else ""),
                     rc == 2 and word in out and "scrub: cannot judge: the local vocabulary could not be judged" in out and not found.search(out) and L.NOT_RUN not in out
                     and out.splitlines()[-1:] == ["scrub: NOT JUDGED (the local vocabulary is broken): 2 files were not scanned"], "rc=%s out=%r" % (rc, out))
        with _env(SDR_VOCABULARY=os.path.join(junk, "list.json"), SDR_RELEASE=None):
            t.ok("the loader's own answer for a list that is not the sealed one is broken, never present", L.state(root)[0] == L.BROKEN, str(L.state(root)))
    # the schema check, in process, under an injected seal (the seal is what refuses every file of the cases above)
    seal = lambda data: hashlib.sha256(data).hexdigest()   # noqa: E731
    good = L.parse(doc, seal(doc))
    t.ok("a well-formed file under an injected seal is read: its components are the synthetic ones", good.components == L.synthetic().components and good.lists == L.synthetic().lists,
         "the parsed file differs from the list it was written from")

    def refused(data, own_seal=True):
        try:
            L.parse(data, seal(data) if own_seal else None)
        except L.Broken:
            return True
        return False
    t.ok("the same well-formed file with no injected seal is refused: it is not the sealed one", refused(doc, own_seal=False), "a file of invented tokens was accepted as the list")

    def changed(edit):
        body = json.loads(doc.decode("ascii"))
        edit(body)
        return json.dumps(body).encode("ascii")
    shapes = [("another version", lambda b: b.update(version=2)), ("a version that is `true`", lambda b: b.update(version=True)), ("another schema", lambda b: b.update(schema="x")),
              ("a component missing", lambda b: b["components"].pop("k4")), ("a component that is empty", lambda b: b["components"].update(k4="")),
              ("a list missing", lambda b: b["lists"].pop("wider")), ("a list that is empty", lambda b: b["lists"].update(helper=[])),
              ("an entry that is a number", lambda b: b["lists"]["residue"].append(7)), ("a name missing", lambda b: b["names"].pop("oldFlag")),
              ("no patterns", lambda b: b.pop("patterns")), ("a pattern table that is empty", lambda b: b["patterns"].update(residueExtra={})),
              ("lists that is a list", lambda b: b.update(lists=[]))]
    for label, edit in shapes:
        t.ok("the schema check refuses %s under the file's own seal" % label, refused(changed(edit)), "accepted")
    for label, data in (("a JSON list", b"[]\n"), ("text that is not JSON", b"not json\n"), ("bytes that are not UTF-8", b"\xff\xfe{}")):
        t.ok("the schema check refuses %s under its own seal" % label, refused(data), "accepted")
    # where the loader looks, and where it never looks: no git is started, nothing above the root is read
    with _tree() as top:
        def put(rel, text=""):
            path = os.path.join(top, *rel.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
            return path

        def gitdir(rel, listed=True):
            put(rel + "/HEAD", "ref: refs/heads/main\n")
            return put(rel + "/sdr/" + L.FILE_NAME, "x\n") if listed else None
        at = lambda rel: os.path.join(top, *rel.split("/"))   # noqa: E731
        listed = gitdir("plain/.git")
        t.ok("a root with a .git directory: the list is looked for in it", L.locate(at("plain"), {}) == (L.PRESENT, listed, ""), str(L.locate(at("plain"), {})[0]))
        gitdir("bare/.git", listed=False)
        t.ok("a work tree with nothing at the default place has no list", L.locate(at("bare"), {})[0] == L.ABSENT, str(L.locate(at("bare"), {})[0]))
        put("plain/sub/x.txt")
        t.ok("a folder inside a work tree is not a work tree: the loader never walks up", L.locate(at("plain/sub"), {})[0] == L.ABSENT, str(L.locate(at("plain/sub"), {})[0]))
        rel_list = gitdir("rel/proj/gd")
        put("rel/proj/.git", "gitdir: gd\n")
        gitdir("rel/decoy/gd")
        with _cwd(at("rel/decoy")):
            got = L.locate(at("rel/proj"), {})
        t.ok("a relative `gitdir:` is resolved against the root that holds the .git file, never the process's directory (a decoy stands there)", got == (L.PRESENT, rel_list, ""), got[0])
        shared = gitdir("wt/shared.git")
        put("wt/shared.git/worktrees/w/HEAD", "x\n")
        put("wt/shared.git/worktrees/w/commondir", "../..\n")
        put("wt/tree/.git", "gitdir: %s\n" % at("wt/shared.git/worktrees/w"))
        gitdir("wt/shared.git/worktrees/w/decoy")
        with _cwd(at("wt/shared.git/worktrees/w/decoy")):
            got = L.locate(at("wt/tree"), {})
        t.ok("a linked work tree: the `commondir` of its git directory is followed, relative to that directory, to the shared one", got == (L.PRESENT, shared, ""), got[0])
        common = gitdir("cd/common.git")
        put("cd/tree/.git/HEAD", "x\n")
        put("cd/tree/.git/commondir", "../../common.git\n")
        t.ok("a .git DIRECTORY that has a `commondir` is followed too", L.locate(at("cd/tree"), {}) == (L.PRESENT, common, ""), L.locate(at("cd/tree"), {})[0])
        put("nohead/.git/sdr/" + L.FILE_NAME, "x\n")
        t.ok("a .git that holds no HEAD is broken, never `no list`", L.locate(at("nohead"), {})[0] == L.BROKEN, L.locate(at("nohead"), {})[0])
        gitdir("notdir/.git", listed=False)
        put("notdir/.git/sdr", "x\n")
        t.ok("a folder of the list that is not a directory is broken, never `no list` (a regular file stands here for a folder that cannot be entered, which root cannot make)",
             L.locate(at("notdir"), {})[0] == L.BROKEN, L.locate(at("notdir"), {})[0])
        put("nowhere/.git", "gitdir: /nonexistent-scrub-selftest\n")
        t.ok("a `gitdir:` that points nowhere is broken", L.locate(at("nowhere"), {})[0] == L.BROKEN, L.locate(at("nowhere"), {})[0])
        put("odd/.git", "not a pointer\n")
        t.ok("a .git file that names no git directory is broken", L.locate(at("odd"), {})[0] == L.BROKEN, L.locate(at("odd"), {})[0])
        try:
            os.makedirs(at("lnk"))
            os.symlink(at("plain/.git"), at("lnk/.git"))
            t.ok("a .git that is a symbolic link is broken: it is never followed, whatever it points at", L.locate(at("lnk"), {})[0] == L.BROKEN, L.locate(at("lnk"), {})[0])
            gitdir("sl/.git", listed=False)
            os.symlink(at("plain/.git/sdr"), at("sl/.git/sdr"))
            t.ok("a symbolic link at the folder that holds the list is broken", L.locate(at("sl"), {})[0] == L.BROKEN, L.locate(at("sl"), {})[0])
        except OSError as exc:
            t.skip("states: links in the lookup", "this platform cannot create a symbolic link: %s" % exc)
        t.ok("the variable wins over the default place, and a variable that names nothing is broken, never `no list`",
             L.locate(at("plain"), {L.ENV: at("bare/.git/HEAD")})[:2] == (L.PRESENT, at("bare/.git/HEAD")) and L.locate(at("bare"), {L.ENV: at("none")})[0] == L.BROKEN, "the variable was not first")
        with _env(GIT_DIR=at("plain/.git"), GIT_WORK_TREE=at("plain"), GIT_COMMON_DIR=at("plain/.git"), SDR_VOCABULARY=None):
            t.ok("git's own variables pointing at another repository change no answer", L.locate(at("bare"))[0] == L.ABSENT and L.locate(at("plain/sub"))[0] == L.ABSENT, "a GIT_ variable was read")
        own = L.locate(L.own_root(), {})
        with _cwd(at("plain")):
            t.ok("started from the top of another repository that has something at its default place, the answer for this script's own repository does not change",
                 L.locate(L.own_root(), {}) == own, "the working directory was read")
            rc, out = _cli_state(["--root", at("plain/sub")])
            t.ok("...and a scan is judged by the tree it was given, not by the directory it was started in", rc == 0 and L.NOT_RUN in out.splitlines()[-1], "rc=%s out=%r" % (rc, out))
    # a copy of a list is a finding (V1), whatever list the scan runs on: by its schema, by its name
    with _use(RuleSet(L.synthetic().components)):
        with _tree({"docs/copy.json": doc, "x/" + L.FILE_NAME: "clean\n", "docs/other.json": b'{"schema": "something-else"}\n', "docs/talk.md": "the word %s in prose\n" % L.SCHEMA}) as root:
            res = scan_tree(root)
            t.ok("a file that is a JSON object of the list's schema is a finding (V1), and so is a file named like the list; a JSON file of another schema and a mention of the schema's name are not",
                 [(p, ids) for p, _n, ids, _x in res.lines] == [("docs/copy.json", ["V1"])] and [(p, r) for p, r, _x in res.paths] == [("x/" + L.FILE_NAME, "V1")],
                 "lines %s paths %s" % ([(p, ids) for p, _n, ids, _x in res.lines], [(p, r) for p, r, _x in res.paths]))
            rc, out = _cli(["--root", root, "--summary"])
            t.ok("...and the command line counts both and exits 1", rc == 1 and "V1 2" in out.splitlines(), "rc=%s out=%r" % (rc, out))
    # what a failing case may print: the id of a component, never its value
    sample = L.synthetic().components
    t.ok("the detail of a failed case is shown with every component replaced by its id", _redact("found %s and %s here" % (sample["k0"].upper(), sample["k16"]), sample) == "found <k0> and <k16> here",
         _redact("found %s" % sample["k0"], sample))
    loud = _Cases()
    loud.redact = sample
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        loud.ok("a forced failure", False, "expected W1 on %r" % ("the %s skills" % sample["k0"]))
    t.ok("a forced failure prints the id and not the value", "<k0>" in buf.getvalue() and sample["k0"] not in buf.getvalue(), repr(buf.getvalue()))
    t.ok("SELFTEST_FLOOR_PRESENT is not under 658 and SELFTEST_FLOOR_ABSENT not under 352, what a full run passed in each state when the floors were last derived",
         SELFTEST_FLOOR_PRESENT >= 658 and SELFTEST_FLOOR_ABSENT >= 352, "%s, %s" % (SELFTEST_FLOOR_PRESENT, SELFTEST_FLOOR_ABSENT))


_GROUP_FUNCS = {"rules": _group_rules, "paths": _group_paths, "changelog": _group_changelog, "modes": _group_modes, "mutants": _group_mutants,
                "self": _group_self}


def selftest(group=None, world=None):
    """Every group on the synthetic list, and on the local list where there is one; then the group `states`. Without a local list each group's
    local run is one NOT RUN line and the last line carries their count; in a release that is a refusal. A broken list: exit 2."""
    global RULESET, WORLD, LOCAL
    if LOADER is None:
        print("selftest: cannot judge: the loader scripts/invariants/_vocab.py is missing or does not import")
        return 2
    state, why = LOADER.export(LOADER.own_root())
    if state == LOADER.BROKEN:
        print("selftest: cannot judge: the local vocabulary could not be judged: %s" % why)
        return 2
    t = _Cases()
    worlds = []
    if state == LOADER.PRESENT and world in (None, "local"):
        worlds.append(("local", LOADER.load(LOADER.own_root())))
    if world in (None, "synthetic"):
        worlds.append(("synthetic", LOADER.synthetic()))
    for wname, vocab in worlds:
        RULESET, WORLD, LOCAL = RuleSet(vocab.components), wname, vocab if wname == "local" else None
        t.tag = "" if wname == "local" else "[synthetic] "
        t.redact = vocab.components if wname == "local" else None
        for name in SELFTEST_GROUPS:
            if group in (None, name):
                before = t.passed + len(t.failed)
                _GROUP_FUNCS[name](t)
                print("selftest group %s%s: %d cases" % (name, "" if wname == "local" else " (synthetic)", t.passed + len(t.failed) - before))
    RULESET, WORLD, LOCAL, t.tag, t.redact = None, "local", None, "", None
    missing = 0
    if state == LOADER.ABSENT and world is None:
        for name in SELFTEST_GROUPS:
            if group in (None, name):
                missing += 1
                print(LOADER.not_run_line("group %s on the local vocabulary" % name))
    if group in (None, "states") and world is None:
        before = t.passed + len(t.failed)
        t.guard("the group states", lambda: _group_states(t))
        print("selftest group states: %d cases" % (t.passed + len(t.failed) - before))
    if t.skipped:
        print("selftest: %d cases skipped (a skip is not a pass): %s" % (len(t.skipped), "; ".join(t.skipped)))
    refused = bool(missing) and LOADER.release()
    if refused:
        print("selftest: refused: %s" % LOADER.RELEASE_SENTENCE)
    print("selftest: %d passed, %d failed%s" % (t.passed, len(t.failed), ", %d not run (no local vocabulary)" % missing if missing else ""))
    return 1 if t.failed or refused else 0


if __name__ == "__main__":
    sys.exit(main())
