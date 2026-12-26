import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import routed


class CitationCatalogTests(unittest.TestCase):
    def test_catalog_preserves_context_and_measured_results(self):
        class Files:
            @staticmethod
            def write_json(path, value):
                path.write_text(json.dumps(value))

            @staticmethod
            def sha_file(path):
                return hashlib.sha256(Path(path).read_bytes()).hexdigest()

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "evidence").mkdir()
            index = root / "requirements.json"
            index.write_text("{}")
            summary = root / "tests.json"
            summary.write_text("{}")
            output = root / "stdout"
            output.write_text("passed")
            checks = {"test_commands": {"path": str(summary), "sha256": Files.sha_file(summary),
                "results": [{"stdout": str(output), "stdout_sha256": Files.sha_file(output)}]}}
            prior = {"changes": str(index), "diff": str(index)}
            allowed, proofs, _, _, catalog, digest, _ = routed.build_citation_catalog(
                Files, {}, root, root, checks, {}, False, False, None, [], {}, True,
                index, Files.sha_file(index), prior)
            self.assertIn(str(summary), proofs)
            self.assertIn(str(index), allowed)
            self.assertIn(str(output), allowed)
            self.assertEqual(Files.sha_file(catalog), digest)
            self.assertIn(str(output), json.loads(catalog.read_text())["allowed"])


if __name__ == "__main__":
    unittest.main()
