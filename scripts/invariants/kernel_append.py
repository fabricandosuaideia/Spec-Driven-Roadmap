# Layer: maintainer
"""Every append to a shared file goes through sdrlib.append: no script that imports sdrlib opens a file for append.

A bare open(..., "a") or O_APPEND loses lines under concurrent writers on a Windows drive seen from WSL (measured for the
design). The scope is "importers of sdrlib" except sdrlib.py itself, which is where the one append lives, so no old script is
judged. A mode this check cannot read (a variable, an expression, **kwargs) may be an append and is refused too.
"""

import ast
import importlib.util
import os
import re

COPY = ("scripts",)


def _shared():
    spec = importlib.util.spec_from_file_location("sdr_kernel_bootstrap_shared", os.path.join(os.path.dirname(os.path.abspath(__file__)), "kernel_bootstrap.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


LOG_HANDLERS = ("FileHandler", "WatchedFileHandler", "RotatingFileHandler", "TimedRotatingFileHandler")


def _logging_appends(call):
    """A logging file handler opens its file for append unless it is told `w`; `basicConfig(filename=...)` likewise."""
    name = call.func.id if isinstance(call.func, ast.Name) else (call.func.attr if isinstance(call.func, ast.Attribute) else None)
    kws = {k.arg: k.value for k in call.keywords if k.arg}

    def literal_w(v):
        return isinstance(v, ast.Constant) and v.value == "w"
    if name in LOG_HANDLERS:
        mode = kws.get("mode", call.args[1] if len(call.args) > 1 else None)
        return not literal_w(mode)
    if name == "basicConfig" and "filename" in kws:
        return not literal_w(kws.get("filemode"))
    return False


def append_opens(tree):
    """[(function name, line)] of every open(...) whose mode is an append, or may be one, and of every O_APPEND."""
    out = []

    def walk(node, fn):
        for ch in ast.iter_child_nodes(node):
            inner = ch.name if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)) else fn
            if isinstance(ch, ast.Call):
                name = ch.func.id if isinstance(ch.func, ast.Name) else (ch.func.attr if isinstance(ch.func, ast.Attribute) else None)
                # open(path, mode): the mode is the second positional; a method (Path.open) takes it first
                pos = ch.args[1:2] if isinstance(ch.func, ast.Name) else ch.args[:2]
                modes = [a.value for a in pos if isinstance(a, ast.Constant) and isinstance(a.value, str)]
                modes += [k.value.value for k in ch.keywords if k.arg == "mode" and isinstance(k.value, ast.Constant) and isinstance(k.value.value, str)]
                if name == "open" and any(re.fullmatch(r"[rwxabt+]{1,3}", m) and "a" in m for m in modes):
                    out.append((fn, ch.lineno))
                elif name == "open" and not (isinstance(ch.func, ast.Attribute) and isinstance(ch.func.value, ast.Name)
                                             and ch.func.value.id in ("os", "tarfile", "zipfile")) and (
                        any(not (isinstance(a, ast.Constant) and isinstance(a.value, str)) for a in pos)
                        or any(k.arg == "mode" and not (isinstance(k.value, ast.Constant) and isinstance(k.value.value, str)) for k in ch.keywords)
                        or any(k.arg is None for k in ch.keywords)):
                    out.append((fn, ch.lineno))   # a mode this cannot read may be an append
            if isinstance(ch, ast.Attribute) and ch.attr == "O_APPEND":
                out.append((fn, ch.lineno))
            elif isinstance(ch, ast.Name) and ch.id == "O_APPEND":
                out.append((fn, ch.lineno))  # `from os import O_APPEND`
            elif isinstance(ch, ast.ImportFrom) and any(a.name == "O_APPEND" for a in ch.names):
                out.append((fn, ch.lineno))
            elif isinstance(ch, ast.Call) and _logging_appends(ch):
                out.append((fn, ch.lineno))
            walk(ch, inner)

    walk(tree, "<module>")
    return out


def run(ctx):
    found = _shared().importers(ctx)
    bad = ["%s:%d: a bare append in %s(): use sdrlib.append(path, line)" % (f, ln, fn) for f, _t, tree in found for fn, ln in append_opens(tree)]
    ctx.check("every append to a shared file goes through sdrlib.append (no bare open(..., \"a\") in a script that imports sdrlib)",
              bool(found) and not bad, "\n".join(bad) or "found no script that imports sdrlib")


def _add(body):
    def go(w):
        with open(os.path.join(w, "scripts", "zzappend.py"), "w", encoding="utf-8") as fh:
            fh.write("import os\nimport sdrlib\n\n\ndef f(p, mode):\n" + body)
    return go


def plants(ctx):
    name = "every append to a shared file"
    return [
        ("a bare open(path, \"a\") in an importer (K-PD-55)", _add("    with open(p, \"a\") as fh:\n        fh.write(\"x\")\n"), True, name),
        ("a keyword mode that appends", _add("    with open(p, mode=\"ab\") as fh:\n        fh.write(b\"x\")\n"), True, name),
        ("O_APPEND", _add("    return os.open(p, os.O_WRONLY | os.O_APPEND)\n"), True, name),
        ("a mode this check cannot read", _add("    with open(p, mode) as fh:\n        fh.write(\"x\")\n"), True, name),
        ("O_APPEND imported by name", lambda w: open(os.path.join(w, "scripts", "zzappend.py"), "w").write("import os\nimport sdrlib\nfrom os import O_APPEND, O_WRONLY\n\n\ndef f(p):\n    return os.open(p, O_WRONLY | O_APPEND)\n"), True, name),
        ("a logging file handler (it appends by default)", _add("    import logging\n    return logging.FileHandler(p)\n"), True, name),
        ("logging.basicConfig with a filename", _add("    import logging\n    logging.basicConfig(filename=p)\n"), True, name),
        ("a logging file handler told to write is fine (must pass)", _add("    import logging\n    return logging.FileHandler(p, mode=\"w\")\n"), False, name),
        ("a write and a read are fine (must pass)", _add("    with open(p, \"w\") as fh:\n        fh.write(\"x\")\n    return open(p).read()\n"), False, name),
    ]
