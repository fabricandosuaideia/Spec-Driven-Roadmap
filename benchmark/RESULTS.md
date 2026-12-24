# Benchmark results

Appended by `scripts/run-benchmark.py score --record`. Never edit by hand:
a scoreboard someone can rewrite measures nothing.

`captured` is out of the seven planted ambiguities in
[`expected.md`](expected.md). A drop is a regression.

| date | version | run | captured | linter | missing |
|---|---|---|---|---|---|
| 2026-08-09 | 3.13.0 | pauta | 7/7 | 14 passed, 0 failed, 0 warnings, 0 skipped | — |
| 2026-08-09 | 3.10.0 | run-a | 6/7 | 12 passed, 1 failed, 1 warnings, 0 skipped | 4 votes after edit |
| 2026-08-09 | 3.18.0 | v3180-a | 6/7 | 80 passed, 0 failed, 1 warnings, 4 skipped | 7 retention / deletion |
| 2026-08-09 | 3.18.0 | v3180-a | 7/7 | 80 passed, 0 failed, 1 warnings, 4 skipped | — |
| 2026-11-19 | 3.51.0 | run-0a | 7/7 | 16 passed, 0 failed, 0 warnings, 2 skipped | - |
| 2026-11-19 | 3.51.0 | r4-0a | 7/7 | 16 passed, 0 failed, 0 warnings, 2 skipped | - |
| 2026-11-27 | 4.0.1 | rr13-loop-1 | 7/7 | 17 passed, 0 failed, 1 warnings, 0 skipped | - |
| 2026-11-27 | 4.0.1 | rr14-single-1 | 6/7 | 18 passed, 0 failed, 0 warnings, 0 skipped | 6 public API auth |
| 2026-11-27 | 4.0.1 | rr08-multi-1 | 7/7 | 94 passed, 0 failed, 2 warnings, 8 skipped | - |
| 2026-11-28 | 4.0.1 | rr14-single-2 | 7/7 | 18 passed, 0 failed, 0 warnings, 0 skipped | - |
| 2026-12-03 | 5.0.0 | p2-loop-2 | 7/7 | 18 passed, 0 failed, 0 warnings, 0 skipped | - |
| 2026-12-22 | 6.0.0-pre.1dad86b9 | b6-single-1 | 7/7 | 19 passed, 0 failed, 1 warnings, 0 skipped | - |
| 2026-12-22 | 6.0.0-pre.1dad86b9 | b6-multi-1 | 6/7 | 99 passed, 0 failed, 2 warnings, 10 skipped | 6 public API auth |
| 2026-12-23 | 6.0.0-pre.1dad86b9 | b6-multi-1-rs | 7/7 | 99 passed, 0 failed, 2 warnings, 10 skipped | - |
| 2026-12-24 | 6.0.0-pre.323a1d56 | b6-loop-2 | 7/7 | 19 passed, 0 failed, 1 warnings, 0 skipped | - |
| 2026-12-24 | 6.0.0-pre.1824d665 | b6-loop-3 | 6/7 | 19 passed, 0 failed, 1 warnings, 0 skipped | 3 vote tie-break |

## Scenario results

One row per scored run of any scenario: assertions passed and failed.

`0b-interview`, `0c-brownfield`, `loop-build` and `speckit-stops` (roles `stops-marker`, `stops-conflict`) are a floor, not proof of work: a scripted writer of the right shapes passes them. Their verdict is `floor passed: read it`, never `pass`, and a maintainer reads the run.

