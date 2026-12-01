# Layer: maintainer
"""The documentation invariants: the README and the guide say what the scripts and each other say.

One check per fact, each with a planted defect in `plants(ctx)` (a copy of the tree, one mutation, the check must fail):

D3  readme-script-count: each README states, as digits next to `Python 3 helper scripts` (or its translation), the number of `.py`
    names in `REQUIRED_SCRIPTS` of install.sh. A README without that sentence, or with a word where the digits belong, fails.
D3  install-facts: each README carries exactly one `uvx --from git+...@<pin> specify init ...` line equal to `INSTALL_COMMAND` of
    scripts/speckit-seed.py, and every `(vX.Y.Z)` pin it states within ten lines of that command, and every version written in prose after `Spec Kit`, is `SPECKIT_PIN`; a guide that quotes a pin or an install line
    quotes the seeder's. The seeder is parsed with `ast`, never executed.
D4  doc-paths-exist: every `scripts/<name>.(py|js|mjs|sh)` and `references/<name>.md` named in SKILL.md, references/*.md, README*.md, guide/*.md,
    CONTRIBUTING.md and CLAUDE.md is a file of the tree (the CHANGELOG is history and is not read). D4_ALLOW lists the paths that name a user
    project's file, each with its reason; a hit is triaged by reading it, never added blindly.
D6  installers-point-to-preflight: the two installers carry NO install command (no `uvx`, no `specify init`, no install-command variable) and print a pointer to
    `speckit-seed.py <sub> --root`, where `<sub>` is `preflight` and a subcommand the seeder's parser really has (read with `ast`); each README's Prerequisite section
    and any guide quote the seeder's own install command character for character (the seeder is the one source of it).
D7  pin-equal: the pin is ONE value, the seeder's `SPECKIT_PIN` line; the installers carry no pin (no `spec-kit@`, no `SPECKIT_PIN`, no `vX.Y.Z` literal) and do not read it;
    each README names the seeder's pin and only that one.
D8  doc-subcommands: every `speckit-seed.py <sub>` and `speckit-gate.py <sub>` command written in SKILL.md, references, README*.md, guide, CONTRIBUTING.md and
    CLAUDE.md names a subcommand the script's parser has (read with `ast`); a sentence such as `speckit-gate.py is read-only` is not a command.
D9  rules-count: the number of non-negotiable rules CONTRIBUTING.md and CLAUDE.md state is the number SKILL.md numbers.
D10 stop-keys-count: the number of stop keys the CHANGELOG states is the number of keys of the stops line of references/speckit-cycle.md.
D11 gate-exit-codes: the exit codes CLAUDE.md's gate row states equal the gate's own description and the kernel's EXIT_ constants.
D12 tables-contiguous: no table of CLAUDE.md, CONTRIBUTING.md, a README or a guide is cut by a blank line.
D13 preflight-remedy: each README names `feature-json-tracked` and gives, byte for byte, the two commands that clear it; the seeder still has both.
D14 row-flags-exist: every `--flag` a script-table row of CLAUDE.md, CONTRIBUTING.md or a README names is declared (by `ast`) by the script the row is about, or by a file the row also names.
D5  doc-links-resolve: every relative markdown link in README*.md and guide/*.md reaches a file (or directory) that exists and,
    when it carries `#anchor`, a heading of the target whose GitHub slug is that anchor. A scan that found no document fails:
    an empty scope is not a pass. The links read are every `](t)` and `](<t>)` (images, wrapped text, a badge), reference definitions `[x]: t` and HTML `href` and `src`, quoted or not; a setext heading is a heading;
    a `?query` and a `%`-encoding are removed before the lookup, an anchor is compared in lower case (GitHub lowers it), a link
    inside a fence or an inline code span is not a link, and a fence (backticks or `~~~`) that is never closed is a FAILURE with
    its line number (a fence that swallows the rest of a file used to blank every link below it in silence).
"""

import ast
import os
import re
import unicodedata
from urllib.parse import unquote

COPY = ("install.sh", "install.ps1", "SKILL.md", "README.md", "README.es.md", "README.pt-BR.md", "guide", "references", "benchmark", "CHANGELOG.md", "CONTRIBUTING.md", "CLAUDE.md",
        "scripts")

DOC_FILES = ("README.md", "README.es.md", "README.pt-BR.md")
GUIDE_DIR = "guide"
SEEDER = "scripts/speckit-seed.py"
LINK = re.compile(r"\]\(\s*(<[^>\n]*>|[^)\s]+)(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\)")  # the `](target)` of a link or an image, whatever the text before it (wrapped, nested)
REF_DEF = re.compile(r"^ {0,3}\[[^\]\n]+\]:[ \t]*(<[^>\n]*>|\S+)", re.M)
HREF = re.compile(r"""\b(?:href|src)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))""", re.I)  # quoted or not: <a href>, <img src>
FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})(.*)$")
CODE_SPAN = re.compile(r"(`+)[^`\n]+?\1")
SCRIPT_COUNT = re.compile(r"(\S+) (?:Python 3 helper scripts|scripts auxiliares em Python 3|scripts auxiliares en Python 3)")
REQUIRED_SCRIPTS = re.compile(r"^REQUIRED_SCRIPTS=\(([^)]*)\)", re.M)
SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
INSTALL_LINE = re.compile(r"^[ \t]*uvx --from git\+\S+ specify init\b.*$", re.M)
PIN_AT = re.compile(r"spec-kit@(\S+)")
PIN_PAREN = re.compile(r"\((v\d+\.\d+\.\d+)\)")
PATH_NAMED = re.compile(r"(?<![\w./-])((?:scripts|references)/[A-Za-z0-9_.-]+\.(?:py|js|mjs|sh|md))\b")
D4_ALLOW = ()  # (path, reason): a path a document names that is a user project's file, not one of this tree's; empty: the first run needed none
D4_NAMED_IN = ("SKILL.md", "CONTRIBUTING.md", "CLAUDE.md")
PREREQUISITE = re.compile(r"^##[ \t]+(?:Prerequisite|Prerrequisito|Pr\u00e9-requisito)\b", re.I | re.M)
SEEDER_PIN_LINE = re.compile(r'^SPECKIT_PIN = "(.*)"$', re.M)  # the form of the seeder's pin line: one assignment of a string, read by the preflight and by this check
INSTALLERS = ("install.sh", "install.ps1")
INSTALLER_COMMAND_WORDS = re.compile(r"uvx\b|specify[ \t]+init\b|SPECKIT_INSTALL_COMMAND|\$installCommand|specify[ \t]+--version")  # an install command, or a version check of Spec Kit: the installers have none
INSTALLER_PIN_WORDS = re.compile(r"spec-kit@|SPECKIT_PIN|(?<![\w.])v\d+\.\d+\.\d+(?![\w.])")  # a pin: the installers carry none and read none
POINTER_SUB = re.compile(r"[ \t\"}]([a-z][a-z-]*)[ \t]+--root\b")  # `<sub> --root` in an installer's pointer line
PIN_WINDOW = 10  # lines after the install command in which the README states the pin in parentheses
PIN_PROSE = re.compile(r"Spec[ \t]?-?Kit\b[^\n\d]{0,30}?v?(\d+\.\d+(?:\.\d+)?)", re.I)  # `Spec Kit v1.3.0`, `Spec Kit (v1.3.0)`, `Spec Kit release 1.3`
HEADING_ATX = re.compile(r"^#{1,6}[ \t]+(.+?)[ \t]*#*[ \t]*$")
SETEXT_UNDERLINE = re.compile(r"^ {0,3}(?:=+|-+)[ \t]*$")
NOT_PARAGRAPH = re.compile(r"^\s*(?:[>|]|[-*+][ \t]|\d+[.)][ \t]|#{1,6}[ \t])")


def split_fences(text):
    """(lines with every fenced line blanked, line number of a fence that is never closed or 0). A fence opens with three or more
    backticks or tildes and closes with the same character, at least as many, and nothing else on the line; a backtick fence whose
    info string holds a backtick is inline code, not a fence."""
    out, ch, size, opened = [], None, 0, 0
    for n, line in enumerate(text.splitlines(), 1):
        m = FENCE.match(line)
        if ch is None:
            if m and not (m.group(1)[0] == "`" and "`" in m.group(2)):
                ch, size, opened = m.group(1)[0], len(m.group(1)), n
                out.append("")
            else:
                out.append(line)
        else:
            if m and m.group(1)[0] == ch and len(m.group(1)) >= size and not m.group(2).strip():
                ch = None
            out.append("")
    return out, (opened if ch is not None else 0)


