# Layer: maintainer
"""The command lines the four references print are accepted by the scripts' real command lines.

`references/loop.md`, `seed-phase.md`, `handover-prompt.md` and `manager-mode.md` tell an agent to run `python3 <dir>/scripts/<name>.py ...`.
A wrong word there (a subcommand that is not one, a flag the script does not declare, a `--root` dropped, a positional missing) fails in the
first real run, at the price of a whole feature's attempt, and no other check reads these lines. This plug-in extracts every call
(`python3`, `python` or `py -3`, with or without flags such as `-I`, a path with `/` or `\\`, inline or fenced; an argument list that wraps
onto the next line is joined first: a trailing backslash, or a next line that starts with a `--flag`, in a fenced block or in prose) and every bare mention
in a backtick span (`speckit-gate.py check`, `scripts/status-block.py`), runs the REAL script with `--help` (and `<sub> --help`) in a scratch folder,
reads the usage the script's own parser printed (never executes a call: `--help` writes nothing) and requires:

- the script exists in `scripts/`, and answers `--help` with exit 0;
- a subcommand, when the script has subcommands, is one of them (a full call with none is refused);
- every `--flag` is declared (exactly: argparse's abbreviations are not accepted), a flag with a fixed set of values gets one of them;
- a FULL call carries every required flag and every required positional, and no positional too many;
- a FULL call of a script that declares `--root` passes `--root` (the texts' own convention: an agent's working directory is not the project's),
  except where `ROOT_OPTIONAL` allows it: the whole script (`feature-brief`) or only some verbs (`hardware-probe` may `read`, `propose` and `check`
  without it, but `record` WRITES and always names the root).

A placeholder (`<x>`) stands for any value; `[...]` marks optional words and is dropped. A file with no call or mention at all is a FAILED check
(an extractor that silently finds nothing is not a pass). The refusals are named with the file and line.

Run alone: `python3 scripts/check-consistency.py --only ref_calls`.
"""

import os
import re
import shlex
import subprocess
import sys
import tempfile

COPY = ("scripts", "references")

FILES = ("references/loop.md", "references/seed-phase.md", "references/handover-prompt.md", "references/manager-mode.md")
# at least this many FULL calls and this many bare mentions per file (measured on 2026-11-17; a floor per kind and per file, because one total let a file lose all
# of its full calls while its bare mentions kept the sum above it: manager-mode.md has 4 and 17: 11 before the config-guard paragraph of 2026-11-18, which adds six; the fourth full call is #7's constitution re-seed of 2026-12-01). Fewer means the extractor lost some, or a call was
# deleted. A floor is lowered only by editing this table, in review, with the reason.
MINIMUM = {"references/loop.md": (6, 2), "references/seed-phase.md": (9, 8), "references/handover-prompt.md": (15, 17), "references/manager-mode.md": (4, 17)}
NAME = r"([A-Za-z0-9][A-Za-z0-9_-]*)"
# python / python3 / python3.12 / py, options with or without a value (-I, -X utf8, -W error, -3.11), a tab or spaces between words, a path with `/` or `\\`,
# unquoted or in quotes (a quoted path may hold spaces), and a script started directly (`./scripts/x.py`, at the start of a line)
FULL = re.compile(r"(?<![\w/.\\-])(?:python3?(?:\.\d+)?|py|\"\$\{?\w+\}?\"|\$\{?\w+\}?)[ \t]+(?:-[A-Za-z0-9.]+(?:[ \t]+[A-Za-z][\w=:,.-]*)??[ \t]+)*"
                  r"(?:\"[^\"`\n]*?|'[^'`\n]*?|[^\s`\"']*?)scripts[/\\]" + NAME + r"\.py(?=[\s`'\"]|$)"
                  r"|(?m:^)[ \t]*(?:\$ )?\.[/\\][^\s`\"']*?scripts[/\\]" + NAME + r"\.py(?=[\s`'\"]|$)")  # (a `./` start is a call anywhere; the other forms only in a fence)
