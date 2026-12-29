"""Dedicated native node service. Requires client certificates and an explicit allowlist."""
import base64
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import json
from pathlib import Path
import shutil
import ssl
import tempfile
import time

from . import contracts as c
from .mobile_node import Mobile
from .remote import MAX_ARTIFACT


class Service:
    def __init__(self, config):
        self.config = config
        self.operation_lock = threading.RLock()
        self.state_lock = threading.RLock()
        self.brokers = {}
        self.platform = config["platform"]
        if not 1 <= config["max_active"] <= 64 or config["max_memory_mb"] < 256:
            raise ValueError("Invalid node resource budget")
        if self.platform not in ("android", "ios", "windows", "linux"):
            raise ValueError("Unsupported node platform")
        self.root = Path(config["state_dir"]).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        if self.platform in ("windows", "linux"):
            if config.get("disposable_guest") is not True:
                raise ValueError("Desktop automation requires a disposable guest")
            from .desktop_node import Desktop
            self.backend = Desktop(config, self.platform)
        else:
            self.backend = Mobile(config, self.platform)

    def directory(self, lease):
        c.identifier(lease)
        if len(lease) != 32 or any(ch not in "0123456789abcdef" for ch in lease):
            raise ValueError("Invalid lease identity")
        return self.root / lease

    def load(self, lease):
        path = self.directory(lease) / "state.json"
        return json.loads(path.read_text(encoding="utf-8"))

    def blob(self, lease, digest):
        state = self.load(lease)
        if state["expires"] <= time.time():
            raise ValueError("Lease expired")
        path = self.directory(lease) / ("blob-" + c.sha(digest))
        if path.is_symlink():
            raise ValueError("Unsafe native blob")
        return path

    def publish_blob(self, metadata, source):
        from .build import sha
        path = self.blob(metadata["lease"], metadata["sha256"])
        if sha(source) != metadata["sha256"]:
            raise ValueError("Native blob integrity failed")
        pending = path.with_suffix(".tmp")
        shutil.copyfile(source, pending)
        pending.replace(path)
        return {"sha256": metadata["sha256"]}

    def destroy(self, lease):
        with self.state_lock:
            directory = self.directory(lease)
            if not directory.exists():
                return {}
            state = self.load(lease)
            broker = self.brokers.pop(lease, None)
            if broker:
                broker.close()
            self.backend.destroy(directory, state)
            shutil.rmtree(directory)
        return {}

    def recover(self):
        errors = []
        for directory in self.root.iterdir():
            if not directory.is_dir() or directory.is_symlink():
                continue
            try:
                state = self.load(directory.name)
                if state["expires"] <= time.time():
                    self.destroy(directory.name)
            except Exception as exc:
                errors.append(str(exc)[:500])
        return errors

    def create(self, r, artifact_path=None):
        lease = r["lease"]
        directory = self.directory(lease)
        if directory.exists():
            raise ValueError("Lease already exists")
        project = c.identifier(r["project"])
        if self.config.get("managed_apps") and "application" in r:
            from .enrollment import validate_app
            app = validate_app(self.platform, r["application"])
            if r["template"] != "base":
                raise ValueError("Managed node requires the clean base template")
            template = self.config["projects"]["setup"]["templates"]["base"]
        else:
            catalog = self.config["projects"][project]
            template = catalog["templates"][c.identifier(r["template"])]
            app = catalog["apps"][c.identifier(r["app"])]
        c.candidate_identity(r["candidate"])
        expires = r["expires"]
        memory = r["memory"]
        if type(memory) is not int or not 256 <= memory <= self.config["max_memory_mb"]:
            raise ValueError("Invalid memory budget")
        recovery = r.get("recovery_lease")
        max_seconds = 3600
        if recovery is not None:
            from .lease_budget import validate_deadline
            max_seconds = validate_deadline(recovery, expires, time.time(),
                enabled=self.config.get("allow_recovery_leases") is True, platform=self.platform,
                disposable=self.config.get("disposable_guest"))
            if ("hibernate_operations" in recovery and
                    self.config.get("allow_hibernate_broker") is not True):
                raise ValueError("Native hibernation broker is not authorized")

        def check_capacity(expires, max_seconds, memory):
            if not time.time() < expires <= time.time() + max_seconds:
                raise ValueError("Invalid lease expiration")
            active = []
            for other in self.root.iterdir():
                if other.is_dir():
                    active.append(self.load(other.name))
            if (
                len(active) >= self.config["max_active"]
                or sum(s["memory"] for s in active) + memory > self.config["max_memory_mb"]
            ):
                raise ValueError("Node budget exhausted")
            return active

        active = check_capacity(expires, max_seconds, memory)
        if artifact_path is None:
            raw = base64.b64decode(r["artifact"], validate=True)
            if len(raw) > MAX_ARTIFACT or hashlib.sha256(raw).hexdigest() != c.sha(r["artifact_sha256"]):
                raise ValueError("Artifact integrity check failed")
        else:
            from .build import sha
            if artifact_path.stat().st_size > MAX_ARTIFACT or sha(artifact_path) != c.sha(r["artifact_sha256"]):
                raise ValueError("Artifact integrity check failed")

        def allocate_slot():
            used = {s["slot"] for s in active}
            slot = next(i for i in range(self.config["max_active"]) if i not in used)
            directory.mkdir()
            state = {
                "lease": lease,
                "project": project,
                "candidate": r["candidate"],
                "app": r["app"],
                "expires": expires,
                "memory": memory,
                "slot": slot,
            }
            if recovery is not None:
                state["recovery_lease"] = recovery
            if self.config.get("managed_apps") and "application" in r:
                state["application"] = app
            if self.platform == "android":
                state["port"] = 5554 + 2 * slot
                if state["port"] > 5682:
                    raise ValueError("Android emulator port budget exhausted")
            return state

        state = allocate_slot()
        self.backend.save(directory, state)
        try:
            extension = ("apk" if self.platform == "android" else "zip" if self.platform == "ios"
                         else app["extension"])
            if extension not in ("apk", "zip", "exe", "msi", "AppImage"):
                raise ValueError("Unsupported candidate artifact")
            destination = directory / ("candidate." + extension)
            if artifact_path is None:
                destination.write_bytes(raw)
            else:
                shutil.copyfile(artifact_path, destination)
            self.backend.create(directory, state, template, app)
            if recovery and "hibernate_operations" in recovery:
                from .hibernate_broker import Broker, binding
                expected = binding(lease, r["candidate"], recovery)
                def authorize():
                    current = self.load(lease)
                    if (current["candidate"] != r["candidate"] or current.get("recovery_lease") != recovery
                            or current["expires"] != expires or time.time() >= expires):
                        raise ValueError("Hibernation lease is no longer authorized")
                broker = Broker(directory, expected, recovery["hibernate_operations"], expires,
                                self.config["build_account"], authorize)
                self.brokers[lease] = broker
        except BaseException:
            self.destroy(lease)
            raise
        return {"platform": self.platform, "artifact_sha256": r["artifact_sha256"],
                "template": c.digest(template), "app": c.digest(app),
                **({"hibernate_broker": expected} if recovery and "hibernate_operations" in recovery else {}),
                **({"recovery_lease": recovery} if recovery is not None else {})}

    def dispatch(self, r):
        if r["platform"] != self.platform:
            raise ValueError("Platform mismatch")
        op = r["operation"]
        if op == "build":
            if self.platform in ("windows", "linux") and self.config.get("disposable_guest") is True:
                from .guest_build import build
                return build(self.config, r)
            from .mac_build import build
            return build(self.config, r)

        def check_recovery_policy(report):
            if self.config.get("allow_recovery_leases") is True:
                report["capabilities"].append("recovery_lease")
                if self.config.get("allow_hibernate_broker") is True:
                    report["capabilities"].append("hibernate_broker")

        def check_desktop_policy():
            if self.config.get("desktop_observer"):
                authority = self.config.get("test_session_env", {}).get("XAUTHORITY")
                if not authority or not Path(authority).is_file():
                    raise ValueError("Restricted Linux desktop session is not ready")

        if op == "health":
            report = {"platform": self.platform, "protocol": 2,
                      "capabilities": ["upload", "blob_exists", "renew", "build_download"],
                      "max_artifact": MAX_ARTIFACT}
            if self.platform in ("windows", "linux") and self.config.get("disposable_guest") is True:
                check_recovery_policy(report)
                from .guest_test import isolation_prerequisites
                if self.config.get("interactive_runner"):
                    from .windows_session import session_ready
                    if not session_ready(self.config["build_account"]["name"]):
                        raise ValueError("Restricted Windows console session is not ready")
                check_desktop_policy()
                report["roles"] = {
                    "build": {"missing": isolation_prerequisites(self.config, readiness=True),
                              "approved_contracts": self.config.get("allow_approved_build_contracts") is True,
                              "contracts": {name: c.digest(recipe) for name, recipe in self.config.get("builds", {}).items()}},
                    "guest_job": {"missing": isolation_prerequisites(self.config, interactive=True)}}
            return report
        if op == "fixture" and self.config.get("fixture"):
            raw = Path(self.config["fixture"]).read_bytes()
            if len(raw) > MAX_ARTIFACT:
                raise ValueError("Fixture exceeds transfer limit")
            return {"artifact": base64.b64encode(raw).decode(), "sha256": hashlib.sha256(raw).hexdigest()}
        if op == "create":
            return self.create(r)
        if op == "destroy":
            return self.destroy(r["lease"])

        def read_live_state(state, op):
            if state["expires"] <= time.time() or state["candidate"] != r["candidate"]:
                raise ValueError("Hibernation receipt lease differs")
            broker = self.brokers.get(r["lease"])
            if not broker:
                raise ValueError("Hibernation broker is unavailable")
            if op == "hibernate_arm":
                return broker.arm(c.identifier(r["operation_id"]))
            if op == "hibernate_commit":
                return broker.commit(c.identifier(r["operation_id"]))
            return broker.receipt(r["operation_id"])

        if op in ("hibernate_arm", "hibernate_commit", "hibernate_receipt"):
            state = self.load(r["lease"])
            return read_live_state(state, op)
        if op == "renew":
            with self.state_lock:
                return self.renew(r)

        def validate_lease(state):
            if state["expires"] <= time.time():
                raise ValueError("Lease expired")
            if "hibernate_operations" in state.get("recovery_lease", {}) and r["lease"] not in self.brokers:
                raise ValueError("Hibernation broker is unavailable")

        if op == "test_job":
            state = self.load(r["lease"])
            validate_lease(state)
            from .guest_test import run
            bundle = r.get("bundle")
            if bundle and "blob" in bundle:
                from .build import sha
                path = self.blob(r["lease"], bundle["blob"])
                if sha(path) != bundle["blob"]:
                    raise ValueError("Native blob changed")
                r["bundle"] = {"source_path": str(path), "sha256": bundle["blob"], "files": bundle["files"]}
            result = run(self.config, r, self.directory(r["lease"]), state)
            if self.load(r["lease"])["expires"] <= time.time():
                raise ValueError("Lease expired during guest job")
            return result
        if op == "blob_exists":
            from .build import sha
            path = self.blob(r["lease"], r["sha256"])
            return path.is_file() and sha(path) == r["sha256"]

        def dispatch_action(op):
            nonlocal state
            if op in ("action", "ready", "reset"):
                state = self.load(r["lease"])
                if state["expires"] <= time.time():
                    raise ValueError("Lease expired")
                apps = (
                    {state["app"]: state["application"]}
                    if "application" in state
                    else self.config["projects"][state["project"]]["apps"]
                )
                if op == "ready":
                    return self.backend.ready(self.directory(r["lease"]), state, apps)
                if op == "reset":
                    if self.platform not in ("android", "ios"):
                        raise ValueError("Application data reset is unavailable")
                    return self.backend.reset(self.directory(r["lease"]), state, apps)
                return self.backend.execute(self.directory(r["lease"]), state, r["action"], apps)
            raise ValueError("Unsupported node operation")

        return dispatch_action(op)

    def renew(self, r):
            state = self.load(r["lease"])
            if state.get("recovery_lease") is not None:
                raise ValueError("Reviewed recovery lease deadlines cannot be renewed")
            expires = r["expires"]
            if (state["candidate"] != r["candidate"] or state["expires"] <= time.time()
                    or not state["expires"] < expires <= time.time() + 3600):
                raise ValueError("Invalid native renewal")
            state["expires"] = expires
            self.backend.save(self.directory(r["lease"]), state)
            return {"expires": expires}


