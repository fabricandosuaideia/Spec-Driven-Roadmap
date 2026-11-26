# Layer: maintainer
"""Residue check: no retired name in the files this lane owns.

    residue.py <group> [FILE ...]     prints the matching lines and exits 1, or prints `residue-free` and exits 0.
    residue.py --selftest

Groups: `scripts` (the owned scripts and the two plug-ins), `references` (the four owned reference files, with an extra
pattern per file), `payload` (the two installers and the option-A block of each README) and `data` (the two JSON tables and the
fixture tools of this folder). With FILE arguments only those files are scanned, and each must belong to the group, so a step can
prove what it touched before the rest of the group has been rewritten. A file of the group that does not exist is a failure
(exit 1), never a skip; an unknown group is exit 2.

This file holds no name. Its list, its whole-word entry and its per-file patterns are keys of the local list of retired names
(scripts/invariants/_vocab.py is the loader). The tree judged is the working directory's. Without the list a group is NOT RUN (one
line, exit 0; in a release exit 1); a broken list is exit 2. The selftest runs its cases on a synthetic list of invented tokens in
every clone, and on the local list where there is one (else each such case is a NOT RUN line, counted before the unchanged last line).
"""

import contextlib
import io
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))


def loader():
    """scripts/invariants/_vocab.py of this repository, by path."""
    import importlib.util
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("sdr_residue_vocab", os.path.join(ROOT, "scripts", "invariants", "_vocab.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _flex(word):
    return "".join("[-_]" if c in "-_" else re.escape(c) for c in word)


class Residue(object):
    """The patterns of one list: PATTERN (the entries, a hyphen and an underscore alike, any case), WHOLE (whole words, their own case)
    and EXTRA (one more pattern for a file of that basename)."""

    def __init__(self, vocab):
        self.WORDS = tuple(vocab.list("residue"))
        self.PATTERN = re.compile(r"(?<![A-Za-z0-9_])(?:%s)(?![A-Za-z0-9_])" % "|".join(_flex(w) for w in self.WORDS) +
                                  r"|(?<![A-Za-z0-9_])%s(?![A-Za-z])" % re.escape(self.WORDS[0]), re.I)
        self.WHOLE = tuple(re.compile(r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])" % re.escape(w)) for w in vocab.list("capitalised"))
        self.EXTRA = {name: re.compile(p) for name, p in vocab.pattern("residueExtra").items()}

    def scan_lines(self, rel, lines):
        hits = []
        extra = self.EXTRA.get(os.path.basename(rel))
        for n, ln in enumerate(lines, 1):
            if self.PATTERN.search(ln) or any(w.search(ln) for w in self.WHOLE) or (extra and extra.search(ln)):
                hits.append((n, ln))
        return hits


SCRIPTS = ["scripts/roadmap-pipeline.js", "scripts/manager-pipeline.js", "scripts/plan-pipeline.py", "scripts/write-agents.py",
           "scripts/check-pipeline.mjs", "scripts/status-block.py", "scripts/convert-to-multi.py", "scripts/check-roadmap.py",
           "scripts/check-conversion-guards.py", "scripts/check-installers.py", "scripts/invariants/protected_clauses.py",
           "scripts/invariants/readme_prompt.py", "scripts/invariants/installer_text.py", "scripts/invariants/ref_calls.py", "scripts/invariants/approved_text.py"]
REFERENCES = ["references/seed-phase.md", "references/loop.md", "references/handover-prompt.md", "references/manager-mode.md"]
PAYLOAD = ["install.sh", "install.ps1", "README.md", "README.es.md", "README.pt-BR.md"]
# the lane's data files and its own fixture tools: a case name, a file name or a clause that holds a retired name or an old seed or loop file name
DATA = ["scripts/fixtures/pipeline/required-cases.json", "scripts/fixtures/pipeline/protected-clauses.json",
        "scripts/fixtures/pipeline/plants.py", "scripts/fixtures/pipeline/require_cases.py", "scripts/fixtures/pipeline/cli_calls.py", "scripts/fixtures/pipeline/js_calls.py",
        "scripts/fixtures/pipeline/residue.py"]
GROUPS = {"scripts": SCRIPTS, "references": REFERENCES, "payload": PAYLOAD, "data": DATA}


def option_a_block(text):
    """The lines inside the fenced block that follows the line beginning `- **A ` (a README's option-A prompt)."""
    lines = text.split("\n")
    out, state = [], 0
    for ln in lines:
        if state == 0 and ln.startswith("- **A "):
            state = 1
        elif state == 1 and ln.lstrip().startswith("```"):
            state = 2
        elif state == 2:
            if ln.lstrip().startswith("```"):
                break
            out.append(ln)
    return out


def scan(res, root, group, files):
    """(problems, hits): a missing or unreadable file is a problem; hits are (rel, line number, text)."""
    problems, hits = [], []
    for rel in files:
        path = os.path.join(root, rel)
        try:
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
        except OSError as exc:
            problems.append("%s: cannot be read (%s)" % (rel, exc.strerror))
            continue
        if group == "payload" and rel.startswith("README"):
            block = option_a_block(text)
            if not block:
                problems.append("%s: no option-A block found" % rel)
                continue
            lines = block
        else:
            lines = text.split("\n")
        hits += [(rel, n, ln) for n, ln in res.scan_lines(rel, lines)]
    return problems, hits


def usage_problem(group, files):
    """What is wrong with the arguments (exit 2), or ''."""
    if group not in GROUPS:
        return "residue: unknown group %r (known: %s)" % (group, ", ".join(sorted(GROUPS)))
    for f in files:
        if f not in GROUPS[group]:
            return "residue: %s does not belong to group %s" % (f, group)
    return ""


def run(res, root, group, files):
    bad = usage_problem(group, files)
    if bad:
        print(bad, file=sys.stderr)
        return 2
    if not (files or GROUPS[group]):
        print("MISSING group %s names no file: an empty group is not a pass" % group)
        return 1
    problems, hits = scan(res, root, group, files or GROUPS[group])
    for p in problems:
        print("MISSING " + p)
    for rel, n, ln in hits:
        print("%s:%d: %s" % (rel, n, ln.strip()[:200]))
    if problems or hits:
        return 1
    print("residue-free")
    return 0


def quiet(res, root, group, files):
    """run(), with what it prints thrown away: a selftest never prints a line that holds a planted name."""
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return run(res, root, group, files)


def list_cases(vocab):
    """[(name, callable -> bool)]: the cases that judge one list's patterns. Every string is built from the list it is given."""
    res = Residue(vocab)
    c = vocab.components
    old = "%s-spec-%s" % (c["k0"], c["k15"])
    flag, folder, seed, capital = vocab.name("oldFlag"), vocab.name("oldFolder"), vocab.name("oldSeedStem"), vocab.list("capitalised")[0]
    alike = "a %sler and %s_config" % (flag.lstrip("-")[:4], vocab.list("residue")[10].split("_")[0])

    def groups():
        out = []
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "scripts", "invariants"))
            for rel in SCRIPTS:
                with open(os.path.join(d, rel), "w", encoding="utf-8") as fh:
                    fh.write("clean\n")
            out.append(quiet(res, d, "scripts", []) == 0)
            with open(os.path.join(d, "scripts/status-block.py"), "w", encoding="utf-8") as fh:
                fh.write("x = '%s'\n" % old)
            out.append(quiet(res, d, "scripts", []) == 1)
            out.append(quiet(res, d, "scripts", ["scripts/write-agents.py"]) == 0)
            os.remove(os.path.join(d, "scripts/write-agents.py"))
            out.append(quiet(res, d, "scripts", ["scripts/write-agents.py"]) == 1)
            out.append(quiet(res, d, "scripts", ["scripts/nowhere.py"]) == 2)
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "scripts", "fixtures", "pipeline"))

            def data(first, second="{}\n"):
                for rel in DATA:
                    with open(os.path.join(d, rel), "w", encoding="utf-8") as fh:
                        fh.write("{}\n")
                with open(os.path.join(d, DATA[0]), "w", encoding="utf-8") as fh:
                    fh.write(first)
                with open(os.path.join(d, DATA[1]), "w", encoding="utf-8") as fh:
                    fh.write(second)
                return quiet(res, d, "data", [])
            out.append(data('{"cases": ["the %s case"]}\n' % old) == 1)
            out.append(data('{"cases": ["see %s"]}\n' % ("loop-" + old + ".md")) == 1)
            out.append(data('{"cases": ["see %s.md"]}\n' % seed) == 1)
            out.append(data("{}\n", '{"entries": ["%s.md"]}\n' % seed) == 1 and data('{"cases": ["a clean case name"]}\n') == 0)
        return out
    cache = []

    def group(i):
        if not cache:
            cache.append(groups())
        return cache[0][i]
    return [
        ("a removed word is found", lambda: bool(res.PATTERN.search("the " + old + " skill"))),
        ("a dot-led word is found after a backtick", lambda: bool(res.PATTERN.search("`" + folder + "/x`"))),
        ("a legitimate longer word is not found", lambda: not res.PATTERN.search(alike)),
        ("the discussion step is a whole word", lambda: bool(res.WHOLE[0].search("goes to " + capital)) and not res.WHOLE[0].search(capital.lower() + "ed")),
        ("a clean group is residue-free", lambda: group(0)),
        ("a planted word fails the group", lambda: group(1)),
        ("FILE arguments scan only those files", lambda: group(2)),
        ("a missing file of the group fails, it is never a skip", lambda: group(3)),
        ("a file outside the group is refused (exit 2)", lambda: group(4)),
        ("a removed word in clear in required-cases.json fails the data group", lambda: group(5)),
        ("an old loop file name in clear fails it too", lambda: group(6)),
        ("and so does the old seed file name", lambda: group(7)),
        ("the old seed file name in clear is found in protected-clauses.json as well", lambda: group(8)),
    ]


