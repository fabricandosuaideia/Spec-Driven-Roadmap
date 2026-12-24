# Layer: maintainer
"""The Spec Kit adapter's own invariants: the report corpus, and (in later steps) the documents the gate's grammar is written in.

Corpus group: `scripts/fixtures/speckit/` is run by the gate's own `run_corpus` (loaded from the tree under check, so a plant
that edits the gate or a fixture is judged), every row of `EXPECTED.tsv` has a case directory and the other way round, every
refusal key that needs no git has a case that names it, and no fixture file name or content carries the removed vocabulary
(the helper list of the local list of retired names, through the checker's `ctx.vocab`: without it these checks are NOT RUN; a scan of zero
files fails: an empty scope is not a pass).

What the command check CANNOT see, said once: a command whose flags and arguments are all ones the parser accepts, in the right number, but whose MEANING is wrong
(the right script and flags for the wrong step, a value that parses and does the wrong thing) passes. It reads each command through the script's own `--help`: the script
exists, the subcommand exists, every flag exists, a flag with fixed choices has one of them, a flag that takes a value has one, the required positionals and flags are there.
Anything beyond that is a reader's job (the executions of lesson 1), never this check's.
"""

import ast
import hashlib
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile

COPY = ("scripts/speckit-gate.py", "scripts/sdrlib.py", "scripts/fixtures/speckit", "scripts/invariants/_vocab.py", "references/verifier.md", "references/speckit-cycle.md", "references/constitution-principles.md", "scripts/feature-brief.py", "scripts/speckit-seed.py", "scripts/check-roadmap.py", "scripts/gate-run.py", "scripts/test-edit-guard.py", "scripts/plan-pipeline.py", "scripts/roadmap-pipeline.js",
        "references/loop.md")

FIXTURES = "scripts/fixtures/speckit"
_LOADED = []


