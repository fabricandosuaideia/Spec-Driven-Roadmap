# Layer: maintainer
"""What the installers print about Spec Kit, and the tripwire over their code.

THREAT MODEL (the same sentence heads both installers and scripts/check-installers.py): the installers are written by the maintainer. Their hostile inputs are (a) the project
folder they run in, (b) the release archive and (c) the environment. A hostile maintainer is OUT of scope. This plug-in and the sentinel stubs of check-installers.py are a
TRIPWIRE against someone adding a command or an unfiltered print by accident; they are not a proof against an editor who means harm, and nobody should try to make them
complete against every shell or PowerShell evasion form (five looks in a row found one more; the answer was to delete features, not to add guards).

The installers do NOT read the pinned Spec Kit release and do NOT print an install command: `scripts/speckit-seed.py` is the one source of the pin and its `preflight`
prints the command (and installs nothing); the installers print a pointer to it. Required, in BOTH installers:

- no pin and no pin reader: none of `SPECKIT_PIN`, `INSTALL_ARGS`, `github/spec-kit`, `import ast`, `uvx` and no `@v<number>` literal in the text;
- the pointer: the text after `Next steps` names `speckit-seed.py` and `preflight`, says the preflight `installs nothing` and tells the person to `commit .specify/`, and
  `preflight` is a subcommand the seeder really registers (read by `ast`, the file is never imported or run);
- the header comment holds the threat model, says it is a tripwire, and names `python3 -I -c` as the only program run besides curl, tar and the core utilities
  (install.ps1 adds, on Windows only, `git --exec-path` and Git for Windows' own timeout.exe running its bash.exe by absolute path: the python3-in-Git-Bash check);
- no line of CODE (comments, printed text and here-documents left out) that runs a command: `eval`, `Invoke-Expression`/`iex`, `bash -c`, `sh -c`, `source`,
  `Start-Process`, `exec` (but the guards' `exec 3` and the one re-execution under `env -i`), a pipe to a shell, `uvx`, `pip install`, `specify init`, a call
  operator on a variable other than the python candidate and, in install.ps1 only, the one exact Git Bash call (`PS_GIT_BASH_CALL`); git is started only on the one
  exact line `PS_GIT_EXEC_LINE` of install.ps1;
- the small surface (see `surface`): only listed command words, no variable-led or quoted command word, no backtick, `trap` and `exec` only on exact lines, no executed
  here-document, and per program a table of option patterns that make it run something else (`find -exec`, `tar --to-command`, `sort --compress-program`,
  `curl -K`, any `python3` that is not `-I -c` (in install.ps1 a `'-c'` that is not `'-I', '-c'`, outside the exact Git Bash call), `export PATH=`); `$( )` bodies are scanned as code even inside a printed string; PowerShell rules are case-insensitive;
- no print statement interpolates a variable that is not on a short list of checked ones, except through `shown` / `Get-Shown`.

And ONE Python minimum for the skill's own scripts, read from every place that states it (see `PY_MIN_PLACES` and `python_minimum`): the version test and the two
messages of each installer, install.ps1's message for a Python found as `py -3` or `python` and its python3-in-Git-Bash version test, the module docstring of `scripts/sdrlib.py` and of `scripts/config-guard.py`, the helper-scripts sentence of each README. They must all
name the same version, and a place that cannot be read is a failure, never a skip. What Spec Kit itself needs (`It needs Python ...`) is another program's
requirement and is not read. A tree with no `SKILL.md` is not a skill tree (the checker's selftest runs every plug-in once on a base copy that holds only the rails'
files, no README): there the READMEs are not judged, said out loud, and the installers and the docstrings still are.

Run alone: `python3 scripts/check-consistency.py --only installer_text`.
"""

import ast
import os
import re
import sys

COPY = ("install.sh", "install.ps1", "scripts/speckit-seed.py", "scripts/sdrlib.py", "scripts/config-guard.py", "SKILL.md", "README.md", "README.pt-BR.md", "README.es.md")

INSTALLERS = ("install.sh", "install.ps1")
FORBIDDEN = (r"\beval\b", r"Invoke-Expression", r"\biex\b", r"&\s*\$(?!cand\[0\])", r"(?<!&)&(?!&)\s*\(", r"\bbash\s+-\w*c\b", r"\bsh\s+-\w*c\b", r"(?<![\w-])source\s",
             r"Start-Process", r"\bexec\s+(?!3[<>]|/usr/bin/env -i )", r"\|\s*(?:ba)?sh\b", r"\buvx\b", r"\buv\s+(?:tool|run|pip)", r"\bpip3?\s+install", r"\bspecify\s+init",
             r"^\s*\"?\$\{?SPECKIT_INSTALL_COMMAND", r"^\s*\$installCommand(?!\s*=)", r"[`(]\s*\"?\$\{?SPECKIT_INSTALL_COMMAND")
ASSIGNS = re.compile(r"^\s*(?:SPECKIT_INSTALL_COMMAND=|\$installCommand\s*=)")


def install_args(tree):
    """The string INSTALL_ARGS is assigned at module level in a parsed speckit-seed.py, or None."""
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "INSTALL_ARGS" for t in node.targets):
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                return node.value.value
    return None


def code_lines(text, powershell):
    """The lines of an installer that are code: no comment (`#`, `<# ... #>`), no printed text (`echo`, `print_*`, `Write-*`, a `cat << EOF` body, a
    `Write-Host @' ... '@` body), no assignment that builds the printed command."""
    out, here, block, py = [], None, False, False
    for ln in text.split("\n"):
        s = ln.strip()
        if py:  # the pin reader: Python source inside one single-quoted string of install.sh (install.ps1 holds it in a here-string); the shell never runs it as shell
            py = not s.endswith("'")
            continue
        if not powershell and re.match(r"PIN_READER='", s):
            py = not s.endswith("'")
            continue
        if block:
            block = "#>" not in s
            continue
        if powershell and s.startswith("<#"):
            block = "#>" not in s
            continue
        if here:
            if (powershell and s == "'@") or (not powershell and s == here):
                here = None
            continue
        m = None if powershell else re.search(r"<<\s*'?(\w+)'?\s*$", ln)
        if m:
            here = m.group(1)
            continue
        if powershell and re.search(r"@'\s*$", ln):
            here = "'@"
            continue
        if not s or s.startswith("#") or re.match(r"(?:echo|print_\w+|Write-\w+)\b", s) or ASSIGNS.match(ln):
            continue
        out.append(ln)
    return out


