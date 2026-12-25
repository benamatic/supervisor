import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "supervisor"))
import agency
import codex_access
import project_runner


class PackagingTests(unittest.TestCase):
    def test_demo_profile_pins_runtime_without_modifying_example(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runtime = root / "tools" / "python"
            runtime.mkdir(parents=True)
            (runtime / "python.exe").write_bytes(b"test executable")
            demo = root / "demo"
            subprocess.run([sys.executable, "-B", str(ROOT / "tools/prepare.py"), "demo",
                            "--workspace", str(demo), "--runtime", str(runtime),
                            "--codex", sys.executable], check=True, capture_output=True)
            config = agency.config_from(demo / "project.json")
            self.assertEqual(project_runner.runtime(config), runtime.resolve())
            self.assertEqual(config["policy_evolution"]["enabled"], False)
            (runtime / "python.exe").write_bytes(b"changed")
            with self.assertRaises(ValueError):
                project_runner.runtime(config)

    def test_relative_profile_paths_and_permission_roots(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "source").mkdir()
            (root / "read").mkdir()
            profile = root / "profile.json"
            profile.write_text(json.dumps({"mode": "fixture", "enabled": True,
                "source_root": "source", "state_dir": "state", "tasks_file": "tasks.json",
                "codex": [sys.executable], "protected_codex_permissions": True,
                "codex_read_roots": ["read"]}), encoding="utf-8")
            config = agency.config_from(profile)
            self.assertEqual(Path(config["tasks_file"]), (root / "tasks.json").resolve())
            args = codex_access.command(config, root / "source")
            self.assertTrue(any(json.dumps(str((root / "read").resolve())) in a for a in args))

    def test_project_commands_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "runtime").mkdir()
            (root / "runtime/python.exe").write_bytes(b"test executable")
            (root / "source").mkdir()
            (root / "tasks.json").write_text("[]", encoding="utf-8")
            commands = {"test_commands": [["python.exe", "-m", "unittest"]], "validation_commands": []}
            (root / "commands.json").write_text(json.dumps(commands), encoding="utf-8-sig")
            (root / "suite").mkdir()
            (root / "suite/test_protected.py").write_text("import unittest\nclass Acceptance(unittest.TestCase):\n    def test_behavior(self): pass\n", encoding="utf-8")
            (root / "checks.json").write_text(json.dumps([{"argv": ["python.exe", "-B", "{suite}/test_protected.py"],
                "pattern": r"Ran (\d+) tests", "minimum": 1,
                "expected_tests": ["test_protected.py::Acceptance::test_behavior"]}]), encoding="utf-8")
            subprocess.run([sys.executable, "-B", str(ROOT / "tools/prepare.py"), "project",
                "--workspace", str(root / "work"), "--runtime", str(root / "runtime"),
                "--source", str(root / "source"), "--tasks", str(root / "tasks.json"),
                "--objective", "Test setup", "--codex", sys.executable,
                "--commands-file", str(root / "commands.json"), "--protected-suite", str(root / "suite"),
                "--protected-checks", str(root / "checks.json")], check=True, capture_output=True)
            profile = agency.config_from(root / "work/project.json")
            self.assertEqual(profile["test_commands"], commands["test_commands"])

    def test_migrate_profile_preserves_existing_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runtime = root / "runtime"
            runtime.mkdir()
            (runtime / "python.exe").write_bytes(b"runtime")
            demo = root / "demo"
            subprocess.run([sys.executable, "-B", str(ROOT / "tools/prepare.py"), "demo",
                            "--workspace", str(demo), "--runtime", str(runtime),
                            "--codex", sys.executable], check=True, capture_output=True)
            old = demo / "project.json"
            config = json.loads(old.read_text())
            suite = config.pop("protected_suite")
            old.write_text(json.dumps(config))
            state = Path(config["state_dir"])
            state.mkdir()
            (state / "state.json").write_text(json.dumps(agency.empty_state()))
            before = (state / "state.json").read_bytes()
            old_bytes = old.read_bytes()
            checks = demo / "checks.json"
            checks.write_text(json.dumps(suite["checks"]))
            migrated = demo / "migrated.json"
            result = subprocess.run([sys.executable, "-B", str(ROOT / "tools/prepare.py"), "migrate-profile",
                                     "--profile", str(old), "--output", str(migrated),
                                     "--protected-suite", suite["root"], "--protected-checks", str(checks)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(agency.config_from(migrated)["state_dir"], str(state))
            self.assertEqual((state / "state.json").read_bytes(), before)
            self.assertEqual(old.read_bytes(), old_bytes)

    def test_unavailable_check_cannot_be_accepted(self):
        self.assertEqual(agency.qa_disposition("pass", True, [{"worker_error": True}]), "blocked")
        self.assertEqual(agency.qa_disposition("pass", True, [{"exit_code": 1}]), "fail")

    def test_trusted_adapter_interface(self):
        module = ModuleType("example_adapter")
        module.snapshot = lambda config: {"files": {}}
        module.make_packet = lambda config, state: {"ready_tasks": []}
        with patch.dict(sys.modules, {"example_adapter": module}):
            self.assertIs(agency.adapter_for({"adapter_module": "example_adapter"}), module)
            del module.make_packet
            with self.assertRaises(agency.AgencyError):
                agency.adapter_for({"adapter_module": "example_adapter"})


if __name__ == "__main__":
    unittest.main()
