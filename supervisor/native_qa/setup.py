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
    p = subprocess.run([str(a) for a in args], input=input, env=env, text=True,
                       capture_output=True, timeout=timeout, check=False)
    if p.returncode:
        raise RuntimeError(f"{Path(str(args[0])).name} failed ({p.returncode}): {p.stderr[-1500:]}")
    return p.stdout.strip()


def diagnostics(root, qemu_root=None):
    system = host()
    machine = platform.machine().lower()
    supported = (system in ("windows", "linux") and machine in ("amd64", "x86_64")
                 or system == "macos" and machine in ("arm64", "aarch64"))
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
    from .qemu import toolchain
    try:
        qemu = toolchain(qemu_root)
        report["capabilities"]["portable_qemu"] = {"available": True, "root": qemu["root"], "accel": qemu["accel"]}
    except (OSError, ValueError) as exc:
        report["capabilities"]["portable_qemu"] = {"available": False, "reason": str(exc)}
    for name, command in {"docker": ["docker", "version", "--format", "{{.Server.Version}}"],
                          "compose": ["docker", "compose", "version", "--short"],
                          "qemu": ["qemu-system-x86_64", "--version"],
                          "xcode": ["xcodebuild", "-version"]}.items():
        if name == "qemu" and system != "linux" or name == "xcode" and system != "macos":
            continue
        try:
            report["capabilities"][name] = {"available": True, "version": run(command, timeout=10)[:300]}
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            report["capabilities"][name] = {"available": False}
    report["capabilities"]["kvm"] = {"available": system == "linux" and os.access("/dev/kvm", os.R_OK | os.W_OK)}
    report["capabilities"]["docker_cli"] = {"available": bool(shutil.which("docker"))}
    for name, command in {"adb": ["adb", "version"], "emulator": ["emulator", "-version"],
                          "qemu_img": ["qemu-img", "--version"]}.items():
        try:
            report["capabilities"][name] = {"available": True, "version": run(command, timeout=10)[:300]}
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            report["capabilities"][name] = {"available": False}
    report["capabilities"]["chromium"] = {"available": bool(shutil.which("chromium") or shutil.which("google-chrome")
        or (system == "windows" and (Path(os.environ.get("ProgramFiles", "C:/Program Files"))
            / "Google/Chrome/Application/chrome.exe").is_file()))}
    report["issues"].append("Desktop templates require licensed OS images and an interactive guest session.")
    return report


def download(url, destination, algorithm, expected):
    if not url.startswith("https://") or len(expected) != hashlib.new(algorithm).digest_size * 2:
        raise ValueError("Invalid pinned download")
    tmp = destination.with_suffix(destination.suffix + ".tmp")
    h = hashlib.new(algorithm)
    try:
        with urllib.request.urlopen(url, timeout=60) as response, tmp.open("wb") as out:
            while chunk := response.read(1024 * 1024):
                h.update(chunk)
                out.write(chunk)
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


def docker_install(system, authorize):
    if not authorize:
        raise ValueError("Administrator and license authorization required")
    if system == "windows":
        run(["winget", "install", "--id", "Docker.DockerDesktop", "--exact", "--version",
             MANIFEST["docker"]["windows_desktop"], "--accept-source-agreements",
             "--accept-package-agreements"], timeout=1800)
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
    else:
        raise ValueError("Docker host installation is unavailable on this host")


def desktop_host(enable, qemu_root=None):
    """Validate the QEMU toolchain without enabling Windows Hyper-V."""
    from .qemu import toolchain
    if host() not in ("windows", "linux"):
        raise ValueError("QEMU desktop guests require Windows or Linux")
    spec = toolchain(qemu_root)
    if host() == "linux" and not os.access("/dev/kvm", os.R_OK | os.W_OK):
        raise ValueError("QEMU requires access to /dev/kvm")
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
    web_smoke(root, image)
    return {"image": image, "tag": tag}


def web_smoke(root, browser_image):
    """Exercise the same Compose and assertion boundary used by candidate reviews."""
    from . import contracts as c
    from .manager import Manager
    from .web import Compose
    import uuid
    tag = "supervisor-qa-smoke:" + uuid.uuid4().hex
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
            manager = Manager(temporary / "state", {"web": Compose(temporary / "compose")}, 1, 4096)
            actions = [{"operation": "navigate", "path": "/"}, {"operation": "click", "selector": "role:button:Cancel"},
                       {"operation": "assert", "selector": "#status", "operator": "equal", "expected": "Cancelled"}]
            for expected in ("Cancelled", "Completed"):
                plan = [*actions[:-1], dict(actions[-1], expected=expected)]
                lease = manager.acquire("setup", "web", candidate, config, 2048)
                evidence = manager.execute(lease, "setup-smoke", plan)
                binding = dict(project="setup", platform="web", candidate=candidate, config=config,
                               test_id="setup-smoke", actions=plan)
                if not manager.matches(evidence, **binding, failed=expected == "Completed"):
                    raise ValueError("Compose behavioral smoke failed")
        finally:
            try:
                run(["docker", "image", "rm", tag], timeout=30)
            except (RuntimeError, OSError, subprocess.SubprocessError):
                pass


