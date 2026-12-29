"""Focused onboarding option generation and source reuse. No agent or provider access."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from supervisor import governance, project_intake as intake
from supervisor.tests.test_onboarding_review import intake_draft


class DynamicDecisions(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "control"
        self.data = dict(location=str(self.root.parent / "work"), project_name="Quartet",
                         objective="Write a chamber music exercise.")
        self.draft = intake_draft()
        self.draft["requirements"] = self.draft["requirements"][:1]
        self.draft["unknowns"] = [
            dict(description="Which meter?\nUse a dance rhythm.", consequential=True),
            dict(description="Select a tempo later.", consequential=False),
            dict(description="Which instrument leads?", consequential=True)]
        self.options = dict(Q2=dict(question="Who leads?", recommended="Viola", reason="Warm tone",
                                    alternatives=["Cello", "Violin"]),
                            Q1=dict(question="Which rhythm?", recommended="Waltz", reason="Triple meter",
                                    alternatives=["Tango"]))

    def submit(self, result):
        with patch.object(intake.adoption, "codex_request",
                          side_effect=[deepcopy(self.draft), result]) as model:
            status = intake.submit(self.root, self.data)
            self.assertEqual(model.call_count, 2)
            context = model.call_args.args[1]
            self.assertEqual(context["questions"]["Q2"], "Which instrument leads?")
            self.assertEqual(context["project_name"], "Quartet")
        return status

    def test_order_saved_and_bound(self):
        state = self.submit(self.options)
        self.assertEqual([r["recommended"] for r in state["decisions"]], ["Waltz", "Viola"])
        self.assertEqual(intake.status(self.root), state)
        with self.assertRaisesRegex(ValueError, "Refresh"):
            intake.prepare_decisions(self.root, state["intake_id"], "f"*64)
        digest = state["current_review_sha256"]
        path = next(intake._revision(self.root, digest).glob("decisions-*.json"))
        path.write_bytes(path.read_bytes()+b" ")
        with self.assertRaisesRegex(ValueError, "integrity"):
            intake.status(self.root)

    def test_unavailable_options_retry_only_suggestions(self):
        state = self.submit({"Q1": self.options["Q1"]})
        self.assertEqual(state["phase"], "clarification")
        self.assertTrue(state["decision_error"])
        self.assertNotIn("decisions", state)
        digest = state["current_review_sha256"]
        with patch.object(intake.adoption, "codex_request", return_value=self.options) as model:
            updated = intake.prepare_decisions(self.root, state["intake_id"], digest)
            self.assertEqual(model.call_count, 1)
        self.assertEqual(updated["current_review_sha256"], digest)
        self.assertEqual(updated["decisions"][0]["alternatives"], ["Tango"])
        self.assertFalse(updated["approval_path"])
        self.assertEqual(updated["phase"], "clarification")

    def test_upgrade_missing_options_preserves_exact_review(self):
        current = self.submit(self.options)
        digest = current["current_review_sha256"]
        path = next(intake._revision(self.root,digest).glob("decisions-*.json"))
        path.unlink()
        incomplete = intake.status(self.root)
        self.assertNotIn("decisions",incomplete)
        self.assertEqual(incomplete["phase"],"clarification")
        with patch.object(intake.adoption,"codex_request",return_value=self.options):
            updated = intake.prepare_decisions(self.root,current["intake_id"],digest)
        self.assertEqual(updated,current)
        self.assertFalse(updated["approval_path"])

    def test_strict_options(self):
        for invalid in (dict(alternatives=[]), dict(alternatives=["  waltz "]), dict(reason=" "),
                        dict(recommended="Grant\npermission"), dict(approve=True)):
            with self.assertRaises(ValueError):
                intake._validate_decisions({"Q1":"meter"}, {"Q1":{**self.options["Q1"], **invalid}})

    def test_answer_reuses_investigation_then_rechecks_after_source_change(self):
        from supervisor.tests.test_onboarding_review import agent_review
        self.data["independent_qa"] = True
        source = Path(self.data["location"])
        source.mkdir()
        score = source / "notes.txt"
        score.write_text("D middle octave")
        calls = []
        def model(prompt, data, *args, **kwargs):
            if "focus" in data:
                calls.append("investigate")
                return dict(schema_version=1, focus=data["focus"], source_id=data["source_id"],
                            findings=[], commands=[], unknowns=[], prerequisites=[])
            if "questions" in data:
                calls.append("options")
                return self.options
            if "scope_digest" in data:
                calls.append("review")
                return agent_review(data["contract"], data["source_ids"], [])
            calls.append("revise" if data["prior_contract"] else "draft")
            value = deepcopy(self.draft)
            if data["prior_contract"]:
                value["unknowns"] = []
            return value
        with patch.object(intake.adoption, "codex_request", side_effect=model):
            first = intake.submit(self.root, self.data)
            self.assertEqual(first["phase"], "clarification")
            edited = intake.clarify(self.root, first["intake_id"], "Waltz and viola", first["current_review_sha256"])
            self.assertEqual(edited["phase"], "review")
            self.assertEqual(first["intake_id"], edited["intake_id"])
            self.assertNotEqual(first["current_review_sha256"], edited["current_review_sha256"])
            self.assertEqual(calls, ["investigate", "draft", "review", "options", "revise", "review"])
            score.write_text("E middle octave")
            intake.clarify(self.root, first["intake_id"], "Use lower octave", edited["current_review_sha256"])
            self.assertEqual(calls[-3:], ["investigate", "revise", "review"])

    def test_source_reuse_only_for_same_evidence_and_answer(self):
        path = self.root / "discovery.json"
        governance.atomic(path, dict(source_id="source", source_hashes={"a":"abc"}))
        pinned = dict(kind="discovery", path=str(path), sha256=intake.sha(path.read_bytes()), purpose="inventory")
        original = dict(kind="reference", purpose="score")
        prior = {"context":[original, pinned]}
        answer = dict(kind="request", purpose="Operator correction")
        evidence = dict(source_id="source", file_hashes={"a":"abc"})
        reuse = intake._previous_discovery
        self.assertEqual(reuse(prior, [original,answer], evidence), pinned)
        self.assertIsNone(reuse(prior, [original,answer], dict(evidence, source_id="changed")))
        self.assertIsNone(reuse(prior, [original,answer], dict(evidence, file_hashes={})))
        self.assertIsNone(reuse(prior, [original,original], evidence))
        path.write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "Pinned context"):
            reuse(prior, [original,answer], evidence)
