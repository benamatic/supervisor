"""Persistent per-installation Windows desktop choice and Sandbox readiness."""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from supervisor import governance
from . import contracts

VM = {"backend":"sandbox","version":2}


def preference(root):
    path = Path(root)/"windows-provider.json"
    return json.loads(path.read_bytes())["backend"] if path.exists() else "sandbox"


def boot():
    import ctypes
    ticks = ctypes.windll.kernel32.GetTickCount64
    ticks.restype = ctypes.c_uint64
    return time.time()-ticks()/1000


def supported():
    return os.name=="nt" and sys.getwindowsversion().build>=26100 and sys.maxsize>2**32


def inventory(root):
    path = Path(root)/"sandbox-health.json"
    data = json.loads(path.read_bytes()) if path.exists() else {}
    state = "not configured"
    if supported():
        if data.get("restart") and abs(boot()-data["restart"])<5:
            state = "Requires restart"
        elif data.get("passed") and data.get("vm")==VM:
            from . import sandbox
            try:
                if sandbox.cli().exists() and data.get("build")==sys.getwindowsversion().build:
                    state = "ready"
            except ValueError:
                pass
    else:
        state = "unsupported"
    return dict(status=state,registered=state=="ready",checked=data.get("checked"),
                preferred=preference(root),reason=None)


def registration(root):
    if inventory(root)["status"]!="ready":
        return None
    return dict(vm=VM,template=contracts.digest(VM),verified=True,managed_node=True,host_observer=False)


def selected(build):
    return build.get("deployment",{}).get("config",{}).get("vm",{}).get("backend")=="sandbox"


def enable():
    # Fixed elevated operation. The process never accepts paths or options from a project.
    command = r"""
    $ErrorActionPreference='Stop'
    $process=Start-Process -FilePath "$env:SystemRoot\System32\dism.exe" -Verb RunAs -Wait -PassThru -WindowStyle Hidden -ArgumentList '/Online /Enable-Feature /FeatureName:Containers-DisposableClientVM /All /NoRestart'
    exit $process.ExitCode
    """
    code = subprocess.run([Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe",
                           "-NoProfile","-NonInteractive","-Command",command],
                          creationflags=subprocess.CREATE_NO_WINDOW, timeout=900).returncode
    if code not in (0,3010):
        raise ValueError(f"Windows could not enable Sandbox ({code}). Check edition, virtualization and administrator approval.")
    return code==3010


def smoke(notify):
    from . import sandbox, host_visual
    with tempfile.TemporaryDirectory(prefix="supervisor-sandbox-") as temp:
        folder = Path(temp)
        (folder/"payload").mkdir()
        try:
            notify("Connecting to a disposable desktop",40)
            state = sandbox.start(folder,probe=True)
            state["visual_evidence_root"]=str(folder/"screens")
            notify("Verifying desktop input",75)
            time.sleep(2)
            host_visual.execute(state,dict(operation="click",selector="Verify Desktop"))
            notify("Reading the desktop from Windows",90)
            report = host_visual.observe(state)
            if "Desktop Ready" not in report["text"]:
                raise ValueError("Could not verify the Sandbox display. Check the hidden Sandbox client.")
        finally:
            sandbox.stop(folder)


def run(root, payload, notify):
    from . import sandbox
    if "prefer" in payload:
        choice = payload["prefer"]
        if choice not in ("sandbox","qemu"):
            raise ValueError("Unknown Windows desktop")
        governance.atomic(root/"windows-provider.json",dict(backend=choice))
        return {"backend":choice}
    if not supported():
        raise ValueError("Windows Sandbox requires Windows 11 24H2 or later with virtualization and a supported edition.")
    notify("Checking Windows Sandbox",5)
    path = root/"sandbox-health.json"
    if inventory(root)["status"]=="Requires restart":
        return {"state":"Requires restart"}
    try:
        sandbox.command("list")
    except (ValueError,OSError):
        if payload.get("check"):
            raise ValueError("Windows Sandbox unavailable. Run Setup.")
        notify("Enabling Windows Sandbox",15)
        if enable():
            governance.atomic(path,dict(restart=boot()))
            notify("Requires restart",100)
            return {"state":"Requires restart"}
        sandbox.cli()
    if sandbox.sessions():
        raise ValueError("Sandbox is in use. Existing sessions and registration left untouched.")
    governance.atomic(path,dict(passed=False))
    smoke(notify)
    governance.atomic(path,dict(vm=VM,build=sys.getwindowsversion().build,checked=time.time(),passed=True))
    notify("Sandbox verified",100)
    return {"state":"installed"}
