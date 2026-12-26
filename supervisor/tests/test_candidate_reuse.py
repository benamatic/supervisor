import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency
import local_observation
import project_runner
import routed


class CandidateReuseTests(unittest.TestCase):
    def test_exact_verified_observation_avoids_worker(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            previous = root / "cycle-000001" / "evidence"
            previous.mkdir(parents=True)
            current = root / "cycle-000002"
            (current / "evidence").mkdir(parents=True)
            request = {"requirement_id": "A", "argv": ["python", "test.py"]}
            candidate = {"candidate_id": "c", "source_id": "s", "tree_id": "t"}
            row = {"requirement_id": "A", "request": request, "passed": True}
            path = previous / "local-verification.json"
            path.write_text(json.dumps({"candidate": candidate, "rows": [row]}))
            with patch.object(project_runner, "check_configuration", return_value="config"), \
                 patch.object(local_observation, "verify_row") as verify, \
                 patch.object(local_observation, "observe") as observe:
                ref, rows = routed.observe_with_candidate_reuse(
                    agency, {}, {}, root, current, candidate, candidate, {}, [request], {"A": {}},
                    lambda: False, [(path, {"candidate": candidate, "rows": [row]})])
            verify.assert_called_once()
            observe.assert_not_called()
            self.assertEqual(rows[0]["reused_from"]["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
            self.assertEqual(agency.sha_file(Path(ref["path"])), ref["sha256"])


if __name__ == "__main__":
    unittest.main()
