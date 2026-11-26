# Layer: maintainer
"""No shipped script hard-codes the folder the skill is installed in, and prose names it only where an exception is written down.

The skill is installed in a folder the installer chooses (project or home, a plugins directory, a checkout), and every script finds its
siblings from its own path. A script that spells the default folder works on the maintainer's machine and nowhere else, and nothing
compared the scripts with that rule. The scope is read from disk: the scripts are the ones install.sh's REQUIRED_SCRIPTS lists (a list
that cannot be read, an empty one, or a listed script that cannot be read is a FAILED check: an empty scope is never a pass), the prose is
SKILL.md and every references/*.md.

Two strings are looked for, `skills/spec-driven-roadmap` and `.agents/skills`. Spec Kit's own folders (`.claude/skills/speckit-...`) are
another string and are not this guard's business. In a script any hit fails. In prose a hit passes only when it lies inside the phrase of
one row of EXCEPTIONS (file, an exact phrase of the line, why the mention is legitimate): the key is the phrase, never a line number. A
mention outside every phrase fails, and so does a row whose phrase is no longer in its file exactly once (a stale exception, or one phrase
excusing two mentions).
"""

import os
import re

COPY = ("install.sh", "scripts", "SKILL.md", "references")

NAME = "shipped paths"
PATTERNS = (re.compile(r"skills/spec-driven-roadmap"), re.compile(r"\.agents/skills"))
SCRIPT_NAME = re.compile(r"[\w.-]+\.(?:py|js)\Z")
# (file, an exact phrase of the line that holds the mention, why the mention is legitimate)
EXCEPTIONS = (
    ("SKILL.md", "`.claude/skills/spec-driven-roadmap/`, project or home → **the installer's `--check` is the check**",
     "it tells the agent how to recognise an installer-made copy from the path SKILL.md resolved from, to say where the latest version is checked"),
    ("references/scope-phase.md", "under `.claude/skills/spec-driven-roadmap/`, project or home → re-running the",
     "the same recognition, in the phase that announces the version: the folder is compared with a resolved path, never used to find a file"),
    ("references/seed-phase.md", "relative to the project root when it sits inside it (`.claude/skills/spec-driven-roadmap`), absolute otherwise",
     "an example of the value the placeholder takes, in the table that says the placeholder is resolved from where the skill is installed"),
    ("references/upgrade-project.md", "(`.claude/skills/spec-driven-roadmap`), whose files are now the new version.",
     "it names where a reinstall puts the project's copy, after the installer has run: a statement about the installer's default, not a lookup"),
)


def required_scripts(sh):
    """(names, problem): the names of install.sh's REQUIRED_SCRIPTS=( ... ), in order. A `\\`-newline is joined, a comment is dropped, the list
    may span lines. No list, an unclosed one, an empty one or a word that is not a script name is a problem and no names."""
    lines = re.sub(r"\\\n[ \t]*", " ", sh or "").splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"\s*REQUIRED_SCRIPTS=\((.*)", line)
        if not m:
            continue
        body, closed = [], False
        for seg in [m.group(1)] + lines[i + 1:]:
            seg = re.sub(r"(^|\s)#.*$", "", seg)
            if ")" in seg:
                body.append(seg.split(")")[0])
                closed = True
                break
            body.append(seg)
        if not closed:
            return [], "REQUIRED_SCRIPTS=( is never closed in install.sh"
        names = " ".join(body).split()
        odd = [n for n in names if not SCRIPT_NAME.match(n)]
        if odd:
            return [], "REQUIRED_SCRIPTS holds a word that is not a script name: %s" % ", ".join(odd[:4])
        if not names:
            return [], "REQUIRED_SCRIPTS is empty in install.sh"
        return names, ""
    return [], "no REQUIRED_SCRIPTS=( line in install.sh"


def _text(root, rel):
    """(text, problem) of one file, read as UTF-8."""
    try:
        with open(os.path.join(root, *rel.split("/")), encoding="utf-8") as fh:
            return fh.read(), ""
    except (OSError, UnicodeDecodeError) as exc:
        return None, "%s cannot be read (%s)" % (rel, type(exc).__name__)


def _hits(text):
    """[(line number, start, end, line)] of every match of either pattern."""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        for pat in PATTERNS:
            out += [(n, m.start(), m.end(), line) for m in pat.finditer(line)]
    return sorted(out)


def _excused(rel, line, start, end):
    """True when the hit lies inside an occurrence, in its own line, of the phrase of one of the file's exceptions."""
    for file, phrase, _why in EXCEPTIONS:
        if file != rel:
            continue
        at = line.find(phrase)
        while at >= 0:
            if at <= start and end <= at + len(phrase):
                return True
            at = line.find(phrase, at + 1)
    return False


