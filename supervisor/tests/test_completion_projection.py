import unittest
import sys
import json
import hashlib
import tempfile
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from supervisor.completion import external_delivery_requirements, _current_oracle, ProfileEvidenceReader
from supervisor import governance
from supervisor.kpi_projection import sprint_v2_metrics


class CompletionProjectionTests(unittest.TestCase):
    def test_current_oracle_rejects_unbound_and_stale_observations(self):
        row = {"id": "C1", "target_key": "local"}
        oracle = {"criteria": [{"criterion_id": "C1", "target_key": "local",
                  "expected_sha256": governance.digest(row), "methods": ["cli"],
                  "required_observations": [{"id": "O1"}]}]}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "oracle.json"
            path.write_text(json.dumps(oracle), encoding="utf-8")
            ref = {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
            def new_reader():
                reader = ProfileEvidenceReader.__new__(ProfileEvidenceReader)
                reader.contract = {"project": {"assurance": {"oracle_ref": ref}}}
                reader._oracle_loaded, reader._oracle = False, None
                return reader
            reader = new_reader()
            receipt = {"status": "passed", "boundary_released": True,
                       "candidate": {"manifest_sha256": "b" * 64},
                       "candidate_manifest_sha256": "b" * 64, "configuration_sha256": "c" * 64,
                       "method": "cli", "criterion_keys": [{"criterion_id": "C1",
                       "target_key": "local", "definition_sha256": governance.digest(row)}]}
            with patch("supervisor.intake_assurance.verify"):
                self.assertFalse(_current_oracle(receipt, row, reader))
                receipt.update(oracle_sha256=ref["sha256"], oracle_observation_ids=["O1"])
                self.assertTrue(_current_oracle(receipt, row, reader))
                path.write_text("changed", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "changed"):
                    _current_oracle(receipt, row, new_reader())
                receipt["oracle_sha256"] = "d" * 64
                self.assertFalse(_current_oracle(receipt, row, reader))

    def test_grants_are_not_delivery_requirements(self):
        contract = {"project": {"delivery": {"form": "local", "targets": []}},
                    "authority": {"external_actions": [
                        {"operation": "deploy", "target": "staging"}]}}
        self.assertEqual(external_delivery_requirements(contract), [])
        contract["project"]["delivery"]["targets"] = ["staging"]
        self.assertEqual(external_delivery_requirements(contract)[0]["target"], "staging")

    def test_usage_preserves_unknown_measurements(self):
        projection = {"usage": {"totals": {"model_tokens": 17, "cost_usd": None},
                                "observability": {"model_tokens": "partial", "cost_usd": "unknown"}}}
        metrics = sprint_v2_metrics(projection)
        self.assertIsNone(metrics["usage"]["cost_usd"])
        self.assertEqual(metrics["usage_observability"]["model_tokens"], "partial")


if __name__ == "__main__":
    unittest.main()
