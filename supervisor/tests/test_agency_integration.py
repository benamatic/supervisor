"""Focused approval, protected-failure and tracker lifecycle checks."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "supervisor"))
import approved_plan
import agency
import github_issues
import protected_blackbox
import project_runner
import routed
sys.path.insert(0, str(ROOT / "tools"))
import migrate_plan


class AgencyIntegrationTest(unittest.TestCase):
    def test_protected_reproduction_with_idle_or_active_agency(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            task = {"id": "T"}
            base = {"source_id": "one", "tree_id": "one", "candidate_id": "one", "files": {}}
            test = "test_behavior.py::Behavior::test_failure"
            check = {"group": "protected_commands", "command": ["check"], "tests": [test]}
            cfg = {"mode": "project", "state_dir": str(root), "_config_path": str(root / "config.json"),
                   "protected_suite": {"root": str(root), "checks": [
                       {"argv": check["command"], "minimum": 1, "expected_tests": [test]}]}}

            def run_worker(cfg, argv, stage, evidence, stem, env, stop, **kwargs):
                plan = evidence / "project-qa-plan.json"
                log = evidence / (stem + ".worker.log")
                log.write_text("Assertion failed", encoding="utf-8")
                agency.write_json(evidence / (stem + ".worker.json"), {
                    "candidate": agency.identity(base), "task_id": task["id"],
                    "command": check["command"], "worker_released": True,
                    "plan_sha256": agency.sha_file(plan), "log": str(log), "log_sha256": agency.sha_file(log),
                    "exit_code": 1, "failed_test_identities": [test]})
                return {"exit_code": 0}

            with patch.object(agency, "make_stage"), patch.object(agency, "snapshot", return_value=base), \
                 patch.object(agency, "config_from", return_value=cfg), patch.object(agency, "command", side_effect=run_worker):
                state = {"cycle": 0}
                for active, expected in ((None, None), ({"contract": {"contract_hash": "active-contract"}}, "active-contract")):
                    with self.subTest(active=active):
                        state["active"] = active
                        cycle, failures = routed.reproduce_checks(agency, cfg, state, root, base, task,
                            [check], {}, lambda: False, {"previous_repair": "FIX"})
                        plan = agency.load_json(cycle / "evidence/project-qa-plan.json")
                        self.assertEqual(plan["contract_hash"], expected)
                        self.assertEqual(failures, [(check, str(cycle / "evidence/protected_commands-0.worker.json"))])
                        self.assertEqual(state["active"], active)

    def test_unchanged_canonical_repair_reuses_approved_requirements(self):
        plan = json.loads((ROOT / "supervisor/tests/fixtures/legacy-plan.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            plan_path = root / "plan.json"
            plan_path.write_bytes(json.dumps(plan).encode("utf-8"))
            digest = hashlib.sha256(plan_path.read_bytes()).hexdigest()
            artifacts = approved_plan.render(plan, digest)
            compiled = root / "compiled"
            for filename, content in artifacts.items():
                path = compiled / filename
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content.encode("utf-8"))
            cfg = {"mode": "project",
                   "approved_plan": {"path": str(plan_path), "compiled": str(compiled), "sha256": digest},
                   "tasks_file": str(compiled / "tasks.json"),
                   "requirements_file": str(compiled / "requirements.json"),
                   "protected_suite": {"root": str(compiled / "suite"),
                                       "checks": json.loads(artifacts["checks.json"])}}
            task = plan["tasks"][0]
            base = {"source_id": "one", "tree_id": "one", "candidate_id": "one"}
            cycle = root / "runs/cycle-000001-test"
            (cycle / "evidence").mkdir(parents=True)
            agency.write_json(cycle / "base.json", base)
            agency.write_json(cycle / "target.json", base)
            report = cycle / "evidence/protected_commands.json"
            worker = cycle / "evidence/protected_commands-0.worker.json"
            command, rule = project_runner.protected_commands(cfg)[0]
            agency.write_json(worker, {"failed_test_identities": rule["expected_tests"]})
            results = [{"exit_code": 1, "project_command": command,
                        "worker_record": str(worker), "worker_record_sha256": agency.sha_file(worker)}]
            agency.write_json(report, {**base, "task_id": task["id"], "results": results})
            checks = {"protected_commands": {"path": str(report), "results": results}}
            finding = {"basis": "canonical", "summary": "Tally regression", "scope": ["tally.py"],
                       "criteria": ["Restore increment behavior"], "requirement_ids": ["TALLY-001"],
                       "evidence": [str(report)]}
            state = {}
            routed.reproduce_canonical(agency, cfg, state, root, cycle, base, base, task,
                                       [dict(finding, requirement_ids=["UNAPPROVED"])], checks, {}, lambda: False)
            self.assertFalse(state.get("routed_tasks"))
            routed.reproduce_canonical(agency, cfg, state, root, cycle, base, base, task,
                                       [finding], checks, {}, lambda: False)
            repair, = state["routed_tasks"].values()
            self.assertEqual(repair["requirement_ids"], task["requirement_ids"])
            self.assertEqual(repair["criteria"], task["criteria"])
            self.assertEqual(repair["repair_observations"], finding["criteria"])
            self.assertEqual(repair["origin"]["failed_check"], [{"group": "protected_commands",
                "command": command, "tests": sorted(rule["expected_tests"])}])
            self.assertEqual(repair["origin"]["gate"], routed.gate_identity(cfg))
            self.assertEqual(project_runner.selected_checks(cfg, repair["requirement_ids"]), cfg["protected_suite"]["checks"])

    def test_protected_failure_reuses_approved_requirement(self):
        plan = json.loads((ROOT / "supervisor/tests/fixtures/legacy-plan.json").read_text(encoding="utf-8"))
        artifacts = approved_plan.render(plan, "reviewed")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            suite = root / "suite"
            suite.mkdir()
            (suite / "test_requirement_0.py").write_text(artifacts["suite/test_requirement_0.py"], encoding="utf-8")
            candidate = root / "tally.py"
            candidate.write_text("class Tally:\n def increment(self): return 0\n", encoding="utf-8")
            def execute(argv, identity):
                result = subprocess.run([sys.executable, *argv[1:]], cwd=root, capture_output=True, text=True)
                return SimpleNamespace(output=result.stdout, exit_code=result.returncode)
            expected = ["test_requirement_0.py::TallyTest::test_increment"]
            self.assertFalse(protected_blackbox.run_suite(suite, expected, execute).passed)
            spec = root / "requirements.json"
            spec.write_text(artifacts["requirements.json"], encoding="utf-8")
            cfg = {"approved_plan": True, "requirements_file": str(spec),
                   "protected_suite": {"checks": json.loads(artifacts["checks.json"])}}
            task = plan["tasks"][0]
            finding = {"requirement_ids": ["TALLY-001"], "criteria": ["A new suggested criterion"]}
            binding = routed.approved_repair_binding(cfg, task, finding)
            self.assertEqual(binding["requirement_ids"], ["TALLY-001"])
            self.assertEqual(binding["criteria"], task["criteria"])
            with self.assertRaises(ValueError):
                routed.approved_repair_binding(cfg, task, {"requirement_ids": ["UNAPPROVED"]})
            candidate.write_text("class Tally:\n def __init__(self): self.n=0\n def increment(self):\n  self.n+=1\n  return self.n\n", encoding="utf-8")
            self.assertTrue(protected_blackbox.run_suite(suite, expected, execute).passed)

    def test_tracker_monitor_cancels_and_recovers(self):
        original = {"dispatchable": True, "revision": "one"}
        config = {"github_issues": {"tasks": {"T": {"revision": "one"}}}}
        state = {"active": {"task_id": "T", "cycle_id": "cycle-1"}}
        with patch.object(github_issues, "fetch", return_value=original) as fetch:
            with github_issues.AssignmentMonitor(config, state, interval=.01) as monitor:
                self.assertTrue(github_issues.eligible(config, "T", state))
                fetch.return_value = {"dispatchable": False, "revision": "two"}
                self.assertTrue(monitor.cancelled.wait(2))
                self.assertTrue(monitor.cancelled_for("T", "cycle-1"))
                fetch.return_value = original
                state["active"] = {"task_id": "T", "cycle_id": "cycle-2"}
                monitor.reset()
                self.assertTrue(github_issues.eligible(config, "T", state))
                self.assertFalse(monitor.cancelled_for("T", "cycle-2"))
                self.assertFalse(monitor.cancelled.is_set())

    def test_migration_preserves_delivered_assertions(self):
        import hashlib
        original = json.loads((ROOT / "supervisor/tests/fixtures/legacy-plan.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            def compile_revision(name, plan):
                work = root / name
                compiled = work / "agency/compiled"
                compiled.mkdir(parents=True)
                path = work / "agency/plan.json"
                raw = json.dumps(plan).encode()
                path.write_bytes(raw)
                digest = hashlib.sha256(raw).hexdigest()
                for filename, content in approved_plan.render(plan, digest).items():
                    target = compiled / filename
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(content.encode())
                return work, path, compiled, digest
            old, path, compiled, digest = compile_revision("old", original)
            revision = dict(original, roadmap=original["roadmap"] + "\nRetain delivered behavior.")
            new, _, _, new_hash = compile_revision("new", revision)
            state = root / "state"
            state.mkdir()
            entry = dict(original["requirements"][0], origin="spec")
            (state / "requirements.json").write_text(json.dumps({"active": {entry["id"]: entry},
                "lifecycle": {entry["id"]: "delivered"}}), encoding="utf-8")
            profile = root / "profile.json"
            cfg = {"state_dir": str(state), "approved_plan": {"path": str(path),
                   "compiled": str(compiled), "sha256": digest}}
            profile.write_text(json.dumps(cfg), encoding="utf-8")
            with patch.object(migrate_plan.agency, "config_from", return_value=cfg), \
                 patch.object(migrate_plan.agency, "ownership", return_value=nullcontext()), \
                 patch.object(migrate_plan.agency, "read_state", return_value={}), \
                 patch.object(migrate_plan.project_runner, "validate"):
                migrate_plan.migrate(profile, new, new_hash)
            self.assertEqual(json.loads(profile.read_text())["approved_plan"]["sha256"], new_hash)
            self.assertEqual(json.loads((state / "requirements.json").read_text())["lifecycle"][entry["id"]], "delivered")
