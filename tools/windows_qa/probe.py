"""Fixed guest diagnostics and explicit disposable lab qualification. No candidate or model-provided code."""
import contextlib
import io
import json
from pathlib import Path
import site
import sys
import tempfile

root = Path(__file__).resolve().parent
site.addsitedir(str(root / "dependencies"))
sys.path.insert(0, str(root))
import base64
import zlib
import ctypes
import os


def qualify(count, sandbox=False):
    import subprocess
    for var,folder in (("TCL_LIBRARY","tcl8.6"),("TK_LIBRARY","tk8.6")):
        os.environ[var]=str(root/"runtime"/"tcl"/folder)
    import individual as tests
    tests.sandbox = sandbox
    inventory=subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",
        "Get-Service AudioSrv,AudioEndpointBuilder | Format-Table Name,Status,StartType; Get-CimInstance Win32_PnPEntity | Where-Object {$_.PNPClass -in 'Display','Media','Monitor','AudioEndpoint' -or $_.ConfigManagerErrorCode -gt 0} | Format-Table Name,ConfigManagerErrorCode"],
        capture_output=True,text=True,creationflags=subprocess.CREATE_NO_WINDOW,timeout=35)
    report = dict(devices=(inventory.stdout+inventory.stderr)[:1800],monitors=tests.d.monitor_areas(), audio=ctypes.windll.winmm.waveOutGetNumDevs(),
                  edge=[str(p) for p in [Path(os.environ["ProgramFiles(x86)"])/"Microsoft/Edge/Application/msedge.exe"] if p.exists()],
                  results={})
    with tempfile.TemporaryDirectory(prefix="tools-", ignore_cleanup_errors=True) as scratch:
        tests.out = Path(scratch).resolve()
        tests.build = "guest"
        first = list(tests.tools)[list(tests.tools).index("move"):]
        order = first + [n for n in tests.tools if n not in first]
        if sandbox:
            report["fixture"] = "SupervisorNativeFixture"
            report["recognition"] = ["Tesseract", "PocketSphinx"]
            order.remove("private_clipboard")
            order.append("private_clipboard")
        for name in order:
            if name=="multi_monitor" and not sandbox:
                continue
            rows = report["results"][name] = []
            if name == "multi_monitor" and len(report["monitors"]) < 2:
                report["blocked"] = {name: "Two guest monitors required"}
                continue
            for i in range(count):
                if sandbox and name in ISOLATED:
                    isolated(tests.out, name, i)
                else:
                    tests.run(name, i)
                r = json.loads((tests.out/name/str(i)/"result.json").read_text())
                row = {k:r[k] for k in ("attempt","result","retries","seconds","checks","error","version","endpoint","peak","frequency","elapsed","duration") if k in r}
                if "error" in row:
                    row["error"] = row["error"][-750:]
                rows.append(row)
                if sandbox:
                    with Path(r"C:\SupervisorOutput\attempts.jsonl").open("a", encoding="utf8") as log:
                        print(json.dumps(dict(tool=name, **row)), file=log)
    return report


ISOLATED = ("private_clipboard", "ocr", "navigate", "fill", "select_option", "submit")


def isolated(folder, name, index):
    import subprocess
    import time
    started = time.monotonic()
    try:
        result = subprocess.run([sys.executable, "-I", "-S", "-B", str(root/"probe.py"), "single",
                                 str(folder), name, str(index)], capture_output=True, timeout=75)
        if not result.returncode:
            return
        error = f"Exit {result.returncode} " + result.stderr.decode(errors="replace")[-500:]
    except subprocess.TimeoutExpired:
        error = "Guest test timed out"
    target = folder/name/str(index)
    target.mkdir(parents=True, exist_ok=True)
    (target/"result.json").write_text(json.dumps(dict(attempt=index+1, result="fail", retries=0,
        seconds=time.monotonic()-started, error=error)), encoding="utf8")


if len(sys.argv) == 5 and sys.argv[1] == "single" and sys.argv[3] in ISOLATED:
    import individual
    individual.out = Path(sys.argv[2])
    individual.sandbox = True
    individual.build = "guest"
    individual.run(sys.argv[3], int(sys.argv[4]))
    sys.exit()


def sandbox_session():
    import time
    inbox = Path(r"C:\SupervisorInput")
    out = Path(r"C:\SupervisorOutput")
    identity = json.loads((inbox/"session.json").read_bytes())
    (out/"ready.json").write_text(json.dumps(identity), encoding="utf8")
    (out/"ready").touch()
    for _ in range(240):
        if (inbox/"dispatch").exists():
            break
        time.sleep(.5)
    else:
        raise TimeoutError("Supervisor did not dispatch")
    request = json.loads((inbox/"request.json").read_bytes())
    if request["session"] != identity or request["mode"] not in ("scout", "qualify"):
        raise ValueError("Invalid Supervisor request")
    with contextlib.redirect_stdout(io.StringIO()):
        report = qualify(5 if request["mode"] == "qualify" else 1, sandbox=True)
    (out/"report.json").write_text(json.dumps(dict(request=request, report=report)), encoding="utf8")
    (out/"done").write_text("ok")


if sys.argv[1:] == ["sandbox"]:
    sandbox_session()
    sys.exit()

if sys.argv[1:] in (["qualify"], ["scout"]):
    with contextlib.redirect_stdout(io.StringIO()):
        result = qualify(5 if sys.argv[1]=="qualify" else 1)
    print("Q1 "+base64.b64encode(zlib.compress(json.dumps(result).encode(),9)).decode())
    sys.exit()

with contextlib.redirect_stdout(io.StringIO()):
    import individual
    with tempfile.TemporaryDirectory(prefix="qa-checks-") as scratch:
        individual.out = Path(scratch)
        individual.build = "guest-probe"
        results = {}
        for name in ("waits", "timeout", "error_detection", "cancel", "private_clipboard", "tts", "stt"):
            individual.run(name, 0)
            result = json.loads((individual.out / name / "0/result.json").read_text())
            results[name] = result["result"]
print(json.dumps(dict(tools=sorted(individual.tools), checks=results)))