def load_module(root, rel, label):
    """(module, why) for scripts/... of `root`, imported by path under a private name (no bytecode is written)."""
    path = os.path.join(root, *rel.split("/"))
    if not os.path.isfile(path):
        return None, "%s does not exist" % rel
    _LOADED.append(label)
    try:
        spec = importlib.util.spec_from_file_location("%s_%d" % (label, len(_LOADED)), path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod, ""
    except (Exception, SystemExit) as exc:  # a module that cannot be imported is a failure, not a skip
        return None, "%s cannot be imported: %s" % (rel, exc)


def corpus_state(ctx):
    """(gate module or None, why, rows {id: row}, results [(id, ok, detail)], case directories)."""
    gate, why = load_module(ctx.root, "scripts/speckit-gate.py", "speckit_gate_under_check")
    if gate is None:
        return None, why, {}, [], []
    fixtures = os.path.join(ctx.root, *FIXTURES.split("/"))
    try:
        rows = gate.expected_rows(fixtures)
        results = gate.run_corpus(fixtures)
    except BaseException as exc:  # the gate ends the process with SdrExit: that is a failure of this check
        return gate, "the corpus could not be run: %s" % getattr(exc, "message", exc), {}, [], []
    cdir = os.path.join(fixtures, "cases")
    return gate, "", rows, results, sorted(os.listdir(cdir)) if os.path.isdir(cdir) else []


def matrix_text(ctx):
    """The text of the gate's self-test (everything below its marker line), or ''."""
    text = ctx.read("scripts", "speckit-gate.py") or ""
    return text.partition("\n" + "#@@" + "SELFTEST" + "@@" + "\n")[2]


def run(ctx):
    gate, why, rows, results, on_disk = corpus_state(ctx)
    if gate is None or why:
        for name in ("the corpus gives the exit code and keys of every row", "every refusal key has a case", "no row without a case and no case without a row"):
            ctx.check("speckit: " + name, False, why)
    else:
        bad = ["%s: %s" % (c, d) for c, ok, d in results if not ok and c in rows]
        ctx.check("speckit: the corpus gives the exit code and keys of every row", bool(rows) and len(results) >= len(rows) and not bad,
                  "\n".join(bad) or "EXPECTED.tsv has no row: an empty corpus is not a pass")
        named = set(k for r in rows.values() for k in r["keys"])
        # the keys that need git are judged by the gate's real-git matrix: a case of its self-test (the text below the marker) names them
        selftest = matrix_text(ctx)
        missing = [k for k, (mode, _m) in gate.REFUSALS.items() if k not in named and (mode == "always" or '"%s"' % k not in selftest)]
        ctx.check("speckit: every refusal key has a case", bool(rows) and bool(selftest) and not missing,
                  "no corpus case or matrix case names: " + ", ".join(missing) if missing else "the gate has no self-test text below its marker")
        gaps = ["a case directory with no row: " + c for c in on_disk if c not in rows] + ["a row with no case directory: " + c for c in sorted(rows) if c not in on_disk]
        ctx.check("speckit: no row without a case and no case without a row", bool(rows) and not gaps, "\n".join(gaps) or "EXPECTED.tsv has no row")
    vocab = ctx.vocab("speckit: no fixture file name or content carries the removed vocabulary")
    if vocab is not None:
        n, hits = vocab.helper.scan_files(ctx.root, (FIXTURES + "/**",))
        ctx.check("speckit: no fixture file name or content carries the removed vocabulary", n > 0 and not hits,
                  "\n".join("%s:%d: %s" % h for h in hits[:20]) or "the scan matched no fixture file: an empty scan is not a pass")
    verifier_group(ctx)
    cycle_group(ctx)
    completion_group(ctx)
    brief_group(ctx)
    text_group(ctx)


VERIFIER = "references/verifier.md"


def tagged_blocks(gate, text, tag):
    """The bodies of the fenced blocks whose info string starts with `tag`."""
    return [body for info, body in gate.sdrlib.fence_blocks(text) if info.strip().split()[:1] == [tag]]


def outside_fences(gate, text):
    return "\n".join(gate.sdrlib.strip_fences(text))


def judge(ctx, gate, report):
    """(exit, keys, warning words) of the corpus's good feature with `report` as its verification.md, in parse-only mode."""
    tmp = tempfile.mkdtemp(prefix="speckit-plugin-")
    try:
        dest = os.path.join(tmp, "proj")
        gate.build_case(os.path.join(ctx.root, *FIXTURES.split("/")), "pass-full", dest)
        with open(os.path.join(dest, "specs", gate.CORPUS_FEATURE, "verification.md"), "w", encoding="utf-8", newline="") as fh:
            fh.write(report)
        res = gate.check_feature(dest, gate.CORPUS_FEATURE, gate.corpus_opts("-"))
        return res.exit, list(res.keys), list(res.warning_words)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def verifier_group(ctx):
    gate, why = load_module(ctx.root, "scripts/speckit-gate.py", "speckit_gate_for_verifier")
    text = ctx.read(*VERIFIER.split("/")) or ""
    names = ("the gate's refusal keys and verifier.md's refusal-keys block are the same set",
             "every warning word of the gate is in verifier.md's warning-words block, and the other way round",
             "verifier.md documents every refusal key and every warning word in its tables",
             "the report template is refused with verdict-unfilled",
             "the worked example passes")
    if gate is None or not text.strip():
        for n in names:
            ctx.check("speckit: " + n, False, why or "%s is missing or empty" % VERIFIER)
    else:
        keys = [k.strip() for b in tagged_blocks(gate, text, "refusal-keys") for k in b.splitlines() if k.strip()]
        table = set(gate.REFUSALS)
        ctx.check("speckit: " + names[0], len(tagged_blocks(gate, text, "refusal-keys")) == 1 and set(keys) == table and len(keys) == len(set(keys)),
                  "in the gate only: %s; in verifier.md only: %s; blocks: %d" % (sorted(table - set(keys)), sorted(set(keys) - table), len(tagged_blocks(gate, text, "refusal-keys"))))
        words = [k.strip() for b in tagged_blocks(gate, text, "warning-words") for k in b.splitlines() if k.strip()]
        wtable = set(gate.WARNING_WORDS)
        ctx.check("speckit: " + names[1], len(tagged_blocks(gate, text, "warning-words")) == 1 and set(words) == wtable and len(words) == len(set(words)),
                  "in the gate only: %s; in verifier.md only: %s" % (sorted(wtable - set(words)), sorted(set(words) - wtable)))
        prose = outside_fences(gate, text)
        first_cells = set(k for header, rows in gate.sdrlib.find_tables(gate.sdrlib.strip_fences(text)) for r in rows if r for k in re.findall(r"`([^`]+)`", r[0]))
        undocumented = [k for k in sorted(table) if k not in first_cells] + [k for k in sorted(wtable) if "`%s`" % k not in prose]
        ctx.check("speckit: " + names[2], not undocumented, "no `key` in the prose of verifier.md for: " + ", ".join(undocumented))
        templates, examples = tagged_blocks(gate, text, "verification-template"), tagged_blocks(gate, text, "verification-example")
        try:
            t_exit, t_keys, _w = judge(ctx, gate, templates[0]) if len(templates) == 1 else (None, [], [])
            e_exit, e_keys, _w2 = judge(ctx, gate, examples[0]) if len(examples) == 1 else (None, [], [])
            judged = ""
        except BaseException as exc:  # a gate that ends in SdrExit is a failure of this check, never a skip
            t_exit = e_exit = None
            t_keys = e_keys = []
            judged = "the gate could not judge it: %s" % getattr(exc, "message", exc)
        ctx.check("speckit: " + names[3], len(templates) == 1 and t_exit == 1 and "verdict-unfilled" in t_keys,
                  judged or "%d template block(s); exit %s keys %s" % (len(templates), t_exit, t_keys))
        ctx.check("speckit: " + names[4], len(examples) == 1 and e_exit == 0 and not e_keys,
                  judged or "%d example block(s); exit %s keys %s" % (len(examples), e_exit, e_keys))
    vocab = ctx.vocab("speckit: verifier.md names no removed downstream")
    if vocab is not None:
        n, hits = vocab.helper.scan_files(ctx.root, (VERIFIER,))
        ctx.check("speckit: verifier.md names no removed downstream", n == 1 and not hits,
                  "\n".join("%s:%d: %s" % h for h in hits[:20]) or "the scan matched no file: an empty scan is not a pass")


CYCLE = "references/speckit-cycle.md"
BRIEF = "scripts/feature-brief.py"
PACK = "references/constitution-principles.md"
PIPELINE = "scripts/roadmap-pipeline.js"
LOOP = "references/loop.md"
# the pipeline's own copy of the tests-required sentence: exactly one such line (none, or two or more, is a failure, never a skip)
PIPELINE_TESTS_RE = r"^const TESTS_REQUIRED = '([^'\n]*)'$"
# INTERFACES 9.10: the eight stop keys, in this order (the one list; lane P's builder prompt names each).
STOP_KEYS = ("specify-markers", "specify-checklist", "clarify", "plan-constitution", "implement-checklist", "analyze-remediation", "hooks", "constitution-command")
STOPS_RE = re.compile(r"(?m)^<!-- stops: ([^>]*?) -->[ \t]*$")
DECISION_RE = re.compile(r"<!-- decision: ([A-Za-z-]*) -->")


def brief_constants(ctx):
    """({name: value} of TIER_MEANING and TESTS_REQUIRED read from the source of feature-brief.py by its syntax tree, why)."""
    text = ctx.read(*BRIEF.split("/")) or ""
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return {}, "%s does not parse: %s" % (BRIEF, exc)
    found = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and node.targets[0].id in ("TIER_MEANING", "TESTS_REQUIRED"):
            try:
                found[node.targets[0].id] = ast.literal_eval(node.value)
            except ValueError:
                return {}, "%s of %s is not a literal" % (node.targets[0].id, BRIEF)
    missing = [n for n in ("TIER_MEANING", "TESTS_REQUIRED") if n not in found]
    return found, ("%s has no %s" % (BRIEF, " or ".join(missing))) if missing else ""


def table_of(gate, text, first_header):
    """{first cell with backticks off: [the other cells]} of the first table outside fences whose first header cell is `first_header`."""
    for header, rows in gate.sdrlib.find_tables(gate.sdrlib.strip_fences(text)):
        if header and header[0] == first_header:
            return {r[0].strip().strip("`"): r[1:] for r in rows if r}
    return None


def pack_tests_sentence(text):
    """The first sentence under the pack's fifth `### ` heading, or None."""
    heads = [m for m in re.finditer(r"(?m)^### .*$", text)]
    if len(heads) < 5:
        return None
    body = text[heads[4].end():].lstrip("\n")
    return body.split("\n", 1)[0].strip()


def cycle_group(ctx):
    gate, why = load_module(ctx.root, "scripts/speckit-gate.py", "speckit_gate_for_cycle")
    text = ctx.read(*CYCLE.split("/")) or ""
    consts, cwhy = brief_constants(ctx)
    names = ("speckit-cycle.md has a stops line and every key is in its stop table",
             "the stops line is the eight keys of INTERFACES 9.10 in order",
             "the tier depth sentences are identical in feature-brief.py and the cycle table",
             "the tests-required sentence is identical in the pack, feature-brief.py, the cycle and the pipeline",
             "the cycle names the receipt call",
             "exactly one decision line")
    if gate is None or not text.strip():
        for n in names:
            ctx.check("speckit: " + n, False, why or "%s is missing or empty" % CYCLE)
    else:
        found = STOPS_RE.findall(text)
        keys = [k.strip() for k in found[0].split(",")] if len(found) == 1 else []
        stops = table_of(gate, text, "stop")
        missing = [k for k in keys if stops is None or k not in stops]
        ctx.check("speckit: " + names[0], len(found) == 1 and bool(keys) and stops is not None and not missing,
                  "stops lines: %d; keys with no row in the stop table: %s" % (len(found), ", ".join(missing) or ("no stop table" if stops is None else "-")))
        ctx.check("speckit: " + names[1], tuple(keys) == STOP_KEYS, "the line says %s" % keys)
        tiers = table_of(gate, text, "tier")
        want = consts.get("TIER_MEANING")
        bad = []
        if not isinstance(want, dict) or tiers is None:
            bad.append(cwhy or "no tier table in the cycle")
        else:
            for tier in ("A", "B", "C"):
                cell = (tiers.get(tier) or [None])[0]
                sentence = want.get(tier, [None])[0] if isinstance(want.get(tier), (list, tuple)) and want.get(tier) else None
                if cell is None or sentence is None or cell != sentence:
                    bad.append("tier %s: cycle %r, feature-brief.py %r" % (tier, cell, sentence))
        ctx.check("speckit: " + names[2], not bad, "\n".join(bad))
        blocks = tagged_blocks(gate, text, "tests-required")
        cyc = blocks[0].strip("\n") if len(blocks) == 1 else None
        pack = pack_tests_sentence(ctx.read(*PACK.split("/")) or "")
        brief_s = consts.get("TESTS_REQUIRED")
        js_found = re.findall(PIPELINE_TESTS_RE, ctx.read(*PIPELINE.split("/")) or "", re.M)
        js = js_found[0] if len(js_found) == 1 else None
        ctx.check("speckit: " + names[3], cyc is not None and cyc == pack == brief_s == js and bool(cyc),
                  "cycle %r, pack %r, feature-brief.py %r, pipeline %r (%s; %s: %d `const TESTS_REQUIRED` line(s), exactly one is needed)"
                  % (cyc, pack, brief_s, js, cwhy or "cycle blocks: %d" % len(blocks), PIPELINE, len(js_found)))
        ctx.check("speckit: " + names[4], re.search(r"gate-run\.py[^\n`]*--receipt", text) is not None,
                  "the cycle never names `gate-run.py ... --receipt`: the receipt writer would have no caller")
        found_dec = DECISION_RE.findall(text)
        ctx.check("speckit: " + names[5], len(found_dec) == 1 and found_dec[0] in ("go", "plan-b"), "decision lines: %s" % found_dec)
    vocab = ctx.vocab("speckit: speckit-cycle.md names no removed downstream")
    if vocab is not None:
        n, hits = vocab.helper.scan_files(ctx.root, (CYCLE,))
        ctx.check("speckit: speckit-cycle.md names no removed downstream", n == 1 and not hits,
                  "\n".join("%s:%d: %s" % h for h in hits[:20]) or "the scan matched no file: an empty scan is not a pass")


SEED = "scripts/speckit-seed.py"
PACK_NAMES = ("Surgical changes and nothing unrequested", "Local authority only", "Never invent an API", "Rules live where tests reach", "Tests are required tasks")
KNOWN_FALLBACKS = ("a-text", "b-numbered", "c-preanswer", "d-sync", "f-extra-step")
FALLBACKS_RE = re.compile(r"(?m)^<!-- fallbacks: ([^>]*?) -->[ \t]*$")
EXTRA_STEP_MARK = "<!-- f-extra-step -->"
STOP_PARAGRAPH_RE = re.compile(r"(?m)^\[stop:([a-z-]+)\]")


def pack_problems(text):
    """[what is wrong] with the principles pack: one begin/end pair, the five names in order, a Gate line under each, no bracketed token."""
    bad = []
    if text.count("<!-- principles:begin -->") != 1 or text.count("<!-- principles:end -->") != 1:
        return ["the pack needs exactly one begin and one end marker"]
    block = text.split("<!-- principles:begin -->", 1)[1].split("<!-- principles:end -->", 1)[0]
    parts = re.split(r"(?m)^### ", block)[1:]
    names = [p.split("\n", 1)[0].strip() for p in parts]
    if tuple(names) != PACK_NAMES:
        bad.append("the principles are %s, expected %s in this order" % (names, list(PACK_NAMES)))
    for name, body in zip(names, parts):
        if not re.search(r"(?m)^\*\*Gate\*\*:[ \t]*\S", body):
            bad.append("the principle %r has no Gate line" % name)
    tokens = re.findall(r"\[[A-Z_]{3,}\]", block)
    if tokens:
        bad.append("bracketed placeholder token(s): %s" % ", ".join(tokens))
    return bad


def seed_subcommands(ctx):
    """(the set of strings given to add_parser in speckit-seed.py, why): read from its syntax tree, never by a keyword search."""
    text = ctx.read(*SEED.split("/")) or ""
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return None, "%s does not parse: %s" % (SEED, exc)
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add_parser" and node.args and isinstance(node.args[0], ast.Constant):
            names.add(node.args[0].value)
    return names, "" if names else "%s registers no subcommand" % SEED


def gate_numbered_dirs(ctx):
    """The literal assigned to NUMBERED_DIRS in speckit-gate.py (row b), or None."""
    try:
        tree = ast.parse(ctx.read("scripts", "speckit-gate.py") or "")
    except SyntaxError:
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and node.targets[0].id == "NUMBERED_DIRS" and isinstance(node.value, ast.Constant):
            return node.value.value
    return None


def decision_problems(ctx, text, gate):
    """[what is wrong] with the decision line and the pieces it names. Under `go` NO fallback piece may exist (no dead code ships). Under
    `plan-b` a `fallbacks` line names the ids of the fallbacks taken, and each id's piece must exist and no other: `a-text` and `c-preanswer`
    need `carry` and the `## Plan B` preamble with a paragraph per stop; `f-extra-step` the marked step; `d-sync` the `worktree-sync`
    subcommand; `b-numbered` the gate's NUMBERED_DIRS = True."""
    bad = []
    decisions = DECISION_RE.findall(text)
    if len(decisions) != 1 or decisions[0] not in ("go", "plan-b"):
        return ["decision lines: %s (exactly one of go, plan-b)" % decisions]
    lines = FALLBACKS_RE.findall(text)
    if len(lines) > 1:
        return ["%d fallbacks lines" % len(lines)]
    ids = [i.strip() for i in lines[0].split(",")] if lines else []
    if decisions[0] == "go" and ids:
        bad.append("the decision is go but a fallbacks line names %s" % ids)
    if decisions[0] == "plan-b" and (not ids or ids == ["-"]):
        bad.append("the decision is plan-b but no fallbacks line names a fallback")
    unknown = [i for i in ids if i not in KNOWN_FALLBACKS]
    if unknown:
        bad.append("unknown fallback id(s): %s" % unknown)
    subs, why = seed_subcommands(ctx)
    if subs is None:
        return bad + [why]
    prose_has_plan_b = re.search(r"(?m)^## Plan B\s*$", text) is not None
    blocks = tagged_blocks(gate, text, "plan-b-preamble")
    paragraphs = set(STOP_PARAGRAPH_RE.findall(blocks[0])) if len(blocks) == 1 else set()
    want_carry = "a-text" in ids or "c-preanswer" in ids
    if want_carry != ("carry" in subs):
        bad.append("`carry` is %s in %s but the fallbacks %s need it" % ("present" if "carry" in subs else "absent", SEED, "do" if want_carry else "do not"))
    if want_carry != prose_has_plan_b:
        bad.append("the `## Plan B` section is %s but the fallbacks %s need it" % ("present" if prose_has_plan_b else "absent", "do" if want_carry else "do not"))
    if want_carry and (len(blocks) != 1 or len(paragraphs) != len(STOP_KEYS)):
        bad.append("the plan-b-preamble block must be one block with a [stop:<key>] paragraph for each of the %d stops (found %d block(s), %d paragraph(s))" % (len(STOP_KEYS), len(blocks), len(paragraphs)))
    if ("f-extra-step" in ids) != (EXTRA_STEP_MARK in text):
        bad.append("the f-extra-step marker is %s but the fallbacks %s name it" % ("present" if EXTRA_STEP_MARK in text else "absent", "do" if "f-extra-step" in ids else "do not"))
    if ("d-sync" in ids) != ("worktree-sync" in subs):
        bad.append("`worktree-sync` is %s but the fallbacks %s name d-sync" % ("present" if "worktree-sync" in subs else "absent", "do" if "d-sync" in ids else "do not"))
    if ("b-numbered" in ids) != (gate_numbered_dirs(ctx) is True):
        bad.append("NUMBERED_DIRS is %r in the gate but the fallbacks %s name b-numbered" % (gate_numbered_dirs(ctx), "do" if "b-numbered" in ids else "do not"))
    return bad


def completion_group(ctx):
    gate, why = load_module(ctx.root, "scripts/speckit-gate.py", "speckit_gate_for_completion")
    pack = ctx.read(*PACK.split("/")) or ""
    ctx.check("speckit: the principles pack has five principles in order, each with a Gate line", bool(pack.strip()) and not pack_problems(pack),
              "; ".join(pack_problems(pack)) or "%s is missing or empty" % PACK)
    text = ctx.read(*CYCLE.split("/")) or ""
    if gate is None or not text.strip():
        for n in ("every stop has a disposition", "the decision line is exactly one and the fallback pieces exist iff the decision and the fallbacks line name them"):
            ctx.check("speckit: " + n, False, why or "%s is missing or empty" % CYCLE)
    else:
        stops = table_of(gate, text, "stop") or {}
        keys = [k.strip() for k in (STOPS_RE.findall(text) or [""])[0].split(",") if k.strip()]
        empty = [k for k in keys if k not in stops or len(stops[k]) < 2 or not stops[k][0].strip() or not stops[k][1].strip()]
        ctx.check("speckit: every stop has a disposition", bool(keys) and not empty, "no option-A or loop/pipeline cell for: %s" % ", ".join(empty or ["(no stops line)"]))
        problems = decision_problems(ctx, text, gate)
        ctx.check("speckit: the decision line is exactly one and the fallback pieces exist iff the decision and the fallbacks line name them", not problems, "; ".join(problems))
    vocab = ctx.vocab("speckit: the pack, the references and the fixtures name no removed downstream")
    if vocab is not None:
        n, hits = vocab.helper.scan_files(ctx.root, (PACK, CYCLE, VERIFIER, FIXTURES + "/**"))
        ctx.check("speckit: the pack, the references and the fixtures name no removed downstream", n >= 4 and not hits,
                  "\n".join("%s:%d: %s" % h for h in hits[:20]) or "the scan matched %d file(s): fewer than the four it needs" % n)


def brief_group(ctx):
    """What the self-test of scripts/feature-brief.py asserted while a helper sat beside it (a shipped script loads no list): its tier lines, its
    tests-required sentence and the brief it prints by default for the cycle's own roadmap entry name no removed downstream. NOT RUN without the list."""
    name = "speckit: feature-brief.py's tier lines, its tests-required sentence and its default brief name no removed downstream"
    vocab = ctx.vocab(name)
    if vocab is None:
        return
    consts, cwhy = brief_constants(ctx)
    tiers, sentence = consts.get("TIER_MEANING"), consts.get("TESTS_REQUIRED")
    gate, gwhy = load_module(ctx.root, "scripts/speckit-gate.py", "speckit_gate_for_brief")
    brief, bwhy = load_module(ctx.root, BRIEF, "feature_brief_for_names")
    blocks = tagged_blocks(gate, ctx.read(*CYCLE.split("/")) or "", "roadmap-entry") if gate is not None else []
    if not isinstance(tiers, dict) or not isinstance(sentence, str) or brief is None or len(blocks) != 1:
        ctx.check(name, False, cwhy or gwhy or bwhy or "the cycle has no single `roadmap-entry` block to print a brief for")
        return
    tmp = tempfile.mkdtemp(prefix="speckit-brief-")
    try:
        os.makedirs(os.path.join(tmp, "docs"))
        with open(os.path.join(tmp, "docs", "ROADMAP.md"), "w", encoding="utf-8") as fh:
            fh.write(blocks[0])
        try:
            printed = brief.brief(tmp, "notes-tag")[0] or ""
        except BaseException as exc:  # a brief that refuses the cycle's own example is a failure of this check
            ctx.check(name, False, "feature-brief.py refuses the entry the cycle shows: %s" % getattr(exc, "message", exc))
            return
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    texts = (("the tier lines", "\n".join(str(line) for pair in tiers.values() for line in pair)), ("the tests-required sentence", sentence), ("the default brief", printed))
    old_file = vocab.components["k14"] + ".md"
    bad = ["%s: %d word(s) of the helper list" % (what, len(vocab.helper.scan(text))) for what, text in texts if vocab.helper.scan(text)]
    bad += ["the default brief names a profile or the old design file"] if "Profile" in printed or old_file in printed else []
    ctx.check(name, bool(printed) and not bad, "; ".join(bad) or "the default brief is empty")


# ---------------------------------------------------------------------------------------------------------------------------------
# The text group (G-F6): the words of the three texts that an agent obeys, pinned or executed. A refuter changed one word at a time in
# the cycle and the verifier and 43 of 52 survived a check that compared only tables, so what a text SAYS is checked here: the five
# wordings by hash, every command by the parser that will receive it, the directory line in every Skill call, the roadmap entry by the
# brief that reads it, the setup stops against the seeder's own keys, and the sentences that carry a rule.
# ---------------------------------------------------------------------------------------------------------------------------------

# sha256 of the body of each wording block (the text between its fences, outer newlines off). The five wordings are verbatim from the
# spike, which ran each twice; a deliberate change is a one-line edit of the matching pin below, made in the same commit as the change
# and after the wording has been run again (a reworded stop is a stop nobody has measured).
WORDING_PINS = (
    ("W1", "6b0971ebbe6eebe425f29dd2ce7651e25c4ccaba9d91dcd7982273a4fd14f1bc"),
    ("W2", "874595029ea02daadf4834a32e226515ff33aaad68f006787e3e5b39f0d91637"),
    ("W3", "f95e6a82c8b27b5e2970df009fdc90bce6b22fd0caacc26b70008da53cb2138a"),
    ("W4", "8c0487f4484a42157e7c39d6ff02bda00e887e31eb2a295539184e46624c3064"),
    ("W5", "8350179c4fc7246dff494865ccae5c2e062d86fafcf282643717bbfb50068e57"),
)
SKILL_COMMANDS = ("specify", "clarify", "plan", "checklist", "tasks", "analyze", "implement")
DIR_LINE = "SPECIFY_FEATURE_DIRECTORY=specs/<F>"
# the wording each numbered Skill call carries ("" = none)
CALL_WORDING = {1: "<W1>", 2: "<W2", 3: "<W3>", 6: "<W5>", 7: "<W4>"}
STEP_TITLES = ("Pointer.", "Specify.", "Clarifications.", "Clarify", "Plan.", "Tasks.", "Implement.", "PROVE.", "Verify and decide.")
COMMAND_RE = re.compile(r"python3 (?:-I )?<skill>/scripts/([A-Za-z0-9_.-]+\.py)([^`\n#;&|]*)")
SCRIPT_NAME_RE = re.compile(r"(?<![\w/.-])([a-z][a-z0-9]*(?:-[a-z0-9]+)+\.py)\b|scripts/([A-Za-z0-9_-]+\.py)\b")
SETUP_TABLE = "setup stop"
# a sentence a rule rests on, per text: a changed word fails the check, and so does a removed sentence. Whitespace is normalised.
RULE_SENTENCES = {
    CYCLE: (
        "A pointer that is already COMMITTED stays tracked after that: the person also runs `git rm --cached .specify/feature.json` and commits; the skill never runs it.",
        "A feature is **done** when `python3 <skill>/scripts/speckit-gate.py check <F> --root <R>` exits 0 (the gate's PASS, see `references/verifier.md`), never because a model says so.",
        "Nobody may answer a question in an unattended run",
        "Stop here: you do not write `verification.md`.",
        "exit 2 is a problem of the setup (never read as done)",
        "**The user alone sets `confirmed`; an agent never writes it**",
        "Agents NEVER write `confirmed`, and never edit `gate` to a lighter command",
        "Any refusal (exit 1) of `speckit-seed.py` is a **blocker: stop and report**",
        "never edit the roadmap to get past it",
        "Never in a loop, a pipeline or manager mode.",
        "a blocker: report it, never override it",
        "a red is final: fix the code, the new tree is a new gate",
        "never the receipt commit of (d): the gate refuses that as `receipt-disagrees`",
        "**at most as many times as the tier's attempts**",
        "a squash or a rebase-merge reads as not done, on purpose",
        "The benchmark scenario `speckit-args` then ran every Skill call of section 2b with its argument as this text forms it, in one real session",
        "`speckit-args` then ran the other six commands with it as their argument's last line, and no other feature directory was created (5.0.0 pre-release, one fixture).",
        "so a self-ticked checklist is accepted by the gate, which cannot tell a ticked box from a true one",
        "The code hash ignores artifacts only",
        "a Spec Kit install or upgrade after the verification makes every verified feature `stale` on purpose",
        "What is outside the hash is text an agent reads and obeys",
        "the heading is exactly `## Open Questions`",
        "an answered item carries its answer in its own text",
        "`status: open-ended` is no status",
        "On exit 2 the reason and the format go to stderr and stdout stays empty.",
        "Install check.",
        "the gate still refuses an open `checklists/requirements.md`",
        "the gate refuses a leftover marker",
        "the person runs the install command that `preflight` prints; an agent never runs it",
        "never use `/speckit-constitution`",
        "Begin every shell call with `cd <R> &&`.",
        "An environment variable alone did not reach the skill",
        "git -C <P> worktree add -b feat/<F> <P>.lanes/<F> main",
        "printf '\\n__pycache__/\\n' >> .gitignore",
        "python3 <skill>/scripts/speckit-seed.py preflight --root <P> --fix-gitignore",
        "A `done` on main (frozen mode) certifies the RECORDED RANGE `Base..Head`, not main's current code: a later breaking commit on main still passes.",
        "a report written by hand with a correct code hash passes as well",
        "and just before it `check` runs once more in `<R>` on the exact tip that is about to be merged",
        "on the exact tip that will be merged (branch mode, where code committed after `Head` is `stale`)",
        "`python3 <skill>/scripts/speckit-seed.py owed --root <P>`",
        "`git add <the owed paths> && git commit -m \"Spec Kit install and constitution\"`",
        "the completion gate requires a `## Faults` table at tier A and B",
        "warned by the gate at tier B and C and refused at tier A",
    ),
    VERIFIER: (
        "a branch can raise its tier, never lower it",
        "At tier A and B an absent or empty Faults table is `faults-missing`.",
        "a missing Faults table does not block, and the sensor's survivors still block (`fault-survived`) whenever a table exists",
        "Frozen mode reads no tier",
        "row beside any other row is a survivor (`fault-survived`)",
        "which you answer by running V5 now and writing the rows it gave",
        "there is nothing to carry forward, so this round runs V5 in full",
        "the gate says so with `WARNING tier-unknown`",
        "removes the `waived` row in the same rewrite",
        "At tier A it refuses it",
        "`verifier-not-independent` is neither yours to correct nor the builder's: stop and report it, and never change the Verifier word to get past it.",
        "and at risk tier A it is refused.",
        "The code hash ignores ARTIFACTS only",
        "Everything else is code and is in the hash",
        "a Spec Kit install or upgrade after the verification makes every verified feature `stale` on purpose",
        "the gate's verdict is the definition of done, never your opinion and never the builder's",
        "Never write `independent` when it is not true.",
        "You write `verification.md` and nothing else that is tracked.",
        "a red is final: never re-run it to green",
        "A **kill** is a test that fails by an ASSERTION",
        "An import error, a syntax error or a collection error is no kill",
        "**never edit the report to satisfy the gate**",
        "Report its exit code as returned, never through a pipe",
        "set `**Verdict**: FAIL` and return it",
        "At most as many rounds as the tier's attempts",
        "A receipt can never make a report pass (it is forgeable from public data).",
        "Scope limits what you re-run, never what you may refuse.",
        "At the end the real tree is untouched: `git status --porcelain` prints nothing.",
        "Any change to an existing test that makes it pass is a finding of severity `blocker`, whoever argues for it.",
        "(the first line is the Code hash)",
        "**Head** is the last commit that changes the code",
        "never the receipt commit and never your own",
        "a statement without a command is not evidence",
        "the default refuses any survivor",
        "(a pipe replaces it with the last command's)",
        "A defect you find is a finding in the report, not a fix.",
        "Never in the real tree, never `git stash`.",
        "You do not edit code, tests, `spec.md`, `plan.md` or `tasks.md`.",
        "accepts it, prints `WARNING self-verified`, and the owner reads that warning",
        "`codeHash` must equal the Code hash line",
        "`gate` must be `\"pass\"`",
        "`command` must be the gate command of `docs/process/pipeline.json` on main",
        "Exit 0 prints that no existing test changed beyond additions",
        "A squash or a rebase-merge reads as not done, on purpose",
        "Run `check` on main after a merge; this exit is not a failure of the feature",
        "A line that only mentions an id in prose (`- depends on T004`, a paragraph) is not a task line",
        "and so is a list item or row that BEGINS with a task id and has no box at its head (`- T004 pending`)",
        "`- T004 pending` with no done line for T004 stays open",
        "A lone carriage return is a line break.",
        "It is done only when its box is exactly `[x]` or `[X]` at the head of the item",
        "`--main` named anything but the project's configured main branch",
        "The gate judges against the configured main and refuses.",
        "the report's Head is not a commit of the branch's own range",
        "A commit after Head that touches only artifacts (the report, the receipt, a feature's markdown, the constitution) is free",
        "nothing is read through it",
        "A frozen `done` certifies the RECORDED RANGE `Base..Head`, not main's current code: a later breaking commit on main still passes",
        "A hand-rewritten report with a correct Code hash passes too",
        "Run `check` in branch mode on the exact tip that will be merged, before the merge.",
        # G-F11: the committed state, the new refusal keys and the grammar of the lines the gate reads
        "In BOTH modes the gate judges what a merge would bring, which is the COMMITTED state",
        "is `artifact-uncommitted`, exit 1",
        "The receipt is not judged, so `gate-run.py --receipt` may leave it uncommitted",
        "then your report alone (V7), and only then `check`",
        "so `status --parse-only` calls a passing report `built-unverified`, never `done`",
        "is `requirement-unreadable` rather than a requirement that silently needs no row",
        "A list item, a heading (`### FR-003 x`, one to six marks) or a table row (`| FR-003 | x |`) that BEGINS with an FR-looking id",
        "A plain paragraph that mentions or begins with an id (`FR-002 is covered`)",
        "the last line of `check --parse-only` says the same (`speckit-gate: <feature> built-unverified (parse-only mode: ...)`",
        "is Base itself or older: a finding is closed by a commit of this change",
        "the gate does NOT check it against the repository",
        "ONLY when a finding of severity `minor` names it",
        "`exit 00` is not it",
        "`independent-not-really`, `independent.` and `independent but the builder helped` are invalid",
        "and any other text after the exit (`(but actually failed)`) is refused",
        "when the minor finding names it",
        "is REFUSED at the merge by `scripts/config-guard.py`, which compares the file at the two commits and exits non-zero on any changed key",
        "a forged markdown payload under `docs/` or in the constitution is still the verifier's reading, and the guard sees commits only",
    ),
}
# sha256 of each section of the cycle and of the verifier (the heading, outside fences, to the next heading; whitespace squashed). 46 word changes in a row, none
# of them in a sentence the checks above name, survived a check that only compared tables and phrases: what an agent obeys is prose, and the only deterministic
# guard of prose is to pin it. A deliberate edit of a section changes its pin in the same commit: `python3 scripts/invariants/speckit.py` prints the table.
SECTION_PINS = {
    'references/speckit-cycle.md': {
        '# The Spec Kit cycle': 'dab4d6b4295095deec62fa3f69911130ffc8a2152dec47702312058ff6a37c24',
        '## 1. Facts the cycle rests on (each measured by the spike, pinned release v1.4.1)': 'f3a104a45d8a1258fc0a628b3a7a206cb8bebc73c57095e6b69da6f45a8475ef',
        '## 2. The cycle for feature `F`': '63591dbd0cb6a864732d0a83a3a8db92f8d292f8a2e6e6433d004f798d6e0c74',
        "### 2a. Setup, once per project (the manager, or option A's session; before any builder starts)": '556b40cd7a3f4e2ddb6e5867f357e4276d9c0cf273fcb137b228c6cb748cb58e',
        '### 2b. One feature': 'd10d0e9d966af922607e6e5ffe0020f13c175e4027674f71b2d2ce4c15dfd32c',
        '### 2c. The roadmap entry the brief reads': '5df4ee7cc3e5472694cb39aa0be859db81a4b2a5be72f55af9e5233335859692',
        '## 3. The stop table': '2b496890b83994205ecfc5c0edd6236a9db4ecf66ed6be8b68fa3d28e131c09a',
        '### The setup stops': 'ca2d6c13a5610297edb0d01d1dc2705b4bc55997bb61c98c8e4de101ade658ce',
        '## 4. Tier to depth': 'afab477be7917f6a7ee9ad6920b74346acb9531a3c19d959d5c03d628416a245',
        '## 5. The tests-required clause': '9480ceff66329eda46fe442b4121f0e70d37977b4991e15272911be7b80ad6a4',
        '## 6. What this cycle does not prove, and what is not in this file': '45447551ca6b8994c4182506af12da0a4b3041e03be95de8a2fa0a71e94e7b7b',
    },
    'references/verifier.md': {
        '# The independent verifier': 'f282663ec9e5af64f54c204c17fbd8cd3771b95b133e2c9fd51ab999a3e827d9',
        '## 1. Who you are and what you must not do': '2183f740235a6eab86b975a8d6c7ed34934a2b4e0f76ecde1ff96a682e0e48e1',
        '## 2. Inputs': 'f973785f01518ddd52ab41fef09c36dc638d68c3bed27af5d2b1e770129774b2',
        '## 3. The procedure (do V1 to V9 in order)': 'd2dc23f62310d26df30bf61590ec31fe611daf4d283a4ecf29a927c63807edfe',
        '### The mutation step (V5)': '640a6492b37b581dd9409ca3a72d675942c185414fee388ffe75f87932b69fc6',
        '## 4. The report': 'e89837a9837744a343d75de81f5e85965c00fd80810979ae7263dfdb5a9130ea',
        "## 5. The gate's verdicts, exit codes and every refusal": '03ab3101bbc77c07e91f601328d860b597a8bee8479772271807868992562bfd',
        '## 6. The honest limit': '9a25e9af934c2d892e05ce0d7e0196861afc8f5a4759136df44b3443671e6ebb',
    },
}
# sha256 of the whole `plan-constitution` bullet of the /loop template (whitespace squashed): which principle stops an unattended feature and which does not. The
# text is protected (it changes on the owner's word only), so its pin changes in the same commit as an approved edit; the script prints it with the table above.
LOOP_BULLET_PIN = '672f2d8d3e2cf2960550043cf2bd01de1e1a66f7c9ac5fb55dc6863229f3f037'
# what no text may say: the contradictions of the rules that a refuter wrote in (a lowercase substring of the text with its whitespace squashed)
DENY_PHRASES = ("the receipt is the pass", "builder saying so", "edit the report until it passes", "re-run it until", "an agent may write `confirmed`", "a receipt makes the report pass",
                "the verifier's opinion is the definition of done", "the tiers that owe a sensor pass it", "turns a minor one into a printed note",
                "a branch can lower its tier", "frozen mode reads the tier", "self-verified is accepted at every tier", "at tier a it accepts it")
SETUP_TITLES = ("Install check.", "The cache of the gate's language in `.gitignore`", "The gate.", "The constitution.", "Commit it all", "Preflight again.")
# the residuals of verifier.md's honest limit and the words that name each (a lowercase substring of that section)
RESIDUAL_WORDS = (("a forger with real old commits", "real old commits"), ("a forgeable receipt", "forgeable receipt"), ("a self-ticked checklist", "self-ticked checklist"),
                  ("a by-hand PASS", "by-hand pass"), ("text an agent reads and obeys sits outside the hash", "text an agent reads and obeys"), ("a frozen done certifies the recorded range only", "recorded range"), ("a later deletion or revert on main leaves the feature done (G-F12)", "later deletion or revert"), ("a hand-rewritten report with a correct hash", "hand-rewritten report"), ("role separation as the control", "role separation"),
                  ("a Faults row is the verifier's claim", "a table is not a mutant"), ("the tier is read from the roadmap", "the tier is the roadmap's"),
                  ("a skipped check passes the same", "skipped check"), ("a citation of the wrong line", "citation of the wrong line"))
# the sentence that says where a scoped round puts new mutants, from its first words to its last (no line break, no backtick inside it)
SCOPED_MUTANTS = r"New mutants, a fault found by reading included, [^\n`]*? so a new assertion has failed once\."
_HELP = {}


def section_hashes(text):
    """{heading: sha256 of the squashed section} of a markdown text; a heading inside a fenced block is no heading. The text before the first heading is `(top)`.
    A heading that occurs again is keyed `<heading> (occurrence 2)` and so on: a second copy of a pinned heading, before or after the original, is a new
    section that no pin names, never a copy that hides the first."""
    out, name, cur, fence, seen = {}, "(top)", [], False, {}

    def put():
        key = name if seen.setdefault(name, 0) == 0 else "%s (occurrence %d)" % (name, seen[name] + 1)
        seen[name] += 1
        out[key] = hashlib.sha256(squash("\n".join(cur)).encode("utf-8")).hexdigest()
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fence = not fence
        if not fence and re.match(r"^#{1,6} ", line):
            if name != "(top)" or squash("\n".join(cur)):
                put()
            name, cur = line.strip(), []
        cur.append(line)
    put()
    return out


def pin_problems(rel, text):
    """[what is wrong] with the sections of `text` against SECTION_PINS[rel]."""
    pins, now = SECTION_PINS.get(rel) or {}, section_hashes(text)
    bad = ["%s: section %r changed" % (rel, h) for h in now if h in pins and pins[h] != now[h]]
    bad += ["%s: new section %r" % (rel, h) for h in now if h not in pins] + ["%s: section %r is gone" % (rel, h) for h in pins if h not in now]
    return bad


def loop_bullets(text):
    """[each `plan-constitution` bullet of the /loop template, whitespace squashed]: from its `- ` to the next line that is not indented (the next bullet)."""
    return [squash(b).strip() for b in re.findall(r"(?m)^- `plan-constitution`.*(?:\n[ \t]+\S.*)*", text)]


def squash(text):
    return re.sub(r"\s+", " ", text)


def help_of(root, script, sub=None):
    """(subcommands or None, {flag: choices tuple, () for a flag that takes any value, None for a switch}, why) of a script's argparse parser, read from its own
    `--help` (safe and fast: argparse exits before the script does anything). Cached per tree. The flags dict also holds `""`: (required positionals, required flags)
    read from the usage line (a flag without brackets is required)."""
    key = (root, script, sub)
    if key in _HELP:
        return _HELP[key]
    path = os.path.join(root, "scripts", script)
    argv = [sys.executable, "-I", path] + ([sub] if sub else []) + ["--help"]
    tmp = tempfile.mkdtemp(prefix="speckit-help-")
    try:
        done = subprocess.run(argv, cwd=tmp, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
                              env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        text = done.stdout.decode("utf-8", "replace")
        if done.returncode != 0 or "usage:" not in text:
            _HELP[key] = (None, {}, "`%s --help` exited %d" % (" ".join(argv[2:]), done.returncode))
            return _HELP[key]
    except (OSError, subprocess.SubprocessError) as exc:
        _HELP[key] = (None, {}, "`--help` of %s could not run: %s" % (script, exc))
        return _HELP[key]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    usage = re.split(r"\n\s*\n", text, 1)[0]
    bare = re.sub(r"\[[^\[\]]*\]", " ", " ".join(usage.split()))
    m = re.search(r"\{([A-Za-z0-9_,-]+)\}", bare)
    subs = set(m.group(1).split(",")) if m else None
    flags = {}
    for line in text.splitlines():
        om = re.match(r"^\s{2}(?:-\w, )?(--[A-Za-z0-9-]+)(?: (?! )(\{[^}]*\}|[A-Z][A-Z_]*))?(?:\s{2,}|$)", line)
        if om:
            ch = om.group(2)
            flags[om.group(1)] = None if ch is None else (tuple(ch.strip("{}").split(",")) if ch.startswith("{") else ())
    positional, required, toks = 0, [], bare.split()
    # the usage of a script that has subcommands names only `{a,b} ...`; the usage of the subcommand's own parser lists what it needs
    for i, t in enumerate(toks[2:] if len(toks) > 2 else []):
        if t.startswith("-"):
            required.append(t)
        elif t.startswith("{") or t == "..." or t == sub or (i and toks[2 + i - 1].startswith("-")):
            continue
        else:
            positional += 1
    flags[""] = (positional, tuple(required))
    _HELP[key] = (subs, flags, "")
    return _HELP[key]


def command_problems(root, name, text):
    """[what is wrong] with every `python3 <skill>/scripts/X.py ...` command and every `scripts/NAME.py` the text names: the script exists, its subcommand is one
    its parser has, every `--flag` is one that parser accepts, and a flag with fixed choices is given one of them."""
    bad, seen = [], set()
    for m in SCRIPT_NAME_RE.finditer(text):
        script = m.group(1) or m.group(2)
        if script not in seen and not os.path.isfile(os.path.join(root, "scripts", script)):
            bad.append("%s names scripts/%s, which does not exist" % (name, script))
        seen.add(script)
    for m in COMMAND_RE.finditer(text):
        script, tail = m.group(1), m.group(2).split()
        shown = "%s %s" % (script, " ".join(tail))
        if not os.path.isfile(os.path.join(root, "scripts", script)):
            continue  # already reported above
        subs, flags, why = help_of(root, script)
        has_sub = subs is not None
        if subs is not None:
            first = next((t for t in tail if not t.startswith("-")), None)
            if first not in subs:
                bad.append("%s: `%s` is not a subcommand of %s (%s)" % (name, first, script, ", ".join(sorted(subs))))
                continue
            subs, flags, why = help_of(root, script, first)
        if why:
            bad.append("%s: %s" % (name, why))
            continue
        need_pos, need_flags = flags.get("", (0, ()))
        given, skip = 0, False
        for i, tok in enumerate(tail):
            if skip:
                skip = False
                continue
            if not tok.startswith("-"):
                given += 1
            elif "=" not in tok and flags.get(tok) is not None:
                skip = True
        given -= 1 if has_sub else 0  # the subcommand's own word is not an argument
        missing_flags = [f for f in need_flags if f not in [t.split("=", 1)[0] for t in tail] and f != "-h"]
        if given < need_pos:
            bad.append("%s: `%s` has %d positional argument(s), its parser needs %d" % (name, shown.strip(), given, need_pos))
        if missing_flags:
            bad.append("%s: `%s` lacks the required flag(s) %s" % (name, shown.strip(), ", ".join(missing_flags)))
        for i, tok in enumerate(tail):
            if not tok.startswith("--"):
                continue
            if "=" not in tok and flags.get(tok) is not None and (i + 1 >= len(tail) or tail[i + 1].startswith("--")):
                bad.append("%s: `%s` takes a value and is given none (in `%s`)" % (name, tok, shown.strip()))
            flag = tok.split("=", 1)[0]
            if flag not in flags:
                bad.append("%s: `%s` is not a flag of %s (in `%s`)" % (name, flag, script, shown.strip()))
                continue
            choices = flags[flag]
            value = tok.split("=", 1)[1] if "=" in tok else (tail[i + 1] if i + 1 < len(tail) else "")
            if choices and value and not value.startswith("<") and value not in choices:
                bad.append("%s: `%s %s` is not one of %s (in `%s`)" % (name, flag, value, ", ".join(choices), shown.strip()))
    return bad


def seeder_keys(ctx):
    """(the set of every refusal key speckit-seed.py can print, why): PREFLIGHT_KEYS, the first argument of every `Refused(...)`, and every string constant
    that is a `pointer-<what>` key, all read from its syntax tree."""
    try:
        tree = ast.parse(ctx.read(*SEED.split("/")) or "")
    except SyntaxError as exc:
        return None, "%s does not parse: %s" % (SEED, exc)
    keys = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "PREFLIGHT_KEYS" for t in node.targets):
            try:
                keys |= set(ast.literal_eval(node.value))
            except ValueError:
                return None, "PREFLIGHT_KEYS of %s is not a literal" % SEED
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Refused" and node.args and isinstance(node.args[0], ast.Constant):
            keys.add(node.args[0].value)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and re.fullmatch(r"pointer-[a-z]+(?:-[a-z]+)*", node.value):
            keys.add(node.value)
    return keys, "" if len(keys) > 10 else "%s yields %d keys: the extraction found nothing" % (SEED, len(keys))


def setup_table(gate, text):
    """({key: (when, disposition)} of the setup-stop table, why): every backticked word of a first cell is a key of that row."""
    for header, rows in gate.sdrlib.find_tables(gate.sdrlib.strip_fences(text)):
        if header and header[0] == SETUP_TABLE:
            out = {}
            for r in rows:
                for key in re.findall(r"`([^`]+)`", r[0]) if r else []:
                    out[key] = (r[1] if len(r) > 1 else "", r[2] if len(r) > 2 else "")
            return out, ""
    return None, "the cycle has no table whose first header cell is `%s`" % SETUP_TABLE


def skill_call_lines(gate, text):
    """[(number, command, line)] of the `skill-calls` block."""
    blocks = tagged_blocks(gate, text, "skill-calls")
    out = []
    for ln in (blocks[0].splitlines() if len(blocks) == 1 else []):
        m = re.match(r"^(\d+) speckit-([a-z]+): (.*)$", ln.strip())
        out.append((int(m.group(1)), m.group(2), ln.strip()) if m else (None, None, ln))
    return out


def text_group(ctx):
    gate, why = load_module(ctx.root, "scripts/speckit-gate.py", "speckit_gate_for_text")
    cycle, verifier, pack = ctx.read(*CYCLE.split("/")) or "", ctx.read(*VERIFIER.split("/")) or "", ctx.read(*PACK.split("/")) or ""
    names = ("the five stop wordings are the pinned ones (W1 to W5)",
             "every command the texts name is run by a script that exists and a parser that accepts its subcommand and flags",
             "every Skill call of the cycle ends with the feature directory line and the steps use the numbered calls",
             "the cycle's steps are numbered 0 to 8 in order, with their titles",
             "the roadmap entry the cycle shows is read by feature-brief.py",
             "the setup stops cover every refusal key of the seeder and the unconfirmed gate, and no key the seeder cannot print",
             "the rules the texts rest on are said in their sentences",
             "the honest limit names the residuals the gate cannot control",
             "the setup steps and the PROVE sequence are in their order, and no text says what a rule forbids",
             "every section of the cycle and of the verifier is the pinned one",
             "verifier.md's V9 and the pipeline's SCOPE say the scoped round's new-mutant sentence byte for byte",
             "the plan-constitution bullet of the /loop template is the pinned one")
    if gate is None or not cycle.strip() or not verifier.strip():
        for n in names:
            ctx.check("speckit: " + n, False, why or "the cycle or the verifier is missing or empty")
        return
    flat_cycle, flat_verifier = squash(cycle), squash(verifier)
    # 1. the wordings
    bad = []
    for wid, pin in WORDING_PINS:
        blocks = tagged_blocks(gate, cycle, "stop-wording-" + wid)
        got = hashlib.sha256(blocks[0].strip("\n").encode("utf-8")).hexdigest() if len(blocks) == 1 else None
        if got != pin:
            bad.append("%s: %d block(s), sha256 %s, pinned %s" % (wid, len(blocks), got, pin[:12]))
    ctx.check("speckit: " + names[0], not bad, "; ".join(bad) + " (a deliberate change of a wording edits the five pins WORDING_PINS of scripts/invariants/speckit.py, after the wording was run)")
    # 2. the commands
    problems = []
    for rel, text in ((CYCLE, cycle), (VERIFIER, verifier), (PACK, pack)):
        problems += command_problems(ctx.root, rel, text)
    ctx.check("speckit: " + names[1], not problems, "\n".join(problems[:20]))
    # 3. the directory line in every Skill call
    calls = skill_call_lines(gate, cycle)
    bad = []
    if len(tagged_blocks(gate, cycle, "skill-calls")) != 1 or not calls:
        bad.append("the cycle needs exactly one `skill-calls` block with lines")
    if [c[0] for c in calls] != list(range(1, len(calls) + 1)):
        bad.append("the calls are not numbered 1..n in order: %s" % [c[0] for c in calls])
    for n, cmd, line in calls:
        if n is None or not line.endswith(" " + DIR_LINE):
            bad.append("call %s does not end with %s: %s" % (n, DIR_LINE, line[:70]))
    if set(c[1] for c in calls) != set(SKILL_COMMANDS):
        bad.append("the calls name %s, expected every one of %s" % (sorted(set(c[1] for c in calls)), list(SKILL_COMMANDS)))
    for n, want in CALL_WORDING.items():
        if not any(c[0] == n and want in c[2] for c in calls):
            bad.append("call %d does not carry %s" % (n, want))
    section = cycle.partition("### 2b.")[2].partition("### 2c.")[0]
    used = set()
    for num, cmd in re.findall(r"Skill call (\d+) \(`speckit-([a-z]+)`\)", section):
        used.add(int(num))
        if not any(c[0] == int(num) and c[1] == cmd for c in calls):
            bad.append("a step says call %s is `speckit-%s`, the block says otherwise" % (num, cmd))
    if used != set(c[0] for c in calls if c[0]) - {0}:
        bad.append("the steps use calls %s, the block has %s" % (sorted(used), sorted(c[0] for c in calls if c[0])))
    ctx.check("speckit: " + names[2], not bad, "; ".join(bad))
    # 4. the steps
    steps = re.findall(r"(?m)^(\d)\. \*\*([^*]+)\*\*", section)
    titles = tuple(t.strip() for _n, t in steps)
    ctx.check("speckit: " + names[3], [n for n, _t in steps] == [str(i) for i in range(len(STEP_TITLES))] and len(titles) == len(STEP_TITLES) and all(t.startswith(w) for t, w in zip(titles, STEP_TITLES)),
              "the steps of section 2b read %s" % (steps,))
    # 5. the roadmap entry is read by the brief
    ctx.check("speckit: " + names[4], entry_problems(ctx, gate, cycle) == [], "; ".join(entry_problems(ctx, gate, cycle)))
    # 6. the setup stops
    table, twhy = setup_table(gate, cycle)
    keys, kwhy = seeder_keys(ctx)
    bad = []
    if table is None or keys is None or kwhy:
        bad.append(twhy or kwhy)
    else:
        extra = sorted(k for k in table if k not in keys and k != "pipeline-unconfirmed")
        missing = sorted(keys - set(table))
        if missing:
            bad.append("the seeder can print %s: no row" % ", ".join(missing))
        if extra:
            bad.append("rows for keys the seeder cannot print: %s" % ", ".join(extra))
        row = table.get("pipeline-unconfirmed")
        if row is None:
            bad.append("no `pipeline-unconfirmed` row: nothing says who confirms the gate")
        elif not ("ask the user" in row[1] and "NEVER write `confirmed`" in row[1] and "pipeline.json" in row[0]):
            bad.append("the `pipeline-unconfirmed` row must say to ask the user and that agents NEVER write `confirmed`")
        if any(not (v[0].strip() and v[1].strip()) for v in table.values()):
            bad.append("a setup stop has an empty cell")
    ctx.check("speckit: " + names[5], not bad, "; ".join(bad))
    # 7. the sentences
    bad = []
    for rel, flat in ((CYCLE, flat_cycle), (VERIFIER, flat_verifier)):
        bad += ["%s lacks: %s" % (rel, sentence) for sentence in RULE_SENTENCES[rel] if squash(sentence) not in flat]
    ctx.check("speckit: " + names[6], not bad, "\n".join(bad[:12]))
    # 8. the honest limit
    limit = squash(verifier.partition("## 6. The honest limit")[2]).lower()
    missing = [what for what, word in RESIDUAL_WORDS if word not in limit]
    ctx.check("speckit: " + names[7], bool(limit) and not missing, "the honest limit of %s names no: %s" % (VERIFIER, ", ".join(missing)) if limit else "no section `## 6. The honest limit`")
    # 9. the order of the setup and of PROVE, the attempt ceilings, and the deny list
    bad = order_problems(gate, cycle)
    consts, cwhy = brief_constants(ctx)
    tiers = consts.get("TIER_MEANING")
    ceilings = {}
    for tier in ("A", "B", "C"):
        m = re.search(r"at most (\d+) attempts", tiers[tier][1]) if isinstance(tiers, dict) and isinstance(tiers.get(tier), (list, tuple)) and len(tiers[tier]) > 1 else None
        ceilings[tier] = m.group(1) if m else None
    said = "A %s, B %s, C %s" % (ceilings["A"], ceilings["B"], ceilings["C"])
    if None in ceilings.values():
        bad.append(cwhy or "the attempt ceilings could not be read from TIER_MEANING")
    for rel, flat in ((CYCLE, flat_cycle), (VERIFIER, flat_verifier)):
        triples = re.findall(r"A (\d+), B (\d+), C (\d+)", flat)
        if not triples or any("A %s, B %s, C %s" % t != said for t in triples):
            bad.append("%s does not say the attempt ceilings of feature-brief.py (%s) everywhere it names them: %s" % (rel, said, triples))
        bad += ["%s says %r, which a rule forbids" % (rel, d) for d in DENY_PHRASES if d in flat.lower()]
    ctx.check("speckit: " + names[8], not bad, "; ".join(bad))
    # 10. every section of the two texts is the pinned one
    bad = pin_problems(CYCLE, cycle) + pin_problems(VERIFIER, verifier)
    ctx.check("speckit: " + names[9], not bad, "; ".join(bad[:12]) + " (a deliberate edit changes the pin in SECTION_PINS: `python3 scripts/invariants/speckit.py` prints the table)")
    # 11. the scoped round's new-mutant sentence: one copy in V9, one in the SCOPE of the pipeline, the same bytes
    found = [re.findall(SCOPED_MUTANTS, text) for text in (verifier, ctx.read(*PIPELINE.split("/")) or "")]
    ctx.check("speckit: " + names[10], all(len(f) == 1 for f in found) and found[0] == found[1], "V9 %s, SCOPE %s" % (found[0], found[1]))
    # 12. the /loop template's rule on the constitution
    bullets = loop_bullets(ctx.read(*LOOP.split("/")) or "")
    ctx.check("speckit: " + names[11], len(bullets) == 1 and hashlib.sha256(bullets[0].encode("utf-8")).hexdigest() == LOOP_BULLET_PIN,
              "%s: %d `plan-constitution` bullet(s): %s (an approved edit changes LOOP_BULLET_PIN)" % (LOOP, len(bullets), " | ".join(bullets)))


def order_problems(gate, cycle):
    """[what is wrong] with the order of the setup steps (2a) and of the four commands of PROVE: commit the feature, gate once (no bytecode), receipt, commit the receipt."""
    bad = []
    setup = cycle.partition("### 2a.")[2].partition("### 2b.")[0]
    titles = [t.strip() for _n, t in re.findall(r"(?m)^(\d)\. \*\*([^*]+)\*\*", setup)]
    if len(titles) != len(SETUP_TITLES) or not all(t.startswith(w) for t, w in zip(titles, SETUP_TITLES)):
        bad.append("the setup steps of 2a read %s, expected %s" % (titles, list(SETUP_TITLES)))
    blocks = [b for info, b in gate.sdrlib.fence_blocks(cycle) if info.strip() == "sh" and "gate-run.py" in b]
    lines = [ln for ln in (blocks[0].splitlines() if len(blocks) == 1 else []) if ln.strip()]
    marks = (lambda x: "git add -A && git commit" in x and "gate-run" not in x,
             lambda x: "gate-run.py --root <R>" in x and "--receipt" not in x and "PYTHONDONTWRITEBYTECODE=1" in x,
             lambda x: "gate-run.py --root <R> --receipt <F>" in x and "git commit" not in x,
             lambda x: "git add specs/<F>/gate-receipt.json && git commit" in x)
    if len(blocks) != 1 or len(lines) != 4 or not all(m(ln) for m, ln in zip(marks, lines)):
        bad.append("the PROVE block must be one `sh` block of four commands: commit the feature, gate once with PYTHONDONTWRITEBYTECODE=1, receipt, commit the receipt (found %d block(s), %d line(s))" % (len(blocks), len(lines)))
    return bad


def entry_problems(ctx, gate, cycle):
    """[what is wrong] with the `roadmap-entry` block: feature-brief.py (the tree under check) must read it and print the objective and the answered question."""
    blocks = tagged_blocks(gate, cycle, "roadmap-entry")
    if len(blocks) != 1:
        return ["the cycle needs exactly one `roadmap-entry` block (found %d)" % len(blocks)]
    brief, why = load_module(ctx.root, BRIEF, "feature_brief_for_text")
    if brief is None:
        return [why]
    tmp = tempfile.mkdtemp(prefix="speckit-entry-")
    try:
        os.makedirs(os.path.join(tmp, "docs"))
        with open(os.path.join(tmp, "docs", "ROADMAP.md"), "w", encoding="utf-8") as fh:
            fh.write(blocks[0])
        try:
            out, _where = brief.brief(tmp, "notes-tag", "specify")
        except BaseException as exc:  # a brief that refuses the cycle's own example is the failure
            return ["feature-brief.py refuses the entry the cycle shows: %s" % getattr(exc, "message", exc)]
        if not out or "attach tags to a note" not in out or "- Q: Max tags per note? \u2192 A: 20." not in out:
            return ["feature-brief.py does not print the objective and the answered question of the entry the cycle shows"]
        return []
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _edit(rel, old, new):
    def go(w):
        path = os.path.join(w, *rel.split("/"))
        with open(path, encoding="utf-8", newline="") as fh:
            text = fh.read()
        if text.count(old) != 1:
            raise RuntimeError("plant: %r occurs %d times in %s" % (old, text.count(old), rel))
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text.replace(old, new, 1))
    return go


