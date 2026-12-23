# Layer: maintainer
"""Step 1's reading of the gate's exit 2, and the `**Handoff**` state of every refusal of Step 6, in `references/seed-phase.md`.

Two readings of the seeder's and the gate's own words, each of which fails in the direction nobody sees:

1. Step 1 tells an agent what to make of `speckit-gate.py status` printing no JSON line (exit 2). Read as "not in flight" a message that
   means real work exists, a half-built feature is reported absent in Steps 1, 5 and 7. So the text must keep ONE row that says "not in flight"
   (`no specs/ directory`, the typical first seed, and only after the root is shown to be the project root), every other row and the fall-through
   must say "in flight", each message the rows name must still be one the gate prints (the gate is read, never run), and the text must stop on a
   symbolic link in `specs/` (the gate reads a dangling one as `absent` with exit 0).
2. Step 5 lists the states the `**Handoff**` line may take and Step 6 leaves one per refusal. Every subcommand of `scripts/speckit-seed.py` (read by
   `ast`, never by a keyword search) needs a state of its own for a refusal (exit 1) and one for "could not run" (exit 2); a refusal key of the
   `pointer-` family is named where the pointer is written, and `pointer-busy` leads to `not rewritten this run`. A seeder with a fourth subcommand
   and no state fails here.

3. (P3-F3) Three sentences of Step 1 that were once dropped with no check noticing, and the list of states: the reading `<R>` is not the project root: the test
   did not run`, the rule `the first row that matches decides`, and the lists of states that are in flight, not in flight on their own, and (for the
   pointer's feature) in flight. The lists are compared with the gate's real state names (`STATES` of `speckit-gate.py`) and with the states the seeder's
   pointer leaves free (`IN_FLIGHT_FREE` of `speckit-seed.py`), both read by `ast`: a state dropped from the text (`built-unverified`), a name the gate does
   not have, a state named in two lists, or the pointer's list drifting from what the seeder refuses, fails. A pointer written by a previous seed and
   naming a feature that is `absent` (nothing specified, or no `specs/`) must read as NOT in flight, or the second seed would block itself.

4. (#4) Read from a feature branch, a feature already merged into the main branch is `refused` for the gate, the word it also has for work that
   really failed. Step 1 asks the seeder (`speckit-seed.py pointer <feature> --root <root> --state`) about every `refused` read in branch mode, Step 2
   counts done on that same answer, Step 6 item 3 states the rule the answer comes from, and Step 7 names every feature read that way. A sentence
   of those passages dropped, turned round or widened makes failed work read as finished, which nothing revisits. Two checks:
   (a) The passages are held WHOLE (`MERGED_PASSAGES`): the sha256 of each one's text, every run of whitespace squashed to one space, cut between two
   marks. This is the form of `SECTION_PINS` in `scripts/invariants/speckit.py`, copied here and not imported, because that plug-in cuts a text at
   its headings and these passages are paragraphs inside a step. Five pins: Step 1's paragraph on a `refused` read on a feature branch, Step 1's
   "what this test does not see" (the two are apart: the paragraphs between them state other rules, held by the checks of item 1), Step 2's rule
   with its exception, the rule sentence of Step 6 item 3, and the Step 7 bullet. **The pin does not judge the text.** It makes every change to a
   passage deliberate and visible in a diff: a changed passage fails until its pin is regenerated on purpose, by
   `python3 -B scripts/invariants/seed_states.py --pins`, which prints the table to paste over `MERGED_PASSAGES` in the same commit. A change of
   line breaks alone changes nothing.
   (b) A floor under a re-pin (`MERGED_HELD`, `MERGED_COUNTS`): the sentences that release a feature must still be there word for word, and the words
   `not in flight` and `counts as done` must occur as often as when they were written, in their paragraph and in their step. It judges those words
   and nothing else: a release written in other words, or in another step or file, passes it. Executing the procedure is what finds those.

5. The Spec Kit setup commit, which the person makes: Step 6 item 2c and section 2a step 5 of `references/speckit-cycle.md` must give the same rule.
   The owed paths are read from the seeder's read-only `owed` (`OWED_CALL`, with each text's own skill and root placeholders), which lists Spec Kit's
   install, the root .gitignore and the roadmap files that differ from HEAD outside `## Status` (`OWED_STATUS`), item 2c runs it every time (`OWED_EVERY_TIME`),
   `.specify/feature.json` alone owes nothing (`OWED_SKIP`), the command is `OWED_COMMIT` with `OWED_POINTER`
   in front for a tracked pointer, each text says what happens when nothing is owed (`OWED_NONE`), and neither text may still suggest the fixed list
   `FIXED_ADD`: in a project with no root .gitignore it made `git add` exit 128 and nothing was committed. The check reads those fragments, not the
   reasoning around them.

Run alone: `python3 scripts/check-consistency.py --only seed_states`.
"""

import ast
import hashlib
import os
import re
import sys

COPY = ("references/seed-phase.md", "references/index-phase.md", "references/speckit-cycle.md", "references/handover-prompt.md", "scripts/speckit-seed.py", "scripts/speckit-gate.py")

SEED_PHASE = "references/seed-phase.md"
HANDOVER = "references/handover-prompt.md"
INDEX_PHASE = "references/index-phase.md"
NOT_SKIPPED = "Step 6 is not skipped by a conversion"
SEEDER = "scripts/speckit-seed.py"
GATE = "scripts/speckit-gate.py"
# (a fragment of the gate's message, whether the row that names it reads "not in flight")
CAUSES = (("no specs/ directory", True), ("no .specify/ directory", False), ("inside the git repository", False))
STATE_OF = {"preflight": "pending — Spec Kit not installed or refused:", "constitution": "pending — constitution refused:", "pointer": "pending — pointer refused:"}
COULD_NOT_RUN = "could not run:"
FIX_CALL = "speckit-seed.py preflight --root <PROJECT-ROOT> --fix-gitignore"
STATE_CALL = "speckit-seed.py pointer <feature> --root <root> --state"
# the setup commit (Step 6 item 2c, and section 2a step 5 of the cycle): the paths are read from git, never written out; the fixed list failed on a project
# with no root .gitignore (`git add` exits 128 on a path that matches nothing, and nothing is committed)
# the root is the placeholder of each text (`<PROJECT-ROOT>` in seed-phase.md, `<P>` in the cycle); `-C` and `--untracked-files=normal` keep a new root .gitignore
# from being left out (a subdirectory, or `status.showUntrackedFiles=no`)
OWED_CALL = "`python3 %s/scripts/speckit-seed.py owed --root %s`"   # the seeder's read-only list of the owed paths (each text's own skill and root placeholders)
OWED_COMMIT = '`git add <the owed paths> && git commit -m "Spec Kit install and constitution"`'
OWED_POINTER = "`git rm --cached .specify/feature.json && `"
FIXED_ADD = "git add .specify .claude/skills .gitignore"
OWED_SKIP = "(`.specify/feature.json` alone owes nothing)"
OWED_STATUS = "outside its `## Status` block"   # a roadmap file is owed when it differs from HEAD outside that block (the owner's decision: Step 5 rewrites it on every run)
OWED_EVERY_TIME = "every time this item runs"   # item 2c finds the owed paths on every run, not only when item 1 kept a line or b wrote the region
NO_REFUSAL = ("owed",)   # seeder subcommands that write nothing and never refuse (exit 0 or 2): Step 5 needs only their `could not run` state
# what each text says when nothing is owed (the seed goes on to item d; the cycle's step 5 has nothing to commit)
OWED_NONE = {"Step 6 item 2c": "With no owed path and no tracked pointer file there is nothing to commit: go on to d.",
             "speckit-cycle.md section 2a step 5": "with neither, there is nothing to commit."}
