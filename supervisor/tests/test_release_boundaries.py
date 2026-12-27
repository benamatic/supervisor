import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency
import qa_oversight
import qa_coverage
import routed
import staged_candidate
import local_observation
import isolated_worker


class ReleaseBoundaries(unittest.TestCase):
    def test_revalidation_does_not_preempt_equal_priority_engineering(self):
        state = {"queue_dispatch": {"queue": "break-fix", "count": 3}}
        tasks = [{"id": "fix", "queue": "break-fix"},
                 {"id": "recheck", "queue": "integration", "_agency_verify_existing": True}]
        agency.order_candidate_tasks(state, tasks)
        self.assertEqual([t["id"] for t in tasks], ["fix", "recheck"])
        tasks[1]["priority"] = 1
        agency.order_candidate_tasks(state, tasks)
        self.assertEqual(tasks[0]["id"], "recheck")

    def test_engineering_dependencies_require_unchanged_unblocked_acceptance(self):
        latest = {("S1", "same"): "cycle", ("S2", "old"): "cycle", ("S3", "same"): "cycle",
                  ("S4", "same"): "cycle"}
        result = agency.engineering_dependency_ids(
            {"accepted"}, latest, {"S1": "same", "S2": "new", "S3": "same", "S4": "same"},
            {"S1", "S2", "S3", "S4"}, {"S3"}, {"S4"})
        self.assertEqual(result, {"accepted", "S1"})

    def test_reconcile_probe_requires_exact_trusted_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            cycle = Path(tmp)
            root = cycle / "evidence" / "local-observation-0.pytest-probe"
            root.mkdir(parents=True)
            probe = root / ("_supervisor_pytest_" + "a" * 32 + ".py")
            probe.write_bytes(Path(isolated_worker.__file__).with_name("pytest_case_probe.py").read_bytes())
            scratch = cycle / "evidence" / "project-worker-local-observation-0"
            plan = {"observation": True, "commands": {"local-observation-0": ["python.exe", "-m", "pytest", "test_x.py"]}}
            self.assertEqual(isolated_worker.approved_pytest_probe(scratch, cycle, plan), root)
            self.assertIsNone(isolated_worker.approved_pytest_probe(scratch, cycle, dict(plan, observation=False)))
            probe.write_text("untrusted")
            with self.assertRaisesRegex(ValueError, "content differs"):
                isolated_worker.approved_pytest_probe(scratch, cycle, plan)
            probe.write_text("untrusted")
            (root / "extra.py").write_text("extra")
            with self.assertRaisesRegex(ValueError, "contents"):
                isolated_worker.approved_pytest_probe(scratch, cycle, plan)

    def test_sealed_project_index_reuses_only_unchanged_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cycle = root / "runs" / "cycle"
            (cycle / "evidence").mkdir(parents=True)
            evidence = cycle / "evidence" / "result.json"
            evidence.write_text("original")
            plan = root / "plan.json"
            plan.write_text('{"adoption":{"version":3}}')
            cfg = {"mode": "project", "approved_plan": {"path": str(plan), "sha256": agency.sha_file(plan)}}
            state = {"decisions": [{"outcome": "accepted", "checkpoint": "candidate", "cycle_id": "cycle",
                                    "validation": {"test_commands": {}}}]}
            index = {"requirements": {}, "readable_evidence": {}}
            with patch.object(qa_coverage, "_build", return_value=index) as build:
                qa_coverage.build(agency, cfg, root, state, {}, "candidate", "gate", publish=True)
                qa_coverage.build(agency, cfg, root, state, {}, "candidate", "gate")
                self.assertEqual(build.call_count, 1)
                evidence.write_text("changed")
                qa_coverage.build(agency, cfg, root, state, {}, "candidate", "gate")
                self.assertEqual(build.call_count, 2)

    def test_deferred_final_coverage_uses_approved_prerequisites(self):
        import governance as gov
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cycle = root / "runs/cycle-000001-12345678"
            evidence = cycle / "evidence"
            evidence.mkdir(parents=True)
            checkpoint = {"source_id": "a" * 64, "tree_id": "b" * 64}
            definition = {"id": "R", "text": "External evidence is required", "version": "1"}
            definitions = {"R": definition}

            def write(path, value):
                agency.write_json(path, value)
                return {"path": str(path), "sha256": agency.sha_file(path)}

            approved = root / "approved-plan.json"
            execution = {"candidate": checkpoint, "configuration_sha256": "configuration"}
            write(evidence / "project-qa-plan.json", execution)
            write(cycle / "target.json", checkpoint)
            write(cycle / "task-contract.json", {"queue": "integration"})
            write(cycle / "promotion.json", {"target": checkpoint, "status": "committed"})
            worker = write(evidence / "test_commands-0.worker.json", {
                "candidate": checkpoint, "exit_code": 0, "worker_released": True})
            row = {"worker_record": worker["path"], "worker_record_sha256": worker["sha256"], "exit_code": 0}
            checks = {name: write(evidence / (name + ".json"), dict(checkpoint, results=rows))
                      for name, rows in (("validation_commands", []), ("test_commands", [row]))}
            digest = gov.digest({"candidate": checkpoint, "contract": "contract", "requirements": definitions,
                                 "checks": checks, "baseline_observation": None, "suite": None, "runtime": None})
            receipt = write(evidence / "engineering-verification.json", {
                "candidate": checkpoint, "passed": True, "contract_hash": "contract", "evidence_sha256": digest})
            verification = gov.digest({"check_evidence_sha256": digest, "qa_sha256": receipt["sha256"]})
            receipt["evidence_sha256"] = verification
            state = {"decisions": [{"outcome": "accepted", "checkpoint": checkpoint, "cycle_id": cycle.name,
                                    "validation": dict(checks, engineering_verification=receipt)}]}
            ledger = {"active": definitions, "lifecycle": {"R": "delivered"}, "verification": {
                "R": {"status": "verified", "definition": gov.digest(definition), "candidate": checkpoint,
                      "gate_sha256": "gate", "evidence_sha256": verification}}}
            cfg = {"mode": "project", "test_commands": [["test"]], "protected_suite": {"checks": []}}
            with patch("codex_access.project_check_evidence"):
                cfg["approved_plan"] = write(approved, {"adoption": {"version": 3}, "checks": {"R": {}}})
                qa_coverage.build(agency, cfg, root, state, ledger, checkpoint, "gate")
                cfg["approved_plan"] = write(approved, {"adoption": {"version": 3},
                    "checks": {"R": {"blocked": "Owned fixture pending"}},
                    "acceptance_prerequisites": {"R": {"kind": "external", "reason": "Owned fixture pending"}}})
                with self.assertRaisesRegex(ValueError, "Acceptance prerequisites remain: R: Owned fixture pending"):
                    qa_coverage.build(agency, cfg, root, state, ledger, checkpoint, "gate")
                cfg["approved_plan"] = write(approved, {"adoption": {"version": 3}, "checks": {"R": {"deferred": True}}})
                with self.assertRaisesRegex(ValueError, "Missing required verification proof: R"):
                    qa_coverage.build(agency, cfg, root, state, ledger, checkpoint, "gate")

    def test_observation_python_flags_keep_candidate_binding(self):
        self.assertTrue(local_observation.matches("5\r\n", {"operator": "equal", "expected": "5\n"}))
        self.assertFalse(local_observation.matches("4\n", {"operator": "equal", "expected": "5\n"}))
        report = "test_ok (test_limits.ClampTests.test_ok) ... ok\n\nRan 1 test in 0.001s\n\nOK"
        request = {"argv": ["python.exe", "-m", "unittest", "-v", "test_limits.ClampTests"],
                   "exit_code": 0, "operator": "contains", "expected": "test_ok"}
        self.assertTrue(local_observation.measurement_matches(report, request, 0))
        self.assertFalse(local_observation.measurement_matches(report.replace("test_limits", "other"), request, 0))
        request = {"cwd": ".", "argv": ["python.exe", "-B", "limits.py", "6", "1", "5"]}
        local_observation.validate_entrypoint(request, {"limits.py": "hash"})
        with self.assertRaises(ValueError):
            local_observation.validate_entrypoint(request, {"other.py": "hash"})
        with self.assertRaises(ValueError):
            local_observation.validate_entrypoint(
                {"cwd": ".", "argv": ["python.exe", "-c", "import limits; print('ok')"]},
                {"limits.py": "hash"})
        local_observation.validate_entrypoint(
            {"cwd": ".", "argv": ["python.exe", "-c", "import limits; print(limits.clamp(3, 1, 5))"]},
            {"limits.py": "hash"})
        local_observation.validate_entrypoint(
            {"cwd": ".", "argv": ["python.exe", "-m", "unittest", "-v", "test_limits.ClampTests"]},
            {"test_limits.py": "hash"})

    def test_unittest_literal_discovery_binds_candidate_inventory(self):
        files = {"tests/test_preflight.py": "hash", "tests/test_repository.py": "hash"}
        def request(code):
            return {"cwd": ".", "argv": ["python.exe", "-B", "-c", code]}
        discover = "import unittest; s=unittest.defaultTestLoader.discover('tests', pattern='test_preflight.py'); unittest.TextTestRunner().run(s)"
        named = "import unittest; unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromName('test_repository.Cases.test_ok'))"
        local_observation.validate_entrypoint(request(discover), files)
        local_observation.validate_entrypoint(request(named), files)
        for code in (discover.replace("test_preflight.py", "test_missing.py"),
                     named.replace("test_repository", "test_missing"),
                     "import unittest; print('tests/test_preflight.py')",
                     "import unittest; unittest.defaultTestLoader.discover('tests', pattern='test_preflight.py')",
                     "import unittest; unittest.defaultTestLoader.loadTestsFromName('test_repository.Cases.test_ok')",
                     "import unittest; unittest.TextTestRunner().run(unittest.defaultTestLoader.discover('../tests'))",
                     "import unittest; s=unittest.defaultTestLoader.discover('tests'); s=[]; unittest.TextTestRunner().run(s)"):
            with self.assertRaises(ValueError):
                local_observation.validate_entrypoint(request(code), files)

    def test_verification_index_revalidates_seal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.txt"
            source.write_text("observed")
            index = {"checkpoint": "candidate", "gate": "gate", "engineering_record": {"path": str(source)},
                     "requirements": {}}
            decision = {"cycle_id": "cycle", "validation": {"proof": "bound"}}
            qa_coverage.indexed_readable_evidence(root, index, decision, publish=True)
            seal = next((root / "verification-index").glob("*.json"))
            record = json.loads(seal.read_text())
            record["payload"]["readable_evidence"] = {}
            seal.write_text(json.dumps(record))
            with self.assertRaisesRegex(ValueError, "integrity"):
                qa_coverage.indexed_readable_evidence(root, index, decision)

    def test_engineering_binding_validates_full_native_approval(self):
        import approved_plan
        import project_runner
        cfg = {"mode": "project", "approved_plan": {"path": "reviewed-plan"},
               "native_qa": {"guest_acceptance": {"R": "windows"}}}
        with patch.object(approved_plan, "verify_profile") as verify, \
                patch.object(project_runner, "check_configuration", return_value="local-gate"):
            binding = staged_candidate.engineering_binding(cfg)
        verify.assert_called_once_with(cfg)
        self.assertEqual(binding, {"local_gate": "local-gate", "native": cfg["native_qa"]})

    def test_binding_and_conflicting_stage(self):
        old = {"local_gate": "local", "native": None}
        new = {"local_gate": "local", "native": {"project": "p", "checks": [],
               "builds": {"windows": "recipe"}, "guest_acceptance": {"R": "windows"}}}
        self.assertTrue(staged_candidate.compatible(old, new))
        self.assertFalse(staged_candidate.compatible(new, dict(new, local_gate="changed")))
        changed = dict(new, native=dict(new["native"], builds={"windows": "changed"}))
        self.assertFalse(staged_candidate.compatible(new, changed))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cycle = root / "runs" / "cycle"
            cycle.mkdir(parents=True)
            (cycle / "staged-candidate.json").write_text(json.dumps({
                "version": 2, "task_signature": agency.task_signature({"id": "T"}),
                "gate": "old", "engineering_binding": old,
                "baseline": {"files": {"x": "a"}}, "target": {"files": {"x": "b"}}}))
            state = {"rejections": [{"task_id": "T", "cycle_id": "cycle", "classification": "staged"}]}
            with patch.object(staged_candidate, "engineering_binding", return_value=new):
                self.assertIsNotNone(staged_candidate.find(agency, {}, root, state,
                                     {"files": {"x": "a"}}, {"id": "T"}, "new"))
                self.assertIsNone(staged_candidate.find(agency, {}, root, state,
                                  {"files": {"x": "conflict"}}, {"id": "T"}, "new"))

    def test_release_baseline_requires_current_passing_floor(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            log = root / "log"
            log.write_text("failure")
            (root / "unittest-baseline.json").write_text(json.dumps({
                "checkpoint": "candidate", "gate": "gate", "observations": [
                    {"log": str(log), "sha256": agency.sha_file(log), "failed": ["test"]}]}))
            with patch.object(routed, "gate_identity", return_value="gate"):
                ready, reason = qa_oversight.release_check(agency, {"observe_unittest_baseline": True},
                                                           root, {"checkpoint": "candidate"})
            self.assertFalse(ready)
            self.assertIn("passing observation", reason)
