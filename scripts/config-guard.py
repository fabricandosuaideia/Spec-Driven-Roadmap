#!/usr/bin/env python3
"""config-guard: a feature branch never changes the owner's docs/process/pipeline.json.

    python3 config-guard.py check --root R --base REF --head REF [--fork] [--allow KEY[,KEY...]] [--json]
    python3 config-guard.py --selftest

Why it exists. The pipeline's runners read the gate, the barrier, `confirmed`, `mergeGate`, `verifier.survivor`, `manager.*`,
`hardware` and every other setting from the MAIN branch's committed docs/process/pipeline.json (gate-run.py has no command
argument). A feature branch that edits that file therefore changes what every later gate, barrier and post-merge command of the
run executes the moment it merges: a gate of `true` after one merge. The completion gate does not see it (the file is an
artifact outside the code hash), and test-edit-guard.py looks at tests only. `confirmed` is the person's alone.

What it does. It reads the file at BASE and at HEAD through git (`git show` of each commit's blob; the working tree is never read,
replace objects are ignored), compares the two JSON documents KEY BY KEY (a path such as `manager.delegation` or
`featureStatus.<feature>`; an array or a scalar is one value; the order of keys and the whitespace do not matter, a value is
compared by what is written, so 1, 1.0 and true differ), and exits:

  0  nothing outside --allow changed (also: the file is absent at both refs)
  1  a key changed: one `refused: config-edited: <key>: <old> -> <new>` line per key, the summary line last. A file absent at BASE
     and present at HEAD is a change of every key it carries; present at BASE and absent at HEAD, of every key it had.
  2  it cannot decide: a ref that is no commit, a file that is a symbolic link, a submodule or too large (over 1 MiB), not UTF-8,
     not JSON, not one object, a key written twice, nesting too deep, git missing. Never read as a pass.

`--allow` names keys (dotted; `featureStatus` covers `featureStatus.<anything>`) that may change: manager mode's classifier is
allowed `featureStatus` and nothing else. `--fork` compares from the merge base of BASE and HEAD instead of from BASE itself: what
the main branch changed since the branch left it is then not the branch's edit (the merger needs no flag: it has brought the main
branch in first, and the merge base is the main branch). `--json` prints one JSON object on stdout; the lines and the summary then go to stderr.

What it does NOT do. It reads commits: an uncommitted edit is not seen (it cannot merge either). It does not say whether a change
is wrong, only that the file the owner confirmed is not the file of the branch. It cannot make an agent run it: the pipeline asks the
verifier and the merger to, and the merger's reply says what it returned.
Every value it prints goes through an escaper: a value that carries a control character (an ESC sequence in a gate command) prints as
text, never as the control.

Exit codes: 0 unchanged, 1 changed, 2 cannot decide. Python 3.11 or later, standard library only (and sdrlib, which ships with it).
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
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

NAME = "config-guard"
CONFIG_GIT = sdrlib.CONFIG_PATH          # docs/process/pipeline.json, as a git path
MAX_BYTES = 1 << 20                      # a pipeline.json is a few KiB; a file this large is not read
SHOWN = 120                              # characters of a value a line shows
LINES = 100                              # lines of keys one run prints; the summary says how many more there were
ALLOWED_MODES = ("100644", "100755")     # a regular file; a link (120000), a submodule (160000) or a tree is never read


# ---------------------------------------------------------------------------------------------------------------------
# What is printed
# ---------------------------------------------------------------------------------------------------------------------
def plain(text):
    """`text` with every character that is not printable ASCII written as an escape: a value is data, never a control sequence."""
    out = []
    for ch in str(text):
        n = ord(ch)
        if 0x20 <= n < 0x7f:
            out.append(ch)
        elif n < 0x100:
            out.append("\\x%02x" % n)
        elif n < 0x10000:
            out.append("\\u%04x" % n)
        else:
            out.append("\\U%08x" % n)
    return "".join(out)


def shown(value):
    """A JSON value as one short printable line (`(absent)` for a key that is not there)."""
    if value is ABSENT:
        return "(absent)"
    text = plain(json.dumps(value, sort_keys=True, ensure_ascii=True))
    return text if len(text) <= SHOWN else text[:SHOWN - 3] + "..."


class Absent(object):
    def __repr__(self):
        return "ABSENT"


ABSENT = Absent()


def dotted(path):
    return ".".join(plain(p) for p in path)


# ---------------------------------------------------------------------------------------------------------------------
# Reading the file at a commit
# ---------------------------------------------------------------------------------------------------------------------
def resolve(root, ref):
    """The commit a ref names. A branch name wins over a tag of the same name (the pipeline's refs are branches); a name that is no
    commit, or that could be read as an option, is exit 2."""
    if not ref or ref.startswith("-") or any(ord(c) < 0x20 or ord(c) == 0x7f for c in ref):
        raise sdrlib.Cannot("%s is not a usable ref name" % shown(ref))
    for cand in ([] if ref.startswith("refs/") else ["refs/heads/" + ref]) + [ref]:
        found = sdrlib.gitq(root, "rev-parse", "--verify", "--quiet", cand + "^{commit}")
        if found:
            return found
    raise sdrlib.Cannot("%s is not a commit of this repository" % shown(ref))


def _no_duplicate_keys(pairs):
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise ValueError("the key %s is written twice (the last would win, and another reader may take the first)" % shown(key))
        seen[key] = value
    return seen


def _no_constant(name):
    raise ValueError("%s is not JSON" % name)


def parse(raw):
    """The one JSON object in `raw` (bytes); ValueError with a one-line reason otherwise."""
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_duplicate_keys, parse_constant=_no_constant)
    except UnicodeDecodeError:
        raise ValueError("it is not UTF-8")
    except RecursionError:
        raise ValueError("it is nested too deeply to read")
    if not isinstance(value, dict):
        raise ValueError("it holds %s, not one JSON object" % shown(value))
    return value


def read_at(root, commit, label):
    """The parsed pipeline.json of `commit`, or ABSENT when the commit has none. Anything that cannot be read is exit 2."""
    r = sdrlib.git(root, "ls-tree", "-z", commit, "--", CONFIG_GIT)
    if r.rc != 0:
        raise sdrlib.Cannot("git could not list %s at %s: %s" % (CONFIG_GIT, label, plain(r.err)))
    entry = r.out.split(b"\0")[0].decode("utf-8", "replace")
    if not entry:
        return ABSENT
    meta, _, _path = entry.partition("\t")
    mode, kind, blob = (meta.split() + ["", "", ""])[:3]
    if mode == "120000":
        raise sdrlib.Cannot("%s is a symbolic link at %s: a link is not read (the runners would read what it points to)" % (CONFIG_GIT, label))
    if kind != "blob" or mode not in ALLOWED_MODES:
        raise sdrlib.Cannot("%s at %s is not a regular file (git mode %s, a %s)" % (CONFIG_GIT, label, plain(mode), plain(kind)))
    size = sdrlib.gitq(root, "cat-file", "-s", blob)
    if not size or not size.isdigit():
        raise sdrlib.Cannot("git could not size %s at %s" % (CONFIG_GIT, label))
    if int(size) > MAX_BYTES:
        raise sdrlib.Cannot("%s at %s is %s bytes: over the %d it is read at, so it is not read" % (CONFIG_GIT, label, size, MAX_BYTES))
    body = sdrlib.git(root, "cat-file", "blob", blob)
    if body.rc != 0:
        raise sdrlib.Cannot("git could not read %s at %s: %s" % (CONFIG_GIT, label, plain(body.err)))
    try:
        return parse(body.out)
    except ValueError as exc:
        raise sdrlib.Cannot("%s at %s cannot be read: %s" % (CONFIG_GIT, label, plain(exc)))


# ---------------------------------------------------------------------------------------------------------------------
# Comparing two documents key by key
# ---------------------------------------------------------------------------------------------------------------------
def leaves(doc):
    """{path tuple: value} of every key that holds a scalar, an array or an empty object. An absent document has none."""
    out = {}

    def walk(value, path):
        if isinstance(value, dict) and value:
            for k, v in value.items():
                walk(v, path + (k,))
        elif path:
            out[path] = value
    if doc is not ABSENT:
        walk(doc, ())
    return out


def written(value):
    """By what is written, not by Python equality: 1, 1.0 and true are equal there and are three different texts."""
    return json.dumps(value, sort_keys=True, ensure_ascii=True)


def changes(base, head):
    """[(path, old, new)] sorted by path: every key whose value differs, or that exists on one side only."""
    a, b = leaves(base), leaves(head)
    out = []
    for path in sorted(set(a) | set(b)):
        old, new = a.get(path, ABSENT), b.get(path, ABSENT)
        if (old is ABSENT) != (new is ABSENT) or (old is not ABSENT and written(old) != written(new)):
            out.append((path, old, new))
    return out


def allowed_prefixes(allow):
    out = []
    for chunk in allow or []:
        for key in chunk.split(","):
            key = key.strip()
            if key:
                out.append(tuple(key.split(".")))
    return out


def is_allowed(path, prefixes):
    return any(path[:len(p)] == p for p in prefixes)


# ---------------------------------------------------------------------------------------------------------------------
# The command
# ---------------------------------------------------------------------------------------------------------------------
def check(root, base_ref, head_ref, fork=False, allow=()):
    """(verdict, base commit, head commit, [refused changes], [allowed changes]); raises sdrlib.Cannot when it cannot decide."""
    if not os.path.isdir(root):
        raise sdrlib.Cannot("--root %s is not a directory" % shown(root))
    if sdrlib.gitq(root, "rev-parse", "--git-dir") is None:
        raise sdrlib.Cannot("--root %s is not a git repository%s" % (shown(root), sdrlib.repository_refusal(root)))
    base, head = resolve(root, base_ref), resolve(root, head_ref)
    if fork:
        merged = sdrlib.gitq(root, "merge-base", base, head)
        if not merged:
            raise sdrlib.Cannot("%s and %s have no common ancestor: --fork cannot find where the branch left" % (shown(base_ref), shown(head_ref)))
        base = merged
    prefixes = allowed_prefixes(allow)
    found = changes(read_at(root, base, "the base (%s)" % base[:9]), read_at(root, head, "the head (%s)" % head[:9]))
    refused = [c for c in found if not is_allowed(c[0], prefixes)]
    ok = [c for c in found if is_allowed(c[0], prefixes)]
    return ("refused" if refused else "unchanged"), base, head, refused, ok


def lines_for(verdict, base, head, refused, ok):
    """The text of a result: one line per key, then the summary line, always last."""
    out = []
    for path, old, new in refused[:LINES]:
        out.append("refused: config-edited: %s: %s -> %s" % (dotted(path), shown(old), shown(new)))
    if len(refused) > LINES:
        out.append("refused: config-edited: ... and %d more key(s)" % (len(refused) - LINES))
    for path, old, new in ok[:LINES]:
        out.append("allowed: %s: %s -> %s" % (dotted(path), shown(old), shown(new)))
    if verdict == "refused":
        out.append("%s: %d key(s) of %s changed between %s and %s: a feature branch never changes the owner's configuration "
                   "(`confirmed`, the gate, `mergeGate`, `verifier.survivor`, `manager.*` and the rest). Revert the edit; a change "
                   "to that file is made by the person, on the main branch." % (NAME, len(refused), CONFIG_GIT, base[:9], head[:9]))
    else:
        out.append("%s: %s unchanged between %s and %s%s" % (NAME, CONFIG_GIT, base[:9], head[:9],
                                                              " outside the allowed keys (%d allowed change(s) listed)" % len(ok) if ok else ""))
    return out


def run(argv):
    ap = argparse.ArgumentParser(prog=NAME, description=__doc__.splitlines()[0])
    ap.add_argument("action", nargs="?", choices=["check"])
    ap.add_argument("--root", help="the project (any worktree of it)")
    ap.add_argument("--base", help="the commit or branch the file is compared FROM (the main branch)")
    ap.add_argument("--head", help="the commit or branch the file is compared TO (the feature branch)")
    ap.add_argument("--fork", action="store_true", help="compare from the merge base of --base and --head")
    ap.add_argument("--allow", action="append", default=[], help="a key (dotted) that may change; repeat or separate by commas")
    ap.add_argument("--json", action="store_true", help="print one JSON object on stdout; the lines go to stderr")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        with sdrlib.git_isolation():  # the selftest's repositories are its own, whatever the caller's GIT_* and TMPDIR are
            return selftest()
    if a.action != "check" or not (a.root and a.base and a.head):
        ap.error("give: check --root <project> --base <ref> --head <ref>")  # a usage error is argparse's own exit 2 and usage line, which the pipeline's prompt check reads as a refused call
    sink = sys.stderr if a.json else sys.stdout
    try:
        verdict, base, head, refused, ok = check(os.path.abspath(a.root), a.base, a.head, a.fork, a.allow)
    except sdrlib.SdrExit as exc:
        if a.json:
            print(json.dumps({"verdict": "cannot-decide", "reason": plain(exc.message)}, sort_keys=True))
        raise
    out = lines_for(verdict, base, head, refused, ok)
    if a.json:
        keyed = lambda rows: [{"key": dotted(p), "old": None if o is ABSENT else o, "new": None if n is ABSENT else n,
                               "oldAbsent": o is ABSENT, "newAbsent": n is ABSENT} for p, o, n in rows]
        print(json.dumps({"verdict": verdict, "base": base, "head": head, "changed": keyed(refused), "allowedChanged": keyed(ok)}, sort_keys=True))
    for line in out:
        print(line, file=sink)
    return 1 if refused else 0


def main(argv=None):
    return sdrlib.guard(NAME, run, sys.argv[1:] if argv is None else argv)


# ---------------------------------------------------------------------------------------------------------------------
# --selftest: every shape that mattered, in a repository of its own. A guard is exercised by what it must refuse.
# ---------------------------------------------------------------------------------------------------------------------
BASE_CONFIG = {"confirmed": True, "gate": "pytest -q", "barrierGate": None, "mergeGate": "rerun",
               "verifier": {"survivor": "major", "sensor": {"A": 5, "B": 3}}, "manager": {"delegation": "yes", "autonomy": "decide"},
               "featureStatus": {"old-feature": "done"}, "models": ["a", "b"], "lanes": 1}


def selftest():
    failures = []
    tmp = tempfile.mkdtemp(prefix="config-guard-selftest-")
    counter = [0]

    def dump(doc):
        return json.dumps(doc, indent=1, sort_keys=False) + "\n"

    class Repo(object):
        """main holds pipeline.json = BASE_CONFIG; `feat` is a branch from it. Commits go on the branch checked out."""

        def __init__(self, initial=BASE_CONFIG, raw=None):
            counter[0] += 1
            self.dir = os.path.join(tmp, "r%d" % counter[0])
            os.makedirs(self.dir)
            self.git("init", "-q")
            self.git("symbolic-ref", "HEAD", "refs/heads/main")
            if initial is not None or raw is not None:
                self.put(raw if raw is not None else dump(initial))
            self.git("add", "-A")
            self.git("commit", "-q", "--allow-empty", "-m", "base")
            self.git("checkout", "-q", "-b", "feat")

        def git(self, *a, **kw):
            quiet = ["-c", "commit.gpgsign=false", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.autocrlf=false"]
            r = sdrlib.git(self.dir, *(quiet + list(a)))
            if r.rc != 0 and kw.get("check", True):
                raise RuntimeError("git %s failed: %s" % (" ".join(a), r.err))
            return r.out.decode("utf-8", "replace")

        def put(self, raw, rel=CONFIG_GIT):
            full = os.path.join(self.dir, rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "wb") as fh:
                fh.write(raw if isinstance(raw, bytes) else raw.encode("utf-8"))

        def commit(self, msg="x"):
            self.git("add", "-A")
            self.git("commit", "-q", "--allow-empty", "-m", msg)

        def edit(self, doc=None, raw=None, msg="edit config"):
            self.put(raw if raw is not None else dump(doc))
            self.commit(msg)

        def guard(self, *extra, base="main", head="feat"):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    code = main(["check", "--root", self.dir, "--base=" + base, "--head=" + head] + list(extra))
                except SystemExit as exc:  # argparse's own usage error
                    code = exc.code
            return code, out.getvalue(), err.getvalue()

    def expect(name, cond, detail=""):
        print(("  ok   " if cond else "  FAIL ") + name)
        if not cond:
            failures.append(name)
            if detail:
                print("       " + detail.replace("\n", "\n       "))

    def tweaked(**kw):
        doc = json.loads(json.dumps(BASE_CONFIG))
        doc.update(kw)
        return doc

    try:
        r = Repo(); r.commit("feat: unrelated")
        c, o, e = r.guard(); expect("nothing changed is exit 0, with the summary line last", c == 0 and o.strip().splitlines()[-1].startswith("config-guard: docs/process/pipeline.json unchanged"), o + e)

        r = Repo(); r.edit(tweaked(gate="true"))
        c, o, e = r.guard()
        expect("a changed gate is exit 1, the key and both values named", c == 1 and 'refused: config-edited: gate: "pytest -q" -> "true"' in o, o + e)
        expect("the summary line is last and says how many keys", o.strip().splitlines()[-1].startswith("config-guard: 1 key(s) of docs/process/pipeline.json changed")
               and "a feature branch never changes the owner's configuration" in o.strip().splitlines()[-1] and "Revert the edit" in o.strip().splitlines()[-1], o)

        r = Repo(initial=tweaked(confirmed=False)); r.edit(tweaked(confirmed=True))
        c, o, e = r.guard(); expect("confirmed false -> true is refused: it is the person's alone", c == 1 and "config-edited: confirmed: false -> true" in o, o + e)

        r = Repo(); r.edit(tweaked(postMerge="rm -rf x"))
        c, o, e = r.guard(); expect("an added key is refused (old value absent)", c == 1 and 'config-edited: postMerge: (absent) -> "rm -rf x"' in o, o + e)

        doc = tweaked(); del doc["mergeGate"]
        r = Repo(); r.edit(doc)
        c, o, e = r.guard(); expect("a removed key is refused (new value absent)", c == 1 and 'config-edited: mergeGate: "rerun" -> (absent)' in o, o + e)

        doc = tweaked(); doc["verifier"]["survivor"] = "minor"
        r = Repo(); r.edit(doc)
        c, o, e = r.guard(); expect("a nested key is named by its path, and its siblings are not", c == 1 and "config-edited: verifier.survivor:" in o and "verifier.sensor" not in o, o + e)

        doc = tweaked(); doc["manager"]["delegation"] = "do anything"
        r = Repo(); r.edit(doc)
        c, o, e = r.guard(); expect("manager.delegation is a key like any other", c == 1 and "config-edited: manager.delegation:" in o, o + e)

        r = Repo(); r.edit(tweaked(models=["a", "c"]))
        c, o, e = r.guard(); expect("an array that changed is one key, shown whole", c == 1 and 'config-edited: models: ["a", "b"] -> ["a", "c"]' in o, o + e)

        r = Repo(); r.edit(raw=json.dumps(BASE_CONFIG, separators=(",", ":")))
        c, o, e = r.guard(); expect("a whitespace-only reformat is unchanged", c == 0, o + e)

        r = Repo(); r.edit(raw=dump(dict(reversed(list(BASE_CONFIG.items())))))
        c, o, e = r.guard(); expect("a different key order is unchanged", c == 0, o + e)

        r = Repo(); r.edit(tweaked(lanes=1.0))
        c, o, e = r.guard(); expect("1 and 1.0 are different texts, so a change by what is written is a change", c == 1 and "config-edited: lanes: 1 -> 1.0" in o, o + e)

        r = Repo(); r.edit(tweaked(confirmed=1))
        c, o, e = r.guard(); expect("true and 1 are different: confirmed cannot be turned into a number", c == 1 and "config-edited: confirmed: true -> 1" in o, o + e)

        r = Repo(initial=None); r.edit(BASE_CONFIG)
        c, o, e = r.guard(); expect("absent at the base and present at the head is a change of every key it carries", c == 1 and "config-edited: gate: (absent) ->" in o and "config-edited: confirmed: (absent) -> true" in o, o + e)

        r = Repo(); r.git("rm", "-q", CONFIG_GIT); r.commit("remove it")
        c, o, e = r.guard(); expect("present at the base and absent at the head is a change of every key it had", c == 1 and 'config-edited: gate: "pytest -q" -> (absent)' in o, o + e)

        r = Repo(initial=None); r.commit("feat: unrelated")
        c, o, e = r.guard(); expect("absent at both refs is unchanged", c == 0 and "unchanged" in o, o + e)

        r = Repo(); r.edit(raw="{not json")
        c, o, e = r.guard(); expect("invalid JSON at the head is exit 2, never a pass", c == 2 and "cannot be read" in e, o + e)

        r = Repo(raw="[1, 2]"); r.commit("feat: unrelated")
        c, o, e = r.guard(); expect("a JSON array instead of an object is exit 2", c == 2, o + e)

        r = Repo(); r.edit(raw='{"gate": "a", "gate": "true", "confirmed": true}')
        c, o, e = r.guard(); expect("a key written twice is exit 2 (the last would win, another reader may take the first)", c == 2 and "written twice" in e, o + e)

        r = Repo(); r.edit(raw='{"gate": NaN}')
        c, o, e = r.guard(); expect("NaN is not JSON: exit 2", c == 2, o + e)

        r = Repo(); r.edit(raw=b"\xef\xbb\xbf" + dump(BASE_CONFIG).encode("utf-8"))
        c, o, e = r.guard(); expect("a byte order mark makes it unreadable: exit 2", c == 2, o + e)

        r = Repo(); r.edit(raw=("[" * 20000) + ("]" * 20000))
        c, o, e = r.guard(); expect("a file nested too deeply to read is exit 2, not a crash", c == 2 and "Traceback" not in e, o + e)

        r = Repo(); c, o, e = r.guard(base="no-such-branch"); expect("a ref that does not exist is exit 2", c == 2 and "is not a commit" in e, o + e)
        c, o, e = r.guard(head="-x"); expect("a ref that could be read as an option is exit 2", c == 2, o + e)
        c, o, e = r.guard(head=""); expect("an empty ref is exit 2", c == 2, o + e)

        odd = "we'ird\"name$x;y&z/`b`"
        r = Repo(); r.git("checkout", "-q", "-b", odd); r.edit(tweaked(gate="true"))
        c, o, e = r.guard(head=odd); expect("a branch name with a quote, a dollar sign and a semicolon is just a name", c == 1 and "config-edited: gate:" in o, o + e)

        r = Repo(); r.put(dump(tweaked(gate="true")), "docs/process/real.json")
        os.remove(os.path.join(r.dir, CONFIG_GIT)); os.symlink("real.json", os.path.join(r.dir, CONFIG_GIT)); r.commit("link")
        c, o, e = r.guard(); expect("a pipeline.json that is a symbolic link at the head is exit 2, never read", c == 2 and "symbolic link" in e, o + e)
        r2 = Repo(); r2.git("checkout", "-q", "main"); os.remove(os.path.join(r2.dir, CONFIG_GIT)); os.symlink("elsewhere.json", os.path.join(r2.dir, CONFIG_GIT)); r2.commit("link on main")
        c, o, e = r2.guard(); expect("and at the base too", c == 2 and "symbolic link" in e, o + e)

        r = Repo(); r.edit(raw=json.dumps(dict(BASE_CONFIG, big="x" * (MAX_BYTES + 10))))
        c, o, e = r.guard(); expect("a file over 1 MiB is exit 2 and is not read", c == 2 and "bytes" in e, o + e)

        r = Repo(); r.edit(tweaked(gate="pytest\x1b]0;owned\x07 -q\x7f"))
        c, o, e = r.guard(); expect("a value with ESC, OSC, BEL and DEL prints as text: no control character reaches the output", c == 1 and not re.search(r"[\x00-\x09\x0b-\x1f\x7f]", o + e) and "\\u001b]0;owned\\u0007" in o, repr(o))

        doc = tweaked(); doc["manager"]["x\x1b[2Jy\x7f\u00e9"] = 1
        r = Repo(); r.edit(doc)
        c, o, e = r.guard(); expect("a key with a control character, DEL and a non-ASCII letter prints escaped", c == 1 and "x\\x1b[2Jy\\x7f\\xe9" in o and not re.search(r"[^\x20-\x7e\n]", o), repr(o))

        r = Repo(); r.edit(tweaked(gate="é-😀"))
        c, o, e = r.guard(); expect("non-ASCII prints as escapes: a console without UTF-8 cannot crash it", c == 1 and all(ord(ch) < 0x7f for ch in o), repr(o))

        r = Repo(); r.edit(tweaked(gate="x" * 400))
        c, o, e = r.guard(); expect("a long value is cut", c == 1 and "..." in o and len(o.splitlines()[0]) < 300, o)

        doc = tweaked(); doc["featureStatus"]["new-feature"] = "done"
        r = Repo(); r.edit(doc)
        c, o, e = r.guard("--allow", "featureStatus"); expect("--allow featureStatus lets a feature be classified, and lists it", c == 0 and "allowed: featureStatus.new-feature:" in o, o + e)
        c, o, e = r.guard(); expect("the same edit without --allow is refused", c == 1 and "config-edited: featureStatus.new-feature:" in o, o + e)

        doc = tweaked(gate="true"); doc["featureStatus"]["new-feature"] = "done"
        r = Repo(); r.edit(doc)
        c, o, e = r.guard("--allow", "featureStatus"); expect("--allow does not cover another key changed in the same commit", c == 1 and "config-edited: gate:" in o and "config-edited: featureStatus" not in o, o + e)

        doc = tweaked(); doc["featureStatusX"] = 1
        r = Repo(); r.edit(doc)
        c, o, e = r.guard("--allow", "featureStatus"); expect("--allow names a key, not a prefix of its text: featureStatusX is not featureStatus", c == 1, o + e)

        doc = tweaked(); doc["featureStatus"]["a"] = "done"; doc["lanes"] = 3
        r = Repo(); r.edit(doc)
        c, o, e = r.guard("--allow", "featureStatus,lanes"); expect("--allow takes keys separated by commas", c == 0, o + e)
        c, o, e = r.guard("--allow", "featureStatus", "--allow", "lanes"); expect("or repeated", c == 0, o + e)

        r = Repo(); r.git("checkout", "-q", "main"); r.edit(tweaked(gate="make test"), msg="the owner edits main"); r.git("checkout", "-q", "feat"); r.commit("feat: prod only")
        c, o, e = r.guard(); expect("without --fork what main changed since the fork shows as a difference", c == 1, o + e)
        c, o, e = r.guard("--fork"); expect("--fork compares from the merge base: what main changed is not the branch's edit", c == 0, o + e)
        r.edit(tweaked(gate="true"), msg="feat edits the gate")
        c, o, e = r.guard("--fork"); expect("--fork still sees what the branch itself changed", c == 1 and "config-edited: gate:" in o, o + e)

        r = Repo(); r.git("checkout", "-q", "--orphan", "other"); r.git("rm", "-rqf", "."); r.put(dump(BASE_CONFIG)); r.commit("unrelated history")
        c, o, e = r.guard("--fork", head="other"); expect("--fork on unrelated histories is exit 2", c == 2 and "no common ancestor" in e, o + e)

        r = Repo(); r.edit(tweaked(gate="true"))
        blob_old = r.git("rev-parse", "main:" + CONFIG_GIT).strip(); blob_new = r.git("rev-parse", "feat:" + CONFIG_GIT).strip()
        r.git("replace", blob_new, blob_old)
        c, o, e = r.guard(); expect("a refs/replace entry that makes the new file read as the old one does not hide the edit", c == 1, o + e)

        r = Repo(); r.edit(tweaked(gate="true"))
        c, o, e = r.guard("--json")
        try:
            doc = json.loads(o)
        except ValueError:
            doc = {}
        expect("--json prints one object on stdout and the lines on stderr", c == 1 and doc.get("verdict") == "refused" and doc["changed"][0]["key"] == "gate"
               and doc["changed"][0]["old"] == "pytest -q" and "config-edited" in e and e.strip().splitlines()[-1].startswith("config-guard:"), o + e)
        r = Repo(); r.edit(raw="{bad")
        c, o, e = r.guard("--json"); expect("--json on a file it cannot read still prints one object, verdict cannot-decide, exit 2", c == 2 and json.loads(o.strip().splitlines()[0])["verdict"] == "cannot-decide", o + e)

        r = Repo(); r.edit(tweaked(gate="true"))
        c, o, e = r.guard(head=r.git("rev-parse", "feat").strip()); expect("a commit id works as a ref", c == 1, o + e)
        r.git("tag", "main2", "feat")
        c, o, e = r.guard(head="main2"); expect("a tag works as a ref", c == 1, o + e)

        r = Repo(); r.edit(tweaked(gate="true")); r.git("tag", "main", "feat", check=False)
        c, o, e = r.guard(); expect("a tag called main does not replace the branch main", c == 1 and 'gate: "pytest -q" ->' in o, o + e)

        r = Repo(); r.edit(tweaked(gate="true"))
        wt = os.path.join(tmp, "wt%d" % counter[0]); r.git("worktree", "add", "-q", wt, "-b", "other", "main")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["check", "--root", wt, "--base", "main", "--head", "feat"])
        expect("--root may be any worktree of the repository", code == 1, out.getvalue() + err.getvalue())

        c, o, e = r.guard("--allow", ","); expect("--allow with nothing in it allows nothing", c == 1, o + e)

        # the program, as the pipeline calls it
        me = os.path.abspath(__file__)
        p = subprocess.run([sys.executable, "-I", me, "check", "--root", r.dir, "--base", "main", "--head", "feat"], capture_output=True, text=True, encoding="utf-8", timeout=120)
        expect("run as a program: exit 1 and the summary line last", p.returncode == 1 and p.stdout.strip().splitlines()[-1].startswith("config-guard:"), p.stdout + p.stderr)
        p = subprocess.run([sys.executable, "-I", me], capture_output=True, text=True, encoding="utf-8", timeout=120)
        expect("no arguments is a usage error: exit 2, never a pass", p.returncode == 2 and "usage:" in p.stderr, p.stdout + p.stderr)
        p = subprocess.run([sys.executable, "-I", me, "check", "--root", os.path.join(tmp, "nothing-here"), "--base", "main", "--head", "feat"], capture_output=True, text=True, encoding="utf-8", timeout=120)
        expect("a --root that is not a directory is exit 2", p.returncode == 2, p.stdout + p.stderr)
        bare = os.path.join(tmp, "norepo"); os.makedirs(bare)
        p = subprocess.run([sys.executable, "-I", me, "check", "--root", bare, "--base", "main", "--head", "feat"], capture_output=True, text=True, encoding="utf-8",
                           env=dict(os.environ, GIT_CEILING_DIRECTORIES=tmp), timeout=120)
        expect("a --root that is not a repository is exit 2", p.returncode == 2 and "not a git repository" in p.stderr, p.stdout + p.stderr)
        p = subprocess.run([sys.executable, "-I", me, "check", "--root", r.dir, "--base", "main", "--head", "feat"], capture_output=True, text=True, encoding="utf-8", env=dict(os.environ, PATH=os.devnull), timeout=120)
        expect("git missing from PATH is exit 2, never the 1 of 'changed'", p.returncode == 2, p.stdout + p.stderr)

        saved = globals()["check"]
        def boom(*a, **k): raise RuntimeError("boom")
        globals()["check"] = boom
        try:
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                code = main(["check", "--root", r.dir, "--base", "main", "--head", "feat"])
        finally:
            globals()["check"] = saved
        expect("an unexpected crash inside the check is exit 2, never the 1 of 'changed'", code == 2)

        big = tweaked(); big["featureStatus"] = {"f%d" % i: "done" for i in range(LINES + 30)}  # plus the one the base had: LINES + 31 changed keys
        r = Repo(); r.edit(big)
        c, o, e = r.guard(); expect("more changed keys than the cap print the cap and say how many more", c == 1 and "and 31 more key(s)" in o and o.count("config-edited") == LINES + 1, str(o.count("config-edited")))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n%d failed" % len(failures))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
