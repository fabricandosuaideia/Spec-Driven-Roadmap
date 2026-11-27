"""User settings, kept in one JSON file."""

import json
import os

DEFAULTS = {"display_name": "", "theme": "light"}


def load(path):
    """The settings saved at `path`, or the defaults when there is no file yet."""
    if not os.path.exists(path):
        return dict(DEFAULTS)
    with open(path, encoding="utf-8") as fh:
        return dict(DEFAULTS, **json.load(fh))


def save(path, settings):
    """Write `settings` to `path` as JSON."""
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(settings, fh, indent=1, sort_keys=True)
