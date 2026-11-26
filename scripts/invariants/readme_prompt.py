# Layer: maintainer
"""The option-A prompt of the three READMEs is the one `references/handover-prompt.md` emits.

The prompt is pasted by a person who reads only the README, so a README that shows another text hands them another behaviour.
This plug-in finds the ONE option-A block of the handover reference (the fenced block whose first line starts
``Build the feature `<target>` with GitHub Spec Kit.``; zero or two such blocks is a failed check), applies the mapping a README
uses for its placeholders, and requires the block that follows the line beginning `- **A ` in each README to be equal to it after
whitespace normalisation. A README with no block is a FAILED check, never a skip; the three blocks are therefore equal to each other.
"Exactly one" counts the OPENING SENTENCE wherever it stands (a second prompt in a `~~~` fence, a blockquote, a `<pre>`, behind a blank first
line, or in prose is a second prompt a person may paste), not only fenced blocks that begin with it, in the handover reference and in each README.
Line endings are normalised the same way for every file read here (a CRLF checkout of the handover reference and of a README judge alike).

Run alone: `python3 scripts/check-consistency.py --only readme_prompt`, or `python3 scripts/invariants/readme_prompt.py [--root R]`.
"""

import os
import re
import sys

COPY = ("SKILL.md", "README.md", "README.es.md", "README.pt-BR.md", "references/handover-prompt.md",
        "guide/HOW-IT-WORKS.md", "guide/HOW-IT-WORKS.es.md", "guide/HOW-IT-WORKS.pt-BR.md")

READMES = ("README.md", "README.es.md", "README.pt-BR.md")
GUIDES = ("guide/HOW-IT-WORKS.md", "guide/HOW-IT-WORKS.es.md", "guide/HOW-IT-WORKS.pt-BR.md")
HANDOVER = "references/handover-prompt.md"
START = "Build the feature `<target>` with GitHub Spec Kit."
MAPPING = (("<target>", "<name>"), ("<ROADMAP-SKILL-DIR>", ".claude/skills/spec-driven-roadmap"), ("<ROADMAP-PATH>", "docs/ROADMAP.md"),
           ("<STATUS-PATH>", "docs/ROADMAP.md"), ("<PROJECT-ROOT>", "."))
# The guides show the same prompt with their worked example (the feature `tt-create-task`) in place of the placeholder.
GUIDE_MAPPING = (("<target>", "tt-create-task"),) + MAPPING[1:]
GUIDE_ANCHOR = "**A \u2014 "
BLOCK_RE = re.compile(r"^```\n(%s.*?)^```" % re.escape(START), re.M | re.S)


def norm(text):
    return " ".join(text.split())


def read(root, rel):
    with open(os.path.join(root, rel), encoding="utf-8", newline="") as fh:
        return fh.read().replace("\r\n", "\n").replace("\r", "\n")


def sentence_count(text, start):
    """How many times the opening sentence stands in the text as a reader sees it (blockquote marks, line wraps and doubled spaces ignored)."""
    return norm(re.sub(r"(?m)^[ \t]*(?:>[ \t]*)+", "", text)).count(norm(start))


def source_blocks(root):
    """The option-A blocks of the handover reference (the list is empty when the file cannot be read)."""
    try:
        return BLOCK_RE.findall(read(root, HANDOVER))
    except (OSError, UnicodeDecodeError):
        return []


def mapped(block, mapping=MAPPING):
    for old, new in mapping:
        block = block.replace(old, new)
    return block


def readme_block(text, anchor="- **A "):
    """The lines inside the fenced block that follows the line beginning `- **A ` (a guide: `**A \u2014 `), or None when there is no such block."""
    state, out = 0, []
    for line in text.split("\n"):
        stripped = line.lstrip()
        if state == 0 and line.startswith(anchor):
            state = 1
        elif state == 1 and stripped.startswith("```"):
            state = 2
        elif state == 2:
            if stripped.startswith("```"):
                return "\n".join(out)
            out.append(line)
    return None


def guide_starts(text):
    """How many times a guide carries the option-A sentence (with the worked example's feature name)."""
    return sentence_count(text, START.replace("<target>", "tt-create-task"))


def readme_starts(text):
    """How many times a README carries the option-A sentence (as a README spells it: `<name>` for the feature), in any kind of block or in prose:
    a second prompt, appended anywhere, is one a reader may paste instead of the first."""
    return sentence_count(text, START.replace("<target>", "<name>"))


def reduced_tree(root):
    """True for the checker's own reduced copy (the selftest's clean-copy test holds scripts, references and a few docs, and no
    SKILL.md and no README): there is nothing to compare there. A tree with a SKILL.md or with any README is a skill repository
    and is judged in full, so deleting one README, or all of them, is a failure and never a skip."""
    return not os.path.exists(os.path.join(root, "SKILL.md")) and not any(os.path.exists(os.path.join(root, n)) for n in READMES)


