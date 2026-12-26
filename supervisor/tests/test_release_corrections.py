import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "supervisor"))
import baseline_observation
import governance as gov
import isolated_worker
from native_qa.integration import select_declared_guest


class ReleaseCorrections(unittest.TestCase):
    def test_exact_worker_plan_with_multiple_observations(self):
        with tempfile.TemporaryDirectory() as tmp, patch("project_runner.check_configuration", return_value="current"):
            cycle = Path(tmp) / "runs" / "cycle"
            evidence = cycle / "evidence"
            evidence.mkdir(parents=True)
            for stem in ("local-observation-0", "local-observation-1"):
                (evidence / (stem + "-plan.json")).write_text(json.dumps(
                    {"configuration_sha256": "current", "commands": {stem: ["python", "-m", "pytest"]}}))
            (evidence / "project-qa-plan.json").write_text(json.dumps(
                {"configuration_sha256": "current", "commands": {"test_commands-0": ["python"]}}))
            for stem, expected in (("local-observation-0", "local-observation-0-plan.json"),
                                   ("local-observation-1", "local-observation-1-plan.json"),
                                   ("test_commands-0-call-2", "project-qa-plan.json")):
                path, _ = isolated_worker.project_plan_for_scratch(evidence / ("project-worker-" + stem), cycle, {})
                self.assertEqual(path.name, expected)
            with patch("project_runner.check_configuration", return_value="changed"):
                with self.assertRaises(ValueError):
                    isolated_worker.project_plan_for_scratch(evidence / "project-worker-local-observation-1", cycle, {})
            with self.assertRaises(ValueError):
                isolated_worker.project_plan_for_scratch(evidence / "project-worker-local-observation-2", cycle, {})

    def test_unclassified_and_product_failures(self):
        class Files:
            @staticmethod
            def sha_file(path):
                return __import__("hashlib").sha256(Path(path).read_bytes()).hexdigest()
            @staticmethod
            def load_json(path):
                return json.loads(Path(path).read_text())
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "worker.log"
            worker = Path(tmp) / "worker.json"
            log.write_text("command failed without collection")
            data = dict(worker_released=True, log=str(log), log_sha256=Files.sha_file(log), command_exit_code=1)
            def classify():
                worker.write_text(json.dumps(data))
                return baseline_observation.classify_failure(Files, dict(exit_code=1, worker_record=str(worker),
                    worker_record_sha256=Files.sha_file(worker)))
            self.assertEqual(classify(), "command_failed")
            data["collection_error"] = True
            self.assertEqual(classify(), "collection_unavailable")
            data["collection_error"] = False
            log.write_text("test_bad (example.Case) ... FAIL\n======================================================================\nFAIL: test_bad (example.Case)\n----------------------------------------------------------------------\nAssertionError: wrong\n----------------------------------------------------------------------\nRan 1 test in 0.001s\n\nFAILED (failures=1)\n")
            data["log_sha256"] = Files.sha_file(log)
            self.assertEqual(classify(), "product_defect")

    def test_explicit_criterion_selects_only_observed_control(self):
        policy = {"builds": {"linux": {}}, "checks": []}
        report = {"linux": {"candidate": "C", "environment_ready": True, "observer_isolation": "host_qmp",
                             "inspection": {"screen": "Playing Cancel"}}}
        definitions = {"R": {"text": '{"description":"The demo displays Cancelled after clicking Cancel."}'}}
        selected = select_declared_guest(policy, {"R": "linux"}, report, "C", definitions)
        self.assertEqual(selected[0]["job"]["visual_actions"][-1]["expected"], "Cancelled")
        report["linux"]["inspection"]["screen"] = "Playing"
        self.assertIsNone(select_declared_guest(policy, {"R": "linux"}, report, "C", definitions))

    def test_visual_selection_rejects_unapproved_result(self):
        from native_qa.integration import validate_guest_selection
        report = {"candidate": "C", "environment_ready": True, "observer_isolation": "host_qmp",
                  "inspection": {"screen": "Playing Cancel"}}
        request = {"job": {"files": [], "argv": [], "mode": "interactive", "timeout": 45,
            "observation": {"stream": "stdout", "operator": "contains", "expected": "Cancelled"},
            "visual_actions": [
            {"operation": "assert", "selector": "screen", "operator": "contains", "expected": "Cancel"},
            {"operation": "click", "selector": "Cancel"},
            {"operation": "assert", "selector": "screen", "operator": "contains", "expected": "Cancelled"}]}}
        validate_guest_selection(request, report, {"text": "The demo displays Cancelled after clicking Cancel."}, "C")
        with self.assertRaises(ValueError):
            validate_guest_selection(request, report, {"text": "Cancel displays Done"}, "C")
        with self.assertRaises(ValueError):
            validate_guest_selection(request, report, {"text": "Cancel displays Cancelled"}, "other")

    def test_source_inventory_checks_candidate_hash(self):
        import hashlib
        import local_observation
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test_example.py"
            path.write_text("def test_value():\n    assert True\n")
            files = {path.name: hashlib.sha256(path.read_bytes()).hexdigest()}
            self.assertEqual(local_observation.pytest_inventory(tmp, files)[0]["source_nodes"],
                             ["test_example.py::test_value"])
            path.write_text("def test_value():\n    assert False\n")
            with self.assertRaises(ValueError):
                local_observation.pytest_inventory(tmp, files)

    def test_declared_selection_requires_fresh_visible_control(self):
        job = {"files": [], "argv": [], "mode": "interactive", "timeout": 45,
               "observation": {"stream": "stdout", "operator": "contains", "expected": "Done"},
               "visual_actions": [{"operation": "click", "selector": "Go"},
                   {"operation": "assert", "selector": "screen", "operator": "contains", "expected": "Done"}]}
        policy = {"builds": {"windows": {}}, "checks": [
            {"platform": "windows", "requirements": ["R"], "paths": [], "guest_job": job}]}
        report = {"windows": {"candidate": "candidate", "environment_ready": True,
                              "observer_isolation": "host_qmp", "inspection": {"screen": "Go"}}}
        self.assertIsNotNone(select_declared_guest(policy, {"R": "windows"}, report, "candidate"))
        report["windows"]["inspection"]["screen"] = "Go Go"
        self.assertIsNone(select_declared_guest(policy, {"R": "windows"}, report, "candidate"))


if __name__ == "__main__":
    unittest.main()
