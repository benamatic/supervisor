import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency


class ContinuationDecisionTests(unittest.TestCase):
    def test_wait_does_not_consume_other_work(self):
        tasks = [{"id": tid, "scope": ["src/"], "evidence": ["test"], "criteria": ["works"]}
                 for tid in ("waiting", "ready")]
        state = {"attempts": {}, "task_blocks": {}, "decisions": []}
        packet = {"ready_tasks": tasks, "blockers": [{"id": "waiting", "kind": "resource"}]}
        self.assertEqual([t["id"] for t in agency.eligible(packet, state, "tree", "candidate", "project")], ["ready"])
        self.assertEqual(packet["continuation_decisions"]["waiting"]["action"], "wait")
        self.assertEqual(packet["continuation_decisions"]["ready"]["action"], "dispatch")

    def test_exhausted_repair_is_architectural(self):
        task = {"id": "A", "scope": ["src/"], "evidence": ["test"], "criteria": ["works"]}
        state = {"attempts": {"A": [{"outcome": "failed"}] * 3}, "task_blocks": {}, "decisions": []}
        packet = {"ready_tasks": [task]}
        self.assertEqual(agency.eligible(packet, state, "tree", "candidate", "project"), [])
        self.assertEqual(packet["continuation_decisions"]["A"]["action"], "architecture")
