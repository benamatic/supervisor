"""The current distributable must install cleanly and exclude private QA trials."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[2]


class ReleaseTests(unittest.TestCase):
    def test_install_and_legacy_boundary(self):
        from tools import install_supervisor as installer
        inventory = installer.inventory(ROOT)
        self.assertEqual(inventory, installer.inventory(ROOT, use_manifest=False))
        self.assertIn("supervisor/qa_batch.py", inventory)
        self.assertIn("tools/qa_disk_reader.py", inventory)
        self.assertFalse(any("/tests/" in path or path.startswith("tools/qa_lab") for path in inventory))
        with TemporaryDirectory() as temp:
            dest = Path(temp) / "installation"
            version = installer.install(ROOT, dest)
            self.assertEqual(version, json.loads((ROOT / installer.MANIFEST).read_text())["version"])
            subprocess.run([sys.executable, "-B", str(dest / "supervisor.py"), "--help"],
                           capture_output=True, check=True, timeout=60)
            old = subprocess.run([sys.executable, "-B", str(ROOT / "tools/prepare.py"), "demo",
                                  "--workspace", str(Path(temp) / "old")], capture_output=True, text=True)
            self.assertNotEqual(old.returncode, 0)
            self.assertIn("pinned v0.3.x", old.stderr)
            self.assertFalse((Path(temp) / "old").exists())
