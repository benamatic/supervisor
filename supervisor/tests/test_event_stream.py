"""Check the documented JSONL boundary and observed transient reconnects."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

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

    def test_unknown_error_and_failed_turn_still_rejected(self):
        for event in ({"type": "error", "message": "unexpected failure"}, {"type": "turn.failed"}):
            with self.subTest(event=event), self.assertRaises(agency.AgencyError):
                self.parse([event])


if __name__ == "__main__":
    unittest.main()
