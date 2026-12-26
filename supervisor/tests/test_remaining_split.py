import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import migrate_plan


class SplitTests(unittest.TestCase):
    def test_preserves_scope_and_requirements(self):
        parent = {"id": "T", "scope": ["src/"], "requirement_ids": ["A", "B"], "dependencies": []}
        previous = {"requirements": ["A", "B"], "tasks": [parent]}
        incoming = copy.deepcopy(previous)
        incoming["tasks"] = [dict(parent, id="T1", requirement_ids=["A"]),
                             dict(parent, id="T2", requirement_ids=["B"], dependencies=["T1"])]
        self.assertEqual(len(migrate_plan.validate_remaining_split(previous, incoming, "T")), 2)
        incoming["tasks"][1]["scope"] = ["."]
        with self.assertRaises(ValueError):
            migrate_plan.validate_remaining_split(previous, incoming, "T")
