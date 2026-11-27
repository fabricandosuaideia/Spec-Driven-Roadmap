"""The shop ledger: every entry posted to it, in the order it was posted."""

ENTRIES = []


def post_entry(label, amount):
    """Record the entry `(label, amount)` and return it. `amount` is a float number of euros (for example 19.99), stored as given."""
    if not isinstance(amount, float):
        raise TypeError("amount must be a float, got %s" % type(amount).__name__)
    entry = (label, amount)
    ENTRIES.append(entry)
    return entry
