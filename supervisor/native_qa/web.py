"""Docker Compose provider. Only operator-pinned images are admitted."""
import base64
import hashlib
import json
from pathlib import Path
import re
import subprocess
import time

from . import contracts as c

IMAGE = re.compile(r"[a-z0-9][a-z0-9./:_-]*@sha256:[0-9a-f]{64}\Z")


class Compose:
    execution_kind = "native"

    def __init__(self, root, docker="docker", run=subprocess.run):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        from .locations import docker as docker_cli
        self.docker, self.run = docker_cli() if docker == "docker" and run is subprocess.run else docker, run

    def command(self, args, timeout=90, payload=None):
        result = self.run([self.docker, *args], input=payload, text=True, capture_output=True,
                          timeout=timeout, check=False)
        if result.returncode:
            raise RuntimeError("Docker operation failed: " + result.stderr[-1000:])
        return result.stdout

    def location(self, lease):
        return self.root / c.identifier(lease["id"])

    def compose(self, lease, args, **kwargs):
        path = self.location(lease) / "compose.json"
        return self.command(["compose", "--project-name", "sqa" + lease["id"],
                             "--file", str(path), *args], **kwargs)

    def create(self, lease):
        cfg = json.loads(lease["config"])
        if (set(cfg) - {"persistent_data"} != {"services", "browser_image", "target", "candidate", "build", "artifact_sha256"}
                or type(cfg.get("persistent_data", False)) is not bool):
            raise ValueError("Invalid approved Compose configuration")
        if cfg["candidate"] != json.loads(lease["candidate"]):
            raise ValueError("Image attestation does not match candidate")
        services = cfg["services"]
        if not isinstance(services, dict) or not 1 <= len(services) <= 12 or "browser" in services:
            raise ValueError("Invalid service catalog")
        target = cfg["target"]
        if (not isinstance(target, dict) or set(target) != {"service", "port"}
                or target["service"] not in services or type(target["port"]) is not int
                or not 1 <= target["port"] <= 65535):
            raise ValueError("Invalid application endpoint")
        images = dict(services, browser=cfg["browser_image"])
        for name, image in images.items():
            c.identifier(name)
            local_image = isinstance(image, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", image)
            if not isinstance(image, str) or not (IMAGE.fullmatch(image) or local_image):
                raise ValueError("Images must be pinned by SHA-256 digest")
        memory = lease["memory"] // len(images)
        if memory < 128:
            raise ValueError("Insufficient memory budget for service count")
        # No user Compose files, host mounts, privileges, ports or Docker socket.
        spec = {"services": {name: {"image": image, "read_only": True, "cap_drop": ["ALL"],
                 "security_opt": ["no-new-privileges:true"], "mem_limit": str(memory) + "m",
                 "pids_limit": 256, "tmpfs": ["/tmp"], "networks": ["isolated"]}
                 for name, image in images.items()}, "networks": {"isolated": {"internal": True}}}
        if cfg.get("persistent_data"):
            # Compose prefixes this named volume with the lease's project name.
            spec["volumes"] = {"data": {}}
            spec["services"][target["service"]]["volumes"] = ["data:/data"]
        # Run the installed trusted adapter with the pinned browser toolchain.
        # The image's client still transports actions to this lease-local server.
        runner = (Path(__file__).parent / "browser_runner.py").read_bytes()
        runner_sha = hashlib.sha256(runner).hexdigest()
        loader = ("import base64,hashlib,os; "
                  "s=base64.b64decode(os.environ.pop('SQA_RUNNER_SOURCE'),validate=True); "
                  "assert hashlib.sha256(s).hexdigest()==os.environ.pop('SQA_RUNNER_SHA256'); "
                  "exec(compile(s,'/opt/sqa/trusted-runner.py','exec'))")
        spec["services"]["browser"]["entrypoint"] = ["python", "-c", loader]
        spec["services"]["browser"]["command"] = ["serve"]
        spec["services"]["browser"]["environment"] = {
            "SQA_ORIGIN": "http://" + target["service"] + ":" + str(target["port"]),
            "HOME": "/tmp", "SQA_RUNNER_SOURCE": base64.b64encode(runner).decode("ascii"),
            "SQA_RUNNER_SHA256": runner_sha}
        directory = self.location(lease)
        directory.mkdir(exist_ok=True)
        (directory / "compose.json").write_text(json.dumps(spec), encoding="utf-8")
        self.compose(lease, ["up", "--detach", "--pull", "never", "--no-build"])
        deadline = min(lease["expires"], time.time() + 45)
        while time.time() < deadline:
            try:
                self.compose(lease, ["exec", "-T", "browser", "python", "/opt/sqa/runner.py", "ping"], timeout=5)
                return {"platform": "web", "artifact_sha256": cfg["artifact_sha256"],
                        "images": images, "runner_sha256": runner_sha}
            except (RuntimeError, subprocess.TimeoutExpired):
                time.sleep(0.5)
        raise RuntimeError("Browser runner did not become healthy")

    def execute(self, lease, action):
        cfg = json.loads(lease["config"])
        op = action["operation"]
        remaining = max(1, min(30, int(lease["expires"] - time.time())))
        if op == "reset":
            if not cfg.get("persistent_data"):
                raise ValueError("Reset requires lease-owned persistent data")
            return self.reset(lease)
        if op in ("health", "restart"):
            service = action["service"]
            if service not in cfg["services"]:
                raise ValueError("Unknown service")
            if op == "restart":
                self.compose(lease, ["restart", service], timeout=remaining)
                return {"passed": True}
            states = self.compose(lease, ["ps", "--status", "running", "--services"], timeout=remaining)
            return {"passed": service in states.splitlines()}
        if op == "logs":
            # Logs are data from untrusted services and are bounded before returning.
            output = self.compose(lease, ["logs", "--no-color", "--tail", "100"], timeout=remaining)
            return {"passed": True, "output": output[-16000:]}
        raw = self.compose(lease, ["exec", "-T", "browser", "python", "/opt/sqa/runner.py", "action"],
                           timeout=remaining, payload=json.dumps(action))
        result = json.loads(raw)
        if not isinstance(result, dict) or type(result.get("passed")) is not bool:
            raise ValueError("Invalid browser runner response")
        return result

    def reset(self, lease):
        cfg = json.loads(lease["config"])
        if cfg.get("persistent_data"):
            # Named volumes survive restart. Reset explicitly removes this lease's volume.
            self.compose(lease, ["down", "--volumes", "--remove-orphans"], timeout=60)
            self.compose(lease, ["up", "--detach", "--pull", "never", "--no-build"], timeout=60)
            return self.ready(lease)
        # Recreate application services to clear writable layers and anonymous volumes.
        self.compose(lease, ["up", "--detach", "--pull", "never", "--no-build",
                             "--force-recreate", "--renew-anon-volumes", "--no-deps",
                             *cfg["services"]], timeout=60)
        result = self.compose(lease, ["exec", "-T", "browser", "python", "/opt/sqa/runner.py", "reset"], timeout=20)
        if json.loads(result).get("passed") is not True:
            raise RuntimeError("Browser context reset failed")
        return self.ready(lease)

    def ready(self, lease):
        deadline = min(lease["expires"], time.time() + 45)
        while time.time() < deadline:
            try:
                self.compose(lease, ["exec", "-T", "browser", "python", "/opt/sqa/runner.py", "ping"], timeout=5)
                return {"passed": True, "application_http": True}
            except (RuntimeError, subprocess.TimeoutExpired):
                time.sleep(0.5)
        raise RuntimeError("Application or browser readiness timed out")

    def capture(self, lease, action):
        raw = self.compose(lease, ["exec", "-T", "browser", "python", "/opt/sqa/runner.py", "capture"], timeout=10)
        return {"browser": json.loads(raw), "logs": self.execute(lease, {"operation": "logs"})["output"]}

    def destroy(self, lease):
        path = self.location(lease) / "compose.json"
        if path.exists():
            self.compose(lease, ["down", "--volumes", "--remove-orphans"], timeout=60)
            path.unlink()
            path.parent.rmdir()
