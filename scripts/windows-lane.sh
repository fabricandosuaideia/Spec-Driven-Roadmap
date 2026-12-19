#!/usr/bin/env bash
# Layer: maintainer
#
# windows-lane.sh - the Windows lane: the kernel's Windows replay and the shipped self-tests run by the native Windows Python, from WSL.
#
#   bash scripts/windows-lane.sh <repo root> <output dir> <windows python>
#
# <windows python> is the py.exe launcher; every step runs once under `-3.13` and once under `-3.12` through it. What runs is HEAD of
# <repo root> (`git archive`), copied into a run folder in the Windows temporary folder; the steps are:
#   WL-1  `--help` of every scripts/*.py of that tree whose first 40 lines carry no `Layer: maintainer`: a `usage:` first line and exit 0;
#         sdrlib.py exit 0 and no output (a library);
#   WL-2  the Windows table's key that --script-keys does not print (check-windows.py's replay), judged by require_cases.py --table;
#   WL-3  every key --script-keys prints (one shipped self-test each), judged the same way.
# No key is typed here: the keys, their commands and their ceilings are read from scripts/fixtures/pipeline/required-cases-windows.json
# at run time (`require_cases.py --table ... --script-keys` and `--ceiling <key>`). A key's step is red ONLY by its ceiling C: it is run
# once more, alone, at min(2C, 3600) and both walls are logged (green at or under C: `slow once`; in (C, 2C]: `slow`, raise the ceiling;
# timed out again: red). A key whose `--ceiling` prints a measureS of 3600 is run once at 3600 s with no retry and a `measured:` line is
# printed (a record only). The `--help` ceiling is 120 s.
#
# The verdict of each step is read from the `.rc` file the Windows side writes (the full return code; WSL hands back only its low 8
# bits): a missing `.rc`, or a WSL exit that is not that code modulo 256, is a red of this harness (class H). `leaked=<n>` above 0 is a
# red of that script (it left processes). Logs are redacted (the Windows user's name, in its path spellings and bare, and the run
# folder) before they are copied to <output dir>/<run name>/; a form found again in the copies' bytes (UTF-8 or UTF-16LE) deletes them
# and is class H. The raw logs never leave the run folder, which is removed at the end.
#
# Exit: 0 every step green, 1 a step red, 2 could not start (usage, a script under scripts/ that differs from HEAD, no PowerShell, no
# temporary folder or one `wslpath` cannot translate, no replay key for WL-2), 3 class H (a case-sensitive run folder, a Windows user
# name or profile leaf that could not be read for the redaction, a missing or inconsistent .rc file, a redaction that left a form behind).
# Every line printed names the run folder `<win-temp>/<run name>` and files relative to it or to the repository, and from the line
# after `w_err` is defined every stderr line, the script's and its children's, reaches the terminal only through that one filter.
set -uo pipefail

if [ "$#" -ne 3 ]; then
    printf 'usage: bash scripts/windows-lane.sh <repo root> <output dir> <windows python>\n' >&2
    exit 2
fi
ROOT="$1"
OUT="$2"
WINPY="$3"
TABLE="$ROOT/scripts/fixtures/pipeline/required-cases-windows.json"
REQ="$ROOT/scripts/fixtures/pipeline/require_cases.py"

changed="$(env -u GIT_DIR -u GIT_INDEX_FILE -u GIT_OBJECT_DIRECTORY -u GIT_ALTERNATE_OBJECT_DIRECTORIES -u GIT_NAMESPACE -u GIT_WORK_TREE -u GIT_COMMON_DIR -u GIT_PREFIX git -C "$ROOT" status --porcelain -- scripts/)" || {
    printf 'windows-lane: git cannot read %s\n' "$ROOT" >&2
    exit 2
}
if [ -n "$changed" ]; then
    printf 'windows-lane: a script differs from HEAD; commit it first (the Windows lane judges HEAD):\n%s\n' "$changed" >&2
    exit 2
