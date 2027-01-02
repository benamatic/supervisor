"""Disposable service, console, recovery and delivery checks. No provider launch."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from supervisor import project_contract as cc, functional_qa as qa, governance
from supervisor import qa_activity, final_qa, completion, sprint_state, sprint_loop, service_web
from supervisor.tests.test_continuation_core import contract
from native_qa import readiness, browser_console, console


class InfrastructureTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def test_retest_diagnostics_remain_bound(self):
        from supervisor.sprint_runtime import prior_qa_diagnostics
        config = dict(state_dir=str(self.root))
        row = dict(id="C1",target_key="web")
        assignment = dict(criteria=[row],project_id="project",contract_sha256="current",
                          candidate_manifest_sha256="candidate")
        reason = "Independent QA could not establish criterion:C1. Missing tool state."
        item = dict(status="blocked",candidate_manifest_sha256="candidate",disposition_reason=reason)
        governance.atomic(self.root/"state.json",dict(assignment,criteria={cc.criterion_key(row):item}))
        def diagnostic(**changes):
            return prior_qa_diagnostics(config,"qa_observation_request",dict(assignment,**changes))
        self.assertEqual(diagnostic(),dict(prior_diagnostics=[dict(id="C1",reason=reason)]))
        self.assertFalse(diagnostic(candidate_manifest_sha256="different"))
        self.assertFalse(diagnostic(contract_sha256="different"))
        self.assertFalse(diagnostic(project_id="different"))
        self.assertFalse(diagnostic(prior_diagnostics=[dict(id="C1",reason="newer")]))
        self.assertFalse(prior_qa_diagnostics(config,"qa_behavior_review",assignment))

    def test_grouping_keeps_new_checks_separate_without_skipping_passes(self):
        rows = [dict(id=i,target_key="web",target=dict(platform="web")) for i in "abc"]
        runtime = SimpleNamespace(config=dict(state_dir=str(self.root),
            native_qa=dict(builds=dict(web=dict(provider="static_web")))))
        ledger = {cc.criterion_key(row):dict(status="passed",current_evidence={"path":"test"},
                                            candidate_manifest_sha256="current") for row in rows}
        ledger[cc.criterion_key(rows[1])]["status"] = "blocked"
        governance.atomic(self.root/"state.json",dict(criteria=ledger))
        assignment = dict(purpose="final",candidate_manifest_sha256="current")
        groups = final_qa._group_retests(assignment,runtime,rows,{})
        self.assertEqual(groups,[[rows[1]],[rows[0],rows[2]]])
        assignment["candidate_manifest_sha256"] = "different"
        self.assertEqual(final_qa._group_retests(assignment,runtime,rows,{}),[rows])

    def test_browser_gaps_are_retried_after_ordinary_results(self):
        rows = [dict(id=i,target_key="web",target=dict(platform="web")) for i in "abcd"]
        results = {qa._target_key(row):dict(row,status=status,observed=reason)
                   for row,status,reason in zip(rows,["passed","failed","blocked","blocked"],
                       ["ok","defect","Testing unavailable: Native check blocked: inconclusive at #tool","worker ownership"])}
        rt = SimpleNamespace(config=dict(native_qa=dict(builds=dict(web=dict(provider="static_web")))),
                             should_stop=lambda:False)
        with patch.object(qa_activity,"note"), patch.object(qa,"execute",return_value=dict(
                results=[dict(rows[2],status="passed")])) as retry:
            final_qa._retry_static_gaps({},rt,rows,results,{})
            self.assertEqual(retry.call_args.args[0]["criteria"],[rows[2]])
            self.assertIn("#tool",retry.call_args.kwargs["retry_notes"][0]["reason"])
            self.assertEqual([x["status"] for x in results.values()],["passed","failed","passed","blocked"])
            final_qa._retry_static_gaps({},rt,rows,results,{})
            retry.assert_called_once()

    def test_inconclusive_browser_feedback_stays_advisory(self):
        row = dict(id="A", target_key="web", target=dict(platform="web", capability="browser"))
        key = qa._target_key(row)
        assignment = dict(purpose="sprint", sprint_id="unit", criteria=[row],
                          test_scope=dict(feedback="Check the boundary"))
        rt = SimpleNamespace(config={}, binding=dict(purpose="sprint"), operator_stop=lambda:False,
                             should_stop=lambda:False)
        withheld = "Native check blocked: inconclusive at #next | Disabled. No click sent."
        for reason in (withheld, "Native check blocked: Unconfirmed browser input at #next"):
            blocked = dict(row, status="blocked", observed=reason)
            with patch.object(qa_activity, "note"), patch.object(qa, "_available", return_value=([row], {})), \
                    patch.object(qa, "_native_policy", return_value=dict(provider="static_web")), \
                    patch.object(qa, "observe", return_value={key:blocked}), \
                    patch.object(qa, "report", side_effect=lambda a,r,results:results[key]), \
                    patch.object(qa, "execute", return_value=dict(results=[blocked])) as retry:
                self.assertEqual(final_qa.execute(assignment, rt), blocked)
                if reason == withheld:
                    retry.assert_called_once()
                    self.assertEqual(retry.call_args.args[0], assignment)
                    self.assertEqual(retry.call_args.kwargs["retry_notes"], [dict(id="A", reason=reason)])
                else:
                    retry.assert_not_called()

    def test_browser_contradiction_must_repeat(self):
        from supervisor import observation_evidence as ev
        refs = []
        for i in range(2):
            f = self.root/f"trial{i}.json"
            governance.atomic(f,dict(results=[dict(passed=False,assertion={"expected":"true"},actual="false")]))
            refs.append(ev.reference(f))
        receipt = dict(native_refs=refs)
        self.assertEqual(len(ev.browser_failure_trials(receipt)),2)
        governance.atomic(f,dict(results=[dict(passed=False,assertion={"expected":"true"},actual="other")]))
        refs[1] = ev.reference(f)
        with self.assertRaises(ValueError):
            ev.browser_failure_trials(receipt)

    def test_archive_inspection_does_not_disclose_urls(self):
        from native_qa.local_web import inspect_assets
        report = inspect_assets({"index.html":b"<script src='local.js'></script>",
                                 "local.js":b"fetch('https://example.invalid/a')",
                                 "styles.css":b"body { background: url(//example.invalid) }"})
        self.assertEqual(report["scanned"],3)
        self.assertEqual(report["external_literal_files"],2)
        self.assertNotIn("example.invalid",str(report))
        self.assertEqual(inspect_assets({"a.css":b"grid-template-rows:auto"})["flagged"],[])
        self.assertEqual(inspect_assets({"a.js":b"new WebSocket('ws://example.invalid')"})["flagged"],["a.js"])

    def test_single_entry_with_adjacent_assets(self):
        from native_qa.local_web import single_entry
        self.assertTrue(single_entry(["index.html","app.js","css/main.css"]))
        self.assertFalse(single_entry(["index.html","nested/other.HTM"]))
        self.assertFalse(single_entry(["other.html"]))

    def test_failed_control_reading_and_diagnostic_agree(self):
        from native_qa.browser_runner import control_state, state_reading
        from unittest.mock import Mock
        target = Mock()
        target.is_enabled.return_value = False
        target.evaluate.return_value = True
        locate = Mock(return_value=target)
        action = dict(selector="enabled:#apply",operator="equal",expected="true")
        observed = control_state(action,locate)
        self.assertFalse(observed["passed"])
        diagnostic = state_reading(action["selector"],locate,True)
        self.assertEqual(diagnostic,dict(passed=True,output="false"))
        self.assertTrue(all(c.args == ("#apply",) for c in locate.call_args_list))
        target.inner_text.assert_not_called()
        target.click.assert_not_called()

    def test_checkbox_reading_uses_live_state(self):
        from native_qa.browser_runner import control_state, state_reading
        from unittest.mock import Mock
        target = Mock()
        locate = Mock(return_value=target)
        target.evaluate.return_value = True
        target.is_checked.return_value = False
        action = dict(selector="checked:#flag", operator="equal", expected="true")
        self.assertFalse(control_state(action, locate)["passed"])
        self.assertEqual(state_reading(action["selector"], locate, True)["output"], "false")
        target.is_checked.return_value = True
        self.assertTrue(control_state(action, locate)["passed"])
        target.evaluate.return_value = False
        with self.assertRaises(ValueError):
            control_state(action, locate)
        target.click.assert_not_called()
        target.inner_text.assert_not_called()

    def test_page_keyboard_preserves_focus_and_bounds(self):
        from native_qa.browser_runner import keyboard_input, control_reading
        from unittest.mock import Mock, call
        page = Mock()
        keyboard_input(page,"key:Tab")
        keyboard_input(page,"keys:a+*")
        keyboard_input(page,"key:Shift+Tab")
        self.assertEqual(page.keyboard.method_calls,[call.press("Tab"),call.type("a"),
            call.press("Shift+Equal"),call.press("Shift+Digit8"),call.press("Shift+Tab")])
        for selector in ("key:Control+L", "key:Alt+F4", "keys:", "keys:"+"a"*33, "keys:a\nb"):
            with self.assertRaises(ValueError):
                keyboard_input(page,selector)
        self.assertEqual(len(page.keyboard.method_calls),5)
        locate = Mock()
        locate.return_value.evaluate.return_value = False
        self.assertEqual(control_reading("focused:#field",locate)[1],"false")
        locate.return_value.focus.assert_not_called()

    def test_locator_diagnostics_are_read_only_and_bounded(self):
        from native_qa.browser_runner import locator_diagnostic
        from unittest.mock import Mock
        target = Mock()
        target.count.return_value = 9
        match = target.nth.return_value
        match.evaluate.side_effect = lambda *a,**k:dict(tag="button",id="primary",name="Next")
        match.is_visible.return_value = True
        match.is_enabled.return_value = False
        report = locator_diagnostic(target)
        self.assertEqual(report["count"],9)
        self.assertEqual(len(report["matches"]),4)
        self.assertFalse(report["matches"][0]["enabled"])
        action = dict(selector="button")
        data = dict(last_action=action,runtime=dict(locator=report))
        reason = qa._native_reason(dict(status="inconclusive",observation=dict(diagnostics=data)),"")
        self.assertIn('"count":9',reason)
        match.click.assert_not_called()
        match.input_value.assert_not_called()
        target.count.return_value = 0
        self.assertEqual(locator_diagnostic(target),dict(count=0,matches=[]))
        target.count.side_effect = ValueError("bad selector")
        self.assertEqual(locator_diagnostic(target),dict(unresolved=True))

    def test_browser_interactions(self):
        from native_qa.browser_runner import pointer_gesture
        from unittest.mock import Mock
        page = Mock(viewport_size=dict(width=200,height=200))
        element = Mock()
        element.is_enabled.return_value = False
        element.bounding_box.return_value = dict(x=10,y=20,width=100,height=100)
        locate = Mock(return_value=element)
        pointer_gesture(page,locate,"attempt:50:50:#clear")
        page.mouse.move.assert_called_once_with(60,70)
        for invalid in ("attempt:1:50:#clear","point:1:50:#clear","attempt:100:50:#clear"):
            with self.assertRaises(ValueError):
                pointer_gesture(page,locate,invalid)
        element.evaluate.return_value = False
        with self.assertRaises(ValueError):
            pointer_gesture(page,locate,"attempt:50:50:#clear")
        element.is_enabled.return_value = True
        pointer_gesture(page,locate,"stroke:10:10:90:50:#canvas")
        page.mouse.move.assert_called_with(100,70,steps=32)
        self.assertEqual(page.mouse.up.call_count,2)

    def test_review_attaches_only_identified_frames(self):
        from supervisor.sprint_runtime import file_ref
        root = self.root/"native-qa"
        root.mkdir()
        path = root/"measure-0.png"
        path.write_bytes(bytes.fromhex("89504e470d0a1a0a"))
        record = root/"measure.json"
        artifact = dict(name=path.name,sha256=file_ref(path)["sha256"])
        governance.atomic(record,dict(results=[dict(artifact=artifact)]))
        request = dict(dynamic_browser=dict(actions=[dict(operation="screenshot")]))
        receipt = dict(native_refs=[file_ref(record)],assertion_request=request)
        rt = SimpleNamespace(config=dict(state_dir=str(self.root)))
        frames = []
        self.assertEqual(qa._review_frames(receipt,rt,frames)[0]["image_number"],1)
        self.assertEqual(frames,[str(path)])
        image = path.read_bytes()
        path.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            qa._review_frames(receipt,rt,[])
        path.write_bytes(image)
        clip = dict(x=0,y=740,width=1280,height=138)
        governance.atomic(record,dict(results=[dict(artifact=artifact,document_clip=clip)]))
        request["dynamic_browser"]["actions"] = [dict(operation="assert")]
        receipt["native_refs"] = [file_ref(record)]
        self.assertEqual(qa._review_frames(receipt,rt,[],reserved=6),[])
        self.assertEqual(qa._review_frames(receipt,rt,[])[0]["document_clip"],clip)
        path.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            qa._review_frames(receipt,rt,[])

    def test_static_slot_retry_honors_stop(self):
        from unittest.mock import Mock
        busy = ValueError("Shared host native capacity exhausted")
        rt = Mock()
        rt.should_stop.return_value = False
        with patch.object(qa,"_run_native",side_effect=[busy,42,busy]), patch.object(
                qa,"_native_policy",return_value=dict(provider="static_web")), patch.object(
                qa.time,"sleep") as sleep:
            self.assertEqual(qa._wait_for_static_slot({}, {}, rt, []),42)
            rt.should_stop.return_value = True
            with self.assertRaises(ValueError):
                qa._wait_for_static_slot({}, {}, rt, [])
            sleep.assert_called_once_with(1)

    def test_large_qa_groups_and_limits(self):
        from supervisor.sprint_runtime import department_budget
        criteria = [dict(id=i,target=dict(platform="web")) for i in range(27)]
        grouped = final_qa._ordinary_groups(criteria,{})
        self.assertEqual([len(g) for g in grouped],[4,4,4,4,4,4,3])
        self.assertEqual(sum(grouped,[]),criteria)
        local = [dict(r,target=dict(platform="any",capability="cli")) for r in criteria]
        ordinary = final_qa._ordinary_groups(local,{})
        self.assertEqual([len(g) for g in ordinary],[12,12,3])
        self.assertEqual(sum(ordinary,[]),local)
        self.assertEqual(final_qa._ordinary_groups(criteria,{"pinned":{}}), [criteria])
        binding = dict(department="qa",criterion_keys=criteria)
        self.assertEqual(department_budget({},binding),1620)
        self.assertEqual(department_budget(dict(department_budgets={"qa":60}),binding),60)
        self.assertEqual(department_budget({},dict(binding,department="engineering")),600)

    def test_static_repeat_requires_identical_approved_candidate(self):
        from supervisor.sprint_runtime import file_ref
        row = dict(id="C1",target_key="web")
        rt = SimpleNamespace(config=dict(state_dir=str(self.root),
            native_qa=dict(builds=dict(web=dict(provider="static_web")))))
        assignment = dict(schema_version=1,purpose="final",project_id="p",contract_sha256="a"*64,
            candidate_manifest_sha256="b"*64,operation_id="operation",assignment_id="fresh",
            sprint_id=None,criteria=[row],candidate=dict(tree_id="same"),test_scope=dict(oracle_ref={"path":"plan"}))
        script = dict(method="browser",id="repeated")
        receipt = self.root/"runs"/"cycle"/"evidence"/"old.json"
        governance.atomic(receipt,dict(assignment,assignment_id="old",method="browser",status="passed",
                                      assertion_request=dict(dynamic_browser=script)))
        ledger = {cc.criterion_key(row):dict(status="passed",current_evidence=file_ref(receipt))}
        governance.atomic(self.root/"state.json",dict(criteria=ledger))
        with patch.object(qa,"_validate_selection",side_effect=lambda req,*args:req) as validate:
            proposal = qa._repeat_static_plan(assignment,rt,{})
            self.assertEqual(proposal["assignment_id"],"fresh")
            self.assertEqual(proposal["observations"],[script])
            self.assertNotIn("status",proposal)
            self.assertIsNone(qa._repeat_static_plan(dict(assignment,contract_sha256="c"*64),rt,{}))
            self.assertIsNone(qa._repeat_static_plan(dict(assignment,candidate=dict(tree_id="other")),rt,{}))
            receipt.write_text("{}")
            self.assertIsNone(qa._repeat_static_plan(assignment,rt,{}))
            validate.assert_called_once()

    def test_only_released_static_browser_retries_file_lock(self):
        from native_qa import integration
        from unittest.mock import Mock
        cfg = dict(state_dir=str(self.root), native_qa=dict(builds=dict(web=dict(provider="static_web"))))
        runtime = SimpleNamespace(config=cfg, should_stop=lambda:False)
        manager = Mock()
        locked = PermissionError("Permission denied: local-web/owned/ready.json")
        with patch.object(qa,"_run_native",side_effect=[locked,["fresh"],locked,locked]) as run, \
             patch.object(integration,"policy",return_value=dict(project="P")), \
             patch.object(integration,"manager",return_value=manager),patch.object(qa.time,"sleep"):
            manager.status.return_value = dict(leases=[])
            self.assertEqual(qa._measure_web({}, {}, runtime, []),["fresh"])
            manager.status.return_value = dict(leases=[dict(project="P")])
            with self.assertRaises(PermissionError):
                qa._measure_web({}, {}, runtime, [])
            cfg["native_qa"]["builds"]["web"]["provider"]="web"
            with self.assertRaises(PermissionError):
                qa._measure_web({}, {}, runtime, [])
            self.assertEqual(run.call_count,4)

    def test_uniform_grid_adds_measurement_without_replacing_assertion(self):
        grid = dict(operation="assert", operator="equal", selector="grid:8:8:.cell", expected="#ffffff")
        cell = dict(grid, selector="pixel:50:50:.cell:nth-child(1)", expected="#ff0000")
        click = dict(operation="click",selector="#clear")
        original = dict(method="browser",actions=[cell,click,grid])
        updated = qa._grid_baseline(original)
        self.assertEqual(updated["actions"], [cell,click,grid,dict(cell,expected="#ffffff")])
        self.assertEqual(original["actions"], [cell,click,grid])
        unrelated = dict(original,actions=[cell,click,dict(grid,selector="grid:8:8:.other")])
        self.assertEqual(qa._grid_baseline(unrelated),unrelated)

    def test_grid_geometry_and_export_bounds(self):
        from native_qa import browser_runner
        from unittest.mock import Mock
        page = Mock()
        page.screenshot.return_value = b"capture"
        cells = Mock()
        cells.count.return_value = 4
        items = [Mock() for _ in range(4)]
        cells.all.return_value = items
        for i, item in enumerate(items):
            item.bounding_box.return_value = dict(x=i%2*10,y=i//2*10,width=10,height=10)
        png, points = browser_runner.grid_points(page,cells,2,2)
        self.assertEqual(png, b"capture")
        self.assertEqual(points, [[5,5],[15,5],[5,15],[15,15]])
        items[1].bounding_box.return_value["x"] = 9
        with self.assertRaisesRegex(ValueError, "overlap"):
            browser_runner.grid_points(page,cells,2,2)
        with self.assertRaisesRegex(ValueError, "dimensions"):
            browser_runner.grid_points(page,cells,4,4)
        with self.assertRaisesRegex(ValueError, "No measured PNG"):
            browser_runner.sample_pixel(None,page,None,
                dict(selector="png:20:50:export",operator="equal"),None)
        with self.assertRaisesRegex(ValueError, "percentage"):
            browser_runner.sample_pixel(None,page,None,
                dict(selector="pixel:100:0:#canvas",operator="equal"),None)

    def test_registered_browser_counts_and_legacy_target(self):
        target = dict(platform="web", capability="local headless browser")
        self.assertEqual(qa._oracle_methods(dict(target=target)), ["browser"])
        plan = dict(required_observations=[dict(description="No external resource requests")])
        self.assertTrue(qa._browser_request_trace(plan))
        plan = dict(required_observations=[dict(description="Record zero external network requests")])
        self.assertTrue(qa._browser_request_trace(plan))
        for description, accepted in [
                ("Works without installation, server or external requests.", True),
                ("Runs without any external network requests.", True),
                ("Without setup. Allow external requests.", False),
                ("No external requests and no transient input events.", False)]:
            self.assertEqual(qa._browser_request_trace(
                dict(required_observations=[dict(description=description)])), accepted)
        plan["required_observations"].append(dict(description="No unrelated input events"))
        self.assertFalse(qa._browser_request_trace(plan))
        ref = self.root / "trace.json"
        def verify(counts):
            governance.atomic(ref, dict(results=[dict(request_counts=dict(local=n, external=e),
                routing="same-origin only, other routes aborted, service workers blocked",
                request_events=[dict(sequence=i+1,scope="local") for i in range(n)]) for n,e in counts]))
            qa.evidence.browser_requests(dict(native_refs=[qa.evidence.reference(ref)],
                assertion_request=dict(dynamic_browser=dict(actions=[{}, {}]))))
        verify([(1,0),(3,0)])
        for counts in [[(1,0)], [(1,0),(2,1)], [(2,0),(1,0)], [(0,0),(0,0)]]:
            with self.assertRaises(ValueError):
                verify(counts)

    def test_qa_attempts_and_blocked_verdicts(self):
        for attempted, verdict in [(True, "blocked"), (False, "untested")]:
            check = dict(name="A", target="Web", attempted=attempted)
            log = []
            qa_activity._include_verdict(check, dict(id="A", status="blocked",
                observed="Missing independent assessment"), [], log, "now")
            self.assertEqual(check["status"], verdict)
            self.assertIn(verdict.capitalize(), log[0]["message"])

    def test_partial_selection_retries_only_missing(self):
        from unittest.mock import Mock
        rows = [dict(id=letter, target_key="web", target={"capability":"browser"},
                     expected="Use shared label" if letter == "A" else "Reset")
                for letter in "ABC"]
        rows[2]["target"] = {"capability":"api"}
        assignment = dict(schema_version=1,project_id="project",assignment_id="assignment",
            operation_id="op",contract_sha256="a"*64,sprint_id=None,candidate_manifest_sha256="b"*64,
            criteria=rows,test_scope={},delivery={})
        def request(*ids):
            return dict(qa._header(assignment), observations=[
                dict(criterion_keys=[dict(criterion_id=i,target_key="web")]) for i in ids])
        runtime = SimpleNamespace(should_stop=lambda:False, invoke=Mock(return_value=request("B")))
        with patch.object(qa,"_validate_selection",side_effect=lambda req,*args:req):
            result = qa._retry_individual_plans(assignment,runtime,"",assignment,request("A","C"))
        self.assertEqual(runtime.invoke.call_count,1)
        packet = runtime.invoke.call_args.args[-1]
        self.assertEqual(packet["criteria"], [rows[1]])
        self.assertEqual(packet["related_expectations"], ["Use shared label"])
        self.assertNotIn("related_expectations", assignment)
        self.assertEqual(result,request("A","C","B"))

    def test_qa_activity(self):
        from json import dumps
        read = lambda suffix="": service_web.get(None, self.root, "/api/qa-runs" + suffix)
        self.assertEqual(read()["runs"], [])
        state = self.root / "agency/profile/state"
        governance.atomic(state.parent / "project.json", {"state_dir":str(state)})
        live = state / "runs/cycle-000003-abcdef"
        older = live.with_name("cycle-000001-abc")
        scope = dict(project_id="sample", contract_sha256="approved")
        binding = dict(scope, department="qa", purpose="final", created_at=governance.utc(),
                       criterion_keys=[dict(criterion_id="C1", target_key="any")])
        row = dict(id="C1",target_key="any",target={"platform":"any"})
        for path in (older, live):
            governance.atomic(path/"assignment.json", dict(binding, assignment_id=path.name))
            governance.atomic(path/"department-assignment.json", dict(assignment_id=path.name, criteria=[dict(row,expected="Save changes")]))
        governance.atomic(live.with_name("cycle-000002-abc")/"assignment.json",dict(binding, department="engineering"))
        (live/"evidence").mkdir()
        runtime = SimpleNamespace(cycle=live)
        qa_activity.note(runtime,"start")
        qa_activity.note(runtime,"missing",[row],detail="Independent event capture unavailable")
        qa_activity.note(runtime,"plan",[row],detail="Component checks")
        qa_activity.note(runtime,"correction",[row],detail="Missing baseline")
        qa_activity.note(runtime,"test",[row])
        qa_activity.note(runtime,"done",[row])
        qa_activity.note(runtime,"private prompt")
        report = dict(assignment_id=older.name,status="failed",results=[dict(row,status="failed",observed="private prompt")])
        governance.atomic(older/"department-result.json",report)
        data = dict(scope,active={"assignment_id":live.name,"kind":"qa"},
                    processed_results={older.name:dict(digest=governance.digest(report),disposition="failed")})
        governance.atomic(state/"state.json",data)
        view = read()
        self.assertEqual([x["status"] for x in view["runs"]],["running","failed"])
        self.assertEqual(view["detail"]["checks"][0]["status"],"processed")
        messages = [event["message"] for event in view["detail"]["log"]]
        self.assertIn("Testing unavailable · Independent event capture unavailable · C1", messages)
        self.assertIn("Choosing tests for the approved criteria · Component checks · C1", messages)
        self.assertIn("Correcting the proposed checks · Missing baseline · C1", messages)
        self.assertIn("Running checks", dumps(view))
        self.assertIn("Save changes", dumps(view))
        with patch("dashboard_data.pid_alive", return_value=False):
            self.assertIsNone(read()["current"])
        self.assertNotIn("private prompt",dumps(view))
        historical = read("?run="+older.name)
        self.assertEqual(historical["current"],live.name)
        self.assertEqual(historical["detail"]["checks"][0]["status"],"failed")
        self.assertNotIn("private prompt",dumps(historical))
        self.assertIsNone(read("?run=../../bad")["detail"])
        governance.atomic(older/"department-result.json",dict(report,status="passed"))
        self.assertEqual(read("?run="+older.name)["detail"]["status"],"unavailable")
        governance.atomic(state/"state.json",dict(data,reconciliation_required=True))
        self.assertIsNone(read()["current"])

    def test_recovery_switch(self):
        cfg = dict(state_dir=str(self.root/"agency/intakes/sample/profile/state"))
        get = lambda: service_web.get(None, self.root, "/api/settings")["qa_recovery"]
        save = lambda pref, enable: service_web.mutate(None,self.root,"qa-recovery",dict(pref,enabled=enable))
        self.assertFalse(qa_activity.enabled(cfg))
        self.assertTrue(qa_activity.enabled(dict(cfg,recovery={"enabled":True})))
        before = get()
        with self.assertRaises(ValueError):
            save(before,"false")
        save(before,True)
        self.assertTrue(qa_activity.enabled(cfg))
        with self.assertRaises(ValueError):
            save(before,False)
        save(get(),False)
        self.assertFalse(qa_activity.enabled(cfg))

    def test_combined_component_review(self):
        from supervisor.observation_evidence import reference
        row = dict(id="A", target_key="k", target=dict(platform="windows", capability="component"),
                   expected="Inspect source imports and startup")
        builds = {"windows": {"provider":"windows_python_source"}}
        self.assertTrue(final_qa._desktop_target("windows", builds, row, {}, {}))
        for plan, registry in [({"independent_trace":True}, {}), ({}, {"test":{"requirements":["A"]}})]:
            self.assertFalse(final_qa._desktop_target("windows", builds, row, plan, registry))
        self.assertFalse(final_qa.source_component(dict(row, expected="Check calculation"), builds))
        self.assertFalse(final_qa.source_component(row, {"windows":{"provider":"other"}}))
        oracle = dict(schema_version=3, criteria=[dict(criterion_id="A", target_key="k",
                      expected_sha256=governance.digest(row), required_observations=[dict(id="effect")])])
        with self.assertRaises(ValueError):
            qa._matching_plans(oracle, row, dict(method="native"), {})
        self.assertTrue(qa._matching_plans(oracle, row, dict(method="native"), {}, inspection=True))
        path = self.root / "main.py"
        path.write_bytes(b"import sys\n")
        manifest = self.root / "manifest.json"
        governance.atomic(manifest, dict(files={"main.py":reference(path)["sha256"]}))
        files = final_qa.component_inputs(dict(identity_file=str(manifest), manifest_sha256=reference(manifest)["sha256"]), "main.py")
        runtime = SimpleNamespace(stage=self.root)
        self.assertEqual(final_qa.inspection_text(runtime, files), {"main.py":"import sys\n"})
        path.write_bytes(b"import os\n")
        with self.assertRaises(ValueError):
            final_qa.inspection_text(runtime, files)

    def test_windows_python_source(self):
        from native_qa import windows_source as ws
        self.assertEqual(ws.entrypoint("& 'C:/Python/python.exe' -E -s -S -B -m demo"), "-m demo")
        self.assertEqual(ws.entrypoint("py -3 main.py"), "main.py")
        for line in ("python -c evil", "python ../main.py", "python -m demo && echo",
                     "py -3.99 main.py", "python -x.py", "python3.99 main.py"):
            self.assertIsNone(ws.entrypoint(line))
        names = ["demo/__main__.py", "demo/view.py", "other/a.py", "demo/.env",
                 "demo/venv/a.py", "demo/secrets.py", "demo/payload.exe"]
        self.assertEqual(ws.sources("-m demo", names), names[:2])
        for extra in ("demo/../other.py", "demo/CON.py", "demo/VIEW.py"):
            with self.assertRaises(ValueError):
                ws.sources("-m demo", names + [extra])
        (self.root/"main.py").write_text("changed")
        with patch.object(ws, "runtime_files", return_value={}), patch.object(ws.subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "changed during staging"):
                ws.stage(ws.recipe("main.py", {}), self.root, {"main.py":"0"*64}, self.root/"artifact", lambda:False)
            run.assert_not_called()

    def test_persistent_readiness_detects_missing_runtime(self):
        runtime = self.root/"browser"
        runtime.touch()
        reg = dict(verified=True, runtime=dict(browser=str(runtime),python=str(runtime)))
        governance.atomic(self.root/"health-static_web.json",
                          dict(ok=True, registration=readiness.contracts.digest(reg), checked=1, roles=["browser"]))
        with patch.object(readiness.setup,"registered_capabilities",return_value={"static_web":reg}):
            self.assertEqual(readiness.inventory(self.root)["static_web"]["roles"], ["browser"])
            runtime.unlink()
            info = readiness.inventory(self.root)["static_web"]
            self.assertEqual(info["status"], "error")
            self.assertEqual(info["roles"], [])

    def test_setup_and_persistent_readiness(self):
        view = service_web.get(None,self.root,"/api/infrastructure")
        service_web.mutate(None,self.root,"infrastructure-installation",
                           dict(root="@managed",revision=view["revision"]))
        root = service_web.native_root(self.root)
        self.assertTrue((root/".supervisor-native-qa").is_file())
        iso = self.root/"windows.iso"
        iso.write_bytes(b"not a real ISO")
        args = dict(platform="windows",media=str(iso),authorize=True,licenses=True)
        with patch.object(readiness.qemu,"toolchain",return_value=dict(root="test",accel="tcg")):
            with self.assertRaises(ValueError):
                readiness.command(root,dict(args,licenses=False))
            self.assertIn("--windows-install-sha256",readiness.command(root,args))
        reg = {"verified":True}
        with patch.object(readiness.setup,"registered_capabilities",return_value={"windows":reg}), \
             patch.object(readiness,"verify",return_value=reg), patch.object(readiness,"exercise",return_value={}):
            readiness.run(root,"infra.check",args,"check")
            self.assertEqual(readiness.inventory(root)["windows"]["status"],"ready")
            before = readiness.inventory(root)["windows"]
            with patch.object(readiness.time, "time", return_value=readiness.time.time()+365*86400):
                self.assertEqual(readiness.inventory(root)["windows"], before)
                self.assertFalse(before["check_due"])
            reg["template"]="another"
            self.assertFalse(readiness.inventory(root)["windows"]["check_due"])
            self.assertEqual(readiness.inventory(root)["windows"]["status"],"attention")

    def test_console(self):
        root = self.root
        identity = "a"*32
        directory = root/"manual"/identity
        directory.mkdir(parents=True)
        governance.atomic(directory/"vm.json",dict(name="sqa-"+identity,disk=str(directory/"guest.qcow2"),qmp_port=1))
        with console._db(root) as db:
            db.execute("INSERT INTO instances VALUES (?,?,?,?,?,?,?)",(identity,"linux","v",2048,"ready",0,1))
        def send(*args,query,arguments):
            if query=="screendump":
                Path(arguments["filename"]).write_bytes(b"P6\n1 1\n255\nabc")
        with patch.object(browser_console.qemu,"qmp",side_effect=send) as qmp:
            self.assertTrue(browser_console.interact(root,dict(instance=identity,op="frame")).startswith(b"\x89PNG"))
            browser_console.interact(root,dict(instance=identity,op="keys",codes=["ctrl","alt","delete"]))
            browser_console.interact(root,dict(instance=identity,op="pointer",x=10,y=20,button="left",down=True))
            for request in [dict(instance="b"*32,op="frame"),dict(instance=identity,op="quit"),
                            dict(instance=identity,op="pointer",x=-1,y=0)]:
                with self.assertRaises(ValueError):
                    browser_console.interact(root,request)
            self.assertEqual(qmp.call_count,3)

    def test_system_without_storage(self):
        from supervisor import desktop_tools as tools
        from supervisor.observation_evidence import profile_observations
        from unittest.mock import Mock
        capture = tools.ProfileCapture(None, runtime=object())
        user = "a"*64
        env = " ".join([user, "account_block", "7", "0"] + ["b"*64]*4)
        fact = user+" standard denied unmeasured"
        client = capture.client = Mock(state={}, discovery=dict(profile_switch=True),lease={"id":"L"})
        client._exchange.side_effect = [fact,env]
        with patch.object(tools,"_running_network",return_value=dict(backend="qemu")):
            capture.sample(0,"image")
        self.assertEqual([c.args[0] for c in client._exchange.call_args_list],["facts system","environment"])
        sample, = capture.records
        self.assertEqual(sample["system"]["installer_events"],0)
        step = dict(verb="expect",label="readout:display:1")
        scenario = dict(steps=[step])
        req = dict(dynamic_desktop=scenario,profile_samples=[sample])
        receipt = dict(assertion_request=req,actions=[dict(selector="screen:readout")])
        def observed():
            rows = [dict(screenshot_sha256="image",actual="unmeasured")]
            return profile_observations(receipt,dict(lease="L"),rows)
        record, = observed()
        self.assertEqual(record["storage"],"unmeasured")
        self.assertEqual(record["lf_matches"],[])
        self.assertEqual(record["exact_utf8_matches"],[])
        for changes in (dict(storage="absent"),dict(screenshot="wrong"),dict(lease="other"),dict(system=None)):
            req["profile_samples"]=[dict(sample,**changes)]
            with self.assertRaises(ValueError):
                observed()
        req["profile_samples"]=[sample]
        scenario["local_text_file"]="Example/state.txt"
        with self.assertRaises(ValueError):
            observed()
        client._exchange.side_effect=[fact.replace("unmeasured","absent")]
        with self.assertRaises(ValueError):
            capture.sample(0,"image")
        client.discovery={}
        with self.assertRaises(ValueError):
            capture.sample(0,"image")

    def test_profile_observation_binding(self):
        import hashlib
        from supervisor.desktop_tools import profile_key
        from supervisor.observation_evidence import profile_observations
        local = profile_key("Example/result.txt")
        self.assertEqual(profile_key("roaming:Example/result.txt"), "roaming " + local)
        for path in ["roaming:../x.txt","roaming:dir/aux.txt","roaming:roaming:d/a.txt","../x.txt","c:/x.txt","dir/aux.txt","dir/x.exe","foo/bar/x.txt","dir/a.txt:ad"]:
            with self.assertRaises(ValueError):
                profile_key(path)
        label="readout:display:1"
        scenario=dict(steps=[dict(verb="expect",label=label)],local_text_file="Sample/data.txt")
        digest=hashlib.sha256(b"result").hexdigest()
        reading=dict(action=0,lease="one",token="standard",screenshot="frame",user_sha256="a"*64,
                     storage=digest+":"+digest,account_sink="denied")
        req=dict(dynamic_desktop=scenario,profile_samples=[reading])
        receipt=dict(assertion_request=req,actions=[dict(selector="screen:readout")])
        frames=[dict(actual="result",screenshot_sha256="frame")]
        self.assertEqual(profile_observations(receipt,dict(lease="one"),frames)[0]["exact_utf8_matches"],[0])
        with self.assertRaises(ValueError):
            profile_observations(receipt,dict(lease="two"),frames)
        frames[0]["screenshot_sha256"]="different"
        with self.assertRaises(ValueError):
            profile_observations(receipt,dict(lease="one"),frames)

    def test_no_future_storage_matches(self):
        import hashlib
        from supervisor.observation_evidence import profile_observations
        steps=[dict(verb="click",label="point:1:1"),dict(verb="expect",label="readout:display:1")]
        digest=hashlib.sha256(b"new").hexdigest()
        before=dict(action=-1,lease="one",token="exited",screenshot=None,user_sha256="a"*64,
                    storage=digest+":"+digest,account_sink="none")
        after=dict(before,action=1,token="standard",screenshot="frame",account_sink="denied")
        req=dict(dynamic_desktop=dict(steps=steps,local_text_file="Sample/state.txt"),profile_samples=[before,after])
        receipt=dict(assertion_request=req,actions=[{},dict(selector="screen:readout")])
        frames=[{},dict(actual="new",screenshot_sha256="frame")]
        results=profile_observations(receipt,dict(lease="one"),frames)
        self.assertEqual([r["exact_utf8_matches"] for r in results],[[],[1]])

    def test_profile_round_trip(self):
        from supervisor.observation_evidence import profile_observations
        switch=dict(verb="click",label="point:1:120")
        expect=dict(verb="expect",label="readout:display:1")
        steps=[expect,switch,expect,switch,expect]
        samples=[dict(lease="lease",action=-1 if i%2 else i,user_sha256=s*64,
                      screenshot=None if i%2 else str(i),storage="absent",
                      account_sink="none" if i%2 else "denied",
                      token="exited" if i%2 else "standard") for i,s in enumerate("aabba")]
        req=dict(dynamic_desktop=dict(steps=steps,local_text_file="Example/file.txt"),profile_samples=samples)
        receipt=dict(assertion_request=req,actions=[{}]*5)
        frames=[dict(screenshot_sha256=str(i)) for i in range(5)]
        self.assertEqual(profile_observations(receipt,dict(lease="lease"),frames),[dict(
            s,exact_utf8_matches=[],lf_matches=[]) for s in samples])
        for i in range(5):
            user=samples[i]["user_sha256"]
            samples[i]["user_sha256"]="a"*64 if user=="b"*64 else "b"*64
            with self.assertRaises(ValueError):
                profile_observations(receipt,dict(lease="lease"),frames)
            samples[i]["user_sha256"]=user

    def test_session_geometry_and_selection(self):
        from supervisor.desktop_tools import ProfileCapture
        from supervisor.observation_evidence import profile_observations
        from unittest.mock import Mock
        steps=[dict(verb="click",label="point:140:160"),
               dict(verb="key",label="focus",value="ctrl+a"),
               dict(verb="key",label="focus",value="ctrl+c"),
               dict(verb="expect",label="readout:display:1",value="result")]
        client=Mock(lease={"id":"one"},state={})
        client._exchange.side_effect=["110 120 410 420","a"*64+" standard denied absent"]
        capture=ProfileCapture("Demo/state.txt",steps)
        capture.origin=[60,70,360,370]
        capture.client=client
        self.assertEqual(capture.locate(client,"click 140 160"),"click 190 210")
        capture.space_count=(2,"crlf")
        capture.sample(3,"frame")
        req=dict(dynamic_desktop=dict(steps=steps,local_text_file="Demo/state.txt"),profile_samples=capture.records)
        receipt=dict(assertion_request=req,actions=[{}]*4)
        args=receipt,dict(lease="one"),[{}, {}, {}, dict(screenshot_sha256="frame")]
        self.assertEqual(profile_observations(*args)[0]["copied_spaces"],2)
        steps[1]["value"]="home"
        with self.assertRaises(ValueError):
            profile_observations(*args)
        steps[1]["value"]="ctrl+a"
        capture.records[0]["window_points"][0]["point"][0]+=1
        with self.assertRaises(ValueError):
            profile_observations(*args)

    def test_point_frame_guard(self):
        from supervisor.desktop_readings import point_pixels
        def frame(pixels):
            return b"P6\n24 24\n255\n"+pixels
        data=bytearray(24*24*3)
        digest=point_pixels(frame(data),[12,12])
        data[0]=1
        self.assertEqual(digest,point_pixels(frame(data),[12,12]))
        data[(12*24+12)*3]=1
        self.assertNotEqual(digest,point_pixels(frame(data),[12,12]))
        with self.assertRaises(ValueError):
            point_pixels(frame(data),[0,0])

    def test_measured_qemu_network(self):
        from supervisor.desktop_tools import _network_policy
        state=dict(pid=4,name="sqa-control",disk="disk",endpoint=dict(port=4321))
        net="user,id=net0,restrict=on,hostfwd=tcp:127.0.0.1:4321-:9443,guestfwd=tcp:10.0.2.100:9444-chardev:isolationsink"
        argv=["qemu","-name","sqa-control","-device","e1000e,netdev=net0","-chardev","null,id=isolationsink",
              "-drive","file=disk,if=ide","-netdev",net]
        self.assertEqual(_network_policy(argv,state)["netdev"],net)
        for altered in [argv+["-nic","user"],argv+["-netdev",net],argv[:-1]+[net.replace("on","off")],
                        argv[:-3]+["file=another,if=ide","-netdev",net]]:
            with self.assertRaises(ValueError):
                _network_policy(altered,state)

    def test_live_target_binding(self):
        from supervisor.desktop_readings import _resolve_target
        control=dict(role="Button",name="Apply",enabled=True,bounds=[10,20,40,30])
        moved=dict(control,bounds=[50,60,40,30])
        self.assertEqual(_resolve_target([control],[moved],[20,30],[20,30]),([70,75],moved))
        for tree in ([],[moved,moved],[dict(moved,enabled=False)],[dict(moved,name="other")]):
            with self.assertRaises(ValueError):
                _resolve_target([control],tree,[20,30],[20,30])
        pane=dict(moved,name="",role="Pane")
        self.assertEqual(_resolve_target([pane],[pane],[63,64],[63,64]),([63,64],pane))

    def test_guest_review_identity(self):
        import hashlib
        from native_qa import windows_source, contracts
        from inventory import sha
        folder=self.root/"native-qa"
        frames=folder/"visual-evidence"
        frames.mkdir(parents=True)
        (self.root/"evidence").mkdir()
        sample=bytes([80,54,10,49,32,49,10,50,53,53,10,1,2,3])
        path=frames/"frame"
        path.write_bytes(sample)
        digest=sha(path)
        path=path.rename(frames/(digest+".ppm"))
        row=dict(screenshot_sha256=digest,screenshot_path=str(path))
        result=dict(receipt=dict(visual_results=[row],observer_isolation="host_qmp",launch_reused=True))
        record=folder/"record.json"
        governance.atomic(record,dict(platform="windows",deployment=dict(artifact_sha256="bound"),
                                     candidate={},results=[result]))
        recipe=dict(provider="windows_python_source",adapter=contracts.digest(windows_source.ADAPTER),
                    runtime_digest="inventory",entry="sample.py")
        runtime=SimpleNamespace(config=dict(state_dir=str(self.root),native_qa=dict(builds=dict(windows=recipe))),
                                cycle=self.root)
        receipt=dict(native_refs=[qa.evidence.reference(record)],assertion_request=dict(
            dynamic_desktop=dict(steps=[dict(verb="expect",label="readout",value="sample")])))
        measured={}
        with patch.object(windows_source.SourceBuilds,"resolve",return_value=dict(artifact_sha256="bound")) as build:
            qa._desktop_review_context(receipt,runtime,[],measured)
            self.assertEqual(measured["screenshots"][0]["sha256"],digest)
            self.assertEqual(measured["source_launch"]["entry"],"sample.py")
            build.return_value=dict(artifact_sha256="unrelated")
            with self.assertRaises(ValueError):
                qa._desktop_review_context(receipt,runtime,[],{})
            build.return_value=dict(artifact_sha256="bound")
            # Seven distinct states followed by a return to the first one.
            rows = [dict(row, actual="0")]
            for i in range(1, 7):
                frame = sample[:-1] + bytes([i + 3])
                frame_id = hashlib.sha256(frame).hexdigest()
                middle = frames / (frame_id + ".ppm")
                middle.write_bytes(frame)
                rows.append(dict(screenshot_sha256=frame_id, screenshot_path=str(middle), actual=str(i)))
            rows.append(rows[0])
            result["receipt"]["visual_results"] = rows
            governance.atomic(record, dict(platform="windows", deployment=dict(artifact_sha256="bound"),
                                           candidate={}, results=[result]))
            receipt["native_refs"] = [qa.evidence.reference(record)]
            receipt["assertion_request"]["dynamic_desktop"]["steps"] *= len(rows)
            attached = []
            qa._desktop_review_context(receipt, runtime, attached, measured)
            self.assertEqual(len(attached), 7)
            self.assertEqual([(s["action_index"], s["image_number"]) for s in measured["screenshots"]],
                             list(enumerate([1, 2, 3, 4, 5, 6, 7, 1])))
            middle.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                qa._desktop_review_context(receipt,runtime,[],{})

    def test_empty_editor_readout(self):
        from supervisor.desktop_tools import normalize_step, visual_action, require_readout_change
        from supervisor.desktop_readings import reader
        from unittest.mock import Mock
        blank = dict(verb="expect",label="readout:editor:1",value="")
        self.assertEqual(normalize_step(blank), blank)
        self.assertEqual(visual_action(blank),dict(operation="assert",selector="screen:readout",
                                                   operator="equal",expected=""))
        require_readout_change([blank,dict(verb="key",label="focus",value="1"),dict(blank,value="1")])
        with self.assertRaises(ValueError):
            visual_action(dict(blank,label="readout:button:1"))
        runtime = Mock()
        with patch("supervisor.desktop_readings.image_file", return_value="frame"):
            runtime.invoke.return_value = {"text":None}
            with self.assertRaises(ValueError):
                reader(runtime,[blank])({})
            runtime.invoke.return_value = {"text":""}
            self.assertEqual(reader(runtime,[blank])({}),"")

    def test_window_zoom(self):
        from supervisor.sprint_runtime import Runtime
        from types import SimpleNamespace
        runtime=SimpleNamespace(readout_frame="full",detail_frame="zoom")
        args=["--skip-git-repo-check"]
        Runtime._attach_review_frames(runtime,"qa_readout",args)
        self.assertEqual(args[:-1],["--image","full","--image","zoom"])
        runtime.point_reference="original"
        args=["--skip-git-repo-check"]
        Runtime._attach_review_frames(runtime,"qa_readout",args)
        self.assertEqual(args[:-1],["--image","original","--image","full"])
        from supervisor.desktop_readings import _magnified_window,_detail_view
        import hashlib
        raw=b"P6\n3 2\n255\n"+bytes(range(18))
        rect=[1,0,3,2]
        self.assertEqual(_magnified_window(raw,rect),b"P6\n8 8\n255\n"+
            (bytes(range(3,6))*4+bytes(range(6,9))*4)*4+
            (bytes(range(12,15))*4+bytes(range(15,18))*4)*4)
        self.assertIsNone(_magnified_window(raw,[-1,0,3,2]))
        with self.assertRaises(ValueError):
            _magnified_window(raw[:-1],rect)
        path=self.root/"tiny.ppm"
        path.write_bytes(raw)
        report=dict(screenshot_path=str(path),screenshot_sha256=hashlib.sha256(raw).hexdigest())
        target=Path(_detail_view(report,rect,self.root))
        self.assertEqual(path.read_bytes(),raw)
        target.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            _detail_view(report,rect,self.root)
        with self.assertRaises(ValueError):
            _detail_view(dict(report,screenshot_sha256="wrong"),rect,self.root)

    def test_abstention_same_frame(self):
        from supervisor.desktop_readings import reader
        from unittest.mock import Mock
        step=dict(verb="expect",label="readout:display:1",value="hidden goal")
        with patch("supervisor.desktop_readings.image_file",return_value="bound") as checked:
            for texts in [(None,"a","a"),(None,"a","b"),(None,None),("b",)]:
                runtime=Mock()
                runtime.invoke.side_effect=[dict(text=t) for t in texts]
                read=reader(runtime,[step])
                frame=dict(screenshot_sha256="fixed")
                if texts in [(None,"a","b"),(None,None)]:
                    with self.assertRaises(ValueError):
                        read(frame)
                else:
                    self.assertEqual(read(frame),texts[-1])
                self.assertEqual(runtime.invoke.call_count,len(texts))
                self.assertNotIn("hidden goal",str(runtime.invoke.call_args_list))
                self.assertTrue(all(call.args==(frame,) for call in checked.call_args_list))

    def test_bound_readout(self):
        from supervisor.desktop_tools import visual_action, require_readout_change
        from supervisor.desktop_readings import reader
        from unittest.mock import Mock
        one=dict(verb="expect",label="readout:editor:1",value="unseen")
        two=dict(one,label="readout:button:2",value="different")
        key=dict(verb="key",label="focus",value="1")
        self.assertEqual(visual_action(one)["operator"], "equal")
        with self.assertRaises(ValueError):
            visual_action(dict(one,label="readout:prompt:2"))
        with self.assertRaises(ValueError):
            require_readout_change([one,key,two])
        require_readout_change([one,key,dict(two,label=one["label"])])
        runtime=Mock()
        runtime.invoke.return_value={"text":"observed"}
        read=reader(runtime,[one,key,two])
        with patch("supervisor.desktop_readings.image_file", return_value="frame"):
            self.assertEqual(read({}),"observed")
            self.assertNotIn("unseen",str(runtime.invoke.call_args))
            self.assertIn("editor",str(runtime.invoke.call_args))
            read({})
            self.assertIn("button",str(runtime.invoke.call_args))
            with self.assertRaises(ValueError):
                read({})

    def test_label_text_node(self):
        plan = dict(literals=["Alpha"], requires_change=False, independent_trace=False)
        action = dict(operation="assert",selector="xpath=//label[text()[normalize-space(.)='Alpha']]",
                      operator="equal",expected="Alpha"+chr(10)+"More")
        scenario = dict(method="browser", criterion_keys=[dict(criterion_id="demo")], actions=[action])
        qa._behavior_selection(plan, scenario, False)
        for wrong in [dict(operator="contains"), dict(expected="Alphabet"+chr(10)+"More"),
                      dict(selector="label"), dict(selector=action["selector"]+" | //*"),
                      dict(expected="Not Alpha"), dict(selector=action["selector"].replace("Alpha","Beta"))]:
            with self.assertRaises(ValueError):
                qa._behavior_selection(plan, dict(scenario,actions=[dict(action,**wrong)]), False)

    def test_browser_missing_literal(self):
        plan = dict(literals=["Alpha","Beta"], requires_change=False, independent_trace=False)
        scenario = dict(method="browser", criterion_keys=[dict(criterion_id="demo")],
                        actions=[dict(operation="assert",selector="label",operator="equal",expected="Alpha Beta")])
        with self.assertRaisesRegex(ValueError, "demo.*Alpha.*Beta"):
            qa._behavior_selection(plan, scenario, False)
        for text in plan["literals"]:
            scenario["actions"].append(dict(operation="assert",selector="span."+text,operator="equal",expected=text))
        qa._behavior_selection(plan, scenario, False)

    def test_worker_context(self):
        env, worker = self.root / "env.json", self.root / "worker.json"
        governance.atomic(env, dict(python_identity="inventory"))
        governance.atomic(worker, dict(state="released", job_drained=True,
                                       command_result=dict(appcontainer_capability_count=0)))
        row = dict(environment_ref=qa.evidence.reference(env), worker_refs=[qa.evidence.reference(worker)])
        self.assertEqual(qa._worker_context(row)["appcontainer_capability_counts"], [0])
        governance.atomic(worker, dict(state="changed"))
        with self.assertRaises(ValueError):
            qa._worker_context(row)

    def test_command_transition(self):
        key = [dict(criterion_id="test")]
        plan = dict(literals=["alpha"], requires_change=True, independent_trace=False)
        scenario = dict(method="local_command", criterion_keys=key, steps=[], assertions=[])
        for i, (arg, value) in enumerate([("a","alpha"),("b","beta"),("a","alpha")]):
            scenario["steps"].append(dict(id=str(i), cwd=".", argv=["python","example.py",arg]))
            for source, expected in (("stdout",value+chr(10)), ("exit_code",0)):
                scenario["assertions"].append(dict(criterion_keys=key, step_id=str(i), source=source,
                                                   expected=expected, operator="equals"))
        qa._behavior_selection(plan, scenario, False)
        for invalid in ("other.py", "example.py"):
            scenario["steps"][1]["argv"][1] = invalid
            if invalid == "example.py":
                scenario["assertions"][2]["expected"] = "alpha"+chr(10)
            with self.assertRaises(ValueError):
                qa._behavior_selection(plan, scenario, False)
        scenario["assertions"][2]["expected"] = "beta"+chr(10)
        scenario["assertions"].pop()
        with self.assertRaises(ValueError):
            qa._behavior_selection(plan, scenario, False)

    def test_source_preview_is_not_acceptance(self):
        from supervisor.desktop_tools import DesktopTools
        from unittest.mock import Mock
        tools = Mock()
        tools.launcher._exchange.side_effect = [TimeoutError(), "waiting", "ready:owned_foreground:1"]
        with patch("supervisor.desktop_tools.time.sleep"):
            self.assertTrue(DesktopTools.wait_for_window(tools))
        self.assertEqual([c.args for c in tools.launcher._exchange.call_args_list], [("collect",)] * 3)
        tools.launcher._exchange.side_effect = ["blocked:child_exit:1:unknown"]
        with self.assertRaisesRegex(ValueError, "Guest source launch failed"):
            DesktopTools.wait_for_window(tools)
        tools.guard.side_effect = TimeoutError("interrupted")
        with self.assertRaisesRegex(TimeoutError, "interrupted"):
            DesktopTools.wait_for_window(tools)
        from native_qa import host_visual
        from contextlib import nullcontext
        runtime = SimpleNamespace(cycle=self.root, should_stop=lambda:False, config={"native_qa":{
            "install_root":str(self.root), "builds":{"windows":{"provider":"windows_python_source"}}}})
        manager = SimpleNamespace(lease=lambda lease:dict(cancelled=False, expires=float("inf")))
        assignment = dict(delivery={},candidate_manifest_sha256="a"*64)
        row = dict(id="a",target_key="windows",target=dict(platform="windows",capability="native"))
        def decline(role, schema, prompt, packet):
            self.assertEqual(packet["untrusted_initial_screen"], "Settings")
            return dict(requires_interaction=False,steps=[])
        runtime.invoke = decline
        with patch.object(final_qa, "fresh_desktop", return_value=nullcontext((manager,1,{}))) as launch, \
             patch.object(final_qa, "DesktopTools") as session, \
             patch.object(host_visual,"observe",return_value=dict(text="Settings",screenshot_sha256="b"*64)), \
             patch.object(readiness,"verify"), patch.object(final_qa.time,"sleep"):
            discovery = session.return_value.__enter__.return_value.discover
            discovery.return_value = dict(status="available", tools=["click"], diagnostics=["health"])
            for _ in range(2):
                self.assertEqual(final_qa.desktop(assignment,runtime,row,{})["status"], "blocked")
            launch.assert_called_once()
            discovery.assert_called_once()
            with self.assertRaises(ValueError):
                final_qa.source_preview(dict(assignment,candidate_manifest_sha256="c"*64),runtime,row)

    def test_interaction_repair(self):
        steps = [dict(verb="click",label="Apply",value=""),dict(verb="expect",value="Applied",label="")]
        repair = [dict(steps[0],label="Save"),steps[1]]
        final_qa.preserve_expectations(steps,repair)
        with self.assertRaises(ValueError):
            final_qa.preserve_expectations(steps,[dict(steps[1],value="hello")])
        runtime = SimpleNamespace(config={"recovery":{"enabled":True},"native_qa":{"install_root":str(self.root)}},cycle=self.root,should_stop=lambda:False)
        from contextlib import nullcontext
        from supervisor import assisted_qa
        row=dict(id="a",target_key="windows",target=dict(platform="windows",capability="native"))
        runtime.invoke=lambda *args: dict(requires_interaction=True,steps=steps)
        with patch.object(readiness,"verify"),patch.object(final_qa,"desktop_context",return_value=({},{})), \
             patch.object(final_qa,"manual",side_effect=ValueError("control absent")) as manual, \
             patch.object(final_qa,"fresh_desktop",return_value=nullcontext(("owned",))), \
             patch.object(final_qa.time,"sleep"),patch.object(assisted_qa,"repair",return_value=repair) as driver, \
             patch.object(qa,"_run_native",side_effect=[RuntimeError("automation failed"),[{"status":"passed"}]]) as run:
            def check():
                return final_qa.desktop({"delivery":{}, "test_scope":{}},runtime,row,{})["status"]
            self.assertEqual(check(),"passed")
            self.assertEqual(run.call_count,2)
            self.assertEqual(driver.call_args.args[-1],"automation failed")
            manual.assert_not_called()
            driver.reset_mock()
            run.side_effect=[[{"status":"passed"}],[{"status":"failed"}]]
            self.assertEqual(check(),"passed")
            self.assertEqual(check(),"failed")
            driver.assert_not_called()
            runtime.invoke=lambda *args: dict(requires_interaction=False,coverage="noninteractive",steps=[])
            self.assertEqual(check(),"blocked")
            driver.assert_not_called()
            runtime.invoke=lambda *args: dict(requires_interaction=False,coverage="explore",steps=[])
            run.side_effect=[[{"status":"passed"}]]
            self.assertEqual(check(),"passed")
            driver.assert_called_once()
            runtime.config.pop("recovery")
            driver.reset_mock()
            self.assertEqual(check(),"blocked")
            driver.assert_not_called()
            manual.assert_called_once()

    def test_control_timeout_diagnosis(self):
        from native_qa import host_visual
        from unittest.mock import Mock
        capture = Mock(side_effect=[dict(words=[]), TimeoutError("Desktop OCR did not finish within its budget")])
        with patch.object(host_visual.time, "sleep"), self.assertRaisesRegex(TimeoutError, "Control '8'.*match: 1"):
            host_visual._locate_control(capture, "8", float("inf"))

    def test_extra_read_keeps_terminal_expectation(self):
        from supervisor import assisted_qa
        from unittest.mock import Mock
        initial = dict(verb="expect", label="", value="0")
        intermediate = dict(initial, value="12")
        clicks = [dict(verb="click", label=str(i), value="") for i in range(18)]
        original = [initial, *clicks, initial]
        reply = dict(diagnosis="Measure before clearing", steps=[initial, clicks[0], intermediate, *clicks[1:]])
        runtime = SimpleNamespace(config={}, cycle=self.root, invoke=Mock(return_value=reply))
        corrected = assisted_qa.repair({},runtime,dict(id="A1",target_key="windows"),{},original,"No change")
        self.assertEqual(corrected, [*reply["steps"], initial])
        final_qa.preserve_expectations(original, corrected)
        for bad in (corrected[1:], [*corrected[:-1], intermediate], [initial, *clicks, *clicks[:2], initial]):
            with self.assertRaises(ValueError):
                final_qa.preserve_expectations(original, bad)

    def test_component_before_and_after(self):
        from supervisor import qa_python
        import json
        def source(*keys):
            calls = json.dumps([["press", k] for k in keys])
            step = dict(cwd=".",argv=qa_python.PREFIX+["calculator","Calculator","display",calls])
            return qa._local_source(step, dict(source="stdout"), "component")
        before, after = source("8"), source("8", "toggle")
        self.assertTrue(qa._same_measurement(source(), before))
        self.assertTrue(qa._same_measurement(before, after))
        self.assertFalse(qa._same_measurement(before, source("7", "toggle")))
        self.assertFalse(qa._same_measurement(before, before))
        self.assertFalse(qa._same_measurement(after, before))
        self.assertFalse(qa._ordered_effect([(0,before,"8"),(1,after,"8")]))

    def test_assisted_input_boundary(self):
        from supervisor import assisted_qa
        from unittest.mock import Mock
        runtime = SimpleNamespace(config={}, cycle=self.root, invoke=Mock())
        row = dict(id="A1", target_key="windows")
        with patch.object(browser_console, "transport") as console:
            runtime.invoke.return_value = dict(diagnosis="Missing event capture", steps=[])
            with self.assertRaisesRegex(ValueError, "Missing event capture"):
                assisted_qa.repair({},runtime,row,{},[],"observer missing")
            runtime.invoke.return_value = dict(action="click", x=10, y=20)
            with self.assertRaises(ValueError):
                assisted_qa.repair({},runtime,row,{},[],"OCR timeout")
            console.assert_not_called()

    def test_input_contract(self):
        from native_qa import host_visual
        step=final_qa.normalize_step(dict(verb="expect",label="Record",value=""))
        self.assertEqual(step["value"],"Record")
        for value in ("","success","OK"):
            with self.assertRaises(ValueError):
                final_qa.compile_steps([dict(step,value=value)])
        word=dict(text="Record",x=15,y=20,width=100,height=18)
        self.assertEqual(len(host_visual.matches([word,word],"Record")),2)
        self.assertEqual(len(host_visual.matches([word,dict(word,x=121,text="name")],"Record name")),1)

    def test_desktop_plan_and_replay(self):
        self._desktop_replay(feedback=False)

    def test_desktop_sprint_feedback(self):
        self._desktop_replay(feedback=True)

    def _desktop_replay(self, feedback):
        from native_qa import integration
        from supervisor import qa_feedback
        from supervisor.tests.test_onboarding_review import review
        from supervisor import intake_assurance as ia, observation_evidence as evidence
        scope = contract()
        scope["roadmap"]=scope["roadmap"][:1]
        scope["project"]["qa_policy"]="final_with_disclosed_gaps"
        criterion=scope["roadmap"][0]["outcomes"][0]["acceptance"][0]
        criterion.update(target=dict(platform="windows",capability="native"),expected="Click Save to display Saved")
        scope=cc.validate_contract(scope)
        with patch.object(qa,"prepare_intake",return_value=review(scope,["user-objective"],[])):
            scope=ia.prepare(self.root,scope,dict(objective=scope["objective"],context=[],conversation=[]),[],self.root)
        row,=cc.required_criteria(scope)
        ref=scope["project"]["assurance"]["oracle_ref"]
        plan,=cc.read_json(ref["path"])["criteria"]
        candidate=dict(source_id="src",tree_id="tree",candidate_id="build",manifest_sha256="1"*64,
                       identity_file="identity",proof_path=None)
        assignment=dict(schema_version=1,project_id="demo",contract_sha256=cc.contract_sha256(scope),
            assignment_id="test",sprint_id=None,operation_id="op",candidate_manifest_sha256=candidate["manifest_sha256"],
            candidate=candidate,criteria=[row],test_scope=dict(oracle_ref=ref),delivery={})
        config=dict(state_dir=str(self.root),native_qa=dict(project="demo",install_root=str(self.root),
                   builds={"windows":{}},checks=[]))
        steps=[dict(verb="expect",value="Draft",label=""),dict(verb="click",label="Save",value=""),
               dict(verb="expect",value="Saved",label="")]
        def invoke(role,schema,prompt,packet):
            if schema=="qa_feedback":
                return dict(action="test", criterion_id=row["id"], summary="Observe Save")
            if schema=="qa_interaction":
                return dict(requires_interaction=True,steps=steps)
            m,=packet["measurements"]
            self.assertEqual(m["visible_observations"][-1]["text"],"Saved")
            return dict(judgments=[dict(measurement_id=m["measurement_id"],obligations=[
                dict(id=o["id"],established=True,reason="Measured the transition") for o in plan["required_observations"]])])
        runtime=SimpleNamespace(config=config,cycle=self.root,contract=scope,invoke=invoke,files={},stage=self.root,
             should_stop=lambda:False,operator_stop=lambda:False,verify_evidence=lambda ref:True)
        manager=SimpleNamespace(root=self.root,verify=lambda *a,**kw:True,evidence_config=lambda key:dict(vm="fixture"))
        path=self.root/"proof.json"
        governance.atomic(path,dict(results=[dict(receipt=dict(visual_results=[
            dict(actual="Draft",screenshot_sha256="a"*64),{},dict(actual="Saved",screenshot_sha256="b"*64)]))]))
        def run(*a,only,**kw):
            return [dict(id=only,status="passed",evidence="proof")]
        with patch.object(readiness,"verify"),patch.object(integration,"check_capability"), \
             patch.object(integration,"run_review",side_effect=run),patch.object(integration,"manager",return_value=manager):
            if feedback:
                assignment.update(purpose="sprint", sprint_id="unit")
                runtime.binding = dict(purpose="sprint", sprint_id="unit", criterion_keys=[
                    dict(criterion_id=row["id"], target_key=row["target_key"])])
                with patch.object(qa_feedback, "snapshot_for", return_value=dict(files={})):
                    result = qa_feedback.execute(assignment, runtime)
                self.assertEqual(result["status"], "feedback_reviewed")
                proof = result["check"]["observations"][0]["evidence_refs"][0]
                feedback_scope = dict(assignment, test_scope=dict(feedback="Observe Save"))
                receipt = evidence.admit(feedback_scope, proof, runtime)
                self.assertTrue(receipt["feedback_only"])
                self.assertFalse(evidence.compatibility(receipt, row, candidate,
                    configuration_sha256=receipt["configuration_sha256"]))
                with self.assertRaisesRegex(ValueError, "cannot establish acceptance"):
                    evidence.verify_receipt(proof, runtime)
                unmarked = dict(receipt)
                del unmarked["feedback_only"]
                for invalid in (unmarked, dict(receipt, sprint_id=None)):
                    with self.assertRaisesRegex(ValueError, "authorized scope"):
                        evidence._verify_measurement(invalid, runtime)
                with self.assertRaises(ValueError):
                    evidence.admit(dict(feedback_scope, sprint_id="other"), proof, runtime)
                with self.assertRaises(ValueError):
                    evidence.admit(dict(assignment, purpose="final", sprint_id=None), proof, runtime)
                assignment = feedback_scope
            else:
                result=final_qa.execute(assignment,runtime)
                self.assertEqual(result["status"],"passed",result)
                proof=result["results"][0]["observations"][0]["evidence_refs"][0]
            path.write_text("{}")
            with self.assertRaises(ValueError):
                evidence.admit(assignment,proof,runtime)

    def test_recovery_is_for_qa_only(self):
        from supervisor.blocker_recovery import eligible
        for role in ["engineering","qa","promote","final_evaluate"]:
            state=dict(checkpoint=None,blocker=None)
            sprint_loop._blocked(state,sprint_loop.operation(role,None),"Runtime unavailable")
            self.assertEqual(eligible(state["blocker"],boundary_released=True),role=="qa")
            self.assertFalse(eligible(state["blocker"],boundary_released=False))

    def test_original_break_fix_loop(self):
        scope=cc.validate_contract(contract())
        scope["project"]["qa_policy"]="final_with_disclosed_gaps"
        first,second,*_=cc.required_criteria(scope)
        state=sprint_state.initialize(scope,"demo",{},dict(manifest_sha256="0"*64))
        state["status"]="running"
        sprint=state["sprints"]["A"]
        for i,expected in enumerate(["repair","repair","split","rearchitect","blocked"],1):
            candidate=dict(manifest_sha256=str(i)*64)
            path=self.root/"native.json"
            governance.atomic(path,dict(lease=str(i),results=[dict(operation="guest_test",
                            receipt=dict(stdout="Wrong",stderr="",exit_code=0))]))
            observed=qa._observed_failure(dict(lease=str(i)),[sprint_loop.file_ref(path)])
            report=dict(status="blocked",candidate_manifest_sha256=candidate["manifest_sha256"],assignment_id=str(i),
                        results=[final_qa.unavailable(second,"VM offline"),
                                 qa._row(first,"failed",observed,[],reproduction=["Run fixture"])])
            pending=sprint_loop.operation("qa",None,candidate=candidate,purpose="final")
            sprint_loop._qa_result(scope,state,pending,dict(result=report),{},self.root)
            self.assertEqual(sprint["progress"]["break_fix_rounds"],i)
            self.assertEqual(state["sprints"]["B"]["progress"],{})
            if expected=="blocked":
                from supervisor.blocker_recovery import eligible
                self.assertIn("Redesign",state["blocker"]["reason"])
                self.assertEqual(state["blocker"]["category"],"product_repair")
                self.assertFalse(eligible(state["blocker"],boundary_released=True))
                self.assertEqual(sprint_loop.next_action(scope,state,dict(integrity_verified=True,
                                 recovery_eligible=True),"run",governance.utc())["kind"],"blocked")
            else:
                self.assertEqual(state["pending_operation"]["instruction"]["action"],expected)
                if i==1:
                    sprint_loop._qa_result(scope,state,pending,dict(result=report),{},self.root)
                    self.assertEqual(sprint["progress"]["break_fix_rounds"],1)
        self.assertEqual([s["strategy"] for s in sprint["strategy_history"]],["split","rearchitect"])

    def test_mixed_defect_wins(self):
        scope=contract()
        scope["project"]["qa_policy"]="final_with_disclosed_gaps"
        scope=cc.validate_contract(scope)
        candidate=dict(source_id="src",tree_id="tree",candidate_id="build",manifest_sha256="1"*64,
                       identity_file="identity",proof_path=None)
        state=sprint_state.initialize(scope,"demo",{},candidate)
        a,b,*_=cc.required_criteria(scope)
        report=dict(status="blocked",candidate_manifest_sha256=candidate["manifest_sha256"],assignment_id="test",
                    results=[final_qa.unavailable(b,"Missing guest"),
                             qa._row(a,"failed","Wrong output",[],reproduction=["Run fixture"])])
        pending=sprint_loop.operation("qa",None,candidate=candidate,purpose="final")
        sprint_loop._qa_result(scope,state,pending,dict(result=report),{},self.root)
        self.assertEqual(state["pending_operation"]["kind"],"engineering")
        self.assertEqual(state["pending_operation"]["sprint_id"],"A")
        self.assertIsNone(state["completion"])

    def test_pause_invalidates_run(self):
        identity = "c"*32
        folder = self.root
        token = "e"*32
        with self.assertRaises(ValueError):
            browser_console.agency_transport(folder,identity,dict(session=token,op="keys",codes=["x"]))
        (folder/"operator-request").write_text(token)
        def release(delay):
            browser_console.agency_transport(folder,identity,dict(session=token,op="release"))
        with patch.object(browser_console.time,"sleep",side_effect=release), self.assertRaisesRegex(RuntimeError,"Discard"):
            browser_console.pause_point(folder,float("inf"))
        self.assertFalse((folder/"operator-held").exists())

    def test_screen_noop_and_observation_only(self):
        with self.assertRaises(ValueError):
            service_web.console_request(self.root,dict(agency=True,instance="a"*32,op="keys",codes=["a"]))
        shot=dict(actual="Enabled and Disabled",screenshot_sha256="a"*64)
        path=self.root/"provider.json"
        governance.atomic(path,dict(results=[dict(receipt=dict(visual_results=[shot,{},shot]))]))
        item=dict(native_refs=[sprint_loop.file_ref(path)], assertion_request={},
                  actions=[dict(operation=name) for name in ("assert","click","assert")])
        with self.assertRaisesRegex(ValueError,"changed state"):
            final_qa.screens(item,dict(requires_change=True))

    def test_final_delivery(self):
        scope=contract()
        scope["roadmap"]=scope["roadmap"][:1]
        scope["project"]["qa_policy"]="final_with_disclosed_gaps"
        scope=cc.validate_contract(scope)
        row,=cc.required_criteria(scope)
        candidate=dict(source_id="src",tree_id="tree",candidate_id="build",manifest_sha256="1"*64,
                       identity_file="identity",proof_path=None)
        approval=dict(schema_version=1,project_id="demo",intake_id="test",approved_by="fixture",
                      source_root=str(self.root),source_id=None,request_id="fixture",approved_at=governance.utc(),
                      contract_sha256=cc.contract_sha256(scope),review_sha256="5"*64,context_manifest_sha256="6"*64)
        def save(name,value):
            path=self.root/name
            governance.atomic(path,value)
            return sprint_loop.file_ref(path)
        state=sprint_state.initialize(scope,"demo",save("approval",approval),candidate)
        delivery=dict(target="local",instructions="Run lamp",artifacts=[])
        result=dict(status="candidate_ready",outcomes=[dict(id="OA",status="implemented")],delivery=delivery)
        sprint_loop._engineering_result(scope,state,dict(sprint_id="A"),dict(candidate=candidate,result=result),self.root)
        self.assertEqual(state["pending_operation"]["kind"],"promote")
        state["sprints"]["A"].update(disposition="accepted",accepted_candidate=candidate)
        state["pending_operation"]=None
        keys=[dict(criterion_id=row["id"],target_key=row["target_key"])]
        pending=sprint_loop.operation("qa",None,candidate=candidate,criteria=keys,purpose="final")
        binding=sprint_loop._binding(state,scope,pending,self.root)
        context=dict(project=dict(id="demo",objective=scope["objective"],contract_ref=save("contract",scope),
                              context_refs=[]),candidate=candidate,delivery=delivery,
                     test_scope=dict(candidate_read_only=True,authority_ref=save("authority",scope["authority"]),
                                     scratch_root=str(self.root)))
        assignment=qa.make_assignment(scope,binding,save("binding",binding),context)
        runtime=SimpleNamespace(config={},operator_stop=lambda:False)
        report=final_qa.execute(assignment,runtime)
        state["processed_results"][binding["assignment_id"]]=dict(digest=governance.digest(report),disposition="blocked")
        state["last_result"]=save("report",report)
        sprint_loop._qa_result(scope,state,pending,dict(result=report),{},self.root)
        reader=SimpleNamespace(read_ref=lambda ref: cc.read_json(ref["path"]),
                               verified_delivery=lambda *a:[dict(delivery,location=str(self.root))],
                               verify_gates=lambda *a:dict(verified=True,integration=[],release=[]))
        decision=completion.evaluate(scope,approval,state,candidate,reader)
        self.assertEqual(decision["status"], "blocked", decision)
        self.assertIsNone(state["completion"])
        self.assertEqual(state["blocker"]["department"], "qa")
        self.assertEqual(state["blocker"]["blocked_operation"], pending)
        self.assertEqual(sprint_loop.next_action(scope, state, dict(integrity_verified=True,
                         recovery_eligible=True), "run", governance.utc())["kind"], "recovery")
        with self.assertRaises(ValueError):
            completion.record_payload(decision)
        self.assertTrue(completion.retryable_final_qa(state))
        for hold in (dict(recovery_enabled=False), dict(user_request={"required": True})):
            self.assertFalse(completion.retryable_final_qa(dict(state, blocker={**state["blocker"], **hold})))
        # A pre-upgrade delivery must be readable but cannot grant acceptance.
        state.update(status="delivered", blocker=None, completion=save("completion/original.json", {}))
        sprint_state.validate(state)
        with patch.object(completion, "inspect_profile", return_value=(scope,approval,state,candidate,reader)):
            projection = completion.project_status({})
            self.assertEqual(projection["status"], "blocked")
            self.assertEqual(projection["completion_decision"], "qa_required")
            self.assertFalse(projection["release_ready"])
            self.assertIsNone(projection["completion"])
            self.assertFalse(projection["criterion_projection"][0]["owner_eligible"])
        state["processed_results"].clear()
        self.assertEqual(completion.evaluate(scope,approval,state,candidate,reader)["status"],"blocked")
