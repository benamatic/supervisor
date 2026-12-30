"""Private Windows Sandbox. Read-only payload and a separate untrusted return channel."""
import json
import os
from pathlib import Path
import shutil
import tempfile
import subprocess
import time
import uuid
from xml.etree import ElementTree as ET

from . import contracts, windows_source, hidden_desktop
from .locking import try_lock
from .build import sha
from .vm import VM

# A tiny guest input adapter. No command interpreter, files or guest verdicts.
INPUT = r"""
using System;
using System.Threading;
using System.Runtime.InteropServices;
using System.Windows.Forms;
using System.Diagnostics;
using System.IO;
class Guest {
 [DllImport("user32.dll")] static extern void mouse_event(int flags,int x,int y,int wheel,int info);
 [DllImport("user32.dll")] static extern void keybd_event(byte key,byte scan,int flags,int info);
 [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
 [DllImport("user32.dll")] static extern bool SetCursorPos(int x,int y);
 static void Send(string operation){
  var args=operation.Split(',');
  if(args[0]=="m"){
   var size=Screen.PrimaryScreen.Bounds;
   if(!SetCursorPos(int.Parse(args[1])*(size.Width-1)/32767,int.Parse(args[2])*(size.Height-1)/32767)) throw new Exception();
  } else if(args[0]=="b")mouse_event(int.Parse(args[1]),0,0,int.Parse(args[2]),0);
  else if(args[0]=="k"){
   for(int i=1;i<args.Length;i++)keybd_event(byte.Parse(args[i]),0,0,0);
   for(int i=args.Length-1;i>0;i--)keybd_event(byte.Parse(args[i]),0,2,0);
  }
  Thread.Sleep(45);
 }
 static int Main(string[] args){
  SetProcessDPIAware();
  if(args[0]=="mail"){
   if(args.Length!=2)return 2;
   var line=System.Text.Encoding.ASCII.GetString(Convert.FromBase64String(args[1]));
   if(line.Length>512 || line.IndexOfAny(new[]{'\r','\n'})>=0)return 3;
   using(var f=new FileStream(@"C:\Candidate\commands",FileMode.Append,FileAccess.Write,FileShare.ReadWrite)){
    byte[] data=System.Text.Encoding.ASCII.GetBytes(line+"\n");
    f.Write(data,0,data.Length);
   }
   return 0;
  }
  if(args[0]=="observer"){Preview.Start();return 0;}
  if(args[0]=="bootstrap"){
   Process.Start(@"C:\Payload\Control.exe","observer");
   if(args.Length==1)return 0;
   args=new[]{"probe"};
  }
  if(args[0]=="probe"){
   using(var form=new Form()){
    form.Text="Supervisor";form.Width=600;form.Height=220;
    form.StartPosition=FormStartPosition.CenterScreen;
    var button=new Button(){Text="Verify Desktop",Dock=DockStyle.Fill,Font=new System.Drawing.Font("Arial",28)};
    button.Click+=delegate{button.Text="Desktop Ready";};
    form.Controls.Add(button); Application.Run(form);
   }
  } else if(args[0]=="launch"){
   string dir=@"C:\Candidate";
   Directory.CreateDirectory(dir);
   Directory.SetCurrentDirectory(dir);
   string app=Path.Combine(dir,"SupervisorSource.exe");
   if(File.Exists(@"C:\Payload\app.msi")){
    using(var installer=Process.Start("msiexec.exe",@"/i C:\Payload\app.msi /qn /norestart INSTALLDIR=C:\Candidate")){
     installer.WaitForExit(); if(installer.ExitCode!=0)return 4;
    }
    string name=File.ReadAllText(@"C:\Payload\entry.txt");
    var files=Directory.GetFiles(dir,name,SearchOption.AllDirectories);
    if(files.Length!=1)return 5;
    app=files[0];
   }else{
    using(var stage=Process.Start(@"C:\Payload\source.exe",@"--stage C:\Candidate")){
     stage.WaitForExit();if(stage.ExitCode!=0)return 6;
    }
   }
   Directory.SetCurrentDirectory(Path.GetDirectoryName(app));
   Environment.SetEnvironmentVariable("SUPERVISOR_SANDBOX_CHANNEL","1");
   using(var process=Process.Start(app)){
    Thread.Sleep(1800); if(process.HasExited)return 7;
   }
  }else foreach(string arg in args)Send(arg);
  return 0;
 }
}
"""
KEYS = dict(ctrl=17, shift=16, spc=32, minus=189, equal=187, dot=190, comma=188,
            slash=191, semicolon=186, apostrophe=222, bracket_left=219, bracket_right=221,
            backslash=220, grave=192, tab=9, ret=13, esc=27, backspace=8, up=38, down=40,
            left=37, right=39, home=36, end=35)


