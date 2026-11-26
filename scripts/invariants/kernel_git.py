# Layer: maintainer
"""A shipped script that imports sdrlib does not start git by hand: it calls `sdrlib.git`.

The wrapper is the one place that scrubs git's environment, refuses replace objects and keeps hooks off a read; a script that
runs `subprocess.run(["git", ...])` skips all of that. The scan is over syntax trees: a call to a `subprocess` function, or
`os.system`/`os.popen`, whose first argument is a list or tuple starting with the string `git`, or a string (a plain one or an
f-string) starting with `git ` (or naming a program whose base name is `git`, as `/usr/bin/git` does), a list concatenation
whose first part starts with git (`["git"] + args`), or a name assigned such a value in the same file (`cmd = ["git", ...]` and
then `run(cmd)`; a heuristic that looks at assignments by name, not at scopes, said so). Maintainer tools
(`Layer: maintainer`, such as check-kernel.py) are exempt by their header; sdrlib.py is not an importer and is where the call lives.
"""

import ast
import importlib.util
import os

COPY = ("scripts",)

SUBPROCESS_CALLS = ("run", "call", "check_call", "check_output", "Popen", "getoutput", "getstatusoutput")


def _shared():
    spec = importlib.util.spec_from_file_location("sdr_kernel_bootstrap_shared", os.path.join(os.path.dirname(os.path.abspath(__file__)), "kernel_bootstrap.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _is_git_program(text):
    first = text.split(None, 1)[0] if text.split() else ""
    return os.path.basename(first.replace("\\", "/")) == "git"


def _starts_git(node):
    if isinstance(node, (ast.List, ast.Tuple)):
        return bool(node.elts) and isinstance(node.elts[0], ast.Constant) and isinstance(node.elts[0].value, str) and _is_git_program(node.elts[0].value)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _starts_git(node.left)
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return _is_git_program(node.value)
    if isinstance(node, ast.JoinedStr):
        return bool(node.values) and isinstance(node.values[0], ast.Constant) and str(node.values[0].value).startswith("git ")
    return False


def hand_started_git(tree):
    """[line] of every call that starts git by hand (see the module docstring)."""
    funcs = {}  # a local name -> what it stands for (`from subprocess import run as r`)
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module in ("subprocess", "os") and not n.level:
            for a in n.names:
                funcs[a.asname or a.name] = "%s.%s" % (n.module, a.name)
        elif isinstance(n, ast.Import):
            for a in n.names:
                if a.asname:
                    funcs[a.asname] = a.name
    gitvars = {t.id for n in ast.walk(tree) if isinstance(n, ast.Assign) and _starts_git(n.value) for t in n.targets if isinstance(t, ast.Name)}
    lines = []
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        f, parts = n.func, []
        while isinstance(f, ast.Attribute):
            parts.append(f.attr)
            f = f.value
        if not isinstance(f, ast.Name):
            continue
        full = ".".join([funcs.get(f.id, f.id)] + list(reversed(parts)))
        mod, _dot, fn = full.rpartition(".")
        if (mod == "subprocess" and fn in SUBPROCESS_CALLS) or full in ("os.system", "os.popen"):
            args = list(n.args[:1]) + [k.value for k in n.keywords if k.arg == "args"]
            if any(_starts_git(a) or (isinstance(a, ast.Name) and a.id in gitvars) for a in args):
                lines.append(n.lineno)
    return sorted(set(lines))


def is_maintainer(text):
    return any(line.strip().lstrip("#").strip() == "Layer: maintainer" for line in text.splitlines()[:40])


def run(ctx):
    found = _shared().importers(ctx)
    shipped = [(f, tree) for f, text, tree in found if not is_maintainer(text)]
    bad = ["scripts/%s:%d: git is started by hand: call sdrlib.git" % (f, ln) for f, tree in shipped for ln in hand_started_git(tree)]
    ctx.check("no shipped script that imports sdrlib starts git by hand", bool(found) and not bad, "\n".join(bad) or "found no script that imports sdrlib")


def _add(body, header=""):
    def go(w):
        with open(os.path.join(w, "scripts", "zzgit.py"), "w", encoding="utf-8") as fh:
            fh.write(header + "import os\nimport subprocess\nimport sdrlib\n\n\ndef f(root):\n" + body)
    return go


def plants(ctx):
    name = "starts git by hand"
    return [
        ("subprocess.run([\"git\", ...]) in a shipped importer (K-PD-57)", _add("    return subprocess.run([\"git\", \"status\"], cwd=root)\n"), True, name),
        ("subprocess.check_output with a shell string", _add("    return subprocess.check_output(\"git log\", shell=True)\n"), True, name),
        ("os.system(\"git ...\")", _add("    return os.system(\"git status\")\n"), True, name),
        ("an f-string command", _add("    return os.popen(f\"git -C {root} status\")\n"), True, name),
        ("a from-imported Popen", lambda w: open(os.path.join(w, "scripts", "zzgit.py"), "w").write("from subprocess import Popen as P\nimport sdrlib\n\nP([\"git\", \"x\"])\n"), True, name),
        ("the program by its path", _add("    return subprocess.run([\"/usr/bin/git\", \"status\"], cwd=root)\n"), True, name),
        ("an argv extended by concatenation", _add("    return subprocess.run([\"git\"] + [\"status\"], cwd=root)\n"), True, name),
        ("an argv kept in a variable", _add("    cmd = [\"git\", \"status\"]\n    return subprocess.run(cmd, cwd=root)\n"), True, name),
        ("a maintainer tool is exempt (must pass)", _add("    return subprocess.run([\"git\", \"status\"], cwd=root)\n", "# Layer: maintainer\n"), False, name),
        ("sdrlib.git is the way (must pass)", _add("    return sdrlib.git(root, \"status\")\n"), False, name),
        ("another program is fine (must pass)", _add("    return subprocess.run([\"ls\"], cwd=root)\n"), False, name),
    ]
