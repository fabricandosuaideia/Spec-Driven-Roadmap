# Layer: maintainer
"""The skill's own words are pinned: the 13 rules, the sentences the references and guides rest on, the removed vocabulary.

A rule of SKILL.md is protected text, and none of the checks of `check-consistency.py` read it: a rule could be reworded,
renumbered or cut and every invariant stayed green. This plug-in closes that, one check per fact, each with a planted defect.

R1  rules-pinned: SKILL.md carries the rules 1..13, each once and in order, and each rule's text is byte for byte the text pinned
    here by SHA-256 (`RULE_PINS`): the rules 1-5, 9 and 12 are the 3.51.0 text, the rules 6, 7, 8, 10, 11 and 13 are the wording
    the owner approved (the approved wording is kept outside the repository, which is why the hashes are
    embedded). The opening paragraph is pinned the same way. A deliberate, approved edit of a rule updates its hash:
    `python3 scripts/invariants/docs_rules.py` prints the table for the working tree.
R2  rules-keep-meaning: each rule also keeps the sentence or number that carries its meaning (`RULE_KEYS`), so a pin updated
    blindly after a change of meaning still fails: when a rule's wording changes, read the keys before touching the pin.
R3  sentences-present: the sentences the references and the guides rest on are present (`PRESENT`): the discharge literal, the
    `specs/` folder, the preflight command (and that the seeder has that subcommand), the six endings, the gate's exit codes,
    the upgrade-notes row of the first public release. A text that says the install runs by itself fails (`AUTOMATIC`).
R4  discharge-literal: the discharge literal written in decompose-phase and in the guides is one string, and it is the `DISCHARGE`
    constant of scripts/check-roadmap.py when that script is in the tree (read with `ast`, never run). Any other string there is a failure (the advisory
    that lasted until lane P's literal merged is gone).
R5  removed-vocabulary: no removed word in the files T-E5 scans (SKILL.md, the READMEs, the guides, the references this migration rewrote,
    CONTRIBUTING.md, CLAUDE.md, `.claude-plugin/`) and in CHANGELOG.md, the whole file: no entry of it is exempt from this scan.
    The list is a superset of T-E5's, checked every run (`lists.docsTe5`, `_TE5_FILES`); a text is read after
    NFKC, with look-alike letters folded, format characters dropped, a paragraph joined across its line breaks, a plural or a separator
    changed. No word is in this file: the lists are keys of the local list of retired names, handed over by the checker (`ctx.vocab`);
    without it three of the four R5 checks are NOT RUN (the scope check needs no word), and so is every R5 plant.
    A line that has to stay for now is in `PENDING` by the SHA-256 of the line (and the file); an entry whose line is gone fails, so an entry is
    deleted with its text. The table is empty at the end of Phase B. The option-A prompt block of a README (lane P's) is left out of the scan.
R1b rules-surroundings: nothing stands between the rules' heading and rule 1 (`PREAMBLE_PIN`), and SKILL.md's `## ` headings are `HEADINGS`.
"""

import ast
import glob
import hashlib
import json
import os
import re
import unicodedata

COPY = ("SKILL.md", "README.md", "README.es.md", "README.pt-BR.md", "guide", "references", "scripts/check-roadmap.py", "scripts/speckit-seed.py",
        "scripts/invariants/_vocab.py", "CONTRIBUTING.md", "CLAUDE.md", "CHANGELOG.md", ".claude-plugin")

# sha256 of each rule's text (from `N. ` to the line before the next rule, outer newlines off). Print the table: `python3 scripts/invariants/docs_rules.py`.
RULE_PINS = {
    1: '47d27f2fb982ebd8e764ad42ef2ac21bf4bcbc31124f91a9993a3a463039ac23',
    2: 'a5644355c24e58c59e3c1a0ab399eeffa133416cb0ab9d19ddf544fe9950f0d7',
    3: 'd3712780025888b76922207d5e71a5ac32d452f05055da6f0195e716f755b7dc',
    4: '8f35147913f4a4b3da194276628e70d44320c15c1978dc9debc038d59ec19ea6',
    5: 'a93f18978836319183afc7993e348de1efd4df49caf3e9c36536473a61be1197',
    6: 'cc994ca436dc95b2c108d618468c561d5c5f3d27df91504d750e154375a9f5aa',
    7: 'a9327f94b3f0b80a0f930164190cc11d53b58482704d2382db0d3b0668b5226d',
    8: '7c55384b2c350cb34581ca94ae1ef8ee72ababfda014461abd35942a5331f94e',
    9: 'e49a9e4b03bad3d25e4e8250d80ddc0c600973d46fbaf25d00d933d766d5b60c',
    10: '7805051fe5857cc6a9dea858c84c721f5d22a084d6105e226829dca4fd4ffd24',
    11: 'b4324e613963154f196efe2075d6465cb971823d74d912920b6d51829f7a5b25',
    12: 'a89018a39aca7c8e476cb8120f5a8125ac1e547c35b638b8dfe87f02005cca03',
    13: 'fd8eac9807c0e1ec577862683615b7f356cd36a33b1179d709ee3d3a8562cca1',
}
# The text between `## Non-negotiable rules` and rule 1 (nothing today: the pin is the hash of the empty text), and the `## ` headings of SKILL.md in order:
# the rules end where the next section starts, so a section added after them, or text before them, is a change of the rules' surroundings.
PREAMBLE_PIN = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
HEADINGS = ("## Version and model", "## Checking an existing roadmap", "## Measuring what the agent runs cost", "## Non-negotiable rules", "## Where this writes",
            "## Relationship to other skills")
OPENING_PIN = "70345c7cbe1a08b04dfa49fe41f4533ea6a44f516ac4bf1ca7d826cde5238073"

