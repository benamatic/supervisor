import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import github_issues

class IssueRoutingTest(unittest.TestCase):
    def test_revision_and_blocking(self):
        issue = {"number": 1, "title": "Build", "body": "Scope", "state": "open",
                 "updated_at": "one", "labels": [{"name": "agency:ready"}]}
        first = github_issues.normalize(issue)
        self.assertTrue(first["dispatchable"])
        config = {"github_issues": {"tasks": {"T": {"revision": first["revision"]}}}}
        with patch.object(github_issues, "fetch", return_value=first):
            self.assertTrue(github_issues.eligible(config, "T"))
        issue["labels"].append({"name": "agency:blocked"})
        changed = github_issues.normalize(issue)
        self.assertFalse(changed["dispatchable"])
        with patch.object(github_issues, "fetch", return_value=changed):
            self.assertFalse(github_issues.eligible(config, "T"))

if __name__ == "__main__":
    unittest.main()
