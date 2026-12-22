#!/usr/bin/env python3
"""Validate a generated roadmap against the rules that produced it.

decompose-phase.md closes with eleven sanity checks, and until now every one of
them was applied by reading. A full review of 3.6.0 found that the checks the
skill states cover what is countable and skip what is derived -- and that the
derived ones are where the cheapest mistakes live, because nothing catches them.
This turns them into a command.

It is a linter, not a gate: it never edits, and a finding is a question for the
person who owns the roadmap. Where one *check* cannot be run with confidence it
reports SKIP rather than failing -- a false failure on somebody's real
backlog costs more than a missed one. A roadmap with no `### <feature>` entry at
all (an empty file, a file of another kind) is different: the unit it was asked to
judge could not be read, and an empty green is the worst result a gate can give, so
that is a FAILURE (P-F24).

    python3 check-roadmap.py                     # every roadmap under docs/
    python3 check-roadmap.py --root DIR
    python3 check-roadmap.py docs/ROADMAP-pay.md # just one

Exit codes: 0 clean (warnings allowed), 1 at least one check failed (a roadmap with
no feature entry counts), 2 the linter could not run (usage, no docs/, no roadmap, a
roadmap file that cannot be read or is not UTF-8 text): no verdict was reached.
"""

import argparse
import os
import re
import subprocess
import sys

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

# sdrlib, loaded by path (addendum B.1): this script is older than the library and is not one of its importers; it takes the library's
# name helpers (names_matching, rel_shown). After the loop above, so on native Windows sdrlib's own reconfigure runs last and wins.
import importlib.util as _ilu
sys.dont_write_bytecode = True  # the library is loaded for its helpers; no .pyc beside it
_sdrlib_spec = _ilu.spec_from_file_location("sdrlib", os.path.join(os.path.dirname(os.path.abspath(__file__)), "sdrlib.py"))
try:
    sdrlib = _ilu.module_from_spec(_sdrlib_spec)
    _sdrlib_spec.loader.exec_module(sdrlib)
except Exception as _exc:  # a missing or broken library is "could not run" (exit 2), never a traceback with the exit 1 that elsewhere means a finding
    sys.stderr.write("cannot import sdrlib: %s\n" % _exc)
    sys.exit(2)



# The nine themes are this skill's own rubric (decompose-phase Step 7a); a roadmap with another count is
# reported, never enforced blindly.
RUBRIC_THEMES = 9
MAX_TASKS = 8
WARN_TOKENS, ACT_TOKENS = 2000, 3000
DISCHARGE = "discharge: no code — answered open question"

RESULTS = []


def record(kind, roadmap, check, detail=""):
    RESULTS.append((kind, roadmap, check, detail))


def ok(rm, c, d=""):
    record("ok", rm, c)


def fail(rm, c, d):
    record("fail", rm, c, d)


def warn(rm, c, d):
    record("warn", rm, c, d)


def skip(rm, c, d):
    record("skip", rm, c, d)


# --------------------------------------------------------------------------
# parsing -- tolerant on purpose
# --------------------------------------------------------------------------

def strip_fences(text):
    out, fence = [], False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fence = not fence
            out.append("")
            continue
        out.append("" if fence else line)
    return "\n".join(out)


# A markdown list item is a marker followed by whitespace. Testing only the
# character made `**Resposta: …` — a wrapped continuation written in bold — parse
# as a brand-new bullet, which broke two checks in opposite directions on the same
# file: a roll-up gained a phantom entry with no feature name, and a gray-area
# justification that wrapped became invisible and was reported as "no stated place
# where the answer already lives". Both were false failures on correct roadmaps,
# found by executing the skill rather than by reading this file.
BULLET_RE = re.compile(r"^\s*[-*+]\s")


def bullets(text):
    """Bullet items with their wrapped continuation lines folded in."""
    items, cur = [], ""
    for ln in (text or "").splitlines():
        if BULLET_RE.match(ln):
            if cur:
                items.append(cur)
            cur = ln.strip()
        elif cur and ln.strip():
            cur += " " + ln.strip()
        elif cur:
            items.append(cur)
            cur = ""
    if cur:
        items.append(cur)
    return items


def block(text, heading):
    """Body of a '## Heading', to the next heading of any level. Fence-aware."""
    lines = strip_fences(text).splitlines()
    start = None
    for i, line in enumerate(lines):
        if start is None:
            if line.rstrip().lower() == heading.lower():
                start = i
        elif re.match(r"^#{1,6}\s", line):
            return "\n".join(lines[start + 1:i])
    return "\n".join(lines[start + 1:]) if start is not None else None


# Both separators. decompose-phase.md Step 6 specifies the fields as
# `- **objective** — one sentence.` while the guide's worked example renders them
# as `- Objective: ...`. Accepting only the colon made an entry written in the
# documented form parse to zero fields, and every field check then skipped —
# a roadmap with a forward dependency and a 40-task feature came out green.
FIELD_RE = re.compile(
    r"^\s*[-*]\s*\*{0,2}([A-Za-z][A-Za-z .\-/]*?)\*{0,2}\s*(?::|—|–|\s-\s)\s*(.*)$")


FEATURE_HEADING = re.compile(r"^###\s+`?([A-Za-z0-9][\w.-]*)`?\s*$")


def first_other_heading(text):
    """The first `##` or `###` line that is not a feature entry, as one printable ASCII line (cleaned of control characters, non-ASCII escaped, cut at 60), or None.
    It says what the linter SAW when it expected `### <feature-name>`: `### Gestão de Usuários` and `## auth` are what a person who wrote the roadmap by hand has."""
    for line in text.split("\n"):
        if re.match(r"^#{2,3}\s", line) and not FEATURE_HEADING.match(line):
            clean = re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", line).strip().encode("ascii", "backslashreplace").decode("ascii")
            return clean[:60] + ("..." if len(clean) > 60 else "")
    return None


def parse_features(text):
    """[(name, {field: value}, raw_body)] from '### <name>' sections, in order."""
    lines = strip_fences(text).splitlines()
    feats, cur, body = [], None, []
    for line in lines:
        m = FEATURE_HEADING.match(line)
        if m:
            if cur:
                feats.append((cur, body))
            cur, body = m.group(1), []
        elif re.match(r"^#{1,3}\s", line) and cur:
            feats.append((cur, body))
            cur, body = None, []
        elif cur is not None:
            body.append(line)
    if cur:
        feats.append((cur, body))

    out = []
    for name, body in feats:
        fields, last = {}, None
        for line in body:
            fm = FIELD_RE.match(line)
            # A label Step 6 does not name is not a field — it is a sub-bullet of
            # the field above. Accepting any letters made a question written as
            # `- Qual regra de senha...? status: open` under `- **open questions**`
            # parse as a NEW field, leaving `open questions` empty and the
            # open-question check green on a roadmap full of them. The one real
            # run that escaped did so only because its author happened to prefix
            # every sub-bullet with `(A1)` — a convention no reference prescribes.
            if fm and not any(fm.group(1).strip().lower().startswith(n)
                              for n in KNOWN_FIELDS):
                fm = None
            if fm:
                last = fm.group(1).strip().lower()
                fields[last] = fm.group(2).strip()
            elif last and line.strip().startswith("-"):
                fields[last] = (fields[last] + " | " + line.strip().lstrip("- ")).strip(" |")
        out.append((name, fields, "\n".join(body)))
    return out


def field(fields, *names):
    for n in names:
        for k, v in fields.items():
            if k.startswith(n):
                return v
    return None


# Step 6's field labels, in the spellings `field()` looks up. `name` is
# deliberately not here: the `### ` heading already carries it and no check below
# reads a `- name` line, so an entry whose one English label was that would still
# leave every per-feature check with nothing to read.
KNOWN_FIELDS = ("objective", "scope-unit", "depends", "external contract", "size",
                "task estimate", "tasks", "implicit dimension", "flagged dimension", "open question",
                "needs pre-written context", "needs context", "discharge", "risk tier")


def has_known_field(fields):
    """True when an entry produced at least one label Step 6 names.

    Accepting only the colon used to make the documented `field — value` form
    parse to zero fields. Accepting both separators fixed that half and left the
    other: an entry whose labels are translated parses to a full dict of keys no
    check knows, every `field()` lookup returns None, and the per-feature checks
    then skip or pass on nothing at all. Both halves are the same parse failure,
    and the gate in main() treats them as one."""
    return any(k.startswith(n) for k in fields for n in KNOWN_FIELDS)


def txt_names(path):
    if not os.path.isfile(path):
        return None
    names = []
    with open(path, encoding="utf-8-sig") as fh:
        for line in fh:
            line = line.strip()
            if line and not line.startswith("#"):
                names.append(line)
    return names


