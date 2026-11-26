# Layer: maintainer
"""The conversion guards read the fixture they own, and no tree another lane rebuilds.

`scripts/check-conversion-guards.py` builds every throwaway project from one frozen tree, `scripts/fixtures/conversion/state/`.
It used to build them from the benchmark's `state` base, which the benchmark rewrites whenever its scenarios change: when that base
became seven features under `specs/`, five guards (W1 to W4, F7) asserted against a tree they did not own and went red, with no
line of the guards' own changing. Four things are checked, each as its own verdict, and a source that cannot be read is a failure,
never an empty pass:

1. the guard script parses, and no string in it outside a docstring has a path component named `benchmark`;
2. the script's `BASE`, read from the imported module and followed through every symlink, is a directory inside
   scripts/fixtures/conversion and not inside the benchmark's directory;
3. the fixture is what the guards assume: `docs/ROADMAP.md` and `docs/roadmap.txt` present, no `specs/`, `.specify/`, `.claude/` or
   `.git` (W2 and W4 read "nothing started" off the unmodified tree, and W1 adds the one feature in flight itself);
4. the fixture holds no symlink (a link out of it is a read of a tree it does not hold).

Check 2 is the mechanism, check 1 the cheap early refusal; a path built from pieces (`"bench" + "mark"`) passes the second only if
it truly resolves outside the benchmark's directory.
"""

import ast
import importlib.util
import os
import re

COPY = ("scripts/check-conversion-guards.py", "scripts/fixtures/conversion")

GUARDS = "scripts/check-conversion-guards.py"
FIXTURE_REL = "scripts/fixtures/conversion"
LANE_B_TREE = "benchmark"
MUST_HAVE = ("docs/ROADMAP.md", "docs/roadmap.txt")
MUST_NOT_HAVE = ("specs", ".specify", ".claude", ".git")
NAME = "conversion guards"
# `benchmark/...`, `.../benchmark` or the bare word as a whole string, either slash; the word inside prose ("the benchmark's") is not a path.
NAMES_TREE = re.compile(r"(?<![\w-])%s[\\/]|[\\/]%s(?![\w-])|^%s$" % ((LANE_B_TREE,) * 3), re.I)


def _docstring_nodes(tree):
    """The Constant nodes that are a module's, a class's or a function's docstring (prose may name the benchmark; code may not)."""
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
                out.add(id(body[0].value))
    return out


def _literal_reads(tree):
    """The string constants outside docstrings that have a path component equal to `benchmark` (either slash)."""
    skip = _docstring_nodes(tree)
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip:
            if NAMES_TREE.search(node.value):
                hits.append("line %d: %r" % (node.lineno, node.value[:60]))
    return hits