def docs(ctx):
    """The repo-relative names of the documents the links are read from (README*.md, guide/*.md), in order."""
    out = [n for n in DOC_FILES if os.path.isfile(os.path.join(ctx.root, n))]
    gd = os.path.join(ctx.root, GUIDE_DIR)
    if os.path.isdir(gd):
        out += [GUIDE_DIR + "/" + f for f in sorted(os.listdir(gd)) if f.endswith(".md")]
    return out


def slug(heading):
    """GitHub's anchor of a heading: markup removed, lower case, everything but letters, digits, `_`, `-` and spaces dropped,
    spaces to hyphens."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading)
    text = re.sub(r"[`*~]", "", text).strip().lower()
    kept = "".join(c for c in text if c in " -_" or unicodedata.category(c)[0] in "LN" or unicodedata.category(c) in ("Mn", "Mc"))
    return kept.replace(" ", "-")


def heading_texts(lines):
    """The text of every heading of a document (its lines already stripped of fences), in order: `# x` headings and setext headings (a
    paragraph underlined by `===` or `---`; a list item, a quote or a table row is not one)."""
    out, para = [], []
    for ln in lines:
        m = HEADING_ATX.match(ln)
        if m:
            out.append(m.group(1))
            para = []
        elif SETEXT_UNDERLINE.match(ln) and para:
            out.append(" ".join(para))
            para = []
        elif not ln.strip() or NOT_PARAGRAPH.match(ln):
            para = []
        else:
            para.append(ln.strip())
    return out


def anchors(ctx, rel):
    """(set of anchors of a markdown file (GitHub numbers a repeated one `-1`, `-2`...), why not): `(None, why)` when the file cannot be
    read or holds a fence that is never closed (what follows it could not be read as headings)."""
    text = ctx.read(*rel.split("/"))
    if text is None:
        return None, "it cannot be read"
    lines, opened = split_fences(text)
    if opened:
        return None, "a fence opened at line %d is never closed" % opened
    seen, out = {}, set()
    for h in heading_texts(lines):
        s = slug(h)
        n = seen.get(s, 0)
        seen[s] = n + 1
        out.add(s if n == 0 else "%s-%d" % (s, n))
    return out, ""


def targets(prose):
    """Every link target of a text already stripped of fences: inline, `<angle>` form, reference definition, HTML href. A link in an
    inline code span is not a link."""
    prose = "\n".join(CODE_SPAN.sub("", ln) for ln in prose.splitlines())
    found = [m.strip("<>") for m in LINK.findall(prose)]
    found += [m.strip("<>") for m in REF_DEF.findall(prose)]
    return found + [next(g for g in m if g) for m in HREF.findall(prose) if any(m)]


def broken_links(ctx, names):
    """['file: (target) why'] for every relative link that does not resolve; a fence that is never closed is one entry with its line."""
    bad = []
    for rel in names:
        text = ctx.read(*rel.split("/"))
        if text is None:
            bad.append("%s: cannot be read" % rel)
            continue
        lines, opened = split_fences(text)
        if opened:
            bad.append("%s:%d: a fence opened here is never closed, so no link below it could be read" % (rel, opened))
            continue
        for target in targets("\n".join(lines)):
            if SCHEME.match(target) or target.startswith("//"):
                continue
            path, _, frag = target.partition("#")
            path, frag = unquote(path.partition("?")[0]), unquote(frag).lower()
            if path.startswith("/"):
                dest = os.path.normpath(path.lstrip("/")).replace(os.sep, "/")
            else:
                dest = rel if not path else os.path.normpath(os.path.join(os.path.dirname(rel), path)).replace(os.sep, "/")
            full = os.path.join(ctx.root, *dest.split("/"))
            if dest == ".." or dest.startswith("../") or not os.path.exists(full):
                bad.append("%s: (%s) there is no such file inside the tree" % (rel, target))
                continue
            if frag:
                if not dest.endswith(".md"):
                    bad.append("%s: (%s) an anchor into a file that is not markdown" % (rel, target))
                    continue
                found, why = anchors(ctx, dest)
                if found is None:
                    bad.append("%s: (%s) the anchors of %s cannot be read: %s" % (rel, target, dest, why))
                elif frag not in found:
                    bad.append("%s: (%s) no heading of %s has that anchor" % (rel, target, dest))
    return bad


def required_py_scripts(ctx):
    """The `.py` names in install.sh's REQUIRED_SCRIPTS, or None when the array cannot be read (that is a failure, not a skip)."""
    text = ctx.read("install.sh")
    m = REQUIRED_SCRIPTS.search(text) if text else None
    return [n for n in m.group(1).split() if n.endswith(".py")] if m else None


def check_script_count(ctx):
    wanted = required_py_scripts(ctx)
    ctx.check("D3 readme-script-count: install.sh's REQUIRED_SCRIPTS can be read", bool(wanted), "no REQUIRED_SCRIPTS array with a .py name in install.sh")
    for rel in DOC_FILES:
        text = ctx.read(rel)
        found = SCRIPT_COUNT.findall(ctx.strip_fences(text)) if text is not None else []
        ok = wanted is not None and len(found) == 1 and found[0] == str(len(wanted))
        ctx.check("D3 readme-script-count: %s states %s helper scripts as digits" % (rel, len(wanted) if wanted else "?"), ok,
                  "%s: the sentence reads %s; REQUIRED_SCRIPTS has %s .py names" % (rel, found or "nothing (no sentence, or no such phrase)", len(wanted) if wanted else "?"))


def seeder_facts(ctx):
    """((pin, install command), why): the two constants of scripts/speckit-seed.py read with `ast` (the file is never executed);
    `(None, why)` when the file or a constant cannot be read: that is a failure, not a skip."""
    tree = ctx.parse(SEEDER)
    if tree is None:
        return None, "%s cannot be read or parsed" % SEEDER
    consts, command = {}, None
    for node in tree.body:
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)):
            continue
        name, value = node.targets[0].id, node.value
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            consts[name] = value.value
        elif name == "INSTALL_COMMAND" and isinstance(value, ast.BinOp) and isinstance(value.op, ast.Mod) \
                and isinstance(value.left, ast.Constant) and isinstance(value.left.value, str):
            parts = value.right.elts if isinstance(value.right, ast.Tuple) else [value.right]
            args = [consts.get(e.id) if isinstance(e, ast.Name) else (e.value if isinstance(e, ast.Constant) else None) for e in parts]
            if all(isinstance(a, str) for a in args):
                try:
                    command = value.left.value % tuple(args)
                except (TypeError, ValueError):
                    command = None
    if "SPECKIT_PIN" not in consts or not command:
        return None, "%s: SPECKIT_PIN or INSTALL_COMMAND is not a string the check can read" % SEEDER
    return (consts["SPECKIT_PIN"], command), ""


def stated_pins(text):
    """The `(vX.Y.Z)` pins within PIN_WINDOW lines after the first install command: the sentence that states which release the skill was built
    against. A `(vX.Y.Z)` anywhere else (a version of this skill, say) is not a claim about Spec Kit."""
    lines = text.splitlines()
    at = next((i for i, ln in enumerate(lines) if INSTALL_LINE.match(ln)), None)
    return [] if at is None else PIN_PAREN.findall("\n".join(lines[at:at + PIN_WINDOW + 1]))


def prose_pins(text):
    """Every version number written right after the words `Spec Kit` (a `v` and a patch number optional), without the `v`."""
    return [m for m in PIN_PROSE.findall(text)]


def check_install_facts(ctx):
    facts, why = seeder_facts(ctx)
    d3 = "D3 install-facts"
    ctx.check(d3 + ": the seeder's pin and install command can be read", facts is not None, why)
    for rel in DOC_FILES:
        text = ctx.read(rel)
        if facts is None or text is None:
            ctx.check("%s: %s carries the seeder's install command and pin" % (d3, rel), False, "%s cannot be judged: %s" % (rel, why or "it cannot be read"))
            continue
        pin, command = facts
        lines = [ln.strip() for ln in INSTALL_LINE.findall(text)]
        pins = [m.rstrip("`") for m in PIN_AT.findall(text)]
        stated = stated_pins(text)
        prose = prose_pins(text)
        ok = lines == [command] and bool(stated) and all(s == pin for s in stated) and all(m == pin for m in pins) and all(v == pin.lstrip("v") for v in prose)
        ctx.check("%s: %s carries the seeder's install command and pin" % (d3, rel), ok,
                  "%s: install lines %s, the seeder's is %r; pins in `(vX.Y.Z)` form within %d lines of the install command %s, the seeder's is %s; "
                  "pins written in prose after `Spec Kit` %s" % (rel, lines or "none", command, PIN_WINDOW, stated or "none", pin, prose or "none"))
    for rel in docs(ctx):
        if not rel.startswith(GUIDE_DIR + "/"):
            continue
        text = ctx.read(*rel.split("/")) or ""
        if facts is None:
            ctx.check("%s: %s quotes the seeder's pin and install command or none" % (d3, rel), False, "the seeder's facts cannot be read")
            continue
        pin, command = facts
        lines = [ln.strip() for ln in INSTALL_LINE.findall(text)]
        pins = [m.rstrip("`.,)") for m in PIN_AT.findall(text)]
        prose = prose_pins(text)
        ok = all(ln == command for ln in lines) and all(m == pin for m in pins) and all(v == pin.lstrip("v") for v in prose)
        ctx.check("%s: %s quotes the seeder's pin and install command or none" % (d3, rel), ok,
                  "%s: install lines %s, pins %s, pins written in prose after `Spec Kit` %s; the seeder's: %r" % (rel, lines, pins, prose or "none", command))


