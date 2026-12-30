"""Exercise the distribution checker against tiny local Git histories."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import complexity as cc


def function(name, score):
    return f"def {name}(x):\n" + "    if x: pass\n" * (score - 1) + "    return x\n"


class ComplexityTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.enterContext(patch.object(cc, "ROOT", self.root))
        cc.git("init", "-b", "main")
        self.source = self.root / "sample.py"
        (self.root / cc.MANIFEST).write_text(json.dumps({"files": {"sample.py": ""}}))

    def commit(self, source):
        self.source.write_text(source)
        cc.git("add", cc.MANIFEST, self.source.name)
        cc.git("-c", "user.name=Fixture", "-c", "user.email=test@example.org",
               "-c", "commit.gpgsign=false", "commit", "-m", "fixture")
        return cc.commit("HEAD")

    def check(self, expected, *args, event="push", **payload):
        data = self.root / "event.json"
        data.write_text(json.dumps(payload))
        output = StringIO()
        env = dict(os.environ, GITHUB_EVENT_PATH=str(data), GITHUB_EVENT_NAME=event,
                   GITHUB_STEP_SUMMARY=str(self.root / "summary.md"))
        with patch.object(cc.os, "environ", env), \
                patch("sys.argv", ["complexity.py", *args]), redirect_stdout(output), redirect_stderr(output):
            result = cc.main()
        self.assertEqual(result, expected, output.getvalue())
        return output.getvalue()

    def test_thresholds_and_safe_inlining(self):
        caller = function("existing", 9).replace("return x", "return trivial(x)")
        base = self.commit(caller + function("trivial", 1))
        self.source.write_text(function("existing", 9))
        self.assertIn("mean exceeds 8", self.check(0, "--base", base))
        for score in (10, 11):
            self.source.write_text(function("added", score))
            self.check(int(score > 10), "--base", base)
        for score in (30, 31):
            self.source.write_text(function("existing", score))
            self.check(int(score > 30), "--base", base)

    def test_repeated_nested_names_and_growth(self):
        original = function("repeat", 12)
        base = self.commit(original)
        self.source.write_text(function("repeat", 10) + original)
        self.assertIn("grew by more than 10%", self.check(0, "--base", base))
        self.source.write_text(function("repeat", 11) + original)
        self.assertIn("new repeat scored 11", self.check(1, "--base", base))
        self.source.write_text("async def outer():\n" + "".join(
            "    " + line for line in original.splitlines(keepends=True)))
        self.assertIn("new outer.repeat", self.check(1, "--base", base))

    def test_full_push_and_manual_base(self):
        base = self.commit(function("a", 1))
        first = self.commit(function("a", 1) + function("early", 11))
        self.commit(self.source.read_text() + function("later", 2))
        self.check(0, "--base", first)
        self.assertIn("new early", self.check(1, "--github", before=base))
        summary = (self.root / "summary.md").read_text(encoding="utf-8")
        self.assertIn("| Duplicate body groups | 0 | 0 | +0 |", summary)
        self.assertIn("Review requested", summary)
        self.check(1, "--github", event="workflow_dispatch", inputs={"base": base})

    def test_growth_boundary_and_rename(self):
        existing = "".join(function("f" + str(i), 1) for i in range(9))
        base = self.commit(existing + function("old_name", 11))
        self.source.write_text(existing + function("new_name", 11) + function("extra", 2))
        output = self.check(1, "--base", base)
        self.assertNotIn("Review:", output)
        self.assertIn("new new_name scored 11", output)

    def test_diverged_pr_and_new_branch(self):
        common = self.commit(function("a", 1))
        cc.git("switch", "-c", "feature")
        self.commit(function("a", 1) + function("early", 11))
        cc.git("switch", "main")
        tip = self.commit(function("a", 1) + function("early", 12))
        cc.git("update-ref", "refs/remotes/origin/main", tip)
        cc.git("switch", "feature")
        pr = self.check(1, "--github", event="pull_request", pull_request={"base": {"sha": tip}})
        self.assertIn(common, pr)
        self.check(1, "--github", created=True, before="0" * 40, ref="refs/heads/feature",
                   repository={"default_branch": "main"})

    def test_unavailable_comparison_still_checks_absolute_limit(self):
        self.source.write_text(function("large", 31))
        for before in (None, "0" * 40, "a" * 40):
            output = self.check(2, "--github", before=before)
            self.assertIn("large scored 31", output)
            self.assertIn("Comparison unavailable", output)
        self.check(2, "--github", event="workflow_dispatch")
        self.check(2, "--github", event="pull_request")
        self.check(1)


if __name__ == "__main__":
    unittest.main()