def _base_of(path):
    """The guard module's BASE, from an import of the file (its main() is guarded, so importing runs no case). (value, problem)."""
    try:
        spec = importlib.util.spec_from_file_location("sdr_conversion_guards_under_test", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - a guard script that cannot be imported is a failed check
        return None, "importing it raised %s: %s" % (type(exc).__name__, exc)
    base = getattr(mod, "BASE", None)
    if not isinstance(base, str) or not base:
        return None, "it defines no BASE path"
    return base, ""


def _inside(path, parent):
    path, parent = os.path.realpath(path), os.path.realpath(parent)
    return path == parent or path.startswith(parent + os.sep)


def _walk_fixture(base):
    """([relative paths of every entry], [symlinks]) under the fixture, links not followed."""
    names, links = [], []
    for r, dirs, files in os.walk(base):
        for n in sorted(dirs + files):
            p = os.path.join(r, n)
            rel = os.path.relpath(p, base).replace(os.sep, "/")
            names.append(rel)
            if os.path.islink(p):
                links.append(rel)
    return names, links


def run(ctx):
    tree = ctx.parse(GUARDS)
    reads = _literal_reads(tree) if tree is not None else ["%s could not be parsed" % GUARDS]
    ctx.check("%s: %s names no path under the benchmark's directory outside its docstrings" % (NAME, GUARDS), tree is not None and not reads,
              "; ".join(reads[:4]))

    base, problem = _base_of(os.path.join(ctx.root, *GUARDS.split("/")))
    fixture = os.path.join(ctx.root, *FIXTURE_REL.split("/"))
    where = ""
    ok = base is not None and os.path.isdir(base) and _inside(base, fixture) and not _inside(base, os.path.join(ctx.root, LANE_B_TREE))
    if base is None:
        where = problem
    elif not os.path.isdir(base):
        where = "BASE %s is not a directory" % base
    elif not _inside(base, fixture):
        where = "BASE resolves to %s, outside %s" % (os.path.realpath(base), FIXTURE_REL)
    elif _inside(base, os.path.join(ctx.root, LANE_B_TREE)):
        where = "BASE resolves to %s, inside the benchmark's directory" % os.path.realpath(base)
    ctx.check("%s: BASE is a directory inside %s that does not resolve into %s/" % (NAME, FIXTURE_REL, LANE_B_TREE), ok, where)
    if not ok:
        return

    names, links = _walk_fixture(base)
    lacks = [m for m in MUST_HAVE if m not in names]
    extra = [n for n in names if n.split("/")[0] in MUST_NOT_HAVE]
    ctx.check("%s: the fixture holds %s and none of %s (%d entries)" % (NAME, " and ".join(MUST_HAVE), ", ".join(MUST_NOT_HAVE), len(names)),
              not lacks and not extra, "; ".join(["lacks " + m for m in lacks] + ["holds " + e for e in extra[:4]]))
    ctx.check("%s: the fixture holds no symlink" % NAME, not links, "; ".join(links[:4]))


def _guards_edit(old, new):
    def go(w):
        path = os.path.join(w, "scripts", "check-conversion-guards.py")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        assert old in text, old
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text.replace(old, new, 1))
    return go


def _guards_append(text):
    def go(w):
        with open(os.path.join(w, "scripts", "check-conversion-guards.py"), "a", encoding="utf-8") as fh:
            fh.write(text)
    return go


def _benchmark_tree(w):
    os.makedirs(os.path.join(w, "benchmark", "fixture", "state", "docs"), exist_ok=True)
    for name in MUST_HAVE:
        with open(os.path.join(w, "benchmark", "fixture", "state", name), "w", encoding="utf-8") as fh:
            fh.write("# x\n")