# a script named by its path and started directly (`./scripts/x.py`, `<dir>/scripts/x.py`, `$D/scripts/x.py`, `scripts/x.py`): a call only at the start of a line INSIDE a fenced block
# (in running prose a path is a mention, and the bare mentions are judged as such)
DIRECT = re.compile(r"^[ \t]*(?:\$ )?(?:\.|<[^<>\n]+>|\"?\$\{?\w+\}?\"?)?[/\\]?[^\s`\"']*?scripts[/\\]" + NAME + r"\.py(?=[\s`'\"]|$)", re.M)
MODULE = re.compile(r"(?<![\w/.\\-])(?:python3?(?:\.\d+)?|py)[ \t]+(?:-[A-Za-z0-9.]+(?:[ \t]+[A-Za-z][\w=:,.-]*)??[ \t]+)*-m[ \t]+(\S+)")
SPAN = re.compile(r"`([^`\n]+)`")
BARE = re.compile(r"^(?:[\w<>.-]+[/\\])*" + NAME + r"\.py(?:\s+(.*))?$")
INTERPRETER = re.compile(r"(?:python3?|py)\s")
FLAG_LINE = re.compile(r"-{1,2}[A-Za-z]")
PLACEHOLDER = re.compile(r"<[^<>\n]*>")
# ceiling = roundUp(max(2.5 x worst observed, 3 x median)), floor 60 s (the maintainer's empirical ceiling rule, never lowered); a `--help` call was 30 s before this rule (below the floor): 2.5 x 30
HELP_TIMEOUT_S = 75
# Scripts whose `--root` the texts may leave out, because they only read and the option-A prompt (mirrored word for word in the three READMEs)
# runs them from the project root: the feature's brief (every call), and the machine probe's reads (`read`, `check` and the default `propose`;
# `record` writes and never leaves the root out). None = every verb of the script.
ROOT_OPTIONAL = {"feature-brief": None, "hardware-probe": ("read", "propose", "check", "")}


def end_of_call(text):
    """Where the arguments of a call that sits in running prose end: the first delimiter outside quotes."""
    quote = None
    for i, c in enumerate(text):
        if quote:
            quote = None if c == quote else quote
        elif c in "\"'":
            quote = c
        elif c in "\n`;)|&><":
            return i
        elif text.startswith(" — ", i) or text.startswith(" (", i) or text.startswith(" and ", i) or text.startswith(" then ", i):
            return i
        elif c in ".,:" and (i + 1 == len(text) or text[i + 1] in " \n") and i > 0 and text[i - 1] not in " \t=":
            return i  # a stop, unless the dot is a word of its own (`--root .`) or a value (`--root=.`)
    return len(text)


def logical_line(text, pos):
    """The rest of the line at `pos`, joined with the lines that continue it: one that ends in a backslash (the shell's own continuation), and
    one that starts with a `--flag` (a wrapped argument list, in a fenced block or in prose)."""
    lines = text[pos:].split("\n")
    seg, i = lines[0], 0
    while i + 1 < len(lines):
        if seg.rstrip().endswith("\\"):
            seg = seg.rstrip()[:-1] + " " + lines[i + 1].strip()
        elif FLAG_LINE.match(lines[i + 1].strip()):
            seg = seg + " " + lines[i + 1].strip()
        else:
            break
        i += 1
    return seg


def tokens(seg):
    seg = PLACEHOLDER.sub("x", seg).replace("[", " ").replace("]", " ").replace("\n", " ")
    try:
        found = shlex.split(seg)
    except ValueError:
        found = seg.split()
    return [t for t in found if t not in ("...", "…")]


