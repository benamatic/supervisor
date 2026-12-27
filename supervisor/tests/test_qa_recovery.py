import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import staged_candidate


class QARecoveryTests(unittest.TestCase):
    def test_insufficient_observation_requires_a_new_probe(self):
        from routed import repeats_insufficient_observation
        original = {"argv": ["python.exe", "-B", "-m", "pytest", "-q", "tests/a.py::test_a", "tests/b.py::test_b"],
                    "cwd": ".", "expected": "2 passed", "rationale": "Prior partial observation"}
        prior = {"request": original, "reason": "Missing measured compression assertion"}
        self.assertTrue(repeats_insufficient_observation(dict(original, rationale="New wording"), prior))
        subset = dict(original, argv=original["argv"][:-1], expected="1 passed")
        self.assertTrue(repeats_insufficient_observation(subset, prior))
        new = dict(original, argv=["python.exe", "-B", "-c", "from product import run; assert run() == 1; print('verified')"])
        self.assertFalse(repeats_insufficient_observation(new, prior))

    def test_partial_review_cannot_escape_assigned_criteria(self):
        import routed

        def response(ids, digest="hash"):
            return {"evidence_sha256": digest, "criteria": [{"id": x} for x in ids]}

        self.assertTrue(routed.review_subset_matches(response(["a"]), "hash", {"a", "b"}))
        for ids, digest in (([], "hash"), (["a", "a"], "hash"), (["c"], "hash"), (["a"], "other")):
            self.assertFalse(routed.review_subset_matches(response(ids, digest), "hash", {"a", "b"}))

    def test_correction_indexes_only_outstanding_criteria(self):
        import hashlib
        import json
        import tempfile
        import routed

        class Files:
            @staticmethod
            def write_json(path, value):
                path.write_text(json.dumps(value))

            @staticmethod
            def sha_file(path):
                return hashlib.sha256(path.read_bytes()).hexdigest()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "evidence").mkdir()
            required = {"done": {"text": "first"}, "missing": {"text": "second"}}
            prior = {"requirements": required, "previous_measured_request_hints": {
                "done": "old", "missing": "hint"}}
            packet, path = routed.observation_correction_packet(
                Files, root, 0, 0, prior, required, {"missing"}, {"done": {"request": "retained"}},
                {"missing"}, {})
            self.assertEqual(json.loads(path.read_text()), {"missing": required["missing"]})
            self.assertEqual(packet["requirements_sha256"], Files.sha_file(path))
            self.assertEqual(packet["requirements"], {"missing": required["missing"]})
            self.assertEqual(packet["correction_criterion_ids"], ["missing"])
            self.assertEqual(packet["previous_measured_request_hints"], {"missing": "hint"})
            self.assertEqual(packet["retained_local_requests"], [{"request": "retained"}])
            self.assertEqual(prior["requirements"], required)

    def test_protocol_coverage_mismatch_is_recoverable(self):
        self.assertTrue(staged_candidate.qa_recoverable("Independent QA evidence or coverage differs"))
        self.assertFalse(staged_candidate.qa_recoverable("Product failed behavioral assertion"))
        self.assertFalse(staged_candidate.qa_recoverable("Worker ownership uncertain"))


if __name__ == "__main__":
    unittest.main()
