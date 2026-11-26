"""List notes, newest first."""
from src import notes_create


def list_notes():
    return list(reversed(notes_create.NOTES))
