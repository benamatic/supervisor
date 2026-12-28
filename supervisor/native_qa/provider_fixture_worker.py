"""Fixed loopback HTTP fixture executed by the guest's protected observer.

All traffic and the complete observed interval are recorded by the observer
principal. Configuration is typed data. The candidate cannot choose commands.
"""
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import sys
import time


def serve(config):
    started=time.monotonic_ns()
    deadline=time.monotonic()+config["duration"]
    events=[]
    cursor=0
    stopped=False

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(2)

        def log_message(self, *args):
            pass

        def reply(self, status, body):
            self.send_response(status)
            self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                return False
            return True

        def do_GET(self):
            handle(self, "GET")

        def do_POST(self):
            handle(self, "POST")

    def handle(request, method):
        nonlocal cursor, stopped
        if request.path=="/__supervisor_ready/"+config["nonce"] and method=="GET":
            request.reply(200,json.dumps({"nonce":config["nonce"]}).encode())
            return
        if request.path=="/__supervisor_stop/"+config["nonce"] and method=="GET":
            stopped=True
            request.reply(200,b"{}")
            return
        if len(events)>=64 or sum(len(event["payload"]) for event in events)>=32000:
            request.reply(429,b"{}")
            return
        length=int(request.headers.get("Content-Length","0"))
        if not 0<=length<=65536:
            request.reply(413,b"{}")
            return
        payload=request.rfile.read(length)
        event={"sequence":len(events),"at_ns":time.monotonic_ns(),"method":method,
               "path":request.path[:200],"payload_sha256":hashlib.sha256(payload).hexdigest(),
               "payload":payload[:4096].decode(errors="replace"),"payload_truncated":len(payload)>4096}
        routes=config["responses"]
        selected=next((item for item in routes if item["method"]==method and item["path"]==request.path
                       and item["sequence"]==cursor),None)
        if selected is None:
            selected=next((item for item in routes if item["method"]==method and item["path"]==request.path
                           and item["sequence"]==-1),None)
        if selected is None:
            event.update(status=404,delivered=request.reply(404,b"{}"),finished_ns=time.monotonic_ns())
        else:
            if selected["sequence"]>=0:
                cursor+=1
            delay=selected["delay_ms"]/1000
            if time.monotonic()+delay>deadline:
                event.update(status=None,delivered=False,finished_ns=time.monotonic_ns())
            else:
                time.sleep(delay)
                body=json.dumps(selected["body"],ensure_ascii=False).encode()
                event.update(status=selected["status"],response_sha256=hashlib.sha256(body).hexdigest(),
                             delivered=request.reply(selected["status"],body),finished_ns=time.monotonic_ns())
        events.append(event)

    with HTTPServer(("127.0.0.1",config["port"]),Handler) as server:
        server.timeout=.25
        while not stopped and time.monotonic()<deadline:
            server.handle_request()
    return {"nonce":config["nonce"],"started_ns":started,"finished_ns":time.monotonic_ns(),
            "complete":stopped,"events":events}


if __name__=="__main__":
    config=json.loads(Path(sys.argv[1]).read_text(encoding="utf8"))
    print(json.dumps(serve(config),ensure_ascii=False,separators=(",",":")),flush=True)
