#!/usr/bin/env python3
# Layer: maintainer
"""Check the invariants that keep this skill's duplicated facts in sync.

Why this exists: the skill duplicates facts on purpose, so each reference file is
self-sufficient for the agent reading it. Nothing keeps the copies in step, and a
full review of 3.6.0 traced fifteen of its thirty-seven findings to exactly that
-- a release added a fact in one place and left the places that write, audit and
document it on the previous version. Every check below is one of those failures,
turned into something a command can catch.

Maintainer tool. Not copied by the installers.

    python3 scripts/check-consistency.py            # from the repo root
    python3 scripts/check-consistency.py --root DIR
    python3 scripts/check-consistency.py --selftest   # plants drifts in a temp copy; each must be killed (in parallel worker processes)
    python3 scripts/check-consistency.py --selftest --serial        # the same plants, one after the other in this process
    python3 scripts/check-consistency.py --selftest --jobs N        # N worker processes (default: the smaller of 8 and the CPUs this process may use; one CPU = --serial)
    python3 scripts/check-consistency.py --selftest --match TEXT    # only the plants whose name holds TEXT: a fast subset, no clean-copy check
    python3 scripts/check-consistency.py --selftest --stall-s N --timing   # kill a worker that finishes no plant for N s (default 180); per-worker seconds
    python3 scripts/check-consistency.py --only NAME  # one invariant plug-in (scripts/invariants/NAME.py) and nothing else
    python3 scripts/check-consistency.py --timing [--budget-s N]   # seconds per plug-in; exit 1 when the run took longer than N
    python3 scripts/check-consistency.py --parse-cache   # opt-in: `Ctx.parse` keeps one tree per (file, sha256 of its text) for the run; same lines
    python3 scripts/check-consistency.py --plugin-jobs N   # opt-in: each plug-in in a child process, N at a time; same lines (see `run_plugins`)

Invariants beyond the core live one per file in scripts/invariants/ (see `Ctx` and `load_plugins`).

The selftest's plants are independent: each starts from its own copy of one base tree, so they run in worker processes of this same script
(`--slice`, `--work`, `--claims`: options of the parent's, not yours; a worker takes the next plant nobody has taken, so a
fast one takes more and a dead one loses only the plant it was in). The results are printed in the order of the plants, never of completion, and the
verdict line is the same as `--serial`'s. A worker that exits, is killed, hangs or prints nothing is a failed run naming the plants it did
not deliver; SIGTERM, SIGHUP and Ctrl-C kill every worker's process group and remove the temporary tree.

A check that needs a retired name reads it from a local list that is not part of the repository (scripts/invariants/_vocab.py is its loader; `Ctx.vocab` is
the one door). On a machine without the list such a check is NOT RUN: one line `  - NOT RUN (no local vocabulary): <name>`, counted apart in the verdict line
(`N checks, M failed, K not run (no local vocabulary)`, N being the checks that judged) and never a pass; a plant that needs a name, or whose check did not
run, is NOT RUN the same way (`N planted drifts, N killed, K not run (no local vocabulary)`). With SDR_RELEASE=1, with a list that is there and cannot be
judged, or while this run HAS the list, a check that did not run is a FAILED check.

Exit codes: 0 all checks passed (all plants killed), 1 at least one failed (a survivor, a worker that did not deliver, or a run over --budget-s), 2 usage error.
"""

import argparse
import ast
import concurrent.futures
import contextlib
import glob
import hashlib
import importlib.util
import io
import itertools
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

# Windows consoles default to cp1252, which has no ✓ ✗ ! · or em-dash: printing
# a failure marker raised UnicodeEncodeError and killed the run at exactly the
# moment it had something to report. Reconfiguring is enough — a terminal that
# cannot render a glyph now shows a replacement instead of taking the process
# down with it. Found by the first execution of this project on Windows.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):  # pragma: no cover - pre-3.7 or a pipe
        pass



def _sorted_basenames(root, pattern):
    return sorted(os.path.basename(p) for p in glob.glob(os.path.join(root, pattern)))


def scope(root):
    """Derived from disk, never a typed list. A typed list is a fact with one
    reader that nobody updates -- the exact shape this file exists to catch. It
    also silently excluded guide/ and the READMEs, 38% of the prose corpus and
    the only place in this repository's history where drift was actually
    recorded (a commit titled "correct the guide it drifted from")."""
    return {
        "references": _sorted_basenames(root, "references/*.md"),
        "guides": _sorted_basenames(root, "guide/*.md"),
        "readmes": _sorted_basenames(root, "README*.md"),
    }

# Block names the skill writes into GENERATED files. In this repo's own prose they
# are always cited inline; a line that starts with one is a real heading, which is
# how a wrapped quotation silently becomes a section -- and the seed reference is the
# file that tells an agent to find `## Handoff` and overwrite everything after it.
GENERATED_BLOCKS = [
    "## Status", "## Handoff", "## Decisions", "## Cross-Cutting Decisions",
    "## Open Questions", "## Expected Gray Areas", "## Coverage",
]

NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
}

failures = []
not_run = []          # the checks that did not run for lack of the local vocabulary: counted apart, never among the N of `N checks` nor the failures
names_seen = []       # every check name registered, judged or not run, in order (a plant is judged on the names its `only` text matches)
VOCAB_STATE = "no-loader"   # the local vocabulary for this run, resolved once in main(): present, absent, broken, or no-loader (no _vocab.py beside the checker)
VOCAB_WHY = ""
NOT_RUN_TEXT = "NOT RUN (no local vocabulary)"                             # the loader's own two fixed texts: init_vocabulary refuses a loader that says otherwise
RELEASE_SENTENCE = "a release is never cut by a scanner that did not run"
DESCRIPTION_MAX = 1024
checks_run = 0
# `--parse-cache` (opt-in): None without it, else this run's {(path relative to the root, sha256 of the text): tree} for `Ctx.parse`. The text is
# read on every call, so a file changed during the run is a new key and never served stale; nothing is written to disk. Plug-ins share the tree
# they are handed, which is why plugin_contract refuses ast.NodeTransformer and the two ast helpers that rewrite a tree in place.
parse_cache = None


def check(name, ok, detail=""):
    global checks_run
    checks_run += 1
    names_seen.append(name)
    if ok:
        print("  ✓ %s" % name)
    else:
        print("  ✗ %s" % name)
        if detail:
            for line in detail.rstrip().splitlines():
                print("      " + line)
        failures.append(name)


def check_not_run(name):
    """A check that could not run for lack of the local vocabulary: no pass and no failure, one line, counted apart (never in the N of `N checks`).
    Decided HERE so that no plug-in can forget it: under SDR_RELEASE=1 it is a FAILED check, and it is one too while this run has the vocabulary
    (a copy of the tree that judged without the file its parent holds is a failure, never a quiet count)."""
    if VOCAB_STATE == "present":
        check(name, False, "%s was reported while the local vocabulary is present: a copy of the tree judged without it" % NOT_RUN_TEXT)
    elif VOCAB_STATE != "absent":
        check(name, False, "the local vocabulary could not be judged: %s" % (VOCAB_WHY or VOCAB_STATE))
    elif os.environ.get("SDR_RELEASE") == "1":
        check(name, False, "%s: %s" % (NOT_RUN_TEXT, RELEASE_SENTENCE))
    else:
        names_seen.append(name)
        not_run.append(name)
        print("  - %s: %s" % (NOT_RUN_TEXT, name))


