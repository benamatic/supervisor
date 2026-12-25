import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_artifacts
import isolated_worker


class ArtifactTests(unittest.TestCase):
    def test_environment_has_only_owned_artifact_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            scratch = root / "scratch"
            scratch.mkdir()
            output = scratch / "artifact-output"
            output.mkdir()
            env = isolated_worker.clean_environment({"AGENCY_ARTIFACT_OUTPUT": str(output)}, scratch)
            self.assertEqual(Path(env["AGENCY_ARTIFACT_OUTPUT"]), output.resolve())
            with self.assertRaises(ValueError):
                isolated_worker.clean_environment({"AGENCY_ARTIFACT_OUTPUT": str(root)}, scratch)

    def test_transfer_and_tamper(self):
        with tempfile.TemporaryDirectory() as temp:
            evidence = Path(temp)
            producer = "validation_commands-0"
            consumer = "test_commands-0"
            rows = [{"producer": producer, "consumers": [consumer], "files": ["nested/result.bin"]}]
            plan = {"candidate": {"source_id": "source"}, "task_id": "task"}
            output = evidence / ("project-worker-" + producer) / "artifact-output"
            output.mkdir(parents=True)
            (output / "nested").mkdir()
            payload = output / "nested/result.bin"
            payload.write_bytes(b"build output")
            hashes = check_artifacts.inventory(output, rows[0]["files"])
            record = {"exit_code": 0, "worker_released": True, "candidate": plan["candidate"],
                      "task_id": plan["task_id"], "plan_sha256": "plan", "artifacts": hashes}
            (evidence / (producer + ".worker.json")).write_text(json.dumps(record))
            scratch = evidence / "consumer"
            scratch.mkdir()
            inputs, outputs, transfers = check_artifacts.prepare_inputs(evidence, scratch, consumer, plan, "plan", rows)
            self.assertEqual((inputs / producer / "nested/result.bin").read_bytes(), b"build output")
            self.assertEqual(check_artifacts.finish(inputs, outputs, transfers, rows, consumer), {})
            (inputs / producer / "nested/result.bin").write_bytes(b"tampered")
            with self.assertRaises(ValueError):
                check_artifacts.finish(inputs, outputs, transfers, rows, consumer)
            for i, changed_plan in enumerate(("stale", "plan")):
                scratch = evidence / f"consumer-{i}"
                scratch.mkdir()
                if i:
                    payload.write_bytes(b"tampered")
                with self.assertRaises(ValueError):
                    check_artifacts.prepare_inputs(evidence, scratch, consumer, plan, changed_plan, rows)
            (output / "extra").write_text("undeclared")
            with self.assertRaises(ValueError):
                check_artifacts.inventory(output, rows[0]["files"])


if __name__ == "__main__":
    unittest.main()