def mentions(text):
    """[(line, kind, script, [args])]: kind is `full` for a `python3 .../scripts/<name>.py <args>` call and `bare` for a script named in a span."""
    found = []
    for m in FULL.finditer(text):
        line_start = text.rfind("\n", 0, m.start()) + 1
        in_span = text[line_start:m.start()].count("`") % 2 == 1
        end = m.end() + (1 if text[m.end():m.end() + 1] in ("\"", "'") else 0)  # the closing quote of a quoted path is not an argument
        if in_span:
            close = text.find("`", end)
            seg = text[end:close if 0 <= close - end <= 400 else text.find("\n", end)]
        else:
            seg = PLACEHOLDER.sub("x", logical_line(text, end))
            seg = seg[:end_of_call(seg)]
        found.append((text.count("\n", 0, m.start()) + 1, "full", m.group(1) or m.group(2), tokens(seg)))
    fenced, inside = set(), False
    for k, ln in enumerate(text.split("\n")):
        if re.match(r"\s*(```|~~~)", ln):
            inside = not inside
        elif inside:
            fenced.add(k)
    seen = {m.start() for m in FULL.finditer(text)}
    for m in DIRECT.finditer(text):
        start = m.start()
        while start < len(text) and text[start] in " \t":
            start += 1
        k = text.count("\n", 0, m.start())
        if k not in fenced or any(abs(start - x) <= 3 for x in seen) or re.match(r"\s*(?:\$ )?(?:python3?|py)\b", m.group(0)):
            continue
        seg = PLACEHOLDER.sub("x", logical_line(text, m.end()))
        found.append((k + 1, "full", m.group(1), tokens(seg[:end_of_call(seg)])))
    for m in SPAN.finditer(text):
        b = BARE.match(m.group(1).strip())
        if b and not INTERPRETER.match(m.group(1).lstrip()):
            found.append((text.count("\n", 0, m.start()) + 1, "bare", b.group(1), tokens(b.group(2) or "")))
    return found


def top_level(usage):
    """The space-separated words of a usage line, with a `[...]` or `{...}` group kept as one word."""
    words, depth, cur = [], 0, ""
    for c in usage:
        if c in "[{":
            depth += 1
        elif c in "]}":
            depth -= 1
        if c == " " and depth == 0:
            if cur:
                words.append(cur)
            cur = ""
        else:
            cur += c
    if cur:
        words.append(cur)
    return words


def parse_usage(help_text, sub=None):
    """{flags: {name: (takes_value, choices)}, required_flags, positionals: [(name, required, choices)], more, subcommands} read from
    the `usage:` block of `--help` output, or None when there is none."""
    m = re.search(r"^usage: (.*?)(?:\n\s*\n|\Z)", help_text, re.M | re.S)
    if not m:
        return None
    words = top_level(" ".join(m.group(1).split()))[1:]  # the program name goes
    if sub and words and words[0] == sub:
        words = words[1:]
    out = {"flags": {}, "required_flags": set(), "positionals": [], "more": False, "subcommands": None}
    i = 0
    while i < len(words):
        w = words[i]
        optional = w.startswith("[")
        inner = w[1:-1] if optional else w
        parts = inner.split(" ")
        if parts[0].startswith("-"):
            names = [p for p in parts if re.fullmatch(r"-{1,2}[A-Za-z][\w-]*", p)]
            meta = next((p for p in parts if not p.startswith("-") and p != "|"), None)
            if not optional and meta is None and i + 1 < len(words) and not words[i + 1].startswith(("-", "[", "{")):
                meta, i = words[i + 1], i + 1
            choices = set(meta[1:-1].split(",")) if meta and meta.startswith("{") and meta.endswith("}") else None
            for n in names:
                out["flags"][n] = (meta is not None, choices)
                if not optional:
                    out["required_flags"].add(n)
        elif inner == "...":
            out["more"] = True
        else:
            if "..." in parts:
                out["more"] = True
                parts = [p for p in parts if p != "..."]
            name = parts[0]
            choices = set(name[1:-1].split(",")) if name.startswith("{") and name.endswith("}") else None
            if choices is not None and not optional and i + 1 < len(words) and words[i + 1] == "...":
                out["subcommands"] = sorted(choices)
            else:
                out["positionals"].append((name, not optional, choices))
        i += 1
    return out


