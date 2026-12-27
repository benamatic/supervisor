"""Provision explicitly pinned BIOS-bootable recovery media for an owned manager."""
import hashlib
import os
import shutil
from pathlib import Path
import struct
import tempfile

from . import contracts as c


def inspect_iso(path):
    path = Path(path)
    size = path.stat().st_size
    if size % 2048 or size < 32 * 2048:
        raise ValueError("Recovery medium is not a sector-aligned ISO")
    with path.open("rb") as stream:
        catalog = None
        for sector in range(16, min(size // 2048, 80)):
            stream.seek(sector * 2048)
            descriptor = stream.read(2048)
            if descriptor[1:6] != b"CD001" or descriptor[6] != 1:
                raise ValueError("Invalid ISO volume descriptor")
            if descriptor[0] == 0 and descriptor[7:39].rstrip(b" \x00") == b"EL TORITO SPECIFICATION":
                catalog = struct.unpack_from("<I", descriptor, 71)[0]
                break
            if descriptor[0] == 255:
                break
        if catalog is None or not 0 < catalog < size // 2048:
            raise ValueError("Recovery medium lacks an El Torito boot catalog")
        stream.seek(catalog * 2048)
        entries = stream.read(64)
        validation = entries[:32]
        if (len(entries) != 64 or validation[0] != 1 or validation[1] != 0
                or validation[30:32] != b"\x55\xaa"
                or sum(struct.unpack("<16H", validation)) & 0xffff):
            raise ValueError("Recovery medium lacks a valid x86 BIOS boot catalog")
        entry = entries[32:64]
        count = struct.unpack_from("<H", entry, 6)[0]
        start = struct.unpack_from("<I", entry, 8)[0]
        if (entry[0] != 0x88 or entry[1] not in (0, 1, 2, 3, 4) or not count
                or not start or start * 2048 + count * 512 > size):
            raise ValueError("Recovery medium has no valid bootable BIOS entry")
    return {"bytes": size, "catalog_sector": catalog, "boot_sector": start,
            "boot_image_sectors": count, "platform": "x86-bios"}


def stage(root, source, expected_sha256):
    """Copy immutable bytes into the manager's content-addressed media store."""
    expected = c.sha(expected_sha256)
    root = Path(root).resolve(strict=True)
    if not (root / "native.sqlite").is_file():
        raise ValueError("An existing native QA manager root is required")
    source = Path(source).resolve(strict=True)
    if not source.is_file():
        raise ValueError("Recovery medium must be a regular file")
    inspect_iso(source)
    if shutil.disk_usage(root).free < source.stat().st_size + 16 * 1024**2:
        raise ValueError("Insufficient space to stage recovery medium")
    folder = root / "recovery-media"
    folder.mkdir(exist_ok=True)
    if folder.resolve(strict=True) != folder:
        raise ValueError("Recovery media directory is linked")
    target = folder / (expected + ".iso")
    def check(path):
        if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError("Recovery medium must be an unlinked regular file")
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024**2), b""):
                digest.update(chunk)
        if digest.hexdigest() != expected:
            raise ValueError("Recovery medium checksum differs")
        return inspect_iso(path)
    if target.exists():
        return {"path": str(target), "sha256": expected, **check(target)}
    # Stage beside the destination. A hard link publishes without replacing
    # another operator's file; remove the temporary link immediately.
    fd, name = tempfile.mkstemp(prefix=".media-", dir=folder)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as out, source.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024**2), b""):
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        info = check(temporary)
        try:
            os.link(temporary, target)
        except FileExistsError:
            return {"path": str(target), "sha256": expected, **check(target)}
        temporary.unlink()
        return {"path": str(target), "sha256": expected, **info}
    finally:
        temporary.unlink(missing_ok=True)
