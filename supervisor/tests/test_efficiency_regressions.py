import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "supervisor"), str(ROOT / "tools")]
import adoption
import agency
import github_issues
import governance
import project_runner
import retention
import routed
import unittest_observation as observation


class RegressionTests(unittest.TestCase):
    def test_shared_validation_modules_bind_trusted_runner_identity(self):
        baseline = project_runner.check_configuration({})
        original = project_runner.sha
        for module in ("inventory.py", "governance.py"):
            with self.subTest(module=module):
                with patch.object(project_runner, "sha",
                                  side_effect=lambda path: "changed" if path.name == module else original(path)):
                    self.assertNotEqual(project_runner.check_configuration({}), baseline)

    def test_real_behavior_error_and_setup_import_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "test_sample.py"
            path.write_text("import unittest\nclass T(unittest.TestCase):\n"
                            " def test_ok(self): pass\n def test_missing(self): self.missing()\n")
            def run():
                return subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-v"],
                                      cwd=root, capture_output=True, text=True)
            result = run()
            observed = observation.parse(result.stderr, result.returncode)
            self.assertEqual(len(observed["failed"]), 1)
            self.assertTrue(observation.permits(observed, observed))
            self.assertFalse(observation.permits(observed, observed, complete=True))
            path.write_text("import unittest\nclass T(unittest.TestCase):\n"
                            " def setUp(self): self.missing()\n def test_missing(self): pass\n")
            result = run()
            with self.assertRaises(ValueError):
                observation.parse(result.stderr, result.returncode)
            path.write_text("import missing_supervisor_test_module\n")
            result = run()
            with self.assertRaises(ValueError):
                observation.parse(result.stderr, result.returncode)

    def test_reobservation_preserves_known_failures_and_rejects_new_ones(self):
        import baseline_observation
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            source = root / "source"
            source.mkdir()
            (source / "test_sample.py").write_text(
                "import unittest, product\nclass T(unittest.TestCase):\n"
                " def test_ok(self): self.assertTrue(product.ok)\n"
                " def test_missing(self): product.missing()\n")
            product = source / "product.py"
            product.write_text("ok = True\n")
            cfg = {"test_commands": [[sys.executable, "-B", "-m", "unittest", "discover", "-v"]]}
            def base():
                return {"id": agency.sha_file(product), "files": {
                    "test_sample.py": agency.sha_file(source / "test_sample.py")}}
            def checks(cfg, state, root, cycle, *args, **kwargs):
                result = subprocess.run(cfg["test_commands"][0], cwd=source, capture_output=True, text=True)
                log = cycle / "evidence" / "test.log"
                log.write_text(result.stderr, encoding="utf-8")
                return [{"exit_code": result.returncode, "worker_log": str(log),
                         "worker_log_sha256": agency.sha_file(log)}], {}
            fake = SimpleNamespace(load_json=agency.load_json, sha_file=agency.sha_file,
                identity=lambda b: b["id"], snapshot=lambda cfg: base(), create_cycle=agency.create_cycle,
                make_stage=lambda *a: None, stage_config=lambda *a: {}, run_checks=checks)
            with patch.object(routed, "gate_identity", return_value="gate"):
                baseline_observation.ensure(fake, cfg, {}, root, base(), lambda: False)
                product.write_text("ok = True\n# new checkpoint\n")
                baseline_observation.ensure(fake, cfg, {"decisions": [1]}, root, base(), lambda: False)
                prior = (root / "unittest-baseline.json").read_bytes()
                product.write_text("ok = False\n")
                with self.assertRaisesRegex(ValueError, "new failures"):
                    baseline_observation.ensure(fake, cfg, {"decisions": [1]}, root, base(), lambda: False)
                self.assertEqual((root / "unittest-baseline.json").read_bytes(), prior)

    def test_package_and_nonpackage_discovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tests = root / "tests"
            tests.mkdir()
            (tests / "__init__.py").touch()
            (tests / "helper.py").write_text("VALUE = 1")
            (tests / "test_example.py").write_text(
                "import unittest\nfrom .helper import VALUE\nclass T(unittest.TestCase):\n"
                " def test_value(self): self.assertEqual(VALUE, 1)\n")
            names = ["tests/__init__.py", "tests/helper.py", "tests/test_example.py"]
            cmd = adoption.commands_for({"files": names})["test_commands"][0]
            self.assertIn("-t", cmd)
            result = subprocess.run([sys.executable, *cmd[1:]], cwd=root, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            cmd = adoption.commands_for({"files": names[1:]})["test_commands"][0]
            self.assertNotIn("-t", cmd)

    def test_configured_framework_requires_operator_command(self):
        configured = adoption.commands_for({"files": ["pytest.ini", "tests/test_example.py"]})
        self.assertEqual(configured["test_commands"], [["python.exe", "-m", "pytest"]])
        for evidence in (
            {"files": ["test_example.py"], "excerpts": {"test_example.py": "def test_example(): pass"}},
            {"files": ["example.test.js", "vitest.config.js"]},
            {"files": ["test_example.py", "example.test.js"]},
        ):
            self.assertFalse(adoption.commands_for(evidence).get("test_commands"))

    def test_revalidation_block_is_bound_and_dependencies_unlock(self):
        task = {"id": "A", "scope": ["a.py"], "criteria": ["works"], "evidence": ["a.py"], "_agency_budget_key": "new",
                "_agency_revalidate": True}
        block = {"reason": "exhausted", "permanent": True, "budget_key": "old"}
        state = {"decisions": [{"task_id": "A", "task_signature": agency.task_signature(task),
                                "outcome": "accepted"}], "attempts": {}, "task_blocks": {"A": block}}
        self.assertEqual([t["id"] for t in agency.eligible({"ready_tasks": [task]}, state, "tree", "candidate", "project")], ["A"])
        self.assertTrue(agency.block_applies(block, dict(task, _agency_budget_key="old"), "tree"))
        dep = {"id": "B", "dependencies": ["A"]}
        self.assertEqual(routed.offered({"mode": "fixture"}, state, [dep], accepted_dependencies={"A"}), [dep])

    def test_orphan_worker_remains_indexed_until_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cycle = root / "runs" / "cycle-000001-abcd1234"
            folder = cycle / "evidence" / "worker-boundaries"
            folder.mkdir(parents=True)
            record = folder / "worker.json"
            record.write_text(json.dumps({"state": "active"}))
            self.addCleanup(agency._worker_indexes.pop, root, None)
            self.assertEqual(agency.pending_worker_records(root), [record])
            self.assertEqual(agency.pending_worker_records(root), [record])
            record.write_text(json.dumps({"state": "released"}))
            self.assertEqual(agency.pending_worker_records(root), [])
            import isolated_worker
            with patch.object(isolated_worker, "pending", side_effect=AssertionError("historical scan")):
                self.assertEqual(agency.pending_worker_records(root), [])

    def test_owned_cycle_index_tracks_late_boundaries_without_directory_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "runs").mkdir()
            self.addCleanup(agency._worker_indexes.pop, root, None)
            self.assertEqual(agency.pending_worker_records(root), [])
            with patch.object(Path, "iterdir", side_effect=AssertionError("historical directory scan")):
                cycle = root / "runs" / "cycle-000001-abcd1234"
                agency.create_cycle(cycle)
                agency.write_json(root / "state.json", {"active": {"directory": str(cycle)}})
                self.assertEqual(agency.pending_worker_records(root), [])
                folder = cycle / "evidence" / "worker-boundaries"
                folder.mkdir(parents=True)
                record = folder / "worker.json"
                record.write_text('{"state":"active"}')
                agency.write_json(root / "state.json", {"active": None})
                self.assertEqual(agency.pending_worker_records(root), [record])

    def test_monitor_checks_parallel_and_ignores_stale_response(self):
        state = {"active": {"task_id": "A", "cycle_id": "a1"},
                 "engineering_claims": {"B": {"state": "assigned", "active": {"cycle_id": "b1"}}}}
        release = threading.Event()
        seen = set()
        def check(config, tid, state):
            seen.add(tid)
            if tid == "A":
                release.wait(2)
                return False
            return False
        with patch.object(github_issues, "eligible", side_effect=check):
            with github_issues.AssignmentMonitor({}, state, interval=.02) as monitor:
                deadline = time.monotonic() + 2
                while not monitor.cancelled_for("B", "b1") and time.monotonic() < deadline:
                    time.sleep(.02)
                self.assertEqual(seen, {"A", "B"})
                self.assertTrue(monitor.cancelled_for("B", "b1"))
                self.assertFalse(monitor.cancelled.is_set())
                state["active"] = {"task_id": "A", "cycle_id": "a2"}
                release.set()
                # The old response cannot cancel the replacement generation.
                state["active"] = {}
                time.sleep(.08)
                self.assertFalse(monitor.cancelled.is_set())

    def test_incremental_journal_suffix_and_rebuild(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i in range(3):
                governance.append(root, {"id": str(i), "event": "example"})
            offset, digest, rows = governance.events_since(root, 0)
            self.assertEqual(len(rows), 3)
            governance.append(root, {"id": "3", "event": "example"})
            offset, digest, rows = governance.events_since(root, 3, digest)
            self.assertEqual((offset, len(rows)), (3, 1))
            self.assertEqual(governance.events_since(root, 4, "wrong")[0], 0)

    def test_candidate_copy_boundary_counts_and_mutation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stage = root / "stage"
            stage.mkdir()
            (stage / "a.py").write_text("hello")
            import inventory
            files = {"a.py": inventory.sha(stage / "a.py")}
            with inventory.measure() as ordinary:
                project_runner.check_files(stage, stage, files)
            with inventory.measure() as boundary:
                project_runner.check_files(stage, stage, files, check_source=False)
            self.assertEqual(ordinary["files_hashed"], 2)
            self.assertEqual(boundary["files_hashed"], 1)
            (stage / "a.py").write_text("changed")
            with self.assertRaises(ValueError):
                project_runner.verify_stage(stage, files)

    def test_stage_hashes_once_after_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            source = root / "source"
            source.mkdir()
            (source / "a.py").write_text("hello")
            cfg = {"mode": "fixture", "source_root": str(source)}
            base = agency.snapshot(cfg)
            cycle = root / "cycle"
            cycle.mkdir()
            agency.make_stage(cfg, base, cycle / "stage", cycle, lambda: False)
            metrics = json.loads((cycle / "stage-metrics.json").read_text())
            self.assertEqual(metrics["files_copied"], 1)
            self.assertEqual(metrics["files_hashed"], 1)

    def test_resource_projection_and_protected_failure_identity(self):
        from dashboard_data import resource_values
        import protected_blackbox
        values = resource_values({"staging": {"files_copied": 3},
                                  "worker_resources": {"setup_seconds": 2},
                                  "phase_seconds": {"integration": 4},
                                  "promotion_seconds": 1})
        self.assertEqual(values["staging.files_copied"], 3)
        self.assertEqual(values["role_seconds.Integration engineer"], 4)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "test_p.py").write_text(
                "import unittest\nfrom supervisor_blackbox import check\n"
                "class T(unittest.TestCase):\n"
                " def test_a(self): self.assertTrue(check(['ok']).exit_code == 0)\n"
                " def test_b(self): self.assertTrue(check(['bad']).exit_code == 0)\n")
            expected = ["test_p.py::T::test_a", "test_p.py::T::test_b"]
            from types import SimpleNamespace
            result = protected_blackbox.run_suite(root, expected,
                lambda argv, identity: SimpleNamespace(exit_code=int(argv[0] == "bad")))
            self.assertEqual(result.failed_identities, [expected[1]])
            self.assertEqual(result.identities, [expected[0]])

    def test_retention_keeps_artifacts_and_linked_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cycle = root / "runs" / "cycle-000001-abcd1234"
            scratch = cycle / "evidence" / "project-worker-test_commands-0"
            (scratch / "artifact-output").mkdir(parents=True)
            (scratch / "artifact-output" / "build").write_text("keep")
            (cycle / "stage").mkdir()
            (cycle / "result.json").write_text('{"outcome":"accepted"}')
            (cycle / "promotion.json").write_text('{"status":"committed"}')
            linked = root / "runs" / "cycle-000002-abcd1234"
            (linked / "stage").mkdir(parents=True)
            (linked / "result.json").write_text('{"outcome":"rejected"}')
            removed = retention.prune(root, {"routed_tasks": {
                "FIX": {"lineage": {"parent_cycle": linked.name}}}}, 0)
            self.assertTrue((linked / "stage").exists())
            self.assertTrue(removed)
            self.assertTrue(scratch.exists())
            self.assertFalse((cycle / "stage").exists())

    def test_retention_quota_includes_disposable_local_scratch_and_keeps_retry_chain(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            older = root / "runs" / "cycle-000001-abcd1234"
            newest = root / "runs" / "cycle-000002-abcd1234"
            retry = root / "runs" / "cycle-000003-abcd1234"
            ancestor = root / "runs" / "cycle-000004-abcd1234"
            for cycle in (older, newest, retry, ancestor):
                (cycle / "stage").mkdir(parents=True)
                (cycle / "result.json").write_text('{"outcome":"rejected"}')
            scratch = older / "evidence" / "project-worker-test_commands-0"
            scratch.mkdir(parents=True)
            (scratch / "temporary.bin").write_bytes(b"x" * 128)
            transfers = newest / "evidence" / "project-worker-test_commands-1" / "artifact-output"
            transfers.mkdir(parents=True)
            (transfers / "proof").write_bytes(b"p" * 128)
            (retry / "guest-retry.json").write_text(json.dumps({"previous_cycle": ancestor.name}))
            state = {"rejections": [{"cycle_id": retry.name, "classification": "infrastructure",
                                     "reason": "Isolated check infrastructure failed; inspect check evidence",
                                     "staged_candidate_sha256": "recorded"}]}
            retention.prune(root, state, keep=4, max_bytes=32)
            self.assertFalse(scratch.exists())
            self.assertTrue((newest / "stage").exists())
            self.assertTrue((transfers / "proof").exists())
            self.assertTrue((retry / "stage").exists())
            self.assertTrue((ancestor / "stage").exists())


if __name__ == "__main__":
    unittest.main()
