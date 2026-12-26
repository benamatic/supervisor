import unittest
import governance


class OperationBudgetTests(unittest.TestCase):
    def test_explicit_bounded_budget(self):
        self.assertEqual(governance.operation_seconds({}, "test"), 1800)
        self.assertEqual(governance.operation_seconds({"operation_budgets": {"build": 3600}}, "build"), 3600)
        for value in (0, 7201, True, "3600"):
            with self.assertRaises(ValueError):
                governance.operation_seconds({"operation_budgets": {"build": value}}, "build")
