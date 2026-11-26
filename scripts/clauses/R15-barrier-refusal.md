# R15 - a refusal to run is not a red barrier

### Purpose
The barrier prompt refuses to run on a dirty tree and answers `ok=false` with `exitCode -1`, but the script reads only `ok` and `exitCode === 0`, so that refusal is recorded as `barrier: red`, holds every later feature and, at manager level unblock, starts a triage cycle. A barrier that never ran must be reported as `not-run` with the files named, must stay owed, and is never proof.

### Insertion points
The tail of the barrier prompt gains the first words, after the anchor.

````clause-anchor
target: scripts/roadmap-pipeline.js
---
reply ok=false with exitCode -1 and that output as the failure
````

The function `barrierKind` (second words) replaces the green test of the batch barrier, at this line.

````clause-anchor
target: scripts/roadmap-pipeline.js
---
let green = !!(b && b.ok && b.exitCode === 0)
````

The same classification replaces the green test of the barrier that follows a repair; a barrier that cannot run there stops the triage with the third words.

````clause-anchor
target: scripts/roadmap-pipeline.js
---
const green = !!(b && b.ok && b.exitCode === 0)
````

The account line of a barrier that did not run is written beside the line of a barrier that did, at this text.

````clause-anchor
target: scripts/roadmap-pipeline.js
---
? `barrier: ${o.result} after ${o.after.join(', ')}
````

Manager mode reads the child's barrier lines by their exact shape; its reader must handle the new line explicitly.

````clause-anchor
target: scripts/manager-pipeline.js
---
const isBarrier = l => /^barrier: (green|red) after /.test(l)
````

### Words
First words (barrier prompt):

````clause-text
and name every file in that output: this is a refusal to run, never a red
````

Second words (the classification lane P writes, word for word as the script has it; a null reply, an `infrastructure` reply, an `exitCode` that is not a whole number, and the exit codes -1 (the refusal), 2 (gate-run could not decide), 129, 130 and 143 (128 plus the signal that ended gate-run itself) are the same kind: not-run; 137 (the gate's own process killed) is not-run unless the owner reads a kill as red with `hardware.killedAs: red`; any other exit code is red unless `ok` is true and it is 0):

````clause-text
const barrierKind = b => (!b || b.infrastructure === true || !Number.isInteger(b.exitCode) || [-1, 2, 129, 130, 143].includes(b.exitCode) || (KILLED_INFRA && b.exitCode === 137)) ? 'not-run' : (b.ok && b.exitCode === 0) ? 'green' : 'red'
````

Third words (the line of a barrier that did not run, and the triage stop):

````clause-text
barrier: not-run after ${after.join(', ')} - ${(failures || []).slice(0, 5).join('; ') || 'the barrier returned nothing'}
the barrier could not run after the repair
````

### Calls
none

### Behaviour for lane P
Each row is a stub scenario of `check-pipeline.mjs`, and each must FAIL on the unpatched file except the regression guard.

| stub behaviour | expected account line or call sequence |
|---|---|
| a barrier replies `{ok:false, exitCode:-1, failures:['M scripts/x']}` | the account has `barrier: not-run after <a> - M scripts/x` and no `barrier: red` |
| the same, at manager level unblock | no triage call is made |
| the same | the barrier stays owed (`sinceBarrier` is restored, because `runBarrier` clears it before asking), the next feature is `held`, and no second barrier is attempted until the owner acts |
| a barrier returns null | the same as the first row |
| a barrier replies `infrastructure: true` | the same as the first row |
| a barrier or the main gate replies exit 2, 129, 130 or 143, or an exit code that is not a whole number (the string `"0"`, `"2"`), or 137 while `hardware.killedAs` is not `red` | the same as the first row: never red and never green (137 with `killedAs: red` is red) |
| the barrier that follows a repair cannot run | the triage stops with `the barrier could not run after the repair` |
| a barrier replies `{ok:false, exitCode:1, failures:['t']}` | still `barrier: red`, and at level unblock still triages (regression guard: this row passes on the unpatched file) |
| manager mode reads a child line `barrier: not-run after <a> - <x>` | it stops the run, keeps `barrierOwed` true, and is matched neither as green nor as red by `isBarrier` |

### Limits
Not executed against a real tree: the defect is read by mechanism from `roadmap-pipeline.js` (the barrier prompt's refusal and the two `green` tests), and the stub scenario of lane P is the proof. A barrier that never ran is never proof of main.
