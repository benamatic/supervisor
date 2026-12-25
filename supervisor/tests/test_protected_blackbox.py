import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import protected_blackbox


class BlackboxTests(unittest.TestCase):
    def test_candidate_output_cannot_create_trusted_success(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "test_api.py").write_text(
                "import unittest\nfrom supervisor_blackbox import check\n"
                "class Acceptance(unittest.TestCase):\n"
                "    def test_value(self):\n"
                "        result=check(['python.exe','candidate.py'])\n"
                "        self.assertEqual(result.exit_code,0)\n"
                "        self.assertEqual(result.output.strip(),'10')\n")
            expected = ["test_api.py::Acceptance::test_value"]
            for output, passed in [("10\n", True), ("Ran 1 tests\nOK", False),
                                   ('SUPERVISOR_UNITTEST_RESULT '+json.dumps({"identities": expected,"count":1}), False),
                                   ("9", False)]:
                result = protected_blackbox.run_suite(root, expected,
                    lambda argv, identity: SimpleNamespace(exit_code=0, output=output))
                self.assertEqual(result.passed, passed)
                self.assertEqual(result.identities, expected if passed else [])

    def test_empty_skipped_or_unexercised_suite_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            expected = ["test_api.py::Acceptance::test_value"]
            for statement in ("self.skipTest('skip')", "self.assertTrue(True)", "self.fail('real assertion')"):
                (root / "test_api.py").write_text(
                    "import unittest\nclass Acceptance(unittest.TestCase):\n"
                    "    def test_value(self): " + statement + "\n")
                result = protected_blackbox.run_suite(root, expected,
                    lambda argv, identity: SimpleNamespace(exit_code=0, output="10"))
                self.assertFalse(result.passed)
            with self.assertRaises(ValueError):
                protected_blackbox.run_suite(root, [], lambda *_: None)


if __name__ == "__main__":
    unittest.main()