def tree_vocab(root):
    """(vocabulary or None, kind, why) for the tree under check, through ITS OWN scripts/invariants/_vocab.py (so a plant that deletes or breaks
    the loader is judged): kind is present, absent, broken (the list could not be judged), no-loader or bad-loader."""
    path = os.path.join(root, PLUGIN_DIR, "_vocab.py")
    if not os.path.isfile(path):
        return None, "no-loader", "scripts/invariants/_vocab.py does not exist"
    try:
        spec = importlib.util.spec_from_file_location("sdr_vocab_under_check", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - a loader that cannot be imported is a failure, not a skip
        return None, "bad-loader", "_vocab.py cannot be imported: %s" % exc
    try:
        return mod.load(root), "present", ""
    except Exception as exc:  # noqa: BLE001 - the loader's two exceptions are told apart by name: the module is the tree's own
        kind = type(exc).__name__
        if kind == "Absent":
            return None, "absent", ""
        return None, "broken", "the local vocabulary could not be judged: %s" % exc


def tree_vocab_module(root):
    """scripts/invariants/_vocab.py of `root`, loaded by path (for a plant that needs the loader's own helpers)."""
    spec = importlib.util.spec_from_file_location("sdr_vocab_module", os.path.join(root, PLUGIN_DIR, "_vocab.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def plant_not_run(_work):
    """The edit of a plant that needs a word of the local vocabulary on a machine that has none: it is never run (`Ctx.vocab_plant` returns it)."""
    raise RuntimeError("a plant that needs a word of the local vocabulary was run without it")


def read(root, *parts):
    path = os.path.join(root, *parts)
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def strip_fences(text):
    """Blank out fenced code so templates do not read as prose."""
    out, fence = [], False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fence = not fence
            out.append("")
            continue
        out.append("" if fence else line)
    return "\n".join(out)


def headings(text):
    return [m.group(0).rstrip() for m in
            re.finditer(r"^#{1,6} .+$", strip_fences(text), re.M)]


def code_spans(text):
    """Normalised: lines joined first, so a span wrapped across two lines counts once."""
    joined = re.sub(r"\s*\n\s*", " ", strip_fences(text))
    return sorted(re.findall(r"`([^`\n]+)`", joined))


# --------------------------------------------------------------------------


def check_versions(root):
    skill = read(root, "SKILL.md") or ""
    m = re.search(r"^\s*version:\s*\"?([^\"\s]+)", skill, re.M)
    sv = m.group(1) if m else None
    try:
        pv = json.loads(read(root, ".claude-plugin", "plugin.json"))["version"]
        mv = json.loads(read(root, ".claude-plugin", "marketplace.json"))["plugins"][0]["version"]
    except Exception as exc:  # noqa: BLE001
        check("three version declarations agree", False, "could not parse manifests: %s" % exc)
        return
    check("three version declarations agree",
          sv == pv == mv,
          "SKILL.md=%s plugin.json=%s marketplace.json=%s" % (sv, pv, mv))


def check_section_pointers(root):
    """Every quoted section name cited in prose must resolve to a real heading."""
    canonical, texts = set(), {}
    for name in ["SKILL.md"] + [os.path.join("references", r) for r in scope(root)["references"]]:
        text = read(root, name)
        if text is None:
            continue
        texts[name] = text
        for h in headings(text):
            canonical.add(h.lstrip("# ").strip())

    unresolved, split = [], []
    for name, text in texts.items():
        stripped = strip_fences(text)
        for m in re.finditer(r'"([A-Z][^"\n]{6,80})"', stripped):
            cited = m.group(1).strip()
            if cited in canonical:
                continue
            # A citation broken across a newline: the head is a strict prefix of a
            # real heading. That is the shape a name-based lookup cannot find.
            if any(c.startswith(cited) for c in canonical):
                split.append("%s: %r is a prefix of a real section — wrapped citation?"
                             % (name, cited))
            elif re.match(r"^(Step \d|Phase \d|[A-Z][a-z]+ing |When |What |Output |Only )", cited):
                unresolved.append("%s: %r resolves to no heading" % (name, cited))

    check("cited section names resolve", not unresolved, "\n".join(unresolved))
    check("no section name split across lines", not split, "\n".join(split))


def check_generated_blocks_never_start_a_line(root):
    bad = []
    for r in scope(root)["references"]:
        text = read(root, "references", r)
        if text is None:
            continue
        for i, line in enumerate(strip_fences(text).splitlines(), 1):
            for block in GENERATED_BLOCKS:
                if line.rstrip() == block:
                    bad.append("references/%s:%d starts with %r" % (r, i, block))
    check("generated-block names never start a line in references/", not bad, "\n".join(bad))


# The frontmatter grammar (`frontmatter_description`). PyYAML reads some spellings of these words as a null or a boolean (`y` and `n` only by
# the YAML 1.1 type list); the reader refuses every spelling, in any case.
FRONT_NOT_STRINGS = ("null", "y", "n", "yes", "no", "true", "false", "on", "off")
FRONT_LINE = re.compile(r"(  )?([A-Za-z][A-Za-z0-9_-]{0,63}):(?: (.+))?")   # `key: value` or `key:`, at the margin or under exactly two spaces
FRONT_PLAIN = re.compile(r"[A-Za-z][A-Za-z0-9 ._/+-]*")


def _front_char_allowed(c):
    """False for the characters the grammar excludes: a tab and every other C0 control, DEL, the C1 controls (U+0085 among them), U+2028,
    U+2029, U+FEFF, U+FFFE, U+FFFF and the surrogates. True for every other character, assigned or not (private-use and format
    characters among them): this is an exclusion list, not a test of what is printable."""
    o = ord(c)
    return 0x20 <= o <= 0x7E or (0xA0 <= o <= 0xD7FF and o not in (0x2028, 0x2029)) or (0xE000 <= o <= 0xFFFD and o != 0xFEFF) or o >= 0x10000


def _front_value(text):
    """(the string a value of the grammar stands for, "") or (None, the rule it breaks). `text` is everything after `key: `."""
    if text[0] == "'":
        if len(text) < 2 or text[-1] != "'":
            return None, "a single-quoted value closes with `'` as the last character of its line"
        if "'" in text[1:-1].replace("''", ""):
            return None, "an apostrophe inside a single-quoted value is written doubled, and nothing follows the closing quote"
        return text[1:-1].replace("''", "'"), ""
    if text[0] == '"':
        if len(text) < 2 or text[-1] != '"':
            return None, "a double-quoted value closes with `\"` as the last character of its line"
        if '"' in text[1:-1] or "\\" in text[1:-1]:
            return None, "a double-quoted value holds no `\"` and no backslash (write it single-quoted)"
        return text[1:-1], ""
    if not FRONT_PLAIN.fullmatch(text) or text.endswith(" "):
        return None, "an unquoted value starts with a letter, holds only letters, digits, spaces and `._/+-`, and does not end with a space (quote it)"
    if text.lower() in FRONT_NOT_STRINGS:
        return None, "the unquoted word %r is one a YAML loader may read as a null or a boolean (quote it)" % text
    return text, ""


def frontmatter_description(skill):
    """(the string `description` stands for in SKILL.md's frontmatter, "") or (None, "line N: the rule that line breaks").

    Standard library only, and NOT a YAML parser: an allow-list. It accepts the small grammar this repository's SKILL.md frontmatter is
    written in and refuses every frontmatter outside it, valid YAML or not, so an unusual spelling is a failed check and never a length
    (lesson 6 of CLAUDE.md). The grammar:

    - the file's first line is exactly `---` and the frontmatter ends at the next line that is exactly `---` (the text is split at
      every `\\n`, and one `\\r` at the end of a piece is dropped, the last piece included); what follows that line is not read;
    - no character of the frontmatter is one `_front_char_allowed` excludes: no tab, no other control character, no U+2028 or U+2029,
      no U+FEFF, U+FFFE or U+FFFF, no surrogate;
    - every line is `key: value` or `key:` at the left margin, or the same under exactly two spaces, which is allowed only below a
      `key:` line of the margin (no blank line, no comment, nothing else); a key is a letter and up to 63 letters, digits, `_`, `-`;
    - no key is written twice in the same mapping;
    - a value (`_front_value`) is single-quoted (`''` is one apostrophe), double-quoted with no `"` and no backslash inside, or unquoted:
      a letter, then letters, digits, spaces and `._/+-`, not ending with a space, and not a word of `FRONT_NOT_STRINGS` in any case; a quoted value
      closes with the last character of its line;
    - `description` is at the left margin, once, with a quoted value.

    KEYS are not held to the rule of `FRONT_NOT_STRINGS`: `yes:`, `on:`, `null:` are accepted as keys, and a loader reads them as True or
    None. That changes nothing in what the key `description` at the left margin stands for.

    What was measured and what was not: on the frontmatters this accepts, PyYAML 6.0.3's safe loader read the same description in every
    case of the differential the commit that wrote this names; no other loader was compared."""
    lines = [ln[:-1] if ln.endswith("\r") else ln for ln in skill.split("\n")]
    if lines[0] != "---":
        return None, "line 1: the file starts with a line that is exactly `---`"
    end = next((i for i in range(1, len(lines)) if lines[i] == "---"), None)
    if end is None:
        return None, "line 1: the frontmatter ends at a later line that is exactly `---`, and there is none"
    found, seen, under = None, set(), None
    for n, line in enumerate(lines[1:end], 2):
        bad = [c for c in line if not _front_char_allowed(c)]
        if bad:
            return None, "line %d: every character is printable text, and this line holds U+%04X" % (n, ord(bad[0]))
        m = FRONT_LINE.fullmatch(line)
        if not m:
            return None, "line %d: every line is `key: value` or `key:`, at the left margin or under exactly two spaces" % n
        nested, key, text = bool(m.group(1)), m.group(2), m.group(3)
        if nested and under is None:
            return None, "line %d: an indented line is allowed only below a `key:` line of the left margin" % n
        if (under if nested else None, key) in seen:
            return None, "line %d: the key `%s` is written twice in the same mapping" % (n, key)
        seen.add((under if nested else None, key))
        if not nested:
            under = key if text is None else None
        value, why = _front_value(text) if text is not None else (None, "")
        if why:
            return None, "line %d: %s" % (n, why)
        if key == "description" and not nested:
            if text is None or text[0] not in "'\"":
                return None, "line %d: `description` has a quoted value on its own line" % n
            found = value
    if found is None:
        return None, "line %d: the frontmatter has a `description` key at the left margin, and there is none" % (end + 1)
    return found, ""


def check_description_length(root):
    """The Agent Skills spec caps `description` at 1024 characters, and a field
    over a documented limit fails packaging and upload outright rather than being
    truncated. Every release that adds a trigger phrase moves it closer.

    What is measured is the string the value stands for (`frontmatter_description`), in characters, never the rest of the line: the
    rest of the line of a block scalar is its two-character marker, which passed, and of a quoted value it is the quotes and every
    doubled apostrophe too. A frontmatter outside the reader's grammar fails both checks."""
    value, problem = frontmatter_description(read(root, "SKILL.md") or "")
    check("SKILL.md frontmatter is in the small grammar the checker reads (frontmatter_description)", value is not None, problem)
    check("SKILL.md description is within the spec's %d characters" % DESCRIPTION_MAX,
          value is not None and 0 < len(value) <= DESCRIPTION_MAX,
          "not measured: " + problem if value is None else "found %d" % len(value))


def check_rule_count(root):
    skill = read(root, "SKILL.md") or ""
    m = re.search(r"^## Non-negotiable rules$(.*?)^## ", skill, re.M | re.S)
    n = len(re.findall(r"^\d+\. ", m.group(1), re.M)) if m else 0
    check("SKILL.md carries exactly 13 non-negotiable rules", n == 13, "found %d" % n)

    wrong = []
    for name in ["SKILL.md"] + [os.path.join("references", r) for r in scope(root)["references"]]:
        text = read(root, name) or ""
        for mm in re.finditer(r"\b(\w+)\s+(?:non-negotiable\s+)?rules\b", text, re.I):
            word = mm.group(1).lower()
            if word in NUMBER_WORDS and NUMBER_WORDS[word] != 13:
                wrong.append("%s: %r rules" % (name, mm.group(1)))
            elif word.isdigit() and int(word) != 13:
                wrong.append("%s: %r rules" % (name, mm.group(1)))
    check("no file claims a rule count other than 13", not wrong, "\n".join(wrong))


def check_counted_facts(root):
    """Catch 'three states' surviving in one file while another says four."""
    nouns = {
        "ledger states": (r"\b(\w+)\s+(?:legal\s+|possible\s+)?states\b", 4),
        # Anchored on "valid": scope-phase also says "Two dispositions" about the
        # extend-versus-new-section fork, which is a different noun entirely.
        "coverage dispositions": (r"\b(\w+)\s+dispositions\s+are\s+valid\b", 4),
    }
    wrong = []
    for label, (pattern, expected) in nouns.items():
        for r in scope(root)["references"]:
            text = read(root, "references", r) or ""
            for mm in re.finditer(pattern, text, re.I):
                word = mm.group(1).lower()
                val = NUMBER_WORDS.get(word, int(word) if word.isdigit() else None)
                if val is not None and val != expected:
                    line = text[:mm.start()].count("\n") + 1
                    wrong.append("references/%s:%d says %r %s (expected %d)"
                                 % (r, line, mm.group(1), label.split()[-1], expected))
    check("enumerated facts agree across references", not wrong, "\n".join(wrong))


def check_installer_payload(root):
    """What the installers actually copy, versus what prose says they copy."""
    sh = read(root, "install.sh") or ""
    ps = read(root, "install.ps1") or ""

    sh_refs = set(re.findall(r"[\w-]+\.md", re.search(
        r"REQUIRED_REFS=\(([^)]*)\)", sh).group(1))) if "REQUIRED_REFS=(" in sh else set()
    ps_refs = set(re.findall(r"'([\w.-]+\.md)'", re.search(
        r"\$RequiredRefs = @\((.*?)\)", ps, re.S).group(1))) if "$RequiredRefs = @(" in ps else set()
    sh_scr = set(re.findall(r"[\w-]+\.(?:py|js)", re.search(
        r"REQUIRED_SCRIPTS=\(([^)]*)\)", sh).group(1))) if "REQUIRED_SCRIPTS=(" in sh else set()
    ps_scr = set(re.findall(r"'([\w.-]+\.(?:py|js))'", re.search(
        r"\$RequiredScripts = @\((.*?)\)", ps, re.S).group(1))) if "$RequiredScripts = @(" in ps else set()

    check("both installers require the same references",
          sh_refs == ps_refs, "sh=%s ps1=%s" % (sorted(sh_refs), sorted(ps_refs)))
    check("both installers require the same runtime scripts",
          sh_scr == ps_scr, "sh=%s ps1=%s" % (sorted(sh_scr), sorted(ps_scr)))

    on_disk = set(scope(root)["references"])
    check("every references/ file is required by the installers",
          on_disk == sh_refs,
          "on disk but not required: %s" % sorted(on_disk - sh_refs))

    # The prose that claims what reaches a user's disk. It said "SKILL.md and
    # references/" for a whole release after scripts/ started shipping.
    stale = []
    for name in ["SKILL.md"] + [os.path.join("references", r) for r in scope(root)["references"]]:
        text = read(root, name) or ""
        for mm in re.finditer(r"copy only `?SKILL\.md`?[^.\n]*", text):
            if "scripts" not in mm.group(0):
                line = text[:mm.start()].count("\n") + 1
                stale.append("%s:%d %r" % (name, line, mm.group(0)[:70]))
    check("payload claims mention scripts/ now that it ships", not stale, "\n".join(stale))

    for scr in sorted(sh_scr):
        check("required runtime script exists: %s" % scr,
              os.path.isfile(os.path.join(root, "scripts", scr)))


def check_trilingual_parity(root, folder, names, label):
    texts = {n: read(root, folder, n) if folder else read(root, n) for n in names}
    if any(t is None for t in texts.values()):
        check("%s: all three files present" % label, False)
        return
    base = names[0]
    hs = {n: headings(t) for n, t in texts.items()}
    check("%s: heading counts match" % label,
          len({len(v) for v in hs.values()}) == 1,
          " ".join("%s=%d" % (n, len(v)) for n, v in hs.items()))
    cs = {n: code_spans(t) for n, t in texts.items()}
    for n in names[1:]:
        only_base = sorted(set(cs[base]) - set(cs[n]))
        only_n = sorted(set(cs[n]) - set(cs[base]))
        check("%s: code spans identical (%s vs %s)" % (label, base, n),
              not only_base and not only_n,
              ("only in %s: %s\nonly in %s: %s"
               % (base, only_base[:6], n, only_n[:6])) if (only_base or only_n) else "")


def seed_reference(root):
    """([the seed reference's name] or [], problem or None): the seed reference is `references/seed-phase.md`. A tree without it is a
    failure: a check that cannot find what it judges never passes."""
    if not os.path.isfile(os.path.join(root, "references", "seed-phase.md")):
        return [], "no seed reference exists (no references/seed-phase.md)"
    return ["seed-phase.md"], None


def seed_files(root):
    """The seed's file pair, derived from its own forwarding stub rather than
    typed. The seed reference carries a `## Steps N-M — ...` heading whose body
    links the file the rest moved to; following that link is how the pair stays
    correct if it is ever split differently. The reference is `references/seed-phase.md` (`seed_reference`)."""
    names, _problem = seed_reference(root)
    if not names:
        return []
    pair = [names[0]]
    text = strip_fences(read(root, "references", names[0]) or "")
    # Plural AND a range: `Steps?` with an optional s also matches `## Step 1`,
    # which silently captured the wrong section's body.
    m = re.search(r"^## Steps \d+\s*[-–]\s*\d+ [^\n]*\n(.*?)(?=^#{1,6} |\Z)",
                  text, re.M | re.S)
    if m:
        for link in re.findall(r"\(([\w.-]+\.md)\)", m.group(1)):
            if link not in pair:
                pair.append(link)
    return pair


def check_step_numbering(root):
    """The seed is one procedure across two files. Overlapping or missing step
    numbers is what a split gets wrong, and every bare `Step N` inside either
    file resolves by that numbering. Scoped to the seed's own pair — the other
    references have their own independent Step 1..N and must not be mixed in."""
    pair = seed_files(root)
    _names, problem = seed_reference(root)
    if problem:
        check("the seed's steps exist exactly once across its files", False, problem)
        return
    if len(pair) < 2:
        check("the seed's steps exist exactly once across its files", False,
              "%s has no `## Steps N-M` stub naming where the rest live" % pair[0])
        return
    got = {}
    for name in pair:
        text = read(root, "references", name) or ""
        for m in re.finditer(r"^## Step (\d+) — ", strip_fences(text), re.M):
            got.setdefault(int(m.group(1)), []).append(name)
    dupes = ["Step %d in %s" % (k, " and ".join(v)) for k, v in sorted(got.items()) if len(v) > 1]
    top = max(got) if got else 0
    missing = [n for n in range(1, top + 1) if n not in got]
    check("the seed's steps 1-%d exist exactly once across %s" % (top, " + ".join(pair)),
          bool(got) and not dupes and not missing,
          ("duplicated: %s\n" % "; ".join(dupes) if dupes else "")
          + ("missing: %s" % ", ".join(map(str, missing)) if missing else ""))


def check_step_pointers(root):
    """A citation of the form `<file>.md ... Step N` must land in a file that
    defines Step N.

    Each reference numbers its own steps from 1, so the namespaces are per-file
    — a naive global map reports `decompose-phase.md Step 8` as wrong merely
    because another file also has a Step 8. The one exception is the seed, whose
    numbering runs continuously across its pair (see `seed_files`), so a pointer
    into either half resolves against both.

    This is the class no registry covers: nobody has to have written the fact
    down beforehand. It is what a moved definition leaves behind, and it appeared
    for real when Steps 8-10 left the seed reference."""
    files = ["SKILL.md"] + [os.path.join("references", r) for r in scope(root)["references"]]
    defines = {}
    for f in files:
        base = os.path.basename(f)
        text = strip_fences(read(root, f) if f == "SKILL.md" else read(root, "references", base) or "")
        defines[base] = {int(m.group(1))
                         for m in re.finditer(r"^#{2,4} Step (\d+)\b", text or "", re.M)}
    pair = seed_files(root)
    shared = set().union(*(defines.get(b, set()) for b in pair)) if len(pair) > 1 else set()
    for b in pair:
        if b in defines:
            defines[b] = defines[b] | shared

    bad = []
    for f in files:
        base = os.path.basename(f)
        raw = read(root, f) if f == "SKILL.md" else read(root, "references", base)
        joined = re.sub(r"\s*\n\s*", " ", strip_fences(raw or ""))
        # Tight on purpose: only a deliberate pointer, not any prose that happens
        # to name a file and a step in the same clause. "`SKILL.md`'s frontmatter,
        # resolved as Step 5" names this file's own Step 5, not one in SKILL.md.
        for m in re.finditer(r"([\w.-]+\.md)`?(?:'s)?[\s,)]{1,3}Step (\d+)\b", joined):
            target, n = m.group(1), int(m.group(2))
            if target in defines and n not in defines[target]:
                where = [k for k, v in defines.items() if n in v and k != target]
                bad.append("%s cites `%s Step %d`, which it does not define%s"
                           % (base, target, n,
                              " (it is in %s)" % ", ".join(sorted(where)) if where else ""))
    check("every `<file> Step N` pointer lands", not bad, "\n".join(sorted(set(bad))))


def check_pipeline_config_keys(root):
    """The roles `models` may name are written in three places and must be the same set: MODEL_ROLES in
    plan-pipeline.py (what the planner accepts), the modelFor('<role>') calls in roadmap-pipeline.js (what the
    pipeline looks up) and the sentence in handover-prompt.md Step 10 that tells the user which roles exist.
    A role the planner accepts and the pipeline never reads is a setting that does nothing, which is the failure
    the planner's unknown-key checks exist to prevent; a review of 3.41.0 found no check tied them."""
    py = read(root, "scripts", "plan-pipeline.py") or ""
    js = read(root, "scripts", "roadmap-pipeline.js") or ""
    hp = read(root, "references", "handover-prompt.md") or ""
    m = re.search(r"^MODEL_ROLES\s*=\s*\(([^)]*)\)", py, re.M)
    planner = set(re.findall(r"\"(\w+)\"", m.group(1))) if m else set()
    used = set(re.findall(r"modelFor\('(\w+)'\)", js))
    # the repairer is a builder, the triage checker a verifier, the triage merger a merger: they reuse a role's key
    documented = {r for r in planner if re.search(r"`%s`" % re.escape(r), hp)}
    problems = []
    if not planner:
        problems.append("read no MODEL_ROLES from plan-pipeline.py")
    if planner - used:
        problems.append("the planner accepts %s but roadmap-pipeline.js never looks them up" % ", ".join(sorted(planner - used)))
    if used - planner:
        problems.append("roadmap-pipeline.js looks up %s but the planner refuses them" % ", ".join(sorted(used - planner)))
    if planner - documented:
        problems.append("handover-prompt.md does not name the role(s) %s" % ", ".join(sorted(planner - documented)))
    check("the roles `models` accepts are the roles the pipeline reads and Step 10 names", not problems, "\n".join(problems))


def check_upgrade_notes(root):
    """references/upgrade-notes.md has a row for every release since 3.37.0. It is what an upgrade tells a person
    about what changed by itself, and a table that stops one release short tells them nothing about the newest one;
    the CHANGELOG is the list of releases, so the table is held to it."""
    notes = read(root, "references", "upgrade-notes.md") or ""
    log = read(root, "CHANGELOG.md") or ""
    versions = re.findall(r"^## (\d+\.\d+\.\d+) ", log, re.M)

    def key(v): return tuple(int(x) for x in v.split("."))
    wanted = [v for v in versions if key(v) >= (3, 37, 0)]
    missing = [v for v in wanted if not re.search(r"^\| %s \|" % re.escape(v), notes, re.M)]
    check("upgrade-notes.md has a row for every release since 3.37.0",
          bool(notes) and bool(wanted) and not missing,
          "no upgrade-notes.md" if not notes else "no release found in CHANGELOG.md" if not wanted else "no row for: " + ", ".join(missing))


CONST_RE = re.compile(r"^[A-Z][A-Z0-9_]{2,}$")


PLUGIN_DIR = os.path.join("scripts", "invariants")
PLANT_CAP = 200  # plants taken from one plug-in: a plants() that never ends must not hang the run
# The ceiling of one `--plugin-jobs` child, in seconds: 2.5 x the slowest plug-in of `python3 -B scripts/check-consistency.py --timing` run
# on 2026-11-27 under load (load average 35-56 on 32 CPUs): scrub, 41.957 s, so 104.9, rounded up. A child past it is killed with its group and
# is one failed check. No flag or variable changes it.
PLUGIN_TIMEOUT_S = 105


def _invariant_files(root):
    """Every .py file of scripts/invariants/, helpers (a leading underscore) included: the orphan check reads them all."""
    d = os.path.join(root, PLUGIN_DIR)
    return sorted(f for f in os.listdir(d) if f.endswith(".py") and os.path.isfile(os.path.join(d, f))) if os.path.isdir(d) else []


def _script_files(root):
    """Every file directly under scripts/ (the hooks/ folder is a directory and is judged by its own row)."""
    d = os.path.join(root, "scripts")
    return sorted(f for f in os.listdir(d) if os.path.isfile(os.path.join(d, f))) if os.path.isdir(d) else []


def check_no_orphan_constants(root):
    """Every module-level constant in scripts/*.py and scripts/invariants/*.py must be READ somewhere in them.

    This is the only check here aimed at the disease rather than a symptom. Two
    declarative tables shipped in this repository with zero readers: this file's
    own COUNTED_FACTS, and check-roadmap.py's DIMENSIONS -- which also listed
    seven entries where SKILL.md rule 7 names six, so a wrong fact sat in the
    tree inside a table nobody consulted. A constant with no reader is a fact
    that cannot be wrong loudly, and it is exactly how a registry rots.

    A read is an `ast` name load that RESOLVES to the module-level binding (a function parameter, a comprehension or
    loop target, a local assignment or an import inside a scope hides it, unless the scope says `global NAME`), or an
    attribute load (`mod.NAME`), in any scanned file: a mention in a comment or a docstring is not one, and a shared
    module's constant is read by the script that imports it. The scanned set is scripts/*.py, scripts/invariants/*.py and
    every .py under scripts/fixtures/ (data files are not Python and are skipped). A file that cannot be parsed is a
    failure, not a skip (CLAUDE.md lesson 6)."""
    declared, loads, problems = [], set(), []
    sources = [(f, ("scripts", f)) for f in _script_files(root) if f.endswith(".py")]
    sources += [(os.path.join("invariants", f), ("scripts", "invariants", f)) for f in _invariant_files(root)]
    sources += [(rel, ("scripts",) + tuple(rel.split("/"))) for rel in _fixture_py_files(root)]
    for f, parts in sources:
        try:
            tree = ast.parse(read(root, *parts) or "", filename=f)
        except (SyntaxError, ValueError, UnicodeDecodeError) as exc:
            problems.append("%s: cannot be parsed (%s), so its constants were not judged"
                            % (f, getattr(exc, "msg", None) or exc))
            continue
        for node in tree.body:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
            flat = [e for t in targets for e in (t.elts if isinstance(t, (ast.Tuple, ast.List)) else [t])]
            declared += [(f, t.id) for t in flat if isinstance(t, ast.Name) and CONST_RE.match(t.id)]
        loads |= _module_loads(tree)
    problems += ["%s: %s is declared and read by no script" % (f, n) for f, n in declared if n not in loads]
    check("no script declares a constant no script reads", not problems, "\n".join(problems))


def _fixture_py_files(root):
    """Every .py under scripts/fixtures/, as a path relative to scripts/ with forward slashes (no __pycache__)."""
    base = os.path.join(root, "scripts", "fixtures")
    out = []
    for d, dirs, files in os.walk(base):
        dirs[:] = sorted(x for x in dirs if x != "__pycache__")
        out += [os.path.relpath(os.path.join(d, f), os.path.join(root, "scripts")).replace(os.sep, "/") for f in sorted(files) if f.endswith(".py")]
    return out


_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def _bound_names(node):
    """Names bound in the scope of `node` itself (parameters, targets, imports, def/class names), not in nested scopes."""
    names, globs = set(), set()
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        a = node.args
        names |= {x.arg for x in a.posonlyargs + a.args + a.kwonlyargs}
        names |= {x.arg for x in (a.vararg, a.kwarg) if x}
    if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
        for g in node.generators:
            for n in ast.walk(g.target):
                if isinstance(n, ast.Name):
                    names.add(n.id)
    stack = list(ast.iter_child_nodes(node)) if not isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)) else []
    while stack:
        n = stack.pop()
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(n.name)
            continue
        if isinstance(n, _SCOPES):
            continue
        if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            names.add(n.id)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            names |= {(a.asname or a.name.split(".")[0]) for a in n.names}
        elif isinstance(n, ast.ExceptHandler) and n.name:
            names.add(n.name)
        elif isinstance(n, ast.Global):
            globs |= set(n.names)
        elif isinstance(n, (ast.MatchAs, ast.MatchStar)) and n.name:
            names.add(n.name)
        elif isinstance(n, ast.MatchMapping) and n.rest:
            names.add(n.rest)
        stack.extend(ast.iter_child_nodes(n))
    return names - globs


def _module_loads(tree):
    """The names an `ast` tree loads that resolve to the module level, plus every attribute load."""
    loads = set()

    def visit(node, outer, here):
        # `outer` is what a function nested here sees (class bodies excluded), `here` is what this scope's own code sees.
        if isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Load) and node.id not in here:
                loads.add(node.id)
            return
        if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
            loads.add(node.attr)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            if not isinstance(node, ast.Lambda):
                for d in node.decorator_list + ([node.returns] if node.returns else []):
                    visit(d, outer, here)
            a = node.args
            for d in a.defaults + [x for x in a.kw_defaults if x]:
                visit(d, outer, here)
            inner = outer | _bound_names(node)
            for ch in (node.body if isinstance(node.body, list) else [node.body]):
                visit(ch, inner, inner)
            return
        if isinstance(node, ast.ClassDef):
            for d in node.decorator_list + node.bases + [k.value for k in node.keywords]:
                visit(d, outer, here)
            inside = here | _bound_names(node)
            for ch in node.body:
                visit(ch, outer, inside)
            return
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            inner = here | _bound_names(node)
            for i, g in enumerate(node.generators):
                visit(g.iter, outer if i == 0 else outer | inner, here if i == 0 else inner)
                for c in g.ifs:
                    visit(c, inner, inner)
            for ch in ([node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]):
                visit(ch, inner, inner)
            return
        for ch in ast.iter_child_nodes(node):
            visit(ch, outer, here)

    visit(tree, frozenset(), frozenset())
    return loads


GATE_SCAN = "grep -l -e 'add_argument(\"--selftest\"' \"$REPO_ROOT\"/scripts/*.py"
GATE_FEED = "done < <(" + GATE_SCAN + " | sort)"
LAYER_RE = re.compile(r"^\s*(?:#|//)?\s*Layer: maintainer\s*$", re.M)


def _installer_lists(root):
    sh = read(root, "install.sh") or ""
    ps = read(root, "install.ps1") or ""
    m = re.search(r"REQUIRED_SCRIPTS=\(([^)]*)\)", sh)
    sh_scr = set(m.group(1).split()) if m else set()
    m = re.search(r"\$RequiredScripts = @\((.*?)\)", ps, re.S)
    ps_scr = set(re.findall(r"'([^']+)'", m.group(1))) if m else set()
    return sh_scr, ps_scr


def _is_maintainer(root, f):
    head = "\n".join((read(root, "scripts", f) or "").splitlines()[:40])
    return bool(LAYER_RE.search(head))


def check_gate_loop(root):
    """The release gate's self-test loop is generated from disk, and this reads bump-version.sh itself.

    A check that read the same glob as the loop could never find a script the loop lacks, so the loop's own
    source is what is judged: between its markers there is no literal script name, and the disk scan is there."""
    sh = read(root, "scripts", "bump-version.sh") or ""
    m = re.search(r"# selftest-loop:begin\n(.*?)# selftest-loop:end", sh, re.S)
    body = m.group(1) if m else ""
    code = "\n".join(l for l in body.splitlines() if not l.lstrip().startswith("#"))
    names = sorted(set(re.findall(r"[\w-]+\.(?:py|js|mjs|sh)\b", code)))
    check("the release gate's self-test loop names no script", bool(body) and not names,
          "no selftest-loop:begin/end block in scripts/bump-version.sh" if not body
          else "literal script names in the loop: " + ", ".join(names))
    check("the release gate's self-test loop scans scripts/*.py for --selftest", GATE_FEED in code,
          "the loop does not feed itself with exactly: " + GATE_FEED)


def _loop_scan_command(root):
    """The scan command exactly as scripts/bump-version.sh feeds the loop (text between `< <(` and ` | sort)`)."""
    sh = read(root, "scripts", "bump-version.sh") or ""
    m = re.search(r"# selftest-loop:begin\n(.*?)# selftest-loop:end", sh, re.S)
    f = re.search(r"done < <\((.*) \| sort\)", m.group(1) if m else "")
    return f.group(1) if f else ""


def _run_loop_scan(root, cmd):
    out = subprocess.run(["bash", "-c", cmd], env=dict(os.environ, REPO_ROOT=root), capture_output=True, text=True).stdout
    return {os.path.basename(x) for x in out.split()}


def check_selftest_scan_vs_disk(root):
    """The loop's scan against the disk: the scripts it matches are the scripts that carry a `--selftest` string
    constant in code (an ast constant, never a docstring or comment). One that offers the flag by single quotes,
    sys.argv or another route and is outside the scan would never run in a release."""
    cmd = _loop_scan_command(root)
    scanned = _run_loop_scan(root, cmd) if cmd else set()
    offers, bad = set(), []
    for f in _script_files(root):
        if not f.endswith(".py"):
            continue
        try:
            tree = ast.parse(read(root, "scripts", f) or "")
        except SyntaxError:
            bad.append("scripts/%s does not parse, so its --selftest cannot be judged" % f)
            continue
        docs = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                and n.body and isinstance(n.body[0], ast.Expr)}
        if any(isinstance(n, ast.Constant) and n.value == "--selftest" and id(n) not in docs for n in ast.walk(tree)):
            offers.add(f)
    bad += ["scripts/%s offers --selftest in code and the release gate's scan does not match it" % f for f in sorted(offers - scanned)]
    bad += ["the release gate's scan matches scripts/%s, which has no --selftest string constant in code" % f for f in sorted(scanned - offers)]
    check("the release gate's scan matches exactly the scripts that offer --selftest", bool(cmd) and bool(scanned) and not bad,
          "\n".join(bad) or "could not extract the scan from scripts/bump-version.sh")


def check_script_layers(root):
    """Every scripts/* file is shipped (in REQUIRED_SCRIPTS) or declares itself `Layer: maintainer`, and the
    installers' lists are what the disk says."""
    sh_scr, ps_scr = _installer_lists(root)
    files = _script_files(root)
    bad = []
    for f in files:
        maint = _is_maintainer(root, f)
        if f not in sh_scr and not maint:
            bad.append("scripts/%s is in neither REQUIRED_SCRIPTS nor carries a `Layer: maintainer` header line" % f)
        if f in sh_scr and maint:
            bad.append("scripts/%s is in REQUIRED_SCRIPTS and also says `Layer: maintainer`" % f)
    check("every script is shipped or declares `Layer: maintainer`", bool(files) and bool(sh_scr) and not bad,
          "\n".join(bad) or "read no scripts or no REQUIRED_SCRIPTS")
    shipped = {f for f in files if not _is_maintainer(root, f)}
    drift = (["install.sh lists %s, which is not on disk as a shipped script" % f for f in sorted(sh_scr - shipped)]
             + ["install.ps1 lists %s, which is not on disk as a shipped script" % f for f in sorted(ps_scr - shipped)]
             + ["%s is a shipped script on disk and install.sh does not list it" % f for f in sorted(shipped - sh_scr)]
             + ["%s is a shipped script on disk and install.ps1 does not list it" % f for f in sorted(shipped - ps_scr)])
    check("the shell and PowerShell script lists are the shipped scripts on disk", bool(shipped) and not drift, "\n".join(drift))


