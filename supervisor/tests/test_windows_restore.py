"""Windows restore, publication and compatibility controls without booting guests."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from native_qa import onboard_image, quick_setup, windows_base as base, windows_wim as wim


class WindowsRestore(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.spec = dict(root="example", accel="whpx")
        self.args = SimpleNamespace(windows_install_sha256=onboard_image.WINDOWS_HASH,
                                    windows_image_index=2, qemu_root="example")

    def test_old_and_new_bases_survive_missing_media(self):
        key = self.args.windows_install_sha256
        versions = [*base.legacy_identities(key, self.spec, 2), base.recipe_identity(key, self.spec, 2)]
        for identity in versions:
            with self.subTest(identity=identity):
                folder = self.root / "windows-base" / identity
                folder.mkdir(parents=True, exist_ok=True)
                disk = folder / "base.qcow2"
                disk.write_bytes(b"clean")
                stamp = base.sha(disk)
                (folder / "base.json").write_text(json.dumps(dict(identity=identity, sha256=stamp,
                                                                disk=str(disk), qemu=self.spec)))
                self.assertEqual(onboard_image.cached_windows_base(self.root, self.spec), (disk, stamp))
                self.assertIsNone(base.cached(self.root, key, self.spec, 1))
                self.assertIsNone(base.cached(self.root, "a" * 64, self.spec, 2))
                with patch.object(base.qemu, "toolchain", return_value=self.spec), patch.object(base, "private_directory", side_effect=lambda path: path.mkdir(parents=True, exist_ok=True)), \
                        patch.object(wim, "restore", side_effect=AssertionError("unexpected rebuild")):
                    self.assertEqual(base.install_base(self.root, self.args, None)["disk"], str(disk))
                    disk.write_bytes(b"corrupt")
                    with self.assertRaisesRegex(ValueError, "changed"):
                        base.install_base(self.root, self.args, None)
                (folder / "base.json").unlink()

    def test_failed_seal_does_not_publish(self):
        self.args.windows_install_iso = self.root / "empty.iso"
        self.args.windows_install_iso.touch()
        self.args.windows_install_sha256 = base.sha(self.args.windows_install_iso)
        with patch.object(base.qemu, "toolchain", return_value=self.spec), patch.object(base, "private_directory",
                side_effect=lambda path: path.mkdir(parents=True, exist_ok=True)), \
                patch.dict(base.PIN, virtio_sha256=self.args.windows_install_sha256), \
                patch.object(wim, "restore", side_effect=ValueError("clock")):
            with self.assertRaisesRegex(ValueError, "clock"):
                base.install_base(self.root, self.args, self.args.windows_install_iso)
        self.assertFalse(list(self.root.rglob("base.json")))

    def test_clock_and_zone_must_both_match(self):
        for zone, drift, valid in (("UTC", 0, True), ("UTC", 28800, False), ("Pacific Standard Time", 0, False)):
            agent = Mock()
            agent.execute.return_value = zone
            agent.call.return_value = (100000 + drift) * 10**9
            with patch.object(wim.time, "time", return_value=100000):
                if valid:
                    self.assertEqual(wim.sync_clock(agent), 0)
                else:
                    with self.assertRaisesRegex(ValueError, "synchronized"):
                        wim.sync_clock(agent)
            self.assertEqual(agent.execute.call_args_list[0].args[1], ["/s", "UTC"])
            self.assertEqual(agent.call.call_args_list[0].args[0], "guest-set-time")

    def test_quick_setup_registers_exact_published_disk(self):
        payload = dict(media="example.iso", index=2, qemu="example")
        with patch.object(base, "resources", return_value=(Path("driver.iso"), None)), \
                patch.object(base, "install_base", return_value=dict(disk="new.qcow2", sha256="a"*64)):
            quick_setup.windows_base(self.root, payload, Mock())
        self.assertEqual(payload["media"], "new.qcow2")
        self.assertEqual(payload["expected_base"], "a"*64)
