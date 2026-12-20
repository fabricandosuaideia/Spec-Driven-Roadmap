# Layer: maintainer
"""The case gate: a counted `0 failed` is not a pass unless the cases this lane added are among the lines that were counted.

    require_cases.py [--table T] <key> [<key> ...] [--output-file F --rc N]
    require_cases.py --table T --coverage <key> --output-file F
    require_cases.py --table T --script-keys
    require_cases.py --table T --coverage-keys
    require_cases.py --table T --ceiling <key> [--wall S ...]
    require_cases.py --selftest

For each key, required-cases.json holds the command, the regex the LAST non-empty line of its output must match, the prefix of a
passing case's line and the list of required case names. The command runs in the repository root and must exit 0 with that last
line and every required `<prefix><name>` line. The last line printed is
`require_cases: <key>: <present> of <total> required cases present, <failed> failed`; exit 0 only when present equals total and
failed is 0; exit 2 for an unknown key or a JSON that cannot be read. `--output-file F --rc N` read a captured output instead of
running the command (the planted-defect runner uses them).

Several keys that share one command (`require_cases.py installers installers-powershell`) run it ONCE, within the largest budget among
them, and judge each key on that one output: one summary line per key, in the order given, so the last line is the last key's. Every
key named is judged; keys whose commands differ are refused (exit 2) and nothing runs. Before the summaries, every `  FAIL ` / `  ✗ `
line of the output judged is printed again (at most MAX_ECHO, then one line `... and N more FAIL lines`), so a red suite names its
failures without a second run; the summary line stays the last line, unchanged. No key of the table may run this script itself (a
judge that judges itself proves nothing; a selftest case holds the table to it).

The suite runs in a session of its own (bounded.py), so a signal sent to this process never reaches it: a SIGTERM (the ceiling of a
`timeout` around this script) or a SIGHUP (a closed terminal) used to end the judge and leave the whole suite running as an orphan. On
either, this script kills every process group it started (bounded.py's sweep) and exits 128 + the signal's number, as a shell reports a
death by that signal. A signal that was already ignored when this script started (SIG_IGN: `nohup` ignores SIGHUP) stays ignored.

A case that needs a retired name cannot run on a machine without the local list of them (scripts/invariants/_vocab.py). Such a case is
named a second time, under the key's `needsVocabulary`. Without the list, and only then, a required case with no ok line counts as NOT RUN
when the suite printed its line `NOT RUN (no local vocabulary): <name>` AND the table lists it; the last line then ends with
`, <K> not run (no local vocabulary)` and the exit code is 0 when present + K equals total. With the list, a NOT RUN line in the output is
a failure (the suite judged without the file this run holds); in a release (SDR_RELEASE=1) any K is one. A name under `needsVocabulary`
that is not a required case is a table that cannot be read (exit 2), and so is a broken list.

`--table T` reads another table of the same schema (default required-cases.json). The Windows table
(required-cases-windows.json: the table that holds `windows-kernel` or a key starting `windows-`; a top-level member not starting
`windows-`, such as `posixOnlyScripts`, is no key) judges a log captured on native Windows by three disjoint sets per key: the
required names, `posixOnlyCases` (cannot exist on Windows: each must print its NOT RUN line) and `machineDependentCases` (an ok line or
exactly its NOT RUN line passes). Every NOT RUN line there matches NOT_RUN_WINDOWS (group 1 the facility, group 2 the case). Refused (rc 1,
the names listed): (1) a line starting `NOT RUN` that does not match it; (2) a NOT RUN case in neither set, or with another facility;
(3) a posix-only case that printed an ok line; (4) a posix-only case with no NOT RUN line; (5) a required case that printed NOT RUN or has
no ok line; (6) a machine-dependent case with neither; (7) a K on the last line (`, K not run on native Windows`) other than the number of
NOT RUN lines; (8) a name with both an ok (or FAIL) line and a NOT RUN line. One `machine-dependent: <case>: ran` or `...: NOT RUN
(<facility>)` line per machine-dependent case comes before the summary, which stays last. A name's ok line is the key's prefix line and,
in the four plant keys (PLANT_KEYS) and their shard keys, a `  planted <pid>: ...: killed` line for `planted <pid>`; its FAIL line is `  FAIL <name>` (alone
or followed by two spaces), `  FAIL <name> -- <why>` (addendum Revision 12), `  FAIL plant <pid> did not hold` for `plant held: <pid>` in the four Tally keys (TALLY_KEYS), and the
`: SURVIVED` line in the plant keys; the only normalisations, in judgement and in coverage alike, are the Tally `  (timing retry
used)` suffix and a name the key lists under `nameRegex`. In the default table a `NOT RUN on native Windows` line is a refusal (a
posix_only that fired on POSIX), and a name with an ok or FAIL line and a `NOT RUN on POSIX` line is refusal (8).
Every reader refuses the table when it loads it (exit 2, nothing judged): a posixOnlyCases or machineDependentCases value outside
FACILITIES, a name in two sets, and, in the Windows table only, a key with no `ceilingS` (an integer multiple of 60 in 60..3600), a
`measureS` other than 3600, `measureS` beside `ceilingRow`, or a `ceilingRow` that is not a non-empty string.
`--coverage <key> --output-file <Linux log>` lists every ok-line name of a Linux run that is in none of the three sets, and every
`NOT RUN on POSIX` case in neither required nor machineDependentCases; rc 1 when any, the line
`require_cases: <key>: coverage: <N> ok-line names of the Linux run, <U> not in the Windows table` last; a missing or empty log is exit 2.
`--script-keys` prints every key but `windows-kernel`, one per line, in table order (exit 2 when the table cannot be read, never an
empty list in its place).

Shard families (#39): a self-test too long for one key runs as N shards (`--selftest --shard I/N`), one key each, named `<family>-1` ..
`<family>-N` (`windows-speckit-gate-1` .. `windows-speckit-gate-6`), each with a field `"shard": "I/N"`; together their three sets are the
suite's. Every reader refuses (exit 2) a Windows table with a `shard` that is not I/N (integers, 1 <= I <= N, 2 <= N <= 16), a shard key
whose command does not hold `--shard <its shard>` exactly once, a key without `shard` whose command holds `--shard`, a shard key not named
`<family>-<I>`, a family whose keys are not exactly `<family>-1` .. `<family>-N` with one N, a key named `<family>-<I>` with no `shard`
field, or a family name that is itself a key: so a dropped shard key refuses the table for every reader, windows-lane.sh included.
`--script-keys` lists every shard key (windows-lane.sh runs each, under its own ceiling). `--coverage-keys` prints, in table order, what the
release gate's coverage step judges: every key `--script-keys` prints, each family's N keys printed once as the family name.
`--coverage <family>` judges the Linux log of the whole (unsharded) suite against the UNION of the family's three sets, so a name in no
shard key is a name not in the Windows table; a key with no `shard` is judged as before. `--ceiling <key>` prints `<ceilingS> <measureS or 0>`; with `--wall S` (once or more) it prints 1.5 x the
largest wall rounded up to a multiple of 60, never below ceilingS and never above 3600 (then followed by ` capped`). An unknown key, an
unreadable table or a wall that is not a positive number is exit 2.
"""

import fractions
import json
import math
import os
import re
import signal
import subprocess
import sys


