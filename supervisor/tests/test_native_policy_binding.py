import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "supervisor"))
spec = importlib.util.spec_from_file_location("bind_execution", ROOT / "tools/bind_execution.py")
binding = importlib.util.module_from_spec(spec)
spec.loader.exec_module(binding)


class NativePolicyBindingTest(unittest.TestCase):
    def test_approved_native_checks_only(self):
        from native_qa import binding as native_binding
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            profile, plan = Path(tmp) / "profile.json", Path(tmp) / "plan.json"
            profile.write_text(json.dumps({"test_commands": [], "validation_commands": []}))
            check = {"id": "storage", "platform": "linux", "requirements": ["R1"],
                     "paths": ["vm_manager.py"], "guest_job": {"approved": True}}
            plan.write_text(json.dumps({"guest_acceptance": {"R1": "linux"}, "native_checks": [check],
                "checks": {"R1": {"blocked": "provider missing"}}, "acceptance_prerequisites": {
                    "R1": {"kind": "provider", "platform": "linux", "reason": "provider missing"}}}))
            cfg = {"_config_path": str(profile), "approved_plan": {"path": str(plan)},
                   "test_commands": [], "validation_commands": []}
            api = SimpleNamespace(load_json=lambda p: json.loads(p.read_text()))
            data = dict(cfg, native_qa={"builds": {"linux": {}}, "checks": [check]})
            self.assertEqual(native_binding.candidate(api, cfg, data)["native_qa"]["checks"], [check])
            data["native_qa"]["checks"] = [dict(check, id="unapproved")]
            with self.assertRaises(ValueError):
                native_binding.candidate(api, cfg, data)

    def test_only_approved_provider_is_added(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / "profile.json"
            plan = Path(tmp) / "plan.json"
            profile.write_text(json.dumps({"test_commands": [], "validation_commands": []}))
            plan.write_text(json.dumps({
                "guest_acceptance": {"R1": "linux"},
                "desktop_scope": {"allowed": ["linux"], "target": "linux"},
                "checks": {"R1": {"blocked": "provider missing"}},
                "acceptance_prerequisites": {
                    "R1": {"kind": "provider", "platform": "linux", "reason": "provider missing"}}}))
            cfg = {"_config_path": str(profile), "approved_plan": {"path": str(plan)},
                   "test_commands": [], "validation_commands": []}
            incoming = {"desktop_scope": {"allowed": ["linux"], "target": "linux"},
                        "builds": {"linux": {}}, "checks": []}
            result = binding.bind_native_policy(cfg, json.loads(profile.read_text()), incoming)
            self.assertEqual(result["native_qa"]["guest_acceptance"], {"R1": "linux"})
            incoming["builds"]["windows"] = {}
            with self.assertRaises(ValueError):
                binding.bind_native_policy(cfg, json.loads(profile.read_text()), incoming)
