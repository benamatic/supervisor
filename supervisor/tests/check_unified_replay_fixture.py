"""Controlled repeatability checks shared with the native QA CI test."""
from pathlib import Path
import json
import sys
from unittest.mock import patch

sys.path[:0] = [str(Path("supervisor").resolve()), str(Path(__file__).resolve().parent)]
from native_qa import integration as n


def exercise(case, candidate):
    case.p["checks"] = case.checks[:1]
    check = case.p["checks"][0]
    config = {"candidate": candidate, "build": "a" * 64, "artifact_sha256": "a" * 64}
    binding = dict(project="test", platform="web", candidate=candidate, config=config,
                   test_id=n.test_identity(case.p, check), actions=check["actions"])
    proposal = {"severity": "high", "reproduction": "native:audio",
                "requirement_ids": ["audio"], "files": ["audio.py"]}
    with patch.object(n, "manager", return_value=case.manager), patch.object(n, "environment", return_value=config):
        case.provider.actual = "Completed"
        first = n.run_review(case.cfg, case.root, candidate, final=True)[0]
        case.assertEqual(first["status"], "failed")
        case.provider.actual = "Cancelled"
        # An invalid proposal must not suppress the approved finding.
        n.corroborate(case.cfg, case.root, candidate, [first],
                      [dict(proposal, files=["outside.py"]), proposal, proposal],
                      None, {"audio.py": "a" * 64}, lambda: False)
        case.assertEqual(case.provider.creates, 2)
        case.assertEqual(first["corroboration"]["status"], "passed")
        case.assertEqual(first["classification"], "flaky")
        case.assertNotIn("reproduction", first)
        repeat = first["corroboration"]["evidence"]
        case.assertFalse(case.manager.verify(repeat, **binding))
        raw = json.loads((case.manager.root / (repeat + ".json")).read_text(encoding="utf-8"))
        case.assertEqual((raw["status"], raw["purpose"]), ("passed", "corroboration"))
        case.assertIsNone(case.manager.find_verified(**binding))
        case.assertFalse(n.release_ready(case.cfg, case.root, candidate, [first]))
        # A fresh ordinary verification after a flaky retry is sufficient.
        recovery = n.run_review(case.cfg, case.root, candidate, final=True)[0]
        case.assertEqual(recovery["status"], "passed")
        case.assertTrue(n.release_ready(case.cfg, case.root, candidate, [recovery]))
        case.provider.actual = "Completed"
        n.run_review(case.cfg, case.root, candidate, final=True, only="audio")
        case.provider.actual = "Cancelled"
        diagnostic = n.run_review(case.cfg, case.root, candidate, final=True, purpose="diagnostic")[0]
        case.assertFalse(case.manager.verify(diagnostic["evidence"], **binding))
        case.assertFalse(case.manager.verify(recovery["evidence"], **binding))
        fresh = n.run_review(case.cfg, case.root, candidate, final=True)[0]
        case.assertTrue(n.release_ready(case.cfg, case.root, candidate, [fresh]))


def exercise_boundaries_and_unavailable(case, candidate):
    check = case.checks[0]
    case.p["checks"] = [check]
    config = {"candidate": candidate, "build": "a" * 64, "artifact_sha256": "a" * 64}
    other = dict(candidate, candidate_id="project-bbbbbbbbbbbb")
    other_config = dict(config, candidate=other)
    different = dict(other_config, artifact_sha256="b" * 64)
    identity = n.test_identity(case.p, check)

    def observe(cand, runtime, purpose="verification"):
        lease = case.manager.acquire("test", "web", cand, runtime)
        return case.manager.execute(lease, identity, check["actions"], purpose=purpose)

    binding = dict(project="test", platform="web", candidate=candidate, config=config,
                   test_id=identity, actions=check["actions"])
    case.provider.actual = "Completed"
    observe(candidate, config)
    case.provider.actual = "Cancelled"
    observe(candidate, config, "corroboration")
    observe(other, other_config, "repair")
    observe(other, different, "repair")
    case.assertIsNone(case.manager.find_verified(**binding))
    case.assertTrue(case.manager.verify(observe(candidate, config), **binding))

    unavailable_candidate = dict(candidate, candidate_id="project-cccccccccccc")
    with patch.object(n, "manager", return_value=case.manager), patch.object(n, "environment", return_value=config):
        case.provider.actual = "Completed"
        original = n.run_review(case.cfg, case.root, unavailable_candidate, final=True, only="audio")[0]
        proposal = {"severity": "high", "reproduction": "native:audio",
                    "requirement_ids": ["audio"], "files": ["audio.py"]}
        with patch.object(n, "environment", side_effect=RuntimeError("Build unavailable")) as resolve:
            for _ in range(2):
                n.corroborate(case.cfg, case.root, unavailable_candidate, [original], [proposal, proposal],
                              None, {"audio.py": "a" * 64}, lambda: False)
            case.assertEqual(resolve.call_count, 1)
            case.assertEqual(original["corroboration"]["status"], "unavailable")
            case.assertIn("Build unavailable", original["corroboration"]["error"])
        with case.manager.db() as db:
            count = db.execute("SELECT count(*) FROM attempt_errors WHERE detail='Build unavailable'").fetchone()[0]
        case.assertEqual(count, 1)
        cancelled_candidate = dict(candidate, candidate_id="project-dddddddddddd")
        original = n.run_review(case.cfg, case.root, cancelled_candidate, final=True, only="audio")[0]
        with patch.object(n, "environment", side_effect=AssertionError("Unexpected provisioning")):
            n.corroborate(case.cfg, case.root, cancelled_candidate, [original], [proposal, proposal],
                          None, {"audio.py": "a" * 64}, lambda: True)
            n.corroborate(case.cfg, case.root, cancelled_candidate, [original], [proposal],
                          None, {"audio.py": "a" * 64}, lambda: False)
        case.assertEqual(original["corroboration"]["status"], "cancelled")


if __name__ == "__main__":
    from test_native_qa import NativeTests, CANDIDATE
    case = NativeTests()
    case.setUp()
    try:
        exercise(case, CANDIDATE)
        print("Repeatability and duplicate corroboration passed")
    finally:
        case.doCleanups()