def _bounded():
    """The sibling bounded.py: a run killed at its bound takes its whole process group with it, not only the direct child."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("sdr_bounded", os.path.join(os.path.dirname(os.path.abspath(__file__)), "bounded.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_BOUNDED = _bounded()
run_group = _BOUNDED.run_group

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
TABLE = os.path.join(HERE, "required-cases.json")
TIMEOUT_S = 900
MAX_ECHO = 40   # the FAIL lines of a judged output printed again before the summary, at most
WINDOWS_KERNEL = "windows-kernel"   # the Windows table's key for check-windows.py (WL-2); every other key is a shipped selftest (WL-3)
# The closed list of facilities a NOT RUN on native Windows may name: a table holding any other value is refused when it is loaded.
FACILITIES = ("Win32 file name: double quote", "Win32 file name: tab", "Win32 file name: colon", "Win32 file name: bytes that are not UTF-16",
              "Win32 file name: trailing dot or space", "case-insensitive file system", "drive letters", "SIGTERM from another process",
              "POSIX permission bits", "POSIX output",
              "git ref name with a double quote", "console control event", "NTFS lone-surrogate name", "symlink privilege", "memory cap enforcer",
              "/proc", "fifo", "pty", "os.wait4", "dir_fd", "SIGHUP", "SIGKILL", "SIGQUIT SIGUSR1 SIGUSR2", "systemd-run", "/bin/sh",
              "unlink of an open file", "peak memory of a run", "inherited descriptors")   # the last three: WINDOWS-PORT-ADDENDUM Revision 13
NOT_RUN_WINDOWS = re.compile(r"^NOT RUN on native Windows \(([^()]+)\): (.+)$")
NOT_RUN_POSIX = re.compile(r"^NOT RUN on POSIX \(([^()]+)\): (.+)$")
NOT_RUN_COUNT = re.compile(r", (\d+) not run on native Windows$")
PLANT_KEYS = ("windows-speckit-gate", "windows-speckit-seed", "windows-lessons", "windows-feature-brief")   # their plants print a kill line
SHARD_RE = re.compile(r"([1-9][0-9]*)/([1-9][0-9]*)", re.ASCII)   # a shard key's `shard` field and its command's --shard value: I/N
SHARD_MAX = 16
TALLY_KEYS = ("windows-bench-gate", "windows-bench-workers", "windows-hardware-probe", "windows-gate-facts")  # Tally.plant's FAIL form
TIMING_RETRY = "  (timing retry used)"
CEILING_CAP = 3600


def load(path=TABLE):
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError("the table is not an object")
    return data


def budget(spec):
    """Seconds a key's command may run: its own `timeout` when the table gives one (an integer, never below the default), else TIMEOUT_S."""
    t = spec.get("timeout", TIMEOUT_S)
    return t if isinstance(t, int) and not isinstance(t, bool) and t >= TIMEOUT_S else TIMEOUT_S


def shared_spec(table, keys):
    """(the spec of the one run that serves every key, None) or (None, why the keys are refused): known keys, one command among them; the
    budget is the largest of theirs."""
    unknown = [k for k in keys if k not in table]
    if unknown:
        return None, "unknown key %s (known: %s)" % (", ".join(repr(k) for k in unknown), ", ".join(sorted(table)))
    commands = {json.dumps(table[k]["command"]) for k in keys}
    if len(commands) != 1:
        return None, "keys with different commands are refused (one run judges every key it is given): %s" % ", ".join(
            "%s: %s" % (k, " ".join(table[k]["command"])) for k in keys)
    return {"command": table[keys[0]]["command"], "timeout": max(budget(table[k]) for k in keys)}, None


def fail_echo(output):
    """The `  FAIL ` / `  ✗ ` lines of a judged output, at most MAX_ECHO of them, then one line that counts the rest."""
    fails = [ln for ln in output.split("\n") if ln.startswith("  FAIL ") or ln.startswith("  ✗ ")]
    return fails[:MAX_ECHO] + (["... and %d more FAIL lines" % (len(fails) - MAX_ECHO)] if len(fails) > MAX_ECHO else [])


def summary(key, present, total, failed, skipped):
    """The last line printed for one key (plants.py and the chain read it: its words do not change)."""
    return "require_cases: %s: %d of %d required cases present, %d failed%s" % (key, present, total, failed, ", %d not run (no local vocabulary)" % skipped if skipped else "")


def verdict(table, keys, output, rc, state="present", release=False):
    """(the lines to print, exit code) for one judged output and the keys it serves: the FAIL echo, then per key its problems and its summary."""
    out, code = fail_echo(output), 0
    for key in keys:
        if key.startswith("windows-"):
            present, total, failed, problems, md_lines = windows_judge(key, table[key], output, rc)
            out += problems + md_lines + [summary(key, present, total, failed, 0)]
            code = code if present == total and failed == 0 else 1
            continue
        present, total, failed, problems, skipped = judge(key, table[key], output, rc, state, release)
        out += problems + [summary(key, present, total, failed, skipped)]
        code = code if present + skipped == total and failed == 0 else 1
    return out, code


def on_signal(signum, _frame):
    """SIGTERM / SIGHUP: kill the suite's process group (and any other group this process started), then exit 128 + n."""
    _BOUNDED.sweep()
    raise SystemExit(128 + signum)


def install_handlers():
    """The handler for SIGTERM and, where the platform has it, SIGHUP; main() installs it before anything runs. A signal the caller set to
    be ignored (nohup) is left ignored."""
    for sig in (signal.SIGTERM, getattr(signal, "SIGHUP", None)):
        if sig is not None and signal.getsignal(sig) != signal.SIG_IGN:
            signal.signal(sig, on_signal)


def execute(spec):
    """(output, exit code) of a key's command in the repository root, within the key's budget."""
    p = run_group(spec["command"], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=budget(spec))
    return p.stdout.decode("utf-8", "replace"), p.returncode


def is_windows_table(table):
    """True for the Windows table: it holds `windows-kernel` or a key starting `windows-`."""
    return any(k == WINDOWS_KERNEL or k.startswith("windows-") for k in table)


def table_keys(table):
    """The keys of a table: every member of the default table; in the Windows table only the members starting `windows-` (posixOnlyScripts is no key)."""
    return [k for k in table if k.startswith("windows-")] if is_windows_table(table) else list(table)


def _is_sixty(v):
    return isinstance(v, int) and not isinstance(v, bool) and 60 <= v <= CEILING_CAP and v % 60 == 0


def table_problems(table):
    """[why] for a table no reader may judge by: a facility outside FACILITIES, a name in two of the three sets, and (Windows table only) a
    ceiling field outside its rule. Each names the key and the name or the field."""
    out = []
    windows = is_windows_table(table)
    for key in table_keys(table):
        spec = table[key]
        if not isinstance(spec, dict):
            out.append("%s: not an object" % key)
            continue
        required = set(spec.get("cases", ()))
        sets = {}
        for field in ("posixOnlyCases", "machineDependentCases"):
            names = spec.get(field, {})
            if not isinstance(names, dict):
                out.append("%s: %s is not an object" % (key, field))
                continue
            sets[field] = set(names)
            for name, facility in names.items():
                if facility not in FACILITIES:
                    out.append("%s: %s: %r: the facility %r is not in the closed list" % (key, field, name, facility))
        both = (required & sets.get("posixOnlyCases", set())) | (required & sets.get("machineDependentCases", set())) | (
            sets.get("posixOnlyCases", set()) & sets.get("machineDependentCases", set()))
        for name in sorted(both):
            out.append("%s: %r is in two of the three sets" % (key, name))
        if not windows:
            continue
        if not _is_sixty(spec.get("ceilingS")):
            out.append("%s: ceilingS %r is not an integer multiple of 60 in 60..%d" % (key, spec.get("ceilingS"), CEILING_CAP))
        if "measureS" in spec and spec["measureS"] != CEILING_CAP:
            out.append("%s: measureS %r is not %d" % (key, spec["measureS"], CEILING_CAP))
        if "measureS" in spec and "ceilingRow" in spec:
            out.append("%s: measureS and ceilingRow together (a measured key still marked for measuring)" % key)
        if "ceilingRow" in spec and not (isinstance(spec["ceilingRow"], str) and spec["ceilingRow"].strip()):
            out.append("%s: ceilingRow is empty" % key)
    if windows:
        out += shard_problems(table)
    return out


def _shard_of(spec):
    """(I, N) of a key's `shard` field, or None when it is not I/N with integers 1 <= I <= N and 2 <= N <= SHARD_MAX."""
    m = SHARD_RE.fullmatch(spec["shard"]) if isinstance(spec.get("shard"), str) else None
    if not m or not (2 <= int(m.group(2)) <= SHARD_MAX and 1 <= int(m.group(1)) <= int(m.group(2))):
        return None
    return int(m.group(1)), int(m.group(2))


