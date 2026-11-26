# Layer: maintainer
"""Line endings are decided by .gitattributes, and no checkout converts a file of this repository.

A Windows clone with `core.autocrlf=true` rewrites every text file with CRLF unless a rule says otherwise: a shell script or the pre-commit
hook checked out that way does not parse, and every file the checks compare byte for byte changes under them. A fixture that carries a
carriage return ON PURPOSE (a CRLF report, a lone CR) is changed by the same machinery unless a `-text` rule protects it. `.gitattributes`
holds both kinds of rule; this reads it and the tree:

  (a) every file whose bytes hold a carriage return is under a `-text` rule;
  (b) every `*.sh` file and every file of scripts/hooks/ resolves to `eol=lf` and holds no carriage return in its own bytes;
  (c) a throwaway repository built in a temporary directory from EVERY file judged and the rules, cloned with `core.autocrlf=true`, gives
      every file byte for byte as it is here, and `bash -n` passes on each shell script of the clone;
  (d) every file that no `-text` rule covers resolves to `eol=lf` (a text file with no `eol` rule is the one a checkout converts);
  (e) every file of benchmark/speckit-snapshot/ resolves to `-text` (the snapshot is hashed byte for byte) and install.ps1 to `eol=lf`;
  (f) the required rules (REQUIRED_RULES) are in the file, each with exactly its attributes, and every other rule is a `-text` rule for
      one file that holds a carriage return: a rule nothing here needs is a failure, so no rule can be deleted with every check green.
      The required rules are the ones the owner's decision names, with ONE written stricter than the decision: the first is
      `* text=auto eol=lf` where the decision says `* text=auto`, because the `eol=lf` on it is what keeps a text file with no rule of
      its own (LICENSE, a `.txt`, this file's own `.gitattributes`) unconverted in a `core.autocrlf=true` clone, where (a) would fail;
  (g) the root `.gitattributes` is the only one, whatever the case of the name (a case-insensitive file system reads `.GITATTRIBUTES`
      as one): a nested one changes what git does and this plug-in reads only the root file.

Where each runs. Everything but (c) is computed from this plug-in's OWN reading of `.gitattributes` (`rules`, `resolve`), so it runs
everywhere, the pre-commit hook included (it judges an export of the staged tree, which has no `.git`). The reader knows the subset of the
syntax the file uses: a pattern of literal characters, `*`, `?` and `**`, and the attributes `text`, `eol` and the macro `binary`. A
pattern outside that subset, and ANY other attribute (`ident`, `filter`, `working-tree-encoding`, `crlf`, `diff`, ...), is a FAILED check,
never a rule skipped in silence. In a checkout (a `.git` is present) the files judged are the ones git lists (tracked, and untracked that
are not ignored) and one more check asks `git check-attr` for every one of them and compares: the reader is then proved against git
itself. With no `.git` the files are every file under the root, and a printed line says that git was not asked. (c) needs only the `git`
and `bash` programs, so it runs at the hook too; a machine with no `git` gets a printed line saying the clone was NOT made ((b) and (d) do
not need it). The checker's selftest runs every plug-in once on a base copy that is not a skill tree (no SKILL.md) and holds no
`.gitattributes`: that is said in a passing line. In a skill tree or a checkout a missing `.gitattributes` is a failure.
"""

import os
import re
import shutil
import subprocess
import tempfile

COPY = (".gitattributes", "SKILL.md", "benchmark/speckit-snapshot")

NAME = "eol attributes"
ATTR_FILE = ".gitattributes"
SNAPSHOT = "benchmark/speckit-snapshot/"
SKIP_DIRS = (".git", "__pycache__")
UNREADABLE = re.compile(r"[\[\]\\!\"]")   # a character class, an escape, a negation or a quoted pattern: syntax this reader does not know
KNOWN = ("text", "eol", "binary")         # the attributes this reader knows; any other on a line is a failed check
BOUND_S = 120
# The rules the file must hold, as (pattern, the attributes of its line). They are the ones the owner's decision names; the first carries
# `eol=lf` beyond the decision's `* text=auto` (see (f) above).
REQUIRED_RULES = (
    ("*", {"text": "auto", "eol": "lf"}),   # text is detected, and no text file is converted on any checkout
    ("*.sh", {"eol": "lf"}), ("scripts/hooks/*", {"eol": "lf"}), ("*.py", {"eol": "lf"}), ("*.js", {"eol": "lf"}), ("*.mjs", {"eol": "lf"}),
    ("*.md", {"eol": "lf"}), ("*.json", {"eol": "lf"}), ("*.ps1", {"eol": "lf"}),   # named one by one: they stay LF even if the first rule is weakened
    ("benchmark/speckit-snapshot/**", {"text": False}),   # hashed byte for byte by PIN.json
)