def d4_scan_names(ctx):
    names = [n for n in D4_NAMED_IN if ctx.read(n) is not None]
    refs = os.path.join(ctx.root, "references")
    if os.path.isdir(refs):
        names += ["references/" + f for f in sorted(os.listdir(refs)) if f.endswith(".md")]
    return names + docs(ctx)


def check_doc_paths(ctx):
    allowed = {a for a, _why in D4_ALLOW}
    names = d4_scan_names(ctx)
    ctx.check("D4 doc-paths-exist: SKILL.md, references, README*.md, guide, CONTRIBUTING.md and CLAUDE.md were found", len(names) >= 10, "found %d documents" % len(names))
    missing = []
    for rel in names:
        text = ctx.read(*rel.split("/"))
        for n, line in enumerate((text or "").splitlines(), 1):
            for path in PATH_NAMED.findall(line):
                if path not in allowed and not os.path.isfile(os.path.join(ctx.root, *path.split("/"))):
                    missing.append("%s:%d names %s, which is not a file of the tree" % (rel, n, path))
    ctx.check("D4 doc-paths-exist: every scripts/ and references/ file a document names exists", not missing, "\n".join(missing))


def pointer_subs(text):
    """The subcommand words written as `<sub> --root` on the lines of an installer that name the seeder."""
    out = set()
    for line in text.splitlines():
        if "speckit-seed.py" in line or "PREFLIGHT_PATH" in line or "$seeder" in line:
            out.update(POINTER_SUB.findall(line))
    return out


def check_install_lines(ctx):
    facts, why = seeder_facts(ctx)
    d6 = "D6 installers-point-to-preflight"
    ctx.check(d6 + ": the seeder's install command can be read", facts is not None, why)
    if facts is None:
        return
    pin, command = facts
    subs, why_subs = subcommands_of(ctx, SEEDER)
    ctx.check(d6 + ": the seeder's subcommands can be read and have `preflight`", subs is not None and "preflight" in subs, why_subs or "the seeder has no `preflight` subcommand")
    for rel in INSTALLERS:
        text = ctx.read(rel) or ""
        words = INSTALLER_COMMAND_WORDS.findall(text)
        ctx.check("%s: %s carries no install command and no version check of Spec Kit" % (d6, rel), bool(text) and not words,
                  "%s holds %s: the seeder's preflight prints the pinned command, the installers print none" % (rel, words or "nothing (it cannot be read)"))
        found = pointer_subs(text)
        ctx.check("%s: %s points to a seeder subcommand that exists (preflight)" % (d6, rel), subs is not None and "preflight" in found and found <= subs,
                  "%s points to %s through `<sub> --root`; the seeder's subcommands are %s and the pointer must be `preflight`" % (rel, sorted(found) or "nothing", sorted(subs or ())))
    for rel in DOC_FILES:
        text = ctx.read(rel) or ""
        m = PREREQUISITE.search(text)
        rest = text[m.end():] if m else ""
        nxt = re.search(r"^## ", rest, re.M)
        block = " ".join((rest[:nxt.start()] if nxt else rest).split())
        ctx.check("%s: %s has a Prerequisite section carrying the seeder's command" % (d6, rel), bool(m) and " ".join(command.split()) in block,
                  "%s: %s" % (rel, "no `## Prerequisite` heading" if not m else "the section does not carry %r" % command))
    for rel in docs(ctx):
        if rel.startswith(GUIDE_DIR + "/"):
            lines = [ln.strip() for ln in INSTALL_LINE.findall(ctx.read(*rel.split("/")) or "")]
            ctx.check("%s: %s quotes the seeder's command or none" % (d6, rel), all(ln == command for ln in lines), "%s quotes %s; the seeder's is %r" % (rel, lines, command))


def check_pin_equal(ctx):
    d7 = "D7 pin-equal"
    facts, why = seeder_facts(ctx)
    ctx.check(d7 + ": the seeder's pin can be read", facts is not None, why)
    if facts is None:
        return
    pin = facts[0]
    in_form = SEEDER_PIN_LINE.findall(ctx.read(*SEEDER.split("/")) or "")
    ctx.check(d7 + ": the seeder's SPECKIT_PIN line is one string assignment, and says the same", bool(in_form) and in_form[-1] == pin,
              "the seeder's pin line reads %s; the pin is %r" % (in_form or "nothing", pin))
    for rel in INSTALLERS:
        text = ctx.read(rel) or ""
        own = INSTALLER_PIN_WORDS.findall(text)
        ctx.check("%s: %s carries no pin and does not read one" % (d7, rel), bool(text) and not own,
                  "%s holds %s: the seeder is the only source of the pin" % (rel, own or "nothing (it cannot be read)"))
    for rel in DOC_FILES:
        text = ctx.read(rel) or ""
        pins = [m.rstrip("`") for m in PIN_AT.findall(text)]
        stated = stated_pins(text)
        ctx.check("%s: %s names the pin, and only the pin" % (d7, rel), bool(pins) and all(m == pin for m in pins) and bool(stated) and all(v == pin for v in stated),
                  "%s: pins in install lines %s, in parentheses %s; the seeder's is %s" % (rel, pins or "none", stated or "none", pin))


NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
                "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16}
SCRIPT_COMMAND = re.compile(r"speckit-(seed|gate)\.py[ \t]+([A-Za-z][\w-]*)(?=[ \t]*(?:$|`|[ \t][-<\[.$A-Z0-9`/]))", re.M)  # a command, not a sentence: `speckit-gate.py is read-only` is prose
RULES_STATED = re.compile(r"\b(\d+|%s)[ \t]+non-negotiable[ \t]+rules\b" % "|".join(NUMBER_WORDS), re.I)
RULE_LINE = re.compile(r"^(\d+)\.[ \t]+\*\*", re.M)
STOPS_LINE = re.compile(r"(?m)^<!-- stops: ([^>]*?) -->[ \t]*$")
STOP_STATED = re.compile(r"\b(\d+|%s)[ \t]+stop[ \t]+keys\b" % "|".join(NUMBER_WORDS), re.I)
EXIT_PHRASE = re.compile(r"(?<![\w.-])([012])[ \t]+(not done|done|could not gate)\b")
TABLE_ROW = re.compile(r"^[ \t]*\|")
TABLE_RULE = re.compile(r"^[ \t]*\|?[ \t]*:?-{3,}")
TABLE_DOCS = ("CLAUDE.md", "CONTRIBUTING.md", "README.md", "README.es.md", "README.pt-BR.md")
REMEDY_FILES = ("README.md", "README.es.md", "README.pt-BR.md")
REMEDY_KEY = "feature-json-tracked"
REMEDY_FIX = "python3 .claude/skills/spec-driven-roadmap/scripts/speckit-seed.py preflight --root . --fix-gitignore"
REMEDY_RM = "git rm --cached .specify/feature.json"


def number_of(token):
    return int(token) if token.isdigit() else NUMBER_WORDS.get(token.lower())


