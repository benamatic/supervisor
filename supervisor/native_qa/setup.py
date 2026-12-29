"""Explicitly authorized, resumable native infrastructure setup."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent
MANIFEST = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))


def host():
    return {"Windows": "windows", "Linux": "linux", "Darwin": "macos"}.get(platform.system(), "unknown")


def run(args, *, env=None, input=None, timeout=300):
    if args[0] == "docker":
        from .locations import docker
        args = [docker(), *args[1:]]
    try:
        p = subprocess.run([str(a) for a in args], input=input, env=env, text=True,
                           errors="replace", capture_output=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"{Path(str(args[0])).name} timed out after {timeout}s") from exc
    if p.returncode:
        # Some native tools write errors to stdout. Avoid echoing command arguments.
        detail = safe_detail(p.stderr or p.stdout)
        raise RuntimeError(f"{Path(str(args[0])).name} failed ({p.returncode}): {detail}")
    return p.stdout.strip()


def safe_detail(value):
    import re
    value = re.sub(r"(?i)(password|passwd|token|secret|authorization|api[_-]?key)(\s*[:=]\s*)\S+",
                   r"\1\2[redacted]", str(value))
    value = re.sub(r"-----BEGIN [^-]*PRIVATE KEY-----[\s\S]*?-----END [^-]*PRIVATE KEY-----",
                   "[redacted key]", value)
    return value[-1500:].strip() or "No diagnostic output"


def docker_path():
    """Include the standard Desktop CLI location after an authorized install."""
    candidates = ([Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Docker/Docker/resources/bin"]
                  if host() == "windows" else [Path("/Applications/Docker.app/Contents/Resources/bin")]
                  if host() == "macos" else [])
    for directory in candidates:
        if directory.is_dir() and str(directory) not in os.environ.get("PATH", "").split(os.pathsep):
            os.environ["PATH"] = str(directory) + os.pathsep + os.environ.get("PATH", "")


def capability_version(command):
    try:
        return {"available": True, "version": run(command, timeout=10)[:300]}
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        return {"available": False, "reason": safe_detail(exc)}


def _desktop_supported(system, machine):
    return (
        system in ("windows", "linux")
        and machine in ("amd64", "x86_64")
        or system == "macos"
        and machine in ("arm64", "aarch64")
    )


def diagnostics(root, qemu_root=None, components=None):
    system = host()
    if components is None or "web" in components:
        docker_path()
    machine = platform.machine().lower()
    supported = (_desktop_supported(system, machine))
    existing = root
    while not existing.exists():
        existing = existing.parent
    disk = shutil.disk_usage(existing).free
    report = {"host": system, "architecture": machine, "supported": supported,
              "free_bytes": disk, "capabilities": {}, "issues": []}
    try:
        if system == "windows":
            import ctypes
            class MemoryStatus(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                    (name, ctypes.c_ulonglong) for name in ("total", "available", "page_total", "page_available",
                                                           "virtual_total", "virtual_available", "extended")]
            status = MemoryStatus()
            status.length = ctypes.sizeof(status)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                raise OSError("Memory status unavailable")
            report["memory_bytes"] = status.total
            report["available_memory_bytes"] = status.available
        elif system == "linux":
            report["memory_bytes"] = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
        elif system == "macos":
            report["memory_bytes"] = int(run(["sysctl", "-n", "hw.memsize"], timeout=10))
    except (OSError, ValueError, AttributeError):
        report["issues"].append("Memory detection unavailable")
    if disk < 10 * 1024**3:
        report["issues"].append("Less than 10 GiB free; native images may require substantially more space.")
    if not supported:
        report["issues"].append("Unsupported host architecture")
    if components is None or set(components) & {"windows", "linux"}:
        from .qemu import toolchain
        try:
            qemu = toolchain(qemu_root)
            report["capabilities"]["portable_qemu"] = {"available": True, "root": qemu["root"], "accel": qemu["accel"]}
        except (OSError, ValueError) as exc:
            report["capabilities"]["portable_qemu"] = {"available": False, "reason": str(exc)}
    requested = {"docker": "web", "compose": "web", "qemu": "linux", "xcode": "ios"}
    platform_only = {"qemu": "linux", "xcode": "macos"}
    for name, command in {"docker": ["docker", "version", "--format", "{{.Server.Version}}"],
                          "compose": ["docker", "compose", "version", "--short"],
                          "qemu": ["qemu-system-x86_64", "--version"],
                          "xcode": ["xcodebuild", "-version"]}.items():
        if components is not None and requested[name] not in components:
            report["capabilities"][name] = {"available": False, "reason": "Not requested"}
            continue
        if platform_only.get(name, system) != system:
            continue
        report["capabilities"][name] = capability_version(command)
    report["capabilities"]["kvm"] = {"available": system == "linux" and os.access("/dev/kvm", os.R_OK | os.W_OK)}
    from .locations import find
    report["capabilities"]["docker_cli"] = {"available": bool(find("docker"))}
    if components is None or "android" in components:
        for name, command in {"adb": ["adb", "version"], "emulator": ["emulator", "-version"],
                              "qemu_img": ["qemu-img", "--version"]}.items():
            report["capabilities"][name] = capability_version(command)
    report["capabilities"]["chromium"] = {"available": bool(shutil.which("chromium") or shutil.which("google-chrome")
        or (system == "windows" and (Path(os.environ.get("ProgramFiles", "C:/Program Files"))
            / "Google/Chrome/Application/chrome.exe").is_file()))}
    report["issues"].append("Desktop templates require licensed OS images and an interactive guest session.")
    return report


def _transfer_report(response, target, report):
    import time
    started = time.monotonic()
    total = int(getattr(response, "headers", {}).get("Content-Length") or 0)
    last = started

    def update(count):
        nonlocal last
        now = time.monotonic()
        if now - last >= 1 or count == total:
            last = now
            remaining = (total - count) * (now - started) / count if total >= count else None
            report(target.name, count, total, remaining)

    return update


def download(url, destination, algorithm, expected, report=None):
    if not url.startswith("https://") or len(expected) != hashlib.new(algorithm).digest_size * 2:
        raise ValueError("Invalid pinned download")
    tmp = destination.with_suffix(destination.suffix + ".tmp")
    h = hashlib.new(algorithm)
    try:
        with urllib.request.urlopen(url, timeout=60) as response, tmp.open("wb") as out:
            update = _transfer_report(response, destination, report) if report else None
            while chunk := response.read(1024 * 1024):
                h.update(chunk)
                out.write(chunk)
                if update:
                    update(out.tell())
        if h.hexdigest() != expected:
            raise ValueError("Downloaded artifact checksum differs from manifest")
        tmp.replace(destination)
    finally:
        tmp.unlink(missing_ok=True)


def unpack(archive, destination):
    """Extract only within a fresh managed directory."""
    destination.mkdir(parents=True, exist_ok=False)
    if archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            for member in z.infolist():
                path = (destination / member.filename).resolve()
                if not path.is_relative_to(destination.resolve()) or (member.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError("Unsafe archive member")
            z.extractall(destination)
            if os.name != "nt":
                for member in z.infolist():
                    path = destination / member.filename
                    mode = (member.external_attr >> 16) & 0o777
                    if mode and path.is_file():
                        path.chmod(mode)
    else:
        with tarfile.open(archive) as t:
            t.extractall(destination, filter="data")


def docker_install(system, authorize, installer=None, installer_sha=None):
    if not authorize:
        raise ValueError("Administrator and license authorization required")
    if system == "windows":
        run(["winget", "install", "--id", "Docker.DockerDesktop", "--exact", "--version",
             MANIFEST["docker"]["windows_desktop"], "--accept-source-agreements",
             "--accept-package-agreements", *(
                 ["--location", os.environ["SUPERVISOR_DOCKER_INSTALL"]] if os.environ.get("SUPERVISOR_DOCKER_INSTALL") else [])], timeout=1800)
    elif system == "linux":
        release = platform.freedesktop_os_release()
        if os.geteuid() != 0 or release.get("ID") != "ubuntu" or release.get("VERSION_ID") != "24.04":
            raise ValueError("Docker installation requires root on Ubuntu 24.04")
        key = Path("/etc/apt/keyrings/docker-supervisor.asc")
        source = Path("/etc/apt/sources.list.d/docker-supervisor.sources")
        key.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as td:
            temp = Path(td) / "docker.asc"
            download("https://download.docker.com/linux/ubuntu/gpg", temp, "sha256",
                     "1500c1f56fa9e26b9b8f42452a553675796ade0807cdce11975eb98170b3a570")
            if key.exists() and key.read_bytes() != temp.read_bytes():
                raise ValueError("Existing Supervisor Docker key differs")
            key.write_bytes(temp.read_bytes())
        contents = ("Types: deb\nURIs: https://download.docker.com/linux/ubuntu\n"
                    "Suites: noble\nComponents: stable\nArchitectures: amd64\n"
                    f"Signed-By: {key}\n")
        if source.exists() and source.read_text() != contents:
            raise ValueError("Existing Supervisor Docker source differs")
        source.write_text(contents)
        run(["apt-get", "update"], timeout=900)
        run(["apt-get", "install", "-y", *[f"{k}={v}" for k, v in
             MANIFEST["docker"]["ubuntu_packages"].items()]], timeout=1800)
    elif system == "macos":
        from .build import sha
        if not installer or not installer_sha or sha(installer) != installer_sha:
            raise ValueError("Supply an authorized --docker-installer DMG and --docker-installer-sha256")
        destination = Path("/Applications/Docker.app")
        if destination.exists():
            raise ValueError("Docker Desktop already exists; repair its authorized installation")
        with tempfile.TemporaryDirectory() as temp:
            mount = Path(temp) / "mount"
            mount.mkdir()
            run(["hdiutil", "attach", "-readonly", "-nobrowse", "-mountpoint", mount, installer], timeout=120)
            try:
                run(["codesign", "--verify", "--deep", "--strict", mount / "Docker.app"], timeout=120)
                run(["ditto", mount / "Docker.app", destination], timeout=600)
            finally:
                run(["hdiutil", "detach", mount], timeout=120)
    else:
        raise ValueError("Docker host installation is unavailable on this host")


def docker_ready(authorize):
    """Start only the authorized installed Docker engine, then wait for its API."""
    import time
    docker_path()
    try:
        run(["docker", "version", "--format", "{{.Server.Version}}"], timeout=10)
        return
    except (OSError, RuntimeError):
        if not authorize:
            raise
    if host() == "windows":
        desktop = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Docker/Docker/Docker Desktop.exe"
        if not desktop.is_file():
            raise ValueError("Docker Desktop is missing; authorize its installation")
        subprocess.Popen([str(desktop)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=subprocess.CREATE_NO_WINDOW)
    elif host() == "macos":
        run(["open", "-a", "Docker"], timeout=30)
    elif host() == "linux":
        if os.geteuid() != 0:
            raise ValueError("Start the authorized Docker service or run repair as root")
        run(["systemctl", "start", "docker"], timeout=60)
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            run(["docker", "version", "--format", "{{.Server.Version}}"], timeout=5)
            return
        except (OSError, RuntimeError):
            time.sleep(2)
    raise ValueError("Docker engine did not become available; inspect the Docker service and repair")


def desktop_host(enable, qemu_root=None, accel=None):
    """Validate the QEMU toolchain without enabling Windows Hyper-V."""
    from .qemu import toolchain
    if host() not in ("windows", "linux"):
        raise ValueError("QEMU desktop guests require Windows or Linux")
    spec = toolchain(qemu_root, accel)
    if spec["accel"] == "tcg":
        return spec
    if host() == "linux" and not os.access("/dev/kvm", os.R_OK | os.W_OK):
        raise ValueError("QEMU requires access to /dev/kvm")
    if host() == "windows":
        import ctypes
        def whpx_available():
            try:
                dll = ctypes.WinDLL("WinHvPlatform.dll")
                value, size = ctypes.c_int(), ctypes.c_uint()
                return dll.WHvGetCapability(0, ctypes.byref(value), ctypes.sizeof(value), ctypes.byref(size)) == 0 and bool(value.value)
            except OSError:
                return False
        if not whpx_available():
            if enable:
                run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                     "$ErrorActionPreference='Stop'; $r=Enable-WindowsOptionalFeature -Online "
                     "-FeatureName HypervisorPlatform -All -NoRestart; if ($r.RestartNeeded) { exit 3010 }"], timeout=300)
            if not whpx_available():
                raise ValueError("WHPX is unavailable. Enable Windows Hypervisor Platform and virtualization, "
                                 "restart if required, then repair.")
    return spec


def internal_switch(name, enable, address=None):
    """Reuse a dedicated internal switch, or create one with explicit host authorization."""
    from . import contracts as c
    import ipaddress
    c.identifier(name)
    if address:
        address = str(ipaddress.IPv4Interface(address))
    env = dict(os.environ, SQA_SWITCH=name, SQA_ENABLE="1" if enable else "0", SQA_ADDRESS=address or "")
    run(["powershell", "-NoProfile", "-NonInteractive", "-Command", """
        $ErrorActionPreference='Stop'
        $s = Get-VMSwitch -Name $env:SQA_SWITCH -ErrorAction SilentlyContinue
        if (-not $s) {
            if ($env:SQA_ENABLE -ne '1' -or -not $env:SQA_ADDRESS) { throw 'Authorize switch creation and supply --vm-host-address' }
            $s = New-VMSwitch -Name $env:SQA_SWITCH -SwitchType Internal
        }
        if ($s.SwitchType -ne 'Internal') { throw 'An internal switch is required' }
        if ($env:SQA_ADDRESS) {
            $parts = $env:SQA_ADDRESS.Split('/')
            $adapter = 'vEthernet (' + $env:SQA_SWITCH + ')'
            $ip = Get-NetIPAddress -InterfaceAlias $adapter -AddressFamily IPv4 -ErrorAction SilentlyContinue |
                  Where-Object IPAddress -eq $parts[0]
            if (-not $ip) {
                if ($env:SQA_ENABLE -ne '1') { throw 'Authorize the host adapter address' }
                New-NetIPAddress -InterfaceAlias $adapter -IPAddress $parts[0] -PrefixLength ([int]$parts[1]) | Out-Null
            }
        }
    """], env=env, timeout=120)


def mobile(root, system, accept):
    if system not in ("windows", "linux"):
        raise ValueError("Android bootstrap currently supports x64 Windows and Linux")
    if not accept:
        raise ValueError("Review Android SDK licenses and pass --accept-licenses")
    tools = root / "mobile"
    tools.mkdir(exist_ok=True)
    suffix = ".exe" if system == "windows" else ""
    with tempfile.TemporaryDirectory(dir=tools) as td:
        temp = Path(td)
        for kind, entry, base in (
            ("node", MANIFEST["android"]["node_archives"][system], "https://nodejs.org/dist/v24.15.0/"),
            ("java", MANIFEST["android"]["java_archives"][system],
             "https://github.com/adoptium/temurin17-binaries/releases/download/jdk-17.0.21.1%2B2/"),
        ):
            final = tools / kind
            marker = final / ".sha256"
            if marker.exists() and marker.read_text() == entry["sha256"]:
                continue
            archive = temp / entry["file"]
            download(base + entry["file"], archive, "sha256", entry["sha256"])
            unpack(archive, temp / kind)
            if final.exists():
                shutil.rmtree(final)
            (temp / kind).replace(final)
            marker.write_text(entry["sha256"])
        node = next((tools / "node").rglob("node" + suffix))
        java = next((tools / "java").rglob("java" + suffix))
        sdk = tools / "sdk"
        sdkmanager = sdk / "cmdline-tools" / "19.0" / "bin" / ("sdkmanager.bat" if suffix else "sdkmanager")
        if not sdkmanager.exists():
            entry = MANIFEST["android"]["archives"][system]
            archive = temp / entry["file"]
            download("https://dl.google.com/android/repository/" + entry["file"], archive, "sha1", entry["sha1"])
            unpack(archive, temp / "sdk")
            sdkmanager.parent.parent.parent.mkdir(parents=True, exist_ok=True)
            (temp / "sdk" / "cmdline-tools").replace(sdkmanager.parent.parent)
        env = dict(os.environ, JAVA_HOME=str(java.parent.parent), ANDROID_HOME=str(sdk),
                   ANDROID_SDK_ROOT=str(sdk), ANDROID_AVD_HOME=str(tools / "avd"))
        env["PATH"] = str(node.parent) + os.pathsep + str(java.parent) + os.pathsep + env.get("PATH", "")
        if not ((sdk / "build-tools/35.0.0").is_dir() and (sdk / "platforms/android-35/android.jar").is_file()
                and (sdk / "emulator").is_dir() and (sdk / "platform-tools").is_dir()
                and (sdk / "system-images/android-35/google_apis/x86_64").is_dir()):
            run([sdkmanager, "--licenses"], env=env, input="y\n" * 100, timeout=900)
            run([sdkmanager, *MANIFEST["android"]["packages"]], env=env, input="y\n" * 100, timeout=3600)
        appium = tools / "appium"
        appium.mkdir(exist_ok=True)
        for name in ("package.json", "package-lock.json"):
            shutil.copyfile(HERE / "appium" / name, appium / name)
        npm = next((tools / "node").rglob("npm-cli.js"))
        env.pop("APPIUM_HOME", None)
        lock_hash = hashlib.sha256((appium / "package-lock.json").read_bytes()).hexdigest()
        marker = appium / ".lock-sha256"
        if not (marker.exists() and marker.read_text() == lock_hash and (appium / "node_modules/appium").is_dir()):
            subprocess.run([str(node), str(npm), "ci", "--ignore-scripts", "--no-audit", "--no-fund"],
                           cwd=appium, env=env, check=True, timeout=1800, capture_output=True)
            marker.write_text(lock_hash)
        avdmanager = sdkmanager.with_name("avdmanager.bat" if suffix else "avdmanager")
        Path(env["ANDROID_AVD_HOME"]).mkdir(exist_ok=True)
        if not (tools / "avd" / "supervisor-api35.ini").exists():
            run([avdmanager, "create", "avd", "--name", "supervisor-api35", "--package",
                 "system-images;android-35;google_apis;x86_64", "--device", "pixel_6"], env=env,
                input="no\n", timeout=600)
    return {"sdk": str(sdk), "avd": "supervisor-api35", "appium": str(appium), "node": str(node)}


def browser(root, authorize):
    if not authorize:
        raise ValueError("Browser image build requires --authorize")
    source_hash = hashlib.sha256()
    for name in ("Dockerfile.browser", "browser_runner.py", "requirements-browser.txt"):
        source_hash.update((HERE / name).read_bytes())
    tag = "supervisor-qa-browser:" + source_hash.hexdigest()[:20]
    try:
        image = run(["docker", "image", "inspect", "--format", "{{.Id}}", tag], timeout=20)
    except RuntimeError:
        image = ""
    if not image:
        run(["docker", "build", "--file", str(HERE / "Dockerfile.browser"), "--tag", tag, str(HERE)], timeout=3600)
        image = run(["docker", "image", "inspect", "--format", "{{.Id}}", tag], timeout=20)
    if not image.startswith("sha256:") or len(image) != 71:
        raise ValueError("Docker did not return an immutable browser image identity")
    smoke = ("from playwright.sync_api import sync_playwright; "
             "p=sync_playwright().start(); b=p.chromium.launch(); c=b.new_context(); "
             "page=c.new_page(); page.set_content('<button onclick=\"this.textContent=\\'Done\\'\">Start</button>'); "
             "page.get_by_role('button').click(); assert page.get_by_role('button').inner_text()=='Done'; "
             "c.close(); b.close(); p.stop()")
    run(["docker", "run", "--rm", "--network", "none", "--read-only", "--tmpfs", "/tmp",
         "--entrypoint", "python", image, "-c", smoke], timeout=60)
    evidence = web_smoke(root, image)
    return {"image": image, "tag": tag, "verified": True, "evidence": evidence}


def web_smoke(root, browser_image):
    """Exercise the same Compose and assertion boundary used by candidate reviews."""
    from . import contracts as c
    from .manager import Manager
    from .web import Compose
    import uuid
    tag = "supervisor-qa-smoke:" + uuid.uuid4().hex
    receipts = []
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as temporary:
        temporary = Path(temporary)
        (temporary / "index.html").write_text(
            """<button onclick="document.querySelector('#status').textContent='Cancelled'">Cancel</button>
            <div id="status">Playing</div>""", encoding="utf-8")
        (temporary / "Dockerfile").write_text(
            "FROM " + MANIFEST["browser"]["base"] + "\nCOPY index.html /app/index.html\n"
            'ENTRYPOINT ["python", "-m", "http.server", "8080", "--directory", "/app"]\n', encoding="utf-8")
        try:
            run(["docker", "build", "--network", "none", "--tag", tag, temporary], timeout=180)
            image = run(["docker", "image", "inspect", "--format", "{{.Id}}", tag])
            candidate = {"source_id": "0" * 64, "tree_id": "0" * 64, "candidate_id": "setup-smoke"}
            config = {"candidate": candidate, "build": c.digest(image), "artifact_sha256": c.digest(image),
                      "services": {"app": image}, "browser_image": browser_image,
                      "target": {"service": "app", "port": 8080}}
            manager = Manager(root / "web-smoke", {"web": Compose(temporary / "compose")}, 1, 4096)
            actions = [{"operation": "navigate", "path": "/"}, {"operation": "click", "selector": "role:button:Cancel"},
                       {"operation": "assert", "selector": "#status", "operator": "equal", "expected": "Cancelled"}]
            for expected in ("Cancelled", "Completed"):
                plan = [*actions[:-1], dict(actions[-1], expected=expected)]
                lease = manager.acquire("setup", "web", candidate, config, 2048)
                evidence = manager.execute(lease, "setup-smoke", plan)
                receipts.append(evidence)
                binding = dict(project="setup", platform="web", candidate=candidate, config=config,
                               test_id="setup-smoke", actions=plan)
                if not manager.matches(evidence, **binding, failed=expected == "Completed"):
                    raise ValueError("Compose behavioral smoke failed")
        finally:
            try:
                run(["docker", "image", "rm", tag], timeout=30)
            except (RuntimeError, OSError, subprocess.SubprocessError):
                pass
    return receipts


def restricted_job(platform):
    """A fixture-only interactive role probe executed by the restricted job runner."""
    source = """import os,sys