def _translate(pattern):
    """The regular expression of one pattern, matched against a path relative to the root with forward slashes. A pattern with no slash
    matches the file name in any directory; one with a slash is anchored at the root; `*` and `?` stop at a slash, `**` does not."""
    anchored = "/" in pattern
    pattern = pattern.lstrip("/")
    out, i = [], 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile(("" if anchored else "(?:.*/)?") + "".join(out) + r"\Z")


def rules(text):
    """([(compiled pattern, {attribute: state}, the pattern as written)], [problem]) of a .gitattributes text. `binary` is read as `-text`;
    a state is True (set), False (unset, `-x`), None (unspecified, `!x`) or the value of `x=value`. An attribute outside KNOWN is a problem."""
    out, problems = [], []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        words = line.split()
        pattern, attrs = words[0], {}
        if UNREADABLE.search(pattern) or pattern.endswith("/"):
            problems.append("line %d: the pattern %r uses syntax this plug-in does not read" % (n, pattern))
            continue
        for word in words[1:]:
            if word.startswith("-"):
                name, state = word[1:], False
            elif word.startswith("!"):
                name, state = word[1:], None
            elif "=" in word:
                name, state = word.split("=", 1)
            else:
                name, state = word, True
            if name not in KNOWN:
                problems.append("line %d: the attribute %r is not one this plug-in reads (it knows %s)" % (n, word, ", ".join(KNOWN)))
            elif name == "binary" and state is not True:
                problems.append("line %d: %r (a macro that is unset or given a value) is not read by this plug-in" % (n, word))
            elif name == "binary":
                attrs["text"] = False
            else:
                attrs[name] = state
        out.append((_translate(pattern), attrs, pattern))
    return out, problems


def resolve(parsed, rel):
    """{"text": state, "eol": state} of one path: for each attribute the LAST rule that matches and names it decides (None: no rule did)."""
    got = {"text": None, "eol": None}
    for rx, attrs, _pattern in parsed:
        if attrs and rx.match(rel):
            got.update(attrs)
    return got


