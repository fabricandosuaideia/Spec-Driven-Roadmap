# Layer: maintainer
"""The one loader of the repository's list of retired names. This file holds no name: the list is a local file that is not part of the repository.

Where the list is looked for, in this order: the variable SDR_VOCABULARY (an absolute path that exists; anything else is BROKEN), else the file
`sdr/scrub-vocabulary.json` of the git common directory of a root that IS the top level of a work tree (a root with a `.git` entry: a directory, or a
`gitdir:` file, each with its `commondir` when it has one; a relative path in either is resolved against the directory that holds the file stating it,
never against the process's directory). A root with no `.git` entry and no variable has no list: the loader never walks up and starts no process, git
included. A `.git` entry that is a symbolic link, or that resolves to nothing that holds `HEAD`, is BROKEN, never "no list".

Three states, never confused. PRESENT: the file is a regular file (no symbolic link at the file or at its folder, opened without following one and
without blocking), at most MAX_BYTES, and its bytes hash to SEAL, the one constant below. ABSENT: no variable and nothing at the default place.
BROKEN: everything else (a link, a directory, a FIFO, unreadable, another hash, not JSON, another schema or version, a key missing or of the wrong
type, an empty list or string, a variable that is empty, relative or names nothing). A reason never quotes the file's content.

The file. One JSON object; every string VALUE is stored letter-rotated (keys are in clear), so printing the file shows no name. Keys: `schema`,
`version`, `components` (the ids of COMPONENT_IDS), `lists` (the keys of LIST_KEYS, each a list of strings whose order is part of the schema),
`patterns` (the keys of PATTERN_KEYS, each an object of strings) and `names` (the keys of NAME_KEYS).

The seal. SEAL is the SHA-256 of the file's bytes: a list that was cut, edited or swapped is BROKEN, and so is a file changed between two reads of
one run. To change the list on purpose, its holder edits the file, runs `python3 scripts/invariants/_vocab.py --seal`, puts the printed value in
SEAL and commits; every other worktree of the clone needs that commit before its checks judge again. No test can make a file that `load` accepts
(`parse` takes an injected seal, in process only), so no variable can make a scanner "present" on invented words.

What a consumer gets: `load(root)` (a Vocabulary, or the exception Absent or Broken), `state(root)`, `export(root)` (an entry point calls it once:
when the list is present its absolute path goes into SDR_VOCABULARY, so every child, worker and tree copy reads the same file), `Suite` (the
bookkeeping of a suite's cases that need a name), `synthetic()` (a Vocabulary of invented tokens, in memory, for the tests of a mechanism) and the
helper (`Vocabulary.helper`: WORDS, PATTERN, scan, scan_files). The pattern of the helper uses look-arounds and not `\\b`: `\\b` before a dot-led
token needs a word character in front of it, so a hidden directory named after a backtick, a slash or a space was invisible to it.

    python3 scripts/invariants/_vocab.py state [--root R]     one line: the state and, when broken, why
    python3 scripts/invariants/_vocab.py encoded KEY...       the still-encoded values of `components.<id>`, `lists.<key>`, `names.<key>` as JSON
    python3 scripts/invariants/_vocab.py --seal [PATH]        the SHA-256 of the file (the value SEAL must hold); writes nothing
"""

import codecs
import glob
import hashlib
import json
import os
import re
import stat
import sys

SCHEMA = "sdr-retired-names"
VERSION = 1
ENV = "SDR_VOCABULARY"
RELEASE_ENV = "SDR_RELEASE"
FILE_NAME = "scrub-vocabulary.json"
MAX_BYTES = 1 << 20
SEAL = "21069b059fd895e96536ce5dcf5505e1a70a59bc984bea39109a52f8a0f0680e"
NOT_RUN = "NOT RUN (no local vocabulary)"
RELEASE_SENTENCE = "a release is never cut by a scanner that did not run"
PRESENT, ABSENT, BROKEN = "present", "absent", "broken"
COMPONENT_IDS = tuple("k%d" % i for i in range(20))
LIST_KEYS = ("helper", "residue", "capitalised", "docsExtra", "docsTe5", "wider", "benchmark")
PATTERN_KEYS = ("residueExtra",)
NAME_KEYS = ("oldFlag", "oldFolder", "oldStateFile", "oldSeedStem", "publisherPhrase", "ruleTenOldWording")
_CACHE = {}


class Absent(Exception):
    """No list on this machine for this root."""


class Broken(Exception):
    """Something is at the place of the list and it cannot be judged with."""


