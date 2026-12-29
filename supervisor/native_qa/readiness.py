"""Operator-authorized provisioning and persistent checks of registered capabilities."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from . import contracts, qemu, setup, locations

PROVIDERS = ("windows", "linux", "static_web", "web", "android", "ios")


def resources():
    if os.name == "nt":
        import ctypes
        memory = (ctypes.c_ulonglong * 8)()
        memory[0] = ctypes.sizeof(memory)
        available = memory[2] if ctypes.windll.kernel32.GlobalMemoryStatusEx(memory) else 0
        try:
            flag, size = ctypes.c_uint(), ctypes.c_uint()
            enabled = ctypes.windll.WinHvPlatform.WHvGetCapability(
                0, ctypes.byref(flag), 4, ctypes.byref(size)) == 0 and bool(flag.value)
        except (AttributeError, OSError):
            enabled = False
    else:
        available = os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") if "SC_AVPHYS_PAGES" in os.sysconf_names else 0
        enabled = os.access("/dev/kvm", os.R_OK | os.W_OK)
    return {"ram":round(available / 2**30,1), "accelerated":enabled,
            "winget":os.name == "nt" and bool(shutil.which("winget.exe"))}


def install_qemu(payload):
    if (os.name != "nt" or payload.get("platform") != "qemu" or payload.get("authorize") is not True
            or payload.get("licenses") is not True or not shutil.which("winget.exe")):
        raise ValueError("Windows Package Manager and installation consent are required")
    if locations.find("qemu"):
        raise ValueError("QEMU is already installed. Refresh and select Configure.")
    directory = payload.get("directory")
    args = [shutil.which("winget.exe"),"install","--exact","--id","SoftwareFreedomConservancy.QEMU",
            "--source","winget","--accept-source-agreements","--accept-package-agreements","--disable-interactivity"]
    if directory and Path(directory) != locations.defaults()["qemu"]:
        if not Path(directory).is_absolute():
            raise ValueError("Choose an absolute QEMU installation directory.")
        args.extend(["--location",directory])
    result = subprocess.run(args, stdin=subprocess.DEVNULL,capture_output=True,timeout=1200,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    found = locations.resolve("qemu",directory) or locations.find("qemu")
    if result.returncode or not found:
        raise ValueError("WinGet did not verify both QEMU tools. Browse to the installed QEMU folder.")
    locations.remember("qemu",found)
    return {"state":"installed"}


def host(root):
    qemu_folder = locations.find("qemu")
    return {**resources(), "cpu":os.cpu_count(), "disk":shutil.disk_usage(root).free//2**30,
            "defaults":{k:str(v) for k,v in locations.defaults().items()},
            "qemu":qemu_folder, "docker":locations.find("docker"),
            "qemu_verified":bool(qemu_folder and locations.saved_folder("qemu") == Path(qemu_folder)),
            "accel":"whpx" if os.name == "nt" else "kvm"}


def steps(root, job):
    import re
    if not re.fullmatch("[a-f0-9]{32}", job):
        return []
    try:
        return json.loads((root/"console-logs"/(job+".steps.json")).read_text(encoding="utf8"))
    except (OSError, ValueError):
        return []


def progress(root, job, label, percent=None, **detail):
    try:
        path = root/"console-logs"/(job+".steps.json")
        path.parent.mkdir(exist_ok=True)
        temp = path.with_suffix(".tmp")
        history = steps(root, job)
        if "received" in detail and history and history[-1]["label"] == label:
            history.pop()
        step = dict(at=time.time(), label=label, **detail)
        if percent is not None:
            step["percent"] = percent
        temp.write_text(json.dumps(history + [step]), encoding="utf8")
        temp.replace(path)
    except OSError:
        pass


def missing_dependency(key, reg):
    """Check local paths without booting guests, hashing disks or running Docker."""
    vm = reg.get("vm") or {}
    runtime = reg.get("runtime") or {}
    if key == "static_web":
        paths = [runtime.get("browser"), runtime.get("python")]
    elif key in ("windows", "linux") and vm.get("qemu"):
        paths = [vm.get("disk"), *(item.get("path") for item in vm.get("backing_chain", []))]
        directory = vm["qemu"].get("root")
        if directory and Path(directory).is_absolute() and not locations.resolve("qemu", directory):
            return "Registered QEMU tools are missing."
    else:
        return None
    for name in paths:
        if not name or not Path(name).is_absolute() or not Path(name).is_file():
            return "A registered file is missing. Open Manage to review the installation."
    return None


def inventory(root):
    from . import sandbox_setup
    regs = setup.registered_capabilities(root)
    result = {}
    for key in PROVIDERS:
        stamp = root/("health-"+key+".json")
        record = json.loads(stamp.read_text()) if stamp.exists() else {}
        reg = regs.get(key)
        desktop = key in ("windows", "linux") and bool(reg and reg.get("vm", {}).get("qemu"))
        stale = desktop and not image_current(key, reg)
        matches = bool(reg and not stale and record.get("registration") == contracts.digest(reg))
        checked = record.get("checked")
        verified = matches and record.get("ok") is True and type(checked) in (float, int) and checked > 0
        reason = record.get("error") or (missing_dependency(key, reg) if verified else None)
        status = "ready" if verified else "attention" if reg else "not configured"
        if reason:
            status = "error"
        result[key] = {"status":status, "registered":bool(reg), "check_due":False, "reverify":stale, "checked":checked, "reason":reason,
                       "roles":record.get("roles", []) if status == "ready" else []}
    result["sandbox"] = sandbox_setup.inventory(root)
    return result


def command(root, payload, notify=None):
    key = payload["platform"]
    if key not in PROVIDERS or payload.get("authorize") is not True or payload.get("licenses") is not True:
        raise ValueError("Installation and license authorization required")
    args = [sys.executable, "-B", str(Path(__file__).resolve().parents[2]/"tools/native_setup.py"),
            "install", "--components", key, "--root", str(root), "--authorize", "--accept-licenses", "--retry-failed"]
    if key in ("windows", "linux"):
        if payload.get("qemu") and not locations.resolve("qemu",payload["qemu"]):
            raise ValueError("Choose a folder with both qemu-img and qemu-system-x86_64.")
        spec = qemu.toolchain(payload.get("qemu"), payload.get("accel"))
        args += ["--qemu-root", spec["root"], "--qemu-accel", spec["accel"]]
        if not payload.get("media") or not Path(payload["media"]).is_file():
            raise ValueError("Choose a Windows ISO, QCOW2, VHD or VHDX file." if key == "windows"
                             else "Browse to an existing graphical Linux QCOW2 disk.")
        media = Path(payload["media"]).resolve(strict=True)
        if not media.is_file() or media.suffix.lower() not in ((".iso", ".qcow2", ".vhd", ".vhdx") if key == "windows" else (".qcow2",)):
            raise ValueError("Select a Windows ISO, QCOW2, VHD or VHDX" if key == "windows" else "Select a Linux QCOW2 image")
        if media.suffix.lower() in (".vhd", ".vhdx"):
            from .windows_disk import import_disk
            disk, checksum = import_disk(root, media, spec, notify or (lambda *args: None))
            args += ["--vm-disk", str(disk), "--vm-sha256", checksum]
        elif media.suffix.lower() == ".iso":
            index = int(payload.get("index", 1))
            if not 1 <= index <= 256:
                raise ValueError("Select a Windows image index from 1 to 256")
            args += ["--windows-install-iso", str(media), "--windows-install-sha256", qemu.sha(media),
                     "--windows-image-index", str(index)]
        else:
            checksum = qemu.sha(media)
            if key == "windows" and payload.get("expected_base", checksum) != checksum:
                raise ValueError("The published Windows base changed. Inspect the cached disk before setup.")
            args += ["--vm-disk", str(media), "--vm-sha256", checksum]
        if key == "linux" and payload.get("tools"):
            tools = Path(payload["tools"]).resolve(strict=True)
            if not tools.is_file() or tools.suffix.lower() != ".zip":
                raise ValueError("Select the Linux tools ZIP")
            args += ["--guest-linux-tools", str(tools), "--guest-linux-tools-sha256", qemu.sha(tools)]
    elif key == "static_web" and payload.get("browser"):
        args += ["--browser", str(Path(payload["browser"]).resolve(strict=True))]
    return args


def image_current(key, reg):
    return reg.get("verification_inputs", setup.LEGACY_VERIFICATION.get(key)) == setup.verification_identity(key)


def matches_image(reg, media):
    vm = reg.get("vm") or {}
    return any(path and Path(path).resolve() == Path(media).resolve() for path in
               [vm.get("disk"), *(e["path"] for e in vm.get("backing_chain", []))])


def reverify(root, key, job, expected):
    """Refresh proof on disposable overlays of exactly the selected enrolled image."""
    from . import image_activation
    from .locking import try_lock
    from .manager import Manager
    from .vm import verify_template, file_hash

    lock = try_lock(root.parent / ("." + root.name + ".native-qa.lock"))
    if lock is None:
        raise ValueError("Another operation is changing this installation. Wait for it to finish.")

    def locate_registration(old, registry, file_hash, vm, verify_template):
        pending = setup.pending_request(root, key).get("request", {})
        if pending and pending != old.get("setup_request"):
            if (
                not registry.get("failures", {}).get(key)
                or not pending.get("vm_disk")
                or not matches_image(old, pending["vm_disk"])
                or pending.get("vm_sha256") != file_hash(Path(pending["vm_disk"]))
            ):
                raise ValueError(
                    "A different image is pending. Resolve the pending selection before verifying this desktop."
                )
        folder = root / "enrollment" / key
        if json.loads((folder / "endpoint.json").read_bytes()) != vm["guest"]:
            raise ValueError("The saved guest identity changed. Restore this image's original enrollment.")
        progress(root, job, "Checking the enrolled template, backing disks and pinned QEMU tools")
        qemu.tools(vm["qemu"])
        verify_template(vm, always_hash=True)
        for entry in vm.get("backing_chain", []):
            if file_hash(Path(entry["path"])) != contracts.sha(entry["sha256"]):
                raise ValueError("Backing disk checksum differs: " + entry["path"])
        return folder

    with lock:
        image_activation.recover(root)
        path = root/"capabilities.json"
        registry = json.loads(path.read_bytes())
        old = registry["registered"][key]
        if old != expected or not old.get("managed_node") or old.get("project") != "setup":
            raise ValueError("Select the original managed desktop and its enrolled setup fixture.")
        vm = old["vm"]
        if contracts.digest(vm) != old["template"]:
            raise ValueError("The saved VM configuration differs from the registered template.")
        folder = locate_registration(old, registry, file_hash, vm, verify_template)
        store = Manager(root/"smoke", {}, readonly=True)
        config = store.evidence_config(old["smoke"])
        if (not config or config.get("vm") != vm or config.get("app") != "fixture"
                or Path(config["artifact"]["path"]).resolve() != (folder/"fixture").resolve()):
            raise ValueError("The registered setup fixture is missing or belongs to a different VM.")
        args = setup.setup_parser().parse_args(["repair", "--root", str(root)])
        setup.restore_request(args, old)
        inputs = setup.setup_inputs(key, args)
        progress(root, job, "Running fresh desktop, negative, restricted guest and build checks on disposable VMs")
        spec = dict(config=config, project="setup", managed_node=True, endpoint=vm["guest"],
                    actions=setup.desktop_actions(key))
        fresh = setup.verify_provider(root, key, spec)
        fresh.update(setup_inputs=inputs, setup_request=old.get("setup_request", {}),
                     verification_inputs=setup.verification_identity(key))
        if old.get("project_defaults"):
            fresh["project_defaults"] = old["project_defaults"]
        progress(root, job, "Validating new evidence before updating the registration")
        return publish_verified(root, key, registry, fresh, args)


def publish_verified(root, key, registry, fresh, args):
    """Commit under the caller's installation lock after replaying the exact evidence."""
    from . import image_activation
    path = root/"capabilities.json"
    old = registry["registered"][key]
    vm = old["vm"]
    if (fresh.get("template") != old["template"] or fresh.get("vm") != vm
            or not setup.compatible_registration(root, key, fresh, args)
            or json.loads(path.read_bytes()) != registry):
        raise ValueError("The image or evidence changed during verification. Previous registration retained.")
    setup.retain_registration(root, key, old, contracts.digest(old))
    registry["registered"][key] = fresh
    for section in ("requests", "failures", "errors", "unavailable"):
        registry.setdefault(section, {}).pop(key, None)

    def validate():
        if setup.select_registration(root, key) != fresh:
            raise ValueError("The selected desktop changed during registration.")
    image_activation.activate(root, registry, validate)
    # The registry is authoritative. Reconcile its setup-state projection too.
    state_path = root/"setup-state.json"
    if state_path.is_file():
        state = json.loads(state_path.read_bytes())
        state.setdefault("components", {})[key] = fresh
        for section in ("requests", "failures", "errors"):
            state.setdefault(section, {}).pop(key, None)
        image_activation.replace(state_path, image_activation.encoded(state))
    return fresh