def _git_env(home):
    """The environment of this plug-in's git children: no GIT_* of the caller, no global or system configuration, no prompt, and no
    user-level `git/attributes` or `git/ignore` (HOME and XDG_CONFIG_HOME both point at `home`, a place that holds none)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0", HOME=home, XDG_CONFIG_HOME=home,
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
    return env


def _run(argv, cwd, env, data=None):
    """(exit code or None when it could not run or was killed at the bound, stdout bytes, the reason in words)."""
    try:
        p = subprocess.run(argv, cwd=cwd, env=env, input=data, stdin=None if data is not None else subprocess.DEVNULL,
                           capture_output=True, timeout=BOUND_S)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, b"", "%s: %s" % (type(exc).__name__, exc)
    return p.returncode, p.stdout, p.stderr.decode("utf-8", "replace").strip()[-300:]


def _files(root, checkout):
    """([path relative to the root, forward slashes], problem): what git lists in a checkout, every file under the root elsewhere."""
    if checkout:
        rc, out, why = _run(["git", "-c", "core.quotePath=false", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], root, _git_env(os.devnull))
        if rc != 0:
            return [], "git ls-files did not run in this checkout (%s): the files could not be listed" % (why or rc)
        names = sorted(set(n for n in out.decode("utf-8", "surrogateescape").split("\0") if n))
    else:
        names = []
        for d, dirs, files in os.walk(root):
            dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS)
            names += [os.path.relpath(os.path.join(d, f), root).replace(os.sep, "/") for f in sorted(files) if not f.endswith(".pyc")]
    keep = [n for n in names if os.path.isfile(os.path.join(root, n)) and not os.path.islink(os.path.join(root, n))]
    return keep, ""


def _is_shell(rel):
    return rel.endswith(".sh") or rel.startswith("scripts/hooks/")


def _state(value):
    return {True: "set", False: "unset", None: "unspecified"}.get(value, value)


def _bytes(root, rel):
    """The bytes of one file, None when it cannot be read."""
    try:
        with open(os.path.join(root, *rel.split("/")), "rb") as fh:
            return fh.read()
    except OSError:
        return None


def _against_git(ctx, parsed, files):
    """The reader against `git check-attr` for every file: a difference is a file this plug-in would judge by a rule git does not apply."""
    name = "%s: this plug-in's reading of .gitattributes is git's own for every file (git check-attr, %d files)" % (NAME, len(files))
    data = "".join(f + "\0" for f in files).encode("utf-8", "surrogateescape")
    rc, out, why = _run(["git", "check-attr", "-z", "--stdin", "text", "eol"], ctx.root, _git_env(os.devnull), data)
    if rc != 0:
        ctx.check(name, False, "git check-attr did not run (%s)" % (why or rc))
        return
    cells = out.decode("utf-8", "surrogateescape").split("\0")
    theirs = {}
    for i in range(0, len(cells) - 2, 3):
        theirs.setdefault(cells[i], {})[cells[i + 1]] = cells[i + 2]
    diff = []
    for f in files:
        mine = {k: _state(v) for k, v in resolve(parsed, f).items()}
        if theirs.get(f) != mine:
            diff.append("%s: git says %s, the plug-in reads %s" % (f, theirs.get(f), mine))
    ctx.check(name, bool(files) and not diff, "\n".join(diff[:8]) or "no file to ask about")


def _crlf_clone(ctx, files, shells):
    """(c): every file judged and the rules in a repository of their own, cloned with core.autocrlf=true."""
    name = ("%s: a clone made with core.autocrlf=true gives every file byte for byte as it is here (%d files) and `bash -n` passes on each shell script of it (%d scripts)"
            % (NAME, len(files), len(shells)))
    if shutil.which("git") is None:
        ctx.check("%s: git is not available on this machine, so the core.autocrlf=true clone was NOT made (the rules were still read and judged above)" % NAME, True)
        return
    if not shells:
        ctx.check(name, False, "no *.sh file and no file of scripts/hooks/ in this tree: an empty scope is never a pass")
        return
    tmp = tempfile.mkdtemp(prefix="sdr-eol-")
    try:
        src, out = os.path.join(tmp, "src"), os.path.join(tmp, "out")
        for rel in files:
            dst = os.path.join(src, *rel.split("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy(os.path.join(ctx.root, *rel.split("/")), dst)
        env = dict(_git_env(tmp), GIT_CEILING_DIRECTORIES=tmp)
        quiet = ["git", "-c", "core.hooksPath=" + os.devnull, "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=main"]
        for argv, cwd in ((quiet + ["init", "-q", "."], src), (quiet + ["-c", "core.autocrlf=false", "add", "-A", "-f"], src),
                          (quiet + ["commit", "-q", "-m", "the tree"], src),
                          (quiet + ["clone", "-q", "--no-hardlinks", "-c", "core.autocrlf=true", src, out], tmp)):
            rc, _o, why = _run(argv, cwd, env)
            if rc != 0:
                ctx.check(name, False, "`%s` did not succeed in the throwaway repository (%s)" % (" ".join(argv[-3:]), why or rc))
                return
        bad = []
        for rel in files:
            here, there = _bytes(ctx.root, rel), _bytes(out, rel)
            if there is None:
                bad.append("%s: not in the clone" % rel)
            elif here != there:
                bad.append("%s: the clone's copy differs%s" % (rel, " (it gained a carriage return)" if there.count(b"\r") > (here or b"").count(b"\r") else ""))
        for rel in shells:
            rc, _o, why = _run(["bash", "-n", os.path.join(out, *rel.split("/"))], out, env)
            if rc != 0:
                bad.append("%s: bash -n: %s" % (rel, why or rc))
        ctx.check(name, not bad, "\n".join(bad[:8]) + ("\n(%d in all)" % len(bad) if len(bad) > 8 else ""))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)   # this run's own directory, by its exact path


def _words(attrs):
    return " ".join("%s=%s" % (k, _state(v)) for k, v in sorted(attrs.items())) or "(no attribute)"


def _rule_checks(ctx, parsed, with_cr):
    """(f): the required rules are there with exactly their attributes, and every other rule is a -text rule for one file that holds a carriage return."""
    have = [(pattern, attrs) for _rx, attrs, pattern in parsed]
    lost = ["%s %s" % (p, _words(a)) for p, a in REQUIRED_RULES if (p, a) not in have]
    ctx.check("%s: every required rule is in .gitattributes with exactly its attributes (%d rules)" % (NAME, len(REQUIRED_RULES)), not lost,
              "missing, or written with other attributes: " + "; ".join(lost))
    idle = ["%s %s" % (p, _words(a)) for p, a in have if (p, a) not in REQUIRED_RULES and (a != {"text": False} or p not in with_cr)]
    ctx.check("%s: every other rule is a -text rule for one file that holds a carriage return (a rule no check needs is a failure)" % NAME, not idle,
              "not a required rule and not such a rule: " + "; ".join(idle))


def run(ctx):
    path = os.path.join(ctx.root, ATTR_FILE)
    checkout = os.path.lexists(os.path.join(ctx.root, ".git"))
    if not os.path.isfile(path) and not checkout and not os.path.isfile(os.path.join(ctx.root, "SKILL.md")):
        ctx.check("%s: not a skill tree (no SKILL.md, no .git) and no .gitattributes in this copy: nothing to judge" % NAME, True)
        return
    try:
        with open(path, encoding="utf-8", newline="") as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError) as exc:
        ctx.check("%s: .gitattributes exists and is readable" % NAME, False, "%s: %s" % (ATTR_FILE, type(exc).__name__))
        return
    parsed, problems = rules(text)
    ctx.check("%s: .gitattributes exists and every line of it is read (%d rules)" % (NAME, len(parsed)), bool(parsed) and not problems,
              "\n".join(problems) or "it holds no rule")
    files, why = _files(ctx.root, checkout)
    if why or not files:
        ctx.check("%s: the files of the tree can be listed" % NAME, False, why or "no file under the root")
        return
    nested = [f for f in files if f.rsplit("/", 1)[-1].lower() == ATTR_FILE and f != ATTR_FILE]
    ctx.check("%s: the root .gitattributes is the only one, whatever the case of the name (a second one changes what git does and is not read here)" % NAME,
              not nested, "; ".join(nested[:8]))
    if checkout:
        _against_git(ctx, parsed, files)
    else:
        ctx.check("%s: no .git here (an export or a copy): the files judged are every file under the root (%d), and git check-attr was NOT asked "
                  "to confirm the reading of .gitattributes (it is asked in a checkout)" % (NAME, len(files)), True)
    loose, with_cr, unread = [], set(), []
    for rel in files:
        data = _bytes(ctx.root, rel)
        if data is None:
            unread.append("%s cannot be read" % rel)
        elif b"\r" in data:
            with_cr.add(rel)
            if resolve(parsed, rel)["text"] is not False:
                loose.append("%s holds a carriage return and no -text rule covers it (name it in .gitattributes, or remove the carriage return)" % rel)
    ctx.check("%s: every file that holds a carriage return is under a -text rule (%d files read, %d hold one)" % (NAME, len(files) - len(unread), len(with_cr)),
              not loose and not unread, "\n".join((unread + loose)[:12]))
    shells = [f for f in files if _is_shell(f)]
    not_lf = ["%s resolves to eol=%s" % (f, _state(resolve(parsed, f)["eol"])) for f in shells if resolve(parsed, f)["eol"] != "lf"]
    not_lf += ["%s holds a carriage return in its own bytes" % f for f in shells if f in with_cr]
    ctx.check("%s: every *.sh file and every file of scripts/hooks/ resolves to eol=lf and holds no carriage return (%d files)" % (NAME, len(shells)),
              bool(shells) and not not_lf, "\n".join(not_lf[:12]) or "no *.sh file and no file of scripts/hooks/: an empty scope is never a pass")
    resolved = [(f, resolve(parsed, f)) for f in files]
    exposed = ["%s (text=%s, eol=%s)" % (f, _state(r["text"]), _state(r["eol"])) for f, r in resolved if r["text"] is not False and r["eol"] != "lf"]
    ctx.check("%s: every file that no -text rule covers resolves to eol=lf, so no checkout converts it (%d files)" % (NAME, len(files)), not exposed,
              "a checkout with core.autocrlf=true rewrites these with CRLF: " + "; ".join(exposed[:8]) + (" (%d in all)" % len(exposed) if len(exposed) > 8 else ""))
    snap = [f for f in files if f.startswith(SNAPSHOT)]
    converted = [f for f in snap if resolve(parsed, f)["text"] is not False]
    ctx.check("%s: every file of benchmark/speckit-snapshot/ resolves to -text (%d files)" % (NAME, len(snap)), bool(snap) and not converted,
              "; ".join(converted[:8]) or "no file under benchmark/speckit-snapshot/: an empty scope is never a pass")
    ps1 = resolve(parsed, "install.ps1")
    ctx.check("%s: install.ps1 is in the tree and resolves to eol=lf (and to no -text)" % NAME, "install.ps1" in files and ps1["eol"] == "lf" and ps1["text"] is not False,
              "install.ps1 is not in the tree" if "install.ps1" not in files else "text=%s, eol=%s" % (_state(ps1["text"]), _state(ps1["eol"])))
    _rule_checks(ctx, parsed, with_cr)
    _crlf_clone(ctx, files, shells)


def _drop_line(start):
    def go(w):
        p = os.path.join(w, ATTR_FILE)
        with open(p, encoding="utf-8") as fh:
            lines = fh.read().splitlines(True)
        keep = [l for l in lines if not l.startswith(start)]
        assert len(keep) == len(lines) - 1, start
        with open(p, "w", encoding="utf-8", newline="") as fh:
            fh.write("".join(keep))
    return go


def _swap_line(start, new):
    def go(w):
        p = os.path.join(w, ATTR_FILE)
        with open(p, encoding="utf-8") as fh:
            lines = fh.read().splitlines(True)
        assert sum(1 for l in lines if l.startswith(start)) == 1, start
        with open(p, "w", encoding="utf-8", newline="") as fh:
            fh.write("".join(new + "\n" if l.startswith(start) else l for l in lines))
    return go


def _append_rule(line):
    def go(w):
        with open(os.path.join(w, ATTR_FILE), "a", encoding="utf-8", newline="") as fh:
            fh.write(line + "\n")
    return go


def _new_file(rel, data):
    def go(w):
        p = os.path.join(w, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as fh:
            fh.write(data)
    return go


def _no_shells(w):
    for d, _dirs, files in os.walk(w):
        for f in files:
            rel = os.path.relpath(os.path.join(d, f), w).replace(os.sep, "/")
            if _is_shell(rel):
                os.remove(os.path.join(d, f))


def _both(*edits):
    def go(w):
        for edit in edits:
            edit(w)
    return go


def plants(ctx):
    crlf_fixture = "scripts/fixtures/speckit/cases/crlf-report/verification.md"
    out = [
        ("one fixture's -text rule deleted", _drop_line(crlf_fixture + " "), True, "under a -text rule"),
        ("the first rule loses eol=lf: a text file with no rule of its own is open to conversion", _swap_line("* ", "* text=auto"), True, "no checkout converts it"),
        ("the first rule loses eol=lf: the clone with core.autocrlf=true sees it", _swap_line("* ", "* text=auto"), True, "core.autocrlf=true"),
        ("the first rule deleted", _drop_line("* "), True, "no checkout converts it"),
        ("a later rule that takes eol away from a text file with no rule of its own", _append_rule("*.tsv !eol"), True, "no checkout converts it"),
        ("a later rule that turns a shell script to CRLF", _append_rule("install.sh eol=crlf"), True, "resolves to eol=lf and holds"),
        ("a later rule that turns a shell script to CRLF: the clone with core.autocrlf=true sees it", _append_rule("install.sh eol=crlf"), True, "core.autocrlf=true"),
        ("a shell script with CRLF hidden under its own -text rule (no git is needed to see it)",
         _both(_new_file("scripts/zz-crlf.sh", b"#!/bin/sh\r\necho one\r\n"), _append_rule("scripts/zz-crlf.sh -text")), True, "resolves to eol=lf and holds"),
        ("a new file with a carriage return and no rule", _new_file("scripts/fixtures/zz-crlf.txt", b"one\r\ntwo\r\n"), True, "under a -text rule"),
        ("a new file with a lone carriage return and no rule", _new_file("references/zz-cr.md", b"one\rtwo\n"), True, "under a -text rule"),
        ("a later rule that sets text again over a fixture", _append_rule("scripts/fixtures/hardware/* text"), True, "under a -text rule"),
        ("the snapshot's -text rule deleted", _drop_line("benchmark/speckit-snapshot/** "), True, "benchmark/speckit-snapshot/ resolves to -text"),
        ("a later rule that sets text again inside the snapshot", _append_rule("benchmark/speckit-snapshot/*.md text"), True, "benchmark/speckit-snapshot/ resolves to -text"),
        ("a later rule that turns install.ps1 to CRLF", _append_rule("*.ps1 eol=crlf"), True, "install.ps1 is in the tree"),
        ("install.ps1 put under a -text rule", _append_rule("install.ps1 -text"), True, "install.ps1 is in the tree"),
        ("a nested .gitattributes (the reader sees only the root one)", _new_file("scripts/fixtures/.gitattributes", b"*.ini text\n*.md text\n"), True, "is the only one"),
        ("a nested attributes file whose name differs by case", _new_file("scripts/fixtures/.GITATTRIBUTES", b"*.ini text\n"), True, "is the only one"),
        ("a second root attributes file whose name differs by case", _new_file(".GitAttributes", b"* -text\n"), True, "is the only one"),
        ("no file under benchmark/speckit-snapshot/ (an empty scope is never a pass)", lambda w: shutil.rmtree(os.path.join(w, "benchmark", "speckit-snapshot")), True,
         "benchmark/speckit-snapshot/ resolves to -text"),
        ("no shell script at all (an empty scope is never a pass)", _no_shells, True, "resolves to eol=lf and holds"),
        ("a shell script with LF only that does not parse: only `bash -n` in the clone sees it", _new_file("scripts/zz-bad.sh", b"#!/bin/sh\nif true; then\n"), True, "core.autocrlf=true"),
        ("a rule no check needs", _append_rule("*.zz eol=lf"), True, "a rule no check needs"),
        ("a -text rule for a file that holds no carriage return", _append_rule("install.sh -text"), True, "a rule no check needs"),
        ("a -text rule for a file that is not there", _append_rule("scripts/fixtures/zz-gone.txt -text"), True, "a rule no check needs"),
        (".gitattributes deleted in a skill tree", lambda w: os.remove(os.path.join(w, ATTR_FILE)), True, "exists and"),
        (".gitattributes emptied", lambda w: open(os.path.join(w, ATTR_FILE), "w").close(), True, "exists and"),
        ("a line in syntax the reader does not know is a failure, not a rule skipped", _append_rule("[attr]zz -text"), True, "every line of it is read"),
        ("a new file with LF only is accepted (must pass)", _new_file("scripts/fixtures/zz-lf.txt", b"one\ntwo\n"), False, NAME),
        ("a new file with a carriage return and its own -text rule is accepted (must pass)",
         _both(_new_file("scripts/fixtures/zz-crlf.txt", b"one\r\n"), _append_rule("scripts/fixtures/zz-crlf.txt -text")), False, NAME),
    ]
    for word in ("ident", "filter=zz", "working-tree-encoding=UTF-16", "crlf", "-diff"):
        out.append(("an attribute the reader does not know (%s) is a failure, not ignored" % word, _append_rule("*.md " + word), True, "every line of it is read"))
    for pattern, _attrs in REQUIRED_RULES:
        out.append(("the required rule for %s deleted" % pattern, _drop_line(pattern + " "), True, "every required rule"))
    return out
