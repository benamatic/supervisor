"""Focused checks of Windows provider selection and evidence boundaries."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from native_qa import guest_jobs, quick_setup, sandbox, sandbox_setup as setup
from supervisor import final_qa, governance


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
            def discover():
                profile=dict(cfg)
                final_qa.discover(profile)
                return profile["native_qa"]["builds"]["windows"]
            self.assertTrue(setup.selected(discover()))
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
