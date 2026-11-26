# Layer: maintainer
"""The benchmark's pinned Spec Kit snapshot is what PIN.json says it is.

`benchmark/speckit-snapshot/` is a tracked copy of what `specify init` writes, and every benchmark run installs it. PIN.json records the
sha256 and the git mode of every file; this invariant reads both, from the files, on every commit. A snapshot that drifts from its pin
changes what every run measures without anyone seeing it. A missing or unreadable PIN.json, or one that lists nothing, is a failed check,
never a silence. Whether git ignores any of the files is judged only in a real checkout (a copy made for a plant has no `.git`).
"""

import ast
import hashlib
import json
import os
import re
import stat
import subprocess

COPY = ("benchmark/speckit-snapshot", "scripts/speckit-seed.py")

SNAP = os.path.join("benchmark", "speckit-snapshot")
EXTRA = ("PIN.json", "LICENSE", "NOTICE.md")   # files the snapshot holds that PIN.json does not list in `files`
HASHED = ("LICENSE", "NOTICE.md")              # their hashes are in PIN.json under `extras`
# git records only the executable bit; the umask decides the rest of a checkout's mode. Anything outside these (666, 777, a sticky bit) is a difference.
MODES = {"100644": (0o644, 0o664, 0o600), "100755": (0o755, 0o775, 0o700)}


def _stored(rel):
    parts = rel.split("/")
    if parts[0].startswith("."):
        parts[0] = "dot-" + parts[0][1:]
    return os.path.join(*parts)


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        h.update(fh.read())
    return h.hexdigest()


NAME = 'benchmark snapshot'


def _no_benchmark_here(ctx):
    """The checker's own selftest builds a copy that holds only what the rails read: no benchmark/speckit-snapshot and no .git. There is nothing to judge
    there, and the plug-in says so with a passing check. In a real checkout (a .git is present) a missing benchmark/speckit-snapshot is a failure."""
    if os.path.isdir(os.path.join(ctx.root, "benchmark", "speckit-snapshot")) or os.path.exists(os.path.join(ctx.root, ".git")):
        return False
    ctx.check("%s: no benchmark/speckit-snapshot in this copy and no checkout, so nothing to judge" % NAME, True)
    return True


def _seeder_pin(root):
    """({SPECKIT_PIN, SPECKIT_PIN_COMMIT} the seeder declares, or why not): read by `ast`, never imported."""
    path = os.path.join(root, "scripts", "speckit-seed.py")
    try:
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
    except (OSError, SyntaxError, ValueError, UnicodeDecodeError) as exc:
        return None, "cannot read %s: %s" % (path, exc)
    vals = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id in ("SPECKIT_PIN", "SPECKIT_PIN_COMMIT"):
                    vals[t.id] = node.value.value
    missing = [n for n in ("SPECKIT_PIN", "SPECKIT_PIN_COMMIT") if n not in vals]
    return (vals, "") if not missing else (None, "the seeder declares no string constant %s" % ", ".join(missing))


