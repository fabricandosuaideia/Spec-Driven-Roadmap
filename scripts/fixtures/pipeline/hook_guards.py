# Layer: maintainer
"""When the pre-commit hook runs the conversion guards, and what it does for a path the full check does not read (the scrub): a staged change under scripts/fixtures/conversion/ (the tree the guards read) or to the
conversion or its guards does; one under benchmark/ does not (the old fixture path, gone with the benchmark's rewrite).

    python3 scripts/fixtures/pipeline/hook_guards.py

Each case builds a throw-away repository (under TMPDIR) that tracks a stub checker (prints a passing verdict line) and a stub guards script (writes a
mark file), copies the hook in, stages one change and runs the hook. A mark means the hook ran the guards. The plants are two edited copies of the
hook's trigger: the old one (names only the benchmark path) and one that also names `benchmark/`; each must be caught by the case written for it.
The scrub cases stage a path outside the checker's list (docs/, .github/, LICENSE, a new top-level one, a root design/) in a throw-away repository that
holds the real scripts/invariants/scrub.py with its loader and a stub checker that leaves a mark when it runs: a mention is refused and the full
check does not run; a clean file is allowed; a mention staged and then restored in the worktree is refused (the staged tree is what is judged); two planted
hooks (one that returns for every path outside the list, one that ignores the scrub's exit code) are each caught by the case written for them.
The mention is built from the local list of retired names (scripts/invariants/_vocab.py): on a machine without it those cases are NOT RUN lines,
counted on one line before the unchanged last line. The cases of the hook's own states (no list: the scrub is not started and the hook says so on every
way out; something broken at the list's place: the commit is refused; a step that says NOT RUN although a list was handed over) need no name and run everywhere.
Prints `  ok   <case>` lines and `N cases, F failed`; exit 1 on a failure. Nothing outside the temporary directories is read or written.
"""

import os
import shutil
import subprocess
import sys
import tempfile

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
HOOK = os.path.join(ROOT, "scripts", "hooks", "pre-commit")
TRIGGER = "scripts/fixtures/conversion/)'"
OLD_TRIGGER = "benchmark/fixture/state/)'"
BROAD_TRIGGER = "scripts/fixtures/conversion/|benchmark/)'"
CHECKER = "import sys\nprint('1 checks, 0 failed')\n"
GUARDS = "import os\nopen(os.environ['SDR_HOOK_MARK'], 'a').write('ran\\n')\n"
GUARDS_NO_VERDICT = GUARDS    # the old stub: it ran and said nothing, which the hook must now refuse
GUARDS = GUARDS + "print('31 guards, 0 failed')\n"
failures = []
total = [0]