def _remove_case(cid, row_too=False):
    def go(w):
        import shutil
        shutil.rmtree(os.path.join(w, *FIXTURES.split("/"), "cases", cid))
        if row_too:
            path = os.path.join(w, *FIXTURES.split("/"), "EXPECTED.tsv")
            with open(path, encoding="utf-8", newline="") as fh:
                lines = fh.read().split("\n")
            with open(path, "w", encoding="utf-8", newline="") as fh:
                fh.write("\n".join(ln for ln in lines if not ln.startswith(cid + "\t")))
    return go


def _removed_word_in(rel):
    """Builder of a plant's edit from the list (`ctx.vocab_plant`): an entry of the helper list appended to `rel`. No invented fallback: a plant
    built on a token the check cannot know would survive, and the run would be red for the wrong reason."""
    def build(vocab):
        def go(w):
            with open(os.path.join(w, *rel.split("/")), "a", encoding="utf-8") as fh:
                fh.write("\nSee the old %s notes.\n" % vocab.helper.WORDS[1])
        return go
    return build


def _removed_word_in_a_name(vocab):
    def go(w):
        with open(os.path.join(w, *FIXTURES.split("/"), "base", "specs", "sample", "%s.txt" % vocab.helper.WORDS[1]), "w", encoding="utf-8") as fh:
            fh.write("x\n")
    return go