def own_root():
    """The repository that holds this file: what an entry point that was given no tree to judge resolves (never the working directory)."""
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def release():
    return os.environ.get(RELEASE_ENV) == "1"


def not_run_line(name):
    return "%s: %s" % (NOT_RUN, name)


def _small_text(path, what):
    """The text of a small regular file that git wrote (never followed as a link, never opened when it is anything else)."""
    try:
        mode = os.lstat(path).st_mode
    except OSError as exc:
        raise Broken("%s cannot be read (%s)" % (what, exc.strerror))
    if not stat.S_ISREG(mode):
        raise Broken("%s is not a regular file" % what)
    try:
        with open(path, "rb") as fh:
            return fh.read(4097).decode("utf-8", "replace")
    except OSError as exc:
        raise Broken("%s cannot be read (%s)" % (what, exc.strerror))


def _common_dir(root):
    """The git common directory of a root that is the top level of a work tree, None for a root with no `.git` entry."""
    dot = os.path.join(root, ".git")
    try:
        mode = os.lstat(dot).st_mode
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise Broken("the .git entry of the root cannot be read (%s)" % exc.strerror)
    if stat.S_ISLNK(mode):
        raise Broken("the .git entry of the root is a symbolic link: it is never followed")
    if stat.S_ISDIR(mode):
        gitdir = dot
    elif stat.S_ISREG(mode):
        text = _small_text(dot, "the .git file of the root")
        if not text.startswith("gitdir:") or len(text) > 4096:
            raise Broken("the .git file of the root does not name a git directory")
        named = text[len("gitdir:"):].split("\n", 1)[0].strip()
        gitdir = os.path.normpath(named if os.path.isabs(named) else os.path.join(root, named))
    else:
        raise Broken("the .git entry of the root is neither a directory nor a file")
    pointer = os.path.join(gitdir, "commondir")
    common = gitdir
    if os.path.lexists(pointer):
        named = _small_text(pointer, "the commondir file of the git directory").strip()
        common = os.path.normpath(named if os.path.isabs(named) else os.path.join(gitdir, named))
    if not os.path.isdir(common) or not os.path.isfile(os.path.join(common, "HEAD")):
        raise Broken("the .git entry of the root does not resolve to a git directory (no HEAD where it points)")
    return common


def locate(root, environ=None):
    """(state, path or None, reason): where the list is for `root`, without reading it. PRESENT here means "something is there"."""
    env = os.environ if environ is None else environ
    if ENV in env:
        path = env[ENV]
        if not path or not os.path.isabs(path):
            return BROKEN, None, "the variable %s is empty or is not an absolute path" % ENV
        if not os.path.lexists(path):
            return BROKEN, path, "the variable %s names a path that does not exist" % ENV
        return PRESENT, path, ""
    try:
        common = _common_dir(os.path.abspath(root))
    except Broken as exc:
        return BROKEN, None, str(exc)
    if common is None:
        return ABSENT, None, ""
    folder = os.path.join(common, "sdr")
    path = os.path.join(folder, FILE_NAME)
    try:   # only "nothing is there" is no list: a folder or a file that cannot be read is BROKEN, with its reason
        mode = os.lstat(folder).st_mode
    except FileNotFoundError:
        return ABSENT, None, ""
    except OSError as exc:
        return BROKEN, path, "the folder that holds the list cannot be read (%s)" % exc.strerror
    if stat.S_ISLNK(mode):
        return BROKEN, path, "the folder that holds the list is a symbolic link"
    if not stat.S_ISDIR(mode):
        return BROKEN, path, "the folder that holds the list is not a directory"
    try:
        os.lstat(path)
    except FileNotFoundError:
        return ABSENT, None, ""
    except OSError as exc:
        return BROKEN, path, "the list cannot be read (%s)" % exc.strerror
    return PRESENT, path, ""


def read_bytes(path):
    """The bytes of the list: a regular file only, never through a link, never a blocking open."""
    try:
        mode = os.lstat(path).st_mode
    except OSError as exc:
        raise Broken("the list cannot be read (%s)" % exc.strerror)
    if stat.S_ISLNK(mode):
        raise Broken("the list is a symbolic link")
    if not stat.S_ISREG(mode):
        raise Broken("the list is not a regular file")
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    except OSError as exc:
        raise Broken("the list cannot be opened (%s)" % exc.strerror)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise Broken("the list is not a regular file")
        if info.st_size > MAX_BYTES:
            raise Broken("the list is larger than %d bytes" % MAX_BYTES)
        chunks = []
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            chunks.append(chunk)
    except OSError as exc:
        raise Broken("the list cannot be read (%s)" % exc.strerror)
    finally:
        os.close(fd)
    return b"".join(chunks)


