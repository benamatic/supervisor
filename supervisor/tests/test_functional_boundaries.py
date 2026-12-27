import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import qa_coverage


class FunctionalBoundaryTests(unittest.TestCase):
    def test_only_compiler_internal_obligations_are_excluded(self):
        plan = {"adoption": {"requirements": {
            "S1:engineering": {"kind": "inferred", "derived_from": ["SNAP-01"]},
            "user:engineering": {"kind": "confirmed", "derived_from": ["SNAP-01"]},
            "security:engineering": {"kind": "inferred", "derived_from": ["SNAP-01"]},
            "SNAP-01": {"kind": "confirmed"}}},
            "live_requirements": {"security:engineering": ["linux"]}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "plan.json"
            raw = json.dumps(plan).encode()
            path.write_bytes(raw)
            cfg = {"approved_plan": {"path": str(path), "sha256": hashlib.sha256(raw).hexdigest()}}
            definitions = {key: {} for key in plan["adoption"]["requirements"]}
            self.assertEqual(set(qa_coverage.user_definitions(cfg, definitions)),
                             {"user:engineering", "security:engineering", "SNAP-01"})
            path.write_text("{}", encoding="utf-8")
            with self.assertRaises(ValueError):
                qa_coverage.user_definitions(cfg, definitions)
