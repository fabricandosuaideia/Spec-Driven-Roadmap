# Walking a feature in the browser

Read by the verifier at V2 of [verifier.md](verifier.md), section 3, for a feature that the main branch's
`docs/process/pipeline.json` lists in `walk.features`. The list is the owner's alone: an agent never adds a feature to it and never
takes one out (a feature with no screen is taken out by the owner). A feature that is not listed is not walked, and nothing below
applies to it.

The walk is evidence for the owner, not a verdict. The completion gate (`speckit-gate.py check`) reads one line of the report,
`**Walked**: <url> <n> scenarios, <m> screenshots`, and never the screenshots: like `**Gate**`, the line is your claim, and the
screenshots are what the owner opens to see it. A listed feature whose report has no such line, or a line of any other form, is
refused (`walk-missing`).

## What the owner's key says

```
"walk": {"start": "<command; {port} becomes a free port>", "ready": "<path that answers 200 when the app is up>", "features": ["<name>", ...]}
```

Read it from the main branch's committed copy, never from the working tree (a feature branch cannot change it: `config-guard.py`
refuses the merge of a branch that edits any key): `git show <main>:docs/process/pipeline.json`. `<main>` is the project's main
branch (`main` unless `mainBranch` says otherwise).

## The walk, in order

Run every command from the root of the worktree you verify, and keep the app's log under its `.scratch/` folder (section 1 of
verifier.md). The screenshots are the one thing you write outside the worktree, into the git directory (step 6), because V2 says so.

1. **Pick a free port.** Ask the system for one; never guess:
   `PORT=$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()')`.
2. **Start the app in a process group of its own.** Take `walk.start`, replace every `{port}` with `$PORT`, and start it in the
   background through `sh -c`, never with `exec` (a start such as `cd web && python3 app.py` is two commands, and `exec` runs only
   the first), with its output in `.scratch/walk-app.log`, keeping its process id:
   `set -m; sh -c '<the command>' > .scratch/walk-app.log 2>&1 & APP_PID=$!`. `set -m` puts the app in a process group whose id is
   `APP_PID`, so step 7 stops every process the command started, a child a wrapper forked included (a single quote inside the
   command is written `'\''`). Write `APP_PID` and `PORT` down now: step 7 needs both, and so does the owner.
3. **Wait until it is up.** Ask for `http://127.0.0.1:$PORT<walk.ready>` once a second until it answers HTTP 200, for at most 60
   seconds: `curl -s --max-time 5 -o /dev/null -w '%{http_code}' http://127.0.0.1:$PORT<ready>` prints the status (with no
   `curl`, a one-line `python3 -c` that opens the URL with `urllib.request`, with a timeout of 5 seconds, does the same). No 200
   within the time is the could-not-walk path below; the last lines of `.scratch/walk-app.log` are its why.
4. **Find the browser tool.** Look it up with ToolSearch (for example `browser navigate screenshot`): the tools of a browser server
   such as Playwright's MCP server are deferred, so they are not in your tool list until you ask for them. No browser tool found,
   or one that cannot open the page, is the could-not-walk path. Never replace the browser with a request that only reads the HTML:
   that is not a walk.
5. **Walk each acceptance scenario.** The acceptance scenarios are the ones `spec.md` writes under its user stories (Given, When,
   Then). For each one, in the order of `spec.md`: open the page and bring it to the state the scenario's Given names, through the
   page itself (an earlier scenario may have left it elsewhere: a count already raised, a form already sent), then do what the
   scenario does (the clicks, the text typed), look at what it says should follow, and take ONE screenshot of the state the scenario
   ends in. Never restart the app for it: step 7 stops the one process group step 2 started. A scenario whose Given you could not
   reach that way, or that does not behave as `spec.md` says, is a finding of the report (section 4 of verifier.md), naming the
   scenario and its screenshot's file name; it is walked all the same, and counted. A Given you could not reach because an earlier
   scenario left state the page cannot undo is a `minor` finding naming the scenario (not a defect of the feature).
6. **Keep each screenshot in the git directory.** The folder is
   `$(git rev-parse --path-format=absolute --git-common-dir)/sdr/walk/<feature>/`: the COMMON git directory, the same for every
   worktree of the project, never a worktree's private one (`--git-dir` would name that one), and no subfolder per head or per round.
   Create it with `mkdir -p`; name each file by its scenario's place in `spec.md` (`01.png`, `02.png`, ...); a browser tool that
   saves into a folder of its own leaves the file there: move it (`mv`) into this folder. A later round (V9) writes the same names
   over the earlier ones. The folder is inside the git directory, so nothing in it is ever committed or seen as a change of the tree.
7. **Stop the app by its process group, and check that it stopped.** `kill -- -$APP_PID` (the minus names the group step 2
   made, so a child the command forked stops with it; `kill $APP_PID` alone would leave that child serving). Then two checks:
   `ps -eo pid=,pgid= | awk -v g="$APP_PID" '$2 == g'` must print nothing (no process is left in the group; `ps -g` is no
   substitute, it selects by session), and a request to the port must fail
   (`curl -s --max-time 5 -o /dev/null http://127.0.0.1:$PORT<ready>` exits non-zero). If a process of the group is still there
   after 10 seconds, `kill -9 -- -$APP_PID` and check again. Never `pkill`, never `killall`, never a pid or group you did not start.
   When either check still fails, write `could not stop the app: <what is still alive>` in `## Notes`, so the owner stops it.
8. **Write what you did.** In `## Notes`, first this one line, in this form, with the numbers of step 2: `app: pid <APP_PID> port <PORT>`.
   A machine reads it, so it is the FIRST line of the walk notes and stands alone: no label and no other word before `app:` (backticks
   around it, or a `- ` bullet, are fine). Then the command started, the commands of
   steps 3 and 7 with their output (step 7's `ps` command, then the words `printed nothing`), and one line per scenario (its screenshot's file name
   and what it showed). Then the report's line, after `**Gate**`:
   `**Walked**: http://127.0.0.1:<port><ready> <n> scenarios, <m> screenshots`, `<n>` the scenarios walked (1 or more) and `<m>`
   the screenshots kept in step 6, equal to `<n>`.

## When you cannot walk

A browser tool you cannot reach, an app that does not start or never answers 200, a `walk` key that cannot be read: none of them is
a skip. Write `could not walk: <why>` in `## Notes`, write no `**Walked**` line, set `**Verdict**: FAIL` and return it, so the owner
sees it. The gate then refuses the report (`verdict-fail` and `walk-missing`), which is the point: a listed feature is not done until
it has been walked. If the app was started, stop it as step 7 says before you return, and say in `## Notes` that you did.

## What the walk does not prove

The gate checks that the line is there and well formed, never that the screenshots exist or show the scenarios: a report can claim
a walk nobody made, as it can claim a gate run. The control is the separation of builder and verifier, and the owner's look at the
screenshots. One walk is one browser, one machine and one run: it does not prove the page works in another browser, under load, or
on a screen of another size.
