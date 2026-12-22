#!/usr/bin/env python3
"""Three facts the pipeline prompts must not leave to an agent's reading: test counts, the proof of main, the gate speed.

    gate-facts.py counts      --log F [--root R] [--config PATH]
    gate-facts.py compare     --root R --log F [--config PATH] [--state-dir D]
    gate-facts.py main-owed   --root R [--config PATH] [--state-dir D]
    gate-facts.py main-record --root R --sha S --log F [--state-dir D]
    gate-facts.py rebaseline  --root R --log F [--state-dir D]
    gate-facts.py speed       --seconds S --source measured|stated [--noisy-runs N] [--threshold-s T] [--name N] [--roadmap-copy DIR [--roadmap-file F] [--state-dir D]]
    gate-facts.py --selftest

How a project declares what its test command prints: the owner-reserved key `gateExpect` of docs/process/pipeline.json, an object.
`{"format": "unittest"}`, `{"format": "node-test"}` or `{"format": "pytest"}` (built in, each read from the output of the real runner), or
`{"ran": "<regex>", "skipped": "<regex>"}` for any other runner (jest, vitest, go, cargo ...): each regex has exactly ONE capture group, is
matched against every line, and the integers are summed over every matching line. A gate `a && b` with two runners declares one regex that
alternates inside a non-capturing group, for example `^(?:Ran |ℹ tests )(\\d+)`. A declared format whose counts cannot be read is a refusal,
never a pass. ANSI colour codes are stripped and the log is read line by line in bounded memory. A line longer than 64 KiB makes the log `unreadable` (a count could hide in it), and so does a line of more than 2048 characters under custom patterns, a custom pattern that repeats a repetition (`(a+)+`) and one match that takes more than 2 seconds. A count of more than 15 digits is not a count. The built-in formats also count the tests that are EXPECTED to fail or passed unexpectedly (pytest `xfailed` and `xpassed`, unittest `expected failures` and `unexpected successes`) as their own counter `xfail`: it is part of `ran`, may not rise against the baseline (`refused xfail-rose`), and a baseline recorded before this counter existed is not held to it. The unittest count is the LAST `Ran N tests` summary at column 0 (an indented one is some test's own output) and the status line that follows it.

`compare` reads the baseline for the CURRENT gate command from <git common dir>/sdr/main-gate.json (`main-record` writes it) and ends with
`gate-facts: counts holds`, `gate-facts: counts unchecked <reason>` (exit 0, the caller copies the line into its notes) or
`gate-facts: counts refused <reason>` (exit 1). `main-owed` answers whether the main branch's tip has a recorded green gate (`proved` exit 0,
`owed` exit 1, a record that cannot be read exit 2); the barrier's own record is never consulted. `main-record` is run only by the main-gate
agent after a green exit and by the merger after the fast-forward, and it never LOWERS the counts of the recorded baseline for the same gate command (fewer tests, more skipped or more expected failures are refused): it takes the gate command and the counting rule from the main branch's
COMMITTED pipeline.json (never an argument, never the work tree's copy) and trusts its caller that the gate was green, with one cheap exception: a log whose own runner
summary reports failing tests (pytest `1 failed, 6 passed in 0.1s`, unittest `FAILED (failures=1)`, node `ℹ fail 1`) is refused, exit 1, even when the caller said exit 0; a log with
no such summary (an unknown runner, a custom pattern, no summary line) is still accepted on the caller's word, a residual that is stated and not closed. `rebaseline` lowers the
stored counts and needs a person at a terminal who types the phrase it prints. `speed` turns a gate time and the owner's threshold into a
verdict (`order-first`, `ok`, `no-threshold`) and, for `order-first`, prints the roadmap texts to insert. A `measured` time needs `--noisy-runs N` (bench-gate's `noisyRuns`) and is
refused, exit 1, when N is above 0: a time taken on a loaded machine is not the gate's own. With `--roadmap-copy DIR` it inserts them into a COPY: DIR must be a directory
strictly inside the system temp directory (or `--state-dir`), not a symlink, holding no file git tracks; `--roadmap-file` is a plain file name, never a path; a symlinked or hard-linked (more than one name)
roadmap or build-order file is refused, and both are written through a temporary file and `os.replace` (the name is replaced, never the file it may point at); and any refusal leaves the copy exactly as it was.

Known limit of the proof: `main-owed` compares the record's sha and command hash with main's tip and the confirmed gate; it cannot tell a record that was FORGED with
the right sha (`ran: 0`, or `ran: 10**30`, which then makes every later gate `tests-lost`) from a real one. The control is role separation (the agent that runs the
gate does not write the record), the same residual `record-barrier.py` has. `main-record` holds an exclusive lock (`main-gate.lock` beside the record) around its read,
compare and write, re-reading the record inside it, so two writers cannot lower the baseline; `rebaseline` re-reads inside the same lock before it writes, and a record it
repairs is first renamed to `main-gate.json.corrupt-<UTC time>` (never overwritten). A record that is a directory, a FIFO or a device is refused by every command with
exit 2 and the advice to remove or move it; nothing here renames or deletes it.

Limit: an early `return` inside a test is neither a skip nor a lost test; it needs a project marker or a coverage floor and this check cannot see it.
Known limits, not fixed: `rebaseline` asks for a person at a terminal, and a process that deliberately opens a pseudo-terminal (as the selftest does) is
indistinguishable from one; the control is the habit of the owner, not the script. `main-owed --config FILE` reads the pipeline.json it is given instead of the main
branch's committed copy (it exists for tests and fixtures), so a caller that passes it chooses what is proved; the pipeline never does.

Exit codes: 0 pass, 1 refused, 2 could not decide (never read as a pass). The last stdout line is `gate-facts: <subcommand> <verdict>`.
"""

# --- sdrlib bootstrap: byte-identical in every script that imports it, compared by check-consistency.py ---
import os as _os, sys as _sys
_sys.dont_write_bytecode = True
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
try:
    import sdrlib
except Exception as _exc:
    _sys.stderr.write("cannot import sdrlib: %s\n" % _exc)
    _sys.exit(2)
# --- end bootstrap ---

import argparse
import contextlib
import hashlib
import io
import json
import math
import os
import queue
import re
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time

NAME = "gate-facts"
HERE = os.path.dirname(os.path.abspath(__file__))
SUBCOMMANDS = ["counts", "compare", "main-owed", "main-record", "rebaseline", "speed"]
RECORD_FILE = "main-gate.json"
LOCK_FILE = "main-gate.lock"            # the exclusive lock around main-record's read, compare and write (the baseline only goes up)
LINE_LIMIT = 65536                      # bytes of one line that are read; a longer line makes the log unreadable (a count could hide in it)
CUSTOM_LINE_LIMIT = 2048                # characters of one line a custom pattern may be matched against; a longer line is unreadable
MATCH_SECONDS = 2.0                     # one custom-pattern match that takes longer than this ends in a refusal
MATCH_IN_CHILD = sdrlib.WINDOWS         # addendum D.8: where there is no SIGALRM (native Windows) a custom pattern is matched in a child process killed after MATCH_SECONDS
MATCH_START_SECONDS = 30.0              # how long the matcher child may take to say `ready` (a bound written here, not measured); past it: exit 2, never a slow pattern
MATCH_CLOSE_SECONDS = 5.0               # how long close() waits for the matcher child to end after its stdin is closed (written, not measured); then it is killed
MAX_DIGITS = 15                         # a count longer than this is not a count
FORMATS = ("unittest", "node-test", "pytest")
SOURCES = ("measured", "stated")
DEFAULT_SPEED_NAME = "gate-speed"
ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")
INT_RE = re.compile(r"[0-9]+")
THOUSANDS_RE = re.compile(r"[0-9]{1,3}(?:,[0-9]{3})+")
NAME_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
SHA_ARG_RE = re.compile(r"[0-9a-fA-F]{7,64}")
PYTEST_SUMMARY = re.compile(r"^(?:[0-9]+ [a-z]+(?:, )?)+ in [0-9.]+s(?: \(.*\))?$|^no tests ran in [0-9.]+s(?: \(.*\))?$")
PYTEST_PART = re.compile(r"([0-9]+) ([a-z]+)")
PYTEST_RAN_WORDS = ("passed", "failed", "skipped", "error", "errors", "xfailed", "xpassed")
PYTEST_XFAIL_WORDS = ("xfailed", "xpassed")
UNITTEST_RAN = re.compile(r"^Ran ([0-9]+) tests? in ")                                  # column 0 only: indented output is some test's own
UNITTEST_STATUS = re.compile(r"^(?:OK|FAILED) \((.*)\)\s*$")
UNITTEST_FIELD = re.compile(r"\s*([a-z ]+)=([0-9]+)\s*$")
UNITTEST_XFAIL_KEYS = ("expected failures", "unexpected successes")
NODE_RAN = re.compile(r"^\s*(?:ℹ|#) tests (\d+)\s*$")
NODE_SKIPPED = re.compile(r"^\s*(?:ℹ|#) skipped (\d+)\s*$")
NODE_FAIL = re.compile(r"^\s*(?:ℹ|#) fail (\d+)\s*$")
PYTEST_FAIL_WORDS = ("failed", "error", "errors")
UNITTEST_FAIL_KEYS = ("failures", "errors")


try:
    import re._parser as sre_parse          # Python 3.11 and later
except ImportError:                         # pragma: no cover
    import sre_parse


class Bad(Exception):
    """The log cannot be used: the caller turns it into a refusal."""


class Slow(BaseException):
    """A custom pattern took longer than MATCH_SECONDS on one line (raised by the alarm, caught in Counter)."""


def _alarm(_signum, _frame):
    raise Slow()


# The matcher child of addendum D.8 (standard library only): it reads one JSON line with the two patterns, compiles them, writes `ready`, then answers each
# request line {"k": <0 ran, 1 skipped>, "line": <the line>} with {"m": <matched>, "g": <group 1 or null>}, and ends at end of input. The pipes are binary and
# carry UTF-8 JSON written with ensure_ascii, so no text-mode encoding is involved.
MATCH_CHILD = """import json, re, sys
inp, out = sys.stdin.buffer, sys.stdout.buffer
first = inp.readline()
if not first:
    sys.exit(0)
rx = [re.compile(p) for p in json.loads(first.decode("utf-8"))]
out.write(b"ready\\n")
out.flush()
while True:
    req = inp.readline()
    if not req:
        break
    req = json.loads(req.decode("utf-8"))
    m = rx[req["k"]].search(req["line"])
    out.write((json.dumps({"m": m is not None, "g": m.group(1) if m else None}, ensure_ascii=True) + "\\n").encode("utf-8"))
    out.flush()
"""


def _pump(stream, replies):
    """The matcher child's stdout, line by line, into `replies`, then None at its end: a pipe has no read time-out on Windows, a queue does."""
    try:
        for line in iter(stream.readline, b""):
            replies.put(line)
    except (OSError, ValueError):
        pass
    finally:
        replies.put(None)
        try:
            stream.close()
        except OSError:
            pass


class _Found(object):
    """A match the child reported: group(1) is what it captured (None for no match, or a group that did not take part), so `feed` reads it as it reads re's."""

    def __init__(self, g):
        self.g = g

    def group(self, _n):
        return self.g


def nested_repeat(pattern):
    """True when the compiled pattern repeats something that itself repeats ((a+)+, (a*)*, (?:a|b+)*): the shape that backtracks without end."""
    def walk(items, inside):
        for op, av in items:
            name = str(op)
            if name in ("MAX_REPEAT", "MIN_REPEAT", "POSSESSIVE_REPEAT"):
                hi = av[1]
                if hi > 1 and inside:
                    return True
                if walk(av[2], inside or hi > 1):
                    return True
            elif name == "SUBPATTERN":
                if walk(av[3], inside):
                    return True
            elif name == "BRANCH":
                if any(walk(branch, inside) for branch in av[1]):
                    return True
            elif name in ("ASSERT", "ASSERT_NOT"):
                if walk(av[1], inside):
                    return True
            elif name == "ATOMIC_GROUP":
                if walk(av, inside):
                    return True
            elif name == "GROUPREF_EXISTS":
                if walk(av[1], inside) or (av[2] is not None and walk(av[2], inside)):
                    return True
        return False
    try:
        return walk(sre_parse.parse(pattern), False)
    except Exception:
        return True


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise sdrlib.Cannot("%s: %s" % (self.prog, message))


# ---------------------------------------------------------------------------
# What the project declared (`gateExpect`) and how a log is counted
# ---------------------------------------------------------------------------

def expect_problems(obj):
    """[text] of everything wrong with a `gateExpect` value; empty when it can be used. Lane P's --check-config calls this."""
    if not isinstance(obj, dict):
        return ["gateExpect must be an object, got %s" % type(obj).__name__]
    probs = []
    keys = set(obj)
    if "format" in obj:
        if keys - {"format"}:
            probs.append("gateExpect: `format` cannot be combined with %s" % ", ".join(sorted(keys - {"format"})))
        if obj["format"] not in FORMATS:
            probs.append("gateExpect.format %r is not a built-in format (%s); declare `ran` and `skipped` patterns instead" % (obj["format"], ", ".join(FORMATS)))
        return probs
    if keys != {"ran", "skipped"}:
        return ["gateExpect needs either `format` or both `ran` and `skipped` (got %s)" % (", ".join(sorted(keys)) or "nothing")]
    for k in ("ran", "skipped"):
        v = obj[k]
        if not isinstance(v, str) or not v:
            probs.append("gateExpect.%s must be a non-empty regular expression string" % k)
            continue
        try:
            rx = re.compile(v)
        except re.error as exc:
            probs.append("gateExpect.%s does not compile: %s" % (k, exc))
            continue
        if rx.groups != 1:
            probs.append("gateExpect.%s must have exactly one capture group, it has %d" % (k, rx.groups))
        if nested_repeat(v):
            probs.append("gateExpect.%s repeats a repetition (like (a+)+): such a pattern can hang on one line; write it without nested quantifiers" % k)
    return probs


