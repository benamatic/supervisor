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
from dashboard import DashboardServer
from dashboard_data import HISTORY_LIMIT, SnapshotReader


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
        plan = {"roadmap": "1. Initial feature T1 R1\n2. Unmapped future work"}
        self.plan = self.root / "plan.json"
        self.write(self.plan, plan)
        self.config["approved_plan"] = {"path": "plan.json", "sha256": hashlib.sha256(self.plan.read_bytes()).hexdigest()}
        self.write(self.profile, self.config)

    @staticmethod
    def write(path, data):
        governance.atomic(path, data)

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

    def test_http_only_exposes_sanitized_known_records(self):
        self.config["objective"] = "Example token=ghp_12345678901234567890 C:\\private\\file.txt"
        self.write(self.profile, self.config)
        with DashboardServer(self.profile, 0) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            def request(method, path, headers=None):
                connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                try:
                    connection.request(method, path, headers=headers or {})
                    response = connection.getresponse()
                    return response.status, dict(response.getheaders()), response.read().decode()
                finally:
                    connection.close()
            try:
                status, headers, body = request("GET", "/api/snapshot")
                self.assertEqual(status, 200)
                self.assertEqual(headers["Cache-Control"], "no-store")
                self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
                for secret in ("ghp_12345678901234567890", "private", "transcript", "secret.log", "raw.log", "proof_path", "codex"):
                    self.assertNotIn(secret, body)
                self.assertEqual(request("GET", "/")[0], 200)
                self.assertEqual(request("GET", "/dashboard.js")[0], 200)
                self.assertEqual(request("GET", f"/api/evidence/{self.accepted}")[0], 200)
                for path in ("/api/evidence/../state.json", "/state.json", "/api/evidence/unknown", "/api/snapshot?file=secret"):
                    self.assertEqual(request("GET", path)[0], 404)
                self.assertEqual(request("GET", "/api/snapshot", {"Host": "untrusted.example"})[0], 403)
                self.assertEqual(request("GET", "/api/snapshot", {"Origin": "https://untrusted.example"})[0], 403)
                self.assertEqual(request("POST", "/api/snapshot")[0], 405)
                self.assertEqual(json.loads((self.state_root / "state.json").read_text()), self.state)
            finally:
                server.shutdown()
                thread.join(timeout=3)

    def test_agent_settings_save_and_live_role_resolution(self):
        original_profile = self.profile.read_bytes()
        original_state = (self.state_root / "state.json").read_bytes()
        cfg = {"_config_path": str(self.profile), "codex": ["codex"], "mode": "project",
               "protected_codex_permissions": True}
        with DashboardServer(self.profile, 0) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()

            def request(method, body=None, headers=None):
                connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                try:
                    connection.request(method, "/api/agent-settings",
                                       body=json.dumps(body) if body is not None else None,
                                       headers=headers or {"Content-Type": "application/json"})
                    response = connection.getresponse()
                    return response.status, json.loads(response.read())
                finally:
                    connection.close()

            try:
                status, initial = request("GET")
                self.assertEqual(status, 200)
                self.assertEqual(initial["settings"], {"default": agent_settings.DEFAULT, "areas": {}})
                self.assertEqual(agent_settings.select(cfg, "integration"), agent_settings.DEFAULT)
                argv = codex_access.command(cfg, self.root / "source")
                self.assertEqual(argv[argv.index("--model") + 1], "gpt-6-luna")
                self.assertIn('model_reasoning_effort="medium"', argv)
                overrides = {
                    "default": {"model": "gpt-6-luna", "reasoning_effort": "low"},
                    "areas": {"integration": {"model": "gpt-6-sol", "reasoning_effort": "high"},
                              "qa": {"model": "gpt-6.3-astra", "reasoning_effort": "medium"}}}
                payload = {"settings": overrides, "revision": initial["revision"]}
                self.assertEqual(request("PUT", payload, {"Origin": "https://untrusted.example",
                                                        "Content-Type": "application/json"})[0], 403)
                self.assertEqual(request("PUT", payload, {"Content-Type": "text/plain"})[0], 415)
                invalid = {"default": {"model": "--dangerously-skip", "reasoning_effort": "high"}, "areas": {}}
                self.assertEqual(request("PUT", dict(payload, settings=invalid))[0], 400)
                invalid = dict(overrides, areas={"unrecognized": agent_settings.DEFAULT})
                self.assertEqual(request("PUT", dict(payload, settings=invalid))[0], 400)
                self.assertFalse(agent_settings.path_for(self.profile).exists())
                status, updated = request("PUT", payload)
                self.assertEqual(status, 200)
                self.assertEqual(updated["settings"], overrides)
                self.assertEqual(request("GET")[1], updated)
                self.assertEqual(request("PUT", payload)[0], 409)
                self.assertEqual(agent_settings.select(cfg, "routed_qa"), overrides["areas"]["qa"])
                self.assertEqual(agent_settings.select(cfg, "research"), overrides["default"])
                argv = codex_access.command(cfg, self.root / "source", preset=agent_settings.select(cfg, "integration"))
                self.assertEqual(argv[argv.index("--model") + 1], "gpt-6-sol")
                self.assertIn('model_reasoning_effort="high"', argv)
                self.assertIn('approval_policy="never"', argv)
                self.assertIn("--ignore-user-config", argv)
                self.assertIn("permissions.supervisor-role.network.enabled=false", argv)
                self.assertEqual(request("PUT", {"settings": initial["settings"],
                                                 "revision": updated["revision"]})[0], 200)
                self.assertEqual(agent_settings.select(cfg, "integration"), agent_settings.DEFAULT)
                self.assertEqual(self.profile.read_bytes(), original_profile)
                self.assertEqual((self.state_root / "state.json").read_bytes(), original_state)
            finally:
                server.shutdown()
                thread.join(timeout=3)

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
