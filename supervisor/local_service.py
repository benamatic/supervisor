"""Loopback project control using the existing onboarding and agency commands."""
import argparse
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
import time
import uuid

# The CLI imports the package form and older modules import the top-level form.
sys.modules.setdefault("local_service", sys.modules[__name__])
sys.modules.setdefault("supervisor.local_service", sys.modules[__name__])

ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / "tools/supervisor.py"
_observations = {}
_observation_lock = threading.Lock()
if str(ROOT / "supervisor") not in sys.path:
    sys.path.insert(0, str(ROOT / "supervisor"))


def control(source):
    source = Path(source).resolve(strict=True)
    base = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local/share"))
    key = hashlib.sha256(os.path.normcase(str(source)).encode()).hexdigest()[:24]
    return base / "Supervisor/projects" / key


def project_profile(root):
    """Resolve the operator's profile without copying its state or contracts."""
    binding = read(root / "profile-binding.json", {})
    return Path(binding["profile"]) if binding.get("profile") else root / "agency/profile/project.json"


def profile_context(root):
    """Resolve the active profile, revision and pinned runtime for both operator views."""
    from onboarding_stages import profile_directory
    profile = project_profile(root)
    config = read(profile, {})
    intake = root / "agency"
    if profile.parent.name == "profile" and (profile.parent.parent / "onboarding.json").is_file():
        intake = profile.parent.parent
    try:
        directory = profile_directory(intake, profile, document=config)
    except (OSError, ValueError, TypeError, KeyError):
        directory = intake  # Stage status independently marks an invalid active approval.
    runtime = (config.get("execution_worker") or {}).get("root")
    if runtime:
        runtime = str((profile.parent / runtime).resolve())
    else:
        runtime = read(directory / "runtime.json", {}).get("root") or read(intake / "runtime.json", {}).get("root")
    return profile, config, intake, directory, runtime


def bind_profile(source, profile):
    from native_qa.locking import try_lock
    root = control(source)
    root.mkdir(parents=True, exist_ok=True)
    profile = Path(profile).resolve(strict=True)
    cfg = read(profile, {})
    if (profile.parent / cfg.get("source_root", "")).resolve() != Path(source).resolve():
        raise ValueError("Profile belongs to another source")
    lock = try_lock(root / "profile-binding.lock")
    if lock is None:
        raise ValueError("Profile binding is being changed")
    try:
        existing = project_profile(root).resolve()
        if existing.exists() and existing != profile:
            raise ValueError("A different profile already owns this project")
        if profile != (root / "agency/profile/project.json").resolve():
            write(root / "profile-binding.json", {"profile": str(profile)})
    finally:
        lock.close()


def read(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return default


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex)
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def write_endpoint(path, data):
    """Restrict the token file before writing any credential bytes."""
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex)
    try:
        with tmp.open("xb"):
            pass
        if os.name == "nt":
            user = subprocess.check_output(["whoami"], text=True).strip()
            subprocess.run(["icacls", str(tmp), "/inheritance:r", "/grant:r",
                            user + ":(F)", "*S-1-5-18:(F)"], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        else:
            tmp.chmod(0o600)
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def alive(pid):
    if not pid:
        return False
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        k.OpenProcess.restype = ctypes.c_void_p
        handle = k.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return False
        code = ctypes.c_ulong()
        try:
            return bool(k.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code))) and code.value == 259
        finally:
            k.CloseHandle(ctypes.c_void_p(handle))
    try:
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def process_identity(pid):
    """Return an OS creation identity so a recycled PID cannot own a job."""
    if not pid or not alive(pid):
        return None
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.restype = wintypes.HANDLE
        k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        k.GetProcessTimes.argtypes = (wintypes.HANDLE, *([ctypes.POINTER(wintypes.FILETIME)] * 4))
        k.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = k.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return None
        times = [wintypes.FILETIME() for _ in range(4)]
        try:
            if k.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
                return str((times[0].dwHighDateTime << 32) | times[0].dwLowDateTime)
        finally:
            k.CloseHandle(handle)
        return None
    try:
        return Path(f"/proc/{int(pid)}/stat").read_text().rpartition(")")[2].split()[19]
    except (OSError, IndexError, ValueError):
        return None


