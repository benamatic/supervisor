"""Build only inside a disposable desktop guest under a restricted account."""
import base64
from contextlib import nullcontext
import hashlib
import io
import json
import os
import socket
from pathlib import Path
import subprocess
import tempfile
import uuid
import zipfile

from . import contracts as c
from .build import relative, sha
from .remote import MAX_ARTIFACT


# Executed under the configured restricted guest account.
WINDOWS_BUILD_WORKER = r"""import json,os,pathlib,subprocess,sys,tempfile
spec=json.loads(pathlib.Path(sys.argv[1]).read_text(encoding='utf-8'))
env=spec['env']
for key in ('USERPROFILE','APPDATA','LOCALAPPDATA','USERNAME','HOMEDRIVE','HOMEPATH','COMSPEC','WINDIR','PATHEXT','DOTNET_ROOT','DOTNET_ROOT_X64'):
    if key in os.environ:
        env.setdefault(key,os.environ[key])
diagnostic={}
try:
    with tempfile.TemporaryFile(dir=spec['cwd']) as errors, tempfile.TemporaryFile(dir=spec['cwd']) as messages:
        output=open(spec['output'],'xb') if spec['output'] else messages
        try:
            result=subprocess.run(spec['argv'],cwd=spec['cwd'],env=env,stdout=output,stderr=errors,timeout=spec['timeout'])
            diagnostic['exit_code']=result.returncode
        finally:
            if spec['output']:
                output.close()
        for label, stream in (('stderr', errors), ('stdout', messages)):
            stream.seek(0,2)
            stream.seek(max(0,stream.tell()-2048))
            diagnostic[label]=stream.read(2048).decode('utf-8',errors='replace')
except subprocess.TimeoutExpired:
    diagnostic={'timeout':True}
except (OSError,subprocess.SubprocessError) as exc:
    diagnostic={'launch_error':type(exc).__name__}
with open(spec['diagnostic'],'x',encoding='utf-8') as f:
    json.dump(diagnostic,f)
sys.exit(0 if diagnostic.get('exit_code') == 0 else 190)
"""

def safe_diagnostic(detail):
    """Return bounded child diagnostics without environment or credential values."""
    import re
    result = {k: detail[k] for k in ("exit_code", "timeout", "launch_error") if k in detail}
    for stream, limit in (("stderr", 400), ("stdout", 200)):
        text = str(detail.get(stream, ""))[-2048:]
        lines = [line for line in text.splitlines() if not re.search(
            r"(?i)password|passwd|secret|token|credential|authorization|api.?key|connection.?string|bearer", line)]
        result[stream] = "\n".join(lines)[-limit:]
    return json.dumps(result, ensure_ascii=True)[:1800]


def _prepare_recipe(missing, request, config):
    if missing:
        raise ValueError("Guest build isolation is not configured: " + ", ".join(missing))
    name = c.identifier(request["name"])
    recipe = config.get("builds", {}).get(name)
    if "approved_contract" in request:
        supplied = request["approved_contract"]
        if config.get("allow_approved_build_contracts") is not True and recipe != supplied:
            raise ValueError("Dynamic approved build contracts are not enabled")
        if c.digest(supplied) != request["recipe_sha256"]:
            raise ValueError("Approved build contract hash differs")
        if recipe is not None and recipe != supplied:
            raise ValueError("Named guest build contract differs")
        recipe = supplied
    if not isinstance(recipe, dict):
        raise ValueError("Named guest build contract is missing")
    return recipe


def _validate_argv(argv):
    if (
        not isinstance(argv, list)
        or not argv
        or any(not isinstance(v, str) or not v or "\0" in v for v in argv)
    ):
        raise ValueError("Invalid approved guest command")


def _verify_output(request, work):
    expected = {k: v for k, v in request["files"].items() if v is not None}
    actual = {p.relative_to(work).as_posix(): sha(p) for p in work.rglob("*") if p.is_file()}
    if actual != expected:
        raise ValueError("Guest source inventory differs")


