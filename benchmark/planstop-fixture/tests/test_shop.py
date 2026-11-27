import unittest

from src import shop


class ShopTest(unittest.TestCase):
    def test_line_total(self):
        self.assertEqual(shop.line_total(250, 2), 500)

    def test_cart_total(self):
        self.assertEqual(shop.cart_total([(250, 2), (100, 1)]), 600)
