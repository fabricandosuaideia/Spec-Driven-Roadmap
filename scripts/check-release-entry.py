#!/usr/bin/env python3
# Layer: maintainer
"""Refuse a release whose changelog entry still carries a placeholder for a measured figure.

    python3 scripts/check-release-entry.py [--root <repository>]
    python3 scripts/check-release-entry.py --selftest

The entry that is read is the one `CHANGELOG.md` holds under `## <version>` for the version `SKILL.md` declares: the release gate runs
this after `bump-version.sh` wrote the new number, so that entry is the one being released. A draft entry says "<placeholder>: command"
where a figure belongs until a run fills it; a release that left one would publish a figure nobody measured. The placeholder is the
two words `<` and `MEASURED` joined at run time, so this file never contains it and a scan for it does not find the scanner.
Exit codes: 0 the entry has no placeholder, 1 refused (a placeholder is left, or there is no entry to read), 2 usage.
"""

import argparse
import os
import re
import shutil
import sys
import tempfile

MARKER = "<" + "MEASURED"


def entry_of(changelog, version):
    """The text of the `## <version>` entry (up to the next `## ` heading), or None when there is none."""
    lines = changelog.splitlines()
    start = next((n for n, l in enumerate(lines) if re.match(r"## %s\b" % re.escape(version), l)), None)
    if start is None:
        return None
    end = next((n for n in range(start + 1, len(lines)) if lines[n].startswith("## ")), len(lines))
    return "\n".join(lines[start:end])


def judge(root):
    """(rc, message) for the repository at root."""
    try:
        with open(os.path.join(root, "SKILL.md"), encoding="utf-8") as fh:
            skill = fh.read()
        with open(os.path.join(root, "CHANGELOG.md"), encoding="utf-8") as fh:
            changelog = fh.read()
    except (OSError, ValueError) as e:
        return 1, "cannot read SKILL.md or CHANGELOG.md (%s): the release entry was not read, so the release is refused" % e
    m = re.search(r"^\s*version:\s*\"?([^\"\s]+)", skill, re.M)
    if not m:
        return 1, "no version found in SKILL.md: the release entry cannot be named, so the release is refused"
    entry = entry_of(changelog, m.group(1))
    if entry is None:
        return 1, "CHANGELOG.md has no `## %s` entry: nothing to release" % m.group(1)
    left = [n for n, l in enumerate(entry.splitlines(), 1) if MARKER in l]
    if left:
        return 1, "the %s entry of CHANGELOG.md still carries %d left measured placeholder(s) (entry line%s %s): fill each with a figure a command printed, or remove the claim" % (
            m.group(1), len(left), "" if len(left) == 1 else "s", ", ".join(str(n) for n in left[:10]))
    return 0, "the %s entry of CHANGELOG.md carries no left measured placeholder" % m.group(1)


def _tree(parent, version, body, below=""):
    root = tempfile.mkdtemp(prefix="entry-", dir=parent)
    with open(os.path.join(root, "SKILL.md"), "w", encoding="utf-8") as fh:
        fh.write("---\nname: x\nmetadata:\n  version: \"%s\"\n---\n" % version)
    with open(os.path.join(root, "CHANGELOG.md"), "w", encoding="utf-8") as fh:
        fh.write("# Changelog\n\n## %s - unreleased\n\n%s\n\n---\n\n## 3.0.0 - 2026-01-01\n\n%s\n" % (version, body, below))
    return root


def selftest():
    failures = []
    real = "<" + "MEASURED"  # written out here on purpose: a selftest that reads MARKER would follow a mutated MARKER

    def expect(name, cond):
        print(("  ok   " if cond else "  FAIL ") + name)
        if not cond:
            failures.append(name)
    parent = tempfile.mkdtemp(prefix="check-release-entry-selftest-")
    try:
        rc, _ = judge(_tree(parent, "4.0.0", "Every figure is %s: python3 x.py> until a run fills it." % real))
        expect("an entry with a left placeholder is refused", rc == 1)
        rc, msg = judge(_tree(parent, "4.0.0", "430 checks passed.\n\nA second line.\n%s: y>" % real))
        expect("the refusal names the entry's line", rc == 1 and "entry line 6" in msg)
        rc, _ = judge(_tree(parent, "4.0.0", "430 checks passed. NOT RUN: Windows PowerShell 5.1."))
        expect("an entry with no placeholder is accepted", rc == 0)
        rc, _ = judge(_tree(parent, "4.0.0", "430 checks passed.", below="Old entries may quote the %s word: they are history." % real))
        expect("a placeholder in an older entry is not read", rc == 0)
        rc, _ = judge(_tree(parent, "4.0.0", "A `%s` in backticks is still a left placeholder." % real))
        expect("a placeholder inside backticks is refused", rc == 1)
        root = _tree(parent, "4.0.0", "x")
        with open(os.path.join(root, "SKILL.md"), "w", encoding="utf-8") as fh:
            fh.write("---\nname: x\nmetadata:\n  version: \"4.1.0\"\n---\n")
        rc, _ = judge(root)
        expect("no entry for the declared version is refused", rc == 1)
        root = _tree(parent, "4.0.0", "x")
        os.remove(os.path.join(root, "CHANGELOG.md"))
        rc, _ = judge(root)
        expect("a missing CHANGELOG.md is refused", rc == 1)
        with open(__file__, encoding="utf-8") as fh:
            expect("the placeholder is not written in this file", real not in fh.read())
    finally:
        shutil.rmtree(parent, ignore_errors=True)
    print("\n%d failed" % len(failures))
    return 1 if failures else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    rc, msg = judge(os.path.abspath(a.root))
    print(("ok: " if rc == 0 else "refused: ") + msg, file=sys.stdout if rc == 0 else sys.stderr)
    return rc


if __name__ == "__main__":
    sys.exit(main())
