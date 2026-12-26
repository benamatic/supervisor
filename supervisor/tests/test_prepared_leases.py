import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_qa import integration


class PreparedLeaseTests(unittest.TestCase):
    def test_same_platform_consumes_prepared_lease_once(self):
        requests = [{"check_id": "guest:linux", "requirement_id": rid} for rid in ("A", "B")]
        with patch.object(integration, "policy", return_value={"guest_acceptance": {"A": "linux", "B": "linux"}}), \
             patch.object(integration, "diagnostic_plan", return_value=({"id": "guest:linux"}, [])), \
             patch.object(integration, "test_identity", return_value="identity"), \
             patch.object(integration, "run_review", return_value=[{"status": "passed"}]) as run:
            integration.diagnose({}, Path("."), {}, requests, {}, Path("."), {}, lambda: False,
                                 purpose="verification", prepared_leases={"linux": "lease"})
        self.assertEqual([call.kwargs["prepared_lease"] for call in run.call_args_list], ["lease", None])
        self.assertTrue(all(call.kwargs["preserve_leases"] == ("lease",) for call in run.call_args_list))


if __name__ == "__main__":
    unittest.main()
