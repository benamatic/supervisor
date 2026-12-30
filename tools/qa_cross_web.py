"""Private browser driver. Only the Docker variant serves HTTP or uses disk state."""
import base64
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import sys
import threading
from playwright.sync_api import sync_playwright

events = []


def calculate(expr):
    import re
    m = re.fullmatch(r"(\d+)([+-])(\d+)", expr)
    if not m:
        return "Error"
    return str(int(m[1]) + int(m[3]) * (1 if m[2] == "+" else -1))


class Service(BaseHTTPRequestHandler):
    def reply(self, data, kind="application/json"):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/":
            return self.reply(html, "text/html")
        if self.path != "/record":
            return self.send_error(404)
        data = store.read_bytes() if store.exists() else b"null"
        events.append(["get", json.loads(data)])
        self.reply(data)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/record":
            store.write_text(json.dumps(body))
            events.append(["post", body])
            self.reply(b"true")
        elif self.path == "/calculate":
            result = calculate(body)
            events.append(["compute", body, result])
            self.reply(json.dumps(result).encode())
        else:
            self.send_error(404)

    def log_message(self, *args):
        pass


def controls(page):
    # Public, on-screen UI only. Never expose fixture state or the service trace.
    return page.locator("button,output,input:not([type=password]),[role=status]").evaluate_all("""nodes =>
        nodes.filter(el => {
          const r=el.getBoundingClientRect(), s=getComputedStyle(el)
          return r.width && r.height && s.visibility==='visible' && +s.opacity>0 &&
                 el.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))
        }).slice(0,50).map(el=>{
          const r=el.getBoundingClientRect()
          return {role:el.type || el.tagName, center:[Math.floor(r.x+r.width/2),Math.floor(r.y+r.height/2)],
            text:(el.type==='checkbox' ? String(el.checked) : el.innerText || el.value || '').slice(0,120),
            enabled:!el.disabled}
        })""")

def perform(page, action):
    op = action[0]
    if op in ("click", "type"):
        page.mouse.click(*action[1:3])
        if op == "type":
            page.keyboard.press("Control+a")
            page.keyboard.type(action[3], delay=40)
    elif op == "keys":
        page.keyboard.type(action[1], delay=80)
    elif op != "observe":
        raise ValueError("Unknown action")


def run():
    global html, store
    cfg = json.loads(sys.stdin.readline())
    html = cfg["html"].encode()
    service = cfg["docker"]
    origin = "http://127.0.0.1"
    if service:
        store = Path("/tmp") / cfg["lease"]
        server = HTTPServer(("127.0.0.1", 0), Service)
        origin += ":" + str(server.server_port)
        threading.Thread(target=server.serve_forever, daemon=True).start()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=cfg.get("browser"), headless=True,
                                     chromium_sandbox=not service, args=["--disable-gpu-rasterization"])
        context = browser.new_context(viewport={"width": 900, "height": 650}, service_workers="block")
        if service:
            context.route("**/*", lambda r: r.continue_() if r.request.url.startswith(origin + "/") else r.abort())
        else:
            context.set_offline(True)
            context.route("**/*", lambda r: r.fulfill(body=html, content_type="text/html")
                          if r.request.url == origin + "/" else r.abort())
        page = context.new_page()
        page.on("pageerror", lambda exc: print(exc, file=sys.stderr, flush=True))
        page.goto(origin + "/")
        for line in sys.stdin:
            action = json.loads(line)
            if action == ["stop"]:
                break
            if page.url != origin + "/":
                raise ValueError("Left fixture")
            perform(page, action)
            page.wait_for_timeout(250)
            page.wait_for_function("!window.busy")
            data = page.screenshot(caret="hide")
            print(json.dumps(dict(frame=base64.b64encode(data).decode(), events=page.evaluate("window.audit"),
                                  controls=controls(page),service=events, lease=cfg["lease"])), flush=True)
        browser.close()


if __name__ == "__main__":
    run()
