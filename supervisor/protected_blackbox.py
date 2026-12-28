"""Trusted host-side assertions against separately isolated candidate commands."""
import importlib.util
import io
import traceback
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest

import protected_assertions


class ProtectedResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.successes = []

    def addSuccess(self, test):
        super().addSuccess(test)
        self.successes.append(test._supervisor_identity)


def run_suite(root, expected, execute, *, restricted=False, sources=None):
    """Interpret generated checks, or load explicitly operator-owned Python suites."""
    if not expected or len(set(expected)) != len(expected):
        raise ValueError("Expected protected test identities must be nonempty and unique")
    module = ModuleType("supervisor_blackbox")
    active = [None]
    calls = {identity: 0 for identity in expected}
    observations = {} if restricted else None
    execution_errors = {}
    def check(argv):
        identity = active[0]
        if identity not in calls:
            raise ValueError("Candidate calls must occur inside an assigned protected test")
        calls[identity] += 1
        try:
            return execute(argv, identity)
        except Exception:
            execution_errors[identity] = traceback.format_exc()
            raise
    module.check = check
    class BoundResult(ProtectedResult):
        def startTest(self, test):
            active[0] = test._supervisor_identity
            super().startTest(test)

        def stopTest(self, test):
            active[0] = None
            super().stopTest(test)
    old = sys.modules.get(module.__name__)
    sys.modules[module.__name__] = module
    suite = unittest.TestSuite()
    stream = io.StringIO()
    try:
        for identity in expected:
            filename, classname, method = identity.split("::")
            path = Path(root) / filename
            if restricted:
                source = sources[identity] if sources and identity in sources else path.read_text(encoding="utf-8")
                steps = protected_assertions.parse(source, classname, method)
                observations[identity] = []
                test = unittest.FunctionTestCase(
                    lambda steps=steps, identity=identity: protected_assertions.run(steps, check, observations[identity]))
            else:
                spec = importlib.util.spec_from_file_location("protected_" + path.stem, path)
                test_module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(test_module)
                test = getattr(test_module, classname)(method)
            test._supervisor_identity = identity
            suite.addTest(test)
        result = unittest.TextTestRunner(stream=stream, verbosity=2, resultclass=BoundResult).run(suite)
    finally:
        if old is None:
            sys.modules.pop(module.__name__, None)
        else:
            sys.modules[module.__name__] = old

    def suite_passed(calls):
        return (
            result.wasSuccessful()
            and not result.skipped
            and not result.expectedFailures
            and not result.unexpectedSuccesses
            and result.testsRun == len(expected)
            and result.successes == expected
            and all(calls.values())
        )

    passed = (suite_passed(calls))
    failed = []
    infrastructure_error = bool(execution_errors or result.errors or result.skipped or
                                result.expectedFailures or result.unexpectedSuccesses or
                                result.testsRun != len(expected) or not all(calls.values()))
    for test, _ in result.failures:
        identity = getattr(test, "_supervisor_identity", None) or getattr(
            getattr(test, "test_case", None), "_supervisor_identity", None)
        if identity is None:
            infrastructure_error = True
        elif identity not in execution_errors and identity not in failed:
            failed.append(identity)
    if execution_errors:
        stream.write("\nCandidate execution errors:\n" + "\n".join(execution_errors.values()))
    return SimpleNamespace(passed=passed, count=result.testsRun, identities=result.successes,
                           failed_identities=failed, infrastructure_error=infrastructure_error,
                           calls_by_test=calls, observations=observations, log=stream.getvalue())
