# Layer: maintainer
"""What keeps the shipped scripts runnable on native Windows: rules over every `.py` of install.sh's REQUIRED_SCRIPTS.

Each rule reads calls (`ast`), never text, so a string that holds the words is never a hit; the shipped set is read from install.sh at run
time, never typed. A site a rule cannot judge (a mode that is not a string literal, a `**` keyword argument) is a failure unless it is
listed below with its reason: a unit that could not be read is never a pass (lesson 6). A listed site that no longer exists is a failure
too, so a listing cannot outlive its reason.

- Text modes (memo 2.10, R2.9): a text `open` / `io.open` / `os.fdopen` that writes (a mode with w, a, x or +) names `encoding` and
  `newline="\\n"`; one that reads names `encoding` and no `newline`. Without them a Windows run reads cp1252 and writes CRLF.
- Name patterns (addendum C.2): no `glob.glob`, `glob.iglob`, `fnmatch.fnmatch` or `fnmatch.filter` call: on native Windows they fold case
  (`ROADMAP-*.md` takes `roadmap-history.md`); `sdrlib.names_matching` or `fnmatch.fnmatchcase` is the case-sensitive form.
- Printed paths (addendum D.2): an `os.path.relpath` call is the receiver of `.replace(os.sep, "/")` (or inside sdrlib's `rel_shown`), so a
  path a script prints is spelled with `/` on every system.
- Links (addendum D.4): no `os.path.islink` or `stat.S_ISLNK` call outside sdrlib's `is_link` and the body of the one inline `def is_link`
  of status-block.py and of write-agents.py (the run-time non-importers): `os.path.islink` does not see a junction.
- No inline NOT RUN (addendum B.2): no `def posix_only`, `def windows_only` or `def not_run_suffix`, and no string holding `NOT RUN on
  native Windows`, `NOT RUN on POSIX` or `not run on native Windows`, in a shipped `.py` other than sdrlib.py: sdrlib is the one printer.
- The Windows case table's `posixOnlyScripts` (addendum B.2, R3.4) is absent or empty: no shipped selftest leaves the Windows run whole.
"""

import ast
import importlib.util
import json
import os

COPY = ("scripts", "install.sh")

TABLE = "scripts/fixtures/pipeline/required-cases-windows.json"
LIBRARY = "sdrlib.py"
INLINE_IS_LINK = ("status-block.py", "write-agents.py")   # the run-time non-importers that carry the one inline `def is_link`
PATTERN_CALLS = ("glob.glob", "glob.iglob", "fnmatch.fnmatch", "fnmatch.filter")
LINK_CALLS = ("os.path.islink", "stat.S_ISLNK")
TEXT_CALLS = ("open", "io.open", "os.fdopen")
NOT_RUN_DEFS = ("posix_only", "windows_only", "not_run_suffix")
NOT_RUN_WORDS = ("NOT RUN on native Windows", "NOT RUN on POSIX", "not run on native Windows")

# (script, the call as ast.unparse prints it, why it is allowed). Each must still exist.
TEXT_LISTED = (
    ("test-edit-guard.py", "open(full, mode, **{} if mode == 'wb' else {'encoding': 'utf-8', 'newline': '\\n'})",
     "selftest fixture writer: the mode is chosen per body, and the text branch passes encoding and newline=\"\\n\" through **kwargs"),
)
PATTERN_LISTED = (
    ("status-block.py", "glob.glob(os.path.join(d, pat))",
     "the reference the inline `names_matching` is compared with (selftest; no run-time path)"),
)
RELPATH_LISTED = (
    ("convert-to-multi.py", "os.path.relpath(p, root)", "the journal's relative paths (not shown; convert-to-multi is never run on Windows today)"),
    ("convert-to-multi.py", "os.path.relpath(src, root)", "a pathspec handed to git mv (not shown)"),
    ("convert-to-multi.py", "os.path.relpath(dst, root)", "a pathspec handed to git mv (not shown)"),
    ("speckit-gate.py", "os.path.relpath(os.path.join(here, n), over)", "a fixture copy's relative path (not shown)"),
    ("speckit-gate.py", "os.path.relpath(os.path.join(here, n), whole)", "a fixture copy's relative path (not shown)"),
    ("speckit-seed.py", "os.path.relpath(os.path.join(top, n), path)", "selftest of the pointer worktree: compared with os.sep on its own system"),
)