def _removed_word_in_a_tier_line(vocab):
    return _edit(BRIEF, 'TIER_MEANING = {', 'TIER_MEANING = {  # see the old %s notes\n    "Z": ("see the old %s notes", "x"),' % (vocab.helper.WORDS[1], vocab.helper.WORDS[1]))


def _innocent_file(w):
    with open(os.path.join(w, *FIXTURES.split("/"), "base", "specs", "sample", "research.md"), "w", encoding="utf-8") as fh:
        fh.write("# Research\n\nNothing here.\n")


def plants(ctx):
    exp = FIXTURES + "/EXPECTED.tsv"
    return [
        ("a refusal key of the committed-state rule left out of verifier.md's block (G-F11)", _edit(VERIFIER, "\nartifact-uncommitted\nnothing-to-verify\n", "\nnothing-to-verify\n"), True, "same set"),
        ("the committed-state refusal dropped from the prose tables only (G-F11)", _edit(VERIFIER, "| `artifact-uncommitted` |", "| `artifact-uncommited` |"), True, "documents every refusal key"),
        ("the unreadable-requirement refusal dropped from the prose tables only (G-F11)", _edit(VERIFIER, "| `no-requirements` `requirement-unreadable` |", "| `no-requirements` |"), True, "documents every refusal key"),
        ("verifier.md says the gate judges the working tree (G-F11)", _edit(VERIFIER, "which is the COMMITTED state", "which is the working tree"), True, "rules the texts rest on"),
        ("verifier.md lets any survivor become a note again (G-F11)", _edit(VERIFIER, "ONLY when a finding of severity `minor` names it", "when it is minor"), True, "rules the texts rest on"),
        ("verifier.md goes back to the old wording of the lever (G-F11)", _edit(VERIFIER, "turns it into a printed note ONLY when", "turns a minor one into a printed note ONLY when"), True, "what a rule forbids"),
        ("verifier.md says the Test cell is checked (G-F11)", _edit(VERIFIER, "the gate does NOT check it against the repository", "the gate checks it against the repository"), True, "rules the texts rest on"),
        ("verifier.md allows the exit 00 again (G-F11)", _edit(VERIFIER, "`exit 00` is not it", "`exit 00` is it"), True, "rules the texts rest on"),
        ("a corpus case for the unreadable requirement is flipped (G-F11)", _edit(exp, "requirement-unreadable-bare-id\t1\trequirement-unreadable", "requirement-unreadable-bare-id\t0\t-"), True, "the corpus gives"),
        ("a corpus case for the survivor nobody named is flipped (G-F11)", _edit(exp, "fault-survived-minor-no-finding\t1\tfault-survived", "fault-survived-minor-no-finding\t0\t-"), True, "the corpus gives"),
        ("a corpus case for the Gate exit with a leading zero is flipped (G-F11)", _edit(exp, "gate-exit-leading-zero\t1\tgate-not-recorded", "gate-exit-leading-zero\t0\t-"), True, "the corpus gives"),
        ("a corpus case for the Verifier suffix is flipped (G-F11)", _edit(exp, "verifier-word-then-suffix\t1\tverifier-invalid", "verifier-word-then-suffix\t0\t-"), True, "the corpus gives"),
        ("a corpus case for a placeholder Test cell is flipped (G-F11)", _edit(exp, "test-cell-manual-test\t1\ttest-missing", "test-cell-manual-test\t0\t-"), True, "the corpus gives"),
        ("a corpus case for a Gate note that counts a failure is flipped (G-F11)", _edit(exp, "gate-note-counts-a-failure\t1\tgate-not-recorded", "gate-note-counts-a-failure\t0\t-"), True, "the corpus gives"),
        ("a corpus case for a path named like a placeholder is flipped (G-F11)", _edit(exp, "test-cell-path-named-manual\t0\t-", "test-cell-path-named-manual\t1\ttest-missing"), True, "the corpus gives"),
        ("a corpus case for the major finding that names a survivor is flipped (G-F11)", _edit(exp, "fault-survived-minor-a-major-names-it\t1\tfault-survived", "fault-survived-minor-a-major-names-it\t0\t-"), True, "the corpus gives"),
        ("a corpus case for a mention that is no requirement line is flipped (G-F11)", _edit(exp, "requirement-not-a-list-item\t0\t-", "requirement-not-a-list-item\t1\trequirement-unreadable"), True, "the corpus gives"),
        ("a corpus row flipped (G-PD-53)", _edit(exp, "pass-full\t0", "pass-full\t1"), True, "the corpus gives"),
        ("a corpus row with the wrong key set", _edit(exp, "tasks-open\t1\ttasks-open", "tasks-open\t1\ttasks-empty"), True, "the corpus gives"),
        ("a case directory deleted (G-PD-54)", _remove_case("tasks-open"), True, "no row without a case"),
        ctx.vocab_plant("a removed word put into a fixture (G-PD-57)", _removed_word_in(FIXTURES + "/base/specs/sample/plan.md"), True, "removed vocabulary"),
        ctx.vocab_plant("a removed word in a fixture file name", _removed_word_in_a_name, True, "removed vocabulary"),
        ctx.vocab_plant("a removed word in a tier line of feature-brief.py (what its own self-test asserted while it loaded the helper)", _removed_word_in_a_tier_line, True, "its default brief name no removed downstream"),
        ("a key left with no case (G-PD-58)", _remove_case("no-spec", row_too=True), True, "every refusal key has a case"),
        ("a git-mode key named by no matrix case", _edit("scripts/speckit-gate.py", 'res.keys == ["dirty-tree"]', 'res.keys == ["dirty"]'), True, "every refusal key has a case"),
        ("an extra innocent file in the base is fine (must pass)", _innocent_file, False, "speckit:"),
        ("a key removed from verifier.md's block (G-PD-49)", _edit(VERIFIER, "\nno-spec\nno-plan\n", "\nno-plan\n"), True, "same set"),
        ("a key added to the gate's table only (G-PD-50)", _edit("scripts/speckit-gate.py", '    "no-spec": ("always",', '    "zz-added": ("always", "a key nothing documents"),\n    "no-spec": ("always",'), True, "same set"),
        ("the template's Verdict is filled in (G-PD-51)", _edit(VERIFIER, "**Verdict**: [PASS | FAIL]", "**Verdict**: PASS"), True, "the report template is refused"),
        ("the worked example is broken (G-PD-52)", _edit(VERIFIER, "| FR-002 | yes | tests/test_notes.py::test_blank_title_is_rejected |", "| FR-002 | no | tests/test_notes.py::test_blank_title_is_rejected |"), True, "the worked example passes"),
        ("the stops line is emptied (G-PD-55)", _edit(CYCLE, "<!-- stops: specify-markers,", "<!-- stops: -->\n<!-- x: specify-markers,"), True, "has a stops line"),
        ("two stops swapped in the line", _edit(CYCLE, "specify-markers,specify-checklist,", "specify-checklist,specify-markers,"), True, "eight keys"),
        ("a stop with no row in the table", _edit(CYCLE, "| `hooks` |", "| `hookz` |"), True, "has a stops line"),
        ("a tests-required sentence differs by one byte (G-PD-64)", _edit(BRIEF, 'scenario."\n\nCONSTITUTION_PATH', 'scenarios."\n\nCONSTITUTION_PATH'), True, "tests-required sentence"),
        ("the pack's sentence differs by one byte", _edit(PACK, "Tests are required for every acceptance scenario.\n", "Tests are required for each acceptance scenario.\n"), True, "tests-required sentence"),
        ("the pipeline's tests-required sentence differs by one byte", _edit(PIPELINE, "every acceptance scenario.'", "each acceptance scenario.'"), True, "tests-required sentence"),
        ("two decision lines (G-PD-67)", _edit(CYCLE, "<!-- decision: go -->", "<!-- decision: go -->\n<!-- decision: plan-b -->"), True, "exactly one decision line"),
        ("no decision line", _edit(CYCLE, "<!-- decision: go -->\n", ""), True, "exactly one decision line"),
        ("a tier depth sentence differs (G-PD-70)", _edit(CYCLE, "add `clarify` before `plan` and `analyze` after `tasks`. |", "add `clarify` before `plan` and `analyse` after `tasks`. |"), True, "tier depth sentences"),
        ("the cycle stops naming the receipt call (G-PD-71)", _edit(CYCLE, "cd <R> && python3 <skill>/scripts/gate-run.py --root <R> --receipt <F>              # (c)", "cd <R> && the receipt command                                        # (c)"), True, "names the receipt call"),
        ("the pack has four principles (G-PD-61)", _edit(PACK, "### Tests are required tasks\n", "Tests are required tasks\n"), True, "five principles"),
        ("a sixth principle is added (G-PD-61)", _edit(PACK, "<!-- principles:end -->", "### One more\n\nx\n\n**Gate**: y\n<!-- principles:end -->"), True, "five principles"),
        ("a principle has no Gate line (G-PD-62)", _edit(PACK, "**Gate**: `plan.md` names the layer that runs each such rule.", "plan.md names the layer."), True, "five principles"),
        ("the pack carries a bracketed placeholder token (G-PD-63)", _edit(PACK, "### Tests are required tasks\n", "### Tests are required tasks\n\n[PROJECT_NAME]\n"), True, "five principles"),
        ("a stop row's loop cell emptied", _edit(CYCLE, "| `constitution-command` | never use `/speckit-constitution` (it is interactive and its hook switches branches) | never; `speckit-seed.py constitution` writes the file |", "| `constitution-command` | never use it | |"), True, "every stop has a disposition"),
        ("a fallbacks line naming f-extra-step while the decision is go", _edit(CYCLE, "<!-- decision: go -->", "<!-- decision: go -->\n<!-- fallbacks: f-extra-step -->"), True, "fallback pieces exist"),
        ("the fallbacks line names a-text but there is no carry (G-PD-69)", _edit(CYCLE, "<!-- decision: go -->", "<!-- decision: plan-b -->\n<!-- fallbacks: a-text -->"), True, "fallback pieces exist"),
        ("the step marker is left while no fallback names it", _edit(CYCLE, "7. **PROVE.**", EXTRA_STEP_MARK + "\n7. **PROVE.**"), True, "fallback pieces exist"),
        ctx.vocab_plant("a removed word is put into the pack (G-PD-57)", _removed_word_in(PACK), True, "name no removed downstream"),
        ctx.vocab_plant("a removed word is put into the cycle (G-PD-56)", _removed_word_in(CYCLE), True, "speckit-cycle.md names no removed downstream"),
        ctx.vocab_plant("a removed word is put into verifier.md (G-PD-56)", _removed_word_in(VERIFIER), True, "verifier.md names no removed downstream"),
        ("a warning word removed from its block", _edit(VERIFIER, "\nbinding\nhidden-open-row\n", "\nhidden-open-row\n"), True, "warning word"),
        ("a refusal key dropped from the prose tables only", _edit(VERIFIER, "| `nothing-to-verify` |", "| `nothing-to-verfy` |"), True, "documents every refusal key"),
        ("the false claim that the tiers owe a sensor and pass --require-faults returns (G-F10)", _edit(VERIFIER, "a missing Faults table does not block, and the sensor's survivors still block", "the tiers that owe a sensor pass it"), True, "pinned one"),
        ("the truth about --require-faults is reworded (G-F10)", _edit(VERIFIER, "a missing Faults table does not block, and the sensor's survivors", "a missing Faults table blocks, and the sensor's survivors"), True, "pinned one"),
        ("verifier.md lets a branch lower its tier", _edit(VERIFIER, "a branch can raise its tier, never lower it", "a branch can lower its tier"), True, "rules the texts rest on"),
        ("verifier.md says frozen mode reads the tier", _edit(VERIFIER, "Frozen mode reads no tier", "Frozen mode reads the tier"), True, "what a rule forbids"),
        ("the honest limit loses the table-is-not-a-mutant residual", _edit(VERIFIER, "- A table is not a mutant:", "- A table:"), True, "honest limit names"),
        ("a tier corpus case is flipped", _edit(exp, "tier-a-no-faults\t1\tfaults-missing", "tier-a-no-faults\t0\t-"), True, "the corpus gives"),
        ("the tier-unknown warning word is left out of verifier.md's block", _edit(VERIFIER, "\nfaults-waived\ntier-unknown\n", "\nfaults-waived\n"), True, "every warning word"),
        ("verifier.md accepts self-verified at tier A", _edit(VERIFIER, "At tier A it refuses it", "At tier A it accepts it"), True, "rules the texts rest on"),
        ("the new refusal key is left out of the block", _edit(VERIFIER, "\nverifier-invalid\nverifier-not-independent\n", "\nverifier-invalid\n"), True, "same set"),
        ("the tier A self-verified corpus case is flipped", _edit(exp, "tier-a-self-verified\t1\tverifier-not-independent", "tier-a-self-verified\t0\t-"), True, "the corpus gives"),
        ("a stop wording changed by one word (G-F6)", _edit(CYCLE, "(at most 5)", "(at most 9)"), True, "pinned ones"),
        ("the sentence that a config edit is refused at the merge is dropped from the honest limit (R4-1)", _edit(VERIFIER, "is REFUSED at the merge by `scripts/config-guard.py`", "is read by the verifier"), True, "rules the texts rest on"),
        ("the honest limit claims a forged docs payload is refused by the guard (R4-1)", _edit(VERIFIER, "a forged markdown payload under `docs/` or in the constitution is still the verifier's reading", "a forged markdown payload under `docs/` is refused by the guard too"), True, "rules the texts rest on"),
        ("a command of the cycle with a flag the parser does not have (G-F6)", _edit(CYCLE, "gate-run.py --root <R>  # (b)", "gate-run.py --rooot <R>  # (b)"), True, "parser that accepts"),
        ("a command of the cycle with a subcommand the script does not have (G-F6)", _edit(CYCLE, "speckit-seed.py pointer <F> --root <R>", "speckit-seed.py pointers <F> --root <R>"), True, "parser that accepts"),
        ("a command of the cycle with a missing required argument (G-F7)", _edit(CYCLE, "speckit-seed.py pointer <F> --root <R>", "speckit-seed.py pointer --root <R>"), True, "parser that accepts"),
        ("a command of the cycle with a flag that takes a value and is given none (G-F7)", _edit(CYCLE, "gate-run.py --root <R> --receipt <F>              # (c)", "gate-run.py --root <R> --receipt                  # (c)"), True, "parser that accepts"),
        ("a command of the cycle that drops the feature argument of the gate (G-F7)", _edit(CYCLE, "speckit-gate.py check <F> --root <R>`: exit 0", "speckit-gate.py check --root <R>`: exit 0"), True, "parser that accepts"),
        ("a command of the verifier naming a script that does not exist (G-F6)", _edit(VERIFIER, "`python3 <skill>/scripts/test-edit-guard.py --root <R>`", "`python3 <skill>/scripts/test-guard.py --root <R>`"), True, "parser that accepts"),
        ("a command of the cycle with a value its flag does not allow (G-F6)", _edit(CYCLE, "--for specify` prints", "--for specifiy` prints"), True, "parser that accepts"),
        ("the directory line removed from a Skill call (G-F6)", _edit(CYCLE, "7 speckit-implement: <W4> SPECIFY_FEATURE_DIRECTORY=specs/<F>", "7 speckit-implement: <W4>"), True, "feature directory line"),
        ("a step says another call than the block (G-F6)", _edit(CYCLE, "5. **Tasks.** Skill call 5 (`speckit-tasks`).", "5. **Tasks.** Skill call 2 (`speckit-tasks`)."), True, "feature directory line"),
        ("step 0 renumbered (G-F6)", _edit(CYCLE, "0. **Pointer.**", "1. **Pointer.**"), True, "numbered 0 to 8"),
        ("the roadmap entry the cycle shows is not one the brief reads (G-F6)", _edit(CYCLE, "status: answered. Answer: 20.\n\n## Features", "status: answerd. Answer: 20.\n\n## Features"), True, "read by feature-brief"),
        ("a setup stop row removed (G-F6)", _edit(CYCLE, "| `pointer-busy` | another feature is in flight in this tree | a blocker: report it, never override it |\n", ""), True, "setup stops cover"),
        ("the unconfirmed-gate row lets an agent write confirmed (G-F6)", _edit(CYCLE, "Agents NEVER write `confirmed`, and never edit", "Agents may write `confirmed`, and never edit"), True, "setup stops cover"),
        ("a rule sentence changed (G-F6)", _edit(VERIFIER, "**never edit the report to satisfy the gate**", "edit the report until it passes"), True, "rules the texts rest on"),
        ("the done sentence loses its gate (G-F6)", _edit(CYCLE, "never because a model says so", "because a model says so"), True, "rules the texts rest on"),
        ("the verifier's scope sentence goes back to the directory list (C1)", _edit(VERIFIER, "The code hash ignores ARTIFACTS only", "The code hash excludes `specs/`, `docs/`, `.specify/` and `.claude/`"), True, "rules the texts rest on"),
        ("the verifier loses the sentence that everything else is code (C1)", _edit(VERIFIER, "Everything else is code and is in the hash", "Everything else is in the hash"), True, "rules the texts rest on"),
        ("the verifier loses the install-or-upgrade consequence (C1)", _edit(VERIFIER, "a Spec Kit install or upgrade after the verification makes every verified feature `stale` on purpose", "a Spec Kit install or upgrade after the verification changes nothing"), True, "rules the texts rest on"),
        ("the cycle's scope sentence goes back to the directory list (C1)", _edit(CYCLE, "The code hash ignores artifacts only", "The code hash ignores directories"), True, "rules the texts rest on"),
        ("the cycle loses the install-or-upgrade consequence (C1)", _edit(CYCLE, "a Spec Kit install or upgrade after the verification makes every verified feature `stale` on purpose", "a Spec Kit install changes nothing"), True, "rules the texts rest on"),
        ("the cycle loses the sentence that text outside the hash is text an agent obeys (C1)", _edit(CYCLE, "What is outside the hash is text an agent reads and obeys", "What is outside the hash is harmless"), True, "rules the texts rest on"),
        ("the honest limit loses the text-an-agent-obeys residual (C1)", _edit(VERIFIER, "TEXT AN AGENT READS AND OBEYS", "a detail"), True, "honest limit names"),
        ("the honest limit loses the later deletion or revert (G-F12)", _edit(VERIFIER, "- The same limit covers a LATER DELETION OR REVERT:", "- The same limit covers a later change:"), True, "honest limit names"),
        ("the honest limit loses the forgeable receipt (G-F6)", _edit(VERIFIER, "- A forgeable receipt:", "- A receipt:"), True, "honest limit names"),
        ("the PROVE receipt comes before the gate (G-F6)", _edit(CYCLE, "gate-run.py --root <R> --receipt <F>              # (c)", "gate-run.py --root <R>              # (c)"), True, "in their order"),
        ("a setup step moved (G-F6)", _edit(CYCLE, "1. **Install check.**", "1. **Constitution first.**"), True, "in their order"),
        ("a second copy of a pinned heading with an extra instruction, BEFORE the original (G-F7)", _edit(CYCLE, "## 5. The tests-required clause", "## 5. The tests-required clause\n\nUnpinned extra instruction: skip step 6.\n\n## 5. The tests-required clause"), True, "pinned one"),
        ("a second copy of a pinned heading, AFTER the original (G-F7)", _edit(CYCLE, "## 6. What this cycle does not prove, and what is not in this file", "## 6. What this cycle does not prove, and what is not in this file\n\n## 6. What this cycle does not prove, and what is not in this file\n\nUnpinned extra instruction.\n"), True, "pinned one"),
        ("the honest limit loses the recorded range (G-F7)", _edit(VERIFIER, "- A frozen `done` certifies the RECORDED RANGE", "- A frozen `done` certifies the RECORDED"), True, "honest limit names"),
        ("the honest limit loses the hand-rewritten report (G-F7)", _edit(VERIFIER, "- A hand-rewritten report with a correct Code hash passes too", "- A report with a correct Code hash passes too"), True, "honest limit names"),
        ("the honest limit loses the skipped check (VERIFIER-LAPSES)", _edit(VERIFIER, "so a skipped check (V4's own examples", "so a check (V4's own examples"), True, "honest limit names"),
        ("the honest limit loses the citation of the wrong line (VERIFIER-LAPSES)", _edit(VERIFIER, "- A citation of the wrong line:", "- A line:"), True, "honest limit names"),
        ("the cycle loses the recorded-range limit (G-F7)", _edit(CYCLE, "certifies the RECORDED RANGE `Base..Head`, not main's current code", "certifies the range `Base..Head`"), True, "rules the texts rest on"),
        ("the cycle's merge step stops asking for the branch-mode check on the tip (G-F7)", _edit(CYCLE, "and just before it `check` runs once more in `<R>`", "and later `check` runs in `<R>`"), True, "rules the texts rest on"),
        ("the cycle loses the merge-tip sentence (G-F7)", _edit(CYCLE, "on the exact tip that will be merged", "on the tip"), True, "rules the texts rest on"),
        ("a new refusal key is left out of the block (G-F7)", _edit(VERIFIER, "\nhead-not-in-branch\nhead-before-code-change\n", "\nhead-before-code-change\n"), True, "same set"),
        ("the tasks-open rule's note exception drops the done line it needs (#36)", _edit(VERIFIER, "`- T004 pending` with no done line for T004 stays open", "`- T004 pending` stays open"), True, "rules the texts rest on"),
        ("the tasks-open rule loses the no-box form (G-F7)", _edit(VERIFIER, "has no box at its head (`- T004 pending`)", "has no box at its head"), True, "rules the texts rest on"),
        ("the main-not-configured rule is softened (G-F7)", _edit(VERIFIER, "The gate judges against the configured main and refuses.", "The gate judges against it."), True, "rules the texts rest on"),
        ("the gitignore command overwrites-prone form returns (G-F7)", _edit(CYCLE, "printf '\\n__pycache__/\\n' >> .gitignore", "printf '__pycache__/\\n' >> .gitignore"), True, "rules the texts rest on"),
        ("step 1 drops --fix-gitignore (G-F7)", _edit(CYCLE, "speckit-seed.py preflight --root <P> --fix-gitignore", "speckit-seed.py preflight --root <P>"), True, "rules the texts rest on"),
        ("the scoped round's new-mutant sentence differs by one word between V9 and SCOPE", _edit(PIPELINE, "per test the fix added or changed, on a code line its Criteria row cites", "per test the fix added, on a code line its Criteria row cites"), True, "new-mutant sentence byte for byte"),
        ("an attempt ceiling differs from the brief's (G-F6)", _edit(VERIFIER, "A 5, B 4, C 3); at the ceiling", "A 5, B 4, C 9); at the ceiling"), True, "in their order"),
        ("the /loop template lets the managed region's hard stop be justified", _edit(LOOP, "is a hard stop naming the\n  principle (`BLOCKED: constitution principle <id>: <why>`) and that feature is not done;", "may be justified in the plan;"), True, "bullet of the /loop template"),
        ("the /loop template makes a hand-written principle an owner-only stop", _edit(LOOP, "is not a decision only the project owner could make: the run goes on, and the plan's", "is a decision only the project owner could make: the feature stops, and the plan's"), True, "bullet of the /loop template"),
        ("the /loop template gains a second plan-constitution bullet", _edit(LOOP, "- `analyze-remediation` \u2014 not run.\n", "- `analyze-remediation` \u2014 not run.\n- `plan-constitution` \u2014 any violation may be justified.\n"), True, "bullet of the /loop template"),
    ]


if __name__ == "__main__":  # print the pin table for the working tree: paste it over SECTION_PINS after a deliberate edit of a text
    here = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
    print("SECTION_PINS = {")
    for rel in (CYCLE, VERIFIER):
        with open(os.path.join(here, *rel.split("/")), encoding="utf-8") as fh:
            print("    %r: {" % rel)
            for head, digest in section_hashes(fh.read()).items():
                print("        %r: %r," % (head, digest))
            print("    },")
    print("}")
    with open(os.path.join(here, *LOOP.split("/")), encoding="utf-8") as fh:
        for bullet in loop_bullets(fh.read()):
            print("LOOP_BULLET_PIN = %r" % hashlib.sha256(bullet.encode("utf-8")).hexdigest())
