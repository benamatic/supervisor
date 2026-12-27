from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency
import routed
import local_observation


class SelectionTests(unittest.TestCase):
    def exercise(self, mode):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "evidence").mkdir()
            index = root / "evidence/index.json"
            required = {f"R{i}": {"text": f"Requirement {i}"} for i in range(7)}
            agency.write_json(index, required)
            target = {"candidate_id": "candidate", "source_id": "source", "tree_id": "tree",
                      "files": {"product.py": "hash"}}
            packets = []

            def invoke(packet, label):
                packets.append(packet)
                ids = packet.get("required_local_observations", [])
                criteria = [{"id": rid, "status": "blocked", "evidence": [], "rationale": "Needs direct observation"}
                            for rid in (ids if packet.get("observation_selection_only") else required)]
                requests = [{"requirement_id": rid, "argv": ["python.exe", "-B", "-c",
                    "from product import check; assert check() == 1; print('verified')"],
                    "cwd": ".", "exit_code": 0, "operator": "equal", "expected": "verified",
                    "rationale": "Directly checks the candidate public behavior.", "fresh_execution": False}
                    for rid in ids] if packet.get("observation_selection_only") else []
                if mode == "missing":
                    requests = []
                if mode == "bad_binding" and packet.get("observation_selection_only"):
                    return {"evidence_sha256": "wrong", "criteria": criteria, "status": "blocked",
                            "findings": [], "local_requests": requests}
                status = "blocked"
                if mode in ("blocked", "fail", "reproduce"):
                    status = ("fail" if mode == "reproduce" else mode) if packet.get("observation_selection_only") else "pass"
                    for criterion in criteria:
                        criterion["status"] = status
                findings = ([{"basis": "candidate", "requirement_ids": ids[:1]}]
                            if mode == "reproduce" and packet.get("observation_selection_only") else [])
                return {"evidence_sha256": "hash", "criteria": criteria, "status": status,
                        "findings": findings, "local_requests": requests}

            cfg = {"mode": "fixture", "execution_worker": {"root": str(Path(sys.executable).parent)}}
            with patch.object(routed, "previous_insufficient_observations", return_value={}), \
                 patch.object(routed, "accepted_regression_requests", return_value={}), \
                 patch.object(routed, "measured_request_hints", return_value={}), \
                 patch.object(routed, "exact_candidate_probe_requests", return_value={}), \
                 patch.object(local_observation, "pytest_inventory", return_value=[]), \
                 patch.object(routed, "reproduce_candidate_finding", return_value=None) as reproduction:
                result = routed.assess_criteria(agency, cfg, {}, root, root, target, required, list(required),
                    True, [], True, True, {}, index, {}, {}, invoke, False, {}, {}, root, "hash",
                    base={} if mode == "reproduce" else None)
            if mode == "reproduce":
                self.assertEqual(reproduction.call_count, 1)
                self.assertEqual(reproduction.call_args.args[10]["findings"][0]["basis"], "candidate")
            return result, packets

    def test_selection_is_bounded_and_cannot_pass_original_review(self):
        result, packets = self.exercise("ok")
        selections = [p for p in packets if p.get("observation_selection_only")]
        self.assertEqual([len(p["required_local_observations"]) for p in selections], [3, 3, 1])
        self.assertEqual(len(result[0][0]["local_requests"]), 7)
        self.assertEqual(result[0][0]["status"], "blocked")
        for packet in selections:
            ids = set(packet["required_local_observations"])
            self.assertEqual(set(packet["selection_criteria"]), ids)
            self.assertEqual(set(packet["criterion_proofs"]), ids)

    def test_selection_cannot_discard_blocked_or_failed_criteria(self):
        for mode in ("blocked", "fail"):
            with self.subTest(mode=mode):
                result, _ = self.exercise(mode)
                self.assertEqual(result[0][0]["status"], mode)
                self.assertTrue(all(c["status"] == mode for c in result[0][0]["criteria"]))
                selected = {r["requirement_id"] for r in result[0][0]["local_requests"]}
                self.assertEqual(len(selected), 0 if mode == "fail" else 7)

    def test_budget_reserves_selection_and_limits_retries(self):
        budget = routed.qa_budget(100, deferred=True)
        self.assertEqual(budget["reserved_calls"], 64)
        self.assertEqual(budget["selection_retries"], 0)
        self.assertEqual(routed.qa_budget(7, deferred=True)["selection_retries"], 3)
        self.assertEqual(routed.qa_budget(7, deferred=True)["reserved_calls"], 16)
        self.assertEqual(routed.qa_budget(100, deferred=False)["selection_retries"], 0)
        self.assertEqual(routed.qa_budget(500, deferred=True)["reserved_calls"], 64)
        self.assertEqual(routed.qa_budget(500, deferred=True)["selection_retries"], 0)
        with self.assertRaises(ValueError):
            routed.qa_budget(1100, deferred=True)

    def test_failed_selection_routes_to_bounded_reproduction(self):
        result, _ = self.exercise("reproduce")
        self.assertEqual(result[0][0]["status"], "fail")
        self.assertEqual(result[0][0]["local_requests"], [])

    def test_missing_or_wrongly_bound_requests_never_pass(self):
        for mode in ("missing", "bad_binding"):
            with self.subTest(mode=mode), self.assertRaises(agency.Rejected):
                self.exercise(mode)


if __name__ == "__main__":
    unittest.main()