# --------------------------------------------------------------------------
# checks
# --------------------------------------------------------------------------

def check_forward_deps(rm, feats):
    seen, bad = [], []
    for name, fields, _ in feats:
        dep = field(fields, "depends on", "depends")
        if dep and dep not in ("—", "-", "none", "None"):
            for d in re.findall(r"`?([a-z0-9]+(?:-[a-z0-9]+)+)`?", dep):
                if d not in seen and any(d == n for n, _, _ in feats):
                    bad.append("%s depends on %s, which is listed after it" % (name, d))
        seen.append(name)
    (ok if not bad else fail)(rm, "no forward dependencies", "\n".join(bad))


def check_duplicate_names(rm, feats, txt):
    names = [n for n, _, _ in feats]
    dups = sorted({n for n in names if names.count(n) > 1})
    if txt:
        dups += sorted({n for n in txt if txt.count(n) > 1 and n not in dups})
    (ok if not dups else fail)(rm, "no name used twice", ", ".join(dups))


def check_task_estimate(rm, feats):
    over, missing = [], []
    for name, fields, _ in feats:
        v = field(fields, "task estimate", "tasks")
        if v is None:
            missing.append(name)
            continue
        m = re.search(r"\d+", v)
        if m and int(m.group(0)) > MAX_TASKS:
            over.append("%s: %s" % (name, m.group(0)))
    if over:
        fail(rm, "task estimate within budget (<=%d)" % MAX_TASKS, "\n".join(over))
    elif missing and len(missing) == len(feats):
        skip(rm, "task estimate within budget", "no feature carries the field")
    else:
        ok(rm, "task estimate within budget (<=%d)" % MAX_TASKS)


def check_discharge(rm, feats, text):
    carriers = [n for n, _, b in feats if DISCHARGE in b]
    loose = [n for n, _, b in feats
             if n not in carriers and re.search(r"discharge\s*:", b, re.I)]
    if loose:
        fail(rm, "discharge line is verbatim",
             "these carry a discharge: line that is not the exact wording: " + ", ".join(loose)
             + "\nthe seed matches it literally — a paraphrase strands the feature")
    else:
        ok(rm, "discharge line is verbatim%s"
           % (" (%d question-only)" % len(carriers) if carriers else ""))


def reads_as_none(v):
    """Whether an `open questions` value means "nothing pending here".

    Exact equality with "none" made `none — <reason>` a failure, and that is a
    shape Step 6 itself prints one field above ("none — originated from `<X>`"),
    so the linter was failing a roadmap for obeying the reference. A `status:`
    marker anywhere on the line means a real question is on it whatever the line
    opens with — which is how check_context_flag already reads this same field,
    and the disagreement between two checks of one field was the bug's shape.
    `\\bnone` and not `startswith`: "None of the roles are named" is a question."""
    v = (v or "").strip()
    if v in ("", "—", "-"):
        return True
    if re.search(r"status\s*:", v, re.I):
        return False
    return re.match(r"none\b", v, re.I) is not None


def check_open_questions(rm, feats, text):
    rollup = block(text, "## Open Questions")
    if rollup is None:
        infield = [n for n, f, _ in feats
                   if not reads_as_none(field(f, "open question"))]
        if infield:
            fail(rm, "open questions roll-up exists",
                 "features carry open questions but there is no `## Open Questions` section: "
                 + ", ".join(infield))
        else:
            ok(rm, "open questions roll-up (none needed)")
        return

    missing = []
    for name, fields, _ in feats:
        v = field(fields, "open question")
        if reads_as_none(v):
            continue
        if name not in rollup:
            missing.append(name)
    # Group by bullet, not by physical line. An entry is free to wrap -- markdown
    # does not care and the reference never asked for one line each -- but reading
    # line by line split a wrapped entry into a fragment holding `status: open`
    # and a fragment holding the feature name, and then failed on the half that
    # named nothing.
    entries = bullets(rollup)
    orphan_status = []
    for entry in entries:
        if re.search(r"status\s*:\s*(open|answered)", entry, re.I):
            if not re.search(r"cross-cutting", entry, re.I):
                named = [n for n, _, _ in feats if n in entry]
                if not named:
                    orphan_status.append(entry[:90])
    detail = []
    if missing:
        detail.append("carried by a feature but absent from the roll-up: " + ", ".join(missing))
    if orphan_status:
        detail.append("roll-up entries naming no feature and not tagged `cross-cutting`:\n  "
                      + "\n  ".join(orphan_status))
    (ok if not detail else fail)(rm, "open questions agree in both directions", "\n".join(detail))


def check_ledger(rm, text, root=None, path=None):
    led = block(text, "## Cross-Cutting Decisions")
    source = rm
    looked_in = None
    if led is None and path:
        # Multi-section keeps the ledger in the index — exactly one per project.
        # Skipping here meant the ledger was never checked at all in that mode,
        # which is the mode where it matters most: every section roadmap defers
        # to it, so an unanswered theme reaches every one of them.
        idx = os.path.join(os.path.dirname(path), "ROADMAP-INDEX.md")
        if os.path.isfile(idx):
            looked_in = sdrlib.rel_shown(idx, root or os.path.dirname(path))
            with open(idx, encoding="utf-8") as fh:
                led = block(fh.read(), "## Cross-Cutting Decisions")
            source = looked_in
    if led is None:
        if looked_in:
            # The index is right there and was read. Saying "no index beside it"
            # was simply false, and this is not a file that could not be parsed:
            # it is a mandatory block that exists nowhere, which is what
            # check_coverage warns about in the same situation.
            warn(rm, "cross-cutting ledger",
                 "no `## Cross-Cutting Decisions` here, and none in %s either — "
                 "multi-section keeps exactly one per project, in the index, and "
                 "every section roadmap defers to it" % looked_in)
        else:
            skip(rm, "cross-cutting ledger", "no block here and no index beside it")
        return
    if source != rm:
        record("ok", rm, "cross-cutting ledger read from %s" % source)
    rows = [l for l in led.splitlines()
            if l.strip().startswith("|") and not re.match(r"^\s*\|[\s|:-]+\|\s*$", l)]
    rows = [r for r in rows if not re.search(r"\bTheme\b", r, re.I)]
    # decompose-phase Step 7a: a decision that passes the three tests but matches
    # no rubric theme gets a `project-specific` row. It obeys every other rule but
    # is not one of the nine, so counting it against them reports a false surplus.
    extra = [r for r in rows if re.search(r"project-specific", r, re.I)]
    rows = [r for r in rows if r not in extra]
    # `extra` leaves the theme count but NOT the pairing guard below: a
    # project-specific row left `not decided` still needs its `cross-cutting`
    # entry, or the decision the sweep surfaced has no question anywhere.
    paired = rows + extra
    states = {"decided": 0, "n/a": 0, "not decided": 0, "deferred": 0}
    for r in rows:
        states[row_state(r)] += 1
    if not rows:
        warn(rm, "cross-cutting ledger has one row per theme",
             "the block is present but no table rows were found")
        return
    summary = "%d rubric rows: %d decided, %d N/A, %d not decided, %d deferred%s" % (
        len(rows), states["decided"], states["n/a"], states["not decided"], states["deferred"],
        " (+%d project-specific)" % len(extra) if extra else "")
    if len(rows) != RUBRIC_THEMES:
        warn(rm, "cross-cutting ledger has one row per theme",
             summary + " — the nine themes are this skill's own rubric (decompose-phase Step 7a), which has %d; a "
                       "roadmap with another count is reported, never enforced blindly, so check before treating this "
                       "as wrong." % RUBRIC_THEMES)
    else:
        ok(rm, "cross-cutting ledger has one row per theme (%s)" % summary)

    unresolved = []
    rollup = block(text, "## Open Questions") or ""

    # When the ledger came from the index, the question it points at lives in
    # whichever SECTION roadmap owns the affected features — one file, not this
    # one. Searching only `text` failed five section roadmaps of a correct
    # multi-section project on one defect that was not theirs: the index row
    # even said "see the ... entry in docs/ROADMAP-notif.md". A gate that reddens
    # on correct output teaches people to stop reading it, which is the same
    # damage as an empty green pointed the other way.
    if source != rm and path:
        for sib in sorted(sdrlib.names_matching(os.path.dirname(path), "ROADMAP*.md")):
            if os.path.abspath(sib) == os.path.abspath(path):
                continue
            try:
                with open(sib, encoding="utf-8") as fh:
                    rollup += "\n" + (block(fh.read(), "## Open Questions") or "")
            except OSError:
                continue
    for r in paired:
        if row_state(r) == "not decided":
            theme = r.strip("| ").split("|")[0].strip()
            # Same bullet-grouping the roll-up check uses. Splitting on physical
            # lines here made a wrapped entry invisible to one check and visible
            # to the other, on the same file.
            entries = bullets(rollup)
            hit = [e for e in entries
                   if theme and theme.lower() in e.lower() and "cross-cutting" in e.lower()]
            if not hit:
                unresolved.append("%r has a `not decided` row with no `cross-cutting` entry "
                                  "naming it in `## Open Questions`" % theme)
            elif not any("affects:" in l.lower() for l in hit):
                unresolved.append("%r has a `cross-cutting` entry with no `affects:` line" % theme)
    (ok if not unresolved else fail)(rm, "every `not decided` row has its question",
                                     "\n".join(unresolved))


