import hashlib
import io
import json
from pathlib import Path
import struct
import sys
import unittest
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_qa import archive_reader as reader

try:
    import cryptography
    CRYPTO = cryptography.__version__ == "51.0.1"
except ImportError:
    CRYPTO = False


class BytesReader:
    def __init__(self, raw):
        self.raw = raw

    def read_at(self, offset, length):
        if offset + length > len(self.raw):
            raise ValueError("Truncated fixture")
        return self.raw[offset:offset+length]


class ArchiveGeometryTests(unittest.TestCase):
    def test_registered_windows_geometry_fits_manifest_bound(self):
        count = (64 * 1024**3) // reader.CHUNK
        entry = json.dumps({"compressed_bytes": reader.CHUNK + 1040, "sha256": "f" * 64})
        self.assertGreaterEqual(reader.MAX_CHUNKS, count)
        self.assertGreater(reader.MAX_MANIFEST, count * (len(entry) + 2) + 1024)


def fixture():
    key, salt = bytes(range(32)), bytes(reversed(range(32)))
    chunks = [bytes(reader.CHUNK), bytes(range(256)) * (reader.CHUNK // 256)]
    logical = hashlib.sha256(b"".join(chunks)).hexdigest()
    cipher = reader.cipher_for(key, salt)
    entries = [{"compressed_bytes": len(zlib.compress(chunk)) + 16,
                "sha256": hashlib.sha256(chunk).hexdigest()} for chunk in chunks]
    manifest = json.dumps({"version": 1, "logical_bytes": 2 * reader.CHUNK, "logical_sha256": logical,
                           "chunk_bytes": reader.CHUNK, "chunks": entries}, sort_keys=True).encode()
    encrypted = cipher.encrypt(bytes(12), manifest, reader.MAGIC + salt)
    payload = b""
    for index, chunk in enumerate(chunks):
        aad = reader.MAGIC + salt + index.to_bytes(8, "big") + bytes.fromhex(entries[index]["sha256"])
        payload += cipher.encrypt((index + 1).to_bytes(12, "big"), zlib.compress(chunk), aad)
    return struct.pack(">16sII32s", reader.MAGIC, len(encrypted), 0, salt) + encrypted + payload, key, logical


@unittest.skipUnless(CRYPTO, "Pinned native cryptography runtime is unavailable")
class ArchiveReaderTests(unittest.TestCase):
    def test_authenticated_complete_decode(self):
        raw, key, logical = fixture()
        result = reader.decode(BytesReader(raw), 2 * reader.CHUNK, logical, key)
        self.assertEqual(result["logical_sha256"], logical)
        self.assertNotIn(bytes(range(256)), raw)
        with self.assertRaisesRegex(ValueError, "manifest authentication"):
            reader.decode(BytesReader(raw), 2 * reader.CHUNK, logical, bytes(32))
        with self.assertRaisesRegex(ValueError, "chunk authentication"):
            reader.decode(BytesReader(raw[:-1] + bytes([raw[-1] ^ 1])), 2 * reader.CHUNK, logical, key)
        with self.assertRaisesRegex(ValueError, "does not describe"):
            reader.decode(BytesReader(raw), 2 * reader.CHUNK, "a" * 64, key)


if __name__ == "__main__":
    unittest.main()
