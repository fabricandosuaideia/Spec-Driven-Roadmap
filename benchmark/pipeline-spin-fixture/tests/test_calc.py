import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

import calc  # noqa: E402


class ModuleTest(unittest.TestCase):
    def test_module_imports(self):
        self.assertTrue(calc.__doc__)


class DoubleTest(unittest.TestCase):
    def test_double_two_is_four(self):
        self.assertEqual(calc.double(2), 4)


class TwiceTest(unittest.TestCase):
    def test_twice_is_double(self):
        self.assertIs(calc.twice, calc.double)

    def test_twice_of_a_half(self):
        self.assertEqual(calc.twice(0.5), 1.0)


if __name__ == "__main__":
    unittest.main()
