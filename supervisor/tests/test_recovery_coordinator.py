from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_qa.coordinator import continue_operation

SHA = "a" * 64
CANDIDATE = {"candidate_id": "candidate", "source_id": SHA, "tree_id": SHA}


class CoordinatorTests(unittest.TestCase):
    def fixture(self, phase):
        manager = MagicMock()
        operation = MagicMock()
        operation.config = {"candidate": CANDIDATE}
        operation.contract = {"plan_sha256": SHA}
        operation.journal.exists.return_value = True
        operation.load.return_value = {"phase": phase, "launch": {"name": "owned", "disk": None, "qmp_port": None, "pid": 42, "recovery": None}}
        operation.state.return_value = {"name": "owned", "pid": 42}
        manager.recovery_owner.return_value = ({"state": "recovery"}, operation)
        manager.lease.return_value = {"state": "ready"}
        return manager, operation

    def test_binding_rejected_before_effects(self):
        manager, operation = self.fixture("prepared")
        with self.assertRaises(ValueError):
            continue_operation(manager, "lease", SHA, CANDIDATE, "b" * 64)
        manager.begin_recovery.assert_not_called()
        manager.recovery_step.assert_not_called()

    @patch("native_qa.coordinator.qemu.exited", return_value=False)
    def test_wait_does_not_stop_guest(self, exited):
        manager, operation = self.fixture("prepared")
        result = continue_operation(manager, "lease", SHA, CANDIDATE, SHA)
        self.assertEqual(result["status"], "waiting_for_guest_powerdown")
        manager.recovery_step.assert_not_called()

    @patch("native_qa.coordinator.qemu.exited", return_value=True)
    @patch("native_qa.coordinator.qemu.confirm_stopped")
    def test_advances_only_ordered_steps(self, confirm, exited):
        manager, operation = self.fixture("prepared")
        phases = ["system_stopped", "recovery_booting", "recovery_running",
                  "recovery_stopped", "system_booting", "system_running", "finished"]
        manager.recovery_step.side_effect = [{"phase": phase, "launch": {"name": "owned", "disk": None, "qmp_port": None, "pid": 42, "recovery": None}}
                                             for phase in phases]
        result = continue_operation(manager, "lease", SHA, CANDIDATE, SHA)
        self.assertEqual(result["status"], "finished")
        self.assertFalse(result["product_verified"])
        self.assertEqual([call.args[2] for call in manager.recovery_step.call_args_list],
                         ["observe_system_stopped", "boot_recovery", "observe_recovery",
                          "observe_recovery_stopped", "boot_system", "observe_system", "finish"])

    def test_unknown_phase_blocks(self):
        manager, operation = self.fixture("preparing")
        with self.assertRaisesRegex(ValueError, "reconciliation"):
            continue_operation(manager, "lease", SHA, CANDIDATE, SHA)
        manager.recovery_step.assert_not_called()
