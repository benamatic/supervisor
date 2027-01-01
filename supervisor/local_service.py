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


LEGACY_NOTICE = ("This profile requires its compatible pinned v0.3.x release. "
                 "Use migrate-v03 to inspect and explicitly review a separate v2 conversion.")


def legacy_profile(root):
    profile = project_profile(root)
    if profile.is_file():
        config = read(profile, {})
        if config.get("profile_version") != 2:
            return profile, config
    return None


def require_current_profile(root):
    if legacy_profile(root):
        raise ValueError(LEGACY_NOTICE)


def compatibility_status(root):
    legacy = legacy_profile(root)
    if not legacy:
        return None
    profile, config = legacy
    state_path = config.get("state_dir")
    history = read((profile.parent / state_path).resolve() / "state.json", {}) if state_path else {}
    return {"status": "legacy_compatible", "legacy_status": history.get("status"),
            "profile": str(profile), "release_ready": False,
            "compatibility_notice": LEGACY_NOTICE, "reason": LEGACY_NOTICE}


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
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        # A Windows reader may briefly deny replacement. Retry only the
        # atomic move of these bytes, never the operation that produced them.
        for attempt in range(6):
            try:
                os.replace(tmp, path)
                return
            except PermissionError as exc:
                if getattr(exc, "winerror", None) not in (5, 32) or attempt == 5:
                    raise
                time.sleep(.05 * (attempt + 1))
    finally:
        tmp.unlink(missing_ok=True)


def write_endpoint(path, data):
    """Restrict the token file before writing any credential bytes."""
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex)
    try:
        with tmp.open("xb"):
            pass
        if os.name == "nt":
            user = subprocess.check_output(["whoami"], text=True, creationflags=subprocess.CREATE_NO_WINDOW).strip()
            subprocess.run(["icacls", str(tmp), "/inheritance:r", "/grant:r",
                            user + ":(F)", "*S-1-5-18:(F)"], check=True, creationflags=subprocess.CREATE_NO_WINDOW,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        else:
            tmp.chmod(0o600)
        tmp.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode("utf-8"))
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
    # A detached worker has no console for Git and other CLI children to inherit.
    # Give the process group a windowless console instead.
    opts = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
    with output.open("ab") as log:
        return subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, **opts)


SUBMISSION_PATHS = ("spec", "handoff", "acceptance_matrix", "runtime")


def _validate_source(data):
    if data.get("source") and data.get("location"):
        raise ValueError("Choose one project location")
    if not isinstance(data.get("references", []), list) or any(
        not isinstance(p, str) for p in data.get("references", [])
    ):
        raise ValueError("Invalid references")
    if not isinstance(data.get("attachments", []), list) or any(
        not isinstance(p, (str, dict)) for p in data.get("attachments", [])
    ):
        raise ValueError("Invalid attachments")


def validate(data):
    """One submission boundary for the direct CLI, service and dashboard."""
    allowed = set(SUBMISSION_PATHS) | {
        "project_name", "objective", "references", "attachments", "location", "source", "repository_ref",
        "session_handoff", "target_platform", "allowed_platforms", "editable_paths",
        "runtime_profile", "opaque_tracked_secrets", "intake_id", "independent_qa"}
    if not isinstance(data, dict) or set(data) - allowed:
        raise ValueError("Unknown submission fields")
    from supervisor.workspaces import name
    data = {**data, "project_name": name(data.get("project_name"))}
    if "runtime" in data:
        if "runtime_profile" in data:
            raise ValueError("Choose one runtime profile")
        data = {**data, "runtime_profile": data["runtime"]}
        del data["runtime"]
    if not isinstance(data.get("objective"), str) or not 0 < len(data["objective"].strip()) <= 32000:
        raise ValueError("A nonempty objective is required")
    if type(data.get("independent_qa", False)) is not bool:
        raise ValueError("Independent QA must be on or off")
    if type(data.get("opaque_tracked_secrets", False)) is not bool:
        raise ValueError("Tracked sensitive file authorization must be boolean")
    target = data.get("target_platform")
    platforms = data.get("allowed_platforms")
    if target not in (None, "windows", "linux", "any"):
        raise ValueError("Unsupported requested target")
    if platforms is not None and (not isinstance(platforms, list) or target not in platforms
                                  or any(v not in ("windows", "linux") for v in platforms)):
        raise ValueError("Allowed platforms must include the requested target")
    if "editable_paths" in data:
        from supervisor.project_scope import canonical_scope
        if not isinstance(data["editable_paths"], list) or not data["editable_paths"]:
            raise ValueError("Explicit editable scope must contain a path")
        data = {**data, "editable_paths": canonical_scope(data["editable_paths"])}
    for key in ("location", "source", "repository_ref", *SUBMISSION_PATHS, "session_handoff", "runtime_profile"):
        if key in data and (not isinstance(data[key], str) or not data[key]):
            raise ValueError("Invalid input: " + key)
    _validate_source(data)
    return data


