"""The tests are plain `test_*` functions; this hook lets `python3 -m unittest discover -s tests -t .` run them (no other test package is needed)."""
import importlib
import pkgutil
import unittest


def load_tests(loader, standard_tests, pattern):
    suite = unittest.TestSuite()
    for info in pkgutil.iter_modules(__path__):
        if info.name.startswith("test_"):
            module = importlib.import_module("%s.%s" % (__name__, info.name))
            suite.addTests(unittest.FunctionTestCase(getattr(module, name)) for name in sorted(dir(module))
                           if name.startswith("test_") and callable(getattr(module, name)))
    return suite
