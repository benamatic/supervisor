import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from supervisor.functional_qa import oracle_selection
from supervisor import governance


class OracleSelectionTest(unittest.TestCase):
    def test_exit_only_selection_cannot_satisfy_behavioral_oracle(self):
        row = {"id": "C1", "target_key": "any"}
        oracle = {"criteria": [{"criterion_id": "C1", "target_key": "any",
            "expected_sha256": governance.digest(row), "methods": ["local_command"],
            "required_observations": [{"id": "effect", "kind": "behavioral", "description": "Observe output",
                                       "expected_effect": "record created"}]}]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "oracle.json"
            path.write_text(json.dumps(oracle), encoding="utf-8")
            assignment = {"criteria": [row], "test_scope": {"oracle_ref": {
                "path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}}}
            scenario = {"method": "local_command", "criterion_keys": [{"criterion_id": "C1", "target_key": "any"}],
                "oracle_observation_ids": ["effect"], "assertions": [{"source": "exit_code", "expected": 0}]}
            with self.assertRaisesRegex(ValueError, "discriminating"):
                oracle_selection(assignment, scenario)
            scenario["assertions"].append({"source": "stdout", "operator": "equals", "expected": "stub ok"})
            with self.assertRaisesRegex(ValueError, "discriminating"):
                oracle_selection(assignment, scenario)
            scenario["assertions"].append({"source": "stdout", "operator": "equals", "expected": "record created"})
            self.assertEqual(oracle_selection(assignment, scenario)["oracle_observation_ids"], ["effect"])
            oracle["criteria"][0]["required_observations"].append(
                {"id": "exit", "kind": "behavioral", "description": "Check exit", "expected_effect": "0"})
            path.write_text(json.dumps(oracle), encoding="utf-8")
            assignment["test_scope"]["oracle_ref"]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
            scenario["oracle_observation_ids"].append("exit")
            scenario["assertions"][0]["operator"] = "equals"
            self.assertEqual(oracle_selection(assignment, scenario)["oracle_observation_ids"], ["effect", "exit"])
