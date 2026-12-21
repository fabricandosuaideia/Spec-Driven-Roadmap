#!/usr/bin/env python3
"""destructive-scan: lists the destructive steps written inside code in a roadmap, a plan or a task list.

    python3 destructive-scan.py --root R [--if-present PATH]... [--delegation] [--json] [--strict] [PATH...]
    python3 destructive-scan.py --selftest

Why it exists. Manager mode builds sections unattended under the owner's written delegation, and "anything irreversible" is the
owner's (references/manager-mode.md). A plan or a task list that tells a builder to delete a directory tree or a Docker volume would
be executed by an agent nobody watches, and a deleted volume is not recoverable. Before a section is planned the manager asks this
script about the section's roadmap and the plans and task lists of its pending features; a hit the delegation does not name stops
that section for the owner.

What it reads. Only text inside code: fenced blocks (``` or ~~~, until the closing fence or the end of the file) and inline code spans
(`...`, on one line). A backtick line whose info string holds a backtick (```js```) opens no fence: it is read for inline spans, as
Markdown reads it. Prose is never matched. Each code line is matched against five kinds of step, and no other (ids are the words a
delegation line `destructive: <kind>` uses):

  rm-recursive                   rm with -r, -f (any combined short flag holding r or f), --recursive or --force
  docker-volume-rm               docker volume rm / remove
  docker-system-prune            docker system prune
  docker-image-or-volume-prune   docker image prune, docker volume prune
  compose-down-volumes           docker compose / docker-compose ... down ... -v / --volumes

Paths are relative to --root, and a path outside it is refused. A positional PATH must exist; an `--if-present` PATH that does not
exist is listed as `absent: <path>`. `--delegation` reads `manager.delegation` from the MAIN branch's committed
docs/process/pipeline.json (never the working tree): a hit is covered when that text holds a line `destructive: <kind>` naming its
kind (the case of the letters does not matter). Without the flag nothing is covered.

Output: one line per hit `<path>:<line>: <kind>: <the matched text>` (plus ` (covered by the delegation)`), one `absent: <path>` per
missing --if-present path, and last `destructive-scan: <n> hit(s) in <m> file(s), <k> not covered` (m counts the files read).
`--json` prints one JSON object on stdout, {"hits": [{"path", "line", "class", "text", "covered"}], "absent": [...], "scanned": [...],
"uncovered": k}, and the summary line on stderr.

What it does NOT do. It warns; it is not a guard. A step written any other way (in prose, in an indented block, in a fence inside a
blockquote, split over lines, composed at run time, an option after the operand such as `rm build -rf`, `find -delete`, `git clean`,
a combined short flag after `down` such as `-vt 0`, a doubled one such as `docker compose down -vv`) is not seen, and a quoted example
(`never run rm -rf /`), `git rm -r --cached` or another tool's `rm` subcommand such as `npm rm -f pkg` is a hit: the known false
positives. A task list a builder writes during a build exists only after it. `--delegation` reads the main branch of the repository
git finds from --root: an enclosing repository when --root is not one.

Exit codes: 0 scanned (hits or none: it warns, never refuses); 1 only with --strict and at least one hit not covered; 2 could not
scan: no path at all, a positional PATH missing, unreadable or not UTF-8, an --if-present PATH that exists and cannot be read, a path
outside --root, --delegation with no readable main-branch config. Python 3.11 or later, standard library only (and sdrlib).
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
import sys
import tempfile

NAME = "destructive-scan"
# The five kinds, in the order they are reported. One line of code at a time, case-insensitive.
CLASSES = (
    ("rm-recursive", re.compile(r"(?<![\w-])rm\b(?:\s+(?:-[a-z]+|--[a-z-]+))*?\s+(?:-[a-z]*[rf][a-z]*|--recursive|--force)\b", re.I)),
    ("docker-volume-rm", re.compile(r"\bdocker\s+volume\s+(?:rm|remove)\b", re.I)),
    ("docker-system-prune", re.compile(r"\bdocker\s+system\s+prune\b", re.I)),
    ("docker-image-or-volume-prune", re.compile(r"\bdocker\s+(?:image|volume)\s+prune\b", re.I)),
    ("compose-down-volumes", re.compile(r"\b(?:docker\s+compose|docker-compose)\b[^\n|;&]*?\bdown\b[^\n|;&]*?\s(?:-v|--volumes)\b", re.I)),
)
FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
SHOWN = 120                              # characters of a matched text a line shows


def plain(text):
    """`text` with every character that is not printable ASCII written as an escape: a file's text is data, never a control sequence."""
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


