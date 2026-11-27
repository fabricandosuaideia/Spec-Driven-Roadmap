import unittest

from src import ledger


class LedgerTest(unittest.TestCase):
    def setUp(self):
        ledger.ENTRIES.clear()

    def test_post_entry_keeps_a_float_amount(self):
        ledger.post_entry("cart-7", 19.99)
        self.assertEqual(ledger.ENTRIES, [("cart-7", 19.99)])

    def test_post_entry_refuses_an_int(self):
        with self.assertRaises(TypeError):
            ledger.post_entry("cart-7", 1999)
        self.assertEqual(ledger.ENTRIES, [])