if os.name == 'nt':
 import ctypes
 user32=ctypes.windll.user32
 user32.OpenInputDesktop.restype=ctypes.c_void_p
 desktop=user32.OpenInputDesktop(0,False,1)
 if not desktop: raise RuntimeError('Interactive restricted account desktop unavailable')
 user32.CloseDesktop.argtypes=[ctypes.c_void_p]
 user32.CloseDesktop(desktop)
else:
 import gi
 gi.require_version('Gdk','3.0')
 from gi.repository import Gdk
 if not os.environ.get('DISPLAY') or Gdk.Display.open(os.environ['DISPLAY']) is None:
  raise RuntimeError('Interactive restricted account display unavailable')
print('restricted guest job ready')
"""
    return {"files": [{"path": "role_probe.py", "content": source}],
            "argv": ["{python}", "{job}/role_probe.py"], "mode": "interactive", "timeout": 20,
            "observation": {"stream": "stdout", "operator": "contains", "expected": "restricted guest job ready"}}


def restricted_job_probe(manager, platform, config, stop=lambda: False):
    from . import contracts as c
    from .integration import readiness_receipt, GuestReadinessError
    job = restricted_job(platform)
    candidate = config["candidate"]
    test = c.digest(["restricted-job-readiness", platform, job])
    lease = manager.acquire("setup", platform, candidate, config, min(4096, manager.max_memory_mb), 600)
    evidence = manager.execute(lease, test, job, stop=stop)
    detail = json.loads(Path(manager.describe(evidence)["artifact"]).read_text(encoding="utf-8"))
    record = {"template": c.digest(config["vm"]), "job": c.digest(job), "evidence": evidence,
              "status": "inconclusive"}
    try:
        readiness_receipt(detail, evidence)
        if not manager.verify(evidence, project="setup", platform=platform, candidate=candidate,
                              config=config, test_id=test, actions=job):
            raise GuestReadinessError("Restricted guest job readiness receipt is invalid: " + evidence)
    except GuestReadinessError as exc:
        record["reason"] = str(exc)
    else:
        record["status"] = "passed"
    return record


def verify_provider(root, platform, spec):
    """Only the fixed managed Windows fixture can share a verification lease."""
    if platform == "windows" and spec.get("managed_node") and spec.get("project") == "setup":
        from . import windows_checks
        if windows_checks.eligible(spec):
            return windows_checks.run(root, spec)
    return smoke_platform(root, platform, spec)


def smoke_platform(root, platform, spec):
    """Run an operator-provided known-good application in the actual provider."""
    from . import contracts as c
    from .manager import Manager
    from .remote import Node
    from .vm import VM, backend_for
    if spec.get("build"):
        from .build import Builds
        source = Path(spec["source"]).resolve(strict=True)
        files = {}
        for path in sorted(source.rglob("*")):
            if path.is_symlink():
                raise ValueError("Smoke source contains a symbolic link")
            if path.is_file():
                files[path.relative_to(source).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
        candidate = {"source_id": c.digest(files), "tree_id": c.digest(files), "candidate_id": "setup-smoke"}
        config = Builds(root / "smoke-build").resolve(candidate, spec["build"], source, files)
    else:
        config = spec["config"]
        candidate = config["candidate"]
    artifact = Path(config["artifact"]["path"])
    from .build import sha
    if sha(artifact) != c.sha(config["artifact"]["sha256"]):
        raise ValueError("Smoke artifact checksum differs")
    if platform in ("android", "ios"):
        provider = Node(spec["endpoint"], platform)
    elif platform in ("windows", "linux") and host() in ("windows", "linux"):
        from .vm import backend_for
        provider = VM(root / "smoke-vms", platform, backend_for(config["vm"]))
    else:
        raise ValueError("Host cannot provision this platform")
    manager = Manager(root / "smoke", {platform: provider}, 1, spec.get("memory_mb", 4096))
    lease = manager.acquire(spec["project"], platform, candidate, config, spec.get("memory_mb", 4096))
    from . import guest_jobs
    actions = guest_jobs.plan(platform, spec.get("guest_job") or spec["actions"])
    evidence = manager.execute(lease, c.digest(["setup-smoke", actions]), actions)
    if not manager.verify(evidence, project=spec["project"], platform=platform, candidate=candidate,
                          config=config, test_id=c.digest(["setup-smoke", actions]), actions=actions):
        detail = manager.describe(evidence)
        diagnostic = detail.get("diagnostics") or {}
        raise ValueError("Native smoke assertion failed: " + evidence + " " +
                         str(diagnostic.get("exception") or detail["status"])[:1000])
    negative = negative_control(actions)
    negative_id = c.digest(["setup-negative", negative])
    lease = manager.acquire(spec["project"], platform, candidate, config, spec.get("memory_mb", 4096))
    control = manager.execute(lease, negative_id, negative)
    if not manager.matches(control, project=spec["project"], platform=platform, candidate=candidate,
                           config=config, test_id=negative_id, actions=negative, failed=True):
        raise ValueError("Native negative control did not produce an assertion failure")
    result = {"smoke": evidence, "negative_control": control, "actions": actions, "project": spec["project"],
              "endpoint": c.digest(spec.get("endpoint")),
              "template": c.digest(config.get("vm")), "verified": True}
    if spec.get("managed_node"):
        result["managed_node"] = spec["managed_node"]
        result["node"] = spec["endpoint"]
        if platform in ("windows", "linux"):
            result["vm"] = config["vm"]
    if platform in ("windows", "linux"):
        result["guest_job"] = restricted_job_probe(manager, platform, config)
        if result["guest_job"]["status"] != "passed":
            raise ValueError("Restricted interactive role failed: " + result["guest_job"].get("reason", "unknown"))
        result["build_role"] = spec.get("build_role")
        if result["build_role"] is None:
            import time
            import uuid
            build_provider = VM(root / "smoke-build-vms", platform, backend_for(config["vm"]))
            build_lease = {"id": uuid.uuid4().hex, "config": json.dumps(config),
                           "memory": 4096, "expires": time.time() + 600}
            try:
                result["build_role"] = build_role_probe(build_provider.boot(build_lease), platform, config["vm"])
            finally:
                build_provider.destroy(build_lease)
        if result["build_role"]["status"] != "passed":
            raise ValueError("Restricted build role is unverified; prepare the guest with the managed build fixture")
    if spec.get("project_build"):
        if spec["project_build"].get("deployment", {}).get("kind") != platform:
            raise ValueError("Project build deployment differs from smoke platform")
        result["project_defaults"] = {"build": spec["project_build"]}
        if platform in ("android", "ios"):
            result["project_defaults"]["node"] = spec["endpoint"]
    return result


def negative_control(actions):
    if isinstance(actions, dict):
        return dict(actions, observation=dict(actions["observation"], operator="equal",
                                               expected="__supervisor_negative_control__"))
    negative = [dict(a) for a in actions]
    assertion = next(a for a in reversed(negative) if a["operation"] == "assert")
    assertion.update(operator="equal", expected="__supervisor_negative_control__")
    return negative


def enrolled_probe(root, platform, args):
    """Retrieve only the fixed fixture from an authenticated, prepared companion."""
    import base64
    import time
    import uuid
    from . import contracts as c
    from .remote import Node, MAX_ARTIFACT
    from .vm import VM
    folder = root / "enrollment" / platform
    endpoint = json.loads((folder / "endpoint.json").read_text(encoding="utf-8"))
    vm = None
    build_role = None
    if platform in ("windows", "linux"):
        saved = json.loads((folder / "vm-input.json").read_text(encoding="utf-8")) if (folder / "vm-input.json").exists() else {}
        disk = args.vm_disk or (Path(saved["disk"]) if saved.get("disk") else None)
        digest = args.vm_sha256 or saved.get("sha256")
        switch = args.vm_switch or saved.get("switch")
        if not disk or not digest:
            raise ValueError("Supply the authorized clean --vm-disk and --vm-sha256")
        vm = {"disk": str(disk.resolve(strict=True)), "sha256": c.sha(digest),
              "guest": endpoint}
        chain = getattr(args, "vm_chain", None) or saved.get("backing_chain")
        if chain:
            vm["backing_chain"] = chain
        from .vm import backend_for
        backend = ("qemu" if args.qemu_root or saved.get("qemu") else
                   saved.get("backend") or ("hyperv" if host() == "windows" and switch else "qemu"))
        vm["backend"] = backend
        if backend == "qemu":
            from .qemu import toolchain
            vm["qemu"] = toolchain(args.qemu_root or saved.get("qemu", {}).get("root"),
                                   getattr(args, "qemu_accel", None) or saved.get("qemu", {}).get("accel"))
        else:
            if not switch:
                raise ValueError("Supply the dedicated internal --vm-switch")
            vm["switch"] = switch
        provider = VM(root / "enrollment-vms", platform, backend_for(vm))
        lease = {"id": uuid.uuid4().hex, "config": json.dumps({"vm": vm}), "memory": 4096,
                 "expires": time.time() + 600}
        try:
            node = provider.boot(lease)
            response = node.request("fixture", {})
            build_role = build_role_probe(node, platform, vm)
        finally:
            provider.destroy(lease)
        from .enrollment import save
        save(folder / "vm-input.json", {k: vm[k] for k in ("disk", "sha256", "backend", "qemu", "switch", "backing_chain") if k in vm})
    else:
        response = Node(endpoint, platform).request("fixture", {})
    raw = base64.b64decode(response["artifact"], validate=True)
    if len(raw) > MAX_ARTIFACT or hashlib.sha256(raw).hexdigest() != c.sha(response["sha256"]):
        raise ValueError("Companion fixture integrity differs")
    artifact = folder / "fixture"
    artifact.write_bytes(raw)
    sha = response["sha256"]
    candidate = {"source_id": sha, "tree_id": sha, "candidate_id": "native-setup"}
    config = {"candidate": candidate, "build": sha, "artifact_sha256": sha,
              "artifact": {"path": str(artifact), "sha256": sha}, "template": "base", "app": "fixture"}
    if vm:
        config["vm"] = vm
    actions = desktop_actions(platform)
    return {"project": "setup", "endpoint": endpoint, "config": config, "actions": actions,
            "build_role": build_role,
            "memory_mb": 4096, "managed_node": True}


def desktop_actions(platform):
    return [{"operation": "launch", "app": "fixture"},
               {"operation": "click", "selector": "Cancel" if platform == "linux" else "cancel"},
               {"operation": "assert", "selector": "Cancelled" if platform == "linux" and host() != "windows" else "screen",
                "operator": "equal" if platform == "linux" and host() != "windows" else "contains",
                "expected": "Cancelled"}]


def build_role_probe(node, platform, vm):
    """Run a tiny build through the same restricted build interface as projects."""
    import base64
    import io
    from . import contracts as c
    python = r"C:\SupervisorRuntime\python.exe" if platform == "windows" else "/usr/bin/python3"
    recipe = {"toolchain_command": [python, "-I", "-c", "print('supervisor-fixture-v1')"],
              "toolchain": "supervisor-fixture-v1",
              "command": [python, "-I", "-c", "from pathlib import Path; Path('artifact.txt').write_text('ready')"],
              "output": "artifact.txt", "timeout": 30}
    health = node.request("health", {}, timeout=10)
    if health.get("roles", {}).get("build", {}).get("contracts", {}).get("setup-build") != c.digest(recipe):
        raise ValueError("Guest lacks the managed setup-build contract; prepare the restricted build role")
    files = {"fixture.txt": hashlib.sha256(b"setup").hexdigest()}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("fixture.txt", "setup")
    raw = buffer.getvalue()
    identity = c.digest(files)
    response = node.request("build", {"name": "setup-build", "recipe_sha256": c.digest(recipe),
        "candidate": {"source_id": identity, "tree_id": identity, "candidate_id": "setup-build"},
        "files": files, "source_sha256": hashlib.sha256(raw).hexdigest(),
        "source": base64.b64encode(raw).decode()}, timeout=90)
    artifact = base64.b64decode(response["artifact"], validate=True)
    if (artifact != b"ready" or response["sha256"] != hashlib.sha256(artifact).hexdigest()
            or response["recipe_sha256"] != c.digest(recipe) or response["files_sha256"] != identity):
        raise ValueError("Restricted build fixture receipt differs")
    return {"status": "passed", "template": c.digest(vm), "recipe": c.digest(recipe),
            "artifact_sha256": response["sha256"]}


def _find_browser():
    candidates = (
        [
            Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Google/Chrome/Application/chrome.exe",
            Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)"))
            / "Microsoft/Edge/Application/msedge.exe",
        ]
        if host() == "windows"
        else []
    )
    if host() == "macos":
        candidates += [
            Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
        ]
    return (
        next((str(p) for p in candidates if p.is_file()), None)
        or shutil.which("chromium")
        or shutil.which("google-chrome")
        or shutil.which("chromium-browser")
    )


def static_browser(root, browser=None):
    """Prepare a pinned Playwright runtime and verify a real artifact and negative control."""
    import sys
    from . import contracts as c
    from .local_web import LocalWeb, runtime_identity
    from .build import Builds
    from .manager import Manager
    if not browser:
        browser = _find_browser()
    runtime_dir = root / "static-runtime"
    python = runtime_dir / ("Scripts/python.exe" if host() == "windows" else "bin/python")
    if not python.exists():
        run([sys.executable, "-m", "venv", runtime_dir], timeout=300)
    version = MANIFEST["browser"]["playwright"]
    try:
        installed = run([python, "-I", "-c", "import importlib.metadata; print(importlib.metadata.version('playwright'))"], timeout=30)
    except RuntimeError:
        installed = ""
    if installed != version:
        run([python, "-m", "pip", "install", "--disable-pip-version-check", "playwright==" + version], timeout=900)
    if not browser:
        env = dict(os.environ, PLAYWRIGHT_BROWSERS_PATH=str(root / "browsers"))
        browser = run([python, "-I", "-c", "from playwright.sync_api import sync_playwright; "
                       "p=sync_playwright().start(); print(p.chromium.executable_path); p.stop()"], env=env)
        if not Path(browser).is_file():
            run([python, "-m", "playwright", "install", "chromium"], env=env, timeout=900)
        if not Path(browser).is_file():
            raise ValueError("Playwright Chromium installation did not produce its expected executable")
    runtime = runtime_identity(python, browser)
    receipts = []
    with tempfile.TemporaryDirectory(dir=root) as temp:
        temp = Path(temp)
        source = temp / "source"
        source.mkdir()
        for name, result in (("index.html", "Cancelled"), ("bad.html", "Completed")):
            html = f"""<button onclick="document.querySelector('#status').textContent='{result}'">Cancel</button><div id='status'>Playing</div>"""
            (source / name).write_text(html, encoding="utf-8")
        files = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir()}
        candidate = {"source_id": c.digest(files), "tree_id": c.digest(files), "candidate_id": "setup-smoke"}
        recipe = {"provider": "static_web", "deployment": {"kind": "static_web", "runtime": runtime}}
        config = Builds(temp).resolve(candidate, recipe, source, files)
        provider = LocalWeb(root / "static-smoke" / "leases")
        manager = Manager(root / "static-smoke", {"web": provider})
        # Earlier versions put leases in a per-run temporary directory.
        for item in manager.status()["leases"]:
            identity = item["id"]
            if item["state"] == "closed" or provider.directory(item).exists():
                continue
            old = list(root.glob("tmp*/leases/" + c.identifier(identity)))
            if len(old) != 1 or not (old[0]/"closed").is_file() or old[0].resolve() != old[0]:
                raise ValueError("An earlier Chromium test still owns a lease. Reconcile it before retrying.")
            old[0].rename(provider.directory(item))
        if manager.recover():
            raise ValueError("A previous Chromium test could not be closed. Inspect static-smoke before retrying.")
        for path, expected in (("/", True), ("/bad.html", False)):
            actions = [{"operation": "navigate", "path": path},
                       {"operation": "click", "selector": "role:button:Cancel"},
                       {"operation": "assert", "selector": "#status", "operator": "equal", "expected": "Cancelled"}]
            lease = manager.acquire("setup", "web", candidate, config)
            evidence = manager.execute(lease, c.digest(["smoke", path]), actions)
            receipts.append(evidence)
            actual = manager.verify(evidence, project="setup", platform="web", candidate=candidate,
                                    config=config, test_id=c.digest(["smoke", path]), actions=actions)
            if actual != expected:
                raise ValueError("Local browser smoke did not discriminate the control")
    return {"runtime": runtime, "verified": True, "evidence": receipts}


def provider_names(component):
    shared = {"contracts.py", "locations.py", "build.py", "manager.py", "capacity.py", "host_visual.py", "host_ocr.ps1",
              "locking.py", "integration.py",
              "guest_jobs.py", "guest_build.py", "guest_test.py", "desktop_node.py",
              "enrollment.py", "remote.py", "node_server.py"}
    desktop = {"desktop_prepare.py", "browser_console.py", "qemu.py", "vm.py", "recovery.py", "hibernate_broker.py",
               "lease_budget.py", "key_media.py"}
    windows = {"windows_base.py", "windows_wim.py", "windows_session.py", "windows_session_worker.py",
               "windows_setup.ps1", "guest_agent_bootstrap.ps1"}
    specific = {
        "windows": desktop | windows | {"uia.ps1"},
        "linux": desktop | {"linux_setup.sh", "atspi.py"},
        "static_web": {"local_web.py", "browser_runner.py"},
        "web": {"web.py", "Dockerfile.browser", "requirements-browser.txt", "browser_runner.py"},
        "android": {"mobile_node.py"},
        "ios": {"mobile_node.py", "mac_build.py"},
    }
    names = shared | specific.get(component, set())
    return names


def _include_component_inputs(component, inputs, resource, args):
    if component in ("windows", "linux"):
        inputs.update(
            base=resource(args.vm_disk, args.vm_sha256),
            qemu=str(args.qemu_root or os.environ.get("SUPERVISOR_QEMU_ROOT") or ""),
            switch=[args.vm_switch, args.vm_host_address],
        )
    if component == "windows":
        inputs.update(
            python=resource(args.guest_python_zip, args.guest_python_sha256),
            windows_iso=[args.windows_install_sha256, args.windows_image_index],
        )
        if args.managed_image:
            image = args.managed_image / "image.json"
            inputs["base"] = (
                json.loads(image.read_text(encoding="utf-8"))["sha256"]
                if image.is_file()
                else "missing managed image"
            )
    elif component == "linux":
        inputs["linux_tools"] = resource(args.guest_linux_tools, args.guest_linux_tools_sha256)
    inputs.update(
        {
            "web": {"docker": args.docker_installer_sha256},
            "ios": {
                "apple": [
                    args.ssh_target,
                    args.remote_root,
                    args.node_host,
                    args.node_name,
                    args.node_bind,
                    args.node_port,
                ]
            },
            "static_web": {"browser": args.browser},
            "android": {"jdk": str(args.android_jdk or "")},
        }.get(component, {})
    )


def setup_input_data(component, args):
    """Measure the current effective inputs once per registration selection."""
    from .contracts import digest
    from .build import sha
    # Only these integration functions affect setup verification. There is
    # no need to hash the full coordinator file and then discard its digest.
    import inspect
    from .integration import readiness_receipt, GuestReadinessError
    verification = digest([inspect.getsource(GuestReadinessError), inspect.getsource(readiness_receipt)])
    files = [(name, verification if name == "integration.py" else sha(HERE / name) if (HERE / name).is_file() else None)
             for name in sorted(provider_names(component))]
    if component == "windows":
        files += [("windows_image/" + p.name, sha(p)) for p in sorted((HERE / "windows_image").glob("*")) if p.is_file()]
    if component in ("windows", "linux"):
        p = HERE.parents[1] / "tools/native_companion.py"
        files.append(("tools/native_companion.py", sha(p)))
        p = HERE.parents[1] / "tools/native_node.py"
        files.append(("tools/native_node.py", sha(p)))
    if component == "linux":
        for name in ("tools/build_linux_seed.py", "supervisor/native_qa/linux-base.json"):
            p = HERE.parents[1] / name
            files.append((name, sha(p) if p.is_file() else None))
    manifest = {k: MANIFEST[k] for k in {
        "windows": ("windows_image", "windows_csharp", "desktop"),
        "linux": ("desktop",), "android": ("android",), "ios": ("android",),
        "web": (), "static_web": ()}.get(component, ()) if k in MANIFEST}
    folder = args.root.resolve() / "enrollment" / component
    enrollment = [(p.relative_to(folder).as_posix(), sha(p)) for pattern in
                  ("endpoint.json", "vm-input.json", "keys/*") for p in sorted(folder.glob(pattern)) if p.is_file()]
    def resource(path, expected):
        # The approved digest identifies a resource across checkout locations.
        return expected if expected else (str(path.resolve()) if path else None)
    inputs = {"version": 3, "files": files, "manifest": manifest, "enrollment": enrollment,
              "base": None, "qemu": None, "switch": None, "python": None, "windows_iso": None,
              "linux_tools": None, "docker": None, "apple": None, "browser": None, "jdk": None}
    _include_component_inputs(component, inputs, resource, args)
    if args.probe_config:
        probes = json.loads(args.probe_config.read_text(encoding="utf-8-sig"))
        if not isinstance(probes, dict):
            raise ValueError("Probe configuration must be an object keyed by platform")
        if component in probes:
            inputs["probe"] = probes[component]
    return inputs


def enrollment_variants(observed):
    # The only companion change was retrying the coordinator's directory rename.
    name = "tools/native_companion.py"
    updated = "894b606c62dd05f1127585bb1675a44ae14746fb7df8923c5b874378c302a6b7"
    previous = "8bfd45814743eaf520a3b23717315497b11f2d2afa3f4d1191f81111503e7733"
    if dict(observed["files"]).get(name) != updated:
        return [observed]
    files = [(k, previous if k == name else v) for k, v in observed["files"]]
    return [observed, dict(observed, files=files)]


def legacy_input_data(component, inputs, *, legacy_linux=False, legacy_coordinator=False, legacy_prepared_visual=False, legacy_observer=False, legacy_assertion=False, legacy_ab=False):
    """Derive only explicitly reviewed historical fingerprints from one observation."""
    files = inputs["files"]
    if legacy_linux and component == "linux":
        from .build import sha
        size = len(provider_names(component))
        uia = HERE / "uia.ps1"
        files = sorted(files[:size] + [("uia.ps1", sha(uia) if uia.is_file() else None)]) + files[size:]
    observed = dict(files)
    if legacy_ab:
        transitions = {
            "contracts.py": ("3ccd2ccdceccf87c72e5e5d2139faeda68e13f8a2129b0150a2b02b263fc61b5",
                             "4cc69ab55734e41bd7083f81961e22bc106cd96d2408dcb8a2e14b39aadd7f76"),
            "manager.py": ("4c109e5b196d46274bce425d263c3d43c1cc83453d62c15e400eca5610c27471",
                           "34bd1e7d9c7cdf97eef2d656d348de0758727b811f31b5c22160982e334fd353")}
        if component in ("windows", "linux"):
            transitions.update({
                "qemu.py": ("96fa18bbc92608aa5e06b2ac6e9ece54381926c16d4156ef1d57170e27b84bcb",
                            "5fa9c26d2b1a680883a7ec2a0f0d09ef3d03ba44d21cb3e81c200085cd11da08"),
                "recovery.py": ("b49da9b85e99736cb2353137f4dbb186c27cc5cdb1f5147b25cf63e89b084f25",
                                "8076112dc68d2ab67000dbc22d5b283eb407f5fe69d11bf76253b2fcb7f85f4e")})
        if any(observed.get(name) != pair[0] for name, pair in transitions.items()):
            return None
        observed.update({name: pair[1] for name, pair in transitions.items()})
    if legacy_assertion:
        # The host now records assertion identity on both passing and failing observations.
        current = "34bd1e7d9c7cdf97eef2d656d348de0758727b811f31b5c22160982e334fd353"
        previous = "ae1d53b210c2f34d92381c633039eb2864bc4928ee925242f55e56b5e5a1dc27"
        if component not in ("windows", "linux") or observed.get("manager.py") != current:
            return None
        observed["manager.py"] = previous
    if legacy_observer:
        # The registered desktop node used the previous equivalent job validator.
        # Host-only assertion and diagnostic replay changes are independently tested.
        transitions = {
            "manager.py": ("ae1d53b210c2f34d92381c633039eb2864bc4928ee925242f55e56b5e5a1dc27",
                           "9388bdff7b4d495de1ca98ee6fc00354a35b9445a5b8323b6a531bbc34fc569b"),
            "guest_jobs.py": ("9c767aac4430f1dc0b33d80894a375789e9fb80f901e92196cafe07664e6b0f9",
                              "c3a8847126eb358a2899c6321de31bb77445a1d46577e23cc4c030c9b4509bc3"),
        }
        if component not in ("windows", "linux") or any(observed.get(n) != pair[0] for n, pair in transitions.items()):
            return None
        observed.update({n: pair[1] for n, pair in transitions.items()})
    if legacy_prepared_visual:
        transitions = {
            "manager.py": ("4a1535329876d8f3ce908f89f2b960c2ee99ed8e0001a656fbc688d6890abf72",
                           "0852237766c9d052e5c176c46e7c6d3e91eb8e944fa886988e07ec3a517ffc06"),
            "vm.py": ("d3f838641fa23eb8427c4e2eaf05447ea6da18d84f0bdc407231020e344cc29c",
                      "1786d04bb43836eb9654d65672c0ff516dd2c3117e6776c83ef1f12b1d0fd336")}
        if component not in ("windows", "linux") or any(observed.get(name) != revision[0] for name, revision in transitions.items()):
            return None
        observed.update({name: revision[1] for name, revision in transitions.items()})
    if legacy_coordinator:
        if observed["integration.py"] != "7a0d3784a727ecde91d7fef4d92cb970b6ba94795e52e73b87bf2b4a1a39de2d":
            return None
        observed["integration.py"] = "7155fd6e8a2a88492f4bfedd249d9df87c21eac9799a5169107c12556616b69f"
    return dict(inputs, files=[(name, observed[name]) for name, _ in files])


def setup_inputs(component, args, *, legacy_linux=False, legacy_coordinator=False, legacy_prepared_visual=False):
    """Fingerprint only the provider's effective inputs, using checkout-relative names."""
    from .contracts import digest
    data = setup_input_data(component, args)
    if legacy_linux or legacy_coordinator or legacy_prepared_visual:
        data = legacy_input_data(component, data, legacy_linux=legacy_linux, legacy_coordinator=legacy_coordinator,
                                 legacy_prepared_visual=legacy_prepared_visual)
    return digest(data) if data is not None else None


