# R2 - the gate runs once on main before the first dispatch

### Purpose
Nothing in the pipeline runs the gate on the main branch before the first feature is built, so a launch on a main that the gate already refuses spends every retry of every feature on a base nobody proved. One gate run on main, recorded by `gate-facts.py` (never by the barrier's record, whose gate may differ), prevents the worst waste there is. `A.mainGate.command` is the confirmed `gate`, word for word: `main-record` hashes the committed `gate` and nothing else, so a main-gate run of any other command would record a proof of a gate nobody confirmed.

### Insertion points
The new `MAIN_GATE` prompt is defined just before the barrier prompt, at this text (the words go before it).

````clause-anchor
target: scripts/roadmap-pipeline.js
---
const BARRIER = merged => `You are the BARRIER of a build pipeline for the project at ${P}.
````

The call of the main-gate agent goes between the two lines, so that it runs before the first barrier and before any feature is dispatched.

````clause-anchor
target: scripts/roadmap-pipeline.js
---
await withMergeLock(runBarrier)

await parallel(Object.values(queues).map(q => async () => {
````

The merger records the new main tip after the fast-forward, at the step the R16 clause also uses.

````clause-anchor
target: scripts/roadmap-pipeline.js
---
3. Fast-forward ${MAIN} to feat/${f.name}
````

Manager mode stops on a `main gate:` line, beside the red-barrier stop.

````clause-anchor
target: scripts/manager-pipeline.js
---
if (stillRed) { stopped = 
````

Options A and B are protected Step 10 templates: the last words are added with the owner's word, after this heading.

````clause-anchor
target: references/handover-prompt.md
---
**Option B — one roadmap in one loop.**
````

### Words
The prompt body of the `MAIN_GATE` agent (role label `barrier:main-gate`; `${RUN_GATE(...)}` is the helper the file already has):

Backticks inside a `clause-text-js` block are written as `\``, because `MAIN_GATE` and the merge prompt are JS template literals (the file's own `LAUNCHED` escapes its backticks the same way); `check-clauses.py` refuses a raw one.

````clause-text-js
You are the MAIN-GATE check of a build pipeline for the project at ${P}. Nothing is built until you report.
${LAUNCHED}
You change no code and fix nothing; the only change you may make to the project's files is checking out ${MAIN}. On ${MAIN}, in ${P} (git checkout ${MAIN} first), note the commit ${MAIN} points at (git -C ${P} rev-parse ${MAIN}), then run the gate - ${A.mainGate.command} - and ${RUN_GATE(A.mainGate.command, P)}
The tree must be clean on ${MAIN} before the gate runs: if the checkout was refused, or \`git -C ${P} status --porcelain --untracked-files=no\` (an edit to any tracked file) or \`git -C ${P} status --porcelain ${OWN_FILES_OUT}\` (everything else) prints anything, change nothing further, run no gate and reply ok=false with exitCode -1 and that output as the failure - a gate that ran on uncommitted work proves nothing.
Recording the proof is part of your task: only if the gate exited 0, run \`python3 ${SKILL}/scripts/gate-facts.py main-record --root ${P} --sha <that commit> --log $D/log\`. Never for a red or unfinished gate.
Reply with ok (true only if the gate finished and exited 0), exitCode and failures (the failing tests or files as the log names them), or infrastructure=true.
````

The merger's added step after the fast-forward. This is the ONLY text for the anchor `3. Fast-forward ${MAIN} to feat/${f.name}`: clause R16 gives none and relies on this one (two clauses with two texts for one anchor cannot both be applied). `$D/log` exists only when the merger ran the gate itself in step 2, so the step is conditional; when the receipt stood in, there is no `$D` and the step is skipped:

````clause-text-js
Then, only if you ran the gate yourself in step 2 (when the receipt stood in there is no $D and no log: skip this), record the new ${MAIN} commit as proved: run \`python3 ${SKILL}/scripts/gate-facts.py main-record --root ${P} --sha <the new ${MAIN} commit> --log $D/log\`.
````

Account lines:

````clause-text
main gate: red before the first dispatch - <failures>
main gate: not-run - <reason>
````

Options A and B (with the owner's word):

````clause-text
Before the first feature, run `python3 <skill>/scripts/gate-facts.py main-owed --root <project>`; if it says owed, run the gate on the main branch and, only on a green exit, `gate-facts.py main-record`; a red main means stop and tell the user: building on it would spend every retry on a base nobody proved.
````

### Calls
- `gate-facts.py main-owed --root`
- `gate-facts.py main-record --root --sha --log`

### Behaviour for lane P
`A.mainGate.proved` is computed by `plan-pipeline.py` from `python3 <skill>/scripts/gate-facts.py main-owed --root <root>` run through `sdrlib.run`, reading the EXIT CODE only: 0 proved (no main-gate agent), 1 owed (the main-gate agent runs first), 2 the launch is refused naming the file. `record-barrier.py`'s record is never consulted (the barrier gate and `gate` can differ, so counting it could let a main that `gate` refuses through; plan delta 3, REV-4). Each row is a stub scenario of `check-pipeline.mjs`, and each must FAIL on the unpatched file.

| stub behaviour | expected account line or call sequence |
|---|---|
| `mainGate.proved` is false and the main-gate reply is red | ZERO build calls happen, the account has `main gate: red before the first dispatch - <failures>` and the `record` agent still runs |
| `mainGate.proved` is false and the reply is green | the main-gate call precedes the first build call and its prompt contains `gate-facts.py main-record` |
| `mainGate.proved` is true | no main-gate call is made |
| `mainGate` is absent | no main-gate call is made |
| `mainGate.proved` is false | the main-gate command in the prompt is the same string as `gate` (`A.mainGate.command` equals the confirmed `gate`) |
| the main-gate prompt is read | it spells out both `git status --porcelain` commands of the barrier, has no doubled period after the launch text, and has no raw backtick |
| the reply is `exitCode -1`, or null, or `infrastructure: true` | the account has `main gate: not-run - <reason>` and no build call happens |
| the merge prompt is read | it contains `gate-facts.py main-record` after the fast-forward step, says to run it only if the gate was run in step 2, and has no raw backtick in the added text |
| manager mode reads a child line starting `main gate:` | it stops the run, beside the red-barrier stop |
| `plan-pipeline.py` runs `main-owed` and it exits 2 | the launch is refused naming the file; no workflow starts |

### Limits
One extra gate run per unproved launch (not measured; on the one measured 24-minute project that is one gate). `main-record` trusts its caller that the gate was green, as `record-barrier.py` does: it is run only by the main-gate agent after a green exit and by the merger after the fast-forward. The option A and B sentence changes a protected template and waits for the owner's word. When the receipt stood in for the merger's gate, main is not recorded as proved, so the next launch runs the main gate once more (not measured how often that happens).