def detached(argv, output):
    output.parent.mkdir(parents=True, exist_ok=True)
    opts = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS} if os.name == "nt" else {"start_new_session": True}
    with output.open("ab") as log:
        return subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, **opts)


def validate(data):
    allowed = {"objective", "delegate", "prepare_only", "plan_only", "readiness_only", "opaque_tracked_secrets", "mode", "spec", "handoff",
               "references", "acceptance_matrix", "native_qa_root", "runtime", "commands_file",
               "target_platform", "allowed_platforms", "continue_onboarding"}
    if not isinstance(data, dict) or set(data) - allowed:
        raise ValueError("Unknown submission fields")
    if not isinstance(data.get("objective"), str) or not 0 < len(data["objective"]) <= 32000:
        raise ValueError("A nonempty objective is required")
    for k in ("delegate", "prepare_only", "plan_only", "readiness_only", "opaque_tracked_secrets", "continue_onboarding"):
        if k in data and type(data[k]) is not bool:
            raise ValueError("Expected boolean: " + k)
    if data.get("mode", "adopt") not in ("adopt", "brief", "guided"):
        raise ValueError("Invalid mode")
    bounded = [k for k in ("prepare_only", "plan_only", "readiness_only") if data.get(k)]
    if len(bounded) > 1:
        raise ValueError("Choose one bounded onboarding stage")
    if data.get("continue_onboarding") and not (data.get("prepare_only") or data.get("readiness_only")):
        raise ValueError("Saved onboarding continuation requires preparation or readiness")
    if bounded and not data.get("delegate"):
        raise ValueError("Bounded delegated onboarding requires explicit delegation")
    if data.get("target_platform") not in (None, "windows", "linux"):
        raise ValueError("Invalid desktop target")
    if "allowed_platforms" in data and (not isinstance(data["allowed_platforms"], list) or
            not data["allowed_platforms"] or set(data["allowed_platforms"]) - {"windows", "linux"} or
            data.get("target_platform") not in data["allowed_platforms"]):
        raise ValueError("Invalid allowed desktop platforms")
    for k in ("spec", "handoff", "acceptance_matrix", "commands_file", "runtime", "native_qa_root"):
        if k in data and (not isinstance(data[k], str) or not Path(data[k]).exists()):
            raise ValueError("Missing path: " + k)
    if not isinstance(data.get("references", []), list) or any(not isinstance(p, str) or not Path(p).is_file() for p in data.get("references", [])):
        raise ValueError("Invalid references")
    return data


def start_job(source, data, *, operation="submit"):
    source = Path(source).resolve(strict=True)
    if operation == "submit":
        data = validate(data)
    elif operation not in ("clarify", "approve"):
        raise ValueError("Invalid job operation")
    root = control(source)
    root.mkdir(parents=True, exist_ok=True)
    reconcile_jobs(root)
    lock = root / "local-service-active"
    try:
        lock.mkdir()
    except FileExistsError:
        active = read(lock / "job.json", {})
        if not active:
            raise ValueError("Submission is being initialized")
        status = job_status(source, active["id"])
        if status["state"] in ("starting", "running"):
            raise ValueError("Another onboarding job is active")
        (lock / "job.json").unlink(missing_ok=True)
        lock.rmdir()
        lock.mkdir()
    jid = uuid.uuid4().hex
    folder = root / "local-jobs" / jid
    record = {"id": jid, "operation": operation, "state": "starting", "created": time.time(), "source": str(source),
              "control": str(root)}
    write(folder / "request.json", {"operation": operation, "data": data})
    write(folder / "state.json", record)
    write(lock / "job.json", {"id": jid})
    try:
        proc = detached([sys.executable, "-B", str(ENTRY), "_worker", str(source), jid], folder / "worker.log")
        record["pid"] = proc.pid
        record["process_identity"] = process_identity(proc.pid)
    except Exception:
        record["state"] = "failed"
        write(folder / "state.json", record)
        (lock / "job.json").unlink(missing_ok=True)
        lock.rmdir()
        raise
    return record