# The SURFACE of the installers is held small instead of guarded form by form. The rule is: the code of install.sh may START only the words of an explicit list of programs,
# builtins, keywords and its own functions (a word in command position after `if`, `while`, `;`, `&&`, `||`, `|`, `(`, `{`, `then`, `else`, `do`, `!` or a case arm; the
# bodies of `$( )` are code even inside a printed string); no command word may be a variable, a quoted string or an absolute path; no backtick; `trap` and `exec` only on
# exact lines; a here-document only for `cat`; per program a table of option patterns that make it run something else; install.ps1 may not use `&` except on `$cand[0]`,
# `specify` and the one exact Git Bash call (PS_GIT_BASH_CALL: Git for Windows' own timeout.exe running its bash.exe, both found from `git --exec-path`, on
# Windows only), may not dot-source, and has none of the PowerShell families below (matched case-insensitively). THE LIMIT, said once: this is a tripwire for an accidental
# edit; it does not try to be complete against every evasion of a shell or of PowerShell.
# The programs install.sh starts (not builtins): the list its header names under "What this installer RUNS" (a check below compares the two).
SH_PROGRAMS = frozenset("cat cp mv rm rmdir mkdir mktemp chmod find sort cmp diff head tail wc tr tar curl python3".split())
SH_WORDS = SH_PROGRAMS | frozenset("""shopt type echo printf read exit return local set unset export shift continue break
true false test cd pwd declare readonly print_status print_success print_error shown skill_version show_help fetch_release_tree local_changes archive_has_links tree_has_links cleanup
fi done case esac in for""".split())
SH_LINES = (r"trap cleanup EXIT", r"trap - EXIT", r"trap 'exit (?:130|143|129)' (?:INT|TERM|HUP)",
            r"while IFS= read -r _fn; do builtin unset -f -- \"\$_fn\"; done < <\(builtin compgen -A function\)",
            r"if \{ exec 3< /dev/tty; \} 2>/dev/null; then", r"exec 3<&-", r"cat << EOF", r"cat << 'EOF'",
            r'exec /usr/bin/env -i "\$\{_a\[@\]\}" "\$BASH" "\$_s" --sdr-clean-env "\$@"',
            r'if \[\[ "\$\{1-\}" != "--sdr-clean-env" .*; then', r'for _v in "\$\{!SDR_@\}" HOME .*; do', r'\[\[ -n "\$\{!_v\+x\}" \]\] && _a\+=\("\$_v=\$\{!_v\}"\)',
            r'_a=\(\)', r'\[\[ "\$\{1-\}" == "--sdr-clean-env" \]\] && shift')
# The one call of install.ps1 that starts a program held in a variable other than the python candidate: Git for Windows' own usr\bin\timeout.exe running its own
# bin\bash.exe (both by absolute path) on the fixed probe; its `'-c'` is bash's, and the python3 inside $probe runs `-I -c`.
PS_GIT_BASH_CALL = r"\$gitTimeout\s+@\('-k', '5', '30', \$gitBash, '--noprofile', '--norc', '-c', \$probe\)"
PS_ALLOWED_AMP = re.compile(r"&\s+(?:\$cand\[0\]\s+@|specify\s+--version|" + PS_GIT_BASH_CALL + r")")
# The one line of install.ps1 that may start git (Windows only): `git --exec-path` with an empty, closed stdin, nothing else. git is NOT a native word anywhere else.
PS_GIT_EXEC_LINE = r"\$execPath = \[string\]\(@\(\$null \| git --exec-path 2> \$null\) \| Select-Object -First 1\)"


# What the Git Bash check runs is pinned too, not only its form: every assignment in install.ps1 to one of the names below (or a foreach that rebinds one) must be one of
# these exact lines (stripped), and the lines marked once must be there exactly once. Any other assignment (a second $probe, $gitTimeout = 'curl', a shorter drop list,
# another $gitRoot) is a finding. The lines with no name keep the project folder out of the Python test and the check (the empty folder, the variable that stops cmd.exe
# from looking in the current folder, the move into it). A tripwire: a value reached some other way (Set-Variable, a scope prefix) is looked for by name too, and
# anything else is out of its reach.
PS_PROBE_LINE = r"""$probe = 'exec </dev/null >v.txt 2>/dev/null; p=$(command -v python3 2>/dev/null) || exit 93; shopt -s nocasematch; case $p in */microsoft/windowsapps/*) exit 94;; esac; /usr/bin/timeout 20 python3 -I -c ''import sys; print(sys.version)'' 2>/dev/null; r=$?; case $r in 125|126|127) exit 95;; esac; exit $r'"""
PS_ENV_DROP_LINE = "$envDropped = 'GIT_EXEC_PATH', 'BASH_ENV', 'ENV', 'SHELLOPTS', 'BASHOPTS', 'CDPATH'"
PS_PINNED = (  # (name or None, exact allowed line, must occur exactly once)
    ("probe", PS_PROBE_LINE, True), ("envDropped", PS_ENV_DROP_LINE, True),
    ("gitBash", "$gitBash = $null", True), ("gitTimeout", "$gitTimeout = $null", True),
    ("gitBash", "elseif ((Test-Path -LiteralPath $bashExe -PathType Leaf) -and (Test-Path -LiteralPath $timeoutExe -PathType Leaf)) { $gitBash = $bashExe; $gitTimeout = $timeoutExe }", True),
    ("bashExe", "$bashExe = Join-Path $gitRoot 'bin\\bash.exe'", True), ("timeoutExe", "$timeoutExe = Join-Path $gitRoot 'usr\\bin\\timeout.exe'", True),
    ("gitRoot", "$gitRoot = (Split-Path -Parent (Split-Path -Parent (Split-Path -Parent ([IO.Path]::GetFullPath($execPath.Trim()))))).TrimEnd('\\', '/')", True),
    ("neutral", "$neutral = Join-Path $Tmp ('cwd-' + [Guid]::NewGuid().ToString('N'))", True),
    (None, "New-Item -ItemType Directory -Path $neutral | Out-Null", True),
    (None, "$env:NoDefaultCurrentDirectoryInExePath = '1'", True),
    (None, "Push-Location -LiteralPath $neutral", True), (None, "if ($pushed) { Pop-Location }", True),
    (None, "$env:NoDefaultCurrentDirectoryInExePath = $noCwdKept", True))


def ps_exempt(line):
    """A PowerShell line with the exact Git Bash call, the exact `git --exec-path` line and the exact (pinned) probe taken out: what is left is judged like any other code."""
    line = re.sub(r"&\s+" + PS_GIT_BASH_CALL, "", line)
    return "" if re.fullmatch(r"\s*" + PS_GIT_EXEC_LINE + r"\s*", line) or line.strip() == PS_PROBE_LINE else line


PS_LOCATION = re.compile(r"\b(?:Set-Location|Push-Location|Pop-Location|pushd|popd|chdir)\b|(?:^|[;{(]\s*)cd\b|NoDefaultCurrentDirectoryInExePath", re.I)
PS_LOCATION_LINES = ("Push-Location -LiteralPath $neutral", "if ($pushed) { Pop-Location }", "$noCwdKept = $env:NoDefaultCurrentDirectoryInExePath",
                     "$env:NoDefaultCurrentDirectoryInExePath = '1'", "$env:NoDefaultCurrentDirectoryInExePath = $noCwdKept")


def ps_pin_findings(text):
    """The assignments to the pinned names that are not their exact lines, and the exact lines that are not there exactly once."""
    out = []
    names = "|".join(sorted({n for n, _l, _o in PS_PINNED if n}))
    allowed = {line for _n, line, _o in PS_PINNED}
    assign = re.compile(r"\$(?:script:|global:|local:|private:|variable:)?\{?(?:%s)\}?\s*(?:[-+*/]?=)(?!=)|(?:Set|New)-Variable\b[^;]*\b(?:%s)\b|foreach\s*\(\s*\$(?:%s)\b" % (names, names, names), re.I)
    lines = [ln.strip() for ln in text.split("\n")]
    for s in lines:
        if s.startswith("#") or s in allowed:
            continue
        if assign.search(s):
            out.append("%s (an assignment to a pinned name of the Git Bash check that is not its exact line)" % s[:100])
    # The project folder stays out of the Python test and the check: no other line of code changes the location or touches NoDefaultCurrentDirectoryInExePath.
    for s in (ln.strip() for ln in code_lines(text, True)):
        if s in PS_LOCATION_LINES:
            continue
        if PS_LOCATION.search(s):
            out.append("%s (a line that changes the location or NoDefaultCurrentDirectoryInExePath outside its exact lines)" % s[:100])
    for _n, line, once in PS_PINNED:
        if once and lines.count(line) != 1:
            out.append("the exact line %r is there %d times (it must be there once)" % (line[:60], lines.count(line)))
    return out


