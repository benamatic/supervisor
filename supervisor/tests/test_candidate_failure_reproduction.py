import hashlib
import json
import shutil
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency
import failure_reproduction as failure
import failure_probe
import behavior_redesign
import routed


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class CandidateFailureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.cycle = self.root / "runs/cycle-000001"
        self.project = self.root / "scratch/project"
        self.name = "snapshot_core/media_stage.py"
        self.scope = [self.name]
        self.candidate = {"candidate_id": "candidate", "source_id": "source", "tree_id": "tree"}
        self.required = {"S5": {"id": "S5", "text": "Stage authenticated media"}}
        self.task = {"id": "S5", "scope": self.scope, "requirement_ids": ["S5"]}
        self.cfg = {"mode": "project", "execution_worker": {"root": str(Path(sys.executable).parent)}}
        source = "def stage_container():\n    return Path('unused')\n"
        for base in (self.cycle / "stage", self.project):
            package = base / "snapshot_core"
            package.mkdir(parents=True)
            (package / "__init__.py").write_text("", encoding="utf-8")
            (base / self.name).write_text(source, encoding="utf-8")
        self.files = {self.name: sha(self.cycle / "stage" / self.name)}
        self.request = {"requirement_id": "S5", "argv": [sys.executable, "-B", "-c",
            "from snapshot_core.media_stage import stage_container; stage_container(); print('verified')"],
            "cwd": ".", "exit_code": 0, "operator": "contains", "expected": "verified",
            "rationale": "Exercise actual media staging with a valid input.", "fresh_execution": True,
            "failure_reproduction": True}

    def run_probe(self, cycle=None, candidate=None, files=None):
        cycle = cycle or self.cycle
        candidate = candidate or self.candidate
        files = files or self.files
        evidence = cycle / "evidence"
        evidence.mkdir(parents=True, exist_ok=True)
        plan = evidence / "local-observation-80-plan.json"
        write(plan, {"candidate": candidate, "files": files, "observation": self.request,
                     "configuration_sha256": "gate"})
        failure_probe.validate_program(self.request["argv"], files)
        with tempfile.TemporaryDirectory(dir=self.root) as scratch:
            env = dict(os.environ, SUPERVISOR_WORKER_SCRATCH=scratch)
            process = subprocess.run([sys.executable, "-I", "-B", failure_probe.__file__, self.request["argv"][-1]],
                cwd=self.project, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
            sealed = failure_probe.seal_report(Path(scratch), self.project, files, candidate,
                                               sha(plan), self.request["argv"])
        report = evidence / "local-observation-80.failure-probe.json"
        write(report, sealed)
        log = evidence / "local-observation-80.worker.log"
        log.write_bytes(process.stdout)
        worker = evidence / "local-observation-80.worker.json"
        write(worker, {"worker_released": True, "candidate": candidate, "command": self.request["argv"],
            "plan_sha256": sha(plan), "log": str(log), "log_sha256": sha(log), "exit_code": process.returncode,
            "failure_probe_report": {"path": str(report), "sha256": sha(report)}})
        return {"requirement_id": "S5", "request": self.request, "passed": process.returncode == 0,
                "status": "passed" if process.returncode == 0 else "assertion_mismatch",
                "exit_code": process.returncode, "plan": str(plan), "plan_sha256": sha(plan),
                "worker_record": str(worker), "worker_record_sha256": sha(worker),
                "log": str(log), "log_sha256": sha(log)}

    def test_real_candidate_traceback_and_negative_controls(self):
        row = self.run_probe()
        args = (agency, row, self.cycle, self.candidate, self.files, self.required, "gate")
        self.assertEqual(failure.verify_probe(*args, self.scope), self.name)
        with self.assertRaises(ValueError):
            failure.verify_probe(*args, ["other.py"])
        with self.assertRaises(ValueError):
            failure.verify_probe(agency, dict(row, log_sha256="bad"), *args[2:], self.scope)
        with self.assertRaises(ValueError):
            failure.verify_probe(agency, dict(row, shared_observation={}), *args[2:], self.scope)
        worker = Path(row["worker_record"])
        self.assertTrue(behavior_redesign.worker_behavior(agency, worker, sha(worker)))
        report = Path(json.loads(worker.read_text())["failure_probe_report"]["path"])
        report.write_text("changed", encoding="utf-8")
        with self.assertRaises(ValueError):
            failure.verify_probe(*args, self.scope)
        self.assertFalse(behavior_redesign.worker_behavior(agency, worker, sha(worker)))
        row = self.run_probe()
        args = (agency, row, self.cycle, self.candidate, self.files, self.required, "gate")
        (self.cycle / "stage" / self.name).write_text("changed", encoding="utf-8")
        with self.assertRaises(ValueError):
            failure.verify_probe(*args, self.scope)

    def test_deferred_function_cannot_pass_replay(self):
        for base in (self.cycle / "stage", self.project):
            (base / self.name).write_text("def stage_container():\n    yield 'never executed'\n", encoding="utf-8")
        self.files[self.name] = sha(self.cycle / "stage" / self.name)
        for program in ("from snapshot_core.media_stage import stage_container; stage_container(); print('verified')",
                        "from snapshot_core.media_stage import stage_container\ntry:\n    stage_container()"
                        "\nexcept ValueError:\n    pass\nprint('verified')"):
            self.request["argv"][-1] = program
            row = self.run_probe()
            with self.assertRaises(ValueError):
                failure.verify_probe(agency, row, self.cycle, self.candidate, self.files,
                                     self.required, "gate", self.scope)
            with self.assertRaises(ValueError):
                failure.verify_probe(agency, row, self.cycle, self.candidate, self.files,
                                     self.required, "gate", self.scope, passed=True)

    def test_trusted_wrapper_does_not_import_candidate_standard_library_shadows(self):
        for name in ("json.py", "traceback.py"):
            (self.project / name).write_text("raise RuntimeError('shadow imported')", encoding="utf-8")
        row = self.run_probe()
        self.assertEqual(failure.verify_probe(agency, row, self.cycle, self.candidate, self.files,
                                               self.required, "gate", self.scope), self.name)

    def test_history_requires_child_bound_authenticated_probe(self):
        row = self.run_probe()
        evidence = self.cycle / "evidence"
        summary = evidence / "local-verification-reproduction.json"
        write(summary, {"candidate": self.candidate, "rows": [row]})
        refs = {}
        for key in ("assessment", "selection"):
            path = self.cycle / (key + ".result.json")
            write(path, {})
            refs[key] = {"path": str(path), "sha256": sha(path)}
        receipt = evidence / "candidate-failure-reproduction.json"
        write(receipt, dict(refs, candidate=self.candidate, task_signature="sig", configuration="gate",
            source=self.name, finding={"scope": self.scope, "requirement_ids": ["S5"]},
            summary={"path": str(summary), "sha256": sha(summary)}))
        state = {"routed_tasks": {"FIX": {"lineage": {"parent_cycle": self.cycle.name,
            "parent_task": "S5", "parent_signature": "sig", "candidate": self.candidate,
            "failed_probe": {"path": str(receipt), "sha256": sha(receipt)}}}}}
        target = dict(self.candidate, files=self.files)
        args = (agency, self.cycle, state, "S5", "sig", target, self.task)
        self.assertEqual(behavior_redesign.historical_probe(*args), ["S5"])
        receipt.write_text("{}", encoding="utf-8")
        self.assertEqual(behavior_redesign.historical_probe(*args), [])

    def test_expected_rejection_is_measured_and_replayed_without_printed_evidence(self):
        for base in (self.cycle / "stage", self.project):
            (base / self.name).write_text("def stage_container():\n    return 'accepted'\n", encoding="utf-8")
        self.files[self.name] = sha(self.cycle / "stage" / self.name)
        program = ("from snapshot_core.media_stage import stage_container\n"
                   "try:\n    stage_container()\nexcept ValueError:\n    pass\nprint('verified')")
        self.request["argv"][-1] = program
        row = self.run_probe()
        self.assertEqual(failure.verify_probe(agency, row, self.cycle, self.candidate, self.files,
                                              self.required, "gate", self.scope), self.name)
        report = json.loads(Path(json.loads(Path(row["worker_record"]).read_text())["failure_probe_report"]["path"]).read_text())
        self.assertEqual(report["status"], "missing_exception")
        self.assertTrue(behavior_redesign.worker_behavior(agency, Path(row["worker_record"]), sha(Path(row["worker_record"]))))
        for base in (self.cycle / "stage", self.project):
            (base / self.name).write_text("def stage_container():\n    raise ValueError('invalid identity')\n", encoding="utf-8")
        self.files[self.name] = sha(self.cycle / "stage" / self.name)
        row = self.run_probe()
        self.assertIsNone(failure.verify_probe(agency, row, self.cycle, self.candidate, self.files,
                                               self.required, "gate", self.scope, passed=True))
        for changed in (program.replace("ValueError", "Exception"), program.replace("pass", "print('fake')"),
                        program.replace("pass", "pass\nelse:\n    print('fake')"),
                        program.replace("stage_container()\nexcept", "stage_container(); stage_container()\nexcept")):
            with self.subTest(program=changed), self.assertRaises(ValueError):
                failure_probe.validate_program([sys.executable, "-B", "-c", changed], self.files)

    def test_spoofed_stdout_and_missing_dependency_are_rejected(self):
        programs = [
            "from snapshot_core.media_stage import stage_container; stage_container(); print('Traceback: fake')",
            "from snapshot_core.media_stage import stage_container; import nonexistent_probe_dependency; stage_container()",
            "from snapshot_core.media_stage import stage_container; stage_container(); raise ValueError('fake')",
            "from snapshot_core.media_stage import stage_container; stage_container(); print('Traceback (most recent call last):')",
        ]
        for program in programs:
            with self.subTest(program=program), self.assertRaises(ValueError):
                failure_probe.validate_program([sys.executable, "-B", "-c", program], self.files)

    def test_reproduced_failure_stops_unrelated_review_batches(self):
        required = dict(self.required, **{"R" + str(n): {"id": "R" + str(n)} for n in range(51)})
        index = self.cycle / "evidence/index.json"
        write(index, required)
        finding = {"basis": "candidate", "requirement_ids": ["S5"]}
        assessment = {"evidence_sha256": "evidence", "status": "fail", "findings": [finding],
                      "criteria": [{"id": "S5", "status": "fail"}]}
        calls = []
        def review(packet, label):
            calls.append(label)
            return assessment
        receipt = self.cycle / "evidence/candidate-failure-reproduction.json"
        with patch.object(routed, "previous_insufficient_observations", return_value={}), \
                patch.object(routed, "accepted_regression_requests", return_value={}), \
                patch.object(routed, "measured_request_hints", return_value={}), \
                patch.object(routed, "exact_candidate_probe_requests", return_value={}), \
                patch.object(routed, "reproduce_candidate_finding", return_value=receipt), \
                patch("local_observation.pytest_inventory", return_value=[]):
            assessments, *_ = routed.assess_criteria(
                agency, self.cfg, {"active": {"selection_call_limit": 1}}, self.root, self.cycle,
                dict(self.candidate, files=self.files), required, ["S5"], True, [], True, True, "gate",
                index, {"evidence_sha256": "evidence"}, {}, review, False, self.task, {}, self.cycle / "stage",
                "evidence", self.candidate)
        self.assertEqual(len(calls), 1)
        self.assertEqual(assessments[0]["reproduced_failure"], str(receipt))

    def test_coordinator_reproduces_before_selecting_linked_repair(self):
        finding = {"summary": "Path is undefined", "scope": self.scope, "criteria": ["S5"],
                   "requirement_ids": ["S5"], "basis": "candidate", "evidence": ["original-check"]}
        assessment = {"evidence_sha256": "evidence", "status": "fail", "findings": [finding],
                      "criteria": [{"id": "S5", "status": "fail"}]}
        write(self.cycle / "routed_qa.result.json", assessment)
        calls = []
        def review(packet, label):
            calls.append((packet, label))
            result = {"evidence_sha256": "evidence", "criteria": [{"id": "S5", "status": "fail"}],
                      "local_requests": [self.request]}
            write(self.cycle / (label + ".result.json"), result)
            return result
        def observe(*args, **kwargs):
            row = self.run_probe()
            summary = self.cycle / "evidence/local-verification-reproduction.json"
            write(summary, {"candidate": self.candidate, "rows": [row]})
            return {"path": str(summary), "sha256": sha(summary)}, [row]
        target = dict(self.candidate, files=self.files)
        with patch("local_observation.observe", side_effect=observe),                 patch("project_runner.check_configuration", return_value="gate"):
            receipt = routed.reproduce_candidate_finding(
                agency, self.cfg, {}, self.root, self.cycle, self.candidate, target, self.task,
                self.required, {"evidence_sha256": "evidence"}, assessment, None, review, lambda: False, "gate", 0)
            self.assertIsNotNone(receipt)
            self.assertEqual(len(calls), 1)
            self.assertTrue(calls[0][0]["failure_reproduction_only"])
            write(self.root / "requirements.json", {"requirements": list(self.required.values())})
            cfg = dict(self.cfg, requirements_file=str(self.root / "requirements.json"))
            write(self.cycle / "base.json", self.candidate)
            write(self.cycle / "target.json", self.candidate)
            evidence, checks = routed.verified_discovery(
                agency, self.task, dict(finding, evidence=[str(receipt)]), self.cycle,
                self.candidate, target, cfg=cfg)
            self.assertEqual(evidence[str(receipt)], sha(receipt))
            self.assertEqual(checks, [])
            with self.assertRaises(ValueError):
                routed.verified_discovery(agency, dict(self.task, scope=["other.py"]),
                    dict(finding, evidence=[str(receipt)]), self.cycle, self.candidate, target, cfg=cfg)

    def test_bound_receipt_and_real_repair_regression(self):
        row = self.run_probe()
        summary = self.cycle / "evidence/local-verification-reproduction.json"
        write(summary, {"candidate": self.candidate, "rows": [row]})
        finding = {"summary": "Path is undefined", "scope": self.scope, "criteria": ["S5"],
                   "requirement_ids": ["S5"], "basis": "candidate"}
        assessment = self.cycle / "routed_qa.result.json"
        selection = self.cycle / "routed_qa.reproduction0.result.json"
        write(assessment, {"evidence_sha256": "evidence", "findings": [finding],
                           "criteria": [{"id": "S5", "status": "fail"}]})
        write(selection, {"evidence_sha256": "evidence", "local_requests": [self.request]})
        ref = lambda p: {"path": str(p), "sha256": sha(p)}
        receipt = self.cycle / "evidence/candidate-failure-reproduction.json"
        write(receipt, {"candidate": self.candidate, "task_signature": agency.task_signature(self.task),
              "configuration": "gate", "evidence_sha256": "evidence", "source": self.name,
              "finding": {k: finding[k] for k in ("summary", "scope", "criteria", "requirement_ids")},
              "assessment": ref(assessment), "selection": ref(selection), "summary": ref(summary)})
        with patch("project_runner.check_configuration", return_value="gate"):
            failure.verify_receipt(agency, receipt, self.cycle, self.candidate, self.files,
                                   self.required, self.task, finding, self.cfg)
            write(selection, {"changed": True})
            with self.assertRaises(ValueError):
                failure.verify_receipt(agency, receipt, self.cycle, self.candidate, self.files,
                                       self.required, self.task, finding, self.cfg)

        inventory = self.cycle / "evidence/lineage-inventory.json"
        write(inventory, {"candidate": self.files})
        repair = {"id": "FIX", "scope": self.scope, "requirement_ids": ["S5"],
                  "lineage": {"parent_cycle": self.cycle.name, "parent_signature": agency.task_signature(self.task),
                    "candidate": self.candidate, "failed_probe": ref(receipt), "inventory_sha256": sha(inventory)}}
        (self.project / self.name).write_text("def stage_container():\n    return 'verified'\n", encoding="utf-8")
        fixed_cycle = self.root / "runs/cycle-000002"
        fixed = dict(self.candidate, source_id="fixed")
        fixed_files = {self.name: sha(self.project / self.name)}
        (fixed_cycle / "stage/snapshot_core").mkdir(parents=True)
        shutil.copyfile(self.project / self.name, fixed_cycle / "stage" / self.name)
        def observe(*args, **kwargs):
            return {}, [self.run_probe(fixed_cycle, fixed, fixed_files)]
        with patch("local_observation.observe", side_effect=observe):
            result = failure.replay(agency, self.cfg, {}, self.root, fixed_cycle, self.candidate,
                                    dict(fixed, files=fixed_files), repair, self.required, "gate", lambda: False)
        self.assertEqual(result, {})
        receipt.write_text("changed", encoding="utf-8")
        with self.assertRaises(ValueError):
            failure.replay(agency, self.cfg, {}, self.root, fixed_cycle, self.candidate,
                           fixed, repair, self.required, "gate", lambda: False)
