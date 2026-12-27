import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency
import governance
import routed


class ExactProbeReplayTests(unittest.TestCase):
    def test_only_sealed_matching_source_and_definition_become_fresh_requests(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            previous = root / "runs/cycle-001"
            evidence = previous / "evidence"
            evidence.mkdir(parents=True)
            candidate = {"source_id": "same"}
            required = {"R": {"id": "R", "text": "behavior"}}
            request = {"requirement_id": "R", "argv": ["python", "-c", "import sample"],
                       "cwd": ".", "exit_code": 0, "operator": "contains", "expected": "ok",
                       "rationale": "Exercise the actual candidate behavior."}
            row = {"requirement_id": "R", "request": request, "plan": "plan", "worker_record": "worker"}
            docs = {"evidence/local-verification.json": {"candidate": candidate, "rows": [row]},
                    "evidence/qa-decision.json": {"candidate": candidate, "passed": True,
                        "evidence_sha256": "checks", "criteria": [{"id": "R", "status": "pass", "rationale": "Verified", "evidence": ["plan", "worker"]}]},
                    "qa-checkpoint.json": {"candidate": candidate, "configuration": "old-gate", "gate": "gate-hash"},
                    "evidence/requirements-index.json": required}
            for name, data in docs.items():
                (previous / name).write_text(json.dumps(data), encoding="utf-8")
            validation = {key: {"path": str(previous / name), "sha256": agency.sha_file(previous / name)}
                          for key, name in (("local_verification", "evidence/local-verification.json"),
                                            ("independent_qa", "evidence/qa-decision.json"),
                                            ("qa_checkpoint", "qa-checkpoint.json"))}
            validation["independent_qa"]["evidence_sha256"] = governance.digest({
                "check_evidence_sha256": "checks", "qa_sha256": validation["independent_qa"]["sha256"]})
            state = {"decisions": [{"outcome": "accepted", "checkpoint": candidate,
                "cycle_id": previous.name, "validation": validation}]}
            cycle = root / "runs/cycle-002"
            with patch("local_observation.verify_row") as verify, patch("local_observation.pin_python", side_effect=lambda r, c: r), \
                    patch("local_observation.validate_entrypoint"):
                def select(source=candidate, definitions=required):
                    return routed.exact_candidate_probe_requests(agency, state, root, cycle, source, {}, definitions, {}, {})
                self.assertTrue(select()["R"]["fresh_execution"])
                # The changed-candidate regression path uses the same sealed history,
                # but also requires the delivered ledger proof and matching gate.
                proof = {"status": "verified", "candidate": candidate, "definition": governance.digest(required["R"]),
                         "gate_sha256": "gate-hash", "evidence_sha256": validation["independent_qa"]["evidence_sha256"]}
                (root / "requirements.json").write_text(json.dumps({"verification": {"R": proof},
                    "lifecycle": {"R": "delivered"}}), encoding="utf-8")
                def regression(gate="old-gate"):
                    return routed.accepted_regression_requests(agency, state, root, cycle,
                        {"source_id": "changed"}, required, gate)
                self.assertEqual(regression()["R"]["request"], request)
                self.assertEqual(regression("changed-gate"), {})
                self.assertEqual(select({"source_id": "changed"}), {})
                self.assertEqual(select(definitions={"R": {"id": "R", "text": "changed"}}), {})
                verify.side_effect = ValueError("tampered receipt")
                self.assertEqual(select(), {})
                self.assertEqual(regression(), {})
                verify.side_effect = None
                (evidence / "qa-decision.json").write_text("{}", encoding="utf-8")
                self.assertEqual(select(), {})
                self.assertEqual(regression(), {})