PS_SURFACE = (r"Add-Type", r"New-Object", r"Invoke-CimMethod", r"Invoke-WmiMethod", r"Invoke-Item", r"Invoke-Command", r"Invoke-RestMethod", r"Start-Job", r"Start-Process", r"Set-Alias", r"New-Alias",
              r"Import-Module", r"\[scriptblock\]", r"\[Reflection\.", r"\[Activator\]", r"ExecutionContext", r"InvokeCommand", r"\.Invoke\(", r"Process\]::Start", r"&\s*[\"'.(]",
              r"(?:^|[;{(]\s*)\.\s+[\$\"'(.\w]", r"(?:^|[;{(]\s*)\.[\\/]", r"Invoke-WebRequest(?!\s+-Uri \$Url -OutFile \$OutFile -UseBasicParsing)", r"\[Diagnostics\.", r"\[System\.Diagnostics\.")
# per program: option patterns that make it run, read or write something else than the installers use it for
OPTIONS = (("find", r"\s-(?:exec|execdir|ok|okdir|fprint0?|fprintf|fls|delete)\b"), ("tar", r"\s(?:-[A-Za-z]*[IFM][A-Za-z]*\b|--(?:use-compress-program|info-script|new-volume-script|to-command|checkpoint-action|rsh-command|rmt-command))"),
           ("sort", r"--compress-program"), ("curl", r"\s(?:-K|--config)\b"), ("python3", r"(?<![\w-])python3\s+(?!-I -c |[>&|;)<]|2>|$)"), ("export", r"export\s+(?:PATH|LD_\w+|BASH_ENV|ENV)="))
SAFE_VARS = frozenset("SKILL_NAME REPO BRANCH TARBALL_URL NEW_VERSION OLD_VERSION DEST_SHOWN DEST_Q PREFLIGHT_PATH PROJECT_Q rel dl line shown_n version bin ref scr CHANGES lock_kind 1".split())


def bodies(raw):
    """The bodies of every `$( )` in a line (innermost first), even inside a double-quoted string."""
    out = []
    work = raw
    for _ in range(5):
        found = re.findall(r"\$\(([^()]*)\)", work)
        if not found:
            break
        out += found
        work = re.sub(r"\$\(([^()]*)\)", "X", work)
    return out


def sh_words(bare):
    """The command words of one shell line after strings and tests were blanked."""
    bare = re.sub(r"\s#\s.*$", "", bare)
    if re.match(r"[A-Za-z_]\w*=\(", bare):
        return []
    bare = re.sub(r"=~.*?\]\](?=\s*(?:&&|\|\||;|then|$))", "]]", bare)
    bare = re.sub(r"\[\[.*?\]\]", " [[ ", bare)
    if bare.startswith("case ") and " in " in bare:
        bare = bare.split(" in ", 1)[1]
    bare = re.sub(r"[0-9]*[<>]+&?-?[^\s;&|()]*", " ", bare)
    arm = re.match(r"[^\s()=]+(?:\|[^\s()]+)*\)\s*", bare)
    if arm:
        bare = bare[arm.end():]
    bare = re.sub(r"^(?:echo|print_\w+|printf)\b[^;&|]*", "", bare)
    bare = re.sub(r"\b(?:if|elif|while|until|then|else|do)\b|!\s+(?=[A-Za-z_])", ";", bare)
    return [m.group(1) for m in re.finditer(r"(?:^|[;&|({]\s*|\$\(\s*)(?:[A-Za-z_]\w*=\S*\s+)*([^\s;&|(){}<>=]+)(?=[\s;&|)]|$)", bare)]


def blank(raw):
    raw = re.sub(r"\$\(\(.*?\)\)", "0", raw)  # arithmetic
    return re.sub(r"'[^']*'", "''", re.sub(r'"(?:[^"\\]|\\.)*"', '""', raw))


def surface(text, powershell):
    """The findings against the small surface (see above) in the code lines of an installer."""
    out = []
    if powershell:
        for ln in text.split("\n"):  # a `$( )` body in a double-quoted string runs: scan every line for the families, printed or not
            t = ln.strip()
            if t.startswith("#"):
                continue
            for body in bodies(t):
                out += ["%s (a $( ) body in a PowerShell string holds %r)" % (t[:80], body[:40]) for rx in PS_SURFACE if re.search(rx, body, re.I)]
    else:
        for ln in text.split("\n"):  # a here-document is judged on the raw line: code_lines drops the line that opens it and its body
            t = ln.strip()
            if not t.startswith("#") and re.search(r"(?<!<)<<-?\s*['\"]?\w+['\"]?\s*$", t) and not re.fullmatch(r"cat << '?EOF'?", t):
                out.append("%s (a here-document that is not `cat`)" % t[:100])
            if re.match(r"(?:echo|print_\w+|printf)\b", t):  # a printing line is text, but what follows it outside its quotes, and every $( ) body inside it, is code
                rest = re.sub(r"[0-9]*[<>]+&?-?[^\s;&|()]*", " ", blank(re.sub(r"\s#\s.*$", "", t)))
                rest = re.sub(r"^(?:echo|print_\w+|printf)\b[^;&|]*", "", rest)
                for m in re.finditer(r"[;&|]+\s*(?:[A-Za-z_]\w*=\S*\s+)*([^\s;&|(){}<>=]+)(?=[\s;&|)]|$)", rest):
                    if m.group(1) not in SH_WORDS | {"}"}:
                        out.append("%s (after a printing command: %r is not a listed command word)" % (t[:100], m.group(1)))
                if "`" in t.replace("\\`", ""):
                    out.append("%s (a backtick in a printing line)" % t[:100])
                for body in bodies(t):
                    for w in sh_words(blank(body)):
                        if w not in SH_WORDS:
                            out.append("%s (a $( ) body in a printed string starts %r)" % (t[:80], w))
    for ln in code_lines(text, powershell):
        raw = ln.strip()
        if powershell:
            out += ["%s (surface rule %s)" % (raw[:100], rx) for rx in PS_SURFACE if re.search(rx, raw, re.I)]
            rest = ps_exempt(raw)
            if re.search(r"'-c'", rest) and not re.search(r"'-I',\s*'-c'", rest):
                out.append("%s (a python call that is not -I -c)" % raw[:100])
            for mm in re.finditer(r"(?:^|[;{|(]\s*)([A-Za-z][\w.-]*)\b(?!\s*=)", re.sub(r"'[^']*'", "''", re.sub(r'"(?:[^"`]|`.)*"', '""', rest))):
                w = mm.group(1)
                if w.lower() not in PS_KEYWORDS and not re.fullmatch(r"[A-Z][A-Za-z]+-[A-Z][A-Za-z]+", w) and w not in PS_NATIVE:
                    out.append("%s (the word %r starts a command and is not a keyword, a cmdlet or one of the programs the installer calls)" % (raw[:100], w))
            out += ["%s (a call operator other than on the python candidate, specify --version or the exact Git Bash call)" % raw[:100] for m in re.finditer(r"(?<![>&])&(?!&)\s*\S", raw) if not PS_ALLOWED_AMP.match(raw[m.start():])]
            continue
        if "`" in raw:
            out.append("%s (a backtick substitution)" % raw[:100])
        if any(re.fullmatch(x, raw) for x in SH_LINES):
            continue
        if re.search(r"\$\{?IFS\b", raw) or re.search(r"(?:^|[;&|({]\s*)\$", re.sub(r"\s#\s.*$", "", blank(raw))):
            out.append("%s (${IFS} used as a separator, or a command word that starts with $)" % raw[:100])
        if re.search(r"\btrap\b", raw):
            out.append("%s (trap outside its exact lines)" % raw[:100])
        if re.search(r"(?<![\w-])builtin\b", raw):
            out.append("%s (builtin outside its one exact line)" % raw[:100])
        if re.search(r"(?<![\w-])exec\b", raw):
            out.append("%s (exec outside its exact lines)" % raw[:100])
        for prog, rx in OPTIONS:
            if re.search(r"(?<![\w-])" + prog + r"\b", raw) and re.search(rx, raw):
                out.append("%s (%s with an option that makes it run or read something else)" % (raw[:100], prog))
        bare = blank(re.sub(r"\s#\s.*$", "", raw))
        for body in bodies(raw):
            for w in sh_words(blank(body)):
                if w not in SH_WORDS and not re.fullmatch(r"[0-9]+", w):
                    out.append("%s (a $( ) body starts %r, which is not on the list)" % (raw[:80], w))
        for w in sh_words(bare):
            if w in ("[[", "[", "((", "-", "}", ":", "!"):
                continue
            if re.fullmatch(r"[A-Za-z_][\w.+-]*", w) is None or w not in SH_WORDS:
                out.append("%s (command word %r is not on the list, or is a variable, a quoted string or a path)" % (raw[:100], w))
    return out


