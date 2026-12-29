"""Restore a Microsoft install.wim in a private QEMU guest, then seal it offline."""
from contextlib import contextmanager
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import time
import uuid

from . import qemu
from .build import sha
from .desktop_prepare import wait_for_agent
from .setup import HERE, MANIFEST, run

RECIPE = HERE / "windows_image"
PIN = MANIFEST["windows_image"]
SEAL = r"""$ErrorActionPreference='Stop'
$key='HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon'
if ((Get-LocalUser Administrator).Enabled -or (Get-ItemProperty $key).AutoAdminLogon -eq '1' -or
    (Get-Service QEMU-GA).Status -ne 'Running' -or (Test-Path C:\Windows\Panther\unattend.xml)) {exit 1}
'SEALED'"""


def writer_pin():
    pin = json.loads((HERE / "linux-base.json").read_bytes())
    return pin["wheel"], pin["wheel_sha256"]


def make_media(root, folder, virtio, index):
    from .onboard_image import WHEEL, pinned

    name, checksum = writer_pin()
    cache = root / "setup-media/linux" / name
    if cache.is_file() and sha(cache) == checksum:
        wheel = cache
    else:
        media = root / "setup-media/windows"
        media.mkdir(parents=True, exist_ok=True)
        wheel = pinned(media, name, WHEEL, checksum, lambda label: None)
    run(["tar.exe", "-xf", virtio, "-C", folder, "guest-agent/qemu-ga-x86_64.msi",
         "vioserial/2k25/amd64/vioser.inf", "vioserial/2k25/amd64/vioser.cat",
         "vioserial/2k25/amd64/vioser.sys"], timeout=120)
    run([sys.executable, "-I", "-B", RECIPE / "media.py", folder, wheel, checksum, index,
         PIN["guest_agent_sha256"]], timeout=60)
    return folder / "answer.iso"


@contextmanager
def machine(system, stage, cds=()):
    """Only the fresh disk in this attempt is writable. No network or host shares."""
    state = dict(name="wim-" + uuid.uuid4().hex, qmp_port=qemu.port())
    port = qemu.port()
    channel = "null,id=qga" if cds else f"socket,id=qga,host=127.0.0.1,port={port},server=on,wait=off"
    args = [system, "-name", state["name"], "-machine", "q35", "-accel", "whpx", "-cpu", "host",
            "-smp", "4", "-m", "6144", "-display", "none", "-monitor", "none", "-nic", "none",
            "-qmp", f"tcp:127.0.0.1:{state['qmp_port']},server=on,wait=off",
            "-serial", "file:setup.log" if cds else "file:first.log",
            "-drive", "file=base.qcow2,format=qcow2,if=ide,index=0,cache=writeback",
            "-chardev", channel, "-device", "virtio-serial-pci",
            "-device", "virtserialport,chardev=qga,name=org.qemu.guest_agent.0"]
    if cds:
        args += ["-smbios", "type=1,product=OFFLINEQA", "-boot", "once=d"]
        for i, cd in enumerate(cds, 2):
            path = str(cd).replace(",", ",,")
            args += ["-drive", f"file={path},media=cdrom,if=ide,index={i},readonly=on,format=raw"]
    with (stage / "qemu.log").open("ab") as log:
        proc = subprocess.Popen(args, cwd=stage, stdout=log, stderr=log,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            yield proc, state, port
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=15)


def wait_exit(proc, deadline, operation):
    try:
        code = proc.wait(timeout=max(0, deadline - time.monotonic()))
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError(f"{operation} timed out. Check install.wim and the selected desktop edition.") from exc
    if code:
        raise RuntimeError(f"{operation} failed ({code}). Inspect this attempt's qemu.log.")


def sync_clock(agent):
    """QEMU presents UTC. Correct both the persistent Windows zone and the live clock."""
    tz = r"C:\Windows\System32\tzutil.exe"
    agent.execute(tz, ["/s", "UTC"])
    agent.call("guest-set-time", time=time.time_ns())
    zone = agent.execute(tz, ["/g"]).strip()
    delta = abs(agent.call("guest-get-time") / 1e9 - time.time())
    if zone != "UTC" or delta >= 10:
        raise ValueError("The Windows guest clock could not be synchronized to UTC")
    return round(delta, 3)


def seal(system, stage, deadline):
    with machine(system, stage) as (proc, state, port):
        agent = wait_for_agent(proc, state, port, deadline, stage / "qemu.log")
        try:
            while time.monotonic() < deadline and proc.poll() is None:
                signal = (stage / "first.log").read_bytes()
                if b"FAILED" in signal:
                    raise RuntimeError("Guest preparation failed before sealing")
                if b"COMPLETE" in signal:
                    break
                time.sleep(1)
            else:
                raise RuntimeError("Windows first logon did not finish")
            skew = sync_clock(agent)
            result = agent.execute(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe",
                                   ["-NoProfile", "-NonInteractive", "-Command", SEAL])
            if result.strip() != "SEALED":
                raise ValueError("Windows base security checks failed")
            agent.stream.write(b'{"execute":"guest-shutdown","arguments":{"mode":"powerdown"}}\n')
        finally:
            agent.close()
        wait_exit(proc, deadline, "Windows guest shutdown")
    return skew


def restore(root, stage, args, spec, virtio, notify):
    system, img = qemu.tools(spec)
    disk = stage / "base.qcow2"
    start = time.monotonic()
    deadline = start + args.image_install_timeout
    with tempfile.TemporaryDirectory(dir=stage) as temp:
        answer = make_media(root, Path(temp), virtio, args.windows_image_index)
        run([img, "create", "-f", "qcow2", disk, "64G"], timeout=30)
        notify("Restoring Windows from install.wim on a blank disk")
        with machine(system, stage, (args.windows_install_iso.resolve(strict=True), answer)) as (proc, _, _):
            wait_exit(proc, deadline, "Windows PE restore")
    if disk.stat().st_size < 512 * 1024 * 1024:
        raise ValueError("Windows PE did not restore a desktop. Check the ISO and edition index.")
    restored = time.monotonic()
    notify("Starting Windows, checking guest access and synchronizing UTC")
    skew = seal(system, stage, deadline)
    sealed = time.monotonic()
    notify("Verifying the standalone Windows base")
    info = json.loads(run([img, "info", "-f", "qcow2", "--output=json", disk], timeout=60))
    if info.get("format") != "qcow2" or info.get("backing-filename"):
        raise ValueError("Expected a standalone Windows QCOW2")
    run([img, "check", "-f", "qcow2", disk], timeout=300)
    checksum = sha(disk)
    return disk, checksum, dict(restore=round(restored-start, 3), first_boot=round(sealed-restored, 3),
                                verify=round(time.monotonic()-sealed, 3), clock_skew_seconds=skew)