def job_status(source, jid):
    if not isinstance(jid, str) or len(jid) != 32 or any(c not in "0123456789abcdef" for c in jid):
        raise ValueError("Invalid job id")
    folder = control(source) / "local-jobs" / jid
    r = read(folder / "state.json")
    if not r:
        raise ValueError("Unknown job")
    return r


def reconcile_jobs(root):
    """Reconcile dead owners outside the passive read path."""
    folder = root / "local-jobs"
    if not folder.exists():
        return []
    results = []
    for path in folder.glob("*/state.json"):
        r = read(path, {})
        if r.get("state") in ("starting", "running"):
            pid, identity = r.get("pid"), r.get("process_identity")
            owner = process_identity(pid) if pid else None
            child = process_identity(r.get("child_pid")) if r.get("child_pid") else None
            child_owned = child and child == r.get("child_identity")
            if (not owner or identity and owner != identity) and not child_owned and time.time() - r.get("created", 0) > 30:
                r.update(state="interrupted", finished=time.time(),
                         reconciliation="Inspect the saved plan and agency state before continuing")
                write(path, r)
        results.append(r)
    return sorted(results, key=lambda r: r.get("created", 0), reverse=True)[:200]


def observation(root):
    with _observation_lock:
        return dict(_observations.get(str(root), {}))


def refresh_observation(root):
    import engines
    import shutil
    jobs = reconcile_jobs(root)
    try:
        from service_web import settings_root
        selected_root = settings_root(root)
        readiness = engines.readiness(selected_root, "onboarding")
    except (OSError, ValueError, KeyError, RuntimeError):
        readiness = {"ready": False, "blocker": "Review the selected onboarding engine"}
    try:
        import engine_probe
        connections = engine_probe.reconcile(settings_root(root))
    except (OSError, ValueError, KeyError):
        connections = []
    infrastructure = {}
    from native_selection import selection_path
    location = read(selection_path(root), {}).get("root")
    if location:
        try:
            import sqlite3
            from native_qa.console import snapshot, reconcile
            reconcile(Path(location))
            infrastructure = snapshot(Path(location))
        except (OSError, ValueError, RuntimeError, sqlite3.Error):
            pass
    with _observation_lock:
        _observations[str(root)] = {"jobs": jobs, "readiness": readiness,
                                    "connections": connections, "infrastructure": infrastructure,
                                    "git_available": bool(shutil.which("git")),
                                    "observed": time.time()}


def monitor(root, stop):
    while not stop.is_set():
        try:
            refresh_observation(root)
        except (OSError, ValueError, KeyError):
            pass
        stop.wait(10)


