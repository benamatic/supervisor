"""Routed project integration with a local, controlled worker boundary."""
import contextlib
import copy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency
import codex_access
import change_qa
import isolated_worker
import project_runner
import qa_oversight
from fixture import create_fixture


class ProjectIntelligenceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="intelligent project ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.config = create_fixture(self.root / "project")
        self.project = self.config.parent
        self.source = self.project / "source"
        (self.source / "calc.py").unlink()
        (self.source / "test_calc.py").unlink()
        for name, text in {
            "audio.py": "print('ok') # v0\n",
            "display.py": "print('ok') # v0\n",
            "shared.py": "print('ok') # v0\n",
            "cancel.py": "print('completed', end='')\n",
            "control.py": "print('completed', end='')\n",
        }.items():
            (self.source / name).write_text(text, encoding="utf-8")
        suite = self.root / "suite"
        suite.mkdir()
        checks = []
        for rid in ("audio", "display", "shared"):
            name = rid + "_test.py"
            (suite / name).write_text(
                "import unittest\nfrom supervisor_blackbox import check\n"
                "class Test(unittest.TestCase):\n"
                "    def test_behavior(self):\n"
                f"        self.assertEqual(check([{sys.executable!r}, '-B', '{rid}.py']).output.strip(), 'ok')\n",
                encoding="utf-8")
            checks.append({"argv": [sys.executable, "{suite}"], "minimum": 1,
                           "requirement_ids": [rid], "expected_tests": [name + "::Test::test_behavior"]})
        tasks = [
            {"id": "T-INIT", "scope": ["audio.py", "cancel.py"], "requirement_ids": ["audio", "display"],
             "criteria": ["Audio works", "Display works"]},
            {"id": "T-AUDIO", "scope": ["audio.py"], "requirement_ids": ["audio"], "criteria": ["Audio works"]},
            {"id": "T-SHARED", "scope": ["shared.py"], "requirement_ids": ["shared"], "criteria": ["Shared works"]},
        ]
        for task in tasks:
            task.update(summary="Implement " + task["id"], evidence=["audio.py"])
        (self.project / "tasks.json").write_text(json.dumps(tasks), encoding="utf-8")
        cfg = json.loads(self.config.read_text())
        cfg.update(mode="project", workflow="routed", objective="Controlled behavior verification",
            validation_commands=[[sys.executable, "-B", "-c", "pass"]],
            test_commands=[[sys.executable, "-B", "-c", "pass"]],
            protected_suite={"root": str(suite), "manifest": str(suite / "manifest.json"),
                             "sha256": "fixture", "checks": checks},
            execution_worker={"root": str(Path(sys.executable).parent), "manifest_sha256": "fixture"},
            independent_qa={"mode": "asynchronous", "sprints": 10000},
            change_qa={"mode": "targeted", "requirements": {
                "audio": {"paths": ["audio.py", "cancel.py", "control.py"], "depends_on": ["shared"], "complete": True},
                "display": {"paths": ["display.py"], "depends_on": ["shared"], "complete": True},
                "shared": {"paths": ["shared.py"], "complete": True}},
                "probe_commands": {"cancel": {"requirement_id": "audio",
                    "argv": [sys.executable, "-B", "cancel.py"],
                    "negative_control_argv": [sys.executable, "-B", "control.py"],
                    "assertion": {"field": "output", "operator": "equal", "expected": "cancelled"}}}})
        self.config.write_text(json.dumps(cfg), encoding="utf-8")
        self.control = self.root / "control.json"
        self.edits = {"T-INIT": {"file": "audio.py", "old": "v0", "new": "v1"},
                      "T-AUDIO": {"file": "audio.py", "old": "v1", "new": "v2"},
                      "T-SHARED": {"file": "shared.py", "old": "v0", "new": "v1"}}
        self.control.write_text(json.dumps({"fixture_edits": self.edits}))
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.dict(os.environ, {"FAKE_CODEX_CONTROL": str(self.control)}))
        self.stack.enter_context(patch.object(project_runner, "validate"))
        self.stack.enter_context(patch.object(codex_access, "command", side_effect=lambda cfg, stage, **kw:
            cfg["codex"] + ["exec", "--json", "--sandbox", "workspace-write" if kw.get("writable") else "read-only"]))
        self.stack.enter_context(patch.object(project_runner, "runtime", return_value=Path(sys.executable).parent))
        self.stack.enter_context(patch.object(project_runner, "verify_inventory", side_effect=lambda r, *a: Path(r)))
        self.stack.enter_context(patch.object(isolated_worker, "run", side_effect=self.local_worker))
        self.stack.enter_context(patch.object(agency, "command", side_effect=self.host_command))

    @staticmethod
    def local_worker(argv, *, cwd, scratch, readonly, env, log, timeout, **kwargs):
        result = subprocess.run(argv, cwd=cwd, env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=timeout)
        log.write_bytes(result.stdout)
        return result.returncode

    def host_command(self, cfg, argv, stage, directory, name, env, stop, **kwargs):
        if "--stem" not in argv and "--stems" not in argv and "--observation" not in argv:
            raise AssertionError("Unexpected host command")
        flag = next(f for f in ("--observation", "--stems", "--stem") if f in argv)
        stems = argv[argv.index(flag) + 1].split(",")
        with patch.dict(os.environ, env):
            for stem in stems:
                project_runner.run(cfg, stem, 60, observation=flag == "--observation")
        out, err = directory / (name + ".stdout.log"), directory / (name + ".stderr.log")
        out.write_text("", encoding="utf-8")
        err.write_text("", encoding="utf-8")
        return {"argv": argv, "exit_code": 0, "stdout": str(out), "stderr": str(err),
                "stdout_sha256": agency.sha_file(out), "stderr_sha256": agency.sha_file(err), "seconds": 0}

    def run_cycles(self, count):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = agency.main(["--config", str(self.config), "run", "--cycles", str(count)])
        self.assertEqual(code, 0, output.getvalue())
        return json.loads((self.project / "state/state.json").read_text()), output.getvalue()

    def test_independent_local_observation_binds_candidate_and_assertion(self):
        import local_observation
        import shutil
        cfg = agency.config_from(self.config)
        state_root = Path(cfg["state_dir"])
        cycle = state_root / "runs" / "cycle-test"
        (cycle / "evidence").mkdir(parents=True)
        shutil.copytree(self.source, cycle / "stage")
        target = agency.snapshot(cfg)
        request = {"requirement_id": "audio", "argv": [sys.executable, "-B", "audio.py"],
                   "cwd": ".", "exit_code": 0, "operator": "equal", "expected": "ok",
                   "rationale": "Observe the actual candidate application output."}
        ref, rows = local_observation.observe(agency, cfg, {}, state_root, cycle, target, target,
                                              {"id": "T-LOCAL"}, [request], {"audio"}, lambda: False)
        self.assertTrue(rows[0]["passed"])
        self.assertIn("audio", local_observation.verify(agency, ref, cycle, agency.identity(target), {"audio"}))
        with self.assertRaises(ValueError):
            local_observation.validate_entrypoint(dict(request, argv=[sys.executable, "-c", "print('ok')"]), target["files"])

    def test_routed_admission_reuse_shared_and_release(self):
        # This scenario measures audio before the shared change. The scheduler
        # otherwise prefers new engineering over an unverified shared criterion.
        tasks = Path(json.loads(self.config.read_text())["tasks_file"])
        plan = json.loads(tasks.read_text())
        next(task for task in plan if task["id"] == "T-INIT")["priority"] = 2
        next(task for task in plan if task["id"] == "T-AUDIO")["priority"] = 1
        tasks.write_text(json.dumps(plan))
        state, output = self.run_cycles(2)
        self.assertEqual([d["task_id"] for d in state["decisions"]], ["T-INIT", "T-AUDIO"], output)
        reports = [json.loads(Path(d["validation"]["change_qa"]["path"]).read_text()) for d in state["decisions"]]
        self.assertEqual([c["status"] for c in reports[0]["checks"]], ["executed", "executed"])
        self.assertEqual([c["status"] for c in reports[1]["checks"]], ["executed", "carried_forward"])
        display = project_runner.selected_checks(agency.config_from(self.config), ["display"])[0]
        proof = reports[1]["proofs"][change_qa.gov.digest(display)]
        self.assertEqual(proof["candidate"], state["decisions"][0]["checkpoint"])
        self.assertTrue(change_qa.valid_origin(agency, self.project / "state", proof, display,
                                              agency.config_from(self.config)))
        self.assertEqual((sum(c["status"] == "executed" for c in reports[0]["checks"]),
                          sum(c["status"] == "executed" for c in reports[1]["checks"])), (2, 1))
        state, output = self.run_cycles(4)
        self.assertIn("T-SHARED", [d["task_id"] for d in state["decisions"]], output)
        final = state["decisions"][-1]["validation"]["change_qa"]
        report = json.loads(Path(final["path"]).read_text())
        self.assertTrue(all(c["status"] == "executed" for c in report["checks"]))
        before = (self.project / "state/state.json").read_bytes()
        release_output = io.StringIO()
        with contextlib.redirect_stdout(release_output), contextlib.redirect_stderr(release_output):
            code = agency.main(["--config", str(self.config), "release-check"])
        self.assertEqual(code, 0, release_output.getvalue())
        self.assertEqual(before, (self.project / "state/state.json").read_bytes())

    def test_resource_wait_retains_and_rebases_engineering(self):
        import routed
        cfg = json.loads(self.config.read_text())
        tasks = Path(cfg["tasks_file"])
        tasks.write_text(json.dumps(json.loads(tasks.read_text())[:1]))
        original = routed.pending_prerequisites
        ready = False
        def pending(config, task, ids=None):
            if not ready and task.get("id") == "T-INIT":
                return {"audio": "provider offline"}
            return original(config, task, ids)
        with patch.object(routed, "pending_prerequisites", side_effect=pending), \
             patch.object(routed, "resource_prerequisites", return_value={"audio"}):
            state, output = self.run_cycles(1)
            self.assertEqual(state["rejections"][-1]["classification"], "staged", output)
            self.assertIn("v0", (self.source / "audio.py").read_text())
            ready = True
            state, output = self.run_cycles(1)
            self.assertEqual(state["decisions"][-1]["task_id"], "T-INIT", output)
            self.assertIn("v1", (self.source / "audio.py").read_text())
            cycle = self.project / "state/runs" / state["decisions"][-1]["cycle_id"]
            self.assertTrue((cycle / "staged-reuse.json").is_file())

    def test_parallel_dispatch_preserves_staged_engineering(self):
        import routed
        cfg = json.loads(self.config.read_text())
        tasks = Path(cfg["tasks_file"])
        plan = json.loads(tasks.read_text())
        tasks.write_text(json.dumps([plan[0], plan[2]]))
        cfg["max_concurrent_engineers"] = 2
        self.config.write_text(json.dumps(cfg))
        original = routed.pending_prerequisites
        ready = False
        def pending(config, task, ids=None):
            if not ready and task.get("id") == "T-INIT":
                return {"audio": "provider offline"}
            return original(config, task, ids)
        with patch.object(routed, "pending_prerequisites", side_effect=pending), \
             patch.object(routed, "resource_prerequisites", return_value={"audio"}):
            state, output = self.run_cycles(1)
            self.assertEqual(state["rejections"][-1]["classification"], "staged", output)
            self.assertIn("v0", (self.source / "audio.py").read_text())
            ready = True
            state, output = self.run_cycles(2)
            self.assertEqual([row["task_id"] for row in state["decisions"]], ["T-INIT", "T-SHARED"], output)
            self.assertIn("v1", (self.source / "audio.py").read_text())
            cycle = self.project / "state/runs" / state["decisions"][0]["cycle_id"]
            self.assertTrue((cycle / "staged-reuse.json").is_file())
            self.assertFalse(list((self.project / "state/runs").rglob("proposal.json")))

    def test_missing_mandatory_worker_blocks_admission(self):
        original = agency.run_checks
        def omit(*args, **kwargs):
            rows, env = original(*args, **kwargs)
            if args[9] == "protected_commands":
                rows.pop()
                path = args[3] / "evidence/protected_commands.json"
                data = agency.load_json(path)
                data["results"] = rows
                agency.write_json(path, data)
            return rows, env
        with patch.object(agency, "run_checks", side_effect=omit):
            state, output = self.run_cycles(1)
        self.assertFalse(state["decisions"], output)
        self.assertTrue(state["rejections"], output)

    def test_failed_mandatory_worker_blocks_admission(self):
        self.edits["T-INIT"] = {"file": "audio.py", "old": "ok", "new": "bad"}
        self.control.write_text(json.dumps({"fixture_edits": self.edits}))
        state, output = self.run_cycles(1)
        self.assertFalse(state["decisions"], output)
        self.assertTrue(state["rejections"], output)

    def test_historical_proof_after_check_revision(self):
        import governance as gov
        import qa_coverage
        import routed
        state, output = self.run_cycles(2)
        self.assertEqual(len(state["decisions"]), 2, output)
        cfg = json.loads(self.config.read_text())
        cfg["protected_suite"]["checks"][1]["pattern"] = None
        self.config.write_text(json.dumps(cfg))
        state, output = self.run_cycles(4)
        self.assertTrue(all(d["outcome"] == "accepted" for d in state["decisions"]), output)
        self.assertGreater(len(state["decisions"]), 2, output)
        cfg = agency.config_from(self.config)
        root = self.project / "state"
        current = agency.snapshot(cfg)
        ledger = agency.load_json(root / "requirements.json")
        coverage = qa_coverage.build(agency, cfg, root, state, ledger, agency.identity(current), routed.gate_identity(cfg))
        context = qa_oversight._context(state["independent_qa"], ledger, current, ["final"], state, cfg)
        context["coverage"] = coverage
        cycle = root / "runs/cycle-900001-12345678"
        agency.create_cycle(cycle)
        (cycle / "evidence").mkdir()
        agency.make_stage(cfg, current, cycle / "stage", cycle, lambda: False)
        active = {"cycle_id": cycle.name, "task_id": "AUDIT", "run_id": "fixture", "reasons": ["final"]}
        def review(config, state, directory, cycle_dir, phase, envelope, stage, stop, **kwargs):
            ids = envelope["prior"]["criterion_ids"]
            criteria = [{"id": rid, "status": "pass", "rationale": "The approved assertion observed the required behavior.",
                         "assertions": sorted({p["assertion"] for p in coverage["requirements"][rid]["proofs"].values()}),
                         "evidence": sorted(coverage["requirements"][rid]["proofs"])} for rid in ids]
            return {"status": "pass", "context_sha256": envelope["prior"]["context_sha256"],
                    "criteria": criteria, "findings": [], "probes": [], "expansions": []}
        with patch.object(agency, "invoke", side_effect=review):
            qa_oversight._worker(agency, cfg, root, cycle, active, current, context, lambda: False, ledger["active"])
        result = agency.load_json(cycle / "evidence/oversight-result.json")
        self.assertEqual(result["status"], "completed", result)
        self.assertTrue(any(a["observed_checks"]["change_qa"]["historical_proofs"]
                            for a in context["engineering_attempts"]))
        # Some historical reports can share a gate identifier with the reviewer
        # while their check definition is no longer available.
        old_ref = context["engineering_attempts"][0]["validation"]["change_qa"]
        old_report = agency.load_json(Path(old_ref["path"]))
        old_gate = old_report["gate"]
        self.assertNotEqual(old_gate, routed.gate_identity(cfg))
        self.assertTrue(set(old_report["proofs"]) - {gov.digest(c) for c in cfg["protected_suite"]["checks"]})
        with patch.object(routed, "gate_identity", return_value=old_gate), \
             patch.object(agency, "invoke", side_effect=review):
            qa_oversight._worker(agency, cfg, root, cycle, active, current, copy.deepcopy(context),
                                 lambda: False, ledger["active"])
        result = agency.load_json(cycle / "evidence/oversight-result.json")
        self.assertEqual(result["status"], "completed", result)
        # Damage the current report and update only its context reference to exercise origin validation.
        attempt = context["engineering_attempts"][-1]
        ref = attempt["validation"]["change_qa"]
        path = Path(ref["path"])
        original = path.read_bytes()
        try:
            report = agency.load_json(path)
            proof = next(iter(report["proofs"].values()))
            proof["worker_sha256"] = "invalid"
            agency.write_json(path, report)
            ref["sha256"] = agency.sha_file(path)
            qa_oversight._worker(agency, cfg, root, cycle, active, current, context, lambda: False, ledger["active"])
            result = agency.load_json(cycle / "evidence/oversight-result.json")
            self.assertEqual(result["status"], "failed", result)
            self.assertIn("Retained QA proof changed", result["error"])
            with self.assertRaises(ValueError):
                qa_coverage.build(agency, cfg, root, state, ledger, agency.identity(current), routed.gate_identity(cfg))
        finally:
            path.write_bytes(original)

    def test_diagnostic_repair_replays_original_assertion(self):
        self.exercise_diagnostic_repair()

    def test_baseline_observation_requires_diagnostic_replay(self):
        import baseline_observation
        cfg = json.loads(self.config.read_text())
        cfg["observe_unittest_baseline"] = True
        self.config.write_text(json.dumps(cfg))
        def ensure(a, config, state, root, base, stop):
            root.mkdir(parents=True, exist_ok=True)
            path = root / "unittest-baseline.json"
            if not path.exists():
                agency.write_json(path, {"observations": []})
        with patch.object(baseline_observation, "ensure", side_effect=ensure), \
             patch.object(baseline_observation, "evaluate", return_value=[]):
            self.exercise_diagnostic_repair(baseline=True)

    def exercise_diagnostic_repair(self, baseline=False):
        state, output = self.run_cycles(2)
        self.assertEqual(len(state["decisions"]), 2, output)
        cfg = agency.config_from(self.config)
        root = self.project / "state"
        current = agency.snapshot(cfg)
        ledger = agency.load_json(root / "requirements.json")
        context = qa_oversight._context(state["independent_qa"], ledger, current, ["manual"], state, cfg)
        catalog = context["diagnostic_catalog"]
        self.assertIn("cancel", catalog["commands"])
        self.assertEqual(catalog["max_probes"], 2)
        approved = project_runner.selected_checks(cfg, ledger["active"])
        self.assertEqual(change_qa.expansion_checks(cfg, ledger["active"], approved, ["display"]), {1, 2})
        proposals = [{"requirement_id": "audio", "command_id": "cancel", "field": "output",
                      "operator": "equal", "expected": "cancelled", "reason": "Observe cancellation result"}]
        compiled = change_qa.probe_rules(cfg, proposals, {"audio", "display"})
        cycle = root / "runs/cycle-900000-12345678"
        agency.create_cycle(cycle)
        (cycle / "evidence").mkdir()
        agency.make_stage(cfg, current, cycle / "stage", cycle, lambda: False)
        stage_cfg = agency.stage_config(cfg, cycle / "stage", current)
        active = {"cycle_id": cycle.name, "task_id": "AUDIT", "run_id": "fixture", "reasons": ["manual"]}
        context["available_requirements"] = sorted(ledger["active"])
        context["definitions"] = {"audio": ledger["active"]["audio"]}
        context["engineering_attempts"] = []
        initial_context = copy.deepcopy(context)
        calls = []
        def review(config, state, directory, cycle_dir, phase, envelope, stage, stop, **kwargs):
            calls.append(envelope["prior"].get("inspect_diagnostics", False))
            if len(calls) == 1:
                return {"status": "concerns", "context_sha256": envelope["prior"]["context_sha256"],
                        "findings": [], "expansions": [{"id": "display", "reason": "Shared state integration"}],
                        "probes": proposals}
            observed = agency.load_json(Path(envelope["prior"]["citation_index"]))["diagnostics"]["results"]
            self.assertEqual([r["index"] for r in observed], [1, 2, 3])
            return {"status": "blocked", "context_sha256": envelope["prior"]["context_sha256"],
                    "findings": [], "expansions": [], "probes": []}
        with patch.object(agency, "invoke", side_effect=review):
            qa_oversight._worker(agency, cfg, root, cycle, active, current, context, lambda: False, ledger["active"])
        audit = agency.load_json(cycle / "evidence/oversight-result.json")
        self.assertEqual(audit["status"], "completed", audit)
        self.assertEqual(calls, [False, True])
        self.assertEqual(audit["reproduced"]["protected_commands"][0]["requirements"], ["audio"])
        self.assertEqual(audit["reproduced"]["protected_commands"][0]["identities"], [compiled[0]["identity"]])
        for number, failure in enumerate(("negative_control", "infrastructure"), 1):
            other = root / f"runs/cycle-90000{number}-12345678"
            agency.create_cycle(other)
            (other / "evidence").mkdir()
            agency.make_stage(cfg, current, other / "stage", other, lambda: False)
            calls.clear()
            def faulty(argv, **kwargs):
                if argv[-1] == "cancel.py" and failure == "infrastructure":
                    raise OSError("Controlled worker failure")
                if argv[-1] in ("cancel.py", "control.py") and failure == "negative_control":
                    kwargs["log"].write_text("cancelled", encoding="utf-8")
                    return 0
                return self.local_worker(argv, **kwargs)
            with patch.object(agency, "invoke", side_effect=review), \
                 patch.object(isolated_worker, "run", side_effect=faulty):
                qa_oversight._worker(agency, cfg, root, other, active, current, copy.deepcopy(initial_context),
                                     lambda: False, ledger["active"])
            result = agency.load_json(other / "evidence/oversight-result.json")
            self.assertEqual(result["status"], "completed", result)
            self.assertFalse(result["reproduced"], failure)
            if failure == "infrastructure":
                report = agency.load_json(other / "evidence/protected_commands.json")
                failed = next(row for row in report["results"] if row["check_index"] == 3)
                self.assertTrue(failed["collection_error"])
                call = failed["candidate_calls"][0]
                self.assertEqual(call["status"], "inconclusive")
                self.assertIn("Controlled worker failure", call["error"])
                self.assertNotIn("log", call)
        summary = cycle / "evidence/protected_commands.json"
        binding = change_qa.replay_binding(agency, cfg, root, summary, agency.sha_file(summary), 0,
                                           agency.identity(current))
        with self.assertRaises(ValueError):
            change_qa.verify_replay(agency, cfg, root, dict(binding, compiled_sha256="changed"))
        finding = qa_oversight.finding_record({"files": ["cancel.py"], "requirement_ids": ["audio"],
            "severity": "high", "summary": "Cancellation returns completed", "evidence": "Trusted probe failed",
            "reproduction": binding["identity"], "remediation": "Return cancellation", "acceptance": "Probe passes"},
            agency.identity(current), current["files"], ledger["active"])
        q = state["independent_qa"]
        qa_oversight.admit_finding(agency, cfg, root, state, q, finding, current,
            {"protected_commands": [{"identities": [binding["identity"]], "requirements": ["audio"],
                "path": str(summary), "sha256": agency.sha_file(summary), "diagnostic": {"index": 0}}]},
            cycle, ledger["active"])
        tid = finding["assignment"]
        q["findings"][finding["id"]] = finding
        self.assertEqual(state["routed_tasks"][tid]["origin"]["diagnostic_replay"], binding)
        agency.write_json(root / "state.json", state)
        self.edits[tid] = {"file": "cancel.py", "old": "completed", "new": "completed"}
        self.control.write_text(json.dumps({"fixture_edits": self.edits}))
        state, output = self.run_cycles(1)
        self.assertNotIn(tid, [d["task_id"] for d in state["decisions"]], output)
        self.assertNotEqual(state["independent_qa"]["findings"][finding["id"]]["status"], "resolved")
        self.edits[tid]["new"] = "cancelled"
        self.control.write_text(json.dumps({"fixture_edits": self.edits}))
        if baseline:
            import baseline_observation
            original = agency.run_checks
            state_path = root / "state.json"
            before_faults = state_path.read_bytes()
            for fault in ("missing", "invalid", "collection"):
                exercised = []
                def damage_replay(*args, **kwargs):
                    rows, env = original(*args, **kwargs)
                    if fault == "collection" and args[9] == "validation_commands":
                        exercised.append(fault)
                        rows = copy.deepcopy(rows)
                        rows[0]["collection_error"] = True
                    if args[9] == "protected_commands" and kwargs.get("replay_probes"):
                        if fault != "collection":
                            exercised.append(fault)
                        rows = copy.deepcopy(rows)
                        replay_row = max(rows, key=lambda r: r["check_index"])
                        if fault == "missing":
                            rows.remove(replay_row)
                        elif fault == "invalid":
                            # A successful but unrelated worker cannot satisfy replay.
                            replay_row["worker_record"] = rows[0]["worker_record"]
                            replay_row["worker_record_sha256"] = rows[0]["worker_record_sha256"]
                    return rows, env
                with patch.object(agency, "run_checks", side_effect=damage_replay):
                    state, output = self.run_cycles(1)
                self.assertTrue(exercised, output)
                self.assertNotIn(tid, [d["task_id"] for d in state["decisions"]], output)
                self.assertNotEqual(state["independent_qa"]["findings"][finding["id"]]["status"], "resolved")
                # Exercise each fault with the same retry budget and candidate.
                state_path.write_bytes(before_faults)
            def known_failure(*args, **kwargs):
                rows, env = original(*args, **kwargs)
                if args[9] == "test_commands":
                    rows = copy.deepcopy(rows)
                    rows[0]["exit_code"] = 1
                return rows, env
            def accept_known_failure(a, cfg, root, base, target, results, **kwargs):
                self.assertEqual(results[0]["exit_code"], 1)
                return [{"failed": ["known unittest failure"], "log": results[0]["worker_log"],
                         "sha256": results[0]["worker_log_sha256"]}]
            with patch.object(agency, "run_checks", side_effect=known_failure), \
                 patch.object(baseline_observation, "evaluate", side_effect=accept_known_failure):
                state, output = self.run_cycles(1)
        else:
            state, output = self.run_cycles(1)
        details = [(str(p), [(r.get("check_index"), r.get("exit_code"), r.get("worker_error"),
                     r.get("collection_error"), [c.get("exit_code") for c in r.get("candidate_calls", [])])
                     for r in agency.load_json(p)["results"]])
                   for p in (root / "runs").glob("*/evidence/protected_commands.json")]
        logs = [(str(p), p.read_text()[-700:]) for p in (root / "runs").glob("*/evidence/protected_commands-2.worker.log")]
        self.assertIn(tid, [d["task_id"] for d in state["decisions"]], output + str(details)[-3000:] + str(logs)[-2500:])
        self.assertEqual((self.source / "cancel.py").read_text().strip(), "print('cancelled', end='')")
        state, output = self.run_cycles(1)
        self.assertEqual(state["independent_qa"]["findings"][finding["id"]]["status"], "resolved")


if __name__ == "__main__":
    unittest.main()
