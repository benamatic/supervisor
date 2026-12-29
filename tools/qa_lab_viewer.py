"""Loopback-only, read-only QEMU viewer with task submission and stop."""
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from threading import Lock, Thread
import json
import secrets
import time
import uuid

from supervisor.desktop_readings import capture

PAGE = r"""<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width, initial-scale=1"><title>QA Testing Lab</title>
<style>
body{background:#111820;color:#edf4fa;font:15px system-ui;margin:2vw}
main{display:grid;grid-template-columns:minmax(0,1fr) minmax(280px,26vw);gap:22px}
h1{font-size:24px}header{display:flex;align-items:center;justify-content:space-between}
section,aside{background:#192530;border-radius:10px;padding:18px}
img{width:100%;max-height:77vh;object-fit:contain}textarea,select,button{font:inherit;border:0;border-radius:6px;padding:10px}
textarea,select{width:100%;box-sizing:border-box;margin:8px 0 16px}button{cursor:pointer;background:#62dbc5}button+button{margin-left:10px;background:#ffd4cb}
button:disabled{opacity:.45}#log{overflow:auto;max-height:40vh;white-space:pre-wrap}#status{color:#7bead7}small{color:#a6bed3}
@media(max-width:760px){main{display:block}}
</style><header><h1>QA Testing Lab</h1><span id=status>Disconnected</span></header>
<main><section><small id=lease>Guest desktop · view only</small><p><img hidden id=guest alt="Live Windows guest"></p></section>
<aside><label>Exercise<select id=exercise></select></label>
<label>Task<textarea rows=5 id=task placeholder="Describe what QA should test and verify"></textarea></label>
<button id=run>Run QA</button><button id=stop disabled>Stop</button>
<h3>Observations</h3><div id=log></div></aside></main>
<script>
const $=id=>document.getElementById(id),key=location.hash.slice(1)
history.replaceState(null,'','/')
for(const [i,name] of ['Calculator','Registration','Editor','Settings','Files','Drawing','Table','Windows','Dynamic','Recovery'].entries()) $('exercise').add(new Option(name,i+1))
async function api(route,data){
 const r=await fetch('/'+route,{method:data?'POST':'GET',headers:{Authorization:'Bearer '+key},body:data?JSON.stringify(data):undefined,signal:AbortSignal.timeout(6000)})
 if(!r.ok)throw Error('Disconnected')
 return r
}
let url,active
function clearFrame(){ $('guest').hidden=true; $('guest').removeAttribute('src'); if(url)URL.revokeObjectURL(url);url=null }
async function poll(){
 try{
  const s=await (await api('status')).json()
  $('log').textContent=s.log.join('\n\n')
  $('status').textContent=s.status
  $('run').disabled=s.busy;$('stop').disabled=!s.busy
  if(active!==s.lease){clearFrame();active=s.lease}
  $('lease').textContent=active?'Windows · '+active+' · view only':'Guest disconnected'
  if(active){
   const r=await api('frame/'+active)
   const blob=await r.blob()
   if(url)URL.revokeObjectURL(url)
   $('guest').src=url=URL.createObjectURL(blob);$('guest').hidden=false
  }else clearFrame()
 }catch(e){clearFrame();$('run').disabled=true;$('status').textContent='Disconnected';$('lease').textContent='Guest disconnected'}
 setTimeout(poll,700)
}
$('run').onclick=async()=>{if(!$('task').value.trim())return;$('run').disabled=true;await api('run',{task:$('task').value,exercise:Number($('exercise').value)})}
$('stop').onclick=()=>api('stop',{})
poll()
</script></html>"""


class Viewer:
    def __init__(self):
        self.lock=Lock()
        self.tools=None
        self.busy=False
        self.status="Ready"
        self.log=[]
        self.home=None

    def bind(self,tools):
        with self.lock:
            self.tools=tools
            self.status="Live" if tools else "Disconnecting"

    def note(self,row):
        with self.lock:
            self.log.insert(0,row["observation"]+"\n"+(row["command"]+" "+row.get("response","") if row["command"] else row["verdict"]))

    def state(self):
        with self.lock:
            return dict(lease=self.tools.owner["id"] if self.tools else None,
                        status=self.status,log=self.log[:],busy=self.busy)

    def frame(self,lease):
        with self.lock:
            tools=self.tools
            if not tools or tools.owner["id"]!=lease or tools.interrupted():
                raise ValueError("Disconnected")
            return capture(tools)


def serve(folder,build,attempt,monitor=None):
    viewer=Viewer()
    secret=secrets.token_urlsafe(32)

    def worker(path,case,task):
        try:
            result=attempt(path,case,0,build,task,viewer)
            with viewer.lock:
                viewer.status=result.get("verdict","Stopped or failed")
                viewer.log.insert(0,"Evidence · "+result["directory"])
        finally:
            with viewer.lock:
                viewer.busy=False

    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass

        def send(self,kind,data):
            self.send_response(200)
            self.send_header("Cache-Control","no-store")
            self.send_header("Content-Security-Policy","default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src blob:; connect-src 'self'; frame-ancestors 'none'")
            self.send_header("Content-Type",kind)
            self.send_header("Content-Length",str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def authorized(self):
            return (self.headers.get("Host")==address and
                    secrets.compare_digest(self.headers.get("Authorization",""),"Bearer "+secret))

        def do_GET(self):
            if self.path=="/":
                return self.send("text/html; charset=utf-8",PAGE.encode())
            if not self.authorized():
                return self.send_error(403)
            if self.path=="/status":
                return self.send("application/json",json.dumps(viewer.state()).encode())
            if self.path.startswith("/frame/"):
                try:
                    return self.send("image/png",viewer.frame(self.path[7:]))
                except (TimeoutError,RuntimeError,ValueError,OSError):
                    return self.send_error(410)
            self.send_error(404)

        def do_POST(self):
            if monitor or not self.authorized() or self.headers.get("Origin")!="http://"+address:
                return self.send_error(403)
            with viewer.lock:
                if self.path=="/stop" and viewer.busy:
                    viewer.home.mkdir(exist_ok=True)
                    (viewer.home/"STOP").touch()
                    viewer.status="Stopping"
                elif self.path=="/run" and not viewer.busy:
                    try:
                        size=int(self.headers["Content-Length"])
                        if not 0<size<=8192:
                            raise ValueError()
                        data=json.loads(self.rfile.read(size))
                        task=data["task"].strip()
                        case=data["exercise"]
                        if not task or type(case)!=int or case not in range(1,11):
                            raise ValueError()
                    except (KeyError,ValueError,TypeError,AttributeError):
                        return self.send_error(400)
                    path=folder/uuid.uuid4().hex[:8]
                    path.mkdir()
                    viewer.home=path/f"r1-c{case}"
                    viewer.busy=True
                    viewer.log=[task]
                    viewer.status="Starting Windows"
                    Thread(target=worker,args=(path,case,task)).start()
                else:
                    return self.send_error(409)
            self.send("application/json",b"{}")

    with ThreadingHTTPServer(("127.0.0.1",0), Handler) as server:
        address="127.0.0.1:"+str(server.server_port)
        if monitor:
            thread=Thread(target=server.serve_forever)
            thread.start()
            try:
                return monitor(viewer,"http://"+address,secret)
            finally:
                server.shutdown()
                thread.join()
        print("http://"+address+"/#"+secret,flush=True)
        try:
            server.serve_forever()
        finally:
            if viewer.busy:
                viewer.home.mkdir(exist_ok=True)
                (viewer.home/"STOP").touch()