def _fixture_file(w, rel, text="x\n"):
    path = os.path.join(w, *FIXTURE_REL.split("/"), "state", *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def _base_back_in_benchmark(w):
    _guards_edit('BASE = os.path.join(HERE, "fixtures", "conversion", "state")',
                 'BASE = os.path.join(os.path.dirname(HERE), "benchmark", "fixture", "state")')(w)


def _base_built_from_pieces(w):
    _benchmark_tree(w)
    _guards_edit('BASE = os.path.join(HERE, "fixtures", "conversion", "state")',
                 'BASE = os.path.join(os.path.dirname(HERE), "bench" + "mark", "fixture", "state")')(w)


def _symlinked_fixture(w):
    _benchmark_tree(w)
    state = os.path.join(w, *FIXTURE_REL.split("/"), "state")
    for r, dirs, files in os.walk(state, topdown=False):
        for n in files:
            os.remove(os.path.join(r, n))
        for n in dirs:
            os.rmdir(os.path.join(r, n))
    os.rmdir(state)
    os.symlink(os.path.join(w, "benchmark", "fixture", "state"), state)  # a link to a throwaway directory inside this copy


def _base_in_another_fixture(w):
    other = os.path.join(w, "scripts", "fixtures", "other", "docs")
    os.makedirs(other)
    for name in MUST_HAVE:
        with open(os.path.join(w, "scripts", "fixtures", "other", name), "w", encoding="utf-8") as fh:
            fh.write("# x\n")
    _guards_edit('"fixtures", "conversion", "state")', '"fixtures", "other")')(w)


def _second_read(w):
    _guards_append('\n\ndef second_base():\n    return os.path.join(HERE, "..", "benchmark", "fixture", "state-inflight")\n')(w)


def _slash_string(w):
    _guards_append('\n\nOTHER = "benchmark/fixture/state"\n')(w)


def _bare_piece(w):
    _guards_append('\n\nPIECE = os.path.join(HERE, "..", "benchmark")\n')(w)


def _backslash_leading(w):
    _guards_append('\n\nOTHER = "..\\\\benchmark"\n')(w)


def _backslash_string(w):
    _guards_append('\n\nOTHER = "benchmark\\\\fixture"\n')(w)


def _import_raises(w):
    _guards_append("\n\nraise RuntimeError('boom')\n")(w)


def _guards_gone(w):
    os.remove(os.path.join(w, "scripts", "check-conversion-guards.py"))


def _no_base(w):
    _guards_edit("BASE = os.path.join(", "NOT_BASE = os.path.join(")(w)


def _base_missing_dir(w):
    _guards_edit('"fixtures", "conversion", "state")', '"fixtures", "conversion", "state-elsewhere")')(w)


def _fixture_gets_specs(w):
    _fixture_file(w, "specs/pauta-item-voting/spec.md")


def _fixture_gets_specify(w):
    _fixture_file(w, ".specify/feature.json", "{}\n")


def _fixture_loses_txt(w):
    os.remove(os.path.join(w, *FIXTURE_REL.split("/"), "state", "docs", "roadmap.txt"))


def _fixture_inner_link(w):
    os.symlink("ROADMAP.md", os.path.join(w, *FIXTURE_REL.split("/"), "state", "docs", "alias.md"))


def _docstring_names_benchmark(w):
    _guards_edit('"""Exercise every path', '"""Not benchmark/fixture/state; exercise every path')(w)


def _comment_names_benchmark(w):
    _guards_append("\n# the old base was benchmark/fixture/state\n")(w)


def _note_added(w):
    _fixture_file(w, "docs/notes.md", "# a plain note\n")


def plants(ctx):
    return [
        ("BASE pointed back at the benchmark's state base", _base_back_in_benchmark, True, "conversion guards"),
        ("BASE built from two string halves that resolve into the benchmark", _base_built_from_pieces, True, "BASE is a directory"),
        ("BASE pointed at a directory of another lane's fixtures, with the same two files", _base_in_another_fixture, True, "BASE is a directory"),
        ("the fixture directory replaced by a link into the benchmark", _symlinked_fixture, True, "conversion guards"),
        ("a second read of a benchmark path in a function", _second_read, True, "names no path under the benchmark"),
        ("a benchmark path in a string (forward slashes)", _slash_string, True, "names no path under the benchmark"),
        ("the word `benchmark` alone as a path piece", _bare_piece, True, "names no path under the benchmark"),
        ("a benchmark path ending in the directory name (backslashes)", _backslash_leading, True, "names no path under the benchmark"),
        ("a benchmark path in a string (backslashes)", _backslash_string, True, "names no path under the benchmark"),
        ("the guard script cannot be imported", _import_raises, True, "BASE is a directory"),
        ("the guard script is gone", _guards_gone, True, "conversion guards"),
        ("the guard script defines no BASE", _no_base, True, "BASE is a directory"),
        ("BASE names a directory that does not exist", _base_missing_dir, True, "BASE is a directory"),
        ("the fixture grows a specs/ directory", _fixture_gets_specs, True, "the fixture holds"),
        ("the fixture grows a .specify/ directory", _fixture_gets_specify, True, "the fixture holds"),
        ("the fixture loses docs/roadmap.txt", _fixture_loses_txt, True, "the fixture holds"),
        ("a symlink inside the fixture", _fixture_inner_link, True, "no symlink"),
        ("a docstring that names the benchmark is prose, not a read (must pass)", _docstring_names_benchmark, False, "conversion guards"),
        ("a comment that names the benchmark is prose, not a read (must pass)", _comment_names_benchmark, False, "conversion guards"),
        ("an extra plain note in the fixture's docs is not a fault (must pass)", _note_added, False, "conversion guards"),
    ]