def check_script_tables(root):
    """CLAUDE.md's table has a row for every script on disk and none for a script that is not there;
    CONTRIBUTING.md's `scripts/` row names only scripts that exist."""
    claude = read(root, "CLAUDE.md") or ""
    rows = re.findall(r"^\| `scripts/([^`]+)` \|", claude, re.M)
    files = _script_files(root)
    bad = (["CLAUDE.md has a row for scripts/%s, which does not exist" % r for r in rows if not os.path.isfile(os.path.join(root, "scripts", r))]
           + ["CLAUDE.md has no row for scripts/%s" % f for f in files if f not in rows])
    check("CLAUDE.md's script table agrees with scripts/", bool(rows) and not bad, "\n".join(bad) or "no script rows in CLAUDE.md")
    contrib = read(root, "CONTRIBUTING.md") or ""
    m = re.search(r"^\| `scripts/` \|(.*)$", contrib, re.M)
    named = re.findall(r"`([\w-]+\.(?:py|js|mjs))`", m.group(1)) if m else []
    ghost = ["CONTRIBUTING.md names %s, which is not in scripts/" % n for n in named if n not in files]
    check("CONTRIBUTING.md's script row names only scripts that exist", bool(named) and not ghost,
          "\n".join(ghost) or "no `scripts/` row in CONTRIBUTING.md")
    shipped = [f for f in files if not _is_maintainer(root, f)]
    absent = ["CONTRIBUTING.md's `scripts/` row does not name the shipped script %s" % f for f in shipped if f not in named]
    check("CONTRIBUTING.md's script row names every shipped script", bool(named) and not absent,
          "\n".join(absent) or "no `scripts/` row in CONTRIBUTING.md")


class Ctx:
    """What an invariant plug-in is handed: the repository root and the checker's own helpers (Table 3 of the lane plan).

    A plug-in registers its verdicts through `check` and reads the tree through `read`, `script_files`, `parse`;
    it never prints its own `ok`, because only a call to `check` is counted."""

    def __init__(self, root):
        self.root = root

    @property
    def scrub_error(self):
        """'' when git's environment was scrubbed (or this checker has no sdrlib.py to do it with); else why the load failed."""
        return SCRUB_ERROR

    def check(self, name, ok, detail=""):
        check(name, ok, detail)

    @property
    def vocab_state(self):
        """The local vocabulary for this run: present, absent, broken or no-loader."""
        return VOCAB_STATE

    def vocab(self, name):
        """The ONE door to the local vocabulary for the check `name`: the Vocabulary of the tree under check, or None after `name` was registered
        here (NOT RUN when there is none; FAILED when it is broken, when the loader is missing or does not import, in a release, or when this run
        has the vocabulary and the tree under check does not)."""
        vocab, kind, why = tree_vocab(self.root)
        if kind == "present":
            return vocab
        if kind == "absent":
            check_not_run(name)
        else:
            check(name, False, why)
        return None

    def not_run(self, name):
        """Register `name` as NOT RUN (for a plug-in whose own child said so); the same rules as `vocab` apply."""
        check_not_run(name)

    def vocab_plant(self, name, build, expect_fail, only):
        """A plant whose edit needs a word: `build(vocabulary)` returns the edit. Without the vocabulary the row is a NOT RUN row, never a plant
        built on an invented token (it would survive, and the run would be red for the wrong reason)."""
        vocab, _kind, _why = tree_vocab(self.root)
        return (name, plant_not_run if vocab is None else build(vocab), expect_fail, only)

    def read(self, *parts):
        """The text of a repo file, None when it is missing. A file that is not UTF-8 is one failed check and None."""
        try:
            return read(self.root, *parts)
        except (UnicodeDecodeError, OSError) as exc:
            check("cannot read %s" % "/".join(parts), False, "%s: %s" % (type(exc).__name__, exc))
            return None

    def script_files(self):
        return _script_files(self.root)

    def strip_fences(self, text):
        return strip_fences(text)

    def parse(self, rel):
        """The `ast` of a repo file; a file that is missing or does not parse is one failed check and None (lesson 6:
        a unit that could not be read is a failure, never a silence). Under `--parse-cache` a tree already built from the same path and the
        same text (sha256) in this run is returned again; the text is read every time, and a failure is never cached, so the lines are the same."""
        text = self.read(*rel.split("/"))
        if text is None:
            check("cannot read %s" % rel, False, "no such file")
            return None
        key = (rel, hashlib.sha256(text.encode("utf-8")).hexdigest()) if parse_cache is not None else None
        if key is not None and key in parse_cache:
            return parse_cache[key]
        try:
            tree = ast.parse(text, filename=rel)
        except (SyntaxError, ValueError) as exc:
            check("cannot parse %s" % rel, False, "%s" % exc)
            return None
        if key is not None:
            parse_cache[key] = tree
        return tree


def load_plugins(root):
    """[(name, module_or_None, error_text)] for scripts/invariants/*.py in file-name order. A file whose name starts
    with `_` is a helper and is not loaded here. An import that fails is returned as an error, never skipped."""
    d = os.path.join(root, PLUGIN_DIR)
    out = []
    if not os.path.isdir(d):
        return out
    sys.dont_write_bytecode = True
    for f in sorted(os.listdir(d)):
        if not f.endswith(".py") or f.startswith("_") or not os.path.isfile(os.path.join(d, f)):
            continue
        name = f[:-3]
        saved_path = list(sys.path)
        try:
            spec = importlib.util.spec_from_file_location("sdr_invariant_" + name, os.path.join(d, f))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            out.append((name, mod, ""))
        except (Exception, SystemExit) as exc:  # noqa: BLE001 - a plug-in that cannot import is a failed check, not a crash
            out.append((name, None, "%s: %s" % (type(exc).__name__, exc)))
        finally:
            sys.path[:] = saved_path
    return out


def _bad_copy(entry):
    """Why one COPY entry is not a relative path that stays inside the tree, or ''."""
    if not isinstance(entry, str) or not entry:
        return "%r is not a path string" % (entry,)
    if "\\" in entry or "\0" in entry or entry.startswith("~") or ".." in entry.split("/"):
        return "%r holds a backslash, a NUL, a leading ~ or a `..` component" % entry
    norm = os.path.normpath(entry)
    if norm == ".":
        return "%r is the tree itself, not a path inside it" % entry
    if os.path.isabs(entry) or os.path.isabs(norm) or norm == ".." or norm.startswith(".." + os.sep) or norm.startswith("../"):
        return "%r is not a relative path inside the tree" % entry
    return ""


def plugin_plants(mod, root):
    """([(name, edit, expect_fail, only)], [problem]) for one loaded plug-in: plants() must exist, return at least one
    well-formed 4-tuple, and COPY must be a tuple of relative paths that stay inside the tree. Any exception or exit
    raised by the plug-in's code is a problem, never a crash."""
    problems, listed = [], []
    copy = mod.COPY if hasattr(mod, "COPY") else ()
    if not isinstance(copy, (tuple, list)):
        problems.append("COPY must be a tuple of relative paths, not %s" % type(copy).__name__)
    else:
        problems += [w for w in (_bad_copy(c) for c in copy) if w]
    if not callable(getattr(mod, "plants", None)):
        problems.append("it defines no plants(ctx): the plug-in is never shown to fail")
        return listed, problems
    saved_path = list(sys.path)
    try:
        raw = list(itertools.islice(mod.plants(Ctx(root)), PLANT_CAP + 1))
        if len(raw) > PLANT_CAP:
            problems.append("plants(ctx) yields more than %d plants (an endless generator?)" % PLANT_CAP)
            raw = raw[:PLANT_CAP]
    except (Exception, SystemExit) as exc:  # noqa: BLE001
        problems.append("plants(ctx) raised %s: %s" % (type(exc).__name__, exc))
        raw = []
    finally:
        sys.path[:] = saved_path
    if not raw and not any("plants(ctx) raised" in w for w in problems):
        problems.append("plants(ctx) returns no plant: at least one is required")
    for i, item in enumerate(raw):
        ok = (isinstance(item, (tuple, list)) and len(item) == 4 and isinstance(item[0], str) and callable(item[1])
              and isinstance(item[2], bool) and (item[3] is None or isinstance(item[3], str)))
        if ok:
            listed.append(tuple(item))
        else:
            problems.append("plant %d is not (name: str, edit: callable, expect_fail: bool, only: str or None): %r" % (i, item))
    return listed, problems


def run_plugins(root, only=None, jobs=1):
    """Run every plug-in (or only the one named) and return [(name, seconds)]. A plug-in that did not load, has no
    `run`, raised, or registered no check is one failed check named `invariant plug-in <name> ...`.

    With `jobs` of 2 or more (`--plugin-jobs N`, never with `only`) each plug-in runs in a child process of this script (`--plugin-child
    NAME`, N at a time, each in a process group of its own under PLUGIN_TIMEOUT_S) and its lines are printed here in file-name order, so the
    output is the serial one; `_take_child` says what a child owes."""
    plugins = load_plugins(root)
    check("invariant plug-ins found in %s" % PLUGIN_DIR.replace(os.sep, "/"), bool(plugins),
          "no plug-in file in %s: every invariant beyond the core would be skipped in silence" % PLUGIN_DIR)
    if jobs >= 2 and only is None:
        return _run_plugins_parallel(root, [name for name, _mod, _err in plugins], jobs)
    timings = []
    for name, mod, err in plugins:
        if only is not None and name != only:
            continue
        started = time.monotonic()
        _run_one_plugin(root, name, mod, err)
        timings.append((name, time.monotonic() - started))
    return timings


def _run_one_plugin(root, name, mod, err):
    """One plug-in's body, with the checks the core owes it (it loaded, it has `run`, it did not raise, it registered a check, its plants
    and COPY are well formed): the same in this process and in a `--plugin-child`."""
    before = checks_run + len(not_run)
    if mod is None:
        check("invariant plug-in %s failed to import" % name, False, err)
    elif not callable(getattr(mod, "run", None)):
        check("invariant plug-in %s has no run(ctx)" % name, False, "a plug-in defines run(ctx) and plants(ctx)")
    else:
        saved_path = list(sys.path)
        try:
            mod.run(Ctx(root))
        except (Exception, SystemExit) as exc:  # noqa: BLE001 - an exit() in a plug-in must not end the whole run
            check("invariant plug-in %s raised" % name, False, "%s: %s" % (type(exc).__name__, exc))
        finally:
            sys.path[:] = saved_path
        if checks_run + len(not_run) == before:
            check("invariant plug-in %s registered no check" % name, False,
                  "run(ctx) returned without calling ctx.check: a plug-in that judges nothing is not a pass")
        _listed, bad = plugin_plants(mod, root)
        check("invariant plug-in %s lists well-formed plants and a valid COPY" % name, not bad, "\n".join(bad))


def plugin_child(root, name):
    """`--plugin-child NAME`: that plug-in's body exactly as `run_plugins` runs it, then the verdict line `plug-in NAME: N checks, F failed, K
    not run` as the last line, flushed; exit 1 when F >= 1, else 0 (2 when no plug-in has that name: no verdict line)."""
    for pname, mod, err in load_plugins(root):
        if pname == name:
            _run_one_plugin(root, pname, mod, err)
            print(CHILD_VERDICT % (name, checks_run, len(failures), len(not_run)))
            sys.stdout.flush()
            return 1 if failures else 0
    print("no such invariant plug-in: %s" % name, file=sys.stderr)
    return 2


CHILD_VERDICT = "plug-in %s: %d checks, %d failed, %d not run"
CHILD_VERDICT_RE = re.compile(r"plug-in (.+): (\d+) checks, (\d+) failed, (\d+) not run")


def _plugin_child_argv(root, name):
    """The command of one child: this script again, `python3 -B` like its parent, on the same root, with `--parse-cache` when this run has it."""
    return ([sys.executable, "-B", os.path.abspath(__file__), "--root", root, "--plugin-child", name]
            + (["--parse-cache"] if parse_cache is not None else []))


def _run_plugins_parallel(root, names, jobs):
    """Every plug-in in a child, `jobs` at a time; then each child's lines in file-name order through `_take_child`. [(name, seconds)]."""
    results = {}

    def one(name):
        started = time.monotonic()
        try:
            got = _run_group(_plugin_child_argv(root, name), PLUGIN_TIMEOUT_S)
        except OSError as exc:
            got = ("start", "", "could not be started: %s" % exc)
        results[name] = got + (time.monotonic() - started,)
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        list(pool.map(one, names))
    timings = []
    for name in names:
        rc, out, err, secs = results[name]
        _take_child(name, rc, out, err)
        timings.append((name, secs))
    return timings


def judge_child(name, rc, out):
    """(the child's lines without its verdict line, [(kind, check name)] in order, what is wrong or ""). `rc` is the exit code, None when the
    child passed PLUGIN_TIMEOUT_S (its group was killed), "start" when it could not be started. What is wrong is the first of: it passed its
    ceiling; it printed no verdict line; its output is cut (no newline at the end); the verdict is not its last non-empty line (or there are
    two); the verdict's counts differ from the lines printed; it exited other than 0 with F = 0 or other than 1 with F >= 1."""
    cut = bool(out) and not out.endswith("\n")
    lines = out.split("\n")
    if not cut:
        lines = lines[:-1]
    at = [i for i, ln in enumerate(lines) if CHILD_VERDICT_RE.fullmatch(ln) and CHILD_VERDICT_RE.fullmatch(ln).group(1) == name]
    body = [ln for i, ln in enumerate(lines) if not at or i != at[-1]]
    seen = []
    for ln in body:
        if ln.startswith("  ✓ "):
            seen.append(("pass", ln[4:]))
        elif ln.startswith("  ✗ "):
            seen.append(("fail", ln[4:]))
        elif ln.startswith("  - %s: " % NOT_RUN_TEXT):
            seen.append(("not run", ln[len("  - %s: " % NOT_RUN_TEXT):]))
    printed = (sum(1 for k, _n in seen if k != "not run"), sum(1 for k, _n in seen if k == "fail"), sum(1 for k, _n in seen if k == "not run"))
    if rc == "start":
        return body, seen, "it could not be started"
    if rc is None:
        return body, seen, "it passed its ceiling of %s s, and its process group was killed" % PLUGIN_TIMEOUT_S
    if not at:
        return body, seen, "it printed no verdict line"
    if cut:
        return body, seen, "its output is cut: the last line has no newline"
    last = max(i for i, ln in enumerate(lines) if ln.strip())
    if len(at) > 1 or last != at[-1]:
        return body, seen, "its verdict line is not its last non-empty line"
    counts = tuple(int(x) for x in CHILD_VERDICT_RE.fullmatch(lines[at[-1]]).groups()[1:])
    if counts != printed:
        return body, seen, "its verdict counts %d checks, %d failed, %d not run and it printed %d, %d, %d" % (counts + printed)
    if rc != (1 if counts[1] else 0):
        return body, seen, "it exited %s with %d failed" % (rc, counts[1])
    return body, seen, ""


def _take_child(name, rc, out, err):
    """Print one child's lines (its verdict line consumed, every other line unchanged), feed its checks to this run's names_seen, failures
    and not_run exactly as the serial run would, and make ONE failed check `invariant plug-in NAME (parallel child): <what>` when the child
    did not keep its contract (`judge_child`)."""
    global checks_run
    body, seen, what = judge_child(name, rc, out)
    for ln in body:
        print(ln)
    for kind, cname in seen:
        names_seen.append(cname)
        if kind == "not run":
            not_run.append(cname)
            continue
        checks_run += 1
        if kind == "fail":
            failures.append(cname)
    if err:
        sys.stderr.write(err if err.endswith("\n") else err + "\n")
    if what:
        tail = [ln for ln in out.splitlines() if ln.strip()][-3:]
        check("invariant plug-in %s (parallel child): %s" % (name, what), False,
              "exit code %s; its last lines: %s; stderr: %s" % (rc, " / ".join(tail) or "none", err.strip()[-300:] or "none"))


def run_rails(root):
    """The invariants of the release rails (the orphan check and the four above), in one call: the selftest plants
    drifts against exactly these."""
    check_no_orphan_constants(root)
    check_gate_loop(root)
    check_selftest_scan_vs_disk(root)
    check_script_layers(root)
    check_script_tables(root)


def check_benchmark(root):
    """The benchmark is a body of duplicated facts, and it had no reader here.

    Until this check existed, this file contained no reference to `benchmark` at
    all: a scenario key could be added to run-benchmark.py and documented nowhere,
    or a report fixture could be deleted while its answer key kept asserting it.
    That is lessons 3 and 4 of CLAUDE.md at once — a checker with no caller, and a
    declared constant with no reader — and it is how this repository's two
    declarative tables rotted within weeks."""
    runner = read(root, "scripts", "run-benchmark.py") or ""
    keys = set(re.findall(r"""^\s{4}["']([\w-]+)["']:\s*\(""", runner, re.M))
    # Read zero keys and every key is trivially documented. This check would then
    # be committing, inside itself, the failure it was written to prevent:
    # deleting run-benchmark.py outright still printed a tick. CLAUDE.md lesson 6
    # — if the unit you were meant to judge could not be read, that is a failure.
    if not keys:
        check("every benchmark scenario key is documented", False,
              "read no scenario keys from scripts/run-benchmark.py — the file is missing, "
              "or SCENARIOS no longer matches `    \"key\": (`. Judging nothing is a "
              "failure here, not a pass.")
    else:
        readme = read(root, "benchmark", "README.md") or ""
        expected = read(root, "benchmark", "expected.md") or ""
        undocumented = sorted(k for k in keys if k not in readme and k not in expected)
        check("every benchmark scenario key is documented", not undocumented,
              "in run-benchmark.py but in neither benchmark/README.md nor expected.md: "
              + ", ".join(undocumented))

    # The report fixtures and their answer key, in both directions: scripts/fixtures/speckit/cases/<id>/ against the first column of
    # scripts/fixtures/speckit/EXPECTED.tsv. Neither existing is a failure: nothing was judged.
    corpus = os.path.join("scripts", "fixtures", "speckit")
    cases = {os.path.basename(p.rstrip(os.sep)) for p in glob.glob(os.path.join(root, corpus, "cases", "*", ""))}
    tsv = read(root, corpus, "EXPECTED.tsv") or ""
    ids = {ln.split("\t")[0].strip() for ln in tsv.splitlines() if ln.strip() and not ln.startswith("#")}
    ids.discard("id")  # the header row
    if cases or ids:
        drift = (["%s/cases/%s/ has no row in EXPECTED.tsv" % (corpus, c) for c in sorted(cases - ids)]
                 + ["EXPECTED.tsv names %s, which has no directory under %s/cases/" % (i, corpus) for i in sorted(ids - cases)])
        check("report fixtures and their answer key agree", not drift, "\n".join(drift))
    else:
        # Guarding this on `isdir` made the whole check *disappear* rather than
        # fail when the corpus was absent: 24 checks, 0 failed, no mention of it.
        check("report fixtures and their answer key agree", False,
              "no fixtures at %s/cases/ and no rows in %s/EXPECTED.tsv: there is nothing here to judge." % (corpus, corpus))


def check_changelog(root):
    text = read(root, "CHANGELOG.md") or ""
    skill = read(root, "SKILL.md") or ""
    m = re.search(r"^\s*version:\s*\"?([^\"\s]+)", skill, re.M)
    version = m.group(1) if m else "?"
    check("CHANGELOG has an entry for the current version",
          re.search(r"^## %s\b" % re.escape(version), text, re.M) is not None,
          "no '## %s' heading" % version)


def check_tier_rule(root):
    """The risk-tier floor is written twice on purpose: as prose an agent writing a
    roadmap follows (decompose-phase.md Step 6), and as code the linter and the
    brief run (check-roadmap.py). Every trigger the code uses must be named in the
    prose, or Phase 2 writes a tier the linter then fails."""
    code = read(root, "scripts", "check-roadmap.py") or ""
    prose = read(root, "references", "decompose-phase.md") or ""
    stems = []
    for const in ("TIER_A_SIZES", "TIER_A_DIMS"):
        m = re.search(r"^%s = \(([^)]*)\)" % const, code, re.M)
        stems += re.findall(r'"([^"]+)"', m.group(1)) if m else []
    m = re.search(r"^- \*\*risk tier\*\*(.*?)(?=^- \*\*)", prose, re.M | re.S)
    bullet = (m.group(1) if m else "").lower()
    missing = [st for st in stems if st not in bullet]
    check("decompose-phase's tier rule names every trigger check-roadmap.py uses",
          bool(stems) and bool(bullet) and not missing,
          ("no TIER_A_* constants read" if not stems else "no `risk tier` bullet in Step 6" if not bullet
           else "not named in the prose: " + ", ".join(missing)))


def check_docs_follow_the_skill(root):
    """Two facts the human docs kept stating after they stopped being true.

    Between 3.22.0 and 3.28.0 seven scripts started shipping while CONTRIBUTING.md
    still said two did, and the README kept showing an option-A prompt the skill
    no longer emits — found by an audit, not by this file. A reader who copies the
    README's prompt gets the old behaviour; a contributor who trusts CONTRIBUTING's
    list misses what a release must keep working."""
    sh = read(root, "install.sh") or ""
    m = re.search(r"REQUIRED_SCRIPTS=\(([^)]*)\)", sh)
    shipped = m.group(1).split() if m else []
    missing = []
    for doc in ("CONTRIBUTING.md", "CLAUDE.md"):
        text = read(root, doc) or ""
        missing += ["%s does not name %s" % (doc, scr) for scr in shipped if scr not in text]
    check("CONTRIBUTING.md and CLAUDE.md name every shipped script",
          bool(shipped) and not missing, "\n".join(missing) or "read no REQUIRED_SCRIPTS from install.sh")

    # moved to scripts/invariants/readme_prompt.py


def check_step_8_reminder(root):
    """The line a delegated seed's report ends with is written twice: prescribed by
    seed-phase.md Step 7 and printed by status-block.py. It exists because
    a real delegated seed ended at its sub-agent's report and nobody asked Step 8's
    question; a script that prints one wording while the reference prescribes another
    is two lines for the delegating session to recognise, and it will miss one."""
    code = read(root, "scripts", "status-block.py") or ""
    m = re.search(r'^NEXT_STEP_8 = "([^"]+)"', code, re.M)
    names, problem = seed_reference(root)
    prose = read(root, "references", names[0]) or "" if names else ""
    check("the Step 8 reminder status-block.py prints is the line the seed reference's Step 7 prescribes",
          bool(m) and problem is None and ("`%s`" % m.group(1)) in prose,
          problem or ("no NEXT_STEP_8 in status-block.py" if not m else "%s does not carry `%s`" % (names[0], m.group(1))))


