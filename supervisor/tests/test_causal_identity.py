import json
import sys
import tempfile
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency
import behavior_redesign


class CausalIdentityTests(unittest.TestCase):
    def test_classified_nonbehavioral_does_not_spend_budget(self):
        state = {"attempts": {"A": [{"outcome": "failed", "cycle_id": str(i)} for i in range(3)]},
                 "rejections": [{"cycle_id": str(i), "classification": kind}
                                for i, kind in enumerate(("infrastructure", "scheduling", "behavioral"))]}
        self.assertEqual(agency.failure_count(state, {"id": "A"}), 1)

    def test_staging_paths_do_not_change_cause(self):
        with tempfile.TemporaryDirectory() as tmp:
            keys = []
            for name in ("first", "second"):
                folder = Path(tmp) / name
                folder.mkdir()
                log = folder / "worker.log"
                log.write_text('ERROR: test_source (tests.Source)\nTraceback (most recent call last):\n'
                               + '  File "' + str(folder / "project" / "src.py") + '", line 12, in validate\n'
                               + 'ValueError: unexpected source file\n', encoding="utf-8")
                worker = folder / "worker.json"
                worker.write_text(json.dumps({"log": str(log)}), encoding="utf-8")
                keys.append(behavior_redesign.failure_fingerprints(agency, worker))
            self.assertTrue(keys[0])
            self.assertEqual(*keys)
            self.assertEqual(behavior_redesign.causal_summary([{"causal_keys": k} for k in keys])["repeated"], keys[0])
