import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency


class ContinuationTests(unittest.TestCase):
    def test_only_owned_verified_qa_can_continue(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cycle = root / "runs" / "cycle-000001-12345678"
            cycle.mkdir(parents=True)
            task = {"id": "T", "queue": "integration"}
            base = {"source_id": "a", "tree_id": "b", "candidate_id": "ab"}
            target = {"source_id": "c", "tree_id": "d", "candidate_id": "cd"}
            result = cycle / "integration.result.json"
            result.write_text("{}")
            saved = {"task_signature": agency.task_signature(task), "baseline": base,
                     "target": target, "result_sha256": agency.sha_file(result)}
            (cycle / "staged-candidate.json").write_text(json.dumps(saved))
            cfg = {"approved_plan": {"sha256": "approved"}, "phase_timeout_seconds": 10}
            state = {"active": {"phase": "routed_qa", "started_epoch": time.time(),
                                "policy": {"settings": {"phase_seconds": 100}}}}
            with patch.object(agency, "stage_config", return_value={}), patch.object(
                    agency, "snapshot", return_value=target), patch.object(
                    agency, "pending_worker_records", return_value=False):
                first = agency.safe_timeout_continuation(cfg, root, state, cycle, base, task)
                self.assertEqual(first["phase_seconds"], 20)
                state["active"]["continuation"] = first
                second = agency.safe_timeout_continuation(cfg, root, state, cycle, base, task)
                self.assertEqual(second["phase_seconds"], 40)
                state["active"]["continuation"] = second
                self.assertIsNone(agency.safe_timeout_continuation(cfg, root, state, cycle, base, task))
                state["active"].pop("continuation")
                state["active"]["leases"] = ["owned"]
                self.assertIsNone(agency.safe_timeout_continuation(cfg, root, state, cycle, base, task))
                state["active"].pop("leases")
                state["active"]["phase"] = "trusted_checks"
                self.assertIsNone(agency.safe_timeout_continuation(cfg, root, state, cycle, base, task))
                cfg.update(mode="project", execution_worker={"root": "pinned"}, operation_budgets={"test": 30})
                self.assertIsNone(agency.safe_timeout_continuation(cfg, root, state, cycle, base, task))
                receipt = {"stem": "test_commands-0", "path": "trusted-receipt", "sha256": "sha"}
                state["active"]["check_timeout"] = receipt
                with patch("project_runner.verified_check_timeout", return_value=receipt):
                    retry = agency.safe_timeout_continuation(cfg, root, state, cycle, base, task)
                    self.assertEqual(retry["phase"], "trusted_checks")
                    self.assertEqual(retry["phase_seconds"], 30)
                    state["active"]["continuation"] = retry
                    self.assertIsNone(agency.safe_timeout_continuation(cfg, root, state, cycle, base, task))
                state["active"].pop("continuation")
                result.write_text("tampered")
                with patch("project_runner.verified_check_timeout", return_value=receipt):
                    self.assertIsNone(agency.safe_timeout_continuation(cfg, root, state, cycle, base, task))
