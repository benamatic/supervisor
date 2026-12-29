"""Isolated static asset serving and bounded local Chromium interaction."""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import runpy
import secrets
import shutil
import subprocess
import sys
import threading
import time
from urllib.parse import unquote, urlsplit
from urllib.request import Request, urlopen
import zipfile

if __package__:
    from . import contracts as c
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from native_qa import contracts as c


def file_digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def runtime_identity(python, browser):
    python, browser = Path(python).absolute(), Path(browser).resolve(strict=True)
    return {"python": str(python), "browser": str(browser),
            "python_sha256": file_digest(python), "browser_sha256": file_digest(browser)}


def validate_runtime(runtime):
    if runtime_identity(runtime["python"], runtime["browser"]) != runtime:
        raise ValueError("Local browser runtime changed; rerun setup smoke")


def inspect_assets(assets):
    """Summarize literal external references without sending archive content to the reviewer."""
    import re
    pattern = re.compile(rb"""(?<![a-z0-9+._-])(?:https?|wss?|ftp):|["'(=]\s*//[A-Za-z0-9]""", re.I)
    inspected, hits = [], []
    for name, data in assets.items():
        if name.lower().endswith((".html",".htm",".js",".mjs",".css",".svg",".json",".xml",".webmanifest")):
            inspected.append(name[:160])
            if pattern.search(data):
                hits.append(name[:160])
    return dict(total_files=len(assets), scanned=len(inspected), names=inspected[:40],
                external_literal_files=len(hits), flagged=hits[:40])


def single_entry(assets):
    return {name for name in assets if name.lower().endswith((".htm", ".html"))} == {"index.html"}


def worker(artifact, directory):
    directory = Path(directory)
    started = time.monotonic()
    with zipfile.ZipFile(artifact) as archive:
        assets = {name: archive.read(name) for name in archive.namelist()}
    def asset_headers(name):
        return {"Content-Type": mimetypes.guess_type(name)[0] or "application/octet-stream",
                "Content-Security-Policy": ("default-src 'self'; script-src 'self' 'unsafe-inline'; "
                                            "style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; "
                                            "object-src 'none'; worker-src 'none'; frame-src 'none'"),
                "X-Content-Type-Options": "nosniff"}

    def offline_asset(route, *, direct=None):
        path = unquote(urlsplit(route.request.url).path)
        name = path.removeprefix(urlsplit(direct).path) if direct else path.lstrip("/") or "index.html"
        if route.request.method != "GET" or name not in assets:
            route.fulfill(status=404, body=b"")
            return
        headers = asset_headers(name)
        if direct:
            headers["Content-Security-Policy"] = (
                "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data: blob:; connect-src 'none'; worker-src 'none'; frame-src 'none'; "
                "object-src 'none'; base-uri 'none'; form-action 'none'")
        route.fulfill(status=200, headers=headers, body=assets[name])

    class Assets(BaseHTTPRequestHandler):
        def do_GET(self):
            name = unquote(urlsplit(self.path).path).lstrip("/") or "index.html"
            if name not in assets:
                self.send_error(404)
                return
            body = assets[name]
            self.send_response(200)
            for key, value in asset_headers(name).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Assets)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    os.environ.update(SQA_DEPLOY_STARTED=str(started), SQA_ORIGIN="http://127.0.0.1:" + str(server.server_port),
                      SQA_RUNNER_PORT="0", SQA_READY_FILE=str(directory / "ready.json"), SQA_SANDBOX="1")
    try:
        sys.argv = [str(Path(__file__).with_name("browser_runner.py")), "serve"]
        runpy.run_path(sys.argv[0], run_name="__main__", init_globals={
            "offline_asset": offline_asset, "standalone": single_entry(assets),
            "archive_scan": inspect_assets(assets)})
    finally:
        server.shutdown()
        server.server_close()
        (directory / "closed").write_text("closed", encoding="utf-8")