def check_loop_templates(root):
    """The two `/loop` templates in handover-prompt.md share clauses on purpose.

    A `/loop` prompt is pasted verbatim, so each template has to carry its own
    copy. The failing-test clause, the implementation-side forgery clause and the
    two-strikes rule are the ones that must never drift apart: a fix made to one
    template and not the other is the accretion this file exists to catch.
    """
    blocks = []
    present = [n for n in ("loop.md",) if os.path.isfile(os.path.join(root, "references", n))]
    for name in present:
        text = read(root, "references", name) or ""
        blocks += re.findall(r"^```\n(/loop Implement the roadmap.*?)^```", text, re.M | re.S)
    stray = re.findall(r"^/loop Implement the roadmap", read(root, "references", "handover-prompt.md") or "", re.M)
    single = "loop.md" in present
    check("each profile's loop file carries its one /loop template, and handover-prompt.md none",
          bool(present) and bool(blocks) and (single or len(blocks) == 2) and not stray,
          "no loop template file exists (references/loop.md)" if not present
          else "found %d in %s, %d in handover-prompt.md" % (len(blocks), " + ".join(present), len(stray)))
    if not blocks or not (single or len(blocks) == 2):
        return
    shared = {
        "failing-test clause": (r"- A failing test.*?the defect\.\n", ),
        "implementation-side forgery clause": (r"- \*\*The same forgery.*?violated\.\n", ),
        "two-strikes rule": (r"If the same feature comes out of verification without a PASS twice.*?correct end of the run\.\n", ),
    }
    bad = []
    for label, (pat,) in shared.items():
        got = [re.search(pat, b, re.S) for b in blocks]
        if not all(got):
            bad.append("%s: not found in template %s" % (label, ", ".join(str(i + 1) for i, g in enumerate(got) if not g)))
        elif any(g.group(0) != got[0].group(0) for g in got):
            bad.append("%s: the templates differ" % label)
    check("the /loop templates' shared safety clauses are word for word", not bad, "\n".join(bad))


def _judged(fn, root):
    """Run one invariant silently against root: (the names that failed, the names that did not run for lack of the vocabulary, every name)."""
    global checks_run
    saved = (list(failures), checks_run, list(not_run), list(names_seen))
    del failures[:], not_run[:], names_seen[:]
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            fn(root)
        return list(failures), list(not_run), list(names_seen)
    finally:
        failures[:] = saved[0]
        checks_run = saved[1]
        not_run[:] = saved[2]
        names_seen[:] = saved[3]


def _failed_names(fn, root):
    """Run one invariant silently against root and return the names of the checks that failed."""
    return _judged(fn, root)[0]


def _edit(root, rel, old, new):
    path = os.path.join(root, rel)
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    if old not in text:
        raise RuntimeError("selftest plant: %r not found in %s" % (old, rel))
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text.replace(old, new, 1))


def _write(root, rel, text):
    with open(os.path.join(root, rel), "w", encoding="utf-8", newline="") as fh:
        fh.write(text)


def run_plant(base, tmp, name, edit, fn, expect_fail, only=None):
    """Copy `base`, apply `edit(workdir)`, run `fn(workdir)` silently and return (name, ok, detail): ok when the failed
    check names (those containing `only`, when given) are present exactly as `expect_fail` says. ok is None (NOT RUN) for a plant of EITHER
    expectation when every check its `only` text matches did not run for lack of the local vocabulary and none failed: a must-pass plant
    whose check never judged is not a pass. (The core's own bookkeeping checks of a plug-in, `invariant plug-in ...`, are not the plug-in's.)"""
    work = tempfile.mkdtemp(prefix="plant-", dir=tmp)
    try:
        shutil.copytree(base, work, dirs_exist_ok=True)
        edit(work)
        failed, skipped, seen = _judged(fn, work)
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - the plug-in's own edit or probe must not end the self-test
        return (name, False, "the plant itself raised %s: %s" % (type(exc).__name__, exc))
    finally:
        shutil.rmtree(work, ignore_errors=True)   # this plant's own copy, by its exact path (one copy is 6.8-7.2 MB, so ~850 kept to the end was about 6 GB: arithmetic, not a measured peak)
    if only is not None:
        failed, skipped, seen = ([f for f in names if only in f] for names in (failed, skipped, seen))
    own = [n for n in seen if not n.startswith("invariant plug-in")]
    if skipped and not failed and set(own) <= set(skipped):
        return (name, None, "its check did not run: %s" % "; ".join(skipped[:3]))
    return (name, bool(failed) == expect_fail, "failed: %s" % (failed or "nothing"))


class _Terminated(BaseException):
    """Raised by the handler `_exit_on_signals` installs: not an Exception, so it unwinds through every `finally`."""

    def __init__(self, signum):
        BaseException.__init__(self, signum)
        self.signum = signum


def _exit_on_signals():
    """One-shot handlers for SIGTERM and SIGHUP that raise _Terminated; returns the function that restores the old ones."""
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


SELFTEST_CLEAN = "the copy before any plant is clean"
SELFTEST_BASE = ("scripts", "install.sh", "install.ps1", "CLAUDE.md", "CONTRIBUTING.md", "references",
                 os.path.join("benchmark", "README.md"), os.path.join("benchmark", "expected.md"))
WORKER_TAG = "SDR-SELFTEST-WORKER "   # what starts a line of the protocol a worker speaks to the process that started it
MAX_JOBS = 8                          # workers at once by default: the plants are CPU work, and past this the box is shared with whoever else is committing
# A worker that finishes no plant, and says nothing, for STALL_S seconds is hung and is killed (see `_run_workers`). The slowest single plant
# measured is 57.3 s at a load average of 7.5-9 (the opt-in run paths' clean-copy comparison, three whole runs side by side:
# `python3 -B scripts/check-consistency.py --selftest --match "opt-in run paths" --timing`, 2026-11-27), so this bound is 3.1x that figure;
# the clean-copy check was 43.6 s at a load average of 22 (17.9 s at a load near 10).
STALL_S = 180.0


def usable_cpus():
    """The CPUs this process may run on (a `taskset` or a container limit counts), never below one."""
    try:
        return max(1, len(os.sched_getaffinity(0)))
    except (AttributeError, OSError):
        return max(1, os.cpu_count() or 1)


def default_jobs(cpus):
    """min(MAX_JOBS, CPUs): on a one-CPU box there is nothing to run beside, and the plants run in this process (`--serial`)."""
    return min(MAX_JOBS, max(1, cpus))


def plan_jobs(serial, jobs, cpus, posix=True):
    """(run in this process?, number of workers) for the options and the CPUs. Explicit --jobs N is N workers, even 1 (one worker is
    still a process of its own, which is how the worker path is exercised); with no option, min(MAX_JOBS, CPUs) workers, and on one CPU
    nothing to run beside, so this process does it. Without process groups (not POSIX) every run is in this process."""
    if serial or not posix:
        return True, 1
    if jobs is not None:
        return False, jobs
    n = default_jobs(cpus)
    return n < 2, n


def _run_group(argv, timeout, env=None):
    """(exit code or None after the bound, stdout, stderr) of one run in a session of its own; the whole group is killed on the bound
    and on any error, and a straggler that outlived its parent after a normal exit is killed too."""
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True, env=env)
    try:
        try:
            out, err = proc.communicate(timeout=timeout)
            rc = proc.returncode
        except subprocess.TimeoutExpired:
            _kill_group(proc)
            out, err = proc.communicate()
            rc = None
    finally:
        _kill_group(proc)
    return rc, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


def _pid_alive(pid):
    """True while the process exists and is not a zombie."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        with open("/proc/%d/stat" % pid, encoding="utf-8") as fh:
            return fh.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return True


def _kill_group(proc):
    """SIGKILL to the whole process group of a worker started with start_new_session (its pid is its pgid); never an error."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        pass


def selftest(root, opts):
    """The selftest, with SIGTERM and SIGHUP handled BEFORE its temporary directory exists: the signal unwinds through the `finally`
    that removes it (and kills every worker group) and the exit code is 128 + the signal; Ctrl-C is 130."""
    restore = _exit_on_signals()
    if hasattr(signal, "pthread_sigmask"):   # a worker is started with both held back (see `_spawn`); its handlers are in place now
        signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGTERM, getattr(signal, "SIGHUP", signal.SIGTERM)})
    try:
        return _selftest(root, opts)
    except _Terminated as sig:
        return 128 + sig.signum
    except KeyboardInterrupt:
        return 130
    finally:
        restore()


def _build_base(root, tmp):
    """The copy every plant starts from: only what the rails read."""
    base = os.path.join(tmp, "base")
    os.makedirs(base)
    for rel in SELFTEST_BASE:
        src = os.path.join(root, rel)
        os.makedirs(os.path.dirname(os.path.join(base, rel)) or base, exist_ok=True)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(base, rel), ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        elif os.path.isfile(src):
            shutil.copy(src, os.path.join(base, rel))
    return base


def _run_unit(name, run):
    """(name, ok, detail) of one unit. A unit that raises is a failed result with its name, never a crash of the whole run."""
    try:
        return run()
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - a unit that could not run to a verdict is a survivor
        return (name, False, "the unit raised %s: %s" % (type(exc).__name__, exc))


def _selected(units, match):
    """The units whose name holds `match` (all of them without it). A subset is the maintainer's fast path, never the hook's."""
    return [u for u in units if match is None or match in u[0]]


def _selftest(root, opts):
    """Plant one drift per rail invariant in a temporary copy and print `planted <name>: killed` or `SURVIVED`.

    A drift is killed when the invariant it targets fails (or, for the two plants that must be accepted or
    refused by the orphan check, when the verdict is the expected one). The copy holds only what the rails read.

    The plants are independent units (each starts from its own copy of `base`), so they run in `jobs` worker PROCESSES by default
    (a pool of this very script started with `--slice K/N`, taking the plants one by one), or all in this process with `--serial`. Either way the results are
    printed in the order of the units, never of their completion."""
    if not os.path.isfile(os.path.join(root, "scripts", "bump-version.sh")):
        print("no scripts/bump-version.sh at %s -- run from the repo root or pass --root" % root, file=sys.stderr)
        return 2
    if opts.slice is not None:
        return _selftest_worker(root, opts)
    serial, jobs = plan_jobs(opts.serial, opts.jobs, usable_cpus(), hasattr(os, "killpg"))
    tmp = tempfile.mkdtemp(prefix="sdr-consistency-selftest-")
    try:
        if serial:
            base = _build_base(root, tmp)
            units, per_plugin = _collect_units(root, tmp, base)
            units = _selected(units, opts.match)
            if not units:
                print("no plant name holds %r" % opts.match, file=sys.stderr)
                return 2
            results, timing = [], []
            for name, run in units:
                started = time.monotonic()
                results.append(_run_unit(name, run))
                timing.append((time.monotonic() - started, name))
            stats = [("this process", len(units), sum(t for t, _n in timing))]
        else:
            results, per_plugin, timing, stats, rc = _run_workers(root, tmp, opts, jobs)
            if rc is not None:
                return rc
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return _report(results, per_plugin, opts, timing, stats)


def _report(results, per_plugin, opts, timing, stats):
    """Print every result in order and the verdict line, return the exit code: 0 when the clean copy is clean (it is run only
    without --match) and every plant is killed."""
    print("plants per plug-in: " + (", ".join("%s %d" % kv for kv in sorted(per_plugin.items())) or "none"))
    clean = results[0] if results and results[0][0] == SELFTEST_CLEAN else None
    planted = results[1:] if clean else results
    skipped = [r for r in planted if r[1] is None]     # NOT RUN for lack of the local vocabulary: counted apart, in the verdict line
    planted = [r for r in planted if r[1] is not None]
    for name, ok, detail in results:
        if clean and name == SELFTEST_CLEAN:
            print("  %s: %s" % (name, "ok" if ok else "NOT CLEAN -- " + detail))
        elif ok is None:
            print("  planted %s: %s" % (NOT_RUN_TEXT, name))
        else:
            print("  planted %s: %s" % (name, "killed" if ok else "SURVIVED -- " + detail))
    killed = sum(1 for _n, ok, _d in planted if ok)
    if opts.match is not None:
        print("\n(a subset: only the plants whose name holds %r ran, and the clean-copy check did not)" % opts.match)
    whole = sorted(p for p, n in per_plugin.items() if n and sum(1 for r in skipped if r[0].startswith(p + ": ")) == n)
    if whole:
        print("plug-ins whose plants all did not run (no local vocabulary): " + ", ".join(whole))
    print("\n%d planted drifts, %d killed%s" % (len(planted), killed, ", %d not run (no local vocabulary)" % len(skipped) if skipped else ""))
    refused = ""
    if skipped and VOCAB_STATE != "absent":
        refused = "%d plant(s) reported %s while the local vocabulary is %s: a worker or a copy judged without it" % (len(skipped), NOT_RUN_TEXT, VOCAB_STATE)
    elif skipped and os.environ.get("SDR_RELEASE") == "1":
        refused = "refused: %s" % RELEASE_SENTENCE
    if refused:
        print(refused)
        return 1
    if opts.timing:
        print("selftest timing: " + "; ".join("%s %d units %.1fs" % s for s in stats))
        for secs, name in sorted(timing, reverse=True)[:8]:
            print("  %.1fs  %s" % (secs, name))
    return 0 if (clean is None or clean[1]) and killed == len(planted) else 1


def _emit(**fields):
    """One protocol line of a worker: the tag and a JSON object (ASCII only, so no encoding can break it)."""
    sys.stdout.write(WORKER_TAG + json.dumps(fields) + "\n")
    sys.stdout.flush()


def _selftest_worker(root, opts):
    """One worker: build the units exactly as `--serial` would, then take the next one nobody has taken (a file created exclusively in
    `--claims`, which holds this worker's number K of N from `--slice`) and tell the parent each verdict as it is reached (a closed pipe
    means the parent is gone and nobody will read them: the worker ends).
    A fast worker takes more units, so the workers finish together, and one that dies loses only the unit it was in. Its temporary
    tree is inside `--work`, which the parent made and will remove."""
    try:
        k, n = (int(x) for x in opts.slice.split("/"))
        assert 0 <= k < n and opts.work and os.path.isdir(opts.work) and opts.claims and os.path.isdir(opts.claims)
    except (ValueError, AssertionError):
        print("--slice wants K/N with 0 <= K < N, --work and --claims existing directories", file=sys.stderr)
        return 2
    tmp = os.path.join(opts.work, "t")
    os.makedirs(tmp)
    try:
        base = _build_base(root, tmp)
        units, per_plugin = _collect_units(root, tmp, base)
        units = _selected(units, opts.match)
        _emit(kind="plan", names=[u[0] for u in units], perPlugin=per_plugin)
        for seq, (name, run) in enumerate(units):
            try:
                fd = os.open(os.path.join(opts.claims, str(seq)), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                continue
            with os.fdopen(fd, "w") as fh:
                fh.write(str(k))
            started = time.monotonic()
            res = _run_unit(name, run)
            _emit(kind="unit", seq=seq, name=res[0], ok=None if res[1] is None else bool(res[1]), detail=res[2], secs=round(time.monotonic() - started, 3))
        _emit(kind="done")
        return 0
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())   # nothing more to say to anyone, and the exit flush must not complain
        return 3
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class _Worker:
    """What the parent knows of one worker: its process, what it has said, and why it is to be judged failed (if it is)."""

    def __init__(self, k, work, err):
        self.k, self.work, self.err = k, work, err
        self.proc = None
        self.thread = None
        self.last = time.monotonic()
        self.plan = None
        self.per_plugin = None
        self.units = {}
        self.done = False
        self.noise = []      # lines that are not protocol: a plant that printed, a traceback
        self.problem = ""    # a protocol or process failure, in words


def _read_worker(w):
    """Reader thread: one protocol line at a time into the worker's record, and the time of the last one (the stall clock)."""
    for raw in iter(w.proc.stdout.readline, b""):
        line = raw.decode("utf-8", "replace").rstrip("\n")
        w.last = time.monotonic()
        if not line.startswith(WORKER_TAG):
            w.noise.append(line)
            continue
        try:
            msg = json.loads(line[len(WORKER_TAG):])
            kind = msg["kind"]
            if kind == "plan":
                w.plan, w.per_plugin = list(msg["names"]), dict(msg["perPlugin"])
            elif kind == "unit":
                seq = int(msg["seq"])
                if seq in w.units:
                    w.problem = w.problem or "reported plant %d twice" % seq
                w.units[seq] = (msg["name"], None if msg["ok"] is None else bool(msg["ok"]), str(msg["detail"]), float(msg["secs"]))
            elif kind == "done":
                w.done = True
            else:
                w.problem = w.problem or "sent a protocol line of unknown kind %r" % kind
        except (ValueError, KeyError, TypeError) as exc:
            w.problem = w.problem or "sent a protocol line that cannot be read (%s: %s)" % (type(exc).__name__, exc)


def _worker_argv(root, opts, k, n, work, claims):
    """The command of worker K of N: this script again, `python3 -B` like its parent, on the same root."""
    argv = [sys.executable, "-B", os.path.abspath(__file__), "--selftest", "--root", root, "--slice", "%d/%d" % (k, n), "--work", work,
            "--claims", claims]
    return argv + (["--match", opts.match] if opts.match is not None else []) + (["--parse-cache"] if getattr(opts, "parse_cache", False) else [])


def _spawn(argv, w):
    """Start one worker in a session of its own (so its whole tree can be killed by group) with SIGTERM and SIGHUP held back, so a
    signal that arrives between the fork and the registration is delivered after it, not lost. The worker's TMPDIR is a directory inside
    its own work directory, so every temporary directory it or a plug-in makes (and a worker that is killed cannot remove) is inside the tree
    the parent removes by its exact path."""
    held = {signal.SIGTERM, getattr(signal, "SIGHUP", signal.SIGTERM)}
    own_tmp = os.path.join(w.work, "tmp")
    os.mkdir(own_tmp)
    old = signal.pthread_sigmask(signal.SIG_BLOCK, held)
    try:
        w.proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=w.err, start_new_session=True,
                                  env=dict(os.environ, TMPDIR=own_tmp))
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, old)
    w.thread = threading.Thread(target=_read_worker, args=(w,), daemon=True)
    w.thread.start()


def _stderr_tail(w):
    try:
        w.err.seek(0)
        text = w.err.read().decode("utf-8", "replace").strip()
    except (OSError, ValueError):
        return ""
    return (" | stderr: " + text[-400:].replace("\n", " / ")) if text else ""


def _run_workers(root, tmp, opts, jobs, argv_for=None):
    """Start `jobs` workers, wait for all of them and merge what they said in the order of the plants.
    Returns (results, per_plugin, timing, stats, exit code or None). Every way a worker can fail to deliver is a FAILED result
    with the name of the plant it did not deliver (lesson 6: a silent skip is worse than a failure): it exits non-zero, it is killed by
    a signal, it ends without its `done` line, it prints nothing, it is hung (no plant finished for `--stall-s` seconds: killed here), or it
    speaks a protocol that cannot be read. On the way out, whatever the reason (an exception, SIGTERM, Ctrl-C), every worker's group is killed
    and reaped before the caller removes `tmp`."""
    claims = os.path.join(tmp, "claims")
    os.mkdir(claims)
    argv_for = argv_for or (lambda k, n, work: _worker_argv(root, opts, k, n, work, claims))
    stall = opts.stall_s if opts.stall_s is not None else STALL_S
    workers = []
    try:
        try:
            for k in range(jobs):
                work = os.path.join(tmp, "w%d" % k)
                os.mkdir(work)
                w = _Worker(k, work, tempfile.TemporaryFile())
                workers.append(w)
                try:
                    _spawn(argv_for(k, jobs, work), w)
                except OSError as exc:
                    w.problem = "could not be started: %s" % exc
            pending = {w.k for w in workers if w.proc is not None}
            while pending:
                time.sleep(0.05)
                for k in sorted(pending):
                    w = workers[k]
                    if w.proc.poll() is not None:
                        _kill_group(w.proc)   # whatever the worker left running
                        w.thread.join(timeout=30)
                        pending.discard(k)
                    elif time.monotonic() - w.last > stall:
                        w.problem = w.problem or "made no progress for %.0f s (no plant finished, nothing printed) and was killed" % stall
                        _kill_group(w.proc)
        finally:
            for w in workers:
                if w.proc is not None:
                    _kill_group(w.proc)
                    try:
                        w.proc.wait(timeout=60)
                    except subprocess.TimeoutExpired:
                        pass
                    if w.thread is not None and not w.thread.is_alive() and w.proc.stdout:
                        w.proc.stdout.close()
        return _merge(workers, claims, opts)
    finally:
        for w in workers:
            w.err.close()


def _claims(claims):
    """{plant number: the worker that took it (None when the claim file does not say)} from the claims directory."""
    out = {}
    try:
        names = os.listdir(claims)
    except OSError:
        return out
    for n in names:
        if n.isdigit():
            try:
                with open(os.path.join(claims, n), encoding="utf-8") as fh:
                    out[int(n)] = int(fh.read())
            except (OSError, ValueError):
                out[int(n)] = None
    return out


def _failed(w):
    return bool(w.problem) or _rc(w) != 0 or not w.done


