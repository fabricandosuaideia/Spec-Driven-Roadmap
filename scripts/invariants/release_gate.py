# Layer: maintainer
"""The release gate runs the full replays and refuses when it cannot audit at all.

scripts/bump-version.sh `release_gate` once ran every --selftest but never the kernel's full replay, the pipeline's planted defects or
the protected clauses, while CLAUDE.md called check-kernel.py a "Release gate". This reads the function's code (comments removed): each of
the commands (the kernel's replay, plants.py, the protected clauses, the isolation cases and the scrub's own selftest) is a line that ends `|| ok=1`, the kernel's is `python3 -B -I`, a missing checker or python3 is `return 1` (a
release is never audited by nothing), and the warning for a missing node says the release is NOT fully audited.
"""

import json
import os
import re

COPY = ("scripts",)

STEPS = (("check-kernel.py", r"python3 -B -I \"\$REPO_ROOT/scripts/check-kernel\.py\""),
         ("plants.py", r"python3 -B \"\$REPO_ROOT/scripts/fixtures/pipeline/plants\.py\""),
         ("protected_clauses.py", r"python3 -B \"\$REPO_ROOT/scripts/invariants/protected_clauses\.py\" .*--final"),
         ("require_cases.py git-isolation", r"^\s*python3 -B \"\$REPO_ROOT/scripts/fixtures/pipeline/require_cases\.py\" git-isolation \|\| ok=1$"),
         ("require_cases.py git-isolation-root", r"^\s*python3 -B \"\$REPO_ROOT/scripts/fixtures/pipeline/require_cases\.py\" git-isolation-root \|\| ok=1$"),
         ("scrub.py --selftest", r"^\s*python3 -B \"\$REPO_ROOT/scripts/invariants/scrub\.py\" --selftest \|\| ok=1$"),
         ("check-release-entry.py", r"^\s*python3 -B \"\$REPO_ROOT/scripts/check-release-entry\.py\" --root \"\$REPO_ROOT\" \|\| ok=1$"),
         ("require_cases.py release-entry", r"^\s*python3 -B \"\$REPO_ROOT/scripts/fixtures/pipeline/require_cases\.py\" release-entry \|\| ok=1$"))
# The keys of scripts/fixtures/pipeline/required-cases.json the gate must run by name (a key nothing runs is a checker with no caller).
GATE_KEYS = ("git-isolation", "git-isolation-root", "release-entry")


def gate_code(root):
    try:
        with open(os.path.join(root, "scripts", "bump-version.sh"), encoding="utf-8") as fh:
            sh = fh.read()
    except OSError:
        return None
    m = re.search(r"^release_gate\(\) \{\n(.*?)^\}\n", sh, re.M | re.S)
    if not m:
        return None
    return "\n".join(l for l in m.group(1).splitlines() if not l.lstrip().startswith("#"))


def run(ctx):
    code = gate_code(ctx.root)
    if code is None:
        ctx.check("the release gate function is readable in scripts/bump-version.sh", False, "no release_gate() { ... } found")
        return
    lines = code.splitlines()
    for name, pat in STEPS:
        ok = any(re.search(pat, l) and l.rstrip().endswith("|| ok=1") for l in lines)
        ctx.check("the release gate runs %s and fails the release when it fails" % name, ok,
                  "no line `%s ... || ok=1` in release_gate" % pat)
    try:
        with open(os.path.join(ctx.root, "scripts", "fixtures", "pipeline", "required-cases.json"), encoding="utf-8") as fh:
            keys = json.load(fh)
    except (OSError, ValueError):
        keys = {}
    ctx.check("every key the release gate runs by name is in required-cases.json (%s)" % ", ".join(GATE_KEYS), all(k in keys for k in GATE_KEYS),
              "required-cases.json does not hold %s" % ", ".join(k for k in GATE_KEYS if k not in keys))
    for what, anchor in (("the checker is missing", r"is missing"), ("python3 is missing", r"python3 not found")):
        i = next((n for n, l in enumerate(lines) if re.search(anchor, l)), None)
        ok = i is not None and any(l.strip() == "return 1" for l in lines[i:i + 2])
        ctx.check("the release gate refuses (return 1) when %s" % what, ok, "the refusal for '%s' does not return 1" % what)
    ctx.check("the release gate exports SDR_RELEASE=1 (the cases that need root are failures in a release)", any(l.strip() == "export SDR_RELEASE=1" or l.strip().startswith("export SDR_RELEASE=1 ") for l in lines),
              "release_gate does not export SDR_RELEASE=1")
    ctx.check("the release gate says a missing node leaves the release NOT fully audited", "NOT fully audited" in code,
              "the node warning does not say the release is not fully audited")


