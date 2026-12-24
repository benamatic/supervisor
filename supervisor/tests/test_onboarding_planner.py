import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "supervisor")]
import adoption
import approved_plan
import onboarding_plan as planning
import routed
import qa_coverage


class PlannerTest(unittest.TestCase):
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
                        {"id": "S1", "summary": "Implement local behavior", "requirement_ids": ["A", "B"],
                         "dependencies": [], "scope": ["."]},
                        {"id": "S2", "summary": "Integrate behavior", "requirement_ids": ["A"],
                         "dependencies": ["S1"], "scope": ["."]}]}
        with tempfile.TemporaryDirectory() as directory:
            plan = planning.propose({"objective": "Complete both outcomes"}, evidence, None,
                lambda *args: response, Path(directory) / "progress.json", adoption.save, adoption.load)
        self.assertEqual(plan["checks"]["A"], {"deferred": True})
        self.assertIn("Local behavior", plan["requirements"][0]["text"])
        self.assertEqual(plan["checks"]["B"], {"blocked": "Device unavailable"})
        self.assertEqual([t["id"] for t in routed.offered({}, {"decisions": []}, plan["tasks"])], ["S1"])
        self.assertEqual(json.loads(approved_plan.render(plan, "review")["checks.json"]), [])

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
