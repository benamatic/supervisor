"""Execute reviewed test jobs inside an owned disposable desktop guest."""
import base64
import json
import hashlib
import io
import zipfile
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import uuid

from . import contracts as c
from . import guest_jobs


def _check_observer(observer_account, account):
    if (
        not isinstance(observer_account, dict)
        or not observer_account.get("name")
        or not isinstance(account, dict)
        or not account.get("name")
        or observer_account["name"].casefold() == account["name"].casefold()
    ):
        raise ValueError("Separate observer account and candidate probe required")
    if os.name == "nt" and (
        not observer_account.get("password_file") or not Path(observer_account["password_file"]).is_file()
    ):
        raise ValueError("Observer account credentials unavailable")


def _check_account(account, missing, config):
    if not isinstance(account, dict) or not isinstance(account.get("name"), str) or not account["name"]:
        missing.append("build_account.name")
    elif config["platform"] == "windows" and (
        not isinstance(account.get("password_file"), str) or not Path(account["password_file"]).is_file()
    ):
        missing.append("build_account.password_file")


def isolation_prerequisites(config, interactive=False, readiness=False):
    """Return only missing configuration keys, never credential values."""
    required = ("build_account", "build_sentinel", "build_network_probe", "build_root", "build_python", "build_path")
    missing = [key for key in required if not config.get(key)]
    if missing:
        return missing
    account = config["build_account"]
    observer_account = config.get("observer_account")
    if not observer_account and not readiness:
        missing.append("observer_account")
    elif observer_account and not readiness:
        _check_observer(observer_account, account)
    _check_account(account, missing, config)
    for key in ("build_sentinel", "build_python"):
        if not isinstance(config[key], str) or not Path(config[key]).is_file():
            missing.append(key)
    if not isinstance(config["build_root"], str) or not Path(config["build_root"]).is_dir():
        missing.append("build_root")
    if not isinstance(config["build_path"], str):
        missing.append("build_path")
    probe = config["build_network_probe"]
    if not isinstance(probe, (list, tuple)) or len(probe) != 2:
        missing.append("build_network_probe")
    if config["platform"] == "linux" and interactive:
        session = config.get("test_session_env") or dict(os.environ)
        if not isinstance(session, dict) or not session.get("DISPLAY"):
            missing.append("test_session_env.DISPLAY")
    return missing


def read_windows_restricted_bytes(account, path, limit, destination=None):
    """Read a guest-owned result while impersonating the configured restricted user.

    This avoids depending on redirected stdout from a credentialed process in
    the service session. The privileged node never opens observer-controlled
    result paths with its own credentials.
    """
    import ctypes
    from ctypes import wintypes
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi.LogonUserW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                 wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi.LogonUserW.restype = wintypes.BOOL
    advapi.ImpersonateLoggedOnUser.argtypes = [wintypes.HANDLE]
    advapi.ImpersonateLoggedOnUser.restype = wintypes.BOOL
    advapi.RevertToSelf.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    name = account["name"]
    domain, user = name.rsplit("\\", 1) if "\\" in name else (".", name)
    token = wintypes.HANDLE()
    password = Path(account["password_file"]).read_text(encoding="utf-8-sig").strip()
    try:
        if not advapi.LogonUserW(user, domain, password, 2, 0, ctypes.byref(token)):
            raise OSError("Restricted guest result account authentication failed")
    finally:
        del password
    impersonated = False
    try:
        if not advapi.ImpersonateLoggedOnUser(token):
            raise OSError("Restricted guest result impersonation failed")
        impersonated = True
        with path.open("rb") as stream:
            if destination is not None:
                count = 0
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    count += len(chunk)
                    if count > limit:
                        raise ValueError("Restricted guest result exceeds its bound")
                    destination.write(chunk)
                return b""
            raw = stream.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("Restricted guest result exceeds its bound")
        return raw
    finally:
        if impersonated and not advapi.RevertToSelf():
            # Continuing with a different security identity could expose the
            # node's ownership boundary. Terminate rather than serve requests.
            os._exit(2)
        kernel.CloseHandle(token)


def read_windows_job_result(account, path):
    raw = read_windows_restricted_bytes(account, path, 10 * 1024 * 1024)
    if not raw:
        raise ValueError("Restricted guest result is empty")
    return json.loads(raw)


