import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

import feeds  # noqa: E402


class FeedNameTest(unittest.TestCase):
    def test_feed_name_drops_outer_spaces(self):
        self.assertEqual(feeds.feed_name("  News "), "News")


if __name__ == "__main__":
    unittest.main()
