#!/usr/bin/env python3
# Layer: maintainer
"""Exercise every path on which convert-to-multi.py must refuse.

The conversion is destructive: it renames the roadmap, moves two blocks into a
new index, and rewrites paths in a file another skill owns. Its refusals are the
only thing standing between a mistake and a project that has to be restored from
a backup directory. Refusals are also the half nobody runs by hand -- the happy
path gets exercised every time the conversion is used, and a guard that stopped
working would go unnoticed until the day it was needed.

Each case builds its own throwaway tree from scripts/fixtures/conversion/state, breaks one
thing, runs the real conversion against it, and asserts two things: it exited
non-zero, and it left the tree byte-for-byte as it found it.

That fixture is this script's own and nothing else's: a single-section roadmap (docs/ROADMAP.md,
docs/roadmap.txt, docs/PRD.md) with no `specs/` directory and no Spec Kit install, because W2 and W4 read
"nothing started" off the unmodified tree and W1 adds the one feature in flight itself. These guards read
no path under the benchmark's directory: the benchmark's `state` base is rebuilt whenever the benchmark's
scenarios change (it now holds seven features under `specs/`), and a guard that read it changed its verdict
when a tree it does not own did. scripts/invariants/conversion_fixture.py fails when this file names such a
path or when the fixture grows a `specs/` or a `.specify/`. A guard that refuses
after writing something is worse than no guard, because the operator now has a
half-converted project and a message saying it did not happen.

Every tree is removed afterwards, whether the case passed or not. Leftovers are
how one test session contaminates the next.

    python3 scripts/check-conversion-guards.py

Exit codes: 0 every guard held, 1 at least one did not, 2 usage error.
"""

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

# sdrlib, loaded by path: this script is older than the library and is not one of its importers (the kernel's rules for importers
# do not apply to it); it takes the library's git isolation and nothing else.
import importlib.util as _ilu
sys.dont_write_bytecode = True  # the library is loaded for its helper; no .pyc beside it
_sdrlib_spec = _ilu.spec_from_file_location("sdrlib", os.path.join(os.path.dirname(os.path.abspath(__file__)), "sdrlib.py"))
try:
    sdrlib = _ilu.module_from_spec(_sdrlib_spec)
    _sdrlib_spec.loader.exec_module(sdrlib)
except Exception as _exc:  # a missing or broken library is "could not run" (exit 2), never a traceback with the exit 1 that elsewhere means a finding
    sys.stderr.write("cannot import sdrlib: %s\n" % _exc)
    sys.exit(2)

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):  # pragma: no cover - pre-3.7 or a pipe
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.join(HERE, "fixtures", "conversion", "state")
CONVERT = os.path.join(HERE, "convert-to-multi.py")


def git(args, cwd):
    env = dict(os.environ,
               GIT_AUTHOR_NAME="guards", GIT_AUTHOR_EMAIL="guards@example.invalid",
               GIT_COMMITTER_NAME="guards", GIT_COMMITTER_EMAIL="guards@example.invalid")
    return subprocess.run(["git"] + args, cwd=cwd, env=env,
                          capture_output=True, text=True)


def build(mutate):
    parent = tempfile.mkdtemp(prefix="sdr-guards-")
    proj = os.path.join(parent, "project")
    shutil.copytree(BASE, proj)
    mutate(proj)
    for cmd in (["init", "-q", "."], ["add", "-A"], ["commit", "-qm", "fixture"]):
        git(cmd, proj)
    return parent, proj


# --- the breakages, one per guard ------------------------------------------

def odd_fences(proj):
    """D1 — an unclosed ``` fence makes the block extractor untrustworthy."""
    with open(os.path.join(proj, "docs", "ROADMAP.md"), "a", encoding="utf-8") as fh:
        fh.write("\n```\nthis fence is never closed\n")


def stale_txt(proj):
    """D3 — a name in the .txt that no `### ` entry carries."""
    with open(os.path.join(proj, "docs", "roadmap.txt"), "a", encoding="utf-8") as fh:
        fh.write("pauta-ghost-feature\n")


def section_without_index(proj):
    """Rule 9's contradiction — a section roadmap and no index is an interrupted run."""
    with open(os.path.join(proj, "docs", "ROADMAP-pauta.md"), "w", encoding="utf-8") as fh:
        fh.write("# squatter\n")


def already_multi(proj):
    """An index already on disk: the project is multi-section, or a run half-finished."""
    for name, body in (("ROADMAP-pauta.md", "# squatter\n"),
                       ("ROADMAP-INDEX.md", "# Index\n\n## Roadmaps\n")):
        with open(os.path.join(proj, "docs", name), "w", encoding="utf-8") as fh:
            fh.write(body)


def txt_target_taken(proj):
    """D5 — the lowercase rename target exists.

    This is the only shape that reaches D5. The `.md` half of the same guard is
    unreachable from outside: any tree carrying `docs/ROADMAP-<slug>.md` trips the
    section-without-index check first. Worth knowing rather than assuming, and
    worth keeping: D5 is what protects the rename if either earlier guard is ever
    narrowed.
    """
    with open(os.path.join(proj, "docs", "roadmap-pauta.txt"), "w", encoding="utf-8") as fh:
        fh.write("squatter\n")


CASES = [
    ("D1  an unclosed ``` fence", odd_fences),
    ("D3  a .txt naming a feature the roadmap lacks", stale_txt),
    ("R9  a section roadmap with no index", section_without_index),
    ("R9  an index already present", already_multi),
    ("D5  the lowercase rename target is taken", txt_target_taken),
]


