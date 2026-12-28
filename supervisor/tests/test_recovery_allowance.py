import unittest

from supervisor.blocker_recovery import correction_count


class RecoveryAllowanceTests(unittest.TestCase):
    def test_diagnostics_do_not_spend_corrective_allowance(self):
        actions = [{"operation": "inspect_diagnostics"}, {"operation": "probe_runtime"},
                   {"operation": "prepare_runtime"}, {"operation": "probe_runtime"}]
        self.assertEqual(correction_count(actions), 1)
        actions.append({"operation": "recover_owned_resource"})
        self.assertEqual(correction_count(actions), 2)


if __name__ == "__main__":
    unittest.main()