def strip_calls(t, names):
    """t without every `(<name> ...)` group (balanced parentheses): what is wrapped in Get-Shown or Get-Lit is already safe to print."""
    out, i = "", 0
    while i < len(t):
        m = re.compile(r"\(\s*(?:%s)\b" % "|".join(names)).match(t, i)
        if not m:
            out += t[i]
            i += 1
            continue
        depth, j = 0, i
        while j < len(t):
            depth += (t[j] == "(") - (t[j] == ")")
            j += 1
            if depth == 0:
                break
        i = j
    return out


def print_findings(text, powershell):
    """A print statement that interpolates a variable which is not on the list of checked ones (a name from disk, a version, a path) without `shown` / `Get-Shown`."""
    out = []
    for ln in text.split("\n"):
        t = ln.strip()
        if t.startswith("#"):
            continue
        if powershell:
            for m in re.finditer(r"\b(?:Write-(?:Host|Ok|Status|Fail|Output|Warning)|throw)\b([^;}]*)", t):
                stmt = strip_calls(m.group(1), ("Get-Shown", "Get-Lit"))
                for v in re.finditer(r"\$\{?(Dest|Stage|Tmp|backup|lockPath|seeder|src|relTree|f|cwdNow|cwdReal)\b", stmt):
                    out.append("%s (a print statement carries $%s raw)" % (t[:80], v.group(1)))
            continue
        if re.match(r"(?:print_status|print_success|print_error|shown)\(\)", t):
            continue
        for m in re.finditer(r"(?<![\w-])(?:echo|print_\w+|printf(?= '[^']*\\n))\b([^;&|]*)", t):
            seg = re.sub(r"[0-9]*>>?\s*(?:&\d|\"[^\"]*\"|\S+)", "", m.group(1))
            seg = re.sub(r"\$\((?:shown|printf '%q'|printf '%s\\n' \"\$CHANGES\")[^)]*\)", "", seg)
            for v in re.finditer(r"\$\{?([A-Za-z_]\w*|[0-9@*#?!$-])", re.sub(r"'[^']*'", "", seg)):  # strings AND bare arguments: `print_status $DEST` is a print too
                if v.group(1) not in SAFE_VARS:
                    out.append("%s (a print statement interpolates $%s outside shown)" % (t[:80], v.group(1)))
    return out


PS_KEYWORDS = frozenset("if else elseif foreach try catch finally return exit function param switch while for break continue throw foreach-object where-object select-object sort-object".split())
PS_NATIVE = frozenset(("py", "python3", "python", "specify", "uv"))  # git is not here: only the exact line PS_GIT_EXEC_LINE may start it
QUOTED = re.compile(r"\"(?:[^\"\\]|\\.)*\"|'[^']*'")


def executions(text, powershell):
    """The forbidden constructs in the code lines, and in what stands OUTSIDE the quotes of the printing lines (`echo "x" | bash` prints and runs)."""
    # install.ps1 only: the one exact Git Bash call is taken out of its line before the rules run (install.sh has no such exemption)
    found = ["%s (rule %s)" % (ln.strip()[:100], rx) for ln in code_lines(text, powershell) for rx in FORBIDDEN if re.search(rx, ps_exempt(ln) if powershell else ln)]
    for ln in text.split("\n"):
        s = ln.strip()
        if re.match(r"(?:echo|print_\w+|Write-\w+)\b", s):
            bare = QUOTED.sub("", s)
            found += ["%s (rule %s, outside the quotes of a printing line)" % (s[:100], rx) for rx in FORBIDDEN if re.search(rx, bare)]
    return found


def subcommands(tree):
    """The subcommands the seeder registers with add_parser, read by ast."""
    out = set()
    for node in ast.walk(tree) if tree is not None else ():
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add_parser" and node.args and isinstance(node.args[0], ast.Constant):
            out.add(node.args[0].value)
    return out


NO_PIN = ("SPECKIT_PIN", "INSTALL_ARGS", "github/spec-kit", "import ast", "uvx ")

# Every place that states the Python minimum of the skill's own scripts: (file, what it is, pattern, where). The pattern must match exactly ONCE in its text and every
# group it captures is one statement of the version (`(3, 11)` is read as 3.11). `where` is "text" (the whole file) or "docstring" (the module docstring, read by `ast`).
PY_TEST = r"sys\.version_info >= \((\d+), ?(\d+)\)"
PY_FOUND = r"  python3: (\d+\.\d+) or later"
PY_WARNING = r"WARNING python3: not found or older than (\d+\.\d+) - Spec Kit and this skill's scripts need (\d+\.\d+) or later"
PY_FOUND_AS = r"  Python (\d+\.\d+) or later: found as '"
PY_GIT_BASH_TEST = r"\[int\]\$Matches\[1\] -eq (\d+) -and \[int\]\$Matches\[2\] -ge (\d+)\)"
PY_DOCSTRING = r"Python (\d+\.\d+) or later, standard library only"
PY_README = r"(?:Python(?: 3)? helper scripts|scripts auxiliares e[mn] Python(?: 3)?) \(Python (\d+\.\d+) (?:or later|ou posterior|o posterior),"
PY_MIN_PLACES = tuple((name, what, rx, "text") for name in INSTALLERS for what, rx in (("the version test", PY_TEST), ("the message when Python is new enough", PY_FOUND),
                                                                                      ("the warning when it is not", PY_WARNING))) + (
    ("scripts/sdrlib.py", "the docstring sentence", PY_DOCSTRING, "docstring"), ("scripts/config-guard.py", "the docstring sentence", PY_DOCSTRING, "docstring"),
    ("README.md", "the helper-scripts sentence", PY_README, "text"), ("README.pt-BR.md", "the helper-scripts sentence", PY_README, "text"),
    ("README.es.md", "the helper-scripts sentence", PY_README, "text"),
    # install.ps1 only: the message when the Python found is `py -3` or `python`, and the version test of the python3-in-Git-Bash check (Windows only)
    ("install.ps1", "the message when Python is found under another name", PY_FOUND_AS, "text"), ("install.ps1", "the python3-in-Git-Bash version test", PY_GIT_BASH_TEST, "text"))


