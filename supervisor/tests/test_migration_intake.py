import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import migrate_plan


class MigrationIntakeTests(unittest.TestCase):
    def test_retains_only_verified_intake(self):
        with tempfile.TemporaryDirectory() as temp:
            source, dest = Path(temp) / "old", Path(temp) / "new"
            source.mkdir()
            evidence = b'{"excerpts":{}}'
            (source / "intake-evidence.json").write_bytes(evidence)
            (source / "onboarding.json").write_text(json.dumps({
                "intake_evidence_sha256": hashlib.sha256(evidence).hexdigest()}))
            migrate_plan.retain_intake(source, dest)
            self.assertEqual((dest / "intake-evidence.json").read_bytes(), evidence)
            (source / "intake-evidence.json").write_bytes(b"changed")
            with self.assertRaises(ValueError):
                migrate_plan.retain_intake(source, dest)
