<#
.SYNOPSIS
    Installs the spec-driven-roadmap Claude Code skill on Windows.

.DESCRIPTION
    Downloads SKILL.md + references/ + scripts/ and installs them into
    .claude\skills\spec-driven-roadmap\ in the current directory, or into
    $HOME\.claude\skills\spec-driven-roadmap\ with -Global.

    Uses only built-in PowerShell cmdlets - no curl, tar, bash, WSL or Git Bash
    required. Requires PowerShell 5.1 or later (ships with Windows 10+).

    THREAT MODEL. This installer is written by the maintainer. Its hostile inputs are (a) the project folder it runs in (a cloned repository: file and folder names, the
    SKILL.md frontmatter and the user-modified files of an installed copy), (b) the release archive (only the files the release lists are installed) and (c) the environment (PATH,
    environment variables). A hostile maintainer is OUT of scope: the static scan (scripts/invariants/installer_text.py) and the sentinel stubs (scripts/check-installers.py) are a
    TRIPWIRE against someone adding a command by accident, not a proof against an editor who means harm.

    What this installer RUNS besides those cmdlets: a Python (`py -3`, `python3` or `python`) with `-I -c` to test that it is 3.11 or later (-I is isolated mode: the current
    folder and PYTHON* variables are ignored). It reads no Spec Kit pin, runs no `specify` and prints no install command: the seeder's preflight does, and the person runs it.
    Nothing is run from the folder you are in: PATH entries that are not absolute paths, the current folder and anything inside it, and anything inside the installed copy are dropped from PATH
    before any program is looked up (by resolved path), and the six named PYTHON* variables (PYTHONPATH, PYTHONSTARTUP, PYTHONHOME, PYTHONUSERBASE, PYTHONINSPECT, PYTHONWARNINGS) are removed. Start it with `powershell -NoProfile -File install.ps1` (the script relaunches nothing;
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
if ($ArchiveBase -cnotmatch '^(https|file)://[0-9A-Za-z._/-]{1,300}\z') { Write-Host 'SDR_ARCHIVE_BASE is not an https:// or file:// address of plain characters (letters, digits and . _ / - only).'; exit 1 }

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

if ($Global) {
    $Dest = Join-Path $HOME ".claude\skills\$SkillName"
} else {
    $Dest = Join-Path (Get-Location).Path ".claude\skills\$SkillName"
}

$DestShown = Get-Shown $Dest
# The PATH keeps an entry only when it is rooted, is not the current folder (compared by RESOLVED identity: `.`, a doubled separator, `sub\..` and a link to it are the
# same folder) and is not inside the installed copy. A link (a junction or a symbolic link) is followed to its final target: on PowerShell 7 by ResolveLinkTarget; Windows
# PowerShell 5.1 (.NET Framework) has no such method, so there its Target is followed, a relative one against the link's folder, at most 16 links deep. A path that cannot be
# resolved is $null, and the guard FAILS CLOSED on it: a PATH entry that cannot be resolved is dropped, and a current folder that cannot be resolved stops the installer.
function Get-Real {
    param([string]$p)
    try {
        $i = Get-Item -LiteralPath $p -Force -ErrorAction Stop
        if (-not $i.LinkType) { return $i.FullName.TrimEnd('\', '/') }
        if ($i.PSObject.Methods['ResolveLinkTarget']) { $t = $i.ResolveLinkTarget($true); if ($t) { return $t.FullName.TrimEnd('\', '/') }; return $null }
        for ($n = 0; $n -lt 16; $n++) {
            $t = [string](@($i.Target)[0]) -replace '^\\(?:\?\?|\\\?)\\(?=[A-Za-z]:)', ''
            if (-not $t) { return $null }
            $i = Get-Item -LiteralPath ([IO.Path]::GetFullPath([IO.Path]::Combine([IO.Path]::GetDirectoryName($i.FullName.TrimEnd('\', '/')), $t))) -Force -ErrorAction Stop
            if (-not $i.LinkType) { return $i.FullName.TrimEnd('\', '/') }
        }
        return $null
    } catch { return $null }
}
# A current location that is not a folder (Env:, HKCU:, Cert: ...) cannot be a PATH entry: $cwdReal stays $null and the comparison below is skipped.
$cwdReal = $null
if ((Get-Location).Provider.Name -eq 'FileSystem') {
    $cwdReal = Get-Real (Get-Location).Path
    if (-not $cwdReal) { Write-Fail 'The current folder could not be resolved (a link this PowerShell cannot follow?), so nothing from it can be kept off PATH - aborting.'; exit 1 }
}
$env:PATH = (@($env:PATH -split [IO.Path]::PathSeparator | Where-Object {
    $e = $_
    if (-not ($e -and [IO.Path]::IsPathRooted($e))) { return $false }
    $r = Get-Real $e
    if (-not $r) { return $false }
    if ($r -and $cwdReal -and ($r -eq $cwdReal -or $r.StartsWith($cwdReal + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase))) { return $false }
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
    $base = (Resolve-Path -LiteralPath $Installed).Path.TrimEnd('\', '/')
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
    $destBase = (Resolve-Path -LiteralPath $Dest).Path.TrimEnd('\', '/')
    foreach ($f in (Get-ChildItem -LiteralPath $Dest -Recurse -Force -File | Sort-Object { $_.FullName } -CaseSensitive)) {
        Write-Host ('  ' + (Get-Shown ($f.FullName.Substring($destBase.Length).TrimStart('\', '/') -replace '\\', '/')))
    }
    # Prerequisites for Spec Kit. This only WARNS and never changes the exit code. It does NOT read the pinned Spec Kit release or print an install command: the seeder
    # (scripts\speckit-seed.py) is the one source of the pin, its preflight prints the command, and the person runs it. The installer never runs the seeder.
    $seeder = Join-Path (Join-Path $Dest 'scripts') 'speckit-seed.py'
    Write-Host ''
    Write-Host 'Prerequisites for Spec Kit (a warning never stops the install). This report runs python3 -I -c (the Python version test) and nothing else: it only looks for uv and specify on your PATH. It prints no Spec Kit version or install command: the preflight below does.'
    if (Get-Command uv -ErrorAction SilentlyContinue) { Write-Host '  uv: found' }
    else { Write-Host '  WARNING uv: not found - Spec Kit installs through it (https://docs.astral.sh/uv/)' }
    $pyOk = $false
    $pyWord = 'python3'   # the command the next step prints: the interpreter that was DETECTED, else python3
    foreach ($cand in @(@('py', '-3'), @('python3'), @('python'))) {
        if (Get-Command $cand[0] -ErrorAction SilentlyContinue) {
            $pyArgs = @($cand | Select-Object -Skip 1) + @('-I', '-c', 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)')
            try { & $cand[0] @pyArgs *> $null; if ($LASTEXITCODE -eq 0) { $pyOk = $true; $pyWord = ($cand -join ' '); break } } catch { }
        }
    }
    if ($pyOk) { Write-Host '  python3: 3.11 or later' }
    else { Write-Host "  WARNING python3: not found or older than 3.11 - Spec Kit and this skill's scripts need 3.11 or later" }
    if (Get-Command specify -ErrorAction SilentlyContinue) { Write-Host '  specify: found' }
    else { Write-Host '  specify: not found (the preflight below says how to install it)' }
    $global:LASTEXITCODE = 0
    Write-Host @'

Next steps:
  1. Restart Claude Code (or run /skills) to pick it up.
  2. Spec Kit is not installed by this skill. The roadmap hands each feature to it, in each
     project you build in. It needs Python 3.11 or later and uv. Run, from the project:
     (The skill's helper scripts are supported on Linux and WSL 2 (tested), are expected to
     run on macOS (not tested), and are not yet supported on native Windows; the preflight
     below only reads files and git.)
'@
    Write-Host ("       " + $pyWord + " " + (Get-Lit $seeder) + " preflight --root " + (Get-Lit (Get-Location).Path))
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
