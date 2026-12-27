import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency


class RoutedAnnotationTests(unittest.TestCase):
    def test_accepted_repair_does_not_keep_prior_revalidation(self):
        task = {"id": "FIX", "scope": ["a.py"], "criteria": ["works"], "evidence": ["a.py"],
                "_agency_revalidate": True, "_agency_evidence_repair": "old failure",
                "_agency_verify_existing": True, "_agency_history": [], "_agency_budget_key": "old"}
        signature = agency.task_signature(task)
        state = {"decisions": [{"task_id": "FIX", "task_signature": signature, "outcome": "accepted",
                                "checkpoint": {"candidate_id": "candidate"}}], "attempts": {}, "task_blocks": {}}
        agency.clear_scheduling_annotations(task)
        task["_agency_verified"] = True
        self.assertEqual(agency.task_signature(task), signature)
        self.assertEqual(agency.eligible({"ready_tasks": [task]}, state, "tree", "candidate", "project"), [])
        task["_agency_revalidate"] = True
        self.assertEqual(agency.eligible({"ready_tasks": [task]}, state, "tree", "candidate", "project"), [task])
