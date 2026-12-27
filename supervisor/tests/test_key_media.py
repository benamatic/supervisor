import hashlib
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_qa import key_media


class KeyMediaTests(unittest.TestCase):
    def test_unprotected_file_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp).resolve() / "unprotected"
            path.write_bytes(b"test")
            if os.name != "nt":
                path.chmod(0o644)
            with self.assertRaises(ValueError):
                key_media.private_permissions(path)

    def test_private_stage_bind_and_remove(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            key = root / "operator.key"
            workspace = root / "lease"
            workspace.mkdir()
            identity = key_media.create_key(key)
            media = key_media.stage(workspace, key, identity)
            self.assertEqual(media.stat().st_size, 512)
            self.assertEqual(hashlib.sha256(media.read_bytes()[:32]).hexdigest(), identity)
            with self.assertRaises(FileExistsError):
                key_media.stage(workspace, key, identity)
            with self.assertRaises(ValueError):
                key_media.verify(media, "0" * 64)
            key_media.remove(workspace, identity)
            self.assertFalse(media.exists())
            self.assertTrue(key.exists())

    def test_changed_key_or_medium_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            key = root / "operator.key"
            identity = key_media.create_key(key)
            workspace = root / "lease"
            workspace.mkdir()
            with self.assertRaises(ValueError):
                key_media.stage(workspace, key, "0" * 64)
            media = key_media.stage(workspace, key, identity)
            with media.open("r+b") as stream:
                stream.seek(511)
                stream.write(b"x")
            with self.assertRaises(ValueError):
                key_media.verify(media, identity)
            with self.assertRaises(ValueError):
                key_media.remove(workspace, identity)


if __name__ == "__main__":
    unittest.main()
