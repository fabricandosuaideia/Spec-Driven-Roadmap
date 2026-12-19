#!/usr/bin/env python3
# Layer: maintainer
"""Verify the clause files of scripts/clauses/ against the files they were applied to. A maintainer tool kept after every clause was
applied: scripts/invariants/approved_text.py reads the R27 and R36 clause texts, so the files stay.

    check-clauses.py --verify [--ref REF] [--root R] [--dir D]
    check-clauses.py --compare [--ref REF] [--root R] [--dir D] [--propose]
    check-clauses.py --selftest

A clause file `<ID>-<name>.md` has six parts, each under a level-3 heading: Purpose, Insertion points, Words, Calls, Behaviour for lane P,
Limits. `--verify` checks, for every clause: each anchor (a fenced block tagged `clause-anchor`: a line `target: <path>`, a line `---`, then
the exact text) occurs EXACTLY once in `git show REF:<path>` (REF defaults to the working tree of --root); every `Calls` line names a script
of <root>/scripts and a subcommand and flags that the script's argparse parser declares (the script is imported and its parser inspected);
every flag of a `Calls` line (`--long`, `-s`, `--long=<value>`) is declared; every script a non-empty `Calls` names also occurs in the `clause-text`
blocks; a `clause-text-js` block (words that go into a JS template literal) holds no raw backtick, every one is written `\\``; the file holds none of the removed vocabulary (the helper list of the local list of retired names: without that list `--verify` cannot judge and exits 2, and the self-test, whose every case runs `--verify`, is one NOT RUN item; the one
definition of scripts/invariants/_vocab.py) and no 8-word run of a protected sentence of roadmap-pipeline.js; the `Behaviour for lane P`
table has at least one row. A clause file it cannot parse is broken, never skipped.

`--compare` is the check for the MERGED tree (after the lane that owns the target files applied the clauses; `--verify --ref main` reads the files before it). The words of a
clause are copied into other files, where a later edit can move one side and not the other. For every `clause-text` and `clause-text-js` block (counted from 1 in the
clause file) a line of `copies.tsv` in the clause directory declares what the shipped copy is, in one of three modes: `equal` (the block, whitespace collapsed and a
JS-escaped backtick read as a backtick, occurs exactly once in the target), `edited` (an INTENDED difference: the shipped region, found from the phrase `from` to the phrase
`to`, differs from the block; the declaration pins the sha-256 of BOTH normalised texts, so any later edit of either side makes it stale and says so) or `not-copied` (no
verbatim copy exists: the words became prose, a template that code fills, or a function; only the block is pinned). A block with no line, a line for a block that does not
exist, an `equal` copy that is not equal and a stale pin are broken. `--propose` prints the lines the current tree would be declared with (the mode is a person's decision: it
prints `equal` where the text is equal and otherwise `edited` with the located region, or `not-copied`), and changes nothing.

Exit codes: 0 every clause verified, 1 a clause is broken, 2 something could not be checked (a ref that does not exist, no clause file,
a file the verifier needs is missing). The last line is `check-clauses: verify <c> clauses, <a> anchors found exactly once, <b> broken,
<n> not executed`.
"""

import argparse
import glob
import hashlib
import importlib.util
import inspect
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
NAME = "check-clauses"
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))

# sdrlib, loaded by path (this script is not one of its importers): the git isolation, and nothing else.
import importlib.util as _ilu
sys.dont_write_bytecode = True  # the library is loaded for its helper; no .pyc beside it
_sdrlib_spec = _ilu.spec_from_file_location("sdrlib", os.path.join(os.path.dirname(HERE), "sdrlib.py"))
try:
    sdrlib = _ilu.module_from_spec(_sdrlib_spec)
    _sdrlib_spec.loader.exec_module(sdrlib)
except Exception as _exc:  # a missing or broken library is "could not run" (exit 2), never a traceback with the exit 1 that elsewhere means a finding
    sys.stderr.write("cannot import sdrlib: %s\n" % _exc)
    sys.exit(2)
PARTS = ("Purpose", "Insertion points", "Words", "Calls", "Behaviour for lane P", "Limits")
PROTECTED_FILE = "scripts/roadmap-pipeline.js"
PROTECTED_CONSTS = ("REVOKED_RULE", "REPAIR_TESTS", "REVOKED_CHECK", "TEST_CONFLICT")
SHINGLE = 8                                 # words of a protected sentence that make a quotation
TEXT_INFOS = ("clause-text", "clause-text-js")   # the second goes into a JS template literal: its backticks are escaped
FENCE_OPEN = re.compile(r"^(`{3,}|~{3,})\s*(\S*)\s*$")
HEADING = re.compile(r"^###\s+(.+?)\s*$")
CLAUSE_GLOB = "R[0-9]*-*.md"
COPIES_FILE = "copies.tsv"
COPY_MODES = ("equal", "edited", "not-copied")
PROPOSE_TARGETS = ("scripts/roadmap-pipeline.js", "scripts/manager-pipeline.js", "references/handover-prompt.md", "references/manager-mode.md")  # where `--propose` looks for a copy


class NotExecuted(Exception):
    """Something the verifier needs is missing: the result is `not executed`, never a pass."""


class Captured(Exception):
    def __init__(self, parser):
        Exception.__init__(self, "parser captured")
        self.parser = parser


# ---------------------------------------------------------------------------
# Reading a clause file
# ---------------------------------------------------------------------------

def parse_clause(text):
    """-> (sections {heading: [lines outside fences]}, blocks [(info, [lines])]) or raises ValueError (cannot be parsed)."""
    sections, blocks, cur, fence = {}, [], None, None
    for ln in text.split("\n"):
        if fence:
            marker, info, body = fence
            if re.fullmatch(r"%s{%d,}\s*" % (re.escape(marker[0]), len(marker)), ln.strip()):
                blocks.append((info, body))
                fence = None
            else:
                body.append(ln)
            continue
        m = FENCE_OPEN.match(ln)
        if m:
            fence = (m.group(1), m.group(2), [])
            continue
        h = HEADING.match(ln)
        if h:
            cur = h.group(1)
            sections.setdefault(cur, [])
            continue
        if cur is not None:
            sections[cur].append(ln)
    if fence:
        raise ValueError("a fenced block is never closed")
    return sections, blocks


def split_anchor(body):
    """-> (target, anchor text). ValueError when the block has no `target:` line or no `---` line."""
    lines = body.split("\n")
    if not lines or not lines[0].startswith("target:") or not lines[0][7:].strip():
        raise ValueError("an anchor block must start with `target: <path>`")
    try:
        cut = lines.index("---", 1)
    except ValueError:
        raise ValueError("an anchor block needs a line `---` between `target:` and the anchor text")
    anchor = "\n".join(lines[cut + 1:])
    if not anchor.strip():
        raise ValueError("an anchor block holds no anchor text")
    return lines[0][7:].strip(), anchor


