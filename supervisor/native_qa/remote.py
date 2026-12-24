"""Mutually authenticated, bounded native node protocol."""
import base64
import hashlib
import http.client
import json
from pathlib import Path
import socket
import ssl

from . import contracts as c

MAX_ARTIFACT = 128 * 1024 * 1024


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
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != c.sha(artifact["sha256"]):
            raise ValueError("Native artifact changed")
        if cfg["candidate"] != json.loads(lease["candidate"]):
            raise ValueError("Native artifact candidate differs")
        result = self.request("create", {"lease": lease["id"], "project": lease["project"],
                     "candidate": cfg["candidate"], "template": c.identifier(cfg["template"]),
                     "app": c.identifier(cfg["app"]), "memory": lease["memory"], "expires": lease["expires"],
                     "artifact_sha256": artifact["sha256"], "artifact": base64.b64encode(raw).decode(),
                     **({"application": cfg["node_app"]} if "node_app" in cfg else {})}, timeout=300)
        if result.get("artifact_sha256") != artifact["sha256"] or result.get("platform") != self.platform:
            raise ValueError("Native deployment receipt differs")
        return result

    def execute(self, lease, action):
        c.action(self.platform, action)
        return self.request("action", {"lease": lease["id"], "action": action}, timeout=30)

    def execute_job(self, lease, job, bundle=None):
        from . import guest_jobs
        guest_jobs.validate(job)
        return self.request("test_job", {"lease": lease["id"], "candidate": json.loads(lease["candidate"]),
                            "job": job, "job_sha256": c.digest(job), "bundle": bundle}, timeout=400)

    def ready(self, lease):
        return self.request("ready", {"lease": lease["id"]}, timeout=30)

    def reset(self, lease):
        return self.request("reset", {"lease": lease["id"]}, timeout=120)

    def destroy(self, lease):
        self.request("destroy", {"lease": lease["id"]}, timeout=90)
