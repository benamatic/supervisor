"""Owned QEMU guests using an explicitly pinned portable or system toolchain."""
import json
import os
from pathlib import Path
import socket
import subprocess
import time

from . import contracts as c
from .build import sha

RECOVERY_TARGET_SERIAL = "sqa-system-target"
ARCHIVE_KEY_SERIAL = "sqa-archive-key"


def repository_serial(lease_id):
    return "sqa-" + c.digest([c.identifier(lease_id), "repo"])[:12]


def toolchain(root=None, accel=None):
    import shutil
    from .locations import find
    root = root or find("qemu")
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


def host_pids():
    """Observe QEMU system process IDs without inspecting command lines."""
    if os.name == "nt":
        result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                                 "Get-CimInstance Win32_Process -Filter \"Name LIKE 'qemu-system%'\" -ErrorAction Stop | ForEach-Object { $_.ProcessId }"],
                                capture_output=True, check=True, timeout=15, text=True,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        return {int(line) for line in result.stdout.split()}
    result = set()
    for process in Path("/proc").iterdir():
        if process.name.isdigit():
            try:
                name = (process / "comm").read_text().strip()
            except (FileNotFoundError, ProcessLookupError):
                continue
            if name.startswith("qemu-system"):
                result.add(int(process.name))
    return result


def verify_host_slot(expected_pid=None):
    expected = set() if expected_pid is None else {expected_pid}
    if host_pids() != expected:
        raise ValueError("Host QEMU process inventory differs from the approved exclusive recovery slot")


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
                state_file = Path(disk).parent / "vm.json"
                state = json.loads(state_file.read_text(encoding="utf-8")) if state_file.is_file() else {}
                transport = state.get("bounded_transport")
                if transport is not None:
                    from .filter_service import validate_receipt
                    validate_receipt(transport, disk)
                    if state.get("name") != name or transport["url"] not in paths:
                        raise ValueError("QEMU bounded disk ownership mismatch")
                elif not any(p and not p.startswith("nbd://") and
                             os.path.normcase(os.path.abspath(p)) == os.path.normcase(str(disk)) for p in paths):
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


def _validate_recovery(recovery, retained, bootstrap_port, authorize):
    if recovery is not None and (
        not retained
        or bootstrap_port is not None
        or recovery.get("mode") not in ("recovery", "system")
        or recovery.get("target_access") not in ("read_only", "restore_write")
        or (recovery.get("target_access") == "restore_write" and recovery.get("mode") != "recovery")
        or not callable(authorize)
    ):
        raise ValueError("Recovery boot requires a stopped retained QA overlay without bootstrap access")


def _firmware_hashes(share):
    return {
        p.name: sha(p)
        for pattern in ("bios*.bin", "vgabios*.bin", "efi-*.rom", "pxe-*.rom")
        for p in sorted(share.glob(pattern))
    }


def _check_windows_state(platform, state, retained, directory, machine):
    if (
        platform == "windows"
        and state.get("source_guest_tools")
        and not retained
        and os.environ.get("SUPERVISOR_QA_LAB_DEVICES") in [str(p) for p in directory.resolve().parents]
        and "supervisor-qa-lab" in directory.resolve().parts
    ):
        machine["lab_devices"] = True


def _verify_boot_mode(recovery, receipt):
    if not (
        (
            recovery["mode"] == "recovery"
            and recovery["target_access"] == "restore_write"
            and receipt.get("kind") == "bounded_restore"
        )
        or (recovery["mode"] == "system" and receipt.get("kind") == "system_quota")
    ):
        raise ValueError("Bounded transport differs from approved boot mode")


def _check_disk_info(bounded, info_args, disk, flags, base):
    if bounded is not None:
        info_args.append("-U")  # read-only metadata while the owned NBD service holds the image
    info = json.loads(
        subprocess.run(
            [*info_args, str(disk)],
            capture_output=True,
            check=True,
            timeout=60,
            text=True,
            creationflags=flags,
        ).stdout
    )
    backing = info.get("full-backing-filename") or info.get("backing-filename")
    if info.get("format") != "qcow2" or not backing or Path(backing).resolve() != base:
        raise ValueError("Retained overlay backing differs from selected template")