class Scripts:
    """The real scripts of one tree, asked for their usage (cached; every run is `--help` in a scratch folder)."""

    def __init__(self, root, scratch):
        self.root, self.scratch, self.cache = root, scratch, {}

    def usage(self, name, sub=None):
        key = (name, sub)
        if key not in self.cache:
            path = os.path.join(os.path.abspath(self.root), "scripts", name + ".py")
            if not os.path.isfile(path) and os.path.isfile(os.path.join(os.path.abspath(self.root), "scripts", "invariants", name + ".py")):
                self.cache[key] = (None, {"flags": {}, "required_flags": set(), "positionals": [], "more": True, "subcommands": None})  # a plug-in: named, not a command line
            elif not os.path.isfile(path):
                self.cache[key] = ("scripts/%s.py does not exist" % name, None)
            else:
                env = dict(os.environ, HOME=self.scratch, PYTHONDONTWRITEBYTECODE="1")
                try:
                    r = subprocess.run([sys.executable, "-B", path] + ([sub] if sub else []) + ["--help"], cwd=self.scratch, env=env, stdin=subprocess.DEVNULL,
                                       capture_output=True, text=True, timeout=HELP_TIMEOUT_S)
                    parsed = parse_usage(r.stdout, sub) if r.returncode == 0 else None
                    why = None if parsed else "`%s%s --help` exited %s without a usage line: %s" % (name, " " + sub if sub else "", r.returncode, (r.stderr or r.stdout).strip()[:120])
                except (OSError, subprocess.TimeoutExpired) as exc:
                    parsed, why = None, "`%s --help` could not run: %s" % (name, exc)
                self.cache[key] = (why, parsed)
        return self.cache[key]


def problems_of(scripts, kind, name, args):
    """The reasons the real script would refuse this call (an empty list when it would accept it)."""
    why, main = scripts.usage(name)
    if main is None:
        return [why]
    sub, rest = None, list(args)
    if main["subcommands"]:
        flag_free = [a for a in args if not a.startswith("-")]
        if not flag_free:
            if kind == "full" and not any(a in ("--help", "-h", "--selftest") for a in args):
                return ["the call names no subcommand (one of %s)" % ", ".join(main["subcommands"])]
        else:
            sub = flag_free[0]
            if sub not in main["subcommands"]:
                return ["%r is not a subcommand of %s (%s)" % (sub, name, ", ".join(main["subcommands"]))]
            rest = list(args)
            rest.remove(sub)
    use = main
    if sub:
        why, use = scripts.usage(name, sub)
        if use is None:
            return [why]
        use = dict(use, flags=dict(main["flags"], **use["flags"]))
    out, given, i = [], [], 0
    while i < len(rest):
        a = rest[i]
        if a.startswith("-") and len(a) > 1 and not re.fullmatch(r"-\d+", a):
            flag, eq, val = a.partition("=")
            if flag == "--help" and "-h" in use["flags"]:
                pass  # argparse's own spelling of -h
            elif flag not in use["flags"]:
                out.append("%s is not a flag of %s%s" % (flag, name, " " + sub if sub else ""))
            else:
                takes, choices = use["flags"][flag]
                if takes and not eq:
                    i += 1
                    val = rest[i] if i < len(rest) else None
                    if val is None and kind == "full":
                        out.append("%s has no value" % flag)
                if choices and val is not None and val != "x" and val not in choices:
                    out.append("%s %s: not one of %s" % (flag, val, ", ".join(sorted(choices))))
        else:
            given.append(a)
        i += 1
    if kind != "full":
        return out
    help_only = any(a in ("--help", "-h", "--selftest") for a in args)
    if help_only:
        return out
    for flag in sorted(use["required_flags"] - {"-h"}):
        if not any(a == flag or a.startswith(flag + "=") for a in args):
            out.append("the required flag %s is missing" % flag)
    verb = given[0] if given and (use["positionals"] and use["positionals"][0][2] and given[0] in use["positionals"][0][2]) else (sub or "")
    optional = name in ROOT_OPTIONAL and (ROOT_OPTIONAL[name] is None or verb in ROOT_OPTIONAL[name])
    if "--root" in use["flags"] and not optional and not any(a == "--root" or a.startswith("--root=") for a in args):
        out.append("the call omits --root (every call in these texts names the project root%s)" % (", `%s` included" % verb if verb else ""))
    need = [p for p in use["positionals"] if p[1]]
    if len(given) < len(need):
        out.append("the required argument %s is missing" % need[len(given)][0])
    if len(given) > len(use["positionals"]) and not use["more"]:
        out.append("%d positional argument(s) too many: %s" % (len(given) - len(use["positionals"]), " ".join(given[len(use["positionals"]):])))
    for value, (pname, _req, choices) in zip(given, use["positionals"]):
        if choices and value != "x" and value not in choices:
            out.append("%s: %r is not one of %s" % (pname, value, ", ".join(sorted(choices))))
    return out


