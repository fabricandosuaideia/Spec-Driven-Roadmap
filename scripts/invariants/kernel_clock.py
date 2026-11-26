# Layer: maintainer
"""No script that imports sdrlib, and not sdrlib itself, computes a duration from a difference of wall-clock readings.

Every duration is `sdrlib.mono()` in the one process that ran it; the wall clock is a day label only (`sdrlib.today()`). The
check reads the syntax tree, not the text (a docstring is skipped), and is a heuristic: a difference or a comparison with a
direct reading, or with a name set from one in the same scope. A reading used as a label (`.strftime(...)`, `.date()`) is not
a reading.
"""

import ast
import importlib.util
import os

COPY = ("scripts",)

WALL_CLOCK = ("time.time", "time.time_ns", "datetime.now", "datetime.utcnow", "datetime.today",
              "datetime.datetime.now", "datetime.datetime.utcnow", "datetime.datetime.today",
              "os.path.getmtime", "os.path.getctime", "os.path.getatime")  # after alias resolution (a file's time is a wall-clock reading)
WRAPPERS = ("int", "float", "round", "abs")  # `int(time.time()) - a` is still a reading
LABEL_ATTRS = ("strftime", "isoformat", "date", "year", "month", "day", "weekday")


def _shared():
    spec = importlib.util.spec_from_file_location("sdr_kernel_bootstrap_shared", os.path.join(os.path.dirname(os.path.abspath(__file__)), "kernel_bootstrap.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def wall_clock_findings(tree):
    """[(line, why)]: a subtraction or a comparison one of whose operands is a wall-clock reading (or a name set from one)."""
    names = {}  # local name -> the dotted name it stands for (`import time as t`, `from datetime import datetime as D`)
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module in ("time", "datetime", "os.path") and not n.level:
            for a in n.names:
                names[a.asname or a.name] = "%s.%s" % (n.module, a.name)
        elif isinstance(n, ast.Import):
            for a in n.names:
                if a.asname:
                    names[a.asname] = a.name
    for n in ast.walk(tree):  # `now = time.time` and then `now()`
        if isinstance(n, ast.Assign) and isinstance(n.value, (ast.Attribute, ast.Name)):
            d = _dotted(n.value)
            if d:
                head, dot, rest = d.partition(".")
                full = names.get(head, head) + dot + rest
                if full in WALL_CLOCK:
                    for t in n.targets:
                        if isinstance(t, ast.Name):
                            names[t.id] = full

    def reading(n):
        if not isinstance(n, ast.Call):
            return False
        if isinstance(n.func, ast.Name) and n.func.id in WRAPPERS and n.args:
            return any(reading(a) for a in n.args)
        if isinstance(n.func, ast.Attribute) and n.func.attr == "timestamp":
            return True  # a `.timestamp()` is a wall-clock reading whatever its receiver
        d = _dotted(n.func)
        if not d:
            return False
        head, dot, rest = d.partition(".")
        return names.get(head, head) + dot + rest in WALL_CLOCK

    findings = []
    scopes = [tree] + [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    for scope in scopes:
        nodes = []
        stack = list(ast.iter_child_nodes(scope))
        while stack:
            n = stack.pop()
            nodes.append(n)
            if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                stack.extend(ast.iter_child_nodes(n))
        labels = set()
        for n in nodes:
            if isinstance(n, ast.Attribute) and n.attr in LABEL_ATTRS and reading(n.value):
                labels.add(id(n.value))

        def live(n):
            return reading(n) and id(n) not in labels
        tainted = set()
        for n in nodes:
            if isinstance(n, ast.Assign) and any(live(x) for x in ast.walk(n.value)):
                tainted |= {x.id for t in n.targets for x in ast.walk(t) if isinstance(x, ast.Name)}  # tuple targets included

        def holds(n):
            return live(n) or (isinstance(n, ast.Name) and n.id in tainted)
        for n in nodes:
            if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Sub) and (holds(n.left) or holds(n.right)):
                findings.append((n.lineno, "a difference with a wall-clock reading"))
            elif isinstance(n, ast.AugAssign) and isinstance(n.op, ast.Sub) and (holds(n.value) or (isinstance(n.target, ast.Name) and n.target.id in tainted)):
                findings.append((n.lineno, "a difference with a wall-clock reading"))
            elif isinstance(n, ast.Compare) and any(holds(x) for x in [n.left] + list(n.comparators)):
                findings.append((n.lineno, "a comparison with a wall-clock reading"))
    return sorted(set(findings))


def run(ctx):
    judged = [(f, tree) for f, _t, tree in _shared().importers(ctx)]
    lib = ctx.parse("scripts/sdrlib.py")
    if lib is not None:
        judged.append(("sdrlib.py", lib))
    bad = ["%s:%d: %s" % (f, ln, why) for f, tree in judged for ln, why in wall_clock_findings(tree)]
    ctx.check("no script that imports sdrlib computes a duration from a difference of wall-clock readings", bool(judged) and not bad,
              "\n".join(bad) or "read no script")


def _add(text):
    def go(w):
        with open(os.path.join(w, "scripts", "zzclock.py"), "w", encoding="utf-8") as fh:
            fh.write("import sdrlib\nimport time\nimport datetime\n" + text)
    return go


def plants(ctx):
    name = "wall-clock"
    return [
        ("a duration from two wall-clock readings (K-PD-54)", _add("\n\ndef f():\n    t0 = time.time()\n    return time.time() - t0\n"), True, name),
        ("a comparison with a wall-clock reading", _add("\n\ndef f(limit):\n    return time.time() > limit\n"), True, name),
        ("an aliased reading", _add("\n\nimport time as t\n\n\ndef f():\n    a = t.time()\n    return t.time() - a\n"), True, name),
        ("a datetime difference", _add("\n\ndef f():\n    a = datetime.datetime.now()\n    return datetime.datetime.now() - a\n"), True, name),
        ("a reading wrapped in int()", _add("\n\n\ndef f(a):\n    return int(time.time()) - a\n"), True, name),
        ("a reading kept under another name", _add("\n\n\ndef f(a):\n    now = time.time\n    return now() - a\n"), True, name),
        ("a .timestamp() difference", _add("\n\n\ndef f(a):\n    return datetime.datetime.now().timestamp() - a\n"), True, name),
        ("a file's modification time against a limit", _add("\n\n\nimport os\n\n\ndef f(p, limit):\n    return os.path.getmtime(p) < limit\n"), True, name),
        ("a day label and a monotonic duration are fine (must pass)",
         _add("\n\ndef f():\n    t0 = time.monotonic()\n    return datetime.date.today().isoformat(), time.monotonic() - t0\n"), False, name),
    ]
