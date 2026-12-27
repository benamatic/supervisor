from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_qa.write_quota import CLUSTER, WriteQuota


class WriteQuotaTests(unittest.TestCase):
    def test_unique_clusters_replay_and_latched_exhaustion(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "quota.bin"
            quota = WriteQuota(path, 4 * CLUSTER, 2 * CLUSTER)
            try:
                self.assertTrue(quota.reserve(CLUSTER - 512, 1024))
                self.assertTrue(quota.reserve(0, 2 * CLUSTER))
                self.assertEqual(quota.count, 2)
                self.assertFalse(quota.reserve(2 * CLUSTER, 512))
                self.assertFalse(quota.reserve(0, 512))
            finally:
                quota.close()
            self.assertEqual(path.read_bytes(), b"\1\3")

    def test_rejects_invalid_quota(self):
        with tempfile.TemporaryDirectory() as tmp:
            for size, limit in ((CLUSTER + 1, CLUSTER), (CLUSTER, 0), (CLUSTER, CLUSTER + 1)):
                with self.assertRaises(ValueError):
                    WriteQuota(Path(tmp) / "quota.bin", size, limit)


if __name__ == "__main__":
    unittest.main()
