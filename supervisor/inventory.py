"""Read-only checks for pinned toolchain inventories and safe paths."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path, PurePosixPath
import stat
from contextlib import contextmanager
from contextvars import ContextVar

_measurement = ContextVar("inventory_measurement", default=None)


@contextmanager
def measure():
    counters = {}
    token = _measurement.set(counters)
    try:
        yield counters
    finally:
        _measurement.reset(token)


def count(name, value=1):
    counters = _measurement.get()
    if counters is not None:
        counters[name] = counters.get(name, 0) + value


def materialize(source, destination):
    """Create an independent copy, using filesystem copy-on-write where supported."""
    source, destination = Path(source), Path(destination)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        created = False
        try:
            import fcntl
            with source.open("rb") as src, destination.open("xb") as dst:
                created = True
                fcntl.ioctl(dst.fileno(), 0x40049409, src.fileno())  # Linux FICLONE
            shutil.copystat(source, destination)
            count("files_cloned")
            return True
        except (ImportError, OSError):
            if created:
                destination.unlink(missing_ok=True)
            elif destination.exists():
                raise FileExistsError(destination)
    shutil.copy2(source, destination)
    count("files_copied")
    count("bytes_copied", destination.stat().st_size)
    return False


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        count("files_hashed")
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            count("bytes_hashed", len(chunk))
            h.update(chunk)
    return h.hexdigest()


def matches_file(path, expected):
    """Compare a regular file or an expected absence to its inventory digest."""
    if expected is None:
        return not path.exists()
    return path.is_file() and sha(path) == expected


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")


def verify_plain_tree(root):
    """Reject links before trusted use; return the observed file count and logical bytes."""
    todo = [Path(root)]
    hardlinks = {}
    files = size = 0
    while todo:
        path = todo.pop()
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("Tree contains a link or reparse point")
        if stat.S_ISDIR(info.st_mode):
            with os.scandir(path) as entries:
                todo.extend(Path(entry.path) for entry in entries)
        else:
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("Tree contains a special file")
            files += 1
            size += info.st_size
            if info.st_nlink > 1:
                key = (info.st_dev, info.st_ino)
                count, total = hardlinks.get(key, (0, info.st_nlink))
                if not info.st_ino or total != info.st_nlink:
                    raise ValueError("Tree contains an unverifiable hard link")
                hardlinks[key] = (count + 1, total)
    if any(count != total for count, total in hardlinks.values()):
        raise ValueError("Tree contains a hard link outside its boundary")
    return files, size


def verify_inventory(root, manifest, expected_sha256):
    root, manifest = Path(root).resolve(strict=True), Path(manifest).resolve(strict=True)
    if not root.is_dir() or sha(manifest) != expected_sha256:
        raise ValueError("Tool inventory is not pinned")
    verify_plain_tree(root)
    expected = read(manifest)
    actual = {}
    for path in root.rglob("*"):
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise ValueError("Tool inventory contains a link")
        if path.is_file():
            actual[path.relative_to(root).as_posix()] = sha(path)
    if not isinstance(expected, dict) or not actual or actual != expected:
        raise ValueError("Tool inventory differs from the pinned manifest")
    return root


def relative_file(root: Path, name: str) -> Path:
    p = PurePosixPath(name)
    if not name or p.is_absolute() or ".." in p.parts or "\\" in name or ":" in name:
        raise ValueError(f"Unsafe path {name!r}")
    target = root.joinpath(*p.parts)
    if target.is_symlink() or not target.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"Path escapes root {name!r}")
    return target
