# Implementation Plan: notes-pin

**Branch**: `feat/notes-pin` | **Date**: 2026-11-01 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/notes-pin/spec.md`

## Summary

Add `pin_note(note_id)` and `unpin_note(note_id)` to `src/notes.py`, and make `list_notes()` return the pinned notes first, each group in creation order.

## Technical Context

**Language/Version**: Python 3.10 or later

**Primary Dependencies**: none (standard library only)

**Storage**: in memory, the `NOTES` list of `src/notes.py`

**Testing**: `tests/test_notes.py`, run with `python3 -m unittest discover -s tests -t .`

**Target Platform**: any platform with Python 3

**Project Type**: library

**Performance Goals**: N/A

**Constraints**: no new dependency; the note dictionaries keep their existing keys

**Scale/Scope**: a few hundred notes at most

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

The change is local to `src/notes.py`, adds no dependency, pushes nothing and keeps the ordering rule in `list_notes()`: no principle is violated.

## Project Structure

### Documentation (this feature)

```text
specs/notes-pin/
├── spec.md
├── plan.md
└── tasks.md
```

### Source Code (repository root)

```text
src/
└── notes.py

tests/
└── test_notes.py
```

**Structure Decision**: single project; the feature lives in `src/notes.py`.

## Complexity Tracking

None: the Constitution Check has no violation.
