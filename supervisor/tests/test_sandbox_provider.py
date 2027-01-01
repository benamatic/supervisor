"""Focused checks of Windows provider selection and evidence boundaries."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from native_qa import guest_jobs, quick_setup, sandbox, sandbox_setup as setup
from supervisor import final_qa, governance


def synthetic(root, provider, expected):
    from supervisor import project_contract as cc, governance
    from supervisor.sprint_runtime import file_ref
    anchor=root/"anchor"
    intake=anchor/"agency/intakes/unit-test"
    state=intake/"profile/state"
    source=root/"neutral"
    governance.atomic(anchor/"infrastructure/selection.json", dict(root=str(provider)))
    criterion=dict(id="C1",expected=expected,target=dict(platform="windows",capability="native"))
    scope=cc.validate_contract(dict(schema_version=2,objective="Neutral Windows routing test",
        project=dict(name="Fixture",mode="new",current_state="empty",qa_policy="verification_required"),
        authority=dict(local_execution=True),
        requirements=[dict(id="R1",outcome="Observe",acceptance=[criterion])]))
    (intake/"contract.json").parent.mkdir(parents=True, exist_ok=True)
    (intake/"contract.json").write_bytes(cc.canonical_bytes(scope))
    governance.atomic(intake/"approval.json",dict(schema_version=1,project_id="test",intake_id=intake.name,
        contract_sha256=cc.contract_sha256(scope),review_sha256="a"*64,source_root=str(source),
        source_id=None,context_manifest_sha256="b"*64,approved_at="2026-01-01T00:00:00Z",
        approved_by="synthetic unit fixture",request_id="fixture"))
    snapshot=dict(source_id="s",tree_id="t",candidate_id="c",files={"window.py":"c"*64})
    governance.atomic(state/"snapshot.json",snapshot)
    identity=dict(source_id="s",tree_id="t",candidate_id="c",identity_file=str(state/"snapshot.json"),
                  manifest_sha256=file_ref(state/"snapshot.json")["sha256"])
    candidate=dict(identity=identity,delivery=dict(artifacts=[],entrypoint="python window.py"))
    governance.atomic(state/"state.json",dict(checkpoint=identity,sprints={"S":dict(retained_candidate=candidate)}))
    return dict(approval=file_ref(intake/"approval.json"),contract=file_ref(intake/"contract.json"),
                source_root=str(source),state_dir=str(state),project_id="test")


class SandboxProviderTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()

    def test_requires_restart(self):
        args = dict(platform="sandbox",authorize=True,licenses=True)
        with patch.object(setup,"supported",return_value=True), patch.object(setup,"boot",return_value=100), \
             patch.object(sandbox,"command",side_effect=ValueError()), patch.object(setup,"enable",return_value=True) as enable, \
             patch.object(setup,"smoke") as smoke:
            for _ in range(2):
                self.assertEqual(setup.run(self.root,args,lambda *a:None)["state"],"Requires restart")
            self.assertIsNone(setup.registration(self.root))
            enable.assert_called_once()
            smoke.assert_not_called()
            with patch.object(setup,"boot",return_value=200):
                self.assertEqual(setup.inventory(self.root)["status"],"not configured")

    def test_default_and_override(self):
        from native_qa import setup as registry
        anchor = self.root/"control"
        intake = anchor/"agency/intakes/demo"
        governance.atomic(anchor/"infrastructure/selection.json",dict(root=str(self.root/"installation")))
        install = self.root/"installation"
        install.mkdir()
        governance.atomic(intake/"contract.json", dict(project=dict(qa_policy=True)))
        governance.atomic(anchor/"state/state.json",dict(checkpoint=dict(manifest_sha256="abc"),sprints={
            "demo":dict(retained_candidate=dict(identity=dict(manifest_sha256="abc"),
                                                 delivery=dict(artifacts=[dict(path="demo.msi")])))}))
        cfg = dict(approval=dict(path=str(intake/"approval.json")),contract=dict(path=str(intake/"contract.json")),
                   state_dir=str(anchor/"state"),source_root=str(self.root/"source"),project_id="sample")
        qemu = dict(vm=dict(backend="qemu"))
        with patch.object(registry,"registered_capabilities",side_effect=lambda root:{"windows":qemu}), \
             patch.object(final_qa.cc,"required_criteria",return_value=[dict(target=dict(platform="windows"))]), \
             patch.object(setup,"registration",return_value=dict(vm=setup.VM,host_observer=False)) as reg:
            def discover(candidate=None):
                profile=dict(cfg)
                final_qa.discover(profile, candidate)
                return profile["native_qa"]["builds"]["windows"]
            self.assertTrue(setup.selected(discover()))
            pending = dict(manifest_sha256="new")
            saved = final_qa.cc.read_json(anchor/"state/state.json")
            saved["sprints"]["next"] = dict(retained_candidate=dict(
                identity=pending, delivery=dict(artifacts=[dict(path="staged.msi")])))
            governance.atomic(anchor/"state/state.json", saved)
            self.assertEqual(discover(pending)["output"], "staged.msi")
            self.assertEqual(discover()["output"], "demo.msi")
            reg.return_value=None
            self.assertFalse(setup.selected(discover()))
            reg.return_value=dict(vm=setup.VM,host_observer=False)
            setup.run(install,dict(prefer="qemu"),None)
            self.assertFalse(setup.selected(discover()))
            setup.run(install,dict(prefer="sandbox"),None)
            self.assertTrue(setup.selected(discover()))
            profile=dict(cfg,native_qa={"explicit":True})
            final_qa.discover(profile)
            self.assertEqual(profile["native_qa"],{"explicit":True})

    def test_profile_routing(self):
        from supervisor import native_selection as selection
        for cue in ("another Windows user","Two local accounts","per-user notes",
                    "user A and user B","a second standard Windows user"):
            self.assertTrue(selection.needs_profiles(cue))
        for text in ("Open a window","enter two values","edit a user profile"):
            self.assertFalse(selection.needs_profiles(text))
        install=self.root/"install"
        child=self.root/"guest"
        install.mkdir()
        child.mkdir()
        (child/"derived").touch()
        cfg=synthetic(self.root,install,"Save under two Windows users")
        contract=final_qa.cc.read_json(cfg["contract"]["path"])
        a=dict(backend="qemu",disk=str(install/"base"),sha256="a"*64)
        link=dict(path=a["disk"],sha256=a["sha256"])
        b=dict(a,disk=str(child/"derived"),sha256="b"*64,backing_chain=[link])
        record=dict(root=str(child),template="d"*64,parent="c"*64)
        regs={install:dict(vm=a,template=record["parent"]),
              child:dict(vm=b,template=record["template"],managed_node=True)}
        import os
        with patch.dict(os.environ,SUPERVISOR_QA_PROFILE_FIXTURE=""), \
             patch.object(selection,"enrolled_profiles",return_value=record), \
             patch("native_qa.readiness.verify",side_effect=lambda path,key:regs[path]), \
             patch.object(setup,"preference",return_value="qemu") as preferred:
            choose=final_qa.profile_fixture
            self.assertEqual(choose(install,cfg,contract),(child,b))
            for bad in (dict(cfg,project_id="other"),dict(cfg,source_root=str(child)),
                        dict(cfg,approval=dict(cfg["approval"],sha256="a"*64))):
                with self.assertRaises(ValueError):
                    choose(install,bad,contract)
            preferred.return_value="sandbox"
            with self.assertRaises(ValueError):
                choose(install,cfg,contract)
            preferred.return_value="qemu"
            link["sha256"]="c"*64
            with self.assertRaises(ValueError):
                choose(install,cfg,contract)
            link["sha256"]=a["sha256"]
            with Path(cfg["contract"]["path"]).open("ab") as stream:
                stream.write(b" ")
            with self.assertRaises(ValueError):
                choose(install,cfg,contract)
            cfg=synthetic(self.root,install,"Open a single window")
            ordinary=final_qa.cc.read_json(cfg["contract"]["path"])
            self.assertEqual(choose(install,cfg,ordinary),(install,None))

    def test_single_user_diagnostics(self):
        from supervisor import acceptance_planning as planning, native_selection as selection
        for cue in ("Input containing only spaces", "Submit a spaces-only field",
                    "Launch without network access, installation or elevation",
                    "No installer is needed", "Run offline as one user"):
            with self.subTest(cue=cue):
                cfg=synthetic(self.root,self.root/"install",cue)
                contract=final_qa.cc.read_json(cfg["contract"]["path"])
                self.assertFalse(selection.needs_profiles(cue))
                with patch.object(planning,"observer",side_effect=lambda root,kind:kind):
                    row=planning.assess(self.root,contract)["C1"]
                    self.assertEqual(row["observer"],"paired")
                    self.assertEqual(row["limits"]["switches"],0)
                    self.assertEqual(planning.assess(self.root,contract,True)["C1"]["observer"],"explicit")
                with patch.object(selection,"enrolled_profiles",return_value={"root":"fixture"}):
                    choose=final_qa._approved_profiles
                    self.assertEqual(choose(cfg,contract),{"root":"fixture"})
                    with self.assertRaises(ValueError):
                        choose(dict(cfg,project_id="changed"),contract)
                    for k,v in (("mode","existing"),("qa_policy","disabled")):
                        self.assertIsNone(choose(cfg,dict(contract,project=dict(contract["project"],**{k:v}))))
                    self.assertIsNone(choose(cfg,dict(contract,authority=dict(local_execution=False))))
                with patch.object(selection,"enrolled_profiles",return_value=None):
                    self.assertIsNone(final_qa._approved_profiles(cfg,contract))
        native=dict(expected="Verify offline launch",target=dict(platform="windows",capability="native"))
        other=dict(native,target=dict(platform="linux",capability="native"))
        self.assertFalse(selection.needs_companion(contract,[native,other]))
        self.assertFalse(selection.needs_companion(contract,[dict(native,target=dict(platform="windows",capability="cli"))]))
        for text in ("Open a window", "Select a workspace", "Check free disk space", "Check network settings"):
            self.assertFalse(selection.needs_companion(contract,[dict(native,expected=text)]))

    def test_profile_enrollment_scope(self):
        import os
        from supervisor import native_selection as selection
        with patch.dict(os.environ,LOCALAPPDATA=str(self.root)):
            path=selection.profile_registration()
            self.assertIsNone(selection.enrolled_profiles())
            entry=dict(root=str(self.root/"guest"),parent="a"*64,template="b"*64)
            governance.atomic(path,entry)
            self.assertEqual(selection.enrolled_profiles(),entry)
            for invalid in (dict(entry,root="relative"),dict(entry,template="stale"),
                            dict(entry,approval="unexpected")):
                governance.atomic(path,invalid)
                with self.assertRaises(ValueError):
                    selection.enrolled_profiles()

    def test_evidence_backend(self):
        from native_qa import contracts
        job = dict(visual_actions=[])
        receipt = dict(completed=True,exit_code=0,stdout="",observer_isolation="host_sandbox",
                       job_sha256=contracts.digest(job))
        self.assertTrue(guest_jobs._invalid_receipt(receipt,job,"host_qmp"))
        self.assertFalse(guest_jobs._invalid_receipt(receipt,job,"host_sandbox"))

    def test_guest_boundary(self):
        config = ElementTree.fromstring(sandbox.configuration(self.root,False))
        self.assertEqual([m.findtext("ReadOnly") for m in config.findall(".//MappedFolder")],["true"])
        for key in ("ClipboardRedirection","Networking","AudioInput"):
            self.assertEqual(config.findtext(key),"Disable")
        with self.assertRaises(ValueError):
            quick_setup.validate(dict(platform="sandbox",prefer="other"))
        with self.assertRaises(ValueError):
            quick_setup.validate(dict(platform="sandbox",authorize=False))
