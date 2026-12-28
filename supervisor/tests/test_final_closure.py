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
    def test_migrated_stage_selects_active_plan_and_retains_pending_platforms(self):
        import onboarding_stages as stages
        import governance as gov
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            original = root / "original" / "agency"
            revision = root / "revision" / "agency"
            profile = original / "profile" / "project.json"
            delegation = root / "migration" / "delegation-approval.json"
            state = {"source_id": "base", "source": str(root / "product"), "objective": "Finish",
                     "delegated": True, "stage": "prepared"}
            plan = {"requirements": [{"id": "E"}, {"id": "W"}, {"id": "L"}],
                    "checks": {"E": {"deferred": True}, "W": {"blocked": "native required"},
                               "L": {"blocked": "native required"}},
                    "tasks": [{"id": "engineering", "requirement_ids": ["E"]},
                              {"id": "verification", "requirement_ids": ["W", "L"], "dependencies": ["engineering"]}],
                    "live_requirements": {"W": ["windows"], "L": ["linux"]},
                    "guest_acceptance": {"W": "windows", "L": "linux"}}
            prior_plan = dict(plan, live_requirements={}, guest_acceptance={})
            for directory, current in ((original, prior_plan), (revision, plan)):
                gov.atomic(directory / "plan.json", current)
                gov.atomic(directory / "onboarding.json", state)
            old_hash = stages.file_identity(original / "plan.json")
            new_hash = stages.file_identity(revision / "plan.json")
            gov.atomic(original / "delegation-approval.json", {"mode": "delegated", "source": state["source"],
                "authority": "Finish", "plan_sha256": old_hash, "review": {"accepted": True}})
            old = stages.contract(original, prior_plan, old_hash, state)
            gov.atomic(delegation, {"mode": "delegated", "source": state["source"], "authority": "Finish",
                                    "plan_sha256": new_hash, "review": {"accepted": True}})
            binding = {"path": str(delegation), "sha256": stages.file_identity(delegation)}
            current = stages.contract(revision, plan, new_hash, state, delegation=binding)
            gov.atomic(profile, {"approved_plan": {"path": str(revision / "plan.json"),
                                                   "sha256": new_hash, "delegation": binding},
                                "execution_worker": {"root": str(root / "pinned-runtime")}})
            stages.checkpoint(original, "discovery", old["identity"], "approved", contract=old["identity"])
            stages.checkpoint(revision, "discovery", current["identity"], "approved", contract=current["identity"])
            stages.checkpoint(revision, "provisioning", stages.file_identity(profile), "configured", contract=current["identity"],
                              profile_sha256=stages.file_identity(profile), profile_path=str(profile.resolve()), resources={"native_platforms": []})
            resource = stages.resource_plan(revision, current["identity"], None, None, None, [], prepared_profile=profile)
            view = stages.project(original)
            self.assertEqual(view["contract_identity"], current["identity"])
            self.assertEqual(view["previous_plan_stages"]["stages"]["discovery"]["identity"], old["identity"])
            self.assertEqual(view["graph"]["engineering"]["capabilities"], ["local.restricted"])
            self.assertEqual(view["capabilities"]["windows.observe"]["status"], "required")
            self.assertIn("linux.build", view["capabilities"])
            self.assertIn("windows-build", {op["id"] for op in resource["operations"]})
            from service_web import browser_status
            browser = browser_status(root / "product", original.parent)
            self.assertNotIn("Select the pinned runtime to continue preparation", browser["prerequisites"])
            profile_data = stages.read(profile)
            profile_data.pop("execution_worker")
            gov.atomic(profile, profile_data)
            self.assertIn("Select the pinned runtime to continue preparation", browser_status(root / "product", original.parent)["prerequisites"])
            delegation.write_text("{}", encoding="utf-8")
            self.assertIsNone(stages.project(original)["contract_identity"])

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

    def test_operator_measurements_exclude_stale_retained_evidence(self):
        import onboarding_stages as stages
        import governance as gov
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_dir = root / "state"
            prior = state_dir / "prior.json"
            summary = state_dir / "local-verification.json"
            gov.atomic(prior, {"rows": []})
            origin = {"path": str(prior), "sha256": stages.file_identity(prior)}
            gov.atomic(summary, {"rows": [{"requirement_id": "A"}, {"requirement_id": "B", "reused_from": origin}]})
            gov.atomic(state_dir / "state.json", {"decisions": [{"outcome": "accepted", "validation": {
                "local_verification": {"path": str(summary), "sha256": stages.file_identity(summary)}}}]})
            measured = stages.operator_measurements(root / "agency", state_dir)
            self.assertEqual((measured["evidence_fresh"], measured["evidence_reused"]), (1, 1))
            gov.atomic(prior, {"rows": ["changed"]})
            measured = stages.operator_measurements(root / "agency", state_dir)
            self.assertEqual((measured["evidence_fresh"], measured["evidence_reused"]), (1, 0))

    @unittest.skip("Historical v0.3.x compiled-plan route; run with its pinned release")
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
