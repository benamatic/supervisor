"""One disposable local account with two browser workspaces. No external engines."""
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from supervisor import local_service as ls, onboarding_queue as lane, project_intake as pi, service_web as web
from supervisor.tests.test_onboarding_review import intake_draft


class QueueTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(self.base)))
        self.spawn = self.enterContext(patch.object(ls, "detached", return_value=SimpleNamespace(pid=os.getpid())))
        self.roots = []
        for name in ("a", "b"):
            anchor = self.base / name
            anchor.mkdir()
            self.roots.append(ls.control(anchor))

    def add(self, index, auto=False, independent_qa=False, objective=None):
        root = self.roots[index]
        key = str(index+1)*32
        label = ["Flute exercises", "Rail schedules"][index]
        upload = lane.upload(root, key, "brief.txt", label.encode())
        result = web.mutate(None, root, "queue-submit", dict(session_id=key, auto=auto, independent_qa=independent_qa, project_name=label,
                            objective=objective or label, attachments=[dict(attachment_id=upload)]))
        return result, upload

    def test_direct_submit_advances_approved_head_without_dashboard(self):
        first, second = self.roots
        iid = "a"*32
        ls.write(lane._path(first), [lane._item(self.base/"a", iid, "first")])
        ls.write(first/"agency/intakes"/iid/"intake.json", {"phase":"approved"})
        with patch.object(pi,"submit",return_value={"phase":"review"}) as submit:
            result = lane.submit_direct(self.base/"b",dict(project_name="second",objective="second"))
        self.assertEqual(result["phase"],"review")
        self.assertEqual(submit.call_args.args[0],second)
        self.spawn.assert_not_called()

    def test_approval_follows_job_after_queue_advances(self):
        from supervisor.tests.test_engineering_plan import definition, agent_review
        first, _ = self.add(0)
        second, _ = self.add(1)
        browser = self.roots[0]
        source = Path(first["source"])
        iid = first["intake_id"]

        def model(prompt, data, schema, **kwargs):
            if "scope_digest" in data:
                return agent_review(data["contract"], data["source_ids"], [])
            return definition()

        with patch.object(pi.adoption, "codex_request", side_effect=model):
            ls.worker(source, first["id"])
        view = web.get(None, browser, "/api/onboarding")
        workspace = view["queue"][0]["workspace"]
        self.assertEqual(workspace, Path(first["control"]).name)
        job = ls.start_job(source, dict(intake_id=iid, sha256=view["intake"]["current_review_sha256"]),
                           operation="approve")
        url = f"/api/approval-status?workspace={workspace}&intake={iid}&job={job['id']}"
        self.assertEqual(web.get(None, browser, url), {"state": "starting"})
        with patch.object(ls, "lifecycle", return_value={"state": "started"}):
            ls.worker(source, job["id"])
        lane.pump(browser)
        self.assertEqual(lane.view(browser)["queue"][0]["intake_id"], second["intake_id"])
        self.assertEqual(web.get(None, browser, url), {"state": "completed"})
        for wrong in [url.replace(iid, second["intake_id"]), url.replace(job["id"], first["id"]),
                      url.replace(workspace, "..")]:
            with self.assertRaises(ValueError):
                web.get(None, browser, wrong)

    def test_fifo_isolated_drafts_and_revision_boundaries(self):
        first, upload = self.add(0)
        second, _ = self.add(1)
        a,b = self.roots
        self.assertEqual(self.spawn.call_count, 1)
        self.assertEqual(second["state"], "queued")
        self.assertEqual(web.get(None,a,"/api/onboarding")["queue"], lane.view(b)["queue"])
        self.assertNotEqual(first["control"], second["control"])
        self.assertFalse((Path(second["control"])/"agency/uploads"/upload).exists())
        self.assertFalse((Path(second["control"])/"agency/current-intake.json").exists())
        self.assertNotEqual(first["intake_id"],second["intake_id"])
        with self.assertRaises(ValueError):
            lane.active(a, second["intake_id"])
        def model(prompt, context, *args, **kw):
            draft = intake_draft()
            draft["requirements"] = draft["requirements"][:1]
            self.assertIsNone(context["prior_contract"])
            self.assertEqual(len(context["conversation"]), 1)
            return draft
        with patch.object(pi.adoption,"codex_request", side_effect=model) as agent:
            ls.worker(Path(first["source"]),first["id"])
            self.assertEqual(lane.view(a)["intake"]["phase"], "review")
            lane.pump(b)
            self.assertEqual(self.spawn.call_count,1)
            # Simulate an already approved checkpoint. Never launch a project.
            state = pi.intake_dir(Path(first["control"]))/"intake.json"
            ls.write(state,dict(ls.read(state), phase="approved"))
            lane.pump(a)
            lane.pump(b)
            self.assertEqual(self.spawn.call_count,2)
            ls.worker(Path(second["source"]),second["id"])
            self.assertEqual(agent.call_count,2)
            status = lane.view(b)
            self.assertEqual(status["intake"]["project_name"],"Rail schedules")
            self.assertNotIn("Flute exercises",json.dumps(status))
            self.assertNotIn(first["intake_id"],json.dumps(status))
            self.assertEqual(len(status["jobs"]),1)
            with self.assertRaises(ValueError):
                lane.active(a,first["intake_id"])
            with self.assertRaises(ValueError):
                lane.upload(b,"2"*32,"other.txt",b"x")

    def questions(self, safe):
        first,_ = self.add(0, auto=True)
        self.add(1)
        draft = intake_draft()
        draft["requirements"] = draft["requirements"][:1]
        draft["unknowns"] = [dict(description="Choose a rhythm", consequential=True)]
        options = dict(Q1=dict(question="Which rhythm?", recommended="Waltz", reason="Dance",
                               alternatives=["Tango"], planning_only=safe))
        with patch.object(pi.adoption, "codex_request", side_effect=[draft,options]):
            ls.worker(Path(first["source"]),first["id"])
        self.assertEqual(lane.view(self.roots[0])["intake"]["phase"], "clarification")
        return first

    def test_auto_one_checked_proposal_isolated(self):
        first = self.questions(True)
        a,b = self.roots
        self.assertFalse(lane.view(b)["queue"][1]["auto"])
        lane.pump(a)
        lane.pump(b)
        self.assertEqual(self.spawn.call_count,2)
        view = lane.view(b)
        self.assertTrue(view["queue"][0]["auto"])
        job = view["jobs"][0]
        self.assertEqual(job["operation"],"auto-plan")
        def model(prompt, context, *args, **kw):
            self.assertEqual(context["draft_preferences"][0]["preference"],"Waltz")
            self.assertEqual(len(context["conversation"]),1)
            draft = intake_draft()
            draft["requirements"] = draft["requirements"][:1]
            draft["authority"]["editable_paths"] = ["forbidden"]
            return draft
        with patch.object(pi.adoption,"codex_request",side_effect=model):
            ls.worker(Path(first["source"]),job["id"])
        lane.pump(a)
        status = lane.view(a)
        self.assertEqual(status["jobs"][0]["state"],"completed",status["jobs"][0].get("error"))
        current = status["intake"]
        self.assertEqual(current["phase"],"review")
        self.assertFalse(current["approval_path"])
        self.assertEqual(len(status["queue"]),2)
        self.assertEqual(current["auto_answers"][0]["preference"],"Waltz")
        path = pi._revision(Path(first["control"]), current["current_review_sha256"])
        original = pi._revision(Path(first["control"]),view["intake"]["current_review_sha256"])
        self.assertEqual(ls.read(path/"contract.json")["authority"],ls.read(original/"contract.json")["authority"])

    def test_auto_withholds_consent_and_can_be_disabled(self):
        first = self.questions(False)
        a,b = self.roots
        data = dict(intake_id=first["intake_id"], enabled=False)
        web.mutate(None,b,"queue-auto",data)
        lane.pump(a)
        self.assertFalse(lane.view(a)["queue"][0]["notice"])
        web.mutate(None,b,"queue-auto",dict(data,enabled=True))
        lane.pump(a)
        view = lane.view(b)
        self.assertEqual(self.spawn.call_count,2)
        def plan(prompt, context, *args, **kwargs):
            self.assertIn("No permission granted", context["draft_preferences"][0]["preference"])
            draft = intake_draft()
            draft["requirements"] = draft["requirements"][:1]
            draft["authority"]["external_actions"] = [{"operation":"publish","target":"outside"}]
            return draft
        with patch.object(pi.adoption,"codex_request",side_effect=plan):
            ls.worker(Path(first["source"]),view["jobs"][0]["id"])
        lane.pump(b)
        reviewed = lane.view(b)["intake"]
        self.assertEqual(reviewed["phase"],"review")
        path = pi._revision(Path(first["control"]),reviewed["current_review_sha256"])
        self.assertEqual(ls.read(path/"contract.json")["authority"]["external_actions"],[])
        self.assertFalse(reviewed["approval_path"])
        with self.assertRaises(ValueError):
            web.mutate(None,b,"queue-auto",dict(data,enabled="true"))

    def test_auto_second_round_stops_at_owner(self):
        first = self.questions(True)
        a,b = self.roots
        def followup(prompt, context, *args, **kwargs):
            if "questions" in context:
                return {"Q1":dict(question="Who leads?",recommended="Viola",alternatives=["Piano"],
                                  reason="Warm tone",planning_only=True)}
            self.assertEqual(len(context["conversation"]),1)
            d = intake_draft()
            d["requirements"] = d["requirements"][:1]
            if len(context["draft_preferences"]) == 1:
                d["unknowns"] = [dict(description="Who leads?",consequential=True)]
            return d
        for root in (a,b):
            lane.pump(root)
            job = lane.view(root)["jobs"][0]
            self.assertEqual(job["state"],"starting")
            with patch.object(pi.adoption,"codex_request",side_effect=followup):
                ls.worker(Path(first["source"]),job["id"])
        lane.pump(a)
        status = lane.view(b)
        self.assertEqual(status["intake"]["phase"],"review")
        self.assertEqual([q["preference"] for q in status["intake"]["auto_answers"]], ["Waltz","Viola"])
        self.assertEqual(len(status["queue"]),2)
        self.assertFalse(status["queue"][0]["auto"])
        self.assertFalse(status["intake"]["approval_path"])

    def test_auto_repeat_cannot_loop_or_approve(self):
        first = self.questions(True)
        a,b = self.roots
        lane.pump(a)
        job = lane.view(b)["jobs"][0]
        d = intake_draft()
        d["requirements"] = d["requirements"][:1]
        d["unknowns"] = [dict(description="Choose a rhythm",consequential=True)]
        with patch.object(pi.adoption,"codex_request",side_effect=[d,ValueError("Unavailable")]):
            ls.worker(Path(first["source"]),job["id"])
        lane.pump(a)
        lane.pump(b)
        view = lane.view(b)
        self.assertEqual(view["intake"]["phase"],"clarification")
        self.assertFalse(view["queue"][0]["auto"])
        self.assertIn("repeated",view["queue"][0]["notice"])
        self.assertEqual(self.spawn.call_count,2)

    def test_auto_same_pass_form_correction_preserves_intelligence(self):
        from supervisor.tests.test_onboarding_review import agent_review
        first,_ = self.add(0,auto=True,independent_qa=True)
        a,b = self.roots
        seen = []
        def model(prompt, context, schema, **kwargs):
            if "scope_digest" not in context:
                d = intake_draft()
                d["authority"] = dict(planning_only_quote=None)
                d["requirements"][0]["acceptance"][0].update(
                    target={"platform":"windows","capability":"native"})
                return d
            seen.append(context["scope_digest"])
            if len(seen)==1:
                return dict(findings=[],coverage=None,criteria=None)
            self.assertIn("form_error",context)
            return agent_review(context["contract"],context["source_ids"],[])
        with patch.object(pi.adoption,"codex_request",side_effect=model):
            ls.worker(Path(first["source"]),first["id"])
        view = lane.view(b)
        self.assertEqual(len(seen),2)
        self.assertEqual(seen[0],seen[1])
        self.assertEqual(view["intake"]["phase"],"review",view["intake"].get("error"))
        self.assertFalse(view["intake"]["planning_only"])
        self.assertFalse(view["intake"]["approval_path"])
        self.assertTrue(view["intake"]["independent_qa"])
        self.assertTrue(view["intake"]["summary"]["authority"]["local_execution"])
        scope = ls.read(pi._revision(Path(first["control"]),view["intake"]["current_review_sha256"])/"contract.json")
        pi.intake_assurance.verify(scope)
        self.assertEqual(len(scope["requirements"]),len(intake_draft()["requirements"]))
        self.assertEqual(view["intake"]["summary"]["outcomes"], [o["outcome"] for o in scope["requirements"]])

    def test_plan_only_needs_explicit_new_review(self):
        restriction = "Only prepare a plan"
        first,_ = self.add(0, objective=restriction + " for flute exercises")
        control = Path(first["control"])
        a,b = self.roots
        d = intake_draft()
        d["requirements"] = d["requirements"][:1]
        del d["authority"]["local_execution"]
        d["authority"]["planning_only_quote"] = restriction
        with patch.object(pi.adoption,"codex_request",return_value=d):
            ls.worker(Path(first["source"]),first["id"])
        old = lane.view(a)["intake"]
        self.assertTrue(old["planning_only"])
        digest = old["current_review_sha256"]
        with self.assertRaisesRegex(ValueError,"Local execution is excluded"):
            web.mutate(Path(first["source"]),control,"approve",dict(intake_id=first["intake_id"],sha256=digest))
        self.assertEqual(self.spawn.call_count,1)
        with self.assertRaisesRegex(ValueError,"excludes local"):
            pi.approve(control,first["intake_id"],digest)
        with self.assertRaises(ValueError):
            pi.request_local_plan(control,first["intake_id"],"f"*64)
        data = dict(intake_id=first["intake_id"],reviewed_sha256=digest)
        job = web.mutate(Path(first["source"]),control,"local-plan",data)
        ls.worker(Path(first["source"]),job["id"])
        current = lane.view(b)["intake"]
        self.assertEqual(current["phase"],"review",current.get("error"))
        self.assertFalse(current["planning_only"])
        self.assertNotEqual(digest,current["current_review_sha256"])
        self.assertFalse(current["approval_path"])
        self.assertFalse((pi.intake_dir(control)/"approval.json").exists())
        with self.assertRaisesRegex(ValueError,"Stale"):
            pi.approve(control,first["intake_id"],digest)

        approved = pi.approve(control,first["intake_id"],current["current_review_sha256"])
        self.assertEqual(approved["state"],"approved")
        self.assertTrue(approved["start_required"])
        self.assertEqual(approved["admission"]["contract_sha256"],current["current_review_sha256"])

    def test_busy_state_file_replaces_only_after_reader_releases(self):
        state = self.base / "state.json"
        ls.write(state, {"state": "starting"})
        busy = PermissionError("busy")
        busy.winerror = 5
        replace = os.replace
        def contend(tmp, dest):
            self.assertEqual(ls.read(dest), {"state": "starting"})
            if move.call_count == 1:
                raise busy
            replace(tmp, dest)
        with patch.object(os, "replace", side_effect=contend) as move:
            ls.write(state, {"state": "running"})
            self.assertEqual(move.call_count, 2)
            self.assertEqual(move.call_args_list[0], move.call_args_list[1])
        with patch.object(ls.time, "sleep"), patch.object(os, "replace", side_effect=busy) as move:
            with self.assertRaises(PermissionError):
                ls.write(state, {"state": "completed"})
            self.assertLessEqual(move.call_count, 6)
            move.reset_mock()
            move.side_effect = PermissionError("policy")
            with self.assertRaises(PermissionError):
                ls.write(state, {"state": "completed"})
            move.assert_called_once()
        self.assertEqual(ls.read(state), {"state": "running"})
        self.assertEqual(list(self.base.glob("state.json.*")), [])

    def test_interrupted_approval_set_aside_preserves_review(self):
        first, _ = self.add(0)
        source = Path(first["source"])
        target, browser = Path(first["control"]), self.roots[1]
        iid = first["intake_id"]
        with patch.object(pi.adoption, "codex_request", return_value=intake_draft()):
            ls.worker(source, first["id"])
        def view():
            return web.get(None, browser, "/api/onboarding")
        def aside():
            return web.mutate(None, browser, "queue-set-aside", dict(intake_id=iid))
        state = view()["intake"]
        self.assertEqual(state["phase"], "review")
        digest = state["current_review_sha256"]
        directory = pi.intake_dir(target)
        snapshot = (directory / "intake.json").read_bytes()
        with self.assertRaises(ValueError):
            aside()
        job = ls.start_job(source, dict(intake_id=iid, sha256=digest), operation="approve")
        with self.assertRaises(ValueError):
            aside()
        folder = target / "local-jobs" / job["id"]
        # The worker exits before it can publish a PID. Let the normal monitor reconcile it.
        with patch.object(ls.time, "time", return_value=job["created"] + 31):
            lane.pump(browser)
        self.assertEqual(ls.job_status(source, job["id"])["state"], "interrupted")
        approve = directory / "approval.json"
        ls.write(approve, {})
        with self.assertRaises(ValueError):
            aside()
        approve.unlink()
        request = ls.read(folder / "request.json")
        ls.write(folder / "request.json", dict(request, data=dict(intake_id=iid, sha256="0"*64)))
        with self.assertRaises(ValueError):
            aside()
        ls.write(folder / "request.json", request)
        self.assertTrue(view()["can_set_aside"])
        self.assertEqual(aside()["state"], "set aside")
        self.assertFalse(view()["queue"])
        self.assertEqual((directory / "intake.json").read_bytes(), snapshot)
        self.assertFalse(approve.exists())
        self.assertEqual(ls.job_status(source, job["id"])["state"], "interrupted")

    def test_failed_task_keeps_place_until_explicitly_set_aside(self):
        first,_ = self.add(0)
        second,_ = self.add(1)
        with patch.object(pi.adoption,"codex_request",side_effect=ValueError("Stopped")):
            ls.worker(Path(first["source"]),first["id"])
        a,b = self.roots
        lane.pump(a)
        self.assertEqual(len(lane.view(b)["queue"]),2)
        lane.set_aside(b,first["intake_id"])
        self.assertEqual(lane.view(a)["queue"][0]["intake_id"],second["intake_id"])
        self.assertTrue(pi.intake_dir(Path(first["control"])).exists())
