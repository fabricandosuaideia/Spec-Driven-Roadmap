<#
.SYNOPSIS
    Installs the spec-driven-roadmap Claude Code skill on Windows.

.DESCRIPTION
    Downloads SKILL.md + references/ + scripts/ and installs them into
    .claude\skills\spec-driven-roadmap\ in the current directory, or into
    $HOME\.claude\skills\spec-driven-roadmap\ with -Global.

    Uses only built-in PowerShell cmdlets - no curl, tar, bash, WSL or Git Bash
    required; on Windows it also uses Git for Windows' own bash.exe, when present, to
    check python3. Requires PowerShell 5.1 or later (ships with Windows 10+).

    THREAT MODEL. This installer is written by the maintainer. Its hostile inputs are (a) the project folder it runs in (a cloned repository: file and folder names, the
    SKILL.md frontmatter and the user-modified files of an installed copy), (b) the release archive (only the files the release lists are installed) and (c) the environment (PATH,
    environment variables). A hostile maintainer is OUT of scope: the static scan (scripts/invariants/installer_text.py) and the sentinel stubs (scripts/check-installers.py) are a
    TRIPWIRE against someone adding a command by accident, not a proof against an editor who means harm.

    What this installer RUNS besides those cmdlets: a Python (`py -3`, `python3` or `python`) with `-I -c` to test that it is 3.11 or later (-I is isolated mode: the current
    folder and PYTHON* variables are ignored), never a candidate that Get-Command finds in WindowsApps (the Microsoft Store's alias, or a Store Python's), which it tells by
    the path text (a PATH entry written in 8.3 form or reached through a link can escape that test, and so can an alias or function named python3 in the session, which
    the call runs before any program while the test judges the first program found); on Windows only, `git --exec-path`, then Git for Windows' own `<git root>\usr\bin\timeout.exe` running its
    `<git root>\bin\bash.exe` (both by absolute path, `<git root>` being the third parent of `git --exec-path`, never a `bash` from PATH; a git root under the
    Windows folder or WindowsApps, a drive root, or one inside the current folder or the installed copy is not used; the exec path must be absolute) to see whether
    `python3` starts Python 3.11 or later in Git Bash, the shell Claude Code runs commands in there. git, timeout.exe and bash run with GIT_EXEC_PATH, BASH_ENV, ENV,
    SHELLOPTS, BASHOPTS, CDPATH and every exported bash function (BASH_FUNC_*) removed from their environment; the probe runs `python3 -I -c` under Git's
    `/usr/bin/timeout`, and never runs a `python3` found in WindowsApps (the Microsoft Store's shortcut, or a Store Python's alias), which it tells by the path text
    `command -v` prints (a PATH entry written in 8.3 form or reached through a link can escape that test). The Python test and this check run from a new empty folder
    of the installer's temporary folder, with NoDefaultCurrentDirectoryInExePath=1, so a cmd.exe shim (pyenv-win's) never runs a program of the project folder. It reads no Spec Kit pin, runs no `specify` and prints no install command: the seeder's preflight does, and the person runs it.
    Nothing is run from the folder you are in: PATH entries that are not absolute paths, the current folder and anything inside it, and anything inside the installed copy are dropped from PATH
    before any program is looked up (the current folder by resolved path and, on Windows, by local spelling: a share or a mapped drive of the same folder; NOT covered: a `subst` drive, another computer's share reached under two host names (a NAS alias, DFS), the \\?\Volume{GUID}\ and \\?\GLOBALROOT\ forms, a volume mounted in a folder, a share or path that re-exports this computer's folder (`\\wsl.localhost\<distro>\mnt\c\...`, a WebDAV DavWWWRoot loopback), and, with a warning, a share of this computer by name when its list of shares cannot be read, a mapped drive when the drives cannot be listed or its share is not known; the installed copy by its full path as text), and the six named PYTHON* variables (PYTHONPATH, PYTHONSTARTUP, PYTHONHOME, PYTHONUSERBASE, PYTHONINSPECT, PYTHONWARNINGS) are removed. Start it with `powershell -NoProfile -File install.ps1` (the script relaunches nothing;
    -NoProfile keeps your profile, which is also code, out of it; PowerShell has no exported functions to clear). No path, folder name, version or archive text is printed except through
    Get-Shown (printable ASCII only) or after a strict pattern, and none is put into a command string, Invoke-Expression or a script block. A folder ABOVE the installed copy that is a symbolic link is refused for a project install; with -Global ~\.claude and ~\.claude\skills may be links only when they lead
    inside $HOME. Get-Shown replaces each UTF-16 unit that is not printable ASCII with one `?` (install.sh replaces each BYTE: the same text shows more `?` there for a non-ASCII
    name; both are for the eye only and never put in a command). An unknown option prints the usage and exits 2 (-Help or -h prints it and exits 0), as install.sh does. Two installs on one folder are refused (a lock
    folder beside it); an interrupted install puts the old copy back.

.PARAMETER Help
    Print the usage and stop (also -h).

.PARAMETER Global
    Install to $HOME\.claude\skills\ instead of the current project.

.PARAMETER Force
    Overwrite an existing install without prompting.

.PARAMETER Diff
    With the list of changed files, also print what each one changed (the lines that differ from the release, at
    most 80 per file) - the way to learn what a local patch was for.

.PARAMETER Check
    Change nothing: print the installed version, the available one, and which files of the installed copy differ
    from the release it claims to be.

.EXAMPLE
    irm https://raw.githubusercontent.com/fabricandosuaideia/Spec-Driven-Roadmap/main/install.ps1 | iex

.EXAMPLE
    # With parameters, the piped form cannot take arguments - download first:
    irm https://raw.githubusercontent.com/fabricandosuaideia/Spec-Driven-Roadmap/main/install.ps1 -OutFile install.ps1
    .\install.ps1 -Global -Force
#>
[CmdletBinding()]
param(
    [switch]$Global,
    [switch]$Force,
    [switch]$Check,
    [switch]$Diff,
    [Alias('h')][switch]$Help,
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$Rest
)

$ErrorActionPreference = 'Stop'

# Nothing from the folder the person is in, or from their environment, may run: no PYTHON* variables here, and a PATH of absolute entries only (cleaned below, once $Dest is known).
foreach ($v in 'PYTHONPATH', 'PYTHONSTARTUP', 'PYTHONHOME', 'PYTHONUSERBASE', 'PYTHONINSPECT', 'PYTHONWARNINGS') { Remove-Item -LiteralPath "Env:$v" -ErrorAction SilentlyContinue }

$Repo      = 'fabricandosuaideia/Spec-Driven-Roadmap'
$Branch    = if ($env:SDR_BRANCH) { $env:SDR_BRANCH } else { 'main' }
$SkillName = 'spec-driven-roadmap'
# Where the release archives live. Only tests change it (a file:// folder), so nothing here needs the network.
$ArchiveBase = if ($env:SDR_ARCHIVE_BASE) { $env:SDR_ARCHIVE_BASE } else { "https://github.com/$Repo/archive/refs" }
if ($Branch -cnotmatch '^[0-9A-Za-z._/-]{1,100}\z') { Write-Host 'SDR_BRANCH holds a character this installer does not accept (letters, digits and . _ / - only).'; exit 1 }
if ($ArchiveBase -cnotmatch '^(?:(?:https|file)://[0-9A-Za-z._/-]{1,300}|file:///[A-Za-z]:/[0-9A-Za-z._/-]{0,300})\z') { Write-Host 'SDR_ARCHIVE_BASE is not an https:// or file:// address of plain characters (letters, digits and . _ / - only).'; exit 1 }

