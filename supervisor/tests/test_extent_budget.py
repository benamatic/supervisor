from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_qa.extent_budget import allocation_bound

CLUSTER = 65536
INFO = {"format": "qcow2", "virtual-size": 4 * CLUSTER, "cluster-size": CLUSTER,
        "format-specific": {"data": {"compat": "1.1", "refcount-bits": 16}}}


class ExtentBudgetTests(unittest.TestCase):
    @patch("native_qa.extent_budget.image_command")
    def test_credits_only_real_top_extents(self, command):
        command.side_effect = [
            {"check-errors": 0},
            [{"start": 0, "length": CLUSTER, "offset": CLUSTER, "depth": 0, "data": True},
             {"start": CLUSTER, "length": CLUSTER, "offset": 0, "depth": 1, "data": True},
             {"start": 2 * CLUSTER, "length": 2 * CLUSTER, "depth": 0, "data": False}],
            {"fully-allocated": 5 * CLUSTER}]
        result = allocation_bound("tool", "image", INFO)
        self.assertEqual(result["allocated_top_data_bytes"], CLUSTER)
        self.assertEqual(result["additional_bytes"], 4 * CLUSTER + 64 * 1024**2)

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


if __name__ == "__main__":
    unittest.main()
