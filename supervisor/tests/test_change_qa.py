"""Short deterministic checks for change-aware QA."""
import json
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import change_qa as impact
import protected_blackbox


class ChangeQATests(unittest.TestCase):
    def setUp(self):
        self.cfg = {"change_qa": {"mode": "targeted", "requirements": {
            "audio": {"paths": ["audio.py"], "depends_on": ["shared"], "complete": True},
            "display": {"paths": ["display.py"], "depends_on": ["shared"], "complete": True},
            "shared": {"paths": ["shared.py"], "complete": True}}}}
        self.required = {r: {"text": r, "version": "1"} for r in ("audio", "display")}
        self.rules = [{"requirement_ids": [r], "expected_tests": [r]} for r in self.required]
        self.files = {"audio.py": "a", "display.py": "d", "shared.py": "s"}
        self.api = SimpleNamespace(identity=lambda s: {"id": s["id"]})

    def select(self, files, **kwargs):
        return impact.select(self.cfg, self.required, self.rules, self.files, files, **kwargs)

    def test_audio_shared_and_unknown(self):
        audio = self.select(dict(self.files, **{"audio.py": "b"}))
        self.assertEqual(audio["impacted"], ["audio"])
        self.assertEqual([c["selected"] for c in audio["checks"]], [True, False])
        shared = self.select(dict(self.files, **{"shared.py": "t"}))
        self.assertEqual(shared["impacted"], ["audio", "display"])
        for files in (dict(self.files, **{"new.py": "n"}), {"audio.py": "a", "shared.py": "s"},
                      dict(self.files, **{"unknown.py": "x"})):
            self.assertTrue(self.select(files)["fallback"])
        self.cfg["change_qa"]["requirements"]["shared"]["complete"] = False
        self.assertTrue(self.select(self.files)["fallback"])

    def test_task_dependency_expansion(self):
        tasks = [{"id": "A", "criteria": ["audio"]},
                 {"id": "B", "dependencies": ["A"], "requirement_ids": ["audio"], "criteria": ["audio"]},
                 {"id": "C", "dependencies": ["B"], "requirement_ids": ["display"], "criteria": ["display"]}]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tasks.json"
            path.write_text(json.dumps(tasks), encoding="utf-8")
            self.assertEqual(impact.task_dependents({"tasks_file": str(path)}, tasks[0], self.required),
                             {"audio", "display"})

    def test_derived_scopes_and_pinned_boundaries(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            tasks = [{"id": "A", "scope": ["src/audio/"], "criteria": ["Audio"]},
                     {"id": "B", "scope": ["display.py"], "criteria": ["Display"], "dependencies": ["A"]}]
            task_file = root / "tasks.json"
            task_file.write_text(json.dumps(tasks), encoding="utf-8")
            required = {"A:C1": {}, "B:C1": {}}
            rules = [{"requirement_ids": [r]} for r in required]
            cfg = {"tasks_file": str(task_file), "change_qa": {"mode": "targeted"}}
            rows = impact.derived_mappings(cfg, required, rules)
            self.assertEqual(rows["A:C1"]["paths"], ["src/audio/"])
            self.assertIn("A:C1", rows["B:C1"]["depends_on"])
            files = {"src/audio/a.py": "1", "display.py": "1"}
            changed = dict(files, **{"src/audio/a.py": "2"})
            report = impact.select(cfg, required, rules, files, changed)
            self.assertEqual(report["impacted"], ["A:C1", "B:C1"])
            self.assertTrue(report["fallback"])
            self.assertIsNone(impact.boundary(cfg, rules[0], required, files, "gate"))
            focused = impact.select(cfg, required, rules, files, changed, review=True)
            self.assertTrue(focused["review_scoped"])
            unknown = impact.select(cfg, required, rules, files, dict(files, **{"unknown.py": "1"}), review=True)
            self.assertFalse(unknown["review_scoped"])
            manifest = root / "dependencies.json"
            manifest.write_text(json.dumps({"requirements": {
                "A:C1": {"paths": ["src/audio/"], "complete": True},
                "B:C1": {"paths": ["display.py"], "complete": True}}}), encoding="utf-8")
            cfg["change_qa"]["dependency_manifest"] = {"path": str(manifest),
                "sha256": hashlib.sha256(manifest.read_bytes()).hexdigest()}
            report = impact.select(cfg, required, rules, files, changed)
            self.assertFalse(report["fallback"])
            self.assertEqual(report["mappings"]["A:C1"]["source"], "pinned")
            self.assertIsNotNone(impact.boundary(cfg, rules[1], required, files, "gate"))
            manifest.write_text("{}", encoding="utf-8")
            with self.assertRaises(ValueError):
                impact.select(cfg, required, rules, files, changed)

    def test_boundary_and_retained_proof(self):
        rule = self.rules[1]
        original = impact.boundary(self.cfg, rule, self.required, self.files, "gate")
        self.assertEqual(original, impact.boundary(self.cfg, rule, self.required,
                                                  dict(self.files, **{"audio.py": "b"}), "gate"))
        for files, gate in ((dict(self.files, **{"shared.py": "t"}), "gate"), (self.files, "new gate")):
            self.assertNotEqual(original, impact.boundary(self.cfg, rule, self.required, files, gate))
        changed = dict(self.required, display={"text": "new", "version": "2"})
        self.assertNotEqual(original, impact.boundary(self.cfg, rule, changed, self.files, "gate"))
        proof = {"boundary": original, "candidate": {"id": "old"}, "summary": "original"}
        with patch.object(impact, "previous", return_value={impact.gov.digest(rule): proof}), \
             patch.object(impact, "valid_origin", return_value=True), \
             patch("project_runner.runtime"), patch("project_runner.verify_inventory"):
            cfg = dict(self.cfg, protected_suite={"root": "r", "manifest": "m", "sha256": "h"})
            report = impact.prepare(self.api, cfg, Path("."), {}, self.required, self.rules,
                {"files": self.files}, {"files": dict(self.files, **{"audio.py": "b"}), "id": "new"}, ["audio"], "gate")
            self.assertEqual([c["status"] for c in report["checks"]], ["pending", "carried_forward"])
            self.assertEqual(report["proofs"][impact.gov.digest(rule)]["candidate"], {"id": "old"})
            with patch.object(impact, "valid_origin", return_value=False):
                stale = impact.prepare(self.api, cfg, Path("."), {}, self.required, self.rules,
                    {"files": self.files}, {"files": dict(self.files, **{"audio.py": "b"}), "id": "new"}, ["audio"], "gate")
                self.assertTrue(stale["checks"][1]["selected"])

    def test_restricted_probe_detects_missing_cancellation(self):
        self.cfg["change_qa"].update(probe_commands={"cancel": {"requirement_id": "audio", "argv": ["python", "audio.py"]}})
        proposal = {"requirement_id": "audio", "command_id": "cancel", "field": "output",
                    "operator": "equal", "expected": "cancelled", "reason": "Observe cancellation before completion"}
        compiled = impact.probe_rules(self.cfg, [proposal], self.required)[0]
        def run(output):
            return protected_blackbox.run_suite(".", [compiled["identity"]],
                lambda argv, identity: SimpleNamespace(output=output, exit_code=0), restricted=True,
                sources={compiled["identity"]: compiled["source"]})
        self.assertTrue(run("cancelled").passed)
        self.assertFalse(run("completed").passed)
        self.cfg["change_qa"]["probe_commands"]["cancel"]["negative_control_argv"] = ["python", "mutant.py"]
        controlled = impact.probe_rules(self.cfg, [proposal], self.required)[0]
        for control, expected in (("completed", True), ("cancelled", False)):
            result = protected_blackbox.run_suite(".", [controlled["identity"]],
                lambda argv, identity: SimpleNamespace(output=control if "mutant.py" in argv else "cancelled", exit_code=0),
                restricted=True, sources={controlled["identity"]: controlled["source"]})
            self.assertEqual(result.passed, expected)
        with self.assertRaises(ValueError):
            impact.probe_rules(self.cfg, [dict(proposal, command_id="unknown")], self.required)
        with self.assertRaises(ValueError):
            impact.expand(self.required, [{"id": "unknown", "reason": "A missing integration"}])
        self.assertEqual(impact.expand(self.required, [{"id": "display", "reason": "Shared state integration"}]),
                         {"display": "Shared state integration"})

    def test_equivalent_behavior_workload_executes_fewer_assertions(self):
        self.cfg["change_qa"]["probe_commands"] = {
            r: {"requirement_id": r, "argv": ["python", r + ".py"]} for r in self.required}
        proposals = [{"requirement_id": r, "command_id": r, "field": "output", "operator": "equal",
                      "expected": "ok", "reason": "Observe the feature result"} for r in self.required]
        compiled = impact.probe_rules(self.cfg, proposals, self.required)

        def exercise(indices, broken=False):
            executed = []
            passed = {}
            for i in indices:
                probe = compiled[i]
                def execute(argv, identity):
                    executed.append(identity)
                    return SimpleNamespace(output="wrong" if broken and i == 0 else "ok", exit_code=0)
                result = protected_blackbox.run_suite(".", [probe["identity"]], execute, restricted=True,
                    sources={probe["identity"]: probe["source"]})
                passed[i] = result.passed
            return passed, executed

        selection = self.select(dict(self.files, **{"audio.py": "b"}))
        indices = [c["index"] for c in selection["checks"] if c["selected"]]
        full, full_calls = exercise([0, 1])
        fresh, fresh_calls = exercise(indices)
        self.assertEqual(full, {**{1: full[1]}, **fresh})
        self.assertEqual((len(full_calls), len(fresh_calls)), (2, 1))
        self.assertFalse(exercise(indices, broken=True)[0][0])
        shared = self.select(dict(self.files, **{"shared.py": "t"}))
        self.assertEqual(len(exercise([c["index"] for c in shared["checks"] if c["selected"]])[1]), 2)

    def test_periodic_context_focuses_but_final_keeps_floor(self):
        import qa_oversight
        cfg = dict(self.cfg, mode="project", protected_suite={"checks": self.rules})
        ledger = {"active": self.required, "lifecycle": {"audio": "delivered", "display": "delivered"}}
        q = {"last": {"files": self.files, "checkpoint_count": 0, "checkpoint": {}, "gate": "gate",
                      "definitions_sha256": impact.gov.digest(ledger["active"])},
             "baseline_files": self.files, "baseline": {}, "checkpoints": [], "findings": {}}
        current = {"source_id": "a", "tree_id": "a", "candidate_id": "a",
                   "files": dict(self.files, **{"audio.py": "b"})}
        state = {"decisions": []}
        with patch.object(qa_oversight, "review_gate", return_value="gate"):
            focused = qa_oversight._context(q, ledger, current, ["manual"], state, cfg)
            final = qa_oversight._context(q, ledger, current, ["final"], state, cfg)
        self.assertEqual(set(focused["definitions"]), {"audio"})
        self.assertEqual(set(final["definitions"]), set(self.required))

    def test_modeled_check_counts_and_final_fallback(self):
        # Counts model the same two protected checks, with opaque commands unchanged.
        files = dict(self.files, **{"audio.py": "b"})
        targeted = self.select(files)
        full = self.select(files, force="final release")
        self.assertEqual(sum(c["selected"] for c in targeted["checks"]), 1)
        self.assertEqual(sum(c["selected"] for c in full["checks"]), 2)
        self.assertEqual(full["fallback"], "final release")


if __name__ == "__main__":
    unittest.main()