def worker(source, jid):
    root = control(source)
    folder = root / "local-jobs" / jid
    r = read(folder / "state.json")
    request_data = read(folder / "request.json")
    operation = request_data.get("operation", "submit")
    data = request_data.get("data", request_data)
    r.update(state="running", pid=os.getpid(), process_identity=process_identity(os.getpid()))
    write(folder / "state.json", r)
    mode = data.get("mode", "adopt")
    workspace = source if mode == "adopt" else root
    profile = project_profile(root)
    if data.get("readiness_only") and data.get("continue_onboarding") and profile != root / "agency/profile/project.json":
        if profile.parent.name != "profile" or profile.parent.parent.name != "agency":
            raise ValueError("External profile has no compatible onboarding workspace")
        workspace = profile.parent.parent.parent
    argv = [sys.executable, "-B", str(ROOT / "tools/onboard.py"), "--workspace", str(workspace)]
    if operation in ("release-check", "qa-request"):
        argv = [sys.executable, "-B", str(ROOT / "supervisor/agency.py"),
                "--config", str(project_profile(root)), operation]
    elif operation in ("clarify", "approve"):
        argv = [sys.executable, "-B", str(ROOT / "tools/onboard.py"), "--workspace", str(root)]
        if operation == "clarify":
            argv.extend(["--continue-onboarding", "--clarification", data["answer"]])
        else:
            argv.extend(["--approve", data["sha256"]])
            runtime = read(root / "agency/runtime.json", {}).get("root")
            if runtime:
                argv.extend(["--runtime", runtime])
    elif data.get("continue_onboarding"):
        argv.extend(["--continue-onboarding", "--readiness-only" if data.get("readiness_only") else "--prepare-only"])
        for key, flag in (("native_qa_root", "--native-qa-root"), ("runtime", "--runtime"),
                          ("commands_file", "--commands-file")):
            if data.get(key):
                argv.extend([flag, data[key]])
    else:
        argv.extend(["--mode", mode, "--objective", data["objective"]])
        for key, flag in (("delegate", "--delegate"), ("prepare_only", "--prepare-only"), ("plan_only", "--plan-only"),
                          ("readiness_only", "--readiness-only"), ("opaque_tracked_secrets", "--opaque-tracked-secrets")):
            if data.get(key):
                argv.append(flag)
        for key, flag in (("spec", "--spec"), ("handoff", "--handoff"), ("acceptance_matrix", "--acceptance-matrix"),
                          ("native_qa_root", "--native-qa-root"), ("runtime", "--runtime"), ("commands_file", "--commands-file"),
                          ("target_platform", "--target-platform")):
            if data.get(key):
                argv.extend([flag, data[key]])
        for p in data.get("references", []):
            argv.extend(["--reference", p])
        if data.get("allowed_platforms"):
            argv.extend(["--allowed-platforms", *data["allowed_platforms"]])
    try:
        with (folder / "worker.log").open("ab") as log:
            child = subprocess.Popen(argv, cwd=source, stdin=subprocess.DEVNULL,
                                     stdout=log, stderr=subprocess.STDOUT)
            r["child_pid"] = child.pid
            r["child_identity"] = process_identity(child.pid)
            write(folder / "state.json", r)
            code = child.wait()
        r.update(state="completed" if code == 0 else "failed", exit_code=code)
        if data.get("readiness_only"):
            from onboarding_stages import profile_directory
            directory = profile_directory(workspace / "agency", project_profile(root))
            stage = read(directory / "onboarding-stages.json", {}).get("stages", {}).get("readiness", {})
            r["readiness"] = {"status": stage.get("status", "unknown"),
                              "identity": stage.get("identity"), "blockers": stage.get("blockers", []),
                              "recorded_at": stage.get("recorded_at")}
    except Exception as exc:
        r.update(state="failed", error=type(exc).__name__, exit_code=1)
    r["finished"] = time.time()
    write(folder / "state.json", r)
    lock = root / "local-service-active"
    if read(lock / "job.json", {}).get("id") == jid:
        (lock / "job.json").unlink(missing_ok=True)
        lock.rmdir()


def start_governance_job(source, operation):
    root = control(source)
    if not project_profile(root).is_file():
        raise ValueError("Prepare a profile before requesting governance checks")
    jid = uuid.uuid4().hex
    folder = root / "local-jobs" / jid
    record = {"id": jid, "operation": operation, "state": "starting", "created": time.time()}
    write(folder / "request.json", {"operation": operation, "data": {}})
    write(folder / "state.json", record)
    try:
        proc = detached([sys.executable, "-B", str(ENTRY), "_worker", str(source), jid], folder / "worker.log")
        return {**record, "pid": proc.pid}
    except OSError:
        write(folder / "state.json", {**record, "state": "failed", "finished": time.time()})
        raise


