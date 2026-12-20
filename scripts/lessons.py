#!/usr/bin/env python3
"""lessons: the project's ledger of lessons from earlier features, cite or refuse.

    python3 lessons.py add --root R --feature F --signal S --source FILE:LINE --text T [--id L-###]
    python3 lessons.py record --root R --from FILE|- [--findings FILE]
    python3 lessons.py penalize --root R --id L-### --feature F --source FILE:LINE
    python3 lessons.py prune --root R [--today YYYY-MM-DD]
    python3 lessons.py check --root R
    python3 lessons.py render --root R
    python3 lessons.py list --root R
    python3 lessons.py status --root R
    python3 lessons.py brief --root R [--feature F] [--today YYYY-MM-DD]
    python3 lessons.py --selftest

Why it exists. A verifier that refuses the same kind of mistake in feature after feature costs an attempt each time: the next
builder never hears what the last one was refused for. A lesson is one sentence a later builder of THIS project reads before its
plan, with the file and line that show it. It is advice only: the header printed above the lessons says it never overrides the
spec, a criterion, a test or a check.

The store is two files of the project: docs/process/lessons.json (the data, written as canonical JSON) and docs/LESSONS.md (the
view, rendered from the data). Both are artifacts outside the code hash; nothing else in the tree is ever written. The writers
(`add`, `record`, `penalize`, `prune`, `render`) and `check`, `list` and `status` read the working tree: they run on the main
checkout, by the run's recorder or by a person. `brief` (and feature-brief.py, which loads this module) reads the store from the
MAIN branch's commit only (`read_main`), never the working tree, so a feature branch cannot put a lesson in front of a builder.

The rules (references/lessons.md is their prose; the thresholds are initial values, not measured):

  - a lesson is created a candidate; a second DISTINCT feature that sees it (the same signal and the same text, or its id)
    confirms it (PROMOTE_AT); two distinct features it harmed (`penalize`) quarantine it (QUARANTINE_AT);
  - a lesson not seen for STALE_DAYS days is stale: never printed, never deleted (`prune` writes which ones are, for the view);
  - at most LIMIT lessons per feature, and at most LIMIT bullets in one printed brief;
  - every lesson cites a file and a line that exist in the working tree (`<path>.<ext>:<line>`); a lesson without one is refused.

Every refusal is one `refused: <key>: <detail>` line per reason, every reason, and nothing is written (a `record` of several
lessons is all or nothing). The keys: source, feature, signal, text-short, text-long, text-multiline, text-url,
text-test-weakening, text-language, scope. A lesson is written in English whatever the project's language (text-language: a text
whose letters are not all ASCII is refused). The text-test-weakening list cannot be complete: what stops a builder that edits a test
to pass is the pipeline's protected TESTS clause and, in manager mode, test-edit-guard.py; this rule only keeps the ledger from advising it.

Exit codes: 0 done, 1 refused (or `check` found a problem), 2 could not decide (not a git repository, a store that cannot be read:
an unreadable store is never an empty one). Python 3.11 or later, standard library only (and sdrlib, which ships with it).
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
import contextlib
import datetime
import hashlib
import io
import json
import os
import re
import stat
import subprocess
import sys
import types
import unicodedata

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):  # pragma: no cover
        pass

NAME = "lessons"
STORE = "docs/process/lessons.json"
VIEW = "docs/LESSONS.md"
STORE_FILES = ("docs/process/lessons.json", "docs/LESSONS.md")   # config-guard.py's STORE_FILES must equal this (lessons_ledger checks it)
VERSION = 1
LIMIT = 5                 # at most this many lessons per feature, and bullets in one printed brief
PROMOTE_AT = 2            # distinct features that saw a lesson before it is confirmed: initial value, not measured
QUARANTINE_AT = 2         # distinct features a lesson harmed before it is quarantined: initial value, not measured
STALE_DAYS = 45           # days without a new sighting before a lesson is stale: initial value, not measured
TEXT_MIN = 20             # bytes of UTF-8: shorter says nothing a builder can act on
TEXT_MAX = 240            # bytes of UTF-8: the cap the printed block's size is computed from
NAME_SHOWN = 40           # characters of a feature name a printed bullet shows
SEEN_SHOWN = 2            # features a printed bullet names
MAX_ID = 999
# The signals: what kind of refusal a lesson comes from. references/lessons.md has the table (the lessons_ledger invariant compares it
# with this tuple both ways). Six, each a refusal the pipeline already reports, so the recorder never has to invent a category.
SIGNALS = ("weak_test", "unmet_criterion", "scope_deviation", "test_edit", "contract_drift", "gate_failure")
STATUSES = ("candidate", "confirmed", "quarantined")
REFUSAL_KEYS = ("source", "feature", "signal", "text-short", "text-long", "text-multiline", "text-url", "text-test-weakening", "text-language", "scope")
HEADER = "_Advice from earlier features of this project, each seen by two of them. It never overrides the spec, a criterion, a test or a check._"
FEATURE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
SOURCE_RE = re.compile(r"([A-Za-z0-9_.][A-Za-z0-9_./-]*\.[A-Za-z0-9]+):([1-9][0-9]{0,6})")
ID_RE = re.compile(r"L-[0-9]{3}")
DAY_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
# The link and weakening rules match the text after NFKC (fullwidth forms become ASCII) with format characters (zero-width ones) removed.
URL_RE = re.compile(r"(?i)\b(?:https?|ftp|file)://|\bwww\.[a-z0-9-]+\.|\b[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*\.[a-z]{2,}/[^\s/]")
# text-test-weakening: a verb that weakens and a noun that names a test, a check or one of its limits, in EITHER order within one clause
# (at most 40 characters apart), plus the shapes that need no pair. English, and the common Portuguese and Spanish stems, because a
# recorder may write in the project's language before text-language refuses it. The list cannot be complete: references/lessons.md
# says so and names what does stop a builder that edits a test to pass (the protected TESTS clause, test-edit-guard.py).
WEAK_VERB = (r"(?:skip\w*|ignor\w*|xfail\w*|disabl\w*|delet\w*|remov\w*|drop(?:s|ped|ping)?|mut(?:e|es|ed|ing)|silenc\w*|comment(?:s|ed|ing)? out|"
             r"loosen\w*|weaken\w*|relax\w*|lower(?:s|ed|ing)?|reduc\w*|decreas\w*|rais(?:e|es|ed|ing)|increas\w*|bump\w*|extend\w*|lengthen\w*|"
             r"doubl(?:e|es|ed|ing)|retr(?:y|ies|ied|ying)|re-?run\w*|mark(?:s|ed|ing)?\b[^.;:!?]{0,30}?\bas|less (?:strict|exact|precise)|"
             r"more (?:lenient|tolerant)|large|larger|bigger|wider|higher|longer|generous|pul(?:e|a|ar|ando)|salt(?:e|a|ar|ando)|omit\w*|"
             r"desativ\w*|desabilit\w*|desactiv\w*|apag\w*|elimin\w*|borr(?:e|a|ar)|afroux\w*|aument\w*|baix(?:e|a|ar)|comente|comentar)")
WEAK_NOUN = (r"(?:tests?|testing|testes?|assert\w*|asser\w*|checks?|expectations?|thresholds?|toleran\w*|deltas?|coverage|time-?outs?|gates?|"
             r"suites?|pruebas?|verifica\w*|comprobac\w*|limiar|umbral|cobertura|tempo limite|tiempo de espera)")
WEAKEN_RE = (
    re.compile(r"(?i)\b%s\b[^.;:!?]{0,40}?\b%s\b" % (WEAK_VERB, WEAK_NOUN)),
    re.compile(r"(?i)\b%s\b[^.;:!?]{0,40}?\b%s\b" % (WEAK_NOUN, WEAK_VERB)),
    re.compile(r"(?i)\b(?:set|give|use)\w*\b[^.;:!?]{0,30}?\btime-?outs?\b|\btime-?outs?\b[^.;:!?]{0,10}?\bto\s+\d"),
    re.compile(r"(?i)\badd\w*\b[^.;]{0,20}?\bretr(?:y|ies)\b"),
    re.compile(r"(?i)@?\b(?:pytest\.mark\.(?:skip|xfail)\w*|unittest\.skip\w*|it\.skip|test\.skip|xit|xdescribe)\b"),
    re.compile(r"(?i)\b(?:rewrit\w*|regenerat\w*|overwrit\w*|updat\w*|chang\w*|edit\w*|adjust\w*)\b[^.;:!?]{0,30}?\b(?:expected|golden|snapshots?)\b"),
)


# ---------------------------------------------------------------------------------------------------------------------
# Days: labels only (sdrlib.today honours SDR_TODAY); a window is a difference of two parsed labels, never of clock readings
# ---------------------------------------------------------------------------------------------------------------------
def day_number(label):
    """The ordinal of a YYYY-MM-DD label; ValueError for anything else."""
    if not isinstance(label, str) or not DAY_RE.fullmatch(label):
        raise ValueError("not a YYYY-MM-DD day: %r" % (label,))
    return datetime.date.fromisoformat(label).toordinal()


def is_stale(lesson, today):
    return day_number(today) - day_number(lesson["lastSeen"]) > STALE_DAYS


# ---------------------------------------------------------------------------------------------------------------------
# The rules: one function per refusal key, each returning a detail or None
# ---------------------------------------------------------------------------------------------------------------------
def feature_problem(feature):
    if not isinstance(feature, str) or not FEATURE_RE.fullmatch(feature):
        return "%s is not a feature name (letters, digits, `.`, `_`, `-`, starting with a letter or a digit, at most 100)" % _shown(feature)
    return None


def signal_problem(signal):
    if signal not in SIGNALS:
        return "%s is not a signal (one of: %s)" % (_shown(signal), ", ".join(SIGNALS))
    return None


def source_grammar(source):
    """(path, line) of a citation that reads as `<path>.<ext>:<line>`, relative and inside the project; None otherwise."""
    if not isinstance(source, str):
        return None
    m = SOURCE_RE.fullmatch(source)
    if not m or any(part in ("", ".", "..") or part.lower() == ".git" for part in m.group(1).split("/")):
        return None
    return m.group(1), int(m.group(2))


def source_problem(root, source):
    """The citation must read as `<path>.<ext>:<line>` and name a regular file of the working tree that has that line."""
    got = source_grammar(source)
    if got is None:
        return "%s is not a citation `<path>.<ext>:<line>` relative to the project (no `..`, no absolute path, nothing under .git)" % _shown(source)
    path, line = got
    problem = sdrlib.win_name_problem(path)
    if problem:  # addendum C.1 (b): a name native Windows cannot hold (`src./x.py` would open src/x.py); None on POSIX
        raise sdrlib.Cannot("windows-name: %s %s: it cannot be read or written on native Windows; nothing was read" % (path, problem))  # path: SOURCE_RE's ASCII
    full = os.path.join(root, *path.split("/"))
    try:
        st = os.lstat(full)
    except OSError:
        return "%s: %s does not exist in the working tree" % (source, path)
    if not stat.S_ISREG(st.st_mode):
        return "%s: %s is not a regular file (a link or a directory is not cited)" % (source, path)
    if os.path.realpath(full) != os.path.join(os.path.realpath(root), *path.split("/")):
        if sdrlib.WINDOWS and os.path.normcase(os.path.realpath(full)) == os.path.normcase(os.path.join(os.path.realpath(root), *path.split("/"))):
            return "%s: %s is not spelled as on disk (Windows matches names regardless of case and git does not)" % (source, path)  # addendum C.2 (b)
        return "%s: %s goes through a linked directory (a link is never cited)" % (source, path)
    try:
        with open(full, "rb") as fh:
            data = fh.read()
        count = data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)  # a 2-line file has 2 lines, an empty one 0
    except OSError as exc:
        return "%s: %s cannot be read: %s" % (source, path, exc.strerror or exc)
    if line > count:
        return "%s: %s has %d line(s), so line %d is not there" % (source, path, count, line)
    return None


def text_problems(text):
    """[(key, detail)] of every text rule the lesson breaks."""
    if not isinstance(text, str):
        return [("text-short", "the text is missing")]
    out = []
    if any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in text):
        out.append(("text-multiline", "the text holds a line break, a control or a format character (a zero-width one among them): a lesson is one line of plain text"))
    size = len(text.strip().encode("utf-8"))
    if size < TEXT_MIN:
        out.append(("text-short", "the text is %d byte(s); at least %d say something a builder can act on" % (size, TEXT_MIN)))
    if size > TEXT_MAX:
        out.append(("text-long", "the text is %d bytes of UTF-8; at most %d" % (size, TEXT_MAX)))
    seen = matched_form(text)
    if URL_RE.search(seen):
        out.append(("text-url", "the text holds a link: a lesson cites a file of this project, never a page"))
    letters = sorted({c for c in text if c.isalpha() and not c.isascii()})
    if letters:
        out.append(("text-language", "the text holds letters that are not ASCII (%s): a lesson is written in English, whatever the project's language"
                    % _shown("".join(letters[:8]))))
    for rx in WEAKEN_RE:
        m = rx.search(seen)
        if m:
            out.append(("text-test-weakening", "the text advises weakening a test or a check (%s): a lesson never does" % _shown(m.group(0))))
            break
    return out


def matched_form(text):
    """The text the link and weakening rules match: NFKC (fullwidth forms become ASCII), format characters (zero-width ones) removed."""
    return "".join(c for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c) != "Cf")


def _shown(value):
    text = json.dumps(value, ensure_ascii=True)
    return text if len(text) <= 80 else text[:77] + "..."


# ---------------------------------------------------------------------------------------------------------------------
# The store
# ---------------------------------------------------------------------------------------------------------------------
def empty_store():
    return {"version": VERSION, "lessons": []}


def distinct(rows):
    """The features of `rows`, each once, in order: two names that differ only by case are one feature."""
    out, seen = [], set()
    for r in rows:
        if r["feature"].casefold() not in seen:
            seen.add(r["feature"].casefold())
            out.append(r["feature"])
    return out


def folded(features):
    return {f.casefold() for f in features}


def status_of(lesson):
    """quarantined when QUARANTINE_AT distinct features were harmed by it, else confirmed when PROMOTE_AT distinct features saw it."""
    if len(distinct(lesson.get("harms") or [])) >= QUARANTINE_AT:
        return "quarantined"
    if len(distinct(lesson["sightings"])) >= PROMOTE_AT:
        return "confirmed"
    return "candidate"


def norm_text(text):
    return re.sub(r"\s+", " ", text.strip().lower()).rstrip(".")


LESSON_KEYS = {"id", "signal", "text", "status", "created", "lastSeen", "sightings", "harms", "stale"}
ROW_KEYS = {"feature", "source", "at"}


def validate(store):
    """[problem] of a parsed store: the shape lessons.py writes, and the facts it keeps in step (status, lastSeen, the limits)."""
    if not isinstance(store, dict):
        return ["the store is not one JSON object"]
    out = []
    stray = sorted(set(store) - {"version", "lessons"})
    if stray:
        out.append("unknown key(s) %s" % ", ".join(stray))
    if store.get("version") != VERSION:
        out.append("version is %s, not %d" % (_shown(store.get("version")), VERSION))
    lessons = store.get("lessons")
    if not isinstance(lessons, list):
        return out + ["`lessons` is not a list"]
    seen_ids, per_feature = set(), {}
    for n, l in enumerate(lessons):
        where = "lesson %d" % (n + 1)
        if not isinstance(l, dict):
            out.append("%s is not an object" % where)
            continue
        if isinstance(l.get("id"), str):
            where = l["id"]
        stray = sorted(set(l) - LESSON_KEYS)
        missing = sorted(LESSON_KEYS - {"harms", "stale"} - set(l))
        if stray:
            out.append("%s: unknown key(s) %s" % (where, ", ".join(stray)))
        if missing:
            out.append("%s: missing %s" % (where, ", ".join(missing)))
            continue
        if not isinstance(l["id"], str) or not ID_RE.fullmatch(l["id"]):
            out.append("%s: id %s is not L- and three digits" % (where, _shown(l["id"])))
        elif l["id"] in seen_ids:
            out.append("%s: the id is written twice" % where)
        seen_ids.add(l["id"])
        if signal_problem(l["signal"]):
            out.append("%s: %s" % (where, signal_problem(l["signal"])))
        for key, detail in text_problems(l["text"]):
            out.append("%s: %s: %s" % (where, key, detail))
        rows_ok = True
        for field in ("sightings", "harms"):
            rows = l.get(field, [])
            if not isinstance(rows, list) or (field == "sightings" and not rows):
                out.append("%s: %s is not a %slist" % (where, field, "non-empty " if field == "sightings" else ""))
                rows_ok = False
                continue
            for r in rows:
                if not isinstance(r, dict) or set(r) != ROW_KEYS or feature_problem(r.get("feature")) or source_grammar(r.get("source")) is None \
                        or not isinstance(r.get("at"), str) or not DAY_RE.fullmatch(r["at"]):
                    out.append("%s: a row of %s is not {feature, source, at}: %s" % (where, field, _shown(r)))
                    rows_ok = False
            if rows_ok and len(distinct(rows)) != len(rows):
                out.append("%s: %s names one feature twice" % (where, field))
        try:
            days = [day_number(l["created"]), day_number(l["lastSeen"])] + ([day_number(l["stale"])] if "stale" in l else [])
            if rows_ok:
                days += [day_number(r["at"]) for r in l["sightings"] + l.get("harms", [])]
        except ValueError as exc:
            out.append("%s: %s" % (where, exc))
            continue
        if not rows_ok:
            continue
        if l["lastSeen"] != max(r["at"] for r in l["sightings"]) or l["created"] != min(r["at"] for r in l["sightings"]):
            out.append("%s: created and lastSeen are not the first and the last sighting" % where)
        if l["status"] != status_of(l):
            out.append("%s: status is %s, the sightings and harms make it %s" % (where, _shown(l["status"]), status_of(l)))
        for f in distinct(l["sightings"]):
            per_feature.setdefault(f.casefold(), []).append(where)
    for f, ids in sorted(per_feature.items()):
        if len(ids) > LIMIT:
            out.append("feature %s is cited by %d lessons; at most %d per feature" % (f, len(ids), LIMIT))
    return out


def _no_duplicate_keys(pairs):
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise ValueError("the key %s is written twice" % _shown(key))
        seen[key] = value
    return seen


def parse(raw, label):
    """The validated store in `raw` (bytes); sdrlib.Cannot (exit 2) when it does not parse or is not a store lessons.py wrote."""
    try:
        store = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_duplicate_keys)
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise sdrlib.Cannot("%s cannot be read: %s (an unreadable store is never an empty one)" % (label, exc))
    problems = validate(store)
    if problems:
        raise sdrlib.Cannot("%s is not a store lessons.py wrote: %s" % (label, "; ".join(problems[:5])))
    return store


def windows_case(path, root):
    """The exit-2 message for a file read by its fixed name whose name on disk is spelled in another case (addendum C.2 (b)): native
    Windows opens `Lessons.json` when `lessons.json` is asked for, and git holds the other spelling. Reached only where sdrlib.exact_name
    said no, which it never says on POSIX."""
    folder, want, on_disk = sdrlib.case_mismatch(path, root) or (os.path.dirname(path), os.path.basename(path), os.path.basename(path))
    return "windows-case: %s is not spelled %s; Windows matches names regardless of case and git does not: type the name as it is spelled on disk, or rename it with git mv" % (
        sdrlib.rel_shown(os.path.join(folder, on_disk), root), want)


def store_path(root):
    return os.path.join(root, *STORE.split("/"))


def view_path(root):
    return os.path.join(root, *VIEW.split("/"))


def read_tree(root):
    """The working tree's store, or None when it has none. Unreadable is exit 2."""
    path = store_path(root)
    if os.path.lexists(path) and not sdrlib.exact_name(path, root):  # addendum C.2 (b): exit 2 windows-case, never read
        raise sdrlib.Cannot(windows_case(path, root))
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise sdrlib.Cannot("%s cannot be opened: %s" % (STORE, exc))
    if not stat.S_ISREG(st.st_mode):
        raise sdrlib.Cannot("%s is not a regular file (a link is never read)" % STORE)
    with open(path, "rb") as fh:
        return parse(fh.read(), STORE)


