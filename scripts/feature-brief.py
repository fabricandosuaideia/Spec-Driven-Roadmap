#!/usr/bin/env python3
"""Print what one feature's builder needs from the roadmap, and nothing else. Read-only.

Why this exists: an agent that builds a feature pays, on every later turn, for
everything it read on the way in — measured on a real multi-agent build, 75% of
the relative cost was context re-read, and every agent's context only grew. The
roadmap files this skill writes are shared by the whole backlog: on the two real
projects they reach 80-190 KB, and a builder told to "read the roadmap" loads
all of it to use one entry. This prints the one entry plus exactly the lines
that bind it:

  - the feature's own `### <feature>` entry, verbatim;
  - every `## Open Questions` item that names it, or is `cross-cutting` with an
    `affects:` line reaching it (answered ones included — the answer binds);
  - every `## Expected Gray Areas` line that names it;
  - the project's `## Cross-Cutting Decisions` block, whole — those are settled
    for every feature;
  - in multi-section mode, the `## Boundary Contracts` sub-blocks for the
    contracts its `external contract consumed` field names.

    python3 feature-brief.py <feature> [--root <project-root>] [--for specify|plan]
    python3 feature-brief.py --selftest

`--for specify` prints the WHAT of the feature for Spec Kit's `specify` command (the objective, its scope-units, what it
depends on, the answered questions as `## Clarifications`, what is not here, the tests-required clause); `--for plan` prints
what `plan`, `tasks` and `implement` need and `specify` must not see (contracts consumed, the tier, the gate, gray areas).
Both end with a pointer to the constitution. Neither reads a file outside the roadmap, main's `pipeline.json` and `docs/process/lessons.json`.

The whole brief and the `--for plan` slice end with `## Lessons from earlier features (confirmed)`: the project's confirmed, non-stale
lessons, read by the sibling lessons.py from the MAIN branch's commit (never the working tree), at most five. The `--for specify` slice
never carries them: what it prints becomes requirements, and a lesson there could become one nobody can later remove. No store on main
prints nothing; a store that cannot be read prints one visible line and the brief still exits 0; no lessons.py beside this script (an
older install) prints nothing.

Exit codes: 0 printed, 1 --selftest failed, 2 the feature is in no roadmap
(names close to it are listed — a drifted name is a finding, never a guess), or a usage error.
"""

# --- sdrlib bootstrap: byte-identical in every script that imports it, compared by check-consistency.py ---
import os as _os, sys as _sys
_sys.dont_write_bytecode = True
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
try:
    import sdrlib
except Exception as _exc:
    _sys.stderr.write("cannot import sdrlib: %s\n" % _exc)
    _sys.exit(2)
# --- end bootstrap ---

import argparse
import difflib
import importlib.util
import os
import re
import sys
import types

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):  # pragma: no cover - pre-3.7 or a pipe
        pass

NAME = "feature-brief"
HERE = os.path.dirname(os.path.abspath(__file__))
# Builders run this from the installed skill inside their project; importing the
# checker must not leave a __pycache__ there for `git status` to report.
sys.dont_write_bytecode = True
CONTRACT_RE = re.compile(r"`([\w-]+)`\s*(?:→|->)\s*`([\w-]+)`")

# What a risk tier sets downstream — the one place it is written; decompose-phase.md
# Step 6 points here. Two entries per tier: the Spec Kit depth sentence (repeated byte
# for byte in the tier table of references/speckit-cycle.md, which the repository's
# consistency check compares), and the attempts / verifier / reviewer / batching line.
# The attempt ceilings are those of a real project's pipeline (5/4/3), carried
# over as a starting point, not measured as optimal. The cost effect of each depth is
# NOT MEASURED.
TIER_MEANING = {
    "A": ("Spec Kit depth: `specify`, `plan`, `tasks`, `implement`; with a person present add `clarify` before `plan`, `analyze` after `tasks` and `checklist` after `plan`.",
          "an independent verifier (a self-verified report is refused) AND an independent reviewer; a Faults table is required; at most 5 attempts in a pipeline; never batched"),
    "B": ("Spec Kit depth: `specify`, `plan`, `tasks`, `implement`; with a person present add `clarify` before `plan` and `analyze` after `tasks`.",
          "an independent verifier; a Faults table is required; at most 4 attempts in a pipeline; never batched"),
    "C": ("Spec Kit depth: `specify`, `plan`, `tasks`, `implement`.",
          "one independent verifier; at most 3 attempts in a pipeline; may share one gate with up to 2 other independent C features"),
}

# Row f of the spike table: the same sentence is principle 5 of references/constitution-principles.md and the clause of
# references/speckit-cycle.md; the consistency check compares the three byte for byte.
TESTS_REQUIRED = "Tests are required for every acceptance scenario."

CONSTITUTION_PATH = ".specify/memory/constitution.md"
LESSONS_HEADING = "## Lessons from earlier features (confirmed)"
LESSONS_UNREADABLE = "_Lessons from earlier features: none printed, because the store on the main branch cannot be read (%s)._"


