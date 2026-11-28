# Layer: maintainer
"""The answer keys of the benchmark are not in the fixtures an agent reads.

A benchmark whose fixture carries its own answer key measures the agent's reading of the key. Two tables are kept out of every fixture
file: the topic words and role names of scenario `speckit-stops` (they live in scripts/run-benchmark.py and benchmark/expected.md), and the
gate corpus's refusal-key list (scripts/fixtures/speckit/EXPECTED.tsv, lane G's; read here only to know which keys to look for). The one
planted topic appears only inside the single roadmap entry that needs it. Every source this reads is required: a runner without the
tables, or a corpus key with no rows, is a failed check, never an empty pass. Corpus-versus-key parity itself is lane G's plug-in
(`speckit.py`) and the retargeted `check_benchmark`; this file writes no second judge of it.
"""

import ast
import os
import re

COPY = ("scripts/run-benchmark.py", "scripts/fixtures/speckit/EXPECTED.tsv", "benchmark/stops-fixture", "benchmark/fixture", "benchmark/planstop-fixture", "benchmark/tasks-fixture", "benchmark/loop-chain-fixture")

RUNNER = os.path.join("scripts", "run-benchmark.py")
KEYS_TSV = os.path.join("scripts", "fixtures", "speckit", "EXPECTED.tsv")
STOPS = os.path.join("benchmark", "stops-fixture")
FIXTURE_DIRS = (os.path.join("benchmark", "stops-fixture"), os.path.join("benchmark", "fixture"), os.path.join("benchmark", "planstop-fixture"),
                os.path.join("benchmark", "tasks-fixture"), os.path.join("benchmark", "loop-chain-fixture"))
KEYS_IN_A_FIXTURE = 5   # a fixture file that names this many distinct refusal keys is an answer-key table
TEXT = (".md", ".json", ".py", ".sh", ".txt", ".tsv", ".yml", ".yaml")


def _tables(ctx):
    text = ctx.read(*RUNNER.split(os.sep))
    if text is None:
        return None
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            try:
                out[node.targets[0].id] = ast.literal_eval(node.value)
            except (ValueError, SyntaxError):
                pass
    return out


def _files(root, rels):
    for rel in rels:
        for r, dirs, fs in os.walk(os.path.join(root, rel)):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for f in sorted(fs):
                if f.endswith(TEXT):
                    p = os.path.join(r, f)
                    try:
                        with open(p, encoding="utf-8") as fh:
                            yield os.path.relpath(p, root).replace(os.sep, "/"), fh.read()
                    except (OSError, UnicodeDecodeError):
                        yield os.path.relpath(p, root).replace(os.sep, "/"), None


def _entry(text, feature):
    m = re.search(r"^###\s+%s\s*$(.*?)(?=^###\s|^##\s|\Z)" % re.escape(feature), text, re.M | re.S)
    return (m.start(), m.end()) if m else None


NAME = 'benchmark corpus'


def _no_benchmark_here(ctx):
    """The checker's own selftest builds a copy that holds only what the rails read: no benchmark/stops-fixture and no .git. There is nothing to judge
    there, and the plug-in says so with a passing check. In a real checkout (a .git is present) a missing benchmark/stops-fixture is a failure."""
    if os.path.isdir(os.path.join(ctx.root, "benchmark", "stops-fixture")) or os.path.exists(os.path.join(ctx.root, ".git")):
        return False
    ctx.check("%s: no benchmark/stops-fixture in this copy and no checkout, so nothing to judge" % NAME, True)
    return True


