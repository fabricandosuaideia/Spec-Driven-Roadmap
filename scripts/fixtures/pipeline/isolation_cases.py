# Layer: maintainer
"""Regression: a script's selftest, started inside another git repository, never touches that repository.

    python3 scripts/fixtures/pipeline/isolation_cases.py [--full] [--only NAME]

The audit (a review of every script's git calls) found selftests that wrote into the caller's repository or
judged it: `hardware-probe.py --selftest` wrote `.git/sdr/hardware.json` there, `feature-brief.py --selftest` found it as the
"not a repository", and with GIT_DIR exported (git does that for a hook) the selftest repositories' own git calls hit the
host's `.git`: its HEAD, config, refs, index and logs.

Each case builds a host repository of its own in a scratch directory, exports GIT_DIR and GIT_WORK_TREE at it and a TMPDIR
INSIDE it, starts one shipped script from the host as the working directory, and requires two things: the script's exit is 0,
and every file of the host, `.git` included, is byte for byte what it was (a hash of each file, and the list of them: a
leftover temporary file is a difference too). The default set is the scripts that run in seconds; `--full` adds the four
that run for minutes (gate-facts, run-benchmark, gate-run and the planted-defect runner). The scripts that are not selftests
(record-barrier, test-edit-guard, triage-probe, plan-pipeline --check-config, convert-to-multi --dry-run) get the other case: the
same command on a project of its own, once as it is and once with GIT_DIR and GIT_WORK_TREE exported at ANOTHER repository (what git
does for a hook), must exit alike and print alike, and the other repository must be byte for byte unchanged. Prints `  ok   <case>` lines and
`N cases, F failed`; exit 1 on a failure. Nothing outside its own scratch directory is written.

As each case finishes it prints `  time <kind>/<name> <seconds>` at once (flushed), before any `  ok   ` line: a run stopped at a ceiling
leaves in its log which cases had finished and what each took. Those lines are evidence, not a verdict: the `  ok   ` lines and the last
line are what is judged, and they are printed as before, after every case has finished.
"""

import concurrent.futures
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
PY = sys.executable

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

# (name, argv relative to the root). Every one of these leaked, or ran a script that did, in the audit.
FAST = (
    ("feature-brief", ["scripts/feature-brief.py", "--selftest"]),
    ("hardware-probe", ["scripts/hardware-probe.py", "--selftest"]),
    ("plan-pipeline", ["scripts/plan-pipeline.py", "--selftest"]),
    ("record-barrier", ["scripts/record-barrier.py", "--selftest"]),
    ("triage-probe", ["scripts/triage-probe.py", "--selftest"]),
    ("test-edit-guard", ["scripts/test-edit-guard.py", "--selftest"]),
    ("destructive-scan", ["scripts/destructive-scan.py", "--selftest"]),
    ("lessons", ["scripts/lessons.py", "--selftest"]),
    ("check-conversion-guards", ["scripts/check-conversion-guards.py"]),
    ("check-clauses", ["scripts/clauses/check-clauses.py", "--selftest"]),
    ("kernel-contract", ["scripts/fixtures/hardware/kernel-contract.py"]),
)
SLOW = (
    ("gate-facts", ["scripts/gate-facts.py", "--selftest"]),
    ("run-benchmark", ["scripts/run-benchmark.py", "--selftest"]),
    ("gate-run", ["scripts/gate-run.py", "--selftest"]),
    ("plants", ["scripts/fixtures/pipeline/plants.py"]),
)
TIMEOUT_S = 1500


def snapshot(host):
    """{relative path: sha256 of its content, or the link text} of every file under `host`, `.git` included."""
    out = {}
    for d, dirs, files in os.walk(host):
        dirs.sort()
        for f in files:
            p = os.path.join(d, f)
            rel = os.path.relpath(p, host)
            try:
                out[rel] = "L:" + os.readlink(p) if os.path.islink(p) else hashlib.sha256(open(p, "rb").read()).hexdigest()
            except OSError as exc:
                out[rel] = "unreadable: %s" % exc
        out.update({os.path.relpath(os.path.join(d, x), host) + "/": "dir" for x in dirs if not os.listdir(os.path.join(d, x))})
    return out


