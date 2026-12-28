"""Prepare an owned QEMU overlay through the base image's QEMU guest agent."""
import base64
import json
from pathlib import Path
import socket
import subprocess
import sys
import time
import uuid
import zipfile

from . import qemu
from .build import sha
from .setup import HERE, run

ROOT = HERE.parents[1]


class GuestAgent:
    def __init__(self, port, deadline):
        self.socket = socket.create_connection(("127.0.0.1", port), timeout=5)
        self.socket.settimeout(max(0.1, min(5, deadline - time.monotonic())))
        self.stream = self.socket.makefile("rwb", buffering=0)
        self.deadline = deadline
        # Discard stale replies from a previous agent connection.
        token = uuid.uuid4().int & ((1 << 52) - 1)
        try:
            self.stream.write(b"\xff" + json.dumps({"execute": "guest-sync-delimited",
                              "arguments": {"id": token}}).encode() + b"\n")
            # The Windows agent can emit a parse error for the leading sentinel
            # before returning the correct delimited response. Old replies can
            # also be present. Accept only our unique synchronization token.
            sync_deadline = min(deadline, time.monotonic() + 5)
            while time.monotonic() < sync_deadline:
                self.socket.settimeout(max(0.1, sync_deadline - time.monotonic()))
                line = self.stream.readline()
                if not line:
                    break
                try:
                    reply = json.loads(line.rsplit(b"\xff", 1)[-1])
                except (ValueError, UnicodeError):
                    continue
                if isinstance(reply, dict) and reply.get("return") == token:
                    self.socket.settimeout(15)
                    return
            raise RuntimeError("Guest agent synchronization failed: no matching token")
        except BaseException:
            self.close()
            raise

    def close(self):
        self.stream.close()
        self.socket.close()

    def call(self, operation, **arguments):
        self.stream.write(json.dumps({"execute": operation, "arguments": arguments}).encode() + b"\n")
        reply = json.loads(self.stream.readline())
        if "error" in reply:
            # Guest agent messages can include paths, but never echo request arguments.
            raise RuntimeError(operation + ": " + str(reply["error"].get("class", "guest error")))
        return reply["return"]

    def execute(self, path, args):
        pid = self.call("guest-exec", path=path, arg=args, **{"capture-output": True})["pid"]
        while time.monotonic() < self.deadline:
            result = self.call("guest-exec-status", pid=pid)
            if result.get("exited"):
                if result.get("exitcode") != 0:
                    raise RuntimeError("Guest setup process exited " + str(result.get("exitcode")) +
                                       "; inspect protected guest setup result")
                return base64.b64decode(result.get("out-data", "")).decode(errors="replace")
            time.sleep(0.5)
        raise TimeoutError("Guest setup deadline exceeded")

    def upload(self, local, remote):
        handle = self.call("guest-file-open", path=remote, mode="wb")
        try:
            with Path(local).open("rb") as source:
                while chunk := source.read(48 * 1024):
                    result = self.call("guest-file-write", handle=handle,
                                       **{"buf-b64": base64.b64encode(chunk).decode()})
                    if result["count"] != len(chunk):
                        raise RuntimeError("Incomplete guest file transfer")
        finally:
            self.call("guest-file-close", handle=handle)

    def read_small(self, remote, count=1024):
        handle = self.call("guest-file-open", path=remote, mode="rb")
        try:
            result = self.call("guest-file-read", handle=handle, count=count)
            return base64.b64decode(result.get("buf-b64", "")).decode(errors="replace").strip()
        finally:
            self.call("guest-file-close", handle=handle)


def wait_for_agent(proc, state, port, deadline, log_path):
    """Wait for the guest to open its management channel before connecting."""
    last_error = "Guest has not opened the management channel"
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"Owned QEMU exited with status {proc.returncode}; inspect {log_path}")
        agent = None
        try:
            if qemu.guest_channel_open(state):
                agent = GuestAgent(port, deadline)
                agent.call("guest-ping")
                return agent
            last_error = "Guest virtio-serial frontend has not opened (check guest driver/service and boot)"
        except (OSError, ValueError, RuntimeError) as exc:
            last_error = type(exc).__name__ + ": " + str(exc)[:300]
            if agent:
                agent.close()
        time.sleep(min(2, max(0, deadline - time.monotonic())))
    raise TimeoutError(f"QEMU Guest Agent unavailable ({last_error}); inspect {log_path}")