def status(source):
    root = control(source)
    jobs = root / "local-jobs"
    profile, config, intake, directory, runtime = profile_context(root)
    plan = directory / "plan.json"
    state = read(directory / "onboarding.json", {})
    approval = read(directory / "compiled/approval.json")
    state_dir = (profile.parent / config["state_dir"]).resolve() if config.get("state_dir") else None
    from native_selection import selection_path
    native = (config.get("native_qa") or {}).get("install_root")
    native = str((profile.parent / native).resolve()) if native else read(selection_path(root), {}).get("root")
    progress = None
    if profile.exists():
        try:
            result = subprocess.run([sys.executable, "-B", str(ROOT / "supervisor/agency.py"),
                "--config", str(profile), "status"], capture_output=True, text=True, timeout=15)
            if result.returncode == 0:
                progress = json.loads(result.stdout)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    import engine_settings
    from service_web import settings_root
    selected = engine_settings.read_settings(settings_root(root))["default"]["engine"]
    executable = {"codex": "codex", "claude": "claude", "opencode": "opencode", "copilot": "copilot"}[selected]
    prerequisites = [x for x, ok in (("Install Git", bool(__import__("shutil").which("git"))),
                ("Install and authenticate " + executable, bool(__import__("shutil").which(executable))),
                ("Use a Windows coordinator for supported native workflows", os.name == "nt"),
                ("Configure the pinned Windows runtime", bool(runtime and (Path(runtime) / "python.exe").is_file())),
                ("Configure a native VM installation", bool(native and (Path(native) / "capabilities.json").is_file()))) if not ok]
    return {"source": str(Path(source).resolve()), "control": str(root), "profile": str(profile) if profile.exists() else None,
            "plan": str(plan) if plan.exists() else None, "onboarding": state,
            "intake_plan": str(intake / "plan.json") if directory != intake else None,
            "plan_sha256": hashlib.sha256(plan.read_bytes()).hexdigest() if plan.exists() else None,
            "approval": approval, "approved_plan": config.get("approved_plan"),
            "state_directory": config.get("state_dir"), "progress": progress,
            "requirements_ledger": str(state_dir / "requirements.json") if state_dir and
                (state_dir / "requirements.json").exists() else None,
            "lifecycle_database": str(state_dir / "lifecycle.sqlite") if state_dir and
                (state_dir / "lifecycle.sqlite").exists() else None,
            "runtime": runtime, "native_installation": native,
            "native_readiness": "Verify selected role and current guest proof before execution",
            "source_root": config.get("source_root") or state.get("source"),
            "source_id": state.get("source_id"),
            "jobs": [job_status(source, p.name) for p in sorted(jobs.iterdir()) if p.is_dir()] if jobs.exists() else [],
            "prerequisites": prerequisites}


def lifecycle(source, action, data):
    root = control(source)
    profile = project_profile(root)
    if action in ("clarify", "approve"):
        active = read(root / "local-service-active/job.json", {})
        if active and job_status(source, active["id"])["state"] in ("starting", "running"):
            raise ValueError("Wait for the active onboarding job")
    if action == "clarify":
        if set(data) != {"answer"} or not isinstance(data["answer"], str) or not data["answer"]:
            raise ValueError("An answer is required")
        return start_job(source, data, operation="clarify")
    elif action == "approve":
        if set(data) != {"sha256"} or len(data["sha256"]) != 64 or any(c not in "0123456789abcdef" for c in data["sha256"]):
            raise ValueError("An exact plan SHA256 is required")
        return start_job(source, data, operation="approve")
    elif action in ("pause", "stop", "resume", "release-check", "qa-request"):
        if data:
            raise ValueError("Unexpected arguments")
        argv = [sys.executable, "-B", str(ROOT / "supervisor/agency.py"), "--config", str(profile), action]
        if action in ("release-check", "qa-request"):
            return start_governance_job(source, action)
        if action == "resume":
            if not profile.exists():
                raise ValueError("Prepare a profile before resuming")
            from native_qa.locking import try_lock
            lock = try_lock(root / "agency-launch.lock")
            if lock is None:
                raise ValueError("Coordinator launch is already being requested")
            try:
                prior = read(root / "agency-launch.json", {})
                if prior.get("identity") and process_identity(prior.get("pid")) == prior["identity"]:
                    config = read(profile)
                    state = (profile.parent / config["state_dir"]).resolve()
                    if read(state / "control.json", {}).get("signal", "run") != "run":
                        raise ValueError("Coordinator is still stopping; retry resume after it exits")
                    return {"started_pid": prior["pid"], "state": "running"}
                config = read(profile)
                state = (profile.parent / config["state_dir"]).resolve()
                owner_path = state / "agency.lock"
                if owner_path.exists():
                    owner = try_lock(owner_path)
                    if owner is None:
                        return {"state": "running"}
                    owner.close()
                argv[-1:] = ["serve", "--resume"]
                proc = detached(argv, root / "agency-service.log")
                write(root / "agency-launch.json", {"pid": proc.pid, "identity": process_identity(proc.pid)})
                return {"started_pid": proc.pid, "log": str(root / "agency-service.log")}
            finally:
                lock.close()
    else:
        raise ValueError("Unknown action")
    result = subprocess.run(argv, capture_output=True, text=True, timeout=120)
    return {"exit_code": result.returncode, "output": (result.stdout + result.stderr)[-16000:]}


