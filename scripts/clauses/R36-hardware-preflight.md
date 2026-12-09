# R36 - tune to the machine: read the hardware, propose numbers, the owner confirms

### Purpose
How many tests run at once, how much memory each kind of run may use and how many features run together depend on the computer, and on the owner's own computer a `node --test` run reached 100 GB of memory and crashed WSL twice (the recon's one measured incident, not a figure to reuse). A new setup step lets the skill read the machine, shows every proposal marked "not measured", and keeps only what the owner confirms, in the settings only the owner changes.

### Insertion points
The new step is a paragraph of its own in Option C's step 1, after the list that starts `ask four things` (with its closing `postMerge` paragraph) and before the sentence that tells the skill to write the owner's answers and `"confirmed": true` into the file; the hardware answers are written there with the rest. It is deliberately NOT anchored at `Then offer, once, to time it:` (clause R27's anchor), which sits in the middle of the paragraph about the gate command: inserting there would split that paragraph. The two clauses are independent. Lane P's P-14 names the step `The machine` (`hardware`). Option A and Option B have no hardware step: the machine figures are read only by the pipeline (Option C).

````clause-anchor
target: references/handover-prompt.md
---
Write their answers and `"confirmed": true` into the file.
````

### Words
The step (plain words, no internal ids; every question goes through the selector, in the owner's language):

````clause-text
**The machine** (`hardware`). Ask, in plain words, whether you may read the computer's processors, memory and load to suggest how many tests run at once, how much memory each kind of run may use and how many features run at a time. On no, their no is the answer: write `"hardware": {"status": "declined"}` into `pipeline.json` the way `confirmed` is written, skip the rest of this step, and say nothing is tuned (every run is uncapped and no worker count is set); a launch refuses while `hardware` is still `null`, which means nobody asked. On yes, run `python3 <this-skill-dir>/scripts/hardware-probe.py read`; on WSL ask for the path of the Windows `.wslconfig` file, or for the values the owner types, or let them skip it, and never search for the file. Then run `python3 <this-skill-dir>/scripts/hardware-probe.py --root <project-root>` and show every proposal marked "not measured": none of them has been measured on this computer and none is chosen for the owner. Offer the worker-count sweep only as a command the OWNER runs in their own terminal (`python3 <this-skill-dir>/scripts/bench-workers.py run --root <project-root> ...`, which refuses anything but a person at a terminal and asks them to type a confirmation), and, before they decide, run `python3 <this-skill-dir>/scripts/bench-workers.py plan --root <project-root> --run-timeout-s <S> --budget-min <M> --cap <SIZE>` with the numbers the owner gives (it runs nothing) and tell them the worst case in minutes it prints. Ask whether a memory limit that stops a correct test run should be read as a problem of the machine and not as a failed feature (the default), or as a failure. Write the owner's confirmed answers into `hardware` of `pipeline.json` the way `confirmed` is written, from their answers and never chosen by the skill, then run `python3 <this-skill-dir>/scripts/hardware-probe.py record --root <project-root>`. When a later check says `asking owed`, ask again: the computer, or the numbers, changed.
````

### Calls
- `hardware-probe.py read`
- `hardware-probe.py --root`
- `hardware-probe.py record --root`
- `bench-workers.py run --root`
- `bench-workers.py plan --root --run-timeout-s --budget-min --cap`

### Behaviour for lane P
Lane P's P-14 edits `references/handover-prompt.md`, and its handover test or check reads the rewritten file. Each row is such a check.

| stub behaviour | expected account line or call sequence |
|---|---|
| the rewritten file is read | it contains the three commands `hardware-probe.py read`, `hardware-probe.py --root` and `hardware-probe.py record` |
| the rewritten file is read | the words "not measured" stand next to the proposals |
| the rewritten file is read | `<this-skill-dir>` and `<project-root>` are spelled as the file already spells them, with no other placeholder |
| the rewritten file is read | the sweep is offered only as a command the owner runs, and no instruction has the skill start `bench-workers.py run` itself |
| the rewritten file is read | it never says to search for `.wslconfig` |
| the rewritten file is read | it contains `bench-workers.py plan` next to the worst case in minutes, and the step sits before `Write their answers` and not inside the gate-timing paragraph |
| `plan-pipeline.py` is given `hardware.status: proposed` | the launch is refused (lane P), and a later `hardware-probe.py check` says `asking owed` |

### Limits
Every figure the probe proposes is a design default or one project's observation, labelled "not measured"; the sweep's stop rule (smallest count reaching 90 percent of the best throughput) and the 1 GiB machine-change tolerance are TARGETS. A pty started by an agent is a known limit of the typed confirmation: the owner's own habit of running the sweep in their terminal is the real control.
