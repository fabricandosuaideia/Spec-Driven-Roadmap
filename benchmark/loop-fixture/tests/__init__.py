"""Lets `python3 -m unittest discover -s tests -t .` run every test under tests/: unittest classes and plain `test_*` functions, in any `test*.py` file at
any depth. A test shape it cannot run (a coroutine or generator, a `Test*` class that is not a TestCase) fails; it is never skipped."""
import importlib
import inspect
import os
import unittest


def _not_run(label, why):
    def fail():
        raise AssertionError("%s was not run: %s" % (label, why))
    return unittest.FunctionTestCase(fail, description=label)


def _unrunnable(func):
    return inspect.iscoroutinefunction(func) or inspect.isgeneratorfunction(func) or inspect.isasyncgenfunction(func)


def _plain(func, label):
    if _unrunnable(func):
        return _not_run(label, "it is a coroutine or a generator")

    def call():
        result = func()
        if result is not None:
            getattr(result, "close", lambda: None)()
            raise AssertionError("%s returned %s instead of None, so nothing shows that it ran" % (label, type(result).__name__))
    call.__name__ = func.__name__   # the failure's header then names the test
    return unittest.FunctionTestCase(call, description=label)


def _cases(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from _cases(item)
        else:
            yield item


def _module_names():
    """Every `test*.py` under this directory and every package `__init__.py` below it, with or without an `__init__.py` on the way."""
    top = __path__[0]
    for folder, dirs, files in os.walk(top):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__" and not d.startswith("."))
        inside = os.path.relpath(folder, top)
        parts = [__name__] + ([] if inside == "." else inside.split(os.sep))
        for name in sorted(files):
            if name == "__init__.py" and inside != ".":
                yield ".".join(parts)
            elif name.startswith("test") and name.endswith(".py"):
                yield ".".join(parts + [name[:-3]])


def load_tests(loader, standard_tests, pattern):
    suite, seen = unittest.TestSuite(), set()

    def add(case, key):
        if key not in seen:
            seen.add(key)
            suite.addTest(case)

    def add_all(tests):
        for case in _cases(tests):
            if isinstance(case, unittest.FunctionTestCase):
                add(case, case._testFunc)
                continue
            method = getattr(case, case._testMethodName)
            key = (type(case), case._testMethodName)
            if _unrunnable(method) and not (inspect.iscoroutinefunction(method) and isinstance(case, unittest.IsolatedAsyncioTestCase)):
                add(_not_run(case.id(), "a coroutine or generator method is never run by this TestCase"), key)
            else:
                add(case, key)

    add_all(standard_tests)
    for dotted in [__name__] + list(_module_names()):
        module = importlib.import_module(dotted)
        if dotted != __name__:
            add_all(loader.loadTestsFromModule(module))
        for name, value in sorted(vars(module).items()):
            if getattr(value, "__module__", None) != module.__name__:
                continue
            label = "%s.%s" % (module.__name__, name)
            if name.startswith("test") and inspect.isfunction(value):
                add(_plain(value, label), value)
            elif (name.startswith("Test") and inspect.isclass(value) and not issubclass(value, unittest.TestCase)
                  and any(n.startswith("test") and callable(getattr(value, n)) for n in dir(value))):
                add(_not_run(label, "a test class that is not a unittest.TestCase"), value)
    return suite