class Counter(object):
    """Counts what a declared format prints. `ran` stays None until a line that carries it is seen. `xfail` is the count of tests that are
    expected to fail or that passed unexpectedly (built-in formats only; None under custom patterns, which do not declare it)."""

    def __init__(self, spec):
        self.spec = spec
        self.ran = None
        self.skipped = 0
        self.xfail = 0 if "format" in spec else None
        self.bad = None
        self.rx = None
        self.old_alarm = None
        self.child = None
        if "format" not in spec:
            self.rx = (re.compile(spec["ran"]), re.compile(spec["skipped"]))
            if MATCH_IN_CHILD:  # addendum D.8: no alarm; one matcher child per Counter bounds every match
                self._start_child(spec)
            elif hasattr(signal, "setitimer"):
                try:
                    self.old_alarm = signal.signal(signal.SIGALRM, _alarm)
                except ValueError:  # not the main thread: the line cap and the nested-quantifier check still hold
                    self.old_alarm = None

    def close(self):
        if self.child is not None:  # addendum D.8
            return self._close_child()
        if self.old_alarm is not None:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, self.old_alarm)
            self.old_alarm = None

    def _int(self, text):
        if INT_RE.fullmatch(text) and len(text) <= MAX_DIGITS:
            return int(text)
        if THOUSANDS_RE.fullmatch(text) and len(text) <= MAX_DIGITS + 5:
            return int(text.replace(",", ""))
        self.bad = "a count that is not an integer: %r" % text[:40]
        return 0

    def _ran(self, n):
        self.ran = (self.ran or 0) + n

    def _search(self, rx, line):
        if self.child is not None:  # addendum D.8
            return self._child_search(rx, line)
        if self.old_alarm is None:
            return rx.search(line)
        signal.setitimer(signal.ITIMER_REAL, MATCH_SECONDS)
        try:
            return rx.search(line)
        except Slow:
            raise Bad("a custom pattern took more than %g s on one line" % MATCH_SECONDS)
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)

    def _start_child(self, spec):
        """Start the matcher child and wait for its `ready` at most MATCH_START_SECONDS. A child that cannot start, ends first or is late is killed and
        collected, and the answer is exit 2 (sdrlib.Cannot): a slow start is never read as a slow pattern. Declared, not designed: if this script is
        terminated while a match runs, the child is orphaned until that match ends (its stdin then reads end of input and it exits); it dies with this
        script only when this script's own caller holds it in a kill-on-close job (memo 2.1)."""
        try:
            self.child = subprocess.Popen([sys.executable, "-I", "-B", "-c", MATCH_CHILD], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError as exc:
            raise sdrlib.Cannot("cannot start the custom-pattern matcher: %s" % exc)
        self.replies = queue.Queue()
        threading.Thread(target=_pump, args=(self.child.stdout, self.replies), daemon=True).start()
        why = None
        try:
            self.child.stdin.write((json.dumps([spec["ran"], spec["skipped"]], ensure_ascii=True) + "\n").encode("utf-8"))
            self.child.stdin.flush()
            first = self.replies.get(timeout=MATCH_START_SECONDS)
            if first is None:
                why = "it ended before it was ready (exit %s)" % self.child.poll()
            elif first != b"ready\n":
                why = "it said %r, not `ready`" % first[:60]
        except OSError as exc:
            why = "it could not be given the patterns (%s)" % exc
        except queue.Empty:
            why = "it was not ready within %g s" % MATCH_START_SECONDS
        if why is not None:
            self._kill_child()
            raise sdrlib.Cannot("cannot start the custom-pattern matcher: %s" % why)

    def _kill_child(self):
        try:
            self.child.kill()
        except OSError:
            pass
        self.child.wait()
        try:
            self.child.stdin.close()
        except OSError:
            pass

    def _ended(self):
        """The matcher child ended without an answer: collected, and exit 2 (it could not decide), never a count."""
        self._kill_child()
        raise sdrlib.Cannot("the custom-pattern matcher ended without an answer (exit %s)" % self.child.returncode)

    def _child_search(self, rx, line):
        """One match in the matcher child, bounded by MATCH_SECONDS: past it the child is killed and collected and the answer is today's time-out
        refusal, the same words on the same path (`Bad`, `counts refused`), never a weaker `holds`."""
        try:
            self.child.stdin.write((json.dumps({"k": self.rx.index(rx), "line": line}, ensure_ascii=True) + "\n").encode("utf-8"))
            self.child.stdin.flush()
        except OSError:  # BrokenPipeError included: the child has ended
            self._ended()
        try:
            reply = self.replies.get(timeout=MATCH_SECONDS)
        except queue.Empty:
            self._kill_child()
            raise Bad("a custom pattern took more than %g s on one line" % MATCH_SECONDS)
        if reply is None:
            self._ended()
        try:
            return _Found(json.loads(reply.decode("utf-8"))["g"])
        except (ValueError, KeyError, TypeError):
            self._kill_child()
            raise sdrlib.Cannot("the custom-pattern matcher answered %r, which is not a reply" % reply[:60])

    def _close_child(self):
        """Close the matcher child's stdin, wait at most MATCH_CLOSE_SECONDS, then kill and collect it; after a time-out (already killed) only
        collect it. After this no matcher process is left."""
        if self.child.poll() is None:
            try:
                self.child.stdin.close()
            except OSError:
                pass
            try:
                self.child.wait(timeout=MATCH_CLOSE_SECONDS)
            except subprocess.TimeoutExpired:
                pass
        self._kill_child()

    def feed(self, line):
        fmt = self.spec.get("format")
        if fmt == "unittest":
            m = UNITTEST_RAN.match(line)
            if m:  # the LAST summary of the log is the count: a nested run's output printed earlier is not added to it
                self.ran, self.skipped, self.xfail = self._int(m.group(1)), 0, 0
                return
            m = UNITTEST_STATUS.match(line)
            if m and self.ran is not None:
                for part in m.group(1).split(","):
                    f = UNITTEST_FIELD.match(part)
                    if f and f.group(1) == "skipped":
                        self.skipped = self._int(f.group(2))
                    elif f and f.group(1) in UNITTEST_XFAIL_KEYS:
                        self.xfail += self._int(f.group(2))
        elif fmt == "node-test":
            m = NODE_RAN.match(line)
            if m:
                self._ran(self._int(m.group(1)))
            m = NODE_SKIPPED.match(line)
            if m:
                self.skipped += self._int(m.group(1))
        elif fmt == "pytest":
            text = line.strip().strip("=").strip()
            if PYTEST_SUMMARY.match(text):
                parts = [(self._int(n), w) for n, w in PYTEST_PART.findall(text)]
                self._ran(sum(n for n, w in parts if w in PYTEST_RAN_WORDS))
                self.skipped += sum(n for n, w in parts if w == "skipped")
                self.xfail += sum(n for n, w in parts if w in PYTEST_XFAIL_WORDS)
        else:
            if len(line) > CUSTOM_LINE_LIMIT:
                raise Bad("a line of %d characters is longer than the %d a custom pattern is matched against" % (len(line), CUSTOM_LINE_LIMIT))
            m = self._search(self.rx[0], line)
            if m and m.group(1) is not None:
                self._ran(self._int(m.group(1)))
            m = self._search(self.rx[1], line)
            if m and m.group(1) is not None:
                self.skipped += self._int(m.group(1))


def describe(spec):
    return spec["format"] if "format" in spec else "custom patterns"


def count_log(path, spec):
    """-> (ran, skipped, xfail) of the log under the declared format (xfail is None under custom patterns). Raises Bad when no count line is
    found, one is not a number, or a line is longer than LINE_LIMIT bytes (a count could hide in it). Bounded memory: lines of at most
    LINE_LIMIT bytes are read, and a longer line ends the reading."""
    ctr = Counter(spec)
    try:
        try:
            fh = open(path, "rb")
        except OSError as exc:
            raise sdrlib.Cannot("cannot read the log %s: %s" % (path, exc))
        with fh:
            while True:
                try:
                    chunk = fh.readline(LINE_LIMIT)
                except OSError as exc:
                    raise sdrlib.Cannot("cannot read the log %s: %s" % (path, exc))
                if not chunk:
                    break
                if not chunk.endswith(b"\n") and len(chunk) >= LINE_LIMIT:
                    raise Bad("%s declared but a line is longer than %d bytes, so a count could hide in it" % (describe(spec), LINE_LIMIT))
                for piece in ANSI.sub("", chunk.decode("utf-8", "replace")).replace("\r", "\n").split("\n"):
                    if piece:
                        ctr.feed(piece)
    finally:
        ctr.close()
    if ctr.bad:
        raise Bad("%s declared but %s" % (describe(spec), ctr.bad))
    if ctr.ran is None:
        raise Bad("%s declared but no count line in the log" % describe(spec))
    return ctr.ran, ctr.skipped, ctr.xfail


def failing_summary(path):
    """-> a phrase naming the first line of the log that is a runner's OWN summary of failing tests (pytest `1 failed, 6 passed in 0.1s`, unittest `FAILED (failures=1)`,
    node's `ℹ fail 1`), or None. `main-record` trusts its caller's word that the gate exited 0; a log that says otherwise is refused here even so. Deliberately narrow: only
    those three whole-line shapes count (a line such as `3 failed login attempts` printed by a green test is not a summary), and a log with no recognised summary, an
    unknown runner, or one that cannot be read returns None: the caller's word then stands (a documented residual), nothing is guessed."""
    try:
        fh = open(path, "rb")
    except OSError:
        return None
    with fh:
        while True:
            try:
                chunk = fh.readline(LINE_LIMIT)
            except OSError:
                return None
            if not chunk:
                return None
            if not chunk.endswith(b"\n") and len(chunk) >= LINE_LIMIT:
                continue  # an over-long line is no summary; the rest of it is skipped by the next readline, which count_log refuses where a count is declared
            for piece in ANSI.sub("", chunk.decode("utf-8", "replace")).replace("\r", "\n").split("\n"):
                text = piece.strip().strip("=").strip()
                if PYTEST_SUMMARY.match(text):
                    bad = [(n, w) for n, w in PYTEST_PART.findall(text) if w in PYTEST_FAIL_WORDS and int(n) > 0]
                    if bad:
                        return "pytest: %s %s" % bad[0]
                m = UNITTEST_STATUS.match(piece)
                if m and piece.startswith("FAILED"):
                    for part in m.group(1).split(","):
                        f = UNITTEST_FIELD.match(part)
                        if f and f.group(1) in UNITTEST_FAIL_KEYS and int(f.group(2)) > 0:
                            return "unittest: FAILED (%s=%s)" % (f.group(1), f.group(2))
                m = NODE_FAIL.match(piece)
                if m and int(m.group(1)) > 0:
                    return "node test: fail %s" % m.group(1)


def load_config(a):
    """The project's pipeline.json: --config PATH (tests and fixtures) or the main branch's committed copy."""
    path = getattr(a, "config", None)
    if path:
        try:
            cfg = read_state_json(path)
        except sdrlib.SdrExit as exc:
            raise sdrlib.Cannot("cannot read the config %s: %s" % (path, exc.message))
        if cfg is None:
            raise sdrlib.Cannot("cannot read the config %s: no such file" % path)
        if not isinstance(cfg, dict):
            raise sdrlib.Cannot("the config %s is not a JSON object" % path)
        return cfg
    return sdrlib.config(a.root)


def declared_spec(cfg):
    """None when the project declared nothing; the spec when it is usable; Cannot when the declaration is unusable."""
    if "gateExpect" not in cfg:
        return None
    probs = expect_problems(cfg["gateExpect"])
    if probs:
        raise sdrlib.Cannot("; ".join(probs))
    return cfg["gateExpect"]


def gate_of(cfg):
    g = cfg.get("gate")
    return g if isinstance(g, str) and g.strip() else None


def command_sha(gate):
    return hashlib.sha256(gate.encode("utf-8")).hexdigest()


def done(sub, text, code):
    print("gate-facts: %s %s" % (sub, text))
    return code


def need(a, *names):
    for n in names:
        if getattr(a, n.replace("-", "_"), None) in (None, ""):
            raise sdrlib.Cannot("%s: --%s is required" % (a.action, n))


# ---------------------------------------------------------------------------
# The record of main: <state>/main-gate.json
# ---------------------------------------------------------------------------

def state_of(a):
    return a.state_dir or sdrlib.store_dir(a.root)


def read_state_json(path):
    """The parsed JSON file at `path`; None when it is absent; exit 2 (SdrExit, naming the file) when it exists and is not a regular file (a directory, a FIFO, a
    device: it is opened O_NONBLOCK and judged on the open descriptor, so a FIFO never waits for a writer) or cannot be read or parsed. The kernel's read_json
    opens with a plain open, which waits forever on a FIFO."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0))
    except FileNotFoundError:
        return None
    except OSError as exc:
        if os.path.isdir(path):  # WINDOWS-PORT-ADDENDUM Revision 13: native Windows refuses to open a directory (EACCES): the fstat branch's refusal
            raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "%s is a directory, not a regular file: remove or move the directory (a person decides; nothing here deletes it)" % path)
        raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "%s exists and cannot be read: %s" % (path, exc))
    try:
        mode = os.fstat(fd).st_mode
        if not stat.S_ISREG(mode):
            raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "%s is %s, not a regular file: %s (a person decides; nothing here deletes it)"
                                 % (path, "a directory" if stat.S_ISDIR(mode) else "not a regular file (a FIFO, socket or device)",
                                    "remove or move the directory" if stat.S_ISDIR(mode) else "remove or move it"))
        with os.fdopen(fd, "r", encoding="utf-8") as fh:
            fd = None
            return json.load(fh)
    except (OSError, ValueError) as exc:
        raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "%s exists and cannot be read: %s" % (path, exc))
    finally:
        if fd is not None:
            os.close(fd)


def non_regular(path):
    """True when `path` exists and is not a regular file (a directory, a FIFO, a device). os.stat never opens it, so a FIFO does not wait. `rebaseline` and
    `main-record` never rename, replace or advise repairing such a thing with a fresh record: a person removes or moves it."""
    try:
        return not stat.S_ISREG(os.stat(path).st_mode)
    except OSError:
        return False


def quarantine(path):
    """Rename the unreadable record `path` to <path>.corrupt-<UTC timestamp> (a counter is added when that name exists: an evidence file is never overwritten),
    in the same directory, so the original bytes survive the repair. -> the new name. The caller holds the record's lock."""
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    n = 0
    while True:
        dst = "%s.corrupt-%s%s" % (path, stamp, "" if n == 0 else "-%d" % n)
        if not os.path.lexists(dst):
            os.rename(path, dst)
            sdrlib.fsync_dir(os.path.dirname(os.path.abspath(path)))
            return dst
        n += 1


def read_record(state):
    """None when there is no record; Cannot (exit 2, naming the file) when it exists and cannot be read or has the wrong shape."""
    path = os.path.join(state, RECORD_FILE)
    rec = read_state_json(path)
    if rec is None:
        return None
    ok = isinstance(rec, dict) and all(isinstance(rec.get(k), str) and rec.get(k) for k in ("main", "sha", "commandSha256"))
    for k in ("ran", "skipped", "xfail"):
        v = rec.get(k) if isinstance(rec, dict) else None
        ok = ok and (v is None or (isinstance(v, int) and not isinstance(v, bool) and v >= 0))
    if not ok:
        raise sdrlib.Cannot("%s exists but is not a main-gate record" % path)
    return rec


def main_tip(root):
    branch = sdrlib.main_branch(root)
    tip = sdrlib.gitq(root, "rev-parse", "--verify", "--quiet", "refs/heads/%s^{commit}" % branch)
    if not tip:
        raise sdrlib.Cannot("the main branch %s has no commit" % branch)
    return branch, tip


def cmd_counts(a):
    need(a, "log")
    cfg = load_config(a)
    spec = declared_spec(cfg)
    if spec is None:
        return done("counts", "unchecked undeclared", 0)
    try:
        ran, skipped, xfail = count_log(a.log, spec)
    except Bad as exc:
        return done("counts", "refused unreadable (%s)" % exc, 1)
    print("ran %d" % ran)
    print("skipped %d" % skipped)
    if xfail is not None:
        print("xfail %d" % xfail)
    return done("counts", "counted ran=%d skipped=%d" % (ran, skipped), 0)


def cmd_compare(a):
    need(a, "log")
    cfg = load_config(a)
    spec = declared_spec(cfg)
    if spec is None:
        return done("counts", "unchecked undeclared", 0)
    gate = gate_of(cfg)
    if gate is None:
        raise sdrlib.Cannot("compare: the config has no gate command to match a baseline against")
    rec = read_record(state_of(a))  # a record that cannot be read ends here with exit 2, never as `no-baseline`
    try:
        ran, skipped, xfail = count_log(a.log, spec)
    except Bad as exc:
        return done("counts", "refused unreadable (%s)" % exc, 1)
    if ran < 1:
        return done("counts", "refused no-test-ran", 1)
    if rec is None or rec["commandSha256"] != command_sha(gate) or rec["ran"] is None:
        print("ran %d skipped %d" % (ran, skipped))
        return done("counts", "unchecked no-baseline", 0)
    b_ran, b_skipped = rec["ran"], rec["skipped"] if rec["skipped"] is not None else 0
    print("ran %d skipped %d (baseline ran %d skipped %d)" % (ran, skipped, b_ran, b_skipped))
    if ran < b_ran:
        return done("counts", "refused tests-lost (ran %d < %d)" % (ran, b_ran), 1)
    if skipped > b_skipped:
        return done("counts", "refused skipped-rose (%d > %d)" % (skipped, b_skipped), 1)
    b_xfail = rec.get("xfail")
    if xfail is not None and b_xfail is not None and xfail > b_xfail:
        return done("counts", "refused xfail-rose (%d expected failures or unexpected passes > %d)" % (xfail, b_xfail), 1)
    return done("counts", "holds", 0)


def cmd_main_owed(a):
    cfg = load_config(a)
    gate = gate_of(cfg)
    if gate is None or cfg.get("confirmed") is not True:
        return done("main-owed", "owed no confirmed gate command", 1)
    rec = read_record(state_of(a))
    if rec is None:
        return done("main-owed", "owed no record", 1)
    branch, tip = main_tip(a.root)
    if rec["main"] != branch:
        return done("main-owed", "owed another main branch (record %s, now %s)" % (rec["main"], branch), 1)
    if rec["commandSha256"] != command_sha(gate):
        return done("main-owed", "owed command changed", 1)
    if rec["sha"] != tip:
        return done("main-owed", "owed older (record %s, main %s)" % (rec["sha"][:8], tip[:8]), 1)
    return done("main-owed", "proved %s" % tip[:8], 0)


def cmd_main_record(a):
    need(a, "sha", "log")
    if not SHA_ARG_RE.fullmatch(a.sha):
        return done("main-record", "refused not a commit sha: %r" % a.sha[:40], 1)
    cfg = sdrlib.config(a.root)  # the committed copy of the main branch: never the work tree's, never an argument
    branch, tip = main_tip(a.root)
    full = sdrlib.gitq(a.root, "rev-parse", "--verify", "--quiet", "%s^{commit}" % a.sha)
    if not full:
        return done("main-record", "refused %s is not a commit of this repository%s" % (a.sha[:12], sdrlib.repository_refusal(a.root)), 1)
    rc = sdrlib.git(a.root, "merge-base", "--is-ancestor", full, tip).rc
    if rc == 1:
        return done("main-record", "refused %s is not on %s" % (full[:8], branch), 1)
    if rc != 0:
        raise sdrlib.Cannot("git could not tell whether %s is on %s" % (full[:8], branch))
    gate = gate_of(cfg)
    if gate is None:
        return done("main-record", "refused the main branch's pipeline.json has no gate command", 1)
    failing = failing_summary(a.log)
    if failing:
        return done("main-record", "refused the log says tests failed (%s): a run that reports failing tests is never recorded as proved, whatever exit code the caller read" % failing, 1)
    ran = skipped = xfail = None
    spec = declared_spec(cfg)
    if spec is not None:
        try:
            ran, skipped, xfail = count_log(a.log, spec)
        except Bad as exc:
            return done("main-record", "refused unreadable (%s)" % exc, 1)
        if ran < 1:
            return done("main-record", "refused no-test-ran", 1)
    state = state_of(a)
    os.makedirs(state, exist_ok=True)
    # read, compare and write under ONE exclusive lock, the record re-read inside it: two writers (ran 10 and ran 8 over a record of 5) otherwise both read 5 and the
    # later write wins, which can lower the baseline. A lock that is not taken within the wait is exit 2, never a write without it.
    with sdrlib.lock(os.path.join(state, LOCK_FILE), sdrlib.lock_wait()):
        try:
            old = read_record(state)
        except sdrlib.SdrExit as e:  # an unreadable record is NOT "no record": replacing it would reset the guard that the baseline only goes up
            if non_regular(os.path.join(state, RECORD_FILE)):  # a directory or a FIFO is not something `rebaseline` repairs
                raise sdrlib.Cannot(e.message)
            raise sdrlib.Cannot("%s; main-record does not replace a record it cannot read (that would reset the baseline, which only goes up): "
                                "a person repairs it with `rebaseline` at a terminal" % e.message)
        if old is not None and old["commandSha256"] == command_sha(gate) and old["ran"] is not None and ran is not None:
            # the baseline of the same gate command only goes up here: lowering it is `rebaseline`'s, at a terminal
            why = None
            if ran < old["ran"]:
                why = "ran %d < the recorded %d" % (ran, old["ran"])
            elif skipped > (old["skipped"] or 0):
                why = "skipped %d > the recorded %d" % (skipped, old["skipped"] or 0)
            elif xfail is not None and old.get("xfail") is not None and xfail > old["xfail"]:
                why = "xfail %d > the recorded %d" % (xfail, old["xfail"])
            if why:
                return done("main-record", "refused lower counts for the same gate command (%s); only `rebaseline`, typed by a person at a terminal, may lower the baseline" % why, 1)
        sdrlib.write_json(os.path.join(state, RECORD_FILE),
                          {"main": branch, "sha": full, "commandSha256": command_sha(gate), "ran": ran, "skipped": skipped, "xfail": xfail})
    return done("main-record", "recorded %s" % full[:8], 0)


def cmd_rebaseline(a, stdin=None, stdout=None):
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    if not (stdin.isatty() and stdout.isatty()):
        print("refused: a terminal is required: lowering the baseline changes what every later gate is held to, and only a person at a terminal may do it")
        return done("rebaseline", "refused no terminal", 2)
    need(a, "log")
    cfg = sdrlib.config(a.root)
    spec = declared_spec(cfg)
    gate = gate_of(cfg)
    if spec is None or gate is None:
        return done("rebaseline", "refused gateExpect or the gate is not declared on the main branch", 1)
    unreadable = None
    try:
        rec = read_record(state_of(a))
    except sdrlib.SdrExit as e:  # the repair of a corrupt record: a person types the phrase and a fresh record is written, proving no commit
        if non_regular(os.path.join(state_of(a), RECORD_FILE)):  # a directory or a FIFO: nothing to rename and replace blindly; a person removes or moves it
            raise sdrlib.Cannot(e.message)
        rec, unreadable = None, e.message
        branch, _tip = main_tip(a.root)
    if unreadable is None and (rec is None or rec["commandSha256"] != command_sha(gate)):
        return done("rebaseline", "refused no record of main for this gate command", 1)
    try:
        ran, skipped, xfail = count_log(a.log, spec)
    except Bad as exc:
        return done("rebaseline", "refused unreadable (%s)" % exc, 1)
    if ran < 1:
        return done("rebaseline", "refused no-test-ran", 1)
    if unreadable is not None:
        print("stored baseline: unreadable (%s); the unreadable file is kept beside it as main-gate.json.corrupt-<UTC time> and a fresh record is written, "
              "which proves no commit: main-owed stays `owed` until the next main-record" % unreadable)
    else:
        print("stored baseline: ran %s skipped %s" % (rec["ran"], rec["skipped"]))
    print("this log:        ran %d skipped %d" % (ran, skipped))
    want = "lower the baseline to ran %d skipped %d" % (ran, skipped)
    print("Type exactly: %s" % want)
    print("> ", end="")
    stdout.flush()
    if stdin.readline().strip() != want:
        print("")
        return done("rebaseline", "refused what was typed is not the phrase; nothing changed", 2)
    state = state_of(a)
    os.makedirs(state, exist_ok=True)
    path = os.path.join(state, RECORD_FILE)
    with sdrlib.lock(os.path.join(state, LOCK_FILE), sdrlib.lock_wait()):  # the record is read again inside the lock: main-record may have written since it was shown
        try:
            rec = read_record(state)
        except sdrlib.SdrExit as e:
            if non_regular(path):
                raise sdrlib.Cannot(e.message)
            kept = quarantine(path)
            print("the unreadable record was kept as %s" % kept)
            _b, _t = main_tip(a.root)
            rec = {"main": _b, "sha": "0" * 40, "commandSha256": command_sha(gate), "ran": None, "skipped": None, "xfail": None}
        else:
            if rec is None or rec["commandSha256"] != command_sha(gate):
                return done("rebaseline", "refused the record of main changed while you were typing; nothing changed", 1)
        rec["ran"], rec["skipped"], rec["xfail"] = ran, skipped, xfail
        sdrlib.write_json(path, rec)
    return done("rebaseline", "rebaselined ran=%d skipped=%d" % (ran, skipped), 0)


# ---------------------------------------------------------------------------
# The gate-speed verdict, and the roadmap texts for `order-first`
# ---------------------------------------------------------------------------

NUMBER = re.compile(r"-?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,4})?")  # fullmatch only; ASCII: float() also takes `1_0` (10), spaces and non-ASCII digits


def number(text, what, positive=False):
    if not isinstance(text, str) or NUMBER.fullmatch(text) is None:
        raise sdrlib.Cannot("%s must be a finite number %s, written with digits only (no `_`, no spaces, no nan or inf), not %r" % (what, "above 0" if positive else "of 0 or more", text))
    try:
        x = float(text)
    except ValueError:
        raise sdrlib.Cannot("%s must be a number, not %r" % (what, text))
    if not math.isfinite(x) or x < 0 or (positive and x == 0):
        raise sdrlib.Cannot("%s must be a finite number %s, not %r" % (what, "above 0" if positive else "of 0 or more", text))
    return x


def speed_texts(name, t):
    q = "which form fits this suite (parallel workers, dropping redundant tests, test selection, shared fixtures): the project's choice, not the roadmap's"
    entry = "\n".join([
        "### %s" % name,
        "",
        "- **objective** — Bring the full gate under %g s without removing, skipping or weakening any test" % t,
        "- **scope-units covered** — none: this changes how the suite runs, it is not a scope unit of the source document",
        "- **depends on** — none",
        "- **size** — Medium",
        "- **task estimate** — 4",
        "- **implicit dimensions present** — none",
        "- **external contract consumed** — none",
        "- **open questions** — %s - status: open" % q,
        "- **needs pre-written context.md** — yes",
        "- **risk tier** — B - raised: it changes how every test runs",
    ])
    return entry, "- %s: %s - status: open" % (name, q)


ROADMAP_NAME = re.compile(r"ROADMAP\.md|ROADMAP-[A-Za-z0-9][A-Za-z0-9._-]*\.md")


def under(base, path):
    """True when `path` is strictly inside `base` (both already resolved with realpath)."""
    try:
        return path != base and os.path.commonpath([base, path]) == base
    except ValueError:
        return False


def checked_copy(a):
    """-> (the copy directory as realpath, the roadmap file inside it, an open descriptor of that directory the caller closes). Every refusal is raised
    BEFORE anything is written. The descriptor is opened with O_NOFOLLOW and must be the very directory the checks looked at (device and inode): every
    read, temporary file, rename and removal that follows goes through it, so a directory swapped for a symlink afterwards is not written into.
    The copy must be a directory strictly inside the system temp directory or --state-dir, not a symlink, holding no file git tracks;
    --roadmap-file is a plain file name (no separator, no `..`, not absolute) of a regular file that is not a symlink."""
    raw = os.path.abspath(a.roadmap_copy)
    if sdrlib.is_link(raw):
        raise sdrlib.Cannot("--roadmap-copy %s is a symlink: pass the directory itself" % a.roadmap_copy)
    if not os.path.isdir(raw):
        raise sdrlib.Cannot("--roadmap-copy %s is not a directory" % a.roadmap_copy)
    d = os.path.realpath(raw)
    st0 = os.lstat(d)
    bases = [os.path.realpath(tempfile.gettempdir())] + ([os.path.realpath(a.state_dir)] if a.state_dir else [])
    if not any(under(b, d) for b in bases):
        raise sdrlib.Cannot("--roadmap-copy %s is not a fresh copy: it must be a directory made inside the system temp directory%s, never the project's own docs/" %
                            (a.roadmap_copy, " or --state-dir" if a.state_dir else ""))
    tracked = sdrlib.git(d, "ls-files", "--", ".")
    if tracked.rc == 0 and tracked.text:
        raise sdrlib.Cannot("--roadmap-copy %s holds a file git tracks: pass a COPY of docs/, never the project's own" % a.roadmap_copy)
    chosen = a.roadmap_file
    if chosen:
        if os.path.isabs(chosen) or os.sep in chosen or (os.altsep and os.altsep in chosen) or chosen in (".", "..") or not ROADMAP_NAME.fullmatch(chosen) \
                or chosen == "ROADMAP-INDEX.md":
            raise sdrlib.Cannot("--roadmap-file must be the plain name of a roadmap in the copy (ROADMAP.md or ROADMAP-<name>.md), not %r" % chosen[:80])
    else:
        found = [n for n in sorted(os.listdir(d)) if ROADMAP_NAME.fullmatch(n) and n != "ROADMAP-INDEX.md"]
        if len(found) != 1:
            raise sdrlib.Cannot("--roadmap-copy %s holds %d roadmaps (%s): name one with --roadmap-file" % (a.roadmap_copy, len(found), ", ".join(found) or "none"))
        chosen = found[0]
    path = os.path.join(d, chosen)
    if sdrlib.is_link(path):
        raise sdrlib.Cannot("--roadmap-file %s is a symlink" % chosen)
    if not os.path.isfile(path):
        raise sdrlib.Cannot("--roadmap-file %s is not a file of the copy" % chosen)
    if os.path.dirname(os.path.realpath(path)) != d:
        raise sdrlib.Cannot("--roadmap-file %s does not resolve inside the copy" % chosen)
    plain_problem(path, chosen)
    tp = txt_path(path)
    if os.path.lexists(tp):
        plain_problem(tp, os.path.basename(tp))
    return d, path, open_dir(d, st0)


def open_dir(d, ident):
    """A descriptor of directory `d` opened without following a symlink and examined on the descriptor: it must be the directory with the
    device and inode `ident` (an lstat taken before the checks). A directory swapped in since is refused, never written into. Native Windows, where a
    directory cannot be opened: the held directory of WinDir (memo 2.8)."""
    if sdrlib.WINDOWS:
        return WinDir(d, ident)
    try:
        fd = os.open(d, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0))
    except OSError as exc:
        raise sdrlib.Cannot("--roadmap-copy cannot be opened as a directory without following a link: %s" % exc)
    st = os.fstat(fd)
    if not stat.S_ISDIR(st.st_mode) or (st.st_dev, st.st_ino) != (ident.st_dev, ident.st_ino):
        os.close(fd)
        raise sdrlib.Cannot("--roadmap-copy was replaced while it was being checked: pass a fresh copy")
    return fd