def subcommands_of(ctx, rel):
    """(set of the subcommand names the script's parser really has, why not): `add_parser("x")` calls, and `add_parser(name)` inside a
    `for name in ("a", "b")` loop of constants. Parsed with `ast`, never executed."""
    text = ctx.read(*rel.split("/"))
    if text is None:
        return None, "%s cannot be read" % rel
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return None, "%s does not parse: %s" % (rel, exc)
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add_parser" and node.args:
            a = node.args[0]
            if isinstance(a, ast.Constant) and isinstance(a.value, str):
                out.add(a.value)
        if isinstance(node, ast.For) and isinstance(node.target, ast.Name) and isinstance(node.iter, (ast.Tuple, ast.List)):
            consts = [e.value for e in node.iter.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
            for sub in ast.walk(node):
                if (isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and sub.func.attr == "add_parser" and sub.args
                        and isinstance(sub.args[0], ast.Name) and sub.args[0].id == node.target.id):
                    out.update(consts)
    return (out, "") if out else (None, "%s has no subcommand the check could read" % rel)


def check_doc_subcommands(ctx):
    """D8: every `speckit-seed.py <sub>` and `speckit-gate.py <sub>` command a document writes names a subcommand the script has."""
    d8 = "D8 doc-subcommands"
    real = {}
    for which in ("seed", "gate"):
        subs, why = subcommands_of(ctx, "scripts/speckit-%s.py" % which)
        ctx.check("%s: the subcommands of speckit-%s.py can be read" % (d8, which), subs is not None, why)
        real[which] = subs
    if None in real.values():
        return
    names = ["CLAUDE.md", "CONTRIBUTING.md", "SKILL.md"] + docs(ctx)
    refs = os.path.join(ctx.root, "references")
    if os.path.isdir(refs):
        names += ["references/" + f for f in sorted(os.listdir(refs)) if f.endswith(".md")]
    bad, seen = [], 0
    for rel in names:
        for n, line in enumerate((ctx.read(*rel.split("/")) or "").splitlines(), 1):
            for m in SCRIPT_COMMAND.finditer(line):
                seen += 1
                if m.group(2) not in real[m.group(1)]:
                    bad.append("%s:%d writes `speckit-%s.py %s`; its subcommands are %s" % (rel, n, m.group(1), m.group(2), ", ".join(sorted(real[m.group(1)]))))
    ctx.check("%s: the documents were found to write commands of the two scripts" % d8, seen >= 4, "found %d such commands: an empty scan is not a pass" % seen)
    ctx.check("%s: every speckit-seed.py and speckit-gate.py command a document writes names a subcommand the script has" % d8, not bad, "\n".join(bad))


def check_rule_count(ctx):
    """D9: the number of non-negotiable rules CONTRIBUTING.md and CLAUDE.md state is the number SKILL.md numbers."""
    d9 = "D9 rules-count"
    skill = ctx.read("SKILL.md") or ""
    m = re.search(r"(?ms)^## Non-negotiable rules\b.*?(?=^## )", skill)
    nums = [int(x) for x in RULE_LINE.findall(m.group(0))] if m else []
    ok = bool(nums) and nums == list(range(1, len(nums) + 1))
    ctx.check("%s: SKILL.md's rules section is numbered 1..N" % d9, ok, "the numbers found: %s" % (nums or "no `## Non-negotiable rules` section"))
    if not ok:
        return
    for rel in ("CONTRIBUTING.md", "CLAUDE.md"):
        stated = [number_of(t) for t in RULES_STATED.findall(ctx.read(rel) or "")]
        ctx.check("%s: %s states the number of rules SKILL.md has (%d)" % (d9, rel, len(nums)), bool(stated) and all(s == len(nums) for s in stated),
                  "%s states %s; SKILL.md numbers %d" % (rel, stated or "no count", len(nums)))


def check_stop_keys(ctx):
    """D10: the number of stop keys the CHANGELOG states is the number of keys of the `<!-- stops: -->` line of references/speckit-cycle.md."""
    d10 = "D10 stop-keys-count"
    m = STOPS_LINE.search(ctx.read("references", "speckit-cycle.md") or "")
    keys = [k.strip() for k in m.group(1).split(",") if k.strip()] if m else []
    ctx.check("%s: references/speckit-cycle.md has a stops line" % d10, bool(keys), "no `<!-- stops: ... -->` line")
    if not keys:
        return
    stated = [number_of(t) for t in STOP_STATED.findall(ctx.read("CHANGELOG.md") or "")]
    ctx.check("%s: the CHANGELOG states the number of stop keys the cycle has (%d)" % (d10, len(keys)), bool(stated) and all(s == len(keys) for s in stated),
              "the CHANGELOG states %s; the cycle's stops line has %d" % (stated or "no count", len(keys)))


def exit_codes(text):
    return {int(c): w for c, w in EXIT_PHRASE.findall(text)}


def check_gate_exit_codes(ctx):
    """D11: the exit codes CLAUDE.md states in the gate's row equal the gate's own description and the kernel's constants."""
    d11 = "D11 gate-exit-codes"
    gate = ctx.read("scripts", "speckit-gate.py") or ""
    m = re.search(r'prog=NAME, description="([^"\n]*)"', gate)
    own = exit_codes(m.group(1)) if m else {}
    lib = dict(re.findall(r"^EXIT_(OK|REFUSED|CANNOT) = (\d+)$", ctx.read("scripts", "sdrlib.py") or "", re.M))
    ctx.check("%s: the gate's description and the kernel's constants can be read" % d11, sorted(own) == [0, 1, 2] and len(lib) == 3,
              "the gate's description gives %s; the kernel's EXIT_ constants %s" % (own or "no exit codes", lib or "none"))
    if sorted(own) != [0, 1, 2] or len(lib) != 3:
        return
    ctx.check("%s: the gate's description is the kernel's convention (0 ok, 1 refused, 2 cannot)" % d11,
              (lib["OK"], lib["REFUSED"], lib["CANNOT"]) == ("0", "1", "2") and own == {0: "done", 1: "not done", 2: "could not gate"}, "%s against %s" % (own, lib))
    rows = [ln for ln in (ctx.read("CLAUDE.md") or "").splitlines() if ln.startswith("| `scripts/speckit-gate.py`")]
    stated = exit_codes(rows[0]) if len(rows) == 1 else {}
    ctx.check("%s: CLAUDE.md's gate row states the gate's exit codes" % d11, stated == own, "the row states %s (rows found: %d); the gate says %s" % (stated or "none", len(rows), own))


def check_tables(ctx):
    """D12: a markdown table is not cut by a blank line: a row, a blank line and another row (not the header of a new table) detaches the rows."""
    d12 = "D12 tables-contiguous"
    bad, seen = [], 0
    for rel in TABLE_DOCS + tuple(n for n in docs(ctx) if n.startswith(GUIDE_DIR + "/")):
        text = ctx.read(*rel.split("/"))
        if text is None:
            bad.append("%s cannot be read" % rel)
            continue
        lines, _opened = split_fences(text)
        seen += 1
        for i in range(len(lines) - 2):
            if TABLE_ROW.match(lines[i]) and not lines[i + 1].strip() and TABLE_ROW.match(lines[i + 2]) \
                    and not (i + 3 < len(lines) and TABLE_RULE.match(lines[i + 3])):
                bad.append("%s:%d is a table row followed by a blank line and another row: the rows below are detached from the table" % (rel, i + 1))
    ctx.check("%s: no table of the documents is cut by a blank line" % d12, seen >= 6 and not bad, "\n".join(bad) or "read %d documents, fewer than 6" % seen)


def check_preflight_remedy(ctx):
    """D13: each README says what `feature-json-tracked` means and gives the exact remedy, and the seeder has that refusal and that flag."""
    d13 = "D13 preflight-remedy"
    seeder = ctx.read(*SEEDER.split("/")) or ""
    ctx.check("%s: the seeder has the refusal `%s` and the `--fix-gitignore` flag" % (d13, REMEDY_KEY), '"%s"' % REMEDY_KEY in seeder and '"--fix-gitignore"' in seeder,
              "the seeder no longer has one of them: the READMEs' remedy is for a refusal that is gone")
    for rel in REMEDY_FILES:
        text = ctx.read(rel) or ""
        para = [p for p in re.split(r"\n[ \t]*\n", text) if "`%s`" % REMEDY_KEY in p]
        ok = len(para) == 1 and ("`%s`" % REMEDY_FIX) in para[0] and ("`%s`" % REMEDY_RM) in para[0]
        ctx.check("%s: %s says what `%s` means and gives both commands, byte for byte" % (d13, rel, REMEDY_KEY), ok,
                  "%s: %d paragraphs name the refusal; the paragraph must carry `%s` and `%s`" % (rel, len(para), REMEDY_FIX, REMEDY_RM))


ROW_SCRIPT = re.compile(r"^\|[ \t]*`(scripts/[A-Za-z0-9_./-]+\.(?:py|js|mjs|sh)|scripts/hooks/pre-commit)`")
ROW_NAMED = re.compile(r"`((?:scripts/)?[A-Za-z0-9_./-]+\.(?:py|js|mjs|sh|ps1))`")
FLAG = re.compile(r"(?<![\w-])(--[a-z][a-z0-9-]*)")
FLAG_ROWS = ("CLAUDE.md", "CONTRIBUTING.md") + DOC_FILES


def declared_flags(ctx, rel):
    """(set of the `--flag` strings a file declares, why not): a `.py` file by `ast` (every string constant that is a flag: `add_argument`, `in sys.argv`),
    any other file by the flags written in its text. None when the file cannot be read."""
    text = ctx.read(*rel.split("/"))
    if text is None:
        return None, "%s cannot be read" % rel
    if rel.endswith(".py"):
        try:
            tree = ast.parse(text)
        except SyntaxError as exc:
            return None, "%s does not parse: %s" % (rel, exc)
        return {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and FLAG.fullmatch(n.value)}, ""
    return set(FLAG.findall(text)), ""


def check_row_flags(ctx):
    """D14: every `--flag` a script-table row names is declared by the script the row is about, or by a file the same row also names (a row that says
    what the script runs: `check-installers.py` runs the installers, whose flags it lists)."""
    d14 = "D14 row-flags-exist"
    bad, seen = [], 0
    cache = {}
    for rel in FLAG_ROWS:
        for n, line in enumerate((ctx.read(rel) or "").splitlines(), 1):
            m = ROW_SCRIPT.match(line)
            if not m:
                continue
            flags = FLAG.findall(line)
            if not flags:
                continue
            files = [m.group(1)]
            for other in ROW_NAMED.findall(line):
                other = other if other.startswith("scripts/") or "/" in other else (other if other.startswith("install") else "scripts/" + other)
                if other not in files and os.path.isfile(os.path.join(ctx.root, *other.split("/"))):
                    files.append(other)
            declared = set()
            for f in files:
                if f not in cache:
                    cache[f] = declared_flags(ctx, f)
                got, why = cache[f]
                if got is None:
                    bad.append("%s:%d: %s" % (rel, n, why))
                else:
                    declared |= got
            for flag in flags:
                seen += 1
                if flag not in declared:
                    bad.append("%s:%d names %s for %s, which neither it nor the files the row names declare" % (rel, n, flag, m.group(1)))
    ctx.check("%s: every --flag a script-table row names is declared by its script" % d14, seen >= 5 and not bad,
              "\n".join(bad) or "found %d flags in script-table rows, fewer than 5: an empty scan is not a pass" % seen)


def run(ctx):
    names = docs(ctx)
    if not names and not os.path.isfile(os.path.join(ctx.root, "SKILL.md")):
        # The checker's selftest runs every plug-in once on a base copy that holds only the rails' files (no SKILL.md, no README, no
        # guide). That copy is not a skill tree, so there is nothing to judge: said out loud, and only when SKILL.md is absent too.
        ctx.check("D5 doc-links-resolve: not a skill tree (no SKILL.md, no README, no guide): nothing to judge", True)
        return
    check_script_count(ctx)
    check_install_facts(ctx)
    check_doc_paths(ctx)
    check_install_lines(ctx)
    check_pin_equal(ctx)
    check_doc_subcommands(ctx)
    check_rule_count(ctx)
    check_stop_keys(ctx)
    check_gate_exit_codes(ctx)
    check_tables(ctx)
    check_preflight_remedy(ctx)
    check_row_flags(ctx)
    ctx.check("D5 doc-links-resolve: README*.md and guide/*.md were found", len(names) >= 6, "found %d documents: %s" % (len(names), ", ".join(names)))
    bad = broken_links(ctx, names)
    ctx.check("D5 doc-links-resolve: every relative link in README*.md and guide/*.md reaches a file and a heading", not bad, "\n".join(bad))


def _append(rel, text):
    def go(w):
        with open(os.path.join(w, *rel.split("/")), "a", encoding="utf-8") as fh:
            fh.write(text)
    return go


def _rename_heading(rel, old, new):
    def go(w):
        path = os.path.join(w, *rel.split("/"))
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text.replace(old, new, 1))
    return go


