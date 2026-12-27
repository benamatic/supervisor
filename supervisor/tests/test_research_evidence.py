import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency


class ResearchEvidenceTests(unittest.TestCase):
    def test_pinned_suite_and_linked_evidence_are_bound(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            stage, suite, cycle = (root / n for n in ("stage", "suite", "cycle"))
            for directory in (stage, suite, cycle):
                directory.mkdir()
            (stage / "module.py").write_text("pass", encoding="utf-8")
            protected = suite / "test_required.py"
            protected.write_text("assert True", encoding="utf-8")
            log = root / "worker.log"
            log.write_text("measured failure", encoding="utf-8")
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({protected.name: agency.sha_file(protected)}), encoding="utf-8")
            cfg = {"protected_suite": {"root": str(suite), "manifest": str(manifest),
                                       "sha256": agency.sha_file(manifest)}}
            task = {"evidence": [str(log)], "lineage": {"evidence_sha256": {str(log): agency.sha_file(log)}}}
            research = {"sources": [{"path": str(p), "observation": "Observed evidence"}
                                    for p in (stage / "module.py", protected, log)],
                        "recommendation": "Verify the linked failure."}
            agency.record_research(research, stage, task, [], cycle, cfg)
            self.assertEqual(len(agency.load_json(cycle / "research-sources.json")["sources"]), 3)
            other = root / "unlisted.txt"
            other.write_text("unlisted", encoding="utf-8")
            with self.assertRaises(agency.AgencyError):
                agency.record_research(dict(research, sources=[{"path": str(other), "observation": "Unlisted"}]),
                                       stage, task, [], cycle, cfg)
            protected.write_text("changed", encoding="utf-8")
            with self.assertRaises(ValueError):
                agency.record_research(research, stage, task, [], cycle, cfg)
            protected.write_text("assert True", encoding="utf-8")
            log.write_text("changed", encoding="utf-8")
            with self.assertRaisesRegex(agency.AgencyError, "Linked research evidence changed"):
                agency.record_research(research, stage, task, [], cycle, cfg)


if __name__ == "__main__":
    unittest.main()
