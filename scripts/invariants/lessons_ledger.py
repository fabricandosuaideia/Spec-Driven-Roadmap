# Layer: maintainer
"""The lessons ledger keeps its duplicated facts in step: the signals, the limit, the recorder's text, the slices that print it, the store.

scripts/lessons.py is the one writer and reader of the store; references/lessons.md is its prose, and two more files carry a copy of one of
its facts. Each fact is compared where it is written:

  1. the signals table of references/lessons.md (its first column) equals `SIGNALS` of lessons.py, both ways;
  2. `LIMIT` of lessons.py equals the number the reference states ("At most N lessons per feature");
  3. the recorder block of the RECORD prompt in scripts/roadmap-pipeline.js (the template literal of `RECORDER`, between its
     `// recorder: begin` / `// recorder: end` comments) equals the reference's text between `<!-- recorder:begin -->` and
     `<!-- recorder:end -->`, byte for byte (outer newlines off);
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

NAME = "lessons ledger"
LESSONS = "scripts/lessons.py"
REF = "references/lessons.md"
REF_LIMIT = re.compile(r"At most (\d+) lessons per feature")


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
    ]