def calls_of(lines):
    """[the Calls lines as token lists]; [] means `none`."""
    out = []
    for ln in lines:
        s = ln.strip().lstrip("-*").strip().strip("`").strip()
        if not s:
            continue
        if s.lower().rstrip(".") == "none":
            continue
        out.append(s.split())
    return out


# ---------------------------------------------------------------------------
# Reading the target files and the scripts
# ---------------------------------------------------------------------------

def git(root, *args):
    p = subprocess.run(["git", "-C", root] + list(args), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


class Source(object):
    """The text of a repository file at REF, or in the working tree of root when REF is None. Cached."""

    def __init__(self, root, ref):
        self.root, self.ref, self.cache = root, ref, {}
        if ref is not None and git(root, "rev-parse", "--verify", "--quiet", "%s^{commit}" % ref)[0] != 0:
            raise NotExecuted("the ref %r does not exist in %s" % (ref, root))

    def read(self, path):
        """The text, or None when the file does not exist there."""
        if path not in self.cache:
            if self.ref is None:
                p = os.path.join(self.root, path)
                try:
                    with open(p, encoding="utf-8") as fh:
                        self.cache[path] = fh.read()
                except (OSError, UnicodeDecodeError):
                    self.cache[path] = None
            else:
                rc, out, _ = git(self.root, "show", "%s:%s" % (self.ref, path))
                self.cache[path] = out if rc == 0 else None
        return self.cache[path]


def load_script(root, name):
    path = os.path.join(root, "scripts", name)
    if not os.path.isfile(path):
        raise ValueError("%s is not a script of scripts/" % name)
    spec = importlib.util.spec_from_file_location("clause_check_%s" % re.sub(r"\W", "_", name), path)
    mod = importlib.util.module_from_spec(spec)
    saved = list(sys.path)
    try:
        spec.loader.exec_module(mod)
    except SystemExit:
        raise ValueError("%s exits while it is imported" % name)
    except Exception as exc:
        raise ValueError("%s cannot be imported: %s: %s" % (name, type(exc).__name__, exc))
    finally:
        sys.path[:] = saved
    return mod


def parser_of(mod, name):
    """The script's argparse parser: its `build_parser()`, else the one its `main([])` builds (parse_args is intercepted)."""
    import argparse as ap
    if callable(getattr(mod, "build_parser", None)):
        return mod.build_parser()
    real = (ap.ArgumentParser.parse_args, ap.ArgumentParser.parse_known_args)

    def grab(self, *a, **k):
        raise Captured(self)
    ap.ArgumentParser.parse_args = grab
    ap.ArgumentParser.parse_known_args = grab
    saved_argv = list(sys.argv)
    try:
        main = getattr(mod, "main", None)
        if not callable(main):
            raise ValueError("%s: it has no main() whose parser can be read" % name)
        try:
            takes_args = bool(inspect.signature(main).parameters)
        except (TypeError, ValueError):
            takes_args = True
        if takes_args:
            main([])
        else:  # a main() that reads sys.argv itself: it is called as `<script>` with no arguments, its parser intercepted the same way
            sys.argv = [name]
            main()
    except Captured as c:
        return c.parser
    except SystemExit:
        pass
    except Exception as exc:
        raise ValueError("%s: its parser could not be read: %s: %s" % (name, type(exc).__name__, exc))
    finally:
        ap.ArgumentParser.parse_args, ap.ArgumentParser.parse_known_args = real
        sys.argv = saved_argv
    raise ValueError("%s: no argparse parser was built by main()" % name)


def surface(parser):
    """-> (subcommands {name: set of flags or None for `the parser's own`}, flags of the parser)"""
    flags = {o for a in parser._actions for o in a.option_strings}
    subs = {}
    for a in parser._actions:
        if isinstance(a, argparse._SubParsersAction):
            for n, sp in a.choices.items():
                subs[n] = {o for x in sp._actions for o in x.option_strings}
        elif not a.option_strings and a.choices:
            for n in a.choices:
                subs[str(n)] = None
    return subs, flags


def check_call(root, tokens, cache):
    """Problems of one Calls line: [text]."""
    script = tokens[0]
    if not script.endswith(".py"):
        return ["Calls line %r does not start with a script name" % " ".join(tokens)]
    try:
        if script not in cache:
            mod = load_script(root, script)
            cache[script] = surface(parser_of(mod, script))
        subs, flags = cache[script]
    except ValueError as exc:
        return [str(exc)]
    probs, rest, sub = [], tokens[1:], None
    if rest and not rest[0].startswith("-"):
        sub = rest[0]
        rest = rest[1:]
        if sub not in subs:
            probs.append("%s has no subcommand %r (it has: %s)" % (script, sub, ", ".join(sorted(subs)) or "none"))
    allowed = set(flags)
    if sub in subs and subs[sub] is not None:
        allowed |= subs[sub]
    for tok in rest:
        if tok.startswith("-") and len(tok) > 1 and tok != "--":
            flag = tok.split("=", 1)[0]
            if flag not in allowed:
                probs.append("%s%s declares no flag %s" % (script, " " + sub if sub else "", flag))
    return probs


def raw_backtick(text):
    """The 1-based line of the first backtick that no backslash escapes (an even number of backslashes before it), or None."""
    line = 1
    for i, ch in enumerate(text):
        if ch == "\n":
            line += 1
        elif ch == "`":
            k = i
            while k > 0 and text[k - 1] == "\\":
                k -= 1
            if (i - k) % 2 == 0:
                return line
    return None


def words_of(text):
    text = re.sub(r"\$\{[^}]*\}", " ", text.lower())
    return re.findall(r"[a-z0-9]+(?:[-'][a-z0-9]+)*", text)


def shingles(words):
    return {" ".join(words[i:i + SHINGLE]) for i in range(max(0, len(words) - SHINGLE + 1))}


def template_text(js, start):
    """The words of the JS template literal whose opening backtick is js[start]: its text and the text of every template nested inside a
    `${ ... }` expression, however deep. The code of an expression is not text. -> the text (an unclosed literal raises ValueError)."""
    out, i, n = [], start + 1, len(js)
    stack = ["T"]                       # "T" inside template text, a number inside an expression (its open-brace depth)
    while i < n and stack:
        c = js[i]
        top = stack[-1]
        if top == "T":
            if c == "\\":
                out.append(js[i + 1:i + 2])
                i += 2
                continue
            if c == "`":
                stack.pop()
            elif c == "$" and js[i + 1:i + 2] == "{":
                stack.append(0)
                out.append(" ")
                i += 1
            else:
                out.append(c)
        else:
            if c == "`":
                stack.append("T")
            elif c in "'\"":
                j = i + 1
                while j < n and js[j] != c and js[j] != "\n":
                    j += 2 if js[j] == "\\" else 1
                i = j
            elif c == "{":
                stack[-1] = top + 1
            elif c == "}":
                if top == 0:
                    stack.pop()
                else:
                    stack[-1] = top - 1
        i += 1
    if stack:
        raise ValueError("a template literal is never closed")
    return "".join(out)


def protected_corpus(js):
    """The text of the protected constants (the WHOLE template, nested templates included) and the inline TESTS rule of roadmap-pipeline.js."""
    texts = []
    for name in PROTECTED_CONSTS:
        m = re.search(r"const %s = (?:[^`\n]*?=> )?`" % name, js)
        if not m:
            raise NotExecuted("%s does not hold the protected constant %s" % (PROTECTED_FILE, name))
        try:
            texts.append(template_text(js, m.end() - 1))
        except ValueError as exc:
            raise NotExecuted("%s: the protected constant %s is unreadable: %s" % (PROTECTED_FILE, name, exc))
    texts += [ln for ln in js.split("\n") if "TESTS:" in ln]
    return texts


def loader_of(root):
    p = os.path.join(root, "scripts", "invariants", "_vocab.py")
    if not os.path.isfile(p):
        raise NotExecuted("scripts/invariants/_vocab.py (the loader of the local list of retired names) is missing")
    spec = importlib.util.spec_from_file_location("clause_check_vocab", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def vocabulary(root):
    """The helper (its `scan`) of the local list of retired names for the tree being verified. Without the list, or with a broken one, the
    verification cannot judge: it is not executed (exit 2), never a pass."""
    mod = loader_of(root)
    try:
        return mod.load(root).helper
    except mod.Absent:
        raise NotExecuted("the local list of retired names is not on this machine (scripts/invariants/_vocab.py says where it is looked for): a clause cannot be judged without it")
    except mod.Broken as exc:
        raise NotExecuted("the local list of retired names could not be judged: %s" % exc)


# ---------------------------------------------------------------------------
# The verification
# ---------------------------------------------------------------------------

def verify_clause(text, src, root, cache, vocab, protected):
    """-> (problems [text], anchors found exactly once)"""
    probs, good = [], 0
    try:
        sections, blocks = parse_clause(text)
    except ValueError as exc:
        return ["cannot be parsed: %s" % exc], 0
    for part in PARTS:
        if part not in sections:
            probs.append("part `%s` is missing" % part)
    if probs:
        return probs, 0
    anchors = [b for i, b in blocks if i == "clause-anchor"]
    texts = ["\n".join(b) for i, b in blocks if i in TEXT_INFOS]
    if not anchors:
        probs.append("no `clause-anchor` block under Insertion points")
    if not texts:
        probs.append("no `clause-text` block under Words")
    for body in anchors:
        try:
            target, anchor = split_anchor("\n".join(body))
        except ValueError as exc:
            probs.append(str(exc))
            continue
        base = src.read(target)
        if base is None:
            probs.append("anchor target %s does not exist%s" % (target, " at %s" % src.ref if src.ref else ""))
            continue
        n = base.count(anchor)
        if n == 1:
            good += 1
        else:
            probs.append("anchor occurs %d times in %s (it must occur exactly once): %r" % (n, target, anchor[:70]))
    for i, b in blocks:
        if i == "clause-text-js":
            at = raw_backtick("\n".join(b))
            if at is not None:
                probs.append("a clause-text-js block holds a raw backtick (line %d): in a JS template literal it ends the prompt; write \\`" % at)
    for body in texts:
        if re.search(r"\$\{LAUNCHED\}\.", body):
            probs.append("a clause-text puts a period right after ${LAUNCHED}, which already ends with one")
    calls = calls_of(sections["Calls"])
    joined = "\n".join(texts)
    for tokens in calls:
        probs += check_call(root, tokens, cache)
        if tokens[0] not in joined:
            probs.append("Calls names %s but no clause-text mentions it (the words drifted from the calls)" % tokens[0])
    rows = [ln for ln in sections["Behaviour for lane P"] if ln.strip().startswith("|") and not re.fullmatch(r"\s*\|[\s|:-]+\|\s*", ln)]
    if len(rows) < 2:  # a header and at least one scenario
        probs.append("Behaviour for lane P has no scenario row")
    hits = vocab.scan(text)
    if hits:
        probs.append("holds a removed word (line %d: %s)" % hits[0])
    mine = shingles(words_of(text))
    for sentence in protected:
        common = mine & shingles(words_of(sentence))
        if common:
            probs.append("quotes a protected sentence of %s: %r" % (PROTECTED_FILE, sorted(common)[0]))
            break
    return probs, good


def shared_anchors(files):
    """{clause file name: [problems]}: two clause files that hold the same anchor of the same target would each give its own words for one
    place, and only one of them can be applied. An unreadable or unparseable file is left to its own verification."""
    seen, out = {}, {}
    for path in files:
        name = os.path.basename(path)
        try:
            with open(path, encoding="utf-8") as fh:
                _sections, blocks = parse_clause(fh.read())
        except (OSError, UnicodeDecodeError, ValueError):
            continue
        for info, body in blocks:
            if info != "clause-anchor":
                continue
            try:
                key = split_anchor("\n".join(body))
            except ValueError:
                continue
            if key in seen and seen[key] != name:
                fmt = "its anchor %r of %s is also an anchor of %s: one clause owns the words of one place"
                out.setdefault(name, []).append(fmt % (key[1][:50], key[0], seen[key]))
                out.setdefault(seen[key], []).append(fmt % (key[1][:50], key[0], name))
            else:
                seen[key] = name
    return out


def verify(root, ref, cdir):
    """-> (exit code, last line). Prints one line per clause."""
    src = Source(root, ref)
    files = sorted(glob.glob(os.path.join(glob.escape(cdir), CLAUSE_GLOB)))
    if not files:
        raise NotExecuted("no clause file (%s) in %s" % (CLAUSE_GLOB, cdir))
    vocab = vocabulary(root)
    js = src.read(PROTECTED_FILE)
    if js is None:
        raise NotExecuted("%s is not readable%s" % (PROTECTED_FILE, " at %s" % ref if ref else ""))
    protected = protected_corpus(js)
    cache, broken, found = {}, 0, 0
    shared = shared_anchors(files)
    for path in files:
        try:
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
        except (OSError, UnicodeDecodeError) as exc:
            probs, good = ["cannot be read: %s" % exc], 0
        else:
            probs, good = verify_clause(text, src, root, cache, vocab, protected)
        found += good
        name = os.path.basename(path)
        probs += shared.get(name, [])
        if probs:
            broken += 1
            print("  BROKEN %s" % name)
            for p in probs:
                print("         %s" % p)
        else:
            print("  ok     %s (%d anchors found exactly once)" % (name, good))
    return broken, "check-clauses: verify %d clauses, %d anchors found exactly once, %d broken, 0 not executed" % (len(files), found, broken)


# ---------------------------------------------------------------------------
# The comparison of a clause's words with their copies in the merged tree
# ---------------------------------------------------------------------------

def collapse(text):
    """The text as a reader sees it: a JS-escaped backtick is a backtick and every run of whitespace is one space."""
    return re.sub(r"\s+", " ", text.replace("\\`", "`")).strip()


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def text_blocks(text):
    """-> [(ordinal from 1, collapsed text)] of the clause-text and clause-text-js blocks of a clause file, in file order."""
    _sections, blocks = parse_clause(text)
    return [(n, collapse("\n".join(body))) for n, (info, body) in enumerate([b for b in blocks if b[0] in TEXT_INFOS], 1)]


def locate(base, start, end):
    """The part of `base` (collapsed) from the first occurrence of `start` through the first occurrence of `end` after it; None when either is not there."""
    if not start or not end:
        return None
    i = base.find(start)
    j = base.find(end, i) if i >= 0 else -1
    return base[i:j + len(end)] if j >= 0 else None


def read_copies(path):
    """-> {(clause file, block ordinal): row dict}. A line is `clause<TAB>block<TAB>target<TAB>mode<TAB>from<TAB>to<TAB>clauseSha<TAB>shippedSha<TAB>why`; `#` starts a
    comment; `-` is an empty cell. A malformed line, a mode that is not one of COPY_MODES and a block declared twice raise ValueError (a declaration that cannot be read is
    never an empty one)."""
    rows = {}
    with open(path, encoding="utf-8") as fh:
        for no, ln in enumerate(fh, 1):
            if not ln.strip() or ln.lstrip().startswith("#"):
                continue
            cells = ln.rstrip("\n").split("\t")
            if len(cells) != 9:
                raise ValueError("%s line %d has %d cells, not 9" % (COPIES_FILE, no, len(cells)))
            name, block, target, mode, start, end, csha, ssha, why = [c.strip() for c in cells]
            if mode not in COPY_MODES or not block.isdigit() or int(block) < 1:
                raise ValueError("%s line %d: mode %r (one of %s) and block %r (a number from 1)" % (COPIES_FILE, no, mode, ", ".join(COPY_MODES), block))
            key = (name, int(block))
            if key in rows:
                raise ValueError("%s line %d declares block %s of %s a second time" % (COPIES_FILE, no, block, name))
            rows[key] = {"target": target, "mode": mode, "from": "" if start == "-" else start, "to": "" if end == "-" else end,
                         "clauseSha": "" if csha == "-" else csha, "shippedSha": "" if ssha == "-" else ssha, "why": why, "line": no}
    return rows


def compare_clause(name, text, rows, src):
    """-> (problems, counts {mode: n}) of one clause file against its declarations in `rows`."""
    probs, counts = [], {m: 0 for m in COPY_MODES}
    try:
        blocks = text_blocks(text)
    except ValueError as exc:
        return ["cannot be parsed: %s" % exc], counts
    ordinals = {n for n, _t in blocks}
    for (rname, n), row in sorted(rows.items()):
        if rname == name and n not in ordinals:
            probs.append("%s line %d declares block %d, and the clause has %d text block(s)" % (COPIES_FILE, row["line"], n, len(blocks)))
    for n, words in blocks:
        row = rows.get((name, n))
        if row is None:
            probs.append("text block %d has no line in %s: say whether its copy is equal, edited or not copied" % (n, COPIES_FILE))
            continue
        if row["mode"] != "not-copied":
            base = src.read(row["target"])
            if base is None:
                probs.append("block %d: the target %s does not exist%s" % (n, row["target"], " at %s" % src.ref if src.ref else ""))
                continue
            base = collapse(base)
        if row["mode"] == "equal":
            found = base.count(words)
            if found != 1:
                probs.append("block %d is declared `equal` to its copy in %s and occurs %d times there (one exactly): the clause or the shipped file moved; re-read both"
                             % (n, row["target"], found))
                continue
        elif row["mode"] == "edited":
            if digest(words) != row["clauseSha"]:
                probs.append("block %d: the clause's words changed since %s line %d was written (its pin no longer matches): compare them with the shipped copy again" % (n, COPIES_FILE, row["line"]))
                continue
            shipped = locate(base, row["from"], row["to"])
            if shipped is None:
                probs.append("block %d: the shipped copy cannot be found in %s any more (from %r to %r)" % (n, row["target"], row["from"][:40], row["to"][:40]))
                continue
            if digest(shipped) != row["shippedSha"]:
                probs.append("block %d: the shipped copy in %s changed since %s line %d was written (its pin no longer matches): read what changed and re-declare it" % (n, row["target"], COPIES_FILE, row["line"]))
                continue
        elif digest(words) != row["clauseSha"]:
            probs.append("block %d: the clause's words changed since %s line %d was written (declared not copied; its pin no longer matches)" % (n, COPIES_FILE, row["line"]))
            continue
        counts[row["mode"]] += 1
    return probs, counts


def propose_rows(name, text, src, targets):
    """The lines `copies.tsv` would hold for this clause on the current tree: `equal` where the block is in a target word for word, else `edited` where the block's first and last
    six words locate a region of a target, else `not-copied`. A starting point for a person, who decides the mode and writes the why."""
    out = []
    for n, words in text_blocks(text):
        cells = ["-", "not-copied", "-", "-", digest(words), "-"]  # target, mode, from, to, clauseSha, shippedSha
        for target in targets:
            raw = src.read(target)
            if raw is None:
                continue
            base = collapse(raw)
            toks = words.split(" ")
            start, end = " ".join(toks[:6]), " ".join(toks[-6:])
            region = locate(base, start, end) if len(toks) >= 12 else None
            if base.count(words) == 1:
                cells = [target, "equal", "-", "-", "-", "-"]
                break
            if region is not None and cells[1] == "not-copied":
                cells = [target, "edited", start, end, digest(words), digest(region)]
        out.append("\t".join([name, str(n)] + cells + ["TODO why"]))
    return out


def compare(root, ref, cdir):
    """-> (broken count, last line). One line per clause, like `verify`."""
    src = Source(root, ref)
    files = sorted(glob.glob(os.path.join(glob.escape(cdir), CLAUSE_GLOB)))
    if not files:
        raise NotExecuted("no clause file (%s) in %s" % (CLAUSE_GLOB, cdir))
    cpath = os.path.join(cdir, COPIES_FILE)
    if not os.path.isfile(cpath):
        raise NotExecuted("%s is missing in %s: no copy of a clause is declared" % (COPIES_FILE, cdir))
    try:
        rows = read_copies(cpath)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise NotExecuted("%s cannot be read: %s" % (COPIES_FILE, exc))
    names = {os.path.basename(f) for f in files}
    broken, totals, blocks = 0, {m: 0 for m in COPY_MODES}, 0
    for name, n in sorted(rows):
        if name not in names:
            broken += 1
            print("  BROKEN %s" % COPIES_FILE)
            print("         line %d declares a block of %s, which is not a clause file" % (rows[(name, n)]["line"], name))
    for path in files:
        name = os.path.basename(path)
        try:
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
        except (OSError, UnicodeDecodeError) as exc:
            probs, counts = ["cannot be read: %s" % exc], {m: 0 for m in COPY_MODES}
        else:
            probs, counts = compare_clause(name, text, rows, src)
        for m in COPY_MODES:
            totals[m] += counts[m]
        blocks += sum(counts.values())
        if probs:
            broken += 1
            print("  BROKEN %s" % name)
            for p in probs:
                print("         %s" % p)
        else:
            print("  ok     %s (%s)" % (name, ", ".join("%d %s" % (counts[m], m) for m in COPY_MODES if counts[m])))
    return broken, "check-clauses: compare %d clauses, %d blocks (%d equal, %d edited, %d not copied), %d broken, 0 not executed" % (
        len(files), blocks, totals["equal"], totals["edited"], totals["not-copied"], broken)


# ---------------------------------------------------------------------------
# Self-test
# ---------------------------------------------------------------------------

class Tally(object):
    def __init__(self):
        self.ok = self.failed = self.killed = 0

    def case(self, name, cond, detail=""):
        if cond:
            self.ok += 1
            print("  ok   " + name)
        else:
            self.failed += 1
            print("  FAIL %s%s" % (name, "  [%s]" % detail if detail else ""))

    def plant(self, pid, killed, detail=""):
        if killed:
            self.killed += 1
            print("  ok   killed: %s" % pid)
        else:
            self.failed += 1
            print("  FAIL planted %s survived%s" % (pid, "  [%s]" % detail if detail else ""))


F = "````"  # four backticks: an anchor or a clause text can hold ``` and single backticks

GOOD = """# R9 - demo

### Purpose
One sentence. Another sentence.

### Insertion points
{F}clause-anchor
target: scripts/target.js
---
const ANCHOR_ONCE = 1
{F}
The new words go after it.

### Words
{F}clause-text
Run `python3 ${{SKILL}}/scripts/demo.py go --root ${{P}}` and read its last line.
{F}

### Calls
- `demo.py go --root`

### Behaviour for lane P
| stub behaviour | expected |
|---|---|
| the call fails | the account says so |

### Limits
None known.
"""

TARGET = "const ANCHOR_ONCE = 1\nconst TWICE = 2\nconst TWICE = 2\n"
DEMO = ("import argparse\n\ndef build_parser():\n    ap = argparse.ArgumentParser()\n    ap.add_argument('--selftest', action='store_true')\n"
        "    sub = ap.add_subparsers(dest='action')\n    p = sub.add_parser('go')\n    p.add_argument('--root')\n    p.add_argument('-v', action='store_true')\n    q = sub.add_parser('stop')\n"
        "    q.add_argument('--now')\n    return ap\n")
POSITIONAL = ("import argparse\n\ndef main(argv=None):\n    ap = argparse.ArgumentParser()\n    ap.add_argument('action', nargs='?', choices=['plan', 'run'])\n"
              "    ap.add_argument('--cap')\n    return ap.parse_args(argv)\n")
NOARGS = "import argparse\n\ndef main():\n    ap = argparse.ArgumentParser()\n    ap.add_argument('--flag')\n    return ap.parse_args()\n"
PIPELINE = ("const REVOKED_RULE = `TESTS: never weaken, skip, delete or add a test to reach a pass, and never change behaviour against an acceptance "
            "criterion or a settled decision to turn a test green.`\n"
            "const REPAIR_TESTS = `TESTS: a test that is wrong about timing, ordering or shared state is fixed at that cause, keeping its name and its strength.`\n"
            "const REVOKED_CHECK = f => `REVOKED TESTS: first run the guard ${f ? `(only when ${f} is set)` : ''}\n"
            "and every undeclared line it prints is a blocker issue at that file.`\n"
            "const TEST_CONFLICT = `In a test file never settle a conflict by the side that makes a test pass: keep main's version of every line of an existing test.`\n")


def make_root(tmp, name):
    root = os.path.join(tmp, name)
    os.makedirs(os.path.join(root, "scripts", "clauses"))
    os.makedirs(os.path.join(root, "scripts", "invariants"))
    for n, body in (("target.js", TARGET), ("demo.py", DEMO), ("positional.py", POSITIONAL), ("noargs.py", NOARGS), ("roadmap-pipeline.js", PIPELINE)):
        with open(os.path.join(root, "scripts", n), "w") as fh:
            fh.write(body)
    vocab = os.path.join(REPO, "scripts", "invariants", "_vocab.py")
    if os.path.isfile(vocab):
        shutil.copy(vocab, os.path.join(root, "scripts", "invariants", "_vocab.py"))
    git(root, "init", "-q", "-b", "main")
    return root


def commit(root):
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m", "x")


def put(root, text, name="R9-demo.md"):
    for old in glob.glob(os.path.join(root, "scripts", "clauses", "R*.md")):
        os.remove(old)
    with open(os.path.join(root, "scripts", "clauses", name), "w") as fh:
        fh.write(text.replace("{F}", F))


def run_verify(root, *extra, env_without=()):
    env = {k: v for k, v in os.environ.items() if k not in env_without}
    p = subprocess.run([sys.executable, os.path.abspath(__file__), "--verify", "--root", root, "--dir", os.path.join(root, "scripts", "clauses")] + list(extra),
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def last(out):
    lines = [ln for ln in out.splitlines() if ln.strip()]
    return lines[-1] if lines else ""


def selftest():
    t = Tally()
    suite = loader_of(REPO).Suite()   # the list of the repository that holds this script; its path reaches every `--verify` child through the variable
    if suite.state == "broken":
        print("check-clauses: cannot judge: the local list of retired names could not be judged: %s" % suite.why, file=sys.stderr)
        return 2
    if suite.need("the self-test of check-clauses.py (every case runs --verify, which cannot judge a clause without the local list)") is not None:
        tmp = tempfile.mkdtemp(prefix="check-clauses-selftest-")
        try:
            _selftest(t, tmp)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    print("\n%d failed, 0 not executed" % t.failed)
    refused = suite.close()
    print("check-clauses: selftest %d cases ok, %d planted defects killed" % (t.ok, t.killed))
    return 1 if t.failed or refused else 0


def _selftest(t, tmp):
    root = make_root(tmp, "r")
    commit(root)
    good = GOOD
    put(root, good)
    rc, out, err = run_verify(root, "--ref", "main")
    t.case("a good clause verifies against a ref: exit 0, the last line counts it",
           rc == 0 and last(out) == "check-clauses: verify 1 clauses, 1 anchors found exactly once, 0 broken, 0 not executed", out + err)
    rc, out, err = run_verify(root)
    t.case("with no --ref the working tree is read: exit 0", rc == 0 and "1 anchors found exactly once, 0 broken" in last(out), out + err)

    def broken(label, text, needle, pid=None, extra=("--ref", "main"), setup=None):
        put(root, text)
        rc, out, err = run_verify(root, *extra)
        ok = rc == 1 and needle in out and last(out).endswith("1 broken, 0 not executed")
        (t.plant(pid, ok, "rc %s\n%s%s" % (rc, out, err)) if pid else t.case("a clause %s is broken (exit 1)" % label, ok, "rc %s\n%s%s" % (rc, out, err)))

    broken("whose anchor is absent from the file", good.replace("const ANCHOR_ONCE = 1", "const NOT_THERE = 1"), "occurs 0 times", pid="H-PD-24")
    broken("whose anchor occurs twice", good.replace("const ANCHOR_ONCE = 1\n{F}\nThe new", "const TWICE = 2\n{F}\nThe new"), "occurs 2 times")
    broken("whose anchor target does not exist at the ref", good.replace("scripts/target.js", "scripts/nothing.js"), "does not exist")
    broken("whose anchor block has no target line", good.replace("target: scripts/target.js\n---\n", "---\n"), "must start with `target:")
    broken("whose anchor block has no --- line", good.replace("---\nconst ANCHOR_ONCE", "const ANCHOR_ONCE"), "needs a line `---`")
    broken("whose anchor text is empty", good.replace("const ANCHOR_ONCE = 1\n{F}\nThe new", "{F}\nThe new"), "holds no anchor text")
    broken("whose Calls names a subcommand the script does not have", good.replace("`demo.py go --root`", "`demo.py fly --root`"), "no subcommand 'fly'", pid="H-PD-25")
    broken("whose Calls names a flag the script does not declare", good.replace("`demo.py go --root`", "`demo.py go --root --loud`"), "declares no flag --loud")
    broken("whose Calls names a flag of ANOTHER subcommand", good.replace("`demo.py go --root`", "`demo.py go --now`"), "declares no flag --now")
    broken("whose Calls names a script that does not exist", good.replace("`demo.py go --root`", "`ghost.py go`").replace("demo.py go", "ghost.py go"), "is not a script of scripts/")
    broken("whose words never mention the script its Calls names", good.replace("scripts/demo.py go --root", "scripts/other go --root"), "no clause-text mentions it", pid="H-PD-33")
    broken("with no Behaviour rows", good.replace("| the call fails | the account says so |\n", ""), "no scenario row", pid="H-PD-34")
    word = loader_of(REPO).load(REPO).helper.WORDS[0]   # the selftest runs only where the local list is (see `selftest`)
    broken("holding a removed word (built at run time)", good.replace("None known.", "See the %s notes." % word), "holds a removed word", pid="H-PD-35")
    broken("quoting a protected sentence", good.replace("None known.", "Never weaken, skip, delete or add a test to reach a pass, and never change behaviour against it."), "quotes a protected sentence")
    broken("quoting the test-conflict clause", good.replace("None known.", "We never settle a conflict by the side that makes a test pass: keep main's version of every line."), "quotes a protected sentence")
    broken("with a part missing", good.replace("### Limits\nNone known.\n", ""), "part `Limits` is missing")
    broken("with a fence that is never closed", good + "\n" + F + "clause-text\nstray\n", "cannot be parsed")
    broken("that is plain prose with no parts", "just some words\n", "part `Purpose` is missing")
    put(root, good.replace("`demo.py go --root`", "none"))
    rc, out, _ = run_verify(root, "--ref", "main")
    t.case("`Calls: none` needs no script and verifies", rc == 0, out)
    put(root, good.replace("`demo.py go --root`", "`positional.py run --cap`").replace("scripts/demo.py go", "scripts/positional.py run"))
    rc, out, _ = run_verify(root, "--ref", "main")
    t.case("a script whose parser is built inside main() and takes a positional choice verifies (parser intercepted, not grepped)", rc == 0, out)
    put(root, good.replace("`demo.py go --root`", "`positional.py walk`").replace("scripts/demo.py go", "scripts/positional.py walk"))
    rc, out, _ = run_verify(root, "--ref", "main")
    t.case("a positional choice the parser does not list is broken", rc == 1 and "no subcommand 'walk'" in out, out)
    put(root, good)
    with open(os.path.join(root, "scripts", "target.js"), "w") as fh:
        fh.write("const CHANGED = 1\n")
    rc, out, _ = run_verify(root)
    t.case("with no --ref an anchor edited away in the working tree is found missing", rc == 1 and "occurs 0 times" in out, out)
    rc, out, _ = run_verify(root, "--ref", "main")
    t.case("--ref reads the committed file, not the working tree", rc == 0, out)
    rc, out, err = run_verify(root, "--ref", "no-such-ref")
    t.case("a ref that does not exist is exit 2, never 0", rc == 2 and "does not exist" in err + out and "0 not executed" not in last(out), out + err)
    for f in glob.glob(os.path.join(root, "scripts", "clauses", "R*.md")):
        os.remove(f)
    rc, out, err = run_verify(root, "--ref", "main")
    t.case("no clause file at all is exit 2 (an empty scope is not a pass)", rc == 2 and "no clause file" in err + out, out + err)
    # ---- H-F2: JS template words, protected text after a nested template, flags, main() without arguments, and the checks that had no case
    rawjs = good.replace("{F}clause-text\nRun `python3", "{F}clause-text-js\nRun `python3")
    broken("whose clause-text-js block holds a raw backtick", rawjs, "raw backtick", pid="H-F2-RF3")
    broken("whose clause-text-js block holds a backtick after an even number of backslashes (an escaped backslash does not escape it)", rawjs.replace("Run `python3", "Run \\\\`python3"), "raw backtick")
    escaped = good.replace("{F}clause-text\nRun `python3 ${{SKILL}}/scripts/demo.py go --root ${{P}}` and", "{F}clause-text-js\nRun \\`python3 ${{SKILL}}/scripts/demo.py go --root ${{P}}\\` and")
    put(root, escaped)
    rc, out, _ = run_verify(root, "--ref", "main")
    t.case("a clause-text-js block whose every backtick is written \\` verifies", rc == 0, out)
    broken("quoting the part of REVOKED_CHECK that follows its nested template", good.replace("None known.", "Say that every undeclared line it prints is a blocker issue at that file, always."), "quotes a protected sentence", pid="H-F2-RF10")
    broken("quoting a protected sentence with a placeholder every few words", good.replace("None known.", "Never weaken, skip, delete or add ${X} a test to reach ${Y} a pass, and never ${Z} change behaviour against ${W} an acceptance criterion."),
           "quotes a protected sentence", pid="H-F2-RF10c")
    broken("naming a flag the script declares only as a short flag it lacks (-z)", good.replace("`demo.py go --root`", "`demo.py go --root -z`"), "declares no flag -z", pid="H-F2-RF10b")
    broken("naming a flag as --loud=1 that the script does not declare", good.replace("`demo.py go --root`", "`demo.py go --loud=1`"), "declares no flag --loud")
    put(root, good.replace("`demo.py go --root`", "`demo.py go -v --root=<P>`"))
    rc, out, _ = run_verify(root, "--ref", "main")
    t.case("a declared short flag and a declared --flag=value verify", rc == 0, out)
    put(root, good.replace("`demo.py go --root`", "`noargs.py --flag`").replace("scripts/demo.py go", "scripts/noargs.py"))
    rc, out, _ = run_verify(root, "--ref", "main")
    t.case("a script whose main() takes no arguments is read (called as the bare script, its parser intercepted) and verifies", rc == 0, out)
    broken("naming a flag a main()-without-arguments script does not declare", good.replace("`demo.py go --root`", "`noargs.py --bogus`").replace("scripts/demo.py go", "scripts/noargs.py"), "declares no flag --bogus")
    broken("with a period right after ${LAUNCHED} (which ends with one)", good.replace("and read its last line.", "and read its last line. ${LAUNCHED}. More."), "right after ${LAUNCHED}", pid="H-F2-RF4")
    broken("with no clause-anchor block", good.replace("{F}clause-anchor", "{F}text"), "no `clause-anchor` block")
    broken("with no clause-text block", good.replace("{F}clause-text\n", "{F}text\n"), "no `clause-text` block")
    broken("whose Calls line does not start with a script name", good.replace("`demo.py go --root`", "`demo go --root`"), "does not start with a script name")
    inner = good.replace("Run `python3 ${{SKILL}}/scripts/demo.py go --root ${{P}}` and read its last line.",
                         "Run this:\n```sh\npwd\n```\n~~~~\nthen `python3 ${{SKILL}}/scripts/demo.py go --root ${{P}}` and read its last line.")
    put(root, inner)
    rc, out, _ = run_verify(root, "--ref", "main")
    t.case("a four-backtick block holding a three-backtick line and a tilde line stays open to its own closing fence", rc == 0, out)
    sub2 = make_root(tmp, "nopipe")
    os.remove(os.path.join(sub2, "scripts", "roadmap-pipeline.js"))
    commit(sub2)
    put(sub2, good)
    rc, out, err = run_verify(sub2, "--ref", "main")
    t.case("a ref where roadmap-pipeline.js is missing is exit 2 (the protected sentences cannot be read), never a pass", rc == 2 and "roadmap-pipeline.js" in err + out, out + err)
    rc, out, err = run_verify(sub2)
    t.case("the same in the working tree is exit 2", rc == 2 and "roadmap-pipeline.js" in err + out, out + err)
    put(root, good)

    put(root, good)
    with open(os.path.join(root, "scripts", "clauses", "R8-twin.md"), "w") as fh:
        fh.write(good.replace("{F}", F).replace("# R9 - demo", "# R8 - twin"))
    rc, out, _ = run_verify(root, "--ref", "main")
    t.plant("H-F2-RF3b", rc == 1 and out.count("is also an anchor of") == 2 and "2 broken" in last(out), out)
    os.remove(os.path.join(root, "scripts", "clauses", "R8-twin.md"))
    rc, out, _ = run_verify(root, "--ref", "main")
    t.case("one clause alone, with its anchors, still verifies after the twin is removed", rc == 0, out)
    os.remove(os.path.join(root, "scripts", "invariants", "_vocab.py"))
    rc, out, err = run_verify(root, "--ref", "main")
    t.case("a missing vocabulary file is exit 2, never a pass", rc == 2 and "_vocab.py" in err + out, out + err)
    shutil.copy(os.path.join(REPO, "scripts", "invariants", "_vocab.py"), os.path.join(root, "scripts", "invariants", "_vocab.py"))
    rc, out, err = run_verify(root, "--ref", "main", env_without=("SDR_VOCABULARY", "SDR_RELEASE"))
    t.case("without the local list the verification is exit 2 and says so, never a pass", rc == 2 and "is not on this machine" in err + out, out + err)
    _selftest_compare(t, tmp)


def run_compare(root, *extra):
    p = subprocess.run([sys.executable, os.path.abspath(__file__), "--compare", "--root", root, "--dir", os.path.join(root, "scripts", "clauses")] + list(extra),
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def _selftest_compare(t, tmp):
    """H-F8: the words of a clause against their copies in the merged tree, by the declarations of copies.tsv."""
    root = make_root(tmp, "cmp")
    words = "Run `python3 ${{SKILL}}/scripts/demo.py go --root ${{P}}` and read its last line."
    shipped_text = "const A = 1\nconst WORDS = `Run python3 ${{SKILL}}/scripts/demo.py go --root ${{P}} and read its LAST line.`\nconst Z = 2\n"
    shipped = os.path.join(root, "scripts", "shipped.js")
    start, end = "Run python3 ${{SKILL}}/scripts/demo.py", "its LAST line."
    clause = GOOD.replace("{F}", F)
    header = "# clause\tblock\ttarget\tmode\tfrom\tto\tclauseSha\tshippedSha\twhy\n"

    def declare(*rows):
        with open(os.path.join(root, "scripts", "clauses", COPIES_FILE), "w") as fh:
            fh.write(header + "".join("\t".join(r) + "\n" for r in rows))

    def setup(shipped_body, clause_body=clause):
        put(root, clause_body)
        with open(shipped, "w") as fh:
            fh.write(shipped_body)
    word_sha = digest(collapse(words))
    region_sha = digest(locate(collapse(shipped_text), start, end))
    equal_row = ("R9-demo.md", "1", "scripts/shipped.js", "equal", "-", "-", "-", "-", "why")
    edited_row = ("R9-demo.md", "1", "scripts/shipped.js", "edited", start, end, word_sha, region_sha, "why")
    kept_row = ("R9-demo.md", "1", "-", "not-copied", "-", "-", word_sha, "-", "why")
    setup("const WORDS = `Run \\`python3 ${{SKILL}}/scripts/demo.py go --root ${{P}}\\` and read its last line.`\n")
    declare(equal_row)
    rc, out, err = run_compare(root)
    t.case("compare: a block equal to its shipped copy (a JS-escaped backtick read as a backtick, whitespace collapsed) is exit 0 and the last line counts it",
           rc == 0 and last(out) == "check-clauses: compare 1 clauses, 1 blocks (1 equal, 0 edited, 0 not copied), 0 broken, 0 not executed", out + err)
    setup("const WORDS = `Run \\`python3 ${{SKILL}}/scripts/demo.py go --root ${{P}}\\` and read its LAST line.`\n")
    rc, out, _ = run_compare(root)
    t.plant("H-F8-copy-equal", rc == 1 and "declared `equal`" in out and "occurs 0 times" in out, out)
    setup("const WORDS = `Run \\`python3 ${{SKILL}}/scripts/demo.py go --root ${{P}}\\` and read its last line.`\nconst AGAIN = `Run \\`python3 ${{SKILL}}/scripts/demo.py go --root ${{P}}\\` and read its last line.`\n")
    declare(equal_row)
    rc, out, _ = run_compare(root)
    t.case("compare: an `equal` copy that occurs twice in the target is broken (one exactly: which one is the copy?)", rc == 1 and "occurs 2 times" in out, out)
    setup(shipped_text)
    declare(edited_row)
    rc, out, err = run_compare(root)
    t.case("compare: an `edited` block whose clause and shipped copy are the ones pinned is exit 0", rc == 0 and "1 edited" in last(out), out + err)
    setup(shipped_text.replace("go --root", "go --quick --root"))
    rc, out, _ = run_compare(root)
    t.plant("H-F8-copy-shipped", rc == 1 and "the shipped copy in scripts/shipped.js changed" in out, out)
    setup(shipped_text, clause.replace("read its last line", "read its whole last line"))
    rc, out, _ = run_compare(root)
    t.plant("H-F8-copy-clause", rc == 1 and "the clause's words changed" in out, out)
    setup(shipped_text.replace("Run python3", "Start python3"))
    rc, out, _ = run_compare(root)
    t.case("compare: an `edited` copy that can no longer be located (its first words moved) is broken, naming the phrases", rc == 1 and "cannot be found" in out, out)
    setup(shipped_text)
    declare(kept_row)
    rc, out, _ = run_compare(root)
    t.case("compare: a `not-copied` block pinned by its clause words is exit 0", rc == 0 and "1 not copied" in last(out), out)
    setup(shipped_text, clause.replace("read its last line", "read its whole last line"))
    rc, out, _ = run_compare(root)
    t.case("compare: a `not-copied` block whose clause words changed is stale", rc == 1 and "declared not copied" in out, out)
    setup(shipped_text)
    declare()
    rc, out, _ = run_compare(root)
    t.plant("H-F8-copy-undeclared", rc == 1 and "has no line in copies.tsv" in out, out)
    declare(equal_row, ("R9-demo.md", "2", "scripts/shipped.js", "equal", "-", "-", "-", "-", "why"))
    rc, out, _ = run_compare(root)
    t.case("compare: a line for a block the clause does not have is broken", rc == 1 and "declares block 2" in out, out)
    declare(("R8-ghost.md", "1", "-", "not-copied", "-", "-", word_sha, "-", "why"), kept_row)
    rc, out, _ = run_compare(root)
    t.case("compare: a line naming a file that is not a clause file is broken", rc == 1 and "R8-ghost.md, which is not a clause file" in out, out)
    declare(equal_row, equal_row)
    rc, out, err = run_compare(root)
    t.case("compare: a block declared twice is exit 2 (a declaration that cannot be read is never an empty one)", rc == 2 and "a second time" in out + err, out + err)
    declare(equal_row[:3] + ("loose",) + equal_row[4:])
    rc, out, err = run_compare(root)
    t.case("compare: a mode that is not equal, edited or not-copied is exit 2", rc == 2 and "mode 'loose'" in out + err, out + err)
    declare(equal_row[:3] + ("equal",))
    rc, out, err = run_compare(root)
    t.case("compare: a line with the wrong number of cells is exit 2", rc == 2 and "has 4 cells, not 9" in out + err, out + err)
    declare(("R9-demo.md", "1", "scripts/nowhere.js", "equal", "-", "-", "-", "-", "why"))
    rc, out, _ = run_compare(root)
    t.case("compare: a target that does not exist is broken", rc == 1 and "scripts/nowhere.js does not exist" in out, out)
    os.remove(os.path.join(root, "scripts", "clauses", COPIES_FILE))
    rc, out, err = run_compare(root)
    t.case("compare: no copies.tsv is exit 2 (no declaration is not `nothing differs`)", rc == 2 and "copies.tsv is missing" in out + err, out + err)
    declare(equal_row)
    setup("const WORDS = `Run \\`python3 ${{SKILL}}/scripts/demo.py go --root ${{P}}\\` and read its last line.`\n")
    rc, out, err = run_compare(root, "--propose")
    t.case("compare --propose prints one line per block, `equal` where the copy is word for word, and changes nothing",
           rc == 0 and out.startswith("R9-demo.md\t1\tscripts/shipped.js\tequal") and open(os.path.join(root, "scripts", "clauses", COPIES_FILE)).read() == header + "\t".join(equal_row) + "\n", out + err)
    p = subprocess.run([sys.executable, os.path.abspath(__file__), "--verify", "--compare"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    t.case("--verify and --compare together are refused (two checks of two different trees)", p.returncode == 2, p.stdout.decode() + p.stderr.decode())


def main(argv=None):
    ap = argparse.ArgumentParser(prog=NAME, description=__doc__.splitlines()[1])
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--compare", action="store_true", help="compare every clause's words with its copies in the merged tree, against the declarations of copies.tsv")
    ap.add_argument("--propose", action="store_true", help="with --compare: print the copies.tsv lines this tree would be declared with; changes nothing")
    ap.add_argument("--ref", help="read every anchor target from `git show REF:<path>` (default: the working tree)")
    ap.add_argument("--root", default=REPO, help="the repository whose scripts/ and files the clauses are checked against")
    ap.add_argument("--dir", help="the directory of clause files (default: the directory of this script)")
    a = ap.parse_args(argv)
    if a.selftest:
        with sdrlib.git_isolation():  # the selftest's repository is its own, whatever the caller's GIT_* and TMPDIR are
            return selftest()
    sdrlib.scrub_git_environ()  # `git show REF:path` reads the project's repository, never the one a hook's GIT_DIR names
    if a.propose and not a.compare:
        ap.error("--propose goes with --compare")
    if a.verify and a.compare:
        ap.error("--verify and --compare are two checks (the files before the lane applied the clauses, and after): give one")
    if not (a.verify or a.compare):
        ap.error("give --verify, --compare or --selftest")
    try:
        if a.propose:
            root, cdir = os.path.abspath(a.root), os.path.abspath(a.dir or HERE)
            src = Source(root, a.ref)
            files = sorted(glob.glob(os.path.join(glob.escape(cdir), CLAUSE_GLOB)))
            if not files:
                raise NotExecuted("no clause file (%s) in %s" % (CLAUSE_GLOB, cdir))
            targets = list(PROPOSE_TARGETS)
            try:  # the targets the existing declarations name are looked at too
                targets += [r["target"] for r in read_copies(os.path.join(cdir, COPIES_FILE)).values() if r["target"] != "-" and r["target"] not in targets]
            except (OSError, UnicodeDecodeError, ValueError):
                pass
            for path in files:
                with open(path, encoding="utf-8") as fh:
                    for ln in propose_rows(os.path.basename(path), fh.read(), src, targets):
                        print(ln)
            return 0
        broken, line = (compare if a.compare else verify)(os.path.abspath(a.root), a.ref, os.path.abspath(a.dir or HERE))
    except NotExecuted as exc:
        sys.stderr.write("%s\n" % exc)
        print("check-clauses: verify not executed: %s" % exc)
        return 2
    print(line)
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