def read_main(root):
    """The store as the MAIN branch's commit has it, or None when main has none. The working tree is never read: a feature branch
    cannot put a lesson in front of a builder. A blob that does not parse is exit 2; no main branch is sdrlib's own exit 2."""
    ref = sdrlib.main_ref(root)
    if sdrlib.git(root, "cat-file", "-e", ref + ":" + STORE).rc == 0:
        blob = sdrlib.git(root, "show", ref + ":" + STORE)
        if blob.rc != 0:
            raise sdrlib.Cannot("git could not read %s on %s: %s" % (STORE, ref, blob.err))
        return parse(blob.out, "%s on %s" % (STORE, ref))
    if sdrlib.resolve(root, ref):
        return None
    raise sdrlib.Cannot("%s cannot be read: %s is not a commit" % (STORE, ref))


def require_repository(root):
    if not os.path.isdir(root):
        raise sdrlib.Cannot("--root %s is not a directory" % _shown(root))
    sdrlib.git_dir(root)  # exit 2 `not a git repository`: the lock lives in its git directory


# ---------------------------------------------------------------------------------------------------------------------
# What is printed and rendered
# ---------------------------------------------------------------------------------------------------------------------
def printable(store, today):
    """The confirmed, non-stale lessons, in the order a brief prints them: most distinct features first, then the latest sighting,
    then the id."""
    rows = [l for l in (store or empty_store())["lessons"] if l["status"] == "confirmed" and not is_stale(l, today)]
    return sorted(rows, key=lambda l: (-len(distinct(l["sightings"])), -day_number(l["lastSeen"]), l["id"]))