class LocalWeb:
    execution_kind = "native"

    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.processes = {}

    def directory(self, lease):
        return self.root / c.identifier(lease["id"])

    def request(self, directory, endpoint, payload):
        state = json.loads((directory / "state.json").read_text(encoding="utf-8"))
        ready = json.loads((directory / "ready.json").read_text(encoding="utf-8"))
        request = Request("http://127.0.0.1:" + str(ready["port"]) + "/" + endpoint,
                          data=json.dumps(payload).encode(),
                          headers={"Content-Type": "application/json", "X-SQA-Token": state["token"]})
        with urlopen(request, timeout=30) as response:
            return json.load(response)

    def create(self, lease):
        cfg = json.loads(lease["config"])
        if cfg["candidate"] != json.loads(lease["candidate"]):
            raise ValueError("Local web candidate differs")
        artifact = Path(cfg["artifact"]["path"]).resolve(strict=True)
        if file_digest(artifact) != c.sha(cfg["artifact_sha256"]):
            raise ValueError("Local web artifact changed")
        validate_runtime(cfg["runtime"])
        directory = self.directory(lease)
        directory.mkdir()
        token = secrets.token_hex(32)
        (directory / "state.json").write_text(json.dumps({"token": token}), encoding="utf-8")
        env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "HOME", "PATH",
                                           "USERPROFILE", "LOCALAPPDATA") if k in os.environ}
        env.update(SQA_TOKEN=token, SQA_BROWSER_EXECUTABLE=cfg["runtime"]["browser"])
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        process = subprocess.Popen([cfg["runtime"]["python"], "-I", str(Path(__file__).resolve()),
                                    str(artifact), str(directory)], env=env, cwd=directory,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, creationflags=flags)
        self.processes[lease["id"]] = process
        deadline = min(lease["expires"], time.time() + 45)
        while time.time() < deadline and process.poll() is None:
            if (directory / "ready.json").is_file():
                ready = json.loads((directory / "ready.json").read_text(encoding="utf-8"))
                return {"platform": "web", "artifact_sha256": cfg["artifact_sha256"], "provider": "static_web",
                        "deployment_seconds": ready.get("deployment_seconds")}
            time.sleep(0.05)
        raise RuntimeError("Local Chromium failed to start; verify Playwright and browser setup")

    def execute(self, lease, action):
        return self.request(self.directory(lease), "action", c.action("web", action))

    def ready(self, lease):
        directory = self.directory(lease)
        state = json.loads((directory / "state.json").read_text(encoding="utf-8"))
        ready = json.loads((directory / "ready.json").read_text(encoding="utf-8"))
        request = Request("http://127.0.0.1:" + str(ready["port"]) + "/ready",
                          headers={"X-SQA-Token": state["token"]})
        with urlopen(request, timeout=5) as response:
            return {"passed": response.status == 200, "http_status": response.status}

    def capture(self, lease, action):
        return self.request(self.directory(lease), "capture", {})

    def reset(self, lease):
        if not self.request(self.directory(lease), "reset", {}).get("passed"):
            raise RuntimeError("Local browser reset failed")

    def destroy(self, lease):
        directory = self.directory(lease)
        process = self.processes.pop(lease["id"], None)
        if not directory.exists():
            return
        if (directory / "ready.json").exists() and not (directory / "closed").exists():
            try:
                self.request(directory, "shutdown", {})
            except OSError:
                # Windows can close the socket before the shutdown reply arrives.
                # Only our child handle or the worker's closed marker proves exit.
                if process is None and not (directory / "closed").exists():
                    raise
        if process:
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
        else:
            deadline = time.monotonic() + 10
            while not (directory / "closed").exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            if not (directory / "closed").exists():
                raise RuntimeError("Local browser cleanup needs operator reconciliation")
        shutil.rmtree(directory)


if __name__ == "__main__":
    worker(sys.argv[1], sys.argv[2])
