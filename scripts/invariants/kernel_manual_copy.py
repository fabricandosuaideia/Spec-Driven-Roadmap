# Layer: maintainer
"""install.sh's manual-copy hint names exactly the scripts REQUIRED_SCRIPTS lists.

When the download fails, install.sh prints a `cp scripts/{a,b,...}` line for a person to run by hand. It is a second copy of
REQUIRED_SCRIPTS that nothing compared: a script added to one and not the other left a user without it, or told to copy a file
that does not exist, with the check green.
"""

import re

COPY = ("install.sh",)


def _names(sh):
    """(required names or None, [one list of names per `cp scripts/{...}` line]). A `\\`-newline is joined first, a line
    that is only a comment is not a hint, a comment inside REQUIRED_SCRIPTS=( ) is dropped, and the names of a brace are
    split on commas with the spaces trimmed (an empty element stays in the list so it can be refused)."""
    sh = re.sub(r"\\\n[ \t]*", " ", sh)
    lines = sh.splitlines()
    required = None
    for i, line in enumerate(lines):
        if line.lstrip().startswith("#"):
            continue
        m = re.match(r"\s*REQUIRED_SCRIPTS=\((.*)", line)
        if m:
            body, j = [m.group(1)], i
            while ")" not in re.sub(r"(^|\s)#.*$", "", body[-1]) and j + 1 < len(lines):
                j += 1
                body.append(lines[j])
            text = " ".join(re.sub(r"(^|\s)#.*$", "", seg) for seg in body)
            required = set(text.split(")")[0].split())
            break
    hints = []
    for line in lines:
        if line.lstrip().startswith("#"):
            continue
        for m in re.finditer(r"cp scripts/\{([^}]*)\}", line):
            hints.append([n.strip() for n in m.group(1).split(",")])
    return required, hints


def run(ctx):
    name = "install.sh's manual-copy line names the REQUIRED_SCRIPTS"
    required, hints = _names(ctx.read("install.sh") or "")
    if not required:
        ctx.check(name, False, "read no REQUIRED_SCRIPTS from install.sh")
    elif not hints:
        ctx.check(name, False, "no `cp scripts/{...}` line in install.sh")
    else:
        bad = []
        for k, hint in enumerate(hints, 1):
            if "" in hint:
                bad.append("manual-copy line %d has an empty element" % k)
            lacks, ghosts = sorted(required - set(hint)), sorted(set(hint) - required - {""})
            if lacks or ghosts:
                bad.append("manual-copy line %d lacks: %s; and names files REQUIRED_SCRIPTS does not: %s" % (k, lacks or "none", ghosts or "none"))
        ctx.check(name, not bad, "\n".join(bad))


def plants(ctx):
    def edit(old, new):
        def go(w):
            with open(w + "/install.sh", encoding="utf-8") as fh:
                text = fh.read()
            assert old in text, old
            with open(w + "/install.sh", "w", encoding="utf-8") as fh:
                fh.write(text.replace(old, new))
        return go
    def commented(w):
        with open(w + "/install.sh", encoding="utf-8") as fh:
            text = fh.read()
        full = re.search(r"cp scripts/\{[^}]*\}", text).group(0)
        with open(w + "/install.sh", "w", encoding="utf-8") as fh:
            fh.write(text.replace(full, "cp scripts-dir/").rstrip("\n") + "\n# " + full + "\n")
    return [("a script of REQUIRED_SCRIPTS missing from the manual-copy line", edit("measure-agents.py,", "", ), True, "manual-copy"),
            ("a ghost file in the manual-copy line", edit("{convert-to-multi.py,", "{ghost-script.py,convert-to-multi.py,"), True, "manual-copy"),
            ("the manual-copy line is dropped", edit("cp scripts/{", "cp scripts-dir/"), True, "manual-copy"),
            ("only a commented cp line carries the hint", commented, True, "manual-copy"),
            ("a second cp line is wrong", edit("\nfor scr in", "\necho \"  cp scripts/{ghost.py} x\"\nfor scr in"), True, "manual-copy"),
            ("an empty element in the manual-copy brace", edit("{convert-to-multi.py,", "{convert-to-multi.py,,"), True, "manual-copy"),
            ("a wrapped manual-copy line is accepted (must pass)", edit("{convert-to-multi.py,", "{convert-to-multi.py,\\\n    "), False, "manual-copy"),
            ("spaces after the commas are accepted (must pass)", edit("check-roadmap.py,measure-agents.py", "check-roadmap.py, measure-agents.py"), False, "manual-copy"),
            ("a comment inside REQUIRED_SCRIPTS is accepted (must pass)",
             edit("REQUIRED_SCRIPTS=(convert-to-multi.py ", "REQUIRED_SCRIPTS=(convert-to-multi.py # the converter (shipped)\n  "), False, "manual-copy")]
