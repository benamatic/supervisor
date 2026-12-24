"""Local Playwright smoke. Results are diagnostic and cannot authorize release."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
from urllib.request import Request, urlopen

RUNNER = Path(__file__).resolve().parents[1] / "supervisor/native_qa/browser_runner.py"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", help="Optional installed Chromium executable")
    args = parser.parse_args()

    class App(BaseHTTPRequestHandler):
        def do_GET(self):
            text = "Cancelled" if self.path == "/good" else "Completed"
            body = ('<button onclick="document.querySelector(\'#status\').textContent=\'' + text +
                    '\'">Cancel</button><div id="status">Playing</div>').encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    app = ThreadingHTTPServer(("127.0.0.1", 0), App)
    threading.Thread(target=app.serve_forever, daemon=True).start()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = dict(os.environ, SQA_ORIGIN="http://127.0.0.1:" + str(app.server_port), SQA_RUNNER_PORT=str(port))
    if args.browser:
        env["SQA_BROWSER_EXECUTABLE"] = args.browser
    started = time.monotonic()
    process = subprocess.Popen([sys.executable, "-B", str(RUNNER), "serve"], env=env)
    try:
        for _ in range(100):
            if process.poll() is not None:
                raise RuntimeError("Browser runner exited")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError("Browser readiness timed out")
        ready = time.monotonic()

        def action(value, endpoint="action"):
            req = Request(f"http://127.0.0.1:{port}/{endpoint}", data=json.dumps(value).encode(),
                          headers={"Content-Type": "application/json"})
            with urlopen(req, timeout=20) as response:
                return json.load(response)

        results = []
        for path in ("/good", "/bad"):
            assert action({}, "reset")["passed"]
            assert action({"operation": "navigate", "path": path})["passed"]
            assert action({"operation": "click", "selector": "role:button:Cancel"})["passed"]
            result = action({"operation": "assert", "selector": "#status", "operator": "equal", "expected": "Cancelled"})
            results.append(result)
        assert results[0]["passed"] and not results[1]["passed"], results
        print(json.dumps({"execution": "local Chromium, diagnostic only", "results": results,
                          "readiness_seconds": round(ready - started, 3),
                          "execution_seconds": round(time.monotonic() - ready, 3)}, indent=2))
    finally:
        cleanup = time.monotonic()
        process.terminate()
        process.wait(timeout=10)
        app.shutdown()
        app.server_close()
        print("cleanup_seconds", round(time.monotonic() - cleanup, 3))


if __name__ == "__main__":
    main()
