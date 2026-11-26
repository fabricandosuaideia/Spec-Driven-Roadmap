# notes-list Verification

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
| FR-001 | yes | tests/test_notes_list.py::test_newest_first | src/notes_list.py:6; tests/test_notes_list.py:6 |
| FR-002 | yes | tests/test_notes_list.py::test_empty_store_lists_nothing | src/notes_list.py:6; tests/test_notes_list.py:11 |

## Faults

| Fault | Killed | Evidence |
|---|---|---|
| return the list in storage order | no | tests/test_notes_list.py:6 |

## Findings

| ID | Severity | What | Closed |
|---|---|---|---|

## Notes

A fixture of the benchmark: the history around it is built for real at setup.