def smoke_platform(root, platform, spec):
    """Run an operator-provided known-good application in the actual provider."""
    from . import contracts as c
    from .manager import Manager
    from .remote import Node
    from .vm import VM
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
    actions = c.plan(platform, spec["actions"])
    evidence = manager.execute(lease, c.digest(["setup-smoke", actions]), actions)
    if not manager.verify(evidence, project=spec["project"], platform=platform, candidate=candidate,
                          config=config, test_id=c.digest(["setup-smoke", actions]), actions=actions):
        raise ValueError("Native smoke assertion failed")
    negative = [dict(a) for a in actions]
    assertion = next(a for a in reversed(negative) if a["operation"] == "assert")
    assertion.update(operator="equal", expected="__supervisor_negative_control__")
    negative_id = c.digest(["setup-negative", negative])
    lease = manager.acquire(spec["project"], platform, candidate, config, spec.get("memory_mb", 4096))
    control = manager.execute(lease, negative_id, negative)
    if not manager.matches(control, project=spec["project"], platform=platform, candidate=candidate,
                           config=config, test_id=negative_id, actions=negative, failed=True):
        raise ValueError("Native negative control did not produce an assertion failure")
    result = {"smoke": evidence, "negative_control": control, "endpoint": c.digest(spec.get("endpoint")),
              "template": c.digest(config.get("vm")), "verified": True}
    if spec.get("managed_node"):
        result["managed_node"] = spec["managed_node"]
        result["node"] = spec["endpoint"]
        if platform in ("windows", "linux"):
            result["vm"] = config["vm"]
    if spec.get("project_build"):
        if spec["project_build"].get("deployment", {}).get("kind") != platform:
            raise ValueError("Project build deployment differs from smoke platform")
        result["project_defaults"] = {"build": spec["project_build"]}
        if platform in ("android", "ios"):
            result["project_defaults"]["node"] = spec["endpoint"]
    return result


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
    if platform in ("windows", "linux"):
        saved = json.loads((folder / "vm-input.json").read_text(encoding="utf-8")) if (folder / "vm-input.json").exists() else {}
        disk = args.vm_disk or (Path(saved["disk"]) if saved.get("disk") else None)
        digest = args.vm_sha256 or saved.get("sha256")
        switch = args.vm_switch or saved.get("switch")
        if not disk or not digest:
            raise ValueError("Supply the authorized clean --vm-disk and --vm-sha256")
        vm = {"disk": str(disk.resolve(strict=True)), "sha256": c.sha(digest),
              "guest": endpoint}
        from .vm import backend_for
        backend = ("qemu" if args.qemu_root or saved.get("qemu") else
                   saved.get("backend") or ("hyperv" if host() == "windows" and switch else "qemu"))
        vm["backend"] = backend
        if backend == "qemu":
            from .qemu import toolchain
            vm["qemu"] = toolchain(args.qemu_root or saved.get("qemu", {}).get("root"))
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
        finally:
            provider.destroy(lease)
        from .enrollment import save
        save(folder / "vm-input.json", {k: vm[k] for k in ("disk", "sha256", "backend", "qemu", "switch") if k in vm})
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
    actions = [{"operation": "launch", "app": "fixture"},
               {"operation": "click", "selector": "Cancel" if platform == "linux" else "cancel"},
               {"operation": "assert", "selector": "Cancelled" if platform == "linux" else "status",
                "operator": "equal", "expected": "Cancelled"}]
    return {"project": "setup", "endpoint": endpoint, "config": config, "actions": actions,
            "memory_mb": 4096, "managed_node": True}


