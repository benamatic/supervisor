"""Check the documented JSONL boundary and observed transient reconnects."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency


class EventStreamTests(unittest.TestCase):
    def parse(self, middle, completed=True):
        events = [{"type": "thread.started", "thread_id": "new-thread"},
                  {"type": "turn.started"}, *middle]
        if completed:
            events.append({"type": "turn.completed"})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "events.jsonl"
            path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
            return agency.parse_events(path)

    def test_reconnect_notice_requires_completed_turn(self):
        notice = {"type": "error", "message": "Reconnecting... 1/5 (stream disconnected before completion: test)"}
        self.assertEqual(self.parse([notice]), "new-thread")
        with self.assertRaises(agency.AgencyError):
            self.parse([notice], completed=False)

    def test_reviewed_guest_timeout_recovery_binds_rejection(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            cycle = root / "runs/cycle-000001-abcd"
            cycle.mkdir(parents=True)
            tasks = root / "tasks.json"
            agency.write_json(tasks, [{"id": "LIVE", "verification_only": True}])
            rejection = {"task_id": "LIVE", "cycle_id": cycle.name, "outcome": "rejected",
                         "reason": "Owned process timed out"}
            result = cycle / "result.json"
            agency.write_json(result, rejection)
            state = {"task_blocks": {"LIVE": {"reason": "Task budget exhausted: Owned process timed out",
                                             "tree_id": "tree"}}, "rejections": [rejection]}
            cfg = {"tasks_file": str(tasks), "approved_plan": {"sha256": "review"}}
            event = {"event": "phase_finished", "phase": "oversight_qa.guest_selection", "terminal": False}
            with patch("agency.snapshot", return_value={"tree_id": "tree"}), \
                    patch("agency.pending_worker_records", return_value=[]), \
                    patch("approved_plan.verify_profile"), patch("governance.attempt_events", return_value=[event]):
                with self.assertRaisesRegex(agency.AgencyError, "exact recorded rejection"):
                    agency.recover_guest_timeout(cfg, root, state, "LIVE", "stale")
                self.assertIn("LIVE", state["task_blocks"])
                agency.recover_guest_timeout(cfg, root, state, "LIVE", agency.sha_file(result))
            self.assertNotIn("LIVE", state["task_blocks"])
            self.assertEqual(state["historical_task_blocks"][0]["reviewed_rejection_sha256"], agency.sha_file(result))
            self.assertEqual(state["rejections"], [rejection])

    def test_unknown_error_and_failed_turn_still_rejected(self):
        for event in ({"type": "error", "message": "unexpected failure"}, {"type": "turn.failed"}):
            with self.subTest(event=event), self.assertRaises(agency.AgencyError):
                self.parse([event])


if __name__ == "__main__":
    unittest.main()
