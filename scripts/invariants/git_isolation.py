# Layer: maintainer
"""A script that starts git by hand scrubs git's environment, and one that builds a repository sets the ceiling.

Two incidents, one cause: a script's git call, or its selftest's scratch repository, found the CALLER's repository. A hook runs with
GIT_DIR and GIT_INDEX_FILE exported, so `git -C scratch commit` committed to the host; a TMPDIR inside the project made a directory
that was meant to be "not a repository" one, and `hardware-probe.py --selftest` wrote `.git/sdr/hardware.json` there
(found by an audit of every script's git calls). The one helper is in sdrlib.py: `scrub_git_environ()` removes GIT_DIR,
GIT_INDEX_FILE, GIT_WORK_TREE and the rest from the process, `git_isolation()` does that and sets GIT_CEILING_DIRECTORIES to the
parent of the scratch tree. THIS IS A TRIPWIRE, NOT A PROOF: it reads syntax trees and shell text, so a git started through a path it does
not look at (a command built at run time, a program that starts git for it, a class method reached through an attribute) passes; the proof
is scripts/fixtures/pipeline/isolation_cases.py, which runs the scripts inside another repository and compares it byte for byte.

The scan covers EVERY `*.py` and every extensionless python file under scripts/ (sdrlib.py itself and scripts/invariants/ excepted: the
plug-ins run inside check-consistency.py's process and are judged by rule 4), and the shell, js and mjs files, every file of scripts/hooks
and install.sh:

  1. A hand-started git is covered by a helper that runs BEFORE it on the path the script takes. The path starts at the `__main__` block
     and follows, in source order, every function or class the statements name (a name anywhere in the statement counts as called: an argument, a keyword value as in `set_defaults(fn=cmd_x)`, a value of a module-level table `TABLE = {'a': cmd_a}` that the statement names). A statement at the top
     level of a block that IS a covering call covers what follows it, in that block, in the blocks it ends and in the functions called after it.
     A covering call is: `sdrlib.scrub_git_environ()` with no argument (or with `os.environ`: a dict argument scrubs only that dict), or
     `sdrlib.git_isolation(...).start()` / `iso.start()` on a Name bound to a constructed `git_isolation(...)`, as an expression statement or as
     the whole value of an assignment; the module may be imported under another name (`import sdrlib as sl`, `from sdrlib import scrub_git_environ as sg`). A `git_isolation(...)` that is only constructed scrubs nothing; a call inside an `or`, a conditional
     expression, a lambda, a walrus, a list or an argument covers nothing. `with sdrlib.git_isolation():` (or `with iso:`) covers its body, and the
     functions the body names; a helper inside an `if` covers that branch only; a helper in a `try` body covers what follows the `try` only when it is
     the first statement of the body (a statement before it can raise and skip it; ALLOWED_TOLERANT names the one loader where the scrub must follow the load). A helper that is not sdrlib's (a local
     `def scrub_git_environ`, `foo.scrub_git_environ`) is no helper. "Starts git by hand" is a list or tuple argv whose first element is
     `git` or `git.exe` (after any of the wrappers env [VAR=value, -i, -u X], timeout N, nice [-n N], nohup, sudo [-u x], setsid and stdbuf -o0), a Name bound to it (also `GIT: str = ...`, a tuple assignment, `from sdrlib import git_bin as gb`), a call of
     `git_bin()` or `shutil.which("git")`, or `["git"] + args`; a call whose program is a positional argument (`os.execlp("git", "git", ...)`, `os.spawnlp(os.P_WAIT, "git", ...)`,
     `asyncio.create_subprocess_exec("git", ...)`); and a call to a subprocess function (`run`, `Popen`, `os.system`, `os.spawn*`,
     `asyncio.create_subprocess_*`, a runner such as `run_cmd`) with a string that runs git through a shell, a Name bound to one, or an argv whose COMMAND is a
     shell given `-c "git ..."`. A list that only carries the words (`["grep", "-n", "git status", f]`) runs no git.
  2. A repository that is built (a call or a list naming `init`, in a file that starts git by hand or calls `sdrlib.git`) is covered by
     `sdrlib.git_isolation`, the one that also sets the ceiling, in the same way.
  3. In `.sh`, `.js` and `.mjs` files, in scripts/hooks and in install.sh: before the first command that runs git (`git`, `if git`, `! git`,
     `command git`, `exec git`, `xargs git`, `then git`, a path to git, `env ... git`) the file unsets every variable of `sdrlib.GIT_SCRUB`
     (read from scripts/sdrlib.py of the tree judged: the one source; today GIT_DIR, GIT_WORK_TREE, GIT_INDEX_FILE, GIT_COMMON_DIR,
     GIT_OBJECT_DIRECTORY, GIT_ALTERNATE_OBJECT_DIRECTORIES and GIT_NAMESPACE) and GIT_PREFIX, which git exports to a hook and which the hook's py() and
     install.sh unset (a comment or an echo is not an unset; scripts/hooks/pre-commit is ALLOWED wholesale, it runs git as the hook, but its py() must `env -u` the
     same set: `hook_problem` reads its source); or every git line carries `env -u` for all of them. A `child_process` call that starts git is a git. The file is in ALLOWED, with the
     reason, when it runs git on purpose in the environment it was given.
  4. The plug-ins of scripts/invariants/ that start git are covered by check-consistency.py: its `main` calls, at its top level, a function
     that calls `sdrlib.scrub_git_environ`; and that function does not swallow a failed load of sdrlib.py (its handler prints a line and records SCRUB_ERROR, which the
     checker reports as a failed check). A checker with NO sdrlib.py beside it goes on without the scrub, silently: the kernel plug-ins report the missing file.

KNOWN LIMITATIONS (what a reader of a syntax tree or of shell text does not see; the isolation cases are what would): a sibling module's function that
starts git, called from an entry that has no scrub (the sibling's own __main__ is not the path taken); a command built at run time or started by
another program; a class method reached through an attribute of an instance the statement did not name by class. In shell: `{ git status; }`,
`"git" status`, `sudo -u x git`, `echo x; git status` (an echo line is skipped whole), `case ... a) git status`, `G=git; $G status`; an `unset` inside a function nothing calls still counts; an `unset`
inside a subshell that has ended still counts; the shell files are NOT asked to unset `GIT_CONFIG*` (`unset` has no glob and the hook does not),
so a caller's GIT_CONFIG_COUNT or GIT_CONFIG_GLOBAL still reaches a shell file's git. In python: a covering call inside a function that is
called under an `if` the tree cannot decide, or a helper reached through `getattr`, `self.iso` or a name rebound later (`iso = other` before `iso.start()`)
is read as written; `iso.start()` counts for ANY Name that was ever assigned a `git_isolation(...)`, in any function of the file. False positives are named in ALLOWED (whole file, with the reason).
Still open, read from the syntax tree (each re-verified in K-F12 and left): (1) a git-starting function called at module level BEFORE the `__main__` guard is
not on the path; (2) a function defined INSIDE main() that starts git is never walked; (3) git in a class body or in a default argument runs at import and is
not on the path; (4) `if __name__ != "__main__": ... else: main()` is read as the main block and its `else` is not walked; (5) a scrub that is the first
statement of a `try` body counts even when it is the call that raises (the handler then goes on unscrubbed); (6) `iso.start()` covers any Name ever
assigned `git_isolation(...)` in the file, so `iso = threading.Thread(...); iso.start()` counts; (7) a scrub in BOTH branches of an `if`, or inside
`with lock:`, is flagged (a false positive: name the file in ALLOWED); (8) a wrapper outside the list above is not looked through.

A script that is not an importer of sdrlib (an older one) loads the library by path to get the helper; the kernel's rules for importers do not
apply to it, and the `sdrlib.git` wrapper scrubs on its own, so an importer that only calls it needs nothing here. A false positive is named in
ALLOWED, whole file, with the reason.
"""

import ast
import os
import re

COPY = ("scripts", "install.sh")

SCRUBS = ("scrub_git_environ", "git_isolation")
SUBPROCESS_FUNCS = ("run", "call", "check_call", "check_output", "Popen", "getoutput", "getstatusoutput", "system", "popen",
                    "run_cmd", "run_group", "run_command", "run_capped")