def selftest():
    failed = 0

    def expect(name, cond):
        nonlocal failed
        print(("  ok   " if cond else "  FAIL ") + name)
        failed += 0 if cond else 1

    L = loader()
    suite = L.Suite()
    local = suite.vocab
    for name, case in list_cases(local) if local is not None else [(n, None) for n, _c in list_cases(L.synthetic())]:
        if case is None:
            suite.need(name)
        else:
            expect(name, case())
    for name, case in list_cases(L.synthetic()):
        expect("[synthetic] " + name, case())
    GROUPS["zz-empty"] = []
    try:
        expect("a group that names no file is a failure, never a pass", quiet(Residue(L.synthetic()), os.getcwd(), "zz-empty", []) == 1)
    finally:
        del GROUPS["zz-empty"]
    expect("the data group names every fixture tool and both tables, and each exists", all(os.path.isfile(os.path.join(ROOT, f)) for f in DATA)
           and {os.path.basename(f) for f in DATA} == {"required-cases.json", "protected-clauses.json", "plants.py", "require_cases.py", "cli_calls.py", "js_calls.py", "residue.py"})
    expect("the option-A block is only the fenced block after the A line", option_a_block("x\n- **A -- y**\n```\nin\n```\nout\n") == ["in"])
    refused = suite.close()
    print("\n%d failed" % failed)
    return 1 if failed or refused else 0


def main(argv):
    if argv[:1] == ["--selftest"]:
        return selftest()
    if not argv:
        print("usage: residue.py <group> [FILE ...] | --selftest", file=sys.stderr)
        return 2
    bad = usage_problem(argv[0], argv[1:])
    if bad:
        print(bad, file=sys.stderr)
        return 2
    L = loader()
    try:
        vocab = L.load(os.getcwd())
    except L.Absent:
        print(L.not_run_line("residue %s" % argv[0]))
        if L.release():
            print("refused: %s" % L.RELEASE_SENTENCE)
            return 1
        return 0
    except L.Broken as exc:
        print("residue: cannot judge: the local vocabulary could not be judged: %s" % exc, file=sys.stderr)
        return 2
    return run(Residue(vocab), os.getcwd(), argv[0], argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
