# Layer: maintainer
"""The lessons ledger keeps its duplicated facts in step: the signals, the limit, the recorder's text, the slices that print it, the store.

scripts/lessons.py is the one writer and reader of the store; references/lessons.md is its prose, and two more files carry a copy of one of
its facts. Each fact is compared where it is written:

  1. the signals table of references/lessons.md (its first column) equals `SIGNALS` of lessons.py, both ways;
  2. `LIMIT` of lessons.py equals the number the reference states ("At most N lessons per feature");
  3. the recorder block of the RECORD prompt in scripts/roadmap-pipeline.js (the template literal of `RECORDER`, between its
     `// recorder: begin` / `// recorder: end` comments) equals the reference's text between `<!-- recorder:begin -->` and
     `<!-- recorder:end -->`, byte for byte (outer newlines off); registered whenever either file holds a block, and the pipeline
     must hold exactly one;
  4. feature-brief.py run on a scratch project whose main branch holds one confirmed lesson: `--for plan` prints it, `--for specify`
     does not (a lesson there could become a requirement nobody can later remove);
  5. `STORE_FILES` of config-guard.py equals `STORE_FILES` of lessons.py (the store a branch may not change is the store the brief reads).

Each check registers only when its subject exists in the tree judged; a subject that is there and cannot be read is a failed check.
"""

import ast
import os
import re
import shutil
import subprocess
import sys
import tempfile

COPY = ("scripts", "references/lessons.md")
ROADMAP = "# R\n\n## Execution Order\n\n### app-one\n\n- **objective** — print one thing.\n- **size** — Small\n- **implicit dimensions present** — none\n- **external contract consumed** — none\n"
PROBE_TEXT = "Probe lesson: assert the exact value a rule returns."

NAME = "lessons ledger"
LESSONS = "scripts/lessons.py"
REF = "references/lessons.md"
PIPE = "scripts/roadmap-pipeline.js"
BRIEF = "scripts/feature-brief.py"
GUARD = "scripts/config-guard.py"
REF_LIMIT = re.compile(r"At most (\d+) lessons per feature")
REF_BLOCK = re.compile(r"<!-- recorder:begin -->\n(.*?)\n<!-- recorder:end -->", re.S)
JS_BLOCK = re.compile(r"// recorder: begin\nconst RECORDER = `(.*?)`\n// recorder: end", re.S)


def constants(ctx, rel, names):
    """({name: literal value}, why) of the module-level assignments `names` of a python file of the tree."""
    tree = ctx.parse(rel)
    if tree is None:
        return {}, "%s cannot be parsed" % rel
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and node.targets[0].id in names:
            try:
                out[node.targets[0].id] = ast.literal_eval(node.value)
            except ValueError:
                pass
    missing = [n for n in names if n not in out]
    return out, ("%s has no literal %s" % (rel, ", ".join(missing)) if missing else "")


