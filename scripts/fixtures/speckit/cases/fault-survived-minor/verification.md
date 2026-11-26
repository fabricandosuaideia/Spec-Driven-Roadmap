# sample Verification

**Verdict**: PASS
**Verifier**: independent
**Base**: 3f2a9c1d0b7e4a55c6d8e9f01234567890abcdef
**Head**: 9a8b7c6d5e4f30211a2b3c4d5e6f708192a3b4c5
**Code hash**: sha256:0f1e2d3c4b5a69788796a5b4c3d2e1f00112233445566778899aabbccddeeff0
**Gate**: `python -m pytest -q` exit 0
**Round**: 1

## Criteria

| ID | Holds | Test | Evidence |
|---|---|---|---|
| FR-001 | yes | tests/test_notes.py::test_create_returns_201 | src/notes.py:42; tests/test_notes.py:10 |
| FR-002 | yes | tests/test_notes.py::test_blank_title_is_rejected | src/notes.py:57; tests/test_notes.py:31 |

## Faults

| Fault | Killed | Evidence |
|---|---|---|
| status 201 -> 200 | no | src/notes.py:42 |

## Findings

| ID | Severity | What | Closed |
|---|---|---|---|
| F-1 | minor | the mutant status 201 -> 200 survived: no test asserts the status | - |

## Notes

Prose in any language.