def _rot(value):
    return codecs.decode(value, "rot13")


def _strings(node, where, need=None):
    """The decoded strings of a JSON list (or of the values of an object with the keys `need`); Broken with the place, never the content."""
    if need is not None:
        if not isinstance(node, dict):
            raise Broken("%s is not an object" % where)
        missing = [k for k in need if k not in node]
        if missing:
            raise Broken("%s lacks the key %s" % (where, ", ".join(missing)))
        items = [node[k] for k in need]
    else:
        if not isinstance(node, list) or not node:
            raise Broken("%s is not a list with entries" % where)
        items = node
    if not all(isinstance(x, str) and x for x in items):
        raise Broken("%s holds an entry that is not a string with text" % where)
    return [_rot(x) for x in items]


def check_schema(body):
    """The decoded parts (components, lists, patterns, names) of a parsed file, or Broken: every key of the schema is required."""
    if not isinstance(body, dict):
        raise Broken("the list is not a JSON object")
    if body.get("schema") != SCHEMA or body.get("version") != VERSION or isinstance(body.get("version"), bool):
        raise Broken("the list is of another schema or version than %s %d" % (SCHEMA, VERSION))
    components = dict(zip(COMPONENT_IDS, _strings(body.get("components"), "components", COMPONENT_IDS)))
    lists_node = body.get("lists")
    if not isinstance(lists_node, dict) or [k for k in LIST_KEYS if k not in lists_node]:
        raise Broken("lists lacks a key of %s" % ", ".join(LIST_KEYS))
    lists = {k: tuple(_strings(lists_node[k], "lists.%s" % k)) for k in LIST_KEYS}
    pat_node = body.get("patterns")
    if not isinstance(pat_node, dict) or [k for k in PATTERN_KEYS if k not in pat_node]:
        raise Broken("patterns lacks a key of %s" % ", ".join(PATTERN_KEYS))
    patterns = {}
    for k in PATTERN_KEYS:
        if not isinstance(pat_node[k], dict) or not pat_node[k]:
            raise Broken("patterns.%s is not an object with entries" % k)
        keys = sorted(pat_node[k])
        patterns[k] = dict(zip(keys, _strings(pat_node[k], "patterns.%s" % k, keys)))
    names = dict(zip(NAME_KEYS, _strings(body.get("names"), "names", NAME_KEYS)))
    return components, lists, patterns, names


def decode(data):
    """A Vocabulary from bytes that passed the seal, or Broken: the schema check."""
    try:
        body = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise Broken("the list is not JSON")
    return Vocabulary(*check_schema(body))


def parse(data, seal=None):
    """A Vocabulary from the bytes of a file, or Broken. `seal` is injected by a test, in process; nothing else can name another seal."""
    if hashlib.sha256(data).hexdigest() != (SEAL if seal is None else seal):
        raise Broken("the list is not the one this tree was sealed with (its hash is not SEAL of scripts/invariants/_vocab.py)")
    return decode(data)


def load(root, environ=None):
    """The Vocabulary for `root`; raises Absent or Broken. One read per path per process."""
    kind, path, why = locate(root, environ)
    if kind == ABSENT:
        raise Absent("no local vocabulary")
    if kind == BROKEN:
        raise Broken(why)
    if path not in _CACHE:
        vocab = parse(read_bytes(path))
        vocab.path = path
        _CACHE[path] = vocab
    return _CACHE[path]


def state(root, environ=None):
    """(state, reason): never raises."""
    try:
        load(root, environ)
    except Absent:
        return ABSENT, ""
    except Broken as exc:
        return BROKEN, str(exc)
    return PRESENT, ""


def export(root):
    """(state, reason) for `root`, resolved once by an entry point; a present list's path is handed to every child through the variable."""
    kind, why = state(root)
    if kind == PRESENT:
        os.environ[ENV] = load(root).path
    return kind, why


def _flex(word):
    """The word as a pattern in which a hyphen and an underscore are the same separator (a hyphenated name written with an
    underscore is the same name)."""
    return "".join("[-_]" if c in "-_" else re.escape(c) for c in word)


