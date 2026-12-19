# Layer: maintainer
"""The two exclusion lists are literal in sdrlib.py only, and the kill limit is defined once.

`CODE_EXCLUDE` and `TREE_EXCLUDE` decide what the code hash and the gate's tree key ignore; a literal copy of either elsewhere
in a script that uses sdrlib is a second definition that drifts. Judged: every script that imports sdrlib, and (#38) every shipped
script that loads sdrlib by path (`spec_from_file_location` with "sdrlib.py" under one of its arguments), as plan-pipeline.py does:
its whole-directory copy of the code list let code under docs/ owe no barrier since 4.0.1. A path-loader whose first 40 lines
carry the `Layer: maintainer` header line (the repository's own header test, LAYER_RE) is not judged: it never reaches a user's
barrier, and its diffs are a scorer's own choice (run-benchmark.py). Each entry is a regular
expression; the exact strings are read from sdrlib.py by `ast` (so this check cannot drift from the lists), and a tuple, list or set
copy holds each regex as a string constant, so it is found through its members (a single regex, and a string that joins two of them; a
source text that merely quotes one regex inside a longer string, such as a mutant, is not a copy). The
old prefix forms stay detected: a tuple, list or set of strings holding at least three of the four code names, exactly `("specs/",)`,
or a pathspec text such as the exclude magic a diff takes. `KILL_LIMIT` (the gate runner's
bound on killed runs) may be assigned in at most one script; the check passes while the name is absent.
"""

import ast
import importlib.util
import os
import re

COPY = ("scripts",)

CODE_NAMES = ("specs/", "docs/", ".specify/", ".claude/")
LAYER_RE = re.compile(r"^\s*(?:#|//)?\s*Layer: maintainer\s*$", re.M)  # check-consistency.py's header test: a line, not a mention
PATHSPEC_RE = re.compile(r"(?::!|:\(exclude\))\.?(?:specs|docs|specify|claude)\b")


def _strings(node):
    return [e.value for e in node.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]


def exclusion_regexes(lib):
    """The set of the regex strings of TREE_EXCLUDE and CODE_EXCLUDE, read from sdrlib's parsed tree (the starred `*TREE_EXCLUDE` of CODE_EXCLUDE is TREE_EXCLUDE's own entries)."""
    out = set()
    for n in (lib.body if lib is not None else []):
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name) and n.targets[0].id in ("TREE_EXCLUDE", "CODE_EXCLUDE") and isinstance(n.value, (ast.Tuple, ast.List)):
            out |= set(_strings(n.value))  # CODE_EXCLUDE's `*TREE_EXCLUDE` is no string: TREE_EXCLUDE's own assignment holds those
    return out


def literal_copies(tree, regexes=()):
    """[(line, why)] of every literal copy of an exclusion list or of its pathspec text in a parsed script. `regexes` are the exact
    regex strings of sdrlib's two lists (exclusion_regexes)."""
    out = []
    regexes = set(regexes)
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and (n.value in regexes or sum(1 for r in regexes if r in n.value) >= 2):
            out.append((n.lineno, "a string that is a regex of CODE_EXCLUDE or TREE_EXCLUDE, or joins two"))
            continue
        if isinstance(n, (ast.Tuple, ast.List, ast.Set)):
            s = _strings(n)
            if len(set(s) & set(CODE_NAMES)) >= 3:
                out.append((n.lineno, "a literal copy of CODE_EXCLUDE"))
            elif s == ["specs/"] and len(n.elts) == 1:
                out.append((n.lineno, "a literal copy of TREE_EXCLUDE"))
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and PATHSPEC_RE.search(n.value):
            out.append((n.lineno, "the pathspec text of an exclusion list"))
    return out


def assigned(tree, name):
    """The lines where a module-level assignment binds `name`."""
    lines = []
    for n in tree.body:
        targets = n.targets if isinstance(n, ast.Assign) else [n.target] if isinstance(n, ast.AnnAssign) else []
        if any(isinstance(t, ast.Name) and t.id == name for t in targets):
            lines.append(n.lineno)
    return lines


