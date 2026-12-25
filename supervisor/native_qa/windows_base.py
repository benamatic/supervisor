"""Build immutable Windows bases with the pinned official Packer QEMU builder."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import time
import uuid
import zipfile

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


def packer_tool(root, cache=None):
    folder = cache.resolve() if cache else root / "packer"
    if not folder.exists():
        private_directory(folder)
    version = PIN["packer"]
    archive = folder / ("packer_" + version + "_windows_amd64.zip")
    if not archive.exists() or sha(archive) != PIN["packer_windows_amd64_sha256"]:
        download("https://releases.hashicorp.com/packer/" + version + "/" + archive.name,
                 archive, "sha256", PIN["packer_windows_amd64_sha256"])
    exe = folder / "packer.exe"
    with zipfile.ZipFile(archive) as z:
        binary = z.read("packer.exe")
    if not exe.exists() or exe.read_bytes() != binary:
        exe.write_bytes(binary)
    env = dict(os.environ, PACKER_PLUGIN_PATH=str(folder / "plugins"), CHECKPOINT_DISABLE="1",
               SDL_STDIO_REDIRECT="0", PACKER_NO_COLOR="1")
    # Debug logs can include communicator details and temporary credentials.
    env.pop("PACKER_LOG_PATH", None)
    env.pop("PACKER_LOG", None)
    actual = run([exe, "version"], env=env, timeout=30)
    if not actual.startswith("Packer v" + version):
        raise ValueError("Packer executable version differs")
    # Pin the official release archive. Some plugin versions are absent from
    # the GitHub release endpoint used by Packer's automatic installer.
    plugin_version = PIN["qemu_plugin"]
    plugin_archive = folder / ("packer-plugin-qemu_" + plugin_version + "_windows_amd64.zip")
    checksum = PIN["qemu_plugin_windows_amd64_sha256"]
    if not plugin_archive.exists() or sha(plugin_archive) != checksum:
        download("https://releases.hashicorp.com/packer-plugin-qemu/" + plugin_version + "/" +
                 plugin_archive.name, plugin_archive, "sha256", checksum)
    with zipfile.ZipFile(plugin_archive) as z:
        name = next(n for n in z.namelist() if n.startswith("packer-plugin-qemu_") and n.endswith(".exe"))
        binary = z.read(name)
    local = folder / name
    if not local.exists() or local.read_bytes() != binary:
        local.write_bytes(binary)
    plugin_root = folder / "plugins"
    if not any(p.is_file() and p.read_bytes() == binary
               for p in plugin_root.rglob("packer-plugin-qemu*.exe")):
        run([exe, "plugins", "install", "--path", local, "github.com/hashicorp/qemu"], env=env, timeout=120)
    return exe, env


def recipe_identity(iso_sha, spec, index=1):
    files = {p.name: sha(p) for p in sorted(RECIPE.iterdir()) if p.is_file()}
    base_pins = {k: v for k, v in PIN.items() if k not in ("python_url", "python_sha256", "python_exe_sha256")}
    return digest({"files": files, "bootstrap": sha(HERE / "guest_agent_bootstrap.ps1"),
                   "pins": base_pins, "iso": iso_sha, "qemu": spec, "image_index": index})


def install_base(root, args, virtio):
    """Never build into or replace an existing published image."""
    iso = args.windows_install_iso.resolve(strict=True)
    spec = qemu.toolchain(args.qemu_root)
    identity = recipe_identity(args.windows_install_sha256, spec, args.windows_image_index)
    folder = root / "windows-base" / identity
    receipt = folder / "base.json"
    if not receipt.exists():
        # Earlier receipts included the guest Python pin in the base identity.
        # Reuse only an exact match for the same effective recipe.
        files = {p.name: sha(p) for p in sorted(RECIPE.iterdir()) if p.is_file()}
        legacy = digest({"files": files, "bootstrap": sha(HERE / "guest_agent_bootstrap.ps1"),
                         "pins": PIN, "iso": args.windows_install_sha256, "qemu": spec,
                         "image_index": args.windows_image_index})
        prior = root / "windows-base" / legacy / "base.json"
        if prior.is_file():
            receipt = prior
    if receipt.exists():
        old = json.loads(receipt.read_text(encoding="utf-8"))
        disk = Path(old["disk"])
        stat = disk.stat()
        if (stat.st_size, stat.st_mtime_ns, stat.st_ino) == tuple(old["stamp"]):
            return old
        if sha(disk) != old["sha256"]:
            raise ValueError("Published Windows base changed; preserve it and inspect the receipt")
        return old
    if sha(iso) != args.windows_install_sha256:
        raise ValueError("Windows installation media checksum differs")
    if sha(virtio) != PIN["virtio_sha256"]:
        raise ValueError("Virtio media checksum differs")
    private_directory(folder)
    stage = folder / ("attempt-" + uuid.uuid4().hex)
    private_directory(stage)
    assets = stage / "sqa-assets"
    assets.mkdir()
    extracted = stage / "extracted"
    extracted.mkdir()
    # Windows tar uses libarchive and reads ISO9660 without mounting host media.
    run(["tar.exe", "-xf", virtio, "-C", extracted, "guest-agent/qemu-ga-x86_64.msi",
         "vioserial/2k25/amd64/vioser.inf", "vioserial/2k25/amd64/vioser.cat",
         "vioserial/2k25/amd64/vioser.sys"], timeout=120)
    (assets / "driver").mkdir()
    import shutil
    for name in ("vioser.inf", "vioser.cat", "vioser.sys"):
        shutil.copyfile(extracted / "vioserial/2k25/amd64" / name, assets / "driver" / name)
    shutil.copyfile(extracted / "guest-agent/qemu-ga-x86_64.msi", assets / "qemu-ga.msi")
    if sha(assets / "qemu-ga.msi") != PIN["guest_agent_sha256"]:
        raise ValueError("Guest agent checksum differs")
    (assets / "guest-agent.sha256").write_text(PIN["guest_agent_sha256"], encoding="ascii")
    shutil.copyfile(HERE / "guest_agent_bootstrap.ps1", assets / "guest_agent_bootstrap.ps1")
    exe, env = packer_tool(root, args.packer_cache)
    system, _ = qemu.tools(spec)
    env["PATH"] = str(system.parent) + os.pathsep + env.get("PATH", "")
    env.update(PKR_VAR_iso=iso.as_uri(), PKR_VAR_iso_sha256=args.windows_install_sha256,
               PKR_VAR_qemu_binary=str(system), PKR_VAR_output=str(stage / "output"),
               PKR_VAR_assets=str(assets), PKR_VAR_image_index=str(args.windows_image_index))
    password = secrets.token_hex(24) + "aA1!"
    env["PKR_VAR_password"] = password
    env["TEMP"] = env["TMP"] = str(stage)
    started = time.monotonic()
    timings = {}
    try:
        for command, timeout in (("init", 600), ("validate", 300), ("build", args.image_install_timeout)):
            tick = time.monotonic()
            try:
                p = subprocess.run([str(exe), command, str(RECIPE)], env=env, capture_output=True,
                                   text=True, errors="replace", timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                partial = (exc.stdout or b"") + b"\n" + (exc.stderr or b"")
                (stage / (command + ".log")).write_text(
                    partial.decode(errors="replace").replace(password, "[redacted]"), encoding="utf-8")
                raise RuntimeError("Packer " + command + " exceeded its deadline; inspect " + str(stage))
            log = (p.stdout + "\n" + p.stderr).replace(password, "[redacted]")
            (stage / (command + ".log")).write_text(log, encoding="utf-8")
            timings[command] = round(time.monotonic() - tick, 3)
            if p.returncode:
                raise RuntimeError("Packer " + command + " failed; inspect " + str(stage / (command + ".log")))
        disk = stage / "output/windows.qcow2"
        _, img = qemu.tools(spec)
        info = json.loads(run([img, "info", "--output=json", disk], timeout=60))
        if info.get("format") != "qcow2" or info.get("backing-filename"):
            raise ValueError("Packer output is not a standalone qcow2")
        run([img, "check", disk], timeout=300)
        checksum = sha(disk)
        stat = disk.stat()
        result = {"identity": identity, "disk": str(disk), "sha256": checksum,
                  "stamp": [stat.st_size, stat.st_mtime_ns, stat.st_ino],
                  "seconds": round(time.monotonic() - started, 3), "timings": timings,
                  "packer": PIN["packer"], "qemu_plugin": PIN["qemu_plugin"], "qemu": spec}
        save(receipt, result)
        return result
    finally:
        env.pop("PKR_VAR_password", None)


