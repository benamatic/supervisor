import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency
import failure_reproduction as failure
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
            "from snapshot_core.media_stage import stage_container; print(stage_container())"],
            "cwd": ".", "exit_code": 0, "operator": "contains", "expected": "verified",
            "rationale": "Exercise actual media staging with a valid input.", "fresh_execution": True}

    def run_probe(self, cycle=None, candidate=None, files=None):
        cycle = cycle or self.cycle
        candidate = candidate or self.candidate
        files = files or self.files
        evidence = cycle / "evidence"
        evidence.mkdir(parents=True, exist_ok=True)
        plan = evidence / "local-observation-80-plan.json"
        write(plan, {"candidate": candidate, "files": files, "observation": self.request,
                     "configuration_sha256": "gate"})
        process = subprocess.run(self.request["argv"], cwd=self.project, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, check=False)
        log = evidence / "local-observation-80.worker.log"
        log.write_bytes(process.stdout)
        worker = evidence / "local-observation-80.worker.json"
        write(worker, {"worker_released": True, "candidate": candidate, "command": self.request["argv"],
            "plan_sha256": sha(plan), "log": str(log), "log_sha256": sha(log), "exit_code": process.returncode})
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
        self.assertIsNone(failure.scoped_trace(
            'Traceback (most recent call last):\n  File "<string>", line 1, in <module>\nModuleNotFoundError: missing',
            self.files, self.scope))
        (self.cycle / "stage" / self.name).write_text("changed", encoding="utf-8")
        with self.assertRaises(ValueError):
            failure.verify_probe(*args, self.scope)

    def test_missing_probe_dependency_is_not_a_candidate_failure(self):
        self.request["argv"][-1] = ("from snapshot_core.media_stage import stage_container; "
                                    "import nonexistent_probe_dependency; stage_container()")
        row = self.run_probe()
        with self.assertRaises(ValueError):
            failure.verify_probe(agency, row, self.cycle, self.candidate, self.files,
                                 self.required, "gate", self.scope)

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
