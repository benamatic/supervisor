import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency
import local_observation as local
import routed


class RefinementTests(unittest.TestCase):
    def test_harness_exception_is_not_candidate_exception(self):
        harness = 'Traceback (most recent call last):\n  File "<string>", line 1, in <module>\nKeyError: logical_sha256\nDuring handling of the above exception, another exception occurred:\nPermissionError: locked'
        candidate = 'Traceback (most recent call last):\n  File "<string>", line 1, in <module>\n  File "C:/stage/project/product.py", line 4, in run\nKeyError: logical_sha256'
        self.assertTrue(local.harness_failure(harness, {"product.py": "hash"}))
        self.assertFalse(local.harness_failure(candidate, {"product.py": "hash"}))
        self.assertFalse(local.harness_failure(harness.replace("KeyError: logical_sha256", "AssertionError"), {"product.py": "hash"}))

    def exercise(self, mode):
        with tempfile.TemporaryDirectory() as directory:
            cycle = Path(directory)
            evidence = cycle / "evidence"
            evidence.mkdir()
            target = {"candidate_id": "candidate", "source_id": "source", "tree_id": "tree", "files": {"product.py": "hash"}}
            required = {r: {"text": r} for r in ("R1", "R2")}
            cfg = {"mode": "fixture", "execution_worker": {"root": str(Path(sys.executable).parent)}}
            def request(rid, n):
                return {"requirement_id": rid, "argv": ["python", "-B", "-c",
                        f"from product import check; assert check() == {n}; print('verified')"],
                        "cwd": ".", "exit_code": 0, "operator": "equal", "expected": "verified",
                        "rationale": "Verify the exact candidate behavior directly."}
            old = [{"requirement_id": rid, "request": local.pin_python(request(rid, 1), cfg), "passed": True, "status": "passed",
                    "plan": rid+"-plan", "worker_record": rid+"-worker", "log": rid+"-log"}
                   for rid in required]
            if mode.startswith("adjudicate"):
                stage = cycle / "stage"
                stage.mkdir()
                source = stage / "product.py"
                source.write_text("def check(): return 2", encoding="utf-8")
                target["files"]["product.py"] = agency.sha_file(source)
                old[0]["passed"] = False
                old[0]["status"] = "harness_error"
            agency.write_json(evidence / "local-verification.json", {"candidate": agency.identity(target), "rows": old})
            def invoke(packet, label):
                self.assertTrue(packet["refinement_only"])
                return {"evidence_sha256": "wrong" if mode == "binding" else "digest",
                        "criteria": [{"id": "R1", "status": "blocked"}], "findings": [],
                        "local_requests": [request("R1", 1 if mode == "repeat" else 2)],
                        "probe_adjudications": ([{"id": "R1", "source": "product.py",
                            "excerpt": "def check(): return 2",
                            "classification": "ambiguous" if mode == "adjudicate_ambiguous" else "probe_error",
                            "rationale": "The generated probe uses an incorrect fixture field."}]
                            if mode.startswith("adjudicate") else [])}
            def observe(a, cfg, state, root, cycle, base, target, task, requests, allowed, stop, **kw):
                self.assertEqual(kw["start_index"], 50)
                self.assertTrue(requests[0]["fresh_execution"])
                row = dict(old[0], request=requests[0], passed=mode != "mismatch",
                           status="assertion_mismatch" if mode == "mismatch" else "passed")
                agency.write_json(evidence / kw["summary_name"], {"rows": [row]})
                return {}, [row]
            with patch.object(local, "observe", side_effect=observe):
                result = routed.refine_local_observations(
                    agency, cfg, {}, cycle, cycle, {}, target, {"id": "T"}, required, old,
                    {"R1": "missing direct assertion"}, {"evidence_sha256": "digest"}, invoke, None,
                    0 if mode == "budget" else 1, "hypothesis")
            ref, rows, receipt, _ = result
            self.assertEqual(rows[1], old[1])
            self.assertTrue(rows[0]["request"]["fresh_execution"])
            document = agency.load_json(receipt)
            if mode == "adjudicate":
                self.assertEqual(document["probe_adjudications"][0]["id"], "R1")
                self.assertEqual(document["probe_adjudications"][0]["source"], "product.py")
                self.assertTrue(document["probe_adjudications"][0]["rationale"])
            else:
                self.assertEqual(document["probe_adjudications"], [])
            for key in ("before", "after", "fresh"):
                self.assertEqual(agency.sha_file(Path(document[key]["path"])), document[key]["sha256"])
            self.assertEqual(agency.sha_file(Path(ref["path"])), ref["sha256"])

    def test_refinement_preserves_other_rows_and_binds_fresh_execution(self):
        self.exercise("ok")
        self.exercise("adjudicate")

    def test_refinement_rejects_stale_repeated_unbudgeted_and_measured_mismatch(self):
        for mode in ("binding", "repeat", "budget", "mismatch", "adjudicate_ambiguous"):
            with self.subTest(mode=mode), self.assertRaises(agency.Rejected) as error:
                self.exercise(mode)
            if mode == "mismatch":
                self.assertEqual(error.exception.kind, "behavioral")


if __name__ == "__main__":
    unittest.main()

