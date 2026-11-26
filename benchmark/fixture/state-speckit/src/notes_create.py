"""Create a note."""
NOTES = []


def create(title, body=""):
    if not title.strip():
        raise ValueError("title is required")
    note = {"title": title, "body": body}
    NOTES.append(note)
    return note
