import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency
import routed
from native_qa import integration, contracts
import qa_coverage


class GuestReadinessTests(unittest.TestCase):
    def test_registration_wakes_only_the_matching_requirement(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plan = root / "plan.json"
            checked = {"adoption": {"version": 3},
                       "checks": {"GUI": {"blocked": "A smoke-checked linux provider and approved build recipe are required"},
                                  "OTHER": {"blocked": "Other prerequisite"}},
                       "guest_acceptance": {"GUI": "linux", "OTHER": "linux"}}
            plan.write_text(json.dumps(checked))
            vm = {"disk": "pinned"}
            native = {"builds": {"linux": {"deployment": {"config": {"vm": vm}}}},
                      "guest_acceptance": {"GUI": "linux", "OTHER": "linux"}}
            cfg = {"approved_plan": {"path": str(plan)}, "native_qa": native}
            task = {"requirement_ids": ["GUI"]}
            with patch.object(integration, "policy", return_value=native), \
                    patch.object(integration, "capabilities", side_effect=[
                        {}, {"linux": {"template": "wrong"}},
                        {"linux": {"template": contracts.digest(vm)}}]):
                self.assertFalse(routed.available_guest_prerequisite(cfg, task))
                self.assertFalse(routed.available_guest_prerequisite(cfg, task))
                self.assertTrue(routed.available_guest_prerequisite(cfg, task))
                self.assertFalse(routed.available_guest_prerequisite(cfg, {"requirement_ids": ["OTHER"]}))
            qa_coverage.require_available(checked, ["GUI"], resolved={"GUI"})
            with self.assertRaisesRegex(ValueError, "OTHER: Other prerequisite"):
                qa_coverage.require_available(checked, resolved={"GUI", "OTHER"})

    def test_empty_readiness_receipt_preserves_configuration_error(self):
        detail = {"status": "inconclusive", "results": [],
                  "diagnostics": {"exception": "Guest test isolation is not configured: build_account, build_sentinel, build_network_probe, build_root, build_python, build_path"}}
        with self.assertRaisesRegex(integration.GuestReadinessError, "receipt-id.*build_account.*build_path") as failure:
            integration.readiness_receipt(detail, "receipt-id")
        self.assertTrue(failure.exception.prerequisite)
        with self.assertRaises(integration.GuestReadinessError):
            integration.readiness_receipt({"status": "passed", "results": []}, "malformed")
        receipt = {"completed": True, "stdout": "ready"}
        self.assertEqual(integration.readiness_receipt(
            {"status": "passed", "results": [{"operation": "guest_test", "receipt": receipt}]}, "ok"), receipt)

    def test_idle_signature_tracks_registration_and_receipts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            source.mkdir()
            install = root / "install"
            install.mkdir()
            cfg = {"source_root": str(source), "native_qa": {"install_root": str(install)}}
            with patch("adapter.source_names", return_value=[]):
                before = agency.idle_signature(cfg, root)
                resource_before = agency.idle_signature(cfg, root, native_resources_only=True)
                (install / "capabilities.json").write_text("{}")
                registered = agency.idle_signature(cfg, root)
                resource_registered = agency.idle_signature(cfg, root, native_resources_only=True)
                self.assertNotEqual(resource_before, resource_registered)
                # Coordinator's own state writes must not obscure a registration
                # arriving between packet construction and the idle baseline.
                (root / "state.json").write_text("{}")
                self.assertEqual(resource_registered, agency.idle_signature(cfg, root, native_resources_only=True))
                receipt = root / "runs" / "cycle-1" / "evidence" / "native-verification.json"
                receipt.parent.mkdir(parents=True)
                receipt.write_text("{}")
                self.assertNotEqual(before, registered)
                self.assertNotEqual(registered, agency.idle_signature(cfg, root))

    def test_runtime_registration_block_waits_for_matching_platform(self):
        vm = {"disk": "pinned"}
        native = {"builds": {"linux": {"deployment": {"config": {"vm": vm}}}},
                  "guest_acceptance": {"GUI": "linux"}}
        cfg = {"native_qa": native}
        task = {"requirement_ids": ["GUI"]}
        reason = routed.GUEST_REGISTRATION_BLOCK + "linux"
        with patch.object(integration, "policy", return_value=native), \
                patch.object(integration, "capabilities", side_effect=[{"windows": {}}, {"linux": {"template": contracts.digest(vm)}}]):
            self.assertFalse(routed.available_guest_prerequisite(cfg, task, reason))
            self.assertTrue(routed.available_guest_prerequisite(cfg, task, reason))


if __name__ == "__main__":
    unittest.main()
