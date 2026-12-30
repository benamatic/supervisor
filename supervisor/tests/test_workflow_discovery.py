from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from product_discovery import discover


class WorkflowDiscoveryTests(unittest.TestCase):
    def test_job_defaults_and_step_override_do_not_leak(self):
        workflow = """jobs:
  first:
    defaults:
      run:
        working-directory: app
    steps:
      - run: npm test
      - run: npm run build
        working-directory: web
  second:
    steps:
      - run: npm test
"""
        path = ".github/workflows/ci.yml"
        evidence = {"files": [path, "app/package.json", "web/package.json"],
                    "excerpts": {path: workflow}}
        rows = [r for r in discover(evidence)["entries"] if r["ref"] == path]
        self.assertEqual([(r["kind"], r["cwd"]) for r in rows],
                         [("test", "app"), ("build", "web"), ("test", ".")])

    def test_root_and_nested_unittest_selection(self):
        files = ["setup.py", "tests/__init__.py", "tests/test_root.py",
                 "app/pyproject.toml", "app/setup.py", "app/tests/__init__.py", "app/tests/test_app.py"]
        rows = discover({"files": files})["tests"]
        self.assertEqual([(r["cwd"], r["ref"]) for r in rows],
                         [(".", "tests/test_root.py"), ("app", "app/pyproject.toml")])
        for row in rows:
            self.assertEqual(row["argv"][-5:], ["-s", "tests", "-v", "-t", "."])
        # Bare test functions need an explicitly selected framework at both levels.
        excerpts = {"tests/test_root.py": "def test_root(): pass",
                    "app/tests/test_app.py": "async def test_app(): pass"}
        self.assertEqual(discover({"files": files, "excerpts": excerpts})["tests"], [])