def _merge(workers, claims, opts):
    """The workers' records as one ordered list of results (see `_run_workers`): a plant's verdict is whatever worker reported it; a plant
    nobody reported is a failed result naming the worker that took it (the claims say which) and how that worker ended."""
    plans = [w.plan for w in workers if w.plan is not None]
    plugs = [w.per_plugin for w in workers if w.plan is not None]
    extra = []
    if not plans:
        for w in workers:
            extra.append(("selftest worker %d: it never sent its plan of plants" % w.k, False, _why(w, "")))
        return extra, {}, [], [], None
    names, per_plugin = plans[0], plugs[0]
    if any(p != names for p in plans) or any(p != per_plugin for p in plugs):
        extra.append(("selftest workers agree on the list of plants", False, "two workers built different lists of plants from the same tree: a plant list that depends on the process is not a list"))
    if not names:
        print("no plant name holds %r" % opts.match, file=sys.stderr)
        return [], {}, [], [], 2
    reported = {}
    for w in workers:
        for seq, got in sorted(w.units.items()):
            if seq in reported or not 0 <= seq < len(names):
                extra.append(("selftest worker %d: plant %d was reported twice or does not exist" % (w.k, seq), False, "the protocol lost its order"))
            else:
                reported[seq] = (w, got)
    taken = _claims(claims)
    blamed, results, timing = set(), [], []
    for seq, name in enumerate(names):
        if seq in reported:
            w, got = reported[seq]
            if got[0] != name:
                extra.append(("selftest worker %d: plant %d is %r in its plan and %r in its verdict" % (w.k, seq, name, got[0]), False, "the protocol lost its order"))
            results.append((name, got[1], got[2]))
            timing.append((got[3], name))
            continue
        k = taken.get(seq)
        if k is not None and 0 <= k < len(workers):
            blamed.add(k)
            why = "worker %d %s" % (k, _why(workers[k], "it never reported it"))
        else:
            why = ("a worker took it and never reported it" if seq in taken else "no worker was left to run it") + "; " + (
                "; ".join("worker %d %s" % (w.k, _why(w, "")) for w in workers if _failed(w)) or "no worker says why")
        results.append((name, False, "this plant did not run to a verdict: " + why))
    stats = []
    for w in workers:
        if _failed(w) and w.k not in blamed:
            extra.append(("selftest worker %d ended abnormally" % w.k, False, _why(w, "")))
        stats.append(("worker %d" % w.k, len(w.units), sum(u[3] for u in w.units.values())))
    return results + extra, per_plugin, timing, stats, None


def _rc(w):
    """The worker's exit status; 1 for a worker that was never started."""
    return w.proc.returncode if w.proc is not None else 1


def _why(w, fallback):
    """The worker's end in words: its own problem, its exit status, a missing `done`, its stderr and the last line it printed."""
    rc = _rc(w)
    parts = []
    if w.problem:
        parts.append(w.problem)
    if rc is not None and rc < 0:
        parts.append("was killed by signal %d" % -rc)
    elif rc not in (None, 0):
        parts.append("exited %d" % rc)
    elif not w.done:
        parts.append("ended without its `done` line")
    if not parts and fallback:
        parts.append(fallback)
    if w.noise:
        parts.append("last line: %s" % w.noise[-1][:200])
    return "; ".join(parts) + _stderr_tail(w)


