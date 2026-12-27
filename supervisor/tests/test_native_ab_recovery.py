"""Focused A/B transport and independently observed reference checks."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_qa import recovery_bridge as bridge
from native_qa.recovery import RecoveryOperation, immutable_identity


class NativeABTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_native_ab_requirement_requires_secondary_contract(self):
        with self.assertRaisesRegex(ValueError, "both retained captures"):
            bridge.contract({"requirements": ["SNAP-12:platform:windows"], "recovery": {}})

    def test_reference_counts_bind_authenticated_indexes_and_independent_observer(self):
        a, b = self.root / "a", self.root / "b"
        a.mkdir()
        b.mkdir()
        x, y, z = (hashlib.sha256(v).digest() for v in (b"x", b"y", b"z"))
        (a / "archive-chunks.bin").write_bytes(x + y + x)
        (b / "archive-chunks.bin").write_bytes(x + z + y)
        def host(folder, name):
            return {"logical_bytes": 3 * 65536, "snapshot_sha256": name * 64,
                    "chunk_index_sha256": hashlib.sha256((folder / "archive-chunks.bin").read_bytes()).hexdigest()}
        ha, hb = host(a, "a"), host(b, "b")
        receipt = {"verified_objects": True, "parent_snapshot_sha256": "a" * 64,
                   "snapshot_sha256": "b" * 64, "reused_chunks": 2, "new_chunks": 1, "new_stored_bytes": 123}
        path = self.root / "observer.json"
        manager = MagicMock()
        manager.describe.return_value = {"artifact": str(path)}
        def write():
            path.write_text(json.dumps({"results": [{"receipt": {"observer_isolation": "separate_principal",
                "stdout": json.dumps(receipt), "probe": {"stdout": "untrusted candidate output"}}}]}))
        write()
        self.assertEqual(bridge.reuse_observation(manager, "evidence", a, b, ha, hb), receipt)
        receipt["reused_chunks"] = 3
        write()
        with self.assertRaisesRegex(ValueError, "stored-reference"):
            bridge.reuse_observation(manager, "evidence", a, b, ha, hb)
        (b / "archive-chunks.bin").write_bytes(x + y + z)
        with self.assertRaisesRegex(ValueError, "chunk index"):
            bridge.reuse_observation(manager, "evidence", a, b, ha, hb)

    def test_real_owned_qcow_backing_is_bound_and_immutable(self):
        root = os.environ.get("SUPERVISOR_TEST_QEMU_ROOT")
        image = Path(root) / ("qemu-img.exe" if os.name == "nt" else "qemu-img") if root else shutil.which("qemu-img")
        if not image or not Path(image).is_file():
            self.skipTest("Pinned qemu-img unavailable")
        parent = self.root / "repository.qcow2"
        secondary = self.root / "secondary"
        secondary.mkdir()
        child = secondary / "repository.qcow2"
        def create(*args):
            subprocess.run([str(image), "create", "-f", "qcow2", *map(str, args)], check=True, capture_output=True)
        create(parent, "8M")
        create("-F", "qcow2", "-b", parent, child)
        op = RecoveryOperation.__new__(RecoveryOperation)
        op.secondary, op.workspace, op.repository = True, secondary, child
        op.contract = {"repository_bytes": 8 * 1024**2}
        identity = immutable_identity(parent)
        op.approval_record = lambda: {"parent_repository": {"identity": identity}}
        self.assertEqual(op.check_repository(image)["virtual-size"], 8 * 1024**2)
        with parent.open("ab") as f:
            f.write(b"changed")
        with self.assertRaisesRegex(ValueError, "backing differs"):
            op.check_repository(image)


if __name__ == "__main__":
    unittest.main()
