"""Independent physical store checks on bounded encrypted fixture objects."""
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_qa import store_verifier as verifier, archive_reader

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    CRYPTO = True
except ImportError:
    CRYPTO = False


class Node:
    filetype = stat.S_IFREG
    def __init__(self, data, inode=1):
        self.data, self.inum, self.size = data, inode, len(data)
    def open(self): return io.BytesIO(self.data)
    def dataruns(self): return [(self.inum, 1)]


class Directory:
    filetype = stat.S_IFDIR
    def __init__(self, entries): self.entries = entries
    def iterdir(self):
        for name, node in self.entries.items():
            node.filename = name
            yield node


class FS:
    def __init__(self, catalog, entries):
        self.catalog, self.entries = Node(catalog), entries
    def get(self, path):
        if path == "repo/catalog.sqlite": return self.catalog
        if path == "repo/objects": return Directory(self.entries)
        raise FileNotFoundError(path)


@unittest.skipUnless(CRYPTO, "Pinned cryptography runtime unavailable")
class PhysicalStoreTests(unittest.TestCase):
    def setUp(self):
        self.key = bytes(range(32))
        self.x, self.y = b"x" * archive_reader.CHUNK, b"y" * archive_reader.CHUNK
        self.hx, self.hy = (hashlib.sha256(x).hexdigest() for x in (self.x, self.y))
        def seal(data, aad):
            nonce = os.urandom(12)
            return nonce + AESGCM(self.key).encrypt(nonce, data, aad)
        self.seal = seal
        self.xnode = Node(seal(b"C" + zlib.compress(self.x), self.hx.encode()), 10)
        self.ynode = Node(seal(b"C" + zlib.compress(self.y), self.hy.encode()), 11)
        def manifest(ident, job, data, hashes, parent=None, count=0, stored=0):
            return dict(version=1, id=ident, job=job, state="complete", parent=parent, machine="machine",
                disk="disk", chunk_size=archive_reader.CHUNK, size=len(data), sha256=hashlib.sha256(data).hexdigest(),
                ranges=[dict(hash=h, size=archive_reader.CHUNK, offset=i*archive_reader.CHUNK)
                        for i,h in enumerate(hashes)], new_objects=count, stored_bytes=stored)
        self.a = manifest("a", "job-a", self.x+self.x, [self.hx,self.hx])
        self.b = manifest("b", "job-b", self.x+self.y, [self.hx,self.hy], "a", 1, self.ynode.size)
        def catalog(manifests):
            db = sqlite3.connect(":memory:")
            db.executescript("CREATE TABLE settings(id INTEGER PRIMARY KEY,value BLOB);"
                "CREATE TABLE checkpoints(id TEXT PRIMARY KEY,payload BLOB);"
                "CREATE TABLE jobs(id TEXT PRIMARY KEY,request TEXT,checkpoint TEXT);")
            db.execute("INSERT INTO settings VALUES(1,?)", (seal(b"snapshot-v1", b"repository-key"),))
            for m in manifests:
                db.execute("INSERT INTO checkpoints VALUES(?,?)", (m["id"], seal(json.dumps(m).encode(), b"manifest:"+m["id"].encode())))
                db.execute("INSERT INTO jobs VALUES(?,?,?)", (m["job"], "request", m["id"]))
            db.commit()
            data = db.serialize()
            db.close()
            return data
        self.fa = FS(catalog([self.a]), {self.hx:self.xnode})
        self.fb = FS(catalog([self.a,self.b]), {self.hx:self.xnode,self.hy:self.ynode})
        self.indexes = [bytes.fromhex(self.hx)*2, bytes.fromhex(self.hx+self.hy)]
        self.expected = [dict(logical_bytes=m["size"], logical_sha256=m["sha256"]) for m in (self.a,self.b)]
        self.layout = dict(path="repo", parent_job="job-a", child_job="job-b")

    def verify(self):
        return verifier.verify_filesystems(self.fa,self.fb,self.layout,self.key,self.indexes,self.expected)

    def test_actual_encrypted_objects_and_catalog(self):
        result = self.verify()
        self.assertEqual((result["reused_chunks"], result["new_chunks"], result["reused_objects"],
                          result["new_objects"], result["new_stored_bytes"]), (1,1,1,1,self.ynode.size))
        self.ynode.data = self.ynode.data[:-1] + bytes([self.ynode.data[-1]^1])
        with self.assertRaisesRegex(ValueError, "authentication"):
            self.verify()

    def test_corrupt_catalog_and_replaced_parent_are_rejected(self):
        self.fb.catalog.data = b"bad sqlite"
        self.fb.catalog.size = len(self.fb.catalog.data)
        with self.assertRaisesRegex(ValueError, "SQLite header"):
            self.verify()
        self.setUp()
        self.fb.entries[self.hx] = Node(self.seal(b"C"+zlib.compress(self.x), self.hx.encode()), 12)
        with self.assertRaisesRegex(ValueError, "replaced"):
            self.verify()

    def test_checkpointed_wal_catalog_is_read_without_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "catalog.sqlite"
            path.write_bytes(self.fb.catalog.data)
            db = sqlite3.connect(path)
            self.assertEqual(db.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
            db.close()
            self.fb.catalog.data = path.read_bytes()
            self.fb.catalog.size = len(self.fb.catalog.data)
            self.assertEqual(self.fb.catalog.data[18:20], b"\x02\x02")
            self.assertEqual(self.verify()["new_objects"], 1)

    def test_bounded_catalog_reads_and_checkpoint_limit(self):
        class BoundedStream(io.BytesIO):
            def read(self, size=-1):
                if not 0 <= size <= verifier.READ_BLOCK:
                    raise AssertionError("Unbounded filesystem read")
                return super().read(size)

        node = Node(bytes(verifier.READ_BLOCK + 7))
        node.open = lambda: BoundedStream(node.data)
        self.assertEqual(len(verifier.read_node(node, verifier.MAX_CATALOG)), node.size)
        with self.assertRaises(ValueError):
            verifier.read_node(node, node.size - 1)
        with patch.object(verifier, "MAX_CHECKPOINT", 1):
            with self.assertRaisesRegex(ValueError, "checkpoint"):
                self.verify()


if __name__ == "__main__":
    unittest.main()