fi
python3 -B "$REQ" --table "$TABLE" --script-keys > /dev/null || {
    printf 'windows-lane: the Windows table cannot be read (require_cases.py --script-keys), so nothing ran\n' >&2
    exit 2
}
PS="$(command -v powershell.exe || true)"
if [ -z "$PS" ]; then
    printf 'windows-lane: powershell.exe is not reachable from here, so nothing ran\n' >&2
    exit 2
fi
pwsh_line() {
    timeout 60 "$PS" -NoProfile -NonInteractive -Command "$1" < /dev/null 2>/dev/null | tr -d '\r' | sed -n '1p'
}
WT="$(pwsh_line '[IO.Path]::GetTempPath()')"
if [ -z "$WT" ]; then
    printf 'windows-lane: the Windows temporary folder could not be read, so nothing ran\n' >&2
    exit 2
fi
WTU="$(wslpath -u "$WT" 2>/dev/null)"
WTU="${WTU%/}"
if [ -z "$WTU" ]; then
    printf 'windows-lane: wslpath could not translate the Windows temporary folder, so nothing ran\n' >&2
    exit 2
fi
RUN="sdr-win-lane-$(date -u +%Y%m%dT%H%M%SZ)-$$"
W="$WTU/$RUN"
SHOWN="<win-temp>/$RUN"
if ! [[ "$RUN" =~ ^sdr-win-[a-z0-9-]+-[0-9TZ]+-[0-9]+$ ]] || [ -e "$W" ]; then
    printf 'windows-lane: the run folder %s exists or is misnamed, so nothing ran\n' "$SHOWN" >&2
    exit 2
fi
LOGS="$OUT/$RUN"
# The stderr of a command run on the run folder, shown with the run folder as `<win-temp>/<run name>` (never its raw path); a last
# line without a newline is printed too. It writes to fd 3, the real stderr saved by the exec below.
w_err() {
    local l
    while IFS= read -r l || [ -n "$l" ]; do
        l="${l//"$W"/$SHOWN}"
        printf '%s\n' "${l//"$WTU"/<win-temp>}" >&3
    done
}
# From here on every stderr line, the script's and its children's, goes through w_err; the EXIT trap closes it and waits for the
# filter, so the last lines are neither lost nor printed after the script has returned. After a signal (TERM, HUP) bash cannot `wait`
# for the filter, so the trap polls it instead, for at most 5 s (50 x 0.1 s), and the script still ends with the signal's code.
exec 3>&2 2> >(w_err)
W_ERR_PID=$!
CMD="$(command -v cmd.exe || true)"

cleanup() {
    local l
    [ -n "${W:-}" ] && [ "$W" = "$WTU/$RUN" ] && [[ "$RUN" =~ ^sdr-win-[a-z0-9-]+-[0-9TZ]+-[0-9]+$ ]] || return 0
    [ -e "$W" ] || return 0
    while IFS= read -r l; do   # a junction a case left: removed by cmd.exe's rmdir first (never its target), then as a link
        [ -n "$l" ] || continue
        [ -n "$CMD" ] && "$CMD" /c rmdir "$(wslpath -w "$l")" < /dev/null > /dev/null 2>&1
        [ -L "$l" ] && rm -f -- "$l" 2>/dev/null
    done < <(find "$W" -type l 2>/dev/null)
    rm -rf -- "$W" 2>&1 >/dev/null | w_err
    if [ -e "$W" ]; then
        printf 'windows-lane: %s could not be removed entirely; remove it by its exact path\n' "$SHOWN" >&2
    fi
}
on_exit() {   # the exit code is kept: this trap never calls exit
    cleanup
    exec 2>&3
    wait "$W_ERR_PID" 2>/dev/null || { t=0; while kill -0 "$W_ERR_PID" 2>/dev/null && [ "$t" -lt 50 ]; do sleep 0.1; t=$((t + 1)); done; }
}
trap on_exit EXIT

mkdir "$W" "$W/tmp" "$W/home" "$W/src" "$W/out" 2>&1 >/dev/null | w_err || exit 2
: > "$W/home/gitconfig"

# The run folder must be case-insensitive, as Windows folders are: a case-sensitive one (a WSL per-directory flag) would pass the
# case-insensitivity cases as Linux does and hide them (class H).
: > "$W/tmp/a"
if [ ! -e "$W/tmp/A" ]; then
    printf 'windows-lane: class H: the run folder %s is case-sensitive, so no step ran\n' "$SHOWN" >&2
    exit 3