def python_minimum(ctx):
    """(the versions read, one per statement, as (place, version); the places that could not be read, as (place, why); the README places left out
    because the tree is not a skill tree: no SKILL.md, which is the base copy of the checker's selftest)."""
    seen, unread, left_out = [], [], []
    skill_tree = os.path.isfile(os.path.join(ctx.root, "SKILL.md"))
    for rel, what, rx, where in PY_MIN_PLACES:
        place = "%s, %s" % (rel, what)
        if not skill_tree and rel.startswith("README"):
            left_out.append(place)
            continue
        text = ctx.read(*rel.split("/"))
        if text is not None and where == "docstring":
            try:
                text = ast.get_docstring(ast.parse(text), clean=False)
            except (SyntaxError, ValueError):
                text = None
        if text is None:
            unread.append((place, "the file is missing, is not UTF-8, does not parse or has no docstring"))
            continue
        hits = list(re.finditer(rx, text))
        if len(hits) != 1:
            unread.append((place, "the statement is there %d times (it must be there once)" % len(hits)))
            continue
        groups = hits[0].groups()
        seen += [(place, "%s.%s" % groups)] if rx in (PY_TEST, PY_GIT_BASH_TEST) else [(place, g) for g in groups]
    return seen, unread, left_out


def run(ctx):
    subs = subcommands(ctx.parse("scripts/speckit-seed.py"))
    ctx.check("installer_text: scripts/speckit-seed.py registers a `preflight` subcommand (what the installers point at)", "preflight" in subs, "subcommands: %s" % sorted(subs))
    for name in INSTALLERS:
        text = ctx.read(name)
        if text is None:
            ctx.check("installer_text: %s can be read" % name, False)
            continue
        ps = name.endswith(".ps1")
        found_pin = [w for w in NO_PIN if w in text] + re.findall(r"@v\d+\.\d+\.\d+", text)
        ctx.check("installer_text: %s holds no Spec Kit pin and no pin reader (the seeder is the one source; the installers point at its preflight)" % name, not found_pin, "found: %s" % found_pin)
        steps = text.split("Next steps", 1)[-1]  # what the person is told (the header comment says some of it too, and must not stand in for it)
        ctx.check("installer_text: %s points at `speckit-seed.py ... preflight`, says it installs nothing and tells the person to commit .specify/" % name,
                  "speckit-seed.py" in text and " preflight" in steps and "installs nothing" in steps and "commit .specify/" in steps and ".claude/skills/" in steps and "preflight" in subs,
                  "the text after `Next steps` lacks the pointer, `installs nothing`, `commit .specify/` or the `.claude/skills/` the preflight also needs tracked (skills-untracked), or the seeder has no `preflight`")
        header = re.split(r"set -euo pipefail|\[CmdletBinding\(\)\]", text, 1)[0]
        ctx.check("installer_text: the header of %s holds the threat model, says the scans are a tripwire and names what it runs (python3 -I -c besides curl, tar and the core utilities; install.ps1 on Windows also git --exec-path, Git's timeout.exe and bash.exe)" % name,
                  "THREAT MODEL" in header and "TRIPWIRE" in header.upper() and "-I -c" in header and "OUT of scope" in header and (not ps or all(w in header for w in ("git --exec-path", "timeout.exe", "bash.exe"))),
                  "the header comment lacks one of: THREAT MODEL, tripwire, -I -c, OUT of scope (install.ps1: git --exec-path, timeout.exe, bash.exe)")
        if not ps:
            m = re.search(r"What this installer RUNS besides the shell's own builtins: curl, tar and the core utilities \(([^;)]*);", header.replace("\n# ", " "))
            named = (set(re.findall(r"[a-z0-9]+", m.group(1))) | {"curl", "tar"}) if m else None
            ctx.check("installer_text: (P-23) the programs the header of install.sh says it RUNS are exactly the programs of the scan (SH_PROGRAMS, plus the Python version test the header names on its own)",
                      named is not None and named | {"python3"} == set(SH_PROGRAMS), "header lists: %s; scan allows: %s" % (sorted(named) if named else None, sorted(SH_PROGRAMS)))
        found = executions(text, ps)
        ctx.check("installer_text: %s has no line of code that runs a command (static: no eval, iex, call operator on the command, bash -c, pipe to a shell, uvx, specify init)" % name,
                  not found, "\n".join(found))
        extra = surface(text, ps)
        ctx.check("installer_text: %s keeps to the small surface (listed command words only; no wrapper, variable-led or quoted command word, backtick, trap, executed here-document, find -exec, tar --to-command; PowerShell: no Add-Type, New-Object, dot-sourcing, call operator beyond the three it needs)" % name,
                  not extra, "\n".join(extra))
        if ps:
            pins = ps_pin_findings(text)
            ctx.check("installer_text: install.ps1 pins what its Git Bash check runs (the exact probe, drop list, empty folder lines, NoDefaultCurrentDirectoryInExePath and location lines, and only assignments of $gitBash, $gitTimeout, $bashExe, $timeoutExe and $gitRoot; no other assignment or location change)",
                      not pins, "\n".join(pins))
        ctx.check("installer_text: the scan of %s finds code at all (a scanner that skips everything is not a pass)" % name, len(code_lines(text, ps)) > 40,
                  "%d code lines" % len(code_lines(text, ps)))
        printed = print_findings(text, ps)
        ctx.check("installer_text: no print statement of %s interpolates a variable that is not on the list of checked ones (everything else goes through shown / Get-Shown)" % name, not printed, "\n".join(printed))


    seen, unread, left_out = python_minimum(ctx)
    versions = sorted({v for _p, v in seen})
    ctx.check("installer_text: one Python minimum everywhere (the version test and the two messages of each installer, install.ps1's found-as message and Git Bash test, the docstrings of scripts/sdrlib.py and scripts/config-guard.py, the helper-scripts sentence of each README; a place that cannot be read is a failure)",
              not unread and len(versions) == 1,
              "\n".join(["versions stated: %s" % (versions or "none")] + ["%s: %s" % (p, v) for p, v in seen] + ["%s: CANNOT BE READ (%s)" % (p, why) for p, why in unread]))
    if left_out:
        ctx.check("installer_text: not a skill tree (no SKILL.md): the Python minimum of the READMEs is not judged here (%d places), the installers and the docstrings were" % len(left_out), True)


def _edit(rel, old, new):
    def go(w):
        path = os.path.join(w, rel)
        with open(path, encoding="utf-8", newline="") as fh:
            text = fh.read()
        assert text.count(old) >= 1, "plant anchor %r not found in %s" % (old[:60], rel)
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text.replace(old, new))
    return go