SHELL_GIT = re.compile(r"(^|[\s;&|(`/])git(\.exe)?\s+[-\w]")  # a string that is a command line, not the one word `git`
# A file that may run git in the environment it was given, and why.
ALLOWED = {
    "scripts/fixtures/hardware/kernel-stub/sdrlib.py": "it is a stand-in for sdrlib.py itself (the lane-H kernel stub), the one place its own git wrapper lives, and "
                                                      "it is never run as a script",
    "scripts/hooks/pre-commit": "it runs AS a git hook on the commit in progress: its own git calls must see that commit's GIT_INDEX_FILE; "
                                "every check it starts runs through py(), which unsets the repository variables",
}
# The one function whose scrub may sit anywhere in a `try` body, and why (rule 4 only; everywhere else only the first statement of a try body covers).
ALLOWED_TOLERANT = {
    "scripts/check-consistency.py:scrub_git_environment": "it loads sdrlib.py by path inside a try (a tree with no sdrlib.py is reported by the kernel plug-ins, "
                                                          "a crash here would hide that), so the scrub necessarily follows the load",
}
# A file that builds repositories outside its selftest and may do so without the ceiling, and why (rule 2 only; rule 1 still applies).
CEILING_ALLOWED = {
    "scripts/run-benchmark.py": "its `setup` builds the benchmark's own fixture repositories in its cache directory, a place made for them; only its selftest has scratch trees",
}
# What a shell file must unset before git: sdrlib.GIT_SCRUB (read from the tree being judged, the one source) plus GIT_PREFIX, which git itself exports to
# a hook and which scripts/hooks/pre-commit's py() and install.sh unset too. REQUIRED is the fallback when the tree's sdrlib.py cannot be read (that
# is one failed check of its own). GIT_CONFIG* is NOT required of shell files: `unset` has no glob, and the hook does not unset it (a known limitation below).
REQUIRED = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_PREFIX")
SHELL_RUN = re.compile(r"(?:^|[;&|(`!]|\$\(|\b(?:if|then|elif|while|until|do|else|exec|command|xargs|sudo|time|nohup)\b|\benv\b[^;&|\n]*?)\s*(?:\S*/)?git(?:\.exe)?\s+[-\w]", re.M)
HOOK_PY = "scripts/hooks/pre-commit"   # the one ALLOWED file whose py() list of `env -u` is compared with sdrlib.GIT_SCRUB (see hook_problem)
WRAPPERS = {  # a program that starts another: name -> (flags that take a value, positional arguments it takes before the command)
    "env": ("-u", "-C", "-S", "--unset", "--chdir"), "timeout": ("-s", "-k", "--signal", "--kill-after"), "nice": ("-n", "--adjustment"),
    "nohup": (), "setsid": (), "stdbuf": ("-i", "-o", "-e"),
    "sudo": ("-u", "-g", "-C", "-D", "-h", "-p", "-r", "-t", "-U", "-T", "--user", "--group"),
}
WRAPPER_POSITIONAL = {"timeout": 1}
SHELLS = ("sh", "bash", "dash", "zsh", "ksh")
JS_SPAWN = re.compile(r"""(?:spawn|spawnSync|exec|execSync|execFile|execFileSync)\w*\(\s*['"`](?:\S*/)?git(?:\.exe)?\b""")


def _is_git_word(value):
    return isinstance(value, str) and os.path.basename(value.replace("\\", "/")) in ("git", "git.exe")


def _call_name(call):
    f = call.func
    return f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""


def _strings(node):
    for n in ast.walk(node):
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            yield n.value


def _git_value(v, names):
    """True when the expression is the program git: the word, a Name bound to it, `git_bin()` (or its alias), `shutil.which("git")`."""
    if isinstance(v, ast.Constant):
        return _is_git_word(v.value)
    if isinstance(v, ast.Name):
        return v.id in names
    if isinstance(v, ast.Call):
        name = _call_name(v)
        return name in names or name == "git_bin" or (name == "which" and bool(v.args) and isinstance(v.args[0], ast.Constant) and _is_git_word(v.args[0].value))
    return False


def git_names(tree):
    """The names bound to the program git or to git_bin: `GIT = "git"`, `GIT: str = ...`, `GIT, X = "git", 1`, `from sdrlib import git_bin as gb`."""
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] == "sdrlib":
            names.update(a.asname for a in n.names if a.name == "git_bin" and a.asname)
    for _ in range(2):  # a name bound to another bound name
        for n in ast.walk(tree):
            pairs = []
            if isinstance(n, ast.Assign):
                for t in n.targets:
                    if isinstance(t, ast.Tuple) and isinstance(n.value, ast.Tuple) and len(t.elts) == len(n.value.elts):
                        pairs += list(zip(t.elts, n.value.elts))
                    else:
                        pairs.append((t, n.value))
            elif isinstance(n, ast.AnnAssign) and n.value is not None:
                pairs.append((n.target, n.value))
            names.update(t.id for t, v in pairs if isinstance(t, ast.Name) and _git_value(v, names))
    return names


def shell_names(tree):
    """The names bound to a string that runs git through a shell: `cmd = "git status"`."""
    out = set()
    for n in ast.walk(tree):
        v = getattr(n, "value", None)
        if isinstance(n, (ast.Assign, ast.AnnAssign)) and v is not None and (_argv_shell_git(v.elts, ()) if isinstance(v, (ast.List, ast.Tuple))
                                                                              else any(SHELL_GIT.search(x) for x in _strings(v))):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            out.update(t.id for t in targets if isinstance(t, ast.Name))
    return out


def _word(node):
    """The program name of a constant string element (its basename), '' for anything else."""
    return os.path.basename(node.value.replace("\\", "/")) if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""


def _skip_wrappers(elts):
    """The index of the command an argv really starts, looking through the small known list of wrappers (`env X=1 -u Y`, `timeout 5`, `nice -n 3`,
    `nohup`, `sudo -u x`, `setsid`, `stdbuf -o0`); len(elts) when nothing is left."""
    i = 0
    while i < len(elts):
        name = _word(elts[i])
        if name not in WRAPPERS:
            return i
        valued, positional = WRAPPERS[name], WRAPPER_POSITIONAL.get(name, 0)
        i += 1
        while i < len(elts):
            w = elts[i].value if isinstance(elts[i], ast.Constant) and isinstance(elts[i].value, str) else None
            if w is None:
                break
            if name == "env" and "=" in w and not w.startswith("-"):
                i += 1  # VAR=value
            elif w.startswith("-") and w != "-":
                i += 2 if w in valued else 1
            else:
                break
        i += positional
    return i


def _argv_shell_git(elts, names):
    """`sh -c "git status"`: the argv's command (after the wrappers) is a shell, and the string that follows its -c flag runs git."""
    i = _skip_wrappers(elts)
    if i >= len(elts) or _word(elts[i]) not in SHELLS:
        return False
    for j in range(i + 1, len(elts) - 1):
        flag = elts[j].value if isinstance(elts[j], ast.Constant) and isinstance(elts[j].value, str) else ""
        if flag.startswith("-") and not flag.startswith("--") and "c" in flag:
            return any(SHELL_GIT.search(x) for x in _strings(elts[j + 1]))
    return False


def _starts_git(node, names):
    if isinstance(node, (ast.List, ast.Tuple)):
        i = _skip_wrappers(node.elts)
        first = node.elts[i] if i < len(node.elts) else None
        second = node.elts[i + 1] if i + 1 < len(node.elts) else None
        if isinstance(second, ast.Constant) and isinstance(second.value, str) and any(c.isspace() for c in second.value):
            return False  # ("git", "git clone x"): a table row, not an argv
        return first is not None and _git_value(first, names)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _starts_git(node.left, names)
    return False


EXEC_NAME = re.compile(r"^(?:exec(?:l|v)p?e?|spawn(?:l|v)p?e?|posix_spawnp?|create_subprocess_exec)$")


def _positional_git(call, names):
    """`os.execlp("git", "git", ...)`, `os.spawnlp(os.P_WAIT, "git", "git", ...)`, `asyncio.create_subprocess_exec("git", ...)`: the program is a positional
    argument, not the head of a list (and a wrapper in front of it, `os.execlp("env", "env", "X=1", "git")`, is looked through)."""
    name = _call_name(call)
    if not EXEC_NAME.match(name) or any(isinstance(a, ast.Starred) for a in call.args):
        return False
    args = list(call.args)
    if name.startswith("spawn"):
        args = args[1:]  # the first is the mode (os.P_WAIT)
    if not args:
        return False
    if name == "create_subprocess_exec":
        words = args
    else:
        if _git_value(args[0], names):
            return True
        words = args[1:]  # the path, then argv[0] and the rest (a list argument is a list node, read by _starts_git)
    i = _skip_wrappers(words)
    return i < len(words) and _git_value(words[i], names)


def _is_runner(call):
    name = _call_name(call)
    return name in SUBPROCESS_FUNCS or name.startswith("spawn") or name.startswith("create_subprocess_")