fi
rm -f -- "$W/tmp/a" 2>&1 >/dev/null | w_err

env -u GIT_DIR -u GIT_INDEX_FILE -u GIT_OBJECT_DIRECTORY -u GIT_ALTERNATE_OBJECT_DIRECTORIES -u GIT_NAMESPACE -u GIT_WORK_TREE -u GIT_COMMON_DIR -u GIT_PREFIX git -C "$ROOT" archive --format=tar HEAD | { tar -x -C "$W/src" 2>&1 >/dev/null | w_err; } || {
    printf 'windows-lane: git archive of HEAD into %s/src failed\n' "$SHOWN" >&2
    exit 2
}

# wrun.py: the Windows side of each step (its text is the harness's reviewed copy, pasted byte for byte).
cat 2>&1 > "$W/wrun.py" <<'SDR_WRUN_PY_EOF' | w_err
"""wrun.py - the Windows side of the Windows lane's harness (WINDOWS-PORT.md §4.1 and R2.10). Runs under Windows Python (py.exe), never on POSIX.

    py -<v> -B -I wrun.py [--cwd DIR] <rc file> <ceiling seconds> <src dir> <script> [args...]

<script> is a name under <src>\\scripts\\ (e.g. gate-run.py) or an absolute path (the WL-0 probe). The child is
    [sys.executable, "-B", "-u", "-I", <script path>, *args] (-u: unbuffered, so a killed or hung log ends at its last line), cwd=<src>, stdin=DEVNULL, stdout passed through, stderr=STDOUT (one pipe: the program's order is kept),
(cwd=DIR with --cwd: WL-4 runs the scripts in its e2e project) started SUSPENDED, put in its own Job Object with JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE, resumed, and waited for at most <ceiling> seconds.
No PYTHONUTF8 / PYTHONIOENCODING is added (and any present is removed): the default user environment is the case under test (W-M3).
On a timeout the job's processes are listed first (pid, image name, command line: OpenProcess with PROCESS_QUERY_LIMITED_INFORMATION, then
ntdll's NtQueryInformationProcess class 60, ProcessCommandLineInformation, into a buffer bounded at 64 KiB; no child process is started for it),
then the child's tree is killed (`taskkill /PID <pid> /T /F`) and the rc is `timeout`, then the job is terminated and waited for until it holds no
process (at most 10 s). Afterwards the job's live processes, leaving out conhost.exe, are counted, then the job is terminated. The rc file gets three lines, written last:
    <the FULL return code, unsigned, or timeout>
    leaked=<n>
    wall=<seconds>
and, on a timeout only, after the three and in the same atomic write (the file appears whole or not at all), one line per process listed
before the taskkill:
    stalled: <pid> <image> <command line>
with `?` for a field that cannot be read (an image name or a command line; a failed open, a non-zero NTSTATUS or a command line larger
than 64 KiB is `?`). The three lines stay ASCII; the `stalled:` lines are written with errors="backslashreplace" (a non-ASCII character is
escaped, never an exception that loses the rc file), and a CR or LF inside a command line is written as `\\r` / `\\n` (one line per process).
WSL hands back only the low 8 bits of this process's exit code; the harness reads the verdict from the rc file and checks the WSL rc equals
it modulo 256 (a mismatch is class H). This script's own exit code: the child's rc modulo 256, 124 on timeout, 125 when the harness itself
failed (the rc file then holds `harness-error`). Stdlib and ctypes only; its job code is the harness's own, never sdrlib's.
"""

import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes

CREATE_SUSPENDED = 0x00000004
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
JobObjectBasicAccountingInformation = 1
JobObjectBasicProcessIdList = 3
JobObjectExtendedLimitInformation = 9
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
ProcessCommandLineInformation = 60
CMDLINE_CAP = 64 * 1024


class IO_COUNTERS(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ulonglong) for n in ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                                                   "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]


class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t), ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD), ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD)]


class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION), ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


