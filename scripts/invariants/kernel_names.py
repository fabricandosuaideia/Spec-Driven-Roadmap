# Layer: maintainer
"""sdrlib.py has no unresolved name: a typo in a branch nothing runs fails the per-commit check without running a case.

`names_in` is the pass that found no unresolved global name in the kernel's source (no `pyflakes` on the machine). It is scope
aware, in a small way: a name read inside a function must be bound in that function (a parameter, an assignment, a def or
class, an import, a loop or `as` target, an `except ... as`), in an enclosing function, at module level, be a builtin, or be
declared `global` somewhere in the file; a name bound only in ANOTHER function's scope is unresolved here. A comprehension's
variable counts as bound in the scope around it (lenient), and a class body's names are visible to that body only. What it
catches is the typo: a name that is bound nowhere it can be seen from, such as the module name misspelled in a call.
`check-kernel.py`'s `ast_names` case applies it to sdrlib.py, gate-run.py and every importer.
"""

import ast
import builtins
import os

COPY = ("scripts",)

MODULE_DUNDERS = ("__file__", "__name__", "__doc__", "__spec__", "__package__", "__loader__", "__builtins__", "__path__", "__class__")
FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)
SCOPES = FUNCS + (ast.Lambda, ast.ClassDef)


def _split(node):
    """(parts evaluated in the enclosing scope, the body) of a scope-creating node."""
    if isinstance(node, ast.ClassDef):
        return list(node.decorator_list) + list(node.bases) + [k.value for k in node.keywords], list(node.body)
    a = node.args
    outer = list(a.defaults) + [d for d in a.kw_defaults if d is not None]
    for arg in a.posonlyargs + a.args + a.kwonlyargs + [a.vararg, a.kwarg]:
        if arg is not None and arg.annotation is not None:
            outer.append(arg.annotation)
    if isinstance(node, ast.Lambda):
        return outer, [node.body]
    outer += list(node.decorator_list) + ([node.returns] if node.returns is not None else [])
    return outer, list(node.body)


def _params(node):
    if isinstance(node, ast.ClassDef):
        return set()
    a = node.args
    return {arg.arg for arg in a.posonlyargs + a.args + a.kwonlyargs + [a.vararg, a.kwarg] if arg is not None}


def _scan(nodes):
    """(names bound in this scope, [(line, name)] read in it, the nested scope nodes): nested bodies are not entered."""
    bound, loads, nested = set(), [], []
    stack = list(nodes)
    while stack:
        n = stack.pop()
        if isinstance(n, SCOPES):
            if not isinstance(n, ast.Lambda):
                bound.add(n.name)
            stack.extend(_split(n)[0])
            nested.append(n)
            continue
        if isinstance(n, ast.Name):
            if isinstance(n.ctx, (ast.Store, ast.Del)):
                bound.add(n.id)
            else:
                loads.append((n.lineno, n.id))
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names:
                bound.add(a.asname or a.name.split(".")[0])
        elif isinstance(n, ast.ExceptHandler) and n.name:
            bound.add(n.name)
        elif isinstance(n, (ast.Global, ast.Nonlocal)):
            bound.update(n.names)
        elif isinstance(n, (ast.MatchAs, ast.MatchStar)) and n.name:
            bound.add(n.name)
        elif isinstance(n, ast.MatchMapping) and n.rest:
            bound.add(n.rest)
        stack.extend(ast.iter_child_nodes(n))
    return bound, loads, nested


def _check(nested, visible, found):
    for n in nested:
        body_bound, loads, kids = _scan(_split(n)[1])
        mine = body_bound | _params(n)
        found += [(ln, name) for ln, name in loads if name not in mine and name not in visible]
        _check(kids, visible | (set() if isinstance(n, ast.ClassDef) else mine), found)


def names_in(tree):
    """[(line, name)] of every name read in the tree that is bound nowhere it can be seen from and is no builtin; a `from x import *`
    is reported as the name `*` (what it binds cannot be known)."""
    base = set(dir(builtins)) | set(MODULE_DUNDERS)
    declared = {name for n in ast.walk(tree) if isinstance(n, ast.Global) for name in n.names}
    bound, loads, nested = _scan(tree.body)
    visible = base | bound | declared
    found = [(ln, name) for ln, name in loads if name not in visible]
    _check(nested, visible, found)
    found += [(n.lineno, "*") for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and any(a.name == "*" for a in n.names)]
    return sorted(set(found))


def unresolved_names(path):
    """[(line, name)] for the python file at `path`; a file that cannot be parsed raises SyntaxError."""
    with open(path, encoding="utf-8") as fh:
        return names_in(ast.parse(fh.read(), filename=path))


def run(ctx):
    tree = ctx.parse("scripts/sdrlib.py")
    bad = ["scripts/sdrlib.py:%d: %s" % hit for hit in names_in(tree)] if tree is not None else []
    ctx.check("scripts/sdrlib.py has no unresolved name", tree is not None and not bad, "\n".join(bad) or "scripts/sdrlib.py could not be parsed")


def _append(text):
    def go(w):
        with open(os.path.join(w, "scripts", "sdrlib.py"), "a", encoding="utf-8") as fh:
            fh.write(text)
    return go


def _drop_import(w):
    path = os.path.join(w, "scripts", "sdrlib.py")
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text.replace("\nimport re\n", "\n", 1))


def plants(ctx):
    name = "no unresolved name"
    return [
        ("the module name misspelled in a call (K-PD-50)", _append("\n\ndef zz_typo():\n    return sdrlbi.git('.')\n"), True, name),
        ("an import removed: the names it bound are unresolved", _drop_import, True, name),
        ("a call to a function that does not exist", _append("\n\ndef zz_call():\n    return no_such_function(1)\n"), True, name),
        ("a star import", _append("\nfrom os.path import *\n"), True, name),
        ("a name bound only in another function's scope", _append("\n\ndef zz_a():\n    hidden_zz = 1\n    return hidden_zz\n\n\ndef zz_b():\n    return hidden_zz\n"), True, name),
        ("a name a function declares global and assigns is defined for the others (must pass)", _append("\n\ndef zz_g():\n    global ZZ_GLOBAL\n    ZZ_GLOBAL = 1\n\n\ndef zz_h():\n    return ZZ_GLOBAL\n"), False, name),
        ("a closure, a lambda parameter and a class attribute read in its own body are defined (must pass)", _append("\n\ndef zz_c(a):\n    def inner():\n        return a\n    class K:\n        v = 1\n        w = v\n    return inner, (lambda q: q), K\n"), False, name),
        ("a name bound in a loop, a with, a comprehension and an except is defined (must pass)",
         _append("\n\ndef zz_ok(xs):\n    out = [y for y in xs]\n    for i in out:\n        pass\n    with open('x') as fh:\n        pass\n    try:\n        pass\n    except OSError as exc:\n        return exc\n    return i, fh\n"), False, name),
    ]
