"""Disposable workflow with scripted model boundaries. No provider or installation."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from supervisor import engineering_flow as flow, workflow_design, completion, engineering_plan as plan, project_contract as cc
from supervisor import project_intake as intake, sprint_loop as loop, sprint_state
from supervisor.tests.test_onboarding_review import agent_review


def definition():
    return dict(schema_version=2, objective="Print a greeting", project=dict(
        current_state="Empty", name="Greeting", mode="new", qa_policy="final_with_disclosed_gaps"),
        authority=dict(local_execution=True), requirements=[
            dict(id="R1", outcome="Greet users", acceptance=[
                dict(id="hello", expected="Print Hello"),
                dict(id="exit", expected="Exit successfully")])])


def proposal():
    return dict(units=[
        dict(id="first", goal="Run greeting", depends_on=[], criterion_ids=["hello"]),
        dict(id="second", goal="Check exit", depends_on=["first"], criterion_ids=["exit"])])


class PlanningTests(unittest.TestCase):
    def test_allocation_is_closed(self):
        scope = definition()
        for change in [dict(criterion_ids=["hello"]), dict(criterion_ids=["other"]),
                       dict(depends_on=["second"]), dict(id="first"), dict(authority={})]:
            bad = proposal()
            bad["units"][1].update(change)
            with self.assertRaises(ValueError):
                plan.materialize(scope, bad)
        with self.assertRaisesRegex(ValueError, "Missing"):
            plan.materialize(scope, dict(units=proposal()["units"][:1]))
        with self.assertRaises(ValueError):
            cc.validate_contract(dict(scope, roadmap=[]))
        with self.assertRaises(ValueError):
            plan.validate_team(dict(plan.DEFAULT_TEAM, workflow=list(reversed(plan.DEFAULT_TEAM["workflow"]))))

    def test_methodology_and_bounded_handoffs(self):
        import engine_settings
        from supervisor import engineering
        team = deepcopy(plan.DEFAULT_TEAM)
        team["methodology"] = "Test first"
        team["workflow"].insert(0, dict(phase="research", role="Researcher", responsibility="Find reuse"))
        team["workflow"].insert(2, dict(phase="advise", role="Architect", responsibility="Check boundaries"))
        team["workflow"].append(dict(phase="review", role="Reviewer", responsibility="Inspect changes"))
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            settings = engine_settings.read_settings(root)
            engine_settings.update_settings(root, settings, intake.governance.digest(settings))
            engine_settings.update_workflow(root, team, engine_settings.workflow_view(root)["revision"])
            self.assertEqual(plan.selected_team(dict(engine_settings_root=str(root))), team)
            self.assertEqual(set(cc.read_json(root / "engine-settings.json")), {"default", "areas"})
        assignment = dict(team=team, contract=definition(), schema_version=1, assignment_id="test",
                          project_id="P", contract_sha256="a"*64, operation_id="plan", sprint_id=None,
                          candidate_manifest_sha256=None)
        calls = []

        def invoke(role, schema, prompt, task):
            self.assertIn("Test first", prompt)
            calls.append(schema)
            if schema == "engineering_advice":
                return dict(note="Check exit status", changes_requested=True)
            self.assertEqual(task["handoffs"][0]["role"], "Researcher")
            if len(calls) == 2:
                return dict(units=proposal()["units"][:1])
            self.assertIn("Missing criteria", prompt)
            return proposal()

        runtime = SimpleNamespace(invoke=invoke, should_stop=lambda: False)
        self.assertEqual(plan.execute(assignment, runtime)["result"]["proposal"], proposal())
        task = dict(environment={})
        self.assertIn("Check exit status", engineering._prepare_build(task, runtime, team))
        notes = engineering._review_build(task, runtime, team, dict(outcomes=[]))
        self.assertEqual([n["note"] for n in notes], ["Check exit status"])
        task["environment"]["review_followup"] = True
        self.assertFalse(engineering._review_build(task, runtime, team, dict(outcomes=[])))
        self.assertEqual(len(calls), 5)

    def check_repair(self, state, contract, root):
        state = deepcopy(state)
        candidate = state["checkpoint"]
        pending = loop.operation("qa", None, candidate=candidate, purpose="final")
        result = dict(status="failed", assignment_id="fixture",
                      candidate_manifest_sha256=candidate["manifest_sha256"], results=[
                          dict(id="exit", target=dict(platform="any"), target_key="any",
                               status="failed", observed="Unexpected exit code", observations=[])])
        loop._qa_result(contract, state, pending, dict(result=result), {}, root)
        self.assertEqual(state["pending_operation"]["sprint_id"], "second")
        self.assertEqual(state["sprints"]["first"]["disposition"], "accepted")
        self.assertEqual(state["sprints"]["second"]["defects"][0]["id"], "exit")
        with patch.object(loop, "_save"):
            loop._settle_promotion(None, state, "second", candidate, {})
            self.assertEqual(loop._current_defects(state, "second"), result["results"])
            self.assertFalse(loop._current_defects(state, "first"))
            changed = dict(candidate, manifest_sha256="0" * 64)
            loop._settle_promotion(None, state, "second", changed, {})
            self.assertFalse(loop._current_defects(state, "second"))

    def approve(self, root, qa=True):
        control = root / "control"
        control.mkdir()

        def model(prompt, data, schema, **kwargs):
            if "scope_digest" in data:
                return agent_review(data["contract"], data["source_ids"], [])
            self.assertNotIn("roadmap", schema["properties"])
            self.assertIn("requirements", schema["properties"])
            return definition()

        with patch.object(intake.adoption, "codex_request", side_effect=model):
            review = intake.submit(control, dict(project_name="Greeting", objective="Print a greeting",
                                                location=str(root / "app"), **({"independent_qa": True} if qa else {})))
        digest = review["current_review_sha256"]
        self.assertNotIn(b"Roadmap", intake.review(control, review["intake_id"], digest))
        approved = intake.approve(control, review["intake_id"], digest)
        self.assertFalse(approved["admission"]["sprints"])
        return cc.read_json(approved["profile"])

    def test_methodology_presets(self):
        import engine_settings
        from supervisor.engineering_methods import METHODS, feedback_each_unit
        self.assertEqual([m["name"] for m in METHODS], [
            "Default", "Agile", "Waterfall", "Iterative", "Scrum", "Kanban", "Lean",
            "Spiral", "V-Model", "Extreme Programming (XP)", "DevOps"])
        self.assertEqual(METHODS[0]["team"], plan.DEFAULT_TEAM)
        with TemporaryDirectory() as temp:
            root = Path(temp)
            for method in METHODS:
                team = method["team"]
                engine_settings.update_workflow(root, team, engine_settings.workflow_view(root)["revision"])
                saved = engine_settings.workflow_view(root)["team"]
                self.assertEqual(saved, team)
                self.assertEqual(feedback_each_unit(saved), method["feedback_each_unit"])
                for step in saved["workflow"]:
                    prompt = plan.role_prompt(saved, step)
                    self.assertIn(step["responsibility"], prompt)
                    self.assertIn(team["methodology"], prompt)
            spiral = next(m for m in METHODS if m["name"] == "Spiral")
            custom = deepcopy(spiral["team"])
            self.assertEqual([s["phase"] for s in custom["workflow"]], ["research", "plan", "build", "review"])
            del custom["workflow"][0]
            custom["workflow"].insert(1, dict(phase="advise", role="Coach", responsibility="Check assumptions"))
            engine_settings.update_workflow(root, custom, engine_settings.workflow_view(root)["revision"])
            self.assertEqual(plan.selected_team(dict(engine_settings_root=str(root))), custom)
            self.assertEqual(spiral["team"]["workflow"][0]["phase"], "research")
            self.assertTrue(feedback_each_unit(custom))

    def test_conversational_workflow(self):
        import engine_settings
        team = routed_team()
        with TemporaryDirectory() as temp:
            root = Path(temp)
            original = engine_settings.workflow_view(root)
            data = dict(request="Review every change", history=[], team=original["team"])
            with patch.object(workflow_design, "_invoke", return_value=dict(message="Preview", team=team)):
                reply = workflow_design.propose(root, data)
            self.assertEqual(original, engine_settings.workflow_view(root))
            engine_settings.update_workflow(root, reply["team"], original["revision"])
            self.assertEqual(engine_settings.workflow_view(root)["team"], team)
            with self.assertRaises(engine_settings.RevisionConflict):
                engine_settings.update_workflow(root, team, original["revision"])
            for dest in ("reviewer", "builder", "missing", "next"):
                invalid = deepcopy(team)
                invalid["workflow"][-1]["branch"]["yes"] = dest
                with self.assertRaises(ValueError):
                    plan.validate_team(invalid)

    def test_conditional_review_loop(self):
        self.exercise(True)

    def test_approval_through_final_qa_dispatch(self):
        self.exercise(False)

    def check_feedback_result(self, state, contract, pending):
        for status in ("feedback_revise", "feedback_blocked"):
            trial = deepcopy(state)
            result = dict(status=status, criterion_keys=pending["requested_criteria"], summary="Inspect the greeting",
                          candidate_manifest_sha256=pending["candidate"]["manifest_sha256"])
            loop._qa_result(contract, trial, pending, dict(result=result), {}, None)
            self.assertEqual(trial["criteria"], state["criteria"])
            self.assertFalse(trial["sprints"]["first"]["defects"])
            if status == "feedback_blocked":
                self.assertEqual(trial["blocker"]["department"], "qa")
            else:
                self.assertEqual(trial["pending_operation"]["kind"], "engineering")
                self.assertIn("Inspect the greeting", trial["pending_operation"]["instruction"]["message"])
                self.assertEqual(trial["sprints"]["first"]["progress"]["break_fix_rounds"], 0)
                progress = trial["sprints"]["first"]["progress"]
                progress["intervals"] = [dict(kind="engineering", start="2026-01-01T00:00:00Z", end="2026-01-01T00:01:00Z")]
                loop._qa_result(contract, trial, pending, dict(result=result),
                                {"steering": {"no_progress_window_s": 30}}, None)
                self.assertEqual(trial["pending_operation"]["instruction"]["action"], "split")
                self.assertIn("Inspect the greeting", trial["pending_operation"]["instruction"]["message"])
        with self.assertRaisesRegex(ValueError, "Feedback outside"):
            loop._qa_result(contract, deepcopy(state), pending, dict(result=dict(status="passed")), {}, None)

    def test_later_stall_after_verified_gain(self):
        from supervisor.sprint_steering import advance_strategy
        sprint = {"strategy": "split"}
        def tick(seconds, keys):
            event = dict(kind="heartbeat", verified=True, verified_criterion_keys=keys)
            timing = dict(now="2026-01-01T00:00:00Z")
            sprint.setdefault("progress", {})["active_seconds"] = seconds
            sprint.update(advance_strategy({}, sprint, event, timing,
                          dict(split_trial_active_s=30, redesign_trial_active_s=30)))
            return sprint["instruction"]["action"]
        self.assertEqual(tick(20, ["A"]), "continue")
        self.assertEqual(tick(45, ["A"]), "continue")
        self.assertEqual(tick(50, ["A"]), "rearchitect")
        self.assertEqual(tick(60, ["A","B"]), "continue")
        self.assertEqual(tick(90, ["A","B"]), "blocked")

    def test_failed_check_retained_once(self):
        self._retained_check("failed")

    def test_unmatched_check_gets_no_credit(self):
        self._retained_check("unmatched")
        self._retained_check("corrected")

    def _retained_check(self, mode):
        import json
        from supervisor import governance, sprint_runtime as sr
        def invoke(runtime, role, schema, prompt, task):
            if schema == "engineering_roadmap":
                return proposal()
            header = {k:task[k] for k in ("schema_version","assignment_id","project_id",
                      "operation_id","contract_sha256","candidate_manifest_sha256","sprint_id")}
            source = runtime.stage/"main.py"
            if task["instruction"]["action"] == "implement":
                source.write_text("print('Hello')")
            else:
                self.assertEqual(source.read_text(), "print('Hello')")
                self.assertEqual(task["instruction"]["action"],"continue")
            events = runtime.cycle/"events.jsonl"
            fixed = mode == "corrected" and task["instruction"]["action"] == "continue"
            prefix = "" if fixed or mode == "failed" else "\ufeff"
            events.write_text(json.dumps(dict(type="item.completed", item=dict(type="command_execution",
                id="item_1",command=prefix+"# supervisor-check:K1\npython main.py",exit_code=int(mode=="failed")))))
            process = runtime.cycle/"process.json"
            governance.atomic(process,dict(state="released"))
            governance.atomic(runtime.cycle/"engineering-1.invocation.json",dict(terminal=True,
                assignment_id=task["assignment_id"],events=sr.file_ref(events),process=sr.file_ref(process),
                command_index=sr._command_index(events,task["assignment_id"]),exit_code=0))
            return dict(**header,status="candidate_ready",summary="Greeting",
                candidate=dict(workspace_ref=task["workspace"]["workspace_ref"]),
                delivery=dict(target="local",instructions="python main.py",entrypoint="main.py",artifacts=[]),
                outcomes=[dict(id="R1",status="implemented",summary="Greeting",evidence_refs=[])],
                checks=[dict(command_id="K1",description="Run main.py",
                             result="passed" if fixed or mode=="unmatched" else "failed",outcome_ids=["R1"])])
        with TemporaryDirectory() as temp, patch.object(loop.Runtime,"invoke",invoke):
            profile = self.approve(Path(temp).resolve())
            state = loop.run(profile,resume=True,cycles=2)
            pending = state["pending_operation"]
            self.assertEqual(pending["kind"],"engineering",state.get("blocker"))
            self.assertIsNone(state["blocker"])
            self.assertEqual(pending["instruction"]["action"],"continue")
            last = pending["instruction"]["prior_attempts"][-1]
            self.assertEqual(last["result_ref"],state["last_result"])
            result = cc.read_json(last["result_ref"]["path"])
            self.assertEqual(result["status"],"in_progress")
            ref = last["next_step"]["progress_evidence_refs"][0]
            if mode == "failed":
                self.assertEqual(result["checks"][0]["result"],"failed")
                self.assertEqual(result["checks"][0]["evidence_ref"],ref)
            else:
                self.assertEqual(result["checks"], [])
                self.assertIn("Unverified command claims K1",last["next_step"]["description"])
                self.assertEqual(sr.file_ref(Path(ref["path"])), ref)
            self.assertFalse(list(Path(profile["source_root"]).iterdir()))
            state = loop.run(profile,resume=True,cycles=1)
            if mode == "corrected":
                self.assertIsNone(state["blocker"])
                self.assertEqual(cc.read_json(state["last_result"]["path"])["checks"][0]["result"], "passed")
            else:
                reason = ("Engineering check lacks actual matching command event" if mode == "unmatched"
                          else "Failed implementation check prevents ready candidate")
                self.assertEqual(state["blocker"]["reason"], reason)
    def test_feedback_checkpoint(self):
        self.exercise(False, feedback=True)

    def test_default_skips_qa(self):
        self.exercise(False, skip=True)

    def exercise(self, routed, feedback=False, skip=False):
        calls = []

        def invoke(runtime, role, schema, prompt, task, **kwargs):
            calls.append(schema)
            request = [dict(purpose="Original request", text="Print a greeting")]
            import json
            self.assertNotIn("tool_readiness", task)
            tools = json.loads(prompt.split("Tool readiness (host observation)\n")[1].splitlines()[0])
            if skip:
                self.assertEqual(tools["independent_qa"], "disabled")
            else:
                self.assertIn("hello", tools["methods_by_criterion"])
            if role == "qa":
                self.assertEqual(task["approved_intent"]["request"], request)
                self.assertEqual(list(tools["methods_by_criterion"]), ["hello"])
                self.assertFalse(hasattr(runtime, "_qa_python"))
            if schema == "engineering_roadmap":
                self.assertEqual(task["request"], request)
                return proposal()
            if schema == "qa_feedback":
                self.assertEqual(role, "qa")
                self.assertEqual([c["id"] for c in task["criteria"]], ["hello"])
                self.assertEqual(task["candidate"]["manifest_sha256"], task["candidate_manifest_sha256"])
                return dict(action="reviewed", summary="Entry point prints the greeting. Execution untested.",
                            file="main.py", excerpt="print('Hello')")
            if schema == "engineering_branch":
                if "Risky?" in prompt:
                    return dict(condition_met=False, note="Skip architecture")
                return dict(condition_met=task["sprint"]["id"] == "first", note="Greeting needs repair")
            self.assertEqual(schema, "engineering_result")
            self.assertEqual(task["environment"]["request"], request)
            self.assertEqual(task["environment"]["qa_policy"], contract["project"]["qa_policy"])
            self.assertNotIn("configured_qa", task["environment"])
            self.assertNotIn("local_approval", task["environment"])
            self.assertEqual(task["contract_sha256"], profile["contract"]["sha256"])
            unit = task["sprint"]
            expected = "hello" if unit["id"] == "first" else "exit"
            self.assertEqual([c["id"] for c in unit["outcomes"][0]["acceptance"]], [expected])
            (runtime.stage / "main.py").write_text("print('Hello')\n# " + expected)
            header = {k: task[k] for k in ("schema_version", "assignment_id", "project_id",
                      "operation_id", "contract_sha256", "candidate_manifest_sha256", "sprint_id")}
            return dict(**header, status="candidate_ready", summary="Greeting",
                        candidate=dict(workspace_ref=task["workspace"]["workspace_ref"]),
                        delivery=dict(target="local", instructions="python main.py", entrypoint="main.py", artifacts=[]),
                        outcomes=[dict(id="R1", status="implemented", summary="Greeting", evidence_refs=[])],
                        checks=[dict(description="Run greeting", result="not_run", outcome_ids=["R1"],
                                     limitation="Offline fixture")])

        team = routed_team() if routed else deepcopy(plan.DEFAULT_TEAM)
        if feedback or skip:
            team["methodology"] = "Agile\nDeliver increments."
        with TemporaryDirectory() as temp, patch.object(loop.Runtime, "_invoke_once", invoke), \
                patch.object(plan, "selected_team", return_value=team), \
                patch("supervisor.final_qa.discover"):
            profile = self.approve(Path(temp).resolve(), qa=not skip)
            contract, _ = loop.profile_inputs(profile)
            before = completion.project_status(profile)
            self.assertEqual(before["completion_decision"], "planning_required")
            state = loop.run(profile, resume=True, cycles=1)
            self.assertIn("engineering_plan", state, state.get("blocker"))
            self.assertFalse(list(Path(profile["source_root"]).iterdir()))
            self.assertEqual(calls, ["engineering_roadmap"])
            alternate = deepcopy(state)
            revision = dict(base_revision=0, ordered_sprint_ids=["second", "first"], added_dependencies=[])
            with self.assertRaises(ValueError):
                sprint_state.revise_execution(contract, alternate, revision, state["last_result"])
            alternate["execution_overlay"] = dict(revision, contract_sha256=before["contract_sha256"],
                                                  ordered_sprint_ids=["first"])
            with self.assertRaises(ValueError):
                sprint_state.execution_order(contract, alternate)
            tampered = deepcopy(state)
            tampered["engineering_plan"]["proposal"]["units"][0]["goal"] = "Other"
            with self.assertRaises(ValueError):
                plan.roadmap(contract, tampered)
            if skip:
                state = loop.run(profile, resume=True, cycles=6)
                self.assertEqual(state["status"], "delivered", state.get("blocker"))
                view = completion.project_status(profile)
                self.assertFalse(view["independent_qa"])
                self.assertFalse(view["release_ready"])
                self.assertEqual(view["feedback_units"], [])
                self.assertEqual({r["status"] for r in view["completion"]["criteria"]}, {"skipped"})
                self.assertEqual(calls, ["engineering_roadmap", "engineering_result", "engineering_result"])
                with self.assertRaisesRegex(ValueError, "disabled"):
                    loop.run(profile, qa_only=True)
                return
            if feedback:
                state = loop.run(profile, resume=True, cycles=1)
                pending = state["pending_operation"]
                self.assertEqual(pending["kind"], "qa", state["blocker"])
                self.assertEqual([r["criterion_id"] for r in pending["requested_criteria"]], ["hello"])
                self.assertEqual(completion.project_status(profile)["feedback_units"], ["first", "second"])
                self.check_feedback_result(state, contract, pending)
                with patch("supervisor.final_qa.execute", side_effect=AssertionError("Unexpected acceptance run")):
                    reviewed = loop.run(profile, resume=True, cycles=1)
                    self.assertEqual(reviewed["pending_operation"]["kind"], "promote", reviewed["blocker"])
                    self.assertEqual(reviewed["criteria"], state["criteria"])
                    self.assertFalse(list(Path(profile["source_root"]).iterdir()))
                    promoted = loop.run(profile, resume=True, cycles=1)
                self.assertEqual(promoted["sprints"]["first"]["disposition"], "accepted")
                self.assertTrue(all(row["status"] == "pending" for row in promoted["criteria"].values()))
                proof = cc.read_json(promoted["checkpoint"]["proof_path"])
                self.assertEqual(proof["criterion_evidence"], [])
                self.assertEqual(cc.read_json(proof["feedback_ref"]["path"])["status"], "feedback_reviewed")
                self.assertEqual(calls[-1], "qa_feedback")
                return
            if routed:
                state = loop.run(profile, resume=True, cycles=3)
                self.assertEqual(state["status"], "paused", state["blocker"])
                decision = state["workflow_decision"]
                self.assertFalse(list(Path(profile["source_root"]).iterdir()))
                self.assertEqual(loop.run(profile, resume=True, cycles=1), state)
                def choose(choice, current):
                    flow.decide(profile, dict(id=current["id"], choice=choice,
                                              candidate_sha256=current["candidate_sha256"]))
                choose("revise", decision)
                state = loop.run(profile, resume=True, cycles=1)
                self.assertEqual(state["workflow_decision"]["revisions"], 2)
                with self.assertRaises(ValueError):
                    choose("handoff", decision)
                choose("handoff", state["workflow_decision"])
                state = loop.run(profile, resume=True, cycles=3)
                self.assertEqual(calls.count("engineering_result"), 4)
                self.assertNotIn("engineering_advice", calls)
            else:
                state = loop.run(profile, resume=True, cycles=4)
            self.assertIsNone(state["blocker"])
            view = completion.project_status(profile)
            self.assertEqual(view["contract_sha256"], before["contract_sha256"])
            self.assertEqual(view["completion_decision"], "qa_required", view["reason"])
            self.assertFalse(view["release_ready"])
            if not routed:
                self.assertEqual(calls, ["engineering_roadmap", "engineering_result", "engineering_result"])
            self.assertTrue(all(r["status"] == "pending" for r in state["criteria"].values()))
            self.assertEqual({r["expected_sha256"] for r in state["criteria"].values()},
                             {r["expected_sha256"] for r in before["criteria"].values()})
            self.check_repair(state, contract, Path(temp))
            with patch("supervisor.final_qa.execute", side_effect=RuntimeError("offline QA")) as qa:
                blocked = loop.run(profile, resume=True, cycles=1)
            self.assertEqual(blocked["blocker"]["reason"], "offline QA")
            self.assertEqual({c["id"] for c in qa.call_args.args[0]["criteria"]}, {"hello", "exit"})


def routed_team():
    team = deepcopy(plan.DEFAULT_TEAM)
    planner, builder = team["workflow"]
    planner.update(id="planner")
    builder.update(id="builder")
    team.update(max_revisions=1, workflow=[
        planner, dict(id="risk", phase="advise", role="Analyst", responsibility="Flag risks",
                      branch=dict(question="Risky?", yes="architect", no="end")),
        dict(id="architect", phase="advise", role="Architect", responsibility="Check risk"),
        builder, dict(id="reviewer", phase="review", role="Reviewer", responsibility="Find defects",
                      branch=dict(question="Defective?", yes="revise", no="end"))])
    return team
