from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency


class PendingContinuationTests(unittest.TestCase):
    def test_later_failure_or_acceptance_consumes_timeout(self):
        task = {"id": "T"}
        current = {"tree_id": "tree"}
        cfg = {"approved_plan": {"sha256": "plan"}}
        continuation = {"task_signature": agency.task_signature(task), "approved_plan": "plan"}
        timeout = {"task_id": "T", "cycle_id": "cycle-000001-abc123",
                   "baseline": "tree", "continuation": continuation}
        state = {"rejections": [timeout], "decisions": []}
        self.assertEqual(agency.pending_continuation(state, task, current, cfg), continuation)
        state["rejections"].append({"task_id": "T", "cycle_id": "cycle-000002-def456",
                                    "classification": "behavioral"})
        self.assertIsNone(agency.pending_continuation(state, task, current, cfg))
        state["rejections"].pop()
        state["decisions"].append({"task_id": "T", "cycle_id": "cycle-000003-abc456", "outcome": "accepted"})
        self.assertIsNone(agency.pending_continuation(state, task, current, cfg))