def make_host(parent, branch="main"):
    host = os.path.join(parent, "host")
    os.makedirs(os.path.join(host, "tmp"))
    ident = ["-c", "user.email=t@example.invalid", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
    env = dict(os.environ)  # scrubbed by `main`: the host is built by git as this process found it, GIT_* of the caller gone
    for argv in (["init", "-q", "-b", branch, host], ["-C", host] + ident + ["commit", "-q", "--allow-empty", "-m", "host"]):
        subprocess.run(["git"] + argv, check=True, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with open(os.path.join(host, "notes.txt"), "w") as fh:
        fh.write("the caller's own file\n")
    subprocess.run(["git", "-C", host, "add", "notes.txt"], check=True, env=env)
    subprocess.run(["git", "-C", host] + ident + ["commit", "-q", "-m", "notes"], check=True, env=env)
    return host


def one(name, argv, root):
    """(ok, detail) of one case."""
    parent = tempfile.mkdtemp(prefix="isolation-case-%s-" % name)
    try:
        host = make_host(parent)
        before = snapshot(host)
        env = dict(os.environ, HOME=os.path.join(parent, "home"), XDG_STATE_HOME=os.path.join(parent, "xdg"), TMPDIR=os.path.join(host, "tmp"),
                   GIT_DIR=os.path.join(host, ".git"), GIT_WORK_TREE=host)
        try:
            p = subprocess.run([PY, "-B", os.path.join(root, argv[0])] + argv[1:], cwd=host, env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=TIMEOUT_S)
            rc, tail = p.returncode, p.stdout.decode("utf-8", "replace")[-600:]
        except subprocess.TimeoutExpired:
            rc, tail = "timeout", ""
        after = snapshot(host)
        changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
        if rc == 0 and not changed:
            return True, ""
        return False, "exit %s; changed in the host: %s\n%s" % (rc, ", ".join(changed[:8]) or "nothing", tail)
    finally:
        shutil.rmtree(parent, ignore_errors=True)


def build_project(parent, kind):
    """A repository `proj` on `main` with two commits (for `convert`: the conversion fixture, committed), and the argv of the command to run on it."""
    proj = os.path.join(parent, "proj")
    env = dict(os.environ)
    ident = ["-c", "user.email=t@example.invalid", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
    if kind == "convert":
        shutil.copytree(os.path.join(ROOT, "scripts", "fixtures", "conversion", "state"), proj)
    else:
        os.makedirs(os.path.join(proj, "docs", "process"))
        with open(os.path.join(proj, "docs", "process", "pipeline.json"), "w") as fh:
            fh.write("{}\n")
        with open(os.path.join(proj, "t.py"), "w") as fh:
            fh.write("x\n")
    subprocess.run(["git", "init", "-q", "-b", "main", proj], check=True, env=env)
    subprocess.run(["git", "-C", proj, "add", "-A"], check=True, env=env)
    subprocess.run(["git", "-C", proj] + ident + ["commit", "-q", "-m", "one"], check=True, env=env)
    with open(os.path.join(proj, "t.py" if kind != "convert" else os.path.join("docs", "extra.txt")), "a") as fh:
        fh.write("y\n")
    subprocess.run(["git", "-C", proj, "add", "-A"], check=True, env=env)
    subprocess.run(["git", "-C", proj] + ident + ["commit", "-q", "-m", "two"], check=True, env=env)
    first = subprocess.run(["git", "-C", proj, "rev-parse", "HEAD~1"], check=True, env=env, stdout=subprocess.PIPE).stdout.decode().strip()
    return proj, first


# name -> (kind of project, argv builder(proj, first commit)). Each one read the caller's GIT_DIR before the fix and so judged ANOTHER repository.
RUNTIME = (
    ("record-barrier", "plain", lambda proj, first: ["scripts/record-barrier.py", "--root", proj, "--sha", first]),
    ("test-edit-guard", "plain", lambda proj, first: ["scripts/test-edit-guard.py", "--root", proj, "--main", "main", "--branch", "HEAD"]),
    ("triage-probe", "plain", lambda proj, first: ["scripts/triage-probe.py", "--root", proj, "--base", first, "--test", "true", "--runs", "1"]),
    ("plan-pipeline", "plain", lambda proj, first: ["scripts/plan-pipeline.py", "--root", proj, "--check-config"]),
    ("convert-to-multi", "convert", lambda proj, first: ["scripts/convert-to-multi.py", "--root", proj, "--dry-run"]),
)


def runtime(name, kind, argv_of, root):
    """(ok, detail): the command's exit and output are the same with GIT_DIR and GIT_WORK_TREE exported at another repository as without."""
    parent = tempfile.mkdtemp(prefix="isolation-runtime-%s-" % name)
    try:
        proj, first = build_project(parent, kind)
        decoy = make_host(os.path.join(parent, "decoy-parent"), "trunk")  # no `main`: a command that read it would not find the project's branch
        before = snapshot(decoy)
        argv = [PY, "-B", os.path.join(root, argv_of(proj, first)[0])] + argv_of(proj, first)[1:]
        got = []
        injected = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.worktree", "GIT_CONFIG_VALUE_0": os.path.join(parent, "nowhere")}  # a config that breaks every git call that reads it
        for extra in ({}, {"GIT_DIR": os.path.join(decoy, ".git"), "GIT_WORK_TREE": decoy, "GIT_INDEX_FILE": os.path.join(decoy, ".git", "index")}, injected):
            env = dict(os.environ, HOME=os.path.join(parent, "home"), **extra)
            p = subprocess.run(argv, cwd=parent, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=TIMEOUT_S)
            got.append((p.returncode, p.stdout.decode("utf-8", "replace")))
        changed = sorted(k for k in set(before) | set(snapshot(decoy)) if before.get(k) != snapshot(decoy).get(k))
        if got[0] == got[1] == got[2] and not changed:
            return True, ""
        return False, "plain: exit %s; with GIT_DIR at another repository: exit %s; with GIT_CONFIG_* injecting core.worktree: exit %s; changed in the other repository: %s\n%s\n%s" % (
            got[0][0], got[1][0], got[2][0], ", ".join(changed[:8]) or "nothing", got[1][1][-300:], got[2][1][-300:])
    finally:
        shutil.rmtree(parent, ignore_errors=True)


LEGACY = (  # scripts that load sdrlib.py by path: (name, path under the root, a command that makes them start)
    ("plan-pipeline", "scripts/plan-pipeline.py"), ("triage-probe", "scripts/triage-probe.py"), ("test-edit-guard", "scripts/test-edit-guard.py"),
    ("convert-to-multi", "scripts/convert-to-multi.py"), ("run-benchmark", "scripts/run-benchmark.py"), ("check-conversion-guards", "scripts/check-conversion-guards.py"),
    ("check-clauses", "scripts/clauses/check-clauses.py"), ("kernel-contract", "scripts/fixtures/hardware/kernel-contract.py"),
    ("plants", "scripts/fixtures/pipeline/plants.py"), ("hook_guards", "scripts/fixtures/pipeline/hook_guards.py"), ("cli_calls", "scripts/fixtures/pipeline/cli_calls.py"),
    ("check-roadmap", "scripts/check-roadmap.py"),
)


def no_library(name, rel, root):
    """(ok, detail): the script, alone in a tree with no sdrlib.py, says `cannot import sdrlib` on one line and exits 2: no traceback, and not the 1 that
    elsewhere means `a finding`."""
    parent = tempfile.mkdtemp(prefix="isolation-nolib-%s-" % name)
    try:
        dst = os.path.join(parent, rel)
        os.makedirs(os.path.dirname(dst))
        src = os.path.dirname(os.path.join(root, rel))
        for f in os.listdir(src):  # its siblings come along (a fixture reads its neighbours before anything else); the library does not
            if f != "sdrlib.py" and os.path.isfile(os.path.join(src, f)):
                shutil.copy(os.path.join(src, f), os.path.dirname(dst))
        p = subprocess.run([PY, "-B", dst, "--selftest"], cwd=parent, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        out = p.stdout.decode("utf-8", "replace")
        if p.returncode == 2 and "cannot import sdrlib" in out and "Traceback" not in out:
            return True, ""
        return False, "exit %s\n%s" % (p.returncode, out[-400:])
    finally:
        shutil.rmtree(parent, ignore_errors=True)


def dubious(name, root):
    """(ok, detail): when git itself refuses the repository as someone else's (a fake git on PATH says what git says), the script fails closed (exit 2) and
    prints ONE plain note that GIT_CONFIG* is ignored by design and safe.directory is the way."""
    parent = tempfile.mkdtemp(prefix="isolation-dubious-%s-" % name)
    try:
        proj, first = build_project(parent, "plain")
        fake = os.path.join(parent, "bin")
        os.makedirs(fake)
        with open(os.path.join(fake, "git"), "w") as fh:
            fh.write("#!/bin/sh\necho \"fatal: detected dubious ownership in repository at '$2'\" >&2\necho \"To add an exception for this directory, call: git config --global --add safe.directory $2\" >&2\nexit 128\n")
        os.chmod(os.path.join(fake, "git"), 0o755)
        argv = dict((n, a) for n, _k, a in RUNTIME)[name](proj, first)
        env = dict(os.environ, PATH=fake + os.pathsep + os.environ.get("PATH", ""), HOME=os.path.join(parent, "home"), GIT_CONFIG_COUNT="1",
                   GIT_CONFIG_KEY_0="safe.directory", GIT_CONFIG_VALUE_0=proj)
        p = subprocess.run([PY, "-B", os.path.join(root, argv[0])] + argv[1:], cwd=parent, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=120)
        out = p.stdout.decode("utf-8", "replace")
        if p.returncode == 2 and out.count("ignored by design") == 1 and "safe.directory in your git config" in out and "Traceback" not in out:
            return True, ""
        return False, "exit %s\n%s" % (p.returncode, out[-500:])
    finally:
        shutil.rmtree(parent, ignore_errors=True)


REAL_REFUSAL = (  # (name, argv builder(proj, first commit)): the scripts that must name the cause when git refuses a repository as someone else's
    ("test-edit-guard", lambda proj, first: ["scripts/test-edit-guard.py", "--root", proj, "--main", "main", "--branch", "HEAD"]),
    ("triage-probe", lambda proj, first: ["scripts/triage-probe.py", "--root", proj, "--base", first, "--test", "true", "--runs", "1"]),
    ("record-barrier", lambda proj, first: ["scripts/record-barrier.py", "--root", proj, "--sha", first]),
    ("config-guard", lambda proj, first: ["scripts/config-guard.py", "check", "--root", proj, "--base", first, "--head", "HEAD"]),
    ("gate-run", lambda proj, first: ["scripts/gate-run.py", "--root", proj, "--kind", "gate", "--label", "x"]),
    ("speckit-seed", lambda proj, first: ["scripts/speckit-seed.py", "preflight", "--root", proj]),
    ("gate-facts", lambda proj, first: ["scripts/gate-facts.py", "main-record", "--root", proj, "--sha", first, "--log", proj + ".log"]),
    ("plan-pipeline", lambda proj, first: ["scripts/plan-pipeline.py", "--root", proj, "--check-config"]),
)


def refusal_mode(euid, release, owner_after_chown):
    """`run` when the scratch repository really is owned by someone else (root, and the chown took); otherwise `skip`, or `fail` when this is the release
    (SDR_RELEASE=1, which bump-version.sh exports): a case that cannot run is no pass, but only the release gate may insist on it. `owner_after_chown` is
    the uid the repository ended up with, None when the chown raised (as uid 65534 `lchown` is a no-op and the owner stays this user)."""
    if euid == 0 and owner_after_chown is not None and owner_after_chown != euid:
        return "run"
    return "fail" if release else "skip"


MODES = (  # (euid, release, owner after the chown, the decision)
    (0, False, 65534, "run"), (0, True, 65534, "run"), (1000, False, 1000, "skip"), (1000, True, 1000, "fail"), (65534, False, 65534, "skip"),
    (65534, True, 65534, "fail"), (0, False, None, "skip"), (0, True, None, "fail"), (0, False, 0, "skip"),
)


def real_refusal(name, root):
    """(ok, detail): REAL git, a repository whose owner is not this user (chowned to uid 65534; the case needs root and is a failure, never a skip, where it
    cannot chown): the script exits non-zero, prints git's own `dubious ownership` text and the one note about safe.directory, and no `git diff --no-index`
    usage dump (the cause hidden behind a later failing call)."""
    parent = tempfile.mkdtemp(prefix="isolation-real-%s-" % name)
    try:
        proj, first = build_project(parent, "plain")
        owner = None
        try:
            for d, dirs, files in os.walk(proj):
                for x in [d] + [os.path.join(d, f) for f in files]:
                    os.lchown(x, 65534, 65534)
            owner = os.lstat(proj).st_uid
        except (OSError, AttributeError):
            owner = None
        mode = refusal_mode(os.geteuid() if hasattr(os, "geteuid") else -1, os.environ.get("SDR_RELEASE") == "1", owner)
        if mode != "run":
            return ("skip" if mode == "skip" else False), "NOT EXECUTED: this needs root to give a scratch repository to another user (uid %s here, owner after the chown %s)%s" % (
                os.geteuid() if hasattr(os, "geteuid") else "?", owner, "; the release gate (SDR_RELEASE=1) counts that as a failure" if mode == "fail" else "")
        argv = dict(REAL_REFUSAL)[name](proj, first)
        env = dict(os.environ, HOME=os.path.join(parent, "home"))
        for k in [k for k in env if k.startswith("GIT_CONFIG")]:
            del env[k]
        p = subprocess.run([PY, "-B", os.path.join(root, argv[0])] + argv[1:], cwd=parent, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=120)
        out = p.stdout.decode("utf-8", "replace")
        joined = name in ("test-edit-guard", "triage-probe") or "; git refused this repository" in out  # the others add the note to their own words, after a semicolon
        if p.returncode != 0 and "ignored by design" in out and "dubious ownership" in out and "usage: git diff" not in out and "Traceback" not in out and joined:
            return True, ""
        return False, "exit %s\n%s" % (p.returncode, out[-500:])
    finally:
        shutil.rmtree(parent, ignore_errors=True)


def hooks_install(root):
    """(ok, detail): scripts/hooks/install.sh run with GIT_DIR and GIT_WORK_TREE at another repository configures the clone it sits in and leaves the other alone."""
    parent = tempfile.mkdtemp(prefix="isolation-install-")
    try:
        proj = os.path.join(parent, "proj")
        os.makedirs(os.path.join(proj, "scripts", "hooks"))
        for f in ("install.sh", "pre-commit"):
            shutil.copy(os.path.join(root, "scripts", "hooks", f), os.path.join(proj, "scripts", "hooks", f))
        env = dict(os.environ)
        subprocess.run(["git", "init", "-q", "-b", "main", proj], check=True, env=env, stdout=subprocess.DEVNULL)
        decoy = make_host(os.path.join(parent, "decoy-parent"), "trunk")
        before = snapshot(decoy)
        env = dict(env, HOME=os.path.join(parent, "home"), GIT_DIR=os.path.join(decoy, ".git"), GIT_WORK_TREE=decoy)
        p = subprocess.run(["bash", os.path.join(proj, "scripts", "hooks", "install.sh")], cwd=parent, env=env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        mine = subprocess.run(["git", "-C", proj, "config", "--get", "core.hooksPath"], env=dict(os.environ), stdout=subprocess.PIPE).stdout.decode().strip()
        subprocess.run(["git", "-C", proj, "config", "--unset", "core.hooksPath"], env=dict(os.environ), check=True)
        env2 = dict(os.environ, HOME=os.path.join(parent, "home"), GIT_COMMON_DIR=os.path.join(decoy, ".git"))  # the one of the seven that moves `git config` without GIT_DIR
        p2 = subprocess.run(["bash", os.path.join(proj, "scripts", "hooks", "install.sh")], cwd=parent, env=env2, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        mine2 = subprocess.run(["git", "-C", proj, "config", "--get", "core.hooksPath"], env=dict(os.environ), stdout=subprocess.PIPE).stdout.decode().strip()
        changed = sorted(k for k in set(before) | set(snapshot(decoy)) if before.get(k) != snapshot(decoy).get(k))
        if p.returncode == 0 and mine == "scripts/hooks" and p2.returncode == 0 and mine2 == "scripts/hooks" and not changed:
            return True, ""
        return False, "exit %s then %s; the clone's core.hooksPath: %r then %r; changed in the other repository: %s\n%s" % (p.returncode, p2.returncode, mine, mine2, ", ".join(changed[:5]) or "nothing", p.stdout.decode()[-300:])
    finally:
        shutil.rmtree(parent, ignore_errors=True)


def timed(fn, *args):
    """(fn(*args), seconds it took): the case's own wall time, measured in its worker thread."""
    t0 = time.monotonic()
    result = fn(*args)
    return result, time.monotonic() - t0


def main(argv):
    full = "--full" in argv
    only = argv[argv.index("--only") + 1] if "--only" in argv and argv.index("--only") + 1 < len(argv) else None
    root_only = "--group" in argv and argv[argv.index("--group") + 1:][:1] == ["root"]
    cases = [c for c in FAST + (SLOW if full else ()) if only in (None, c[0]) and not root_only]
    runs = [r for r in RUNTIME if only in (None, r[0]) and not root_only]
    nolib = [(n, rel) for n, rel in LEGACY if only in (None, n) and not root_only]
    dub = [n for n in ("test-edit-guard", "triage-probe") if only in (None, n) and not root_only]
    inst = only in (None, "hooks-install") and not root_only
    real = [n for n, _a in REAL_REFUSAL if only in (None, n)]
    cases_n = len(cases) + len(runs) + len(nolib) + len(dub) + len(real) + (1 if inst else 0)
    if cases_n == 0:
        print("isolation_cases: no case named %r" % only, file=sys.stderr)
        return 2
    results = {}
    with sdrlib.git_isolation(), concurrent.futures.ThreadPoolExecutor(max_workers=cases_n) as pool:  # one isolation: the environment is the process's, not a thread's
        futures = {pool.submit(timed, one, name, args, ROOT): ("selftest", name) for name, args in cases}
        futures.update({pool.submit(timed, runtime, name, kind, argv_of, ROOT): ("runtime", name) for name, kind, argv_of in runs})
        futures.update({pool.submit(timed, no_library, n, rel, ROOT): ("nolib", n) for n, rel in nolib})
        futures.update({pool.submit(timed, dubious, n, ROOT): ("dubious", n) for n in dub})
        futures.update({pool.submit(timed, real_refusal, n, ROOT): ("real", n) for n in real})
        if inst:
            futures[pool.submit(timed, hooks_install, ROOT)] = ("install", "hooks-install")
        for f in concurrent.futures.as_completed(futures):
            results[futures[f]], secs = f.result()
            print("  time %s/%s %.1f" % (futures[f][0], futures[f][1], secs), flush=True)
    failed = 0
    for euid, release, owner, want in MODES:
        results[("mode", (euid, release, owner))] = (refusal_mode(euid, release, owner) == want, "")
    texts = [(("selftest", n), "%s: started inside another repository with GIT_DIR and TMPDIR pointing at it, it passes and the host is byte for byte unchanged" % n) for n, _a in cases]
    texts += [(("runtime", n), "%s: run with GIT_DIR and GIT_WORK_TREE at another repository, or with GIT_CONFIG_* injecting a config, it exits and prints as it does without, and the other repository is byte for byte unchanged" % n)
              for n, _k, _a in runs]
    texts += [(("nolib", n), "%s: with no sdrlib.py beside it says `cannot import sdrlib` and exits 2, with no traceback" % n) for n, _r in nolib]
    texts += [(("dubious", n), "%s: when git refuses a repository as someone else's it exits 2 and prints one plain note that GIT_CONFIG* is ignored by design and safe.directory is the way" % n) for n in dub]
    if not root_only:
        texts += [(("mode", (e, r, o)), "refusal_mode: euid %s, release %s, owner after the chown %s is `%s`" % (e, r, o, w)) for e, r, o, w in MODES]
    texts += [(("real", n), "%s: on a repository owned by another user, with real git, it names git's own `dubious ownership` and the safe.directory note, not a later failure" % n) for n in real]
    if inst:
        texts.append((("install", "hooks-install"), "hooks/install.sh: run with GIT_DIR at another repository it configures its own clone and leaves the other repository untouched, also with only GIT_COMMON_DIR set"))
    for key, text in texts:
        ok, detail = results[key]
        if ok == "skip":
            print("  skip " + text + "  (" + detail + ")")
            continue
        print(("  ok   " if ok else "  FAIL ") + text)
        if not ok:
            failed += 1
            print("       " + detail.replace("\n", "\n       "))
    print("\n%d cases, %d failed" % (len(texts), failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