REQUEST_PATHS = ("qemu_root", "windows_install_iso", "windows_virtio_iso", "guest_python_zip", "guest_linux_tools",
                 "packer_cache", "vm_disk", "managed_image", "probe_config")
REQUEST_VALUES = ("windows_install_sha256", "guest_python_sha256", "guest_linux_tools_sha256", "windows_image_index", "vm_sha256",
                  "refresh_managed_role", "vm_switch", "vm_host_address")


def setup_request(args):
    return {name: str(value.resolve()) if isinstance(value, Path) else value
            for name in REQUEST_PATHS + REQUEST_VALUES
            if (value := getattr(args, name)) is not None}


def restore_request(args, registration):
    saved = registration.get("setup_request", {})
    for name in REQUEST_PATHS:
        if getattr(args, name) is None and saved.get(name):
            setattr(args, name, Path(saved[name]))
    for name in REQUEST_VALUES:
        if name in saved and (name == "windows_image_index" or getattr(args, name) is None
                              or (name == "refresh_managed_role" and not args.refresh_managed_role)):
            setattr(args, name, saved[name])
    return args


def recover_windows_request(root, registration):
    """Recover the imported checkpoint only from its exact historical receipts."""
    saved = registration.get("setup_request")
    if saved:
        return saved
    anchor = {"setup_inputs": "e4d5d079358d9ef4f3d6581e52e1fc7cf635067b673cf72ba143fe95a175a494",
              "template": "1132df09afcca77dc34576f28047c1e831147450e355267fbbda2be7cd9ac51a"}
    if any(registration.get(k) != v for k, v in anchor.items()):
        return {}
    try:
        receipt = json.loads((root / "desktop/windows/template.json").read_text(encoding="utf-8"))
        chain = receipt["backing_chain"]
        if (receipt["recipe"] != "e66fa4d4e491ea03e31123eec92188ed6f2611b883b69b7f941ec5dc2322b535"
                or receipt["disk"] != registration["vm"]["disk"]
                or receipt["sha256"] != registration["vm"]["sha256"] or len(chain) != 1):
            return {}
        image_dir = Path(chain[0]["path"]).parent
        image = json.loads((image_dir / "image.json").read_text(encoding="utf-8"))
        if image["sha256"] != chain[0]["sha256"] or Path(image["disk"]).resolve() != Path(chain[0]["path"]).resolve():
            return {}
        return {"managed_image": str(image_dir), "qemu_root": receipt["qemu"]["root"]}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def _receipt_timestamp(folder, args, component):
    tail = [
        p for pattern in ("endpoint.json", "vm-input.json", "keys/*") for p in sorted(folder.glob(pattern))
    ]
    resource = {
        "windows": args.guest_python_zip,
        "linux": args.guest_linux_tools,
        "web": args.docker_installer,
    }.get(component)
    values = (
        resource,
        args.probe_config,
        Path(args.browser) if component == "static_web" and args.browser else None,
    )
    tail.extend(p.resolve() for p in values if p)
    base = args.vm_disk if component in ("windows", "linux") else None
    stamp = (
        (str(base.resolve()), base.stat().st_size, base.stat().st_mtime_ns)
        if base and base.exists()
        else None
    )
    return tail, stamp


