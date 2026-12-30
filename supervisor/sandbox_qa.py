"""Windows Sandbox lab transport. No project files or production acceptance writes."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time
import uuid
import xml.etree.ElementTree as ET
import zipfile

from supervisor import governance
from supervisor.native_qa import windows_source, hidden_desktop, sandbox
from supervisor.qa_qualification import TOOL_NAMES, clean_rows

INBOX = r"C:\SupervisorInput"
OUTBOX = r"C:\SupervisorOutput"
BOOT = r"""
$ErrorActionPreference='Stop'
try {
  $src='C:\SupervisorInput'
  $zip="$src\tools.zip"
  $session=Get-Content "$src\session.json" -Raw | ConvertFrom-Json
  if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $session.digest) { throw 'Toolkit hash mismatch' }
  Add-Type -AssemblyName System.IO.Compression.FileSystem
  $work=Join-Path $env:TEMP $session.id
  [IO.Compression.ZipFile]::ExtractToDirectory($zip,$work)
  $languages="$src\languages.zip"
  if ((Get-FileHash $languages -Algorithm SHA256).Hash -ne $session.languages) { throw 'Language pack hash mismatch' }
  [IO.Compression.ZipFile]::ExtractToDirectory($languages,$work)
  if ($PSScriptRoot -ne 'C:\SupervisorInput' -or $env:USERNAME -ne 'WDAGUtilityAccount') {
    throw 'Expected an isolated Sandbox session'
  }
  Add-Type @'
