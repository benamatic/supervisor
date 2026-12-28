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


def parallel_http(origin, context, requests, default_auth=None):
    # Independent requests share a start barrier, with no redirects or proxies.
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler
    from urllib.error import HTTPError
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    barrier = Barrier(len(requests), timeout=5)
    def cookie_snapshot(item):
        cookies = context.cookies([origin + item["path"]])
        pairs = [(cookie["name"], cookie["value"]) for cookie in cookies]
        if len(pairs) > 64 or any(any(ch in name + value for ch in "\r\n;") for name, value in pairs):
            raise ValueError("Invalid browser cookie snapshot")
        header = "; ".join(name + "=" + value for name, value in pairs)
        if len(header) > 8192:
            raise ValueError("Browser cookie snapshot exceeds limit")
        return header
    jobs = [(item, "" if item.get("basic_auth") else cookie_snapshot(item)) for item in requests]
    def fetch(job):
        item, cookie_header = job
        opener = build_opener(ProxyHandler({}), NoRedirect())
        body = item.get("json_body")
        headers = {"Content-Type": "application/json"}
        auth = item.get("basic_auth") or default_auth
        if auth:
            encoded = base64.b64encode((auth["username"] + ":" + auth["password"]).encode()).decode()
            headers["Authorization"] = "Basic " + encoded
        if cookie_header:
            headers["Cookie"] = cookie_header
        req = Request(origin + item["path"], data=body.encode() if body is not None else None,
                      method=item.get("method", "GET"), headers=headers)
        barrier.wait()
        try:
            response = opener.open(req, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            raw = response.read(16001)
            result = {"status": response.status}
            if "expected_body" in item:
                result.update(body=raw[:16000].decode("utf-8", errors="replace"), body_complete=len(raw) <= 16000)
            return result
    with ThreadPoolExecutor(max_workers=len(requests)) as pool:
        return {"passed": True, "responses": list(pool.map(fetch, jobs))}


def serve():
    from playwright.sync_api import sync_playwright
    origin = os.environ["SQA_ORIGIN"].rstrip("/")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=os.environ.get("SQA_BROWSER_EXECUTABLE"),
                                     chromium_sandbox=os.environ.get("SQA_SANDBOX") == "1")
        def new_context(auth=None):
            options = {"service_workers": "block"}
            if auth:
                options["http_credentials"] = {**auth, "origin": origin}
            context = browser.new_context(**options)
            context.route("**/*", lambda route: route.continue_() if
                          route.request.url.startswith(origin + "/") else route.abort())
            page = context.new_page()
            page.set_default_timeout(10000)
            page.on("console", lambda message: console.append(message.text[:1000]))
            page.on("pageerror", lambda error: console.append(str(error)[:1000]))
            return context, page

        console = deque(maxlen=20)
        context, page = new_context()
        active_auth = None

        def locate(selector):
            # role:button:Cancel identifies the accessible role and name.
            if selector.startswith("role:"):
                _, role, name = selector.split(":", 2)
                return page.get_by_role(role, name=name, exact=True)
            if selector.startswith("testid:"):
                return page.get_by_test_id(selector[7:])
            return page.locator(selector)

        def perform(a):
            nonlocal context, page, active_auth
            op = a["operation"]
            if op == "authenticate":
                context.close()
                active_auth = {key: a[key] for key in ("username", "password")}
                context, page = new_context(active_auth)
                return {"passed": True}
            if op in ("http", "http_assert") and (a.get("basic_auth") or active_auth):
                result = parallel_http(origin, context, [a], active_auth)["responses"][0]
                if op == "http":
                    return {"passed": 200 <= result["status"] < 300, **result}
                return {"passed": True, **result}
            if op == "navigate":
                response = page.goto(origin + a["path"])
                return {"passed": response is not None and response.status < 400}
            def request():
                return context.request.fetch(origin + a["path"], method=a.get("method", "GET"),
                    data=a.get("json_body"), headers={"Content-Type": "application/json"},
                    max_redirects=0, timeout=10000)
            if op == "http_parallel_assert":
                return parallel_http(origin, context, a["requests"], active_auth)
            if op == "http":
                response = request()
                return {"passed": response.ok, "status": response.status,
                        "output": response.text()[:16000]}
            if op == "http_assert":
                response = request()
                result = {"passed": True, "status": response.status}
                if "expected_body" in a:
                    body = response.text()
                    result.update(body=body[:16000], body_complete=len(body) <= 16000)
                return result
            if op == "click":
                locate(a["selector"]).click()
            elif op == "type":
                locate(a["selector"]).fill(a["text"])
            elif op == "state":
                return {"passed": True, "output": locate(a["selector"]).inner_text()[:16000]}
            elif op == "screenshot":
                return {"passed": True, "png_base64": base64.b64encode(page.screenshot()).decode()}
            elif op == "logs":
                return {"passed": True, "output": "\n".join(console)[:16000]}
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
                    status = connection.getresponse().status
                    if status >= 400 and status != 401:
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
                    nonlocal context, page, active_auth
                    if self.path == "/shutdown" and os.environ.get("SQA_TOKEN"):
                        import threading
                        threading.Thread(target=server.shutdown, daemon=True).start()
                        result = {"passed": True}
                    elif self.path == "/reset":
                        context.close()
                        console.clear()
                        context, page = new_context()
                        active_auth = None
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
