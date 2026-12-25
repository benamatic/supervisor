"""Launch only a verified retained manual overlay."""
import json
import os
from pathlib import Path
import subprocess
from .qemu import tools, port

def launch_retained(directory, state, vm, memory, state_path, platform="windows", bootstrap_port=None):
    spec = vm.get("qemu")
    if not spec:
        raise ValueError("A pinned QEMU toolchain is required in vm.qemu")
    system, image = tools(spec)
    disk = directory / "guest.qcow2"
    base = Path(vm["disk"]).resolve(strict=True)
    flags = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS if os.name == "nt" else 0
    info = json.loads(subprocess.run([str(image), "info", "--output=json", str(disk)],
                      capture_output=True, check=True, timeout=60, text=True).stdout)
    backing = info.get("full-backing-filename") or info.get("backing-filename")
    if info.get("format") != "qcow2" or not backing or Path(backing).resolve() != base:
        raise ValueError("Retained overlay backing differs from selected template")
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
            "-cpu", "host", "-m", str(memory), "-smp", "2", "-display", "none", "-monitor", "none",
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
    with (directory / "qemu.log").open("ab") as log:
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                creationflags=flags, start_new_session=os.name != "nt")
    state["pid"] = proc.pid
    state_path.write_text(json.dumps(state), encoding="utf-8")
    return proc