def _replace(rel, old, new):
    def go(w):
        path = os.path.join(w, *rel.split("/"))
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        assert old in text, (rel, old)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text.replace(old, new, 1))
    return go


def _edit(rel, fn):
    def go(w):
        path = os.path.join(w, *rel.split("/"))
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(fn(text))
    return go


def _write_file(rel, text):
    def go(w):
        with open(os.path.join(w, *rel.split("/")), "w", encoding="utf-8") as fh:
            fh.write(text)
    return go


def _edit_all(rel, old, new):
    def go(w):
        path = os.path.join(w, *rel.split("/"))
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        assert old in text, (rel, old)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text.replace(old, new))
    return go


def _outside_link(w):
    """A link that climbs out of the copy and back into it by name: the target EXISTS, so only the climb test can refuse it."""
    _append("README.md", "\n[x](../%s/CLAUDE.md)\n" % os.path.basename(w))(w)


def parity_plants():
    d5, d3i = "D5 doc-links-resolve", "D3 install-facts"
    keep = "(must pass)"
    seeder_cmd = "uvx --from git+https://github.com/github/spec-kit@v1.4.1 specify init --here --force --non-interactive --integration claude --script sh --ignore-agent-tools"
    return [
        # R2F6: every way a document names a file.
        ("T-F2-R2F6: an image whose file does not exist", _append("README.md", "\n![x](guide/NOPE.png)\n"), True, d5),
        ("T-F2-R2F6: an <img src> whose file does not exist", _append("README.md", '\n<img src="guide/NOPE.png">\n'), True, d5),
        ("T-F2-R2F6: an unquoted href to a file that does not exist", _append("README.md", "\n<a href=guide/NOPE.md>x</a>\n"), True, d5),
        ("T-F2-R2F6: a single-quoted href to a file that does not exist", _append("README.md", "\n<a href='guide/NOPE.md'>x</a>\n"), True, d5),
        ("T-F2-R2F6: a link whose text wraps over two lines and whose file does not exist", _append("README.md", "\n[a link that\nwraps](guide/NOPE.md)\n"), True, d5),
        ("T-F2-R2F6: a badge (an image inside a link) whose link target does not exist", _append("README.md", "\n[![x](guide/HOW-IT-WORKS.md)](guide/NOPE.md)\n"), True, d5),
        ("T-F2-R2F6: an image and an <img> of files that exist, a wrapped link to a file that exists " + keep,
         _append("README.md", '\n![x](guide/HOW-IT-WORKS.md) <img src="guide/HOW-IT-WORKS.md"> [a link that\nwraps](guide/HOW-IT-WORKS.md)\n'), False, d5),
        ("T-F2-R2F6: an external image is not a file of the tree " + keep, _append("README.md", "\n![x](https://example.com/a.png) <img src=\"https://example.com/b.png\">\n"), False, d5),
        ("T-F2-R2F6: a link to a setext heading (underlined by ===) that exists " + keep, _append("README.md", "\nZz Setext\n==========\n\n[x](#zz-setext)\n"), False, d5),
        ("T-F2-R2F6: a link to a setext heading (underlined by ---) that exists " + keep, _append("README.md", "\nZz Sub\n-------\n\n[x](#zz-sub)\n"), False, d5),
        ("T-F2-R2F6: a link to a setext heading's anchor that is not its text", _append("README.md", "\nZz Setext\n==========\n\n[x](#zz-setext-wrong)\n"), True, d5),
        ("T-F2-R2F6: a list item above a rule is not a heading", _append("README.md", "\n- an item\n---\n\n[x](#--an-item)\n"), True, d5),
        # R2F7: pins.
        ("T-F2-R2F7: a README says `Spec Kit v1.3.0` in prose", _append("README.md", "\nBuilt for Spec Kit v1.3.0 and later.\n"), True, d3i),
        ("T-F2-R2F7: a README says `Spec Kit (v1.3.0)` in prose", _append("README.es.md", "\nConstruido para Spec Kit (v1.3.0).\n"), True, d3i),
        ("T-F2-R2F7: a README says `Spec Kit release 1.3.0` in prose", _append("README.pt-BR.md", "\nPara o Spec Kit release 1.3.0.\n"), True, d3i),
        ("T-F2-R2F7: a guide says `Spec Kit v1.3.0` in prose", _append("guide/HOW-IT-WORKS.md", "\nBuilt for Spec Kit v1.3.0.\n"), True, d3i),
        ("T-F2-R2F7: a guide says the seeder's pin in prose " + keep, _append("guide/HOW-IT-WORKS.md", "\nBuilt for Spec Kit v1.4.1.\n"), False, d3i),
        ("T-F2-R2F7: a README states the version of THIS skill in parentheses elsewhere " + keep, _append("README.md", "\nThis skill (v3.51.0) is what the table describes.\n"), False, d3i),
        ("T-F2-R2F7: a second pin in parentheses next to the right one (all, not any)", _replace("README.md", "(v1.4.1)", "(v1.4.1) and (v1.4.0)"), True, d3i),
        ("T-F2-R2F7: a second pin in parentheses far from the install command is not the pin sentence " + keep,
         _append("README.md", "\n(v1.4.1)\n"), False, d3i),
        ("T-F2-R2F5: a README carries a second install line (the same command)", _append("README.md", "\n" + seeder_cmd + "\n"), True, d3i),
        ("T-F2-R2F5: a guide quotes the right pin and different flags in its install line", _append("guide/HOW-IT-WORKS.md", "\nuvx --from git+https://github.com/github/spec-kit@v1.4.1 specify init --here\n"), True, d3i),
        ("T-F2-R2F5: a guide quotes the seeder's own install line " + keep, _append("guide/HOW-IT-WORKS.md", "\n" + seeder_cmd + "\n"), False, d3i),
        # R2F5: the fence, the link forms, the anchors.
        ("T-F2-R2F5: a backtick fence closed by tildes is still open", _append("README.md", "\n```\n~~~\n[x](guide/HOW-IT-WORKS.md)\n"), True, d5),
        ("T-F2-R2F5: a fence `closed` by a line with trailing text is still open", _append("README.md", "\n```\n```js\n[x](guide/HOW-IT-WORKS.md)\n"), True, d5),
        ("T-F2-R2F5: a fence closed by a shorter run of backticks is still open", _append("README.md", "\n````\n```\n[x](guide/HOW-IT-WORKS.md)\n"), True, d5),
        ("T-F2-R2F5: a protocol-relative link is not a file of the tree " + keep, _append("README.md", "\n[x](//example.com/x)\n"), False, d5),
        ("T-F2-R2F5: an anchor into a file that is not markdown", _append("README.md", "\n[x](install.sh#spec-driven-roadmap-installer)\n"), True, d5),
        ("T-F2-R2F5: a bare `..` climbs out of the tree", _append("README.md", "\n[x](..)\n"), True, d5),
        ("T-F2-R2F5: a heading with an accent written as a combining mark and a link written the same way " + keep,
         _append("README.md", "\n## Cafe\u0301 au lait\n\n[x](#cafe\u0301-au-lait)\n"), False, d5),
        ("T-F2-R2F5: a link to that heading without the accent is another anchor", _append("README.md", "\n## Cafe\u0301 au lait\n\n[x](#cafe-au-lait)\n"), True, d5),
    ]


