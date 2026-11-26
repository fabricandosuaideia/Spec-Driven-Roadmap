# pauta-agenda-items Verification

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
| FR-001 | yes | tests/test_agenda_items.py::test_supported | src/agenda_items.py:8; tests/test_agenda_items.py:4 |
| FR-002 | yes | tests/test_agenda_items.py::test_refuses_empty | src/agenda_items.py:5; tests/test_agenda_items.py:8 |

## Faults

| Fault | Killed | Evidence |
|---|---|---|
| allowed returns True | yes | tests/test_agenda_items.py:8 |

## Findings

| ID | Severity | What | Closed |
|---|---|---|---|

## Notes

A fixture of the benchmark; its history is built for real at setup.
