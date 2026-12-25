"""State records fail closed when damaged, and schema files remain readable."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency


class StateSchemaTests(unittest.TestCase):
    def test_invalid_state_is_preserved_and_refused(self):
        with tempfile.TemporaryDirectory(prefix="invalid agency state ") as folder:
            root = Path(folder)
            path = root / "state.json"
            for changes in ({"version": True}, {"status": []}, {"cycle": -1}, {"decisions": [None]},
                            {"attempts": {"TASK": [None]}}, {"task_blocks": {"TASK": None}},
                            {"checkpoint": {"candidate_id": "missing-identity"}}):
                with self.subTest(changes=changes):
                    state = dict(agency.empty_state(), **changes)
                    path.write_text(json.dumps(state), encoding="utf-8")
                    original = path.read_bytes()
                    with self.assertRaises(agency.AgencyError):
                        agency.read_state(root)
                    self.assertEqual(path.read_bytes(), original)

    def test_published_schemas_are_json(self):
        root = Path(__file__).resolve().parents[1] / "schemas"
        for name in ("state.schema.json", "task-contract.schema.json", "lifecycle-event.schema.json", "requirements-ledger.schema.json"):
            self.assertEqual(json.loads((root / name).read_text(encoding="utf-8"))["type"], "object")

    def test_codex_prefix_cannot_resume_or_bypass_sandbox(self):
        with tempfile.TemporaryDirectory(prefix="agency config ") as folder:
            root = Path(folder)
            (root / "source").mkdir()
            config = {"mode": "fixture", "source_root": str(root / "source"), "state_dir": str(root / "state")}
            path = root / "config.json"
            for argument in ("resume", "fork", "exec", "--dangerously-bypass-approvals-and-sandbox", "danger-full-access"):
                path.write_text(json.dumps(dict(config, codex=["codex", argument])), encoding="utf-8")
                with self.assertRaises(agency.AgencyError):
                    agency.config_from(path)
            path.write_text(json.dumps(dict(config, codex=["codex", "-c", "windows.sandbox=mxc"])), encoding="utf-8")
            agency.config_from(path)


if __name__ == "__main__":
    unittest.main()
