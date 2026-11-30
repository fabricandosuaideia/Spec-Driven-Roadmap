# Layer: maintainer
"""The protected clauses of the pipeline prompts and of the loop and handover templates are byte for byte what 3.51.0 shipped.

CLAUDE.md lists the texts that are never touched without saying so. This plug-in holds them as data
(scripts/fixtures/pipeline/protected-clauses.json: id, file, text, sha256), requires each `sha256` to be the SHA-256 of its `text`
(the freeze: a text cannot change unless its hash is changed with it, in the same commit), finds each text exactly once in the file it
lives in, and requires every `PROTECTED:` / `protected:` marker in the code and the templates to be in the JSON and every id of the
JSON to have a marker (both directions). One entry has a slot, `old-behaviour`: the path words inside it are the one approved
change; the plug-in prints which value the file holds and `--final` fails unless it is the approved one (the slot holds that one value
today, so `--final` now asks nothing the plain run does not: it stays for the release gate, which calls it).

The seal. The three things above agree with each other when a clause is changed in its file, in the table's `text` and in the table's
`sha256` alike: the table alone cannot tell a forgery made with care from the approved text. So this file holds one constant, SEAL: the
SHA-256 of every entry of the table without its `text` (its id, file, sha256 and slot), and a check compares it. What the seal gives: a
protected clause, its hash or its slot cannot be changed, added or removed without a change of THIS file too, in the same commit, so the
change is deliberate and stands in the diff of two files, one of them a checker the pre-commit hook runs the whole self-test for. What it
does not give: it does not know whether a change was approved, and whoever edits the table can edit the constant; a person reading the
diff still has to refuse a change of a protected clause that the owner did not approve. To re-seal on purpose, after the owner approved
the change: `python3 scripts/invariants/protected_clauses.py --seal` prints the value to put in SEAL (it writes nothing).

Run alone (the exit commands do): `python3 scripts/invariants/protected_clauses.py [--root R] [--final | --seal]`.
The JSON itself may hold no retired name: that check reads the residue tool's patterns from the local list of retired names (the
checker's `ctx.vocab`) and is NOT RUN without it; alone (`--final`, `--seal`), the same item is one NOT RUN line and a count line before the
unchanged last line, and a refusal in a release.
"""

import hashlib
import importlib.util
import json
import os
import re
import sys

COPY = ("scripts/fixtures/pipeline", "scripts/roadmap-pipeline.js", "references")

JSON_REL = "scripts/fixtures/pipeline/protected-clauses.json"
RESIDUE_REL = "scripts/fixtures/pipeline/residue.py"
JS_MARK = re.compile(r"^// PROTECTED: ([a-z0-9-]+)\s*$", re.M)
MD_MARK = re.compile(r"^<!-- protected: ([a-z0-9-]+) -->\s*$", re.M)
# The seal of the table (see the docstring): what `--seal` prints for the approved table. Changed only on purpose, with the owner's approval of
# the change to a protected clause, in the commit that changes the table.
SEAL = "ae65ccc0fa88eac2d3c8ed1ea8e680e7be962d64cd78b6d4d5fbb9dbabe39b65"
CLEAR = "protected clauses: the table holds no removed word in clear"


def read(root, rel):
    with open(os.path.join(root, rel), encoding="utf-8", newline="") as fh:
        return fh.read()


def load_json(root):
    return json.loads(read(root, JSON_REL))


