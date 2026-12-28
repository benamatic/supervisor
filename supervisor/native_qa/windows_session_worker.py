"""Run only as the restricted interactive guest user."""
import json
from pathlib import Path
import subprocess
import sys
import traceback

spec = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
result = Path(spec["result"])


def publish(value):
    temporary = result.with_suffix(".tmp")
    temporary.write_text(json.dumps(value), encoding="utf-8")
    temporary.replace(result)


try:
    if spec["operation"] == "launch":
        process = subprocess.Popen([spec["exe"]], cwd=spec["cwd"])
        publish({"pid": process.pid})
        process.wait()
    elif spec["operation"] == "install":
        process = subprocess.run([spec["exe"], *spec["args"]], cwd=spec["cwd"], timeout=25)
        publish({"exit_code": process.returncode})
    else:
        process = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", spec["observer"]],
            input=json.dumps(spec["payload"]), text=True, capture_output=True, timeout=25)
        if process.returncode:
            detail = "\n".join(part.strip() for part in (process.stderr, process.stdout) if part and part.strip())
            publish({"error": "UI observer exited " + str(process.returncode) + ": " +
                     (detail[-2000:] if detail else "no output on stdout or stderr")})
        else:
            publish(json.loads(process.stdout))
except Exception as exc:
    detail = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))[-2400:]
    publish({"error": type(exc).__name__ + ": " + (str(exc) or "no exception message") + "\n" + detail})
