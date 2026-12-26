import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "supervisor")]
import adoption
import approved_plan
import onboarding_plan as planning
import routed
import qa_coverage


class PlannerTest(unittest.TestCase):
    def test_incremental_intake_rechecks_full_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            source.mkdir()
            (source / "app.py").write_text("value = 1", encoding="utf-8")
            cache = root / "cache.json"
            first = adoption.inventory(source, include_excerpts=False, hash_cache=cache)
            second = adoption.inventory(source, include_excerpts=False, hash_cache=cache)
            self.assertEqual(first, second)
            (source / "app.py").write_text("value = 2", encoding="utf-8")
            changed = adoption.inventory(source, include_excerpts=False, hash_cache=cache)
            verified = adoption.inventory(source, include_excerpts=False)
            self.assertEqual(changed, verified)
            self.assertNotEqual(first, verified)

    def test_python_overlay_requires_authorized_locked_wheels(self):
        import prepare
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = root / "runtime"
            runtime.mkdir()
            (runtime / "python.exe").write_bytes(b"runtime")
            lock = root / "requirements.txt"
            lock.write_text("example==1.0 --hash=sha256:" + "a" * 64, encoding="utf-8")
            workspace = root / "workspace"
            workspace.mkdir()
            spec = {"lock": str(lock), "sha256": prepare.sha(lock)}
            with self.assertRaisesRegex(ValueError, "authorized wheelhouse"):
                prepare.python_overlay(spec, workspace, runtime)
            spec["wheelhouse"] = str(root)
            def install(argv, **kwargs):
                self.assertIn("--no-index", argv)
                self.assertIn("--require-hashes", argv)
                (workspace / "python-dependencies" / "example.py").write_text("value = 1", encoding="utf-8")
            with patch.object(prepare.subprocess, "run", side_effect=install):
                receipt = prepare.python_overlay(spec, workspace, runtime)
            self.assertEqual((runtime / "python.exe").read_bytes(), b"runtime")
            self.assertEqual(receipt["sha256"], prepare.sha(Path(receipt["manifest"])))

    def test_multi_platform_matrix_retains_each_gate(self):
        evidence = {"source_id": "fixture", "required_ids": ["A"], "files": [], "excerpts": {
            "client-acceptance-matrix": json.dumps([{"id": "A", "native_platforms": ["windows", "linux", "ios"]}])}}
        response = {"requirements": [], "sprints": [{"id": "S", "summary": "Implement behavior",
                    "requirement_ids": ["A"], "dependencies": [], "scope": ["."],
                    "engineering_criterion": "Local behavior returns the expected value."}],
                    "engineering_blockers": [], "acceptance_blockers": [], "live_acceptance": [],
                    "assumptions": [], "questions": []}
        with tempfile.TemporaryDirectory() as directory:
            plan = planning.propose({"objective": "Complete behavior"}, evidence, None,
                lambda *args: response, Path(directory) / "progress.json", adoption.save, adoption.load)
        adoption.validate_provenance(plan, evidence)
        self.assertEqual(plan["live_requirements"]["A"], ["linux"])
        self.assertEqual(plan["live_requirements"]["A:platform:windows"], ["windows"])
        self.assertIn("blocked", plan["checks"]["A:platform:ios"])
        approved_plan.render(plan, "review")

    def test_multi_platform_external_prerequisite_survives_ready_providers(self):
        evidence = {"source_id": "fixture", "required_ids": ["A"], "files": [],
                    "native_job_platforms": ["windows", "linux"], "native_platforms": ["web"], "excerpts": {
            "client-acceptance-matrix": json.dumps([{"id": "A", "native_platforms": ["windows", "linux", "web"]}])}}
        reason = "Externally authorized offline boot is required on both platforms"
        response = {"requirements": [], "sprints": [{"id": "S", "summary": "Implement behavior",
                    "requirement_ids": ["A"], "dependencies": [], "scope": ["."],
                    "engineering_criterion": "Local behavior returns the expected value."}],
                    "engineering_blockers": [], "acceptance_blockers": [{"id": "A", "reason": reason}],
                    "live_acceptance": [], "assumptions": [], "questions": []}
        with tempfile.TemporaryDirectory() as directory:
            plan = planning.propose({"objective": "Complete behavior"}, evidence, None,
                lambda *args: response, Path(directory) / "progress.json", adoption.save, adoption.load)
        for rid in ("A", "A:platform:windows", "A:platform:web"):
            self.assertEqual(plan["checks"][rid], {"blocked": reason})
            self.assertEqual(plan["acceptance_prerequisites"][rid], {"kind": "external", "reason": reason})
        approved_plan.render(plan, "review")
        with self.assertRaisesRegex(ValueError, "offline boot"):
            qa_coverage.require_available(plan, ["A:platform:windows"], resolved=["A:platform:windows"])

    def test_blocked_acceptance_cannot_be_promoted(self):
        plan = {"adoption": {"version": 3},
                "checks": {"A": {"deferred": True}, "B": {"blocked": "Guest unavailable"}}}
        qa_coverage.require_available(plan, ["A"])
        with self.assertRaisesRegex(ValueError, "B: Guest unavailable"):
            qa_coverage.require_available(plan, ["A", "B"])

    def test_sprint_plan_defers_checks_and_keeps_live_gate_separate(self):
        matrix = {"cases": [{"id": "A", "expected": "Local behavior"},
                            {"id": "B", "expected": "Live effect"}]}
        evidence = {"source_id": "tree", "required_ids": ["A", "B"], "files": [],
                    "excerpts": {"client-acceptance-matrix": json.dumps(matrix)}}
        response = {"requirements": [{"id": "A", "text": "Planner paraphrase", "refs": ["client-request"]}],
                    "questions": [], "assumptions": [],
                    "engineering_blockers": [], "acceptance_blockers": [{"id": "B", "reason": "Device unavailable"}],
                    "sprints": [
                        {"id": "S1", "summary": "Implement local behavior", "requirement_ids": ["A"],
                         "dependencies": [], "scope": ["."], "engineering_criterion": "Local output is tested without a device."},
                        {"id": "S2", "summary": "Integrate behavior", "requirement_ids": ["A"],
                         "dependencies": ["S1"], "scope": ["."]}]}
        calls = []
        def request(prompt, context, schema):
            calls.append(context)
            if "missing" in context:
                self.assertEqual([row["id"] for row in context["missing"]], ["B"])
                return {"assignments": [{"id": "B", "sprint": "S1", "summary": "Reconcile the device behavior."}]}
            return response
        with tempfile.TemporaryDirectory() as directory:
            plan = planning.propose({"objective": "Complete both outcomes"}, evidence, None,
                request, Path(directory) / "progress.json", adoption.save, adoption.load)
        self.assertEqual(len(calls), 2)
        derived = next(r for r in plan["requirements"] if r["id"] == "S1:engineering")
        self.assertEqual(derived["derived_from"], ["B"])
        self.assertEqual(derived["text"], "Local output is tested without a device.")
        self.assertEqual(next(t for t in plan["tasks"] if t.get("verification_only"))["requirement_ids"], ["B"])
        self.assertEqual(plan["checks"]["A"], {"deferred": True})
        self.assertIn("Local behavior", plan["requirements"][0]["text"])
        self.assertEqual(plan["checks"]["B"], {"blocked": "Device unavailable"})
        self.assertEqual([t["id"] for t in routed.offered({}, {"decisions": []}, plan["tasks"])], ["S1"])
        self.assertEqual(json.loads(approved_plan.render(plan, "review")["checks.json"]), [])

    def test_external_capability_requires_corresponding_observed_binding(self):
        import prerequisites
        import project_runner
        from unittest.mock import patch
        from inventory import sha
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            receipt = root / "receipt.json"
            evidence = root / "resource-observation.json"
            evidence.write_text("measured", encoding="utf-8")
            binding = {"id": "service.database", "kind": "resource", "identity": "approved",
                       "receipt": str(receipt)}
            cfg = {"state_dir": str(root), "task_prerequisites": {"S": [binding]}}
            document = {"id": binding["id"], "kind": binding["kind"], "identity": binding["identity"],
                        "state": "ready", "evidence_path": str(evidence), "evidence_sha256": sha(evidence),
                        "configuration_sha256": "configured"}
            receipt.write_text(json.dumps(document), encoding="utf-8")
            with patch.object(project_runner, "check_configuration", return_value="configured"):
                self.assertFalse(prerequisites.readiness(cfg, "S", ["container.build"]))
                self.assertTrue(prerequisites.readiness(cfg, "S", ["service.database"]))
                evidence.write_text("changed", encoding="utf-8")
                self.assertFalse(prerequisites.readiness(cfg, "S", ["service.database"]))

    def test_explicit_verification_only_retains_original_native_gate(self):
        plan = {"requirements": [{"id": "LIVE", "text": "Existing desktop behavior", "version": "1"}],
                "checks": {"LIVE": {"deferred": True}}, "guest_acceptance": {"LIVE": "windows"},
                "tasks": [{"id": "VERIFY", "requirement_ids": ["LIVE"], "verification_only": True}],
                "adoption": {"requirements": {}}}
        planning.separate_pending_acceptance(plan, {})
        self.assertEqual([r["id"] for r in plan["requirements"]], ["LIVE"])
        self.assertEqual(plan["tasks"], [{"id": "VERIFY", "requirement_ids": ["LIVE"], "verification_only": True}])

    def test_full_matrix_and_source_reference_contract(self):
        rows = [{"id": f"REQ-{i:03}", "acceptance": f"Outcome {i}"} for i in range(44)]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            raw = b"def behavior(): return 1\n"
            (root / "app.py").write_bytes(raw)
            evidence = {"required_ids": [r["id"] for r in rows], "files": ["app.py"],
                        "file_hashes": {"app.py": adoption.digest(raw)},
                        "excerpts": {"client-acceptance-matrix": json.dumps(rows)}}
            requirements = planning.matrix_requirements(evidence)
            self.assertEqual([r["id"] for r in requirements], evidence["required_ids"])
            batch = requirements[:16]
            schema = planning.judgment_contract(r["id"] for r in batch)
            self.assertEqual(list(schema["properties"]["rows"]["properties"]), [r["id"] for r in batch])
            planning.register_references({"mode": "adopt", "source": str(root)}, evidence, ["app.py"])
            self.assertIn("def behavior", evidence["excerpts"]["app.py"])
            (root / "app.py").write_text("changed", encoding="utf-8")
            del evidence["excerpts"]["app.py"]
            with self.assertRaisesRegex(ValueError, "Source evidence changed"):
                planning.register_references({"mode": "adopt", "source": str(root)}, evidence, ["app.py"])

    def test_live_prerequisite_keeps_eligible_engineering(self):
        requirement = {"id": "LIVE", "text": "Device observes the result", "refs": ["client-request"]}
        row = {"id": "LIVE", "kind": "confirmed", "reason": "Implement output",
               "refs": ["client-request"], "disposition": "missing", "scope": ["app.py"],
               "dependencies": [], "prerequisite": "Enroll device", "native": None,
               "engineering_text": "The local output function returns the requested value",
               "fidelity": "component", "assertion": "Output is correct", "fixture": "Local invocation",
               "dependencies_for_check": [], "testability": "CLI",
               "commands": [{"argv": ["python.exe", "app.py"], "exit_code": 0, "output": "value"}]}
        planning.validate_row(dict(row, disposition="baseline", engineering_text=""),
                              requirement, {"excerpts": {}}, {"LIVE"})
        plan = planning.assemble({"objective": "Complete the milestone"}, [requirement], [row], [])
        adoption.validate_provenance(plan, {"excerpts": {}})
        self.assertEqual(plan["checks"]["LIVE"], {"blocked": "Enroll device"})
        self.assertEqual([t["id"] for t in routed.offered({}, {"decisions": []}, plan["tasks"])],
                         ["WORK-0001-ENG"])
        self.assertEqual(len(json.loads(approved_plan.render(plan, "review")["checks.json"])), 1)

    def test_matrix_ownership_and_pending_gate(self):
        matrix = {"cases": [{"id": "A", "expected": "Returns one"},
                            {"id": "B", "expected": "Observe device effect"}]}
        evidence = {"required_ids": ["A", "B"], "files": [], "excerpts": {
            "client-acceptance-matrix": json.dumps(matrix)}}
        requirements = planning.matrix_requirements(evidence)
        row = {"id": "A", "kind": "confirmed", "reason": "Specified behavior",
               "refs": ["client-acceptance-matrix"], "disposition": "baseline", "scope": ["src/app.py"],
               "dependencies": [], "prerequisite": "", "native": None, "fidelity": "component",
               "assertion": "Returns one", "fixture": "Local input", "dependencies_for_check": [],
               "testability": "Public API", "commands": [
                   {"argv": ["python.exe", "-c", "print(1)"], "exit_code": 0, "output": "1"}]}
        blocked = dict(row, id="B", disposition="missing", prerequisite="Provision device observer",
                       commands=[])
        plan = planning.assemble({"objective": "Complete both outcomes"}, requirements, [row, blocked], [])
        adoption.validate_provenance(plan, evidence)
        self.assertEqual([t["requirement_ids"] for t in plan["tasks"]], [["A"], ["B"]])
        self.assertEqual(plan["checks"]["B"], {"blocked": "Provision device observer"})
        compiled = approved_plan.render(plan, "review")
        self.assertEqual(len(json.loads(compiled["checks.json"])), 1)
        self.assertEqual([t["id"] for t in routed.offered({}, {"decisions": []}, plan["tasks"])],
                         ["WORK-0001"])
        invalid = copy.deepcopy(plan)
        del invalid["tasks"][1]["prerequisite"]
        with self.assertRaises(ValueError):
            approved_plan.render(invalid, "review")

    def test_native_gate_requires_registered_provider(self):
        requirement = {"id": "A", "text": "Navigate to the page", "refs": ["client-request"]}
        action = {key: "" for key in planning.NATIVE_ACTION["properties"]}
        navigate = dict(action, operation="navigate", path="/")
        assertion = dict(action, operation="assert", selector="title", operator="equal", expected="Home")
        row = {"id": "A", "kind": "confirmed", "reason": "User journey", "refs": ["client-request"],
               "disposition": "missing", "scope": ["index.html"], "dependencies": [], "prerequisite": "",
               "native": {"platform": "web", "fidelity": "user", "paths": ["index.html"],
                          "actions": [navigate, assertion]}, "assertion": "Home title",
               "fixture": "Local site", "dependencies_for_check": [], "testability": "Browser title"}
        evidence = {"excerpts": {}, "native_platforms": []}
        with self.assertRaises(ValueError):
            planning.validate_row(row, requirement, evidence, {"A"})
        evidence["native_platforms"] = ["web"]
        planning.validate_row(row, requirement, evidence, {"A"})
        plan = planning.assemble({"objective": "Complete the journey"}, [requirement], [row], [])
        adoption.validate_provenance(plan, evidence)
        self.assertEqual(json.loads(approved_plan.render(plan, "review")["checks.json"]), [])


if __name__ == "__main__":
    unittest.main()