def _shipped(ctx):
    """([(name, tree)], problem) for every `.py` of install.sh's REQUIRED_SCRIPTS (read through shipped_paths.required_scripts)."""
    spec = importlib.util.spec_from_file_location("sdr_windows_port_shipped", os.path.join(os.path.dirname(os.path.abspath(__file__)), "shipped_paths.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    names, problem = mod.required_scripts(ctx.read("install.sh"))
    py = [n for n in names if n.endswith(".py")]
    if problem or not py:
        return [], problem or "REQUIRED_SCRIPTS lists no .py"
    out, bad = [], []
    for n in py:
        tree = ctx.parse("scripts/" + n)
        if tree is None:
            bad.append(n)
        else:
            out.append((n, tree))
    return out, ("cannot read or parse: " + ", ".join(bad)) if bad else ""


def _dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return ""


def _resolver(tree):
    """A function giving a call's dotted name with the file's imports resolved (`import glob as g`, `from os.path import islink`)."""
    alias = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.asname:
                    alias[a.asname] = a.name
        elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
            for a in n.names:
                alias[a.asname or a.name] = n.module + "." + a.name

    def full(func):
        head, _, rest = _dotted(func).partition(".")
        return (alias.get(head, head) + ("." + rest if rest else "")) if head else ""
    return full


def _calls(tree):
    """[(call, the names of the functions that enclose it, outermost first, its parent node)]."""
    out = []

    def walk(node, defs, parent):
        for ch in ast.iter_child_nodes(node):
            inner = defs + [ch.name] if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)) else defs
            if isinstance(ch, ast.Call):
                out.append((ch, defs, node))
            walk(ch, inner, ch)
    walk(tree, [], None)
    return out


def _kw(call, name):
    return next((k.value for k in call.keywords if k.arg == name), None)


def _site(name, call):
    return "scripts/%s:%d: %s" % (name, call.lineno, ast.unparse(call)[:120])


def _listed(name, call, table):
    text = ast.unparse(call)
    return any(f == name and c == text for f, c, _why in table)


def _stale(found_listed, table):
    return ["listed but not found (remove the listing): scripts/%s: %s" % (f, c) for f, c, _w in table if (f, c) not in found_listed]


def text_sites(name, tree):
    """{rule: [site]} for the four text rules, plus 'unjudged' for a mode or keyword the rules cannot read; and the listed sites seen."""
    full = _resolver(tree)
    out = {"write-encoding": [], "write-newline": [], "read-encoding": [], "read-newline": [], "unjudged": []}
    seen = set()
    for call, _defs, _parent in _calls(tree):
        if full(call.func) not in TEXT_CALLS:
            continue
        mode = _kw(call, "mode") if _kw(call, "mode") is not None else (call.args[1] if len(call.args) >= 2 else None)
        if _listed(name, call, TEXT_LISTED):
            seen.add((name, ast.unparse(call)))
            continue
        if mode is not None and not (isinstance(mode, ast.Constant) and isinstance(mode.value, str)) or any(k.arg is None for k in call.keywords):
            out["unjudged"].append(_site(name, call))
            continue
        m = mode.value if mode is not None else "r"
        if "b" in m:
            continue
        nl = _kw(call, "newline")
        if any(ch in m for ch in "wax+"):
            if _kw(call, "encoding") is None:
                out["write-encoding"].append(_site(name, call))
            if not (isinstance(nl, ast.Constant) and nl.value == "\n"):
                out["write-newline"].append(_site(name, call))
        else:
            if _kw(call, "encoding") is None:
                out["read-encoding"].append(_site(name, call))
            if nl is not None:
                out["read-newline"].append(_site(name, call))
    return out, seen


def pattern_sites(name, tree):
    """(refused sites, listed sites seen, fnmatch.fnmatchcase sites: allowed, returned for the reviewer's listing)."""
    full = _resolver(tree)
    bad, seen, case = [], set(), []
    for call, _defs, _parent in _calls(tree):
        d = full(call.func)
        if d == "fnmatch.fnmatchcase":
            case.append(_site(name, call))
        if d not in PATTERN_CALLS:
            continue
        if _listed(name, call, PATTERN_LISTED):
            seen.add((name, ast.unparse(call)))
        else:
            bad.append(_site(name, call))
    return bad, seen, case