def run(ctx):
    if _no_benchmark_here(ctx):
        return
    pin_path = os.path.join(ctx.root, SNAP, "PIN.json")
    try:
        with open(pin_path, encoding="utf-8") as fh:
            pin = json.load(fh)
        files = pin["files"]
        if not isinstance(files, list) or not files:
            raise ValueError("lists no files")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        ctx.check("benchmark snapshot: PIN.json is readable and lists files", False, "%s: %s" % (pin_path, exc))
        return
    ctx.check("benchmark snapshot: PIN.json is readable and lists files", True, "%d files" % len(files))
    bad, listed, modes = [], set(), []
    for ent in files:
        rel = ent.get("path", "") if isinstance(ent, dict) else ""
        if not rel or rel.startswith("/") or ".." in rel.split("/"):
            bad.append("unsafe path %r" % (rel,))
            continue
        path = os.path.join(ctx.root, SNAP, _stored(rel))
        listed.add(os.path.relpath(path, os.path.join(ctx.root, SNAP)).replace(os.sep, "/"))
        if os.path.islink(path) or not os.path.isfile(path):
            bad.append("missing %s" % rel)
            continue
        if _sha(path) != ent.get("sha256"):
            bad.append("differs %s" % rel)
        have = stat.S_IMODE(os.lstat(path).st_mode)
        if have not in MODES.get(ent.get("mode"), ()):
            modes.append("%s is %o, PIN says %s" % (rel, have, ent.get("mode")))
    ctx.check("benchmark snapshot: every PIN file exists with its recorded hash", not bad, "; ".join(bad[:4]))
    ctx.check("benchmark snapshot: every recorded git mode matches the file", not modes, "; ".join(modes[:4]))
    links = []
    for root, ds, fs in os.walk(os.path.join(ctx.root, SNAP)):
        links += [os.path.relpath(os.path.join(root, n), os.path.join(ctx.root, SNAP)) for n in sorted(ds) + sorted(fs) if os.path.islink(os.path.join(root, n))]
    ctx.check("benchmark snapshot: no entry is a symbolic link (a link is lstat-ed, never followed)", not links, "; ".join(links[:4]))
    extras = pin.get("extras") if isinstance(pin.get("extras"), dict) else {}
    lost, extra_modes = [], []
    for name in EXTRA:
        path = os.path.join(ctx.root, SNAP, name)
        if os.path.islink(path) or not os.path.isfile(path):
            lost.append("missing %s" % name)
            continue
        if name in HASHED and _sha(path) != extras.get(name):
            lost.append("differs %s" % name)
        if stat.S_IMODE(os.lstat(path).st_mode) not in MODES["100644"]:
            extra_modes.append("%s is %o" % (name, stat.S_IMODE(os.lstat(path).st_mode)))
    ctx.check("benchmark snapshot: PIN.json, LICENSE and NOTICE.md are present and the last two match the hashes PIN.json records", not lost, "; ".join(lost[:4]))
    ctx.check("benchmark snapshot: PIN.json, LICENSE and NOTICE.md are plain files (644, 664 or 600), never 666", not extra_modes, "; ".join(extra_modes[:4]))
    notice = ""
    try:
        with open(os.path.join(ctx.root, SNAP, "NOTICE.md"), encoding="utf-8") as fh:
            notice = fh.read()
    except (OSError, UnicodeDecodeError):
        pass
    m = re.fullmatch(r"https://github\.com/github/spec-kit@([0-9a-f]{40})", str(pin.get("source", "")))
    ctx.check("benchmark snapshot: PIN.json's source commit and release are the ones NOTICE.md names", bool(m) and m.group(1) in notice and str(pin.get("release", "?")) in notice,
              "source %r" % (pin.get("source"),))
    vals, why = _seeder_pin(ctx.root)
    commit = m.group(1) if m else ""
    agree = vals is not None and vals["SPECKIT_PIN"] == str(pin.get("release")) and len(vals["SPECKIT_PIN_COMMIT"]) >= 7 and commit.startswith(vals["SPECKIT_PIN_COMMIT"])
    ctx.check("benchmark snapshot: PIN.json's release and source commit are the ones the SEEDER pins (SPECKIT_PIN, SPECKIT_PIN_COMMIT, read by ast): bumping one side alone is a failure",
              agree, why or "PIN.json says %s @ %s, the seeder says %s @ %s" % (pin.get("release"), commit[:7], vals and vals["SPECKIT_PIN"], vals and vals["SPECKIT_PIN_COMMIT"]))
    stray, hard, allowed = [], [], {"."}
    for rel in listed:
        d = os.path.dirname(rel)
        while d:
            allowed.add(d)
            d = os.path.dirname(d)
    for root, ds, fs in os.walk(os.path.join(ctx.root, SNAP)):
        for d in ds:
            rel = os.path.relpath(os.path.join(root, d), os.path.join(ctx.root, SNAP)).replace(os.sep, "/")
            if rel not in allowed and not os.path.islink(os.path.join(root, d)):
                stray.append(rel + "/")
        for f in fs:
            full = os.path.join(root, f)
            rel = os.path.relpath(full, os.path.join(ctx.root, SNAP)).replace(os.sep, "/")
            if rel not in listed and rel not in EXTRA:
                stray.append(rel)
            if os.path.isfile(full) and not os.path.islink(full) and os.lstat(full).st_nlink > 1:
                hard.append(rel)
    ctx.check("benchmark snapshot: no file or directory is in the snapshot that PIN.json does not list (an empty directory included)", not stray, "; ".join(stray[:4]))
    ctx.check("benchmark snapshot: no file has a second name (a hard link)", not hard, "; ".join(hard[:4]))
    if os.path.exists(os.path.join(ctx.root, ".git")):
        try:
            r = subprocess.run(["git", "ls-files", "--others", "--ignored", "--exclude-standard", "--", SNAP], cwd=ctx.root,
                               capture_output=True, text=True, timeout=60)
            ctx.check("benchmark snapshot: git ignores none of the snapshot's files", r.returncode == 0 and not r.stdout.strip(),
                      r.stdout.strip()[:200] or r.stderr.strip()[:200])
        except (OSError, subprocess.TimeoutExpired) as exc:
            ctx.check("benchmark snapshot: git ignores none of the snapshot's files", False, "cannot run git: %s" % exc)


def _pin(w):
    return os.path.join(w, SNAP, "PIN.json")


def _edit_pin(w):
    with open(_pin(w), encoding="utf-8") as fh:
        pin = json.load(fh)
    pin["files"][0]["sha256"] = "0" * 64
    with open(_pin(w), "w", encoding="utf-8") as fh:
        json.dump(pin, fh)


def _drop_file(w):
    with open(_pin(w), encoding="utf-8") as fh:
        pin = json.load(fh)
    os.remove(os.path.join(w, SNAP, _stored(pin["files"][3]["path"])))


def _stray(w):
    with open(os.path.join(w, SNAP, "dot-claude", "stray.txt"), "w", encoding="utf-8") as fh:
        fh.write("x")