def shard_problems(table):
    """[why] for the shard keys of a Windows table (the refusals of the module docstring's "Shard families"); each names the key or the family."""
    out, fams = [], {}
    keys = table_keys(table)
    for key in keys:
        spec = table[key]
        if not isinstance(spec, dict):
            continue
        cmd = spec.get("command") if isinstance(spec.get("command"), list) else []
        at = [j for j, a in enumerate(cmd) if a == "--shard"]
        if "shard" not in spec:
            if at:
                out.append("%s: its command holds --shard and the key has no shard field" % key)
            continue
        got = _shard_of(spec)
        if got is None:
            out.append("%s: shard %r is not I/N with integers 1 <= I <= N and 2 <= N <= %d" % (key, spec["shard"], SHARD_MAX))
            continue
        i, n = got
        if len(at) != 1 or at[0] + 1 >= len(cmd) or cmd[at[0] + 1] != spec["shard"]:
            out.append("%s: its command must hold --shard %s exactly once: %s" % (key, spec["shard"], " ".join(str(a) for a in cmd)))
        suffix = "-%d" % i
        if not key.endswith(suffix) or len(key) <= len("windows-") + len(suffix):
            out.append("%s: a key with shard %s is named <family>-%d" % (key, spec["shard"], i))
            continue
        fams.setdefault(key[:-len(suffix)], []).append((i, n, key))
    for fam, members in fams.items():
        ns = sorted({n for _i, n, _k in members})
        if len(ns) != 1 or sorted(i for i, _n, _k in members) != list(range(1, ns[0] + 1)):
            out.append("%s: the family's keys are not exactly %s-1 .. %s-N with one N: %s" % (fam, fam, fam, ", ".join(k for _i, _n, k in members)))
        if fam in table:
            out.append("%s: the name of a shard family is itself a key" % fam)
        for key in keys:
            if re.fullmatch(re.escape(fam) + r"-[0-9]+", key) and isinstance(table[key], dict) and "shard" not in table[key]:
                out.append("%s: named like a shard of %s, with no shard field" % (key, fam))
    return out


def shard_family(table, key):
    """The family of a shard key (its name without `-<I>`), or None for a key with no `shard` field (read from a table load_checked accepted)."""
    spec = table.get(key)
    return key.rsplit("-", 1)[0] if isinstance(spec, dict) and "shard" in spec else None


def is_plant_key(key):
    """A key whose plants print a kill line: one of PLANT_KEYS, or a shard key of one of their families (`windows-speckit-gate-3`)."""
    return key in PLANT_KEYS or re.sub(r"-[0-9]+$", "", key) in PLANT_KEYS


def coverage_keys(table):
    """What the release gate's coverage step judges, in table order: every key script_keys prints, each family's keys once as the family."""
    out = []
    for key in script_keys(table):
        name = shard_family(table, key) or key
        if name not in out:
            out.append(name)
    return out


def family_spec(table, fam):
    """One spec holding the UNION of a family's keys' three sets (and nameRegex), with the first key's prefix; None when no key has `fam`."""
    members = [k for k in table_keys(table) if shard_family(table, k) == fam]
    if not members:
        return None
    spec = {"prefix": table[members[0]]["prefix"], "cases": [], "posixOnlyCases": {}, "machineDependentCases": {}, "nameRegex": {}}
    for k in members:
        spec["cases"] += [c for c in table[k]["cases"] if c not in spec["cases"]]
        for field in ("posixOnlyCases", "machineDependentCases", "nameRegex"):
            spec[field].update(table[k].get(field) or {})
    return spec


def load_checked(path):
    """(table, None) or (None, why): the table read and refused as `table_problems` says."""
    try:
        table = load(path)
    except (OSError, ValueError) as exc:
        return None, "cannot read %s: %s" % (path, exc)
    problems = table_problems(table)
    if problems:
        return None, "the table %s is refused, nothing is judged: %s" % (path, "; ".join(problems))
    return table, None


def _normal(name, spec):
    """A name as judgement and coverage read it: the Tally timing-retry suffix removed, and a name a `nameRegex` entry matches read as that entry."""
    if name.endswith(TIMING_RETRY):
        name = name[:-len(TIMING_RETRY)]
    for listed, rx in (spec.get("nameRegex") or {}).items():
        if re.fullmatch(rx, name):
            return listed
    return name


def ok_names(key, spec, lines):
    """{normalised name} of every ok line of the output: the key's prefix lines and, in the four plant keys, `  planted <pid>: ...: killed` (for `planted <pid>`)."""
    found = set()
    for ln in lines:
        if ln.startswith(spec["prefix"]):
            found.add(_normal(ln[len(spec["prefix"]):], spec))
        elif is_plant_key(key) and ln.startswith("  planted ") and ln.endswith(": killed"):
            found.add("planted " + ln[len("  planted "):].split(": ", 1)[0])
    return found


def has_fail_line(key, spec, lines, name):
    """True when the output holds a FAIL line for `name` in one of the forms of the FAIL-line rule (looked up by name, never parsed out)."""
    forms = ["  FAIL " + name]
    if key in TALLY_KEYS and name.startswith("plant held: "):
        forms.append("  FAIL plant %s did not hold" % name[len("plant held: "):])
    for ln in lines:
        text = ln[:-len(TIMING_RETRY)] if ln.endswith(TIMING_RETRY) else ln
        if any(text == f or text.startswith(f + "  ") or text.startswith(f + " -- ") for f in forms):  # Revision 12: `  FAIL <name> -- <why>` too
            return True
        if is_plant_key(key) and name.startswith("planted ") and ln.startswith("  " + name + ": ") and ": SURVIVED" in ln:
            return True
    return False


def windows_judge(key, spec, output, rc):
    """(present, total, failed, problems, machine-dependent lines) for one Windows log: the eight refusals of the module docstring."""
    lines = output.split("\n")
    nonempty = [ln for ln in lines if ln.strip()]
    required = list(spec["cases"])
    posix_only, machine = spec.get("posixOnlyCases", {}), spec.get("machineDependentCases", {})
    said, problems = {}, []
    for ln in lines:
        if not ln.startswith("NOT RUN"):
            continue
        m = NOT_RUN_WINDOWS.match(ln)
        if not m:
            problems.append("refused (1): a NOT RUN line in another format: %r" % ln)
            continue
        said.setdefault(m.group(2), []).append(m.group(1))
    oks = ok_names(key, spec, lines)
    for case, facilities in sorted(said.items()):
        listed = posix_only.get(case, machine.get(case))
        if listed is None:
            problems.append("refused (2): NOT RUN for a case the table does not list: %s" % case)
        elif any(f != listed for f in facilities):
            problems.append("refused (2): %s said NOT RUN (%s), the table lists (%s)" % (case, ", ".join(facilities), listed))
        if case in oks or has_fail_line(key, spec, lines, case):
            problems.append("refused (8): %s has a verdict line and a NOT RUN line" % case)
    for case in posix_only:
        if case in oks:
            problems.append("refused (3): the posix-only case %s printed an ok line" % case)
        if case not in said:
            problems.append("refused (4): the posix-only case %s printed no NOT RUN line" % case)
    present = 0
    for case in required:
        if case in said:
            problems.append("refused (5): the required case %s said NOT RUN" % case)
        elif case in oks:
            present += 1
        else:
            problems.append("missing case: " + case)
    md_lines = []
    for case, facility in machine.items():
        if case in oks and case not in said:
            md_lines.append("require_cases: %s: machine-dependent: %s: ran" % (key, case))
        elif case in said and case not in oks:
            md_lines.append("require_cases: %s: machine-dependent: %s: NOT RUN (%s)" % (key, case, facility))
        elif case not in said:
            problems.append("refused (6): the machine-dependent case %s has neither an ok line nor its NOT RUN line" % case)
    count = NOT_RUN_COUNT.search(nonempty[-1]) if nonempty else None
    lines_said = sum(len(v) for v in said.values())
    if count is None or int(count.group(1)) != lines_said:
        problems.append("refused (7): the last line's K is %s, and %d NOT RUN lines were printed" % (count.group(1) if count else "absent", lines_said))
    failed = sum(1 for ln in lines if ln.startswith("  FAIL ") or ln.startswith("  ✗ "))
    failed += len([p for p in problems if p.startswith("refused")])
    if rc != 0:
        failed += 1
        problems.append("the command exited %s, not 0" % rc)
    last = nonempty[-1] if nonempty else ""
    if not last or not re.search(spec["final"], last):
        failed += 1
        problems.append("the last line %r does not match %s" % (last, spec["final"]))
    return present, len(required), failed, problems, md_lines