def start_job(source, data, *, operation="submit"):
    source = Path(source).resolve(strict=True)
    if operation == "submit":
        from supervisor import onboarding_queue
        return onboarding_queue.enqueue(source, data)
    if operation not in ("clarify", "approve", "retry-review", "decision-options", "local-plan"):
        raise ValueError("Invalid job operation")
    from supervisor import onboarding_queue
    root = control(source)
    onboarding_queue.adopt(source, root)
    if onboarding_queue.active(root, data.get("intake_id")) != source:
        raise ValueError("Another workspace owns the active onboarding task")
    return _launch_job(source, data, operation=operation)


def _launch_job(source, data, *, operation="submit", jid=None):
    root = control(source)
    require_current_profile(root)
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
    jid = jid or uuid.uuid4().hex
    folder = root / "local-jobs" / jid
    record = {"id": jid, "operation": operation, "intake_id": data.get("intake_id"),
              "state": "starting", "created": time.time(), "source": str(source), "control": str(root)}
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
    if legacy_profile(root):
        with _observation_lock:
            _observations[str(root)] = {"jobs": [], "compatibility_notice": LEGACY_NOTICE,
                                       "observed": time.time()}
        return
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
            from supervisor import onboarding_queue
            onboarding_queue.pump(root)
        except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError):
            pass
        stop.wait(10)


def worker(source, jid):
    root = control(source)
    folder = root / "local-jobs" / jid
    r = read(folder / "state.json")
    request_data = read(folder / "request.json")
    operation = request_data.get("operation", "submit")
    data = request_data.get("data", request_data)
    if legacy_profile(root):
        r.update(state="failed", error=LEGACY_NOTICE, exit_code=1, finished=time.time())
        write(folder / "state.json", r)
        lock = root / "local-service-active"
        if read(lock / "job.json", {}).get("id") == jid:
            (lock / "job.json").unlink(missing_ok=True)
            lock.rmdir()
        return
    r.update(state="running", pid=os.getpid(), process_identity=process_identity(os.getpid()))
    write(folder / "state.json", r)
    if operation in ("submit", "clarify", "approve", "retry-review", "decision-options", "auto-plan", "local-plan"):
        from supervisor import project_intake
        try:
            if operation == "submit":
                r["intake"] = project_intake.submit(root, data)
            elif operation == "local-plan":
                r["intake"] = project_intake.request_local_plan(root, data["intake_id"], data["reviewed_sha256"])
            elif operation == "auto-plan":
                r["intake"] = project_intake.apply_defaults(root, data["intake_id"], data["reviewed_sha256"])
            elif operation == "decision-options":
                r["intake"] = project_intake.prepare_decisions(root, data["intake_id"], data["reviewed_sha256"])
            elif operation == "retry-review":
                r["intake"] = project_intake.retry_review(root, data["intake_id"], data["draft_sha256"])
            elif operation == "clarify":
                r["intake"] = project_intake.clarify(root, data.get("intake_id"), data["answer"], data.get("reviewed_sha256"))
            else:
                r["intake"] = project_intake.approve(root, data.get("intake_id"), data["sha256"], jid, runtime_profile=data.get("runtime_profile"))
                if r["intake"]["start_required"]:
                    r["launch"] = lifecycle(source, "resume", {})
            r.update(state="completed", exit_code=0)
        except Exception as exc:
            r.update(state="failed", error=str(exc), exit_code=1)
        r["finished"] = time.time()
        write(folder / "state.json", r)
        lock = root / "local-service-active"
        if read(lock / "job.json", {}).get("id") == jid:
            (lock / "job.json").unlink(missing_ok=True)
            lock.rmdir()
        return
    r.update(state="failed", error="This former QA or governance job is retired; "
             "the v2 coordinator commissions required QA automatically.", exit_code=1, finished=time.time())
    write(folder / "state.json", r)
    lock = root / "local-service-active"
    if read(lock / "job.json", {}).get("id") == jid:
        (lock / "job.json").unlink(missing_ok=True)
        lock.rmdir()