def verify(root, key):
    if key not in PROVIDERS:
        raise ValueError("Unknown provider")
    reg = setup.registered_capabilities(root).get(key)
    if not reg:
        raise ValueError("No registered provider here. Connect an existing installation or configure this provider first.")
    if not setup.reusable(root, key, reg, reg.get("setup_inputs")):
        if key == "web":
            raise ValueError("Start Docker Desktop and check that the registered image is available.")
        raise ValueError("Registration could not be verified. Check the saved tool location and disk chain before reconfiguring.")
    if key in ("windows", "linux"):
        setup.select_registration(root, key)
    return reg


def control_digest(reg):
    return contracts.digest([reg[k] for k in ("template", "smoke", "negative_control", "guest_job", "build_role")])


def same_job_controls(root, reg, job, action):
    if action != "infra.setup" or not reg.get("managed_node"):
        return False
    expected = control_digest(reg)
    return any(step.get("controls") == expected for step in steps(root, job))


def desktop_controls(root, key, reg, job, action):
    if reg.get("managed_node"):
        if not same_job_controls(root, reg, job, action):
            reg = reverify(root, key, job, reg)
        return reg, {k: reg[k] for k in ("smoke", "negative_control", "guest_job")}
    progress(root, job, "Running disposable guest, positive and negative controls")
    return reg, exercise(root, key, reg)


