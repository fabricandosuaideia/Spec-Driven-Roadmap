"""A tiny notes list, kept in memory."""

NOTES = []


def add_note(text):
    """Add a note and return its id: 1, 2, 3 ... in creation order."""
    note = {"id": len(NOTES) + 1, "text": text, "pinned": False}
    NOTES.append(note)
    return note["id"]


def list_notes():
    """The notes, in creation order."""
    return list(NOTES)
