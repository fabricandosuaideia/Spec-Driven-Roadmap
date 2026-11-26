# R16 - skipped or lost tests are not a pass

### Purpose
A gate that exits 0 after running fewer tests than main's last green, skipping more of them, or running none proves nothing, and nobody sees it. `gate-facts.py` is the single reader of the project's declared count patterns (`gateExpect`), so no model ever counts, and the prover and the merger refuse on its last line.

### Insertion points
The prover's step 2b goes between the line that runs the gate and the line that writes the receipt; the anchor is the gate line, and the words go after the failure sentence that follows it and before step 3.

````clause-anchor
target: scripts/roadmap-pipeline.js
---
2. Run the GATE once on this exact tree
````

The merger's step 2b goes between the gate line and `3. Fast-forward`. The shorter text `Run the GATE once on that exact tree` also occurs in the triage merger, so the longer text is the anchor.

````clause-anchor
target: scripts/roadmap-pipeline.js
---
2. ${BY_RECEIPT ? MERGE_RECEIPT(f) : ''}Run the GATE once on that exact tree
````

The triage merger (manager mode at level unblock) merges a repair into main and has its own gate step; its text differs from the feature merger's by the last words, so the whole step is the anchor, and the step after it records the new tip.

````clause-anchor
target: scripts/roadmap-pipeline.js
---
2. Run the GATE once on that exact tree — ${A.gate} — and ${RUN_GATE(A.gate, P)}
````

````clause-anchor
target: scripts/roadmap-pipeline.js
---
3. Fast-forward ${MAIN} to triage/${cycle}
````

The feature merger's recording step after its fast-forward is clause R2's text and the only one for that anchor: this clause adds none there.

### Words
Backticks inside a `clause-text-js` block are written as `\``: the prompts are JS template literals (see clause R2).

Step 2b, in the PROVE prompt when `A.gateExpect` is set, and absent from the prompt otherwise (the reply field is `ready`):

````clause-text-js
2b. The gate's exit code is not the whole verdict. In the same $D, run \`python3 ${SKILL}/scripts/gate-facts.py compare --root ${P} --log $D/log\` and read its LAST line. \`gate-facts: counts holds\` - continue. \`gate-facts: counts unchecked <reason>\` - continue and copy that line into your notes. \`gate-facts: counts refused <reason>\` - reply ready=false naming that line and fix nothing: a green that ran fewer tests than main's last green, skipped more, expected more to fail or counted none proves nothing.
````

Step 2b of the feature MERGE prompt, under the same condition. It runs only when the merger ran the gate itself: when the receipt stood in, step 2 says not to run the gate, there is no $D and no log, and nothing is compared:

````clause-text-js
2b. Only if you ran the gate yourself in step 2 (when the receipt stood in there is no $D and no log: skip this step), the gate's exit code is not the whole verdict. In the same $D, run \`python3 ${SKILL}/scripts/gate-facts.py compare --root ${P} --log $D/log\` and read its LAST line. \`gate-facts: counts holds\` - continue. \`gate-facts: counts unchecked <reason>\` - continue and copy that line into your notes. \`gate-facts: counts refused <reason>\` - reply ok=false naming that line and fix nothing: a green that ran fewer tests than main's last green, skipped more, expected more to fail or counted none proves nothing.
````

Step 2b of the TRIAGE merge prompt (the gate always runs there), and the step after its fast-forward:

````clause-text-js
2b. The gate's exit code is not the whole verdict. In the same $D, run \`python3 ${SKILL}/scripts/gate-facts.py compare --root ${P} --log $D/log\` and read its LAST line. \`gate-facts: counts holds\` - continue. \`gate-facts: counts unchecked <reason>\` - continue and copy that line into your notes. \`gate-facts: counts refused <reason>\` - reply ok=false naming that line and fix nothing.
````

````clause-text-js
Then record the new ${MAIN} commit as proved: run \`python3 ${SKILL}/scripts/gate-facts.py main-record --root ${P} --sha <the new ${MAIN} commit> --log $D/log\`.
````

### Calls
- `gate-facts.py compare --root --log`
- `gate-facts.py main-record --root --sha --log`

### Behaviour for lane P
This replaces the prompt-level step of P-9 item 3 (the prover reading `ran` and `skipped` patterns itself): the script is the single reader of the declared patterns (`gateExpect`: `{format}` or `{ran, skipped}`), so a model never counts. The barrier is not compared: its command differs from `gate`, so `compare` would answer `unchecked no-baseline`. Each row is a stub scenario of `check-pipeline.mjs`, and each must FAIL on the unpatched file.

| stub behaviour | expected account line or call sequence |
|---|---|
| `A.gateExpect` is set | the prover and merger prompts contain `gate-facts.py compare` and the merge prompt places it before the fast-forward |
| `A.gateExpect` is absent | neither prompt says anything about it |
| the merge prompt is read | (clause R2's text) it contains `main-record` after the fast-forward and says to run it only if the gate was run in step 2 |
| the merge prompt is read with a receipt standing in | step 2b says to skip it when there is no $D, and no prompt has a raw backtick in the added text |
| the triage merge prompt is read | it contains `gate-facts.py compare` before the fast-forward and `main-record` after it |
| a prover replies `ready: false` with the blocker `gate-facts: counts refused tests-lost (ran 8 < 12)` | the attempt is refused and the blocker reaches the next builder's feedback |
| a merger replies `ok: false` with the same line | the merge does not happen and the account names the line |

### Limits
An early `return` inside a test is neither a skip nor a lost test; it needs a project marker or a coverage floor, and this check cannot see it (`gate-facts.py --help` says so, and the prompt-side text of the references and `--check-config` must say it too). A project that has not declared `gateExpect` is run unchecked, and `plan-pipeline.py --check-config` warns once. A declared format whose counts cannot be read is a refusal, never a pass.