def d467_plants():
    d4, d6, d7 = "D4 doc-paths-exist", "D6 installers-point-to-preflight", "D7 pin-equal"
    keep = "(must pass)"
    flag = '--script sh --ignore-agent-tools"'
    return [
        ("T-PD-4: decompose-phase cites a seed reference that is gone", _append("references/decompose-phase.md", "\nsee references/zz-gone-seed.md Step 6\n"), True, d4),
        ("D4: CLAUDE.md names a script that does not exist", _append("CLAUDE.md", "\nrun scripts/zz-nope.py first\n"), True, d4),
        ("D4: a README names a reference that does not exist", _append("README.es.md", "\nlea references/zz-nope.md\n"), True, d4),
        ("D4: a guide names a script that does not exist", _append("guide/HOW-IT-WORKS.pt-BR.md", "\nscripts/zz-nope.sh\n"), True, d4),
        ("D4: a placeholder path and real ones " + keep, _append("README.md", "\nscripts/<name>.py and references/seed-phase.md and scripts/speckit-seed.py\n"), False, d4),
        ("T-PD-6: the English guide shows an install command whose pin differs from the seeder's",
         _append("guide/HOW-IT-WORKS.md", "\nuvx --from git+https://github.com/github/spec-kit@v1.3.0 specify init --here --force --non-interactive --integration claude --script sh --ignore-agent-tools\n"), True, d6),
        ("T-PD-7: a translated README has no Prerequisite block", _replace("README.pt-BR.md", "## Pr\u00e9-requisito", "## Zz"), True, d6),
        ("T-F5: install.sh prints an install command again", _append("install.sh", "\necho 'uvx --from git+https://github.com/github/spec-kit specify init --here'\n"), True, d6),
        ("T-F5: install.ps1 prints an install command again", _append("install.ps1", "\nWrite-Host 'uvx --from git+https://github.com/github/spec-kit specify init --here'\n"), True, d6),
        ("T-F5: install.sh gains a version check of Spec Kit", _append("install.sh", "\nspecify --version\n"), True, d6),
        ("T-F5: install.sh gets its install-command variable back", _append("install.sh", '\nSPECKIT_INSTALL_COMMAND="x"\n'), True, d6),
        ("T-F5: install.ps1 gets its install-command variable back", _append("install.ps1", '\n$installCommand = "x"\n'), True, d6),
        ("T-F5: install.sh points to a seeder subcommand that does not exist", _replace("install.sh", "preflight --root ${PROJECT_Q}", "probe --root ${PROJECT_Q}"), True, d6),
        ("T-F5: install.ps1 points to a seeder subcommand that does not exist", _replace("install.ps1", '" preflight --root "', '" probe --root "'), True, d6),
        ("T-F5: install.sh no longer points to the preflight at all", _replace("install.sh", "preflight --root ${PROJECT_Q}", "--root ${PROJECT_Q}"), True, d6),
        ("T-F5: the seeder loses its preflight subcommand, so the installers' pointer is dead", _replace(SEEDER, 'add_parser("preflight"', 'add_parser("probe"'), True, d6),
        ("T-F5: install.sh keeps the pointer and its comment says the pin is read from nowhere (must pass)", _append("install.sh", "\n# the seeder is the one source of the pin\n"), False, d7),
        ("T-F5: install.sh carries a pin in a comment", _append("install.sh", "\n# built for spec-kit@v1.4.1\n"), True, d7),
        ("T-F5: install.ps1 carries a bare release number", _append("install.ps1", "\n# release v1.4.1 of it\n"), True, d7),
        ("T-F5: install.sh reads the seeder's pin again", _append("install.sh", "\nPIN=$(sed -n 's/^SPECKIT_PIN = //p' scripts/speckit-seed.py)\n"), True, d7),
        ("T-F5: install.ps1 reads the seeder's pin again", _append("install.ps1", "\n$pin = (Select-String 'SPECKIT_PIN' $seeder)\n"), True, d7),
        ("T-F5: install.sh is empty (an unreadable installer is not a clean one)", _write_file("install.sh", ""), True, "carries no install command"),
        ("T-F5: install.ps1 is empty and carries no pin only because it carries nothing", _write_file("install.ps1", ""), True, "carries no pin and does not read one"),
        ("T-F5: install.sh names a Spec Kit ref that is not a version", _append("install.sh", "\n# see spec-kit@main\n"), True, "carries no pin and does not read one"),
        ("T-F5: install.sh runs uvx and nothing else of an install command", _append("install.sh", "\nuvx run something\n"), True, "carries no install command"),
        ("T-F5: install.ps1 runs specify init and nothing else of an install command", _append("install.ps1", "\n& specify init .\n"), True, "carries no install command"),
        ("T-F5: install.sh also points to a second seeder subcommand that does not exist", _append("install.sh", "\n# python3 scripts/speckit-seed.py zzbogus --root x\n"), True, "points to a seeder subcommand that exists"),
        ("T-F5: the seeder has no preflight (only the seeder check says so)", _replace(SEEDER, 'add_parser("preflight"', 'add_parser("probe"'), True, "have `preflight`"),
        ("T-F5: a README's Prerequisite carries another flag than the seeder's command", _replace("README.es.md", "--script sh", "--script ps"), True, "carrying the seeder's command"),

        ("T-F5: a version number of this skill in an installer is not a pin (must pass)", _append("install.sh", "\n# python 3.11 or later; skill 4.0.0\n"), False, d7),
        ("T-PD-19: the seeder's pin is not a string the check can read", _replace(SEEDER, 'SPECKIT_PIN = "v1.4.1"', "SPECKIT_PIN = 141"), True, d7),
        ("D7: a README names no pin", _replace("README.es.md", "spec-kit@v1.4.1", "spec-kit@"), True, d7),
        ("D4 D6 D7: the tree as it is " + keep, lambda w: None, False, d7),
    ]