def relpath_sites(name, tree):
    full = _resolver(tree)
    bad, seen = [], set()
    for call, defs, parent in _calls(tree):
        if full(call.func) != "os.path.relpath":
            continue
        if name == LIBRARY and defs[-1:] == ["rel_shown"]:
            continue
        # the receiver of .replace(os.sep, "/"): parent is the Attribute `replace` of the outer call
        if isinstance(parent, ast.Attribute) and parent.attr == "replace" and parent.value is call:
            outer = next((c for c, _d, _p in _calls(tree) if c.func is parent), None)
            if outer is not None and len(outer.args) == 2 and _dotted(outer.args[0]) == "os.sep" \
                    and isinstance(outer.args[1], ast.Constant) and outer.args[1].value == "/":
                continue
        if _listed(name, call, RELPATH_LISTED):
            seen.add((name, ast.unparse(call)))
        else:
            bad.append(_site(name, call))
    return bad, seen


def link_sites(name, tree):
    full = _resolver(tree)
    bad = []
    inline = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "is_link"]
    for call, defs, _parent in _calls(tree):
        if full(call.func) not in LINK_CALLS:
            continue
        if name == LIBRARY and defs[-1:] == ["is_link"]:
            continue
        if name in INLINE_IS_LINK and defs == ["is_link"] and len(inline) == 1:
            continue
        bad.append(_site(name, call))
    return bad


def not_run_sites(name, tree):
    if name == LIBRARY:
        return []
    bad = []
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in NOT_RUN_DEFS:
            bad.append("scripts/%s:%d: def %s" % (name, n.lineno, n.name))
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and any(w in n.value for w in NOT_RUN_WORDS):
            bad.append("scripts/%s:%d: a string holding %r" % (name, n.lineno, next(w for w in NOT_RUN_WORDS if w in n.value)))
    return bad


def run(ctx):
    shipped, problem = _shipped(ctx)
    ctx.check("windows_port: install.sh's REQUIRED_SCRIPTS names .py scripts and each parses (%d)" % len(shipped), not problem and bool(shipped), problem)
    text = {k: [] for k in ("write-encoding", "write-newline", "read-encoding", "read-newline", "unjudged")}
    pattern, relpath, link, inline = [], [], [], []
    seen_text, seen_pattern, seen_relpath = set(), set(), set()
    for name, tree in shipped:
        got, seen = text_sites(name, tree)
        for k in text:
            text[k] += got[k]
        seen_text |= seen
        bad, seen, _case = pattern_sites(name, tree)
        pattern += bad
        seen_pattern |= seen
        bad, seen = relpath_sites(name, tree)
        relpath += bad
        seen_relpath |= seen
        link += link_sites(name, tree)
        inline += not_run_sites(name, tree)
    judged = bool(shipped)
    ctx.check("windows_port: a text write names encoding (memo 2.10)", judged and not text["write-encoding"], "\n".join(text["write-encoding"]))
    ctx.check("windows_port: a text write names newline=\"\\n\" (memo 2.10)", judged and not text["write-newline"], "\n".join(text["write-newline"]))
    ctx.check("windows_port: a text read names encoding (memo 2.10)", judged and not text["read-encoding"], "\n".join(text["read-encoding"]))
    ctx.check("windows_port: a text read names no newline (R2.9)", judged and not text["read-newline"], "\n".join(text["read-newline"]))
    ctx.check("windows_port: every text open's mode and keywords can be read, or the site is listed with its reason",
              judged and not text["unjudged"] and not _stale(seen_text, TEXT_LISTED), "\n".join(text["unjudged"] + _stale(seen_text, TEXT_LISTED)))
    ctx.check("windows_port: no case-folding name pattern (glob.glob, glob.iglob, fnmatch.fnmatch, fnmatch.filter) outside its listed site (addendum C.2)",
              judged and not pattern and not _stale(seen_pattern, PATTERN_LISTED), "\n".join(pattern + _stale(seen_pattern, PATTERN_LISTED)))
    ctx.check("windows_port: every os.path.relpath a script prints is spelled with / (rel_shown, or .replace(os.sep, \"/\")), or listed (addendum D.2)",
              judged and not relpath and not _stale(seen_relpath, RELPATH_LISTED), "\n".join(relpath + _stale(seen_relpath, RELPATH_LISTED)))
    ctx.check("windows_port: no bare os.path.islink or stat.S_ISLNK call outside is_link (a junction is a link too; addendum D.4)",
              judged and not link, "\n".join(link))
    ctx.check("windows_port: no inline posix_only, windows_only, not_run_suffix or NOT RUN text outside sdrlib.py (addendum B.2)",
              judged and not inline, "\n".join(inline))
    raw = ctx.read(*TABLE.split("/"))
    try:
        table = json.loads(raw) if raw is not None else None
        why = "" if isinstance(table, dict) else "%s cannot be read as a JSON object" % TABLE
    except ValueError as exc:
        table, why = None, "%s is not JSON: %s" % (TABLE, exc)
    member = table.get("posixOnlyScripts") if isinstance(table, dict) else None
    if not why and member is not None and member != {}:
        why = "posixOnlyScripts must be absent or empty: %s" % json.dumps(member)
    ctx.check("windows_port: the Windows case table's posixOnlyScripts is absent or empty (no shipped selftest leaves the Windows run; addendum B.2)",
              not why, why)


