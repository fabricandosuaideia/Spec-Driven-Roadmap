# Layer: maintainer
"""The contract of the invariant plug-ins, checked on the plug-ins themselves.

Every scripts/invariants/<name>.py (a file whose name does not start with an underscore) defines `run(ctx)` and
`plants(ctx)` and says `Layer: maintainer` in its first 40 lines. A plug-in without `plants` is an invariant that is never
shown to fail, which is the empty green this directory exists to prevent. The directory also holds no `__pycache__`.
No file here subclasses `ast.NodeTransformer` or calls `ast.fix_missing_locations` / `ast.increment_lineno`: under `--parse-cache` the
plug-ins share the tree `ctx.parse` hands them, and a tree rewritten in place by one would be read, changed, by the next.
Limit (the same as `process_enders`): names are resolved through imports only, so an assignment (`NT = ast.NodeTransformer`, then
`class Z(NT)`) or a star import (`from ast import *`, then `class W(NodeTransformer)`) is not seen.
"""

import ast
import os

COPY = ("scripts",)

DIR = os.path.join("scripts", "invariants")

# The kernel's own invariants, and the scrub: deleting one leaves every other check green, so their presence is itself checked (a regular
# file each, not a symlink: a link can be pointed at nothing and the loader would only report the one name). The scrub is no part of the
# kernel but is listed with it for the same reason: a tree without scripts/invariants/scrub.py passed the gate with 423 checks and 0 failed.
REQUIRED_KERNEL_FILES = ("kernel_append.py", "kernel_bootstrap.py", "kernel_clean.py", "kernel_clock.py", "kernel_constants.py",
                         "kernel_git.py", "kernel_manual_copy.py", "kernel_names.py", "_vocab.py", "scrub.py")


def _plugins(ctx):
    d = os.path.join(ctx.root, DIR)
    return sorted(f for f in os.listdir(d) if f.endswith(".py") and not f.startswith("_")) if os.path.isdir(d) else []


# Calls that end or silence the checker's own process: in-process code cannot catch them, so the run would end with an exit
# code and no verdict line. (A plain sys.exit is caught by the loader and is not listed.)
REFUSED_CALLS = {"os._exit", "os.abort", "os.kill", "os.killpg", "signal.raise_signal", "sys.stdout.close", "sys.stderr.close"}
REFUSED_MODULES = {"ctypes"}


def _dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return ""


def process_enders(tree):
    """The refused calls and imports in a parsed plug-in or helper, with import aliases resolved (`import os as o`,
    `from os import _exit`)."""
    alias, found = {}, []
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                alias[a.asname or a.name.split(".")[0]] = a.name
                if a.name.split(".")[0] in REFUSED_MODULES:
                    found.append("import " + a.name)
        elif isinstance(n, ast.ImportFrom) and n.module:
            if n.module.split(".")[0] in REFUSED_MODULES:
                found.append("from %s import ..." % n.module)
            for a in n.names:
                alias[a.asname or a.name] = n.module + "." + a.name
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            name = _dotted(n.func)
            head, _, rest = name.partition(".")
            full = alias.get(head, head) + ("." + rest if rest else "")
            if full in REFUSED_CALLS:
                found.append(full + "()")
    return found


# What rewrites an `ast` tree in place (`tree_mutators`): a shared tree must not be mutated.
MUTATING_BASES = {"ast.NodeTransformer"}
MUTATING_CALLS = {"ast.fix_missing_locations", "ast.increment_lineno"}


