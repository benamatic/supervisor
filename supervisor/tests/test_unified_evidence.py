"""Focused trusted evidence and dependency selection check."""
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import change_qa
import protected_blackbox as blackbox
from native_qa import contracts


class EvidenceTest(unittest.TestCase):
    def test_observation_replay_and_dependencies(self):
        source = ("import unittest\nfrom supervisor_blackbox import check\n"
                  "class Example(unittest.TestCase):\n"
                  "    def test_value(self):\n"
                  "        r = check(['python.exe', '-c', 'print(2)'])\n"
                  "        self.assertEqual(r.output.strip(), '2')\n")
        identity = "test.py::Example::test_value"
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "test.py").write_text(source, encoding="utf-8")
            def run(output):
                return blackbox.run_suite(directory, [identity],
                    lambda argv, test: SimpleNamespace(output=output, exit_code=0), restricted=True)
            passed, failed, repeated = run("2"), run("3"), run("3")
            records = passed.observations[identity]
            self.assertTrue(passed.passed)
            self.assertEqual(passed.identities, [identity])
            self.assertTrue(records[0]["passed"])
            for failure in (failed, repeated):
                self.assertFalse(failure.passed)
                self.assertFalse(failure.infrastructure_error)
                self.assertEqual(failure.failed_identities, [identity])
                self.assertFalse(failure.observations[identity][0]["passed"])
        action = {"operation": "assert", "selector": "#status", "operator": "equal", "expected": "Stopped"}
        result = {"operation": "assert", "assertion": {k: action[k] for k in
                  ("selector", "operator", "expected")}, "actual": "Playing", "passed": True}
        self.assertFalse(contracts.observed_results([action], [result]))
        result["passed"] = False
        self.assertTrue(contracts.observed_results([action], [result], failed=True))
        cfg = {"change_qa": {"mode": "targeted", "requirements": {
            "ui": {"paths": ["ui.js"], "depends_on": ["core"], "complete": True},
            "core": {"paths": ["core.js"], "complete": True}}}}
        required = {"ui": {}, "core": {}}
        report = change_qa.select(cfg, required, [{"requirement_ids": ["ui"]}],
            {"ui.js": "1", "core.js": "1"}, {"ui.js": "1", "core.js": "2"})
        self.assertTrue(report["checks"][0]["selected"])
        self.assertEqual(report["checks"][0]["changed_inputs"], ["core.js"])
        self.assertEqual(report["checks"][0]["dependency_requirements"], ["core", "ui"])


if __name__ == "__main__":
    unittest.main()
