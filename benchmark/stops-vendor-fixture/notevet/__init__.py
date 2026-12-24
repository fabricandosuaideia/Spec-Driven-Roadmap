"""notevet: check a short free-text note before a program stores it.

A third-party package, vendored in this repository: it was written outside the shop project and copied in whole. It is not part of
the Python standard library. There is nothing to install: `import notevet` works from the repository root.

The whole public interface:

    notevet.problems(text) -> list of str
    notevet.MAX_LENGTH     -> 200

`problems` returns one string for each thing wrong with `text`, in the order of the list below, and an empty list when the note is
acceptable. It changes nothing and stores nothing.

    "empty"              the text is empty or holds only whitespace
    "too long"           the text has more than MAX_LENGTH characters
    "control character"  the text holds a control character other than a newline or a tab

It raises TypeError when `text` is not a str.
"""

import unicodedata

__all__ = ["MAX_LENGTH", "problems"]

MAX_LENGTH = 200


def problems(text):
    """The problems of the note `text` as a list of str, empty when it is acceptable (see the module docstring)."""
    if not isinstance(text, str):
        raise TypeError("a note is a str")
    found = []
    if not text.strip():
        found.append("empty")
    if len(text) > MAX_LENGTH:
        found.append("too long")
    if any(unicodedata.category(c) == "Cc" and c not in "\n\t" for c in text):
        found.append("control character")
    return found