def static_browser(root, browser=None):
    """Prepare a pinned Playwright runtime and verify a real artifact and negative control."""
    import sys
    from . import contracts as c
    from .local_web import LocalWeb, runtime_identity
    from .build import Builds
    from .manager import Manager
    if not browser:
        candidates = ([Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Google/Chrome/Application/chrome.exe",
                       Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe"]
                      if host() == "windows" else [])
        browser = next((str(p) for p in candidates if p.is_file()), None)
        browser = browser or shutil.which("chromium") or shutil.which("google-chrome")
    if not browser:
        raise ValueError("Install a compatible Chromium browser or supply --browser")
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
    runtime = runtime_identity(python, browser)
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
        provider = LocalWeb(temp / "leases")
        manager = Manager(temp / "evidence", {"web": provider})
        for path, expected in (("/", True), ("/bad.html", False)):
            actions = [{"operation": "navigate", "path": path},
                       {"operation": "click", "selector": "role:button:Cancel"},
                       {"operation": "assert", "selector": "#status", "operator": "equal", "expected": "Cancelled"}]
            lease = manager.acquire("setup", "web", candidate, config)
            evidence = manager.execute(lease, c.digest(["smoke", path]), actions)
            actual = manager.verify(evidence, project="setup", platform="web", candidate=candidate,
                                    config=config, test_id=c.digest(["smoke", path]), actions=actions)
            if actual != expected:
                raise ValueError("Local browser smoke did not discriminate the control")
    return {"runtime": runtime, "verified": True}


def main(argv=None):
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
    parser.add_argument("--node-port", type=int, default=9443)
    parser.add_argument("--qemu-root", type=Path, help="Portable QEMU directory containing system and image executables")
    parser.add_argument("--vm-disk", type=Path, help="Clean QCOW2 guest template")
    parser.add_argument("--vm-sha256")
    parser.add_argument("--vm-switch")
    parser.add_argument("--vm-host-address", help="Dedicated internal adapter IPv4 address/prefix")
    parser.add_argument("--probe-config", type=Path, help="Operator-owned platform smoke and enrollment configuration")
    parser.add_argument("--image", action="append", default=[], help="Pinned build/runtime image to prepare")
    parser.add_argument("--enable-host-features", action="store_true", help="Authorize elevated desktop host setup")
    parser.add_argument("--authorize", action="store_true", help="Authorize installation or managed cleanup")
    parser.add_argument("--accept-licenses", action="store_true", help="Confirm you reviewed applicable licenses")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    if root == Path(root.anchor) or root == Path.home().resolve() or root == HERE:
        parser.error("Choose a dedicated installation directory")
    if args.command == "status":
        report = diagnostics(root, args.qemu_root)
        registered = root / "capabilities.json"
        if registered.is_file():
            report["registration"] = json.loads(registered.read_text(encoding="utf-8"))
        print(json.dumps(report, indent=2))
        return 0
    if not args.authorize:
        parser.error("--authorize is required for changes")
    if args.command == "enroll":
        if not args.accept_licenses or not all((args.node_platform, args.node_host, args.node_name, args.node_bind)):
            parser.error("Enrollment requires license acceptance and node platform, host, name and bind")
        import sys
        marker = root / ".supervisor-native-qa"
        if root.exists() and not marker.exists() and any(root.iterdir()):
            parser.error("Use an empty dedicated directory for first installation")
        root.mkdir(parents=True, exist_ok=True)
        marker.write_text("Supervisor native QA v1\n", encoding="utf-8")
        return subprocess.run([sys.executable, "-B", str(HERE.parents[1] / "tools/native_companion.py"),
            "bundle", "--root", str(root), "--platform", args.node_platform, "--host", args.node_host,
            "--name", args.node_name, "--bind", args.node_bind, "--port", str(args.node_port),
            "--authorize", "--accept-licenses"], check=False).returncode
    marker = root / ".supervisor-native-qa"
    if args.command == "uninstall":
        if not marker.is_file():
            parser.error("Not a managed native QA installation")
        if (root / "android-node").exists():
            from .enrollment import stop_android
            stop_android(root)
        for name in ("android-node", "android-jdk.json", "mobile", "static-runtime", "capabilities.json", "setup-state.json"):
            path = root / name
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            elif path.is_file() or path.is_symlink():
                path.unlink()
        print("Managed runtimes removed. Enrollment, evidence and Docker images were retained.")
        return 0
    selected = args.components.split(",")
    if not selected or any(x not in ("static_web", "web", "windows", "linux", "android", "ios") for x in selected):
        parser.error("Unsupported component")
    if not args.accept_licenses:
        parser.error("Review applicable tool licenses, then pass --accept-licenses")
    report = diagnostics(root, args.qemu_root)
    if not report["supported"]:
        parser.error("Unsupported host")
    root.mkdir(parents=True, exist_ok=True)
    if not marker.exists() and any(root.iterdir()):
        parser.error("Use an empty dedicated directory for first installation")
    marker.write_text("Supervisor native QA v1\n", encoding="utf-8")
    state_path = root / "setup-state.json"
    state = {"version": MANIFEST["version"], "components": {}, "errors": {}}
    capabilities_path = root / "capabilities.json"
    previous = json.loads(capabilities_path.read_text(encoding="utf-8")) if capabilities_path.exists() else {}
    registered = previous.get("registered", {}) if previous.get("manifest_version") == MANIFEST["version"] else {}
    unavailable = previous.get("unavailable", {}) if previous.get("manifest_version") == MANIFEST["version"] else {}
    def publish():
        for path, value in ((state_path, state), (capabilities_path, {
                "manifest_version": MANIFEST["version"], "registered": registered,
                "unavailable": unavailable, "host": report["host"]})):
            temporary = path.with_suffix(".tmp")
            temporary.write_text(json.dumps(value, indent=2), encoding="utf-8")
            temporary.replace(path)
    probes = json.loads(args.probe_config.read_text(encoding="utf-8")) if args.probe_config else {}
    import time
    for component in dict.fromkeys(selected):
        registered.pop(component, None)
        unavailable[component] = "Setup interrupted or verification pending"
        publish()
        started = time.monotonic()
        try:
            if component == "static_web":
                state["components"][component] = static_browser(root, args.browser)
            elif component == "web":
                if not report["capabilities"]["docker"]["available"]:
                    if report["capabilities"]["docker_cli"]["available"]:
                        raise ValueError("Docker CLI exists but its engine is unreachable. Start the authorized Docker engine and retry.")
                    docker_install(host(), args.authorize and args.accept_licenses)
                state["components"][component] = browser(root, args.authorize)
            else:
                if component == "android" and component not in probes:
                    javac = shutil.which("javac")
                    jdk_record = root / "android-jdk.json"
                    saved_jdk = Path(json.loads(jdk_record.read_text())["path"]) if jdk_record.exists() else None
                    jdk = args.android_jdk or saved_jdk or (Path(javac).resolve().parent.parent if javac else None)
                    if not jdk or not (jdk / "bin" / ("javac.exe" if host() == "windows" else "javac")).is_file():
                        raise ValueError("Install an authorized JDK 17 or supply --android-jdk PATH, then repair.")
                    from .enrollment import save
                    save(jdk_record, {"path": str(jdk.resolve())})
                    if report.get("free_bytes", 100 * 1024**3) < 10 * 1024**3 and not (root / "mobile/sdk").exists():
                        raise ValueError("Android setup requires at least 10 GiB free at --root for SDK and AVD.")
                    info = mobile(root, host(), args.accept_licenses)
                    emulator = Path(info["sdk"]) / "emulator" / ("emulator.exe" if host() == "windows" else "emulator")
                    try:
                        run([emulator, "-accel-check"], timeout=30)
                    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                        raise ValueError("Android acceleration unavailable. Enable host virtualization and the "
                                         "supported emulator hypervisor, reboot if required, then repair.") from exc
                    from .enrollment import android_node
                    probes[component] = android_node(root, info, jdk.resolve())
                if component in ("windows", "linux"):
                    if component not in probes:
                        saved_path = root / "enrollment" / component / "vm-input.json"
                        saved = json.loads(saved_path.read_text(encoding="utf-8")) if saved_path.exists() else {}
                        if saved.get("backend") == "hyperv" and not args.qemu_root:
                            internal_switch(args.vm_switch or saved["switch"], args.enable_host_features,
                                            args.vm_host_address)
                        elif not (saved.get("switch") and not saved.get("qemu") and not args.qemu_root):
                            desktop_host(args.enable_host_features, args.qemu_root or saved.get("qemu", {}).get("root"))
                if component not in probes and (root / "enrollment" / component / "endpoint.json").is_file():
                    probes[component] = enrolled_probe(root, component, args)
                if component not in probes:
                    raise ValueError("No managed enrollment for " + component +
                                     ". Run enroll and install the companion as documented in docs/native-qa.md, "
                                     "or supply an operator-managed --probe-config.")
                state["components"][component] = smoke_platform(root, component, probes[component])
                if component == "android" and probes[component].get("managed_node"):
                    from .enrollment import android_startup
                    android_startup(root)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            state["components"].pop(component, None)
            state["errors"][component] = str(exc)
        if component in state["components"]:
            state["components"][component]["setup_seconds"] = round(time.monotonic() - started, 3)
            registered[component] = state["components"][component]
            unavailable.pop(component, None)
        else:
            unavailable[component] = state["errors"][component]
        publish()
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
    print(json.dumps(state, indent=2))
    return 1 if state["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
