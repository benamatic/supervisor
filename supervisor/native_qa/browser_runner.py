"""Trusted browser container entry point. No arbitrary scripts or URLs."""
import base64
from collections import deque
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import sys
from urllib.request import Request, urlopen
from http.client import HTTPConnection
from urllib.parse import urlsplit


def serve():
    from playwright.sync_api import sync_playwright
    origin = os.environ["SQA_ORIGIN"].rstrip("/")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=os.environ.get("SQA_BROWSER_EXECUTABLE"),
                                     chromium_sandbox=os.environ.get("SQA_SANDBOX") == "1")
        def new_context():
            context = browser.new_context(service_workers="block")
            context.route("**/*", lambda route: route.continue_() if
                          route.request.url.startswith(origin + "/") else route.abort())
            page = context.new_page()
            page.set_default_timeout(10000)
            page.on("console", lambda message: console.append(message.text[:1000]))
            page.on("pageerror", lambda error: console.append(str(error)[:1000]))
            return context, page

        console = deque(maxlen=20)
        context, page = new_context()

        def locate(selector):
            # role:button:Cancel identifies the accessible role and name.
            if selector.startswith("role:"):
                _, role, name = selector.split(":", 2)
                return page.get_by_role(role, name=name, exact=True)
            if selector.startswith("testid:"):
                return page.get_by_test_id(selector[7:])
            return page.locator(selector)

        def perform(a):
            op = a["operation"]
            if op == "navigate":
                response = page.goto(origin + a["path"])
                return {"passed": response is not None and response.status < 400}
            if op == "http":
                response = context.request.get(origin + a["path"], max_redirects=0, timeout=10000)
                return {"passed": response.ok, "status": response.status,
                        "output": response.text()[:16000]}
            if op == "click":
                locate(a["selector"]).click()
            elif op == "type":
                locate(a["selector"]).fill(a["text"])
            elif op == "state":
                return {"passed": True, "output": locate(a["selector"]).inner_text()[:16000]}
            elif op == "screenshot":
                return {"passed": True, "png_base64": base64.b64encode(page.screenshot()).decode()}
            elif op == "assert":
                from playwright.sync_api import TimeoutError as BrowserTimeout
                locator = locate(a["selector"])
                handle = locator.element_handle(timeout=10000)
                try:
                    page.wait_for_function("""([el, op, expected]) => {
                        const text = el.innerText;
                        return op === 'equal' ? text === expected :
                            op === 'contains' ? text.includes(expected) : text !== expected;
                    }""", arg=[handle, a["operator"], a["expected"]], timeout=10000)
                except BrowserTimeout:
                    pass
                actual = locator.inner_text()
                expected = a["expected"]
                passed = {"equal": actual == expected, "contains": expected in actual,
                          "not_equal": actual != expected}[a["operator"]]
                return {"passed": passed, "actual": actual[:16000], "actual_complete": len(actual) <= 16000}
            else:
                raise ValueError("Unsupported browser action")
            return {"passed": True}

        class Handler(BaseHTTPRequestHandler):
            def authorized(self):
                token = os.environ.get("SQA_TOKEN")
                return not token or self.headers.get("X-SQA-Token") == token

            def do_GET(self):
                if not self.authorized():
                    self.send_error(403)
                    return
                if self.path != "/ready":
                    self.send_error(404)
                    return
                address = urlsplit(origin)
                connection = HTTPConnection(address.hostname, address.port, timeout=2)
                try:
                    connection.request("GET", "/")
                    if connection.getresponse().status >= 400:
                        self.send_error(503)
                        return
                except OSError:
                    self.send_error(503)
                    return
                finally:
                    connection.close()
                self.send_response(200)
                self.end_headers()

            def do_POST(self):
                try:
                    if not self.authorized():
                        self.send_error(403)
                        return
                    length = int(self.headers.get("Content-Length", 0))
                    nonlocal context, page
                    if self.path == "/shutdown" and os.environ.get("SQA_TOKEN"):
                        import threading
                        threading.Thread(target=server.shutdown, daemon=True).start()
                        result = {"passed": True}
                    elif self.path == "/reset":
                        context.close()
                        console.clear()
                        context, page = new_context()
                        result = {"passed": True}
                    elif self.path == "/capture":
                        result = {"url": page.url[:1000], "console": list(console),
                                  "text": page.locator("body").inner_text(timeout=1500)[:8000]}
                    elif self.path != "/action" or not 0 < length <= 16384:
                        raise ValueError("Invalid request")
                    else:
                        result = perform(json.loads(self.rfile.read(length)))
                except Exception as exc:
                    result = {"passed": False, "error": str(exc)[:1000]}
                body = json.dumps(result).encode()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        server = HTTPServer(("127.0.0.1", runner_port()), Handler)
        ready = os.environ.get("SQA_READY_FILE")
        if ready:
            from pathlib import Path
            path = Path(ready)
            temporary = path.with_suffix(".tmp")
            import time
            temporary.write_text(json.dumps({"port": server.server_port,
                "deployment_seconds": round(time.monotonic() - float(os.environ["SQA_DEPLOY_STARTED"]), 3)}), encoding="utf-8")
            temporary.replace(path)
        try:
            server.serve_forever()
        finally:
            server.server_close()
            context.close()
            browser.close()


def runner_port():
    return int(os.environ.get("SQA_RUNNER_PORT", "8766"))


if __name__ == "__main__":
    if sys.argv[1] == "serve":
        serve()
    elif sys.argv[1] == "ping":
        with urlopen("http://127.0.0.1:" + str(runner_port()) + "/ready", timeout=4):
            pass
    elif sys.argv[1] in ("action", "reset", "capture"):
        request = Request("http://127.0.0.1:" + str(runner_port()) + "/" + sys.argv[1],
                          data=b"{}" if sys.argv[1] != "action" else sys.stdin.buffer.read(16385),
                          headers={"Content-Type": "application/json"})
        with urlopen(request, timeout=25) as response:
            sys.stdout.buffer.write(response.read(8 * 1024 * 1024))