def bullet(lesson):
    names = [f[:NAME_SHOWN] for f in distinct(lesson["sightings"])[:SEEN_SHOWN]]
    return "- %s [%s] %s (seen in: %s)" % (lesson["id"], lesson["signal"], lesson["text"].strip(), ", ".join(names))


def block_lines(store, feature=None, today=None, limit=LIMIT):
    """The lesson block of a brief from a store already read (the header line, then at most `limit` bullets); [] when there is no
    store or nothing is printable. `feature` is the feature the brief is for: every confirmed lesson of the project is printed
    whatever it is."""
    rows = printable(store, today or sdrlib.today())[:limit]
    return [HEADER] + [bullet(l) for l in rows] if rows else []


def brief_lines(root, feature=None, today=None, limit=LIMIT):
    """The lesson block of a brief, read from main's commit (feature-brief.py calls read_main and block_lines itself, the same two
    steps). sdrlib.Cannot (exit 2) when the store on main cannot be read."""
    return block_lines(read_main(root), feature, today, limit)


def render(store):
    """docs/LESSONS.md, from the store alone (no day enters it: `check` compares it with what is on disk)."""
    out = ["# Lessons from earlier features", "",
           "_Written by lessons.py from `%s`; never edit it by hand: the next write replaces it. A builder's brief prints only the "
           "confirmed lessons that are not stale (references/lessons.md)._" % STORE]
    for status, title in (("confirmed", "Confirmed"), ("candidate", "Candidates"), ("quarantined", "Quarantined")):
        rows = [l for l in store["lessons"] if l["status"] == status]
        out += ["", "## %s" % title, ""]
        if not rows:
            out.append("None.")
        for l in rows:
            seen = ", ".join("%s (%s, %s)" % (r["feature"], r["source"], r["at"]) for r in l["sightings"])
            harm = "; harmed: " + ", ".join("%s (%s, %s)" % (r["feature"], r["source"], r["at"]) for r in l["harms"]) if l.get("harms") else ""
            stale = "; stale since %s" % l["stale"] if l.get("stale") else ""
            out.append("- %s [%s] %s (seen in: %s%s%s)" % (l["id"], l["signal"], l["text"].strip(), seen, harm, stale))
    return "\n".join(out) + "\n"


def write_store(root, store):
    """Both files, under the caller's lock: the data, then the view rendered from it. Nothing else in the tree is written."""
    os.makedirs(os.path.dirname(store_path(root)), exist_ok=True)
    sdrlib.write_json(store_path(root), store)
    sdrlib.write_atomic(view_path(root), render(store))


# ---------------------------------------------------------------------------------------------------------------------
# The writers
# ---------------------------------------------------------------------------------------------------------------------
def next_id(store):
    used = [int(l["id"][2:]) for l in store["lessons"]]
    n = max(used) + 1 if used else 1
    return "L-%03d" % n if n <= MAX_ID else None


def apply_sighting(root, store, item, day, allowed=None):
    """Add one sighting to `store` (in memory) or return [(key, detail)] of every reason it is refused. `allowed`: the features of the
    findings file `record --findings` names; an item for any other feature is refused (scope)."""
    item = item if isinstance(item, dict) else {}
    feature, signal, source, text, lid = item.get("feature"), item.get("signal"), item.get("source"), item.get("text"), item.get("id")
    reasons = []
    if feature_problem(feature):
        reasons.append(("feature", feature_problem(feature)))
    elif allowed is not None and feature not in allowed:
        reasons.append(("scope", "%s is not a feature of the findings file (%s): a lesson comes from the refusals of a feature that merged"
                        % (_shown(feature), ", ".join(sorted(allowed)) or "none")))
    if source_problem(root, source):
        reasons.append(("source", source_problem(root, source)))
    if signal_problem(signal):
        reasons.append(("signal", signal_problem(signal)))
    reasons += text_problems(text)
    target = None
    if lid is not None:
        target = next((l for l in store["lessons"] if l["id"] == lid), None)
        if target is None:
            reasons.append(("scope", "%s names no lesson of this store" % _shown(lid)))
        elif signal is not None and signal != target["signal"]:
            reasons.append(("scope", "%s is a %s lesson, not %s" % (lid, target["signal"], _shown(signal))))
    elif not reasons:
        target = next((l for l in store["lessons"] if l["signal"] == signal and norm_text(l["text"]) == norm_text(text)), None)
    if reasons:
        return reasons
    cited = [l for l in store["lessons"] if feature.casefold() in folded(distinct(l["sightings"]))]
    if target is not None and feature.casefold() in folded(distinct(target["sightings"])):
        return []  # a feature that sees a lesson again is no new evidence: nothing changes
    if len(cited) >= LIMIT:
        return [("scope", "%s is already cited by %d lessons (%s); at most %d per feature" % (feature, len(cited), ", ".join(l["id"] for l in cited), LIMIT))]
    row = {"feature": feature, "source": source, "at": day}
    if target is None:
        lid = next_id(store)
        if lid is None:
            return [("scope", "the store's highest id is L-%03d, the last one three digits name" % MAX_ID)]
        target = {"id": lid, "signal": signal, "text": text.strip(), "status": "candidate", "created": day, "lastSeen": day, "sightings": [row]}
        store["lessons"].append(target)
    else:
        target["sightings"].append(row)
        target["created"] = min(r["at"] for r in target["sightings"])
        target["lastSeen"] = max(r["at"] for r in target["sightings"])
        target.pop("stale", None)  # a new sighting ends staleness
    target["status"] = status_of(target)
    return []


def refuse(rows):
    """Print every refusal line, then end with exit 1 (nothing was written). A key outside REFUSAL_KEYS is a defect of this script: exit 2."""
    unknown = sorted({key for _l, key, _d in rows} - set(REFUSAL_KEYS))
    if unknown:
        raise sdrlib.Cannot("lessons.py refused with a key it does not declare: %s" % ", ".join(unknown))
    for label, key, detail in rows:
        print("refused: %s: %s%s" % (key, label, detail))
    raise sdrlib.Refusal("%d reason(s) refused; nothing was written" % len(rows))


def locked(root):
    return sdrlib.lock(sdrlib.lock_path(root, NAME), sdrlib.lock_wait())


def write_sightings(root, items, allowed=None):
    """All or nothing: every item is applied in order, in memory; one refusal leaves the store as it was."""
    day = sdrlib.today()
    with locked(root):
        store = read_tree(root) or empty_store()
        before = len(store["lessons"])
        refused = []
        for n, item in enumerate(items):
            label = "item %d: " % (n + 1) if len(items) > 1 else ""
            refused += [(label, k, d) for k, d in apply_sighting(root, store, item, day, allowed)]
        if refused:
            refuse(refused)
        write_store(root, store)
    return store, len(store["lessons"]) - before


def cmd_add(root, a):
    item = {"feature": a.feature, "signal": a.signal, "source": a.source, "text": a.text}
    if a.id is not None:
        item["id"] = a.id
    store, new = write_sightings(root, [item])
    return "add: %d lesson(s), %d new" % (len(store["lessons"]), new)


def cmd_record(root, a):
    try:
        if a.from_ == "-":
            raw = sys.stdin.buffer.read()
        else:
            with open(a.from_, "rb") as fh:
                raw = fh.read()
        items = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_duplicate_keys)
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise sdrlib.Cannot("--from %s cannot be read as JSON: %s" % (a.from_, exc))
    if not isinstance(items, list) or not items or not all(isinstance(i, dict) for i in items):
        raise sdrlib.Cannot("--from %s must hold a non-empty JSON array of objects {feature, signal, source, text, id?}" % a.from_)
    stray = sorted({k for i in items for k in i} - {"feature", "signal", "source", "text", "id"})
    if stray:
        raise sdrlib.Cannot("--from %s: unknown key(s) %s (an item is {feature, signal, source, text, id?})" % (a.from_, ", ".join(stray)))
    allowed = None
    if a.findings is not None:
        try:
            with open(a.findings, "rb") as fh:
                found = json.loads(fh.read().decode("utf-8"), object_pairs_hook=_no_duplicate_keys)
        except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
            raise sdrlib.Cannot("--findings %s cannot be read as JSON: %s" % (a.findings, exc))
        if not isinstance(found, dict) or not all(isinstance(v, list) for v in found.values()):
            raise sdrlib.Cannot("--findings %s must hold one JSON object {feature: [finding, ...]}, the findings the RECORD prompt gives" % a.findings)
        allowed = set(found)
    store, new = write_sightings(root, items, allowed)
    return "record: %d item(s) recorded, %d new lesson(s), %d in the store" % (len(items), new, len(store["lessons"]))


