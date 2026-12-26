"""Focused console history and passive-read boundary checks."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from supervisor.native_qa import console


class ConsoleHistoryTests(unittest.TestCase):
    def test_select_compatible_history_without_compatible_current(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            current = {"template": "new", "verified": True}
            previous = {"template": "old", "verified": True, "setup_inputs": "old-inputs"}
            (root / "capabilities.json").write_text(json.dumps({"registered": {"linux": current}}))
            with console._db(root) as db:
                db.execute("INSERT INTO versions VALUES (?,?,?)", ("linux", "old", json.dumps(previous)))
            def select_registration(root, platform):
                selected = json.loads((root / "capabilities.json").read_text())["registered"][platform]
                if selected != previous:
                    raise ValueError("current incompatible")
                return selected
            with patch.object(console, "_registry", return_value={"linux": current}), \
                 patch("supervisor.native_qa.setup.compatible_registration", return_value=True), \
                 patch("supervisor.native_qa.setup.select_registration", side_effect=select_registration):
                result = console._select(root, {"platform": "linux", "version": "old"})
            self.assertEqual(result["version"], "old")
            self.assertEqual(json.loads((root / "capabilities.json").read_text())["registered"]["linux"], previous)

    def test_rejected_history_keeps_current(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            current = {"template": "new", "verified": True}
            original = json.dumps({"registered": {"linux": current}})
            (root / "capabilities.json").write_text(original)
            with console._db(root) as db:
                db.execute("INSERT INTO versions VALUES (?,?,?)", ("linux", "old", json.dumps({"template": "old"})))
            with patch.object(console, "_registry", return_value={"linux": current}), \
                 patch("supervisor.native_qa.setup.compatible_registration", return_value=False):
                with self.assertRaises(ValueError):
                    console._select(root, {"platform": "linux", "version": "old"})
            self.assertEqual((root / "capabilities.json").read_text(), original)

    def test_snapshot_never_contacts_qmp(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with console._db(root) as db:
                db.execute("INSERT INTO instances VALUES (?,?,?,?,?,?,?)", ("a" * 32, "linux", "v", 1024, "ready", 0, 1))
            with patch.object(console, "_registry", return_value={}), \
                 patch.object(console.qemu, "qmp", side_effect=AssertionError("passive QMP")):
                item = console.snapshot(root)["instances"][0]
            self.assertEqual(item["power"], "unknown")
            self.assertEqual(item["observed_at"], 1)

    def test_request_replay_is_bound_to_payload(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            identity = "a" * 32
            request = {"payload": {"platform": "linux"}, "revision": "previous"}
            with console._db(root) as db:
                db.execute("INSERT INTO operations VALUES (?,?,?,?,?,?)",
                           (identity, "infra.start", "linux", "completed", 1, "{}"))
                db.execute("INSERT INTO operation_requests VALUES (?,?)", (identity, json.dumps(request)))
            self.assertEqual(console.execute(root, "infra.start", request["payload"], identity, "previous")["state"],
                             "completed")
            with self.assertRaises(ValueError):
                console.execute(root, "infra.start", {"platform": "windows"}, identity, "previous")


if __name__ == "__main__":
    unittest.main()
