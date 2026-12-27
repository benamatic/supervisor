from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import tempfile
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_qa.extent_budget import allocation_bound
from native_qa.recovery import RecoveryOperation

CLUSTER = 65536
INFO = {"format": "qcow2", "virtual-size": 4 * CLUSTER, "cluster-size": CLUSTER,
        "format-specific": {"data": {"compat": "1.1", "refcount-bits": 16}}}


class ExtentBudgetTests(unittest.TestCase):
    def test_combines_writable_target_and_repository_on_same_volume(self):
        with tempfile.TemporaryDirectory() as tmp:
            op = RecoveryOperation.__new__(RecoveryOperation)
            op.restore = False
            op.target, op.repository = Path(tmp) / "target", Path(tmp) / "repo"
            op.target.touch()
            op.repository.touch()
            op.contract = {"version": 2, "target_access": "restore_write", "target_logical_bytes": INFO["virtual-size"]}
            op.vm = {"qemu": {}}
            op.check_repository = lambda _: INFO
            with patch("native_qa.recovery.qemu.tools", return_value=("system", "image")), \
                 patch("native_qa.recovery.image_info", return_value=INFO), \
                 patch("native_qa.extent_budget.allocation_bound", return_value={"additional_bytes": 80}), \
                 patch("native_qa.recovery.shutil.disk_usage", return_value=SimpleNamespace(free=100)):
                op.check_offline_capacity("system")
                with self.assertRaisesRegex(ValueError, "Insufficient"):
                    op.check_offline_capacity("recovery")
                with self.assertRaisesRegex(ValueError, "mode"):
                    op.check_offline_capacity("unknown")

    @patch("native_qa.extent_budget.image_command")
    def test_credits_only_real_top_extents(self, command):
        command.side_effect = [
            {"check-errors": 0},
            [{"start": 0, "length": CLUSTER, "offset": CLUSTER, "depth": 0, "data": True},
             {"start": CLUSTER, "length": CLUSTER, "offset": 0, "depth": 1, "data": True},
             {"start": 2 * CLUSTER, "length": 2 * CLUSTER, "depth": 0, "data": False}],
            {"fully-allocated": 5 * CLUSTER}]
        result = allocation_bound("tool", "image", INFO)
        self.assertEqual(result["mapped_top_data_bytes"], CLUSTER)
        self.assertEqual(result["credited_host_bytes"], 0)
        self.assertEqual(result["additional_bytes"], 5 * CLUSTER + 64 * 1024**2)

    @patch("native_qa.extent_budget.image_command")
    def test_rejects_shared_and_corrupt(self, command):
        command.side_effect = [{"check-errors": 0}, [
            {"start": 0, "length": CLUSTER, "offset": CLUSTER, "depth": 0, "data": True},
            {"start": CLUSTER, "length": CLUSTER, "offset": CLUSTER, "depth": 0, "data": True}]]
        with self.assertRaisesRegex(ValueError, "Shared"):
            allocation_bound("tool", "image", INFO)
        command.side_effect = [{"check-errors": 1}]
        with self.assertRaisesRegex(ValueError, "integrity"):
            allocation_bound("tool", "image", INFO)

    def test_rejects_snapshots(self):
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            allocation_bound("tool", "image", dict(INFO, snapshots=[{}]))
        for feature in ({"bitmaps": [{"name": "dirty"}]}, {"corrupt": True}):
            info = dict(INFO, **{"format-specific": {"data": dict(INFO["format-specific"]["data"], **feature)}})
            with self.assertRaisesRegex(ValueError, "Unsupported"):
                allocation_bound("tool", "image", info)


if __name__ == "__main__":
    unittest.main()
