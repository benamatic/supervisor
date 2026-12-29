"""Build immutable Windows bases with the offline WinPE restore."""
import json
from pathlib import Path
import time
import uuid

from .build import sha
from .contracts import digest
from .enrollment import private_directory, save
from .setup import HERE, MANIFEST, download, run
from . import qemu

RECIPE = HERE / "windows_image"
PIN = MANIFEST["windows_image"]


def resource(root, name, url, checksum, supplied=None):
    path = supplied.resolve(strict=True) if supplied else root / "windows-resources" / name
    if path.is_file() and sha(path) == checksum:
        return path
    if supplied:
        raise ValueError("Supplied " + name + " checksum differs")
    path.parent.mkdir(parents=True, exist_ok=True)
    download(url, path, "sha256", checksum)
    return path


def resources(root, virtio=None):
    return (resource(root, "virtio-win.iso", PIN["virtio_url"], PIN["virtio_sha256"], virtio),
            resource(root, "python.zip", PIN["python_url"], PIN["python_sha256"]))


def _identity(files, pins, iso_sha, spec, index):
    return digest({"files": files, "bootstrap": sha(HERE / "guest_agent_bootstrap.ps1"),
                   "pins": pins, "iso": iso_sha, "qemu": spec, "image_index": index})


def _base_pins():
    return {k: v for k, v in PIN.items() if not k.startswith("python_")}


def recipe_identity(iso_sha, spec, index=1):
    from .windows_wim import writer_pin
    files = {p.name: sha(p) for p in RECIPE.iterdir() if p.is_file() and p.name != "legacy.json"}
    files["windows_wim.py"] = sha(HERE / "windows_wim.py")
    return _identity(files, dict(_base_pins(), writer=writer_pin()), iso_sha, spec, index)


def legacy_identities(iso_sha, spec, index):
    # Preserve exact recipe matching for both generations of published Packer disks.
    prior = json.loads((RECIPE / "legacy.json").read_bytes())
    for pins in (_base_pins(), PIN):
        yield _identity(prior["files"], {**pins, **prior["pins"]}, iso_sha, spec, index)


def cached(root, iso_sha, spec, index):
    identities = (recipe_identity(iso_sha, spec, index), *legacy_identities(iso_sha, spec, index))
    for identity in identities:
        folder = root / "windows-base" / identity
        receipt = folder / "base.json"
        if not receipt.is_file():
            continue
        data = json.loads(receipt.read_bytes())
        disk = Path(data["disk"]).resolve(strict=True)
        if (data["identity"] != identity or data["qemu"] != spec or not disk.is_file()
                or not disk.is_relative_to(folder.resolve()) or disk.suffix.lower() != ".qcow2"):
            raise ValueError("Windows base receipt does not match the selected installation.")
        return data
    return None


def install_base(root, args, virtio, notify=lambda label: None):
    """Return an integrity-checked existing base or atomically publish a new WIM restore."""
    from .locking import try_lock
    spec = qemu.toolchain(args.qemu_root)
    selection = args.windows_install_sha256, spec, args.windows_image_index
    identity = recipe_identity(*selection)
    folder = root / "windows-base" / identity
    private_directory(folder)
    lock = try_lock(folder / "build.lock")
    if not lock:
        raise ValueError("This Windows image is already being prepared.")
    with lock:
        old = cached(root, *selection)
        if old:
            if sha(Path(old["disk"])) != old["sha256"]:
                raise ValueError("Published Windows base changed. Inspect the cached image.")
            return old
        if spec["accel"] != "whpx":
            raise ValueError("Windows image setup requires WHPX")
        return _publish(root, args, virtio, spec, folder, notify)


def _publish(root, args, virtio, spec, folder, notify):
    from .windows_wim import restore
    started = time.monotonic()
    if sha(args.windows_install_iso) != args.windows_install_sha256:
        raise ValueError("Windows installation media checksum differs")
    if sha(virtio) != PIN["virtio_sha256"]:
        raise ValueError("Virtio media checksum differs")
    stage = folder / ("attempt-" + uuid.uuid4().hex)
    private_directory(stage)
    disk, checksum, timings = restore(root, stage, args, spec, virtio, notify)
    stat = disk.stat()
    result = {"identity": folder.name, "disk": str(disk), "sha256": checksum,
              "stamp": [stat.st_size, stat.st_mtime_ns, stat.st_ino],
              "seconds": round(time.monotonic() - started, 3), "timings": timings,
              "builder": "wim", "qemu": spec}
    save(folder / "base.json", result)
    return result


def previous_setup_inputs(observed):
    """Match the pre-WIM builder only, preserving every guest, hardware and enrollment pin."""
    old = json.loads((RECIPE / "legacy.json").read_bytes())
    files = []
    for name, checksum in observed["files"]:
        if name == "windows_wim.py":
            continue
        if name.startswith("windows_image/"):
            continue
        if name == "tools/native_companion.py":
            files.extend(("windows_image/" + k, v) for k, v in sorted(old["files"].items()))
        files.append((name, old["base_module"] if name == "windows_base.py" else checksum))
    manifest = observed["manifest"]
    pins = {**manifest["windows_image"], **old["pins"]}
    return dict(observed, files=files, manifest=dict(manifest, windows_image=pins))