SURFACE_SH = (  # (form, a line that starts a command through it) - every form of the third and fourth looks, and the plain ones
    ("if X;", "if apt-get x; then true; fi"), ("while X", "while apt-get x; do break; done"), ("command X", "command apt-get x"), ("env X", "env apt-get x"), ("xargs X", "xargs apt-get x"),
    ("nohup X", "nohup apt-get x"), ("time X", "time apt-get x"), ("exec X", "exec apt-get x"), ("builtin eval", "builtin eval x"), ("eval", "eval x"), ("source", "source ./x"), ("dot", ". ./x"),
    ("dot of a process substitution", ". <(echo x)"), ("trap body", "trap 'apt-get x' EXIT"), ("backticks", "y=`apt-get x`"), ("$CMD", "$CMD arg"), ("quoted $CMD", '"$CMD" arg'),
    ("quoted word", '"apt-get" x'), ("absolute word", "/usr/bin/apt-get x"), ("bash heredoc", "bash <<EOT\nid\nEOT"), ("sh heredoc", "sh <<EOT\nid\nEOT"),
    ("find -execdir", "find . -execdir apt-get {} \\;"), ("find -exec", "find . -exec apt-get {} \\;"), ("find -ok", "find . -ok apt-get {} \\;"), ("find -okdir", "find . -okdir apt-get {} \\;"),
    ("tar --to-command", "tar --to-command=apt-get -xf x"), ("tar --use-compress-program", "tar --use-compress-program=x -xf y"), ("bare apt-get", "apt-get x"), ("brew", "brew x"), ("sudo", "sudo x"),
    ("brace group", "{ apt-get x; }"), ("subshell", "( apt-get x )"), ("command substitution", "y=$(apt-get x)"), ("pipe", "echo x | apt-get"), ("&&", "true && apt-get x"), ("||", "true || apt-get x"),
    ("negation", "! apt-get x"), ("assignment prefix", "X=1 apt-get x"), ("case arm", "case x in x) apt-get y ;; esac"), ("for body", "for i in 1; do apt-get x; done"),
    ("until", "until apt-get x; do break; done"), ("exec on a descriptor", "exec 4<> /dev/tcp/x/80"), ("nice", "nice apt-get x"), ("timeout", "timeout 1 apt-get x"), ("setsid", "setsid x"),
    ("stdbuf", "stdbuf x"), ("strace", "strace x"), ("watch", "watch x"),
    # P3-F5: the cheap true bugs of the fifth look, and the option table
    ("a $( ) body in a printed string", 'echo "$(apt-get x)"'), ("${IFS} as a separator", "apt-get${IFS}x"), ("${x} as the command word", "${x} arg"), ("a $( ) inside [[ ]]", "[[ $(apt-get x) ]] || true"),
    ("a backtick in a printed string", 'echo "`apt-get x`"'), ("find -fprint", "find . -fprint /x"), ("find -delete", "find . -delete"), ("tar -I", "tar -I apt-get -xf x"), ("tar -F", "tar -F apt-get -xf x"),
    ("tar --info-script", "tar --info-script=apt-get -xf x"), ("sort --compress-program", "sort --compress-program=apt-get x"), ("curl -K", "curl -K /x"), ("curl --config", "curl --config /x"),
    ("python3 on a script", "python3 ./x.py"), ("export PATH", "export PATH=/x:$PATH"), ("export LD_PRELOAD", "export LD_PRELOAD=/x.so"), ("a print of an unchecked variable", 'echo "$HOME"'), ("a print of $DEST as a bare argument", 'print_status $DEST'), ("a printf of a raw value", "printf '%s\\n' \"$DEST\""),
)
SURFACE_PS = (
    ("& on a quoted word", '& "apt-get" x'), ("& on a variable", "& $x"), ("& on a parenthesis", "& (Get-Command x)"), ("dot-sourcing a file", ". .\\x.ps1"), ("dot-sourcing a variable", ". $x"),
    ("Add-Type", "Add-Type -TypeDefinition x"), ("[Diagnostics.Process]::Start", "[Diagnostics.Process]::Start('x')"), ("[System.Diagnostics.Process]::Start", "[System.Diagnostics.Process]::Start('x')"),
    ("New-Object Process", "New-Object System.Diagnostics.Process"), ("Invoke-CimMethod", "Invoke-CimMethod -ClassName x"), ("Invoke-WebRequest", "Invoke-WebRequest -Uri x"), ("Invoke-Item", "Invoke-Item x"),
    ("Invoke-Command", "Invoke-Command { x }"), ("Start-Job", "Start-Job { x }"), ("Set-Alias", "Set-Alias a b"), ("[scriptblock]", "[scriptblock]::Create('x')"), (".Invoke()", "$b.Invoke()"),
    ("a bare apt-get", "apt-get x"), ("& on another command", "& specify init"), ("a bare winget", "winget x"), ("a bare choco", "choco x"),
    ("a subexpression in a printed string", 'Write-Host "$(Start-Process x)"'), (".\\x called", ".\\x"), ("[ScriptBlock] in another case", "[ScriptBlock]::Create('x')"), ("[Reflection.Assembly]::Load", "[Reflection.Assembly]::Load('x')"),
    ("[Activator]", "[Activator]::CreateInstance('x')"), ("$ExecutionContext.InvokeCommand", "$ExecutionContext.InvokeCommand.InvokeScript('x')"), ("Import-Module", "Import-Module x"), ("Invoke-WmiMethod", "Invoke-WmiMethod -Class x"),
    ("start-process in lower case", "start-process x"), ("a print of $Dest raw", 'Write-Host "$Dest"'), ("a print of $lockPath concatenated raw", "Write-Host ('x' + $lockPath)"), ("a python call that is not -I -c", "$a = @('-c', 'x')"),
)


def _insert(rel, anchor, line):
    def go(w):
        path = os.path.join(w, rel)
        with open(path, encoding="utf-8", newline="") as fh:
            text = fh.read()
        assert text.count(anchor) == 1, "plant anchor %r found %d times in %s" % (anchor[:40], text.count(anchor), rel)
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text.replace(anchor, line + "\n" + anchor))
    return go


def _surface_plants():
    """One plant per form, put before the line that prints the pinned command (a line of code that is in no branch); every fourth form again inside the uv-missing branch."""
    out = []
    for k, (form, line) in enumerate(SURFACE_SH):
        out.append(("install.sh surface: %s, unconditional" % form, _insert("install.sh", 'PROJECT_Q="$(printf \'%q\' "$PWD")"\n', line), True, "no print statement of install.sh" if form.startswith("a print") else "install.sh keeps to the small surface"))
        if k % 4 == 0:
            out.append(("install.sh surface: %s, in a branch" % form, _edit("install.sh", '; else echo "  WARNING uv: not found', "; else " + line.replace("\n", "; ") + '; echo "  WARNING uv: not found'), True, "no print statement of install.sh" if form.startswith("a print") else "install.sh keeps to the small surface"))
    for k, (form, line) in enumerate(SURFACE_PS):
        out.append(("install.ps1 surface: %s, unconditional" % form, _insert("install.ps1", "    $global:LASTEXITCODE = 0\n", "    " + line), True, "no print statement of install.ps1" if form.startswith("a print") else "install.ps1 keeps to the small surface"))
        if k % 4 == 0:
            out.append(("install.ps1 surface: %s, in a branch" % form, _edit("install.ps1", "    else { Write-Host '  WARNING uv: not found", "    else { " + line + "; Write-Host '  WARNING uv: not found"), True, "no print statement of install.ps1" if form.startswith("a print") else "install.ps1 keeps to the small surface"))
    return out


