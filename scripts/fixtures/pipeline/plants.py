# Layer: maintainer
"""The planted-defect runner: every script-check row of the lane's planted-defect table is a mutated copy the named check must fail on.

    plants.py                run every plant (the fast ones) and print `plants: N of N killed`; exit 1 on a survivor
    plants.py --full         also the rows whose named check is a whole suite (check-installers.py, the node suite, bench-workers' selftest): minutes each
    plants.py --selftest     the runner's own plants: a survivor must fail the run, a missing anchor and a broken control too

The WINDOWS_ONLY rows mutate a native-Windows branch, dead on POSIX: they join the table only on native Windows.

Each plant works in its own copy of the repository (the working tree minus .git, .scratch and caches), edits ONE file of that copy,
runs the named check there, and must see it fail: a non-zero exit, and, when the row names a self-test case, that case no longer
reported ok. A plant is KILLED only then. A plant whose anchor text is not found exactly once, whose check timed out, or whose check
fails on the UNMUTATED copy (the control, run once per distinct check) is not killed: a check that is red before the mutation proves
nothing. The JS rows are not here: they are the mutant table of `check-pipeline.mjs`, which `require_cases.py check-pipeline` reports.

A plant that restores a retired name builds it from the local list of them (scripts/invariants/_vocab.py; this file holds none): its mutation is a
`Needs` row. On a machine without the list such a row is NOT RUN (`  NOT RUN (no local vocabulary): <id>`), the last line ends with
`, K not run (no local vocabulary)` and the run is green; in a release (SDR_RELEASE=1) it is refused. With the list, a control whose output holds a
NOT RUN line is a red control: a copy judged without the file this run holds. The list's path reaches every copy through the environment; the file
itself is never copied (a copy holds no `.git`, directory or file).
Nothing is ever mutated in the real tree, and no path outside the copy is an argument to anything.
"""

import concurrent.futures
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time


