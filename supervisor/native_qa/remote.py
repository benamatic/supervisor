"""Mutually authenticated, bounded native node protocol."""
import base64
import hashlib
import http.client
import json
import os
from pathlib import Path
import socket
import ssl

from . import contracts as c

MAX_ARTIFACT = int(os.environ.get("SUPERVISOR_MAX_ARTIFACT_BYTES", 128 * 1024 * 1024))
if not 1 <= MAX_ARTIFACT <= 8 * 1024**3:
    raise ValueError("Invalid native artifact transfer limit")


class Connection(http.client.HTTPSConnection):
    def __init__(self, host, port, server_name, context, timeout):
        super().__init__(host, port, context=context, timeout=timeout)
        self.server_name = server_name

    def connect(self):
        sock = socket.create_connection((self.host, self.port), self.timeout)
        try:
            self.sock = self._context.wrap_socket(sock, server_hostname=self.server_name)
        except BaseException:
            sock.close()
            raise


class Node:
    execution_kind = "native"

    def __init__(self, endpoint, platform):
        self.endpoint = endpoint
        self.platform = platform
        self._capabilities = None

    def capabilities(self):
        if self._capabilities is None:
            report = self.request("health", {}, timeout=30)
            if report.get("platform") != self.platform:
                raise ValueError("Native provider platform differs")
            self._capabilities = report
        return self._capabilities

    def supports(self, name):
        report = self.capabilities()
        return report.get("protocol") == 2 and name in report.get("capabilities", [])

    def request(self, operation, payload, timeout=60):
        e = self.endpoint
        context = ssl.create_default_context(cafile=e["ca"])
        context.load_cert_chain(e["cert"], e["key"])
        conn = Connection(e["host"], int(e["port"]), e["server_name"], context, timeout)
        try:
            body = json.dumps({"operation": operation, "platform": self.platform, **payload})
            conn.request("POST", "/v1/lease", body.encode(), {"Content-Type": "application/json"})
            response = conn.getresponse()
            limit = MAX_ARTIFACT * 4 // 3 + 8192 if operation in ("build", "test_job") else 12 * 1024 * 1024
            raw = response.read(limit + 1)
            if response.status != 200 or len(raw) > limit:
                raise RuntimeError(f"Native node returned HTTP {response.status}")
            data = json.loads(raw)
            if data.get("ok") is not True:
                raise RuntimeError(str(data.get("error", "Native node failed"))[:1000])
            return data["result"]
        finally:
            conn.close()

    def create(self, lease):
        cfg = json.loads(lease["config"])
        artifact = cfg["artifact"]
        path = Path(artifact["path"]).resolve(strict=True)
        if path.stat().st_size > MAX_ARTIFACT:
            raise ValueError("Native artifact exceeds transfer limit")
        from .build import sha
        if sha(path) != c.sha(artifact["sha256"]):
            raise ValueError("Native artifact changed")
        if cfg["candidate"] != json.loads(lease["candidate"]):
            raise ValueError("Native artifact candidate differs")
        metadata = {"operation": "create", "platform": self.platform, "lease": lease["id"], "project": lease["project"],
                     "candidate": cfg["candidate"], "template": c.identifier(cfg["template"]),
                     "app": c.identifier(cfg["app"]), "memory": lease["memory"], "expires": lease["expires"],
                     "artifact_sha256": artifact["sha256"],
                     **({"application": cfg["node_app"]} if "node_app" in cfg else {})}
        if (cfg.get("recovery") or {}).get("version") == 3:
            from .lease_budget import recovery_binding
            if not self.supports("recovery_lease"):
                raise ValueError("Native node lacks reviewed recovery lease support")
            metadata["recovery_lease"] = recovery_binding(cfg["recovery"], cfg["vm"]["sha256"])
            if cfg["recovery"].get("hibernate_broker") and not self.supports("hibernate_broker"):
                raise ValueError("Native node lacks reviewed hibernation broker support")
        if self.supports("upload"):
            result = self.upload(path, metadata)
        else:
            if path.stat().st_size > min(MAX_ARTIFACT, 128 * 1024**2):
                raise ValueError("Legacy native provider transfer limit exceeded")
            metadata.pop("operation")
            metadata.pop("platform")
            result = self.request("create", dict(metadata, artifact=base64.b64encode(path.read_bytes()).decode()), timeout=650)
        if result.get("artifact_sha256") != artifact["sha256"] or result.get("platform") != self.platform:
            raise ValueError("Native deployment receipt differs")
        if "recovery_lease" in metadata and result.get("recovery_lease") != metadata["recovery_lease"]:
            raise ValueError("Native recovery lease receipt differs")
        if cfg.get("recovery", {}).get("hibernate_broker"):
            from .hibernate_broker import binding
            expected = binding(lease["id"], cfg["candidate"], metadata["recovery_lease"])
            if result.get("hibernate_broker") != expected:
                raise ValueError("Native hibernation broker binding differs")
        return result

    def hibernate_receipt(self, lease, operation_id):
        return self.request("hibernate_receipt", {"lease": lease["id"],
            "candidate": json.loads(lease["candidate"]), "operation_id": c.identifier(operation_id)})

    def arm_hibernate(self, lease, operation_id):
        self.hibernate_control(lease, operation_id, "arm", "armed")

    def commit_hibernate(self, lease, operation_id):
        self.hibernate_control(lease, operation_id, "commit", "committed")

    def hibernate_control(self, lease, operation_id, action, receipt):
        from .hibernate_broker import binding
        from .lease_budget import recovery_binding
        cfg = json.loads(lease["config"])
        expected = binding(lease["id"], cfg["candidate"], recovery_binding(cfg["recovery"], cfg["vm"]["sha256"]))
        result = self.request("hibernate_" + action, {"lease": lease["id"], "candidate": cfg["candidate"],
                                               "operation_id": c.identifier(operation_id)})
        if result != {receipt: operation_id, "binding": expected}:
            raise ValueError("Native hibernation control binding differs")

    def upload(self, path, metadata, destination=None):
        """Stream a verified artifact over the authenticated connection."""
        e = self.endpoint
        context = ssl.create_default_context(cafile=e["ca"])
        context.load_cert_chain(e["cert"], e["key"])
        conn = Connection(e["host"], int(e["port"]), e["server_name"], context, 650)
        try:
            header = json.dumps(metadata).encode()
            if len(header) > 4 * 1024 * 1024:
                raise ValueError("Native upload metadata exceeds limit")
            with path.open("rb") as stream:
                def chunks():
                    yield len(header).to_bytes(4, "big") + header
                    yield from iter(lambda: stream.read(1024 * 1024), b"")
                conn.request("POST", "/v2/upload", chunks(), {
                    "Content-Length": str(4 + len(header) + path.stat().st_size)})
            response = conn.getresponse()
            if destination is not None:
                content_type = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
                # Older nodes may return a JSON error with HTTP 200.
                if content_type == "application/json" or response.status != 200:
                    raw = response.read(8193)
                    if len(raw) > 8192:
                        raise RuntimeError("Native error response exceeds limit")
                    try:
                        data = json.loads(raw)
                    except (ValueError, UnicodeError):
                        raise RuntimeError(f"Native download HTTP {response.status}") from None
                    if data.get("ok") is True and response.status == 200:
                        return data["result"]
                    raise RuntimeError(str(data.get("error", f"Native download HTTP {response.status}"))[:1000])
                if content_type not in ("application/octet-stream", ""):
                    raise RuntimeError("Unexpected native download content type")
                prefix = response.read(4)
                if len(prefix) != 4:
                    raise RuntimeError("Native download header missing")
                if prefix.lstrip().startswith(b"{"):
                    raw = prefix + response.read(8193 - len(prefix))
                    if len(raw) > 8192:
                        raise RuntimeError("Native error response exceeds limit")
                    data = json.loads(raw)
                    if data.get("ok") is True:
                        return data["result"]
                    raise RuntimeError(str(data.get("error", "Native download failed"))[:1000])
                length = int.from_bytes(prefix, "big")
                if not 0 < length <= 1024 * 1024:
                    raise RuntimeError("Native download header invalid")
                header = response.read(length)
                if len(header) != length:
                    raise ValueError("Native download header incomplete")
                result = json.loads(header)
                digest, count = hashlib.sha256(), 0
                with Path(destination).open("xb") as output:
                    for chunk in iter(lambda: response.read(1024 * 1024), b""):
                        count += len(chunk)
                        if count > MAX_ARTIFACT:
                            raise ValueError("Native download exceeds limit")
                        digest.update(chunk)
                        output.write(chunk)
                if digest.hexdigest() != c.sha(result["sha256"]):
                    raise ValueError("Native download integrity failed")
                return result
            limit = MAX_ARTIFACT * 4 // 3 + 8192 if metadata["operation"] == "build" else 1024 * 1024
            raw = response.read(limit + 1)
            if response.status != 200 or len(raw) > limit:
                raise RuntimeError("Native upload failed")
            data = json.loads(raw)
            if data.get("ok") is not True:
                raise RuntimeError(str(data.get("error", "Native upload failed"))[:1000])
            return data["result"]
        finally:
            conn.close()

    def execute(self, lease, action):
        c.action(self.platform, action)
        return self.request("action", {"lease": lease["id"], "action": action}, timeout=90)

    def execute_job(self, lease, job, bundle=None, purpose="verification"):
        from . import guest_jobs
        guest_jobs.validate(job)
        if bundle and "source_path" in bundle and self.supports("upload") and self.supports("blob_exists"):
            path = Path(bundle["source_path"])
            reference = {"operation": "blob", "platform": self.platform,
                         "lease": lease["id"], "sha256": bundle["sha256"]}
            if not self.request("blob_exists", {"lease": lease["id"], "sha256": bundle["sha256"]}):
                self.upload(path, reference)
            bundle = {"blob": bundle["sha256"], "files": bundle["files"]}
        elif bundle and "source_path" in bundle:
            path = Path(bundle["source_path"])
            if path.stat().st_size > min(MAX_ARTIFACT, 128 * 1024**2):
                raise ValueError("Legacy native provider transfer limit exceeded")
            from .build import sha
            if sha(path) != bundle["sha256"]:
                raise ValueError("Guest source changed")
            bundle = {"source": base64.b64encode(path.read_bytes()).decode(),
                      "sha256": bundle["sha256"], "files": bundle["files"]}
        return self.request("test_job", {"lease": lease["id"], "candidate": json.loads(lease["candidate"]),
                            "job": job, "job_sha256": c.digest(job), "bundle": bundle,
                            "purpose": purpose}, timeout=job["timeout"] * 2 + 120)

    def ready(self, lease):
        return self.request("ready", {"lease": lease["id"]}, timeout=30)

    def renew(self, lease, expires):
        return self.request("renew", {"lease": lease["id"], "candidate": json.loads(lease["candidate"]),
                                      "expires": expires}, timeout=30)

    def reset(self, lease):
        return self.request("reset", {"lease": lease["id"]}, timeout=120)

    def destroy(self, lease):
        self.request("destroy", {"lease": lease["id"]}, timeout=90)