def _minimum_plants():
    """Every place that states the Python minimum moved to another number, one place deleted, and what is NOT a place (Spec Kit's own requirement) moved."""
    only = "one Python minimum everywhere"
    return [
        ("python minimum: the version test of install.sh tests another version", _edit("install.sh", "sys.version_info >= (3, 11)", "sys.version_info >= (3, 9)"), True, only),
        ("python minimum: the message of install.sh when Python is new enough names another version", _edit("install.sh", 'echo "  python3: 3.11 or later"', 'echo "  python3: 3.12 or later"'), True, only),
        ("python minimum: the warning of install.sh says 'older than' another version", _edit("install.sh", "older than 3.11 - Spec Kit and this skill's scripts need", "older than 3.10 - Spec Kit and this skill's scripts need"), True, only),
        ("python minimum: the warning of install.sh says the scripts need another version", _edit("install.sh", "this skill's scripts need 3.11 or later", "this skill's scripts need 3.12 or later"), True, only),
        ("python minimum: the version test of install.ps1 tests another version", _edit("install.ps1", "sys.version_info >= (3, 11)", "sys.version_info >= (3, 12)"), True, only),
        ("python minimum: the message of install.ps1 when Python is new enough names another version", _edit("install.ps1", "Write-Host '  python3: 3.11 or later'", "Write-Host '  python3: 3.12 or later'"), True, only),
        ("python minimum: the warning of install.ps1 says 'older than' another version", _edit("install.ps1", "older than 3.11 - Spec Kit and this skill's scripts need", "older than 3.9 - Spec Kit and this skill's scripts need"), True, only),
        ("python minimum: the warning of install.ps1 says the scripts need another version", _edit("install.ps1", "this skill's scripts need 3.11 or later", "this skill's scripts need 3.10 or later"), True, only),
        ("python minimum: the docstring of scripts/sdrlib.py names another version", _edit("scripts/sdrlib.py", "Python 3.11 or later, standard library only (ctypes on native Windows; those paths are tested by scripts/check-windows.py). A script", "Python 3.10 or later, standard library only (ctypes on native Windows; those paths are tested by scripts/check-windows.py). A script"), True, only),
        ("python minimum: the docstring of scripts/config-guard.py names another version", _edit("scripts/config-guard.py", "Python 3.11 or later, standard library only (and sdrlib", "Python 3.10 or later, standard library only (and sdrlib"), True, only),
        ("python minimum: README.md names another version", _edit("README.md", "(Python 3.11 or later, standard library only)", "(Python 3.12 or later, standard library only)"), True, only),
        ("python minimum: README.pt-BR.md names another version", _edit("README.pt-BR.md", "(Python 3.11 ou posterior, ", "(Python 3.10 ou posterior, "), True, only),
        ("python minimum: README.es.md names another version", _edit("README.es.md", "(Python 3.11 o posterior, ", "(Python 3.9 o posterior, "), True, only),
        ("python minimum: the statement deleted from one README (a place that cannot be read)", _edit("README.es.md", "(Python 3.11 o posterior, solo", "(solo"), True, only),
        ("python minimum: the statement deleted from the docstring of scripts/sdrlib.py", _edit("scripts/sdrlib.py", "Python 3.11 or later, standard library only (ctypes on native Windows; those paths are tested by scripts/check-windows.py). A script", "Standard library only (ctypes on native Windows; those paths are tested by scripts/check-windows.py). A script"), True, only),
        ("python minimum: the message deleted from install.ps1", _edit("install.ps1", "    if ($pyOk -and $pyWord -eq 'python3') { Write-Host '  python3: 3.11 or later' }\n    elseif ($pyOk)", "    if ($pyOk)"), True, only),
        ("python minimum: the message of install.ps1 for a Python found as py -3 or python names another version", _edit("install.ps1", "\"  Python 3.11 or later: found as '\"", "\"  Python 3.12 or later: found as '\""), True, only),
        ("python minimum: the python3-in-Git-Bash test of install.ps1 accepts another version", _edit("install.ps1", "[int]$Matches[1] -eq 3 -and [int]$Matches[2] -ge 11)", "[int]$Matches[1] -eq 3 -and [int]$Matches[2] -ge 10)"), True, only),
        ("python minimum: what Spec Kit itself needs moves to another version (another program's requirement: must pass)", _edit("install.sh", "It needs Python 3.11 or later and uv.", "It needs Python 3.12 or later and uv."), False, None),
    ]


def plants(ctx):
    return _plants(ctx) + _surface_plants() + _minimum_plants()