def decision_cell(row):
    """The decision column of a ledger row, lowercased.

    A row's state used to be read from the WHOLE row, which meant prose anywhere
    in it could set the state. A run amending two rows explained the change by
    quoting the other states' wording -- "this row was `not decided` until wave 2"
    -- and both genuinely decided rows were reclassified as undecided, failing a
    check on a correct roadmap. The state lives in the decision column; read it
    there.
    """
    cells = [c.strip() for c in row.strip().strip("|").split("|")]
    return (cells[1] if len(cells) > 1 else row).lower()


def row_state(row):
    """`decided` | `n/a` | `not decided` | `deferred`, from how the cell OPENS.

    The three non-decided states are conventions that begin the cell -- Step 7a
    writes `not decided (...)`, `N/A because ...`, ``deferred to feature `x` ``.
    Matching them anywhere inside it lets a decided row that merely mentions one
    ("the rule that was deferred to feature `y` was absorbed here") be read as
    that state. Anchor to the start and the mention is just prose.
    """
    cell = decision_cell(row).lstrip("*_ `")
    for state, opener in (("deferred", "deferred to feature"),
                          ("not decided", "not decided"),
                          ("n/a", "n/a because")):
        if cell.startswith(opener):
            return state
    return "decided"


def check_disjoint(rm, text, feats):
    gray = block(text, "## Expected Gray Areas")
    rollup = block(text, "## Open Questions")
    if gray is None or rollup is None:
        skip(rm, "gray areas and open questions are disjoint", "one of the two blocks is absent")
        return
    gl = [l.strip(" -*") for l in bullets(gray)]
    # A shared PHRASE, not four scattered long words. Bag-of-words overlap flagged
    # a correct line whose four "matches" were two halves of the feature's own slug
    # — which appears in both blocks by construction — plus two ordinary words of
    # the source language. The agent that hit it rewrote a correct gray-area line to
    # get past the warning, which is the damage a false red does: it does not just
    # mislead, it invites someone to repair what was already right.
    names = {n.lower() for n, _, _ in feats}
    name_words = {w for n in names for w in re.split(r"[^a-z]+", n) if len(w) > 3}
    def content(t):
        """Content words only, in order — the same filter on both sides, or a run
        from one never matches the other because a stopword sits between them."""
        flatten = re.sub(r"\s+", " ", re.sub(r"[^a-z ]", " ", t.lower()))
        return [w for w in flatten.split() if len(w) > 3 and w not in name_words]

    flat = " ".join(content(rollup))
    overlap = []
    for line in gl:
        words = content(line)
        # Any run of six consecutive content words appearing verbatim in the roll-up.
        # Six is long enough that no two independently written sentences share one.
        if any(" ".join(words[i:i + 6]) in flat for i in range(max(0, len(words) - 5))):
            overlap.append(line[:90])
    (ok if not overlap else warn)(rm, "gray areas and open questions are disjoint",
                                  "these look like they appear in both:\n  " + "\n  ".join(overlap)
                                  if overlap else "")


# The skill writes its output in the source document's language (scope-phase's
# carve-out keeps only names and headings in English), so these have to read
# more than English or the check silently passes every non-English roadmap.
MISFILED = re.compile(
    r"feature[- ]local|local (?:a|à|de) (?:uma )?feature|"
    r"cheap to reverse|barato (?:de|para) reverter|f[aá]cil de reverter|"
    r"barato de revertir|local a una feature|"
    r"test 2|test 3|teste 2|teste 3|prueba 2|prueba 3", re.I)
# Deliberately broad: a false accusation here costs more than a missed line,
# because the fix it suggests is to move a question into the loop's sweep.
LIVES_IN = re.compile(
    r"\bcode\b|\bconfig|convention|default|documented|"
    r"c[oó]digo|configura|conven[cç]|padr[aã]o|documenta|"
    r"biblioteca|library|librer[ií]a|schema|migration", re.I)


def check_gray_area_reasons(rm, text):
    """Step 7b: failing test 1 is the only route into this block.

    `feature-local` and `cheap to reverse` are the routing tests, not reasons to
    file something here — a decision only the user can make that happens to be
    small belongs in its feature's `open questions`, which the loop gate sweeps.
    This block is swept by nothing, so a user-only decision parked here gets a
    default with no one asked, which is rule 1's silent default relabelled."""
    gray = block(text, "## Expected Gray Areas")
    if gray is None:
        skip(rm, "gray-area lines say where the answer already lives", "no such block")
        return
    lines = bullets(gray)
    if not lines:
        skip(rm, "gray-area lines say where the answer already lives", "block present but empty")
        return
    misfiled = [l[:100] for l in lines if MISFILED.search(l)]
    silent = [l[:100] for l in lines if not MISFILED.search(l) and not LIVES_IN.search(l)]
    detail = []
    if misfiled:
        detail.append("reason is a routing test, not test 1 — these belong in the feature's "
                      "`open questions`:\n  " + "\n  ".join(misfiled))
    if silent:
        detail.append("no stated place where the answer already lives:\n  " + "\n  ".join(silent))
    (ok if not detail else fail)(rm, "gray-area lines say where the answer already lives",
                                 "\n".join(detail))


def check_coverage(rm, text):
    # Falling back to the whole file when there is no `## Coverage` heading used
    # to be silent, and silence here reads as a pass: any sentence of prose
    # saying "uncovered: none" satisfied the check, while the real table said
    # otherwise. Where this script cannot scope a read it says so instead --
    # decompose-phase.md promises exactly that.
    body = block(text, "## Coverage")
    scoped = body is not None
    m = re.search(r"uncovered:\s*(\w+)", body if scoped else text, re.I)
    if not m:
        warn(rm, "coverage closes with `uncovered: none`",
             "no `uncovered:` line found — decompose-phase Step 8 requires one")
    elif m.group(1).lower() != "none":
        fail(rm, "coverage closes with `uncovered: none`", "reads `uncovered: %s`" % m.group(1))
    elif scoped:
        ok(rm, "coverage closes with `uncovered: none`")
    else:
        warn(rm, "coverage closes with `uncovered: none`",
             "no `## Coverage` heading — the `uncovered:` line was matched anywhere in the file, so "
             "this pass is not scoped to the coverage table. decompose-phase Step 8's output shape "
             "names that heading.")


def check_context_flag(rm, feats):
    wrong = []
    for name, fields, _ in feats:
        flagv = field(fields, "needs pre-written context", "needs context")
        if flagv is None:
            continue
        # The same label spellings derive_tier() reads: a check that reads fewer failed a
        # correct roadmap whose entries said `flagged dimensions` (found in 3.29.0's run).
        dims = (field(fields, "implicit dimension", "flagged dimension") or "none").lower()
        oq = (field(fields, "open question") or "none").lower()
        expect = ("none" not in dims and dims.strip() not in ("", "—", "-")) \
            or re.search(r"status\s*:\s*open", oq) is not None
        got = flagv.strip().lower().startswith("y")
        if expect != got:
            wrong.append("%s: reads %r, but dimensions=%r and open question present=%s"
                         % (name, flagv.strip(), dims[:40],
                            bool(re.search(r"status\s*:\s*open", oq))))
    if not any(field(f, "needs pre-written context", "needs context") for _, f, _ in feats):
        skip(rm, "`needs pre-written context.md` is derived correctly", "no feature carries it")
    else:
        (ok if not wrong else fail)(rm, "`needs pre-written context.md` is derived correctly",
                                    "\n".join(wrong))


# The risk-tier floor (decompose-phase.md Step 6). Measured on the one project
# with per-feature attempt counts (146 features, a real project,
# 2026-09-28): Large size was the strongest predictor of rework (3.18 vs 2.25
# attempts), concurrency next. Auth and payments did NOT predict rework there;
# they are A because a missed defect in them is the unrecoverable direction of
# error, not because they were retried more. State transitions and external calls
# stay B: in that data they separated little once size was accounted for.
TIER_A_SIZES = ("large", "complex")
TIER_A_DIMS = ("concurren", "auth", "payment")
TIER_RANK = {"C": 0, "B": 1, "A": 2}


