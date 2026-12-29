"""Evidence admission only. No desktop, provider or model calls."""
import unittest
from unittest.mock import patch, Mock
from supervisor import desktop_readings as visual, governance
from tools.qa_lab_cases import corroborate


class LabTests(unittest.TestCase):
    def test_hidden_scoring(self):
        events=[["start_app",10,0],["invalid","80"],["dismissed"],["accepted","20"]]
        turns=[dict(command="request",response="sent",observation="Invalid quantity"),
               dict(command="",verdict="passed",observation="Accepted 20")]
        def score(rows,turns):
            timeline=[dict(frame=i,count=n,digest=governance.digest(rows[:n]))
                      for i,n in enumerate([2,len(rows),len(rows)])]
            return corroborate(10,0,rows,turns,timeline)
        self.assertTrue(score(events,turns))
        self.assertFalse(score(events[:2]+events[3:],turns))
        self.assertFalse(score(events[:-1]+[["accepted","19"]],turns))
        self.assertFalse(score(events,[turns[0],dict(turns[1],observation="Accepted 99")]))
        self.assertFalse(score(events,[dict(turns[0],response="rejected"),turns[1]]))

    def test_no_stale_or_hidden_input(self):
        tools=Mock()
        with patch.object(visual,"capture",return_value=b"new"),patch.object(visual.time,"sleep"):
            self.assertIn("changed",visual.dispatch(tools,"key 0 0 ctrl+c",b"old"))
            self.assertIn("rejected",visual.dispatch(tools,"lab_events",b"new"))
            self.assertIn("rejected",visual.dispatch(tools,"key 0 0 ctrl+v\nclick 1 2",b"new"))
        tools.guest_call.assert_not_called()

    def test_catalogue(self):
        guide=visual.guide(dict(tools=["click","key","untrusted"]))
        self.assertEqual(len(guide),3)
        self.assertIn("ctrl+v",guide[1])
        self.assertNotIn("untrusted",str(guide))
