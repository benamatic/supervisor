"""Disposable Hyper-V and QEMU/KVM guests with authenticated guest agents."""
import json
import os
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import time

from . import contracts as c
from .build import sha
from .remote import Node
from .setup import run


def backend_for(vm):
    backend = vm.get("backend") or ("qemu" if vm.get("qemu") or os.name != "nt" else "hyperv")
    if backend not in ("qemu", "hyperv"):
        raise ValueError("Unsupported desktop backend")
    return backend


def file_hash(path):
    return sha(Path(path))


def verify_backing_chain(chain):
    """Check pinned backing files, rehashing when their host file identity changes."""
    for entry in chain:
        path = Path(entry["path"]).resolve(strict=True)
        stat = path.stat()
        stamp = (stat.st_size, stat.st_mtime_ns, stat.st_ino)
        if stamp != (entry.get("size"), entry.get("mtime_ns"), entry.get("file_id")):
            if file_hash(path) != c.sha(entry["sha256"]):
                raise ValueError("VM backing file checksum differs: " + str(path))


def verify_template(vm, *, always_hash=False):
    """Check the pinned template and every declared backing-chain member."""
    base = Path(vm["disk"]).resolve(strict=True)
    digest = c.sha(vm["sha256"])
    chain = vm.get("backing_chain", [])
    pinned = any(Path(e["path"]).resolve() == base and e["sha256"] == digest for e in chain)
    if (always_hash or not pinned) and file_hash(base) != digest:
        raise ValueError("VM template checksum differs")
    verify_backing_chain(chain)
    return base