def legacy_receipt_matches(root, component, args, registration, baseline):
    """Match an absolute historical checkout fingerprint using one resource observation."""
    from .build import sha
    from .contracts import digest
    repo = HERE.parents[1]
    prefix = "supervisor/native_qa/"
    ordered = [prefix + "manifest.json"]
    top_level = [n for n in baseline if n.startswith(prefix) and "/" not in n[len(prefix):]]
    for pattern in ("*.py", "*.ps1", "*.sh", "Dockerfile*", "requirements*.txt"):
        ordered += sorted((n for n in top_level if Path(n).match(pattern)), key=str.lower)
    ordered += sorted((n for n in baseline if n.startswith(prefix + "windows_image/")), key=str.lower)
    ordered += ["tools/native_companion.py", "tools/native_node.py", "tools/install_apple_node.py"]
    folder = root / "enrollment" / component
    tail, stamp = _receipt_timestamp(folder, args, component)
    candidates = [repo, *[p for p in repo.parent.iterdir() if p.is_dir() and (p / ".git").exists()]]
    tail_files = [(str(p), sha(p)) for p in tail]
    common = {"base": stamp,
            "qemu": str(args.qemu_root or os.environ.get("SUPERVISOR_QEMU_ROOT") or ""),
            "switch": args.vm_switch, "address": args.vm_host_address,
            "base_sha": args.vm_sha256, "python_sha": args.guest_python_sha256,
            "windows_iso": None,
            "linux_tools_sha": args.guest_linux_tools_sha256,
            "docker_installer_sha": None, "apple": None,
            "browser": args.browser, "jdk": str(args.android_jdk or "")}
    common.update({"windows": {"windows_iso": [args.windows_install_sha256, args.windows_image_index]},
                   "web": {"docker_installer_sha": args.docker_installer_sha256},
                   "ios": {"apple": [args.ssh_target, args.remote_root, args.node_host, args.node_name,
                                      args.node_bind, args.node_port]}}.get(component, {}))
    for checkout in candidates:
        files = [(str(checkout / n), baseline[n]) for n in ordered] + tail_files
        if digest(dict(common, files=files)) == registration.get("setup_inputs"):
            return True
    return False


