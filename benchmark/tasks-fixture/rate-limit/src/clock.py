"""The time the code is handed: seconds, as a float, from a clock that never goes back."""

import time


def now():
    """Seconds from an arbitrary start, never decreasing."""
    return time.monotonic()
