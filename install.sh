#!/usr/bin/env bash
# =============================================================================
# spec-driven-roadmap installer
#
#   curl -fsSL https://raw.githubusercontent.com/fabricandosuaideia/Spec-Driven-Roadmap/main/install.sh | bash
#
# With flags (note the `-s --`, required when piping into bash):
#   curl -fsSL .../install.sh | bash -s -- --global
#   curl -fsSL .../install.sh | bash -s -- --force
#   curl -fsSL .../install.sh | bash -s -- --check      (change nothing: say what an install would replace)
#
# Installs SKILL.md + references/ + scripts/ into .claude/skills/spec-driven-roadmap/ in
# the current project, or ~/.claude/skills/... with --global. Needs curl + tar.
#
# THREAT MODEL. This installer is written by the maintainer. Its hostile inputs are (a) the project folder it runs in (a cloned repository: file and folder
# names, the SKILL.md frontmatter and the user-modified files of an installed copy), (b) the release archive (only the files the release lists are installed) and
# (c) the environment (PATH, environment variables, exported shell functions). A hostile maintainer is OUT of scope: the static scan of scripts/invariants/installer_text.py and the
# sentinel stubs of scripts/check-installers.py are a TRIPWIRE against someone adding a command by accident, not a proof against an editor who means harm.
#
# What this installer RUNS besides the shell's own builtins: curl, tar and the core utilities (cp, mv, rm, rmdir, mkdir, mktemp, chmod, find, sort, cmp, diff, head, tail, wc, tr, cat; no gzip: tar reads the archive itself). This list is
# the list of programs of the static scan (SH_PROGRAMS of scripts/invariants/installer_text.py), and a check compares the two. Besides them:
# `python3 -I -c` (the Python version test only; -I = isolated mode: the current folder and PYTHON* variables are ignored). It reads no Spec Kit pin, runs no `specify`
# and prints no install command: the seeder's preflight does, and the person runs it. The environment is BUILT, not patched: when run from a FILE the installer re-executes
# itself under `env -i` with only HOME, TMPDIR, TERM, LANG, PATH, the SDR_* test variables and the proxy/certificate variables curl needs, which drops every exported bash function,
# BASH_ENV, ENV, CDPATH, PYTHON* and LD_* (the first bash already read BASH_ENV and loaded LD_PRELOAD: that cannot be undone from inside). The forms that re-execute are `bash install.sh`,
# `bash ./install.sh`, `bash /path/to/install.sh` and `bash -- -name.sh`: bash was handed a file, so `$0` and BASH_SOURCE both name it. The forms that CANNOT
# are a piped `curl | bash`, `bash -s`, `bash -c "$(curl ...)"`, `source install.sh` and a script bash found through PATH instead of in the current folder: there is no file to run again
# (and `$0` is never run when it is not the file bash read: a file named `bash` in a hostile folder is not executed by `bash -c`). Those forms fall back to unsetting every exported
# function, BASH_ENV, ENV, CDPATH, the six named PYTHON* variables and the six named LD_* ones. One limit stays: a function exported with the name `exec` would run before the clean
# environment exists (it needs a hostile environment, which already has BASH_ENV). PATH keeps only absolute entries that are not the current folder or inside it, and not inside the installed copy, by identity (device and inode) of the resolved path and of each parent of it: a bind mount of the
# current folder or of the copy is seen; a bind mount of a folder inside either, mounted elsewhere, is not (only the mount table says where it comes from, and it is not read),
# nor is a mount that does not keep device and inode (a loopback NFS or SMB mount, a FUSE view such as bindfs, an overlay whose lower layer is the folder).
# When no entry is left PATH is the fixed /usr/bin:/bin. From `/` or `/usr` that fallback is itself inside the current folder and is kept (reasoned from the code, not run:
# no test runs from the real `/`): from `/` every entry is dropped, /usr/local/bin with the rest, and PATH is /usr/bin:/bin.
# No path, folder name, version or archive text that this installer prints itself goes out except through `shown` (printable ASCII only) or after a strict pattern check; the messages of the programs it starts (tar, cp, mkdir, curl) are NOT filtered by it (GNU tools quote odd names; BSD/macOS untested), and none is put into a command
# string, an eval, `sh -c`, `find -exec` or `xargs`. Two installs on one folder are refused (a lock folder beside it); if an install is interrupted after the old copy was moved aside,
# the old copy is put back (a SIGKILL cannot be trapped: then it stays at <folder>.old.<pid>, and the message of the next run names the lock).
# =============================================================================