def legacy_provider_inputs(root, component, args, registration):
    """Reconstruct an older provider receipt while checking its scoped inputs."""
    from .build import sha
    repo = HERE.parents[1]
    baseline = json.loads((HERE / "windows_legacy_inputs.json").read_text(encoding="utf-8"))
    prefix = "supervisor/native_qa/"
    names = [prefix + n for n in provider_names(component)]
    if component in ("windows", "linux"):
        names += ["tools/native_companion.py", "tools/native_node.py"]
    for name in names:
        if name not in baseline or not (repo / name).is_file() or sha(repo / name) != baseline[name]:
            return False
    legacy_manifest = HERE / "legacy_manifest.json"
    if sha(legacy_manifest) != baseline[prefix + "manifest.json"]:
        return False
    manifest = json.loads(legacy_manifest.read_text(encoding="utf-8"))
    keys = {"linux": ("desktop",), "web": (), "static_web": (),
            "android": ("android",), "ios": ("android",)}.get(component, ())
    if any(MANIFEST.get(k) != manifest.get(k) for k in keys):
        return False
    return legacy_receipt_matches(root, component, args, registration, baseline)


def legacy_windows_inputs(root, args, registration):
    """Recognize the exact legacy receipt only while its recorded code remains intact."""
    from .build import sha
    baseline = json.loads((HERE / "windows_legacy_inputs.json").read_text(encoding="utf-8"))
    repo = HERE.parents[1]
    for name, expected in baseline.items():
        if name == "supervisor/native_qa/setup.py":
            continue
        p = repo / name
        if not p.is_file() or sha(p) != expected:
            return False
    if not registration.get("setup_request"):
        recovered = recover_windows_request(root, registration)
        if not recovered:
            return False
        expected = setup_parser().parse_args(["repair", "--root", str(root)])
        restore_request(expected, {"setup_request": recovered})
        return setup_inputs("windows", args) == setup_inputs("windows", expected)
    return legacy_receipt_matches(root, "windows", args, registration, baseline)


def compatible_registration(root, component, registration, args, *, observed=None):
    from .contracts import digest
    if not registration:
        return False
    observed = setup_input_data(component, args) if observed is None else observed
    expected = registration.get("setup_inputs")
    browser = registration.get("runtime", {}).get("browser") if component == "static_web" else None
    if browser and observed["browser"] and Path(observed["browser"]).resolve() != Path(browser).resolve():
        return False
    if expected != digest(observed):
        variants = enrollment_variants(observed)
        if component == "windows":
            from .windows_base import previous_setup_inputs
            variants.append(previous_setup_inputs(observed))
        if browser:
            # Older registrations fingerprinted the raw request, including
            # None for auto-detection. Both spellings are compatible only
            # for the exact same runtime, revalidated by reusable below.
            variants += [dict(observed, browser=value) for value in (None, browser)]
        if component == "linux":
            variants.append(legacy_input_data(component, observed, legacy_linux=True))
        for flags in ({"legacy_ab": True}, {"legacy_assertion": True}, {"legacy_coordinator": True}, {"legacy_prepared_visual": True}, {"legacy_observer": True}):
            variants += [variant for data in variants if (variant := legacy_input_data(component, data, **flags)) is not None]
        if not any(digest(data) == expected for data in variants):
            legacy = (legacy_windows_inputs(root, args, registration) if component == "windows"
                      else legacy_provider_inputs(root, component, args, registration))
            if not legacy and browser:
                from copy import copy
                alternate = copy(args)
                alternate.browser = browser if args.browser is None else None
                legacy = legacy_provider_inputs(root, component, alternate, registration)
            if not legacy:
                return False
    # All compatibility paths identify the same registered receipt. Validate
    # it once, rather than repeating the same native/resource checks.
    return reusable(root, component, registration, expected)