# The skill is these files and nothing else. Used to validate the download
# before anything on disk is touched.
$RequiredScripts = @('convert-to-multi.py', 'check-roadmap.py', 'measure-agents.py', 'feature-brief.py', 'status-block.py', 'write-agents.py', 'plan-pipeline.py', 'roadmap-pipeline.js', 'manager-pipeline.js', 'triage-probe.py', 'record-barrier.py', 'bench-gate.py', 'test-edit-guard.py', 'config-guard.py', 'sdrlib.py', 'gate-run.py', 'speckit-gate.py', 'speckit-seed.py', 'hardware-probe.py', 'bench-workers.py', 'gate-facts.py', 'destructive-scan.py', 'lessons.py')
$RequiredRefs = @(
    'scope-phase.md',
    'index-phase.md',
    'decompose-phase.md',
    'seed-phase.md',
    'handover-prompt.md',
    'loop.md',
    'upgrade-project.md',
    'upgrade-notes.md',
    'manager-mode.md',
    'speckit-cycle.md',
    'verifier.md',
    'constitution-principles.md',
    'lessons.md',
    'browser-walk.md'
)

# Text that came from a name on disk or a program's output, made safe for a terminal: only printable ASCII (and a tab) survives; every other character
# (a control, an escape, a C1 character, a bidi mark, a byte-order mark, a non-ASCII name) is dropped, exactly as install.sh does.
function Get-Shown     { param([string]$t) return ($t -replace '[^\x20-\x7e]', '?') }
function Write-Status  { param($m) Write-Host "-> $m" }
function Write-Ok      { param($m) Write-Host "OK $m" -ForegroundColor Green }
function Write-Fail    { param($m) Write-Host "ERROR $m" -ForegroundColor Red }
# The usage, as install.sh prints it; the exit code is 0 for -Help and 2 for an unknown option (install.sh's codes).
function Show-Help {
    param([int]$Code)
    Write-Host @'
Usage: install.ps1 [OPTIONS]

Install the spec-driven-roadmap Claude Code skill.

Options:
    -Global       Install to ~\.claude\skills\spec-driven-roadmap\
                  (default: .\.claude\skills\spec-driven-roadmap\)
    -Force        Overwrite an existing install without prompting
    -Check        Change nothing: print the installed version, the available one, and
                  which files of the installed copy differ from the release it claims to be
    -Diff         With the list of changed files, also print what each one changed
                  (at most 80 lines per file)
    -h, -Help     Show this help message
'@
    exit $Code
}
if ($Help -or $Rest -contains '--help') { Show-Help 0 }
if ($Rest) { Write-Fail ("Unknown option: " + (Get-Shown ([string]$Rest[0]))); Show-Help 2 }

# ---------------------------------------------------------------------------
# Read the version out of a SKILL.md frontmatter, which carries it as an
# indented, QUOTED scalar:
#
#     metadata:
#       version: "3.5.0"
#
# so the quotes have to come off. Plain -match over the lines, nothing that
# needs PowerShell 7. A SKILL.md predating the field - or one that cannot be
# read - degrades to 'unknown' rather than throwing: $ErrorActionPreference is
# 'Stop', so an unguarded Get-Content would abort the whole install, and a
# missing version line is no reason to refuse to install.
# ---------------------------------------------------------------------------
function Get-SkillVersion {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) { return 'unknown' }
    try { $lines = Get-Content -LiteralPath $Path } catch { return 'unknown' }
    if (-not $lines) { return 'unknown' }
    $inFrontmatter = $false
    foreach ($line in $lines) {
        if ($null -eq $line) { continue }
        # TrimEnd() so a CRLF checkout does not smuggle a stray \r into the
        # version string and make every comparison differ.
        $line = $line.TrimEnd()
        if ($line -eq '---') {
            if ($inFrontmatter) { break }
            $inFrontmatter = $true
            continue
        }
        if ($inFrontmatter -and $line -match '^\s*version:\s*"?([^"\s]+)') { $v = $Matches[1]; if ($v -cmatch '^[0-9A-Za-z.+-]{1,32}\z') { return $v } else { return 'unknown' } }  # anything but a short plain word is "unknown", never printed and never put in a URL
    }
    return 'unknown'
}

# The current folder as a file system path: a folder on a share is a provider-qualified location (Microsoft.PowerShell.Core\FileSystem::\\server\share\...), whose .Path is longer than FullName.
$herePath = (Get-Location).Path
if ((Get-Location).Provider.Name -eq 'FileSystem') { $herePath = (Get-Location).ProviderPath }
if ($Global) {
    $Dest = Join-Path $HOME ".claude\skills\$SkillName"
} else {
    $Dest = Join-Path $herePath ".claude\skills\$SkillName"
}

