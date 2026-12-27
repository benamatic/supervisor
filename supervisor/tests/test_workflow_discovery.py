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
