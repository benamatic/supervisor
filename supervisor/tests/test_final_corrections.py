from pathlib import Path
from types import SimpleNamespace
import subprocess
import sys
import tempfile
import unittest
import json
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency
import baseline_observation as baseline
import project_runner
import protected_blackbox
import routed
import unittest_observation as observation


class FinalCorrections(unittest.TestCase):
    def test_baseline_changed_tests_and_removed_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            test = root / "test_example.py"
            original = "import unittest\nclass T(unittest.TestCase):\n def test_one(self): pass\n"
            test.write_text(original)
            command = [sys.executable, "-B", "-m", "unittest", "discover", "-v"]
            cfg = {"test_commands": [command]}
            def run():
                result = subprocess.run(command, cwd=root, capture_output=True, text=True)
                log = root / (__import__("uuid").uuid4().hex + ".log")
                log.write_text(result.stderr, encoding="utf-8")
                return [{"exit_code": result.returncode, "worker_log": str(log),
                         "worker_log_sha256": agency.sha_file(log)}]
            a = SimpleNamespace(load_json=agency.load_json, sha_file=agency.sha_file,
                                identity=lambda x: x["id"])
            base = {"id": "base", "files": {test.name: agency.sha_file(test)}}
            rows = baseline.observations(a, [command], run())
            import governance
            governance.atomic(root / "unittest-baseline.json",
                {"checkpoint": "base", "gate": "gate", "observations": rows,
                 "test_inputs": baseline.test_inputs(base["files"])})
            with patch.object(routed, "gate_identity", return_value="gate"):
                test.write_text(original + " def test_two(self): pass\n")
                target = {"files": {test.name: agency.sha_file(test)}}
                accepted = baseline.evaluate(a, cfg, root, base, target, run(), complete=True)
                self.assertIsNotNone(accepted)
                baseline.advance(root, "new", accepted, target["files"])
                record = agency.load_json(root / "unittest-baseline.json")
                self.assertEqual(record["test_inputs"], target["files"])
                self.assertTrue(list((root / "baseline-history").glob("*.json")))
                test.write_text(original)
                self.assertIsNone(baseline.evaluate(a, cfg, root, {"id": "new"},
                    {"files": {test.name: agency.sha_file(test)}}, run(), complete=True))

    def test_runner_unittest_classification(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            test = root / "test_example.py"
            def run(source):
                test.write_text(source)
                result = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-v"],
                                        cwd=root, capture_output=True, text=True)
                return result, project_runner.classify_unittest_command(result.stderr, result.returncode)
            result, classified = run("import unittest\nclass T(unittest.TestCase):\n"
                                     " def test_ok(self): pass\n @unittest.skip('reason')\n def test_skip(self): pass\n")
            self.assertEqual(classified, (0, False))
            self.assertEqual(observation.command_summary(result.stderr)["skipped"], 1)
            with self.assertRaises(ValueError):
                observation.parse(result.stderr, result.returncode)
            _, classified = run("import unittest\n")
            self.assertNotEqual(classified[0], 0)
            self.assertTrue(classified[1])
            _, classified = run("import unittest\nclass T(unittest.TestCase):\n def test_bad(self): self.fail('bad')\n")
            self.assertNotEqual(classified[0], 0)
            self.assertFalse(classified[1])
            _, classified = run("import missing_supervisor_module\n")
            self.assertTrue(classified[1])

    def test_protected_timeout_and_assertion(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "test_p.py").write_text(
                "import unittest\nfrom supervisor_blackbox import check\n"
                "class T(unittest.TestCase):\n def test_a(self): self.assertEqual(check(['x']).exit_code, 0)\n"
                " def test_b(self): self.assertEqual(check(['y']).exit_code, 0)\n")
            ids = ["test_p.py::T::test_a", "test_p.py::T::test_b"]
            def execute(argv, identity):
                if argv[0] == "x":
                    raise TimeoutError("worker timeout")
                return SimpleNamespace(exit_code=1)
            result = protected_blackbox.run_suite(root, ids, execute)
            self.assertTrue(result.infrastructure_error)
            self.assertEqual(result.failed_identities, [ids[1]])
            result = protected_blackbox.run_suite(root, ids[:1], execute)
            self.assertTrue(result.infrastructure_error)
            self.assertEqual(result.failed_identities, [])
            self.assertIn("TimeoutError", result.log)

    def test_infrastructure_evidence_cannot_admit_canonical_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            cycle = Path(tmp)
            evidence = cycle / "evidence"
            evidence.mkdir()
            summary = evidence / "protected_commands.json"
            summary.write_text(json.dumps({"results": [{"exit_code": 1,
                "collection_error": True, "worker_record": "timeout.json",
                "project_command": ["check"]}]}))
            for citation in (str(summary), "timeout.json"):
                with self.assertRaisesRegex(ValueError, "does not identify"):
                    routed.canonical_check_identity(agency, cycle, {"evidence": [citation]})


if __name__ == "__main__":
    unittest.main()
