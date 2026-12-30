"""Disposable Linux and Windows Sandbox transports for controlled lab fixtures."""
from contextlib import contextmanager
import json
from pathlib import Path
import struct
import subprocess
import time
import uuid
import xml.etree.ElementTree as ET

import qa_lab as lab
from native_qa import browser_console, hidden_desktop, host_visual, sandbox, vm, windows_source


def send(state, command, size):
    def guard():
        if time.time() >= state["deadline"]:
            raise TimeoutError("Desktop session expired")

    def dispatch(events):
        guard()
        host_visual._display(state,"input-send-event",{"events":events})

    if command[0] in ("click","type"):
        dispatch([dict(type="abs",data=dict(axis=k,value=round(32767*n/(limit-1))))
                  for k,n,limit in zip("xy",command[1:3],size)])
        time.sleep(.2)
        host_visual._dispatch_click("click",{},guard,dispatch)
    if command[0]=="type":
        host_visual._wait_for_screen(guard,None,state,["ctrl","a"])
    if command[0] in ("type","keys"):
        for keys in host_visual.key_codes(command[-1]):
            host_visual._wait_for_screen(guard,None,state,keys)
    if "sandbox" in state:
        sandbox.flush(state)
    time.sleep(.3)


def handle(state, capture):
    size = None
    def exchange(command):
        nonlocal size
        if time.time() >= state["deadline"]:
            raise TimeoutError("Desktop session expired")
        if command[0]!="observe":
            send(state,command,size)
            return
        data,events = capture()
        size = struct.unpack(">II",data[16:24])
        return data,events,[],[]
    return exchange


@contextmanager
def linux(record, stage):
    home = Path(record["directory"])
    root = Path(lab.read(lab.LOCAL/"infrastructure/selection.json")["root"])
    reg = lab.read(root/"capabilities.json")["registered"]["linux"]
    if not reg.get("verified") or reg["vm"]["backend"]!="qemu":
        raise ValueError("Enrolled Linux QEMU required")
    provider = vm.VM(home/"vm","linux","qemu")
    artifact = lab.sr.file_ref(stage/"desk.py")
    candidate = dict(source_id=artifact["sha256"],tree_id=record["candidate"],candidate_id=record["lease"])
    cfg = dict(vm=reg["vm"],candidate=candidate,artifact=artifact,template="base",app="fixture",
               node_app=dict(extension="AppImage",executable="application"))
    lease = dict(id=record["lease"],project="lab",config=json.dumps(cfg),candidate=json.dumps(candidate),
                 memory=3072,expires=int(time.time()+1000))
    try:
        node = provider.boot(lease)
        node.create(lease)
        state = lab.read(provider.directory(lease)/"vm.json")
        state["deadline"] = lease["expires"]
        if not node.execute(lease,dict(operation="launch",app="fixture"))["passed"]:
            raise ValueError("Linux fixture did not launch")
        def log():
            return node.execute(lease,dict(operation="logs"))["output"]
        deadline = time.monotonic()+35
        while "LAB " not in log():
            if time.monotonic()>=deadline:
                raise ValueError("Fixture not ready: "+log()[-500:])
            time.sleep(.5)
        time.sleep(3)
        def capture():
            path = home/"screen.ppm"
            host_visual._display(state,"screendump",{"filename":str(path)})
            data = browser_console.png(path.read_bytes())
            events = [json.loads(line[4:]) for line in log().splitlines() if line.startswith("LAB ")]
            return data,events
        yield handle(state,capture)
    finally:
        provider.destroy(lease)


@contextmanager
def windows(record, stage):
    home = Path(record["directory"])
    payload = home/"payload"
    output = home/"output"
    payload.mkdir()
    output.mkdir()
    sandbox.compile_control(payload)
    compile_cmd = [windows_source.compiler(),"/nologo","/target:winexe","/out:Desk.exe",
                   "/reference:System.Windows.Forms.dll","/reference:System.Drawing.dll",
                   "/reference:System.Web.Extensions.dll",str(stage/"Desk.cs")]
    build = subprocess.run(compile_cmd,cwd=payload,capture_output=True,text=True,timeout=30,
                           creationflags=subprocess.CREATE_NO_WINDOW)
    if build.returncode:
        raise ValueError(build.stdout[-1000:])
    settings = ET.fromstring(sandbox.configuration(payload,False))
    mapping = ET.SubElement(settings.find("MappedFolders"),"MappedFolder")
    ET.SubElement(mapping,"HostFolder").text=str(output)
    ET.SubElement(mapping,"SandboxFolder").text=r"C:\Results"
    ET.SubElement(mapping,"ReadOnly").text="false"
    ET.SubElement(ET.SubElement(settings,"LogonCommand"),"Command").text=r"C:\Payload\Desk.exe"
    identity = str(uuid.UUID(record["lease"]))
    state = dict(sandbox=identity,folder=str(home),deadline=time.time()+1000)
    if sandbox.sessions():
        raise ValueError("Windows Sandbox already in use")
    lab.save(home/"vm.json",state)
    try:
        sandbox.launch(identity,ET.tostring(settings,encoding="unicode"))
        hidden_desktop.connect(home,identity)
        deadline = time.monotonic()+65
        while not (output/"events").exists():
            if time.monotonic()>=deadline:
                raise TimeoutError("Sandbox fixture session unavailable")
            time.sleep(.5)
        time.sleep(2)
        def capture():
            until = time.monotonic()+12
            while True:
                result = sandbox.command("exec","--id",identity,"-r","ExistingLogin","-c",
                                         r"C:\Payload\Desk.exe capture",timeout=20)
                code = result.get("ExitCode")
                if code==0:
                    break
                record.setdefault("capture_errors",[]).append(dict(time=lab.g.utc(),code=code))
                if code not in (2,3,4) or time.monotonic()>=until:
                    raise ValueError(f"Sandbox capture failed (guest exit {code})")
                time.sleep(.6)
            return (output/"screen.png").read_bytes(),[json.loads(line) for line in
                    (output/"events").read_text(encoding="utf-8-sig").splitlines()]
        yield handle(state,capture)
    finally:
        sandbox.stop(home)
        if any(row["Id"].lower()==identity for row in sandbox.command("list")["WindowsSandboxEnvironments"]):
            raise ValueError("Sandbox still active")


def desktop(record, stage):
    return (linux if record["provider"]=="linux" else windows)(record,stage)
