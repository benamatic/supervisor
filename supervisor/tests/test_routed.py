import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from fixture import create_fixture
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import project_runner
import agency
import agent_settings
import routed
import staged_candidate
import governance as gov


class RoutedTests(unittest.TestCase):
    def test_accepted_probe_hint_requires_sealed_review(self):
        cycle = self.root / "runs" / "cycle-000001"
        evidence = cycle / "evidence"
        evidence.mkdir(parents=True)
        candidate = {"candidate_id": "c", "source_id": "s", "tree_id": "t"}
        request = {"requirement_id": "R", "argv": ["python.exe", "-c", "assert True"]}
        row = {"requirement_id": "R", "request": request, "passed": True,
               "plan": "plan", "worker_record": "worker"}
        files = {"local_verification": evidence / "local-verification.json",
                 "independent_qa": evidence / "qa-decision.json",
                 "qa_checkpoint": cycle / "qa-checkpoint.json"}
        reviewed = {"candidate": candidate, "passed": True, "evidence_sha256": "check",
                    "criteria": [{"id": "R", "status": "pass", "evidence": ["plan", "worker"]}]}
        for path, doc in ((files["local_verification"], {"candidate": candidate, "rows": [row]}),
                          (files["independent_qa"], reviewed),
                          (files["qa_checkpoint"], {"candidate": candidate, "configuration": "gate"}),
                          (evidence / "requirements-index.json", {"R": {"text": "same"}})):
            path.write_text(json.dumps(doc))
        validation = {name: {"path": str(path), "sha256": agency.sha_file(path)} for name, path in files.items()}
        validation["independent_qa"]["evidence_sha256"] = gov.digest({
            "check_evidence_sha256": "check", "qa_sha256": validation["independent_qa"]["sha256"]})
        state = {"decisions": [{"outcome": "accepted", "cycle_id": cycle.name,
                                "checkpoint": candidate, "validation": validation}]}
        with patch("local_observation.verify_row"):
            hints = routed.measured_request_hints(agency, state, self.root, cycle.parent / "cycle-000002",
                                                  {"R": {"text": "same"}})
            self.assertEqual(hints["R"]["request"], request)
            files["independent_qa"].write_text("changed")
            self.assertFalse(routed.measured_request_hints(agency, state, self.root, cycle.parent / "cycle-000002",
                                                          {"R": {"text": "same"}}))

    def test_measured_request_hints_require_sealed_matching_definitions(self):
        cycle = self.root / "runs" / "cycle-000001"
        evidence = cycle / "evidence"
        evidence.mkdir(parents=True)
        candidate = {"candidate_id": "c", "source_id": "s", "tree_id": "t"}
        checkpoint = cycle / "staged-candidate.json"
        checkpoint.write_text(json.dumps({"target": candidate}))
        summary = evidence / "local-verification.json"
        request = {"requirement_id": "R", "argv": ["python.exe", "-c", "assert True"]}
        summary.write_text(json.dumps({"candidate": candidate, "rows": [
            {"requirement_id": "R", "passed": True, "request": request}]}))
        (evidence / "requirements-index.json").write_text(json.dumps({"R": {"text": "same"}}))
        state = {"rejections": [{"cycle_id": cycle.name, "staged_candidate_sha256": agency.sha_file(checkpoint),
                                 "local_verification_sha256": agency.sha_file(summary)}]}
        required = {"R": {"text": "same"}}
        with patch("local_observation.verify_row"):
            hints = routed.measured_request_hints(agency, state, self.root, cycle.parent / "cycle-000002", required)
            self.assertEqual(hints["R"]["request"], request)
            self.assertFalse(routed.measured_request_hints(agency, state, self.root, cycle.parent / "cycle-000002",
                                                          {"R": {"text": "changed"}}))
            summary.write_text("changed")
            self.assertFalse(routed.measured_request_hints(agency, state, self.root, cycle.parent / "cycle-000002", required))

    def test_measured_failure_feedback_requires_sealed_evidence(self):
        cycle = self.root / "runs" / "old"
        evidence = cycle / "evidence"
        evidence.mkdir(parents=True)
        task = {"id": "S4", "scope": ["."]}
        candidate = {"candidate_id": "c", "source_id": "s", "tree_id": "t"}
        log = evidence / "failed.log"
        log.write_text("AssertionError: changed source accepted")
        checkpoint = cycle / "staged-candidate.json"
        checkpoint.write_text(json.dumps({"task_signature": agency.task_signature(task), "target": candidate}))
        summary = evidence / "local-verification.json"
        summary.write_text(json.dumps({"candidate": candidate, "rows": [
            {"requirement_id": "S4:engineering", "status": "assertion_mismatch", "passed": False,
             "request": {"argv": ["test"]}, "log": str(log), "log_sha256": agency.sha_file(log)}]}))
        state = {"rejections": [{"task_id": "S4", "baseline": "base", "cycle_id": "old",
                  "reason": "Independent local observation measured an application mismatch",
                  "staged_candidate_sha256": agency.sha_file(checkpoint),
                  "local_verification_sha256": agency.sha_file(summary)}]}
        result = routed.measured_failure_feedback(agency, self.root, state, task, {"tree_id": "base"})
        self.assertIn("changed source", result["failures"][0]["excerpt"])
        log.write_text("tampered")
        with self.assertRaisesRegex(agency.Rejected, "log changed"):
            routed.measured_failure_feedback(agency, self.root, state, task, {"tree_id": "base"})

    def test_evidence_seed_does_not_reuse_engineering_result(self):
        cycle = self.root / "runs" / "old"
        cycle.mkdir(parents=True)
        result = cycle / "integration.result.json"
        result.write_text(json.dumps({"binding": {"attempt_id": "old"}, "tests": ["check"]}))
        (cycle / "staged-candidate.json").write_text("{}")
        target = {"files": {}}
        saved = {"baseline": {}, "target": target, "result_sha256": agency.sha_file(result)}
        task = {"queue": "integration", "scope": ["."]}
        with patch.object(staged_candidate, "find", return_value=(cycle, saved)) as find, \
             patch.object(agency, "snapshot", return_value=target), \
             patch.object(agency, "stage_config", return_value={}), \
             patch.object(agency, "identity", return_value={}), \
             patch.object(routed, "reapply_inventory") as replay:
            self.assertIsNone(staged_candidate.restore(agency, {}, self.root, {}, {}, task,
                                                       self.root / "new" / "stage", "gate", seed=True))
        find.assert_called_once_with(agency, {}, self.root, {}, {}, task, "gate", seed=True)
        replay.assert_called_once()
        self.assertTrue((self.root / "new" / "staged-seed.json").is_file())
        self.assertFalse((self.root / "new" / "staged-reuse.json").exists())

    def test_revalidation_evidence_gap_requires_same_task_and_baseline(self):
        state = {"rejections": [{"task_id": "S1", "baseline": "tree",
                  "reason": "Independent QA evidence insufficient: missing catalog assertions"}]}
        self.assertIn("catalog", agency.revalidation_evidence_gap(state, "S1", "tree"))
        self.assertIsNone(agency.revalidation_evidence_gap(state, "S2", "tree"))
        self.assertIsNone(agency.revalidation_evidence_gap(state, "S1", "other"))
        state["rejections"].append({"task_id": "S1", "baseline": "tree",
                                    "reason": "Independent QA observation selection: invalid selector"})
        self.assertIn("selector", agency.revalidation_evidence_gap(state, "S1", "tree"))
        state["rejections"].append({"task_id": "S1", "baseline": "tree", "reason": "resource unavailable"})
        self.assertIsNone(agency.revalidation_evidence_gap(state, "S1", "tree"))

    def test_retained_linked_target_uses_parent_scope(self):
        cycle = self.root / "runs" / "old"
        cycle.mkdir(parents=True)
        result = cycle / "break-fix.result.json"
        result.write_text(json.dumps({"binding": {"attempt_id": "old"}, "tests": ["check"]}))
        target = {"files": {}}
        saved = {"baseline": {}, "target": target, "result_sha256": agency.sha_file(result)}
        task = {"queue": "break-fix", "scope": ["tests/test_recovery.py"],
                "lineage": {"parent_scope": ["."]}}
        with patch.object(staged_candidate, "find", return_value=(cycle, saved)), \
             patch.object(agency, "snapshot", return_value=target), \
             patch.object(agency, "stage_config", return_value={}), \
             patch.object(agency, "identity", return_value={}), \
             patch.object(routed, "reapply_inventory") as replay:
            staged_candidate.restore(agency, {}, self.root, {}, {}, task, self.root / "stage", "gate")
        self.assertEqual(replay.call_args.args[-1], ["."])

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="routed test ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.config = create_fixture(self.root)
        cfg = json.loads(self.config.read_text())
        check = self.root / "trusted.py"
        check.write_text("""import os
import sys
sys.path.insert(0, os.getcwd())
import calc
assert calc.add(7, 3) == 10
if os.environ['AGENCY_TASK_ID'] == 'T-MUL':
    assert calc.multiply(7, 3) == 21
print('verified')
""")
        cfg.update(workflow="routed", validation_commands=[[sys.executable, "-B", "-c", "pass"]],
                   test_commands=[[sys.executable, "-B", str(check)]])
        self.config.write_text(json.dumps(cfg))
        self.control = self.root / "control.json"
        self.control.write_text("{}")
        self.env = dict(os.environ, FAKE_CODEX_CONTROL=str(self.control))
        self.agency = Path(__file__).resolve().parents[1] / "agency.py"

    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-B", str(self.agency), "--config", str(self.config), *args],
                              env=self.env, capture_output=True, text=True, timeout=90)

    def state(self):
        return json.loads((self.root / "state/state.json").read_text())

    def enable_parallel(self, independent=False):
        cfg = json.loads(self.config.read_text())
        cfg["max_concurrent_engineers"] = 2
        self.config.write_text(json.dumps(cfg))
        tasks = json.loads((self.root / "tasks.json").read_text())
        tasks[0]["priority"] = 10
        tasks[1]["queue"] = "break-fix"
        if independent:
            (self.root / "source/other.py").write_text("def value(): return 1")
            tasks[1] = {"id": "T-OTHER", "queue": "break-fix", "summary": "Correct other value",
                        "scope": ["other.py"], "criteria": ["value returns 2"], "evidence": ["other.py"]}
            check = self.root / "trusted.py"
            # The independent proposal may be verified before T-ADD is promoted.
            # Check each task and every already accepted regression on this stage.
            source = check.read_text().replace(
                "assert calc.add(7, 3) == 10",
                "import json\nfrom pathlib import Path\n"
                "state = Path(__file__).parent / 'state/state.json'\n"
                "accepted = {d['task_id'] for d in json.loads(state.read_text())['decisions']} if state.exists() else set()\n"
                "task = os.environ['AGENCY_TASK_ID']\n"
                "if task == 'T-ADD' or 'T-ADD' in accepted:\n    assert calc.add(7, 3) == 10")
            check.write_text(source + "\nif task == 'T-OTHER' or 'T-OTHER' in accepted:\n"
                             "    from other import value\n    assert value() == 2\n")
        (self.root / "tasks.json").write_text(json.dumps(tasks))

    def test_independent_fixture_checks_current_and_accepted_tasks(self):
        self.enable_parallel(independent=True)
        source = self.root / "source"
        check = self.root / "trusted.py"
        def verify(task):
            return subprocess.run([sys.executable, "-B", str(check)], cwd=source,
                                  env=dict(self.env, AGENCY_TASK_ID=task), capture_output=True).returncode
        self.assertNotEqual(verify("T-OTHER"), 0)
        (source / "other.py").write_text("def value(): return 2")
        self.assertEqual(verify("T-OTHER"), 0)
        self.assertNotEqual(verify("T-ADD"), 0)
        (source / "calc.py").write_text("def add(a, b): return a + b")
        self.assertEqual(verify("T-ADD"), 0)

    def test_parallel_independent_assignments_and_serial_promotion(self):
        self.enable_parallel(independent=True)
        self.control.write_text(json.dumps({"sleep_phases": ["integration", "break-fix"], "sleep_seconds": 1}))
        result = self.run_cli("run", "--cycles", "2")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        state = self.state()
        self.assertCountEqual([d["task_id"] for d in state["decisions"]], ["T-ADD", "T-OTHER"])
        self.assertFalse(state["engineering_claims"])
        self.assertIn("return 2", (self.root / "source/other.py").read_text())
        events = gov.read_events(self.root / "state")
        started = [i for i, row in enumerate(events) if row["event"] == "phase_started" and
                   row["phase"] in ("integration", "break-fix")]
        finished = [i for i, row in enumerate(events) if row["event"] == "phase_finished" and
                    row["phase"] in ("integration", "break-fix")]
        self.assertEqual(len(started), 2)
        self.assertLess(max(started), min(finished))
        proofs = list((self.root / "state/runs").rglob("engineering-proposal.json"))
        self.assertEqual(len(proofs), 2)
        self.assertTrue(any(json.loads(path.read_text())["original_baseline"] !=
                            json.loads(path.read_text())["new_baseline"] for path in proofs))

    def test_overlapping_scopes_run_serially_on_latest_source(self):
        self.enable_parallel()
        result = self.run_cli("run", "--cycles", "3")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        state = self.state()
        self.assertEqual([d["task_id"] for d in state["decisions"]], ["T-ADD", "T-MUL"])
        self.assertFalse(state["rejections"])
        self.assertFalse(state["engineering_claims"])

    def test_parallel_dependencies_are_never_prefetched(self):
        self.enable_parallel(independent=True)
        tasks = json.loads((self.root / "tasks.json").read_text())
        tasks[1]["dependencies"] = ["T-ADD"]
        (self.root / "tasks.json").write_text(json.dumps(tasks))
        result = self.run_cli("run", "--cycles", "2")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([d["task_id"] for d in self.state()["decisions"]], ["T-ADD", "T-OTHER"])
        self.assertFalse(list((self.root / "state/runs").rglob("proposal.json")))

    def test_parallel_failures_consume_bounded_attempts(self):
        self.enable_parallel(independent=True)
        self.control.write_text(json.dumps({"repair_fail": True}))
        result = self.run_cli("run", "--cycles", "8")
        self.assertEqual(result.returncode, 0, result.stderr)
        state = self.state()
        self.assertFalse(state["decisions"])
        self.assertFalse(state["engineering_claims"])
        self.assertEqual(len(state["attempts"]["T-ADD"]), 3)
        self.assertEqual(len(state["attempts"]["T-OTHER"]), 3)
        self.assertIn("T-ADD", state["task_blocks"])
        self.assertIn("T-OTHER", state["task_blocks"])

    def wait_for_parallel_workers(self, proc):
        import time
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and proc.poll() is None:
            events = self.root / "state" / gov.DATABASE
            if events.exists():
                try:
                    rows = gov.read_events(events.parent)
                except json.JSONDecodeError:
                    continue
                if len([row for row in rows if row["event"] == "phase_started" and
                        row["phase"] in ("integration", "break-fix")]) == 2:
                    worker_events = list((self.root / "state/runs").rglob("integration.events.jsonl"))
                    worker_events += list((self.root / "state/runs").rglob("break-fix.events.jsonl"))
                    if len(worker_events) == 2 and all('"thread.started"' in path.read_text(encoding="utf-8") for path in worker_events):
                        return
            time.sleep(.05)
        self.fail("Both engineers did not start")

    def test_parallel_stop_and_resume(self):
        self.enable_parallel(independent=True)
        self.control.write_text(json.dumps({"sleep_phases": ["integration", "break-fix"], "sleep_seconds": 30}))
        proc = subprocess.Popen([sys.executable, "-B", str(self.agency), "--config", str(self.config),
                                 "run", "--cycles", "2"], env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            self.wait_for_parallel_workers(proc)
            self.assertNotEqual(self.run_cli("run", "--cycles", "1").returncode, 0)
            self.assertEqual(self.run_cli("stop").returncode, 0)
            proc.communicate(timeout=15)
            self.assertFalse(self.state()["engineering_claims"])
            self.assertFalse(self.state()["decisions"])
            self.control.write_text("{}")
            self.assertEqual(self.run_cli("resume", "--cycles", "2").returncode, 0)
            self.assertEqual(len(self.state()["decisions"]), 2)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()

    def test_parallel_crash_discards_claims_before_redispatch(self):
        self.enable_parallel(independent=True)
        self.control.write_text(json.dumps({"sleep_phases": ["integration", "break-fix"], "sleep_seconds": 30}))
        proc = subprocess.Popen([sys.executable, "-B", str(self.agency), "--config", str(self.config),
                                 "run", "--cycles", "2"], env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            self.wait_for_parallel_workers(proc)
            proc.kill()
            proc.communicate(timeout=15)
            self.assertEqual(len(self.state()["engineering_claims"]), 2)
            self.assertFalse(self.state()["decisions"])
            self.control.write_text("{}")
            result = self.run_cli("resume", "--cycles", "2")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(self.state()["decisions"]), 2)
            self.assertFalse(self.state()["engineering_claims"])
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()

    def test_large_requirement_set_uses_bounded_independent_qa_batches(self):
        tasks = json.loads((self.root / "tasks.json").read_text())
        tasks[0]["criteria"] = ["Criterion " + str(i) for i in range(110)]
        (self.root / "tasks.json").write_text(json.dumps(tasks[:1]))
        result = self.run_cli("run", "--cycles", "1")
        self.assertEqual(result.returncode, 0, result.stderr)
        state = self.state()
        self.assertEqual(len(state["decisions"]), 1)
        self.assertEqual(state["last_result"]["sprint_metrics"]["model_calls"], 4)
        ledger = json.loads((self.root / "state/requirements.json").read_text())
        self.assertEqual(len(ledger["lifecycle"]), 110)
        self.assertTrue(all(status == "delivered" for status in ledger["lifecycle"].values()))

    def test_serial_integration_and_break_fix(self):
        tasks = json.loads((self.root / "tasks.json").read_text())
        tasks[1]["queue"] = "break-fix"
        tasks[1]["dependencies"] = ["T-ADD"]
        (self.root / "tasks.json").write_text(json.dumps(tasks))
        p = self.run_cli("run", "--cycles", "2")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual([d["task_id"] for d in self.state()["decisions"]], ["T-ADD", "T-MUL"])
        ledger = json.loads((self.root / "state/requirements.json").read_text())
        self.assertTrue(all(v["status"] == "verified" for v in ledger["verification"].values()))
        self.assertEqual(self.run_cli("resume", "--cycles", "1").returncode, 0)

    def test_engineering_and_qa_use_separate_presets(self):
        trace = self.root / "model-trace.jsonl"
        self.env["FAKE_CODEX_TRACE"] = str(trace)
        agent_settings.save(self.config, {"default": agent_settings.DEFAULT,
            "areas": {"integration": {"model": "gpt-6-sol", "reasoning_effort": "high"},
                      "qa": {"model": "gpt-6.3-astra", "reasoning_effort": "xhigh"}}})
        result = self.run_cli("run", "--cycles", "1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        rows = [json.loads(line) for line in trace.read_text().splitlines()]
        for role, model, effort, sandbox in (
                ("integration", "gpt-6-sol", "high", "workspace-write"),
                ("routed_qa", "gpt-6.3-astra", "xhigh", "read-only")):
            row = next(row for row in rows if row["role"] == role)
            args = row["args"]
            self.assertEqual(args[args.index("--model") + 1], model)
            self.assertIn('model_reasoning_effort="' + effort + '"', args)
            self.assertEqual(args[args.index("--sandbox") + 1], sandbox)
            event = next(event for event in gov.read_events(self.root / "state")
                         if event.get("event") == "phase_started" and event.get("phase") == role)
            self.assertEqual(event["requested_model"], model)
            self.assertEqual(event["reasoning_effort"], effort)

    def test_linked_repair_and_false_evidence(self):
        self.control.write_text(json.dumps({"routed_fail": True}))
        p = self.run_cli("run", "--cycles", "1")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(len(self.state()["routed_tasks"]), 1)
        self.assertIn("a - b", (self.root / "source/calc.py").read_text())
        self.control.write_text(json.dumps({"false_evidence": True}))
        p = self.run_cli("resume", "--cycles", "1")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertFalse(self.state()["decisions"])
        self.control.write_text("{}")
        p = self.run_cli("resume", "--cycles", "1")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(len(self.state()["decisions"]), 2)
        self.assertIn("a + b", (self.root / "source/calc.py").read_text())

    def test_linked_repair_reapplies_unrelated_baseline_change(self):
        self.control.write_text(json.dumps({"routed_fail": True}))
        self.assertEqual(self.run_cli("run", "--cycles", "1").returncode, 0)
        test = self.root / "source/test_calc.py"
        test.write_text(test.read_text() + "\n# unrelated external revision\n")
        self.assertEqual(self.run_cli("reconcile", "--acknowledge").returncode, 0)
        self.control.write_text("{}")
        result = self.run_cli("resume", "--cycles", "1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.state()["decisions"]), 2)
        self.assertIn("unrelated external revision", test.read_text())
        self.assertEqual(len(list((self.root / "state/runs").rglob("reapplied-lineage.json"))), 1)

    def test_linked_repair_conflict_blocks_without_promotion(self):
        self.control.write_text(json.dumps({"routed_fail": True}))
        self.assertEqual(self.run_cli("run", "--cycles", "1").returncode, 0)
        calc = self.root / "source/calc.py"
        changed = calc.read_text() + "\n# conflicting external revision\n"
        calc.write_text(changed)
        self.assertEqual(self.run_cli("reconcile", "--acknowledge").returncode, 0)
        self.control.write_text("{}")
        result = self.run_cli("resume", "--cycles", "1")
        self.assertEqual(result.returncode, 0, result.stderr)
        state = self.state()
        repair = next(iter(state["routed_tasks"]))
        self.assertIn("conflicts", state["task_blocks"][repair]["reason"])
        self.assertFalse(state["decisions"])
        self.assertEqual(calc.read_text(), changed)

    def test_planned_requirement_and_source_revalidation(self):
        spec = self.root / "requirements-spec.json"
        spec.write_text(json.dumps({"requirements": [
            {"id": "A", "text": "Addition", "version": "1"},
            {"id": "B", "text": "Future multiply", "version": "1"}]}))
        cfg = {"requirements_file": str(spec)}
        identity = {"source_id": "one", "tree_id": "one", "candidate_id": "one"}
        ledger, ids = routed.requirements(cfg, self.root,
            {"id": "one", "criteria": ["Addition"], "requirement_ids": ["A"]}, current=identity)
        self.assertEqual(set(routed.applicable(ledger, ids)), {"A"})
        routed.record_verification(self.root, ledger, identity, "proof", True, ids)
        ledger, _ = routed.requirements(cfg, self.root, current=identity)
        self.assertEqual(ledger["lifecycle"], {"A": "delivered", "B": "planned"})
        ledger, _ = routed.requirements(cfg, self.root, current={"source_id": "two"})
        self.assertEqual(ledger["lifecycle"]["A"], "regressed")
        self.assertEqual(set(routed.applicable(ledger, [])), {"A"})

    def test_gate_change_invalidates_delivered_requirement(self):
        cfg = {"mode": "fixture", "test_commands": [["python", "old"]]}
        identity = {"source_id": "same", "tree_id": "same", "candidate_id": "same"}
        task = {"id": "T", "criteria": ["Behavior"]}
        ledger, ids = routed.requirements(cfg, self.root, task, current=identity)
        routed.record_verification(self.root, ledger, identity, "proof", True, ids, routed.gate_identity(cfg))
        cfg["test_commands"] = [["python", "new"]]
        ledger, _ = routed.requirements(cfg, self.root, current=identity, persist=False)
        self.assertEqual(ledger["lifecycle"]["T:C1"], "regressed")
        stored = json.loads((self.root / "requirements.json").read_text())
        self.assertEqual(stored["lifecycle"]["T:C1"], "delivered")

    def test_task_requirements_cancel_revise_and_reintroduce(self):
        task = {"id": "T", "criteria": ["Original", "Future"]}
        ledger, _ = routed.requirements({}, self.root, planned_tasks=[task])
        ledger, _ = routed.requirements({}, self.root, planned_tasks=[])
        self.assertEqual(ledger["lifecycle"], {"T:C1": "superseded", "T:C2": "superseded"})
        revised = dict(task, criteria=["Revised"])
        ledger, _ = routed.requirements({}, self.root, planned_tasks=[revised])
        self.assertEqual(ledger["active"]["T:C1"]["version"], "2")
        self.assertEqual(len(ledger["history"]["T:C1"]), 2)
        self.assertEqual(ledger["lifecycle"]["T:C1"], "planned")
        ledger, ids = routed.requirements({}, self.root, revised)
        identity = {"source_id": "one", "tree_id": "one", "candidate_id": "one"}
        routed.record_verification(self.root, ledger, identity, "proof", True, ids)
        ledger, _ = routed.requirements({}, self.root, planned_tasks=[])
        self.assertEqual(ledger["lifecycle"]["T:C1"], "delivered")
        self.assertTrue(routed.lifecycle_summary(ledger)["verified_current"])
        ledger, _ = routed.requirements({}, self.root, planned_tasks=[dict(task, criteria=["New revision"])])
        self.assertEqual(ledger["lifecycle"]["T:C1"], "regressed")
        self.assertEqual(ledger["verification"]["T:C1"]["status"], "open")

    def test_cancel_future_task_and_revise_accepted_task_in_normal_run(self):
        self.assertEqual(self.run_cli("run", "--cycles", "1").returncode, 0)
        tasks_file = self.root / "tasks.json"
        tasks = json.loads(tasks_file.read_text())
        tasks[0]["criteria"] = ["Addition still returns 10"]
        tasks_file.write_text(json.dumps(tasks[:1]))
        result = self.run_cli("resume", "--cycles", "2")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        ledger = json.loads((self.root / "state/requirements.json").read_text())
        self.assertEqual(ledger["lifecycle"], {"T-ADD:C1": "delivered", "T-MUL:C1": "superseded"})
        self.assertEqual(self.state()["status"], "completed")
        self.assertEqual(len(self.state()["decisions"]), 2)

    def test_queue_fairness_under_continuous_priority_work(self):
        state = {}
        counts = {"integration": 0, "break-fix": 0}
        for index in range(16):
            tasks = [{"id": f"high-{index}", "queue": "break-fix", "priority": 100},
                     {"id": f"low-{index}", "queue": "integration", "priority": 0}]
            routed.fair_order(state, tasks)
            routed.record_dispatch(state, tasks[0])
            counts[tasks[0]["queue"]] += 1
        self.assertEqual(counts, {"integration": 4, "break-fix": 12})

    def test_revised_task_retries_preserve_previous_revision_budget(self):
        state = {"attempts": {}, "task_blocks": {}}
        routed.synchronize_task_revisions(state, {"T": "original"})
        state["attempts"]["T"] = [{"outcome": "failed"}] * 3
        state["task_blocks"]["T"] = {"reason": "exhausted", "permanent": True}
        routed.synchronize_task_revisions(state, {"T": "revised"})
        self.assertNotIn("T", state["attempts"])
        self.assertNotIn("T", state["task_blocks"])
        routed.synchronize_task_revisions(state, {"T": "original"})
        self.assertEqual(len(state["attempts"]["T"]), 3)
        self.assertTrue(state["task_blocks"]["T"]["permanent"])

    def test_canonical_discovery_reproduces_on_separate_baseline(self):
        self.control.write_text(json.dumps({"canonical_fail": True}))
        check = self.root / "trusted.py"
        check.write_text("assert False, 'existing defect'\n")
        result = self.run_cli("run", "--cycles", "1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        state = self.state()
        self.assertFalse(state["decisions"])
        repair, = state["routed_tasks"].values()
        self.assertEqual(repair["origin"]["canonical"], state["checkpoint"])
        reproduction, = (self.root / "state/runs").rglob("reproduction.json")
        self.assertIn("return a - b", (reproduction.parent / "stage/calc.py").read_text())
        self.assertTrue(all(Path(path).parent == reproduction.parent / "evidence" for path in repair["evidence"]))

    def test_canonical_discovery_rejects_candidate_only_failure(self):
        self.control.write_text(json.dumps({"canonical_fail": True}))
        check = self.root / "trusted.py"
        check.write_text("import os, sys\nsys.path.insert(0, os.getcwd())\nimport calc\nassert calc.add(7, 3) == 4\n")
        result = self.run_cli("run", "--cycles", "1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(self.state().get("routed_tasks"))
        self.assertFalse(self.state()["decisions"])

    def test_protected_check_selection(self):
        cfg = {"protected_suite": {"checks": [
            {"requirement_ids": ["A"]}, {"requirement_ids": ["B"]}, {}]}}
        self.assertEqual(project_runner.selected_checks(cfg, ["A"]),
                         [cfg["protected_suite"]["checks"][0], {}])

    def test_canonical_admission_requires_exact_failed_baseline_evidence(self):
        cfg = json.loads(self.config.read_text())
        base = agency.snapshot(cfg)
        root = self.root / "state"
        cycle = root / "runs/cycle-test"
        (cycle / "evidence").mkdir(parents=True)
        task = {"id": "T", "scope": ["calc.py"], "criteria": ["Arithmetic"]}
        finding = {"summary": "Defect", "scope": ["calc.py"], "criteria": ["Repair arithmetic"],
                   "evidence": ["unverified string"]}
        state = {"routed_tasks": {}}
        with self.assertRaises(ValueError):
            routed.admit_canonical(agency, root, state, task, finding, base)
        agency.write_json(cycle / "base.json", agency.identity(base))
        agency.write_json(cycle / "target.json", agency.identity(base))
        report = cycle / "evidence/test_commands.json"
        agency.write_json(report, {**agency.identity(base), "task_id": "T", "results": [{"exit_code": 1, "argv": ["python", "-m", "unittest"]}]})
        finding["evidence"] = [str(report)]
        rid = routed.admit_canonical(agency, root, state, task, finding, base, cycle)
        self.assertEqual(state["routed_tasks"][rid]["origin"]["canonical"], agency.identity(base))
        self.assertEqual(rid, routed.admit_canonical(agency, root, state, task, finding, base, cycle))

    def test_orphan_worker_record_blocks_dispatch_without_active_attempt(self):
        state_root = self.root / "state"
        boundary = state_root / "runs/cycle-000001-orphan/evidence/worker-boundaries"
        boundary.mkdir(parents=True)
        (boundary / "worker.json").write_text(json.dumps({"state": "active"}))
        result = self.run_cli("run", "--cycles", "1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Reconciliation required", result.stderr)
        self.assertTrue(self.state()["reconciliation_required"])
        self.assertFalse(self.state()["decisions"])

    def test_blocked_repair_releases_parent(self):
        tasks = [{"id": "parent"}]
        repair = {"id": "repair", "queue": "break-fix", "lineage": {"parent_task": "parent"}}
        state = {"decisions": [], "routed_tasks": {"repair": repair},
                 "task_blocks": {"repair": {"reason": "exhausted", "permanent": True}}}
        self.assertIn("parent", [task["id"] for task in routed.offered({}, state, tasks)])

    def test_explicit_protected_unittest_driver(self):
        suite = self.root / "suite"
        suite.mkdir()
        candidate = self.root / "candidate"
        candidate.mkdir()
        (candidate / "calc.py").write_text("def add(a, b): return a + b")
        (candidate / "unittest.py").write_text("raise RuntimeError('shadowed')")
        protected = suite / "test_protected.py"
        identities = ["test_protected.py::Acceptance::test_behavior"]
        rule = {"expected_tests": identities}
        log = self.root / "protected.log"
        for code, succeeds in [
                ("self.assertEqual(add(7, 3), 10)", True),
                ("self.assertEqual(add(7, 3), 100)", False),
                ("self.skipTest('disabled')", False),
                ("print('Ran 1 tests'); raise SystemExit(0)", False)]:
            protected.write_text("import unittest\nfrom calc import add\nclass Acceptance(unittest.TestCase):\n"
                                 "    def test_behavior(self): " + code + "\n")
            result = subprocess.run([sys.executable, "-I", "-B", "-c", project_runner.UNITTEST_DRIVER,
                                     str(suite), json.dumps(identities)], cwd=candidate, capture_output=True)
            log.write_bytes(result.stdout + result.stderr)
            if succeeds:
                self.assertEqual(result.returncode, 0)
                self.assertEqual(project_runner.protected_result(log, rule), 1)
            else:
                with self.assertRaises(ValueError):
                    project_runner.protected_result(log, rule)

    def test_workspace_exact_inventory_and_count(self):
        stage = self.root / "stage"
        stage.mkdir()
        (stage / "a").write_text("a")
        files = {"a": project_runner.sha(stage / "a")}
        work = self.root / "work"
        project_runner.prepare_work(stage, work, files)
        (work / "extra").write_text("injected")
        with self.assertRaises(ValueError):
            project_runner.check_files(stage, work, files)
        with self.assertRaises(FileExistsError):
            project_runner.prepare_work(stage, work, files)
        log = self.root / "log"
        for text in ("no tests", "Ran 0 tests", "Ran 2 tests\nRan 3 tests"):
            log.write_text(text)
            with self.assertRaises(ValueError):
                project_runner.test_count(log, r"Ran (\d+) tests", 1)
        log.write_text("Ran 2 tests")
        self.assertEqual(project_runner.test_count(log, r"Ran (\d+) tests", 1), 2)

    def test_scope_violation_and_bounded_retry(self):
        self.control.write_text(json.dumps({"scope_violation": "integration"}))
        p = self.run_cli("run", "--cycles", "1")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertFalse(self.state()["decisions"])
        self.assertFalse((self.root / "source/outside.txt").exists())
        # Use a fresh state after the deliberately blocked scope violation.
        cfg = json.loads(self.config.read_text())
        cfg["state_dir"] = str(self.root / "retry-state")
        self.config.write_text(json.dumps(cfg))
        self.control.write_text(json.dumps({"repair_fail": True}))
        p = self.run_cli("run", "--cycles", "4")
        self.assertEqual(p.returncode, 0, p.stderr)
        state = json.loads((self.root / "retry-state/state.json").read_text())
        self.assertEqual(len(state["attempts"]["T-ADD"]), 3)
        self.assertIn("T-ADD", state["task_blocks"])

    def test_stop_and_resume(self):
        self.control.write_text(json.dumps({"sleep_phase": "integration", "sleep_seconds": 30}))
        proc = subprocess.Popen([sys.executable, "-B", str(self.agency), "--config", str(self.config),
                                 "run", "--cycles", "1"], env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            import time
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                state_file = self.root / "state/state.json"
                if state_file.exists() and (json.loads(state_file.read_text()).get("active") or {}).get("phase") == "integration":
                    break
                time.sleep(.05)
            else:
                self.fail("Engineer did not start")
            stopped = self.run_cli("stop")
            self.assertEqual(stopped.returncode, 0, stopped.stderr)
            proc.communicate(timeout=15)
            self.assertFalse(self.state()["decisions"])
            self.control.write_text("{}")
            resumed = self.run_cli("resume", "--cycles", "1")
            self.assertEqual(resumed.returncode, 0, resumed.stderr)
            self.assertEqual(len(self.state()["decisions"]), 1)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()

    def test_correction_coverage_requires_requested_ids(self):
        def response(ids, digest="hash"):
            return {"evidence_sha256": digest, "criteria": [{"id": x} for x in ids]}
        batch, wanted = ["a", "b"], ["b"]
        self.assertTrue(routed.correction_coverage_matches(response(["b"]), "hash", batch, wanted))
        self.assertTrue(routed.correction_coverage_matches(response(batch), "hash", batch, wanted))
        for ids, digest in ((["a"], "hash"), (["b", "b"], "hash"), (["b", "c"], "hash"), (["b"], "other")):
            self.assertFalse(routed.correction_coverage_matches(response(ids, digest), "hash", batch, wanted))

    def test_routing_dependency_and_stale_lineage(self):
        tasks = [{"id": "a", "queue": "integration"}, {"id": "b", "dependencies": ["a"]}]
        self.assertEqual([t["id"] for t in routed.offered({}, {"decisions": []}, tasks)], ["a"])
        class A:
            class Rejected(Exception):
                def __init__(self, *args, **kwargs): pass
            @staticmethod
            def identity(x): return x
        with self.assertRaises(A.Rejected):
            routed.restore_lineage(A, {}, self.root, self.root, {"id": "new"}, {"lineage": {"base": {"id": "old"}}})


if __name__ == "__main__":
    unittest.main()