def run(ctx):
    if reduced_tree(ctx.root):
        ctx.check("readme_prompt: not judged in a tree that is not a skill repository (no SKILL.md, no README)", True)
        return
    blocks = source_blocks(ctx.root)
    try:
        sentences = sentence_count(read(ctx.root, HANDOVER), START)
    except (OSError, UnicodeDecodeError):
        sentences = 0
    ctx.check("readme_prompt: references/handover-prompt.md carries exactly one option-A block", len(blocks) == 1 and sentences == 1,
              "found %d fenced blocks starting with the option-A sentence and the sentence %d times (a ~~~ fence, a quotation, a <pre> or a blank first line counts)" % (len(blocks), sentences))
    want = norm(mapped(blocks[0])) if len(blocks) == 1 else None
    shown = {}
    for name in READMES:
        try:
            body = read(ctx.root, name)
            shown[name] = readme_block(body)
            starts = readme_starts(body)
        except (OSError, UnicodeDecodeError) as exc:
            shown[name] = None
            ctx.check("readme_prompt: %s can be read" % name, False, "%s: %s" % (type(exc).__name__, exc))
            continue
        if shown[name] is None:
            ctx.check("readme_prompt: %s has an option-A block" % name, False, "no fenced block follows a line beginning `- **A `")
        else:
            ctx.check("readme_prompt: %s carries exactly one option-A block" % name, starts == 1, "%d fenced blocks open with the option-A sentence" % starts)
            ctx.check("readme_prompt: %s shows the option-A prompt the skill emits" % name, want is not None and norm(shown[name]) == want,
                      "the README block differs from references/handover-prompt.md after the mapping" if want else "there is no single source block to compare with")
    gwant = norm(mapped(blocks[0], GUIDE_MAPPING)) if len(blocks) == 1 else None
    gshown = []
    for name in GUIDES:
        try:
            body = read(ctx.root, name)
            block = readme_block(body, GUIDE_ANCHOR)
            starts = guide_starts(body)
        except (OSError, UnicodeDecodeError) as exc:
            ctx.check("readme_prompt: %s can be read" % name, False, "%s: %s" % (type(exc).__name__, exc))
            continue
        if block is None:
            ctx.check("readme_prompt: %s has an option-A block" % name, False, "no fenced block follows a line beginning `**A \u2014 `")
            continue
        gshown.append(norm(block))
        ctx.check("readme_prompt: %s carries exactly one option-A block" % name, starts == 1, "%d times the option-A sentence" % starts)
        ctx.check("readme_prompt: %s shows the option-A prompt the skill emits" % name, gwant is not None and norm(block) == gwant,
                  "the guide block differs from references/handover-prompt.md after the guide mapping" if gwant else "there is no single source block to compare with")
    ctx.check("readme_prompt: the three guides show the same option-A prompt", len(gshown) == len(GUIDES) and len(set(gshown)) == 1,
              "%d of %d guides have a block, %d distinct" % (len(gshown), len(GUIDES), len(set(gshown))))
    have = [norm(b) for b in shown.values() if b is not None]
    ctx.check("readme_prompt: the three READMEs show the same option-A prompt", len(have) == len(READMES) and len(set(have)) == 1,
              "%d of %d READMEs have a block, %d distinct" % (len(have), len(READMES), len(set(have))))


def _edit(rel, old, new):
    def go(w):
        path = os.path.join(w, rel)
        with open(path, encoding="utf-8", newline="") as fh:
            text = fh.read()
        assert text.count(old) == 1, "plant anchor %r found %d times in %s" % (old[:50], text.count(old), rel)
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text.replace(old, new))
    return go


def _remove(rel):
    def go(w):
        os.remove(os.path.join(w, rel))
    return go


def _second_readme_block(w):
    path = os.path.join(w, "README.md")
    text = read(w, "README.md")
    block = readme_block(text)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text + "\n```\n" + block + "\n```\n")


def _second_guide(w):
    text = read(w, GUIDES[0])
    block = readme_block(text, GUIDE_ANCHOR)
    with open(os.path.join(w, GUIDES[0]), "w", encoding="utf-8", newline="") as fh:
        fh.write(text + "\n```\n" + block + "\n```\n")


def _second_block(w):
    path = os.path.join(w, HANDOVER)
    text = read(w, HANDOVER)
    block = BLOCK_RE.search(text).group(0)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text + "\n" + block + "\n")


def _crlf(rel):
    def go(w):
        path = os.path.join(w, rel)
        with open(path, encoding="utf-8", newline="") as fh:
            text = fh.read()
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text.replace("\r\n", "\n").replace("\n", "\r\n"))
    return go


def _second_in(rel, before, after, quote=False):
    """A copy of the option-A block, wrapped in `before`/`after` (every line prefixed `> ` when `quote`), appended to a file."""
    def go(w):
        block = BLOCK_RE.search(read(w, rel)).group(1) if rel == HANDOVER else readme_block(read(w, rel))
        body = "\n".join("> " + ln for ln in block.split("\n")) if quote else block
        with open(os.path.join(w, rel), "a", encoding="utf-8", newline="") as fh:
            fh.write("\n" + before + body + after)
    return go


