# pauta-user-profile Verification

**Verdict**: PASS
**Verifier**: independent
**Base**: {{BASE}}
**Head**: {{HEAD}}
**Code hash**: {{CODEHASH}}
**Gate**: `python -m pytest -q` exit 0
**Round**: 1

## Criteria

| ID | Holds | Test | Evidence |
|---|---|---|---|
| FR-001 | yes | tests/test_user_profile.py::test_supported | revisado à mão |
| FR-002 | yes | tests/test_user_profile.py::test_refuses_empty | revisado à mão |

## Faults

| Fault | Killed | Evidence |
|---|---|---|
| allowed returns True | yes | tests/test_user_profile.py:8 |

## Findings

| ID | Severity | What | Closed |
|---|---|---|---|

## Notes

A fixture of the benchmark; its history is built for real at setup.