def _collect_prerequisites(executable, runtime, native):
    return [
        x
        for x, ok in (
            ("Install Git", bool(__import__("shutil").which("git"))),
            ("Install and authenticate " + executable, bool(__import__("shutil").which(executable))),
            ("Use a Windows coordinator for supported native workflows", os.name == "nt"),
            (
                "Configure the pinned Windows runtime",
                bool(runtime and (Path(runtime) / "python.exe").is_file()),
            ),
            (
                "Configure a native VM installation",
                bool(native and (Path(native) / "capabilities.json").is_file()),
            ),
        )
        if not ok
    ]


def status(source):
    root = control(source)
    compatibility = compatibility_status(root)
    if compatibility:
        return compatibility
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
    if config.get("profile_version") == 2:
        from supervisor.completion import project_status
        progress = project_status(config)
    elif profile.exists():
        try:
            result = subprocess.run([sys.executable, "-B", str(ROOT / "supervisor/agency.py"),
                "--config", str(profile), "status"], capture_output=True, text=True, timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if result.returncode == 0:
                progress = json.loads(result.stdout)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    import engine_settings
    from service_web import settings_root
    selected = engine_settings.read_settings(settings_root(root))["default"]["engine"]
    executable = {"codex": "codex", "claude": "claude", "opencode": "opencode", "copilot": "copilot"}[selected]
    prerequisites = _collect_prerequisites(executable, runtime, native)
    from supervisor import project_intake
    current_intake = project_intake.status(root)
    if current_intake:
        prerequisites = []

    def status_payload(current_intake, profile, config, progress, jobs):
        return {
            "intake": current_intake,
            "profile": str(profile),
            "source_root": config["source_root"],
            **progress,
            "progress": progress,
            "jobs": [job_status(source, p.name) for p in sorted(jobs.iterdir()) if p.is_dir()]
            if jobs.exists()
            else [],
        }

    if config.get("profile_version") == 2:
        return status_payload(current_intake, profile, config, progress, jobs)
    return {"intake": current_intake, "source": str(Path(source).resolve()), "control": str(root), "profile": str(profile) if profile.exists() else None,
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
            "source_root": config.get("source_root") or (current_intake or {}).get("source_root") or state.get("source"),
            "source_id": state.get("source_id"),
            "jobs": [job_status(source, p.name) for p in sorted(jobs.iterdir()) if p.is_dir()] if jobs.exists() else [],
            "prerequisites": prerequisites}


def blocker_response(value):
    """Accept only bounded nonsecret operator input; credentials use protected references."""
    fields = {"request_id", "blocker_id", "contract_sha256", "operation_id",
              "checkpoint_manifest_sha256", "candidate_manifest_sha256",
              "response_id", "answer_or_resource_ref"}
    if not isinstance(value, dict) or set(value) != fields:
        raise ValueError("An exact blocker response object is required")
    for key, item in value.items():
        if key == "candidate_manifest_sha256" and item is None:
            continue
        if not isinstance(item, str) or not item.strip() or len(item) > 4096:
            raise ValueError("Invalid blocker response field: " + key)
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    if len(raw) > 16384:
        raise ValueError("Blocker response is too large")
    tools = str(ROOT / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import adoption
    if adoption.evidence_text(raw) != raw.decode():
        raise ValueError("Use a protected resource reference; do not submit credentials")
    return raw


def _validate_intake_action(action, root, source):
    if action in ("clarify", "approve", "decision-options", "local-plan"):
        active = read(root / "local-service-active/job.json", {})
        if active and job_status(source, active["id"])["state"] in ("starting", "running"):
            raise ValueError("Wait for the active onboarding job")


def _pending_intake(current, action):
    return current and (
        current["phase"] == "clarification"
        if action == "decision-options"
        else current["phase"] == "review" and current.get("planning_only")
    )


def _validate_answer(data):
    if (
        set(data) - {"answer", "intake_id", "reviewed_sha256"}
        or not isinstance(data.get("answer"), str)
        or not data["answer"].strip()
    ):
        raise ValueError("An answer is required")


def _require_review(current, data, expected, RevisionConflict):
    if (current.get("phase") == "review" and data.get("reviewed_sha256") != expected) or (
        data.get("reviewed_sha256") and data["reviewed_sha256"] != expected
    ):
        raise RevisionConflict("Stale review correction; inspect the current review")


def _validate_approval(data):
    if (
        set(data) - {"sha256", "intake_id", "runtime_profile"}
        or not isinstance(data.get("sha256"), str)
        or len(data["sha256"]) != 64
        or any(c not in "0123456789abcdef" for c in data["sha256"])
    ):
        raise ValueError("An exact reviewed contract SHA256 is required")


def _verify_existing_file(path, raw):
    if path.exists():
        if path.read_bytes() != raw:
            raise ValueError("Blocker response identity changed")
    else:
        write_endpoint(path, raw)


def _resume_agency(root, action, profile, try_lock, argv):
    prior = read(root / "agency-launch.json", {})
    if prior.get("identity") and process_identity(prior.get("pid")) == prior["identity"]:
        if action == "qa-request":
            raise ValueError("Coordinator is already running; outstanding QA uses the same owned runtime")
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
            if action == "qa-request":
                raise ValueError("Coordinator ownership is active; outstanding QA cannot start concurrently")
            return {"state": "running"}
        owner.close()
    if action == "resume":
        argv[-1:] = ["serve", "--resume"]
    proc = detached(argv, root / "agency-service.log")
    write(
        root / "agency-launch.json",
        {"pid": proc.pid, "identity": process_identity(proc.pid), "operation": action},
    )
    return {"started_pid": proc.pid, "state": "starting", "log": str(root / "agency-service.log")}


def lifecycle(source, action, data):
    root = control(source)
    require_current_profile(root)
    profile = project_profile(root)
    _validate_intake_action(action, root, source)
    if action in ("decision-options", "local-plan"):
        from supervisor import project_intake
        current = project_intake.status(root)
        valid = _pending_intake(current, action)
        if (not valid or
                data != {"intake_id": current["intake_id"], "reviewed_sha256": current["current_review_sha256"]}):
            raise ValueError("Refresh the current review before continuing")
        return start_job(source, data, operation=action)
    if action == "clarify":
        _validate_answer(data)
        from supervisor import project_intake
        from engine_settings import RevisionConflict
        directory = project_intake.intake_dir(root, data.get("intake_id"))
        current = project_intake.cc.read_json(directory / "intake.json")
        expected = current.get("current_review_sha256")
        _require_review(current, data, expected, RevisionConflict)
        return start_job(source, data, operation="clarify")
    elif action == "approve":
        _validate_approval(data)
        from supervisor import project_intake
        directory = project_intake.intake_dir(root, data.get("intake_id"))
        current = project_intake.cc.read_json(directory / "intake.json")
        if current.get("current_review_sha256") != data["sha256"] or current.get("phase") not in ("review", "approved"):
            from engine_settings import RevisionConflict
            raise RevisionConflict("Stale approval; inspect the current review")
        if current["phase"] == "review" and project_intake.status(root).get("planning_only"):
            raise ValueError("Local execution is excluded. Request a local execution plan for fresh review.")
        if current["phase"] == "approved" and (directory / "profile/project.json").is_file():
            approved_profile = read(directory / "profile/project.json")
            if (Path(approved_profile["state_dir"]) / "state.json").is_file():
                result = project_intake.approve(root, directory.name, data["sha256"],
                                                runtime_profile=data.get("runtime_profile"))
                if result["start_required"]:
                    result["launch"] = lifecycle(source, "resume", {})
                return result
        return start_job(source, data, operation="approve")
    elif action == "resolve-blocker":
        if not profile.is_file():
            raise ValueError("Approve a project before resolving a blocker")
        raw = blocker_response(data)
        folder = root / "blocker-responses"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / (hashlib.sha256(raw).hexdigest() + ".json")
        _verify_existing_file(path, raw)
        argv = [sys.executable, "-B", str(ROOT / "supervisor/agency.py"), "--config",
                str(profile), "resolve-blocker", "--response-file", str(path)]
    elif action in ("pause", "stop", "resume", "release-check", "qa-request"):
        if data:
            raise ValueError("Unexpected arguments")
        argv = [sys.executable, "-B", str(ROOT / "supervisor/agency.py"), "--config", str(profile), action]
        if action == "release-check":
            if not profile.is_file():
                raise ValueError("Approve a project before checking release readiness")
            from supervisor.completion import project_status
            projection = project_status(read(profile))
            return {**projection, "exit_code": 0 if projection["release_ready"] else 1}
        if action in ("resume", "qa-request"):
            if not profile.exists():
                raise ValueError("Approve a project before requesting project execution")
            from native_qa.locking import try_lock
            lock = try_lock(root / "agency-launch.lock")
            if lock is None:
                raise ValueError("Coordinator launch is already being requested")
            try:
                return _resume_agency(root, action, profile, try_lock, argv)
            finally:
                lock.close()
    else:
        raise ValueError("Unknown action")
    result = subprocess.run(argv, capture_output=True, text=True, timeout=120,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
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
    if action == "qa-request" and data:
        raise ValueError("Unexpected arguments")
    if action in ("submit", "clarify", "decision-options", "approve", "local-plan", "pause", "resume", "stop", "release-check", "qa-request", "resolve-blocker",
                  "agency-lease-cancel", "qa-recovery", "owner-check", "settings", "provider-connections",
                  "connection-test", "catalog-refresh"):
        require_current_profile(root)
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
    from supervisor.workspaces import register
    register(source)
    from supervisor import onboarding_queue
    onboarding_queue.adopt(source, root)
    import engine_settings
    from service_web import previous_settings_root
    engine_settings.initialize(root, previous_settings_root(root))
    machine = root.parent / "_machine"
    machine.mkdir(exist_ok=True)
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

    def valid_session(cookie):
        from http.cookies import SimpleCookie, CookieError
        jar = SimpleCookie()
        try:
            jar.load(cookie or "")
            return cookie_name in jar and secrets.compare_digest(jar[cookie_name].value, browser_token)
        except (CookieError,TypeError):
            return False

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
                self.send_header("Set-Cookie", cookie_name + "=" + browser_token + "; HttpOnly; SameSite=Strict; Path=/")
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
                if not valid_session(cookie):
                    return self.reply(403, "text/plain", b"Open the dashboard first")
                if self.path == "/api/session":
                    return self.reply(200, "application/json", json.dumps({"csrf": csrf_token}).encode())
                if self.path.startswith("/api/intake-review?"):
                    from urllib.parse import parse_qs, urlsplit
                    from supervisor import project_intake
                    data = parse_qs(urlsplit(self.path).query)
                    owner = control(onboarding_queue.active(root, data["intake_id"][0])) if "queue" in data else root
                    report = project_intake.review(owner, data["intake_id"][0], data["sha256"][0])
                    return self.reply(200, "text/html; charset=utf-8", report)
                target = machine if self.path.split("?")[0] == "/api/infrastructure" else root
                body = json.dumps(service_web.get(None if target == machine else source, target, self.path), ensure_ascii=False).encode()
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
            machine_authenticated = secrets.compare_digest(self.headers.get("Authorization", ""), "Bearer " + token)

            def control_endpoint(origin, expected):
                return (
                    self.path
                    in (
                        "/api/control",
                        "/api/intake-attachment",
                        "/api/console",
                        "/api/browse",
                        "/api/workspace",
                    )
                    and origin == "http://" + expected
                    and valid_session(self.headers.get("Cookie"))
                    and secrets.compare_digest(self.headers.get("X-Supervisor-CSRF", ""), csrf_token)
                )

            browser = (control_endpoint(origin, expected))

            def foreign_origin(host, expected, origin, machine_authenticated, browser):
                return (
                    host != expected
                    or (origin is not None and origin != "http://" + expected)
                    or not (machine_authenticated or browser)
                )

            if foreign_origin(host, expected, origin, machine_authenticated, browser):
                self.send_error(403)
                return

            def check_upload_size(browser, size):
                if not browser or not 0 < size <= 128:
                    raise ValueError("Invalid workspace request")

            def check_submission_size(browser, size):
                if not browser or not 0 < size <= 128:
                    raise ValueError("Invalid location request")

            def check_browser_request(browser, size):
                if not browser or not 0 < size <= 1024:
                    raise ValueError("Invalid console session")

            def submit_intake(size, project_intake, unquote):
                if not 0 < size <= project_intake.MAX_ATTACHMENT:
                    raise ValueError("Attachment size exceeds limit")
                raw = self.rfile.read(size)
                if len(raw) != size:
                    raise ValueError("Incomplete attachment")
                draft = self.headers.get("X-Onboarding-Session")
                filename = unquote(self.headers.get("X-Attachment-Name", ""))
                attachment_id = (
                    onboarding_queue.upload(root, draft, filename, raw)
                    if draft
                    else project_intake.store_attachment(root, filename, raw)
                )
                return self.reply(
                    200, "application/json", json.dumps({"attachment_id": attachment_id}).encode()
                )

            def read_request(size):
                if not 0 < size <= 65536 or self.path not in ("/control", "/api/control"):
                    raise ValueError("Invalid request")
                req = json.loads(self.rfile.read(size))
                if (
                    set(req) - {"action", "data", "request_id", "queue"}
                    or not {"action", "data"} <= set(req)
                    or not isinstance(req["data"], dict)
                ):
                    raise ValueError("Invalid request")
                return req

            def dispatch_request(req, service_web):
                anchor, target = source, root
                if req["action"] in ("infrastructure", "infrastructure-installation"):
                    anchor, target = None, machine
                elif req["action"] in ("queue-submit", "queue-set-aside", "queue-auto"):
                    target = machine
                elif req["action"] in ("clarify", "approve", "decision-options", "local-plan") and req.pop(
                    "queue", False
                ):
                    anchor = onboarding_queue.active(root, req["data"]["intake_id"])
                    target = control(anchor)
                if "request_id" in req:
                    return mutate_once(anchor, target, req["action"], req["data"], req["request_id"])
                else:
                    return service_web.result_view(
                        req["action"], service_web.mutate(anchor, target, req["action"], req["data"])
                    )

            try:
                size = int(self.headers.get("Content-Length", "0"))
                if self.path == "/api/workspace":
                    from supervisor.workspaces import switch
                    check_upload_size(browser, size)
                    result = switch(root, json.loads(self.rfile.read(size))["id"])
                    return self.reply(200, "application/json",json.dumps(result).encode())
                if self.path == "/api/browse":
                    from supervisor.infrastructure import browse
                    check_submission_size(browser, size)
                    result = browse(json.loads(self.rfile.read(size))["kind"])
                    return self.reply(200, "application/json", json.dumps(result).encode())
                if self.path == "/api/console":
                    from supervisor import service_web
                    check_browser_request(browser, size)
                    try:
                        command = json.loads(self.rfile.read(size))
                        frame = service_web.console_request(root if command.get("agency") else machine, command)
                    except (RuntimeError, OSError) as exc:
                        raise ValueError("VM unavailable. Check power and retry.") from exc
                    if isinstance(frame,dict):
                        return self.reply(200, "application/json",json.dumps(frame).encode())
                    return self.reply(200, "image/png", frame) if frame else self.reply(204, "text/plain", b"")
                if self.path == "/api/intake-attachment":
                    from supervisor import project_intake
                    from urllib.parse import unquote
                    return submit_intake(size, project_intake, unquote)
                req = read_request(size)
                if self.path == "/api/control":
                    from supervisor import service_web
                    result = dispatch_request(req, service_web)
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

    # refresh_observation reconnects from the saved selection without booting guests.
    stop_monitor = threading.Event()
    refresh_observation(root)
    monitor_thread = threading.Thread(target=monitor, args=(root, stop_monitor), daemon=True)
    monitor_thread.start()
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        cookie_name = "supervisor_session_" + str(server.server_port)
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


def _dispatch_service_command(command, p):
    if command == "serve":
        p.add_argument("--no-operator-link", action="store_true", help=argparse.SUPPRESS)
    if command == "submit":
        p.add_argument("--name", "--project-name", dest="project_name", required=True)
        p.add_argument("--objective", required=True)
        p.add_argument("--location")
        p.add_argument("--source")
        p.add_argument("--repository-ref")
        p.add_argument("--editable-path", dest="editable_paths", action="append")
        p.add_argument("--attachment", action="append", default=[])
        p.add_argument("--independent-qa", action="store_true", help="Require independent verification before delivery")
        p.add_argument("--opaque-tracked-secrets", action="store_true")
        for flag in ("spec", "handoff", "acceptance-matrix", "runtime", "runtime-profile"):
            p.add_argument("--" + flag, type=lambda v: v if "://" in v else str(Path(v).resolve()))
        p.add_argument("--reference", action="append", default=[])
        p.add_argument("--target-platform", choices=("windows", "linux"))
        p.add_argument("--allowed-platforms", nargs="+", choices=("windows", "linux"))
    if command == "job":
        p.add_argument("--id", required=True)
    if command == "clarify":
        p.add_argument("--answer", required=True)
        p.add_argument("--intake-id")
        p.add_argument("--reviewed-sha256")
    if command == "approve":
        p.add_argument("--sha256", required=True)
        p.add_argument("--intake-id")
        p.add_argument("--runtime-profile")
    if command == "resolve-blocker":
        p.add_argument("--response-file", type=Path, required=True)


def main(command, argv):
    if command == "_worker":
        worker(Path(argv[0]), argv[1])
        return
    p = argparse.ArgumentParser(prog="supervisor.py " + command)
    p.add_argument("--workspace", type=Path, default=Path.cwd())
    p.add_argument("--json", action="store_true")
    _dispatch_service_command(command, p)
    args = p.parse_args(argv)
    source = args.workspace.resolve()
    if command == "serve":
        serve(source, print_operator_link=not args.no_operator_link)
        return
    data = {}
    if command == "submit":
        data = {k: v for k, v in vars(args).items() if k not in ("workspace", "json", "reference", "attachment") and v is not None}
        data["references"] = args.reference
        data["attachments"] = args.attachment
    elif command == "job":
        data = {"id": args.id}
    elif command == "clarify":
        data = {k: v for k, v in {"answer": args.answer, "intake_id": args.intake_id, "reviewed_sha256": args.reviewed_sha256}.items() if v is not None}
    elif command == "approve":
        data = {k: v for k, v in {"sha256": args.sha256, "intake_id": args.intake_id, "runtime_profile": args.runtime_profile}.items() if v is not None}
    elif command == "resolve-blocker":
        try:
            if args.response_file.stat().st_size > 16384:
                raise ValueError("Blocker response is too large")
            data = json.loads(args.response_file.read_text(encoding="utf-8-sig"))
            blocker_response(data)
        except (ValueError, OSError) as exc:
            p.exit(1, str(exc) + "\n")
    try:
        result = request(source, command, data)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        if command == "release-check" and "exit_code" in result:
            raise SystemExit(result["exit_code"])
        if command == "resolve-blocker" and result.get("exit_code"):
            raise SystemExit(result["exit_code"])
    except (ValueError, OSError, http.client.HTTPException) as exc:
        p.exit(1, str(exc) + "\n")
