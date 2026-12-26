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

    def test_protocol_coverage_mismatch_is_recoverable(self):
        self.assertTrue(staged_candidate.qa_recoverable("Independent QA evidence or coverage differs"))
        self.assertFalse(staged_candidate.qa_recoverable("Product failed behavioral assertion"))
        self.assertFalse(staged_candidate.qa_recoverable("Worker ownership uncertain"))


if __name__ == "__main__":
    unittest.main()