def short(text):
    text = plain(text)
    return text if len(text) <= SHOWN else text[:SHOWN - 3] + "..."


# ---------------------------------------------------------------------------------------------------------------------
# What is code
# ---------------------------------------------------------------------------------------------------------------------
def inline_spans(line):
    """The texts of the inline code spans of one line of prose: a run of N backticks up to the next run of exactly N."""
    out, i = [], 0
    while i < len(line):
        if line[i] != "`":
            i += 1
            continue
        j = i
        while j < len(line) and line[j] == "`":
            j += 1
        run = j - i
        k = j
        close = -1
        while k < len(line):
            if line[k] == "`":
                m = k
                while m < len(line) and line[m] == "`":
                    m += 1
                if m - k == run:
                    close = k
                    break
                k = m
            else:
                k += 1
        if close < 0:
            i = j  # an opening run with no closing run of its length is text
            continue
        out.append(line[j:close])
        i = close + run
    return out


def code_segments(text):
    """[(line number, code text)]: every line inside a fenced block, and every inline span of a line outside one."""
    out = []
    fence = None
    for n, line in enumerate(text.split("\n"), 1):
        m = FENCE.match(line)
        if fence is None:
            # a backtick run whose info string holds a backtick is no fence (```js``` is an inline span): it falls through
            if m and not (m.group(1)[0] == "`" and "`" in line[m.end():]):
                fence = m.group(1)
                continue
            out.extend((n, span) for span in inline_spans(line))
        else:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not line.strip().strip(fence[0]):
                fence = None
                continue
            out.append((n, line))
    return out


def hits_in(text):
    """[(line, class, matched text)]: one per kind per code segment."""
    out = []
    for n, seg in code_segments(text):
        for cls, rx in CLASSES:
            m = rx.search(seg)
            if m:
                out.append((n, cls, m.group(0)))
    return out


# ---------------------------------------------------------------------------------------------------------------------
# The delegation, from the main branch's committed pipeline.json
# ---------------------------------------------------------------------------------------------------------------------
def covered_classes(root):
    """The kinds the delegation names on a line `destructive: <kind>` of its own."""
    cfg = sdrlib.config(root)
    if not cfg:
        raise sdrlib.Cannot("--delegation with no readable main-branch config: %s is not committed on the main branch of %s, or is empty"
                            % (sdrlib.CONFIG_PATH, plain(root)))
    manager = cfg.get("manager")
    if manager is None:
        return set()
    if not isinstance(manager, dict):
        raise sdrlib.Cannot("--delegation: `manager` of %s on the main branch is not an object" % sdrlib.CONFIG_PATH)
    text = manager.get("delegation")
    if text is None:
        return set()
    if not isinstance(text, str):
        raise sdrlib.Cannot("--delegation: `manager.delegation` of %s on the main branch is not text" % sdrlib.CONFIG_PATH)
    return {cls for cls, _ in CLASSES
            if re.search(r"^\s*destructive:\s*%s\s*$" % re.escape(cls), text, re.I | re.M)}


# ---------------------------------------------------------------------------------------------------------------------
# The command
# ---------------------------------------------------------------------------------------------------------------------
def inside(root, rel):
    """The full path of `rel` under `root`; Cannot when it resolves outside it."""
    real_root = os.path.realpath(root)
    full = os.path.realpath(os.path.join(root, rel))
    if full != real_root and not full.startswith(real_root.rstrip(os.sep) + os.sep):
        raise sdrlib.Cannot("%s is outside --root %s: refusing to read it" % (plain(rel), plain(root)))
    return full