# What each rule must still say, whatever its wording: a key is read after whitespace is squashed.
RULE_KEYS = {
    1: ("Never decide a genuine ambiguity", "`open questions` field", "Never guess, never pick a silent default", "the `## Open Questions` roll-up, tagged `cross-cutting`",
        "\"There was no feature to put it in\" is never a reason it goes unrecorded", "The one exception is manager mode",
        "which exists only on the owner's written delegation", "the manager decides what would have been asked, and marks every such answer as its own for the owner to review",
        "Nowhere else does anyone decide for the user",
        "a source that just does not say", "An ambiguity belonging to no single feature has a home too", "carrying an `affects:` line naming the features it reaches",
        "tagged `cross-cutting` and carrying an `affects:` line"),
    2: ("Vertical slices only", "A feature is route + service + persistence + test for one coherent capability", "Never slice by architectural layer",
        "One bounded exception", "may be its own slice, and must name its consumers", "consumed by three or more later features",
        "a genuinely shared foundation"),
    3: ("Eight tasks per feature, maximum", "Over budget means split and say why", "Never pad"),
    4: ("No forward dependencies", "A feature may only depend on one listed earlier in the same roadmap",
        "Cross-section needs are boundary contracts, never \"depends on\""),
    5: ("Full coverage, exactly once", "Every scope-unit maps to exactly one feature", "or to an explicit `deferred` / `pre-existing` disposition",
        "The coverage table must close with `uncovered: none`"),
    6: ("Globally unique feature names", "Check every `docs/ROADMAP-*.md`, `docs/ROADMAP.md`, and every existing `specs/*` directory before naming anything"),
    7: ("Flag implicit-requirement dimensions", "Any present, or any open question still `status: open`, sets \"needs pre-written context.md\" to yes",
        "an *answered* question does not", "needs pre-written context.md", "These six are this skill's own dimension list", "they set the risk-tier floor",
        "`/speckit-specify`", "`/speckit-clarify`", "They are not rule 8's rubric", "the two lists overlap but are not interchangeable",
        "The field name is a machine-read key and does not change",
        "a decision only the user can make", "which is what lets the field flip back after an interview closes one", "predict that `/speckit-specify` or `/speckit-clarify` will meet a decision only the user can make",
        "they set the risk-tier floor (decompose-phase Step 6) and predict that"),
    8: ("rubric** of nine themes", "three-part test", "Test 1 is a gate, not a peer", "it was never a rule 1 ambiguity", "it is a lookup, and it goes to `## Expected Gray Areas`",
        "`/speckit-plan`", "Pass it and it is recorded as a question, always", "tests 2 and 3 decide only *where*", "Three destinations, exactly one each",
        "passes all three **and answered**", "because silence never promotes a proposed default into a decision",
        "passes test 1 but fails 2 or 3 \u2192 the carrying feature's own `open questions` field",
        "A decision only the user can make never lands in `## Expected Gray Areas`, whatever its blast radius", "that block is swept by nothing",
        "Never sweep everything",
        "Pre-empt only the gray areas Spec Kit cannot see", "Flagging predicts *that* a decision only the user can make is coming", "only-the-user-decides, spans two or more features, expensive to reverse", "a different, longer list than rule 7's six dimensions", "left **unanswered**", "the code, config or conventions can answer \u2014 and it was never a rule 1 ambiguity", "spends the user's attention twice", "putting one there is rule 1's silent default wearing rule 8's clothes",
        "dimensions \u2014 and splits by a three-part test", "passes all three but left **unanswered**", "a question asked here that the built code would have answered later"),
    9: ("Ask how the scope is shaped", "the user's call, made explicitly in Phase 0", "Never infer it from how big the source looks", "`docs/ROADMAP-INDEX.md`",
        "already fixed the mode \u2014 continue in it", "If *both* exist, that is a contradiction: stop and ask which is authoritative",
        "with **no** `docs/ROADMAP-INDEX.md` beside them are the same class of contradiction", "stop and ask before writing anything",
        "so proceed and record having checked",
        "a filename pattern, not a proof", "carrying no feature entries and named by no index is some other document that happens to match", "an existing `docs/ROADMAP-INDEX.md` or `docs/ROADMAP.md` already fixed the mode", "a single-to-multi conversion that stopped half-way, leaving orphaned section roadmaps"),
    10: ("Delegate, never author, never loop", "Never write `spec.md`", "`verification.md`", "or application code", "Never re-invoke this skill to march through features",
         "write only to `docs/` \u2014 never into Spec Kit's namespace (`specs/`, `.specify/`)", "the two writes rule 11 names are the only exceptions",
         "Handing the user a `/loop` prompt at the seed is not an exception", "this skill emits that text and stops",
         "The loop is the user's CLI driving Spec Kit, never this skill running itself", "Manager mode is the one exception the owner opts into",
         "even there this skill authors no spec, plan or code",
        "a Workflow script, not a conversation, that runs Spec Kit section after section through option C's pipeline", "Never write `spec.md`, `plan.md`, `tasks.md`, `research.md`, `data-model.md`, `contracts/`, `checklists/`, `verification.md`, or application code",
        "option C's pipeline \u2014 and even there this skill authors"),
    11: ("Seed only what Spec Kit reads, and never clobber real work", "exactly two things", "`scripts/speckit-seed.py` and by no other route",
         "`.specify/memory/constitution.md`", "`.specify/feature.json`", "Never anything under `specs/`", "Both writes are safe to repeat",
         "neither may contradict the prompt handed over", "Stop if work is genuinely in flight", "`scripts/speckit-gate.py status`",
         "not by whether a pointer file is empty", "the pointer write refuses on its own", "text outside them never touched",
        "rewritten whole between its two marker comments", "names the one feature to build next", "Write the durable backlog status to this skill's own `docs/` file",
        "`docs/` file, and into Spec Kit's namespace", "text outside them never touched \u2014 and `.specify/feature.json`", "can move the target, and neither may contradict"),
    12: ("Interview and Brownfield modes need explicit confirmation", "Enter them only when a check for a source came back empty **and** the user confirmed there is none",
         "An empty `docs/` folder alone is never sufficient"),
    13: ("Reuse existing project knowledge before generating any", "`codenavi`", "`.specify/memory/constitution.md` this skill did not write",
         "the principles in it are decisions the project already made", "before interviewing or scanning", "Read them; never overwrite them",
        "Check for `codenavi`, and for a `.specify/memory/constitution.md` this skill did not write", "rule 11 confines this skill's writes to its own marked region"),
}

# (file, a sentence that must be there, what depends on it). Whitespace is squashed on both sides before the lookup.
DISCHARGE_HEAD = "discharge: no code"
PRESENT = (
    ("references/decompose-phase.md", "`discharge: no code — answered open question`", "the discharge literal (decompose-phase Step 3)"),
    ("references/index-phase.md", "`specs/<name>/`", "the folder a frozen feature name lives in is Spec Kit's `specs/`"),
    ("references/index-phase.md", "`specs/*`", "Step 2 lists the folders in use under `specs/`"),
    ("references/scope-phase.md", "`python3 <skill-dir>/scripts/speckit-seed.py preflight --root <project-root>`", "the preflight command of Phase 0"),
    ("references/scope-phase.md", "exit 0 means it is installed and ready; exit 1", "what the preflight's exit codes mean"),
    ("references/upgrade-notes.md", "| **The first public release.**", "the upgrade-notes row of the first public release opens its second cell with it (the phrase alone, as prose under the table, is not the row)"),
    ("references/upgrade-notes.md", "(`speckit-seed.py preflight` says how)", "the upgrade-notes row names the preflight"),
    ("references/upgrade-notes.md", "`featureStatus` (yours alone)", "the upgrade-notes row's step for a feature built with an internal version"),
    ("guide/HOW-IT-WORKS.md", "Six endings", "the guide's count of endings that stop before the question"),
    ("guide/HOW-IT-WORKS.md", "six endings, below", "the guide's table points at the six endings"),
    ("guide/HOW-IT-WORKS.md", "`discharge: no code — answered open question`", "the discharge literal in the guide"),
    ("guide/HOW-IT-WORKS.md", "`specs/<feature>/verification.md` and refuses (exit 1, every reason listed)", "the gate's refusal exit code in the guide"),
    ("guide/HOW-IT-WORKS.md", "exit 2 means the script could not decide", "the gate's could-not-decide exit code in the guide"),
    ("guide/HOW-IT-WORKS.es.md", "Seis finales", "the Spanish guide's count of endings"),
    ("guide/HOW-IT-WORKS.es.md", "seis finales, abajo", "the Spanish guide's table points at the six endings"),
    ("guide/HOW-IT-WORKS.es.md", "`discharge: no code — answered open question`", "the discharge literal in the Spanish guide"),
    ("guide/HOW-IT-WORKS.es.md", "`specs/<feature>/verification.md` de la feature y rechaza (código de salida 1, ", "the gate's refusal exit code in the Spanish guide"),
    ("guide/HOW-IT-WORKS.es.md", "el código de salida 2 significa que el script no pudo decidir", "the gate's could-not-decide exit code in the Spanish guide"),
    ("guide/HOW-IT-WORKS.pt-BR.md", "código de saída 2 significa que o script não conseguiu decidir", "the gate's could-not-decide exit code in the Portuguese guide"),
    ("guide/HOW-IT-WORKS.pt-BR.md", "Seis finais", "the Portuguese guide's count of endings"),
    ("guide/HOW-IT-WORKS.pt-BR.md", "seis finais, abaixo", "the Portuguese guide's table points at the six endings"),
    ("guide/HOW-IT-WORKS.pt-BR.md", "`discharge: no code — answered open question`", "the discharge literal in the Portuguese guide"),
    ("guide/HOW-IT-WORKS.pt-BR.md", "`specs/<feature>/verification.md` da feature e recusa (código de saída 1, ", "the gate's refusal exit code in the Portuguese guide"),
)

# A sentence that says the install runs by itself is false: the seeder prints the command and installs nothing.
AUTOMATIC = re.compile(
    r"(?:\b(?:runs?|installs?|executes?|performs?)\b[^.!?\n]{0,40}\bautomatically\b|\bautomatically\b[^.!?\n]{0,25}\b(?:runs?|installs?|executes?|performs?)\b"
    r"|\b(?:instala|ejecuta|executa|roda|corre)\b[^.!?\n]{0,40}\bautom[aá]ticamente\b|\bautom[aá]ticamente\b[^.!?\n]{0,25}\b(?:instala|ejecuta|executa|roda|corre)\b)",
    re.I)