class JOBOBJECT_BASIC_ACCOUNTING_INFORMATION(ctypes.Structure):
    _fields_ = [("TotalUserTime", ctypes.c_longlong), ("TotalKernelTime", ctypes.c_longlong), ("ThisPeriodTotalUserTime", ctypes.c_longlong),
                ("ThisPeriodTotalKernelTime", ctypes.c_longlong), ("TotalPageFaultCount", wintypes.DWORD),
                ("TotalProcesses", wintypes.DWORD), ("ActiveProcesses", wintypes.DWORD), ("TotalTerminatedProcesses", wintypes.DWORD)]


def k32():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = wintypes.HANDLE
    k.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    k.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    k.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    k.QueryInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p)
    k.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
    k.CloseHandle.argtypes = (wintypes.HANDLE,)
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
    return k


def job_pids(k, job):
    class LIST(ctypes.Structure):
        _fields_ = [("NumberOfAssignedProcesses", wintypes.DWORD), ("NumberOfProcessIdsInList", wintypes.DWORD),
                    ("ProcessIdList", ctypes.c_size_t * 1024)]
    lst = LIST()
    if not k.QueryInformationJobObject(job, JobObjectBasicProcessIdList, ctypes.byref(lst), ctypes.sizeof(lst), None):
        return None
    return [lst.ProcessIdList[i] for i in range(lst.NumberOfProcessIdsInList)]


def image_name(k, pid):
    h = k.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return "?"
    try:
        buf = ctypes.create_unicode_buffer(1024)
        n = wintypes.DWORD(1024)
        if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            return os.path.basename(buf.value).lower()
        return "?"
    finally:
        k.CloseHandle(h)


class UNICODE_STRING(ctypes.Structure):
    _fields_ = [("Length", wintypes.USHORT), ("MaximumLength", wintypes.USHORT), ("Buffer", ctypes.c_void_p)]


def command_line(k, pid):
    """The process's command line through NtQueryInformationProcess class 60, one call into a 64 KiB buffer; `?` when unreadable."""
    h = k.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return "?"
    try:
        ntdll = ctypes.WinDLL("ntdll")
        q = ntdll.NtQueryInformationProcess
        q.restype = ctypes.c_long
        q.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.ULONG, ctypes.POINTER(wintypes.ULONG))
        buf = ctypes.create_string_buffer(CMDLINE_CAP)
        got = wintypes.ULONG(0)
        if q(h, ProcessCommandLineInformation, buf, CMDLINE_CAP, ctypes.byref(got)) != 0 or got.value > CMDLINE_CAP:
            return "?"
        us = UNICODE_STRING.from_buffer(buf)
        base = ctypes.addressof(buf)
        if not us.Buffer or us.Length % 2 or us.Buffer < base or us.Buffer + us.Length > base + CMDLINE_CAP:
            return "?"
        return ctypes.wstring_at(us.Buffer, us.Length // 2).replace("\r", "\\r").replace("\n", "\\n")
    finally:
        k.CloseHandle(h)


def stalled_lines(k, job):
    """`stalled: <pid> <image> <command line>` for every process of the job; read BEFORE the taskkill (after it the tree is gone)."""
    try:
        pids = job_pids(k, job)
    except Exception:
        pids = None
    if pids is None:
        return ["stalled: ? ? ?"]
    out = []
    for pid in pids:
        try:
            img = image_name(k, pid)
        except Exception:
            img = "?"
        try:
            cmd = command_line(k, pid)
        except Exception:
            cmd = "?"
        out.append("stalled: %s %s %s" % (pid, img, cmd))
    return out


def write_rc(path, rc, leaked, wall, stalled=()):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="ascii", newline="\n") as fh:
        fh.write("%s\nleaked=%s\nwall=%.1f\n" % (rc, leaked, wall))
        for line in stalled:
            fh.write(line.encode("ascii", errors="backslashreplace").decode("ascii") + "\n")
    os.replace(tmp, path)


