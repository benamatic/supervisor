import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency
import qa_oversight as qa
import qa_coverage as coverage
import governance
from fixture import create_fixture


class OversightTests(unittest.TestCase):
    def test_current_summary_binds_name_tree_and_bytes(self):
        cycle = self.root / "cycle"
        directory = cycle / "evidence"
        directory.mkdir(parents=True)
        path = directory / "test_commands.json"
        checkpoint = {"source_id": "source", "tree_id": "tree"}
        path.write_text(json.dumps(checkpoint), encoding="utf-8")
        ref = {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        self.assertEqual(coverage.current_summary(cycle, "test_commands", ref, checkpoint)[1], checkpoint)
        with self.assertRaises(ValueError):
            coverage.current_summary(cycle, "protected_commands", ref, checkpoint)
        with self.assertRaises(ValueError):
            coverage.current_summary(cycle, "test_commands", ref, dict(checkpoint, tree_id="other"))
        path.write_text("{}", encoding="utf-8")
        with self.assertRaises(ValueError):
            coverage.current_summary(cycle, "test_commands", ref, checkpoint)

    def test_citation_correction_requires_valid_bound_proofs(self):
        proof = {"checkpoint": "C", "gate": "G", "requirement": "R", "definition": "D", "assertion": "test"}
        key = governance.digest(proof)
        index = {"checkpoint": "C", "gate": "G", "requirements": {
            "R": {"definition": "D", "proofs": {key: proof}, "proof_aliases": {"P1": key}}}}
        criteria = [{"id": "R", "status": "pass", "evidence": [], "assertions": []}]
        self.assertEqual(coverage.citation_corrections(criteria, index, ["R"])["R"],
                         {"proofs": ["P1"], "assertions": ["test"]})
        self.assertEqual(criteria[0]["evidence"], [])
        proof["gate"] = "changed"
        self.assertEqual(coverage.citation_corrections(criteria, index, ["R"]), {})

    def test_final_review_attaches_validated_proofs_only_to_passes(self):
        key = "a" * 64
        index = {"requirements": {"R": {"proofs": {key: {"assertion": "test"}}}}}
        criteria = [{"id": "R", "status": "pass", "evidence": []}]
        coverage.normalize_review(criteria, index)
        self.assertEqual(criteria[0]["evidence"], [key])
        self.assertEqual(criteria[0]["assertions"], ["test"])
        incomplete = [{"id": "R", "status": "blocked", "evidence": []}]
        coverage.normalize_review(incomplete, index)
        self.assertEqual(incomplete[0]["evidence"], [])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="oversight test ")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.cfg = {"mode": "fixture", "workflow": "routed",
                    "independent_qa": {"mode": "asynchronous", "sprints": 2, "active_seconds": 60}}
        self.cp = {"source_id": "a", "tree_id": "a", "candidate_id": "a"}
        self.snapshot = dict(self.cp, files={"calc.py": "one"})
        self.state = {"decisions": [], "checkpoint": self.cp}
        self.q = qa.initialize(self.state, self.snapshot)
        self.task = {"id": "T", "criteria": ["works"]}

    def test_policy_and_risk(self):
        self.assertEqual(qa.policy(self.cfg)["mode"], "asynchronous")
        self.assertTrue(qa.high_risk(self.cfg, ["src/authentication.py"]))
        self.assertFalse(qa.high_risk(self.cfg, ["src/calculator.py"]))
        self.cfg["independent_qa"] = {"mode": "disabled"}
        self.cfg["mode"] = "project"
        with self.assertRaises(ValueError):
            qa.policy(self.cfg)

    def test_triggers_coalesce_and_do_not_interrupt_active_audit(self):
        qa.accepted(self.state, self.cp, {}, self.task, 30)
        self.assertEqual(qa.triggers(self.cfg, self.q, self.cp), [])
        qa.accepted(self.state, self.cp, {}, dict(self.task, milestone=True), 30)
        self.assertEqual(set(qa.triggers(self.cfg, self.q, self.cp, request="r")),
                         {"sprints", "active_time", "milestone", "manual"})
        self.q["active"] = {"checkpoint": self.cp}
        self.assertEqual(qa.triggers(self.cfg, self.q, self.cp, complete=True), [])

    def test_idle_and_final(self):
        self.assertEqual(qa.triggers(self.cfg, self.q, self.cp), [])
        self.assertEqual(qa.triggers(self.cfg, self.q, self.cp, complete=True), ["final"])
        self.q["last"] = {"checkpoint": self.cp, "checkpoint_count": 0, "final": True, "at": agency.gov.utc()}
        self.assertEqual(qa.triggers(self.cfg, self.q, self.cp, complete=True), [])
        self.assertFalse(qa.view(self.state, now=None)["release_ready"])
        self.q["last"]["coverage_sha256"] = "validated"
        self.assertTrue(qa.view(self.state, now=None)["release_ready"])
        self.state["checkpoint"] = dict(self.cp, source_id="b")
        self.assertFalse(qa.view(self.state)["release_ready"])

    def test_final_coverage_contract(self):
        index = {"checkpoint": self.cp, "gate": "gate", "requirements": {}}
        criteria = []
        for rid in ("WF-INC-003", "R2"):
            proof = {"requirement": rid, "definition": "v1", "checkpoint": self.cp,
                     "gate": "gate", "assertion": "test_" + rid}
            key = agency.gov.digest(proof)
            index["requirements"][rid] = {"definition": "v1", "proofs": {key: proof}}
            criteria.append({"id": rid, "status": "pass", "rationale": "The assertion observes the required behavior.",
                             "assertions": [proof["assertion"]], "evidence": [key]})
        self.assertTrue(coverage.validate(criteria, index))
        for invalid in ([], criteria[:1], [criteria[0], criteria[0]],
                        [dict(criteria[0], id="unknown"), criteria[1]],
                        [dict(criteria[0], status="blocked", rationale="Cancellation is never observed."), criteria[1]],
                        [dict(criteria[0], status="fail"), criteria[1]],
                        [dict(criteria[0], rationale="ok"), criteria[1]],
                        [dict(criteria[0], evidence=[]), criteria[1]],
                        [dict(criteria[0], evidence=criteria[1]["evidence"]), criteria[1]],
                        [dict(criteria[0], assertions=["unrelated"]), criteria[1]]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                coverage.validate(invalid, index)
        for field, value in (("checkpoint", dict(self.cp, source_id="stale")), ("gate", "old")):
            changed = dict(index, **{field: value})
            with self.assertRaises(ValueError):
                coverage.validate(criteria, changed)
        # A generic pass cannot override a missing behavioral observation.
        blocked = [dict(criteria[0], status="blocked",
                        rationale="The gate is released before cancellation is observed."), criteria[1]]
        with self.assertRaisesRegex(ValueError, "Cancellation|cancellation"):
            coverage.validate(blocked, index)

    def test_final_index_rejects_unexecuted_worker_and_accepts_asserted_nonzero_exit(self):
        from unittest.mock import patch
        import governance as gov
        cycle = self.root / "runs/cycle-000001-12345678"
        evidence = cycle / "evidence"
        evidence.mkdir(parents=True)
        (cycle / "target.json").write_text(json.dumps(self.cp))
        (cycle / "task-contract.json").write_text(json.dumps({"queue": "integration"}))
        rid = "R"
        definitions = {rid: {"id": rid, "text": "works", "version": "1"}}
        summary = evidence / "protected_commands.json"
        worker = evidence / "protected_commands-0.worker.json"
        identity = "test.py::C::test_it"
        (self.root / "test.py").write_text("import unittest\nfrom supervisor_blackbox import check\n"
                                           "class C(unittest.TestCase):\n"
                                           "    def test_it(self): self.assertEqual(check(['check']).exit_code, 1)\n")
        rule = {"argv": ["check"], "expected_tests": [identity], "requirement_ids": [rid]}
        cfg = {"mode": "project", "protected_suite": {"root": str(self.root)}}
        for executed in (False, True):
            with self.subTest(executed=executed):
                calls = [{"test_identity": identity, "exit_code": 1}] if executed else []
                worker.write_text(json.dumps({"candidate": self.cp, "exit_code": 0, "worker_released": True,
                    "expected_tests": [identity], "executed_test_identities": [identity] if executed else [],
                    "calls_by_test": {identity: len(calls)}}))
                summary.write_text(json.dumps(dict(source_id="a", tree_id="a", results=[
                    {"worker_record": str(worker), "worker_record_sha256": agency.sha_file(worker),
                     "project_command": ["check"], "exit_code": 0, "candidate_calls": calls}])))
                checks = {"protected_commands": {"path": str(summary), "sha256": agency.sha_file(summary)}}
                digest = gov.digest({"candidate": self.cp, "contract": "contract", "requirements": definitions,
                                     "checks": checks, "baseline_observation": None, "suite": None, "runtime": None})
                receipt = evidence / "engineering-verification.json"
                receipt.write_text(json.dumps({"candidate": self.cp, "passed": True, "contract_hash": "contract",
                                               "evidence_sha256": digest}))
                receipt_hash = agency.sha_file(receipt)
                checks["engineering_verification"] = {"path": str(receipt), "sha256": receipt_hash,
                    "evidence_sha256": gov.digest({"check_evidence_sha256": digest, "qa_sha256": receipt_hash})}
                state = {"decisions": [{"outcome": "accepted", "task_id": "T", "checkpoint": self.cp, "cycle_id": cycle.name,
                                        "validation": checks}]}
                ledger = {"active": definitions, "lifecycle": {rid: "delivered"}, "verification": {rid: {
                    "status": "verified", "definition": gov.digest(definitions[rid]), "candidate": self.cp,
                    "gate_sha256": "gate", "evidence_sha256": checks["engineering_verification"]["evidence_sha256"]}}}
                with patch("codex_access.project_check_evidence"), patch("project_runner.selected_checks", return_value=[rule]):
                    if not executed:
                        with self.assertRaisesRegex(ValueError, "not verified"):
                            coverage.build(agency, cfg, self.root, state, ledger, self.cp, "gate")
                    else:
                        index = coverage.build(agency, cfg, self.root, state, ledger, self.cp, "gate")
                        self.assertIn(rid, index["requirements"])

    def test_findings_are_bound_and_critical_requires_verification(self):
        definitions = {"R": {"text": "works"}}
        raw = {"severity": "critical", "summary": "wrong result", "files": ["calc.py"],
               "requirement_ids": ["R"], "evidence": "source", "reproduction": "test_add",
               "remediation": "correct result", "acceptance": "test_add passes"}
        finding = qa.finding_record(raw, self.cp, self.snapshot["files"], definitions)
        self.q["findings"][finding["id"]] = finding
        hashes = {"R": agency.gov.digest(definitions["R"])}
        self.assertFalse(qa.blocked_paths(self.q, ["calc.py"], self.snapshot["files"], definitions))
        finding.update(status="verified", requirement_hashes=hashes)
        self.assertTrue(qa.blocked_paths(self.q, ["calc.py"], self.snapshot["files"], definitions))
        qa.refresh_findings(self.q, {"calc.py": "two"}, definitions)
        self.assertEqual(finding["status"], "superseded")
        with self.assertRaises(ValueError):
            qa.finding_record(dict(raw, requirement_ids=["unknown"]), self.cp, self.snapshot["files"], definitions)

    def test_restart_preserves_completed_artifacts_and_interrupts_incomplete(self):
        cycle = self.root / "state/runs/cycle-000000-12345678"
        (cycle / "evidence").mkdir(parents=True)
        (cycle / "task-contract.json").write_text("{}")
        self.q["active"] = {"directory": str(cycle)}
        (cycle / "evidence/oversight-result.json").write_text("{}")
        qa.recover(self.root / "state", self.state)
        self.assertIsNotNone(self.q["active"])
        (cycle / "evidence/oversight-result.json").unlink()
        qa.recover(self.root / "state", self.state)
        self.assertIsNone(self.q["active"])
        self.assertEqual(len(self.q["interrupted"]), 1)

    def project(self):
        config = create_fixture(self.root / "project")
        cfg = json.loads(config.read_text())
        check = self.root / "check.py"
        check.write_text("import os, sys\nsys.path.insert(0, os.getcwd())\nimport calc\n"
                         "assert calc.add(7, 3) == 10\n"
                         "if os.environ['AGENCY_TASK_ID'] == 'T-MUL': assert calc.multiply(7, 3) == 21\n")
        cfg.update(validation_commands=[[sys.executable, "-B", "-c", "pass"]],
                   test_commands=[[sys.executable, "-B", str(check)]])
        cfg.update(workflow="routed", independent_qa={"mode": "asynchronous", "sprints": 1})
        config.write_text(json.dumps(cfg))
        return config, cfg, check

    def test_real_routed_loop_runs_engineering_during_audit_and_final_review(self):
        config, cfg, check = self.project()
        # Fixture's normal checker requires an engineering task ID.
        control = self.root / "control.json"
        control.write_text(json.dumps({"sleep_phase": "oversight_qa", "sleep_seconds": 2}))
        trace = self.root / "trace.jsonl"
        import os
        env = dict(os.environ, FAKE_CODEX_CONTROL=str(control), FAKE_CODEX_TRACE=str(trace))
        result = subprocess.run([sys.executable, "-B", str(Path(agency.__file__)), "--config", str(config),
                                 "run", "--cycles", "5"], env=env, capture_output=True, text=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        state = json.loads((config.parent / "state/state.json").read_text())
        roles = [json.loads(line) for line in trace.read_text().splitlines()]
        self.assertEqual([d["task_id"] for d in state["decisions"]], ["T-ADD", "T-MUL"])
        self.assertNotIn("routed_qa", [r["role"] for r in roles])
        first_audit = next(r for r in roles if r["role"] == "oversight_qa")
        second_engineer = [r for r in roles if r["role"] == "integration"][-1]
        self.assertLess(first_audit["at"], second_engineer["at"])
        self.assertLess(second_engineer["at"] - first_audit["at"], 2)
        self.assertTrue(qa.view(state)["release_ready"])
        for decision in state["decisions"]:
            self.assertIn("engineering_verification", decision["validation"])
            self.assertNotIn("independent_qa", decision["validation"])
        release = subprocess.run([sys.executable, "-B", str(Path(agency.__file__)), "--config", str(config),
                                  "release-check"], capture_output=True, text=True)
        self.assertEqual(release.returncode, 0, release.stdout + release.stderr)
        state_path = config.parent / "state/state.json"
        original_state = state_path.read_bytes()
        legacy = json.loads(original_state)
        legacy["independent_qa"]["last"].pop("coverage_sha256")
        state_path.write_text(json.dumps(legacy), encoding="utf-8")
        before = state_path.read_bytes()
        release = subprocess.run([sys.executable, "-B", str(Path(agency.__file__)), "--config", str(config),
                                  "release-check"], capture_output=True, text=True)
        self.assertNotEqual(release.returncode, 0)
        self.assertEqual(state_path.read_bytes(), before)
        state_path.write_bytes(original_state)
        tasks_path = Path(cfg["tasks_file"])
        original_tasks = tasks_path.read_text()
        tasks = json.loads(original_tasks)
        tasks.append(dict(tasks[0], id="T-NEW", criteria=["new requirement"]))
        tasks_path.write_text(json.dumps(tasks))
        stale = subprocess.run([sys.executable, "-B", str(Path(agency.__file__)), "--config", str(config),
                                "release-check"], capture_output=True, text=True)
        self.assertNotEqual(stale.returncode, 0)
        tasks = json.loads(original_tasks)
        tasks[0]["criteria"][0] += " revised"
        tasks_path.write_text(json.dumps(tasks))
        stale = subprocess.run([sys.executable, "-B", str(Path(agency.__file__)), "--config", str(config),
                                "release-check"], capture_output=True, text=True)
        self.assertNotEqual(stale.returncode, 0)
        # Revalidate a revised contract and obtain a new final review.
        tasks_path.write_text(json.dumps(tasks))
        rerun = subprocess.run([sys.executable, "-B", str(Path(agency.__file__)), "--config", str(config),
                                "run", "--cycles", "2"], capture_output=True, text=True, timeout=90)
        self.assertEqual(rerun.returncode, 0, rerun.stdout + rerun.stderr)
        release = subprocess.run([sys.executable, "-B", str(Path(agency.__file__)), "--config", str(config),
                                  "release-check"], capture_output=True, text=True)
        self.assertEqual(release.returncode, 0, release.stdout + release.stderr)
        tasks_path.write_text(original_tasks)
        with (config.parent / "source/calc.py").open("a") as source:
            source.write("\n# changed after review\n")
        stale = subprocess.run([sys.executable, "-B", str(Path(agency.__file__)), "--config", str(config),
                                "release-check"], capture_output=True, text=True)
        self.assertNotEqual(stale.returncode, 0)

    def test_synchronous_completion_binding_rejects_changed_contract(self):
        config, cfg, _ = self.project()
        cfg["independent_qa"] = {"mode": "synchronous"}
        tasks = json.loads(Path(cfg["tasks_file"]).read_text())
        spec = config.parent / "requirements.json"
        requirements = [{"id": t["id"] + ":C1", "text": t["criteria"][0], "version": "1"} for t in tasks]
        spec.write_text(json.dumps({"requirements": requirements}))
        cfg["requirements_file"] = str(spec)
        config.write_text(json.dumps(cfg))
        command = [sys.executable, "-B", str(Path(agency.__file__)), "--config", str(config)]
        result = subprocess.run([*command, "run", "--cycles", "5"], capture_output=True, text=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        release = subprocess.run([*command, "release-check"], capture_output=True, text=True)
        self.assertEqual(release.returncode, 0, release.stdout + release.stderr)
        path = Path(cfg["tasks_file"])
        tasks = json.loads(path.read_text())
        tasks[0]["criteria"][0] += " revised"
        path.write_text(json.dumps(tasks))
        release = subprocess.run([*command, "release-check"], capture_output=True, text=True)
        self.assertNotEqual(release.returncode, 0)
        path.write_text(json.dumps(tasks))
        tasks[0]["criteria"][0] = requirements[0]["text"]
        path.write_text(json.dumps(tasks))
        requirements[0]["version"] = "2"
        requirements[0]["text"] += " revised"
        spec.write_text(json.dumps({"requirements": requirements}))
        release = subprocess.run([*command, "release-check"], capture_output=True, text=True)
        self.assertNotEqual(release.returncode, 0)

    def test_high_risk_requires_synchronous_independent_review(self):
        config, cfg, check = self.project()
        cfg["independent_qa"]["high_risk_patterns"] = ["calc.py"]
        config.write_text(json.dumps(cfg))
        result = subprocess.run([sys.executable, "-B", str(Path(agency.__file__)), "--config", str(config),
                                 "run", "--cycles", "1"], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        state = json.loads((config.parent / "state/state.json").read_text())
        self.assertIn("independent_qa", state["decisions"][0]["validation"])

    def test_failed_deterministic_check_never_promotes(self):
        config, cfg, check = self.project()
        check.write_text("raise SystemExit(1)\n")
        original = (config.parent / "source/calc.py").read_text()
        result = subprocess.run([sys.executable, "-B", str(Path(agency.__file__)), "--config", str(config),
                                 "run", "--cycles", "1"], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        state = json.loads((config.parent / "state/state.json").read_text())
        self.assertFalse(state["decisions"])
        self.assertEqual((config.parent / "source/calc.py").read_text(), original)

    def test_verified_critical_blocks_affected_promotion(self):
        config, cfg, check = self.project()
        command = [sys.executable, "-B", str(Path(agency.__file__)), "--config", str(config)]
        first = subprocess.run([*command, "run", "--cycles", "1"], capture_output=True, text=True, timeout=60)
        self.assertEqual(first.returncode, 0, first.stderr)
        root = config.parent / "state"
        state = json.loads((root / "state.json").read_text())
        ledger = json.loads((root / "requirements.json").read_text())
        snap = agency.snapshot(agency.config_from(config))
        rid = next(iter(ledger["active"]))
        raw = {"severity": "critical", "summary": "confirmed defect", "files": ["calc.py"],
               "requirement_ids": [rid], "evidence": "failed assertion", "reproduction": "test_add",
               "remediation": "fix", "acceptance": "test passes"}
        f = qa.finding_record(raw, agency.identity(snap), snap["files"], ledger["active"])
        f["status"] = "verified"
        state["independent_qa"]["findings"][f["id"]] = f
        (root / "state.json").write_text(json.dumps(state))
        second = subprocess.run([*command, "run", "--cycles", "1"], capture_output=True, text=True, timeout=60)
        self.assertEqual(second.returncode, 0, second.stderr)
        after = json.loads((root / "state.json").read_text())
        self.assertEqual(len(after["decisions"]), 1)
        self.assertTrue(any("critical" in r["reason"] for r in after["rejections"]))

    def test_only_reproduced_scoped_findings_enter_break_fix(self):
        task = {"id": "T", "scope": ["calc.py"], "criteria": ["works"], "requirement_ids": ["R"]}
        tasks = self.root / "tasks.json"
        tasks.write_text(json.dumps([task]))
        self.cfg.update(tasks_file=str(tasks), validation_commands=[], test_commands=[])
        cycle = self.root / "runs/cycle-000000-12345678"
        (cycle / "evidence").mkdir(parents=True)
        evidence = cycle / "evidence/test_commands.json"
        evidence.write_text("{}")
        definitions = {"R": {"text": "works"}}
        raw = {"severity": "high", "summary": "wrong result", "files": ["calc.py"],
               "requirement_ids": ["R"], "evidence": "observed failure", "reproduction": "test_add",
               "remediation": "fix result", "acceptance": "test_add passes"}
        finding = qa.finding_record(raw, self.cp, self.snapshot["files"], definitions)
        report = {"protected_commands": [{"requirements": ["R"], "identities": ["other"],
                  "path": str(evidence), "sha256": agency.sha_file(evidence)}]}
        self.state["routed_tasks"] = {}
        qa.admit_finding(agency, self.cfg, self.root, self.state, self.q, finding, self.snapshot,
                         report, cycle, definitions)
        self.assertFalse(self.state["routed_tasks"])
        report["protected_commands"][0]["identities"] = ["test_add"]
        qa.admit_finding(agency, self.cfg, self.root, self.state, self.q, finding, self.snapshot,
                         report, cycle, definitions)
        self.assertEqual(finding["status"], "verified")
        self.assertEqual(len(self.state["routed_tasks"]), 1)
        qa.admit_finding(agency, self.cfg, self.root, self.state, self.q, finding, self.snapshot,
                         report, cycle, definitions)
        self.assertEqual(len(self.state["routed_tasks"]), 1)


if __name__ == "__main__":
    unittest.main()
