"""Focused checks for the protected native proposal boundary."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import native_proposal
import engine_settings
import engines
import governance
import service_web
from native_qa.manager import Manager


class NativeProposalTest(unittest.TestCase):
    def test_only_project_owned_lease_can_be_cancelled(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            state = root / "state"
            profile = root / "agency/profile/project.json"
            governance.atomic(profile, {"state_dir": str(state), "native_qa": {"project": "mine"}})
            manager = Manager(state / "native-qa", {})
            owned, other = "a" * 32, "b" * 32
            with manager.db() as db:
                for identity, project in ((owned, "mine"), (other, "other")):
                    db.execute("INSERT INTO leases VALUES (?,?,?,?,?,?,?,?,?)",
                               (identity, project, "linux", "{}", "{}", "running", 256, 9999999999, 0))
            view = service_web.agency_leases(root)
            self.assertEqual([row["id"] for row in view["leases"]], [owned])
            with self.assertRaises(ValueError):
                service_web.cancel_agency_lease(root, {"lease": other, "confirm": other, "revision": view["revision"]})
            service_web.cancel_agency_lease(root, {"lease": owned, "confirm": owned, "revision": view["revision"]})
            self.assertTrue(manager.lease(owned)["cancelled"])
            self.assertFalse(manager.lease(other)["cancelled"])

    def test_mixed_role_selection_is_frozen_for_invocation(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            settings = engine_settings.read_settings(root)
            revision = governance.digest(settings)
            settings["default"] = {"engine": "claude", "provider": "anthropic",
                                   "model": "test-model", "reasoning_effort": None}
            engine_settings.update_settings(root, settings, revision)
            engineering = engine_settings.resolve(root, "integration")
            settings["areas"]["qa"] = {"engine": "codex", "provider": "openai",
                                       "model": "gpt-6-luna", "reasoning_effort": "low"}
            engine_settings.update_settings(root, settings, governance.digest(engine_settings.read_settings(root)))
            self.assertEqual(engine_settings.resolve(root, "routed_qa")["engine"], "codex")
            self.assertEqual(engine_settings.resolve(root, "integration")["engine"], "claude")
            argv = engines.build_command({"_config_path": str(root), "_engine_selection": engineering},
                                         "integration", root, root / "schema", root / "result")
            self.assertIn("native_bridge.py", argv[2])
            self.assertEqual(json.loads(argv[3])["engine"], "claude")

    def test_scoped_proposal_and_rejected_escape(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            stage = root / "stage"
            stage.mkdir()
            (stage / "app.py").write_text("old", encoding="utf-8")
            schema = root / "schema.json"
            schema.write_text('{"type":"object"}', encoding="utf-8")
            before = hashlib.sha256(b"old").hexdigest()
            def command(cfg, role, workspace, schema_path, output, **kwargs):
                prompt = (Path(output).parent / "proposal.prompt.txt").read_text(encoding="utf-8")
                self.assertNotIn(before, prompt)
                short = json.loads(prompt.split("Untrusted current file content:\n")[1])[0]["sha256"]
                script = (
                    "import json,pathlib;"
                    f"pathlib.Path({str(output)!r}).write_text(json.dumps("
                    f"{{'result':{{'ok':True}},'changes':[{{'path':'app.py','before_sha256':{short!r},'content':'new'}}]}}));"
                    "print(json.dumps({'type':'thread.started','thread_id':'native-test'}));"
                    "print(json.dumps({'type':'turn.completed','usage':{}}))")
                return [sys.executable, "-B", "-c", script]
            def validate(result):
                self.assertEqual(result, {"ok": True})
            with patch.object(native_proposal.engines, "build_command", side_effect=command):
                native_proposal.apply({"_config_path": str(root)}, "integration", stage,
                    {"scope": ["app.py"]}, "test", evidence_dir=root / "evidence",
                    schema_path=schema, output_path=root / "result.json",
                    events_path=root / "events.jsonl", validate_result=validate)
            self.assertEqual((stage / "app.py").read_text(), "new")
            with self.assertRaises(ValueError):
                native_proposal.apply_changes(stage, ["app.py"], [
                    {"path": "../outside", "before_sha256": None, "content": "bad"}])
            self.assertFalse((root / "outside").exists())