def cli():
    for parent in ("LOCALAPPDATA", "SystemRoot"):
        path = Path(os.environ[parent])/("Microsoft/WindowsApps" if parent=="LOCALAPPDATA" else "System32")/"wsb.exe"
        if path.is_file():
            return path
    raise ValueError("Open Windows Sandbox once to finish installing the Microsoft client, then retry.")


def command(*args, timeout=90):
    if args[0] in ("start","stop"):
        subprocess.run([cli(), *args], stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                       creationflags=subprocess.CREATE_NO_WINDOW,check=True,timeout=timeout)
        return {}
    proc = subprocess.run([cli(), *args, "--raw"], capture_output=True, timeout=timeout,
                          creationflags=subprocess.CREATE_NO_WINDOW)
    if proc.returncode:
        raise ValueError((proc.stdout+proc.stderr).decode(errors="replace")[-450:] or "Windows Sandbox command failed")
    return json.loads(proc.stdout) if proc.stdout.strip() else {}


def guest(identity, *operations):
    result = command("exec", "--id", identity, "-r", "ExistingLogin", "-c",
                     r"C:\Payload\Control.exe " + " ".join(operations))
    if result.get("ExitCode") != 0:
        raise ValueError("Sandbox application or input failed: " + str(result.get("ExitCode")))


