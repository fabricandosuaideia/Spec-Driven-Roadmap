# Layer: maintainer
"""No file this migration creates in wave 1 carries a word of the removed vocabulary.

The words are not in the repository: they are the helper list of the local list of retired names, which the checker hands over
(`ctx.vocab`); without it this check and its plants are NOT RUN, never passed on an invented token. The scope is the list of files
the migration creates. A scan that matched no file fails: an empty scope is not a pass. The scope includes
`scripts/invariants/*.py`, so the loader `_vocab.py` is scanned too.
"""

import os

COPY = ("references/speckit-cycle.md", "references/verifier.md", "references/constitution-principles.md")

NEW_SCOPE_GLOBS = ("scripts/sdrlib.py", "scripts/gate-run.py", "scripts/check-kernel.py", "scripts/invariants/*.py", "scripts/speckit-*.py",
                   "scripts/hardware-probe.py", "scripts/bench-workers.py", "scripts/gate-facts.py", "scripts/fixtures/speckit/**",
                   "scripts/fixtures/hardware/**", "scripts/fixtures/gate-facts/**", "references/speckit-cycle.md", "references/verifier.md",
                   "references/constitution-principles.md")


def run(ctx):
    name = "no file this migration creates carries a word of the removed vocabulary"
    vocab = ctx.vocab(name)
    if vocab is None:
        return
    n, hits = vocab.helper.scan_files(ctx.root, NEW_SCOPE_GLOBS)
    ctx.check(name, n > 0 and not hits, "\n".join("%s:%d: %s" % h for h in hits[:20]) or "the scope matched no file: an empty scan is not a pass")


def plants(ctx):
    def append(rel, text):
        def go(w):
            with open(os.path.join(w, rel), "a", encoding="utf-8") as fh:
                fh.write(text)
        return go

    def a_name(word):
        def go(w):
            with open(os.path.join(w, "scripts", "speckit-%s.py" % word), "w", encoding="utf-8") as fh:
                fh.write("X = 1\n")
        return go

    def empty_scope(w):
        path = os.path.join(w, "scripts", "invariants", "kernel_clean.py")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        cut = text.index("NEW_SCOPE_GLOBS = (")
        end = text.index("\n\n\ndef run(ctx)")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text[:cut] + 'NEW_SCOPE_GLOBS = ("nowhere/*.py",)' + text[end:])

    name = "removed vocabulary"

    def word(label, build):
        """A plant that writes an entry of the helper list (index 1, or 7 the dot-led one): NOT RUN without the list, never an invented token."""
        return ctx.vocab_plant(label, lambda v: build(v.helper.WORDS[1], v.helper.WORDS[7]), True, name)
    return [
        word("a word in sdrlib.py's text (K-PD-51)", lambda lib_word, dotted: append("scripts/sdrlib.py", "\n# see %s for the old way\n" % lib_word)),
        word("the dot-led word after a backtick, in gate-run.py", lambda lib_word, dotted: append("scripts/gate-run.py", "\n# the folder `%s/x` is gone\n" % dotted)),
        word("the dot-led word after a slash, in gate-run.py", lambda lib_word, dotted: append("scripts/gate-run.py", "\n# see src/%s/y\n" % dotted)),
        word("a file whose NAME carries a word", lambda lib_word, dotted: a_name(lib_word)),
        word("the literal word written into _vocab.py itself (K-PD-68)", lambda lib_word, dotted: append("scripts/invariants/_vocab.py", "\n# %s\n" % lib_word)),
        ("a scope that matches no file (K-PD-69)", empty_scope, True, name),
        ("an ordinary word is fine (must pass)", append("scripts/sdrlib.py", "\n# the mode is frozen and a cycle of work is plain English\n"), False, name),
    ]
