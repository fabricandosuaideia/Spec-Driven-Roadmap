# R1 - a role that never looked at the code spends no attempt, and a run of such roles stops the run

### Purpose
A role whose own session or command is stopped by something that is not the work (a usage limit, a 429 or 5xx, a host refusal, a kill by signal 9) has not looked at the code, so it has no verdict: it must not spend one of the feature's attempts, and a run of such roles must stop the run and say why.
Today a null result is read exactly like a refusal (`roadmap-pipeline.js` spends the attempt in the `for` over `attempt`), so a quota stop burns the retry budget of every feature in turn.

### Insertion points
The `LAUNCHED` constant ends with the anchor below: the first words go between `below.` and the closing backtick, so that every role prompt carries them (merge, barrier, record and the triage roles do not use `COMMON`). Lane P's builder puts the sentence after the `CONTEXT BUDGET` line of `COMMON` instead; that reaches only build, prove, verify and review, and P chooses.

````clause-anchor
target: scripts/roadmap-pipeline.js
---
Your task is the ROLE below.`
````

The prover's sentence below is followed by the second words (omitted when the owner's `hardware.killedAs` is `red`).

````clause-anchor
target: scripts/roadmap-pipeline.js
---
A failure is a defect, never "environmental": reply ready=false naming the failing test or file, and fix nothing.
````

`RUN_GATE`'s step c gains the third words, after the anchor, on the same line (omitted under `killedAs: red`).

````clause-anchor
target: scripts/roadmap-pipeline.js
---
c) the ${what}'s exit code is the content of $D/exit; read only the tail and the failures of $D/log.
````

Options A and B are protected Step 10 templates: the fourth words are added after the option A heading only with the owner's word, and the same sentence after the option B heading.

````clause-anchor
target: references/handover-prompt.md
---
**Option A — one feature:**
````

Manager mode: a decomposition that returns nothing is not a blocked section. The fifth words are the `stopped:` line; the code around the anchor is lane P's.

````clause-anchor
target: scripts/manager-pipeline.js
---
if (!d || !d.ok) { blockedSections.add(s.slug);
````

### Words
First words (every role prompt; backticks inside a `clause-text-js` block are written as `\``, because the prompt is a JS template literal):

````clause-text-js
NO VERDICT: if your own session, or a command this task needs, is stopped or refused by something that is not your work (a usage or rate limit, a 429 or a 5xx from the provider, the host refusing a tool or a command, a command killed by signal 9, exit code 137), you did not look at the code and you have no verdict. Reply with \`infrastructure\` true and the cause in your notes, every other required field empty. Never answer ready=false, pass=false or ok=false for it, and never guess what the code would have shown.
````

Second words (the prover, after its failure sentence):

````clause-text
One exit is not a failure of the code: 137 means the gate was killed by signal 9 (an out-of-memory kill or a resource cap) and gave no verdict: reply infrastructure=true with the exit code, never ready=false.
````

Third words (`RUN_GATE`, step c):

````clause-text
An exit code of 137 means it was killed, not that it failed: reply infrastructure=true.
````

Fourth words (options A and B, with the owner's word):

````clause-text
A session stopped by a usage or rate limit, a 429 or a host refusal is not a refused attempt and does not count against the feature; after three in a row stop and tell the user why.
````

Fifth words (manager mode, the line the run returns when a decompose, plan or classify role ended with no verdict):

````clause-text
stopped: infrastructure - the role for ${s.slug} ended with no verdict; nothing was refused and the section is not recorded as blocked
````

Run-level account line, written by `roadmap-pipeline.js` when the run stops (lane P writes the code; the text is fixed here):

````clause-text
infrastructure: stopped after <n> roles ended with no verdict - <causes>; nothing was refused
````

### Calls
none

### Behaviour for lane P
Each row is a stub scenario of `check-pipeline.mjs`, and each must FAIL on the unpatched file. `NV.perFeature` (TARGET 2) and `NV.consecutive` (TARGET 3) are placeholders, not measurements.

| stub behaviour | expected account line or call sequence |
|---|---|
| a builder returns null once, then ok | the second call's prompt still says attempt 1 and the feature merges `(attempt 1)` |
| the same, with the first reply `infrastructure: true` | the same: the attempt is not spent |
| a role returns nothing more often than `NV.perFeature` for one feature | the feature ends `not-run` with the attempt kept (not `blocked`, no attempt spent: the plan's default CL-7, REV-5; lane P's P-8 point 3 must keep the attempt beyond the cap too, CR-H-P1) |
| `NV.consecutive` roles in a row end with no verdict | `runStopped` is set: no agent is dispatched after it, queued features come back `not-run`, a merge in progress completes, the `record` agent still runs, and the account has the line `infrastructure: stopped after <n> roles ended with no verdict - <causes>; nothing was refused` |
| a verifier replies `pass: false` | the attempt is spent, as before, and the consecutive count goes back to zero |
| the tier A reviewer returns null | only the reviewer is asked again; the builder runs once |
| the prover replies `infrastructure: true` with exit 137 | it is not a refusal: no attempt is spent |
| the prover's prompt is read with `hardware.killedAs` unset or `infrastructure` | it contains `137` |
| the prover's prompt is read with `hardware.killedAs` set to `red` | it does not contain `137` |
| manager mode: a `decompose`, `plan` or `classify` role returns nothing | the run stops with a `stopped:` line naming infrastructure and the section is not recorded as `blocked` |
| manager mode: a child account holds `infrastructure: stopped after <n> roles ended with no verdict` | the next section is not started |

### Limits
Whether the runtime's `agent()` exposes why an agent returned nothing is not verified, so a null result is the unit and the agent's own `infrastructure` flag the only cause. The thresholds are placeholders. No pattern scans CLI output, so a pattern that matches the descriptor's own text cannot arise. The option A and B sentence changes a protected template and waits for the owner's word.