def exercise(root, platform, reg):
    """Fresh positive and negative controls in disposable leases, independent of the candidate."""
    from .manager import Manager
    store = Manager(root/"smoke",{},readonly=True)
    config = store.evidence_config(reg["smoke"])
    if not config or contracts.digest(config["vm"]) != reg["template"]:
        raise ValueError("The registered test fixture no longer matches this desktop")
    spec = dict(config=config,project=reg["project"],actions=reg["actions"],build_role=reg["build_role"])
    result = setup.smoke_platform(root,platform,spec)
    return {k:result[k] for k in ("smoke","negative_control","guest_job")}


def _desktop_setup(desktop, action, payload, old):
    return (
        desktop
        and action == "infra.setup"
        and payload.get("authorize") is True
        and payload.get("licenses") is True
        and payload.get("media")
        and not payload.get("tools")
        and matches_image(old, payload["media"])
    )


def _resolve_folder(payload, env):
    folder = payload.get("docker") or locations.find("docker")
    cli = locations.resolve("docker", folder)
    if cli:
        env["SUPERVISOR_DOCKER_ROOT"] = str(cli)
    elif locations.find("docker"):
        raise ValueError("Docker already exists. Choose its folder containing the Docker CLI.")
    elif payload.get("install_docker") is not True:
        raise ValueError("Docker was not found. Choose its folder or explicitly authorize installation.")
    elif folder:
        if not Path(folder).is_absolute():
            raise ValueError("Choose an absolute Docker installation directory.")
        if Path(folder) != locations.defaults()["docker"]:
            env["SUPERVISOR_DOCKER_INSTALL"] = folder
            env["SUPERVISOR_DOCKER_ROOT"] = folder
    return folder


