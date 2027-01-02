"""Focused final desktop batching and call-budget checks."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from supervisor import qa_batch, final_qa, functional_qa as qa, project_contract as cc
from native_qa import integration, readiness


class GroupChecks(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root/"evidence").mkdir()
        self.rows = [dict(id=name,target_key="windows",target=dict(platform="windows",capability="native"),
                          expected="See "+name) for name in ("Draft","Saved","Cancel")]
        self.assignment = dict(schema_version=1,project_id="project",assignment_id="assignment",
            operation_id="op",contract_sha256="a"*64,sprint_id=None,candidate_manifest_sha256="b"*64,
            criteria=self.rows,test_scope={},delivery={})
        self.runtime = SimpleNamespace(cycle=self.root,should_stop=lambda:False,operator_stop=lambda:False,
            config=dict(state_dir=str(self.root),native_qa=dict(project="test",install_root=str(self.root),
                        builds=dict(windows={}),checks=[])),invoke=Mock(),calls=0)
        self.cases = [dict(case_id=f"case-{i}",program=dict(coverage="complete",
            requires_interaction=True,reason="check",steps=[
                dict(verb="click",label="Open",value=""),dict(verb="expect",label="",value=r["id"])]))
            for i,r in enumerate(self.rows)]

    def test_restart_scope_and_visits(self):
        from supervisor.native_selection import account_switches
        row = dict(expected="Refresh in place without reopening.")
        self.assertFalse(qa_batch._reopen(dict(criterion=row)))
        row["expected"] += " Then reopen and check the restored state."
        self.assertTrue(qa_batch._reopen(dict(criterion=row)))
        self.assertEqual(account_switches("As user A, then user B, reopen separately as A and B"), 3)
    def test_shared_readout_hints_correct_only_before_input(self):
        from copy import deepcopy
        self.runtime.initial_frame = "preview.png"
        boxes = [[15, 80, 100, 50], [15, 20, 60, 15]]
        guest = dict(profile_switch=True, untrusted_controls=[dict(role="Text", bounds=b) for b in boxes])
        packet = dict(tools=dict(guest_ui=guest, profile_evidence="present"))
        original = deepcopy(self.cases[0])
        original["program"]["steps"] = [dict(verb="expect", label="readout:display:2", value="Ready")]
        correct = deepcopy(original)
        correct["program"]["steps"][0]["label"] = "readout:display:1"
        for value in ("Ready", "Different"):
            proposal = deepcopy(correct)
            proposal["program"]["steps"][0]["value"] = value
            self.runtime.invoke.side_effect = [dict(text="caption display"), dict(cases=[original]),
                                               dict(cases=[proposal])]
            result, = qa_batch.programs(self.runtime, packet, [(self.rows[0], {})])
            locator, planner, repair = self.runtime.invoke.call_args_list[-3:]
            self.assertNotIn("Ready", str(locator))
            hints = planner.args[-1]["initial_readouts"]
            self.assertEqual(hints, {"readout:caption:1":boxes[1], "readout:display:1":boxes[0]})
            self.assertEqual(repair.args[-1]["initial_readouts"], hints)
            self.assertEqual(result, (correct if value == "Ready" else original)["program"])
        for invalid in (None, "display", "caption 123", "display display extra"):
            self.runtime.invoke.side_effect = [dict(text=invalid)]
            self.assertEqual(qa_batch._initial_readouts(self.runtime, guest), {})
        self.assertNotIn("initial_readouts", packet)

    def test_screen_reader_does_not_get_expected_answers(self):
        from supervisor.sprint_runtime import Runtime
        self.runtime.contract = dict(project=dict(qa_policy="verification_required"))
        self.runtime._invoke_once = Mock(return_value={"text":None})
        Runtime.invoke(self.runtime, "qa", "qa_readout", "Transcribe", {})
        self.runtime._invoke_once.assert_called_once_with("qa", "qa_readout", "Transcribe", {})

    def test_bound_launcher_click(self):
        action = dict(operation="click", selector="point:1:1")
        reading = dict(passed=True, input_backend="guest_launcher", tool_reply="sent",
                       action_sha256=qa.governance.digest(action))
        facts = [dict(action=-1, token="one", storage=[]), dict(action=4)]
        boundary, = qa.evidence.session_boundaries(facts, [action], [reading])
        self.assertEqual(boundary["launcher"]["target"], "same_user")
        self.assertEqual(boundary["following_sample"], 1)
        with self.assertRaises(ValueError):
            qa.evidence.session_boundaries(facts, [dict(action, selector="point:1:120")], [reading])
        with self.assertRaises(ValueError):
            qa.evidence.session_boundaries(facts, [action], [dict(reading, tool_reply="refused")])
    def test_missing_relaunch_replanned_before_guest_input(self):
        from copy import deepcopy
        self.rows[0]["expected"] = "After reopening, restore the previous view"
        self.cases[0]["program"]["steps"][-1]["label"] = "readout:display:1"
        revision = deepcopy(self.cases[:1])
        steps = revision[0]["program"]["steps"]
        steps.extend([dict(verb="close", label="", value=""), dict(verb="click", label="point:1:1", value=""),
                      dict(steps[-1])])
        packet = dict(tools=dict(guest_ui=dict(profile_switch=True), profile_evidence="present"))
        self.runtime.invoke.side_effect = [dict(cases=self.cases[:1]), dict(cases=revision)]
        result = qa_batch.programs(self.runtime, packet, [(self.rows[0], {})])
        self.assertEqual(result[0], revision[0]["program"])
        case = dict(criterion=self.rows[0])
        self.assertTrue(qa_batch._session_gap(case, steps[:-1]))
        self.assertFalse(qa_batch._session_gap(case, steps))

    def test_transition_correction_keeps_repeated_readings(self):
        title = dict(verb="expect", label="readout:caption:1", value="Heading")
        baseline = dict(verb="expect", label="readout:editor:1", value="")
        change = [baseline, dict(verb="key", label="focus", value="4"), dict(baseline, value="4")]
        original = dict(steps=[title, title], coverage="complete", reason="startup", requires_interaction=True)
        packet = dict(tools=dict(profile_evidence="present"))
        case = dict(case_id="x", criterion=self.rows[0], behavior=dict(requires_change=True))
        for steps, allowed in [([title] + change, False), (change + [title], False), ([title]+change+[title], True)]:
            selected = [original]
            self.runtime.invoke.return_value = dict(cases=[dict(case_id="x",program=dict(original,steps=steps))])
            qa_batch._complete_transitions(self.runtime, packet, [case], selected, "")
            self.assertEqual(selected[0]["steps"], steps if allowed else original["steps"])
        empty = dict(original, steps=[], coverage="noninteractive", requires_interaction=False)
        selected = [empty]
        qa_batch._complete_transitions(self.runtime, packet, [dict(case, combined_inspection=True)], selected, "")
        self.assertEqual(selected[0]["steps"], [title]+change+[title])

    def test_only_reversible_insert_preserves_workflow(self):
        def key(k):
            return dict(verb="key",label="focus",value=k)
        click = dict(verb="click",label="point:60:60",value="")
        empty = dict(verb="expect",label="readout:editor:1",value="")
        title = dict(verb="expect",label="readout:display:1",value="Idle")
        baseline = [title, empty, dict(click,label="Check"), title, empty, title]
        edit = [click,key("3"),dict(empty,value="3"),key("ctrl+a"),key("backspace"),empty]
        original = dict(steps=baseline,requires_interaction=True,coverage="complete",
                        reason="Validate",local_text_file="Example/data.txt")
        packet = dict(untrusted_initial_screen="fixture",tools=dict(profile_evidence="present"))
        case = dict(case_id="x",criterion=self.rows[0],behavior=dict(requires_change=True,literals=["Idle"]))
        for block in [edit, edit[:-1], edit[:1]+[key("space")]+edit[2:],
                      edit[:-1]+[title], [dict(click,label="point:1:1")]+edit[1:],
                      edit[:3]+[dict(click,label="Apply")]+edit[4:]]:
            selected = [original]
            self.runtime.invoke.return_value = dict(cases=[dict(case_id="x",program=dict(original,steps=block))])
            qa_batch._complete_transitions(self.runtime,packet,[case],selected,"")
            self.assertEqual(selected[0]["steps"],baseline[:2]+edit+baseline[2:] if block==edit else baseline)
        self.assertIsNone(qa_batch._edit_slot(original,baseline+[title]*13))
        self.assertIsNone(qa_batch._edit_slot(original,[dict(empty,label="readout:message:1"),click,title]))
    def test_focus_after_button(self):
        click = dict(verb="click",label="point:60:60",value="")
        key = dict(verb="key",label="focus",value="3")
        result = dict(verb="expect",label="readout:display:1",value="3")
        steps = [click,key,dict(click,label="Apply"),result]
        change = [dict(key,value="ctrl+a"),key]
        self.assertEqual(list(qa_batch._target_review(steps+change)),[5,6])
        self.assertEqual(list(qa_batch._target_review(steps+[click]+change)),[])
    def test_missing_readout_replanned(self):
        from copy import deepcopy
        revision = deepcopy(self.cases[:1])
        revision[0]["program"]["steps"].insert(0,dict(verb="expect",label="readout:button:1",value="Alpha"))
        self.runtime.invoke.side_effect = [dict(cases=self.cases),dict(cases=revision)]
        result=qa_batch.programs(self.runtime,{},[(r,dict(literals=["Alpha"] if i==0 else []))
                                                 for i,r in enumerate(self.rows)])
        self.assertEqual(self.runtime.invoke.call_count,2)
        self.assertEqual(result[0],revision[0]["program"])
        self.assertEqual(result[1],self.cases[1]["program"])

    def test_invalid_labels_are_replanned_once(self):
        from copy import deepcopy
        invalid = deepcopy(self.cases)
        for case in invalid[:2]:
            case["program"]["steps"][0]["label"] = ""
        revision = deepcopy(self.cases[:2])
        revision[1]["program"]["steps"][-1]["value"] = "changed"
        self.runtime.invoke.side_effect = [dict(cases=invalid), dict(cases=revision)]
        result = qa_batch.programs(self.runtime, {}, [(r, {}) for r in self.rows])
        self.assertEqual(self.runtime.invoke.call_count, 2)
        self.assertEqual(result[0], self.cases[0]["program"])
        self.assertEqual(result[1], invalid[1]["program"])
        self.assertEqual(result[2], self.cases[2]["program"])

    def test_expansion_preserves_blank_and_relaunch(self):
        from copy import deepcopy
        row = dict(self.rows[0], expected="Restore the display after reopening")
        proposal = deepcopy(self.cases[0])
        plan = proposal["program"]
        plan.update(coverage="partial", local_text_file="Example/value.txt")
        plan["steps"].insert(0, dict(verb="expect", label="readout:editor:1", value=""))
        revision = deepcopy(proposal)
        revised = revision["program"]
        revised["coverage"] = "complete"
        revised["steps"].extend([dict(verb="close", label="", value=""),
            dict(verb="click", label="point:1:1", value=""),
            dict(verb="expect", label="readout:display:1", value="Draft")])
        packet = dict(tools=dict(guest_ui=dict(profile_switch=True), profile_evidence="present"))
        for missing in (0, -2, None):
            attempt = deepcopy(revision)
            if missing is not None:
                attempt["program"]["steps"].pop(missing)
            self.runtime.invoke.side_effect = [dict(cases=[proposal]), dict(cases=[attempt]), dict(cases=[proposal])]
            result = qa_batch.programs(self.runtime, packet, [(row, {})])
            self.assertEqual(result[0], plan if missing is not None else revised)

    def test_partial_profile_reconsideration(self):
        from copy import deepcopy
        for item in self.cases:
            item["program"].update(coverage="partial",local_text_file="Example/state.txt")
        proposals=deepcopy(self.cases)
        for item in proposals:
            item["program"].update(coverage="complete")
            item["program"]["steps"].insert(1,dict(verb="expect",label="readout:editor:1",value=""))
        proposals[1]["program"]["local_text_file"]="Other/state.txt"
        proposals[2]["program"]["steps"][-1]["value"]="different"
        self.runtime.invoke.side_effect=[dict(cases=self.cases),dict(cases=proposals)]
        packet=dict(tools=dict(guest_ui=dict(profile_switch=True),profile_evidence="present"))
        result=qa_batch.programs(self.runtime,packet,[(r,{}) for r in self.rows])
        self.assertEqual(self.runtime.invoke.call_count,2)
        self.assertEqual([p["coverage"] for p in result],["complete","partial","partial"])
        self.assertEqual(result[0],proposals[0]["program"])

    def test_target_review_per_session(self):
        def click(label):
            return dict(verb="click",label=label,value="")
        key=dict(verb="key",label="focus",value="1")
        steps=[click("point:100:70"),key,click("Apply"),click("Apply"),
               click("point:1:1"),key,click("Apply"),click("point:1:120"),key]
        self.assertEqual(list(qa_batch._target_review(steps)),[4,6,9])

    def test_replay_preflight(self):
        read=dict(verb="expect",label="readout:editor:1",value="value")
        switch=dict(verb="click",label="point:1:120",value="")
        plan=dict(local_text_file="Folder/example.txt",steps=[read,switch,read,switch,read])
        tools=dict(guest_ui=dict(profile_switch=True))
        qa_batch._preflight(plan,tools)
        for steps in ([read,switch,read],[read,switch,switch,read],
                      [dict(verb="key",label="focus",value="shift+home"),read]):
            with self.assertRaises(ValueError):
                qa_batch._preflight(dict(plan,steps=steps),tools)

    def test_account_budget(self):
        self.rows[1]["expected"]="Verify as another Windows user."
        self.runtime.invoke.side_effect=[dict(cases=self.cases[::2]),dict(cases=self.cases[1:2])]
        packet=dict(tools=dict(guest_ui=dict(profile_switch=True)))
        result=qa_batch.programs(self.runtime,packet,[(r,{}) for r in self.rows])
        self.assertEqual(result,[c["program"] for c in self.cases])
        call=self.runtime.invoke.call_args_list[1]
        self.assertEqual([c["case_id"] for c in call.args[3]["cases"]],["case-1"])
        self.assertIn("Budget backwards",call.args[2])

    def test_transport_retry(self):
        from contextlib import ExitStack
        row=self.rows[0]
        scenario=self.cases[0]["program"]
        malformed="Native check blocked: Invalid control character at: line 1 column 500 (char 499)"
        with patch.object(final_qa,"desktop_context",return_value=({},{})), \
             patch.object(qa,"approved_oracle_selection") as oracle, \
             patch.object(qa,"_run_native") as run, ExitStack() as stack:
            run.side_effect=[ValueError(malformed),[dict(status="passed")]]
            result=final_qa.run_program(self.assignment,self.runtime,row,{},stack,object(),scenario)
            self.assertEqual(result["status"],"passed")
            self.assertEqual(oracle.call_count,2)
            self.assertNotIn("prepared",run.call_args.kwargs)
            folder=next((self.root/"evidence").glob("interaction-*"))
            self.assertIn(malformed,(folder/"script-error.json").read_text())
            self.assertEqual((folder/"script.json").read_bytes(),(folder/"repair.json").read_bytes())
            run.reset_mock()
            run.side_effect=[ValueError(malformed),ValueError(malformed)]
            result=final_qa.run_program(self.assignment,self.runtime,row,{},stack,None,scenario)
            self.assertEqual(result["status"],"blocked")
            self.assertEqual(run.call_count,2)
            run.reset_mock()
            run.side_effect=ValueError("Native check blocked: ambiguous display")
            self.assertEqual(final_qa.run_program(self.assignment,self.runtime,row,{},stack,None,scenario)["status"],"blocked")
            self.assertEqual(run.call_count,1)

    def test_repeated_button_binding(self):
        self.runtime.initial_frame="preview.png"
        self.runtime.invoke.side_effect=[dict(text="75,90"),dict(text=None),dict(text="1,120")]
        steps=[dict(verb="click",label=s,value="") for s in ("Go","Stop","Next")*2]
        steps.append(dict(verb="expect",label="readout:button:1",value="Go"))
        qa_batch._bind_buttons(self.runtime,[dict(steps=steps,local_text_file="Example/sample")])
        self.assertEqual(self.runtime.button_bindings,{(75,90):"Go"})
        self.assertEqual([s["label"] for s in steps[:-1]],["point:75:90","Stop","Next"]*2)
        self.assertEqual(steps[-1]["value"],"Go")
        self.assertEqual(self.runtime.readout_frame,"preview.png")

    def test_profile_review_groups(self):
        def entry(names):
            facts=[dict(action=i,user_sha256=n,storage="absent") for i,n in enumerate(names)]
            return (None,None,dict(assertion_request=dict(dynamic_desktop={},profile_samples=facts)))
        pending={i:entry("A") for i in range(7)}
        pending[7]=entry("AABBBA")
        other = (None, None, dict(assertion_request={}))
        groups = list(qa._review_groups({**pending, 8:other, 9:other}))
        self.assertEqual([set(g) for g in groups], [{i} for i in pending] + [{8,9}])
        samples=pending[7][2]["assertion_request"]["profile_samples"]
        for index in (1,4):
            samples[index]["action"]=-1
        timeline=qa._account_timeline(samples)
        self.assertEqual([s["session"] for s in timeline],[1,1,2,2,2,3])
        self.assertEqual([s["account"] for s in timeline],["account-1"]*2+["account-2"]*3+["account-1"])
        same = entry("AAAA")
        facts = same[2]["assertion_request"]["profile_samples"]
        facts[1].update(action=-1, token="exited")
        self.assertEqual([set(g) for g in qa._review_groups({1:entry("A"),2:same})],[{1},{2}])
        self.assertEqual(qa.evidence.session_boundaries(facts), [dict(exit_sample=1, token="exited",
            exit_storage="absent", following_sample=2, following_action=2)])
        self.assertIsNone(qa.evidence.session_boundaries(facts[:2])[0]["following_sample"])
        samples[-1]["user_sha256"]="C"
        self.assertEqual(qa._account_timeline(samples)[-1]["account"],"account-3")

    def test_read_only_transport(self):
        import json
        from supervisor.desktop_tools import _read_only_json
        broken=json.JSONDecodeError("Invalid control character at","",0)
        read=Mock(side_effect=[broken,{"ok":1}])
        self.assertEqual(_read_only_json("control",read),{"ok":1})
        self.assertEqual(read.call_count,2)
        for err,count in [(broken,2),(ValueError("wrong owner"),1),
                          (json.JSONDecodeError("bad token","",0),1)]:
            read=Mock(side_effect=err)
            with self.assertRaises(ValueError):
                _read_only_json("control",read)
            self.assertEqual(read.call_count,count)

    def test_observation_only(self):
        from contextlib import ExitStack
        row=self.rows[0]
        reads=[dict(verb="expect",label="readout:editor:1",value=""),
               dict(verb="expect",label="readout:display:1",value="initial")]
        case=dict(coverage="complete",reason="observe",requires_interaction=False,steps=reads)
        plan=dict(requires_change=False)
        with patch.object(final_qa,"desktop_context",return_value=({},{})), \
             patch.object(qa,"approved_oracle_selection") as oracle, \
             patch.object(qa,"_run_native",return_value=[dict(status="passed")]) as run, ExitStack() as stack:
            def check(program,behavior):
                return final_qa.run_program(self.assignment,self.runtime,row,behavior,stack,None,program)["status"]
            self.assertEqual(check(case,plan),"passed")
            self.assertEqual(run.call_args.kwargs["dynamic_scenario"]["steps"],reads)
            self.assertEqual(check(case,dict(requires_change=True)),"blocked")
            for mode in ("partial","unsupported","noninteractive","explore"):
                self.assertEqual(check(dict(case,coverage=mode),plan),"blocked")
            for steps in ([],[dict(verb="click",label="Open",value="")]+reads):
                self.assertEqual(check(dict(case,steps=steps),plan),"blocked")
            oracle.assert_called_once()
            run.assert_called_once()

    def test_group(self):
        rt=self.runtime
        def plan(role,schema,prompt,packet):
            self.assertEqual(schema,"qa_batch")
            rt.calls+=1
            return dict(cases=list(reversed(self.cases)))
        rt.invoke.side_effect=plan
        def measure(assignment,check,runtime,rows,*,dynamic_scenario):
            row,=rows
            self.assertEqual(dynamic_scenario["steps"][-1]["value"],row["id"])
            if row["id"]=="Saved":
                raise ValueError("missing control")
            return [qa._row(row,"passed","measured",[])]
        with patch.object(readiness,"verify") as ready,patch.object(integration,"check_capability"), \
             patch.object(qa,"_run_native",side_effect=measure) as replay, \
             patch.object(qa,"validate_result",side_effect=lambda a,result,r:result):
            result=final_qa.execute(self.assignment,rt)
        ready.assert_called_once()
        rt.invoke.assert_called_once()
        self.assertEqual(replay.call_count,3)
        self.assertEqual([r["status"] for r in result["results"]],["passed","blocked","passed"])
        report=cc.read_json(self.root/"evidence"/"desktop-batch.json")
        self.assertEqual(report["planner_and_review_invocations"],1)
        self.assertIn("missing control",report["cases"][1]["reason"])

    def test_assistance_enabled_during_script(self):
        from contextlib import ExitStack
        from supervisor import qa_activity
        program = self.cases[0]["program"]
        row = self.rows[0]
        def replay(*args, **kwargs):
            if not qa_activity.enabled(self.runtime.config):
                qa_activity.configure(self.runtime.config, self.root, dict(
                    enabled=True, revision=qa_activity.preference(self.runtime.config)[1]["revision"]))
                raise TimeoutError("Desktop OCR timed out")
            return [qa._row(row, "passed", "measured", [])]
        with ExitStack() as stack:
            stack.enter_context(patch.object(final_qa, "desktop_context", return_value=({}, {})))
            launch = stack.enter_context(patch.object(final_qa, "fresh_desktop"))
            self.runtime.invoke.return_value = dict(diagnosis="Wait for repaint before checking", steps=[
                program["steps"][0], dict(verb="wait",label="",value="1"), program["steps"][1]])
            measure = stack.enter_context(patch.object(qa, "_run_native", side_effect=replay))
            with ExitStack() as case:
                result = final_qa.run_program(self.assignment, self.runtime, row, {}, case, None, program)
            launch.assert_not_called()
            self.runtime.invoke.assert_called_once()
            args = self.runtime.invoke.call_args.args
            self.assertEqual(args[1], "qa_assisted")
            self.assertEqual(args[-1]["diagnostic"], "Desktop OCR timed out")
            self.assertEqual(measure.call_args.kwargs["dynamic_scenario"]["steps"][1]["verb"], "wait")
            self.assertEqual(measure.call_count, 2)
            self.assertEqual(result["status"], "passed")

    def test_failed_then_missing_then_passed(self):
        self.runtime.invoke.return_value = dict(cases=[self.cases[2], self.cases[0]])
        attempted = []
        def measure(assignment, check, runtime, rows, *, dynamic_scenario):
            row, = rows
            attempted.append(row["id"])
            status = "failed" if row == self.rows[0] else "passed"
            return [qa._row(row, status, "measured", [])]
        with patch.object(readiness, "verify"), patch.object(integration, "check_capability"), \
             patch.object(qa, "_run_native", side_effect=measure):
            result = qa_batch.execute(self.assignment, self.runtime, [(r,{}) for r in self.rows])
        self.assertEqual(attempted, ["Draft", "Cancel"])
        self.assertEqual([result[qa._target_key(r)]["status"] for r in self.rows],
                         ["failed", "blocked", "passed"])

    def test_duplicate_and_preflight(self):
        self.runtime.invoke.return_value=dict(cases=[self.cases[0]]*3)
        pairs=[(r,{}) for r in self.rows]
        with patch.object(readiness,"verify") as ready,patch.object(qa,"_run_native") as replay:
            result=qa_batch.execute(self.assignment,self.runtime,pairs)
            self.assertTrue(all(r["status"]=="blocked" for r in result.values()))
            self.runtime.invoke.reset_mock()
            ready.side_effect=ValueError("no environment")
            result=qa_batch.execute(self.assignment,self.runtime,pairs)
            self.assertTrue(all("no environment" in r["observed"] for r in result.values()))
            self.runtime.invoke.assert_not_called()
            replay.assert_not_called()

    def test_exact_checks_skip_selection(self):
        catalogue={"native:one":dict(id="native:one",requirements=[r["id"] for r in self.rows],
                                    platform="windows",method="native")}
        req=qa._pinned_request(self.assignment,self.runtime,catalogue)
        self.assertEqual(len(req["observations"]),1)
        self.assertEqual(len(req["observations"][0]["criterion_keys"]),3)
        catalogue["native:one"]["requirements"].pop()
        self.assertIsNone(qa._pinned_request(self.assignment,self.runtime,catalogue))
        self.runtime.invoke.assert_not_called()

    def test_guest_kit_must_be_pinned(self):
        from native_qa import windows_source
        import os
        path = self.root/"kit.zip"
        path.write_bytes(b"changed")
        with patch.dict(os.environ, SUPERVISOR_QA_WINDOWS_KIT=str(path),
                        SUPERVISOR_QA_WINDOWS_KIT_SHA256="0"*64):
            with self.assertRaisesRegex(ValueError, "changed"):
                windows_source.kit_digest()

    def test_uncertain_input_is_not_retried(self):
        from supervisor.desktop_tools import StaleFrame
        tools = Mock()
        tools.input.side_effect = [StaleFrame("changed before input"), TimeoutError("uncertain delivery")]
        steps = self.cases[0]["program"]["steps"]
        cases = [dict(id="open",steps=steps),dict(id="later",steps=steps)]
        result = qa_batch.observe_sequence(tools,cases)
        self.assertEqual([c["status"] for c in result],["blocked","blocked"])
        self.assertEqual(tools.input.call_count,2)
        self.assertIn("uncertain", result[0]["reason"])
        self.assertIn("Prerequisite", result[1]["reason"])

    def test_failed_provider_is_checked_once_across_groups(self):
        pairs=[(dict(self.rows[0],id=str(index)),{}) for index in range(9)]
        with patch.object(readiness,"verify",side_effect=ValueError("missing desktop")) as ready:
            results=qa_batch.execute(self.assignment,self.runtime,pairs)
        self.assertEqual(len(results),9)
        self.assertTrue(all(r["status"]=="blocked" for r in results.values()))
        ready.assert_called_once()
        self.runtime.invoke.assert_not_called()