# (#4) Where the rule is written: Step 1's paragraph (P1), Step 2's (P2), and the two steps whole. The marks are the first words of a paragraph.
P1_MARKS = ("**A `refused` read on a feature branch is asked once more, of the main branch.**", "**Before the first `status`:**")
P2_MARKS = ("**From a feature branch, a feature that is already merged into the main branch exits `1` here**", "**Every tie breaks toward `not done`, on purpose.**")
# (the passage, the mark it starts at, the mark it stops before, the sha256 of its squashed text). Each mark occurs exactly once in the file.
# Regenerated, never typed: `python3 -B scripts/invariants/seed_states.py --pins` prints these lines.
MERGED_PASSAGES = (
    ("Step 1: a `refused` read on a feature branch is asked of the main branch", "One `refused` is asked again before it counts, and only that one: the next paragraph.", "**Before the first `status`:**", "baa7261ceb3fa71ee526defe57984fd34ad9335b0c5a9f7af6f6cc2fae1c8261"),
    ("Step 1: what this test does not see", "**What this test does not see, said here so a `not in flight` is not read as more than it is.**", "If work is in flight → **do not run Step 6's pointer write.**", "3194410e21ef89e61f8818e1ab79d0e603483fb84cc2b0a01bb68b656944858c"),
    ("Step 2: the rule and its one exception", "For each feature name of each roadmap, run:", "**Every tie breaks toward `not done`, on purpose.**", "82d9dd7f836663a4053397cd70f0977cd24915e9e1555ae691653db71410a24a"),
    ("Step 6 item 3: the rule the answer comes from", "A feature already merged into the main branch is not in flight even from a feature branch:", "It checks one thing:", "d91514a241e0f783fb1ce5428e30d9a59646d48dc85315451be2f2f1b4b64ee6"),
    ("Step 7: the features read as merged are named", "- **every feature Step 1 read as merged from a feature branch**", "- which feature is next, and what Step 6 did:", "5feed48f6eba60334190876b00035941d6566608ea889251e44dd49314d332a1"),
)
# (what is held, where, the text; whitespace squashed)
MERGED_HELD = (
    ("Step 1's command", "p1", "python3 <skill-dir>/scripts/" + STATE_CALL),
    ("Step 1 asks about a `refused` read in branch mode", "p1", 'For every feature whose line says `"state":"refused"` together with `"mode":"branch"`, run:'),
    ("Step 1's release sentence", "p1", 'When that line says `"state":"done"`, the feature is merged: **not in flight**.'),
    ("every other answer stays refused and in flight", "p1", '**Every other answer leaves it `refused` and in flight:** `"state":"refused"`, any other state, no JSON line, any exit code other than `0`.'),
    ("nothing but that one `done` releases a refused feature", "p1", "Nothing but that one `done` releases a `refused` feature, on any branch;"),
    ("Step 2's rule has one exception and says where", "step2", "Exit `1` = not done, with one exception, stated in the next paragraph and nowhere else."),
    ("Step 2's release sentence", "p2", "When it exits `1` **and** Step 1's `" + STATE_CALL + '` answered `"state":"done"` for that same feature, the feature **counts as done**:'),
    ("every other exit 1 stays not done", "p2", "**Every other exit `1` stays not done**, and so does every exit `2`:"),
    ("Step 7 names every feature read as merged", "step7", '- **every feature Step 1 read as merged from a feature branch** (its `--state` answer was `"state":"done"`), by name, with the branch the seed ran on'),
)
# (where, the words, how many times exactly): a second release beside the held one changes a count. Measured on the text this check was written for.
MERGED_COUNTS = (("p1", "not in flight", 1), ("p1", '"state":"done"', 1), ("p2", "counts as done", 1), ("p2", '"state":"done"', 1),
                 ("step1", "not in flight", 5), ("step2", "counts as done", 2))


def section(text, start, end):
    i = text.find(start)
    j = text.find(end, i + len(start)) if i >= 0 else -1
    return text[i:j] if i >= 0 and j >= 0 else ""


def passage_hashes(text):
    """[(name, sha256 or None)] of MERGED_PASSAGES in `text`: the text from the start mark up to the end mark, whitespace squashed, hashed. None when
    a mark does not occur exactly once, or the end mark does not follow the start mark (a passage that cannot be cut is never a pass)."""
    flat = " ".join(text.split())
    out = []
    for name, start, end, _pin in MERGED_PASSAGES:
        start, end = " ".join(start.split()), " ".join(end.split())
        i = flat.find(start)
        j = flat.find(end, i + len(start)) if i >= 0 else -1
        ok = flat.count(start) == 1 and flat.count(end) == 1 and j > i
        out.append((name, hashlib.sha256(flat[i:j].strip().encode("utf-8")).hexdigest() if ok else None))
    return out


def table_rows(block):
    """[(first cell, middle cell, last cell)] of the rows of a three-column table."""
    rows = []
    for line in block.split("\n"):
        if line.startswith("|") and not re.match(r"\|[\s|:-]+\|?$", line):
            cells = [c.strip() for c in line.strip().strip("|").split(" | ")]
            if len(cells) == 3 and cells[0] != "The gate says":
                rows.append(tuple(cells))
    return rows