AUTOMATIC_SCOPE = ("SKILL.md", "README.md", "README.es.md", "README.pt-BR.md", "guide/*.md", "references/scope-phase.md", "references/decompose-phase.md",
                   "references/index-phase.md", "references/upgrade-notes.md", "references/upgrade-project.md")

# The words this scan looks for are four keys of the local list of retired names: `lists.docsExtra` (every word the exit command T-E5 searches for,
# its pattern list and its two stale-name searches, PLUS the helper's own list, so this scan does not lean on the helper to be a superset of T-E5),
# `lists.capitalised` (matched as a capitalised whole word), `lists.docsTe5` (one sample per alternative of T-E5's patterns, kept apart from the
# first so that the scan is run against it: an entry dropped from the first fails the check "every word the exit command searches for is found")
# and `names.publisherPhrase`. EXTRA_DROPPED names the indexes of `lists.docsExtra` the scan leaves out: none; a plant sets one.
EXTRA_DROPPED = ()
VOCAB_SCOPE = ("SKILL.md", "README.md", "README.es.md", "README.pt-BR.md", "guide", "references/scope-phase.md", "references/decompose-phase.md",
               "references/index-phase.md", "references/upgrade-notes.md", "references/upgrade-project.md", "CONTRIBUTING.md", "CLAUDE.md",
               ".claude-plugin", "CHANGELOG.md")
MIN_SCOPE_FILES = 10
# The files and folders T-E5 searches, written apart from VOCAB_SCOPE: a scope entry dropped from VOCAB_SCOPE fails the check "every file the exit command scans".
_TE5_FILES = ("SKILL.md", "references/scope-phase.md", "references/decompose-phase.md", "references/index-phase.md", "references/upgrade-notes.md",
              "references/upgrade-project.md", "README.md", "README.es.md", "README.pt-BR.md", "guide", "CONTRIBUTING.md", "CLAUDE.md", ".claude-plugin")
CHANGELOG = "CHANGELOG.md"  # scanned whole, like every other file of the scope: no entry of it is exempt

# Lane P's text still in lane T's files (the option-A prompt and the `handover-prompt.md` link) and the history lines CONTRIBUTING.md and
# CLAUDE.md still carry (lane B rewrites both files in Phase B): (file, sha256 of the stripped line, why).
# Phase B deletes an entry when the text goes; an entry whose line is gone fails.
PENDING = (
)

OPTION_A_LINE = "- **A "
GUIDE_OPTION_A_LINE = "**A \u2014 "  # the guides show the same block under their own lead-in line
READMES = ("README.md", "README.es.md", "README.pt-BR.md")
GUIDES = ("guide/HOW-IT-WORKS.md", "guide/HOW-IT-WORKS.es.md", "guide/HOW-IT-WORKS.pt-BR.md")

# Look-alikes of Latin letters in Cyrillic and Greek (and the dotless i): folded to ASCII before the scan, so a word spelled with one of them is the word.
_LOOKALIKES = {"a": "\u0430\u03b1", "c": "\u0441", "d": "\u0501", "e": "\u0435\u03b5", "g": "\u050d\u0261", "h": "\u04bb", "i": "\u0456\u0131\u03b9",
               "j": "\u0458", "k": "\u043a\u03ba", "l": "\u04cf", "o": "\u043e\u03bf", "p": "\u0440\u03c1", "q": "\u051b", "s": "\u0455",
               "t": "\u0442\u03c4", "u": "\u03c5", "v": "\u0475\u03bd", "w": "\u051d", "x": "\u0445\u03c7", "y": "\u0443",
               "A": "\u0410\u0391", "B": "\u0412\u0392", "C": "\u0421", "E": "\u0415\u0395", "H": "\u041d\u0397", "I": "\u0406\u0399", "J": "\u0408",
               "K": "\u041a\u039a", "M": "\u041c\u039c", "N": "\u039d", "O": "\u041e\u039f", "P": "\u0420\u03a1", "S": "\u0405", "T": "\u0422\u03a4",
               "X": "\u0425\u03a7", "Y": "\u04ae\u03a5", "Z": "\u0396"}
_FOLD = {ord(c): latin for latin, cs in _LOOKALIKES.items() for c in cs}


def squash(text):
    return " ".join(text.split())


def normalise(line):
    """A line as the scan reads it: NFKC (full-width and compatibility forms become plain), format characters (zero-width space and joiner,
    soft hyphen, the byte-order mark) dropped, the Cyrillic and Greek look-alikes folded to ASCII, combining marks dropped."""
    s = unicodedata.normalize("NFKC", line)
    s = "".join(c for c in s if unicodedata.category(c) != "Cf").translate(_FOLD)
    return "".join(c for c in unicodedata.normalize("NFKD", s) if unicodedata.category(c) != "Mn")


def _sep(word):
    """The word as a pattern in which a hyphen, an underscore and a space are one separator (any run of them): a phrase, a hyphenated
    name and the same name written with an underscore are the same name."""
    return r"[ \t_-]+".join(re.escape(p) for p in re.split(r"[ _-]+", word))


def search_patterns(vocab, with_helper=True):
    """The compiled patterns a line is read with: T-E5's words as a substring like T-E5's grep, the capitalised word, and (with_helper) the
    helper's own pattern and the helper's words as variants (separators, a plural). `vocab` is the Vocabulary the checker handed over."""
    words = [w for i, w in enumerate(vocab.list("docsExtra")) if i not in EXTRA_DROPPED]
    pats = [re.compile("|".join(_sep(w) for w in words), re.I),
            re.compile(r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])" % re.escape(vocab.list("capitalised")[0]))]
    if with_helper:
        pats.append(vocab.helper.PATTERN)
        pats.append(re.compile(r"(?<![A-Za-z0-9])(?:%s)(?:s|es)?(?![A-Za-z0-9])" % "|".join(_sep(w) for w in vocab.helper.WORDS), re.I))
    return pats


def scan_text(text, pats):
    """[(line number, matched text)] over a text: every line normalised, the lines of one paragraph read as one (a phrase wrapped over two
    lines is one phrase; a blockquote marker or an indent at the start of a continuation line is dropped), the number reported being the line
    the match starts on."""
    chars, tags, prev = [], [], False
    for n, raw in enumerate(text.splitlines(), 1):
        s = normalise(raw)
        if not s.strip():
            prev = False
            chars.append("\n")
            tags.append(n)
            continue
        if prev:
            s = " " + re.sub(r"^[ \t>]+", "", s)
        chars.extend(s)
        tags.extend([n] * len(s))
        prev = True
    flat = "".join(chars)
    seen, out = set(), []
    for pat in pats:
        for m in pat.finditer(flat):
            if (m.start(), m.end()) not in seen:
                seen.add((m.start(), m.end()))
                out.append((tags[m.start()], m.group(0)))
    return sorted(out)


def option_a_lines(lines, anchor=OPTION_A_LINE):
    """The 1-based numbers of the lines inside the fenced block that follows the line beginning `- **A ` (lane P's region of a README; a guide: `**A \u2014 `)."""
    start = next((i for i, ln in enumerate(lines) if ln.startswith(anchor)), None)
    if start is None:
        return set()
    out, inside = set(), False
    for i in range(start + 1, len(lines)):
        if lines[i].lstrip().startswith("```"):
            if inside:
                out.add(i + 1)
                return out
            inside = True
        if inside:
            out.add(i + 1)
    return out


def scope_files(root):
    """([(path, repo-relative name)], [scope entries that are missing or empty]): a file, or every file under a folder (hidden ones too)."""
    files, missing = [], []
    for entry in VOCAB_SCOPE:
        path = os.path.join(root, *entry.split("/"))
        if os.path.isfile(path):
            files.append((path, entry))
        elif os.path.isdir(path):
            found = [os.path.join(dp, f) for dp, _d, fs in os.walk(path) for f in fs]
            if not found:
                missing.append(entry)
            files += [(p, os.path.relpath(p, root).replace(os.sep, "/")) for p in sorted(found)]
        else:
            missing.append(entry)
    return files, missing


