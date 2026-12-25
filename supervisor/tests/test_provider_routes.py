import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import engine_settings as settings


class ProviderRoutes(unittest.TestCase):
    def test_catalog_named_connection_and_native_alias(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "opencode-catalog.json").write_text(json.dumps({"example-provider": ["model"]}))
            registry = {"version": 1, "connections": {"work": {
                "engine": "opencode", "provider": "example-provider", "native_profile": "work",
                "environment": {"XDG_DATA_HOME": "WORK_DATA_HOME"}}}}
            self.assertEqual(settings.validate_connections(registry, root), registry)
            registry["connections"]["work"]["provider"] = "undiscovered"
            with self.assertRaises(ValueError):
                settings.validate_connections(registry, root)
        self.assertEqual(settings.native_provider_id("opencode", "microsoft-foundry"), "azure")
        self.assertEqual(settings.native_provider_id("claude", "microsoft-foundry"), "microsoft-foundry")
