"""Build only inside a disposable desktop guest under a restricted account."""
import base64
import hashlib
import io
import json
import os
import socket
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

from . import contracts as c
from .build import relative, sha
from .remote import MAX_ARTIFACT


def build(config, request):
    if config.get("disposable_guest") is not True or config["platform"] not in ("windows", "linux"):
        raise ValueError("Native builds require a disposable desktop guest")
    recipe = config["builds"][c.identifier(request["name"])]
    if c.digest(recipe) != request["recipe_sha256"]:
        raise ValueError("Guest build contract changed")
    c.candidate_identity(request["candidate"])
    raw = base64.b64decode(request["source"], validate=True)
    if len(raw) > MAX_ARTIFACT or hashlib.sha256(raw).hexdigest() != request["source_sha256"]:
        raise ValueError("Guest source integrity failed")
    account = config["build_account"]
    sentinel = str(Path(config["build_sentinel"]).resolve(strict=True))
    probe_host, probe_port = config["build_network_probe"]
    # The negative network probe must have a reachable positive control.
    with socket.create_connection((probe_host, int(probe_port)), timeout=3):
        pass
    with open(sentinel, "r+b"):
        pass
    root = Path(config["build_root"]).resolve(strict=True)
    with tempfile.TemporaryDirectory(dir=root, prefix="sqa-build-") as tmp:
        tmp = Path(tmp)
        if os.name != "nt":
            tmp.chmod(0o711)
        work = tmp / "work"
        work.mkdir()
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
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
        expected = {k: v for k, v in request["files"].items() if v is not None}
        actual = {p.relative_to(work).as_posix(): sha(p) for p in work.rglob("*") if p.is_file()}
        if actual != expected:
            raise ValueError("Guest source inventory differs")
        if os.name == "nt":
            subprocess.run(["icacls", str(work), "/grant", account["name"] + ":(OI)(CI)M"],
                           check=True, capture_output=True, timeout=30)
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

        def run_as(argv, timeout, capture=False):
            if not isinstance(argv, list) or not argv or any(not isinstance(v, str) or not v for v in argv):
                raise ValueError("Invalid approved guest command")
            if os.name == "nt":
                spec = tmp / "launch.json"
                output = tmp / "stdout"
                spec.write_text(json.dumps({"exe": argv[0], "arguments": subprocess.list2cmdline(argv[1:]),
                    "cwd": str(work), "user": account["name"], "password_file": account["password_file"],
                    "output": str(output), "timeout": timeout}), encoding="utf-8")
                script = r"""
                    $ErrorActionPreference = 'Stop'
                    $s = Get-Content -Raw -LiteralPath $env:SQA_LAUNCH | ConvertFrom-Json
                    $password = ConvertTo-SecureString (Get-Content -Raw -LiteralPath $s.password_file).Trim() -AsPlainText -Force
                    $credential = New-Object System.Management.Automation.PSCredential($s.user, $password)
                    $options = @{FilePath=$s.exe; Credential=$credential; WorkingDirectory=$s.cwd; PassThru=$true; WindowStyle='Hidden'}
                    if ($s.arguments) { $options.ArgumentList = $s.arguments }
                    $options.RedirectStandardOutput = $s.output
                    $options.RedirectStandardError = $s.output + '.err'
                    $p = Start-Process @options
                    if (-not $p.WaitForExit([int]$s.timeout * 1000)) { $p.Kill(); exit 124 }
                    exit $p.ExitCode
                """
                launch_env = dict(env, SQA_LAUNCH=str(spec))
                result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                                        env=launch_env, capture_output=True, timeout=timeout + 15)
                if result.returncode:
                    raise RuntimeError("Restricted guest command failed")
                return output.read_bytes() if capture else b""
            command = ["runuser", "-u", account["name"], "--", "env", "-i",
                       *[k + "=" + v for k, v in env.items()], *argv]
            result = subprocess.run(command, cwd=work, stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                                    stderr=subprocess.PIPE, timeout=timeout)
            if result.returncode:
                raise RuntimeError("Restricted guest command failed: " + result.stderr.decode(errors="replace")[-2000:])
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
        run_as([python, "-I", "-c", probe, sentinel, probe_host, str(probe_port)], 15)
        version = run_as(recipe["toolchain_command"], 30, True).decode("utf-8", errors="replace").strip()
        if version != recipe["toolchain"]:
            raise ValueError("Guest toolchain differs")
        run_as(recipe["command"], min(600, int(recipe.get("timeout", 300))))
        # Read output as the restricted account, avoiding privileged reads of candidate paths.
        reader = """import base64,pathlib,sys
root=pathlib.Path.cwd().resolve()
p=(root / sys.argv[1]).resolve(strict=True)
assert p.is_relative_to(root) and p.is_file() and p.stat().st_size <= int(sys.argv[2])
sys.stdout.buffer.write(base64.b64encode(p.read_bytes()))
"""
        artifact = base64.b64decode(run_as([python, "-I", "-c", reader, relative(recipe["output"]),
                                           str(MAX_ARTIFACT)], 60, True), validate=True)
        return {"artifact": base64.b64encode(artifact).decode(), "sha256": hashlib.sha256(artifact).hexdigest(),
                "recipe_sha256": c.digest(recipe), "files_sha256": c.digest(request["files"])}