def compile_control(payload):
    src = payload/"Control.cs"
    src.write_text(INPUT+hidden_desktop.GUEST_AUDIO+hidden_desktop.OBSERVER, encoding="ascii")
    subprocess.run([windows_source.compiler(), "/nologo", "/target:winexe", "/out:Control.exe",
                    "/reference:System.Windows.Forms.dll", "/reference:System.Drawing.dll", src.name],
                   cwd=payload, timeout=30, check=True, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    src.unlink()


def configuration(payload, probe, feed=None):
    root = ET.Element("Configuration")
    for key in ("Networking", "ClipboardRedirection", "AudioInput", "VideoInput", "PrinterRedirection"):
        ET.SubElement(root, key).text = "Disable"
    ET.SubElement(root, "MemoryInMB").text = "2048"
    folder = ET.SubElement(ET.SubElement(root, "MappedFolders"), "MappedFolder")
    ET.SubElement(folder, "HostFolder").text = str(payload.resolve())
    ET.SubElement(folder, "SandboxFolder").text = r"C:\Payload"
    ET.SubElement(folder, "ReadOnly").text = "true"
    if feed is not None:
        out=ET.SubElement(root.find("MappedFolders"),"MappedFolder")
        ET.SubElement(out,"HostFolder").text=str(feed.resolve())
        ET.SubElement(out,"SandboxFolder").text=r"C:\Feed"
        ET.SubElement(out,"ReadOnly").text="false"
        ET.SubElement(ET.SubElement(root,"LogonCommand"),"Command").text = r"C:\Payload\Control.exe bootstrap"+(" probe" if probe else "")
    elif probe:
        ET.SubElement(ET.SubElement(root,"LogonCommand"),"Command").text = r"C:\Payload\Control.exe probe"
    return ET.tostring(root, encoding="unicode")


def sessions():
    return {row["Id"].lower() for row in command("list")["WindowsSandboxEnvironments"]}


def launch(identity, config):
    lock=try_lock(Path(tempfile.gettempdir())/"supervisor-sandbox-start.lock")
    if lock is None:
        raise ValueError("Another Sandbox is starting")
    with lock:
        if sessions():
            raise ValueError("Windows Sandbox is busy. Existing session left untouched.")
        command("start","--id",identity,"--config",config)
        if sessions()!={identity}:
            raise ValueError("Sandbox ownership mismatch")


def start(folder, probe=False):
    folder = Path(folder).resolve()
    identity = str(uuid.uuid4())
    payload = folder/"payload"
    compile_control(payload)
    hidden_desktop.prepare(folder)
    if sessions():
        raise ValueError("Windows Sandbox is busy. Existing session left untouched.")
    state = {"sandbox":identity, "name":"sqa-"+folder.name, "folder":str(folder)}
    (folder/"vm.json").write_text(json.dumps(state))
    try:
        launch(identity,configuration(payload,probe,folder/"feed"))
        hidden_desktop.connect(folder,identity)
        hidden_desktop.frame(folder,identity,timeout=65)
        (payload/"bootstrap").write_bytes(bytes(32))
        return state
    except BaseException:
        stop(folder)
        raise


def stop(folder):
    path = folder/"vm.json"
    if path.exists():
        identity = str(uuid.UUID(json.loads(path.read_text())["sandbox"]))
        try:
            if identity in sessions():
                command("stop","--id",identity)
            if identity in sessions():
                raise RuntimeError("Sandbox has not stopped")
        finally:
            hidden_desktop.disconnect(folder)
        path.unlink()
        (folder/"observer.key").unlink(missing_ok=True)


def capture(state, path):
    Path(path).write_bytes(hidden_desktop.frame(state["folder"],state["sandbox"]))


def event_codes(query, arguments):
    if query=="send-key":
        keys = [item["data"] for item in arguments["keys"]]
        yield "k,"+",".join(str(ord(k.upper()) if len(k)==1 and k.isalnum() else KEYS[k]) for k in keys)
        return
    if query!="input-send-event":
        raise ValueError("Unsupported Sandbox operation")
    events = iter(arguments["events"])
    for item in events:
        data = item["data"]
        if item["type"]=="abs":
            y = next(events)["data"]["value"]
            yield f"m,{int(data['value'])},{int(y)}"
        else:
            key = data["button"]
            if key.startswith("wheel"):
                if data["down"]:
                    yield "b,2048,"+("120" if key=="wheel-up" else "-120")
            else:
                yield "b,%d,0" % ({"left":(4,2),"right":(16,8)}[key][data["down"]])


def flush(state):
    pending = state.pop("sandbox_input", [])
    if pending:
        state.get("input_guard", lambda: None)()
        guest(state["sandbox"], *pending)
        hidden_desktop.after_input(state["folder"])
        time.sleep(.2)


class Sandbox(VM):
    def create(self, lease):
        cfg = json.loads(lease["config"])
        folder = self.directory(lease)
        payload = folder/"payload"
        payload.mkdir(parents=True)
        app = cfg["node_app"]
        msi = app["extension"]=="msi"
        if msi:
            name = app["executable"]
            if Path(name).name!=name or not name.lower().endswith(".exe") or any(c in name for c in "*?:"):
                raise ValueError("Invalid Sandbox package executable")
            (payload/"entry.txt").write_text(name, encoding="utf8")
        elif app["executable"]!="SupervisorSource.exe":
            raise ValueError("Unsupported Sandbox build")
        target = payload/("app.msi" if msi else "source.exe")
        shutil.copyfile(cfg["artifact"]["path"], target)
        if sha(target)!=cfg["artifact_sha256"]:
            raise ValueError("Sandbox payload changed")
        start(folder)
        return dict(platform="windows", artifact_sha256=cfg["artifact_sha256"], backend="sandbox")

    def ready(self, lease):
        return {"passed":(self.directory(lease)/"vm.json").is_file()}

    def execute(self, lease, action):
        if action!={"operation":"launch","app":"candidate"}:
            raise ValueError("Sandbox only accepts candidate launch")
        state = json.loads((self.directory(lease)/"vm.json").read_text())
        guest(state["sandbox"],"launch")
        hidden_desktop.after_input(state["folder"])
        return {"passed":True}

    def renew(self, lease, expires):
        return {"expires":expires}

    def destroy(self, lease, *, authorize=None):
        folder = self.directory(lease)
        if folder.exists():
            if authorize:
                authorize()
            stop(folder)
            shutil.rmtree(folder)
