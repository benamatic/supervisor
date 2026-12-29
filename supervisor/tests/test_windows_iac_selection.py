"""Focused registration lifecycle and provider identity checks."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "supervisor"))
from native_qa import setup, windows_base


class WindowsSelection(unittest.TestCase):
    def test_failed_replacement(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / ".supervisor-native-qa").write_text("test")
            probe = root / "probes.json"
            probe.write_text(json.dumps({"windows": {}}))
            old = ["--vm-disk", str(root / "old.qcow2"), "--vm-sha256", "a" * 64]
            new = ["--vm-disk", str(root / "new.qcow2"), "--vm-sha256", "b" * 64]
            other = ["--vm-disk", str(root / "other.qcow2"), "--vm-sha256", "c" * 64]
            common = ["repair", "--root", str(root), "--components", "windows",
                      "--probe-config", str(probe), "--authorize", "--accept-licenses"]
            parse = setup.setup_parser().parse_args
            old_inputs = setup.setup_inputs("windows", parse(common + old))
            registration = {"verified": True, "template": "old", "setup_inputs": old_inputs,
                            "setup_request": {"vm_disk": str(root / "old.qcow2"), "vm_sha256": "a" * 64}}
            (root / "capabilities.json").write_text(json.dumps({
                "manifest_version": setup.MANIFEST["version"], "registered": {"windows": registration}}))

            def verify(root, component, reg, inputs):
                return bool(reg and reg.get("verified") and reg.get("setup_inputs") == inputs)

            with patch.object(setup, "reusable", side_effect=verify), \
                 patch.object(setup, "diagnostics", return_value={"host": "windows", "supported": True,
                                                                  "capabilities": {}}), \
                 patch.object(setup, "verification_identity", return_value="test"), \
                 patch.object(setup, "smoke_platform", side_effect=ValueError("simulated verification failure")), \
                 contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(setup.main(common + new), 1)
                with self.assertRaisesRegex(ValueError, "pending or incompatible"):
                    setup.select_registration(root, "windows")
                self.assertEqual(setup.select_registration(root, "windows", parse(common + old))["template"], "old")
                self.assertEqual(setup.main(common + old), 0)
                self.assertIn("simulated", json.loads((root / "setup-state.json").read_text())["errors"]["windows"])
                with self.assertRaisesRegex(ValueError, "pending or incompatible"):
                    setup.select_registration(root, "windows")
                with self.assertRaisesRegex(ValueError, "pending or incompatible"):
                    setup.select_registration(root, "windows", parse(common + other))
                self.assertIn("simulated", json.loads((root / "setup-state.json").read_text())["errors"]["windows"])
                self.assertTrue((root / "registration-history/windows" / (old_inputs + ".json")).exists())
                replacement = dict(verified=True, template="new", smoke="positive", negative_control="negative",
                                   guest_job={"status": "passed"}, build_role={"status": "passed"})
                with patch.object(setup, "smoke_platform", return_value=replacement):
                    self.assertEqual(setup.main(common + new + ["--retry-failed"]), 0)
                self.assertEqual(setup.select_registration(root, "windows")["template"], "new")
                self.assertNotIn("windows", setup.pending_request(root, "windows"))

    def test_scoped_identity(self):
        with tempfile.TemporaryDirectory() as temp:
            args = setup.setup_parser().parse_args(["repair", "--root", temp])
            original = setup.setup_inputs
            baseline = {p: original(p, args) for p in ("windows", "linux", "web", "android", "ios", "static_web")}
            from native_qa import build
            real_sha = build.sha
            def changed(name):
                return lambda p: "f" * 64 if p.name == name else real_sha(p)
            with patch.object(build, "sha", side_effect=changed("windows_setup.ps1")):
                self.assertNotEqual(original("windows", args), baseline["windows"])
                for p in ("linux", "web", "android", "ios", "static_web"):
                    self.assertEqual(original(p, args), baseline[p])
            with patch.object(build, "sha", side_effect=changed("guest_jobs.py")):
                self.assertNotEqual(original("windows", args), baseline["windows"])
                self.assertNotEqual(original("linux", args), baseline["linux"])
            with patch.object(build, "sha", side_effect=changed("uia.ps1")):
                self.assertNotEqual(original("windows", args), baseline["windows"])
                self.assertEqual(original("linux", args), baseline["linux"])
            probes = Path(temp) / "probe.json"
            probes.write_text(json.dumps({"windows": {"example": "first"}}))
            custom = setup.setup_parser().parse_args(["repair", "--root", temp, "--probe-config", str(probes),
                                                      "--managed-image", temp, "--refresh-managed-role"])
            custom_windows = original("windows", custom)
            custom_linux = original("linux", custom)
            probes.write_text(json.dumps({"windows": {"example": "second"}}))
            self.assertNotEqual(original("windows", custom), custom_windows)
            self.assertEqual(original("linux", custom), custom_linux)
            restored = setup.restore_request(setup.setup_parser().parse_args(["repair", "--root", temp]),
                                             {"setup_request": setup.setup_request(custom)})
            self.assertEqual(restored.probe_config, probes.resolve())
            self.assertTrue(restored.refresh_managed_role)
            spec = {"root": "test", "accel": "whpx"}
            base = windows_base.recipe_identity("a" * 64, spec)
            with patch.object(build, "sha", side_effect=changed("windows_setup.ps1")):
                self.assertEqual(windows_base.recipe_identity("a" * 64, spec), base)
            with patch.object(windows_base, "sha", side_effect=changed("restore.txt")):
                self.assertNotEqual(windows_base.recipe_identity("a" * 64, spec), base)
            self.assertEqual(original("windows", args), baseline["windows"])

    def test_static_root_only_repair_retains_explicit_browser(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            browser = root / "explicit-browser.exe"
            browser.touch()
            common = ["repair", "--root", str(root / "native"), "--components", "static_web",
                      "--authorize", "--accept-licenses"]
            runtime = {"browser": str(browser.resolve())}

            def verify(root, component, registration, inputs):
                return bool(registration and registration.get("setup_inputs") == inputs)

            with patch.object(setup, "diagnostics", return_value={"host": "windows", "supported": True,
                                                                  "capabilities": {}}), \
                 patch.object(setup, "reusable", side_effect=verify), \
                 patch.object(setup, "verification_identity", return_value="fixture"), \
                 patch.object(setup, "static_browser", return_value={"verified": True, "runtime": runtime}) as smoke, \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(setup.main(common + ["--browser", str(browser)]), 0)
                self.assertEqual(setup.main(common), 0)
                self.assertEqual(smoke.call_count, 1)
                selected = setup.select_registration(root / "native", "static_web")
                self.assertEqual(selected["runtime"]["browser"], str(browser.resolve()))
                other = setup.setup_parser().parse_args(common + ["--browser", str(root / "other.exe")])
                with self.assertRaisesRegex(ValueError, "pending or incompatible"):
                    setup.select_registration(root / "native", "static_web", other)


if __name__ == "__main__":
    unittest.main()
