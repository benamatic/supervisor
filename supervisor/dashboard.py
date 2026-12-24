"""Local HTTP dashboard and agent settings for one Supervisor profile."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import threading
from urllib.parse import urlsplit, parse_qs

import agent_settings
from dashboard_data import CYCLE, SnapshotReader


ASSETS = {"/": ("index.html", "text/html; charset=utf-8"),
          "/dashboard.css": ("dashboard.css", "text/css; charset=utf-8"),
          "/dashboard.js": ("dashboard.js", "text/javascript; charset=utf-8")}


class DashboardServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, profile, port=8765):
        self.reader = SnapshotReader(profile)
        self.settings_lock = threading.Lock()
        directory = Path(__file__).resolve().with_name("dashboard_static")
        self.assets = {route: (kind, (directory / name).read_bytes()) for route, (name, kind) in ASSETS.items()}
        super().__init__(("127.0.0.1", port), DashboardHandler)


class DashboardHandler(BaseHTTPRequestHandler):
    server_version = "SupervisorDashboard"
    sys_version = ""

    def log_message(self, *args):
        # Request data can contain attacker-controlled text; avoid logging it.
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def send_content(self, status, kind, body, *, head=False):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def json_response(self, status, value, *, head=False):
        self.send_content(status, "application/json; charset=utf-8", json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8"), head=head)

    def trusted_request(self):
        port = self.server.server_port
        hosts = {"127.0.0.1", "localhost", f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        return (self.headers.get("Host", "").lower() in hosts and
                (not origin or origin.lower() in {f"http://{host}" for host in hosts}) and
                self.headers.get("Sec-Fetch-Site") != "cross-site")

    def respond(self, head=False):
        if not self.trusted_request():
            return self.json_response(403, {"error": "Local dashboard requests only"}, head=head)
        try:
            route = urlsplit(self.path)
        except ValueError:
            return self.json_response(404, {"error": "Not found"}, head=head)
        if route.scheme or route.netloc or route.fragment or (route.query and route.path != "/api/history"):
            return self.json_response(404, {"error": "Not found"}, head=head)
        path = route.path
        if path in self.server.assets:
            kind, content = self.server.assets[path]
            return self.send_content(200, kind, content, head=head)
        if path == "/api/agent-settings":
            try:
                settings = agent_settings.load(self.server.reader.profile)
                return self.json_response(200, agent_settings.view(settings), head=head)
            except (OSError, ValueError):
                return self.json_response(500, {"error": "Unable to read agent settings"}, head=head)
        if path == "/api/history":
            try:
                query = parse_qs(route.query, strict_parsing=True)
                if set(query) - {"offset", "limit"} or any(len(v) != 1 for v in query.values()):
                    raise ValueError()
                offset = int(query.get("offset", ["0"])[0])
                limit = int(query.get("limit", ["50"])[0])
                if offset < 0 or not 1 <= limit <= 200:
                    raise ValueError()
            except ValueError:
                return self.json_response(400, {"error": "Invalid pagination"}, head=head)
            return self.json_response(200, self.server.reader.history_page(offset, limit), head=head)
        if path == "/api/snapshot":
            view = self.server.reader.snapshot()
            return self.json_response(200, {key: value for key, value in view.items() if key != "evidence"}, head=head)
        match = re.fullmatch(r"/api/evidence/([^/]+)", path)
        if match and CYCLE.fullmatch(match[1]):
            view = self.server.reader.snapshot()
            try:
                summary = self.server.reader.evidence_for(match[1])
            except (OSError, ValueError, TypeError, KeyError):
                summary = None
            if summary:
                return self.json_response(200, dict(summary, stale=view["stale"]), head=head)
        return self.json_response(404, {"error": "Not found"}, head=head)

    def do_GET(self):
        self.respond()

    def do_HEAD(self):
        self.respond(head=True)

    def reject_mutation(self):
        self.json_response(405, {"error": "Method not allowed"})

    def do_PUT(self):
        if not self.trusted_request():
            return self.json_response(403, {"error": "Local dashboard requests only"})
        if self.path != "/api/agent-settings":
            return self.reject_mutation()
        if self.headers.get_content_type() != "application/json":
            return self.json_response(415, {"error": "Expected JSON agent settings"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 16384:
                raise ValueError("Invalid settings request size")
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict) or set(body) != {"settings", "revision"}:
                raise ValueError("Invalid settings request")
            settings = agent_settings.validate(body["settings"])
        except (ValueError, TimeoutError) as exc:
            return self.json_response(400, {"error": str(exc)})
        try:
            with self.server.settings_lock:
                current = agent_settings.view(agent_settings.load(self.server.reader.profile))
                if body["revision"] != current["revision"]:
                    return self.json_response(409, {"error": "Settings changed. Reload before saving."})
                saved = agent_settings.save(self.server.reader.profile, settings)
            return self.json_response(200, agent_settings.view(saved))
        except (OSError, ValueError):
            return self.json_response(500, {"error": "Unable to save agent settings"})

    do_POST = do_PATCH = do_DELETE = do_OPTIONS = reject_mutation


def serve(profile, port=8765):
    if not Path(profile).is_file():
        raise ValueError("Dashboard requires an existing project profile")
    with DashboardServer(profile, port) as server:
        print(f"Supervisor dashboard: http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever(poll_interval=.25)
        except KeyboardInterrupt:
            pass