class VM:
    execution_kind = "native"

    def __init__(self, root, platform, backend):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.platform, self.backend = platform, backend

    def directory(self, lease):
        return self.root / c.identifier(lease["id"])

    def ps(self, script, **values):
        env = dict(os.environ, **{"SQA_" + k.upper(): str(v) for k, v in values.items()})
        return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                               "$ErrorActionPreference='Stop'; " + script],
                              env=env, capture_output=True, text=True, timeout=120, check=True).stdout.strip()

    def create(self, lease):
        node = self.boot(lease)
        result = node.create(lease)
        cfg = json.loads(lease["config"])
        return dict(result, vm_template=cfg["vm"]["sha256"])

    def hibernate_receipt(self, lease, operation_id):
        state = json.loads((self.directory(lease) / "vm.json").read_text(encoding="utf-8"))
        return Node(state["endpoint"], self.platform).hibernate_receipt(lease, operation_id)

    def arm_hibernate(self, lease, operation_id):
        state = json.loads((self.directory(lease) / "vm.json").read_text(encoding="utf-8"))
        return Node(state["endpoint"], self.platform).arm_hibernate(lease, operation_id)

    def commit_hibernate(self, lease, operation_id):
        state = json.loads((self.directory(lease) / "vm.json").read_text(encoding="utf-8"))
        return Node(state["endpoint"], self.platform).commit_hibernate(lease, operation_id)

    def boot(self, lease):
        cfg = json.loads(lease["config"])
        vm = cfg["vm"]
        base = verify_template(vm)
        directory = self.directory(lease)
        directory.mkdir()
        state = {"name": "sqa-" + lease["id"], "endpoint": vm["guest"]}
        if self.platform=="windows" and cfg.get("node_app",{}).get("executable")=="SupervisorSource.exe":
            state["source_guest_tools"]=True
        state_path = directory / "vm.json"
        state_path.write_text(json.dumps(state), encoding="utf-8")
        if self.backend == "qemu" and vm.get("qemu"):
            if os.name != "nt" and vm["qemu"]["accel"] == "kvm" and not os.access("/dev/kvm", os.R_OK | os.W_OK):
                raise ValueError("KVM access is required")
            from . import qemu
            process = qemu.launch(directory, state, vm, lease["memory"], state_path, self.platform)
        elif self.backend == "hyperv":
            disk = directory / "guest.vhdx"
            shutil.copyfile(base, disk)
            self.ps("""
                $switch = Get-VMSwitch -Name $env:SQA_SWITCH
                if ($switch.SwitchType -ne 'Internal') { throw 'Internal switch required' }
                if (Get-VMNetworkAdapter -All | Where-Object SwitchName -eq $env:SQA_SWITCH) {
                    throw 'Dedicated switch already in use'
                }
                New-VM -Name $env:SQA_NAME -Generation 2 -VHDPath $env:SQA_DISK -SwitchName $env:SQA_SWITCH | Out-Null
                Set-VM -Name $env:SQA_NAME -Notes $env:SQA_NAME -MemoryStartupBytes ([int64]$env:SQA_MEMORY * 1MB) -ProcessorCount 2
                Start-VM -Name $env:SQA_NAME | Out-Null
            """, name=state["name"], disk=disk, switch=vm["switch"], memory=lease["memory"])
        elif self.backend == "qemu":
            if not os.access("/dev/kvm", os.R_OK | os.W_OK):
                raise ValueError("KVM access is required")
            disk = directory / "guest.qcow2"
            if vm.get("qemu"):
                from .qemu import tools
                system, image = tools(vm["qemu"])
            else:
                system, image = "qemu-system-x86_64", "qemu-img"
            run([image, "create", "-f", "qcow2", "-F", "qcow2", "-b", base, disk])
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            state["endpoint"] = dict(vm["guest"], host="127.0.0.1", port=port)
            state_path.write_text(json.dumps(state), encoding="utf-8")
            run([system, "-name", state["name"], "-machine", "q35,accel=kvm",
                 "-m", str(lease["memory"]), "-smp", "2", "-drive", f"file={disk},if=virtio,format=qcow2",
                 "-netdev", f"user,id=net0,restrict=on,hostfwd=tcp:127.0.0.1:{port}-:9443",
                 "-device", "virtio-net-pci,netdev=net0", "-display", "none", "-daemonize",
                 "-qmp", f"unix:{directory / 'qmp.sock'},server=on,wait=off"], timeout=60)
        else:
            raise ValueError("Unsupported VM backend")
        deadline = min(lease["expires"], time.time() + 180)
        windows_qemu = self.platform == "windows" and self.backend == "qemu"
        if windows_qemu:
            # The forwarding port opens before the guest network stack.
            time.sleep(max(0, min(10, deadline - time.time())))
        attempts = 0
        guest_error = None
        last_error = "Guest readiness was not established"
        while time.time() < deadline:
            if self.backend == "qemu" and vm.get("qemu") and process.poll() is not None:
                raise RuntimeError("Portable QEMU exited: inspect the owned qemu.log")
            try:
                if self.backend == "hyperv":
                    ip = self.ps(r"""
                        $ips = (Get-VMNetworkAdapter -VMName $env:SQA_NAME).IPAddresses
                        $ips | Where-Object { $_ -match '^\d+\.\d+\.\d+\.\d+$' -and $_ -notlike '169.254.*' } | Select-Object -First 1
                    """, name=state["name"])
                    if not ip:
                        raise RuntimeError("Guest has no address")
                    state["endpoint"] = dict(vm["guest"], host=ip, port=9443)
                    state_path.write_text(json.dumps(state), encoding="utf-8")
                node = Node(state["endpoint"], self.platform)
                attempts += 1
                remaining = max(0.1, deadline - time.time())
                report = node.request("health", {}, timeout=min(20 if windows_qemu else 5, remaining))
                if report.get("platform") != self.platform:
                    raise RuntimeError("Guest platform mismatch")
                break
            except ssl.SSLCertVerificationError:
                raise
            except (OSError, RuntimeError, ValueError) as exc:
                last_error = type(exc).__name__ + ": " + str(exc)[:300]
                if isinstance(exc, RuntimeError):
                    guest_error = last_error
                time.sleep(max(0, min(2, deadline - time.time())))
        else:
            raise RuntimeError(f"Guest boot or authenticated readiness timed out after {attempts} probes: "
                               + (guest_error or last_error))
        return node

    def execute(self, lease, action):
        state = json.loads((self.directory(lease) / "vm.json").read_text(encoding="utf-8"))
        if os.name == "nt" and self.platform in ("windows", "linux") and self.backend == "qemu" and action["operation"] in (
                "click", "assert", "state", "elements", "windows", "screenshot"):
            from . import host_visual
            c.action(self.platform, action)
            state["visual_evidence_root"] = str(self.root.parent / "visual-evidence")
            return host_visual.execute(state, action)
        return Node(state["endpoint"], self.platform).execute(lease, action)

    def _attach_launcher(self, state, cfg, node, lease):
        if (self.platform != "windows"
                or cfg.get("node_app", {}).get("executable") != "SupervisorSource.exe"):
            return
        from supervisor.desktop_tools import LauncherClient
        client = LauncherClient(None if self.backend=="sandbox" else node, lease, state)
        if client.discover()["status"] == "available":
            state["guest_tool_call"] = client.call
            state["guest_lifecycle_call"] = client.diagnostic

    def execute_job(self, lease, job, bundle=None, purpose="verification", already_launched=False, interrupted=lambda: False):
        state = json.loads((self.directory(lease) / "vm.json").read_text(encoding="utf-8"))

        sandbox = self.backend=="sandbox" and self.platform=="windows" and "sandbox" in state

        def check_desktop_job(state):
            if sandbox and os.name=="nt":
                return
            if (
                os.name != "nt"
                or self.platform not in ("windows", "linux")
                or self.backend != "qemu"
                or "qmp_port" not in state
            ):
                raise ValueError("Host visual observation requires an owned QEMU lease and Windows OCR host")

        def positive_assertion(positive, action):
            return positive or (action["operation"] == "assert" and action["operator"] == "equal"
                                and action["selector"] == "screen")

        def matches_text(actual, expected, positive, typed):
            return actual == expected or (
                positive
                and expected in actual
                and (not typed or " " in expected or expected in actual.split())
            )

        def check_typed_text(typed, expected):
            if (
                typed
                and " " not in expected
                and expected in result["actual"]
                and expected not in result["actual"].split()
            ):
                raise ValueError("Typed value not independently resolved")

        def verify_results(results):
            if len(results) > 1 and job["visual_actions"][len(results) - 2]["operation"] == "type":
                raise ValueError("Typed input could not be independently read back")
            if not any(
                a["operation"]
                in ("click", "double_click", "right_click", "drag", "type", "key", "app_close", "scroll")
                for a in job["visual_actions"][: len(results) - 1]
            ):
                raise ValueError("Initial application screen not observed")

        if sandbox and not job.get("visual_actions"):
            raise ValueError("Sandbox requires host visual checks")
        if job.get("visual_actions"):
            from . import guest_jobs, host_visual
            guest_jobs.validate(job)
            check_desktop_job(state)
            cfg = json.loads(lease["config"])
            state["visual_evidence_root"] = str(self.root.parent / "visual-evidence")
            node = self if sandbox else Node(state["endpoint"], self.platform)
            deadline = time.monotonic() + job["timeout"]
            if not already_launched:
                launched = node.execute(lease, {"operation": "launch", "app": cfg["app"]})
                if launched.get("passed") is not True:
                    raise ValueError("Restricted candidate launch failed")
            from .browser_console import pause_point
            folder = self.directory(lease)
            def guard():
                pause_point(folder, deadline)
                if interrupted() or time.monotonic() >= deadline:
                    raise TimeoutError("Guest input interrupted")
            state["input_guard"] = guard
            self._attach_launcher(state, cfg, node, lease)
            (folder/"visual-running").touch()
            try:
                results = []
                for action in job["visual_actions"]:
                    pause_point(folder,deadline)
                    if time.monotonic() >= deadline:
                        raise TimeoutError("Host visual observation deadline exceeded")
                    # Adjacent screen assertions can share a single measurement.
                    # Never reuse an observation across any input or state transition.
                    previous = results[-1] if results and "actual" in results[-1] else None
                    positive = action["operation"] == "assert" and action["operator"] == "contains"
                    if (positive and previous and job["visual_actions"][len(results)-1].get("selector") == "screen"
                            and action["expected"] in previous["actual"]):
                        result = dict(previous)
                    else:
                        result = host_visual.execute(state, action, deadline)
                    if positive_assertion(positive, action):
                        visible_deadline = min(deadline, time.monotonic() + (9 if results else 15))
                        tries = 0
                        expected = action["expected"]
                        typed = any(a["operation"]=="type" and a["text"]==expected
                                    for a in job["visual_actions"][:len(results)])
                        while time.monotonic() < visible_deadline:
                            actual = result["actual"]
                            if (matches_text(actual, expected, positive, typed)):
                                break
                            # Vary sampling to avoid consistently capturing the caret.
                            time.sleep((.09,.33,.57)[tries % 3])
                            tries += 1
                            result = host_visual.execute(dict(state,region_scan=tries==5),action,deadline)
                        check_typed_text(typed, expected)
                    result["action_sha256"] = c.digest(action)
                    results.append(result)
                    if action["operation"] == "assert":
                        actual, expected = result["actual"], action["expected"]
                        passed = {"equal": actual == expected, "contains": expected in actual,
                                  "not_equal": actual != expected}[action["operator"]]
                        result["passed"] = passed
                        if not passed:
                            verify_results(results)
                            break
            finally:
                (folder/"visual-running").unlink(missing_ok=True)
            pause_point(folder,deadline)
            if time.monotonic() >= deadline:
                raise TimeoutError("Host visual observation deadline exceeded")
            return {"completed": True, "exit_code": 0, "stdout": results[-1]["actual"], "stderr": "",
                    "screenshot_sha256": results[-1]["screenshot_sha256"],
                    "visual_results": results, "observer_isolation": "guest_sandbox" if sandbox else "host_qmp",
                    "launch_reused": already_launched,
                    "job_sha256": c.digest(job), "candidate": json.loads(lease["candidate"]),
                    "lease": lease["id"], "files_sha256": c.digest(bundle["files"]) if bundle else None}
        return Node(state["endpoint"], self.platform).execute_job(lease, job, bundle=bundle, purpose=purpose)

    def ready(self, lease):
        state = json.loads((self.directory(lease) / "vm.json").read_text(encoding="utf-8"))
        return Node(state["endpoint"], self.platform).ready(lease)

    def renew(self, lease, expires):
        state = json.loads((self.directory(lease) / "vm.json").read_text(encoding="utf-8"))
        return Node(state["endpoint"], self.platform).renew(lease, expires)

    def qmp_quit(self, path, name):
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(10)
            sock.connect(str(path))
            with sock.makefile("rwb", buffering=0) as stream:
                json.loads(stream.readline())
                def command(op):
                    stream.write(json.dumps({"execute": op}).encode() + b"\n")
                    while True:
                        value = json.loads(stream.readline())
                        if "error" in value:
                            raise RuntimeError("QMP command failed")
                        if "return" in value:
                            return value["return"]
                command("qmp_capabilities")
                if command("query-name").get("name") != name:
                    raise ValueError("QEMU ownership mismatch")
                command("quit")

    def destroy_authorized(self, lease, authorize):
        return self.destroy(lease, authorize=authorize)

    def destroy(self, lease, *, authorize=None):
        directory = self.directory(lease)
        path = directory / "vm.json"
        if not path.exists():
            return
        state = json.loads(path.read_text(encoding="utf-8"))
        if self.backend == "qemu" and "qmp_port" in state:
            from . import qemu
            if (state.get("name") != "sqa-" + lease["id"]
                    or Path(state["disk"]).resolve() != directory.resolve() / "guest.qcow2"):
                raise ValueError("QEMU lease or overlay ownership mismatch")
            transport = state.get("bounded_transport")
            system_quota = (state.get("recovery") or {}).get("mode") == "system" and transport
            if system_quota and not callable(authorize):
                raise ValueError("Owned system quota cleanup requires manager authorization")
            qemu.stop(state)
            if system_quota:
                from .filter_service import stop
                stop(transport, authorize)
        elif self.backend == "hyperv":
            self.ps("""
                $vm = Get-VM -Name $env:SQA_NAME -ErrorAction SilentlyContinue
                if ($vm) {
                    if ($vm.Notes -ne $env:SQA_NAME) { throw 'VM ownership mismatch' }
                    if ($vm.State -ne 'Off') { Stop-VM -VM $vm -TurnOff -Force }
                    Remove-VM -VM $vm -Force
                }
            """, name=state["name"])
        elif (directory / "qmp.sock").exists():
            self.qmp_quit(directory / "qmp.sock", state["name"])
        shutil.rmtree(directory)


