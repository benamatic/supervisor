import copy
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "supervisor"))
import onboard
import preprofile_binding
import adoption
from native_qa.contracts import digest


class ResourceBindingTests(unittest.TestCase):
    def test_delegation_requires_exact_saved_authority(self):
        state = {"source": "source", "source_id": "id", "objective": "finish",
                 "scope": "local", "decision_policy": "approved"}
        approval = dict(state, mode="delegated", plan_sha256="plan", authority="finish",
                        review={"accepted": True})
        preprofile_binding.validate_delegation(state, approval, "plan")
        for key, value in (("scope", "other"), ("source_id", "other"), ("authority", "other"),
                           ("review", {"accepted": False})):
            with self.assertRaises(ValueError):
                preprofile_binding.validate_delegation(state, dict(approval, **{key: value}), "plan")

    def test_bound_commands_preserve_old_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            agency = Path(folder)
            old = agency / "commands.json"
            old.write_text('{"test_commands":[["old"]]}', encoding="utf-8")
            selected = agency / "reviewed.json"
            selected.write_text('{"test_commands":[["new"]]}', encoding="utf-8")
            state = {"commands": {"path": str(selected)}, "native_resource_binding": {
                "commands_sha256": hashlib.sha256(selected.read_bytes()).hexdigest()}}
            self.assertEqual(adoption.preparation_commands(onboard, agency, selected, state), selected)
            self.assertIn("old", old.read_text(encoding="utf-8"))
            selected.write_text("{}", encoding="utf-8")
            with self.assertRaises(ValueError):
                adoption.preparation_commands(onboard, agency, selected, state)

    def setUp(self):
        self.old = {"test_commands": [["pytest"]], "native_qa": {"install_root": "old",
            "builds": {"windows": {"deployment": {"kind": "windows", "config": {"vm": {"disk": "old"}}},
                "guest_build": {"platform": "windows", "name": "special", "vm": {"disk": "build"},
                                "contract": {"command": ["build"], "output": "app.exe"}}}}}}
        self.registration = {"vm": {"disk": "interactive"}}
        self.new = copy.deepcopy(self.old)
        self.new["native_qa"]["install_root"] = "new"
        self.new["native_qa"]["builds"]["windows"]["deployment"]["config"]["vm"] = self.registration["vm"]

    def test_separate_build_and_deployment(self):
        guest = preprofile_binding.validate_change(self.old, self.new, Path("new"), self.registration)
        recipe = self.new["native_qa"]["builds"]["windows"]
        self.assertEqual(onboard.bind_desktop_recipe(recipe, self.registration)["guest_build"], guest)

    def test_reject_scope_or_stale_deployment(self):
        with self.assertRaises(ValueError):
            onboard.bind_desktop_recipe(self.old["native_qa"]["builds"]["windows"], self.registration)
        for group in ("commands", "contract"):
            changed = copy.deepcopy(self.new)
            if group == "commands":
                changed["test_commands"] = [["other"]]
            else:
                changed["native_qa"]["builds"]["windows"]["guest_build"]["contract"]["output"] = "other"
            with self.assertRaises(ValueError):
                preprofile_binding.validate_change(self.old, changed, Path("new"), self.registration)

    def test_separate_build_vm_requires_reviewed_identity(self):
        changed = copy.deepcopy(self.new)
        vm = {"disk": "reviewed-build"}
        changed["native_qa"]["builds"]["windows"]["guest_build"]["vm"] = vm
        with self.assertRaises(ValueError):
            preprofile_binding.validate_change(self.old, changed, Path("new"), self.registration)
        with self.assertRaises(ValueError):
            preprofile_binding.validate_change(self.old, changed, Path("new"), self.registration, "wrong")
        guest = preprofile_binding.validate_change(self.old, changed, Path("new"), self.registration, digest(vm))
        self.assertEqual(guest["vm"], vm)
        changed["native_qa"]["builds"]["windows"]["guest_build"]["contract"]["output"] = "changed.exe"
        with self.assertRaises(ValueError):
            preprofile_binding.validate_change(self.old, changed, Path("new"), self.registration, digest(vm))

    def test_common_template(self):
        recipe = {"deployment": {"kind": "windows"}, "guest_build": {"name": "common"}}
        bound = onboard.bind_desktop_recipe(recipe, self.registration)
        self.assertEqual(bound["guest_build"]["vm"], self.registration["vm"])