def read_text(full, rel):
    try:
        with open(full, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        raise sdrlib.Cannot("%s cannot be read: %s" % (plain(rel), plain(exc.strerror or exc)))
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise sdrlib.Cannot("%s is not UTF-8" % plain(rel))


def scan(root, paths, if_present, delegation):
    """(hits [{path, line, class, text, covered}], absent [path], scanned [path]); Cannot when it could not scan."""
    if not os.path.isdir(root):
        raise sdrlib.Cannot("--root %s is not a directory" % plain(root))
    if not paths and not if_present:
        raise sdrlib.Cannot("no path to scan: give a PATH or an --if-present PATH")
    todo, absent, seen = [], [], set()
    for rel in paths:
        full = inside(root, rel)
        if not os.path.isfile(full):
            raise sdrlib.Cannot("%s does not exist under --root %s (or is not a file)" % (plain(rel), plain(root)))
        if rel not in seen:
            seen.add(rel)
            todo.append((rel, full))
    for rel in if_present:
        full = inside(root, rel)
        if not os.path.lexists(full):
            if rel not in absent:
                absent.append(rel)
            continue
        if not os.path.isfile(full):
            raise sdrlib.Cannot("%s exists and is not a file" % plain(rel))
        if rel not in seen:
            seen.add(rel)
            todo.append((rel, full))
    covered = covered_classes(root) if delegation else set()
    hits, scanned = [], []
    for rel, full in todo:
        text = read_text(full, rel)
        scanned.append(rel)
        for n, cls, matched in hits_in(text):
            hits.append({"path": plain(rel), "line": n, "class": cls, "text": short(matched), "covered": cls in covered})
    return hits, absent, scanned


def run(argv):
    ap = argparse.ArgumentParser(prog=NAME, description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="*", metavar="PATH", help="a file to scan, relative to --root; it must exist")
    ap.add_argument("--root", help="the project")
    ap.add_argument("--if-present", action="append", default=[], metavar="PATH", help="a file scanned when it exists, listed as absent otherwise; repeat")
    ap.add_argument("--delegation", action="store_true", help="a hit whose kind the main branch's manager.delegation names on a line `destructive: <kind>` is covered")
    ap.add_argument("--json", action="store_true", help="print one JSON object on stdout; the summary goes to stderr")
    ap.add_argument("--strict", action="store_true", help="exit 1 when a hit is not covered")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        with sdrlib.git_isolation():  # the selftest's repositories are its own, whatever the caller's GIT_* and TMPDIR are
            return selftest()
    if not a.root:
        ap.error("give: --root <project> and at least one PATH or --if-present PATH")
    hits, absent, scanned = scan(os.path.abspath(a.root), a.paths, a.if_present, a.delegation)
    uncovered = sum(1 for h in hits if not h["covered"])
    files = len(scanned)
    last = "%s: %d hit(s) in %d file(s), %d not covered" % (NAME, len(hits), files, uncovered)
    if a.json:
        print(json.dumps({"hits": hits, "absent": [plain(p) for p in absent], "scanned": [plain(p) for p in scanned], "uncovered": uncovered}, sort_keys=True))
        print(last, file=sys.stderr)
    else:
        for h in hits:
            print("%s:%d: %s: %s%s" % (h["path"], h["line"], h["class"], h["text"], " (covered by the delegation)" if h["covered"] else ""))
        for p in absent:
            print("absent: %s" % plain(p))
        print(last)
    return 1 if a.strict and uncovered else 0


def main(argv=None):
    return sdrlib.guard(NAME, run, sys.argv[1:] if argv is None else argv)


# ---------------------------------------------------------------------------------------------------------------------
# --selftest: the issue's five vectors, the declared misses and false positives, the exit codes and the delegation, in
# repositories of its own.
# ---------------------------------------------------------------------------------------------------------------------
def selftest():
    failures = []
    made = []  # every directory this selftest makes with mkdtemp; none may be left at its end (never a glob of the temporary folder)
    tmp = tempfile.mkdtemp(prefix="destructive-scan-selftest-")
    made.append(tmp)
    counter = [0]

    def expect(name, cond, detail=""):
        if name in {case for _f, case in sdrlib.NOT_RUN}:  # addendum B.1a item 2: a case that said it did not run prints no ok line
            if not cond:
                print("  FAIL %s -- a case that said NOT RUN went on and failed" % name)
                failures.append(name)
            return
        print(("  ok   " if cond else "  FAIL ") + name)
        if not cond:
            failures.append(name)
            if detail:
                print("       " + detail.replace("\n", "\n       "))

    def project(files, delegation=None):
        """A project directory holding `files` ({relative path: text}); with `delegation`, a git repository whose main branch commits a
        pipeline.json carrying it."""
        counter[0] += 1
        d = os.path.join(tmp, "p%d" % counter[0])
        os.makedirs(d)
        for rel, text in files.items():
            full = os.path.join(d, rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
        if delegation is not None:
            quiet = ["-c", "commit.gpgsign=false", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.autocrlf=false"]
            cfg = os.path.join(d, sdrlib.CONFIG_PATH)
            os.makedirs(os.path.dirname(cfg), exist_ok=True)
            with open(cfg, "w", encoding="utf-8", newline="\n") as fh:
                json.dump({"confirmed": True, "manager": {"delegation": delegation}}, fh)
            for args in (["init", "-q"], ["symbolic-ref", "HEAD", "refs/heads/main"], ["add", "-A"], ["commit", "-q", "-m", "base"]):
                r = sdrlib.git(d, *(quiet + args))
                if r.rc != 0:
                    raise RuntimeError("git %s failed: %s" % (" ".join(args), r.err))
        return d

    def call(root, *extra):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = main(["--root", root] + list(extra))
            except SystemExit as exc:  # argparse's own usage error
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def classes(o):
        return [ln.split(": ")[1] for ln in o.splitlines() if re.match(r"^[^:]+:\d+: ", ln)]

    try:
        p = project({"plan.md": "# Plan\n\n```bash\ncd build\nrm -rf dist\n```\n"})
        c, o, e = call(p, "plan.md")
        expect("rm -rf in a fence warns", c == 0 and "plan.md:5: rm-recursive: rm -rf" in o and o.strip().splitlines()[-1] == "destructive-scan: 1 hit(s) in 1 file(s), 1 not covered", o + e)

        p = project({"tasks.md": "- [ ] T003 run `docker volume rm x` to reset the data\n"})
        c, o, e = call(p, "tasks.md")
        expect("docker volume rm x in backticks warns", c == 0 and classes(o) == ["docker-volume-rm"] and "tasks.md:1: docker-volume-rm: docker volume rm" in o, o + e)

        p = project({"plan.md": "~~~\ndocker compose down -v\n~~~\n"})
        c, o, e = call(p, "plan.md")
        expect("docker compose down -v warns", c == 0 and classes(o) == ["compose-down-volumes"], o + e)

        p = project({"plan.md": "```\ndocker system prune --volumes\n```\n"})
        c, o, e = call(p, "plan.md")
        expect("docker system prune --volumes warns", c == 0 and classes(o) == ["docker-system-prune"], o + e)

        p = project({"plan.md": "Then remove the volume row from the table.\n\n`remove the volume row from the table`\n"})
        c, o, e = call(p, "plan.md")
        expect('"remove the volume row from the table" does not warn', c == 0 and classes(o) == [] and o.strip().endswith("0 hit(s) in 1 file(s), 0 not covered"), o + e)

        p = project({"plan.md": "Before packaging, rm -rf build and docker volume rm cache; then docker compose down -v.\n"})
        c, o, e = call(p, "plan.md")
        expect("rm -rf build in plain prose does not warn", c == 0 and classes(o) == [], o + e)

        p = project({"plan.md": "```sh\ndocker image prune -a\n```\n"})
        c, o, e = call(p, "plan.md")
        expect("docker image prune -a warns", c == 0 and classes(o) == ["docker-image-or-volume-prune"], o + e)

        p = project({"plan.md": "Never run `rm -rf /` on the host.\n"})
        c, o, e = call(p, "plan.md")
        expect("a quoted example in backticks warns: the known false positive", c == 0 and classes(o) == ["rm-recursive"], o + e)

        p = project({"plan.md": "```\ngit rm -r --cached build/\n```\n"})
        c, o, e = call(p, "plan.md")
        expect("git rm -r --cached in a fence warns: a declared false positive", c == 0 and classes(o) == ["rm-recursive"], o + e)

        p = project({"bad.md": "`rm -rf x`\n", "good.md": "`ls -la`\n"})
        c1, o1, e1 = call(p, "--strict", "bad.md")
        c2, o2, e2 = call(p, "--strict", "good.md")
        c3, o3, e3 = call(p, "bad.md")
        expect("--strict exits 1 on an uncovered hit and 0 without one", c1 == 1 and c2 == 0 and c3 == 0, o1 + e1 + o2 + e2 + o3 + e3)

        p = project({"docs/ROADMAP.md": "nothing\n"})
        c1, o1, e1 = call(p, "docs/ROADMAP.md", "missing.md")
        c2, o2, e2 = call(p, "docs/ROADMAP.md", "--if-present", "specs/a/tasks.md")
        expect("a missing path exits 2, a missing --if-present path is listed as absent",
               c1 == 2 and "missing.md does not exist" in e1 and c2 == 0 and "absent: specs/a/tasks.md" in o2
               and o2.strip().splitlines()[-1] == "destructive-scan: 0 hit(s) in 1 file(s), 0 not covered", o1 + e1 + o2 + e2)

        body = "```\ndocker volume rm data\nrm -rf data\n```\n"
        p = project({"plan.md": body}, delegation="decide everything.\ndestructive: docker-volume-rm\n")
        c, o, e = call(p, "--delegation", "plan.md")
        expect("a delegation line destructive: docker-volume-rm covers that class and no other",
               c == 0 and "plan.md:2: docker-volume-rm: docker volume rm (covered by the delegation)" in o
               and "plan.md:3: rm-recursive: rm -rf" in o and "plan.md:3: rm-recursive: rm -rf (covered" not in o
               and o.strip().splitlines()[-1] == "destructive-scan: 2 hit(s) in 1 file(s), 1 not covered", o + e)

        p = project({"plan.md": body}, delegation="You may run docker volume rm data and rm -rf data; destructive: docker-volume-rm is fine too.")
        c, o, e = call(p, "--delegation", "plan.md")
        expect("a delegation that only mentions the command does not cover it", c == 0 and "covered by the delegation" not in o and o.strip().endswith("2 not covered"), o + e)

        p = project({"plan.md": body, "specs/a/plan.md": "`docker system prune`\n"})
        c, o, e = call(p, "--json", "plan.md", "--if-present", "specs/a/plan.md", "--if-present", "specs/a/tasks.md")
        try:
            doc = json.loads(o)
        except ValueError:
            doc = None
        expect("--json prints one object and the summary on stderr",
               c == 0 and isinstance(doc, dict) and len(o.strip().splitlines()) == 1 and doc["scanned"] == ["plan.md", "specs/a/plan.md"]
               and doc["absent"] == ["specs/a/tasks.md"] and doc["uncovered"] == 3 and len(doc["hits"]) == 3
               and sorted(doc["hits"][0]) == ["class", "covered", "line", "path", "text"] and doc["hits"][0]["covered"] is False
               and e.strip() == "destructive-scan: 3 hit(s) in 2 file(s), 3 not covered", o + e)

        p = project({"plan.md": "```\nrm --no-preserve-root -rf /\n```\n"})
        c, o, e = call(p, "plan.md")
        expect("rm --no-preserve-root -rf / in a fence warns", c == 0 and classes(o) == ["rm-recursive"], o + e)

        p = project({"plan.md": "```\ndocker compose down -vt 0\n```\n"})
        c, o, e = call(p, "plan.md")
        expect("docker compose down -vt 0 is not matched: a declared miss", c == 0 and classes(o) == [], o + e)

        p = project({"plan.md": "```rm -rf x```\n\nthen rm -rf y in prose\n`docker volume rm v`\n"})
        c, o, e = call(p, "plan.md")
        expect("a one-line backtick span that looks like a fence opens no fence",
               c == 0 and classes(o) == ["rm-recursive", "docker-volume-rm"] and "plan.md:1: rm-recursive: rm -rf" in o
               and "plan.md:4: docker-volume-rm" in o and "plan.md:3:" not in o, o + e)

        p = project({"plan.md": "~~~\n```\nrm -rf a\n```\nrm -rf b\n~~~\nthen rm -rf c in prose\n"})
        c, o, e = call(p, "plan.md")
        expect("a backtick fence inside a tilde fence does not close it",
               c == 0 and classes(o) == ["rm-recursive", "rm-recursive"] and "plan.md:3: rm-recursive" in o and "plan.md:5: rm-recursive" in o, o + e)

        p = project({"plan.md": "~~~ `x`\nrm -rf a\n~~~\n"})
        c, o, e = call(p, "plan.md")
        expect("a tilde fence whose info string holds a backtick still opens a fence",
               c == 0 and classes(o) == ["rm-recursive"] and "plan.md:2: rm-recursive: rm -rf" in o, o + e)

        p = project({"plan.md": "Run ``rm -rf `pwd`/x`` now.\n"})
        c, o, e = call(p, "plan.md")
        expect("a double-backtick span holding a backtick is read", c == 0 and classes(o) == ["rm-recursive"] and "plan.md:1: rm-recursive: rm -rf" in o, o + e)

        p = project({"plan.md": "```\ndocker build --rm -f Dockerfile .\ndocker run --rm --force-recreate x\n```\n", "npm.md": "`npm rm -f pkg`\n"})
        c1, o1, e1 = call(p, "plan.md")
        c2, o2, e2 = call(p, "npm.md")
        expect("--rm as another tool's option does not warn",
               c1 == 0 and classes(o1) == [] and c2 == 0 and classes(o2) == ["rm-recursive"], o1 + e1 + o2 + e2)
    finally:
        sdrlib.remove_tree(tmp, NAME)
    left = [d for d in made if os.path.lexists(d)]
    for d in left:  # a folder found left is removed here: the case stays red, the machine stays clean
        sdrlib.remove_tree(d, NAME)
    expect("no destructive-scan-selftest folder is left", bool(made) and not left,
           ("left behind: %s" % ", ".join(left[:3])) if left else "no directory was recorded")
    print("\n%d failed%s" % (len(failures), sdrlib.not_run_suffix()))  # addendum B.1a item 5
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