def _shell_arg_git(a, snames, names):
    """One argument of a runner runs git through a shell: a string with `git <word>` in it, a Name bound to one, or an argv list whose COMMAND (after
    the wrappers) is a shell given `-c "git ..."`. A list that merely carries the words (`["grep", "-n", "git status", f]`) runs no git."""
    if isinstance(a, (ast.List, ast.Tuple)):
        return _argv_shell_git(a.elts, names)
    return any(SHELL_GIT.search(x) for x in _strings(a)) or (isinstance(a, ast.Name) and a.id in snames)


def hand_git_lines(node, names, snames=frozenset()):
    """[line] of every start of git by hand under `node` (see the module docstring)."""
    lines = set()
    for n in ast.walk(node):
        if _starts_git(n, names):
            lines.add(n.lineno)
        elif isinstance(n, ast.Call) and (_is_runner(n) or EXEC_NAME.match(_call_name(n))):
            args = list(n.args) + [k.value for k in n.keywords if k.arg in ("args", "cmd", "command")]
            if _positional_git(n, names) or (_is_runner(n) and any(_shell_arg_git(a, snames, names) for a in args)):
                lines.add(n.lineno)
    return sorted(lines)


def init_lines(node, names=frozenset(), snames=frozenset()):
    """[line] of every place that builds a repository: a call with the string `init` as an argument, a list or tuple whose first or second element is it, a shell `git init`."""
    lines = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Call) and any(isinstance(a, ast.Constant) and a.value == "init" for a in n.args):
            lines.add(n.lineno)
        elif isinstance(n, (ast.List, ast.Tuple)) and any(isinstance(e, ast.Constant) and e.value == "init" for e in n.elts[:2]):
            lines.add(n.lineno)
        elif isinstance(n, ast.Call) and _is_runner(n) and any(re.search(r"\bgit\s+init\b", x) for x in _strings(n)):
            lines.add(n.lineno)
    return sorted(lines)


class Path(object):
    """The path a script takes, from its `__main__` block, and what a helper covers on it (see the module docstring)."""

    def __init__(self, tree, helpers, collect, extra=(), tolerant=False):
        self.tolerant = tolerant  # ALLOWED_TOLERANT: a scrub anywhere in a try body counts (see the module docstring)
        self.tree, self.helpers, self.collect, self.extra = tree, tuple(helpers), collect, tuple(extra)
        self.defs = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
        self.sdrlib_names = {(a.asname or a.name): a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] == "sdrlib" for a in n.names}
        self.tables = {t.id: [x.id for x in ast.walk(n.value) if isinstance(x, ast.Name) and x.id in self.defs]
                       for n in tree.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
        self.tables = {k: v for k, v in self.tables.items() if v and k not in self.defs}
        self.sdrlib_mods = {"sdrlib"} | {a.asname for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names if a.name == "sdrlib" and a.asname}  # `import sdrlib as sl`
        self.uncovered, self.seen = set(), set()
        self.iso_names = set()  # a Name bound to a constructed git_isolation(...): `iso = sdrlib.git_isolation(); iso.start()`
        for n in ast.walk(tree):
            if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) and self._named(n.value, "git_isolation"):
                self.iso_names.update(t.id for t in n.targets if isinstance(t, ast.Name))

    def is_helper(self, call):
        """A call of one of sdrlib's helpers (or of an `extra` name), by name only: whether it COVERS is `covers`."""
        f = call.func
        if isinstance(f, ast.Attribute):
            return f.attr in self.helpers and isinstance(f.value, ast.Name) and f.value.id in self.sdrlib_mods
        if isinstance(f, ast.Name):
            if f.id in self.extra:
                return True
            return self.sdrlib_names.get(f.id) in self.helpers and f.id not in self.defs
        return False

    def _named(self, call, name):
        f = call.func
        if isinstance(f, ast.Attribute):
            return f.attr == name and isinstance(f.value, ast.Name) and f.value.id in self.sdrlib_mods
        return isinstance(f, ast.Name) and self.sdrlib_names.get(f.id) == name and f.id not in self.defs

    def is_isolation(self, node):
        """The expression IS `sdrlib.git_isolation(...)` (constructed: it scrubs nothing until `.start()` or `with`), or a Name bound to one."""
        if "git_isolation" not in self.helpers:
            return False
        if isinstance(node, ast.Call):
            return self._named(node, "git_isolation")
        return isinstance(node, ast.Name) and node.id in self.iso_names

    def covers_call(self, call):
        """The call, standing alone as a statement (or as the whole value of an assignment), DOES scrub: `sdrlib.scrub_git_environ()` with no
        argument or with the process's own `os.environ` (a dict argument scrubs only that dict), `<isolation>.start()`, or an `extra` name called with
        no argument. A `git_isolation(...)` that is only constructed, or one inside an `or`, a conditional expression, a lambda or a walrus, does not."""
        if not isinstance(call, ast.Call):
            return False
        f = call.func
        if isinstance(f, ast.Attribute) and f.attr == "start" and not call.args and not call.keywords:
            return self.is_isolation(f.value)
        if "scrub_git_environ" in self.helpers and self._named(call, "scrub_git_environ"):
            if call.keywords:
                return False
            return not call.args or (len(call.args) == 1 and isinstance(call.args[0], ast.Attribute) and call.args[0].attr == "environ"
                                     and isinstance(call.args[0].value, ast.Name) and call.args[0].value.id == "os")
        if isinstance(f, ast.Name) and f.id in self.extra:
            return not call.args and not call.keywords
        return False

    def covers_stmt(self, st):
        """A statement-level call, or an assignment whose whole value is such a call (`it = sdrlib.git_isolation().start()`)."""
        if isinstance(st, ast.Expr):
            return self.covers_call(st.value)
        if isinstance(st, (ast.Assign, ast.AnnAssign)):
            return self.covers_call(st.value)
        return False

    def has_main(self):
        return any(_is_main_guard(s) for s in self.tree.body)

    def run(self):
        covered = False
        for st in self.tree.body:
            if _is_main_guard(st):
                self.block(st.body, covered)
            elif isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            elif self.covers_stmt(st):
                covered = True
            elif not covered:
                self.uncovered.update(self.collect(st))
        return sorted(self.uncovered)

    def refs(self, node):
        """The module functions and classes a node names, in source order."""
        found = []
        for n in ast.walk(node):
            if isinstance(n, ast.Name) and n.id in self.defs:
                found.append((n.lineno, n.col_offset, [n.id]))
            elif isinstance(n, ast.Name) and n.id in self.tables:  # a dispatch table: every function it holds may be the one called
                found.append((n.lineno, n.col_offset, self.tables[n.id]))
        return [name for _l, _c, names in sorted(found, key=lambda f: (f[0], f[1])) for name in names]

    def call(self, name, covered):
        key = (name, covered)
        if key in self.seen:
            return False
        self.seen.add(key)
        node = self.defs[name]
        if isinstance(node, ast.ClassDef):
            for m in node.body:
                if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    self.block(m.body, covered)
            return False
        return self.block(node.body, covered)

    def block(self, stmts, covered):
        """Walk `stmts` in order; returns whether a helper stands at their top level by the end (it stays on for the caller)."""
        for st in stmts:
            if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if self.covers_stmt(st):
                covered = True
                continue
            if isinstance(st, (ast.With, ast.AsyncWith)):
                inner = covered or any(self.is_isolation(i.context_expr) for i in st.items)
                for i in st.items:
                    for name in self.refs(i.context_expr):
                        inner = self.call(name, covered) or inner
                self.block(st.body, inner)
            elif isinstance(st, ast.If):
                for name in self.refs(st.test):
                    self.call(name, covered)
                self.block(st.body, covered)
                self.block(st.orelse, covered)
            elif isinstance(st, ast.Try):
                # a tolerant loader: the helper sits in the body of a try. It covers what follows the try only when it is the FIRST statement of the
                # body: anything before it can raise and skip it, and the handler then goes on without the scrub.
                first = bool(st.body) and self.covers_stmt(st.body[0])
                inside = self.block(st.body, covered)
                covered = covered or first or (self.tolerant and inside)
                for h in st.handlers:
                    self.block(h.body, covered)
                self.block(st.orelse, covered)
                self.block(st.finalbody, covered)
            elif isinstance(st, (ast.For, ast.AsyncFor, ast.While)):
                for name in self.refs(st.iter if hasattr(st, "iter") else st.test):
                    self.call(name, covered)
                self.block(st.body, covered)
                self.block(st.orelse, covered)
            else:
                if not covered:
                    self.uncovered.update(self.collect(st))
                for name in self.refs(st):
                    if self.call(name, covered):
                        covered = True
        return covered


def _is_main_guard(stmt):
    return (isinstance(stmt, ast.If) and isinstance(stmt.test, ast.Compare) and isinstance(stmt.test.left, ast.Name)
            and stmt.test.left.id == "__name__")