class Helper(object):
    """The helper list as its checks use it: WORDS, PATTERN, scan and scan_files."""

    def __init__(self, words):
        self.WORDS = tuple(words)
        _STRICT = r"(?<![A-Za-z0-9_])(?:%s)(?![A-Za-z0-9_])" % "|".join(_flex(w) for w in self.WORDS)
        _PREFIX = r"(?<![A-Za-z0-9_])%s(?![A-Za-z])" % re.escape(self.WORDS[0])  # the first word starts identifiers: `<word>_x`, `<word>2`
        self.PATTERN = re.compile(_STRICT + "|" + _PREFIX, re.IGNORECASE)

    def scan(self, text):
        """[(line number, matched word)] over every line of `text`, fenced or not."""
        return [(n, m.group(0)) for n, line in enumerate(text.splitlines(), 1) for m in self.PATTERN.finditer(line)]

    def scan_files(self, root, globs):
        """(files scanned, [(path, line, word)]) for every file the globs name under root. A file NAME is scanned too (line 0).
        A caller fails a scan that matched no file: an empty scope is not a pass."""
        seen, hits = set(), []
        for g in globs:
            for path in sorted(glob.glob(os.path.join(glob.escape(root), g), recursive=True)):
                if not os.path.isfile(path) or path in seen:
                    continue
                seen.add(path)
                rel = os.path.relpath(path, root).replace(os.sep, "/")
                hits += [(rel, 0, w) for _n, w in self.scan(rel)]
                with open(path, encoding="utf-8", errors="replace") as fh:
                    hits += [(rel, n, w) for n, w in self.scan(fh.read())]
        return len(seen), hits


class Vocabulary(object):
    """The decoded list: components by id, lists by key (tuples, in the file's order), patterns and names by key."""

    def __init__(self, components, lists, patterns, names):
        self.components, self.lists, self.patterns, self.names = components, lists, patterns, names
        self.path = None
        self._helper = None

    def list(self, key):
        return self.lists[key]

    def pattern(self, key):
        return self.patterns[key]

    def name(self, key):
        return self.names[key]

    @property
    def helper(self):
        if self._helper is None:
            self._helper = Helper(self.lists["helper"])
        return self._helper

    def where(self, value):
        """The place of a decoded value (`lists.residue[3]`, `components.k4`, `names.oldFlag`): what a message shows instead of the value."""
        for k, v in self.components.items():
            if v == value:
                return "components.%s" % k
        for k, entries in self.lists.items():
            if value in entries:
                return "lists.%s[%d]" % (k, entries.index(value))
        for k, v in self.names.items():
            if v == value:
                return "names.%s" % k
        return "a value built from the list"


def scan(text, root=None):
    """The helper's scan with the list of `root` (default: the repository that holds this file). Raises Absent or Broken."""
    return load(own_root() if root is None else root).helper.scan(text)


def scan_files(root, globs):
    return load(root).helper.scan_files(root, globs)


# The synthetic list: invented tokens of the same shapes as the real ones (a three-letter short name, hyphenated names, a dot-led name, a name with
# an extension, a flag), for the tests of a mechanism. It is built in memory, has no file and no hash, and `load` never returns it.
_SYN_COMPONENTS = ("zqv", "zorv", "blenks", "quib", "mufflinger", "plorn", "twaffs", "glims", "vronk", "skandle", "drellify", "ombrage", "pliffs",
                   "skandlation", "troob", "narp", "quorven", "nol", "yaur", "zpx")
_SYN_HELPER = ("zqv", "zyklib", "zykl-gort", "zykl-prev", "zykl-lunt", "Zykl-Stap", "frozzen-kazes", ".glims", "VRONK.md", "zorv-blenks", "skandle_vronk")
_SYN_RESIDUE = ("zqv", "zorv-blenks", "zyklib", "zykl-gort", "zykl-prev", "zykl-lunt", "Zykl-Stap", "frozzen-kazes", ".glims", "VRONK.md", "skandle_vronk",
                "skandle_verifikat", "nol-yaur-mufflinger", "plorn-twaffs", "--quandiff", "replace_quandiff", "QUANDIFF_NAMED")
_SYN_EXTRA = {"seed-phase.md": "## Quandiff|quandiff-zeed", "handover-prompt.md": "glorbstream snill", "required-cases.json": "quandiff-zeed|loop-zqv",
              "protected-clauses.json": "quandiff-zeed|loop-zqv"}
_SYN_NAMES = ("--quandiff", ".glims", ".glims/VRONK.md", "quandiff-zeed", "zorv blenk", "glorbstream snill")


