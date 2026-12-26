import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import local_observation as observation


class ScopedCaseTests(unittest.TestCase):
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