def main(argv):
    if os.name != "nt":
        print("wrun: native Windows only", file=sys.stderr)
        return 2
    cwd = None
    if argv[:1] == ["--cwd"] and len(argv) > 1:
        cwd, argv = argv[1], argv[2:]
    if len(argv) < 4:
        print("usage: wrun.py <rc file> <ceiling seconds> <src dir> <script> [args...]", file=sys.stderr)
        return 2
    rcfile, ceiling, src, script, args = argv[0], float(argv[1]), argv[2], argv[3], argv[4:]
    path = script if os.path.isabs(script) else os.path.join(src, "scripts", script)
    env = dict(os.environ)
    for v in ("PYTHONUTF8", "PYTHONIOENCODING"):
        env.pop(v, None)
    k = k32()
    job = k.CreateJobObjectW(None, None)
    if not job:
        write_rc(rcfile, "harness-error", "?", 0.0)
        return 125
    info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
    info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not k.SetInformationJobObject(job, JobObjectExtendedLimitInformation, ctypes.byref(info), ctypes.sizeof(info)):
        write_rc(rcfile, "harness-error", "?", 0.0)
        return 125
    t0 = time.time()
    p = subprocess.Popen([sys.executable, "-B", "-u", "-I", path] + args, cwd=cwd or src, stdin=subprocess.DEVNULL, stderr=subprocess.STDOUT, env=env,
                         creationflags=CREATE_SUSPENDED)
    handle = wintypes.HANDLE(int(p._handle))
    if not k.AssignProcessToJobObject(job, handle):
        p.kill()
        write_rc(rcfile, "harness-error", "?", 0.0)
        return 125
    ntdll = ctypes.WinDLL("ntdll")
    ntdll.NtResumeProcess.argtypes = (wintypes.HANDLE,)
    if ntdll.NtResumeProcess(handle) != 0:
        p.kill()
        write_rc(rcfile, "harness-error", "?", 0.0)
        return 125
    try:
        rc = p.wait(timeout=ceiling)
        rc = rc & 0xFFFFFFFF
        stalled = []
    except subprocess.TimeoutExpired:
        stalled = stalled_lines(k, job)  # before the taskkill: after it the tree is gone and the list says nothing
        subprocess.run(["taskkill.exe", "/PID", str(p.pid), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            p.wait(timeout=30)
        except subprocess.TimeoutExpired:
            pass
        rc = "timeout"
    wall = time.time() - t0
    if rc == "timeout":  # the count below follows the job's end, never the taskkill alone (it can return before the tree is gone)
        k.TerminateJobObject(job, 1)
        end = time.time() + 10
        while time.time() < end and job_pids(k, job):
            time.sleep(0.1)
    pids = job_pids(k, job)
    leaked = "?" if pids is None else sum(1 for pid in pids if image_name(k, pid) != "conhost.exe")
    k.TerminateJobObject(job, 1)
    k.CloseHandle(job)
    write_rc(rcfile, rc, leaked, wall, stalled)
    if rc == "timeout":
        return 124
    return rc % 256


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.exit(main(sys.argv[1:]))
SDR_WRUN_PY_EOF

# The forms the logs are redacted of, read at run time and never written here: the Windows user name, the leaf of the profile path,
# and the 8.3 short form of that leaf when it differs.
UNAME="$(pwsh_line '$env:USERNAME')"
ULEAF="$(pwsh_line 'Split-Path -Leaf $env:USERPROFILE')"
USHORT="$(pwsh_line '(New-Object -ComObject Scripting.FileSystemObject).GetFolder($env:USERPROFILE).ShortPath | Split-Path -Leaf')"
if [ -z "$UNAME" ] || [ -z "$ULEAF" ]; then   # the redaction would fail open: stop before anything runs or is copied (class H)
    printf 'windows-lane: class H: the Windows user name or the leaf of its profile path could not be read, so the logs of %s could not be redacted and no step ran\n' "$SHOWN" >&2
    exit 3
fi

wx() {   # name, py version (3.13|3.12), ceiling seconds, script and args (a name under the tree's scripts/)
    local n="$1" v="$2" c="$3"
    shift 3
    ( cd "$W/out" && WSLENV=TMP/p:TEMP/p:USERPROFILE/p:HOME/p:CLAUDE_CONFIG_DIR/p:GIT_CONFIG_GLOBAL/p \
      TMP="$W/tmp" TEMP="$W/tmp" USERPROFILE="$W/home" HOME="$W/home" CLAUDE_CONFIG_DIR="$W/home/.claude" GIT_CONFIG_GLOBAL="$W/home/gitconfig" \
      timeout --kill-after=60 $((c + 120)) "$WINPY" "-$v" -B -I "$(wslpath -w "$W/wrun.py")" "$(wslpath -w "$W/out/$n.rc")" "$c" \
      "$(wslpath -w "$W/src")" "$@" < /dev/null ) > "$W/out/$n.raw" 2>&1 3>&-
    echo $? > "$W/out/$n.wslrc"
    tr -d '\r' < "$W/out/$n.raw" > "$W/out/$n.log"
}

RED=0
CLASS_H=0
rc_of() { sed -n '1p' "$W/out/$1.rc" 2>/dev/null; }
field_of() { sed -n "s/^$2=//p" "$W/out/$1.rc" 2>/dev/null | sed -n '1p'; }

# The verdict of one run: prints `ok`, `timeout`, `red <why>` or `classH <why>`.
verdict_of() {
    local n="$1" rc wsl leaked
    rc="$(rc_of "$n")"
    wsl="$(cat "$W/out/$n.wslrc" 2>/dev/null)"
    if [ -z "$rc" ] || [ "$rc" = "harness-error" ]; then
        echo "classH no .rc file (or the harness failed) for $n"
        return
    fi
    if [ "$rc" = "timeout" ]; then
        echo "timeout"
        return
    fi
    if ! [[ "$rc" =~ ^[0-9]+$ ]] || [ "$((rc % 256))" != "$wsl" ]; then
        echo "classH the WSL exit $wsl is not the .rc code $rc modulo 256 for $n"
        return
    fi
    leaked="$(field_of "$n" leaked)"
    if [ "$leaked" != "0" ]; then
        echo "red it left $leaked process(es) running (leaked=$leaked)"
        return
    fi
    echo "ok"
}

# A step with a ceiling C and a measureS M: M 3600 runs once at 3600 s with no retry; else C, and a run red only by C once more at
# min(2C, 3600). Sets STEP_NAME to the run whose log is judged; prints its lines; returns 0 ran, 1 red (timeout), 3 class H.
STEP_NAME=""
timed_step() {
    local name="$1" v="$2" c="$3" m="$4" key="$5"
    shift 5
    local first retry wall1 wall2 r
    if [ "$m" = "3600" ]; then
        STEP_NAME="$name"
        wx "$name" "$v" 3600 "$@"
        first="$(verdict_of "$name")"
        wall1="$(field_of "$name" wall)"
        case "$first" in
            classH*) printf '  class H: %s\n' "${first#classH }"; return 3 ;;
            timeout) printf '  measuring: %s py%s did not finish in 3600 s: a hang until shown otherwise\n' "$key" "$v"; return 1 ;;
        esac
        printf '  measured: %s py%s wall %s s; ceilingS %s s (a record only)\n' "$key" "$v" "$wall1" \
            "$(python3 -B "$REQ" --table "$TABLE" --ceiling "$key" --wall "${wall1:-0}" 2>/dev/null || echo '?')"
        return 0
    fi
    STEP_NAME="$name"
    wx "$name" "$v" "$c" "$@"
    first="$(verdict_of "$name")"
    case "$first" in
        classH*) printf '  class H: %s\n' "${first#classH }"; return 3 ;;
        timeout) ;;
        *) return 0 ;;
    esac
    retry=$((2 * c))
    [ "$retry" -le 3600 ] || retry=3600
    printf '  %s py%s timed out at its ceiling %s s: run once more, alone, at %s s\n' "$key" "$v" "$c" "$retry"
    STEP_NAME="$name.retry"
    wx "$name.retry" "$v" "$retry" "$@"
    r="$(verdict_of "$name.retry")"
    wall2="$(field_of "$name.retry" wall)"
    case "$r" in
        classH*) printf '  class H: %s\n' "${r#classH }"; return 3 ;;
        timeout) printf '  %s py%s timed out again at %s s: red\n' "$key" "$v" "$retry"; return 1 ;;
    esac
    if python3 -B -c 'import sys; sys.exit(0 if float(sys.argv[1]) <= float(sys.argv[2]) else 1)' "${wall2:-0}" "$c"; then
        printf '  slow once: %s first run timed out at %s s, the re-run took %s s\n' "$key" "$c" "$wall2"
    else
        printf "  slow: %s %s s above its ceiling %s s; raise it by TIMING.md's rule\n" "$key" "$wall2" "$c"
    fi
    return 0
}

