"""Operator-selected, checksum-pinned setup media for new QEMU desktops only."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid
import zipfile

from . import qemu, setup
from .build import sha
from .desktop_prepare import wait_for_agent
from .enrollment import private_directory, save

WINDOWS_URL = ("https://go.microsoft.com/fwlink/p/?LinkID=2195280&clcid=0x409"
               "&culture=en-us&country=US")
WINDOWS_HASH = "3e4fa6d8507b554856fc9ca6079cc402df11a8b79344871669f0251535255325"
WHEEL = ("https://files.pythonhosted.org/packages/6a/38/0cf20ad9d8371f5a73ebe63891ea3bff92ca9b56948bd686d4ea7c55a5e5/"
         "pycdlib-1.23.0-py3-none-any.whl")
TOOL = "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage"
TOOL_HASH = "e8c1169c4af66c3184d7ee110713d4be04befe671fa358e2c1591ee840553b03"


def pinned(folder, name, url, digest, notify, algorithm="sha256"):
    path = folder/name
    if not path.exists():
        notify("Downloading and verifying " + name)
        try:
            if transfer := getattr(notify, "transfer", None):
                setup.download(url, path, algorithm, digest, transfer)
            else:
                setup.download(url, path, algorithm, digest)
        except (OSError, ValueError) as exc:
            raise ValueError(f"Cannot verify {name}. Check network access or use trusted local media. {exc}") from exc
    else:
        notify("Verifying cached " + name)
        h = hashlib.new(algorithm)
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(2**20), b""):
                h.update(block)
        if h.hexdigest() != digest:
            raise ValueError("Cached file changed. Move it aside and retry: " + str(path))
    return path


def cached_windows_base(root, spec):
    """Skip ISO and driver acquisition only for this exact managed base recipe."""
    from .windows_base import cached
    data = cached(root, WINDOWS_HASH, spec, 2)
    return (Path(data["disk"]), data["sha256"]) if data else None


def prepare(root, payload, notify):
    key = payload.get("platform")
    if key not in ("windows", "linux") or payload.get("authorize") is not True or payload.get("licenses") is not True:
        raise ValueError("Authorize the selected desktop download and setup first.")
    if key in setup.registered_capabilities(root):
        raise ValueError("This desktop is already registered. Use Reverify existing image.")
    if key == "windows" and (payload.get("evaluation") is not True or os.name != "nt"):
        raise ValueError("Confirm Microsoft evaluation registration on a Windows host or supply licensed media.")
    spec = qemu.toolchain(payload.get("qemu"), payload.get("accel"))
    if key == "windows" and spec["accel"] != "whpx":
        raise ValueError("The Windows image setup requires WHPX. Enable Windows Hypervisor Platform first.")
    folder = root/"setup-media"/key
    if not folder.exists():
        private_directory(folder)
    if key == "windows":
        cached = cached_windows_base(root, spec)
        if cached:
            disk, expected = cached
            notify("Found compatible Windows base. Skipping media and image creation")
            return dict(payload, media=str(disk), expected_base=expected)
        iso = pinned(folder, "SERVER_EVAL_x64FRE_en-us.iso", WINDOWS_URL, WINDOWS_HASH, notify)
        return dict(payload, media=str(iso), index=2)
    pin = json.loads((setup.HERE/"linux-base.json").read_bytes())
    base = pinned(folder, "debian.qcow2", pin["image_url"], pin["image_sha512"], notify, "sha512")
    wheel = pinned(folder, pin["wheel"], WHEEL, pin["wheel_sha256"], notify)
    tool = pinned(folder, "appimagetool", TOOL, TOOL_HASH, notify)
    archive = folder/"tools.zip"
    if not archive.exists():
        temp = folder/(uuid.uuid4().hex+".tmp")
        with zipfile.ZipFile(temp, "x") as z:
            z.write(tool, "appimagetool")
        temp.replace(archive)
    with zipfile.ZipFile(archive) as z:
        if z.namelist() != ["appimagetool"] or hashlib.sha256(z.read("appimagetool")).hexdigest() != TOOL_HASH:
            raise ValueError("Cached Linux tools differ. Move tools.zip aside and retry.")
    disk = graphical_base(folder, spec, pin, base, wheel, notify)
    return dict(payload, media=str(disk), tools=str(archive))


def graphical_base(folder, spec, pin, base, wheel, notify):
    """Allow package downloads only during credential-free Debian preparation."""
    recipe = setup.HERE.parents[1]/pin["recipe"]
    identity = hashlib.sha256((pin["image_sha512"] + sha(recipe)).encode()).hexdigest()
    receipt = folder/(identity+".json")
    if receipt.exists():
        data = json.loads(receipt.read_bytes())
        disk = Path(data["disk"]).resolve(strict=True)
        if not disk.is_relative_to(folder.resolve()) or sha(disk) != data["sha256"]:
            raise ValueError("The cached Debian desktop changed. Inspect " + str(receipt))
        notify("Reusing verified Debian desktop base")
        return disk
    notify("Preparing Debian with XFCE and QEMU Guest Agent")
    stage = folder/uuid.uuid4().hex
    private_directory(stage)
    seed, disk = stage/"seed.iso", stage/"desktop.qcow2"
    setup.run([sys.executable, "-B", recipe, "--wheel", wheel, "--output", seed], timeout=60)
    system, image = qemu.tools(spec)
    setup.run([image, "create", "-f", "qcow2", "-F", "qcow2", "-b", base, disk,
               str(pin["disk_virtual_gib"])+"G"], timeout=60)
    name = "sqa-seed-"+stage.name
    monitor, channel = qemu.port(), qemu.port()
    while channel == monitor:
        channel = qemu.port()
    cmd = [system, "-name", name, "-machine", "q35,accel="+spec["accel"],
           "-smp", str(pin["vcpus"]), "-m", str(pin["memory_mib"]), "-display", "none",
           "-drive", "file=desktop.qcow2,format=qcow2,if=virtio", "-cdrom", "seed.iso",
           "-nic", "user,model=virtio-net-pci", "-serial", "file:boot.log",
           "-qmp", f"tcp:127.0.0.1:{monitor},server=on,wait=off",
           "-device", "virtio-serial-pci", "-chardev",
           f"socket,id=qga,host=127.0.0.1,port={channel},server=on,wait=off",
           "-device", "virtserialport,chardev=qga,name=org.qemu.guest_agent.0"]
    log = stage/"qemu.log"
    with log.open("xb") as out:
        proc = subprocess.Popen(cmd, cwd=stage, stdin=subprocess.DEVNULL, stdout=out,
                                stderr=subprocess.STDOUT, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    agent = None
    try:
        deadline = time.monotonic()+1800
        agent = wait_for_agent(proc, {"name":name,"qmp_port":monitor}, channel, deadline, log)
        agent.execute("/bin/sh", ["-ec", "cloud-init status --wait; test -f /var/lib/supervisor-packages-ready; "
                                  "command -v startxfce4; command -v qemu-ga; sync"])
        agent.stream.write(b'{"execute":"guest-shutdown","arguments":{"mode":"powerdown"}}\n')
        if proc.wait(timeout=120):
            raise ValueError("Debian shutdown failed. Inspect " + str(log))
    finally:
        if agent:
            agent.close()
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=30)
    setup.run([image, "check", disk], timeout=120)
    save(receipt, {"disk":str(disk),"sha256":sha(disk)})
    return disk
