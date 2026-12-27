"""Bounded recovery of incomplete independent review coverage."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency
import routed


class EmptyCoverageTests(unittest.TestCase):
    def run_reviews(self, replies):
        with tempfile.TemporaryDirectory() as directory:
            cycle = Path(directory)
            (cycle / "evidence").mkdir()
            index = cycle / "evidence/index.json"
            agency.write_json(index, {"a": {}, "b": {}})
            packets = []

            def invoke(packet, label):
                packets.append(packet)
                ids, digest = replies[len(packets) - 1]
                return {"evidence_sha256": digest, "criteria": [
                    {"id": rid, "status": "pass"} for rid in ids], "status": "pass",
                    "findings": [], "local_requests": []}

            result, *_ = routed.assess_criteria(
                agency, {"mode": "fixture"}, {}, cycle, cycle, {}, {"a": {}, "b": {}},
                ["a", "b"], True, [], False, False, None, index, {}, {}, invoke,
                False, {}, {"a": [], "b": []}, cycle, "hash")
            return result, packets

    def test_empty_partial_retries_without_credit(self):
        result, packets = self.run_reviews([(["a"], "hash"), ([], "hash"), (["b"], "hash")])
        self.assertEqual({row["id"] for row in result[0]["criteria"]}, {"a", "b"})
        self.assertEqual(packets[1]["review_criterion_ids"], ["b"])
        self.assertTrue(packets[1]["coverage_only"])
        self.assertEqual(packets[1]["required_local_observations"], [])

    def test_empty_or_wrong_binding_never_establishes_coverage(self):
        with self.assertRaises(agency.Rejected):
            self.run_reviews([([], "hash"), ([], "hash"), ([], "hash")])
        with self.assertRaises(agency.Rejected):
            self.run_reviews([([], "different")])


    def test_empty_response_with_substantive_disposition_is_not_discarded(self):
        reply = {"evidence_sha256": "hash", "criteria": [], "status": "blocked",
                 "findings": [], "local_requests": []}
        self.assertTrue(routed.empty_review_matches(reply, "hash"))
        for update in ({"status": "fail"}, {"findings": [{"summary": "defect"}]},
                       {"local_requests": [{"requirement_id": "a"}]}):
            self.assertFalse(routed.empty_review_matches(dict(reply, **update), "hash"))
