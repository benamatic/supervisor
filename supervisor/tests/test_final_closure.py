import sys
import json
import tempfile
import unittest
import hashlib
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "supervisor"), str(ROOT / "tools")]
import onboard
from native_qa.integration import validate_guest_selection, select_declared_guest


class FinalClosure(unittest.TestCase):
    def test_recovered_coverage_does_not_redispatch(self):
        import agency
        with patch("agency.load_json", return_value={}), patch("agency.identity", return_value={}), \
             patch("routed.gate_identity", return_value="gate"), patch("qa_coverage.build", return_value={}):
            task = agency.final_verification_task({}, Path("."), {
                "independent_qa": {"coverage_recovery": "verification"}, "decisions": []},
                {}, {"ready_tasks": [], "requirements_status": {"verified_current": True}})
            self.assertIsNone(task)

    def test_final_native_coverage_uses_approved_definitions(self):
        import qa_coverage
        definitions = {"R": {"text": "The demo displays Cancelled after clicking Cancel."}}
        index = {"requirements": {"R": {"definition": "hash", "proofs": {}}}}
        with patch("native_qa.integration.verify_guest_acceptance", return_value=False) as verify:
            with self.assertRaisesRegex(ValueError, "Missing current QA-selected"):
                qa_coverage.add_guest_acceptance({}, Path("."), "candidate", index, [], definitions)
            verify.assert_called_once_with({}, Path("."), "candidate", [], definitions)

    def test_reviewed_reuse_requires_same_local_contract(self):
        import execution_reuse
        import governance as gov
        def sha(path):
            return hashlib.sha256(Path(path).read_bytes()).hexdigest()
        def load(path):
            return json.loads(Path(path).read_text())
        a = SimpleNamespace(sha_file=sha, load_json=load, task_signature=lambda task: "signature")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile = root / "project.json"
            profile.write_text(json.dumps({"commands": ["test"], "native_qa": {"role": "new"}}))
            cycle = root / "runs/cycle-000001-a"
            cycle.mkdir(parents=True)
            candidate = {"tree_id": "same"}
            (cycle / "qa-checkpoint.json").write_text(json.dumps({
                "gate": "old", "local_gate": "local", "candidate": candidate, "task": "signature"}))
            review = {"resources": {"native_resources": {}}, "checkpoint": candidate, "gate": "old"}
            review["resources_sha256"] = gov.digest(review["resources"])
            record = {"review": review, "previous": {"commands": ["test"], "native_qa": {"role": "old"}},
                      "new_profile_sha256": sha(profile), "new_gate": "new", "status": "bound"}
            (root / ("execution-binding-" + gov.digest(review) + ".json")).write_text(json.dumps(record))
            state = {"decisions": [{"outcome": "accepted", "task_id": "T", "task_signature": "signature",
                                    "checkpoint": candidate, "proof_path": str(cycle), "validation": {
                                        "qa_checkpoint": {"path": str(cycle / "qa-checkpoint.json"),
                                                          "sha256": sha(cycle / "qa-checkpoint.json")}}}]}
            cfg = {"_config_path": str(profile)}
            with patch("routed.gate_identity", side_effect=lambda cfg, **kw: "local" if kw else "new"):
                self.assertIsNotNone(execution_reuse.accepted_origin(a, cfg, root, state, candidate, {"id": "T"}))
                profile.write_text(json.dumps({"commands": ["changed"], "native_qa": {"role": "new"}}))
                self.assertIsNone(execution_reuse.accepted_origin(a, cfg, root, state, candidate, {"id": "T"}))

    def test_operator_measurements_are_read_only(self):
        import onboarding_stages as stages
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            job = root / "local-jobs/job1"
            job.mkdir(parents=True)
            (job / "state.json").write_text(json.dumps({"id": "job1", "state": "completed"}))
            (job / "request.json").write_text(json.dumps({"operation": "submit", "data": {
                "continue_onboarding": True, "readiness_only": True}}))
            first = stages.operator_measurements(root / "agency", service_root=root)
            self.assertEqual(first["operator_actions"], 1)
            self.assertEqual(first, stages.operator_measurements(root / "agency", service_root=root))
            self.assertIsNone(first["resource_reuse"])

    def test_operator_measurements_count_bound_reviews_once(self):
        import onboarding_stages as stages
        import governance as gov
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / "state"
            state.mkdir()
            review = {"resources": {"native_resources": {"platform": "linux"}}}
            review["resources_sha256"] = gov.digest(review["resources"])
            path = state / ("execution-binding-" + gov.digest(review) + ".json")
            path.write_text(json.dumps({"status": "bound", "review": review}))
            result = stages.operator_measurements(root, state)
            self.assertEqual(result["operator_actions"], 1)
            self.assertEqual(list(result["actions_by_id"].values()), ["rebind"])
            self.assertEqual(result, stages.operator_measurements(root, state))

    def test_standalone_readiness_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            profile = work / "agency/profile/project.json"
            profile.parent.mkdir(parents=True)
            profile.write_text("{}")
            for ready in (False, True):
                with patch.object(sys, "argv", ["onboard.py", "--workspace", tmp, "--readiness-only"]), \
                     patch.object(onboard, "select_workspace", return_value=work), \
                     patch("adoption.record_prepared"), patch("adoption.verify_readiness", return_value=ready):
                    if ready:
                        onboard.main()
                    else:
                        with self.assertRaisesRegex(ValueError, "Readiness is blocked"):
                            onboard.main()

    def test_visual_transition(self):
        report = {"candidate": "C", "environment_ready": True, "observer_isolation": "host_qmp",
                  "inspection": {"screen": "Playing Cancel Open"}}
        criterion = {"text": "The demo displays Cancelled after clicking Cancel."}
        requests = select_declared_guest({"checks": [], "builds": {"windows": {}}},
            {"R": "windows"}, {"windows": report}, "C", {"R": criterion})
        job = requests[0]["job"]
        validate_guest_selection(requests[0], report, criterion, "C")
        import copy
        wrong = copy.deepcopy(requests[0])
        wrong["job"]["visual_actions"][1]["selector"] = "Open"
        wrong["job"]["visual_actions"][-1]["expected"] = "Cancel"
        wrong["job"]["observation"]["expected"] = "Cancel"
        with self.assertRaises(ValueError):
            validate_guest_selection(wrong, report, criterion, "C")
        for bad_report, bad_criterion, candidate in (
                (dict(report, inspection={"screen": "Cancelled Cancel"}), criterion, "C"),
                (report, {"text": criterion["text"] + " The log also records time."}, "C"),
                (report, criterion, "other"),
                (dict(report, inspection={"screen": "Cancel Cancel"}), criterion, "C")):
            with self.assertRaises(ValueError):
                validate_guest_selection({"job": job}, bad_report, bad_criterion, candidate)

    def test_reviewed_stable_job_requires_exact_identity(self):
        report = {"candidate": "C", "environment_ready": True, "observer_isolation": "host_qmp",
                  "inspection": {"screen": "Playing Cancel"}}
        assertion = {"operation": "assert", "selector": "screen", "operator": "contains", "expected": "Playing"}
        job = {"files": [], "argv": [], "mode": "interactive", "timeout": 45,
               "observation": {"stream": "stdout", "operator": "contains", "expected": "Playing"},
               "visual_actions": [assertion, {"operation": "click", "selector": "Cancel"}, assertion]}
        validate_guest_selection({"job": job}, report, {"text": "Cancel leaves playback unchanged"}, "C", job)
        with self.assertRaises(ValueError):
            validate_guest_selection({"job": dict(job, timeout=46)}, report, {}, "C", job)
