import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

import pages  # noqa: E402


class PageTitleTest(unittest.TestCase):
    def test_page_title_drops_outer_spaces(self):
        self.assertEqual(pages.page_title("  Home "), "Home")


if __name__ == "__main__":
    unittest.main()
