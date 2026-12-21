#!/usr/bin/env python3
"""A bounded worker-count sweep over the confirmed gate. Started only by a person typing a confirmation at a terminal.

    bench-workers.py plan --root R --run-timeout-s S --budget-min M --cap SIZE [--candidates default,2,4] [--passes N]
    bench-workers.py run  --root R --run-timeout-s S --budget-min M --cap SIZE [--candidates ...] [--passes N]
    bench-workers.py show --root R
    bench-workers.py --selftest

`plan` prints what a sweep would do and runs nothing. `run` is the sweep: it checks out the main branch's tip into a temporary worktree,
runs the project's set-up once, then runs the confirmed gate one run at a time for each candidate worker count (the variable
SDR_TEST_WORKERS is set for a number and absent for `default`; your gate command must read it, for example `pytest -n
${SDR_TEST_WORKERS:-auto}`), under a memory cap and a timeout per run and a total time budget. It starts only when stdin and stdout are a
terminal AND the person types the exact phrase it prints: no flag, environment variable or file substitutes for that. A run that was
killed, timed out or failed is excluded from the timing and named. The suggestion is the smallest candidate that reaches 90 percent of the
best throughput (one project's written rule: a TARGET, not a measurement of yours). The noise it judges against is the LARGEST spread among the candidates (a pooled one under-states a noisy candidate: with one candidate at 10 percent and the
rest at 2 the pooled rule suggested a winner among identical candidates in up to 6 percent of trials); a candidate's spread is the larger of the sample standard
deviation of its runs and half their range (the range sees the one slow run or the far mode that a standard deviation of 7 numbers dilutes); the noise is that
spread divided by the square root of the passes. A gap is the SMALLER of the gap between the medians and the gap between the means (a bimodal timing makes a
median jump between its two modes while the mean does not). When the gap is no more than 4.5 times that noise it says `no difference: keep the runner's default`,
and it recommends nothing unless every candidate has at least 7 good passes (fewer: `not enough passes to recommend`) and the gap is more than 5.5 times the
noise (`no recommendation`, exit 1: a smaller gap cannot be told from noise). The two numbers and the 7 were chosen by a seeded simulation (see the selftest) and
are TARGETS tuned to timings that are noisy but not adversarial: they are not a significance level. WHY 7 PASSES: a candidate with two modes (a cold and a warm
run) whose runs all land in ONE mode looks perfectly steady and far from the others, and no statistic of its own runs can tell that from a real difference (a
rank test, a median absolute deviation, the range, a ratio of spreads, a floor on the noise and a minimum effect size were each tried on the same trials and left
that case at 8.4 to 10.7 percent with 4 passes); its chance is 2 to the power (1 - passes), so only more passes lower it: 12.5 percent at 4, 6.25 at 5, 3.1 at 6, 1.56
at 7. THE COST: the default of 7 passes costs 7/4 = 1.75 times the runs of 4 (a sweep is candidates x passes + 1 runs), and a 10 percent difference (a 1.1x effect
at 5 percent noise) is found in 1 to 5 percent of the trials, not the 5 to 10 that 4 passes found: this tool is for effects well above the noise. REPRODUCED HERE by `--selftest` (seeded, no process, `decide` itself; 4000 trials per cell, 7 and 10 passes): identical candidates falsely suggested in under 2 percent
of the trials in every cell, worst 1.43 percent (bimodal noise on one candidate 5 times noisier than the rest, 12 candidates, 7 passes); a real 1.3x effect at 5
percent noise found in 92.9 percent (4 candidates) and 93.8 (2 candidates) of the trials at 7 passes and 98.1 at 10 (a 1.1x effect: 0.9 to 4.4 percent, printed and not
judged); with LOADED runs injected (15 to 60 percent of the runs slowed 1.1 to 2 times, 50 to 80 percent of those flagged noisy, any candidate or the default or the last) identical candidates were suggested in at most 0.07 percent of the trials (7 passes, 2, 4 and 12 candidates; the rule before the majority-quiet one gave 0.42 percent in the 60-percent-of-the-default cell: measured once with the previous script, NOT reproduced by `--selftest`). REPORTED BY A SIMULATION NOT KEPT IN THIS REPOSITORY, NOT REPRODUCIBLE HERE (20000 trials, 4 candidates, gaussian, heavy-tailed, uniform, bimodal and lognormal
noise, one candidate 5 and 20 times noisier than the rest, and slow outliers): false suggestions at most 1.33 percent at 7 passes and 0.71 at 8; a 1.3x effect found in
93.9, 97.1 and 98.7 percent at 7, 8 and 10 passes with 4 candidates (94.7, 96.9, 98.7 with 2); and the previous rule at 82.2, 93.6 and 100 at 4, 5 and 10 passes. Do not quote
those as measured by this tool. Not covered: a candidate whose timing drifts through the sweep in a way the pass
order does not spread, and noise worse than the cases above (the bound for the two-mode case is the 1.56 percent above, which is already near the 2 percent target).
A timing that is not a finite number above 0 is a refusal (`refused`, exit 1). A suggestion is withheld (`no recommendation: noisy runs (N of M ...)`) unless MORE THAN HALF of the runs of the winner AND of the default it beats were quiet (exactly half noisy is withheld) and the middle run of each (the one that carries its median) was quiet; a run is noisy when its load, before or after it, was above the CPU count (bench-gate's `usable_cpus`: the affinity; NOT the cgroup's cpu quota, which `effective_cpus` uses for `plan` only) or was not a finite number; the sweep prints how many good runs were noisy. A run that is noisy but kept is still in the medians: the rule withholds, it does not repair. The result is kept in <git common dir>/sdr/workers.json. Nothing here
writes pipeline.json or any `hardware` value.

What the `noisy` flag is, and is not: a run is noisy when the 1-minute load average, read before or after it, was above the CPUs this process may use (or was not a
finite number; a load that could not be read, as on native Windows, is unmeasured and NOT noisy). It says "the machine had at least as much work queued as CPUs", not "this timing is wrong": on a 32-CPU machine it almost never fires, and on a 2-CPU laptop it fires
whenever anything else runs (the same limit as bench-gate.py's, stated there as its limit 4). What protects against a false suggestion is NOT the flag but the spread rule above:
the simulation in `--selftest` flags no run at all in its first table and still keeps identical candidates under 2 percent of false suggestions in every cell; the flag only
withholds a suggestion further, never makes one.

Exit codes: 0 pass, 1 refused or no recommendation, 2 could not decide (no terminal, a usage error, a budget reached, a cap that cannot be
enforced), never read as a pass.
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
import importlib.util
import json
import math
import os
import random
import re
import shutil
import signal
import stat
import statistics
import sys
import tempfile
import threading
import time

NAME = "bench-workers"
HERE = os.path.dirname(os.path.abspath(__file__))
WORKERS_VAR = "SDR_TEST_WORKERS"
GOOD_PASSES = 7          # a candidate needs at least this many good passes before anything is recommended. A candidate with TWO modes (a cold and a warm run) that
                         # lands all its passes in ONE mode looks perfectly steady and far from the others, whatever statistic is computed from its own runs: that happens in
                         # 2 to the power (1 - passes) of the sweeps (12.5 percent at 4 passes, 6.25 at 5, 3.1 at 6, 1.56 at 7), so only more passes lower it
SUGGEST_SE = 5.5         # a difference counts only when it is more than this many times the noise (the largest candidate spread over the square root of the passes);
                         # chosen by simulation as a TARGET, tuned to roughly symmetric noise: lower values raise the false suggestions steeply
TIE_SE = 4.5             # at or below this many times it is `no difference` (at most 0.7 percent of identical gaussian candidates land above it, 4 to 10 passes)
DEFAULT_PASSES = 7       # the default of --passes: the least that can ever recommend (a sweep costs candidates * passes + 1 runs: 7 passes are 1.75 times the cost of 4)
MAX_PASSES = 20          # caps decided here, not measured: a sweep is hours of machine time at the cost shown in W, and nothing needs more
MAX_CANDIDATES = 12
MAX_WORKERS = 1024       # the largest value one candidate may take (it becomes the environment variable's value)
THROUGHPUT_FLOOR = 0.9   # TARGET from one project's written rule, not measured here
TAIL_BYTES = 64 * 1024   # the only part of a gate's output the parent ever reads back
RECORD = "workers.json"
INCOMPLETE_RECORD = "workers-incomplete.json"  # where a sweep that did not finish goes when a finished one is already in RECORD


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_MODULES = {}


def _sibling(name, file):
    """A sibling script loaded once (bench-gate.py: the trees, the signal guard and the cap syntax; hardware-probe.py: the machine)."""
    if name not in _MODULES:
        _MODULES[name] = _load(name, file)
    return _MODULES[name]


# ---------------------------------------------------------------- pure parts

def cand_label(c):
    return "default" if c == "default" else str(c)


def parse_candidates(text, cpus):
    """`default,2,4` -> ['default', 2, 4]; None -> the hardware-probe list (default, then effective cpus/4, /3, /2 rounded up). ValueError otherwise."""
    if text is None:
        raw = ["default"] + [int(math.ceil(cpus / float(d))) for d in (4, 3, 2)]
    else:
        raw = [x.strip() for x in text.split(",") if x.strip()]
    out = []
    for x in raw:
        if x == "default":
            c = "default"
        elif isinstance(x, int) and not isinstance(x, bool) and x > 0:
            c = x
        elif isinstance(x, str) and re.fullmatch(r"[1-9][0-9]{0,6}", x):
            c = int(x)
        else:
            raise ValueError("candidate %r is neither `default` nor a positive whole number" % (x,))
        if c != "default" and c > MAX_WORKERS:
            raise ValueError("candidate %d is above %d, the most one candidate may be" % (c, MAX_WORKERS))
        if c not in out:
            out.append(c)
    if not out:
        raise ValueError("no candidates")
    if len(out) > MAX_CANDIDATES:
        raise ValueError("%d candidates is more than %d, the most one sweep may have" % (len(out), MAX_CANDIDATES))
    return out


def pass_order(cands, passes):
    """Pass i rotates the list by i, so that no candidate is always first. -> [[candidates of pass 1], ...]"""
    return [cands[i % len(cands):] + cands[:i % len(cands)] for i in range(passes)]


def run_count(cands, passes):
    return len(cands) * passes + 1  # the plus one is a discarded warm-up with the first candidate


def minutes(n_runs, run_timeout_s):
    return round(n_runs * run_timeout_s / 60.0, 1)


def phrase(n_runs, run_timeout_s):
    return "run %d gate runs, at most %g minutes" % (n_runs, minutes(n_runs, run_timeout_s))


def median(xs):
    xs = sorted(xs)
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2.0


def rank(c):
    return -1 if c == "default" else c  # `default` is the smallest: when it is good enough it is what stays


def good_seconds(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x > 0


def stdev(v):
    """The sample standard deviation (n - 1): the spread of one run, which does not grow with the number of runs."""
    m = sum(v) / len(v)
    return math.sqrt(sum((x - m) ** 2 for x in v) / (len(v) - 1))


def spread(v):
    """The spread of one candidate's runs: the larger of the sample standard deviation and HALF THE RANGE (the whole width of its runs over two, about the
    standard deviation at 4 passes and above it at more). The range sees the one slow run or the far mode that a standard deviation of 7 numbers dilutes."""
    return max(stdev(v), (max(v) - min(v)) / 2.0)


def quiet_majority(rows):
    """rows: one candidate's (seconds, noisy) runs. True when MORE THAN HALF of them were quiet (exactly half noisy is not a majority) AND the run(s) in the middle of
    the sorted timings, the ones that carry the median, were quiet; a tie in seconds is read against the candidate (the noisy run is taken as the middle one)."""
    n = len(rows)
    if n == 0 or 2 * sum(1 for _s, z in rows if z) >= n:
        return False
    mid = sorted(rows, key=lambda r: (r[0], not r[1]))[(n - 1) // 2: n // 2 + 1]
    return not any(z for _s, z in mid)


def decide(results):
    """results: [{"candidate", "seconds", "ok", "noisy", "load"}] of the measured runs (not the warm-up). A pure function; it never raises.
    -> {"verdict": suggestion | tie | no-recommendation | incomplete | refused, "suggestion", "medians", "spreads", "excluded", "noisy", "text"}.
    The noise is the LARGEST spread among the candidates (`spread`: the larger of a candidate's sample standard deviation and half the range of its runs) divided by the square root of the fewest good passes of any
    candidate (`uncertainty`); the gap is the smaller of the median gap and the mean gap; it counts when it is more than SUGGEST_SE times the noise.
    The thresholds are tuned to roughly symmetric noise by a seeded simulation, not a significance level; see the module docstring."""
    out = {"suggestion": None, "medians": {}, "spreads": {}, "excluded": [], "noisy": 0}
    if not isinstance(results, (list, tuple)):
        out.update(verdict="refused", text="refused: the runs are not a list")
        return out
    for i, r in enumerate(results):
        c = r.get("candidate") if isinstance(r, dict) else None
        ok = isinstance(r, dict) and "ok" in r and (c == "default" or (isinstance(c, int) and not isinstance(c, bool) and c > 0))
        if not ok:
            out.update(verdict="refused", text="refused: run %d is not a record with a candidate and an ok" % i)
            return out
        if r["ok"] and not good_seconds(r.get("seconds")):
            out.update(verdict="refused", text="refused: run %d of %s has a timing that is not a finite number above 0 (%r); nothing is decided from it"
                       % (i, cand_label(r["candidate"]), r.get("seconds")))
            return out
    by, failed, noisy, loads, nz, runs_of = {}, set(), 0, [], {}, {}
    for r in results:
        by.setdefault(r["candidate"], [])
        if not r["ok"]:
            failed.add(r["candidate"])
            continue
        by[r["candidate"]].append(float(r["seconds"]))
        noisy += 1 if r.get("noisy") else 0
        nz[r["candidate"]] = nz.get(r["candidate"], 0) + (1 if r.get("noisy") else 0)
        runs_of.setdefault(r["candidate"], []).append((float(r["seconds"]), bool(r.get("noisy"))))
        loads += [x for x in (r.get("load") or []) if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)]
    excluded = sorted(failed, key=rank)  # a candidate with any failed run gets no timing
    good = {c: v for c, v in by.items() if c not in failed}
    out.update(excluded=excluded, noisy=noisy)
    if len(good) < 2:
        out.update(verdict="no-recommendation", text="no recommendation: fewer than two candidates have timings%s"
                   % ("" if not excluded else " (excluded: %s)" % ", ".join(cand_label(c) for c in excluded)))
        return out
    short = [c for c, v in good.items() if len(v) < GOOD_PASSES]
    if short:
        out.update(verdict="no-recommendation", text="no recommendation: not enough passes to recommend: %s has fewer than %d good passes, and fewer passes "
                   "cannot be told from noise" % (", ".join(cand_label(c) for c in sorted(short, key=rank)), GOOD_PASSES))
        return out
    meds = {c: median(v) for c, v in good.items()}
    means = {c: sum(v) / len(v) for c, v in good.items()}
    spreads = {c: spread(v) for c, v in good.items()}
    sigma = max(spreads.values())
    passes = min(len(v) for v in good.values())
    unc = sigma / math.sqrt(passes)
    out["spread"] = round(sigma, 4)
    out["uncertainty"] = round(unc, 4)
    out["medians"], out["spreads"] = {cand_label(c): round(m, 4) for c, m in meds.items()}, {cand_label(c): round(s, 4) for c, s in spreads.items()}
    gap = min(max(meds.values()) - min(meds.values()), max(means.values()) - min(means.values()))
    if gap <= TIE_SE * unc:
        out.update(verdict="tie", text="no difference: keep the runner's default. If every candidate looks the same, check that the gate "
                   "command reads $%s." % WORKERS_VAR)
        return out
    if gap <= SUGGEST_SE * unc:
        out.update(verdict="no-recommendation", text="no recommendation: the difference between candidates (%.3f s) is not more than %g times the noise "
                   "(%.3f s: the largest spread of any candidate's runs, %.3f s, over the square root of %d passes), so it cannot be told from noise; keep the runner's default or "
                   "measure again with more passes" % (gap, SUGGEST_SE, unc, sigma, passes))
        return out
    best = min(meds.values())
    pick = min((c for c in meds if meds[c] <= best / THROUGHPUT_FLOOR), key=rank)
    if "default" in meds and pick != "default" and min(meds["default"] - meds[pick], means["default"] - means[pick]) <= SUGGEST_SE * unc:
        out.update(verdict="no-recommendation", text="no recommendation: %s is not faster than the runner's default by more than %g times the noise, "
                   "so the default stays" % (cand_label(pick), SUGGEST_SE))
        return out
    pair = [pick] + (["default"] if "default" in meds and pick != "default" else [])
    n_noisy, n_runs = sum(nz.get(c, 0) for c in pair), sum(len(by[c]) for c in pair)
    loaded = [c for c in pair if not quiet_majority(runs_of[c])]
    if loaded:  # a suggestion that rests on runs made mostly on a loaded machine is a measurement of the load, not of the candidate
        out.update(verdict="no-recommendation", text="no recommendation: noisy runs (%d of %d runs of %s): a suggestion needs MORE THAN HALF of the runs of each of them quiet, "
                   "and the middle run (the one that carries the median) quiet; %s fell short (load above the CPU count, or not a finite number). Measure again when the machine is quieter"
                   % (n_noisy, n_runs, " and ".join(cand_label(c) for c in pair), " and ".join(cand_label(c) for c in loaded)))
        return out
    lo, hi = (min(loads), max(loads)) if loads else (None, None)
    where = "at load %s-%s" % (lo, hi) if loads else "with the load unreadable"
    out.update(verdict="suggestion", suggestion=pick, text="suggestion: %s; measured here on this fingerprint %s, UNMEASURED elsewhere"
               % (cand_label(pick), where))
    return out


# ---------------------------------------------------------------- the commands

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
            raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "%s is a directory, not a regular file: remove or move it (a person decides; nothing here deletes it)" % path)
        raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "%s exists and cannot be read: %s" % (path, exc))
    try:
        mode = os.fstat(fd).st_mode
        if not stat.S_ISREG(mode):
            raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "%s is %s, not a regular file: remove or move it (a person decides; nothing here deletes it)"
                                 % (path, "a directory" if stat.S_ISDIR(mode) else "not a regular file (a FIFO, socket or device)"))
        with os.fdopen(fd, "r", encoding="utf-8") as fh:
            fd = None
            return json.load(fh)
    except (OSError, ValueError) as exc:
        raise sdrlib.SdrExit(sdrlib.EXIT_CANNOT, "%s exists and cannot be read: %s" % (path, exc))
    finally:
        if fd is not None:
            os.close(fd)


def say(text):
    return sdrlib.summary(NAME, text)


def refuse(text, code):
    print("refused: %s" % text)
    say("refused: %s" % text)
    return code


def cap_problem(cap):
    """None when the cap can be enforced here, else the reason. `none` is refused: a sweep is exactly the run that crossed 100 GB once."""
    if cap is None:
        return "--cap is required (a size such as 4G); a sweep always runs capped"
    if cap == "none":
        return "--cap none is refused: a sweep is the run most likely to use all the memory"
    bad = _sibling("bench_gate", "bench-gate.py").cap_syntax_problem(cap)
    if bad:
        return "--cap %s" % bad
    try:
        sdrlib.capped_argv(cap, ["true"])
    except ValueError:
        return "--cap %s is not a size such as 512M or 4G" % cap
    except RuntimeError:
        return "cap-unenforceable: this machine cannot start a memory-limited scope, and a sweep never runs uncapped"
    return None


NUMBER = re.compile(r"-?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,4})?")  # fullmatch only; ASCII: float() also takes `1_0` (10), spaces, non-ASCII digits
WHOLE = re.compile(r"-?[0-9]{1,9}")  # int() also takes `1_0`, spaces and non-ASCII digits


def whole(text):
    """argparse `type=` for a whole number: ASCII digits and an optional minus sign, nothing else."""
    if WHOLE.fullmatch(text) is None:
        raise argparse.ArgumentTypeError("%r is not a whole number written with digits only" % (text,))
    return int(text)


def positive(v, flag):
    if not isinstance(v, str) or NUMBER.fullmatch(v) is None:
        raise sdrlib.Cannot("%s must be a finite number above 0, written with digits only (no `_`, no spaces, no nan or inf), not %r" % (flag, v))
    try:
        x = float(v)
    except ValueError:
        raise sdrlib.Cannot("%s must be a number, not %r" % (flag, v))
    if not math.isfinite(x) or x <= 0:
        raise sdrlib.Cannot("%s must be a finite number above 0, not %r" % (flag, v))
    return x


def gate_of(a):
    """-> (config dict, the gate command, confirmed?) from the main branch's committed pipeline.json, or --config (tests, fixtures)."""
    if a.config:
        try:
            cfg = read_state_json(a.config)
        except sdrlib.SdrExit as e:
            raise sdrlib.Cannot("cannot read the config %s: %s" % (a.config, e.message))
        if cfg is None:
            raise sdrlib.Cannot("cannot read the config %s: no such file" % a.config)
    else:
        cfg = sdrlib.config(a.root)
    if not isinstance(cfg, dict):
        raise sdrlib.Cannot("the config is not a JSON object")
    gate = cfg.get("gate")
    return cfg, (gate if isinstance(gate, str) and gate.strip() else None), cfg.get("confirmed") is True


def cpu_count():
    """The CPUs a run's load is judged against: bench-gate's usable_cpus(), the one count both scripts share."""
    return _sibling("bench_gate", "bench-gate.py").usable_cpus()


def effective_cpus():
    """The CPUs this process may really use (hardware-probe.effective_cpus: the smaller of the threads and the cgroup's cpu quota); the thread
    count when the machine cannot be read."""
    try:
        hp = _sibling("hardware_probe", "hardware-probe.py")
        r = hp.read_machine()
        if r["cpus"]["measured"]:
            return hp.effective_cpus(hp.fingerprint(r))
    except Exception:  # a machine that cannot be read is not a reason to stop `plan`
        pass
    return cpu_count()


def prepare(a):
    """The arguments every command shares, validated. -> dict."""
    run_timeout = positive(a.run_timeout_s, "--run-timeout-s") if a.run_timeout_s is not None else None
    budget = positive(a.budget_min, "--budget-min") if a.budget_min is not None else None
    passes = a.passes
    if passes < 1 or passes > MAX_PASSES:
        raise sdrlib.Cannot("--passes must be from 1 to %d, not %d" % (MAX_PASSES, passes))
    try:
        cands = parse_candidates(a.candidates, effective_cpus())
    except ValueError as e:
        raise sdrlib.Cannot("--candidates: %s" % e)
    return {"run_timeout": run_timeout, "budget": budget, "passes": passes, "cands": cands}


def plan_lines(gate, cands, passes, run_timeout, budget, cap):
    n = run_count(cands, passes)
    lines = ["command: %s" % gate]
    for i, order in enumerate(pass_order(cands, passes)):
        lines.append("pass %d order: %s" % (i + 1, ", ".join(cand_label(c) for c in order)))
    lines += ["runs: N = %d candidates * %d passes + 1 = %d (the plus one is a discarded warm-up with %s)"
              % (len(cands), passes, n, cand_label(cands[0])),
              "per-run timeout: %g s" % run_timeout, "memory cap per run: %s" % cap, "total budget: %g minutes" % budget,
              "worst case: W = %d * %g s / 60 = %g minutes" % (n, run_timeout, minutes(n, run_timeout)),
              "%s is set to a number for each candidate and is absent for `default`; the gate command must read it" % WORKERS_VAR]
    return lines


def cmd_plan(a):
    p = prepare(a)
    if p["run_timeout"] is None or p["budget"] is None:
        raise sdrlib.Cannot("plan needs --run-timeout-s and --budget-min: the worst case is computed from them")
    problem = cap_problem(a.cap)
    _cfg, gate, confirmed = gate_of(a)
    if gate is None:
        raise sdrlib.Cannot("the config has no gate command")
    for ln in plan_lines(gate, p["cands"], p["passes"], p["run_timeout"], p["budget"], a.cap or "not given"):
        print(ln)
    print("to start it, run this command again with `run`, in your own terminal, and type: %s" % phrase(run_count(p["cands"], p["passes"]), p["run_timeout"]))
    if not confirmed:
        print("note: the gate is not confirmed in pipeline.json, so `run` would refuse")
    if problem:
        print("note: `run` would refuse: %s" % problem)
    say("plan ok")
    return sdrlib.EXIT_OK


def read_tail(path):
    """At most TAIL_BYTES from the end of a log file; the parent never holds a gate's whole output."""
    try:
        with open(path, "rb") as f:
            size = f.seek(0, os.SEEK_END)
            f.seek(max(0, size - TAIL_BYTES))
            return f.read(TAIL_BYTES).decode("utf-8", "replace")
    except OSError:
        return ""


def one_run(bg, cmd, cwd, cand, cap, timeout_s, logdir, k):
    env = dict(os.environ)
    env.pop(WORKERS_VAR, None)
    if cand != "default":
        env[WORKERS_VAR] = str(cand)
    log = os.path.join(logdir, "run-%d.log" % k)
    p0 = bg.pressure()
    res = sdrlib.run_capped(cmd, cwd, env, cap, timeout_s, log)
    killed = bg.is_killed(res, cap)  # the kernel's word (every signal death is `killed`), and a signal in rc even if a library read it plain (bench-gate.is_killed)
    reason = res["reading"].reason if res["reading"].code == sdrlib.EXIT_CANNOT or not killed else "infrastructure: killed (rc %s)" % res["rc"]
    row = {"candidate": cand_label(cand), "seconds": round(res["durationS"], 4), "rc": res["rc"], "code": sdrlib.EXIT_CANNOT if killed else res["reading"].code,
           "timedOut": bool(res["timedOut"]), "peakKiB": res["peakRssKiB"], "load": res["load"], "pressure": [p0, bg.pressure()],
           "ok": res["reading"].code == sdrlib.EXIT_OK and not res["timedOut"] and not killed, "reason": reason}
    cpus = cpu_count()
    row["noisy"] = bg.noisy_run({"load": res["load"]}, cpus)
    if not row["ok"]:
        row["tail"] = read_tail(log)[-400:]
    try:
        os.remove(log)
    except OSError:
        pass
    return row


def cmd_run(a, stdin=None, stdout=None):
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    # 1. a person at a terminal, before any other work
    if not (stdin.isatty() and stdout.isatty()):
        return refuse("a terminal is required: this sweep spends machine time and only a person at a terminal may start it", sdrlib.EXIT_CANNOT)
    p = prepare(a)
    missing = [f for f, v in (("--run-timeout-s", p["run_timeout"]), ("--budget-min", p["budget"]), ("--cap", a.cap)) if v is None]
    if missing:
        return refuse("%s must be given: each is a number you choose, there is no default" % " and ".join(missing), sdrlib.EXIT_CANNOT)
    cfg, gate, confirmed = gate_of(a)
    if not confirmed or gate is None:
        return refuse("the gate is not confirmed (pipeline.json needs `confirmed: true` and a gate command)", sdrlib.EXIT_REFUSED)
    problem = cap_problem(a.cap)
    if problem:
        return refuse(problem, sdrlib.EXIT_CANNOT)
    # 2. the plan, and the exact phrase typed by the person
    cands, passes, run_timeout, budget = p["cands"], p["passes"], p["run_timeout"], p["budget"]
    n_runs = run_count(cands, passes)
    for ln in plan_lines(gate, cands, passes, run_timeout, budget, a.cap):
        print(ln)
    want = phrase(n_runs, run_timeout)
    print("Type exactly: %s" % want)
    print("> ", end="")
    stdout.flush()
    typed = stdin.readline()
    if typed.strip() != want:
        print("")
        return refuse("what was typed is not the phrase; nothing was run", sdrlib.EXIT_CANNOT)
    return sweep(a, p, cfg, gate, n_runs)


def sweep(a, p, cfg, gate, n_runs):
    bg = _sibling("bench_gate", "bench-gate.py")
    hp = _sibling("hardware_probe", "hardware-probe.py")
    ns = argparse.Namespace(proc_root="/proc", sys_root="/sys", wslconfig=None, wslconfig_values=None)
    _r, fp = hp.machine(ns)
    store = a.state_dir or sdrlib.store_dir(a.root)
    cands, passes, run_timeout, budget = p["cands"], p["passes"], p["run_timeout"], p["budget"]
    setup = cfg.get("setup") if isinstance(cfg.get("setup"), str) else ""
    ref = sdrlib.main_ref(a.root)
    logdir = tempfile.mkdtemp(prefix="bench-workers-")
    deadline = sdrlib.mono() + budget * 60
    try:
        base, trees = bg.make_trees(a.root, 1, setup, ref, run_timeout)
    except BaseException as e:  # make_trees has removed its own worktree and directory; the log directory is ours
        shutil.rmtree(logdir, ignore_errors=True)
        if isinstance(e, RuntimeError):
            return refuse("the sweep could not start (%s); nothing was timed and nothing was recorded" % e, sdrlib.EXIT_CANNOT)
        raise
    rows, budget_hit, stopped = [], False, None
    try:
        plan = [(cands[0], 0, True)] + [(c, i + 1, False) for i, order in enumerate(pass_order(cands, passes)) for c in order]
        for k, (cand, pas, warm) in enumerate(plan):
            remaining = deadline - sdrlib.mono()
            if remaining <= 0:
                budget_hit = True
                break
            to = min(run_timeout, remaining)
            row = one_run(bg, gate, trees[0], cand, a.cap, to, logdir, k)
            if row["timedOut"] and to < run_timeout:  # the budget cut this run short; the gate was not slow
                budget_hit = True
                break
            row.update(**{"pass": pas, "warmup": warm})
            rows.append(row)
            print("  run %d/%d  %-8s pass %d  %7.2f s  %s%s" % (k + 1, n_runs, cand_label(cand), pas, row["seconds"],
                                                              "ok" if row["ok"] else "FAILED (%s)" % row["reason"], "  [warm-up, discarded]" if warm else ""))
            if warm and not row["ok"]:
                stopped = "the warm-up run failed (%s): nothing about workers can be concluded until the gate runs here" % row["reason"]
                break
    finally:
        bg.cleanup_trees(a.root, base, trees)
        shutil.rmtree(logdir, ignore_errors=True)
    measured = [r for r in rows if not r["warmup"]]
    bad = sorted({r["candidate"] for r in measured if not r["ok"]})
    for r in rows:  # a failed warm-up is a result too: it is named and its tail is shown, never dropped with the discarded timing
        if r["warmup"] and not r["ok"]:
            print("warm-up with %s failed (%s): %s" % (r["candidate"], r["reason"], (r.get("tail") or "no output").strip()[-300:]))
    for c in bad:
        print("N=%s failed: the gate shares something it does not isolate per worker, or the cap was too low" % c)
    if stopped:
        verdict = {"verdict": "no-recommendation", "suggestion": None, "text": "no recommendation: %s" % stopped}
    elif budget_hit:
        verdict = {"verdict": "incomplete", "suggestion": None, "text": "incomplete: budget (%g minutes) was reached; no recommendation" % budget}
    else:
        verdict = decide([{"candidate": cands[[cand_label(c) for c in cands].index(r["candidate"])], "seconds": r["seconds"], "ok": r["ok"],
                           "noisy": r["noisy"], "load": r["load"]} for r in measured])
    peaks = [r["peakKiB"] for r in rows if isinstance(r.get("peakKiB"), int)]
    record = {"id": "", "day": sdrlib.today(), "fingerprint": fp, "gateSha256": hashlib.sha256(gate.encode("utf-8")).hexdigest(),
              "cap": a.cap, "runTimeoutS": run_timeout, "budgetMin": budget, "candidates": [cand_label(c) for c in cands], "passes": passes,
              "runs": rows, "peakKiB": max(peaks) if peaks else None, "decision": verdict,
              "complete": verdict["verdict"] in ("suggestion", "tie") or (verdict["verdict"] == "no-recommendation" and not stopped)}
    record["id"] = "%s-%s" % (record["day"], hashlib.sha256(str(sdrlib.canonical(rows)).encode("utf-8")).hexdigest()[:8])
    target = os.path.join(store, RECORD)
    if rows:
        os.makedirs(store, exist_ok=True)
        if not record["complete"] and prior_is_complete(target):  # an aborted sweep never replaces a finished one
            target = os.path.join(store, INCOMPLETE_RECORD)
            print("an earlier complete record is kept in %s; this incomplete sweep is written beside it" % os.path.join(store, RECORD))
        sdrlib.write_json(target, record)
    for c, m in (verdict.get("medians") or {}).items():
        print("N=%-8s median %.3f s  spread %.3f s" % (c, m, verdict["spreads"][c]))
    if verdict.get("noisy"):
        print("%d good run(s) were noisy (load above the CPU count, or not a finite number): measure again when the machine is quieter" % verdict["noisy"])
    print(verdict["text"])
    if rows:
        print("recorded in %s" % target)
    say(verdict["text"] if verdict["verdict"] != "suggestion" else "suggestion %s" % cand_label(verdict["suggestion"]))
    return {"suggestion": sdrlib.EXIT_OK, "tie": sdrlib.EXIT_OK, "incomplete": sdrlib.EXIT_CANNOT}.get(verdict["verdict"], sdrlib.EXIT_REFUSED)


def prior_is_complete(path):
    """True when `path` holds a finished sweep, or holds something that cannot be read: an unreadable record is never overwritten."""
    try:
        rec = read_state_json(path)
    except sdrlib.SdrExit:  # exit 2 (the base class, not `Cannot`): unreadable, or not a regular file
        return True
    if rec is None:
        return False
    return not isinstance(rec, dict) or rec.get("complete") is True


VERDICTS = ("suggestion", "tie", "no-recommendation", "incomplete", "refused")


def record_problem(rec):
    """None when `rec` has the shape this script writes, else what is wrong. `show` reads nothing it cannot trust."""
    if not isinstance(rec, dict):
        return "it is not a JSON object"
    dec = rec.get("decision")
    if not isinstance(dec, dict):
        return "`decision` is missing or not an object"
    if dec.get("verdict") not in VERDICTS or not isinstance(dec.get("text"), str):
        return "`decision` has no known verdict and a text"
    cands = rec.get("candidates")
    if not isinstance(cands, list) or not all(isinstance(c, str) for c in cands):
        return "`candidates` is not a list of strings"
    if not isinstance(rec.get("passes"), int) or isinstance(rec.get("passes"), bool) or not isinstance(rec.get("id"), str):
        return "`passes` is not a whole number or `id` is not a string"
    peak = rec.get("peakKiB")
    if peak is not None and (not isinstance(peak, int) or isinstance(peak, bool)):
        return "`peakKiB` is neither null nor a whole number"
    return None


def cmd_show(a):
    path = os.path.join(a.state_dir or sdrlib.store_dir(a.root), RECORD)
    try:
        rec = read_state_json(path)
    except sdrlib.SdrExit:
        raise
    except Exception as e:
        raise sdrlib.Cannot("cannot read %s: %s" % (path, e))
    if rec is None:
        print("no sweep record at %s" % path)
        say("no record")
        return sdrlib.EXIT_REFUSED
    bad = record_problem(rec)
    if bad:
        raise sdrlib.Cannot("%s is not a sweep record written by bench-workers.py: %s" % (path, bad))
    dec = rec["decision"]
    print("sweep %s on %s, cap %s, %s passes, candidates %s" % (rec.get("id"), rec.get("day"), rec.get("cap"), rec.get("passes"),
                                                              ", ".join(rec.get("candidates") or [])))
    print("peak resident set seen: %s KiB (a lower bound for a memory cap)" % rec.get("peakKiB"))
    print(dec.get("text", "no decision recorded"))
    if os.path.exists(os.path.join(os.path.dirname(path), INCOMPLETE_RECORD)):
        print("note: a later sweep that did not finish is in %s; this record is the last complete one" % INCOMPLETE_RECORD)
    say("show ok")
    return sdrlib.EXIT_OK


# ---------------------------------------------------------------- selftest

MADE = []  # every directory this selftest makes with mkdtemp, recorded on the line after it; none may be left at its end (never a glob of the temporary folder)


class Tally:
    def __init__(self):
        self.ok = 0
        self.failed = 0
        self.skipped = 0
        self.killed = 0
        self.retries = 0  # timing assertions that failed once and were run again; printed at the end, so a host that is always stalling shows
        self.kit = None

    def case(self, name, cond, detail=""):
        if said_not_run(name[:-len(RETRY_NOTE)] if name.endswith(RETRY_NOTE) else name):  # addendum B.1a item 2: a case that said NOT RUN prints no ok line
            if cond:
                return
            detail = NOT_RUN_FAILED
        if cond:
            self.ok += 1
            print("  ok   " + name)
        else:
            self.failed += 1
            print("  FAIL %s%s" % (name, "  [%s]" % detail if detail else ""))

    def timed(self, name, attempt):
        """A case that measures real time: `attempt()` -> (logic_ok, timing_ok, detail); only a failed timing assertion is run once more (hardware-probe.retry_timing)."""
        passed, used, detail = self.kit.retry_timing(attempt)
        self.retries += used
        self.case(name + (RETRY_NOTE if used else ""), passed, detail)

    def skip(self, name, why):
        if sdrlib.WINDOWS:  # addendum D.7: on native Windows a skip names no facility, so it is a failure, never an rc-2 `not executed`
            return self.case(name + " (skipped on native Windows with no facility named)", False, why)
        self.skipped += 1
        print("  not executed %s  [%s]" % (name, why))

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
        print("\n%d failed, %d not executed, %d timing retries used" % (self.failed, self.skipped, self.retries))
        sdrlib.summary(NAME, "selftest %d cases ok, %d planted-defect assertions held (scenario assertions, not source mutations)%s" % (self.ok, self.killed, sdrlib.not_run_suffix()))
        return 1 if self.failed else (2 if self.skipped else 0)


RETRY_NOTE = "  (timing retry used)"  # what Tally.timed appends to a case's name; Tally.case looks a name up without it (addendum B.2's normalisation)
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


def alive(pid):
    try:
        with open("/proc/%d/stat" % pid, encoding="utf-8") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return False


QUIET_LOAD = 0.1  # the load average a sweep's child process sees in the selftest: injected, never the host's (a busy machine made every run `noisy` and withheld every suggestion)
QUIET_CHILD = ("import os, runpy, sys\n"
               "script = sys.argv[1]\n"
               "sys.path.insert(0, os.path.dirname(script))\n"
               "import sdrlib\n"
               "sdrlib.loadavg = lambda: %r\n"
               "sys.argv = sys.argv[1:]\n"
               "runpy.run_path(script, run_name='__main__')\n" % QUIET_LOAD)


def child_argv(argv, script=None):
    """This script (or `script`) as a child process of the selftest: the same program, started so that sdrlib's load average reads QUIET_LOAD (no seam in
    the shipped code). `-B`: the child imports sdrlib before anything sets sys.dont_write_bytecode, and would otherwise leave a __pycache__ beside it."""
    return [sys.executable, "-B", "-c", QUIET_CHILD, os.path.abspath(script if script is not None else __file__)] + list(argv)


QUIET_CHILD_CASE = "the selftest's quiet child writes no bytecode cache"


def quiet_child_case(t):
    """Every OS (no pty needed): `child_argv` run on a stub script that only exits 0, beside a copy of sdrlib.py, with PYTHONDONTWRITEBYTECODE and
    PYTHONPYCACHEPREFIX removed from the environment (a prefix would put the cache elsewhere and hide it): exit 0, and no __pycache__ in that directory."""
    import subprocess
    d = tempfile.mkdtemp(prefix="bench-workers-selftest-qc-")
    MADE.append(d)
    try:
        shutil.copy2(os.path.join(HERE, "sdrlib.py"), os.path.join(d, "sdrlib.py"))
        stub = os.path.join(d, "stub.py")
        with open(stub, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("import sys\nsys.exit(0)\n")
        env = dict(os.environ)
        env.pop("PYTHONDONTWRITEBYTECODE", None)
        env.pop("PYTHONPYCACHEPREFIX", None)
        p = subprocess.run(child_argv([], script=stub), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, timeout=120)
        cache = os.path.lexists(os.path.join(d, "__pycache__"))
        t.case(QUIET_CHILD_CASE, p.returncode == 0 and not cache,
               "rc %s, __pycache__ %s: %s" % (p.returncode, "written" if cache else "absent", p.stdout.decode("utf-8", "replace")[-300:]))
    finally:
        sdrlib.remove_tree(d, NAME)


def pty_run(argv, typed=None, env=None, limit_s=180, after_typed=None):
    """Run this script on a real pseudo-terminal, like a person at a terminal. -> (exit code, output, peak resident KiB of the child).
    after_typed(pid), when given, is called on every turn of the loop once the phrase was typed, until it returns True (a test that sends a signal)."""
    import pty
    import select
    pid, fd = pty.fork()
    if pid == 0:
        try:
            cmd = child_argv(argv)
            os.execve(sys.executable, cmd, env or dict(os.environ))
        finally:
            os._exit(127)
    out, sent = b"", False
    end = sdrlib.mono() + limit_s
    while True:
        left = end - sdrlib.mono()
        if left <= 0:
            os.kill(pid, signal.SIGKILL)
            break
        if after_typed is not None and sent and after_typed(pid):
            after_typed = None
        ready, _w, _x = select.select([fd], [], [], min(left, 0.2 if after_typed else 1.0))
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
    _p, status, ru = os.wait4(pid, 0)
    os.close(fd)
    rc = os.WEXITSTATUS(status) if os.WIFEXITED(status) else 128 + os.WTERMSIG(status)
    return rc, out.decode("utf-8", "replace"), ru.ru_maxrss


def half_tty_run(argv, stdin_tty, stdout_tty, typed):
    """Run this script with ONE of stdin and stdout on a pseudo-terminal and the other a pipe. -> (exit code, output). `typed` is written to stdin."""
    import pty
    import subprocess
    master, slave = pty.openpty()
    try:
        proc = subprocess.Popen([sys.executable, os.path.abspath(__file__)] + argv, stdin=slave if stdin_tty else subprocess.PIPE,
                                stdout=slave if stdout_tty else subprocess.PIPE, stderr=subprocess.STDOUT, env=dict(os.environ))
        if not stdin_tty:
            proc.stdin.write(typed.encode("utf-8") + b"\n")
            proc.stdin.close()
        else:
            os.write(master, typed.encode("utf-8") + b"\n")
        try:
            out = proc.communicate(timeout=60)[0] if not stdout_tty else b""
            proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        if stdout_tty:
            import select
            while select.select([master], [], [], 0.2)[0]:
                try:
                    chunk = os.read(master, 65536)
                except OSError:
                    break
                if not chunk:
                    break
                out += chunk
        return proc.returncode, out.decode("utf-8", "replace")
    finally:
        os.close(master)
        os.close(slave)


def plain_run(argv, env=None):
    """Run this script with stdin and stdout that are NOT terminals. -> (exit code, output)."""
    import subprocess
    p = subprocess.run([sys.executable, os.path.abspath(__file__)] + argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, env=env or dict(os.environ), timeout=120)
    return p.returncode, p.stdout.decode("utf-8", "replace")


def selftest():
    """Every case runs in the sandbox of hardware-probe.py (scratch outside any git repository whatever TMPDIR is), and a sweep's child process sees a quiet load
    average (`child_argv`). The sweeps that decide from REAL timings assert an order of durations that are at least twice apart, and run once more when only that fails."""
    kit = sdrlib.load_sibling("hardware-probe.py", "hardware_probe")
    t = Tally()
    t.case(*tally_rule_two())  # item 3 review m2: every OS
    t.kit = kit
    fx = os.path.join(HERE, "fixtures", "hardware")
    with kit.selftest_sandbox():
        tmp = tempfile.mkdtemp(prefix="bench-workers-selftest-")
        MADE.append(tmp)
        kit.sandbox_case(t, tmp)
        try:
            quiet_child_case(t)
            _selftest(t, fx, tmp)
        finally:
            sdrlib.remove_tree(tmp, NAME)
    left = [d for d in MADE if os.path.lexists(d)]
    for d in left:  # a folder found left is removed here: the case stays red, the machine stays clean
        sdrlib.remove_tree(d, NAME)
    t.case("no bench-workers-selftest folder is left", bool(MADE) and not left,
           ("left behind: %s" % ", ".join(left[:3])) if left else "no directory was recorded")
    return t.finish()


def _project(tmp, name, gate, setup=""):
    repo = os.path.join(tmp, name)
    os.makedirs(os.path.join(repo, "docs", "process"))
    sdrlib.git(repo, "init", "-q", "-b", "main")
    with open(os.path.join(repo, "docs", "process", "pipeline.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"confirmed": True, "gate": gate, "setup": setup}, f)
    sdrlib.git(repo, "add", "-A")
    sdrlib.git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x")
    return repo


def _flags(root, cands, passes=DEFAULT_PASSES, timeout="20", budget="5", cap="2G"):
    return ["--root", root, "--candidates", cands, "--passes", str(passes), "--run-timeout-s", timeout, "--budget-min", budget, "--cap", cap]


SIM_TRIALS = 4000
SIM_PASSES = (7, 10)
SIM_CANDS = (2, 4, 12)
LOGNORMAL_SIGMA = 0.8


def _draw(model, rnd):
    """One timing error with mean 0 and standard deviation 1, seeded by the caller: gaussian, Student's t with 3 degrees of freedom (the heavy tail),
    uniform, two modes (a cold and a warm run) a little blurred, or lognormal (a long right tail, sigma 0.8, harsher than the 0.5 to 0.6 that matched an
    independent check)."""
    if model == "heavy":
        chi = sum(rnd.gauss(0, 1) ** 2 for _ in range(3))
        return rnd.gauss(0, 1) / math.sqrt(chi / 3) / math.sqrt(3)
    if model == "uniform":
        return rnd.uniform(-1.0, 1.0) * math.sqrt(3)
    if model == "bimodal":
        return (rnd.choice((-1.0, 1.0)) + rnd.gauss(0, 0.3)) / math.sqrt(1.09)
    if model == "lognormal":
        return (math.exp(LOGNORMAL_SIGMA * rnd.gauss(0, 1)) - math.exp(LOGNORMAL_SIGMA ** 2 / 2)) / math.sqrt((math.exp(LOGNORMAL_SIGMA ** 2) - 1) * math.exp(LOGNORMAL_SIGMA ** 2))
    return rnd.gauss(0, 1)


def _sim_trial(true, passes, model, rnd, outlier=None, sds=None, inject=None):
    """`true` maps a candidate to its true time relative to 100; `sds` maps a candidate to its relative standard deviation (default 5 percent)."""
    rows = []
    for c, base in true.items():
        secs = [max(0.05, 100.0 * base * (1 + (sds or {}).get(c, 0.05) * _draw(model, rnd))) for _ in range(passes)]
        if outlier == "each":  # one slow run in every candidate's passes, 50 to 200 percent late
            secs[rnd.randrange(passes)] *= 1 + rnd.uniform(0.5, 2.0)
        rows.append((c, secs))
    if outlier == "one":  # one slow run in the whole sweep
        _c, secs = rows[rnd.randrange(len(rows))]
        secs[rnd.randrange(passes)] *= 1 + rnd.uniform(0.5, 2.0)
    flags = {}
    if inject:  # (chance a run is slowed, chance a slowed run is flagged noisy, which candidate: "default", "last" or "all"): a loaded machine that the load average only partly shows
        q, seen, who = inject
        for c, secs in rows:
            for i in range(len(secs)):
                if who == "all" or c == (rows[-1][0] if who == "last" else "default"):
                    if rnd.random() < q:
                        secs[i] *= rnd.uniform(1.1, 2.0)
                        flags[(c, i)] = rnd.random() < seen
    return decide([{"candidate": c, "seconds": x, "ok": True, "noisy": flags.get((c, i), False), "load": [1.0, 1.0]} for c, secs in rows for i, x in enumerate(secs)])


def _cands(n):
    return ["default"] + [2 * i for i in range(1, n)]


# (label, noise model, outlier, which candidate is noisier, how many times noisier than the 2 percent of the others)
SIM_NOISES = (("gaussian", "gauss", None, None, 1), ("heavy-tailed", "heavy", None, None, 1), ("uniform", "uniform", None, None, 1),
              ("bimodal", "bimodal", None, None, 1), ("lognormal", "lognormal", None, None, 1),
              ("gauss 5x last", "gauss", None, "last", 5), ("gauss 5x default", "gauss", None, "default", 5),
              ("gauss 20x last", "gauss", None, "last", 20), ("gauss 20x default", "gauss", None, "default", 20),
              ("bimodal 5x last", "bimodal", None, "last", 5), ("bimodal 5x default", "bimodal", None, "default", 5),
              ("bimodal 20x last", "bimodal", None, "last", 20), ("bimodal 20x default", "bimodal", None, "default", 20),
              ("lognorm 5x last", "lognormal", None, "last", 5), ("lognorm 5x default", "lognormal", None, "default", 5),
              ("lognorm 20x last", "lognormal", None, "last", 20), ("lognorm 20x default", "lognormal", None, "default", 20),
              ("outlier each", "gauss", "each", None, 1), ("outlier once", "gauss", "one", None, 1))


def _simulation(t):
    """The targets that chose SUGGEST_SE, TIE_SE, GOOD_PASSES and the spread, run on seeded noise with no process: identical candidates (2, 4 and 12 of them)
    must produce a suggestion in under 2 percent of the trials in EVERY cell, whatever the noise (gaussian, heavy-tailed, uniform, bimodal, lognormal, one
    candidate 5 or 20 times noisier than the others, one slow run per candidate or in the whole sweep); a real 1.3x effect at 5 percent noise must be found in
    at least 90 percent of the trials at 7 passes (4 and 2 candidates). The table is printed so it can be read, not only passed."""
    rnd = random.Random(20261118)
    print("  simulation: false suggestions among %d trials of identical candidates (target: under 2 percent in every cell; fewer than %d passes never recommend)"
          % (SIM_TRIALS, GOOD_PASSES))
    print("    noise                cands" + "".join("%10s" % ("%d passes" % p) for p in SIM_PASSES))
    worst, over = (0.0, None), []
    for label, model, outlier, who, times in SIM_NOISES:
        for n in SIM_CANDS:
            names = _cands(n)
            same = {c: 1.0 for c in names}
            sds = None
            if who:  # the others at 2 percent, one at 2 percent times `times`
                sds = {c: 0.02 for c in names}
                sds[names[-1] if who == "last" else "default"] = 0.02 * times
            rates = []
            for passes in SIM_PASSES:
                k = sum(1 for _ in range(SIM_TRIALS) if _sim_trial(same, passes, model, rnd, outlier, sds)["verdict"] == "suggestion")
                rates.append(100.0 * k / SIM_TRIALS)
            print("    %-19s %3d" % (label, n) + "".join("%9.2f%%" % r for r in rates))
            if max(rates) > worst[0]:
                worst = (max(rates), "%s, %d candidates, %d passes" % (label, n, SIM_PASSES[rates.index(max(rates))]))
            over += ["%s/%d candidates/%d passes %.2f%%" % (label, n, SIM_PASSES[i], r) for i, r in enumerate(rates) if r >= 2.0]
    t.case("decide: identical candidates give a suggestion in under 2 percent of %d trials in every cell (worst %.2f percent: %s)" % (SIM_TRIALS, worst[0], worst[1]),
           not over, "; ".join(over))
    t.plant("H-A-R2F5a", not over)
    t.plant("H-F3-R2F3a", not over)
    t.plant("H-F4-R2F1a", not over)
    found = {}
    for label, n, effect in (("4 candidates, default 1.3x slower", 4, 1.3), ("2 candidates, default 1.3x slower", 2, 1.3),
                             ("4 candidates, default 1.1x slower", 4, 1.1), ("2 candidates, default 1.1x slower", 2, 1.1)):
        true = {c: 1.0 for c in _cands(n)}
        true["default"] = effect
        found[label] = []
        for passes in SIM_PASSES:
            k = 0
            for _ in range(SIM_TRIALS):
                d = _sim_trial(true, passes, "gauss", rnd)
                k += 1 if d["verdict"] == "suggestion" and d["suggestion"] != "default" else 0
            found[label].append(100.0 * k / SIM_TRIALS)
    print("  simulation: a real effect at 5 percent noise, found in %d trials (target for 1.3x: at least 90 percent at %d passes; 1.1x is printed, not judged)"
          % (SIM_TRIALS, GOOD_PASSES))
    print("    case                                  " + "".join("%10s" % ("%d passes" % p) for p in SIM_PASSES))
    for label, rates in found.items():
        print("    %-37s" % label + "".join("%9.1f%%" % r for r in rates))
    ok13 = all(r[SIM_PASSES.index(GOOD_PASSES)] >= 90.0 for k, r in found.items() if "1.3x" in k)
    t.case("decide: a 1.3x effect at 5 percent noise is found in at least 90 percent of the trials at %d passes, 4 and 2 candidates (%s)"
           % (GOOD_PASSES, ", ".join("%.1f" % r[SIM_PASSES.index(GOOD_PASSES)] for k, r in found.items() if "1.3x" in k)), ok13)
    t.plant("H-A-R2F5b", ok13)
    t.plant("H-F3-R2F3b", ok13)
    t.plant("H-F4-R2F1b", ok13)
    few = [_sim_trial({c: 1.0 for c in _cands(2)} | {"default": 3.0}, p, "gauss", rnd, sds={"default": 0.001, 2: 0.001}) for p in range(GOOD_PASSES - 1, 2, -1)]
    t.case("decide: fewer than %d passes (%d down to 3) never recommend, even a gap of 3x: `not enough passes to recommend`" % (GOOD_PASSES, GOOD_PASSES - 1),
           all(d["verdict"] == "no-recommendation" and "not enough passes to recommend" in d["text"] and d["suggestion"] is None for d in few), str(few[0]))
    t.plant("H-F3-R2F3c", all(d["verdict"] == "no-recommendation" and d["suggestion"] is None for d in few))
    t.plant("H-F4-R2F1c", all(d["verdict"] == "no-recommendation" and d["suggestion"] is None for d in few))
    # H-F7: a machine that was loaded while some runs were timed (only part of the slowed runs flagged): identical candidates must still be suggested under 2 percent
    print("  simulation: false suggestions with LOADED runs injected, %d trials, %d passes, identical candidates (target: under 2 percent in every cell)" % (SIM_TRIALS, GOOD_PASSES))
    print("    injected                                        cands" + "".join("%10s" % ("%d" % n) for n in SIM_CANDS))
    inj_over, inj_worst = [], 0.0
    for label, inject in (("15% slowed, 80% of them flagged, any candidate", (0.15, 0.8, "all")), ("50% slowed, 80% flagged, any candidate", (0.5, 0.8, "all")),
                          ("60% of the default slowed, 60% flagged", (0.6, 0.6, "default")), ("30% of the last slowed, 50% flagged", (0.3, 0.5, "last"))):
        rates = []
        for n in SIM_CANDS:
            same = {c: 1.0 for c in _cands(n)}
            rates.append(100.0 * sum(1 for _ in range(SIM_TRIALS) if _sim_trial(same, GOOD_PASSES, "gauss", rnd, inject=inject)["verdict"] == "suggestion") / SIM_TRIALS)
        print("    %-48s     " % label + "".join("%9.2f%%" % r for r in rates))
        inj_worst = max(inj_worst, max(rates))
        inj_over += ["%s %.2f%%" % (label, r) for r in rates if r >= 2.0]
    t.case("decide: identical candidates with loaded runs injected give a suggestion in under 2 percent of %d trials in every cell (worst %.2f percent)" % (SIM_TRIALS, inj_worst), not inj_over, "; ".join(inj_over))
    t.plant("H-F7-R2F1d", not inj_over)


_ABSENT = object()  # os_swapped: the marker of a name this platform's `os` does not have


@contextlib.contextmanager
def os_swapped(**fakes):
    """Replace functions of `os` for one case and put back exactly what was there (addendum D.3): each name is saved with getattr(os, name, _ABSENT), and
    a name the platform does not have (os.sched_getaffinity on native Windows) is removed again with delattr, so the injected cases run there too."""
    saved = {name: getattr(os, name, _ABSENT) for name in fakes}
    try:
        for name, fake in fakes.items():
            setattr(os, name, fake)
        yield
    finally:
        for name, old in saved.items():
            if old is _ABSENT:
                if hasattr(os, name):
                    delattr(os, name)
            else:
                setattr(os, name, old)


# Every case name and plant label of _selftest's sweep section (what follows the enforcer test there), in a Linux run's order, as that run prints them
# (addendum D.7): the sweeps run through pty_run, so on native Windows each name says NOT RUN (pty), one line per name; the grouped skip `the remaining
# sweeps` stands for these names and is never printed there. A plant label printed twice (H-A-RF1) is listed once: posix_only says a pair once.
SWEEP_PTY_CASES = (
    "sweep on the scaling fake: the smallest candidate reaching 90 percent of the best, a record in the git directory, git status clean (a run slowed by the host "
    "withholds the suggestion: that one fact is run once more, the rest is not)",
    "sweep: the record holds the fingerprint, the gate's sha256, one row per run and a peak",
    "show: prints the sweep and the decision",
    "sweep: ran exactly N = %d gate runs (warm-up included)" % run_count(["default", 2, 4, 8, 16], DEFAULT_PASSES),
    "sweep on a gate that ignores the variable: `no difference: keep the runner's default` with the hint, and no suggestion (a host stall that makes the medians "
    "differ is run once more)",
    "plant held: H-PD-17",
    "sweep: a candidate that fails (N=8 here) is excluded and named, with no timing",
    "sweep: a gate sleeping past the run timeout is killed, excluded as failed, and no process of its group survives",
    "plant held: H-PD-16",
    "sweep: a set-up that fails is exit 2 `the sweep could not start`, no traceback, no record, no worktree and no temporary directory left",
    "plant held: H-A-RF7",
    "show: a record of the wrong shape (a list, a number, a string, a bad decision, candidates, passes or peak, not JSON) is exit 2, no traceback",
    "plant held: H-A-RF11",
    "signal 15 sent to the sweep: exit 143, the gate's `sleep` is dead, no worktree and no temporary directory is left",
    "plant held: H-A-RF1",
    "signal 1 sent to the sweep: exit 129, the gate's `sleep` is dead, no worktree and no temporary directory is left",
    "sweep: a 1.8-second budget on a slow gate stops with `incomplete: budget` and no recommendation",
    "sweep: a slow first run (1.5 s against 0.1 s) is the discarded warm-up: it is in the record as such and in no median or spread (a host stall of 0.5 s in a "
    "0.1 s run is run once more)",
    "sweep: an SDR_TEST_WORKERS already in the person's environment never reaches a `default` run (the warm-up and every default pass read `unset`)",
    "plant held: H-A-RF3b",
    "sweep: it runs the MAIN branch's tree even when HEAD is another branch (every run read `main`, none `other`)",
    "sweep: a 1.8-second budget cuts a 3-second warm-up short: it is not timed and nothing is recorded",
) + tuple("plan: %s %s is exit 2, a number above 0 and finite is required" % fv for fv in (
    ("--run-timeout-s", "nan"), ("--run-timeout-s", "inf"), ("--run-timeout-s", "0"), ("--run-timeout-s", "-1"),
    ("--budget-min", "nan"), ("--budget-min", "inf"), ("--budget-min", "-2"), ("--run-timeout-s", "1e999"))) + (
    "sweep: a budget-aborted sweep keeps the complete workers.json byte for byte and writes the aborted one beside it",
    "plant held: H-A-RF8",
    "prior_is_complete: a corrupt record counts as finished (never overwritten), an absent one and an incomplete one do not; `show` of a corrupt one is exit 2 "
    "naming it",
    "show: still shows the complete record, and says an incomplete sweep exists beside it",
    "sweep: with no earlier record the aborted sweep is written to workers.json, marked not complete",
    "sweep: a failed warm-up is named with its output, the sweep stops with no recommendation, and the row stays in the record",
    "sweep: a failing gate printing 200 MB leaves the parent's peak resident set below 100 MB (TARGET bound)",
    "plant held: H-PD-19",
    "sweep: a run killed by a 64M cap is `killed`, never timed as a slow pass",
    "plant held: H-PD-20",
)


def _selftest(t, fx, tmp):
    py = sys.executable
    # ---- decide(): a pure function, table cases
    def runs(table):
        out = []
        for c, secs in table.items():
            out += [{"candidate": c, "seconds": s, "ok": True, "noisy": False, "load": [1.0, 2.0]} for s in secs]
        return out
    d = decide(runs({"default": [10.0, 10.2, 10.1, 10.15, 10.05, 10.12, 10.08], 2: [5.1, 5.0, 5.05, 5.02, 5.08, 4.98, 5.04], 4: [2.6, 2.5, 2.55, 2.52, 2.58, 2.48, 2.54], 8: [1.4, 1.3, 1.35, 1.33, 1.37, 1.31, 1.36], 16: [1.3, 1.4, 1.35, 1.37, 1.32, 1.38, 1.34]}))
    t.case("decide: rising then a plateau suggests the SMALLEST candidate within 90 percent of the best, never the largest",
           d["verdict"] == "suggestion" and d["suggestion"] == 8 and "UNMEASURED elsewhere" in d["text"], str(d))
    d = decide(runs({"default": [4.0, 4.3, 4.15, 4.2, 4.1, 4.25, 4.05], 2: [4.1, 4.4, 4.25, 4.3, 4.2, 4.35, 4.15], 4: [3.9, 4.2, 4.05, 4.1, 4.0, 4.15, 3.95]}))
    t.case("decide: medians inside the spread are a tie, no suggestion", d["verdict"] == "tie" and d["suggestion"] is None
           and "keep the runner's default" in d["text"] and "$SDR_TEST_WORKERS" in d["text"], str(d))
    t.plant("H-PD-18", d["verdict"] == "tie")
    base4 = [3.9, 4.0, 4.0, 4.1, 3.95, 4.05, 4.0]
    unc = decide(runs({"default": base4, 2: base4}))["uncertainty"]  # the largest spread over the square root of 7 passes
    for factor, want in ((0.99, "tie"), (1.01, "no-recommendation")):
        gap = TIE_SE * unc * factor
        d = decide(runs({"default": base4, 2: [x - gap for x in base4]}))
        t.case("decide: a gap %s the tie limit (%g times the noise) is %s" % ("under" if factor < 1 else "over", TIE_SE, want),
               d["verdict"] == want and d["suggestion"] is None, str(d))
    d = decide(runs({"default": [10.0] * 7, 8: [1.4] * 7, 16: [1.3] * 7}))
    t.case("decide: the pick is the smallest candidate within 90 percent of the BEST, not the best itself", d["suggestion"] == 8, str(d))
    d = decide(runs({"default": [4.0] * 7, 2: [3.0] * 7, 4: [3.2, 3.8, 3.5, 3.5, 3.4, 3.6, 3.5]}))
    t.case("decide: a noisy candidate (spread wider than the gap to the others) cannot win by luck",
           d["verdict"] == "tie" or d["suggestion"] != 4, str(d))
    d = decide(runs({"default": [4.0], 2: [2.0, 2.1, 2.05]}))
    t.case("decide: a candidate with a single good pass is no recommendation, not a suggestion", d["verdict"] == "no-recommendation" and d["suggestion"] is None, str(d))
    d = decide(runs({"default": [10.0, 10.2], 2: [5.1, 5.0], 4: [2.6, 2.5]}))
    t.case("decide: two passes per candidate are too few to recommend, however clear the gap", d["verdict"] == "no-recommendation"
           and d["suggestion"] is None and "fewer than 7 good passes" in d["text"], str(d))
    d = decide(runs({"default": [10.0, 10.2, 10.1], 2: [5.1, 5.0, 5.05], 4: [2.6, 2.5, 2.55]}))
    t.case("decide: three passes per candidate are too few to recommend, however clear the gap: `not enough passes to recommend`", d["verdict"] == "no-recommendation"
           and d["suggestion"] is None and "not enough passes to recommend" in d["text"], str(d))
    t.plant("H-F3-R2F3d", d["verdict"] == "no-recommendation" and d["suggestion"] is None)
    d = decide(runs({"default": [10.0, 10.2, 10.1, 10.05, 10.15, 10.12], 2: [5.1, 5.0, 5.05, 5.02, 5.08, 4.98], 4: [2.6, 2.5, 2.55, 2.52, 2.58, 2.48]}))
    d7 = decide(runs({"default": [10.0, 10.2, 10.1, 10.05, 10.15, 10.12, 10.08], 2: [5.1, 5.0, 5.05, 5.02, 5.08, 4.98, 5.04], 4: [2.6, 2.5, 2.55, 2.52, 2.58, 2.48, 2.54]}))
    t.case("decide: six passes cannot recommend (`fewer than 7 good passes`), the same table with seven can", d["verdict"] == "no-recommendation" and d["suggestion"] is None
           and "fewer than 7 good passes" in d["text"] and d7["verdict"] == "suggestion" and d7["suggestion"] == 4, str(d) + str(d7))
    t.plant("H-F4-R2F1d", d["suggestion"] is None and d7["suggestion"] == 4)
    # the spread of one candidate is the larger of its SAMPLE standard deviation (n - 1) and half its range: numbers worked by hand
    d = decide(runs({"default": [4.0] * 6 + [6.0], 2: [4.0] * 7}))
    t.case("decide: one slow run among seven makes the spread half the range (1.0), not the standard deviation (0.756)",
           d["spread"] == 1.0 and d["uncertainty"] == round(1.0 / math.sqrt(7), 4), str(d))
    d = decide(runs({"default": [1.0] * 3 + [3.0] * 4, 2: [1.0] * 7}))
    t.case("decide: two clumps of three and four give the SAMPLE standard deviation (1.069: n - 1; the population one, 0.990, is under half the range)",
           d["spread"] == 1.069, str(d))
    t.plant("H-F4-R2F1e", d["spread"] == 1.069)
    # ... and each part of that spread decides a verdict, at a gap built from 5 times the noise, between the tie limit and the suggestion limit
    g = 5.2 * 1.0 / math.sqrt(7)
    d = decide(runs({"default": [4.0] * 6 + [6.0], 2: [4.0 - g] * 7}))
    t.case("decide: a gap of 5.2 times a noise made by half the range is no recommendation (the standard deviation alone would have recommended)",
           d["verdict"] == "no-recommendation" and d["suggestion"] is None, str(d))
    t.plant("H-F4-R2F1f", d["verdict"] == "no-recommendation")
    sd = statistics.stdev([1.0] * 3 + [3.0] * 4)
    g = 5.3 * sd / math.sqrt(7)
    mean_default = (10.0 * 3 + 12.0 * 4) / 7
    d = decide(runs({"default": [10.0] * 3 + [12.0] * 4, 2: [mean_default - g] * 7}))
    t.case("decide: a gap of 5.3 times a noise made by the sample standard deviation is no recommendation (the population one would have recommended)",
           d["verdict"] == "no-recommendation" and d["suggestion"] is None, str(d))
    t.plant("H-F4-R2F1g", d["verdict"] == "no-recommendation")
    # the noise is divided by the root of the FEWEST passes of any candidate (not the most)
    wide = [4.0, 4.1] * 5
    sd10 = statistics.stdev(wide)
    g = 5.0 * sd10 / math.sqrt(7)
    d = decide(runs({"default": wide, 2: [statistics.mean(wide) - g] * 7}))
    t.case("decide: candidates of 10 and 7 passes are judged by 7 (a gap of 5.0 times the noise of 7 passes is no recommendation; 10 would have recommended)",
           d["verdict"] == "no-recommendation" and d["suggestion"] is None and d["uncertainty"] == round(sd10 / math.sqrt(7), 4), str(d))
    t.plant("H-F4-R2F1h", d["verdict"] == "no-recommendation")
    # the default guard: the pick must beat the runner's default by more than the noise, by the median AND by the mean
    d = decide(runs({"default": [4.25, 4.75] + [4.5] * 5, 2: [3.75, 4.25] + [4.0] * 5, 4: [9.0] * 7}))
    t.case("decide: a pick not faster than the runner's default by more than 5.5 times the noise leaves the default (a third, slow candidate does not change that)",
           d["verdict"] == "no-recommendation" and d["suggestion"] is None and "not faster than the runner's default" in d["text"], str(d))
    t.plant("H-F4-R2F1i", d["verdict"] == "no-recommendation" and d["suggestion"] is None)
    d = decide(runs({"default": [4.0] * 3 + [5.0] * 4, 2: [3.7] * 7, 4: [12.0] * 7}))
    t.case("decide: the default guard takes the SMALLER of the median and the mean gap (the median gap alone is past the limit, the mean gap is not)",
           d["verdict"] == "no-recommendation" and d["suggestion"] is None and "not faster than the runner's default" in d["text"], str(d))
    t.plant("H-F4-R2F1j", d["verdict"] == "no-recommendation" and d["suggestion"] is None)
    gap = (TIE_SE + SUGGEST_SE) / 2.0 * unc  # past the tie limit, short of the suggestion limit
    d = decide(runs({"default": base4, 2: [x - gap for x in base4]}))
    t.case("decide: a gap past the tie limit but not past the suggestion limit is no recommendation", d["verdict"] == "no-recommendation"
           and d["suggestion"] is None and "times the noise" in d["text"] and "cannot be told from noise" in d["text"], str(d))
    t.plant("H-A-RF2", d["verdict"] != "suggestion")
    r = runs({"default": [4.0, 4.1, 4.05, 4.07, 4.03, 4.09, 4.02], 2: [2.0, 2.1, 2.05, 2.04, 2.02, 2.08, 2.01], 8: [1.0] * 7})
    r.append({"candidate": 8, "seconds": 0.1, "ok": False, "noisy": False, "load": [1.0, 1.0]})
    d = decide(r)
    t.case("decide: a candidate with a failed run is excluded and named, the others are still decided",
           d["excluded"] == [8] and d["verdict"] == "suggestion" and d["suggestion"] == 2, str(d))
    d = decide(runs({"default": [4.0, 4.1, 4.05, 4.07, 4.03, 4.09, 4.02]}))
    t.case("decide: one candidate is no comparison", d["verdict"] == "no-recommendation")
    noisy = runs({"default": [4.0, 4.1, 4.05, 4.07, 4.03, 4.09, 4.02], 2: [2.0, 2.1, 2.05, 2.04, 2.02, 2.08, 2.01]})
    for x in noisy:
        x["noisy"] = True
    t.case("decide: noisy runs are counted and the count is kept", decide(noisy)["noisy"] == 14)
    dn = decide(noisy)
    t.case("decide: a suggestion that rests on all-noisy runs is withheld: `no recommendation: noisy runs`, the count kept",
           dn["verdict"] == "no-recommendation" and dn["suggestion"] is None and dn["text"].startswith("no recommendation: noisy runs") and dn["noisy"] == 14, str(dn))
    t.plant("H-REV-5a", dn["verdict"] != "suggestion" and dn["text"].startswith("no recommendation: noisy runs"))
    base = {"default": [4.0, 4.1, 4.05, 4.07, 4.03, 4.09, 4.02], 2: [2.0, 2.1, 2.05, 2.04, 2.02, 2.08, 2.01]}
    for who, label in ((2, "the winner"), ("default", "the default")):
        r = runs(base)
        for x in r:
            x["noisy"] = x["noisy"] or x["candidate"] == who
        d = decide(r)
        t.case("decide: every run of %s noisy withholds the suggestion even though the other's runs were quiet" % label,
               d["verdict"] == "no-recommendation" and "noisy runs" in d["text"] and d["noisy"] == 7, str(d))
    r = runs(base)
    r[0]["noisy"] = True  # one noisy run among quiet ones is counted and does not withhold it
    d = decide(r)
    t.case("decide: a suggestion with one noisy run among quiet ones stands, the count is 1", d["verdict"] == "suggestion" and d["noisy"] == 1, str(d))
    # H-F7 (R2F1): a suggestion needs MORE THAN HALF of each decisive candidate's runs quiet, and its middle run quiet
    D7, W7 = base["default"], base[2]
    D8, W8 = D7 + [4.06], W7 + [2.03]

    def flagged(vals, positions):  # the runs at these positions of the SORTED timings are the noisy ones
        order = sorted(range(len(vals)), key=lambda i: vals[i])
        return {order[p] for p in positions}

    def mix(dv, wv, dpos, wpos):
        dn, wn = flagged(dv, dpos), flagged(wv, wpos)
        return ([{"candidate": "default", "seconds": x, "ok": True, "noisy": i in dn, "load": [1.0, 1.0]} for i, x in enumerate(dv)]
                + [{"candidate": 2, "seconds": x, "ok": True, "noisy": i in wn, "load": [1.0, 1.0]} for i, x in enumerate(wv)])
    withheld = lambda d, frag: d["verdict"] == "no-recommendation" and d["suggestion"] is None and d["text"].startswith("no recommendation: noisy runs (" + frag)
    d = decide(mix(D7, W7, range(1, 7), range(1, 7)))
    t.case("decide: 6 of 7 runs noisy for the winner and for the default (12 of 14) withholds the suggestion, `noisy runs (12 of 14`", withheld(d, "12 of 14 runs of 2 and default"), str(d))
    t.plant("H-F7-R2F1a", withheld(d, "12 of 14"))
    d = decide(mix(D7, W7, [], range(1, 7)))
    t.case("decide: ONE quiet run among seven for the winner (the default all quiet) withholds it: the winner's median would rest on the load", withheld(d, "6 of 14"), str(d))
    d = decide(mix(D7, W7, range(1, 7), []))
    t.case("decide: ONE quiet run among seven for the default (the winner all quiet) withholds it", withheld(d, "6 of 14"), str(d))
    d = decide(mix(D8, W8, [0, 1, 6, 7], []))
    t.case("decide: exactly half of the default's 8 runs noisy (the middle ones quiet) is not a majority: withheld, `4 of 16`", withheld(d, "4 of 16"), str(d))
    t.plant("H-F7-R2F1b", withheld(d, "4 of 16"))
    d = decide(mix(D8, W8, [], [0, 1, 6, 7]))
    t.case("decide: exactly half of the winner's 8 runs noisy is withheld too", withheld(d, "4 of 16"), str(d))
    d = decide(mix(D8, W8, [0, 6, 7], [0, 1, 7]))
    t.case("decide: 3 of 8 noisy for each (a majority quiet, the middle runs quiet) stands, the count kept", d["verdict"] == "suggestion" and d["suggestion"] == 2 and d["noisy"] == 6, str(d))
    d = decide(mix(D7, W7, [0, 5, 6], [0, 1, 6]))
    t.case("decide: 3 of 7 noisy for each, the middle run quiet, stands", d["verdict"] == "suggestion" and d["suggestion"] == 2 and d["noisy"] == 6, str(d))
    d = decide(mix(D7, W7, [3], []))
    t.case("decide: ONE noisy run, but the one that carries the default's median, withholds it (a majority quiet is not enough)", withheld(d, "1 of 14") and "middle run" in d["text"], str(d))
    t.plant("H-F7-R2F1c", withheld(d, "1 of 14"))
    d = decide(mix(D7, W7, [], [3]))
    t.case("decide: the same for the winner's median run", withheld(d, "1 of 14"), str(d))
    d = decide(mix(D7, W7, [], []))
    t.case("decide: every run quiet stands, with the load range", d["verdict"] == "suggestion" and d["noisy"] == 0 and "at load 1.0-1.0" in d["text"], str(d))
    r = mix(D7, W7, [], [])
    r += [{"candidate": 4, "seconds": x, "ok": True, "noisy": True, "load": [1.0, 1.0]} for x in (9.0, 9.05, 9.02, 9.04, 9.03, 9.06, 9.01)]
    d = decide(r)
    t.case("decide: a third candidate that is loaded and neither the winner nor the default does not withhold the suggestion", d["verdict"] == "suggestion" and d["suggestion"] == 2, str(d))
    r = mix(D7, W7, [], [])
    r[0]["load"], r[1]["load"] = [float("nan"), float("inf")], [float("-inf"), 1.0]
    d = decide(r)
    t.case("decide: a load that is not a finite number never reaches the printed range", d["verdict"] == "suggestion" and "nan" not in d["text"] and "inf" not in d["text"], str(d))
    # H-F7 (R2F2, R2F7): the CPU count is the shared one, and a nan load is a noisy run
    bgm = _sibling("bench_gate", "bench-gate.py")
    saved = bgm.usable_cpus
    try:
        with os_swapped(sched_getaffinity=lambda _pid: {0, 1}, cpu_count=lambda: 12):
            c_two = cpu_count()
            bgm.usable_cpus = lambda: 7
            c_seven = cpu_count()
    finally:
        bgm.usable_cpus = saved
    t.case("cpu_count: it IS bench-gate's usable_cpus (affinity 2 of 12 gives 2; a replaced usable_cpus gives its own answer), never a second reading", c_two == 2 and c_seven == 7, "%s %s" % (c_two, c_seven))
    t.plant("H-F7-bw-cpucount", c_seven == 7)
    saved_run = sdrlib.run_capped
    try:
        for label, ld, want in (("nan", [float("nan"), 0.1], True), ("exactly the CPU count", [cpu_count(), cpu_count()], False), ("quiet", [0.1, 0.1], False),
                               ("unmeasured (None)", None, False)):  # WINDOWS-PORT-ADDENDUM Revision 14: sdrlib.run_capped's load on native Windows
            sdrlib.run_capped = lambda cmd, cwd, env, cap, timeout_s, log, _ld=ld: {"reading": sdrlib.Reading(sdrlib.EXIT_OK, ""), "rc": 0, "durationS": 1.0, "timedOut": False,
                                                                                   "peakRssKiB": 1, "load": _ld}
            row = one_run(bgm, "true", tmp, "default", "1G", 5, tmp, 0)
            t.case("one_run: a load of %s is %s" % (label, "noisy" if want else "quiet"), row["noisy"] is want and row["ok"] is True, str(row))
            if label == "nan":
                t.plant("H-F7-R2F7b", row["noisy"] is True)
    finally:
        sdrlib.run_capped = saved_run
    # H-F7 (R2F5): a state file that is a FIFO or a directory is refused, never waited for
    def fast(argv):
        import subprocess
        try:
            p = subprocess.run([sys.executable, os.path.abspath(__file__)] + argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=10)
            return p.returncode, p.stdout.decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            return None, "hung after 10 s"
    for kind in ("fifo", "directory"):
        if kind == "fifo" and any([sdrlib.posix_only("fifo", name) for name in (  # memo 1.2: fifos (a list, so every name says it)
                "show: a workers.json that is a fifo is exit 2, not a regular file, no traceback, and nothing is waited for", "plant held: H-F7-R2F5c",
                "prior_is_complete: a fifo is treated as a finished record (never overwritten), not waited for",
                "plan: a --config that is a fifo is exit 2, no traceback, nothing is waited for")]):
            continue
        d = os.path.join(tmp, "f7-%s" % kind)
        os.makedirs(d)
        (os.mkfifo if kind == "fifo" else os.mkdir)(os.path.join(d, RECORD))
        rc, out = fast(["show", "--state-dir", d])
        t.case("show: a workers.json that is a %s is exit 2, not a regular file, no traceback, and nothing is waited for" % kind,
               rc == 2 and "not a regular file" in out and "Traceback" not in out, "%s %s" % (rc, out))
        if kind == "fifo":
            t.plant("H-F7-R2F5c", rc == 2 and "not a regular file" in out)
        box = []
        th = threading.Thread(target=lambda: box.append(prior_is_complete(os.path.join(d, RECORD))), daemon=True)  # a blocked open cannot be interrupted: wait 10 s at most
        th.start()
        th.join(10)
        pic = box[0] if box else "hung"
        t.case("prior_is_complete: a %s is treated as a finished record (never overwritten), not waited for" % kind, pic is True)
        cfgp = os.path.join(d, "cfg.json")
        os.mkfifo(cfgp) if kind == "fifo" else os.mkdir(cfgp)
        rc, out = fast(["plan", "--root", tmp, "--config", cfgp, "--run-timeout-s", "5", "--budget-min", "1", "--cap", "1G"])
        t.case("plan: a --config that is a %s is exit 2, no traceback, nothing is waited for" % kind, rc == 2 and "not a regular file" in out and "Traceback" not in out, "%s %s" % (rc, out))
    # a timing that is not a finite number above 0 is a refusal, never an exception, and never a decision
    good = runs({"default": [10.0, 10.2, 10.1], 2: [5.1, 5.0, 5.05]})
    for label, bad in (("NaN", float("nan")), ("infinity", float("inf")), ("negative", -1.0), ("zero", 0.0), ("a string", "3"), ("None", None), ("a boolean", True)):
        r = [dict(x) for x in good]
        r[0]["seconds"] = bad
        try:
            d = decide(r)
        except Exception as exc:  # the point of the case
            d = {"verdict": "raised %s" % type(exc).__name__, "suggestion": "x"}
        t.case("decide: a %s timing is `refused`, no suggestion, no exception" % label, d["verdict"] == "refused" and d["suggestion"] is None and "finite number above 0" in d["text"], str(d))
        if label == "NaN":
            t.plant("H-A-R2F6", d["verdict"] == "refused" and d["suggestion"] is None)
    r = [dict(x) for x in good]
    r.append({"candidate": 4, "seconds": float("nan"), "ok": False, "noisy": False, "load": [1.0, 1.0]})
    d = decide(r)
    t.case("decide: a NaN on a run that FAILED is only an excluded candidate (its timing is never read)", d["verdict"] != "refused" and d["excluded"] == [4], str(d))
    for label, bad in (("None", None), ("a string", "x"), ("a list of numbers", [1, 2]), ("a run that is not a record", [5]), ("an unknown candidate", [{"candidate": "wide", "ok": True, "seconds": 1.0}]),
                       ("a zero candidate", [{"candidate": 0, "ok": True, "seconds": 1.0}]), ("a run with no ok", [{"candidate": 2, "seconds": 1.0}])):
        try:
            d = decide(bad)
        except Exception as exc:
            d = {"verdict": "raised %s" % type(exc).__name__}
        t.case("decide: %s is `refused`, never an exception" % label, d["verdict"] == "refused", str(d))
    # the rule must not recommend from noise: a seeded simulation, no processes (n = 600 trials per case, noise only)
    rnd = random.Random(20261117)

    def trial(means, passes, sd_frac):
        sim = []
        for c, m in means.items():
            sim += [{"candidate": c, "seconds": max(0.001, rnd.gauss(m, m * sd_frac)), "ok": True, "noisy": False, "load": [1.0, 1.0]} for _ in range(passes)]
        return decide(sim)
    same = {"default": 10.0, 2: 10.0, 4: 10.0, 8: 10.0}
    n_trials = 600
    for passes in (7, 8, 10):
        for sd_frac in (0.05, 0.1, 0.2):
            made = [trial(same, passes, sd_frac)["verdict"] for _ in range(n_trials)]
            t.case("decide: four identical candidates, %d passes, noise sd %d percent: a suggestion in under 2 percent of %d trials (got %.2f percent)"
                   % (passes, round(100 * sd_frac), n_trials, 100.0 * made.count("suggestion") / n_trials), made.count("suggestion") < 0.02 * n_trials)
    rates = [trial(same, 7, 0.1)["verdict"] for _ in range(n_trials)]
    t.plant("H-A-RF2", rates.count("suggestion") < 0.02 * n_trials and all(trial(same, 8, 0.2)["verdict"] != "suggestion" for _ in range(50)))
    real = {"default": 10.0, 2: 5.0, 4: 2.6, 8: 1.4}
    made = [trial(real, 7, 0.05) for _ in range(n_trials)]
    t.case("decide: a real effect (10 s falling to 1.4 s) is still recognised in at least 95 percent of %d trials, and it is the right candidate" % n_trials,
           sum(1 for d in made if d["verdict"] == "suggestion" and d["suggestion"] == 8) >= 0.95 * n_trials,
           str([d["verdict"] for d in made[:5]]))
    _simulation(t)
    t.case("candidates: the default list is `default` then threads/4, /3, /2 rounded up; `default,2,2,x` is refused",
           parse_candidates(None, 32) == ["default", 8, 11, 16] and parse_candidates("default,2,2,4", 32) == ["default", 2, 4]
           and all(_raises(parse_candidates, bad, 32) for bad in ("x", "0", "-1", "2.5", "")))
    saved_eff = globals()["effective_cpus"]
    globals()["effective_cpus"] = lambda: 2.0
    try:
        wired = prepare(build_parser().parse_args(["plan", "--root", ".", "--run-timeout-s", "5", "--budget-min", "1", "--cap", "1G"]))["cands"]
    finally:
        globals()["effective_cpus"] = saved_eff
    t.case("candidates: with no --candidates the list is counted on the EFFECTIVE cpus (a quota of 2 gives default, 1), not on the threads", wired == ["default", 1], str(wired))
    t.plant("H-A-RF10", wired == ["default", 1])
    t.case("pass order: pass i rotates the list by i; N counts the warm-up", pass_order(["default", 2, 4], 3) == [["default", 2, 4], [2, 4, "default"],
           [4, "default", 2]] and run_count(["default", 2, 4], 3) == 10)

    t.case("candidates: a thirteenth candidate, a value above %d, a number with an exponent or non-ASCII digits are refused" % MAX_WORKERS,
           all(_raises(parse_candidates, bad, 32) for bad in (",".join(str(i) for i in range(1, MAX_CANDIDATES + 2)), "1025", "1e3", "\u0664", "99999999999999999999"))
           and len(parse_candidates(",".join(str(i) for i in range(1, MAX_CANDIDATES + 1)), 32)) == MAX_CANDIDATES
           and parse_candidates(str(MAX_WORKERS), 32) == [MAX_WORKERS])

    # ---- plan: prints, runs nothing
    marker = os.path.join(tmp, "marker.txt")
    scal = _project(tmp, "scaling", "%s %s 1.6 %s" % (py, os.path.join(fx, "fake-gate-scaling.py"), marker))
    rc, out = plain_run(["plan"] + _flags(scal, "default,2,4,8,16", 2, "20", "5", "2G"))
    t.case("plan: prints the command, the pass orders, N, W and the phrase, runs nothing, exits 0",
           rc == 0 and "N = 5 candidates * 2 passes + 1 = 11" in out and "W = 11 * 20 s / 60 = 3.7 minutes" in out
           and "pass 2 order: 2, 4, 8, 16, default" in out and "type: run 11 gate runs, at most 3.7 minutes" in out
           and not os.path.exists(marker), out)
    rc, out = plain_run(["plan", "--root", scal, "--candidates", "default,2", "--run-timeout-s", "20", "--budget-min", "5", "--cap", "2G"])
    t.case("plan: with no --passes it plans 7 passes (the least that can recommend): N = 2 candidates * 7 passes + 1 = 15",
           rc == 0 and "N = 2 candidates * 7 passes + 1 = 15" in out and DEFAULT_PASSES == GOOD_PASSES == 7, out)
    t.plant("H-F4-R2F1k", "N = 2 candidates * 7 passes + 1 = 15" in out)
    bounded = []
    for flag, val in (("--passes", "0"), ("--passes", "-3"), ("--passes", str(MAX_PASSES + 1)), ("--passes", "1000"),
                      ("--candidates", ",".join(str(i) for i in range(1, MAX_CANDIDATES + 2))), ("--candidates", "1025")):
        argv = _flags(scal, "default,2", 2)
        argv[argv.index(flag if flag in argv else "--candidates") + 1] = val
        rc, out = plain_run(["plan"] + argv)
        bounded.append(rc == 2 and "Traceback" not in out and not os.path.exists(marker))
    rc, out = plain_run(["plan"] + _flags(scal, ",".join(str(i) for i in range(1, MAX_CANDIDATES + 1)), MAX_PASSES))
    t.case("plan: --passes 0, -3, %d, 1000 and 13 candidates or one above %d are exit 2, no traceback; %d passes and %d candidates are the limit and pass"
           % (MAX_PASSES + 1, MAX_WORKERS, MAX_PASSES, MAX_CANDIDATES), all(bounded) and rc == 0 and ("= %d" % (MAX_CANDIDATES * MAX_PASSES + 1)) in out, str(bounded) + out)
    t.plant("H-A-RF9", all(bounded))
    # numbers written with `_`, spaces or non-ASCII digits are not numbers (Python's int() and float() take `1_0` as 10)
    underscore = {}
    for flag, val in (("--passes", "1_0"), ("--passes", " 4"), ("--passes", "\u0664"), ("--run-timeout-s", "2_0"), ("--run-timeout-s", " 20"),
                      ("--budget-min", "1_0"), ("--budget-min", "5 "), ("--run-timeout-s", "\u0662\u0660")):
        argv = _flags(scal, "default,2", 4)
        argv[argv.index(flag) + 1] = val
        rc, out = plain_run(["plan"] + argv)
        underscore[(flag, val)] = rc == 2 and "Traceback" not in out and "N = " not in out and not os.path.exists(marker)
        t.case("plan: %s %r is exit 2 and plans nothing" % (flag, val), underscore[(flag, val)], out[-200:])
    t.plant("H-F3-R2F4f", underscore[("--passes", "1_0")])
    t.plant("H-F3-R2F4g", underscore[("--run-timeout-s", "2_0")] and underscore[("--budget-min", "1_0")])
    # ---- the terminal refusal, before anything else
    rc, out = plain_run(["run"] + _flags(scal, "default,2", 2))
    t.case("run: stdin and stdout not a terminal is exit 2 `refused: ... terminal`, and the fake gate never ran",
           rc == 2 and re.search(r"refused: a terminal is required", out) is not None and not os.path.exists(marker), out)
    t.plant("H-PD-13", rc == 2 and not os.path.exists(marker))
    rc, out = plain_run(["run", "--root", scal])
    t.case("run: the terminal refusal comes before the missing-flag check", rc == 2 and "a terminal is required" in out, out)
    # a terminal on one side only is not a person at a terminal: stdin piped with stdout a terminal, and the other way round
    right = phrase(run_count(["default", 2], 1), 20)
    # memo 1.2 (bench-workers' pty_run and half_tty_run rows): on native Windows these cases and their plant say NOT RUN under their Linux names
    pty_cases_a = ["run: %s, even with the right phrase on stdin, is exit 2 `a terminal is required` and the gate never ran" % label
                   for label in ("stdin piped, stdout a terminal", "stdin a terminal, stdout piped")] + ["plant held: H-A-RF3"]
    pty_cases_a += ["run: %s (%r) is exit 2 `not the phrase` and no gate ran" % (label, typed) for label, typed in (
        ("a wrong N", right.replace("run 3 ", "run 4 ")), ("a wrong W", right.replace("at most 1 ", "at most 2 ")), ("the word run alone", "run"),
        ("a phrase that merely starts with run", "run it, please"), ("the right phrase with a word after it", right + " now"),
        ("the right phrase in capitals", right.upper()), ("an empty line", ""))]
    if not any([sdrlib.posix_only("pty", name) for name in pty_cases_a]):
        for label, stdin_tty, stdout_tty in (("stdin piped, stdout a terminal", False, True), ("stdin a terminal, stdout piped", True, False)):
            rc, out = half_tty_run(["run"] + _flags(scal, "default,2", 1), stdin_tty, stdout_tty, right)
            t.case("run: %s, even with the right phrase on stdin, is exit 2 `a terminal is required` and the gate never ran" % label,
                   rc == 2 and "a terminal is required" in out and not os.path.exists(marker), "rc %s\n%s" % (rc, out))
        t.plant("H-A-RF3", rc == 2 and not os.path.exists(marker))
        # the phrase is exact: a wrong N, a wrong W, the word `run` alone, the phrase with something after it, a different case
        flags1 = _flags(scal, "default,2", 1)
        assert right == "run 3 gate runs, at most 1 minutes", right
        for label, typed in (("a wrong N", right.replace("run 3 ", "run 4 ")), ("a wrong W", right.replace("at most 1 ", "at most 2 ")),
                             ("the word run alone", "run"), ("a phrase that merely starts with run", "run it, please"),
                             ("the right phrase with a word after it", right + " now"), ("the right phrase in capitals", right.upper()),
                             ("an empty line", "")):
            rc, out, _ = pty_run(["run"] + flags1, typed=typed)
            t.case("run: %s (%r) is exit 2 `not the phrase` and no gate ran" % (label, typed), rc == 2 and "not the phrase" in out and not os.path.exists(marker), out)
        t.plant("H-A-RF3", rc == 2 and not os.path.exists(marker))
    # the kernel's rule: a signal death is `killed` (code 2, not ok) with a cap AND with none, even from a library that read it as a plain failure;
    # a plain exit 1 is code 1 and not ok; an exit 0 is ok. A sweep row never turns a kill into a slow or a failed pass, or into an ok.
    bgm = _sibling("bench_gate", "bench-gate.py")
    saved_rc = sdrlib.run_capped
    box = {"rc": -15, "plain": False}
    sdrlib.run_capped = lambda cmd, cwd, env, cap, timeout_s, log_path: dict(
        saved_rc("true", cwd, env, None, timeout_s, log_path), rc=box["rc"], timedOut=False,
        reading=(sdrlib.Reading(sdrlib.EXIT_OK, "ok") if box["plain"] == "ok" else sdrlib.Reading(sdrlib.EXIT_REFUSED, "exit %s" % box["rc"])) if box["plain"]
        else sdrlib.read_rc(box["rc"], "command"))
    rows = {}
    try:
        for rc_, plain_ in ((-15, False), (143, False), (-15, True), (-15, "ok"), (1, False), (0, False)):
            box.update(rc=rc_, plain=plain_)
            for cap_ in (None, "64M"):
                rows[(rc_, plain_, cap_)] = one_run(bgm, "x", tmp, "default", cap_, 5, tmp, 0)
    finally:
        sdrlib.run_capped = saved_rc
    sig_rows = [rows[(rc_, p_, c_)] for rc_, p_ in ((-15, False), (143, False), (-15, True), (-15, "ok")) for c_ in (None, "64M")]
    row_ok = all(r["code"] == 2 and not r["ok"] and "killed" in r["reason"] for r in sig_rows)
    row_plain_ok = all(rows[(1, False, c_)]["code"] == 1 and not rows[(1, False, c_)]["ok"] and rows[(0, False, c_)]["ok"] and rows[(0, False, c_)]["code"] == 0
                       for c_ in (None, "64M"))
    t.case("sweep row: a signal death (-15, 143) is `killed` (code 2, not ok) with a cap and with none, even from a library that read it as a plain failure or as ok; a plain exit 1 is code 1 and an exit 0 is ok",
           row_ok and row_plain_ok, str(rows))
    t.plant("H-A-RF12", row_ok and row_plain_ok)
    # ---- the checks that need a terminal (a real pty)
    pty_cases_b = ["run: a wrong typed phrase is exit 2 and no gate ran"] + ["run: %s missing is exit 2, nothing runs" % flag for flag in ("--cap", "--run-timeout-s", "--budget-min")]
    pty_cases_b += ["run: --cap none is exit 2", "plant held: H-PD-14", "run: with no enforcer it is exit 2 `cap-unenforceable`, never uncapped", "plant held: H-PD-15"]
    pty_cases_b += ["run: --cap %r is exit 2, refused naming the cap, and no gate ran" % badcap for badcap in ("0", "0G", "4G\n", "\u0664G", "lots")]
    pty_cases_b += ["plant held: H-A-RF6", "run: an unconfirmed gate is refused"]
    if not any([sdrlib.posix_only("pty", name) for name in pty_cases_b]):  # memo 1.2: pty_run
        rc, out, _ = pty_run(["run"] + _flags(scal, "default,2", 1), typed="yes please")
        t.case("run: a wrong typed phrase is exit 2 and no gate ran", rc == 2 and "not the phrase" in out and not os.path.exists(marker), out)
        for flag in ("--cap", "--run-timeout-s", "--budget-min"):
            argv = _flags(scal, "default,2", 1)
            i = argv.index(flag)
            del argv[i:i + 2]
            rc, out, _ = pty_run(["run"] + argv)
            t.case("run: %s missing is exit 2, nothing runs" % flag, rc == 2 and flag in out and not os.path.exists(marker), out)
        rc, out, _ = pty_run(["run"] + _flags(scal, "default,2", 1, cap="none"))
        t.case("run: --cap none is exit 2", rc == 2 and "--cap none is refused" in out and not os.path.exists(marker), out)
        t.plant("H-PD-14", rc == 2 and not os.path.exists(marker))
        bindir = os.path.join(tmp, "only-git")
        os.makedirs(bindir)
        os.symlink(shutil.which("git"), os.path.join(bindir, "git"))
        nopath = dict(os.environ, PATH=bindir)
        rc, out, _ = pty_run(["run"] + _flags(scal, "default,2", 1), env=nopath)
        t.case("run: with no enforcer it is exit 2 `cap-unenforceable`, never uncapped", rc == 2 and "cap-unenforceable" in out and not os.path.exists(marker), out)
        t.plant("H-PD-15", rc == 2 and not os.path.exists(marker))
        for badcap in ("0", "0G", "4G\n", "\u0664G", "lots"):
            rc, out, _ = pty_run(["run"] + _flags(scal, "default,2", 1, cap=badcap), typed=right)
            t.case("run: --cap %r is exit 2, refused naming the cap, and no gate ran" % badcap, rc == 2 and "refused: --cap" in out
                   and not os.path.exists(marker), out)
        t.plant("H-A-RF6", rc == 2 and not os.path.exists(marker))
        unconf = _project(tmp, "unconfirmed", "true")
        with open(os.path.join(unconf, "pipeline.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump({"confirmed": False, "gate": "true"}, f)
        rc, out, _ = pty_run(["run"] + _flags(unconf, "default,2", 1, cap="1G") + ["--config", os.path.join(unconf, "pipeline.json")])
        t.case("run: an unconfirmed gate is refused", rc == 1 and "the gate is not confirmed" in out, out)

    # item 3 review m1: the sweep group's names that need no pty, as every-OS twins run here (the originals stay in the sweep group below)
    nopty = " (a project made without a pty)"
    for flag, val in (("--run-timeout-s", "nan"), ("--run-timeout-s", "inf"), ("--run-timeout-s", "0"), ("--run-timeout-s", "-1"),
                      ("--budget-min", "nan"), ("--budget-min", "inf"), ("--budget-min", "-2"), ("--run-timeout-s", "1e999")):
        argv = _flags(scal, "default,2", 3)
        argv[argv.index(flag) + 1] = val
        rc, out = plain_run(["plan"] + argv)
        t.case("plan: %s %s is exit 2, a number above 0 and finite is required" % (flag, val) + nopty, rc == 2 and "finite number above 0" in out and "Traceback" not in out, out)
    wrong = []
    for label, doc in (("a list", "[]"), ("a number", "7"), ("a string", '"x"'), ("decision a number", '{"decision": 5}'),
                       ("decision without a verdict", '{"decision": {"text": "t"}}'),
                       ("candidates a string", '{"id": "i", "passes": 3, "candidates": "default", "decision": {"verdict": "tie", "text": "t"}}'),
                       ("passes a string", '{"id": "i", "passes": "3", "candidates": ["default"], "decision": {"verdict": "tie", "text": "t"}}'),
                       ("peak a string", '{"id": "i", "passes": 3, "peakKiB": "big", "candidates": ["default"], "decision": {"verdict": "tie", "text": "t"}}'),
                       ("{not json", "{not json")):
        sd = os.path.join(tmp, "show-nopty-%d" % len(wrong))
        os.makedirs(sd)
        with open(os.path.join(sd, RECORD), "w", encoding="utf-8", newline="\n") as f:
            f.write(doc)
        rc, out = plain_run(["show", "--root", scal, "--state-dir", sd])
        wrong.append(rc == 2 and "Traceback" not in out and (RECORD in out))
    t.case("show: a record of the wrong shape (a list, a number, a string, a bad decision, candidates, passes or peak, not JSON) is exit 2, no traceback" + nopty,
           all(wrong), str(wrong))
    t.plant("H-A-RF11" + nopty, all(wrong))
    corrupt_dir = os.path.join(tmp, "corrupt-state-nopty")
    os.makedirs(corrupt_dir)
    corrupt = os.path.join(corrupt_dir, RECORD)
    with open(corrupt, "w", encoding="utf-8", newline="\n") as f:
        f.write("{not json")
    rc_c, out_c = plain_run(["show", "--state-dir", corrupt_dir])
    t.case("prior_is_complete: a corrupt record counts as finished (never overwritten), an absent one and an incomplete one do not; `show` of a corrupt one is exit 2 naming it"
           + nopty, prior_is_complete(corrupt) is True and prior_is_complete(os.path.join(corrupt_dir, "absent.json")) is False and rc_c == 2 and RECORD in out_c
           and "Traceback" not in out_c, "%s %s" % (rc_c, out_c))
    # ---- the sweeps, each on a throwaway repository of its own
    if any([sdrlib.posix_only("pty", name) for name in SWEEP_PTY_CASES]):  # addendum D.7: every sweep runs through pty_run, so on native Windows each name
        return                                                              # says NOT RUN (pty), one line per name, before the enforcer test
    enforcer = sdrlib.find_enforcer() is not None
    n_scal = run_count(["default", 2, 4, 8, 16], DEFAULT_PASSES)
    phrase_scal = phrase(n_scal, 30)
    scaling = {}

    def scaling_attempt():
        """One sweep on a fresh project: the logic of the sweep (exit, record, git state) is judged apart from the one timing fact (the suggestion is 8 or 16)."""
        k = scaling["n"] = scaling.get("n", 0) + 1
        mk = os.path.join(tmp, "marker-%d.txt" % k)
        repo = _project(tmp, "scaling-%d" % k, "%s %s 1.6 %s" % (py, os.path.join(fx, "fake-gate-scaling.py"), mk))
        rc_, out_, _p = pty_run(["run"] + _flags(repo, "default,2,4,8,16", DEFAULT_PASSES, "30", "5", "2G"), typed=phrase_scal)
        rec_ = sdrlib.read_json(os.path.join(sdrlib.store_dir(repo), RECORD))
        scaling.update(repo=repo, marker=mk, rec=rec_, out=out_)
        logic = rc_ == 0 and rec_ is not None and sdrlib.gitq(repo, "status", "--porcelain") == "" and sdrlib.gitq(repo, "worktree", "list").count("\n") == 0
        pick = rec_["decision"].get("suggestion") if rec_ else None
        return logic, pick in (8, 16) and _smallest_within(rec_["decision"]["medians"]) == str(pick), out_ + str(rec_ and rec_["decision"])
    if enforcer:
        t.timed("sweep on the scaling fake: the smallest candidate reaching 90 percent of the best, a record in the git directory, git status clean (a run slowed by the host "
                "withholds the suggestion: that one fact is run once more, the rest is not)", scaling_attempt)
        scal, marker, rec, out = scaling["repo"], scaling["marker"], scaling["rec"], scaling["out"]
        t.case("sweep: the record holds the fingerprint, the gate's sha256, one row per run and a peak", rec and rec["gateSha256"] == hashlib.sha256(
               ("%s %s 1.6 %s" % (py, os.path.join(fx, "fake-gate-scaling.py"), marker)).encode()).hexdigest() and len(rec["runs"]) == n_scal
               and "cpus" in rec["fingerprint"])
        rc2, out2 = plain_run(["show", "--root", scal])
        t.case("show: prints the sweep and the decision", rc2 == 0 and ("suggestion: %s" % rec["decision"]["suggestion"]) in out2, out2)
        runs_seen = open(marker, encoding="utf-8").read().count("run workers=")
        t.case("sweep: ran exactly N = %d gate runs (warm-up included)" % n_scal, runs_seen == n_scal, str(runs_seen))
    else:
        t.skip("sweep on the scaling fake", "find_enforcer() is None here: a sweep never runs uncapped")
    if not enforcer:
        t.skip("the remaining sweeps", "find_enforcer() is None here")
        return
    # the ignoring fake -> no difference, no suggestion
    ignoring = {}

    def ignoring_attempt():
        k = ignoring["n"] = ignoring.get("n", 0) + 1
        repo = _project(tmp, "ignores" if k == 1 else "ignores-%d" % k, "%s %s 0.2" % (py, os.path.join(fx, "fake-gate-ignores.py")))
        rc_, out_, _p = pty_run(["run"] + _flags(repo, "default,2,4", 7, "20", "5", "2G"), typed=phrase(run_count(["default", 2, 4], 7), 20))
        rec_ = sdrlib.read_json(os.path.join(sdrlib.store_dir(repo), RECORD))
        ignoring.update(repo=repo, rec=rec_, out=out_)
        # 0.2 s gates whose three candidates are the same: a host that stalls one of 22 runs can make the medians differ by more than the tie limit
        # (no recommendation, not a suggestion); the logic is a finished sweep with a record, the timing is that the three read as one
        return rc_ == 0 and rec_ is not None, rec_ is not None and rec_["decision"]["verdict"] == "tie" and rec_["decision"]["suggestion"] is None \
            and "check that the gate command reads $SDR_TEST_WORKERS" in out_ and "suggestion:" not in out_, out_
    t.timed("sweep on a gate that ignores the variable: `no difference: keep the runner's default` with the hint, and no suggestion (a host stall that makes the medians differ is run once more)", ignoring_attempt)
    ign, rec, out = ignoring["repo"], ignoring["rec"], ignoring["out"]
    t.plant("H-PD-17", rec is not None and rec["decision"]["suggestion"] is None)
    # fails above 4: N=8 excluded and named
    fl = _project(tmp, "fails", "%s %s 0.4" % (py, os.path.join(fx, "fake-gate-fails-above-4.py")))
    rc, out, _ = pty_run(["run"] + _flags(fl, "default,2,4,8", 3, "20", "5", "2G"), typed=phrase(run_count(["default", 2, 4, 8], 3), 20))
    rec = sdrlib.read_json(os.path.join(sdrlib.store_dir(fl), RECORD))
    t.case("sweep: a candidate that fails (N=8 here) is excluded and named, with no timing",
           "N=8 failed: the gate shares something it does not isolate per worker, or the cap was too low" in out
           and rec and 8 in [x for x in rec["decision"]["excluded"] if x == 8] and "8" not in (rec["decision"].get("medians") or {}), out)
    # a hung gate: killed at the run timeout, excluded, no survivor
    pidfile = os.path.join(tmp, "hung.pid")
    hung = _project(tmp, "hung", "sleep 60 & echo $! > %s; wait" % pidfile)
    rc, out, _ = pty_run(["run"] + _flags(hung, "default,2", 1, "1", "5", "2G"), typed=phrase(run_count(["default", 2], 1), 1))
    child = int(open(pidfile, encoding="utf-8").read().strip()) if os.path.exists(pidfile) else 0
    for _i in range(20):
        if not alive(child):
            break
        time.sleep(0.1)
    t.case("sweep: a gate sleeping past the run timeout is killed, excluded as failed, and no process of its group survives",
           child > 0 and not alive(child) and "FAILED" in out and rc != 0, out)
    t.plant("H-PD-16", child > 0 and not alive(child))
    # a set-up that fails: no traceback, exit 2, nothing recorded, and neither a worktree nor a temporary directory left behind
    badtmp = os.path.join(tmp, "tmp-badsetup")
    os.makedirs(badtmp)
    badrepo = _project(tmp, "badsetup", "true", "echo broken set-up >&2; exit 3")
    rc, out, _ = pty_run(["run"] + _flags(badrepo, "default,2", 3, "20", "5", "2G"), typed=phrase(run_count(["default", 2], 3), 20),
                         env=dict(os.environ, TMPDIR=badtmp))
    t.case("sweep: a set-up that fails is exit 2 `the sweep could not start`, no traceback, no record, no worktree and no temporary directory left",
           rc == 2 and "the sweep could not start" in out and "Traceback" not in out and not os.path.exists(os.path.join(sdrlib.store_dir(badrepo), RECORD))
           and sdrlib.gitq(badrepo, "worktree", "list").count("\n") == 0 and os.listdir(badtmp) == [], "rc %s %s\n%s" % (rc, os.listdir(badtmp), out))
    t.plant("H-A-RF7", rc == 2 and os.listdir(badtmp) == [] and "Traceback" not in out)
    # show refuses a record of the wrong shape
    wrong = []
    for label, doc in (("a list", "[]"), ("a number", "7"), ("a string", '"x"'), ("decision a number", '{"decision": 5}'),
                       ("decision without a verdict", '{"decision": {"text": "t"}}'),
                       ("candidates a string", '{"id": "i", "passes": 3, "candidates": "default", "decision": {"verdict": "tie", "text": "t"}}'),
                       ("passes a string", '{"id": "i", "passes": "3", "candidates": ["default"], "decision": {"verdict": "tie", "text": "t"}}'),
                       ("peak a string", '{"id": "i", "passes": 3, "peakKiB": "big", "candidates": ["default"], "decision": {"verdict": "tie", "text": "t"}}'),
                       ("{not json", "{not json")):
        sd = os.path.join(tmp, "show-%d" % len(wrong))
        os.makedirs(sd)
        with open(os.path.join(sd, RECORD), "w", encoding="utf-8", newline="\n") as f:
            f.write(doc)
        rc, out = plain_run(["show", "--root", scal, "--state-dir", sd])
        wrong.append(rc == 2 and "Traceback" not in out and (RECORD in out))
    t.case("show: a record of the wrong shape (a list, a number, a string, a bad decision, candidates, passes or peak, not JSON) is exit 2, no traceback", all(wrong), str(wrong))
    t.plant("H-A-RF11", all(wrong))
    # a signal sent to the sweep: the gate's children die, the exit is 128+signal, the worktree and the temporary directories are gone
    for sig in (signal.SIGTERM, signal.SIGHUP):
        sigpid = os.path.join(tmp, "sig-%d.pid" % sig)
        sigtmp = os.path.join(tmp, "tmp-%d" % sig)
        os.makedirs(sigtmp)
        sigrepo = _project(tmp, "sig%d" % sig, "sleep 8 & echo $! > %s; wait" % sigpid)

        def hit(pid, sig=sig, sigpid=sigpid):
            if os.path.exists(sigpid) and open(sigpid, encoding="utf-8").read().strip():
                os.kill(pid, sig)
                return True
            return False
        rc, out, _ = pty_run(["run"] + _flags(sigrepo, "default,2", 3, "60", "5", "2G"), typed=phrase(run_count(["default", 2], 3), 60),
                             env=dict(os.environ, TMPDIR=sigtmp), after_typed=hit, limit_s=60)
        child = int(open(sigpid, encoding="utf-8").read().strip()) if os.path.exists(sigpid) and open(sigpid, encoding="utf-8").read().strip() else 0
        for _i in range(30):
            if not alive(child):
                break
            time.sleep(0.1)
        t.case("signal %d sent to the sweep: exit %d, the gate's `sleep` is dead, no worktree and no temporary directory is left" % (sig, 128 + sig),
               rc == 128 + sig and child > 0 and not alive(child) and sdrlib.gitq(sigrepo, "worktree", "list").count("\n") == 0
               and os.listdir(sigtmp) == [], "rc %s child %s tmp %s\n%s" % (rc, child, os.listdir(sigtmp), out))
        t.plant("H-A-RF1", child > 0 and not alive(child))
    # budget
    slow = _project(tmp, "slow", "%s %s 3.0" % (py, os.path.join(fx, "fake-gate-ignores.py")))
    rc, out, _ = pty_run(["run"] + _flags(slow, "default,2,4", 2, "20", "0.03", "2G"), typed=phrase(run_count(["default", 2, 4], 2), 20))
    t.case("sweep: a 1.8-second budget on a slow gate stops with `incomplete: budget` and no recommendation",
           rc == 2 and "incomplete: budget" in out and "suggestion:" not in out, out)
    # the warm-up is discarded: a cold first run must not widen the spread of the candidate it ran with
    cold_runs = []

    def cold_attempt():
        k = len(cold_runs) + 1
        cold = _project(tmp, "cold-%d" % k, "%s %s %s 1.5 0.1" % (py, os.path.join(fx, "fake-gate-cold-start.py"), os.path.join(tmp, "cold-%d.marker" % k)))
        rc_, out_, _p = pty_run(["run"] + _flags(cold, "default,2", 3, "20", "5", "2G"), typed=phrase(run_count(["default", 2], 3), 20))
        rec_ = sdrlib.read_json(os.path.join(sdrlib.store_dir(cold), RECORD))
        cold_runs.append(rec_)
        logic = bool(rec_ and rec_["runs"][0]["warmup"] is True and rec_["runs"][0]["seconds"] > 1.0 and len([r for r in rec_["runs"] if not r["warmup"]]) == 6)
        # the one timing fact: the six measured runs of 0.1 s were not stalled by more than half a second
        return logic, bool(rec_ and all(v < 0.5 for v in rec_["decision"]["spreads"].values())), out_ + str(rec_ and rec_["decision"])
    t.timed("sweep: a slow first run (1.5 s against 0.1 s) is the discarded warm-up: it is in the record as such and in no median or spread (a host stall of 0.5 s in a 0.1 s run is run once more)",
            cold_attempt)
    # the variable of the person's own environment never reaches the `default` candidate; the sweep runs the MAIN branch's tree, not HEAD's
    leak = _project(tmp, "leak", "%s %s 0.3 %s" % (py, os.path.join(fx, "fake-gate-scaling.py"), os.path.join(tmp, "leak.marker")))
    rc, out, _ = pty_run(["run"] + _flags(leak, "default,2", 3, "20", "5", "2G"), typed=phrase(run_count(["default", 2], 3), 20),
                         env=dict(os.environ, SDR_TEST_WORKERS="7"))
    seen = open(os.path.join(tmp, "leak.marker"), encoding="utf-8").read().split("\n") if os.path.exists(os.path.join(tmp, "leak.marker")) else []
    t.case("sweep: an SDR_TEST_WORKERS already in the person's environment never reaches a `default` run (the warm-up and every default pass read `unset`)",
           seen.count("run workers=unset") == 4 and seen.count("run workers=2") == 3 and "run workers=7" not in seen, str(seen))
    t.plant("H-A-RF3b", seen.count("run workers=unset") == 4 and "run workers=7" not in seen)
    tree = _project(tmp, "tree", "sh -c 'cat which.txt >> %s; sleep 0.1'" % os.path.join(tmp, "tree.marker"))
    with open(os.path.join(tree, "which.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("main\n")
    sdrlib.git(tree, "add", "-A")
    sdrlib.git(tree, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "which")
    sdrlib.git(tree, "checkout", "-q", "-b", "other")
    with open(os.path.join(tree, "which.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("other\n")
    sdrlib.git(tree, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "other")
    rc, out, _ = pty_run(["run"] + _flags(tree, "default,2", 3, "20", "5", "2G"), typed=phrase(run_count(["default", 2], 3), 20))
    said = open(os.path.join(tmp, "tree.marker"), encoding="utf-8").read().split() if os.path.exists(os.path.join(tmp, "tree.marker")) else []
    t.case("sweep: it runs the MAIN branch's tree even when HEAD is another branch (every run read `main`, none `other`)",
           len(said) == 7 and set(said) == {"main"}, str(said) + out)
    # a budget that cuts a run short stops it there: nothing past the deadline is timed
    deadline_repo = _project(tmp, "deadline", "%s %s 3.0" % (py, os.path.join(fx, "fake-gate-ignores.py")))
    rc, out, _ = pty_run(["run"] + _flags(deadline_repo, "default,2", 3, "20", "0.03", "2G"), typed=phrase(run_count(["default", 2], 3), 20))
    t.case("sweep: a 1.8-second budget cuts a 3-second warm-up short: it is not timed and nothing is recorded",
           rc == 2 and "incomplete: budget" in out and not os.path.exists(os.path.join(sdrlib.store_dir(deadline_repo), RECORD)), out)
    for flag, val in (("--run-timeout-s", "nan"), ("--run-timeout-s", "inf"), ("--run-timeout-s", "0"), ("--run-timeout-s", "-1"),
                      ("--budget-min", "nan"), ("--budget-min", "inf"), ("--budget-min", "-2"), ("--run-timeout-s", "1e999")):
        argv = _flags(scal, "default,2", 3)
        argv[argv.index(flag) + 1] = val
        rc, out = plain_run(["plan"] + argv)
        t.case("plan: %s %s is exit 2, a number above 0 and finite is required" % (flag, val), rc == 2 and "finite number above 0" in out and "Traceback" not in out, out)
    # an aborted sweep never replaces a finished record: it is written beside it
    finished = os.path.join(sdrlib.store_dir(ign), RECORD)
    before = open(finished, encoding="utf-8").read()
    rc, out, _ = pty_run(["run"] + _flags(ign, "default,2,4", 6, "20", "0.01", "2G"), typed=phrase(run_count(["default", 2, 4], 6), 20))
    beside = sdrlib.read_json(os.path.join(sdrlib.store_dir(ign), INCOMPLETE_RECORD))
    t.case("sweep: a budget-aborted sweep keeps the complete workers.json byte for byte and writes the aborted one beside it",
           rc == 2 and "incomplete: budget" in out and open(finished, encoding="utf-8").read() == before and beside and beside["decision"]["verdict"] == "incomplete"
           and "is kept in" in out, "rc %s\n%s" % (rc, out))
    t.plant("H-A-RF8", open(finished, encoding="utf-8").read() == before and beside is not None)
    # the kernel raises its exit 2 as the base class `SdrExit` (not `Cannot`) for a corrupt file: an unreadable record is still never overwritten and `show` still names it
    corrupt_dir = os.path.join(tmp, "corrupt-state")
    os.makedirs(corrupt_dir)
    corrupt = os.path.join(corrupt_dir, RECORD)
    with open(corrupt, "w", encoding="utf-8", newline="\n") as f:
        f.write("{not json")
    rc_c, out_c = plain_run(["show", "--state-dir", corrupt_dir])
    t.case("prior_is_complete: a corrupt record counts as finished (never overwritten), an absent one and an incomplete one do not; `show` of a corrupt one is exit 2 naming it",
           prior_is_complete(corrupt) is True and prior_is_complete(os.path.join(corrupt_dir, "absent.json")) is False and rc_c == 2 and RECORD in out_c
           and "Traceback" not in out_c, "%s %s" % (rc_c, out_c))
    rc2, out2 = plain_run(["show", "--root", ign])
    t.case("show: still shows the complete record, and says an incomplete sweep exists beside it", rc2 == 0 and "no difference" in out2
           and INCOMPLETE_RECORD in out2, out2)
    fresh = _project(tmp, "fresh", "%s %s 0.2" % (py, os.path.join(fx, "fake-gate-ignores.py")))
    rc, out, _ = pty_run(["run"] + _flags(fresh, "default,2,4", 6, "20", "0.01", "2G"), typed=phrase(run_count(["default", 2, 4], 6), 20))
    rec = sdrlib.read_json(os.path.join(sdrlib.store_dir(fresh), RECORD))
    t.case("sweep: with no earlier record the aborted sweep is written to workers.json, marked not complete", rec and rec["complete"] is False
           and rec["decision"]["verdict"] == "incomplete")
    # a failed warm-up is named and its output shown
    warm = _project(tmp, "warmfail", "echo boom-from-gate; exit 3")
    rc, out, _ = pty_run(["run"] + _flags(warm, "default,2", 3, "20", "5", "2G"), typed=phrase(run_count(["default", 2], 3), 20))
    rec = sdrlib.read_json(os.path.join(sdrlib.store_dir(warm), RECORD))
    t.case("sweep: a failed warm-up is named with its output, the sweep stops with no recommendation, and the row stays in the record",
           rc == 1 and "warm-up with default failed" in out and "boom-from-gate" in out and rec and rec["runs"][0]["warmup"] is True
           and rec["runs"][0]["ok"] is False and rec["complete"] is False, "rc %s\n%s" % (rc, out))
    # the 200 MB output flood: the parent keeps none of it
    flood = _project(tmp, "flood", "%s -c \"import sys; s = 'x' * 1048575 + chr(10); [sys.stdout.write(s) for _ in range(200)]; sys.exit(3)\"" % py)
    rc, out, peak = pty_run(["run"] + _flags(flood, "default,2", 1, "60", "5", "4G"), typed=phrase(run_count(["default", 2], 1), 60))
    t.case("sweep: a failing gate printing 200 MB leaves the parent's peak resident set below 100 MB (TARGET bound)", peak < 100 * 1024 and rc == 1 and "FAILED" in out,
           "peak %s KiB rc %s" % (peak, rc))
    t.plant("H-PD-19", peak < 100 * 1024)
    # the memory cap
    hog = _project(tmp, "hog", "%s -c \"b = bytearray(300 * 2**20); b[::4096] = b'1' * (len(b) // 4096)\"" % py)
    rc, out, _ = pty_run(["run"] + _flags(hog, "default,2", 1, "30", "5", "64M"), typed=phrase(run_count(["default", 2], 1), 30))
    rec = sdrlib.read_json(os.path.join(sdrlib.store_dir(hog), RECORD))
    t.case("sweep: a run killed by a 64M cap is `killed`, never timed as a slow pass",
           rec is not None and rec["runs"] and rec["runs"][0]["code"] == 2 and not rec["runs"][0]["ok"] and "killed" in rec["runs"][0]["reason"]
           and not rec["decision"].get("medians"), out)
    t.plant("H-PD-20", rec is not None and rec["runs"] and not rec["runs"][0]["ok"])


def _smallest_within(medians):
    """Recomputed from a record's own medians, independently of decide(): the smallest candidate within 90 percent of the best (labels are strings)."""
    best = min(medians.values())
    return min((c for c in medians if medians[c] <= best / THROUGHPUT_FLOOR), key=lambda c: -1 if c == "default" else int(c))


def _raises(fn, *a):
    try:
        fn(*a)
    except ValueError:
        return True
    return False


def build_parser():
    ap = argparse.ArgumentParser(prog=NAME, description=__doc__.splitlines()[0])
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("action", nargs="?", choices=["plan", "run", "show"])
    ap.add_argument("--root", help="the project root (a git repository)")
    ap.add_argument("--candidates", help="`default,2,4`: `default` leaves the variable unset (default: default, then threads/4, /3, /2)")
    ap.add_argument("--passes", type=whole, default=DEFAULT_PASSES, help="passes over the candidate list (default %d; fewer than %d cannot recommend)" % (DEFAULT_PASSES, GOOD_PASSES))
    ap.add_argument("--run-timeout-s", help="stop any single gate run after this many seconds (no default)")
    ap.add_argument("--budget-min", help="stop the whole sweep after this many minutes (no default)")
    ap.add_argument("--cap", help="the memory limit of every run, for example 4G (no default; `none` is refused)")
    ap.add_argument("--state-dir", help="keep the record here instead of <git common dir>/sdr")
    ap.add_argument("--config", help="read this pipeline.json instead of the main branch's committed copy (tests and fixtures)")
    return ap


def main(argv=None):
    a = build_parser().parse_args(argv)
    if a.selftest:
        with sdrlib.git_isolation():  # the selftest's repositories are its own, whatever the caller's GIT_* and TMPDIR are
            return selftest()
    if a.action is None:
        raise sdrlib.Cannot("give plan, run or show")
    if not a.root:
        a.root = "."
    if a.action == "plan":
        return cmd_plan(a)
    if a.action == "show":
        return cmd_show(a)
    return cmd_run(a)


def cli():
    bg = _sibling("bench_gate", "bench-gate.py")
    bg.install_signal_guard(lambda text: (print(text), say(text)))
    return sdrlib.guard(NAME, main)


if __name__ == "__main__":
    sys.exit(cli())