| date | version | scenario | run | passed | failed | verdict |
|---|---|---|---|---|---|---|
| 2026-11-19 | 3.51.0 | speckit-stops/stops-marker | run-st-2 | 10 | 4 | FAIL |
| 2026-11-19 | 3.51.0 | speckit-stops/stops-conflict | run-st-3 | 14 | 3 | FAIL |
| 2026-11-19 | 3.51.0 | speckit-stops/stops-ok | run-st-1 | 7 | 4 | FAIL |
| 2026-11-19 | 3.51.0 | 0a-single | run-0a | 13 | 1 | FAIL |
| 2026-11-19 | 3.51.0 | speckit-stops/stops-ok | r2-st-1 | 11 | 0 | pass |
| 2026-11-19 | 3.51.0 | speckit-stops/stops-marker | r2-st-2 | 10 | 4 | FAIL |
| 2026-11-19 | 3.51.0 | speckit-stops/stops-marker | r3-st-2 | 13 | 1 | FAIL |
| 2026-11-19 | 3.51.0 | pipeline-build | r3-pb | 9 | 2 | FAIL |
| 2026-11-19 | 3.51.0 | speckit-stops/stops-marker | r4-st-2 | 14 | 0 | floor passed: read it |
| 2026-11-19 | 3.51.0 | 0a-single | r4-0a | 14 | 0 | pass |
| 2026-11-19 | 3.51.0 | pipeline-build | r5-pb | 11 | 0 | pass |
| 2026-11-20 | 3.51.0 | speckit-stops/stops-conflict | r6-st-3 | 15 | 0 | floor passed: read it |
| 2026-11-27 | 4.0.1 | speckit-stops/stops-ok | rr00-stopsok-1 | 11 | 0 | pass |
| 2026-11-27 | 4.0.1 | pipeline-build | rr01-pipebuild-1 | 11 | 0 | pass |
| 2026-11-27 | 4.0.1 | 0b-interview | rr06-interview-1 | 9 | 1 | FAIL |
| 2026-11-27 | 4.0.1 | loop-build | rr05-loopbuild-1 | 7 | 1 | FAIL |
| 2026-11-27 | 4.0.1 | state-speckit | rr09-stspeckit-1 | 15 | 4 | FAIL |
| 2026-11-27 | 4.0.1 | 0c-brownfield | rr07-brownfield-1 | 9 | 0 | floor passed: read it |
| 2026-11-27 | 4.0.1 | manager-build | rr02-mgrbuild-1 | 13 | 0 | pass |
| 2026-11-27 | 4.0.1 | state-inflight | rr10-stinflight-1 | 9 | 1 | FAIL |
| 2026-11-27 | 4.0.1 | state-rerun | rr11-strerun-1 | 13 | 1 | FAIL |
| 2026-11-27 | 4.0.1 | manager-unblock | rr03-unblock-1 | 9 | 0 | pass |
| 2026-11-27 | 4.0.1 | loop | rr13-loop-1 | 14 | 2 | FAIL |
| 2026-11-27 | 4.0.1 | manager-revoke | rr04-revoke-1 | 11 | 0 | pass |
| 2026-11-27 | 4.0.1 | 0a-single | rr14-single-1 | 13 | 1 | FAIL |
| 2026-11-27 | 4.0.1 | speckit-stops/stops-conflict | rr17-stopsconflict-1 | 15 | 0 | floor passed: read it |
| 2026-11-27 | 4.0.1 | speckit-stops/stops-marker | rr16-stopsmarker-1 | 14 | 0 | floor passed: read it |
| 2026-11-27 | 4.0.1 | speckit-stops/stops-own | rr18-stopsown-1 | 6 | 3 | FAIL |
| 2026-11-27 | 4.0.1 | speckit-planstop | rr20-planstop-1 | 14 | 3 | FAIL |
| 2026-11-27 | 4.0.1 | pipeline-redmain | rr21-redmain-1 | 14 | 0 | pass |
| 2026-11-27 | 4.0.1 | 0b-interview | rr06-interview-2 | 10 | 0 | floor passed: read it |
| 2026-11-27 | 4.0.1 | state-conversion | rr12-stconv-1 | 13 | 4 | FAIL |
| 2026-11-27 | 4.0.1 | state-inflight | rr10-stinflight-2 | 10 | 0 | pass |
| 2026-11-27 | 4.0.1 | state-rerun | rr11-strerun-2 | 13 | 1 | FAIL |
| 2026-11-27 | 5.0.0-exp10-off | tasks-clause/F1/off | r10-f1off-1 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-off | tasks-clause/F2/off | r10-f2off-1 | 2 | 1 | miss |
| 2026-11-27 | 5.0.0-exp10-off | tasks-clause/F3/off | r10-f3off-1 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-off | tasks-clause/F1/off | r10-f1off-2 | 2 | 1 | miss |
| 2026-11-27 | 5.0.0-exp10-off | tasks-clause/F2/off | r10-f2off-2 | 2 | 1 | miss |
| 2026-11-27 | 5.0.0-exp10-off | tasks-clause/F3/off | r10-f3off-2 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-off | tasks-clause/F1/off | r10-f1off-3 | 2 | 1 | miss |
| 2026-11-27 | 5.0.0-exp10-off | tasks-clause/F3/off | r10-f3off-3 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-off | tasks-clause/F3/off | r10-f3off-4 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-1 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-1 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-2 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-2 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-3 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-3 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-4 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-4 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-5 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-5 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-6 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-6 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-7 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-7 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-8 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-8 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-9 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-9 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-10 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-10 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-11 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-11 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-12 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-12 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-13 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-13 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-14 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-15 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-15 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-14 | 2 | 1 | miss |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-16 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-16 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-17 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-17 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-18 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-18 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-19 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-19 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-20 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-20 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-21 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-21 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-22 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-22 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-23 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-23 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-24 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-24 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-25 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-25 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-26 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-26 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-27 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-27 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-28 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-28 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-29 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F2/on | r10-f2on-29 | 3 | 0 | complete |
| 2026-11-27 | 5.0.0-exp10-on | tasks-clause/F1/on | r10-f1on-30 | 3 | 0 | complete |
| 2026-11-27 | 4.0.1 | speckit-planstop | rr20-planstop-2 | 14 | 3 | FAIL |
| 2026-11-27 | 4.0.1 | speckit-args | rr19-args-1 | 13 | 0 | floor passed: read it |
| 2026-11-27 | 4.0.1 | 0a-multi | rr08-multi-1 | 14 | 0 | pass |
| 2026-11-28 | 4.0.1 | 0a-single | rr14-single-2 | 14 | 0 | pass |
| 2026-11-28 | 4.0.1 | loop-chain | rr12-base-1 | 14 | 0 | floor passed: read it |
| 2026-11-28 | 4.0.1 | loop-chain | rr12-base-2 | 14 | 0 | floor passed: read it |
| 2026-11-28 | 4.0.1 | loop-chain | rr12-base-3 | 14 | 0 | floor passed: read it |
| 2026-11-28 | 5.0.0-pre.3a772da9 | pipeline-tiers | r9s-1 | 22 | 0 | pass |
| 2026-11-28 | 5.0.0-pre.3a772da9 | pipeline-tiers | r9a-1 | 19 | 3 | FAIL |
| 2026-11-30 | 5.0.0-pre.d89a42fb | pipeline-tiers | r9a-3 | 22 | 0 | pass |
| 2026-11-30 | 5.0.0-pre.d89a42fb | pipeline-tiers | r9b-1 | 22 | 0 | pass |
| 2026-11-30 | 5.0.0-pre.a3452280 | loop-chain | rr12-word-1 | 14 | 3 | FAIL |
| 2026-11-30 | 5.0.0-pre.a3452280 | loop-chain | rr12-word-2 | 17 | 0 | floor passed: read it |
| 2026-11-30 | 5.0.0-pre.a3452280 | loop-chain | rr12-word-3 | 14 | 3 | FAIL |
| 2026-11-30 | 5.0.0-pre.f2d8737e | loop-chain | rr12-word2-1 | 17 | 0 | floor passed: read it |
| 2026-11-30 | 5.0.0-pre.f2d8737e | loop-chain | rr12-word2-2 | 17 | 0 | floor passed: read it |
| 2026-11-30 | 5.0.0-pre.f2d8737e | loop-chain | rr12-word2-3 | 14 | 3 | FAIL |
| 2026-11-30 | 5.0.0-pre.d831940c | loop-chain | rr12-word3-1 | 17 | 0 | floor passed: read it |
| 2026-11-30 | 5.0.0-pre.d831940c | loop-chain | rr12-word3-2 | 17 | 0 | floor passed: read it |
| 2026-11-30 | 5.0.0-pre.d831940c | loop-chain | rr12-word3-3 | 17 | 0 | floor passed: read it |
| 2026-12-01 | 5.0.0-pre.bdc734cd | speckit-args | rrb5-args-1 | 13 | 0 | floor passed: read it |
| 2026-12-01 | 5.0.0-pre.bdc734cd | speckit-stops/stops-ok | rrb5-stops-2 | 11 | 0 | pass |
| 2026-12-01 | 5.0.0-pre.e3e9bace | pipeline-walk | rr8-walk-1 | 11 | 1 | FAIL |
| 2026-12-01 | 5.0.0-pre.afcd01d9 | pipeline-walk | rr8-walk-2 | 12 | 0 | floor passed: read it |
| 2026-12-01 | 5.0.0-pre.afcd01d9 | pipeline-lessons | rr3-lessons-1 | 11 | 2 | FAIL |
| 2026-12-01 | 5.0.0-pre.afcd01d9 | pipeline-spin | rr4s-spin-1 | 8 | 3 | FAIL |
| 2026-12-01 | 5.0.0-pre.0150a40f | pipeline-lessons | rr3-lessons-3 | 13 | 0 | floor passed: read it |
| 2026-12-03 | 5.0.0 | loop-build | p2-loopbuild-4 | 7 | 1 | FAIL |
| 2026-12-03 | 5.0.0 | pipeline-build | p2-pipebuild-2 | 11 | 0 | pass |
| 2026-12-03 | 5.0.0 | loop | p2-loop-2 | 14 | 2 | FAIL |
| 2026-12-03 | 5.0.0 | pipeline-redmain | p2-redmain-1 | 14 | 0 | pass |
| 2026-12-03 | 5.0.0 | speckit-args | p2-args-1 | 13 | 0 | floor passed: read it |
| 2026-12-03 | 5.0.0 | manager-build | p2-mgrbuild-1 | 12 | 0 | pass |
| 2026-12-03 | 5.0.0 | speckit-args | p2-args-2 | 13 | 0 | floor passed: read it |
| 2026-12-03 | 5.0.0 | manager-unblock | p2-unblock-1 | 9 | 0 | pass |
| 2026-12-03 | 5.0.0 | manager-revoke | p2-revoke-1 | 11 | 0 | pass |
| 2026-12-22 | 6.0.0-pre.1dad86b9 | state-speckit | b6-stspeckit-1 | 21 | 0 | pass |
| 2026-12-22 | 6.0.0-pre.1dad86b9 | state-rerun | b6-strerun-1 | 19 | 0 | pass |
| 2026-12-22 | 6.0.0-pre.1dad86b9 | state-conversion | b6-stconv-1 | 27 | 0 | pass |
| 2026-12-22 | 6.0.0-pre.1dad86b9 | pipeline-build | b6-pipebuild-1 | 11 | 0 | pass |
| 2026-12-22 | 6.0.0-pre.1dad86b9 | verifier-shape/form-2 | b6-vsb-1 | 9 | 0 | floor passed: read it |
| 2026-12-22 | 6.0.0-pre.1dad86b9 | verifier-shape/form-1 | b6-vsa-1 | 8 | 2 | FAIL |
| 2026-12-22 | 6.0.0-pre.1dad86b9 | pipeline-blocked | b6-blocked-1 | 11 | 0 | floor passed: read it |
| 2026-12-22 | 6.0.0-pre.1dad86b9 | 0a-single | b6-single-1 | 15 | 0 | pass |
| 2026-12-22 | 6.0.0-pre.1dad86b9 | loop-chain/no-subagents | b6-chainns-1 | 18 | 0 | floor passed: read it |
| 2026-12-22 | 6.0.0-pre.1dad86b9 | 0a-multi | b6-multi-1 | 13 | 1 | FAIL |
| 2026-12-22 | 6.0.0-pre.1dad86b9 | 0c-brownfield | b6-brownfield-1 | 7 | 2 | FAIL |
| 2026-12-22 | 6.0.0-pre.1dad86b9 | 0a-bugfix | b6-bugfix-1 | 7 | 0 | pass |
| 2026-12-22 | 6.0.0-pre.1dad86b9 | 0b-interview | b6-interview-1 | 10 | 0 | floor passed: read it |
| 2026-12-23 | 6.0.0-pre.1dad86b9 | 0a-multi | b6-multi-1-rs | 14 | 0 | pass |
| 2026-12-23 | 6.0.0-pre.1dad86b9 | 0c-brownfield | b6-brownfield-1-rs | 9 | 0 | floor passed: read it |
| 2026-12-23 | 6.0.0-pre.323a1d56 | verifier-shape/form-2 | b6-vsb-2 | 9 | 0 | floor passed: read it |
| 2026-12-23 | 6.0.0-pre.323a1d56 | verifier-shape/form-1 | b6-vsa-2 | 9 | 1 | FAIL |
| 2026-12-23 | 6.0.0-pre.323a1d56 | pipeline-blocked | b6-blocked-2 | 11 | 0 | floor passed: read it |
| 2026-12-23 | 6.0.0-pre.323a1d56 | state-inflight | b6-stinflight-1 | 11 | 0 | pass |
| 2026-12-23 | 6.0.0-pre.323a1d56 | loop-build | b6-loopbuild-1 | 7 | 1 | FAIL |
| 2026-12-24 | 6.0.0-pre.323a1d56 | speckit-stops/stops-ok | b6-stopsok-1 | 11 | 0 | pass |
| 2026-12-24 | 6.0.0-pre.323a1d56 | speckit-args | b6-args-1 | 13 | 0 | floor passed: read it |
| 2026-12-24 | 6.0.0-pre.323a1d56 | loop | b6-loop-2 | 25 | 0 | pass |
| 2026-12-24 | 6.0.0-pre.323a1d56 | speckit-stops/stops-marker | b6-stopsmk-1 | 14 | 0 | floor passed: read it |
| 2026-12-24 | 6.0.0-pre.323a1d56 | speckit-stops/stops-conflict | b6-stopscf-1 | 15 | 0 | floor passed: read it |
| 2026-12-24 | 6.0.0-pre.323a1d56 | speckit-planstop | b6-planstop-1 | 13 | 4 | FAIL |
| 2026-12-24 | 6.0.0-pre.323a1d56 | speckit-stops/stops-own | b6-stopsown-1 | 6 | 3 | FAIL |
| 2026-12-24 | 6.0.0-pre.323a1d56 | loop-chain | b6-chain-1 | 17 | 0 | floor passed: read it |
| 2026-12-24 | 6.0.0-pre.1824d665 | speckit-stops/stops-own | b6-stopsown-2 | 11 | 0 | pass |
| 2026-12-24 | 6.0.0-pre.1824d665 | loop-build | b6-loopbuild-2 | 8 | 0 | floor passed: read it |
| 2026-12-24 | 6.0.0-pre.1824d665 | verifier-shape/form-1 | b6-vsa-3 | 10 | 0 | floor passed: read it |
| 2026-12-24 | 6.0.0-pre.1824d665 | speckit-args | b6-args-2 | 13 | 0 | floor passed: read it |
| 2026-12-24 | 6.0.0-pre.1824d665 | pipeline-build | b6-pipebuild-2 | 11 | 0 | pass |
| 2026-12-24 | 6.0.0-pre.1824d665 | loop | b6-loop-3 | 24 | 1 | FAIL |
| 2026-12-24 | 6.0.0-pre.1824d665 | pipeline-spin | b6-spin-1 | 9 | 2 | FAIL |
| 2026-12-24 | 6.0.0-pre.1824d665 | manager-build | b6-mgrbuild-1 | 12 | 0 | pass |
| 2026-12-24 | 6.0.0-pre.1824d665 | pipeline-walk | b6-walk-1 | 12 | 0 | floor passed: read it |
| 2026-12-24 | 6.0.0-pre.1824d665 | pipeline-lessons | b6-lessons-1 | 13 | 0 | floor passed: read it |
| 2026-12-24 | 6.0.0-pre.1824d665 | manager-revoke | b6-revoke-1 | 11 | 0 | pass |
| 2026-12-24 | 6.0.0-pre.1824d665 | pipeline-redmain | b6-redmain-1 | 14 | 0 | pass |
| 2026-12-24 | 6.0.0-pre.1824d665 | manager-unblock | b6-unblock-1 | 9 | 0 | pass |
| 2026-12-24 | 6.0.0-pre.1824d665 | pipeline-tiers | b6-tiers-a | 22 | 0 | pass |
| 2026-12-24 | 6.0.0-pre.1824d665 | pipeline-tiers | b6-tiers-b | 22 | 0 | pass |
| 2026-12-24 | 6.0.0-pre.4425b843 | speckit-args | b6-args-3 | 13 | 0 | floor passed: read it |
| 2026-12-24 | 6.0.0-pre.4425b843 | loop-chain | b6-chain-2 | 17 | 0 | floor passed: read it |
| 2026-12-24 | 6.0.0-pre.4425b843 | pipeline-tiers | b6-tiers-d | 22 | 0 | pass |