def _plants(ctx):
    sh_anchor = 'PROJECT_Q="$(printf \'%q\' "$PWD")"\n'
    ps_anchor = "    $global:LASTEXITCODE = 0\n"
    return [
        ("install.sh: a pin literal printed again (a command with @v1.4.1)", _insert("install.sh", sh_anchor, "echo \"uvx --from git+https://github.com/github/spec-kit@v1.4.1 specify init\""), True, "holds no Spec Kit pin"),
        ("install.ps1: a pin literal printed again", _insert("install.ps1", ps_anchor, "    Write-Host 'x@v1.4.1'"), True, "holds no Spec Kit pin"),
        ("install.sh: the pin reader back (SPECKIT_PIN named)", _insert("install.sh", sh_anchor, "SPECKIT_PIN=\"\""), True, "holds no Spec Kit pin"),
        ("install.ps1: the pin reader back (import ast in a here-string line)", _insert("install.ps1", ps_anchor, "    $reader = 'import ast'"), True, "holds no Spec Kit pin"),
        ("install.sh: the pointer names another script", _edit("install.sh", "python3 ${PREFLIGHT_PATH} preflight --root ${PROJECT_Q}", "python3 ${PREFLIGHT_PATH} --root ${PROJECT_Q}"), True, "points at"),
        ("install.ps1: the pointer names another script", _edit("install.ps1", '" preflight --root "', '" status --root "'), True, "points at"),
        ("the seeder no longer has a preflight subcommand", _edit("scripts/speckit-seed.py", 'add_parser("preflight"', 'add_parser("preflite"'), True, "registers a `preflight`"),
        ("install.sh: the commit .specify/ sentence dropped", _edit("install.sh", "commit .specify/ (the pipeline's", "keep .specify/ (the pipeline's"), True, "points at"),
        ("install.ps1: the commit .specify/ sentence dropped", _edit("install.ps1", "commit .specify/ (the pipeline's", "keep .specify/ (the pipeline's"), True, "points at"),
        ("install.sh: the skills the preflight also needs tracked are no longer named (P-F24)", _edit("install.sh", "and the Spec Kit skills under .claude/skills/ (a skill", "and the Spec Kit skills (a skill"), True, "points at"),
        ("install.ps1: the skills the preflight also needs tracked are no longer named (P-F24)", _edit("install.ps1", "and the Spec Kit skills under .claude/skills/ (a skill", "and the Spec Kit skills (a skill"), True, "points at"),
        ("install.sh: the preflight no longer said to install nothing", _edit("install.sh", "and what else is missing, and installs nothing.", "and what else is missing."), True, "points at"),
        ("install.sh: the threat model dropped from the header", _edit("install.sh", "# THREAT MODEL.", "# NOTE."), True, "threat model"),
        ("install.sh: the 'OUT of scope' sentence dropped from the header", _edit("install.sh", "maintainer is OUT of scope", "maintainer is considered"), True, "threat model"),
        ("install.ps1: the 'OUT of scope' sentence dropped from the header", _edit("install.ps1", "maintainer is OUT of scope", "maintainer is considered"), True, "threat model"),
        ("install.ps1: the tripwire sentence dropped from the header", _edit("install.ps1", "TRIPWIRE against", "guard against"), True, "threat model"),
        ("install.sh: the printed text passed to eval", _insert("install.sh", sh_anchor, 'eval "$PROJECT_Q"'), True, "install.sh has no line of code"),
        ("install.sh: a printed variable piped to a shell", _insert("install.sh", sh_anchor, 'echo "$PROJECT_Q" | bash'), True, "install.sh has no line of code"),
        ("install.sh: a bare uvx call", _insert("install.sh", sh_anchor, "uvx --from x specify"), True, "install.sh has no line of code that runs"),
        ("install.ps1: the call operator on a variable", _insert("install.ps1", ps_anchor, "    & $installCommand"), True, "install.ps1 has no line of code"),
        ("install.ps1: Invoke-Expression in a try/catch", _insert("install.ps1", ps_anchor, "    try { Invoke-Expression $x } catch { }"), True, "install.ps1 has no line of code"),
        ("install.ps1: a `git clone` in the Windows branch (git is allowed only on its exact --exec-path line)",
         _edit("install.ps1", "        $gitWhy = 'git was not found on PATH'\n", "        $gitWhy = 'git was not found on PATH'\n        git clone x *> $null\n"), True, "install.ps1 keeps to the small surface"),
        ("install.ps1: the probe runs a `git clone` first (what $probe holds is pinned)", _edit("install.ps1", "2>/dev/null; p=$(command -v python3", "2>/dev/null; git clone x; p=$(command -v python3"), True, "pins what its Git Bash check runs"),
        ("install.ps1: a foreach that rebinds $gitTimeout", _edit("install.ps1", "            $bashOut = @()\n", "            foreach ($gitTimeout in @('curl')) { }\n            $bashOut = @()\n"), True, "pins what its Git Bash check runs"),
        ("install.ps1: $gitRoot reassigned", _edit("install.ps1", "                    $rootReal = Get-Real $gitRoot\n", "                    $gitRoot = 'E:\\x'\n                    $rootReal = Get-Real $gitRoot\n"), True, "pins what its Git Bash check runs"),
        ("install.ps1: NoDefaultCurrentDirectoryInExePath no longer set (cmd.exe may look in the project folder)", _edit("install.ps1", "    $env:NoDefaultCurrentDirectoryInExePath = '1'\n", ""), True, "pins what its Git Bash check runs"),
        ("install.ps1: the Python test and the check run from the project folder (Push-Location to .)", _edit("install.ps1", "    Push-Location -LiteralPath $neutral\n", "    Push-Location -LiteralPath .\n"), True, "pins what its Git Bash check runs"),
        ("install.ps1: the empty folder is not made", _edit("install.ps1", "    New-Item -ItemType Directory -Path $neutral | Out-Null\n", ""), True, "pins what its Git Bash check runs"),
        ("install.ps1: NoDefaultCurrentDirectoryInExePath set to $null after its pinned line", _edit("install.ps1", "    $env:NoDefaultCurrentDirectoryInExePath = '1'\n", "    $env:NoDefaultCurrentDirectoryInExePath = '1'\n    $env:NoDefaultCurrentDirectoryInExePath = $null\n"), True, "pins what its Git Bash check runs"),
        ("install.ps1: Pop-Location right after the pinned Push-Location", _edit("install.ps1", "    Push-Location -LiteralPath $neutral\n", "    Push-Location -LiteralPath $neutral\n    Pop-Location\n"), True, "pins what its Git Bash check runs"),
        ("install.ps1: Set-Location back to the installer's folder before the check", _edit("install.ps1", "    $pushed = $true\n", "    $pushed = $true\n    Set-Location -LiteralPath $PSScriptRoot\n"), True, "pins what its Git Bash check runs"),
        ("install.ps1: $variable:gitTimeout assigned", _edit("install.ps1", "            $bashOut = @()\n", "            $variable:gitTimeout = 'curl'\n            $bashOut = @()\n"), True, "pins what its Git Bash check runs"),
        ("install.ps1: $gitTimeout reassigned to curl before the call", _edit("install.ps1", "            $bashOut = @()\n", "            $gitTimeout = 'curl'\n            $bashOut = @()\n"), True, "pins what its Git Bash check runs"),
        ("install.ps1: a second assignment of $probe", _edit("install.ps1", "            $bashOut = @()\n", "            $probe = 'id'\n            $bashOut = @()\n"), True, "pins what its Git Bash check runs"),
        ("install.ps1: the environment drop list reduced to one name", _edit("install.ps1", "$envDropped = 'GIT_EXEC_PATH', 'BASH_ENV', 'ENV', 'SHELLOPTS', 'BASHOPTS', 'CDPATH'", "$envDropped = 'GIT_EXEC_PATH'"), True, "pins what its Git Bash check runs"),
        ("install.ps1: $timeoutExe pointed at another program", _edit("install.ps1", "$timeoutExe = Join-Path $gitRoot 'usr\\bin\\timeout.exe'", "$timeoutExe = Join-Path $gitRoot 'mingw64\\bin\\curl.exe'"), True, "pins what its Git Bash check runs"),
        ("install.ps1: a `git config --global` anywhere", _insert("install.ps1", ps_anchor, "    git config --global core.hooksPath x"), True, "install.ps1 keeps to the small surface"),
        ("install.ps1: a python3 '-c' appended to the exact Git Bash call line",
         _edit("install.ps1", "'-c', $probe) *> $null; $bashRc", "'-c', $probe) *> $null; python3 '-c' 'import sys'; $bashRc"), True, "install.ps1 keeps to the small surface"),
        ("install.sh: the Git Bash call operator of install.ps1 planted in install.sh (no line of code rule)", _insert("install.sh", sh_anchor, "& $gitTimeout x"), True, "install.sh has no line of code"),
        ("install.sh: the Git Bash call operator of install.ps1 planted in install.sh (small surface)", _insert("install.sh", sh_anchor, "& $gitTimeout x"), True, "install.sh keeps to the small surface"),
        ("install.ps1: the header (and the code) no longer name Git's timeout.exe", _edit("install.ps1", "timeout.exe", "timeout"), True, "threat model"),
        ("install.ps1: the python3-in-Git-Bash check runs a bare `bash` (found on PATH, which can be WSL's launcher) instead of Git's own bash.exe",
         _edit("install.ps1", "'30', $gitBash, '--noprofile'", "'30', 'bash', '--noprofile'"), True, "install.ps1 keeps to the small surface"),
        ("install.ps1: the python3-in-Git-Bash check calls `bash` from PATH directly, without Git's timeout.exe",
         _edit("install.ps1", "& $gitTimeout @('-k', '5', '30', $gitBash, '--noprofile', '--norc', '-c', $probe)", "bash --noprofile --norc -c $probe"), True, "install.ps1 keeps to the small surface"),
        ("install.sh: everything after set -e hidden in an unterminated here-document (the scan would see no code)", _edit("install.sh", "set -euo pipefail\n", "set -euo pipefail\ncat << 'ZZ'\n"), True, "finds code at all"),
        ("(P-23) the header names gzip again (a program the installer never runs)", _edit("install.sh", "(cp, mv, rm, rmdir, mkdir,", "(gzip, cp, mv, rm, rmdir, mkdir,"), True, "exactly the programs of the scan"),
        ("(P-23) the header forgets rmdir (the installer does run it)", _edit("install.sh", "(cp, mv, rm, rmdir, mkdir,", "(cp, mv, rm, mkdir,"), True, "exactly the programs of the scan"),
        ("a comment and printed text that name eval and iex (must pass)", _edit("install.sh", "# What this installer RUNS besides the shell's", "# never eval, never iex: What this installer RUNS besides the shell's"), False, None),
        ("a change of text that is none of the above (must pass)", _edit("install.sh", "# What this installer RUNS besides the shell's", "# (and nothing else) What this installer RUNS besides the shell's"), False, None),
    ]


def main(argv):
    root = os.getcwd()

    class C:
        total = failed = 0

        def __init__(self):
            self.root = root

        def read(self, *parts):
            try:
                with open(os.path.join(root, *parts), encoding="utf-8", newline="") as fh:
                    return fh.read()
            except (OSError, UnicodeDecodeError):
                return None

        def parse(self, rel):
            text = self.read(*rel.split("/"))
            try:
                return ast.parse(text) if text is not None else None
            except SyntaxError:
                return None

        def check(self, name, ok, detail=""):
            C.total += 1
            C.failed += 0 if ok else 1
            print(("  ok   " if ok else "  FAIL ") + name + ("" if ok or not detail else "\n         " + detail))

    run(C())
    print("%d checks, %d failed" % (C.total, C.failed))
    return 1 if C.failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
