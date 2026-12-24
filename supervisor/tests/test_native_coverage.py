"""Final coverage against bound native receipts and protected worker records."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency as a
import governance as gov
import qa_coverage
from native_qa import integration as native
from native_qa.manager import Manager
from test_native_qa import Provider, actions, CANDIDATE, SHA


class NativeCoverageTest(unittest.TestCase):
    def test_native_only_and_mixed_require_current_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cycle = root / "runs/cycle-000001-12345678"
            evidence = cycle / "evidence"
            evidence.mkdir(parents=True)
            (cycle / "target.json").write_text(json.dumps(CANDIDATE))
            (cycle / "task-contract.json").write_text(json.dumps({"queue": "integration"}))
            provider = Provider()
            manager = Manager(root / "native-qa", {"web": provider})
            check = {"id": "journey", "platform": "web", "requirements": ["R"],
                     "paths": ["app.py"], "actions": actions("Cancelled")}
            policy = {"project": "test", "install_root": str(root), "checks": [check],
                      "builds": {"web": {}}}
            cfg = {"mode": "project", "native_qa": policy,
                   "protected_suite": {"root": str(root), "checks": []}}
            config = {"candidate": CANDIDATE, "build": SHA, "artifact_sha256": SHA}
            definitions = {"R": {"id": "R", "text": "Cancellation is visible", "version": "1",
                                 "native_platforms": ["web"]}}
            ledger = {"active": definitions, "lifecycle": {"R": "delivered"}, "verification": {}}
            with patch.object(native, "manager", return_value=manager), \
                 patch.object(native, "environment", return_value=config), \
                 patch("codex_access.project_check_evidence"):
                rows = native.run_review(cfg, root, CANDIDATE, final=True, definitions=definitions)
                native_path = evidence / "native-verification.json"
                summary = evidence / "protected_commands.json"
                worker = evidence / "worker.json"
                assertion = root / "test.py"
                assertion.write_text("assert True", encoding="utf-8")
                def assemble(mixed, native_rows):
                    rules = []
                    results = []
                    if mixed:
                        identity = "test.py::C::test_it"
                        rules = [{"argv": ["check"], "runner": "other", "expected_tests": [identity],
                                  "requirement_ids": ["R"]}]
                        worker.write_text(json.dumps({"candidate": CANDIDATE, "exit_code": 0,
                            "worker_released": True, "expected_tests": [identity],
                            "executed_test_identities": [identity]}))
                        results = [{"worker_record": str(worker), "worker_record_sha256": a.sha_file(worker),
                                    "project_command": ["check"], "exit_code": 0}]
                    cfg["protected_suite"]["checks"] = rules
                    summary.write_text(json.dumps({"source_id": SHA, "tree_id": SHA, "results": results}))
                    native_path.write_text(json.dumps({"candidate": CANDIDATE, "rows": native_rows}))
                    checks = {"protected_commands": {"path": str(summary), "sha256": a.sha_file(summary)},
                              "native_verification": {"path": str(native_path), "sha256": a.sha_file(native_path)}}
                    digest = gov.digest({"candidate": CANDIDATE, "contract": "contract", "requirements": definitions,
                        "checks": checks, "baseline_observation": None, "suite": None, "runtime": None})
                    receipt = evidence / "engineering-verification.json"
                    receipt.write_text(json.dumps({"candidate": CANDIDATE, "passed": True,
                        "contract_hash": "contract", "evidence_sha256": digest}))
                    sha = a.sha_file(receipt)
                    verification = gov.digest({"check_evidence_sha256": digest, "qa_sha256": sha})
                    checks["engineering_verification"] = {"path": str(receipt), "sha256": sha,
                                                          "evidence_sha256": verification}
                    ledger["verification"]["R"] = {"status": "verified", "definition": gov.digest(definitions["R"]),
                        "candidate": CANDIDATE, "gate_sha256": "gate", "evidence_sha256": verification}
                    return {"decisions": [{"outcome": "accepted", "task_id": "T", "checkpoint": CANDIDATE,
                            "cycle_id": cycle.name, "validation": checks}]}
                for mixed in (False, True):
                    state = assemble(mixed, rows)
                    index = qa_coverage.build(a, cfg, root, state, ledger, CANDIDATE, "gate")
                    proofs = list(index["requirements"]["R"]["proofs"].values())
                    self.assertEqual(any(p["assertion"].startswith("native:") for p in proofs), True)
                    self.assertEqual(any(p["assertion"].startswith("test.py") for p in proofs), mixed)
                    for invalid in ([], [dict(rows[0], status="failed")]):
                        state = assemble(mixed, invalid)
                        with self.assertRaises(ValueError):
                            qa_coverage.build(a, cfg, root, state, ledger, CANDIDATE, "gate")
