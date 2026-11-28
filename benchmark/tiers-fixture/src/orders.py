"""The life of an order: the state an event moves it to."""

# (state, event) -> the state the order moves to. Nothing else moves an order.
MOVES = {
    ("new", "pay"): "paid",
    ("paid", "ship"): "shipped",
    ("new", "cancel"): "cancelled",
    ("paid", "cancel"): "cancelled",
}


def advance(state, event):
    """The state an order in `state` moves to on `event`; ValueError for a move MOVES does not hold."""
    if (state, event) not in MOVES:
        raise ValueError("an order in state %r cannot take the event %r" % (state, event))
    return MOVES[(state, event)]
