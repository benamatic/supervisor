"""Disposable service, console, recovery and delivery checks. No provider launch."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from supervisor import project_intake, project_contract as cc, functional_qa as qa, governance
from supervisor import qa_activity, final_qa, completion, sprint_state, sprint_loop, service_web
from supervisor.tests.test_continuation_core import contract
from native_qa import readiness, browser_console, console


class InfrastructureTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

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

    def test_setup_and_expiry(self):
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
            reg["template"]="another"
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

    def test_interaction_repair(self):
        steps = [dict(verb="click",label="Apply",value=""),dict(verb="expect",value="Applied",label="")]
        repair = [dict(steps[0],label="Save"),steps[1]]
        final_qa.preserve_expectations(steps,repair)
        with self.assertRaises(ValueError):
            final_qa.preserve_expectations(steps,[dict(steps[1],value="hello")])
        runtime = SimpleNamespace(config={"recovery":{"enabled":True},"native_qa":{"install_root":str(self.root)}},cycle=self.root,should_stop=lambda:False)
        calls = []
        def invoke(role,schema,prompt,packet):
            calls.append(role)
            if role=="qa":
                return dict(requires_interaction=True,steps=steps)
            return dict(diagnosis="wrong selector",steps=repair)
        runtime.invoke=invoke
        row=dict(id="a",target_key="windows",target=dict(platform="windows",capability="native"))
        with patch.object(readiness,"verify"),patch.object(final_qa,"desktop_context",return_value=({},{})), \
             patch.object(final_qa,"manual",side_effect=ValueError("control absent")), \
             patch.object(qa,"_run_native",side_effect=[RuntimeError("automation failed"),[{"status":"passed"}]]) as run:
            self.assertEqual(final_qa.desktop({"delivery":{}},runtime,row,{})["status"],"passed")
            self.assertEqual(run.call_count,2)
            self.assertEqual(calls,["qa","recovery"])
            calls.clear()
            runtime.config.pop("recovery")
            run.side_effect = RuntimeError("automation failed")
            self.assertEqual(final_qa.desktop({"delivery":{}},runtime,row,{})["status"],"blocked")
            self.assertEqual(calls,["qa"])

    def test_desktop_plan_and_replay(self):
        from native_qa import integration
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
        item=dict(native_refs=[sprint_loop.file_ref(path)],actions=[dict(operation=name) for name in ("assert","click","assert")])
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
        self.assertEqual(decision["status"],"delivered",decision)
        record=completion.record_payload(decision)
        self.assertIn("Independent testing incomplete",completion.render_delivery(record))
        state.update(status="delivered",completion=save("completion",record))
        sprint_state.validate(state)
        with patch.object(completion,"inspect_profile",return_value=(scope,approval,state,candidate,reader)):
            projection=completion.project_status({})
            self.assertFalse(projection["release_ready"])
            self.assertEqual(projection["status"],"delivered")
        state["processed_results"].clear()
        self.assertEqual(completion.evaluate(scope,approval,state,candidate,reader)["status"],"blocked")