def d8_13_plants():
    d8, d9, d10, d11, d12, d13, d14 = ("D8 doc-subcommands", "D9 rules-count", "D10 stop-keys-count", "D11 gate-exit-codes", "D12 tables-contiguous", "D13 preflight-remedy", "D14 row-flags-exist")
    keep = "(must pass)"
    cyc = "references/speckit-cycle.md"
    return [
        ("T-F3: a README writes a seeder subcommand the seeder does not have", _append("README.md", "\n`python3 scripts/speckit-seed.py zzbogus --root .`\n"), True, d8),
        ("T-F3: a guide writes a gate subcommand the gate does not have, at the end of a line", _append("guide/HOW-IT-WORKS.es.md", "\nrun speckit-gate.py verify\n"), True, d8),
        ("T-F3: CLAUDE.md writes a gate subcommand in backticks", _append("CLAUDE.md", "\nrun `speckit-gate.py zzbogus`, then\n"), True, d8),
        ("T-F3: a reference writes a seeder subcommand that is the gate's", _append("references/index-phase.md", "\n`python3 scripts/speckit-seed.py check F --root .`\n"), True, d8),
        ("T-F3: a sentence about the gate that is not a command " + keep, _append("README.md", "\nspeckit-gate.py is read-only and speckit-seed.py reads the roadmap.\n"), False, d8),
        ("T-F3: a real subcommand of each script, with flags and placeholders " + keep, _append("README.md", "\nspeckit-seed.py pointer <F> --root .\nspeckit-gate.py corpus DIR\n"), False, d8),
        ("T-F3: the seeder loses the subcommand the documents write", _replace(SEEDER, 'add_parser("constitution"', 'add_parser("charter"'), True, d8),
        ("T-F3: the gate's loop of subcommands loses `status`", _replace("scripts/speckit-gate.py", '("check", "status", "hash")', '("check", "hash")'), True, d8),
        ("T-F3: the seeder is no longer parseable", _append(SEEDER, "\ndef (:\n"), True, d8),
        ("T-F3: CONTRIBUTING.md states 12 rules where SKILL.md numbers 13", _replace("CONTRIBUTING.md", "the 13 non-negotiable rules", "the 12 non-negotiable rules"), True, d9),
        ("T-F3: CLAUDE.md states 14 rules", _replace("CLAUDE.md", "the 13 non-negotiable rules", "the 14 non-negotiable rules"), True, d9),
        ("T-F3: CLAUDE.md states the count in words, wrongly", _replace("CLAUDE.md", "the 13 non-negotiable rules", "the twelve non-negotiable rules"), True, d9),
        ("T-F3: CLAUDE.md states the count twice, once rightly and once wrongly (all, not any)", _append("CLAUDE.md", "\nthe 12 non-negotiable rules, as the 13 non-negotiable rules.\n"), True, d9),
        ("T-F3: CONTRIBUTING.md states the count in words, rightly " + keep, _replace("CONTRIBUTING.md", "the 13 non-negotiable rules", "the thirteen non-negotiable rules"), False, d9),
        ("T-F3: CLAUDE.md no longer states a count", _replace("CLAUDE.md", "the 13 non-negotiable rules", "the non-negotiable rules"), True, d9),
        ("T-F3: SKILL.md numbers a 14th rule and the documents say 13", _replace("SKILL.md", "## Where this writes", "14. **A new rule.** Text.\n\n## Where this writes"), True, d9),
        ("T-F3: the CHANGELOG says seven stop keys", _replace("CHANGELOG.md", "the eight stop keys", "the seven stop keys"), True, d10),
        ("T-F3: the CHANGELOG says ten stop keys", _replace("CHANGELOG.md", "the eight stop keys", "the 10 stop keys"), True, d10),
        ("T-F3: the cycle's stops line loses a key", _replace(cyc, "specify-markers,specify-checklist,", "specify-markers,"), True, d10),
        ("T-F3: the cycle's stops line gains a key", _replace(cyc, ",constitution-command -->", ",constitution-command,zz-new -->"), True, d10),
        ("T-F3: the CHANGELOG no longer states a count of stop keys", _replace("CHANGELOG.md", "the eight stop keys", "the stop keys"), True, d10),
        ("T-F3: CLAUDE.md's gate row says exit 3 for not done", _replace("CLAUDE.md", "exit 0 done, 1 not done", "exit 0 done, 3 not done"), True, d11),
        ("T-F3: CLAUDE.md's gate row loses the exit codes", _replace("CLAUDE.md", "exit 0 done, 1 not done (every reason listed), 2 could not gate", "exit codes as the kernel"), True, d11),
        ("T-F3: the gate's own description changes a code", _replace("scripts/speckit-gate.py", "Exit 0 done, 1 not done, 2 could not gate.", "Exit 0 done, 1 not done, 3 could not gate."), True, d11),
        ("T-F3: the gate's description swaps the words of two codes", _replace("scripts/speckit-gate.py", "Exit 0 done, 1 not done, 2 could not gate.", "Exit 0 not done, 1 done, 2 could not gate."), True, "is the kernel's convention"),
        ("T-F3: the kernel's refused code changes", _replace("scripts/sdrlib.py", "EXIT_REFUSED = 1", "EXIT_REFUSED = 4"), True, d11),
        ("T-F3: CLAUDE.md's gate row is duplicated", _append("CLAUDE.md", "\n| `scripts/speckit-gate.py` | exit 0 done, 1 not done, 2 could not gate |\n"), True, d11),
        ("T-F3: a blank line cuts the script table of CLAUDE.md", _replace("CLAUDE.md", "| `scripts/clauses/check-clauses.py`", "\n| `scripts/clauses/check-clauses.py`"), True, d12),
        ("T-F3: a blank line cuts a table of a guide", _replace("guide/HOW-IT-WORKS.md", "\n| `docs/roadmap-history.md`", "\n\n| `docs/roadmap-history.md`"), True, d12),
        ("T-F3: a blank line cuts a table of CONTRIBUTING.md", _replace("CONTRIBUTING.md", "| `SKILL.md` |", "\n| `SKILL.md` |"), True, d12),
        ("T-F3: two tables, each with its own header and separator, one blank line apart " + keep,
         _append("README.md", "\n| a | b |\n|---|---|\n| 1 | 2 |\n\n| c | d |\n|---|---|\n| 3 | 4 |\n"), False, d12),
        ("T-F3: a table row inside a fence is not a table " + keep, _append("README.md", "\n" + "`" * 3 + "\n| a | b |\n\n| c | d |\n| e | f |\n" + "`" * 3 + "\n"), False, d12),
        ("T-F3: the English README names the refusal and not the remedy", _replace("README.md", REMEDY_FIX, "python3 .claude/skills/spec-driven-roadmap/scripts/speckit-seed.py preflight --root ."), True, d13),
        ("T-F3: the Spanish README loses the `git rm --cached` command", _replace("README.es.md", "`" + REMEDY_RM + "`", "`git rm .specify/feature.json`"), True, d13),
        ("T-F3: the Portuguese README has no sentence about the refusal", _replace("README.pt-BR.md", "`feature-json-tracked`", "esse erro"), True, d13),
        ("T-F3: the seeder no longer has the refusal the READMEs explain", _edit_all(SEEDER, '"feature-json-tracked"', '"pointer-tracked"'), True, d13),
        ("T-F3: the seeder no longer has the flag the READMEs give", _edit_all(SEEDER, '"--fix-gitignore"', '"--fix-ignore"'), True, d13),
        ("T-F3: the tree as it is " + keep, lambda w: None, False, d13),
        ("T-F4: a row of the script table names a flag its script does not have", _replace("CLAUDE.md", "The only writer of `## Status`;", "The only writer of `## Status` (`--zz-no-such-flag`);"), True, d14),
        ("T-F4: a flag the row names (--timing) is renamed in the script", _edit_all("scripts/check-consistency.py", '"--timing"', '"--times"'), True, d14),
        ("T-F4: a flag of a maintainer plug-in row (`--full`) is gone from its script", _edit_all("scripts/fixtures/pipeline/plants.py", '"--full"', '"--everything"'), True, d14),
        ("T-F4: a row names a flag in a README table", _append("README.md", "\n| `scripts/status-block.py` | writes it with `--zzbogus` |\n"), True, d14),
        ("T-F4: a row of CONTRIBUTING.md names a flag its script does not have", _append("CONTRIBUTING.md", "\n| `scripts/feature-brief.py` | prints it with `--zzbogus` |\n"), True, d14),
        ("T-F4: a row names a flag of the installers it runs (the row names install.sh) " + keep, _append("CLAUDE.md", "\n| `scripts/check-roadmap.py` | runs `install.sh` with `--check` |\n"), False, d14),
        ("T-F4: a row names a real flag of its script " + keep, _append("CLAUDE.md", "\n| `scripts/status-block.py` | takes `--body` and `--note` |\n"), False, d14),
        ("T-F4: the script a row is about is gone", lambda w: os.remove(os.path.join(w, "scripts", "check-roadmap.py")), True, d14),
        ("T-F4: the script a row is about does not parse", _append("scripts/check-roadmap.py", "\ndef (:\n"), True, d14),
        ("T-F4: no row of any document names a flag any more (an empty scan is not a pass)",
         _edit("CLAUDE.md", lambda t: "\n".join(re.sub(r"--[a-z][a-z-]*", "", ln) if ln.startswith("| `scripts/") else ln for ln in t.split("\n"))), True, d14),
        ("T-F4: a row names a real hyphenated flag of its script " + keep, _append("CLAUDE.md", "\n| `scripts/speckit-seed.py` | uses `--fix-gitignore` |\n"), False, d14),
        ("T-F4: a prose line (not a row) naming a bogus flag is not read " + keep, _append("CLAUDE.md", "\nthe script `scripts/status-block.py` takes --zzbogus in no version\n"), False, d14),
    ]


