import json
from pathlib import Path
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import governance as gov
import migrate_state
import agency


class GovernanceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="governance fixture ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.base = {"source_id": "source", "tree_id": "tree", "candidate_id": "candidate"}
        self.task = {"id": "T", "summary": "Repair scoped behavior", "scope": ["src/"],
                     "criteria": ["independent test"], "evidence": ["test.log"]}

    def test_contract_transitions_idempotence_and_legacy_import(self):
        c = gov.contract(self.task, self.base, "run", "attempt")
        gov.transition(self.root, c, None, "assigned", "assignment")
        gov.transition(self.root, c, None, "assigned", "assignment")
        gov.transition(self.root, c, "assigned", "executing", "work")
        with self.assertRaises(ValueError):
            gov.transition(self.root, c, "assigned", "validating", "stale")
        gov.transition(self.root, c, "executing", "validating", "review")
        gov.finish(self.root, {"contract": c}, "accepted", "proof")
        with self.assertRaises(ValueError):
            gov.finish(self.root, {"contract": c}, "failed", "late result")
        self.assertEqual(gov.attempt_state(self.root, "attempt"), "accepted")
        rows = gov.read_events(self.root)
        legacy_root = self.root / "legacy"
        legacy_root.mkdir()
        ledger = legacy_root / "lifecycle.jsonl"
        previous = None
        lines = []
        for row in rows:
            body = dict(row, previous=previous)
            previous = gov.digest(body)
            lines.append(gov.canonical(dict(body, hash=previous)) + b"\n")
        raw = b"".join(lines) + b'{"partial":'
        ledger.write_bytes(raw)
        self.assertEqual(gov.attempt_state(legacy_root, "attempt"), "accepted")
        self.assertFalse((legacy_root / gov.DATABASE).exists())
        gov.recover(legacy_root)
        gov.recover(legacy_root)
        self.assertEqual(len(gov.read_events(legacy_root)), len(rows))
        gov.append(legacy_root, {"id": "new", "event": "example"})
        self.assertEqual(len(gov.read_events(legacy_root)), len(rows) + 1)
        self.assertEqual(ledger.read_bytes(), raw)

    def test_restart_after_durable_acceptance(self):
        c = gov.contract(self.task, self.base, "run", "attempt")
        gov.transition(self.root, c, None, "assigned", "assignment")
        gov.transition(self.root, c, "assigned", "executing", "work")
        gov.transition(self.root, c, "executing", "validating", "review")
        cycle = self.root / "runs" / "attempt"
        cycle.mkdir(parents=True)
        journal = cycle / "promotion.json"
        gov.atomic(journal, {"status": "committed", "target": self.base})
        state = agency.empty_state()
        result = {"outcome": "accepted", "cycle_id": "attempt", "checkpoint": self.base,
                  "task_id": "T", "proof_path": str(cycle), "task_signature": "revision"}
        state.update(checkpoint=self.base, decisions=[result], last_result=result,
                     active={"contract": c, "cycle_id": "attempt", "directory": str(cycle),
                             "journal": str(journal)})
        agency.recover_stale({}, state, self.root, self.base)
        self.assertIsNone(state["active"])
        self.assertFalse(state["reconciliation_required"])
        self.assertEqual(state["last_result"], result)
        self.assertEqual(gov.attempt_state(self.root, "attempt"), "accepted")
        self.assertEqual(agency.read_state(self.root)["last_result"], result)

    def test_budget_scope_and_stop_are_trusted(self):
        for scope in (["../outside"], ["C:/outside"], ["src\\bad"], ["src/", "src/"]):
            with self.assertRaises(ValueError):
                gov.contract(dict(self.task, scope=scope), self.base, "run", "attempt")
        with self.assertRaises(ValueError):
            gov.contract(self.task, self.base, "run", "attempt", limits={"model_calls": 100})
        c = gov.contract(self.task, self.base, "run", "attempt")
        with self.assertRaises(TimeoutError):
            gov.phase_start(self.root, c, "review", gov.LIMITS["model_calls"] + 1, time.time())
        with self.assertRaises(TimeoutError):
            gov.phase_start(self.root, c, "review", 1, time.time()-8000)
        gov.phase_start(self.root, c, "review", 1, time.time())
        with self.assertRaises(ValueError):
            gov.phase_start(self.root, c, "review", 2, time.time())
        with self.assertRaises(ValueError):
            gov.admission(expected="a", observed="a", scoped=True, reviewed=True, validated=True, stopped=True)


    def test_migration_resumes_without_rewriting_history(self):
        old, new = self.root / "v1", self.root / "v2"
        old.mkdir()
        state = agency.empty_state()
        (old / "state.json").write_text(json.dumps(state))
        (old / "threads.jsonl").write_text('{"thread_id":"old-thread"}\n')
        (old / "control.json").write_text('{"signal":"run"}')
        journal = old / "runs/cycle-1/promotion.json"
        journal.parent.mkdir(parents=True)
        journal.write_text('{"status":"committed","entries":[]}')
        original = migrate_state.inventory(old)
        def interrupt():
            raise RuntimeError("power loss")
        with self.assertRaises(RuntimeError):
            migrate_state.migrate(old, new, interrupt=interrupt)
        self.assertFalse(new.exists())
        plan = migrate_state.migrate(old, new)
        self.assertEqual(plan, migrate_state.migrate(old, new))
        self.assertEqual(original, migrate_state.inventory(old))
        self.assertEqual((new / "state.json").read_bytes(), (old / "state.json").read_bytes())
        self.assertEqual(json.loads((new / "control.json").read_text())["signal"], "stop")
        self.assertEqual(gov.read_events(new)[0]["event"], "legacy_import")

    def test_migration_refuses_pending_promotion_and_lease(self):
        old = self.root / "v1"
        old.mkdir()
        (old / "state.json").write_text(json.dumps(agency.empty_state()))
        journal = old / "runs/cycle/promotion.json"
        journal.parent.mkdir(parents=True)
        journal.write_text('{"status":"pending"}')
        with self.assertRaises(ValueError):
            migrate_state.migrate(old, self.root / "new")
        journal.write_text('{"status":"committed"}')
        (journal.parent / "ownership.json").write_text('{"state":"started"}')
        with self.assertRaises(ValueError):
            migrate_state.migrate(old, self.root / "new")

    def test_quiescent_state_swap_and_rollback_preserve_bytes(self):
        canonical, staged = self.root / "state", self.root / "state.next"
        canonical.mkdir()
        (canonical / "state.json").write_text(json.dumps(agency.empty_state()), encoding="utf-8")
        (canonical / "history.jsonl").write_text('{"fixture":true}\n', encoding="utf-8")
        before = migrate_state.inventory(canonical)
        migrate_state.migrate(canonical, staged)
        backup = self.root / "state.v1-backup"
        canonical.rename(backup)
        staged.rename(canonical)
        migrate_state.validate_migrated(canonical)
        canonical.rename(self.root / "state.v2-evidence")
        backup.rename(canonical)
        self.assertEqual(migrate_state.inventory(canonical), before)


if __name__ == "__main__":
    unittest.main()
