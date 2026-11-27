import unittest

from src import expenses


class ExpensesTest(unittest.TestCase):
    def setUp(self):
        expenses.EXPENSES.clear()

    def test_add_expense_keeps_the_order(self):
        expenses.add_expense("2026-03-01", "food", 1250)
        expenses.add_expense("2026-03-02", "rent", 90000)
        self.assertEqual([e[1] for e in expenses.EXPENSES], ["food", "rent"])