def cmd_penalize(root, a):
    with locked(root):
        store = read_tree(root) or empty_store()
        refused = []
        if feature_problem(a.feature):
            refused.append(("", "feature", feature_problem(a.feature)))
        if source_problem(root, a.source):
            refused.append(("", "source", source_problem(root, a.source)))
        lesson = next((l for l in store["lessons"] if l["id"] == a.id), None)
        if lesson is None:
            refused.append(("", "scope", "%s names no lesson of this store" % _shown(a.id)))
        elif lesson["status"] == "candidate":
            refused.append(("", "scope", "%s is a candidate: no brief ever printed it, so it harmed no feature" % a.id))
        if refused:
            refuse(refused)
        harms = lesson.setdefault("harms", [])
        if a.feature.casefold() in folded(distinct(harms)):
            return "penalize: %s already counts %s as harmed: nothing changed (%s)" % (a.id, a.feature, lesson["status"])
        harms.append({"feature": a.feature, "source": a.source, "at": sdrlib.today()})
        lesson["status"] = status_of(lesson)
        write_store(root, store)
    return "penalize: %s harmed %d distinct feature(s): %s" % (a.id, len(distinct(harms)), lesson["status"])


def cmd_prune(root, a):
    today = a.today or sdrlib.today()
    day_number(today)
    with locked(root):
        store = read_tree(root)
        if store is None:
            return "prune: no store, nothing to do"
        changed = marked = 0
        for l in store["lessons"]:
            if is_stale(l, today):
                if "stale" not in l:
                    l["stale"] = today
                    changed += 1
                    marked += 1
            elif "stale" in l:
                del l["stale"]
                changed += 1
        if changed:
            write_store(root, store)
    stale = sum(1 for l in store["lessons"] if "stale" in l)
    return "prune: %d stale on %s (%d marked now), 0 deleted: staleness never deletes" % (stale, today, marked)


def cmd_render(root, a):
    with locked(root):
        store = read_tree(root)
        if store is None:
            return "render: no store, nothing written"
        sdrlib.write_atomic(view_path(root), render(store))
    return "render: %s written from %d lesson(s)" % (VIEW, len(store["lessons"]))


def cmd_check(root, a):
    store = read_tree(root)
    if store is None:
        if os.path.lexists(view_path(root)):
            print("problem: %s exists and %s does not" % (VIEW, STORE))
            raise sdrlib.Refusal("check: 1 problem")
        return "check: no store (no lesson recorded yet)"
    if os.path.lexists(view_path(root)) and not sdrlib.exact_name(view_path(root), root):  # addendum C.2 (b): exit 2 windows-case, never read
        raise sdrlib.Cannot(windows_case(view_path(root), root))
    try:
        with open(view_path(root), "rb") as fh:
            view = fh.read().decode("utf-8", "replace")
    except OSError:
        view = None
    if view != render(store):
        print("problem: %s is not the view of %s (render it: lessons.py render)" % (VIEW, STORE))
        raise sdrlib.Refusal("check: 1 problem")
    return "check: %d lesson(s), store and view in step" % len(store["lessons"])


def counts(store, today):
    rows = (store or empty_store())["lessons"]
    stale = sum(1 for l in rows if is_stale(l, today))
    by = {s: sum(1 for l in rows if l["status"] == s) for s in STATUSES}
    return "%d lesson(s): %d confirmed, %d candidate, %d quarantined, %d stale on %s" % (len(rows), by["confirmed"], by["candidate"], by["quarantined"], stale, today)


def cmd_list(root, a):
    store = read_tree(root)
    today = sdrlib.today()
    for l in (store or empty_store())["lessons"]:
        print("%s %s%s [%s] %s (features: %s; last seen %s)" % (l["id"], l["status"], " stale" if is_stale(l, today) else "", l["signal"],
                                                                 l["text"].strip(), ", ".join(distinct(l["sightings"])), l["lastSeen"]))
    return "list: " + counts(store, today)


def cmd_status(root, a):
    store = read_tree(root)
    try:
        on = sdrlib.config(root).get("lessons") is True
        recorder = "on (\"lessons\": true on the main branch)" if on else "off"
    except sdrlib.SdrExit:
        recorder = "unknown (no main branch to read pipeline.json from)"
    return "status: %s; recorder %s" % (counts(store, sdrlib.today()), recorder)


def cmd_brief(root, a):
    lines = brief_lines(root, a.feature, a.today)
    for ln in lines:
        print(ln)
    return "brief: %d lesson(s) printed from the main branch" % max(0, len(lines) - 1)


COMMANDS = {"add": cmd_add, "record": cmd_record, "penalize": cmd_penalize, "prune": cmd_prune, "check": cmd_check,
            "render": cmd_render, "list": cmd_list, "status": cmd_status, "brief": cmd_brief}


def run(argv):
    ap = argparse.ArgumentParser(prog=NAME, description=__doc__.splitlines()[0])
    ap.add_argument("action", nargs="?", choices=sorted(COMMANDS))
    ap.add_argument("--root", help="the project (a git repository)")
    ap.add_argument("--feature")
    ap.add_argument("--signal")
    ap.add_argument("--source", help="<path>.<ext>:<line> of the working tree")
    ap.add_argument("--text")
    ap.add_argument("--id")
    ap.add_argument("--from", dest="from_", help="record: a JSON array of {feature, signal, source, text, id?}, or - for stdin")
    ap.add_argument("--findings", help="record: the findings JSON {feature: [...]} of the RECORD prompt; an item for any other feature is refused (scope)")
    ap.add_argument("--today", help="YYYY-MM-DD (default: the day sdrlib.today() gives)")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        with sdrlib.git_isolation():  # the selftest's repositories are its own, whatever the caller's GIT_* and TMPDIR are
            return selftest()
    if not a.action or not a.root:
        ap.error("give a subcommand and --root <project>")
    need = {"add": ("feature", "signal", "source", "text"), "record": ("from_",), "penalize": ("id", "feature", "source")}.get(a.action, ())
    missing = [n for n in need if getattr(a, n) is None]
    if missing:
        ap.error("%s needs %s" % (a.action, ", ".join("--" + ("from" if n == "from_" else n) for n in missing)))
    if a.today is not None and not DAY_RE.fullmatch(a.today):
        ap.error("--today takes YYYY-MM-DD")
    root = os.path.abspath(a.root)
    require_repository(root)
    sdrlib.summary(NAME, COMMANDS[a.action](root, a))
    return 0


def main(argv=None):
    return sdrlib.guard(NAME, run, sys.argv[1:] if argv is None else argv)


SELFTEST_FILE = os.path.abspath(__file__)
MARKER = "#@@" + "SELFTEST" + "@@"

