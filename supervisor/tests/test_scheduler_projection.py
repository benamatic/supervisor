import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency
import routed


class SchedulerProjectionTests(unittest.TestCase):
    def test_decisions_and_delivery_preserve_current_revision_and_regression(self):
        state = {"decisions": [
            {"task_id": "A", "task_signature": "s", "cycle_id": "001", "outcome": "accepted", "checkpoint": {"candidate_id": "old"}},
            {"task_id": "A", "task_signature": "s", "cycle_id": "002", "outcome": "accepted", "checkpoint": {"candidate_id": "new"}},
            {"task_id": "B", "task_signature": "t", "cycle_id": "003", "outcome": "rejected"}]}
        latest, done = agency.accepted_decisions(state, "new", "project")
        self.assertEqual(latest, {("A", "s"): "002"})
        self.assertEqual(done, {("A", "s")})
        for lifecycle, accepted, expected in (({"delivered"}, True, {"_agency_verified"}),
            ({"regressed"}, True, {"_agency_revalidate"}), ({"delivered"}, False, {"_agency_verified", "_agency_revalidate"})):
            task = {}
            agency.annotate_delivery(task, lifecycle, accepted)
            self.assertEqual(set(task), expected)

    def test_single_dependency_projection_preserves_dispatch_order_and_blockers(self):
        tasks = [{"id": "A", "priority": 1}, {"id": "B", "priority": 2, "queue": "break-fix"},
                 {"id": "C", "dependencies": ["missing"]}]
        state = {"decisions": [], "routed_tasks": {}}
        blockers = []
        projected = routed.offered({}, state, tasks, accepted_dependencies=set(), accepted_ids=set(), blockers=blockers, sort=False)
        agency.order_candidate_tasks(state, projected)
        self.assertEqual([t["id"] for t in projected], ["B", "A"])
        self.assertEqual(blockers, [{"id": "C", "kind": "dependency", "reason": "Unmet dependencies: missing"}])
