"""Focused review projection entry-point and evidence integrity checks."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency
import governance
import qa_oversight
import routed


def exercise_review(module, root, mode):
    evidence = root / "evidence"
    evidence.mkdir(exist_ok=True)
    index = evidence / "index.json"
    agency.write_json(index, {"R": {"text": "Preserve behavior"}})
    check = evidence / "test_commands.json"
    agency.write_json(check, {"results": []})
    changes, diff = root / "changes.json", root / "changes.patch"
    changes.write_text("{}", encoding="utf-8")
    diff.write_text("diff", encoding="utf-8")
    target = {"candidate_id": "candidate", "source_id": "source", "tree_id": "tree", "files": {}}
    checks = {"test_commands": {"path": str(check), "sha256": agency.sha_file(check), "results": []}}
    seen = []
    def invoke(cfg, state, root, cycle, role, packet, stage, stop, **kwargs):
        prior = packet["prior"]
        seen.append(prior["evidence_sha256"])
        if mode == "tampered":
            diff.write_text("changed", encoding="utf-8")
        return {"evidence_sha256": "wrong" if mode == "binding" else prior["evidence_sha256"],
                "status": "fail" if mode == "fail" else "pass",
                "criteria": [{"id": "R", "status": "fail" if mode == "fail" else "pass",
                              "evidence": [str(check)], "rationale": "Independent check result"}],
                "findings": [], "local_requests": []}
    envelope = lambda phase, target, prior: {"prior": prior}
    prior = {"changes": str(changes), "diff": str(diff),
             "baseline_observation": {"path": str(changes), "sha256": agency.sha_file(changes)}}
    with patch.object(agency, "invoke", side_effect=invoke), patch.object(agency, "check_unchanged"), \
            patch.object(agency, "check_reference_revisions"), patch.object(module, "record_verification"), \
            patch.object(qa_oversight, "policy", return_value={"mode": "synchronous"}), \
            patch.object(qa_oversight, "blocked_paths", return_value=False), \
            patch.object(qa_oversight, "requires_criterion_review", return_value=True):
        try:
            result = module.review_candidate(
                agency, {"mode": "fixture"}, {}, root, root, root, {}, target, target, {},
                lambda: False, {"R": {"text": "Preserve behavior"}}, {}, ["R"], False, False,
                None, False, checks, None, True, [], False, {"contract_hash": "contract"},
                prior, {}, envelope, {"hypothesis": "test"}, None, None, "integration", index,
                agency.sha_file(index))
        except agency.Rejected as exc:
            return {"error": str(exc), "kind": exc.kind, "seen": seen}
    decision = agency.load_json(evidence / "qa-decision.json")
    return {"passed": result[0], "decision": decision, "seen": seen,
            "catalog": agency.load_json(evidence / "citation-index.json")}


class ReviewProjectionTests(unittest.TestCase):
    def test_evidence_binding_and_rejection(self):
        for mode in ("pass", "fail", "binding", "tampered"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                result = exercise_review(routed, Path(directory), mode)
                if mode == "pass":
                    self.assertTrue(result["passed"])
                    self.assertEqual(result["decision"]["evidence_sha256"], result["seen"][0])
                elif mode == "fail":
                    self.assertEqual(result["kind"], "behavioral")
                    self.assertIn("Independent QA", result["error"])
                else:
                    self.assertIn("error", result)
