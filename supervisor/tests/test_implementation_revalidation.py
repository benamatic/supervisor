import unittest
from unittest.mock import patch
import hashlib
import json
from pathlib import Path
import tempfile

import agency
import governance as gov
import approved_plan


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
            with patch("routed.gate_identity", side_effect=lambda cfg:
                       "before" if cfg["approved_plan"]["path"].endswith("old.json") else "after"):
                self.assertTrue(approved_plan.compatible_implementation_gate({"state_dir": temp}, "before", "after"))
                new["tasks"][1]["scope"] = ["."]
                write_migration()
                self.assertFalse(approved_plan.compatible_implementation_gate({"state_dir": temp}, "before", "after"))