def same_dir(d, dfd):
    """True while the path `d` still names the directory the descriptor `dfd` holds (not a symlink, not another directory)."""
    if sdrlib.WINDOWS:
        return dfd.names(d)
    try:
        now, held = os.lstat(d), os.fstat(dfd)
    except OSError:
        return False
    return stat.S_ISDIR(now.st_mode) and (now.st_dev, now.st_ino) == (held.st_dev, held.st_ino)


def plain_problem(path, label):
    """Refuse (Cannot) unless `path` is a regular file with ONE name: a symlink, a device or a hard link (`ln` to a file outside the copy:
    writing through it would change that file) is not a file of the copy. Uses lstat: nothing is followed."""
    try:
        st = os.lstat(path)
    except OSError as exc:
        raise sdrlib.Cannot("%s cannot be examined: %s" % (label, exc))
    if not stat.S_ISREG(st.st_mode):
        raise sdrlib.Cannot("%s is a symlink or not a regular file" % label)
    if st.st_nlink > 1:
        raise sdrlib.Cannot("%s is a hard link (%d names): a file with another name may be outside the copy" % (label, st.st_nlink))


def read_plain(dfd, path):
    """The bytes of the regular file with one name that `path` names INSIDE the directory descriptor `dfd`, opened without following a symlink
    (O_NOFOLLOW) or waiting for a writer (O_NONBLOCK: a FIFO is refused, not waited on) and examined on the descriptor it opened (fstat), so a file
    swapped in after a check cannot be read through. None when there is no such file."""
    if sdrlib.WINDOWS:
        return _win_read_plain(dfd, path)
    try:
        fd = os.open(os.path.basename(path), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0), dir_fd=dfd)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise sdrlib.Cannot("%s cannot be opened without following a link: %s" % (os.path.basename(path), exc))
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink > 1:
            raise sdrlib.Cannot("%s is not a regular file with one name" % os.path.basename(path))
        with os.fdopen(fd, "rb", closefd=False) as fh:
            return fh.read()
    finally:
        os.close(fd)


SEAM = []  # a selftest puts one function here: it is called with the step's name between a check and the write that follows it


def seam(step, path):
    for fn in list(SEAM):
        fn(step, path)