def serve(config, stop_file=None):
    service = Service(config)
    allowed = {c.sha(v) for v in config["client_sha256"]}
    if not allowed:
        raise ValueError("At least one authorized Supervisor certificate is required")
    tls = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH, cafile=config["ca"])
    tls.load_cert_chain(config["cert"], config["key"])
    tls.verify_mode = ssl.CERT_REQUIRED
    tls.minimum_version = ssl.TLSVersion.TLSv1_2

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            def validate_request(size):
                if not 0 < size <= MAX_ARTIFACT:
                    raise ValueError("Invalid artifact upload")
                if (
                    "source_path" in metadata
                    or "output_path" in metadata
                    or metadata.get("operation") not in ("create", "blob", "build")
                    or metadata.get("platform") != service.platform
                ):
                    raise ValueError("Invalid artifact metadata")

            try:
                peer = hashlib.sha256(self.connection.getpeercert(binary_form=True)).hexdigest()
                if peer not in allowed:
                    raise ValueError("Unauthorized client certificate")
                size = int(self.headers.get("Content-Length", "0"))
                if self.path in ("/v2/artifact", "/v2/upload"):
                    if self.path == "/v2/upload":
                        length = self.rfile.read(4)
                        if len(length) != 4:
                            raise ValueError("Incomplete upload header")
                        length = int.from_bytes(length, "big")
                        if not 0 < length <= 4 * 1024 * 1024 or size <= length + 4:
                            raise ValueError("Invalid upload header")
                        header = self.rfile.read(length)
                        size -= length + 4
                        metadata = json.loads(header)
                    else:
                        header = self.headers.get("X-Supervisor-Metadata", "")
                        if len(header) > 65536:
                            raise ValueError("Invalid artifact metadata")
                        metadata = json.loads(base64.b64decode(header, validate=True))
                    validate_request(size)
                    with tempfile.TemporaryDirectory() as temp:
                        path = Path(temp) / "artifact"
                        remaining = size
                        with path.open("wb") as output:
                            while remaining:
                                chunk = self.rfile.read(min(remaining, 1024 * 1024))
                                if not chunk:
                                    raise ValueError("Incomplete artifact upload")
                                output.write(chunk)
                                remaining -= len(chunk)
                        with service.operation_lock:
                            if metadata["operation"] == "create":
                                result = service.create(metadata, path)
                            elif metadata["operation"] == "blob":
                                result = service.publish_blob(metadata, path)
                            else:
                                output = Path(temp) / "build-output"
                                result = service.dispatch(dict(metadata, source_path=str(path), output_path=str(output)))
                                if output.stat().st_size > MAX_ARTIFACT:
                                    raise ValueError("Native build output exceeds limit")
                                header = json.dumps(result).encode()
                                self.send_response(200)
                                self.send_header("Content-Type", "application/octet-stream")
                                self.send_header("Content-Length", str(4 + len(header) + output.stat().st_size))
                                self.end_headers()
                                self.wfile.write(len(header).to_bytes(4, "big") + header)
                                with output.open("rb") as stream:
                                    shutil.copyfileobj(stream, self.wfile, 1024 * 1024)
                                return
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(json.dumps({"ok": True, "result": result}).encode())
                    return
                if self.path != "/v1/lease" or not 0 < size <= MAX_ARTIFACT * 4 // 3 + 4 * 1024 * 1024:
                    raise ValueError("Invalid request size or endpoint")
                request = json.loads(self.rfile.read(size))
                if "source_path" in request or "output_path" in request or (isinstance(request.get("bundle"), dict)
                                                and "source_path" in request["bundle"]):
                    raise ValueError("Local source paths are forbidden")
                if request.get("operation") in ("renew", "health"):
                    result = service.dispatch(request)
                else:
                    with service.operation_lock:
                        result = service.dispatch(request)
                body = {"ok": True, "result": result}
            except Exception as exc:
                body = {"ok": False, "error": str(exc)[:1000]}
            raw = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *_):
            pass

    class Server(ThreadingHTTPServer):
        daemon_threads = True
        def get_request(self):
            sock, address = super().get_request()
            try:
                return tls.wrap_socket(sock, server_side=True, do_handshake_on_connect=False), address
            except BaseException:
                sock.close()
                raise

        def finish_request(self, request, client_address):
            # Never let an abandoned boot probe block the accept loop.
            request.settimeout(12)
            try:
                request.do_handshake()
            except OSError:
                return
            request.settimeout(650)
            super().finish_request(request, client_address)

    with Server((config["bind"], config["port"]), Handler) as server:
        server.timeout = 5
        while not stop_file or not Path(stop_file).exists():
            # Only the operator-owned project catalog may change while the node runs.
            config_path = config.get("catalog_path")
            if config_path:
                updated = json.loads(Path(config_path).read_text(encoding="utf-8"))
                config["projects"] = updated["projects"]
            if service.operation_lock.acquire(blocking=False):
                try:
                    service.recover()
                finally:
                    service.operation_lock.release()
            server.handle_request()