if [ -z "${BASH_VERSION-}" ]; then echo "Run this installer with bash:  bash ./install.sh" >&2; exit 1; fi
# Re-execute under a clean environment BEFORE any other command (only syntax and a few builtins are used here; an exported function named like one of them, e.g. `exec`, would run before the clean environment exists: that needs a hostile environment, which already has BASH_ENV).
# A form without a slash (`bash install.sh`) is a file of the current folder: it is passed on as ./<name>, so a name that starts with a dash is never read as an option. `$0` is run only when it is the file
# bash itself read (BASH_SOURCE[0] is it): `bash -c` has `$0` = bash and no BASH_SOURCE, so a file named `bash` in the folder is never run.
if [[ "${1-}" != "--sdr-clean-env" && -n "${BASH_SOURCE[0]-}" && "${BASH_SOURCE[0]-}" == "${0-}" && -f "${0-}" && -x /usr/bin/env ]]; then
    _a=()
    for _v in "${!SDR_@}" HOME TMPDIR TERM LANG PATH WSL_DISTRO_NAME http_proxy https_proxy HTTP_PROXY HTTPS_PROXY NO_PROXY no_proxy ALL_PROXY all_proxy CURL_CA_BUNDLE SSL_CERT_FILE SSL_CERT_DIR; do
        [[ -n "${!_v+x}" ]] && _a+=("$_v=${!_v}")
    done
    _s="$0"
    [[ "$_s" == /* || "$_s" == ./* ]] || _s="./$_s"
    exec /usr/bin/env -i "${_a[@]}" "$BASH" "$_s" --sdr-clean-env "$@"
fi
[[ "${1-}" == "--sdr-clean-env" ]] && shift
shopt -u xpg_echo   # a BASHOPTS=xpg_echo from the environment (the piped path cannot re-execute) would make echo interpret the backslashes of a folder name

set -euo pipefail

# Nothing from the folder the person is in, or from their environment, may run: a locale that treats bytes as bytes, no startup
# files for a child bash or python, and a PATH of absolute entries only.
export LC_ALL=C
IFS=$' \t\n'
while IFS= read -r _fn; do builtin unset -f -- "$_fn"; done < <(builtin compgen -A function)
unset _fn
unset BASH_ENV ENV CDPATH PYTHONPATH PYTHONSTARTUP PYTHONHOME PYTHONUSERBASE PYTHONINSPECT PYTHONWARNINGS LD_PRELOAD LD_LIBRARY_PATH LD_AUDIT LD_DEBUG LD_ORIGIN_PATH LD_PROFILE 2>/dev/null || true
case "${TMPDIR-}" in *$'\n'*) echo "TMPDIR holds a newline - aborting." >&2; exit 1 ;; esac

REPO="fabricandosuaideia/Spec-Driven-Roadmap"
BRANCH="${SDR_BRANCH:-main}"
# Where the release archives live. Only tests change it (a file:// folder), so nothing here needs the network.
ARCHIVE_BASE="${SDR_ARCHIVE_BASE:-https://github.com/${REPO}/archive/refs}"
[[ "$BRANCH" =~ ^[0-9A-Za-z._/-]{1,100}$ ]] || { echo "SDR_BRANCH holds a character this installer does not accept (letters, digits and . _ / - only)." >&2; exit 1; }
[[ "$ARCHIVE_BASE" =~ ^(https|file)://[0-9A-Za-z._/-]{1,300}$ ]] || { echo "SDR_ARCHIVE_BASE is not an https:// or file:// address of plain characters (letters, digits and . _ / - only)." >&2; exit 1; }
SKILL_NAME="spec-driven-roadmap"
SCOPE="project"
FORCE="false"
CHECK="false"
SHOW_DIFF="false"

# The skill is these files and nothing else. Used to validate the download
# before anything on disk is touched.
REQUIRED_REFS=(scope-phase.md index-phase.md decompose-phase.md seed-phase.md handover-prompt.md loop.md upgrade-project.md upgrade-notes.md manager-mode.md speckit-cycle.md verifier.md constitution-principles.md lessons.md browser-walk.md)
# Runtime scripts the skill itself invokes. Maintainer-only tooling (bump-version.sh)
# deliberately stays in the repo and is not installed.
REQUIRED_SCRIPTS=(convert-to-multi.py check-roadmap.py measure-agents.py feature-brief.py status-block.py write-agents.py plan-pipeline.py roadmap-pipeline.js manager-pipeline.js triage-probe.py record-barrier.py bench-gate.py test-edit-guard.py config-guard.py sdrlib.py gate-run.py speckit-gate.py speckit-seed.py hardware-probe.py bench-workers.py gate-facts.py destructive-scan.py lessons.py)

print_status()  { printf '→ %s\n' "$1"; }
print_success() { printf '✓ %s\n' "$1"; }
print_error()   { printf '✗ %s\n' "$1" >&2; }
# Text that came from a name on disk or a program's output, made safe for a terminal: only printable ASCII (and a tab) survives; every other byte
# (a control, an escape, a C1 byte, a bidi mark, a byte-order mark, a non-ASCII name) is dropped, here and in install.ps1 alike. Here each BYTE becomes one `?` (the locale is C); install.ps1 writes one `?` per UTF-16 unit: a non-ASCII name shows a different number of `?` in the two, which is fine, the text is for the eye only.
shown()         { local t="$1"; printf '%s' "${t//[^[:print:]]/?}"; }

# ---------------------------------------------------------------------------
# Read the version out of a SKILL.md frontmatter, which carries it as an
# indented, QUOTED scalar:
#
#     metadata:
#       version: "3.5.0"
#
# so the quotes have to come off. Pure bash — no grep/sed/awk, hence no new
# dependency and no pipeline to interact with `set -o pipefail`. A SKILL.md
# predating the field (or an unreadable one) yields "unknown" instead of
# aborting the run: under `set -e` a non-matching extractor that returns
# non-zero would kill the install, and a missing version is not a reason to
# refuse to install.
# ---------------------------------------------------------------------------
skill_version() {
    local file="$1" line version="" in_frontmatter="false"
    [[ -r "$file" ]] || { echo "unknown"; return 0; }
    # `|| [[ -n "$line" ]]` so a final line without a trailing newline is still
    # seen; `${line%$'\r'}` so a CRLF checkout does not smuggle a \r into the
    # version string and make every comparison differ.
    while IFS= read -r line || [[ -n "$line" ]]; do
        line="${line%$'\r'}"
        line="${line#$'\xef\xbb\xbf'}"  # a byte-order mark (a Windows editor adds one) would hide the opening ---
        if [[ "$line" == "---" ]]; then
            if [[ "$in_frontmatter" == "true" ]]; then break; fi
            in_frontmatter="true"
            continue
        fi
        if [[ "$in_frontmatter" == "true" ]] && [[ "$line" =~ ^[[:space:]]*version:[[:space:]]*\"?([^\"[:space:]]+) ]]; then
            version="${BASH_REMATCH[1]}"
            break
        fi
    done < "$file"
    [[ "$version" =~ ^[0-9A-Za-z.+-]{1,32}$ ]] || version=""   # a version is a short plain word: anything else (an escape, a quote, a long text) is "unknown" and is never put in a URL
    echo "${version:-unknown}"
}

show_help() {
    cat << EOF
Usage: install.sh [OPTIONS]

Install the spec-driven-roadmap Claude Code skill.

Options:
    --global      Install to ~/.claude/skills/${SKILL_NAME}/
                   (default: ./.claude/skills/${SKILL_NAME}/)
    --force       Overwrite an existing install without prompting
    --check       Change nothing: print the installed version, the available one, and
                  which files of the installed copy differ from the release it claims to be
    --diff        With the list of changed files, also print what each one changed (a unified diff against
                  the release, at most 80 lines per file) - the way to learn what a local patch was for
    -h, --help    Show this help message

Examples:
    curl -fsSL <url>/install.sh | bash
    curl -fsSL <url>/install.sh | bash -s -- --global
    curl -fsSL <url>/install.sh | bash -s -- --force
    ./install.sh --global --force

When piping into bash, flags MUST come after \`-s --\`; \`| bash --global\`
is parsed by bash itself and fails.
EOF
    exit "${1:-0}"
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --global) SCOPE="global"; shift ;;
        --force)  FORCE="true"; shift ;;
        --check)  CHECK="true"; shift ;;
        --diff)   SHOW_DIFF="true"; shift ;;
        -h|--help) show_help 0 ;;
        *) print_error "Unknown option: $(shown "$1")"; show_help 2 ;;
    esac
done

if [[ "$SCOPE" == "global" ]]; then
    [[ -n "${HOME-}" ]] || { print_error "HOME is not set, so --global has nowhere to install: set HOME to your home folder and run again."; exit 1; }
    DEST="$HOME/.claude/skills/$SKILL_NAME"
else
    DEST="$PWD/.claude/skills/$SKILL_NAME"   # $PWD, never $(pwd): a command substitution strips a trailing newline of the folder name
fi
[[ "$DEST" == /* ]] || { print_error "The destination is not an absolute path ($(shown "$DEST")): HOME is relative?"; exit 1; }
DEST_SHOWN="$(shown "$DEST")"
# The PATH is cleaned HERE, once DEST is known: an entry survives only when it is an absolute path that is not the current folder or inside it, and not inside the
# installed copy, compared by identity (device and inode) of the resolved path and of each parent of it (so `$PWD/.`, `$PWD//`, `$PWD/sub/..`, a symbolic link to it and a
# bind mount of it are the same folder; the entry's text is also compared with the installed copy's path, which may not exist yet). NOT seen: a bind mount of a folder
# INSIDE the current folder or the copy, mounted elsewhere (no parent of its mount point is either folder; only the mount table says where it comes from, and it is not read),
# and a mount that does not keep device and inode (a loopback NFS or SMB mount, a FUSE view such as bindfs, an overlay whose lower layer is the folder).
cwd_real="$(cd -P . && printf '%sx' "$PWD")"; cwd_real="${cwd_real%x}"
safe_path=""; rest="${PATH-}:"
while [[ -n "$rest" ]]; do
    entry="${rest%%:*}"; rest="${rest#*:}"
    [[ "$entry" == /* ]] || continue
    [[ "$entry" -ef . ]] && continue
    real="$(cd -P -- "$entry" 2>/dev/null && printf '%sx' "$PWD")" || real=""
    real="${real%x}"
    # the current folder, the installed copy, or anything inside either: the resolved path and each parent of it compared by identity (-ef: same device and inode),
    # so a bind mount of the current folder or of the copy (a spelling no link explains) is seen too; a bind mount of a folder inside either, mounted elsewhere, is not
    if [[ -n "$real" ]]; then
        up="$real"; drop=""
        while [[ -n "$up" ]]; do
            if [[ "$up" -ef "$cwd_real" ]] || [[ -e "$DEST" && "$up" -ef "$DEST" ]]; then drop=1; break; fi
            [[ "$up" == / ]] && break
            up="${up%/*}"; up="${up:-/}"
        done
        [[ -n "$drop" ]] && continue
    fi
    [[ "$entry" == "$DEST" || "$entry" == "$DEST"/* ]] && continue
    safe_path="${safe_path:+$safe_path:}$entry"
done
# When no entry is left, PATH is the installer's own fixed /usr/bin:/bin (not an entry of the environment), kept even when the current folder holds it. Reasoned from the
# code, not run (no test runs from the real `/`): from `/` every entry is inside the current folder and is dropped (/usr/local/bin with the rest), so PATH is exactly
# /usr/bin:/bin, which lies inside the current folder; from `/usr` the entries under /usr go, the fallback is again inside the current folder, and any entry elsewhere is kept
# alone (then no fallback: curl or tar found only under /usr is missing, and said). A folder that holds the system's own programs is not a project folder; without the
# fallback no curl is found. The suite runs the same shape in a scratch folder that holds every entry.
PATH="${safe_path:-/usr/bin:/bin}"; export PATH
unset safe_path rest entry real cwd_real up drop
# The installed copy is never reached through a link, and never a plain file: --check, --force and the swap all look at what is
# really there, and a link would show the folder it points at as "unchanged" while that folder holds a patch.
if [[ -L "$DEST" ]]; then
    print_error "$DEST_SHOWN is a symbolic link. The installer does not follow it: remove the link, or install somewhere else."
    exit 1
fi
# Neither is any folder ABOVE it that already exists: a cloned project may carry `.claude -> ../elsewhere`, and the install would write there. Project install: every component
# from the project folder down to the installed copy must not be a link. --global: ~/.claude and ~/.claude/skills may be links the person made (a dotfiles repository), and are
# followed ONLY when they resolve inside HOME; one that leads outside HOME, or to nothing, is refused.
_root="${DEST%/*/*/*}"   # the project folder (or HOME): DEST is <root>/.claude/skills/<name>
if [[ "$SCOPE" == "global" ]]; then _home_real="$(cd -P -- "$HOME" 2>/dev/null && printf '%sx' "$PWD")" || _home_real=""; _home_real="${_home_real%x}"; fi
for _c in .claude .claude/skills; do
    _p="$_root/$_c"
    [[ -L "$_p" ]] || continue
    if [[ "$SCOPE" == "global" ]]; then
        _real="$(cd -P -- "$_p" 2>/dev/null && printf '%sx' "$PWD")" || _real=""; _real="${_real%x}"
        [[ -n "$_real" && -n "$_home_real" && ( "$_real" == "$_home_real" || "$_real" == "$_home_real"/* ) ]] && continue
        print_error "$(shown "$_p") is a symbolic link that leads outside your home folder (or to nothing): the installer does not write through it. Point it inside $(shown "$HOME"), or remove it."
    else
        print_error "$(shown "$_p") is a symbolic link: this project would make the installer write outside it. The installer does not follow it: remove the link, or install with --global."
    fi
    exit 1
done
unset _p _c _root _real _home_real
if [[ -e "$DEST" && ! -d "$DEST" ]]; then
    print_error "$DEST_SHOWN exists and is not a folder - aborting."
    exit 1
fi

# ---------------------------------------------------------------------------
# WSL + a Windows folder. From a PowerShell terminal `| bash` is not Git Bash,
# it is the WSL launcher (WindowsApps\bash.exe): the install lands in the right
# folder but the person's terminal is now Linux. Say so, once, and carry on —
# working in WSL on /mnt/c is legitimate, so this warns and never refuses.
# ---------------------------------------------------------------------------
if [[ "$SCOPE" == "project" && -n "${WSL_DISTRO_NAME:-}" && "$PWD" == /mnt/[a-z]/* ]]; then
    printf '%s\n' "Note: this is WSL (Linux), installing into a Windows folder ($(shown "$PWD"))." >&2
    echo "If you meant to stay in PowerShell, press Ctrl+C now and run the native installer instead:" >&2
    echo "  irm https://raw.githubusercontent.com/${REPO}/${BRANCH}/install.ps1 | iex" >&2
    echo "" >&2
fi

for bin in curl tar; do
    type -P "$bin" >/dev/null 2>&1 || { print_error "'$bin' is required but not on PATH."; exit 1; }
done

# ---------------------------------------------------------------------------
# Overwrite guard.
#
# Read from the terminal, never stdin: under `curl | bash` the script body IS
# stdin, so a bare `read` swallows the next line of the script instead of user
# input. With no tty (CI, nested pipe) we refuse rather than guess, so the
# failure is visible instead of masquerading as a user cancellation.
# ---------------------------------------------------------------------------
if [[ -d "$DEST" && "$FORCE" != "true" && "$CHECK" != "true" ]]; then
    printf '%s\n' "An existing install was found at: $DEST_SHOWN"
    # Test by OPENING /dev/tty, not by `[[ -r /dev/tty ]]`: in containers the
    # path can exist and still fail to open, and a failed redirect would fall
    # through to an empty answer — i.e. a silent cancel, the very bug this
    # guard exists to avoid.
    if { exec 3< /dev/tty; } 2>/dev/null; then
        read -r -p "Overwrite it? (y/N) " REPLY <&3 || REPLY=""
        exec 3<&-
        if [[ ! "$REPLY" =~ ^[Yy]$ ]]; then
            echo "Installation cancelled."
            exit 0
        fi
    else
        print_error "Non-interactive shell and $DEST_SHOWN already exists."
        echo "Re-run with --force to overwrite:" >&2
        echo "  curl -fsSL <url>/install.sh | bash -s -- --force" >&2
        exit 1
    fi
fi

# ---------------------------------------------------------------------------
# What did the project change in its copy of the skill? An installed copy that was patched locally (a fix the
# project needed before it reached a release) is replaced by a plain install without a word, and the setting
# that depended on the patch silently stops working. The comparison is against the release the copy CLAIMS to be:
# its own version's archive. The files of the installed copy are the ones compared, so maintainer-only files of
# the release are never reported as missing. Any failure here (no network, no such tag) only means "could not
# check": it never stops an install.
# ---------------------------------------------------------------------------
fetch_release_tree() {          # $1 = version; sets REL_TREE to the extracted tree (a global: a command substitution would strip a trailing newline of a name), or returns 1
    local version="$1" out="$TMP_DIR/old.tar.gz" dir="$TMP_DIR/old" d
    REL_TREE=""
    [[ "$version" != "unknown" ]] || return 1
    curl -fsSLg "${ARCHIVE_BASE}/tags/v${version}.tar.gz" -o "$out" 2>/dev/null || return 1
    ! archive_has_links "$out" || return 1
    mkdir -p -- "$dir" && tar -xzf "$out" -C "$dir" 2>/dev/null || return 1
    for d in "$dir"/Spec-Driven-Roadmap-*/; do
        if [[ -d "$d" && ! -L "${d%/}" ]]; then REL_TREE="${d%/}"; return 0; fi
    done
    return 1
}

local_changes() {               # $1 = installed dir, $2 = the release's tree; writes "<kind> <path>" lines to $TMP_DIR/changes; returns 1 when the folder could not be read completely
    # Everything under the installed copy that is not a plain file of the release: a file the project changed or added, a symbolic link (to anything), a
    # special file (a pipe, a socket, a device: never opened, so it cannot hang), a folder it added that holds nothing. find does not follow links, and
    # -type d -empty keeps a user's empty folder from being deleted without a word. Only a .pyc inside a folder named exactly __pycache__ and the
    # top-level .skill-meta.json are left out (what Python and the skill itself write); a changed file MODE is not reported and the modification time is ignored.
    local f rel list="$TMP_DIR/list" out="$TMP_DIR/changes" rc=0
    : > "$out"
    find "$1" -mindepth 1 \( ! -type d -o -type d -empty \) -print0 > "$list" 2>/dev/null || rc=1
    while IFS= read -r -d '' f; do
        rel="${f#"$1"/}"
        if [[ -L "$f" ]]; then printf '%s\n' "symlink  $(shown "$rel")" >> "$out"; continue; fi
        if [[ -d "$f" ]]; then
            [[ "${rel##*/}" == "__pycache__" ]] || printf '%s\n' "emptydir $(shown "$rel")" >> "$out"
            continue
        fi
        case "$rel" in */__pycache__/*.pyc|__pycache__/*.pyc|.skill-meta.json) [[ -f "$f" ]] && continue ;; esac
        if [[ ! -f "$2/$rel" ]]; then printf '%s\n' "added    $(shown "$rel")" >> "$out"
        elif [[ ! -f "$f" ]]; then printf '%s\n' "modified $(shown "$rel")" >> "$out"   # a pipe, socket or device where the release has a file: never opened
        elif ! cmp -s "$f" "$2/$rel"; then printf '%s\n' "modified $(shown "$rel")" >> "$out"; fi
    done < <(sort -z "$list")
    return "$rc"
}

# No link and no hard link may come out of an archive: a link member would be copied into the skill as a link, or let a later member be
# written through it. Refused before anything is extracted, and again on what was extracted.
archive_has_links() {           # $1 = a .tar.gz; true when any member is a symbolic or hard link
    local line
    while IFS= read -r line; do
        case "$line" in l*|h*) return 0 ;; esac
    done < <(tar -tvzf "$1" 2>/dev/null)
    return 1
}
tree_has_links() {              # $1 = an extracted folder; a find that fails counts as "links found" (fail closed)
    local out
    out="$(find "$1" \( -type l -o \( -type f -links +1 \) \) -print -quit)" || return 0
    [[ -n "$out" ]]
}

TMP_DIR="$(mktemp -d)"
STAGE="${DEST}.tmp.$$"
BACKUP=""
LOCK="${DEST}.lock"
LOCK_HELD="false"
cleanup() {
    local rc=$?
    trap - EXIT
    # interrupted after the old copy was moved aside and before the new one was in place: put the old one back, or say where it is
    if [[ -n "$BACKUP" && ! -e "$DEST" && -e "$BACKUP" ]]; then
        if mv -- "$BACKUP" "$DEST" 2>/dev/null; then echo "The previous copy was put back." >&2; else printf '%s\n' "Your previous copy is at $(shown "$BACKUP")" >&2; fi
    elif [[ -n "$BACKUP" && -e "$BACKUP" ]]; then
        printf '%s\n' "The install is in place; the previous copy is still at $(shown "$BACKUP") (remove it when you do not need it)." >&2
    fi
    # the lock goes FIRST: a failure to remove the temporary files below must never leave it behind and refuse the next install
    if [[ "$LOCK_HELD" == "true" ]]; then rmdir -- "$LOCK" 2>/dev/null || true; fi
    chmod -R u+w -- "$TMP_DIR" "$STAGE" 2>/dev/null || true   # a release archive may hold read-only folders
    rm -rf -- "$TMP_DIR" "$STAGE" 2>/dev/null || true
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

print_status "Downloading $SKILL_NAME ($BRANCH)..."
TARBALL_URL="${ARCHIVE_BASE}/heads/${BRANCH}.tar.gz"
if ! curl -fsSLg "$TARBALL_URL" -o "$TMP_DIR/skill.tar.gz"; then
    print_error "Failed to download $TARBALL_URL"
    echo "If the repository is private, GitHub returns 404 to unauthenticated" >&2
    echo "requests. This installer only downloads — it has no local-source mode," >&2
    echo "so re-running it from a checkout fails the same way. From a clone:" >&2
    DEST_Q="$(printf '%q' "$DEST")"   # as the person must type it: a space or a shell character in the path is escaped
    echo "  mkdir -p ${DEST_Q}/scripts && cp -r SKILL.md references ${DEST_Q}/" >&2
    echo "  cp scripts/{convert-to-multi.py,check-roadmap.py,measure-agents.py,feature-brief.py,status-block.py,write-agents.py,plan-pipeline.py,roadmap-pipeline.js,manager-pipeline.js,triage-probe.py,record-barrier.py,bench-gate.py,test-edit-guard.py,config-guard.py,sdrlib.py,gate-run.py,speckit-gate.py,speckit-seed.py,hardware-probe.py,bench-workers.py,gate-facts.py,destructive-scan.py,lessons.py} ${DEST_Q}/scripts/" >&2
    exit 1
fi

if archive_has_links "$TMP_DIR/skill.tar.gz"; then
    print_error "The archive holds a symbolic or hard link - aborting (nothing was extracted or installed)."
    exit 1
fi
tar -xzf "$TMP_DIR/skill.tar.gz" -C "$TMP_DIR"
if tree_has_links "$TMP_DIR"; then
    print_error "The archive holds a symbolic or hard link - aborting (nothing was installed)."
    exit 1
fi
# -print -quit rather than `| head -n1`: no pipeline, so no SIGPIPE interaction
# with `set -o pipefail`.
SRC_DIR=""
for d in "$TMP_DIR"/Spec-Driven-Roadmap-*/; do
    if [[ -d "$d" && ! -L "${d%/}" ]]; then SRC_DIR="${d%/}"; break; fi
done

# Validate the payload BEFORE touching the destination. A partial archive that
# yielded SKILL.md but no references/ would install a skill whose every
# procedure link is dead — silent capability loss.
[[ -n "$SRC_DIR" && -f "$SRC_DIR/SKILL.md" ]] || { print_error "Archive has no SKILL.md — aborting."; exit 1; }
[[ -d "$SRC_DIR/references" ]] || { print_error "Archive has no references/ — aborting."; exit 1; }
for ref in "${REQUIRED_REFS[@]}"; do
    [[ -f "$SRC_DIR/references/$ref" ]] || { print_error "Archive is missing references/$ref — aborting."; exit 1; }
done
for scr in "${REQUIRED_SCRIPTS[@]}"; do
    [[ -f "$SRC_DIR/scripts/$scr" ]] || { print_error "Archive is missing scripts/$scr — aborting."; exit 1; }
done

# Announce which version is going in, and which one it displaces. This is the
# only moment in the flow where the downloaded version and the one already on
# disk are both available — say it out loud, or a user sitting on an old install
# has no way to tell.
NEW_VERSION="$(skill_version "$SRC_DIR/SKILL.md")"
OLD_VERSION="none"
if [[ -d "$DEST" ]]; then
    OLD_VERSION="$(skill_version "$DEST/SKILL.md")"
    if [[ "$CHECK" == "true" ]]; then
        if [[ "$OLD_VERSION" == "$NEW_VERSION" ]]; then print_status "installed $OLD_VERSION is the version available"
        else print_status "installed $OLD_VERSION, available $NEW_VERSION"; fi
    elif [[ "$OLD_VERSION" == "$NEW_VERSION" ]]; then
        print_status "already at $NEW_VERSION — reinstalling"
    else
        print_status "installing $NEW_VERSION (replacing $OLD_VERSION)"
    fi
elif [[ "$CHECK" == "true" ]]; then
    print_status "nothing installed here; available $NEW_VERSION"
else
    print_status "installing $NEW_VERSION"
fi

CHANGES=""
UNREADABLE="false"
if [[ -d "$DEST" ]]; then
    if fetch_release_tree "$OLD_VERSION" && [[ -n "$REL_TREE" ]]; then
        local_changes "$DEST" "$REL_TREE" || UNREADABLE="true"
        CHANGES="$(<"$TMP_DIR/changes")"
        if [[ "$UNREADABLE" == "true" ]]; then
            echo "! the installed copy could not be read completely (a folder or file of it is not readable): what a install would replace cannot be verified."
        fi
        if [[ -n "$CHANGES" ]]; then
            echo "! $(printf '%s\n' "$CHANGES" | wc -l | tr -d ' ') file(s) of the installed copy differ from the released v${OLD_VERSION}, and an install REPLACES them:"
            shown_n=0
            while IFS= read -r line; do
                shown_n=$((shown_n + 1))
                if [[ "$shown_n" -le 50 ]]; then printf '    %s\n' "$line"; fi
            done <<< "$CHANGES"
            if [[ "$shown_n" -gt 50 ]]; then echo "    ... and $((shown_n - 50)) more (not listed here)"; fi
            echo "  If a setting of the project depended on a local patch, it stops working after this install."
            if [[ "$SHOW_DIFF" == "true" ]]; then
                while IFS= read -r line; do
                    kind="${line%% *}"; rel="${line#* }"; rel="${rel#"${rel%%[![:space:]]*}"}"
                    [[ "$kind" == "modified" ]] || continue
                    echo ""; printf '%s\n' "--- $rel (release v${OLD_VERSION} -> installed copy)"
                    if [[ ! -f "$DEST/$rel" || ! -f "$REL_TREE/$rel" ]]; then echo "  (not a regular file: not compared)"; continue; fi
                    diff -u "$REL_TREE/$rel" "$DEST/$rel" | tail -n +3 | head -n 80 | while IFS= read -r dl; do printf '%s\n' "$(shown "$dl")"; done || true
                done <<< "$CHANGES"
            fi
        elif [[ "$UNREADABLE" != "true" ]]; then
            print_status "the installed copy is the released v${OLD_VERSION}, unchanged - nothing local to lose"
        fi
    else
        print_status "could not check the installed copy for local changes (no archive of v${OLD_VERSION} to compare with)"
    fi
fi
if [[ "$CHECK" == "true" ]]; then
    echo "--check: nothing was changed. installed: ${OLD_VERSION:-none}  available: $NEW_VERSION"
    exit 0
fi
# A local change is the one thing in an install that cannot be undone from the archive: ask again, with the list in
# front of the person, unless they already said --force. A copy that could not be read completely is refused without --force.
if [[ "$UNREADABLE" == "true" && "$FORCE" != "true" ]]; then
    print_error "The installed copy could not be verified. Re-run with --force to replace it anyway (the old copy is kept beside it until the new one is in place)."
    exit 1
fi
if [[ -n "$CHANGES" && "$FORCE" != "true" ]]; then
    if { exec 3< /dev/tty; } 2>/dev/null; then
        read -r -p "Replace them anyway? (y/N) " REPLY <&3 || REPLY=""
        exec 3<&-
        [[ "$REPLY" =~ ^[Yy]$ ]] || { echo "Installation cancelled."; exit 0; }
    else
        print_error "Non-interactive shell and the installed copy has local changes. Re-run with --force to replace them."
        exit 1
    fi
fi

# One install at a time: a lock folder beside the destination (mkdir is atomic). A leftover one (a SIGKILL cannot be trapped) is named, never removed for the person.
mkdir -p -- "${DEST%/*}"
if ! mkdir -- "$LOCK" 2>/dev/null; then
    if [[ -d "$LOCK" && ! -L "$LOCK" ]]; then lock_kind="folder"; else lock_kind="file or link"; fi
    print_error "Another install is running here, or one was killed: $(shown "$LOCK") exists (a $lock_kind). If none is running, remove it with:  rm -r $(printf '%q' "$LOCK")   (an interrupted install can also leave the previous copy at $(shown "$DEST").old.<number>)"
    exit 1
fi
LOCK_HELD="true"
# Stage into a sibling, then swap. The destination is never left half-written.
print_status "Installing to $DEST_SHOWN..."
rm -rf -- "$STAGE"
mkdir -p -- "$STAGE"
cp -- "$SRC_DIR/SKILL.md" "$STAGE/"
# Only the files named above are installed (never the whole folder of the archive): a file the release does not list is not part of the skill.
mkdir -p -- "$STAGE/references"
for ref in "${REQUIRED_REFS[@]}"; do
    cp -- "$SRC_DIR/references/$ref" "$STAGE/references/"
done
mkdir -p -- "$STAGE/scripts"
for scr in "${REQUIRED_SCRIPTS[@]}"; do
    cp -- "$SRC_DIR/scripts/$scr" "$STAGE/scripts/"
    chmod +x "$STAGE/scripts/$scr"
done

mkdir -p -- "${DEST%/*}"
# The installed copy is moved ASIDE, never deleted first: if the new one cannot be put in place the old one comes back, and the person is never left with nothing.
if [[ -e "$DEST" ]]; then
    BACKUP="${DEST}.old.$$"
    rm -rf -- "$BACKUP" 2>/dev/null || true
    mv -- "$DEST" "$BACKUP" || { print_error "Could not move the installed copy aside - nothing was changed."; exit 1; }
fi
if ! mv -- "$STAGE" "$DEST"; then
    [[ -z "$BACKUP" ]] || mv -- "$BACKUP" "$DEST" || true
    print_error "Could not put the new copy in place - the previous one was restored."
    exit 1
fi
if [[ -n "$BACKUP" ]]; then
    if rm -rf -- "$BACKUP" 2>/dev/null; then BACKUP=""; else echo "Note: the previous copy could not be removed completely; it is still at $(shown "$BACKUP")" >&2; BACKUP=""; fi
fi

if [[ "$NEW_VERSION" == "unknown" ]]; then
    print_success "$SKILL_NAME (version unknown) installed at $DEST_SHOWN"
else
    print_success "$SKILL_NAME v$NEW_VERSION installed at $DEST_SHOWN"
fi
echo ""
echo "Installed:"
# Every file of the installed copy, not only the ones the lists name (a name is passed to printf as an argument, never put in a pattern or a script).
while IFS= read -r -d '' f; do
    printf '  %s\n' "$(shown "${f#"$DEST"/}")"
done < <(find "$DEST" -mindepth 1 ! -type d -print0 | sort -z)
# ---------------------------------------------------------------------------
# Prerequisites for Spec Kit. This only WARNS and never changes the exit code. It does NOT read the pinned Spec Kit release or print an install command:
# the seeder (scripts/speckit-seed.py) is the one source of the pin, its preflight prints the command, and the person runs it. The installer never runs the seeder.
# ---------------------------------------------------------------------------
PREFLIGHT_PATH="$(printf '%q' "$DEST/scripts/speckit-seed.py")"   # as the person must type it: a space or a shell character in the path is escaped
PROJECT_Q="$(printf '%q' "$PWD")"
echo ""
echo "Prerequisites for Spec Kit (a warning never stops the install). This report runs python3 -I -c (the Python version test) and nothing else: it only looks for uv and specify on your PATH. It prints no Spec Kit version or install command: the preflight below does."
if type -P uv >/dev/null 2>&1; then echo "  uv: found"; else echo "  WARNING uv: not found - Spec Kit installs through it (https://docs.astral.sh/uv/)"; fi
if type -P python3 >/dev/null 2>&1 && python3 -I -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1; then
    echo "  python3: 3.11 or later"
else
    echo "  WARNING python3: not found or older than 3.11 - Spec Kit and this skill's scripts need 3.11 or later"
fi
if type -P specify >/dev/null 2>&1; then echo "  specify: found"; else echo "  specify: not found (the preflight below says how to install it)"; fi
cat << EOF

Next steps:
  1. Restart Claude Code (or run /skills) to pick it up.
  2. Spec Kit is not installed by this skill. The roadmap hands each feature to it, in each
     project you build in. It needs Python 3.11 or later and uv. Run, from the project:
       python3 ${PREFLIGHT_PATH} preflight --root ${PROJECT_Q}
     It prints the pinned install command and what else is missing, and installs nothing.
     After you install Spec Kit with the command it prints, commit .specify/ (the pipeline's
     lane worktrees need it tracked) and the Spec Kit skills under .claude/skills/ (a skill
     left untracked is refused the same way).
  3. Start it with any of:
       "generate a roadmap from docs/PRD.md"
       "plan product"            (interview - when you have no document yet)
       "I don't know what to build yet"
  4. Later, to see whether a newer version is out, compare the \`version:\` line
     in your installed SKILL.md with the one in the repo — the README's
     "Which version do I have?" section has the one-liner that does it.
EOF
