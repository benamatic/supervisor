"""One disposable cancellation workflow through approval and native scheduling."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "supervisor"), str(ROOT / "tools")]
import approved_plan
import change_qa
import onboard
import protected_blackbox
from native_qa import integration as native, setup


class UnifiedStrategyTest(unittest.TestCase):
    @unittest.skip("Historical v0.3.x compiled-plan route; run with its pinned release")
    def test_cancellation_slice(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            work = root / "workspace"
            onboard.init(work)
            source = work / "product"
            for name in ("index.html", "playback.js"):
                shutil.copyfile(ROOT / "examples/unified-qa" / name, source / name)
            plan = onboard.read(ROOT / "examples/onboarding/plan.json")
            rid = plan["requirements"][0]["id"]
            requirement = plan["requirements"][0]
            requirement.update(text="Cancel stops playback and clears queued work.", native_platforms=["web"])
            plan["tasks"][0].update(scope=["index.html", "playback.js"], criteria=[requirement["text"]])
            base = {"version": 1, "assertion": "Cancellation stops playback",
                    "fixture": "Playing with one queued item", "dependencies": ["controlled audio sink"],
                    "testability": "Inject a sink and expose a state snapshot"}
            command = ("const {createPlayback}=require('./playback.js'); let stops=0; "
                       "const p=createPlayback({stop(){stops++}}); p.cancel(); "
                       "console.log(JSON.stringify([p.snapshot(),stops]))")
            plan["checks"][rid] = {
                "test": "CancelTest::test_cancel",
                "python": ("import unittest\nfrom supervisor_blackbox import check\n\n"
                           "class CancelTest(unittest.TestCase):\n"
                           "    def test_cancel(self):\n"
                           f"        r = check({['node.exe', '-e', command]!r})\n"
                           "        self.assertEqual(r.exit_code, 0)\n"
                           "        self.assertEqual(r.output.strip(), "
                           "'[{\"state\":\"Cancelled\",\"queue\":[]},1]')\n"),
                "verification": dict(base, fidelity="simulation", purpose="routine")}
            plan["native_web_runtime"] = "static"
            plan["native_checks"] = [{
                "id": "cancel-ui", "platform": "web", "requirements": [rid], "paths": ["index.html"],
                "actions": [{"operation": "navigate", "path": "/"},
                            {"operation": "click", "selector": "role:button:Cancel"},
                            {"operation": "assert", "selector": "#status", "operator": "equal",
                             "expected": "Cancelled"}],
                "verification": dict(base, fidelity="user", purpose="acceptance",
                                     assertion="Cancel button displays Cancelled")}]
            plan["qa_dependencies"] = {rid: {"paths": ["index.html", "playback.js"], "complete": True}}
            install = root / "install"
            install.mkdir()
            (install / "capabilities.json").write_text(json.dumps({
                "manifest_version": setup.MANIFEST["version"],
                "registered": {"static_web": {"runtime": {"fixture": True}}}}), encoding="utf-8")
            onboard.native_root(work, install)
            onboard.dump(work / "agency/plan.json", plan)
            fingerprint = hashlib.sha256((work / "agency/plan.json").read_bytes()).hexdigest()
            onboard.compile_plan(work, fingerprint, None)
            runtime = root / "runtime"
            runtime.mkdir()
            (runtime / "python.exe").write_bytes(b"fixture")
            onboard.prepare(work, runtime, codex=sys.executable)
            cfg = onboard.read(work / "agency/profile/project.json")
            approved_plan.verify_profile(cfg)
            rules = cfg["protected_suite"]["checks"]
            node = shutil.which("node")
            self.assertIsNotNone(node, "This fixture requires Node")

            def execute(argv, identity):
                self.assertEqual(argv[0], "node.exe")
                result = subprocess.run([node, *argv[1:]], cwd=source, capture_output=True, text=True, check=False)
                return SimpleNamespace(exit_code=result.returncode, output=result.stdout)

            proof = protected_blackbox.run_suite(cfg["protected_suite"]["root"], rules[0]["expected_tests"],
                                                 execute, restricted=True)
            self.assertTrue(proof.passed, proof.log)
            definitions = {rid: requirement}
            before = {"index.html": "1", "playback.js": "1"}
            logic = dict(before, **{"playback.js": "2"})
            ui = dict(before, **{"index.html": "2"})
            logic_impact = change_qa.select(cfg, definitions, rules, before, logic)
            ui_impact = change_qa.select(cfg, definitions, rules, before, ui)
            self.assertTrue(logic_impact["checks"][0]["selected"])
            candidate = {"source_id": "a" * 64, "tree_id": "a" * 64, "candidate_id": "logic"}
            state = root / "state"
            with patch.object(native, "check_capability"), patch.object(native, "environment",
                    side_effect=ValueError("native runtime unavailable")) as environment:
                deferred = native.run_review(cfg, state, candidate, impact=logic_impact,
                                             files=logic, definitions=definitions)
                self.assertEqual(deferred[0]["status"], "deferred")
                environment.assert_not_called()
                self.assertFalse(native.release_ready(cfg, state, candidate, deferred, definitions))
                environment.reset_mock()
                ui_candidate = dict(candidate, candidate_id="ui")
                rows = native.run_review(cfg, state, ui_candidate, impact=ui_impact,
                                         files=ui, definitions=definitions)
                self.assertEqual(rows[0]["status"], "unavailable")
                environment.assert_called_once()
                environment.reset_mock()
                final = native.run_review(cfg, state, candidate, final=True, files=logic, definitions=definitions)
                environment.assert_called_once()
                self.assertFalse(native.release_ready(cfg, state, candidate, final, definitions))


if __name__ == "__main__":
    unittest.main()
