import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_qa import pinned_media
from native_qa.mac_build import archive_source


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class PinnedMediaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.source = self.root / "candidate"
        self.source.mkdir()
        (self.source / "build.py").write_text("print('candidate')", encoding="utf-8")
        self.pin = self.root / "kernel"
        self.pin.write_bytes(b"pinned kernel")
        self.files = {"build.py": digest(self.source / "build.py")}
        self.recipe = {"guest_build": {"platform": "linux", "contract": {}},
                       "pinned_inputs": {"boot/kernel": {"path": str(self.pin), "sha256": digest(self.pin)}}}
        owner = self

        class Build:
            root = owner.root / "native-qa" / "builds"
            calls = 0

            def resolve(self, candidate, recipe, source=None, files=None, stop=lambda: False):
                self.calls += 1
                owner.assertEqual(files["build.py"], owner.files["build.py"])
                owner.assertEqual(files["__sqa_pinned/boot/kernel"], digest(owner.pin))
                owner.assertEqual(digest(source / "__sqa_pinned/boot/kernel"), digest(owner.pin))
                archive = owner.root / "transport.zip"
                archive_source(source, archive)
                with zipfile.ZipFile(archive) as zipped:
                    owner.assertEqual(zipped.read("__sqa_pinned/boot/kernel"), owner.pin.read_bytes())
                return files

        self.build = Build()

    def test_stages_pinned_bytes_without_changing_candidate(self):
        result = pinned_media.resolve(self.build, {"id": "candidate"}, self.recipe, self.source, self.files)
        self.assertIn("__sqa_pinned/boot/kernel", result)
        self.assertFalse((self.source / "__sqa_pinned").exists())
        self.assertEqual(self.build.calls, 1)
        self.assertFalse(any(self.build.root.parent.glob("pinned-media-*")))

    def test_changed_pin_and_candidate_fail_before_build(self):
        self.pin.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            pinned_media.resolve(self.build, {}, self.recipe, self.source, self.files)
        self.assertEqual(self.build.calls, 0)
        self.pin.write_bytes(b"pinned kernel")
        (self.source / "build.py").write_text("changed")
        with self.assertRaises(ValueError):
            pinned_media.resolve(self.build, {}, self.recipe, self.source, self.files)
        self.assertEqual(self.build.calls, 0)

    def test_paths_and_namespace_are_fail_closed(self):
        for name in ("../kernel", "/kernel", "boot//kernel", "boot/./kernel", "boot"):
            pins = dict(self.recipe["pinned_inputs"])
            pins[name] = {"path": str(self.pin), "sha256": digest(self.pin)}
            with self.assertRaises(ValueError):
                pinned_media.inputs(dict(self.recipe, pinned_inputs=pins))
        with self.assertRaises(ValueError):
            pinned_media.resolve(self.build, {}, self.recipe, self.source, {"__SQA_PINNED/x": "a" * 64})
        self.assertEqual(self.build.calls, 0)