def judge(root, texts):
    """{file: (count, [problem text])} for the texts {file: text}."""
    result = {}
    with tempfile.TemporaryDirectory(prefix="ref-calls-") as scratch:
        scripts = Scripts(root, scratch)
        for rel, text in texts.items():
            found = mentions(text)
            bad = ["%s:%d `python3 -m %s`: the texts call scripts by path, never a module" % (rel, text.count("\n", 0, m.start()) + 1, m.group(1)) for m in MODULE.finditer(text)]
            for line, kind, name, args in sorted(set((ln, k, n, tuple(a)) for ln, k, n, a in found)):
                for why in problems_of(scripts, kind, name, list(args)):
                    bad.append("%s:%d `%s %s`: %s" % (rel, line, name, " ".join(args), why))
            result[rel] = (len(found), bad)
    return result


def run(ctx):
    texts = {}
    for rel in FILES:
        text = ctx.read(*rel.split("/"))
        texts[rel] = text
        ctx.check("ref_calls: %s can be read" % rel, text is not None)
    verdict = judge(ctx.root, {k: v for k, v in texts.items() if v is not None})
    verdict_counts = {rel: (sum(1 for m in mentions(t) if m[1] == "full"), sum(1 for m in mentions(t) if m[1] == "bare")) for rel, t in texts.items() if t is not None}
    for rel in FILES:
        if rel not in verdict:
            continue
        count, bad = verdict[rel]
        found = verdict_counts.get(rel, (0, 0))
        ctx.check("ref_calls: %s names at least %d full script calls (found %d) and %d bare mentions (found %d)" % (rel, MINIMUM[rel][0], found[0], MINIMUM[rel][1], found[1]),
                  found[0] >= MINIMUM[rel][0] and found[1] >= MINIMUM[rel][1], "the extractor found fewer than the file is known to hold (a call deleted, or one the extractor no longer reads)")
        ctx.check("ref_calls: every command line of %s is accepted by the scripts' real command lines" % rel, not bad, "\n".join(bad))


def _edit(rel, old, new):
    def go(w):
        path = os.path.join(w, rel)
        with open(path, encoding="utf-8", newline="") as fh:
            text = fh.read()
        assert old in text, "plant anchor %r not found in %s" % (old[:60], rel)
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text.replace(old, new, 1))
    return go


def _replace_all(rel, old, new):
    def go(w):
        path = os.path.join(w, rel)
        with open(path, encoding="utf-8", newline="") as fh:
            text = fh.read()
        assert old in text, "plant anchor %r not found in %s" % (old[:60], rel)
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text.replace(old, new))
    return go


def _write(rel, body):
    def go(w):
        with open(os.path.join(w, rel), "w", encoding="utf-8", newline="") as fh:
            fh.write(body)
    return go


def _both(*steps):
    def go(w):
        for step in steps:
            step(w)
    return go


_REQUIRING = ("import argparse\nap = argparse.ArgumentParser(prog='record-barrier')\nap.add_argument('--root')\nap.add_argument('--sha', required=True)\n"
              "ap.add_argument('--selftest', action='store_true')\nap.parse_args()\n")  # record-barrier's own flags, with --sha required


def _remove(rel):
    def go(w):
        os.remove(os.path.join(w, rel))
    return go


