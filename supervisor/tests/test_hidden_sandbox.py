"""No host UI or VM is required for these checks."""
import hmac
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from native_qa import hidden_desktop as hd, sandbox, manager, guest_jobs


class HiddenDesktopTests(unittest.TestCase):
    def packet(self, age=0, visible=1, number=1):
        raw=struct.pack("<QIIII",int((11644473600+100-age)*10**7),1,2,visible,number)+bytes(range(8))
        return raw+hmac.digest(bytes(32),raw,"sha256")

    def test_full_and_work_area(self):
        self.assertEqual(hd.decode(self.packet(),bytes(32),100),b"P6\n1 2\n255\n\x02\x01\x00\x06\x05\x04")
        self.assertEqual(hd.decode(self.packet(),bytes(32),100,True),b"P6\n1 1\n255\n\x02\x01\x00")

    def test_tampering_stale_wrong_lease(self):
        raw=self.packet()
        for bad in (raw[:-1],raw[:-2]+b'xx',self.packet(5),self.packet(-8),self.packet(visible=3),self.packet(number=0)):
            with self.assertRaises(ValueError):
                hd.decode(bad,bytes(32),100)
        with self.assertRaises(ValueError):
            hd.decode(raw,b"z"*32,100)

    def test_foreign_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp).resolve()
            (folder/"payload").mkdir()
            with patch.object(sandbox,"compile_control"),patch.object(sandbox,"sessions",return_value={"foreign"}),patch.object(sandbox,"command") as cli:
                with self.assertRaisesRegex(ValueError,"busy"):
                    sandbox.start(folder)
                sandbox.stop(folder)
                cli.assert_not_called()

    def test_no_acceptance_from_guest_preview(self):
        observer=manager.visual_observer({"vm":{"version":2,"backend":"sandbox"}})
        self.assertEqual(observer,"guest_sandbox")
        with patch.object(guest_jobs,"validate"):
            self.assertIsNone(guest_jobs.measured({"visual_actions":[{}]},{"observer_isolation":observer},observer=observer))

    def test_no_frames_after_detach(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            for name in ("hidden.active","hidden.ready"):
                (folder/name).write_text("a")
            with self.assertRaises(ValueError):
                hd.check(folder,"b")
            (folder/"hidden.active").unlink()
            with self.assertRaises(OSError):
                hd.frame(folder,"a")
    def test_signed_sequence_and_post_input_barrier(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            feed=root/"feed"
            feed.mkdir()
            (root/"observer.key").write_bytes(bytes(32))
            for name in ("hidden.active","hidden.ready"):
                (root/name).write_text("lease")
            (feed/"frame0").write_bytes(self.packet(number=9))
            (feed/"frame1").write_bytes(self.packet(number=8))
            with patch.object(hd.time,"time",return_value=100):
                hd.frame(root,"lease")
                self.assertEqual((root/"sequence").read_text(),"9")
                (feed/"frame0").unlink()
                with self.assertRaises(ValueError):
                    hd.frame(root,"lease",timeout=.06)
                with patch.object(hd.time,"time_ns",return_value=100*10**9):
                    hd.after_input(root)
                (feed/"frame0").write_bytes(self.packet(number=10))
                with self.assertRaises(ValueError):
                    hd.frame(root,"lease",timeout=.06)
                (feed/"frame0").write_bytes(self.packet(number=11,age=-.1))
                hd.frame(root,"lease")

    def test_dashboard_running_and_cancellation(self):
        from supervisor import service_web as web
        import json
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            lease="a"*32
            folder=root/"native-qa/sandboxes"/lease
            folder.mkdir(parents=True)
            (folder/"vm.json").write_text(json.dumps(dict(name="sqa-"+lease,folder=str(folder),sandbox="demo")))
            (root/"profile.json").write_text('{"state_dir":"."}')
            row=dict(id=lease,state="running",platform="windows",cancelled=False,expires=10**11,preview="sandbox")
            req=dict(agency=True,instance=lease,op="frame")
            with patch.object(web,"profile_for",return_value=root/"profile.json"), \
                patch.object(web,"agency_leases",return_value={"leases":[row]}) as current, \
                patch.object(hd,"frame",return_value=b"P6\n1 1\n255\nrgb"):
                self.assertTrue(web.console_request(root,req).startswith(b"\x89PNG"))
                for op in ("takeover","pointer","keys","release"):
                    with self.assertRaises(ValueError):
                        web.console_request(root,dict(req,op=op))
                current.side_effect=[{"leases":[row]},{"leases":[dict(row,cancelled=True)]}]
                with self.assertRaisesRegex(ValueError,"expired"):
                    web.console_request(root,req)
