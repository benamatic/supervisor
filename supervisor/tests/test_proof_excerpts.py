import sys
from pathlib import Path
import tempfile
import unittest
import hashlib
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency


class ProofExcerptTests(unittest.TestCase):
    def test_native_archive_source_is_bound_to_verified_bytes(self):
        import zipfile
        import qa_coverage
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "application"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("__main__.py", "assert 2 + 2 == 4")
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            config = {"artifact": {"path": str(path), "sha256": digest}}
            source = qa_coverage.native_artifact_source(config)
            self.assertEqual(source["sha256"], digest)
            proof = {"assertion": "native", "artifact_source": source}
            definitions = {"A": {"proofs": {"key": proof}}}
            excerpt = agency.verified_proof_excerpts(definitions, definitions)[0]["files"][0]
            self.assertEqual(excerpt["text"], "assert 2 + 2 == 4")
            path.write_bytes(b"changed")
            self.assertIsNone(qa_coverage.native_artifact_source(config))
            excerpt = agency.verified_proof_excerpts(definitions, definitions)[0]["files"][0]
            self.assertEqual(excerpt["status"], "unavailable_or_changed")

    def test_each_criterion_receives_verified_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "proof"
            path.write_bytes(b"verified " * 2000)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            proof = {"assertion": "observed", "source": str(path), "source_sha256": digest,
                     "result": str(path), "result_sha256": digest}
            definitions = {rid: {"proofs": {"key": proof}} for rid in ("A", "B")}
            rows = agency.verified_proof_excerpts(definitions, definitions)
            self.assertEqual(len(rows), 2)
            self.assertTrue(all(f.get("text") for row in rows for f in row["files"]))
            path.write_bytes(b"changed")
            rows = agency.verified_proof_excerpts(definitions, definitions)
            self.assertTrue(all(f["status"] == "unavailable_or_changed" for row in rows for f in row["files"]))


if __name__ == "__main__":
    unittest.main()