def literal_tuple(text, name):
    """The module-level `name = (...)` of a Python source as a tuple of strings, read by `ast`, or None."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            try:
                value = ast.literal_eval(node.value)
            except ValueError:
                return None
            return tuple(value) if isinstance(value, (tuple, list)) and all(isinstance(v, str) for v in value) else None
    return None


def ticked(fragment):
    return set(re.findall(r"`([a-z-]+)`", fragment or ""))


def seeder_facts(text):
    """(subcommands, pointer-family keys) of speckit-seed.py from its syntax tree, or (None, None, why)."""
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return None, None, "%s does not parse: %s" % (SEEDER, exc)
    subs, keys, preflight = set(), set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "PREFLIGHT_KEYS" for t in node.targets):
            try:
                preflight = set(ast.literal_eval(node.value))
            except ValueError:
                return None, None, "PREFLIGHT_KEYS of %s is not a literal" % SEEDER
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add_parser" and node.args and isinstance(node.args[0], ast.Constant):
            subs.add(node.args[0].value)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and re.fullmatch(r"pointer-[a-z]+(?:-[a-z]+)*", node.value):
            keys.add(node.value)
    return subs, keys - preflight, "" if subs else "%s registers no subcommand" % SEEDER


def run(ctx):
    text, gate, seeder = ctx.read(*SEED_PHASE.split("/")), ctx.read(*GATE.split("/")), ctx.read(*SEEDER.split("/"))
    ctx.check("seed_states: %s, %s and %s can be read" % (SEED_PHASE, GATE, SEEDER), None not in (text, gate, seeder))
    if None in (text, gate, seeder):
        return
    step1 = section(text, "## Step 1 —", "## Step 2 —")
    rows = table_rows(section(step1, "| The gate says", "**What this test does not see"))
    ctx.check("seed_states: Step 1 has the table of the gate's exit 2 messages (at least four rows)", len(rows) >= 4, "%d rows" % len(rows))
    for fragment, not_in_flight in CAUSES:
        mine = [r for r in rows if fragment in r[0]]
        ctx.check("seed_states: the gate still prints `%s` and Step 1 has one row for it" % fragment, fragment in gate and len(mine) == 1,
                  "in the gate: %s; rows: %d" % (fragment in gate, len(mine)))
        if len(mine) == 1:
            reading = mine[0][2].lower()
            says_not = "not in flight" in reading
            ctx.check("seed_states: the row for `%s` reads %s" % (fragment, "NOT in flight (after the root is shown to be the project root)" if not_in_flight else "IN flight"),
                      says_not == not_in_flight and (("in flight" in reading) if not not_in_flight else ("project root" in mine[0][1] and "is the project root" in reading)),
                      "reading cell: %s" % mine[0][2][:160])
    others = [r for r in rows if not any(f in r[0] for f, _n in CAUSES)]
    ctx.check("seed_states: a message that matches no row counts as in flight (the last row says so and no other row says `not in flight`)",
              len(others) >= 1 and all("not in flight" not in r[2].lower() and "in flight" in r[2].lower() for r in others), "; ".join(r[0][:40] for r in others))
    ctx.check("seed_states: Step 1 stops on a symbolic link in specs/ before Step 5 (the gate reads a dangling one as absent, exit 0)",
              "find <root>/specs -maxdepth 1 -type l" in step1 and "stops the seed before Step 5" in step1, "the `find ... -type l` command or its stop is missing")

    n1 = " ".join(step1.split())
    ctx.check("seed_states: Step 1 says the first row that matches decides", "the first row that matches decides" in n1, "the sentence is gone from Step 1")
    rows_text = " ".join(r[2] for r in rows if "no specs/ directory" in r[0])
    ctx.check("seed_states: the no-specs row says a root that is not the project root means the test did not run", "`<R>` is not the project root: the test did not run" in rows_text,
              "the row's reading cell: %s" % rows_text[:200])
    states, free = literal_tuple(gate, "STATES"), literal_tuple(seeder, "IN_FLIGHT_FREE")
    ctx.check("seed_states: the gate's STATES and the seeder's IN_FLIGHT_FREE can be read by ast", states is not None and free is not None and set(free) <= set(states or ()),
              "STATES %s, IN_FLIGHT_FREE %s" % (states, free))
    if states is not None and free is not None:
        m_a = re.search(r"Work is in flight if \*\*any\*\* of them has state (.*?), or if the pointer", n1)
        m_b = re.search(r"the pointer's feature has state (.*?) \(", n1)
        m_c = re.search(r"A roadmap feature in state (.*?) that nobody has started building is not in flight on its own", n1)
        m_d = re.search(r"The pointer's feature in state (.*?) is not in flight either", n1)
        a, b, c, d = (ticked(m.group(1)) if m else None for m in (m_a, m_b, m_c, m_d))
        ctx.check("seed_states: Step 1 has the four lists of states (in flight, the pointer's in flight, not in flight on their own, the pointer's not in flight)", None not in (a, b, c, d),
                  "missing: %s" % [n for n, v in zip("abcd", (a, b, c, d)) if v is None])
        if None not in (a, b, c, d):
            named = a | b | c | d
            ctx.check("seed_states: every state Step 1 names is one the gate prints, and every state the gate prints (but `done`, and the ones the pointer leaves free) is named",
                      named <= set(states) and set(states) - {"done"} <= named, "unknown to the gate: %s; the gate's states not named: %s" % (sorted(named - set(states)), sorted(set(states) - {"done"} - named)))
            ctx.check("seed_states: `built-unverified`, `building` and `refused` are in flight in Step 1, and no state is both in flight and not in flight on its own", {"building", "built-unverified", "refused"} == a and not (a & c) and not (a & b),
                      "in flight: %s; not in flight on its own: %s; the pointer's in flight: %s" % (sorted(a), sorted(c), sorted(b)))
            ctx.check("seed_states: the states in flight for the pointer's feature are exactly the ones the seeder's pointer will not move off (the gate's states minus IN_FLIGHT_FREE), and `absent` and `done` are not in flight",
                      b == set(states) - set(free) - a and d == set(free) and "absent" in d,
                      "Step 1 says in flight for the pointer: %s; the seeder refuses for: %s; Step 1 says not in flight: %s; the seeder leaves free: %s" % (sorted(b), sorted(set(states) - set(free) - a), sorted(d), sorted(free)))

    n2 = " ".join(section(text, "## Step 2 —", "## Step 3 —").split())
    where = {"step1": n1, "step2": n2, "step7": " ".join(section(text, "## Step 7 —", "## Steps 8-10").split()),
             "p1": section(n1 + " " + P1_MARKS[1], *P1_MARKS), "p2": section(n2 + " " + P2_MARKS[1], *P2_MARKS)}
    pins = dict((name, pin) for name, _s, _e, pin in MERGED_PASSAGES)
    changed = ["%s: %s" % (name, "its marks do not occur exactly once, in order" if got is None else "the text changed (sha256 %s, pinned %s)" % (got[:12], pins[name][:12]))
               for name, got in passage_hashes(text) if got != pins[name]]
    ctx.check("seed_states: (#4) the five passages that state the merged-feature rule (Step 1 twice, Step 2, Step 6 item 3, Step 7) are the pinned ones",
              not changed, "\n".join(changed) + "\na deliberate edit regenerates the pin in the same commit: `python3 -B scripts/invariants/seed_states.py --pins` prints MERGED_PASSAGES")
    wrong = ["no longer says (%s): %s" % (what, held) for what, place, held in MERGED_HELD if held not in where[place]]
    wrong += ["`%s` occurs %d time(s) in %s, not %d" % (words, where[place].count(words), place, want)
              for place, words, want in MERGED_COUNTS if where[place].count(words) != want]
    ctx.check("seed_states: (#4) under any re-pin, Steps 1, 2 and 7 still hold word for word the sentences that release a merged feature, and the words `not in flight` "
              "and `counts as done` occur as often as when they were written (a floor: it judges those words only)", not wrong, "\n".join(wrong))

    subs, keys, why = seeder_facts(seeder)
    ctx.check("seed_states: the seeder's subcommands and pointer keys can be read from its syntax tree", subs is not None, why)
    if subs is None:
        return
    step5 = section(text, "- `seeded — constitution", "Step 6's commands tell you")
    step6 = section(text, "## Step 6 — Seed Spec Kit", "**Resolve every path placeholder")
    for sub in sorted(subs):
        marker = STATE_OF.get(sub)
        if sub not in NO_REFUSAL:
            ctx.check("seed_states: the seeder's `%s` subcommand has a Handoff state for a refusal in Step 5's list" % sub, marker is not None and marker in step5,
                      "no state `%s` in Step 5's list" % (marker or "pending — %s refused:" % sub))
        ctx.check("seed_states: the seeder's `%s` subcommand has a Handoff state for exit 2 (could not run)" % sub, COULD_NOT_RUN in step5 and sub in step5.split(COULD_NOT_RUN)[0].split("pending — <")[-1],
                  "Step 5's `could not run` state does not name `%s`" % sub)
    item3 = section(step6, "3. **The pointer**", "4. **Blockers.**")
    ctx.check("seed_states: `pointer-busy` leads to `not rewritten this run` and every other pointer key is named in Step 6 item 3",
              "pointer-busy" in item3 and "not rewritten this run" in item3 and all(k in item3 for k in keys),
              "item 3 lacks: %s" % ", ".join(k for k in sorted(keys | {"pointer-busy"}) if k not in item3))
    item1 = section(step6, "1. **Preflight.**", "2. **The gate, the constitution and the commit**")
    item2 = section(step6, "2. **The gate, the constitution and the commit**", "3. **The pointer**")
    marks = [item2.find(m) for m in ("**a. The gate.**", "**b. The constitution.**", "**c. The commit", "**d. Preflight again**")]
    ctx.check("seed_states: (P-19) Step 6 item 2 runs the gate, then the constitution, then the person's commit, then preflight again, in that order "
              "(the constitution's Test command section is built from the confirmed gate), and the first preflight carries --fix-gitignore",
              all(m >= 0 for m in marks) and marks == sorted(marks) and FIX_CALL in item1,
              "positions of a, b, c, d in item 2: %s; the call `%s` in item 1: %s" % (marks, FIX_CALL, FIX_CALL in item1))
    ctx.check("seed_states: (P-19) the states the setup leaves (gate not confirmed, waiting for the person's commit) are in Step 5's list and in item 2",
              all(st in step5 and st in item2 for st in ("pending — gate not confirmed", "pending — waiting for your commit")),
              "a state of the gate or of the commit is missing from Step 5 or from Step 6 item 2")
    handover = ctx.read(*HANDOVER.split("/")) or ""
    a_start = handover.find("Build the feature `<target>` with GitHub Spec Kit.")
    option_a = " ".join(handover[a_start:handover.find("Work in `specs/<target>/`", a_start)].split()) if a_start >= 0 else ""
    ctx.check("seed_states: (P-19) option A's prompt starts with the one-time setup of section 2a of the cycle, begun by the preflight with --fix-gitignore (a fresh install never gets past a bare preflight)",
              "section 2a of <ROADMAP-SKILL-DIR>/references/speckit-cycle.md" in option_a and "speckit-seed.py preflight --root <PROJECT-ROOT> --fix-gitignore" in option_a,
              "option A reads: %s" % (option_a or "(not found)"))
    ctx.check("seed_states: Step 6 says where each refusal stops and which state it leaves (preflight, constitution, pointer)",
              all(m in " ".join(step6.split()) for m in STATE_OF.values()), "a state of Step 5 is not repeated in Step 6")
    # (P-23) The single-to-multi conversion: ONE rule in two files. The constitution's region cites the ledger's path, which the conversion changes, so the
    # seed that follows must run Step 6's item 2b (executed: `constitution --check` exits 1 `constitution-stale` after a real conversion). Only item 3
    # (the pointer) is skipped while work is in flight. A reader who takes "Step 6 is skipped" literally leaves a stale constitution that plan-pipeline refuses.
    index = ctx.read(*INDEX_PHASE.split("/")) or ""
    both = (" ".join(text.split()), " ".join(index.split()))
    conv = section(both[0], "**One exception — the single-to-multi conversion.**", "**A third trigger")
    third = section(both[0], "**A third trigger", "Never run this speculatively")
    after = section(both[1], "### Afterwards", "### What does not change")
    ctx.check("seed_states: (P-23) seed-phase.md's conversion paragraph says %r and never that Step 6 is skipped" % NOT_SKIPPED,
              NOT_SKIPPED in conv and not re.search(r"Step 6 (?:is|to be|was) skipped", conv + " " + third) and "item 3" in conv, "paragraph: %s" % conv[:300])
    ctx.check("seed_states: (P-23) index-phase.md's `Afterwards` says %r and that item 2b rewrites the region" % NOT_SKIPPED,
              NOT_SKIPPED in after and "item 2b" in after, "section: %s" % after[:200])
    ctx.check("seed_states: (P-23) no file names an exit (a) or (b) of the conversion procedure (it has none)",
              not re.search(r"exit \([ab]\)", both[0] + " " + both[1]), "a dangling `exit (a)` or `exit (b)` is back")
    ctx.check("seed_states: (P-23) Step 5 does not say Step 6 is skipped for work in flight (only its item 3 is)",
              not re.search(r"Step 6 is\s+skipped \(nothing to seed, or work in flight\)", both[0]), "the old sentence is back")
    # (P-23) Two stops of the setup that Step 6 used to leave without an action: the gate's cache in .gitignore (speckit-cycle.md 2a step 2: a gate that leaves a file in the
    # tree is `tree-changed-during-gate`) and `no-main-branch` (no `main` or `master`: the seeder and sdrlib read exactly those two names).
    step6n = " ".join(step6.split())
    ctx.check("seed_states: (P-23) Step 6 appends `__pycache__/` to .gitignore before the gate, as section 2a of the cycle states it (and names tree-changed-during-gate)",
              "printf '\\n__pycache__/\\n' >> .gitignore" in step6n and "tree-changed-during-gate" in step6n and step6n.find("__pycache__/") < step6n.find("**a. The gate.**"), "the step is missing from Step 6 or comes after the gate")
    cycle = ctx.read("references", "speckit-cycle.md") or ""
    ctx.check("seed_states: (P-23) the cycle still states that step (the two files give the same command)", "printf '\\n__pycache__/\\n' >> .gitignore" in cycle, "speckit-cycle.md section 2a no longer has the command")
    ctx.check("seed_states: (P-23) Step 6 says what the person does about `no-main-branch` (make the first commit, or `git branch -m <name> main`) and that the seeder reads only main and master",
              "`no-main-branch`" in step6n and "first commit" in step6n and "git branch -m <name> main" in step6n and "`main` or `master`" in step6n and "no-main-branch" in seeder, "the action is missing from Step 6")
    item2c = section(step6n, "**c. The commit", "**d. Preflight again**")
    setup5 = section(" ".join(cycle.split()), "5. **Commit it all**", "6. **Preflight again.**")
    bad = ["%s lacks %s" % (where, what) for where, part, skill, root in (("Step 6 item 2c", item2c, "<this-skill-dir>", "<PROJECT-ROOT>"), ("speckit-cycle.md section 2a step 5", setup5, "<skill>", "<P>"))
           for what in (OWED_CALL % (skill, root), OWED_COMMIT, OWED_POINTER, OWED_SKIP, OWED_STATUS, OWED_NONE[where], "pathspec '.gitignore' did not match any files") if what not in part]
    bad += ["Step 6 item 2c lacks %s" % OWED_EVERY_TIME] if OWED_EVERY_TIME not in item2c else []
    bad += ["%s still suggests the fixed `%s`" % (where, FIXED_ADD) for where, whole in (("seed-phase.md", step6n), ("speckit-cycle.md", " ".join(cycle.split()))) if FIXED_ADD in whole]
    ctx.check("seed_states: the setup commit names only the owed paths, read from `speckit-seed.py owed` (every time item 2c runs), with the same command in Step 6 item 2c and in section 2a step 5 of the cycle",
              not bad, "; ".join(bad))


def _edit(rel, old, new):
    def go(w):
        path = os.path.join(w, rel)
        with open(path, encoding="utf-8", newline="") as fh:
            text = fh.read()
        assert text.count(old) == 1, "plant anchor %r found %d times in %s" % (old[:50], text.count(old), rel)
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text.replace(old, new))
    return go


def _reword(rel, old, new):
    """Like `_edit`, but `old` is found whatever the line breaks between its words are (one match exactly)."""
    def go(w):
        path = os.path.join(w, rel)
        with open(path, encoding="utf-8", newline="") as fh:
            text = fh.read()
        pattern = r"\s+".join(re.escape(word) for word in old.split())
        found = re.findall(pattern, text)
        assert len(found) == 1, "plant anchor %r found %d times in %s" % (old[:50], len(found), rel)
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(re.sub(pattern, lambda _m: new, text))
    return go


def plants(ctx):
    return [
        ("Step 5 loses the constitution refusal state", _edit(SEED_PHASE, "- `pending — constitution refused: <first refused: line>` —", "- `constitution refused: <first refused: line>` —"), True, "`constitution` subcommand has a Handoff state"),
        ("Step 5 loses the pointer refusal state", _edit(SEED_PHASE, "- `pending — pointer refused: <first refused: line>` —", "- `pointer refused: <first refused: line>` —"), True, "`pointer` subcommand has a Handoff state"),
        ("Step 5's could-not-run state stops naming the pointer", _edit(SEED_PHASE, "<preflight|constitution|pointer|owed> could not run:", "<preflight|constitution|owed> could not run:"), True, "`pointer` subcommand has a Handoff state for exit 2"),
        ("the seeder gains a subcommand no state covers", _edit(SEEDER, 'p = sub.add_parser("pointer",', 'sub.add_parser("reseed")\n    p = sub.add_parser("pointer",'), True, "`reseed` subcommand has a Handoff state"),
        ("Step 6 stops naming pointer-busy", _edit(SEED_PHASE, "`pointer-busy`, writing nothing): record", "`busy`, writing nothing): record"), True, "pointer-busy"),
        ("Step 6 stops saying the pointer-busy state", _edit(SEED_PHASE, "record `not rewritten this run — work in flight on <feature>`. It takes no", "record `kept — work in flight on <feature>`. It takes no"), True, "pointer-busy"),
        ("Step 6 item 3 forgets a pointer key the seeder prints", _edit(SEED_PHASE, "(`pointer-not-a-feature`, `pointer-no-roadmap`, `no-specify-dir`, `specify-symlink`)", "(`pointer-no-roadmap`, `no-specify-dir`, `specify-symlink`)"), True, "pointer-busy"),
        ("the missing-.specify row reads not in flight", _edit(SEED_PHASE, "| **In flight** for that feature (real work with no install", "| **Not in flight** for that feature (real work with no install"), True, "no .specify/ directory"),
        ("the no-specs row stops asking for the project root", _edit(SEED_PHASE, "is the project root: never built, the typical first seed. **Not in flight, not done**", "is fine: never built, the typical first seed. **Not in flight, not done**"), True, "no specs/ directory"),
        ("the fall-through row reads not in flight", _edit(SEED_PHASE, "the test could not be run for that feature: **in flight**, because", "the test could not be run for that feature: **not in flight**, because"), True, "matches no row"),
        ("the symbolic-link stop dropped", _edit(SEED_PHASE, "**stops the seed before Step 5**", "**is named in Step 7**"), True, "symbolic link"),
        ("the gate renames its missing-install message", _edit(GATE, "no .specify/ directory under", "no spec-kit directory under"), True, "no .specify/ directory"),
        # P3-F3: the survivors of the third pass, and the literal-reading bug
        ("the sentence '<R> is not the project root: the test did not run' dropped", _edit(SEED_PHASE, "`<R>` is not the project root: the test did not run; repeat it with the right root before anything else", "`<R>` is not the project root: repeat it with the right root before anything else"), True, "did not run"),
        ("`built-unverified` dropped from the in-flight list", _edit(SEED_PHASE, "has state `building`, `built-unverified` or\n`refused`, or if the pointer's feature", "has state `building` or\n`refused`, or if the pointer's feature"), True, "in flight in Step 1"),
        ("'the first row that matches decides' dropped", _edit(SEED_PHASE, "the first row that matches decides, and a message", "the rows say, and a message"), True, "first row that matches decides"),
        ("the pointer's rule back to 'a feature whose state is not done' (the first seed after a seed would block itself)", _edit(SEED_PHASE, "or if the pointer's feature has state `specified`, `planned` or `tasked` (the seeder's pointer refuses to\nmove off such a feature: the states it leaves free are `absent` and `done`)", "or if the pointer's feature has state `absent`, `specified`, `planned` or `tasked` (the seeder's pointer refuses to\nmove off such a feature: the states it leaves free are `absent` and `done`)"), True, "the pointer"),
        ("the sentence that a pointer's `absent` feature is not in flight dropped", _edit(SEED_PHASE, "**The pointer's feature in state `absent` or `done` is not in flight either:**", "**The pointer's feature in state `done` is not in flight either:**"), True, "the pointer"),
        ("the gate gains a state the text does not name", _edit(GATE, 'STATES = ("absent", "specified", "planned", "tasked", "building", "built-unverified", "refused", "done")', 'STATES = ("absent", "specified", "planned", "tasked", "building", "built-unverified", "refused", "done", "stale")'), True, "named"),
        ("the seeder leaves a new state free", _edit(SEEDER, 'IN_FLIGHT_FREE = ("absent", "done")', 'IN_FLIGHT_FREE = ("absent", "done", "tasked")'), True, "the seeder's pointer will not move off"),
        ("(P-19) the gate is no longer item 2's first sub-step", _edit(SEED_PHASE, "**a. The gate.**", "**a. A gate.**"), True, "Step 6 item 2 runs the gate"),
        ("(P-19) the constitution comes before the gate again", _edit(SEED_PHASE, "**b. The constitution.**", "**0. The constitution.**"), True, "Step 6 item 2 runs the gate"),
        ("(P-19) the first preflight loses --fix-gitignore", _edit(SEED_PHASE, "speckit-seed.py preflight --root <PROJECT-ROOT> --fix-gitignore\n   ```", "speckit-seed.py preflight --root <PROJECT-ROOT>\n   ```"), True, "Step 6 item 2 runs the gate"),
        ("(P-19) Step 5 loses the waiting-for-the-commit state", _edit(SEED_PHASE, "- `pending — waiting for your commit: <the paths>` — Step 6 item 2c", "- `waiting — for your commit: <the paths>` — Step 6 item 2c"), True, "the states the setup leaves"),
        ("(P-19) option A goes back to a bare preflight", _edit(HANDOVER, "First do the one-time setup of section 2a of", "First do the one-time setup of section 2 of"), True, "option A's prompt starts with the one-time setup"),
        ("(P-23) the conversion paragraph goes back to 'Step 6 is skipped'", _edit(SEED_PHASE, "**Step 6 is not skipped by a conversion.**", "Step 6 is skipped."), True, "never that Step 6 is skipped"),
        ("(P-23) the third trigger goes back to 'Step 6 to be skipped'", _edit(SEED_PHASE, "Step 6's item 3 (the pointer) to be skipped", "Step 6 to be skipped"), True, "never that Step 6 is skipped"),
        ("(P-23) index-phase.md loses the sentence", _edit(INDEX_PHASE, "**Step 6 is not skipped by a conversion**", "**Step 6 is skipped by a conversion**"), True, "Afterwards"),
        ("(P-23) a dangling `exit (a)` comes back in seed-phase.md", _edit(SEED_PHASE, "(`index-phase.md`, `Converting a single-section project to multi-section`, `Afterwards`)", "(index-phase.md, exit (b))"), True, "exit (a) or (b)"),
        ("(P-23) a dangling `exit (a)` comes back in index-phase.md", _edit(INDEX_PHASE, "the second seed, once that feature is done, repairs them.", "the second seed (exit (a)), once that feature is done, repairs them."), True, "exit (a) or (b)"),
        ("(P-23) Step 5 goes back to skipping Step 6 for work in flight", _edit(SEED_PHASE, "When Step 6 is\nskipped (nothing to seed), there is nothing to wait for: write the block now. With work in flight Step 6 still runs\n(items 1, 2 and 4); only item 3, the pointer, is skipped.", "When Step 6 is\nskipped (nothing to seed, or work in flight), there is nothing to wait for: write the block now."), True, "Step 5 does not say"),
        ("(P-23) Step 6 loses the __pycache__ step", _edit(SEED_PHASE, "`printf '\\n__pycache__/\\n' >> .gitignore` for Python.", "`touch .gitignore` for Python."), True, "__pycache__"),
        ("(P-23) Step 6 puts the __pycache__ step after the gate", _edit(SEED_PHASE, "**The gate's cache, once (`speckit-cycle.md` section 2a, step 2).**", "**The gate's cache, once (`speckit-cycle.md` section 2a, step 2).** (it comes after the gate)\n\n   **a. The gate.** x\n\n   **The gate's cache, again.**"), True, "__pycache__"),
        ("Step 6 item 2c goes back to the fixed path list (fails with no root .gitignore)", _reword(SEED_PHASE, "Suggest `git add <the owed paths> && git commit", "Suggest `git add .specify .claude/skills .gitignore && git commit"), True, "the setup commit names only the owed paths"),
        ("the cycle's setup commit stops reading the paths from the seeder", _reword("references/speckit-cycle.md", "with `python3 <skill>/scripts/speckit-seed.py owed --root <P>`", "from the list `.specify .claude/skills .gitignore`"), True, "the setup commit names only the owed paths"),
        ("Step 6 item 2c goes back to a `git status` an agent reads by hand", _reword(SEED_PHASE, "with `python3 <this-skill-dir>/scripts/speckit-seed.py owed --root <PROJECT-ROOT>`", "with `git status --porcelain`"), True, "the setup commit names only the owed paths"),
        ("Step 6 item 2c finds the owed paths only when item 1 kept a line or b wrote the region again", _reword(SEED_PHASE, "Find the paths now,\n   after b, and every time this item runs (a run whose item 1 kept nothing and whose b printed `unchanged` can still owe a\n   roadmap file), with", "When item 1 kept any line, or b printed `written`, find the paths now, after b, with"), True, "the setup commit names only the owed paths"),
        ("Step 6 item 2c owes a roadmap file changed only in its ## Status block", _reword(SEED_PHASE, "that is new, deleted, or differs from HEAD outside its `## Status` block", "that is new, deleted, or differs from HEAD"), True, "the setup commit names only the owed paths"),
        ("Step 6 item 2c owes .specify for a change of the pointer file alone", _reword(SEED_PHASE, "(`.specify/feature.json` alone owes nothing)", "(`.specify/feature.json` counts like any other)"), True, "the setup commit names only the owed paths"),
        ("the cycle's setup commit owes .specify for a change of the pointer file alone", _reword("references/speckit-cycle.md", "(`.specify/feature.json` alone owes nothing)", "(every change counts)"), True, "the setup commit names only the owed paths"),
        ("Step 5 stops naming `owed` in its could-not-run state", _edit(SEED_PHASE, "<preflight|constitution|pointer|owed> could not run:", "<preflight|constitution|pointer> could not run:"), True, "`owed` subcommand has a Handoff state for exit 2"),
        ("Step 6 item 2c loses what to do when nothing is owed", _reword(SEED_PHASE, "With no owed path and no tracked pointer file there is nothing to commit: go on to d.", "With no owed path and no tracked pointer file, suggest the commit anyway."), True, "the setup commit names only the owed paths"),
        ("the cycle's setup commit loses what to do when nothing is owed", _reword("references/speckit-cycle.md", "with neither, there is nothing to commit.", "with neither, commit anyway."), True, "the setup commit names only the owed paths"),
        ("Step 6 item 2c drops the tracked-pointer prefix", _reword(SEED_PHASE, "put `git rm --cached .specify/feature.json && ` in front of it", "ask for `git rm --cached .specify/feature.json`"), True, "the setup commit names only the owed paths"),
        ("(P-23) Step 6 loses the no-main-branch action", _edit(SEED_PHASE, "The person makes the first commit, or renames the branch (`git branch -m <name> main`)", "The person fixes the branch"), True, "no-main-branch"),
        # (#4) every plant is a rewording in the dangerous direction (failed work read as finished), or says `must pass`
        ("(#4) Step 1 loses the `pointer --state` command (a refused feature is told from a merged one by a guess)", _reword(SEED_PHASE, "python3 <skill-dir>/scripts/speckit-seed.py pointer <feature> --root <root> --state", "ask the main branch whether the feature is merged"), True, "(#4)"),
        ("(#4) Step 1 releases on the command's exit 0 (`--state` exits 0 with `refused` too)", _reword(SEED_PHASE, 'When that line says `"state":"done"`, the feature is merged', "When the command exits `0`, the feature is merged"), True, "(#4)"),
        ("(#4) Step 1 releases on `done` or on `refused`", _reword(SEED_PHASE, 'When that line says `"state":"done"`, the feature is merged', 'When that line says `"state":"done"` or `"state":"refused"`, the feature is merged'), True, "(#4)"),
        ("(#4) every other answer of `--state` is turned into not in flight", _reword(SEED_PHASE, "**Every other answer leaves it `refused` and in flight:**", "**Every other answer leaves it `refused` and not in flight:**"), True, "(#4)"),
        ("(#4) the sentence that nothing but that `done` releases a refused feature dropped", _reword(SEED_PHASE, "Nothing but that one `done` releases a `refused` feature, on any branch; a line", "A line"), True, "(#4)"),
        ("(#4) a second release appended to Step 1's paragraph (every held sentence still there)", _reword(SEED_PHASE, "Step 2 takes the same answer.", "Step 2 takes the same answer. A feature whose command printed no JSON line is **not in flight** as well."), True, "(#4)"),
        ("(#4) a release written elsewhere in Step 1, in the step's own words", _reword(SEED_PHASE, "If none hold, it is safe to write. Continue.", "If none hold, it is safe to write. Continue. A `refused` feature whose report reads PASS is not in flight."), True, "(#4)"),
        ("(#4) Step 2's `**and**` becomes `**or**` (every exit 1 counts as done)", _reword(SEED_PHASE, "When it exits `1` **and** Step 1's", "When it exits `1` **or** Step 1's"), True, "(#4)"),
        ("(#4) Step 2 takes the answer given for any feature, not for that same one", _reword(SEED_PHASE, 'answered `"state":"done"` for that same feature, the feature', 'answered `"state":"done"` for any feature, the feature'), True, "(#4)"),
        ("(#4) Step 2 no longer counts done on the `--state` answer (the merged feature becomes the target again)", _reword(SEED_PHASE, "the feature **counts as done**: that answer is the gate's own", "the feature is named in Step 7: that answer is the gate's own"), True, "(#4)"),
        ("(#4) Step 2 counts every other exit 1 done too", _reword(SEED_PHASE, "**Every other exit `1` stays not done**", "**Every other exit `1` counts as done too**"), True, "(#4)"),
        ("(#4) a second release appended to Step 2's paragraph", _reword(SEED_PHASE, "or a feature Step 1 did not ask about, changes nothing here.", "or a feature Step 1 did not ask about, changes nothing here. A feature whose report reads PASS **counts as done** from any branch."), True, "(#4)"),
        ("(#4) Step 2's rule allows exceptions in the plural", _reword(SEED_PHASE, "with one exception, stated in the next paragraph and nowhere else.", "with exceptions."), True, "(#4)"),
        ("(#4) Step 7 no longer names the features counted on the merged answer", _reword(SEED_PHASE, "- **every feature Step 1 read as merged from a feature branch**", "- **every feature Step 1 read as refused**"), True, "(#4)"),
        ("(#4) Step 1's paragraph wrapped differently, no word changed (must pass)", _reword(SEED_PHASE, "A command tells the two apart, never a guess.", "A command tells\nthe two apart,\nnever a guess."), False, None),
        # the passages are held whole: rewordings in the gaps between the held sentences, one character changed in each passage, and each one re-wrapped
        ("(#4) what this test does not see: the staged, committed and flagged changes no longer keep `refused`", _reword(SEED_PHASE, "each keep the answer `refused` until it is put right", "each leave the answer as it was"), True, "(#4)"),
        ("(#4) what this test does not see: the stash limit dropped", _reword(SEED_PHASE, "a file the gate judges is reread); a stash is not read. What is not a blind spot", "a file the gate judges is reread). What is not a blind spot"), True, "(#4)"),
        ("(#4) what this test does not see: the limits are said to show as work in flight", _reword(SEED_PHASE, "and none of them shows as work in flight:", "and each of them shows as work in flight:"), True, "(#4)"),
        ("(#4) what this test does not see: a change only in a commit of this branch dropped from what is seen", _reword(SEED_PHASE, "that is only staged, or only in a commit of this branch, a file", "that is only staged, a file"), True, "(#4)"),
        ("(#4) what this test does not see: the clean-filter limit dropped", _reword(SEED_PHASE, "so a git clean filter configured for a file of that directory hides an edit, and so do, for a file", "so, for a file"), True, "(#4)"),
        ("(#4) Step 6 item 3: the rule accepts `done` or `refused` on main", _reword(SEED_PHASE, "(the gate says `done` there, and git finds", "(the gate says `done` or `refused` there, and git finds"), True, "(#4)"),
        ("(#4) Step 6 item 3: a staged change dropped from the rule", _reword(SEED_PHASE, "committed or not, staged or not, no new file", "committed or not, no new file"), True, "(#4)"),
        ("(#4) Step 6 item 3: a committed change dropped from the rule", _reword(SEED_PHASE, "on this branch, committed or not, staged or not,", "on this branch, staged or not,"), True, "(#4)"),
        ("(#4) Step 6 item 3: an untracked new file dropped from the rule", _reword(SEED_PHASE, "staged or not, no new file that git does not ignore, no file of it", "staged or not, no file of it"), True, "(#4)"),
        ("(#4) Step 6 item 3: the judged files dropped from the rule", _reword(SEED_PHASE, "and every file the gate judges is, as git reads it, the committed one). It checks", "and nothing else). It checks"), True, "(#4)"),
        ("(#4) Step 7: the bullet extended to `refused` answers", _reword(SEED_PHASE, '(its `--state` answer was `"state":"done"`), by name,', '(its `--state` answer was `"state":"done"` or `"state":"refused"`), by name,'), True, "(#4)"),
        ("(#4) Step 7: the features are no longer named", _reword(SEED_PHASE, '`"state":"done"`), by name, with the branch', '`"state":"done"`), with the branch'), True, "(#4)"),
        ("(#4) Step 7: the branch the seed ran on is no longer said", _reword(SEED_PHASE, "by name, with the branch the seed ran on and the sentence", "by name, with the sentence"), True, "(#4)"),
        ("(#4) Step 7: what the count rests on is no longer said", _reword(SEED_PHASE, "and was counted done on that answer;", "and was counted done;"), True, "(#4)"),
        ("(#4) Step 1: a frozen `done` on a detached HEAD that is not main's tip is taken as done again", _reword(SEED_PHASE, "line is then NOT taken as done.", "line is then taken as done."), True, "(#4)"),
        ("(#4) Step 2: an exit 0 on such a detached HEAD counts as done again", _reword(SEED_PHASE, "so count the feature **not done** there and say so in Step 7.", "so count the feature **done** there and say so in Step 7."), True, "(#4)"),
        ("(#4) what this test does not see: the staged and committed changes are said to keep `refused` in every mode", _reword(SEED_PHASE, "What is not a blind spot, for a `refused` read in branch mode:", "What is not a blind spot:"), True, "(#4)"),
        ("(#4) what this test does not see: the frozen-mode limit dropped", _reword(SEED_PHASE, "and does not see an uncommitted edit or a new file that it does not judge; committed work", "and sees every uncommitted edit and every new file; committed work"), True, "(#4)"),
        ("(#4) one character changed in Step 1's paragraph", _reword(SEED_PHASE, "A command tells the two apart, never a guess.", "A command tells the two apart, never a guess!"), True, "(#4)"),
        ("(#4) one character changed in `what this test does not see`", _reword(SEED_PHASE, "a stash is not read. What is not", "a stash is not reads. What is not"), True, "(#4)"),
        ("(#4) one character changed in Step 2's rule", _reword(SEED_PHASE, "and none may be invented.", "and none may be invented;"), True, "(#4)"),
        ("(#4) one character changed in Step 6 item 3's rule", _reword(SEED_PHASE, "the seeder asks the main branch's own tip (the gate", "the seeder asks the main branch's own tips (the gate"), True, "(#4)"),
        ("(#4) one character changed in the Step 7 bullet", _reword(SEED_PHASE, '`"state":"done"`), by name, with the branch', '`"state":"done"`), by names, with the branch'), True, "(#4)"),
        ("(#4) `what this test does not see` wrapped differently, no word changed (must pass)", _reword(SEED_PHASE, "a stash is not read. What is not", "a stash\nis not read.\nWhat is not"), False, None),
        ("(#4) Step 2's rule wrapped differently, no word changed (must pass)", _reword(SEED_PHASE, "Run `check` for it like for every other feature.", "Run `check` for it\nlike for every other\nfeature."), False, None),
        ("(#4) Step 6 item 3's rule wrapped differently, no word changed (must pass)", _reword(SEED_PHASE, "committed or not, staged or not, no new file", "committed or not,\n   staged or not,\n   no new file"), False, None),
        ("(#4) the Step 7 bullet wrapped differently, no word changed (must pass)", _reword(SEED_PHASE, '`"state":"done"`), by name, with the branch', '`"state":"done"`),\n  by name,\n  with the branch'), False, None),
        ("a prose edit that touches none of it (must pass)", _edit(SEED_PHASE, "## Step 3 — Build the roadmap status list", "## Step 3 — Build the roadmap status list "), False, None),
    ]


class _Ctx:
    def __init__(self, root):
        self.root, self.total, self.failed = root, 0, 0

    def check(self, name, ok, detail=""):
        self.total += 1
        self.failed += 0 if ok else 1
        print(("  ok   " if ok else "  FAIL ") + name + ("" if ok or not detail else "\n         " + detail.replace("\n", "\n         ")))

    def read(self, *parts):
        try:
            with open(os.path.join(self.root, *parts), encoding="utf-8", newline="") as fh:
                return fh.read()
        except (OSError, UnicodeDecodeError):
            return None


def dq(text):
    """`text` as a Python string in double quotes (the form the table is written in)."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def main(argv):
    root = argv[argv.index("--root") + 1] if "--root" in argv and argv.index("--root") + 1 < len(argv) else os.getcwd()
    if "--pins" in argv:  # the table to paste over MERGED_PASSAGES after a deliberate edit of a passage of references/seed-phase.md
        with open(os.path.join(root, *SEED_PHASE.split("/")), encoding="utf-8", newline="") as fh:
            now = dict(passage_hashes(fh.read()))
        print("MERGED_PASSAGES = (")
        for name, start, end, _pin in MERGED_PASSAGES:
            if now[name] is None:
                print("the passage %r cannot be cut: its marks do not occur exactly once, in order" % name, file=sys.stderr)
                return 2
            print("    (%s, %s, %s, %s)," % (dq(name), dq(start), dq(end), dq(now[name])))
        print(")")
        return 0
    ctx = _Ctx(root)
    run(ctx)
    print("%d checks, %d failed" % (ctx.total, ctx.failed))
    return 1 if ctx.failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