def _configure_recovery_media(recovery, state, disk, argv):
    if recovery["mode"] == "system" and recovery.get("repository_read_only") is not True:
        raise ValueError("System repository observation must be read-only")
    lease_id = state["name"].removeprefix("sqa-")
    folder = disk.parents[2] / "recovery-data" / lease_id
    if recovery.get("secondary") is True:
        folder = folder / "secondary"
    expected_repo = folder / "repository.qcow2"
    if (
        Path(recovery["repository"]) != expected_repo
        or recovery.get("serial") != repository_serial(lease_id)
        or (
            recovery["mode"] == "recovery"
            and recovery.get("repository_read_only", False) != (recovery["target_access"] == "restore_write")
        )
    ):
        raise ValueError("Recovery repository device differs from its owned lease")
    repository = recovery["repository"].replace(",", ",,")
    access = ",readonly=on" if recovery.get("repository_read_only") is True else ""
    argv += [
        "-drive",
        f"file={repository},if=none,id=recoveryrepo,format=qcow2{access}",
        "-device",
        f"virtio-blk-pci,drive=recoveryrepo,serial={repository_serial(lease_id)}",
    ]
    return folder, argv


def _needs_key_media(recovery):
    return recovery is not None and ("key_media" in recovery or "key_sha256" in recovery)


