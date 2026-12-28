import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "supervisor"))
import approved_plan
import protected_blackbox

class OnboardingTest(unittest.TestCase):
    def test_compiled_inventory_is_bound_to_plan(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            plan = work / "agency/plan.json"
            plan.parent.mkdir()
            shutil.copyfile(ROOT / "supervisor/tests/fixtures/legacy-plan.json", plan)
            digest = hashlib.sha256(plan.read_bytes()).hexdigest()
            compiled = work / "agency/compiled"
            # Historical compiled-plan byte verification remains an explicit
            # migration boundary, independent of the retired onboarding CLI.
            artifacts = approved_plan.render(json.loads(plan.read_bytes()), digest)
            for name, content in artifacts.items():
                target = compiled / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content.encode("utf-8"))
            approved_plan.verify(plan, digest, compiled)
            suite = compiled / "suite"
            extra = suite / "test_extra.py"
            extra.write_text("pass", encoding="utf-8")
            with self.assertRaises(ValueError):
                approved_plan.verify(plan, digest, compiled)
            extra.unlink()
            target = suite / "test_requirement_0.py"
            original = target.read_bytes()
            target.unlink()
            with self.assertRaises(ValueError):
                approved_plan.verify(plan, digest, compiled)
            os.link(plan, target)
            with self.assertRaises(ValueError):
                approved_plan.verify(plan, digest, compiled)
            target.unlink()
            target.write_bytes(original)
            target.write_bytes(b"pass")
            inventory = compiled / "inventory.json"
            data = json.loads(inventory.read_text())
            data["suite/test_requirement_0.py"] = hashlib.sha256(b"pass").hexdigest()
            inventory.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(ValueError):
                approved_plan.verify(plan, digest, compiled)
            target.write_bytes(original)
            with self.assertRaises(ValueError):
                approved_plan.verify(plan, digest, compiled)

    def test_invalid_assertion_identity_rejected(self):
        plan = json.loads((ROOT / "supervisor/tests/fixtures/legacy-plan.json").read_text(encoding="utf-8"))
        check = plan["checks"]["TALLY-001"]
        check["test"] = "TallyTest::test_missing"
        with self.assertRaises(ValueError):
            approved_plan.render(plan, "test")
        check["test"] = "TallyTest::test_increment"
        check["python"] = check["python"].replace("self.assertEqual(r.output.strip(), '1 2')", "self.assertEqual(1, 1)")
        check["python"] = check["python"].replace("self.assertEqual(r.exit_code, 0)", "self.assertEqual(1, 1)")
        with self.assertRaises(ValueError):
            approved_plan.render(plan, "test")

    def test_generated_assertions_never_execute_host_python(self):
        plan = json.loads((ROOT / "supervisor/tests/fixtures/legacy-plan.json").read_text(encoding="utf-8"))
        check = plan["checks"]["TALLY-001"]
        valid = check["python"]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            marker = root / "host-write.txt"
            module = root / "test_requirement_0.py"
            identity = ["test_requirement_0.py::TallyTest::test_increment"]
            write = f"__import__('pathlib').Path({str(marker)!r}).write_text('unsafe')"
            attacks = [write + "\n" + valid,
                       valid.replace("        r = check(", "        " + write + "\n        r = check("),
                       valid.replace("class TallyTest", "@(__import__('builtins').print)\nclass TallyTest"),
                       valid.replace("r.output.strip()", "r.output.__class__.__mro__"),
                       valid.replace("self.assertEqual(r.exit_code, 0)", "self.assertEqual(0, 0)")]
            for source in attacks:
                with self.subTest(source=source):
                    check["python"] = source
                    with self.assertRaises(ValueError):
                        approved_plan.render(plan, "reviewed")
                    module.write_text(source, encoding="utf-8")
                    with self.assertRaises(ValueError):
                        protected_blackbox.run_suite(root, identity, lambda *_: self.fail("Unexpected call"),
                                                     restricted=True)
                    self.assertFalse(marker.exists())
            check["python"] = valid
            approved_plan.render(plan, "reviewed")
            module.write_text(valid, encoding="utf-8")
            for output, passed in [("1 2\n", True), ("0 0\n", False)]:
                result = protected_blackbox.run_suite(root, identity,
                    lambda argv, test_id: SimpleNamespace(exit_code=0, output=output), restricted=True)
                self.assertEqual(result.passed, passed)
                self.assertEqual(result.calls_by_test, {identity[0]: 1})

    @unittest.skip("Historical v0.3.x compiled-plan route; run with its pinned release")
    def test_resume_and_approved_compile(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            command = [sys.executable, "-B", str(ROOT / "tools/onboard.py"), "--workspace", str(work)]
            subprocess.run(command, check=True, capture_output=True)
            discovery = work / "agency/discovery.json"
            discovery.write_text('{"idea":"A tally"}', encoding="utf-8")
            subprocess.run(command, check=True, capture_output=True)
            self.assertIn("A tally", discovery.read_text(encoding="utf-8"))
            plan = work / "agency/plan.json"
            shutil.copyfile(ROOT / "supervisor/tests/fixtures/legacy-plan.json", plan)
            bad = subprocess.run(command + ["--approve", "wrong"], capture_output=True)
            self.assertNotEqual(bad.returncode, 0)
            digest = hashlib.sha256(plan.read_bytes()).hexdigest()
            subprocess.run(command + ["--approve", digest], check=True, capture_output=True)
            out = work / "agency/compiled"
            self.assertTrue((out / "suite/test_requirement_0.py").is_file())
            self.assertEqual(json.loads((out / "tasks.json").read_text())[0]["requirement_ids"], ["TALLY-001"])
            # Preparation must publish the approved binding with the profile, in one step.
            runtime = work / "runtime"
            runtime.mkdir()
            (runtime / "python.exe").write_bytes(b"fixture runtime")
            profile_dir = work / "agency/profile"
            subprocess.run([sys.executable, "-B", str(ROOT / "tools/prepare.py"), "project",
                "--workspace", str(profile_dir), "--runtime", str(runtime), "--codex", sys.executable,
                "--source", str(work / "product"), "--tasks", str(out / "tasks.json"), "--objective", "A tally",
                "--protected-suite", str(out / "suite"), "--protected-checks", str(out / "checks.json"),
                "--test-command", '["python.exe","-B","-m","unittest","discover"]',
                "--approved-plan", str(plan), "--plan-sha256", digest], check=True, capture_output=True)
            config = json.loads((profile_dir / "project.json").read_text(encoding="utf-8"))
            self.assertEqual(config["approved_plan"]["sha256"], digest)
            approved_plan.verify_profile(config)

    @unittest.skip("Historical v0.3.x compiled-plan route; run with its pinned release")
    def test_dependency_cycle_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            command = [sys.executable, "-B", str(ROOT / "tools/onboard.py"), "--workspace", str(work)]
            subprocess.run(command, check=True, capture_output=True)
            plan = json.loads((ROOT / "supervisor/tests/fixtures/legacy-plan.json").read_text(encoding="utf-8"))
            plan["tasks"][0]["dependencies"] = ["BUILD-001"]
            path = work / "agency/plan.json"
            path.write_text(json.dumps(plan), encoding="utf-8")
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            result = subprocess.run(command + ["--approve", digest], capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse((work / "agency/compiled").exists())

if __name__ == "__main__":
    unittest.main()
