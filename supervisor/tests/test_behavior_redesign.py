import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency
import behavior_redesign as redesign
import governance as gov
import routed


class BehaviorRedesignTests(unittest.TestCase):
    def test_trace_uses_only_approved_ids(self):
        design = {"trace": [{"id": "R", "responsibility": "service", "verification": "test"},
                            {"id": "finding", "responsibility": "detail", "verification": "test"}],
                  "criteria": [{"id": "0", "verification": "test"}]}
        task = {"requirement_ids": ["R"], "criteria": ["criterion"]}
        bound = redesign.bind_trace(design, task)
        self.assertEqual([row["id"] for row in bound["trace"]], ["R"])
        self.assertEqual([row["id"] for row in bound["criteria"]], ["0"])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.task = {"id": "T", "scope": ["component/"], "criteria": ["Preserve behavior"],
                     "requirement_ids": ["R"], "dependencies": [], "evidence": ["component/"]}
        self.required = {"R": {"id": "R", "text": "Preserve behavior"}}
        self.candidate = {"candidate_id": "C", "source_id": "S", "tree_id": "S"}
        self.state = {"attempts": {"T": []}, "rejections": []}

    def failure(self, number, classification="behavioral"):
        cycle = f"cycle-{number:06d}-abc12345"
        folder = self.root / "runs" / cycle
        evidence = folder / "evidence"
        evidence.mkdir(parents=True)
        def write(path, value):
            agency.write_json(path, value)
        contract = {"task_id": "T", "task_revision": agency.task_signature(self.task)}
        write(folder / "task-contract.json", dict(contract, contract_hash=gov.digest(contract)))
        write(folder / "target.json", self.candidate)
        write(folder / "staged-candidate.json", {"target": self.candidate})
        row = {"requirement_id": "R", "status": "assertion_mismatch", "passed": False}
        for key in ("plan", "worker_record", "log"):
            path = evidence / key
            path.write_text(key)
            row[key], row[key + "_sha256"] = str(path), agency.sha_file(path)
        (evidence / "log").write_text("AssertionError: actual behavior mismatch")
        row["log_sha256"] = agency.sha_file(evidence / "log")
        write(evidence / "worker_record", {"worker_released": True, "exit_code": 1,
            "log": str(evidence / "log"), "log_sha256": row["log_sha256"]})
        row["worker_record_sha256"] = agency.sha_file(evidence / "worker_record")
        write(evidence / "local-verification.json", {"candidate": self.candidate, "rows": [row]})
        reason = "Independent local observation measured an application mismatch"
        self.state["attempts"]["T"].append({"cycle_id": cycle, "outcome": "failed", "source_id": "S", "reason": reason})
        self.state["rejections"].append({"cycle_id": cycle, "task_id": "T", "classification": classification, "reason": reason,
            "staged_candidate_sha256": agency.sha_file(folder / "staged-candidate.json"),
            "local_verification_sha256": agency.sha_file(evidence / "local-verification.json")})
        return folder

    def test_only_sealed_behavioral_attempts_trigger_and_scope_remains_bounded(self):
        self.failure(1, "infrastructure")
        self.failure(2)
        self.assertFalse(redesign.needs_investigation(agency, self.root, self.state, self.task, 0))
        folder = self.failure(3)
        records = redesign.history(agency, self.root, self.state, self.task)
        self.assertEqual(len(records), 2)
        self.assertTrue(redesign.needs_investigation(agency, self.root, self.state, self.task, 0))
        bound = redesign.binding(agency, {}, self.task, self.candidate, self.candidate, self.required, records, "gate")
        plan = {k: "Concrete verified behavior and responsibility" for k in
                ("behavior", "cause", "responsibilities", "reuse", "compatibility", "failure_safety", "comparison", "risks", "negative_checks")}
        files = {"component/file.py": "source-hash"}
        finding = {"id": "F", "cause": "structural", "location": "component/file.py:12", "scope": "component/",
                   "expected": "Preserve valid state", "actual": "Duplicate state decisions", "repro": "Run focused test"}
        structural = redesign.structural_findings([finding], files, self.task["scope"])
        self.assertEqual(len(structural), 1)
        self.assertEqual(redesign.structural_findings([dict(finding, location="foreign.py")], files, self.task["scope"]), [])
        plan.update(binding=bound, scope=["component/file.py"], dependencies=[], structural_findings=structural,
                    trace=[{"id": "R", "responsibility": "Handle valid state", "verification": "Check valid state"}],
                    criteria=[{"id": "0", "verification": "Check preserved behavior"}])
        within = lambda c, p: routed.within_scope(agency, c, p)
        redesign.validate_plan(agency, plan, bound, self.task, self.required, records, within)
        for changed in (dict(plan, scope=["foreign.py"]), dict(plan, scope=["New shared service adapters"]),
                        dict(plan, trace=[]), dict(plan, binding={}),
                        dict(plan, structural_findings=[])):
            with self.assertRaises(ValueError):
                redesign.validate_plan(agency, changed, bound, self.task, self.required, records, within)
        review = {"decision": "approve", "plan_sha256": gov.digest(plan), "requirements": ["R"],
                  "criteria": ["0"], "scope": ["component/file.py"], "rationale": "Reviewed actual behavior and scope"}
        redesign.validate_review(review, plan, bound, self.task)
        with self.assertRaises(ValueError):
            redesign.validate_review(dict(review, plan_sha256="stale"), plan, bound, self.task)
        cycle = self.root / "runs/cycle-000004-abc12345"
        cycle.mkdir()
        agency.write_json(cycle / "synthesize.result.json", {"action": "redesign", "design": {
            k: v for k, v in plan.items() if k not in ("binding", "structural_findings")}, "binding": {"attempt_id": cycle.name}})
        agency.write_json(cycle / "review.result.json", {"findings": [finding]})
        agency.write_json(cycle / "design_review.result.json", dict(review, binding={"attempt_id": cycle.name}))
        receipt = redesign.save(agency, self.root, bound, plan, review, cycle)
        self.assertEqual(redesign.load(agency, self.root, bound, self.task, self.required, records, within, files)[0], receipt)
        with self.assertRaises(ValueError):
            redesign.load(agency, self.root, bound, self.task, self.required, records, within, {"component/file.py": "changed"})
        (cycle / "design_review.result.json").write_text("{}")
        with self.assertRaises(ValueError):
            redesign.load(agency, self.root, bound, self.task, self.required, records, within, files)
        (folder / "evidence/log").write_text("changed")
        self.assertEqual(len(redesign.history(agency, self.root, self.state, self.task)), 1)

    def test_coordinator_validates_and_reviews_bound_redesign(self):
        # Contract fixture exercises coordinator plumbing without claiming live history.
        records = [{"cycle": f"cycle-{i}"} for i in range(3)]
        bound = {"dependencies": []}
        plan = {key: "Concrete verified behavior and responsibility" for key in
                ("behavior", "cause", "responsibilities", "reuse", "compatibility", "failure_safety",
                 "comparison", "risks", "negative_checks")}
        plan.update(scope=["component/file.py"], dependencies=[],
                    trace=[{"id": "R", "responsibility": "Handle valid state", "verification": "Check valid state"}],
                    criteria=[{"id": "0", "verification": "Check preserved behavior"}])
        calls = []
        def invoke(cfg, state, root, cycle, role, envelope, stage, stop, **kwargs):
            calls.append(role)
            if role == "research":
                return {"sources": ["component/file.py"]}
            if role == "review":
                return {"findings": [{"id": "F", "cause": "localized"}]}
            if role == "synthesize":
                return {"task_id": "T", "finding_ids": ["F"], "action": "redesign", "design": plan}
            if role == "design_review":
                return {"decision": "approve", "plan_sha256": envelope["prior"]["plan_sha256"],
                        "requirements": ["R"], "criteria": ["0"], "scope": ["component/file.py"],
                        "rationale": "Reviewed actual behavior and scope"}
            self.fail(role)
        initial = dict(self.candidate, files={"component/file.py": "hash"})
        envelope = lambda phase, target, context: {"phase": phase, "prior": context}
        investigation = {"requirements_index": "index", "behavior_redesign": {"binding": bound}}
        index = self.root / "evidence/requirements-index.json"
        index.parent.mkdir(exist_ok=True)
        index.write_text("{}", encoding="utf-8")
        prior = {"requirements_index": str(index), "requirements_sha256": agency.sha_file(index)}
        with patch.object(agency, "invoke", side_effect=invoke), patch.object(agency, "check_unchanged"),                 patch.object(agency, "record_research"), patch.object(redesign, "save", return_value=self.root / "receipt") as save,                 patch.object(routed, "attach_reviewed_redesign") as attach:
            routed.investigate_and_synthesize(agency, {}, {}, self.root, self.root, self.task, self.root, {},
                lambda: False, initial, prior, envelope, {"references": []}, investigation, bound, records, self.required)
        self.assertEqual(calls, ["research", "review", "synthesize", "design_review"])
        self.assertEqual(save.call_count, 1)
        self.assertEqual(attach.call_count, 1)

    def test_harness_failure_is_not_behavioral(self):
        self.assertFalse(redesign.behavioral_output("", 0))
        self.assertFalse(redesign.behavioral_output("ERROR: test\nNameError: Repository is not defined", 1))
        self.assertFalse(redesign.behavioral_output("ModuleNotFoundError: missing", 1))
        self.assertTrue(redesign.behavioral_output('File "C:/project/core.py", line 5\nValueError: source changed', 1))
        self.assertTrue(redesign.behavioral_output("AssertionError: incorrect bytes", 1))

    def test_protected_wrapper_cannot_hide_harness_failure(self):
        log = self.root / "wrapper.log"
        log.write_text("AssertionError: 1 != 0")
        child = self.root / "child.log"
        child.write_text("SyntaxError: invalid syntax")
        worker = self.root / "protected_commands-0.worker.json"
        def write_worker():
            agency.write_json(worker, {"worker_released": True, "log": str(log), "log_sha256": agency.sha_file(log),
                "candidate_calls": [{"log": str(child), "log_sha256": agency.sha_file(child), "exit_code": 1, "status": "completed"}]})
        write_worker()
        self.assertFalse(redesign.worker_behavior(agency, worker, agency.sha_file(worker)))
        child.write_text("AssertionError: incorrect behavior")
        self.assertFalse(redesign.worker_behavior(agency, worker, agency.sha_file(worker)))
        write_worker()
        self.assertTrue(redesign.worker_behavior(agency, worker, agency.sha_file(worker)))
        damaged = self.root / "damaged.log"
        damaged.write_text("changed")
        record = agency.load_json(worker)
        record["candidate_calls"].append({"log": str(damaged), "log_sha256": "0" * 64,
                                          "exit_code": 1, "status": "completed"})
        agency.write_json(worker, record)
        self.assertFalse(redesign.worker_behavior(agency, worker, agency.sha_file(worker)))

    def test_delivered_design_requires_independent_bound_proof(self):
        plan = {"scope": ["component/"]}
        review = {"status": "pass", "plan_sha256": gov.digest(plan), "evidence": ["metrics", "diff", "test"],
                  "rationale": "Verified actual implementation and preserved behavior."}
        allowed = {"metrics", "diff", "test"}
        self.assertTrue(redesign.delivered_review([review], plan, "metrics", "diff", allowed, {"test"}))
        for bad in (dict(review, plan_sha256="stale"), dict(review, evidence=["metrics", "diff"]),
                    dict(review, status="blocked")):
            self.assertFalse(redesign.delivered_review([bad], plan, "metrics", "diff", allowed, {"test"}))

    def test_exhausted_budget_dispatch_is_read_only_and_once(self):
        for i in range(1, 4):
            self.failure(i)
        self.state.update(decisions=[], task_blocks={"T": {"reason": "Three unsuccessful fixes require fresh investigation", "permanent": True}})
        key, records = redesign.exhausted_investigation(agency, self.root, self.state, self.task, self.candidate, "gate")
        self.assertEqual(len(records), 3)
        task = dict(self.task, _agency_redesign_investigation=key)
        self.assertEqual(agency.task_signature(task), agency.task_signature(self.task))
        self.assertEqual(agency.eligible({"ready_tasks": [task]}, self.state, "S", "C", "project"), [task])
        self.assertEqual(agency.eligible({"ready_tasks": [self.task]}, self.state, "S", "C", "project"), [])
        receipt = self.root / "behavior-investigations" / (key + ".json")
        receipt.parent.mkdir()
        receipt.write_text("{}")
        self.assertIsNone(redesign.exhausted_investigation(agency, self.root, self.state, self.task, self.candidate, "gate"))
