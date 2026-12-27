"""Exact historical desktop observer compatibility boundaries."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_qa.setup import legacy_input_data


class ObserverCompatibilityTests(unittest.TestCase):
    def test_only_exact_desktop_transition_is_accepted(self):
        observed = {"files": [
            ("guest_jobs.py", "9c767aac4430f1dc0b33d80894a375789e9fb80f901e92196cafe07664e6b0f9"),
            ("manager.py", "34bd1e7d9c7cdf97eef2d656d348de0758727b811f31b5c22160982e334fd353"),
            ("node_server.py", "unchanged")]}
        for platform in ("windows", "linux"):
            previous = dict(legacy_input_data(platform, observed, legacy_assertion=True, legacy_observer=True)["files"])
            self.assertEqual(previous["node_server.py"], "unchanged")
            self.assertNotEqual(previous["manager.py"], dict(observed["files"])["manager.py"])
        self.assertIsNone(legacy_input_data("web", observed, legacy_observer=True))
        changed = {"files": [(name, "changed" if name == "guest_jobs.py" else sha)
                             for name, sha in observed["files"]]}
        self.assertIsNone(legacy_input_data("linux", changed, legacy_assertion=True, legacy_observer=True))

    def test_assertion_transition_is_exact_and_desktop_only(self):
        current = {"files": [("manager.py", "34bd1e7d9c7cdf97eef2d656d348de0758727b811f31b5c22160982e334fd353")]}
        for platform in ("windows", "linux"):
            previous = legacy_input_data(platform, current, legacy_assertion=True)
            self.assertEqual(dict(previous["files"])["manager.py"],
                             "ae1d53b210c2f34d92381c633039eb2864bc4928ee925242f55e56b5e5a1dc27")
        self.assertIsNone(legacy_input_data("web", current, legacy_assertion=True))
        self.assertIsNone(legacy_input_data("linux", {"files": [("manager.py", "changed")]}, legacy_assertion=True))