$DestShown = Get-Shown $Dest
# The PATH keeps an entry only when it is rooted, is not the current folder (compared by RESOLVED identity: `.`, a doubled separator, `sub\..` and a link to it are the
# same folder) and is not inside the installed copy. EVERY part of a path is resolved, from its root, as install.sh's `cd -P` does: a part that is a link (a junction or a
# symbolic link) is followed to its final target, whose own path is resolved part by part in turn, before the next part. On PowerShell 7 a link is followed by
# ResolveLinkTarget, and the TEXT it reached (a relative target joined to the link's folder, `..` left in: ToString, never FullName, which collapses `..` as text) is
# resolved part by part; Windows PowerShell 5.1 (.NET Framework) has no such method, so there its Target is followed, a relative one against the link's folder. ONE bound for
# the whole path, every part and every target included: at most 16 link steps (on PowerShell 7 one ResolveLinkTarget call is one step). On Windows a part is looked up by listing its folder (Windows PowerShell 5.1's listing also
# matches an 8.3 short name, PROGRA~1, and gives the long one; whether PowerShell 7's does is not measured, and a part the listing does not match exactly once is $null), and
# `.` and `..` are taken out of the text first, as Win32 does; on POSIX a `..` goes to the parent of the folder resolved so far, never a textual collapse (cd -P's answer, and
# the path a program found there is started by); on POSIX a part holding `\` is $null (PowerShell would read it as a separator). The current folder is given as its
# ProviderPath, the file system path of any PowerShell drive (P:\sub, proj:\sub) or provider-qualified location (Microsoft.PowerShell.Core\FileSystem::\\server\share, what
# Set-Location to a share gives); for any other caller a drive name of two letters or more, or a `::`, is turned into its file system path here (a one-letter name is a
# Windows drive letter to .NET). A path that cannot be resolved is $null, and the guard FAILS CLOSED on it: a PATH entry
# that cannot be resolved is dropped, and a current folder that cannot be resolved stops the installer. A spelling of the same folder that no link explains (a share, a mapped
# network drive, a \\?\ form) is not seen by Get-Real: Get-LocalForm below rewrites it as the local drive path, and the PATH filter compares that too.
# ONE folder can have several spellings on Windows that no link explains: an administrative share of this computer (\\localhost\C$\p, \\<this computer>\C$\p,
# \\127.0.0.1\C$\p), a share this computer offers (\\<host>\<share>\...), a mapped network drive (Z:\ for \\<host>\C$\p) and the \\?\ and \\.\ forms (\\?\C:\p,
# \\?\UNC\<host>\C$\p). Get-LocalForm rewrites such a path as a local drive path (text only; Get-Real then resolves it). The host name is never read: a share named
# C$ (or named like a share of this computer) of ANY host is read as this computer's, which can only drop more from PATH (a current folder on another computer's share
# keeps working; when its local form happens to exist here, \\otherpc\C$\ being C:\, PATH entries inside that local folder are dropped too, which can only make the
# prerequisite report say a program is missing). It returns $null, and the guard FAILS CLOSED (the entry is dropped, a current folder stops the installer), only after
# 8 rewrites (a drive mapped to a share of itself). A read that fails never stops the install: one warning line says so and the path is taken as itself (unchanged)
# when this computer's drives could not be listed, for a network drive whose share is not known (no DisplayRoot), and for a share name when this computer's list of
# shares could not be read or named no folder (none of its entries has a drive-letter path). NOT covered: a drive made by `subst` (no cmdlet maps it back to its folder); another computer's share reached under two host names (a NAS
# alias, a DFS path: the host name is never read, so the two spellings stay apart); the \\?\Volume{GUID}\ and \\?\GLOBALROOT\ forms; a volume mounted in a folder (one more
# spelling no link explains); a share or path that re-exports this computer's folder under another name (`\\wsl.localhost\<distro>\mnt\c\...`, a WebDAV
# DavWWWRoot loopback); and, each with its warning line, the three reads above that fail. The drive tables are read once, on Windows only, before the
# current folder is resolved: Get-PSDrive (the DisplayRoot of a network drive) and [IO.DriveInfo] (which letters are network drives). This computer's list of shares
# (the CIM class Win32_Share) is read only when a path names a share that is not an administrative one, once. None of them runs a program.
$NetDrives = @{}
$LocalShares = $null
$NoRootSaid = $false
if (($PSVersionTable.PSEdition -eq 'Desktop') -or $IsWindows) {
    $netShown = @{}
    try {
        foreach ($d in @(Get-PSDrive -PSProvider FileSystem -ErrorAction SilentlyContinue)) { if ($d.Name -match '^[A-Za-z]\z' -and [string]$d.DisplayRoot -match '^\\\\[^\\]') { $netShown[$d.Name.ToUpperInvariant()] = [string]$d.DisplayRoot } }
        foreach ($v in @([IO.DriveInfo]::GetDrives())) { if ([string]$v.DriveType -eq 'Network') { $letter = $v.Name.Substring(0, 1).ToUpperInvariant(); $NetDrives[$letter] = $netShown[$letter] } }
    } catch { $NetDrives = @{}; Write-Host '  WARNING the drives of this computer could not be listed: a mapped network drive is taken as itself, so a folder reached through it is not recognised as the local folder it may be, and a program there may stay on PATH.' }
}
function Get-LocalForm {
    param([string]$p)
    for ($n = 0; $n -lt 8; $n++) {
        $p = $p -replace '^(?:[\\/]{2}[?.][\\/]|\\\?\?\\)(?=[A-Za-z]:)', '' -replace '^(?:[\\/]{2}[?.]|\\\?\?)[\\/]UNC[\\/]', '\\'
        if ($p -match '^([A-Za-z]):(?:[\\/](.*))?\z') {
            $letter = $Matches[1].ToUpperInvariant(); $rest = [string]$Matches[2]
            if (-not $script:NetDrives.ContainsKey($letter)) { return $p }
            if (-not $script:NetDrives[$letter]) {
                if (-not $script:NoRootSaid) { $script:NoRootSaid = $true; Write-Host '  WARNING a network drive whose share is not known (no DisplayRoot) is taken as itself: a folder reached through it is not recognised as the local folder it may be, and a program there may stay on PATH.' }
                return $p
            }
            $p = $script:NetDrives[$letter].TrimEnd('\', '/') + '\' + $rest
            continue
        }
        if ($p -match '^[\\/]{2}[^\\/]+[\\/]([^\\/]+)(?:[\\/](.*))?\z') {
            $share = $Matches[1]; $rest = [string]$Matches[2]
            if ($share -match '^([A-Za-z])\$\z') { $p = $Matches[1].ToUpperInvariant() + ':\' + $rest; continue }
            if ($null -eq $script:LocalShares) {
                $script:LocalShares = @{}
                try { foreach ($s in @(Get-CimInstance -ClassName Win32_Share -ErrorAction Stop)) { if ([string]$s.Path -match '^[A-Za-z]:\\') { $script:LocalShares[[string]$s.Name] = [string]$s.Path } } }
                catch { $script:LocalShares = @{} }
                if ($script:LocalShares.Count -eq 0) { Write-Host '  WARNING the list of shares of this computer could not be read or named no folder: a folder reached through a share of this computer by its name is not recognised as the local folder it is, and a program there may stay on PATH.' }
            }
            if (-not $script:LocalShares.ContainsKey($share)) { return $p }
            $p = $script:LocalShares[$share].TrimEnd('\') + '\' + $rest
            continue
        }
        return $p
    }
    return $null
}
function Get-Real {
    param([string]$p, $left)
    if ($null -eq $left) { $left = [ref]16 }
    try {
        if ($p -match '^[^\\/]{2,}:|::') { $p = Convert-Path -LiteralPath $p }
        $win = ($PSVersionTable.PSEdition -eq 'Desktop') -or $IsWindows
        if ($win) { $full = [IO.Path]::GetFullPath($p) }
        elseif ($p.StartsWith('/')) { $full = $p }
        else { return $null }
        $root = [IO.Path]::GetPathRoot($full)
        $cur = $root.TrimEnd('\', '/')
        $over = $false
        $sep = '/'
        if ($win) { $sep = '[\\/]' }
        foreach ($part in @($full.Substring($root.Length) -split $sep)) {
            if ($part -eq '' -or $part -eq '.') { continue }
            if ($part -eq '..') { $k = $cur.LastIndexOf([IO.Path]::DirectorySeparatorChar); if ($k -ge 0) { $cur = $cur.Substring(0, $k) }; continue }
            if (-not $win -and $part.Contains('\')) { return $null }
            if ($win) {
                if ($part -match '[*?<>\x22]') { return $null }
                $hit = @([IO.Directory]::EnumerateFileSystemEntries($cur + '\', $part))
                if ($hit.Count -ne 1) { return $null }
                $i = Get-Item -LiteralPath $hit[0] -Force -ErrorAction Stop
            } else {
                $i = Get-Item -LiteralPath (Join-Path ($cur + '/') $part) -Force -ErrorAction Stop
            }
            if (-not $i.LinkType) { $cur = $i.FullName.TrimEnd('\', '/'); continue }
            if ($i.LinkType -ne 'SymbolicLink' -and $i.LinkType -ne 'Junction') { return $null }
            if ($left.Value -le 0) { $over = $true; break }
            $left.Value -= 1
            if ($i.PSObject.Methods['ResolveLinkTarget']) { $t = $i.ResolveLinkTarget($true); if (-not $t) { return $null }; $t = $t.ToString() }
            else {
                $t = [string](@($i.Target)[0]) -replace '^\\(?:\?\?|\\\?)\\(?=[A-Za-z]:)', ''
                if (-not $t) { return $null }
                $t = [IO.Path]::Combine($cur + [IO.Path]::DirectorySeparatorChar, $t)
            }
            $cur = Get-Real $t $left
            if ($null -eq $cur) { return $null }
        }
        if (-not $over) { return $cur }
        return $null
    } catch { return $null }
}
# The local spelling of a path, resolved (Get-Real of Get-LocalForm of the path, or of its Get-Real result) when it differs from both; '' when there is none (POSIX,
# a local path, or a local form that does not exist here: a share of another computer); '' also when a read failed (a warning line said so: drives not listed, no
# DisplayRoot, shares not readable); $null only after 8 rewrites or a throw (the guard fails closed on it).
function Get-LocalReal {
    param([string]$p, [string]$r)
    if (-not (($PSVersionTable.PSEdition -eq 'Desktop') -or $IsWindows)) { return '' }
    try {
        foreach ($q in @($p, $r)) {
            if (-not $q) { continue }
            $l = Get-LocalForm ([IO.Path]::GetFullPath($q))
            if ($null -eq $l) { return $null }
            if ($l -ne $q) { $m = Get-Real $l; if ($m) { return $m } }
        }
        return ''
    } catch { return $null }
}
# $a is the folder $c or inside it (both resolved; case-insensitive, as Windows compares names).
function Test-Within { param([string]$a, [string]$c) return [bool]($a -and $c -and ($a -eq $c -or $a.StartsWith($c + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase))) }
# A current location that is not a folder (Env:, HKCU:, Cert: ...) cannot be a PATH entry: $cwdReal stays $null and the comparison below is skipped.
$cwdReal = $null
$cwdLocal = ''
if ((Get-Location).Provider.Name -eq 'FileSystem') {
    $cwdReal = Get-Real (Get-Location).ProviderPath
    if (-not $cwdReal) { Write-Fail 'The current folder could not be resolved (a link this PowerShell cannot follow?), so nothing from it can be kept off PATH - aborting.'; exit 1 }
    $cwdLocal = Get-LocalReal (Get-Location).ProviderPath $cwdReal
    if ($null -eq $cwdLocal) { Write-Fail 'The local folder of the current folder could not be worked out (a network drive mapped to a share of itself, or a path this PowerShell cannot take apart), so nothing from it can be kept off PATH - aborting.'; exit 1 }
}
$env:PATH = (@($env:PATH -split [IO.Path]::PathSeparator | Where-Object {
    $e = $_
    if (-not ($e -and [IO.Path]::IsPathRooted($e))) { return $false }
    $r = Get-Real $e
    if (-not $r) { return $false }
    if ($r -and $cwdReal -and ($r -eq $cwdReal -or $r.StartsWith($cwdReal + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase))) { return $false }
    $rl = Get-LocalReal $e $r
    if ($null -eq $rl) { return $false }
    if ((Test-Within $rl $cwdReal) -or (Test-Within $r $cwdLocal) -or (Test-Within $rl $cwdLocal)) { return $false }
    $f = [IO.Path]::GetFullPath($e).TrimEnd('\', '/')
    -not ($f -eq $Dest.TrimEnd('\', '/') -or $f.StartsWith($Dest.TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase))
}) -join [IO.Path]::PathSeparator)
# A path in a command the person must paste is rendered as ONE single-quoted PowerShell literal (a quote doubled): no `;`, `$()`, backtick, `&` or space can end it.
function Get-Lit {
    param([string]$t)
    if ($t -match '[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]') { return '<the path holds a control character: type it by hand>' }
    return ("'" + ($t -replace "'", "''") + "'")
}
# PowerShell on Linux/macOS falls back to ITS OWN folder as the current location when the real current folder has a backslash in its name; installing there
# would write into the PowerShell installation. The destination is never inside $PSHOME.
if ($PSHOME -and $Dest.StartsWith($PSHOME, [StringComparison]::OrdinalIgnoreCase)) {
    Write-Fail "The destination ($DestShown) is inside PowerShell's own folder: the current folder could not be read (a backslash in its name?) - aborting."
    exit 1
}
# The installed copy is never reached through a link, and never a plain file (same as install.sh).
if (Test-Path -LiteralPath $Dest) {
    $destItem = Get-Item -LiteralPath $Dest -Force
    if ($destItem.LinkType) { Write-Fail "$DestShown is a symbolic link. The installer does not follow it: remove the link, or install somewhere else."; exit 1 }
    if (-not $destItem.PSIsContainer) { Write-Fail "$DestShown exists and is not a folder - aborting."; exit 1 }
}
# Neither is any folder ABOVE it that already exists (install.sh does the same): a cloned project may carry `.claude` as a link to a folder elsewhere. Project install: refused.
# -Global: ~\.claude and ~\.claude\skills may be links the person made, and are followed ONLY when they resolve inside $HOME.
$skillsDir = Split-Path $Dest -Parent
$homeReal = if ($Global) { Get-Real $HOME } else { $null }
foreach ($up in @((Split-Path $skillsDir -Parent), $skillsDir)) {
    $upItem = Get-Item -LiteralPath $up -Force -ErrorAction SilentlyContinue
    if (-not ($upItem -and $upItem.LinkType)) { continue }
    if ($Global) {
        $upReal = Get-Real $up
        if ($upReal -and $homeReal -and ($upReal -eq $homeReal -or $upReal.StartsWith($homeReal + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase))) { continue }
        Write-Fail ((Get-Shown $up) + " is a symbolic link that leads outside your home folder (or to nothing): the installer does not write through it. Point it inside " + (Get-Shown $HOME) + ", or remove it.")
    } else {
        Write-Fail ((Get-Shown $up) + " is a symbolic link: this project would make the installer write outside it. The installer does not follow it: remove the link, or install with -Global.")
    }
    exit 1
}

# --- Overwrite guard -------------------------------------------------------
# `irm ... | iex` cannot pass parameters, so an interactive prompt is the only
# way a piped user can confirm. When the host is non-interactive we refuse
# loudly rather than guessing.
if ((Test-Path -LiteralPath $Dest) -and -not $Force -and -not $Check) {
    Write-Host "An existing install was found at: $DestShown"
    $interactive = $Host.UI.RawUI -and -not [Console]::IsInputRedirected
    if ($interactive) {
        $reply = Read-Host 'Overwrite it? (y/N)'
        if ($reply -notmatch '^[Yy]') {
            Write-Host 'Installation cancelled.'
            exit 0
        }
    } else {
        Write-Fail "Non-interactive session and $DestShown already exists."
        Write-Host 'Download the script and re-run it with -Force:' -ForegroundColor Yellow
        Write-Host '  irm <url>/install.ps1 -OutFile install.ps1; .\install.ps1 -Force' -ForegroundColor Yellow
        exit 1
    }
}

# --- What did the project change in its copy of the skill? ------------------
# Same idea as install.sh: an installed copy patched locally is replaced by a plain install without a word, and
# whatever setting depended on the patch stops working. The comparison is against the release the copy CLAIMS to be
# (its own version's archive), over the files of the installed copy. Any failure only means "could not check".
function Get-Archive {
    param([string]$Url, [string]$OutFile)
    if ($Url -like 'file://*') {
        $local = ([Uri]$Url).LocalPath
        Copy-Item -LiteralPath $local -Destination $OutFile -Force
    } else {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri $Url -OutFile $OutFile -UseBasicParsing
    }
}
# No link and no hard link may come out of an archive (install.sh refuses the same): true when anything under $Path is one.
function Test-Links {
    param([string]$Path)
    foreach ($i in (Get-ChildItem -LiteralPath $Path -Recurse -Force)) { if ($i.LinkType) { return $true } }
    return $false
}
function Get-ReleaseTree {
    param([string]$Version, [string]$Work)
    if ($Version -eq 'unknown') { return $null }
    try {
        $zip = Join-Path $Work 'old.zip'
        Get-Archive "$ArchiveBase/tags/v$Version.zip" $zip
        $dir = Join-Path $Work 'old'
        Expand-Archive -LiteralPath $zip -DestinationPath $dir -Force
        if (Test-Links $dir) { return $null }
        $tree = Get-ChildItem -LiteralPath $dir -Directory | Where-Object { $_.Name -like 'Spec-Driven-Roadmap-*' } | Select-Object -First 1
        if ($tree) { return $tree.FullName }
    } catch { }
    return $null
}
$script:Unreadable = $false
function Get-LocalChangesIn {
    param([string]$Dir, [string]$Base, [string]$Release)
    try { $items = @(Get-ChildItem -LiteralPath $Dir -Force -ErrorAction Stop | Sort-Object { $_.Name } -CaseSensitive) } catch { $script:Unreadable = $true; return }
    foreach ($f in $items) {  # -Force: a dotfile the project added is a local change too
        $rel = $f.FullName.Substring($Base.Length).TrimStart('\', '/')
        $relSlash = $rel -replace '\\', '/'
        $shownRel = Get-Shown $relSlash
        if ($f.LinkType) { "symlink  $shownRel"; continue }
        if ($f.PSIsContainer) {
            try { $n = @(Get-ChildItem -LiteralPath $f.FullName -Force -ErrorAction Stop).Count } catch { $script:Unreadable = $true; continue }
            if ($n -eq 0) { if ($f.Name -ne '__pycache__') { "emptydir $shownRel" } } else { Get-LocalChangesIn $f.FullName $Base $Release }
            continue
        }
        if ($relSlash -match '(^|/)__pycache__/[^/]*\.pyc$' -or $relSlash -eq '.skill-meta.json') { continue }
        $orig = Join-Path $Release $rel
        # A file is compared by LENGTH first and read only when the lengths agree: a pipe or device where the release has a file has another length and is never opened.
        if (-not (Test-Path -LiteralPath $orig)) { "added    $shownRel" }
        elseif ($f.Length -ne (Get-Item -LiteralPath $orig).Length) { "modified $shownRel" }
        elseif ((Get-FileHash -LiteralPath $f.FullName -Algorithm SHA256).Hash -ne (Get-FileHash -LiteralPath $orig -Algorithm SHA256).Hash) { "modified $shownRel" }
    }
}
function Get-LocalChanges {
    param([string]$Installed, [string]$Release)
    # Everything under the installed copy that is not a plain file of the release: a file the project changed or added, a symbolic link (to anything),
    # a folder it added that holds nothing. Links are not followed. Same set as install.sh.
    $base = (Resolve-Path -LiteralPath $Installed).ProviderPath.TrimEnd('\', '/')
    $script:Unreadable = $false
    Get-LocalChangesIn $base $base $Release
}

$Tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("sdr-" + [Guid]::NewGuid().ToString('N'))
# Declared out here so `finally` can clean it too, and PID-suffixed to match
# install.sh and survive two concurrent runs. $Stage is a sibling of $Dest -
# i.e. INSIDE .claude\skills\ - so a leftover is not clutter: it is a second
# directory holding a SKILL.md with the same skill name, which registers twice.
$Stage = "$Dest.tmp.$PID"
New-Item -ItemType Directory -Path $Tmp -Force | Out-Null

$backup = $null
$lockHeld = $false
$lockPath = "$Dest.lock"
try {
    Write-Status "Downloading $SkillName ($Branch)..."
    $zipUrl = "$ArchiveBase/heads/$Branch.zip"
    $zip    = Join-Path $Tmp 'skill.zip'
    try {
        Get-Archive $zipUrl $zip
    } catch {
        Write-Fail "Failed to download $zipUrl"
        Write-Host 'If the repository is private, GitHub returns 404 to unauthenticated requests.' -ForegroundColor Yellow
        Write-Host 'This installer only downloads - it has no local-source mode, so re-running it' -ForegroundColor Yellow
        Write-Host 'from a checkout fails the same way. From a clone, install by hand:' -ForegroundColor Yellow
        Write-Host ("  New-Item -ItemType Directory -Path " + (Get-Lit (Join-Path $Dest 'scripts')) + " -Force") -ForegroundColor Yellow
        Write-Host ("  Copy-Item SKILL.md,references " + (Get-Lit $Dest) + " -Recurse -Force") -ForegroundColor Yellow
        Write-Host ("  Copy-Item -Path " + (($RequiredScripts | ForEach-Object { "scripts\$_" }) -join ', ') + " -Destination " + (Get-Lit (Join-Path $Dest 'scripts')) + " -Force") -ForegroundColor Yellow
        exit 1
    }

    Expand-Archive -LiteralPath $zip -DestinationPath $Tmp -Force
    if (Test-Links $Tmp) { Write-Fail 'The archive holds a symbolic or hard link - aborting (nothing was installed).'; exit 1 }
    $src = Get-ChildItem -LiteralPath $Tmp -Directory | Where-Object { $_.Name -like 'Spec-Driven-Roadmap-*' } | Select-Object -First 1

    # Validate the payload BEFORE touching the destination. A partial archive
    # that yielded SKILL.md but no references/ would install a skill whose
    # every procedure link is dead - silent capability loss.
    if (-not $src)                                              { Write-Fail 'Archive layout unexpected - aborting.'; exit 1 }
    if (-not (Test-Path (Join-Path $src.FullName 'SKILL.md')))  { Write-Fail 'Archive has no SKILL.md - aborting.'; exit 1 }
    $refDir = Join-Path $src.FullName 'references'
    if (-not (Test-Path $refDir))                               { Write-Fail 'Archive has no references/ - aborting.'; exit 1 }
    foreach ($ref in $RequiredRefs) {
        if (-not (Test-Path (Join-Path $refDir $ref))) { Write-Fail "Archive is missing references/$ref - aborting."; exit 1 }
    }
    $scrDir = Join-Path $src.FullName 'scripts'
    foreach ($scr in $RequiredScripts) {
        if (-not (Test-Path (Join-Path $scrDir $scr))) { Write-Fail "Archive is missing scripts/$scr - aborting."; exit 1 }
    }

    # Announce which version is going in, and which one it displaces. This is
    # the only moment in the flow where the downloaded version and the one
    # already on disk are both available - say it out loud, or a user sitting
    # on an old install has no way to tell.
    $newVersion = Get-SkillVersion (Join-Path $src.FullName 'SKILL.md')
    $oldVersion = 'none'
    if (Test-Path -LiteralPath $Dest) {
        $oldVersion = Get-SkillVersion (Join-Path $Dest 'SKILL.md')
        if ($Check) {
            if ($oldVersion -eq $newVersion) { Write-Status "installed $oldVersion is the version available" }
            else { Write-Status "installed $oldVersion, available $newVersion" }
        } elseif ($oldVersion -eq $newVersion) {
            Write-Status "already at $newVersion - reinstalling"
        } else {
            Write-Status "installing $newVersion (replacing $oldVersion)"
        }
    } elseif ($Check) {
        Write-Status "nothing installed here; available $newVersion"
    } else {
        Write-Status "installing $newVersion"
    }

    $changes = @()
    if (Test-Path -LiteralPath $Dest) {
        $relTree = Get-ReleaseTree $oldVersion $Tmp
        if ($relTree) {
            $changes = @(Get-LocalChanges $Dest $relTree)
            if ($script:Unreadable) { Write-Host '! the installed copy could not be read completely (a folder or file of it is not readable): what an install would replace cannot be verified.' -ForegroundColor Yellow }
            if ($changes.Count -gt 0) {
                Write-Host "! $($changes.Count) file(s) of the installed copy differ from the released v$oldVersion, and an install REPLACES them:" -ForegroundColor Yellow
                $changes | Select-Object -First 50 | ForEach-Object { Write-Host "    $_" }
                if ($changes.Count -gt 50) { Write-Host ("    ... and " + ($changes.Count - 50) + " more (not listed here)") }
                Write-Host '  If a setting of the project depended on a local patch, it stops working after this install.'
                if ($Diff) {
                    foreach ($c in ($changes | Where-Object { $_ -like 'modified *' })) {
                        $rel = ($c -replace '^modified\s+', '')
                        Write-Host ''; Write-Host "--- $rel (release v$oldVersion -> installed copy)"
                        # @(...): an empty file is $null to Get-Content, and Compare-Object refuses $null. -CaseSensitive: a case-only edit is a change.
                        $instItem = Get-Item -LiteralPath (Join-Path $Dest $rel) -Force -ErrorAction SilentlyContinue
                        $relItem = Get-Item -LiteralPath (Join-Path $relTree $rel) -Force -ErrorAction SilentlyContinue
                        # a pipe or device where the release has a file reads as an EMPTY file here (length 0): never opened, since reading it could hang
                        if (-not $instItem -or -not $relItem -or ($instItem.Length -eq 0 -and $relItem.Length -gt 0)) { Write-Host '  (not a regular file, or emptied: not compared)'; continue }
                        try {
                            $a = @(Get-Content -LiteralPath (Join-Path $relTree $rel)); $b = @(Get-Content -LiteralPath (Join-Path $Dest $rel))
                            $d = @(Compare-Object $a $b -CaseSensitive)
                            if ($d.Count -eq 0) { Write-Host '  (no line differs: the file differs in line endings, line order, a final newline or an encoding mark)' }
                            else { $d | Select-Object -First 80 | ForEach-Object { ($(if ($_.SideIndicator -eq '=>') { '+ ' } else { '- ' }) + (Get-Shown ([string]$_.InputObject))) } | ForEach-Object { Write-Host $_ } }
                        } catch { Write-Host '  (this file could not be compared: its name or content is not readable here)' }
                    }
                }
            } elseif (-not $script:Unreadable) {
                Write-Status "the installed copy is the released v$oldVersion, unchanged - nothing local to lose"
            }
        } else {
            Write-Status "could not check the installed copy for local changes (no archive of v$oldVersion to compare with)"
        }
    }
    if ($Check) {
        Write-Host "--check: nothing was changed. installed: $oldVersion  available: $newVersion"
        return
    }
    # A copy that could not be read completely is refused without -Force.
    if ($script:Unreadable -and -not $Force) { Write-Fail 'The installed copy could not be verified. Re-run with -Force to replace it anyway (the old copy is kept beside it until the new one is in place).'; exit 1 }
    # A local change is the one thing in an install that cannot be undone from the archive: ask again, with the list
    # in front of the person, unless they already said -Force.
    if ($changes.Count -gt 0 -and -not $Force) {
        $interactive2 = $Host.UI.RawUI -and -not [Console]::IsInputRedirected
        if ($interactive2) {
            $reply2 = Read-Host 'Replace them anyway? (y/N)'
            if ($reply2 -notmatch '^[Yy]') { Write-Host 'Installation cancelled.'; return }
        } else {
            Write-Fail 'Non-interactive session and the installed copy has local changes. Re-run with -Force to replace them.'
            exit 1
        }
    }

    # One install at a time: a lock folder beside the destination (creating a folder that exists fails). A leftover one is named, never removed for the person.
    $lockParent = Split-Path $Dest -Parent
    if (-not (Test-Path -LiteralPath $lockParent)) { New-Item -ItemType Directory -Path $lockParent -Force | Out-Null }
    try { New-Item -ItemType Directory -Path $lockPath -ErrorAction Stop | Out-Null; $lockHeld = $true }
    catch {
        $lockKind = if ((Test-Path -LiteralPath $lockPath -PathType Container) -and -not (Get-Item -LiteralPath $lockPath -Force).LinkType) { 'folder' } else { 'file or link' }
        Write-Fail ("Another install is running here, or one was killed: " + (Get-Shown $lockPath) + " exists (a $lockKind). If none is running, remove it with:  Remove-Item -Recurse -Force -LiteralPath " + (Get-Lit $lockPath) + "   (an interrupted install can also leave the previous copy at " + $DestShown + ".old.<number>)"); exit 1
    }
    # Stage into a sibling, then swap. The destination is never left half-written.
    Write-Status "Installing to $DestShown..."
    if (Test-Path -LiteralPath $Stage) { Remove-Item -LiteralPath $Stage -Recurse -Force }
    New-Item -ItemType Directory -Path $Stage -Force | Out-Null
    Copy-Item -LiteralPath (Join-Path $src.FullName 'SKILL.md') -Destination $Stage
    # Only the files named above are installed (never the whole folder of the archive): a file the release does not list is not part of the skill.
    $stageRefs = Join-Path $Stage 'references'
    New-Item -ItemType Directory -Path $stageRefs -Force | Out-Null
    foreach ($ref in $RequiredRefs) { Copy-Item -LiteralPath (Join-Path $refDir $ref) -Destination $stageRefs }
    $stageScripts = Join-Path $Stage 'scripts'
    New-Item -ItemType Directory -Path $stageScripts -Force | Out-Null
    foreach ($scr in $RequiredScripts) { Copy-Item -LiteralPath (Join-Path $scrDir $scr) -Destination $stageScripts }

    $parent = Split-Path $Dest -Parent
    if (-not (Test-Path -LiteralPath $parent)) { New-Item -ItemType Directory -Path $parent -Force | Out-Null }
    # The installed copy is moved ASIDE, never deleted first: if the new one cannot be put in place the old one comes back.
    if (Test-Path -LiteralPath $Dest) {
        $backup = "$Dest.old.$PID"
        if (Test-Path -LiteralPath $backup) { Remove-Item -LiteralPath $backup -Recurse -Force -ErrorAction SilentlyContinue }
        try { Move-Item -LiteralPath $Dest -Destination $backup -ErrorAction Stop } catch { Write-Fail 'Could not move the installed copy aside - nothing was changed.'; exit 1 }
    }
    try { Move-Item -LiteralPath $Stage -Destination $Dest -ErrorAction Stop } catch {
        if ($backup) { try { Move-Item -LiteralPath $backup -Destination $Dest -ErrorAction Stop } catch { } }
        Write-Fail 'Could not put the new copy in place - the previous one was restored.'; exit 1
    }
    if ($backup) { try { Remove-Item -LiteralPath $backup -Recurse -Force -ErrorAction Stop; $backup = $null } catch { Write-Host ("Note: the previous copy could not be removed completely; it is still at " + (Get-Shown $backup)); $backup = $null } }

    if ($newVersion -eq 'unknown') {
        Write-Ok "$SkillName (version unknown) installed at $DestShown"
    } else {
        Write-Ok "$SkillName v$newVersion installed at $DestShown"
    }
    Write-Host ''
    Write-Host 'Installed:'
    # Every file of the installed copy (not only the ones the lists name).
    $destBase = (Resolve-Path -LiteralPath $Dest).ProviderPath.TrimEnd('\', '/')
    foreach ($f in (Get-ChildItem -LiteralPath $Dest -Recurse -Force -File | Sort-Object { $_.FullName } -CaseSensitive)) {
        Write-Host ('  ' + (Get-Shown ($f.FullName.Substring($destBase.Length).TrimStart('\', '/') -replace '\\', '/')))
    }
    # Prerequisites for Spec Kit. This only WARNS and never changes the exit code. It does NOT read the pinned Spec Kit release or print an install command: the seeder
    # (scripts\speckit-seed.py) is the one source of the pin, its preflight prints the command, and the person runs it. The installer never runs the seeder.
    $seeder = Join-Path (Join-Path $Dest 'scripts') 'speckit-seed.py'
    Write-Host ''
    Write-Host 'Prerequisites for Spec Kit (a warning never stops the install). This report runs a Python with -I -c (the Python version test) and, on Windows, git --exec-path and Git for Windows'' timeout.exe and bash.exe (the python3-in-Git-Bash test), and nothing else: it only looks for uv and specify on your PATH. It prints no Spec Kit version or install command: the preflight below does.'
    if (Get-Command uv -ErrorAction SilentlyContinue) { Write-Host '  uv: found' }
    else { Write-Host '  WARNING uv: not found - Spec Kit installs through it (https://docs.astral.sh/uv/)' }
    # The Python test and the Git Bash check run from a NEW empty folder inside this run's temporary folder, never from the folder being installed into: cmd.exe (which a
    # .bat or .cmd shim such as pyenv-win's runs through) looks in its current folder first, and NoDefaultCurrentDirectoryInExePath=1 turns that off for every child too.
    # Both are put back in the `finally` (Pop-Location only when Push-Location happened), with the variables the Git Bash check removes; anything that throws here is
    # "not checked", never a failed install. pyenv-win takes the version from a `.python-version` file in the current folder or the nearest parent that has one: the
    # check runs outside the project, so such a file in the project or a parent of it is only noted by its existence (never read), and so is one above the empty folder
    # the check ran in (it may have chosen the version printed).
    function Find-PyVersionDir {
        param([string]$From)
        $d = $From
        while ($d) {
            if (Test-Path -LiteralPath (Join-Path $d '.python-version')) { return $d }
            $up = Split-Path -Parent $d
            if (-not $up -or $up -eq $d) { break }
            $d = $up
        }
        return ''
    }
    $envKept = @{}
    $noCwdKept = $env:NoDefaultCurrentDirectoryInExePath
    $pushed = $false
    $pyVersionAt = ''
    $pyVersionAbove = ''
    try {
    if ($cwdReal) { try { $pyVersionAt = Find-PyVersionDir $cwdReal } catch { $pyVersionAt = '' } }
    $neutral = Join-Path $Tmp ('cwd-' + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $neutral | Out-Null
    try { $pyVersionAbove = Find-PyVersionDir $neutral } catch { $pyVersionAbove = '' }
    $env:NoDefaultCurrentDirectoryInExePath = '1'
    Push-Location -LiteralPath $neutral
    $pushed = $true
    $pyOk = $false
    $pySkipped = $false   # a candidate found in WindowsApps was not run
    $pyWord = 'python3'   # the command the next step prints: the interpreter that was DETECTED, else python3
    foreach ($cand in @(@('py', '-3'), @('python3'), @('python'))) {
        if (Get-Command $cand[0] -ErrorAction SilentlyContinue) {
            # WindowsApps holds the Microsoft Store's alias (it may open the Store, or wait), or a Store Python's: never run, told by the path text as the Git Bash check does.
            # The test judges the first PROGRAM found; an alias or function of that name in the session escapes it (`&` runs it first), as an 8.3 or linked PATH entry does.
            $pyApp = Get-Command $cand[0] -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($pyApp -and ([string]$pyApp.Source -match '[\\/]WindowsApps[\\/]')) { $pySkipped = $true; continue }
            $pyArgs = @($cand | Select-Object -Skip 1) + @('-I', '-c', 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)')
            try { & $cand[0] @pyArgs *> $null; if ($LASTEXITCODE -eq 0) { $pyOk = $true; $pyWord = ($cand -join ' '); break } } catch { }
        }
    }
    if ($pyOk -and $pyWord -eq 'python3') { Write-Host '  python3: 3.11 or later' }
    elseif ($pyOk) { Write-Host ("  Python 3.11 or later: found as '" + $pyWord + "'") }
    else { Write-Host "  WARNING python3: not found or older than 3.11 - Spec Kit and this skill's scripts need 3.11 or later" }
    if ($pySkipped -and -not $pyOk) { Write-Host "  A Python in WindowsApps (the Microsoft Store's alias) was found and not run: turn off its App execution alias in Windows Settings, or install Python from python.org." }
    # Windows only: Claude Code runs commands in Git Bash there, and every command the skill gives says python3. Git for Windows' own bash.exe is found by absolute
    # path (the third parent of `git --exec-path`, the rule of scripts/sdrlib.py's gate shell, which also refuses a root under the Windows folder or WindowsApps),
    # never `bash` from PATH (that can be WSL's launcher), and it runs under Git's own timeout.exe (bash is killed after 30 s; the probe writes into a file of the empty
    # folder, so a python3 left running past that bound holds no pipe of the install, which goes on after the bound even with one that ignores SIGTERM; that python3
    # itself may outlive the install). Only a warning, never an exit:
    # anything that throws inside it is "not checked".
    # git, timeout.exe and bash get an environment without GIT_EXEC_PATH (it would choose the root), bash's startup variables and exported functions (they run code
    # before the probe); the exec path must be absolute (a drive letter), and a root that is a drive root, or inside the current folder or the installed copy, is refused.
    # The drop list, the probe and the only assignment of $gitBash and $gitTimeout are exact lines that scripts/invariants/installer_text.py and check-installers.py pin.
    $onWindows = ($PSVersionTable.PSEdition -eq 'Desktop') -or $IsWindows
    if ($onWindows) {
        try {
        $envDropped = 'GIT_EXEC_PATH', 'BASH_ENV', 'ENV', 'SHELLOPTS', 'BASHOPTS', 'CDPATH'
        foreach ($ev in @(Get-ChildItem Env: | Where-Object { $_.Name -like 'BASH_FUNC_*' -or $envDropped -contains $_.Name })) {
            $envKept[$ev.Name] = $ev.Value
            Remove-Item -LiteralPath ('Env:' + $ev.Name) -ErrorAction SilentlyContinue
        }
        $gitBash = $null
        $gitTimeout = $null
        $gitWhy = 'git was not found on PATH'
        if (Get-Command git -CommandType Application -ErrorAction SilentlyContinue) {
            $gitWhy = 'git --exec-path gave no answer, or not an absolute path'
            # stdin is empty and closed; there is no timeout on this one call (installer_text's surface allows no Start-Process or job: said in the report of #17)
            try {
                $execPath = [string](@($null | git --exec-path 2> $null) | Select-Object -First 1)
                if ($execPath.Trim() -match '^[A-Za-z]:[\\/]') {
                    $gitRoot = (Split-Path -Parent (Split-Path -Parent (Split-Path -Parent ([IO.Path]::GetFullPath($execPath.Trim()))))).TrimEnd('\', '/')
                    $rootReal = Get-Real $gitRoot
                    $destFull = $Dest.TrimEnd('\', '/')
                    $notGit = @($env:SystemRoot)
                    if ($env:LOCALAPPDATA) { $notGit += (Join-Path $env:LOCALAPPDATA 'Microsoft\WindowsApps') }
                    $refusedRoot = $false
                    foreach ($nb in $notGit) {
                        if (-not $nb) { continue }
                        $nbFull = [IO.Path]::GetFullPath($nb).TrimEnd('\', '/')
                        if ($gitRoot -eq $nbFull -or $gitRoot.StartsWith($nbFull + '\', [StringComparison]::OrdinalIgnoreCase)) { $refusedRoot = $true }
                    }
                    $bashExe = Join-Path $gitRoot 'bin\bash.exe'
                    $timeoutExe = Join-Path $gitRoot 'usr\bin\timeout.exe'
                    if ($refusedRoot) { $gitWhy = 'the git found is under the Windows folder or WindowsApps, which is not Git for Windows' }
                    elseif ($gitRoot -match '^[A-Za-z]:$' -or -not $rootReal) { $gitWhy = 'the folder of the git found is a drive root, or cannot be resolved' }
                    elseif (($cwdReal -and ($rootReal -eq $cwdReal -or $rootReal.StartsWith($cwdReal + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase))) -or $rootReal -eq $destFull -or $rootReal.StartsWith($destFull + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
                        $gitWhy = 'the folder of the git found is inside the current folder or the installed copy'
                    }
                    elseif ((Test-Path -LiteralPath $bashExe -PathType Leaf) -and (Test-Path -LiteralPath $timeoutExe -PathType Leaf)) { $gitBash = $bashExe; $gitTimeout = $timeoutExe }
                    else { $gitWhy = "Git for Windows' bin\bash.exe or usr\bin\timeout.exe is not under the folder of the git found" }
                }
            } catch { $gitWhy = 'git --exec-path could not be read' }
        }
        $bashFix = "Claude Code on Windows runs commands in Git Bash and the skill's commands say python3, so python3 must start Python 3.11 or later there. Fix: make python3 start Python 3.11+ in Git for Windows' sh, for instance with pyenv-win (pyenv global <version>) or a python3.exe copy or alias on the Windows PATH ahead of WindowsApps; or write your gate with py -3. If python3 only opens the Microsoft Store, turn off its python3 App execution alias in Windows Settings."
        if (-not $gitBash) { Write-Host ("  WARNING python3 in Git Bash: not checked - " + $gitWhy + " (Claude Code on Windows needs Git for Windows)") }
        else {
            # bash exits 93: no python3; 94: python3 is in WindowsApps (never run); 95: python3 was found but could not be started (the inner timeout's 125-127); 124:
            # python3 gave no answer within 20 s. timeout.exe exits 124 (or 137 after its kill) when bash itself does not finish within 30 s, and 125-127 when it cannot
            # start bash. The WindowsApps test is on the path TEXT that `command -v` prints: a PATH entry written in 8.3 form or reached through a link may not match it.
            # The version is read from the first output line that matches it (a notice line may come first), at most four digits per part, and printed from its digits
            # only. No double quote in the probe: Windows PowerShell 5.1 does not escape one inside an argument it passes to a program. Stderr is dropped with the error
            # preference relaxed (5.1 turns a native program's stderr into errors). timeout is called by its absolute path inside Git's sh. The probe's output goes to
            # v.txt in the empty folder (exec at its start), never through a pipe of this process, and is read from there after the call.
            $probe = 'exec </dev/null >v.txt 2>/dev/null; p=$(command -v python3 2>/dev/null) || exit 93; shopt -s nocasematch; case $p in */microsoft/windowsapps/*) exit 94;; esac; /usr/bin/timeout 20 python3 -I -c ''import sys; print(sys.version)'' 2>/dev/null; r=$?; case $r in 125|126|127) exit 95;; esac; exit $r'
            $bashOut = @()
            $bashRc = -1
            $eapKept = $ErrorActionPreference
            $ErrorActionPreference = 'Continue'
            try { & $gitTimeout @('-k', '5', '30', $gitBash, '--noprofile', '--norc', '-c', $probe) *> $null; $bashRc = $LASTEXITCODE } catch { $bashRc = -1 }
            $ErrorActionPreference = $eapKept
            try { $bashOut = @(Get-Content -LiteralPath (Join-Path $neutral 'v.txt') -TotalCount 20 -ErrorAction Stop) } catch { $bashOut = @() }
            $verLine = [string](@($bashOut | Where-Object { [string]$_ -match '^\d{1,4}\.\d{1,4}\.\d+' }) | Select-Object -First 1)
            if ($bashRc -eq 0 -and $verLine -match '^(\d{1,4})\.(\d{1,4})\.(\d+)' -and [int]$Matches[1] -eq 3 -and [int]$Matches[2] -ge 11) {
                Write-Host ("  python3 in Git Bash (checked outside this folder): " + $Matches[1] + "." + $Matches[2] + "." + $Matches[3])
            }
            elseif ($bashRc -eq 93) { Write-Host ("  WARNING python3 in Git Bash: not found. " + $bashFix) }
            elseif ($bashRc -eq 94) { Write-Host ("  WARNING python3 in Git Bash: python3 there is in WindowsApps (the Microsoft Store's shortcut, or the alias of a Python installed from the Store): it was not run, so it was not checked. " + $bashFix) }
            elseif ($bashRc -eq 95) { Write-Host ("  WARNING python3 in Git Bash: python3 was found but could not be started. " + $bashFix) }
            elseif ($bashRc -eq 124 -or $bashRc -eq 137) { Write-Host ("  WARNING python3 in Git Bash: the check did not finish in time (20 s for python3, 30 s for bash). " + $bashFix) }
            elseif ($bashRc -lt 0 -or ($bashRc -ge 125 -and $bashRc -le 127)) { Write-Host "  WARNING python3 in Git Bash: not checked - Git's timeout.exe or bash.exe could not run the check" }
            else { Write-Host ("  WARNING python3 in Git Bash: it does not start Python 3.11 or later. " + $bashFix) }
        }
        if ($pyVersionAt) { Write-Host ("  WARNING python3 in Git Bash: a .python-version file is in this folder or a parent (" + (Get-Shown $pyVersionAt) + "): pyenv-win runs the Python it names here, which the check above (run outside this folder) did not see. Python 3.11 or later is required.") }
        if ($pyVersionAbove) { Write-Host ("  WARNING python3 in Git Bash: a .python-version file above the folder the check ran in (" + (Get-Shown $pyVersionAbove) + ") may have chosen the version printed above.") }
        } catch { Write-Host '  WARNING python3 in Git Bash: not checked - the check failed' }
    }
    }
    catch { Write-Host '  WARNING python3 in Git Bash: not checked - the check failed' }
    finally {
        foreach ($k in $envKept.Keys) { Set-Item -LiteralPath ('Env:' + $k) -Value $envKept[$k] }
        $env:NoDefaultCurrentDirectoryInExePath = $noCwdKept
        if ($pushed) { Pop-Location }
    }
    if (Get-Command specify -ErrorAction SilentlyContinue) { Write-Host '  specify: found' }
    else { Write-Host '  specify: not found (the preflight below says how to install it)' }
    $global:LASTEXITCODE = 0
    Write-Host @'

Next steps:
  1. Restart Claude Code (or run /skills) to pick it up.
  2. Spec Kit is not installed by this skill. The roadmap hands each feature to it, in each
     project you build in. It needs Python 3.11 or later and uv. Run, from the project:
     (The skill's helper scripts run on Linux, in WSL 2 and on native Windows (Python
     3.12.10 and 3.13.6 tested there), and are expected to run on macOS (not tested);
     the command below only reads files and git.)
     On native Windows, python3 must start Python 3.11 or later in Git Bash: the report above says.
'@
    Write-Host ("       " + $pyWord + " " + (Get-Lit $seeder) + " preflight --root " + (Get-Lit $herePath))
    Write-Host @'
     It prints the pinned install command and what else is missing, and installs nothing.
     After you install Spec Kit with the command it prints, commit .specify/ (the pipeline's
     lane worktrees need it tracked) and the Spec Kit skills under .claude/skills/ (a skill
     left untracked is refused the same way).
  3. Start it with any of:
       "generate a roadmap from docs/PRD.md"
       "plan product"            (interview - when you have no document yet)
       "I don't know what to build yet"
  4. Later, to see whether a newer version is out, compare the `version:` line
     in your installed SKILL.md with the one in the repo - the README's
     "Which version do I have?" section has the one-liner that does it.
'@
}
finally {
    # interrupted after the old copy was moved aside and before the new one was in place: put the old one back
    if ($backup -and -not (Test-Path -LiteralPath $Dest) -and (Test-Path -LiteralPath $backup)) { try { Move-Item -LiteralPath $backup -Destination $Dest -ErrorAction Stop; Write-Host 'The previous copy was put back.' } catch { Write-Host ("Your previous copy is at " + (Get-Shown $backup)) } }
    if ($lockHeld) { Remove-Item -LiteralPath $lockPath -Recurse -Force -ErrorAction SilentlyContinue }
    if (Test-Path -LiteralPath $Tmp)   { Remove-Item -LiteralPath $Tmp   -Recurse -Force -ErrorAction SilentlyContinue }
    if (Test-Path -LiteralPath $Stage) { Remove-Item -LiteralPath $Stage -Recurse -Force -ErrorAction SilentlyContinue }
}