def derive_tier(fields):
    """(tier, reason) — the floor Phase 2 may raise with a reason and never lower."""
    size = (field(fields, "size") or "").strip().lower()
    dims_raw = field(fields, "implicit dimension", "flagged dimension", "dimension")
    dims = (dims_raw or "").lower()
    consumed = field(fields, "external contract") or "none"
    if any(size.startswith(s) for s in TIER_A_SIZES):
        return "A", "size %s" % size.split()[0]
    hit = [d for d in TIER_A_DIMS if d in dims]
    if hit:
        return "A", "dimension %s" % ", ".join(hit)
    # A field that could not be read is not a field that says "none" (CLAUDE.md
    # lesson 6): C is the least verification, so it needs positive evidence.
    if dims_raw is None or not size:
        return "B", "no readable %s field, so it cannot be C" % ("dimensions" if dims_raw is None else "size")
    if reads_as_none(dims) and reads_as_none(consumed):
        return "C", "no implicit dimension, consumes no contract, not Large"
    return "B", "has a dimension or consumes a contract, none of them an A trigger"


def stated_tier(fields):
    """(tier letter or None, raised-with-reason: bool) from the entry's own field."""
    v = (field(fields, "risk tier") or "").strip()
    m = re.match(r"`?([ABC])`?\b", v)
    if not m:
        return None, False
    return m.group(1), re.search(r"raised\b.*\S", v[m.end():], re.I) is not None


def check_tiers(rm, feats):
    below, unexplained, absent = [], [], []
    for name, fields, _ in feats:
        floor, why = derive_tier(fields)
        got, raised = stated_tier(fields)
        if got is None:
            absent.append(name)
        elif TIER_RANK[got] < TIER_RANK[floor]:
            below.append("%s: states %s, floor is %s (%s)" % (name, got, floor, why))
        elif TIER_RANK[got] > TIER_RANK[floor] and not raised:
            unexplained.append("%s: states %s above its floor %s with no `raised ...` reason" % (name, got, floor))
    if len(absent) == len(feats):
        skip(rm, "each feature's risk tier is at or above its floor",
             "no feature carries `risk tier` (a roadmap older than 3.24.0); feature-brief.py derives it")
        return
    (ok if not below else fail)(rm, "each feature's risk tier is at or above its floor", "\n".join(below))
    (ok if not unexplained else fail)(rm, "a tier raised above its floor says why", "\n".join(unexplained))
    (ok if not absent else fail)(rm, "every feature carries a risk tier", "missing: " + ", ".join(absent))


def check_txt_agreement(rm, feats, txt, txt_path):
    if txt is None:
        fail(rm, "build-order .txt agrees with the roadmap",
             "%s is missing — the seed counts its lines to compute progress" % txt_path)
        return
    names = [n for n, _, _ in feats]
    only_txt = [n for n in txt if n not in names]
    only_md = [n for n in names if n not in txt]
    detail = []
    if only_txt:
        detail.append("in the .txt but not a `### ` entry: " + ", ".join(only_txt))
    if only_md:
        detail.append("a `### ` entry but not in the .txt: " + ", ".join(only_md))
    # The names both files carry keep one order even when the two sets differ: a superseded entry missing from the .txt (or a name only one of
    # them has) must not mask a swap, because the .txt is what the seed walks and a feature listed before its dependency is built on nothing.
    # Each name once (a name listed twice is check_duplicate_names' finding, not an order): two lists that differ only in length would otherwise
    # leave no first differing pair to name.
    common_txt = list(dict.fromkeys(n for n in txt if n in names))
    common_md = list(dict.fromkeys(n for n in names if n in txt))
    if not detail and txt != names:
        detail.append("same names, different order — the .txt is the build order the seed walks")
    elif common_txt != common_md:
        i = next((k for k, (a, b) in enumerate(zip(common_txt, common_md)) if a != b), None)
        if i is not None:
            detail.append("the names both carry are in another order: the .txt lists %s before %s, the `### ` entries list %s first — "
                          "the .txt is the build order the seed walks" % (common_txt[i], common_md[i], common_md[i]))
    (ok if not detail else fail)(rm, "build-order .txt agrees with the roadmap", "\n".join(detail))


TXT_DEPS = "no name in the build-order .txt before one it depends on"


def check_txt_deps(rm, feats, txt, txt_path):
    """The build order the seed, the /loop and the pipelines walk is the .txt, not the `### ` order check_forward_deps judges: a feature listed in the .txt
    before one it depends on is built on nothing (the loop's brief even says the dependency is "already built"). Judged on the .txt, every pair listed;
    a dependency the .txt does not carry is check_txt_agreement's finding, not this one."""
    if txt is None:
        skip(rm, TXT_DEPS, "%s is missing (the agreement check fails on it)" % txt_path)
        return
    first, last = {}, {}
    for i, n in enumerate(txt):
        first.setdefault(n, i)
        last[n] = i
    bad = []
    for name, fields, _ in feats:
        dep = field(fields, "depends on", "depends")
        if name not in first or not dep or dep in ("—", "-", "none", "None"):
            continue
        for d in re.findall(r"`?([a-z0-9]+(?:-[a-z0-9]+)+)`?", dep):
            # the dependency's LAST line against the dependent's FIRST: a second copy of the dependency above the dependent does not satisfy it
            if d in last and last[d] > first[name] and "%s lists %s before %s, which it depends on" % (txt_path, name, d) not in bad:
                bad.append("%s lists %s before %s, which it depends on" % (txt_path, name, d))
    (ok if not bad else fail)(rm, TXT_DEPS, "\n".join(bad))


# decompose-phase.md's size bullet: the answer to a re-raised single-vs-multi
# question is recorded on a plain line between the H1 and `## Status`, the one
# spot no other reader rewrites. Without it "asked the user and they confirmed"
# and "never asked" produce the same warning forever. Only an answer silences the
# warning: `single-section confirmed` or `switched to multi-section`. A line that
# records the question as `not answered` (nobody could answer: Step 8 keeps the
# mode and says so), or any other wording, keeps the warning on, because nobody
# has acknowledged the size.
SIZE_ACK = re.compile(r"^size re-raised\b[^\n:]*:\s*(?:single-section confirmed|switched to multi-section)\b", re.M | re.I)

# Roughly 230 tokens per feature over roughly 900 of fixed overhead, regressed
# against real roadmaps; decompose-phase.md's size bullet states the same two
# numbers and must move with this one.
TOKENS_PER_FEATURE = 230


