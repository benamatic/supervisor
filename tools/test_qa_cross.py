"""Focused host-only controls. No model, browser or VM calls."""
from copy import deepcopy
from pathlib import Path
import struct
import tempfile
from unittest.mock import patch, Mock
import uuid
import unittest

from qa_cross_score import score
from qa_cross_input import action, prepare, CONFIRM


def editor():
    record = dict(provider="docker",case="editor",seed=0,lease="A")
    turns, timeline = [], []
    pair = ["Note1","Memo1"]
    events, server = [["start","editor","A"]], []
    def step(command, text, event=None, remote=None):
        if event:
            events.append(event)
        if remote:
            server.append(remote)
        ref = dict(frame=str(len(turns)),sha256=str(len(turns)))
        timeline.append(dict(ref,events=events[:],service=server[:]))
        turns.append(dict(ref,command=command,observation=text,
                          **(dict(response="sent",verdict="continue") if command else dict(verdict="passed"))))
    step("type 40 45 Note1","Blank")
    step("type 40 90 Memo1","Note1")
    step("click 80 140","Note1 Memo1")
    step("click 120 140","Saved",["save",*pair],["post",pair])
    step("click 160 140","Both fields empty",["new","",""])
    step("","Reopened Note1 contains Memo1",["open",*pair],["get",pair])
    return record, turns, timeline


class CrossControls(unittest.TestCase):
    def test_recovered_navigation(self):
        record, turns, timeline = editor()
        self.assertTrue(score(record,turns,timeline))
        # Another observation without an input does not invalidate the result.
        wait = dict(turns[2],command="wait 1",response="waited",frame="wait",sha256="wait")
        turns.insert(2,wait)
        timeline.insert(2,dict(timeline[2],frame="wait",sha256="wait"))
        self.assertTrue(score(record,turns,timeline))

    def test_missing_or_misleading_proof(self):
        def absent_write(r,h,t):
            for item in t:
                item["service"] = [e for e in item["service"] if e[0]!="post"]
        def no_blank(r,h,t):
            for item in t:
                item["events"] = [e for e in item["events"] if e[0]!="new"]
        for mutation in (absent_write,no_blank,
                         lambda r,h,t: r.update(lease="other"),
                         lambda r,h,t: h[-1].update(verdict="blocked"),
                         lambda r,h,t: h[-1].update(observation="Saved"),
                         lambda r,h,t: h[-2].update(response="rejected"),
                         lambda r,h,t: t[-1].update(sha256="other"),
                         lambda r,h,t: t[-1]["events"].pop(),
                         lambda r,h,t: t[-1]["events"][-1].__setitem__(2,"Old"),
                         lambda r,h,t: t[-1]["service"].pop(),
                         lambda r,h,t: t[-1]["service"][-1].__setitem__(1,["Note1","old"])):
            args = deepcopy(editor())
            mutation(*args)
            self.assertFalse(score(*args))

    def test_repeats_are_explicit(self):
        first = dict(command="click 1 3",response="sent")
        stale = dict(command="click 2 4",response="screen changed, no input sent")
        self.assertEqual(prepare("click 01 3",20,20,[first,stale]),(None,CONFIRM))
        self.assertEqual(prepare("click 2 4",20,20,[first,stale]),(["click",2,4],None))
        self.assertEqual(prepare("repeat 1 3",20,20,[first]),(["click",1,3],None))
        for text in ("repeat 2 4","repeat 1 3 4","repeat 1 3\nkeys 3","repeat 21 3"):
            self.assertIsNone(prepare(text,20,20,[first])[0])
        self.assertIsNone(prepare("repeat 1 3",20,20,[])[0])

    def test_capture_retries_never_resend_input(self):
        # Import the same lab setup used by live dispatch.
        import qa_cross_lab
        from qa_cross_native import windows, sandbox, windows_source
        record = dict(lease=uuid.uuid4().hex)
        codes = iter((2,3,4,0,7,2))
        active = []
        def command(op,*args,**kwargs):
            if op=="exec":
                self.assertEqual(args[-1],r"C:\Payload\Desk.exe capture")
                return {"ExitCode":next(codes)}
            if op=="list":
                return {"WindowsSandboxEnvironments":active}
            self.assertIn(op,("start","stop"))
            self.assertEqual(args[:2],("--id",str(uuid.UUID(record["lease"]))))
            active[:]=[{"Id":args[1]}] if op=="start" else []

        with tempfile.TemporaryDirectory() as tmp, patch.object(sandbox,"command",side_effect=command), \
                patch("qa_cross_native.hidden_desktop.connect") as connect, \
                patch.object(sandbox,"compile_control"), patch.object(windows_source,"compiler"), \
                patch("qa_cross_native.subprocess.run") as compile_app, patch("qa_cross_native.time.sleep"), \
                patch.object(sandbox,"guest") as guest, patch.object(sandbox.subprocess,"CREATE_NO_WINDOW",0,create=True):
            root = Path(tmp)
            record["directory"] = tmp
            def stage(*args,**kwargs):
                (root/"output/events").write_text('["start"]')
                (root/"output/screen.png").write_bytes(bytes(16)+struct.pack(">II",800,600))
                return Mock(returncode=0)
            compile_app.side_effect = stage
            with windows(record,root) as exchange:
                self.assertEqual(exchange(["observe"])[1],[["start"]])
                self.assertEqual([e["code"] for e in record["capture_errors"]],[2,3,4])
                with self.assertRaisesRegex(ValueError,"guest exit 7"):
                    exchange(["observe"])
                with patch("qa_cross_native.time.monotonic",side_effect=[0,13]):
                    with self.assertRaisesRegex(ValueError,"guest exit 2"):
                        exchange(["observe"])
            guest.assert_not_called()
            connect.assert_called_once_with(root,str(uuid.UUID(record["lease"])))
            self.assertFalse(active)

    def test_input_boundary(self):
        for command in ("logs","click -1 2","click 2 99","keys abc","type 2 2","wait 11",
                        "click 10 2\nclick 5 5","type 10 5 x; y","keys 1\n"):
            self.assertIsNone(action(command,100,99))
        self.assertEqual(action("type 10 12 Text 2",100,99), ["type",10,12,"Text 2"])


if __name__=="__main__":
    unittest.main()
