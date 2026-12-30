import unittest
from unittest.mock import patch

from supervisor import intake_assurance as assurance
from supervisor.project_intake import _normalize_target_capabilities


class IntakeAssuranceTests(unittest.TestCase):
    def test_draft_capability_labels_bind_existing_observers(self):
        targets = [{"platform": "any", "capability": "Local Python command-line execution"},
                   {"platform": "web", "capability": "Web browser"},
                   {"platform": "web", "capability": "HTTP API"},
                   {"platform": "windows", "capability": "native"}]
        draft = {"roadmap": [{"outcomes": [{"acceptance": [{"target": t} for t in targets]}]}]}
        _normalize_target_capabilities(draft)
        self.assertEqual([t["capability"] for t in targets], ["cli", "browser", "api", "native"])
        from supervisor.functional_qa import _allowed_local
        self.assertTrue(_allowed_local({"target": targets[0]}, "local_command"))

    def test_window_launch_and_console_targets(self):
        from supervisor.project_intake import _route_window_launches
        from supervisor import final_qa, functional_qa, governance
        text = "Running \x60python panel.py\x60 opens a usable window. Source imports only standard library modules."
        original = dict(id="A", target_key="a", expected=text, target=dict(platform="windows", capability="cli"))
        builds = {"windows":dict(entry="panel.py", provider="windows_python_source")}
        self.assertTrue(final_qa.source_component(original, builds))
        self.assertFalse(final_qa.source_component(dict(original, expected=text.replace("panel", "other")), builds))
        console = dict(original, target=dict(original["target"]), expected=text+" Also check exit code 0.")
        self.assertFalse(final_qa.source_component(console, builds))
        oracle = dict(schema_version=3, criteria=[dict(criterion_id="A", target_key="a",
                      expected_sha256=governance.digest(original), required_observations=[dict(id="effect")])])
        with self.assertRaises(ValueError):
            functional_qa._matching_plans(oracle, original, dict(method="native"), {})
        self.assertTrue(functional_qa._matching_plans(oracle, original, dict(method="native"), {}, inspection=True))
        _route_window_launches(dict(requirements=[dict(acceptance=[original, console])]))
        self.assertEqual(original["target"]["capability"], "native")
        self.assertEqual(original["expected"], text)
        self.assertTrue(final_qa.source_component(original, builds))
        self.assertEqual(console["target"]["capability"], "cli")

    def test_independent_validation_states_before_approval(self):
        from supervisor.project_intake import _check_desktop_branches
        def case(cid, expected):
            return dict(id=cid, expected=expected, target=dict(platform="windows", capability="native"))
        rows = [case("A", "With an existing record, reject both malformed and empty input with \x60Invalid\x60. "
                          "With no prior record, repeat the same attempts.")]
        draft = dict(requirements=[dict(id="R", acceptance=rows)])
        payload = {}
        with self.assertRaisesRegex(ValueError, "Separate independent"):
            _check_desktop_branches(draft, payload)
        rows[:] = [case("A", "With a saved record, reject empty input with \x60Invalid\x60.")]
        with self.assertRaisesRegex(ValueError, "lost"):
            _check_desktop_branches(draft, payload)
        rows.extend([case("B", "With no prior record, reject empty input with \x60Invalid\x60."),
                     case("C", "With no prior record, reject malformed input with \x60Invalid\x60."),
                     case("D", "With a saved record, reject malformed input with \x60Invalid\x60."),
                     case("E", "After saving, switch to a fresh user and check both states on return to the first user."),
                     case("F", "After saving, reject both empty and malformed inputs without changing data.")])
        _check_desktop_branches(draft, payload)

    def test_simple_and_risky_requests(self):
        contract = {"objective": "Print a greeting", "roadmap": []}
        with patch.object(assurance.cc, "required_criteria", return_value=[]):
            self.assertEqual(assurance.risk_factors(contract, "Install a CLI"), [])
            self.assertIn("data evolution or persistence", assurance.risk_factors(
                contract, "A durable database API with permissions"))

    def test_coverage_rejects_missing_and_unrelated_scope(self):
        contract = {"roadmap": [{"outcomes": [{"id": "O1"}, {"id": "O2"}]}]}
        entries = [{"source_ref_or_request_excerpt": "request"}]
        record = {"schema_version": 1, "scope_digest": "hash", "entries": [
            {"source_ref_or_request_excerpt": "request", "outcome_ids": ["O1"],
             "criterion_ids": ["C1"], "disposition": "covered", "justification": "Observed effect"}]}
        with patch.object(assurance, "scope_digest", return_value="hash"), patch.object(
                assurance.cc, "required_criteria", return_value=[{"id": "C1", "outcome_id": "O1"}]):
            assurance.validate_coverage(record, contract, entries)
            record["entries"][0]["outcome_ids"] = ["O2"]
            with self.assertRaises(ValueError):
                assurance.validate_coverage(record, contract, entries)
            record["entries"] = []
            with self.assertRaises(ValueError):
                assurance.validate_coverage(record, contract, entries)


if __name__ == "__main__":
    unittest.main()