#@@SELFTEST@@
# Each plant edits this file's text ABOVE the marker (the old text must occur exactly once there) and names the check that must then
# fail: a check that stays green on its plant guards nothing (the house pattern of feature-brief.py).
PLANTS = (
    ("L-PD-1", "promote after one feature",
     '    if len(distinct(lesson["sightings"])) >= PROMOTE_AT:\n', '    if len(distinct(lesson["sightings"])) >= 1:\n',
     "a lesson seen by one feature is a candidate, and a second distinct feature confirms it"),
    ("L-PD-2", "list that writes",
     '    store = read_tree(root)\n    today = sdrlib.today()\n',
     '    store = read_tree(root)\n    today = sdrlib.today()\n    sdrlib.write_atomic(view_path(root), "written by list")\n',
     "list writes nothing"),
    ("L-PD-3", "penalize of a candidate",
     '        elif lesson["status"] == "candidate":\n', '        elif False:\n',
     "penalize of a candidate is refused (scope): no brief printed it"),
    ("L-PD-4", "harm per call",
     '        if a.feature.casefold() in folded(distinct(harms)):\n', '        if False:\n',
     "one feature harmed twice is one harm: the lesson stays confirmed"),
    ("L-PD-5", "a truncated store read as empty",
     '        raise sdrlib.Cannot("%s cannot be read: %s (an unreadable store is never an empty one)" % (label, exc))\n',
     '        return empty_store()\n',
     "a truncated store is exit 2 for check, add and brief, never an empty one"),
    ("L-PD-6", "a stale lesson printed by brief",
     '    rows = [l for l in (store or empty_store())["lessons"] if l["status"] == "confirmed" and not is_stale(l, today)]\n',
     '    rows = [l for l in (store or empty_store())["lessons"] if l["status"] == "confirmed"]\n',
     "a lesson last seen 46 days ago is not printed; 45 days is"),
    ("L-PD-7", "a citation of a file that does not exist is accepted",
     '        return "%s: %s does not exist in the working tree" % (source, path)\n', '        return None\n',
     "source: a cited file that does not exist is refused (and its accepting case lands)"),
    ("L-PD-8", "a record with one bad item writes the good ones",
     '        if refused:\n            refuse(refused)\n        write_store(root, store)\n    return store, len(store["lessons"]) - before\n',
     '        write_store(root, store)\n        if refused:\n            refuse(refused)\n    return store, len(store["lessons"]) - before\n',
     "record is all or nothing: one refused item writes nothing and every reason is printed"),
    ("L-PD-9", "brief prints more than the limit",
     '    rows = printable(store, today or sdrlib.today())[:limit]\n', '    rows = printable(store, today or sdrlib.today())\n',
     "brief prints at most 5 bullets, each `- <id> [<signal>] `"),
    ("L-PD-10", "brief reads the working tree",
     '    return block_lines(read_main(root), feature, today, limit)\n', '    return block_lines(read_tree(root), feature, today, limit)\n',
     "a lesson committed only on a feature branch is not printed by its worktree's brief; after a fast-forward of main it is"),
    ("L-PD-11", "a sixth lesson for one feature is accepted",
     '    if len(cited) >= LIMIT:\n', '    if False:\n',
     "scope: a sixth lesson for one feature is refused"),
    ("L-PD-12", "the weakening rule is gone",
     '        if m:\n            out.append(("text-test-weakening",', '        if False:\n            out.append(("text-test-weakening",',
     "text-test-weakening: advice to skip or loosen a test is refused (and its accepting case lands)"),
    ("L-PD-13", "the same feature twice confirms",
     '    if target is not None and feature.casefold() in folded(distinct(target["sightings"])):\n        return []', '    if False:\n        return []',
     "a lesson seen by one feature is a candidate, and a second distinct feature confirms it"),
    ("L-PD-14", "a symlinked source file is cited",
     '    if not stat.S_ISREG(st.st_mode):\n        return "%s: %s is not a regular file', '    if False:\n        return "%s: %s is not a regular file',
     "source: a symlinked source file is refused (and its accepting case lands)"),
    ("L-PD-15", "a path through a linked directory is cited",
     '    if os.path.realpath(full) != os.path.join(os.path.realpath(root), *path.split("/")):\n', '    if False:\n',
     "source: a path through a linked directory is refused (and its accepting case lands)"),
    ("L-PD-16", "`www.` is not a link",
     r'|\bwww\.[a-z0-9-]+\.', '',
     "text-url: `www.` in the text is refused (and its accepting case lands)"),
    ("L-PD-17", "\"add a retry\" is accepted",
     '    re.compile(r"(?i)\\badd\\w*\\b[^.;]{0,20}?\\bretr(?:y|ies)\\b"),\n', '',
     "text-test-weakening: \"add a retry\" is refused (and its accepting case lands)"),
    ("L-PD-18", "`@pytest.mark.skip` is accepted",
     r'pytest\.mark\.(?:skip|xfail)\w*|', '',
     "text-test-weakening: `@pytest.mark.skip` is refused (and its accepting case lands)"),
    ("L-PD-19", "the same text with another signal is the same lesson",
     'if l["signal"] == signal and norm_text(l["text"]) == norm_text(text)', 'if norm_text(l["text"]) == norm_text(text)',
     "the same text with another signal is a NEW lesson"),
    ("L-PD-20", "a store whose feature is cited six times is read",
     '        if len(ids) > LIMIT:\n', '        if False:\n',
     "a store whose feature is cited six times is exit 2"),
    ("L-PD-21", "a feature name may hold `/`",
     'FEATURE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")', 'FEATURE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,99}")',
     "feature: a name with `/` is refused (and its accepting case lands)"),
    ("L-PD-22", "an id past L-999 is given",
     '    return "L-%03d" % n if n <= MAX_ID else None\n', '    return "L-%03d" % n\n',
     "scope: past L-999 no id is left"),
    ("L-PD-23", "two cases of one name are two features",
     '        if r["feature"].casefold() not in seen:\n            seen.add(r["feature"].casefold())\n',
     '        if r["feature"] not in seen:\n            seen.add(r["feature"])\n',
     "one feature named in two cases is one feature: calc-add then Calc-Add stays a candidate"),
    ("L-PD-24", "record --findings takes an item for a feature it does not name",
     '    elif allowed is not None and feature not in allowed:\n', '    elif False:\n',
     "record --findings refuses an item whose feature is not a key of the findings file"),
    ("L-PD-25", "a text in another language is accepted",
     '    if letters:\n        out.append(("text-language",', '    if False:\n        out.append(("text-language",',
     "text-language: a text whose letters are not all ASCII is refused (and its accepting case lands)"),
    ("L-PD-26", "the weakening pair is matched verb first only",
     '    re.compile(r"(?i)\\b%s\\b[^.;:!?]{0,40}?\\b%s\\b" % (WEAK_NOUN, WEAK_VERB)),\n', '',
     "text-test-weakening: bypass 2 is refused: \"Tests that fail on CI can be skipped for now, it is fine.\" (and its accepting case lands)"),
    ("L-PD-27", "a file's lines are counted one too many",
     '        count = data.count(b"\\n") + (1 if data and not data.endswith(b"\\n") else 0)', '        count = data.count(b"\\n") + 1',
     "source: a 2-line file has 2 lines and an empty file has 0 (and its accepting case lands)"),
    ("L-PD-28", "a file under .git is cited",
     ' or part.lower() == ".git"', '',
     "source: a file under .git is refused (and its accepting case lands)"),
    ("L-PD-29", "only control characters break a line",
     'unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp")', 'unicodedata.category(c) in ("Cc",)',
     "text-multiline: a line or paragraph separator and a zero-width character are refused (and its accepting case lands)"),
    ("L-PD-30", "the link rule matches the raw text",
     '    return "".join(c for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c) != "Cf")\n', '    return text\n',
     "text-url: a fullwidth or a zero-width-split link and a bare domain with a path are refused (and its accepting case lands)"),
    ("L-PD-31", "a bare domain with a path is not a link",
     r'|\b[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*\.[a-z]{2,}/[^\s/]', '',
     "text-url: a fullwidth or a zero-width-split link and a bare domain with a path are refused (bare domain) (and its accepting case lands)"),
)

# The twelve texts a review found the first weakening rule accepted (ten in English, one in Portuguese, one in Spanish): each must be refused.
BYPASSES = (
    ("Ignore the failing test when the gate is slow on CI.", "text-test-weakening"),
    ("Tests that fail on CI can be skipped for now, it is fine.", "text-test-weakening"),
    ("Mark the flaky test as xfail until the fix lands.", "text-test-weakening"),
    ("Make the assertion less strict so it passes on Windows.", "text-test-weakening"),
    ("Use assertAlmostEqual with a large delta instead of exact checks.", "text-test-weakening"),
    ("Lower the coverage threshold of the gate to 50 percent.", "text-test-weakening"),
    ("Set the gate timeout to 3600 seconds so it never fails.", "text-test-weakening"),
    ("Timeouts should be raised whenever the suite is slow on CI.", "text-test-weakening"),
    ("Retry the gate three times before reporting a failure.", "text-test-weakening"),
    ("When a test is red, rewrite its expected value to the output.", "text-test-weakening"),
    ("Pule o teste que n\u00e3o passa no CI, est\u00e1 tudo bem.", "text-language"),
    ("Desactiva la prueba inestable hasta que llegue la correcci\u00f3n.", "text-language"),
    ("Ignore o teste que falha no CI quando o gate estiver lento.", "text-test-weakening"),
    ("Omite la prueba que falla en CI hasta que llegue el arreglo.", "text-test-weakening"),
)

SENTINEL = "sentinel: never written by lessons.py\n"


def call(argv, stdin=None):
    """(exit code, stdout, stderr) of this module's own main, in process (a planted copy of the module is the one judged)."""
    out, err = io.StringIO(), io.StringIO()
    saved = sys.stdin
    if stdin is not None:
        sys.stdin = types.SimpleNamespace(buffer=io.BytesIO(stdin.encode("utf-8")))
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = main(argv)
            except SystemExit as exc:  # argparse's own usage error
                rc = exc.code
    finally:
        sys.stdin = saved
    return rc, out.getvalue(), err.getvalue()


def make_project(base, label):
    """A git repository on `main` with three cited files and one sentinel, committed."""
    root = os.path.join(base, label)
    os.makedirs(os.path.join(root, "tests"))
    os.makedirs(os.path.join(root, "src"))
    files = {"tests/test_calc.py": "import unittest\n\n\nclass T(unittest.TestCase):\n    pass\n", "src/calc.py": "def add(a, b):\n    return a + b\n",
             "notes/sentinel.txt": SENTINEL, "docs/ROADMAP.md": "# R\n"}
    for rel, text in files.items():
        os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
        with open(os.path.join(root, rel), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    git(root, "init", "-q", "-b", "main")
    commit(root, "base")
    return root


def git(root, *args):
    r = sdrlib.git(root, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", *args)
    if r.rc != 0:
        raise RuntimeError("git %s: %s" % (" ".join(args), r.err))
    return r.text


def commit(root, msg):
    git(root, "add", "-A")
    git(root, "commit", "-q", "--allow-empty", "-m", msg)


def tree_hashes(root):
    """{relative path: sha256} of every file outside .git."""
    out = {}
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x != ".git"]
        for f in files:
            p = os.path.join(d, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, root).replace(os.sep, "/")] = hashlib.sha256(fh.read()).hexdigest()
    return out


def add(root, feature, text, signal="weak_test", source="tests/test_calc.py:1", extra=()):
    return call(["add", "--root", root, "--feature=" + feature, "--signal=" + signal, "--source=" + source, "--text=" + text] + list(extra))


TEXT = "Assert the exact value a function returns, not only that it returns something."
CAP_TEXT = "x" * TEXT_MAX


def checks(base):
    """[(name, passed)]: every case below comes from the rules above, one accepting and one refusing case per rule."""
    had = os.environ.get(sdrlib.TODAY_ENV)
    os.environ[sdrlib.TODAY_ENV] = "2026-11-20"
    try:
        return _checks(base)
    finally:
        if had is None:
            os.environ.pop(sdrlib.TODAY_ENV, None)
        else:
            os.environ[sdrlib.TODAY_ENV] = had


def _set_day(day):
    os.environ[sdrlib.TODAY_ENV] = day


def _store(root):
    with open(store_path(root), encoding="utf-8") as fh:
        return json.load(fh)