def _append(rel, code):
    def go(w):
        with open(os.path.join(w, *rel.split("/")), "a", encoding="utf-8", newline="\n") as fh:
            fh.write("\n\n" + code)
    return go


def _replace(rel, old, new):
    def go(w):
        path = os.path.join(w, *rel.split("/"))
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        if text.count(old) != 1:
            raise AssertionError("plant anchor %r occurs %d times in %s" % (old, text.count(old), rel))
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text.replace(old, new))
    return go


def _table_member(w):
    path = os.path.join(w, *TABLE.split("/"))
    with open(path, encoding="utf-8") as fh:
        table = json.load(fh)
    table["posixOnlyScripts"] = {"lessons.py": "a planted entry"}
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(table, fh, indent=2)


def plants(ctx):
    t = "scripts/destructive-scan.py"
    return [
        ("WP-1 a text write without encoding", _append(t, "def _zz(p):\n    with open(p, \"w\", newline=\"\\n\") as fh:\n        fh.write(\"x\")\n"), True,
         "a text write names encoding"),
        ("WP-2 a text write without newline", _append(t, "def _zz(p):\n    with open(p, \"a\", encoding=\"utf-8\") as fh:\n        fh.write(\"x\")\n"), True,
         "a text write names newline"),
        ("WP-3 a text read without encoding", _append(t, "def _zz(p):\n    return open(p).read()\n"), True, "a text read names encoding"),
        ("WP-4 a text read that names newline", _append(t, "def _zz(p):\n    return open(p, encoding=\"utf-8\", newline=\"\").read()\n"), True,
         "a text read names no newline"),
        ("WP-5 glob.glob put back in check-roadmap", _replace("scripts/check-roadmap.py", "sdrlib.names_matching(docs, \"ROADMAP-*.md\")",
                                                             "glob.glob(os.path.join(docs, \"ROADMAP-*.md\"))"), True, "no case-folding name pattern"),
        ("WP-6 a printed relpath without the slash", _replace("scripts/check-roadmap.py", "rm = sdrlib.rel_shown(path, root)", "rm = os.path.relpath(path, root)"),
         True, "every os.path.relpath a script prints"),
        ("WP-7 a bare os.path.islink back in plan-pipeline", _replace("scripts/plan-pipeline.py", "    if sdrlib.is_link(path):\n        raise RuntimeError(\"%s is a symbolic link: the record",
                                                                      "    if os.path.islink(path):\n        raise RuntimeError(\"%s is a symbolic link: the record"), True, "no bare os.path.islink"),
        ("WP-8 an inline posix_only in a shipped selftest", _append("scripts/status-block.py", "def posix_only(facility, case):\n    return False\n"), True,
         "no inline posix_only"),
        ("WP-9 a posixOnlyScripts entry added to the Windows table", _table_member, True, "posixOnlyScripts is absent or empty"),
    ]