def _check_configuration(config, request, state):
    if config.get("disposable_guest") is not True or config["platform"] not in ("windows", "linux"):
        raise ValueError("A disposable desktop guest is required")
    if request["candidate"] != state["candidate"] or request["lease"] != state["lease"]:
        raise ValueError("Guest test lease or candidate differs")


def _check_job_binding(job, readiness, diagnostic, request):
    if job["mode"] == "interactive" and not readiness:
        raise ValueError(
            "Interactive guest acceptance requires an isolated cross-identity desktop broker; "
            "the current console session does not provide one"
        )
    if not readiness and not diagnostic and not job.get("probe"):
        raise ValueError("An independently executed candidate probe is required")
    if c.digest(job) != request["job_sha256"]:
        raise ValueError("Guest test identity differs")


def _check_payload(raw, MAX_ARTIFACT, bundle):
    if len(raw) > MAX_ARTIFACT or hashlib.sha256(raw).hexdigest() != bundle["sha256"]:
        raise ValueError("Guest test source archive differs")


def _verify_candidate_files(source, sha, bundle):
    actual = {p.relative_to(source).as_posix(): sha(p) for p in source.rglob("*") if p.is_file()}
    if actual != {k: v for k, v in bundle["files"].items() if v is not None}:
        raise ValueError("Guest test source inventory differs")


def _check_application_directory(app):
    if not app.is_dir() or app.is_symlink():
        raise ValueError("Installed candidate is unavailable")


def _reject_links(path):
    if path.is_symlink() or getattr(path.lstat(), "st_file_attributes", 0) & 0x400:
        raise ValueError("Unsafe installed application path")


def _protect_posix_files(user, tmp, app, work):
    if user.pw_uid == 0 or os.geteuid() != 0:
        raise ValueError("A privileged agent and restricted test account are required")
    tmp.chmod(0o711)
    # The installed application is owned by the node. Give the test identity read/execute access.
    for path in [app, *app.rglob("*")]:
        if path.is_symlink():
            raise ValueError("Unsafe installed application path")
        path.chmod(
            (path.stat().st_mode & 0o777) | (0o055 if path.is_dir() or os.access(path, os.X_OK) else 0o044)
        )
    for path in [work, *work.rglob("*")]:
        os.chown(path, user.pw_uid, user.pw_gid)


def _configure_observer(observer_account, pwd, user, work, app):
    if observer_account:
        observer_user = pwd.getpwnam(observer_account["name"])
        if observer_user.pw_uid in (0, user.pw_uid):
            raise ValueError("Observer must use a distinct unprivileged identity")
        # The observer only needs to read its reviewed source and write
        # its working directory. Candidate code runs under build_account.
        for path in [work, *work.rglob("*")]:
            os.chown(path, observer_user.pw_uid, observer_user.pw_gid)
        work.chmod(0o700)
        for path in [app, *app.rglob("*")]:
            mode = path.stat().st_mode
            os.chown(path, 0, user.pw_gid)
            path.chmod(0o750 if path.is_dir() or mode & 0o111 else 0o640)


def _check_hibernation(state, directory, env):
    if "hibernate_operations" in state.get("recovery_lease", {}):
        descriptor = directory / "hibernate-broker.json"
        if not descriptor.is_file() or descriptor.is_symlink():
            raise ValueError("Owned hibernation broker descriptor is unavailable")
        env["SQA_HIBERNATE_BROKER"] = str(descriptor)


def _resolve_session(config, env):
    session = config.get("test_session_env") or dict(os.environ)
    if not isinstance(session, dict) or not session.get("DISPLAY"):
        raise ValueError("An isolated interactive guest display is not configured")
    env.update(
        {
            k: v
            for k, v in session.items()
            if k
            in ("DISPLAY", "XAUTHORITY", "DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR", "WAYLAND_DISPLAY")
        }
    )


def _validate_script(argv, observer_file, python):
    script_index = 2 if len(argv) > 1 and argv[1] == "-I" else 1
    if not (
        observer_file(argv[0])
        or (
            Path(argv[0]).resolve() == Path(python).resolve()
            and len(argv) > script_index
            and observer_file(argv[script_index])
        )
    ):
        raise ValueError("Guest observer must execute a protected reviewed observer file")


def _check_output(result):
    if len(result.stdout) > 65536 or len(result.stderr) > 65536:
        raise ValueError("Guest observer output exceeds limit")


