import json
from pathlib import Path
import tempfile
import unittest

import prerequisites


class PrerequisiteDispositionTests(unittest.TestCase):
    def test_missing_capability_is_scoped_to_task(self):
        cfg = {"task_prerequisites": {}}
        result = prerequisites.disposition(cfg, "observe", ["guest.observe"])
        self.assertFalse(result.ready)
        self.assertEqual(result.record()["blockers"][0]["capability"], "guest.observe")
        self.assertTrue(prerequisites.disposition(cfg, "local", ["local.tool"]).record()["blockers"])
        self.assertFalse(prerequisites.disposition(cfg, "explicit").ready)
        self.assertTrue(prerequisites.disposition(cfg, "ordinary", requires_binding=False).ready)
        self.assertFalse(prerequisites.disposition(cfg, "local", ["local.tool"], requires_binding=False).ready)

    def test_reviewed_receipt_requires_current_evidence(self):
        from inventory import sha
        import project_runner
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            evidence = root / "proof"
            evidence.write_text("verified", encoding="utf-8")
            receipt = root / "receipt.json"
            binding = {"id": "guest.observe", "kind": "resource", "identity": "pinned",
                       "receipt": str(receipt)}
            cfg = {"state_dir": tmp, "task_prerequisites": {"observe": [binding]}}
            receipt.write_text(json.dumps(dict(binding, state="ready", evidence_path=str(evidence),
                evidence_sha256=sha(evidence), configuration_sha256="config")), encoding="utf-8")
            with patch.object(project_runner, "check_configuration", return_value="config"):
                self.assertTrue(prerequisites.disposition(cfg, "observe", ["guest.observe"]).ready)
                evidence.write_text("changed", encoding="utf-8")
                self.assertFalse(prerequisites.disposition(cfg, "observe", ["guest.observe"]).ready)
