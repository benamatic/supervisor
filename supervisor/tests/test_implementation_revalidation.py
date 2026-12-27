import unittest
from unittest.mock import patch
import hashlib
import json
from pathlib import Path
import tempfile
from contextlib import ExitStack
from types import SimpleNamespace

import agency
import governance as gov
import approved_plan
import routed


class ImplementationRevalidationTests(unittest.TestCase):
    def setUp(self):
        self.definition = {"text": "The application opens a document", "version": "1"}
        self.ledger = {"active": {"R": self.definition}, "implemented": {"R": {
            "definition": gov.digest(self.definition), "evidence_sha256": "proof", "gate_sha256": "old"}}}

    def test_reviewed_compatible_gate_is_cached(self):
        cache = {}
        with patch("approved_plan.compatible_implementation_gate", return_value=True) as compatible:
            self.assertTrue(agency.implementation_current({}, self.ledger, "R", "new", cache))
            self.assertTrue(agency.implementation_current({}, self.ledger, "R", "new", cache))
            compatible.assert_called_once_with({}, "old", "new")

    def test_changed_definition_and_missing_evidence_are_rejected(self):
        with patch("approved_plan.compatible_implementation_gate", return_value=True) as compatible:
            self.ledger["active"]["R"] = dict(self.definition, version="2")
            self.assertFalse(agency.implementation_current({}, self.ledger, "R", "new", {}))
            self.ledger["active"]["R"] = self.definition
            self.ledger["implemented"]["R"].pop("evidence_sha256")
            self.assertFalse(agency.implementation_current({}, self.ledger, "R", "new", {}))
            compatible.assert_not_called()

    def test_unreviewed_gate_is_rejected(self):
        with patch("approved_plan.compatible_implementation_gate", return_value=False):
            self.assertFalse(agency.implementation_current({}, self.ledger, "R", "new", {}))

    def test_reviewed_split_cannot_broaden_scope(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            migration = root / "plan-migrations" / "one"
            migration.mkdir(parents=True)
            parent = {"id": "T", "scope": ["src/"], "requirement_ids": ["A", "B"], "dependencies": []}
            old = {"requirements": ["A", "B"], "tasks": [parent]}
            new = {"requirements": ["A", "B"], "tasks": [dict(parent, id="T1", requirement_ids=["A"]),
                   dict(parent, id="T2", requirement_ids=["B"], dependencies=["T1"])]}
            def write_plan(name, plan):
                path = root / name
                raw = json.dumps(plan).encode()
                path.write_bytes(raw)
                return {"path": str(path), "sha256": hashlib.sha256(raw).hexdigest()}
            def write_migration():
                before, after = write_plan("old.json", old), write_plan("new.json", new)
                for name, binding in (("before", before), ("after", after)):
                    (migration / (name + ".json")).write_text(json.dumps({"approved_plan": binding,
                        "protected_suite": {"checks": []}}), encoding="utf-8")
                (migration / "committed.json").write_text(json.dumps({"plan_sha256": after["sha256"]}), encoding="utf-8")
            write_migration()
            first_gate, second_gate = gov.digest("before"), gov.digest("after")
            with patch("routed.gate_identity", side_effect=lambda cfg:
                       first_gate if cfg["approved_plan"]["path"].endswith("old.json") else second_gate):
                self.assertTrue(approved_plan.compatible_implementation_gate({"state_dir": temp}, first_gate, second_gate))
                new["tasks"][1]["scope"] = ["."]
                write_migration()
                self.assertFalse(approved_plan.compatible_implementation_gate({"state_dir": temp}, first_gate, second_gate))

    def test_scheduler_rechecks_accepted_task_without_engineering(self):
        with tempfile.TemporaryDirectory() as temp, ExitStack() as stack:
            task = {"id": "T", "scope": ["app.py"], "evidence": ["app.py"], "criteria": ["Launch"],
                    "requirement_ids": ["R"], "dependencies": []}
            current = {"source_id": "a", "tree_id": "a", "candidate_id": "a"}
            state = {"decisions": [{"task_id": "T", "task_signature": agency.task_signature(task),
                                    "outcome": "accepted", "cycle_id": "cycle-1", "checkpoint": current}],
                     "attempts": {}, "task_blocks": {}}
            ledger = dict(self.ledger, lifecycle={"R": "open"})
            cfg = {"mode": "fixture", "workflow": "routed", "state_dir": temp}
            def mock(name, **kwargs):
                return stack.enter_context(patch(name, **kwargs))
            mock("agency.adapter_for", return_value=SimpleNamespace(make_packet=lambda *_: {"ready_tasks": [dict(task)]}))
            mock("agency.current_policy", return_value={"settings": {"repair_limit": 3, "history_limit": 3,
                                                                     "context_mode": "standard"}})
            mock("qa_oversight.separated", return_value=True)
            mock("routed.gate_identity", return_value="new")
            mock("routed.requirements", return_value=(ledger, None))
            mock("approved_plan.compatible_implementation_gate", return_value=False)
            mock("prerequisites.disposition", return_value=SimpleNamespace(ready=True, record=lambda: {}))
            mock("routed.pending_prerequisites", return_value={})
            packet = agency._packet_for(cfg, state, current, persist_requirements=False)
            self.assertEqual([t["id"] for t in packet["ready_tasks"]], ["T"])
            self.assertTrue(packet["ready_tasks"][0]["_agency_verify_existing"])
            self.assertTrue(packet["ready_tasks"][0]["_agency_revalidate"])
            mock("approved_plan.compatible_implementation_gate", return_value=True)
            packet = agency._packet_for(cfg, state, current, persist_requirements=False)
            self.assertEqual(packet["ready_tasks"], [])

    def test_revalidation_promotion_records_current_implementation_only(self):
        with tempfile.TemporaryDirectory() as temp, patch("qa_oversight.separated", return_value=True):
            root = Path(temp)
            candidate = {"source_id": "source", "tree_id": "tree", "candidate_id": "candidate"}
            gate = gov.digest("new-gate")
            self.ledger["lifecycle"] = {"R": "open"}
            routed.record_promotion({}, root, self.ledger, candidate, "new-proof", ["R"], gate)
            saved = json.loads((root / "requirements.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["implemented"]["R"]["gate_sha256"], gate)
            self.assertEqual(saved["implemented"]["R"]["candidate"], candidate)
            self.assertEqual(saved["lifecycle"]["R"], "open")
            self.assertTrue(agency.implementation_current({"state_dir": temp}, saved, "R", gate, {}))