def launch(directory, state, vm, memory, state_path, platform="windows", bootstrap_port=None, *, retained=False,
           recovery=None, authorize=None):
    import governance as gov
    spec = vm.get("qemu")
    if not spec:
        raise ValueError("A pinned QEMU toolchain is required in vm.qemu")
    system, image = tools(spec)
    disk = directory / "guest.qcow2"
    base = Path(vm["disk"]).resolve(strict=True)
    base_info = base.stat()
    base_identity = [str(base), base_info.st_dev, base_info.st_ino, base_info.st_size,
                     base_info.st_mtime_ns, vm.get("sha256")]
    flags = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS if os.name == "nt" else 0
    share = Path(spec["root"]) / "share"
    cpu = "max" if spec["accel"] == "tcg" else "host"
    interface = "virtio" if platform == "linux" else "ide"
    network_device = "virtio-net-pci" if platform == "linux" else "e1000e"
    _validate_recovery(recovery, retained, bootstrap_port, authorize)
    # These are the x86 BIOS and boot ROM families available to the existing
    # q35 firmware search path. Do not scan unrelated architecture firmware.
    firmware = _firmware_hashes(share)
    machine = {"qemu": spec, "firmware": firmware, "platform": platform,
               "memory": memory, "cpu": cpu, "machine_type": "q35", "vcpus": 2,
               "system_disk_interface": interface, "network_device": network_device,
               "bootstrap": bootstrap_port is not None}
    _check_windows_state(platform, state, retained, directory, machine)

    def configure_disk(expected, disk, machine, base_identity):
        if (
            Path(state["disk"]).resolve() != expected
            or disk.resolve() != expected
            or disk.stat().st_nlink != 1
            or not state.get("name")
        ):
            raise ValueError("Retained overlay ownership mismatch")
        confirm_stopped(state)
        if state.get("machine") is not None and state["machine"] != machine:
            raise ValueError("Retained QEMU machine configuration changed")
        if state.get("base_identity") is not None and state["base_identity"] != base_identity:
            raise ValueError("Retained QEMU base identity changed")
        return (recovery or {}).get("bounded_transport")

    if retained:
        expected = directory.resolve() / "guest.qcow2"
        bounded = configure_disk(expected, disk, machine, base_identity)
        if bounded is not None:
            from .filter_service import validate_receipt
            receipt = validate_receipt(bounded, disk)
            _verify_boot_mode(recovery, receipt)
        info_args = [str(image), "info", "--output=json"]
        _check_disk_info(bounded, info_args, disk, flags, base)
        state.pop("pid")
    else:
        subprocess.run([str(image), "create", "-f", "qcow2", "-F", "qcow2", "-b", str(base), str(disk)],
                       capture_output=True, check=True, timeout=60, creationflags=flags)
    guest_port, control_port = port(), port()
    while control_port == guest_port:
        control_port = port()
    state.update(endpoint=dict(vm["guest"], host="127.0.0.1", port=guest_port),
                 qmp_port=control_port, disk=str(disk), machine=machine, base_identity=base_identity)
    state.pop("bounded_transport", None)
    if recovery is not None:
        state["recovery"] = recovery
        if recovery.get("bounded_transport") is not None:
            state["bounded_transport"] = recovery["bounded_transport"]
    gov.atomic(state_path, state)
    drive = str(disk).replace(",", ",,")
    target_format = "qcow2"
    if recovery is not None and recovery.get("bounded_transport") is not None:
        drive = recovery["bounded_transport"]["url"]
        target_format = "raw"
    recovery_boot = recovery is not None and recovery["mode"] == "recovery"

    def add_boot_arguments():
        if recovery_boot:
            if recovery["target_access"] == "restore_write" and not recovery.get("bounded_transport"):
                raise ValueError("Writable recovery requires the approved bounded target")
            target_drive = f"file={drive},if=none,format={target_format},id=systemdisk"
        else:
            target_drive = f"file={drive},if={interface},index=0,format={target_format},id=systemdisk"
        if (
            recovery is not None
            and recovery["mode"] == "recovery"
            and recovery["target_access"] == "read_only"
        ):
            target_drive += ",readonly=on"
        network = f"user,id=net0,restrict=on,hostfwd=tcp:127.0.0.1:{guest_port}-:9443"
        # A guest-external TCP sink exercises the restricted account's outbound
        # firewall without exposing any host service or enabling outside networking.
        if platform in ("windows", "linux"):
            network += ",guestfwd=tcp:10.0.2.100:9444-chardev:isolationsink"
        argv = [
            str(system),
            "-name",
            state["name"],
            "-accel",
            spec["accel"],
            "-machine",
            "q35",
            "-cpu",
            cpu,
            "-m",
            str(memory),
            "-smp",
            "2",
            "-display",
            "none",
            "-monitor",
            "none",
            "-drive",
            target_drive,
            "-netdev",
            network,
            "-device",
            network_device + ",netdev=net0",
            "-device",
            "qemu-xhci",
            "-device",
            "usb-tablet",
            "-qmp",
            f"tcp:127.0.0.1:{control_port},server=on,wait=off",
        ]
        if machine.get("lab_devices"):
            argv += [
                "-audiodev",
                "none,id=qa",
                "-device",
                "ich9-intel-hda",
                "-device",
                "hda-output,audiodev=qa",
            ]
        if recovery_boot:
            # IDE hard disks reject read-only block nodes. The Linux recovery
            # environment uses virtio for both platforms. Normal system boot
            # retains the original interface needed for hibernation resume.
            argv += ["-device", "virtio-blk-pci,drive=systemdisk,serial=" + RECOVERY_TARGET_SERIAL]
        return argv

    argv = add_boot_arguments()
    if platform in ("windows", "linux"):
        argv[1:1] = ["-chardev", "null,id=isolationsink"]
    if recovery is not None and "repository" in recovery:
        # Only the reviewed recovery owner supplies this exact lease-local
        # attachment. System-mode observation can never write the repository.
        folder, argv = _configure_recovery_media(recovery, state, disk, argv)
    if _needs_key_media(recovery):
        if recovery["mode"] != "recovery" or not {"key_media", "key_sha256"} <= set(recovery):
            raise ValueError("Archive key medium is restricted to recovery boot")
        from . import key_media
        key_path = Path(recovery["key_media"])
        folder = disk.parents[2] / "recovery-data" / state["name"].removeprefix("sqa-")
        if recovery.get("secondary") is True:
            folder = folder / "secondary"
        expected_key = folder / key_media.NAME
        if key_path != expected_key:
            raise ValueError("Archive key medium is outside the owned lease")
        key_media.verify(key_path, recovery["key_sha256"])
        key_drive = str(key_path).replace(",", ",,")
        argv += ["-drive", f"file={key_drive},if=none,id=archivekey,format=raw,readonly=on",
                 "-device", f"virtio-blk-pci,drive=archivekey,serial={ARCHIVE_KEY_SERIAL}"]

    def add_devices(guest_port, control_port, share, argv):
        if recovery is not None and recovery["mode"] == "recovery":
            media = recovery["media"].replace(",", ",,")
            argv += [
                "-drive",
                f"file={media},if=ide,index=2,media=cdrom,readonly=on,format=raw,id=recoverymedia",
                "-boot",
                "order=d,strict=on",
            ]

        if bootstrap_port is not None:
            # This channel exists only on the owned preparation VM, never on leases.
            argv += [
                "-device",
                "virtio-serial-pci",
                "-chardev",
                f"socket,id=qga,host=127.0.0.1,port={bootstrap_port},server=on,wait=off",
                "-device",
                "virtserialport,chardev=qga,name=org.qemu.guest_agent.0",
            ]
        if platform == "windows" and state.get("source_guest_tools") is True and bootstrap_port is None:
            tools_port = port()
            while tools_port in (guest_port, control_port):
                tools_port = port()
            state["guest_tool_port"] = tools_port
            # A dedicated unprivileged serial endpoint. It is not QEMU Guest Agent
            # and has no shell, filesystem or management command surface.
            argv += [
                "-chardev",
                f"socket,id=sqatools,host=127.0.0.1,port={tools_port},server=on,wait=off",
                "-serial",
                "chardev:sqatools",
            ]
        if platform == "linux":
            argv += ["-serial", "file:" + str(directory / "serial.log")]
        if share.is_dir():
            argv += ["-L", str(share)]
        return argv

    argv = add_devices(guest_port, control_port, share, argv)
    if recovery is not None:
        authorize()
        verify_host_slot()
    with (directory / "qemu.log").open("ab" if retained else "wb") as log:
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                creationflags=flags, start_new_session=os.name != "nt")
    state["pid"] = proc.pid
    gov.atomic(state_path, state)
    return proc