# --- the two READ cases: what --dry-run says about work in flight (informational: the tree must stay as it was) -----

# The phrase the removed reader printed (an ordinary sentence), and two retired names this file does not hold: the removed layout's folder and its
# state file. They are read from the local list of retired names (scripts/invariants/_vocab.py) in main(); on a machine without it, the case that
# BUILDS that folder (W2) is NOT RUN, and W1 runs without its second must-not-print, which is then one NOT RUN item of its own.
OLD_PHRASE = "nothing seeded yet"
RETIRED_FILE = object()      # in a must-not tuple: the name of the removed state file, resolved from the local list
RETIRED = {}                 # {"folder": ..., "file": ...} once main() has the local list


def vocab_suite():
    """The loader's bookkeeping for the cases that need a retired name (the list of the repository that holds this script, never the working directory's)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("sdr_guards_vocab", os.path.join(os.path.dirname(os.path.abspath(__file__)), "invariants", "_vocab.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.Suite()


def inflight_feature(proj):
    """W1 - a Spec Kit install and one feature that is tasked (tests written, no task done)."""
    for rel, body in ((".specify/memory/constitution.md", "# Constitution\n"),
                      (".claude/skills/speckit-specify/SKILL.md", "---\nname: speckit-specify\n---\n"),
                      ("specs/inflight/spec.md", "# inflight\n\n- FR-001 the thing\n"),
                      ("specs/inflight/plan.md", "# Plan\n"),
                      ("specs/inflight/tasks.md", "# Tasks\n\n- [ ] T001 write the test\n")):
        path = os.path.join(proj, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(body)


def old_layout_folder(proj):
    """W2 - the unmodified fixture plus the old layout's folder, holding its state file and one directory.

    The fixture has no `specs/`, so a reader that wanted the old folder instead of `specs/` would still print "no specs/ directory" on it
    and nothing would tell the two readers apart. The folder is built here, from the local list of retired names, because no tracked file may hold
    its name (the benchmark's old base carried it by accident, and that accident was the only thing that made plant P-PD-5 fail this case)."""
    folder = os.path.join(proj, RETIRED["folder"])
    os.makedirs(os.path.join(folder, "features", "decoy"))
    with open(os.path.join(proj, *RETIRED["file"].split("/")), "w", encoding="utf-8") as fh:
        fh.write("# STATE\n\n## Handoff\n\n- **Feature**: decoy\n")
    with open(os.path.join(folder, "features", "decoy", "spec.md"), "w", encoding="utf-8") as fh:
        fh.write("# decoy\n")


def non_feature_dirs(proj):
    """W3 - W1's tree plus `specs/_archive` (not a feature name) and `specs/idle` (a directory with no spec: state absent)."""
    inflight_feature(proj)
    for name in ("_archive", "idle"):
        os.makedirs(os.path.join(proj, "specs", name), exist_ok=True)


def feature_on_other_branch(proj, stay=False):
    """W4 (after the fixture commit) - a feature in flight only on `feat/other`; the checkout goes back to the branch it was on
    (W5: it stays on `feat/other`, which is then not another branch)."""
    git(["checkout", "-q", "-b", "feat/other"], proj)
    os.makedirs(os.path.join(proj, "specs", "other"))
    with open(os.path.join(proj, "specs", "other", "spec.md"), "w", encoding="utf-8") as fh:
        fh.write("# other\n")
    for cmd in (["add", "-A"], ["commit", "-qm", "a feature on its own branch"]) + (() if stay else (["checkout", "-q", "-"],)):
        git(cmd, proj)


# (label, mutate before the fixture commit, texts the dry run must contain, texts it must not contain, step after the commit)
READS = [
    ("W1  --dry-run lists a started feature from speckit-gate.py status", inflight_feature,
     ("work in flight: 1 feature(s) started and not done (inflight tasked)",), (OLD_PHRASE, RETIRED_FILE), None),
    ("W2  --dry-run says nothing started when specs/ is absent", old_layout_folder,
     ("no specs/ directory - nothing started",), (OLD_PHRASE, RETIRED_FILE), None),
    ("W3  --dry-run skips a directory that is not a feature (specs/_archive) and still lists the one in flight", non_feature_dirs,
     ("1 feature(s) started and not done (inflight tasked)", "skipped, not feature names: _archive"),
     ("no Spec Kit install", OLD_PHRASE), None),
    ("W4  --dry-run says that work in flight on a feat/* branch cannot be seen from this checkout", lambda proj: None,
     ("no specs/ directory - nothing started", "work in flight on another branch cannot be seen from this checkout (1 feat/* branch(es): feat/other)"),
     (OLD_PHRASE,), feature_on_other_branch),
    ("W5  --dry-run on the feat/* branch itself does not call it another branch", lambda proj: None,
     ("work in flight:",), ("cannot be seen from this checkout",), lambda proj: feature_on_other_branch(proj, stay=True)),
]

# The same reader against a fake speckit-gate.py: states a real tree would need a full verified feature to produce, and failures it cannot
# produce on demand. (label, {directory: fake answer}, texts the line must contain, texts it must not)
class _DeadConversion:
    """What stands for the conversion when its module could not be loaded in process: every call fails in words."""

    GATE_SCRIPT = ""

    def __init__(self, why):
        self.why = why

    def report_work_in_flight(self, *args, **kwargs):
        raise RuntimeError("the conversion could not be loaded: %s" % self.why)

    rollback = report_work_in_flight


def _inproc(fn):
    """fn() with an exit during the call (sys.exit(0) in the conversion) or an exception turned into a string no guard accepts."""
    try:
        return fn()
    except BaseException as exc:  # noqa: BLE001
        return "ended in %s(%s)" % (type(exc).__name__, getattr(exc, "code", None) if isinstance(exc, SystemExit) else exc)


FAKE_READS = [
    ("F1  a done feature and an absent one are not work in flight, a non-feature directory is skipped, the count is the started ones",
     {"a-building": ("building", None), "b-done": ("done", None), "c-fresh": ("absent", None), "_archive": (None, "'_archive' is not a feature name")},
     ("1 feature(s) started and not done (a-building building)", "skipped, not feature names: _archive"), ("no Spec Kit install", "b-done", "c-fresh")),
    ("F2  no feature readable because Spec Kit is not installed says so, and never says nothing started",
     {"a-one": (None, "no .specify/ directory under x: Spec Kit is not installed here"),
      "b-two": (None, "no .specify/ directory under x: Spec Kit is not installed here")},
     ("no Spec Kit install - status not read",), ("none started", "nothing started")),
    ("F3  one feature that cannot be read does not hide the one in flight, and is named",
     {"a-building": ("tasked", None), "x-broken": (None, "boom")},
     ("1 feature(s) started and not done (a-building tasked)", "1 not read (x-broken: cannot gate: boom)"), ("no Spec Kit install",)),
    ("F4  a specs/ holding only non-feature directories says nothing started, not that the install is missing",
     {"_archive": (None, "'_archive' is not a feature name")},
     ("nothing started", "skipped, not feature names: _archive"), ("no Spec Kit install",)),
    ("F5  features that are all done or absent are counted as read, none started",
     {"a-done": ("done", None), "b-fresh": ("absent", None)},
     ("2 feature(s) under specs/, none started and not done",), ("started and not done (",)),
    ("F6  a gate that fails for another reason is named, not called a missing install",
     {"a-one": (None, "no main branch (neither refs/heads/main nor refs/heads/master)")},
     ("status not read (cannot gate: no main branch",), ("no Spec Kit install",)),
]

FAKE_GATE = (
    "import json, os, sys\n"
    "spec = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'table.json')))[sys.argv[2]]\n"
    "if spec[0] is not None:\n    print(json.dumps({'state': spec[0]})); sys.exit(0)\n"
    "print('cannot gate: ' + spec[1]); print('speckit-gate: cannot gate: ' + spec[1]); sys.exit(2)\n")

# The same reader against a fake gate that also says its mode, and a fake speckit-seed.py: what the list does with a feature the gate
# refuses on a feature branch. `refused` is the state of a feature already merged into the main branch AND of work that really failed, so
# only the seeder's `done` (exit 0, the JSON line) may take a feature off the list, and only when the gate said `refused` in branch mode.
# (label, {directory: (state, mode)}, {directory: what the fake seeder does}, texts the line must contain, texts it must not, the directories
# the seeder must have been asked about, in order)
MERGED_NOTE = "merged into the main branch and done there (the gate cannot say so from this branch): "
MERGED_READS = [
    ("M1  refused on a feature branch: the one the seeder calls done is named as merged, the one it keeps refused is listed, no other state is asked",
     {"a-merged": ("refused", "branch"), "b-failed": ("refused", "branch"), "c-building": ("building", "branch")},
     {"a-merged": "done", "b-failed": "refused", "c-building": "done"},
     ("2 feature(s) started and not done (b-failed refused, c-building building)", MERGED_NOTE + "a-merged"), ("a-merged refused", "b-failed,", "a-merged, "),
     ["a-merged", "b-failed"]),
    ("M2  refused on the main branch (frozen mode) stays refused and the seeder is never asked",
     {"a-failed": ("refused", "frozen")}, {"a-failed": "done"},
     ("1 feature(s) started and not done (a-failed refused)",), ("merged into the main branch",), []),
    ("M3  a gate line that names no mode stays refused and the seeder is never asked",
     {"a-failed": ("refused", None)}, {"a-failed": "done"},
     ("1 feature(s) started and not done (a-failed refused)",), ("merged into the main branch",), []),
    ("M4  every doubt keeps the feature refused: a seeder that exits 2, prints no JSON, says done with exit 1, names another state, or says done about another feature",
     {"a-crash": ("refused", "branch"), "b-garbage": ("refused", "branch"), "c-exit1": ("refused", "branch"), "d-absent": ("refused", "branch"), "e-other": ("refused", "branch")},
     {"a-crash": "crash", "b-garbage": "garbage", "c-exit1": "exit1", "d-absent": "absent", "e-other": "other"},
     ("5 feature(s) started and not done (a-crash refused, b-garbage refused, c-exit1 refused, d-absent refused, e-other refused)",), ("merged into the main branch",),
     ["a-crash", "b-garbage", "c-exit1", "d-absent", "e-other"]),
    ("M5  when every feature is merged the line says none started and names them",
     {"a-merged": ("refused", "branch"), "b-done": ("done", "branch")}, {"a-merged": "done", "b-done": "done"},
     ("2 feature(s) under specs/, none started and not done; " + MERGED_NOTE + "a-merged",), ("started and not done (", "b-done"), ["a-merged"]),
]

FAKE_GATE_MODE = (
    "import json, os, sys\n"
    "state, mode = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'table.json')))[sys.argv[2]]\n"
    "print(json.dumps({'state': state, 'mode': mode} if mode else {'state': state})); sys.exit(0)\n")

# It records how it was called (the case compares the whole command line), then answers from its table.
FAKE_SEED = (
    "import json, os, sys\n"
    "here = os.path.dirname(os.path.abspath(__file__))\n"
    "open(os.path.join(here, 'asked.txt'), 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
    "answer = json.load(open(os.path.join(here, 'seed.json')))[sys.argv[2]]\n"
    "if answer == 'crash':\n    print('speckit-seed: cannot point'); sys.exit(2)\n"
    "if answer == 'garbage':\n    print('not a JSON line'); sys.exit(0)\n"
    "if answer == 'other':\n    print(json.dumps({'feature': 'some-other-feature', 'state': 'done'})); sys.exit(0)\n"
    "print(json.dumps({'feature': sys.argv[2], 'state': 'done' if answer == 'exit1' else answer}))\n"
    "sys.exit(1 if answer == 'exit1' else 0)\n")

# A seeder that never answers: it says when it is ready, then waits. SIGTERM makes it write `ended.txt` and leave, as the real one leaves after it
# removed its throwaway worktree; a kill writes nothing. The case gives the conversion a wait of five seconds.
SLOW_SEED = (
    "import os, signal, sys, time\n"
    "here = os.path.dirname(os.path.abspath(__file__))\n"
    "def leave(*_a):\n    open(os.path.join(here, 'ended.txt'), 'w').write('asked to end'); sys.exit(143)\n"
    "signal.signal(signal.SIGTERM, leave)\n"
    "open(os.path.join(here, 'ready.txt'), 'w').write('ready')\n"
    "time.sleep(60)\n")

# The seed line the conversion writes into the index: pinned here as text so a change to its label or its words is seen.
STALE_PREFIX = "**Handoff**: not rewritten this run - conversion in progress; re-seed after it."


def with_seed_line(proj):
    """S2 - a status block that carries a bulleted seed line the conversion must replace in place."""
    path = os.path.join(proj, "docs", "ROADMAP.md")
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text.replace("## Status\n", "## Status\n\n- **Handoff**: seeded to `old-seed-file` as of the last run\n", 1))


