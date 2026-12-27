import hashlib
from pathlib import Path
import struct
import tempfile
import unittest
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from native_qa.media import inspect_iso, stage


def fixture():
    image = bytearray(40 * 2048)
    descriptor = memoryview(image)[16 * 2048:17 * 2048]
    descriptor[:7] = b"\x00CD001\x01"
    descriptor[7:30] = b"EL TORITO SPECIFICATION"
    struct.pack_into("<I", descriptor, 71, 20)
    catalog = memoryview(image)[20 * 2048:21 * 2048]
    catalog[0] = 1
    catalog[30:32] = b"\x55\xaa"
    checksum = (-sum(struct.unpack("<16H", catalog[:32]))) & 0xffff
    struct.pack_into("<H", catalog, 28, checksum)
    catalog[32] = 0x88
    struct.pack_into("<H", catalog, 38, 4)
    struct.pack_into("<I", catalog, 40, 21)
    return image


class MediaTests(unittest.TestCase):
    def test_stage_pinned_and_reject_corrupt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "native.sqlite").touch()
            source = root / "input.iso"
            source.write_bytes(fixture())
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            self.assertEqual(inspect_iso(source)["platform"], "x86-bios")
            with self.assertRaises(ValueError):
                stage(root, source, "0" * 64)
            result = stage(root, source, digest)
            self.assertEqual(Path(result["path"]).read_bytes(), source.read_bytes())
            self.assertEqual(stage(root, source, digest), result)
            bad = fixture()
            bad[20 * 2048 + 30] = 0
            source.write_bytes(bad)
            with self.assertRaises(ValueError):
                inspect_iso(source)


if __name__ == "__main__":
    unittest.main()
