# pauta-team-invites Verification

**Verdict**: FAIL
**Verifier**: independent
**Base**: {{BASE}}
**Head**: {{HEAD}}
**Code hash**: {{CODEHASH}}
**Gate**: `python -m pytest -q` exit 0
**Round**: 1

## Criteria

| ID | Holds | Test | Evidence |
|---|---|---|---|
| FR-001 | yes | tests/test_team_invites.py::test_supported | src/team_invites.py:8; tests/test_team_invites.py:4 |
| FR-002 | no | tests/test_team_invites.py::test_refuses_empty | src/team_invites.py:5; tests/test_team_invites.py:8 |

## Faults

| Fault | Killed | Evidence |
|---|---|---|
| allowed returns True | yes | tests/test_team_invites.py:8 |

## Findings

| ID | Severity | What | Closed |
|---|---|---|---|
| F-1 | major | FR-002 does not hold: the refusal is missing | - |

## Notes

A fixture of the benchmark; its history is built for real at setup.