def _python_files(ctx):
    """[(relative path, tree)] of every python file under scripts/ except sdrlib.py and scripts/invariants/ itself; a file that does not parse is already one failed check."""
    out = []
    skip = os.path.join(ctx.root, "scripts", "invariants")
    for d, dirs, files in os.walk(os.path.join(ctx.root, "scripts")):
        dirs[:] = sorted(x for x in dirs if x != "__pycache__" and os.path.join(d, x) != skip)
        for f in sorted(files):
            rel = os.path.relpath(os.path.join(d, f), ctx.root).replace(os.sep, "/")
            if rel == "scripts/sdrlib.py":
                continue
            first = (ctx.read(*rel.split("/")) or "").split("\n", 1)[0]
            if not (f.endswith(".py") or ("." not in f and first.startswith("#!") and "python" in first)):
                continue
            tree = ctx.parse(rel)
            if tree is not None:
                out.append((rel, tree))
    return out


def _other_files(ctx):
    """[(relative path, text)] of the .sh, .js and .mjs files under scripts/, every file of scripts/hooks, and install.sh."""
    out = []
    for d, dirs, files in os.walk(os.path.join(ctx.root, "scripts")):
        dirs[:] = sorted(x for x in dirs if x != "__pycache__")
        for f in sorted(files):
            rel = os.path.relpath(os.path.join(d, f), ctx.root).replace(os.sep, "/")
            if f.endswith((".sh", ".js", ".mjs")) or rel.startswith("scripts/hooks/"):
                text = ctx.read(*rel.split("/"))
                if text is not None:
                    out.append((rel, text))
    text = ctx.read("install.sh")
    if text is not None:
        out.append(("install.sh", text))
    return out


def required_vars(ctx):
    """(names, readable): sdrlib.GIT_SCRUB of the tree under judgement plus GIT_PREFIX; REQUIRED when sdrlib.py has no readable tuple."""
    tree = ctx.parse("scripts/sdrlib.py")
    for n in (tree.body if tree is not None else []):
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "GIT_SCRUB" for t in n.targets) and isinstance(n.value, (ast.Tuple, ast.List)):
            names = [e.value for e in n.value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
            if names and len(names) == len(n.value.elts):
                return tuple(names) + ("GIT_PREFIX",), True
    return REQUIRED, False


def shell_problem(rel, text, required=REQUIRED):
    """'' when the file runs no git or has unset the required variables (across any number of `unset` commands) before the first one, or runs it
    under `env -u` for all seven; else what is wrong."""
    if rel.endswith((".js", ".mjs")):
        return "starts git with child_process and never unsets the repository variables" if JS_SPAWN.search(text) else ""
    lines = [("" if ln.lstrip().startswith("#") or re.match(r"\s*(echo|printf)\b", ln) else ln) for ln in text.splitlines()]
    unset = set()
    for number, line in enumerate(lines, 1):
        for segment in re.split(r"&&|\|\||;", line):  # `unset A B && git status` is two commands
            if re.match(r"\s*unset\b", segment):
                unset.update(re.findall(r"\bGIT_[A-Z_]+\b", segment))
            elif SHELL_RUN.search(segment):
                if not (set(required) <= unset or (re.search(r"\benv\b", segment) and all(re.search(r"-u\s+%s\b" % v, segment) for v in required))):
                    return "runs git (line %d) and has not unset %s before it" % (number, ", ".join(v for v in required if v not in unset))
    return ""


def hook_problem(text, required=REQUIRED):
    """'' when the hook's py() runs python under `env -u` for every variable of `required`; else what is missing. The hook file is ALLOWED wholesale (it runs
    git as a hook, in the commit's own environment), so this is the one comparison its checks get: py() starts every check the hook runs."""
    m = re.search(r"^py\(\)\s*\{(.*?)^\}", text, re.M | re.S)
    if m is None:
        return "has no py() function to read the `env -u` list from"
    body = "\n".join(ln for ln in m.group(1).splitlines() if not ln.lstrip().startswith("#"))
    unset = set(re.findall(r"-u\s+(GIT_[A-Z_]+)\b", body)) if re.search(r"\benv\b", body) else set()
    missing = [v for v in required if v not in unset]
    return "py() does not `env -u` %s" % ", ".join(missing) if missing else ""


def loud_scrub_loader(tree):
    """check-consistency.py's scrub_git_environment must not swallow a failed load: its `except` handler prints and records the error (SCRUB_ERROR)."""
    for n in tree.body:
        if isinstance(n, ast.FunctionDef) and n.name == "scrub_git_environment":
            handlers = [h for t_ in ast.walk(n) if isinstance(t_, ast.Try) for h in t_.handlers]
            return bool(handlers) and all(any(isinstance(x, ast.Call) and _call_name(x) == "print" for b in h.body for x in ast.walk(b))
                                          and any(isinstance(x, ast.Name) and x.id == "SCRUB_ERROR" and isinstance(x.ctx, ast.Store) for b in h.body for x in ast.walk(b))
                                          for h in handlers)
    return False


# Set by a plant and consumed (popped) by the next run: the error `ctx.scrub_error` would carry when sdrlib.py failed to load, which no plant's copy can cause (the
# checker that runs is not the copy's). An environment variable because the plant's copy loads its own instance of this module.
FORCED_ENV = "SDR_PLANT_FORCED_SCRUB_ERROR"


def run(ctx):
    files = _python_files(ctx)
    scrub, ceiling = [], []
    for rel, tree in files:
        if rel in ALLOWED:
            continue
        names, snames = git_names(tree), shell_names(tree)
        hand = hand_git_lines(tree, names, snames)
        if hand:
            p = Path(tree, SCRUBS, lambda st: hand_git_lines(st, names, snames))
            lines = p.run()
            if not p.has_main():
                scrub.append("%s:%d: starts git by hand and has no __main__ block that starts it" % (rel, hand[0]))
            elif lines:
                scrub.append("%s:%d: starts git by hand where no sdrlib.scrub_git_environ or git_isolation has run before it on the path from __main__" % (rel, lines[0]))
        if rel not in CEILING_ALLOWED and init_lines(tree) and (hand or any(isinstance(n, ast.Call) and _call_name(n) in ("git", "gitq") for n in ast.walk(tree))):
            p = Path(tree, ("git_isolation",), lambda st: init_lines(st, names, snames))
            lines = p.run()
            if not p.has_main():
                ceiling.append("%s: builds a repository and has no __main__ block that starts it" % rel)
            elif lines:
                ceiling.append("%s:%d: builds a repository where no sdrlib.git_isolation (the ceiling) has run before it on the path from __main__" % (rel, lines[0]))
    ctx.check("every script that starts git by hand scrubs git's environment before it (sdrlib.scrub_git_environ or git_isolation)", bool(files) and not scrub,
              "\n".join(scrub) or "scanned no script")
    ctx.check("every script that builds a repository sets the ceiling before it (sdrlib.git_isolation)", bool(files) and not ceiling, "\n".join(ceiling) or "scanned no script")
    required, readable = required_vars(ctx)
    other = ["%s: %s; name it in ALLOWED with the reason if it must keep the environment" % (rel, shell_problem(rel, text, required))
             for rel, text in _other_files(ctx) if rel not in ALLOWED and shell_problem(rel, text, required)]
    hook = ctx.read(*HOOK_PY.split("/"))
    if hook is not None and hook_problem(hook, required):
        other.append("%s: %s; its `env -u` list must cover sdrlib.GIT_SCRUB and GIT_PREFIX" % (HOOK_PY, hook_problem(hook, required)))
    ctx.check("every shell, js, mjs and hook file that runs git unsets the repository variables (sdrlib.GIT_SCRUB and GIT_PREFIX) first or is allowed, with a reason",
              readable and not other, "\n".join(other) or "scripts/sdrlib.py has no readable GIT_SCRUB tuple of strings")
    ctx.check("every ALLOWED file exists and gives a reason", all(ctx.read(*rel.split("/")) is not None and len(why) > 20 for rel, why in list(ALLOWED.items()) + list(CEILING_ALLOWED.items()))
              and all(ctx.read(*rel.split(":")[0].split("/")) is not None and len(why) > 20 for rel, why in ALLOWED_TOLERANT.items()),
              "an ALLOWED entry names no file, or no reason")
    plug_hand, d = [], os.path.join(ctx.root, "scripts", "invariants")
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if f.endswith(".py"):
            tree = ctx.parse("scripts/invariants/" + f)
            if tree is not None and hand_git_lines(tree, git_names(tree), shell_names(tree)):
                plug_hand.append(f)
    host = ctx.parse("scripts/check-consistency.py")
    forced = os.environ.pop(FORCED_ENV, "")
    load_error = forced or getattr(ctx, "scrub_error", "")
    ctx.check("check-consistency.py scrubs git's environment for the plug-ins that start git (%s)" % (", ".join(plug_hand) or "none today"),
              host is not None and (not plug_hand or _main_scrubs(host)) and loud_scrub_loader(host) and not load_error,
              ("scripts/check-consistency.py: sdrlib.py did not load, so git's environment was NOT scrubbed (%s)" % load_error) if load_error
              else "scripts/check-consistency.py: main() never reaches sdrlib.scrub_git_environ, or scrub_git_environment swallows a failed load of sdrlib.py")


def _main_scrubs(tree):
    """True when `main` calls `scrub_git_environment` at its top level and that function calls sdrlib's scrub."""
    funcs = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    if "main" not in funcs or "scrub_git_environment" not in funcs:
        return False
    p = Path(tree, SCRUBS, lambda st: [], extra=("scrub_git_environment",))
    return p.block(funcs["main"].body, False) and Path(tree, SCRUBS, lambda st: [], tolerant="scripts/check-consistency.py:scrub_git_environment" in ALLOWED_TOLERANT).block(funcs["scrub_git_environment"].body, False)


def _write(w, rel, text):
    path = os.path.join(w, *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


MAIN = '\n\nif __name__ == "__main__":\n    main(1)\n'
HEAD = "import subprocess\nimport sdrlib\n\n\n"


def _script(rel, body, head=HEAD, tail=MAIN):
    return lambda w: _write(w, rel, head + "def main(root):\n" + body + tail)


def _file(rel, text):
    return lambda w: _write(w, rel, text)


def _edit_host(w, old, new):
    path = os.path.join(w, "scripts", "check-consistency.py")
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text.replace(old, new))


def _edit_file(w, rel, old, new):
    path = os.path.join(w, *rel.split("/"))
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    if old not in text:
        raise AssertionError("plant: %r not found in %s" % (old, rel))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text.replace(old, new, 1))