def loads_sdrlib_by_path(tree):
    """True when the syntax tree calls `spec_from_file_location` (a name or an attribute) with the string "sdrlib.py" in any node
    under one of its arguments (every path-loader nests it inside `os.path.join(...)`)."""
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        fn = n.func
        name = fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else None
        if name != "spec_from_file_location":
            continue
        for arg in list(n.args) + [k.value for k in n.keywords]:
            if any(isinstance(m, ast.Constant) and m.value == "sdrlib.py" for m in ast.walk(arg)):
                return True
    return False


def shipped_path_loaders(ctx, skip=()):
    """{file name: tree} of every scripts/*.py (sdrlib.py and `skip` excepted) that loads sdrlib by path and does not say
    the `Layer: maintainer` header line (LAYER_RE) in its first 40 lines; a script that merely mentions the words is judged."""
    out = {}
    for f in ctx.script_files():
        if not f.endswith(".py") or f == "sdrlib.py" or f in skip:
            continue
        tree = ctx.parse("scripts/" + f)
        head = "\n".join((ctx.read("scripts", f) or "").splitlines()[:40])
        if tree is not None and not LAYER_RE.search(head) and loads_sdrlib_by_path(tree):
            out[f] = tree
    return out


def _shared():
    spec = importlib.util.spec_from_file_location("sdr_kernel_bootstrap_shared", os.path.join(os.path.dirname(os.path.abspath(__file__)), "kernel_bootstrap.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run(ctx):
    found = _shared().importers(ctx)
    trees = {f: tree for f, _t, tree in found}
    # #38: the scope is the importers of sdrlib plus the shipped scripts that load it by path (plan-pipeline.py); a maintainer
    # path-loader is not judged, because only shipped scripts reach a user's barrier. Both checks below use this one set.
    trees.update(shipped_path_loaders(ctx, skip=trees))
    lib = ctx.parse("scripts/sdrlib.py")
    rx = exclusion_regexes(lib)
    bad = ["scripts/%s:%d: %s outside sdrlib.py" % (f, ln, why) for f, t in sorted(trees.items()) for ln, why in literal_copies(t, rx)]
    if not rx:
        bad.append("sdrlib.py has no readable regex list: the check cannot tell a copy")
    missing = [n for n in ("CODE_EXCLUDE", "TREE_EXCLUDE") if lib is None or len(assigned(lib, n)) != 1]
    ctx.check("CODE_EXCLUDE and TREE_EXCLUDE are defined once, in sdrlib.py, and copied nowhere", bool(trees) and not bad and not missing,
              "\n".join(bad + ["sdrlib.py does not assign %s exactly once" % n for n in missing]) or "found no script that imports sdrlib")
    where = ["scripts/%s:%d" % (f, ln) for f, t in sorted(trees.items()) for ln in assigned(t, "KILL_LIMIT")]
    ctx.check("KILL_LIMIT is defined once", len(where) <= 1, "assigned in %s" % ", ".join(where))


def _add(name, text):
    def go(w):
        with open(os.path.join(w, "scripts", name), "w", encoding="utf-8") as fh:
            fh.write(text)
    return go


def plants(ctx):
    return [
        ("a literal copy of CODE_EXCLUDE in another script (K-PD-56)", _add("zzcopy.py", "import sdrlib\nEXCL = ('specs/', 'docs/', '.specify/', '.claude/')\nprint(EXCL, sdrlib)\n"), True, "defined once"),
        ("a list copy of three of its names", _add("zzlist.py", "import sdrlib\nprint(['docs/', '.claude/', 'specs/', 'node_modules/'], sdrlib)\n"), True, "defined once"),
        ("a literal copy of TREE_EXCLUDE", _add("zztree.py", "import sdrlib\nprint(('specs/',), sdrlib)\n"), True, "defined once"),
        ("the pathspec text of the list", _add("zzspec.py", "import sdrlib\nprint(['git', 'diff', ':!specs', ':!docs'], sdrlib)\n"), True, "defined once"),
        ("a tuple copy of two regexes of the new lists (W1)", _add("zznt.py", "import sdrlib\nprint((r'specs/[^/]+/[^/]+\\.md', r'docs/(?:[^/]+/)*[^/]+\\.md'), sdrlib)\n"), True, "defined once"),
        ("a list copy of the regexes", _add("zznl.py", "import sdrlib\nprint([r'docs/process/[^/]+\\.json', r'\\.specify/feature\\.json'], sdrlib)\n"), True, "defined once"),
        ("a set copy of the regexes", _add("zzns.py", "import sdrlib\nprint({r'specs/[^/]+/gate-receipt\\.json', r'\\.specify/memory/[^/]+\\.md'}, sdrlib)\n"), True, "defined once"),
        ("a joined string of the regexes", _add("zznj.py", "import sdrlib\nprint(r'specs/[^/]+/[^/]+\\.md|docs/(?:[^/]+/)*[^/]+\\.md', sdrlib)\n"), True, "defined once"),
        ("a single regex string", _add("zzn1.py", "import sdrlib\nprint(r'\\.specify/feature\\.json', sdrlib)\n"), True, "defined once"),
        ("one unrelated regex-like tuple is a clean control (must pass)", _add("zznc.py", "import sdrlib\nprint((r'src/[^/]+\\.md', r'docs/'), sdrlib)\n"), False, "defined once"),
        ("two names of the list in a tuple are not a copy (must pass)", _add("zztwo.py", "import sdrlib\nprint(('docs/', 'src/'), sdrlib)\n"), False, "defined once"),
        ("KILL_LIMIT assigned in two scripts", lambda w: (_add("zzk1.py", "import sdrlib\nKILL_LIMIT = 4\nprint(KILL_LIMIT, sdrlib)\n")(w), _add("zzk2.py", "import sdrlib\nKILL_LIMIT = 5\nprint(KILL_LIMIT, sdrlib)\n")(w)), True, "KILL_LIMIT"),
        ("KILL_LIMIT assigned in one script is fine (must pass), whatever script already holds it (K-B0)",
         lambda w: (_drop_kill_limit(w), _add("zzk3.py", "import sdrlib\nKILL_LIMIT = 4\nprint(KILL_LIMIT, sdrlib)\n")(w)), False, "KILL_LIMIT"),
        ("a path-loaded sdrlib user with the barrier's old pathspec (#38)", _add("zzpath.py", _PATH_LOADER), True, "defined once"),
        ("a path-loaded shipped script that only mentions the maintainer words in a docstring is judged (#38)",
         _add("zzpathd.py", '"""Not a Layer: maintainer script, it only says the words."""\n' + _PATH_LOADER), True, "defined once"),
        ("a maintainer script that loads sdrlib by path is not judged (must pass)", _add("zzpathm.py", "# Layer: maintainer\n" + _PATH_LOADER), False, "defined once"),
        ("sdrlib.py without CODE_EXCLUDE", lambda w: _sub_line(w, "CODE_EXCLUDE = (", "CODE_EXCLUDE_GONE = ("), True, "defined once"),
    ]


_PATH_LOADER = ("import importlib.util\nimport os\n"
                "spec = importlib.util.spec_from_file_location(\"sdrlib\", os.path.join(os.path.dirname(os.path.abspath(__file__)), \"sdrlib.py\"))\n"
                "print([\"git\", \"diff\", \"--\", \".\", \":!docs\", \":!specs\"], spec)\n")


def _drop_kill_limit(w):
    """Remove every module-level `KILL_LIMIT = ...` line of the copy's scripts (gate-run.py holds the real one), so a plant that adds
    one assignment tests "one" and not "one more"."""
    for f in sorted(os.listdir(os.path.join(w, "scripts"))):
        path = os.path.join(w, "scripts", f)
        if f.endswith(".py") and os.path.isfile(path):
            with open(path, encoding="utf-8", newline="") as fh:
                text = fh.read()
            new = re.sub(r"(?m)^KILL_LIMIT\s*=.*$", "pass", text)
            if new != text:
                with open(path, "w", encoding="utf-8", newline="") as fh:
                    fh.write(new)


def _sub_line(w, old, new):
    path = os.path.join(w, "scripts", "sdrlib.py")
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    if old not in text:
        raise RuntimeError("plant: %r not found in sdrlib.py" % old)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text.replace(old, new, 1))