def dispatch(source, action, data):
    if action == "ping" and not data:
        return {"service": "supervisor"}
    if action == "status" and not data:
        return status(source)
    if action == "submit":
        return start_job(source, data)
    if action == "job" and set(data) == {"id"}:
        return job_status(source, data["id"])
    return lifecycle(source, action, data)


def mutate_once(source, root, action, data, request_id):
    """Journal browser requests before dispatch. An interrupted request needs review."""
    import re
    from native_qa.locking import try_lock
    from engine_settings import RevisionConflict
    if not isinstance(request_id, str) or not re.fullmatch(r"[0-9a-f]{32}", request_id):
        raise ValueError("Invalid request identity")
    folder = root / "control-requests"
    folder.mkdir(parents=True, exist_ok=True)
    lock = try_lock(folder / "dispatch.lock")
    if lock is None:
        raise RevisionConflict("Another control operation is being applied")
    try:
        path = folder / (request_id + ".json")
        fingerprint = hashlib.sha256(json.dumps([action, data], sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        prior = read(path)
        if prior:
            if prior["fingerprint"] != fingerprint:
                raise RevisionConflict("Request identity was used with different arguments")
            if prior["state"] == "completed":
                return prior["result"]
            raise RevisionConflict("Previous request did not complete. Inspect current state before retrying")
        write(path, {"fingerprint": fingerprint, "state": "started", "action": action, "at": time.time()})
        from supervisor import service_web
        result = service_web.result_view(action, service_web.mutate(source, root, action, data))
        write(path, {"fingerprint": fingerprint, "state": "completed", "action": action,
                     "at": time.time(), "result": result})
        return result
    finally:
        lock.close()


def serve(source, print_operator_link=True):
    from native_qa.locking import try_lock
    root = control(source)
    root.mkdir(parents=True, exist_ok=True)
    lock = try_lock(root / "service.lock")
    if lock is None:
        raise ValueError("A service already owns this project")
    try:
        return _serve(source, print_operator_link)
    finally:
        lock.close()


def _serve(source, print_operator_link=True):
    root = control(source)
    root.mkdir(parents=True, exist_ok=True)
    endpoint = root / "local-endpoint.json"
    old = read(endpoint, {})
    if old.get("port") and old.get("token"):
        probe = http.client.HTTPConnection("127.0.0.1", old["port"], timeout=2)
        try:
            probe.request("POST", "/control", json.dumps({"action": "ping", "data": {}}),
                          {"Authorization": "Bearer " + old["token"]})
            response = probe.getresponse()
            if response.status == 200:
                raise ValueError("A service is already running for this project")
        except (OSError, http.client.HTTPException):
            pass
        finally:
            probe.close()
    token = secrets.token_urlsafe(32)
    browser_token = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    bootstrap_lock = threading.Lock()
    bootstrap = {}

    def operator_link(port):
        capability = secrets.token_urlsafe(32)
        with bootstrap_lock:
            bootstrap.clear()
            bootstrap[capability] = time.monotonic() + 600
        return f"http://127.0.0.1:{port}/#operator={capability}"


    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def trusted_host(self):
            return self.headers.get("Host") == "127.0.0.1:" + str(self.server.server_port)

        def reply(self, code, kind, body, cookie=False):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
            if cookie:
                self.send_header("Set-Cookie", "supervisor_session=" + browser_token + "; HttpOnly; SameSite=Strict; Path=/")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not self.trusted_host() or self.headers.get("Sec-Fetch-Site") == "cross-site":
                return self.reply(403, "text/plain", b"Local requests only")
            from supervisor import service_web
            try:
                asset = service_web.asset(self.path)
                if asset:
                    return self.reply(200, *asset)
                cookie = self.headers.get("Cookie", "")
                if not secrets.compare_digest(cookie, "supervisor_session=" + browser_token):
                    return self.reply(403, "text/plain", b"Open the dashboard first")
                if self.path == "/api/session":
                    return self.reply(200, "application/json", json.dumps({"csrf": csrf_token}).encode())
                body = json.dumps(service_web.get(source, root, self.path), ensure_ascii=False).encode()
                return self.reply(200, "application/json; charset=utf-8", body)
            except (ValueError, OSError, KeyError, TypeError, ImportError) as exc:
                from dashboard_data import text
                message = text(str(exc), 500) if isinstance(exc, ValueError) else "Project records are unavailable"
                return self.reply(400, "application/json", json.dumps({"error": message}).encode())

        def do_POST(self):
            host = self.headers.get("Host", "")
            origin = self.headers.get("Origin")
            expected = "127.0.0.1:" + str(self.server.server_port)
            if self.path == "/api/bootstrap":
                if host != expected or origin != "http://" + expected:
                    return self.send_error(403)
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 0 < size <= 1024:
                        raise ValueError()
                    cap = json.loads(self.rfile.read(size))["capability"]
                    with bootstrap_lock:
                        expires = bootstrap.pop(cap, 0)
                    if expires < time.monotonic():
                        return self.send_error(403)
                    return self.reply(200, "application/json", b'{"scope":"operator"}', cookie=True)
                except (ValueError, KeyError, TypeError):
                    return self.send_error(400)
            machine = secrets.compare_digest(self.headers.get("Authorization", ""), "Bearer " + token)
            browser = (self.path == "/api/control" and origin == "http://" + expected and
                       secrets.compare_digest(self.headers.get("Cookie", ""), "supervisor_session=" + browser_token) and
                       secrets.compare_digest(self.headers.get("X-Supervisor-CSRF", ""), csrf_token))
            if host != expected or (origin is not None and origin != "http://" + expected) or not (machine or browser):
                self.send_error(403)
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 65536 or self.path not in ("/control", "/api/control"):
                    raise ValueError("Invalid request")
                req = json.loads(self.rfile.read(size))
                if set(req) - {"action", "data", "request_id"} or not {"action", "data"} <= set(req) or not isinstance(req["data"], dict):
                    raise ValueError("Invalid request")
                if self.path == "/api/control":
                    from supervisor import service_web
                    if "request_id" in req:
                        result = mutate_once(source, root, req["action"], req["data"], req["request_id"])
                    else:
                        result = service_web.result_view(req["action"], service_web.mutate(source, root, req["action"], req["data"]))
                else:
                    if req["action"] == "operator-link" and not req["data"]:
                        result = {"url": operator_link(self.server.server_port)}
                    elif req["action"] in ("ping", "status", "job"):
                        result = dispatch(source, req["action"], req["data"])
                    else:
                        from supervisor import service_web
                        result = service_web.mutate(source, root, req["action"], req["data"])
                code = 200
            except (ValueError, OSError, KeyError, TypeError, ImportError, subprocess.SubprocessError) as exc:
                from engine_settings import RevisionConflict
                if isinstance(exc, RevisionConflict):
                    result, code = {"error": str(exc)}, 409
                else:
                    result, code = {"error": str(exc)}, 400
                if self.path == "/api/control":
                    from dashboard_data import text
                    result = {"error": text(result["error"], 500) if isinstance(exc, ValueError)
                              else "Operation could not be completed. Inspect the local service state."}
            body = json.dumps(result).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    stop_monitor = threading.Event()
    refresh_observation(root)
    monitor_thread = threading.Thread(target=monitor, args=(root, stop_monitor), daemon=True)
    monitor_thread.start()
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        write_endpoint(endpoint, {"port": server.server_port, "token": token, "pid": os.getpid()})
        print("Supervisor listening for", source, "\nUse tools/supervisor.py status --json", flush=True)
        if print_operator_link:
            print("Operator dashboard (single use, expires in 10 minutes):", operator_link(server.server_port), flush=True)
        try:
            server.serve_forever()
        finally:
            stop_monitor.set()
            if read(endpoint, {}).get("token") == token:
                endpoint.unlink(missing_ok=True)


def request(source, action, data):
    e = read(control(source) / "local-endpoint.json")
    if not e:
        raise ValueError("No local service. Start serve in the project folder")
    conn = http.client.HTTPConnection("127.0.0.1", e["port"], timeout=130)
    try:
        conn.request("POST", "/control", json.dumps({"action": action, "data": data}),
                     {"Authorization": "Bearer " + e["token"], "Content-Type": "application/json"})
        response = conn.getresponse()
        result = json.loads(response.read())
        if response.status != 200:
            raise ValueError(result.get("error", "Service request rejected"))
        return result
    finally:
        conn.close()


def main(command, argv):
    if command == "_worker":
        worker(Path(argv[0]), argv[1])
        return
    p = argparse.ArgumentParser(prog="supervisor.py " + command)
    p.add_argument("--workspace", type=Path, default=Path.cwd())
    p.add_argument("--json", action="store_true")
    if command == "serve":
        p.add_argument("--no-operator-link", action="store_true", help=argparse.SUPPRESS)
    if command == "submit":
        p.add_argument("--objective", required=True)
        p.add_argument("--mode", choices=("adopt", "brief", "guided"), default="adopt")
        for flag in ("delegate", "prepare-only", "plan-only", "readiness-only", "opaque-tracked-secrets", "continue-onboarding"):
            p.add_argument("--" + flag, action="store_true")
        for flag in ("spec", "handoff", "acceptance-matrix", "native-qa-root", "runtime", "commands-file"):
            p.add_argument("--" + flag, type=lambda v: str(Path(v).resolve()))
        p.add_argument("--reference", action="append", default=[], type=lambda v: str(Path(v).resolve()))
        p.add_argument("--target-platform", choices=("windows", "linux"))
        p.add_argument("--allowed-platforms", nargs="+", choices=("windows", "linux"))
    if command == "job":
        p.add_argument("--id", required=True)
    if command == "clarify":
        p.add_argument("--answer", required=True)
    if command == "approve":
        p.add_argument("--sha256", required=True)
    args = p.parse_args(argv)
    source = args.workspace.resolve()
    if command == "serve":
        serve(source, print_operator_link=not args.no_operator_link)
        return
    data = {}
    if command == "submit":
        data = {k: v for k, v in vars(args).items() if k not in ("workspace", "json", "reference") and v is not None}
        data["references"] = args.reference
    elif command == "job":
        data = {"id": args.id}
    elif command == "clarify":
        data = {"answer": args.answer}
    elif command == "approve":
        data = {"sha256": args.sha256}
    try:
        print(json.dumps(request(source, command, data), indent=2, ensure_ascii=False))
    except (ValueError, OSError, http.client.HTTPException) as exc:
        p.exit(1, str(exc) + "\n")