def _unpack_desktop(archive, bundle, platform, script, runtime):
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        # Enrollment is durable, but its exported code may belong to an older
        # installer revision. Keep the original keys and enrollment metadata, and
        # package current trusted code for every new managed template.
        z.write(bundle / "enrollment.json", "bundle/enrollment.json")
        for name in ("ca.crt", "server.crt", "server.key"):
            z.write(bundle / "keys" / name, "bundle/keys/" + name)
        for path in sorted(HERE.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                z.write(path, "bundle/supervisor/native_qa/" + path.relative_to(HERE).as_posix())
        for name in ("native_node.py", "native_companion.py", "install_apple_node.py"):
            z.write(ROOT / "tools" / name, "bundle/tools/" + name)
        if platform == "linux":
            # Windows working trees can contain CRLF shell scripts.
            z.writestr(script.name, script.read_bytes().replace(b"\r\n", b"\n"))
        else:
            z.write(script, script.name)
        z.write(runtime, "python.zip" if platform == "windows" else "tools.zip")


def _configure_windows(platform, agent, archive, stage):
    if platform == "windows":
        ps = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
        remote = r"C:\ProgramData\SupervisorBootstrap"
        agent.execute(
            ps,
            [
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "$ErrorActionPreference='Stop'; New-Item -ItemType Directory -Force '"
                + remote
                + "' | Out-Null; icacls '"
                + remote
                + "' /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' "
                "'*S-1-5-32-544:(OI)(CI)F' | Out-Null; if ($LASTEXITCODE) { exit 1 }",
            ],
        )
        agent.upload(archive, remote + r"\setup.zip")
        try:
            agent.execute(
                ps,
                [
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-Command",
                    "$ErrorActionPreference='Stop'; Expand-Archive -Force '"
                    + remote
                    + r"\setup.zip' '"
                    + remote
                    + "'; & '"
                    + remote
                    + r"\windows_setup.ps1'; if (-not $?) { exit 1 }",
                ],
            )
        except RuntimeError as exc:
            try:
                detail = agent.read_small(r"C:\ProgramData\SupervisorNative\setup-result")
            except RuntimeError:
                detail = "Guest setup result unavailable"
            for log_name in ("companion-stdout.log", "companion-stderr.log"):
                try:
                    log = agent.read_small(r"C:\ProgramData\SupervisorNative" + "\\" + log_name, count=16384)
                except (OSError, ValueError, RuntimeError):
                    continue
                (stage / log_name).write_text(log, encoding="utf-8")
            detail += "; protected guest diagnostics retained in " + str(stage)
            raise RuntimeError(str(exc) + "; " + detail + "; inspect windows_setup.ps1") from exc
        if agent.read_small(r"C:\ProgramData\SupervisorNative\setup-result") != "ready":
            raise RuntimeError("Windows guest setup did not report readiness")
    else:
        remote = "/opt/supervisor-bootstrap"
        agent.execute("/bin/sh", ["-c", "install -d -m 700 " + remote])
        agent.upload(archive, remote + "/setup.zip")
        try:
            agent.execute(
                "/bin/sh",
                ["-c", "cd " + remote + " && python3 -m zipfile -e setup.zip . && /bin/sh linux_setup.sh"],
            )
        except RuntimeError as exc:
            try:
                detail = agent.read_small("/var/lib/supervisor-native/setup-result")
            except RuntimeError:
                detail = "Guest setup result unavailable"
            try:
                diagnostic = agent.read_small("/var/lib/supervisor-native/companion.log", count=16384)
                (stage / "companion.log").write_text(diagnostic, encoding="utf-8")
            except (OSError, ValueError, RuntimeError):
                pass
            raise RuntimeError(str(exc) + "; " + detail + "; inspect linux_setup.sh") from exc


def _close_resources(agent, proc, state, archive, stage):
    if agent:
        agent.close()
    if proc and proc.poll() is None:
        try:
            qemu.stop(state)
            proc.wait(timeout=30)
        except (OSError, RuntimeError, subprocess.SubprocessError):
            # Retain ownership state and disk until the operator reconciles it.
            pass
    archive.unlink(missing_ok=True)
    if proc and proc.poll() is not None:
        (stage / "guest.qcow2").unlink(missing_ok=True)


def prepare_desktop(root, args, platform):
    """Return a sealed template and enrollment. Never write to the supplied base."""
    from .enrollment import private_directory, save
    from .contracts import digest
    runtime_arg = args.guest_python_zip if platform == "windows" else args.guest_linux_tools
    runtime_sha = args.guest_python_sha256 if platform == "windows" else args.guest_linux_tools_sha256
    if not all((args.vm_disk, args.vm_sha256, runtime_arg, runtime_sha)):
        raise ValueError("Supply --vm-disk, --vm-sha256 and the pinned guest runtime/tools archive; "
                         "the authorized base must run QEMU Guest Agent")
    base = args.vm_disk.resolve(strict=True)
    runtime = runtime_arg.resolve(strict=True)
    if sha(base) != args.vm_sha256 or sha(runtime) != runtime_sha:
        raise ValueError("Authorized base or Python archive checksum differs")
    spec = qemu.toolchain(args.qemu_root)
    system, image = qemu.tools(spec)
    folder = root / "desktop" / platform
    folder.mkdir(parents=True, exist_ok=True)
    receipt = folder / "template.json"
    old = json.loads(receipt.read_text()) if receipt.exists() else None
    known = {entry["path"]: entry for entry in old.get("backing_chain", [])} if old else {}
    chain = json.loads(run([image, "info", "--backing-chain", "--output=json", base], timeout=60))
    if not isinstance(chain, list) or not chain:
        raise ValueError("Cannot establish the authorized base backing chain")
    identity = []
    for entry in chain:
        path = Path(entry["filename"]).resolve(strict=True)
        stat = path.stat()
        previous = known.get(str(path), {})
        unchanged = (stat.st_size, stat.st_mtime_ns, stat.st_ino) == (
            previous.get("size"), previous.get("mtime_ns"), previous.get("file_id"))
        entry_digest = args.vm_sha256 if path == base else previous["sha256"] if unchanged else sha(path)
        identity.append({"path": str(path), "sha256": entry_digest,
                         "format": entry["format"], "size": stat.st_size, "mtime_ns": stat.st_mtime_ns,
                         "file_id": stat.st_ino})
    if any(e["format"] != "qcow2" for e in identity):
        raise ValueError("The authorized base and its backing files must be qcow2")
    script = HERE / ("windows_setup.ps1" if platform == "windows" else "linux_setup.sh")
    recipe = digest([identity, runtime_sha, spec, sha(script),
                     sha(ROOT / "tools/native_companion.py"), sha(ROOT / "tools/native_node.py"),
                     sha(HERE / "uia.ps1"), sha(HERE / "manifest.json"),
                     {p.name: sha(p) for p in HERE.glob("*.py")}])
    if old:
        disk = Path(old["disk"])
        if old["recipe"] == recipe and disk.is_file() and sha(disk) == old["sha256"]:
            return old
    stage = folder / ("prepare-" + uuid.uuid4().hex)
    private_directory(stage)
    enrollment = root / "enrollment" / platform
    # Reuse the existing enrollment command and its protected certificate creation.
    run([sys.executable, "-B", ROOT / "tools/native_companion.py", "bundle", "--root", root,
         "--platform", platform, "--host", "127.0.0.1", "--name", "localhost", "--bind", "0.0.0.0",
         "--authorize", "--accept-licenses"], timeout=120)
    bundle = enrollment / "bundle"
    archive = stage / "setup.zip"
    _unpack_desktop(archive, bundle, platform, script, runtime)
    port = qemu.port()
    state = {"name": "sqa-prepare-" + uuid.uuid4().hex, "endpoint": {}}
    vm = {"disk": str(base), "qemu": spec, "guest": {}}
    deadline = time.monotonic() + args.provision_timeout
    proc = None
    agent = None
    try:
        proc = qemu.launch(stage, state, vm, 4096, stage / "vm.json", platform, bootstrap_port=port)
        agent = wait_for_agent(proc, state, port, deadline, stage / "qemu.log")
        _configure_windows(platform, agent, archive, stage)
        # guest-shutdown has no success response in the QGA protocol.
        agent.stream.write(b'{"execute":"guest-shutdown","arguments":{"mode":"powerdown"}}\n')
        proc.wait(timeout=max(1, deadline - time.monotonic()))
        disk = folder / ("template-" + uuid.uuid4().hex + ".qcow2")
        (stage / "guest.qcow2").replace(disk)
        result = {"disk": str(disk), "sha256": sha(disk), "recipe": recipe, "backing_chain": identity,
                  "qemu": spec}
        if old:
            # Keep the old immutable image and its receipt for existing leases.
            save(folder / (Path(old["disk"]).stem + ".json"), old)
        save(receipt, result)
        return result
    finally:
        _close_resources(agent, proc, state, archive, stage)