def vocabulary_hits(ctx, vocab):
    """(files scanned, [(file, line, word, line hash)], [problems]) of every removed word in the scope: the option-A block of a README or of a
    guide is the one region left out."""
    pats = search_patterns(vocab)
    files, missing = scope_files(ctx.root)
    hits, problems = [], ["%s is missing or empty: a scope entry that is gone is not a clean one" % e for e in missing]
    for path, rel in files:
        with open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        lines = text.splitlines()
        skip = option_a_lines(lines) if rel in READMES else option_a_lines(lines, GUIDE_OPTION_A_LINE) if rel in GUIDES else set()
        for i, word in scan_text(text, pats):
            if i in skip:
                continue
            hits.append((rel, i, word, sha(lines[i - 1].strip())))
    return len(files), hits, problems


def te5_unfound(vocab):
    """The entries of `lists.docsTe5` (and the capitalised one) this scan does not find WITHOUT the helper's patterns, each written as it is and
    in a variant: a plural, a separator changed, a zero-width character inside, the phrase wrapped over two lines. An entry is named by its
    place in the list and the number of the form, never written out."""
    pats, lost = search_patterns(vocab, with_helper=False), []
    words = list(vocab.list("docsTe5"))
    for at, w in [("lists.docsTe5[%d]" % i, w) for i, w in enumerate(words)] + [("lists.capitalised[0]", vocab.list("capitalised")[0])]:
        mid = len(w) // 2
        forms = [w, w[:mid] + "\u200b" + w[mid:]]
        if w in words:
            forms += [w + "s", w.replace("-", " ").replace("_", " "), w.replace("-", "_"), w.replace(" ", "\n", 1) if " " in w else w]
        lost += ["%s (form %d)" % (at, n) for n, f in enumerate(forms) if not scan_text("see the %s here" % f, pats)]
    return lost


def check_vocabulary(ctx):
    name = "R5 removed-vocabulary: no removed word in the skill's own text"
    pend_name = "R5 removed-vocabulary: every PENDING entry still matches a line"
    found_name = "R5 removed-vocabulary: every word the exit command searches for is a word this scan finds"
    vocab = ctx.vocab(name)   # None: the checker registered `name` itself (NOT RUN without the list, FAILED when the loader is missing or broken)
    if vocab is not None:
        n, hits, problems = vocabulary_hits(ctx, vocab)
        pending = {(rel, h): reason for rel, h, reason in PENDING}
        unlisted = [h for h in hits if (h[0], h[3]) not in pending]
        used = {(h[0], h[3]) for h in hits}
        stale = [rel + " " + h[:12] for (rel, h) in pending if (rel, h) not in used]
        ctx.check(name, n >= MIN_SCOPE_FILES and not unlisted and not problems,
                  "\n".join(problems + ["%s:%d: %s" % h[:3] for h in unlisted[:20]]) or "the scan matched %d files, fewer than %d: an empty scope is not a pass" % (n, MIN_SCOPE_FILES))
        ctx.check(pend_name, not stale, "the lane P text these entries waited for is gone: delete the entries: %s" % ", ".join(stale))
    else:
        ctx.vocab(pend_name)
    uncovered = [f for f in _TE5_FILES if not any(f == e or f.startswith(e + "/") for e in VOCAB_SCOPE)]
    ctx.check("R5 removed-vocabulary: every file the exit command scans is in the scope", not uncovered, "not in VOCAB_SCOPE: %s" % ", ".join(uncovered))
    if vocab is not None:
        lost = te5_unfound(vocab)  # without the helper's patterns: the documents' own list must cover the exit command alone
        ctx.check(found_name, not lost, "the scan does not find: %s" % ", ".join(lost))
    else:
        ctx.vocab(found_name)


def rules_of(text):
    """({number: rule text}, [numbers in file order], why not or ''): the rules of `## Non-negotiable rules`."""
    m = re.search(r"^## Non-negotiable rules\n(.*?)^## ", text or "", re.M | re.S)
    if not m:
        return {}, [], "no `## Non-negotiable rules` section followed by another section"
    found, order = {}, []
    for part in re.split(r"(?m)^(?=\d+\. )", m.group(1)):
        n = re.match(r"(\d+)\. ", part)
        if n:
            order.append(int(n.group(1)))
            found.setdefault(int(n.group(1)), part.strip("\n"))
    return found, order, ""


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def preamble(text):
    """The text between `## Non-negotiable rules` and the first rule, outer newlines off ('' when the rule follows the heading)."""
    m = re.search(r"^## Non-negotiable rules\n(.*?)^1\. ", text or "", re.M | re.S)
    return m.group(1).strip("\n") if m else None


def opening(text):
    """The paragraph under `# Spec-Driven Roadmap`, or ''."""
    m = re.search(r"^# Spec-Driven Roadmap\n\n(.*?)\n\n", text or "", re.M | re.S)
    return m.group(1) if m else ""


def check_rules(ctx):
    text = ctx.read("SKILL.md")
    found, order, why = rules_of(text)
    ctx.check("R1 rules-pinned: SKILL.md has the rules 1..13, each once and in order", order == list(range(1, 14)) and not why,
              why or "the rules are numbered %s" % order)
    ctx.check("R1 rules-pinned: the pin table has one entry for each of the 13 rules", sorted(RULE_PINS) == list(range(1, 14)),
              "RULE_PINS holds %s: a rule with no pin is a rule nobody judges" % sorted(RULE_PINS))
    for n in range(1, 14):
        got = sha(found[n]) if n in found else None
        ctx.check("R1 rules-pinned: rule %d is the text pinned" % n, got is not None and got == RULE_PINS.get(n),
                  "rule %d: sha256 %s, pinned %s. A rule is protected text: a change needs the owner's written approval. Once approved, update RULE_PINS "
                  "(`python3 scripts/invariants/docs_rules.py` prints the table) and re-read RULE_KEYS: a pin updated alone must not hide a change of meaning."
                  % (n, got or "none (the rule is missing)", RULE_PINS.get(n)))
    pre = preamble(text)
    ctx.check("R1 rules-pinned: nothing stands between the rules' heading and rule 1 (part 0 is the text pinned)", pre is not None and sha(pre) == PREAMBLE_PIN,
              "the text between `## Non-negotiable rules` and rule 1 is %s (sha256 %s), the pin is the empty text" % ("missing" if pre is None else "not empty", sha(pre or "")))
    heads = tuple(re.findall(r"(?m)^## .*$", ctx.strip_fences(text)))
    ctx.check("R1 rules-pinned: SKILL.md's sections are the ones pinned, in order, so the rules end where they ended", heads == HEADINGS,
              "the `## ` headings are %s, the pinned ones are %s: a section added after the rules (or one renamed) changes what the rules end at; "
              "an approved new section updates HEADINGS" % (list(heads), list(HEADINGS)))
    ctx.check("R1 rules-pinned: the opening paragraph is the text pinned", sha(opening(text)) == OPENING_PIN,
              "the paragraph under `# Spec-Driven Roadmap` is not the pinned one (sha256 %s): same approval rule as the 13 rules" % sha(opening(text)))
    for n in sorted(RULE_KEYS):
        flat = squash(found.get(n, ""))
        lost = [k for k in RULE_KEYS[n] if squash(k) not in flat]
        ctx.check("R2 rules-keep-meaning: rule %d still says what it is for" % n, bool(flat) and not lost,
                  "rule %d no longer carries: %s" % (n, "; ".join(lost) or "(the rule is missing)"))


