import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import staged_candidate


class QARecoveryTests(unittest.TestCase):
    def test_protocol_coverage_mismatch_is_recoverable(self):
        self.assertTrue(staged_candidate.qa_recoverable("Independent QA evidence or coverage differs"))
        self.assertFalse(staged_candidate.qa_recoverable("Product failed behavioral assertion"))
        self.assertFalse(staged_candidate.qa_recoverable("Worker ownership uncertain"))


if __name__ == "__main__":
    unittest.main()