def run(ctx):
    names, problem = required_scripts(ctx.read("install.sh"))
    ctx.check("%s: REQUIRED_SCRIPTS is readable in install.sh and lists scripts (%d listed)" % (NAME, len(names)), not problem, problem)
    bad, scanned = [], 0
    for scr in names:
        text, why = _text(ctx.root, "scripts/" + scr)
        if text is None:
            bad.append("scripts/" + why)
            continue
        scanned += 1
        bad += ["scripts/%s:%d: %s" % (scr, n, line[start:end]) for n, start, end, line in _hits(text)]
    ctx.check("%s: no shipped script names the folder the skill is installed in (%d scripts scanned)" % (NAME, scanned),
              bool(names) and scanned == len(names) and not bad,
              "\n".join(bad[:12]) or "no shipped script was scanned: an empty scope is never a pass")

    if not os.path.isfile(os.path.join(ctx.root, "SKILL.md")):
        # The checker's selftest runs every plug-in once on a base copy that holds only the rails' files: not a skill tree, so there is no prose to judge.
        ctx.check("%s: not a skill tree (no SKILL.md): the prose is not judged here, the scripts were" % NAME, True)
        return
    refs_dir = os.path.join(ctx.root, "references")
    prose = ["SKILL.md"] + ["references/" + f for f in (sorted(os.listdir(refs_dir)) if os.path.isdir(refs_dir) else []) if f.endswith(".md")]
    texts, loose = {}, []
    for rel in prose:
        text, why = _text(ctx.root, rel)
        if text is None:
            loose.append(why)
            continue
        texts[rel] = text
        loose += ["%s:%d: `%s` is in no written exception: %s" % (rel, n, line[start:end], line.strip()[:120])
                  for n, start, end, line in _hits(text) if not _excused(rel, line, start, end)]
    ctx.check("%s: every mention of the install folder in SKILL.md and references/ is a written exception (%d prose files scanned)" % (NAME, len(texts)),
              len(prose) > 1 and len(texts) == len(prose) and not loose,
              "\n".join(loose[:12]) or "SKILL.md and no references/*.md: an empty scope is never a pass")
    stale = []
    for file, phrase, why in EXCEPTIONS:
        count = (texts.get(file) or "").count(phrase)
        if not any(p.search(phrase) for p in PATTERNS) or not why.strip():
            stale.append("the exception for %s holds no mention or gives no reason: %r" % (file, phrase))
        elif count != 1:
            stale.append("the exception for %s is in its file %d times, not once (a stale exception, or one phrase excusing two mentions): %r" % (file, count, phrase))
    ctx.check("%s: every written exception is still one line of its file (%d exceptions)" % (NAME, len(EXCEPTIONS)), not stale, "\n".join(stale))


def _append(rel, text):
    def go(w):
        with open(os.path.join(w, *rel.split("/")), "a", encoding="utf-8") as fh:
            fh.write(text)
    return go


def _sub(rel, old, new):
    def go(w):
        path = os.path.join(w, *rel.split("/"))
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        assert old in text, old
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text.replace(old, new, 1))
    return go


def _remove(rel):
    def go(w):
        os.remove(os.path.join(w, *rel.split("/")))
    return go


def plants(ctx):
    folder = ".claude/" + "skills/spec-driven-roadmap"
    agents = ".agents" + "/skills"
    seed_phrase, upgrade_phrase = EXCEPTIONS[2][1], EXCEPTIONS[3][1]
    return [
        ("the install folder written in a shipped python script", _append("scripts/status-block.py", "\nSKILL_HOME = '%s/scripts'\n" % folder), True, "no shipped script"),
        ("the install folder written in a comment of a shipped js script", _append("scripts/roadmap-pipeline.js", "\n// see ~/%s/references\n" % folder), True, "no shipped script"),
        ("the agents folder written in a shipped script", _append("scripts/write-agents.py", "\nOTHER = '%s/spec-driven-roadmap'\n" % agents), True, "no shipped script"),
        ("a shipped script that is listed and is not on disk", _remove("scripts/bench-gate.py"), True, "no shipped script"),
        ("a fifth mention added to a reference", _append("references/upgrade-notes.md", "\nRun `python3 %s/scripts/check-roadmap.py`.\n" % folder), True, "is a written exception"),
        ("a mention of the agents folder added to SKILL.md", _append("SKILL.md", "\nAlso look in `%s`.\n" % agents), True, "is a written exception"),
        ("a second mention on the line of an exception, outside its phrase", _sub("references/upgrade-project.md", upgrade_phrase, upgrade_phrase + " Or `~/%s`." % folder), True, "is a written exception"),
        ("REQUIRED_SCRIPTS renamed (the list cannot be read)", _sub("install.sh", "REQUIRED_SCRIPTS=(", "REQUIRED_SCRIPTZ=("), True, "REQUIRED_SCRIPTS is readable"),
        ("REQUIRED_SCRIPTS emptied", _sub("install.sh", "REQUIRED_SCRIPTS=(", "REQUIRED_SCRIPTS=() # ("), True, "REQUIRED_SCRIPTS is readable"),
        ("REQUIRED_SCRIPTS emptied: no script scanned is not a pass", _sub("install.sh", "REQUIRED_SCRIPTS=(", "REQUIRED_SCRIPTS=() # ("), True, "no shipped script"),
        ("an exception's phrase removed from its file (a stale exception)", _sub("references/upgrade-project.md", upgrade_phrase, "(its own folder), whose files are now the new version."), True, "every written exception"),
        ("an excepted line copied a second time into its file", _append("references/seed-phase.md", "\n" + seed_phrase + "\n"), True, "every written exception"),
        ("Spec Kit's own skill folder in a shipped script is not this guard's business (must pass)",
         _append("scripts/speckit-seed.py", "\n# .claude/skills/speckit-plan is Spec Kit's\n"), False, NAME),
        ("a new reference with no mention is accepted (must pass)", _append("references/zz-new.md", "# nothing\n"), False, NAME),
    ]
