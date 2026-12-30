import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import local_observation as observation


class ScopedCaseTests(unittest.TestCase):
    def test_subtest_calls_require_all_phases_to_pass(self):
        case = {"file": "test_a.py", "class": "test_a.Addition", "name": "test_add", "outcome": "passed"}
        node = "test_a.py::Addition::test_add"
        phases = [{"phase": p, "outcome": "passed", "xfail": False}
                  for p in ("setup", "call", "call", "call", "teardown")]
        outcome = lambda rows: observation.pytest_outcomes({node: rows}, [case])[0]["outcome"]
        self.assertEqual(outcome(phases), "passed")
        for field, value in (("outcome", "failed"), ("outcome", "skipped"), ("xfail", True)):
            changed = [dict(row) for row in phases]
            changed[2][field] = value
            self.assertNotEqual(outcome(changed), "passed")
        self.assertEqual(outcome(phases + [phases[-1]]), "unknown")
        self.assertEqual(outcome(phases[1:]), "unknown")

    def test_exact_case_and_negative_controls(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report = root / "report.xml"
            report.write_text('<testsuite><testcase file="test_a.py" classname="test_a" name="test_add"/>'
                              '<testcase file="test_b.py" classname="test_b" name="test_label"/></testsuite>')
            command = ["python.exe", "-B", "-m", "pytest", "-q", "test_a.py", "test_b.py"]
            request = dict(argv=[sys.executable, "-B", "-m", "pytest", "test_a.py::test_add", "-q"],
                           cwd=".", exit_code=0, operator="contains", expected="1 passed")
            worker = dict(command=command, executed_command=[sys.executable, *command[1:]],
                          log=str(root / "worker.log"), pytest_report=str(report),
                          pytest_report_sha256=hashlib.sha256(report.read_bytes()).hexdigest(),
                          pytest_cases=observation.pytest_report(report))
            phases = {node: [{"phase": phase, "outcome": "passed", "xfail": False}
                             for phase in ("setup", "call", "teardown")]
                      for node in ("test_a.py::test_add", "test_b.py::test_label")}
            phase_path = root / "phases.json"
            phase_path.write_text(json.dumps(phases))
            worker.update(pytest_cases_report=str(phase_path),
                          pytest_cases_report_sha256=hashlib.sha256(phase_path.read_bytes()).hexdigest(),
                          pytest_test_outcomes=observation.pytest_outcomes(phases, worker["pytest_cases"]))
            self.assertEqual(observation.selected_pytest_case(request, worker, "2 passed"), "test_a.py::test_add")
            for update in ({"expected": "2 passed"}, {"operator": "equal"},
                           {"argv": request["argv"][:-2] + ["test_a.py", "-q"]},
                           {"argv": [sys.executable, "-m", "pytest", "test_a.py::test_add"]}):
                self.assertIsNone(observation.selected_pytest_case(dict(request, **update), worker, "2 passed"))
            self.assertIsNone(observation.selected_pytest_case(request, worker, "1 passed, 1 xpassed"))
            report.write_text(report.read_text().replace('name="test_add"/>', 'name="test_add"><skipped/></testcase>'))
            self.assertIsNone(observation.selected_pytest_case(request, worker, "2 passed"))
            worker.update(pytest_cases=observation.pytest_report(report),
                          pytest_report_sha256=hashlib.sha256(report.read_bytes()).hexdigest())
            self.assertIsNone(observation.selected_pytest_case(request, worker, "1 passed, 1 skipped"))


class TrustedPytestProbeIdentity(unittest.TestCase):
    def test_probe_changes_configuration_identity(self):
        from unittest.mock import patch
        import project_runner
        def measured_hash(path):
            return "probe-a" if path.name == "pytest_case_probe.py" else "unchanged"
        with patch.object(project_runner, "sha", side_effect=measured_hash):
            before = project_runner.check_configuration({})
        with patch.object(project_runner, "sha", side_effect=lambda p: "probe-b" if p.name == "pytest_case_probe.py" else "unchanged"):
            after = project_runner.check_configuration({})
        self.assertNotEqual(before, after)

    def test_worker_keeps_known_identities_when_phase_evidence_is_missing(self):
        import os
        from unittest.mock import patch
        import project_runner as runner

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            cycle = root / "runs" / "fixture"
            stage, evidence = cycle / "stage", cycle / "evidence"
            stage.mkdir(parents=True)
            evidence.mkdir()
            stem = "test_commands-0"
            argv = ["python.exe", "-m", "pytest", "-q"]
            config = dict(state_dir=str(root), test_commands=[argv], execution_worker={})
            plan = dict(task_id="example", candidate=dict(source_id="src", tree_id="tree"),
                        commands={stem: argv}, files={}, configuration_sha256=runner.check_configuration(config))
            (evidence / "project-qa-plan.json").write_text(json.dumps(plan))

            def worker(actual, *, scratch, log, **kwargs):
                report = scratch / "supervisor-pytest.xml"
                self.assertIn("--junitxml=" + str(report), actual)
                log.write_text("fixture output")
                report.write_text(
                    '<testsuite><testcase file="a.py" classname="a" name="test_one"/>'
                    '<testcase file="b.py" classname="unrelated" name="test_unbound"/>'
                    '<testcase file="a.py" classname="a" name="test_two"><failure/></testcase></testsuite>')
                return 1

            env = dict(os.environ, AGENCY_STAGE=str(stage), AGENCY_SOURCE_ID="src",
                       AGENCY_TREE_ID="tree", AGENCY_TASK_ID="example")
            with (patch.object(os, "environ", env), patch.object(runner, "runtime", return_value=root),
                  patch.object(runner, "executable", return_value=Path(sys.executable)),
                  patch.object(runner.isolated_worker, "run", side_effect=worker)):
                self.assertEqual(runner._run(config, stem, 30), 0)
            record = json.loads((evidence / (stem + ".worker.json")).read_bytes())
            self.assertEqual(record["executed_test_identities"], ["a.py::test_one", "a.py::test_two"])
            self.assertEqual(record["failed_test_identities"], ["a.py::test_two"])
            self.assertTrue(record["collection_error"])
            self.assertEqual(record["attempt"]["outcome"], "inconclusive")
