"""Synthetic, read-only projection checks for a running sprint."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import governance
from dashboard_data import SnapshotReader
from supervisor.sprint_runtime import file_ref
from supervisor.supervisor_feed import position


class FeedTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.profile = self.root/"profile.json"
        governance.atomic(self.profile, dict(profile_version=2,state_dir=str(self.root)))
        self.view = dict(project_id="P",contract_sha256="owner",active_sprint_id="S2",
            roadmap=[dict(id="S1",goal="Plan",outcomes=[]),dict(id="S2",goal="Build editor",outcomes=[{},{}])],
            sprints=dict(S1=dict(disposition="accepted",strategy="normal"),
                         S2=dict(disposition="repair",strategy="split",assignments=["a1"],
                                 outcome_dispositions={"O1":"implemented"},progress={"break_fix_rounds":2})),
            criterion_projection=[],active=dict(assignment_id="a2",kind="qa",phase="running"),
            status="running",processed_results={})
        self.reader = SnapshotReader(self.profile)

    def add(self,n,role):
        folder = self.root/"runs"/f"cycle-{n:06d}-demo"
        folder.mkdir(parents=True)
        binding = dict(assignment_id="a"+str(n),department=role,project_id="P",contract_sha256="owner",
                       operation_id="op",sprint_id="S2",purpose="sprint",created_at="2026-01-01T00:00:00Z")
        governance.atomic(folder/"assignment.json",binding)
        governance.atomic(folder/"department-assignment.json",dict(binding,
            binding_ref=file_ref(folder/"assignment.json"),instruction=dict(message="Fix save"),
            sprint=dict(goal="Build editor"), criteria=[dict(expected="Save a file")]))
        return folder

    def snapshot(self):
        governance.atomic(self.root/"state.json",self.view)
        with patch("supervisor.completion.project_status",return_value=self.view):
            return self.reader.snapshot()

    def test_live_and_bound_history(self):
        folder=self.add(1,"engineering")
        self.add(2,"qa")
        report=dict(assignment_id="a1",status="ready",summary="Saved. token=hidden123",private="unpublished")
        self.view["processed_results"]["a1"]=dict(digest=governance.digest(report),disposition="ready")
        governance.atomic(folder/"department-result.json",report)
        snap=self.snapshot()
        card=snap["sprint_position"]
        self.assertEqual((card["number"],card["accepted"],card["implemented"],card["repairs"]),(2,1,1,2))
        self.assertEqual(card["department"],"Independent QA")
        messages=snap["agent_history"]
        self.assertEqual(messages[1]["status"],"waiting")
        self.assertEqual(messages[1]["request"],"Save a file")
        self.assertIn("Saved.",messages[0]["reply"])
        self.assertNotIn("hidden123",json.dumps(messages))
        self.assertNotIn("unpublished",json.dumps(messages))
        governance.atomic(folder/"department-result.json",dict(report,summary="Untrusted edit"))
        self.assertNotIn("reply",self.snapshot()["agent_history"][0])

    def test_current_blocker_keeps_only_bound_request(self):
        folder = self.add(3, "engineering")
        governance.atomic(folder/"department-result.json", dict(assignment_id="a3", summary="Unverified success"))
        self.view.update(active=None, status="blocked", blocker=dict(
            assignment_id="a3", department="engineering", reason="Evidence rejected"))
        item, = self.snapshot()["agent_history"]
        self.assertEqual((item["status"], item["notice"]), ("blocked", "Evidence rejected"))
        self.assertIn("Fix save", item["request"])
        self.assertNotIn("reply", item)
        self.view["blocker"]["assignment_id"] = "other"
        self.assertEqual(self.snapshot()["agent_history"], [])

    def test_chat_archive_uses_same_receipts_as_recent_exchanges(self):
        folder = self.add(1, "engineering")
        self.add(2, "qa")
        report = dict(assignment_id="a1", summary="Done", status="candidate_ready")
        self.view["processed_results"]["a1"] = dict(digest=governance.digest(report), disposition="candidate_ready")
        governance.atomic(folder/"department-result.json", report)
        with patch("dashboard_data.HISTORY_LIMIT", 1):
            self.assertEqual(len(self.snapshot()["agent_history"]), 1)
            history, incomplete = self.reader.older_exchanges()
            self.assertFalse(incomplete)
            self.assertEqual(history[0]["reply"], "Done")
            governance.atomic(folder/"department-result.json", dict(report, summary="Altered"))
            self.assertNotIn("reply", self.reader.older_exchanges()[0][0])

    def test_prompt_scope_revision_runtime_and_reset(self):
        from supervisor import department_prompts as prompts
        from engine_settings import RevisionConflict
        from types import SimpleNamespace
        cfg = dict(project_id="P", state_dir=str(self.root))
        other = dict(cfg, project_id="other")
        before = prompts.view(cfg)
        self.assertEqual(len(before["functions"]), 9)
        for row in before["functions"]:
            self.assertTrue(row["default"].strip())
        key = "engineering_result"
        request = dict(revision=before["revision"], key=key, text="Check accessibility first.")
        prompts.save(cfg, request)
        self.assertIn(request["text"], prompts.for_call(SimpleNamespace(config=cfg), key))
        self.assertEqual(prompts.default(key), prompts.for_call(SimpleNamespace(config=other), key))
        self.assertEqual(prompts.default("qa_walk"), prompts.for_call(SimpleNamespace(config=cfg), "qa_walk"))
        with self.assertRaises(RevisionConflict):
            prompts.save(cfg, request)
        with self.assertRaises(RevisionConflict):
            prompts.save(other, request)
        for bad in (dict(key="../escape"), dict(text="  "), dict(text="x"*(prompts.LIMIT+1))):
            with self.assertRaises(ValueError):
                prompts.save(cfg, dict(request, **bad))
        prompts.save(cfg, dict(request, text=None, revision=prompts.view(cfg)["revision"]))
        self.assertEqual(before, prompts.view(cfg))

    def test_next_and_final(self):
        self.view.update(active=None,active_sprint_id=None)
        self.assertTrue(position(self.view,self.view)["upcoming"])
        self.view["sprints"]["S2"]["disposition"]="accepted"
        self.assertTrue(position(self.view,self.view)["final"])
        self.assertIsNone(position({},{}))

    def test_intake_excerpts(self):
        from supervisor.supervisor_feed import intake_history
        from supervisor.intake_assurance import scope_digest
        iid = "a"*32
        folder = self.root/"agency/intakes"/iid
        folder.mkdir(parents=True)
        governance.atomic(self.root/"agency/current-intake.json",dict(intake_id=iid))
        governance.atomic(folder/"intake.json",dict(intake_id=iid,objective="Make an editor"))
        from supervisor.tests.test_continuation_core import contract
        draft = contract()
        digest = scope_digest(draft)
        (folder/"assurance-drafts"/digest).mkdir(parents=True)
        governance.atomic(folder/"assurance-drafts"/digest/"contract.json",draft)
        (folder/"assurance-reviews").mkdir()
        review = dict(scope_digest=digest,findings=[dict(id="D1",invariant="Keep unsaved work")])
        governance.atomic(folder/"assurance-reviews"/(governance.digest(review)+".json"),review)
        governance.atomic(folder/"assurance-rejection-1.json",dict(contract_sha256=digest))
        messages = intake_history(self.root)
        self.assertEqual([m["status"] for m in messages],["draft","review rejected"])
        self.assertIn("Keep unsaved work",messages[-1]["reply"])

    def test_foreign_record(self):
        folder=self.add(2,"qa")
        self.view["contract_sha256"]="different"
        self.assertEqual(self.snapshot()["agent_history"],[])
