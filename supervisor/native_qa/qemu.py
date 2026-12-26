"""Owned QEMU guests using an explicitly pinned portable or system toolchain."""
import json
import os
from pathlib import Path
import socket
import subprocess
import time

from . import contracts as c
from .build import sha


def toolchain(root=None, accel=None):
    import shutil
    root = root or os.environ.get("SUPERVISOR_QEMU_ROOT")
    if not root:
        exe = shutil.which("qemu-system-x86_64")
        root = Path(exe).parent if exe else None
    if not root:
        raise ValueError("Supply --qemu-root or SUPERVISOR_QEMU_ROOT for the portable QEMU installation")
    root = Path(root).resolve(strict=True)
    suffix = ".exe" if os.name == "nt" else ""
    system, image = root / ("qemu-system-x86_64" + suffix), root / ("qemu-img" + suffix)
    if not system.is_file() or not image.is_file():
        raise ValueError("QEMU system and image executables are required in " + str(root))
    accel = accel or ("whpx" if os.name == "nt" else "kvm")
    if accel not in ("whpx", "kvm", "tcg") or accel == "whpx" and os.name != "nt" or accel == "kvm" and os.name != "posix":
        raise ValueError("Unsupported QEMU accelerator for this host")
    return {"root": str(root), "system_sha256": sha(system), "image_sha256": sha(image), "accel": accel}


def tools(spec):
    actual = toolchain(spec["root"], spec["accel"])
    if actual != spec:
        raise ValueError("Pinned QEMU toolchain changed")
    root = Path(spec["root"])
    suffix = ".exe" if os.name == "nt" else ""
    return root / ("qemu-system-x86_64" + suffix), root / ("qemu-img" + suffix)


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def qmp(port_number, name, disk=None, quit=False, *, query=None, arguments=None):
    with socket.create_connection(("127.0.0.1", port_number), timeout=10) as sock:
        with sock.makefile("rwb", buffering=0) as stream:
            if "QMP" not in json.loads(stream.readline()):
                raise ValueError("Invalid QMP greeting")
            def call(command, args=None):
                request = {"execute": command}
                if args is not None:
                    request["arguments"] = args
                stream.write(json.dumps(request).encode() + b"\n")
                while True:
                    line = stream.readline()
                    if not line:
                        raise RuntimeError("QMP disconnected")
                    reply = json.loads(line)
                    if "error" in reply:
                        raise RuntimeError("QMP command failed")
                    if "return" in reply:
                        return reply["return"]
            call("qmp_capabilities")
            if call("query-name").get("name") != name:
                raise ValueError("QEMU ownership mismatch")
            if disk:
                blocks = call("query-block")
                paths = [b.get("inserted", {}).get("file") for b in blocks]
                if not any(p and os.path.normcase(os.path.abspath(p)) == os.path.normcase(str(disk))
                           for p in paths):
                    raise ValueError("QEMU disk ownership mismatch")
            if quit:
                call("quit")
            elif query:
                return call(query, arguments)


def guest_channel_open(state):
    channels = qmp(state["qmp_port"], state["name"], query="query-chardev")
    channel = next((item for item in channels if item["label"] == "qga"), None)
    if channel is None:
        raise RuntimeError("Owned QEMU has no guest-agent channel")
    return channel["frontend-open"]


def launch(directory, state, vm, memory, state_path, platform="windows", bootstrap_port=None):
    spec = vm.get("qemu")
    if not spec:
        raise ValueError("A pinned QEMU toolchain is required in vm.qemu")
    system, image = tools(spec)
    disk = directory / "guest.qcow2"
    base = Path(vm["disk"]).resolve(strict=True)
    flags = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS if os.name == "nt" else 0
    subprocess.run([str(image), "create", "-f", "qcow2", "-F", "qcow2", "-b", str(base), str(disk)],
                   capture_output=True, check=True, timeout=60, creationflags=flags)
    guest_port, control_port = port(), port()
    while control_port == guest_port:
        control_port = port()
    state.update(endpoint=dict(vm["guest"], host="127.0.0.1", port=guest_port),
                 qmp_port=control_port, disk=str(disk))
    state_path.write_text(json.dumps(state), encoding="utf-8")
    drive = str(disk).replace(",", ",,")
    interface = "virtio" if platform == "linux" else "ide"
    network_device = "virtio-net-pci" if platform == "linux" else "e1000e"
    network = f"user,id=net0,restrict=on,hostfwd=tcp:127.0.0.1:{guest_port}-:9443"
    # A guest-external TCP sink exercises the restricted account's outbound
    # firewall without exposing any host service or enabling outside networking.
    if platform in ("windows", "linux"):
        network += ",guestfwd=tcp:10.0.2.100:9444-chardev:isolationsink"
    argv = [str(system), "-name", state["name"], "-accel", spec["accel"], "-machine", "q35",
            "-cpu", "max" if spec["accel"] == "tcg" else "host", "-m", str(memory), "-smp", "2", "-display", "none", "-monitor", "none",
            "-drive", f"file={drive},if={interface},index=0,format=qcow2,id=systemdisk",
            "-netdev", network,
            "-device", network_device + ",netdev=net0",
            "-device", "qemu-xhci", "-device", "usb-tablet",
            "-qmp", f"tcp:127.0.0.1:{control_port},server=on,wait=off"]
    if platform in ("windows", "linux"):
        argv[1:1] = ["-chardev", "null,id=isolationsink"]
    if bootstrap_port is not None:
        # This channel exists only on the owned preparation VM, never on leases.
        argv += ["-device", "virtio-serial-pci", "-chardev",
                 f"socket,id=qga,host=127.0.0.1,port={bootstrap_port},server=on,wait=off",
                 "-device", "virtserialport,chardev=qga,name=org.qemu.guest_agent.0"]
    if platform == "linux":
        argv += ["-serial", "file:" + str(directory / "serial.log")]
    share = Path(spec["root"]) / "share"
    if share.is_dir():
        argv += ["-L", str(share)]
    with (directory / "qemu.log").open("wb") as log:
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                creationflags=flags, start_new_session=os.name != "nt")
    state["pid"] = proc.pid
    state_path.write_text(json.dumps(state), encoding="utf-8")
    return proc


def stop(state):
    if "pid" not in state:
        return
    qmp(state["qmp_port"], state["name"], Path(state["disk"]), quit=True)
    # Wait for the owned process to release the overlay. Never kill by process name.
    if os.name == "nt":
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                "if (Get-Process -Id " + str(int(state["pid"])) + " -ErrorAction SilentlyContinue) { exit 1 }"],
                capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
            if p.returncode == 0:
                return
            time.sleep(0.3)
        raise RuntimeError("Owned QEMU process has not exited; reconcile before deleting its overlay")
    else:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                pid, _ = os.waitpid(state["pid"], os.WNOHANG)
                if pid:
                    return
            except ChildProcessError:
                try:
                    os.kill(state["pid"], 0)
                except ProcessLookupError:
                    return
            time.sleep(0.3)
        raise RuntimeError("Owned QEMU process has not exited; reconcile before deleting its overlay")
