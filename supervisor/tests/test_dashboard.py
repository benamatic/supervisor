"""Independent read-model, HTTP boundary and bounded-refresh dashboard checks."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency
import agent_settings
import codex_access
import governance
from dashboard_data import HISTORY_LIMIT, SnapshotReader


class OnboardingJobsTests(unittest.TestCase):
    def test_review_activity_follows_real_revisions(self):
        from supervisor import project_intake as intake
        from supervisor.tests.test_continuation_core import contract
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            iid = "a" * 32
            directory = root / "agency/intakes" / iid
            directory.mkdir(parents=True)
            intake.governance.atomic(root / "agency/current-intake.json", {"intake_id": iid})
            state = dict(intake_id=iid, project_name="test", mode="new", source_root=str(root / "product"),
                         context=[], conversation=[], exclusions=[], opaque_tracked_secrets=False)
            events = []

            def record(*args, **kwargs):
                status = intake.status(root)
                self.assertGreater(status["step_started"], 0)
                events.append((status["step"], status["review_pass"]))
                if len(args) > 1 and "defects" in args[1]:
                    self.assertEqual(args[1]["outcome_slots"], {"O1": "OA"})
                    self.assertEqual(args[1]["defect_slots"], {"D1": "gap"})
                    original = args[1]["reviewed_contract"]["roadmap"][0]["outcomes"][0]
                    changed = {k: v for k, v in original.items() if k != "id"}
                    changed["outcome"] = f"Revised outcome {len(events)}"
                    return {"outcomes": {"O1": changed}, "responses": {"D1": "Clarified the outcome"}}
                return intake.cc.validate_contract(contract())

            def check(*args, **kwargs):
                record()
                if len(events) < 6:
                    raise intake.intake_assurance.Revision([dict(id="gap", status="defect", reason="Revise",
                        action="Fix", criterion_id="CA", target_key="any")], args[1], False)
                return args[1]

            with patch.object(intake.adoption, "codex_request", side_effect=record), \
                    patch.object(intake.intake_assurance, "prepare", side_effect=check):
                result = intake._save_review(root, directory, state)
            self.assertEqual(events, [("draft", None), ("checks", 1), ("revising", 1),
                                      ("checks", 2), ("revising", 2), ("checks", 3)])
            self.assertEqual(result["phase"], "review")
            self.assertIsNone(result["step_started"])

    def test_retry_supersedes_failed_job_between_monitor_ticks(self):
        from supervisor.local_service import write
        from supervisor.service_web import onboarding_jobs
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            lock = root / "local-service-active/job.json"
            previous = {"id": "a" * 32, "state": "failed", "operation": "submit"}
            retry = {"id": "b" * 32, "state": "running", "operation": "clarify"}
            path = root / "local-jobs" / retry["id"] / "state.json"
            write(path, retry)
            write(lock, {"id": retry["id"]})
            jobs = onboarding_jobs(root, {"jobs": [previous]})
            self.assertEqual(jobs, [retry, previous])
            write(path, dict(retry, state="completed"))
            lock.unlink()
            self.assertEqual(onboarding_jobs(root, {"jobs": jobs})[0]["state"], "completed")


class DashboardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.state_root = self.root / "state"
        self.state_root.mkdir()
        (self.root / "source").mkdir()
        self.profile = self.root / "project.json"
        self.config = {"mode": "fixture", "source_root": "source", "state_dir": "state", "tasks_file": "tasks.json",
                       "requirements_file": "spec.json", "objective": "Example product", "codex": [sys.executable]}
        self.write(self.profile, self.config)
        self.base = {"candidate_id": "fixture-current", "source_id": "current", "tree_id": "current"}
        statuses = {"R1": "delivered", "R2": "planned", "R3": "regressed", "R4": "open", "R5": "superseded", "R6": "delivered"}
        self.definitions = {rid: {"id": rid, "version": "1", "text": f"Behavior {rid}", "origin": "spec"} for rid in statuses}
        self.tasks = [{"id": f"T{i}", "summary": f"Task {i}", "scope": ["app.py"], "criteria": [f"Behavior R{i}"],
                       "requirement_ids": [f"R{i}"], "dependencies": [], "queue": "integration"} for i in (1, 2, 3, 4, 6)]
        self.write(self.root / "tasks.json", self.tasks)
        self.write(self.root / "spec.json", {"requirements": [{k: v for k, v in d.items() if k != "origin"} for d in self.definitions.values()]})
        self.state = agency.empty_state()
        self.state.update(status="running", cycle=2, checkpoint=self.base, task_blocks={"T2": {"reason": "secret-private-blocker", "permanent": True}})
        self.accepted = "cycle-000001-accepted"
        self.active = "cycle-000002-active"
        self.state["decisions"] = [{"task_id": "T1", "outcome": "accepted", "cycle_id": self.accepted,
                                   "checkpoint": self.base, "task_signature": agency.task_signature(self.tasks[0]), "proof_path": "C:/private/secret.log"}]
        self.state["active"] = {"cycle_id": self.active, "task_id": "T4", "phase": "integration", "directory": "/private/transcript", "pid": os.getpid(), "started_at": governance.utc()}
        self.write(self.state_root / "state.json", self.state)
        self.verifications = {"R1": {"status": "verified", "candidate": self.base, "definition": governance.digest(self.definitions["R1"])},
                              "R6": {"status": "verified", "candidate": dict(self.base, source_id="obsolete"), "definition": governance.digest(self.definitions["R6"])}}
        self.ledger = {"version": 2, "lifecycle": statuses, "active": self.definitions, "verification": self.verifications, "history": {}}
        self.write(self.state_root / "requirements.json", self.ledger)
        for aid, task in ((self.accepted, self.tasks[0]), (self.active, self.tasks[3])):
            bound = governance.contract(task, self.base, "run", aid)
            governance.transition(self.state_root, bound, None, "assigned", "private reason")
            governance.transition(self.state_root, bound, "assigned", "executing", "integration")
            governance.phase_start(self.state_root, bound, "integration", 1, time.time(),
                                   preset={"model": "gpt-6-luna", "reasoning_effort": "medium"})
            cycle = self.state_root / "runs" / aid
            self.write(cycle / "task-contract.json", bound)
            if aid == self.accepted:
                governance.append(self.state_root, {"id": governance.digest([aid, "finished"]), "event": "phase_finished", "attempt_id": aid,
                                                      "phase": "integration", "model": "gpt-6-luna",
                                                      "usage": {"input_tokens": 120, "output_tokens": 30}, "evidence_path": "private/secret.log"})
                governance.transition(self.state_root, bound, "executing", "validating", "check")
                governance.transition(self.state_root, bound, "validating", "accepted", "verified")
                self.write(cycle / "evidence/requirements-index.json", {"R1": self.definitions["R1"]})
                self.write(cycle / "evidence/qa-decision.json", {"passed": True, "criteria": [{"id": "R1", "status": "pass", "rationale": "secret transcript"}]})
                self.write(cycle / "evidence/protected_commands.json", {"results": [{"exit_code": 0, "test_count": 1, "stdout": "C:/private/raw.log"}]})
                self.write(cycle / "result.json", {"outcome": "accepted"})
                (cycle / "routed_qa.prompt.txt").write_text("SECRET-TRANSCRIPT", encoding="utf-8")
                self.state["decisions"][0]["validation"] = {
                    key: {"sha256": hashlib.sha256((cycle / "evidence" / filename).read_bytes()).hexdigest()}
                    for key, filename in (("independent_qa", "qa-decision.json"),
                                          ("protected_commands", "protected_commands.json"))}
        self.write(self.state_root / "state.json", self.state)
        plan = {"roadmap": "1. Initial feature T1 R1\n2. Unmapped future work"}
        self.plan = self.root / "plan.json"
        self.write(self.plan, plan)
        self.config["approved_plan"] = {"path": "plan.json", "sha256": hashlib.sha256(self.plan.read_bytes()).hexdigest()}
        self.write(self.profile, self.config)

    @staticmethod
    def write(path, data):
        governance.atomic(path, data)

    def test_retained_check_effort_reaches_dashboard_projection(self):
        from check_measurements import summarize
        cycle = self.state_root / "runs" / self.accepted
        path = cycle / "evidence/protected_commands.json"
        self.write(path, {"results": [{"exit_code": 0, "worker_record_sha256": "worker",
                                      "seconds": 8, "reused_from": {"sha256": "prior"}}]})
        self.state["decisions"][0]["validation"]["protected_commands"]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        self.write(self.state_root / "state.json", self.state)
        checks = SnapshotReader(self.profile).snapshot()["evidence"][self.accepted]["checks"]
        effort = summarize([{"results": [dict(c, reused_from=c.get("reused")) for c in checks]}])
        self.assertEqual(effort["check_seconds"], 0)
        self.assertEqual(effort["retained_check_seconds"], 8)

    def test_accuracy_checkpoint_roles_roadmap_and_history(self):
        view = SnapshotReader(self.profile).snapshot()
        self.assertTrue(view["available"])
        self.assertFalse(view["stale"])
        status = {r["id"]: r["status"] for r in view["requirements"]}
        self.assertEqual(status, {"R1": "delivered", "R2": "blocked", "R3": "regressed", "R4": "in_progress", "R5": "superseded", "R6": "awaiting_verification"})
        metrics = view["metrics"]
        self.assertEqual(metrics["completion"], 20.0)
        self.assertEqual(metrics["completed_tasks"], 1)
        self.assertEqual(metrics["model_calls"], 2)
        self.assertEqual(metrics["tokens"], {"input_tokens": 120, "output_tokens": 30, "cached_input_tokens": None})
        self.assertEqual(metrics["test_rate"], 100.0)
        self.assertEqual(metrics["first_pass_rate"], 100.0)
        self.assertEqual(metrics["active_assignments"], 1)
        self.assertEqual(view["milestones"][0]["percent"], 100.0)
        self.assertIsNone(view["milestones"][1]["percent"])
        self.assertEqual(view["history"][0]["verified"], 1)
        self.assertIsNone(view["history"][1]["verified"])
        integration = next(r for r in view["roles"] if r["name"] == "Integration engineer")
        self.assertEqual(integration["assignments"], ["T4"])
        self.assertEqual(integration["status"], "active")
        self.assertEqual(integration["last"]["requested_model"], "gpt-6-luna")
        self.assertEqual(integration["last"]["reasoning_effort"], "medium")
        self.assertIsNone(integration["last"]["observed_model"])
        self.assertEqual(view["evidence"][self.accepted]["qa"], "pass")

    def test_revision_and_archived_legacy_ledger(self):
        reader = SnapshotReader(self.profile)
        original = reader.snapshot()
        spec = json.loads((self.root / "spec.json").read_text())
        spec["requirements"][0]["text"] = "Revised behavior"
        self.write(self.root / "spec.json", spec)
        revised = reader.snapshot()
        self.assertEqual(revised["metrics"]["delivered"], 0)
        self.assertEqual(revised["requirements"][0]["status"], "awaiting_verification")
        path = self.state_root / "lifecycle.jsonl"
        raw = b'{"partial":'
        path.write_bytes(raw)
        view = reader.snapshot()
        self.assertEqual(view["metrics"]["delivered"], revised["metrics"]["delivered"])
        self.assertEqual(path.read_bytes(), raw)
        self.assertTrue(original["available"])

    def test_dead_owner_and_changed_evidence_are_not_reported_as_live(self):
        cycle = self.state_root / "runs" / self.accepted / "evidence"
        qa = cycle / "qa-decision.json"
        self.state["decisions"][0]["validation"] = {"independent_qa": {"sha256": hashlib.sha256(qa.read_bytes()).hexdigest()}}
        self.write(self.state_root / "state.json", self.state)
        self.write(qa, {"passed": True, "criteria": [{"id": "R1", "status": "pass"}, {"id": "R2", "status": "pass"}]})
        with patch("dashboard_data.pid_alive", return_value=False):
            view = SnapshotReader(self.profile).snapshot()
        self.assertTrue(view["stale"])
        self.assertIsNone(view["evidence"][self.accepted]["qa"])
        self.assertIsNone(view["history"][0]["verified"])
        integration = next(r for r in view["roles"] if r["name"] == "Integration engineer")
        self.assertNotEqual(integration["status"], "active")

    def test_uninitialized_profile_does_not_invent_metrics(self):
        profile = self.root / "new.json"
        self.write(profile, {"state_dir": "not-started", "objective": "New project"})
        view = SnapshotReader(profile).snapshot()
        self.assertTrue(view["available"])
        self.assertFalse(view["has_records"])
        for key in ("completion", "active_assignments", "requirements", "model_calls", "test_rate", "integration", "operating_seconds"):
            self.assertIsNone(view["metrics"][key], key)
        self.assertEqual(view["history"], [])

    def test_projection_omits_private_evidence(self):
        self.config["objective"] = "Example token=ghp_12345678901234567890 C:/private/file.txt"
        self.write(self.profile, self.config)
        view = SnapshotReader(self.profile).snapshot()
        encoded = json.dumps(view)
        for secret in ("ghp_12345678901234567890", "SECRET-TRANSCRIPT", "secret.log", "raw.log", "proof_path"):
            self.assertNotIn(secret, encoded)

    def test_engine_settings_revision_and_legacy_migration(self):
        import engine_settings
        import engines
        legacy = {"default": {"model": "gpt-6-luna", "reasoning_effort": "low"},
                  "areas": {"qa": {"model": "gpt-6-sol", "reasoning_effort": "high"}}}
        agent_settings.save(self.profile, legacy)
        settings = engine_settings.read_settings(self.root)
        self.assertEqual(settings["areas"]["qa"]["engine"], "codex")
        revision = governance.digest(settings)
        settings["default"] = {"engine": "claude", "provider": "anthropic", "model": "test", "reasoning_effort": None}
        engine_settings.update_settings(self.root, settings, revision)
        with self.assertRaises(engine_settings.RevisionConflict):
            engine_settings.update_settings(self.root, settings, revision)
        self.assertEqual(engine_settings.resolve(self.root, "routed_qa")["model"], "gpt-6-sol")
        self.assertEqual(engine_settings.resolve(self.root, "recovery")["model"], "test")
        settings["areas"]["recovery"] = dict(settings["default"], model="assistant")
        engine_settings.update_settings(self.root, settings, governance.digest(engine_settings.read_settings(self.root)))
        self.assertEqual(engine_settings.resolve(self.root, "recovery")["model"], "assistant")
        self.assertEqual(engine_settings.resolve(self.root, "qa")["model"], "gpt-6-sol")
        self.assertEqual(engine_settings.resolve(self.root, "onboarding")["engine"], "claude")

    def test_retry_cohort_keeps_unknown_usage_and_bound_qa(self):
        aid = "cycle-000000-retry"
        accepted_contract = json.loads((self.state_root / "runs" / self.accepted / "task-contract.json").read_text())
        task = dict(self.tasks[0], task_revision=accepted_contract["acceptance_sha256"])
        bound = governance.contract(task, self.base, "run", aid)
        governance.transition(self.state_root, bound, None, "assigned", "retry fixture")
        governance.transition(self.state_root, bound, "assigned", "executing", "integration")
        governance.append(self.state_root, {"id": "retry-native", "event": "phase_finished",
            "attempt_id": aid, "phase": "integration", "engine": "claude",
            "provider": "anthropic", "model": "test", "usage": None})
        governance.transition(self.state_root, bound, "executing", "failed", "behavioral failure")
        self.write(self.state_root / "runs" / aid / "task-contract.json", bound)
        view = SnapshotReader(self.profile).snapshot()
        self.assertEqual(view["requirements"][0]["status"], "delivered")
        self.assertEqual(view["evidence"][self.accepted]["qa"], "pass")
        self.assertGreater(view["metrics"]["retry_rate"], 0)
        cohort = next(c for c in view["engine_metrics"] if c["engine"] == "claude")
        self.assertEqual(cohort["unknown_usage"], 1)
        self.assertEqual(cohort["unknown_cost"], 1)

    def test_resource_totals_and_incremental_projection(self):
        cycle = self.state_root / "runs" / self.accepted
        self.write(cycle / "result.json", {"outcome": "accepted", "sprint_metrics": {
            "staging": {"files_copied": 3}, "worker_resources": {"setup_seconds": 2},
            "promotion_seconds": 1}})
        reader = SnapshotReader(self.profile)
        first = reader.snapshot()
        self.assertEqual(first["metrics"]["resources"]["staging.files_copied"], 3)
        with patch.object(governance, "events_since", wraps=governance.events_since) as events:
            governance.append(self.state_root, {"id": "extra", "event": "example"})
            second = reader.snapshot()
            self.assertEqual(events.call_count, 1)
        self.assertEqual(second["metrics"]["resources"], first["metrics"]["resources"])

    def test_bounded_history_and_cached_ledger(self):
        # Old decision records may exist without retained per-attempt artifacts.
        original = self.state["decisions"][0]
        self.state["decisions"] += [dict(original, cycle_id=f"cycle-{i:06d}-historic") for i in range(3, HISTORY_LIMIT + 15)]
        self.write(self.state_root / "state.json", self.state)
        reader = SnapshotReader(self.profile)
        started = time.monotonic()
        with patch.object(governance, "events_since", wraps=governance.events_since) as replay:
            first = reader.snapshot()
            second = reader.snapshot()
            self.assertEqual(replay.call_count, 1)
        self.assertTrue(first["history_truncated"])
        self.assertEqual(len(first["sprints"]), HISTORY_LIMIT)
        self.assertEqual(first["metrics"]["accepted_sprints"], second["metrics"]["accepted_sprints"])
        self.assertLess(time.monotonic() - started, 10)


if __name__ == "__main__":
    unittest.main()