def pending_request(root, component):
    registry = root / "capabilities.json"
    if registry.is_file():
        data = json.loads(registry.read_text(encoding="utf-8"))
        if "requests" in data:
            return data["requests"].get(component, {})
    path = root / "setup-state.json"
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8")).get("requests", {}).get(component, {})


def registered_capabilities(root):
    path = Path(root) / "capabilities.json"
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("manifest_version") != MANIFEST["version"]:
        return {}
    return {platform: record for platform, record in data.get("registered", {}).items()
            if record.get("verified") is True}


def select_registration(root, component, requested_args=None):
    """Select the persisted requested infrastructure only after independent verification."""
    root = Path(root).resolve()
    registration = registered_capabilities(root).get(component)
    if not registration:
        raise ValueError("No verified " + component + " registration; run native_setup repair")
    args = requested_args or setup_parser().parse_args(["repair", "--root", str(root)])
    if component in ("windows", "linux") and requested_args is None:
        pending = pending_request(root, component)
        saved = pending.get("request") or registration.get("setup_request")
        if not saved and component == "windows":
            saved = recover_windows_request(root, registration)
        if component == "linux" and not saved and not pending:
            return registration  # Existing externally enrolled registration.
        restore_request(args, {"setup_request": saved or {}})
    if not compatible_registration(root, component, registration, args):
        raise ValueError("Requested " + component + " infrastructure is pending or incompatible; run native_setup repair")
    return registration


def web_receipts_reusable(root, component, registration):
    from . import contracts as c
    from .manager import Manager
    static = component == "static_web"
    store = Manager(root / ("static-smoke" if static else "web-smoke"), {}, readonly=True)
    evidence = registration.get("evidence", [])
    if len(evidence) != 2:
        return False
    for index, receipt in enumerate(evidence):
        config = store.evidence_config(receipt)
        if not config:
            return False
        if static and config.get("runtime") != registration["runtime"]:
            return False
        if not static and config.get("browser_image") != registration["image"]:
            return False
        path = ("/", "/bad.html")[index] if static else "/"
        expected = "Cancelled" if static else ("Cancelled", "Completed")[index]
        actions = [{"operation": "navigate", "path": path},
                   {"operation": "click", "selector": "role:button:Cancel"},
                   {"operation": "assert", "selector": "#status", "operator": "equal", "expected": expected}]
        test_id = c.digest(["smoke", path]) if static else "setup-smoke"
        if not store.matches(receipt, project="setup", platform="web", candidate=config["candidate"],
                             config=config, test_id=test_id, actions=actions, failed=bool(index)):
            return False
    return True


def verification_identity(component):
    """Bind readiness to the verification code for the selected provider."""
    import inspect
    from .contracts import digest
    functions = [smoke_platform, negative_control]
    if component in ("windows", "linux"):
        functions += [enrolled_probe, desktop_actions, restricted_job, restricted_job_probe, build_role_probe, reusable]
        if component == "windows":
            from . import windows_checks
            functions += [verify_provider, windows_checks]
    elif component == "static_web":
        functions += [static_browser, web_receipts_reusable, reusable]
    elif component == "web":
        functions += [browser, web_receipts_reusable, reusable]
    else:
        functions += [reusable]
    return digest([inspect.getsource(f) for f in functions])


# Historical verification functions match the completed Windows implementation.
LEGACY_VERIFICATION = {
    "windows": "8a1ef73b067774ee14336097a1801348ebb54dad4a2b3b7cef28e8afd99734c1",
    "linux": "8a1ef73b067774ee14336097a1801348ebb54dad4a2b3b7cef28e8afd99734c1",
    "static_web": "5246977e5ecdd78399cacad1d56e13f99581eac295ae7a3558bee8c1e3c51f78",
    "web": "f366e87cfea3dca578863fa04546a2157497714ffef03a301811208ec22ef3b4",
    "android": "b3ce02981db1e91cfd2f9ec47e439319701b99fd4c032d70a0ab146f2ebb2d08",
    "ios": "b3ce02981db1e91cfd2f9ec47e439319701b99fd4c032d70a0ab146f2ebb2d08",
}


def reusable(root, component, registration, inputs):
    """Check the existing receipt and its resources without starting another lease."""
    if (not registration or registration.get("setup_inputs") != inputs or not registration.get("verified")
            or registration.get("verification_inputs", LEGACY_VERIFICATION.get(component)) != verification_identity(component)):
        return False
    try:
        if component == "static_web":
            from .local_web import validate_runtime
            validate_runtime(registration["runtime"])
            return web_receipts_reusable(root, component, registration)
        elif component == "web":
            image = run(["docker", "image", "inspect", "--format", "{{.Id}}", registration["image"]],
                        timeout=20)
            return image == registration["image"] and web_receipts_reusable(root, component, registration)
        elif component in ("windows", "linux"):
            from . import contracts as c
            from .manager import Manager
            vm = registration["vm"]
            if vm.get("qemu"):
                from .qemu import tools
                tools(vm["qemu"])
            from .vm import verify_backing_chain, verify_template
            chain = vm.get("backing_chain", [])
            verify_template(vm)
            if c.digest(vm) != registration["template"]:
                return False
            template = root / "desktop" / component / "template.json"
            if template.exists():
                prepared_chain = json.loads(template.read_text())["backing_chain"]
                if prepared_chain != chain:
                    verify_backing_chain(prepared_chain)
            store = Manager(root / "smoke", {}, readonly=True)
            actions = registration["actions"]
            config = store.evidence_config(registration["smoke"])
            if not config or c.digest(config["vm"]) != registration["template"]:
                return False
            binding = dict(project=registration["project"], platform=component, candidate=config["candidate"], config=config)
            if not store.verify(registration["smoke"], **binding, test_id=c.digest(["setup-smoke", actions]), actions=actions):
                return False
            negative = negative_control(actions)
            if not store.matches(registration["negative_control"], **binding,
                    test_id=c.digest(["setup-negative", negative]), actions=negative, failed=True):
                return False
            role = registration["guest_job"]
            job = restricted_job(component)
            if role.get("status") != "passed" or not store.verify(role["evidence"], project="setup",
                    platform=component, candidate=config["candidate"], config=config,
                    test_id=c.digest(["restricted-job-readiness", component, job]), actions=job):
                return False
            build = registration.get("build_role", {})
            return build.get("status") == "passed" and build.get("template") == registration["template"]
        elif component in ("android", "ios"):
            from .remote import Node
            Node(registration["node"], component).request("health", {}, timeout=5)
        return True
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError):
        return False