def _collect_units(root, tmp, base):
    """([(name, run)], {plug-in: how many plants it lists}): every plant of the selftest in the one order its results are printed.
    `run()` returns (name, ok, detail). Nothing runs here: a unit is a closure over `base` and `tmp` that copies `base` into a copy
    of its own when it runs, so the units can run in any process, in any grouping, with the same verdicts."""
    units = []
    hdr = "# Layer: maintainer\n"

    def clean_unit():
        clean = _failed_names(run_rails, base) + _failed_names(run_plugins, base)
        return (SELFTEST_CLEAN, not clean, "; ".join(clean))
    units.append((SELFTEST_CLEAN, clean_unit))

    def plant(name, edit, fn, expect_fail, only=None):
        units.append((name, lambda: run_plant(base, tmp, name, edit, fn, expect_fail, only)))

    plant("typed-list-in-loop",
          lambda w: _edit(w, "scripts/bump-version.sh", GATE_SCAN, "printf '%s\\n' status-block.py plan-pipeline.py"),
          check_gate_loop, True, "names no script")
    plant("narrowed-disk-scan",
          lambda w: _edit(w, "scripts/bump-version.sh", "/scripts/*.py", "/scripts/c*.py"),
          check_gate_loop, True, "scans scripts")
    plant("script-missing-from-installer-list",
          lambda w: _edit(w, "install.ps1", "'bench-gate.py', ", ""),
          check_script_layers, True, "PowerShell")
    plant("constant-in-shared-module-read-nowhere",
          lambda w: _write(w, "scripts/zzshared.py", hdr + "ORPHAN_CONST = 1\n"),
          check_no_orphan_constants, True)

    def read_elsewhere(w):
        _write(w, "scripts/zzshared.py", hdr + "SHARED_CONST = 1\n")
        _write(w, "scripts/zzuser.py", hdr + "from zzshared import SHARED_CONST\nprint(SHARED_CONST)\n")
    plant("constant-read-only-in-another-script (must pass)", read_elsewhere, check_no_orphan_constants, False)
    def read_by_attribute(w):
        _write(w, "scripts/zzshared.py", hdr + "ATTR_CONST = 1\n")
        _write(w, "scripts/zzuser.py", hdr + "import zzshared\nprint(zzshared.ATTR_CONST)\n")
    plant("constant-read-only-by-attribute-in-another-script (must pass)", read_by_attribute, check_no_orphan_constants, False)
    plant("unparseable-script",
          lambda w: _write(w, "scripts/zzbroken.py", hdr + "def (:\n"), check_no_orphan_constants, True)
    plant("tuple-unpacked-constant-read-nowhere",
          lambda w: _write(w, "scripts/zztuple.py", hdr + "TUP_ONE, TUP_TWO = 1, 2\n"), check_no_orphan_constants, True)
    plant("constant-hidden-by-a-function-parameter-of-the-same-name",
          lambda w: _write(w, "scripts/zzparam.py", hdr + "SHADOW_CONST = 1\n\n\ndef f(SHADOW_CONST):\n    return SHADOW_CONST\n"),
          check_no_orphan_constants, True)
    plant("constant-hidden-by-a-local-assignment-and-a-comprehension-target",
          lambda w: _write(w, "scripts/zzlocal.py", hdr + "LOCAL_CONST = 1\nCOMP_CONST = 2\n\n\ndef f():\n    LOCAL_CONST = 3\n    return LOCAL_CONST, [COMP_CONST for COMP_CONST in range(2)]\n"),
          check_no_orphan_constants, True)
    plant("constant-read-through-a-global-declaration (must pass)",
          lambda w: _write(w, "scripts/zzglobal.py", hdr + "GLOB_CONST = 1\n\n\ndef f():\n    global GLOB_CONST\n    GLOB_CONST = 2\n    return GLOB_CONST\n"),
          check_no_orphan_constants, False)
    plant("constant-read-in-a-function-that-does-not-rebind-it (must pass)",
          lambda w: _write(w, "scripts/zzplain.py", hdr + "PLAIN_CONST = 1\n\n\ndef f(other):\n    return PLAIN_CONST + other\n"),
          check_no_orphan_constants, False)
    plant("constant-in-a-fixture-read-nowhere",
          lambda w: _write(w, "scripts/fixtures/pipeline/zzdead.py", "DEAD_FIXTURE_CONST = 1\n"),
          check_no_orphan_constants, True)
    plant("constant-in-a-fixture-read-in-its-own-file (must pass)",
          lambda w: _write(w, "scripts/fixtures/pipeline/zzlive.py", "LIVE_FIXTURE_CONST = 1\nprint(LIVE_FIXTURE_CONST)\n"),
          check_no_orphan_constants, False)
    plant("loop-feed-truncated",
          lambda w: _edit(w, "scripts/bump-version.sh", GATE_SCAN + " | sort", GATE_SCAN + " | sort | head -3"),
          check_gate_loop, True, "scans scripts")
    plant("new-script-without-layer-header",
          lambda w: _write(w, "scripts/zznew.py", "print('--selftest')\n"), check_script_layers, True, "declares")
    plant("shipped-script-missing-from-shell-list",
          lambda w: _edit(w, "install.sh", " bench-gate.py", ""), check_script_layers, True, "PowerShell")
    plant("contributing-row-naming-no-script",
          lambda w: _edit(w, "CONTRIBUTING.md", "`convert-to-multi.py`, ", "`convert-to-multi.py`, `zz-ghost.py`, "),
          check_script_tables, True, "names only scripts")
    plant("contributing-row-missing-a-shipped-script",
          lambda w: _edit(w, "CONTRIBUTING.md", "`bench-gate.py`, ", ""),
          check_script_tables, True, "every shipped script")
    plant("claude-md-row-naming-no-script",
          lambda w: _edit(w, "CLAUDE.md", "| `scripts/check-roadmap.py` |",
                          "| `scripts/zz-ghost.py` | Maintainer. A row for a script that is not there. |\n| `scripts/check-roadmap.py` |"),
          check_script_tables, True)

    plant("single-quoted-selftest-script-outside-the-scan",
          lambda w: _write(w, "scripts/zzsingle.py", hdr + "ap.add_argument('--selftest', action='store_true')\n"),
          check_selftest_scan_vs_disk, True, "scan matches exactly")
    plant("sys-argv-selftest-script-outside-the-scan",
          lambda w: _write(w, "scripts/zzargv.py", hdr + 'import sys\nif "--selftest" in sys.argv:\n    pass\n'),
          check_selftest_scan_vs_disk, True, "scan matches exactly")

    def mentions_flag_in_comment(w):
        _write(w, "scripts/zzcomment.py", hdr + "# runs with --selftest, said only in a comment\n")
        _write(w, "scripts/zzreal.py", hdr + 'ap.add_argument("--selftest", action="store_true")\n')
        return _run_loop_scan(w, _loop_scan_command(w))

    flag_name = "script-mentioning-the-flag-only-in-a-comment (must stay out of the loop)"

    def flag_in_comment_unit():
        wk = os.path.join(tmp, "flag-in-comment")
        shutil.copytree(base, wk)
        seen = mentions_flag_in_comment(wk)
        return (flag_name, "zzreal.py" in seen and "zzcomment.py" not in seen, "the scan returned: %s" % (seen,))
    units.append((flag_name, flag_in_comment_unit))

    def comment_only(w):
        _write(w, "scripts/zzshared.py", hdr + "GHOST_CONST = 1\n")
        _write(w, "scripts/zzuser.py", hdr + '"""GHOST_CONST is only named here."""\n# GHOST_CONST again, in a comment\n')
    plant("constant-mentioned-only-in-another-scripts-comment (must fail)", comment_only, check_no_orphan_constants, True)

    corpus = os.path.join("scripts", "fixtures", "speckit")

    def corpus_gone(w):
        shutil.rmtree(os.path.join(w, corpus))

    def case_without_row(w):
        shutil.rmtree(os.path.join(w, corpus))
        os.makedirs(os.path.join(w, corpus, "cases", "zzcase"))
        _write(w, os.path.join(corpus, "cases", "zzcase", "verification.md"), "# a case\n")
        _write(w, os.path.join(corpus, "EXPECTED.tsv"), "id\texit\tkeys\twarnings\tflags\tnote\n")
    plant("benchmark corpus: absent", corpus_gone, check_benchmark, True, "report fixtures")
    plant("benchmark corpus: case without a row", case_without_row, check_benchmark, True, "report fixtures")
    plant("seed reference: none", lambda w: os.remove(os.path.join(w, "references", "seed-phase.md")),
          lambda w: (check_step_numbering(w), check_step_8_reminder(w)), True, "seed")

    def loops_gone(w):
        for n in ("loop.md",):
            if os.path.exists(os.path.join(w, "references", n)):
                os.remove(os.path.join(w, "references", n))
    plant("loop template: none", loops_gone, check_loop_templates, True, "loop file")

    # The description of SKILL.md. The base copy holds no SKILL.md (the rails do not read it), so each plant writes the repository's own
    # with its `description:` line (and nothing else) spelled again from the string it stands for; a SKILL.md whose frontmatter the reader
    # refuses makes every one of these plants raise, which is a survivor.
    grammar, within = "in the small grammar", "within the spec"

    def respelled(spell):
        def edit(w):
            text = read(root, "SKILL.md") or ""
            value, problem = frontmatter_description(text)
            if value is None:
                raise RuntimeError("selftest plant: the repository's own description cannot be read: %s" % problem)
            lines = text.split("\n")
            at = [i for i, ln in enumerate(lines) if ln.startswith("description:")]
            lines[at[0]] = "description: " + spell(value)
            _write(w, "SKILL.md", "\n".join(lines))
        return edit

    def single(v):
        return "'" + v.replace("'", "''") + "'"
    long_x = single("x" * 2000)
    plant("description: as the repository spells it (must pass)", lambda w: _write(w, "SKILL.md", read(root, "SKILL.md") or ""),
          check_description_length, False)
    for label, spell, expect_fail, only in (
            ("1100 characters", lambda v: single(((v + " ") * 1100)[:1100]), True, within),
            ("1100 characters is still a frontmatter of the grammar (must pass)", lambda v: single("x" * 1100), False, grammar),
            ("exactly 1024 characters, two of them apostrophes written doubled (must pass)", lambda v: single("x" * 1022 + "''"), False, None),
            ("1025 characters", lambda v: single("x" * 1025), True, within),
            ("1025 characters is still a frontmatter of the grammar (must pass)", lambda v: single("x" * 1025), False, grammar),
            ("1024 characters that are not ASCII, counted as characters and not as bytes (must pass)", lambda v: single(chr(0xE9) * 1024), False, None),
            ("1025 characters that are not ASCII", lambda v: single(chr(0xE9) * 1025), True, within),
            ("empty quotes", lambda v: "''", True, within),
            ("empty quotes is still a frontmatter of the grammar (must pass)", lambda v: "''", False, grammar),
            ("in double quotes, a text with no double quote and no backslash (must pass)", lambda v: '"' + "it's: one # text " * 9 + '"', False, None),
            ("in double quotes with the text's own double quotes escaped", lambda v: '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"', True, grammar),
            ("written as a block scalar", lambda v: ">-\n  " + v, True, grammar),
            ("a block scalar is not measured as its marker", lambda v: "|\n  " + v, True, within),
            ("a block scalar whose text starts after an empty line", lambda v: ">-\n\n  " + v, True, grammar),
            ("the quotes removed again (the 4.0.0 spelling)", lambda v: v, True, grammar),
            ("an unquoted value continued after an empty line", lambda v: "abc\n\n  " + "x" * 2000, True, grammar),
            ("an unquoted value continued after a line of spaces", lambda v: "abc\n   \n  " + "x" * 2000, True, grammar),
            ("a quoted value continued after a comment line", lambda v: "'abc'\n# c\n  " + "x" * 2000, True, grammar),
            ("unquoted, a null written `~`", lambda v: "~", True, grammar),
            ("unquoted, a boolean written `no`", lambda v: "no", True, grammar),
            ("unquoted, a number written `12`", lambda v: "12", True, grammar),
            ("unquoted, one plain word", lambda v: "roadmap", True, grammar),
            ("a second key spelled `description:`", lambda v: single(v) + "\ndescription: " + long_x, True, grammar),
            ("a second key spelled `\"description\":`", lambda v: single(v) + "\n\"description\": " + long_x, True, grammar),
            ("a second key spelled `description :`", lambda v: single(v) + "\ndescription : " + long_x, True, grammar),
            ("a second key spelled `? description`", lambda v: single(v) + "\n? description\n: " + long_x, True, grammar),
            ("a second key spelled `!!str description:`", lambda v: single(v) + "\n!!str description: " + long_x, True, grammar),
            ("a second key spelled `&k description:`", lambda v: single(v) + "\n&k description: " + long_x, True, grammar),
            ("a line break that is not a line feed (U+2028) inside the quotes", lambda v: single("ab" + chr(0x2028) + "cd"), True, grammar),
            ("a control character (U+0085) inside the quotes", lambda v: single("ab" + chr(0x85) + "cd"), True, grammar),
            ("a tab inside the quotes", lambda v: single("ab\tcd"), True, grammar)):
        plant("description: " + label, respelled(spell), check_description_length, expect_fail, only)

    def description_readings(_w):
        def fm(*lines):
            return "---\n" + "\n".join(lines) + "\n---\n"
        d, key64 = "description: 'a'", "k" + "x" * 63
        table = (
            # accepted, with the string the value stands for
            ("single quotes holding `''`, `: ` and ` #`", fm("name: x", "description: 'it''s: a # b'", "license: MIT"), "it's: a # b"),
            ("double quotes holding an apostrophe, `: ` and ` #`", fm('description: "a: b # c \'d\'"'), "a: b # c 'd'"),
            ("the shape of the repository's own frontmatter", fm("name: spec-driven-roadmap", d, "license: MIT", "metadata:", "  author: Some One - example.com/x", '  version: "4.0.0"'), "a"),
            ("lines that end with CR LF", "---\r\ndescription: 'a'\r\nname: x\r\n---\r\n", "a"),
            ("characters that are not ASCII", fm("description: '" + chr(0xE9) + chr(0x3000) + chr(0x1F600) + "'"), chr(0xE9) + chr(0x3000) + chr(0x1F600)),
            ("a `description` under another key beside the one at the margin", fm("metadata:", "  description: nested", "description: 'top'"), "top"),
            ("a `key:` line with nothing under it", fm("empty:", d), "a"),
            ("an indented `key:` with no value", fm("metadata:", "  author:", d), "a"),
            ("an empty quoted value", fm("description: ''"), ""),
            ("a key of 64 characters", fm(d, key64 + ": v"), "a"),
            ("a body the reader does not read", "---\ndescription: 'a'\n---\n\tbody \x07\n\n? x\n", "a"),
            ("an unquoted value with every character it may hold", fm(d, "other: A b9 ._/+- z"), "a"),
            # the first line and the closing line
            ("no first `---`", "description: 'a'\n---\n", None), ("an empty file", "", None),
            ("a byte order mark before the first `---`", chr(0xFEFF) + "---\ndescription: 'a'\n---\n", None),
            ("a first line `--- ` with a space", "--- \ndescription: 'a'\n---\n", None),
            ("no closing `---`", "---\ndescription: 'a'\n", None), ("a closing line `--- ` with a space", "---\ndescription: 'a'\n--- \n", None),
            ("a closing line `...`", "---\ndescription: 'a'\n...\n", None),
            ("the key in the body, not the frontmatter", "---\nname: x\n---\ndescription: 'a'\n", None),
            # characters
            ("U+0085 inside double quotes", '---\ndescription: "\x85ab cd"\nx: y\n---\n', None), ("U+0085 inside an unquoted value", "---\ndescription: ab\x85 cd\n---\n", None),
            ("U+2028 inside an unquoted value", "---\ndescription: ab" + chr(0x2028) + " cd\n---\n", None), ("U+2029 between two words inside single quotes", fm("description: 'a " + chr(0x2029) + " b'"), None),
            ("U+0007", "---\ndescription: \x07ab cd\n---\n", None), ("a tab inside single quotes", fm("description: 'a\tb'"), None),
            ("a tab on another line", fm(d, "name: a\tb"), None), ("DEL", fm("description: 'a\x7fb'"), None),
            ("a lone CR inside a line", "---\ndescription: 'a\rb'\n---\n", None), ("U+FEFF inside a value", fm("description: 'a" + chr(0xFEFF) + "b'"), None),
            ("U+FFFE inside a value", fm("description: 'a" + chr(0xFFFE) + "b'"), None), ("U+009F on another line", fm(d, "name: 'a\x9fb'"), None),
            ("a surrogate", fm("description: 'a" + chr(0xD800) + "b'"), None),
            # the shape of a line
            ("an empty line", fm(d, "", "name: x"), None), ("a line of spaces", fm(d, "   ", "name: x"), None),
            ("a line of a space and U+00A0 under the value", "---\ndescription: 'a'\n \xa0\nname: n\n---\n", None),
            ("a line of a space and U+3000 under the value", "---\ndescription: 'a'\n " + chr(0x3000) + "\nname: n\n---\n", None),
            ("a comment line", fm(d, "# c", "name: x"), None), ("a comment line under two spaces", fm("metadata:", "  # c", d), None),
            ("a second key spelled `!!str description:`", "---\ndescription: 'a'\n!!str description: 'b'\n---\n", None),
            ("a second key spelled `&k description:`", fm(d, "&k description: b"), None),
            ("a second key spelled `? !!str description`", "---\ndescription: 'a'\n? !!str description\n: 'b'\n---\n", None),
            ("a second key written with an escape", fm(d, '"descr\\x69ption": b'), None),
            ("a second key in double quotes", fm(d, "\"description\": 'b'"), None), ("a second key in single quotes", fm(d, "'description': 'b'"), None),
            ("a second key with a space before the colon", fm(d, "description : 'b'"), None), ("another key with a space before the colon", fm(d, "name : x"), None), ("the only key in double quotes", fm("\"description\": 'a'"), None),
            ("the key inside a flow mapping opened on an earlier line", "---\nmetadata: {\ndescription: 'a'\n}\n---\n", None),
            ("the key inside a flow mapping that is the whole document", "---\n{\ndescription: 'a',\n}\n---\n", None),
            ("the key inside a quoted value opened on an earlier line", '---\nname: "n\ndescription: \'a\'\n"\n---\n', None),
            ("a list item", fm(d, "- a"), None), ("a key with no space after the colon", fm(d, "name:x"), None),
            ("a key that starts with a digit", fm(d, "1a: x"), None), ("a merge key", fm(d, "<<: x"), None),
            ("a key of 65 characters", fm(d, key64 + "y: v"), None), ("a key of 2000 characters", fm(d, "k" * 2000 + ": v"), None),
            ("a line under one space", fm("metadata:", " author: x", d), None), ("a line under three spaces", fm("metadata:", "   author: x", d), None),
            ("a line under four spaces", fm("metadata:", "  author: x", "    deeper: z", d), None),
            ("a continuation line under the value", fm(d, "  more text"), None), ("a continuation after an empty line", fm("description: abc", "", "  " + "x" * 2000), None),
            ("a block scalar and its text", fm("description: >-", "  folded"), None), ("a block scalar with nothing under it", fm("description: |"), None),
            ("a block scalar on another key", fm(d, "name: |", "  text"), None),
            # an indented line only below a `key:` line of the margin
            ("an indented line below a `key: value` line", fm("name: x", "  author: z", d), None), ("an indented line first", fm("  author: z", d), None),
            ("an indented line below the description", fm(d, "  author: z"), None),
            ("an indented line below a `key: value` line that follows a `key:` line and its own indented line", fm("m:", "  a: b", d, "  c: d"), None),
            ("a key `Description` beside `description`: another key, and the description is read", fm(d, "Description: 'b'"), "a"),
            # a key written twice
            ("`description` twice", fm(d, "description: 'b'"), None), ("another key twice", fm(d, "name: x", "name: z"), None),
            ("a key twice under one `key:` line", fm(d, "metadata:", "  author: x", "  author: z"), None),
            ("the same key under two `key:` lines (accepted)", fm(d, "one:", "  author: x", "two:", "  author: z"), "a"),
            # values
            ("an unquoted value holding `: `", fm(d, "name: a: b"), None), ("an unquoted value holding ` #`", fm(d, "name: a #b"), None),
            ("an unquoted value ending with a space", fm(d, "name: ab "), None), ("a value after two spaces", fm(d, "name:  ab"), None),
            ("an unquoted value ending with `:`", fm(d, "name: ab:"), None), ("an unquoted value that starts with a digit", fm(d, "version: 4.0.0"), None),
            ("an unquoted date", fm(d, "date: 2026-11-24"), None), ("an unquoted flow sequence", fm(d, "name: [a, b]"), None),
            ("an unquoted value that starts with `-`", fm(d, "x: -a"), None), ("an unquoted anchor", fm(d, "name: &x a"), None), ("an unquoted alias", fm(d, "name: *x"), None), ("an unquoted tag", fm(d, "name: !!str a"), None),
            ("an unquoted `~`", fm(d, "name: ~"), None), ("a single-quoted value never closed", fm("description: 'never closed"), None),
            ("text after the closing single quote", fm("description: 'a' b"), None), ("a comment after the closing single quote", fm("description: 'a' # c"), None),
            ("a space after the closing single quote", fm("description: 'a' "), None), ("a single apostrophe inside single quotes", fm("description: 'a'b'"), None),
            ("three apostrophes inside single quotes", fm("description: 'a'''b'"), None),
            ("a single-quoted value whose line ends with a doubled apostrophe and a letter, not with a quote", fm("description: 'a''b"), None), ("a value that is one single quote", fm("description: '"), None),
            ("a double-quoted value never closed", fm('description: "never closed'), None), ("text after the closing double quote", fm('description: "a" b'), None),
            ("an escaped double quote", fm('description: "a\\"b"'), None), ("a backslash inside double quotes", fm('description: "a\\nb"'), None),
            ("a double quote inside double quotes", fm('description: "a"b"'), None), ("a value that is one double quote", fm('description: "'), None),
            # the description itself
            ("an unquoted description", fm("description: abc"), None), ("an unquoted description of several words", fm("description: plain words and more"), None),
            ("a description that is a `key:` line", fm("description:", "  a: b"), None), ("a description with nothing after the colon", fm("description:", "name: x"), None),
            ("no description", fm("name: x"), None), ("a description only under another key", fm("metadata:", "  description: 'a'"), None),
            ("an empty frontmatter", "---\n---\n", None))
        table += tuple(("the unquoted word %s on another key" % word, fm(d, "flag: " + word), None) for word in (
            "null", "Null", "NULL", "true", "True", "FALSE", "no", "yes", "on", "Off", "y", "N"))
        for label, text, want in table:
            got, why = frontmatter_description(text)
            check("the reader on %s gives %r" % (label, want if want is None or len(want) < 40 else want[:40] + "..."), got == want and (got is None) == bool(why),
                  "got %r (%s) from %r" % (got, why, text[:200]))
        why = frontmatter_description(fm("description:", "name: x"))[1]
        check("the reader on a description with nothing after the colon names the rule and its line", why.startswith("line 2: `description` has a quoted value"), "it said: %s" % why)
    plant("description: the reader's own table: frontmatters of the grammar read to their string, the others refused (must pass)",
          lambda w: None, description_readings, False)

    # The loader's own plants. They live here and not in a plug-in because they test the loader itself.
    one_plant = "def plants(ctx):\n    return [('zz', lambda w: None, False, None)]\n"
    good = hdr + "def run(ctx):\n    ctx.check('zz ok', True)\n\n\n" + one_plant
    okrun = hdr + "def run(ctx):\n    ctx.check('zz ok', True)\n\n\n"

    def add_plugin(fname, text):
        return lambda w: _write(w, os.path.join(PLUGIN_DIR, fname), text)

    def one(name):
        return lambda w: run_plugins(w, only=name)
    plant("loader: plug-in with a syntax error", add_plugin("zzsyntax.py", hdr + "def (:\n"), one("zzsyntax"), True, "invariant plug-in zzsyntax")
    plant("loader: plug-in without run", add_plugin("zznorun.py", hdr + one_plant),
          one("zznorun"), True, "zznorun has no run")
    plant("loader: plug-in whose run raises",
          add_plugin("zzraises.py", hdr + "def run(ctx):\n    raise ValueError('boom')\n\n\n" + one_plant),
          one("zzraises"), True, "invariant plug-in zzraises")
    plant("loader: plug-in whose run registers no check",
          add_plugin("zzsilent.py", hdr + "def run(ctx):\n    print('ok')\n\n\n" + one_plant),
          one("zzsilent"), True, "invariant plug-in zzsilent")
    plant("loader: plug-in without plants",
          add_plugin("zznoplants.py", hdr + "def run(ctx):\n    ctx.check('zz ok', True)\n"),
          one("plugin_contract"), True, "zznoplants")
    plant("loader: constant in a plug-in read nowhere",
          add_plugin("zzconst.py", good + "\nORPHAN_PLUGIN_CONST = 1\n"), check_no_orphan_constants, True, "no script declares")
    plant("loader: helper with a syntax error", add_plugin("_zzhelper.py", "def (:\n"), check_no_orphan_constants, True, "no script declares")
    plant("loader: a sound plug-in is accepted (must pass)", add_plugin("zzgood.py", good), one("zzgood"), False)
    plant("loader: plug-in whose run calls sys.exit(0)",
          add_plugin("zzexit.py", hdr + "import sys\n\n\ndef run(ctx):\n    sys.exit(0)\n\n\n" + one_plant),
          one("zzexit"), True, "invariant plug-in zzexit")
    plant("loader: plug-in whose plants() returns no plant", add_plugin("zzemptyplants.py", okrun + "def plants(ctx):\n    return []\n"),
          one("zzemptyplants"), True, "invariant plug-in zzemptyplants")
    plant("loader: plug-in with a malformed plant tuple", add_plugin("zzbadtuple.py", okrun + "def plants(ctx):\n    return [('x', 1)]\n"),
          one("zzbadtuple"), True, "invariant plug-in zzbadtuple")
    plant("loader: plug-in whose COPY is a string", add_plugin("zzcopystr.py", good + "\nCOPY = 'scripts'\n"),
          one("zzcopystr"), True, "invariant plug-in zzcopystr")
    plant("loader: plug-in whose COPY escapes the tree", add_plugin("zzcopyup.py", good + "\nCOPY = ('../../../etc',)\n"),
          one("zzcopyup"), True, "invariant plug-in zzcopyup")
    plant("loader: plug-in whose COPY is absolute", add_plugin("zzcopyabs.py", good + "\nCOPY = ('/etc',)\n"),
          one("zzcopyabs"), True, "invariant plug-in zzcopyabs")
    plant("loader: a plug-in with a sound COPY tuple is accepted (must pass)", add_plugin("zzcopyok.py", good + "\nCOPY = ('scripts',)\n"),
          one("zzcopyok"), False)
    plant("loader: plug-in whose plants() exits", add_plugin("zzplantsexit.py", okrun + "import sys\n\n\ndef plants(ctx):\n    sys.exit(0)\n"),
          one("zzplantsexit"), True, "invariant plug-in zzplantsexit")

    plant("loader: plants() that never ends is capped and fails",
          add_plugin("zzendless.py", okrun + "import itertools\n\n\ndef plants(ctx):\n    return (('x%d' % i, lambda w: None, False, None) for i in itertools.count())\n"),
          one("zzendless"), True, "invariant plug-in zzendless")
    for label, entry in (("a backslash", "scripts\\\\x"), ("a leading ~", "~/x"), ("a/..", "a/.."), ("an embedded NUL", "sc\0ripts")):
        plant("loader: plug-in whose COPY holds %s" % label, add_plugin("zzcopybad.py", good + "\nCOPY = (%r,)\n" % entry),
              one("zzcopybad"), True, "invariant plug-in zzcopybad")

    def no_plugins(w):
        for f in os.listdir(os.path.join(w, PLUGIN_DIR)):
            if f.endswith(".py") and not f.startswith("_"):
                os.remove(os.path.join(w, PLUGIN_DIR, f))
    plant("loader: no plug-in at all", no_plugins, lambda w: run_plugins(w), True, "invariant plug-ins found")
    plant("loader: a helper (leading underscore) is not loaded as a plug-in (must pass)",
          add_plugin("_zzhelper2.py", "X = 1\n"), one("_zzhelper2"), False, "_zzhelper2")
    plant("loader: a __pycache__ directory is not loaded as a plug-in (must pass)",
          lambda w: os.makedirs(os.path.join(w, PLUGIN_DIR, "__pycache__")), lambda w: run_plugins(w), False, "__pycache__.")
    plant("loader: a helper that is not UTF-8 is one failed check, not a traceback",
          lambda w: open(os.path.join(w, PLUGIN_DIR, "_zzlatin.py"), "wb").write(b"X = '\xe9'\n"), check_no_orphan_constants, True, "no script declares")
    plant("loader: a plug-in that is not UTF-8 is one failed check, not a crash",
          lambda w: open(os.path.join(w, PLUGIN_DIR, "zzlatin.py"), "wb").write(b"# Layer: maintainer\n# caf\xe9\n"),
          lambda w: (check_no_orphan_constants(w), run_plugins(w)), True, "zzlatin")

    def keeps_path(w):
        before = list(sys.path)
        run_plugins(w, only="zzpath")
        same = sys.path == before
        sys.path[:] = before
        check("run_plugins leaves sys.path as it found it", same, "a plug-in changed sys.path for the rest of the run")
    plant("loader: a plug-in that changes sys.path does not leak it (must pass)",
          add_plugin("zzpath.py", hdr + "import sys\n\n\ndef run(ctx):\n    sys.path.insert(0, '/zz-leak')\n    ctx.check('zz ok', True)\n\n\n" + one_plant),
          keeps_path, False)

    def budget_honoured(_w):
        ns = argparse.Namespace(timing=False, budget_s=1.0)
        check("a run over --budget-s exits 1", finish([], ns, time.monotonic() - 100) == 1, "the budget was ignored")
        check("a run inside --budget-s exits 0", finish([], ns, time.monotonic()) == 0, "a run inside the budget failed")
        check("a negative --budget-s is a usage error", usage_error(argparse.Namespace(budget_s=-1)) is not None
              and usage_error(argparse.Namespace(budget_s=0)) is None, "-1 was accepted or 0 was refused")
    plant("loader: --budget-s is honoured and a negative one refused (must pass)", lambda w: None, budget_honoured, False)

    # The parallel engine's own plants. Each runs a copy of THIS script (the plant's own tree holds it) on a tiny synthetic tree of its own
    # (`syn`: bump-version.sh and a few plug-ins that name their plants `zzsyn_...`), with `--match zzsyn_` so only those plants run: the
    # engine is judged on plants whose right answer is known, never on the repository's own.
    syn_plugin = (hdr + "import os\nimport time\n\n\ndef run(ctx):\n"
                  "    ctx.check('zzsyn keeps its marker', 'KEEP' in (ctx.read('scripts', 'bump-version.sh') or ''), 'the marker is gone')\n\n\n"
                  "def _drop(w):\n    open(os.path.join(w, 'scripts', 'bump-version.sh'), 'w').write('nothing\\n')\n\n\n"
                  "def plants(ctx):\n    return [\n%s    ]\n")

    def syn_plants(*rows):
        return syn_plugin % "".join("        %s,\n" % r for r in rows)
    kill_row = "('drops the marker', _drop, True, None)"
    pass_row = "('leaves the marker (must pass)', lambda w: None, False, None)"
    survive_row = "('a plant that survives on purpose', lambda w: None, True, None)"
    slow_row = "('the first plant is the slow one', lambda w: (time.sleep(1.5), _drop(w)), True, None)"
    again_row = "('drops again the marker', _drop, True, None)"
    syn_set = {"zzsyn_a": syn_plants(slow_row, kill_row, pass_row), "zzsyn_b": syn_plants(kill_row, survive_row, pass_row),
               "zzsyn_c": syn_plants(kill_row, again_row, pass_row), "zzsyn_d": syn_plants(survive_row, kill_row, pass_row),
               "zzsyn_e": syn_plants(kill_row, pass_row)}

    def syn_tree(w, plugins):
        syn = os.path.join(w, "syn")
        os.makedirs(os.path.join(syn, "scripts", "invariants"))
        _write(syn, os.path.join("scripts", "bump-version.sh"), "KEEP\n")
        for pname, text in plugins.items():
            _write(syn, os.path.join(PLUGIN_DIR, pname + ".py"), text)

    def nested(w, *flags, env=None, timeout=180):
        """(exit code or None, stdout, stderr) of this script's copy in the plant's tree, run as the selftest of the synthetic tree."""
        argv = [sys.executable, "-B", os.path.join(w, "scripts", "check-consistency.py"), "--selftest", "--root", os.path.join(w, "syn"), "--match", "zzsyn_"]
        return _run_group(argv + list(flags), timeout, env)

    def same_text_in_every_mode(w):
        runs = {label: nested(w, *flags) for label, flags in (("--serial", ("--serial",)), ("--jobs 1", ("--jobs", "1")), ("--jobs 3", ("--jobs", "3")),
                                                               ("--jobs 8", ("--jobs", "8")))}
        want = ["planted zzsyn_a: the first plant is the slow one: killed", "planted zzsyn_a: drops the marker: killed",
                "planted zzsyn_a: leaves the marker (must pass): killed", "planted zzsyn_b: drops the marker: killed",
                "planted zzsyn_b: a plant that survives on purpose: SURVIVED", "planted zzsyn_b: leaves the marker (must pass): killed",
                "planted zzsyn_c: drops the marker: killed", "planted zzsyn_c: drops again the marker: killed",
                "planted zzsyn_c: leaves the marker (must pass): killed", "planted zzsyn_d: a plant that survives on purpose: SURVIVED",
                "planted zzsyn_d: drops the marker: killed", "planted zzsyn_d: leaves the marker (must pass): killed",
                "planted zzsyn_e: drops the marker: killed", "planted zzsyn_e: leaves the marker (must pass): killed"]
        base_rc, base_out, _e = runs["--serial"]
        seen = [ln.strip().split(" -- ")[0] for ln in base_out.splitlines() if ln.strip().startswith("planted ")]
        check("the serial run of the synthetic plants lists them in the order of the plants, the two survivors named, and counts 14 and 12",
              base_rc == 1 and seen == want and "14 planted drifts, 12 killed" in base_out, "rc=%s lines=%s out=%s" % (base_rc, seen, base_out[-300:]))
        for label, (rc, out, err) in runs.items():
            first = next((i + 1 for i, (a, b) in enumerate(zip(out.splitlines(), base_out.splitlines())) if a != b), None)
            check("%s prints exactly the text of --serial and exits as it does" % label, (rc, out) == (base_rc, base_out),
                  "rc %s against %s, first different line %s, stderr: %s" % (rc, base_rc, first, err[-200:]))
    plant("parallel selftest: --serial, --jobs 1, 3 and 8 print the same text and exit code, in the order of the plants and not of completion",
          lambda w: syn_tree(w, syn_set), same_text_in_every_mode, False)

    def refused_options(w):
        script = os.path.join(w, "scripts", "check-consistency.py")
        nothing = "zz no plant is named like this"
        for label, flags, word in (("--jobs 0", ["--selftest", "--jobs", "0"], "--jobs must be 1 or more"),
                                   ("--jobs -2", ["--selftest", "--jobs", "-2"], "--jobs must be 1 or more"),
                                   ("--serial with --jobs", ["--selftest", "--serial", "--jobs", "2"], "opposite things"),
                                   ("--jobs without --selftest", ["--jobs", "2"], "only for --selftest"),
                                   ("--stall-s 0", ["--selftest", "--stall-s", "0"], "--stall-s must be more than zero"),
                                   ("--match that no plant holds", ["--selftest", "--match", nothing], "no plant name holds"),
                                   ("--match that no plant holds, in this process", ["--selftest", "--serial", "--match", nothing], "no plant name holds"),
                                   ("--match that no plant holds, in workers", ["--selftest", "--jobs", "2", "--match", nothing], "no plant name holds")):
            rc, out, err = _run_group([sys.executable, "-B", script, "--root", os.path.join(w, "syn")] + flags, 120)
            check("%s is a usage error: exit 2, says why, runs no plant" % label, rc == 2 and word in err and "planted" not in out,
                  "rc=%s err=%s out=%s" % (rc, err[-200:], out[-200:]))
    plant("parallel selftest: bad options are a usage error (exit 2), never a green run",
          lambda w: syn_tree(w, {"zzsyn_a": syn_plants(kill_row)}), refused_options, False)

    def job_plan(_w):
        table = (((False, None, 1, True), (True, 1)), ((False, None, 2, True), (False, 2)), ((False, None, 32, True), (False, MAX_JOBS)),
                 ((False, None, MAX_JOBS + 1, True), (False, MAX_JOBS)), ((True, None, 32, True), (True, 1)), ((False, 1, 32, True), (False, 1)),
                 ((False, 3, 1, True), (False, 3)), ((False, None, 32, False), (True, 1)), ((False, None, 0, True), (True, 1)))
        for args, want in table:
            got = plan_jobs(*args)
            check("plan_jobs%r is %r" % (args, want), got == want, "got %r" % (got,))
        real = getattr(os, "sched_getaffinity", None)
        try:
            os.sched_getaffinity = lambda _pid: {3}   # a taskset to one CPU
            one = usable_cpus()
            os.sched_getaffinity = lambda _pid: set(range(16))
            sixteen = usable_cpus()
        finally:
            if real is not None:
                os.sched_getaffinity = real
        check("usable_cpus counts the CPUs this process may run on (an affinity of one CPU is one)", (one, sixteen) == (1, 16), "got %r" % ((one, sixteen),))
    plant("parallel selftest: the default is min(8, usable CPUs), one CPU runs in this process, --jobs N is N workers", lambda w: None, job_plan, False)

    def syn_x(second):
        """Four plants of one plug-in; the second is the row given, the others are plain kills."""
        def plain(n):
            return "('the %s plant', _drop, True, None)" % n
        return {"zzsyn_x": syn_plants(plain("first"), second, plain("third"), plain("fourth"))}

    def lost_worker_named(word, *flags):
        """The run of syn_x in two workers fails, counts all four plants, names the one the lost worker did not deliver (and the worker),
        and the other three are reported in their places: a worker that dies loses the plant it was in, not the plants still to run."""
        def fn(w):
            rc, out, err = nested(w, "--jobs", "2", *flags)
            lines = [ln.strip() for ln in out.splitlines() if ln.strip().startswith("planted ")]
            lost = [ln for ln in lines if "did not run to a verdict" in ln]
            check("%s: the run exits 1 and counts all four plants, three killed" % word, rc == 1 and "4 planted drifts, 3 killed" in out,
                  "rc=%s out=%s err=%s" % (rc, out[-400:], err[-200:]))
            check("%s: the plant the worker was in is named a survivor, with the worker" % word,
                  len(lost) == 1 and "zzsyn_x: the second plant" in lost[0] and re.search(r"worker [01] ", lost[0]) is not None, "lost=%s" % lost)
            check("%s: the other three plants are reported in their places" % word,
                  len(lines) == 4 and [ln.endswith(": killed") for ln in lines] == [True, False, True, True], "lines=%s" % lines)
            check("%s: the reason is said in words" % word, bool(lost) and word in lost[0], "lost[0]=%s" % (lost[:1],))
        return fn
    for label, row, word, flags in (
            ("a worker that ends with exit 0 and no `done` line", "('the second plant', lambda w: os._exit(0), True, None)", "ended without its `done` line", ()),
            ("a worker that exits non-zero", "('the second plant', lambda w: os._exit(7), True, None)", "exited 7", ()),
            ("a worker killed by a signal", "('the second plant', lambda w: os.kill(os.getpid(), 9), True, None)", "killed by signal 9", ()),
            ("a worker that is sent SIGTERM (it ends through its own handler)", "('the second plant', lambda w: os.kill(os.getpid(), 15), True, None)", "exited 143", ()),
            ("a worker that hangs", "('the second plant', lambda w: time.sleep(3600), True, None)", "made no progress", ("--stall-s", "8"))):
        plant("parallel selftest: %s fails the run, naming the plants it did not deliver" % label,
              (lambda w, row=row: syn_tree(w, syn_x(row))), lost_worker_named(word, *flags), False)

    def plant_that_raises(w):
        rc, out, err = nested(w, "--jobs", "2")
        lines = [ln.strip() for ln in out.splitlines() if "the second plant" in ln]
        check("a plant that raises inside a worker is a named survivor carrying the exception, and the run exits 1",
              rc == 1 and len(lines) == 1 and "SURVIVED -- the plant itself raised ValueError: planted failure" in lines[0], "rc=%s lines=%s" % (rc, lines))
    plant("parallel selftest: a plant that raises in a worker fails the run, named",
          lambda w: syn_tree(w, syn_x("('the second plant', lambda w: (_ for _ in ()).throw(ValueError('planted failure')), True, None)")), plant_that_raises, False)

    def signal_leaves_nothing(sig, code):
        return lambda w: _signal_leaves_nothing(w, sig, code)

    def _signal_leaves_nothing(w, sig, code):
        priv = os.path.join(w, "private-tmp")
        os.mkdir(priv)
        pidfile = os.path.join(w, "hang.pid")
        env = dict(os.environ, TMPDIR=priv, ZZSYN_PIDFILE=pidfile)
        argv = [sys.executable, "-B", os.path.join(w, "scripts", "check-consistency.py"), "--selftest", "--root", os.path.join(w, "syn"),
                "--match", "zzsyn_", "--jobs", "2"]
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, env=env)
        hung = None
        try:
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline and proc.poll() is None and not (os.path.isfile(pidfile) and os.path.getsize(pidfile) > 0):
                time.sleep(0.05)
            hung = int(open(pidfile, encoding="utf-8").read()) if os.path.isfile(pidfile) and os.path.getsize(pidfile) > 0 else None
            if proc.poll() is None:
                proc.send_signal(sig)
            try:
                rc = proc.wait(timeout=90)
            except subprocess.TimeoutExpired:
                rc = None
            time.sleep(0.2)
            left = sorted(os.listdir(priv))
            alive = hung is not None and _pid_alive(hung)
            check("%s to a parallel run: exit %d, its hung worker is dead, and no temporary tree is left, the one its plant made included" % (sig.name, code), hung is not None and rc == code and not left and not alive,
                  "hung worker pid %s, rc=%s, left=%s, worker alive=%s" % (hung, rc, left, alive))
        finally:
            _kill_group(proc)
            if hung is not None and _pid_alive(hung):
                os.kill(hung, signal.SIGKILL)
    hang_row = ("('hangs', lambda w: (__import__('tempfile').mkdtemp(), open(os.environ['ZZSYN_PIDFILE'], 'w').write(str(os.getpid())), time.sleep(3600)),"
                " True, None)")
    for sig, code in ((signal.SIGTERM, 143), (getattr(signal, "SIGHUP", signal.SIGTERM), 129)):
        plant("parallel selftest: %s to a parallel run kills the workers and leaves no temporary tree" % sig.name,
              lambda w: syn_tree(w, {"zzsyn_h": syn_plants(hang_row, pass_row)}), signal_leaves_nothing(sig, code), False)

    def worker_ends_after_done(w):
        rc, out, err = nested(w, "--jobs", "2")
        check("a worker that delivers every plant and then exits non-zero still fails the run, named",
              rc == 1 and re.search(r"selftest worker [01] ended abnormally: SURVIVED -- exited 5", out) is not None,
              "rc=%s out=%s err=%s" % (rc, out[-400:], err[-200:]))
    late = "('the first plant', lambda w: (__import__('atexit').register(os._exit, 5), _drop(w)), True, None)"
    plant("parallel selftest: a worker that exits non-zero after delivering everything fails the run, named",
          lambda w: syn_tree(w, {"zzsyn_late": syn_plants(late, kill_row, kill_row.replace("drops the marker", "drops it again"))}), worker_ends_after_done, False)

    def lists_must_agree(w):
        rc, out, err = nested(w, "--jobs", "2")
        check("workers that build different lists of plants from one tree fail the run, naming the disagreement",
              rc == 1 and "selftest workers agree on the list of plants" in out, "rc=%s out=%s err=%s" % (rc, out[-400:], err[-200:]))
    odd = (hdr + "import os\n\n\ndef run(ctx):\n    ctx.check('zzsyn nd', True)\n\n\n"
           "def plants(ctx):\n    return [('p%d' % os.getpid(), lambda w: None, False, None), ('q', lambda w: None, False, None)]\n")
    plant("parallel selftest: a plant list that differs between processes fails the run",
          lambda w: syn_tree(w, {"zzsyn_nd": odd}), lists_must_agree, False)

    def each_copy_removed(w):
        for label, flags in (("--serial", ("--serial",)), ("--jobs 2", ("--jobs", "2"))):
            rc, out, err = nested(w, *flags)
            check("%s: a plant's own copy is removed when it is done (the fourth plant sees only its own)" % label, rc == 0 and "4 planted drifts, 4 killed" in out,
                  "rc=%s out=%s err=%s" % (rc, out[-400:], err[-200:]))
    only_mine = (hdr + "import os\n\n\ndef run(ctx):\n"
                 "    mine = [d for d in os.listdir(os.path.dirname(ctx.root)) if d.startswith('plant-')]\n"
                 "    ctx.check('zzsyn f only its own copy is left', len(mine) == 1, '%d copies of earlier plants are still there' % (len(mine) - 1))\n\n\n"
                 "def plants(ctx):\n    return [('plant %d' % i, lambda w: None, False, None) for i in range(4)]\n")
    plant("parallel selftest: every plant's own copy is removed when the plant is done, in this process and in a worker",
          lambda w: syn_tree(w, {"zzsyn_f": only_mine}), each_copy_removed, False)

    def run_exactly_once(w):
        counts = os.path.join(w, "runs.txt")
        rc, out, err = nested(w, "--jobs", "3", env=dict(os.environ, ZZSYN_ONCE=counts))
        ran = open(counts, encoding="utf-8").read().split() if os.path.isfile(counts) else []
        check("with three workers every one of twelve plants is run exactly once (a plant taken by two workers is wasted work, none taken is a hole)",
              rc == 0 and "12 planted drifts, 12 killed" in out and sorted(ran) == ["x"] * 12, "rc=%s runs=%d out=%s err=%s" % (rc, len(ran), out[-300:], err[-200:]))
    counting = (hdr + "import os\n\n\ndef run(ctx):\n    open(os.environ['ZZSYN_ONCE'], 'a').write('x' + chr(10))\n    ctx.check('zzsyn counted', True)\n\n\n"
                "def plants(ctx):\n    return [('plant %d' % i, lambda w: None, False, None) for i in range(12)]\n")
    plant("parallel selftest: every plant is run exactly once however many workers share them",
          lambda w: syn_tree(w, {"zzsyn_once": counting}), run_exactly_once, False)

    def fake_workers(w):
        """`_run_workers` itself, with workers that are not the real ones: each way of not delivering is a failed result, named, and fast."""
        plan = "import json; print('SDR-SELFTEST-WORKER ' + json.dumps({'kind': 'plan', 'names': ['a plant'], 'perPlugin': {}}))"
        for label, code, word, stall in (("is never started", None, "could not be started", None),
                                         ("prints nothing and exits 0", "pass", "never sent its plan", None),
                                         ("speaks a protocol that cannot be read", "print('SDR-SELFTEST-WORKER {not json')", "cannot be read", None),
                                         ("hangs without a word", "import time; time.sleep(600)", "made no progress", 2),
                                         ("sends its plan and no verdict", plan, "did not run to a verdict", None)):
            started = time.monotonic()
            work = tempfile.mkdtemp(dir=w)
            res, _pp, _timing, _stats, rc = _run_workers(w, work, argparse.Namespace(stall_s=stall, match=None), 2,
                                                         argv_for=lambda k, n, wd, code=code: [sys.executable, "-B", "-c", code] if code else ["/nonexistent-zz/none"])
            bad = [r for r in res if not r[1]]
            check("a worker that %s is a failed result with its reason, and fast" % label,
                  rc is None and bad and len(bad) == len(res) and any(word in r[0] + r[2] for r in bad) and time.monotonic() - started < 60,
                  "rc=%s results=%s after %.0fs" % (rc, res, time.monotonic() - started))
    plant("parallel selftest: workers that are not started, say nothing, speak garbage, hang or send no verdict are failed results with their reasons",
          lambda w: None, fake_workers, False)

    def straggler_killed(w):
        pidfile = os.path.join(w, "straggler.pid")
        sleeper = None
        try:
            rc, out, err = nested(w, "--jobs", "2", env=dict(os.environ, ZZSYN_PIDFILE=pidfile))
            sleeper = int(open(pidfile, encoding="utf-8").read()) if os.path.isfile(pidfile) and os.path.getsize(pidfile) > 0 else None
            deadline = time.monotonic() + 5
            while sleeper is not None and time.monotonic() < deadline and _pid_alive(sleeper):
                time.sleep(0.1)
            check("a process a worker left running (a plant started a `sleep`) is killed when the worker ends, and the run is otherwise unharmed",
                  sleeper is not None and not _pid_alive(sleeper) and rc == 0 and "4 planted drifts, 4 killed" in out,
                  "sleeper %s alive=%s rc=%s out=%s" % (sleeper, sleeper is not None and _pid_alive(sleeper), rc, out[-300:]))
        finally:
            if sleeper is not None and _pid_alive(sleeper):
                os.kill(sleeper, signal.SIGKILL)
    spawn_row = ("('the second plant', lambda w: (open(os.environ['ZZSYN_PIDFILE'], 'w').write(str(__import__('subprocess').Popen(['sleep', '120']).pid)), _drop(w)), True, None)")
    plant("parallel selftest: a process a worker leaves running is killed with its group when the worker ends",
          lambda w: syn_tree(w, syn_x(spawn_row)), straggler_killed, False)

    def a_raising_unit(_w):
        got = [_run_unit("u", lambda: 1 // 0), _run_unit("v", lambda: sys.exit(3)), _run_unit("w", lambda: ("w", True, "fine"))]
        check("a unit that raises (or exits) is a failed result carrying its name and the exception, and a sound one passes through",
              got[0][:2] == ("u", False) and "ZeroDivisionError" in got[0][2] and got[1][:2] == ("v", False) and "SystemExit" in got[1][2] and got[2] == ("w", True, "fine"),
              "got %r" % (got,))
    plant("parallel selftest: a unit that raises is a failed result with its name, never a crash of the whole run", lambda w: None, a_raising_unit, False)

    def worker_follows_its_parent(w):
        priv = os.path.join(w, "private-tmp")
        os.mkdir(priv)
        pidfile = os.path.join(w, "pids")
        env = dict(os.environ, TMPDIR=priv, ZZSYN_PIDFILE=pidfile)
        argv = [sys.executable, "-B", os.path.join(w, "scripts", "check-consistency.py"), "--selftest", "--root", os.path.join(w, "syn"),
                "--match", "zzsyn_", "--jobs", "2"]
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, env=env)
        pids = set()

        def seen():
            try:
                with open(pidfile, encoding="utf-8") as fh:
                    return {int(x) for x in fh.read().split()}
            except (OSError, ValueError):
                return set()
        try:
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline and proc.poll() is None and len(seen()) < 2:
                time.sleep(0.05)
            pids = seen()
            proc.kill()   # the parent only, with no chance to clean up: the workers are in sessions of their own
            proc.wait()
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and any(_pid_alive(p) for p in pids):
                time.sleep(0.1)
            alive = sorted(p for p in pids if _pid_alive(p))
            check("a worker whose parent was killed ends by itself (its next verdict meets a closed pipe): both workers are gone within 30 s of the kill",
                  len(pids) == 2 and not alive, "workers seen %s, still alive %s" % (sorted(pids), alive))
        finally:
            for p in pids:
                if _pid_alive(p):
                    os.kill(p, signal.SIGKILL)
            _kill_group(proc)
    steady = [("('plant %d', lambda w: (open(os.environ['ZZSYN_PIDFILE'], 'a').write(str(os.getpid()) + chr(10)), time.sleep(1)), False, None)" % i) for i in range(200)]
    plant("parallel selftest: a worker whose parent was killed ends by itself instead of running on",
          lambda w: syn_tree(w, {"zzsyn_s": syn_plants(*steady)}), worker_follows_its_parent, False)

    # The third state's own plants: the local vocabulary present, absent or broken. Each is a nested run of this script's copy on a small tree of its
    # own (one plug-in that asks for the vocabulary, and the loader), with BOTH variables set or removed by the plant itself, so no verdict here
    # depends on what the caller's environment holds (the release gate exports SDR_RELEASE=1 for the whole run). They run in every clone: a file that
    # the loader accepts cannot be made by a test, so what needs the vocabulary PRESENT is judged only where it is.
    voc_plugin = (hdr + "def run(ctx):\n    v = ctx.vocab('zzvoc needs the vocabulary')\n    if v is not None:\n        ctx.check('zzvoc needs the vocabulary', bool(v.components))\n\n\n"
                  "def plants(ctx):\n    return [('zzsyn_must_pass', lambda w: None, False, None), ctx.vocab_plant('zzsyn_word', lambda v: (lambda w: None), False, None)]\n")
    door_plugin = hdr + "def run(ctx):\n    ctx.not_run('zzdoor says not run')\n\n\n" + one_plant

    def voc_tree(w):
        syn = os.path.join(w, "syn")
        os.makedirs(os.path.join(syn, PLUGIN_DIR))
        _write(syn, "SKILL.md", "---\nname: x\n---\n")
        _write(syn, os.path.join("scripts", "bump-version.sh"), "KEEP\n")
        shutil.copy(os.path.join(w, PLUGIN_DIR, "_vocab.py"), os.path.join(syn, PLUGIN_DIR, "_vocab.py"))
        _write(syn, os.path.join(PLUGIN_DIR, "zzvoc.py"), voc_plugin)
        _write(syn, os.path.join(PLUGIN_DIR, "zzdoor.py"), door_plugin)

    def voc_run(w, flags, **env):
        """(exit code, stdout, stderr) of the checker's copy on the small tree, in an environment where the two variables are exactly what `env` says."""
        clean = {k: v for k, v in os.environ.items() if k not in ("SDR_VOCABULARY", "SDR_RELEASE")}
        clean.update(env)
        return _run_group([sys.executable, "-B", os.path.join(w, "scripts", "check-consistency.py"), "--root", os.path.join(w, "syn")] + list(flags), 180, clean)

    def vocabulary_states(w):
        only, item = ["--only", "zzvoc"], "%s: zzvoc needs the vocabulary" % NOT_RUN_TEXT
        rc, out, err = voc_run(w, only)
        check("without the vocabulary a check that needs it prints its NOT RUN line, both verdict lines carry the count, the run is green and the item is not among the checks",
              rc == 0 and ("  - " + item) in out and re.search(r"(?m)^2 checks, 0 failed, 1 not run \(no local vocabulary\)$", out) is not None
              and re.search(r"(?m)^! 1 check\(s\) did not run:.*a release is refused", out) is not None, "rc=%s out=%s err=%s" % (rc, out[-500:], err[-200:]))
        rc, out, err = voc_run(w, only, SDR_RELEASE="1")
        check("without the vocabulary in a release the same check is FAILED with the sentence, and nothing is counted as not run",
              rc == 1 and RELEASE_SENTENCE in out and "not run (no local vocabulary)" not in out and "✗ zzvoc needs the vocabulary" in out, "rc=%s out=%s err=%s" % (rc, out[-500:], err[-200:]))
        junk = os.path.join(w, "junk")
        os.makedirs(os.path.join(junk, "adir"))
        _write(junk, "cut.json", '{"schema": ')
        _write(junk, "empty.json", "{}\n")
        with open(os.path.join(junk, "other.json"), "wb") as fh:
            fh.write(tree_vocab_module(w).synthetic_document())
        os.symlink(os.path.join(junk, "other.json"), os.path.join(junk, "link.json"))
        forms = (("a path that does not exist", os.path.join(junk, "none.json")), ("a directory", os.path.join(junk, "adir")), ("cut JSON", os.path.join(junk, "cut.json")),
                 ("an empty object", os.path.join(junk, "empty.json")), ("a well-formed file that is not the sealed one", os.path.join(junk, "other.json")),
                 ("a symbolic link", os.path.join(junk, "link.json")), ("a relative path", "other.json"), ("an empty value", ""))
        for label, value in forms:
            for release in ((), (("SDR_RELEASE", "1"),)):
                rc, out, err = voc_run(w, only, SDR_VOCABULARY=value, **dict(release))
                check("a broken vocabulary (%s)%s is a FAILED check with its reason, never NOT RUN" % (label, " in a release" if release else ""),
                      rc == 1 and "✗ zzvoc needs the vocabulary" in out and "could not be judged" in out and NOT_RUN_TEXT not in out, "rc=%s out=%s err=%s" % (rc, out[-400:], err[-200:]))
        if VOCAB_STATE == "present":
            real = os.environ.get("SDR_VOCABULARY", "")
            rc, out, err = voc_run(w, only, SDR_VOCABULARY=real, SDR_RELEASE="1")
            check("with the vocabulary the check runs, in a release too, and the verdict line carries no count", rc == 0 and "✓ zzvoc needs the vocabulary" in out and "not run" not in out,
                  "rc=%s out=%s err=%s" % (rc, out[-400:], err[-200:]))
            rc, out, err = voc_run(w, ["--only", "zzdoor"], SDR_VOCABULARY=real)
            check("a plug-in that reports NOT RUN while the vocabulary is present is a FAILED check", rc == 1 and "✗ zzdoor says not run" in out and "while the local vocabulary is present" in out,
                  "rc=%s out=%s err=%s" % (rc, out[-400:], err[-200:]))
    plant("vocabulary: absent is loud, counted and green; absent in a release and every broken form are failures; present judges (must pass)", voc_tree, vocabulary_states, False)

    def vocabulary_plants(w):
        global VOCAB_STATE
        flags = ["--selftest", "--match", "zzsyn_"]
        want = ["planted %s: zzvoc: zzsyn_must_pass" % NOT_RUN_TEXT, "planted %s: zzvoc: zzsyn_word" % NOT_RUN_TEXT]
        for mode in (["--serial"], ["--jobs", "2"]):
            rc, out, err = voc_run(w, flags + mode)
            lines = [ln.strip() for ln in out.splitlines() if ln.strip().startswith("planted ")]
            check("%s: without the vocabulary a must-pass plant whose check asks for it and a plant that needs a word are NOT RUN (never killed), the verdict line counts them, "
                  "the plug-in is listed, exit 0" % " ".join(mode), rc == 0 and lines == want and "\n0 planted drifts, 0 killed, 2 not run (no local vocabulary)\n" in out
                  and "plug-ins whose plants all did not run (no local vocabulary): zzvoc" in out, "rc=%s out=%s err=%s" % (rc, out[-500:], err[-200:]))
        rc, out, err = voc_run(w, flags + ["--serial"], SDR_RELEASE="1")
        check("without the vocabulary in a release the same selftest is refused with the sentence", rc == 1 and RELEASE_SENTENCE in out, "rc=%s out=%s err=%s" % (rc, out[-400:], err[-200:]))
        if VOCAB_STATE == "present":
            rc, out, err = voc_run(w, flags + ["--jobs", "2"], SDR_VOCABULARY=os.environ.get("SDR_VOCABULARY", ""), SDR_RELEASE="1")
            check("with the vocabulary both plants are judged in worker processes (a worker receives the variable): 2 planted drifts, 2 killed, no count",
                  rc == 0 and "\n2 planted drifts, 2 killed\n" in out and NOT_RUN_TEXT not in out, "rc=%s out=%s err=%s" % (rc, out[-400:], err[-200:]))
        saved, buf = VOCAB_STATE, io.StringIO()
        try:
            VOCAB_STATE = "present"
            with contextlib.redirect_stdout(buf):
                rc = _report([("p: a plant", None, "")], {"p": 1}, argparse.Namespace(match="x", timing=False), [], [])
        finally:
            VOCAB_STATE = saved
        check("a NOT RUN unit while the run has the vocabulary fails the selftest (a worker or a copy judged without it)", rc == 1 and "while the local vocabulary is present" in buf.getvalue(),
              "rc=%s out=%s" % (rc, buf.getvalue()[-300:]))
    plant("vocabulary: plants that did not run are counted apart, accepted only without the vocabulary, refused in a release (must pass)", voc_tree, vocabulary_plants, False)

    # The opt-in run paths (`--parse-cache`, `--plugin-jobs 4`) print what the default prints. One clean-copy comparison: the copy every plant starts from, plus
    # what a whole run needs to reach its verdict (SKILL.md, guide/, the READMEs), judged by this script's copy once per mode, the modes side
    # by side (so the unit costs about one run, not one per mode). No `--timing`: every line must be equal. The copy's PLUGIN_TIMEOUT_S is
    # rewritten to STALL_S: this unit runs beside the selftest's workers, and a child killed for load alone would make it red; the ceiling is
    # judged by its own plant (`plugin jobs: a child that passes the ceiling ...`).
    def whole_run_tree(w):
        path = os.path.join(w, "scripts", "check-consistency.py")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        text, n = re.subn(r"(?m)^PLUGIN_TIMEOUT_S = \d+$", "PLUGIN_TIMEOUT_S = %d" % STALL_S, text)
        if n != 1:
            raise RuntimeError("selftest plant: no `PLUGIN_TIMEOUT_S = <seconds>` line in the copy of check-consistency.py")
        _write(w, os.path.join("scripts", "check-consistency.py"), text)
        for rel in ["SKILL.md", "guide"] + _sorted_basenames(root, "README*.md"):
            src, dst = os.path.join(root, rel), os.path.join(w, rel)
            if os.path.isdir(src):
                shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"), dirs_exist_ok=True)
            elif os.path.isfile(src):
                shutil.copy(src, dst)

    def opt_in_same_lines(w):
        modes = (("the default run", ()), ("--parse-cache", ("--parse-cache",)), ("--plugin-jobs 4", ("--plugin-jobs", "4")))
        script, runs = os.path.join(w, "scripts", "check-consistency.py"), {}

        def one_mode(label, flags):
            runs[label] = _run_group([sys.executable, "-B", script, "--root", w] + list(flags), STALL_S)
        threads = [threading.Thread(target=one_mode, args=m) for m in modes]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        rc, out, err = runs[modes[0][0]]
        check("the clean copy's default run reaches its verdict line and runs the plug-ins",
              rc is not None and re.search(r"(?m)^\d+ checks, \d+ failed", out) is not None and "✓ invariant plug-ins found" in out,
              "rc=%s out=%s err=%s" % (rc, out[-300:], err[-300:]))
        for label, _flags in modes[1:]:
            mrc, mout, merr = runs[label]
            pairs = list(itertools.zip_longest(mout.splitlines(), out.splitlines()))
            first = next((i for i, (a, b) in enumerate(pairs) if a != b), None)
            check("%s prints exactly the lines of the default run on the clean copy and exits as it does" % label, (mrc, mout) == (rc, out),
                  "rc %s against %s; first different line %s: %r against %r; stderr: %s" % (
                      mrc, rc, None if first is None else first + 1, pairs[first][0] if first is not None else "", pairs[first][1] if first is not None else "",
                      merr[-200:]))
    plant("opt-in run paths: on the clean copy, --parse-cache and --plugin-jobs 4 print the lines of the default run and exit as it does (must pass)",
          whole_run_tree, opt_in_same_lines, False)

    # A cache keyed by the path alone serves a file changed during the run stale: a synthetic plug-in rewrites a file between two `ctx.parse`
    # calls of one run, under --parse-cache, and fails when the second call returns the first text's tree. It also parses a file that does not
    # parse twice: a failure is never cached, so each call is its own `cannot parse` check (a cache that kept None would print one).
    twice_plugin = (hdr + "import os\n\n\ndef run(ctx):\n"
                    "    path = os.path.join(ctx.root, 'scripts', 'zzsyn_twice.py')\n"
                    "    with open(path, 'w') as fh:\n        fh.write('OLD_NAME = 1' + chr(10))\n"
                    "    first = ctx.parse('scripts/zzsyn_twice.py')\n"
                    "    with open(path, 'w') as fh:\n        fh.write('NEW_NAME = 2' + chr(10))\n"
                    "    second = ctx.parse('scripts/zzsyn_twice.py')\n"
                    "    got = [t.body[0].targets[0].id if t is not None and t.body else None for t in (first, second)]\n"
                    "    ctx.check('zzsyn the second parse of a changed file reads its new text', got == ['OLD_NAME', 'NEW_NAME'], 'the two parses gave %s' % got)\n"
                    "    with open(os.path.join(ctx.root, 'scripts', 'zzsyn_broken.py'), 'w') as fh:\n        fh.write('def (:' + chr(10))\n"
                    "    ctx.parse('scripts/zzsyn_broken.py')\n    ctx.parse('scripts/zzsyn_broken.py')\n\n\n"
                    + one_plant)

    def cache_follows_the_text(w):
        rc, out, err = _run_group([sys.executable, "-B", os.path.join(w, "scripts", "check-consistency.py"), "--root", os.path.join(w, "syn"),
                                   "--parse-cache", "--only", "zzsyn_twice"], 120)
        check("under --parse-cache a file changed between two ctx.parse calls of one run is parsed again, never served stale",
              "✓ zzsyn the second parse of a changed file reads its new text" in out, "rc=%s out=%s err=%s" % (rc, out[-400:], err[-200:]))
        broken = [ln for ln in out.splitlines() if ln == "  ✗ cannot parse scripts/zzsyn_broken.py"]
        check("under --parse-cache a file that does not parse is a failed `cannot parse` check on each of its two parses (a failure is never cached)",
              rc == 1 and len(broken) == 2, "rc=%s cannot-parse lines=%d out=%s err=%s" % (rc, len(broken), out[-400:], err[-200:]))

    def twice_tree(w):
        syn_tree(w, {"zzsyn_twice": twice_plugin})
        _write(os.path.join(w, "syn"), "SKILL.md", "---\nname: x\n---\n")
    plant("parse cache: a file changed between two parses of one run is parsed again, keyed by its text and not its path alone, and a failed parse is never cached (must pass)",
          twice_tree, cache_follows_the_text, False)

    # `--plugin-jobs`: a child that breaks its contract is ONE failed check naming its plug-in, `invariant plug-in NAME (parallel child): ...`.
    # Each plant is a whole run (`--plugin-jobs 2`) of this script's copy on a synthetic tree (the syn_tree machinery, plus the few files a
    # whole run needs to reach its verdict) holding a sound plug-in and `zzsyn_child`, whose run breaks one condition. The ceiling's tree holds
    # `zzsyn_child` alone: under a ceiling of 1 s a loaded machine could kill the sound child too.
    def child_tree(body, ceiling=None):
        def edit(w):
            plugin = hdr + "import atexit\nimport os\nimport time\n\n\ndef run(ctx):\n    ctx.check('zzsyn child judged', True)\n    %s\n\n\n" % body + one_plant
            syn_tree(w, {"zzsyn_child": plugin} if ceiling is not None else {"zzsyn_child": plugin, "zzsyn_sound": good})
            syn = os.path.join(w, "syn")
            _write(syn, "SKILL.md", "---\nname: x\n---\n")
            _write(syn, "README.md", "# x\n")
            os.makedirs(os.path.join(syn, "guide"))
            _write(syn, os.path.join("guide", "x.md"), "# x\n")
            if ceiling is not None:
                path = os.path.join(w, "scripts", "check-consistency.py")
                with open(path, encoding="utf-8") as fh:
                    text = fh.read()
                text, n = re.subn(r"(?m)^PLUGIN_TIMEOUT_S = \d+$", "PLUGIN_TIMEOUT_S = %d" % ceiling, text)
                if n != 1:
                    raise RuntimeError("selftest plant: no `PLUGIN_TIMEOUT_S = <seconds>` line in the copy of check-consistency.py")
                _write(w, os.path.join("scripts", "check-consistency.py"), text)
        return edit

    def child_named(word):
        def fn(w):
            rc, out, err = _run_group([sys.executable, "-B", os.path.join(w, "scripts", "check-consistency.py"), "--root", os.path.join(w, "syn"),
                                       "--plugin-jobs", "2"], 120)
            mine = [ln.strip() for ln in out.splitlines() if ln.startswith("  ✗ ") and "zzsyn_child" in ln]
            sound = [ln for ln in out.splitlines() if ln.startswith("  ✗ ") and "zzsyn_sound" in ln]
            # a child that ends with os._exit, or is killed at the ceiling, loses what it had not flushed, its check line included
            shown = "✓ zzsyn child judged" in out or word in ("printed no verdict line", "passed its ceiling of 1 s")
            check("--plugin-jobs 2 with a child that %s: exactly one failed check names the plug-in, `invariant plug-in zzsyn_child (parallel child): ...`, "
                  "the sound plug-in beside it passes, exit 1" % word,
                  rc == 1 and len(mine) == 1 and mine[0].startswith("✗ invariant plug-in zzsyn_child (parallel child): ") and word in mine[0] and not sound and shown,
                  "rc=%s mine=%s sound=%s out=%s err=%s" % (rc, mine, sound, out[-400:], err[-200:]))
        return fn
    for label, body, word, ceiling in (
            ("prints no verdict line", "os._exit(0)", "printed no verdict line", None),
            ("prints a line after its verdict", "atexit.register(print, 'a line after the verdict')", "not its last non-empty line", None),
            ("prints a check line it did not register", "print('  ✓ zzsyn a check nobody registered')", "its verdict counts 2 checks, 0 failed, 0 not run and it printed 3, 0, 0", None),
            ("exits 5 with no failed check", "atexit.register(os._exit, 5)", "it exited 5 with 0 failed", None),
            ("passes the ceiling (PLUGIN_TIMEOUT_S rewritten to 1 s in this copy)", "time.sleep(6)", "passed its ceiling of 1 s", 1)):
        plant("plugin jobs: a child that %s is one failed check naming its plug-in" % label, child_tree(body, ceiling), child_named(word), False)

    def judged_outputs(_w):
        v = "plug-in zz: 2 checks, 1 failed, 0 not run\n"
        table = (("a sound child with a failed check", 1, "  ✓ a\n  ✗ b\n      why\n" + v, ""),
                 ("a sound child with no failed check", 0, "  ✓ a\n  ✓ b\n" + v.replace("1 failed", "0 failed"), ""),
                 ("a child whose verdict is cut (no newline)", 1, "  ✓ a\n  ✗ b\n" + v.rstrip("\n"), "cut"),
                 ("a child with F >= 1 that exits 0", 0, "  ✓ a\n  ✗ b\n" + v, "it exited 0 with 1 failed"),
                 ("a child that printed two verdict lines", 1, "  ✓ a\n  ✗ b\n" + v + v, "not its last non-empty line"),
                 ("a child whose verdict names another plug-in", 1, "  ✓ a\n  ✗ b\n" + v.replace("zz:", "zy:"), "no verdict line"),
                 ("a child that could not be started", "start", "", "could not be started"),
                 ("a child with no output that exits 0", 0, "", "no verdict line"))
        for label, rc, out, want in table:
            _body, seen, what = judge_child("zz", rc, out)
            check("judge_child on %s says %r" % (label, want or "nothing wrong"), (want in what) if want else what == "", "it said %r (seen %r)" % (what, seen))
        body, seen, what = judge_child("zz", 1, "  ✓ a\n  ✗ b\n      why\n  - %s: c\n" % NOT_RUN_TEXT + v.replace("0 not run", "1 not run"))
        check("judge_child keeps every line but the verdict, in order, and reads the checks from them",
              what == "" and body == ["  ✓ a", "  ✗ b", "      why", "  - %s: c" % NOT_RUN_TEXT] and seen == [("pass", "a"), ("fail", "b"), ("not run", "c")],
              "what=%r body=%r seen=%r" % (what, body, seen))
    plant("plugin jobs: judge_child on outputs whose right answer is known, the cut verdict and a failed child that exits 0 among them (must pass)",
          lambda w: None, judged_outputs, False)

    def plugin_jobs_refused(w):
        script = os.path.join(w, "scripts", "check-consistency.py")
        for label, flags, word in (("--plugin-jobs with --selftest", ["--selftest", "--plugin-jobs", "2"], "not for --selftest"),
                                   ("--plugin-child with --selftest", ["--selftest", "--plugin-child", "zzsyn_sound"], "--plugin-child are for a check run"),
                                   ("--plugin-jobs with --only", ["--plugin-jobs", "2", "--only", "zzsyn_sound"], "pick one"),
                                   ("--plugin-jobs 0", ["--plugin-jobs", "0"], "--plugin-jobs must be 1 or more"),
                                   ("--plugin-jobs -3", ["--plugin-jobs", "-3"], "--plugin-jobs must be 1 or more"),
                                   ("--plugin-jobs two", ["--plugin-jobs", "two"], "invalid int value"),
                                   ("--plugin-jobs 1.5", ["--plugin-jobs", "1.5"], "invalid int value"),
                                   ("--plugin-child with --only", ["--plugin-child", "zzsyn_sound", "--only", "zzsyn_sound"], "takes neither")):
            rc, out, err = _run_group([sys.executable, "-B", script, "--root", os.path.join(w, "syn")] + flags, 120)
            check("%s is a usage error: exit 2, says why, judges nothing" % label, rc == 2 and word in err and "checks," not in out and "planted" not in out,
                  "rc=%s err=%s out=%s" % (rc, err[-200:], out[-200:]))
    plant("plugin jobs: bad options are a usage error (exit 2), never a green run", child_tree("pass"), plugin_jobs_refused, False)

    # Every loaded plug-in's own plants, each against a copy that holds that plug-in's COPY paths. A plug-in that
    # contributes no plant is a failed result, so skipping this loop cannot end in a green.
    per_plugin = {}
    ext_trees = {}

    def ext_tree(pname, mod):
        """The copy of `base` plus the plug-in's COPY paths, built the first time one of its plants runs (in whichever process that is)."""
        if pname not in ext_trees:
            ext = os.path.join(tmp, "base-" + pname)
            shutil.copytree(base, ext)
            for rel in tuple(mod.COPY if hasattr(mod, "COPY") else ()):
                src, dst = os.path.join(root, rel), os.path.join(ext, rel)
                if os.path.exists(dst):
                    continue
                os.makedirs(os.path.dirname(dst) or ext, exist_ok=True)
                if os.path.isdir(src):
                    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
                elif os.path.isfile(src):
                    shutil.copy(src, dst)
            ext_trees[pname] = ext
        return ext_trees[pname]

    def fixed(name, ok, detail):
        units.append((name, lambda: (name, ok, detail)))

    def per_plugin_plant(pname, mod, pl_name, pl_edit, pl_expect, pl_only):
        name = "%s: %s" % (pname, pl_name)
        if pl_edit is plant_not_run:
            return fixed(name, None, "the plant needs a word of the local vocabulary")
        units.append((name, lambda: run_plant(ext_tree(pname, mod), tmp, name, pl_edit,
                                              lambda w: run_plugins(w, only=pname), pl_expect, pl_only)))
    for pname, mod, _err in load_plugins(root):
        if mod is None:
            fixed("plug-in %s: loads" % pname, False, _err)
            continue
        listed, bad = plugin_plants(mod, root)
        if bad:
            fixed("plug-in %s: plants and COPY are well formed" % pname, False, "; ".join(bad))
            continue
        for pl_name, pl_edit, pl_expect, pl_only in listed:
            per_plugin_plant(pname, mod, pl_name, pl_edit, pl_expect, pl_only)
            per_plugin[pname] = per_plugin.get(pname, 0) + 1
    for pname, _m, _e in load_plugins(root):
        if per_plugin.get(pname, 0) < 1:
            fixed("plug-in %s: contributes at least one plant" % pname, False, "no plant of its own ran")
    return units, per_plugin


SCRUB_ERROR = ""   # why sdrlib.py could not be loaded to scrub git's environment ("" when it was, or when this checker has no sdrlib.py beside it)


def scrub_git_environment():
    """The plug-ins run in this process and some start git (`git -C <root> show`): a hook's GIT_DIR or GIT_INDEX_FILE must not
    redirect them, and nor must the workers' and the copies' children inherit it. The helper is sdrlib's, loaded by path
    (this checker is not an importer). A checker with NO sdrlib.py beside it is reported by the kernel plug-ins, and a crash here would hide
    that, so it goes on without the scrub; one whose sdrlib.py exists and does not load is LOUD: one line on stderr and SCRUB_ERROR, which the
    git_isolation plug-in turns into a failed check (the plug-ins that start git would otherwise keep the caller's GIT_DIR in silence)."""
    global SCRUB_ERROR
    sys.dont_write_bytecode = True
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sdrlib.py")
    if not os.path.isfile(path):
        return
    try:
        spec = importlib.util.spec_from_file_location("sdrlib", path)
        sdrlib = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sdrlib)
        sdrlib.scrub_git_environ()
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - reported, never swallowed
        SCRUB_ERROR = "%s: %s: %s" % (path, type(exc).__name__, exc)
        print("check-consistency: git's environment was NOT scrubbed, " + SCRUB_ERROR, file=sys.stderr)