def exited(pid):
    """Determine whether a recorded PID has exited; access failure is uncertain."""
    if type(pid) is not int or pid <= 0:
        raise ValueError("Missing owned QEMU process identity")
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE only
        if not handle:
            error = ctypes.get_last_error()
            if error == 87:  # ERROR_INVALID_PARAMETER: no such process
                return True
            raise ctypes.WinError(error)
        try:
            result = kernel.WaitForSingleObject(handle, 0)
            if result in (0, 258):  # WAIT_OBJECT_0, WAIT_TIMEOUT
                return result == 0
            raise ctypes.WinError(ctypes.get_last_error())
        finally:
            kernel.CloseHandle(handle)
    try:
        child, _ = os.waitpid(pid, os.WNOHANG)
        return bool(child)
    except ChildProcessError:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        return False


def wait_exited(state, timeout=30):
    deadline = time.monotonic() + timeout
    while True:
        if exited(state.get("pid")):
            return
        if time.monotonic() >= deadline:
            raise RuntimeError("Owned QEMU exit is unverified; reconcile before deleting its overlay")
        time.sleep(0.3)


def stop(state):
    # Hibernation or powerdown can close QMP before cleanup starts. Confirm
    # actual process exit; an unavailable QMP endpoint alone proves nothing.
    if not exited(state.get("pid")):
        try:
            qmp(state["qmp_port"], state["name"], Path(state["disk"]), quit=True)
        except (OSError, RuntimeError):
            # QMP may disconnect after accepting quit. Ownership errors propagate.
            pass
        wait_exited(state)
    confirm_stopped(state)


def confirm_stopped(state):
    wait_exited(state, timeout=0)
    try:
        qmp(state["qmp_port"], state["name"], Path(state["disk"]), query="query-status")
    except ConnectionRefusedError:
        return
    raise ValueError("Recorded QEMU PID exited but its control endpoint remains active")