using System;
using System.Runtime.InteropServices;
__GUEST_AUDIO__
'@
  [GuestSound]::Silence()
  Set-Location -LiteralPath $work
  cmd.exe /d /c 'runtime\python.exe -I -S -B probe.py sandbox > C:\SupervisorOutput\stdout.txt 2> C:\SupervisorOutput\stderr.txt'
  if ($LASTEXITCODE) {throw 'Guest toolkit failed. See stderr.txt'}
} catch {
  $_.Exception.Message | Out-File C:\SupervisorOutput\failure.txt -Encoding utf8
  exit 1
}
"""


def configuration(folder):
    root = ET.Element("Configuration")
    for key in ("Networking", "ClipboardRedirection", "AudioInput", "VideoInput", "PrinterRedirection"):
        ET.SubElement(root, key).text = "Disable"
    folders = ET.SubElement(root, "MappedFolders")
    for name, destination, access in (("input", INBOX, "true"), ("output", OUTBOX, "false")):
        mapping = ET.SubElement(folders, "MappedFolder")
        ET.SubElement(mapping, "HostFolder").text = str(folder/name)
        ET.SubElement(mapping, "SandboxFolder").text = destination
        ET.SubElement(mapping, "ReadOnly").text = access
    command = ET.SubElement(root, "LogonCommand")
    ET.SubElement(command, "Command").text = (
        r"powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File C:\SupervisorInput\start.ps1")
    return ET.tostring(root, encoding="unicode")


def stage(folder):
    source = folder/"input"
    source.mkdir(parents=True, exist_ok=False)
    (folder/"output").mkdir()
    digest = windows_source.kit_digest()
    if not digest:
        raise ValueError("Set SUPERVISOR_QA_WINDOWS_KIT and SUPERVISOR_QA_WINDOWS_KIT_SHA256")
    windows_source.stage_kit(source/"tools.zip", digest, lambda: False)
    with zipfile.ZipFile(source/"tools.zip") as archive:
        if b'inbox/"dispatch"' not in archive.read("probe.py"):
            raise ValueError("Repack the kit with Sandbox support")
    languages = Path(os.environ["SUPERVISOR_QA_WINDOWS_KIT"]).with_name("languages.zip")
    expected = os.environ.get("SUPERVISOR_QA_WINDOWS_LANGUAGES_SHA256", "").lower()
    with languages.open("rb") as stream:
        data = stream.read(40*1024**2+1)
    if len(data) > 40*1024**2 or hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("Check languages.zip and SUPERVISOR_QA_WINDOWS_LANGUAGES_SHA256")
    (source/"languages.zip").write_bytes(data)
    session = {"id": str(uuid.uuid4()), "digest": digest, "languages": expected}
    governance.atomic(source/"session.json", session)
    (source/"start.ps1").write_text(BOOT.replace("__GUEST_AUDIO__", hidden_desktop.GUEST_AUDIO), encoding="ascii")
    return session


def read_result(path):
    if path.is_symlink() or path.resolve(strict=True) != path or path.stat().st_size > 4*1024**2:
        raise ValueError("Unsafe Sandbox report")
    return json.loads(path.read_bytes())


def wait_for(folder, name, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if (folder/"failure.txt").exists():
            raise ValueError("Guest setup failed. Inspect " + str(folder/"failure.txt"))
        if (folder/name).is_file():
            return
        time.sleep(.5)
    raise TimeoutError("Sandbox did not return " + name)


def send_request(path, request):
    # Mapped folders can block renames. Publish only after closing the payload.
    with path.open("xb") as stream:
        stream.write(governance.canonical(request))
    path.with_name("dispatch").touch(exist_ok=False)


def dispatch(folder, session, mode):
    output = folder/"output"
    wait_for(output, "ready", 180)
    if read_result(output/"ready.json") != session:
        raise ValueError("Unexpected guest session")
    # Allow the guest shell to finish its first-run focus transitions.
    time.sleep(7)
    request = dict(session=session, mode=mode, nonce=uuid.uuid4().hex)
    send_request(folder/"input/request.json", request)
    wait_for(output, "done", 900)
    response = read_result(output/"report.json")
    if response["request"] != request:
        raise ValueError("Stale Sandbox report")
    return response["report"]


def score(report, mode):
    results = report["results"]
    if set(results) != TOOL_NAMES or mode not in ("scout", "qualify"):
        raise ValueError("Incomplete toolkit report")
    count = 5 if mode == "qualify" else 1
    return {name: "passed" if clean_rows(rows, count) else "failed"
            for name, rows in results.items()}


def wsb(*args):
    exe = Path(os.environ["LOCALAPPDATA"])/"Microsoft/WindowsApps/wsb.exe"
    if not exe.exists():
        exe = Path(os.environ["SystemRoot"])/"System32/wsb.exe"
    if not exe.exists():
        raise ValueError("Sandbox CLI unavailable. Complete Windows feature activation and install or update Windows Sandbox.")
    subprocess.run([str(exe), *args], check=True, timeout=120, creationflags=subprocess.CREATE_NO_WINDOW)


def run(folder, mode):
    session = stage(folder)
    xml = configuration(folder)
    if mode == "prepare":
        return {"prepared":session, "live":False}
    if sandbox.sessions():
        raise ValueError("Sandbox busy. No existing session will be used.")
    try:
        sandbox.launch(session["id"],xml)
        # CLI start creates a headless guest. LogonCommand needs an interactive session.
        hidden_desktop.connect(folder, session["id"])
        report = dispatch(folder, session, mode)
        verdict = score(report, mode)
        result = dict(session=session, mode=mode, verdict=verdict, cloud_calls=0, live=True)
        governance.atomic(folder/"summary.json", result)
        return result
    finally:
        try:
            if session["id"] in sandbox.sessions():
                wsb("stop", "--id", session["id"])
        finally:
            hidden_desktop.disconnect(folder)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("prepare", "scout", "qualify"))
    args = parser.parse_args(argv)
    folder = Path(os.environ["LOCALAPPDATA"]).resolve()/"Supervisor/sandbox-lab/runs"/uuid.uuid4().hex
    print("Run directory", folder, flush=True)
    try:
        result = run(folder, args.mode)
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
    return int(any(value != "passed" for value in result.get("verdict", {}).values()))