def init_vocabulary(root):
    """The state of the local vocabulary for this run, resolved ONCE, by the loader that sits beside this checker, for the tree it was given
    (`--root`): a present list's path is exported, so every worker, nested run and tree copy reads the same file through the variable."""
    global VOCAB_STATE, VOCAB_WHY
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "invariants", "_vocab.py")
    if not os.path.isfile(path):
        VOCAB_STATE, VOCAB_WHY = "no-loader", "scripts/invariants/_vocab.py does not exist beside the checker"
        return
    try:
        spec = importlib.util.spec_from_file_location("sdr_vocab_of_the_checker", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        if (mod.NOT_RUN, mod.RELEASE_SENTENCE) != (NOT_RUN_TEXT, RELEASE_SENTENCE):
            raise ValueError("the checker and the loader disagree on the two fixed texts")
        VOCAB_STATE, VOCAB_WHY = mod.export(root)
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - a loader that cannot say is "could not judge", never "no list"
        VOCAB_STATE, VOCAB_WHY = "broken", "%s: %s" % (type(exc).__name__, exc)
    if VOCAB_STATE == "broken":
        print("check-consistency: the local vocabulary could not be judged: " + VOCAB_WHY, file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=".")
    ap.add_argument("--selftest", action="store_true", help="plant one drift per rail invariant in a temporary copy")
    ap.add_argument("--only", metavar="NAME", help="run only the invariant plug-in scripts/invariants/NAME.py")
    ap.add_argument("--timing", action="store_true", help="print the seconds each plug-in took")
    ap.add_argument("--budget-s", type=float, metavar="N", help="exit 1 when the whole run took longer than N seconds")
    ap.add_argument("--parse-cache", action="store_true", help="opt-in: Ctx.parse keeps one tree per (file, sha256 of its text) for this run (same lines; selftest workers get it too)")
    ap.add_argument("--plugin-jobs", type=int, metavar="N", help="opt-in: run each invariant plug-in in a child process, N at a time (1: in this process, as by default); not with --selftest or --only")
    ap.add_argument("--plugin-child", metavar="NAME", help=argparse.SUPPRESS)   # one child of --plugin-jobs: the parent passes it, nobody types it
    ap.add_argument("--serial", action="store_true", help="with --selftest: every plant in this process, one after the other (the default runs them in worker processes)")
    ap.add_argument("--jobs", type=int, metavar="N", help="with --selftest: N worker processes (default: the smaller of %d and the CPUs this process may use; on one CPU, --serial)" % MAX_JOBS)
    ap.add_argument("--match", metavar="TEXT", help="with --selftest: only the plants whose name holds TEXT (a fast subset for the maintainer; the clean-copy check does not run)")
    ap.add_argument("--stall-s", type=float, metavar="N", help="with --selftest: kill a worker that finishes no plant for N seconds (default %g)" % STALL_S)
    ap.add_argument("--slice", metavar="K/N", help=argparse.SUPPRESS)    # a worker's own assignment: the parent passes these three, nobody types them
    ap.add_argument("--work", metavar="DIR", help=argparse.SUPPRESS)
    ap.add_argument("--claims", metavar="DIR", help=argparse.SUPPRESS)
    args = ap.parse_args()
    global parse_cache
    parse_cache = {} if args.parse_cache else None
    scrub_git_environment()
    root = os.path.abspath(args.root)
    init_vocabulary(root)
    bad = selftest_usage_error(args)
    if bad:
        print(bad, file=sys.stderr)
        return 2
    if args.selftest:
        return selftest(root, args)
    if not os.path.isfile(os.path.join(root, "SKILL.md")):
        print("no SKILL.md at %s — run from the repo root or pass --root" % root,
              file=sys.stderr)
        return 2
    bad = usage_error(args)
    if bad:
        print(bad, file=sys.stderr)
        return 2
    started = time.monotonic()
    if args.only is not None:
        known = [n for n, _m, _e in load_plugins(root)]
        if args.only not in known:
            print("no such invariant plug-in: %s (known: %s)" % (args.only, ", ".join(known) or "none"), file=sys.stderr)
            return 2
        print("spec-driven-roadmap: consistency check, plug-in %s only\n" % args.only)
        return finish(run_plugins(root, only=args.only), args, started)
    if args.plugin_child is not None:
        return plugin_child(root, args.plugin_child)

    print("spec-driven-roadmap: consistency check\n")
    print("versions"); check_versions(root)
    print("cross-file pointers"); check_section_pointers(root)
    check_generated_blocks_never_start_a_line(root)
    print("counted facts"); check_rule_count(root); check_counted_facts(root); check_description_length(root)
    print("installers"); check_installer_payload(root)
    print("trilingual parity")
    check_trilingual_parity(root, "guide", scope(root)["guides"], "guide")
    check_trilingual_parity(root, "", scope(root)["readmes"], "README")
    print("procedure"); check_step_numbering(root); check_step_pointers(root); run_rails(root)
    print("invariant plug-ins"); timings = run_plugins(root, jobs=args.plugin_jobs or 1)
    check_pipeline_config_keys(root); check_upgrade_notes(root)
    check_step_8_reminder(root)
    print("benchmark"); check_benchmark(root)
    print("loop templates"); check_loop_templates(root)
    print("risk tier"); check_tier_rule(root)
    print("human docs"); check_docs_follow_the_skill(root)
    print("changelog"); check_changelog(root)
    return finish(timings, args, started)


def selftest_usage_error(args):
    """The mistake in the options of --selftest (or the selftest-only options given without it), or None."""
    only_selftest = [f for f, v in (("--serial", args.serial), ("--jobs", args.jobs), ("--match", args.match), ("--stall-s", args.stall_s),
                                    ("--slice", args.slice), ("--work", args.work), ("--claims", args.claims)) if v not in (None, False)]
    if only_selftest and not args.selftest:
        return "%s %s only for --selftest" % (", ".join(only_selftest), "is" if len(only_selftest) == 1 else "are")
    if args.jobs is not None and args.jobs < 1:
        return "--jobs must be 1 or more, got %d" % args.jobs
    if args.jobs is not None and args.serial:
        return "--serial and --jobs say opposite things: pick one"
    if args.jobs is not None and not hasattr(os, "killpg"):
        return "--jobs needs a POSIX system (a worker is a process group); use --serial here"
    if args.stall_s is not None and not args.stall_s > 0:
        return "--stall-s must be more than zero seconds, got %s" % args.stall_s
    if args.match is not None and not args.match:
        return "--match needs some text: an empty one matches every plant, which is no subset"
    if args.selftest and (getattr(args, "plugin_jobs", None) is not None or getattr(args, "plugin_child", None) is not None):
        return "--plugin-jobs and --plugin-child are for a check run, not for --selftest (the selftest has --jobs)"
    return None


def usage_error(args):
    """The usage mistake in the parsed arguments, or None."""
    if args.budget_s is not None and not args.budget_s >= 0:
        return "--budget-s must be zero or more seconds, got %s" % args.budget_s
    jobs, child, only = getattr(args, "plugin_jobs", None), getattr(args, "plugin_child", None), getattr(args, "only", None)
    if jobs is not None and jobs < 1:
        return "--plugin-jobs must be 1 or more, got %d" % jobs
    if jobs is not None and only is not None:
        return "--plugin-jobs and --only: one plug-in has nothing to run beside it, pick one"
    if jobs is not None and jobs >= 2 and not hasattr(os, "killpg"):
        return "--plugin-jobs needs a POSIX system (a child is a process group); leave it out here"
    if child is not None and (only is not None or jobs is not None):
        return "--plugin-child is one child of --plugin-jobs and takes neither --only nor --plugin-jobs"
    return None


def finish(timings, args, started):
    """The timing lines, the count line and the exit code (1 on a failed check or a run over --budget-s)."""
    if args.timing:
        for name, secs in timings:
            print("plug-in %s: %.3fs" % (name, secs))
        print("plug-ins: %.3fs" % sum(s for _n, s in timings))
    print("\n%d checks, %d failed%s" % (checks_run, len(failures), ", %d not run (no local vocabulary)" % len(not_run) if not_run else ""))
    if not_run:
        print("! %d check(s) did not run: nothing here judged retired names (the local list of them is not on this machine); a release is refused without it" % len(not_run))
    took = time.monotonic() - started
    if failures:
        print("failed: " + ", ".join(failures))
        return 1
    if args.budget_s is not None and took > args.budget_s:
        print("over budget: the run took %.3fs, the budget is %.3fs" % (took, args.budget_s))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
