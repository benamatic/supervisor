import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency
import protected_rebind
import routed


class ProtectedRebindTests(unittest.TestCase):
    def test_only_reviewed_same_named_check_can_rebind(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            def write(path, data):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(data), encoding="utf-8")
            def config(version, source):
                suite = str(root / version / "suite")
                plan = root / version / "plan.json"
                write(plan, {"brief": "fixed", "checks": {"R": {"test": "T", "python": source}}})
                return {"approved_plan": {"path": str(plan), "sha256": agency.sha_file(plan)},
                        "protected_suite": {"root": suite, "checks": [{"argv": ["python", "{suite}"],
                            "minimum": 1, "expected_tests": ["test.py::T::test_x"]}]}}
            old, new = config("old", "old assertion"), config("new", "corrected assertion")
            migration = root / "plan-migrations/one"
            write(migration / "before.json", old)
            write(migration / "after.json", new)
            write(migration / "committed.json", {"plan_sha256": new["approved_plan"]["sha256"]})
            expected = {"group": "protected_commands", "command": ["python", old["protected_suite"]["root"]],
                        "tests": ["test.py::T::test_x"]}
            command = ["python", new["protected_suite"]["root"]]
            with patch.object(protected_rebind.approved_plan, "verify_profile"):
                self.assertTrue(protected_rebind.equivalent(agency, new, root, expected, command))
                self.assertFalse(protected_rebind.equivalent(agency, new, root, expected, command + ["extra"]))
                self.assertFalse(protected_rebind.equivalent(agency, new, root, dict(expected, tests=["other"]), command))
                write(Path(new["approved_plan"]["path"]), {"brief": "changed", "checks": {"R": {"test": "T"}}})
                self.assertFalse(protected_rebind.equivalent(agency, new, root, expected, command))
            checks = {"protected_commands": {"results": [{"project_command": command, "exit_code": 1}]}}
            self.assertFalse(routed.repair_check_passed(agency, expected, checks, new, root))