def posix_side_problems(lines, spec):
    """The default table's two NOT RUN rules: a `NOT RUN on native Windows` line (a posix_only that fired on POSIX), and refusal (8) for a name
    with an ok or FAIL line and a `NOT RUN on POSIX` line. `NOT RUN on POSIX` lines satisfy nothing."""
    out = []
    for ln in lines:
        if ln.startswith("NOT RUN on native Windows"):
            out.append("refused: a NOT RUN on native Windows line on POSIX: %r" % ln)
        m = NOT_RUN_POSIX.match(ln)
        if m and ((spec["prefix"] + m.group(2)) in lines or any(x == "  FAIL " + m.group(2) or x.startswith("  FAIL " + m.group(2) + "  ")
                                                                 or x.startswith("  FAIL " + m.group(2) + " -- ") for x in lines)):
            out.append("refused (8): %s has a verdict line and a NOT RUN on POSIX line" % m.group(2))
    return out


def coverage(key, spec, output):
    """(lines to print, exit code): every ok-line name of a Linux run in none of the three sets, and every `NOT RUN on POSIX` case in neither
    required nor machineDependentCases; the summary line last."""
    lines = output.split("\n")
    known = set(spec["cases"]) | set(spec.get("posixOnlyCases", {})) | set(spec.get("machineDependentCases", {}))
    names = ok_names(key, spec, lines)
    missing = sorted(n for n in names if n not in known)
    twins = sorted(m.group(2) for m in (NOT_RUN_POSIX.match(ln) for ln in lines) if m
                   and m.group(2) not in set(spec["cases"]) | set(spec.get("machineDependentCases", {})))
    out = ["require_cases: %s: coverage: not in the Windows table: %s" % (key, n) for n in missing]
    out += ["require_cases: %s: coverage: a NOT RUN on POSIX case in neither required nor machineDependentCases: %s" % (key, n) for n in twins]
    out.append("require_cases: %s: coverage: %d ok-line names of the Linux run, %d not in the Windows table" % (key, len(names), len(missing) + len(twins)))
    return out, 1 if missing or twins else 0


def script_keys(table):
    """The keys WL-3 runs: every key of the table but windows-kernel, in table order (posixOnlyScripts is no key)."""
    return [k for k in table_keys(table) if k != WINDOWS_KERNEL]


def ceiling_line(spec, walls):
    """`<ceilingS> <measureS or 0>`, or with walls the measured ceiling: 1.5 x the largest wall rounded up to a multiple of 60, never below
    ceilingS, never above CEILING_CAP (then ` capped`)."""
    if not walls:
        return "%d %d" % (spec["ceilingS"], spec.get("measureS", 0))
    raw = int(math.ceil(fractions.Fraction(3, 2) * max(walls) / 60)) * 60
    n = max(raw, spec["ceilingS"])
    return "%d capped" % CEILING_CAP if n > CEILING_CAP else "%d" % n


def _positive(text):
    """The wall `text` as a Fraction, or None when it is not a positive finite number."""
    try:
        v = fractions.Fraction(text)
    except (ValueError, ZeroDivisionError):
        return None
    return v if v > 0 else None


NOT_RUN = "NOT RUN (no local vocabulary)"      # the loader's fixed text (main() refuses a loader that says otherwise)
RELEASE_SENTENCE = "a release is never cut by a scanner that did not run"


