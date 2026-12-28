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


def qualify(count):
    import subprocess
    for var,folder in (("TCL_LIBRARY","tcl8.6"),("TK_LIBRARY","tk8.6")):
        os.environ[var]=str(root/"runtime"/"tcl"/folder)
    import individual as tests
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
        for name in first + [n for n in tests.tools if n not in first]:
            if name=="multi_monitor":
                continue
            rows = report["results"][name] = []
            for i in range(count):
                tests.run(name, i)
                r = json.loads((tests.out/name/str(i)/"result.json").read_text())
                row = {k:r[k] for k in ("attempt","result","retries","seconds","checks","error","version","endpoint","peak","frequency","elapsed","duration") if k in r}
                if "error" in row:
                    row["error"] = row["error"][-750:]
                rows.append(row)
    return report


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
