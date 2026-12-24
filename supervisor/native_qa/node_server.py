"""Dedicated native node service. Requires client certificates and an explicit allowlist."""
import base64
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import shutil
import ssl
import time

from . import contracts as c
from .mobile_node import Mobile
from .remote import MAX_ARTIFACT


class Service:
    def __init__(self, config):
        self.config = config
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

    def destroy(self, lease):
        directory = self.directory(lease)
        if not directory.exists():
            return {}
        state = self.load(lease)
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

    def create(self, r):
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
        if not time.time() < expires <= time.time() + 3600:
            raise ValueError("Invalid lease expiration")
        active = []
        for other in self.root.iterdir():
            if other.is_dir():
                active.append(self.load(other.name))
        if (len(active) >= self.config["max_active"]
                or sum(s["memory"] for s in active) + memory > self.config["max_memory_mb"]):
            raise ValueError("Node budget exhausted")
        raw = base64.b64decode(r["artifact"], validate=True)
        if len(raw) > MAX_ARTIFACT or hashlib.sha256(raw).hexdigest() != c.sha(r["artifact_sha256"]):
            raise ValueError("Artifact integrity check failed")
        used = {s["slot"] for s in active}
        slot = next(i for i in range(self.config["max_active"]) if i not in used)
        directory.mkdir()
        state = {"lease": lease, "project": project, "candidate": r["candidate"], "app": r["app"],
                 "expires": expires, "memory": memory, "slot": slot}
        if self.config.get("managed_apps") and "application" in r:
            state["application"] = app
        if self.platform == "android":
            state["port"] = 5554 + 2 * slot
            if state["port"] > 5682:
                raise ValueError("Android emulator port budget exhausted")
        self.backend.save(directory, state)
        try:
            extension = ("apk" if self.platform == "android" else "zip" if self.platform == "ios"
                         else app["extension"])
            if extension not in ("apk", "zip", "exe", "msi", "AppImage"):
                raise ValueError("Unsupported candidate artifact")
            (directory / ("candidate." + extension)).write_bytes(raw)
            self.backend.create(directory, state, template, app)
        except BaseException:
            self.destroy(lease)
            raise
        return {"platform": self.platform, "artifact_sha256": r["artifact_sha256"],
                "template": c.digest(template), "app": c.digest(app)}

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
        if op == "health":
            return {"platform": self.platform}
        if op == "fixture" and self.config.get("fixture"):
            raw = Path(self.config["fixture"]).read_bytes()
            if len(raw) > MAX_ARTIFACT:
                raise ValueError("Fixture exceeds transfer limit")
            return {"artifact": base64.b64encode(raw).decode(), "sha256": hashlib.sha256(raw).hexdigest()}
        if op == "create":
            return self.create(r)
        if op == "destroy":
            return self.destroy(r["lease"])
        if op == "test_job":
            state = self.load(r["lease"])
            if state["expires"] <= time.time():
                raise ValueError("Lease expired")
            from .guest_test import run
            return run(self.config, r, self.directory(r["lease"]), state)
        if op in ("action", "ready", "reset"):
            state = self.load(r["lease"])
            if state["expires"] <= time.time():
                raise ValueError("Lease expired")
            apps = ({state["app"]: state["application"]} if "application" in state
                    else self.config["projects"][state["project"]]["apps"])
            if op == "ready":
                return self.backend.ready(self.directory(r["lease"]), state, apps)
            if op == "reset":
                if self.platform not in ("android", "ios"):
                    raise ValueError("Application data reset is unavailable")
                return self.backend.reset(self.directory(r["lease"]), state, apps)
            return self.backend.execute(self.directory(r["lease"]), state, r["action"], apps)
        raise ValueError("Unsupported node operation")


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
            try:
                peer = hashlib.sha256(self.connection.getpeercert(binary_form=True)).hexdigest()
                if peer not in allowed:
                    raise ValueError("Unauthorized client certificate")
                size = int(self.headers.get("Content-Length", "0"))
                if self.path != "/v1/lease" or not 0 < size <= MAX_ARTIFACT * 4 // 3 + 4 * 1024 * 1024:
                    raise ValueError("Invalid request size or endpoint")
                result = service.dispatch(json.loads(self.rfile.read(size)))
                body = {"ok": True, "result": result}
            except Exception as exc:
                body = {"ok": False, "error": str(exc)[:1000]}
            raw = json.dumps(body).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *_):
            pass

    class Server(HTTPServer):
        def get_request(self):
            sock, address = super().get_request()
            sock.settimeout(650)
            try:
                return tls.wrap_socket(sock, server_side=True), address
            except BaseException:
                sock.close()
                raise

    with Server((config["bind"], config["port"]), Handler) as server:
        server.timeout = 5
        while not stop_file or not Path(stop_file).exists():
            # Only the operator-owned project catalog may change while the node runs.
            config_path = config.get("catalog_path")
            if config_path:
                updated = json.loads(Path(config_path).read_text(encoding="utf-8"))
                config["projects"] = updated["projects"]
            service.recover()
            server.handle_request()
