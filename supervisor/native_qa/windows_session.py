"""Use the existing restricted interactive task boundary for Windows desktop actions."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import uuid


def session_ready(account):
    """Check the active console user without opening a candidate desktop."""
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    wts = ctypes.WinDLL("wtsapi32", use_last_error=True)
    kernel.WTSGetActiveConsoleSessionId.restype = wintypes.DWORD
    session = kernel.WTSGetActiveConsoleSessionId()
    if session == 0xffffffff:
        return False
    buffer, length = wintypes.LPWSTR(), wintypes.DWORD()
    wts.WTSQuerySessionInformationW.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_int,
                                                ctypes.POINTER(wintypes.LPWSTR), ctypes.POINTER(wintypes.DWORD)]
    if not wts.WTSQuerySessionInformationW(None, session, 5, ctypes.byref(buffer), ctypes.byref(length)):
        return False
    try:
        if (buffer.value or "").casefold() != account.rsplit("\\", 1)[-1].casefold():
            return False
    finally:
        wts.WTSFreeMemory(buffer)
    # Console logon precedes shell initialization on fresh Windows images.
    # Wait for the restricted user's shell before scheduling interactive work.
    script = r"""
        $ErrorActionPreference='Stop'
        $shell = Get-Process explorer -IncludeUserName -ErrorAction SilentlyContinue |
            Where-Object { $_.SessionId -eq [int]$env:SQA_SESSION -and $_.UserName -ieq $env:SQA_ACCOUNT }
        if ($shell) { exit 0 }; exit 1
    """
    result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                            env=dict(os.environ, SQA_SESSION=str(session), SQA_ACCOUNT=account),
                            capture_output=True, timeout=10)
    return result.returncode == 0

from .guest_test import read_windows_job_result


def powershell(script, **values):
    env = dict(os.environ, **{"SQA_" + k.upper(): str(v) for k, v in values.items()})
    p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                         "$ErrorActionPreference='Stop'; " + script], env=env,
                        capture_output=True, text=True, timeout=30)
    if p.returncode:
        detail = "\n".join(part.strip() for part in (p.stderr, p.stdout) if part and part.strip())
        if not detail:
            detail = "PowerShell returned no diagnostic text"
        raise RuntimeError(f"Interactive task operation failed (exit {p.returncode}): " + detail[-1500:])
    return p.stdout.strip()


def stop(name):
    powershell("""
        $task=Get-ScheduledTask -TaskName $env:SQA_NAME -ErrorAction SilentlyContinue
        if ($task) {
            Stop-ScheduledTask -TaskName $env:SQA_NAME -ErrorAction SilentlyContinue
            Unregister-ScheduledTask -TaskName $env:SQA_NAME -Confirm:$false
        }
    """, name=name)


def install(config, artifact, app, install):
    """Run a desktop installer without granting it the node's privileges."""
    user = config["build_account"]["name"]
    for path, permission in ((artifact, "RX"), (install, "(OI)(CI)M")):
        subprocess.run(["icacls", str(path), "/grant", user + ":" + permission],
                       check=True, capture_output=True, timeout=30)
    if artifact.suffix.lower() == ".msi":
        exe = "msiexec.exe"
        args = ["/i", str(artifact), "/qn", "/norestart", "TARGETDIR=" + str(install)]
    else:
        exe = str(artifact)
        args = [v.replace("{install}", str(install)) for v in app["install_args"]]
    result = invoke(config, {"operation": "install", "exe": exe, "args": args, "cwd": str(install)})
    if result.get("exit_code") != 0:
        raise RuntimeError("Restricted installer failed (exit " + str(result.get("exit_code")) + ")")
    subprocess.run(["icacls", str(install), "/grant:r", user + ":(OI)(CI)RX", "/T"],
                   check=True, capture_output=True, timeout=30)


def invoke(config, spec, name=None, keep=False):
    account = config["build_account"]
    folder = Path(tempfile.mkdtemp(prefix="sqa-ui-", dir=config["build_root"]))
    subprocess.run(["icacls", str(folder), "/grant", account["name"] + ":(OI)(CI)M"],
                   check=True, capture_output=True, timeout=30)
    result = folder / "result.json"
    spec["result"] = str(result)
    spec["observer"] = str(Path(config["interactive_runner"]) / "uia.ps1")
    path = folder / "spec.json"
    path.write_text(json.dumps(spec), encoding="utf-8")
    name = name or "sqa-observer-" + uuid.uuid4().hex
    try:
        powershell("""
            $action=New-ScheduledTaskAction -Execute $env:SQA_PY -Argument $env:SQA_ARGS
            $principal=New-ScheduledTaskPrincipal -UserId $env:SQA_USER -LogonType Interactive -RunLevel Limited
            Register-ScheduledTask -TaskName $env:SQA_NAME -Action $action -Principal $principal | Out-Null
            Start-ScheduledTask -TaskName $env:SQA_NAME
        """, py=config["build_python"], args=subprocess.list2cmdline([
            "-I", str(Path(config["interactive_runner"]) / "session_worker.py"), str(path)]),
            user=account["name"], name=name)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                response = read_windows_job_result(account, result)
                if "error" in response:
                    raise RuntimeError("Restricted interactive worker: " + response["error"])
                return response
            except (FileNotFoundError, json.JSONDecodeError):
                time.sleep(0.3)
        raise TimeoutError("Restricted interactive task produced no result")
    finally:
        if not keep:
            stop(name)
