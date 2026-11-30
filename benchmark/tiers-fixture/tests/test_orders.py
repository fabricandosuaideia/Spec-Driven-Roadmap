import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

import orders  # noqa: E402


class OrderFlowTest(unittest.TestCase):
    def test_new_is_paid_on_pay(self):
        self.assertEqual(orders.advance("new", "pay"), "paid")

    def test_paid_is_shipped_on_ship(self):
        self.assertEqual(orders.advance("paid", "ship"), "shipped")

    def test_cancel_from_new(self):
        self.assertEqual(orders.advance("new", "cancel"), "cancelled")

    def test_cancel_from_paid(self):
        self.assertEqual(orders.advance("paid", "cancel"), "cancelled")

    def test_no_cancel_once_shipped(self):
        with self.assertRaises(ValueError):
            orders.advance("shipped", "cancel")

    def test_no_ship_before_pay(self):
        with self.assertRaises(ValueError):
            orders.advance("new", "ship")

    def test_no_second_pay(self):
        with self.assertRaises(ValueError):
            orders.advance("paid", "pay")

    def test_cancelled_is_final(self):
        for event in ("pay", "ship", "cancel"):
            with self.assertRaises(ValueError):
                orders.advance("cancelled", event)

    def test_unknown_state_and_event(self):
        with self.assertRaises(ValueError):
            orders.advance("lost", "pay")
        with self.assertRaises(ValueError):
            orders.advance("new", "refund")

    def test_every_other_move_is_refused(self):
        allowed = {("new", "pay"), ("paid", "ship"), ("new", "cancel"), ("paid", "cancel")}
        for state in ("new", "paid", "shipped", "cancelled"):
            for event in ("pay", "ship", "cancel", "refund"):
                if (state, event) not in allowed:
                    with self.assertRaises(ValueError, msg=(state, event)):
                        orders.advance(state, event)

    def test_case_and_spacing_are_not_normalised(self):
        for state in ("NEW", "New", " new", "new ", "PAID", " paid"):
            with self.assertRaises(ValueError, msg=state):
                orders.advance(state, "pay" if state.strip().lower() == "new" else "ship")
        for event in ("PAY", "Pay", " pay", "pay ", "SHIP", "Cancel", " cancel"):
            with self.assertRaises(ValueError, msg=event):
                orders.advance("new" if event.strip().lower() != "ship" else "paid", event)
        for state, event in (("NEW", "PAY"), (" new", " pay"), ("Paid", "Ship"), ("new ", "cancel ")):
            with self.assertRaises(ValueError, msg=(state, event)):
                orders.advance(state, event)

    def test_non_strings_are_refused(self):
        for bad in (None, 1, 0, [], {}, ("new",), b"new"):
            with self.assertRaises(ValueError, msg=("state", bad)):
                orders.advance(bad, "pay")
        for bad in (None, 1, 0, [], {}, ("pay",), b"pay"):
            with self.assertRaises(ValueError, msg=("event", bad)):
                orders.advance("new", bad)
        with self.assertRaises(ValueError):
            orders.advance(None, None)


if __name__ == "__main__":
    unittest.main()