def synthetic():
    lists = {"helper": _SYN_HELPER, "residue": _SYN_RESIDUE, "capitalised": ("Quorble",), "docsExtra": ("glorbstream snill", "zpx"),
             "docsTe5": ("zqv", "loop-zqv"), "wider": ("zyklib", "zpx"), "benchmark": ("zqv", "zorv-blenk")}
    return Vocabulary(dict(zip(COMPONENT_IDS, _SYN_COMPONENTS)), lists, {"residueExtra": dict(_SYN_EXTRA)}, dict(zip(NAME_KEYS, _SYN_NAMES)))


def synthetic_document():
    """The bytes of a FILE of the synthetic list (what a copy of a list looks like to the scanner; `load` refuses it: it is not the sealed one)."""
    v = synthetic()
    enc = lambda s: codecs.encode(s, "rot13")   # noqa: E731
    body = {"schema": SCHEMA, "version": VERSION, "components": {k: enc(x) for k, x in v.components.items()},
            "lists": {k: [enc(x) for x in xs] for k, xs in v.lists.items()},
            "patterns": {k: {n: enc(p) for n, p in ps.items()} for k, ps in v.patterns.items()}, "names": {k: enc(x) for k, x in v.names.items()}}
    return (json.dumps(body, indent=1, sort_keys=True) + "\n").encode("ascii")


def looks_like_a_list(data):
    """True for bytes that are a copy of a list: the sealed bytes themselves, or a JSON object whose `schema` is this one."""
    if hashlib.sha256(data).hexdigest() == SEAL:
        return True
    if SCHEMA.encode("ascii") not in data:
        return False
    try:
        body = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return False
    return isinstance(body, dict) and body.get("schema") == SCHEMA


class Suite(object):
    """What a suite with cases that need a name uses. The state is resolved once, for the repository that holds the suite (never the working
    directory), and exported to the suite's children. `need(name)` gives the Vocabulary, or None after printing the case's NOT RUN line; `close()`
    prints the count line that stands just before the suite's own, unchanged, last line, and returns 1 when a release must be refused."""

    def __init__(self, root=None, out=None):
        self.out = out or (lambda line: print(line))
        self.root = own_root() if root is None else root
        self.state, self.why = export(self.root)
        self.vocab = load(self.root) if self.state == PRESENT else None
        self.items = []

    def need(self, name):
        if self.state == BROKEN:
            raise Broken(self.why)
        if self.vocab is None:
            self.items.append(name)
            self.out("  " + not_run_line(name))
        return self.vocab

    def close(self):
        if not self.items:
            return 0
        self.out("%s: %d cases" % (NOT_RUN, len(self.items)))
        if release():
            self.out("refused: %s" % RELEASE_SENTENCE)
            return 1
        return 0


def _lookup(vocab, key):
    kind, _dot, name = key.partition(".")
    table = {"components": vocab.components, "lists": vocab.lists, "names": vocab.names}.get(kind)
    if table is None or name not in table:
        raise KeyError(key)
    value = table[name]
    enc = lambda s: codecs.encode(s, "rot13")   # noqa: E731
    return enc(value) if isinstance(value, str) else [enc(x) for x in value]


def main(argv):
    if argv[:1] == ["--seal"] and len(argv) <= 2:
        path = argv[1] if len(argv) == 2 else locate(own_root())[1]
        if not path:
            print("_vocab: no list to seal (none at the default place, no %s)" % ENV, file=sys.stderr)
            return 2
        try:
            print(hashlib.sha256(read_bytes(path)).hexdigest())
        except Broken as exc:
            print("_vocab: %s" % exc, file=sys.stderr)
            return 2
        return 0
    if argv[:1] == ["state"] and (len(argv) == 1 or (len(argv) == 3 and argv[1] == "--root")):
        kind, why = state(argv[2] if len(argv) == 3 else own_root())
        print("vocabulary: %s%s" % (kind, ": " + why if why else ""))
        return 2 if kind == BROKEN else 0
    if argv[:1] == ["encoded"] and len(argv) > 1:
        kind, why = state(own_root())
        out = {"state": kind}
        if kind == BROKEN:
            out["why"] = why
        if kind == PRESENT:
            try:
                out["values"] = {k: _lookup(load(own_root()), k) for k in argv[1:]}
            except KeyError as exc:
                print("_vocab: no such key: %s" % exc, file=sys.stderr)
                return 2
        print(json.dumps(out, sort_keys=True))
        return 2 if kind == BROKEN else 0
    print("usage: _vocab.py state [--root R] | encoded KEY... | --seal [PATH]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
