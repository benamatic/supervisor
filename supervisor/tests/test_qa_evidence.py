import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import codex_access


class EvidenceTests(unittest.TestCase):
    def test_shared_origin_checks_each_reference_and_revalidates_on_next_call(self):
        with tempfile.TemporaryDirectory() as temp:
            runs = Path(temp).resolve() / "runs"
            first = runs / "cycle-000001-12345678" / "evidence"
            second = runs / "cycle-000002-12345678" / "evidence"
            first.mkdir(parents=True)
            second.mkdir(parents=True)
            prior = first / "test_commands.json"
            current = second / prior.name
            rows = []
            for index in range(2):
                log = first / f"test_commands-{index}.stdout.log"
                log.write_text(str(index))
                rows.append({"check_index": index, "stdout": str(log),
                             "stdout_sha256": hashlib.sha256(log.read_bytes()).hexdigest()})
            prior.write_text(json.dumps({"results": rows}))
            ref = {"path": str(prior), "sha256": hashlib.sha256(prior.read_bytes()).hexdigest()}
            results = [dict(row, reused_from=dict(ref)) for row in rows]
            current.write_text(json.dumps({"results": results}))
            self.assertEqual(len(codex_access.project_check_evidence(current, second.parent)), 2)
            for invalid in (None, "wrong"):
                results[1]["reused_from"]["sha256"] = invalid
                current.write_text(json.dumps({"results": results}))
                with self.assertRaises(ValueError):
                    codex_access.project_check_evidence(current, second.parent)
            results[1]["reused_from"] = ref
            current.write_text(json.dumps({"results": results}))
            Path(rows[1]["stdout"]).write_text("tampered")
            with self.assertRaisesRegex(ValueError, "Project QA evidence changed"):
                codex_access.project_check_evidence(current, second.parent)

    def test_batch_sparse_and_ordinary_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            cycle = Path(temp).resolve() / "runs/cycle-000001-12345678"
            evidence = cycle / "evidence"
            evidence.mkdir(parents=True)

            def digest(path):
                return hashlib.sha256(path.read_bytes()).hexdigest()

            def make(group, indices, batch):
                commands = {f"{group}-{i}": ["python.exe", str(i)] for i in indices}
                plan = evidence / "project-qa-plan.json"
                plan.write_text(json.dumps({"commands": commands}))
                results = []
                for i in indices:
                    stem = f"{group}-{i}"
                    host = f"{group}-batch-{i // 16 * 16}" if batch else stem
                    argv = ["runner", "--stems", ",".join(f"{group}-{j}" for j in indices)] if batch else ["runner", "--stem", stem]
                    row = {"check_index": i, "host_stem": host, "argv": argv, "project_command": commands[stem]}
                    for key, name in (("stdout", host + ".stdout.log"), ("stderr", host + ".stderr.log"),
                                      ("worker_log", stem + ".worker.log")):
                        path = evidence / name
                        path.write_text(name)
                        row[key] = str(path)
                        row[key + "_sha256"] = digest(path)
                    record = evidence / (stem + ".worker.json")
                    record.write_text(json.dumps({"command": commands[stem], "task_id": "T",
                        "candidate": {"source_id": "S", "tree_id": "S"}, "plan_sha256": digest(plan),
                        "log": row["worker_log"], "log_sha256": row["worker_log_sha256"]}))
                    row.update(worker_record=str(record), worker_record_sha256=digest(record))
                    results.append(row)
                summary = evidence / (group + ".json")
                summary.write_text(json.dumps({"task_id": "T", "source_id": "S", "tree_id": "S", "results": results}))
                return summary

            summary = make("protected_commands", [0, 1], True)
            files = codex_access.project_check_evidence(summary, cycle)
            self.assertEqual(len(files), 6)
            data = json.loads(summary.read_text())
            data["results"][0]["stdout"] = data["results"][0]["stderr"]
            summary.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                codex_access.project_check_evidence(summary, cycle)
            summary = make("protected_commands", [3], False)
            codex_access.project_check_evidence(summary, cycle)
            summary = make("test_commands", [0], False)
            codex_access.project_check_evidence(summary, cycle)
            data = json.loads(summary.read_text())
            Path(data["results"][0]["stdout"]).write_text("changed")
            with self.assertRaises(ValueError):
                codex_access.project_check_evidence(summary, cycle)
