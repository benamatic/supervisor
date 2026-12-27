import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from native_qa import integration


class NativeGateInventoryTests(unittest.TestCase):
    def test_tracks_transitive_resources_and_ignores_generated_caches(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "capacity.py").write_text("first")
            with patch.object(integration, "__file__", str(root / "integration.py")):
                before = integration.gate_identity({})
                (root / "__pycache__").mkdir()
                (root / "__pycache__/capacity.pyc").write_bytes(b"cache")
                self.assertEqual(before, integration.gate_identity({}))
                (root / "capacity.py").write_text("second")
                self.assertNotEqual(before, integration.gate_identity({}))
