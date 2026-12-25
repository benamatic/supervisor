import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_qa import image_activation as activation
from native_qa import console


class ActivationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / "capabilities.json"
        self.original = b'{"registered":{"windows":{"template":"old"}}}'
        self.path.write_bytes(self.original)
        self.new = {"registered": {"windows": {"template": "new"}}}

    def test_verified_selection_and_failed_replacement(self):
        def fail():
            raise ValueError("role verification failed")
        with self.assertRaises(ValueError):
            activation.activate(self.root, self.new, fail)
        self.assertEqual(self.path.read_bytes(), self.original)
        activation.activate(self.root, self.new, lambda: None)
        self.assertEqual(json.loads(self.path.read_text()), self.new)
        self.assertEqual(len(list((self.root / "image-activation-history").glob("*.json"))), 2)

    def test_interrupted_and_foreign_change(self):
        after = activation.encoded(self.new)
        record = {"id": "test", "before_sha256": activation.digest(self.original),
                  "after_sha256": activation.digest(after), "before_utf8": self.original.decode()}
        journal = self.root / "image-activation-pending.json"
        activation.replace(journal, activation.encoded(record))
        self.path.write_bytes(after)
        activation.recover(self.root)
        self.assertEqual(self.path.read_bytes(), self.original)
        activation.replace(journal, activation.encoded(record))
        self.path.write_bytes(b"external")
        with self.assertRaises(ValueError):
            activation.recover(self.root)
        self.assertEqual(self.path.read_bytes(), b"external")

    def test_saved_recipe_rejects_changed_source(self):
        source = {"platform": "windows", "managed_image": "image", "qemu_root": "qemu",
                  "guest_python_zip": "runtime", "guest_python_sha256": "a" * 64}
        catalog = self.root / "console-sources.json"
        catalog.write_text(json.dumps({"approved": source}), encoding="utf-8")
        request = {"platform": "windows", "source": "approved", "provision_timeout": 300}
        console._save_recipe(self.root, request)
        console._check_desired(self.root, console._recipe(self.root, request))
        source["managed_image"] = "different"
        catalog.write_text(json.dumps({"approved": source}), encoding="utf-8")
        with self.assertRaises(ValueError):
            console._check_desired(self.root, console._recipe(self.root, request))