def build(config, request):
    if config.get("disposable_guest") is not True or config["platform"] not in ("windows", "linux"):
        raise ValueError("Native builds require a disposable desktop guest")
    from .guest_test import isolation_prerequisites
    missing = isolation_prerequisites(config)
    recipe = _prepare_recipe(missing, request, config)
    for key in ("command", "toolchain_command"):
        argv = recipe.get(key)
        _validate_argv(argv)
    if not isinstance(recipe.get("toolchain"), str) or not recipe["toolchain"]:
        raise ValueError("A pinned guest toolchain identity is required")
    relative(recipe["output"])
    if c.digest(recipe) != request["recipe_sha256"]:
        raise ValueError("Guest build contract changed")
    c.candidate_identity(request["candidate"])
    if "source_path" in request:
        archive_input = Path(request["source_path"])
        if archive_input.stat().st_size > MAX_ARTIFACT or sha(archive_input) != request["source_sha256"]:
            raise ValueError("Guest source integrity failed")
    else:
        raw = base64.b64decode(request["source"], validate=True)
        if len(raw) > MAX_ARTIFACT or hashlib.sha256(raw).hexdigest() != request["source_sha256"]:
            raise ValueError("Guest source integrity failed")
        archive_input = io.BytesIO(raw)
    account = config["build_account"]
    sentinel = str(Path(config["build_sentinel"]).resolve(strict=True))
    probe_host, probe_port = config["build_network_probe"]
    # The negative network probe must have a reachable positive control.
    with socket.create_connection((probe_host, int(probe_port)), timeout=3):
        pass
    with open(sentinel, "r+b"):
        pass
    root = Path(config["build_root"]).resolve(strict=True)
    controls = (tempfile.TemporaryDirectory(dir=Path(sentinel).parent, prefix="build-control-")
                if os.name == "nt" else nullcontext())

    def archive_inputs(work):
        with zipfile.ZipFile(archive_input) as archive:
            total = 0
            for entry in archive.infolist():
                relative(entry.filename)
                total += entry.file_size
                if total > 1024**3 or (entry.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError("Unsafe guest source archive")
                dest = work / entry.filename
                if not dest.resolve().is_relative_to(work):
                    raise ValueError("Unsafe guest source path")
                if entry.is_dir():
                    dest.mkdir(parents=True, exist_ok=True)
                else:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(archive.read(entry))
                    if os.name != "nt" and (entry.external_attr >> 16) & 0o111:
                        dest.chmod(0o755)

    with tempfile.TemporaryDirectory(dir=root, prefix="sqa-build-") as tmp, controls as control_dir:
        tmp = Path(tmp)
        if os.name != "nt":
            tmp.chmod(0o711)
        work = tmp / "work"
        work.mkdir()
        archive_inputs(work)
        _verify_output(request, work)
        if os.name == "nt":
            subprocess.run(["icacls", str(work), "/grant", account["name"] + ":(OI)(CI)M"],
                           check=True, capture_output=True, timeout=30)
            control = Path(control_dir)
            subprocess.run(["icacls", str(control), "/grant", account["name"] + ":(OI)(CI)RX"],
                           check=True, capture_output=True, timeout=30)
            worker = control / "run.py"
            worker.write_text(WINDOWS_BUILD_WORKER, encoding="utf-8")
        else:
            import pwd
            user = pwd.getpwnam(account["name"])
            if user.pw_uid == 0 or os.geteuid() != 0:
                raise ValueError("A privileged agent and non-root build account are required")
            for path in [work, *work.rglob("*")]:
                os.chown(path, user.pw_uid, user.pw_gid)
        env = {"PATH": config["build_path"], "HOME": str(work), "TMPDIR": str(work),
               "TEMP": str(work), "TMP": str(work)}
        if os.name == "nt":
            env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]

        def run_as(argv, timeout, capture=False, destination=None, capture_limit=65536, stage="command"):
            if not isinstance(argv, list) or not argv or any(not isinstance(v, str) or not v for v in argv):
                raise ValueError("Invalid approved guest command")
            if os.name == "nt":
                from .guest_test import read_windows_restricted_bytes
                request_file = control / "command.json"
                output = work / (".sqa-output-" + uuid.uuid4().hex)
                diagnostic = work / (".sqa-diagnostic-" + uuid.uuid4().hex)
                request_file.write_text(json.dumps({"diagnostic": str(diagnostic), "argv": argv, "cwd": str(work), "env": env,
                    "output": str(output) if capture or destination is not None else None, "timeout": timeout}), encoding="utf-8")
                spec = control / "launch.json"
                spec.write_text(json.dumps({"exe": config["build_python"],
                    "arguments": subprocess.list2cmdline(["-I", str(worker), str(request_file)]),
                    "cwd": str(work), "user": account["name"], "task": "sqa-build-" + uuid.uuid4().hex,
                    "timeout": timeout + 5}), encoding="utf-8")
                script = r"""
                    $ErrorActionPreference = 'Stop'
                    $s = Get-Content -Raw -LiteralPath $env:SQA_LAUNCH | ConvertFrom-Json
                    $action=New-ScheduledTaskAction -Execute $s.exe -Argument $s.arguments -WorkingDirectory $s.cwd
                    $principal=New-ScheduledTaskPrincipal -UserId $s.user -LogonType Interactive -RunLevel Limited
                    Register-ScheduledTask -TaskName $s.task -Action $action -Principal $principal | Out-Null
                    try {
                        $elapsed=[Diagnostics.Stopwatch]::StartNew()
                        for ($attempt=0; $attempt -lt 3; $attempt++) {
                            $previous=(Get-ScheduledTaskInfo -TaskName $s.task).LastRunTime
                            Start-ScheduledTask -TaskName $s.task
                            do {
                                Start-Sleep -Milliseconds 200
                                $t=Get-ScheduledTask -TaskName $s.task
                                $info=Get-ScheduledTaskInfo -TaskName $s.task
                                if ($elapsed.Elapsed.TotalSeconds -gt [int]$s.timeout) { throw 'Restricted build task timed out' }
                            } while ($info.LastRunTime -eq $previous -or $t.State -eq 'Running' -or $t.State -eq 'Queued')
                            $code=$info.LastTaskResult
                            # Retry only worker startup failure. Child and isolation
                            # failures use distinct codes and remain failures.
                            if ($code -ne 1) { break }
                            Start-Sleep -Seconds 1
                        }
                    } finally {
                        Stop-ScheduledTask -TaskName $s.task -ErrorAction SilentlyContinue
                        Unregister-ScheduledTask -TaskName $s.task -Confirm:$false
                    }
                    exit $code
                """
                launch_env = dict(env, SQA_LAUNCH=str(spec))
                result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                                        env=launch_env, capture_output=True, timeout=timeout + 20)
                if result.returncode:
                    try:
                        detail = json.loads(read_windows_restricted_bytes(account, diagnostic, 8192))
                        raise RuntimeError("Restricted guest " + stage + " failed (" + c.digest(argv)[:16] + "): " + safe_diagnostic(detail))
                    except (OSError, ValueError, KeyError):
                        raise RuntimeError(f"Restricted guest {stage} worker failed (exit {result.returncode})") from None
                if destination is not None:
                    return read_windows_restricted_bytes(account, output, MAX_ARTIFACT, destination)
                return read_windows_restricted_bytes(account, output, capture_limit) if capture else b""
            command = ["runuser", "-u", account["name"], "--", "env", "-i",
                       *[k + "=" + v for k, v in env.items()], *argv]
            result = subprocess.run(command, cwd=work, stdout=destination if destination is not None else
                                    subprocess.PIPE if capture else subprocess.DEVNULL,
                                    stderr=subprocess.PIPE, timeout=timeout)
            if result.returncode:
                raise RuntimeError("Restricted guest " + stage + " failed (" + c.digest(argv)[:16] + "): " + safe_diagnostic(
                    {"exit_code": result.returncode, "stderr": result.stderr[-2048:].decode(errors="replace")}))
            return result.stdout if capture else b""

        # Verify the restricted identity cannot read the agent sentinel or reach a fenced endpoint.
        probe = """import os,socket,sys
if os.name == 'nt':
    import ctypes
    if ctypes.windll.shell32.IsUserAnAdmin():
        sys.exit(4)
elif os.geteuid() == 0:
    sys.exit(4)
for mode in ('rb', 'r+b'):
    try:
        open(sys.argv[1], mode).close()
    except OSError:
        pass
    else:
        sys.exit(1)
try:
    socket.create_connection((sys.argv[2],int(sys.argv[3])), 2).close()
except OSError:
    pass
else:
    sys.exit(3)
"""
        python = config["build_python"]
        run_as([python, "-I", "-c", probe, sentinel, probe_host, str(probe_port)], 15, stage="isolation probe")
        version = run_as(recipe["toolchain_command"], 30, True, stage="toolchain probe").decode("utf-8", errors="replace").strip()
        if version != recipe["toolchain"]:
            raise ValueError("Guest toolchain differs")
        run_as(recipe["command"], min(600, int(recipe.get("timeout", 300))), stage="build")
        # Read output as the restricted account, avoiding privileged reads of candidate paths.
        reader = """import pathlib,sys,shutil
root=pathlib.Path.cwd().resolve()
p=(root / sys.argv[1]).resolve(strict=True)
assert p.is_relative_to(root) and p.is_file() and p.stat().st_size <= int(sys.argv[2])
with p.open('rb') as f: shutil.copyfileobj(f,sys.stdout.buffer,1024*1024)
"""
        if request.get("output_path"):
            output = Path(request["output_path"])
            with output.open("xb") as stream:
                run_as([python, "-I", "-c", reader, relative(recipe["output"]), str(MAX_ARTIFACT)],
                       60, destination=stream)
            if output.stat().st_size > MAX_ARTIFACT:
                raise ValueError("Guest artifact exceeds transfer limit")
            return {"sha256": sha(output), "recipe_sha256": c.digest(recipe),
                    "files_sha256": c.digest(request["files"])}
        artifact = run_as([python, "-I", "-c", reader, relative(recipe["output"]),
                           str(min(MAX_ARTIFACT, 128 * 1024**2))], 60, True,
                          capture_limit=min(MAX_ARTIFACT, 128 * 1024**2))
        if len(artifact) > min(MAX_ARTIFACT, 128 * 1024**2):
            raise ValueError("Legacy guest artifact exceeds transfer limit")
        return {"artifact": base64.b64encode(artifact).decode(), "sha256": hashlib.sha256(artifact).hexdigest(),
                "recipe_sha256": c.digest(recipe), "files_sha256": c.digest(request["files"])}