def _second_wrapped(w):
    """A quoted copy of the block whose opening sentence is wrapped over two quoted lines."""
    block = BLOCK_RE.search(read(w, HANDOVER)).group(1).replace("Build the feature `<target>`", "Build the feature\n`<target>`", 1)
    with open(os.path.join(w, HANDOVER), "a", encoding="utf-8", newline="") as fh:
        fh.write("\n" + "\n".join("> " + ln for ln in block.split("\n")) + "\n")


def _second_readme(rel, before, after, quote=False):
    def go(w):
        block = readme_block(read(w, rel))
        body = "\n".join("> " + ln for ln in block.split("\n")) if quote else block
        with open(os.path.join(w, rel), "a", encoding="utf-8", newline="") as fh:
            fh.write("\n" + before + body + after)
    return go


def plants(ctx):
    word = "Tests are required for every acceptance"
    gword = "First do the one-time setup of section 2a"
    return [
        ("guide/HOW-IT-WORKS.md keeps the old preflight sentence", _edit(GUIDES[0], gword, "First run `preflight --root .` and stop if it refuses. Then"), True, "guide/HOW-IT-WORKS.md shows"),
        ("guide/HOW-IT-WORKS.es.md block differs by one word", _edit(GUIDES[1], word, "Tests are needed for every acceptance"), True, "guide/HOW-IT-WORKS.es.md shows"),
        ("guide/HOW-IT-WORKS.pt-BR.md block differs by one word", _edit(GUIDES[2], word, "Tests are required for each acceptance"), True, "guide/HOW-IT-WORKS.pt-BR.md shows"),
        ("a second option-A block appended to a guide", _second_guide, True, "exactly one option-A block"),
        ("a guide has no option-A block", _edit(GUIDES[2], "**A \u2014 uma feature por vez.**", "**X \u2014 uma feature por vez.**"), True, "guide/HOW-IT-WORKS.pt-BR.md has an option-A block"),
        ("a guide file is missing", _remove(GUIDES[1]), True, "guide/HOW-IT-WORKS.es.md can be read"),
        ("a CRLF checkout of a guide (must pass)", _crlf(GUIDES[0]), False, None),
        ("README.es.md keeps a different block", _edit("README.es.md", word, "Tests are needed for every acceptance"), True, "README.es.md"),
        ("one word of README.md differs (P-PD-45)", _edit("README.md", word, "Tests are required for each acceptance"), True, "README.md"),
        ("the handover block is altered", _edit(HANDOVER, "with the human present, /speckit-clarify", "with the human present, /speckit-clarif"), True, "shows the option-A prompt"),
        ("a second option-A block in handover-prompt.md (P-PD-46)", _second_block, True, "exactly one"),
        ("a second option-A block appended to a README (P-PD-46b)", _second_readme_block, True, "exactly one option-A block"),
        ("a second option-A block in a ~~~ fence of handover-prompt.md", _second_in(HANDOVER, "~~~\n", "\n~~~\n"), True, "exactly one"),
    ("a second option-A block in a blockquote of handover-prompt.md", _second_in(HANDOVER, "", "\n", quote=True), True, "exactly one"),
    ("a second option-A block behind a blank first line", _second_in(HANDOVER, "```\n\n", "\n```\n"), True, "exactly one"),
    ("a second option-A block in <pre>", _second_in(HANDOVER, "<pre>\n", "\n</pre>\n"), True, "exactly one"),
    ("a second option-A block in a ~~~ fence of README.pt-BR.md", _second_readme("README.pt-BR.md", "~~~\n", "\n~~~\n"), True, "exactly one option-A block"),
    ("a second option-A block in a blockquote of README.es.md", _second_readme("README.es.md", "", "\n", quote=True), True, "exactly one option-A block"),
    ("a second option-A block in a blockquote whose first sentence wraps", _second_wrapped, True, "exactly one"),
    ("a CRLF checkout of handover-prompt.md (must pass)", _crlf(HANDOVER), False, None),
    ("a CRLF checkout of README.md (must pass)", _crlf("README.md"), False, None),
    ("a README file is missing", _remove("README.es.md"), True, "README.es.md can be read"),
        ("a README with no option-A block", _edit("README.pt-BR.md", "- **A — uma feature por vez.**", "- **X — uma feature por vez.**"), True, "README.pt-BR.md has an option-A block"),
    ]


class _Ctx:
    def __init__(self, root):
        self.root, self.total, self.failed = root, 0, 0

    def check(self, name, ok, detail=""):
        self.total += 1
        if not ok:
            self.failed += 1
        print(("  ok   " if ok else "  FAIL ") + name + ("" if ok or not detail else "\n         " + detail))


def main(argv):
    root = argv[argv.index("--root") + 1] if "--root" in argv and argv.index("--root") + 1 < len(argv) else os.getcwd()
    ctx = _Ctx(root)
    run(ctx)
    print("%d checks, %d failed" % (ctx.total, ctx.failed))
    return 1 if ctx.failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