def file_hash(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def tree_hash(root):
    """Every file under root (names and contents), so an interrupted-conversion case can see that nothing moved."""
    h = hashlib.sha256()
    for dirpath, dirs, files in os.walk(root):
        dirs.sort()
        for f in sorted(files):
            path = os.path.join(dirpath, f)
            h.update(os.path.relpath(path, root).encode() + b"\0" + file_hash(path).encode() + b"\0")
    return h.hexdigest()


def killed_after_backup(proj):
    """The tree a conversion killed right after its backup leaves: the originals where they were, and `.sdr-conversion-backup/` holding
    their copies and the journal write_journal writes (relative paths, no hashes yet)."""
    backup = os.path.join(proj, ".sdr-conversion-backup")
    os.makedirs(backup)
    shutil.copyfile(os.path.join(proj, "docs", "ROADMAP.md"), os.path.join(backup, "ROADMAP.md"))
    shutil.copyfile(os.path.join(proj, "docs", "roadmap.txt"), os.path.join(backup, "roadmap.txt"))
    with open(os.path.join(backup, "journal.json"), "w", encoding="utf-8") as fh:
        json.dump({"slug": "pauta", "new_md": os.path.join("docs", "ROADMAP-pauta.md"), "new_txt": os.path.join("docs", "roadmap-pauta.txt"),
                   "index": os.path.join("docs", "ROADMAP-INDEX.md"), "used_git": False}, fh, indent=2)


def main():
    missing = [rel for rel in ("docs/ROADMAP.md", "docs/roadmap.txt") if not os.path.isfile(os.path.join(BASE, *rel.split("/")))]
    if not os.path.isdir(BASE) or missing:
        print("no usable fixture at %s%s" % (BASE, " (lacks %s)" % ", ".join(missing) if missing else ""), file=sys.stderr)
        return 2

    failures = []
    for label, mutate in CASES:
        parent, proj = build(mutate)
        try:
            before = git(["status", "--porcelain"], proj).stdout
            run = subprocess.run([sys.executable, CONVERT, "--root", proj],
                                 capture_output=True, text=True)
            after = git(["status", "--porcelain"], proj).stdout
            refused = run.returncode != 0
            intact = before == after
            if refused and intact:
                print("  ✓ %s" % label)
            else:
                print("  ✗ %s" % label)
                if not refused:
                    print("      it converted instead of refusing (exit %d)" % run.returncode)
                if not intact:
                    print("      it wrote to the tree before refusing")
                failures.append(label)
        finally:
            shutil.rmtree(parent, ignore_errors=True)

    # The read cases: exit 0, the tree byte-for-byte as it was, and the line the gate's status gave.
    total = len(CASES)
    suite = vocab_suite()
    for label, mutate, musts, must_not, after_commit in READS:
        if mutate is old_layout_folder or RETIRED_FILE in must_not:
            # W2 builds the retired folder: without the list the whole case is NOT RUN. W1 only looks for the retired file's name in the output:
            # without the list it runs with its other assertions, and that one look is the NOT RUN item.
            vocab = suite.need(label if mutate is old_layout_folder else label + ": the retired state file's name is not printed")
            if vocab is not None:
                RETIRED.update(folder=vocab.name("oldFolder"), file=vocab.name("oldStateFile"))
            elif mutate is old_layout_folder:
                continue
        must_not = [("the retired state file's name", RETIRED.get("file")) if w is RETIRED_FILE else (w, w) for w in must_not]
        total += 1
        parent, proj = build(mutate)
        try:
            if after_commit:
                after_commit(proj)
            before = git(["status", "--porcelain"], proj).stdout
            run = subprocess.run([sys.executable, CONVERT, "--root", proj, "--dry-run"],
                                 capture_output=True, text=True)
            after = git(["status", "--porcelain"], proj).stdout
            out = run.stdout + run.stderr
            problems = []
            if run.returncode != 0:
                problems.append("it exited %d, not 0" % run.returncode)
            if before != after:
                problems.append("it wrote to the tree on a dry run")
            problems += ["the output lacks: %s" % must for must in musts if must not in out]
            problems += ["the output holds the removed wording: %s" % shown for shown, w in must_not if w is not None and w in out]
            if problems:
                print("  ✗ %s" % label)
                for pr in problems:
                    print("      " + pr)
                failures.append(label)
            else:
                print("  ✓ %s" % label)
        finally:
            shutil.rmtree(parent, ignore_errors=True)

    # The reader against a fake gate, in this process: the module is loaded, its GATE_SCRIPT pointed at a script that answers from a table.
    spec = importlib.util.spec_from_file_location("convert_to_multi_under_test", CONVERT)
    conv = importlib.util.module_from_spec(spec)
    loaded_note = ""
    try:
        spec.loader.exec_module(conv)
    except BaseException as exc:  # noqa: BLE001 - a sys.exit(0) while the module loads must be a failed guard, never the end of this run
        loaded_note = "%s(%s)" % (type(exc).__name__, getattr(exc, "code", None) if isinstance(exc, SystemExit) else exc)
        conv = _DeadConversion(loaded_note)
    real_gate = conv.GATE_SCRIPT
    total += 1
    label = "L1  the conversion loads in this process (a sys.exit during its import is a failed guard, not the end of the run)"
    if not loaded_note:
        print("  ✓ %s" % label)
    else:
        print("  ✗ %s\n      %s" % (label, loaded_note))
        failures.append(label)
    for label, answers, musts, must_not in FAKE_READS:
        total += 1
        parent = tempfile.mkdtemp(prefix="sdr-guards-fake-")
        try:
            for name in answers:
                os.makedirs(os.path.join(parent, "project", "specs", name))
            with open(os.path.join(parent, "gate.py"), "w", encoding="utf-8") as fh:
                fh.write(FAKE_GATE)
            with open(os.path.join(parent, "table.json"), "w", encoding="utf-8") as fh:
                json.dump({k: list(v) for k, v in answers.items()}, fh)
            conv.GATE_SCRIPT = os.path.join(parent, "gate.py")
            line = _inproc(lambda: conv.report_work_in_flight(os.path.join(parent, "project")))
            problems = ["the line lacks: %s" % m for m in musts if m not in line] + \
                       ["the line holds: %s" % m for m in must_not if m in line]
            if problems:
                print("  ✗ %s" % label)
                for pr in problems:
                    print("      %s (the line: %s)" % (pr, line))
                failures.append(label)
            else:
                print("  ✓ %s" % label)
        finally:
            shutil.rmtree(parent, ignore_errors=True)

    conv.GATE_SCRIPT = real_gate
    total += 1
    label = "F7  a relative root reads the same work in flight as the absolute one"
    parent, proj = build(inflight_feature)
    here = os.getcwd()
    try:
        os.chdir(proj)
        line = _inproc(lambda: conv.report_work_in_flight("."))
    finally:
        os.chdir(here)
        shutil.rmtree(parent, ignore_errors=True)
    if "1 feature(s) started and not done (inflight tasked)" in line:
        print("  ✓ %s" % label)
    else:
        print("  ✗ %s (the line: %s)" % (label, line))
        failures.append(label)

    # A feature the gate refuses on a feature branch: fake gate (with its mode) and fake seeder, in this process.
    real_seed = getattr(conv, "SEED_SCRIPT", "")
    for label, gate_says, seed_says, musts, must_not, asked_want in MERGED_READS:
        total += 1
        parent = tempfile.mkdtemp(prefix="sdr-guards-merged-")
        try:
            proj = os.path.join(parent, "project")
            for name in gate_says:
                os.makedirs(os.path.join(proj, "specs", name))
            for name, body in (("gate.py", FAKE_GATE_MODE), ("seed.py", FAKE_SEED), ("table.json", json.dumps({k: list(v) for k, v in gate_says.items()})),
                               ("seed.json", json.dumps(seed_says))):
                with open(os.path.join(parent, name), "w", encoding="utf-8") as fh:
                    fh.write(body)
            conv.GATE_SCRIPT, conv.SEED_SCRIPT = os.path.join(parent, "gate.py"), os.path.join(parent, "seed.py")
            line = _inproc(lambda: conv.report_work_in_flight(proj))
            asked_path = os.path.join(parent, "asked.txt")
            asked = [json.loads(ln) for ln in open(asked_path, encoding="utf-8").read().splitlines()] if os.path.isfile(asked_path) else []
            problems = ["the line lacks: %s" % m for m in musts if m not in line] + ["the line holds: %s" % m for m in must_not if m in line]
            if asked != [["pointer", name, "--root", proj, "--state"] for name in asked_want]:
                problems.append("the seeder was asked %s, not `pointer <name> --root <root> --state` for %s" % (asked, asked_want))
            if problems:
                print("  ✗ %s" % label)
                for pr in problems:
                    print("      %s (the line: %s)" % (pr, line))
                failures.append(label)
            else:
                print("  ✓ %s" % label)
        finally:
            shutil.rmtree(parent, ignore_errors=True)

    total += 1
    label = "M6  a seeder script that is missing keeps a feature refused on a feature branch (no traceback, no merged note)"
    parent = tempfile.mkdtemp(prefix="sdr-guards-merged-")
    try:
        os.makedirs(os.path.join(parent, "project", "specs", "a-failed"))
        with open(os.path.join(parent, "gate.py"), "w", encoding="utf-8") as fh:
            fh.write(FAKE_GATE_MODE)
        with open(os.path.join(parent, "table.json"), "w", encoding="utf-8") as fh:
            json.dump({"a-failed": ["refused", "branch"]}, fh)
        conv.GATE_SCRIPT, conv.SEED_SCRIPT = os.path.join(parent, "gate.py"), os.path.join(parent, "no-such-seed.py")
        line = _inproc(lambda: conv.report_work_in_flight(os.path.join(parent, "project")))
    finally:
        shutil.rmtree(parent, ignore_errors=True)
    if "1 feature(s) started and not done (a-failed refused)" in line and "merged into the main branch" not in line:
        print("  ✓ %s" % label)
    else:
        print("  ✗ %s (the line: %s)" % (label, line))
        failures.append(label)
    total += 1
    label = "M7  a seeder that does not answer within the set wait is asked to end (SIGTERM, so it can clean up) before any kill, and the feature stays refused"
    parent = tempfile.mkdtemp(prefix="sdr-guards-merged-")
    real_wait = getattr(conv, "SEED_TIMEOUT_S", None)
    try:
        os.makedirs(os.path.join(parent, "project", "specs", "a-slow"))
        for name, body in (("gate.py", FAKE_GATE_MODE), ("seed.py", SLOW_SEED), ("table.json", json.dumps({"a-slow": ["refused", "branch"]}))):
            with open(os.path.join(parent, name), "w", encoding="utf-8") as fh:
                fh.write(body)
        conv.GATE_SCRIPT, conv.SEED_SCRIPT, conv.SEED_TIMEOUT_S = os.path.join(parent, "gate.py"), os.path.join(parent, "seed.py"), 5
        import time
        began = time.monotonic()
        line = _inproc(lambda: conv.report_work_in_flight(os.path.join(parent, "project")))
        waited = time.monotonic() - began
        started, ended = os.path.isfile(os.path.join(parent, "ready.txt")), os.path.isfile(os.path.join(parent, "ended.txt"))
    finally:
        conv.SEED_TIMEOUT_S = real_wait
        shutil.rmtree(parent, ignore_errors=True)
    if "1 feature(s) started and not done (a-slow refused)" in line and "merged into the main branch" not in line and started and ended and waited < 30:
        print("  ✓ %s" % label)
    else:
        print("  ✗ %s (the line: %s; the seeder started: %s; it was asked to end before it was killed: %s; waited %.0f s for a wait set to 5)" % (label, line, started, ended, waited))
        failures.append(label)
    conv.GATE_SCRIPT, conv.SEED_SCRIPT = real_gate, real_seed

    # The real gate and the real seeder on real git (the gate's own self-test repository: a feature built on its branch, verified, with a
    # code hash the kernel computed). (label, what happens to the repository before the read, texts the line must contain, texts it must not)
    def merged_then_next(w):
        gate_mod.merge_to_main(w)
        w.g("checkout", "-q", "-b", "feat/next")

    def merged_on_main(w):
        gate_mod.merge_to_main(w)

    def failed_then_next(w):
        w.report("docs: the verifier's FAIL", verdict="FAIL")
        w.g("checkout", "-q", "-b", "feat/next")

    def merged_then_reworked(w):
        merged_then_next(w)
        with open(os.path.join(w.root, "specs", "sample", "tasks.md"), "a", encoding="utf-8") as fh:
            fh.write("- [ ] T005 Rework it\n")

    def merged_but_refused_on_main(w):
        w.report("docs: a report whose hash is wrong", chash="sha256:" + "0" * 64)
        merged_then_next(w)

    gate_spec = importlib.util.spec_from_file_location("speckit_gate_for_the_guards", os.path.join(HERE, "speckit-gate.py"))
    gate_mod = importlib.util.module_from_spec(gate_spec)
    gate_note = ""
    try:
        gate_spec.loader.exec_module(gate_mod)
    except BaseException as exc:  # noqa: BLE001 - a gate that cannot be loaded fails the five cases below, it does not end this run
        gate_note = "speckit-gate.py could not be loaded: %s(%s)" % (type(exc).__name__, exc)
    for label, prepare, musts, must_not in (
            ("R1  real git, on the next feature's branch: a feature merged into main and done there is named as merged, not as started",
             merged_then_next, ("1 feature(s) under specs/, none started and not done; " + MERGED_NOTE + "sample",), ("started and not done (",)),
            ("R2  real git, on main: the same merged feature is done for the gate itself and the line is the one it always was",
             merged_on_main, ("1 feature(s) under specs/, none started and not done",), ("merged into the main branch", "started and not done (")),
            ("R3  real git: a feature the verifier failed, never merged, read from a branch cut on top of it, is still listed as refused",
             failed_then_next, ("1 feature(s) started and not done (sample refused)",), ("merged into the main branch",)),
            ("R4  real git: a merged feature whose tasks this tree edited is still listed as refused",
             merged_then_reworked, ("1 feature(s) started and not done (sample refused)",), ("merged into the main branch",)),
            ("R5  real git: a feature merged into main that main's own gate refuses is still listed as refused",
             merged_but_refused_on_main, ("1 feature(s) started and not done (sample refused)",), ("merged into the main branch",))):
        total += 1
        parent = tempfile.mkdtemp(prefix="sdr-guards-real-")
        try:
            if gate_note:
                line = gate_note
            else:
                def read_it():
                    w = gate_mod.World(parent)
                    prepare(w)
                    return conv.report_work_in_flight(w.root)
                line = _inproc(read_it)
        finally:
            shutil.rmtree(parent, ignore_errors=True)
        problems = ["the line lacks: %s" % m for m in musts if m not in line] + ["the line holds: %s" % m for m in must_not if m in line]
        if problems:
            print("  ✗ %s" % label)
            for pr in problems:
                print("      %s (the line: %s)" % (pr, line))
            failures.append(label)
        else:
            print("  ✓ %s" % label)

    # An interrupted conversion: --rollback of a backup whose products are all absent.
    def rollback_case(label, mutate, expect_rc, must, must_not, tree_must_stay, then_convert=False, after=None):
        parent, proj = build(lambda p: None)
        try:
            killed_after_backup(proj)
            mutate(proj)  # what happened to the tree after the interruption
            snap = tree_hash(proj)
            before = git(["status", "--porcelain"], proj).stdout
            run = subprocess.run([sys.executable, CONVERT, "--root", proj, "--rollback"], capture_output=True, text=True)
            out = run.stdout + run.stderr
            problems = []
            if run.returncode != expect_rc:
                problems.append("it exited %d, not %d" % (run.returncode, expect_rc))
            problems += ["the output lacks: %s" % m for m in must if m not in out]
            problems += ["the output holds: %s" % m for m in must_not if m in out]
            if tree_must_stay and snap != tree_hash(proj):
                problems.append("it changed the tree")
            if not tree_must_stay and os.path.exists(os.path.join(proj, ".sdr-conversion-backup")):
                problems.append("it left the backup")
            if not tree_must_stay and before.replace("?? .sdr-conversion-backup/\n", "") != git(["status", "--porcelain"], proj).stdout:
                problems.append("it changed what git sees")
            if after:
                problems += after(proj)
            if then_convert:
                again = subprocess.run([sys.executable, CONVERT, "--root", proj], capture_output=True, text=True)
                if again.returncode != 0 or not os.path.isfile(os.path.join(proj, "docs", "ROADMAP-INDEX.md")):
                    problems.append("the conversion did not run again (exit %d): %s" % (again.returncode, again.stderr.strip()[:120]))
            return problems
        finally:
            shutil.rmtree(parent, ignore_errors=True)

    def edited_roadmap(proj):
        with open(os.path.join(proj, "docs", "ROADMAP.md"), "a", encoding="utf-8") as fh:
            fh.write("\nan edit made after the interruption\n")

    def roadmap_gone(proj):
        os.remove(os.path.join(proj, "docs", "ROADMAP.md"))
    def extra_file(proj):
        with open(os.path.join(proj, ".sdr-conversion-backup", "extra.txt"), "w", encoding="utf-8") as fh:
            fh.write("something this command did not make\n")

    def discarded_dir(proj):
        os.makedirs(os.path.join(proj, ".sdr-conversion-backup", "discarded"))
        with open(os.path.join(proj, ".sdr-conversion-backup", "discarded", "ROADMAP-INDEX.md"), "w", encoding="utf-8") as fh:
            fh.write("MY PRECIOUS WORK\n")

    def linked_copy(proj):
        path = os.path.join(proj, ".sdr-conversion-backup", "roadmap.txt")
        os.remove(path)
        os.symlink(os.path.join("..", "docs", "roadmap.txt"), path)  # points at the live file, inside the throwaway tree

    def linked_backup(proj):
        real = os.path.join(os.path.dirname(proj), "realbackup")
        os.rename(os.path.join(proj, ".sdr-conversion-backup"), real)
        os.symlink(real, os.path.join(proj, ".sdr-conversion-backup"))

    def linked_backup_intact(proj):
        real = os.path.join(os.path.dirname(proj), "realbackup")
        ok = os.path.islink(os.path.join(proj, ".sdr-conversion-backup")) and all(
            os.path.isfile(os.path.join(real, n)) for n in ("ROADMAP.md", "roadmap.txt", "journal.json"))
        return [] if ok else ["the linked backup or its target lost files"]

    def edited_txt(proj):
        with open(os.path.join(proj, "docs", "roadmap.txt"), "a", encoding="utf-8") as fh:
            fh.write("pauta-late-addition\n")

    def journal_gone(proj):
        os.remove(os.path.join(proj, ".sdr-conversion-backup", "journal.json"))
    for label, mutate, rc_want, must, must_not, stays, again in (
            ("K1  --rollback of a conversion killed right after its backup: nothing to undo, the backup goes, the conversion runs again",
             lambda p: None, 0, ("nothing to undo",), ("does not belong",), False, True),
            ("K2  --rollback of a backup whose roadmap differs from the live one is refused, and nothing changes",
             edited_roadmap, 1, ("does not belong",), ("nothing to undo",), True, False),
            ("K3  --rollback of a backup when the live roadmap is gone is refused, with no traceback",
             roadmap_gone, 1, ("does not belong",), ("nothing to undo", "Traceback"), True, False),
            ("K4  --rollback of a backup with an extra file is refused, the backup stays, and the extra file is named",
             extra_file, 1, ("NOT removed", "extra.txt"), ("nothing to undo", "Traceback"), True, False),
            ("K5  --rollback of a backup holding a discarded/ directory is refused and keeps it",
             discarded_dir, 1, ("NOT removed", "discarded/"), ("nothing to undo", "Traceback"), True, False),
            ("K6  --rollback of a backup whose roadmap.txt is a symlink is refused, nothing removed",
             linked_copy, 1, ("NOT removed", "is a link"), ("nothing to undo", "Traceback"), True, False),
            ("K7  --rollback of a backup that is itself a symlink to a directory is refused and the target keeps its files",
             linked_backup, 1, ("NOT removed", "is a link"), ("nothing to undo", "Traceback"), True, False),
            ("K8  --rollback when the live build order differs from the backed-up one is refused (the backup may hold the only copy)",
             edited_txt, 1, ("does not belong",), ("nothing to undo",), True, False),
            ("K9  --rollback of a backup with no journal is refused, nothing removed",
             journal_gone, 1, ("nothing to roll back",), ("nothing to undo", "Traceback"), True, False)):
        total += 1
        problems = rollback_case(label, mutate, rc_want, must, must_not, stays, again,
                                 after=linked_backup_intact if label.startswith("K7") else None)
        if problems:
            print("  ✗ %s" % label)
            for pr in problems:
                print("      " + pr)
            failures.append(label)
        else:
            print("  ✓ %s" % label)

    # --rollback --force keeps the user's edited index under discarded/; a second --rollback must not take it away, and the
    # in-run recovery (auto) of the same all-absent tree is a rollback, not "nothing to undo".
    total += 1
    label = "K10 --rollback --force then --rollback again: the second is refused and the edited index survives in discarded/"
    parent, proj = build(lambda p: None)
    try:
        problems = []
        conv_run = subprocess.run([sys.executable, CONVERT, "--root", proj], capture_output=True, text=True)
        if conv_run.returncode != 0:
            problems.append("the setup conversion failed")
        else:
            with open(os.path.join(proj, "docs", "ROADMAP-INDEX.md"), "a", encoding="utf-8") as fh:
                fh.write("\nMY PRECIOUS WORK\n")
            first = subprocess.run([sys.executable, CONVERT, "--root", proj, "--rollback", "--force"], capture_output=True, text=True)
            second = subprocess.run([sys.executable, CONVERT, "--root", proj, "--rollback"], capture_output=True, text=True)
            kept = os.path.join(proj, ".sdr-conversion-backup", "discarded", "ROADMAP-INDEX.md")
            if first.returncode != 0:
                problems.append("the forced rollback exited %d" % first.returncode)
            if second.returncode != 1:
                problems.append("the second rollback exited %d, not 1" % second.returncode)
            if not (os.path.isfile(kept) and "MY PRECIOUS WORK" in open(kept, encoding="utf-8").read()):
                problems.append("the edited index is gone")
    finally:
        shutil.rmtree(parent, ignore_errors=True)
    if problems:
        print("  ✗ %s" % label)
        for pr in problems:
            print("      " + pr)
        failures.append(label)
    else:
        print("  ✓ %s" % label)

    total += 1
    label = "K11 the in-run recovery of an all-absent backup is a rollback (auto), never 'nothing to undo'"
    parent, proj = build(lambda p: None)
    try:
        killed_after_backup(proj)
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = _inproc(lambda: conv.rollback(proj, quiet=False, auto=True))
        out = buf.getvalue()
        if rc == 0 and "rolled back" in out and "nothing to undo" not in out and not os.path.exists(os.path.join(proj, ".sdr-conversion-backup")):
            print("  ✓ %s" % label)
        else:
            print("  ✗ %s" % label)
            failures.append(label)
    finally:
        shutil.rmtree(parent, ignore_errors=True)

    # The happy path, so a guard that refuses everything cannot pass this file.
    total += 1
    parent, proj = build(lambda p: None)
    try:
        run = subprocess.run([sys.executable, CONVERT, "--root", proj],
                             capture_output=True, text=True)
        if run.returncode == 0 and os.path.isfile(
                os.path.join(proj, "docs", "ROADMAP-INDEX.md")):
            print("  ✓ control: a clean tree still converts")
        else:
            print("  ✗ control: a clean tree no longer converts (exit %d)" % run.returncode)
            failures.append("control")
        index_path = os.path.join(proj, "docs", "ROADMAP-INDEX.md")
        index = open(index_path, encoding="utf-8").read() if run.returncode == 0 and os.path.isfile(index_path) else ""
    finally:
        shutil.rmtree(parent, ignore_errors=True)

    # The seed line: the converted index says the seed was not rewritten, under the `**Handoff**` label, and a seed line the roadmap
    # carried is replaced where it stood, marker kept.
    total += 2
    label = "S1  the converted index carries the not-rewritten seed line under the **Handoff** label"
    if any(ln.startswith(STALE_PREFIX) for ln in index.splitlines()):
        print("  ✓ %s" % label)
    else:
        print("  ✗ %s" % label)
        failures.append(label)
    label = "S2  a seed line the roadmap carried is replaced in place, with its list marker, and the old text is gone"
    parent, proj = build(with_seed_line)
    try:
        run = subprocess.run([sys.executable, CONVERT, "--root", proj], capture_output=True, text=True)
        index2_path = os.path.join(proj, "docs", "ROADMAP-INDEX.md")
        index2 = open(index2_path, encoding="utf-8").read() if run.returncode == 0 and os.path.isfile(index2_path) else ""
        if run.returncode == 0 and ("- " + STALE_PREFIX) in index2 and "old-seed-file" not in index2 and index2.count("**Handoff**") == 1:
            print("  ✓ %s" % label)
        else:
            print("  ✗ %s" % label)
            failures.append(label)
    finally:
        shutil.rmtree(parent, ignore_errors=True)

    refused = suite.close()   # the count of the cases that need the local list, on the line before the last one (which is the same in every state)
    print("\n%d guards, %d failed" % (total, len(failures)))
    if failures:
        print("failed: " + ", ".join(failures))
        return 1
    return 1 if refused else 0


if __name__ == "__main__":
    with sdrlib.git_isolation():  # the guards' repositories are their own, whatever the caller's GIT_* and TMPDIR are
        sys.exit(main())
