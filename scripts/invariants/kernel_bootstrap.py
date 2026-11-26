# Layer: maintainer
"""Every script that imports sdrlib starts with sdrlib's bootstrap block, byte for byte, before any other import.

The block puts the script's own directory on sys.path, imports the module and exits 2 `cannot import sdrlib` on any failure,
so a script also runs under `python3 -I`. The scope is "importers of sdrlib" (an `ast` import, not text), so a new importer is
judged the day it lands and an old script is not. This plug-in also defines which files are importers: the other kernel
plug-ins and `check-kernel.py` load it for that one definition.
"""

import ast
import importlib.util
import os
import re

COPY = ("scripts",)


def imports_sdrlib(tree):
    """True when the syntax tree imports the module `sdrlib` (an `ast` import of any form, wherever it sits)."""
    for n in ast.walk(tree):
        if isinstance(n, ast.Import) and any(a.name.split(".")[0] == "sdrlib" for a in n.names):
            return True
        if isinstance(n, ast.ImportFrom) and n.level == 0 and (n.module or "").split(".")[0] == "sdrlib":
            return True
    return False


def importers(ctx):
    """[(file name, text, tree)] of every scripts/*.py (sdrlib.py itself excepted) that imports sdrlib, sorted by name. A script
    that cannot be read or parsed is already one failed check (ctx.parse) and is not listed."""
    out = []
    for f in ctx.script_files():
        if not f.endswith(".py") or f == "sdrlib.py":
            continue
        tree = ctx.parse("scripts/" + f)
        if tree is not None and imports_sdrlib(tree):
            out.append((f, ctx.read("scripts", f) or "", tree))
    return out


def load_sdrlib(root):
    """(module, why): scripts/sdrlib.py of `root` imported by path under a private name, without writing bytecode."""
    path = os.path.join(root, "scripts", "sdrlib.py")
    if not os.path.isfile(path):
        return None, "scripts/sdrlib.py does not exist"
    import sys
    sys.dont_write_bytecode = True
    try:
        spec = importlib.util.spec_from_file_location("sdrlib_under_check_%d" % abs(hash(root)), path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod, ""
    except Exception as exc:  # a module that cannot be imported is a failure, not a skip
        return None, "scripts/sdrlib.py cannot be imported: %s" % exc


def run(ctx):
    mod, why = load_sdrlib(ctx.root)
    block = getattr(mod, "BOOTSTRAP_BLOCK", None) if mod is not None else None
    found = importers(ctx)
    bad = []
    for f, text, tree in found:
        at = text.find(block) if block else -1
        if at < 0:
            bad.append("scripts/%s does not carry the bootstrap block byte-identically" % f)
            continue
        first = min([n.lineno for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))] or [0])
        start = text.count("\n", 0, at) + 1  # the line of the marker comment
        if first != start + 1:
            bad.append("scripts/%s imports something before the bootstrap block (line %d, the block starts at %d)" % (f, first, start))
    ctx.check("every script that imports sdrlib begins with the bootstrap block, byte-identical to sdrlib's",
              bool(block) and bool(found) and not bad, "\n".join(bad) or why or "found no script that imports sdrlib: the scan matched nothing")


def _sub(rel, old, new, count=1):
    def go(w):
        path = os.path.join(w, rel)
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        if old not in text:
            raise RuntimeError("plant: %r not found in %s" % (old, rel))
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text.replace(old, new, count))
    return go


def _add(rel, text):
    def go(w):
        with open(os.path.join(w, rel), "w", encoding="utf-8") as fh:
            fh.write(text)
    return go


def _unimport_all(w):
    """Break the import of sdrlib in EVERY importer of the copy (scripts/*.py but sdrlib.py): a plant that broke only one would
    survive the day a second importer exists."""
    pattern = re.compile(r"(?m)^([ \t]*)(?:import sdrlib\b.*|from sdrlib import .*)$")
    broken = 0
    for f in sorted(os.listdir(os.path.join(w, "scripts"))):
        path = os.path.join(w, "scripts", f)
        if not f.endswith(".py") or f == "sdrlib.py" or not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8", newline="") as fh:
            text = fh.read()
        new, n = pattern.subn(r"\1pass", text)
        if n:
            broken += n
            with open(path, "w", encoding="utf-8", newline="") as fh:
                fh.write(new)
    if not broken:
        raise RuntimeError("plant: no importer of sdrlib was found to break")


def plants(ctx):
    name = "begins with the bootstrap block"
    return [
        ("a block that differs by one byte (K-PD-53)", _sub("scripts/check-kernel.py", "_sys.dont_write_bytecode = True", "_sys.dont_write_bytecode = False"), True, name),
        ("an import before the block", _sub("scripts/check-kernel.py", "# --- sdrlib bootstrap", "import json\n# --- sdrlib bootstrap"), True, name),
        ("a new importer with no block", _add("scripts/zzimporter.py", "import sdrlib\n\nprint(sdrlib.EMPTY)\n"), True, name),
        ("a new importer by `from sdrlib import`", _add("scripts/zzfrom.py", "from sdrlib import guard\n\nguard\n"), True, name),
        ("no importer at all: the scan matched nothing, whatever number of importers the tree has (K-B0)", _unimport_all, True, name),
        ("no importer at all with one more throwaway importer present: every importer is broken, not only check-kernel.py (K-B0)",
         lambda w: (_add("scripts/zzsecond.py", "import sdrlib\n\nprint(sdrlib.EMPTY)\n")(w), _unimport_all(w)), True, name),
        ("a script that does not import sdrlib is not judged (must pass)", _add("scripts/zzplain.py", "import os\n\nprint(os.sep)\n"), False, name),
    ]