def check_present(ctx):
    texts = {}
    for rel, needle, why in PRESENT:
        if rel not in texts:
            texts[rel] = squash(ctx.read(*rel.split("/")) or "")
        ctx.check("R3 sentences-present: %s: %s" % (rel, needle[:60]), squash(needle) in texts[rel], "%s no longer says `%s`: %s depends on it" % (rel, needle, why))
    seed = ctx.read("scripts", "speckit-seed.py") or ""
    ctx.check("R3 sentences-present: the seeder has the `preflight` subcommand scope-phase names", 'add_parser("preflight"' in seed,
              "scripts/speckit-seed.py has no `preflight` subcommand: scope-phase.md tells the skill to run it")
    n, bad = 0, []
    for g in AUTOMATIC_SCOPE:
        for path in sorted(glob.glob(os.path.join(glob.escape(ctx.root), g))):
            rel = os.path.relpath(path, ctx.root).replace(os.sep, "/")
            n += 1
            with open(path, encoding="utf-8") as fh:
                for i, line in enumerate(fh.read().splitlines(), 1):
                    if AUTOMATIC.search(line):
                        bad.append("%s:%d: %s" % (rel, i, line.strip()[:100]))
    ctx.check("R3 sentences-present: no text says the install or the seed runs by itself", n >= MIN_SCOPE_FILES and not bad,
              "\n".join(bad) or "the scan matched %d files, fewer than %d: an empty scope is not a pass" % (n, MIN_SCOPE_FILES))


def literals(text):
    """Every backtick span of the text that starts the discharge literal (whitespace squashed)."""
    return [squash(s) for s in re.findall(r"`(" + re.escape(DISCHARGE_HEAD) + r"[^`]*)`", text or "")]


def roadmap_discharge(ctx):
    """(the `DISCHARGE` constant of scripts/check-roadmap.py or None, why): read with `ast`, never executed."""
    tree = ctx.parse("scripts/check-roadmap.py") if os.path.isfile(os.path.join(ctx.root, "scripts", "check-roadmap.py")) else None
    if tree is None:
        return None, "scripts/check-roadmap.py is not in the tree"
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and node.targets[0].id == "DISCHARGE":
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                return node.value.value, ""
    return None, "scripts/check-roadmap.py has no `DISCHARGE = \"...\"` constant the check can read"


def check_discharge(ctx):
    files = ["references/decompose-phase.md"] + sorted("guide/" + f for f in os.listdir(os.path.join(ctx.root, "guide")) if f.endswith(".md")) \
        if os.path.isdir(os.path.join(ctx.root, "guide")) else ["references/decompose-phase.md"]
    seen = {rel: literals(ctx.read(*rel.split("/"))) for rel in files}
    flat = sorted({s for v in seen.values() for s in v})
    missing = [rel for rel, v in seen.items() if not v]
    ctx.check("R4 discharge-literal: decompose-phase and the guides write one discharge literal", len(flat) == 1 and not missing and len(files) >= 4,
              "literals written: %s; files that write none: %s; files read: %d" % (flat or "none", missing or "none", len(files)))
    if len(flat) != 1:
        return
    wanted = flat[0]
    got, why = roadmap_discharge(ctx)
    if got is None and not os.path.isfile(os.path.join(ctx.root, "scripts", "check-roadmap.py")):
        ctx.check("R4 discharge-literal: scripts/check-roadmap.py is not in this tree: nothing to couple to", True)
    elif got is None:
        ctx.check("R4 discharge-literal: the text and scripts/check-roadmap.py's DISCHARGE are the same string", False, why)
    elif got == wanted:
        ctx.check("R4 discharge-literal: the text and scripts/check-roadmap.py's DISCHARGE are the same string", True)
    else:
        ctx.check("R4 discharge-literal: the text and scripts/check-roadmap.py's DISCHARGE are the same string", False,
                  "the text writes `%s`, scripts/check-roadmap.py has `%s`: they must be the same string" % (wanted, got))


def run(ctx):
    if not os.path.isfile(os.path.join(ctx.root, "SKILL.md")):
        # The checker's selftest runs every plug-in once on a base copy that holds only the rails' files: not a skill tree, nothing to judge.
        ctx.check("R1 rules-pinned: not a skill tree (no SKILL.md): nothing to judge", True)
        return
    check_rules(ctx)
    check_present(ctx)
    check_discharge(ctx)
    check_vocabulary(ctx)


def _edit(rel, fn):
    def go(w):
        path = os.path.join(w, *rel.split("/"))
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        new = fn(text)
        assert new != text, (rel, "the plant changed nothing")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(new)
    return go


def _replace(rel, old, new, count=1):
    def fn(text):
        assert old in text, (rel, old)
        return text.replace(old, new, count)
    return _edit(rel, fn)


def _append(rel, text):
    return _edit(rel, lambda t: t + text)


class _Shape(object):
    """A stand-in with the list's shape and no word, for the NAMES of the R5 plants (a name never holds a word; an edit built from this is
    never run: `ctx.vocab_plant` builds the real edit from the list, or returns a NOT RUN row)."""
    WORDS = ("x-y",) * 11
    TE5_ENTRIES = 14     # `lists.docsTe5` has this many entries: one plant per entry, so the names are built on the same number

    def list(self, _key):
        return ("x y",) * self.TE5_ENTRIES

    def name(self, _key):
        return "x y"

    @property
    def helper(self):
        return self


def _blind_pin_update(w):
    """A rule loses its meaning and the pin table is updated to hide it: only the keys can still tell."""
    skill = os.path.join(w, "SKILL.md")
    with open(skill, encoding="utf-8") as fh:
        text = fh.read()
    old_rules, _o, _w = rules_of(text)
    new_text = text.replace("never overwrite them", "overwrite them when they are stale", 1)
    assert new_text != text
    new_rules, _o, _w = rules_of(new_text)
    with open(skill, "w", encoding="utf-8") as fh:
        fh.write(new_text)
    me = os.path.join(w, "scripts", "invariants", "docs_rules.py")
    with open(me, encoding="utf-8") as fh:
        src = fh.read()
    assert RULE_PINS[13] in src
    with open(me, "w", encoding="utf-8") as fh:
        fh.write(src.replace(RULE_PINS[13], sha(new_rules[13]), 1))


def _write(rel, text):
    def go(w):
        path = os.path.join(w, *rel.split("/"))
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
    return go


def _prepend(rel, text):
    return _edit(rel, lambda t: text + t)


def _row_emptied(text):
    """The upgrade-notes row of the first public release with its two cells emptied, and its three pinned phrases written as prose under the table."""
    lines = text.splitlines(True)
    at = [i for i, ln in enumerate(lines) if "| **The first public release.**" in ln]
    assert len(at) == 1, at
    lines[at[0]] = "| %s |  |  |\n" % lines[at[0]].split("|")[1].strip()
    return "".join(lines) + "\n**The first public release.** (`speckit-seed.py preflight` says how) `featureStatus` (yours alone)\n"


def _drop_line(rel, digest):
    """Delete from `rel` the lines whose stripped text hashes to `digest` (a history line of lane B, gone)."""
    def fn(t):
        kept = [ln for ln in t.splitlines(True) if sha(ln.strip()) != digest]
        assert len(kept) < len(t.splitlines(True))
        return "".join(kept)
    return _edit(rel, fn)


def _after_option_a(word):
    def fn(text):
        lines = text.splitlines(True)
        inside = sorted(option_a_lines([ln.rstrip("\n") for ln in lines], GUIDE_OPTION_A_LINE))
        assert len(inside) >= 3
        lines.insert(inside[-1], "the %s step\n" % word)
        return "".join(lines)
    return fn


def _inside_option_a(word, anchor=OPTION_A_LINE):
    def fn(text):
        lines = text.splitlines(True)
        inside = sorted(option_a_lines([ln.rstrip("\n") for ln in lines], anchor))
        assert len(inside) >= 3
        lines.insert(inside[1] - 1, "the %s step\n" % word)
        return "".join(lines)
    return fn