def _unrelated(w):
    with open(os.path.join(w, "benchmark", "unrelated.txt"), "w", encoding="utf-8") as fh:
        fh.write("x")


def _lose_mode(w):
    with open(_pin(w), encoding="utf-8") as fh:
        pin = json.load(fh)
    ent = [e for e in pin["files"] if e["mode"] == "100755"][0]
    os.chmod(os.path.join(w, SNAP, _stored(ent["path"])), 0o644)


def _no_pin(w):
    os.remove(_pin(w))


def _dir_link(w):
    os.symlink(os.path.join(w, "benchmark"), os.path.join(w, SNAP, "dot-claude", "elsewhere"))


def _file_link(w):
    with open(_pin(w), encoding="utf-8") as fh:
        pin = json.load(fh)
    path = os.path.join(w, SNAP, _stored(pin["files"][2]["path"]))
    os.remove(path)
    os.symlink(_pin(w), path)


def _world_writable(w):
    with open(_pin(w), encoding="utf-8") as fh:
        pin = json.load(fh)
    os.chmod(os.path.join(w, SNAP, _stored(pin["files"][2]["path"])), 0o666)


def _hard_link(w):
    with open(_pin(w), encoding="utf-8") as fh:
        pin = json.load(fh)
    path = os.path.join(w, SNAP, _stored(pin["files"][2]["path"]))
    os.link(path, os.path.join(w, "benchmark", "second-name"))


def _empty_dir(w):
    os.makedirs(os.path.join(w, SNAP, "dot-claude", "empty-dir"))


def _pin_world_writable(w):
    os.chmod(_pin(w), 0o666)


def _notice_world_writable(w):
    os.chmod(os.path.join(w, SNAP, "NOTICE.md"), 0o666)


def _license_edit(w):
    with open(os.path.join(w, SNAP, "LICENSE"), "a", encoding="utf-8") as fh:
        fh.write(" ")


def _notice_gone(w):
    os.remove(os.path.join(w, SNAP, "NOTICE.md"))


def _source_edit(w):
    with open(_pin(w), encoding="utf-8") as fh:
        pin = json.load(fh)
    pin["source"] = pin["source"][:-40] + "0" * 40
    with open(_pin(w), "w", encoding="utf-8") as fh:
        json.dump(pin, fh)


def _seeder(w):
    return os.path.join(w, "scripts", "speckit-seed.py")


def _edit_seeder(old, new):
    def fn(w):
        with open(_seeder(w), encoding="utf-8") as fh:
            text = fh.read()
        assert old in text, old
        with open(_seeder(w), "w", encoding="utf-8") as fh:
            fh.write(text.replace(old, new, 1))
    return fn


def _pin_release(w):
    with open(_pin(w), encoding="utf-8") as fh:
        pin = json.load(fh)
    pin["release"] = "v9.9.9"
    with open(_pin(w), "w", encoding="utf-8") as fh:
        json.dump(pin, fh)


def plants(ctx):
    return [
        ("the seeder's release bumped alone", _edit_seeder('SPECKIT_PIN = "v1.4.1"', 'SPECKIT_PIN = "v1.4.2"'), True, "the SEEDER pins"),
        ("the seeder's pin commit changed alone", _edit_seeder('SPECKIT_PIN_COMMIT = "4b570b6"', 'SPECKIT_PIN_COMMIT = "0000000"'), True, "the SEEDER pins"),
        ("PIN.json's release bumped alone", _pin_release, True, "the SEEDER pins"),
        ("the seeder's pin commit constant renamed (not found is a failure, not a silence)", _edit_seeder("SPECKIT_PIN_COMMIT = ", "SPECKIT_PIN_COMMIT_X = "), True, "the SEEDER pins"),
        ("a pin hash edited", _edit_pin, True, "every PIN file"),
        ("a snapshot file listed by PIN removed", _drop_file, True, "every PIN file"),
        ("a stray file added", _stray, True, "no file or directory is in the snapshot"),
        ("an executable bit lost", _lose_mode, True, "git mode"),
        ("PIN.json gone", _no_pin, True, "PIN.json is readable"),
        ("a directory link inside the snapshot", _dir_link, True, "symbolic link"),
        ("a snapshot file replaced by a link", _file_link, True, "symbolic link"),
        ("a snapshot file made world-writable (666)", _world_writable, True, "git mode"),
        ("a snapshot file with a second name (hard link)", _hard_link, True, "second name"),
        ("an empty stray directory", _empty_dir, True, "no file or directory"),
        ("PIN.json made world-writable (666)", _pin_world_writable, True, "plain files"),
        ("NOTICE.md made world-writable (666)", _notice_world_writable, True, "plain files"),
        ("LICENSE edited", _license_edit, True, "LICENSE and NOTICE.md"),
        ("NOTICE.md removed", _notice_gone, True, "LICENSE and NOTICE.md"),
        ("PIN.json's source commit changed", _source_edit, True, "source commit"),
        ("a file outside the snapshot is not its business (must pass)", _unrelated, False, "benchmark snapshot"),
    ]
