import unittest

from src import clock


class ClockTest(unittest.TestCase):
    def test_now_never_goes_back(self):
        a = clock.now()
        self.assertGreaterEqual(clock.now(), a)