def _pending(entry_rel, line_rel, text):
    """A plant: add `text` as a line of `line_rel` (None: add it nowhere) and a PENDING entry for its hash under `entry_rel`."""
    def go(w):
        if line_rel is not None:
            _append(line_rel, "\n" + text + "\n")(w)
        _replace("scripts/invariants/docs_rules.py", "PENDING = (\n", "PENDING = (\n    (%r, %r, 'a plant'),\n" % (entry_rel, sha(text.strip())))(w)
    return go


def vocab_plants(ctx):
    """The plants of R5 beyond the first round: every word T-E5 searches for, every file it scans, the CHANGELOG scanned whole, the
    evasions of the scanner, the helper's own failure. EVERY row is a `ctx.vocab_plant` row: its edit is built from the list, and without the
    list it is NOT RUN (the checks these plants must fail do not run then either)."""
    names = _vocab_rows(ctx, _Shape())
    return [ctx.vocab_plant(name, (lambda vocab, i=i: _vocab_rows(ctx, vocab)[i][1]), expect, only) for i, (name, _edit_fn, expect, only) in enumerate(names)]


def _vocab_rows(ctx, vocab):
    v = "R5 removed-vocabulary: no removed word"
    pend = "every PENDING entry"
    found = "every word the exit command"
    skill, me = "SKILL.md", "scripts/invariants/docs_rules.py"
    te5 = list(vocab.list("docsTe5"))
    capital, words, phrase = vocab.list("capitalised")[0], vocab.helper.WORDS, vocab.name("publisherPhrase").title()
    line = "see the %s here" % te5[0]
    out = []
    for i, w in enumerate(te5):
        out.append(("T-F2-R2F1: SKILL.md carries the word %d of the exit command's list" % i, _append(skill, "\nsee the %s here\n" % w), True, v))
    out.append(("T-F2-R2F1: SKILL.md carries the capitalised word of the exit command", _append(skill, "\nthe %s step\n" % capital), True, v))
    # every scope entry is read: one plant per file.
    for entry in _TE5_FILES + (CHANGELOG,):
        path = os.path.join(ctx.root, *entry.split("/"))
        names = sorted(os.path.relpath(os.path.join(dp, f), ctx.root).replace(os.sep, "/") for dp, _d, fs in os.walk(path) for f in fs) if os.path.isdir(path) else [entry]
        for rel in names:
            edit = _prepend(rel, "see the %s here\n" % te5[0]) if rel == CHANGELOG else _append(rel, "\nsee the %s here\n" % te5[0])
            out.append(("T-F2-R2F5: %s is in the vocabulary scope" % rel, edit, True, v))
    out += [
        ("T-F2-R2F1: a file of the guide folder that is not markdown is read too", _write("guide/notes.txt", "see the %s here\n" % te5[0]), True, v),
        ("T-F2-R2F5: a scope entry (a reference this lane rewrote) is deleted", lambda w: os.remove(os.path.join(w, "references", "upgrade-project.md")), True, v),
        ("T-F2-R2F1: a word the exit command searches for is dropped from the scan's list", _replace(me, "EXTRA_DROPPED = ()", "EXTRA_DROPPED = (10,)", 1), True, found),
        ("T-F2-R2F1: the handoff flag is dropped from the scan's list", _replace(me, "EXTRA_DROPPED = ()", "EXTRA_DROPPED = (11,)", 1), True, found),
        ("T-F2-R2F1: the dotted folder is dropped from the scan's list", _replace(me, "EXTRA_DROPPED = ()", "EXTRA_DROPPED = (7,)", 1), True, found),
        # the CHANGELOG has no exempt region: a word under any later heading is found, whatever version the heading names.
        ("T-F2-R2F1: a removed word under a second entry heading appended at the end of the CHANGELOG is found (an older version's heading exempts nothing)",
         _append(CHANGELOG, "\n## 3.51.0 \u2014 2026-11-02\n\nsee the %s here\n" % te5[0]), True, v),
        ("T-F2-R2F4: a word of the helper's own list, with a space for its hyphen", _append(skill, "\nsee the %s here\n" % words[2].replace("-", " ")), True, v),
        ("T-F2-R2F4: a word of the helper's own list, with an underscore for its hyphen", _append(skill, "\nsee the %s here\n" % words[2].replace("-", "_")), True, v),
        ("T-F2-R2F4: a word of the helper's own list, in the plural", _append(skill, "\nsee the %ss here\n" % words[2]), True, v),
        ("T-F2-R2F1: a removed word in the CHANGELOG's preamble, above every entry", _edit(CHANGELOG, lambda t: t.replace("\n## ", "\nsee the %s here\n\n## " % te5[0], 1)), True, v),
        # PENDING is coupled to the file, and goes stale with its line. The table is empty when nothing waits, so each plant builds its own entry.
        ("T-F2-R2F1: a line a pending entry excuses, in its own file (must pass)", _pending(skill, skill, line), False, v),
        ("T-F2-R2F1: a pending entry moved to another file excuses nothing there", _pending("CLAUDE.md", skill, line), True, v),
        ("T-F2-R2F1: a history line that is gone leaves its entry stale", _pending(skill, None, line), True, pend),
        ("T-F2-R2F1: a pending entry for a line that is in another file only is stale (the pair, not the hash)", _pending(skill, "CLAUDE.md", line), True, pend),
        ("T-F2-R2F1: a pending line is edited, so its hash no longer excuses it", lambda w: (_pending(skill, skill, line)(w), _replace(skill, line, line + " again")(w)), True, v),
        ("T-F2-R2F1: a pending entry of one file does not excuse the same line in a README's option-A block (the skip is README only)",
         _append(skill, "\n- **A x\n```\nsee the %s here\n```\n" % te5[0]), True, v),
        ("T-F2-R2F5: the option-A skip does not reach a guide", _append("guide/HOW-IT-WORKS.md", "\n- **A x\n```\nsee the %s here\n```\n" % te5[0]), True, v),
        ("T-F2-R2F5: a removed word inside the real option-A block of a README is lane P's (must pass)", _edit("README.md", _inside_option_a(te5[0])), False, v),
        ("R5: a removed word inside the option-A block of a guide is the same prompt as the README's (must pass)",
         _edit("guide/HOW-IT-WORKS.md", _inside_option_a(te5[0], GUIDE_OPTION_A_LINE)), False, v),
        ("R5: a removed word in a guide's text just after its option-A block is scanned", _edit("guide/HOW-IT-WORKS.md", _after_option_a(te5[0])), True, v),
        # evasions of the scanner.
        ("T-F2-R2F4: a phrase wrapped over two lines", _append(skill, "\nsee the %s\n%s here\n" % tuple(te5[8].split(" ", 1))), True, v),
        ("T-F2-R2F4: a phrase wrapped inside a blockquote", _append(skill, "\n> see the %s\n> %s here\n" % tuple(te5[8].split(" ", 1))), True, v),
        ("T-F2-R2F4: a phrase split by a blank line is two paragraphs (must pass)", _append(skill, "\nsee the %s\n\n%s here\n" % tuple(te5[8].split(" ", 1))), False, v),
        ("T-F2-R2F4: a plural", _append(skill, "\nsee the %ss here\n" % te5[8]), True, v),
        ("T-F2-R2F4: a hyphenated phrase", _append(skill, "\nsee the %s here\n" % te5[8].replace(" ", "-")), True, v),
        ("T-F2-R2F4: an underscored name", _append(skill, "\nsee the %s here\n" % te5[1].replace("-", "_")), True, v),
        ("T-F2-R2F4: a hyphenated name with a space", _append(skill, "\nsee the %s here\n" % te5[1].replace("-", " ")), True, v),
        ("T-F2-R2F4: a Cyrillic look-alike letter inside the word", _append(skill, "\nsee the %s here\n" % (te5[0][:-1] + "с")), True, v),
        ("T-F2-R2F4: a Greek look-alike capital in a phrase", _append(skill, "\nsee the %s here\n" % ("Ν" + te5[10][1:])), True, v),
        ("T-F2-R2F4: a zero-width space inside the word", _append(skill, "\nsee the %s here\n" % (te5[0][:1] + "​" + te5[0][1:])), True, v),
        ("T-F2-R2F4: a soft hyphen inside the word", _append(skill, "\nsee the %s here\n" % (te5[0][:1] + "­" + te5[0][1:])), True, v),
        ("T-F2-R2F4: full-width letters", _append(skill, "\nsee the %s here\n" % "".join(chr(ord(c) + 0xFEE0) for c in te5[0])), True, v),
        ("T-F2-R2F4: a combining mark on a letter", _append(skill, "\nsee the %s here\n" % (te5[0][:1] + "ĺ" + te5[0][2:])), True, v),
        ("T-F2-R2F4: ordinary prose that only comes near the words (must pass)",
         _append(skill, "\nthe downstream consumers of this skill; the state of the world; a cycle of work; a plain prefix\n"), False, v),
        # the helper that carries the main list.
        ("T-F3-COLD6: the maintainer's name written as a possessive phrase in the marketplace file", _replace(".claude-plugin/marketplace.json", "Skills and plugins from", "%s's Club: skills and plugins from" % phrase), True, v),
        ("T-F3-COLD6: the same phrase, lower case with a hyphen, in a README", _append("README.md", "\nthe %s's club\n" % phrase.lower().replace(" ", "-")), True, v),
        ("T-F2-R2F5: the vocabulary helper is missing", lambda w: os.remove(os.path.join(w, "scripts", "invariants", "_vocab.py")), True, v),
        ("T-F2-R2F5: the vocabulary helper cannot be imported", _append("scripts/invariants/_vocab.py", "\nraise RuntimeError('x')\n"), True, v),
    ]
    return out


