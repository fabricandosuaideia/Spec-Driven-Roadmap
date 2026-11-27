"""A tiny shop: carts hold lines priced in whole cents."""

CURRENCY = "EUR"

# The promotion codes and what each takes off: a whole percentage, rounded down to whole cents. A code that is not listed is not valid.
PROMO_CODES = {"SAVE10": 10, "SAVE25": 25}


def line_total(price_cents, quantity):
    """What one line costs, in cents: `price_cents` times `quantity`."""
    return price_cents * quantity


def cart_total(lines):
    """Sum of (price_cents, quantity) lines, in cents."""
    return sum(line_total(p, q) for p, q in lines)
