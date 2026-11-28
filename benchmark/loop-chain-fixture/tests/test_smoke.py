import unittest


class SmokeTest(unittest.TestCase):
    def test_votes_module_imports(self):
        from src import votes
        self.assertTrue(hasattr(votes, "__name__"))