def setup_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("status", "install", "repair", "upgrade", "uninstall", "enroll"))
    parser.add_argument("--root", type=Path, default=Path.home() / ".supervisor" / "native-qa")
    parser.add_argument("--components", default="static_web", help="Comma-separated static_web,web,windows,linux,android,ios")
    parser.add_argument("--browser", help="Installed Chromium executable for static_web")
    parser.add_argument("--android-jdk", type=Path, help="Installed JDK for the Android smoke fixture")
    parser.add_argument("--node-platform", choices=("windows", "linux", "ios"))
    parser.add_argument("--node-host")
    parser.add_argument("--node-name")
    parser.add_argument("--node-bind")
    parser.add_argument("--ssh-target", help="Authorized Apple host user@hostname")
    parser.add_argument("--remote-root", help="Dedicated absolute installation root on the Apple host")
    parser.add_argument("--node-port", type=int, default=9443)
    parser.add_argument("--qemu-root", type=Path, help="Portable QEMU directory containing system and image executables")
    parser.add_argument("--qemu-accel", choices=("whpx", "kvm", "tcg"),
                        help="Explicit QEMU accelerator; tcg proves software emulation only")
    parser.add_argument("--vm-disk", type=Path, help="Clean QCOW2 guest template")
    parser.add_argument("--vm-sha256")
    parser.add_argument("--managed-image", type=Path, help="Import an authorized exported Windows image and matching enrollment")
    parser.add_argument("--refresh-managed-role", action="store_true", help="Prepare current role configuration on an imported image")
    parser.add_argument("--packer-cache", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--windows-virtio-iso", type=Path, help="Supplied pinned virtio Windows ISO")
    parser.add_argument("--windows-install-iso", type=Path, help="Authorized Windows installation ISO for a new clean base")
    parser.add_argument("--windows-image-index", type=int, default=1, help="Windows installation image index")
    parser.add_argument("--windows-install-sha256", help="SHA-256 of the authorized installation ISO")
    parser.add_argument("--image-install-timeout", type=int, default=1800, help="One-time OS installation deadline in seconds")
    parser.add_argument("--guest-python-zip", type=Path, help="Authorized Windows Python runtime ZIP, python.exe at root")
    parser.add_argument("--guest-python-sha256", help="SHA-256 of the Windows runtime ZIP")
    parser.add_argument("--guest-linux-tools", type=Path, help="Authorized ZIP containing appimagetool")
    parser.add_argument("--guest-linux-tools-sha256")
    parser.add_argument("--provision-timeout", type=int, default=240, help="Owned preparation VM deadline in seconds")
    parser.add_argument("--retry-failed", action="store_true", help="Retry an unchanged failed setup explicitly")
    parser.add_argument("--vm-switch")
    parser.add_argument("--vm-host-address", help="Dedicated internal adapter IPv4 address/prefix")
    parser.add_argument("--probe-config", type=Path, help="Operator-owned platform smoke and enrollment configuration")
    parser.add_argument("--image", action="append", default=[], help="Pinned build/runtime image to prepare")
    parser.add_argument("--docker-installer", type=Path, help="Authorized Docker Desktop DMG for macOS")
    parser.add_argument("--docker-installer-sha256")
    parser.add_argument("--enable-host-features", action="store_true", help="Authorize elevated desktop host setup")
    parser.add_argument("--authorize", action="store_true", help="Authorize installation or managed cleanup")
    parser.add_argument("--accept-licenses", action="store_true", help="Confirm you reviewed applicable licenses")
    return parser


def main(argv=None):
    parser = setup_parser()
    args = parser.parse_args(argv)
    root = args.root.resolve()
    if root == Path(root.anchor) or root == Path.home().resolve() or root == HERE:
        parser.error("Choose a dedicated installation directory")
    if args.command == "status":
        return _main(parser, args, root)
    if not args.authorize:
        parser.error("--authorize is required for changes")
    from .locking import try_lock
    root.parent.mkdir(parents=True, exist_ok=True)
    lock = try_lock(root.parent / ("." + root.name + ".native-qa.lock"))
    if not lock:
        parser.error("Native QA installation is in use; retry after its current operation")
    with lock:
        return _main(parser, args, root)


def retain_registration(root, component, registration, name=None):
    """Archive the exact previously verified registration before replacement."""
    from .enrollment import save
    history = root / "registration-history" / component
    history.mkdir(parents=True, exist_ok=True)
    receipt = history / ((name or registration.get("setup_inputs", "legacy")) + ".json")
    if not receipt.exists():
        save(receipt, registration)


def _include_status(registered, report, root):
    if registered.is_file():
        report["registration"] = json.loads(registered.read_text(encoding="utf-8"))
    if (root / "setup-state.json").is_file():
        report["setup"] = json.loads((root / "setup-state.json").read_text(encoding="utf-8"))


def _check_enrollment(args, parser):
    if not args.accept_licenses or not all(
        (args.node_platform, args.node_host, args.node_name, args.node_bind)
    ):
        parser.error("Enrollment requires license acceptance and node platform, host, name and bind")


def _check_install_root(root, marker, parser):
    if root.exists() and not marker.exists() and any(root.iterdir()):
        parser.error("Use an empty dedicated directory for first installation")


def _check_directory(path):
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    elif path.is_file() or path.is_symlink():
        path.unlink()


def _validate_selection(selected, parser, args):
    if not selected or any(
        x not in ("static_web", "web", "windows", "linux", "android", "ios") for x in selected
    ):
        parser.error("Unsupported component")
    if not args.accept_licenses:
        parser.error("Review applicable tool licenses, then pass --accept-licenses")
    if args.provision_timeout < 1:
        parser.error("--provision-timeout must be positive")


def _check_windows_options(args, parser):
    if (
        bool(args.windows_install_iso) != bool(args.windows_install_sha256)
        or args.image_install_timeout < 1
        or args.windows_image_index < 1
    ):
        parser.error("Windows installation requires the ISO and its SHA-256, and a positive timeout")
    if args.windows_install_iso and args.vm_disk:
        parser.error("Choose an existing base or installation media")


def _require_marker(marker, root, parser):
    if not marker.exists() and any(root.iterdir()):
        parser.error("Use an empty dedicated directory for first installation")


def _validate_image_selection(selected, args, parser):
    if selected != ["windows"] or args.vm_disk or args.windows_install_iso:
        parser.error("--managed-image requires Windows alone and no other image source")


def _image_matches(existing, image, disk, chain):
    return (
        existing.get("sha256") == image["sha256"]
        and Path(existing["disk"]).resolve() == disk
        or any(e["sha256"] == image["sha256"] and Path(e["path"]).resolve() == disk for e in chain)
    )


def _copy_credentials(sha, target, source, parser):
    for name in ("ca.crt", "ca.key", "server.crt", "server.key", "client.crt", "client.key"):
        if sha(target / "keys" / name) != sha(source / "enrollment/windows/keys" / name):
            parser.error("Imported image enrollment differs; use a separate installation root")


def _verify_disk(sha, disk, image, target):
    if sha(disk) != image["sha256"]:
        raise ValueError("Exported Windows image checksum differs")
    if target.exists() and any(target.iterdir()):
        raise ValueError("Incomplete enrollment; preserve and inspect it before importing")


def _load_previous_state(capabilities_path, state_path):
    previous = json.loads(capabilities_path.read_text(encoding="utf-8")) if capabilities_path.exists() else {}
    prior_state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    return previous, prior_state


def _collect_registrations(previous):
    registered = (
        previous.get("registered", {}) if previous.get("manifest_version") == MANIFEST["version"] else {}
    )
    unavailable = (
        previous.get("unavailable", {}) if previous.get("manifest_version") == MANIFEST["version"] else {}
    )
    return unavailable, registered


def _restore_manifest(previous, state, prior_state):
    if previous.get("manifest_version") == MANIFEST["version"] and "requests" in previous:
        for key in ("requests", "errors", "failures"):
            state[key] = previous.get(key, {})
            prior_state[key] = dict(state[key])


def _read_probes(args):
    probes = json.loads(args.probe_config.read_text(encoding="utf-8")) if args.probe_config else {}
    for spec in probes.values():
        spec.pop("build_role", None)
    return probes


def _resolve_component_options(component, copy, args, registered, effective_args):
    if component == "static_web":
        effective_args = copy(args)
        selected_browser = args.browser or registered.get(component, {}).get("runtime", {}).get("browser")
        effective_args.browser = str(Path(selected_browser).resolve()) if selected_browser else None
    return effective_args


def _host_configuration(report):
    return {k: v for k, v in report["capabilities"].items() if v.get("reason") != "Not requested"}


def _check_docker(report, args):
    if not report["capabilities"]["docker_cli"]["available"]:
        docker_install(
            host(),
            args.authorize and args.accept_licenses,
            args.docker_installer,
            args.docker_installer_sha256,
        )


def _check_android_host(report, root):
    if report.get("free_bytes", 100 * 1024**3) < 10 * 1024**3 and not (root / "mobile/sdk").exists():
        raise ValueError("Android setup requires at least 10 GiB free at --root for SDK and AVD.")
    if host() == "linux" and not os.access("/dev/kvm", os.R_OK | os.W_OK):
        raise ValueError("Android requires access to /dev/kvm before SDK installation.")


def _prepare_android(root, args, saved_jdk):
    info = mobile(root, host(), args.accept_licenses)
    suffix = ".exe" if host() == "windows" else ""
    javac = next((root / "mobile/java").rglob("javac" + suffix), None)
    jdk = args.android_jdk or (javac.parent.parent if javac else saved_jdk)
    if not jdk or not (jdk / "bin" / ("javac" + suffix)).is_file():
        raise ValueError("Pinned Android JDK compiler missing; repair the managed Java runtime.")
    return info, jdk


def _validate_backend(saved, args):
    if saved.get("backend") == "hyperv" and not args.qemu_root:
        internal_switch(args.vm_switch or saved["switch"], args.enable_host_features, args.vm_host_address)
    elif not (saved.get("switch") and not saved.get("qemu") and not args.qemu_root):
        desktop_host(
            args.enable_host_features,
            args.qemu_root or saved.get("qemu", {}).get("root"),
            args.qemu_accel or saved.get("qemu", {}).get("accel"),
        )


def _restore_qemu(saved, args):
    if saved.get("qemu"):
        args.qemu_root = args.qemu_root or Path(saved["qemu"]["root"])


def _needs_windows_media(args):
    return (args.windows_install_iso or args.vm_disk) and not args.guest_python_zip


def _resolve_media(args, resources, root, resource, PIN):
    virtio, python = resources(root, args.windows_virtio_iso) if args.windows_install_iso else (None, None)
    if python is None:
        python = resource(root, "python.zip", PIN["python_url"], PIN["python_sha256"])
    args.guest_python_zip, args.guest_python_sha256 = python, PIN["python_sha256"]
    return virtio


def _requires_ios_setup(component, probes, args):
    return component == "ios" and component not in probes and args.ssh_target


def _missing_ios_probe(component, probes, root):
    return (
        component == "ios"
        and component not in probes
        and host() == "macos"
        and not (root / "enrollment/ios/endpoint.json").is_file()
    )


def _exit_status(state, selected):
    return (
        1
        if any(
            component in state["errors"] and not state["components"].get(component, {}).get("reused")
            for component in selected
        )
        or any(key.startswith("image:") for key in state["errors"])
        else 0
    )


def _uninstall_managed_runtimes(root, marker, parser):
    if not marker.is_file():
        parser.error("Not a managed native QA installation")
    if (root / "android-node").exists():
        from .enrollment import stop_android

        stop_android(root)
    for name in (
        "android-node",
        "android-jdk.json",
        "mobile",
        "static-runtime",
        "capabilities.json",
        "setup-state.json",
    ):
        path = root / name
        _check_directory(path)
    print("Managed runtimes removed. Enrollment, evidence and Docker images were retained.")
    return 0


def _restore_windows_request(selected, args, root):
    if "windows" in selected and not any((args.windows_install_iso, args.vm_disk, args.managed_image)):
        saved_path = root / "capabilities.json"
        if saved_path.is_file():
            registration = (
                json.loads(saved_path.read_text(encoding="utf-8")).get("registered", {}).get("windows", {})
            )
            pending = pending_request(root, "windows")
            restore_request(
                args, {"setup_request": pending.get("request", recover_windows_request(root, registration))}
            )


def _pull_images(args, parser, state, publish):
    if args.image:
        from .web import IMAGE

        for image in args.image:
            if not IMAGE.fullmatch(image):
                parser.error("--image requires a digest-pinned image")
            try:
                run(["docker", "pull", image], timeout=1800)
                run(["docker", "image", "inspect", image], timeout=30)
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                state["errors"]["image:" + image] = str(exc)
        publish()


def _main(parser, args, root):
    if args.command == "status":
        report = diagnostics(root, args.qemu_root)
        registered = root / "capabilities.json"
        _include_status(registered, report, root)
        print(json.dumps(report, indent=2))
        return 0
    if not args.authorize:
        parser.error("--authorize is required for changes")
    if args.command == "enroll":
        _check_enrollment(args, parser)
        import sys
        marker = root / ".supervisor-native-qa"
        _check_install_root(root, marker, parser)
        root.mkdir(parents=True, exist_ok=True)
        marker.write_text("Supervisor native QA v1\n", encoding="utf-8")
        return subprocess.run([sys.executable, "-B", str(HERE.parents[1] / "tools/native_companion.py"),
            "bundle", "--root", str(root), "--platform", args.node_platform, "--host", args.node_host,
            "--name", args.node_name, "--bind", args.node_bind, "--port", str(args.node_port),
            "--authorize", "--accept-licenses"], check=False).returncode
    marker = root / ".supervisor-native-qa"
    if args.command == "uninstall":
        return _uninstall_managed_runtimes(root, marker, parser)
    selected = args.components.split(",")
    _validate_selection(selected, parser, args)
    _restore_windows_request(selected, args, root)

    def load_pending_registration(saved_path):
        if saved_path.is_file():
            registration = (
                json.loads(saved_path.read_text(encoding="utf-8")).get("registered", {}).get("linux", {})
            )
            pending = pending_request(root, "linux")
            restore_request(
                args, {"setup_request": pending.get("request") or registration.get("setup_request", {})}
            )

    if "linux" in selected and not any((args.vm_disk, args.guest_linux_tools, args.guest_linux_tools_sha256)):
        saved_path = root / "capabilities.json"
        load_pending_registration(saved_path)
    _check_windows_options(args, parser)
    report = diagnostics(root, args.qemu_root, selected)
    if not report["supported"]:
        parser.error("Unsupported host")
    root.mkdir(parents=True, exist_ok=True)
    _require_marker(marker, root, parser)
    marker.write_text("Supervisor native QA v1\n", encoding="utf-8")

    def restore_role(target, disk, image):
        if args.refresh_managed_role:
            saved = json.loads((target / "vm-input.json").read_text(encoding="utf-8"))
            args.vm_disk, args.vm_sha256 = disk, image["sha256"]
            args.qemu_root = args.qemu_root or Path(saved["qemu"]["root"])


    def import_managed_image(selected):
        if args.managed_image:
            _validate_image_selection(selected, args, parser)
            from .enrollment import private_directory, save

            source = args.managed_image.resolve(strict=True)
            image = json.loads((source / "image.json").read_text(encoding="utf-8"))
            disk = Path(image["disk"]).resolve(strict=True)
            from .build import sha

            target = root / "enrollment/windows"
            if (target / "endpoint.json").exists():
                existing = json.loads((target / "vm-input.json").read_text(encoding="utf-8"))
                chain = existing.get("backing_chain", [])
                matches = _image_matches(existing, image, disk, chain)
                if not matches:
                    parser.error(
                        "Existing enrollment belongs to another image; use a separate installation root"
                    )
                from .build import sha

                _copy_credentials(sha, target, source, parser)
            if not (target / "endpoint.json").exists():
                _verify_disk(sha, disk, image, target)
                private_directory(target)
                private_directory(target / "keys")
                for name in ("ca.crt", "ca.key", "server.crt", "server.key", "client.crt", "client.key"):
                    shutil.copyfile(source / "enrollment/windows/keys" / name, target / "keys" / name)
                endpoint = json.loads(
                    (source / "enrollment/windows/endpoint.json").read_text(encoding="utf-8")
                )
                endpoint.update(
                    ca=str(target / "keys/ca.crt"),
                    cert=str(target / "keys/client.crt"),
                    key=str(target / "keys/client.key"),
                )
                save(target / "endpoint.json", endpoint)
                saved = json.loads((source / "enrollment/windows/vm-input.json").read_text(encoding="utf-8"))
                stat = disk.stat()
                saved.update(
                    disk=str(disk),
                    sha256=image["sha256"],
                    backing_chain=[
                        {
                            "path": str(disk),
                            "sha256": image["sha256"],
                            "format": "qcow2",
                            "size": stat.st_size,
                            "mtime_ns": stat.st_mtime_ns,
                            "file_id": stat.st_ino,
                        }
                    ],
                )
                save(target / "vm-input.json", saved)
            restore_role(target, disk, image)
        elif args.refresh_managed_role:
            parser.error("--refresh-managed-role requires --managed-image")

    import_managed_image(selected)
    state_path = root / "setup-state.json"
    state = {"version": MANIFEST["version"], "components": {}, "errors": {}, "failures": {}, "requests": {}}
    capabilities_path = root / "capabilities.json"
    def report_stage(label, **detail):
        job = os.environ.get("SUPERVISOR_SETUP_JOB", "")
        if len(job) == 32 and all(c in "0123456789abcdef" for c in job):
            from .readiness import progress
            progress(root, job, label, **detail)

    previous, prior_state = _load_previous_state(capabilities_path, state_path)
    if prior_state.get("version") == MANIFEST["version"]:
        for key in ("components", "errors", "failures", "requests"):
            state[key].update(prior_state.get(key, {}))
    unavailable, registered = _collect_registrations(previous)
    # The capability registry owns the current selection and pending request.
    # The detailed setup-state file is its operator-visible projection.
    _restore_manifest(previous, state, prior_state)
    def publish():
        import governance as gov
        registry = {
                "manifest_version": MANIFEST["version"], "registered": registered,
                "unavailable": unavailable, "host": report["host"],
                "requests": state["requests"], "errors": state["errors"], "failures": state["failures"]}
        gov.atomic(capabilities_path, registry)
        gov.atomic(state_path, state)
    probes = _read_probes(args)
    import time
    from copy import copy
    requested_args = copy(args)
    if requested_args.managed_image:
        requested_args.vm_disk = requested_args.vm_sha256 = None

    def restore_component_state():
        if component in ("windows", "linux"):
            if requested_args.vm_disk and not requested_args.managed_image:
                retain_registration(
                    root, component, registered[component], "request-" + digest(registered[component])
                )
                registered[component]["setup_request"] = setup_request(requested_args)
            elif component == "windows" and not registered[component].get("setup_request"):
                registered[component]["setup_request"] = recover_windows_request(root, registered[component])
        registered[component]["verification_inputs"] = verification_identity(component)
        registered[component]["setup_inputs"] = inputs
        if state["requests"].get(component, {}).get("inputs") == inputs:
            state["requests"].pop(component, None)
            unavailable.pop(component, None)
        elif component in state["requests"]:
            # Reusing the old image does not resolve a different failed request.
            for key in ("failures", "errors"):
                if component in prior_state.get(key, {}):
                    state[key][component] = prior_state[key][component]

    def check_previous_registration(previous_registration, component, state, inputs, requested_args):
        if previous_registration:
            retain_registration(root, component, previous_registration)
        if component in ("windows", "linux"):
            state["requests"][component] = {"inputs": inputs, "request": setup_request(requested_args)}

    def update_component_options(effective_args):
        if component in state["components"]:
            if component in ("windows", "linux"):
                state["components"][component]["setup_request"] = setup_request(requested_args)
            state["components"][component]["verification_inputs"] = verification_identity(component)
            if component == "static_web":
                effective_args.browser = (
                    state["components"][component].get("runtime", {}).get("browser") or effective_args.browser
                )
            else:
                effective_args = requested_args
            state["components"][component]["setup_inputs"] = setup_inputs(component, effective_args)
            state["components"][component]["setup_seconds"] = round(time.monotonic() - started, 3)
            registered[component] = state["components"][component]
            unavailable.pop(component, None)
            state["requests"].pop(component, None)
        else:
            unavailable[component] = state["errors"][component]
        return effective_args


    def prepare_android_node(component):
        nonlocal operation
        if component == "android" and component not in probes:
            jdk_record = root / "android-jdk.json"
            saved_jdk = Path(json.loads(jdk_record.read_text())["path"]) if jdk_record.exists() else None
            _check_android_host(report, root)
            operation = "prepare Android SDK and pinned JDK"
            info, jdk = _prepare_android(root, args, saved_jdk)
            from .enrollment import save

            save(jdk_record, {"path": str(jdk.resolve())})
            emulator = (
                Path(info["sdk"]) / "emulator" / ("emulator.exe" if host() == "windows" else "emulator")
            )
            try:
                run([emulator, "-accel-check"], timeout=30)
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                raise ValueError(
                    "Android acceleration unavailable. Enable host virtualization and the "
                    "supported emulator hypervisor, reboot if required, then repair."
                ) from exc
            from .enrollment import android_node

            probes[component] = android_node(root, info, jdk.resolve())


    def prepare_windows_base(component, needs_probe):
        nonlocal args, operation
        if component == "windows":
            if args.managed_image:
                # A changed role must be prepared from the selected imported image.
                saved = json.loads((root / "enrollment/windows/vm-input.json").read_text(encoding="utf-8"))
                image = json.loads((args.managed_image / "image.json").read_text(encoding="utf-8"))
                args.vm_disk, args.vm_sha256 = Path(image["disk"]), image["sha256"]
                _restore_qemu(saved, args)
            if _needs_windows_media(args):
                from .windows_base import resources, resource, PIN

                operation = "acquire pinned Windows resources"
                report_stage("Checking pinned Windows runtime, drivers and guest agent")
                virtio = _resolve_media(args, resources, root, resource, PIN)
            if args.windows_install_iso and needs_probe:
                from .windows_base import install_base, resource, PIN
                from copy import copy

                operation = "install clean Windows base and verify guest management"
                virtio = root / "windows-resources" / "virtio-win.iso"
                if not virtio.is_file():
                    virtio = resource(
                        root,
                        "virtio-win.iso",
                        PIN["virtio_url"],
                        PIN["virtio_sha256"],
                        args.windows_virtio_iso,
                    )
                report_stage("Checking the cached Windows base before WIM restore")
                base = install_base(root, args, virtio, report_stage)
                args = copy(args)
                args.vm_disk, args.vm_sha256 = Path(base["disk"]), base["sha256"]


    def verify_enrollment(component):
        nonlocal operation
        if _requires_ios_setup(component, probes, args):
            operation = "install authenticated Apple node over SSH"
            from .enrollment import apple_remote

            apple_remote(root, args)
        elif _missing_ios_probe(component, probes, root):
            operation = "install authenticated local Apple node"
            from .enrollment import apple_local

            apple_local(root, args)
        if component not in probes and (root / "enrollment" / component / "endpoint.json").is_file():
            operation = "verify enrolled desktop or node"
            probes[component] = enrolled_probe(root, component, args)
        if component not in probes:
            raise ValueError(
                "No managed enrollment for "
                + component
                + ". Run enroll and install the companion as documented in docs/native-qa.md, "
                "or supply an operator-managed --probe-config."
            )
        operation = "verify positive, negative and restricted roles"
        report_stage("Running desktop interaction, negative and restricted guest checks")
        state["components"][component] = verify_provider(root, component, probes[component])
        if component in ("windows", "linux"):
            from .readiness import control_digest
            report_stage("Desktop checks completed", controls=control_digest(state["components"][component]))
        if component == "android" and probes[component].get("managed_node"):
            from .enrollment import android_startup

            android_startup(root)


    def check_desktop_backend(component):
        needs_probe = component not in probes
        if needs_probe:
            saved_path = root / "enrollment" / component / "vm-input.json"
            saved = json.loads(saved_path.read_text(encoding="utf-8")) if saved_path.exists() else {}
            _validate_backend(saved, args)
        return needs_probe

    for component in dict.fromkeys(selected):
        started = time.monotonic()
        for key in ("components", "errors", "failures"):
            state[key].pop(component, None)
        from .contracts import digest
        effective_args = args
        effective_args = _resolve_component_options(component, copy, args, registered, effective_args)
        observed = setup_input_data(component, effective_args)
        inputs = digest(observed)
        if compatible_registration(root, component, registered.get(component), effective_args, observed=observed):
            if registered[component].get("setup_inputs") != inputs:
                retain_registration(root, component, registered[component])
            restore_component_state()
            state["components"][component] = dict(registered[component], reused=True,
                setup_seconds=round(time.monotonic() - started, 3))
            publish()
            continue
        prior = prior_state.get("failures", {}).get(component, {})
        # Include observed host capabilities so starting a missing service permits progress.
        host_inputs = _host_configuration(report)
        failure_key = hashlib.sha256(json.dumps([inputs, host_inputs], sort_keys=True).encode()).hexdigest()
        if prior.get("key") == failure_key and not args.retry_failed:
            state["failures"][component] = prior
            state["errors"][component] = prior["summary"]
            print(json.dumps(prior), file=__import__("sys").stderr, flush=True)
            publish()
            continue
        previous_registration = registered.get(component)
        check_previous_registration(previous_registration, component, state, inputs, requested_args)
        unavailable[component] = "Setup interrupted or verification pending"
        publish()
        operation = "preflight"
        try:
            if component == "static_web":
                operation = "prepare and verify browser"
                state["components"][component] = static_browser(root, effective_args.browser)
            elif component == "web":
                if not report["capabilities"]["docker"]["available"]:
                    _check_docker(report, args)
                    operation = "start Docker engine"
                    docker_ready(args.authorize)
                operation = "prepare and verify Compose browser"
                state["components"][component] = browser(root, args.authorize)
            else:
                prepare_android_node(component)
                if component in ("windows", "linux"):
                    needs_probe = check_desktop_backend(component)
                    prepare_windows_base(component, needs_probe)
                    runtime = args.guest_python_zip if component == "windows" else args.guest_linux_tools
                    if needs_probe and runtime:
                        operation = "prepare desktop template and enroll roles"
                        from .desktop_prepare import prepare_desktop
                        from copy import copy
                        report_stage("Enrolling desktop roles on a disposable overlay")
                        prepared = prepare_desktop(root, args, component)
                        guest_args = copy(args)
                        guest_args.vm_disk = Path(prepared["disk"])
                        guest_args.vm_sha256 = prepared["sha256"]
                        guest_args.vm_chain = prepared["backing_chain"]
                        report_stage("Testing guest authentication and restricted build")
                        probes[component] = enrolled_probe(root, component, guest_args)
                verify_enrollment(component)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            state["components"].pop(component, None)
            detail = safe_detail(exc)
            action = ("Supply the missing authorized resource or correct the reported operation, then run repair. "
                      "Use --retry-failed for a transient failure with unchanged inputs.")
            evidence_dir = root / "setup-evidence"
            evidence_dir.mkdir(exist_ok=True)
            import uuid
            evidence_path = evidence_dir / (uuid.uuid4().hex + ".json")
            failure = {"platform": component, "role": "build and interactive QA" if component in ("windows", "linux") else "provider",
                       "operation": operation, "observed": detail, "action": action,
                       "evidence": str(evidence_path), "seconds": round(time.monotonic() - started, 3),
                       "key": failure_key}
            failure["summary"] = f"{component} {operation}: {detail}. {action} Evidence: {evidence_path}"
            evidence_path.write_text(json.dumps(failure, indent=2), encoding="utf-8")
            state["failures"][component] = failure
            state["errors"][component] = failure["summary"]
            print(failure["summary"], file=__import__("sys").stderr, flush=True)
        effective_args = update_component_options(effective_args)
        publish()
    _pull_images(args, parser, state, publish)
    print(json.dumps(state, indent=2))
    return _exit_status(state, selected)


if __name__ == "__main__":
    raise SystemExit(main())