def loader(root):
    """scripts/invariants/_vocab.py of `root` (this file's own neighbour when the tree has none), by path."""
    path = os.path.join(root, "scripts", "invariants", "_vocab.py")
    if not os.path.isfile(path):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_vocab.py")
    spec = importlib.util.spec_from_file_location("sdr_clauses_vocab", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def residue_module(root):
    spec = importlib.util.spec_from_file_location("sdr_residue", os.path.join(root, RESIDUE_REL))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def all_strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from all_strings(k)
            yield from all_strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from all_strings(v)


def slot_values(entry):
    slot = entry.get("slot")
    return dict(slot["values"]) if slot else {}


def expected_texts(entry):
    """[(label, text)] the file may hold for this entry: one text, or one per accepted slot value."""
    slot = entry.get("slot")
    if not slot:
        return [("", entry["text"])]
    return [(k, entry["text"].replace(slot["token"], v)) for k, v in sorted(slot_values(entry).items())]


def first_difference(want, text):
    """A short description of where the file stops agreeing with the nearest start of the wanted text."""
    head = want[:40]
    at = text.find(head)
    if at < 0:
        return "the text does not start anywhere: %r..." % head
    a = text[at:]
    n = 0
    while n < len(want) and n < len(a) and want[n] == a[n]:
        n += 1
    return "differs at character %d of the clause: wanted %r, found %r" % (n, want[n:n + 40], a[n:n + 40])


def seal_of(entries):
    """The seal of the table: the SHA-256 of every entry without its `text` (id, file, sha256, slot and any other field), sorted by id,
    written as canonical JSON. A text is not read here: its own sha256 is, and the freeze check holds the two together."""
    rows = sorted(({k: v for k, v in e.items() if k != "text"} for e in entries), key=lambda r: str(r.get("id")))
    return hashlib.sha256(json.dumps(rows, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")).hexdigest()


def analyse(root, final=False, vocab=None):
    """([(check name, ok, detail)], identical, total, notes). A file that cannot be read is a failed check, never a skip. `vocab` is the local
    list of retired names: with None the clear-word check is not among the checks returned (the caller says it did not run)."""
    checks, notes = [], []
    try:
        data = load_json(root)
        entries = data["entries"]
    except (OSError, ValueError, KeyError) as exc:
        return [("protected clauses: the table is readable", False, "%s: %s" % (JSON_REL, exc))], 0, 0, notes
    # 1. the clear-word rule on the JSON itself
    if vocab is not None:
        try:
            pattern = residue_module(root).Residue(vocab).PATTERN
            clear = ["a string of %d characters" % len(s) for s in all_strings(data) if pattern.search(s)]
        except (OSError, ImportError, SyntaxError, AttributeError) as exc:
            clear = ["the residue tool could not be loaded: %s" % exc]
        checks.append((CLEAR, not clear, "; ".join(clear[:3])))
    # 2. every text, exactly once, in its file
    cache, identical, bad = {}, 0, []
    for e in entries:
        file = e["file"]
        try:
            if file not in cache:
                cache[file] = read(root, file)
        except OSError as exc:
            bad.append("%s: %s cannot be read (%s)" % (e["id"], file, exc.strerror))
            continue
        text, held = cache[file], []
        for label, want in expected_texts(e):
            n = text.count(want)
            if n == 1:
                held.append(label or "-")
            elif n > 1:
                bad.append("%s: found %d times in %s" % (e["id"], n, file))
                held = None
                break
        if held is None:
            continue
        if not held:
            bad.append("%s: %s" % (e["id"], first_difference(expected_texts(e)[0][1], text)))
            continue
        identical += 1
        if e.get("slot"):
            notes.append("%s holds the %s value" % (e["id"], held[0]))
            if final and held[0] != "approved":
                bad.append("%s: --final needs the approved value, the file holds %s" % (e["id"], held[0]))
                identical -= 1
    checks.append(("protected clauses: every text is in its file exactly once, byte for byte", not bad, "; ".join(bad[:4])))
    # 2b. the freeze: every sha256 is the SHA-256 of its text (a text edited in the table and in its file alike is seen here, and only here)
    thawed = []
    for e in entries:
        now = hashlib.sha256(e["text"].encode("utf-8")).hexdigest()
        if now != e.get("sha256"):
            thawed.append("%s: the text hashes to %s, the table says %s" % (e["id"], now, e.get("sha256")))
    checks.append(("protected clauses: every sha256 is the SHA-256 of its text (the freeze)", not thawed, "; ".join(thawed[:4])))
    # 2c. the seal: the ids, files, sha256 values and slots are the ones this file was sealed on (a clause forged alike in its file, its text and its hash is seen here, and only here)
    now = seal_of(entries)
    checks.append(("protected clauses: the table is the sealed one (every id, file, sha256 and slot)", now == SEAL,
                   "the table's seal is %s, SEAL in scripts/invariants/protected_clauses.py is %s: a protected clause, its hash or its slot was changed, added or removed. "
                   "A protected clause is never changed without the owner's approval; if he approved this change, re-seal on purpose: "
                   "`python3 scripts/invariants/protected_clauses.py --seal` prints the value to put in SEAL, in the same commit" % (now, SEAL)))
    # 3. markers, both directions
    ids = {e["id"] for e in entries}
    marked, mark_problem = set(), []
    for rel in sorted({e["file"] for e in entries}):
        try:
            text = read(root, rel)
        except OSError:
            continue  # an unreadable file was already a failed check above; its ids have no marker and are reported below
        found = set((JS_MARK if rel.endswith(".js") else MD_MARK).findall(text))
        marked |= found
        mark_problem += ["%s names %s, which is not in the table" % (rel, i) for i in sorted(found - ids)]
    mark_problem += ["%s has no marker" % i for i in sorted(ids - marked)]
    checks.append(("protected clauses: every marker is in the table and every id has a marker", not mark_problem, "; ".join(mark_problem[:4])))
    return checks, identical, len(entries), notes


def run(ctx):
    vocab = ctx.vocab(CLEAR)
    checks, _identical, _total, _notes = analyse(ctx.root, vocab=vocab)
    for name, ok, detail in checks:
        ctx.check(name, ok, detail)


def _edit(rel, old, new):
    def go(w):
        p = os.path.join(w, rel)
        with open(p, encoding="utf-8", newline="") as fh:
            text = fh.read()
        assert text.count(old) == 1, "plant anchor: %r found %d times in %s" % (old[:50], text.count(old), rel)
        with open(p, "w", encoding="utf-8", newline="") as fh:
            fh.write(text.replace(old, new))
    return go


def plants(ctx):
    data = load_json(ctx.root)
    by_id = {e["id"]: e for e in data["entries"]}
    each = "every text is in its file"
    repair = by_id["repair-tests"]["text"]
    forgery = by_id["loop-forgery"]
    option_c = by_id["option-c-prompt"]["text"]
    old_b = by_id["old-behaviour"]
    slot = old_b["slot"]
    held_value = None
    try:
        js = read(ctx.root, "scripts/roadmap-pipeline.js")
        for k, v in slot_values(old_b).items():
            if old_b["text"].replace(slot["token"], v) in js:
                held_value = v
    except OSError:
        pass

    def rewrite_table(change):
        def go(w):
            p = os.path.join(w, JSON_REL)
            with open(p, encoding="utf-8") as fh:
                d = json.load(fh)
            change({e["id"]: e for e in d["entries"]})
            with open(p, "w", encoding="utf-8") as fh:
                json.dump(d, fh, indent=1, ensure_ascii=False)
        return go

    def clear_slot_value(vocab):
        """A retired path word written in clear into the slot of old-behaviour (built from the list: NOT RUN without it)."""
        return rewrite_table(lambda by: by["old-behaviour"]["slot"]["values"].update({"3.51.0": vocab.name("oldFolder")}))

    reworded = repair.replace("never add a retry", "never add retry", 1)

    def reword_in_both(w):
        """The same one-word change in the table's text and in the file: the text is still in its file exactly once, only the freeze sees it."""
        _edit("scripts/roadmap-pipeline.js", repair, reworded)(w)
        rewrite_table(lambda by: by["repair-tests"].update(text=reworded))(w)

    def forge_clause(w):
        """The consistent forgery: one word removed in the file, in the table's text, and the table's sha256 recomputed. Only the seal sees it."""
        _edit("scripts/roadmap-pipeline.js", repair, reworded)(w)
        rewrite_table(lambda by: by["repair-tests"].update(text=reworded, sha256=hashlib.sha256(reworded.encode("utf-8")).hexdigest()))(w)

    def forge_slot(w):
        """The value the file holds in the slot, changed in the file and in the table alike. Only the seal sees it."""
        forged = "specs and the rest"

        def change(by):
            values = by["old-behaviour"]["slot"]["values"]
            keys = [k for k, v in values.items() if v == held_value]
            assert len(keys) == 1, "plant anchor: the held slot value is not one value of the table"
            values[keys[0]] = forged
        _edit("scripts/roadmap-pipeline.js", old_b["text"].replace(slot["token"], held_value), old_b["text"].replace(slot["token"], forged))(w)
        rewrite_table(change)(w)

    sealed = "the sealed one"
    out = [
        ("delete one word of REPAIR_TESTS (P-PD-1)", _edit("scripts/roadmap-pipeline.js", repair, repair.replace("never add a retry", "never add retry", 1)), True, each),
        ("alter one word of the forgery clause (P-PD-36)", _edit(forgery["file"], forgery["text"], forgery["text"].replace("violated", "violted", 1)), True, each),
        ("alter the option C prompt (P-PD-40)", _edit("references/handover-prompt.md", option_c, option_c.replace("Run the roadmap pipeline", "Run the roadmap pipelines", 1)), True, each),
        ctx.vocab_plant("a removed path word written in clear into the JSON (P-PD-54)", clear_slot_value, True, "holds no removed word"),
        ("one word changed in a text of the table and in its file alike (the sha256 is what sees it)", reword_in_both, True, "every sha256"),
        ("the consistent forgery of one clause: its file, its text and its sha256 changed alike (the seal is what sees it)", forge_clause, True, sealed),
    ]
    if held_value is not None:
        out.append(("the OLD_BEHAVIOUR slot holds a value that is not accepted (P-PD-42)",
                    _edit("scripts/roadmap-pipeline.js", old_b["text"].replace(slot["token"], held_value), old_b["text"].replace(slot["token"], "specs and the rest")), True, each))
        out.append(("the slot value the file holds changed in the file and in the table alike (the seal is what sees it)", forge_slot, True, sealed))
        out.append(("a marker with no table entry", _edit("scripts/roadmap-pipeline.js", "// PROTECTED: revoked-rule", "// PROTECTED: revoked-rule\n// PROTECTED: not-in-the-table"), True, "every marker"))
    return out


def main(argv):
    root = os.getcwd()
    final = "--final" in argv
    unknown = [a for i, a in enumerate(argv) if a not in ("--final", "--seal", "--root") and not (i and argv[i - 1] == "--root")]
    if unknown or argv[-1:] == ["--root"] or (final and "--seal" in argv):  # an option this tool does not have is never ignored: a run that was asked for something else is not a pass
        print("usage: protected_clauses.py [--root R] [--final | --seal]%s" % ("; unknown: " + " ".join(unknown) if unknown else ""), file=sys.stderr)
        return 2
    if "--root" in argv:
        root = argv[argv.index("--root") + 1]
    if "--seal" in argv:  # the value SEAL must hold for the table as it is; nothing is judged and nothing is written
        try:
            print(seal_of(load_json(root)["entries"]))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            print("protected_clauses: cannot read the table: %s" % exc, file=sys.stderr)
            return 2
        return 0
    suite = loader(root).Suite(root)   # the tree this run was given decides which list is read (the variable first)
    try:
        vocab = suite.need(CLEAR)
    except Exception as exc:  # noqa: BLE001 - the loader's Broken: the list could not be judged, so neither can the table
        print("protected_clauses: cannot judge: the local vocabulary could not be judged: %s" % exc, file=sys.stderr)
        return 2
    checks, identical, total, notes = analyse(root, final, vocab)
    for n in notes:
        print("  note: " + n)
    for name, ok, detail in checks:
        if not ok:
            print("  FAIL %s: %s" % (name, detail))
    refused = suite.close()
    print("protected clauses: %d of %d identical, %d changed" % (identical, total, total - identical))
    return 0 if all(ok for _n, ok, _d in checks) and identical == total and total and not refused else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
