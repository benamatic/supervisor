import unittest
from unittest.mock import patch

from native_qa.integration import guest_identity


class SharedGuestIdentityTests(unittest.TestCase):
    def test_only_exact_single_requirement_job_shares_identity(self):
        job = {"probe": ["candidate", "verify"]}
        check = {"id": "N1", "platform": "linux", "requirements": ["R1"], "guest_job": job}
        policy = {"checks": [check]}
        request = {"check_id": "guest:linux", "requirement_id": "R1"}
        with patch("native_qa.integration.test_identity", side_effect=lambda p, c: c["id"]):
            self.assertEqual(guest_identity(policy, request, {"id": "synthetic"}, job), "N1")
            self.assertNotEqual(guest_identity(policy, request, {"id": "synthetic"}, {"probe": ["other"]}), "N1")
            check["requirements"].append("R2")
            self.assertNotEqual(guest_identity(policy, request, {"id": "synthetic"}, job), "N1")


if __name__ == "__main__":
    unittest.main()
