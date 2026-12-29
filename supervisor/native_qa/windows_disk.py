"""Import a trusted, powered-off Windows base without mounting it on the host."""
import json
import os
from pathlib import Path
import tempfile
import time

from . import qemu
from .build import sha
from .enrollment import private_directory, save
from .locking import try_lock
from .setup import run

FORMATS = {".vhd":"vpc", ".vhdx":"vhdx"}


def _stamp(path):
    st = path.stat()
    return st.st_size, st.st_mtime_ns, st.st_ino


def _check_source(img, source, fmt, work):
    info = json.loads(run([img, "info", "-f", fmt, "--output=json", source], timeout=30))
    if info.get("format") != fmt or info.get("backing-filename") or info.get("encrypted"):
        raise ValueError("Select an unencrypted, standalone Windows disk.")
    boot = work/"boot.bin"
    run([img, "dd", "-f", fmt, "-O", "raw", "if="+str(source), "of="+str(boot),
         "bs=4096", "count=2"], timeout=30)
    header = boot.read_bytes()
    if any(header[pos:pos+8]==b"EFI PART" for pos in (512,4096)):
        raise ValueError("This GPT disk needs a UEFI desktop. The current QEMU profile uses BIOS and has no virtual TPM.")
    if header[510:512] != b"\x55\xaa":
        raise ValueError("The disk has no BIOS boot signature. Select a prepared Windows system disk.")
    return info["virtual-size"]


def _cached(folder, source_hash, fmt):
    receipt = folder/"import.json"
    disk = folder/"base.qcow2"
    if not receipt.exists():
        return None
    data = json.loads(receipt.read_bytes())
    if data.get("source_sha256") != source_hash or data.get("format") != fmt:
        raise ValueError("The cached Windows disk receipt does not match this source.")
    if disk.is_symlink() or not disk.is_file() or sha(disk)!=data["sha256"]:
        raise ValueError("The cached Windows disk changed. Inspect " + str(folder))
    return disk, data["sha256"]


def import_disk(root, source, spec, notify):
    """The conversion cache is immutable. Enrollment only runs on new overlays."""
    started = time.monotonic()
    fmt = FORMATS[source.suffix.lower()]
    _, img = qemu.tools(spec)
    original = _stamp(source)
    notify("Identifying the prepared Windows disk", 15)
    source_hash = sha(source)
    folder = root/"windows-imports"/(fmt+"-"+source_hash)
    private_directory(folder)
    lock = try_lock(folder/"import.lock")
    if not lock:
        raise ValueError("This Windows disk is already being imported.")
    with lock, tempfile.TemporaryDirectory(dir=folder) as tmp:
        notify("Checking disk format and boot compatibility", 25)
        work = Path(tmp)
        size = _check_source(img, source, fmt, work)
        hit = _cached(folder, source_hash, fmt)
        if _stamp(source) != original:
            raise ValueError("The source disk changed. Shut down its VM and retry.")
        if hit:
            notify("Reusing verified Windows base", 60)
            return hit
        target = work/"base.qcow2"
        notify("Converting the Windows disk to QCOW2", 32)
        tick = time.monotonic()
        run([img, "convert", "-m", "8", "-f", fmt, "-O", "qcow2", source, target], timeout=1800)
        conversion = time.monotonic()-tick
        notify("Checking QCOW2 integrity and comparing disk contents", 52)
        run([img, "check", "-f", "qcow2", target], timeout=600)
        run([img, "compare", "-f", fmt, "-F", "qcow2", source, target], timeout=1800)
        digest = sha(target)
        if _stamp(source)!=original:
            raise ValueError("The source disk changed during import. Shut down its VM and retry.")
        disk = folder/"base.qcow2"
        if disk.exists():
            raise ValueError("Incomplete import found. Inspect " + str(folder))
        os.rename(target, disk)
        save(folder/"import.json", dict(source_sha256=source_hash, format=fmt, virtual_size=size,
             sha256=digest, conversion_seconds=round(conversion,3), seconds=round(time.monotonic()-started,3)))
        notify("Verified Windows base ready for enrollment", 62)
        return disk, digest