def write_plain(dfd, path, data):
    """Write `data` as the whole of `path` (its name inside the directory descriptor `dfd`) through a temporary file made in that directory with
    O_EXCL and O_NOFOLLOW, then os.replace: the NAME is replaced, never the file it may point at, so a symlink or a hard link put there since the check
    is dropped, not written through (an open(path, "w") follows both). Every step goes through `dfd`, so the directory itself swapped for a link
    is not written into either. The file keeps the permission bits of the one it replaces (a new one is 0644). A temporary file is removed on any error.
    Native Windows: _win_write_plain (no directory descriptor, no permission bits to keep)."""
    if sdrlib.WINDOWS:
        return _win_write_plain(dfd, path, data)
    name = os.path.basename(path)
    try:
        st = os.stat(name, dir_fd=dfd, follow_symlinks=False)
        mode = stat.S_IMODE(st.st_mode) if stat.S_ISREG(st.st_mode) else 0o644
    except OSError:
        mode = 0o644
    tmp = fd = None
    for _ in range(100):
        cand = ".gate-facts-%s" % secrets.token_hex(8)
        try:
            fd = os.open(cand, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600, dir_fd=dfd)
            tmp = cand
            break
        except FileExistsError:
            continue
    if tmp is None:
        raise sdrlib.Cannot("cannot make a temporary file next to %s" % name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fchmod(fh.fileno(), mode)
        os.replace(tmp, name, src_dir_fd=dfd, dst_dir_fd=dfd)
    except BaseException:
        try:
            os.unlink(tmp, dir_fd=dfd)
        except OSError:
            pass
        raise


def snapshot(dfd, path):
    return read_plain(dfd, path)


def restore(dfd, path, data):
    if sdrlib.WINDOWS:
        return _win_restore(dfd, path, data)
    if data is None:
        try:
            os.unlink(os.path.basename(path), dir_fd=dfd)
        except FileNotFoundError:
            pass
    else:
        write_plain(dfd, path, data)


class WinDir(object):
    """The roadmap copy on native Windows (memo 2.8), where a directory cannot be opened and there is no `dir_fd`: held by its path and the device and
    inode the checks saw. Every read, write, replace and removal first checks that the path still names that directory and is not a link (a symbolic
    link or a junction), and the files in it are opened with sdrlib.open_no_link. Declared limits, both races the POSIX descriptor does not have: a
    link put at the directory's name between that check and the step that follows lets the step go through it; and a directory moved away and
    replaced by a link after a file in it was written keeps that write, because the restore checks the path, finds the link and refuses (it is never
    written through), so the moved directory is not taken back (the speed command's ROADMAP.md, written before its build-order .txt: on native
    Windows the selftest requires that file to be either as it was or the whole new text, never a part)."""

    def __init__(self, path, ident):
        self.path = path
        self.ident = (ident.st_dev, ident.st_ino)
        if not self.names(path):
            raise sdrlib.Cannot("--roadmap-copy was replaced while it was being checked: pass a fresh copy")

    def names(self, d):
        """True while `d` names this very directory: a directory, not a link, with the device and inode the checks saw."""
        try:
            now = os.lstat(d)
        except OSError:
            return False
        return stat.S_ISDIR(now.st_mode) and not sdrlib.is_link(now) and (now.st_dev, now.st_ino) == self.ident

    def join(self, path):
        """The path of the file named like `path` inside the held directory, after the check that it is still the one the checks looked at."""
        if not self.names(self.path):
            raise sdrlib.Cannot("--roadmap-copy was replaced by another directory or a link: the copy is not written through it")
        return os.path.join(self.path, os.path.basename(path))


def _win_read_plain(held, path):
    """read_plain on native Windows: the same answers, through WinDir and sdrlib.open_no_link (no FIFO exists there to wait on)."""
    name = os.path.basename(path)
    try:
        fd = sdrlib.open_no_link(held.join(path), os.O_RDONLY)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise sdrlib.Cannot("%s cannot be opened without following a link: %s" % (name, exc))
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink > 1:
            raise sdrlib.Cannot("%s is not a regular file with one name" % name)
        with os.fdopen(fd, "rb", closefd=False) as fh:
            return fh.read()
    finally:
        os.close(fd)


def _win_write_plain(held, path, data):
    """write_plain on native Windows: a temporary file made in the held directory (an unused name, opened with O_EXCL through sdrlib.open_no_link), then
    the directory's identity checked again and os.replace, retried while another program holds the target open for sdrlib.REPLACE_RETRY_S (then exit 2,
    the copy as it was). No permission bits are copied: there chmod sets only the read-only bit (memo 2.8). A temporary file is removed on any error."""
    name = os.path.basename(path)
    tmp = fd = None
    for _ in range(100):
        cand = held.join(".gate-facts-%s" % secrets.token_hex(8))
        if os.path.lexists(cand):  # a name taken (a link included) is skipped, never opened
            continue
        try:
            fd = sdrlib.open_no_link(cand, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            tmp = cand
            break
        except FileExistsError:
            continue
        except OSError as exc:
            raise sdrlib.Cannot("cannot make a temporary file next to %s: %s" % (name, exc))
    if tmp is None:
        raise sdrlib.Cannot("cannot make a temporary file next to %s" % name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
        _win_replace_retried(tmp, held.join(path))  # the directory's identity is checked by join, just before the replace
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _win_replace_retried(tmp, dst):
    """os.replace on native Windows, retried while another program holds `dst` open (PermissionError) for sdrlib.REPLACE_RETRY_S in steps of
    sdrlib.REPLACE_STEP_S (open point P5); then exit 2 naming the file. The temporary is removed by the caller."""
    deadline = sdrlib.mono() + sdrlib.REPLACE_RETRY_S
    while True:
        try:
            os.replace(tmp, dst)
            return
        except PermissionError:
            if sdrlib.mono() >= deadline:
                raise sdrlib.Cannot("%s could not be replaced: another program holds it open (retried for %s s); the copy is left as it was"
                                    % (os.path.basename(dst), sdrlib.REPLACE_RETRY_S))
        time.sleep(sdrlib.REPLACE_STEP_S)


def _win_restore(held, path, data):
    """restore on native Windows: the name removed (a missing one is no error) or written again, through WinDir."""
    if data is not None:
        return _win_write_plain(held, path, data)
    try:
        os.unlink(held.join(path))
    except FileNotFoundError:
        pass


def txt_path(path):
    base = os.path.basename(path)
    return os.path.join(os.path.dirname(path), "roadmap.txt" if base == "ROADMAP.md" else "roadmap-%s.txt" % base[len("ROADMAP-"):-3])


def insert_texts(dfd, path, entry, bullet, name):
    """Insert the three texts into the roadmap COPY `path`: the entry before the first feature, the bullet in `## Open Questions`, the
    name first in the build-order file."""
    raw = read_plain(dfd, path)
    if raw is None:
        raise sdrlib.Cannot("%s is gone" % os.path.basename(path))
    lines = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n").split("\n")  # what text mode used to do
    if any(re.fullmatch(r"###\s+`?%s`?\s*" % re.escape(name), ln) for ln in lines):
        raise Bad("name-taken")
    tp = txt_path(path)
    old = ""
    raw_txt = read_plain(dfd, tp)
    if raw_txt is not None:
        old = raw_txt.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
        if name in [x.strip() for x in old.splitlines()]:
            raise Bad("name-taken")
    fence, at = False, None
    for i, ln in enumerate(lines):
        if ln.lstrip().startswith("```"):
            fence = not fence
        elif not fence and re.match(r"###\s", ln):
            at = i
            break
    if at is None:
        lines += ["", entry]
    else:
        lines[at:at] = entry.split("\n") + [""]
    start = next((i for i, ln in enumerate(lines) if re.fullmatch(r"## Open Questions\s*", ln, re.I)), None)
    if start is None:
        lines += ["", "## Open Questions", "", bullet]
    else:
        end = next((i for i in range(start + 1, len(lines)) if re.match(r"#{1,6}\s", lines[i])), len(lines))
        body = [ln.strip().lower() for ln in lines[start + 1:end] if ln.strip()]
        if not body or body in (["none."], ["none"], ["-"], ["—"]):
            lines[start + 1:end] = ["", bullet, ""]
        else:
            last = max(i for i in range(start + 1, end) if lines[i].strip())
            lines.insert(last + 1, bullet)
    seam("before-write", path)
    write_plain(dfd, path, "\n".join(lines).encode("utf-8"))
    seam("between-writes", tp)
    write_plain(dfd, tp, (name + "\n" + old).encode("utf-8"))


def dry_check(d, path):
    """check-roadmap.py on the copy. -> (passed, the `<n> failed` figure, its output)"""
    p = subprocess.run([sys.executable, os.path.join(HERE, "check-roadmap.py"), path, "--root", d], stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    out = p.stdout.decode("utf-8", "replace")
    m = re.search(r"(\d+) failed", out)
    return p.returncode == 0 and bool(m) and m.group(1) == "0", (m.group(1) if m else "?"), out


def cmd_speed(a):
    need(a, "seconds", "source")
    s = number(a.seconds, "--seconds")
    if a.source not in SOURCES:
        raise sdrlib.Cannot("--source must be one of %s" % ", ".join(SOURCES))
    name = a.name or DEFAULT_SPEED_NAME
    if not NAME_RE.fullmatch(name):
        raise sdrlib.Cannot("--name must be a lowercase slug such as gate-speed, not %r" % name)
    src = "measured" if a.source == "measured" else "stated, UNMEASURED"
    if a.source == "measured":
        if a.noisy_runs is None or re.fullmatch(r"[0-9]{1,9}", a.noisy_runs) is None:
            raise sdrlib.Cannot("--noisy-runs is required with --source measured: the whole number `noisyRuns` of bench-gate.py --json (0 when no run was noisy), "
                                "digits only, not %r" % (a.noisy_runs,))
        if int(a.noisy_runs) > 0:  # a time measured while the machine was loaded is not the gate's own time: it never reaches a verdict
            print("gate speed: refused (%g s measured, but %s run(s) were noisy: the load was above the CPU count or was not a finite number; measure again when the machine is quieter, "
                  "or give the owner's own figure with --source stated)" % (s, a.noisy_runs))
            return done("speed", "refused noisy measurement", 1)
    if a.threshold_s is None:
        print("gate speed: no-threshold (%g s %s; the owner has not said how long one feature's gate may take)" % (s, src))
        return done("speed", "no-threshold", 0)
    t = number(a.threshold_s, "--threshold-s", positive=True)
    if s <= t:
        print("gate speed: ok (%g s %s against %g s)" % (s, src, t))
        return done("speed", "ok", 0)
    print("gate speed: order-first (%g s %s against %g s)" % (s, src, t))
    entry, bullet = speed_texts(name, t)
    print("--- roadmap entry (goes before the first feature) ---")
    print(entry)
    print("--- open questions roll-up bullet ---")
    print(bullet)
    print("--- first line of the build-order .txt ---")
    print(name)
    if a.roadmap_copy:
        d, path, dfd = checked_copy(a)
        try:
            tp = txt_path(path)
            before = (snapshot(dfd, path), snapshot(dfd, tp))
            kept = False
            try:
                try:
                    insert_texts(dfd, path, entry, bullet, name)
                except Bad as exc:
                    return done("speed", "refused %s: the roadmap already has an entry called %s" % (exc, name), 1)
                if not same_dir(d, dfd):
                    raise sdrlib.Cannot("--roadmap-copy %s was replaced by another directory or a link while the entry was written: the copy is left as it was" % a.roadmap_copy)
                ok, failed, out = dry_check(d, path)
                print("dry-check: check-roadmap.py on the copy: %s failed" % failed)
                if not ok:
                    print(out.rstrip()[-1500:])
                    return done("speed", "refused dry-check (check-roadmap.py: %s failed; the copy is left as it was)" % failed, 1)
                kept = True
            finally:
                if not kept:  # any refusal or error leaves the copy exactly as it was
                    restore(dfd, path, before[0])
                    restore(dfd, tp, before[1])
        finally:
            if not sdrlib.WINDOWS:  # memo 2.8: on native Windows the copy is held by its identity (WinDir), there is no descriptor to close
                os.close(dfd)
    return done("speed", "order-first", 0)


COMMANDS = {"counts": cmd_counts, "compare": cmd_compare, "main-owed": cmd_main_owed, "main-record": cmd_main_record,
            "rebaseline": cmd_rebaseline, "speed": cmd_speed}


def build_parser():
    ap = Parser(prog=NAME, description=__doc__.splitlines()[0], epilog="\n".join(__doc__.splitlines()[2:]),
                formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--selftest", action="store_true")
    sub = ap.add_subparsers(dest="action", parser_class=Parser)

    def add(name, *flags):
        p = sub.add_parser(name)
        for f, kw in flags:
            p.add_argument(f, **kw)
        return p

    root = ("--root", {"default": ".", "help": "the project root (a git repository)"})
    log = ("--log", {"help": "the gate's output, saved to a file"})
    config = ("--config", {"help": "read this pipeline.json instead of the main branch's committed copy (tests and fixtures)"})
    state = ("--state-dir", {"help": "keep the record here instead of <git common dir>/sdr"})
    add("counts", root, log, config)
    add("compare", root, log, config, state)
    add("main-owed", root, config, state)
    add("main-record", root, ("--sha", {"help": "the main-branch commit the gate ran on"}), log, state)
    add("rebaseline", root, log, state)
    add("speed", ("--seconds", {"help": "bench-gate.py --json's serialMedianS, or the figure the owner typed"}),
        ("--source", {"help": "measured or stated (a stated figure is UNMEASURED)"}),
        ("--noisy-runs", {"help": "with --source measured: bench-gate.py --json's noisyRuns (a number above 0 is refused: the measurement was taken on a loaded machine)"}),
        ("--threshold-s", {"help": "how long the owner lets one feature's gate take (no default)"}),
        ("--name", {"help": "the roadmap entry's name (default %s)" % DEFAULT_SPEED_NAME}),
        ("--roadmap-copy", {"help": "a COPY of the project's docs/, a directory made inside the system temp directory (or --state-dir): the three texts are inserted there and check-roadmap.py is run on it"}),
        ("--roadmap-file", {"help": "which ROADMAP-*.md of the copy, when it holds several: a plain file name, no path"}),
        ("--state-dir", {"help": "a second place a --roadmap-copy may be made in, besides the system temp directory"}))
    return ap


def main(argv=None):
    a = build_parser().parse_args(argv)
    if a.selftest:
        with sdrlib.git_isolation():  # the selftest's repositories are its own, whatever the caller's GIT_* and TMPDIR are
            return selftest()
    if a.action is None:
        raise sdrlib.Cannot("give one of %s" % ", ".join(SUBCOMMANDS))
    try:
        return COMMANDS[a.action](a)
    except sdrlib.SdrExit as exc:
        sys.stderr.write("%s\n" % exc.message)
        return done("counts" if a.action == "compare" else a.action, "could not decide: %s" % exc.message, exc.code)


# ---------------------------------------------------------------------------
# Self-test
# ---------------------------------------------------------------------------

MADE = []  # every directory this selftest makes with mkdtemp, recorded on the line after it; none may be left at its end (never a glob of the temporary folder)


class Tally(object):
    def __init__(self):
        self.ok = self.failed = self.skipped = self.killed = 0

    def case(self, name, cond, detail=""):
        if said_not_run(name):  # addendum B.1a item 2: a case that said NOT RUN prints no ok line
            if cond:
                return
            detail = NOT_RUN_FAILED
        if cond:
            self.ok += 1
            print("  ok   " + name)
        else:
            self.failed += 1
            print("  FAIL %s%s" % (name, "  [%s]" % detail if detail else ""))

    def plant(self, pid, killed, detail=""):
        if said_not_run("plant held: %s" % pid):  # addendum B.1a item 2: the name a plant's NOT RUN line carries
            if killed:
                return
            detail = NOT_RUN_FAILED
        if killed:
            self.killed += 1
            print("  ok   plant held: %s" % pid)
        else:
            self.failed += 1
            print("  FAIL plant %s did not hold%s" % (pid, "  [%s]" % detail if detail else ""))

    def finish(self):
        print("\n%d failed, %d not executed" % (self.failed, self.skipped))
        sdrlib.summary(NAME, "selftest %d cases ok, %d planted-defect assertions held (scenario assertions, not source mutations)%s" % (self.ok, self.killed, sdrlib.not_run_suffix()))
        return 1 if self.failed else (2 if self.skipped else 0)


NOT_RUN_FAILED = "a case that said NOT RUN went on and failed"


def said_not_run(name):
    """True when `name` is a case of sdrlib.NOT_RUN: this process's list, the one every in-process load of a sibling shares (addendum B.1a item 4)."""
    return any(case == name for _facility, case in sdrlib.NOT_RUN)

TALLY_RULE_TWO = ("Tally: a name that said NOT RUN gets no ok line and no count, and a False verdict on it prints its FAIL form "
                  "(addendum B.1a item 2)")


def tally_rule_two():
    """(name, holds, detail): a probe Tally with one case name and one plant label put into sdrlib.NOT_RUN (taken out again after): a True
    verdict prints nothing and counts nothing; a False one prints `  FAIL <name>  [a case that said NOT RUN went on and failed]` and
    `  FAIL plant <pid> did not hold  [...]`, counted failed. Every OS: the pairs are put in by hand, never by posix_only."""
    import contextlib as _cl
    import io as _io
    probe, pairs = Tally(), [("fifo", "a probe case that said NOT RUN"), ("fifo", "plant held: P-PROBE")]
    sdrlib.NOT_RUN.extend(pairs)
    buf = _io.StringIO()
    try:
        with _cl.redirect_stdout(buf):
            probe.case("a probe case that said NOT RUN", True)
            probe.plant("P-PROBE", True)
            probe.case("a probe case that said NOT RUN", False)
            probe.plant("P-PROBE", False)
    finally:
        for pair in pairs:
            sdrlib.NOT_RUN.remove(pair)
    want = ["  FAIL a probe case that said NOT RUN  [a case that said NOT RUN went on and failed]",
            "  FAIL plant P-PROBE did not hold  [a case that said NOT RUN went on and failed]"]
    got = buf.getvalue().splitlines()
    return TALLY_RULE_TWO, got == want and probe.ok == 0 and probe.killed == 0 and probe.failed == 2, "%r ok=%d killed=%d failed=%d" % (got, probe.ok, probe.killed, probe.failed)


def not_run(facility, names):
    """True on native Windows after one sdrlib.posix_only(facility, name) for every name (a list, so each says it); POSIX: False."""
    return any([sdrlib.posix_only(facility, name) for name in names])


def symlink_privilege_missing(names):
    """addendum D.4: a symbolic-link case is machine-dependent. A symbolic link is attempted first, in a scratch directory of its own; only on
    WinError 1314 (native Windows without the symlink privilege) every name says NOT RUN and this is True."""
    probe = tempfile.mkdtemp(prefix="gate-facts-symlink-probe-")
    MADE.append(probe)
    try:
        os.symlink(os.path.join(probe, "target"), os.path.join(probe, "link"))
        return False
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            return not_run("symlink privilege", names)
        raise
    finally:
        sdrlib.remove_tree(probe, NAME)


def run(argv, timeout=180, env=None):
    """Run this script. -> (exit code, stdout, stderr)"""
    p = subprocess.run([sys.executable, os.path.abspath(__file__)] + list(argv), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, timeout=timeout, env=env)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def last(out):
    lines = [ln for ln in out.splitlines() if ln.strip()]
    return lines[-1] if lines else ""


def peak_run(argv):
    """Run this script and return (exit code, stdout, the child's peak resident KiB, read by the parent with wait4)."""
    p = subprocess.Popen([sys.executable, os.path.abspath(__file__)] + list(argv), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE)
    out = p.stdout.read()
    p.stderr.read()
    _pid, status, ru = os.wait4(p.pid, 0)
    rc = os.WEXITSTATUS(status) if os.WIFEXITED(status) else 128 + os.WTERMSIG(status)
    return rc, out.decode("utf-8", "replace"), ru.ru_maxrss


def pty_run(argv, typed=None, limit_s=120):
    """Run this script on a real pseudo-terminal, as a person would. -> (exit code, output)."""
    import pty
    import select
    pid, fd = pty.fork()
    if pid == 0:
        try:
            os.execve(sys.executable, [sys.executable, os.path.abspath(__file__)] + list(argv), dict(os.environ))
        finally:
            os._exit(127)
    out, sent = b"", False
    end = sdrlib.mono() + limit_s
    while True:
        left = end - sdrlib.mono()
        if left <= 0:
            os.kill(pid, 9)
            break
        ready, _w, _x = select.select([fd], [], [], min(left, 1.0))
        if not ready:
            continue
        try:
            data = os.read(fd, 65536)
        except OSError:
            break
        if not data:
            break
        out += data
        if typed is not None and not sent and b"Type exactly" in out and out.rstrip().endswith(b">"):
            os.write(fd, typed.encode("utf-8") + b"\n")
            sent = True
    _p, status = os.waitpid(pid, 0)
    os.close(fd)
    return (os.WEXITSTATUS(status) if os.WIFEXITED(status) else 128 + os.WTERMSIG(status)), out.decode("utf-8", "replace")


def git_ok(repo, *args):
    return sdrlib.git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args)


def write_cfg(repo, cfg):
    with open(os.path.join(repo, "docs", "process", "pipeline.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(cfg, fh)


def commit_all(repo, msg):
    git_ok(repo, "add", "-A")
    git_ok(repo, "commit", "-q", "--allow-empty", "-m", msg)
    return sdrlib.gitq(repo, "rev-parse", "HEAD")


def make_repo(tmp, name, cfg):
    """A throwaway repository on `main` with docs/process/pipeline.json committed. -> its path"""
    repo = os.path.join(tmp, name)
    os.makedirs(os.path.join(repo, "docs", "process"))
    git_ok(repo, "init", "-q", "-b", "main")
    write_cfg(repo, cfg)
    commit_all(repo, "config")
    return repo


def write_cfgfile(tmp, name, cfg):
    p = os.path.join(tmp, name)
    with open(p, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(cfg if isinstance(cfg, str) else json.dumps(cfg))
    return p


def write_state(tmp, name, rec, raw=None):
    d = os.path.join(tmp, name)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, RECORD_FILE), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(raw if raw is not None else json.dumps(rec))
    return d


def half_tty_run(argv, tty_in, tty_out, limit_s=30):
    """Run rebaseline with only ONE of stdin and stdout on a pseudo-terminal. -> (exit code or None when it hung, its output)."""
    import pty
    master, slave = pty.openpty()
    try:
        p = subprocess.Popen([sys.executable, os.path.abspath(__file__)] + list(argv), stdin=slave if tty_in else subprocess.PIPE,
                             stdout=slave if tty_out else subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            if tty_out:
                import select
                out = b""
                end = sdrlib.mono() + limit_s
                while p.poll() is None and sdrlib.mono() < end:
                    if select.select([master], [], [], 0.5)[0]:
                        try:
                            out += os.read(master, 65536)
                        except OSError:
                            break
                rc = p.poll()
            else:
                out = p.communicate(timeout=limit_s)[0]
                rc = p.returncode
        except subprocess.TimeoutExpired:
            rc, out = None, b""
        if p.poll() is None:
            p.kill()
            p.wait()
            rc = None
        return rc, out.decode("utf-8", "replace")
    finally:
        os.close(master)
        os.close(slave)


def digest_of(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()



def _selftest_f2(t, fx, tmp, L, cfg_ut, GATE, base):
    """Cases added by the fixes of the second refuter pass (H-F2). Sentinel files stand in for every file an attack could reach."""
    def wr(name, text):
        pth = os.path.join(tmp, name)
        with open(pth, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        return pth

    # ---- RF7: expected failures are their own counter; the unittest summary is the LAST one at column 0
    cpy = write_cfgfile(tmp, "pyx.json", {"gateExpect": {"format": "pytest"}})
    pyx = wr("pytest-xfail.txt", "test_a.py ...xxxXX                                                      [100%]\n\n"
             "================ 3 passed, 3 xfailed, 2 xpassed in 0.05s ================\n")
    rc, out, _ = run(["counts", "--log", pyx, "--config", cpy])
    t.case("counts: pytest `3 xfailed, 2 xpassed` is its own counter (ran 8, skipped 0, xfail 5)",
           rc == 0 and out.splitlines()[:3] == ["ran 8", "skipped 0", "xfail 5"], out)
    sd0 = write_state(tmp, "sd-xf0", {"main": "main", "sha": "0" * 40, "commandSha256": command_sha("py"), "ran": 8, "skipped": 0, "xfail": 0})
    cpyg = write_cfgfile(tmp, "pyxg.json", {"confirmed": True, "gate": "py", "gateExpect": {"format": "pytest"}})
    rc, out, _ = run(["compare", "--root", ".", "--config", cpyg, "--state-dir", sd0, "--log", pyx])
    t.plant("H-F2-RF7a", rc == 1 and "refused xfail-rose (5" in last(out), out)
    rc, out, _ = run(["compare", "--root", ".", "--config", cpyg, "--state-dir", write_state(tmp, "sd-xf5", {"main": "main", "sha": "0" * 40,
                      "commandSha256": command_sha("py"), "ran": 8, "skipped": 0, "xfail": 5}), "--log", pyx])
    t.case("compare: the same xfail count as the baseline holds", rc == 0 and last(out) == "gate-facts: counts holds", out)
    rc, out, _ = run(["compare", "--root", ".", "--config", cpyg, "--state-dir", write_state(tmp, "sd-xfold", {"main": "main", "sha": "0" * 40,
                      "commandSha256": command_sha("py"), "ran": 8, "skipped": 0}), "--log", pyx])
    t.case("compare: a record from before the counter (no xfail) is not held to it, exit 0", rc == 0 and last(out) == "gate-facts: counts holds", out)
    rc, out, _ = run(["counts", "--log", L("unittest-xfail.txt"), "--config", cfg_ut])
    t.case("counts: the real unittest log `FAILED (skipped=1, expected failures=2, unexpected successes=1)` is ran 6, skipped 1, xfail 3",
           rc == 0 and out.splitlines()[:3] == ["ran 6", "skipped 1", "xfail 3"], out)
    okx = wr("ut-ok-xfail.txt", "Ran 12 tests in 0.1s\n\nOK (expected failures=10)\n")
    cutg = write_cfgfile(tmp, "utxg.json", {"confirmed": True, "gate": GATE, "gateExpect": {"format": "unittest"}})
    rc, out, _ = run(["compare", "--root", ".", "--config", cutg, "--state-dir", write_state(tmp, "sd-ut12", base(12, 0) | {"xfail": 0}), "--log", okx])
    t.plant("H-F2-RF7b", rc == 1 and "refused xfail-rose (10" in last(out), out)
    nested = wr("ut-nested.txt", "    Ran 100 tests in 1.0s\n\n    OK\n.\nRan 8 tests in 0.1s\n\nOK (skipped=2)\n")
    rc, out, _ = run(["counts", "--log", nested, "--config", cfg_ut])
    t.plant("H-F2-RF7c", rc == 0 and out.splitlines()[:2] == ["ran 8", "skipped 2"], out)
    after = wr("ut-nested-after.txt", "Ran 8 tests in 0.1s\n\nOK (skipped=2)\n    Ran 100 tests in 1.0s\n\n    OK (skipped=7)\n")
    rc, out, _ = run(["counts", "--log", after, "--config", cfg_ut])
    t.case("counts: an INDENTED summary printed after the real one (a test's own nested output) is not the count", rc == 0 and out.splitlines()[:2] == ["ran 8", "skipped 2"], out)
    two = wr("ut-two.txt", "Ran 100 tests in 1.0s\n\nOK (skipped=5)\nRan 8 tests in 0.1s\n\nOK\n")
    rc, out, _ = run(["counts", "--log", two, "--config", cfg_ut])
    t.case("counts: only the LAST column-0 unittest summary counts (ran 8, skipped 0: the earlier summary's skipped=5 is not carried over)",
           rc == 0 and out.splitlines()[:2] == ["ran 8", "skipped 0"], out)
    # the boundary of the lost-tests test: one test fewer than the baseline is already lost
    rc, out, _ = run(["compare", "--root", ".", "--config", cutg, "--state-dir", write_state(tmp, "sd-ut12b", base(12, 0)),
                      "--log", wr("ut11.txt", "Ran 11 tests in 0.1s\n\nOK\n")])
    t.case("compare: one test fewer than the baseline (11 against 12) is `refused tests-lost`", rc == 1 and last(out) == "gate-facts: counts refused tests-lost (ran 11 < 12)", out)

    # ---- RF8, RF9, RF6: lines and numbers that a pattern must not be fooled by or hang on
    hidden = wr("hidden-skip.txt", "Ran 8 tests in 0.1s\n" + "x" * 70000 + "\nOK (skipped=2)\n")
    rc, out, _ = run(["counts", "--log", hidden, "--config", cfg_ut])
    t.plant("H-F2-RF8", rc == 1 and "counts refused unreadable" in last(out) and "longer than 65536" in last(out), out)
    rc, out, _ = run(["counts", "--log", write_cfgfile(tmp, "justunder.txt", "Ran 8 tests in 0.1s\n" + "x" * 60000 + "\nOK\n"), "--config", cfg_ut])
    t.case("counts: a line just under the limit (60000 bytes) is read, the counts around it are found", rc == 0 and "ran=8 skipped=0" in out, out)
    digits = wr("digits.txt", "Ran %s tests in 0.1s\n\nOK\n" % ("9" * 5000))
    rc, out, err = run(["counts", "--log", digits, "--config", cfg_ut])
    t.plant("H-F2-RF9", rc == 1 and last(out).startswith("gate-facts: counts refused") and "Traceback" not in err, out + err)
    cdig = write_cfgfile(tmp, "cdig.json", {"gateExpect": {"ran": r"Total ([0-9]+)", "skipped": r"skipped ([0-9]+)"}})
    rc, out, err = run(["counts", "--log", wr("digits2.txt", "Total %s\nskipped 0\n" % ("9" * 5000)), "--config", cdig])
    t.case("counts: a 5000-digit capture under custom patterns is a refusal line, no traceback", rc == 1 and last(out).startswith("gate-facts: counts refused") and "Traceback" not in err, out + err)
    rc, out, err = run(["counts", "--log", wr("digits3.txt", "%s passed in 0.1s\n" % ("9" * 5000)), "--config", cpy])
    t.case("counts: a 5000-digit pytest count is a refusal line, no traceback", rc == 1 and last(out).startswith("gate-facts: counts refused") and "Traceback" not in err, out + err)
    redos = {"ran": r"(a+)+$", "skipped": r"skipped=(\d+)"}
    rc, out, err = run(["counts", "--log", wr("redos.txt", "a" * 40 + "b\n"), "--config", write_cfgfile(tmp, "redos.json", {"gateExpect": redos})])
    t.plant("H-F2-RF6a", bool(expect_problems(redos)) and rc == 2 and "repeats a repetition" in err, out + err)
    for pat in (r"(?:\d+,?)*", r"(\w*)*x", r"((a)*)+", r"(?:a|b*)+(c)"):
        t.case("gateExpect: the nested quantifier %s is a PROBLEM at declaration" % pat, any("repeats a repetition" in x for x in expect_problems({"ran": pat, "skipped": r"(\d+)"})))
    t.case("gateExpect: patterns without nested quantifiers are not flagged",
           not expect_problems({"ran": r"^(?:Ran |ℹ tests )(\d+)", "skipped": r"(?:skipped=|ℹ skipped )(\d+)"})
           and not expect_problems({"ran": r"Total: ([0-9,.]+) tests", "skipped": r"(\d+) skipped(?: tests)?"}))
    slow = {"ran": r"(a|aa)+$", "skipped": r"skipped=(\d+)"}
    t.case("gateExpect: the alternation pattern (a|aa)+$ passes the declaration check (the time bound is what stops it)", not expect_problems(slow))
    started = sdrlib.mono()
    rc, out, err = run(["counts", "--log", wr("slow.txt", "a" * 64 + "b\n"), "--config", write_cfgfile(tmp, "slow.json", {"gateExpect": slow})], timeout=60)
    t.plant("H-F2-RF6b", rc == 1 and "took more than" in last(out) and sdrlib.mono() - started < 30, "rc %s after %.1f s: %s" % (rc, sdrlib.mono() - started, out + err))
    rc, out, _ = run(["counts", "--log", wr("longline.txt", "Total: 5 tests, " + "z" * 3000 + "\nskipped 0\n"), "--config",
                      write_cfgfile(tmp, "cl.json", {"gateExpect": {"ran": r"Total: (\d+) tests", "skipped": r"skipped (\d+)"}})])
    t.plant("H-F2-RF6c", rc == 1 and "counts refused unreadable" in last(out) and "2048" in last(out), out)
    rc, out, _ = run(["counts", "--log", wr("edge.txt", "Total: 5 tests, " + "z" * 2000 + "\nskipped 0\n"), "--config",
                      write_cfgfile(tmp, "cl2.json", {"gateExpect": {"ran": r"Total: (\d+) tests", "skipped": r"skipped (\d+)"}})])
    t.case("counts: a 2000-character line is matched under custom patterns", rc == 0 and "ran=5 skipped=0" in out, out)
    # addendum D.8 (d): the matcher child of native Windows, forced here (MATCH_IN_CHILD) so that it is proven on every OS
    def counted(spec, in_child, line=None, log=None):
        """-> (what count_log or one feed gave, the exception, whether the child was gone before close). The child path is forced or turned off for
        this Counter only, and restored."""
        saved = globals()["MATCH_IN_CHILD"]
        globals()["MATCH_IN_CHILD"] = in_child
        ctr, got, raised, gone = None, None, None, None
        try:
            if log is not None:
                got = count_log(log, spec)
            else:
                ctr = Counter(spec)
                try:
                    ctr.feed(line)
                except Bad as exc:
                    raised = exc
                gone = ctr.child is not None and ctr.child.poll() is not None
        except Exception as exc:  # a crash is a failed case, not a crashed selftest
            raised = exc
        finally:
            globals()["MATCH_IN_CHILD"] = saved
            if ctr is not None:
                ctr.close()
        return got, raised, gone
    started = sdrlib.mono()
    _got, raised, gone = counted(slow, True, line="a" * 64 + "b")
    took = sdrlib.mono() - started
    t.case("counts: a custom-pattern match past MATCH_SECONDS in the matcher child is refused with the same words, and the child is gone",
           isinstance(raised, Bad) and "took more than" in str(raised) and took < 30 and gone is True, "raised %r after %.1f s, child gone %s" % (raised, took, gone))
    edge = {"ran": r"Total: (\d+) tests", "skipped": r"skipped (\d+)"}
    in_child, raised_c, _g = counted(edge, True, log=os.path.join(tmp, "edge.txt"))
    in_proc, raised_p, _g = counted(edge, False, log=os.path.join(tmp, "edge.txt"))
    t.case("counts: the matcher child counts what the in-process match counts", raised_c is None and raised_p is None and in_child is not None
           and in_child[:2] == in_proc[:2], "child %s (%r), in process %s (%r)" % (in_child, raised_c, in_proc, raised_p))

    # ---- RF2: main-record never lowers the baseline of the same gate command
    repo = make_repo(tmp, "rf2repo", {"confirmed": True, "gate": GATE, "gateExpect": {"format": "unittest"}})
    tip = sdrlib.gitq(repo, "rev-parse", "HEAD")
    sd = os.path.join(tmp, "rf2-state")
    rc, out, _ = run(["main-record", "--root", repo, "--sha", tip, "--log", L("unittest-ran12.txt"), "--state-dir", sd])
    before = digest_of(os.path.join(sd, RECORD_FILE))
    rc, out, _ = run(["main-record", "--root", repo, "--sha", tip, "--log", L("unittest-ran8.txt"), "--state-dir", sd])
    t.plant("H-F2-RF2a", rc == 1 and "refused lower counts" in last(out) and digest_of(os.path.join(sd, RECORD_FILE)) == before, out)
    rc, out, _ = run(["main-record", "--root", repo, "--sha", tip, "--log", L("unittest-ran8-skipped2.txt"), "--state-dir", sd])
    t.case("main-record: lower counts that also skip more are refused too, the record is unchanged", rc == 1 and "refused lower counts" in last(out) and digest_of(os.path.join(sd, RECORD_FILE)) == before, out)
    rc, out, _ = run(["main-record", "--root", repo, "--sha", tip, "--log", wr("ut12s.txt", "Ran 12 tests in 0.1s\n\nOK (skipped=1)\n"), "--state-dir", sd])
    t.case("main-record: the same number of tests with more skipped is refused", rc == 1 and "refused lower counts" in last(out) and "skipped 1 > the recorded 0" in last(out), out)
    rc, out, _ = run(["main-record", "--root", repo, "--sha", tip, "--log", L("unittest-ran12.txt"), "--state-dir", sd])
    t.case("main-record: the same counts again are recorded (a re-run at a new tip)", rc == 0 and last(out).startswith("gate-facts: main-record recorded"), out)
    rc, out, _ = run(["main-record", "--root", repo, "--sha", tip, "--log", wr("ut15.txt", "Ran 15 tests in 0.1s\n\nOK\n"), "--state-dir", sd])
    with open(os.path.join(sd, RECORD_FILE), encoding="utf-8") as fh:
        t.case("main-record: higher counts raise the baseline", rc == 0 and json.load(fh)["ran"] == 15, out)
    sdx = write_state(tmp, "rf2-other", base(99, 0, command="make other"))
    rc, out, _ = run(["main-record", "--root", repo, "--sha", tip, "--log", L("unittest-ran8.txt"), "--state-dir", sdx])
    t.case("main-record: a record of ANOTHER gate command is replaced whatever its counts", rc == 0 and last(out).startswith("gate-facts: main-record recorded"), out)
    sdc = write_state(tmp, "rf2-corrupt", None, raw="{oops")
    rc, out, _ = run(["main-record", "--root", repo, "--sha", tip, "--log", L("unittest-ran8.txt"), "--state-dir", sdc])
    with open(os.path.join(sdc, RECORD_FILE), encoding="utf-8") as fh:
        kept = fh.read()
    t.case("main-record: a record that cannot be read is NOT replaced: exit 2 naming the file and the `rebaseline` repair, the bytes unchanged",
           rc == 2 and RECORD_FILE in out + _ and "rebaseline" in out + _ and kept == "{oops", out + _)
    t.plant("H-REV-6", rc == 2 and kept == "{oops")
    rc, out, _ = run(["main-record", "--root", repo, "--sha", tip, "--log", L("unittest-ran8.txt"), "--state-dir", sdc])
    t.case("main-record: a lower count after corruption cannot be recorded either (still exit 2, nothing written)", rc == 2 and not out.startswith("gate-facts: main-record recorded")
           and open(os.path.join(sdc, RECORD_FILE), encoding="utf-8").read() == "{oops")

    # ---- H-F8: main-record trusts its caller's exit 0, except for a log whose own runner summary reports failing tests
    pyrepo = make_repo(tmp, "f8-pytest", {"confirmed": True, "gate": "pytest", "gateExpect": {"format": "pytest"}})
    pytip = sdrlib.gitq(pyrepo, "rev-parse", "HEAD")
    sdf = os.path.join(tmp, "f8-state")
    rc, out, _ = run(["main-record", "--root", pyrepo, "--sha", pytip, "--log", wr("f8-green.txt", "======= 5 passed in 0.1s =======\n"), "--state-dir", sdf])
    t.case("main-record: a pytest log that says `5 passed` is recorded (ran 5)", rc == 0 and json.load(open(os.path.join(sdf, RECORD_FILE), encoding="utf-8"))["ran"] == 5, out)
    kept = digest_of(os.path.join(sdf, RECORD_FILE))
    rc, out, _ = run(["main-record", "--root", pyrepo, "--sha", pytip, "--log", wr("f8-red.txt", "======= 1 failed, 6 passed in 0.1s =======\n"), "--state-dir", sdf])
    t.case("main-record: `1 failed, 6 passed` is refused with exit 1 even though a caller that read exit 0 would have raised the baseline to 7; the record is unchanged",
           rc == 1 and "refused the log says tests failed (pytest: 1 failed)" in last(out) and digest_of(os.path.join(sdf, RECORD_FILE)) == kept, out)
    t.plant("H-F8-failed", rc == 1 and "tests failed" in last(out) and digest_of(os.path.join(sdf, RECORD_FILE)) == kept)
    rc, out, _ = run(["main-record", "--root", pyrepo, "--sha", pytip, "--log", wr("f8-err.txt", "2 passed, 1 error in 0.3s\n"), "--state-dir", sdf])
    t.case("main-record: a pytest `1 error` summary is refused too", rc == 1 and "pytest: 1 error" in last(out), out)
    utrepo = make_repo(tmp, "f8-unittest", {"confirmed": True, "gate": GATE, "gateExpect": {"format": "unittest"}})
    ututip = sdrlib.gitq(utrepo, "rev-parse", "HEAD")
    sdu = os.path.join(tmp, "f8-ut-state")
    rc, out, _ = run(["main-record", "--root", utrepo, "--sha", ututip, "--log", L("unittest-failed.txt"), "--state-dir", sdu])
    t.case("main-record: a unittest log ending `FAILED (failures=1, skipped=1)` is refused, nothing is written", rc == 1 and "unittest: FAILED (failures=1)" in last(out)
           and not os.path.exists(os.path.join(sdu, RECORD_FILE)), out)
    rc, out, _ = run(["main-record", "--root", utrepo, "--sha", ututip, "--log", wr("f8-node.txt", "ℹ tests 5\nℹ pass 4\nℹ fail 1\nℹ skipped 0\n"), "--state-dir", sdu])
    t.case("main-record: node's `ℹ fail 1` is refused", rc == 1 and "node test: fail 1" in last(out), out)
    noderepo = make_repo(tmp, "f8-node", {"confirmed": True, "gate": "node --test", "gateExpect": {"format": "node-test"}})
    rc, out, _ = run(["main-record", "--root", noderepo, "--sha", sdrlib.gitq(noderepo, "rev-parse", "HEAD"), "--log", wr("f8-node0.txt", "ℹ tests 20\nℹ pass 20\nℹ fail 0\nℹ skipped 0\n"),
                      "--state-dir", os.path.join(tmp, "f8-node-state")])
    t.case("main-record: node's `ℹ fail 0` (the usual green run) is recorded: only a count above 0 refuses", rc == 0 and "recorded" in last(out), out)
    t.plant("H-F8-zero", rc == 0)
    rc, out, _ = run(["main-record", "--root", utrepo, "--sha", ututip, "--log", wr("f8-ut0.txt", "Ran 9 tests in 0.1s\n\nFAILED (errors=0, skipped=1)\n"), "--state-dir", os.path.join(tmp, "f8-ut0-state")])
    t.case("main-record: a unittest summary whose failures and errors are 0 is recorded (the boundary: only a count above 0 refuses)", rc == 0 and "recorded" in last(out), out)
    rc, out, _ = run(["main-record", "--root", utrepo, "--sha", ututip, "--log", wr("f8-ok.txt", "3 failed login attempts were rejected, as the test expects\nRan 9 tests in 0.1s\n\nOK\n"),
                      "--state-dir", sdu])
    t.case("main-record: a green log that prints `3 failed login attempts` in the middle of its own output is recorded (only a runner's whole-line summary counts)",
           rc == 0 and json.load(open(os.path.join(sdu, RECORD_FILE), encoding="utf-8"))["ran"] == 9, out)
    t.plant("H-F8-narrow", rc == 0)
    plain = make_repo(tmp, "f8-plain", {"confirmed": True, "gate": "make check"})
    rc, out, _ = run(["main-record", "--root", plain, "--sha", sdrlib.gitq(plain, "rev-parse", "HEAD"), "--log", wr("f8-plain.txt", "all good\n"), "--state-dir", os.path.join(tmp, "f8-plain-state")])
    t.case("main-record: a log with no recognised summary (no gateExpect, an unknown runner) is still accepted on the caller's word: the stated residual", rc == 0, out)

    # ---- rebaseline needs BOTH ends on a terminal
    rbrepo = make_repo(tmp, "rf12repo", {"confirmed": True, "gate": GATE, "gateExpect": {"format": "unittest"}})
    rbsd = os.path.join(tmp, "rf12-state")
    run(["main-record", "--root", rbrepo, "--sha", sdrlib.gitq(rbrepo, "rev-parse", "HEAD"), "--log", L("unittest-ran12.txt"), "--state-dir", rbsd])
    rbarg = ["rebaseline", "--root", rbrepo, "--log", L("unittest-ran8.txt"), "--state-dir", rbsd]
    rbbefore = digest_of(os.path.join(rbsd, RECORD_FILE))
    if not not_run("pty", ["rebaseline: with a terminal on %s only it is still `refused: a terminal is required`" % w for w in ("stdin", "stdout")]):  # memo 1.2: half_tty_run
        for label, ti, to in (("stdin only", True, False), ("stdout only", False, True)):
            rc, out = half_tty_run(rbarg, ti, to)
            t.case("rebaseline: with a terminal on %s it is still `refused: a terminal is required`" % label,
                   rc == 2 and "refused: a terminal is required" in out and digest_of(os.path.join(rbsd, RECORD_FILE)) == rbbefore, "rc %s %s" % (rc, out))

    # ---- speed: nothing is written outside a fresh copy (sentinel files stand for every real file)
    sent = os.path.join(tmp, "sentinel")
    os.makedirs(sent)
    victim = os.path.join(sent, "victim.md")
    with open(victim, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("# victim\nnot a roadmap\n")
    vsum = digest_of(victim)
    spd = ["speed", "--seconds", "700", "--source", "measured", "--noisy-runs", "0", "--threshold-s", "600"]

    def fresh(name):
        dst = os.path.join(tmp, name)
        shutil.copytree(os.path.join(fx, "roadmap", "docs"), dst)
        return dst

    def tree_sum(d):
        return sorted((n, digest_of(os.path.join(d, n))) for n in os.listdir(d) if os.path.isfile(os.path.join(d, n)) and not sdrlib.is_link(os.path.join(d, n)))

    c1 = fresh("rf1-a")
    snap1 = tree_sum(c1)
    for label, chosen in (("an absolute path", victim), ("a path with ..", "../sentinel/victim.md"), ("a sub-path", "sub/ROADMAP.md"), ("a NUL", "ROADMAP.md\0x"),
                          ("a name that is not a roadmap", "notes.md")):
        try:
            rc, out, err = run(spd + ["--roadmap-copy", c1, "--roadmap-file", chosen])
        except ValueError:
            continue  # the operating system refuses a NUL in an argument before the script runs
        t.case("speed: --roadmap-file as %s is refused, exit 2, and nothing changed" % label,
               rc == 2 and digest_of(victim) == vsum and tree_sum(c1) == snap1, "rc %s %s%s" % (rc, out, err))
    rc, out, err = run(spd + ["--roadmap-copy", c1, "--roadmap-file", "/%s" % victim.lstrip("/")])
    t.plant("H-F2-RF1a", rc == 2 and digest_of(victim) == vsum and tree_sum(c1) == snap1, "rc %s %s%s" % (rc, out, err))
    if not symlink_privilege_missing(["plant held: H-F2-RF1b", "speed: a symlinked roadmap found by listing is refused too, the sentinel is unchanged",
                                      "speed: a symlinked build-order .txt is refused, the sentinel is unchanged", "plant held: H-F2-RF1f", "plant held: H-F2-RF1c"]):
        c2 = fresh("rf1-b")
        os.remove(os.path.join(c2, "ROADMAP.md"))
        os.symlink(victim, os.path.join(c2, "ROADMAP.md"))
        rc, out, err = run(spd + ["--roadmap-copy", c2, "--roadmap-file", "ROADMAP.md"])
        t.plant("H-F2-RF1b", rc == 2 and "symlink" in err and digest_of(victim) == vsum, "rc %s %s%s" % (rc, out, err))
        rc, out, err = run(spd + ["--roadmap-copy", c2])
        t.case("speed: a symlinked roadmap found by listing is refused too, the sentinel is unchanged", rc == 2 and digest_of(victim) == vsum, "rc %s %s%s" % (rc, out, err))
        c3 = fresh("rf1-c")
        os.remove(os.path.join(c3, "roadmap.txt"))
        os.symlink(victim, os.path.join(c3, "roadmap.txt"))
        rc, out, err = run(spd + ["--roadmap-copy", c3])
        t.case("speed: a symlinked build-order .txt is refused, the sentinel is unchanged", rc == 2 and digest_of(victim) == vsum, "rc %s %s%s" % (rc, out, err))
        c5 = fresh("rf1-e")
        snap5 = tree_sum(c5)
        link2 = os.path.join(tmp, "rf1-link2")
        os.symlink(c5, link2)
        rc, out, err = run(spd + ["--roadmap-copy", link2])
        t.plant("H-F2-RF1f", rc == 2 and "symlink" in err and tree_sum(c5) == snap5, "rc %s %s%s" % (rc, out[-300:], err))
        link = os.path.join(tmp, "rf1-link")
        os.symlink(sent, link)
        rc, out, err = run(spd + ["--roadmap-copy", link, "--roadmap-file", "victim.md"])
        t.plant("H-F2-RF1c", rc == 2 and digest_of(victim) == vsum, "rc %s %s%s" % (rc, out, err))
    own = os.path.join(fx, "roadmap", "docs")
    ownsum = tree_sum(own)
    own_temp = os.path.join(tmp, "own-temp")  # the child's temp directory is one the project's tree cannot be in: a tree copied under /tmp
    os.makedirs(own_temp)                     # with no .git (plants.py's worker trees) would make its own docs/ a fresh copy, written into
    rc, out, err = run(spd + ["--roadmap-copy", own], env=dict(os.environ, TMPDIR=own_temp))
    t.plant("H-F2-RF1d", rc == 2 and "not a fresh copy" in err and tree_sum(own) == ownsum, "rc %s %s%s" % (rc, out, err))
    c4 = fresh("rf1-d")
    with open(os.path.join(c4, "ROADMAP.md"), encoding="utf-8") as fh:
        broken_text = fh.read().replace("**risk tier** — C", "**risk tier** — A", 1)
    with open(os.path.join(c4, "ROADMAP.md"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(broken_text)
    snap4 = tree_sum(c4)
    rc, out, err = run(spd + ["--roadmap-copy", c4])
    t.plant("H-F2-RF1e", rc == 1 and "refused dry-check" in last(out) and tree_sum(c4) == snap4,
            "rc %s %s%s" % (rc, out[-400:], err))
    alt = os.path.join(tmp, "alt-temp")
    os.makedirs(alt)
    env = dict(os.environ, TMPDIR=alt)
    far = fresh("rf1-far")
    rc, out, err = run(spd + ["--roadmap-copy", far], env=env)
    t.case("speed: a copy outside the system temp directory (here moved by TMPDIR) is refused as not fresh", rc == 2 and "not a fresh copy" in err, "rc %s %s%s" % (rc, out, err))
    rc, out, err = run(spd + ["--roadmap-copy", far, "--state-dir", tmp], env=env)
    t.case("speed: the same copy under --state-dir is accepted", rc == 0 and last(out) == "gate-facts: speed order-first", "rc %s %s%s" % (rc, out, err))
    rc, out, err = run(spd + ["--roadmap-copy", alt, "--state-dir", alt], env=env)
    t.case("speed: the base directory itself is not a fresh copy (strictly inside it)", rc == 2 and "not a fresh copy" in err, "rc %s %s%s" % (rc, out, err))
    for bad in ("-0.5", "-0.001", "-1"):
        rc, out, _ = run(["speed", "--seconds", bad, "--source", "measured", "--noisy-runs", "0", "--threshold-s", "600"])
        t.case("speed: --seconds %s is exit 2 and prints no verdict" % bad, rc == 2 and "gate speed:" not in out, out)
        rc, out, _ = run(["speed", "--seconds", "5", "--source", "measured", "--noisy-runs", "0", "--threshold-s", bad])
        t.case("speed: --threshold-s %s is exit 2 and prints no verdict" % bad, rc == 2 and "gate speed:" not in out, out)
    for bad in ("Gate Speed", "../x", "a_b", "-x", "x-", "UPPER"):
        rc, out, _ = run(spd + ["--name", bad])
        t.case("speed: --name %r is exit 2 and prints no verdict" % bad, rc == 2 and "gate speed:" not in out, out)


def _selftest_f3(t, fx, tmp):
    """H-F3: hard links, a file swapped between the check and the write, and numbers written with `_`."""
    sent = os.path.join(tmp, "f3-sentinel")
    os.makedirs(sent)
    spd = ["speed", "--seconds", "700", "--source", "measured", "--noisy-runs", "0", "--threshold-s", "600"]

    def sentinel(name):
        pth = os.path.join(sent, name)
        with open(pth, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("sentinel %s: not a roadmap\n" % name)
        return pth

    def fresh(name):
        dst = os.path.join(tmp, name)
        shutil.copytree(os.path.join(fx, "roadmap", "docs"), dst)
        return dst

    def same_args(c):
        return argparse.Namespace(roadmap_copy=c, roadmap_file=None, state_dir=None)

    # ---- R2F1: a hard link to a file outside the copy is refused, and nothing is written through it
    s1, s2 = sentinel("one.md"), sentinel("two.txt")
    h1, h2 = digest_of(s1), digest_of(s2)
    c = fresh("f3-hard")
    os.remove(os.path.join(c, "ROADMAP.md"))
    os.remove(os.path.join(c, "roadmap.txt"))
    shutil.copy(os.path.join(fx, "roadmap", "docs", "ROADMAP.md"), s1)  # the sentinel now holds a valid roadmap: only the refusal protects it
    h1 = digest_of(s1)
    os.link(s1, os.path.join(c, "ROADMAP.md"))
    os.link(s2, os.path.join(c, "roadmap.txt"))
    rc, out, err = run(spd + ["--roadmap-copy", c])
    t.plant("H-F3-R2F1a", rc == 2 and "hard link" in err and digest_of(s1) == h1 and digest_of(s2) == h2, "rc %s %s%s" % (rc, out[-300:], err))
    c = fresh("f3-hard-md")
    os.remove(os.path.join(c, "ROADMAP.md"))
    os.link(s1, os.path.join(c, "ROADMAP.md"))
    rc, out, err = run(spd + ["--roadmap-copy", c])
    t.case("speed: only the roadmap a hard link is refused too, the sentinel is unchanged", rc == 2 and "hard link" in err and digest_of(s1) == h1, "rc %s %s%s" % (rc, out[-300:], err))
    c = fresh("f3-hard-txt")
    os.remove(os.path.join(c, "roadmap.txt"))
    os.link(s2, os.path.join(c, "roadmap.txt"))
    rc, out, err = run(spd + ["--roadmap-copy", c])
    t.plant("H-F3-R2F1b", rc == 2 and "hard link" in err and digest_of(s2) == h2, "rc %s %s%s" % (rc, out[-300:], err))
    c = fresh("f3-ok")
    rc, out, err = run(spd + ["--roadmap-copy", c])
    t.case("speed: a copy of plain files (one name each) still takes the entry, exit 0", rc == 0 and last(out) == "gate-facts: speed order-first", "rc %s %s%s" % (rc, out[-300:], err))
    with open(os.path.join(c, "roadmap.txt"), encoding="utf-8") as fh:
        t.case("speed: the entry is written and the build order starts with it", fh.read().startswith("gate-speed\n"))
    t.case("speed: no temporary file is left in the copy", not [n for n in os.listdir(c) if n.startswith(".gate-facts-")], str(os.listdir(c)))

    # ---- R2F2: the file is swapped for a link BETWEEN the check and the write (the seam is called at that very moment)
    for kind in ("symlink", "hard link"):
        for stage, victim_of in (("before-write", "ROADMAP.md"), ("between-writes", "roadmap.txt")):
            if kind == "symlink" and symlink_privilege_missing(["plant held: H-F3-R2F2a%s" % ("x" if stage == "before-write" else "y")]):
                continue
            vic = sentinel("swap-%s-%s" % (kind.replace(" ", ""), stage))
            hv = digest_of(vic)
            c = fresh("f3-swap-%s-%s" % (kind.replace(" ", ""), stage))
            d, path, dfd = checked_copy(same_args(c))

            def swap(step, p, stage=stage, vic=vic, kind=kind):
                if step == stage:
                    os.remove(p)
                    (os.symlink if kind == "symlink" else os.link)(vic, p)
            SEAM.append(swap)
            try:
                insert_texts(dfd, path, "### gate-speed\n", "- bullet", "gate-speed")
                raised = None
            except Exception as exc:  # a refusal is as good as a replacement
                raised = exc
            finally:
                SEAM.remove(swap)
                if not sdrlib.WINDOWS:  # memo 2.8: on native Windows the copy is held by its identity (WinDir), there is no descriptor to close
                    os.close(dfd)
            t.plant("H-F3-R2F2%s%s" % ("a" if kind == "symlink" else "b", "x" if stage == "before-write" else "y"), digest_of(vic) == hv,
                    "%s swapped in at %s: the sentinel changed (raised %r)" % (kind, stage, raised))
    # a regular file read and swapped for a symlink before the READ is refused by the open itself
    if not symlink_privilege_missing(["plant held: H-F3-R2F2c"]):
        vic = sentinel("swap-read")
        hv = digest_of(vic)
        c = fresh("f3-swap-read")
        d, path, dfd = checked_copy(same_args(c))
        os.remove(path)
        os.symlink(vic, path)
        try:
            read_plain(dfd, path)
            refused = False
        except sdrlib.Cannot:
            refused = True
        finally:
            if not sdrlib.WINDOWS:  # memo 2.8: on native Windows the copy is held by its identity (WinDir), there is no descriptor to close
                os.close(dfd)
        t.plant("H-F3-R2F2c", refused and digest_of(vic) == hv, "a symlink put in after the check was read through")

    # ---- R2F4: a number is digits; Python's float() also takes `1_0`, spaces and non-ASCII digits
    for bad in ("1_0", "1_000", " 10", "10 ", "\u0661\u0660", "0x10", "+5", "nan", "inf", "1e", "", "1__0", "_1"):
        rc, out, err = run(["speed", "--seconds", bad, "--source", "measured", "--noisy-runs", "0", "--threshold-s", "600"])
        t.case("speed: --seconds %r is exit 2 and prints no verdict" % bad, rc == 2 and "gate speed:" not in out, "rc %s %s%s" % (rc, out, err))
    rc, out, err = run(["speed", "--seconds", "1_0", "--source", "measured", "--noisy-runs", "0", "--threshold-s", "600"])
    t.plant("H-F3-R2F4a", rc == 2 and "gate speed:" not in out, "rc %s %s%s" % (rc, out, err))
    rc, out, err = run(["speed", "--seconds", "5", "--source", "measured", "--noisy-runs", "0", "--threshold-s", "6_0"])
    t.plant("H-F3-R2F4b", rc == 2 and "gate speed:" not in out, "rc %s %s%s" % (rc, out, err))
    for good, verdict in (("700", "order-first"), ("7e2", "order-first"), ("700.5", "order-first"), (".5", "ok"), ("5.", "ok"), ("0", "ok")):
        rc, out, err = run(["speed", "--seconds", good, "--source", "measured", "--noisy-runs", "0", "--threshold-s", "600"])
        t.case("speed: --seconds %s is read as written (%s)" % (good, verdict), rc == 0 and "gate speed: %s" % verdict in out, "rc %s %s%s" % (rc, out, err))


def _selftest_f4(t, fx, tmp):
    """H-F4: the copy DIRECTORY swapped for a link, and every property of the plain read and the plain write: sentinels outside the copy, hashed before and after."""
    sent = os.path.join(tmp, "f4-sentinel")
    os.makedirs(sent)

    def sentinel(name, text=None):
        pth = os.path.join(sent, name)
        with open(pth, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text if text is not None else "sentinel %s: not a roadmap\n" % name)
        return pth

    def fresh(name):
        dst = os.path.join(tmp, name)
        shutil.copytree(os.path.join(fx, "roadmap", "docs"), dst)
        return dst

    def ns(c):
        return argparse.Namespace(roadmap_copy=c, roadmap_file=None, state_dir=None, seconds="700", source="measured", noisy_runs="0", threshold_s="600", name=None)

    def tree_digest(directory):
        return {n: digest_of(os.path.join(directory, n)) for n in sorted(os.listdir(directory)) if os.path.isfile(os.path.join(directory, n))}

    # ---- R2F2: the directory itself is swapped for a symlink to a victim DIRECTORY between the check and the write
    swapped = ["speed: the copy directory swapped for a link at %s is refused as replaced, the victim directory is byte for byte as it was and holds no temporary file" % s
               for s in ("before-write", "between-writes")]
    if not symlink_privilege_missing(swapped + ["speed: ... and the directory that really held the copy is left exactly as it was (the entry is taken back)",
                                                "plant held: H-F4-R2F2a", "plant held: H-F4-R2F2b"]):
        for stage in ("before-write", "between-writes"):
            c = fresh("f4-dir-%s" % stage)
            victim = os.path.join(sent, "dir-%s" % stage)
            shutil.copytree(os.path.join(fx, "roadmap", "docs"), victim)  # a victim that holds a valid ROADMAP.md and roadmap.txt: only the descriptor protects them
            hv = tree_digest(victim)
            real_before = tree_digest(c)
            moved = c + ".moved"

            def swap(step, p, stage=stage, c=c, victim=victim, moved=moved):
                if step == stage and os.path.isdir(c) and not sdrlib.is_link(c):
                    os.rename(c, moved)
                    os.symlink(victim, c)
            SEAM.append(swap)
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    cmd_speed(ns(c))
                raised = None
            except Exception as exc:  # any error is a failed case, not a crashed selftest
                raised = exc
            finally:
                SEAM.remove(swap)
            t.case("speed: the copy directory swapped for a link at %s is refused as replaced, the victim directory is byte for byte as it was and holds no temporary file" % stage,
                   raised is not None and "replaced" in str(raised) and tree_digest(victim) == hv and sorted(os.listdir(victim)) == sorted(hv), "%r %s" % (raised, sorted(os.listdir(victim))))
            if not os.path.isdir(moved):  # the swap never ran (cmd_speed stopped before the write): a failed case, not a crashed selftest
                t.case("speed: ... and the directory that really held the copy is left exactly as it was (the entry is taken back)", False,
                       "the swap never ran: %s does not exist (raised %r)" % (moved, raised))
                t.plant("H-F4-R2F2%s" % ("a" if stage == "before-write" else "b"), tree_digest(victim) == hv)
                continue
            after = tree_digest(moved)
            if sdrlib.WINDOWS and stage == "between-writes":
                # WinDir's declared limit: native Windows holds the copy by its path, so the ROADMAP.md written before the swap stays in the
                # directory that was moved away (the restore refuses to go through the link now at the path). What still holds there: the
                # same names, every other file (roadmap.txt) unchanged, no temporary file, and ROADMAP.md either as it was or the complete new
                # text (the write is a rename): the new text is what the same command writes into a fresh copy with no swap (the control).
                # The POSIX descriptor restores the entry.
                control = fresh("f4-dir-control")
                with contextlib.redirect_stdout(io.StringIO()):
                    cmd_speed(ns(control))
                whole = tree_digest(control)["ROADMAP.md"]
                kept = (sorted(after) == sorted(real_before) and all(after[n] == real_before[n] for n in real_before if n != "ROADMAP.md")
                        and whole != real_before["ROADMAP.md"] and after["ROADMAP.md"] in (real_before["ROADMAP.md"], whole))
                limit = " (native Windows, between-writes: ROADMAP.md as it was or the control's whole new text, WinDir's declared limit)"
            else:
                kept, limit = after == real_before, ""
            t.case("speed: ... and the directory that really held the copy is left exactly as it was (the entry is taken back)", kept and
                   not [n for n in os.listdir(moved) if n.startswith(".gate-facts-")], str(sorted(os.listdir(moved))) + limit)
            t.plant("H-F4-R2F2%s" % ("a" if stage == "before-write" else "b"), tree_digest(victim) == hv)

    # ---- the descriptor is opened on the directory the checks looked at: a directory swapped between the lstat and the open is refused
    if not symlink_privilege_missing(["open_dir: another directory or a symlink is refused (never opened), the right one is held, and same_dir tells a swapped path from "
                                      "the held directory", "plant held: H-F4-R2F2c"]):
        c = fresh("f4-ident")
        lst = os.lstat(c)
        other = fresh("f4-ident-other")
        try:
            open_dir(other, lst)
            refused = False
        except sdrlib.Cannot as exc:
            refused = "replaced" in str(exc)
        link = os.path.join(tmp, "f4-ident-link")
        os.symlink(c, link)
        try:
            open_dir(link, lst)
            refused_link = False
        except sdrlib.Cannot:
            refused_link = True
        dfd = open_dir(c, lst)
        same_ok = same_dir(c, dfd)
        os.rename(c, c + ".gone")
        os.symlink(other, c)
        same_swapped = same_dir(c, dfd)
        if not sdrlib.WINDOWS:  # memo 2.8: on native Windows the copy is held by its identity (WinDir), there is no descriptor to close
            os.close(dfd)
        t.case("open_dir: another directory or a symlink is refused (never opened), the right one is held, and same_dir tells a swapped path from the held directory",
               refused and refused_link and same_ok and not same_swapped, "%s %s %s %s" % (refused, refused_link, same_ok, same_swapped))
        t.plant("H-F4-R2F2c", refused and refused_link and same_ok and not same_swapped)

    # ---- read_plain: a FIFO named ROADMAP.md must not hang (a child with a timeout), a hard link and a symlink are refused
    if not not_run("fifo", ["read_plain: a FIFO with no writer is refused as not a regular file, never waited on", "plant held: H-F4-R2F2d"]):  # memo 1.2: fifos
        c = fresh("f4-fifo")
        os.remove(os.path.join(c, "ROADMAP.md"))
        os.mkfifo(os.path.join(c, "ROADMAP.md"))
        child = ("import importlib.util,os,sys\n"
                 "spec = importlib.util.spec_from_file_location('gf', sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
                 "fd = os.open(sys.argv[2], os.O_RDONLY | os.O_DIRECTORY)\n"
                 "try:\n    m.read_plain(fd, 'ROADMAP.md'); print('read')\n"
                 "except m.sdrlib.Cannot as e:\n    print('refused', e)\n")
        try:
            pr = subprocess.run([sys.executable, "-c", child, os.path.abspath(__file__), c], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
            got = pr.stdout.decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            got = "HUNG"
        t.case("read_plain: a FIFO with no writer is refused as not a regular file, never waited on", got.startswith("refused") and "not a regular file" in got, got)
        t.plant("H-F4-R2F2d", got.startswith("refused"))
    # memo 1.2 (gate-facts' open_dir/read_plain/write_plain: dir_fd, O_DIRECTORY): the cases below hold the copy by a raw directory descriptor, which
    # native Windows does not have (it holds the copy by its identity, WinDir); each says NOT RUN there under its Linux name
    raw_fd_cases = ["read_plain: a symlink and a hard link are refused, a missing file is None, a plain file is read whole", "plant held: H-F4-R2F2e",
                    "write_plain: the permission bits of the replaced file are kept (0640 and 0755 and 0600), a new file is 0644, the content is the new one, "
                    "no temporary file is left", "plant held: H-F4-R2F2f",
                    "write_plain: when the rename fails the temporary file is removed, the error is raised and the original is untouched", "plant held: H-F4-R2F2g",
                    "write_plain: a temporary name already taken (a symlink to a victim) is skipped for another one, the victim is unchanged and the planted "
                    "link is left alone", "plant held: H-F4-R2F2h", "write_plain: the temporary name is different every time (5 writes, 5 names)",
                    "restore: a link put at the name is replaced by the restored file, the victim is unchanged, a file the run created is removed and a "
                    "missing one is no error", "plant held: H-F4-R2F2i"]
    raw_fd_cases += ["insert_texts: the %s file a symlink is refused when read, the victim is unchanged" % w for w in ("roadmap", "build-order")]
    raw_fd_cases += ["plant held: H-F4-R2F2j", "plant held: H-F4-R2F2k"]
    if not_run("dir_fd", raw_fd_cases):
        return
    c = fresh("f4-read-kinds")
    dfd = os.open(c, os.O_RDONLY | os.O_DIRECTORY)
    try:
        vic = sentinel("read-victim.md")
        os.symlink(vic, os.path.join(c, "link.md"))
        os.link(vic, os.path.join(c, "hard.md"))
        res = {}
        for nm in ("link.md", "hard.md"):
            try:
                read_plain(dfd, nm)
                res[nm] = "read"
            except sdrlib.Cannot as exc:
                res[nm] = "refused"
        none = read_plain(dfd, "absent.md")
        ok_bytes = read_plain(dfd, "ROADMAP.md") == open(os.path.join(c, "ROADMAP.md"), "rb").read()
    finally:
        os.close(dfd)
    t.case("read_plain: a symlink and a hard link are refused, a missing file is None, a plain file is read whole", res == {"link.md": "refused", "hard.md": "refused"} and none is None and ok_bytes, str(res))
    t.plant("H-F4-R2F2e", res == {"link.md": "refused", "hard.md": "refused"})

    # ---- write_plain: the mode of the file it replaces is kept (0640, 0755), a new file is 0644, no temporary file is left, on success or on error
    c = fresh("f4-write")
    dfd = os.open(c, os.O_RDONLY | os.O_DIRECTORY)
    try:
        modes = {}
        for nm, mode in (("m640.md", 0o640), ("m755.md", 0o755), ("m600.md", 0o600)):
            with open(os.path.join(c, nm), "w", encoding="utf-8", newline="\n") as fh:
                fh.write("old\n")
            os.chmod(os.path.join(c, nm), mode)
            write_plain(dfd, nm, b"new\n")
            modes[nm] = (stat.S_IMODE(os.stat(os.path.join(c, nm)).st_mode), open(os.path.join(c, nm), "rb").read())
        write_plain(dfd, "brand-new.md", b"x\n")
        modes["brand-new.md"] = stat.S_IMODE(os.stat(os.path.join(c, "brand-new.md")).st_mode)
        left_ok = not [n for n in os.listdir(c) if n.startswith(".gate-facts-")]
    finally:
        os.close(dfd)
    t.case("write_plain: the permission bits of the replaced file are kept (0640 and 0755 and 0600), a new file is 0644, the content is the new one, no temporary file is left",
           modes["m640.md"] == (0o640, b"new\n") and modes["m755.md"] == (0o755, b"new\n") and modes["m600.md"] == (0o600, b"new\n") and modes["brand-new.md"] == 0o644 and left_ok, str(modes))
    t.plant("H-F4-R2F2f", modes["m640.md"][0] == 0o640 and modes["m755.md"][0] == 0o755)
    c = fresh("f4-write-err")
    dfd = os.open(c, os.O_RDONLY | os.O_DIRECTORY)
    orig = open(os.path.join(c, "ROADMAP.md"), "rb").read()
    real_replace = os.replace

    def boom(*a, **k):
        raise OSError(5, "planted failure at the rename")
    os.replace = boom
    try:
        try:
            write_plain(dfd, "ROADMAP.md", b"changed\n")
            raised = None
        except OSError as exc:
            raised = exc
    finally:
        os.replace = real_replace
        os.close(dfd)
    t.case("write_plain: when the rename fails the temporary file is removed, the error is raised and the original is untouched",
           raised is not None and not [n for n in os.listdir(c) if n.startswith(".gate-facts-")] and open(os.path.join(c, "ROADMAP.md"), "rb").read() == orig, str(os.listdir(c)))
    t.plant("H-F4-R2F2g", not [n for n in os.listdir(c) if n.startswith(".gate-facts-")])
    # a temporary name that is already taken (here by a symlink to a victim) is skipped, never opened: O_EXCL and O_NOFOLLOW, and the name is not predictable
    c = fresh("f4-write-excl")
    vic = sentinel("excl-victim.md")
    hv = digest_of(vic)
    os.symlink(vic, os.path.join(c, ".gate-facts-aaaa"))
    real_hex, calls = secrets.token_hex, []

    def fixed_hex(n):
        calls.append(n)
        return "aaaa" if len(calls) == 1 else real_hex(n)
    secrets.token_hex = fixed_hex
    dfd = os.open(c, os.O_RDONLY | os.O_DIRECTORY)
    try:
        try:
            write_plain(dfd, "ROADMAP.md", b"through the free name\n")
            wrote = open(os.path.join(c, "ROADMAP.md"), "rb").read() == b"through the free name\n"
        except Exception as exc:
            wrote = False
            calls.append(repr(exc))
    finally:
        secrets.token_hex = real_hex
        os.close(dfd)
    t.case("write_plain: a temporary name already taken (a symlink to a victim) is skipped for another one, the victim is unchanged and the planted link is left alone",
           wrote and digest_of(vic) == hv and sdrlib.is_link(os.path.join(c, ".gate-facts-aaaa")) and len(calls) == 2, "calls %s" % calls[-2:])
    t.plant("H-F4-R2F2h", digest_of(vic) == hv)
    names = set()
    for _i in range(5):
        c = fresh("f4-write-names-%d" % _i)
        dfd = os.open(c, os.O_RDONLY | os.O_DIRECTORY)
        seen = []
        real_open = os.open

        def spy(path, flags, *a, **k):
            if isinstance(path, str) and path.startswith(".gate-facts-"):
                seen.append(path)
            return real_open(path, flags, *a, **k)
        os.open = spy
        try:
            write_plain(dfd, "ROADMAP.md", b"x\n")
        finally:
            os.open = real_open
            os.close(dfd)
        names.update(seen)
    t.case("write_plain: the temporary name is different every time (5 writes, 5 names)", len(names) == 5, str(sorted(names)))

    # ---- restore: through the descriptor, never through a link; a missing original is removed
    c = fresh("f4-restore")
    vic = sentinel("restore-victim.md")
    hv = digest_of(vic)
    dfd = os.open(c, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.remove(os.path.join(c, "ROADMAP.md"))
        os.symlink(vic, os.path.join(c, "ROADMAP.md"))
        restore(dfd, os.path.join(c, "ROADMAP.md"), b"restored\n")
        r1 = (sdrlib.is_link(os.path.join(c, "ROADMAP.md")), open(os.path.join(c, "ROADMAP.md"), "rb").read(), digest_of(vic) == hv)
        with open(os.path.join(c, "extra.txt"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("created by the run\n")
        restore(dfd, os.path.join(c, "extra.txt"), None)
        restore(dfd, os.path.join(c, "never-existed.txt"), None)
        gone = not os.path.lexists(os.path.join(c, "extra.txt"))
    finally:
        os.close(dfd)
    t.case("restore: a link put at the name is replaced by the restored file, the victim is unchanged, a file the run created is removed and a missing one is no error",
           r1 == (False, b"restored\n", True) and gone, str(r1))
    t.plant("H-F4-R2F2i", r1[2] and r1[0] is False)

    # ---- insert_texts reads through the descriptor without following a link: a roadmap or a build-order file that is a symlink is refused
    for which in ("roadmap", "build-order"):
        c = fresh("f4-insert-%s" % which)
        victim = sentinel("insert-%s.md" % which, open(os.path.join(fx, "roadmap", "docs", "ROADMAP.md" if which == "roadmap" else "roadmap.txt"), encoding="utf-8").read())
        hv = digest_of(victim)
        target = os.path.join(c, "ROADMAP.md" if which == "roadmap" else "roadmap.txt")
        os.remove(target)
        os.symlink(victim, target)
        dfd = os.open(c, os.O_RDONLY | os.O_DIRECTORY)
        try:
            insert_texts(dfd, os.path.join(c, "ROADMAP.md"), "### gate-speed\n", "- bullet", "gate-speed")
            res = "went through"
        except sdrlib.Cannot as exc:
            res = "refused"
        finally:
            os.close(dfd)
        t.case("insert_texts: the %s file a symlink is refused when read, the victim is unchanged" % which, res == "refused" and digest_of(victim) == hv, res)
        t.plant("H-F4-R2F2%s" % ("j" if which == "roadmap" else "k"), res == "refused" and digest_of(victim) == hv)


def selftest():
    """Every case runs in the sandbox of hardware-probe.py: scratch in /tmp (or the first scratch directory that is in no git repository) whatever the caller's TMPDIR
    is, and git may not look above it, so no case reads or writes a repository the caller happens to be in."""
    kit = sdrlib.load_sibling("hardware-probe.py", "hardware_probe")
    t = Tally()
    t.case(*tally_rule_two())  # item 3 review m2: every OS
    with kit.selftest_sandbox():
        tmp = tempfile.mkdtemp(prefix="gate-facts-selftest-")
        MADE.append(tmp)
        kit.sandbox_case(t, tmp)
        try:
            _selftest(t, os.path.join(HERE, "fixtures", "gate-facts"), tmp)
        finally:
            sdrlib.remove_tree(tmp, NAME)
    left = [d for d in MADE if os.path.lexists(d)]
    for d in left:  # a folder found left is removed here: the case stays red, the machine stays clean
        sdrlib.remove_tree(d, NAME)
    t.case("no gate-facts-selftest folder is left", bool(MADE) and not left,
           ("left behind: %s" % ", ".join(left[:3])) if left else "no directory was recorded")
    return t.finish()


def _selftest(t, fx, tmp):
    L = lambda n: os.path.join(fx, "logs", n)
    proj = os.path.join(fx, "project", "docs", "process", "pipeline.json")
    UT = {"format": "unittest"}
    GATE = "python3 -m unittest discover -s tests"
    cfg_ut = write_cfgfile(tmp, "ut.json", {"confirmed": True, "gate": GATE, "gateExpect": UT})
    sha = command_sha(GATE)
    base = lambda ran, skipped, command=GATE: {"main": "main", "sha": "0" * 40, "commandSha256": command_sha(command), "ran": ran, "skipped": skipped}
    state_empty = os.path.join(fx, "state-empty")

    # ---- counting, on logs the real runners produced
    for name, fmt, want in (("unittest-ran8.txt", "unittest", (8, 0)), ("unittest-ran8-skipped2.txt", "unittest", (8, 2)),
                            ("unittest-failed.txt", "unittest", (8, 1)), ("unittest-none.txt", "unittest", (0, 0)),
                            ("node-spec.txt", "node-test", (5, 2)), ("node-tap.txt", "node-test", (5, 2)),
                            ("node-spec-color.txt", "node-test", (5, 2)), ("pytest.txt", "pytest", (8, 2)),
                            ("pytest-q.txt", "pytest", (8, 2)), ("pytest-color.txt", "pytest", (8, 2))):
        c = write_cfgfile(tmp, "f-%s.json" % fmt, {"gateExpect": {"format": fmt}})
        rc, out, _ = run(["counts", "--log", L(name), "--config", c])
        t.case("counts: %s as %s is ran %d skipped %d, exit 0" % (name, fmt, want[0], want[1]),
               rc == 0 and out.splitlines()[:2] == ["ran %d" % want[0], "skipped %d" % want[1]]
               and last(out) == "gate-facts: counts counted ran=%d skipped=%d" % want, "rc %s\n%s" % (rc, out))
    cpy = write_cfgfile(tmp, "pc.json", {"gateExpect": {"format": "pytest"}})
    t.case("counts: an ANSI-coloured log counts like the plain one",
           run(["counts", "--log", L("pytest-color.txt"), "--config", cpy])[1] == run(["counts", "--log", L("pytest.txt"), "--config", cpy])[1])
    rc, out, _ = run(["counts", "--log", L("unittest-ran8-skipped2.txt"), "--config",
                      write_cfgfile(tmp, "cu.json", {"gateExpect": {"ran": r"^Ran (\d+) tests", "skipped": r"skipped=(\d+)"}})])
    t.case("counts: custom patterns read the unittest log (ran 8, skipped 2)", rc == 0 and last(out) == "gate-facts: counts counted ran=8 skipped=2", out)
    two = os.path.join(tmp, "two-runners.txt")
    with open(two, "wb") as fh:
        for n in ("unittest-ran8.txt", "node-spec.txt"):
            with open(L(n), "rb") as src:
                fh.write(src.read())
    rc, out, _ = run(["counts", "--log", two, "--config",
                      write_cfgfile(tmp, "alt.json", {"gateExpect": {"ran": r"^(?:Ran |ℹ tests )(\d+)", "skipped": r"(?:skipped=|ℹ skipped )(\d+)"}})])
    t.case("counts: one regex alternating over two runners sums both (8 + 5, skipped 2)", rc == 0 and last(out) == "gate-facts: counts counted ran=13 skipped=2", out)
    crlf = os.path.join(tmp, "crlf.txt")
    with open(L("unittest-ran8.txt"), "rb") as src, open(crlf, "wb") as dst:
        dst.write(src.read().replace(b"\n", b"\r\n"))
    t.case("counts: a CRLF log counts the same", "ran=8 skipped=0" in run(["counts", "--log", crlf, "--config", cfg_ut])[1])
    thousands = os.path.join(tmp, "thousands.txt")
    cth = write_cfgfile(tmp, "th.json", {"gateExpect": {"ran": r"Total: ([0-9,.]+) tests", "skipped": r"(\d+) skipped"}})
    with open(thousands, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("Total: 1,234 tests, 0 skipped\n")
    t.case("counts: a thousands separator is read (1,234)", "ran=1234 skipped=0" in run(["counts", "--log", thousands, "--config", cth])[1])
    with open(thousands, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("Total: 1.5 tests, 0 skipped\n")
    rc, out, _ = run(["counts", "--log", thousands, "--config", cth])
    t.case("counts: a count that is not an integer is a refusal, never a guess", rc == 1 and "counts refused unreadable" in last(out), out)

    # ---- the failure paths of counting
    rc, out, _ = run(["counts", "--log", L("node-spec.txt"), "--config", cfg_ut])
    t.plant("H-PD-26", rc == 1 and last(out).startswith("gate-facts: counts refused unreadable (unittest declared but no count line"), out)
    garbage = os.path.join(tmp, "garbage.bin")
    with open(garbage, "wb") as fh:
        fh.write(bytes(range(256)) * 40)
    rc, out, _ = run(["counts", "--log", garbage, "--config", cfg_ut])
    t.case("counts: binary garbage is `refused unreadable`, exit 1, no traceback", rc == 1 and "counts refused unreadable" in last(out), out)
    empty = os.path.join(tmp, "empty.txt")
    open(empty, "w", encoding="utf-8", newline="\n").close()
    rc, out, _ = run(["counts", "--log", empty, "--config", cfg_ut])
    t.case("counts: an empty log is `refused unreadable`, exit 1", rc == 1 and "counts refused unreadable" in last(out), out)
    rc, out, _ = run(["counts", "--log", os.path.join(tmp, "absent.txt"), "--config", cfg_ut])
    t.case("counts: a log that does not exist is exit 2 (could not decide)", rc == 2 and last(out).startswith("gate-facts: counts could not decide"), out)
    rc, out, err = run(["counts", "--log", L("unittest-ran8.txt"), "--config", write_cfgfile(tmp, "unk.json", {"gateExpect": {"format": "jest"}})])
    t.case("counts: an unknown format is exit 2 and never a count", rc == 2 and "not a built-in format" in err and last(out).startswith("gate-facts: counts could not decide"), out + err)
    for label, decl in (("two groups", {"ran": r"(a)(b)", "skipped": r"(\d+)"}), ("no group", {"ran": r"\d+", "skipped": r"(\d+)"}),
                        ("does not compile", {"ran": r"(", "skipped": r"(\d+)"}), ("skipped missing", {"ran": r"(\d+)"}),
                        ("format and patterns together", {"format": "unittest", "ran": r"(\d+)"}), ("not an object", "unittest")):
        probs = expect_problems(decl)
        rc, out, _ = run(["counts", "--log", L("unittest-ran8.txt"), "--config", write_cfgfile(tmp, "bad.json", {"gateExpect": decl})])
        if label == "two groups":
            t.plant("H-PD-32", bool(probs) and rc == 2, "%s rc %s" % (probs, rc))
        else:
            t.case("gateExpect %s is a PROBLEM and `counts` exits 2" % label, bool(probs) and rc == 2, "%s rc %s" % (probs, rc))
    t.case("gateExpect: every usable declaration has no problem",
           all(not expect_problems({"format": f}) for f in FORMATS) and not expect_problems({"ran": r"(\d+) ran", "skipped": r"(\d+) skipped"}))
    rc, out, _ = run(["counts", "--log", L("unittest-ran8.txt"), "--config", write_cfgfile(tmp, "none.json", {"gate": "x"})])
    t.case("counts: no gateExpect is `unchecked undeclared`, exit 0", rc == 0 and last(out) == "gate-facts: counts unchecked undeclared", out)

    # ---- memory: a log far larger than the limit is counted in bounded memory
    if not not_run("os.wait4", ["plant held: H-PD-31", "counts: a 150 MB line with no newline is `refused unreadable` (a count could hide in it) and is read in "
                                  "bounded memory"]):  # memo 1.2: peak_run reads the child's peak through os.wait4
        big = os.path.join(tmp, "big.log")
        with open(big, "wb") as fh:
            for _i in range(150000):
                fh.write((b"x" * 1999) + b"\n")
            fh.write(b"Ran 8 tests in 0.1s\n\nOK\n")
        rc, out, rss = peak_run(["counts", "--log", big, "--config", cfg_ut])
        t.plant("H-PD-31", rc == 0 and "ran=8 skipped=0" in out and rss < 100 * 1024, "rc %s, peak %d KiB, %s" % (rc, rss, last(out)))
        os.remove(big)
        flat = os.path.join(tmp, "flat.log")
        with open(flat, "wb") as fh:
            for _i in range(300):
                fh.write(b"y" * 500000)
            fh.write(b"\nRan 8 tests in 0.1s\n\nOK\n")
        rc, out, rss = peak_run(["counts", "--log", flat, "--config", cfg_ut])
        t.case("counts: a 150 MB line with no newline is `refused unreadable` (a count could hide in it) and is read in bounded memory",
               rc == 1 and "counts refused unreadable" in last(out) and rss < 100 * 1024, "rc %s, peak %d KiB, %s" % (rc, rss, last(out)))
        os.remove(flat)

    # ---- compare, on the real logs and records
    sd12 = os.path.join(fx, "state-main12")
    rc, out, _ = run(["compare", "--root", ".", "--config", proj, "--state-dir", sd12, "--log", L("unittest-ran8.txt")])
    t.plant("H-PD-27", rc == 1 and last(out) == "gate-facts: counts refused tests-lost (ran 8 < 12)", out)
    rc, out, _ = run(["compare", "--root", ".", "--config", proj, "--state-dir", sd12, "--log", L("unittest-ran12.txt")])
    t.case("compare: equal to the baseline (12 against 12) holds, exit 0", rc == 0 and last(out) == "gate-facts: counts holds", out)
    sd8 = write_state(tmp, "sd8", base(8, 0))
    rc, out, _ = run(["compare", "--root", ".", "--config", cfg_ut, "--state-dir", sd8, "--log", L("unittest-ran12.txt")])
    t.case("compare: more tests than the baseline (12 against 8) holds", rc == 0 and last(out) == "gate-facts: counts holds", out)
    rc, out, _ = run(["compare", "--root", ".", "--config", cfg_ut, "--state-dir", sd8, "--log", L("unittest-ran8-skipped2.txt")])
    t.plant("H-PD-27b", rc == 1 and last(out) == "gate-facts: counts refused skipped-rose (2 > 0)", out)
    rc, out, _ = run(["compare", "--root", ".", "--config", cfg_ut, "--state-dir", sd8, "--log", L("unittest-none.txt")])
    t.case("compare: a gate that ran 0 tests is `refused no-test-ran`, exit 1", rc == 1 and last(out) == "gate-facts: counts refused no-test-ran", out)
    rc, out, _ = run(["compare", "--root", ".", "--config", cfg_ut, "--state-dir", state_empty, "--log", L("unittest-none.txt")])
    t.case("compare: 0 tests is refused even with no baseline at all", rc == 1 and last(out) == "gate-facts: counts refused no-test-ran", out)
    rc, out, _ = run(["compare", "--root", ".", "--config", cfg_ut, "--state-dir", sd8, "--log", L("node-spec.txt")])
    t.case("compare: a log in another format than the declared one is `refused unreadable`, never holds", rc == 1 and "refused unreadable" in last(out), out)
    rc, out, _ = run(["compare", "--root", ".", "--config", write_cfgfile(tmp, "und.json", {"gate": GATE}), "--state-dir", sd8, "--log", L("unittest-ran8.txt")])
    t.case("compare: no gateExpect is `unchecked undeclared`, exit 0", rc == 0 and last(out) == "gate-facts: counts unchecked undeclared", out)
    sdother = write_state(tmp, "sdother", base(12, 0, command="make test"))
    rc, out, _ = run(["compare", "--root", ".", "--config", cfg_ut, "--state-dir", sdother, "--log", L("unittest-ran8.txt")])
    t.case("compare: a record for another gate command is `unchecked no-baseline`, exit 0", rc == 0 and last(out) == "gate-facts: counts unchecked no-baseline", out)
    rc, out, _ = run(["compare", "--root", ".", "--config", cfg_ut, "--state-dir", state_empty, "--log", L("unittest-ran8.txt")])
    t.case("compare: no record is `unchecked no-baseline`, exit 0", rc == 0 and last(out) == "gate-facts: counts unchecked no-baseline", out)
    sdnull = write_state(tmp, "sdnull", base(None, None))
    rc, out, _ = run(["compare", "--root", ".", "--config", cfg_ut, "--state-dir", sdnull, "--log", L("unittest-ran8.txt")])
    t.case("compare: a record that stored no counts is `unchecked no-baseline`", rc == 0 and last(out) == "gate-facts: counts unchecked no-baseline", out)
    for label, raw in (("not JSON", "{not json"), ("an empty file", ""), ("a list", "[1]"), ("a record missing its fields", '{"ran": 12}'),
                       ("a negative count", json.dumps(base(-1, 0))), ("a boolean count", json.dumps(base(True, 0)))):
        sdc = write_state(tmp, "sdcorrupt", None, raw=raw)
        rc, out, err = run(["compare", "--root", ".", "--config", cfg_ut, "--state-dir", sdc, "--log", L("unittest-ran12.txt")])
        ok = rc == 2 and "unchecked" not in out and RECORD_FILE in err and last(out).startswith("gate-facts: counts could not decide")
        if label == "not JSON":
            t.plant("H-PD-28", ok, "rc %s\n%s%s" % (rc, out, err))
        else:
            t.case("compare: a record that is %s is exit 2 naming the file, never no-baseline" % label, ok, "rc %s\n%s%s" % (rc, out, err))
    ncfg = write_cfgfile(tmp, "node.json", {"confirmed": True, "gate": "node --test", "gateExpect": {"format": "node-test"}})
    sdn = write_state(tmp, "sdnode", {"main": "main", "sha": "0" * 40, "commandSha256": command_sha("node --test"), "ran": 5, "skipped": 2})
    rc, out, _ = run(["compare", "--root", ".", "--config", ncfg, "--state-dir", sdn, "--log", L("node-tap.txt")])
    t.case("compare: another runner (node, TAP) holds against its own baseline", rc == 0 and last(out) == "gate-facts: counts holds", out)

    # ---- the proof of main, in throwaway repositories
    cfg = {"confirmed": True, "gate": GATE, "gateExpect": UT}
    repo = make_repo(tmp, "repo", cfg)
    sd = os.path.join(tmp, "repo-state")
    rc, out, _ = run(["main-owed", "--root", repo, "--state-dir", sd])
    t.case("main-owed: no record is `owed no record`, exit 1", rc == 1 and last(out) == "gate-facts: main-owed owed no record", out)
    rc, out, _ = run(["main-owed", "--root", ".", "--config", proj, "--state-dir", state_empty])
    t.case("main-owed: against the empty state directory of the fixtures, exit 1 `owed no record`", rc == 1 and last(out) == "gate-facts: main-owed owed no record", out)
    tip = sdrlib.gitq(repo, "rev-parse", "HEAD")
    rc, out, _ = run(["main-record", "--root", repo, "--sha", tip, "--log", L("unittest-ran12.txt"), "--state-dir", sd])
    t.case("main-record: the tip with a counted log is recorded, exit 0", rc == 0 and last(out) == "gate-facts: main-record recorded %s" % tip[:8], out)
    with open(os.path.join(sd, RECORD_FILE), encoding="utf-8") as fh:
        rec = json.load(fh)
    t.case("main-record: the record holds the branch, the full sha, the command's hash and the counts",
           rec == {"main": "main", "sha": tip, "commandSha256": sha, "ran": 12, "skipped": 0, "xfail": 0}, str(rec))
    sdsk = os.path.join(tmp, "repo-state-skipped")
    run(["main-record", "--root", repo, "--sha", tip, "--log", L("unittest-ran8-skipped2.txt"), "--state-dir", sdsk])
    with open(os.path.join(sdsk, RECORD_FILE), encoding="utf-8") as fh:
        rsk = json.load(fh)
    t.case("main-record: the skipped count is stored with the tests that ran (8 ran, 2 skipped)", rsk["ran"] == 8 and rsk["skipped"] == 2, str(rsk))
    rc, out, _ = run(["main-owed", "--root", repo, "--state-dir", sd])
    t.case("main-owed: after main-record at the tip it is `proved`, exit 0", rc == 0 and last(out) == "gate-facts: main-owed proved %s" % tip[:8], out)
    t.case("main-record: the record is outside the work tree (git status is empty)", sdrlib.gitq(repo, "status", "--porcelain") == "")
    rc, out, _ = run(["compare", "--root", repo, "--log", L("unittest-ran8.txt"), "--state-dir", sd])
    t.case("compare: against a record main-record wrote, with the committed config, 8 < 12 is refused", rc == 1 and "tests-lost (ran 8 < 12)" in last(out), out)
    # an uncommitted edit of the work tree's pipeline.json decides nothing
    write_cfg(repo, {"confirmed": True, "gate": "true", "gateExpect": {"format": "node-test"}})
    sd2 = os.path.join(tmp, "repo-state2")
    rc, out, _ = run(["main-record", "--root", repo, "--sha", tip, "--log", L("unittest-ran12.txt"), "--state-dir", sd2])
    rec2 = {}
    if os.path.exists(os.path.join(sd2, RECORD_FILE)):
        with open(os.path.join(sd2, RECORD_FILE), encoding="utf-8") as fh:
            rec2 = json.load(fh)
    t.plant("H-PD-29", rc == 0 and rec2.get("commandSha256") == sha and rec2.get("ran") == 12, "rc %s %s" % (rc, rec2))
    rc, out, err = run(["main-record", "--root", repo, "--sha", tip, "--log", L("unittest-ran12.txt"), "--gate", "true"])
    t.case("main-record: the gate command is not an argument (`--gate` is refused, exit 2)", rc == 2 and "unrecognized arguments" in err, out + err)
    rc, out, err = run(["main-record", "--root", repo, "--sha", tip, "--log", L("unittest-ran12.txt"), "--config", proj])
    t.case("main-record: a config path is not an argument either (exit 2)", rc == 2 and "unrecognized arguments" in err, out + err)
    git_ok(repo, "checkout", "-q", "--", "docs/process/pipeline.json")
    # a commit that is not on main
    git_ok(repo, "checkout", "-q", "-b", "side")
    side = commit_all(repo, "side work")
    git_ok(repo, "checkout", "-q", "main")
    sd3 = os.path.join(tmp, "repo-state3")
    rc, out, _ = run(["main-record", "--root", repo, "--sha", side, "--log", L("unittest-ran12.txt"), "--state-dir", sd3])
    t.plant("H-PD-30", rc == 1 and last(out).startswith("gate-facts: main-record refused") and not os.path.exists(os.path.join(sd3, RECORD_FILE)), out)
    rc, out, _ = run(["main-record", "--root", repo, "--sha", "abcdef1234567", "--log", L("unittest-ran12.txt"), "--state-dir", sd3])
    t.case("main-record: a sha that is no commit of the repository is refused, exit 1", rc == 1 and "is not a commit" in out, out)
    rc, out, _ = run(["main-record", "--root", repo, "--sha", "--bad", "--log", L("unittest-ran12.txt"), "--state-dir", sd3])
    t.case("main-record: a sha that could be read as an option is never recorded", rc != 0 and not os.path.exists(os.path.join(sd3, RECORD_FILE)), out)
    rc, out, _ = run(["main-record", "--root", repo, "--sha", tip, "--log", L("unittest-none.txt"), "--state-dir", sd3])
    t.case("main-record: a log that ran 0 tests is never recorded", rc == 1 and "no-test-ran" in out and not os.path.exists(os.path.join(sd3, RECORD_FILE)), out)
    rc, out, _ = run(["main-record", "--root", repo, "--sha", tip, "--log", L("node-spec.txt"), "--state-dir", sd3])
    t.case("main-record: a log in another format than declared is never recorded", rc == 1 and "unreadable" in out and not os.path.exists(os.path.join(sd3, RECORD_FILE)), out)
    # a new commit on main makes the record older
    commit_all(repo, "more work")
    rc, out, _ = run(["main-owed", "--root", repo, "--state-dir", sd])
    t.case("main-owed: after a new commit on main it is `owed older`, exit 1", rc == 1 and last(out).startswith("gate-facts: main-owed owed older"), out)
    # an ancestor of the tip may be recorded under its full sha; the tip is then owed
    rc, out, _ = run(["main-record", "--root", repo, "--sha", tip[:10], "--log", L("unittest-ran12.txt"), "--state-dir", sd3])
    with open(os.path.join(sd3, RECORD_FILE), encoding="utf-8") as fh:
        t.case("main-record: an abbreviated sha of an ancestor of the tip is recorded under its full sha", rc == 0 and json.load(fh)["sha"] == tip, out)
    # the gate command changes on main: the record of the old command is not proof
    write_cfg(repo, {"confirmed": True, "gate": "make check", "gateExpect": UT})
    commit_all(repo, "new gate")
    rc, out, _ = run(["main-owed", "--root", repo, "--state-dir", sd])
    t.case("main-owed: after the gate command changed on main it is `owed command changed`, exit 1", rc == 1 and last(out) == "gate-facts: main-owed owed command changed", out)
    rc, out, _ = run(["main-owed", "--root", repo, "--config", write_cfgfile(tmp, "unconf.json", {"gate": GATE}), "--state-dir", sd])
    t.case("main-owed: a gate the owner has not confirmed is owed, exit 1", rc == 1 and "owed no confirmed gate" in out, out)
    sdbad = write_state(tmp, "sdbad", None, raw="{oops")
    rc, out, err = run(["main-owed", "--root", repo, "--state-dir", sdbad])
    t.case("main-owed: a corrupt record is exit 2 naming the file, never `owed`", rc == 2 and RECORD_FILE in err and last(out).startswith("gate-facts: main-owed could not decide"), out + err)
    cur = sdrlib.gitq(repo, "rev-parse", "HEAD")
    sdtrunk = write_state(tmp, "sdtrunk", {"main": "trunk", "sha": cur, "commandSha256": command_sha("make check"), "ran": 1, "skipped": 0})
    rc, out, _ = run(["main-owed", "--root", repo, "--state-dir", sdtrunk])
    t.case("main-owed: a record of another main branch is `owed another main branch`", rc == 1 and "owed another main branch" in out, out)
    # the barrier's own record is no proof
    repo2 = make_repo(tmp, "repo2", cfg)
    tip2 = sdrlib.gitq(repo2, "rev-parse", "HEAD")
    rb = subprocess.run([sys.executable, os.path.join(HERE, "record-barrier.py"), "--root", repo2, "--sha", tip2], stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    rc, out, _ = run(["main-owed", "--root", repo2])
    t.plant("H-PD-23", rb.returncode == 0 and rc == 1 and last(out) == "gate-facts: main-owed owed no record",
            "record-barrier rc %s: %s | main-owed rc %s: %s" % (rb.returncode, rb.stdout.decode("utf-8", "replace")[-200:], rc, out))
    rc, out, _ = run(["main-record", "--root", repo2, "--sha", tip2, "--log", L("unittest-ran8.txt")])
    t.case("main-record: with no --state-dir the record goes into the git directory and the work tree stays clean",
           rc == 0 and sdrlib.gitq(repo2, "status", "--porcelain") == "", out)
    rc, out, _ = run(["main-owed", "--root", repo2])
    t.case("main-owed: with the default state directory the record made above is `proved`", rc == 0 and out.startswith("gate-facts: main-owed proved"), out)

    # ---- rebaseline: a person at a terminal, typing a phrase
    rbrepo = make_repo(tmp, "rbrepo", cfg)
    rbtip = sdrlib.gitq(rbrepo, "rev-parse", "HEAD")
    rbsd = os.path.join(tmp, "rb-state")
    run(["main-record", "--root", rbrepo, "--sha", rbtip, "--log", L("unittest-ran12.txt"), "--state-dir", rbsd])
    rbfile = os.path.join(rbsd, RECORD_FILE)
    with open(rbfile, encoding="utf-8") as fh:
        before = fh.read()
    rc, out, _ = run(["rebaseline", "--root", rbrepo, "--log", L("unittest-ran8.txt"), "--state-dir", rbsd])
    with open(rbfile, encoding="utf-8") as fh:
        t.case("rebaseline: with no terminal it is exit 2 `refused: a terminal is required` and the record is unchanged",
               rc == 2 and "refused: a terminal is required" in out and fh.read() == before, out)
    if not not_run("pty", ["rebaseline: at a terminal a wrong phrase changes nothing, exit 2",
                           "rebaseline: the typed phrase lowers the stored counts to 8 and keeps the sha, exit 0", "rebaseline: the lowered baseline lets the 8-test log hold",
                           "rebaseline: it repairs a corrupt record at a terminal (the typed phrase), writes a fresh one that proves no commit, and says so",
                           "main-owed: after that repair it is `owed older`, never `proved`", "main-record: on the repaired record it records the tip again"]):  # memo 1.2: pty_run
        rc, out = pty_run(["rebaseline", "--root", rbrepo, "--log", L("unittest-ran8.txt"), "--state-dir", rbsd], typed="yes")
        with open(rbfile, encoding="utf-8") as fh:
            t.case("rebaseline: at a terminal a wrong phrase changes nothing, exit 2", rc == 2 and fh.read() == before, out)
        rc, out = pty_run(["rebaseline", "--root", rbrepo, "--log", L("unittest-ran8.txt"), "--state-dir", rbsd], typed="lower the baseline to ran 8 skipped 0")
        with open(rbfile, encoding="utf-8") as fh:
            after = json.load(fh)
        t.case("rebaseline: the typed phrase lowers the stored counts to 8 and keeps the sha, exit 0",
               rc == 0 and after["ran"] == 8 and after["skipped"] == 0 and after["sha"] == rbtip and "gate-facts: rebaseline rebaselined ran=8 skipped=0" in out, "%s %s\n%s" % (rc, after, out))
        rc, out, _ = run(["compare", "--root", rbrepo, "--log", L("unittest-ran8.txt"), "--state-dir", rbsd])
        t.case("rebaseline: the lowered baseline lets the 8-test log hold", rc == 0 and last(out) == "gate-facts: counts holds", out)
        sdfix = write_state(tmp, "rb-corrupt", None, raw="{oops")
        rc, out = pty_run(["rebaseline", "--root", rbrepo, "--log", L("unittest-ran8.txt"), "--state-dir", sdfix], typed="lower the baseline to ran 8 skipped 0")
        try:
            with open(os.path.join(sdfix, RECORD_FILE), encoding="utf-8") as fh:
                fixed = json.load(fh)
        except ValueError:
            fixed = {}
        t.case("rebaseline: it repairs a corrupt record at a terminal (the typed phrase), writes a fresh one that proves no commit, and says so",
               rc == 0 and fixed.get("ran") == 8 and fixed.get("sha") == "0" * 40 and "stored baseline: unreadable" in out, "%s %s\n%s" % (rc, fixed, out))
        rc, out, _ = run(["main-owed", "--root", rbrepo, "--state-dir", sdfix])
        t.case("main-owed: after that repair it is `owed older`, never `proved`", rc == 1 and "owed older" in out, out)
        rc, out, _ = run(["main-record", "--root", rbrepo, "--sha", rbtip, "--log", L("unittest-ran8.txt"), "--state-dir", sdfix])
        t.case("main-record: on the repaired record it records the tip again", rc == 0 and last(out).startswith("gate-facts: main-record recorded"), out)

    # ---- H-F7: the record is a regular file, one writer at a time, and a repair keeps the evidence
    def fast(argv, timeout=10, env=None):  # a hang is a failed case, never a stuck selftest
        try:
            return run(argv, timeout=timeout, env=env)
        except subprocess.TimeoutExpired:
            return None, "", "hung after %ss" % timeout
    f7repo = make_repo(tmp, "f7repo", {"confirmed": True, "gate": GATE, "gateExpect": UT})
    f7tip = sdrlib.gitq(f7repo, "rev-parse", "HEAD")
    f7args = {"main-owed": ["main-owed", "--root", f7repo], "compare": ["compare", "--root", f7repo, "--log", L("unittest-ran8.txt")],
              "main-record": ["main-record", "--root", f7repo, "--sha", f7tip, "--log", L("unittest-ran8.txt")]}
    for kind in ("fifo", "directory"):
        if kind == "fifo" and not_run("fifo", ["%s: a record that is a fifo is refused with exit 2, no traceback, never opened for a wait, and left where it is" % n
                                               for n in f7args] + ["plant held: H-F7-R2F5",  # memo 1.2: fifos
                                               "rebaseline: a record that is a fifo is refused before it asks for anything: exit 2, no traceback, no rename, the advice names what to do",
                                               "plant held: H-F7-R2F5b"]):
            continue
        for name, args in f7args.items():
            d = os.path.join(tmp, "f7-%s-%s" % (kind, name))
            os.makedirs(d)
            rec = os.path.join(d, RECORD_FILE)
            os.mkfifo(rec) if kind == "fifo" else os.mkdir(rec)
            rc, out, err = fast(args + ["--state-dir", d])
            ok = rc == 2 and "not a regular file" in out + err and "Traceback" not in out + err and os.path.lexists(rec) \
                and not any(".corrupt-" in n for n in os.listdir(d)) and (kind == "fifo" or os.path.isdir(rec) and os.listdir(rec) == [])
            ok = ok and ("remove or move the directory" in out + err if kind == "directory" else True) and ("rebaseline" not in out + err if name == "main-record" else True)
            t.case("%s: a record that is a %s is refused with exit 2, no traceback, never opened for a wait, and left where it is" % (name, kind), ok, "rc %s %s %s" % (rc, out[-300:], err[-300:]))
            if (kind, name) == ("fifo", "main-owed"):
                t.plant("H-F7-R2F5", ok)
            if (kind, name) == ("directory", "main-record"):
                t.plant("H-F7-R2F4", ok)
        if not not_run("pty", ["rebaseline: a record that is a %s is refused before it asks for anything: exit 2, no traceback, no rename, the advice names what to do" % kind,
                               "plant held: H-F7-R2F4b" if kind == "directory" else "plant held: H-F7-R2F5b"]):  # memo 1.2: pty_run
            d = os.path.join(tmp, "f7-%s-rebaseline" % kind)
            os.makedirs(d)
            rec = os.path.join(d, RECORD_FILE)
            os.mkfifo(rec) if kind == "fifo" else os.mkdir(rec)
            rc, out = pty_run(["rebaseline", "--root", f7repo, "--log", L("unittest-ran8.txt"), "--state-dir", d], typed="lower the baseline to ran 8 skipped 0", limit_s=20)
            ok = rc == 2 and "not a regular file" in out and "Traceback" not in out and "Type exactly" not in out and os.path.lexists(rec) \
                and not any(".corrupt-" in n for n in os.listdir(d)) and ("remove or move the directory" in out if kind == "directory" else True)
            t.case("rebaseline: a record that is a %s is refused before it asks for anything: exit 2, no traceback, no rename, the advice names what to do" % kind, ok, "rc %s %s" % (rc, out[-400:]))
            t.plant("H-F7-R2F4b" if kind == "directory" else "H-F7-R2F5b", ok)
    # the evidence file of a repair (R2F3): the original bytes, never overwritten
    if not not_run("pty", ["rebaseline: the repair first renames the corrupt record to main-gate.json.corrupt-<UTC time>, holding the original bytes, and says so",
                           "plant held: H-F7-R2F3a"]):  # memo 1.2: pty_run
        d = write_state(tmp, "f7-evidence", None, raw="{oops")
        rc, out = pty_run(["rebaseline", "--root", f7repo, "--log", L("unittest-ran8.txt"), "--state-dir", d], typed="lower the baseline to ran 8 skipped 0")
        kept = sorted(n for n in os.listdir(d) if n.startswith(RECORD_FILE + ".corrupt-"))
        evidence = None
        if kept:
            with open(os.path.join(d, kept[0]), "rb") as fh:
                evidence = fh.read()
        t.case("rebaseline: the repair first renames the corrupt record to main-gate.json.corrupt-<UTC time>, holding the original bytes, and says so",
               rc == 0 and len(kept) == 1 and evidence == b"{oops" and re.fullmatch(RECORD_FILE + r"\.corrupt-[0-9]{8}T[0-9]{6}Z", kept[0]) is not None
               and kept[0] in out and json.load(open(os.path.join(d, RECORD_FILE), encoding="utf-8"))["ran"] == 8, "%s %s %s\n%s" % (rc, kept, evidence, out))
        t.plant("H-F7-R2F3a", rc == 0 and evidence == b"{oops")
    # the record is read again inside the lock: a main-record that lands while the person types is not overwritten by a stale copy
    class Typist(object):
        def __init__(self, before):
            self.before = before

        def isatty(self):
            return True

        def write(self, _text):
            return 0

        def flush(self):
            pass

        def readline(self):
            self.before()
            return "lower the baseline to ran 8 skipped 0\n"
    rb_sd = os.path.join(tmp, "f7-reread")
    run(["main-record", "--root", f7repo, "--sha", f7tip, "--log", L("unittest-ran12.txt"), "--state-dir", rb_sd])
    ns = argparse.Namespace(root=f7repo, log=L("unittest-ran8.txt"), state_dir=rb_sd, config=None)
    newer = {"main": "main", "sha": "f" * 40, "commandSha256": command_sha(GATE), "ran": 20, "skipped": 0, "xfail": None}
    with contextlib.redirect_stdout(io.StringIO()):
        rc_r = cmd_rebaseline(ns, stdin=Typist(lambda: sdrlib.write_json(os.path.join(rb_sd, RECORD_FILE), newer)), stdout=Typist(lambda: None))
    with open(os.path.join(rb_sd, RECORD_FILE), encoding="utf-8") as fh:
        after = json.load(fh)
    t.case("rebaseline: the record is read again inside the lock, so a main-record written while the person typed keeps its sha (only the counts are lowered)",
           rc_r == 0 and after["sha"] == "f" * 40 and after["ran"] == 8, "%s %s" % (rc_r, after))
    t.plant("H-F7-R2F6c", rc_r == 0 and after["sha"] == "f" * 40)
    run(["main-record", "--root", f7repo, "--sha", f7tip, "--log", L("unittest-ran12.txt"), "--state-dir", rb_sd])
    other = dict(newer, commandSha256=command_sha("make other"))
    with contextlib.redirect_stdout(io.StringIO()):
        rc_r = cmd_rebaseline(ns, stdin=Typist(lambda: sdrlib.write_json(os.path.join(rb_sd, RECORD_FILE), other)), stdout=Typist(lambda: None))
    with open(os.path.join(rb_sd, RECORD_FILE), encoding="utf-8") as fh:
        after = json.load(fh)
    t.case("rebaseline: a record that became another gate command's while the person typed is refused, exit 1, nothing changed", rc_r == 1 and after == other, "%s %s" % (rc_r, after))
    p = os.path.join(tmp, "f7-q", RECORD_FILE)
    os.makedirs(os.path.dirname(p))
    names = []
    for body in ("one", "two", "three"):
        with open(p, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(body)
        names.append(quarantine(p))
    t.case("quarantine: three records quarantined at once get three different names and each keeps its own bytes (an evidence file is never overwritten)",
           len(set(names)) == 3 and [open(n, encoding="utf-8").read() for n in names] == ["one", "two", "three"] and not os.path.exists(p), str(names))
    t.plant("H-F7-R2F3b", len(set(names)) == 3)
    # R2F6: two writers, 60 times, the baseline never goes down
    rec_sd = os.path.join(tmp, "f7-race")
    logs = {10: write_cfgfile(tmp, "f7-ran10.txt", "Ran 10 tests in 0.1s\n\nOK\n"), 8: write_cfgfile(tmp, "f7-ran8.txt", "Ran 8 tests in 0.1s\n\nOK\n")}
    down, bad_rc = 0, 0
    for i in range(60):
        shutil.rmtree(rec_sd, ignore_errors=True)
        write_state(tmp, "f7-race", base(5, 0))
        procs = [subprocess.Popen([sys.executable, os.path.abspath(__file__), "main-record", "--root", f7repo, "--sha", f7tip, "--log", logs[n], "--state-dir", rec_sd],
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for n in (10, 8)]
        rcs = []
        for pr in procs:
            try:
                pr.communicate(timeout=60)
            except subprocess.TimeoutExpired:
                pr.kill()
                pr.communicate()
            rcs.append(pr.returncode)
        with open(os.path.join(rec_sd, RECORD_FILE), encoding="utf-8") as fh:
            final = json.load(fh)["ran"]
        down += 1 if final != 10 else 0
        bad_rc += 1 if rcs[0] != 0 or rcs[1] not in (0, 1) else 0
    t.case("main-record: two concurrent writers (ran 10 and ran 8 over a record of 5), 60 times: the baseline is 10 every time, never lower (down %d, odd exits %d)" % (down, bad_rc),
           down == 0 and bad_rc == 0)
    t.plant("H-F7-R2F6a", down == 0)
    held = os.path.join(tmp, "f7-held")
    os.makedirs(held)
    with sdrlib.lock(os.path.join(held, LOCK_FILE), 5):
        env = dict(os.environ, SDR_LOCK_WAIT_S="1")
        rc, out, err = fast(["main-record", "--root", f7repo, "--sha", f7tip, "--log", L("unittest-ran8.txt"), "--state-dir", held], env=env)
    t.case("main-record: while another process holds the lock a write is exit 2 (`lock ... not taken`), never made without it, no record written",
           rc == 2 and "not taken" in out + err and not os.path.exists(os.path.join(held, RECORD_FILE)) and "Traceback" not in out + err, "%s %s %s" % (rc, out, err))
    t.plant("H-F7-R2F6b", rc == 2 and not os.path.exists(os.path.join(held, RECORD_FILE)))

    # ---- the gate-speed verdict
    rc, out, _ = run(["speed", "--seconds", "700", "--source", "measured", "--noisy-runs", "0", "--threshold-s", "600"])
    t.case("speed: 700 s against 600 s is `order-first` and prints the three texts",
           rc == 0 and "gate speed: order-first (700 s measured against 600 s)" in out and "### gate-speed" in out and last(out) == "gate-facts: speed order-first"
           and "risk tier** — B - raised:" in out and "- gate-speed: which form fits" in out, out)
    rc, out, _ = run(["speed", "--seconds", "700", "--source", "measured", "--noisy-runs", "2", "--threshold-s", "600"])
    t.case("speed: a measured time with noisy runs is refused, exit 1, naming the reason, and prints no roadmap text",
           rc == 1 and "refused" in out and "noisy" in out and "### gate-speed" not in out and last(out) == "gate-facts: speed refused noisy measurement", out)
    t.plant("H-REV-3d", rc == 1 and "### gate-speed" not in out)
    rc, out, _ = run(["speed", "--seconds", "700", "--source", "measured", "--noisy-runs", "1", "--threshold-s", "600"])
    t.case("speed: ONE noisy run is already refused (the boundary is 0 against 1, not 1 against 2), exit 1, no roadmap text",
           rc == 1 and last(out) == "gate-facts: speed refused noisy measurement" and "### gate-speed" not in out, out)
    t.plant("H-F7-R2F2a", rc == 1 and "### gate-speed" not in out)
    rc, out, err = run(["speed", "--seconds", "700", "--source", "measured", "--threshold-s", "600"])
    t.case("speed: a measured time with no --noisy-runs is exit 2 (seconds alone are not enough)", rc == 2 and "--noisy-runs is required" in out + err, out + err)
    rc, out, err = run(["speed", "--seconds", "700", "--source", "measured", "--noisy-runs", "x", "--threshold-s", "600"])
    t.case("speed: a --noisy-runs that is not a whole number is exit 2", rc == 2, out + err)
    rc, out, _ = run(["speed", "--seconds", "700", "--source", "stated", "--threshold-s", "600"])
    t.case("speed: a stated figure needs no --noisy-runs", rc == 0 and "UNMEASURED" in out, out)
    rc, out, _ = run(["speed", "--seconds", "30", "--source", "measured", "--noisy-runs", "0", "--threshold-s", "600"])
    t.case("speed: 30 s against 600 s is `ok` and prints no entry", rc == 0 and last(out) == "gate-facts: speed ok" and "###" not in out, out)
    rc, out, _ = run(["speed", "--seconds", "600", "--source", "measured", "--noisy-runs", "0", "--threshold-s", "600"])
    t.case("speed: exactly the threshold is `ok`", rc == 0 and last(out) == "gate-facts: speed ok", out)
    rc, out, _ = run(["speed", "--seconds", "7000", "--source", "measured", "--noisy-runs", "0"])
    t.case("speed: no --threshold-s is `no-threshold` and never another verdict", rc == 0 and last(out) == "gate-facts: speed no-threshold" and "###" not in out, out)
    rc, out, _ = run(["speed", "--seconds", "700", "--source", "stated", "--threshold-s", "600"])
    t.case("speed: a stated figure carries UNMEASURED", rc == 0 and "UNMEASURED" in out.splitlines()[0], out)
    for bad in ("-5", "abc", "nan", "inf", ""):
        rc, out, _ = run(["speed", "--seconds", bad, "--source", "measured", "--noisy-runs", "0", "--threshold-s", "600"])
        t.case("speed: --seconds %r is exit 2 and prints no verdict" % bad, rc == 2 and "gate speed:" not in out, out)
    rc, out, _ = run(["speed", "--seconds", "5", "--source", "measured", "--noisy-runs", "0", "--threshold-s", "0"])
    t.case("speed: a threshold of 0 is exit 2", rc == 2, out)
    rc, out, _ = run(["speed", "--seconds", "5", "--source", "guessed", "--threshold-s", "6"])
    t.case("speed: a source other than measured or stated is exit 2", rc == 2, out)
    rm = os.path.join(tmp, "rm-docs")
    shutil.copytree(os.path.join(fx, "roadmap", "docs"), rm)
    rc, out, _ = run(["speed", "--seconds", "700", "--source", "measured", "--noisy-runs", "0", "--threshold-s", "600", "--roadmap-copy", rm])
    with open(os.path.join(rm, "roadmap.txt"), encoding="utf-8") as fh:
        first = fh.read().splitlines()[0].strip()
    with open(os.path.join(rm, "ROADMAP.md"), encoding="utf-8") as fh:
        roadmap_after = fh.read()
    t.plant("H-PD-36", rc == 0 and "dry-check: check-roadmap.py on the copy: 0 failed" in out and first == "gate-speed" and "### gate-speed" in roadmap_after, out[-600:])
    rc, out, _ = run(["speed", "--seconds", "700", "--source", "measured", "--noisy-runs", "0", "--threshold-s", "600", "--roadmap-copy", rm])
    t.case("speed: inserting the same entry twice is refused (name taken), exit 1", rc == 1 and "name-taken" in out, out[-300:])
    broken = os.path.join(tmp, "rm-broken")
    shutil.copytree(rm, broken)
    with open(os.path.join(broken, "ROADMAP.md"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(roadmap_after.replace("risk tier** — B - raised: it changes how every test runs", "risk tier** — B"))
    ok, failed, _out = dry_check(broken, os.path.join(broken, "ROADMAP.md"))
    t.case("speed: the dry-check has teeth (a tier above its floor with no `raised` reason fails check-roadmap.py)", not ok and failed not in ("0", "?"), failed)
    ghost = os.path.join(tmp, "ghost-repo")
    os.makedirs(os.path.join(ghost, "docs"))
    git_ok(ghost, "init", "-q", "-b", "main")
    shutil.copy(os.path.join(fx, "roadmap", "docs", "ROADMAP.md"), os.path.join(ghost, "docs", "ROADMAP.md"))
    shutil.copy(os.path.join(fx, "roadmap", "docs", "roadmap.txt"), os.path.join(ghost, "docs", "roadmap.txt"))
    commit_all(ghost, "docs")
    rc, out, err = run(["speed", "--seconds", "700", "--source", "measured", "--noisy-runs", "0", "--threshold-s", "600", "--roadmap-copy", os.path.join(ghost, "docs")])
    with open(os.path.join(ghost, "docs", "ROADMAP.md"), encoding="utf-8") as fh:
        untouched = "gate-speed" not in fh.read()
    t.case("speed: a directory holding a file git tracks is refused (the owner's files are never edited), exit 2", rc == 2 and "git tracks" in err and untouched, out + err)

    _selftest_f2(t, fx, tmp, L, cfg_ut, GATE, base)
    _selftest_f3(t, fx, tmp)
    _selftest_f4(t, fx, tmp)

    # ---- every subcommand ends with `gate-facts: <subcommand> <verdict>`, on every path
    probes = [["counts", "--log", L("unittest-ran8.txt"), "--config", proj], ["counts", "--log", L("node-spec.txt"), "--config", proj],
              ["counts"], ["compare", "--root", ".", "--config", proj, "--state-dir", sd12, "--log", L("unittest-ran8.txt")],
              ["compare", "--root", ".", "--config", proj, "--state-dir", sd12, "--log", L("unittest-ran12.txt")], ["compare", "--log", "no-such-file"],
              ["main-owed", "--root", ".", "--config", proj, "--state-dir", state_empty], ["main-owed", "--root", os.path.join(tmp, "no-repo"), "--state-dir", sd],
              ["main-record", "--root", repo, "--sha", "zzzz", "--log", L("unittest-ran8.txt")], ["rebaseline", "--root", repo, "--log", L("unittest-ran8.txt")],
              ["speed", "--seconds", "1", "--source", "measured", "--noisy-runs", "0"], ["speed", "--seconds", "x", "--source", "measured", "--noisy-runs", "0"]]
    seen, bad = set(), []
    for p in probes:
        rc, out, _ = run(p)
        okline = last(out).startswith("gate-facts: ") and rc in (0, 1, 2)
        seen.add(p[0])
        if not okline:
            bad.append("%s -> rc %s %r" % (p[0], rc, last(out)))
    t.plant("H-PD-38", not bad and seen == set(SUBCOMMANDS), "; ".join(bad) or "covered %s" % sorted(seen))
    rc, out, _ = run(["--help"])
    t.case("--help states the limit and how the format is declared (gateExpect)", rc == 0 and "early `return`" in out and "gateExpect" in out, out[:200])
    rc, out, _ = run(["frobnicate"])
    t.case("an unknown subcommand is exit 2 with the summary line last", rc == 2 and last(out).startswith("gate-facts: "), out)


if __name__ == "__main__":
    sys.exit(sdrlib.guard(NAME, main))
