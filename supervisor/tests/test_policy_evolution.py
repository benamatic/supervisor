import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency
import evaluation
import governance as gov
import policy_evolution as policy


class PolicyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="policy fixture ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.critic = {"verdict": "review", "alternative": "Missing evidence",
                       "benefit": "Smaller context", "risk": "Lost detail"}

    def seed(self):
        for n in range(2):
            c = gov.contract({"id": f"T{n}", "scope": ["calc.py"], "criteria": ["test"]},
                             {"source_id": "s", "tree_id": "t", "candidate_id": "c"}, "run", f"a{n}")
            gov.transition(self.root, c, None, "assigned", "select")
            gov.transition(self.root, c, "assigned", "executing", "work")
            gov.transition(self.root, c, "executing", "failed", "independent failure")
        return [e["id"] for e in policy.evidence(self.root)]

    def candidate(self, refs):
        return policy.proposal(policy.incumbent(), {"context_mode": "compact"},
                               "Reduce repeated context", refs, "packet_bytes")

    def test_protected_settings_and_independent_critic(self):
        for change in ({"authority": "admin"}, {"phase_seconds": 601}, {"repair_limit": 0},
                       {"context_mode": "exec arbitrary code"}, {"history_limit": True}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                policy.proposal(policy.incumbent(), change, "x", ["a", "b"], "packet_bytes")
        with self.assertRaises(ValueError):
            policy.critic_check(self.critic, "same", "same")
        c = self.candidate(["a", "b"])
        with self.assertRaises(ValueError):
            policy.validate_candidate(dict(c, parent="stale"), policy.incumbent())
        with self.assertRaises(ValueError):
            policy.review(self.root, c, self.critic, "one", "two", environment="fixture")

    def test_comparison_protects_heldout_and_corpus(self):
        c = self.candidate(["a", "b"])
        result = evaluation.compare(policy.incumbent(), c)
        self.assertTrue(result["pass"])
        self.assertEqual(result["summary"]["held_out"]["candidate"]["correct"], 18)
        bad = policy.proposal(policy.incumbent(), {"history_limit": 1}, "less", ["a", "b"], "packet_bytes")
        self.assertFalse(evaluation.compare(policy.incumbent(), bad)["pass"])
        altered = self.root / "scenarios.json"
        altered.write_text("{}")
        with patch.object(evaluation, "CORPUS", altered), self.assertRaises(ValueError):
            evaluation.measure(policy.incumbent())

    def test_shadow_activation_canary_and_rollback(self):
        c = self.candidate(self.seed())
        r = policy.review(self.root, c, self.critic, "proposer", "critic", environment="live")
        self.assertTrue(r["would_promote"])
        with self.assertRaises(ValueError):
            policy.activate(self.root, c["version"], environment="fixture", quiescent=True, enabled=True)
        other = self.root / "fixture"
        other.mkdir()
        # Copy only synthetic lifecycle evidence.
        (other / gov.DATABASE).write_bytes((self.root / gov.DATABASE).read_bytes())
        policy.review(other, c, self.critic, "proposer", "critic", environment="fixture")
        with self.assertRaises(ValueError):
            policy.activate(other, c["version"], environment="fixture", quiescent=False, enabled=True)
        policy.activate(other, c["version"], environment="fixture", quiescent=True, enabled=True)
        self.assertEqual(policy.active(other)["version"], c["version"])
        policy.completed(other, "one", accepted=True, safe=True, quiescent=True)
        policy.completed(other, "one", accepted=True, safe=True, quiescent=True)
        self.assertEqual(policy.load(other)["canary"]["remaining"], 2)
        policy.completed(other, "two", accepted=False, safe=True, quiescent=True)
        self.assertEqual(policy.active(other)["version"], "incumbent-v1")
        self.assertTrue(any(e["event"] == "rollback" for e in policy.load(other)["history"]))

    def test_fresh_roles_shadow_and_fixture_promotion(self):
        self.seed()
        for n in range(policy.INTERVAL):
            policy.completed(self.root, str(n), accepted=True, safe=True, quiescent=True)
        from fixture import create_fixture
        cfg_path = create_fixture(self.root / "demo")
        cfg = agency.config_from(cfg_path)
        cfg["policy_evolution"] = {"enabled": True, "allow_fixture_activation": True}
        agency.maybe_review(cfg, self.root, lambda: False)
        registry = policy.load(self.root)
        self.assertIsNotNone(registry["canary"])
        row = registry["reviews"][0]
        self.assertNotEqual(row["proposer_id"], row["critic_id"])
        self.assertEqual(registry["review_attempts"], 1)
        self.assertFalse(policy.due(self.root))
        with self.assertRaises(agency.AgencyError):
            agency.current_policy(dict(cfg, mode="project"), self.root)




if __name__ == "__main__":
    unittest.main()
