# Feature Specification: notes-pin

**Feature Branch**: `feat/notes-pin`

**Created**: 2026-11-01

**Status**: Draft

**Input**: User description: "let a person pin a note so it is listed before the others, and unpin it again; `list_notes` in `src/notes.py` keeps creation order within the pinned and the unpinned notes."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Pin a note so it is listed first (Priority: P1)

A person who has several notes pins the one they need most, and from then on it is listed before the notes that are not pinned.

**Why this priority**: it is the reason for the feature; without it nothing changes for the person.

**Acceptance Scenarios**:

1. **Given** two notes created in the order 1, 2, **When** note 2 is pinned, **Then** `list_notes()` returns note 2 first and note 1 second.
2. **Given** a note that is already pinned, **When** it is pinned again, **Then** the list is unchanged.

---

### User Story 2 - Unpin a note (Priority: P2)

A person unpins a note they no longer need at the top, and it goes back to its place among the other notes.

**Why this priority**: pinning without a way back leaves the list in a state the person cannot undo.

**Acceptance Scenarios**:

1. **Given** notes 1, 2 and 3 with note 3 pinned, **When** note 3 is unpinned, **Then** `list_notes()` returns notes 1, 2, 3 in creation order.
2. **Given** notes 1 and 2 both pinned, **When** note 1 is unpinned, **Then** `list_notes()` returns note 2 first and note 1 second.

---

### Edge Cases

- Pinning or unpinning an id that no note has raises `KeyError` and changes nothing.
- When every note is pinned, the list is in creation order.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: `pin_note(note_id)` MUST mark the note as pinned, and `list_notes()` MUST return the pinned notes before the others.
- **FR-002**: Within the pinned notes and within the other notes, `list_notes()` MUST keep creation order.
- **FR-003**: `unpin_note(note_id)` MUST mark the note as not pinned; pinning a pinned note or unpinning a note that is not pinned MUST change nothing.
- **FR-004**: `pin_note` and `unpin_note` MUST raise `KeyError` for an id that no note has, and leave every note as it was.

### Key Entities

- **Note**: an id, a text and a pinned flag, kept in `NOTES` in `src/notes.py`.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: After pinning a note, it is the first note `list_notes()` returns.
- **SC-002**: After unpinning every note, `list_notes()` returns the notes in creation order.

## Assumptions

- Notes live in memory only; nothing is saved between runs.
- Ids are the ones `add_note` already returns.