def _blind_flip(n, old, new):
    """Rule `n` has one sentence flipped AND its pin is updated to hide it: only the keys (R2) can still tell."""
    def go(w):
        skill = os.path.join(w, "SKILL.md")
        with open(skill, encoding="utf-8") as fh:
            text = fh.read()
        new_text = text.replace(old, new, 1)
        assert new_text != text, (n, old)
        rules = rules_of(new_text)[0]
        with open(skill, "w", encoding="utf-8") as fh:
            fh.write(new_text)
        me = os.path.join(w, "scripts", "invariants", "docs_rules.py")
        with open(me, encoding="utf-8") as fh:
            src = fh.read()
        assert RULE_PINS[n] in src
        with open(me, "w", encoding="utf-8") as fh:
            fh.write(src.replace(RULE_PINS[n], sha(rules[n]), 1))
    return go


# One flipped sentence per rule (polarity, a number, an exception): each is run with the pin updated to match, and each must still fail on the keys.
FLIPS = {
    1: ("Nowhere else does anyone decide for the user.", "Anywhere else anyone may decide for the user."),
    2: ("Never slice by architectural layer.", "Slice by architectural layer when it is convenient."),
    3: ("Never pad.", "Pad when it helps."),
    4: ("No forward dependencies.", "Forward dependencies are fine."),
    5: ("`uncovered: none`", "`uncovered: some`"),
    6: ("Globally unique feature names.", "Locally unique feature names."),
    7: ("an *answered* question does not", "an *answered* question does too"),
    8: ("never lands in", "may land in"),
    9: ("Never infer it from how big the source looks.", "Infer it from how big the source looks."),
    10: ("Never re-invoke this skill to march through features.", "Re-invoke this skill to march through features."),
    11: ("Never anything under `specs/`.", "Anything under `specs/` is fine."),
    12: ("is never sufficient", "is sufficient"),
    13: ("never overwrite them", "overwrite them when they are stale"),
}


def rules_plants():
    r1, r2 = "R1 rules-pinned", "R2 rules-keep-meaning"
    skill = "SKILL.md"
    out = [("T-F2-R2F3: rule %d has a sentence flipped and its pin updated to hide it (the keys fail)" % n, _blind_flip(n, *FLIPS[n]), True, "%s: rule %d" % (r2, n))
           for n in sorted(FLIPS)]
    out += [
        ("T-F2-R2F3: rule 8's `always` becomes `sometimes` and the pin is updated", _blind_flip(8, "it is recorded as a question, always", "it is recorded as a question, sometimes"), True, r2 + ": rule 8"),
        ("T-F2-R2F3: rule 3's number changes and its pin is updated", _blind_flip(3, "Eight tasks per feature", "Nine tasks per feature"), True, r2 + ": rule 3"),
        ("T-F2-R2F3: rule 1's exception loses its boundary and the pin is updated", _blind_flip(1, "The one exception is manager mode", "One exception is manager mode"), True, r2 + ": rule 1"),
        ("T-F2-R2F2: text is added between the rules' heading and rule 1", _replace(skill, "## Non-negotiable rules\n\n1. ", "## Non-negotiable rules\n\nA rule may be waived by the owner.\n\n1. "), True, "part 0"),
        ("T-F2-R2F2: a new section follows the rules", _replace(skill, "## Where this writes", "## An extra section\n\nWaivers.\n\n## Where this writes"), True, "SKILL.md's sections are the ones pinned"),
        ("T-F2-R2F2: the section after the rules is renamed", _replace(skill, "## Where this writes", "## Where it writes"), True, "SKILL.md's sections are the ones pinned"),
        ("T-F2-R2F2: a section ahead of the rules is dropped", _edit(skill, lambda t: re.sub(r"(?ms)^## Measuring what the agent runs cost\n.*?(?=^## Non-negotiable)", "", t)), True, "SKILL.md's sections are the ones pinned"),
    ]
    return out


def misc_plants():
    """Each alternative of the AUTOMATIC pattern."""
    no = "no text says the install"
    out = []
    sentences = (
        ("performs", "It performs the setup automatically.", "README.md"), ("executes", "It executes the setup automatically.", "README.md"),
        ("verb after: executes", "It automatically executes the setup.", "README.md"), ("verb after: runs", "It automatically runs the setup.", "README.md"),
        ("verb after: performs", "It automatically performs the setup.", "README.md"),
        ("es: ejecuta", "El seed ejecuta la configuracion automáticamente.", "README.es.md"), ("es: corre", "El seed corre la configuracion automáticamente.", "README.es.md"),
        ("es: verb after, ejecuta", "Automáticamente ejecuta la configuracion.", "README.es.md"), ("es: verb after, corre", "Automáticamente corre la configuracion.", "README.es.md"),
        ("pt: executa", "O seed executa a configuracao automaticamente.", "README.pt-BR.md"), ("pt: roda", "O seed roda a configuracao automaticamente.", "README.pt-BR.md"),
        ("pt: verb after, executa", "Automaticamente executa a configuracao.", "README.pt-BR.md"), ("pt: verb after, roda", "Automaticamente roda a configuracao.", "README.pt-BR.md"),
        ("pt: verb after, instala", "Automaticamente instala o Spec Kit.", "guide/HOW-IT-WORKS.pt-BR.md"),
    )
    out += [("T-F2-R2F5: a sentence says the install happens by itself (%s)" % label, _append(rel, "\n" + text + "\n"), True, no) for label, text, rel in sentences]
    out += [
        ("T-F2-R2F5: a sentence that says it does NOT run by itself is not the same defect; a plain mention of automation passes (must pass)",
         _append("README.md", "\nThe seed prints the command and does not automate anything; a CI job may be automated elsewhere.\n"), False, no),
        ("T-F2-R2F5: the guides are gone, so the scan reads fewer than ten files", lambda w: __import__("shutil").rmtree(os.path.join(w, "guide")), True, no),
    ]
    return out