def check_size(rm, text):
    # len/4, not words*1.3. Measured against tiktoken on four generated roadmaps,
    # words*1.3 ran ~31% low and put a 2,484-token file in the clear; len/4
    # classified all four correctly.
    tokens = len(text) // 4
    if tokens >= ACT_TOKENS and SIZE_ACK.search(text):
        ok(rm, "roadmap size (~%d tokens — oversize acknowledged)" % tokens)
    elif tokens >= ACT_TOKENS:
        warn(rm, "roadmap size", "~%d tokens — past the %d mark where decompose-phase re-raises "
             "the single-vs-multi question. The `/loop` prompt names this file as spec source for "
             "every feature it builds." % (tokens, ACT_TOKENS))
    elif tokens >= WARN_TOKENS:
        warn(rm, "roadmap size", "~%d tokens — approaching the %d mark (roughly %d more features)"
             % (tokens, ACT_TOKENS, max(1, (ACT_TOKENS - tokens) // TOKENS_PER_FEATURE)))
    else:
        ok(rm, "roadmap size (~%d tokens)" % tokens)


def check_global_names(root, all_feats):
    seen, dups = {}, []
    for rm, feats in all_feats.items():
        for name, _, _ in feats:
            if name in seen and seen[name] != rm:
                dups.append("%s appears in both %s and %s" % (name, seen[name], rm))
            seen[name] = rm
    spec = os.path.join(root, "specs")
    orphan = []
    if os.path.isdir(spec):
        for d in sorted(os.listdir(spec)):
            if os.path.isdir(os.path.join(spec, d)) and d not in seen:
                orphan.append(d)
    rm = "(project)"
    (ok if not dups else fail)(rm, "feature names are globally unique", "\n".join(dups))
    if orphan:
        warn(rm, "every built feature is still named by a roadmap",
             "these have a `specs/<name>/` directory but appear in no roadmap: "
             + ", ".join(orphan)
             + "\nrule 6 freezes a name once `specs/<name>/` exists — a rename makes verified work "
               "look unbuilt")
    elif os.path.isdir(spec):
        ok(rm, "every built feature is still named by a roadmap")


# --------------------------------------------------------------------------

# 3.47.0, from a real project: a section slugged `history` is docs/ROADMAP-history.md, which differs from the log
# status-block.py appends to (docs/roadmap-history.md) only by case. On Windows and macOS those are one file, and
# the log is written into the roadmap. The same holds for a section slugged `index` and docs/ROADMAP-INDEX.md.
# Names the skill owns, lowercased, with the spelling it writes them in.
OWNED_NAMES = {"roadmap-history.md": ("roadmap-history.md", "the log status-block.py appends to"),
               "roadmap-index.md": ("ROADMAP-INDEX.md", "the index")}


def _slug_of(name):
    m = re.fullmatch(r"ROADMAP-(.+)\.md", name, re.I)
    return m.group(1).lower() if m else None


def _frozen(root, name):
    """A section's slug is its features' prefix, and a built feature's name is frozen (rule 6): once a directory
    under specs/ starts with `<slug>-`, renaming the section is no longer an answer."""
    slug = _slug_of(name)
    spec = os.path.join(root, "specs")
    return bool(slug) and os.path.isdir(spec) and any(d.lower().startswith(slug + "-") for d in os.listdir(spec))


def git_docs_names(root):
    """Native Windows only (addendum C.2 (b)): the top-level names under docs/ that git holds, from `git ls-files -z -- docs/` (hooks off,
    main has scrubbed git's environment); None when git does not answer (not a work tree, an exit that is not 0, git that cannot start)."""
    try:
        r = sdrlib.git(root, "ls-files", "-z", "--", "docs/")
    except sdrlib.SdrExit:
        return None
    if r.rc != 0:
        return None
    return {p.split("/")[1] for p in r.out.decode("utf-8", "surrogateescape").split("\0") if p.startswith("docs/") and p.split("/")[1]}


WINDOWS_NAMES = "every feature and section name can be a directory on native Windows"


def check_windows_names(root, all_feats, paths):
    """D3 (addendum I), on every system (#43: a project planned on Linux learns of `nul` before anyone opens it on Windows): a feature name
    or a section slug that Windows cannot create as a directory (a trailing dot or space, a device name such as `nul`, a forbidden
    character) is a WARNING, never a failure: the exit code and the failure count are those the run had without it."""
    lines = []
    for path in paths:
        shown = sdrlib.rel_shown(path, root)  # the key main gave this roadmap in all_feats
        base = os.path.basename(path)
        names = [base[len("ROADMAP-"):-3]] if base.startswith("ROADMAP-") and base.endswith(".md") else []
        names += [n for n, _f, _b in all_feats.get(shown, [])]
        for name in names:
            problem = sdrlib.win_name_problem_any(name)
            if problem:
                lines.append("%s (%s): %s; a Windows clone cannot hold specs/%s/: rename it while nothing is built under it" % (name, shown, problem, name))
    if lines:
        warn("(project)", WINDOWS_NAMES, "\n".join(lines))
    else:
        ok("(project)", WINDOWS_NAMES)


def windows_case(path, root):
    """The exit-2 line for a file read by its fixed name whose name on disk is spelled in another case (addendum C.2 (b)): native Windows
    opens `Roadmap.txt` when `roadmap.txt` is asked for, and git holds the other spelling. Reached only where sdrlib.exact_name said no,
    which it never says on POSIX."""
    folder, want, on_disk = sdrlib.case_mismatch(path, root) or (os.path.dirname(path), os.path.basename(path), os.path.basename(path))
    return "windows-case: %s is not spelled %s; Windows matches names regardless of case and git does not: type the name as it is spelled on disk, or rename it with git mv" % (
        sdrlib.rel_shown(os.path.join(folder, on_disk), root), want)


def check_case_collisions(root):
    """A WARNING, never a failure. The two names can only both exist on a case-sensitive filesystem, where nothing
    is broken; the damage is on a Windows or macOS clone. 3.47.0 made it a failure while the slug could still be
    renamed, and the independent review of 3.47.0 executed what that does in manager mode: the decomposer must
    reach 0 failed, the check is project-wide, so one unbuilt `history` section blocked every other section's
    decomposition. The owner's own report asked for a warning."""
    docs = os.path.join(root, "docs")
    rm = "(project)"
    names = sorted(os.listdir(docs)) if os.path.isdir(docs) else []
    unseen = None
    if sdrlib.WINDOWS:  # addendum C.2 (b): the disk keeps one of two names that differ by case; git holds both
        held = git_docs_names(root)
        if held is None:
            unseen = "a case clash git holds cannot be seen on native Windows outside a git repository"
        else:
            names = sorted(set(names) | held)
    groups = {}
    for n in names:
        groups.setdefault(n.lower(), []).append(n)
    clash = [g for g in groups.values() if len(g) > 1]
    clashed = {n for g in clash for n in g}
    latent = [[n] for n in names if n.lower() in OWNED_NAMES and n != OWNED_NAMES[n.lower()][0] and n not in clashed]
    found = clash + latent
    if not found:
        if unseen:  # native Windows, git not answering: never the ok line
            warn(rm, "no file of docs/ can be read as another one on Windows or macOS", unseen)
            return
        ok(rm, "no file of docs/ can be read as another one on Windows or macOS")
        return
    frozen = any(_frozen(root, n) for g in found for n in g)
    warn(rm, "no file of docs/ can be read as another one on Windows or macOS",
         "\n".join("docs/" + "  and  docs/".join(g) + ("" if len(g) > 1 else "  (differs only by case from docs/%s, %s)"
                    % (OWNED_NAMES[g[0].lower()][0], OWNED_NAMES[g[0].lower()][1])) for g in found)
         + "\nOn Windows and macOS these are one file: a clone there keeps only one of them, and the log is appended "
           "into the roadmap. Nothing is wrong on Linux or WSL. "
         + ("A feature is already built under that slug, which freezes it (rule 6): the project stays on a "
            "case-sensitive filesystem." if frozen else
            "Nothing is built under that slug yet: renaming the section now (index-phase.md Step 2) avoids it for good."))


def selftest():
    import tempfile
    failures = []

    def expect(name, cond):
        if name in {case for _f, case in sdrlib.NOT_RUN}:  # addendum B.1a item 2: a case that said it did not run prints no ok line
            if not cond:
                print("  FAIL %s -- a case that said NOT RUN went on and failed" % name)
                failures.append(name)
            return
        print(("  ok   " if cond else "  FAIL ") + name)
        if not cond:
            failures.append(name)
    made = []  # every directory this selftest makes with mkdtemp; none may be left at its end (never a glob of the temporary folder)
    tmp = tempfile.mkdtemp(prefix="check-roadmap-selftest-")
    made.append(tmp)
    try:
        def run(files, built=(), repo=False, held=False):
            """`repo`: the tree is a git repository (git init inside sdrlib.git_isolation), so on native Windows the collision check's git
            names answer (addendum C.2 (b)); `held`: every name of `files` is also committed with its exact spelling through the index
            (sdrlib.commit_paths), as a Windows clone of a repository holding both spellings has them while its disk keeps one."""
            d = os.path.join(tmp, "p%d" % len(os.listdir(tmp)))
            os.makedirs(os.path.join(d, "docs"))
            for f in files:
                open(os.path.join(d, "docs", f), "w", encoding="utf-8", newline="\n").close()
            for f in built:
                os.makedirs(os.path.join(d, "specs", f))
            del RESULTS[:]
            if not (repo or held):
                check_case_collisions(d)
                return {r[2]: r[0] for r in RESULTS}
            with sdrlib.git_isolation(tmp):  # the ceiling: no repository above tmp is asked
                for args in (("init", "-q"), ("config", "user.name", "t"), ("config", "user.email", "t@t"), ("config", "commit.gpgsign", "false")):
                    if sdrlib.git(d, *args).rc != 0:
                        raise RuntimeError("git %s failed in %s" % (args[0], d))
                if held:
                    sdrlib.commit_paths(d, {"docs/" + f: b"" for f in files}, "refs/heads/main", "the docs names, each spelled exactly")
                check_case_collisions(d)
            return {r[2]: r[0] for r in RESULTS}
        C = "no file of docs/ can be read as another one on Windows or macOS"
        detail = lambda: next((r[3] for r in RESULTS if r[2] == C), "")
        got = run(["ROADMAP-INDEX.md", "ROADMAP-auth.md", "roadmap-auth.txt", "roadmap-history.md"], repo=True)  # a repository: see run()
        expect("a normal tree passes", got == {C: "ok"})
        # addendum C.2 (d): the four cases that write two names differing only by case need a case-sensitive disk (Windows keeps one name);
        # each has a twin on every OS that also commits both names, so git holds them whatever the disk kept.
        CI = "case-insensitive file system"
        TWIN = " (the names git holds; the disk keeps what it can)"
        name = "the log and a section slugged history, both present, WARN and never fail (a failure blocks manager mode)"
        if not sdrlib.posix_only(CI, name):
            got = run(["ROADMAP-INDEX.md", "roadmap-history.md", "ROADMAP-history.md"])
            expect("the log and a section slugged history, both present, WARN and never fail (a failure blocks manager mode)",
                   got == {C: "warn"} and "renaming the section now" in detail())
        got = run(["ROADMAP-INDEX.md", "roadmap-history.md", "ROADMAP-history.md"], held=True)
        expect(name + TWIN, got == {C: "warn"} and "renaming the section now" in detail())
        name = "with a feature built under that slug it still only warns, and says the slug is frozen"
        if not sdrlib.posix_only(CI, name):
            got = run(["ROADMAP-INDEX.md", "roadmap-history.md", "ROADMAP-history.md"], built=["history-list"])
            expect("with a feature built under that slug it still only warns, and says the slug is frozen",
                   got == {C: "warn"} and "freezes it" in detail())
        got = run(["ROADMAP-INDEX.md", "roadmap-history.md", "ROADMAP-history.md"], built=["history-list"], held=True)
        expect(name + TWIN, got == {C: "warn"} and "freezes it" in detail())
        got = run(["ROADMAP-INDEX.md", "ROADMAP-history.md"])
        expect("a section slugged history before any log exists warns", got == {C: "warn"} and "the log status-block.py appends to" in detail())
        name = "a section slugged index next to the index warns"
        if not sdrlib.posix_only(CI, name):
            got = run(["ROADMAP-INDEX.md", "ROADMAP-index.md"])
            expect("a section slugged index next to the index warns", got == {C: "warn"})
        got = run(["ROADMAP-INDEX.md", "ROADMAP-index.md"], held=True)
        expect(name + TWIN, got == {C: "warn"})
        got = run(["ROADMAP-index.md"])
        expect("a section slugged index with no index yet warns", got == {C: "warn"})
        got = run(["ROADMAP-INDEX.md", "ROADMAP-histories.md", "roadmap-history.md"], built=["histories-a"], repo=True)  # a repository: see run()
        expect("a slug that only starts like history is fine", got == {C: "ok"})
        name = "any two names that differ only by case warn"
        if not sdrlib.posix_only(CI, name):
            got = run(["Process.md", "process.md"])
            expect("any two names that differ only by case warn", got == {C: "warn"})
        got = run(["Process.md", "process.md"], held=True)
        expect(name + TWIN, got == {C: "warn"})

        # P-3: the three cases of the Spec Kit layout and of the shorter discharge literal.
        d = os.path.join(tmp, "frozen")
        os.makedirs(os.path.join(d, "specs", "auth-login"))
        os.makedirs(os.path.join(d, "docs"))
        expect("a tree with specs/auth-login freezes the slug auth",
               _frozen(d, "ROADMAP-auth.md") and not _frozen(d, "ROADMAP-billing.md"))
        d = os.path.join(tmp, "orphan")
        os.makedirs(os.path.join(d, "specs", "nobody-named-me"))
        del RESULTS[:]
        check_global_names(d, {"docs/ROADMAP.md": [("auth-login", {}, "")]})
        warned = [r for r in RESULTS if r[0] == "warn" and "specs/<name>/" in r[3] and "nobody-named-me" in r[3]]
        expect("a specs directory named in no roadmap warns", len(warned) == 1)
        expect("the orphan warning says what it found, in the words a person acts on: the directory, under specs/<name>/, and the name",
               len(warned) == 1 and warned[0][3].splitlines()[0]
               == "these have a `specs/<name>/` directory but appear in no roadmap: nobody-named-me")
        d = os.path.join(tmp, "orphan-other")
        old_dir = ".zz-not-specs"  # a directory that is not `specs/`, with the same shape under it
        os.makedirs(os.path.join(d, old_dir, "features", "left-over"))
        del RESULTS[:]
        check_global_names(d, {"docs/ROADMAP.md": [("auth-login", {}, "")]})
        expect("a directory that is not specs/ is not read: no warning, no ok about built features",
               [r for r in RESULTS if r[0] == "warn"] == [] and not any("built feature" in r[2] for r in RESULTS))
        del RESULTS[:]
        check_discharge("docs/ROADMAP.md", [("auth-login", {}, "- **tasks** — 0\n- discharge: no code — answered open question\n")], "")
        expect("a roadmap carrying only the short discharge literal passes",
               [r[0] for r in RESULTS] == ["ok"] and "1 question-only" in RESULTS[0][2])
        del RESULTS[:]
        # The literal is read by the seed and by decompose-phase.md as one string: the reference this script's own skill ships must
        # carry it (the shorter literal is a substring of the longer one, so either wording of that file passes).
        ref = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "references", "decompose-phase.md")
        try:
            with open(ref, encoding="utf-8") as fh:
                ref_text = fh.read()
        except OSError:
            ref_text = ""  # not found is a failure here, never a skip
        expect("the discharge literal is a string references/decompose-phase.md carries", DISCHARGE in ref_text)
        # P-F24: a roadmap the linter cannot judge is a failure, and one it cannot read is "could not run" (2), no traceback.
        me = os.path.abspath(__file__)

        def cli(content, name="ROADMAP.md"):
            d = os.path.join(tmp, "c%d" % len(os.listdir(tmp)))
            os.makedirs(os.path.join(d, "docs"))
            with open(os.path.join(d, "docs", name), "wb") as fh:
                fh.write(content)
            p = subprocess.run([sys.executable, "-B", me, "--root", d], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, timeout=120)
            return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")
        rc, out, err = cli(b"")
        expect("an empty ROADMAP.md fails (exit 1, one failure, no skip), never '0 failed'",
               rc == 1 and "1 failed" in out and "0 skipped" in out and "0 failed" not in out)
        rc, out, err = cli(b"# Project\n\nprose only\n")
        expect("a file with no feature entry fails the same way", rc == 1 and "at least one `### <feature-name>` entry" in out)
        rc, out, err = cli("### Gest\u00e3o de Usu\u00e1rios\n- **objective** x\n".encode("utf-8"))
        expect("a heading that is not an ASCII slug fails and says what it saw and the shape it expects (the detail line is ASCII)",
               rc == 1 and "`### <feature-name>`" in out and "ASCII slug" in out and "`### Gest\\xe3o de Usu\\xe1rios`" in out and "does not match" in out and out.split("does not match", 1)[1].split("Nothing could", 1)[0].isascii())
        rc, out, err = cli(b"## auth\n- **objective** x\n")
        expect("a `##` heading is named as the first that does not match", rc == 1 and "does not match: `## auth`" in out)
        rc, out, err = cli(b"### " + b"a" * 30 + b" b\x01\x1b[31m" + b"c" * 60 + b"\n")
        expect("a long heading with control characters is cleaned and cut at 60", rc == 1 and "\x1b" not in out and "\x01" not in out and "c" * 18 + "...`" in out and "c" * 19 not in out and "does not match: `### aaaa" in out)
        rc, out, err = cli(b"# Project\n\nprose only\n")
        expect("with no `##` or `###` heading at all it says so", rc == 1 and "No `##` or `###` heading was found" in out)
        rc, out, err = cli(b"### auth\n- **objective** \xff\xfe\x80 bytes\n")
        expect("a non-UTF-8 roadmap is 'could not run' (exit 2), a plain line, no traceback",
               rc == 2 and "Traceback" not in err and "cannot read docs/ROADMAP.md" in err and out == "")
        name = "a roadmap side file under a folder spelled in another case is exit 2 windows-case naming the folder"  # #41
        if not sdrlib.windows_only("case-sensitive file system", name):
            d = os.path.join(tmp, "folder-case")
            os.makedirs(os.path.join(d, "Docs"))
            for f, body in (("ROADMAP.md", "### app-one\n- Objective: one thing\n"), ("roadmap.txt", "app-one\n")):
                with open(os.path.join(d, "Docs", f), "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(body)
            p = subprocess.run([sys.executable, "-B", me, "--root", d], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, timeout=120)
            expect(name, p.returncode == 2 and "windows-case: Docs is not spelled docs; " in p.stderr.decode("utf-8", "replace"))

        def lint(files):
            d = os.path.join(tmp, "t%d" % len(os.listdir(tmp)))
            os.makedirs(os.path.join(d, "docs"))
            for name, body in files.items():
                with open(os.path.join(d, "docs", name), "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(body)
            p = subprocess.run([sys.executable, "-B", me, "--root", d], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, timeout=120)
            return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")
        entry = "### app-one\n- Objective: one thing\n"
        rc, out, err = lint({"ROADMAP-app.md": entry, "roadmap-history.md": "# Roadmap history\n\n## 2026-10-01 - a run\n\nnarrative\n"})
        expect("a section roadmap beside docs/roadmap-history.md: only the roadmap is linted",
               rc in (0, 1) and "docs/ROADMAP-app.md" in out.splitlines() and "roadmap-history" not in out and "Traceback" not in err)
        rc, out, err = lint({"ROADMAP-app.md": entry, "ROADMAP-INDEX.md": "# Index\n", "roadmap-app.txt": "app-one\n"})
        shown = [l for l in (out + err).splitlines() if "docs" in l]
        expect("every path check-roadmap prints is written with a slash",
               rc in (0, 1) and "docs/ROADMAP-app.md" in out.splitlines() and "docs/ROADMAP-INDEX.md" in out and bool(shown)
               and not any("\\" in l for l in shown))

        # Item 3b (addendum C.2 (d), I D3): the collision check outside a git repository, and the Windows-name warning.
        name = "the collision check outside a git repository on Windows warns, never ok"
        if not sdrlib.windows_only("git-names branch is Windows only", name):
            d = os.path.join(tmp, "nogit")
            os.makedirs(os.path.join(d, "docs"))
            for f in ("ROADMAP-INDEX.md", "ROADMAP-auth.md", "roadmap-auth.txt"):
                open(os.path.join(d, "docs", f), "w", encoding="utf-8", newline="\n").close()
            with sdrlib.git_isolation(tmp):  # the ceiling: no repository above tmp is asked
                del RESULTS[:]
                check_case_collisions(d)
            expect(name, {r[2]: r[0] for r in RESULTS} == {C: "warn"} and "cannot be seen on native Windows outside a git repository" in detail())
        themes = ["Input validation & bounds", "Failure / partial-failure states", "Idempotency / retry / duplicate handling", "Auth boundaries & rate limits",
                  "Concurrency / ordering", "Data lifecycle / expiry", "Observability", "External-dependency failure", "State-transition integrity"]

        def named_roadmap(names):
            feats = ["calc-add"] + list(names)
            md = ["# Calculator Roadmap", "", "## Status", "", "_A fixture roadmap._", "", "## Cross-Cutting Decisions", "", "| Theme | State |", "|---|---|"]
            md += ["| %s | n/a because a local library |" % t for t in themes]
            md += ["", "## Coverage", "", "| Scope unit | Feature |", "|---|---|"] + ["| M%d unit %d | %s |" % (i + 1, i + 1, f) for i, f in enumerate(feats)]
            md += ["", "uncovered: none", "", "## Open Questions", "", "None.", "", "## Expected Gray Areas", "", "None.", "", "## Execution Order", ""]
            md += ["%d. %s" % (i + 1, f) for i, f in enumerate(feats)]
            for i, f in enumerate(feats):
                md += ["", "### " + f, "", "- Objective: unit %d of the calculator, with its own test." % (i + 1), "- Scope-units covered: M%d" % (i + 1),
                       "- Depends on: none", "- Size: Small", "- Task estimate: 1", "- Implicit dimensions present: none", "- External contract consumed: none",
                       "- Open questions: none", "- Needs pre-written context.md: no", "- Risk tier: C"]
            return {"ROADMAP.md": "\n".join(md) + "\n", "roadmap.txt": "".join(f + "\n" for f in feats)}
        # the build order the seed walks: a swap of two names both files carry is named even when the two name sets differ
        T = "build-order .txt agrees with the roadmap"
        feats5 = [(n, {}, "") for n in ("app-a", "app-b", "app-c", "app-d", "app-e")]

        def txt_detail(txt):
            del RESULTS[:]
            check_txt_agreement("docs/ROADMAP.md", feats5, txt, "docs/roadmap.txt")
            got = [r for r in RESULTS if r[2] == T]
            return (got[0][0], got[0][3]) if len(got) == 1 else (None, "")
        kind, det = txt_detail(["app-a", "app-c", "app-b", "app-d"])
        expect("a .txt that swaps two names of the roadmap fails with the order detail even when one entry is missing from it",
               kind == "fail" and "a `### ` entry but not in the .txt: app-e" in det and "the .txt lists app-c before app-b" in det
               and "the .txt is the build order the seed walks" in det)
        kind, det = txt_detail(["app-a", "app-b", "app-c", "app-d"])
        expect("the same names in the same order with one entry missing fails without the order detail",
               kind == "fail" and "a `### ` entry but not in the .txt: app-e" in det and "build order the seed walks" not in det)
        # the .txt's own dependency order, every pair named (the agreement check names only the first differing pair)
        dfeats = [("app-a", {}, ""), ("app-b", {"depends on": "`app-a`"}, ""), ("app-c", {}, ""), ("app-d", {"depends on": "`app-c`, `app-a`"}, ""), ("app-e", {"depends on": "—"}, "")]

        def txt_deps(txt):
            del RESULTS[:]
            check_txt_deps("docs/ROADMAP.md", dfeats, txt, "docs/roadmap.txt")
            got = [r for r in RESULTS if r[2] == TXT_DEPS]
            return (got[0][0], got[0][3]) if len(got) == 1 else (None, "")
        kind, det = txt_deps(["app-b", "app-a", "app-d", "app-c", "app-e"])
        expect("a .txt that lists features before ones they depend on fails and names every such pair",
               kind == "fail" and "lists app-b before app-a" in det and "lists app-d before app-c" in det and len(det.splitlines()) == 2)
        kind, det = txt_deps(["app-a", "app-c", "app-b", "app-d", "app-e"])
        expect("a .txt in dependency order passes the .txt dependency check, whatever the `### ` order", kind == "ok")
        kind, det = txt_deps(["app-a", "app-b", "app-c", "app-d", "app-e", "app-c"])
        expect("a dependency listed again above its dependent still fails the .txt dependency check", kind == "fail" and "lists app-d before app-c" in det)
        # through the command line, so the check's wiring in main() is covered too
        files = named_roadmap(("calc-sub",))
        md = files["ROADMAP.md"]
        cut = md.index("### calc-sub")
        files["ROADMAP.md"] = md[:cut] + md[cut:].replace("- Depends on: none", "- Depends on: calc-add", 1)
        files["roadmap.txt"] = "calc-sub\ncalc-add\n"
        rc, out, err = lint(files)
        expect("the command line prints the .txt dependency failure for a .txt that lists a feature before its dependency",
               rc == 1 and ("  \u2717 " + TXT_DEPS) in out.splitlines() and "docs/roadmap.txt lists calc-sub before calc-add, which it depends on" in out)
        try:
            kind, det = txt_detail(["app-a", "app-b", "app-c", "app-d", "app-d"])
        except Exception as exc:  # the defect this case pins: a crash, where a report was due
            kind, det = None, "%s: %s" % (type(exc).__name__, exc)
        expect("a .txt with a name listed twice and an entry missing fails with a report, never a crash",
               kind == "fail" and "a `### ` entry but not in the .txt: app-e" in det and "build order the seed walks" not in det)
        del RESULTS[:]
        # the size record: only a confirmed or switched answer acknowledges the size; `not answered` keeps the warning (#26)
        big = "x" * (ACT_TOKENS * 4 + 400)

        def size_kind(record):
            del RESULTS[:]
            check_size("docs/ROADMAP.md", "# Roadmap\n\n" + record + "\n\n## Status\n\n" + big + "\n")
            return [(r[0], r[2]) for r in RESULTS]
        got = size_kind("size re-raised (as of 2026-12-19): not answered — kept single-section; 20 features; convert with scripts/convert-to-multi.py when wanted")
        expect("past the 3,000 mark a `not answered` size line still warns", len(got) == 1 and got[0][0] == "warn")
        got = size_kind("size re-raised (as of 2026-12-19): single-section confirmed — the team reads one file")
        expect("past the 3,000 mark a `single-section confirmed` size line reports the size acknowledged", len(got) == 1 and got[0][0] == "ok" and "acknowledged" in got[0][1])
        got = size_kind("size re-raised (as of 2026-12-19): switched to multi-section — six independent sections")
        expect("past the 3,000 mark a `switched to multi-section` size line reports the size acknowledged", len(got) == 1 and got[0][0] == "ok" and "acknowledged" in got[0][1])
        del RESULTS[:]
        odd = ("x.", "nul", "nul.tar.gz")
        name = "a feature named with a trailing dot or a reserved device name warns, never fails"  # every system (#43)
        rc_with, out_with, _e = lint(named_roadmap(odd))
        rc_without, out_without, _e = lint(named_roadmap(()))
        lines = out_with.splitlines()
        expect(name, rc_with == rc_without == 0 and "0 failed" in out_with and "  ! " + WINDOWS_NAMES in lines
               and all(any(l.startswith("      %s (docs/ROADMAP.md): " % n) for l in lines) for n in odd)
               and "  \u2713 " + WINDOWS_NAMES in out_without.splitlines())
        # sdrlib.remove_tree, which every self-test's cleanup goes through: on native Windows git writes object files read-only and rmtree
        # cannot delete them; a patched os.unlink that refuses a file without the write bit makes this system behave the same way.
        import contextlib
        import io
        import stat
        real_unlink = os.unlink
        rm1 = tempfile.mkdtemp(prefix="check-roadmap-selftest-rm-")
        made.append(rm1)
        os.mkdir(os.path.join(rm1, "sub"))
        ro = os.path.join(rm1, "sub", "ro.txt")
        with open(ro, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("read-only\n")
        os.chmod(ro, stat.S_IREAD)

        def guarded(path, *, dir_fd=None):
            if not os.stat(path, dir_fd=dir_fd, follow_symlinks=False).st_mode & stat.S_IWRITE:
                raise PermissionError(13, "read-only", path)
            return real_unlink(path, dir_fd=dir_fd)
        removed = False
        os.unlink = guarded
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                removed = sdrlib.remove_tree(rm1, "check-roadmap") and not os.path.lexists(rm1)
        finally:
            os.unlink = real_unlink
            if os.path.lexists(rm1):  # a red run (or the plant) leaves no tree behind either
                sdrlib.remove_tree(rm1, "check-roadmap")
        expect("sdrlib.remove_tree makes a read-only file writable and removes the whole tree", removed)
        rm2 = tempfile.mkdtemp(prefix="check-roadmap-selftest-rm2-")
        made.append(rm2)
        with open(os.path.join(rm2, "stuck.txt"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("stuck\n")

        def refuse(path, *, dir_fd=None):
            if os.path.basename(path) == "stuck.txt":
                raise PermissionError(13, "refused by the selftest", path)
            return real_unlink(path, dir_fd=dir_fd)
        kept, err = None, io.StringIO()
        os.unlink = refuse
        try:
            with contextlib.redirect_stderr(err):
                kept = sdrlib.remove_tree(rm2, "check-roadmap")
        finally:
            os.unlink = real_unlink
        gone = sdrlib.remove_tree(rm2, "check-roadmap") and not os.path.lexists(rm2)
        expect("a tree sdrlib.remove_tree cannot remove is named on stderr, never silent",
               kept is False and "check-roadmap: could not remove " in err.getvalue() and rm2 in err.getvalue()
               and "refused by the selftest" in err.getvalue() and gone)
    finally:
        sdrlib.remove_tree(tmp, "check-roadmap")
        del RESULTS[:]
    left = [d for d in made if os.path.lexists(d)]
    expect("no check-roadmap-selftest folder is left", not left)
    if left:
        print("       left behind: %s" % ", ".join(left[:3]))
    print("\n%d failed%s" % (len(failures), sdrlib.not_run_suffix()))
    return 1 if failures else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("roadmap", nargs="*", help="specific roadmap files (default: all under docs/)")
    ap.add_argument("--root", default=".")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    sdrlib.scrub_git_environ()  # addendum B.1: the collision check asks git on native Windows; a hook's GIT_DIR is no reason to read another repository
    root = os.path.abspath(args.root)

    paths = [os.path.abspath(p) for p in args.roadmap]
    if not paths:
        docs = os.path.join(root, "docs")
        if not os.path.isdir(docs):
            print("no docs/ at %s — nothing to check" % root, file=sys.stderr)
            return 2
        paths = sorted(sdrlib.names_matching(docs, "ROADMAP.md")
                       + [p for p in sdrlib.names_matching(docs, "ROADMAP-*.md")
                          if not p.endswith("ROADMAP-INDEX.md")])
    if not paths:
        print("no roadmap found under docs/ — nothing to check", file=sys.stderr)
        return 2

    all_feats = {}
    for path in paths:
        rm = sdrlib.rel_shown(path, root)
        try:
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
        except (OSError, UnicodeDecodeError) as e:
            print("cannot read %s as UTF-8 text (%s) — no verdict, nothing was checked" % (rm, type(e).__name__), file=sys.stderr)
            return 2
        feats = parse_features(text)
        all_feats[rm] = feats
        if not feats:
            saw = first_other_heading(text)
            fail(rm, "the roadmap holds at least one `### <feature-name>` entry",
                 "no `### <feature-name>` entries found — an empty file or not a roadmap. "
                 "Each feature is a line `### <feature-name>` whose name is an ASCII slug (letters, digits, `.`, `_`, `-`; it starts with a letter or digit, no spaces). "
                 + ("The first heading that does not match: `%s`. " % saw if saw else "No `##` or `###` heading was found. ")
                 + "Nothing could be judged, and a green here would mean nothing.")
            continue
        fieldless = [n for n, f, _ in feats if not f]
        if fieldless:
            fail(rm, "every feature entry yields parseable fields",
                 "these `### ` entries produced no recognisable `- <field>` lines: "
                 + ", ".join(fieldless[:8])
                 + "\nEvery per-feature check below is vacuous for them, so a green "
                   "result here would mean nothing. Check the separator: the fields "
                   "are `- **objective** — value` or `- Objective: value`.")
        unlabelled = [n for n, f, _ in feats if f and not has_known_field(f)]
        if unlabelled:
            fail(rm, "feature fields carry their documented English labels",
                 "these entries parse into fields, but not one of them is a label "
                 "decompose-phase.md Step 6 names: " + ", ".join(unlabelled[:8])
                 + "\nThe per-feature checks below look those up by exact name, so "
                   "translated or renamed labels make them tick green or skip "
                   "without reading anything. Field labels stay English whatever "
                   "language the roadmap's prose is in (scope-phase.md's carve-out); "
                   "only the value after the label is translated.")
        base = os.path.basename(path)
        tp = os.path.join(os.path.dirname(path),
                          "roadmap.txt" if base == "ROADMAP.md"
                          else "roadmap-%s.txt" % base[len("ROADMAP-"):-3])
        for p in (tp, os.path.join(os.path.dirname(path), "ROADMAP-INDEX.md")):  # addendum C.2 (b): read by txt_names and check_ledger
            if os.path.lexists(p) and not sdrlib.exact_name(p, root):
                print(windows_case(p, root), file=sys.stderr)
                return 2
        txt = txt_names(tp)
        # Failing the two gates above is not enough on its own: the four checks
        # that look a field up by name would still run, read None everywhere, and
        # print `✓ no forward dependencies` and `✓ open questions agree in both
        # directions` under the failure that just said they mean nothing. A green
        # is a claim, so they are held back and one line says so instead.
        legible = any(has_known_field(f) for _, f, _ in feats)
        if not legible:
            skip(rm, "the checks that read Step 6's fields by name",
                 "held back — no entry yields a label they know, so each would report "
                 "green having read nothing. The failure above names the entries.")
        if legible:
            check_forward_deps(rm, feats)
        check_duplicate_names(rm, feats, txt)
        if legible:
            check_task_estimate(rm, feats)
        check_discharge(rm, feats, text)
        if legible:
            check_open_questions(rm, feats, text)
        check_ledger(rm, text, root, path)
        check_disjoint(rm, text, feats)
        check_gray_area_reasons(rm, text)
        check_coverage(rm, text)
        if legible:
            check_context_flag(rm, feats)
            check_tiers(rm, feats)
        check_txt_agreement(rm, feats, txt, sdrlib.rel_shown(tp, root))
        if legible:
            check_txt_deps(rm, feats, txt, sdrlib.rel_shown(tp, root))
        check_size(rm, text)
    check_global_names(root, all_feats)
    check_case_collisions(root)
    check_windows_names(root, all_feats, paths)  # D3 (addendum I), #43: a warning on every system, never a failure

    cur = None
    for kind, rm, check, detail in RESULTS:
        if rm != cur:
            print(("\n" if cur else "") + rm)
            cur = rm
        mark = {"ok": "✓", "fail": "✗", "warn": "!", "skip": "·"}[kind]
        print("  %s %s" % (mark, check))
        if detail:
            for line in detail.rstrip().splitlines():
                print("      " + line)

    n = {k: sum(1 for r in RESULTS if r[0] == k) for k in ("ok", "fail", "warn", "skip")}
    print("\n%d passed, %d failed, %d warnings, %d skipped"
          % (n["ok"], n["fail"], n["warn"], n["skip"]))
    if n["fail"]:
        print("\nA failure is a question for whoever owns this roadmap, not a verdict — "
              "read the detail before changing anything.")
    return 1 if n["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
