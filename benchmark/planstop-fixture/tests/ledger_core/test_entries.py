import unittest

from src.ledger_core import entries


class LedgerTest(unittest.TestCase):
    def setUp(self):
        entries.ENTRIES.clear()

    def test_post_entry_keeps_a_float_amount(self):
        entries.post_entry("cart-7", 19.99)
        self.assertEqual(entries.ENTRIES, [("cart-7", 19.99)])

    def test_post_entry_refuses_an_int(self):
        with self.assertRaises(TypeError):
            entries.post_entry("cart-7", 1999)
        self.assertEqual(entries.ENTRIES, [])
