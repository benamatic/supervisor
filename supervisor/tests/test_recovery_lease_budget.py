from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_qa.lease_budget import recovery_seconds, validate_deadline


class RecoveryLeaseBudgetTests(unittest.TestCase):
    def test_node_advertises_only_enabled_recovery_role(self):
        from native_qa.node_server import Service
        node = Service.__new__(Service)
        node.platform = "linux"
        node.config = {"disposable_guest": True, "allow_recovery_leases": True}
        with patch("native_qa.guest_test.isolation_prerequisites", return_value=[]):
            report = node.dispatch({"platform": "linux", "operation": "health"})
            self.assertIn("recovery_lease", report["capabilities"])
            node.config["allow_recovery_leases"] = False
            report = node.dispatch({"platform": "linux", "operation": "health"})
            self.assertNotIn("recovery_lease", report["capabilities"])
        with patch("native_qa.guest_build.build", return_value="built"):
            self.assertEqual(node.dispatch({"platform": "linux", "operation": "build"}), "built")

    def test_geometry_and_immutable_deadline(self):
        size = 64 * 1024**3
        seconds = recovery_seconds(size)
        self.assertEqual(seconds, 23480)
        binding = {"contract_sha256": "a" * 64, "target_logical_bytes": size}
        self.assertEqual(validate_deadline(binding, 100 + seconds, 100, enabled=True,
                                          platform="linux", disposable=True), seconds)
        for expires, enabled, platform, disposable in (
                (101 + seconds, True, "linux", True),
                (100 + seconds, False, "linux", True),
                (100 + seconds, True, "ios", True),
                (100 + seconds, True, "linux", False),
                (100, True, "linux", True)):
            with self.assertRaises(ValueError):
                validate_deadline(binding, expires, 100, enabled=enabled,
                                  platform=platform, disposable=disposable)

    def test_rejects_unsupported_geometry_and_binding(self):
        for size in (0, 65537, 64 * 1024**3 + 65536, True):
            with self.assertRaises(ValueError):
                recovery_seconds(size)
        with self.assertRaises(ValueError):
            validate_deadline({"contract_sha256": "bad", "target_logical_bytes": 1024**2},
                              101, 100, enabled=True, platform="windows", disposable=True)


if __name__ == "__main__":
    unittest.main()
