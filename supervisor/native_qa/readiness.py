"""Operator-authorized provisioning and expiring checks of registered capabilities."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from . import contracts, qemu, setup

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
    if (os.name != "nt" or payload != {"platform":"qemu","authorize":True,"licenses":True}
            or not shutil.which("winget.exe")):
        raise ValueError("Windows Package Manager and installation consent are required")
    result = subprocess.run([shutil.which("winget.exe"),"install","--exact","--id","SoftwareFreedomConservancy.QEMU",
        "--source","winget","--accept-source-agreements","--accept-package-agreements","--disable-interactivity"],
        stdin=subprocess.DEVNULL,capture_output=True,timeout=1200)
    if result.returncode:
        raise ValueError("WinGet could not install QEMU. Use the linked installer and specify its directory.")
    return {"state":"installed"}


def host(root):
    binary = shutil.which("qemu-system-x86_64")
    folder = os.environ.get("SUPERVISOR_QEMU_ROOT") or (str(Path(binary).parent) if binary else "")
    if not folder and os.name == "nt":
        default = Path(os.environ.get("ProgramFiles", "C:/Program Files"))/"qemu"
        if (default/"qemu-system-x86_64.exe").is_file():
            folder = str(default)
    return {**resources(), "cpu": os.cpu_count(), "disk": shutil.disk_usage(root).free//2**30,
            "qemu": folder, "accel": "whpx" if os.name == "nt" else "kvm"}


def inventory(root):
    regs = setup.registered_capabilities(root)
    result = {}
    for key in PROVIDERS:
        stamp = root/("health-"+key+".json")
        record = json.loads(stamp.read_text()) if stamp.exists() else {}
        reg = regs.get(key)
        current = (reg and record.get("registration") == contracts.digest(reg)
                   and 0 <= time.time()-record.get("checked", 0) < 3600)
        status = "ready" if current and record.get("ok") else "attention" if reg else "not configured"
        if record.get("error") and not record.get("ok"):
            status = "error"
        result[key] = {"status":status, "checked":record.get("checked"), "reason":record.get("error"),
                       "roles":record.get("roles", []) if status == "ready" else []}
    return result


def command(root, payload):
    key = payload["platform"]
    if key not in PROVIDERS or payload.get("authorize") is not True or payload.get("licenses") is not True:
        raise ValueError("Installation and license authorization required")
    args = [sys.executable, "-B", str(Path(__file__).resolve().parents[2]/"tools/native_setup.py"),
            "install", "--components", key, "--root", str(root), "--authorize", "--accept-licenses", "--retry-failed"]
    if key in ("windows", "linux"):
        spec = qemu.toolchain(payload.get("qemu"), payload.get("accel"))
        args += ["--qemu-root", spec["root"], "--qemu-accel", spec["accel"]]
        media = Path(payload["media"]).resolve(strict=True)
        if not media.is_file() or media.suffix.lower() not in ((".iso", ".qcow2") if key == "windows" else (".qcow2",)):
            raise ValueError("Select a clean QCOW2 image or Windows installation ISO")
        if media.suffix.lower() == ".iso":
            index = int(payload.get("index", 1))
            if not 1 <= index <= 256:
                raise ValueError("Select a Windows image index from 1 to 256")
            args += ["--windows-install-iso", str(media), "--windows-install-sha256", qemu.sha(media),
                     "--windows-image-index", str(index)]
        else:
            args += ["--vm-disk", str(media), "--vm-sha256", qemu.sha(media)]
        if key == "linux" and payload.get("tools"):
            tools = Path(payload["tools"]).resolve(strict=True)
            if not tools.is_file() or tools.suffix.lower() != ".zip":
                raise ValueError("Select the Linux tools ZIP")
            args += ["--guest-linux-tools", str(tools), "--guest-linux-tools-sha256", qemu.sha(tools)]
    elif key == "static_web" and payload.get("browser"):
        args += ["--browser", str(Path(payload["browser"]).resolve(strict=True))]
    return args


def verify(root, key):
    if key not in PROVIDERS:
        raise ValueError("Unknown provider")
    reg = setup.registered_capabilities(root).get(key)
    if not reg or not setup.reusable(root, key, reg, reg.get("setup_inputs")):
        raise ValueError("Readiness checks failed. Check the image, tools and enrollment, then run setup again.")
    if key in ("windows", "linux"):
        setup.select_registration(root, key)
    return reg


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


def run(root, action, payload, job):
    if action == "infra.install_qemu":
        return install_qemu(payload)
    key = payload.get("platform")
    if key not in PROVIDERS:
        raise ValueError("Choose a testing platform")
    stamp = root/("health-"+key+".json")
    record = {"ok":False}
    try:
        if action == "infra.setup":
            args = command(root, payload)
            logs = root/"console-logs"
            logs.mkdir(exist_ok=True)
            with (logs/(job+".log")).open("wb") as out:
                result = subprocess.run(args, stdout=out, stderr=subprocess.STDOUT, timeout=7200)
            if result.returncode:
                state = root/"setup-state.json"
                if state.is_file():
                    failure = json.loads(state.read_text(encoding="utf-8")).get("failures",{}).get(key)
                    if failure:
                        raise ValueError(failure["operation"]+" — "+failure["observed"][:240]+" "+failure["action"])
                raise ValueError("Setup failed. Inspect console-logs/"+job+".log and correct the reported prerequisite.")
        reg = verify(root, key)
        if key in ("windows","linux"):
            record["controls"] = exercise(root,key,reg)
        roles = (["Build", "Guest execution", "Desktop interaction"] if key in ("windows","linux")
                 else ["Browser", "HTTP"] if key in ("web","static_web") else ["Device"])
        record.update(ok=True, registration=contracts.digest(reg), roles=roles)
        return {"platform":key, "state":"ready"}
    except Exception as exc:
        record["error"] = setup.safe_detail(exc)[:400]
        raise
    finally:
        record["checked"] = time.time()
        temp = stamp.with_suffix(".tmp")
        temp.write_text(json.dumps(record))
        temp.replace(stamp)