def _drop(pattern):
    def go(w):
        p = os.path.join(w, "scripts", "bump-version.sh")
        with open(p, encoding="utf-8") as fh:
            keep = [l for l in fh.read().splitlines(True) if not re.search(pattern, l)]
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("".join(keep))
    return go


def _sub(old, new):
    def go(w):
        p = os.path.join(w, "scripts", "bump-version.sh")
        with open(p, encoding="utf-8") as fh:
            s = fh.read()
        assert old in s
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(s.replace(old, new, 1))
    return go


def plants(ctx):
    return [
        ("the kernel's full replay removed from release_gate", _drop(r"^\s*python3 -B -I .*check-kernel\.py"), True, "check-kernel.py"),
        ("the kernel's replay not isolated (-I dropped)", _sub('python3 -B -I "$REPO_ROOT/scripts/check-kernel.py"', 'python3 -B "$REPO_ROOT/scripts/check-kernel.py"'), True, "check-kernel.py"),
        ("the kernel's replay no longer fails the release", _sub('check-kernel.py" || ok=1', 'check-kernel.py" || true'), True, "check-kernel.py"),
        ("plants.py removed from release_gate", _drop(r"fixtures/pipeline/plants\.py\" \|\| ok=1"), True, "plants.py"),
        ("protected_clauses.py removed from release_gate", _drop(r"protected_clauses\.py\" .*--final"), True, "protected_clauses.py"),
        ("require_cases.py git-isolation removed from release_gate", _drop(r"require_cases\.py\" git-isolation"), True, "require_cases.py git-isolation"),
        ("git-isolation behind an echo", _sub('    python3 -B "$REPO_ROOT/scripts/fixtures/pipeline/require_cases.py" git-isolation || ok=1', '    echo python3 -B "$REPO_ROOT/scripts/fixtures/pipeline/require_cases.py" git-isolation || ok=1'), True, "require_cases.py git-isolation"),
        ("git-isolation with extra flags that read a captured output", _sub('require_cases.py" git-isolation || ok=1', 'require_cases.py" git-isolation --output-file /dev/null --rc 0 || ok=1'), True, "require_cases.py git-isolation"),
        ("git-isolation-root removed from release_gate", _drop(r"require_cases\.py\" git-isolation-root"), True, "git-isolation-root"),
        ("the scrub's own selftest removed from release_gate", _drop(r"invariants/scrub\.py\" --selftest"), True, "scrub.py --selftest"),
        ("the scrub's own selftest no longer fails the release", _sub('scrub.py" --selftest || ok=1', 'scrub.py" --selftest || true'), True, "scrub.py --selftest"),
        ("the scrub's own selftest behind an echo", _sub('    python3 -B "$REPO_ROOT/scripts/invariants/scrub.py" --selftest || ok=1', '    echo python3 -B "$REPO_ROOT/scripts/invariants/scrub.py" --selftest || ok=1'), True, "scrub.py --selftest"),
        ("the release-entry check removed from release_gate", _drop(r"scripts/check-release-entry\.py\" --root"), True, "check-release-entry.py"),
        ("the release-entry check no longer fails the release", _sub('check-release-entry.py" --root "$REPO_ROOT" || ok=1', 'check-release-entry.py" --root "$REPO_ROOT" || true'), True, "check-release-entry.py"),
        ("the release-entry check behind an echo", _sub('    python3 -B "$REPO_ROOT/scripts/check-release-entry.py" --root "$REPO_ROOT" || ok=1', '    echo python3 -B "$REPO_ROOT/scripts/check-release-entry.py" --root "$REPO_ROOT" || ok=1'), True, "check-release-entry.py"),
        ("the release-entry cases removed from release_gate", _drop(r"require_cases\.py\" release-entry"), True, "require_cases.py release-entry"),
        ("SDR_RELEASE no longer exported", _drop(r"export SDR_RELEASE=1"), True, "exports SDR_RELEASE"),
        ("a missing checker returns 0", _sub("so the release is refused.\" >&2\n        return 1", "so the release is refused.\" >&2\n        return 0"), True, "checker is missing"),
        ("a missing python3 returns 0", _sub("so the release is refused.\" >&2\n        return 1\n    fi\n    printf", "so the release is refused.\" >&2\n        return 0\n    fi\n    printf"), True, "python3 is missing"),
        ("the node warning forgets to say the release is not audited", _sub("NOT fully audited", "audited"), True, "NOT fully audited"),
    ]
