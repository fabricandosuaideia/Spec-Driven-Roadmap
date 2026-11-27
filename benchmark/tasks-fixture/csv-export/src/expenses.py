"""Expenses recorded in memory, each one (date as YYYY-MM-DD, category, amount in whole cents)."""

EXPENSES = []


def add_expense(date, category, amount_cents):
    """Record one expense, in the order it was added."""
    EXPENSES.append((date, category, amount_cents))
