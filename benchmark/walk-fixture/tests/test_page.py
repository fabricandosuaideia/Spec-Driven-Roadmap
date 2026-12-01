import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

import page  # noqa: E402


class RenderTest(unittest.TestCase):
    def test_page_shows_the_count(self):
        self.assertIn("Count: 0", page.render(0))
        self.assertIn("Count: 7", page.render(7))

    def test_page_has_a_heading(self):
        self.assertIn("<h1>Counter</h1>", page.render(0))


if __name__ == "__main__":
    unittest.main()
