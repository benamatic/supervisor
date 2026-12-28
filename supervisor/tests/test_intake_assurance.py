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
