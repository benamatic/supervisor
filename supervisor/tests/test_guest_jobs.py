"""Focused guest-job governance checks using a controlled provider."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency
from native_qa import contracts as c, guest_jobs, integration as n
from native_qa.manager import Manager

SHA = "a" * 64
CANDIDATE = {"source_id": SHA, "tree_id": SHA, "candidate_id": "candidate-a"}


class GuestDouble:
    execution_kind = "native"

    def __init__(self):
        self.actual = "incorrect"
        self.calls = 0

    def create(self, lease):
        return {"platform": "linux", "artifact_sha256": SHA}

    def destroy(self, lease):
        pass

    def execute_job(self, lease, job, bundle=None, purpose="verification", **kwargs):
        self.calls += 1
        return {"job_sha256": c.digest(job), "candidate": json.loads(lease["candidate"]),
                "observer_isolation": "diagnostic_only" if purpose == "diagnostic" else "separate_principal",
                "lease": lease["id"], "files_sha256": c.digest(bundle["files"]) if bundle else None, "completed": True, "exit_code": 0,
                "stdout": self.actual, "stderr": "", "artifacts": [],
                "probe": {"argv_sha256": c.digest(job["probe"]), "completed": True,
                          "exit_code": 0, "stdout": self.actual, "stderr": ""}}


class GuestJobTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.provider = GuestDouble()
        self.manager = Manager(self.root / "native-qa", {"linux": self.provider})
        self.config = {"candidate": CANDIDATE, "build": SHA, "artifact_sha256": SHA}
        self.job = {"files": [{"path": "check.py", "content": "print('observed')"}],
                    "argv": ["python3", "{job}/check.py"], "mode": "background", "timeout": 10,
                    "probe": ["{python}", "{app}/app.py"],
                    "observation": {"stream": "stdout", "operator": "contains", "expected": "observed"}}
        self.check = {"id": "behavior", "platform": "linux", "requirements": ["R1"], "paths": ["app.py"],
                      "actions": [], "guest_job": self.job}
        self.policy = {"project": "test", "install_root": str(self.root),
                       "builds": {"linux": {}}, "checks": [self.check]}
        self.cfg = {"native_qa": self.policy}
        self.definitions = {"R1": {"text": "The application reports the observed result"}}

    def test_approved_job_and_tampering(self):
        self.provider.actual = "observed"
        with patch.object(n, "manager", return_value=self.manager), patch.object(n, "environment", return_value=self.config):
            rows = n.run_review(self.cfg, self.root, CANDIDATE, final=True, definitions=self.definitions)
            self.assertEqual(rows[0]["status"], "passed")
            self.assertTrue(n.release_ready(self.cfg, self.root, CANDIDATE, rows, self.definitions))
            source = self.manager.root / (rows[0]["evidence"] + "-job.json")
            source.write_text("{}", encoding="utf-8")
            self.assertFalse(n.release_ready(self.cfg, self.root, CANDIDATE, rows, self.definitions))

    def test_diagnostic_replay(self):
        request = {"check_id": "behavior", "requirement_id": "R1", "reason": "Observe application output",
                   "job": self.job}
        with patch.object(n, "manager", return_value=self.manager), patch.object(n, "environment", return_value=self.config):
            rows = n.diagnose(self.cfg, self.root, CANDIDATE, [request], self.definitions, None,
                              {"app.py": SHA}, lambda: False)
            self.assertEqual(rows[0]["status"], "failed")
            proposal = {"severity": "high", "requirement_ids": ["R1"], "files": ["app.py"],
                        "reproduction": "native-diagnostic:0"}
            records = n.diagnostic_findings(self.cfg, self.root, CANDIDATE, rows, [proposal], self.definitions,
                self.root / "findings.json", agency, None, {"app.py": SHA}, lambda: False)
            self.assertEqual(len(records), 1)
            n.validate_diagnostic_record(self.cfg, self.root, CANDIDATE, records[0]["native_diagnostic"], self.definitions)
            self.provider.actual = "observed"
            repaired = dict(CANDIDATE, candidate_id="candidate-b")
            evidence, binding = n.diagnostic_replay(self.cfg, self.root, repaired, request, self.definitions,
                                                   purpose="repair")
            self.assertTrue(self.manager.verify(evidence, **binding))
            self.assertEqual(self.provider.calls, 3)

    def test_job_boundaries(self):
        with self.assertRaises(ValueError):
            guest_jobs.validate(dict(self.job, files=[{"path": "../escape", "content": ""}]))
        with self.assertRaises(ValueError):
            guest_jobs.plan("web", self.job)
        self.assertIsNone(guest_jobs.measured(self.job, {"completed": False}))

    def test_script_success_without_independent_probe_is_inconclusive(self):
        receipt = {"job_sha256": c.digest(self.job), "observer_isolation": "separate_principal",
                   "completed": True, "exit_code": 0,
                   "stdout": "observed", "stderr": ""}
        self.assertIsNone(guest_jobs.measured(self.job, receipt))
        receipt["probe"] = {"argv_sha256": c.digest(self.job["probe"]), "completed": True,
                            "exit_code": 0, "stdout": "wrong", "stderr": ""}
        self.assertFalse(guest_jobs.measured(self.job, receipt))

    def test_unbound_observer_cannot_credit_acceptance(self):
        job = dict(self.job, probe=[])
        receipt = {"job_sha256": c.digest(job), "completed": True, "exit_code": 0,
                   "stdout": "observed", "stderr": ""}
        self.assertIsNone(guest_jobs.measured(job, receipt))
        self.assertIsNone(guest_jobs.measured(job, dict(receipt, stdout="unexpected")))
        self.assertIsNone(guest_jobs.measured(job, dict(receipt, job_sha256=SHA)))


if __name__ == "__main__":
    unittest.main()