def signals_table(text):
    """[first-column words] of the table under `## The six signals`, backticks off; None when there is no such table."""
    m = re.search(r"^## The six signals\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    if not m:
        return None
    rows = [ln for ln in m.group(1).splitlines() if ln.startswith("|")]
    if len(rows) < 3:
        return None
    return [ln.split("|")[1].strip().strip("`") for ln in rows[2:]]


def run(ctx):
    ref = ctx.read(*REF.split("/"))
    if ref is None and not os.path.isfile(os.path.join(ctx.root, *LESSONS.split("/"))):
        ctx.check("%s: no lessons.py and no reference in this tree: nothing to compare" % NAME, True)
        return
    consts, why = constants(ctx, LESSONS, ("SIGNALS", "LIMIT", "STORE_FILES"))
    table = signals_table(ref or "")
    sig = consts.get("SIGNALS")
    ctx.check("%s: the signals table of %s equals SIGNALS of lessons.py, both ways" % (NAME, REF),
              isinstance(sig, tuple) and table is not None and len(table) == len(sig) and set(table) == set(sig),
              why or "table %r, SIGNALS %r: only in the table %s, only in SIGNALS %s" % (
                  table, sig, sorted(set(table or []) - set(sig or ())), sorted(set(sig or ()) - set(table or []))))
    stated = REF_LIMIT.findall(ref or "")
    ctx.check("%s: LIMIT of lessons.py equals the number of lessons per feature the reference states" % NAME,
              isinstance(consts.get("LIMIT"), int) and len(stated) == 1 and int(stated[0]) == consts["LIMIT"],
              why or "LIMIT %r, the reference states %r (exactly one `At most N lessons per feature` is required)" % (consts.get("LIMIT"), stated))
    pipe = ctx.read(*PIPE.split("/"))
    if (pipe is not None and "recorder: begin" in pipe) or "<!-- recorder:begin -->" in (ref or ""):  # either side holding a block registers the check
        js, md = JS_BLOCK.findall(pipe), REF_BLOCK.findall(ref or "")
        ctx.check("%s: the recorder block of the RECORD prompt in %s equals the reference's, byte for byte" % (NAME, PIPE),
                  len(js) == 1 and len((pipe or "").split("// recorder: begin")) == 2 and len(md) == 1 and js[0] == md[0] and "`" not in md[0] and "${" not in md[0],
                  "%d block(s) in %s (%d begin marker(s)), %d in %s%s" % (len(js), PIPE, (pipe or "").count("// recorder: begin"), len(md), REF,
                                                                       "" if len(js) != 1 or len(md) != 1 else ": they differ, or hold a backtick or ${"))
    if os.path.isfile(os.path.join(ctx.root, *GUARD.split("/"))):
        guard, gwhy = constants(ctx, GUARD, ("STORE_FILES",))
        ctx.check("%s: STORE_FILES of config-guard.py equals STORE_FILES of lessons.py (the store a branch may not change is the store the brief reads)" % NAME,
                  isinstance(consts.get("STORE_FILES"), tuple) and len(consts["STORE_FILES"]) == 2 and guard.get("STORE_FILES") == consts["STORE_FILES"],
                  why or gwhy or "config-guard.py %r, lessons.py %r" % (guard.get("STORE_FILES"), consts.get("STORE_FILES")))
    if os.path.isfile(os.path.join(ctx.root, *BRIEF.split("/"))) and os.path.isfile(os.path.join(ctx.root, *LESSONS.split("/"))):
        plan, spec, why = slices(ctx.root)
        bullet = "- L-001 [weak_test] " + PROBE_TEXT
        ctx.check("%s: feature-brief.py --for plan prints a confirmed lesson of main's store and --for specify does not" % NAME,
                  plan is not None and bullet in plan and "L-001" not in spec and PROBE_TEXT not in spec,
                  why or "plan slice has the bullet: %s; specify slice names L-001: %s" % (bullet in (plan or ""), "L-001" in (spec or "")))


def _git(cwd, *args):
    env = dict(os.environ, GIT_CEILING_DIRECTORIES=os.path.dirname(cwd), SDR_TODAY="2031-02-03")
    return subprocess.run(["git", "-C", cwd, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"] + list(args),
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=60)


def _py(root, rel, *args):
    env = dict(os.environ, GIT_CEILING_DIRECTORIES=os.path.dirname(args[args.index("--root") + 1]) if "--root" in args else "", SDR_TODAY="2031-02-03",
               PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run([sys.executable, "-B", os.path.join(root, *rel.split("/"))] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=120)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def slices(root):
    """(plan stdout, specify stdout, why) of the tree's feature-brief.py on a scratch project whose main branch holds one confirmed lesson,
    written by the tree's own lessons.py."""
    tmp = tempfile.mkdtemp(prefix="lessons-ledger-")
    try:
        proj = os.path.join(tmp, "p")
        os.makedirs(os.path.join(proj, "docs"))
        with open(os.path.join(proj, "docs", "ROADMAP.md"), "w", encoding="utf-8") as fh:
            fh.write(ROADMAP)
        if _git(proj, "init", "-q", "-b", "main").returncode != 0:
            return None, None, "git init failed"
        for feature in ("one", "two"):
            rc, out, err = _py(root, LESSONS, "add", "--root", proj, "--feature", feature, "--signal", "weak_test", "--source", "docs/ROADMAP.md:1", "--text", PROBE_TEXT)
            if rc != 0:
                return None, None, "lessons.py add exit %d: %s" % (rc, (out + err).strip()[-200:])
        _git(proj, "add", "-A")
        if _git(proj, "commit", "-q", "-m", "store").returncode != 0:
            return None, None, "git commit failed"
        plan = _py(root, BRIEF, "app-one", "--root", proj, "--for", "plan")
        spec = _py(root, BRIEF, "app-one", "--root", proj, "--for", "specify")
        if plan[0] != 0 or spec[0] != 0:
            return None, None, "feature-brief.py exit %d / %d: %s" % (plan[0], spec[0], (plan[2] + spec[2]).strip()[-200:])
        return plan[1], spec[1], ""
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _sub(rel, old, new):
    def go(w):
        path = os.path.join(w, *rel.split("/"))
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        assert text.count(old) == 1, (rel, old, text.count(old))
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text.replace(old, new, 1))
    return go


def plants(ctx):
    return [
        ("a signal renamed in the reference's table only", _sub(REF, "| `gate_failure` |", "| `gate_red` |"), True, "the signals table"),
        ("a seventh signal added to SIGNALS only", _sub(LESSONS, '"contract_drift", "gate_failure")', '"contract_drift", "gate_failure", "flaky")'), True, "the signals table"),
        ("LIMIT raised in the script only", _sub(LESSONS, "LIMIT = 5 ", "LIMIT = 6 "), True, "LIMIT of lessons.py"),
        ("the limit sentence changed in the reference only", _sub(REF, "At most 5 lessons per feature", "At most 8 lessons per feature"), True, "LIMIT of lessons.py"),
        ("a word of the recorder's instruction changed in the pipeline only", _sub(PIPE, "LESSONS (the owner turned the recorder on)", "LESSONS (the recorder is on)"), True, "the recorder block"),
        ("the recorder block gone from the pipeline, the reference keeps its block", _sub(PIPE, "// recorder: begin\n", "// recorder: gone\n"), True, "the recorder block"),
        ("a second recorder block in the pipeline", _sub(PIPE, "// recorder: end\n", "// recorder: end\n// recorder: begin\nconst RECORDER2 = `x`\n// recorder: end\n"), True, "the recorder block"),
        ("a word of the recorder's instruction changed in the reference only", _sub(REF, "LESSONS (the owner turned the recorder on)", "LESSONS (the recorder is on)"), True, "the recorder block"),
        ("the two STORE_FILES differ", _sub(GUARD, 'STORE_FILES = ("docs/process/lessons.json", "docs/LESSONS.md")', 'STORE_FILES = ("docs/process/lessons.json", "docs/lessons.md")'), True, "STORE_FILES of config-guard.py"),
        ("the plan slice drops the lessons", _sub(BRIEF, "    parts += lessons_block(root, name)\n    parts += constitution_lines()\n", "    parts += constitution_lines()\n"), True, "--for plan prints"),
        ("the specify slice prints the lessons", _sub(BRIEF, '    parts += ["## Tests", "", TESTS_REQUIRED]\n', '    parts += ["## Tests", "", TESTS_REQUIRED]\n    parts += lessons_block(root, name)\n'), True, "--for plan prints"),
    ]
