import unittest

from supervisor import check_measurements


class CheckMeasurements(unittest.TestCase):
    def test_retained_and_duplicate_receipts_do_not_charge_fresh_work(self):
        fresh = {"worker_record_sha256": "a", "seconds": 3, "host_stem": "batch", "host_batch_seconds": 5}
        retained = {"worker_record_sha256": "b", "seconds": 8, "reused_from": {"sha256": "old"}}
        result = check_measurements.summarize([
            {"results": [fresh, fresh, retained, {"seconds": 9}]},
            {"reused_from": {"sha256": "old"}, "results": [fresh]},
        ])
        self.assertEqual(result, {"check_seconds": 3, "host_batch_seconds": 5,
            "retained_check_seconds": 8, "fresh_check_receipts": 1, "retained_check_receipts": 1,
            "fresh_host_batches": 1, "unknown_check_measurements": 1})
