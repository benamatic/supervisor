import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_qa import contracts as c, recovery_bridge as bridge
from native_qa.manager import Manager


class RecoveryBridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.logical = "a" * 64
        self.seal = {"data": {"logical_bytes": 4096, "logical_sha256": self.logical}}

    def observer(self):
        raw = b"authenticated manifest ciphertext"
        (self.root / "observer.bin").write_bytes(raw)
        sha = hashlib.sha256(raw).hexdigest()
        receipt = {"observer_isolation": "separate_principal",
                   "stdout": json.dumps({"complete": True, "logical_bytes": 4096,
                                         "logical_sha256": self.logical, "snapshot_sha256": sha}),
                   "artifacts": [{"path": "manifest.enc", "name": "observer.bin", "sha256": sha}]}
        detail = {"status": "passed", "results": [{"receipt": receipt}]}
        path = self.root / "evidence.json"
        path.write_text(json.dumps(detail))
        manager = MagicMock(root=self.root)
        manager.describe.return_value = {"artifact": str(path)}
        self.host = {"format": "SQA-SNAPSHOT-1", "logical_bytes": 4096,
                     "logical_sha256": self.logical, "snapshot_sha256": sha}
        return manager, receipt, path

    def test_archive_matches_stopped_source_and_manifest(self):
        manager, receipt, path = self.observer()
        result = bridge.archive_observation(manager, "evidence", self.seal, self.host)
        self.assertEqual(result["observation"]["logical_sha256"], self.logical)
        (self.root / "observer.bin").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "manifest changed"):
            bridge.archive_observation(manager, "evidence", self.seal, self.host)

    def test_reader_must_be_independent_and_match_source(self):
        manager, receipt, path = self.observer()
        self.seal["data"]["logical_sha256"] = "b" * 64
        with self.assertRaisesRegex(ValueError, "differ"):
            bridge.archive_observation(manager, "evidence", self.seal, self.host)
        receipt["observer_isolation"] = "diagnostic_only"
        path.write_text(json.dumps({"status": "passed", "results": [{"receipt": receipt}]}))
        with self.assertRaisesRegex(ValueError, "independent reader"):
            bridge.archive_observation(manager, "evidence", self.seal, self.host)

    def test_interrupted_trigger_cannot_be_cleaned(self):
        manager = Manager.__new__(Manager)
        manager.root = self.root
        manager.lease = MagicMock(return_value={"id": "lease"})
        request = self.root / "recovery-requests" / "lease.json"
        request.parent.mkdir()
        request.write_text(json.dumps({"lease": "lease", "phase": "triggering"}))
        with self.assertRaisesRegex(ValueError, "reviewed reconciliation"):
            manager.cleanup("lease")
        request.write_text(json.dumps({"lease": "lease", "phase": "observing"}))
        with self.assertRaisesRegex(ValueError, "reviewed reconciliation"):
            manager.cleanup("lease")

    def test_capture_requires_candidate_and_independent_reader(self):
        job = {"files": [{"path": "job.py", "content": "pass"}], "argv": ["python", "job.py"],
               "mode": "background", "timeout": 5,
               "observation": {"stream": "stdout", "operator": "equal", "expected": "ok"}}
        recovery = {"operation_id": "capture", "media_build": {}, "nbd_sha256": "a" * 64,
                    "target_logical_bytes": 32 * 1024**2, "repository_bytes": 64 * 1024**2,
                    "capture_job": job, "archive_key_sha256": "b" * 64,
                    "system_write_quota_bytes": 64 * 1024**2}
        check = {"platform": "linux", "recovery": recovery, "guest_job": dict(job, probe=["{app}"])}
        with self.assertRaisesRegex(ValueError, "installed candidate"):
            bridge.contract(check)
        recovery["capture_job"] = dict(job, probe=["{app}"])
        self.assertEqual(bridge.contract(check), recovery)
        check["guest_job"] = job
        with self.assertRaisesRegex(ValueError, "independent archive reader"):
            bridge.contract(check)

    def test_host_proof_cannot_be_replaced_by_guest_claim(self):
        manager, receipt, path = self.observer()
        self.host["logical_sha256"] = "b" * 64
        with self.assertRaisesRegex(ValueError, "host archive verification"):
            bridge.archive_observation(manager, "evidence", self.seal, self.host)

    def test_restore_observations_are_same_lease_and_distinct(self):
        manager = MagicMock()
        manager.describe.return_value = {"lease": "lease"}
        manager.verify.return_value = True
        observations = {"seed": "seed", "archive": "archive", "mutate": "mutate", "restore_trigger": "trigger"}
        restore = {name + "_job": {} for name in ("seed", "archive", "mutate", "restore")}
        args = (manager, observations, restore, "candidate", {}, "identity",
                {"project": "project"}, {"platform": "linux"}, "lease")
        with patch.object(bridge, "trigger_observation", return_value=True),              patch.object(bridge, "session_token", side_effect=["A" * 16, "B" * 16]):
            bridge.verify_restore_observations(*args)
        manager.describe.return_value = {"lease": "other"}
        with self.assertRaisesRegex(ValueError, "another lease"):
            bridge.verify_restore_observations(*args)
        manager.describe.return_value = {"lease": "lease"}
        with patch.object(bridge, "trigger_observation", return_value=True),              patch.object(bridge, "session_token", return_value="A" * 16):
            with self.assertRaisesRegex(ValueError, "equals captured"):
                bridge.verify_restore_observations(*args)


if __name__ == "__main__":
    unittest.main()
