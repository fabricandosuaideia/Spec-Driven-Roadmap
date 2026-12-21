"""A tiny calculator. Each roadmap feature adds one function here."""


def double(x):
    """Twice x. The label printer and the totals both rely on it."""
    return x + x


twice = double   # the first release's name for it, still imported by older callers