def _load_checker():
    """The roadmap parsers live in check-roadmap.py; one parser, not two that drift."""
    spec = importlib.util.spec_from_file_location("check_roadmap", os.path.join(HERE, "check-roadmap.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


CR = _load_checker()


def roadmap_files(root):
    docs = os.path.join(root, "docs")
    single = os.path.join(docs, "ROADMAP.md")
    sections = sorted(p for p in sdrlib.names_matching(docs, "ROADMAP-*.md")
                      if os.path.basename(p) != "ROADMAP-INDEX.md")
    return ([single] if os.path.isfile(single) else []) + sections


def status_path(root):
    index = os.path.join(root, "docs", "ROADMAP-INDEX.md")
    return index if os.path.isfile(index) else os.path.join(root, "docs", "ROADMAP.md")


EXPECTED_FORMAT = (
    "expected roadmap format (references/decompose-phase.md, Step 6 and the `## Open Questions` roll-up):\n"
    "  ### <feature>\n"
    "  - **objective** — <one sentence>\n"
    "  ## Open Questions\n"
    "  - **<feature>** — <question>? status: answered. Answer: <text>\n"
    "  - **<feature>** — <question>? status: open\n"
    "  - <question>? `cross-cutting` status: open affects: <feature>, <feature> (or: affects: all)")
STATUS_RE = re.compile(r"status:\s*(open|answered)(?![\w-])", re.I)   # `status: open-ended` and `status: openly` are no status
ANSWER_RE = re.compile(r"\*{0,2}Answer(?:\s*\([^)]*\))?\s*\*{0,2}\s*:\s*\*{0,2}", re.I)   # `Answer:`, `**Answer:**`, `**Answer (owner, date):**`
STRAY_RE = re.compile(r"status:\s*\w|\*{0,2}Answer(?:\s*\([^)]*\))?\s*\*{0,2}\s*:", re.I)
OPEN_Q_HEADING = re.compile(r"##\s+Open Questions\s*", re.I)
ITEM_START_RE = re.compile(r"^(\s*)[-*+]\s+")
NOT_A_BULLET_RE = re.compile(r"^\s*(?:[0-9]{1,9}[.)]\s|\||>)")
OWNER_RE = re.compile(r"^[-*+]\s+(?:\*\*`?([A-Za-z0-9][\w.-]*)`?\*\*|`([A-Za-z0-9][\w.-]*)`)")


def hidden_mask(text):
    """([True per line that is inside a fenced block (``` or ~~~, the delimiters included) or an HTML comment], (kind, line) of a
    construct that is never closed, or None). Nothing hidden is data: a heading in a comment or a fence is not a heading."""
    mask, fence, comment, opened = [], None, False, None
    for n, line in enumerate(text.splitlines(), 1):
        s = line.lstrip()
        if comment:
            mask.append(True)
            comment = "-->" not in line
            continue
        if fence:
            mask.append(True)
            if re.match(r"^%s{%d,}\s*$" % (re.escape(fence[0]), len(fence)), s):
                fence = None
            continue
        m = re.match(r"^(`{3,}|~{3,})", s)
        if m:
            fence, opened = m.group(1), ("fenced block", n)
            mask.append(True)
            continue
        if s.startswith("<!--"):
            mask.append(True)
            comment = "-->" not in s[4:]
            if comment:
                opened = ("HTML comment", n)
            continue
        mask.append(False)
    return mask, (opened if (fence or comment) else None)


def windows_case(path):
    """The exit-2 message for a roadmap file read by its fixed name whose name on disk is spelled in another case (addendum C.2 (b)):
    native Windows opens `Roadmap.md` when `ROADMAP.md` is asked for, and git holds the other spelling. Reached only where
    sdrlib.exact_name said no, which it never says on POSIX."""
    folder, want = os.path.split(path)
    try:
        on_disk = next((n for n in os.listdir(folder) if n.lower() == want.lower()), want)
    except OSError:
        on_disk = want
    return "windows-case: %s is not spelled %s; Windows matches names regardless of case and git does not: rename it with git mv" % (
        os.path.join(folder, on_disk), want)


def read_roadmap(path):
    """(raw text, text with every hidden line blanked). A file that is not UTF-8 or never closes a fence or a comment is exit 2."""
    if os.path.lexists(path) and not sdrlib.exact_name(path):  # addendum C.2 (b): exit 2 windows-case, never read
        raise sdrlib.Cannot(windows_case(path))
    try:
        with open(path, encoding="utf-8") as fh:
            raw = fh.read()
    except UnicodeDecodeError as exc:
        raise sdrlib.Cannot("%s is not UTF-8 text (%s): the roadmap is read as UTF-8 and nothing was guessed" % (path, exc.reason))
    except OSError as exc:
        raise sdrlib.Cannot("cannot read %s: %s" % (path, exc.strerror or exc))
    return raw, visible_text(raw, path)


def visible_text(raw, label):
    """The text with every hidden line blanked. A fence or a comment that is never closed is exit 2 (`label` names the file)."""
    mask, opened = hidden_mask(raw)
    if opened:
        raise sdrlib.Cannot("%s: the %s opened at line %d is never closed, so the rest of the file would be hidden" % (label, opened[0], opened[1]))
    return "\n".join("" if h else ln for h, ln in zip(mask, raw.splitlines()))


def raw_entry(text, name):
    """The `### <name>` section verbatim, fences kept, to the next heading of level 1-3 (a heading inside a fence or a comment is none)."""
    lines = text.splitlines()
    mask, _open = hidden_mask(text)
    out, inside = [], False
    for line, hid in zip(lines, mask):
        m = None if hid else re.match(r"^###\s+`?([A-Za-z0-9][\w.-]*)`?\s*$", line)
        if m and m.group(1) == name:
            inside = True
            out.append(line)
            continue
        if inside and not hid and re.match(r"^#{1,3}\s", line):
            break
        if inside:
            out.append(line)
    return "\n".join(out).rstrip()


def raw_block(text, heading, keep_hidden=True):
    """A `## Heading` body verbatim, to the next `#`/`##` heading; hidden lines (fences, comments) are kept unless `keep_hidden` is False."""
    lines = text.splitlines()
    mask, _open = hidden_mask(text)
    out, inside = [], False
    for line, hid in zip(lines, mask):
        if not hid and line.rstrip().lower() == heading.lower():
            inside = True
            continue
        if inside and not hid and re.match(r"^#{1,2}\s", line):
            break
        if inside and (keep_hidden or not hid):
            out.append(line)
    return "\n".join(out).strip() if inside else None


def names_feature(item, name):
    """True when `item` names the feature: the slug as a whole word, not inside a longer slug (`app` is not in `app-list`, `app.v2` or `v1.app`), case aside."""
    return re.search(r"(?<![\w-])(?<!\w\.)%s(?![\w-])(?!\.\w)" % re.escape(name), item, re.I) is not None


def status_of(item):
    """`open`, `answered`, or None for an item whose status is not read exactly."""
    m = STATUS_RE.search(item)
    return m.group(1).lower() if m else None


def owner_of(item):
    """The feature an `## Open Questions` item opens with (`**slug**` or `` `slug` ``), or None."""
    m = OWNER_RE.match(item.strip())
    return (m.group(1) or m.group(2)) if m else None


def affects_of(item):
    m = re.search(r"affects:\s*(.*)", item, re.I)
    return m.group(1) if m else None


def misspelt_affects(item, name):
    """The word of a `cross-cutting` item's `affects:` line that is this feature's name spelled another way (`app_tag`, `app tag`, `AppTag`
    for `app-tag`: the letters and digits agree, the separators do not), or None. Such an item reaches nobody, and the feature would
    never be told: the caller refuses instead of dropping it."""
    val = affects_of(item)
    if val is None or "cross-cutting" not in item.lower():
        return None
    squash = lambda t: re.sub(r"[^a-z0-9]", "", t.lower())
    segments = re.split(r"[,;/]|\band\b", val)
    cands = list(segments)
    for seg in segments:  # a name of several words (`App Tag`) is a segment, a name before prose is a word or a run of words (`calc add status: open`)
        words = [w.strip(" .`*_()[]") for w in seg.split()]
        for n in range(1, min(len(words), 6) + 1):
            cands += [" ".join(words[i:i + n]) for i in range(len(words) - n + 1)]
    for word in cands:
        word = word.strip(" .`*_()[]")
        if word and squash(word) == squash(name) and not names_feature(word, name):
            return word
    return None


def reaches(item, name):
    """An item whose `affects:` line reaches this feature (`cross-cutting` with no `affects:` line reaches every feature: the seed reference, Step 6)."""
    cross = "cross-cutting" in item.lower()
    val = affects_of(item)
    if val is None:
        return cross  # a roll-up entry with no affects: line is treated as `all`
    return (cross and bool(re.match(r"\W*all\b", val, re.I))) or names_feature(val, name)


def contract_blocks(index_text, consumed):
    """Boundary-contract sub-blocks whose heading carries a producer→consumer pair named in `consumed`."""
    pairs = set(CONTRACT_RE.findall(consumed or ""))
    if not pairs:
        return []
    body = raw_block(index_text, "## Boundary Contracts") or ""
    out, cur = [], None
    for line in body.splitlines() + ["### end"]:
        if line.startswith("### "):
            if cur and any(p in cur[0] and c in cur[0] for p, c in pairs):
                out.append("\n".join(cur).rstrip())
            cur = [line]
        elif cur is not None:
            cur.append(line)
    return out


def locate(root, name):
    """((path, raw text, visible text) of the roadmap file that holds the entry or None, close names). The same slug twice,
    in one file or in two, is exit 2 naming both: the first one is never taken."""
    homes, known = [], []
    for path in roadmap_files(root):
        raw, vis = read_roadmap(path)
        names = [n for n, _f, _b in CR.parse_features(vis)]
        known += names
        homes += [(path, raw, vis)] * names.count(name)
    if len(homes) > 1:
        where = sorted(set(sdrlib.rel_shown(h[0], root) for h in homes))
        raise sdrlib.Cannot("`%s` has %d `### %s` entries (%s): a feature name must be unique across the roadmap; nothing was printed"
                            % (name, len(homes), name, ", ".join(where) if len(where) > 1 else "all in " + where[0]))
    if homes:
        return homes[0], []
    return None, difflib.get_close_matches(name, known, n=5, cutoff=0.5)


def tier_of(fields):
    """(tier, origin sentence): the stated tier unless it is below its floor."""
    floor, why = CR.derive_tier(fields)
    got, _raised = CR.stated_tier(fields)
    tier = got if got and CR.TIER_RANK[got] >= CR.TIER_RANK[floor] else floor
    if got is None:
        origin = "derived: %s (the entry states none)" % why
    elif tier == got:
        origin = "stated in the entry (floor %s: %s)" % (floor, why)
    else:
        origin = "the entry states %s, below its floor — the floor wins: %s" % (got, why)
    return tier, origin


def tier_in_texts(texts, name):
    """(tier, origin) of the entry `### <name>` among the roadmap texts [(path, raw text)] of ONE source, or (None, None) when none of them names it.
    The same parser and the same rule as the brief (hidden_mask, check-roadmap's parse_features, tier_of): the completion gate reads the tier through
    this, from main's committed roadmap and from the checkout's. A text that never closes a fence or a comment, and the same slug twice, in one text or in
    two, is sdrlib.Cannot, as `locate` says it."""
    homes = []
    for path, raw in texts:
        vis = visible_text(raw, path)
        homes += [(path, f) for n, f, _b in CR.parse_features(vis) if n == name]
    if homes[1:]:
        where = sorted(set(h[0] for h in homes))
        raise sdrlib.Cannot("`%s` has %d `### %s` entries (%s): a feature name must be unique across the roadmap"
                            % (name, len(homes), name, ", ".join(where) if len(where) > 1 else "all in " + where[0]))
    if not homes:
        return None, None
    path, fields = homes[0]
    tier, origin = tier_of(fields)
    return tier, "%s: %s" % (path, origin)


def ledger_text(root):
    sp = status_path(root)
    if not os.path.isfile(sp):
        return sp, None, ""
    status_text, _vis = read_roadmap(sp)
    return sp, raw_block(status_text, "## Cross-Cutting Decisions"), status_text


def lessons_block(root, name):
    """The lesson lines a brief ends with: [] when lessons.py is not beside this script, when `root` is not a git repository (the
    store is read from the main branch's commit), when main holds no store or nothing is printable; the heading and the block
    otherwise; ONE visible line when the store cannot be read (the brief still exits 0)."""
    if not os.path.isfile(os.path.join(HERE, "lessons.py")) or sdrlib.gitq(root, "rev-parse", "--git-dir") is None:
        return []
    try:
        lessons = sdrlib.load_sibling("lessons.py", "lessons")
        lines = lessons.block_lines(lessons.read_main(root), name)
    except (sdrlib.SdrExit, ValueError) as exc:  # ValueError: a day label that is no day (an impossible SDR_TODAY such as 2031-02-30)
        return ["", LESSONS_UNREADABLE % re.sub(r"\s+", " ", getattr(exc, "message", None) or str(exc)).strip()[:300]]
    return ["", LESSONS_HEADING, ""] + lines if lines else []


def constitution_lines():
    """The pointer only: the file is not read here."""
    return ["", "## Constitution", "",
            "Obey `%s`: its managed region holds the decisions the roadmap settled and the principles every plan is checked against." % CONSTITUTION_PATH]


def entry_text(fields, *names):
    """The value of a field the entry carries, verbatim; None when it has none (the caller says so)."""
    v = CR.field(fields, *names)
    v = v.lstrip("* \t") if v is not None else None  # `**objective:** text` leaves its closing `**` on the value
    return v if v is not None and v.strip() else None


def open_questions(text, path):
    """([item], [problem]) of EVERY `## Open Questions` section of a roadmap file. A heading that holds the words "open questions" without being exactly that
    heading (`## Open Questions (roll-up)`, `### Open Questions`, `## 5. Open Questions`, a trailing `##` or `:`) is a problem, never a section that is
    skipped. An item is a bullet (any of `-*+`, any indent) with its wrapped lines and its nested bullets folded in; a line under the block that is not part of
    one (a numbered line, a table row, a quote, a paragraph) and carries `status:` or `Answer:` is a problem, never dropped."""
    lines = text.splitlines()
    mask, _open = hidden_mask(text)
    items, problems, inside, cur, base = [], [], False, None, 0
    for n, (line, hid) in enumerate(zip(lines, mask), 1):
        if hid:
            continue
        if n < len(lines) and not mask[n] and re.match(r"^\s{0,3}(?:=+|-+)\s*$", lines[n]) and "open questions" in line.lower() and line.strip() and not ITEM_START_RE.match(line) and not line.lstrip().startswith("#"):
            problems.append("%s line %d: `%s` is a Setext heading (underlined with `=` or `-`) holding the words `open questions`; only `## Open Questions` is read, so none of its items would be" % (path, n, line.strip()[:80]))
        if inside and ("<!--" in line or "-->" in line):
            problems.append("%s line %d: an HTML comment inside `## Open Questions` that does not start its own line: what it hides is ambiguous (an answer in it would read as the question's text); put it on a line of its own or remove it: %s" % (path, n, line.strip()[:100]))
        head = re.match(r"^(#{1,6})\s+(.*)$", line)
        if head:
            exact = bool(OPEN_Q_HEADING.fullmatch(line.rstrip()))
            if exact:
                inside, cur = True, None
                continue
            if "open questions" in head.group(2).lower():
                problems.append("%s line %d: `%s` holds the words `open questions` but is not exactly `## Open Questions`, so none of its items would be read" % (path, n, line.strip()[:80]))
            if len(head.group(1)) <= 2:
                inside, cur = False, None
            continue
        if not inside:
            continue
        if not line.strip():
            cur = None
            continue
        m = ITEM_START_RE.match(line)
        if m and (cur is None or len(m.group(1)) <= base):
            cur, base = [line.strip()], len(m.group(1))
            items.append(cur)
        elif m:
            cur.append(line.strip()[1:].strip())  # a nested bullet belongs to the item above it
        elif cur is not None and not NOT_A_BULLET_RE.match(line):
            cur.append(line.strip())
        else:
            cur = None
            if STRAY_RE.search(line):
                problems.append("%s line %d: a line of `## Open Questions` carries `status:` or `Answer:` but is not a `-`, `*` or `+` bullet, so it would be dropped: %s" % (path, n, line.strip()[:100]))
    return [" ".join(i) for i in items], problems


def question_items(text, name, path="the roadmap"):
    """The `## Open Questions` bullets of this roadmap file that belong to the feature: it OPENS the item (`**name**`), its `affects:` line
    names it, or the item is `cross-cutting` and reaches it. An item that merely mentions the name belongs to its own owner. Nothing
    relevant is ever dropped quietly: an item of the feature with no `status: open|answered` (a misspelt or cut word, a bare `Answer:`),
    and an item with no owner that names the feature in its text, are exit 2 with the expected format."""
    items, problems = open_questions(text, path)
    mine = []
    for i in items:
        owner = owner_of(i)
        if (owner is not None and owner.lower() == name.lower()) or reaches(i, name):
            mine.append(i)
            states = set(m.lower() for m in STATUS_RE.findall(i))
            if not states:
                problems.append("%s: an `## Open Questions` item of `%s` has no `status: open` or `status: answered` (a misspelt or cut word reads as no status): %s"
                                % (path, name, i[:120]))
            elif len(states) > 1:
                problems.append("%s: an `## Open Questions` item of `%s` says both `status: open` and `status: answered`; split it into two items: %s" % (path, name, i[:120]))
            elif states == {"answered"} and not answer_text(i):
                problems.append("%s: an answered `## Open Questions` item of `%s` has no answer text (write `Answer: <text>` or `**Answer (<who>, <date>):** <text>` in the item, wrapped or nested lines included): %s"
                                % (path, name, i[:120]))
        elif misspelt_affects(i, name):
            problems.append("%s: an `## Open Questions` item says `affects: %s`, which is not the feature `%s` spelled exactly (names are matched letter for letter, `-` included), so the feature would never be told: %s"
                            % (path, misspelt_affects(i, name), name, i[:120]))
        elif owner is None and affects_of(i) is None and not re.match(r"^[-*+]\s+none\b", i, re.I) and names_feature(i, name):
            problems.append("%s: an `## Open Questions` item names `%s` but neither opens with `**%s**` nor carries an `affects:` line, so it is nobody's: %s"
                            % (path, name, name, i[:120]))
    if problems:
        raise sdrlib.Cannot("\n".join(problems) + "\n" + EXPECTED_FORMAT)
    return mine


def answer_text(item):
    """The text after the item's answer marker (`Answer:`, `**Answer:**`, `**Answer (owner, date):**`), or None when there is none."""
    m = ANSWER_RE.search(item)
    return (item[m.end():].strip() or None) if m else None


def qa_line(item):
    """`- Q: <question> → A: <answer>` for an ANSWERED item, None for any other. An answered item with no `Answer:` text is
    printed verbatim with a note: nothing is invented."""
    if status_of(item) != "answered":
        return None
    body = re.sub(r"^[-*+]\s+", "", item.strip())
    m = ANSWER_RE.search(body)
    if not m or not body[m.end():].strip():
        return "- Q: %s (no answer text found)" % body
    q = body[:m.start()]
    q = re.sub(r"^(?:\*\*`?[^*]+`?\*\*|`[^`]+`)\s*[·—–-]*\s*", "", q.strip())
    q = re.sub(r"[(\[]?\s*status:\s*answered\s*[)\]]?[\s.·—–-]*", " ", q, flags=re.I)
    return "- Q: %s → A: %s" % (re.sub(r"\s+", " ", q).strip(), body[m.end():].strip())


def coverage_rows(texts, units, name):
    """([rows that name one of the feature's scope-units], [`deferred to` rows blocked on the feature])."""
    own, blocked = [], []
    for text in texts:
        body = raw_block(text, "## Coverage", keep_hidden=False) or ""
        for line in body.splitlines():
            s = line.strip()
            if not s or re.match(r"^\|?[\s:|-]+\|?$", s) or s.lower().startswith("uncovered:"):
                continue
            if re.search(r"deferred to", s, re.I) and names_feature(s, name):
                blocked.append(s)
            elif any(names_feature(s, u) for u in units):
                own.append(s)
    return own, blocked


def unit_ids(value):
    """The scope-unit ids a `scope-units covered` value lists: the first word of each comma-separated part, backticks off."""
    if value is None or CR.reads_as_none(value):
        return []
    out = []
    for part in re.split(r"[,;]", value):
        w = part.strip().strip("`").split()
        if w:
            out.append(w[0].strip("`()."))
    return [u for u in out if u]


def specify_brief(root, name, path, text, fields):
    parts = ["# Specify input: `%s`" % name,
             "_From `%s`, printed by feature-brief.py --for specify. It is the WHAT of the feature only: no contract, no size, no "
             "task estimate, no implementation. The roadmap file stays the source of truth._" % sdrlib.rel_shown(path, root), ""]
    missing = "(the entry carries no such field)"
    parts += ["## Objective", "", entry_text(fields, "objective") or missing, ""]
    units = entry_text(fields, "scope-unit")
    parts += ["## Scope-units covered", "", units or missing, ""]
    parts += ["## Depends on (features already built)", "", entry_text(fields, "depends") or missing, ""]
    qa = [qa_line(i) for i in question_items(text, name, sdrlib.rel_shown(path, root))]
    qa = [q for q in qa if q]
    parts += ["## Clarifications", "", "### Session %s" % sdrlib.today(), ""] + (qa or ["(no answered question for this feature)"]) + [""]
    _sp, _led, index_text = ledger_text(root)
    own, blocked = coverage_rows([text] + ([index_text] if index_text and index_text != text else []), unit_ids(units), name)
    parts += ["## Coverage rows of its scope-units", ""] + (own or ["None found."]) + [""]
    parts += ["## Not here (deferred, blocked on this feature)", ""] + (blocked or ["None found."]) + [""]
    parts += ["## Tests", "", TESTS_REQUIRED]
    parts += constitution_lines()
    return "\n".join(parts).rstrip() + "\n"


def plan_brief(root, name, path, text, fields):
    rel = sdrlib.rel_shown(path, root)
    parts = ["# Plan input: `%s`" % name,
             "_From `%s`, printed by feature-brief.py --for plan. What `plan`, `tasks` and `implement` need and `specify` must not "
             "see; the roadmap file stays the source of truth._" % rel, ""]
    tier, origin = tier_of(fields)
    parts += ["## Risk tier: %s" % tier, "", "_%s._" % origin, ""] + ["- %s" % line for line in TIER_MEANING[tier]] + [""]
    sp, ledger, status_text = ledger_text(root)
    consumed = CR.field(fields, "external contract")
    parts += ["## Contracts it consumes", ""]
    if consumed is None or CR.reads_as_none(consumed):
        parts += ["None (the entry consumes no external contract)."]
    elif sp.endswith("ROADMAP-INDEX.md"):
        parts += ["Entry says: %s" % consumed, ""] + (contract_blocks(status_text, consumed) or [
            "None matched `%s` — open `## Boundary Contracts` in %s." % (consumed, sdrlib.rel_shown(sp, root))])
    else:
        parts += ["Entry says: %s" % consumed, "", "(no ROADMAP-INDEX.md: the contract text is in the roadmap file)"]
    cfg = sdrlib.config(root)
    parts += ["", "## Gate", ""]
    parts += ["- gate: `%s`" % cfg["gate"] if cfg.get("gate") else "- gate: not set (no docs/process/pipeline.json on the main branch, or it has no `gate`)"]
    parts += ["- testHint: %s" % cfg["testHint"] if cfg.get("testHint") else "- testHint: none"]
    ga = [i for i in CR.bullets(raw_block(text, "## Expected Gray Areas", keep_hidden=False) or "") if names_feature(i, name)]
    parts += ["", "## Expected gray areas naming it (decide them with the code in front of you)", ""] + (ga or ["None."])
    still = [i for i in question_items(text, name, rel) if status_of(i) == "open"]
    parts += ["", "## Open questions still open naming it (informational: there should be none by now)", ""] + (still or ["None."])
    parts += ["", "## Cross-Cutting Decisions (settled for every feature — obey, never re-decide)", ""]
    parts += [ledger if ledger else "None — this roadmap has no such block."]
    parts += lessons_block(root, name)
    parts += constitution_lines()
    return "\n".join(parts).rstrip() + "\n"


def brief(root, name, mode=None):
    """(text, path), or (None, close names). `mode` is None (the whole brief), `specify` or `plan`."""
    home, close = locate(root, name)
    if home is None:
        return None, close
    path, text, vis = home
    fields = next(f for n, f, _b in CR.parse_features(vis) if n == name)
    if entry_text(fields, "objective") is None:
        raise sdrlib.Cannot("`%s` in %s has no readable objective (no `- **objective** — <one sentence>` line, or it is empty): the brief would carry nothing to build from\n%s"
                            % (name, sdrlib.rel_shown(path, root), EXPECTED_FORMAT))
    if mode == "specify":
        return specify_brief(root, name, path, text, fields), path
    if mode == "plan":
        return plan_brief(root, name, path, text, fields), path
    rel = lambda p: sdrlib.rel_shown(p, root)
    parts = ["# Brief: `%s`" % name,
             "_From `%s`, printed by feature-brief.py. It is the roadmap's own text, cut to this "
             "feature; the roadmap file stays the source of truth._" % rel(path),
             "", raw_entry(text, name)]
    tier, origin = tier_of(fields)
    parts += ["", "## Risk tier: %s" % tier, "", "_%s._" % origin, ""]
    parts += ["- %s" % line for line in TIER_MEANING[tier]]

    oq = question_items(text, name, rel(path))
    parts += ["", "## Open questions naming it", ""] + (oq or ["None."])

    ga = [i for i in CR.bullets(raw_block(text, "## Expected Gray Areas", keep_hidden=False) or "") if names_feature(i, name)]
    parts += ["", "## Expected gray areas naming it", ""] + (ga or ["None."])

    sp, ledger, status_text = ledger_text(root)
    if os.path.isfile(sp):
        consumed = CR.field(fields, "external contract")
        if sp.endswith("ROADMAP-INDEX.md") and consumed and not CR.reads_as_none(consumed):
            blocks = contract_blocks(status_text, consumed)
            parts += ["", "## Boundary contracts it consumes (from `%s`)" % rel(sp), ""]
            parts += blocks or ["None matched `%s` — open `## Boundary Contracts` in %s."
                                % (consumed, rel(sp))]
    parts += ["", "## Cross-Cutting Decisions (settled for every feature — obey, never re-decide)", ""]
    parts += [ledger if ledger else "None — this roadmap has no such block."]
    parts += lessons_block(root, name)
    return "\n".join(parts).rstrip() + "\n", path

def print_result(out, for_, feature):
    """The brief on stdout, then the summary line: last on stdout for the whole brief, on stderr for a slice."""
    sys.stdout.write(out)
    line = "%s: printed %s for `%s`" % (NAME, "the %s slice" % for_ if for_ else "the brief", feature)
    if for_:
        # a slice is pasted whole as the Description of a Spec Kit command: its stdout is the slice and nothing else, so the summary
        # line goes to stderr (a deliberate exception to INTERFACES section 0's "last line of stdout", reported to the manager)
        sys.stderr.write(line + "\n")
    else:
        print(line)


def report_cannot(exc, feature, for_):
    """Exit 2: the diagnostic (and the expected format) goes to stderr ONLY; stdout keeps nothing but the one summary line (stderr for a slice: its stdout is pasted)."""
    sys.stderr.write(exc.message + "\n")
    line = "%s: cannot brief `%s` (the reason is above)" % (NAME, feature)
    sys.stderr.write(line + "\n") if for_ else print(line)
    return exc.code


SELFTEST_FILE = os.path.abspath(__file__)
MARKER = "#@@" + "SELFTEST" + "@@"

#@@SELFTEST@@
GOOD_CONFIG = '{"gate": "python -m pytest -q", "testHint": "Run it from the project root."}\n'
DEPTH_A = "Spec Kit depth: `specify`, `plan`, `tasks`, `implement`; with a person present add `clarify` before `plan`, `analyze` after `tasks` and `checklist` after `plan`."
DEPTH_B = "Spec Kit depth: `specify`, `plan`, `tasks`, `implement`; with a person present add `clarify` before `plan` and `analyze` after `tasks`."
DEPTH_C = "Spec Kit depth: `specify`, `plan`, `tasks`, `implement`."
CONSTITUTION_SENTENCE = "Obey `.specify/memory/constitution.md`: its managed region holds the decisions the roadmap settled and the principles every plan is checked against."
ATT_A = "an independent verifier (a self-verified report is refused) AND an independent reviewer; a Faults table is required; at most 5 attempts in a pipeline; never batched"
ATT_B = "an independent verifier; a Faults table is required; at most 4 attempts in a pipeline; never batched"
ATT_C = "one independent verifier; at most 3 attempts in a pipeline; may share one gate with up to 2 other independent C features"

# The roadmap formats the brief must refuse to misread: (label, roadmap text, feature, exit code, what the message must carry).
HEAD = "# R\n\n## Open Questions\n\n"
ENTRY = "\n## Execution Order\n\n### app-tag\n\n- **objective** — attach tags.\n"
BAD_FORMATS = (
    ("misspelt status", HEAD + "- **app-tag** — Max tags? status: answerd. Answer: 20.\n" + ENTRY, 2, ("status: answerd", "expected roadmap format")),
    ("bare answer", HEAD + "- **app-tag** — Max tags? Answer: 20.\n" + ENTRY, 2, ("Max tags", "status: open")),
    ("cut status", HEAD + "- **app-tag** — Max tags? status: answ\n" + ENTRY, 2, ("status: answ", "expected roadmap format")),
    ("no owner", HEAD + "- Max tags for app-tag? status: answered. Answer: 20.\n" + ENTRY, 2, ("app-tag", "nobody's", "expected roadmap format")),
    ("no objective", HEAD + "\n## Execution Order\n\n### app-tag\n\n- **size** — Small\n", 2, ("`app-tag`", "no readable objective", "expected roadmap format")),
    ("empty objective", HEAD + "\n## Execution Order\n\n### app-tag\n\n- **objective** —\n- **size** — Small\n", 2, ("no readable objective",)),
    ("answered no answer", HEAD + "- **app-tag** — Max tags? status: answered.\n" + ENTRY, 2, ("has no answer text", "Answer (<who>, <date>)")),
    ("answered empty answer", HEAD + "- **app-tag** — Max tags? status: answered. Answer:\n" + ENTRY, 2, ("has no answer text",)),
    ("answer after a blank line", HEAD + "- **app-tag** — Max tags? status: answered.\n\n  Answer: 20.\n" + ENTRY, 2, ("has no answer text",)),
    ("answer in a fence", HEAD + "- **app-tag** — Max tags? status: answered.\n  ```\n  Answer: 20.\n  ```\n" + ENTRY, 2, ("has no answer text",)),
    ("heading with a suffix", "# R\n\n## Open Questions (roll-up)\n\n- **app-tag** — Max tags? status: answered. Answer: 20.\n" + ENTRY, 2, ("is not exactly `## Open Questions`",)),
    ("heading one level deeper", "# R\n\n### Open Questions\n\n- **app-tag** — Max tags? status: answered. Answer: 20.\n" + ENTRY, 2, ("is not exactly",)),
    ("heading with a colon", "# R\n\n## Open Questions:\n\n- **app-tag** — Max tags? status: answered. Answer: 20.\n" + ENTRY, 2, ("is not exactly",)),
    ("heading with a number", "# R\n\n## 5. Open Questions\n\n- **app-tag** — Max tags? status: answered. Answer: 20.\n" + ENTRY, 2, ("is not exactly",)),
    ("setext heading with dashes", "# R\n\nOpen Questions\n---------------\n\n- **app-tag** — Max tags? status: answered. Answer: 20.\n" + ENTRY, 2, ("Setext heading",)),
    ("setext heading with equals", "# R\n\nOpen Questions\n===\n\n- **app-tag** — Max tags? status: answered. Answer: 20.\n" + ENTRY, 2, ("Setext heading",)),
    ("answer inside an inline comment", HEAD + "- **app-tag** — Max tags? status: answered. <!-- Answer: 20. -->\n" + ENTRY, 2, ("HTML comment inside `## Open Questions`",)),
    ("inline comment closed on a later line", HEAD + "- **app-tag** — Max tags? status: answered. <!-- hidden\nAnswer: 20. -->\n" + ENTRY, 2, ("HTML comment inside `## Open Questions`",)),
    ("misspelt affects word", HEAD + "- Which limit? `cross-cutting` status: open affects: app_tag\n" + ENTRY, 2, ("`affects: app_tag`", "spelled exactly")),
    ("misspelt affects words before prose", HEAD + "- Which limit? `cross-cutting` affects: app tag status: open\n" + ENTRY, 2, ("`affects: app tag`", "spelled exactly")),
    ("misspelt affects among several", HEAD + "- Which limit? `cross-cutting` status: open affects: app-list, App Tag\n" + ENTRY, 2, ("spelled exactly",)),
    ("heading with a closing hash", "# R\n\n## Open Questions ##\n\n- **app-tag** — Max tags? status: answered. Answer: 20.\n" + ENTRY, 2, ("is not exactly",)),
    ("numbered item", HEAD + "1. **app-tag** — Max tags? status: answered. Answer: 20.\n" + ENTRY, 2, ("not a `-`, `*` or `+` bullet",)),
    ("numbered item with a paren", HEAD + "1) **app-tag** — Max tags? status: answered. Answer: 20.\n" + ENTRY, 2, ("not a `-`, `*` or `+` bullet",)),
    ("table row item", HEAD + "| **app-tag** | Max tags? status: answered. Answer: 20. |\n" + ENTRY, 2, ("not a `-`, `*` or `+` bullet",)),
    ("quoted item", HEAD + "> **app-tag** — Max tags? status: answered. Answer: 20.\n" + ENTRY, 2, ("not a `-`, `*` or `+` bullet",)),
    ("paragraph item", HEAD + "**app-tag** — Max tags? status: answered. Answer: 9.\n" + ENTRY, 2, ("not a `-`, `*` or `+` bullet",)),
    ("two statuses", HEAD + "- **app-tag** — Max tags? status: open. later status: answered. Answer: 9.\n" + ENTRY, 2, ("both `status: open` and `status: answered`",)),
    ("answered then reopened", HEAD + "- **app-tag** — Max tags? status: answered. Answer: 9. reopened status: open.\n" + ENTRY, 2, ("both `status: open`",)),
    ("open-ended is no status", HEAD + "- **app-tag** — Max tags? status: open-ended\n" + ENTRY, 2, ("has no `status: open`",)),
    ("openly is no status", HEAD + "- **app-tag** — Max tags? status: openly\n" + ENTRY, 2, ("has no `status: open`",)),
    ("second section with a bad item", HEAD + "- **app-tag** — Max tags? status: open\n\n## Notes\n\ntext\n\n## Open Questions\n\n- **app-tag** — Other? status: answered.\n" + ENTRY, 2, ("has no answer text",)),
    ("unterminated fence", HEAD + ENTRY + "\n```\n### app-x\n", 2, ("never closed",)),
    ("unterminated comment", HEAD + ENTRY + "\n<!--\n", 2, ("never closed",)),
)

# Each plant edits this file's text ABOVE the marker (the old text must occur exactly once there) and names the check that must
# then fail: a check that stays green on its plant guards nothing.
PLANTS = (
    ("G-PD-48", "`--for specify` prints the contract and the size (HOW leaks)",
     'parts += ["## Tests", "", TESTS_REQUIRED]\n',
     'parts += ["## Tests", "", TESTS_REQUIRED, "", "size: %s" % CR.field(fields, "size"), "external contract consumed: %s" % CR.field(fields, "external contract")]\n',
     "--for specify excludes the contract and the size"),
    ("G-PD-59", "an unanswered question is printed as answered",
     '    if status_of(item) != "answered":\n        return None\n',
     '    if False:\n        return None\n',
     "an unanswered question is not printed as answered"),
    ("G-PD-59b", "the owner prefix stays in the question",
     'q = re.sub(r"^(?:\\*\\*`?[^*]+`?\\*\\*|`[^`]+`)\\s*[·—–-]*\\s*", "", q.strip())',
     'q = q.strip()',
     "an answered question whose owner prefix and status word are cut prints as question and answer"),
    ("G-PD-84", "the tests-required clause is changed",
     'TESTS_REQUIRED = "Tests are required for every acceptance scenario."',
     'TESTS_REQUIRED = "Tests are optional."',
     "--for specify includes the tests-required clause"),
    ("G-PD-85", "a deferred row blocked on the feature is not printed",
     'if re.search(r"deferred to", s, re.I) and names_feature(s, name):',
     'if False:',
     "a deferred row blocked on the feature is printed under not here"),
    ("G-PD-86", "`--for plan` drops the gate",
     "cfg = sdrlib.config(root)\n",
     "cfg = {}\n",
     "--for plan includes the contract, the gate and the test hint"),
    ("G-PD-87", "a tier depth sentence differs by one word",
     "add `clarify` before `plan` and `analyze` after `tasks`.\",\n",
     "add `clarify` before `plan` and `analyse` after `tasks`.\",\n",
     "the three tier depth sentences are exact"),
    ("G-PD-88", "`--for specify` prints the answered question of another feature",
     "        if (owner is not None and owner.lower() == name.lower()) or reaches(i, name):\n",
     "        if True:\n",
     "`--for specify` carries only this feature's questions"),
    ("G-PD-89", "an item of another feature that mentions this one is taken for this one's (whole-text match)",
     "        if (owner is not None and owner.lower() == name.lower()) or reaches(i, name):\n",
     "        if names_feature(i, name) or reaches(i, name):\n",
     "another feature's answered question that mentions this feature is not in its slice"),
    ("G-PD-90", "an item whose status is misspelt, cut or missing is dropped quietly",
     "            if not states:\n",
     "            if False:\n",
     "the malformed roadmap `misspelt status` is exit 2 naming it and quoting the format: no brief, no traceback"),
    ("G-PD-91", "the first of two entries with one slug is taken",
     "    if len(homes) > 1:\n",
     "    if False:\n",
     "one slug in two roadmap files is exit 2 naming both"),
    ("G-PD-92", "a feature heading inside an HTML comment is accepted",
     '        if s.startswith("<!--"):\n',
     '        if False:\n',
     "a heading in an HTML comment or a ~~~ fence is not a feature"),
    ("G-PD-93", "a ~~~ fence is not honoured",
     'm = re.match(r"^(`{3,}|~{3,})", s)',
     'm = re.match(r"^(`{3,})", s)',
     "a heading in an HTML comment or a ~~~ fence is not a feature"),
    ("G-PD-94", "a roadmap that is not UTF-8 ends in a traceback",
     "    except UnicodeDecodeError as exc:\n",
     "    except ZeroDivisionError as exc:\n",
     "a roadmap that is not UTF-8 is exit 2 with a message and no traceback"),
    ("G-PD-95", "the summary line stays on stdout after a slice",
     "    if for_:\n        # a slice is pasted",
     "    if False:\n        # a slice is pasted",
     "a slice's stdout is the slice and nothing else: the summary is on stderr"),
    ("G-PD-96", "an entry with no objective is printed with a placeholder",
     "    if entry_text(fields, \"objective\") is None:\n",
     "    if False:\n",
     "the malformed roadmap `no objective` is exit 2 naming it and quoting the format: no brief, no traceback"),
    ("G-PD-159", "status open-ended or openly is read as a status", 'STATUS_RE = re.compile(r"status:\\s*(open|answered)(?![\\w-])", re.I)', 'STATUS_RE = re.compile(r"status:\\s*(open|answered)", re.I)', "the malformed roadmap `openly is no status` is exit 2 naming it and quoting the format: no brief, no traceback"),
    ("G-PD-160", "an item with an affects line is nobody's", "elif owner is None and affects_of(i) is None and", "elif owner is None and", "the valid roadmap `cross-cutting with an affects line` is read and exits 0"),
    ("G-PD-161", "a none line is nobody's", 'not re.match(r"^[-*+]\\s+none\\b", i, re.I) and ', "", "the valid roadmap `a none line that names the feature` is read and exits 0"),
    ("G-PD-162", "a dotted slug is the feature", '(?<![\\w-])(?<!\\w\\.)%s(?![\\w-])(?!\\.\\w)', '(?<![\\w-])(?<!\\w\\.)%s(?![\\w-])', "the valid roadmap `an affects line naming a dotted slug` is read and exits 0"),
    ("G-PD-163", "a prefixed dotted slug is the feature", '(?<![\\w-])(?<!\\w\\.)%s(?![\\w-])(?!\\.\\w)', '(?<![\\w-])%s(?![\\w-])(?!\\.\\w)', "the valid roadmap `an affects line naming a dotted prefix` is read and exits 0"),
    ("G-PD-164", "an owner in another case is dropped", "(owner is not None and owner.lower() == name.lower())", "(owner == name)", "the valid roadmap `owner in another case` is read and exits 0"),
    ("G-PD-166", "a blank line does not end an item", "        if not line.strip():\n            cur = None\n            continue\n", "        if not line.strip():\n            continue\n", "the malformed roadmap `answer after a blank line` is exit 2 naming it and quoting the format: no brief, no traceback"),
    ("G-PD-167", "a stray line under the block is dropped", "            if STRAY_RE.search(line):\n", "            if False:\n", "the malformed roadmap `paragraph item` is exit 2 naming it and quoting the format: no brief, no traceback"),
    ("G-PD-175", "the open questions heading is case-sensitive", 'OPEN_Q_HEADING = re.compile(r"##\\s+Open Questions\\s*", re.I)', 'OPEN_Q_HEADING = re.compile(r"##\\s+Open Questions\\s*")', "the valid roadmap `a lowercase heading` is read and exits 0"),
    ("G-PD-176", "a misspelt affects word is dropped", "        elif misspelt_affects(i, name):\n", "        elif False:\n", "the malformed roadmap `misspelt affects word` is exit 2 naming it and quoting the format: no brief, no traceback"),
    ("G-PD-177", "a Setext heading is skipped", '        if n < len(lines) and not mask[n] and re.match(', '        if False and re.match(', "the malformed roadmap `setext heading with dashes` is exit 2 naming it and quoting the format: no brief, no traceback"),
    ("G-PD-178", "an inline comment in the section is read as text", '        if inside and ("<!--" in line or "-->" in line):\n', '        if False:\n', "the malformed roadmap `answer inside an inline comment` is exit 2 naming it and quoting the format: no brief, no traceback"),
    ("G-PD-179", "a misspelling that differs only in separators is not told apart", '        if word and squash(word) == squash(name) and not names_feature(word, name):\n', '        if False:\n', "the malformed roadmap `misspelt affects word` is exit 2 naming it and quoting the format: no brief, no traceback"),
    ("G-PD-181", "the cross-cutting condition of the misspelt-affects rule is removed", 'if val is None or "cross-cutting" not in item.lower():', "if val is None:", "the valid roadmap `an item that is not cross-cutting with a misspelt affects word is not the cross-cutting rule` is read and exits 0"),
    ("G-PD-182", "a run of words before prose is not tried", "for n in range(1, min(len(words), 6) + 1):", "for n in range(1, 2):", "the malformed roadmap `misspelt affects words before prose` is exit 2 naming it and quoting the format: no brief, no traceback"),
    ("G-PD-180", "an affects word of another feature counts as a misspelling", "        if word and squash(word) == squash(name) and not names_feature(word, name):\n", "        if word and not names_feature(word, name) and word.lower() != \"all\":\n", "the valid roadmap `an affects line that names another feature in another spelling` is read and exits 0"),
    ("G-PD-168", "a heading that is not exact is skipped", '            if "open questions" in head.group(2).lower():\n', "            if False:\n", "the malformed roadmap `heading with a suffix` is exit 2 naming it and quoting the format: no brief, no traceback"),
    ("G-PD-169", "the next heading does not end the section", "            if len(head.group(1)) <= 2:\n                inside, cur = False, None\n", "            if False:\n                inside, cur = False, None\n", "the valid roadmap `a bullet under another heading is no question` is read and exits 0"),
    ("G-PD-170", "two statuses are accepted", "            elif len(states) > 1:\n", "            elif False:\n", "the malformed roadmap `two statuses` is exit 2 naming it and quoting the format: no brief, no traceback"),
    ("G-PD-171", "an answered item with no answer is accepted", '            elif states == {"answered"} and not answer_text(i):\n', "            elif False:\n", "the malformed roadmap `answered no answer` is exit 2 naming it and quoting the format: no brief, no traceback"),
    ("G-PD-172", "the bold answer form is not an answer", 'ANSWER_RE = re.compile(r"\\*{0,2}Answer(?:\\s*\\([^)]*\\))?', 'ANSWER_RE = re.compile(r"Answer', "the valid roadmap `answer in the bold owner form` is read and exits 0"),
    ("G-PD-173", "the diagnostic goes to stdout", "    sys.stderr.write(exc.message + ", "    print(exc.message)\n    sys.stderr.write(exc.message + ", "on exit 2 the diagnostic and the format are on stderr only: a slice's stdout is empty, a whole brief's is one summary line"),
    ("G-PD-174", "a parenthesised status leaves its bracket", 'q = re.sub(r"[(\\[]?\\s*status:', 'q = re.sub(r"\\s*status:', "the valid roadmap `status in parentheses` is read and exits 0"),
    ("G-PD-97", "an item with no owner that names the feature is dropped quietly",
     "and names_feature(i, name):\n            problems.append",
     "and False:\n            problems.append",
     "the malformed roadmap `no owner` is exit 2 naming it and quoting the format: no brief, no traceback"),
    ("G-PD-98", "the day label is a fixed date",
     'parts += ["## Clarifications", "", "### Session %s" % sdrlib.today(), ""]',
     'parts += ["## Clarifications", "", "### Session %s" % "2020-01-01", ""]',
     "the clarification session carries the day sdrlib.today() gives"),
    ("G-PD-99", "the plan slice's still-open list is emptied",
     'still = [i for i in question_items(text, name, rel) if status_of(i) == "open"]',
     'still = []',
     "--for plan lists the questions of the feature that are still open"),
    ("G-PD-101", "the constitution pointer no longer says to obey it",
     "\"Obey `%s`: its managed region",
     "\"Read `%s`: its managed region",
     "--for specify points at the constitution and does not read it"),
    ("G-PD-102", "a short fence line closes a longer fence",
     'if re.match(r"^%s{%d,}\\s*$" % (re.escape(fence[0]), len(fence)), s):',
     'if re.match(r"^%s{1,}\\s*$" % (re.escape(fence[0])), s):',
     "a short fence line does not close a longer fence"),
    ("G-PD-103", "a question inside an HTML comment is a question",
     "    for n, (line, hid) in enumerate(zip(lines, mask), 1):\n        if hid:\n",
     "    for n, (line, hid) in enumerate(zip(lines, mask), 1):\n        if False:\n",
     "a question inside an HTML comment is not a question"),
    ("G-PD-104", "an owner in backticks is not read",
     "|`([A-Za-z0-9][\\w.-]*)`)\")",
     ")\")",
     "an item that opens with its feature in backticks belongs to it"),
    ("G-PD-105", "the starred objective keeps its asterisks",
     'v = v.lstrip("* \\t") if v is not None else None',
     'v = v',
     "`**objective:**` is read without its closing asterisks"),
    ("G-PD-106", "the uncovered line is a coverage row",
     'or s.lower().startswith("uncovered:")',
     'or False',
     "the `uncovered:` line is not a coverage row"),
    ("G-T-FB-1", "tier_in_texts takes the stated tier below its floor",
     '    return tier, "%s: %s" % (path, origin)\n',
     '    return (CR.stated_tier(fields)[0] or tier), "%s: %s" % (path, origin)\n',
     "tier_in_texts keeps the floor over a stated tier below it"),
    ("G-PD-201", "`--for plan` drops the lessons",
     '    parts += lessons_block(root, name)\n    parts += constitution_lines()\n',
     '    parts += constitution_lines()\n',
     "a confirmed lesson on main is printed in the whole brief and in the plan slice"),
    ("G-PD-202", "the whole brief drops the lessons",
     '    parts += lessons_block(root, name)\n    return "\\n".join(parts).rstrip() + "\\n", path\n',
     '    return "\\n".join(parts).rstrip() + "\\n", path\n',
     "a confirmed lesson on main is printed in the whole brief and in the plan slice"),
    ("G-PD-203", "`--for specify` prints the lessons",
     '    parts += ["## Tests", "", TESTS_REQUIRED]\n    parts += constitution_lines()\n',
     '    parts += ["## Tests", "", TESTS_REQUIRED]\n    parts += lessons_block(root, name)\n    parts += constitution_lines()\n',
     "the specify slice carries no lesson"),
    ("G-PD-204", "an unreadable store ends the brief",
     '    except (sdrlib.SdrExit, ValueError) as exc:  # ValueError',
     '    except (ZeroDivisionError, ValueError) as exc:  # ValueError',
     "an unreadable store on main prints one visible line and the brief exits 0"),
    ("G-PD-208", "an impossible day label ends the brief",
     '    except (sdrlib.SdrExit, ValueError) as exc:  # ValueError',
     '    except sdrlib.SdrExit as exc:  # ValueError',
     "an impossible SDR_TODAY prints the one-line fallback and the brief exits 0"),
    ("G-PD-205", "every lesson of the store is printed, whatever its status",
     '        lines = lessons.block_lines(lessons.read_main(root), name)\n',
     '        store = lessons.read_main(root)\n        lines = [lessons.HEADER] + [lessons.bullet(x) for x in (store or lessons.empty_store())["lessons"]]\n',
     "a candidate, a quarantined and a stale lesson are not printed"),
    ("G-PD-206", "the not-a-repository guard of the lessons block is gone",
     '    if not os.path.isfile(os.path.join(HERE, "lessons.py")) or sdrlib.gitq(root, "rev-parse", "--git-dir") is None:\n        return []\n',
     '',
     "outside a git repository the whole brief prints no lesson section and exits 0"),
    ("G-PD-207", "the lessons block reads the working tree instead of main's commit",
     '        lines = lessons.block_lines(lessons.read_main(root), name)\n',
     '        lines = lessons.block_lines(lessons.read_tree(root), name)\n',
     "a lesson committed only on a feature branch does not reach the brief; after a fast-forward of main it does"),
    ("G-PD-100", "a tier's attempt ceiling is changed",
     "at most 5 attempts in a pipeline; never batched",
     "at most 7 attempts in a pipeline; never batched",
     "the tier lines say the attempts, the verifier and the batching exactly"),
)

FIXTURE_INDEX = """# Index

## Status

- x

## Boundary Contracts

### `core` → `app`

- **Producer exposes:** `saveNote`.

### `core` → `ops`

- **Producer exposes:** `exportAll`.

## Cross-Cutting Decisions

| Theme | State |
|---|---|
| Data lifecycle / expiry | decided: soft delete |

## Coverage

| Unit | Disposition |
|---|---|
| U1 | app-tag |
| U2 | app-tag |
| U3 | app-semi |
| U4 | app-semi |
| U7 | app-list |
| U9 | deferred to app-later — blocked on app-tag |

uncovered: none (1 deferred, 0 pre-existing, listed above)
"""

FIXTURE_APP = """# App

## Open Questions

- **app-tag** — Max tags per note? status: answered. Answer: 20.
- **app-tag** — Case-fold tags? status: answered. Answer: yes.
- **app-tag** — Max tag length? status: open
- **app-list** — Do the app-tag chips show in the list? status: answered. Answer: yes.
- **app-list** — Page size? status: open
- **app-list** — Default sort? status: answered. Answer: by date.
- **app-tag-bulk** — Batch size? status: open
- Retention of drafts? `cross-cutting` status: open affects: all
- Audit trail format? `cross-cutting` status: open affects: app-list, app-export
- Timezone policy? `cross-cutting` status: open

## Expected Gray Areas

- `app-tag` — tag casing. Lives in: the plan.
- `app-list` — empty state.
- `app-tag-bulk` — undo of a bulk tag.

## Execution Order

An entry looks like this:

```
### app-tag
- **objective** — EXAMPLE ONLY
```

### app-tag

- **objective** — attach tags.
- **scope-units covered** — U1, U2
- **depends on** — app-base
- **external contract consumed** — `core` → `app` (saveNote)

```
### not-a-heading
```

### app-tag-bulk

- **objective** — tag many notes.
- **external contract consumed** — none

### app-list

- **objective** — list notes.
- **size** — Small
- **implicit dimensions present** — none
- **external contract consumed** — none

### app-semi

- **objective** — two scope-units split by a semicolon.
- **scope-units covered** — U3; U4
- **external contract consumed** — none

### app-lowered

- **objective** — rotate the signing keys.
- **size** — Medium
- **implicit dimensions present** — auth
- **external contract consumed** — none
- **risk tier** — C
"""


def fixture_tree(tmp):
    """A real git repository: two roadmap files, pipeline.json on main (the gate and its hint), one commit."""
    os.makedirs(os.path.join(tmp, "docs", "process"))
    for rel, text in (("docs/ROADMAP-INDEX.md", FIXTURE_INDEX), ("docs/ROADMAP-app.md", FIXTURE_APP), ("docs/process/pipeline.json", GOOD_CONFIG)):
        with open(os.path.join(tmp, *rel.split("/")), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    sdrlib.git(tmp, "init", "-q", "-b", "main")
    sdrlib.git(tmp, "add", "-A")
    sdrlib.git(tmp, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", "commit", "-q", "-m", "fixture")


LESSON_TEXTS = ("Assert the exact value, not only its type.", "Name the criterion id in each test name.",
                "Keep the parser and the printer in two functions.", "Read the contract before you add a field.")


def lesson_store():
    """A store as lessons.py writes it: L-001 confirmed, L-002 candidate, L-003 quarantined, L-004 confirmed and stale on 2031-02-03."""
    row = lambda f, at: {"feature": f, "source": "docs/ROADMAP-app.md:1", "at": at}
    mk = lambda lid, text, sightings, harms, status: dict({"id": lid, "signal": "weak_test", "text": text, "status": status, "sightings": sightings,
                                                           "created": min(r["at"] for r in sightings), "lastSeen": max(r["at"] for r in sightings)},
                                                          **({"harms": harms} if harms else {}))
    return {"version": 1, "lessons": [
        mk("L-001", LESSON_TEXTS[0], [row("app-list", "2031-01-20"), row("app-semi", "2031-01-21")], [], "confirmed"),
        mk("L-002", LESSON_TEXTS[1], [row("app-list", "2031-01-20")], [], "candidate"),
        mk("L-003", LESSON_TEXTS[2], [row("app-list", "2031-01-20"), row("app-semi", "2031-01-21")], [row("x", "2031-01-22"), row("y", "2031-01-23")], "quarantined"),
        mk("L-004", LESSON_TEXTS[3], [row("app-list", "2030-01-01"), row("app-semi", "2030-01-02")], [], "confirmed")]}


def lessons_project(base, label, raw=None, on_branch=None):
    """The fixture, plus docs/process/lessons.json committed on main (`raw` replaces the store's bytes), or only on the branch `on_branch`,
    left checked out."""
    import json
    import tempfile
    root = tempfile.mkdtemp(prefix=label + "-", dir=base)  # each run of the checks (a plant's included) builds its own
    fixture_tree(root)
    if on_branch:
        sdrlib.git(root, "checkout", "-q", "-b", on_branch)
    path = os.path.join(root, "docs", "process", "lessons.json")
    with open(path, "wb") as fh:
        fh.write(raw if raw is not None else (json.dumps(lesson_store(), sort_keys=True) + "\n").encode("utf-8"))
    sdrlib.git(root, "add", "-A")
    sdrlib.git(root, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", "commit", "-q", "-m", "store")
    return root


def lesson_checks(tmp):
    """The lessons block: printed in the whole brief and the plan slice, from main only, confirmed and current only; never in specify."""
    base = os.path.dirname(tmp)
    root = lessons_project(base, "lessons")
    whole, plan, spec = call(["app-tag", "--root", root]), call(["app-tag", "--root", root, "--for", "plan"]), call(["app-tag", "--root", root, "--for", "specify"])
    bad = lessons_project(base, "lessons-bad", raw=b'{"version": 1, "lessons": [')
    bad_whole, bad_plan = call(["app-tag", "--root", bad]), call(["app-tag", "--root", bad, "--for", "plan"])
    branch = lessons_project(base, "lessons-branch", on_branch="feat/x")
    on_branch = call(["app-tag", "--root", branch, "--for", "plan"])
    sdrlib.git(branch, "checkout", "-q", "main")
    sdrlib.git(branch, "merge", "-q", "--ff-only", "feat/x")
    merged = call(["app-tag", "--root", branch, "--for", "plan"])
    nogit = write_tree(base, "lessons-nogit", {"docs/ROADMAP.md": HEAD + ENTRY})
    out_nogit = call(["app-tag", "--root", nogit])
    had = os.environ.get("SDR_TODAY")
    os.environ["SDR_TODAY"] = "2031-02-30"  # the shape of a day, and no day: lessons.py's day_number raises ValueError
    try:
        bad_day = call(["app-tag", "--root", root, "--for", "plan"])
    finally:
        os.environ["SDR_TODAY"] = had if had is not None else "2031-02-03"
    printed = lambda out: LESSONS_HEADING in out and "- L-001 [weak_test] " + LESSON_TEXTS[0] + " (seen in: app-list, app-semi)" in out
    tail = lambda out: out.split("## Cross-Cutting Decisions", 1)[-1]
    unreadable = lambda r: r[0] == 0 and sum(1 for ln in r[1].splitlines() if ln.startswith("_Lessons from earlier features: none printed")) == 1 and LESSONS_HEADING not in r[1] and "Traceback" not in r[2]
    return [
        ("a confirmed lesson on main is printed in the whole brief and in the plan slice", whole[0] == 0 and plan[0] == 0 and printed(tail(whole[1])) and printed(tail(plan[1]))
         and plan[1].index(LESSONS_HEADING) < plan[1].index("## Constitution")),
        ("a candidate, a quarantined and a stale lesson are not printed", whole[0] == 0 and plan[0] == 0
         and not any(t in whole[1] + plan[1] for t in LESSON_TEXTS[1:]) and "L-002" not in plan[1] and "L-003" not in plan[1] and "L-004" not in plan[1]),
        ("the specify slice carries no lesson", spec[0] == 0 and "L-001" not in spec[1] and LESSONS_HEADING not in spec[1] and LESSON_TEXTS[0] not in spec[1]),
        ("an unreadable store on main prints one visible line and the brief exits 0", unreadable(bad_whole) and unreadable(bad_plan)),
        ("an impossible SDR_TODAY prints the one-line fallback and the brief exits 0", unreadable(bad_day)),
        ("outside a git repository the whole brief prints no lesson section and exits 0", out_nogit[0] == 0 and "Lessons" not in out_nogit[1]),
        ("a lesson committed only on a feature branch does not reach the brief; after a fast-forward of main it does",
         on_branch[0] == 0 and "L-001" not in on_branch[1] and merged[0] == 0 and printed(tail(merged[1]))),
        ("a project with no store on main prints no lesson section", "Lessons" not in (brief(tmp, "app-tag")[0] or "x Lessons") and "Lessons" not in (brief(tmp, "app-tag", "plan")[0] or "x Lessons")),
    ]


def call(argv):
    """(exit code, stdout, stderr) of this module's own main, in process (so a planted copy of the module is the one judged)."""
    import contextlib
    import io
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = sdrlib.guard(NAME, main, argv)
    return rc, out.getvalue(), err.getvalue()


def write_tree(base, label, files):
    """A project under `base` holding the given docs files ({relative path: text or bytes}); returns its root."""
    root = os.path.join(base, "var-" + label)
    for rel, text in files.items():
        path = os.path.join(root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(text if isinstance(text, bytes) else text.encode("utf-8"))
    return root


# Valid shapes that must stay exit 0 and print what they say: (label, roadmap text, feature, what stdout must carry, what it must not).
GOOD_FORMATS = (
    ("star bullet", HEAD + "* **app-tag** — Max tags? status: answered. Answer: 20.\n" + ENTRY, "app-tag", "- Q: Max tags? \u2192 A: 20.", ""),
    ("plus bullet, indented", HEAD + "  + **app-tag** — Max tags? status: answered. Answer: 20.\n" + ENTRY, "app-tag", "- Q: Max tags? \u2192 A: 20.", ""),
    ("owner in another case", HEAD + "- **App-Tag** — Max tags? status: answered. Answer: 20.\n" + ENTRY, "app-tag", "\u2192 A: 20.", ""),
    ("status in capitals", HEAD + "- **app-tag** — Max tags? Status: ANSWERED. Answer: 20.\n" + ENTRY, "app-tag", "\u2192 A: 20.", ""),
    ("status with no space", HEAD + "- **app-tag** — Max tags? status:answered. Answer: 20.\n" + ENTRY, "app-tag", "\u2192 A: 20.", ""),
    ("answer on a wrapped line", HEAD + "- **app-tag** — Max tags? status: answered.\nAnswer: 20.\n" + ENTRY, "app-tag", "\u2192 A: 20.", ""),
    ("answer in a nested bullet", HEAD + "- **app-tag** — Max tags? status: answered.\n  - Answer: 20.\n" + ENTRY, "app-tag", "\u2192 A: 20.", ""),
    ("answer in the bold owner form", HEAD + "- `app-tag` \u00b7 status: answered \u2014 What does it do? **Answer (owner, 2026-09-29):** it raises.\n" + ENTRY, "app-tag", "- Q: What does it do? \u2192 A: it raises.", "status"),
    ("status in parentheses", HEAD + "- **app-tag** — Max tags? (status: answered) Answer: 20.\n" + ENTRY, "app-tag", "- Q: Max tags? \u2192 A: 20.", "("),
    ("two open question sections", HEAD + "- **app-tag** — First? status: answered. Answer: 1.\n\n## Notes\n\ntext\n\n## Open Questions\n\n- **app-tag** — Second? status: answered. Answer: 2.\n" + ENTRY, "app-tag", "- Q: Second? \u2192 A: 2.", ""),
    ("a bullet under another heading is no question", HEAD + "- **app-tag** — Real? status: answered. Answer: 1.\n\n## Notes\n\n- **app-tag** — a note? status: answered.\n" + ENTRY, "app-tag", "- Q: Real? \u2192 A: 1.", ""),
    ("an affects line naming a dotted slug", HEAD + "- Z? `cross-cutting` status: answered. Answer: 8. affects: app-tag.v2\n" + ENTRY, "app-tag", "# Specify input", "A: 8"),
    ("an affects line naming a dotted prefix", HEAD + "- Z? `cross-cutting` status: answered. Answer: 9. affects: v1.app-tag\n" + ENTRY, "app-tag", "# Specify input", "A: 9"),
    ("a lowercase heading", "# R\n\n## open questions\n\n- **app-tag** — Max tags? status: answered. Answer: 20.\n" + ENTRY, "app-tag", "\u2192 A: 20.", ""),
    ("an affects line that names another feature in another spelling", HEAD + "- Which limit? `cross-cutting` status: open affects: app_list\n" + ENTRY, "app-tag", "# Specify input", ""),
    ("an item that is not cross-cutting with a misspelt affects word is not the cross-cutting rule", HEAD + "- Which limit? status: open affects: app_tag\n" + ENTRY, "app-tag", "# Specify input", ""),
    ("cross-cutting with an affects line", HEAD + "- Should app-tag reuse the list limit? `cross-cutting` status: open affects: app-list\n" + ENTRY, "app-tag", "# Specify input", ""),
    ("a none line that names the feature", HEAD + "- None. (app-tag settled)\n" + ENTRY, "app-tag", "# Specify input", ""),
    ("prefix slug next to a longer one", HEAD + "- **app-list** — Page? status: answered. Answer: 5.\n- **app** — Name? status: answered. Answer: x.\n" + ENTRY + "\n### app\n\n- **objective** — the app.\n", "app", "\u2192 A: x.", "\u2192 A: 5."),
    ("a dotted slug next to its prefix", HEAD + "- **app-tag.v2** — Max? status: answered. Answer: 7.\n- Which? `cross-cutting` status: open affects: app-tag.v2\n" + ENTRY, "app-tag", "# Specify input", "\u2192 A: 7."),
)


def format_checks(tmp):
    """The roadmap-format cases: every misreading is exit 2 naming what and the format, never a quiet omission."""
    base = os.path.dirname(tmp)
    got = []
    for label, text, feature, must, must_not in GOOD_FORMATS:
        root = write_tree(base, "good-" + label.replace(" ", "-"), {"docs/ROADMAP.md": text})
        rc, out, err = call([feature, "--root", root, "--for", "specify"])
        clarifications = out.partition("## Clarifications")[2].partition("## Coverage")[0]
        got.append(("the valid roadmap `%s` is read and exits 0" % label, rc == 0 and must in out and (not must_not or must_not not in clarifications) and not err.strip().startswith("expected")))
    for label, text, want_rc, needles in BAD_FORMATS:
        feature = "app-tag"
        root = write_tree(base, label.replace(" ", "-"), {"docs/ROADMAP.md": text})
        rc, out, err = call([feature, "--root", root, "--for", "specify"])
        got.append(("the malformed roadmap `%s` is exit 2 naming it and quoting the format: no brief, no traceback" % label,
                    rc == want_rc and all(n in err for n in needles) and "Traceback" not in err and "## Objective" not in out))
    one = HEAD + "- **app-tag** — Max tags? status: open\n" + ENTRY
    two = write_tree(base, "two-files", {"docs/ROADMAP-a.md": one, "docs/ROADMAP-b.md": "# B\n\n## Execution Order\n\n### app-tag\n\n- **objective** — the other one.\n"})
    rc, out, err = call(["app-tag", "--root", two, "--for", "specify"])
    root = write_tree(base, "stderr-only", {"docs/ROADMAP.md": HEAD + "- **app-tag** — Max tags? status: answered.\n" + ENTRY})
    rc_s, out_s, err_s = call(["app-tag", "--root", root, "--for", "specify"])
    rc2, out2, err2 = call(["app-tag", "--root", root])
    got.append(("on exit 2 the diagnostic and the format are on stderr only: a slice's stdout is empty, a whole brief's is one summary line",
                rc_s == 2 and out_s == "" and "expected roadmap format" in err_s and rc2 == 2 and len(out2.strip().splitlines()) == 1 and "expected roadmap format" not in out2 and "expected roadmap format" in err2))
    got.append(("one slug in two roadmap files is exit 2 naming both", rc == 2 and "ROADMAP-a.md" in err and "ROADMAP-b.md" in err and not out.strip().startswith("# Specify")))
    twice = write_tree(base, "twice", {"docs/ROADMAP.md": one + "\n### app-tag\n\n- **objective** — again.\n"})
    rc, out, err = call(["app-tag", "--root", twice, "--for", "specify"])
    got.append(("one slug twice in one file is exit 2", rc == 2 and "2 `### app-tag` entries" in err))
    fake = ("# R\n\n## Open Questions\n\n- **app-tag** — Max tags? status: answered. Answer: 20.\n\n## Execution Order\n\n<!--\n### app-tag\n\n- **objective** — FAKE IN A COMMENT.\n-->\n\n"
            "~~~\n### app-tag\n\n- **objective** — FAKE IN A TILDE FENCE.\n~~~\n\n### app-tag\n\n- **objective** — the real one.\n")
    root = write_tree(base, "fakes", {"docs/ROADMAP.md": fake})
    rc, out, err = call(["app-tag", "--root", root, "--for", "specify"])
    full = call(["app-tag", "--root", root])[1]
    got.append(("a heading in an HTML comment or a ~~~ fence is not a feature", rc == 0 and "the real one" in out and "FAKE" not in out and "the real one" in full and "FAKE IN A TILDE" not in full))
    deep = ("# R\n\n## Open Questions\n\n<!--\n- **app-tag** — Hidden question? status: answered. Answer: 99.\n-->\n- `app-tag` — Backtick owner? status: answered. Answer: 7.\n"
            "\n## Execution Order\n\n````\n```\n### app-tag\n\n- **objective** — FAKE IN A LONG FENCE.\n````\n\n### app-tag\n\n- **objective:** the starred one.\n")
    root = write_tree(base, "deep", {"docs/ROADMAP.md": deep})
    rc, out, err = call(["app-tag", "--root", root, "--for", "specify"])
    got.append(("a short fence line does not close a longer fence", rc == 0 and "FAKE" not in out and "the starred one" in out))
    got.append(("a question inside an HTML comment is not a question", rc == 0 and "Hidden question" not in out))
    got.append(("an item that opens with its feature in backticks belongs to it", "- Q: Backtick owner? \u2192 A: 7." in out))
    got.append(("`**objective:**` is read without its closing asterisks", "## Objective\n\nthe starred one." in out))
    cov = ("# R\n\n## Coverage\n\n| Unit | Disposition |\n|---|---|\n| U1 | app-tag |\n\nuncovered: U1\n\n## Execution Order\n\n### app-tag\n\n- **objective** — x.\n- **scope-units covered** — U1\n")
    root = write_tree(base, "uncov", {"docs/ROADMAP.md": cov})
    rc, out, err = call(["app-tag", "--root", root, "--for", "specify"])
    got.append(("the `uncovered:` line is not a coverage row", rc == 0 and out.count("U1") == 2))
    root = write_tree(base, "latin1", {"docs/ROADMAP.md": b"# R\n\n## Execution Order\n\n### app-tag\n\n- **objective** \xe2\x80\x94 caf\xe9.\n"})
    rc, out, err = call(["app-tag", "--root", root, "--for", "specify"])
    got.append(("a roadmap that is not UTF-8 is exit 2 with a message and no traceback", rc == 2 and "not UTF-8" in err and "Traceback" not in err))
    root = os.path.join(base, "proj")
    rc, out, err = call(["app-tag", "--root", root, "--for", "specify"])
    got.append(("a slice's stdout is the slice and nothing else: the summary is on stderr",
                rc == 0 and out.startswith("# Specify input") and "feature-brief:" not in out and err.strip().startswith("feature-brief: printed the specify slice")))
    rc, out, err = call(["app-tag", "--root", root])
    got.append(("the whole brief keeps the summary as its last stdout line", rc == 0 and out.rstrip().splitlines()[-1].startswith("feature-brief: printed the brief")))
    return got


def raises_cannot(fn):
    """True when fn() ends in sdrlib.Cannot (exit 2), False when it answers or fails any other way."""
    try:
        fn()
    except sdrlib.Cannot:
        return True
    except Exception:  # noqa: any other failure is not the refusal asked for
        return False
    return False


def tier_checks():
    """The text-level reading the completion gate uses (tier_in_texts): the brief's own parser and rule, over texts it was handed."""
    def entry(*fields):
        return "# R\n\n## Execution Order\n\n### sample\n\n- **objective** — x.\n" + "".join("- **%s** — %s\n" % f for f in fields)
    small_c = (("size", "Small"), ("implicit dimensions present", "none"), ("external contract consumed", "none"))
    large = entry(("size", "Large"), ("implicit dimensions present", "none"), ("external contract consumed", "none"))
    got = tier_in_texts([("docs/ROADMAP.md", large)], "sample")
    lowered = tier_in_texts([("docs/ROADMAP.md", entry(("size", "Large"), ("implicit dimensions present", "none"), ("external contract consumed", "none"), ("risk tier", "C")))], "sample")
    raised = tier_in_texts([("docs/ROADMAP-x.md", entry(*(small_c + (("risk tier", "A — raised: it moves money"),))))], "sample")
    plain_c = tier_in_texts([("docs/ROADMAP.md", entry(*small_c))], "sample")
    no_size = tier_in_texts([("docs/ROADMAP.md", entry(("implicit dimensions present", "none"), ("external contract consumed", "none")))], "sample")
    hidden = "# R\n\n<!--\n### sample\n\n- **size** — Large\n-->\n\n```\n### sample\n- **size** — Large\n```\n\n### other\n\n- **objective** — y.\n"
    return [
        ("tier_in_texts reads the entry's tier and names the file it is in", got[0] == "A" and got[1].startswith("docs/ROADMAP.md: ") and "size large" in got[1]),
        ("tier_in_texts gives no tier for a feature no text names", tier_in_texts([("docs/ROADMAP.md", large)], "other") == (None, None) and tier_in_texts([], "sample") == (None, None)),
        ("tier_in_texts keeps the floor over a stated tier below it", lowered[0] == "A" and "floor wins" in lowered[1]),
        ("tier_in_texts lets a stated tier raise the floor, and reads C only with positive evidence", raised[0] == "A" and raised[1].startswith("docs/ROADMAP-x.md: ") and plain_c[0] == "C" and no_size[0] == "B"),
        ("tier_in_texts refuses one slug in two texts, and twice in one", raises_cannot(lambda: tier_in_texts([("docs/ROADMAP.md", large), ("docs/ROADMAP-x.md", large)], "sample"))
         and raises_cannot(lambda: tier_in_texts([("docs/ROADMAP.md", large + "\n### sample\n\n- **size** — Small\n")], "sample"))),
        ("tier_in_texts refuses a text whose fence or comment is never closed", raises_cannot(lambda: tier_in_texts([("docs/ROADMAP.md", large + "\n```\nopen\n")], "sample"))
         and raises_cannot(lambda: tier_in_texts([("docs/ROADMAP.md", large + "\n<!--\nopen\n")], "sample"))),
        ("tier_in_texts reads no entry inside a fence or a comment", tier_in_texts([("docs/ROADMAP.md", hidden)], "sample") == (None, None)),
    ]


def checks(tmp):
    """[(name, passed)] of every check on the brief this module's `brief` prints for the fixture in `tmp`."""
    had = os.environ.get("SDR_TODAY")
    os.environ["SDR_TODAY"] = "2031-02-03"
    try:
        return _checks(tmp)
    finally:
        if had is None:
            os.environ.pop("SDR_TODAY", None)
        else:
            os.environ["SDR_TODAY"] = had


def _checks(tmp):
    out, _ = brief(tmp, "app-tag")
    out = out or ""
    out2, _ = brief(tmp, "app-list")
    out2 = out2 or ""
    out_c = out2
    out3, _ = brief(tmp, "app-lowered")
    out3 = out3 or ""
    miss, close = brief(tmp, "app-tags")
    spec = (brief(tmp, "app-tag", "specify")[0]) or ""
    spec_list = (brief(tmp, "app-list", "specify")[0]) or ""
    spec_semi = (brief(tmp, "app-semi", "specify")[0]) or ""
    plan = (brief(tmp, "app-tag", "plan")[0]) or ""
    f_large = {"size": "Large", "implicit dimensions present": "none", "external contract consumed": "none"}
    f_auth = {"size": "Small", "implicit dimensions present": "auth", "external contract consumed": "none"}
    f_ext = {"size": "Medium", "implicit dimensions present": "external calls", "external contract consumed": "none"}
    f_contract = {"size": "Small", "implicit dimensions present": "none", "external contract consumed": "`a` -> `b`"}
    qa_lines = [ln for ln in spec_list.splitlines() if ln.startswith("- Q:")]
    return format_checks(tmp) + tier_checks() + lesson_checks(tmp) + [
        ("the entry is printed", "attach tags" in out),
        ("a fenced '### ' line stays inside the entry", "### not-a-heading" in out),
        ("a neighbouring feature's entry is not printed", "tag many notes" not in out),
        ("its own open question is included", "Max tags per note" in out),
        ("another feature's open question is not", "Page size" not in out),
        ("a cross-cutting question affecting all is included", "Retention of drafts" in out),
        ("a cross-cutting question affecting others is not", "Audit trail" not in out),
        ("a cross-cutting question with no affects: line reaches every feature", "Timezone policy" in out),
        ("a feature whose name is a prefix of another does not steal its lines", "Batch size" not in out and "undo of a bulk" not in out),
        ("a fenced example of the heading is not taken for the entry", "EXAMPLE ONLY" not in out),
        ("its gray area is included", "tag casing" in out),
        ("the consumed contract is included", "saveNote" in out),
        ("an unconsumed contract is not", "exportAll" not in out),
        ("the ledger is included whole", "soft delete" in out),
        ("a cross-cutting question naming it in affects: is included", "Audit trail" in out2),
        ("the tier is derived when the entry states none (a consumed contract makes it B)", "## Risk tier: B" in out and "derived" in out),
        ("the tier says the Spec Kit depth and what it sets for attempts and verifier",
         DEPTH_B in out and "at most 4 attempts in a pipeline" in out),
        ("no dimension and no contract is C", "## Risk tier: C" in out_c and DEPTH_C in out_c),
        ("Large is A", CR.derive_tier(f_large)[0] == "A"),
        ("auth is A", CR.derive_tier(f_auth)[0] == "A"),
        ("a dimension that is not an A trigger is B", CR.derive_tier(f_ext)[0] == "B"),
        ("consuming a contract keeps it out of C", CR.derive_tier(f_contract)[0] == "B"),
        ("an entry whose dimensions field cannot be read is never C", CR.derive_tier({"size": "Small", "external contract consumed": "none"})[0] == "B"),
        ("a differently-labelled dimensions field is still read",
         CR.derive_tier({"size": "Small", "flagged dimensions": "concurrency", "external contract consumed": "none"})[0] == "A"),
        ("a raised tier with a reason is read as raised", CR.stated_tier({"risk tier": "A — raised from B: touches billing"}) == ("A", True)),
        ("a bare higher tier is not read as raised", CR.stated_tier({"risk tier": "A"}) == ("A", False)),
        ("a stated tier below the floor is overruled by the floor", "## Risk tier: A" in out3 and "floor wins" in out3 and DEPTH_A in out3),
        ("an unknown name prints nothing and offers close names", miss is None and "app-tag" in close),
        ("the three tier depth sentences are exact",
         TIER_MEANING["A"][0] == DEPTH_A and TIER_MEANING["B"][0] == DEPTH_B and TIER_MEANING["C"][0] == DEPTH_C),
        ("the default brief names no profile of a removed downstream", "Profile" not in out),
        ("--for specify includes the objective and the answered question",
         "attach tags" in spec and "- Q: Max tags per note? → A: 20." in spec and "## Clarifications" in spec and "### Session " in spec),
        ("--for specify includes its scope-units and what it depends on", "U1, U2" in spec and "app-base" in spec),
        ("--for specify excludes the contract and the size",
         "saveNote" not in spec and "external contract" not in spec and "size:" not in spec_list.lower() and "Small" not in spec_list),
        ("--for specify includes the tests-required clause", spec.rstrip().count("Tests are required for every acceptance scenario.") == 1 and TESTS_REQUIRED == "Tests are required for every acceptance scenario."),
        ("an unanswered question is not printed as answered", "Page size" not in spec_list and len(qa_lines) == 2),
        ("an answered question whose owner prefix and status word are cut prints as question and answer", "- Q: Case-fold tags? \u2192 A: yes." in spec),
        ("`--for specify` carries only this feature's questions", "Page size" not in spec and "Batch size" not in spec and "Default sort" not in spec and "- Q: Default sort? → A: by date." in spec_list),
        ("a deferred row blocked on the feature is printed under not here",
         "## Not here" in spec and "U9" in spec.split("## Not here", 1)[1] and "U9" not in spec.split("## Not here", 1)[0]),
        ("the coverage rows of its scope-units are printed", "| U1 | app-tag |" in spec and "| U7 | app-list |" not in spec),
        ("--for specify points at the constitution and does not read it",
         ".specify/memory/constitution.md" in spec and "## Constitution" in spec and CONSTITUTION_SENTENCE in spec and CONSTITUTION_SENTENCE in plan),
        ("--for plan includes the contract, the gate and the test hint",
         "saveNote" in plan and "python -m pytest -q" in plan and "Run it from the project root." in plan),
        ("scope-units split by a semicolon both reach the coverage rows", "| U3 | app-semi |" in spec_semi and "| U4 | app-semi |" in spec_semi and "| U1 | app-tag |" not in spec_semi),
        ("--for plan carries only the gray areas that name the feature", "empty state" not in plan and "undo of a bulk" not in plan),
        ("--for plan includes the gray area, the tier, the ledger and the constitution pointer",
         "tag casing" in plan and "## Risk tier: B" in plan and "soft delete" in plan and ".specify/memory/constitution.md" in plan),
        ("another feature's answered question that mentions this feature is not in its slice",
         "app-tag chips" not in spec and "- Q: Do the app-tag chips show in the list? → A: yes." in spec_list),
        ("the clarification session carries the day sdrlib.today() gives", "### Session 2031-02-03" in spec),
        ("--for plan lists the questions of the feature that are still open",
         "Max tag length" in plan.split("## Open questions still open", 1)[-1].split("## Cross-Cutting", 1)[0] and "Page size" not in plan),
        ("the tier lines say the attempts, the verifier and the batching exactly",
         TIER_MEANING["A"][1] == ATT_A and TIER_MEANING["B"][1] == ATT_B and TIER_MEANING["C"][1] == ATT_C),
        ("--for plan does not print the objective as the description", "# Plan input" in plan and "## Objective" not in plan),
    ]


def selftest():
    import tempfile
    made = []  # every directory this selftest makes with mkdtemp; none may be left at its end (never a glob of the temporary folder)
    tmp = tempfile.mkdtemp(prefix="feature-brief-selftest-")
    made.append(tmp)
    isolation = sdrlib.git_isolation(tmp).start()  # the cases' repositories, and their "not a repository", are the scratch tree's own
    n_ok, failed, killed, survivors = 0, [], 0, []
    nogit = os.path.join(tmp, "nogit")
    try:
        root = os.path.join(tmp, "proj")
        os.makedirs(root)
        fixture_tree(root)
        results = checks(root)
        os.makedirs(os.path.join(nogit, "docs"))
        with open(os.path.join(nogit, "docs", "ROADMAP-app.md"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(FIXTURE_APP)
        script = SELFTEST_FILE
        run_spec = sdrlib.run(script, ["app-tag", "--root", root, "--for", "specify"], timeout=60)
        run_plan = sdrlib.run(script, ["app-tag", "--root", root, "--for", "plan"], timeout=60)
        run_bad = sdrlib.run(script, ["app-tag", "--for", "nonsense", "--root", root], timeout=60)
        run_nogit = sdrlib.run(script, ["app-tag", "--root", nogit, "--for", "plan"], timeout=60)
        run_missing = sdrlib.run(script, ["app-tagz", "--root", root, "--for", "specify"], timeout=60)
        results += [
            ("`--for specify` runs on the fixture and exits 0", run_spec.rc == 0 and "attach tags" in run_spec.out and run_spec.err.strip().startswith("feature-brief: printed")),
            ("`--for plan` runs on the fixture and exits 0", run_plan.rc == 0 and "python -m pytest -q" in run_plan.out),
            ("`--for nonsense` is a usage error: exit 2, the argparse message, no traceback",
             run_bad.rc == 2 and "invalid choice" in run_bad.err and "Traceback" not in run_bad.err),
            ("`--for plan` outside a git repository is exit 2 and says so, never an empty gate", run_nogit.rc == 2 and "Traceback" not in run_nogit.err),
            ("an unknown feature is exit 2 with close names", run_missing.rc == 2 and "app-tag" in run_missing.err),
        ]
        with_log = os.path.join(tmp, "with-log")
        os.makedirs(os.path.join(with_log, "docs"))
        for n, body in (("ROADMAP-app.md", FIXTURE_APP), ("roadmap-history.md", "# Roadmap history\n\n### app-old\n\nnarrative\n")):
            with open(os.path.join(with_log, "docs", n), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(body)
        results.append(("roadmap_files does not read docs/roadmap-history.md as a section",
                        roadmap_files(with_log) == [os.path.join(with_log, "docs", "ROADMAP-app.md")]))
        said = {case for _f, case in sdrlib.NOT_RUN}
        for name, ok in results:
            if name in said:  # addendum B.1a item 2: a case that said it did not run prints no ok line and is not counted
                if not ok:
                    print("  FAIL %s -- a case that said NOT RUN went on and failed" % name)
                    failed.append(name)
                continue
            print(("  ok   " if ok else "  FAIL ") + name)
            n_ok += ok
            if not ok:
                failed.append(name)
        with open(SELFTEST_FILE, encoding="utf-8") as fh:
            text = fh.read()
        above, sep, below = text.partition("\n" + MARKER + "\n")
        for index, (pid, what, old, new, killer) in enumerate(PLANTS):
            if above.count(old) != 1:
                survivors.append(pid)
                print("  PLANT-ERROR %s -- the planted text occurs %d times above the marker" % (pid, above.count(old)))
                continue
            if killer in {case for _f, case in sdrlib.NOT_RUN}:  # B.1a item 3: its killer said it did not run: reported, neither killed nor survived
                facility = next(f for f, case in sdrlib.NOT_RUN if case == killer)
                if not sdrlib.posix_only(facility, "planted %s" % pid):
                    sdrlib.windows_only(facility, "planted %s" % pid)
                continue
            mod = types.ModuleType("feature_brief_planted_%d" % index)
            mod.__dict__["__file__"] = SELFTEST_FILE
            exec(compile(above.replace(old, new, 1) + sep + below, SELFTEST_FILE, "exec"), mod.__dict__)
            n0 = len(sdrlib.NOT_RUN)
            try:
                got = dict(mod.checks(root))
            except Exception as exc:  # a plant that crashes the checks is killed by a crash: counted, said
                got = {killer: False}
                print("  (planted %s crashed the checks: %s)" % (pid, exc))
            if killer in {case for _f, case in sdrlib.NOT_RUN[n0:]}:  # B.1a item 3: its killer ran in the case phase and said NOT RUN under the plant
                survivors.append(pid)
                print("  planted %s: %s: SURVIVED (its killer ran unplanted and not under the plant)" % (pid, what))
            elif killer in got and not got[killer]:
                killed += 1
                print("  planted %s: %s: killed" % (pid, what))
            else:
                survivors.append(pid)
                print("  planted %s: %s: SURVIVED (check %r: %s)" % (pid, what, killer, got.get(killer, "no such check")))
    finally:
        isolation.stop()
        sdrlib.remove_tree(tmp, NAME)
    left = [d for d in made if os.path.lexists(d)]
    for d in left:  # a folder found left is removed here: the case stays red, the machine stays clean
        sdrlib.remove_tree(d, NAME)
    end_ok = bool(made) and not left
    end_why = ("left behind: %s" % ", ".join(left[:3])) if left else "no directory was recorded"
    print(("  ok   " if end_ok else "  FAIL ") + "no feature-brief-selftest folder is left" + ("" if end_ok else " -- " + end_why))
    n_ok += end_ok
    if not end_ok:
        failed.append("no feature-brief-selftest folder is left")
    if failed or survivors:
        sdrlib.summary(NAME, "selftest FAILED: %d case(s) failed (%s), %d planted defect(s) not killed (%s)%s" % (len(failed), ", ".join(failed[:4]), len(survivors), ", ".join(survivors[:4]),
                                                                                                                 sdrlib.not_run_suffix()))
        return 1
    sdrlib.summary(NAME, "selftest %d cases ok, %d planted defects killed%s" % (n_ok, killed, sdrlib.not_run_suffix()))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("feature", nargs="?")
    ap.add_argument("--root", default=".", help="project root holding docs/ (default: cwd)")
    ap.add_argument("--for", dest="for_", choices=("specify", "plan"), help="print the slice for one Spec Kit command (default: the whole brief)")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    if not args.feature:
        ap.error("name a feature, or pass --selftest")
    root = os.path.abspath(args.root)
    try:
        if not roadmap_files(root):
            raise sdrlib.Cannot("no docs/ROADMAP.md or docs/ROADMAP-*.md under %s" % root)
        out, where = brief(root, args.feature, args.for_)
        if out is None:
            raise sdrlib.Cannot("`%s` is in no roadmap under %s/docs." % (args.feature, root)
                                + (" Close names: %s." % ", ".join(where) if where else ""))
    except sdrlib.Cannot as exc:
        return report_cannot(exc, args.feature, args.for_)
    print_result(out, args.for_, args.feature)
    return 0



if __name__ == "__main__":
    sys.exit(sdrlib.guard(NAME, main))