def plants(ctx):
    d5 = "D5 doc-links-resolve"
    d3 = "D3 readme-script-count"
    d3i = "D3 install-facts"
    keep = "(must pass)"
    base = [
        ("T-PD-2: a translated README says 11 helper scripts while REQUIRED_SCRIPTS has another number", _replace("README.pt-BR.md", "21 scripts auxiliares", "11 scripts auxiliares"), True, d3),
        ("the count is a word again", _replace("README.md", "plus 21 Python 3", "plus twenty-one Python 3"), True, d3),
        ("a script is added to REQUIRED_SCRIPTS and no README changes", _replace("install.sh", "REQUIRED_SCRIPTS=(", "REQUIRED_SCRIPTS=(zz-new.py "), True, d3),
        ("the sentence is gone from one README", _replace("README.es.md", "scripts auxiliares en Python 3", "scripts"), True, d3),
        ("T-A-RF3: the README's install command carries another pin than the seeder's", _replace("README.md", "spec-kit@v1.4.1", "spec-kit@v1.4.0"), True, d3i),
        ("T-A-RF3: the README's `(vX.Y.Z)` sentence states another pin", _replace("README.md", "(v1.4.1)", "(v1.4.0)"), True, d3i),
        ("T-A-RF3: the pt-BR README's install flags differ from the seeder's", _replace("README.pt-BR.md", "--script sh", "--script ps"), True, d3i),
        ("T-A-RF3: the es README has no install command", _replace("README.es.md", "uvx --from git+", "uvx from git+"), True, d3i),
        ("T-A-RF3: the seeder's pin moves and the READMEs do not", _replace(SEEDER, 'SPECKIT_PIN = "v1.4.1"', 'SPECKIT_PIN = "v1.4.2"'), True, d3i),
        ("T-A-RF3: the seeder's constants cannot be read", _replace(SEEDER, 'SPECKIT_PIN = "v1.4.1"', "SPECKIT_PIN = 141"), True, d3i),
        ("T-A-RF3: a guide quotes the install command with the old pin", _append("guide/HOW-IT-WORKS.md", "\nuvx --from git+https://github.com/github/spec-kit@v1.3.0 specify init --here\n"), True, d3i),
        ("T-A-RF3: a README quotes another pin in its prose", _append("README.md", "\nsee spec-kit@v1.3.0 for the old one\n"), True, d3i),
        ("T-A-RF3: a README no longer states the pin in parentheses", _replace("README.md", "(v1.4.1)", "(the pinned release)"), True, d3i),
        ("T-A-RF4: a new guide file with a fence that is never closed and a link below it (nothing links into it)",
         lambda w: open(os.path.join(w, "guide", "ZZ-NEW.md"), "w", encoding="utf-8").write("# Zz\n\n```\n\n[x](NOPE.md)\n"), True, d5),
        ("T-A-RF3: a guide quotes a pin of its own in an install line", _append("guide/HOW-IT-WORKS.es.md", "\nsee spec-kit@v0.9.0 for the install\n"), True, d3i),
        ("T-PD-5: a guide links a README heading that was renamed", _append("guide/HOW-IT-WORKS.md", "\n[x](../README.md#prerequisite-old)\n"), True, d5),
        ("T-PD-20: a translated README links a guide anchor that does not exist", _append("README.pt-BR.md", "\n[x](guide/HOW-IT-WORKS.pt-BR.md#anchor-that-does-not-exist)\n"), True, d5),
        ("a link to a file that does not exist", _append("README.es.md", "\n[x](guide/NOPE.md)\n"), True, d5),
        ("a link that climbs out of the tree", _append("README.md", "\n[x](../../outside.md)\n"), True, d5),
        ("T-A-RF4: a link to a file that EXISTS outside the tree (the climb test alone refuses it)", _outside_link, True, d5),
        ("the heading a link points at is renamed", _rename_heading("README.md", "### Windows (PowerShell)", "### Windows"), True, d5),
        ("T-A-RF4: a README is the only document left in the scan (fewer than six found)", lambda w: os.remove(os.path.join(w, "guide", "HOW-IT-WORKS.es.md")), True, "README*.md and guide/*.md were found"),
        ("T-A-RF4: a repeated heading's second copy is `-1` and a link to `-2` is refused", _append("README.md", "\n## Zz dup\n\n## Zz dup\n\n[x](#zz-dup-2)\n"), True, d5),
        ("T-A-RF4: a repeated heading's second copy is reachable as `-1` " + keep, _append("README.md", "\n## Zz dup\n\n## Zz dup\n\n[x](#zz-dup) [y](#zz-dup-1)\n"), False, d5),
        ("T-A-RF4: a reference-style definition points at a file that does not exist", _append("README.md", "\n[ref]: guide/NOPE.md\n"), True, d5),
        ("T-A-RF4: an HTML href points at a file that does not exist", _append("README.md", '\n<a href="guide/NOPE.md">x</a>\n'), True, d5),
        ("T-A-RF4: an angle-bracket link to a file that does not exist", _append("README.md", "\n[x](<guide/NOPE.md>)\n"), True, d5),
        ("T-A-RF4: a link with a query to a file that does not exist", _append("README.md", "\n[x](guide/NOPE.md?plain=1)\n"), True, d5),
        ("T-A-RF4: a link after a fence that is never closed is not blanked in silence", _append("README.md", "\n```\n\n[x](guide/NOPE.md)\n"), True, d5),
        ("T-A-RF4: a tilde fence that is never closed fails too", _append("README.md", "\n~~~\n\n[x](guide/NOPE.md)\n"), True, d5),
        ("T-A-RF4: a broken link inside a tilde fence, a backtick fence and an inline code span " + keep,
         _append("README.md", "\n~~~\n[x](guide/NOPE.md)\n~~~\n\n````\n```\n[x](guide/NOPE.md)\n````\n\nthe form `[x](guide/NOPE.md)` is only an example\n"), False, d5),
        ("T-A-RF4: a link to an existing file written with a query, angle brackets and percent-encoding " + keep,
         _append("README.md", "\n[a](guide/HOW-IT-WORKS.md?plain=1) [b](<guide/HOW-IT-WORKS.md>) [c](guide/HOW-IT-WORKS%2Emd) [d](#Windows-PowerShell)\n[ref]: guide/HOW-IT-WORKS.md\n"), False, d5),
        ("T-A-RF4: an anchor into a file (not a document of the scan) whose fence is never closed is refused",
         lambda w: (_append("references/scope-phase.md", "\n```\n")(w), _append("README.md", "\n[x](references/scope-phase.md#contents)\n")(w)), True, d5),
        ("T-A-RF4: a line that opens and closes backticks inline is not a fence " + keep,
         _append("README.md", "\n```inline``` and the text goes on\n\n[x](#windows-powershell)\n"), False, d5),
        ("a link to a heading that exists, to a directory and an external one " + keep,
         _append("README.md", "\n[a](#windows-powershell) [b](benchmark/) [c](https://example.com/x#y)\n"), False, d5),
    ]
    old_flag = ctx.vocab_plant("T-F4: the removed flag of the status-block row comes back with its old words",
                               lambda v: _replace("CLAUDE.md", "The only writer of `## Status`;", "The only writer of `## Status` and of the seed's `## Handoff` (`%s`);" % v.name("oldFlag")),
                               True, "D14 row-flags-exist")
    return base + parity_plants() + d467_plants() + d8_13_plants() + [old_flag]