def run(root, action, payload, job):
    if action == "infra.install_qemu":
        progress(root,job,"Installing QEMU with Windows Package Manager")
        return install_qemu(payload)
    key = payload.get("platform")
    if key not in PROVIDERS:
        raise ValueError("Choose a testing platform")
    stamp = root/("health-"+key+".json")
    record = {"ok":False}

    def record_setup(desktop, old, key, record):
        refresh = desktop and action == "infra.check" and old.get("managed_node")
        reg = old if refresh else verify(root, key)
        if key in ("windows", "linux"):
            reg, record["controls"] = desktop_controls(root, key, reg, job, action)
        roles = (
            ["Build", "Guest execution", "Desktop interaction"]
            if key in ("windows", "linux")
            else ["Browser", "HTTP"]
            if key in ("web", "static_web")
            else ["Device"]
        )
        record.update(ok=True, registration=contracts.digest(reg), roles=roles)

    try:
        old = setup.registered_capabilities(root).get(key)
        desktop = key in ("windows", "linux") and old and old.get("vm", {}).get("qemu")
        if (_desktop_setup(desktop, action, payload, old)):
            progress(root, job, "Recognized an enrolled disk. Reusing the registered template without setup")
            action = "infra.check"
        if action == "infra.setup":
            if payload.get("guided") is True:
                from .onboard_image import prepare
                payload = prepare(root, payload, lambda label: progress(root,job,label))
            if key in ("windows","linux"):
                converting = str(payload.get("media","")).lower().endswith((".vhd",".vhdx"))
                progress(root,job,"Checking tools and hashing selected media",10 if converting else 65)
            else:
                progress(root,job,"Checking prerequisites",15)
            args = command(root, payload, lambda label, percent: progress(root, job, label, percent))
            env = os.environ.copy()
            if key in ("windows","linux"):
                env["SUPERVISOR_SETUP_JOB"] = job
            if key == "web":
                folder = _resolve_folder(payload, env)
            progress(root,job,"Preparing the provider and running setup checks", 72 if key in ("windows","linux") else 25)
            logs = root/"console-logs"
            logs.mkdir(exist_ok=True)
            with (logs/(job+".log")).open("wb") as out:
                result = subprocess.run(args, env=env, stdout=out, stderr=subprocess.STDOUT, timeout=7200,
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if result.returncode:
                state = root/"setup-state.json"
                if state.is_file():
                    failure = json.loads(state.read_text(encoding="utf-8")).get("failures",{}).get(key)
                    if failure:
                        raise ValueError(failure["operation"]+" — "+failure["observed"][:240]+" "+failure["action"])
                raise ValueError("Setup failed. Inspect console-logs/"+job+".log and correct the reported prerequisite.")
            if key == "web" and locations.resolve("docker", folder):
                locations.remember("docker",folder)
            if key in ("windows","linux") and payload.get("qemu"):
                locations.remember("qemu",payload["qemu"])
        progress(root,job,"Verifying registration and dependencies", 90)
        record_setup(desktop, old, key, record)
        progress(root,job,"Verification passed", 100)
        return {"platform":key, "state":"ready"}
    except Exception as exc:
        record["error"] = setup.safe_detail(exc)[:400]
        progress(root,job,"Stopped before verification completed")
        raise
    finally:
        record["checked"] = time.time()
        temp = stamp.with_suffix(".tmp")
        temp.write_text(json.dumps(record))
        temp.replace(stamp)
