import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import governance as gov
import qa_coverage
import qa_oversight as qa


class FunctionalPolicyTests(unittest.TestCase):
    def test_policy_is_bound_to_reviewed_plan(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "plan.json"
            raw = json.dumps({"qa_policy": "functional-v1", "adoption": {"version": 3}}).encode()
            path.write_bytes(raw)
            cfg = {"approved_plan": {"path": str(path), "sha256": hashlib.sha256(raw).hexdigest()}}
            self.assertTrue(qa.separated(cfg))
            self.assertFalse(qa.requires_criterion_review(cfg, {}))
            self.assertFalse(qa.reserve_review(cfg, {"scope": ["."]}))
            path.write_text("{}", encoding="utf-8")
            with self.assertRaises(ValueError):
                qa.separated(cfg)

    def test_implementation_readiness_does_not_claim_acceptance(self):
        definition = {"text": "User can launch the application"}
        ledger = {"active": {"R1": definition}, "lifecycle": {"R1": "open"},
                  "implemented": {"R1": {"definition": gov.digest(definition),
                                          "gate_sha256": "gate", "evidence_sha256": "proof"}}}
        with patch("routed.gate_identity", return_value="gate"):
            qa.functional_ready(ledger, {})
            self.assertEqual(ledger["lifecycle"]["R1"], "open")
            ledger["implemented"]["R1"]["definition"] = "stale"
            with self.assertRaises(ValueError):
                qa.functional_ready(ledger, {})

    def test_no_native_proof_cannot_release(self):
        with self.assertRaises(ValueError):
            qa_coverage.functional_index({}, {}, {"R1": {}}, Path("."), "gate", [])
