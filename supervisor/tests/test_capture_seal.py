from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_qa import contracts as c
from native_qa.recovery import RecoveryOperation

SHA = "a" * 64
CANDIDATE = {"candidate_id": "candidate", "source_id": SHA, "tree_id": SHA}
CONTRACT = {"version": 3, "operation_id": "capture", "plan_sha256": SHA,
            "media_sha256": SHA, "repository_bytes": 1024**2, "target_access": "read_only",
            "nbd_sha256": SHA, "target_logical_bytes": 1024**2, "system_write_quota_bytes": 64 * 1024**2, "archive_key_sha256": SHA, "archive_key_path": str(Path(__file__).resolve())}


class CaptureSealTests(unittest.TestCase):
    def test_contract_rejects_predeclared_or_writable_capture(self):
        self.assertEqual(c.recovery_contract(CONTRACT), CONTRACT)
        for change in ({"target_access": "restore_write"}, {"target_logical_bytes": 123},
                       {"logical_sha256": SHA}, {"nbd_sha256": "bad"}):
            with self.assertRaises(ValueError):
                c.recovery_contract(dict(CONTRACT, **change))

    @patch("native_qa.recovery.qemu.confirm_stopped")
    @patch("native_qa.recovery.qemu.verify_host_slot")
    @patch("native_qa.recovery.immutable_identity", return_value=[1, 2, 3, 4])
    @patch("native_qa.bounded_nbd.scan_index", return_value=(SHA, b"index"))
    def test_measure_and_reject_changed_binding(self, measure, identity, slot, stopped):
        operation = RecoveryOperation.__new__(RecoveryOperation)
        operation.contract = CONTRACT
        operation.binding = SHA
        operation.lease = {"id": "lease"}
        operation.vm = {"qemu": {"root": "tools"}}
        operation.target = Path("target")
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        operation.source_index = Path(temporary.name) / "index.bin"
        operation.authorize = MagicMock()
        operation.state = lambda: {"name": "machine", "pid": 123}
        current = {"candidate": CANDIDATE, "machine": {"id": "machine"},
                   "launch": {"name": "machine", "disk": None, "qmp_port": None, "pid": 123, "recovery": None}}
        operation.seal_capture(current)
        self.assertEqual(current["capture_seal"]["data"]["logical_sha256"], SHA)
        operation.verify_capture_seal(current)
        identity.return_value = [1, 2, 3, 5]
        with self.assertRaisesRegex(ValueError, "seal differs"):
            operation.verify_capture_seal(current)
        identity.return_value = [1, 2, 3, 4]
        current["capture_seal"]["data"]["logical_sha256"] = "b" * 64
        with self.assertRaisesRegex(ValueError, "seal differs"):
            operation.verify_capture_seal(current)


if __name__ == "__main__":
    unittest.main()