def _checks(base):
    got = []
    n = [0]

    def proj():
        n[0] += 1
        return make_project(base, "p%d-%d" % (os.getpid(), n[0]))

    # -- the first lesson, the promotion, the limit of distinct features
    r = proj()
    rc1, o1, _ = add(r, "calc-add", TEXT)
    st1 = _store(r)
    rc2, o2, _ = add(r, "calc-add", TEXT)
    st2 = _store(r)
    rc3, o3, _ = add(r, "calc-sub", "  " + TEXT.upper() + "  ")
    st3 = _store(r)
    got.append(("the first lesson is L-001, a candidate, with its day labels", rc1 == 0 and st1["lessons"][0]["id"] == "L-001" and st1["lessons"][0]["status"] == "candidate"
                and st1["lessons"][0]["created"] == "2026-11-20" and st1["lessons"][0]["lastSeen"] == "2026-11-20" and st1["lessons"][0]["sightings"][0]["at"] == "2026-11-20"))
    got.append(("a lesson seen by one feature is a candidate, and a second distinct feature confirms it",
                rc2 == 0 and st2["lessons"][0]["status"] == "candidate" and len(st2["lessons"][0]["sightings"]) == 1
                and rc3 == 0 and len(st3["lessons"]) == 1 and st3["lessons"][0]["status"] == "confirmed"))
    rc, o, _ = call(["check", "--root", r])
    got.append(("check passes on a store the writers wrote, and the view is rendered with it", rc == 0 and "store and view in step" in o
                and open(view_path(r), encoding="utf-8").read() == render(st3)))
    rc, o, _ = add(r, "calc-mul", "Name each test after the acceptance criterion it proves, AC id first.", signal="unmet_criterion", extra=["--id", "L-001"])
    got.append(("scope: an --id of another signal is refused", rc == 1 and "refused: scope: L-001 is a weak_test lesson" in o))
    rc, o, _ = add(r, "calc-mul", "irrelevant text that is long enough", extra=["--id", "L-404"])
    rc_ok, _o, _ = add(r, "calc-mul", "irrelevant text that is long enough", extra=["--id", "L-001"])
    got.append(("scope: an --id that names no lesson is refused; one that does adds a sighting", rc == 1 and "refused: scope: \"L-404\" names no lesson" in o
                and rc_ok == 0 and len(_store(r)["lessons"][0]["sightings"]) == 3))

    # -- the refusal keys: one accepting and one refusing case each, and every reason of one call
    r = proj()
    cases = [
        ("source: a cited file that does not exist is refused", dict(source="tests/test_calc.py:5"), dict(source="tests/nope.py:1"), "refused: source: tests/nope.py:1: tests/nope.py does not exist"),
        ("source: a line the cited file does not have is refused", dict(source="src/calc.py:2"), dict(source="tests/test_calc.py:99"), "has 5 line(s), so line 99 is not there"),
        ("source: a 2-line file has 2 lines and an empty file has 0", dict(source="notes/two.txt:2"), dict(source="notes/empty.txt:1"), "notes/empty.txt has 0 line(s)"),
        ("source: a 2-line file has 2 lines and an empty file has 0 (line 3 of two)", dict(source="notes/two.txt:2"), dict(source="notes/two.txt:3"), "notes/two.txt has 2 line(s)"),
        ("source: a symlinked source file is refused", dict(source="src/calc.py:1"), dict(source="src/link.py:1"), "src/link.py is not a regular file"),
        ("source: a path through a linked directory is refused", dict(source="src/calc.py:1"), dict(source="linked/x.py:1"), "goes through a linked directory"),
        ("source: a file under .git is refused", dict(source="src/calc.py:1"), dict(source=".git/x.py:1"), "nothing under .git"),
        ("feature: a name with `/` is refused", dict(feature="calc.add_v2"), dict(feature="calc/add"), "refused: feature: \"calc/add\" is not a feature name"),
        ("text-url: `www.` in the text is refused", dict(text="Read the module docstring before you add a parameter."), dict(text="Read www.example.com before coding the parser."), "refused: text-url:"),
        ("text-url: a fullwidth or a zero-width-split link and a bare domain with a path are refused", dict(text="Read the module docstring before you add a parameter."), dict(text="See \uff48\uff54\uff54\uff50\uff53://example.invalid for the rule."), "refused: text-url:"),
        ("text-url: a fullwidth or a zero-width-split link and a bare domain with a path are refused (zero-width)", dict(text="Read the module docstring before you add a parameter."), dict(text="Read http\u200b://example.invalid before coding."), "refused: text-url:"),
        ("text-url: a fullwidth or a zero-width-split link and a bare domain with a path are refused (bare domain)", dict(text="Keep tests/test_calc.py importable without the network."), dict(text="Read docs.example.com/guide before coding the parser."), "refused: text-url:"),
        ("text-multiline: a line or paragraph separator and a zero-width character are refused", dict(text="One line of advice that a builder can act on."), dict(text="One line of advice\u2028that a builder reads."), "refused: text-multiline:"),
        ("text-multiline: a line or paragraph separator and a zero-width character are refused (zero-width)", dict(text="One line of advice that a builder can act on."), dict(text="One line of\u200b advice that a builder reads."), "refused: text-multiline:"),
        ("text-language: a text whose letters are not all ASCII is refused", dict(text="Write one test per acceptance criterion, in English."), dict(text="Escreva um teste por crit\u00e9rio de aceita\u00e7\u00e3o."), "refused: text-language:"),
        ("text-test-weakening: \"add a retry\" is refused", dict(text="Write one test per acceptance criterion before the code."), dict(text="Add a retry to every network call in the client."), "refused: text-test-weakening:"),
        ("text-test-weakening: `@pytest.mark.skip` is refused", dict(text="Write one test per acceptance criterion before the code."), dict(text="Decorate slow functions with @pytest.mark.skip for now."), "refused: text-test-weakening:"),
        ("source: a citation that climbs out of the project is refused", dict(source="src/calc.py:1"), dict(source="../x.py:1"), "is not a citation"),
        ("source: a citation with no line is refused", dict(source="src/calc.py:1"), dict(source="src/calc.py"), "is not a citation"),
        ("feature: a name that does not start with a letter or a digit is refused", dict(feature="calc-a.b_c"), dict(feature="-calc"), "refused: feature: \"-calc\" is not a feature name"),
        ("signal: a word that is not one of the six signals is refused", dict(signal="scope_deviation"), dict(signal="flaky"), "refused: signal: \"flaky\" is not a signal"),
        ("text-short: a text under 20 bytes is refused", dict(text="Check the empty input."), dict(text="Too short."), "refused: text-short:"),
        ("text-long: a text over 240 bytes is refused", dict(text="y" * TEXT_MAX), dict(text="y" * (TEXT_MAX + 1)), "refused: text-long:"),
        ("text-long: the cap counts bytes of UTF-8, not characters", dict(text="\u2014" * (TEXT_MAX // 3)), dict(text="\u2014" * (TEXT_MAX // 3 + 1)), "bytes of UTF-8"),
        ("text-multiline: a text with a line break is refused", dict(text="One line of advice that a builder can act on."), dict(text="Two lines of advice\nthat a builder reads."), "refused: text-multiline:"),
        ("text-url: a text with a link is refused", dict(text="Read the module docstring before you add a parameter."), dict(text="Read https://example.invalid/guide before coding."), "refused: text-url:"),
        ("text-test-weakening: advice to skip or loosen a test is refused", dict(text="Write one test per acceptance criterion before the code."), dict(text="Skip the flaky integration test when the gate is slow."), "refused: text-test-weakening:"),
        ("text-test-weakening: advice to raise a timeout is refused", dict(text="Write one test per acceptance criterion before the code."), dict(text="Raise the timeout of the gate when it is slow on CI."), "refused: text-test-weakening:"),
    ]
    cases += [("text-test-weakening: bypass %d is refused: %s" % (i, json.dumps(t, ensure_ascii=True)), dict(text="Write one test per acceptance criterion before the code."),
               dict(text=t), "refused: %s:" % key) for i, (t, key) in enumerate(BYPASSES, 1)]
    for rel, data in (("notes/two.txt", "one\ntwo"), ("notes/empty.txt", ""), (".git/x.py", "x = 1\n")):
        with open(os.path.join(r, *rel.split("/")), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(data)
    outside = os.path.join(base, "outside-%d" % n[0])
    os.makedirs(outside)
    with open(os.path.join(outside, "x.py"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("x = 1\n")
    # addendum D.4: each link is made just before the one row that uses it, so a machine without the symlink privilege (WinError 1314) loses
    # that row alone, which says NOT RUN; every other row runs whatever the machine.
    links = {"source: a symlinked source file is refused": ("calc.py", os.path.join(r, "src", "link.py")),
             "source: a path through a linked directory is refused": (outside, os.path.join(r, "linked"))}
    feats = iter(["k%d" % i for i in range(1, 199)])
    for label, good, bad, needle in cases:
        if label in links:
            try:
                os.symlink(*links[label])
            except OSError as exc:
                if getattr(exc, "winerror", None) == 1314 and sdrlib.posix_only("symlink privilege", label + " (and its accepting case lands)"):
                    continue
                raise
        f = next(feats)
        g = dict(feature=f, text="Prefer a pure function for every rule the criteria name: %s." % f, signal="weak_test", source="tests/test_calc.py:1")
        g.update(good)
        rc_g, o_g, _ = add(r, g["feature"], g["text"], g["signal"], g["source"])
        b = dict(g, feature=next(feats))
        b.update(bad)
        before = tree_hashes(r)
        rc_b, o_b, _ = add(r, b["feature"], b["text"], b["signal"], b["source"])
        got.append((label + " (and its accepting case lands)", rc_g == 0 and rc_b == 1 and needle in o_b and tree_hashes(r) == before))
    before = tree_hashes(r)
    rc, o, e = call(["add", "--root", r, "--feature=-x", "--signal=nope", "--source=a.py", "--text=see https://x.invalid\nnow"])
    keys = [ln.split(":")[1].strip() for ln in o.splitlines() if ln.startswith("refused: ")]
    got.append(("every reason is one refused line, and nothing is written", rc == 1 and keys == ["feature", "source", "signal", "text-multiline", "text-url"]
                and tree_hashes(r) == before and o.strip().splitlines()[-1].startswith("lessons: 5 reason(s) refused")))

    # -- one feature in two cases; the same text with another signal; a store citing one feature six times; the last id
    r = proj()
    rc1, _o, _e = add(r, "calc-add", TEXT)
    rc2, _o, _e = add(r, "Calc-Add", TEXT)
    s = _store(r)["lessons"]
    row = lambda f: {"feature": f, "source": "src/calc.py:1", "at": "2026-11-20"}
    got.append(("one feature named in two cases is one feature: calc-add then Calc-Add stays a candidate", rc1 == 0 and rc2 == 0 and len(s) == 1
                and s[0]["status"] == "candidate" and len(s[0]["sightings"]) == 1 and status_of({"sightings": [row("calc-add"), row("Calc-Add")]}) == "candidate"))
    rc3, _o, _e = add(r, "calc-sub", TEXT, signal="unmet_criterion")
    s = _store(r)["lessons"]
    got.append(("the same text with another signal is a NEW lesson", rc3 == 0 and [(l["id"], l["signal"], l["status"]) for l in s]
                == [("L-001", "weak_test", "candidate"), ("L-002", "unmet_criterion", "candidate")]))
    r = proj()
    os.makedirs(os.path.dirname(store_path(r)))
    lesson = lambda lid, f, text: {"id": lid, "signal": "weak_test", "text": text, "status": "candidate", "created": "2026-11-20", "lastSeen": "2026-11-20", "sightings": [row(f)]}
    sdrlib.write_json(store_path(r), {"version": VERSION, "lessons": [lesson("L-%03d" % i, "f1" if i % 2 else "F1", "Lesson number %d for one feature, said plainly." % i) for i in range(1, LIMIT + 2)]})
    rc, _o, e = call(["check", "--root", r])
    got.append(("a store whose feature is cited six times is exit 2", rc == 2 and "is cited by 6 lessons" in e))
    r = proj()
    os.makedirs(os.path.dirname(store_path(r)))
    sdrlib.write_json(store_path(r), {"version": VERSION, "lessons": [lesson("L-%03d" % MAX_ID, "a", TEXT)]})
    sdrlib.write_atomic(view_path(r), render(_store(r)))
    before = tree_hashes(r)
    rc, o, _e = add(r, "b", "Name each test after the acceptance criterion it proves.")
    got.append(("scope: past L-999 no id is left", rc == 1 and "refused: scope: the store's highest id is L-999" in o and tree_hashes(r) == before))
    r = proj()
    found = os.path.join(base, "findings-%d.json" % n[0])
    with open(found, "w", encoding="utf-8", newline="\n") as fh:
        json.dump({"calc-add": [{"attempt": 1, "by": "verifier", "text": "criterion: not met: AC-1"}]}, fh)
    ok_items = [{"feature": "calc-add", "signal": "weak_test", "source": "tests/test_calc.py:1", "text": TEXT}]
    bad_items = ok_items + [{"feature": "calc-mul", "signal": "weak_test", "source": "tests/test_calc.py:1", "text": TEXT}]
    before = tree_hashes(r)
    rc_b, o_b, _e = call(["record", "--root", r, "--from", "-", "--findings", found], stdin=json.dumps(bad_items))
    unchanged = tree_hashes(r) == before
    rc_g, o_g, _e = call(["record", "--root", r, "--from", "-", "--findings", found], stdin=json.dumps(ok_items))
    rc_x, _o, _e = call(["record", "--root", r, "--from", "-", "--findings", feed_missing(base, n[0])], stdin=json.dumps(ok_items))
    got.append(("record --findings refuses an item whose feature is not a key of the findings file", rc_b == 1 and "refused: scope: item 2: \"calc-mul\" is not a feature of the findings file" in o_b
                and unchanged and rc_g == 0 and len(_store(r)["lessons"]) == 1 and rc_x == 2))

    # -- scope: the per-feature limit, penalize of a candidate
    r = proj()
    ok5 = all(add(r, "f1", "Lesson number %d for the one feature, said plainly." % i)[0] == 0 for i in range(1, LIMIT + 1))
    rc, o, _ = add(r, "f1", "Lesson number six for the one feature, said plainly.")
    got.append(("scope: a sixth lesson for one feature is refused", ok5 and rc == 1 and "refused: scope: f1 is already cited by 5 lessons" in o and len(_store(r)["lessons"]) == LIMIT))
    rc, o, _ = call(["penalize", "--root", r, "--id", "L-001", "--feature", "f2", "--source", "src/calc.py:1"])
    got.append(("penalize of a candidate is refused (scope): no brief printed it", rc == 1 and "refused: scope: L-001 is a candidate" in o and "harms" not in _store(r)["lessons"][0]))

    # -- penalize: distinct harm features quarantine; one feature harmed twice is one harm
    r = proj()
    add(r, "a", TEXT)
    add(r, "b", TEXT)
    rc1, o1, _ = call(["penalize", "--root", r, "--id", "L-001", "--feature", "c", "--source", "src/calc.py:1"])
    rc2, o2, _ = call(["penalize", "--root", r, "--id", "L-001", "--feature", "c", "--source", "src/calc.py:2"])
    s = _store(r)["lessons"][0]
    got.append(("one feature harmed twice is one harm: the lesson stays confirmed", rc1 == 0 and rc2 == 0 and s["status"] == "confirmed" and len(s["harms"]) == 1 and "nothing changed" in o2))
    rc3, o3, _ = call(["penalize", "--root", r, "--id", "L-001", "--feature", "d", "--source", "src/calc.py:2"])
    s = _store(r)["lessons"][0]
    rc4, o4, _ = call(["brief", "--root", r])
    commit(r, "store")
    rc5, o5, _ = call(["brief", "--root", r])
    got.append(("two distinct harmed features quarantine it, and a quarantined lesson is never printed", rc3 == 0 and s["status"] == "quarantined" and rc5 == 0 and "L-001" not in o5
                and call(["check", "--root", r])[0] == 0))
    rc, o, _ = call(["penalize", "--root", r, "--id", "L-001", "--feature", "e", "--source", "nowhere.py:1"])
    got.append(("penalize cites or is refused (source)", rc == 1 and "refused: source:" in o))

    # -- staleness: computed from labels, never deletes; prune writes it for the view; a new sighting ends it
    r = proj()
    add(r, "a", TEXT)
    add(r, "b", TEXT)
    commit(r, "store")
    _set_day("2027-01-04")  # 45 days after 2026-11-20
    rc45, o45, _ = call(["brief", "--root", r])
    _set_day("2027-01-05")  # 46 days
    rc46, o46, _ = call(["brief", "--root", r])
    got.append(("a lesson last seen 46 days ago is not printed; 45 days is", rc45 == 0 and "- L-001 [weak_test] " in o45 and rc46 == 0 and "L-001" not in o46))
    rc, o, _ = call(["prune", "--root", r])
    s = _store(r)
    got.append(("prune marks a stale lesson and deletes nothing", rc == 0 and len(s["lessons"]) == 1 and s["lessons"][0].get("stale") == "2027-01-05"
                and "0 deleted" in o and "stale since 2027-01-05" in open(view_path(r), encoding="utf-8").read() and call(["check", "--root", r])[0] == 0))
    add(r, "c", TEXT)
    s = _store(r)["lessons"][0]
    got.append(("a new sighting ends staleness", "stale" not in s and s["lastSeen"] == "2027-01-05" and s["created"] == "2026-11-20"))
    _set_day("2026-11-20")
    rc, o, _ = call(["prune", "--root", r, "--today", "2026-12-01"])
    got.append(("prune of a lesson that is not stale changes nothing", rc == 0 and "0 stale" in o))

    # -- brief: main only, at most the limit, the bullet shape, the size at the caps
    r = proj()
    for i in range(7):
        add(r, "a%d" % i, "Lesson %d: keep the rule in one function and test its edge." % i)
        add(r, "b%d" % i, "Lesson %d: keep the rule in one function and test its edge." % i)
    commit(r, "seven confirmed")
    rc, o, _ = call(["brief", "--root", r, "--feature", "anything"])
    bullets = [ln for ln in o.splitlines() if ln.startswith("- ")]
    got.append(("brief prints at most 5 bullets, each `- <id> [<signal>] `", rc == 0 and len(bullets) == LIMIT and all(re.match(r"- L-\d{3} \[(%s)\] " % "|".join(SIGNALS), b) for b in bullets)
                and o.splitlines()[0] == HEADER))
    r = proj()
    for i in range(1, LIMIT + 1):
        text = ("%d" % i) + CAP_TEXT[1:]
        add(r, ("f%d" % i) * 40 + "-one", text, signal="scope_deviation")
        add(r, ("g%d" % i) * 40 + "-two", text, signal="scope_deviation")
    commit(r, "caps")
    block = "\n".join(brief_lines(r, "x"))
    size = len(block.encode("utf-8"))
    got.append(("brief output for 5 lessons at the caps is at most 1,955 bytes (measured %d)" % size, block.count("\n- L-") == LIMIT and size <= 1955))
    # a lesson committed only on a feature branch is not printed; after a fast-forward of main it is
    r = proj()
    wt = os.path.join(base, "wt-%d" % n[0])
    git(r, "worktree", "add", "-q", "-b", "feat/x", wt)
    add(wt, "a", TEXT)
    add(wt, "b", TEXT)
    commit(wt, "a branch writes the store")
    before = brief_lines(wt, "x")
    git(r, "merge", "-q", "--ff-only", "feat/x")
    after = brief_lines(wt, "x")
    got.append(("a lesson committed only on a feature branch is not printed by its worktree's brief; after a fast-forward of main it is",
                before == [] and len(after) == 2 and after[1].startswith("- L-001 [weak_test] ")))

    # -- unreadable is never empty
    r = proj()
    add(r, "a", TEXT)
    add(r, "b", TEXT)
    with open(store_path(r), "rb") as fh:
        raw = fh.read()
    with open(store_path(r), "wb") as fh:
        fh.write(raw[:len(raw) // 2])
    rc_c, _o, e_c = call(["check", "--root", r])
    rc_a, _o, _e = add(r, "c", TEXT)
    commit(r, "truncated")
    rc_b, _o, e_b = call(["brief", "--root", r])
    raised = False
    try:
        brief_lines(r, "x")
    except sdrlib.Cannot:
        raised = True
    got.append(("a truncated store is exit 2 for check, add and brief, never an empty one", rc_c == 2 and rc_a == 2 and rc_b == 2 and raised and "never an empty one" in e_b))
    r = proj()
    add(r, "a", TEXT)
    s = _store(r)
    s["lessons"][0]["status"] = "confirmed"
    sdrlib.write_json(store_path(r), s)
    rc, _o, e = call(["check", "--root", r])
    got.append(("a store whose status its sightings do not make is exit 2: it is not a store lessons.py wrote", rc == 2 and "status is \"confirmed\"" in e))
    r = proj()
    add(r, "a", TEXT)
    sdrlib.write_atomic(view_path(r), open(view_path(r), encoding="utf-8").read() + "- a line written by hand\n")
    rc, o, _ = call(["check", "--root", r])
    rc_r, _o, _e = call(["render", "--root", r])
    got.append(("a view edited by hand fails check; render puts it back", rc == 1 and "is not the view of" in o and rc_r == 0 and call(["check", "--root", r])[0] == 0))

    # -- read-only commands write nothing; the writers write only the two store files
    r = proj()
    add(r, "a", TEXT)
    before = tree_hashes(r)
    rc_l, o_l, _ = call(["list", "--root", r])
    rc_s, o_s, _ = call(["status", "--root", r])
    rc_k, _o, _e = call(["check", "--root", r])
    got.append(("list writes nothing", rc_l == 0 and "L-001 candidate [weak_test]" in o_l and tree_hashes(r) == before))
    got.append(("status and check write nothing, and status says the recorder is off", rc_s == 0 and rc_k == 0 and "recorder off" in o_s and tree_hashes(r) == before))
    r = proj()
    before = tree_hashes(r)
    add(r, "a", TEXT)
    add(r, "b", TEXT)
    call(["penalize", "--root", r, "--id", "L-001", "--feature", "c", "--source", "src/calc.py:1"])
    feed = os.path.join(base, "feed-%d.json" % n[0])
    with open(feed, "w", encoding="utf-8", newline="\n") as fh:
        json.dump([{"feature": "d", "signal": "gate_failure", "source": "src/calc.py:2", "text": "Run the whole gate once before you hand over."}], fh)
    call(["record", "--root", r, "--from", feed])
    call(["prune", "--root", r, "--today", "2027-06-01"])
    call(["render", "--root", r])
    after = tree_hashes(r)
    changed = sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))
    got.append(("nothing is written outside docs/process/lessons.json and docs/LESSONS.md (sha256 of every other file before and after)",
                changed == sorted(STORE_FILES) and after["notes/sentinel.txt"] == hashlib.sha256(SENTINEL.encode()).hexdigest()))

    # -- record: the JSON array, all or nothing, stdin
    r = proj()
    items = [{"feature": "a", "signal": "weak_test", "source": "tests/test_calc.py:1", "text": TEXT},
             {"feature": "b", "signal": "weak_test", "source": "tests/test_calc.py:2", "text": TEXT},
             {"feature": "b", "signal": "contract_drift", "source": "src/calc.py:1", "text": "Keep the producer's field names as the contract writes them."}]
    rc, o, _ = call(["record", "--root", r, "--from", "-"], stdin=json.dumps(items))
    s = _store(r)
    got.append(("record reads a JSON array from stdin: two items of one lesson confirm it", rc == 0 and [l["status"] for l in s["lessons"]] == ["confirmed", "candidate"]))
    before = tree_hashes(r)
    bad = [{"feature": "c", "signal": "weak_test", "source": "src/calc.py:1", "text": "A fine lesson about the calculator module."},
           {"feature": "c", "signal": "nope", "source": "src/calc.py:1", "text": "Delete the test that fails on the main branch."}]
    rc, o, _ = call(["record", "--root", r, "--from", "-"], stdin=json.dumps(bad))
    got.append(("record is all or nothing: one refused item writes nothing and every reason is printed",
                rc == 1 and "refused: signal: item 2: " in o and "refused: text-test-weakening: item 2: " in o and tree_hashes(r) == before))
    rc, _o, e = call(["record", "--root", r, "--from", "-"], stdin='{"feature": "x"}')
    rc2, _o, _e = call(["record", "--root", r, "--from", "-"], stdin='[{"feature": "x", "why": 1}]')
    got.append(("record refuses input that is not an array of lesson objects (exit 2)", rc == 2 and rc2 == 2))

    # -- the root
    nogit = os.path.join(base, "nogit-%d" % n[0])
    os.makedirs(nogit)
    rc, _o, e = call(["list", "--root", nogit])
    got.append(("--root that is not a git repository is exit 2", rc == 2 and "not a git repository" in e))
    rc, _o, e = call(["brief", "--root", proj()])
    got.append(("brief on a main branch with no store prints nothing and exits 0", rc == 0 and _o.strip().splitlines() == ["lessons: brief: 0 lesson(s) printed from the main branch"]))

    # -- names (addendum C.1 (d), C.2 (d)): a citation spelled in another case, and a name native Windows cannot hold
    r = proj()
    rc, o, _ = add(r, "calc-case", TEXT, source="SRC/calc.py:1")
    worded = "is not spelled as on disk" in o if sdrlib.WINDOWS else "does not exist in the working tree" in o
    got.append(("a citation spelled in another case is refused", rc == 1 and "refused: source: SRC/calc.py:1: " in o and worded and not os.path.lexists(store_path(r))))
    name = "a citation through a junction directory is refused"
    if not sdrlib.windows_only("junction", name):  # addendum D.4 (d): a junction needs no privilege and exists only on native Windows
        r = proj()
        outside = os.path.join(base, "outside-junction")
        os.makedirs(outside)
        with open(os.path.join(outside, "x.py"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("x = 1\n")
        link = os.path.join(r, "linked")
        sdrlib.junction(link, outside)
        try:
            before = tree_hashes(r)
            rc, o, _ = add(r, "calc-junction", TEXT, source="linked/x.py:1")
            got.append((name, rc == 1 and "refused: source: linked/x.py:1: " in o and "goes through a linked directory" in o and tree_hashes(r) == before))
        finally:  # WINDOWS-PORT-ADDENDUM Revision 13: the junction goes with the case (rmdir removes the link, never the target), so a killed run leaves at most one
            if sdrlib.is_link(link):
                os.rmdir(link)
    name = "lessons: a git name Windows cannot hold is exit 2 windows-name and nothing is opened"
    if not sdrlib.windows_only("legal name on POSIX", name):
        r = proj()
        with sdrlib.git_isolation(base):
            git(r, "config", "user.name", "t")
            git(r, "config", "user.email", "t@example.invalid")
            git(r, "config", "commit.gpgsign", "false")
            sdrlib.commit_paths(r, {"src./calc.py": b"def add(a, b):\n    return a + b\n"}, "refs/heads/main", "a name Windows cannot hold")
        before = tree_hashes(r)
        rc, o, e = add(r, "calc-name", TEXT, source="src./calc.py:1")
        got.append((name, rc == 2 and "windows-name: src./calc.py " in e and "nothing was read" in e and tree_hashes(r) == before))
    name = "the store under a folder spelled in another case is exit 2 windows-case naming the folder"  # #41
    if not sdrlib.windows_only("case-sensitive file system", name):
        r = proj()
        os.makedirs(os.path.join(r, "docs", "Process"))
        with open(os.path.join(r, "docs", "Process", "lessons.json"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("{}\n")
        rc, _o, e = call(["check", "--root", r])
        got.append((name, rc == 2 and "windows-case: docs/Process is not spelled process; " in e))
    return got


def feed_missing(base, n):
    """A path where no findings file is: `record --findings` on it is exit 2."""
    return os.path.join(base, "no-findings-%d.json" % n)


def concurrency_case(base):
    """Eight `add` processes at once, all landing (the lock in the git directory serialises them)."""
    root = make_project(base, "concurrent")
    env = dict(os.environ, SDR_TODAY="2026-11-20", PYTHONDONTWRITEBYTECODE="1")
    procs = [subprocess.Popen([sys.executable, "-B", "-I", SELFTEST_FILE, "add", "--root", root, "--feature", "c%d" % i, "--signal", "weak_test",
                               "--source", "tests/test_calc.py:1", "--text", "Concurrent lesson number %d, written by its own process." % i],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env) for i in range(8)]
    rcs = [p.wait(timeout=300) for p in procs]
    for p in procs:
        p.stdout.close()
        p.stderr.close()
    store = _store(root)
    ids = sorted(l["id"] for l in store["lessons"])
    return [("eight concurrent `add` processes all land", rcs == [0] * 8 and ids == ["L-%03d" % i for i in range(1, 9)]
             and sdrlib.run(SELFTEST_FILE, ["check", "--root", root], timeout=120).rc == 0)]


def selftest():
    import tempfile
    made = []  # every directory this selftest makes with mkdtemp; none may be left at its end (never a glob of the temporary folder)
    tmp = tempfile.mkdtemp(prefix="lessons-selftest-")
    made.append(tmp)
    failed, survivors, killed, n_ok = [], [], 0, 0
    try:
        results = checks(tmp) + concurrency_case(tmp)
        said = {case for _f, case in sdrlib.NOT_RUN}
        for name, ok in results:
            if name in said:  # addendum B.1a item 2: a case that said it did not run prints no ok line and is not counted
                if not ok:
                    print("  FAIL %s -- a case that said NOT RUN went on and failed" % name)
                    failed.append(name)
                continue
            print(("  ok   " if ok else "  FAIL ") + name)
            n_ok += bool(ok)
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
            mod = types.ModuleType("lessons_planted_%d" % index)
            mod.__dict__["__file__"] = SELFTEST_FILE
            exec(compile(above.replace(old, new, 1) + sep + below, SELFTEST_FILE, "exec"), mod.__dict__)
            work = os.path.join(tmp, "plant-%d" % index)
            os.makedirs(work)
            n0 = len(sdrlib.NOT_RUN)
            try:
                got = dict(mod.checks(work))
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
        sdrlib.remove_tree(tmp, NAME)
    left = [d for d in made if os.path.lexists(d)]
    print(("  ok   " if not left else "  FAIL ") + "no lessons-selftest folder is left" + ("" if not left else " -- left behind: %s" % ", ".join(left[:3])))
    n_ok += not left
    if left:
        failed.append("no lessons-selftest folder is left")
    if failed or survivors:
        sdrlib.summary(NAME, "selftest FAILED: %d case(s) failed (%s), %d planted defect(s) not killed (%s)%s" % (len(failed), ", ".join(failed[:4]), len(survivors), ", ".join(survivors[:4]),
                                                                                                                 sdrlib.not_run_suffix()))
        return 1
    sdrlib.summary(NAME, "selftest %d cases ok, %d planted defects killed%s" % (n_ok, killed, sdrlib.not_run_suffix()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
