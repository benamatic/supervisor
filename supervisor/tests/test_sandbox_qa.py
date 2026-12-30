"""Focused transport and publication checks without starting a guest."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from xml.etree import ElementTree

from supervisor import sandbox_qa as lab
from tools.native_companion import publish_bundle


class SandboxTests(unittest.TestCase):
    def setUp(self):
        patch.object(lab.time,"sleep").start()
        self.connect=patch.object(lab.hidden_desktop,"connect").start()
        self.launch=patch.object(lab.sandbox,"launch").start()
        patch.object(lab.sandbox,"sessions",side_effect=[set(),{"owned","mine"}]).start()
        self.addCleanup(patch.stopall)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve()
        (self.folder / "input").mkdir()
        (self.folder / "output").mkdir()

    def test_publication(self):
        stage = Mock()
        denied = PermissionError()
        denied.winerror = 5
        stage.rename.side_effect = [denied, None]
        with patch("tools.native_companion.time.sleep"):
            publish_bundle(stage, self.folder/"bundle")
        self.assertEqual(stage.rename.call_count, 2)
        with self.assertRaises(FileExistsError):
            publish_bundle(stage, self.folder/"input")
        self.assertEqual(stage.rename.call_count, 2)

    def test_only_same_job_and_verified_control_set_avoid_second_boot(self):
        from supervisor.native_qa import readiness
        reg = dict(template="t", smoke="s", negative_control="n", guest_job="g",
                   build_role="b", managed_node=True)
        job = "a"*32
        readiness.progress(self.folder, job, "done", controls=readiness.control_digest(reg))
        with patch.object(readiness, "reverify", return_value=dict(reg, smoke="fresh")) as refresh:
            _, controls = readiness.desktop_controls(self.folder, "windows", reg, job, "infra.setup")
            self.assertEqual(controls["smoke"], "s")
            refresh.assert_not_called()
            for other, operation, saved in [(job, "infra.check", reg), ("b"*32, "infra.setup", reg),
                                            (job, "infra.setup", dict(reg, negative_control="other"))]:
                _, fresh = readiness.desktop_controls(self.folder, "windows", saved, other, operation)
                self.assertEqual(fresh["smoke"], "fresh")

    def test_config(self):
        xml = ElementTree.fromstring(lab.configuration(self.folder))
        self.assertEqual(xml.findtext("Networking"), "Disable")
        self.assertEqual(xml.findtext("ClipboardRedirection"), "Disable")
        mappings = xml.findall("MappedFolders/MappedFolder")
        self.assertEqual([(m.findtext("HostFolder"), m.findtext("ReadOnly")) for m in mappings],
                         [(str(self.folder/"input"), "true"), (str(self.folder/"output"), "false")])

    def test_transport(self):
        session = dict(id="owned", digest="pinned")
        rows = [dict(attempt=i, result="pass", retries=0, seconds=1, checks=[[i, i]]) for i in range(1, 6)]
        report = dict(results={key: rows for key in lab.TOOL_NAMES}, monitors=[1])
        self.assertEqual(lab.score(report, "qualify"), dict.fromkeys(lab.TOOL_NAMES, "passed"))
        report["results"]["click"] = [*rows[:-1], dict(rows[-1], checks=[[1, 2]])]
        report["results"]["hover"] = [dict(rows[0], retries=1), *rows[1:]]
        def guest(folder, name, timeout):
            if name == "ready":
                (folder/"ready.json").write_text(json.dumps(session))
            else:
                self.assertTrue((self.folder/"input/dispatch").is_file())
                request = lab.read_result(self.folder/"input/request.json")
                (folder/"report.json").write_text(json.dumps(dict(request=request, report=report)))
        with patch.object(lab, "stage", return_value=session), patch.object(lab, "wsb") as cli, patch.object(
                lab, "wait_for", side_effect=guest):
            result = lab.run(self.folder, "qualify")
            self.assertEqual([item.args[0] for item in cli.call_args_list], ["stop"])
            self.connect.assert_called_once_with(self.folder, "owned")
            cli.assert_called_with("stop", "--id", "owned")
        self.assertEqual(len(result["verdict"]), 38)
        self.assertEqual(result["verdict"]["click"], "failed")
        self.assertEqual(result["verdict"]["hover"], "failed")
        self.assertEqual(result["verdict"]["ocr"], "passed")
        del report["results"]["ocr"]
        with self.assertRaises(ValueError):
            lab.score(report, "qualify")

    def test_stale_session(self):
        (self.folder/"output/ready").touch()
        (self.folder/"output/ready.json").write_text('{"id":"other"}')
        with patch.object(lab, "stage", return_value={"id":"mine"}), patch.object(lab, "wsb") as cli:
            with self.assertRaisesRegex(ValueError, "Unexpected guest"):
                lab.run(self.folder, "scout")
            cli.assert_called_with("stop", "--id", "mine")
        self.assertFalse((self.folder/"input/request.json").exists())