# The command of a key, as the Windows side runs it: the table's argv without its interpreter and flags; the script is a name under
# scripts/ (`scripts/x.py` -> `x.py`) and the rest are its arguments. One per line.
key_argv() {
    python3 -B -c '
import json, sys
argv = json.load(open(sys.argv[1], encoding="utf-8"))[sys.argv[2]]["command"]
rest = argv[1:]
while rest and rest[0].startswith("-"):
    rest = rest[1:]
if not rest or not rest[0].startswith("scripts/"):
    sys.exit(2)
print(rest[0][len("scripts/"):])
for a in rest[1:]:
    print(a)
' "$TABLE" "$1"
}

judge_key() {   # key, run name: require_cases.py on the Windows log with the full return code of the .rc file
    local key="$1" n="$2" rc
    rc="$(rc_of "$n")"
    python3 -B "$REQ" --table "$TABLE" "$key" --output-file "$W/out/$n.log" --rc "$rc" | sed -n '$p'
    return "${PIPESTATUS[0]}"
}

run_key() {   # key, py version: one keyed step (WL-2 or WL-3)
    local key="$1" v="$2" ceil c m args=() line n s
    if ! ceil="$(python3 -B "$REQ" --table "$TABLE" --ceiling "$key")"; then
        printf '  %s py%s: red: require_cases.py --ceiling refused the key (the tree'"'"'s table), so it did not run\n' "$key" "$v"
        RED=1
        return
    fi
    c="${ceil% *}"
    m="${ceil#* }"
    while IFS= read -r line; do args+=("$line"); done < <(key_argv "$key")
    if [ "${#args[@]}" -eq 0 ]; then
        printf '  %s py%s: red: its command in the table names no script under scripts/\n' "$key" "$v"
        RED=1
        return
    fi
    n="$key-py$v"
    timed_step "$n" "$v" "$c" "$m" "$key" "${args[@]}"
    s=$?
    if [ "$s" -eq 3 ]; then
        CLASS_H=1
        return
    fi
    if [ "$s" -ne 0 ]; then
        RED=1
        return
    fi
    if [ "$(verdict_of "$STEP_NAME")" != "ok" ]; then
        printf '  %s py%s: red: %s\n' "$key" "$v" "$(verdict_of "$STEP_NAME")"
        RED=1
    fi
    printf '  %s py%s: ' "$key" "$v"
    judge_key "$key" "$STEP_NAME" || RED=1
}

