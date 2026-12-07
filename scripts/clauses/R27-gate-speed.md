# R27 - the gate's speed is usually in the project's own test setup

### Purpose
The gate is paid on every feature, and on the one project measured its two runs per feature (the prover and the merger) were about 60 percent of the agent time, yet nothing asks the owner how long a gate may take or orders a speed-up feature first. The seed asks the owner for a threshold, offers a measurement or accepts a stated figure marked UNMEASURED, and `gate-facts.py speed` turns the two into a verdict and the exact roadmap texts.

### Insertion points
The gate-timing offer is in Option C's step 1 (the pipeline's configuration), where the confirmed `gate` is. Options A and B have no gate-timing paragraph and no anchor here: nothing is added to them. The anchor is independent of clause R36's (the machine step has its own, before `Write their answers`).

The paragraph that starts at the anchor is replaced by the words below, keeping its sentences about the measured project (the 24-minute gate, the 60 percent, and the project's own parallel suite) and the closing advice not to promise another project the same figure.

````clause-anchor
target: references/handover-prompt.md
---
Then offer, once, to time it:
````

### Words
Replacing the opening of the paragraph (the measured-project sentences that follow it stay):

````clause-text
Then ask, in the conversation's language and through the selector, how long one feature's gate may take before speeding it up deserves a feature of its own: a number of seconds, theirs, never a default. Then offer, once, to time it with
`python3 <this-skill-dir>/scripts/bench-gate.py --root <project-root> --runs 2 --timeout-s <TIMEOUT-S> --cap <SIZE> --threshold-s <T> --json`
(it runs the confirmed gate as written and, when it is `a && b && c`, with its parts at once, alternating the order, recording the machine's load and refusing to compare a run that failed; the script changes nothing), or let them state a figure instead: a stated figure is UNMEASURED and says so. Then run
`python3 <this-skill-dir>/scripts/gate-facts.py speed --seconds <S> --source <measured|stated> [--noisy-runs <N>] --threshold-s <T> --name <section-slug>-gate-speed`
(S is the `serialMedianS` of the timing or the figure they typed, N is that timing's `noisyRuns` and goes with a measured figure only, T is their number) and read its verdict. On `refused`, the timing was taken on a loaded machine: offer to measure again later, or to use a figure they state. When the timing's own verdict is `unmeasured` and its reason begins `noisy: no verdict`, the machine was loaded while it ran: state no speed, ask them to run the timing again on a quiet machine, or to give a figure of their own (UNMEASURED). On `ok`, say nothing more. On `no-threshold`, they have not said how long is too long: ask again once. On `order-first`, offer through the selector to insert the entry it printed FIRST in the build order, and say that the entry carries an open question only they can answer (which form fits their suite) and, when the project declared `gateExpect`, that the count check of the gate stops the entry from "speeding up" the suite by removing tests; when it declared none, say plainly that nothing counts the tests, so the entry's promise not to remove any rests on the reviewer alone. Insert it only on their yes, and run the roadmap check on the result.
````

### Calls
- `bench-gate.py --root --runs --timeout-s --cap --threshold-s --json`
- `gate-facts.py speed --seconds --source --noisy-runs --threshold-s --name`

### Behaviour for lane P
Lane P's P-14 edits `references/handover-prompt.md`; its check is that the rewritten file still contains both commands. Each row is a check or a handover test.

| stub behaviour | expected account line or call sequence |
|---|---|
| the rewritten paragraph is read | it contains `bench-gate.py`, `gate-facts.py speed` and the word UNMEASURED |
| the rewritten paragraph is read | `<this-skill-dir>` and `<project-root>` are spelled as the rest of the file spells them, and no other placeholder is left |
| the rewritten paragraph is read | it names no default threshold |
| the paragraph's measured-project sentences (24-minute gate, about 60 percent, parallel suite 23.8 to 4.5 minutes) are compared with the unpatched file | they are unchanged |

### Limits
The placeholders of the timing command (the line of the words above is the only change to the approved clause; this paragraph is not shipped). `<TIMEOUT-S>` is a number of seconds the owner gives (the longest one run of the gate may take: nothing in the project's `hardware` key names a timeout, and the tool has no default for it). `<SIZE>` is the memory cap for the gate run, such as `8G`: the owner's `hardware.memCap.gate` when the machine step confirmed one (`bench-gate.py` reads it from the main branch's committed `pipeline.json` when `--cap` is left out), otherwise a size the owner gives. `<T>` is the owner's own threshold, asked just before. Why the command has the flags: the command as first approved (`--runs 2 --json` only) ran the gate with no memory cap and no timeout, the case clause R36 cites (a `node --test` run that reached 100 GB and crashed WSL twice), and `bench-gate.py` now refuses, exit 2, to measure a gate with neither, unless the owner passes `--allow-uncapped` together with `--timeout-s`.

How loaded is judged: a run is noisy when the load, read before or after it, was above the CPUs this process may run on (its affinity) or was not a number; a load that could not be read (native Windows has no load average) is unmeasured, never noisy. A container's cpu quota that is smaller than its affinity is NOT taken into account by `bench-gate.py`, so a timing in such a container can pass as quiet while it was not (not covered, not measured here). `noisyRuns` counts every run, the parallel ones too, while the verdict reads only the serial runs: a noisy parallel run alone can give `order-first` there and a refusal in `gate-facts.py speed`, which fails closed.

Every figure of the paragraph that stays is from one project (not measured here). `bench-gate.py --threshold-s` gives a verdict on a measurement; `gate-facts.py speed` also accepts a figure the owner typed, tagged UNMEASURED. If lane P has already rewritten `handover-prompt.md` when this is applied, re-anchor to the new text of the same paragraph and verify with `--root` of lane P's worktree.
