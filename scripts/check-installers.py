#!/usr/bin/env python3
# Layer: maintainer
"""Run install.sh (and install.ps1, when PowerShell is there) against release archives built from this working tree.

Maintainer tooling, not shipped. Why it exists: the installer is the one place where a project's local change to its
copy of the skill is replaced for good, and nothing exercised it. The scenarios below plant the shapes that matter:
a copy that is the release it claims to be, a copy with a modified file and an added one, a version with no archive,
a copy with no version at all, a fresh install, and a non-interactive shell. No network: SDR_ARCHIVE_BASE points at a
folder of archives built here (a "current" one from the working tree, and an "old release" one with a different
version and a different plan-pipeline.py, so the installed copy and the new one are not the same).

    python3 scripts/check-installers.py

THREAT MODEL. The installers are written by the maintainer. Their hostile inputs are (a) the project folder they run in (a cloned repository: file and folder names, the
frontmatter of an installed copy's SKILL.md, user-modified files), (b) the release archive (only the files the release lists are installed) and (c) the environment (PATH,
environment variables, exported shell functions). A hostile maintainer is OUT of scope. The sentinel stubs below and the static scan of scripts/invariants/installer_text.py
are a TRIPWIRE against someone adding a command, or an unfiltered print, by accident; they are not a proof against an editor who means harm, and nobody should try to make
them complete against every shell or PowerShell evasion form (five looks in a row found one more: the answer was to delete features, not to add guards).

Every run of an installer here is under stubs of the programs an install could use (uvx, uv, pip, pip3, pipx, git, wget, a package runner, apt-get, apt, brew, sudo, npm, snap, ssh, winget, choco and more, specify, curl to a
non-file address, python for anything but `-I -c`), on a toolbox that is an ALLOWLIST of the few programs the installers use (everything else is `command not found`) that write a sentinel when executed; the scenarios reach every branch of both installers on purpose
(the BRANCHES table and the branch-coverage lines at the end), an `eval` / Invoke-Expression is planted in each of them and the sentinel must
show it, and the installers hold no pin and no pin reader (they print a pointer to the seeder's preflight). HOME and TMPDIR are folders of the scratch area
for every run, so nothing here touches a real path.

Exit 0: every scenario held. 1: one did not. A missing PowerShell is reported and skipped, never a pass for it.
"""

import filecmp
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OLD = "0.1.0"
failures = []


def _load_bounded():
    """Bounded runs that kill the whole process group (a hung diff under bash outlived the 60 s bound, as an orphan, when only the direct child was killed)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("sdr_bounded", os.path.join(HERE, "fixtures", "pipeline", "bounded.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BOUNDED = _load_bounded()
popen_group = BOUNDED.popen_group
bounded_run_group = BOUNDED.run_group  # run_bounded's: a TimeoutExpired is its signal (None), so it is not the recording wrapper below

# Every ceiling of this suite follows the owner's empirical rule for a time ceiling, measured and never guessed:
#     ceiling = roundUp(max(2.5 x worst observed wall, 3 x median)), floor 60 s, never lowered.
# The worst wall of a small step (a `--help`, a pasted command, the death of a signalled installer) under a load average of 21-26 was
# above 60 s once (a full run died at the signalled-installer step 'sh-trap-20.sh'); 120 s is taken as that worst, hence 2.5 x 120 = 300 s
# for a step that runs an installer, and 150 s (2.5 x 60) for a step that only runs a small command. A whole installer run keeps the 300 s
# it had, widened to 750 (2.5 x 300). A real hang is still found, only later: a generous ceiling costs nothing, a tight one costs re-runs.
# Measured 2026-11-19 on this machine (one full run of the suite with every step timed, load average 20 to 43; deliberate 30 s plant hangs and 2 s ceiling cases left out): a whole installer run
# (STEP_FULL) worst 5.5 s, median 0.8 s (455 runs); a step that runs an installer (STEP_INSTALL) worst 2.5 s, median 1.1 s (47 runs; the communicate of a signalled installer worst 1.0 s, 16);
# a small command (STEP_SMALL) worst 2.0 s, median 0.0 s (61); a pseudo-terminal run (STEP_TERMINAL) worst 2.1 s, median 1.0 s (10); a wait for a stub's marker worst 1.1 s, median 0.8 s (14).
# By the rule every one of them is the floor, 60 s; no constant is below it and none is lowered ("never lowered"): the one step seen above 60 s was at load 21-26 in an earlier run and
# did not recur in this one (not measured again, so the figure stays the earlier one: 120 s taken as the worst, hence the constants above).
STEP_SMALL = 150      # one small command: `--help`, a pasted removal or move
STEP_INSTALL = 300    # one installer run that is not a whole install; a signalled installer's death; one of two concurrent installs
STEP_FULL = 750       # one whole installer run
STEP_TERMINAL = 450   # one run under a pseudo-terminal (was 180)
# A case that stages two processes (one holds a stub, the other is judged) waits for the stub's marker for as long as a step may last, and the stub waits for the case's `release` file
# for longer than the longest thing the case does in between: STEP_MARKER = STEP_INSTALL (the marker is written by a step that is itself an installer run), STEP_PAUSE = STEP_INSTALL +
# STEP_MARGIN (A's stub must still be there when B, which may take a whole STEP_INSTALL, has been judged; the margin is the floor of the rule, 60 s). A bound below these lets a load-slow
# B see A already gone (P-F25). The stub reads its bound as text from the environment: PAUSE_BOUND is that text.
STEP_MARKER = STEP_INSTALL
STEP_MARGIN = 60
STEP_PAUSE = STEP_INSTALL + STEP_MARGIN
PAUSE_BOUND = str(STEP_PAUSE)


def _timed_out(what, secs):
    """A step that passed its ceiling is ONE failed case that names it, never a traceback that ends the suite."""
    expect("%s: the step finished inside its ceiling of %s s" % (what, secs), False, "timed out after %s s: its process group was killed" % secs)


def run_group(argv, timeout=None, _report=None, **kw):
    """BOUNDED.run_group, but a TimeoutExpired is recorded as a failed case (named by the calling case function) and the caller gets a
    CompletedProcess with exit 124 and empty output, so what it asserts next fails on its own instead of raising."""
    try:
        return BOUNDED.run_group(argv, timeout=timeout, **kw)
    except subprocess.TimeoutExpired as e:
        import inspect
        (_report or _timed_out)("%s (%s)" % (inspect.stack()[1].function, os.path.basename(str(argv[-1]))[:40]), timeout)
        empty = "" if kw.get("text") else b""
        return subprocess.CompletedProcess(argv, 124, empty, empty)


def finish(proc, secs, what, _report=None):
    """proc.communicate(timeout=secs) that kills the process group by its exact pid at the ceiling and records ONE failed case."""
    try:
        return proc.communicate(timeout=secs)
    except subprocess.TimeoutExpired:
        BOUNDED.kill_group(proc)
        try:
            proc.communicate(timeout=BOUNDED.WAIT_S)
        except subprocess.TimeoutExpired:
            pass
        (_report or _timed_out)(what, secs)
        return "", ""


def expect(name, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + name + ("" if cond or not detail else "\n         " + detail.replace("\n", "\n         ")))
    if not cond:
        failures.append(name)


def load_residue(vocab):
    """The residue tool's patterns for the local list of retired names (this file holds none)."""
    import importlib.util
    path = os.path.join(ROOT, "scripts", "fixtures", "pipeline", "residue.py")
    spec = importlib.util.spec_from_file_location("sdr_residue", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.Residue(vocab)


def vocab_suite():
    """The loader's bookkeeping for the cases that need a retired name (the list of the repository that holds this script, never the working directory's)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("sdr_installers_vocab", os.path.join(ROOT, "scripts", "invariants", "_vocab.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.Suite()




def after_listing(out):
    """The printed text after the 'Installed:' file listing (the prerequisite report and the next steps): the listing names
    the payload files, which the arrays and residue.py's payload group already hold to the removed words."""
    i = out.find("Prerequisites for Spec Kit")
    return out[i:] if i >= 0 else out


def seam_failures(installed_scripts, cwd):
    """The seam: every installed .py that carries the sdrlib bootstrap must start from the installed copy. Returns
    (importers, failures); `--help` exits 0 at once and runs the bootstrap's `import sdrlib`. Zero importers is a failure
    reported by the caller, never a skip."""
    importers, failures = [], []
    for name in sorted(os.listdir(installed_scripts)):
        if not name.endswith(".py") or name == "sdrlib.py":
            continue
        if not re.search(r"^    import sdrlib$", open(os.path.join(installed_scripts, name), encoding="utf-8").read(), re.M):
            continue
        importers.append(name)
        r = run_group([sys.executable, "-I", os.path.join(installed_scripts, name), "--help"], cwd=cwd, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=STEP_SMALL)
        if r.returncode != 0:
            failures.append("FAIL %s: exit %s %s" % (name, r.returncode, (r.stderr or r.stdout).strip()[:200]))
    return importers, failures


def required(kind):
    sh = open(os.path.join(ROOT, "install.sh"), encoding="utf-8").read()
    return re.search(r"REQUIRED_%s=\(([^)]*)\)" % kind, sh).group(1).split()


def current_version():
    m = re.search(r'^\s*version:\s*"([^"]+)"', open(os.path.join(ROOT, "SKILL.md"), encoding="utf-8").read(), re.M)
    return m.group(1)


def build_tree(dest, version, old):
    """SKILL.md, references/ and scripts/ of the working tree under dest; the old release differs in version and in
    one script, so a copy installed from it is not the current one."""
    os.makedirs(dest)
    skill = open(os.path.join(ROOT, "SKILL.md"), encoding="utf-8").read()
    skill = re.sub(r'(^\s*version:\s*")[^"]+(")', r"\g<1>%s\g<2>" % version, skill, count=1, flags=re.M)
    open(os.path.join(dest, "SKILL.md"), "w", encoding="utf-8").write(skill)
    # The payload is what the installers list (the same REQUIRED_* lists check-consistency.py holds to the disk), so an
    # archive carries what a release ships and a script missing from the lists cannot hide behind a whole-folder copy.
    os.makedirs(os.path.join(dest, "references"))
    os.makedirs(os.path.join(dest, "scripts"))
    for ref in required("REFS"):
        shutil.copy(os.path.join(ROOT, "references", ref), os.path.join(dest, "references", ref))
    for scr in required("SCRIPTS"):
        shutil.copy(os.path.join(ROOT, "scripts", scr), os.path.join(dest, "scripts", scr))
    if old:
        with open(os.path.join(dest, "scripts", "plan-pipeline.py"), "a", encoding="utf-8") as fh:
            fh.write("\n# release %s\n" % version)


def archive(tree, base, kind, ref, prefix):
    """tree -> <base>/<kind>/<ref>.tar.gz and .zip with the top folder GitHub gives (Spec-Driven-Roadmap-<...>)."""
    os.makedirs(os.path.join(base, kind), exist_ok=True)
    with tarfile.open(os.path.join(base, kind, ref + ".tar.gz"), "w:gz") as t:
        t.add(tree, arcname=prefix)
    with zipfile.ZipFile(os.path.join(base, kind, ref + ".zip"), "w", zipfile.ZIP_DEFLATED) as z:
        for dp, _d, fs in os.walk(tree):
            for f in fs:
                full = os.path.join(dp, f)
                z.write(full, os.path.join(prefix, os.path.relpath(full, tree)))


def digest(folder):
    h = hashlib.sha256()
    for dp, _d, fs in sorted(os.walk(folder)):
        for f in sorted(fs):
            p = os.path.join(dp, f)
            h.update(os.path.relpath(p, folder).encode())
            h.update(open(p, "rb").read())
    return h.hexdigest()


def installed_copy(proj, old_tree, version=None, patch=False):
    dest = os.path.join(proj, ".claude", "skills", "spec-driven-roadmap")
    os.makedirs(os.path.join(dest, "scripts"))
    shutil.copy(os.path.join(old_tree, "SKILL.md"), dest)
    shutil.copytree(os.path.join(old_tree, "references"), os.path.join(dest, "references"))
    for scr in required("SCRIPTS"):
        shutil.copy(os.path.join(old_tree, "scripts", scr), os.path.join(dest, "scripts"))
    if version is not None:
        s = open(os.path.join(dest, "SKILL.md"), encoding="utf-8").read()
        s = re.sub(r'(^\s*version:\s*")[^"]+(")', r"\g<1>%s\g<2>" % version, s, count=1, flags=re.M) if version else re.sub(r"^\s*version:.*\n", "", s, count=1, flags=re.M)
        open(os.path.join(dest, "SKILL.md"), "w", encoding="utf-8").write(s)
    if patch:
        with open(os.path.join(dest, "scripts", "plan-pipeline.py"), "a", encoding="utf-8") as fh:
            fh.write("\n# a fix this project needed before a release had it\n")
        open(os.path.join(dest, "scripts", "extra-local.py"), "w", encoding="utf-8").write("print('mine')\n")
    return dest


def plant_edge_cases(dest):
    """Local changes the first release of --check never saw (review of 3.49.0, run through both installers): a dotfile the
    project added, a modified file emptied to nothing, and a case-only edit."""
    open(os.path.join(dest, ".hidden-note"), "w", encoding="utf-8").write("mine\n")
    open(os.path.join(dest, "scripts", "plan-pipeline.py"), "w", encoding="utf-8").close()
    path = os.path.join(dest, "scripts", "status-block.py")
    body = open(path, encoding="utf-8").read()
    open(path, "w", encoding="utf-8", newline="").write(body.replace("def ", "DEF ", 1))


def with_bom(dest):
    path = os.path.join(dest, "SKILL.md")
    body = open(path, "rb").read()  # read first: opening for writing truncates
    open(path, "wb").write(b"\xef\xbb\xbf" + body)


def edge_expectations(label, r, diff_marker):
    expect("%s: a dotfile the project added is listed" % label, re.search(r"added\s+\.hidden-note", r.stdout), r.stdout + r.stderr)
    expect("%s: a file emptied to nothing is listed and its diff does not crash the check" % label,
           re.search(r"modified scripts/plan-pipeline\.py", r.stdout) and r.returncode == 0 and "nothing was changed" in r.stdout, r.stdout + r.stderr)
    expect("%s: a case-only edit shows in the diff" % label, diff_marker in r.stdout, r.stdout + r.stderr)


# ---------------------------------------------------------------------------------------------------------------------
# Every run of an installer in this file goes through run(), and run() puts stubs first on a PATH of its own: the installers
# PRINT the Spec Kit install command and never RUN it, and a scenario that only reads their text cannot see an `eval` (or
# Invoke-Expression) in a branch it never reaches. So the sentinel is armed in EVERY run, and branches are reached on purpose
# (BRANCHES below names each one with the line of output that proves it was reached; the coverage check at the end fails on a
# branch no run reached, and on an installer whose count of conditionals no longer matches the table).
#   * fake uvx, uv, pip, pip3, pipx, git, wget, a package runner and specify write a sentinel line when executed (specify only as `specify
#     --version`, the documented probe, which has a sentinel of its own);
#   * python3 and python run the real interpreter for `-c <code>` only (the version test and the pin reader the installers
#     own) and write a sentinel for anything else (`python3 -m pip ...`, `python3 script.py`);
#   * curl runs the real curl for a file:// URL only (an http URL is a sentinel, so a planted `curl ... | sh` cannot reach out);
#   * the rest of PATH is a folder of links to the system programs minus all of those, so "no uv", "no specify", "python
#     missing", "python 3.10", "no curl" and "no tar" are real states and not accidents of this machine's PATH.
# Nothing here names a system path as a target: the stubs append a line under a sentinel folder, HOME and TMPDIR are folders of
# the scratch area, and the links point at programs, never at data.
# ---------------------------------------------------------------------------------------------------------------------
SYSTEM_BINS = ("/usr/local/bin", "/usr/bin", "/bin")
PYEXE = "/usr/bin/python3" if os.access("/usr/bin/python3", os.X_OK) else sys.executable  # the stubs run THIS python: a user other than root (the unreadable-folder case) must be able to start it
# The toolbox is an ALLOWLIST (3.51.0 round P3-F3: a toolbox of "every program of the system but twelve" let `apt-get --version`, `brew`, `sudo`,
# `npm`, `snap` and `ssh` run for real inside this suite, and a planted `apt-get --version` survived). A program is in the PATH of a run only when it
# is listed here; everything else is "command not found". `ALLOWED_PROGRAMS` is what install.sh uses (the test `command_words` below extracts every
# command word of both installers and fails when one is not here, is not a builtin and is not an installer function); `PWSH_PROGRAMS` is what the
# PowerShell host itself needs from PATH to start and to run a script (found by running it).
ALLOWED_PROGRAMS = frozenset(("bash", "sh", "cat", "cp", "mv", "rm", "mkdir", "mktemp", "chmod", "find", "sort", "cmp", "diff", "head", "tail", "wc", "tr", "dirname", "tar", "gzip", "rmdir"))
PWSH_PROGRAMS = frozenset(("uname", "ls", "readlink", "env", "sed", "grep", "dirname", "basename", "id", "whoami", "stty", "tput", "locale", "getent", "ldd", "sleep", "date"))
NEVER_PROGRAMS = frozenset(("python3", "python", "py", "pip", "pip3", "pipx", "git", "wget", "curl", "uv", "uvx", "specify"))
# git stays a sentinel stub: install.ps1 calls `git --exec-path` only on Windows (its python3-in-Git-Bash check), and this suite runs PowerShell on Linux, where
# that check is skipped; a run of this suite on native Windows would first have to allow and name that one call.
# One more program gets a sentinel stub and is never a plain link: a package runner whose name is an entry of the local list of retired names (the old
# install command began with it), so this file does not hold it. main() reads it into RUNNER; on a machine without the list it has no stub, and the
# two cases that plant a run of it are NOT RUN.
RUNNER = []
SUITE = []                               # the loader's bookkeeping for the cases that need a retired name (one entry, set by main())
SENTINEL_STUBS = ("uvx", "pip", "pip3", "pipx", "git", "wget", "apt-get", "apt", "brew", "sudo", "npm", "snap", "ssh", "winget", "choco", "dnf", "yum", "apk", "pacman", "zypper", "doas", "su", "scp", "rsync", "nc", "telnet", "ftp")
HITS = []                                # (what ran, which stubs wrote a sentinel) for every recorded run that executed one
OUTPUTS = {"sh": [], "ps1": []}          # the output of every recorded run, by installer: the coverage check reads these
STATE = {"tmp": None, "count": 0, "toolboxes": {}}


def system_program(name):
    for d in SYSTEM_BINS:
        p = os.path.join(d, name)
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


def toolbox(with_tar, shell="sh"):
    """A folder of links to the ALLOWED programs only (and without tar when it is to be missing). PowerShell gets the few more its host needs."""
    key = (with_tar, shell)
    if key not in STATE["toolboxes"]:
        box = os.path.join(STATE["tmp"], "toolbox-%s-%s" % ("tar" if with_tar else "no-tar", shell))
        os.makedirs(box)
        wanted = ALLOWED_PROGRAMS | (PWSH_PROGRAMS if shell == "ps1" else frozenset())
        for d in SYSTEM_BINS:
            for name in sorted(wanted):
                p = os.path.join(d, name)
                link = os.path.join(box, name)
                if (name == "tar" and not with_tar) or os.path.lexists(link) or not (os.path.isfile(p) and os.access(p, os.X_OK)):
                    continue
                os.symlink(p, link)
        STATE["toolboxes"][key] = box
    return STATE["toolboxes"][key]


# What a pausing stub runs (P-23b): it waits for an EVENT, the file `release` in the sentinel folder, with a generous bound (argv[1] seconds) and nothing else. A stub never sleeps for a
# fixed time that a loaded machine could outrun: the case that paused it signals or releases it, and is told when it has paused by a marker file the stub wrote first.
WAIT_CODE = "import os, sys, time\nfor _ in range(int(float(sys.argv[1]) * 20)):\n    if os.path.exists(sys.argv[2]):\n        break\n    time.sleep(0.05)"


def wait_marker(path, secs=STEP_MARKER):
    """True once `path` exists (polled every 50 ms), False when the bound passes: the one place a case waits for a stub. An assertion built on it says 'the marker was reached'."""
    import time
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if os.path.exists(path):
            return True
        time.sleep(0.05)
    return False


def write_stub(path, body):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("#!/bin/sh\n" + body.replace("$STUB_WAIT", WAIT_CODE))
    os.chmod(path, 0o755)


def scenario_env(tag, uv=True, specify=True, py="new", curl=True, tar=True, extra=None, shell="sh", allow=()):
    """(environment, sentinel folder) of one run. py is "new" (the real interpreter for `-I -c` only), "old" (answers the 3.11 test with failure, still
    reads the pin), "raw" (the real interpreter for ANY arguments, so an installer that forgot -I shows what the current folder can make it run) or "none"
    (no python at all). `allow` names more programs to link into the toolbox (a planted installer that needs sed to show an injection). A fresh folder of
    stubs, sentinels and HOME for every call."""
    tmp = STATE["tmp"]
    STATE["count"] += 1
    stubs, sent, home, tdir = (os.path.join(tmp, "run%03d-%s-%s" % (STATE["count"], tag, d)) for d in ("stubs", "sentinels", "home", "tmp"))
    for d in (stubs, sent, home, tdir):
        os.makedirs(d)
        os.chmod(d, 0o777)
    for name in SENTINEL_STUBS + tuple(RUNNER) + (("uv",) if uv else ()):
        write_stub(os.path.join(stubs, name), 'echo "$0 $*" >> "$SDR_SENTINELS/ran-%s"\nexit 0\n' % name)
    # stubs that slow, pause or fail a REAL program on request (the lock, the signal and the fail-closed cases): they exec the real one for everything else
    write_stub(os.path.join(stubs, "chmod"), 'if [ -n "${SDR_SLOW-}" ] && [ ! -f "$SDR_SENTINELS/slept" ]; then : > "$SDR_SENTINELS/slept"; "%s" -c "$STUB_WAIT" "$SDR_SLOW" "$SDR_SENTINELS/release"; fi\nexec "%s" "$@"\n' % (PYEXE, system_program("chmod")))
    write_stub(os.path.join(stubs, "mv"), 'n=$(cat "$SDR_SENTINELS/mvcount" 2>/dev/null || echo 0); n=$((n + 1)); echo "$n" > "$SDR_SENTINELS/mvcount"\nif [ "$n" = 2 ] && [ -n "${SDR_MV_PAUSE-}" ]; then : > "$SDR_SENTINELS/mv-paused"; "%s" -c "$STUB_WAIT" "$SDR_MV_PAUSE" "$SDR_SENTINELS/release"; fi\nexec "%s" "$@"\n' % (PYEXE, system_program("mv")))
    write_stub(os.path.join(stubs, "rm"), 'for a; do :; done\ncase "$*" in *.old.*) if [ -n "${SDR_RM_PAUSE-}" ] && [ -e "$a" ]; then : > "$SDR_SENTINELS/rm-paused"; "%s" -c "$STUB_WAIT" "$SDR_RM_PAUSE" "$SDR_SENTINELS/release"; fi;; esac\ncase "$*" in */tmp.*) if [ -n "${SDR_RM_PAUSE_TMP-}" ]; then for b; do case "$b" in */tmp.*) if [ -e "$b" ]; then : > "$SDR_SENTINELS/rm-paused"; "%s" -c "$STUB_WAIT" "$SDR_RM_PAUSE_TMP" "$SDR_SENTINELS/release"; fi;; esac; done; fi;; esac\nexec "%s" "$@"\n' % (PYEXE, PYEXE, system_program("rm")))
    write_stub(os.path.join(stubs, "find"), 'case " $* " in *" -links "*) if [ -n "${SDR_FIND_FAIL-}" ]; then exit 2; fi;; esac\nexec "%s" "$@"\n' % system_program("find"))
    if specify:
        write_stub(os.path.join(stubs, "specify"), 'echo "$0 $*" >> "$SDR_SENTINELS/ran-specify"\nexit 0\n')  # the installers never run it: any execution, `--version` included, is a sentinel
    if py == "raw":
        for name in ("python3", "python"):
            write_stub(os.path.join(stubs, name), 'exec "%s" "$@"\n' % PYEXE)
    elif py != "none":
        old = 'case "$3" in *version_info*) exit 1;; esac\n    ' if py == "old" else ""
        for name in ("python3", "python"):  # only `-I -c <code>` (isolated mode: the folder the installer runs in is never searched for modules) runs
            write_stub(os.path.join(stubs, name), 'if [ "$1" = "-I" ] && [ "$2" = "-c" ]; then\n    %sexec "%s" "$@"\nfi\necho "$0 $*" >> "$SDR_SENTINELS/ran-%s"\nexit 0\n' % (old, PYEXE, name))
    if curl:
        write_stub(os.path.join(stubs, "curl"), 'for a in "$@"; do case "$a" in *://*) case "$a" in file://*) ;; *) echo "$0 $*" >> "$SDR_SENTINELS/ran-curl"; exit 22 ;; esac ;; esac; done\n'
                   'exec "%s" "$@"\n' % system_program("curl"))
    env = {k: v for k, v in os.environ.items() if k != "WSL_DISTRO_NAME"}
    box = toolbox(tar, shell)
    if allow:
        box = os.path.join(tmp, "toolbox-%03d-extra" % STATE["count"])
        os.makedirs(box)
        for name in os.listdir(toolbox(tar, shell)):
            os.symlink(os.path.join(toolbox(tar, shell), name), os.path.join(box, name))
        for name in allow:
            os.symlink(system_program(name), os.path.join(box, name))
    env.update({"PATH": stubs + os.pathsep + box, "SDR_SENTINELS": sent, "HOME": home, "TMPDIR": tdir})
    env.update(extra or {})
    return env, sent


def programs_run(sent):
    return sorted(n for n in os.listdir(sent) if n.startswith("ran-"))


def archive_url(base):
    """The SDR_ARCHIVE_BASE of a folder of archives: file://<base> on POSIX, file:///C:/... on Windows (install.ps1 accepts a drive letter for file:// only, with
    forward slashes; this suite runs on Linux today, so the Windows form only removes one obstacle to running it there)."""
    return "file:///" + base.replace("\\", "/") if os.name == "nt" else "file://" + base


def run(cmd, cwd, base, extra_env=None, record=True, scen=None, **kw):
    """One installer run, always under the stubs. extra_env with a SDR_SENTINELS key is a complete environment built by scenario_env;
    scen = keyword arguments of scenario_env otherwise (the default state has uv, specify and a new python). record=False is for runs
    of a PLANTED installer, whose output must not count as coverage and whose sentinels are expected."""
    if extra_env and "SDR_SENTINELS" in extra_env:
        env, sent = dict(extra_env), extra_env["SDR_SENTINELS"]
    else:
        env, sent = scenario_env("run", extra=extra_env, shell="ps1" if "-File" in cmd else "sh", **(scen or {}))
    env["SDR_ARCHIVE_BASE"] = archive_url(base)
    r = run_group(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="surrogateescape",
                       start_new_session=True, timeout=STEP_FULL, **kw)  # no controlling terminal: /dev/tty cannot be opened; a run that hangs is a failure
    r.ran = programs_run(sent)
    if record:
        OUTPUTS["ps1" if "-File" in cmd else "sh"].append(r.stdout + r.stderr)
        if r.ran:
            HITS.append((" ".join(str(c) for c in cmd[-3:]), r.ran))
    return r


def never_runs(shell, tmp, base, tag, extra=None, record=True, **scen):
    """(rcs, ran, probed, outputs) for a fresh install, then --check, then --force, with the stubs first on PATH. `ran` lists the
    programs the installer executed other than the documented probe."""
    env, sent = scenario_env(tag, extra=extra, shell="ps1" if "-File" in shell else "sh", **scen)
    proj = os.path.join(tmp, tag + "-proj")
    os.makedirs(proj)
    flags = ("-Check", "-Force") if "-File" in shell else ("--check", "--force")
    results = [run(shell, proj, base, extra_env=env, record=record), run(shell + [flags[0]], proj, base, extra_env=env, record=record),
               run(shell + [flags[1]], proj, base, extra_env=env, record=record)]
    return [r.returncode for r in results], programs_run(sent), False, "\n".join(r.stdout + r.stderr for r in results)


def never_runs_ok(shell, tmp, base, tag, **scen):
    rcs, ran, probed, out = never_runs(shell, tmp, base, tag, **scen)
    return (not ran and rcs == [0, 0, 0]), "exit codes %s, programs run: %s\n%s" % (rcs, ran or "none", out)


def mutant(tmp, name, text, old, new):
    """A copy of an installer with `old` replaced by `new` (exactly one occurrence), written inside tmp; returns its path."""
    assert text.count(old) == 1, "plant anchor %r found %d times" % (old[:50], text.count(old))
    path = os.path.join(tmp, name)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text.replace(old, new))
    return path














def seeder_subcommands():
    """The subcommands scripts/speckit-seed.py registers with add_parser, read by `ast` (the seeder is never imported or run)."""
    import ast
    tree = ast.parse(open(os.path.join(ROOT, "scripts", "speckit-seed.py"), encoding="utf-8").read())
    return {n.args[0].value for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "add_parser" and n.args and isinstance(n.args[0], ast.Constant)}


PIN_SIGNS = ("SPECKIT_PIN", "INSTALL_ARGS", "github/spec-kit", "import ast", "uvx ")


def pin_signs(text):
    """What an installer must NOT contain any more: a pin, a command that installs Spec Kit, or the code that read the pin."""
    return [w for w in PIN_SIGNS if w in text] + re.findall(r"@v\d+\.\d+\.\d+", text)


def pointer_cases(prefix, shell_for, installer, tmp, base, tag, plants, fresh_out):
    """The Spec Kit text of an installer: it prints a POINTER to the seeder's preflight, never a pin or an install command, and runs nothing of it. `plants` maps a label
    to (old, new): a planted run of an install command put into a copy of the installer, which must make a stub write its sentinel."""
    text = open(installer, encoding="utf-8").read()
    ext = os.path.splitext(installer)[1]
    ok, detail = never_runs_ok(shell_for(installer), tmp, base, tag + "-clean")
    expect(prefix + "the installer never runs Spec Kit or specify (stubs of uvx, uv, pip and specify write a sentinel when run, `specify --version` included)", ok, detail)
    for label, (old, new) in sorted(plants.items()):
        name = "%s-%s" % (tag, label.replace(" ", "-"))
        _rcs, ran, _probed, out = never_runs(shell_for(mutant(tmp, name + ext, text, old, new)), tmp, base, name, record=False)
        expect(prefix + "a planted %s of an install command is caught" % label, bool(ran), "no stub ran:\n" + out)
    expect(prefix + "the installer text holds no Spec Kit pin, no install command and no code that reads a pin (no SPECKIT_PIN, INSTALL_ARGS, github/spec-kit, import ast, uvx, @v<number>)", not pin_signs(text), str(pin_signs(text)))
    for label, add in (("a pin literal", "# uvx --from git+https://github.com/github/spec-kit@v1.4.1"), ("a reader of the seeder", "# SPECKIT_PIN = read(seeder)"), ("an ast import", "# import ast")):
        planted = text.replace("THREAT MODEL.", add + "\nTHREAT MODEL.", 1) if "THREAT MODEL." in text else text
        expect(prefix + "the scan for a pin finds %s planted in a comment (the case sees it)" % label, bool(pin_signs(planted)))
    after = after_listing(fresh_out)
    m = re.search(r"speckit-seed\.py['\"]? (\w+) --root ", after)
    expect(prefix + "a fresh install prints a pointer `python3 <seeder> <subcommand> --root <project>` whose subcommand is one the seeder really registers (preflight)",
           bool(m) and m.group(1) in seeder_subcommands() and m.group(1) == "preflight", after[-600:])
    expect(prefix + "a fresh install prints no pin and no install command, and says the preflight installs nothing and that .specify/ is committed",
           not re.search(r"@v\d+\.\d+\.\d+|uvx |specify init", after) and "installs nothing" in after and "commit .specify/" in after and ".claude/skills/" in after, after[-600:])
    nocommit = os.path.join(tmp, "%s-nocommit%s" % (tag, ext))
    proj = os.path.join(tmp, tag + "-nocommit-proj")
    os.makedirs(proj)
    r = run(shell_for(mutant(tmp, "%s-nocommit-i%s" % (tag, ext), text, "commit .specify/ (the pipeline's", "keep .specify/ (the pipeline's")), proj, base, record=False)
    expect(prefix + "a planted installer without the commit .specify/ sentence is caught", r.returncode == 0 and "commit .specify/" not in r.stdout, r.stdout[-300:])


# ---------------------------------------------------------------------------------------------------------------------
# Round P3-F5: the control-byte matrix, the lock and the signals, the PATH inside the current folder and inside the installed copy, the cap of the printed list.
# Every attack stays inside the scratch area (the threat model: the folder, the archive and the environment are hostile; the maintainer is not).
# ---------------------------------------------------------------------------------------------------------------------
ESC_TEXT = "\x1b]8;;http://evil.example\x07x\x1b[2J\x07"


def dirty(text):
    """The control bytes (and any non-ASCII byte that is not one of the installers' own literal arrows, ticks and dashes) left in an output: [] when it is clean."""
    t = text
    for lit in ("\u2192", "\u2713", "\u2717", "\u2014", "\u2026"):
        t = t.replace(lit, "")
    return sorted({hex(ord(c)) for c in t if not (c in "\n\t" or " " <= c <= "~")})


def control_byte_matrix(kind, cmd, flag, tmp, base, old_tree):
    """Every SOURCE of text the installer prints (the frontmatter version of the installed copy and of the archive, the branch and archive-base variables, the folder name, the names
    and the content of the user's files, the diff, the unknown option) carries an ESC, a BEL and an OSC 8 hyperlink; no control byte may reach stdout or stderr."""
    label = "install.sh" if kind == "sh" else "install.ps1"
    rows = []

    def check(source, r, extra_ok=True):
        bad = dirty(r.stdout + r.stderr)
        rows.append((source, "clean" if not bad else "DIRTY %s" % bad))
        expect("%s: control-byte matrix: %s: no control byte reaches stdout or stderr" % (label, source), not bad and extra_ok, "bytes: %s\n%s" % (bad, repr((r.stdout + r.stderr)[-300:])))
    # the version of the installed copy (4 printed lines)
    proj = os.path.join(tmp, "%s-cb-version" % kind)
    os.makedirs(proj)
    installed_copy(proj, old_tree, version="1.0" + ESC_TEXT.replace(" ", ""))
    for extra in ([flag("check")], [flag("force")]):
        check("the version of the installed SKILL.md (%s)" % extra[0], run(cmd + extra, proj, base))
    # the version of the archive
    tree = os.path.join(tmp, "%s-cb-newtree" % kind)
    build_tree(tree, "1.0" + ESC_TEXT.replace(" ", ""), old=False)
    arch = os.path.join(tmp, "%s-cb-archives" % kind)
    archive(tree, arch, "heads", "main", "Spec-Driven-Roadmap-main")
    proj = os.path.join(tmp, "%s-cb-archive-version" % kind)
    os.makedirs(proj)
    check("the version of the archive's SKILL.md", run(cmd, proj, arch))
    # the environment
    proj = os.path.join(tmp, "%s-cb-env" % kind)
    os.makedirs(proj)
    env, _s = scenario_env("cbbranch", shell=kind)
    env["SDR_BRANCH"] = "main" + ESC_TEXT
    check("SDR_BRANCH", run(cmd, proj, base, extra_env=env))
    env, _s = scenario_env("cbbase", shell=kind)
    env["SDR_ARCHIVE_BASE"] = archive_url(base) + ESC_TEXT
    r = run(cmd, proj, base, extra_env=env)
    # run() overwrites SDR_ARCHIVE_BASE: call the installer directly with the dirty one
    r = run_group(cmd, cwd=proj, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="surrogateescape", start_new_session=True, timeout=STEP_INSTALL)
    check("SDR_ARCHIVE_BASE", r, extra_ok=r.returncode != 0)
    # the folder name, the names of the user's files, the diff content, the unknown option
    parent = os.path.join(tmp, "%s-cb-names" % kind)
    proj = os.path.join(parent, "dir" + ESC_TEXT.replace("/", "_"))
    os.makedirs(proj)
    dest = installed_copy(proj, old_tree, patch=True)
    open(os.path.join(dest, "scripts", "n" + ESC_TEXT.replace("/", "_") + ".md"), "w", encoding="utf-8", errors="surrogateescape").write("mine\n")
    with open(os.path.join(dest, "scripts", "plan-pipeline.py"), "a", encoding="utf-8") as fh:
        fh.write("# " + ESC_TEXT + "\n")
    check("the folder name, a file name and the content of a modified file (%s --diff)" % flag("check"), run(cmd + [flag("check"), flag("diff")], proj, base))
    check("the same with %s" % flag("force"), run(cmd + [flag("force")], proj, base))
    if kind == "sh":
        check("an unknown option", run(cmd + ["--bad" + ESC_TEXT], proj, base), extra_ok=True)
        text = open(os.path.join(ROOT, "install.sh"), encoding="utf-8").read()
        wsl = mutant(tmp, "sh-cb-wsl.sh", text, '"$PWD" == /mnt/[a-z]/*', '"$PWD" == /*')
        check("the WSL note (the folder name)", run(["bash", wsl], proj, base, extra_env=dict(scenario_env("cbwsl", shell="sh")[0], WSL_DISTRO_NAME="Test")))
    return rows


def control_byte_plants(kind, cmd_for, flag, installer, tmp, base, old_tree):
    label = "install.sh" if kind == "sh" else "install.ps1"
    text = open(installer, encoding="utf-8").read()
    ext = os.path.splitext(installer)[1]
    if kind == "sh":
        plants = (("shown passes everything through", '''shown()         { local t="$1"; printf '%s' "${t//[^[:print:]]/?}"; }''', '''shown()         { local t="$1"; printf '%s' "$t"; }''', "names"),
                  ("a version is not checked", '''[[ "$version" =~ ^[0-9A-Za-z.+-]{1,32}$ ]] || version=""''', "true", "version"),
                  ("the branch is not checked", '''[[ "$BRANCH" =~ ^[0-9A-Za-z._/-]{1,100}$ ]] ||''', "true ||", "branch"))
    else:
        plants = (("Get-Shown passes everything through", r"return ($t -replace '[^\x20-\x7e]', '?')", "return $t", "names"),
                  ("a version is not checked", r"if ($v -cmatch '^[0-9A-Za-z.+-]{1,32}\z') { return $v } else { return 'unknown' }", "return $v", "version"),
                  ("the branch is not checked", r"if ($Branch -cnotmatch '^[0-9A-Za-z._/-]{1,100}\z') {", "if ($false) {", "branch"))
    for n, (what, old, new, which) in enumerate(plants):
        copy = mutant(tmp, "%s-cbplant%d%s" % (kind, n, ext), text, old, new)
        proj = os.path.join(tmp, "%s-cbplant%d" % (kind, n))
        os.makedirs(proj)
        if which == "version":
            installed_copy(proj, old_tree, version="1.0" + ESC_TEXT.replace(" ", ""))
            r = run(cmd_for(copy) + [flag("check")], proj, base, record=False)
        elif which == "branch":
            env, _s = scenario_env("cbplantb%d" % n, shell=kind)
            env["SDR_BRANCH"] = "main" + ESC_TEXT
            r = run(cmd_for(copy), proj, base, record=False, extra_env=env)
        else:
            dest = installed_copy(proj, old_tree, patch=True)
            open(os.path.join(dest, "scripts", "n" + ESC_TEXT.replace("/", "_") + ".md"), "w", encoding="utf-8", errors="surrogateescape").write("mine\n")
            r = run(cmd_for(copy) + [flag("check")], proj, base, record=False)
        expect("%s: a planted installer where %s shows a control byte (the matrix sees it)" % (label, what), bool(dirty(r.stdout + r.stderr)), repr((r.stdout + r.stderr)[-200:]))


def lock_cases(kind, cmd, flag, tmp, base, old_tree):
    """A lock folder beside the installed copy: a leftover (or running) one is named and refused, never removed; for install.sh also two real concurrent installs, and
    SIGTERM in the window after the old copy was moved aside (the old copy comes back)."""
    label = "install.sh" if kind == "sh" else "install.ps1"
    proj = os.path.join(tmp, "%s-lock" % kind)
    os.makedirs(proj)
    dest = installed_copy(proj, old_tree)
    os.makedirs(dest + ".lock")
    before = tree_state(dest)
    r = run(cmd + [flag("force")], proj, base)
    expect("%s: a lock folder beside the installed copy is named and the install is refused, the copy untouched and the lock left alone" % label,
           r.returncode == 1 and "Another install is running here, or one was killed" in r.stdout + r.stderr and os.path.isdir(dest + ".lock") and tree_state(dest) == before, (r.stdout + r.stderr)[-300:])
    text = open(os.path.join(ROOT, "install.sh" if kind == "sh" else "install.ps1"), encoding="utf-8").read()
    ext = ".sh" if kind == "sh" else ".ps1"
    old = 'if ! mkdir -- "$LOCK" 2>/dev/null; then' if kind == "sh" else "try { New-Item -ItemType Directory -Path $lockPath -ErrorAction Stop | Out-Null; $lockHeld = $true }"
    new = "if false; then" if kind == "sh" else "try { $lockHeld = $true }"
    cpy = mutant(tmp, "%s-nolock%s" % (kind, ext), text, old, new)
    proj2 = os.path.join(tmp, "%s-lockplant" % kind)
    os.makedirs(proj2)
    installed_copy(proj2, old_tree)
    os.makedirs(os.path.join(proj2, ".claude", "skills", "spec-driven-roadmap.lock"))
    r2 = run((["bash", cpy] if kind == "sh" else [shutil.which("pwsh"), "-NoProfile", "-NonInteractive", "-File", cpy]) + [flag("force")], proj2, base, record=False)
    expect("%s: a planted installer without the lock installs over a locked folder (the case sees it)" % label, r2.returncode == 0, (r2.stdout + r2.stderr)[-200:])
    if kind != "sh":
        return
    # two real runs: A is slowed inside its install by a chmod stub; B starts while A holds the lock
    import signal
    import time
    proj = os.path.join(tmp, "sh-lock-concurrent")
    os.makedirs(proj)
    dest = installed_copy(proj, old_tree)

    def start(path, env):
        e = dict(env, SDR_ARCHIVE_BASE=archive_url(base))
        return popen_group(["bash", path, "--force"], cwd=proj, env=e, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="surrogateescape", start_new_session=True)
    envA, sentA = scenario_env("lockA", shell="sh")
    envA["SDR_SLOW"] = PAUSE_BOUND  # a bound: A's chmod stub waits for the `release` file, which this case writes once B has been judged
    envB, _sB = scenario_env("lockB", shell="sh")
    for path, expect_refused, what in ((os.path.join(ROOT, "install.sh"), True, "the installer"), (mutant(tmp, "sh-nolock-c.sh", text, old, new), False, "a planted installer without the lock")):
        shutil.rmtree(os.path.join(proj, ".claude"), ignore_errors=True)
        installed_copy(proj, old_tree)
        for f in ("slept", "release"):
            if os.path.exists(os.path.join(sentA, f)):
                os.remove(os.path.join(sentA, f))
        a = start(path, envA)
        reached = wait_marker(os.path.join(sentA, "slept"))  # A holds the lock and is staged: its chmod stub wrote this before it started waiting
        b = start(path, envB)
        outB, errB = finish(b, STEP_INSTALL, "install.sh: the second of two concurrent installs (%s)" % what)
        open(os.path.join(sentA, "release"), "w").close()
        outA, errA = finish(a, STEP_INSTALL, "install.sh: the first of two concurrent installs (%s)" % what)
        expect("install.sh: the first of two --force installs reached its pause point (%s)" % what, reached, "no marker from A's chmod stub within the bound")
        nested = [n for n in os.listdir(dest) if n.startswith("spec-driven-roadmap.tmp.")] if os.path.isdir(dest) else ["(no copy)"]
        if expect_refused:
            expect("install.sh: two --force installs at once: the second is refused while the first holds the lock, the first succeeds and no half-copy is nested in the copy",
                   b.returncode == 1 and "Another install is running here" in outB + errB and a.returncode == 0 and not nested, "A %s B %s nested %s\n%s" % (a.returncode, b.returncode, nested, (outB + errB)[-300:]))
        else:
            expect("install.sh: a planted installer without the lock lets two installs run at once (the case sees it)", b.returncode == 0 or bool(nested) or a.returncode != 0, "A %s B %s nested %s" % (a.returncode, b.returncode, nested))
    # SIGTERM between the two moves: the old copy is put back
    for path, expect_back, what in ((os.path.join(ROOT, "install.sh"), True, "the installer"), (mutant(tmp, "sh-norestore.sh", text, 'if [[ -n "$BACKUP" && ! -e "$DEST" && -e "$BACKUP" ]]; then', "if false; then"), False, "a planted installer that never restores")):
        shutil.rmtree(os.path.join(proj, ".claude"), ignore_errors=True)
        installed_copy(proj, old_tree)
        old_skill = open(os.path.join(dest, "SKILL.md"), encoding="utf-8").read()
        envC, sentC = scenario_env("sig", shell="sh")
        envC["SDR_MV_PAUSE"] = PAUSE_BOUND
        c = start(path, envC)
        skills = os.path.join(proj, ".claude", "skills")
        expect("install.sh: the installer reached its pause between the two moves (%s)" % what, wait_marker(os.path.join(sentC, "mv-paused")), "no marker from the paused mv stub within the bound")
        os.killpg(c.pid, signal.SIGTERM)  # the group: the paused mv stub dies with the installer, so the new copy never lands
        outC, errC = finish(c, STEP_INSTALL, "install.sh: the installer signalled between the two moves (%s)" % what)
        back = os.path.isfile(os.path.join(dest, "SKILL.md")) and open(os.path.join(dest, "SKILL.md"), encoding="utf-8").read() == old_skill
        if expect_back:
            expect("install.sh: SIGTERM after the old copy was moved aside and before the new one is in place: the old copy is put back, the lock is gone, the exit status is 143",
                   back and not os.path.exists(dest + ".lock") and c.returncode == 143 and "previous copy was put back" in outC + errC, "back %s rc %s lock %s\n%s" % (back, c.returncode, os.path.exists(dest + ".lock"), (outC + errC)[-300:]))
        else:
            expect("install.sh: a planted installer that never restores leaves the person with no copy at all (the case sees it)", not back)


def fixed_sleeps(source):
    """The lines of a source text that wait for a FIXED time a loaded machine could outrun: `time.sleep(<constant above 1>)`, a stub that runs `time.sleep(float(sys.argv[1]))` or the
    shell's `sleep <number>`. The 50 ms poll of wait_marker and the pty loop are not (the constant is not above 1)."""
    out = []
    for n, line in enumerate(source.split("\n"), 1):
        for m in re.finditer(r"time\.sleep\(\s*([0-9]+(?:\.[0-9]+)?)\s*\)", line):
            if float(m.group(1)) > 1:
                out.append("%d: %s" % (n, line.strip()[:120]))
        if "time.sleep(float(sys.argv" in line or re.search(r"(?<![\w.])sleep\s+[0-9]", line):
            out.append("%d: %s" % (n, line.strip()[:120]))
    return out


def timing_cases():
    """(P-23b) A check that goes red only because the machine is busy is a defect of the check: no case waits a fixed time for a stub. The scenario code synchronises on marker files
    (wait_marker) and the pausing stubs wait for a `release` file; a plant that puts a fixed sleep back is found by this scan."""
    src = open(os.path.join(ROOT, "scripts", "check-installers.py"), encoding="utf-8").read()
    found = fixed_sleeps(src.split("def fixed_sleeps", 1)[0] + src.split("def timing_cases", 1)[1].split("\ndef ", 1)[-1])
    expect("check-installers.py: no case waits a fixed time (no time.sleep above 1 s, no stub that sleeps for a fixed time): every wait is on a marker file", not found, "\n".join(found))
    planted = src.replace('wait_marker(os.path.join(sent, wait_for))', 'time.sleep(20)', 1)
    expect("check-installers.py: a plant that puts a fixed sleep back in a signal case is found by that scan (the case sees it)", planted != src and bool(fixed_sleeps(planted)), "the scan missed the plant")
    planted = src.replace('"$STUB_WAIT" "$SDR_SLOW"', '"import time,sys;time.sleep(float(sys.argv[1]))" "$SDR_SLOW"', 1)
    expect("check-installers.py: a plant that puts a fixed-time stub back is found by that scan (the case sees it)", planted != src and bool(fixed_sleeps(planted)), "the scan missed the plant")


# install.sh's identity test of a PATH entry (the resolved path and each parent of it against the current folder and the installed copy, by device and inode), the whole block
# that holds it, and the line it replaced (the resolved path compared with the current folder as TEXT, which a bind mount escapes).
SH_IDENTITY_TEST = 'if [[ "$up" -ef "$cwd_real" ]] || [[ -e "$DEST" && "$up" -ef "$DEST" ]]; then'
SH_IDENTITY_BLOCK = ('    if [[ -n "$real" ]]; then\n        up="$real"; drop=""\n        while [[ -n "$up" ]]; do\n            ' + SH_IDENTITY_TEST + ' drop=1; break; fi\n'
                     '            [[ "$up" == / ]] && break\n            up="${up%/*}"; up="${up:-/}"\n        done\n        [[ -n "$drop" ]] && continue\n    fi\n')
SH_TEXT_COMPARISON = '    if [[ -n "$real" && ( "$real" == "$cwd_real" || "$real" == "$cwd_real"/* ) ]]; then continue; fi   # the current folder or anything inside it, by resolved path\n'
SH_DEST_TEXT_LINE = '    [[ "$entry" == "$DEST" || "$entry" == "$DEST"/* ]] && continue\n'


def path_subfolder_cases(kind, cmd_for, installer, tmp, base, old_tree):
    """A PATH entry that is a SUBFOLDER of the current folder, or inside the installed copy, is dropped: a planted python3 (cwd) and a planted `find` (inside the copy) never run."""
    label = "install.sh" if kind == "sh" else "install.ps1"
    text = open(installer, encoding="utf-8").read()
    ext = os.path.splitext(installer)[1]
    proj = os.path.join(tmp, "%s-sub" % kind)
    os.makedirs(os.path.join(proj, "node_modules", ".bin"))
    marker = os.path.join(tmp, "%s-sub-marker" % kind)
    write_stub(os.path.join(proj, "node_modules", ".bin", "python3"), 'echo ran >> "%s"\nexit 0\n' % marker)
    env, _s = scenario_env("sub", specify=False, uv=False, py="none", shell=kind)
    env["PATH"] = os.pathsep.join([os.path.join(proj, "node_modules", ".bin"), env["PATH"]])
    r = run(cmd_for(installer), proj, base, extra_env=env)
    expect("%s: a PATH entry that is an absolute path to a SUBFOLDER of the current folder is dropped: its python3 never runs" % label, not os.path.exists(marker) and r.returncode == 0 and "WARNING python3: not found" in r.stdout, (r.stdout + r.stderr)[-300:])
    if kind == "sh":
        mut = mutant(tmp, "sh-nosub.sh", text, SH_IDENTITY_BLOCK, "    :\n")
        mut = mutant(tmp, "sh-nosub2.sh", open(mut, encoding="utf-8").read(), '    [[ "$entry" -ef . ]] && continue\n', "")
    else:
        old = "if ($r -and $cwdReal -and ($r -eq $cwdReal -or $r.StartsWith($cwdReal + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase))) { return $false }"
        mut = mutant(tmp, "ps-nosub.ps1", text, old, "if ($r -and $cwdReal -and $r -eq $cwdReal) { return $false }")
    proj2 = os.path.join(tmp, "%s-sub-plant" % kind)
    os.makedirs(os.path.join(proj2, "node_modules", ".bin"))
    write_stub(os.path.join(proj2, "node_modules", ".bin", "python3"), 'echo ran >> "%s"\nexit 0\n' % marker)
    env, _s = scenario_env("subplant", specify=False, uv=False, py="none", shell=kind)
    env["PATH"] = os.pathsep.join([os.path.join(proj2, "node_modules", ".bin"), env["PATH"]])
    run(cmd_for(mut), proj2, base, record=False, extra_env=env)
    expect("%s: a planted installer that only drops the current folder itself runs the python3 of a subfolder (the case sees it)" % label, os.path.exists(marker))
    # inside the installed copy: a planted `find` in <copy>/bin runs during --check (it lists the copy) unless the entry is dropped
    # (install.ps1 runs no program during -Check and the install replaces the copy before it runs python, so a planted program inside the copy cannot be observed there: said, not tested)
    if kind != "sh":
        return
    flag = "--check" if kind == "sh" else "-Check"
    proj3 = os.path.join(tmp, "%s-indest" % kind)
    os.makedirs(proj3)
    env, _s = scenario_env("indest", uv=False, shell=kind)
    dest = installed_copy(env["HOME"], old_tree)  # --global: the copy is under HOME, outside the current folder, so only the rule for the copy can drop its bin
    gflag = "--global" if kind == "sh" else "-Global"
    os.makedirs(os.path.join(dest, "bin"))
    marker2 = os.path.join(tmp, "%s-indest-marker" % kind)
    prog = "find" if kind == "sh" else "python3"
    write_stub(os.path.join(dest, "bin", prog), 'echo ran >> "%s"\nexec "%s" "$@"\n' % (marker2, system_program("find") if kind == "sh" else PYEXE))
    env["PATH"] = os.pathsep.join([os.path.join(dest, "bin"), env["PATH"]])
    run(cmd_for(installer) + [gflag, flag], proj3, base, extra_env=env)
    expect("%s: a PATH entry inside the installed copy is dropped: a planted %s there never runs during %s" % (label, prog, flag), not os.path.exists(marker2))
    if kind == "sh":
        mut = mutant(tmp, "sh-nodest-a.sh", text, SH_DEST_TEXT_LINE, "")  # the text test of the copy and its identity test both go: either one alone drops the entry
        mut = mutant(tmp, "sh-nodest.sh", open(mut, encoding="utf-8").read(), SH_IDENTITY_TEST, 'if [[ "$up" -ef "$cwd_real" ]]; then')
    else:
        mut = mutant(tmp, "ps-nodest.ps1", text, "    -not ($f -eq $Dest.TrimEnd('\\', '/') -or $f.StartsWith($Dest.TrimEnd('\\', '/') + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase))", "    $true")
    run(cmd_for(mut) + [gflag, flag], proj3, base, record=False, extra_env=env)
    expect("%s: a planted installer that keeps entries inside the copy runs the planted %s (the case sees it)" % (label, prog), os.path.exists(marker2))


def cap_and_links_cases(kind, cmd, flag, tmp, base, old_tree):
    """The printed list of local changes is capped at 50 lines and a count; -Diff on a non-ASCII file name does not abort; a find that fails makes the archive check refuse."""
    label = "install.sh" if kind == "sh" else "install.ps1"
    text = open(os.path.join(ROOT, "install.sh" if kind == "sh" else "install.ps1"), encoding="utf-8").read()
    ext = ".sh" if kind == "sh" else ".ps1"
    proj = os.path.join(tmp, "%s-cap" % kind)
    os.makedirs(proj)
    dest = installed_copy(proj, old_tree)
    os.makedirs(os.path.join(dest, "notes"))
    for i in range(120):
        open(os.path.join(dest, "notes", "n%03d.txt" % i), "w", encoding="utf-8").write("x\n")
    open(os.path.join(dest, "notes", "\u00e9.md"), "w", encoding="utf-8").write("accent\n")
    with open(os.path.join(dest, "scripts", "plan-pipeline.py"), "a", encoding="utf-8") as fh:
        fh.write("# changed\n")
    r = run(cmd + [flag("check"), flag("diff")], proj, base)
    listed = re.findall(r"^    (?:added|modified|symlink|emptydir)\s", r.stdout, re.M)
    expect("%s: --check lists at most 50 changes and says how many more (121 added files and a modified one), and --diff on it does not abort" % label,
           r.returncode == 0 and "122 file(s)" in r.stdout and len(listed) == 50 and re.search(r"\.\.\. and 72 more", r.stdout) is not None and "+# changed" in r.stdout.replace("+ # changed", "+# changed"), "listed %d; rc %s\n%s" % (len(listed), r.returncode, r.stdout[-300:]))
    old, new = (('if [[ "$shown_n" -le 50 ]]; then printf', 'if true; then printf') if kind == "sh" else ("Select-Object -First 50 |", ""))
    cpy = mutant(tmp, "%s-nocap%s" % (kind, ext), text, old, new)
    r2 = run((["bash", cpy] if kind == "sh" else [shutil.which("pwsh"), "-NoProfile", "-NonInteractive", "-File", cpy]) + [flag("check")], proj, base, record=False)
    expect("%s: a planted installer without the cap prints every change (the case sees it)" % label, len(re.findall(r"^    (?:added|modified)\s", r2.stdout, re.M)) > 50)
    cold, cnew = (('$(printf \'%s\\n\' "$CHANGES" | wc -l | tr -d \' \') file(s)', '0 file(s)') if kind == "sh" else ("$($changes.Count) file(s)", "0 file(s)"))
    cpy = mutant(tmp, "%s-nocount%s" % (kind, ext), text, cold, cnew)
    r3 = run((["bash", cpy] if kind == "sh" else [shutil.which("pwsh"), "-NoProfile", "-NonInteractive", "-File", cpy]) + [flag("check")], proj, base, record=False)
    expect("%s: a planted installer whose '<N> file(s)' count is wrong is caught by the 122 of this case" % label, "122 file(s)" not in r3.stdout)
    if kind != "sh":
        return
    env, sent = scenario_env("findfail", shell="sh")
    env["SDR_FIND_FAIL"] = "1"
    proj = os.path.join(tmp, "sh-findfail")
    os.makedirs(proj)
    r = run(cmd, proj, base, extra_env=env)
    expect("install.sh: when `find` fails the archive check refuses (fail closed): nothing is installed", r.returncode != 0 and not os.path.exists(os.path.join(proj, ".claude")), (r.stdout + r.stderr)[-300:])
    cpy = mutant(tmp, "sh-openlinks.sh", text, '    out="$(find "$1" \\( -type l -o \\( -type f -links +1 \\) \\) -print -quit)" || return 0\n', '    out="$(find "$1" \\( -type l -o \\( -type f -links +1 \\) \\) -print -quit)" || true\n')
    proj = os.path.join(tmp, "sh-findfail-plant")
    os.makedirs(proj)
    r = run(["bash", cpy], proj, base, record=False, extra_env=env)
    expect("install.sh: a planted installer whose archive check passes when find fails installs the archive (the case sees it)", r.returncode == 0 and os.path.exists(os.path.join(proj, ".claude")), (r.stdout + r.stderr)[-200:])


# ---------------------------------------------------------------------------------------------------------------------
# Round P3-F6: echo that interprets backslashes, a read-only folder in the archive, --diff on a pipe, stale old copies and locks, signals INT and HUP, the temporary
# files of an interrupted install, and the guard for `sh install.sh`.
# ---------------------------------------------------------------------------------------------------------------------
def run_bounded(cmd, cwd, base, secs, env=None, stdin=None):
    """One run with a hard limit (a hang is a failure, not a stuck suite)."""
    e = dict(env or scenario_env("bounded", shell="ps1" if "-File" in cmd else "sh")[0])
    e["SDR_ARCHIVE_BASE"] = archive_url(base)
    try:
        return bounded_run_group(cmd, cwd=cwd, env=e, stdin=stdin or subprocess.DEVNULL, capture_output=True, text=True, errors="surrogateescape", start_new_session=True, timeout=secs)
    except subprocess.TimeoutExpired:
        return None


def echo_and_guard_cases(cmd_for, installer, tmp, base):
    """install.sh only. BASHOPTS=xpg_echo in the environment reaches the piped path (it cannot re-execute under env -i): a folder named with backslash escapes must not become
    raw ESC and BEL on the 'Installing to' line. `sh install.sh` (dash) says to use bash instead of a syntax error."""
    text = open(installer, encoding="utf-8").read()
    name = r"a\033[31mred\007b\ac"  # literal backslashes: what `echo` would turn into ESC and BEL under xpg_echo
    for what, path in (("the installer", installer), ("a planted installer with echo and without shopt -u xpg_echo", None)):
        if path is None:
            p = mutant(tmp, "sh-xpg-a.sh", text, "shopt -u xpg_echo", ":")
            p = mutant(tmp, "sh-xpg-b.sh", open(p, encoding="utf-8").read(), '''print_status()  { printf '→ %s\\n' "$1"; }''', '''print_status()  { echo "→ $1"; }''')
            path = mutant(tmp, "sh-xpg.sh", open(p, encoding="utf-8").read(), '''print_success() { printf '✓ %s\\n' "$1"; }''', '''print_success() { echo "✓ $1"; }''')
        proj = os.path.join(tmp, "sh-xpg-%d" % len(what), name)
        os.makedirs(proj)
        env, _s = scenario_env("xpg", shell="sh")
        env["BASHOPTS"] = "xpg_echo"
        with open(path, encoding="utf-8") as fh:  # the script arrives on stdin, like `curl | bash`: no re-execution
            r = run_bounded(["bash", "-s"], proj, base, STEP_INSTALL, env=env, stdin=fh)
        out = (r.stdout + r.stderr) if r else ""
        if what == "the installer":
            expect("install.sh: BASHOPTS=xpg_echo on the path that cannot re-execute (piped), with a folder named with \\033 and \\007 escapes: no raw ESC or BEL reaches the output", r is not None and not dirty(out) and "Installing to" in out, repr(out[:300]))
        else:
            expect("install.sh: a planted installer with echo and without shopt -u xpg_echo emits raw ESC and BEL (the case sees it)", bool(dirty(out)), repr(out[:200]))
    guard = mutant(tmp, "sh-noguard.sh", text, '''if [ -z "${BASH_VERSION-}" ]; then echo "Run this installer with bash:  bash ./install.sh" >&2; exit 1; fi\n''', "")
    for what, path in (("the installer", installer), ("a planted installer without the guard", guard)):
        proj = os.path.join(tmp, "sh-dash-%d" % len(what))
        os.makedirs(proj)
        r = run_bounded(["sh", path], proj, base, STEP_SMALL)
        out = (r.stdout + r.stderr) if r else ""
        if what == "the installer":
            expect("install.sh: `sh install.sh` (dash) says to run it with bash and writes nothing", r is not None and r.returncode == 1 and "bash ./install.sh" in out and not os.path.exists(os.path.join(proj, ".claude")), out[:200])
        else:
            expect("install.sh: a planted installer without the guard gives a dash syntax error and no hint (the case sees it)", r is not None and "bash install.sh" not in out)


def readonly_archive_cases(kind, cmd, flag, tmp, new_tree, old_tree):
    """A release archive that holds a read-only folder (as another user): the install succeeds and exits 0, no lock is left, the next --force works; the planted cleanup without the
    chmod and without `|| true` exits 1 after the install."""
    label = "install.sh" if kind == "sh" else "install.ps1"
    if kind != "sh":
        return
    if os.geteuid() != 0:
        print("  --   not root: the read-only archive case was NOT run. This is not a pass for it.")
        return
    tree = os.path.join(tmp, "ro-tree")
    shutil.copytree(new_tree, tree)
    base = os.path.join(tmp, "ro-archives")
    os.chmod(os.path.join(tree, "references"), 0o555)
    archive(tree, base, "heads", "main", "Spec-Driven-Roadmap-main")
    os.chmod(os.path.join(tree, "references"), 0o755)
    text = open(os.path.join(ROOT, "install.sh"), encoding="utf-8").read()
    plant = mutant(tmp, "sh-ro-a.sh", text, "    chmod -R u+w -- \"$TMP_DIR\" \"$STAGE\" 2>/dev/null || true   # a release archive may hold read-only folders\n", "")
    plant = mutant(tmp, "sh-ro.sh", open(plant, encoding="utf-8").read(), 'rm -rf -- "$TMP_DIR" "$STAGE" 2>/dev/null || true\n    exit "$rc"', 'rm -rf -- "$TMP_DIR" "$STAGE"\n    exit "$rc"')
    for what, path in (("the installer", os.path.join(ROOT, "install.sh")), ("a planted installer without chmod and `|| true`", plant)):
        proj = os.path.join(tmp, "sh-ro-%d" % len(what))
        os.makedirs(proj)
        os.chmod(tmp, 0o755)
        for d in (os.path.join(tmp, "ro-archives"),):
            run_group(["chmod", "-R", "a+rX", d], check=False)
        os.chmod(proj, 0o777)
        env, _s = scenario_env("ro", shell="sh")
        env["SDR_ARCHIVE_BASE"] = archive_url(base)
        try:
            r = run_group(["bash", path], cwd=proj, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="surrogateescape", user=65534, group=65534, start_new_session=True, timeout=STEP_INSTALL)
        except (PermissionError, OSError) as exc:
            print("  --   the read-only archive case could not start (%s): NOT run. This is not a pass for it." % exc)
            return
        lock = os.path.join(proj, ".claude", "skills", "spec-driven-roadmap.lock")
        if what == "the installer":
            r2 = run_group(["bash", path, "--force"], cwd=proj, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="surrogateescape", user=65534, group=65534, start_new_session=True, timeout=STEP_INSTALL)
            expect("install.sh: an archive holding a read-only folder (as another user): the install exits 0, leaves no lock, and the next --force install works", r.returncode == 0 and not os.path.exists(lock) and r2.returncode == 0, (r.stdout + r.stderr)[-300:] + (r2.stdout + r2.stderr)[-200:])
        else:
            expect("install.sh: a planted cleanup without chmod and `|| true` exits non-zero after a successful install (the case sees it)", r.returncode != 0, (r.stdout + r.stderr)[-200:])
        run_group(["chmod", "-R", "a+rwX", proj], check=False)


def diff_pipe_cases(kind, cmd, flag, tmp, base, old_tree):
    """--diff on a pipe where a payload file is must not hang: it says the file is not a regular file."""
    label = "install.sh" if kind == "sh" else "install.ps1"
    proj = os.path.join(tmp, "%s-diffpipe" % kind)
    os.makedirs(proj)
    dest = installed_copy(proj, old_tree)
    os.remove(os.path.join(dest, "scripts", "status-block.py"))
    os.mkfifo(os.path.join(dest, "scripts", "status-block.py"))
    r = run_bounded(cmd + [flag("check"), flag("diff")], proj, base, STEP_SMALL)
    expect("%s: --check --diff on a copy with a pipe where a payload file was returns (no hang) and says it is not a regular file" % label, r is not None and r.returncode == 0 and "not a regular file" in r.stdout, "timed out" if r is None else r.stdout[-300:])
    text = open(os.path.join(ROOT, "install.sh" if kind == "sh" else "install.ps1"), encoding="utf-8").read()
    if kind == "sh":
        cpy = mutant(tmp, "sh-diffpipe.sh", text, 'if [[ ! -f "$DEST/$rel" || ! -f "$REL_TREE/$rel" ]]; then', "if false; then")
        c = ["bash", cpy]
    else:
        cpy = mutant(tmp, "ps-diffpipe.ps1", text, "-or ($instItem.Length -eq 0 -and $relItem.Length -gt 0)", "")
        c = [shutil.which("pwsh"), "-NoProfile", "-NonInteractive", "-File", cpy]
    r2 = run_bounded(c + [flag("check"), flag("diff")], proj, base, 30)
    expect("%s: a planted installer that diffs the pipe hangs (the case sees it: the bound is hit)" % label, r2 is None)


# A number written where a ceiling belongs: a `timeout` or `secs` keyword argument given a literal of two digits or more, or an SDR_* stub bound (an item or a dict entry) given a quoted number of two digits or more; a single digit is a poll or a plant's 2 s.
BARE_CEILING = re.compile(r"(?:timeout=|secs=)[1-9][0-9]+\b|SDR_[A-Z_]+\"\]?\s*[:=]\s*\"[1-9][0-9]+\"")


def bare_ceilings(source):
    return BARE_CEILING.findall(source)


def ceiling_cases():
    """(P-F24) A step that passes its ceiling is ONE failed case that names it, never a traceback. The stubs block on an event, no fixed time."""
    block = [sys.executable, "-c", "import threading; threading.Event().wait()"]
    seen = []
    r = run_group(block, stdin=subprocess.DEVNULL, capture_output=True, text=True, start_new_session=True, timeout=2, _report=lambda what, secs: seen.append((what, secs)))
    expect("a step that passes its ceiling is recorded as one failed case that names the calling case, and the caller gets exit 124 and empty text, not an exception",
           len(seen) == 1 and seen[0][0].startswith("ceiling_cases") and r.returncode == 124 and r.stdout == "" and r.stderr == "", repr(seen))
    c = popen_group(block, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    seen2 = []
    out, err = finish(c, 2, "the planted blocked installer", _report=lambda what, secs: seen2.append((what, secs)))
    expect("communicate at the ceiling kills the process group by its pid, records one failed case with the name, and returns empty text",
           seen2 == [("the planted blocked installer", 2)] and (out, err) == ("", "") and c.poll() is not None, repr((seen2, c.poll())))
    src = open(os.path.abspath(__file__), encoding="utf-8").read()
    bare = bare_ceilings(src)
    expect("every ceiling of the suite is a named constant: no `timeout=<number of two digits or more>`, no `secs=<number>` and no `SDR_*` stub bound written as a number is left (the plants that hang on purpose pass their bound as an argument)", not bare, repr(bare))
    planted = src.replace("timeout=STEP_SMALL", "timeout=" + "6" + "0", 1)
    expect("a plant that puts a bare 60 back is found by that scan on the real source (the case sees it)", planted != src and bool(bare_ceilings(planted)))
    # The REAL scan on synthetic sources, one per form it must see (a mutant that widens it to three digits, or drops a form, is found by these).
    forms = {"timeout=<2 digits>": "run(argv, timeout=" + "60)", "timeout=<3 digits>": "run(argv, timeout=" + "600)", "communicate(timeout=<2 digits>)": "p.communicate(timeout=" + "90)",
             "secs=<2 digits>": "def wait(path, secs=" + "60):", "SDR_* item assigned": 'env["SDR_SLOW"] = "' + '120"', "SDR_* in a dict": 'go(path, {"SDR_MV_PAUSE": "' + '120"}, "x", 1)', "SDR_* of two digits": 'env["SDR_RM_PAUSE"] = "' + '90"'}
    for what, text in forms.items():
        expect("the scan for a bare ceiling finds the form %s on a synthetic source" % what, bool(bare_ceilings(text)), repr(text))
    import inspect
    expect("a stub is waited for as long as a step may last, and a stub outlasts the longest step done while it waits (the marker wait is STEP_INSTALL or more, the stub bound is more than STEP_INSTALL, the wait's default is the constant)",
           STEP_MARKER >= STEP_INSTALL and STEP_PAUSE > STEP_INSTALL and STEP_PAUSE - STEP_INSTALL >= 60 and PAUSE_BOUND == str(STEP_PAUSE)
           and inspect.signature(wait_marker).parameters["secs"].default == STEP_MARKER, repr((STEP_MARKER, STEP_PAUSE, PAUSE_BOUND)))
    clean = 'run(argv, timeout=STEP_SMALL)\nrun(a, timeout=2)\ndef wait(path, secs=STEP_MARKER):\nenv["SDR_SLOW"] = PAUSE_BOUND\nfinish(c, 2, "x")\n'
    expect("the scan for a bare ceiling passes a synthetic source whose ceilings are constants or a single digit", not bare_ceilings(clean), repr(bare_ceilings(clean)))


def bounded_descendant_cases(tmp, base):
    """A bounded run whose child spawns a grandchild that blocks on a FIFO hits the bound and no process of the tree survives (the whole group is killed, not only the direct child)."""
    global bounded_run_group
    proj = os.path.join(tmp, "bounded-descendant")
    os.makedirs(proj)

    def via_run_bounded(argv, timeout=None, **_kw):
        r = run_bounded(argv, proj, base, timeout)
        if r is None:
            raise subprocess.TimeoutExpired(argv, timeout)
        return r
    ok, why = BOUNDED.descendant_case(via_run_bounded)
    expect("a bounded run whose grandchild blocks on a FIFO hits the bound and no descendant of it survives", ok, why)
    real = bounded_run_group
    bounded_run_group = BOUNDED.direct_child_only  # the plant: only the direct child is killed at the bound
    try:
        planted_ok, planted_why = BOUNDED.descendant_case(via_run_bounded)
    finally:
        bounded_run_group = real
    expect("a planted bounded run that kills only the direct child leaves the blocked grandchild alive (the case sees it)", not planted_ok, planted_why)


def stale_lock_cases(kind, cmd, flag, tmp, base, old_tree):
    """A lock that is a FILE or a link, and one whose path holds a space: the message says folder or file and prints the exact command that removes it, which works when pasted."""
    label = "install.sh" if kind == "sh" else "install.ps1"
    pw = shutil.which("pwsh") or shutil.which("powershell")
    for variant in ("file", "symlink"):
        proj = os.path.join(tmp, "%s-stale-%s" % (kind, variant), "with space")
        os.makedirs(proj)
        dest = installed_copy(proj, old_tree)
        lock = dest + ".lock"
        if variant == "file":
            open(lock, "w", encoding="utf-8").write("x\n")
        else:
            os.symlink(os.path.join(tmp, "nowhere"), lock)
        r = run(cmd + [flag("force")], proj, base)
        out = r.stdout + r.stderr
        line = next((ln for ln in out.split("\n") if "rm -r " in ln or "Remove-Item -Recurse" in ln), "")
        cmdline = line.split("remove it with:", 1)[-1].strip().split("   (", 1)[0].strip() if line else ""
        if cmdline:
            env, _s = scenario_env("stale", shell=kind)
            if kind == "sh":
                run_group(["bash", "-c", cmdline], cwd=proj, env=paste_env(env), stdin=subprocess.DEVNULL, capture_output=True, timeout=STEP_SMALL)
            else:
                script = os.path.join(proj, "..", "rm.ps1")
                open(script, "w", encoding="utf-8").write(cmdline + "\n")
                run_group([pw, "-NoProfile", "-NonInteractive", "-File", script], cwd=proj, env=paste_env(env), stdin=subprocess.DEVNULL, capture_output=True, timeout=STEP_INSTALL)
        expect("%s: a lock that is a %s: refused, called 'file or link' (not 'folder'), the exact removal command is printed, and pasting it removes the lock (path with a space)" % (label, variant),
               r.returncode == 1 and "(a file or link)" in out and bool(cmdline) and not os.path.lexists(lock), out[-300:])
    text = open(os.path.join(ROOT, "install.sh" if kind == "sh" else "install.ps1"), encoding="utf-8").read()
    ext = ".sh" if kind == "sh" else ".ps1"
    old, new = (('''$(printf '%q' "$LOCK")''', '"$LOCK"') if kind == "sh" else ("(Get-Lit $lockPath)", "$lockPath"))
    cpy = mutant(tmp, "%s-stale-plant%s" % (kind, ext), text, old, new)
    proj = os.path.join(tmp, "%s-stale-plant" % kind, "with space")
    os.makedirs(proj)
    dest = installed_copy(proj, old_tree)
    open(dest + ".lock", "w", encoding="utf-8").write("x\n")
    r = run((["bash", cpy] if kind == "sh" else [pw, "-NoProfile", "-NonInteractive", "-File", cpy]) + [flag("force")], proj, base, record=False)
    out = r.stdout + r.stderr
    line = next((ln for ln in out.split("\n") if "rm -r " in ln or "Remove-Item -Recurse" in ln), "")
    cmdline = line.split("remove it with:", 1)[-1].strip().split("   (", 1)[0].strip()
    env, _s = scenario_env("stale2", shell=kind)
    if kind == "sh":
        run_group(["bash", "-c", cmdline], cwd=proj, env=paste_env(env), stdin=subprocess.DEVNULL, capture_output=True, timeout=STEP_SMALL)
    expect("%s: a planted installer that prints the lock path unquoted gives a removal command that does not work for a path with a space (the case sees it)" % label,
           kind != "sh" or os.path.lexists(dest + ".lock"))


def signal_cases(cmd, tmp, base, old_tree):
    """install.sh. SIGTERM, SIGINT and SIGHUP in the window after the old copy was moved aside (restored; 143, 130, 129); during staging (the temporary copy goes); while the old copy is
    being removed (the new copy stays, the leftover is named, the lock is gone); during the final cleanup (the lock is already gone)."""
    import signal
    import time
    text = open(os.path.join(ROOT, "install.sh"), encoding="utf-8").read()
    proj = os.path.join(tmp, "sh-sig")
    os.makedirs(proj)
    skills = os.path.join(proj, ".claude", "skills")
    dest = os.path.join(skills, "spec-driven-roadmap")

    def go(path, envextra, wait_for, sig):
        shutil.rmtree(os.path.join(proj, ".claude"), ignore_errors=True)
        installed_copy(proj, old_tree)
        env, sent = scenario_env("sig6", shell="sh")
        env.update(envextra)
        env["SDR_ARCHIVE_BASE"] = archive_url(base)
        c = popen_group(["bash", path, "--force"], cwd=proj, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="surrogateescape", start_new_session=True)
        expect("install.sh: the installer reached its pause point (%s) before the signal" % wait_for, wait_marker(os.path.join(sent, wait_for)), "no marker within the bound")
        os.killpg(c.pid, sig)
        out, err = finish(c, STEP_INSTALL, "install.sh: the installer signalled at %s (%s)" % (wait_for, path.rsplit(os.sep, 1)[-1]))
        return c.returncode, out + err
    path = os.path.join(ROOT, "install.sh")
    old_skill = open(os.path.join(old_tree, "SKILL.md"), encoding="utf-8").read()
    for signame, sig, code in (("SIGTERM", signal.SIGTERM, 143), ("SIGINT", signal.SIGINT, 130), ("SIGHUP", signal.SIGHUP, 129)):
        rc, out = go(path, {"SDR_MV_PAUSE": PAUSE_BOUND}, "mv-paused", sig)
        back = os.path.isfile(os.path.join(dest, "SKILL.md")) and open(os.path.join(dest, "SKILL.md"), encoding="utf-8").read() == old_skill
        expect("install.sh: %s after the old copy was moved aside: the old copy is put back, the lock is gone, the exit status is %d" % (signame, code), back and rc == code and not os.path.exists(dest + ".lock"), "rc %s back %s\n%s" % (rc, back, out[-200:]))
    for what, old, new in (("the INT trap exits 1", "trap 'exit 130' INT", "trap 'exit 1' INT"), ("the HUP trap exits 1", "trap 'exit 129' HUP", "trap 'exit 1' HUP")):
        cpy = mutant(tmp, "sh-trap-%d.sh" % len(what), text, old, new)
        sig = signal.SIGINT if "INT" in what else signal.SIGHUP
        rc, out = go(cpy, {"SDR_MV_PAUSE": PAUSE_BOUND}, "mv-paused", sig)
        expect("install.sh: a planted installer where %s returns another status (the case sees it)" % what, rc not in (130, 129))
    # during staging: the temporary copy goes
    rc, out = go(path, {"SDR_SLOW": PAUSE_BOUND}, "slept", signal.SIGTERM)
    left = [n for n in os.listdir(skills) if ".tmp." in n or n.endswith(".lock")] if os.path.isdir(skills) else []
    expect("install.sh: SIGTERM while the temporary copy is being staged: no temporary copy and no lock are left, and the old copy is intact", not left and os.path.isfile(os.path.join(dest, "SKILL.md")), "left %s rc %s" % (left, rc))
    cpy = mutant(tmp, "sh-nostage.sh", text, '    chmod -R u+w -- "$TMP_DIR" "$STAGE" 2>/dev/null || true   # a release archive may hold read-only folders\n    rm -rf -- "$TMP_DIR" "$STAGE" 2>/dev/null || true\n',
                 '    chmod -R u+w -- "$TMP_DIR" 2>/dev/null || true\n    rm -rf -- "$TMP_DIR" 2>/dev/null || true\n')
    rc, out = go(cpy, {"SDR_SLOW": PAUSE_BOUND}, "slept", signal.SIGTERM)
    left = [n for n in os.listdir(skills) if ".tmp." in n]
    expect("install.sh: a planted installer whose cleanup forgets $STAGE leaves the temporary copy (the case sees it)", bool(left), "left %s" % left)
    # while the old copy is being removed
    rc, out = go(path, {"SDR_RM_PAUSE": PAUSE_BOUND}, "rm-paused", signal.SIGTERM)
    named = re.search(r"previous copy is still at \S+\.old\.\d+", out) is not None
    expect("install.sh: SIGTERM while the old copy is being removed: the new copy is in place, the exact path of the leftover is printed and the lock is gone", os.path.isfile(os.path.join(dest, "SKILL.md")) and named and not os.path.exists(dest + ".lock"), "named %s\n%s" % (named, out[-300:]))
    cpy = mutant(tmp, "sh-noname.sh", text, '    elif [[ -n "$BACKUP" && -e "$BACKUP" ]]; then\n', '    elif false; then\n')
    rc, out = go(cpy, {"SDR_RM_PAUSE": PAUSE_BOUND}, "rm-paused", signal.SIGTERM)
    expect("install.sh: a planted installer that does not name the leftover prints nothing about it (the case sees it)", "previous copy is still at" not in out)
    # during the final cleanup: the lock is already gone
    rc, out = go(path, {"SDR_RM_PAUSE_TMP": PAUSE_BOUND}, "rm-paused", signal.SIGTERM)
    new_skill = open(os.path.join(ROOT, "SKILL.md"), encoding="utf-8").read()
    ok_new = os.path.isfile(os.path.join(dest, "SKILL.md")) and re.search(r'version:\s*"%s"' % re.escape(current_version()), open(os.path.join(dest, "SKILL.md"), encoding="utf-8").read()) is not None
    expect("install.sh: SIGTERM during the final cleanup (the temporary files are being removed): the new copy is in place and the lock is already gone", ok_new and not os.path.exists(dest + ".lock"), "rc %s lock %s" % (rc, os.path.exists(dest + ".lock")))
    # (a planted installer that removes the lock after the temporary files cannot be told apart here: bash runs the rest of the trap before it exits; said, not tested)


def run_pty(cmd, cwd, base, answers, scen=None, timeout=STEP_TERMINAL, user=None):
    """One installer run with a real controlling terminal (a pseudo-terminal), answering each prompt "(y/N)" with the next of `answers`.
    Returns (exit code, output, programs run). This is the only way to reach the branches that ask the person."""
    import pty
    import select
    import time
    env, sent = scenario_env("pty", shell="ps1" if "-File" in cmd else "sh", **(scen or {}))
    env["SDR_ARCHIVE_BASE"] = archive_url(base)
    env["TERM"] = "dumb"
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(cwd)
        if user is not None:
            os.setgid(user)
            os.setuid(user)
        os.execvpe(cmd[0], cmd, env)
    buf, given, deadline = b"", 0, time.time() + timeout
    while time.time() < deadline:
        ready, _w, _x = select.select([fd], [], [], 1.0)
        if not ready:
            continue
        try:
            chunk = os.read(fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        buf += chunk
        for _ in range(chunk.count(b"\x1b[6n")):  # PowerShell asks where the cursor is: say row 1, column 1
            os.write(fd, b"\x1b[1;1R")
        if given < len(answers) and buf.count(b"(y/N)") > given:
            os.write(fd, (answers[given] + "\n").encode())
            given += 1
    else:
        BOUNDED.kill_group(type("G", (), {"pid": pid}))  # the child is its own session leader (pty.fork): the whole group
    _pid, status = os.waitpid(pid, 0)
    BOUNDED.kill_group(type("G", (), {"pid": pid}))  # and whatever it left behind
    out = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b[=>]", "", buf.decode("utf-8", "replace").replace("\r\n", "\n"))
    OUTPUTS["ps1" if "-File" in cmd else "sh"].append(out)
    ran = programs_run(sent)
    if ran:
        HITS.append((" ".join(str(c) for c in cmd[-3:]) + " (terminal)", ran))
    return (os.waitstatus_to_exitcode(status) if hasattr(os, "waitstatus_to_exitcode") else status), out, ran


def broken_archive(tmp, new_tree, name, edit):
    """An archive base whose current archive was damaged by edit(tree)."""
    tree = os.path.join(tmp, name + "-tree")
    shutil.copytree(new_tree, tree)
    edit(tree)
    base = os.path.join(tmp, name + "-archives")
    archive(tree, base, "heads", "main", "Spec-Driven-Roadmap-main")
    return base


def branch_runs(kind, cmd, flag, tmp, base, new_tree, old_tree, new_v):
    """Reach, in this installer, the branches the other scenarios do not: every run is under the sentinel stubs (run() sees to that)
    and has to leave no stub written. `flag` spells --global, --force and the others for this installer."""
    label = "install.sh" if kind == "sh" else "install.ps1"
    n = [0]

    def proj_for(name):
        n[0] += 1
        path = os.path.join(tmp, "%s-br%02d-%s" % (kind, n[0], name))
        os.makedirs(path)
        return path

    def clean(name, r, code=0, needle=None):
        ok = r.returncode == code and not r.ran and (needle is None or re.search(needle, r.stdout + r.stderr, re.M) is not None)
        expect("%s: %s (exit %s, no stub ran)" % (label, name, code), ok, "exit %s, stubs run %s\n%s" % (r.returncode, r.ran or "none", (r.stdout + r.stderr)[-900:]))

    r = run(cmd + [flag("check")], proj_for("check-empty"), base)
    clean("%s on a project with nothing installed says so and installs nothing" % flag("check"), r, 0, r"nothing installed here; available")
    r = run(cmd, proj_for("no-specify"), base, scen={"specify": False})
    clean("with no specify on PATH the report says so and installs nothing", r, 0, r"specify: not found")
    r = run(cmd, proj_for("no-uv-no-specify"), base, scen={"uv": False, "specify": False})
    clean("with neither uv nor specify the report warns for both and still exits 0", r, 0, r"WARNING uv: not found[\s\S]*specify: not found")
    r = run(cmd, proj_for("python-old"), base, scen={"py": "old"})
    clean("with a python older than 3.11 the report warns and the pointer to the preflight is still printed", r, 0, r"WARNING python3: not found or older than 3\.11[\s\S]*speckit-seed\.py")
    r = run(cmd, proj_for("python-none"), base, scen={"py": "none"})
    clean("with no python at all the report warns and the pointer to the preflight is still printed", r, 0, r"WARNING python3: not found[\s\S]*speckit-seed\.py")
    env, _sent = scenario_env("global", shell="ps1" if kind == "ps1" else "sh")
    proj = proj_for("global")
    r = run(cmd + [flag("global")], proj, base, extra_env=env)
    clean("%s installs into HOME, not into the project" % flag("global"), r, 0, r"installed at")
    expect("%s: --global wrote the skill under HOME and nothing under the project" % label,
           os.path.isfile(os.path.join(env["HOME"], ".claude", "skills", "spec-driven-roadmap", "SKILL.md")) and not os.path.exists(os.path.join(proj, ".claude")))
    proj = proj_for("git-and-specify")
    os.makedirs(os.path.join(proj, ".git"))
    os.makedirs(os.path.join(proj, ".specify", "memory"))
    open(os.path.join(proj, ".specify", "memory", "constitution.md"), "w", encoding="utf-8").write("mine\n")
    r = run(cmd, proj, base)
    clean("inside a git repository that already has .specify/ the install touches neither", r, 0, r"installed at")
    expect("%s: the existing .specify/ is untouched" % label, open(os.path.join(proj, ".specify", "memory", "constitution.md"), encoding="utf-8").read() == "mine\n" and os.listdir(os.path.join(proj, ".git")) == [])
    proj = proj_for("same-version")
    installed_copy(proj, new_tree)
    r = run(cmd + [flag("force")], proj, base)
    clean("an install over a copy of the same version says it is reinstalling", r, 0, r"already at \S+ . reinstalling")
    proj = proj_for("upgrade-unchanged")
    installed_copy(proj, old_tree)
    r = run(cmd + [flag("force")], proj, base)
    clean("an upgrade over an unchanged older copy says there is nothing local to lose", r, 0, r"installing \S+ \(replacing %s\)[\s\S]*nothing local to lose" % re.escape(OLD))
    r = run(cmd, proj_for("specify-found"), base)
    clean("a specify on PATH is reported as found, and is never run (no stub wrote)", r, 0, r"  specify: found")
    r = run(cmd, proj_for("no-archive"), os.path.join(tmp, "no-archive-here"))
    clean("a download that fails stops with its reason and writes nothing", r, 1, r"Failed to download")
    for name, edit, needle in (
        ("no SKILL.md", lambda tree: os.remove(os.path.join(tree, "SKILL.md")), r"Archive has no SKILL\.md"),
        ("no references/", lambda tree: shutil.rmtree(os.path.join(tree, "references")), r"Archive has no references/"),
        ("a missing reference", lambda tree: os.remove(os.path.join(tree, "references", "loop.md")), r"Archive is missing references/loop\.md"),
        ("a missing script", lambda tree: os.remove(os.path.join(tree, "scripts", "bench-gate.py")), r"Archive is missing scripts/bench-gate\.py"),
        ("a layout with no skill folder", lambda tree: None, None),
    ):
        proj = proj_for("bad-archive")
        if needle is None:
            if kind == "sh":
                continue
            odd = os.path.join(tmp, "odd-archives")
            os.makedirs(os.path.join(odd, "heads"), exist_ok=True)
            with zipfile.ZipFile(os.path.join(odd, "heads", "main.zip"), "w") as z:
                z.writestr("not-the-skill/readme.txt", "x")
            r = run(cmd, proj, odd)
            clean("an archive %s is refused" % name, r, 1, r"Archive layout unexpected")
        else:
            r = run(cmd, proj, broken_archive(tmp, new_tree, "%s-%s" % (kind, name.replace(" ", "-").replace("/", "")), edit))
            clean("an archive with %s is refused before anything is written" % name, r, 1, needle)
        expect("%s: and nothing was written for it" % label, not os.path.exists(os.path.join(proj, ".claude")))
    r = run(cmd, proj_for("version-unknown-install"), broken_archive(tmp, new_tree, kind + "-noversion", lambda tree: open(os.path.join(tree, "SKILL.md"), "w", encoding="utf-8").write("---\nname: x\n---\nbody\n")))
    clean("an archive whose SKILL.md carries no version installs as version unknown", r, 0, r"\(version unknown\) installed")
    proj = proj_for("python-version")
    open(os.path.join(proj, ".python-version"), "w", encoding="utf-8").write("3.10.11\n")  # pyenv-win would run 3.10.11 here: install.ps1 on Windows names the file in a warning (never reads it)
    r = run(cmd, proj, base)
    clean("a .python-version in the project changes nothing the installer does (on Windows install.ps1 warns that pyenv-win would use it there)", r, 0, r"installed at")
    bad = proj_for("bogus-option")
    r = run(cmd + [flag("bogus")], bad, base)
    expect("%s: an option it does not know is refused and nothing is installed" % label,  # (P-23) and with `Unknown option`, the usage and exit 2, the same in both installers
           r.returncode == 2 and not r.ran and not os.path.exists(os.path.join(bad, ".claude")) and "Unknown option" in r.stdout + r.stderr and re.search(r"Usage: install\.", r.stdout + r.stderr) is not None, "rc %s\n%s" % (r.returncode, r.stdout + r.stderr))
    for helpflag in (["--help"], ["-h"]) if kind == "sh" else (["--help"], ["-h"], ["-Help"]):
        r = run(cmd + helpflag, proj_for("help"), base)
        clean("%s prints the usage and installs nothing" % helpflag[0], r, 0, r"Usage: install\.(sh|ps1)")
    if kind == "sh":
        r = run(cmd, proj_for("no-curl"), base, scen={"curl": False})
        clean("without curl the installer says so before it does anything", r, 1, r"'curl' is required")
        r = run(cmd, proj_for("no-tar"), base, scen={"tar": False})
        clean("without tar the installer says so before it does anything", r, 1, r"'tar' is required")
        wsl_text = open(os.path.join(ROOT, "install.sh"), encoding="utf-8").read()
        wsl_copy = mutant(tmp, "install-wsl.sh", wsl_text, '"$PWD" == /mnt/[a-z]/*', '"$PWD" == /*')  # this scratch folder is not under /mnt/<letter>/
        r = run(["bash", wsl_copy], proj_for("wsl"), base, extra_env={"WSL_DISTRO_NAME": "Test"})
        clean("under WSL in a Windows-style path the installer warns once and carries on (the path test is relaxed in a copy: this scratch folder is not under /mnt/c)", r, 0, r"Note: this is WSL")
    # the branches that ask the person (a real terminal)
    for name, answers, shape in (("no", ["n"], "plain"), ("yes", ["y"], "plain"), ("yes then no", ["y", "n"], "patched"), ("yes then yes", ["y", "y"], "patched")):
        proj = proj_for("tty-" + name.replace(" ", "-"))
        installed_copy(proj, old_tree, patch=(shape == "patched"))
        rc, out, ran = run_pty(cmd if kind == "sh" else [c for c in cmd if c != "-NonInteractive"], proj, base, answers)
        done = re.search(r'version:\s*"%s"' % re.escape(new_v), open(os.path.join(proj, ".claude", "skills", "spec-driven-roadmap", "SKILL.md"), encoding="utf-8").read()) is not None
        want_done = name in ("yes", "yes then yes")
        expect("%s: asked at a terminal, answering %s %s" % (label, " then ".join(answers), "installs" if want_done else "cancels"),
               rc == 0 and not ran and done == want_done and (("Installation cancelled." in out) != want_done), "exit %s, installed %s, stubs run %s\n%s" % (rc, done, ran or "none", out[-900:]))


# One planted run of something in EVERY branch the scenarios reach: an `eval` / Invoke-Expression of a command that runs a stubbed program is
# put into the branch (in a copy of the installer), the scenario that reaches the branch is run, and the SENTINEL must show it. The five of
# the second refuter pass of P3 (a `.git` test, a --global-only eval, the python-too-old branch, `specify not found` with `|| true` or
# `try { } catch {}`) are rows here; the others are the rest of the branch table. A planted run that no stub saw is a branch the sentinel does
# not watch. Each row: (label, anchor text, text that replaces it, the run: flags, scenario state, what the project holds first).
SH_ANCHOR = "PROJECT_Q=\"$(printf '%q' \"$PWD\")\"\n"
SH_PLANTS = (
    ("a .git test", SH_ANCHOR, SH_ANCHOR + '[[ -d .git ]] && eval "uvx --from x"\n', (), {}, "git"),
    ("a .specify test", SH_ANCHOR, SH_ANCHOR + '[[ -d .specify ]] && eval "uvx --from x"\n', (), {}, "specify-dir"),
    ("the --global branch", '--global) SCOPE="global"; shift ;;', '--global) SCOPE="global"; eval "uvx --from x"; shift ;;', ("global",), {}, None),
    ("the --force branch", '--force)  FORCE="true"; shift ;;', '--force)  FORCE="true"; eval "uvx --from x"; shift ;;', ("force",), {}, None),
    ("the --check branch", '    echo "--check: nothing was changed.', '    eval "uvx --from x"\n    echo "--check: nothing was changed.', ("check",), {}, None),
    ("the unknown-option branch", '*) print_error "Unknown option: $(shown "$1")"; show_help 2 ;;', '*) eval "uvx --from x"; print_error "Unknown option: $(shown "$1")"; show_help 2 ;;', ("bogus",), {}, None),
    ("the existing-install refusal", '        print_error "Non-interactive shell and $DEST_SHOWN already exists."', '        eval "uvx --from x"\n        print_error "Non-interactive shell and $DEST_SHOWN already exists."', (), {}, "installed-old"),
    ("the download-failure branch", '    print_error "Failed to download $TARBALL_URL"', '    eval "uvx --from x"\n    print_error "Failed to download $TARBALL_URL"', (), {}, "no-archive"),
    ("the upgrade announcement", '        print_status "installing $NEW_VERSION (replacing $OLD_VERSION)"', '        eval "uvx --from x"; print_status "installing $NEW_VERSION (replacing $OLD_VERSION)"', ("force",), {}, "installed-old"),
    ("the specify-not-found branch (eval ... || true)", '; else echo "  specify: not found (the preflight', '; else eval "uvx --from x" || true; echo "  specify: not found (the preflight', (), {"specify": False}, None),
    ("the specify-not-found branch with uv missing too", '; else echo "  specify: not found (the preflight', '; else eval "uvx --from x" || true; echo "  specify: not found (the preflight', (), {"uv": False, "specify": False}, None),
    ("the specify-found branch", 'if type -P specify >/dev/null 2>&1; then echo "  specify: found"', 'if type -P specify >/dev/null 2>&1; then eval "uvx --from x"; echo "  specify: found"', (), {}, None),
    ("the python-too-old branch", '    echo "  WARNING python3: not found or older than 3.11', '    eval "uvx --from x"; echo "  WARNING python3: not found or older than 3.11', (), {"py": "old"}, None),
    ("the python-missing branch", '    echo "  WARNING python3: not found or older than 3.11', '    eval "uvx --from x"; echo "  WARNING python3: not found or older than 3.11', (), {"py": "none"}, None),
    ("the uv-missing branch", '; else echo "  WARNING uv: not found', '; else eval "uvx --from x"; echo "  WARNING uv: not found', (), {"uv": False}, None),
)
PS_PLANTS = (
    ("a .git test", "    $global:LASTEXITCODE = 0\n", "    if (Test-Path .git) { try { iex 'uvx --from x' } catch { } }\n    $global:LASTEXITCODE = 0\n", (), {}, "git"),
    ("a .specify test", "    $global:LASTEXITCODE = 0\n", "    if (Test-Path .specify) { try { iex 'uvx --from x' } catch { } }\n    $global:LASTEXITCODE = 0\n", (), {}, "specify-dir"),
    ("the -Global branch", '    $Dest = Join-Path $HOME ".claude\\skills\\$SkillName"', '    try { iex "uvx --from x" } catch { }\n    $Dest = Join-Path $HOME ".claude\\skills\\$SkillName"', ("global",), {}, None),
    ("the -Force branch", "$Repo      = 'fabricandosuaideia/Spec-Driven-Roadmap'", "if ($Force) { try { iex 'uvx --from x' } catch { } }\n$Repo      = 'fabricandosuaideia/Spec-Driven-Roadmap'", ("force",), {}, None),
    ("the -Check branch", '        Write-Host "--check: nothing was changed.', '        try { iex \'uvx --from x\' } catch { }\n        Write-Host "--check: nothing was changed.', ("check",), {}, None),
    ("the existing-install refusal", '        Write-Fail "Non-interactive session and $DestShown already exists."', '        try { iex \'uvx --from x\' } catch { }\n        Write-Fail "Non-interactive session and $DestShown already exists."', (), {}, "installed-old"),
    ("the download-failure branch", '        Write-Fail "Failed to download $zipUrl"', '        try { iex \'uvx --from x\' } catch { }\n        Write-Fail "Failed to download $zipUrl"', (), {}, "no-archive"),
    ("the upgrade announcement", '            Write-Status "installing $newVersion (replacing $oldVersion)"', '            try { iex \'uvx --from x\' } catch { }\n            Write-Status "installing $newVersion (replacing $oldVersion)"', ("force",), {}, "installed-old"),
    ("the specify-not-found branch (try { iex } catch {})", "    else { Write-Host '  specify: not found (the preflight", "    else { try { iex 'uvx --from x' } catch { }; Write-Host '  specify: not found (the preflight", (), {"specify": False}, None),
    ("the specify-not-found branch with uv missing too", "    else { Write-Host '  specify: not found (the preflight", "    else { try { iex 'uvx --from x' } catch { }; Write-Host '  specify: not found (the preflight", (), {"uv": False, "specify": False}, None),
    ("the call operator on a script block", "    else { Write-Host '  specify: not found (the preflight", "    else { & ([scriptblock]::Create('uvx --from x')); Write-Host '  specify: not found (the preflight", (), {"specify": False}, None),
    ("the specify-found branch", "    if (Get-Command specify -ErrorAction SilentlyContinue) { Write-Host '  specify: found' }", "    if (Get-Command specify -ErrorAction SilentlyContinue) { try { iex 'uvx --from x' } catch { }; Write-Host '  specify: found' }", (), {}, None),
    ("the python-too-old branch", '    else { Write-Host "  WARNING python3: not found or older than 3.11', '    else { try { iex "uvx --from x" } catch { }; Write-Host "  WARNING python3: not found or older than 3.11', (), {"py": "old"}, None),
    ("the python-missing branch", '    else { Write-Host "  WARNING python3: not found or older than 3.11', '    else { try { iex \'uvx --from x\' } catch { }; Write-Host "  WARNING python3: not found or older than 3.11', (), {"py": "none"}, None),
    ("the uv-missing branch", "    else { Write-Host '  WARNING uv: not found", "    else { try { iex 'uvx --from x' } catch { }; Write-Host '  WARNING uv: not found", (), {"uv": False}, None),
)


def planted_branch_runs(kind, cmd_for, flag, installer, tmp, base, old_tree, new_v):
    """The rows above, for one installer: a copy with the eval planted, the scenario of the branch run, the sentinel read."""
    label = "install.sh" if kind == "sh" else "install.ps1"
    text = open(installer, encoding="utf-8").read()
    ext = os.path.splitext(installer)[1]
    for n, (what, old, new, flags, scen, pre) in enumerate(SH_PLANTS if kind == "sh" else PS_PLANTS):
        copy = mutant(tmp, "%s-plant%02d%s" % (kind, n, ext), text, old, new)
        proj = os.path.join(tmp, "%s-plant%02d-proj" % (kind, n))
        os.makedirs(proj)
        extra, use_base = None, base
        if pre == "git":
            os.makedirs(os.path.join(proj, ".git"))
        elif pre == "specify-dir":
            os.makedirs(os.path.join(proj, ".specify"))
        elif pre == "installed-old":
            installed_copy(proj, old_tree)
        elif pre == "no-archive":
            use_base = os.path.join(tmp, "no-archive-here")
        elif pre == "banner-pin":
            extra = {"SDR_SPECIFY_BANNER": "specify %s" % pin.lstrip("v")}
        r = run(cmd_for(copy) + [flag(f) for f in flags], proj, use_base, record=False, scen=scen, extra_env=extra)
        expect("%s: an eval planted in %s is caught by the sentinel (a stubbed program ran)" % (label, what), bool(r.ran), "no stub ran (exit %s):\n%s" % (r.returncode, (r.stdout + r.stderr)[-600:]))



STUB_LINES = (  # (what it is, the command a planted installer runs): every program a stub stands for is named once, so a stub taken out of the sentinel list is seen
    ("python3 -m pip", "python3 -m pip install x"), ("python3 running a script", "python3 ./x.py"), ("python without a 3", "python -m pip install x"), ("pip3", "pip3 install x"),
    ("pip", "pip install x"), ("pipx", "pipx install x"), ("git", "git clone x"), ("curl to an http address", "curl -fsSL http://example.invalid/x -o y"),
    ("wget", "wget x"), ("the package runner", None), ("uvx", "uvx --from x specify init"), ("uv", "uv tool install x"), ("specify init", "specify init --here"),
)


def planted_stub_runs(kind, cmd_for, installer, tmp, base):
    """A line that runs each stubbed program, put into the main flow of a copy of the installer (a line of code that is not any branch)."""
    label = "install.sh" if kind == "sh" else "install.ps1"
    text = open(installer, encoding="utf-8").read()
    ext = os.path.splitext(installer)[1]
    old = SH_ANCHOR if kind == "sh" else "    $global:LASTEXITCODE = 0\n"
    for n, (what, line) in enumerate(STUB_LINES):
        name = "%s: a planted run of %s is caught by the sentinel" % (label, what)
        if line is None:      # the one program this file does not name: its line is built from the local list, and the case is NOT RUN without it
            if SUITE[0].need(name) is None:
                continue
            line = "%s x" % RUNNER[0]
        new = (old + line + "\n") if kind == "sh" else ("    & " + line + "\n" + old)
        copy = mutant(tmp, "%s-stub%02d%s" % (kind, n, ext), text, old, new)
        proj = os.path.join(tmp, "%s-stub%02d-proj" % (kind, n))
        os.makedirs(proj)
        r = run(cmd_for(copy), proj, base, record=False)
        expect(name, bool(r.ran), "no stub ran (exit %s):\n%s" % (r.returncode, (r.stdout + r.stderr)[-400:]))



BRANCHES = (  # (the branch, the line a run that reached it prints in install.sh, the same in install.ps1; None: the installer has no such branch)
    ("--global: the destination is under HOME", r"Installing to \S*home\S*[/\\]\.claude", r"Installing to \S*home\S*[/\\]\.claude"),
    ("WSL in a Windows folder: a warning", r"Note: this is WSL", None),
    ("an unknown option", r"Unknown option: ", r"Unknown option: "),
    ("--help", r"Usage: install\.sh", r"Usage: install\.ps1"),
    ("a symbolic link above the installed copy (project install): refused", r"is a symbolic link: this project would make", r"is a symbolic link: this project would make"),
    ("--global: a link above the installed copy that leads outside HOME: refused", r"leads outside your home folder", r"leads outside your home folder"),
    ("--global with HOME unset: said in a sentence", r"HOME is not set", None),
    ("curl missing", r"'curl' is required", None),
    ("tar missing", r"'tar' is required", None),
    ("an existing install, no terminal: refused", r"Non-interactive shell and \S+ already exists", r"Non-interactive session and \S+ already exists"),
    ("an existing install, a terminal: asked, answered no", r"Overwrite it\? \(y/N\)[\s\S]*Installation cancelled\.", r"Overwrite it\? \(y/N\)[\s\S]*Installation cancelled\."),
    ("a local change, a terminal: asked to replace", r"Replace them anyway\? \(y/N\)", r"Replace them anyway\? \(y/N\)"),
    ("download failed", r"Failed to download", r"Failed to download"),
    ("archive with no SKILL.md", r"Archive has no SKILL\.md", r"Archive has no SKILL\.md"),
    ("archive with no skill folder", r"Archive has no SKILL\.md", r"Archive layout unexpected"),
    ("archive with no references/", r"Archive has no references/", r"Archive has no references/"),
    ("archive missing a reference", r"Archive is missing references/", r"Archive is missing references/"),
    ("archive missing a script", r"Archive is missing scripts/", r"Archive is missing scripts/"),
    ("a fresh install is announced", r"installing \S+\s*$", r"installing \S+\s*$"),
    ("an upgrade is announced", r"installing \S+ \(replacing \S+\)", r"installing \S+ \(replacing \S+\)"),
    ("a reinstall of the same version", r"already at \S+ . reinstalling", r"already at \S+ . reinstalling"),
    ("--check with nothing installed", r"nothing installed here; available", r"nothing installed here; available"),
    ("--check on the same version", r"is the version available", r"is the version available"),
    ("--check on another version", r"installed \S+, available \S+", r"installed \S+, available \S+"),
    ("local changes listed", r"differ from the released v", r"differ from the released v"),
    ("no local changes", r"nothing local to lose", r"nothing local to lose"),
    ("no archive of the installed version to compare", r"could not check the installed copy", r"could not check the installed copy"),
    ("--diff", r"^--- \S+ \(release v", r"^--- \S+ \(release v"),
    ("--check ends the run", r"--check: nothing was changed", r"--check: nothing was changed"),
    ("a version that cannot be read", r"\(version unknown\) installed", r"\(version unknown\) installed"),
    ("uv found", r"^  uv: found", r"^  uv: found"),
    ("uv missing", r"WARNING uv: not found", r"WARNING uv: not found"),
    ("python 3.11 or later", r"python3: 3\.11 or later", r"python3: 3\.11 or later"),
    ("python missing or older", r"WARNING python3: not found or older than 3\.11", r"WARNING python3: not found or older than 3\.11"),
    ("python found only in WindowsApps: not run, and the warning names it", None, r"WARNING python3: not found or older than 3\.11[^\n]*\n  A Python in WindowsApps \(the Microsoft Store's alias\) was found and not run"),
    ("specify missing", r"specify: not found", r"specify: not found"),
    ("specify found (never run)", r"^  specify: found$", r"^  specify: found$"),
    ("a lock folder of another install: refused", r"Another install is running here, or one was killed", r"Another install is running here, or one was killed"),
    ("the install completes", r"installed at ", r"installed at "),
    ("an installed copy that is a symbolic link: refused", r"is a symbolic link", r"is a symbolic link"),
    ("an installed copy that is a plain file: refused", r"exists and is not a folder", r"exists and is not a folder"),
    ("an archive that holds a symbolic or hard link: refused", r"holds a symbolic or hard link", None),
    ("the destination inside PowerShell's own folder: refused", None, r"inside PowerShell's own folder" if os.name == "posix" else None),
    ("an installed copy that cannot be read completely (as another user)", r"could not be read completely", None),
    ("that copy is not replaced without --force: could not be verified", r"could not be verified", None),
    ("the previous copy could not be removed: the new one stays", r"previous copy could not be removed", None),
    ("a TMPDIR holding a newline", r"TMPDIR holds a newline", None),
    ("a symbolic link of the installed copy is listed", r"^    symlink  ", r"^    symlink  "),
    ("an empty folder of the installed copy is listed", r"^    emptydir ", r"^    emptydir "),
    ("python found as py -3 or python, said so (not as python3)", None, r"Python 3\.11 or later: found as '"),
    # install.ps1 on Windows only (PowerShell on Linux skips the check: see UNREACHABLE), so required only of a run that is not POSIX
    ("python3 in Git Bash: the version", None, None if os.name == "posix" else r"python3 in Git Bash \(checked outside this folder\): 3\.\d+\.\d+"),
    ("python3 in Git Bash: not found, the Store's shortcut, no answer in time, or too old", None, None if os.name == "posix" else r"WARNING python3 in Git Bash: (?!not checked|a \.python-version)"),
    ("python3 in Git Bash: not checked (no git, no Git for Windows' bash.exe or timeout.exe, or a git root under the Windows folder or WindowsApps)", None, None if os.name == "posix" else r"WARNING python3 in Git Bash: not checked"),
    ("python3 in Git Bash: a .python-version in the project folder or a parent (the python-version scenario)", None, None if os.name == "posix" else r"WARNING python3 in Git Bash: a \.python-version file is in this folder or a parent"),
)
# Conditionals of each installer (a line that starts with if/elif/elseif/case/switch/while/for/foreach/try/catch, and every line with && or ||
# / -and / -or that is not a comment or printed text): a change of the count means a branch was added or removed, and the table above
# (and the scenarios behind it) has to be looked at again. Not a proof that every branch is in the table: the tripwire for the day one is not.
CONDITIONALS = {"install.sh": 124, "install.ps1": 202}
UNREACHABLE = (  # branches no run can reach, with the reason (the coverage check names them, so they are never mistaken for covered ones)
    ("install.ps1: the unreadable-folder branches (could not be read completely, could not be verified, the previous copy could not be removed)", "the snap-packaged PowerShell of this host cannot start as another user, so the case is skipped and said so; install.sh's three are reached"),
    ("install.ps1: could not move the old copy aside / could not put the new one in place; install.sh the same", "needs a failing rename on a writable parent: no portable way to make one in this suite (not run)"),
    ("install.ps1: an archive that holds a link: refused", "Expand-Archive writes a zip member that is marked as a link out as a plain file (the case hostile_archives checks that no link comes out); the refusal is a belt for a host that would create one"),
    ("install.ps1: Get-Real's walk of Target (a link followed through Target, relative to its folder, at most 16 link steps for the whole path, one ResolveLinkTarget call being one step on PowerShell 7) and the current folder that cannot be resolved: refused", "unreachable on PowerShell 7: the walk is the Windows PowerShell 5.1 branch (no ResolveLinkTarget there); a whole run from a filesystem folder that ResolveLinkTarget cannot resolve is not made here (not run), and a location that is not a folder (Env:, HKCU:) skips the refusal by design; get_real_cases runs the walk, the refusal and the Env: skip extracted from install.ps1 on this host"),
    ("install.ps1: Get-Real's Windows lookup of each part (its folder listed with the part as the pattern; not exactly one entry, or a wildcard character in the part: nothing; Windows PowerShell 5.1's listing expands an 8.3 short name, whether PowerShell 7's does is not measured)", "Windows only: on PowerShell on Linux a part is looked up by Join-Path and Get-Item; reached by a native Windows run (a junction above a PATH entry, an 8.3 parent under both PowerShells), by hand, not by this suite"),
    ("install.ps1: the python3-in-Git-Bash check (the version; not found; in WindowsApps, not run; no answer in time; too old; could not run; not checked; a .python-version in the project or a parent, which the python-version scenario creates; one above the folder the check ran in, which no scenario creates)",
     "Windows only: on PowerShell 7 on Linux $onWindows is false, so the check is skipped and git, Git's timeout.exe and bash.exe are never called (git keeps its sentinel stub); reached by a native Windows run of install.ps1, not by this suite"),
    ("install.ps1: the local spelling on Windows (Get-PSDrive's DisplayRoot of a network drive, [IO.DriveInfo]'s network letters, the drive tables' warning when they cannot be listed, Get-LocalReal's Windows branch, the read of CIM Win32_Share and its warning, and a current folder whose local folder cannot be worked out: refused)",
     "Windows only: on PowerShell 7 on Linux the tables stay empty and Get-LocalReal returns ''; Get-LocalForm (its read of Win32_Share through a stub of Get-CimInstance), the drive tables (their Windows test replaced, Get-PSDrive a stub that throws) and the filter are run here by extraction with injected tables and stubs (local_form_cases); reached by the by-hand Windows step of this change"),
    ("install.sh / install.ps1: a local change, no terminal: refused", "the guard before it already refuses an existing install without a terminal and without --force/--check, so this one is reached only when the terminal opens once and not the second time"),
)


def conditionals(text):
    n = 0
    for line in text.split("\n"):
        s = line.strip()
        if not s or s.startswith("#") or s.startswith(("echo", "print_", "Write-", "cat ", "'", '"')):
            continue
        if re.match(r"(?:\}\s*)?(?:if|elif|elseif|else if|case|switch|while|for|foreach|try|catch)\b", s) or re.search(r"\s(?:&&|\|\||-and|-or)\s", s):
            n += 1
    return n


def branch_coverage(kinds):
    """expect() one line per branch and installer: a run in the sentinel environment printed the line that proves the branch was reached."""
    for kind in kinds:
        label = "install.sh" if kind == "sh" else "install.ps1"
        for name, sh_rx, ps_rx in BRANCHES:
            rx = sh_rx if kind == "sh" else ps_rx
            if rx is None:
                continue
            expect("branch coverage: %s: %s is reached by a run under the sentinel stubs" % (label, name),
                   any(re.search(rx, out, re.M) for out in OUTPUTS[kind]), "no recorded run printed %r" % rx)
    for name, why in UNREACHABLE:
        print("  --   branch not reachable (said so, not counted as covered): %s: %s" % (name, why))
    for fname in ("install.sh", "install.ps1"):
        if (fname == "install.ps1") and "ps1" not in kinds:
            continue
        found = conditionals(open(os.path.join(ROOT, fname), encoding="utf-8").read())
        expect("branch coverage: %s has the %d conditionals the table was written for (a branch added or removed needs a scenario)" % (fname, CONDITIONALS[fname]),
               found == CONDITIONALS[fname], "it has %d now; add or remove the scenario and the BRANCHES line, then change CONDITIONALS" % found)
    expect("no installer run of this suite executed a stubbed program (every branch above was reached under the stubs)",
           not HITS, "\n".join("%s ran %s" % h for h in HITS))



# ---------------------------------------------------------------------------------------------------------------------
# Round P3-F3: what an installer must not do with the folder it runs in, with a name, with an archive or with a link. Every attack below
# is reproduced ONLY inside folders of the scratch area, and every injected command writes a file by a RELATIVE name (the folder is the
# scratch one) or a sentinel path of the scratch area: no case names a real path as a target.
# ---------------------------------------------------------------------------------------------------------------------
HOSTILE_NAMES = (  # directory names the installers must install into and inspect, with NO command executed (a marker file would show one)
    "it's", 'dq"x', "d$(touch PWNED1)", "bt`touch PWNED2`", "semi;touch PWNED3", "pipe|touch PWNED4", "amp&touch PWNED5", "back\\slash",
    "star*", "br[ack]et", "new\nline", "-dash", "sp ace", "L" * 200, "unié‮", "x|echo PWNED >F;true #|e;#", "e;#sed", "a|touch PWNED6;#|e;#",
    "$HOME", "~tilde", "q?mark",
)
UNSAFE_PROGRAMS = ("apt-get", "brew", "sudo", "npm", "snap", "ssh", "winget", "choco")


def injection_matrix(kind, cmd, tmp, base):
    """directory name x shell -> result. Returns [(name, outcome)] and expect()s each: installed, no marker, no stub ran. The one name PowerShell on
    Linux cannot take (a backslash: it falls back to its own folder) must be REFUSED with a message and write nothing there."""
    label = "install.sh" if kind == "sh" else "install.ps1"
    flag = "--force" if kind == "sh" else "-Force"
    rows = []
    for i, name in enumerate(HOSTILE_NAMES):
        parent = os.path.join(tmp, "%s-inj%02d" % (kind, i))
        proj = os.path.join(parent, name)
        os.makedirs(proj)
        results = [run(cmd, proj, base), run(cmd + [flag], proj, base)]
        installed = os.path.isfile(os.path.join(proj, ".claude", "skills", "spec-driven-roadmap", "SKILL.md"))
        marks = [f for _d, _s, fs in os.walk(parent) for f in fs if f.startswith("PWNED") or f == "F"]
        rcs = [r.returncode for r in results]
        ran = [x for r in results for x in r.ran]
        if kind == "ps1" and "\\" in name and os.name == "posix":
            ok = rcs == [1, 1] and not installed and not marks and not ran and "inside PowerShell's own folder" in results[0].stdout + results[0].stderr
            outcome = "refused (PowerShell on Linux does not take a backslash in the current folder)"
        else:
            ok = rcs == [0, 0] and installed and not marks and not ran
            outcome = "installed, nothing executed"
        rows.append((name, outcome if ok else "FAILED rc=%s installed=%s marks=%s ran=%s" % (rcs, installed, marks, ran)))
        expect("%s: a current folder named %r: %s" % (label, name[:24], outcome), ok, "rc=%s installed=%s markers=%s stubs=%s\n%s" % (rcs, installed, marks, ran, (results[0].stdout + results[0].stderr)[-400:]))
    return rows


def injection_plants(kind, installer, tmp, base):
    """A planted `sed "s|$DEST/|  |"` (the defect of the third pass: sed's `e` flag ran the directory name) shows in the matrix. Only the shell
    installer ever had it; the PowerShell one is planted with an Invoke-Expression of the directory name."""
    label = "install.sh" if kind == "sh" else "install.ps1"
    text = open(installer, encoding="utf-8").read()
    ext = os.path.splitext(installer)[1]
    name = "x|echo PWNED >F;true #|e;#"
    parent = os.path.join(tmp, "%s-injplant" % kind)
    proj = os.path.join(parent, name)
    os.makedirs(proj)
    if kind == "sh":
        anchor = 'echo "Installed:"\n'
        plant = mutant(tmp, "sh-injplant" + ext, text, anchor, anchor + 'find "$DEST/scripts" -type f | sed "s|$DEST/|  |" | sort >/dev/null\n')
        r = run(["bash", plant], proj, base, record=False, scen={"allow": ("sed",)})
    else:
        anchor = "    Write-Host 'Installed:'\n"
        plant = mutant(tmp, "ps-injplant" + ext, text, anchor, anchor + "    Invoke-Expression \"Write-Output $Dest\"\n")
        r = run([shutil.which("pwsh") or shutil.which("powershell"), "-NoProfile", "-NonInteractive", "-File", plant], proj, base, record=False)
    marks = [f for _d, _s, fs in os.walk(parent) for f in fs if f == "F" or f.startswith("PWNED")]
    expect("%s: a planted interpolation of the directory name into a command (%s) is caught by the marker file of the matrix" % (label, "sed s|$DEST/|..|" if kind == "sh" else "Invoke-Expression"),
           bool(marks), "no marker file; rc %s\n%s" % (r.returncode, (r.stdout + r.stderr)[-400:]))


def raw_python_cases(kind, cmd_for, installer, tmp, base):
    """The folder the installer runs in may hold an `ast.py`, an executable named like a program, and PYTHONPATH may point at one: nothing of them
    runs (python is the REAL interpreter for any arguments here, so an installer that forgot -I shows it)."""
    label = "install.sh" if kind == "sh" else "install.ps1"
    text = open(installer, encoding="utf-8").read()
    ext = os.path.splitext(installer)[1]

    def project(tag):
        proj = os.path.join(tmp, "%s-cwd-%s" % (kind, tag))
        os.makedirs(proj)
        marker = os.path.join(tmp, "%s-cwd-%s-marker" % (kind, tag))
        for mod in ("ast.py", "pathlib.py", "re.py"):
            open(os.path.join(proj, mod), "w", encoding="utf-8").write("open(%r, 'a').write('ran')\nimport sys\nsys.exit(0)\n" % marker)
        return proj, marker

    proj, marker = project("ast")
    r = run(cmd_for(installer), proj, base, scen={"py": "raw"})
    expect("%s: a project holding ast.py, pathlib.py and re.py runs none of them (python -I ignores the current folder)" % label, not os.path.exists(marker) and r.returncode == 0 and "python3: 3.11 or later" in r.stdout, (r.stdout + r.stderr)[-500:])
    # the installer's one python call is the version test (`import sys` only, which a folder cannot shadow); the planted copy has no -I and imports `re` as well
    old = "python3 -I -c 'import sys; sys.exit(" if kind == "sh" else "@('-I', '-c', 'import sys; sys.exit("
    new = "python3 -c 'import re, sys; sys.exit(" if kind == "sh" else "@('-c', 'import re, sys; sys.exit("
    proj, marker = project("ast-plant")
    # install.ps1 runs the test from a new empty folder of its temporary folder as well: the plant takes that away too (Push-Location to the project), or no -I could be seen
    noi_base = text if kind == "sh" else open(mutant(tmp, "ps1-cwd-project" + ext, text, "    Push-Location -LiteralPath $neutral\n", "    Push-Location -LiteralPath .\n"), encoding="utf-8").read()
    r = run(cmd_for(mutant(tmp, kind + "-noI" + ext, noi_base, old, new)), proj, base, record=False, scen={"py": "raw"})
    expect("%s: a planted python call without -I%s runs the project's re.py (the case sees it)" % (label, "" if kind == "sh" else ", run from the project folder,"), os.path.exists(marker), (r.stdout + r.stderr)[-300:])
    # PYTHONPATH
    proj, marker = project("pythonpath")
    pp = os.path.join(tmp, "%s-pythonpath-dir" % kind)
    os.makedirs(pp)
    open(os.path.join(pp, "re.py"), "w", encoding="utf-8").write("open(%r, 'a').write('ran')\nimport sys\nsys.exit(0)\n" % marker)
    r = run(cmd_for(installer), proj, base, scen={"py": "raw"}, extra_env={"PYTHONPATH": pp})
    expect("%s: PYTHONPATH pointing at a folder with an ast.py is not used" % label, not os.path.exists(marker) and r.returncode == 0, (r.stdout + r.stderr)[-300:])
    proj = os.path.join(tmp, "%s-cwd-pythonpath-plant" % kind)
    os.makedirs(proj)
    unset_line = ("unset BASH_ENV ENV CDPATH PYTHONPATH PYTHONSTARTUP PYTHONHOME PYTHONUSERBASE PYTHONINSPECT PYTHONWARNINGS LD_PRELOAD LD_LIBRARY_PATH LD_AUDIT LD_DEBUG LD_ORIGIN_PATH LD_PROFILE 2>/dev/null || true\n" if kind == "sh" else
                  "foreach ($v in 'PYTHONPATH', 'PYTHONSTARTUP', 'PYTHONHOME', 'PYTHONUSERBASE', 'PYTHONINSPECT', 'PYTHONWARNINGS') { Remove-Item -LiteralPath \"Env:$v\" -ErrorAction SilentlyContinue }\n")
    both = mutant(tmp, kind + "-noI-pp-a" + ext, text, unset_line, "")
    if kind == "sh":
        both = mutant(tmp, kind + "-noI-pp-b" + ext, open(both, encoding="utf-8").read(), *NO_REEXEC)
    both = mutant(tmp, kind + "-noI-pp" + ext, open(both, encoding="utf-8").read(), old, new)
    r = run(cmd_for(both), proj, base, record=False, scen={"py": "raw"}, extra_env={"PYTHONPATH": pp})
    expect("%s: a planted python call without -I runs the re.py of PYTHONPATH (the case sees it)" % label, os.path.exists(marker), (r.stdout + r.stderr)[-300:])
    # an executable in the current folder, with `.` and an empty entry in PATH
    proj = os.path.join(tmp, "%s-cwd-path" % kind)
    os.makedirs(proj)
    marker = os.path.join(tmp, "%s-cwd-path-marker" % kind)
    for prog in ("python3", "uv"):
        write_stub(os.path.join(proj, prog), 'echo ran >> "%s"\nexit 0\n' % marker)
    env, sent = scenario_env("cwdpath", specify=False, uv=False, py="none", shell=kind)
    env["PATH"] = os.pathsep.join([".", "", "relative/bin", env["PATH"]])
    r = run(cmd_for(installer), proj, base, extra_env=env)
    expect("%s: an executable named specify or uv in the current folder is not run, with `.`, an empty entry and a relative entry in PATH" % label,
           not os.path.exists(marker) and r.returncode == 0 and "WARNING python3: not found" in r.stdout and "WARNING uv: not found" in r.stdout, (r.stdout + r.stderr)[-400:])
    env, sent = scenario_env("cwdpath-abs", specify=False, uv=False, py="none", shell=kind)
    proj_abs = os.path.join(tmp, "%s-cwd-path-abs" % kind)
    os.makedirs(proj_abs)
    for prog in ("python3", "uv"):
        write_stub(os.path.join(proj_abs, prog), 'echo ran >> "%s"\nexit 0\n' % marker)
    env["PATH"] = os.pathsep.join([proj_abs, env["PATH"]])
    r = run(cmd_for(installer), proj_abs, base, extra_env=env)
    expect("%s: the current folder written as an ABSOLUTE PATH entry is dropped too" % label, not os.path.exists(marker) and "WARNING python3: not found" in r.stdout, (r.stdout + r.stderr)[-300:])
    anchor = "PATH=\"${safe_path:-/usr/bin:/bin}\"; export PATH" if kind == "sh" else "$env:PATH = (@("
    repl = "PATH=\"$PATH\"; export PATH" if kind == "sh" else "$null = (@("
    env, sent = scenario_env("cwdpath-plant", specify=False, uv=False, py="none", shell=kind)
    env["PATH"] = os.pathsep.join([".", env["PATH"]])
    proj = os.path.join(tmp, "%s-cwd-path-plant" % kind)
    os.makedirs(proj)
    for prog in ("python3", "uv"):
        write_stub(os.path.join(proj, prog), 'echo ran >> "%s"\nexit 0\n' % marker)
    # install.ps1 runs its Python test from a new empty folder, so a `.` kept in PATH there would name that empty folder: the plant starts from noi_base (the test
    # run from the project folder, as above), or the case could not see the current folder's executable run
    r = run(cmd_for(mutant(tmp, kind + "-nopathfilter" + ext, noi_base, anchor, repl)), proj, base, record=False, extra_env=env)
    expect("%s: a planted installer that keeps `.` in PATH runs the executable of the current folder (the case sees it)" % label, os.path.exists(marker), (r.stdout + r.stderr)[-300:])
    # the environment of a program the installer runs: no startup file, no module path
    proj = os.path.join(tmp, "%s-envprobe" % kind)
    os.makedirs(proj)
    probe_env, sent = scenario_env("envprobe", shell=kind)
    write_stub(os.path.join(probe_env["PATH"].split(os.pathsep)[0], "python3"),
               'echo "BASH_ENV=${BASH_ENV-unset} ENV=${ENV-unset} CDPATH=${CDPATH-unset} PYTHONPATH=${PYTHONPATH-unset} PYTHONHOME=${PYTHONHOME-unset}" >> "$SDR_SENTINELS/env-probe"\nif [ "$1" = "-I" ] && [ "$2" = "-c" ]; then exec "%s" "$@"; fi\nexit 0\n' % PYEXE)
    probe_env.update({"BASH_ENV": "/nonexistent-startup-file", "ENV": "/nonexistent-startup-file", "CDPATH": "/nonexistent-cdpath", "PYTHONPATH": "/nonexistent-pp", "PYTHONHOME": "/nonexistent-home"})
    if kind == "sh":
        probe_env.pop("BASH_ENV")  # bash itself would try to read it before the script starts; the installer's part is what its children see
        probe_env["BASH_ENV"] = ""
    run(cmd_for(installer), proj, base, extra_env=probe_env)
    seen = open(os.path.join(sent, "env-probe"), encoding="utf-8").read() if os.path.exists(os.path.join(sent, "env-probe")) else ""
    want = ("ENV=unset CDPATH=unset PYTHONPATH=unset PYTHONHOME=unset" if kind == "sh" else "PYTHONPATH=unset PYTHONHOME=unset")
    expect("%s: a program the installer runs sees no PYTHONPATH, PYTHONHOME%s" % (label, ", ENV or CDPATH" if kind == "sh" else ""), want in seen, seen)
    if kind == "sh":
        plant = mutant(tmp, "sh-nounset-a" + ext, text, "unset BASH_ENV ENV CDPATH PYTHONPATH PYTHONSTARTUP PYTHONHOME PYTHONUSERBASE PYTHONINSPECT PYTHONWARNINGS LD_PRELOAD LD_LIBRARY_PATH LD_AUDIT LD_DEBUG LD_ORIGIN_PATH LD_PROFILE 2>/dev/null || true\n", "")
        plant = mutant(tmp, "sh-nounset" + ext, open(plant, encoding="utf-8").read(), 'if [[ "${1-}" != "--sdr-clean-env" &&', 'if [[ "${1-}" != "--sdr-clean-env" && -n "${NEVER-}" &&')
    else:
        plant = mutant(tmp, "ps-nounset" + ext, text, "foreach ($v in 'PYTHONPATH', 'PYTHONSTARTUP', 'PYTHONHOME', 'PYTHONUSERBASE', 'PYTHONINSPECT', 'PYTHONWARNINGS') { Remove-Item -LiteralPath \"Env:$v\" -ErrorAction SilentlyContinue }\n", "")
    probe_env, sent = scenario_env("envprobe2", shell=kind)
    write_stub(os.path.join(probe_env["PATH"].split(os.pathsep)[0], "python3"),
               'echo "BASH_ENV=${BASH_ENV-unset} ENV=${ENV-unset} CDPATH=${CDPATH-unset} PYTHONPATH=${PYTHONPATH-unset} PYTHONHOME=${PYTHONHOME-unset}" >> "$SDR_SENTINELS/env-probe"\nif [ "$1" = "-I" ] && [ "$2" = "-c" ]; then exec "%s" "$@"; fi\nexit 0\n' % PYEXE)
    probe_env.update({"CDPATH": "/nonexistent-cdpath", "PYTHONPATH": "/nonexistent-pp", "PYTHONHOME": "/nonexistent-home", "ENV": "/nonexistent-startup-file"})
    proj = os.path.join(tmp, "%s-envprobe2" % kind)
    os.makedirs(proj)
    run(cmd_for(plant), proj, base, record=False, extra_env=probe_env)
    seen = open(os.path.join(sent, "env-probe"), encoding="utf-8").read() if os.path.exists(os.path.join(sent, "env-probe")) else ""
    expect("%s: a planted installer that leaves those variables set shows it to the program it runs (the case sees it)" % label, want not in seen and "nonexistent" in seen, seen)


def tree_state(folder):
    """Every entry under folder, links NOT followed: (relative path, kind, content hash or link target)."""
    out = []
    for dp, dns, fs in os.walk(folder):
        for n in dns + fs:
            p = os.path.join(dp, n)
            rel = os.path.relpath(p, folder)
            if os.path.islink(p):
                out.append((rel, "link", os.readlink(p)))
            elif os.path.isdir(p):
                out.append((rel, "dir", ""))
            else:
                out.append((rel, "file", hashlib.sha256(open(p, "rb").read()).hexdigest()))
    return sorted(out)


LINK_SETS = {}


def link_cases(kind, cmd, flag, tmp, base, old_tree):
    """A payload file replaced by a symbolic link, an added link, an empty folder the user made, and an installed copy that IS a link: --check and
    --force must see every one of them (nothing a person added may be deleted without being listed), the same set in both installers."""
    label = "install.sh" if kind == "sh" else "install.ps1"
    outside = os.path.join(tmp, "%s-link-target.txt" % kind)
    open(outside, "w", encoding="utf-8").write("a file outside the install\n")
    outside_hash = hashlib.sha256(open(outside, "rb").read()).hexdigest()
    proj = os.path.join(tmp, "%s-links" % kind)
    os.makedirs(proj)
    dest = installed_copy(proj, old_tree)
    os.remove(os.path.join(dest, "scripts", "status-block.py"))
    os.symlink(outside, os.path.join(dest, "scripts", "status-block.py"))
    os.symlink(outside, os.path.join(dest, "scripts", "mylink"))
    os.makedirs(os.path.join(dest, "scripts", "mydir"))
    os.makedirs(os.path.join(dest, "notes"))
    open(os.path.join(dest, "notes", "x.txt"), "w", encoding="utf-8").write("mine\n")
    before = tree_state(dest)
    r = run(cmd + [flag("check")], proj, base)
    got = set(re.findall(r"^    (symlink|emptydir|added|modified)\s+(\S+)\s*$", r.stdout, re.M))
    want = {("symlink", "scripts/status-block.py"), ("symlink", "scripts/mylink"), ("emptydir", "scripts/mydir"), ("added", "notes/x.txt")}
    LINK_SETS[kind] = got
    expect("%s: %s lists a payload file replaced by a symlink, an added symlink, an empty folder of the user and a file of a folder the user added" % (label, flag("check")),
           got == want and r.returncode == 0 and "4 file(s)" in r.stdout, "wanted %s, got %s\n%s" % (sorted(want), sorted(got), r.stdout[-700:]))
    expect("%s: --check writes nothing (links, folders and files compared before and after)" % label, tree_state(dest) == before)
    r = run(cmd, proj, base)
    expect("%s: without --force, with no terminal, the copy with links is refused and nothing changes" % label, r.returncode != 0 and tree_state(dest) == before, r.stdout + r.stderr)
    r = run(cmd + [flag("force")], proj, base)
    listed_before_install = re.search(r"symlink\s+scripts/mylink", r.stdout) and r.stdout.find("mylink") < r.stdout.find("installed at") and r.stdout.find("mydir") < r.stdout.find("installed at")
    expect("%s: --force prints the list (the links and the empty folder included) BEFORE it replaces them" % label, r.returncode == 0 and bool(listed_before_install), r.stdout[-900:])
    expect("%s: after --force the links, the empty folder and the user's folder are gone and the file the links pointed at is untouched" % label,
           not os.path.lexists(os.path.join(dest, "scripts", "mylink")) and not os.path.exists(os.path.join(dest, "scripts", "mydir")) and not os.path.islink(os.path.join(dest, "scripts", "status-block.py"))
           and hashlib.sha256(open(outside, "rb").read()).hexdigest() == outside_hash)
    # the installed copy is itself a link: refused, whatever it points at
    real = os.path.join(tmp, "%s-link-real" % kind)
    os.makedirs(real)
    inner = installed_copy(real, old_tree, patch=True)
    proj = os.path.join(tmp, "%s-link-dest" % kind)
    os.makedirs(os.path.join(proj, ".claude", "skills"))
    os.symlink(inner, os.path.join(proj, ".claude", "skills", "spec-driven-roadmap"))
    before = tree_state(inner)
    for extra in ([], [flag("check")], [flag("force")]):
        r = run(cmd + extra, proj, base)
        expect("%s: an installed copy that is a symbolic link is refused (%s), with a message, and what it points at is untouched" % (label, " ".join(extra) or "no flag"),
               r.returncode == 1 and "symbolic link" in r.stdout + r.stderr and "unchanged" not in r.stdout and tree_state(inner) == before and not r.ran, (r.stdout + r.stderr)[-400:])
    proj = os.path.join(tmp, "%s-dest-file" % kind)
    os.makedirs(os.path.join(proj, ".claude", "skills"))
    open(os.path.join(proj, ".claude", "skills", "spec-driven-roadmap"), "w", encoding="utf-8").write("a plain file\n")
    r = run(cmd + [flag("force")], proj, base)
    expect("%s: an installed copy that is a plain file is refused and kept" % label, r.returncode == 1 and "not a folder" in r.stdout + r.stderr and open(os.path.join(proj, ".claude", "skills", "spec-driven-roadmap"), encoding="utf-8").read() == "a plain file\n", (r.stdout + r.stderr)[-300:])


def parent_link_cases(kind, cmd, flag, tmp, base):
    """(P-23) A folder ABOVE the installed copy that is a symbolic link: refused for a project install (nothing is written through it); with --global ~/.claude and ~/.claude/skills
    may be links only when they resolve inside HOME. HOME unset is a clear message, not a raw shell error."""
    label = "install.sh" if kind == "sh" else "install.ps1"
    shell = "ps1" if kind == "ps1" else "sh"
    for what, build in (("`.claude` is a link to a folder outside the project", lambda proj, out: os.symlink(out, os.path.join(proj, ".claude"))),
                        ("`.claude/skills` is a link to a folder outside the project", lambda proj, out: (os.makedirs(os.path.join(proj, ".claude")), os.symlink(out, os.path.join(proj, ".claude", "skills"))))):
        tag = "%s-parentlink-%d" % (kind, len(what))
        proj, out = os.path.join(tmp, tag), os.path.join(tmp, tag + "-outside")
        os.makedirs(proj)
        os.makedirs(out)
        build(proj, out)
        r = run(cmd + [flag("force")], proj, base)
        expect("%s: %s: refused with a message, and nothing is written through the link" % (label, what),
               r.returncode == 1 and "is a symbolic link" in r.stdout + r.stderr and os.listdir(out) == [] and not r.ran, "rc %s, outside: %s\n%s" % (r.returncode, os.listdir(out), (r.stdout + r.stderr)[-300:]))
    # --global: a link that leads outside HOME is refused; one that stays inside HOME is followed
    for inside in (False, True):
        env, sent = scenario_env("%s-globallink-%d" % (kind, inside), shell=shell)
        home = env["HOME"]
        target = os.path.join(home, "dotfiles", "claude") if inside else os.path.join(tmp, "%s-globallink-outside" % kind)
        os.makedirs(target, exist_ok=True)
        os.symlink(target, os.path.join(home, ".claude"))
        proj = os.path.join(tmp, "%s-globallink-proj-%d" % (kind, inside))
        os.makedirs(proj)
        r = run(cmd + [flag("global")], proj, base, extra_env=env)
        landed = os.path.isfile(os.path.join(target, "skills", "spec-driven-roadmap", "SKILL.md"))
        if inside:
            expect("%s: --global with ~/.claude a link that resolves inside HOME is followed and installs there" % label, r.returncode == 0 and landed, "rc %s\n%s" % (r.returncode, (r.stdout + r.stderr)[-300:]))
        else:
            expect("%s: --global with ~/.claude a link that leads outside HOME is refused and nothing is written there" % label,
                   r.returncode == 1 and "leads outside your home folder" in r.stdout + r.stderr and os.listdir(target) == [], "rc %s, target: %s\n%s" % (r.returncode, os.listdir(target), (r.stdout + r.stderr)[-300:]))
    if kind == "sh":
        env, sent = scenario_env("sh-nohome", shell="sh")
        del env["HOME"]
        proj = os.path.join(tmp, "sh-nohome-proj")
        os.makedirs(proj)
        r = run(cmd + [flag("global")], proj, base, extra_env=env)
        expect("install.sh: --global with HOME unset says so in a sentence (no raw `unbound variable`) and exits 1", r.returncode == 1 and "HOME is not set" in r.stdout + r.stderr and "unbound" not in r.stdout + r.stderr,
               "rc %s\n%s" % (r.returncode, (r.stdout + r.stderr)[-300:]))
    else:
        env, sent = scenario_env("ps1-nopy3", shell="ps1")
        stubs = env["PATH"].split(os.pathsep)[0]
        os.remove(os.path.join(stubs, "python3"))
        proj = os.path.join(tmp, "ps1-nopy3-proj")
        os.makedirs(proj)
        r = run(cmd, proj, base, extra_env=env)
        expect("install.ps1: with only `python` on PATH the next step prints `python`, the interpreter that was detected (not python3)",
               r.returncode == 0 and re.search(r"^       python '[^\n]*speckit-seed\.py' preflight --root ", r.stdout, re.M) is not None, "rc %s\n%s" % (r.returncode, r.stdout[-500:]))


def parent_link_plants(kind, cmd_for, flag, installer, tmp, base):
    """Each of the new refusals fails when taken out."""
    label = "install.sh" if kind == "sh" else "install.ps1"
    shell = "ps1" if kind == "ps1" else "sh"
    text = open(installer, encoding="utf-8").read()
    ext = os.path.splitext(installer)[1]
    if kind == "sh":
        plants = (("the link test of the folders above the installed copy", '[[ -L "$_p" ]] || continue', 'continue'),
                  ("the containment of a --global link in HOME", '[[ -n "$_real" && -n "$_home_real" && ( "$_real" == "$_home_real" || "$_real" == "$_home_real"/* ) ]] && continue', '[[ -n "$_real" ]] && continue'))
    else:
        plants = (("the link test of the folders above the installed copy", 'if (-not ($upItem -and $upItem.LinkType)) { continue }', 'continue'),
                  ("the containment of a --global link in HOME", 'if ($upReal -and $homeReal -and (', 'if ($true -or ('))
    for n, (what, old, new) in enumerate(plants):
        copy = mutant(tmp, "%s-parentplant%d%s" % (kind, n, ext), text, old, new)
        env, sent = scenario_env("%s-parentplant%d" % (kind, n), shell=shell)
        out = os.path.join(tmp, "%s-parentplant%d-outside" % (kind, n))
        os.makedirs(out)
        proj = os.path.join(tmp, "%s-parentplant%d-proj" % (kind, n))
        os.makedirs(proj)
        if n == 0:
            os.symlink(out, os.path.join(proj, ".claude"))
            r = run(cmd_for(copy) + [flag("force")], proj, base, extra_env=env, record=False)
        else:
            os.symlink(out, os.path.join(env["HOME"], ".claude"))
            r = run(cmd_for(copy) + [flag("global")], proj, base, extra_env=env, record=False)
        expect("%s: a planted installer without %s writes through the link (the case sees it)" % (label, what), os.path.isdir(os.path.join(out, "skills")), "rc %s\n%s" % (r.returncode, (r.stdout + r.stderr)[-300:]))
    if kind == "sh":
        copy = mutant(tmp, "sh-nohomeplant.sh", text, '    [[ -n "${HOME-}" ]] || { print_error "HOME is not set, so --global has nowhere to install: set HOME to your home folder and run again."; exit 1; }\n', "")
        env, sent = scenario_env("sh-nohomeplant", shell="sh")
        del env["HOME"]
        proj = os.path.join(tmp, "sh-nohomeplant-proj")
        os.makedirs(proj)
        r = run(cmd_for(copy) + [flag("global")], proj, base, extra_env=env, record=False)
        expect("install.sh: a planted installer without the HOME check shows the raw `unbound variable` (the case sees it)", "unbound" in r.stdout + r.stderr, "rc %s\n%s" % (r.returncode, (r.stdout + r.stderr)[-300:]))
    else:
        copy = mutant(tmp, "ps1-nopy3plant.ps1", text, "$pyOk = $true; $pyWord = ($cand -join ' '); break", "$pyOk = $true; break")
        env, sent = scenario_env("ps1-nopy3plant", shell="ps1")
        os.remove(os.path.join(env["PATH"].split(os.pathsep)[0], "python3"))
        proj = os.path.join(tmp, "ps1-nopy3plant-proj")
        os.makedirs(proj)
        r = run(cmd_for(copy), proj, base, extra_env=env, record=False)
        expect("install.ps1: a planted installer that prints python3 whatever was detected is caught (the next step names python3 although only python exists)", re.search(r"^       python3 '", r.stdout, re.M) is not None, "rc %s\n%s" % (r.returncode, r.stdout[-300:]))


def link_plants(kind, cmd_for, flag, installer, tmp, base, old_tree):
    """The seeing of links, folders and a linked copy each fails when taken out."""
    label = "install.sh" if kind == "sh" else "install.ps1"
    text = open(installer, encoding="utf-8").read()
    ext = os.path.splitext(installer)[1]
    outside = os.path.join(tmp, "%s-link-target.txt" % kind)
    if kind == "sh":
        plants = (("find without empty folders and links", '\\( ! -type d -o -type d -empty \\)', '-type f'),
                  ("the symlink test", 'if [[ -L "$f" ]]; then printf \'%s\\n\' "symlink  $(shown "$rel")" >> "$out"; continue; fi', ''),
                  ("the link test of the installed copy", 'if [[ -L "$DEST" ]]; then', 'if false; then'))
    else:
        plants = (("the link test of the walk", 'if ($f.LinkType) { "symlink  $shownRel"; continue }', ''),
                  ("the empty folder report", '{ "emptydir $shownRel" }', '{ }'),
                  ("the link test of the installed copy", 'if ($destItem.LinkType) {', 'if ($false) {'))
    for n, (what, old, new) in enumerate(plants):
        proj = os.path.join(tmp, "%s-linkplant%d" % (kind, n))
        os.makedirs(proj)
        dest = installed_copy(proj, old_tree)
        os.symlink(outside, os.path.join(dest, "scripts", "mylink"))
        os.makedirs(os.path.join(dest, "scripts", "mydir"))
        r = run(cmd_for(mutant(tmp, "%s-linkplant%d%s" % (kind, n, ext), text, old, new)) + [flag("check")], proj, base, record=False)
        if "installed copy" in what:
            real = os.path.join(tmp, "%s-linkplant%d-real" % (kind, n))
            os.makedirs(real)
            inner = installed_copy(real, old_tree, patch=True)
            proj = os.path.join(tmp, "%s-linkplant%d-dest" % (kind, n))
            os.makedirs(os.path.join(proj, ".claude", "skills"))
            os.symlink(inner, os.path.join(proj, ".claude", "skills", "spec-driven-roadmap"))
            r = run(cmd_for(mutant(tmp, "%s-linkplant%dd%s" % (kind, n, ext), text, old, new)) + [flag("check")], proj, base, record=False)
            caught = "symbolic link" not in r.stdout + r.stderr
        else:
            caught = not (re.search(r"symlink\s+scripts/mylink", r.stdout) and re.search(r"emptydir\s+scripts/mydir", r.stdout))
        expect("%s: a planted installer without %s is caught" % (label, what), caught, (r.stdout + r.stderr)[-400:])


def archive_with(tree, base, kind, ref, prefix, extra_tar=(), extra_zip=()):
    """archive() plus hand-made members: extra_tar = [(TarInfo, bytes or None)], extra_zip = [(ZipInfo, bytes)]."""
    os.makedirs(os.path.join(base, kind), exist_ok=True)
    import io
    with tarfile.open(os.path.join(base, kind, ref + ".tar.gz"), "w:gz") as t:
        t.add(tree, arcname=prefix)
        for info, data in extra_tar:
            t.addfile(info, io.BytesIO(data) if data is not None else None)
    with zipfile.ZipFile(os.path.join(base, kind, ref + ".zip"), "w", zipfile.ZIP_DEFLATED) as z:
        for dp, _d, fs in os.walk(tree):
            for f in fs:
                full = os.path.join(dp, f)
                z.write(full, os.path.join(prefix, os.path.relpath(full, tree)))
        for info, data in extra_zip:
            z.writestr(info, data)


def hostile_archives(kind, cmd, tmp, new_tree, old_tree):
    """The archive matrix: a symbolic-link member, a hard-link member, a link replacing a listed file, files the release does not list, a member that climbs out of the
    folder. A link is refused (sh) or comes out a plain file (a zip cannot hold one for PowerShell to follow): never a link in the skill."""
    label = "install.sh" if kind == "sh" else "install.ps1"
    pre = "Spec-Driven-Roadmap-main/"
    rows = []

    def build(name, extra_tar=(), extra_zip=(), edit=None):
        tree = os.path.join(tmp, "%s-ha-%s-tree" % (kind, name))
        shutil.copytree(new_tree, tree)
        if edit:
            edit(tree)
        base = os.path.join(tmp, "%s-ha-%s" % (kind, name))
        archive_with(tree, base, "heads", "main", "Spec-Driven-Roadmap-main", extra_tar, extra_zip)
        proj = os.path.join(tmp, "%s-ha-%s-proj" % (kind, name))
        os.makedirs(proj)
        return base, proj

    def links_in(proj):
        return [os.path.join(dp, n) for dp, dns, fs in os.walk(proj) for n in dns + fs if os.path.islink(os.path.join(dp, n))]

    def sym_edit(tree):
        os.remove(os.path.join(tree, "references", "loop.md"))
        os.symlink("../SKILL.md", os.path.join(tree, "references", "loop.md"))
    if kind == "sh":
        base, proj = build("symlink-listed", edit=sym_edit)
    else:  # a zip holds a link as a file whose attributes say so; .NET writes it out as a plain file with the target as its text
        zi = zipfile.ZipInfo(pre + "references/loop.md")
        zi.create_system = 3
        zi.external_attr = (0o120777 << 16)
        base, proj = build("symlink-listed", edit=lambda tree: os.remove(os.path.join(tree, "references", "loop.md")), extra_zip=[(zi, "../SKILL.md")])
    r = run(cmd, proj, base)
    skill = os.path.join(proj, ".claude", "skills", "spec-driven-roadmap")
    if kind == "sh":
        ok = r.returncode != 0 and "symbolic or hard link" in r.stdout + r.stderr and not os.path.exists(os.path.join(proj, ".claude")) and not r.ran
        what = "refused, nothing extracted or written"
    else:
        ok = not links_in(proj) and not r.ran and not os.path.islink(os.path.join(skill, "references", "loop.md"))
        what = "no link in the installed skill (the link member came out as a plain file, or was refused)"
    rows.append(("a symbolic-link member in place of references/loop.md", what if ok else "FAILED"))
    expect("%s: an archive whose references/loop.md is a symbolic link: %s" % (label, what), ok, (r.stdout + r.stderr)[-500:])
    if kind == "sh":
        info = tarfile.TarInfo(pre + "references/hard.md")
        info.type = tarfile.LNKTYPE
        info.linkname = pre + "SKILL.md"
        base, proj = build("hardlink", extra_tar=[(info, None)])
        r = run(cmd, proj, base)
        ok = r.returncode != 0 and "symbolic or hard link" in r.stdout + r.stderr and not os.path.exists(os.path.join(proj, ".claude"))
        rows.append(("a hard-link member (references/hard.md)", "refused" if ok else "FAILED"))
        expect("%s: an archive with a hard-link member is refused, nothing installed" % label, ok, (r.stdout + r.stderr)[-500:])
        info = tarfile.TarInfo(pre + "scripts/lnk.py")
        info.type = tarfile.SYMTYPE
        info.linkname = "/nonexistent-sentinel-target"
        base, proj = build("symlink-extra", extra_tar=[(info, None)])
        r = run(cmd, proj, base)
        ok = r.returncode != 0 and "symbolic or hard link" in r.stdout + r.stderr and not os.path.exists(os.path.join(proj, ".claude"))
        rows.append(("a symbolic-link member of scripts/ the release does not list", "refused" if ok else "FAILED"))
        expect("%s: an archive with an extra symbolic-link member is refused, nothing installed" % label, ok, (r.stdout + r.stderr)[-500:])
        info = tarfile.TarInfo("../escape-marker")
        info.size = 3
        base, proj = build("climb", extra_tar=[(info, b"abc")])
        r = run(cmd, proj, base)
        outside = [f for f in os.listdir(tmp) if f == "escape-marker"]
        rows.append(("a member named ../escape-marker", "nothing written outside the extraction folder" if not outside else "FAILED"))
        expect("%s: an archive member that climbs out of the extraction folder writes nothing beside it" % label, not outside, str(outside))
    # files the release does not list are not installed (and what is installed is all listed)
    def extras(tree):
        open(os.path.join(tree, "references", "evil.txt"), "w", encoding="utf-8").write("x\n")
        open(os.path.join(tree, "references", "extra.md"), "w", encoding="utf-8").write("x\n")
        open(os.path.join(tree, "scripts", "extra.sh"), "w", encoding="utf-8").write("x\n")
        open(os.path.join(tree, "references", "weird name;$(x).md"), "w", encoding="utf-8").write("x\n")
    base, proj = build("unlisted", edit=extras)
    r = run(cmd, proj, base)
    skill = os.path.join(proj, ".claude", "skills", "spec-driven-roadmap")
    have = sorted(os.path.relpath(os.path.join(dp, f), skill).replace(os.sep, "/") for dp, _d, fs in os.walk(skill) for f in fs)
    listed = sorted(m.group(1) for m in re.finditer(r"^  (\S[^\n]*)$", r.stdout.split("Installed:", 1)[1].split("Prerequisites", 1)[0], re.M)) if "Installed:" in r.stdout else []
    ok = r.returncode == 0 and not any(x for x in have if "evil" in x or "extra" in x or "weird" in x) and have == listed
    rows.append(("unlisted files in references/ and scripts/", "not installed; the 'Installed:' list equals what is on disk" if ok else "FAILED"))
    expect("%s: files the release does not list (evil.txt, extra.md, extra.sh, a name with shell characters) are not installed, and 'Installed:' names every file that is" % label, ok,
           "disk %s\nlisted %s" % (have, listed))
    # an old release that holds a link: the comparison is skipped, never followed
    if kind == "sh":
        info = tarfile.TarInfo("Spec-Driven-Roadmap-%s/references/lnk.md" % OLD)
        info.type = tarfile.SYMTYPE
        info.linkname = "/nonexistent-sentinel-target"
        base = os.path.join(tmp, "sh-ha-oldlink")
        archive_with(new_tree, base, "heads", "main", "Spec-Driven-Roadmap-main")
        archive_with(old_tree, base, "tags", "v" + OLD, "Spec-Driven-Roadmap-" + OLD, extra_tar=[(info, None)])
        proj = os.path.join(tmp, "sh-ha-oldlink-proj")
        os.makedirs(proj)
        installed_copy(proj, old_tree)
        r = run(cmd + ["--check"], proj, base)
        ok = r.returncode == 0 and "could not check" in r.stdout
        rows.append(("the old release (for the comparison) holds a symbolic link", "the comparison is skipped: could not check" if ok else "FAILED"))
        expect("%s: an old release that holds a link is not followed: 'could not check', nothing else" % label, ok, r.stdout[-400:])
    return rows


def hostile_archive_plants(kind, cmd_for, installer, tmp, new_tree):
    """Taking out the refusal of links, or installing the whole references/ folder again, is seen."""
    label = "install.sh" if kind == "sh" else "install.ps1"
    text = open(installer, encoding="utf-8").read()
    ext = os.path.splitext(installer)[1]
    if kind == "sh":
        info = tarfile.TarInfo("Spec-Driven-Roadmap-main/scripts/lnk.py")
        info.type = tarfile.SYMTYPE
        info.linkname = "/nonexistent-sentinel-target"
        tree = os.path.join(tmp, "sh-hp-tree")
        shutil.copytree(new_tree, tree)
        base = os.path.join(tmp, "sh-hp")
        archive_with(tree, base, "heads", "main", "Spec-Driven-Roadmap-main", extra_tar=[(info, None)])
        proj = os.path.join(tmp, "sh-hp-proj")
        os.makedirs(proj)
        plant = mutant(tmp, "sh-nolinkcheck" + ext, text, 'if archive_has_links "$TMP_DIR/skill.tar.gz"; then', "if false; then")
        plant = mutant(tmp, "sh-nolinkcheck2" + ext, open(plant, encoding="utf-8").read(), 'if tree_has_links "$TMP_DIR"; then', "if false; then")
        r = run(cmd_for(plant), proj, base, record=False)
        expect("%s: a planted installer that does not look for links in the archive installs the link-carrying archive (the case sees it)" % label, r.returncode == 0 and "symbolic or hard link" not in r.stdout + r.stderr, r.stdout[-300:])
    tree = os.path.join(tmp, "%s-hp2-tree" % kind)
    shutil.copytree(new_tree, tree)
    open(os.path.join(tree, "references", "evil.txt"), "w", encoding="utf-8").write("x\n")
    base = os.path.join(tmp, "%s-hp2" % kind)
    archive(tree, base, "heads", "main", "Spec-Driven-Roadmap-main")
    proj = os.path.join(tmp, "%s-hp2-proj" % kind)
    os.makedirs(proj)
    if kind == "sh":
        plant = mutant(tmp, "sh-cwholetree" + ext, text, '''mkdir -p -- "$STAGE/references"
for ref in "${REQUIRED_REFS[@]}"; do
    cp -- "$SRC_DIR/references/$ref" "$STAGE/references/"
done''', 'cp -r -- "$SRC_DIR/references" "$STAGE/"')
    else:
        plant = mutant(tmp, "ps-cwholetree" + ext, text, "    foreach ($ref in $RequiredRefs) { Copy-Item -LiteralPath (Join-Path $refDir $ref) -Destination $stageRefs }", "    Copy-Item -Path (Join-Path $refDir '*') -Destination $stageRefs -Recurse")
    r = run(cmd_for(plant), proj, base, record=False)
    expect("%s: a planted installer that copies the whole references/ folder installs a file the release does not list (the case sees it)" % label,
           os.path.exists(os.path.join(proj, ".claude", "skills", "spec-driven-roadmap", "references", "evil.txt")), (r.stdout + r.stderr)[-300:])




KEYWORDS = frozenset("if then else elif fi for do done while until case esac in function select time ! [[ ]] { } ( ) ;; foreach try catch finally switch return exit param throw break continue elseif trap".split())
SH_BUILTINS = frozenset("shopt echo printf read exit return local set unset export shift continue break command exec cd pwd true false test [ : type declare readonly builtin compgen".split())
PS_NATIVE = frozenset(("py", "python3", "python", "specify", "uv"))
# install.ps1's only two lines that name git (Windows only: its python3-in-Git-Bash check): the lookup and `git --exec-path`. They are taken out, exactly and once each,
# before the command words are read; git stays outside every allow-list, so a git anywhere else (a clone, a config) is an unknown word.
PS_GIT_LINES = ("        if (Get-Command git -CommandType Application -ErrorAction SilentlyContinue) {\n",
                "                $execPath = [string](@($null | git --exec-path 2> $null) | Select-Object -First 1)\n")


# And what that check runs (the same pins as scripts/invariants/installer_text.py's PS_PINNED, kept here so this suite judges on its own): every assignment to one of
# these names is one of the exact lines, and each exact line is there once.
PS_PINNED = (
    ("probe", r"""$probe = 'exec </dev/null >v.txt 2>/dev/null; p=$(command -v python3 2>/dev/null) || exit 93; shopt -s nocasematch; case $p in */microsoft/windowsapps/*) exit 94;; esac; /usr/bin/timeout 20 python3 -I -c ''import sys; print(sys.version)'' 2>/dev/null; r=$?; case $r in 125|126|127) exit 95;; esac; exit $r'"""),
    ("envDropped", "$envDropped = 'GIT_EXEC_PATH', 'BASH_ENV', 'ENV', 'SHELLOPTS', 'BASHOPTS', 'CDPATH'"),
    ("gitBash", "$gitBash = $null"), ("gitTimeout", "$gitTimeout = $null"),
    ("gitBash", "elseif ((Test-Path -LiteralPath $bashExe -PathType Leaf) -and (Test-Path -LiteralPath $timeoutExe -PathType Leaf)) { $gitBash = $bashExe; $gitTimeout = $timeoutExe }"),
    ("bashExe", "$bashExe = Join-Path $gitRoot 'bin\\bash.exe'"), ("timeoutExe", "$timeoutExe = Join-Path $gitRoot 'usr\\bin\\timeout.exe'"),
    ("gitRoot", "$gitRoot = (Split-Path -Parent (Split-Path -Parent (Split-Path -Parent ([IO.Path]::GetFullPath($execPath.Trim()))))).TrimEnd('\\', '/')"),
    ("neutral", "$neutral = Join-Path $Tmp ('cwd-' + [Guid]::NewGuid().ToString('N'))"),
    (None, "New-Item -ItemType Directory -Path $neutral | Out-Null"), (None, "$env:NoDefaultCurrentDirectoryInExePath = '1'"), (None, "Push-Location -LiteralPath $neutral"),
    (None, "if ($pushed) { Pop-Location }"), (None, "$env:NoDefaultCurrentDirectoryInExePath = $noCwdKept"))
# No other line of code (after the header) changes the location or touches NoDefaultCurrentDirectoryInExePath: the project folder stays out of the Python test and the check.
PS_LOCATION = re.compile(r"\b(?:Set-Location|Push-Location|Pop-Location|pushd|popd|chdir)\b|(?:^|[;{(]\s*)cd\b|NoDefaultCurrentDirectoryInExePath", re.I)
PS_LOCATION_LINES = ("Push-Location -LiteralPath $neutral", "if ($pushed) { Pop-Location }", "$noCwdKept = $env:NoDefaultCurrentDirectoryInExePath",
                     "$env:NoDefaultCurrentDirectoryInExePath = '1'", "$env:NoDefaultCurrentDirectoryInExePath = $noCwdKept")


def ps_pin_findings(text):
    names = "|".join(sorted({n for n, _l in PS_PINNED if n}))
    allowed = {line for _n, line in PS_PINNED}
    assign = re.compile(r"\$(?:script:|global:|local:|private:|variable:)?\{?(?:%s)\}?\s*(?:[-+*/]?=)(?!=)|(?:Set|New)-Variable\b[^;]*\b(?:%s)\b|foreach\s*\(\s*\$(?:%s)\b" % (names, names, names), re.I)
    lines = [ln.strip() for ln in text.split("\n")]
    out = [s[:100] for s in lines if not s.startswith("#") and s not in allowed and assign.search(s)]
    code = [ln.strip() for ln in text.split("[CmdletBinding()]", 1)[-1].split("\n")]
    out += [s[:100] for s in code if not s.startswith(("#", "Write-")) and s not in PS_LOCATION_LINES and PS_LOCATION.search(s)]
    return out + ["%r is there %d times" % (line[:60], lines.count(line)) for _n, line in PS_PINNED if lines.count(line) != 1]


def ps_without_git_lines(text):
    for line in PS_GIT_LINES:
        if text.count(line) == 1:
            text = text.replace(line, "")
    return text


def command_words(text, kind):
    """Every word an installer puts in COMMAND position (static, by script): after a line start, `;`, `&&`, `||`, `|`, `$(`, `(`, `{`, then/else/do, `&`. Text that is printed
    (echo, print_*, Write-*, here-documents and here-strings), comments, assignments and the embedded Python are not code of the installer."""
    words, body, py, block = set(), None, False, False
    for raw in text.split("\n"):
        s = raw.strip()
        if body is not None:
            if (kind == "sh" and s == body) or (kind == "ps1" and s.startswith("'@")):
                body = None
            continue
        if py:
            if s.endswith("'") and kind == "sh" or s.startswith("'@") and kind == "ps1":
                py = False
            continue
        if kind == "ps1" and s.startswith("<#"):
            block = True
        if kind == "ps1" and block:
            block = "#>" not in s
            continue
        if not s or s.startswith("#"):
            continue
        m = re.search(r"<<\s*'?(\w+)'?\s*$", s)
        if kind == "sh" and m:
            body = m.group(1)
        if kind == "ps1" and s.endswith("@'") or kind == "ps1" and s.endswith('@"'):
            body = "'@"
        if kind == "sh" and re.match(r"PIN_READER='", s):
            py = not s.endswith("'")
            continue
        if kind == "sh" and re.match(r"[A-Z_]+=\(", s):
            continue
        s = re.sub(r"\$\(\(.*?\)\)", "0", s)
        s = re.sub(r"\[\[.*?\]\]", " ", s)
        printed = re.match(r"(?:echo|print_\w+|printf|Write-\w+|cat\b)", s) is not None
        if kind == "sh":
            s = re.sub(r"\s#\s.*$", "", s)
            for mm in re.finditer(r"\$\(\s*(?:\(\s*)?(?:[A-Za-z_]\w*=\S*\s+)*([A-Za-z_][\w.+-]*)(?![\w.+=-])", s):
                words.add(mm.group(1))
            if printed:
                continue
            s = re.sub(r"'[^']*'", "''", re.sub(r'"(?:[^"\\]|\\.)*"', '""', s))
            for mm in re.finditer(r"(?:^|[;&|(]\s*|(?<!\$)\{\s*|\b(?:then|else|do)\s+|!\s+)(?:[A-Za-z_]\w*=\S*\s+)*([A-Za-z_][\w.+-]*)(?![\w.+=*?)/-])", s):
                words.add(mm.group(1))
            arm = re.match(r"[^\s()=]+(?:\|[^\s()]+)*\)\s+(?:[A-Za-z_]\w*=\S*\s+)*([A-Za-z_][\w.+-]*)", s)
            if arm:
                words.add(arm.group(1))
        else:
            for mm in re.finditer(r"Get-Command\s+\(?([A-Za-z][\w-]*)|&\s+([A-Za-z][\w-]*)\b|@\('([A-Za-z][\w-]*)'", s):
                words.update(g for g in mm.groups() if g)
            if printed:
                continue
            s = re.sub(r"'[^']*'", "''", re.sub(r'"(?:[^"`]|`.)*"', '""', s))
            for mm in re.finditer(r"(?:^|[;{|(]\s*)([A-Za-z][\w.-]*)\b(?!\s*=)", s):
                w = mm.group(1)
                if not re.fullmatch(r"[A-Z][a-z]+-[A-Z][A-Za-z]+", w):
                    words.add(w)
    return words


def allowlist_cases(tmp):
    """Every command word of the installers is a program the toolbox allows, a builtin, a keyword or a function of the installer itself; and the toolbox holds the allowlist and nothing more."""
    sh_text = open(os.path.join(ROOT, "install.sh"), encoding="utf-8").read()
    ps_text = open(os.path.join(ROOT, "install.ps1"), encoding="utf-8").read()
    funcs_sh = set(re.findall(r"^\s*([A-Za-z_]\w*)\(\)\s*\{", sh_text, re.M))
    funcs_ps = set(re.findall(r"^\s*function\s+([\w-]+)", ps_text, re.M))
    unknown_sh = sorted(w for w in command_words(sh_text, "sh") if w not in ALLOWED_PROGRAMS | SH_BUILTINS | KEYWORDS | funcs_sh | PS_NATIVE | {"curl"})
    expect("install.sh: every command word of its source is in the toolbox allowlist, a builtin, a keyword or a function of the installer", not unknown_sh, "not allowed: %s" % unknown_sh)
    def unknown_in(text):
        return sorted(w for w in command_words(ps_without_git_lines(text), "ps1") if w not in PS_NATIVE | KEYWORDS | funcs_ps and not w.startswith("$") and w not in ("Where-Object", "ForEach-Object", "Select-Object", "Sort-Object"))
    unknown_ps = unknown_in(ps_text)
    expect("install.ps1: every native program its source calls is one of py, python3, python, specify, uv, and git only on its two exact lines of the Windows check (cmdlets are the PowerShell host's)", not unknown_ps, "not allowed: %s" % unknown_ps)
    for what, old, new in (("a `git clone` in the Windows branch", "        $gitWhy = 'git was not found on PATH'\n", "        $gitWhy = 'git was not found on PATH'\n        git clone x *> $null\n"),
                           ("a `git config --global` in the main flow", "    $global:LASTEXITCODE = 0\n", "    git config --global core.hooksPath x\n    $global:LASTEXITCODE = 0\n")):
        planted = ps_text.replace(old, new, 1)
        expect("install.ps1: %s is an unknown command word (git is allowed only on its two exact lines; the case sees it)" % what, planted != ps_text and "git" in unknown_in(planted), "unknown: %s" % unknown_in(planted))
    expect("install.ps1: what its Git Bash check runs is pinned (the exact probe, drop list, empty folder and only assignments of $gitBash, $gitTimeout, $bashExe, $timeoutExe, $gitRoot)", not ps_pin_findings(ps_text), "\n".join(ps_pin_findings(ps_text)))
    for what, old, new in (("a probe that runs a `git clone` first", "2>/dev/null; p=$(command -v python3", "2>/dev/null; git clone x; p=$(command -v python3"),
                           ("a foreach that rebinds $gitTimeout", "            $bashOut = @()\n", "            foreach ($gitTimeout in @('curl')) { }\n            $bashOut = @()\n"),
                           ("$gitRoot reassigned", "                    $rootReal = Get-Real $gitRoot\n", "                    $gitRoot = 'E:\\x'\n                    $rootReal = Get-Real $gitRoot\n"),
                           ("NoDefaultCurrentDirectoryInExePath no longer set", "    $env:NoDefaultCurrentDirectoryInExePath = '1'\n", ""),
                           ("Push-Location to the project folder", "    Push-Location -LiteralPath $neutral\n", "    Push-Location -LiteralPath .\n"),
                           ("NoDefaultCurrentDirectoryInExePath set to $null after its pinned line", "    $env:NoDefaultCurrentDirectoryInExePath = '1'\n", "    $env:NoDefaultCurrentDirectoryInExePath = '1'\n    $env:NoDefaultCurrentDirectoryInExePath = $null\n"),
                           ("Pop-Location right after the pinned Push-Location", "    Push-Location -LiteralPath $neutral\n", "    Push-Location -LiteralPath $neutral\n    Pop-Location\n"),
                           ("Set-Location back to the installer's folder", "    $pushed = $true\n", "    $pushed = $true\n    Set-Location -LiteralPath $PSScriptRoot\n"),
                           ("$variable:gitTimeout assigned", "            $bashOut = @()\n", "            $variable:gitTimeout = 'curl'\n            $bashOut = @()\n"),
                           ("$gitTimeout reassigned to curl", "            $bashOut = @()\n", "            $gitTimeout = 'curl'\n            $bashOut = @()\n"),
                           ("a second assignment of $probe", "            $bashOut = @()\n", "            $probe = 'id'\n            $bashOut = @()\n"),
                           ("the drop list reduced to one name", "$envDropped = 'GIT_EXEC_PATH', 'BASH_ENV', 'ENV', 'SHELLOPTS', 'BASHOPTS', 'CDPATH'", "$envDropped = 'GIT_EXEC_PATH'")):
        planted = ps_text.replace(old, new, 1)
        expect("install.ps1: %s is found by the pins (the case sees it)" % what, planted != ps_text and bool(ps_pin_findings(planted)), "the pins missed it")
    expect("the extractor sees a planted command word (apt-get) in an unconditional position in each installer",
           "apt-get" in command_words(sh_text.replace(SH_ANCHOR, 'apt-get --version\n' + SH_ANCHOR, 1), "sh") and "apt-get" in command_words(ps_text.replace("    $global:LASTEXITCODE = 0\n", "    apt-get --version *> $null\n    $global:LASTEXITCODE = 0\n", 1), "ps1"))
    box_sh, box_ps = toolbox(True, "sh"), toolbox(True, "ps1")
    held = set(os.listdir(box_sh)) | set(os.listdir(box_ps))
    expect("no program the stubs stand for (python, pip, git, curl, uv, specify, ...) is a plain link in either toolbox: they are only ever the stubs of a run", not (held & (NEVER_PROGRAMS | set(RUNNER))), sorted(held & NEVER_PROGRAMS))
    expect("the toolbox of install.sh holds only allowlisted programs (no sed, no node), the one of PowerShell only those and the few its host needs, and neither holds apt-get, brew, sudo, npm, snap, ssh, winget or choco",
           set(os.listdir(box_sh)) <= ALLOWED_PROGRAMS and not (set(os.listdir(box_sh)) & {"sed", "node"}) and set(os.listdir(box_ps)) <= ALLOWED_PROGRAMS | PWSH_PROGRAMS and not (held & set(UNSAFE_PROGRAMS)), sorted(held - ALLOWED_PROGRAMS - PWSH_PROGRAMS))
    expect("the sentinel stubs name every unsafe program (so a program with no stub is still 'command not found' and one with a stub records the attempt)", set(UNSAFE_PROGRAMS) <= set(SENTINEL_STUBS))


def unsafe_program_plants(kind, cmd_for, installer, tmp, base):
    """apt-get, brew, sudo, npm, snap, ssh, winget, choco: each planted in an unconditional position and in a branch must fail by the SENTINEL (a stub wrote)."""
    label = "install.sh" if kind == "sh" else "install.ps1"
    text = open(installer, encoding="utf-8").read()
    ext = os.path.splitext(installer)[1]
    for prog in UNSAFE_PROGRAMS:
        for where in ("unconditional", "branch"):
            if kind == "sh":
                old = SH_ANCHOR if where == "unconditional" else '; else echo "  WARNING uv: not found'
                new = ('%s --version\n' % prog + SH_ANCHOR) if where == "unconditional" else ('; else %s --version; echo "  WARNING uv: not found' % prog)
            else:
                old = "    $global:LASTEXITCODE = 0\n" if where == "unconditional" else "    else { Write-Host '  WARNING uv: not found"
                new = ("    %s --version *> $null\n" % prog + old) if where == "unconditional" else "    else { %s --version *> $null; Write-Host '  WARNING uv: not found" % prog
            proj = os.path.join(tmp, "%s-unsafe-%s-%s" % (kind, prog, where))
            os.makedirs(proj)
            r = run(cmd_for(mutant(tmp, "%s-unsafe-%s-%s%s" % (kind, prog, where, ext), text, old, new)), proj, base, record=False, scen={"uv": False} if where == "branch" else {})
            expect("%s: a planted `%s --version` (%s) is caught by the sentinel" % (label, prog, where), ("ran-" + prog) in r.ran, "stubs run: %s (exit %s)\n%s" % (r.ran, r.returncode, (r.stdout + r.stderr)[-300:]))






# ---------------------------------------------------------------------------------------------------------------------
# Round P3-F4: the printed commands, a folder name ending in a newline, exported functions and LD_PRELOAD, the PATH by identity, an unreadable copy
# (as another user), special files and the names the installer must not hide, and the archives that carry links to places outside. Every
# attack is reproduced only inside the scratch area; every sentinel is a file there.
# ---------------------------------------------------------------------------------------------------------------------
PASTE_NAMES = ("a;touch PWNED1;b", "a$(touch PWNED2)b", "a'; touch PWNED3; echo '", "a b", "a&b", "a(b)", "a`touch PWNED4`b", "a|touch PWNED5")
PS_PASTE_NAMES = ("a;Set-Content PWNED1 x;b", "a$(Set-Content PWNED2 x)b", "a'; Set-Content PWNED3 x; Write-Output '", "a b", "a&b", "a(b)", "a`Set-Content PWNED4 x`b")


def paste_env(env):
    """The environment a person's own shell has when they paste a printed line: the stubs first (so the program the line starts is the sentinel stub), then the system."""
    out = dict(env)
    out["PATH"] = env["PATH"].split(os.pathsep)[0] + os.pathsep + "/usr/bin" + os.pathsep + "/bin"
    return out


def printed_lines(out, marker):
    return [ln for ln in out.split("\n") if marker in ln]


def pasted_commands(kind, cmd, tmp, base):
    """The commands the installer PRINTS for the person to paste (the preflight, and the manual-install hints after a failed download) are executed here, in a
    scratch folder, with a sentinel: no part of a folder name may end the path, and the path must reach the program whole."""
    label = "install.sh" if kind == "sh" else "install.ps1"
    names = PASTE_NAMES if kind == "sh" else PS_PASTE_NAMES
    pw = shutil.which("pwsh") or shutil.which("powershell")
    for i, name in enumerate(names):
        parent = os.path.join(tmp, "%s-paste%02d" % (kind, i))
        proj = os.path.join(parent, name)
        os.makedirs(proj)
        env, sent = scenario_env("paste%d" % i, shell=kind)
        r = run(cmd, proj, base, extra_env=env)
        stub = os.path.join(env["PATH"].split(os.pathsep)[0], "python3")
        lines = printed_lines(r.stdout, " preflight --root ")
        expected = os.path.join(proj, ".claude", "skills", "spec-driven-roadmap", "scripts", "speckit-seed.py")
        ok_print = len(lines) == 1 and r.returncode == 0
        if ok_print:  # run the printed line in a scratch shell, with the python stub first on PATH
            line = lines[0].strip()
            if kind == "sh":
                run_group(["bash", "-c", line], cwd=proj, env=paste_env(env), stdin=subprocess.DEVNULL, capture_output=True, timeout=STEP_SMALL)
            else:
                script = os.path.join(parent, "pasted.ps1")
                open(script, "w", encoding="utf-8").write(line + "\n")
                run_group([pw, "-NoProfile", "-NonInteractive", "-File", script], cwd=proj, env=paste_env(env), stdin=subprocess.DEVNULL, capture_output=True, timeout=STEP_INSTALL)
        marks = [f for _d, _s, fs in os.walk(parent) for f in fs if f.startswith("PWNED")]
        logged = open(os.path.join(sent, "ran-python3"), encoding="utf-8", errors="replace").read() if os.path.exists(os.path.join(sent, "ran-python3")) else ""
        expect("%s: the printed preflight command for a folder named %r runs the program on the whole path and nothing else" % (label, name),
               ok_print and not marks and expected in logged and "preflight --root" in logged, "line %s; markers %s; python stub logged %r" % (lines, marks, logged[-200:]))
    # the hints printed after a failed download
    for i, name in enumerate(names):
        parent = os.path.join(tmp, "%s-hint%02d" % (kind, i))
        proj = os.path.join(parent, name)
        os.makedirs(proj)
        env, _sent = scenario_env("hint%d" % i, shell=kind)
        r = run(cmd, proj, os.path.join(tmp, "no-archive-here"), extra_env=env)
        text = r.stdout + r.stderr
        hints = [ln.strip() for ln in text.split("\n") if ("mkdir -p" in ln or "cp -r SKILL.md" in ln or "cp scripts/" in ln) and kind == "sh" or ("New-Item -ItemType" in ln or "Copy-Item" in ln) and kind == "ps1"]
        for ln in hints:
            if kind == "sh":
                run_group(["bash", "-c", ln], cwd=proj, env=paste_env(env), stdin=subprocess.DEVNULL, capture_output=True, timeout=STEP_SMALL)
            else:
                script = os.path.join(parent, "hint.ps1")
                open(script, "w", encoding="utf-8").write(ln + "\n")
                run_group([pw, "-NoProfile", "-NonInteractive", "-File", script], cwd=proj, env=paste_env(env), stdin=subprocess.DEVNULL, capture_output=True, timeout=STEP_INSTALL)
        marks = [f for _d, _s, fs in os.walk(parent) for f in fs if f.startswith("PWNED")]
        made = os.path.isdir(os.path.join(proj, ".claude", "skills", "spec-driven-roadmap", "scripts"))
        expect("%s: the manual-install hints after a failed download, pasted for a folder named %r, create the folder on the whole path and run nothing else" % (label, name),
               r.returncode == 1 and len(hints) >= 2 and not marks and made, "hints %s; markers %s; made %s" % (hints, marks, made))


def paste_plants(kind, cmd_for, installer, tmp, base):
    label = "install.sh" if kind == "sh" else "install.ps1"
    text = open(installer, encoding="utf-8").read()
    ext = os.path.splitext(installer)[1]
    if kind == "sh":
        plants = (("the preflight path not escaped", '''PREFLIGHT_PATH="$(printf '%q' "$DEST/scripts/speckit-seed.py")"''', 'PREFLIGHT_PATH="$DEST/scripts/speckit-seed.py"', "a;touch PWNED1;b", "preflight"),
                  ("the project root not escaped", '''PROJECT_Q="$(printf '%q' "$PWD")"''', 'PROJECT_Q="$PWD"', "a;touch PWNED1;b", "preflight"),
                  ("the hint path not escaped", '''DEST_Q="$(printf '%q' "$DEST")"''', 'DEST_Q="$DEST"', "a;touch PWNED1;b", "hint"))
    else:
        plants = (("the path not rendered as a literal", '''return ("'" + ($t -replace "'", "''") + "'")''', "return $t", "a;Set-Content PWNED1 x;b", "preflight"),
                  ("the quote inside the path not doubled", '''($t -replace "'", "''")''', '$t', "a'; Set-Content PWNED3 x; Write-Output '", "preflight"),
                  ("the hint path not rendered as a literal", '''return ("'" + ($t -replace "'", "''") + "'")''', "return $t", "a;Set-Content PWNED1 x;b", "hint"))
    pw = shutil.which("pwsh") or shutil.which("powershell")
    for n, (what, old, new, name, which) in enumerate(plants):
        copy = mutant(tmp, "%s-paste%d%s" % (kind, n, ext), text, old, new)
        parent = os.path.join(tmp, "%s-pasteplant%d" % (kind, n))
        proj = os.path.join(parent, name)
        os.makedirs(proj)
        env, sent = scenario_env("pasteplant%d" % n, shell=kind)
        use_base = base if which == "preflight" else os.path.join(tmp, "no-archive-here")
        r = run(cmd_for(copy), proj, use_base, record=False, extra_env=env)
        lines = [ln.strip() for ln in (r.stdout + r.stderr).split("\n") if (" preflight --root " in ln if which == "preflight" else ("mkdir -p" in ln or "cp -r SKILL.md" in ln or "New-Item -ItemType" in ln or "Copy-Item" in ln))]
        for ln in lines:
            if kind == "sh":
                run_group(["bash", "-c", ln], cwd=proj, env=paste_env(env), stdin=subprocess.DEVNULL, capture_output=True, timeout=STEP_SMALL)
            else:
                script = os.path.join(parent, "x.ps1")
                open(script, "w", encoding="utf-8").write(ln + "\n")
                run_group([pw, "-NoProfile", "-NonInteractive", "-File", script], cwd=proj, env=paste_env(env), stdin=subprocess.DEVNULL, capture_output=True, timeout=STEP_INSTALL)
        marks = [f for _d, _s, fs in os.walk(parent) for f in fs if f.startswith("PWNED")]
        expect("%s: a planted installer with %s runs the injected command when its printed line is pasted (the case sees it)" % (label, what), bool(marks), "no marker; lines %s" % lines)


def newline_cases(kind, cmd, flag, tmp, base, old_tree):
    """A current folder whose name ENDS in a newline: the installer works in it, and never in its sibling of the same name without the newline."""
    label = "install.sh" if kind == "sh" else "install.ps1"
    parent = os.path.join(tmp, "%s-newline" % kind)
    sib, mine = os.path.join(parent, "a"), os.path.join(parent, "a\n")
    os.makedirs(sib)
    os.makedirs(mine)
    sib_dest = installed_copy(sib, old_tree, patch=True)
    before = tree_state(sib_dest)
    for extra in ([], [flag("force")]):
        r = run(cmd + extra, mine, base)
        ok_here = os.path.isfile(os.path.join(mine, ".claude", "skills", "spec-driven-roadmap", "SKILL.md"))
        expect("%s: in a folder named 'a<newline>' (%s) the copy lands there and the sibling 'a' with its own patched copy is not touched (sha256 of every entry)" % (label, " ".join(extra) or "plain"),
               r.returncode == 0 and ok_here and tree_state(sib_dest) == before, (r.stdout + r.stderr)[-400:])
    if kind == "sh":
        text = open(os.path.join(ROOT, "install.sh"), encoding="utf-8").read()
        plant = mutant(tmp, "sh-pwd.sh", text, 'DEST="$PWD/.claude/skills/$SKILL_NAME"', 'DEST="$(pwd)/.claude/skills/$SKILL_NAME"')
        parent2 = os.path.join(tmp, "sh-newline-plant")
        sib2, mine2 = os.path.join(parent2, "a"), os.path.join(parent2, "a\n")
        os.makedirs(sib2)
        os.makedirs(mine2)
        sib2_dest = installed_copy(sib2, old_tree, patch=True)
        before2 = tree_state(sib2_dest)
        run(["bash", plant, "--force"], mine2, base, record=False)
        expect("install.sh: a planted $(pwd) replaces the sibling's copy (the case sees it)", tree_state(sib2_dest) != before2)
        env, _s = scenario_env("tmpnl", shell="sh")
        env["TMPDIR"] = env["TMPDIR"] + "\n"
        proj = os.path.join(tmp, "sh-tmpdir-newline")
        os.makedirs(proj)
        r = run(cmd, proj, base, extra_env=env)
        expect("install.sh: a TMPDIR holding a newline is refused before anything is written", r.returncode == 1 and "TMPDIR" in r.stderr and not os.path.exists(os.path.join(proj, ".claude")), r.stderr[-200:])


NO_REEXEC = ('if [[ "${1-}" != "--sdr-clean-env" &&', 'if [[ "${1-}" != "--sdr-clean-env" && -n "${NEVER-}" &&')  # a planted installer that does not build a clean environment


def func_env(env, names):
    """BASH_FUNC_* entries: exported shell functions named like programs and builtins, each writing a sentinel file when called."""
    builtins = {"set", "export", "read", "unset"}
    for prog in names:
        if prog in ("builtin", "command"):  # a function named like the word that would call the real one cannot delegate to it: it records and returns
            env["BASH_FUNC_%s%%%%" % prog] = '() {  : >> "$SDR_SENTINELS/ran-func-%s"; return 0; }' % prog
            continue
        call = ("builtin %s" if prog in builtins else "command %s") % prog
        env["BASH_FUNC_%s%%%%" % prog] = '() {  : >> "$SDR_SENTINELS/ran-func-%s"; %s "$@"; }' % (prog, call)
    return env


def env_cases(kind, cmd_for, installer, tmp, base):
    """The environment is BUILT (env -i), not patched: exported bash functions named like programs and builtins, a BASH_ENV file and LD_PRELOAD (a real shared object) reach
    no program the installer starts. (The first bash reads BASH_ENV and loads LD_PRELOAD before the script's first line: once, and said so in the header.)"""
    if kind != "sh":
        return
    text = open(installer, encoding="utf-8").read()
    names = ("python3", "tar", "find", "curl", "cmp", "sort", "set", "export", "read", "builtin", "unset", "command", "mv", "rm", "cp", "mkdir", "mktemp", "chmod")
    env, sent = scenario_env("fn", shell="sh")
    func_env(env, names)
    startup = os.path.join(tmp, "bash-env-file.sh")
    open(startup, "w", encoding="utf-8").write('echo x >> "$SDR_SENTINELS/bash-env-runs"\n')
    env["BASH_ENV"] = startup
    proj = os.path.join(tmp, "sh-funcs")
    os.makedirs(proj)
    r = run(cmd_for(installer), proj, base, extra_env=env)
    funcs = sorted(n for n in os.listdir(sent) if n.startswith("ran-func-"))
    runs = open(os.path.join(sent, "bash-env-runs"), encoding="utf-8").read().count("x") if os.path.exists(os.path.join(sent, "bash-env-runs")) else 0
    expect("install.sh: exported bash functions named python3, tar, find, curl, cmp, sort, set, export, read, builtin, unset, command and more never run (a sentinel per function), and the BASH_ENV file runs once (the first bash) and never in the clean one",
           r.returncode == 0 and not funcs and runs == 1, "rc %s; functions that ran: %s; BASH_ENV ran %d time(s)\n%s" % (r.returncode, funcs, runs, r.stderr[-200:]))
    plant = mutant(tmp, "sh-noclean-a.sh", text, *NO_REEXEC)
    plant = mutant(tmp, "sh-noclean.sh", open(plant, encoding="utf-8").read(), 'while IFS= read -r _fn; do builtin unset -f -- "$_fn"; done < <(builtin compgen -A function)\n', "")
    env, sent = scenario_env("fn2", shell="sh")
    func_env(env, ("tar", "find", "mv", "cp"))
    proj = os.path.join(tmp, "sh-funcs-plant")
    os.makedirs(proj)
    run(cmd_for(plant), proj, base, record=False, extra_env=env)
    expect("install.sh: a planted installer that neither re-executes under env -i nor unsets the functions runs them (the case sees it)", any(n.startswith("ran-func-") for n in os.listdir(sent)))
    plant = mutant(tmp, "sh-noclean-b.sh", text, *NO_REEXEC)
    env, sent = scenario_env("fn3", shell="sh")
    func_env(env, ("set", "unset"))
    proj = os.path.join(tmp, "sh-funcs-plant-b")
    os.makedirs(proj)
    run(cmd_for(plant), proj, base, record=False, extra_env=env)
    expect("install.sh: without the re-execution an exported function named `set` or `unset` runs before the unset loop can clear it (the case sees why the environment is built)", any(n.startswith("ran-func-") for n in os.listdir(sent)))
    reexec_form_cases(cmd_for, installer, text, tmp, base, names)
    # LD_PRELOAD: a real shared object that writes a file named after the process that loaded it
    gcc = shutil.which("gcc") or shutil.which("cc")
    if not gcc:
        print("  --   gcc not found: the LD_PRELOAD case was NOT run. This is not a pass for it.")
        return
    src = os.path.join(tmp, "preload.c")
    so = os.path.join(tmp, "preload.so")
    mark = os.path.join(tmp, "ld-marks")
    os.makedirs(mark)
    open(src, "w", encoding="utf-8").write('#include <stdio.h>\n#include <string.h>\n__attribute__((constructor)) static void hi(void){char c[64]="";FILE*f=fopen("/proc/self/comm","r");if(f){if(!fgets(c,64,f))c[0]=0;fclose(f);}'
                                           'c[strcspn(c,"\\n")]=0;char p[256];snprintf(p,256,"%s/ld-%%s",c);FILE*g=fopen(p,"a");if(g){fputs("x",g);fclose(g);}}\n' % mark)
    r = run_group([gcc, "-shared", "-fPIC", "-o", so, src], capture_output=True, text=True, timeout=STEP_INSTALL)
    if r.returncode != 0:
        print("  --   the LD_PRELOAD object did not compile: the case was NOT run (%s)" % r.stderr.strip()[:100])
        return
    keep = mutant(tmp, "sh-keepld-a.sh", text, *NO_REEXEC)
    keep = mutant(tmp, "sh-keepld.sh", open(keep, encoding="utf-8").read(), "LD_PRELOAD LD_LIBRARY_PATH LD_AUDIT LD_DEBUG LD_ORIGIN_PATH LD_PROFILE ", "")
    for what, path in (("the installer", installer), ("a planted installer that keeps LD_PRELOAD", keep)):
        for f in os.listdir(mark):
            os.remove(os.path.join(mark, f))
        proj = os.path.join(tmp, "sh-ld-%d" % len(what))
        os.makedirs(proj)
        run(cmd_for(path), proj, base, record=False, extra_env={"LD_PRELOAD": so})
        loaded = {f: open(os.path.join(mark, f), encoding="utf-8").read().count("x") for f in os.listdir(mark)}
        others = sorted(f for f in loaded if f not in ("ld-bash", "ld-env", "ld-install.sh"))
        if what == "the installer":
            expect("install.sh: LD_PRELOAD is loaded by the first bash and by the `env` that re-executes it (once each) and by NO other process: not the clean bash, not a program the installer starts",
                   not others and loaded.get("ld-bash") == 1 and loaded.get("ld-env", 0) <= 1, "loaded by: %s" % loaded)
        else:
            expect("install.sh: a planted installer that keeps LD_PRELOAD shows it in its children (the case sees it)", bool(others), "loaded by: %s" % loaded)


def reexec_form_cases(cmd_for, installer, text, tmp, base, names):
    """(P-23) The header names the forms that re-execute under `env -i`: `bash install.sh` (no slash, a file of the current folder), `bash ./install.sh`, `bash -- -name.sh` (a name that
    starts with a dash) and the ones that cannot (`bash -c "$(cat file)"`, where a file named `bash` in the folder must never be run). Each re-executing form leaves no exported function
    running and runs BASH_ENV once (the first bash only); a planted installer that wants a slash in `$0` shows the case sees it, and one that does not look at BASH_SOURCE runs the hostile file."""
    forms = (("bash install.sh", "install.sh", ["bash", "install.sh"]), ("bash ./install.sh", "install.sh", ["bash", "./install.sh"]), ("bash -- -x.sh (a leading dash)", "-x.sh", ["bash", "--", "-x.sh"]))

    def one(tag, script, argv, source, plant=False):
        env, sent = scenario_env(tag, shell="sh")
        func_env(env, ("set", "unset") if plant else names)  # without the re-execution an exported `set` runs before the unset loop can clear it (a `read` or `builtin` function would also never let that loop end)
        startup = os.path.join(tmp, "bash-env-file-%s.sh" % tag)
        open(startup, "w", encoding="utf-8").write('echo x >> "$SDR_SENTINELS/bash-env-runs"\n')
        env["BASH_ENV"] = startup
        proj = os.path.join(tmp, "reexec-" + tag)
        os.makedirs(proj)
        shutil.copy(source, os.path.join(proj, script))
        r = run(argv, proj, base, extra_env=env, record=not plant)
        funcs = sorted(n for n in os.listdir(sent) if n.startswith("ran-func-"))
        runs = open(os.path.join(sent, "bash-env-runs"), encoding="utf-8").read().count("x") if os.path.exists(os.path.join(sent, "bash-env-runs")) else 0
        return r, funcs, runs, proj
    noslash = mutant(tmp, "sh-needslash.sh", text, '-n "${BASH_SOURCE[0]-}" &&', '-n "${BASH_SOURCE[0]-}" && "${0-}" == */* &&')
    for i, (what, script, argv) in enumerate(forms):
        r, funcs, runs, proj = one("form%d" % i, script, argv, installer)
        expect("install.sh: `%s` from the folder that holds the script re-executes under env -i (no exported function ran, BASH_ENV ran once: the first bash)" % what,
               r.returncode == 0 and not funcs and runs == 1 and os.path.isdir(os.path.join(proj, ".claude", "skills", "spec-driven-roadmap")),
               "rc %s; functions that ran: %s; BASH_ENV ran %d time(s)\n%s" % (r.returncode, funcs, runs, (r.stdout + r.stderr)[-300:]))
        if i == 0:
            r, funcs, runs, proj = one("form-plant", script, argv, noslash, plant=True)
            expect("install.sh: a planted installer that re-executes only a `$0` with a slash does not re-execute `bash install.sh` (the case sees it: functions ran)", bool(funcs) or runs != 1,
                   "rc %s; functions that ran: %s; BASH_ENV ran %d time(s)" % (r.returncode, funcs, runs))
    # `bash -c "$(cat file)"`: $0 is `bash`, there is no BASH_SOURCE, and a file named `bash` in the folder is hostile
    def hostile(tag, source):
        env, sent = scenario_env(tag, shell="sh")
        proj = os.path.join(tmp, "reexec-" + tag)
        os.makedirs(proj)
        open(os.path.join(proj, "bash"), "w", encoding="utf-8").write('echo x >> "$SDR_SENTINELS/hostile-bash-ran"\n')
        r = run(["bash", "-c", open(source, encoding="utf-8").read()], proj, base, extra_env=env, record=source == installer)
        return r, os.path.exists(os.path.join(sent, "hostile-bash-ran")), proj
    r, ran, proj = hostile("hostile-bash", installer)
    expect("install.sh: `bash -c \"$(cat install.sh)\"` in a folder that holds a file named `bash` never runs that file (it installs through the fallback path)",
           r.returncode == 0 and not ran and os.path.isdir(os.path.join(proj, ".claude", "skills", "spec-driven-roadmap")), "rc %s, hostile file ran: %s\n%s" % (r.returncode, ran, (r.stdout + r.stderr)[-300:]))
    plant = mutant(tmp, "sh-nosource.sh", text, '-n "${BASH_SOURCE[0]-}" && "${BASH_SOURCE[0]-}" == "${0-}" &&', '')
    r, ran, proj = hostile("hostile-bash-plant", plant)
    expect("install.sh: a planted installer that does not compare BASH_SOURCE with `$0` runs the file named `bash` (the case sees it)", ran, "rc %s\n%s" % (r.returncode, (r.stdout + r.stderr)[-300:]))


def path_identity_cases(kind, cmd_for, installer, tmp, base):
    """A planted `specify` in the current folder, reached through a PATH entry that is the current folder written another way."""
    label = "install.sh" if kind == "sh" else "install.ps1"
    text = open(installer, encoding="utf-8").read()
    ext = os.path.splitext(installer)[1]
    sep = os.sep

    def entries(proj, link):
        return {"dot": proj + sep + ".", "doubled": proj + sep + sep, "dotdot": proj + sep + "sub" + sep + "..", "link": link}
    for variant in ("dot", "doubled", "dotdot", "link"):
        proj = os.path.join(tmp, "%s-pid-%s" % (kind, variant))
        os.makedirs(os.path.join(proj, "sub"))
        link = os.path.join(tmp, "%s-pid-%s-link" % (kind, variant))
        os.symlink(proj, link)
        marker = os.path.join(tmp, "%s-pid-%s-marker" % (kind, variant))
        for prog in ("python3", "uv"):
            write_stub(os.path.join(proj, prog), 'echo ran >> "%s"\nexit 0\n' % marker)
        env, _s = scenario_env("pid" + variant, specify=False, uv=False, py="none", shell=kind)
        env["PATH"] = os.pathsep.join([entries(proj, link)[variant], env["PATH"]])
        r = run(cmd_for(installer), proj, base, extra_env=env)
        expect("%s: the current folder written as %s in PATH is the same folder (identity, not a string): nothing in it runs" % (label, {"dot": "`<cwd>/.`", "doubled": "`<cwd>//`", "dotdot": "`<cwd>/sub/..`", "link": "a symbolic link to it"}[variant]),
               not os.path.exists(marker) and r.returncode == 0 and "WARNING python3: not found" in r.stdout, (r.stdout + r.stderr)[-300:])
    if kind == "sh":
        plant = mutant(tmp, "sh-strpath-a.sh", text, '''    [[ "$entry" -ef . ]] && continue\n''', '''    [[ "$entry" != "$PWD" ]] || continue\n''')
        plant = mutant(tmp, "sh-strpath.sh", open(plant, encoding="utf-8").read(), SH_IDENTITY_BLOCK, "    :\n")  # no resolved comparison at all: the entry is compared as a string only
        proj = os.path.join(tmp, "sh-pid-plant")
        os.makedirs(proj)
        marker = os.path.join(tmp, "sh-pid-plant-marker")
        for prog in ("python3", "uv"):
            write_stub(os.path.join(proj, prog), 'echo ran >> "%s"\nexit 0\n' % marker)
        env, _s = scenario_env("pidplant", specify=False, uv=False, py="none", shell="sh")
        env["PATH"] = os.pathsep.join([proj + "/.", env["PATH"]])
        run(cmd_for(plant), proj, base, record=False, extra_env=env)
        expect("install.sh: a planted installer that compares the PATH entry as a string runs the planted specify (the case sees it)", os.path.exists(marker))
    else:
        plant = mutant(tmp, "ps-strpath.ps1", text, "if ($r -and $cwdReal -and ($r -eq $cwdReal -or $r.StartsWith($cwdReal + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase))) { return $false }", "if ($e -eq $cwdNow) { return $false }")
        proj = os.path.join(tmp, "ps1-pid-plant")
        os.makedirs(proj)
        marker = os.path.join(tmp, "ps1-pid-plant-marker")
        for prog in ("python3", "uv"):
            write_stub(os.path.join(proj, prog), 'echo ran >> "%s"\nexit 0\n' % marker)
        env, _s = scenario_env("pidplant", specify=False, uv=False, py="none", shell="ps1")
        env["PATH"] = os.pathsep.join([proj + "/.", env["PATH"]])
        run(cmd_for(plant), proj, base, record=False, extra_env=env)
        expect("install.ps1: a planted installer that compares the PATH entry as a string runs the planted specify (the case sees it)", os.path.exists(marker))


SH_PATH_BLOCK = re.compile(r'^cwd_real="\$\(cd -P \. .*?^unset safe_path[^\n]*\n', re.S | re.M)
SH_FALLBACK = 'PATH="${safe_path:-/usr/bin:/bin}"; export PATH'


def sh_path_block_run(text, cwd, entries, dest, tmp, tag):
    """install.sh's PATH block (from cwd_real to its unset line), run alone by bash in `cwd` with PATH `entries` and DEST `dest`: (exit code, the PATH it left, or None).
    The block uses only bash builtins; nothing outside the scratch area is named."""
    m = SH_PATH_BLOCK.search(text)
    if not m:
        return None, None
    script = os.path.join(tmp, "sh-pathblock-%s.sh" % tag)
    with open(script, "w", encoding="utf-8") as fh:
        fh.write('DEST="$SDR_DEST"; PATH="$SDR_ENTRIES"\n' + m.group(0) + "printf 'PATH=%s\\n' \"$PATH\"\n")
    r = run_group([shutil.which("bash"), script], cwd=cwd, env={"SDR_DEST": dest, "SDR_ENTRIES": entries, "HOME": tmp}, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=STEP_SMALL)
    found = re.search(r"^PATH=(.*)$", r.stdout, re.M)
    return r.returncode, found.group(1) if found else None


def identity_cases(sh_for, installer, tmp, base, old_tree):
    """install.sh: a PATH entry is compared with the current folder and the installed copy by identity (device and inode) of its resolved path and of each parent of it, so
    a folder inside the current folder reached through a bind mount OF the current folder, and a symbolic link to a folder inside the installed copy, are dropped (a bind
    mount of a folder inside the current folder, mounted elsewhere, is not seen: said in install.sh); and from a current folder that
    holds every entry (an install from `/`), PATH is the installer's own fixed /usr/bin:/bin. The bind mount exists only inside `unshare --mount --propagation private`."""
    text = open(installer, encoding="utf-8").read()
    # --global: a PATH entry that is a symbolic link to <copy>/bin; a planted `find` there would run during --check (it lists the copy)
    for tag, path in (("idlink", installer), ("idlink-plant", None)):
        if path is None:
            name = "install.sh: a planted installer without the identity test against the installed copy runs the planted find reached through a symbolic link (the case sees it)"
            if text.count(SH_IDENTITY_TEST) != 1:
                expect(name, False, "the identity test is in install.sh %d times (the plant needs it once)" % text.count(SH_IDENTITY_TEST))
                continue
            path = os.path.join(tmp, "sh-idlink-plant.sh")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text.replace(SH_IDENTITY_TEST, 'if [[ "$up" -ef "$cwd_real" ]]; then', 1))
        proj = os.path.join(tmp, "sh-%s-proj" % tag)
        os.makedirs(proj)
        env, _s = scenario_env(tag, uv=False, shell="sh")
        dest = installed_copy(env["HOME"], old_tree)
        os.makedirs(os.path.join(dest, "bin"))
        marker = os.path.join(tmp, "sh-%s-marker" % tag)
        write_stub(os.path.join(dest, "bin", "find"), 'echo ran >> "%s"\nexec "%s" "$@"\n' % (marker, system_program("find")))
        link = os.path.join(tmp, "sh-%s-link" % tag)
        os.symlink(os.path.join(dest, "bin"), link)
        env["PATH"] = os.pathsep.join([link, env["PATH"]])
        r = run(sh_for(path) + ["--global", "--check"], proj, base, extra_env=env, record=path == installer)
        if path == installer:
            expect("install.sh: with --global, a PATH entry that is a symbolic link to a folder inside the installed copy is dropped: a planted find there never runs during --check",
                   r.returncode == 0 and "nothing was changed" in r.stdout and not os.path.exists(marker), "rc %s marker %s\n%s" % (r.returncode, os.path.exists(marker), (r.stdout + r.stderr)[-300:]))
        else:
            expect(name, os.path.exists(marker), "rc %s\n%s" % (r.returncode, (r.stdout + r.stderr)[-300:]))
    # a current folder that holds every PATH entry, built in the scratch area: every entry goes and PATH is the fixed fallback. This is the shape of an install from `/` (or
    # `/usr`, where the fallback is itself inside the current folder), but that is reasoned from the code and said in install.sh: no case runs from the real `/`.
    root = os.path.join(tmp, "sh-holds-all")
    entries = [os.path.join(root, d) for d in ("usr/local/bin", "usr/bin", "bin")]
    outside = os.path.join(tmp, "sh-holds-all-outside")
    for d in entries + [outside]:
        os.makedirs(d)
    nodest = os.path.join(tmp, "sh-holds-all-nodest", ".claude", "skills", "x")
    rc1, kept1 = sh_path_block_run(text, root, os.pathsep.join(entries), nodest, tmp, "holds")
    rc2, kept2 = sh_path_block_run(text, root, os.pathsep.join(entries + [outside]), nodest, tmp, "holds-outside")
    expect("install.sh: from a current folder that holds every PATH entry, every entry is dropped and PATH is the installer's own fixed /usr/bin:/bin; with one entry outside it, that entry alone is kept",
           rc1 == 0 and kept1 == "/usr/bin:/bin" and rc2 == 0 and kept2 == outside, "rc %s PATH %r | rc %s PATH %r" % (rc1, kept1, rc2, kept2))
    name = "install.sh: a planted installer without the fixed fallback leaves PATH empty when every entry is inside the current folder (the case sees it)"
    if text.count(SH_FALLBACK) != 1:
        expect(name, False, "the fallback line is in install.sh %d times (the plant needs it once)" % text.count(SH_FALLBACK))
    else:
        rc3, kept3 = sh_path_block_run(text.replace(SH_FALLBACK, 'PATH="$safe_path"; export PATH', 1), root, os.pathsep.join(entries), nodest, tmp, "holds-plant")
        expect(name, kept3 == "", "rc %s PATH %r" % (rc3, kept3))
    # a bind mount of the current folder: root only, and only where `unshare --mount` really works (probed first)
    unshare, mount, bash = shutil.which("unshare"), shutil.which("mount"), shutil.which("bash")
    if os.geteuid() != 0 or not unshare or not mount:
        print("  --   not root or no unshare: the bind-mount case was NOT run. This is not a pass for it.")
        return
    pa, pb = os.path.join(tmp, "sh-bind-probe-a"), os.path.join(tmp, "sh-bind-probe-b")
    os.makedirs(pa)
    os.makedirs(pb)
    probe = run_group([unshare, "--mount", "--propagation", "private", mount, "--bind", pa, pb], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=STEP_SMALL)
    if probe.returncode != 0:
        print("  --   unshare --mount could not start here (%s): the bind-mount case was NOT run. This is not a pass for it." % ((probe.stderr or probe.stdout).strip().split("\n") or [""])[0][:120])
        return
    script = '"%s" --bind "$1" "$2" && [ "$2/sub/python3" -ef "$1/sub/python3" ] && : > "$4" && cd "$1" && exec "%s" "$3"' % (mount, bash)
    for tag, plant in (("bind", False), ("bind-plant", True)):
        name = ("install.sh: a planted installer that compares the resolved PATH entry with the current folder as text runs the python3 reached through the bind mount (the case sees it)" if plant
                else "install.sh: a PATH entry inside the current folder reached through a bind mount of it is dropped: its python3 never runs")
        path = installer
        if plant:
            if text.count(SH_IDENTITY_BLOCK) != 1:
                expect(name, False, "the identity block is in install.sh %d times (the plant needs it once)" % text.count(SH_IDENTITY_BLOCK))
                continue
            path = os.path.join(tmp, "sh-bind-plant.sh")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text.replace(SH_IDENTITY_BLOCK, SH_TEXT_COMPARISON, 1))
        proj, other = os.path.join(tmp, "sh-%s-proj" % tag), os.path.join(tmp, "sh-%s-other" % tag)
        os.makedirs(os.path.join(proj, "sub"))
        os.makedirs(other)
        marker, proof = os.path.join(tmp, "sh-%s-marker" % tag), os.path.join(tmp, "sh-%s-proof" % tag)
        write_stub(os.path.join(proj, "sub", "python3"), 'echo ran >> "%s"\nexit 0\n' % marker)
        env, _s = scenario_env(tag, specify=False, uv=False, py="none", shell="sh")
        env["PATH"] = os.pathsep.join([os.path.join(other, "sub"), env["PATH"]])
        r = run([unshare, "--mount", "--propagation", "private", bash, "-c", script, "x", proj, other, path, proof], proj, base, extra_env=env, record=not plant)
        if plant:
            expect(name, os.path.exists(proof) and os.path.exists(marker), "proof %s marker %s rc %s\n%s" % (os.path.exists(proof), os.path.exists(marker), r.returncode, (r.stdout + r.stderr)[-300:]))
        else:
            expect(name, os.path.exists(proof) and r.returncode == 0 and "WARNING python3: not found" in r.stdout and not os.path.exists(marker),
                   "proof %s marker %s rc %s\n%s" % (os.path.exists(proof), os.path.exists(marker), r.returncode, (r.stdout + r.stderr)[-300:]))


def special_file_cases(kind, cmd, flag, tmp, base, old_tree):
    """A pipe or socket named like a payload file must not hang --check or --force; user files that only LOOK like Python's cache are reported, not hidden."""
    label = "install.sh" if kind == "sh" else "install.ps1"
    import socket
    proj = os.path.join(tmp, "%s-special" % kind)
    os.makedirs(proj)
    dest = installed_copy(proj, old_tree)
    sc = os.path.join(dest, "scripts")
    os.remove(os.path.join(sc, "status-block.py"))
    os.mkfifo(os.path.join(sc, "status-block.py"))
    os.mkfifo(os.path.join(sc, "extra.fifo"))
    sk = socket.socket(socket.AF_UNIX)
    here = os.getcwd()
    os.chdir(sc)  # an AF_UNIX path is limited to ~100 bytes: bind by a relative name
    sk.bind("extra.sock")
    os.chdir(here)
    open(os.path.join(sc, "my__pycache__notes.md"), "w", encoding="utf-8").write("mine\n")
    open(os.path.join(sc, "x.pyc"), "w", encoding="utf-8").write("mine\n")
    os.makedirs(os.path.join(sc, "__pycache__"))
    open(os.path.join(sc, "__pycache__", "user.txt"), "w", encoding="utf-8").write("mine\n")
    open(os.path.join(sc, "__pycache__", "sdrlib.cpython-312.pyc"), "wb").write(b"cache")
    open(os.path.join(dest, ".skill-meta.json"), "w", encoding="utf-8").write("{}\n")
    os.chmod(os.path.join(sc, "sdrlib.py"), 0o600)  # a mode-only change: not reported (said in the installer)
    try:
        r = run(cmd + [flag("check")], proj, base)
    except subprocess.TimeoutExpired:
        expect("%s: --check on a copy with a pipe named like a payload file returns (it did not hang)" % label, False, "timed out")
        sk.close()
        return
    got = set(re.findall(r"^    (symlink|emptydir|added|modified)\s+(\S+)\s*$", r.stdout, re.M))
    want = {("modified", "scripts/status-block.py"), ("added", "scripts/extra.fifo"), ("added", "scripts/extra.sock"), ("added", "scripts/my__pycache__notes.md"), ("added", "scripts/x.pyc"),
            ("added", "scripts/__pycache__/user.txt")}
    LINK_SETS["special-" + kind] = got
    expect("%s: --check returns, and reports a pipe where a payload file was (modified), a pipe and a socket (added), and the user files that only look like a cache (my__pycache__notes.md, x.pyc, __pycache__/user.txt); Python's own .pyc, .skill-meta.json and a mode-only change are not reported" % label,
           r.returncode == 0 and got == want, "wanted %s, got %s\n%s" % (sorted(want), sorted(got), r.stdout[-600:]))
    sk.close()
    text = open(os.path.join(ROOT, "install.sh" if kind == "sh" else "install.ps1"), encoding="utf-8").read()
    ext = ".sh" if kind == "sh" else ".ps1"
    if kind == "sh":
        plants = (("the pycache pattern wide again", '''case "$rel" in */__pycache__/*.pyc|__pycache__/*.pyc|.skill-meta.json) [[ -f "$f" ]] && continue ;; esac''', '''case "$rel" in *.pyc|*__pycache__*|.skill-meta.json) continue ;; esac'''),)
    else:
        plants = (("the pycache pattern wide again", r"$relSlash -match '(^|/)__pycache__/[^/]*\.pyc$' -or $relSlash -eq '.skill-meta.json'", r"$relSlash -match '\.pyc$' -or $relSlash -match '__pycache__' -or $relSlash -eq '.skill-meta.json'"),)
    for n, (what, old, new) in enumerate(plants):
        cpy = mutant(tmp, "%s-special%d%s" % (kind, n, ext), text, old, new)
        proj2 = os.path.join(tmp, "%s-specialplant%d" % (kind, n))
        os.makedirs(proj2)
        d2 = installed_copy(proj2, old_tree)
        open(os.path.join(d2, "scripts", "x.pyc"), "w", encoding="utf-8").write("mine\n")
        r2 = run((["bash", cpy] if kind == "sh" else [shutil.which("pwsh"), "-NoProfile", "-NonInteractive", "-File", cpy]) + [flag("check")], proj2, base, record=False)
        expect("%s: a planted installer with %s hides the user's x.pyc (the case sees it)" % (label, what), "x.pyc" not in r2.stdout, r2.stdout[-300:])


def unreadable_cases(kind, cmd, flag, tmp, base, old_tree):
    """The installed copy holds a folder the user running the installer cannot read (another user: nobody). It is never reported 'unchanged', never replaced
    without --force, and with --force the old copy is moved aside first, so a failure to remove it leaves the NEW copy in place."""
    label = "install.sh" if kind == "sh" else "install.ps1"
    if os.geteuid() != 0:
        print("  --   not root: the unreadable-folder case was NOT run. This is not a pass for it.")
        return
    if kind == "ps1":  # the PowerShell host must itself start as another user (a snap-packaged one does not)
        probe = run_group([shutil.which("pwsh") or shutil.which("powershell"), "-NoProfile", "-Command", "'ok'"], user=65534, group=65534, capture_output=True, text=True, timeout=STEP_INSTALL,
                               env={"PATH": os.environ.get("PATH", ""), "HOME": "/nonexistent"}) if True else None
        if probe.returncode != 0 or "ok" not in probe.stdout:
            print("  --   PowerShell cannot start as another user on this host: the install.ps1 unreadable-folder case was NOT run. This is not a pass for it.")
            return
    proj = os.path.join(tmp, "%s-unread" % kind)
    os.makedirs(proj)
    dest = installed_copy(proj, old_tree)
    locked = os.path.join(dest, "scripts", "locked")
    os.makedirs(locked)
    open(os.path.join(locked, "mine.txt"), "w", encoding="utf-8").write("mine\n")
    for dp, dns, fs in os.walk(tmp):
        pass
    os.chmod(tmp, 0o755)
    for dp, dns, fs in os.walk(proj):
        os.chmod(dp, 0o777)
        for f in fs:
            os.chmod(os.path.join(dp, f), 0o666)
    os.chmod(locked, 0o000)
    for d in (os.path.join(tmp, "new"), os.path.join(tmp, "old"), os.path.join(tmp, "archives")):
        run_group(["chmod", "-R", "a+rX", d], check=False)
    os.chmod(os.path.join(tmp, "archives"), 0o755)
    kw = dict(user=65534, group=65534)
    before_sha = hashlib.sha256(open(os.path.join(dest, "scripts", "plan-pipeline.py"), "rb").read()).hexdigest()
    try:
        r1 = run(cmd + [flag("check")], proj, base, **kw)
        rc2, out2, _ran2 = run_pty(cmd if kind == "sh" else [c for c in cmd if c != "-NonInteractive"], proj, base, ["y"], user=65534)
        kept = os.path.isfile(os.path.join(dest, "SKILL.md")) and hashlib.sha256(open(os.path.join(dest, "scripts", "plan-pipeline.py"), "rb").read()).hexdigest() == before_sha
        r3 = run(cmd + [flag("force")], proj, base, **kw)
    except (PermissionError, OSError) as exc:
        print("  --   the as-nobody case could not start for %s (%s): NOT run. This is not a pass for it." % (label, exc))
        os.chmod(locked, 0o755)
        os.chmod(tmp, 0o700)
        return
    finally:
        try:
            os.chmod(locked, 0o755)
        except OSError:
            pass
    if "ERROR" in r1.stderr + r1.stdout and r1.returncode not in (0,) and "could not be read" not in r1.stdout:
        print("  --   %s cannot run as another user here (%s): NOT run. This is not a pass for it." % (label, (r1.stdout + r1.stderr).strip()[:120]))
        return
    expect("%s: %s on a copy with a folder the user cannot read says so and never says 'unchanged - nothing local to lose'" % (label, flag("check")),
           r1.returncode == 0 and "could not be read completely" in r1.stdout and "nothing local to lose" not in r1.stdout, (r1.stdout + r1.stderr)[-500:])
    expect("%s: answering yes at the terminal to 'Overwrite it?' does not replace that copy: 'could not be verified', left exactly as it was" % label, rc2 == 1 and "could not be verified" in out2 and kept, out2[-400:])
    new_ok = os.path.isfile(os.path.join(dest, "SKILL.md")) and re.search(r'version:\s*"%s"' % re.escape(current_version()), open(os.path.join(dest, "SKILL.md"), encoding="utf-8").read()) is not None
    expect("%s: with --force the new copy is in place even though the old one cannot be removed completely (it was moved aside first), and the leftover is named" % label,
           r3.returncode == 0 and new_ok and "previous copy could not be removed" in r3.stdout + r3.stderr, (r3.stdout + r3.stderr)[-500:])
    run_group(["chmod", "-R", "u+rwX", proj], check=False)
    text = open(os.path.join(ROOT, "install.sh" if kind == "sh" else "install.ps1"), encoding="utf-8").read()
    ext = ".sh" if kind == "sh" else ".ps1"
    if kind == "sh":
        plants = (("no refusal of an unverifiable copy", 'if [[ "$UNREADABLE" == "true" && "$FORCE" != "true" ]]; then', "if false; then", "r2"),
                  ("find's failure ignored", '-print0 > "$list" 2>/dev/null || rc=1', '-print0 > "$list" 2>/dev/null || true', "r1"),
                  ("the old copy removed before the new one is in place", '''    mv -- "$DEST" "$BACKUP" || { print_error "Could not move the installed copy aside - nothing was changed."; exit 1; }''', '''    rm -rf -- "$DEST"''', "r3"))
    else:
        plants = (("no refusal of an unverifiable copy", "if ($script:Unreadable -and -not $Force) {", "if ($false) {", "r2"),
                  ("the unreadable folder ignored", "catch { $script:Unreadable = $true; return }", "catch { return }", "r1"),
                  ("the old copy removed before the new one is in place", "try { Move-Item -LiteralPath $Dest -Destination $backup -ErrorAction Stop } catch", "try { Remove-Item -LiteralPath $Dest -Recurse -Force -ErrorAction Stop } catch", "r3"))
    for n, (what, old, new, which) in enumerate(plants):
        cpy = mutant(tmp, "%s-unread%d%s" % (kind, n, ext), text, old, new)
        proj2 = os.path.join(tmp, "%s-unreadplant%d" % (kind, n))
        os.makedirs(proj2)
        d2 = installed_copy(proj2, old_tree)
        lk = os.path.join(d2, "scripts", "locked")
        os.makedirs(lk)
        open(os.path.join(lk, "mine.txt"), "w", encoding="utf-8").write("mine\n")
        for dp, dns, fs in os.walk(proj2):
            os.chmod(dp, 0o777)
            for f in fs:
                os.chmod(os.path.join(dp, f), 0o666)
        os.chmod(lk, 0o000)
        c = (["bash", cpy] if kind == "sh" else [shutil.which("pwsh"), "-NoProfile", "-NonInteractive", "-File", cpy])
        extra = {"r1": [flag("check")], "r2": [], "r3": [flag("force")]}[which]
        if which == "r2":
            rcp, outp, _x = run_pty(c if kind == "sh" else [x for x in c if x != "-NonInteractive"], proj2, base, ["y"], user=65534)
            rp = type("R", (), {"returncode": rcp, "stdout": outp, "stderr": ""})()
        else:
            rp = run(c + extra, proj2, base, record=False, **kw)
        run_group(["chmod", "-R", "a+rwX", proj2], check=False)
        if which == "r1":
            caught = "could not be read completely" not in rp.stdout
        elif which == "r2":
            caught = rp.returncode == 0 or "could not be verified" not in rp.stdout + rp.stderr
        else:
            caught = not os.path.isfile(os.path.join(d2, "SKILL.md"))
        expect("%s: a planted installer with %s is caught" % (label, what), caught, (rp.stdout + rp.stderr)[-300:])
    os.chmod(tmp, 0o700)  # the folder was opened to another user for this case only


def archive_target_cases(kind, cmd, tmp, new_tree):
    """A hard link and a symbolic link member each have a case of their own, and a planted installer that lacks only that half of the list-time test AND the test of
    what was extracted installs the archive (the case sees it): the two tests are otherwise equivalent, so a mutant of one alone cannot be told from the other."""
    if kind != "sh":
        return
    pre = "Spec-Driven-Roadmap-main/"
    text = open(os.path.join(ROOT, "install.sh"), encoding="utf-8").read()
    hard = tarfile.TarInfo(pre + "scripts/hard.py")
    hard.type = tarfile.LNKTYPE
    hard.linkname = pre + "SKILL.md"
    sym = tarfile.TarInfo(pre + "references/lnk.md")
    sym.type = tarfile.SYMTYPE
    sym.linkname = "../SKILL.md"
    for n, (what, member, half, old, new) in enumerate((("a hard-link member", hard, "h*", "l*|h*) return 0", "l*) return 0"), ("a symbolic-link member", sym, "l*", "l*|h*) return 0", "h*) return 0"))):
        tree = os.path.join(tmp, "sh-at-%d-tree" % n)
        shutil.copytree(new_tree, tree)
        base = os.path.join(tmp, "sh-at-%d" % n)
        archive_with(tree, base, "heads", "main", "Spec-Driven-Roadmap-main", [(member, None)], ())
        proj = os.path.join(tmp, "sh-at-%d-proj" % n)
        os.makedirs(proj)
        r = run(cmd, proj, base)
        expect("install.sh: an archive with %s is refused and nothing is installed" % what, r.returncode != 0 and not os.path.exists(os.path.join(proj, ".claude")), (r.stdout + r.stderr)[-300:])
        plant = mutant(tmp, "sh-at-%d.sh" % n, text, old, new)
        plant = mutant(tmp, "sh-at-%db.sh" % n, open(plant, encoding="utf-8").read(), 'if tree_has_links "$TMP_DIR"; then', "if false; then")
        proj2 = os.path.join(tmp, "sh-at-%d-plantproj" % n)
        os.makedirs(proj2)
        r2 = run(["bash", plant], proj2, base, record=False)
        expect("install.sh: a planted installer whose list-time test lacks the %s half (and that does not test what was extracted) installs the archive (the case sees it)" % half, r2.returncode == 0 and os.path.exists(os.path.join(proj2, ".claude")), (r2.stdout + r2.stderr)[-200:])


def ps_function_cases(tmp):
    """Test-Links, extracted from install.ps1 and run on a real tree with a link (an archive cannot hold one for PowerShell on this host, so the call sites are not
    reachable by an archive; the function is)."""
    pw = shutil.which("pwsh") or shutil.which("powershell")
    if not pw:
        return
    text = open(os.path.join(ROOT, "install.ps1"), encoding="utf-8").read()
    fn = re.search(r"function Test-Links \{.*?\n\}\n", text, re.S).group(0)
    d1, d2 = os.path.join(tmp, "tl-plain"), os.path.join(tmp, "tl-link")
    os.makedirs(os.path.join(d1, "x"))
    os.makedirs(os.path.join(d2, "x"))
    open(os.path.join(d2, "x", "f"), "w").write("f")
    os.symlink(os.path.join(d2, "x", "f"), os.path.join(d2, "x", "l"))
    d3 = os.path.join(tmp, "tl-hard")
    os.makedirs(d3)
    open(os.path.join(d3, "f"), "w").write("f")
    os.link(os.path.join(d3, "f"), os.path.join(d3, "h"))
    out = {}
    for tag, d in (("plain", d1), ("link", d2), ("hard", d3)):
        r = run_group([pw, "-NoProfile", "-NonInteractive", "-Command", fn + "\n$r = Test-Links '%s'; if ($r) { 'TRUE' } else { 'FALSE' }" % d], capture_output=True, text=True, timeout=STEP_INSTALL)
        out[tag] = r.stdout.strip()
    expect("install.ps1: Test-Links is false for a plain tree and true for a tree with a symbolic link (the hard link is not seen on this host: said)", out["plain"] == "FALSE" and out["link"] == "TRUE", str(out))


GET_REAL_MODE = "$i.PSObject.Methods['ResolveLinkTarget']"   # the test that picks PowerShell 7's ResolveLinkTarget; `$false` in its place runs Windows PowerShell 5.1's walk of Target
PATH_BLOCK = re.compile(r"\$cwdReal = \$null\n.*?\n\}\) -join \[IO\.Path\]::PathSeparator\)\n", re.S)
# Get-Real as it was before #42 (5.1.0): it followed a link only when the link was the LAST part of the path. The planted installers of #42 put it back.
OLD_GET_REAL = r"""function Get-Real {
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
# The one line that turns a path on a PowerShell drive (proj:/sub) into its file system path.
GET_REAL_DRIVE = "        if ($p -match '^[^\\\\/]{2,}:|::') { $p = Convert-Path -LiteralPath $p }\n"
# PowerShell 7's step of Get-Real: the text ResolveLinkTarget reached, `..` left in for the walk (ToString). A planted Get-Real that takes FullName collapses `..` as text.
# The current-folder line: Get-Real is given the file system path of the location (ProviderPath), whatever PowerShell drive it is on.
CWD_PROVIDER_LINE = "    $cwdReal = Get-Real (Get-Location).ProviderPath\n"
# On POSIX a part holding a backslash is refused (Join-Path would read it as a separator); a planted Get-Real without the line resolves p\q as p/q.
GET_REAL_BACKSLASH = "            if (-not $win -and $part.Contains('\\')) { return $null }\n"
GET_REAL_PS7_TEXT = "$t = $i.ResolveLinkTarget($true); if (-not $t) { return $null }; $t = $t.ToString() }"


def ps_lit(text):
    """One single-quoted PowerShell literal (a quote doubled)."""
    return "'" + text.replace("'", "''") + "'"


def get_real_with(text, fn):
    """`text` with its Get-Real replaced by `fn` (a whole function, ending in a newline)."""
    old = re.search(r"function Get-Real \{.*?\n\}\n", text, re.S).group(0)
    assert text.count(old) == 1, "Get-Real is not there once"
    return text.replace(old, fn)


def get_real_results(pw, text, root, walk, paths=None, location=None, prelude=""):
    """{name: what Get-Real (extracted from `text`) returns for root/<name>} ('' for $null); with walk=True the ResolveLinkTarget test is replaced by `$false`, so
    the 5.1 branch runs on this PowerShell 7 (its Target is the link text, as 5.1's is). Get-Real is asked for each direct child of `root`, or, with `paths`, for each
    root/<rel> (printed as `<rel>=`). With `location`, the same script then does `Set-Location` there
    (after `prelude`, a line of PowerShell) and prints `cwd=<what Get-Real returns for (Get-Location).Path>`: a location entered through a link keeps the link."""
    fn = re.search(r"function Get-Real \{.*?\n\}\n", text, re.S).group(0)
    if walk:
        assert fn.count(GET_REAL_MODE) == 1, "the mode test of Get-Real is not there once"
        fn = fn.replace(GET_REAL_MODE, "$false")
    if paths is None:
        script = fn + "\nforeach ($n in (Get-ChildItem -LiteralPath %s -Force | Sort-Object Name)) { $r = Get-Real $n.FullName; $n.Name + '=' + [string]$r }" % ps_lit(root)
    else:
        script = fn + "".join("\n%s + '=' + [string](Get-Real %s)" % (ps_lit(rel), ps_lit(os.path.join(root, rel))) for rel in paths)
    if location is not None:
        script += "\n%s\nSet-Location -LiteralPath %s\n'cwd=' + [string](Get-Real (Get-Location).Path)" % (prelude, ps_lit(location))
    r = run_group([pw, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True, timeout=STEP_INSTALL, cwd=STATE["tmp"])
    return dict(ln.split("=", 1) for ln in r.stdout.splitlines() if "=" in ln)


def local_form_prelude(text):
    """The local-spelling part of `text` the PATH block calls: the tables as install.ps1 starts them (empty: on POSIX they are never read) and Get-LocalForm, Get-LocalReal and
    Test-Within extracted from it ('' for a function `text` does not hold, so a planted copy without one says so through the case that runs it)."""
    fns = [re.search(r"function %s \{.*?\n\}\n" % n, text, re.S) for n in ("Get-LocalForm", "Get-LocalReal")] + [re.search(r"^function Test-Within \{[^\n]*\n", text, re.M)]
    return "$NetDrives = @{}\n$LocalShares = $null\n$NoRootSaid = $false\n" + "".join(m.group(0) for m in fns if m)


def path_block_run(pw, text, cwd, path, location=None, prelude="", local_real=None):
    """The current-folder lines and the PATH filter of `text`, run with a Get-Real that cannot resolve any path holding `unresolvable`; returns (exit code, output).
    With `location` (a PowerShell location such as `Env:`) the block runs there after Set-Location, with install.ps1's own Get-Real (after `prelude`, lines of PowerShell).
    The block's Get-LocalReal and Test-Within are install.ps1's own (local_form_prelude); `local_real`, a whole function, replaces Get-LocalReal (the stubs of local_form_cases)."""
    block = PATH_BLOCK.search(text).group(0)
    local = local_form_prelude(text) + (local_real or "")
    if location:
        getreal = re.search(r"function Get-Real \{.*?\n\}\n", text, re.S).group(0) + local + prelude + "Set-Location %s\n" % location
    else:
        getreal = "function Get-Real { param([string]$p) if ($p -like '*unresolvable*') { return $null }; return $p.TrimEnd('/') }\n" + local
    script = ("function Write-Fail { param($m) Write-Host \"ERROR $m\" }\n" + getreal +
              "$Dest = '/nowhere/.claude/skills/x'\n$env:PATH = %s\n" % ("'" + path.replace("'", "''") + "'") + block + "'PATH=' + $env:PATH\n")
    r = run_group([pw, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True, timeout=STEP_INSTALL, cwd=cwd)
    return r.returncode, r.stdout + r.stderr


def get_real_cases(tmp):
    """Get-Real on links (#17): PowerShell 7 resolves through ResolveLinkTarget; Windows PowerShell 5.1 has no such method and walks Target, which this host
    cannot run as 5.1, so the walk is run here by replacing the mode test with `$false` (the full installer reaches it only on 5.1: said in UNREACHABLE). Both
    must FAIL CLOSED: a link that cannot be followed is $null, a PATH entry whose path is $null is dropped, a current folder whose path is $null stops the installer."""
    pw = shutil.which("pwsh") or shutil.which("powershell")
    if not pw:
        return
    text = open(os.path.join(ROOT, "install.ps1"), encoding="utf-8").read()
    root = os.path.join(tmp, "gr")
    os.makedirs(os.path.join(root, "real"))
    os.makedirs(os.path.join(tmp, "gr-sub"))
    real = os.path.realpath(os.path.join(root, "real"))
    os.symlink(real, os.path.join(root, "abs"))                                     # an absolute target
    os.symlink("real", os.path.join(root, "rel"))                                   # a relative target: against the link's folder, never the current one
    os.symlink(os.path.join("..", "gr", "real"), os.path.join(tmp, "gr-sub", "up"))
    os.symlink(os.path.join(tmp, "gr-sub", "up"), os.path.join(root, "chain"))      # a link to a link
    os.symlink("loop-b", os.path.join(root, "loop-a"))
    os.symlink("loop-a", os.path.join(root, "loop-b"))
    os.symlink("nowhere", os.path.join(root, "dangle"))
    prev = "real"
    for k in range(1, 18):                                                          # deep-01 .. deep-17: deep-k is k links from real
        name = "deep-%02d" % k
        os.symlink(prev, os.path.join(root, name))
        prev = name
    walk = get_real_results(pw, text, root, walk=True)
    want = {"real": real, "abs": real, "rel": real, "chain": real, "deep-16": real, "loop-a": "", "dangle": "", "deep-17": ""}
    expect("install.ps1: Get-Real by Windows PowerShell 5.1's walk of Target (run here with the mode test replaced): a folder, absolute, relative and chained links and 16 links deep resolve to the folder; a loop, a dangling link and 17 links deep resolve to nothing",
           all(walk.get(k) == v for k, v in want.items()), "got %s" % {k: walk.get(k) for k in want})
    native = get_real_results(pw, text, root, walk=False)
    want7 = {"real": real, "abs": real, "rel": real, "chain": real, "deep-17": real, "loop-a": ""}
    expect("install.ps1: Get-Real on PowerShell 7 (ResolveLinkTarget): absolute, relative, chained and 17-deep links resolve to the folder; a loop resolves to nothing",
           all(native.get(k) == v for k, v in want7.items()), "got %s" % {k: native.get(k) for k in want7})
    planted = text.replace("        return $null\n    } catch { return $null }", "        return $i.FullName.TrimEnd('\\', '/')\n    } catch { return $null }", 1)
    pwalk = get_real_results(pw, planted, root, walk=True) if planted != text else {}
    expect("install.ps1: a planted 5.1 walk that keeps a link it cannot follow (17 deep) returns a path for it (the case sees it)", planted != text and pwalk.get("deep-17", "") != "", "got %r" % pwalk.get("deep-17"))
    cwd = os.path.join(tmp, "gr-cwd")
    os.makedirs(cwd)
    entries = os.pathsep.join([os.path.join(root, "unresolvable"), os.path.join(root, "real")])
    rc, out = path_block_run(pw, text, cwd, entries)
    kept = re.search(r"^PATH=(.*)$", out, re.M)
    expect("install.ps1: a PATH entry Get-Real cannot resolve is dropped, a resolvable one is kept (the filter fails closed)",
           rc == 0 and kept is not None and kept.group(1) == os.path.join(root, "real"), out[-300:])
    cwd2 = os.path.join(tmp, "gr-unresolvable-cwd")
    os.makedirs(cwd2)
    rc, out = path_block_run(pw, text, cwd2, entries)
    expect("install.ps1: a current folder Get-Real cannot resolve stops the installer before PATH is filtered (exit 1, said)",
           rc == 1 and "The current folder could not be resolved" in out and "PATH=" not in out, out[-300:])
    rc_fs, out_fs = rc, out
    plant_r = text.replace("    if (-not $r) { return $false }\n", "", 1)
    rc, out = path_block_run(pw, plant_r, cwd, entries)
    expect("install.ps1: a planted filter that keeps an entry Get-Real cannot resolve keeps it (the case sees it)", plant_r != text and os.path.join(root, "unresolvable") in out, out[-300:])
    plant_c = re.sub(r"\n *if \(-not \$cwdReal\) \{[^\n]*\n", "\n", text, count=1)
    rc, out = path_block_run(pw, plant_c, cwd2, entries)
    expect("install.ps1: a planted installer that does not stop on a current folder it cannot resolve goes on to filter PATH (the case sees it)", plant_c != text and "PATH=" in out, out[-300:])
    rc_env, out_env = path_block_run(pw, text, cwd, entries, location="Env:")
    kept_env = re.search(r"^PATH=(.*)$", out_env, re.M)
    expect("install.ps1: from a location that is not a folder (Env:) the current-folder refusal is skipped and the PATH filter goes on, as a -Global install needs; from a filesystem folder Get-Real cannot resolve it still stops (exit 1, said)",
           rc_env == 0 and "could not be resolved" not in out_env and kept_env is not None and kept_env.group(1) == os.path.join(root, "real") and rc_fs == 1 and "The current folder could not be resolved" in out_fs,
           "Env: rc %s: %s | filesystem rc %s: %s" % (rc_env, out_env[-300:], rc_fs, out_fs[-300:]))
    # #42: every part of the path is resolved, not only the last one (lnk/sub), a link's target is resolved part by part in turn (via -> lnk/sub), and a current folder
    # entered through a link (Set-Location keeps the link in (Get-Location).Path) resolves too; in both modes.
    os.makedirs(os.path.join(real, "sub"))
    os.symlink("real", os.path.join(root, "lnk"))
    os.symlink(os.path.join("lnk", "sub"), os.path.join(root, "via"))
    os.symlink(os.path.join("real", "sub"), os.path.join(root, "deeplnk"))         # deeplnk/..: the parent of its target is real, the folder holding it is root
    sub = os.path.join(real, "sub")
    above = {"lnk/sub": sub, "via": sub, "cwd": sub}
    for walk_mode, label in ((True, "by Windows PowerShell 5.1's walk of Target (run here with the mode test replaced)"), (False, "on PowerShell 7 (ResolveLinkTarget)")):
        got = get_real_results(pw, text, root, walk=walk_mode, paths=("lnk/sub", "via"), location=os.path.join(root, "lnk", "sub"))
        expect("install.ps1: Get-Real %s: a link above the last part (lnk/sub), a link whose target passes through another link, and a link above the current folder resolve to the real folder" % label,
               all(got.get(k) == v for k, v in above.items()), "got %s" % {k: got.get(k) for k in above})
    # `..` on POSIX goes to the parent of the folder resolved so far (cd -P): deeplnk/.. is real (the parent of deeplnk's target), never root (the folder holding deeplnk);
    # in both modes. PowerShell's command search tests a program's existence on the text with `..` collapsed but STARTS it by the path itself, which the kernel resolves so.
    dots = {"deeplnk/..": real, "real/sub/..": real, "lnk/..": os.path.realpath(root)}
    got_dots = [get_real_results(pw, text, root, walk=m, paths=tuple(dots)) for m in (True, False)]
    expect("install.ps1: Get-Real follows .. after a link the way the system does (on POSIX lnk/.. is the parent of the link's target, not the folder holding the link)",
           all(g.get(k) == v for g in got_dots for k, v in dots.items()), "walk %s | native %s" % tuple({k: g.get(k) for k in dots} for g in got_dots))
    planted = get_real_with(text, OLD_GET_REAL)
    pold = get_real_results(pw, planted, root, walk=False, paths=("lnk/sub",))
    expect("install.ps1: a planted Get-Real that resolves only the last part keeps lnk/sub unresolved (the case sees it)", pold.get("lnk/sub") == os.path.join(root, "lnk", "sub"), "got %r" % pold.get("lnk/sub"))
    # a location on a PowerShell drive (New-PSDrive): its path is turned into the file system path first, then resolved like any other
    drive = "New-PSDrive -Name sdrgr -PSProvider FileSystem -Root %s | Out-Null" % ps_lit(root)
    got_drive = get_real_results(pw, text, root, walk=False, paths=(), location="sdrgr:/lnk/sub", prelude=drive)
    expect("install.ps1: Get-Real turns a current folder on a PowerShell drive (sdrgr:/lnk/sub) into its file system path and resolves it like any other", got_drive.get("cwd") == sub, "got %r" % got_drive.get("cwd"))
    nodrive = text.replace(GET_REAL_DRIVE, "", 1)
    got_nodrive = get_real_results(pw, nodrive, root, walk=False, paths=(), location="sdrgr:/lnk/sub", prelude=drive) if nodrive != text else {}
    expect("install.ps1: a planted Get-Real without that step resolves the PowerShell drive's folder to nothing (the case sees it)", nodrive != text and got_nodrive.get("cwd") == "", "got %r" % got_nodrive.get("cwd"))
    # a location written with its provider (Microsoft.PowerShell.Core\FileSystem::<dir>: what Set-Location to a UNC share gives on Windows) goes the same way
    qualified = "Microsoft.PowerShell.Core\\FileSystem::" + os.path.join(root, "lnk", "sub")
    got_q = get_real_results(pw, text, root, walk=False, paths=(), location=qualified)
    expect("install.ps1: Get-Real turns a current folder written with its provider (Microsoft.PowerShell.Core\\FileSystem::<root>/lnk/sub, what Set-Location to a UNC share gives on Windows) into its file system path and resolves it",
           got_q.get("cwd") == sub, "got %r" % got_q.get("cwd"))
    narrow = text.replace(GET_REAL_DRIVE, GET_REAL_DRIVE.replace("|::'", "'"), 1)
    got_narrow = get_real_results(pw, narrow, root, walk=False, paths=(), location=qualified) if narrow != text else {}
    expect("install.ps1: a planted Get-Real whose drive pattern does not see `::` resolves that provider-qualified folder to nothing (the case sees it)", narrow != text and got_narrow.get("cwd") == "", "got %r" % got_narrow.get("cwd"))
    # a link's relative target walked part by part (PowerShell 7's ResolveLinkTarget joins it to the link's folder as TEXT and its FullName collapses `..` as text):
    # a2 -> b2/c with b2 a link to other/dir and other/dir/c -> ../z, and x2 -> b2/../z, both reach other/z, never root/z (which exists, so the wrong answer would resolve)
    other = os.path.join(tmp, "gr-other")
    os.makedirs(os.path.join(other, "dir"))
    os.makedirs(os.path.join(other, "z"))
    os.makedirs(os.path.join(root, "z"))
    os.symlink(os.path.join(other, "dir"), os.path.join(root, "b2"))
    os.symlink(os.path.join("..", "z"), os.path.join(other, "dir", "c"))
    os.symlink(os.path.join("b2", "c"), os.path.join(root, "a2"))
    os.symlink(os.path.join("b2", "..", "z"), os.path.join(root, "x2"))
    oz = os.path.realpath(os.path.join(other, "z"))
    texts = {"a2": oz, "x2": oz}
    got_texts = [get_real_results(pw, text, root, walk=m, paths=tuple(texts)) for m in (True, False)]
    expect("install.ps1: Get-Real walks a link's relative target part by part in both modes (a2 -> b2/c with b2 a link and c -> ../z, and x2 -> b2/../z): the folder the system reaches (other/z), never the textual collapse (root/z)",
           all(g.get(k) == v for g in got_texts for k, v in texts.items()), "walk %s | native %s" % tuple({k: g.get(k) for k in texts} for g in got_texts))
    fullname = text.replace(GET_REAL_PS7_TEXT, GET_REAL_PS7_TEXT.replace("$t.ToString()", "$t.FullName"), 1)
    got_full = get_real_results(pw, fullname, root, walk=False, paths=("x2",)) if fullname != text else {}
    expect("install.ps1: a planted Get-Real that takes ResolveLinkTarget's FullName (`..` collapsed as text) resolves x2 to root/z (the case sees it)",
           fullname != text and got_full.get("x2") == os.path.join(os.path.realpath(root), "z"), "got %r" % got_full.get("x2"))
    # a current folder on a ONE-letter PowerShell drive (P:/lnk/sub): the current-folder lines give Get-Real its ProviderPath, so it resolves and the installer goes on
    one = "New-PSDrive -Name P -PSProvider FileSystem -Root %s | Out-Null\n" % ps_lit(root)
    in_cwd = os.pathsep.join([os.path.join(root, "real", "sub"), os.path.join(root, "real")])
    rc1, out1 = path_block_run(pw, text, cwd, in_cwd, location="P:/lnk/sub", prelude=one)
    kept1 = re.search(r"^PATH=(.*)$", out1, re.M)
    expect("install.ps1: a current folder on a one-letter PowerShell drive (P:/lnk/sub) does not stop the installer: the current-folder lines give Get-Real its file system path (ProviderPath), and a PATH entry that is that folder is dropped",
           rc1 == 0 and "could not be resolved" not in out1 and kept1 is not None and kept1.group(1) == os.path.join(root, "real"), "rc %s: %s" % (rc1, out1[-300:]))
    plain = text.replace(CWD_PROVIDER_LINE, CWD_PROVIDER_LINE.replace(".ProviderPath", ".Path"), 1)
    rc2, out2 = path_block_run(pw, plain, cwd, in_cwd, location="P:/lnk/sub", prelude=one) if plain != text else (None, "")
    expect("install.ps1: a planted installer that gives Get-Real the current folder's PowerShell path stops on a one-letter drive (the case sees it)",
           plain != text and rc2 == 1 and "The current folder could not be resolved" in out2, "rc %s: %s" % (rc2, out2[-300:]))


# The local spelling of a folder on Windows (a Windows run of 5.1.0: a PATH entry C:\<P>\sub was kept, and ran, from the current folder \\localhost\C$\<P>). The lines the plants of
# local_form_cases take out or change, each there once in install.ps1.
LF_ADMIN_LINE = r"            if ($share -match '^([A-Za-z])\$\z') { $p = $Matches[1].ToUpperInvariant() + ':\' + $rest; continue }" + "\n"
LF_NETDRIVE_LINE = "            if (-not $script:NetDrives.ContainsKey($letter)) { return $p }\n"
LF_UNKNOWN_SHARE = "if (-not $script:NetDrives[$letter]) {"
LF_LOOP_END = "    return $null\n}\nfunction Get-Real {"
LF_DRIVES_CATCH = "    } catch { $NetDrives = @{}; Write-Host '  WARNING the drives of this computer could not be listed"
LF_WINDOWS_TEST = "(($PSVersionTable.PSEdition -eq 'Desktop') -or $IsWindows)"
LF_DRIVE_TABLES = re.compile(r"^\$NetDrives = @\{\}\n.*?^\}\n", re.S | re.M)
LF_SHARES_UNREADABLE = "catch { $script:LocalShares = @{} }"
LF_SHARES_ONCE = "if ($null -eq $script:LocalShares) {"
LF_LOOP_LINE = "    for ($n = 0; $n -lt 8; $n++) {\n"
LF_FILTER_LINE = "    if ((Test-Within $rl $cwdReal) -or (Test-Within $r $cwdLocal) -or (Test-Within $rl $cwdLocal)) { return $false }\n"
LF_NULL_LINE = "    if ($null -eq $rl) { return $false }\n"
LF_CWD_ABORT = re.compile(r"\n *if \(\$null -eq \$cwdLocal\) \{[^\n]*\n")
LF_CWD_MESSAGE = "The local folder of the current folder could not be worked out"
LF_NO_ROOT_WARNING = "WARNING a network drive whose share is not known (no DisplayRoot) is taken as itself"
LF_DRIVES_WARNING = "WARNING the drives of this computer could not be listed"
LF_SHARES_WARNING = "WARNING the list of shares of this computer could not be read"
# The tables a case gives Get-LocalForm: Z: mapped to the administrative share of C:\P, Y: a network drive whose share is not known, L: mapped to a share of itself; the
# share `proj` of this computer is C:\P. Get-CimInstance is a stub that counts its calls (and throws, for a list that cannot be read): no CIM is read on this host.
LF_TABLES = "$NetDrives = @{'Z' = %s; 'Y' = $null; 'L' = %s}\n$LocalShares = @{'proj' = %s}\n$NoRootSaid = $false\n" % ("'\\\\localhost\\C$\\P'", "'\\\\h\\L$'", "'C:\\P'")
LF_LAZY = "$NetDrives = @{}\n$LocalShares = $null\n$NoRootSaid = $false\n$cim = 0\n"
LF_PSDRIVE_THROWS = "function Get-PSDrive { throw 'the drives cannot be listed here' }\n"
LF_CIM_UNREADABLE = "function Get-CimInstance { $script:cim++; throw 'the list of shares cannot be read here' }\n"
LF_SHARES_EMPTY = "if ($script:LocalShares.Count -eq 0) {"
LF_CIM_EMPTY = "function Get-CimInstance { $script:cim++ }\n"
LF_CIM_NO_FOLDER = "function Get-CimInstance { $script:cim++; [pscustomobject]@{ Name = 'IPC$'; Path = '' }; [pscustomobject]@{ Name = 'print$'; Path = $null } }\n"
LF_CIM_READABLE = "function Get-CimInstance { $script:cim++; [pscustomobject]@{ Name = 'Proj'; Path = 'C:\\P' }; [pscustomobject]@{ Name = 'net'; Path = '\\\\x\\y' } }\n"
# The stubs of Get-LocalReal for the PATH block (Get-Real is the harness's identity there): an entry whose local spelling is inside the current folder, one whose local
# spelling cannot be known, and a current folder whose local spelling is another folder, or cannot be known.
LF_STUB_ENTRIES = "function Get-LocalReal { param($p, $r) if ($p -like '*lf-alias*') { return (Join-Path $PWD 'sub') }; if ($p -like '*lf-unknown*') { return $null }; return '' }\n"
LF_STUB_CWD_OTHER = "function Get-LocalReal { param($p, $r) if ($p -eq (Get-Location).ProviderPath) { return '/local/P' }; return '' }\n"
LF_STUB_CWD_UNKNOWN = "function Get-LocalReal { param($p, $r) if ($p -eq (Get-Location).ProviderPath) { return $null }; return '' }\n"


def local_form_results(pw, text, inputs, tables, stub=""):
    """[(input, what Get-LocalForm, extracted from `text`, returns: '' for $null)], in order; an input None is the count of the stub's CIM reads so far, as ('#cim', n).
    Also the whole output (the warning line is judged on it). None when `text` holds no Get-LocalForm."""
    fn = re.search(r"function Get-LocalForm \{.*?\n\}\n", text, re.S)
    if not fn:
        return None, ""
    script = tables + stub + fn.group(0) + "".join(("'LF#cim' + \"`t\" + [string]$cim\n" if x is None else "'LF' + %s + \"`t\" + [string](Get-LocalForm %s)\n" % (ps_lit(x), ps_lit(x))) for x in inputs)
    r = run_group([pw, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True, timeout=STEP_INSTALL, cwd=STATE["tmp"])
    got = [tuple(ln[2:].split("\t", 1)) for ln in r.stdout.splitlines() if ln.startswith("LF") and "\t" in ln]
    return got, r.stdout + r.stderr


# Windows paths on this host: the filter and Get-LocalReal are run with their platform parts written out (the Windows test as $true, GetFullPath as the path itself,
# `\` and `;` as the separators, a rooted path as a drive or a UNC one) and a Get-Real that knows a fixed set of Windows folders, each its own resolved path.
LF_CORE_LINE = "            if ($l -ne $q) { $m = Get-Real $l; if ($m) { return $m } }\n"
LF_BOTH_INPUTS = "foreach ($q in @($p, $r)) {"
LF_THIRD_TEST = "(Test-Within $r $cwdLocal) -or (Test-Within $rl $cwdLocal))"
LF_WIN_FOLDERS = ("C:\\P", "C:\\P\\sub", "C:\\Q", "\\\\localhost\\C$\\P", "\\\\localhost\\C$\\P\\sub", "\\\\127.0.0.1\\C$\\P\\sub", "\\\\?\\C:\\P\\sub", "\\\\?\\UNC\\localhost\\C$\\P\\sub",
                  "Z:\\sub", "\\\\host\\sdrp\\sub")
LF_WIN_SUBS = (("(Get-Location).ProviderPath", "$FakeCwd"), ("[IO.Path]::DirectorySeparatorChar", "'\\'"), ("[IO.Path]::PathSeparator", "';'"), ("[IO.Path]::GetFullPath($e)", "$e"),
               ("[IO.Path]::IsPathRooted($e)", "($e -match '^([A-Za-z]:|\\\\\\\\)')"))


def win_block_run(pw, text, cwd, entries, links=None):
    """install.ps1's Get-LocalForm, Get-LocalReal, Test-Within and PATH block, with their platform parts written out for Windows (LF_WIN_SUBS, the Windows test of
    Get-LocalReal as $true and its GetFullPath as the path itself), a Get-Real that knows LF_WIN_FOLDERS, Z: mapped to \\\\localhost\\C$\\P and a share sdrp of this computer
    (C:\\P), run from the Windows current folder `cwd` with the `;`-separated PATH `entries`: (exit code, the PATH it left, or None). (None, None) when a part is not there.
    `links` maps a spelling to what Get-Real resolves it to (a link whose target is written another way)."""
    fns = [re.search(r"function %s \{.*?\n\}\n" % n, text, re.S) for n in ("Get-LocalForm", "Get-LocalReal")] + [re.search(r"^function Test-Within \{[^\n]*\n", text, re.M)]
    blk = PATH_BLOCK.search(text)
    if not all(fns) or not blk or LF_WINDOWS_TEST not in fns[1].group(0) or "[IO.Path]::GetFullPath($q)" not in fns[1].group(0) or any(o not in blk.group(0) for o, _n in LF_WIN_SUBS[:4]):
        return None, None
    lr = fns[1].group(0).replace(LF_WINDOWS_TEST, "($true)", 1).replace("[IO.Path]::GetFullPath($q)", "$q", 1)
    tw = fns[2].group(0).replace("[IO.Path]::DirectorySeparatorChar", "'\\'")
    block = blk.group(0)
    for o, n in LF_WIN_SUBS:
        block = block.replace(o, n)
    script = ("$NetDrives = @{'Z' = '\\\\localhost\\C$\\P'}\n$LocalShares = $null\n$NoRootSaid = $false\n"
              "function Get-CimInstance { [pscustomobject]@{ Name = 'sdrp'; Path = 'C:\\P' } }\n"
              "$Known = @{}\nforeach ($x in @(%s)) { $Known[$x] = $x }\n" % ", ".join(ps_lit(f) for f in LF_WIN_FOLDERS) +
              "".join("$Known[%s] = %s\n" % (ps_lit(a), ps_lit(b)) for a, b in sorted((links or {}).items())) +
              "function Get-Real { param([string]$p) $k = $p.TrimEnd('\\'); if ($Known.ContainsKey($k)) { return $Known[$k] }; return $null }\n"
              "function Write-Fail { param($m) Write-Host \"ERROR $m\" }\n$Dest = 'C:\\nowhere\\.claude\\skills\\x'\n" +
              fns[0].group(0) + lr + tw + "$FakeCwd = %s\n$env:PATH = %s\n" % (ps_lit(cwd), ps_lit(entries)) + block + "'PATH=' + $env:PATH\n")
    r = run_group([pw, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True, timeout=STEP_INSTALL, cwd=STATE["tmp"])
    m = re.search(r"^PATH=(.*)$", r.stdout, re.M)
    return r.returncode, (m.group(1) if m else None)


def drive_table_results(pw, text, inputs):
    """Like local_form_results, but the drive tables are install.ps1's own block, run with its Windows test replaced by `$true` and a Get-PSDrive that throws (drives that
    cannot be listed); the last item is ('#drives', the count of network drives left). None when `text` holds no table block or no Get-LocalForm."""
    blk, fn = LF_DRIVE_TABLES.search(text), re.search(r"function Get-LocalForm \{.*?\n\}\n", text, re.S)
    if not blk or not fn or LF_WINDOWS_TEST not in blk.group(0):
        return None, ""
    script = LF_PSDRIVE_THROWS + blk.group(0).replace(LF_WINDOWS_TEST, "($true)", 1) + fn.group(0) + "".join("'LF' + %s + \"`t\" + [string](Get-LocalForm %s)\n" % (ps_lit(x), ps_lit(x)) for x in inputs)
    script += "'LF#drives' + \"`t\" + [string]$NetDrives.Count\n"
    r = run_group([pw, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True, timeout=STEP_INSTALL, cwd=STATE["tmp"])
    return [tuple(ln[2:].split("\t", 1)) for ln in r.stdout.splitlines() if ln.startswith("LF") and "\t" in ln], r.stdout + r.stderr


def local_form_cases(tmp):
    """install.ps1 (a Windows run of 5.1.0): one folder has spellings on Windows that no link explains (an administrative share, a share of this computer by name, a mapped network drive,
    the \\\\?\\ and \\\\.\\ forms). Get-LocalForm rewrites them as the local drive path; the PATH filter drops an entry whose local spelling is inside the current folder, and the
    current folder's own local spelling too. On this host the tables are empty and Get-LocalReal returns '' (UNREACHABLE says so): Get-LocalForm is run here by extraction
    with injected tables and a stub of Get-CimInstance, and the PATH block with stubs of Get-LocalReal."""
    pw = shutil.which("pwsh") or shutil.which("powershell")
    if not pw:
        return
    text = open(os.path.join(ROOT, "install.ps1"), encoding="utf-8").read()
    rewrites = [("\\\\localhost\\C$\\P\\sub", "C:\\P\\sub"), ("\\\\?\\UNC\\Box\\c$\\P", "C:\\P"), ("\\\\.\\C:\\P", "C:\\P"), ("\\??\\UNC\\h\\C$\\P", "C:\\P"),
                ("Z:\\sub", "C:\\P\\sub"), ("\\\\host\\PROJ\\sub", "C:\\P\\sub"), ("\\\\host\\other\\sub", "\\\\host\\other\\sub"), ("C:\\P\\sub", "C:\\P\\sub")]
    got, out = local_form_results(pw, text, [x for x, _w in rewrites], LF_TABLES)
    expect("install.ps1: Get-LocalForm writes an administrative share of any host, the \\\\?\\, \\\\.\\ and \\??\\ forms, a mapped network drive and a share of this computer by name as the local drive path, and leaves a local path and another computer's share unchanged",
           got == rewrites, "got %s\n%s" % (got, out[-300:]))
    got, out = local_form_results(pw, text, ["L:\\x"], LF_TABLES)
    expect("install.ps1: Get-LocalForm fails closed after 8 rewrites: a drive mapped to a share of itself gives nothing", got == [("L:\\x", "")], "got %s\n%s" % (got, out[-300:]))
    # a read that fails never stops the install: a network drive with no DisplayRoot, and drives that cannot be listed, are each said once and taken as themselves
    got, out = local_form_results(pw, text, ["Y:\\x", "Y:\\y"], LF_TABLES)
    expect("install.ps1: a network drive whose share is not known (no DisplayRoot) is taken as itself and said once: Y:\\x and Y:\\y stay as they are, the install goes on",
           got == [("Y:\\x", "Y:\\x"), ("Y:\\y", "Y:\\y")] and out.count(LF_NO_ROOT_WARNING) == 1, "got %s\n%s" % (got, out[-300:]))
    got, out = drive_table_results(pw, text, ["Z:\\sub", "\\\\h\\C$\\x"])
    expect("install.ps1: when this computer's drives cannot be listed (Get-PSDrive throws, the Windows test replaced here), one warning line says so and a drive path is taken as itself: Z:\\sub stays, an administrative share is still rewritten, the install goes on",
           got == [("Z:\\sub", "Z:\\sub"), ("\\\\h\\C$\\x", "C:\\x"), ("#drives", "0")] and out.count(LF_DRIVES_WARNING) == 1, "got %s\n%s" % (got, out[-300:]))
    name = "install.ps1: a planted table read that says nothing when the drives cannot be listed prints no warning (the case sees it)"
    if text.count(LF_DRIVES_CATCH) != 1:
        expect(name, False, "the catch of the drive tables is in install.ps1 %d times (the plant needs it once)" % text.count(LF_DRIVES_CATCH))
    else:
        got, out = drive_table_results(pw, text.replace(LF_DRIVES_CATCH, "    } catch { $NetDrives = @{}; Write-Host '", 1), ["Z:\\sub"])
        expect(name, got == [("Z:\\sub", "Z:\\sub"), ("#drives", "0")] and LF_DRIVES_WARNING not in out, "got %s\n%s" % (got, out[-300:]))
    # this computer's list of shares: read only for a share that is not an administrative one, once; unreadable, a share name is taken as another computer's and said once
    seq = ["C:\\P\\sub", "\\\\h\\C$\\x", None, "\\\\h\\proj\\sub", "\\\\h\\proj\\sub", None]
    want_unread = [("C:\\P\\sub", "C:\\P\\sub"), ("\\\\h\\C$\\x", "C:\\x"), ("#cim", "0"), ("\\\\h\\proj\\sub", "\\\\h\\proj\\sub"), ("\\\\h\\proj\\sub", "\\\\h\\proj\\sub"), ("#cim", "1")]
    want_read = [("C:\\P\\sub", "C:\\P\\sub"), ("\\\\h\\C$\\x", "C:\\x"), ("#cim", "0"), ("\\\\h\\proj\\sub", "C:\\P\\sub"), ("\\\\h\\proj\\sub", "C:\\P\\sub"), ("#cim", "1")]
    got, out = local_form_results(pw, text, seq, LF_LAZY, LF_CIM_READABLE)
    expect("install.ps1: Get-LocalForm reads this computer's list of shares only for a share that is not an administrative one, and once: a local path and an administrative share read nothing, a share of this computer by name is its local folder",
           got == want_read and LF_SHARES_WARNING not in out, "got %s\n%s" % (got, out[-300:]))
    got, out = local_form_results(pw, text, seq, LF_LAZY, LF_CIM_UNREADABLE)
    expect("install.ps1: when this computer's list of shares cannot be read, Get-LocalForm says so once and takes a share name as another computer's (unchanged: the install goes on), and still rewrites an administrative share",
           got == want_unread and out.count(LF_SHARES_WARNING) == 1, "got %s\n%s" % (got, out[-300:]))
    # a list that can be read but names no folder (empty, or only entries with no drive-letter path) is said the same way, once, and the install goes on
    want_none = [("\\\\h\\proj\\sub", "\\\\h\\proj\\sub"), ("\\\\h\\proj\\sub", "\\\\h\\proj\\sub"), ("#cim", "1")]
    got_e, out_e = local_form_results(pw, text, seq[3:], LF_LAZY, LF_CIM_EMPTY)
    got_n, out_n = local_form_results(pw, text, seq[3:], LF_LAZY, LF_CIM_NO_FOLDER)
    expect("install.ps1: when this computer's list of shares names no folder (empty, or entries with no drive-letter path), Get-LocalForm says so once, as for a list it cannot read, and the install goes on",
           got_e == want_none and got_n == want_none and out_e.count(LF_SHARES_WARNING) == 1 and out_n.count(LF_SHARES_WARNING) == 1, "got %s %s\n%s" % (got_e, got_n, (out_e + out_n)[-300:]))
    name = "install.ps1: a planted Get-LocalForm that says nothing about a list of shares that names no folder prints no warning (the case sees it)"
    if text.count(LF_SHARES_EMPTY) != 1:
        expect(name, False, "the anchor is in install.ps1 %d times (the plant needs it once)" % text.count(LF_SHARES_EMPTY))
    else:
        got_p, out_p = local_form_results(pw, text.replace(LF_SHARES_EMPTY, "if ($false) {", 1), seq[3:], LF_LAZY, LF_CIM_EMPTY)
        expect(name, got_p == want_none and LF_SHARES_WARNING not in out_p, "got %s\n%s" % (got_p, out_p[-300:]))
    # the plants of Get-LocalForm (replace, never an exception: an anchor that is not there is a red case)
    for name, old, new, inputs, tables, stub, seen in (
            ("install.ps1: a planted Get-LocalForm without the administrative-share rewrite leaves \\\\localhost\\C$\\P\\sub unchanged (the case sees it)", LF_ADMIN_LINE, "",
             ["\\\\localhost\\C$\\P\\sub"], LF_TABLES, "", lambda g: g == [("\\\\localhost\\C$\\P\\sub", "\\\\localhost\\C$\\P\\sub")]),
            ("install.ps1: a planted Get-LocalForm that ignores network drives leaves Z:\\sub unchanged (the case sees it)", LF_NETDRIVE_LINE, "            return $p\n",
             ["Z:\\sub"], LF_TABLES, "", lambda g: g == [("Z:\\sub", "Z:\\sub")]),
            ("install.ps1: a planted Get-LocalForm that fails closed on a network drive whose share is not known gives nothing for it (the case sees it)", LF_UNKNOWN_SHARE, LF_UNKNOWN_SHARE + " return $null",
             ["Y:\\x"], LF_TABLES, "", lambda g: g == [("Y:\\x", "")]),
            ("install.ps1: a planted Get-LocalForm without the bound of 8 rewrites returns a path for a drive mapped to a share of itself (the case sees it)", LF_LOOP_END, LF_LOOP_END.replace("return $null", "return $p"),
             ["L:\\x"], LF_TABLES, "", lambda g: len(g) == 1 and g[0][1] != ""),
            ("install.ps1: a planted Get-LocalForm that fails closed when this computer's list of shares cannot be read gives nothing for a share name (the case sees it)", LF_SHARES_UNREADABLE, "catch { return $null }",
             ["\\\\h\\proj\\sub"], LF_LAZY, LF_CIM_UNREADABLE, lambda g: g == [("\\\\h\\proj\\sub", "")]),
            ("install.ps1: a planted Get-LocalForm that reads the list of shares every time reads it twice for two share names (the case sees it)", LF_SHARES_ONCE, "if ($true) {",
             seq, LF_LAZY, LF_CIM_READABLE, lambda g: ("#cim", "2") in g),
            ("install.ps1: a planted Get-LocalForm that reads the list of shares for every path reads it for a local path (the case sees it)", LF_LOOP_LINE, "    $null = @(Get-CimInstance -ClassName Win32_Share)\n" + LF_LOOP_LINE,
             seq, LF_LAZY, LF_CIM_READABLE, lambda g: len(g) > 2 and g[2] != ("#cim", "0"))):
        if text.count(old) != 1:
            expect(name, False, "the anchor %r is in install.ps1 %d times (the plant needs it once)" % (old.strip()[:60], text.count(old)))
            continue
        got, out = local_form_results(pw, text.replace(old, new, 1), inputs, tables, stub)
        expect(name, got is not None and seen(got), "got %s\n%s" % (got, out[-300:]))
    # the PATH block, with stubs of Get-LocalReal
    cwd = os.path.join(tmp, "lf-cwd")
    os.makedirs(cwd)
    entries = os.pathsep.join(os.path.join(tmp, n) for n in ("lf-alias", "lf-unknown", "lf-plain"))
    plain = os.path.join(tmp, "lf-plain")

    def kept(out):
        m = re.search(r"^PATH=(.*)$", out, re.M)
        return m.group(1) if m else None
    rc, out = path_block_run(pw, text, cwd, entries, local_real=LF_STUB_ENTRIES)
    expect("install.ps1: the PATH filter drops an entry whose local spelling is inside the current folder, and an entry whose local spelling cannot be known, and keeps the others",
           rc == 0 and kept(out) == plain, "rc %s: %s" % (rc, out[-300:]))
    rc, out = path_block_run(pw, text, cwd, os.pathsep.join(["/local/P/sub", "/local/Q"]), local_real=LF_STUB_CWD_OTHER)
    expect("install.ps1: from a current folder whose local spelling is another folder, an entry inside that folder is dropped and one outside it is kept",
           rc == 0 and kept(out) == "/local/Q", "rc %s: %s" % (rc, out[-300:]))
    rc, out = path_block_run(pw, text, cwd, entries, local_real=LF_STUB_CWD_UNKNOWN)
    expect("install.ps1: a current folder whose local spelling cannot be known stops the installer before PATH is filtered (exit 1, said)",
           rc == 1 and LF_CWD_MESSAGE in out and "PATH=" not in out, "rc %s: %s" % (rc, out[-300:]))
    for name, planted, stub, seen in (
            ("install.ps1: a planted filter without the local-spelling comparison keeps an entry whose local spelling is inside the current folder (the case sees it)",
             text.replace(LF_FILTER_LINE, "", 1), LF_STUB_ENTRIES, lambda out: os.path.join(tmp, "lf-alias") in (kept(out) or "")),
            ("install.ps1: a planted filter that keeps an entry whose local spelling cannot be known keeps it (the case sees it)",
             text.replace(LF_NULL_LINE, "", 1), LF_STUB_ENTRIES, lambda out: os.path.join(tmp, "lf-unknown") in (kept(out) or "")),
            ("install.ps1: a planted installer that does not stop on a current folder whose local spelling cannot be known goes on to filter PATH (the case sees it)",
             LF_CWD_ABORT.sub("\n", text, count=1), LF_STUB_CWD_UNKNOWN, lambda out: "PATH=" in out)):
        if planted == text:
            expect(name, False, "the line the plant takes out is not in install.ps1")
            continue
        rc, out = path_block_run(pw, planted, cwd, entries, local_real=stub)
        expect(name, seen(out), "rc %s: %s" % (rc, out[-300:]))
    # the filter on Windows paths (win_block_run): every comparison of the local spelling, Get-LocalReal's own rewrite-and-resolve step included, each with a plant
    every = ";".join(("\\\\127.0.0.1\\C$\\P\\sub", "\\\\?\\C:\\P\\sub", "\\\\?\\UNC\\localhost\\C$\\P\\sub", "Z:\\sub", "\\\\host\\sdrp\\sub", "C:\\Q"))
    for name, cwd_w, entries_w in (
            ("install.ps1: on Windows paths (run here with the platform parts written out), from the current folder C:\\P every other spelling of C:\\P\\sub is dropped (an administrative share by address, \\\\?\\, \\\\?\\UNC\\, a mapped drive, a share of this computer by name) and C:\\Q is kept", "C:\\P", every),
            ("install.ps1: on Windows paths, from the current folder \\\\localhost\\C$\\P the entry C:\\P\\sub is dropped (the current folder's own local spelling, from Get-LocalReal) and C:\\Q is kept", "\\\\localhost\\C$\\P", "C:\\P\\sub;C:\\Q"),
            ("install.ps1: on Windows paths, from the current folder \\\\localhost\\C$\\P the entry Z:\\sub (Z: mapped to \\\\localhost\\C$\\P) is dropped by comparing the two local spellings, and C:\\Q is kept", "\\\\localhost\\C$\\P", "Z:\\sub;C:\\Q")):
        rc, left = win_block_run(pw, text, cwd_w, entries_w)
        expect(name, rc == 0 and left == "C:\\Q", "rc %s PATH %r" % (rc, left))
    # a link spelling whose target is written another way: C:\\link resolves to \\\\localhost\\C$\\P\\sub, so only the local form of the RESOLVED path is inside C:\\P
    link_unc = {"C:\\link": "\\\\localhost\\C$\\P\\sub"}
    rc, left = win_block_run(pw, text, "C:\\P", "C:\\link;C:\\Q", links=link_unc)
    expect("install.ps1: on Windows paths, from the current folder C:\\P an entry C:\\link that resolves to \\\\localhost\\C$\\P\\sub is dropped (the local form of the resolved path is compared too) and C:\\Q is kept",
           rc == 0 and left == "C:\\Q", "rc %s PATH %r" % (rc, left))
    name = "install.ps1: a planted Get-LocalReal that looks only at the entry as written keeps C:\\link, a link to \\\\localhost\\C$\\P\\sub, from C:\\P (the case sees it)"
    if text.count(LF_BOTH_INPUTS) != 1:
        expect(name, False, "the anchor is in install.ps1 %d times (the plant needs it once)" % text.count(LF_BOTH_INPUTS))
    else:
        rc, left = win_block_run(pw, text.replace(LF_BOTH_INPUTS, "foreach ($q in @($p)) {", 1), "C:\\P", "C:\\link;C:\\Q", links=link_unc)
        expect(name, rc == 0 and left == "C:\\link;C:\\Q", "rc %s PATH %r" % (rc, left))
    for name, old, new, cwd_w, entries_w in (
            ("install.ps1: a planted Get-LocalReal without its rewrite-and-resolve step keeps C:\\P\\sub from the current folder \\\\localhost\\C$\\P (the case sees it)", LF_CORE_LINE, "", "\\\\localhost\\C$\\P", "C:\\P\\sub;C:\\Q"),
            ("install.ps1: a planted filter that does not compare the entry's local spelling with the current folder's keeps Z:\\sub from \\\\localhost\\C$\\P (the case sees it)", LF_THIRD_TEST, "(Test-Within $r $cwdLocal))", "\\\\localhost\\C$\\P", "Z:\\sub;C:\\Q")):
        if text.count(old) != 1:
            expect(name, False, "the anchor %r is in install.ps1 %d times (the plant needs it once)" % (old.strip()[:60], text.count(old)))
            continue
        rc, left = win_block_run(pw, text.replace(old, new, 1), cwd_w, entries_w)
        expect(name, rc == 0 and left is not None and left != "C:\\Q" and left.split(";")[0] == entries_w.split(";")[0], "rc %s PATH %r" % (rc, left))
    # on POSIX the real Get-LocalReal gives no other spelling: the current folder and every entry are compared by Get-Real alone, as before
    fn = re.search(r"function Get-Real \{.*?\n\}\n", text, re.S).group(0)
    folders = [os.path.join(tmp, "lf-posix-a"), os.path.join(tmp, "lf-posix-b")]
    for f in folders:
        os.makedirs(f)
    script = fn + local_form_prelude(text) + "".join("'LR' + \"`t\" + [string]($null -eq (Get-LocalReal %s (Get-Real %s))) + \"`t\" + [string](Get-LocalReal %s (Get-Real %s))\n" % ((ps_lit(f),) * 4) for f in folders)
    r = run_group([pw, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True, timeout=STEP_INSTALL, cwd=tmp)
    lines = [ln for ln in r.stdout.splitlines() if ln.startswith("LR\t")]
    expect("install.ps1: on POSIX Get-LocalReal gives no other spelling, so the current folder and every PATH entry are compared as before",
           lines == ["LR\tFalse\t"] * 2, "got %r\n%s" % (lines, (r.stdout + r.stderr)[-300:]))


# The one line of install.ps1 that skips a Python candidate found in WindowsApps (#45); a planted installer without it runs the candidate.
PY_WINDOWSAPPS_SKIP = "            if ($pyApp -and ([string]$pyApp.Source -match '[\\\\/]WindowsApps[\\\\/]')) { $pySkipped = $true; continue }\n"


def windowsapps_cases(cmd_for, installer, tmp, base):
    """install.ps1 (#45): a Python candidate that Get-Command finds in a folder named WindowsApps (where the Microsoft Store's alias lives) is never run; the warning names
    it when no other Python passes, and a python elsewhere is still found. The WindowsApps stubs write a marker outside the sentinel folder and exit 0 (a pass, if run)."""
    text = open(installer, encoding="utf-8").read()
    ext = os.path.splitext(installer)[1]

    def scene(tag, names, keep_python, plant=False):
        env, _s = scenario_env("wa-" + tag, shell="ps1")
        stubs = env["PATH"].split(os.pathsep)[0]
        for name in ("python3",) + (() if keep_python else ("python",)):
            os.remove(os.path.join(stubs, name))
        apps = os.path.join(tmp, "ps1-wa-%s" % tag, "WindowsApps")
        os.makedirs(apps)
        marker = os.path.join(tmp, "ps1-wa-%s-windowsapps-marker" % tag)
        for name in names:
            write_stub(os.path.join(apps, name), 'echo "$0 $*" >> "%s"\nexit 0\n' % marker)
        env["PATH"] = os.pathsep.join([apps, env["PATH"]])
        proj = os.path.join(tmp, "ps1-wa-%s-proj" % tag)
        os.makedirs(proj)
        path = mutant(tmp, "ps1-wa-%s%s" % (tag, ext), text, PY_WINDOWSAPPS_SKIP, "") if plant else installer
        r = run(cmd_for(path), proj, base, extra_env=env, record=not plant)
        return r, os.path.exists(marker)
    r, ran = scene("only", ("python3", "python"), keep_python=False)
    expect("install.ps1: a python3 found in WindowsApps is never run, and with no other Python the warning names WindowsApps",
           not ran and r.returncode == 0 and "WARNING python3: not found or older than 3.11" in r.stdout and "WindowsApps" in r.stdout, (r.stdout + r.stderr)[-500:])
    r, ran = scene("elsewhere", ("python3",), keep_python=True)
    expect("install.ps1: a python3 in WindowsApps is skipped and a python elsewhere is still found (the next step prints python)",
           not ran and r.returncode == 0 and re.search(r"^       python '", r.stdout, re.M) is not None, (r.stdout + r.stderr)[-500:])
    name = "install.ps1: a planted installer without the WindowsApps skip runs the python3 there (the case sees it)"
    if text.count(PY_WINDOWSAPPS_SKIP) != 1:  # the line the plant takes out is not there once: said, never an exception that ends the suite
        expect(name, False, "the skip line is in install.ps1 %d times (the plant needs it once)" % text.count(PY_WINDOWSAPPS_SKIP))
        return
    r, ran = scene("plant", ("python3", "python"), keep_python=False, plant=True)
    expect(name, ran, (r.stdout + r.stderr)[-300:])


# install.ps1's pattern for SDR_ARCHIVE_BASE before item 4 (5.1.0): no drive letter, so a Windows file:/// address was refused.
OLD_ARCHIVE_BASE_PATTERN = r"'^(https|file)://[0-9A-Za-z._/-]{1,300}\z'"
ARCHIVE_BASE_PATTERN = r"'^(?:(?:https|file)://[0-9A-Za-z._/-]{1,300}|file:///[A-Za-z]:/[0-9A-Za-z._/-]{0,300})\z'"
ARCHIVE_BASE_REFUSED = "is not an https:// or file:// address"


def archive_base_cases(cmd_for, installer, tmp):
    """install.ps1 (item 4): SDR_ARCHIVE_BASE may be a Windows file:/// address with a drive letter (file:///C:/x); a backslash, a second colon and a drive letter after
    https:// are still refused. Each run calls the installer directly with the environment's SDR_ARCHIVE_BASE (run() would overwrite it); on Linux the accepted address
    names no folder, so the installer goes on and fails at the download."""
    text = open(installer, encoding="utf-8").read()
    ext = os.path.splitext(installer)[1]

    def attempt(tag, value, path=installer):
        env, sent = scenario_env("ab-" + tag, shell="ps1")
        env["SDR_ARCHIVE_BASE"] = value
        proj = os.path.join(tmp, "ps1-ab-%s" % tag)
        os.makedirs(proj)
        r = run_group(cmd_for(path), cwd=proj, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="surrogateescape", start_new_session=True, timeout=STEP_INSTALL)
        return r, programs_run(sent), os.path.exists(os.path.join(proj, ".claude"))
    r, ran, wrote = attempt("drive", "file:///C:/x")
    expect("install.ps1: SDR_ARCHIVE_BASE=file:///C:/x passes the pattern (a drive letter, file:// only): the installer goes on and fails only at the download",
           r.returncode == 1 and ARCHIVE_BASE_REFUSED not in r.stdout + r.stderr and "Failed to download" in r.stdout + r.stderr and not ran and not wrote, "rc %s ran %s\n%s" % (r.returncode, ran, (r.stdout + r.stderr)[-400:]))
    bad = []
    for n, value in enumerate(("file:///C:\\x", "file:///C::/x", "https://C:/x")):
        r, ran, wrote = attempt("bad%d" % n, value)
        if not (r.returncode == 1 and ARCHIVE_BASE_REFUSED in r.stdout + r.stderr and not ran and not wrote):
            bad.append("%s: rc %s ran %s %s" % (value, r.returncode, ran, (r.stdout + r.stderr)[-200:]))
    expect("install.ps1: SDR_ARCHIVE_BASE=file:///C:\\x, file:///C::/x and https://C:/x are refused by the pattern (exit 1, said)", not bad, "\n".join(bad))
    name = "install.ps1: a planted installer with the old pattern refuses file:///C:/x (the case sees it)"
    if text.count(ARCHIVE_BASE_PATTERN) != 1:  # the pattern the plant replaces is not there once: said, never an exception that ends the suite
        expect(name, False, "the pattern is in install.ps1 %d times (the plant needs it once)" % text.count(ARCHIVE_BASE_PATTERN))
        return
    planted = mutant(tmp, "ps1-ab-old%s" % ext, text, ARCHIVE_BASE_PATTERN, OLD_ARCHIVE_BASE_PATTERN)
    r, _ran, _wrote = attempt("plant", "file:///C:/x", planted)
    expect(name, r.returncode == 1 and ARCHIVE_BASE_REFUSED in r.stdout + r.stderr, (r.stdout + r.stderr)[-300:])


# A Windows run from a UNC share: a location written with its provider (Microsoft.PowerShell.Core\FileSystem::<path>, what Set-Location to a UNC share gives on Windows). The wrapper moves
# there and runs the installer; the two lines that measure a copy by Resolve-Path's file system path (a provider-qualified .Path is longer than FullName) are planted back to .Path.
PQ_PREFIX = "Microsoft.PowerShell.Core\\FileSystem::"
PQ_WRAPPER = "param($loc, $inst)\nSet-Location -LiteralPath $loc\n& $inst @args\nexit $LASTEXITCODE\n"
PQ_LOCAL_CHANGES_LINE = "    $base = (Resolve-Path -LiteralPath $Installed).ProviderPath.TrimEnd('\\', '/')\n"
PQ_LISTING_LINE = "    $destBase = (Resolve-Path -LiteralPath $Dest).ProviderPath.TrimEnd('\\', '/')\n"
PQ_DEST_PLANT = ("$Dest = Join-Path $herePath", "$Dest = Join-Path (Get-Location).Path")
PQ_ROOT_PLANT = ("(Get-Lit $herePath))", "(Get-Lit (Get-Location).Path))")


def provider_location_cases(cmd_for, installer, tmp, base, old_tree, new_v):
    """install.ps1 (a Windows run from a UNC share): from a provider-qualified location the destination, the installed-file list, -Check, -Force and the printed preflight use the file system
    path. End to end through a wrapper that does Set-Location there (the pwsh process starts in an empty folder of its own, which must stay empty: on Linux a destination
    built from the location's .Path is a RELATIVE path under it), and Get-LocalChanges and the Installed: listing extracted and given a provider-qualified copy."""
    text = open(installer, encoding="utf-8").read()
    ext = os.path.splitext(installer)[1]
    wrapper = os.path.join(tmp, "ps1-pq-wrap.ps1")
    with open(wrapper, "w", encoding="utf-8") as fh:
        fh.write(PQ_WRAPPER)

    def go(tag, proj, path, flags=(), record=True):
        pcwd = os.path.join(tmp, "ps1-pq-%s-cwd" % tag)
        os.makedirs(pcwd)
        r = run(cmd_for(wrapper) + [PQ_PREFIX + proj, path] + list(flags), pcwd, base, record=record)
        return r, os.listdir(pcwd)

    def roots(r):
        return [ln for ln in r.stdout.split("\n") if " preflight --root " in ln]

    proj = os.path.join(tmp, "ps1-pq-fresh-proj")
    os.makedirs(proj)
    r, left = go("fresh", proj, installer)
    listing = r.stdout.split("Installed:", 1)[1].split("Prerequisites", 1)[0] if "Installed:" in r.stdout else ""
    lines = roots(r)
    expect("install.ps1: from a provider-qualified location (Microsoft.PowerShell.Core\\FileSystem::<proj>, what Set-Location to a UNC share gives on Windows) a fresh install writes into the project, lists the installed files, prints the prerequisites report and a preflight --root that is the file system path, and writes nothing in the process's own folder",
           r.returncode == 0 and os.path.isfile(os.path.join(proj, ".claude", "skills", "spec-driven-roadmap", "SKILL.md")) and "\n  SKILL.md\n" in listing and "Prerequisites for Spec Kit" in r.stdout
           and len(lines) == 1 and lines[0].rstrip().endswith("--root " + ps_lit(proj)) and "FileSystem::" not in lines[0] and left == [],
           "rc %s, process folder %s, root lines %s\n%s" % (r.returncode, left, lines, (r.stdout + r.stderr)[-600:]))
    cproj = os.path.join(tmp, "ps1-pq-check-proj")
    os.makedirs(cproj)
    dest = installed_copy(cproj, old_tree, patch=True)
    before = digest(dest)
    r, left = go("check", cproj, installer, ["-Check"])
    expect("install.ps1: from a provider-qualified location, -Check on an installed copy with local changes lists them and changes nothing",
           r.returncode == 0 and re.search(r"modified scripts/plan-pipeline\.py", r.stdout) is not None and re.search(r"added\s+scripts/extra-local\.py", r.stdout) is not None
           and "nothing was changed" in r.stdout and digest(dest) == before and left == [], "rc %s, process folder %s\n%s" % (r.returncode, left, (r.stdout + r.stderr)[-600:]))
    r, left = go("force", cproj, installer, ["-Force"])
    expect("install.ps1: from a provider-qualified location, -Force on an installed copy with local changes lists what it replaces, then installs the current version",
           r.returncode == 0 and "REPLACES them" in r.stdout and "v%s installed" % new_v in r.stdout and not os.path.exists(os.path.join(dest, "scripts", "extra-local.py")) and left == [],
           "rc %s, process folder %s\n%s" % (r.returncode, left, (r.stdout + r.stderr)[-600:]))
    # the end-to-end plants (the destination one is a Linux fact: on Windows that plant installs into the project without throwing, since Get-LocalChanges and the listing measure by ProviderPath, so this case would not see it there; this suite does not run there)
    for tag, name, (old, new) in (("dest", "install.ps1: a planted installer that builds the destination from the location's PowerShell path (.Path) does not install into the project from a provider-qualified location (the case sees it)", PQ_DEST_PLANT),
                                  ("root", "install.ps1: a planted installer that prints the location's PowerShell path after preflight --root prints the provider-qualified text from a provider-qualified location (the case sees it)", PQ_ROOT_PLANT)):
        if text.count(old) != 1:  # the anchor is not there once: said, never an exception that ends the suite
            expect(name, False, "the anchor %r is in install.ps1 %d times (the plant needs it once)" % (old, text.count(old)))
            continue
        pproj = os.path.join(tmp, "ps1-pq-plant-%s-proj" % tag)
        os.makedirs(pproj)
        r, left = go("plant-" + tag, pproj, mutant(tmp, "ps1-pq-plant-%s%s" % (tag, ext), text, old, new), record=False)
        if tag == "dest":
            caught = not os.path.isfile(os.path.join(pproj, ".claude", "skills", "spec-driven-roadmap", "SKILL.md")) or left != []
        else:
            caught = any("FileSystem::" in ln for ln in roots(r))
        expect(name, caught, "rc %s, process folder %s, root lines %s\n%s" % (r.returncode, left, roots(r), (r.stdout + r.stderr)[-400:]))
    # the extracts: Get-LocalChanges and the Installed: listing, each given a provider-qualified copy, then the same with its one line put back to .Path
    pw = shutil.which("pwsh") or shutil.which("powershell")
    if not pw:
        return
    xproj = os.path.join(tmp, "ps1-pq-extract-proj")
    os.makedirs(xproj)
    xdest = installed_copy(xproj, old_tree, patch=True)

    def extract(tag, src, which):
        fns = [re.search(r"^function Get-Shown .*\n", src, re.M)] + [re.search(r"function %s \{.*?\n\}\n" % n, src, re.S) for n in ("Get-LocalChangesIn", "Get-LocalChanges")]
        blk = re.search(r"\n(    \$destBase = [^\n]*\n    foreach [^\n]*\n[^\n]*\n    \}\n)", src)
        if not all(fns) or not blk:
            return "NOT EXTRACTED: a function or the listing block is not in install.ps1"
        script = "$ErrorActionPreference = 'Stop'\n" + "".join(m.group(0) for m in fns)
        if which == "changes":
            script += "try { Get-LocalChanges %s %s } catch { 'THROW ' + $_.Exception.Message }\n" % (ps_lit(PQ_PREFIX + xdest), ps_lit(old_tree))
        else:
            script += "$Dest = %s\ntry {\n%s} catch { 'THROW ' + $_.Exception.Message }\n" % (ps_lit(PQ_PREFIX + xdest), blk.group(1))
        xcwd = os.path.join(tmp, "ps1-pq-x-%s-cwd" % tag)
        os.makedirs(xcwd)
        r = run_group([pw, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True, timeout=STEP_INSTALL, cwd=xcwd)
        return r.stdout + r.stderr
    for which, line, name, plant_name in (
            ("changes", PQ_LOCAL_CHANGES_LINE, "install.ps1: Get-LocalChanges given a provider-qualified installed copy (what Resolve-Path's .Path gives for a UNC folder on Windows) names each local change by its path inside the copy",
             "install.ps1: a planted Get-LocalChanges that measures the copy by Resolve-Path's .Path throws on a provider-qualified copy (the case sees it)"),
            ("listing", PQ_LISTING_LINE, "install.ps1: the Installed: listing given a provider-qualified destination names each file by its path inside the copy",
             "install.ps1: a planted Installed: listing that measures the destination by Resolve-Path's .Path throws on a provider-qualified destination (the case sees it)")):
        out = extract(which, text, which)
        if which == "changes":
            ok = "modified scripts/plan-pipeline.py" in out and re.search(r"added\s+scripts/extra-local\.py", out) is not None and "THROW" not in out
        else:
            ok = re.search(r"^  SKILL\.md$", out, re.M) is not None and re.search(r"^  scripts/plan-pipeline\.py$", out, re.M) is not None and "THROW" not in out
        expect(name, ok, out[-600:])
        if text.count(line) != 1:
            expect(plant_name, False, "the line %r is in install.ps1 %d times (the plant needs it once)" % (line.strip(), text.count(line)))
            continue
        out = extract(which + "-plant", text.replace(line, line.replace(".ProviderPath.", ".Path."), 1), which)
        expect(plant_name, "THROW" in out and "startIndex" in out, out[-600:])


def path_link_above_cases(cmd_for, installer, tmp, base):
    """install.ps1 (#42): a PATH entry that reaches the current folder through a link ABOVE its last part (<link-to-cwd>/sub) is dropped, and so is <elsewhere>/<link>/..
    whose link points inside the current folder. PowerShell's command search tests a program's existence on the entry with `..` collapsed as text (<elsewhere>/python3, which
    this case creates so the test passes) and then starts <entry>/python3, which the kernel resolves physically: the python3 of the current folder's subfolder."""
    text = open(installer, encoding="utf-8").read()
    ext = os.path.splitext(installer)[1]

    def scene(tag, plant=None):
        proj = os.path.join(tmp, "ps1-above-%s" % tag)
        os.makedirs(os.path.join(proj, "sub"))
        marker = os.path.join(tmp, "ps1-above-%s-marker" % tag)
        env, _s = scenario_env("above" + tag, specify=False, uv=False, py="none", shell="ps1")
        if tag.startswith("bs"):
            elsewhere = os.path.join(tmp, "ps1-above-%s-elsewhere" % tag)
            os.makedirs(os.path.join(elsewhere, "p", "q"))                                  # p/q: the folder Join-Path would turn p\q into
            os.symlink(proj, os.path.join(elsewhere, "p\\q"))                             # p\q: one name, a link to the current folder
            entry, holder = os.path.join(elsewhere, "p\\q"), proj
        elif tag.startswith("sub"):
            link = os.path.join(tmp, "ps1-above-%s-link" % tag)
            os.symlink(proj, link)
            entry, holder = os.path.join(link, "sub"), os.path.join(proj, "sub")
        else:
            os.makedirs(os.path.join(proj, "sub", "inner"))
            elsewhere = os.path.join(tmp, "ps1-above-%s-elsewhere" % tag)
            os.makedirs(elsewhere)
            os.symlink(os.path.join(proj, "sub", "inner"), os.path.join(elsewhere, "L"))
            write_stub(os.path.join(elsewhere, "python3"), 'echo ran >> "%s-lexical"\nexit 0\n' % marker)  # the existence test's answer; never started
            entry, holder = os.path.join(elsewhere, "L", ".."), os.path.join(proj, "sub")
        for prog in ("python3", "uv"):
            write_stub(os.path.join(holder, prog), 'echo ran >> "%s"\nexit 0\n' % marker)
        env["PATH"] = os.pathsep.join([entry, env["PATH"]])
        path = installer if plant is None else mutant(tmp, "ps1-above-%s%s" % (tag, ext), text, *plant)
        r = run(cmd_for(path), proj, base, extra_env=env, record=plant is None)
        return r, os.path.exists(marker) or os.path.exists(marker + "-lexical")
    r, ran = scene("sub")
    expect("install.ps1: a PATH entry that reaches a subfolder of the current folder through a link above it (<link-to-cwd>/sub) is dropped: its python3 never runs",
           not ran and r.returncode == 0 and "WARNING python3: not found" in r.stdout, (r.stdout + r.stderr)[-300:])
    old = re.search(r"function Get-Real \{.*?\n\}\n", text, re.S).group(0)
    r, ran = scene("subplant", plant=(old, OLD_GET_REAL))
    expect("install.ps1: a planted installer whose Get-Real resolves only the last part runs the python3 of <link-to-cwd>/sub (the case sees it)", ran, (r.stdout + r.stderr)[-300:])
    r, ran = scene("dotdot")
    expect("install.ps1: a PATH entry <link>/.. whose link points inside the current folder is dropped: its python3 never runs",
           not ran and r.returncode == 0 and "WARNING python3: not found" in r.stdout, (r.stdout + r.stderr)[-300:])
    r, ran = scene("dotdotplant", plant=(old, OLD_GET_REAL))
    expect("install.ps1: a planted installer whose Get-Real collapses .. as text runs the python3 of <link>/.. (the case sees it)", ran, (r.stdout + r.stderr)[-300:])
    r, ran = scene("bs")
    expect("install.ps1: a PATH entry whose name holds a backslash (<elsewhere>/p\\q, a link to the current folder beside a folder p/q) is dropped: its python3 never runs",
           not ran and r.returncode == 0 and "WARNING python3: not found" in r.stdout, (r.stdout + r.stderr)[-300:])
    name = "install.ps1: a planted installer whose Get-Real lets a backslash through (Join-Path reads p\\q as p/q) runs the python3 of <elsewhere>/p\\q (the case sees it)"
    if text.count(GET_REAL_BACKSLASH) != 1:
        expect(name, False, "the backslash line is in install.ps1 %d times (the plant needs it once)" % text.count(GET_REAL_BACKSLASH))
        return
    r, ran = scene("bsplant", plant=(GET_REAL_BACKSLASH, ""))
    expect(name, ran, (r.stdout + r.stderr)[-300:])




SCRATCH_PREFIX = "check-installers-"


def make_scratch():
    """This run's one private scratch folder: unique, mode 0700, from tempfile.mkdtemp. Several runs of this suite go on at the same time on one machine (other lanes, refuters), so
    no folder of it has a fixed or predictable name, and nothing is ever removed by a pattern: only by the exact path this run created."""
    return tempfile.mkdtemp(prefix=SCRATCH_PREFIX)


def remove_scratch(path):
    """Removes the folder make_scratch returned, by that exact path (never a glob, never a prefix: as root a pattern could delete another run's files)."""
    if os.path.basename(path).startswith(SCRATCH_PREFIX) and os.path.isdir(path):
        shutil.rmtree(path, ignore_errors=True)


def isolation_cases():
    """Two runs at once must not touch each other: unique private scratch folders made concurrently, a removal that leaves a sibling of the same prefix alone, and no literal path
    under the shared temporary folder anywhere in this file's code. The planted removal-by-prefix runs only inside a private parent folder this case made, never in a shared one."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=8) as pool:
        made = list(pool.map(lambda _i: make_scratch(), range(16)))
    parent = tempfile.mkdtemp(prefix="isolation-parent-")
    try:
        modes = {os.stat(m).st_mode & 0o777 for m in made}
        expect("16 scratch folders made at the same time are 16 different folders, each private (0700)", len(set(made)) == 16 and modes == {0o700}, "%d distinct, modes %s" % (len(set(made)), sorted(oct(x) for x in modes)))
        remove_scratch(made[0])
        expect("removing one scratch folder leaves its siblings of the same prefix alone (it removes by the exact path it created)", not os.path.exists(made[0]) and all(os.path.isdir(m) for m in made[1:]))
        src = open(os.path.abspath(__file__), encoding="utf-8").read()
        fixed = [ln.strip()[:90] for ln in src.split("\n") if not ln.strip().startswith("#") and re.search(r"[\"']/" + "tmp" + r"(?:/|[\"'])", ln)]
        patterns = [ln.strip()[:90] for ln in src.split("\n") if not ln.strip().startswith("#") and re.search("gl" + "ob" + r"\.glob|fn" + "match|os" + r"\.listdir\(temp" + "file", ln)]
        expect("no literal path under the shared temporary folder and no removal by pattern anywhere in this suite's code", not fixed and not patterns, "fixed: %s; patterns: %s" % (fixed, patterns))
        # the plants, inside a private parent: a removal by prefix takes the siblings with it (what the removal case would see), and a fixed name is what the scan looks for
        sibs = [os.path.join(parent, SCRATCH_PREFIX + n) for n in ("a", "b", "c")]
        for d in sibs:
            os.makedirs(d)
        for name in sorted(os.listdir(parent)):  # a planted remover: by prefix, in this parent only
            if name.startswith(SCRATCH_PREFIX):
                shutil.rmtree(os.path.join(parent, name))
        expect("a planted removal by prefix deletes the siblings (the removal case would see it)", not any(os.path.isdir(d) for d in sibs))
        expect("a planted fixed scratch path is found by the scan (the case sees it)", re.search(r"[\"']/" + "tmp" + r"(?:/|[\"'])", 'x = "/' + 'tmp/check-installers"') is not None)
    finally:
        for m in made:
            remove_scratch(m)
        shutil.rmtree(parent, ignore_errors=True)


class _Terminated(BaseException):
    """Raised by the handler `_exit_on_signals` installs: not an Exception, so it unwinds through every `finally` (the suite's own, which removes the scratch folder, among them)."""

    def __init__(self, signum):
        BaseException.__init__(self, signum)
        self.signum = signum


def _exit_on_signals():
    """One-shot handlers for SIGTERM and SIGHUP that raise _Terminated; returns the function that restores the old ones. Local on purpose (this file imports no shared library):
    the same form as scripts/check-consistency.py. SIGKILL is NOT covered and cannot be: no process handles it, so a killed run leaves its scratch folder behind."""
    import signal
    previous = {}

    def restore():
        while previous:
            sig, old = previous.popitem()
            signal.signal(sig, old)

    def handler(signum, _frame):
        restore()
        raise _Terminated(signum)
    for sig in (signal.SIGTERM, getattr(signal, "SIGHUP", None)):
        if sig is not None:
            previous[sig] = signal.signal(sig, handler)
    return restore


HOLD_FLAG = "--hold-for-signal"  # the suite started as the child of self_signal_cases: `check-installers.py --hold-for-signal <marker file>`
HOLD_CODE = "import sys, threading\nthreading.Event().wait(float(sys.argv[1]))"  # blocks on an event; the argument is only its bound, so a leaked one ends by itself


def hold_for_signal(tmp, marker):
    """The child side of self_signal_cases, called INSIDE the suite's own `try` (so the `finally` that a signal must reach is the real one). It runs no case: with the scratch
    folder made, it starts one process of its own (registered for the sweep of that `finally`, as every installer a case starts is), writes that pid and the scratch path to
    the marker, and blocks until the signal comes. It can never be a pass: when no signal comes within the bound it returns 1 and says so, so nobody gets a green run of
    the suite out of this flag."""
    import threading
    held = popen_group([sys.executable, "-c", HOLD_CODE, PAUSE_BOUND], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with open(marker + ".part", "w", encoding="utf-8") as fh:
        fh.write("%d\n%s\n" % (held.pid, tmp))
    os.replace(marker + ".part", marker)
    threading.Event().wait(STEP_PAUSE)
    print("check-installers: %s was given and no signal came within %d s: this is not a run of the suite" % (HOLD_FLAG, STEP_PAUSE), file=sys.stderr)
    return 1


def self_signal_cases(tmp):
    """SIGTERM and SIGHUP sent to the suite itself: its scratch folder is removed (by its own handler and `finally`), nothing it started is left, the exit status is 128 + the signal.
    The suite's own entry is started as a child with a private TMPDIR inside this run's scratch and HOLD_FLAG, which makes it stop inside its `try` and wait (see hold_for_signal):
    cheap, and no recursion, because a child that holds never reaches this case. This case signals ONLY the pid it started (never a group) and removes nothing itself: the child's
    handler does the removing, and that is what is judged. SIGKILL is not covered: nothing in the process can handle it."""
    import signal
    for signame, sig in (("SIGTERM", signal.SIGTERM), ("SIGHUP", signal.SIGHUP)):
        case = os.path.join(tmp, "self-signal-" + signame)
        private = os.path.join(case, "tmp")
        os.makedirs(private)
        marker = os.path.join(case, "held")
        scratches = lambda: sorted(n for n in os.listdir(private) if n.startswith(SCRATCH_PREFIX))
        # registered (popen_group) only so that the suite's own sweep ends it if this run is itself interrupted here; the case uses the pid alone
        c = popen_group([sys.executable, "-B", os.path.abspath(__file__), HOLD_FLAG, marker], cwd=case, env=dict(os.environ, TMPDIR=private),
                        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        reached = wait_marker(marker)
        pid, scratch = (open(marker, encoding="utf-8").read().split("\n") + ["", ""])[:2] if reached else ("", "")
        pid = int(pid) if pid.isdigit() else None
        before = scratches()
        expect("check-installers.py: the suite started with a private TMPDIR made its one scratch folder there and holds, with a process of its own running (before %s)" % signame,
               reached and pid is not None and BOUNDED.alive(pid) and before == [os.path.basename(scratch)] and os.path.dirname(scratch) == private and c.poll() is None,
               "marker %s pid %s folders %s scratch %s exit %s" % (reached, pid, before, scratch, c.poll()))
        if c.poll() is None:
            os.kill(c.pid, sig if reached else signal.SIGKILL)  # exactly the pid this case started; a child that never reached its hold is only ended
        try:
            out, err = c.communicate(timeout=STEP_INSTALL)
        except subprocess.TimeoutExpired:
            c.kill()  # the same pid, nothing else
            out, err = c.communicate()
            _timed_out("check-installers.py: the suite signalled with %s" % signame, STEP_INSTALL)
        left = scratches()
        expect("check-installers.py: %s while the suite runs: its scratch folder is removed by its own handler, no process it started is left, the exit status is %d" % (signame, 128 + sig),
               reached and not left and c.returncode == 128 + sig and pid is not None and not BOUNDED.alive(pid),
               "left %s rc %s process %s alive %s\n%s" % (left, c.returncode, pid, pid is not None and BOUNDED.alive(pid), (out + err)[-300:]))
    print("  --   SIGKILL is NOT covered: no process can handle it, so a run that is killed leaves its %s* folder behind (remove that one by its exact path)." % SCRATCH_PREFIX)


def main(argv=()):
    """The suite, with SIGTERM and SIGHUP handled BEFORE its scratch folder exists: the signal unwinds through the `finally` of `suite` (the sweep, then the removal of the scratch
    folder by its exact path) and the exit status is 128 + the signal number."""
    restore = _exit_on_signals()
    try:
        return suite(argv[1] if len(argv) == 2 and argv[0] == HOLD_FLAG else None)
    except _Terminated as sig:
        print("check-installers: ended by signal %d (the scratch folder, when one was made, was removed)" % sig.signum, file=sys.stderr)
        return 128 + sig.signum
    finally:
        restore()


def suite(hold=None):
    sys.stdout.reconfigure(errors="backslashreplace")  # a case that shows output holding a stray byte must print it, not die on it
    if not SUITE:
        SUITE.append(vocab_suite())
        if SUITE[0].state == "broken":
            print("check-installers: cannot judge: the local vocabulary could not be judged: %s" % SUITE[0].why, file=sys.stderr)
            return 2
        if SUITE[0].vocab is not None:
            RUNNER.append(SUITE[0].vocab.components["k19"])
    tmp = make_scratch()
    STATE["tmp"] = tmp
    try:
        if hold is not None:  # the child of self_signal_cases: it holds here and runs no case (that one least of all: it would start itself again)
            return hold_for_signal(tmp, hold)
        base = os.path.join(tmp, "archives")
        new_v = current_version()
        new_tree, old_tree = os.path.join(tmp, "new"), os.path.join(tmp, "old")
        build_tree(new_tree, new_v, old=False)
        build_tree(old_tree, OLD, old=True)
        archive(new_tree, base, "heads", "main", "Spec-Driven-Roadmap-main")
        archive(old_tree, base, "tags", "v" + OLD, "Spec-Driven-Roadmap-" + OLD)
        sh = ["bash", os.path.join(ROOT, "install.sh")]
        isolation_cases()
        self_signal_cases(tmp)

        print("install.sh")
        proj = os.path.join(tmp, "p1"); os.makedirs(proj)
        dest = installed_copy(proj, old_tree)
        before = digest(dest)
        r = run(sh + ["--check"], proj, base)
        expect("--check on a copy that is the release it claims to be says nothing local is lost",
               r.returncode == 0 and "unchanged" in r.stdout and "nothing was changed" in r.stdout and "installed: %s" % OLD in r.stdout and "available: %s" % new_v in r.stdout, r.stdout + r.stderr)
        expect("--check writes nothing", digest(dest) == before)

        proj = os.path.join(tmp, "p2"); os.makedirs(proj)
        dest = installed_copy(proj, old_tree, patch=True)
        before = digest(dest)
        r = run(sh + ["--check"], proj, base)
        expect("--check lists the modified file and the added one",
               r.returncode == 0 and re.search(r"modified scripts/plan-pipeline\.py", r.stdout) and re.search(r"added\s+scripts/extra-local\.py", r.stdout)
               and "2 file(s)" in r.stdout and "nothing was changed" in r.stdout, r.stdout + r.stderr)
        r_d = run(sh + ["--check", "--diff"], proj, base)
        expect("--check --diff shows what the patch changed, not only that it exists",
               r_d.returncode == 0 and "--- scripts/plan-pipeline.py (release v%s -> installed copy)" % OLD in r_d.stdout and
               "+# a fix this project needed before a release had it" in r_d.stdout, r_d.stdout + r_d.stderr)
        expect("and says 'installed ..., available ...' instead of 'installing' when it installs nothing",
               "installed %s, available %s" % (OLD, new_v) in r.stdout and "installing" not in r.stdout, r.stdout)
        expect("and does not list the files the project left alone", "SKILL.md" not in r.stdout.replace("installed: ", "") or "modified SKILL.md" not in r.stdout)
        expect("--check writes nothing, even over local changes", digest(dest) == before)
        r = run(sh, proj, base)
        expect("without --force, in a shell with no terminal, an existing install is refused and nothing changes",
               r.returncode == 1 and digest(dest) == before, r.stdout + r.stderr)
        r = run(sh + ["--force"], proj, base)
        expect("--force lists what it replaces, then installs the current version",
               r.returncode == 0 and "REPLACES them" in r.stdout and "modified scripts/plan-pipeline.py" in r.stdout and "v%s installed" % new_v in r.stdout, r.stdout + r.stderr)
        expect("the project's patch and its extra file are gone, the current files are in",
               not os.path.exists(os.path.join(dest, "scripts", "extra-local.py")) and
               filecmp.cmp(os.path.join(dest, "scripts", "plan-pipeline.py"), os.path.join(new_tree, "scripts", "plan-pipeline.py"), shallow=False))
        expect("references/upgrade-notes.md is part of what is installed", os.path.isfile(os.path.join(dest, "references", "upgrade-notes.md")))

        proj = os.path.join(tmp, "p3"); os.makedirs(proj)
        dest = installed_copy(proj, old_tree, version="9.9.9", patch=True)
        r = run(sh + ["--check"], proj, base)
        expect("a version with no archive is 'could not check', not an error and not 'unchanged'",
               r.returncode == 0 and "could not check" in r.stdout and "unchanged" not in r.stdout, r.stdout + r.stderr)
        r = run(sh + ["--force"], proj, base)
        expect("and a forced install still goes ahead", r.returncode == 0 and "v%s installed" % new_v in r.stdout, r.stdout + r.stderr)

        proj = os.path.join(tmp, "p4"); os.makedirs(proj)
        dest = installed_copy(proj, old_tree, version="")
        r = run(sh + ["--check"], proj, base)
        expect("a copy with no version line is 'could not check' too", r.returncode == 0 and "could not check" in r.stdout and "unchanged" not in r.stdout, r.stdout + r.stderr)

        proj = os.path.join(tmp, "p5"); os.makedirs(proj)
        r = run(sh + ["--check"], proj, base)
        expect("--check with nothing installed says so and installs nothing",
               r.returncode == 0 and "installed: none" in r.stdout and not os.path.exists(os.path.join(proj, ".claude")), r.stdout + r.stderr)
        r = run(sh, proj, base)
        r_fresh_out = r.stdout
        expect("a fresh install needs no check and no --force",
               r.returncode == 0 and "differ" not in r.stdout and "v%s installed" % new_v in r.stdout and os.path.isfile(os.path.join(proj, ".claude", "skills", "spec-driven-roadmap", "SKILL.md")), r.stdout + r.stderr)

        fresh_out = r_fresh_out
        fresh_name = "a fresh install prints a pointer to the seeder's preflight and none of the removed words"
        vocab = SUITE[0].need(fresh_name)
        if vocab is not None:
            old_words = load_residue(vocab).scan_lines("install.sh stdout", after_listing(fresh_out).split("\n"))
            expect(fresh_name, "preflight" in fresh_out and "speckit-seed.py" in fresh_out and not old_words, "removed words found on %d line(s)\n%s" % (len(old_words), fresh_out))
        proj = os.path.join(tmp, "p8"); os.makedirs(proj)
        r = run(sh, proj, base, scen={"uv": False})
        expect("the prerequisite report warns when uv is missing and the installer still exits 0",
               r.returncode == 0 and "WARNING uv: not found" in r.stdout and "v%s installed" % new_v in r.stdout and not r.ran, r.stdout + r.stderr)
        pointer_cases("", lambda path: ["bash", path], os.path.join(ROOT, "install.sh"), tmp, base, "sh", {
            "eval": (SH_ANCHOR, SH_ANCHOR + 'eval "uvx --from x"\n'),
            "bash -c": (SH_ANCHOR, SH_ANCHOR + 'bash -c "uvx --from x"\n'),
            "uv tool install": (SH_ANCHOR, SH_ANCHOR + 'uv tool install specify-cli\n'),
        }, r_fresh_out)
        seam_proj = os.path.join(tmp, "p5")
        seam_cwd = os.path.join(tmp, "elsewhere"); os.makedirs(seam_cwd)
        importers, fails = seam_failures(os.path.join(seam_proj, ".claude", "skills", "spec-driven-roadmap", "scripts"), seam_cwd)
        expect("every installed script that imports sdrlib starts from the installed copy",
               len(importers) > 0 and not fails, ("seam not found: no installed script carries the sdrlib bootstrap" if not importers else "\n".join(fails)))
        broken = os.path.join(tmp, "no-sdrlib"); os.makedirs(broken)
        for scr in required("SCRIPTS"):
            if scr != "sdrlib.py":
                shutil.copy(os.path.join(ROOT, "scripts", scr), broken)
        importers, fails = seam_failures(broken, seam_cwd)
        expect("a payload that lacks sdrlib.py makes the seam fail", len(importers) > 0 and len(fails) >= 1, "importers=%d failures=%d" % (len(importers), len(fails)))
        bad_base = os.path.join(tmp, "archives-no-sdrlib")
        bad_tree = os.path.join(tmp, "new-no-sdrlib")
        shutil.copytree(new_tree, bad_tree)
        os.remove(os.path.join(bad_tree, "scripts", "sdrlib.py"))
        archive(bad_tree, bad_base, "heads", "main", "Spec-Driven-Roadmap-main")
        bad_proj = os.path.join(tmp, "p9"); os.makedirs(bad_proj)
        r = run(sh, bad_proj, bad_base)
        expect("install.sh: an archive without sdrlib.py is refused before anything is written",
               r.returncode != 0 and "sdrlib.py" in r.stderr and not os.path.exists(os.path.join(bad_proj, ".claude")), r.stdout + r.stderr)

        proj = os.path.join(tmp, "p6"); os.makedirs(proj)
        dest = installed_copy(proj, old_tree)
        plant_edge_cases(dest)
        r = run(sh + ["--check", "--diff"], proj, base)
        edge_expectations("install.sh", r, "+DEF ")
        proj = os.path.join(tmp, "p7"); os.makedirs(proj)
        dest = installed_copy(proj, old_tree)
        with_bom(dest)
        r = run(sh + ["--check"], proj, base)
        expect("install.sh: a SKILL.md that starts with a byte-order mark still gives its version, and is listed as modified",
               "could not check" not in r.stdout and "installed %s" % OLD in r.stdout.replace("installed: ", "installed ") and re.search(r"modified SKILL\.md", r.stdout), r.stdout + r.stderr)

        sh_flags = lambda name: {"global": "--global", "force": "--force", "check": "--check", "diff": "--diff", "bogus": "--bogus-option"}[name]
        branch_runs("sh", sh, sh_flags, tmp, base, new_tree, old_tree, new_v)
        planted_branch_runs("sh", lambda path: ["bash", path], sh_flags, os.path.join(ROOT, "install.sh"), tmp, base, old_tree, new_v)
        planted_stub_runs("sh", lambda path: ["bash", path], os.path.join(ROOT, "install.sh"), tmp, base)
        sh_installer = os.path.join(ROOT, "install.sh")
        sh_for = lambda path: ["bash", path]
        allowlist_cases(tmp)
        injection_matrix("sh", sh, tmp, base)
        injection_plants("sh", sh_installer, tmp, base)
        raw_python_cases("sh", sh_for, sh_installer, tmp, base)
        link_cases("sh", sh, sh_flags, tmp, base, old_tree)
        link_plants("sh", sh_for, sh_flags, sh_installer, tmp, base, old_tree)
        parent_link_cases("sh", sh, sh_flags, tmp, base)
        parent_link_plants("sh", sh_for, sh_flags, sh_installer, tmp, base)
        hostile_archives("sh", sh, tmp, new_tree, old_tree)
        hostile_archive_plants("sh", sh_for, sh_installer, tmp, new_tree)
        unsafe_program_plants("sh", sh_for, sh_installer, tmp, base)
        control_byte_matrix("sh", sh, sh_flags, tmp, base, old_tree)
        control_byte_plants("sh", sh_for, sh_flags, sh_installer, tmp, base, old_tree)
        lock_cases("sh", sh, sh_flags, tmp, base, old_tree)
        path_subfolder_cases("sh", sh_for, sh_installer, tmp, base, old_tree)
        cap_and_links_cases("sh", sh, sh_flags, tmp, base, old_tree)
        echo_and_guard_cases(sh_for, sh_installer, tmp, base)
        readonly_archive_cases("sh", sh, sh_flags, tmp, new_tree, old_tree)
        diff_pipe_cases("sh", sh, sh_flags, tmp, base, old_tree)
        bounded_descendant_cases(tmp, base)
        stale_lock_cases("sh", sh, sh_flags, tmp, base, old_tree)
        signal_cases(sh, tmp, base, old_tree)
        timing_cases()
        ceiling_cases()
        pasted_commands("sh", sh, tmp, base)
        paste_plants("sh", sh_for, sh_installer, tmp, base)
        newline_cases("sh", sh, sh_flags, tmp, base, old_tree)
        env_cases("sh", sh_for, sh_installer, tmp, base)
        path_identity_cases("sh", sh_for, sh_installer, tmp, base)
        identity_cases(sh_for, sh_installer, tmp, base, old_tree)
        special_file_cases("sh", sh, sh_flags, tmp, base, old_tree)
        unreadable_cases("sh", sh, sh_flags, tmp, base, old_tree)
        archive_target_cases("sh", sh, tmp, new_tree)

        print("\ninstall.ps1")
        pwsh = shutil.which("pwsh") or shutil.which("powershell")
        if not pwsh:
            print("  --   PowerShell not found: install.ps1 was NOT run. This is not a pass for it.")
        else:
            ps = [pwsh, "-NoProfile", "-NonInteractive", "-File", os.path.join(ROOT, "install.ps1")]
            proj = os.path.join(tmp, "q1"); os.makedirs(proj)
            dest = installed_copy(proj, old_tree, patch=True)
            before = digest(dest)
            r = run(ps + ["-Check"], proj, base)
            expect("-Check lists the modified file and the added one and changes nothing",
                   r.returncode == 0 and re.search(r"modified scripts/plan-pipeline\.py", r.stdout) and re.search(r"added\s+scripts/extra-local\.py", r.stdout)
                   and "nothing was changed" in r.stdout and digest(dest) == before, r.stdout + r.stderr)
            r = run(ps + ["-Check", "-Diff"], proj, base)
            expect("-Check -Diff shows the lines the patch added", "(release v%s -> installed copy)" % OLD in r.stdout and "+ # a fix this project needed before a release had it" in r.stdout, r.stdout + r.stderr)
            expect("-Check -Diff does not say 'installing'", "installing" not in r.stdout, r.stdout)
            r = run(ps, proj, base)
            expect("without -Force, non-interactive, an existing install is refused and nothing changes", r.returncode != 0 and digest(dest) == before, r.stdout + r.stderr)
            r = run(ps + ["-Force"], proj, base)
            expect("-Force lists what it replaces, then installs the current version",
                   r.returncode == 0 and "REPLACES them" in r.stdout and "v%s installed" % new_v in r.stdout, r.stdout + r.stderr)
            expect("the patch and its extra file are gone",
                   not os.path.exists(os.path.join(dest, "scripts", "extra-local.py")) and
                   filecmp.cmp(os.path.join(dest, "scripts", "plan-pipeline.py"), os.path.join(new_tree, "scripts", "plan-pipeline.py"), shallow=False))

            proj = os.path.join(tmp, "q8"); os.makedirs(proj)
            r = run(ps, proj, base)
            fresh_name = "install.ps1: a fresh install prints a pointer to the seeder's preflight and none of the removed words"
            vocab = SUITE[0].need(fresh_name)
            if vocab is not None:
                old_words = load_residue(vocab).scan_lines("install.ps1 stdout", after_listing(r.stdout).split("\n"))
                expect(fresh_name, r.returncode == 0 and "preflight" in r.stdout and "speckit-seed.py" in r.stdout and not old_words,
                       "removed words found on %d line(s)\n%s" % (len(old_words), r.stdout + r.stderr))
            seam_ok, seam_bad = seam_failures(os.path.join(proj, ".claude", "skills", "spec-driven-roadmap", "scripts"), seam_cwd)
            expect("install.ps1: every installed script that imports sdrlib starts from the installed copy", len(seam_ok) > 0 and not seam_bad, "\n".join(seam_bad))
            ps_shell = lambda path: [pwsh, "-NoProfile", "-NonInteractive", "-File", path]
            ps_old = "    Write-Host 'Prerequisites for Spec Kit"
            ps_old = "    Write-Host 'Prerequisites for Spec Kit"
            pointer_cases("install.ps1: ", ps_shell, os.path.join(ROOT, "install.ps1"), tmp, base, "ps", {
                "Invoke-Expression": (ps_old, "    Invoke-Expression 'uvx --from x'\n" + ps_old),
                "iex": (ps_old, "    iex 'uvx --from x'\n" + ps_old),
                "call operator": (ps_old, "    & uv tool install specify-cli\n" + ps_old),
            }, r.stdout)
            proj = os.path.join(tmp, "q9"); os.makedirs(proj)
            r = run(ps, proj, base, scen={"uv": False})
            expect("install.ps1: the prerequisite report warns when uv is missing and the installer still exits 0",
                   r.returncode == 0 and "WARNING uv: not found" in r.stdout and "v%s installed" % new_v in r.stdout and not r.ran, r.stdout + r.stderr)
            proj = os.path.join(tmp, "q6"); os.makedirs(proj)
            dest = installed_copy(proj, old_tree)
            plant_edge_cases(dest)
            r = run(ps + ["-Check", "-Diff"], proj, base)
            edge_expectations("install.ps1", r, "+ DEF ")
            proj = os.path.join(tmp, "q7"); os.makedirs(proj)
            dest = installed_copy(proj, old_tree)
            with_bom(dest)
            r = run(ps + ["-Check"], proj, base)
            expect("install.ps1: a SKILL.md that starts with a byte-order mark gives its version, and is listed as modified",
                   "could not check" not in r.stdout and re.search(r"modified SKILL\.md", r.stdout), r.stdout + r.stderr)
            proj = os.path.join(tmp, "q2"); os.makedirs(proj)
            installed_copy(proj, old_tree)
            r = run(ps + ["-Check"], proj, base)
            expect("-Check on an unchanged copy says nothing local is lost", r.returncode == 0 and "unchanged" in r.stdout, r.stdout + r.stderr)
            proj = os.path.join(tmp, "q3"); os.makedirs(proj)
            installed_copy(proj, old_tree, version="9.9.9", patch=True)
            r = run(ps + ["-Check"], proj, base)
            expect("a version with no archive is 'could not check'", r.returncode == 0 and "could not check" in r.stdout and "unchanged" not in r.stdout, r.stdout + r.stderr)
            ps_flags = lambda name: {"global": "-Global", "force": "-Force", "check": "-Check", "diff": "-Diff", "bogus": "-BogusOption"}[name]
            branch_runs("ps1", ps, ps_flags, tmp, base, new_tree, old_tree, new_v)
            planted_branch_runs("ps1", ps_shell, ps_flags, os.path.join(ROOT, "install.ps1"), tmp, base, old_tree, new_v)
            planted_stub_runs("ps1", ps_shell, os.path.join(ROOT, "install.ps1"), tmp, base)
            ps_installer = os.path.join(ROOT, "install.ps1")
            injection_matrix("ps1", ps, tmp, base)
            injection_plants("ps1", ps_installer, tmp, base)
            raw_python_cases("ps1", ps_shell, ps_installer, tmp, base)
            link_cases("ps1", ps, ps_flags, tmp, base, old_tree)
            link_plants("ps1", ps_shell, ps_flags, ps_installer, tmp, base, old_tree)
            parent_link_cases("ps1", ps, ps_flags, tmp, base)
            parent_link_plants("ps1", ps_shell, ps_flags, ps_installer, tmp, base)
            hostile_archives("ps1", ps, tmp, new_tree, old_tree)
            hostile_archive_plants("ps1", ps_shell, ps_installer, tmp, new_tree)
            unsafe_program_plants("ps1", ps_shell, ps_installer, tmp, base)
            control_byte_matrix("ps1", ps, ps_flags, tmp, base, old_tree)
            control_byte_plants("ps1", ps_shell, ps_flags, ps_installer, tmp, base, old_tree)
            lock_cases("ps1", ps, ps_flags, tmp, base, old_tree)
            path_subfolder_cases("ps1", ps_shell, ps_installer, tmp, base, old_tree)
            cap_and_links_cases("ps1", ps, ps_flags, tmp, base, old_tree)
            diff_pipe_cases("ps1", ps, ps_flags, tmp, base, old_tree)
            stale_lock_cases("ps1", ps, ps_flags, tmp, base, old_tree)
            pasted_commands("ps1", ps, tmp, base)
            paste_plants("ps1", ps_shell, ps_installer, tmp, base)
            newline_cases("ps1", ps, ps_flags, tmp, base, old_tree)
            path_identity_cases("ps1", ps_shell, ps_installer, tmp, base)
            path_link_above_cases(ps_shell, ps_installer, tmp, base)
            windowsapps_cases(ps_shell, ps_installer, tmp, base)
            archive_base_cases(ps_shell, ps_installer, tmp)
            provider_location_cases(ps_shell, ps_installer, tmp, base, old_tree, new_v)
            special_file_cases("ps1", ps, ps_flags, tmp, base, old_tree)
            unreadable_cases("ps1", ps, ps_flags, tmp, base, old_tree)
            ps_function_cases(tmp)
            get_real_cases(tmp)
            local_form_cases(tmp)
            expect("the two installers report the same set for pipes, sockets and user files that look like a cache", LINK_SETS.get("special-sh") == LINK_SETS.get("special-ps1") and len(LINK_SETS.get("special-sh", ())) == 6, "sh %s\nps1 %s" % (sorted(LINK_SETS.get("special-sh", ())), sorted(LINK_SETS.get("special-ps1", ()))))
            expect("the two installers report the same set of local changes for links, empty folders and added files (%d entries)" % len(LINK_SETS.get("sh", ())),
                   LINK_SETS.get("sh") == LINK_SETS.get("ps1") and len(LINK_SETS.get("sh", ())) == 4, "sh %s\nps1 %s" % (sorted(LINK_SETS.get("sh", ())), sorted(LINK_SETS.get("ps1", ()))))
        print("\nbranch coverage")
        branch_coverage(("sh", "ps1") if pwsh else ("sh",))
    finally:
        BOUNDED.sweep()  # any group a failed case left running dies with the suite
        remove_scratch(tmp)
    refused = SUITE[0].close()   # the count of the cases that need the local list, on the line before the last one (which is the same in every state)
    print("\n%d failed" % len(failures))
    return 1 if failures or refused else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
