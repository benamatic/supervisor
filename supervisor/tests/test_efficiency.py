import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "supervisor"), str(ROOT / "tools")]
import adoption
import concurrent_engineers
import github_issues
import governance as gov


class EfficiencyTests(unittest.TestCase):
    def test_discovery_uses_nonpackage_test_directory(self):
        commands = adoption.commands_for({"files": ["tests/test_example.py", "src/product.py"]})
        self.assertEqual(commands["test_commands"][0][-4:], ["discover", "-s", "tests", "-v"])

    def test_scope_selection_skips_overlapping_directory(self):
        tasks = [{"id": "A", "scope": ["src/"]},
                 {"id": "B", "scope": ["src/file.py"]},
                 {"id": "C", "scope": ["other.py"]}]
        state = {"attempts": {}}
        self.assertEqual([t["id"] for t in concurrent_engineers.select(state, tasks)], ["A", "C"])

    def test_issue_reads_are_deduplicated_by_number(self):
        config = {"mode": "fixture", "tasks_file": "unused", "github_issues": {
            "repository": "example/repo", "tasks": {"A": {"number": 1, "revision": "r"}, "B": {"number": 1, "revision": "r"}}}}
        with patch.object(github_issues, "fetch", return_value={"dispatchable": True, "revision": "r"}) as fetch:
            result = github_issues.dispatch_ids(config, {}, ["A", "B"])
        self.assertEqual(set(result), {"A", "B"})
        self.assertEqual(fetch.call_count, 1)

    def test_conflicting_event_id_does_not_change_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gov.append(root, {"id": "one", "event": "example"})
            with self.assertRaises(ValueError):
                gov.append(root, {"id": "one", "event": "changed"})
            gov.append(root, {"id": "two", "event": "example"})
            self.assertEqual([r["id"] for r in gov.read_events(root)], ["one", "two"])


class ObservationTests(unittest.TestCase):
    def test_known_failures_cannot_expand_or_hide_tests(self):
        import unittest_observation as obs
        log = ("test_a (m.C.test_a) ... ok\n"
               "test_b (m.C.test_b) ... FAIL\n"
               "FAIL: test_b (m.C.test_b)\n"
               "Ran 2 tests in 0.001s\nFAILED (failures=1)\n")
        initial = obs.parse(log, 1)
        self.assertTrue(obs.permits(initial, initial))
        self.assertFalse(obs.permits(initial, {"tests": ["m.C.test_b"], "failed": []}))
        self.assertFalse(obs.permits(initial, initial, complete=True))
        with self.assertRaises(ValueError):
            obs.parse(log.replace("FAIL: test_b", "ERROR: test_b"), 1)
        with self.assertRaises(ValueError):
            obs.parse("Ran 0 tests in 0.001s\nOK\n", 0)

class BudgetTests(unittest.TestCase):
    def test_budget_reserves_retry_and_investigation(self):
        import routed
        for count in (300, 301, 450, 451):
            for investigation in (False, True):
                result = routed.qa_budget(count, investigation=investigation, proposal=True)
                self.assertEqual(result["reserved_calls"], (count + 49) // 50 + 2 + 3 * investigation)
        with self.assertRaises(ValueError):
            routed.qa_budget(3200, investigation=True)

    def test_revalidation_budget_is_checkpoint_bound(self):
        import agency
        state = {"attempts": {"T": [{"outcome": "failed"}, {"outcome": "failed", "budget_key": "old"}]}}
        self.assertEqual(agency.failure_count(state, {"id": "T", "_agency_budget_key": "new"}), 0)
        self.assertEqual(agency.failure_count(state, {"id": "T", "_agency_budget_key": "old"}), 1)

    def test_retention_rejects_invalid_policy(self):
        import retention
        with self.assertRaises(ValueError):
            retention.prune(Path("."), {}, -1)


if __name__ == "__main__":
    unittest.main()