def plants(ctx):
    seed, loop, hand, mgr = "references/seed-phase.md", "references/loop.md", "references/handover-prompt.md", "references/manager-mode.md"
    return [
        ("loop.md: a subcommand that is not one (check -> checkk)", _edit(loop, "speckit-gate.py check <current-feature> --root <PROJECT-ROOT>", "speckit-gate.py checkk <current-feature> --root <PROJECT-ROOT>"), True, "loop.md"),
        ("loop.md: a bare mention with a subcommand that is not one", _edit(loop, "(`speckit-gate.py check`)", "(`speckit-gate.py chk`)"), True, "loop.md"),
        ("seed-phase.md: --root dropped from the preflight", _edit(seed, "speckit-seed.py preflight --root <PROJECT-ROOT>", "speckit-seed.py preflight"), True, "seed-phase.md"),
        ("seed-phase.md: --frozen replaces --main", _edit(seed, "--root <root> --main <main>", "--root <root> --frozen"), True, "seed-phase.md"),
        ("seed-phase.md: --unattended on pointer", _edit(seed, "speckit-seed.py pointer <target> --root <PROJECT-ROOT>", "speckit-seed.py pointer <target> --root <PROJECT-ROOT> --unattended"), True, "seed-phase.md"),
        ("seed-phase.md: the pointer without its feature", _edit(seed, "speckit-seed.py pointer <target> --root <PROJECT-ROOT>", "speckit-seed.py pointer --root <PROJECT-ROOT>"), True, "seed-phase.md"),
        ("seed-phase.md: a script that does not exist", _edit(seed, "scripts/speckit-gate.py status <feature>", "scripts/speckit-gates.py status <feature>"), True, "seed-phase.md"),
        ("handover-prompt.md: a value outside --for's choices", _edit(hand, "feature-brief.py <target> --for specify", "feature-brief.py <target> --for specfy"), True, "handover-prompt.md"),
        ("handover-prompt.md: an abbreviated flag (argparse would take it, the text must not)", _edit(hand, "--threshold-s <T> --name", "--threshold <T> --name"), True, "handover-prompt.md"),
        ("manager-mode.md: a flag that does not exist", _edit(mgr, "plan-pipeline.py --root <PROJECT-ROOT> --manager", "plan-pipeline.py --root <PROJECT-ROOT> --managr"), True, "manager-mode.md"),
        ("a reference file is missing", _remove(loop), True, "loop.md"),
        # the extractor: wrapped argument lists, other interpreters, Windows paths (the docstring promises them)
        ("a bad flag on the second line of a backslash-wrapped call", _edit(seed, "speckit-seed.py preflight --root <PROJECT-ROOT>\n", "speckit-seed.py preflight \\\n  --rot <PROJECT-ROOT>\n"), True, "seed-phase.md"),
        ("a backslash-wrapped call that is right (must pass)", _edit(seed, "speckit-seed.py preflight --root <PROJECT-ROOT>\n", "speckit-seed.py preflight \\\n  --root <PROJECT-ROOT>\n"), False, None),
        ("a bad flag on a wrapped line that starts with a --flag (no backslash)", _edit(seed, "speckit-seed.py pointer <target> --root <PROJECT-ROOT>", "speckit-seed.py pointer <target> --root <PROJECT-ROOT>\n   --unattended"), True, "seed-phase.md"),
        ("a call with python instead of python3 and no --root", _edit(seed, "python3 <this-skill-dir>/scripts/speckit-seed.py preflight --root <PROJECT-ROOT>", "python <this-skill-dir>/scripts/speckit-seed.py preflight"), True, "seed-phase.md"),
        ("a Windows call (py -3, backslashes) with a flag that does not exist", _edit(seed, "python3 <this-skill-dir>/scripts/speckit-seed.py preflight --root <PROJECT-ROOT>", "py -3 <this-skill-dir>\\scripts\\speckit-seed.py preflight --root <PROJECT-ROOT> --bogus"), True, "seed-phase.md"),
        ("hardware-probe record without --root (it writes)", _edit(hand, "hardware-probe.py read`", "hardware-probe.py record`"), True, "handover-prompt.md"),
        ("hardware-probe check without --root (a read: must pass)", _edit(hand, "hardware-probe.py read`", "hardware-probe.py check`"), False, None),
        # the checks of the command line, one plant each
        ("a full call with no subcommand and no argument", _edit(loop, "python3 <ROADMAP-SKILL-DIR>/scripts/speckit-gate.py check <current-feature> --root <PROJECT-ROOT>", "python3 <ROADMAP-SKILL-DIR>/scripts/speckit-gate.py"), True, "loop.md"),
        ("a full call with flags and no subcommand", _edit(loop, "speckit-gate.py check <current-feature> --root <PROJECT-ROOT>", "speckit-gate.py --root <PROJECT-ROOT>"), True, "loop.md"),
        ("a full call that only asks for --help (must pass)", _edit(loop, "python3 <ROADMAP-SKILL-DIR>/scripts/speckit-gate.py check <current-feature> --root <PROJECT-ROOT>", "python3 <ROADMAP-SKILL-DIR>/scripts/speckit-gate.py --help"), False, None),
        ("a required flag left out (the script's parser requires --sha)", _both(_write("scripts/record-barrier.py", _REQUIRING), _edit(hand, "<project-root> --sha <commit>`", "<project-root>`")), True, "every command line"),
        ("the same parser with the flag given (must pass)", _write("scripts/record-barrier.py", _REQUIRING), False, None),
        ("a positional too many", _edit(hand, "feature-brief.py <target> --for specify", "feature-brief.py <target> extra --for specify"), True, "handover-prompt.md"),
        ("a positional outside its choices", _edit(hand, "hardware-probe.py read`", "hardware-probe.py reed`"), True, "handover-prompt.md"),
        ("the extractor loses every call of a file (the .py names are changed)", _replace_all(loop, ".py", ".pyx"), True, "names at least"),
        # P3-F3: what the extractor did not see, and the floors
        ("manager-mode.md loses all of its full calls (its bare mentions keep the sum high)", _replace_all(mgr, "python3 <ROADMAP-SKILL-DIR>/scripts/", "<ROADMAP-SKILL-DIR>/scripts-gone/"), True, "full script calls"),
        ("a file loses its bare mentions (floor of the second kind)", _replace_all(mgr, "`plan-pipeline.py", "`plan-pipelines"), True, "bare mentions"),
        ("`--root . --bogus` (the dot is the value, not the end of the call)", _edit(seed, "speckit-seed.py preflight --root <PROJECT-ROOT>", "speckit-seed.py preflight --root . --bogus"), True, "seed-phase.md"),
        ("`--root=. --bogus`", _edit(seed, "speckit-seed.py preflight --root <PROJECT-ROOT>", "speckit-seed.py preflight --root=. --bogus"), True, "seed-phase.md"),
        ("a tab after python3 and a bad flag", _edit(seed, "python3 <this-skill-dir>/scripts/speckit-seed.py preflight --root <PROJECT-ROOT>", "python3\t<this-skill-dir>/scripts/speckit-seed.py preflight --root <PROJECT-ROOT> --bogus"), True, "seed-phase.md"),
        ("`python3 -X utf8` and a bad flag", _edit(seed, "python3 <this-skill-dir>/scripts/speckit-seed.py preflight --root <PROJECT-ROOT>", "python3 -X utf8 <this-skill-dir>/scripts/speckit-seed.py preflight --root <PROJECT-ROOT> --bogus"), True, "seed-phase.md"),
        ("`python3 -W error` and a bad flag", _edit(seed, "python3 <this-skill-dir>/scripts/speckit-seed.py preflight --root <PROJECT-ROOT>", "python3 -W error <this-skill-dir>/scripts/speckit-seed.py preflight --root <PROJECT-ROOT> --bogus"), True, "seed-phase.md"),
        ("`python3.12` and a bad flag", _edit(seed, "python3 <this-skill-dir>/scripts/speckit-seed.py preflight --root <PROJECT-ROOT>", "python3.12 <this-skill-dir>/scripts/speckit-seed.py preflight --root <PROJECT-ROOT> --bogus"), True, "seed-phase.md"),
        ("`py -3.11` and a bad flag", _edit(seed, "python3 <this-skill-dir>/scripts/speckit-seed.py preflight --root <PROJECT-ROOT>", "py -3.11 <this-skill-dir>\\scripts\\speckit-seed.py preflight --root <PROJECT-ROOT> --bogus"), True, "seed-phase.md"),
        ("`./scripts/x.py` started directly, in a fence, with a bad flag", _edit(seed, "# The Seed — One-Time, Not a Loop", "# The Seed — One-Time, Not a Loop\n\n```\n./scripts/speckit-seed.py preflight --root <PROJECT-ROOT> --bogus\n```"), True, "seed-phase.md"),
        ("an uppercase script name that does not exist", _edit(seed, "python3 <this-skill-dir>/scripts/speckit-seed.py preflight --root <PROJECT-ROOT>", "python3 <this-skill-dir>/scripts/Speckit-Seed.py preflight --root <PROJECT-ROOT>"), True, "seed-phase.md"),
        ("a digit-first script name that does not exist", _edit(seed, "python3 <this-skill-dir>/scripts/speckit-seed.py preflight --root <PROJECT-ROOT>", "python3 <this-skill-dir>/scripts/2seed.py preflight --root <PROJECT-ROOT>"), True, "seed-phase.md"),
        ("a quoted path with spaces and a bad flag", _edit(seed, "python3 <this-skill-dir>/scripts/speckit-seed.py preflight --root <PROJECT-ROOT>", "python3 \"/my dir/scripts/speckit-seed.py\" preflight --root <PROJECT-ROOT> --bogus"), True, "seed-phase.md"),
        ("a quoted path `\"$D/scripts/x.py\"` that is right (the closing quote is not an argument: must pass)", _edit(seed, "python3 <this-skill-dir>/scripts/speckit-seed.py preflight --root <PROJECT-ROOT>", "python3 \"$D/scripts/speckit-seed.py\" preflight --root <PROJECT-ROOT>"), False, None),
        ("a script whose --help exits 3 with a usage line", _write("scripts/record-barrier.py", "import sys\nprint('usage: record-barrier [-h] [--root ROOT] [--sha SHA]')\nsys.exit(3)\n"), True, "every command line"),
        ("`\"$PY\" scripts/x.py --bogus` (a variable for the interpreter)", _edit(seed, "# The Seed — One-Time, Not a Loop", "# The Seed — One-Time, Not a Loop\n\n```\n\"$PY\" scripts/speckit-seed.py preflight --root <PROJECT-ROOT> --bogus\n```"), True, "seed-phase.md"),
        ("`$PY scripts/x.py` with no --root", _edit(seed, "# The Seed — One-Time, Not a Loop", "# The Seed — One-Time, Not a Loop\n\n```\n$PY scripts/speckit-seed.py preflight\n```"), True, "seed-phase.md"),
        ("a bare `<dir>/scripts/x.py` call in a fence with a bad flag", _edit(seed, "# The Seed — One-Time, Not a Loop", "# The Seed — One-Time, Not a Loop\n\n```\n<skill-dir>/scripts/speckit-seed.py preflight --root <PROJECT-ROOT> --bogus\n```"), True, "seed-phase.md"),
        ("a bare `scripts/x.py` call in a fence with a bad flag", _edit(seed, "# The Seed — One-Time, Not a Loop", "# The Seed — One-Time, Not a Loop\n\n```\nscripts/speckit-seed.py preflight --root <PROJECT-ROOT> --bogus\n```"), True, "seed-phase.md"),
        ("a path at the start of a line of PROSE is a mention, not a call (must pass)", _edit(seed, "# The Seed — One-Time, Not a Loop", "# The Seed — One-Time, Not a Loop\n\nscripts/speckit-seed.py is the seeder.\n"), False, None),
        ("`python3 -m` a module", _edit(seed, "# The Seed — One-Time, Not a Loop", "# The Seed — One-Time, Not a Loop\n\nRun `python3 -m speckit_seed preflight`.\n"), True, "seed-phase.md"),
        ("`python3 -X utf8 -m` a module", _edit(seed, "# The Seed — One-Time, Not a Loop", "# The Seed — One-Time, Not a Loop\n\nRun `python3 -X utf8 -m unittest`.\n"), True, "seed-phase.md"),
        ("a prose edit that touches no command line (must pass)", _edit(seed, "# The Seed — One-Time, Not a Loop", "# The Seed - One-Time, Not a Loop"), False, None),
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


def main(argv):
    root = argv[argv.index("--root") + 1] if "--root" in argv and argv.index("--root") + 1 < len(argv) else os.getcwd()
    ctx = _Ctx(root)
    run(ctx)
    print("%d checks, %d failed" % (ctx.total, ctx.failed))
    return 1 if ctx.failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
