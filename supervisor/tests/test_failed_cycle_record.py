import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency


class FailedCycleRecordTests(unittest.TestCase):
    def test_dispositions_preserve_result_and_metrics(self):
        for disposition in ("blocked", "failed", "interrupted", "quarantined"):
            with self.subTest(disposition=disposition), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                state = {"rejections": []}
                active = {"task_id": "T"}
                result = {"outcome": "rejected", "task_id": "T"}
                with patch.object(agency, "sprint_metrics", return_value={"seconds": 2}), patch.object(agency.gov, "finish") as finish:
                    agency.finish_failed_cycle({}, root, state, root, active, result, disposition, "reason")
                self.assertEqual(state["rejections"], [state["last_result"]])
                self.assertEqual(json.loads((root / "result.json").read_text()), state["last_result"])
                self.assertEqual(state["last_result"]["sprint_metrics"], {"seconds": 2})
                finish.assert_called_once_with(root, active, disposition, "reason")
