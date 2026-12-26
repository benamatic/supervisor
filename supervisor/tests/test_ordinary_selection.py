import sys
from pathlib import Path
import unittest
import tempfile
import json

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import change_qa
import governance as gov
import check_execution


class OrdinarySelectionTests(unittest.TestCase):
    def test_closed_boundary_changes_only_for_dependent_inputs(self):
        cfg = {"change_qa": {"mode": "targeted", "requirements": {
            "A": {"complete": True, "paths": ["a.py"]},
            "B": {"complete": True, "paths": ["b.py"], "depends_on": ["A"]},
            "C": {"complete": True, "paths": ["c.py"]}}}}
        required = {r: {} for r in "ABC"}
        files = {"a.py": "1", "b.py": "1", "c.py": "1"}
        changed = dict(files, **{"a.py": "2"})
        boundary = lambda rid, inventory: change_qa.boundary(
            cfg, {"requirement_ids": [rid]}, required, inventory, "gate")
        self.assertNotEqual(boundary("B", files), boundary("B", changed))
        self.assertEqual(boundary("C", files), boundary("C", changed))
        cfg["change_qa"]["requirements"]["C"]["complete"] = False
        self.assertIsNone(boundary("C", changed))

    def test_merge_preserves_original_command_identity(self):
        class Files:
            @staticmethod
            def load_json(path):
                return json.loads(Path(path).read_text())

            @staticmethod
            def write_json(path, data):
                Path(path).write_text(json.dumps(data))

        with tempfile.TemporaryDirectory() as directory:
            summary = Path(directory) / "test_commands.json"
            summary.write_text(json.dumps({"requested_count": 2, "results": [{"check_index": 0}]}))
            prior = {"row": {"check_index": 1, "exit_code": 0},
                     "origin": {"path": "prior", "sha256": "digest"}}
            rows = check_execution.merge_rows(Files, summary, {("test_commands", 1): prior}, "test_commands")
            self.assertEqual(rows[1]["reused_from"], prior["origin"])
            self.assertEqual(Files.load_json(summary)["unexecuted_count"], 0)

    def test_reviewed_selection_and_fallback(self):
        commands = [["python", "-m", "unittest", "a"], ["python", "-m", "unittest", "b"]]
        cfg = {"test_commands": commands, "change_qa": {
            "mode": "targeted",
            "requirements": {"A": {"complete": True, "paths": ["a.py"]},
                             "B": {"complete": True, "paths": ["b.py"]}},
            "command_groups": {f"test_commands-{i}": {
                "command_sha256": gov.digest(command), "requirements": [rid], "tier": "fast"}
                for i, (command, rid) in enumerate(zip(commands, ["A", "B"]))}}}
        required = {"A": {}, "B": {}}
        before = {"a.py": "1", "b.py": "1"}
        after = {"a.py": "2", "b.py": "1"}
        select = lambda files, phase="fast": change_qa.ordinary_selection(cfg, required, before, files, phase=phase)
        self.assertTrue(select(after)["test_commands-0"]["run"])
        self.assertFalse(select(after)["test_commands-1"]["run"])
        self.assertTrue(select(after, "final")["test_commands-1"]["run"])
        self.assertTrue(select(dict(after, **{"unknown.py": "1"}))["test_commands-1"]["run"])
        cfg["test_commands"][1].append("--changed")
        self.assertTrue(select(after)["test_commands-1"]["run"])


if __name__ == "__main__":
    unittest.main()