def _bounded():
    """The sibling bounded.py: a run killed at its bound takes its whole process group with it, not only the direct child."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("sdr_bounded", os.path.join(os.path.dirname(os.path.abspath(__file__)), "bounded.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


run_group = _bounded().run_group

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))

# sdrlib, loaded by path (this fixture is not one of its importers): the git isolation, and nothing else.
import importlib.util as _ilu
sys.dont_write_bytecode = True  # the library is loaded for its helper; no .pyc beside it
_sdrlib_spec = _ilu.spec_from_file_location("sdrlib", os.path.join(HERE, "..", "..", "sdrlib.py"))
try:
    sdrlib = _ilu.module_from_spec(_sdrlib_spec)
    _sdrlib_spec.loader.exec_module(sdrlib)
except Exception as _exc:  # a missing or broken library is "could not run" (exit 2), never a traceback with the exit 1 that elsewhere means a finding
    sys.stderr.write("cannot import sdrlib: %s\n" % _exc)
    sys.exit(2)
SKIP_DIRS = {".git", ".scratch", "__pycache__", "node_modules"}
TIMEOUT_S = 420
LONG_S = 1500  # a whole suite (check-installers.py, the node suite behind require_cases.py check-pipeline) under the load of a shared machine
WORKERS = 4
RED_TAIL = (12, 2000)   # a red control's output shown: its last lines, and at most this many characters of them
RED_FIRST = (5, 300)    # and its first FAIL lines (the first failure usually names the cause; a later one may be its consequence), each cut here


def loader():
    """scripts/invariants/_vocab.py of this repository, by path."""
    spec = importlib.util.spec_from_file_location("sdr_plants_vocab", os.path.join(ROOT, "scripts", "invariants", "_vocab.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


NOT_RUN = "NOT RUN (no local vocabulary)"      # the loader's two fixed texts (main() refuses a loader that says otherwise)
RELEASE_SENTENCE = "a release is never cut by a scanner that did not run"
VOCAB = None       # the local list of retired names for this run (main() sets it): what a `Needs` row is built from
STATE = "absent"   # present or absent


class Needs(object):
    """A mutation that restores a retired name: `build(vocabulary)` returns the mutation. Without the list the row is NOT RUN."""

    def __init__(self, build):
        self.build = build


# --- the mutations -------------------------------------------------------------------------------------------------------------

class Anchor(Exception):
    """The text a plant mutates is not where the table says: the plant is not a plant."""


def sub(old, new, count=1):
    """Replace `old` by `new`, which must occur exactly `count` times (any number of at least one when count is None)."""
    def mutate(text, tree=None):
        found = text.count(old)
        if found == 0 or (count is not None and found != count):
            raise Anchor("expected %s occurrence(s) of %r, found %d" % ("1+" if count is None else count, old[:70], found))
        return text.replace(old, new)
    return mutate


def after_marker(marker, old, new):
    """Replace the first `old` on the two lines that follow `marker` (a protected clause sits right under its marker)."""
    def mutate(text, tree=None):
        i = text.find(marker)
        if i < 0:
            raise Anchor("marker %r not found" % marker)
        j = text.find("\n", text.find("\n", i) + 1)
        seg = text[i:j if j > 0 else len(text)]
        if old not in seg:
            raise Anchor("%r not found right after %r" % (old[:60], marker))
        return text[:i] + seg.replace(old, new, 1) + text[i + len(seg):]
    return mutate


def append(extra):
    return lambda text, tree=None: text + extra


def readme_block_word(text, tree=None):
    """One word of the option-A block that follows the line beginning `- **A `."""
    i = text.find("\n- **A ")
    j = text.find("Build the feature", i) if i >= 0 else -1
    if j < 0:
        raise Anchor("no option-A block")
    return text[:j] + "Build the features" + text[j + len("Build the feature"):]


def drop_scenario(text, tree):
    """check-pipeline.mjs: the first scenario name required by required-cases.json is no longer that name."""
    with open(os.path.join(tree, "scripts/fixtures/pipeline/required-cases.json"), encoding="utf-8") as fh:
        names = json.load(fh)["check-pipeline"]["cases"]
    for n in names:
        if text.count(n) >= 1:
            return text.replace(n, n + " (renamed)", 1)
    raise Anchor("no required scenario name found in check-pipeline.mjs")


def sdrlib_dropped(text, tree=None):
    return sub("'config-guard.py', 'sdrlib.py', ", "'config-guard.py', ")(text)


# --- the table: (id, file, mutation, check argv, named self-test case or None) ------------------------------------------------------

PY = "python3"
CC = [PY, "-B", "scripts/check-consistency.py"]
PC = [PY, "-B", "scripts/invariants/protected_clauses.py"]
PLAN = [PY, "-B", "scripts/plan-pipeline.py", "--selftest"]
SB = [PY, "-B", "scripts/status-block.py", "--selftest"]
CG = [PY, "-B", "scripts/config-guard.py", "--selftest"]
RB = [PY, "-B", "scripts/record-barrier.py", "--selftest"]
TP = [PY, "-B", "scripts/triage-probe.py", "--selftest"]
WA = [PY, "-B", "scripts/write-agents.py", "--selftest"]
RE = [PY, "-B", "scripts/check-release-entry.py", "--selftest"]
CLI = [PY, "-B", "scripts/fixtures/pipeline/cli_calls.py", "--selftest"]
FWD = "The same forgery"
NEXT8 = "`Next: Step 8 — ask the user how to build"

PLANTS = [
    ("P-PD-1", "scripts/roadmap-pipeline.js", sub("never raise a timeout, never add a retry", "never raise a timeout, never add retry"), PC, None),
    ("P-PD-2", "scripts/status-block.py",
     Needs(lambda v: sub('    ap.add_argument("--selftest", action="store_true")\n    args = ap.parse_args(argv)',
                         '    ap.add_argument("--selftest", action="store_true")\n    ap.add_argument("%s")\n    args = ap.parse_args(argv)' % v.name("oldFlag"))),
     CLI, None),
    ("P-PD-3", "scripts/status-block.py", sub("        print(NEXT_STEP_8)\n", "        pass\n"),
     [PY, "-B", "scripts/status-block.py", "--selftest"], "--body prints the Step 8 reminder"),
    ("P-PD-4", "scripts/check-roadmap.py", sub('DISCHARGE = "discharge: no code — answered open question"', 'DISCHARGE = "discharge: no code — answered open question (nothing to build)"'),
     [PY, "-B", "scripts/check-roadmap.py", "--selftest"], "a roadmap carrying only the short discharge literal passes"),
    ("P-PD-56", "scripts/check-roadmap.py", sub("    elif common_txt != common_md:", "    elif not detail and common_txt != common_md:"),
     [PY, "-B", "scripts/check-roadmap.py", "--selftest"], "a .txt that swaps two names of the roadmap fails with the order detail even when one entry is missing from it"),
    ("P-PD-58", "scripts/check-roadmap.py", sub('    common_txt = list(dict.fromkeys(n for n in txt if n in names))\n    common_md = list(dict.fromkeys(n for n in names if n in txt))\n'
                                               '    if not detail and txt != names:\n        detail.append("same names, different order — the .txt is the build order the seed walks")\n'
                                               '    elif common_txt != common_md:\n        i = next((k for k, (a, b) in enumerate(zip(common_txt, common_md)) if a != b), None)\n',
                                               '    common_txt = [n for n in txt if n in names]\n    common_md = [n for n in names if n in txt]\n'
                                               '    if not detail and txt != names:\n        detail.append("same names, different order — the .txt is the build order the seed walks")\n'
                                               '    elif common_txt != common_md:\n        i = next(k for k, (a, b) in enumerate(zip(common_txt, common_md)) if a != b)\n'),
     [PY, "-B", "scripts/check-roadmap.py", "--selftest"], "a .txt with a name listed twice and an entry missing fails with a report, never a crash"),
    ("P-PD-59", "scripts/check-roadmap.py", sub('    (ok if not bad else fail)(rm, TXT_DEPS, "\\n".join(bad))', '    (ok if not bad else fail)(rm, TXT_DEPS, "\\n".join(bad[:1]))'),
     [PY, "-B", "scripts/check-roadmap.py", "--selftest"], "a .txt that lists features before ones they depend on fails and names every such pair"),
    ("P-PD-60", "scripts/check-roadmap.py", sub("        if legible:\n            check_txt_deps(rm, feats, txt, sdrlib.rel_shown(tp, root))\n", ""),
     [PY, "-B", "scripts/check-roadmap.py", "--selftest"], "the command line prints the .txt dependency failure for a .txt that lists a feature before its dependency"),
    ("P-PD-61", "scripts/check-roadmap.py", sub("if d in last and last[d] > first[name] and", "if d in last and first[d] > first[name] and"),
     [PY, "-B", "scripts/check-roadmap.py", "--selftest"], "a dependency listed again above its dependent still fails the .txt dependency check"),
    ("P-PD-57", "scripts/check-roadmap.py", sub("SIZE_ACK = re.compile(r\"^size re-raised\\b[^\\n:]*:\\s*(?:single-section confirmed|switched to multi-section)\\b\", re.M | re.I)",
                                               "SIZE_ACK = re.compile(r\"^size re-raised\\b\", re.M | re.I)"),
     [PY, "-B", "scripts/check-roadmap.py", "--selftest"], "past the 3,000 mark a `not answered` size line still warns"),
    ("W43-CR-1", "scripts/check-roadmap.py", sub("    check_windows_names(root, all_feats, paths)  #", "    if sdrlib.WINDOWS:\n        check_windows_names(root, all_feats, paths)  #"),
     [PY, "-B", "scripts/check-roadmap.py", "--selftest"], "a feature named with a trailing dot or a reserved device name warns, never fails"),
    ("W43-CR-2", "scripts/check-roadmap.py", sub("sdrlib.win_name_problem_any(name)", "sdrlib.win_name_problem(name)"),
     [PY, "-B", "scripts/check-roadmap.py", "--selftest"], "a feature named with a trailing dot or a reserved device name warns, never fails"),
    ("P-PD-5", "scripts/convert-to-multi.py", Needs(lambda v: sub('    specs = os.path.join(root, "specs")', '    specs = os.path.join(root, "%s")' % v.name("oldFolder"))),
     [PY, "-B", "scripts/check-conversion-guards.py"], "W2  --dry-run says nothing started when specs/ is absent"),
    ("P-PD-6", "scripts/plan-pipeline.py", sub('    if rc == 0:\n        return "done", lines', '    if rc in (0, 2):\n        return "done", lines'), PLAN, None),
    ("P-PD-7", "scripts/plan-pipeline.py", sub('    if rc == 1 and refused and _read_rc(rc, out, err, "speckit-gate") == 1:', '    if rc == 1:'), PLAN, None),
    ("P-PD-8", "scripts/plan-pipeline.py", sub('    if not ok:\n        raise RuntimeError("Spec Kit is not ready here', '    if False:\n        raise RuntimeError("Spec Kit is not ready here'), PLAN, None),
    ("P-PD-9", "scripts/plan-pipeline.py", sub('    if rc != 0:\n        raise RuntimeError("the constitution\'s managed region could not', '    if rc not in (0, 2):\n        raise RuntimeError("the constitution\'s managed region could not'), PLAN, None),
    ("P-PD-10", "scripts/plan-pipeline.py", sub('    here = git(root, "branch", "--show-current")\n    if here == main_branch:', '    here = git(root, "branch", "--show-current")\n    if True:'),
     PLAN, "a root on a feature branch is refused with the checkout instruction, for one lane and for many"),
    ("P-PD-11", "scripts/plan-pipeline.py", sub('        code = sdrlib.b_paths(root, state["sha"], head)', '        code = git(root, "diff", "--name-only", state["sha"], head, "--", ".", ":!docs", ":!specs", ":!.specify", ":!.claude")'), PLAN, "a script under docs/ merged after the last green barrier is owed a barrier"),
    ("P-PD-55", "scripts/plan-pipeline.py", sub('    if head is None:  # #38: a main branch git cannot read is a failure, never "nothing owed" (lesson 6)\n        raise RuntimeError(', '    if head is None:  # #38: a main branch git cannot read is a failure, never "nothing owed" (lesson 6)\n        return None\n        raise RuntimeError('), PLAN, "a main branch git cannot read is refused, never read as nothing owed"),
    ("P-PD-62", "scripts/plan-pipeline.py", sub('"C": "medium"}, "prove": "medium",\n', '"C": "medium"}, "retry": "high", "prove": "medium",\n'), PLAN, "no default and nothing --init writes names a level above medium, at any role, tier or retry, manager.effort included"),
    ("P-PD-63", "scripts/plan-pipeline.py", sub('"review": "medium",\n               "merge"', '"review": "high",\n               "merge"'), PLAN, "no default and nothing --init writes names a level above medium, at any role, tier or retry, manager.effort included"),
    ("P-PD-64", "scripts/plan-pipeline.py", sub('"effort": {"decompose": "medium", "plan": "low", "final": "medium"}},\n}', '"effort": {"decompose": "xhigh", "plan": "low", "final": "medium"}},\n}'), PLAN, "no default and nothing --init writes names a level above medium, at any role, tier or retry, manager.effort included"),
    ("P-PD-65", "scripts/plan-pipeline.py", sub('        cfg = dict(DEFAULT_CONFIG, gate=detect_gate(root), mainBranch=detect_main(root))', '        cfg = dict(DEFAULT_CONFIG, gate=detect_gate(root), mainBranch=detect_main(root), effort=dict(DEFAULT_CONFIG["effort"], retry="high"))'), PLAN, "no default and nothing --init writes names a level above medium, at any role, tier or retry, manager.effort included"),
    ("P-PD-66", "scripts/plan-pipeline.py", sub('to medium and add \\"triage\\": \\"medium\\"; to keep', 'to medium and add \\"retry\\": \\"high\\" and \\"triage\\": \\"medium\\"; to keep'), PLAN, "the advice on that old block says that every default is medium and tells nobody to add a retry"),
    ("P-PD-67", "scripts/plan-pipeline.py", sub('if role == "triage" and isinstance(lv, dict):', 'if False:'), PLAN, "an effort.triage by tier is refused, naming effort.triage takes one level"),
    ("P-PD-68", "scripts/plan-pipeline.py", sub('if k in ef and ef[k] not in EFFORT_LEVELS:', 'if False:'), PLAN, "a manager.effort level that does not exist is refused, naming manager.effort.decompose takes"),
    ("P-PD-69", "scripts/plan-pipeline.py", sub('if k in ef and ef[k] not in EFFORT_LEVELS:', 'if ef.get(k) is not None and ef[k] not in EFFORT_LEVELS:'), PLAN, "a manager.effort level that is null is refused, naming manager.effort.plan takes"),
    ("P-PD-70", "scripts/plan-pipeline.py", sub('if ef and ef.get("triage") is None and mgr.get("autonomy") == "unblock":', 'if False:'), PLAN, "at level unblock an effort that names no triage is told once: triage and its checker run at high"),
    ("P-PD-71", "scripts/plan-pipeline.py", sub(' and mgr.get("autonomy") == "unblock":\n            WARNED', ':\n            WARNED'), PLAN, "an effort that names triage, an empty one, level decide and a project with no delegation are not told about triage"),
    ("P-PD-12", "scripts/plan-pipeline.py", sub('    rc, lines = hardware_check(root)\n    if rc == 0:\n        last =', '    rc, lines = hardware_check(root)\n    if rc in (0, 1):\n        last ='), PLAN, None),
    ("P-PD-13", "scripts/plan-pipeline.py", sub('    if cfg.get("gateExpect") is not None:\n        out += GF.expect_problems', '    if False:\n        out += GF.expect_problems'), PLAN, None),
    ("P-PD-14", "scripts/plan-pipeline.py", sub('        "hardware": cfg.get("hardware"), "noVerdict": no_verdict_policy(cfg),', '        "downstream": "x", "hardware": cfg.get("hardware"), "noVerdict": no_verdict_policy(cfg),'), PLAN, None),
    ("P-PD-36", "references/loop.md", sub("- **" + FWD, "- **" + FWD + "s"), PC, None),
    ("P-PD-37", "references/handover-prompt.md", append("\n/loop Implement the roadmap at x\n"), CC, None),
    ("P-PD-38", "references/seed-phase.md", sub("## Step 3 — Build", "## Step 4 — Build"), CC, None),
    ("P-PD-39", "references/seed-phase.md", sub(NEXT8, "`Then: Step 8 — ask the user how to build"), CC, None),
    ("P-PD-40", "references/handover-prompt.md", sub("Do not arm a monitor on its events", "Do arm a monitor on its events"), PC, None),
    ("P-PD-41", "references/handover-prompt.md", sub("`barrier`", "barrier", None), CC, None),
    ("P-PD-42", "scripts/roadmap-pipeline.js", after_marker("// PROTECTED: old-behaviour", "git -C ${d} rm -f", "git -C ${d} rm"), PC, None),
    ("P-PD-43", "install.ps1", sdrlib_dropped, CC, None),
    ("P-PD-44", "install.sh", Needs(lambda v: sub('echo "  python3: 3.11 or later"', 'echo "  python3: 3.11 or later (%s %s-%s install %s-spec-%s)"' % tuple(v.components[k] for k in ("k19", "k5", "k6", "k0", "k15")))),
     [PY, "-B", "scripts/fixtures/pipeline/residue.py", "payload"], None),
    ("P-PD-45", "README.es.md", readme_block_word, CC + ["--only", "readme_prompt"], None),
    ("P-PD-46", "references/handover-prompt.md", append("\n```\nBuild the feature `<target>` with GitHub Spec Kit.\n```\n"), CC + ["--only", "readme_prompt"], None),
    ("P-PD-47a", "scripts/fixtures/pipeline/require_cases.py", sub("        if (prefix + n) in lines:\n            present += 1", "        if True:\n            present += 1"),
     [PY, "-B", "scripts/fixtures/pipeline/require_cases.py", "--selftest"], "a required case missing is counted"),
    ("P-PD-47b", "scripts/fixtures/pipeline/require_cases.py", sub('    if not nonempty or not re.search(spec["final"], nonempty[-1]):', "    if False:"),
     [PY, "-B", "scripts/fixtures/pipeline/require_cases.py", "--selftest"], "a missing final 0 failed line is a failure"),
    ("P-PD-47c", "scripts/fixtures/pipeline/plants.py", sub('    if rc == 0:\n        return False, "the check still exits 0"', '    if False:\n        return False, "the check still exits 0"'),
     [PY, "-B", "scripts/fixtures/pipeline/plants.py", "--selftest"], None),
    ("P-PD-49a", "scripts/fixtures/pipeline/cli_calls.py", sub("|unrecognized arguments", ""),
     [PY, "-B", "scripts/fixtures/pipeline/cli_calls.py", "--selftest"], None),
    ("P-PD-49b", "scripts/fixtures/pipeline/cli_calls.py", sub("    if res.returncode == 2 and ARGPARSE.search", "    if False and ARGPARSE.search"),
     [PY, "-B", "scripts/fixtures/pipeline/cli_calls.py", "--selftest"], None),
    ("P-PD-50", "scripts/plan-pipeline.py", sub("    for key in GATE_RUN_KEYS:\n        # By what is written", "    for key in ():\n        # By what is written"), PLAN,
     "a pipeline.json that is not on the main branch, or whose gate differs there, is refused"),
    ("P-PD-51", "scripts/plan-pipeline.py", sub("    if hrc == 1 and not any(", "    if False and not any("), PLAN,
     "hardware that asks the owner refuses the launch and prints the probe's line"),
    ("P-PD-52", "CONTRIBUTING.md", sub("test-edit-guard.py", "test-edit-gard.py", None), CC, None),
    ("P17-1", "scripts/fixtures/pipeline/required-cases.json", Needs(lambda v: sub('"cases": [', '"cases": ["the %s-spec-%s case", ' % (v.components["k0"], v.components["k15"]), None)), [PY, "-B", "scripts/fixtures/pipeline/residue.py", "data"], None),
    ("P17-2", "scripts/fixtures/pipeline/protected-clauses.json", Needs(lambda v: sub('"entries": [', '"entries": ["%s.md", ' % v.name("oldSeedStem"))),
     [PY, "-B", "scripts/fixtures/pipeline/residue.py", "data"], None),
    ("P17-3", "scripts/fixtures/pipeline/residue.py", sub('"data": DATA}', '"data": []}'), [PY, "-B", "scripts/fixtures/pipeline/residue.py", "--selftest"], None),
    ("P17-4", "scripts/fixtures/pipeline/require_cases.py", sub("    return t if isinstance(t, int) and not isinstance(t, bool) and t >= TIMEOUT_S else TIMEOUT_S", "    return TIMEOUT_S"),
     [PY, "-B", "scripts/fixtures/pipeline/require_cases.py", "--selftest"], "a key's own timeout is its budget"),
    ("P17-5", "scripts/fixtures/pipeline/require_cases.py", sub("and t >= TIMEOUT_S else TIMEOUT_S", "else TIMEOUT_S"),
     [PY, "-B", "scripts/fixtures/pipeline/require_cases.py", "--selftest"], "a timeout below the default, a string or a boolean is ignored"),
    ("P17-6", "scripts/fixtures/pipeline/js_calls.py", sub("                if fl not in full and fl not in top:", "                if False:"),
     [PY, "-B", "scripts/fixtures/pipeline/js_calls.py", "--selftest"], None),
    ("P17-7", "scripts/roadmap-pipeline.js", sub("scripts/gate-facts.py compare --root ${where} --log ${GATE_LOG(where)}", "scripts/gate-facts.py compare --root ${where} --logg ${GATE_LOG(where)}"),
     [PY, "-B", "scripts/fixtures/pipeline/js_calls.py"], None),
    ("P17-8", "scripts/manager-pipeline.js", sub("scripts/speckit-gate.py status <name>", "scripts/speckit-gate.py statuz <name>"),
     [PY, "-B", "scripts/fixtures/pipeline/js_calls.py"], None),
    ("P19-1", "references/seed-phase.md", sub("**a. The gate.**", "**a. A gate.**"), CC, None),
    ("P19-2", "references/seed-phase.md", sub("speckit-seed.py preflight --root <PROJECT-ROOT> --fix-gitignore\n   ```", "speckit-seed.py preflight --root <PROJECT-ROOT>\n   ```"), CC, None),
    ("P19-3", "references/speckit-cycle.md", sub("3. **The gate.**", "3. **A gate.**"), CC, None),
    ("P19-4", "references/handover-prompt.md", sub("First do the one-time setup of section 2a of", "First do the one-time setup of section 2 of"), CC, None),
    ("P19-5", "scripts/status-block.py", sub("        if is_link(p):\n            return (", "        if False:\n            return ("), SB, "a symbolic link as the status file is refused (exit 1) for --body and --last-run"),
    ("P19-6", "scripts/status-block.py", sub('    for what, p in (("the status file", path), ("the history file", history)):', '    for what, p in (("the status file", path),):'), SB, "a symbolic link as the history file is refused for both writes"),
    ("P19-7", "scripts/status-block.py", sub("fd = open_no_follow(history, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o666)", "fd = os.open(history, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o666)"), SB, "a history link planted after the check is not written through"),
    ("P19-8", "scripts/status-block.py", sub("        if seen is not None and file_stamp(path) != seen:", "        if False:"), SB, "a file that changed after it was read is refused and keeps the edit"),
    ("P19-9", "scripts/status-block.py", sub("        try:\n            import fcntl\n        except ImportError:\n            return self", "        return self"), SB, "a second run while another holds the directory waits, then is refused with exit 2 and writes nothing"),
    ("P19-10", "scripts/status-block.py", sub("                    raise LockTimeout(", "                    raise OSError("), SB, None),
    ("P19-11", "scripts/status-block.py", sub("        print(\"status-block: %s\" % exc, file=sys.stderr)\n        return 2", "        print(\"status-block: %s\" % exc, file=sys.stderr)\n        return 1"), SB, "a second run while another holds the directory waits, then is refused with exit 2 and writes nothing"),
    ("P-PD-54", "scripts/fixtures/pipeline/protected-clauses.json", Needs(lambda v: sub('"approved": "specs, .specify"', '"approved": "specs, .specify",\n     "old": "%s"' % v.name("oldFolder"))), PC, None),
    ("K10-1", "scripts/convert-to-multi.py", append("\nimport sys\nsys.exit(0)\n"), [PY, "-B", "scripts/check-conversion-guards.py"], None),
    ("K10-2", "scripts/hooks/pre-commit", sub("    if [[ $guard_rc -ne 0 ]] || ! grep -qE '^[0-9]+ guards, 0 failed' <<<\"$guard_out\"; then", "    if [[ $guard_rc -ne 0 ]]; then"),
     [PY, "-B", "scripts/fixtures/pipeline/hook_guards.py"], "the hook refuses guards that exit 0 and print no verdict line"),
    # review of manager mode (R4): config-guard.py, and the minor items. Each row reverts ONE decision and names the self-test case that must stop being ok.
    ("R4-CG-1", "scripts/config-guard.py", sub('    refused = [c for c in found if not is_allowed(c[0], prefixes)]', '    refused = []'), CG, "a changed gate is exit 1, the key and both values named"),
    ("R4-CG-2", "scripts/config-guard.py", sub('    return 1 if refused else 0', '    return 0'), CG, "a changed gate is exit 1, the key and both values named"),
    ("R4-CG-3", "scripts/config-guard.py", sub('if (old is ABSENT) != (new is ABSENT) or (old is not ABSENT and written(old) != written(new)):', 'if old is not ABSENT and new is not ABSENT and written(old) != written(new):'), CG, "an added key is refused (old value absent)"),
    ("R4-CG-4", "scripts/config-guard.py", sub('written(old) != written(new)', 'old != new'), CG, "1 and 1.0 are different texts, so a change by what is written is a change"),
    ("R4-CG-5", "scripts/config-guard.py", sub('        if key in seen:\n            raise ValueError("the key %s is written twice', '        if False:\n            raise ValueError("the key %s is written twice'), CG, "a key written twice is exit 2 (the last would win, another reader may take the first)"),
    ("R4-CG-6", "scripts/config-guard.py", sub('    if mode == "120000":', '    if False:'), CG, "a pipeline.json that is a symbolic link at the head is exit 2, never read"),
    ("R4-CG-7", "scripts/config-guard.py", sub('    if int(size) > MAX_BYTES:', '    if False:'), CG, "a file over 1 MiB is exit 2 and is not read"),
    ("R4-CG-8", "scripts/config-guard.py", sub('        if 0x20 <= n < 0x7f:', '        if 0x20 <= n:'), CG, "a key with a control character, DEL and a non-ASCII letter prints escaped"),
    ("R4-CG-9", "scripts/config-guard.py", sub('    return text if len(text) <= SHOWN else text[:SHOWN - 3] + "..."', '    return text'), CG, "a long value is cut"),
    ("R4-CG-10", "scripts/config-guard.py", sub('    return any(path[:len(p)] == p for p in prefixes)', '    return any(".".join(path).startswith(".".join(p)) for p in prefixes)'), CG, "--allow names a key, not a prefix of its text: featureStatusX is not featureStatus"),
    ("R4-CG-11", "scripts/config-guard.py", sub('        base = merged\n', '        pass\n'), CG, "--fork compares from the merge base: what main changed is not the branch's edit"),
    ("R4-CG-12", "scripts/config-guard.py", sub('    for cand in ([] if ref.startswith("refs/") else ["refs/heads/" + ref]) + [ref]:', '    for cand in [ref]:'), CG, "a tag called main does not replace the branch main"),
    ("R4-CG-13", "scripts/config-guard.py", sub('    if not entry:\n        return ABSENT', '    if not entry:\n        raise sdrlib.Cannot("absent")'), CG, "absent at both refs is unchanged"),
    ("R4-CG-14", "scripts/config-guard.py", sub(', parse_constant=_no_constant', ''), CG, "NaN is not JSON: exit 2"),
    ("R4-CG-15", "scripts/config-guard.py", sub('    if sdrlib.gitq(root, "rev-parse", "--git-dir") is None:', '    if False:'), CG, "a --root that is not a repository is exit 2"),
    ("R4-CG-16", "scripts/config-guard.py", sub('    except sdrlib.SdrExit as exc:\n        if a.json:', '    except sdrlib.SdrExit as exc:\n        if False:'), CG, "--json on a file it cannot read still prints one object, verdict cannot-decide, exit 2"),
    ("R4-CG-17", "scripts/config-guard.py", sub('    ok = [c for c in found if is_allowed(c[0], prefixes)]', '    ok = []'), CG, "--allow featureStatus lets a feature be classified, and lists it"),
    ("R4-CG-19", "scripts/config-guard.py", sub('STORE_FILES = ("docs/process/lessons.json", "docs/LESSONS.md")', 'STORE_FILES = ()'), CG, "store, main config BASE_CONFIG with no store: a branch that creates docs/process/lessons.json is refused, one line per file"),
    ("R4-CG-18", "scripts/config-guard.py", sub('"%s: %d key(s) of %s changed between %s and %s: a feature branch never changes', '"%s: %d key(s) of %s changed between %s and %s: a feature branch may change'), CG, "the summary line is last and says how many keys"),
    ("R4-RB-1", "scripts/plan-pipeline.py", sub('os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0), 0o600)', 'os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0), 0o600)'), RB, "the temporary file is made with O_EXCL and O_NOFOLLOW"),
    ("R4-RB-2", "scripts/plan-pipeline.py", sub('    if sdrlib.is_link(path):\n        raise RuntimeError("%s is a symbolic link: the record is never written', '    if False:\n        raise RuntimeError("%s is a symbolic link: the record is never written'), RB, "a link at the record itself is refused (exit 1), the sentinel is unchanged and the link is still a link"),
    ("R4-RB-3", "scripts/plan-pipeline.py", sub('    tmp = os.path.join(os.path.dirname(path), ".%s.%d-%s.tmp" % (BARRIER_FILE, os.getpid(), os.urandom(4).hex()))', '    tmp = path + ".tmp"'), RB, "a link planted at the old fixed temporary name is not written through: the sentinel is unchanged and the record is made"),
    ("R4-RB-4", "scripts/plan-pipeline.py", sub('    if sdrlib.is_link(path):\n        raise RuntimeError("%s is a symbolic link: the barrier record is a plain file', '    if False:\n        raise RuntimeError("%s is a symbolic link: the barrier record is a plain file'), RB, "and a link at the record is not read as one either"),
    ("R4-RB-5", "scripts/plan-pipeline.py", sub('"O_CLOEXEC", 0), 0o600)', '"O_CLOEXEC", 0), 0o644)'), RB, "the record is a regular file readable by its owner only, and no temporary file is left in the git directory"),
    ("F26-RB-1", "scripts/record-barrier.py", sub('    except OSError as e:', '    except ZeroDivisionError as e:'), RB, "a record that cannot be written (its path is a directory) is exit 2 with one line, no traceback, and no temporary file is left"),
    ("F37-TP-1", "scripts/triage-probe.py", sub('                    os.chmod(p, st.st_mode | stat.S_IWRITE)', '                    pass'), TP, "the tree remover makes a read-only file writable and removes the whole tree"),
    ("W25-RT-1", "scripts/sdrlib.py", sub('                    os.chmod(p, st.st_mode | stat.S_IWRITE)', '                    pass'), [PY, "-B", "scripts/check-roadmap.py", "--selftest"],
     "sdrlib.remove_tree makes a read-only file writable and removes the whole tree"),
    ("W25-LC-1", "scripts/speckit-seed.py", sub('[sys.executable, "-B", "-I", "-c", code, lock_file]', '[sys.executable, "-I", "-c", code, lock_file]'),
     [PY, "-B", "scripts/speckit-seed.py", "--selftest", "--only", "the lock child writes no bytecode cache"], "the lock child writes no bytecode cache"),
    ("W25-SG-1", "scripts/speckit-gate.py", sub("        sdrlib.remove_tree(self.path, NAME)\n", "        pass\n"),
     [PY, "-B", "scripts/speckit-gate.py", "--selftest", "--only", "tasks_open_names_the_line_it_reads_as_a_task"], "no speckit-gate-selftest folder is left"),
    ("W25-SS-1", "scripts/speckit-seed.py", sub("        sdrlib.remove_tree(self.path, NAME)\n", "        pass\n"),
     [PY, "-B", "scripts/speckit-seed.py", "--selftest", "--only", "the lock child writes no bytecode cache"], "no speckit-seed-selftest folder is left"),
    ("OW-SS-1", "scripts/speckit-seed.py", sub('    return "\\n".join(lines if start is None else lines[:start] + lines[end:])', '    return "\\n".join(lines)'),
     [PY, "-B", "scripts/speckit-seed.py", "--selftest", "--only", "owed_skips"], "owed_skips_a_roadmap_changed_only_in_its_status_block"),
    ("W26-FB-1", "scripts/feature-brief.py", sub("        sdrlib.remove_tree(tmp, NAME)\n", "        pass\n"),
     [PY, "-B", "scripts/feature-brief.py", "--selftest"], "no feature-brief-selftest folder is left"),
    ("W26-BG-1", "scripts/bench-gate.py", sub("    _selftest_refusal(expect, t, tmp, slow, fx)\n    sdrlib.remove_tree(tmp, NAME)\n", "    _selftest_refusal(expect, t, tmp, slow, fx)\n    pass\n"),
     [PY, "-B", "scripts/bench-gate.py", "--selftest"], "no bench-gate-selftest folder is left"),
    ("W26-TE-1", "scripts/test-edit-guard.py", sub('        sdrlib.remove_tree(tmp, "test-edit-guard")\n', "        pass\n"),
     [PY, "-B", "scripts/test-edit-guard.py", "--selftest"], "no test-edit-guard-selftest folder is left"),
    ("W26-CG-1", "scripts/config-guard.py", sub("        sdrlib.remove_tree(tmp, NAME)\n", "        pass\n"), CG, "no config-guard-selftest folder is left"),
    ("W26-HP-1", "scripts/hardware-probe.py", sub("        _selftest_records(t, p, tmp)\n    finally:\n        sdrlib.remove_tree(tmp, NAME)\n", "        _selftest_records(t, p, tmp)\n    finally:\n        pass\n"),
     [PY, "-B", "scripts/hardware-probe.py", "--selftest"], "no hardware-probe-selftest folder is left"),
    ("W26-GF-1", "scripts/gate-facts.py", sub("            sdrlib.remove_tree(tmp, NAME)\n", "            pass\n"),
     [PY, "-B", "scripts/gate-facts.py", "--selftest"], "no gate-facts-selftest folder is left"),
    ("W26-DS-1", "scripts/destructive-scan.py", sub("        sdrlib.remove_tree(tmp, NAME)\n", "        pass\n"),
     [PY, "-B", "scripts/destructive-scan.py", "--selftest"], "no destructive-scan-selftest folder is left"),
    ("I39-SG-1", "scripts/speckit-gate.py", sub("    chosen = [name for name, _f in cases if shard_of(name, n) == i]\n", "    chosen = [name for name, _f in cases if shard_of(name, n) == i][:-1]\n"),
     [PY, "-B", "scripts/speckit-gate.py", "--selftest", "--only", "shards_partition_the_cases_and_the_plants"], "shards_partition_the_cases_and_the_plants"),
    ("I39-SG-2", "scripts/speckit-gate.py", sub("                wanted = list(killers)   #", "                wanted = [k for k in killers if k in names]   #"),
     [PY, "-B", "scripts/speckit-gate.py", "--selftest", "--only", "a_sharded_run_runs_each_plant_with_all_its_killers"], "a_sharded_run_runs_each_plant_with_all_its_killers"),
    ("I39-SG-3", "scripts/speckit-gate.py", sub("                        unplanted[k] = run_unplanted(k, case_table[k])\n", "                        unplanted[k] = (True, \"\", None, False)\n"),
     [PY, "-B", "scripts/speckit-gate.py", "--selftest", "--only", "a_sharded_run_runs_each_plant_with_all_its_killers"], "a_sharded_run_runs_each_plant_with_all_its_killers"),
    ("I39-SS-1", "scripts/speckit-seed.py", sub("    chosen = [name for name, _f in cases if shard_of(name, n) == i]\n", "    chosen = [name for name, _f in cases if shard_of(name, n) == i][:-1]\n"),
     [PY, "-B", "scripts/speckit-seed.py", "--selftest", "--only", "shards_partition_the_cases_and_the_plants"], "shards_partition_the_cases_and_the_plants"),
    ("I39-SS-2", "scripts/speckit-seed.py", sub("                wanted = list(killers)   #", "                wanted = [k for k in killers if k in names]   #"),
     [PY, "-B", "scripts/speckit-seed.py", "--selftest", "--only", "a_sharded_run_runs_each_plant_with_all_its_killers"], "a_sharded_run_runs_each_plant_with_all_its_killers"),
    ("I39-SS-3", "scripts/speckit-seed.py", sub("                        unplanted[k] = run_unplanted(k, case_table[k])\n", "                        unplanted[k] = (True, \"\", None, False)\n"),
     [PY, "-B", "scripts/speckit-seed.py", "--selftest", "--only", "a_sharded_run_runs_each_plant_with_all_its_killers"], "a_sharded_run_runs_each_plant_with_all_its_killers"),
    ("R4-WA-1", "scripts/write-agents.py", sub('        if is_link(path):\n            state = "link"\n        elif', '        if False:\n            state = "link"\n        elif'), WA, "a link to a file is never written through whatever the file holds, and is reported as a link, not as `current`"),
    ("R4-WA-2", "scripts/write-agents.py", sub('fh = open(path, "x", encoding="utf-8", newline="\\n")', 'fh = open(path, "w", encoding="utf-8", newline="\\n")'), WA, "a link that appears between the plan and the write is not written through either (O_EXCL)"),
    ("R4-WA-3", "scripts/write-agents.py", sub('    for rel in (".claude", os.path.join(".claude", "agents")):', '    for rel in ():'), WA, None),
    ("R4-WA-4", "scripts/write-agents.py", sub('    return 1 if differs or links else 0', '    return 1 if differs else 0'), WA, "a dangling link at an agent's name is left alone: nothing is created where it points, it is still a link, the other two are written, exit 1"),
    ("W41-WA-1", "scripts/write-agents.py", sub('        folder, comps = root, rel.split("/")\n', "        folder, comps = os.path.dirname(path), [os.path.basename(path)]\n"), WA,
     "the walk names a folder spelled in another case below the root, the exact path passes, and with no root only the file is judged (a listing that ignores case, as on Windows)"),
    ("W41-WA-2", "scripts/write-agents.py", sub("        except OSError:\n            return folder, comp, comp\n", "        except OSError:\n            return None\n"), WA,
     "the walk names a folder whose listing is refused, never passes it (a listing that ignores case, as on Windows)"),
    ("R4-PP-1", "scripts/plan-pipeline.py", sub('    if dirty:\n        raise RuntimeError("the project tree has', '    if False:\n        raise RuntimeError("the project tree has'), PLAN, "an unstaged edit of a tracked file refuses the launch, names the file and prints nothing to plan on"),
    ("R4-PP-2", "scripts/plan-pipeline.py", sub('for d in dirty[:5])', 'for d in dirty[:50])'), PLAN, "more than five dirty files name the first five and count the rest"),
    ("R4-PP-3", "scripts/plan-pipeline.py", sub('"status", "--porcelain", "-z", "--untracked-files=no"]', '"status", "--porcelain", "-z"]'), PLAN, "an untracked file is not a change to a tracked one: the pipeline's own files may be untracked"),
    ("R4-PP-4", "scripts/plan-pipeline.py", sub('    return "".join(c if 0x20 <= ord(c) < 0x7f else', '    return "".join(c if True else'), PLAN, "a file name with a control character is printed as an escape: no ESC reaches the output"),
    ("R4-PP-5", "scripts/plan-pipeline.py", sub('    if cfg.get("model") is not None:\n        return None\n    if manager:', '    if True:\n        return None\n    if manager:'), PLAN, "with no model chosen the launch is refused in one line and prints no args"),
    ("R4-PP-6", "scripts/plan-pipeline.py", sub('    if manager:\n        return NO_MANAGER_MODEL_LINE', '    if False:\n        return NO_MANAGER_MODEL_LINE'), PLAN, "manager mode with a full models and no model is refused"),
    ("R4-PP-7", "scripts/plan-pipeline.py", sub('    if not missing:\n        return None\n    return NO_MODEL_LINE', '    if len(missing) < len(MODEL_ROLES):\n        return None\n    return NO_MODEL_LINE'), PLAN, "a models that leaves roles out, with no model, is refused and names them"),
    ("R4-PP-8", "scripts/plan-pipeline.py", sub('        if rec[0] in "RC":  # a rename or a copy lists its source as the next record\n            i += 1', '        if False:\n            i += 1'), PLAN, None),
    ("R4-CLI-1", "scripts/fixtures/pipeline/cli_calls.py", sub('"test-edit-guard", "config-guard")', '"test-edit-guard")'), [PY, "-B", "scripts/fixtures/pipeline/cli_calls.py", "--selftest"], None),
    ("R4-SPK-1", "references/verifier.md", sub("is REFUSED at the merge by `scripts/config-guard.py`", "is read by the verifier"), CC, None),
    ("R4-SPK-2", "references/verifier.md", sub("a forged markdown payload under `docs/` or in the constitution is still the verifier's reading", "a forged markdown payload under `docs/` is refused by the guard too"), CC, None),
    ("R4-INS-1", "install.sh", sub("test-edit-guard.py config-guard.py sdrlib.py", "test-edit-guard.py sdrlib.py"), CC, None),
    ("R4-INS-2", "install.ps1", sub("'test-edit-guard.py', 'config-guard.py', 'sdrlib.py'", "'test-edit-guard.py', 'sdrlib.py'"), CC, None),
    ("R5-RE-1", "scripts/check-release-entry.py", sub('if MARKER in l]', 'if False]'), RE, "an entry with a left placeholder is refused"),
    ("R5-RE-2", "scripts/check-release-entry.py", sub('if lines[n].startswith("## ")), len(lines))', 'if False), len(lines))'), RE, "a placeholder in an older entry is not read"),
    ("R5-RE-3", "scripts/check-release-entry.py", sub('MARKER = "<" + "MEASURED"', 'MARKER = "<" + "MEASURES"'), RE, "an entry with a left placeholder is refused"),
    ("R5-RE-4", "scripts/check-release-entry.py", sub('    if entry is None:\n        return 1,', '    if entry is None:\n        return 0,'), RE, "no entry for the declared version is refused"),
    ("R4-DOC-1", "README.md", sub("markdown plus 21 Python 3 helper scripts", "markdown plus 20 Python 3 helper scripts"), CC, None),
    ("P-RC-1", "scripts/fixtures/pipeline/require_cases.py", sub("            signal.signal(sig, on_signal)", "            pass"),
     [PY, "-B", "scripts/fixtures/pipeline/require_cases.py", "--selftest"], "SIGTERM to this script while it runs a suite kills the suite's process group and exits 143"),
    ("P-RC-2", "scripts/fixtures/pipeline/require_cases.py", sub("        return selftest()\n    install_handlers()\n", "        return selftest()\n"),
     [PY, "-B", "scripts/fixtures/pipeline/require_cases.py", "--selftest"], "SIGTERM to this script while it runs a suite kills the suite's process group and exits 143"),
    ("P-RC-3", "scripts/fixtures/pipeline/require_cases.py", sub("        if sig is not None and signal.getsignal(sig) != signal.SIG_IGN:", "        if sig is not None:"),
     [PY, "-B", "scripts/fixtures/pipeline/require_cases.py", "--selftest"], "a SIGHUP ignored when the script started (nohup) stays ignored"),
    ("H-502-1", "scripts/hardware-probe.py", sub('    if "memCap" in hw:\n        caps = hw["memCap"]\n', '    caps = hw.get("memCap")\n    if caps is not None:\n'),
     [PY, "-B", "scripts/hardware-probe.py", "--selftest"],
     "schema: a memCap of null, [], 0, an empty text or false is a problem; a missing memCap is not (5.0.2: the runners refuse every memCap that is not an object)"),
]

# Rows whose mutation lies in a native-Windows branch: dead code on POSIX, where no check can see it, so main() runs them only on native
# Windows (elsewhere it prints that it did not run them, as it does for the --full rows).
WINDOWS_ONLY = [
    ("R4-WA-5", "scripts/write-agents.py", sub('fh = os.fdopen(open_no_follow(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666), "w", encoding="utf-8", newline="\\n")',
                                               'fh = open(path, "x", encoding="utf-8", newline="\\n")'),
     WA, "a link that appears between the plan and the write is not written through either (O_EXCL)"),
    ("R4-SB-12", "scripts/status-block.py", sub("            self.fd = open_no_follow(lock, os.O_WRONLY | os.O_CREAT, 0o600)",
                                                "            self.fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o600)"),
     SB, "a dangling link at the Windows lock file's name is refused with exit 2, its target is never created and nothing is written"),
]


# #42: install.ps1's Get-Real as this release has it (every part of a path resolved) and as 5.1.0 shipped it (a link followed only when it was the last part)
_GET_REAL_EVERY_PART = r"""function Get-Real {
    param([string]$p, $left)
    if ($null -eq $left) { $left = [ref]16 }
    try {
        if ($p -match '^[^\\/]{2,}:|::') { $p = Convert-Path -LiteralPath $p }
        $win = ($PSVersionTable.PSEdition -eq 'Desktop') -or $IsWindows
        if ($win) { $full = [IO.Path]::GetFullPath($p) }
        elseif ($p.StartsWith('/')) { $full = $p }
        else { return $null }
        $root = [IO.Path]::GetPathRoot($full)
        $cur = $root.TrimEnd('\', '/')
        $over = $false
        $sep = '/'
        if ($win) { $sep = '[\\/]' }
        foreach ($part in @($full.Substring($root.Length) -split $sep)) {
            if ($part -eq '' -or $part -eq '.') { continue }
            if ($part -eq '..') { $k = $cur.LastIndexOf([IO.Path]::DirectorySeparatorChar); if ($k -ge 0) { $cur = $cur.Substring(0, $k) }; continue }
            if (-not $win -and $part.Contains('\')) { return $null }
            if ($win) {
                if ($part -match '[*?<>\x22]') { return $null }
                $hit = @([IO.Directory]::EnumerateFileSystemEntries($cur + '\', $part))
                if ($hit.Count -ne 1) { return $null }
                $i = Get-Item -LiteralPath $hit[0] -Force -ErrorAction Stop
            } else {
                $i = Get-Item -LiteralPath (Join-Path ($cur + '/') $part) -Force -ErrorAction Stop
            }
            if (-not $i.LinkType) { $cur = $i.FullName.TrimEnd('\', '/'); continue }
            if ($i.LinkType -ne 'SymbolicLink' -and $i.LinkType -ne 'Junction') { return $null }
            if ($left.Value -le 0) { $over = $true; break }
            $left.Value -= 1
            if ($i.PSObject.Methods['ResolveLinkTarget']) { $t = $i.ResolveLinkTarget($true); if (-not $t) { return $null }; $t = $t.ToString() }
            else {
                $t = [string](@($i.Target)[0]) -replace '^\\(?:\?\?|\\\?)\\(?=[A-Za-z]:)', ''
                if (-not $t) { return $null }
                $t = [IO.Path]::Combine($cur + [IO.Path]::DirectorySeparatorChar, $t)
            }
            $cur = Get-Real $t $left
            if ($null -eq $cur) { return $null }
        }
        if (-not $over) { return $cur }
        return $null
    } catch { return $null }
}
"""
_GET_REAL_LAST_PART = r"""function Get-Real {
    param([string]$p)
    try {
        $i = Get-Item -LiteralPath $p -Force -ErrorAction Stop
        if (-not $i.LinkType) { return $i.FullName.TrimEnd('\', '/') }
        if ($i.PSObject.Methods['ResolveLinkTarget']) { $t = $i.ResolveLinkTarget($true); if ($t) { return $t.FullName.TrimEnd('\', '/') }; return $null }
        for ($n = 0; $n -lt 16; $n++) {
            $t = [string](@($i.Target)[0]) -replace '^\\(?:\?\?|\\\?)\\(?=[A-Za-z]:)', ''
            if (-not $t) { return $null }
            $i = Get-Item -LiteralPath ([IO.Path]::GetFullPath([IO.Path]::Combine([IO.Path]::GetDirectoryName($i.FullName.TrimEnd('\', '/')), $t))) -Force -ErrorAction Stop
            if (-not $i.LinkType) { return $i.FullName.TrimEnd('\', '/') }
        }
        return $null
    } catch { return $null }
}
"""


# rows whose named check is a whole suite (check-installers.py, or the node suite behind require_cases.py check-pipeline: eight to ten minutes under load,
# which the 600 s of the exit row does not hold): run with --full only. So are the two rows whose check is bench-workers.py's whole selftest (319 s alone on
# Linux, close to TIMEOUT_S, beside the other controls): the owner's choice, 2026-12-21; TIMEOUT_S is not raised for them.
SLOW = [
    ("BO-RB-1", "scripts/run-benchmark.py", sub('            order = data.decode("utf-8")\n', '            order = data.decode("utf-8", "replace")\n'),
     [PY, "-B", "scripts/run-benchmark.py", "--selftest", "--only", "st_shape_scorers"], "#28 a build order that is not UTF-8"),
    ("W26-BW-1", "scripts/bench-workers.py", sub("            sdrlib.remove_tree(tmp, NAME)\n", "            pass\n"),
     [PY, "-B", "scripts/bench-workers.py", "--selftest"], "no bench-workers-selftest folder is left"),
    ("W26-QC-1", "scripts/bench-workers.py", sub('[sys.executable, "-B", "-c", QUIET_CHILD', '[sys.executable, "-c", QUIET_CHILD'),
     [PY, "-B", "scripts/bench-workers.py", "--selftest"], "the selftest's quiet child writes no bytecode cache"),
    ("P-PD-48", "scripts/check-pipeline.mjs", drop_scenario, [PY, "-B", "scripts/fixtures/pipeline/require_cases.py", "check-pipeline"], None),
    ("R4-HO-1", "references/handover-prompt.md", sub("merger brings the main branch into the branch by a merge only", "merger brings the main branch into the branch (a rebase for a linear one, a merge for one that has merges of its own"), [PY, "-B", "scripts/fixtures/pipeline/require_cases.py", "check-pipeline"], None),
    ("P-PD-43i", "install.ps1", sdrlib_dropped, [PY, "-B", "scripts/check-installers.py"], None),
    ("P-PD-44i", "install.sh", PLANTS[[p[0] for p in PLANTS].index("P-PD-44")][2], [PY, "-B", "scripts/check-installers.py"], None),
    ("P-INS-42i", "install.ps1", sub(_GET_REAL_EVERY_PART, _GET_REAL_LAST_PART), [PY, "-B", "scripts/check-installers.py"], None),
    ("P-INS-45i", "install.ps1", sub("            if ($pyApp -and ([string]$pyApp.Source -match '[\\\\/]WindowsApps[\\\\/]')) { $pySkipped = $true; continue }\n", ""), [PY, "-B", "scripts/check-installers.py"], None),
    ("P-INS-4i", "install.ps1", sub(r"'^(?:(?:https|file)://[0-9A-Za-z._/-]{1,300}|file:///[A-Za-z]:/[0-9A-Za-z._/-]{0,300})\z'", r"'^(https|file)://[0-9A-Za-z._/-]{1,300}\z'"), [PY, "-B", "scripts/check-installers.py"], None),
    ("P-INS-UNCi", "install.ps1", sub("    $base = (Resolve-Path -LiteralPath $Installed).ProviderPath.TrimEnd('\\', '/')\n", "    $base = (Resolve-Path -LiteralPath $Installed).Path.TrimEnd('\\', '/')\n"), [PY, "-B", "scripts/check-installers.py"], None),
    ("P-INS-LFi", "install.ps1", sub("    if ((Test-Within $rl $cwdReal) -or (Test-Within $r $cwdLocal) -or (Test-Within $rl $cwdLocal)) { return $false }\n", ""), [PY, "-B", "scripts/check-installers.py"], None),
    ("P-INS-IDi", "install.sh", sub('if [[ "$up" -ef "$cwd_real" ]] || [[ -e "$DEST" && "$up" -ef "$DEST" ]]; then', 'if [[ "$up" -ef "$cwd_real" ]]; then'), [PY, "-B", "scripts/check-installers.py"], None),
    ("P-INS-LRi", "install.ps1", sub("            if ($l -ne $q) { $m = Get-Real $l; if ($m) { return $m } }\n", ""), [PY, "-B", "scripts/check-installers.py"], None),
    ("P-INS-L3i", "install.ps1", sub("(Test-Within $r $cwdLocal) -or (Test-Within $rl $cwdLocal))", "(Test-Within $r $cwdLocal))"), [PY, "-B", "scripts/check-installers.py"], None),
    ("P-INS-LBi", "install.ps1", sub("foreach ($q in @($p, $r)) {", "foreach ($q in @($p)) {"), [PY, "-B", "scripts/check-installers.py"], None),
]


# --- the machinery -------------------------------------------------------------------------------------------------------------

def last_line(exc):
    """The last line of an exception's traceback: what a report shows when a plant could not be judged."""
    import traceback
    lines = [ln for ln in traceback.format_exception(type(exc), exc, exc.__traceback__)[-1].strip().split("\n") if ln.strip()]
    return lines[-1] if lines else type(exc).__name__


def copy_tree(src, dst):
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        rel = os.path.relpath(dirpath, src)
        target = dst if rel == "." else os.path.join(dst, rel)
        os.makedirs(target, exist_ok=True)
        for f in filenames:
            p = os.path.join(dirpath, f)
            if os.path.islink(p) or (rel == "." and f == ".git"):   # a linked work tree's `.git` is a FILE: a copy is never a work tree of the source
                continue
            shutil.copy2(p, os.path.join(target, f))


def budget_for(argv):
    """Seconds one run of this check may take: the long budget for a whole suite, the plain one for everything else."""
    return LONG_S if argv[-1] in ("check-pipeline", "scripts/check-installers.py") else TIMEOUT_S


def safe_run(tree, argv):
    try:
        return run_check(tree, argv)
    except Exception as exc:  # a check that cannot even start is a red control, reported by name
        return None, "error: " + last_line(exc)


def run_check(tree, argv):
    """(exit code, stdout and stderr together); a run that timed out is (None, what it wrote before it was killed)."""
    try:
        p = run_group(argv, cwd=tree, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=budget_for(argv), stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as exc:
        return None, (exc.output or b"").decode("utf-8", "replace")
    return p.returncode, p.stdout.decode("utf-8", "replace")


def tail_of(output):
    """The last lines of a run's output (stdout and stderr together), bounded by RED_TAIL: what a red control shows of why it is red."""
    lines = [ln.rstrip() for ln in (output or "").split("\n") if ln.strip()][-RED_TAIL[0]:]
    text = "\n".join(lines)
    return text[-RED_TAIL[1]:] if text else "(it printed nothing)"


def first_fails(output):
    """The first failure lines of a run's output (`FAIL ...` or `✗ ...`, after any indent), bounded by RED_FIRST."""
    return [ln.rstrip()[:RED_FIRST[1]] for ln in (output or "").split("\n") if ln.lstrip().startswith(("FAIL", "\u2717"))][:RED_FIRST[0]]


def case_ok(output, case):
    return any(case in ln and (ln.startswith("  ok   ") or ln.startswith("  ✓ ")) for ln in output.split("\n"))


def judge(rc, out, case, control_out):
    """(killed, why). The mutated run must fail; a named case must have been ok on the control and must not be ok now. killed is True or False;
    a row that was not run for lack of the local list never reaches here (`run_table` gives it None)."""
    if rc is None:
        return False, "the check timed out (a timeout is not a kill)"
    if case is not None:
        if not case_ok(control_out, case):
            return False, "the named case %r is not an ok line of the unmutated run" % case[:60]
        if case_ok(out, case):
            return False, "the named case %r is still ok under the mutation" % case[:60]
        return True, "case %r no longer ok" % case[:50]
    if rc == 0:
        return False, "the check still exits 0"
    return True, "exit %d" % rc


def run_table(table, root, workers=WORKERS, say=print, vocab=None, state=None):
    """([(id, killed, why)], controls ok). A control per distinct check; then each plant in a worker tree of its own. killed is None for a
    `Needs` row on a machine without the local list (`vocab`, `state`: this run's, the module's by default)."""
    vocab = VOCAB if vocab is None and state is None else vocab
    state = STATE if state is None else state
    argvs = []
    for _id, _f, mutation, argv, _c in table:
        if argv not in argvs and not (isinstance(mutation, Needs) and vocab is None):
            argvs.append(argv)
    trees = []
    tmp = tempfile.mkdtemp(prefix="sdr-plants-")
    try:
        n = max(1, min(workers, len(table)))
        for i in range(n):
            t = os.path.join(tmp, "w%d" % i)
            copy_tree(root, t)
            trees.append(t)
        with concurrent.futures.ThreadPoolExecutor(max_workers=n) as ex:
            ctl = list(ex.map(lambda i: safe_run(trees[i % n], argvs[i]), range(len(argvs))))
        controls = {tuple(a): r for a, r in zip(argvs, ctl)}
        bad_controls = [a for a, (rc, _o) in controls.items() if rc != 0]
        for a in bad_controls:   # with its first FAIL lines and its last lines: a gate that hides why it failed is a red nobody can act on
            fails = first_fails(controls[a][1])
            say("CONTROL RED: %s exits %s on the unmutated copy%s;%s its last lines:\n%s" % (
                " ".join(a), controls[a][0], " (timed out after %d s)" % budget_for(a) if controls[a][0] is None else "",
                " its first FAIL lines:\n%s\n" % "\n".join("    | " + ln for ln in fails) if fails else "",
                "\n".join("    | " + ln for ln in tail_of(controls[a][1]).split("\n"))))
        if state == "present":   # a copy that judged without the list its parent holds: a failure, never a quiet count
            for a, (rc, o) in controls.items():
                if rc == 0 and NOT_RUN in (o or ""):
                    bad_controls.append(a)
                    controls[a] = (None, o)
                    say("CONTROL RED: %s says %s on the unmutated copy while this run has the local list" % (" ".join(a), NOT_RUN))
        # one worker tree per thread slot: the plants of a slot run one after the other, each restoring its file
        slots = [[] for _ in range(n)]
        for i, row in enumerate(table):
            slots[i % n].append(row)

        def one(k, row):
            """(id, killed, why) of one plant in the worker tree k; the file is restored whatever happens."""
            pid, rel, mutate, argv, case = row
            if isinstance(mutate, Needs):
                if vocab is None:
                    return (pid, None, "it restores a retired name: the local list is not on this machine")
                mutate = mutate.build(vocab)
            path = os.path.join(trees[k], rel)
            try:
                with open(path, encoding="utf-8", newline="") as fh:
                    original = fh.read()
            except OSError as exc:
                return (pid, False, "cannot read %s: %s" % (rel, exc.strerror))
            try:
                mutated = mutate(original, trees[k])  # the tree is an argument: nothing here changes the process's directory
            except Anchor as exc:
                return (pid, False, "anchor: %s" % exc)
            if mutated == original:
                return (pid, False, "the mutation changed nothing")
            if tuple(argv) in controls and controls[tuple(argv)][0] != 0:
                return (pid, False, "the control for this check is red (its last line: %s)" % tail_of(controls[tuple(argv)][1]).split("\n")[-1][-200:])
            try:
                with open(path, "w", encoding="utf-8", newline="") as fh:
                    fh.write(mutated)
                rc, output = run_check(trees[k], argv)
            finally:
                with open(path, "w", encoding="utf-8", newline="") as fh:
                    fh.write(original)
            killed, why = judge(rc, output, case, controls[tuple(argv)][1])
            return (pid, killed, why)

        def work(k):
            out = []
            for row in slots[k]:
                try:
                    out.append(one(k, row))
                except Exception as exc:  # any failure of one plant is that plant's NOT-KILLED row, never the end of the run
                    out.append((row[0], False, "error: " + last_line(exc)))
            return out

        with concurrent.futures.ThreadPoolExecutor(max_workers=n) as ex:
            results = [r for part in ex.map(work, range(n)) for r in part]
        order = {row[0]: i for i, row in enumerate(table)}
        results.sort(key=lambda r: order[r[0]])
        return results, not bad_controls
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def run_guarded(table, root, fn=None, say=print):
    """run_table, or None after a line saying why: the runner never dies silently, it prints a count or this line."""
    try:
        return (fn or run_table)(table, root)
    except Exception as exc:
        say("plants: the runner itself failed: " + last_line(exc))
        return None


def report(results, controls_ok, say=print, state=None, release=False):
    """The lines and the exit code. A row that was not run is counted apart; it is accepted only on a machine without the local list, and never
    in a release."""
    state = STATE if state is None else state
    skipped = [r for r in results if r[1] is None]
    judged = [r for r in results if r[1] is not None]
    for pid, killed, why in results:
        if killed is None:
            say("  %s: %s" % (NOT_RUN, pid))
        else:
            say("  %s %s: %s" % ("killed  " if killed else "SURVIVED", pid, why))
    n = sum(1 for _p, k, _w in judged if k)
    refused = ""
    if skipped and state != "absent":
        refused = "plants: %d row(s) were not run while this run has the local list" % len(skipped)
    elif skipped and release:
        refused = "plants: refused: %s" % RELEASE_SENTENCE
    if refused:
        say(refused)
    say("plants: %d of %d killed%s" % (n, len(judged), ", %d not run (no local vocabulary)" % len(skipped) if skipped else ""))
    return 0 if controls_ok and n == len(judged) and results and not refused else 1


def selftest():
    """The runner's own plants: what it must refuse. A tiny tree with one check that reads one file."""
    failed = 0

    def expect(name, cond):
        nonlocal failed
        print(("  ok   " if cond else "  FAIL ") + name)
        failed += 0 if cond else 1

    tmp = tempfile.mkdtemp(prefix="sdr-plants-selftest-")
    try:
        src = os.path.join(tmp, "src")
        os.makedirs(src)
        with open(os.path.join(src, "read.txt"), "w", encoding="utf-8") as fh:
            fh.write("alpha beta\n")
        with open(os.path.join(src, "unread.txt"), "w", encoding="utf-8") as fh:
            fh.write("gamma\n")
        check = [sys.executable, "-B", "-c", "import sys; sys.exit(0 if 'alpha' in open('read.txt').read() else 1)"]
        quiet = lambda *_a: None
        killed_row = ("S1", "read.txt", sub("alpha", "omega"), check, None)
        survivor_row = ("S2", "unread.txt", sub("gamma", "delta"), check, None)
        res, ok = run_table([killed_row], src, 1, quiet)
        expect("a mutation the check reads is killed and the run passes", res[0][1] and report(res, ok, quiet) == 0)
        res, ok = run_table([killed_row, survivor_row], src, 2, quiet)
        expect("a mutation the check never reads SURVIVES and the run fails", [r[1] for r in res] == [True, False] and report(res, ok, quiet) == 1)
        res, ok = run_table([("S3", "read.txt", sub("nowhere", "x"), check, None)], src, 1, quiet)
        expect("an anchor that is not in the file is not a kill", not res[0][1] and report(res, ok, quiet) == 1)
        res, ok = run_table([("S4", "read.txt", sub("beta", "beta"), check, None)], src, 1, quiet)
        expect("a mutation that changes nothing is not a kill", not res[0][1])
        red = [sys.executable, "-B", "-c", "import sys; sys.exit(1)"]
        res, ok = run_table([("S5", "read.txt", sub("alpha", "omega"), red, None)], src, 1, quiet)
        expect("a check that is red on the unmutated copy kills nothing", not ok and not res[0][1] and report(res, ok, quiet) == 1)
        loud = [sys.executable, "-B", "-c", "import sys\nfor i in range(30): print('noise %d' % i)\nprint('out: the reason', flush=True)\n"
                "sys.stderr.write('err: the traceback\\n'); sys.exit(2)"]
        said = []
        res, ok = run_table([("S5b", "read.txt", sub("alpha", "omega"), loud, None)], src, 1, said.append)
        shown = "\n".join(said)
        expect("a red control prints its last lines, stdout and stderr, bounded (and the row names its last line)",
               not ok and "CONTROL RED: " in shown and "    | out: the reason" in shown and "    | err: the traceback" in shown
               and "noise 19" not in shown and "noise 20" in shown and res[0][2] == "the control for this check is red (its last line: err: the traceback)")
        with open(os.path.join(src, "twice.txt"), "w", encoding="utf-8") as fh:
            fh.write("x x\n")
        twice = [sys.executable, "-B", "-c", "import sys; sys.exit(0 if 'x x' in open('twice.txt').read() else 1)"]
        res, ok = run_table([("S8", "twice.txt", sub("x", "y"), twice, None)], src, 1, quiet)
        expect("an anchor found twice where one is required is not a kill", not res[0][1])
        res, ok = run_table([("S9a", "read.txt", sub("alpha", "omega"), check, None), ("S9b", "read.txt", sub("alpha", "zeta"), check, None)], src, 1, quiet)
        expect("a file is restored after each plant, so the next plant of the same worker finds its anchor", [r[1] for r in res] == [True, True])
        os.makedirs(os.path.join(src, ".scratch"))
        os.makedirs(os.path.join(src, ".git"))
        no_scratch = [sys.executable, "-B", "-c", "import os, sys; sys.exit(1 if os.path.exists('.scratch') or os.path.exists('.git') else 0)"]
        res, ok = run_table([("S10", "read.txt", sub("alpha", "omega"), no_scratch, None)], src, 1, quiet)
        expect(".git and .scratch are never copied into a worker tree", ok and res[0][1] is False)
        shutil.rmtree(os.path.join(src, ".scratch"))
        shutil.rmtree(os.path.join(src, ".git"))
        with open(os.path.join(src, ".git"), "w", encoding="utf-8") as fh:
            fh.write("gitdir: /nonexistent-plants-selftest\n")
        no_git = [sys.executable, "-B", "-c", "import os, sys; sys.exit(1 if os.path.lexists('.git') else 0)"]
        res, ok = run_table([("S10b", "read.txt", sub("alpha", "omega"), no_git, None)], src, 1, quiet)
        expect("the .git FILE of a linked work tree is never copied either", ok and res[0][1] is False)
        os.remove(os.path.join(src, ".git"))
        # rows that restore a retired name: the state and the release flag are arguments here, so no case depends on the caller's environment
        word_row = ("V1", "read.txt", Needs(lambda v: sub("alpha", v)), check, None)
        said = []
        res, ok = run_table([killed_row, word_row], src, 2, quiet, None, "absent")
        expect("without the local list a row that restores a retired name is NOT RUN, counted apart, and the run passes",
               [r[1] for r in res] == [True, None] and report(res, ok, said.append, "absent") == 0 and "  %s: V1" % NOT_RUN in said and said[-1] == "plants: 1 of 1 killed, 1 not run (no local vocabulary)")
        said = []
        expect("...and in a release the same run is refused with the sentence", report(res, ok, said.append, "absent", True) == 1 and any(RELEASE_SENTENCE in ln for ln in said))
        res, ok = run_table([killed_row, word_row], src, 2, quiet, "omega", "present")
        expect("with the list the same row is built from it and killed", [r[1] for r in res] == [True, True] and report(res, ok, quiet, "present") == 0)
        expect("a row reported as not run while the run has the list fails the run", report([("V2", None, "")] + res, True, quiet, "present") == 1)
        chatty = [sys.executable, "-B", "-c", "import sys; print('  %s: a case'); sys.exit(0 if 'alpha' in open('read.txt').read() else 1)" % NOT_RUN]
        res, ok = run_table([("V3", "read.txt", sub("alpha", "omega"), chatty, None)], src, 1, quiet, "omega", "present")
        expect("with the list a control that says NOT RUN is a red control (a copy judged without the file its parent holds)", not ok and not res[0][1])
        res, ok = run_table([("V4", "read.txt", sub("alpha", "omega"), chatty, None)], src, 1, quiet, None, "absent")
        expect("without the list the same control is a control like any other", ok and res[0][1] is True)
        slow = [sys.executable, "-B", "-c", "import time; time.sleep(5 if 'omega' in open('read.txt').read() else 0)"]
        global TIMEOUT_S
        kept, TIMEOUT_S = TIMEOUT_S, 2
        try:
            res, ok = run_table([("S11", "read.txt", sub("alpha", "omega"), slow, None)], src, 1, quiet)
        finally:
            TIMEOUT_S = kept
        expect("a whole suite gets the long budget and any other check the plain one", budget_for([PY, "scripts/check-installers.py"]) == LONG_S
               and budget_for([PY, "x/require_cases.py", "check-pipeline"]) == LONG_S and budget_for(slow) == TIMEOUT_S)
        expect("a check that times out under the mutation is not a kill", ok and not res[0][1] and "timed out" in res[0][2])
        early = [sys.executable, "-B", "-c", "import sys\nprint('  ok   fine')\nprint('  FAIL the first cause')\nprint('  ' + chr(0x2717) + ' a second one')\n"
                 "for i in range(9): print('  FAIL consequence %d ' % i + 'x' * 400)\nfor i in range(30): print('noise %d' % i)\nsys.exit(2)"]
        said = []
        res, ok = run_table([("S5c", "read.txt", sub("alpha", "omega"), early, None)], src, 1, said.append)
        shown = "\n".join(said)
        expect("a red control also prints its first FAIL lines, bounded, when they are no longer among its last lines",
               not ok and "its first FAIL lines:\n    |   FAIL the first cause\n    |   \u2717 a second one\n    |   FAIL consequence 0 " in shown
               and "consequence 2 " in shown and "consequence 3 " not in shown and "x" * 400 not in shown and "    | noise 29" in shown and "noise 17" not in shown)
        said = []
        res, ok = run_table([("S5d", "read.txt", sub("alpha", "omega"), red, None)], src, 1, said.append)
        expect("...and a red control with no FAIL line prints no such block", not ok and said and "first FAIL lines" not in said[0])
        hung = [sys.executable, "-B", "-c", "import time; print('started, then hung', flush=True); time.sleep(30)"]
        said = []
        kept, TIMEOUT_S = TIMEOUT_S, 2
        try:
            res, ok = run_table([("S11b", "read.txt", sub("alpha", "omega"), hung, None)], src, 1, said.append)
        finally:
            TIMEOUT_S = kept
        expect("a control that times out is red and still prints what it wrote before it was killed",
               not ok and "(timed out after 2 s)" in said[0] and "    | started, then hung" in said[0])
        def slowly(old, new):
            inner = sub(old, new)

            def g(text, tree=None):
                time.sleep(0.05)  # inside the mutation, where a chdir used to be held: the window of the old race
                return inner(text)
            return g
        start = os.getcwd()
        race_ok = True
        for _ in range(3):
            res, ok = run_table([("R%d" % i, "read.txt", slowly("alpha", "omega"), check, None) for i in range(12)], src, 4, quiet)
            race_ok = race_ok and os.getcwd() == start and all(r[1] for r in res) and ok
        expect("twelve concurrent plants on four workers, three times over, leave the process's directory alone and are all killed (the old chdir race)", race_ok)

        def boom(text, tree=None):
            raise ValueError("a mutation that crashes")
        res, ok = run_table([("B1", "read.txt", boom, check, None), killed_row], src, 2, quiet)
        expect("a mutation that raises is that plant's NOT-KILLED row with the last line of the error, and the other plant is still judged",
               [r[1] for r in res] == [False, True] and "ValueError: a mutation that crashes" in res[0][2] and report(res, ok, quiet) == 1)
        seen_tree = []
        res, ok = run_table([("T1", "read.txt", lambda text, tree=None: (seen_tree.append(tree), text.replace("alpha", "omega"))[1], check, None)], src, 1, quiet)
        expect("a mutation is handed the root of the worker's own copy, never the source", len(seen_tree) == 1 and seen_tree[0] != src and res[0][1])
        res, ok = run_table([("N1", "missing.txt", sub("a", "b"), check, None)], src, 1, quiet)
        expect("a file the table names that is not in the tree is a not-killed row", not res[0][1] and "cannot read" in res[0][2])
        res, ok = run_table([("N2", "read.txt", sub("alpha", "omega"), ["/nonexistent-program-for-plants"], None)], src, 1, quiet)
        expect("a check that cannot even start is a red control and a not-killed plant, not a crash", not ok and not res[0][1])
        fake = os.path.join(tmp, "fake")
        os.makedirs(os.path.join(fake, "scripts", "fixtures", "pipeline"))
        with open(os.path.join(fake, "scripts", "fixtures", "pipeline", "required-cases.json"), "w", encoding="utf-8") as fh:
            fh.write('{"check-pipeline": {"cases": ["a scenario name"]}}')
        expect("drop_scenario reads the table of the tree it is given, not of the current directory", "(renamed)" in drop_scenario("x a scenario name y", fake))

        def exploding(_table, _root):
            raise RuntimeError("the copy failed")
        said2 = []
        expect("run_guarded turns a crash of the runner into one line and None", run_guarded([], src, exploding, said2.append) is None
               and said2 == ["plants: the runner itself failed: RuntimeError: the copy failed"])
        case_check = [sys.executable, "-B", "-c", "t = open('read.txt').read()\nprint('  ok   the case' if 'alpha' in t else '  FAIL the case')"]
        res, ok = run_table([("S6", "read.txt", sub("alpha", "omega"), case_check, "the case")], src, 1, quiet)
        expect("a named case that stops being ok is a kill even when the exit stays 0", res[0][1])
        res, ok = run_table([("S7", "read.txt", sub("beta", "gamma"), case_check, "the case")], src, 1, quiet)
        expect("a named case still ok under the mutation is a survivor", not res[0][1])
        res, ok = run_table([("S12", "read.txt", sub("alpha", "omega"), case_check, "another case")], src, 1, quiet)
        expect("a named case that is not an ok line of the unmutated run is not a kill (a typo in the table)", not res[0][1])
        said = []
        res, ok = run_table([killed_row, survivor_row], src, 2, quiet)
        report(res, ok, said.append)
        expect("the report names the survivor and the count", "  SURVIVED S2: the check still exits 0" in said and "plants: 1 of 2 killed" in said)
        expect("no plant at all is not a pass", report([], True, quiet) == 1)
        with open(os.path.join(src, "read.txt"), encoding="utf-8") as fh:
            expect("the source tree was never mutated", fh.read() == "alpha beta\n")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n%d failed" % failed)
    return 1 if failed else 0


def main(argv):
    if argv[:1] == ["--selftest"]:
        return selftest()
    if argv not in ([], ["--full"]):
        print("usage: plants.py [--full] | --selftest", file=sys.stderr)
        return 2
    sink = io.StringIO()
    with contextlib.redirect_stdout(sink):
        own = selftest()
    if own:
        print(sink.getvalue())
        print("plants: the runner's own plants were not all killed; no table was run")
        return 1
    global VOCAB, STATE
    try:
        L = loader()
        if (L.NOT_RUN, L.RELEASE_SENTENCE) != (NOT_RUN, RELEASE_SENTENCE):
            raise ValueError("this runner and the loader disagree on the two fixed texts")
        STATE, why = L.export(ROOT)   # the repository that holds this script; every copy's checks read the same file through the variable
        VOCAB = L.load(ROOT) if STATE == "present" else None
    except Exception as exc:  # noqa: BLE001 - a loader that cannot say is "could not judge"
        STATE, why = "broken", "%s: %s" % (type(exc).__name__, exc)
    if STATE == "broken":
        print("plants: cannot judge: the local vocabulary could not be judged: %s" % why)
        return 2
    table = PLANTS + (SLOW if argv else []) + (WINDOWS_ONLY if os.name == "nt" else [])
    got = run_guarded(table, ROOT)
    if got is None:
        return 1
    results, controls_ok = got
    if not argv:
        print("not run here (--full): %s" % ", ".join(p[0] for p in SLOW))
    if os.name != "nt":
        print("not run here (native Windows only): %s" % ", ".join(p[0] for p in WINDOWS_ONLY))
    return report(results, controls_ok, release=L.release())


if __name__ == "__main__":
    with sdrlib.git_isolation():  # the table's repositories are their own, whatever the caller's GIT_* and TMPDIR are
        sys.exit(main(sys.argv[1:]))