def load_bounded():
    import importlib.util
    spec = importlib.util.spec_from_file_location("sdr_bounded", os.path.join(HERE, "bounded.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BOUNDED = load_bounded()


def expect(name, cond, detail=""):
    total[0] += 1
    print(("  ok   " if cond else "  FAIL ") + name + ("" if cond or not detail else "\n         " + detail.replace("\n", "\n         ")))
    if not cond:
        failures.append(name)


def git(args, cwd, env):
    return BOUNDED.run_group(["git"] + args, cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)


def hook_runs_guards(parent, hook_text, rel, guards=None):
    """(guards ran, hook exit code, hook output) when the single path `rel` is staged as a change, with the hook's text given."""
    repo = os.path.join(parent, "repo-%d" % total[0])
    tmp = os.path.join(parent, "tmp-%d" % total[0])
    os.makedirs(repo)
    os.makedirs(tmp)
    env = dict(os.environ, HOME=tmp, TMPDIR=tmp, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
               SDR_HOOK_MARK=os.path.join(tmp, "mark"))
    files = {"scripts/check-consistency.py": CHECKER, "scripts/check-conversion-guards.py": guards or GUARDS, "scripts/convert-to-multi.py": "# conversion\n"}
    files.setdefault(rel, "one\n")
    for name, text in files.items():
        path = os.path.join(repo, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
    hook = os.path.join(parent, "hook-%d" % total[0])
    with open(hook, "w", encoding="utf-8") as fh:
        fh.write(hook_text)
    for cmd in (["init", "-q", "-b", "main", "."], ["add", "-A"], ["commit", "-q", "-m", "base"]):
        git(cmd, repo, env)
    with open(os.path.join(repo, rel), "a", encoding="utf-8") as fh:
        fh.write("# two\n")
    git(["add", "-A"], repo, env)
    p = BOUNDED.run_group(["bash", hook], cwd=repo, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
    return os.path.exists(env["SDR_HOOK_MARK"]), p.returncode, (p.stdout + p.stderr)[-1500:]


CHECKER_MARKING = "import os\nopen(os.environ['SDR_HOOK_MARK'], 'a').write('full\\n')\nprint('1 checks, 0 failed')\n"
CHECKER_NOT_RUN = CHECKER_MARKING.replace("1 checks, 0 failed", "1 checks, 0 failed, 1 not run (no local vocabulary)")
SCRUB_STUB = "import os\nopen(os.environ['SDR_HOOK_MARK'] + '.scrub', 'a').write('scrub\\n')\nprint('scrub: 0 found in 1 files (mode=fail)')\n"
INVARIANTS = os.path.join(ROOT, "scripts", "invariants")
WARNING = "! pre-commit: no local vocabulary file: the scanner for retired names did NOT run on this commit."
NO_LIST = object()     # hook_stage(vocab=NO_LIST): the variable is removed, so the case's own repository has no list (nothing is at its default place)


def loader():
    """scripts/invariants/_vocab.py of this repository, by path."""
    spec = _ilu.spec_from_file_location("sdr_hook_guards_vocab", os.path.join(INVARIANTS, "_vocab.py"))
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def mention(vocab):
    """A line that names what the scrub forbids, built from the local list of retired names: this file holds none."""
    return "uses the old %s skills\n" % vocab.components["k0"]


def hook_stage(parent, hook_text, changes, restore=None, with_scrub=True, vocab=None, checker=CHECKER_MARKING, scrub=None, prepare=None):
    """(full check ran, hook exit code, hook output, stub scrub ran) when the files of `changes` ({path: text}) are staged in a repository that holds
    the real scrub with its loader (or the text `scrub`) and a stub checker that leaves a mark. `restore` ({path: text}) is written to the worktree
    AFTER staging (the staged content stays as it was). The two variables are the CASE's, never the caller's: SDR_RELEASE is removed, and
    SDR_VOCABULARY is `vocab` (None: the path this run resolved for the real list, when there is one; NO_LIST: removed; a text: that value).
    `prepare(repo)` runs just before the hook."""
    repo = os.path.join(parent, "srepo-%d" % total[0])
    tmp = os.path.join(parent, "stmp-%d" % total[0])
    os.makedirs(repo)
    os.makedirs(tmp)
    env = dict(os.environ, HOME=tmp, TMPDIR=tmp, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
               SDR_HOOK_MARK=os.path.join(tmp, "mark"))
    env.pop("SDR_RELEASE", None)
    if vocab is NO_LIST:
        env.pop("SDR_VOCABULARY", None)
    elif vocab is not None:
        env["SDR_VOCABULARY"] = vocab
    base = {"scripts/check-consistency.py": checker, "README.md": "one\n"}
    if with_scrub:
        for name in ("scrub.py", "_vocab.py"):
            with open(os.path.join(INVARIANTS, name), encoding="utf-8") as fh:
                base["scripts/invariants/" + name] = fh.read()
        if scrub is not None:
            base["scripts/invariants/scrub.py"] = scrub
    for name, text in base.items():
        path = os.path.join(repo, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
    hook = os.path.join(parent, "shook-%d" % total[0])
    with open(hook, "w", encoding="utf-8") as fh:
        fh.write(hook_text)
    for cmd in (["init", "-q", "-b", "main", "."], ["add", "-A"], ["commit", "-q", "-m", "base"]):
        git(cmd, repo, env)
    for name, text in changes.items():
        path = os.path.join(repo, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
    git(["add", "-A", "-f"], repo, env)
    for name, text in (restore or {}).items():
        with open(os.path.join(repo, name), "w", encoding="utf-8") as fh:
            fh.write(text)
    if prepare is not None:
        prepare(repo)
    p = BOUNDED.run_group(["bash", hook], cwd=repo, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=180)
    return os.path.exists(env["SDR_HOOK_MARK"]), p.returncode, (p.stdout + p.stderr)[-1500:], os.path.exists(env["SDR_HOOK_MARK"] + ".scrub")


def scrub_cases(parent, real, suite):
    """The cases that need a mention to be REFUSED need the local list of retired names (the path this run resolved is handed to the hook by the
    variable); on a machine without it each is a NOT RUN line. The other cases run everywhere."""
    clean = "nothing to see\n"

    def refused(name, changes, cond, **more):
        vocab = suite.need(name)
        if vocab is None:
            return
        bad = mention(vocab)
        ran, rc, out, _s = hook_stage(parent, more.pop("hook", real), {k: (bad if v is None else v) for k, v in changes.items()},
                                      **{k: ({n: clean for n in v} if k == "restore" else v) for k, v in more.items()})
        expect(name, cond(ran, rc, out), "full check ran %s rc %s\n%s" % (ran, rc, out))
    for rel in ("docs/x.md", ".github/workflows/w.yml", "LICENSE", "newtop/y.txt", "docs/deep/er/z.md"):
        refused("the hook refuses a staged %s that holds a mention (the scrub runs for a path the full check does not read; the full check does not)" % rel,
                {rel: None}, lambda ran, rc, out, rel=rel: rc == 1 and not ran and ("%s:1: W1" % rel) in out)
    ran, rc, out, _s = hook_stage(parent, real, {"docs/x.md": clean})
    expect("the hook allows a staged clean docs/x.md and does not run the full check", rc == 0 and not ran, "full check ran %s rc %s\n%s" % (ran, rc, out))
    refused("the hook refuses a mention that was staged and then restored in the worktree (the staged tree is judged)", {"docs/x.md": None},
            lambda ran, rc, out: rc == 1 and "docs/x.md:1: W1" in out, restore=["docs/x.md"])
    ran, rc, out, _s = hook_stage(parent, real, {"README.md": "two\n"})
    expect("the hook runs the full check for a path it reads (README.md) and allows a clean one", rc == 0 and ran, "full check ran %s rc %s\n%s" % (ran, rc, out))
    ran, rc, out, _s = hook_stage(parent, real, {".gitattributes": "* text=auto\n"})
    expect("the hook runs the full check for a commit that stages only .gitattributes (the line-ending rules are read by the checker)", rc == 0 and ran, "full check ran %s rc %s\n%s" % (ran, rc, out))
    ran, rc, out, _s = hook_stage(parent, real, {})
    expect("the hook runs nothing for a commit that stages nothing", rc == 0 and not ran, "full check ran %s rc %s\n%s" % (ran, rc, out))
    refused("the hook refuses a staged root design/ file that holds a mention (--scan-design: a tracked design/ is repository content)", {"design/n.md": None},
            lambda ran, rc, out: rc == 1 and "design/n.md:1: W1" in out)
    ran, rc, out, _s = hook_stage(parent, real, {"design/n.md": clean})
    expect("the hook allows a staged clean root design/ file", rc == 0, "rc %s\n%s" % (rc, out))
    refused("the hook refuses a root design/ mention staged together with a path the full check reads (the full check runs, the scrub judges design/ too)",
            {"README.md": "two\n", "design/n.md": None}, lambda ran, rc, out: rc == 1 and ran and "design/n.md:1: W1" in out)
    refused("a repository with no scrub plug-in has none to run: a docs file is allowed", {"docs/x.md": None}, lambda ran, rc, out: rc == 0 and not ran, with_scrub=False)
    exits = "    staged_matches '.' || exit 0\n"
    lax = real.replace("full=0\n" + exits, "full=0\n    exit 0\n")
    refused("a planted hook that returns for every path outside the checker's list lets a docs mention through (the case sees it)", {"docs/x.md": None},
            lambda ran, rc, out: lax != real and rc == 0, hook=lax)
    blind = real.replace("if [[ $rc -ne 0 ]] || ! grep -qE '^scrub:", "if false || ! grep -qE '^scrub:")
    refused("a planted hook that ignores the scrub's exit code lets a docs mention through (the case sees it)", {"docs/x.md": None}, lambda ran, rc, out: blind != real and rc == 0, hook=blind)
    nodesign = real.replace("staged_matches '^design/' && ! scrub_run --scan-design; then", "staged_matches '^design/' && false; then")
    refused("a planted hook that skips the design/ scrub when the full check runs lets a design/ mention through (the case sees it)", {"README.md": "two\n", "design/n.md": None},
            lambda ran, rc, out: nodesign != real and rc == 0, hook=nodesign)
    noscan = real.replace("design=(--scan-design)", "design=()")
    refused("a planted hook that never passes --scan-design lets a staged design/ mention through (the case sees it)", {"design/n.md": None}, lambda ran, rc, out: noscan != real and rc == 0, hook=noscan)
    deaf = real.replace('if [[ "$vocab_state" == present ]]; then export SDR_VOCABULARY="$vocab"; else unset SDR_VOCABULARY; fi', "unset SDR_VOCABULARY")
    refused("a planted hook that does not hand the local vocabulary over cannot pass a commit either: the scrub's last line is then not the line of a scan (the case sees the refusal)",
            {"docs/x.md": clean}, lambda ran, rc, out: deaf != real and rc == 1 and "W1" not in out and "NOT RUN (no local vocabulary)" in out, hook=deaf)


def state_cases(parent, real):
    """The hook's states of the local vocabulary, in every clone: no case here needs a retired name. Each sets the variable itself (NO_LIST: no
    variable, and the case's own repository has nothing at its default place) and SDR_RELEASE is always removed."""
    clean = "nothing to see\n"

    def said(out):
        return out.count(WARNING)
    ran, rc, out, scrubbed = hook_stage(parent, real, {"docs/x.md": clean}, vocab=NO_LIST, scrub=SCRUB_STUB)
    expect("without the local vocabulary a commit of a docs path passes and the hook says on stderr that the scanner did NOT run", rc == 0 and said(out) == 1, "rc %s\n%s" % (rc, out))
    expect("...and the scrub is not started (a stub scrub leaves no mark)", not scrubbed and not ran, "scrub ran %s, full check ran %s" % (scrubbed, ran))
    ran, rc, out, _s = hook_stage(parent, real, {"NOTES.txt": clean}, vocab=NO_LIST)
    expect("without the local vocabulary a commit that stages only a new root text file passes with the same line", rc == 0 and said(out) == 1, "rc %s\n%s" % (rc, out))
    ran, rc, out, _s = hook_stage(parent, real, {"README.md": "two\n"}, vocab=NO_LIST, checker=CHECKER_NOT_RUN)
    expect("without the local vocabulary the full check runs (its verdict line carries a not-run count), the commit passes and the line is printed once",
           rc == 0 and ran and said(out) == 1, "full check ran %s rc %s\n%s" % (ran, rc, out))
    ran, rc, out, _s = hook_stage(parent, real, {}, vocab=NO_LIST)
    expect("without the local vocabulary a commit that stages nothing still says so", rc == 0 and said(out) == 1, "rc %s\n%s" % (rc, out))
    ran, rc, out, _s = hook_stage(parent, real, {"README.md": "two\n"}, vocab=NO_LIST, checker="print('1 checks, 1 failed')\nimport sys\nsys.exit(1)\n")
    expect("without the local vocabulary a commit the full check refuses is still refused, and still told", rc == 1 and said(out) == 1, "rc %s\n%s" % (rc, out))

    def at_default(make):
        def go(repo):
            os.makedirs(os.path.join(repo, ".git", "sdr"), exist_ok=True)
            make(os.path.join(repo, ".git", "sdr", "scrub-vocabulary.json"))
        return go

    def garbage(path):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("not a list\n")
    ran, rc, out, _s = hook_stage(parent, real, {"docs/x.md": clean}, vocab=NO_LIST, prepare=at_default(garbage))
    expect("a garbage file at the default place of the repository refuses the commit: broken is not absent, and nothing is warned",
           rc == 1 and said(out) == 0 and "could not be judged" in out, "rc %s\n%s" % (rc, out))
    ran, rc, out, _s = hook_stage(parent, real, {"docs/x.md": clean}, vocab=NO_LIST, prepare=at_default(lambda path: os.symlink("nowhere-at-all", path)))
    expect("a dangling link at the default place refuses the commit too", rc == 1 and said(out) == 0 and "could not be judged" in out, "rc %s\n%s" % (rc, out))
    def a_file_for_the_folder(repo):
        with open(os.path.join(repo, ".git", "sdr"), "w", encoding="utf-8") as fh:
            fh.write("not a folder\n")
    ran, rc, out, _s = hook_stage(parent, real, {"docs/x.md": clean}, vocab=NO_LIST, prepare=a_file_for_the_folder)
    expect("a regular file where the folder of the list should be refuses the commit: a folder that cannot be entered is broken, not absent (a file stands in for it where the process is root)",
           rc == 1 and said(out) == 0 and "could not be judged" in out, "rc %s\n%s" % (rc, out))
    ran, rc, out, _s = hook_stage(parent, real, {"docs/x.md": clean}, vocab=os.path.join(parent, "no-such-list.json"))
    expect("a variable that names a path that does not exist refuses the commit", rc == 1 and said(out) == 0 and "does not exist" in out, "rc %s\n%s" % (rc, out))
    ran, rc, out, _s = hook_stage(parent, real, {"docs/x.md": clean}, vocab="")
    expect("a variable that is set and empty refuses the commit", rc == 1 and said(out) == 0 and "could not be judged" in out, "rc %s\n%s" % (rc, out))
    some = os.path.join(parent, "handed-over.json")
    garbage(some)
    ran, rc, out, _s = hook_stage(parent, real, {"README.md": "two\n"}, vocab=some, checker=CHECKER_NOT_RUN)
    expect("with a vocabulary handed over, a step that says NOT RUN refuses the commit (a check judged without the file the hook found)",
           rc == 1 and ran and "although this hook found the local vocabulary" in out, "full check ran %s rc %s\n%s" % (ran, rc, out))
    trusting = real.replace("""grep -qiF 'not run (no local vocabulary)' <<<"$all_out\"""", "false")
    ran, rc, out, _s = hook_stage(parent, trusting, {"README.md": "two\n"}, vocab=some, checker=CHECKER_NOT_RUN)
    expect("a planted hook that does not look for a NOT RUN line lets that commit through (the case sees it)", trusting != real and rc == 0, "rc %s" % rc)
    silent = real.replace('[[ "$vocab_state" == absent ]] && echo "$no_vocab_line" >&2', ":")
    ran, rc, out, _s = hook_stage(parent, silent, {"docs/x.md": clean}, vocab=NO_LIST)
    expect("a planted hook that drops the warning passes the commit without a word (the case sees it)", silent != real and rc == 0 and said(out) == 0, "rc %s\n%s" % (rc, out))
    eager = real.replace('if [[ "$vocab_state" == present && -f "$scrub" ]]; then', 'if [[ -f "$scrub" ]]; then')
    ran, rc, out, scrubbed = hook_stage(parent, eager, {"docs/x.md": clean}, vocab=NO_LIST, scrub=SCRUB_STUB)
    expect("a planted hook that still starts the scrub without the local vocabulary is seen: the stub scrub leaves its mark", eager != real and scrubbed, "scrub ran %s rc %s" % (scrubbed, rc))
    careless = real.replace('if [[ -e "$common/sdr/scrub-vocabulary.json" || -L "$common/sdr/scrub-vocabulary.json" ]]; then', 'if [[ -e "$common/sdr/scrub-vocabulary.json" ]]; then')
    ran, rc, out, _s = hook_stage(parent, careless, {"docs/x.md": clean}, vocab=NO_LIST, prepare=at_default(lambda path: os.symlink("nowhere-at-all", path)))
    expect("a planted hook that tests the default place with -e alone reads a dangling link as no list and passes the commit (the case sees it)",
           careless != real and rc == 0 and said(out) == 1, "rc %s\n%s" % (rc, out))


def gate_runs_guards(parent, cond, old_file, new_file):
    """Whether the release gate's guards condition (a bash test, read from bump-version.sh) holds in a tree that has the guards script and the given fixture files."""
    root = os.path.join(parent, "gate-%d" % total[0])
    for rel in ("scripts/check-conversion-guards.py", old_file, new_file):
        if rel:
            os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
            with open(os.path.join(root, rel), "w", encoding="utf-8") as fh:
                fh.write("x\n")
    p = BOUNDED.run_group(["bash", "-c", 'REPO_ROOT="$1"; guards="$REPO_ROOT/scripts/check-conversion-guards.py"; if %s; then echo yes; else echo no; fi' % cond, "x", root],
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    return p.stdout.strip() == "yes"


def release_gate_cases(parent):
    with open(os.path.join(ROOT, "scripts", "bump-version.sh"), encoding="utf-8") as fh:
        text = fh.read()
    start = text.find('if [[ -f "$guards" &&')
    cond = text[start + 3:text.find("; then", start)] if start >= 0 else ""
    new, old = "scripts/fixtures/conversion/state/docs/ROADMAP.md", "benchmark/fixture/state/docs/ROADMAP.md"
    expect("the release gate runs the conversion guards when the old state fixture is there", bool(cond) and gate_runs_guards(parent, cond, old, None), cond)
    expect("the release gate runs the conversion guards when the new state fixture is there", bool(cond) and gate_runs_guards(parent, cond, None, new))
    expect("the release gate skips the conversion guards when neither state fixture is there", bool(cond) and not gate_runs_guards(parent, cond, None, None))
    only_new = cond.replace(' || -f "$REPO_ROOT/%s"' % old, "")
    expect("a planted release gate that checks only the new fixture path skips the guards on a tree with the old one (the case sees it)", only_new != cond and not gate_runs_guards(parent, only_new, old, None))
    stale = '[[ -f "$guards" && -d "$REPO_ROOT/benchmark/fixture/state" ]]'
    expect("a planted release gate that checks only the old directory skips the guards on a tree with the new fixture (the case sees it)", not gate_runs_guards(parent, stale, None, new))


def main():
    with open(HOOK, encoding="utf-8") as fh:
        real = fh.read()
    n_trigger = real.count(TRIGGER)
    suite = loader().Suite()   # the list of the repository that holds this script, resolved once; its path reaches the hooks through the variable
    parent = tempfile.mkdtemp(prefix="hook-guards-")
    try:
        expect("the hook's guard trigger is present once and names scripts/fixtures/conversion/ and not the old benchmark path", n_trigger == 1 and OLD_TRIGGER not in real, "found %d" % n_trigger)
        for rel, what in (("scripts/fixtures/conversion/state/docs/ROADMAP.md", "a staged change under scripts/fixtures/conversion/"),
                          ("scripts/convert-to-multi.py", "a staged change to scripts/convert-to-multi.py"),
                          ("scripts/check-conversion-guards.py", "a staged change to scripts/check-conversion-guards.py")):
            ran, rc, out = hook_runs_guards(parent, real, rel)
            expect("the hook runs the conversion guards on " + what, ran and rc == 0, "ran %s rc %s\n%s" % (ran, rc, out))
        for rel in ("benchmark/fixture/state/docs/ROADMAP.md", "benchmark/README.md"):
            ran, rc, out = hook_runs_guards(parent, real, rel)
            expect("the hook does not run the conversion guards on a staged change to " + rel, not ran and rc == 0, "ran %s rc %s\n%s" % (ran, rc, out))
        old = real.replace(TRIGGER, OLD_TRIGGER)
        ran, _rc, _o = hook_runs_guards(parent, old, "scripts/fixtures/conversion/state/docs/ROADMAP.md")
        expect("a planted hook that still names only benchmark/fixture/state/ does not run the guards for scripts/fixtures/conversion/ (the case sees it)", not ran)
        broad = real.replace(TRIGGER, BROAD_TRIGGER)
        ran, _rc, _o = hook_runs_guards(parent, broad, "benchmark/README.md")
        expect("a planted hook that names benchmark/ runs the guards for a benchmark change (the case sees it)", ran)
        ran, rc, out = hook_runs_guards(parent, real, "scripts/convert-to-multi.py", GUARDS_NO_VERDICT)
        expect("the hook refuses guards that exit 0 and print no verdict line", ran and rc == 1, "ran %s rc %s\n%s" % (ran, rc, out))
        ran, rc, out = hook_runs_guards(parent, real, "scripts/convert-to-multi.py", GUARDS + "print('3 guards, 1 failed')\nimport sys\nsys.exit(1)\n")
        expect("the hook refuses guards that report a failed guard", ran and rc == 1, "ran %s rc %s\n%s" % (ran, rc, out))
        loose = real.replace("grep -qE '^[0-9]+ guards, 0 failed' <<<\"$guard_out\"", "true")
        ran, rc, out = hook_runs_guards(parent, loose, "scripts/convert-to-multi.py", GUARDS_NO_VERDICT)
        expect("a planted hook that trusts the guards' exit code accepts a run with no verdict line (the case sees it)", loose != real and rc == 0, "rc %s" % rc)
        release_gate_cases(parent)
        scrub_cases(parent, real, suite)
        state_cases(parent, real)
    finally:
        shutil.rmtree(parent, ignore_errors=True)
        BOUNDED.sweep()
    refused = suite.close()
    print("\n%d cases, %d failed" % (total[0], len(failures)))
    return 1 if failures or refused else 0


if __name__ == "__main__":
    with sdrlib.git_isolation():  # the hook's repositories are their own, whatever the caller's GIT_* and TMPDIR are
        sys.exit(main())