wl1() {   # py version: --help of every scripts/*.py of the tree under test without a `Layer: maintainer` header
    local v="$1" f stem n r first
    for f in "$W"/src/scripts/*.py; do
        head -n 40 "$f" | grep -q 'Layer: maintainer' && continue
        stem="$(basename "$f" .py)"
        n="help-$stem-py$v"
        timed_step "$n" "$v" 120 0 "$stem --help" "$stem.py" --help
        r=$?
        if [ "$r" -eq 3 ]; then CLASS_H=1; continue; fi
        if [ "$r" -ne 0 ] || [ "$(verdict_of "$STEP_NAME")" != "ok" ] || [ "$(rc_of "$STEP_NAME")" != "0" ]; then
            printf '  WL-1 py%s %s.py --help: red (exit %s)\n' "$v" "$stem" "$(rc_of "$STEP_NAME")"
            RED=1
            continue
        fi
        first="$(sed -n '/./{p;q}' "$W/out/$STEP_NAME.log")"
        if [ "$stem" = "sdrlib" ]; then
            if [ -s "$W/out/$STEP_NAME.log" ]; then
                printf '  WL-1 py%s sdrlib.py --help: red (a library prints nothing)\n' "$v"
                RED=1
            fi
        elif [ "${first#usage:}" = "$first" ]; then
            printf '  WL-1 py%s %s.py --help: red (the first line is not usage:)\n' "$v" "$stem"
            RED=1
        fi
    done
    printf '  WL-1 py%s: --help of every shipped script done\n' "$v"
}

script_keys="$(python3 -B "$REQ" --table "$TABLE" --script-keys)"
replay_keys="$(python3 -B -c '
import json, sys
table = json.load(open(sys.argv[1], encoding="utf-8"))
listed = set(sys.argv[2].split())
print("\n".join(k for k in table if k.startswith("windows-") and k not in listed))
' "$TABLE" "$script_keys")" || replay_keys=""
if [ -z "$replay_keys" ]; then
    printf 'windows-lane: the Windows table names no replay key (a windows- key --script-keys does not print), or it could not be read, so nothing ran\n' >&2
    exit 2
fi

printf 'windows-lane: run folder %s, interpreter %s\n' "$SHOWN" "$(basename "$WINPY")"
for v in 3.13 3.12; do
    printf '\nwindows-lane: py%s\n' "$v"
    wl1 "$v"
    for key in $replay_keys; do run_key "$key" "$v"; done
    for key in $script_keys; do run_key "$key" "$v"; done
done

# The logs leave the run folder only redacted, and only when no form is found again in the copies' bytes.
mkdir -p -- "$LOGS" || exit 2
python3 -B -c '
import os, re, sys
src, dst, wt, wsl, shown = sys.argv[1:6]
forms = [f for f in sys.argv[6:] if f]
subs = []
for base in sorted({wt.rstrip("\\/"), wt.rstrip("\\/").replace("\\", "/"), wsl.rstrip("/")}, key=len, reverse=True):
    subs.append((re.compile(re.escape(base + ("/" if "/" in base else "\\")) + r"[^\\/\s]*sdr-win-[a-z0-9-]+-[0-9TZ]+-[0-9]+", re.I), shown))
for f in sorted(set(forms), key=len, reverse=True):
    for spelled in ("C:\\Users\\" + f, "C:/Users/" + f, "/c/Users/" + f):
        subs.append((re.compile(re.escape(spelled), re.I), "<user>"))
    subs.append((re.compile(re.escape(f), re.I), "<user>"))
for name in sorted(os.listdir(src)):
    if not name.endswith((".log", ".rc", ".wslrc")):
        continue
    with open(os.path.join(src, name), "rb") as fh:
        text = fh.read().decode("utf-8", "backslashreplace")
    for rx, to in subs:
        text = rx.sub(to, text)
    with open(os.path.join(dst, name), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
' "$W/out" "$LOGS" "$WT" "$WTU" "$SHOWN" "$UNAME" "$ULEAF" "$USHORT" || CLASS_H=1
leftover="$(python3 -B -c '
import os, sys
dst, forms = sys.argv[1], [f for f in sys.argv[2:] if f]
hits = 0
for name in os.listdir(dst):
    with open(os.path.join(dst, name), "rb") as fh:
        raw = fh.read().lower()
    for f in forms:
        if f.lower().encode("utf-8") in raw or f.lower().encode("utf-16-le") in raw:
            hits += 1
print(hits)
' "$LOGS" "$UNAME" "$ULEAF" "$USHORT")"
if [ "$leftover" != "0" ]; then
    case "$LOGS" in
        "$OUT"/sdr-win-*) rm -rf -- "$LOGS" ;;
    esac
    printf 'windows-lane: class H: a redacted form was found again in the copied logs (%s hits): the copies were deleted\n' "$leftover" >&2
    CLASS_H=1
fi

if [ "$CLASS_H" -ne 0 ]; then
    printf '\nwindows-lane: class H (the harness, not the port): fix the tool and run again\n' >&2
    exit 3
fi
if [ "$RED" -ne 0 ]; then
    printf '\nwindows-lane: red: a step failed; the redacted logs are in <output dir>/%s\n' "$RUN" >&2
    exit 1
fi
printf '\nwindows-lane: green: WL-1, WL-2 and WL-3 under py3.13 and py3.12; the redacted logs are in <output dir>/%s\n' "$RUN"
exit 0