def _aliases(tree):
    """{local name: the dotted name it stands for} from the imports of a parsed file (`import ast as a`, `from ast import X as Y`)."""
    alias = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                alias[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
        elif isinstance(n, ast.ImportFrom) and n.module:
            for a in n.names:
                alias[a.asname or a.name] = n.module + "." + a.name
    return alias


def tree_mutators(tree):
    """(classes based on ast.NodeTransformer, calls of ast.fix_missing_locations / ast.increment_lineno) in a parsed file, import
    aliases resolved; each item is the dotted name and its line."""
    alias, bases, calls = _aliases(tree), [], []

    def full(node):
        head, _, rest = _dotted(node).partition(".")
        return alias.get(head, head) + ("." + rest if rest else "") if head else ""
    for n in ast.walk(tree):
        if isinstance(n, ast.ClassDef):
            bases += ["class %s(%s), line %d" % (n.name, full(b), n.lineno) for b in n.bases if full(b) in MUTATING_BASES]
        elif isinstance(n, ast.Call) and full(n.func) in MUTATING_CALLS:
            calls.append("%s(), line %d" % (full(n.func), n.lineno))
    return bases, calls


def _every_file(ctx):
    d = os.path.join(ctx.root, DIR)
    return sorted(f for f in os.listdir(d) if f.endswith(".py")) if os.path.isdir(d) else []


def run(ctx):
    transformers, rewriters = [], []
    for f in _every_file(ctx):
        tree = ctx.parse("scripts/invariants/" + f)
        enders = process_enders(tree) if tree is not None else []
        ctx.check("scripts/invariants/%s makes no call that ends the checker's process" % f, tree is not None and not enders,
                  "cannot be parsed" if tree is None else "refused: " + ", ".join(sorted(set(enders))))
        bases, calls = tree_mutators(tree) if tree is not None else (["cannot be parsed"], ["cannot be parsed"])
        transformers += ["scripts/invariants/%s: %s" % (f, b) for b in bases]
        rewriters += ["scripts/invariants/%s: %s" % (f, c) for c in calls]
    ctx.check("no file of scripts/invariants subclasses ast.NodeTransformer (a tree ctx.parse shares is never rewritten)", not transformers,
              "\n".join(transformers))
    ctx.check("no file of scripts/invariants calls ast.fix_missing_locations or ast.increment_lineno (a tree ctx.parse shares is never rewritten)",
              not rewriters, "\n".join(rewriters))
    for f in _plugins(ctx):
        rel = "scripts/invariants/" + f
        tree = ctx.parse(rel)
        text = ctx.read("scripts", "invariants", f) or ""
        names = {n.name for n in tree.body if hasattr(n, "name")} if tree is not None else set()
        header = any(line.strip().lstrip("#").strip() == "Layer: maintainer" for line in text.splitlines()[:40])
        missing = [w for w, ok in (("run", "run" in names), ("plants", "plants" in names), ("the Layer: maintainer header", header)) if not ok]
        ctx.check("invariant plug-in %s defines run, plants and the Layer: maintainer header" % f[:-3], bool(tree) and not missing,
                  "cannot be parsed" if tree is None else "lacks: " + ", ".join(missing))
    gone = [f for f in REQUIRED_KERNEL_FILES
            if not os.path.isfile(os.path.join(ctx.root, DIR, f)) or os.path.islink(os.path.join(ctx.root, DIR, f))]
    ctx.check("the kernel's invariant plug-ins and _vocab.py exist as regular files", not gone,
              "missing or not a regular file: " + ", ".join(gone))
    ctx.check("scripts/invariants holds no __pycache__", not os.path.exists(os.path.join(ctx.root, DIR, "__pycache__")),
              "a __pycache__ directory sits in scripts/invariants: plug-ins load without writing bytecode, so something else imported one")


def plants(ctx):
    def no_plants(w):
        with open(os.path.join(w, DIR, "zznoplants.py"), "w", encoding="utf-8") as fh:
            fh.write("# Layer: maintainer\ndef run(ctx):\n    ctx.check('zz', True)\n")

    def no_header(w):
        with open(os.path.join(w, DIR, "zznoheader.py"), "w", encoding="utf-8") as fh:
            fh.write("def run(ctx):\n    ctx.check('zz', True)\n\n\ndef plants(ctx):\n    return []\n")
    def pycache(w):
        os.makedirs(os.path.join(w, DIR, "__pycache__"))

    def delete_one(name):
        def go(w):
            os.remove(os.path.join(w, DIR, name))
        return go

    def symlink_one(name):
        def go(w):
            os.remove(os.path.join(w, DIR, name))
            os.symlink("kernel_nowhere.py", os.path.join(w, DIR, name))
        return go

    def mutator(fname, body):
        def go(w):
            with open(os.path.join(w, DIR, fname), "w", encoding="utf-8") as fh:
                fh.write("# Layer: maintainer\nimport ast\n\n\n%s\n\n\ndef run(ctx):\n    ctx.check('zz', True)\n\n\ndef plants(ctx):\n    return []\n" % body)
        return go

    def helper(w):
        with open(os.path.join(w, DIR, "_zzhelper.py"), "w", encoding="utf-8") as fh:
            fh.write("HELPER_VALUE = 1\n")
    def ender(label, body, imp="import os, signal, sys"):
        def go(w):
            with open(os.path.join(w, DIR, "zzender.py"), "w", encoding="utf-8") as fh:
                fh.write("# Layer: maintainer\n%s\n\n\ndef run(ctx):\n    %s\n\n\ndef plants(ctx):\n    return []\n" % (imp, body))
        return ("a plug-in that calls " + label, go, True, "zzender")
    enders = [ender("os._exit", "os._exit(0)"), ender("os.abort", "os.abort()"), ender("os.kill", "os.kill(os.getpid(), 9)"),
              ender("os.killpg", "os.killpg(0, 9)"), ender("signal.raise_signal", "signal.raise_signal(9)"),
              ender("sys.stdout.close", "sys.stdout.close()"), ender("sys.stderr.close", "sys.stderr.close()"),
              ender("an aliased os._exit", "o._exit(0)", "import os as o"), ender("a from-imported _exit", "_exit(0)", "from os import _exit"),
              ender("ctypes (import)", "pass", "import ctypes")]
    return enders + [
            ("a plug-in that subclasses ast.NodeTransformer (a shared tree rewritten)",
             mutator("zztransformer.py", "class Zz(ast.NodeTransformer):\n    pass"), True, "subclasses ast.NodeTransformer"),
            ("a plug-in that calls ast.fix_missing_locations (a shared tree rewritten)",
             mutator("zzfixloc.py", "def zz(tree):\n    return ast.fix_missing_locations(tree)"), True, "calls ast.fix_missing_locations"),
            ("a plug-in without plants", no_plants, True, "zznoplants"),
            ("a __pycache__ directory in scripts/invariants", pycache, True, "__pycache__"),
            ("a helper file (leading underscore) is not held to the plug-in contract (must pass)", helper, False, "_zzhelper"),
            ("a plug-in without the Layer header", no_header, True, "zznoheader"),
            ("a kernel plug-in deleted (K-B0b)", delete_one("kernel_git.py"), True, "exist as regular files"),
            ("the kernel's _vocab.py helper deleted (K-B0b)", delete_one("_vocab.py"), True, "exist as regular files"),
            ("a kernel plug-in replaced by a link to nothing (K-B0b)", symlink_one("kernel_names.py"), True, "exist as regular files"),
            ("the scrub deleted (the gate stayed green without it)", delete_one("scrub.py"), True, "exist as regular files"),
            ("the scrub replaced by a link to nothing", symlink_one("scrub.py"), True, "exist as regular files")]