def _collect_evidence(evidence_root, artifacts):
    for path in sorted(evidence_root.rglob("*")):
        if path.is_symlink() or not path.resolve().is_relative_to(evidence_root.resolve()):
            raise ValueError("Unsafe guest evidence path")
        if path.is_file():
            if len(artifacts) >= 8 or path.stat().st_size > 1024 * 1024:
                raise ValueError("Guest evidence exceeds limit")
            artifacts.append(
                {
                    "path": path.relative_to(evidence_root).as_posix(),
                    "base64": base64.b64encode(path.read_bytes()).decode(),
                }
            )


def _check_executable(candidate_file, argv, python):
    if not (
        candidate_file(argv[0])
        or (Path(argv[0]).resolve() == Path(python).resolve() and len(argv) >= 2 and candidate_file(argv[1]))
    ):
        raise ValueError("Probe must execute an installed candidate file directly")


def _check_observation_output(observed):
    if len(observed.stdout) > 65536 or len(observed.stderr) > 65536:
        raise ValueError("Independent probe output exceeds limit")


def run(config, request, directory, state):
    _check_configuration(config, request, state)
    job = guest_jobs.validate(request["job"])
    from .setup import restricted_job
    readiness = (job == restricted_job(config["platform"]) and not request.get("bundle"))
    observer_account = config.get("observer_account")
    if readiness:
        observer_account = None
    diagnostic = request.get("purpose") == "diagnostic"
    _check_job_binding(job, readiness, diagnostic, request)
    missing = isolation_prerequisites(config, job["mode"] == "interactive", readiness)
    if missing:
        raise ValueError("Guest test isolation is not configured: " + ", ".join(missing))
    account = config["build_account"]
    sentinel = str(Path(config["build_sentinel"]).resolve(strict=True))
    host, port = config["build_network_probe"]
    with socket.create_connection((host, int(port)), timeout=3), open(sentinel, "r+b"):
        pass
    root = Path(config["build_root"]).resolve(strict=True)

    def unpack_candidate(relative, source):
        nonlocal target
        with zipfile.ZipFile(archive_input) as archive:
            total = 0
            for entry in archive.infolist():
                relative(entry.filename)
                total += entry.file_size
                target = source / entry.filename
                if (
                    total > 1024**3
                    or (entry.external_attr >> 16) & 0o170000 == 0o120000
                    or not target.resolve().is_relative_to(source)
                ):
                    raise ValueError("Unsafe guest test source archive")
                if entry.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(archive.read(entry))

    def protect_windows_files():
        subprocess.run(
            ["icacls", str(app), "/grant", account["name"] + ":(OI)(CI)RX", "/T"],
            check=True,
            capture_output=True,
            timeout=30,
        )
        subprocess.run(
            ["icacls", str(tmp), "/grant", account["name"] + ":(OI)(CI)RX"],
            check=True,
            capture_output=True,
            timeout=30,
        )
        if readiness:
            subprocess.run(
                ["icacls", str(work), "/grant", account["name"] + ":(OI)(CI)M", "/T"],
                check=True,
                capture_output=True,
                timeout=30,
            )
        if bundle:
            subprocess.run(
                ["icacls", str(source), "/grant", account["name"] + ":(OI)(CI)RX", "/T"],
                check=True,
                capture_output=True,
                timeout=30,
            )
        if observer_account:
            for path in (observer, work):
                permission = "RX" if path == observer else "M"
                subprocess.run(
                    [
                        "icacls",
                        str(path),
                        "/grant",
                        observer_account["name"] + ":(OI)(CI)" + permission,
                        "/T",
                    ],
                    check=True,
                    capture_output=True,
                    timeout=30,
                )

    def check_observer_access(check):
        if observer_account:
            if os.name == "nt":
                sid_command = [
                    python,
                    "-I",
                    "-c",
                    "import subprocess; print(subprocess.check_output(['whoami','/user','/fo','csv','/nh']).decode())",
                ]
                candidate_sid = restricted(sid_command, 15)
                observer_sid = restricted(sid_command, 15, principal=observer_account)
                if (
                    candidate_sid.returncode
                    or observer_sid.returncode
                    or not candidate_sid.stdout.strip()
                    or not observer_sid.stdout.strip()
                    or candidate_sid.stdout == observer_sid.stdout
                ):
                    raise ValueError("Observer must use a distinct Windows identity")
                subprocess.run(
                    ["icacls", str(app), "/deny", observer_account["name"] + ":(OI)(CI)(RX)", "/T"],
                    check=True,
                    capture_output=True,
                    timeout=30,
                )
            check = restricted(
                [python, "-I", "-c", probe, sentinel, host, str(port)], 15, principal=observer_account
            )
            if check.returncode:
                raise ValueError("Observer account isolation probe failed")
        return check

    def launch_test(receipt):
        if os.name == "nt":
            receipt = read_windows_job_result(observer_account or account, result_path)
        else:
            reader = "import pathlib,sys; p=pathlib.Path(sys.argv[1]); print(p.read_text(encoding='utf-8'))"
            output = restricted(
                [python, "-I", "-c", reader, str(result_path)], 15, principal=observer_account
            )
            if output.returncode or not output.stdout.strip():
                raise RuntimeError("Guest test result unavailable")
            receipt = json.loads(output.stdout)
        return receipt

    def build_receipt(job, files_sha256, readiness, diagnostic):
        return dict(
            receipt,
            job_sha256=c.digest(job),
            files_sha256=files_sha256,
            observer_isolation=(
                "readiness_only" if readiness else "diagnostic_only" if diagnostic else "separate_principal"
            ),
            candidate=state["candidate"],
            lease=state["lease"],
        )

    with tempfile.TemporaryDirectory(dir=root, prefix="sqa-test-") as tmp:
        tmp = Path(tmp)
        work = tmp / "work"
        work.mkdir()
        observer = tmp / "observer"
        observer.mkdir()
        for entry in job["files"]:
            target = observer / entry["path"]
            if not target.resolve().is_relative_to(observer):
                raise ValueError("Unsafe guest test path")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(entry["content"], encoding="utf-8")
        evidence_root = work / "__sqa_evidence"
        evidence_root.mkdir()
        bundle = request.get("bundle")
        files_sha256 = None
        if bundle:
            from .build import relative, sha
            from .remote import MAX_ARTIFACT
            if "source_path" in bundle:
                archive_input = Path(bundle["source_path"])
                if archive_input.stat().st_size > MAX_ARTIFACT or sha(archive_input) != bundle["sha256"]:
                    raise ValueError("Guest test source archive differs")
            else:
                raw = base64.b64decode(bundle["source"], validate=True)
                _check_payload(raw, MAX_ARTIFACT, bundle)
                archive_input = io.BytesIO(raw)
            source = tmp / "source"
            source.mkdir()
            unpack_candidate(relative, source)
            _verify_candidate_files(source, sha, bundle)
            files_sha256 = c.digest(bundle["files"])
        app = directory / "app"
        _check_application_directory(app)
        for path in [app, *app.rglob("*")]:
            _reject_links(path)
        if os.name == "nt":
            protect_windows_files()
        else:
            import pwd
            user = pwd.getpwnam(account["name"])
            _protect_posix_files(user, tmp, app, work)
            _configure_observer(observer_account, pwd, user, work, app)
        env = {"PATH": config["build_path"], "HOME": str(work), "TMPDIR": str(work),
               "TEMP": str(work), "TMP": str(work), "SQA_APP_ROOT": str(directory / "app"),
               "SQA_JOB_ROOT": str(work), "SQA_EVIDENCE_ROOT": str(evidence_root)}
        _check_hibernation(state, directory, env)
        if bundle:
            env["SQA_SOURCE_ROOT"] = str(source)
        if os.name == "nt":
            env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
        elif job["mode"] == "interactive":
            _resolve_session(config, env)
        python = config["build_python"]

        def restricted(argv, timeout, interactive=False, principal=None):
            identity = principal or account
            if os.name != "nt":
                if interactive:
                    session = config.get("test_session_env") or dict(os.environ)
                    if not isinstance(session, dict) or not session.get("DISPLAY"):
                        raise ValueError("An isolated interactive guest display is not configured")
                    env.update({k: v for k, v in session.items() if k in
                                ("DISPLAY", "XAUTHORITY", "DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR", "WAYLAND_DISPLAY")})
                cmd = ["runuser", "-u", identity["name"], "--", "env", "-i",
                       *[k + "=" + v for k, v in env.items()], *argv]
                cwd = tmp if observer_account and principal is None else work
                return subprocess.run(cmd, cwd=cwd, capture_output=True, timeout=timeout)
            spec = tmp / ("launch-" + uuid.uuid4().hex + ".json")
            out = tmp / ("stdout-" + uuid.uuid4().hex)
            spec.write_text(json.dumps({"exe": argv[0], "arguments": subprocess.list2cmdline(argv[1:]),
                "cwd": str(tmp if principal is None and not readiness else work),
                "user": identity["name"], "password_file": identity["password_file"],
                "output": str(out), "timeout": timeout, "interactive": interactive,
                "task": "sqa-test-" + uuid.uuid4().hex, "env": env}), encoding="utf-8")
            script = r"""
$ErrorActionPreference='Stop'
$s=Get-Content -Raw -LiteralPath $env:SQA_LAUNCH | ConvertFrom-Json
if ($s.interactive) {
    $action=New-ScheduledTaskAction -Execute $s.exe -Argument $s.arguments -WorkingDirectory $s.cwd
    $principal=New-ScheduledTaskPrincipal -UserId $s.user -LogonType Interactive
    Register-ScheduledTask -TaskName $s.task -Action $action -Principal $principal | Out-Null
    try {
        Start-ScheduledTask -TaskName $s.task
        $elapsed=[Diagnostics.Stopwatch]::StartNew()
        do { Start-Sleep -Milliseconds 200; $t=Get-ScheduledTask -TaskName $s.task
             $info=Get-ScheduledTaskInfo -TaskName $s.task
             if ($elapsed.Elapsed.TotalSeconds -gt [int]$s.timeout) { throw 'Interactive guest session unavailable or timed out' }
        } while ($info.LastRunTime.Year -lt 2000 -or $t.State -eq 'Running' -or $t.State -eq 'Queued')
        $code=$info.LastTaskResult
    } finally {
        Stop-ScheduledTask -TaskName $s.task -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName $s.task -Confirm:$false
    }
    exit $code
}
$password=ConvertTo-SecureString (Get-Content -Raw -LiteralPath $s.password_file).Trim() -AsPlainText -Force
$credential=New-Object System.Management.Automation.PSCredential($s.user,$password)
$options=@{FilePath=$s.exe; Credential=$credential; WorkingDirectory=$s.cwd; PassThru=$true
           WindowStyle='Hidden'; RedirectStandardOutput=$s.output; RedirectStandardError=$s.output+'.err'}
if ($s.arguments) { $options.ArgumentList=$s.arguments }
$p=Start-Process @options
if (-not $p.WaitForExit([int]$s.timeout*1000)) { $p.Kill(); exit 124 }
exit $p.ExitCode
"""
            result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                env=dict(env, SQA_LAUNCH=str(spec)), capture_output=True, timeout=timeout+15)
            if not interactive and out.is_file():
                return subprocess.CompletedProcess(result.args, result.returncode, out.read_bytes(),
                    Path(str(out) + ".err").read_bytes() if Path(str(out) + ".err").is_file() else b"")
            return result

        probe = """import os,socket,sys
if os.name == 'nt':
 import ctypes
 if ctypes.windll.shell32.IsUserAnAdmin(): sys.exit(4)
elif os.geteuid()==0: sys.exit(4)
try: open(sys.argv[1],'rb').close()
except OSError: pass
else: sys.exit(1)
try: socket.create_connection((sys.argv[2],int(sys.argv[3])),2).close()
except OSError: pass
else: sys.exit(3)
"""
        check = restricted([python, "-I", "-c", probe, sentinel, host, str(port)], 15)
        if check.returncode:
            raise ValueError(f"Restricted guest isolation probe failed (exit {check.returncode})")
        if not readiness:
            protect = """import os,sys
for folder in sys.argv[1:]:
 p=os.path.join(folder, '__sqa_permission_probe_' + str(os.getpid()))
 try:
  with open(p, 'xb'): pass
 except OSError: continue
 else:
  os.unlink(p)
  sys.exit(1)
"""
            check = restricted([python, "-I", "-c", protect, str(tmp), str(observer), str(work), str(app)], 15)
            if check.returncode:
                raise ValueError("Candidate can write protected observer or application directories")
        check = check_observer_access(check)
        # The wrapper runs under the restricted account and captures output for both modes.
        wrapper = """import base64,json,subprocess,pathlib,os
root=pathlib.Path.cwd()
spec=json.loads((root/'__sqa_spec.json').read_text(encoding='utf-8'))
try:
 evidence=root/'__sqa_evidence'
 evidence.mkdir(exist_ok=True)
 spec['env']['SQA_EVIDENCE_ROOT']=str(evidence)
 for k in ('USERPROFILE','APPDATA','LOCALAPPDATA','USERNAME','HOMEDRIVE','HOMEPATH','COMSPEC','WINDIR','PATHEXT','DOTNET_ROOT','DOTNET_ROOT_X64'):
  if k in os.environ: spec['env'].setdefault(k,os.environ[k])
 check=subprocess.run([spec['python'],'-I','-c',spec['probe'],*spec['probe_args']],capture_output=True,timeout=15)
 if check.returncode: raise ValueError(f'Interactive guest isolation probe failed (exit {check.returncode})')
 p=subprocess.run(spec['argv'],cwd=root,env=spec['env'],capture_output=True,timeout=spec['timeout'])
 if len(p.stdout)>65536 or len(p.stderr)>65536:
  raise ValueError('Test output exceeds limit')
 artifacts=[]
 for f in sorted(evidence.rglob('*')):
  if f.is_symlink() or not f.resolve().is_relative_to(evidence.resolve()):
   raise ValueError('Unsafe evidence path')
  if f.is_file():
   if len(artifacts)>=8 or f.stat().st_size>1024*1024:
    raise ValueError('Evidence exceeds limit')
   artifacts.append({'path':f.relative_to(evidence).as_posix(),'base64':base64.b64encode(f.read_bytes()).decode()})
 result={'exit_code':p.returncode,'stdout':p.stdout.decode(errors='replace'),'stderr':p.stderr.decode(errors='replace'),'completed':True,'artifacts':artifacts}
except Exception as e:
 result={'completed':False,'error':str(e)[:1000]}
(root/'__sqa_result.json').write_text(json.dumps(result),encoding='utf-8')
"""
        (work / "__sqa_wrapper.py").write_text(wrapper, encoding="utf-8")
        argv = [v.replace("{job}", str(observer)).replace("{app}", str(directory / "app")) for v in job["argv"]]
        argv = [v.replace("{python}", python) for v in argv]
        def observer_file(value):
            p = Path(value)
            return p.is_absolute() and p.is_file() and p.resolve().is_relative_to(observer)
        _validate_script(argv, observer_file, python)
        (work / "__sqa_spec.json").write_text(json.dumps({"argv": argv, "env": env, "timeout": job["timeout"],
            "python": python, "probe": probe, "probe_args": [sentinel, host, str(port)]}), encoding="utf-8")
        if job["mode"] == "background":
            # Capture the reviewed observer's process streams at the node.
            # The candidate cannot supply the coordinator's receipt.
            result = restricted(argv, job["timeout"], principal=observer_account)
            _check_output(result)
            artifacts = []
            _collect_evidence(evidence_root, artifacts)
            receipt = {"completed": True, "exit_code": result.returncode,
                       "stdout": result.stdout.decode(errors="replace"),
                       "stderr": result.stderr.decode(errors="replace"), "artifacts": artifacts}
        else:
            result = restricted([python, "-I", str(work / "__sqa_wrapper.py")], job["timeout"]+20,
                                job["mode"] == "interactive", principal=observer_account)
            if result.returncode:
                raise RuntimeError("Guest test session failed: " + result.stderr.decode(errors="replace")[-500:])
            result_path = work / "__sqa_result.json"
            receipt = launch_test(receipt)
        if not receipt.get("completed"):
            raise RuntimeError("Guest test did not complete: " + str(receipt.get("error")))
        if job.get("probe"):
            raw = job["probe"]
            app_root = app.resolve(strict=True)
            argv = [v.replace("{app}", str(app_root)).replace("{python}", python) for v in raw]
            def candidate_file(value):
                path = Path(value)
                return path.is_absolute() and path.is_file() and path.resolve().is_relative_to(app_root)
            _check_executable(candidate_file, argv, python)
            observed = restricted(argv, job["timeout"])
            _check_observation_output(observed)
            receipt["probe"] = {"argv_sha256": c.digest(raw), "completed": True,
                "exit_code": observed.returncode, "stdout": observed.stdout.decode(errors="replace"),
                "stderr": observed.stderr.decode(errors="replace")}
        return build_receipt(job, files_sha256, readiness, diagnostic)