class BuildVM(VM):
    """Boot a disposable build guest without installing an application."""
    def create(self, lease):
        self.boot(lease)
        return {"platform": self.platform}

    def ready(self, lease):
        # Build guests have an authenticated agent and no application lease.
        state = json.loads((self.directory(lease) / "vm.json").read_text(encoding="utf-8"))
        report = Node(state["endpoint"], self.platform).request("health", {}, timeout=10)
        role = report.get("roles", {}).get("build")
        expected = json.loads(lease["config"]).get("build_contract")
        if role is not None and expected:
            if role.get("missing"):
                raise ValueError("Guest build isolation is not configured: " + ", ".join(role["missing"]))
            if (role.get("contracts", {}).get(expected["name"]) != expected["sha256"]
                    and not (role.get("approved_contracts") is True and expected.get("approved_contract"))):
                raise ValueError("Guest build contract differs from the approved recipe")
        return {"passed": True, "build_role": "configured" if role is not None else "unreported; actual build verifies isolation"}

    def build(self, lease_id, payload):
        state = json.loads((self.directory({"id": lease_id}) / "vm.json").read_text(encoding="utf-8"))
        node = Node(state["endpoint"], self.platform)
        if "source_path" in payload:
            payload = dict(payload)
            path = Path(payload.pop("source_path"))
            destination = payload.pop("output_path", None)
            if destination and node.supports("build_download"):
                return node.upload(path, dict(payload, operation="build", platform=self.platform), destination)
            if not node.supports("upload"):
                import base64
                if path.stat().st_size > 128 * 1024**2:
                    raise ValueError("Legacy native build transfer limit exceeded")
                result = node.request("build", dict(payload, source=base64.b64encode(path.read_bytes()).decode()), timeout=650)
                if destination:
                    Path(destination).write_bytes(base64.b64decode(result.pop("artifact"), validate=True))
                return result
            result = node.upload(path, dict(payload, operation="build", platform=self.platform))
            if destination:
                import base64
                Path(destination).write_bytes(base64.b64decode(result.pop("artifact"), validate=True))
            return result
        return node.request("build", payload, timeout=650)
