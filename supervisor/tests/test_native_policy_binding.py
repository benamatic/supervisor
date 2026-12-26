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