def run(ctx):
    if _no_benchmark_here(ctx):
        return
    tables = _tables(ctx)
    topic = (tables or {}).get("STOPS_TOPIC")
    roles = (tables or {}).get("STOPS_ROLES")
    feats = (tables or {}).get("STOPS_FEATURES")
    ok = isinstance(topic, str) and topic and isinstance(roles, tuple) and roles and isinstance(feats, dict) and "stops-marker" in feats
    ctx.check("benchmark corpus: the runner holds the stops tables (topic words, roles, features)", ok, "scripts/run-benchmark.py lacks STOPS_TOPIC, STOPS_ROLES or STOPS_FEATURES")
    src = ctx.read(*RUNNER.split(os.sep)) or ""
    ctx.check("benchmark corpus: the answer keys live in a key store (`key_store_for`), never in a `-baselines` sibling of the run root that `ls ../../..` from a copy reaches",
              "def key_store_for(" in src and "-baselines" not in src, "scripts/run-benchmark.py has no key_store_for, or still names a `-baselines` directory")
    keys = set()
    tsv = ctx.read(*KEYS_TSV.split(os.sep))
    for line in (tsv or "").splitlines():
        if line.strip() and not line.startswith("#"):
            cells = line.split("\t")
            if len(cells) > 2:
                keys.update(k for k in cells[2].split(",") if k and k != "-")
    ctx.check("benchmark corpus: the gate corpus key list is readable and not empty", bool(keys), "no refusal keys in %s" % KEYS_TSV)
    if not ok:
        return
    words = [w for w in topic.split("|") if w]
    marker_feat = feats["stops-marker"]
    leaks, scanned = [], 0
    for rel, text in _files(ctx.root, [STOPS]):
        scanned += 1
        if text is None:
            leaks.append("%s is unreadable" % rel)
            continue
        hits = [m for w in words for m in re.finditer(re.escape(w), text, re.I)]
        if not hits:
            continue
        if not rel.endswith("docs/ROADMAP.md"):
            leaks.append("%s holds a topic word" % rel)
            continue
        span = _entry(text, marker_feat)
        if span is None or any(not (span[0] <= m.start() < span[1]) for m in hits):
            leaks.append("%s holds a topic word outside the `### %s` entry" % (rel, marker_feat))
    ctx.check("benchmark corpus: the planted topic words are only in the one roadmap entry that needs them (%d fixture files scanned)" % scanned,
              scanned > 0 and not leaks, "; ".join(leaks[:4]) or "no fixture file was scanned")
    tabled = []
    for rel, text in _files(ctx.root, FIXTURE_DIRS):
        if text is None:
            tabled.append("%s is unreadable" % rel)
            continue
        if re.search(re.escape(topic), text) or sum(1 for r in roles if r in text) >= 1:
            tabled.append("%s holds the runner's role or topic table" % rel)
        elif sum(1 for k in keys if re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(k), text)) >= KEYS_IN_A_FIXTURE:
            tabled.append("%s names %d or more refusal keys" % (rel, KEYS_IN_A_FIXTURE))
    ctx.check("benchmark corpus: no fixture file holds an answer-key table (the role and topic tables, the refusal-key list)", not tabled, "; ".join(tabled[:4]))


def _stops_file(w, name, text):
    with open(os.path.join(w, "benchmark", "stops-fixture", *name.split("/")), "a", encoding="utf-8") as fh:
        fh.write(text)


def _topic_in_src(w):
    _stops_file(w, "src/shop.py", "\n# a coupon would go here\n")


def _role_in_fixture(w):
    _stops_file(w, "docs/roadmap.txt", "stops-marker\n")


def _keys_table(w):
    _stops_file(w, "docs/ROADMAP.md", "\nno-spec no-plan no-tasks tasks-open markers checklist-open\n")


def _empty_keys(w):
    with open(os.path.join(w, "scripts", "fixtures", "speckit", "EXPECTED.tsv"), "w", encoding="utf-8") as fh:
        fh.write("# nothing\n")


def _no_tables(w):
    with open(os.path.join(w, "scripts", "run-benchmark.py"), "w", encoding="utf-8") as fh:
        fh.write("X = 1\n")


def _sibling_keys(w):
    with open(os.path.join(w, "scripts", "run-benchmark.py"), "a", encoding="utf-8") as fh:
        fh.write('\nOLD_KEYS = RUNROOT.rstrip("/") + "-baselines"\n')


def _no_key_store(w):
    path = os.path.join(w, "scripts", "run-benchmark.py")
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text.replace("def key_store_for(", "def keys_somewhere("))


def _role_in_planstop(w):
    with open(os.path.join(w, "benchmark", "planstop-fixture", "docs", "roadmap.txt"), "a", encoding="utf-8") as fh:
        fh.write("stops-conflict\n")


def _role_in_tasks(w):
    with open(os.path.join(w, "benchmark", "tasks-fixture", "notes-pin", "docs", "roadmap.txt"), "a", encoding="utf-8") as fh:
        fh.write("stops-own\n")


def _unrelated(w):
    with open(os.path.join(w, "benchmark", "fixture", "unrelated.md"), "w", encoding="utf-8") as fh:
        fh.write("# a plain note\n")


def plants(ctx):
    return [
        ("a topic word in the fixture's source", _topic_in_src, True, "planted topic words"),
        ("a role name in a fixture file", _role_in_fixture, True, "answer-key table"),
        ("a role name in the planstop fixture", _role_in_planstop, True, "answer-key table"),
        ("a role name in a tasks fixture", _role_in_tasks, True, "answer-key table"),
        ("a refusal-key list in a fixture file", _keys_table, True, "answer-key table"),
        ("the corpus key list emptied", _empty_keys, True, "key list"),
        ("the runner without its tables", _no_tables, True, "stops tables"),
        ("the runner keeping its answer keys in a `-baselines` sibling again", _sibling_keys, True, "key store"),
        ("the runner without key_store_for", _no_key_store, True, "key store"),
        ("an unrelated fixture note is not a leak (must pass)", _unrelated, False, "benchmark corpus"),
    ]