def loader():
    """scripts/invariants/_vocab.py of this repository, by path."""
    import importlib.util
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("sdr_require_vocab", os.path.join(ROOT, "scripts", "invariants", "_vocab.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def stray_needs(spec):
    """The names under `needsVocabulary` that are not required cases: a table in which the two lists say different things."""
    return sorted(set(spec.get("needsVocabulary", ())) - set(spec["cases"]))


def judge(key, spec, output, rc, state="present", release=False):
    """(present, total, failed, problems, not run) for one captured output. `state` is the local list's for this run (present, absent)."""
    lines = output.split("\n")
    nonempty = [ln for ln in lines if ln.strip()]
    prefix, names, needs = spec["prefix"], list(spec["cases"]), set(spec.get("needsVocabulary", ()))
    said = set(ln.strip()[len(NOT_RUN) + 2:] for ln in lines if ln.strip().startswith(NOT_RUN + ": "))
    present, skipped, problems = 0, 0, []
    for n in names:
        if (prefix + n) in lines:
            present += 1
        elif state == "absent" and n in needs and n in said:
            skipped += 1
        else:
            problems.append("missing case: " + n)
    failed = sum(1 for ln in lines if ln.startswith("  FAIL ") or ln.startswith("  ✗ "))
    for problem in posix_side_problems(lines, spec):
        failed += 1
        problems.append(problem)
    if state != "absent" and any(NOT_RUN in ln for ln in lines):
        failed += 1
        problems.append("the suite printed a %s line while the local vocabulary is %s: it judged without the file this run holds" % (NOT_RUN, state))
    if skipped and release:
        failed += 1
        problems.append("refused: %s" % RELEASE_SENTENCE)
    if rc != 0:
        failed += 1
        problems.append("the command exited %s, not 0" % rc)
    if not nonempty or not re.search(spec["final"], nonempty[-1]):
        failed += 1
        problems.append("the last line %r does not match %s" % (nonempty[-1] if nonempty else "", spec["final"]))
    return present, len(names), failed, problems, skipped


USAGE = ("usage: require_cases.py [--table T] <key> [<key> ...] [--output-file F --rc N] | --table T --coverage <key or family> --output-file F"
         " | --table T --script-keys | --table T --coverage-keys | --table T --ceiling <key> [--wall S ...] | --selftest")


def parse_args(argv):
    """({flag: value}, [keys]) or (None, why). Flags with a value: --table, --output-file, --rc, --coverage, --ceiling, --wall (repeatable)."""
    opts, keys, i = {"--wall": []}, [], 0
    while i < len(argv):
        a = argv[i]
        if a in ("--script-keys", "--coverage-keys"):
            opts[a] = True
        elif a in ("--table", "--output-file", "--rc", "--coverage", "--ceiling", "--wall"):
            if i + 1 >= len(argv):
                return None, "%s needs a value" % a
            if a == "--wall":
                opts[a].append(argv[i + 1])
            elif a in opts:
                return None, "%s given twice" % a
            else:
                opts[a] = argv[i + 1]
            i += 1
        elif a.startswith("-"):
            return None, "unknown option %s" % a
        else:
            keys.append(a)
        i += 1
    return (opts, keys), None


def main(argv):
    if argv[:1] == ["--selftest"]:
        return selftest()
    install_handlers()
    parsed, why = parse_args(list(argv))
    if parsed is None:
        print("require_cases: %s\n%s" % (why, USAGE), file=sys.stderr)
        return 2
    opts, keys = parsed
    path = opts.get("--table", TABLE)
    modes = [m for m in ("--script-keys", "--coverage-keys", "--coverage", "--ceiling") if m in opts]
    if len(modes) > 1 or (modes and keys) or (not modes and not keys) or (opts["--wall"] and modes != ["--ceiling"]):
        print(USAGE, file=sys.stderr)
        return 2
    table, why = load_checked(path)
    if table is None:
        print("require_cases: %s" % why, file=sys.stderr)
        return 2
    if modes == ["--script-keys"]:
        for k in script_keys(table):
            print(k)
        return 0
    if modes == ["--coverage-keys"]:
        for k in coverage_keys(table):
            print(k)
        return 0
    if modes == ["--ceiling"]:
        key = opts["--ceiling"]
        walls = [_positive(w) for w in opts["--wall"]]
        if key not in table_keys(table) or not isinstance(table[key], dict) or "ceilingS" not in table[key] or None in walls:
            print("require_cases: --ceiling %s: no such key with a ceilingS in %s, or a wall that is not a positive number (%s)"
                  % (key, path, " ".join(opts["--wall"])), file=sys.stderr)
            return 2
        print(ceiling_line(table[key], walls))
        return 0
    if modes == ["--coverage"]:
        key = opts["--coverage"]
        spec = table[key] if key in table_keys(table) else family_spec(table, key)   # a shard family is judged against the union of its keys
        if spec is None or "--output-file" not in opts:
            print("require_cases: --coverage %s: no such key or shard family in %s, or no --output-file" % (key, path), file=sys.stderr)
            return 2
        try:
            with open(opts["--output-file"], encoding="utf-8") as fh:
                output = fh.read()
        except (OSError, ValueError) as exc:
            print("require_cases: --coverage %s: cannot read the Linux log: %s" % (key, exc), file=sys.stderr)
            return 2
        if not output.strip():
            print("require_cases: --coverage %s: the Linux log %s is empty: nothing to cover (never a pass)" % (key, opts["--output-file"]), file=sys.stderr)
            return 2
        lines, code = coverage(key, spec, output)
        for ln in lines:
            print(ln)
        return code
    out_file, rc_given = opts.get("--output-file"), opts.get("--rc")
    try:
        spec, why = shared_spec({k: table[k] for k in table_keys(table)}, keys)
    except (KeyError, TypeError) as exc:
        spec, why = None, "the table cannot be read for these keys: %s: %s" % (type(exc).__name__, exc)
    if spec is None:
        print("require_cases: %s" % why, file=sys.stderr)
        return 2
    for key in keys:
        if stray_needs(table[key]):
            print("require_cases: %s: `needsVocabulary` names what `cases` does not: %s" % (key, "; ".join(stray_needs(table[key]))), file=sys.stderr)
            return 2
    try:
        L = loader()
        if (L.NOT_RUN, L.RELEASE_SENTENCE) != (NOT_RUN, RELEASE_SENTENCE):
            raise ValueError("this tool and the loader disagree on the two fixed texts")
        state, why = L.export(ROOT)   # the repository that holds this script, never the working directory; the suite it starts inherits the path
    except Exception as exc:  # noqa: BLE001 - a loader that cannot say is "could not judge"
        state, why = "broken", "%s: %s" % (type(exc).__name__, exc)
    if state == "broken":
        print("require_cases: cannot judge: the local vocabulary could not be judged: %s" % why, file=sys.stderr)
        return 2
    if out_file is not None:
        try:
            with open(out_file, encoding="utf-8") as fh:
                output = fh.read()
            rc = int(rc_given if rc_given is not None else 0)
        except (OSError, ValueError) as exc:
            print("require_cases: cannot read the captured output: %s" % exc, file=sys.stderr)
            return 2
    else:
        try:
            output, rc = execute(spec)
        except (OSError, subprocess.TimeoutExpired) as exc:
            print("require_cases: the command could not run: %s" % exc, file=sys.stderr)
            return 2
    lines, code = verdict(table, keys, output, rc, state, L.release())
    for ln in lines:
        print(ln)
    return code


SIGNAL_CHILD = r"""
import importlib.util, signal, sys
spec = importlib.util.spec_from_file_location("sdr_require_child", sys.argv[1])
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
signal.signal(signal.SIGHUP, signal.SIG_IGN if sys.argv[3] == "nohup" else signal.SIG_DFL)   # never what the caller left (nohup ignores it)
m.load = lambda path=None: {"sleeper": {"command": ["sh", "-c", 'sleep 300 & echo $! > "$1"; wait', "x", sys.argv[2]], "final": "^0 failed$",
                                        "prefix": "  ok   ", "cases": ["a"]}}
sys.exit(m.main(["sleeper"]))
"""


def signal_case(sig, nohup=False):
    """(ok, detail): a child runs this script's main() on a one-key table (load() replaced) whose command starts a `sleep` (in the suite's own
    session) and writes its pid; `sig` is sent to the child, never to the sleep; the child must exit 128 + sig and the sleep must be gone.
    With `nohup` the child starts with SIGHUP ignored: a SIGHUP first must change nothing (child and sleep alive a second later), then `sig`.
    Every pid this case started is killed by exact pid in the end, whatever happened."""
    import tempfile
    import time
    tmp = tempfile.mkdtemp(prefix="require-cases-signal-")
    pidfile = os.path.join(tmp, "sleep.pid")
    child = subprocess.Popen([sys.executable, "-B", "-c", SIGNAL_CHILD, os.path.abspath(__file__), pidfile, "nohup" if nohup else "-"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    pid = None
    try:
        deadline = time.time() + 30
        while time.time() < deadline and pid is None:
            try:
                with open(pidfile, encoding="utf-8") as fh:
                    text = fh.read().strip()
                pid = int(text) if text else None
            except (OSError, ValueError):
                pid = None
            time.sleep(0.05)
        if pid is None:
            return False, "the sleep never wrote its pid (child exit %s)" % child.poll()
        if nohup:
            child.send_signal(signal.SIGHUP)
            time.sleep(1.0)
            if child.poll() is not None or not _BOUNDED.alive(pid):
                return False, "an ignored SIGHUP ended the run: child exit %s, the sleep %s" % (child.poll(), "alive" if _BOUNDED.alive(pid) else "gone")
        child.send_signal(sig)
        try:
            rc = child.wait(timeout=60)
        except subprocess.TimeoutExpired:
            return False, "the child did not exit within 60 s of the signal"
        deadline = time.time() + 10
        while time.time() < deadline and _BOUNDED.alive(pid):
            time.sleep(0.05)
        left = _BOUNDED.alive(pid)
        return rc == 128 + sig and not left, "exit %s, the sleep (pid %d) %s" % (rc, pid, "still alive" if left else "gone")
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
        if pid is not None and _BOUNDED.alive(pid):
            os.kill(pid, signal.SIGKILL)
        for name in ("sleep.pid",):
            try:
                os.remove(os.path.join(tmp, name))
            except OSError:
                pass
        try:
            os.rmdir(tmp)
        except OSError:
            pass


def selftest():
    global TIMEOUT_S
    failed = 0

    def expect(name, cond):
        nonlocal failed
        print(("  ok   " if cond else "  FAIL ") + name)
        failed += 0 if cond else 1

    spec = {"command": ["true"], "final": r"^0 failed$", "prefix": "  ok   ", "cases": ["a case", "b case"]}
    good = "  ok   a case\n  ok   b case\n\n0 failed\n"
    expect("all cases present and a final 0 failed passes", judge("k", spec, good, 0)[:3] == (2, 2, 0))
    expect("a required case missing is counted", judge("k", spec, "  ok   a case\n\n0 failed\n", 0)[:3] == (1, 2, 0))
    expect("a missing final 0 failed line is a failure", judge("k", spec, "  ok   a case\n  ok   b case\n", 0)[2] == 1)
    expect("a non-zero exit is a failure", judge("k", spec, good, 1)[2] == 1)
    expect("a FAIL line is counted", judge("k", spec, good.replace("  ok   b case", "  FAIL b case"), 0)[2] >= 1)
    expect("empty output is a failure, not a pass", judge("k", spec, "", 0)[:3] == (0, 2, 1))
    # a case that needs a retired name: every state is an argument here, so no case depends on what the caller's environment holds
    spec3 = dict(spec, needsVocabulary=["b case"])
    mark = "  %s: b case\n" % NOT_RUN
    absent = "  ok   a case\n" + mark + "%s: 1 cases\n\n0 failed\n" % NOT_RUN
    expect("without the list a listed case that printed its NOT RUN line is counted as not run, and the key passes", judge("k", spec3, absent, 0, "absent") == (1, 2, 0, [], 1))
    expect("without the list a case that printed NOT RUN and is NOT listed is a missing case", judge("k", spec, absent, 0, "absent")[::2] == (1, 0, 0) and judge("k", spec, absent, 0, "absent")[3] == ["missing case: b case"])
    expect("without the list a listed case that printed nothing at all is a missing case", judge("k", spec3, "  ok   a case\n\n0 failed\n", 0, "absent")[3:] == (["missing case: b case"], 0))
    expect("with the list a NOT RUN line is a failure, never a count", judge("k", spec3, absent, 0, "present")[2:] == (1, ["missing case: b case", judge("k", spec3, absent, 0, "present")[3][1]], 0)
           and "while the local vocabulary is present" in judge("k", spec3, absent, 0, "present")[3][1])
    expect("with the list a listed case that ran is a present case like any other", judge("k", spec3, good, 0, "present") == (2, 2, 0, [], 0))
    expect("without the list in a release a not-run case is a failure with the sentence", judge("k", spec3, absent, 0, "absent", True)[2] == 1 and RELEASE_SENTENCE in judge("k", spec3, absent, 0, "absent", True)[3][-1])
    expect("a name under needsVocabulary that is not a required case is found", stray_needs(dict(spec, needsVocabulary=["c case"])) == ["c case"] and stray_needs(spec3) == [])
    try:
        strays = {k: stray_needs(v) for k, v in load().items() if stray_needs(v)}
        expect("in the table every name under needsVocabulary is a required case of its key", not strays)
    except (OSError, ValueError, KeyError):
        expect("the table can be read for its needsVocabulary lists", False)
    expect("a key's own timeout is its budget", budget({"timeout": 2400}) == 2400)
    expect("a timeout below the default, a string or a boolean is ignored", budget({"timeout": 5}) == TIMEOUT_S and budget({"timeout": "9999"}) == TIMEOUT_S and budget({"timeout": True}) == TIMEOUT_S)
    expect("no timeout is the default", budget({}) == TIMEOUT_S)
    kept, TIMEOUT_S = TIMEOUT_S, 1
    nap = [sys.executable, "-c", "import time; time.sleep(3); print('done')"]
    try:
        expect("a command that outlives the default budget but not its own runs to the end", execute({"command": nap, "timeout": 10}) == ("done\n", 0))
        try:
            execute({"command": nap})
            outlived = False
        except subprocess.TimeoutExpired:
            outlived = True
        expect("and one with no budget of its own is stopped at the default", outlived)
    finally:
        TIMEOUT_S = kept
    for sig, name in ((signal.SIGTERM, "SIGTERM"), (getattr(signal, "SIGHUP", None), "SIGHUP")):
        if sig is None or os.name != "posix":
            continue
        ok, why = signal_case(sig)
        expect("%s to this script while it runs a suite kills the suite's process group and exits %d" % (name, 128 + sig), ok)
        if not ok:
            print("       " + why)
    if os.name == "posix" and getattr(signal, "SIGHUP", None) is not None:
        ok, why = signal_case(signal.SIGTERM, nohup=True)
        expect("a SIGHUP ignored when the script started (nohup) stays ignored, and a SIGTERM still kills the suite's group and exits 143", ok)
        if not ok:
            print("       " + why)
    # several keys, one run: the table is an argument here, so no case depends on what the real table holds
    two = {"k1": dict(spec), "k2": dict(spec, cases=["b case"], timeout=1800), "other": dict(spec, command=["false"])}
    shared, why = shared_spec(two, ["k1", "k2"])
    lines, code = verdict(two, ["k1", "k2"], good, 0)
    expect("several keys with one command run it once and judge each",
           why is None and shared == {"command": ["true"], "timeout": 1800} and code == 0
           and lines == [summary("k1", 2, 2, 0, 0), summary("k2", 1, 1, 0, 0)]
           and verdict(two, ["k1", "k2"], "  ok   a case\n\n0 failed\n", 0)[1] == 1)
    refused, why = shared_spec(two, ["k1", "other"])
    expect("keys with different commands are refused", refused is None and "different commands" in (why or "")
           and shared_spec(two, ["k1", "k3"])[0] is None and "unknown key" in shared_spec(two, ["k1", "k3"])[1])
    red = good.replace("  ok   b case", "  FAIL b case")
    lines, code = verdict(two, ["k1"], red, 0)
    expect("a FAIL line of the output is printed before the summary",
           code == 1 and "  FAIL b case" in lines and lines.index("  FAIL b case") < len(lines) - 1
           and verdict(two, ["k1"], "".join("  FAIL f%d\n" % i for i in range(MAX_ECHO + 3)) + good, 0)[0][MAX_ECHO:MAX_ECHO + 1] == ["... and 3 more FAIL lines"])
    expect("with FAIL lines echoed the summary is still the last line, unchanged",
           lines[-1] == summary("k1", *[judge("k1", spec, red, 0)[i] for i in (0, 1, 2, 4)])
           == "require_cases: k1: 1 of 2 required cases present, 1 failed"
           and verdict(two, ["k1"], good, 0)[0][-1] == "require_cases: k1: 2 of 2 required cases present, 0 failed")
    try:
        table = load()
        expect("no required-cases key runs require_cases.py", bool(table) and not [k for k, v in table.items()
               if any("require_cases" in str(part) for part in v["command"])])
        expect("the PowerShell key, which runs the whole installer suite again, has its own larger budget", budget(table["installers-powershell"]) >= 1800)
        expect("the table has the seven keys", set(table) >= {"check-pipeline", "plan-pipeline", "status-block", "write-agents", "check-roadmap", "conversion-guards", "installers"})
    except (OSError, ValueError):
        expect("the table can be read", False)
    # The Windows table: three sets per key, one NOT RUN format, eight refusals, coverage, the closed facility list and the ceiling fields.
    # Every table here is an argument or a file this selftest writes, so no case depends on what the real Windows table holds.
    import contextlib
    import io
    import shutil
    import tempfile
    wspec = {"command": ["python3", "x"], "final": r"^done, (?P<notrun>\d+) not run on native Windows$", "prefix": "  ok   ",
             "cases": ["r1", "r2"], "posixOnlyCases": {"p1": "fifo"}, "machineDependentCases": {"m1": "symlink privilege"}, "ceilingS": 780}
    nr_p1 = "NOT RUN on native Windows (fifo): p1\n"
    wgood = "  ok   r1\n  ok   r2\n" + nr_p1 + "  ok   m1\ndone, 1 not run on native Windows\n"

    def wj(out, rc=0, key="windows-x", spec=wspec):
        return windows_judge(key, spec, out, rc)

    def refused(res, n):
        return any(p.startswith("refused (%d)" % n) for p in res[3]) and res[2] >= 1

    def mainrun(argv):
        o, e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
            rc = main(argv)
        return rc, o.getvalue(), e.getvalue()

    expect("an unlisted NOT RUN line is a refusal, never a pass",
           refused(wj(wgood.replace("done, 1", "NOT RUN on native Windows (fifo): zz\ndone, 2")), 2)
           and refused(wj(wgood.replace(nr_p1, "NOT RUN on native Windows (pty): p1\n")), 2))
    expect("a posix-only case that printed ok is a refusal", refused(wj(wgood.replace(nr_p1, "  ok   p1\n").replace("done, 1", "done, 0")), 3))
    expect("a listed posix-only case with no NOT RUN line, or a NOT RUN line in any other format, is a refusal",
           refused(wj(wgood.replace(nr_p1, "").replace("done, 1", "done, 0")), 4)
           and refused(wj(wgood.replace(nr_p1, "NOT RUN (fifo): p1\n").replace("done, 1", "done, 0")), 1)
           and refused(wj(wgood.replace(nr_p1, "NOT RUN on POSIX (fifo): p1\n").replace("done, 1", "done, 0")), 1))
    md_nr = wj(wgood.replace("  ok   m1\n", "NOT RUN on native Windows (symlink privilege): m1\n").replace("done, 1", "done, 2"))
    expect("K must equal the NOT RUN lines; a machine-dependent case passes as ok or as its NOT RUN line and the summary names which",
           refused(wj(wgood.replace("done, 1", "done, 0")), 7) and refused(wj(wgood.replace("done, 1 not run on native Windows", "done")), 7)
           and wj(wgood)[4] == ["require_cases: windows-x: machine-dependent: m1: ran"]
           and md_nr[2] == 0 and md_nr[4] == ["require_cases: windows-x: machine-dependent: m1: NOT RUN (symlink privilege)"]
           and refused(wj(wgood.replace("  ok   m1\n", "")), 6))
    expect("the default table refuses a NOT RUN on native Windows line",
           judge("k", spec, good.replace("\n0 failed", "NOT RUN on native Windows (fifo): b case\n\n0 failed"), 0)[2] >= 1
           and judge("k", spec, "NOT RUN on POSIX (junction): a twin\n" + good, 0)[:3] == (2, 2, 0))
    tally = dict(wspec, machineDependentCases={"m1": "symlink privilege", "plant held: P1": "symlink privilege"})
    tally_nr = "NOT RUN on native Windows (symlink privilege): plant held: P1\n"
    tally_log = wgood.replace("done, 1", tally_nr + "done, 2")
    both = wgood.replace("  ok   m1\n", "  ok   m1\nNOT RUN on native Windows (symlink privilege): m1\n").replace("done, 1", "done, 2")
    expect("a name with an ok line and a NOT RUN line is a refusal, in either table, and so is one with a FAIL line in each form of the FAIL-line rule "
           "(a Tally `FAIL plant <pid> did not hold  [...]` line for `plant held: <pid>` included); a machine-dependent one is never reported ran",
           refused(wj(both), 8) and not [x for x in wj(both)[4] if x.endswith(": ran")]
           and refused(wj(both.replace("  ok   m1\n", "  FAIL m1\n")), 8)
           and refused(wj(both.replace("  ok   m1\n", "  FAIL m1  [why]\n")), 8)
           and wj(tally_log, key="windows-bench-gate", spec=tally)[2] == 0
           and refused(wj(tally_log.replace(tally_nr, tally_nr + "  FAIL plant P1 did not hold  [a [bracketed] detail]\n"), key="windows-bench-gate", spec=tally), 8)
           and judge("k", spec, good.replace("  ok   a case\n", "  ok   a case\nNOT RUN on POSIX (junction): a case\n"), 0)[2] >= 1)
    expect("a `  FAIL <name> -- <why>` line is that name's FAIL line (addendum Revision 12): refusal (8) on a Windows log and in the default table, "
           "and never a prefix of a longer name",
           refused(wj(both.replace("  ok   m1\n", "  FAIL m1 -- failed: planted\n")), 8)
           and judge("k", spec, good.replace("  ok   a case\n", "  FAIL a case -- why\nNOT RUN on POSIX (junction): a case\n"), 0)[2] >= 2
           and not has_fail_line("windows-x", wspec, ["  FAIL m1x -- why"], "m1"))
    cov_spec = dict(wspec, nameRegex={"r2 run N": r"r2 run \d+"})
    cov_log = "  ok   r1\n  ok   r2 run 7  (timing retry used)\n  ok   new one\nNOT RUN on POSIX (junction): twin\nNOT RUN on POSIX (junction): m1\n0 failed\n"
    plant_spec = dict(wspec, cases=["planted G-1"])
    cov_lines, cov_rc = coverage("windows-x", dict(cov_spec, cases=["r1", "r2 run N"]), cov_log)
    expect("a Linux ok-line name in none of the three sets fails coverage, and so does a NOT RUN on POSIX name in neither required nor machineDependentCases; "
           "a planted <pid> kill line is that name's ok line in the four plant keys; the timing retry suffix and a listed nameRegex are the only "
           "normalisations, in judgement and in coverage alike",
           cov_rc == 1 and cov_lines[-1] == "require_cases: windows-x: coverage: 3 ok-line names of the Linux run, 2 not in the Windows table"
           and any(ln.endswith("not in the Windows table: new one") for ln in cov_lines) and any(ln.endswith(": twin") for ln in cov_lines)
           and coverage("windows-speckit-gate", plant_spec, "  planted G-1: a defect: killed\n")[1] == 0
           and coverage("windows-speckit-gate", dict(plant_spec, cases=[]), "  planted G-1: a defect: killed\n")[1] == 1
           and coverage("windows-x", plant_spec, "  planted G-1: a defect: killed\n")[1] == 0
           and coverage("windows-x", plant_spec, "  planted G-1: a defect: killed\n")[0][-1].endswith("0 ok-line names of the Linux run, 0 not in the Windows table")
           and wj("  ok   r1\n  ok   r2 run 9  (timing retry used)\n" + nr_p1 + "  ok   m1\ndone, 1 not run on native Windows\n",
                  spec=dict(cov_spec, cases=["r1", "r2 run N"]))[:3] == (2, 2, 0)
           and wj("  ok   r1\n  ok   r2 extra\n" + nr_p1 + "  ok   m1\ndone, 1 not run on native Windows\n", spec=dict(cov_spec, cases=["r1", "r2 run N"]))[0] == 1)
    facility_rows = (table_problems({"windows-x": dict(wspec, posixOnlyCases={"p1": "a facility nobody listed"})}) != []
                     and table_problems({"windows-x": dict(wspec, machineDependentCases={"r1": "symlink privilege"})}) != []
                     and table_problems({"windows-x": wspec}) == [])
    tmp = tempfile.mkdtemp(prefix="require-cases-selftest-")
    try:
        def write_table(name, table):
            p = os.path.join(tmp, name)
            with open(p, "w", encoding="utf-8", newline="\n") as fh:
                json.dump(table, fh)
            return p
        wtable = {"windows-kernel": dict(wspec, ceilingS=1260), "windows-b": dict(wspec, measureS=3600), "posixOnlyScripts": {},
                  "windows-a": dict(wspec, ceilingS=60)}
        tpath = write_table("w.json", wtable)
        log = os.path.join(tmp, "x.log")
        with open(log, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(wgood)
        rc_t, out_t, _e = mainrun(["--table", tpath, "windows-a", "--output-file", log, "--rc", "0"])
        expect("a key read from --table is judged against that table",
               rc_t == 0 and out_t.splitlines()[-1] == "require_cases: windows-a: 2 of 2 required cases present, 0 failed"
               and mainrun(["--table", tpath, "windows-a", "--output-file", log, "--rc", "3"])[0] == 1)
        expect("a --table key is unknown to the default table",
               mainrun(["windows-a", "--output-file", log, "--rc", "0"])[0] == 2 and mainrun(["--table", tpath, "posixOnlyScripts", "--output-file", log, "--rc", "0"])[0] == 2)
        bad_fac = write_table("f.json", dict(wtable, **{"windows-a": dict(wspec, ceilingS=60, posixOnlyCases={"p1": "nope"})}))
        rc_f, out_f, err_f = mainrun(["--table", bad_fac, "windows-a", "--output-file", log, "--rc", "0"])
        expect("a facility outside the closed list refuses the table when it is loaded, and nothing is judged",
               facility_rows and rc_f == 2 and out_f == "" and "nope" in err_f)
        rc_k, out_k, _e = mainrun(["--table", tpath, "--script-keys"])
        expect("--script-keys prints every key but windows-kernel in table order, never posixOnlyScripts, and an unreadable table is exit 2, never an empty list",
               rc_k == 0 and out_k == "windows-b\nwindows-a\n" and mainrun(["--table", os.path.join(tmp, "absent.json"), "--script-keys"])[:2] == (2, "")
               and mainrun(["--table", write_table("broken.json", {"windows-a": "x"}), "--script-keys"])[:2] == (2, ""))
        twin_log = os.path.join(tmp, "twin.log")
        with open(twin_log, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("  ok   r1\n  ok   r2\nNOT RUN on POSIX (junction): twin\n0 failed\n")
        expect("--coverage is exit 1 when the only uncovered item is a NOT RUN on POSIX case in neither required nor machineDependentCases",
               mainrun(["--table", tpath, "--coverage", "windows-a", "--output-file", twin_log])[0] == 1)
        malformed = [dict(wspec, ceilingS=None), dict(wspec, ceilingS=90), dict(wspec, ceilingS=3660), dict(wspec, ceilingS=0), dict(wspec, ceilingS=True),
                     dict(wspec, measureS=1800), dict(wspec, measureS=3600, ceilingRow="LEDGER 1"), dict(wspec, ceilingRow=""), dict(wspec, ceilingRow=" ")]
        malformed[0].pop("ceilingS")
        refused_all = all(table_problems({"windows-a": m}) and mainrun(["--table", write_table("m%d.json" % i, {"windows-a": m}), "--script-keys"])[:2] == (2, "")
                          for i, m in enumerate(malformed))
        default_ok = False
        try:
            default_ok = table_problems(load()) == [] and judge("k", spec, good, 0)[:3] == (2, 2, 0)
        except (OSError, ValueError):
            pass
        expect("a ceiling field out of its rule refuses the Windows table when it is loaded (a key with no ceilingS, a ceilingS that is not a multiple of 60 in "
               "60..3600, a measureS other than 3600, measureS beside ceilingRow, a ceilingRow with no text), and nothing is judged; posixOnlyScripts needs no "
               "ceilingS, and the default table, which holds no ceiling field, loads and judges unchanged",
               refused_all and table_problems(wtable) == [] and default_ok and table_problems({"windows-a": dict(wspec, ceilingRow="LEDGER 9")}) == [])
        c = lambda *a: mainrun(["--table", tpath, "--ceiling"] + list(a))[:2]
        expect("--ceiling prints the key's ceilingS and its measureS or 0; with --wall it prints 1.5 x the largest wall rounded up to 60, never below ceilingS "
               "and never above 3600, followed by \" capped\" when 3600 bound it; an unknown key, an unreadable table or a wall that is not a positive number is "
               "exit 2, never a default",
               c("windows-kernel") == (0, "1260 0\n") and c("windows-b") == (0, "780 3600\n")
               and c("windows-b", "--wall", "1000", "--wall", "1561.2") == (0, "2400\n") and c("windows-b", "--wall", "100") == (0, "780\n")
               and c("windows-b", "--wall", "2401") == (0, "3600 capped\n") and c("windows-b", "--wall", "2400") == (0, "3600\n")
               and c("windows-zz")[0] == 2 and c("posixOnlyScripts")[0] == 2 and c("windows-b", "--wall", "0")[0] == 2 and c("windows-b", "--wall", "x")[0] == 2
               and c("windows-b", "--wall", "-5")[0] == 2 and mainrun(["--table", os.path.join(tmp, "absent.json"), "--ceiling", "windows-b"])[0] == 2)
        # Shard families (#39): a family is the suite's three sets split over N keys; every reader refuses a broken family.
        fam = "windows-speckit-gate"   # a plant key's family, so its shards' plant lines count
        def shard_key(i, n, **kw):
            k = dict(wspec, command=["python3", "-B", "scripts/x.py", "--selftest", "--shard", "%d/%d" % (i, n)], shard="%d/%d" % (i, n))
            k.update(kw)
            return k
        ftable = {"windows-kernel": dict(wspec, ceilingS=1260), "windows-a": dict(wspec, ceilingS=60),
                  fam + "-1": shard_key(1, 2, cases=["r1", "planted P-1"]),
                  fam + "-2": shard_key(2, 2, cases=["r2", "planted P-2"], posixOnlyCases={}, machineDependentCases={}),
                  "windows-z": dict(wspec, ceilingS=120)}
        fpath = write_table("fam.json", ftable)
        expect("a complete shard family is a valid table, --script-keys lists every shard key, and --coverage-keys prints each family once, by its name, in table order",
               table_problems(ftable) == [] and mainrun(["--table", fpath, "--script-keys"])[:2] == (0, "windows-a\n%s-1\n%s-2\nwindows-z\n" % (fam, fam))
               and mainrun(["--table", fpath, "--coverage-keys"])[:2] == (0, "windows-a\n%s\nwindows-z\n" % fam)
               and mainrun(["--table", tpath, "--coverage-keys"])[:2] == (0, "windows-b\nwindows-a\n")
               and mainrun(["--table", os.path.join(tmp, "absent.json"), "--coverage-keys"])[:2] == (2, ""))
        expect("the shard keys of a plant key's family are plant keys too, and no other key ending in a number is",
               is_plant_key(fam + "-3") and is_plant_key(fam) and not is_plant_key("windows-x-3") and not is_plant_key("windows-a"))

        def flog(extra=""):
            p = os.path.join(tmp, "fam.log")
            with open(p, "w", encoding="utf-8", newline="\n") as fh:
                fh.write("  ok   r1\n  ok   r2\n  planted P-1: a defect: killed\n  planted P-2: a defect: killed\n" + extra + "0 failed\n")
            return mainrun(["--table", fpath, "--coverage", fam, "--output-file", p])
        rc_u, out_u, _e = flog()
        rc_c, out_c, _e = flog("  ok   r9\n")
        rc_p, out_p, _e = flog("  planted P-9: a defect: killed\n")
        expect("--coverage <family> judges the Linux log against the union of the family's keys: it passes when every name is in one shard key, and "
               "fails (exit 1) on a case name or a planted <pid> that is in no shard key",
               rc_u == 0 and out_u.splitlines()[-1].endswith("coverage: 4 ok-line names of the Linux run, 0 not in the Windows table")
               and rc_c == 1 and "not in the Windows table: r9" in out_c and rc_p == 1 and "not in the Windows table: planted P-9" in out_p
               and mainrun(["--table", fpath, "--coverage", "windows-nofam", "--output-file", os.path.join(tmp, "fam.log")])[0] == 2)
        broken = {
            "a shard that is not I/N (0/2)": {fam + "-1": shard_key(1, 2, shard="0/2")},
            "a shard past its N (3/2)": {fam + "-1": shard_key(1, 2, shard="3/2")},
            "a shard of one (1/1)": {fam + "-1": shard_key(1, 2, shard="1/1")},
            "a shard of 17": {fam + "-1": shard_key(1, 2, shard="1/17")},
            "a shard with a leading zero": {fam + "-1": shard_key(1, 2, shard="01/2")},
            "a shard that is no text": {fam + "-1": shard_key(1, 2, shard=12)},
            "a --shard value that is not the shard field": {fam + "-1": shard_key(1, 2, command=["python3", "x.py", "--selftest", "--shard", "2/2"])},
            "a shard key whose command has no --shard": {fam + "-1": shard_key(1, 2, command=["python3", "x.py", "--selftest"])},
            "a shard key whose command has --shard twice": {fam + "-1": shard_key(1, 2, command=["python3", "x.py", "--selftest", "--shard", "1/2", "--shard", "1/2"])},
            "a key whose command has --shard and no shard field": {"windows-a": dict(wspec, ceilingS=60, command=["python3", "x.py", "--shard", "1/2"])},
            "a shard key not named <family>-<I>": {fam + "-1": shard_key(2, 2), fam + "-2": shard_key(1, 2)},
            "a family with a key dropped": {fam + "-2": None},
            "a family with two Ns": {fam + "-2": shard_key(2, 3)},
            "a family whose name is a key": {fam: dict(wspec)},
            "a key named like a shard with no shard field": {fam + "-3": dict(wspec)},
        }
        refused_shards = []
        for i, (why, change) in enumerate(sorted(broken.items())):
            t = dict(ftable)
            for k, v in change.items():
                if v is None:
                    del t[k]
                else:
                    t[k] = v
            if not table_problems(t) or mainrun(["--table", write_table("s%d.json" % i, t), "--script-keys"])[:2] != (2, ""):
                refused_shards.append(why)
        expect("a broken shard family refuses the Windows table for every reader (exit 2, nothing printed): a shard that is not I/N with 1 <= I <= N "
               "and 2 <= N <= 16, a command whose --shard is not its shard (or absent, or twice), --shard with no shard field, a key not named "
               "<family>-<I>, a family that is not exactly <family>-1 .. <family>-N with one N, a family name that is a key, a key named like a "
               "shard with no shard field", not refused_shards)
        if refused_shards:
            print("       accepted: %s" % "; ".join(refused_shards))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n%d failed" % failed)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