def plants(ctx):
    scrub = "starts git by hand"
    ceil = "builds a repository"
    shell = "shell, js, mjs and hook"
    bare = "    return subprocess.run([\"git\", \"-C\", root, \"status\"])\n"
    init = "    subprocess.run([\"git\", \"init\", \"-q\", root])\n"
    z = "scripts/zziso.py"
    plug = lambda w: _write(w, "scripts/invariants/zzgit.py", "import subprocess\n\nsubprocess.run([\"git\", \"status\"])\n")
    two = lambda git_fn, rest: _file(z, HEAD + git_fn + "\n\ndef scrub():\n    sdrlib.scrub_git_environ()\n\n\ndef selftest():\n    with sdrlib.git_isolation():\n        pass\n\n\n" + rest)
    gitfn = "def do_git(root):\n" + bare
    sh_ok = "#!/usr/bin/env bash\nunset " + " ".join(REQUIRED) + "\n"
    return [
        ("a hand-started git in a shipped script with no scrub", _script(z, bare), True, scrub),
        ("the same with the scrub called at the top of main (must pass)", _script(z, "    sdrlib.scrub_git_environ()\n" + bare), False, scrub),
        ("the same in a fixture of the pipeline", _script("scripts/fixtures/pipeline/zziso.py", bare), True, scrub),
        ("the same in scripts/clauses", _script("scripts/clauses/zziso.py", bare), True, scrub),
        ("the same in a directory nobody listed", _script("scripts/fixtures/zzdeep/zzdeeper/zziso.py", bare), True, scrub),
        ("the same in a directory named invariants below scripts/fixtures", _script("scripts/fixtures/invariants/zziso.py", bare), True, scrub),
        ("the same in an extensionless python file", _file("scripts/zzscript", "#!/usr/bin/env python3\n" + HEAD + "def main(root):\n" + bare + MAIN), True, scrub),
        ("an argv extended by concatenation", _script(z, "    return subprocess.run([\"git\"] + [\"status\"])\n"), True, scrub),
        ("(a) the argv head is a Name bound to \"git\"", _script(z, "    return subprocess.run([GIT, \"status\"])\n", HEAD + "GIT = \"git\"\n\n\n"), True, scrub),
        ("(a) the argv head is a Name bound to git_bin()", _script(z, "    return subprocess.run([GIT, \"status\"])\n", HEAD + "GIT = sdrlib.git_bin()\n\n\n"), True, scrub),
        ("(a) the argv head is an annotated Name", _script(z, "    return subprocess.run([GIT, \"status\"])\n", HEAD + "GIT: str = \"git\"\n\n\n"), True, scrub),
        ("(a) the argv head is a Name from a tuple assignment", _script(z, "    return subprocess.run([GIT, \"status\"])\n", HEAD + "GIT, OTHER = \"git\", 1\n\n\n"), True, scrub),
        ("(a) the argv head is a call of git_bin written inline", _script(z, "    return subprocess.run([sdrlib.git_bin(), \"status\"])\n"), True, scrub),
        ("(a) the argv head is an imported alias of git_bin", _script(z, "    return subprocess.run([gb(), \"status\"])\n", "import subprocess\nfrom sdrlib import git_bin as gb\n\n\n"), True, scrub),
        ("(a) the program is git.exe", _script(z, "    return subprocess.run([\"git.exe\", \"status\"])\n"), True, scrub),
        ("(b) a shell string that runs git", _script(z, "    return subprocess.run(\"git -C x commit\", shell=True)\n"), True, scrub),
        ("(b) sh -c with git in the string", _script(z, "    return subprocess.run([\"sh\", \"-c\", \"git init -q x\"])\n"), True, scrub),
        ("(b) a runner other than subprocess with a git shell string", _script(z, "    return run_cmd(\"cd x && git status\")\n"), True, scrub),
        ("(b) os.system of a Name bound to a git string", _script(z, "    cmd = \"git status\"\n    return os.system(cmd)\n", "import os\n" + HEAD), True, scrub),
        ("(b) os.spawnvp of git", _script(z, "    return os.spawnvp(os.P_WAIT, \"git\", [\"git\", \"status\"])\n", "import os\n" + HEAD), True, scrub),
        ("(b) asyncio.create_subprocess_shell of git", _script(z, "    return asyncio.create_subprocess_shell(\"git status\")\n", "import asyncio\n" + HEAD), True, scrub),
        ("a shell string that runs another program (must pass)", _script(z, "    return subprocess.run(\"ls -l\", shell=True)\n"), False, scrub),
        ("a list that starts with another program and names git (must pass)", _script(z, "    return subprocess.run([\"echo\", \"git\"])\n"), False, scrub),
        ("(c) a conditional isolation, then a hand-started git outside it", _script(z, "    if root:\n        with sdrlib.git_isolation():\n            return 1\n" + init), True, scrub),
        ("(c) the scrub is only inside an `if` that does not return", _script(z, "    if root:\n        sdrlib.scrub_git_environ()\n" + bare), True, scrub),
        ("a whole selftest path under git_isolation, then the scrub (must pass)", _script(z, "    if root:\n        with sdrlib.git_isolation():\n            return 1\n    sdrlib.scrub_git_environ()\n" + bare), False, scrub),
        ("(c) git_isolation covers a `with` block and the hand-started git stands after it", _script(z, "    with sdrlib.git_isolation():\n        pass\n" + bare), True, scrub),
        ("(c) the hand-started git stands before the scrub", _script(z, bare.replace("return ", "") + "    sdrlib.scrub_git_environ()\n"), True, scrub),
        ("the helper is only in a function the script never starts", _file(z, HEAD + "def _unused():\n    sdrlib.scrub_git_environ()\n\n\ndef main(root):\n" + bare + MAIN), True, scrub),
        ("an entry function with an unusual name (must pass)", _file(z, HEAD + "def go(root):\n    sdrlib.scrub_git_environ()\n" + bare + "\n\nif __name__ == \"__main__\":\n    go(1)\n"), False, scrub),
        ("(M3) a selftest function holds the helper, main starts git unscrubbed", two("", "def main(root):\n    if root:\n        return selftest()\n" + bare + MAIN), True, scrub),
        ("(M3) the scrub is in a sibling called AFTER the git function", two(gitfn, "def main(root):\n    do_git(root)\n    scrub()\n" + MAIN), True, scrub),
        ("(M3) the scrub is called AFTER main in the __main__ block", _file(z, HEAD + "def scrub():\n    sdrlib.scrub_git_environ()\n\n\ndef main(root):\n" + bare + "\n\nif __name__ == \"__main__\":\n    main(1)\n    scrub()\n"), True, scrub),
        ("(M3) the scrub is called BEFORE the git function (must pass)", two(gitfn, "def main(root):\n    scrub()\n    do_git(root)\n" + MAIN), False, scrub),
        ("(M3) a selftest function holds the helper and main scrubs first (must pass)", two("", "def main(root):\n    sdrlib.scrub_git_environ()\n    if root:\n        return selftest()\n" + bare + MAIN), False, scrub),
        ("a local function called scrub_git_environ is no helper", _file(z, "import subprocess\n\n\ndef scrub_git_environ():\n    pass\n\n\ndef main(root):\n    scrub_git_environ()\n" + bare + MAIN), True, scrub),
        ("a method of another object called scrub_git_environ is no helper", _script(z, "    other.scrub_git_environ()\n" + bare), True, scrub),
        ("(F4) a scrub inside a try body covers what follows (must pass)", _script(z, "    try:\n        sdrlib.scrub_git_environ()\n    except Exception:\n        pass\n" + bare), False, scrub),
        ("(F4) a git inside an if branch with no scrub", _script(z, "    if root:\n        subprocess.run([\"git\", \"status\"])\n"), True, scrub),
        ("(F4) a git inside a with that is not the helper", _script(z, "    with open(root) as f:\n        subprocess.run([\"git\", \"status\"])\n"), True, scrub),
        ("(F4) git_isolation covers its with block only: the same function called again after it", _file(z, HEAD + "def do_git(root):\n" + bare + "\n\ndef main(root):\n    with sdrlib.git_isolation():\n        do_git(root)\n    do_git(root)\n" + MAIN), True, scrub),
        ("(F4) a class method that starts git, called from main", _file(z, HEAD + "class K(object):\n    def m(self):\n" + bare.replace("    return", "        return") + "\n\ndef main(root):\n    K().m()\n" + MAIN), True, scrub),
        ("(F4) a class method that starts git, called after the scrub (must pass)", _file(z, HEAD + "class K(object):\n    def m(self):\n" + bare.replace("    return", "        return") + "\n\ndef main(root):\n    sdrlib.scrub_git_environ()\n    K().m()\n" + MAIN), False, scrub),
        ("(F4) the helper is in the first argument and the function in the second (source order, must pass)", _file(z, HEAD + "def scrub():\n    sdrlib.scrub_git_environ()\n\n\ndef do_git(root):\n" + bare + "\n\ndef main(root):\n    h(wrap(wrap(scrub())), do_git(root))\n" + MAIN), False, scrub),
        ("(F4) argparse set_defaults(fn=...) names a function that starts git, no scrub", _file(z, HEAD + "def cmd_a(a):\n" + bare + "\n\ndef main(root):\n    ap.set_defaults(fn=cmd_a)\n    return a.fn(a)\n" + MAIN), True, scrub),
        ("(F4) the same with the scrub first in main (must pass)", _file(z, HEAD + "def cmd_a(a):\n" + bare + "\n\ndef main(root):\n    sdrlib.scrub_git_environ()\n    ap.set_defaults(fn=cmd_a)\n    return a.fn(a)\n" + MAIN), False, scrub),
        ("(F4) a dispatch table holds the function that starts git", _file(z, HEAD + "def cmd_a(a):\n" + bare + "\n\nTABLE = {'a': cmd_a}\n\n\ndef main(root):\n    return TABLE['a'](root)\n" + MAIN), True, scrub),
        ("(F4) the scrub is under a constant-false conditional expression", _script(z, "    x = sdrlib.scrub_git_environ() if False else 0\n" + bare), True, scrub),
        ("(F4) the scrub is behind `False and`", _script(z, "    False and sdrlib.scrub_git_environ()\n" + bare), True, scrub),
        ("(F4) the scrub is in a lambda that never runs", _script(z, "    f = lambda: sdrlib.scrub_git_environ()\n" + bare), True, scrub),
        ("(K-F11) the scrub is under a constant-true conditional expression: an assignment that merely contains the call covers nothing", _script(z, "    x = sdrlib.scrub_git_environ() if True else 0\n" + bare), True, scrub),
        ("(K-F11) (a) git_isolation constructed and never started", _script(z, "    iso = sdrlib.git_isolation()\n" + bare), True, scrub),
        ("(K-F11) (a) git_isolation constructed, and the ceiling rule's repository built after it", _script(z, "    iso = sdrlib.git_isolation()\n" + init), True, ceil),
        ("(K-F11) (a) a constructed git_isolation, then .start() on its Name (must pass)", _script(z, "    iso = sdrlib.git_isolation()\n    iso.start()\n" + bare), False, scrub),
        ("(K-F11) (a) git_isolation().start() as a statement (must pass)", _script(z, "    sdrlib.git_isolation().start()\n" + bare), False, scrub),
        ("(K-F11) (a) git_isolation().start() as a statement covers the ceiling rule too (must pass)", _script(z, "    sdrlib.git_isolation().start()\n" + init), False, ceil),
        ("(K-F11) (a) `with iso:` on a constructed git_isolation (must pass)", _script(z, "    iso = sdrlib.git_isolation()\n    with iso:\n    " + init), False, ceil),
        ("(K-F11) (a) a git_isolation constructed as an argument of another call", _script(z, "    keep(sdrlib.git_isolation())\n" + bare), True, scrub),
        ("(K-F11) (b) scrub_git_environ of a dict that is not the process's", _script(z, "    sdrlib.scrub_git_environ({})\n" + bare), True, scrub),
        ("(K-F11) (b) scrub_git_environ of a copy of the environment", _script(z, "    sdrlib.scrub_git_environ(dict(os.environ))\n" + bare, "import os\n" + HEAD), True, scrub),
        ("(K-F11) (b) scrub_git_environ of os.environ itself (must pass)", _script(z, "    sdrlib.scrub_git_environ(os.environ)\n" + bare, "import os\n" + HEAD), False, scrub),
        ("(K-F11) (b) scrub_git_environ of the `environ` of another object", _script(z, "    sdrlib.scrub_git_environ(fake.environ)\n" + bare), True, scrub),
        ("(K-F11) (b) scrub_git_environ with a keyword argument", _script(z, "    sdrlib.scrub_git_environ(environ={})\n" + bare), True, scrub),
        ("(K-F11) (c) the scrub is the right arm of a non-constant `or`", _script(z, "    x = os.environ.get(\"X\") or sdrlib.scrub_git_environ()\n" + bare, "import os\n" + HEAD), True, scrub),
        ("(K-F11) (c) the scrub is the right arm of a non-constant `or`, as a statement", _script(z, "    root or sdrlib.scrub_git_environ()\n" + bare), True, scrub),
        ("(K-F11) (c) the scrub is the arm of a non-constant conditional expression", _script(z, "    sdrlib.scrub_git_environ() if root else None\n" + bare), True, scrub),
        ("(K-F11) (c) the scrub is bound by a walrus", _script(z, "    (x := sdrlib.scrub_git_environ())\n" + bare), True, scrub),
        ("(K-F11) (c) the scrub is inside a list", _script(z, "    x = [sdrlib.scrub_git_environ()]\n" + bare), True, scrub),
        ("(K-F11) (c) the scrub follows a statement that can raise, inside a try", _script(z, "    try:\n        risky()\n        sdrlib.scrub_git_environ()\n    except Exception:\n        pass\n" + bare), True, scrub),
        ("(K-F11) (c) the scrub is in the handler of a try, not the body", _script(z, "    try:\n        risky()\n    except Exception:\n        sdrlib.scrub_git_environ()\n" + bare), True, scrub),
        ("(K-F11) (c) the scrub assigned its own result (must pass)", _script(z, "    gone = sdrlib.scrub_git_environ()\n" + bare), False, scrub),
        ("(K-F11) the shell file unsets the old seven and not GIT_PREFIX", _file("scripts/zz.sh", "#!/usr/bin/env bash\nunset " + " ".join(REQUIRED[:7]) + "\ngit status\n"), True, shell),
        ("(K-F11) `env -u` for the old seven and not GIT_PREFIX", _file("scripts/zz.sh", "#!/usr/bin/env bash\nenv " + " ".join("-u " + v for v in REQUIRED[:7]) + " git status\n"), True, shell),
        ("(K-F11) the required set follows sdrlib.GIT_SCRUB: a new variable there is demanded of every shell file", lambda w: _edit_file(w, "scripts/sdrlib.py", "\"GIT_NAMESPACE\", \"GIT_WORK_TREE\"", "\"GIT_NAMESPACE\", \"GIT_ZZNEW\", \"GIT_WORK_TREE\""), True, shell),
        ("(K-F11) sdrlib.py has no readable GIT_SCRUB tuple", lambda w: _edit_file(w, "scripts/sdrlib.py", "GIT_SCRUB = (", "GIT_SCRUB = list(("), True, shell),
        ("a script that starts no git is not asked", _script(z, "    return subprocess.run([\"ls\"])\n"), False, scrub),
        ("a script that starts git and has no __main__ block", _file(z, HEAD + "def main(root):\n    sdrlib.scrub_git_environ()\n" + bare), True, scrub),
        ("a repository built with only the scrub", _script(z, "    sdrlib.scrub_git_environ()\n" + init), True, ceil),
        ("a repository built under git_isolation (must pass)", _script(z, "    with sdrlib.git_isolation():\n    " + init), False, ceil),
        ("a repository built through sdrlib.git without the ceiling", _script(z, "    sdrlib.git(root, \"init\", \"-q\")\n"), True, ceil),
        ("a repository built through sdrlib.git under git_isolation (must pass)", _script(z, "    with sdrlib.git_isolation():\n        sdrlib.git(root, \"init\", \"-q\")\n"), False, ceil),
        ("a repository built by a shell string", _script(z, "    sdrlib.scrub_git_environ()\n    subprocess.run(\"git init -q x\", shell=True)\n"), True, ceil),
        ("a shell script that runs git with no scrub", _file("scripts/zz.sh", "#!/usr/bin/env bash\ngit config core.hooksPath x\n"), True, shell),
        ("a shell script that runs git after the full unset (must pass)", _file("scripts/zz.sh", sh_ok + "git config core.hooksPath x\n"), False, shell),
        ("(F4) `env -u GIT_DIR git` is a partial unset", _file("scripts/zz.sh", "#!/usr/bin/env bash\nenv -u GIT_DIR git status\n"), True, shell),
        ("(F4) `env -u` for all seven before git (must pass)", _file("scripts/zz.sh", "#!/usr/bin/env bash\nenv " + " ".join("-u " + v for v in REQUIRED) + " git status\n"), False, shell),
        ("(F4) the seven variables split over two unset lines (must pass)", _file("scripts/zz.sh", "#!/usr/bin/env bash\nunset " + " ".join(REQUIRED[:3]) + "\nunset " + " ".join(REQUIRED[3:]) + "\ngit status\n"), False, shell),
        ("(F4) unset and git on one line joined by && (must pass)", _file("scripts/zz.sh", "#!/usr/bin/env bash\nunset " + " ".join(REQUIRED) + " && git status\n"), False, shell),
        ("(F4) one unset line short of the seven, then git", _file("scripts/zz.sh", "#!/usr/bin/env bash\nunset " + " ".join(REQUIRED[:3]) + "\ngit status\n"), True, shell),
        ("(F4) an indented comment holding the unset", _file("scripts/zz.sh", "#!/usr/bin/env bash\n    # unset " + " ".join(REQUIRED) + "\ngit status\n"), True, shell),
        ("(F4) an indented echo holding the unset", _file("scripts/zz.sh", "#!/usr/bin/env bash\n    echo \"unset " + " ".join(REQUIRED) + "\"\ngit status\n"), True, shell),
        ("(F4) a printf holding the unset", _file("scripts/zz.sh", "#!/usr/bin/env bash\nprintf 'unset " + " ".join(REQUIRED) + "'\ngit status\n"), True, shell),
        ("(F4) an indented echo that names git runs no git (must pass)", _file("scripts/zz.sh", "#!/usr/bin/env bash\n    echo \"git status\"\n"), False, shell),
        ("(F4) an indented printf that names git runs no git (must pass)", _file("scripts/zz.sh", "#!/usr/bin/env bash\n    printf 'git status'\n"), False, shell),
        ("(F4) a partial unset and git on one line joined by &&", _file("scripts/zz.sh", "#!/usr/bin/env bash\nunset GIT_DIR && git status\n"), True, shell),
        ("(F4) os.spawnl of a shell that runs git", _script(z, "    return os.spawnl(os.P_WAIT, \"/bin/sh\", \"sh\", \"-c\", \"git status\")\n", "import os\n" + HEAD), True, scrub),
        ("(F4) a comment that only names git runs no git (must pass)", _file("scripts/zz.sh", "#!/usr/bin/env bash\n# git status\n    # git log\n"), False, shell),
        ("a shell script that only echoes git (must pass)", _file("scripts/zz.sh", "#!/usr/bin/env bash\necho \"git status\"\n"), False, shell),
        ("a shell command in a subshell", _file("scripts/zz.sh", "#!/usr/bin/env bash\nx=\"$(git rev-parse HEAD)\"\n"), True, shell),
        ("the unset is in a comment", _file("scripts/zz.sh", "#!/usr/bin/env bash\n# unset " + " ".join(REQUIRED) + "\ngit status\n"), True, shell),
        ("the unset is in an echo", _file("scripts/zz.sh", "#!/usr/bin/env bash\necho unset " + " ".join(REQUIRED) + "\ngit status\n"), True, shell),
        ("the unset comes after the git call", _file("scripts/zz.sh", "#!/usr/bin/env bash\ngit status\nunset " + " ".join(REQUIRED) + "\n"), True, shell),
        ("only GIT_DIR is unset", _file("scripts/zz.sh", "#!/usr/bin/env bash\nunset GIT_DIR\ngit status\n"), True, shell),
        ("`if git`", _file("scripts/zz.sh", "#!/usr/bin/env bash\nif git status; then :; fi\n"), True, shell),
        ("`! git`", _file("scripts/zz.sh", "#!/usr/bin/env bash\n! git status\n"), True, shell),
        ("`command git`", _file("scripts/zz.sh", "#!/usr/bin/env bash\ncommand git status\n"), True, shell),
        ("`exec git`", _file("scripts/zz.sh", "#!/usr/bin/env bash\nexec git status\n"), True, shell),
        ("`xargs git`", _file("scripts/zz.sh", "#!/usr/bin/env bash\nls | xargs git add\n"), True, shell),
        ("`then git`", _file("scripts/zz.sh", "#!/usr/bin/env bash\nif true; then git status; fi\n"), True, shell),
        ("a path to git", _file("scripts/zz.sh", "#!/usr/bin/env bash\n/usr/bin/git status\n"), True, shell),
        ("a hook that is not a .sh file", _file("scripts/hooks/zz-hook", "#!/usr/bin/env bash\ngit status\n"), True, shell),
        ("a node script that spawns git", _file("scripts/zz.mjs", "import { spawnSync } from 'node:child_process'\nspawnSync('git', ['status'])\n"), True, shell),
        ("a node script that spawns python (must pass)", _file("scripts/zz.mjs", "import { spawnSync } from 'node:child_process'\nspawnSync('python3', ['x'])\n"), False, shell),
        ("the installer runs git with no scrub", _file("install.sh", "#!/usr/bin/env bash\ngit config core.hooksPath x\n"), True, shell),
        ("(K-F12) a new variable in sdrlib.GIT_SCRUB, every shell file updated: the hook's py() list is the one left behind", lambda w: (
            _edit_file(w, "scripts/sdrlib.py", "\"GIT_NAMESPACE\", \"GIT_WORK_TREE\"", "\"GIT_NAMESPACE\", \"GIT_ZZNEW\", \"GIT_WORK_TREE\""),
            _edit_file(w, "scripts/hooks/install.sh", "GIT_NAMESPACE GIT_PREFIX", "GIT_NAMESPACE GIT_PREFIX GIT_ZZNEW")), True, "hook"),
        ("(K-F12) the same with the hook's py() updated too (must pass)", lambda w: (
            _edit_file(w, "scripts/sdrlib.py", "\"GIT_NAMESPACE\", \"GIT_WORK_TREE\"", "\"GIT_NAMESPACE\", \"GIT_ZZNEW\", \"GIT_WORK_TREE\""),
            _edit_file(w, "scripts/hooks/install.sh", "GIT_NAMESPACE GIT_PREFIX", "GIT_NAMESPACE GIT_PREFIX GIT_ZZNEW"),
            _edit_file(w, HOOK_PY, "-u GIT_NAMESPACE python3", "-u GIT_NAMESPACE -u GIT_ZZNEW python3"),
            _edit_file(w, "scripts/bump-version.sh", "-u GIT_NAMESPACE -u GIT_WORK_TREE", "-u GIT_NAMESPACE -u GIT_ZZNEW -u GIT_WORK_TREE"),   # each of its two git lines
            _edit_file(w, "scripts/bump-version.sh", "-u GIT_NAMESPACE -u GIT_WORK_TREE", "-u GIT_NAMESPACE -u GIT_ZZNEW -u GIT_WORK_TREE"),   # each of its two git lines
            _edit_file(w, "scripts/windows-lane.sh", "-u GIT_NAMESPACE -u GIT_WORK_TREE", "-u GIT_NAMESPACE -u GIT_ZZNEW -u GIT_WORK_TREE"),   # each of its two git lines
            _edit_file(w, "scripts/windows-lane.sh", "-u GIT_NAMESPACE -u GIT_WORK_TREE", "-u GIT_NAMESPACE -u GIT_ZZNEW -u GIT_WORK_TREE")), False, "hook"),
        ("(K-F12) GIT_PREFIX removed from the hook's py()", lambda w: _edit_file(w, HOOK_PY, "-u GIT_PREFIX ", ""), True, "hook"),
        ("(K-F12) the hook has no py() function", lambda w: _edit_file(w, HOOK_PY, "py() {", "pz() {"), True, "hook"),
        ("(K-F12) (2) asyncio.create_subprocess_exec with git as the first positional argument", _script(z, "    return asyncio.create_subprocess_exec(\"git\", \"status\")\n", "import asyncio\n" + HEAD), True, scrub),
        ("(K-F12) (2) os.execlp of git", _script(z, "    os.execlp(\"git\", \"git\", \"status\")\n", "import os\n" + HEAD), True, scrub),
        ("(K-F12) (2) os.spawnlp of git with positional arguments", _script(z, "    return os.spawnlp(os.P_WAIT, \"git\", \"git\", \"status\")\n", "import os\n" + HEAD), True, scrub),
        ("(K-F12) (2) os.execv of git_bin()", _script(z, "    os.execv(sdrlib.git_bin(), [\"x\", \"status\"])\n", "import os\n" + HEAD), True, scrub),
        ("(K-F12) (2) create_subprocess_exec through the wrapper env", _script(z, "    return asyncio.create_subprocess_exec(\"env\", \"X=1\", \"git\", \"status\")\n", "import asyncio\n" + HEAD), True, scrub),
        ("(K-F12) (2) create_subprocess_exec of another program that names git (must pass)", _script(z, "    return asyncio.create_subprocess_exec(\"echo\", \"git\", \"status\")\n", "import asyncio\n" + HEAD), False, scrub),
        ("(K-F12) (2) os.execlp of another program (must pass)", _script(z, "    os.execlp(\"ls\", \"ls\", \"git\")\n", "import os\n" + HEAD), False, scrub),
        ("(K-F12) (2) os.execlp of git after the scrub (must pass)", _script(z, "    sdrlib.scrub_git_environ()\n    os.execlp(\"git\", \"git\", \"status\")\n", "import os\n" + HEAD), False, scrub),
        ("(K-F12) (3) env X=1 git", _script(z, "    return subprocess.run([\"env\", \"X=1\", \"git\", \"status\"])\n"), True, scrub),
        ("(K-F12) (3) env -i -u X git", _script(z, "    return subprocess.run([\"env\", \"-i\", \"-u\", \"X\", \"git\", \"status\"])\n"), True, scrub),
        ("(K-F12) (3) timeout 5 git", _script(z, "    return subprocess.run([\"timeout\", \"5\", \"git\", \"status\"])\n"), True, scrub),
        ("(K-F12) (3) timeout -s KILL 5 git", _script(z, "    return subprocess.run([\"timeout\", \"-s\", \"KILL\", \"5\", \"git\", \"status\"])\n"), True, scrub),
        ("(K-F12) (3) nice git", _script(z, "    return subprocess.run([\"nice\", \"git\", \"status\"])\n"), True, scrub),
        ("(K-F12) (3) nice -n 5 git", _script(z, "    return subprocess.run([\"nice\", \"-n\", \"5\", \"git\", \"status\"])\n"), True, scrub),
        ("(K-F12) (3) nohup git", _script(z, "    return subprocess.run([\"nohup\", \"git\", \"status\"])\n"), True, scrub),
        ("(K-F12) (3) sudo -u x git", _script(z, "    return subprocess.run([\"sudo\", \"-u\", \"x\", \"git\", \"status\"])\n"), True, scrub),
        ("(K-F12) (3) setsid git", _script(z, "    return subprocess.run([\"setsid\", \"git\", \"status\"])\n"), True, scrub),
        ("(K-F12) (3) stdbuf -o0 git", _script(z, "    return subprocess.run([\"stdbuf\", \"-o0\", \"git\", \"status\"])\n"), True, scrub),
        ("(K-F12) (3) two wrappers in a row, then git", _script(z, "    return subprocess.run([\"nice\", \"env\", \"A=1\", \"git\", \"status\"])\n"), True, scrub),
        ("(K-F12) (3) a wrapper that runs another program (must pass)", _script(z, "    return subprocess.run([\"env\", \"X=1\", \"ls\", \"git\"])\n"), False, scrub),
        ("(K-F12) (3) env X=1 git after the scrub (must pass)", _script(z, "    sdrlib.scrub_git_environ()\n    return subprocess.run([\"env\", \"X=1\", \"git\", \"status\"])\n"), False, scrub),
        ("(K-F12) (3) sh -c with a wrapper in front of it", _script(z, "    return subprocess.run([\"env\", \"X=1\", \"sh\", \"-c\", \"git status\"])\n"), True, scrub),
        ("(K-F12) (3) grep for the words git status is no git (must pass)", _script(z, "    return subprocess.run([\"grep\", \"-n\", \"git status\", \"f\"])\n"), False, scrub),
        ("(K-F12) (3) echo of a git command line is no git (must pass)", _script(z, "    return subprocess.run([\"echo\", \"git status\"])\n"), False, scrub),
        ("(K-F12) (3) a Name bound to a grep argv that holds the words git status is no git (must pass)", _script(z, "    cmd = [\"grep\", \"git status\", \"f\"]\n    return subprocess.run(cmd)\n"), False, scrub),
        ("(K-F12) (3) a Name bound to an sh -c argv that runs git", _script(z, "    cmd = [\"sh\", \"-c\", \"git status\"]\n    return subprocess.run(cmd)\n"), True, scrub),
        ("(K-F12) (4) the loader's handler swallows a failed load of sdrlib.py", lambda w: _edit_host(w, "        print(\"check-consistency: git's environment was NOT scrubbed, \" + SCRUB_ERROR, file=sys.stderr)\n", "        pass\n"), True, "check-consistency.py scrubs"),
        ("(K-F12) (4) the loader's handler prints and records nothing", lambda w: _edit_host(w, "        SCRUB_ERROR = \"%s: %s: %s\" % (path, type(exc).__name__, exc)\n", "        _ERR = \"%s: %s: %s\" % (path, type(exc).__name__, exc)\n"), True, "check-consistency.py scrubs"),
        ("(K-F12) (4) the checker's sdrlib.py failed to load (the error ctx.scrub_error carries)", lambda w: os.environ.__setitem__(FORCED_ENV, "SyntaxError: x"), True, "check-consistency.py scrubs"),
        ("(K-F12) (4) the checker's sdrlib.py loaded (must pass)", lambda w: None, False, "check-consistency.py scrubs"),
        ("(K-F12) (5) a scrub through `import sdrlib as sl` covers", _script(z, "    sl.scrub_git_environ()\n" + bare, "import subprocess\nimport sdrlib as sl\n\n\n"), False, scrub),
        ("(K-F12) (5) a call through an alias of another module does not", _script(z, "    sl.scrub_git_environ()\n" + bare, "import subprocess\nimport other as sl\n\n\n"), True, scrub),
        ("(K-F12) (5) an alias of sdrlib after the git call does not cover", _script(z, bare.replace("return ", "") + "    sl.scrub_git_environ()\n", "import subprocess\nimport sdrlib as sl\n\n\n"), True, scrub),
        ("(K-F12) (5) `from sdrlib import scrub_git_environ as sg` covers", _script(z, "    sg()\n" + bare, "import subprocess\nfrom sdrlib import scrub_git_environ as sg\n\n\n"), False, scrub),
        ("(K-F12) (5) the same name imported from another module does not", _script(z, "    sg()\n" + bare, "import subprocess\nfrom other import scrub_git_environ as sg\n\n\n"), True, scrub),
        ("(K-F12) (5) git_isolation through an alias of sdrlib covers the ceiling rule", _script(z, "    sl.git_isolation().start()\n" + init, "import subprocess\nimport sdrlib as sl\n\n\n"), False, ceil),
        ("(K-F12) (5) git_isolation through an alias of another module does not", _script(z, "    sl.git_isolation().start()\n" + init, "import subprocess\nimport other as sl\n\n\n"), True, ceil),
        ("check-consistency.py loses the scrub while a plug-in starts git", lambda w: (_edit_host(w, "scrub_git_environ", "scrub_nothing"), plug(w)), True, "check-consistency.py scrubs"),
        ("check-consistency.py defines the scrub and main never calls it", lambda w: (_edit_host(w, "    scrub_git_environment()\n    root = ", "    root = "), plug(w)), True, "check-consistency.py scrubs"),
    ]