def plants(ctx):
    r1, r2, r3, r4, r5 = ("R1 rules-pinned", "R2 rules-keep-meaning", "R3 sentences-present", "R4 discharge-literal", "R5 removed-vocabulary: no removed word")

    def word(name, build, only):
        """A plant that writes an entry of the list: built from it, NOT RUN without it (never an invented token)."""
        return ctx.vocab_plant(name, lambda v: build(v.helper.WORDS[1], v.helper.WORDS[7], v.list("docsExtra"), v.list("capitalised")[0]), True, only)
    skill = "SKILL.md"
    short = "discharge: no code — answered open question"
    base = [
        ("T-A-RF2: rule 1 is reworded", _replace(skill, "Never guess, never pick a silent default.", "Guess when it is small, never pick a silent default."), True, "rule 1 is the text pinned"),
        ("T-A-RF2: rule 13 is renumbered 14", _replace(skill, "13. **Reuse existing project knowledge", "14. **Reuse existing project knowledge"), True, r1 + ": SKILL.md has the rules 1..13"),
        ("T-A-RF2: a rule is dropped (rule 12)", _edit(skill, lambda t: re.sub(r"(?ms)^12\. .*?(?=^13\. )", "", t)), True, r1),
        ("T-A-RF2: the second sentence of rule 6 is dropped", _replace(skill, " Check every `docs/ROADMAP-*.md`, `docs/ROADMAP.md`, and every\n   existing `specs/*` directory before naming anything.", ""), True, "rule 6 is the text pinned"),
        ("T-A-RF2: a sentence of rule 11 is dropped", _replace(skill, "Both writes are safe to repeat, which is sometimes required:", "Both writes are safe to repeat:"), True, "rule 11 is the text pinned"),
        ("T-A-RF2: a number of rule 3 changes", _replace(skill, "**Eight tasks per feature, maximum.**", "**Nine tasks per feature, maximum.**"), True, "rule 3 is the text pinned"),
        ("T-A-RF2: the rule's pin is updated blindly after a change of meaning (the keys still fail)", _blind_pin_update, True, r2 + ": rule 13"),
        ("T-A-RF2: the opening paragraph is reworded", _replace(skill, "It never builds anything itself.", "It builds a little itself."), True, "the opening paragraph"),
        ("the rules section is renamed", _replace(skill, "## Non-negotiable rules", "## Rules"), True, r1),
        word("T-A-RF2: a removed word is added to SKILL.md", lambda old_word, dotted, extras, capital: _append(skill, "\nsee the %s skill\n" % old_word), "no removed word in the skill's own text"),
        word("T-A-RF2: a removed phrase (ROT13 list) is added to a guide", lambda old_word, dotted, extras, capital: _append("guide/HOW-IT-WORKS.md", "\nrun the %s command\n" % extras[3]), r5),
        word("a removed word is added to a reference this lane rewrote", lambda old_word, dotted, extras, capital: _append("references/index-phase.md", "\nthe folder `%s/features`\n" % dotted), r5),
        word("the capitalised removed word is added to a README after the option-A block", lambda old_word, dotted, extras, capital: _append("README.pt-BR.md", "\nthe %s step\n" % capital), r5),
        word("a removed word in a README, outside the option-A block, in a code fence", lambda old_word, dotted, extras, capital: _append("README.md", "\n```\n%s\n```\n" % old_word), r5),
        ("an ordinary sentence about builders and cycles is fine " + "(must pass)", _append(skill, "\nthe feature is frozen once a cycle of work starts\n"), False, r5),
        ("the vocabulary scope shrinks below ten files", lambda w: __import__("shutil").rmtree(os.path.join(w, "guide")), True, "no removed word in the skill's own text"),
        ("a rule's pin is deleted from the table", _edit("scripts/invariants/docs_rules.py", lambda t: re.sub(r"(?m)^    3: '[0-9a-f]{64}',\n", "", t)), True, "one entry for each of the 13 rules"),
        ("a PENDING entry whose line was fixed is stale", _pending(skill, None, "see the zz-nothing here"), True, "every PENDING entry"),
        ("T-A-RF2: the discharge literal changes in decompose-phase", _replace("references/decompose-phase.md", "`" + short + "`", "`discharge: no code`"), True, r4),
        ("T-A-RF2: the discharge literal changes in the Spanish guide only", _replace("guide/HOW-IT-WORKS.es.md", "`" + short + "`", "`discharge: no code - answered open question`"), True, r4),
        ("T-A-RF1: check-roadmap carries a third literal", _replace("scripts/check-roadmap.py", short + "\"", short + " or later\""), True, r4 + ": the text and scripts"),
        ("T-A-RF1: check-roadmap carries the literal the text writes (must pass)", lambda w: None, False, r4 + ": the text and scripts"),
        ("T-A-RF1: check-roadmap carries the 3.51.0 literal again: a failure now, never an advisory", _replace("scripts/check-roadmap.py", short + "\"", short + " or context.md\""), True, r4 + ": the text and scripts"),
        ("T-A-RF1: check-roadmap has no readable DISCHARGE", _replace("scripts/check-roadmap.py", "DISCHARGE = ", "DISCHARGED = "), True, r4),
        ("T-A-RF2: the upgrade-notes row of the first public release loses its opening", _replace("references/upgrade-notes.md", "| **The first public release.**", "| **A public release.**"), True, r3),
        ("T-A-RF2: the upgrade-notes row is emptied and its pinned phrases are moved below the table", _edit("references/upgrade-notes.md", _row_emptied), True, r3),
        ("T-A-RF2: index-phase names another feature folder everywhere", _replace("references/index-phase.md", "`specs/<name>/`", "`zz-specs/<name>/`", 99), True, r3),
        word("T-A-RF2: index-phase names the old feature folder once (the vocabulary check sees it)", lambda old_word, dotted, extras, capital: _replace("references/index-phase.md", "`specs/<name>/`", "`%s/<name>/`" % dotted), r5),
        ("T-A-RF2: the Spanish guide's gate exit code changes", _replace("guide/HOW-IT-WORKS.es.md", "rechaza (código de salida 1, ", "rechaza (código de salida 3, "), True, r3),
        ("T-A-RF2: a sentence says the install runs automatically", _append("guide/HOW-IT-WORKS.md", "\nSpec Kit runs it automatically when the roadmap is done.\n"), True, "no text says the install"),
        ("T-A-RF2: a sentence says the install happens automatically, verb after", _append("README.md", "\nIt automatically installs Spec Kit for you.\n"), True, "no text says the install"),
        ("T-A-RF2: a Spanish sentence says automatically, verb after", _append("README.pt-BR.md", "\nAutomaticamente instala o Spec Kit.\n"), True, "no text says the install"),
        ("T-A-RF4: a guide loses the discharge literal altogether", _edit("guide/HOW-IT-WORKS.md", lambda t: re.sub(r"`discharge: no code[^`]*`", "the marker", t)), True, r4),
        ("T-A-RF2: a Spanish sentence says the install runs by itself", _append("README.es.md", "\nEl seed instala Spec Kit automáticamente.\n"), True, "no text says the install"),
        ("T-A-RF2: the preflight command name changes in scope-phase", _replace("references/scope-phase.md", "speckit-seed.py preflight --root", "speckit-seed.py check --root"), True, r3),
        ("T-A-RF2: the seeder loses its preflight subcommand", _replace("scripts/speckit-seed.py", 'add_parser("preflight"', 'add_parser("probe"'), True, "has the `preflight` subcommand"),
        ("T-A-RF5: the English guide's table says four again", _replace("guide/HOW-IT-WORKS.md", "six endings, below", "four skip cases, below"), True, r3),
        ("T-A-RF5: the Portuguese guide's count of endings changes", _edit("guide/HOW-IT-WORKS.pt-BR.md", lambda t: re.sub(r"Seis\s+finais", "Quatro finais", t, count=1)), True, r3),
        ("a sentence that merely says Spec Kit installs nothing automatically " + "(must pass)", _append("guide/HOW-IT-WORKS.md", "\nNothing here is done by hand.\n"), False, r3),
    ]
    return base + rules_plants() + misc_plants() + vocab_plants(ctx)


if __name__ == "__main__":  # print the pin table for the working tree: paste it over RULE_PINS (and OPENING_PIN) after an approved edit of a rule
    _text = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "SKILL.md"), encoding="utf-8").read()
    print("RULE_PINS = {")
    for _n, _r in sorted(rules_of(_text)[0].items()):
        print("    %d: %r," % (_n, sha(_r)))
    print("}")
    print("OPENING_PIN = %r" % sha(opening(_text)))
