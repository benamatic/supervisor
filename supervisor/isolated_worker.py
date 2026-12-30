"""Windows AppContainer execution for candidate commands.

Only call with supervisor-created staging and scratch directories. This module
never grants access to the installation, source checkout, or credential stores.
Provision toolchains separately with read/execute access for the package SID
when required. Failure to create or verify the boundary stops execution.
"""
from __future__ import annotations

import contextlib
import csv
from contextlib import contextmanager
import ctypes
import os
from pathlib import Path
import subprocess
import time
import uuid
import json
import re

import governance as gov
from inventory import verify_plain_tree


# Python 3.13+ applies a private Windows ACL for mkdir(mode=0o700).
# Only inherit the owned scratch ACL for directories within that workspace.
_PYTHON_STARTUP = """import os
_mkdir = os.mkdir
_root = os.path.normcase(os.path.realpath(os.environ['SUPERVISOR_WORKER_SCRATCH']))
def _worker_mkdir(path, mode=0o777, *, dir_fd=None):
    if dir_fd is None and mode == 0o700:
        try:
            p = os.path.normcase(os.path.realpath(os.fsdecode(path)))
            inside = os.path.commonpath([_root, p]) == _root
        except (ValueError, TypeError, OSError):
            inside = False
        if inside:
            mode = 0o777
    return _mkdir(path, mode, dir_fd=dir_fd)
os.mkdir = _worker_mkdir
"""

def clean_environment(env, scratch, readonly=()):
    allowed = {"SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "PATH", "PATHEXT", "COMSPEC",
               "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA",
               "PROCESSOR_ARCHITECTURE", "INCLUDE", "LIB", "LIBPATH", "VCTOOLSINSTALLDIR",
               "VSINSTALLDIR", "WINDOWSSDKDIR", "RUSTC", "RUSTFLAGS", "CARGO_NET_OFFLINE",
               "CARGO_BUILD_JOBS", "PIP_CONFIG_FILE", "PIP_NO_INDEX",
               "PIP_DISABLE_PIP_VERSION_CHECK", "PYTHONDONTWRITEBYTECODE", "PYTHONNOUSERSITE",
               "DOTNET_SKIP_FIRST_TIME_EXPERIENCE", "DOTNET_GENERATE_ASPNET_CERTIFICATE",
               "DOTNET_CLI_TELEMETRY_OPTOUT", "DOTNET_ADD_GLOBAL_TOOLS_TO_PATH", "DOTNET_NOLOGO", "PYTEST_ADDOPTS",
               "PYTEST_DEBUG_TEMPROOT", "PSMODULEPATH"}
    allowed.update({"AGENCY_TASK_ID", "AGENCY_SOURCE_ID", "AGENCY_TREE_ID", "AGENCY_CANDIDATE_ID"})
    out = {k: str(v) for k, v in env.items() if k.upper() in allowed}
    out.update(TEMP=str(scratch), TMP=str(scratch), HOME=str(scratch), USERPROFILE=str(scratch),
               APPDATA=str(scratch), LOCALAPPDATA=str(scratch), DOTNET_CLI_HOME=str(scratch / "dotnet"),
               CARGO_HOME=str(scratch / "cargo"), NUGET_PACKAGES=str(scratch / "nuget"),
               PYTEST_DEBUG_TEMPROOT=str(scratch), SUPERVISOR_WORKER_SCRATCH=str(scratch), GIT_CONFIG_NOSYSTEM="1",
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull, GIT_OPTIONAL_LOCKS="0")
    if "PYTHONPATH" in env:
        paths = env["PYTHONPATH"].split(os.pathsep)
        roots = [scratch.resolve(), *(Path(p).resolve() for p in readonly)]
        if not all(p and any(Path(p).resolve().is_relative_to(root) for root in roots) for p in paths):
            raise ValueError("Worker Python paths must be inside scratch or pinned read roots")
        out["PYTHONPATH"] = os.pathsep.join(str(Path(p).resolve()) for p in paths)
    for k in ("CARGO_HOME", "NUGET_PACKAGES", "DOTNET_CLI_HOME", "PYTEST_DEBUG_TEMPROOT"):
        if k in env:
            path = Path(env[k]).resolve()
            if not path.is_relative_to(scratch.resolve()):
                raise ValueError("Worker cache paths must be inside scratch")
            out[k] = str(path)
    if "SUPERVISOR_PYTEST_CASES" in env:
        path = Path(env["SUPERVISOR_PYTEST_CASES"]).resolve()
        if path != scratch.resolve() / "supervisor-pytest-cases.json":
            raise ValueError("Pytest case output escaped worker scratch")
        out["SUPERVISOR_PYTEST_CASES"] = str(path)
    for key, name in (("AGENCY_ARTIFACT_INPUT", "artifact-input"), ("AGENCY_ARTIFACT_OUTPUT", "artifact-output")):
        if key in env:
            path = Path(env[key]).resolve(strict=True)
            if path != scratch.resolve() / name or not path.is_dir():
                raise ValueError("Worker artifact directory must be inside its scratch")
            out[key] = str(path)
    return out


def _acl(path, *args):
    exe = Path(os.environ["SystemRoot"]) / "System32" / "icacls.exe"
    try:
        subprocess.run([str(exe), str(path), *args], check=True, capture_output=True, timeout=120,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        step = args[0] if args else "operation"
        raise RuntimeError(f"Worker ACL {step} failed for {path} ({type(exc).__name__})") from exc


def pending(directory):
    folder = Path(directory) / "evidence" / "worker-boundaries"
    return [p for p in folder.glob("*.json")
            if json.loads(p.read_text(encoding="utf-8")).get("state") != "released"]


def verify_output_tree(root):
    """Reject worker-created links before the trusted parent reads any output."""
    verify_plain_tree(root)


def _session_id():
    from ctypes import wintypes as w
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.ProcessIdToSessionId.argtypes = [w.DWORD, ctypes.POINTER(w.DWORD)]
    kernel.ProcessIdToSessionId.restype = w.BOOL
    value = w.DWORD()
    if not kernel.ProcessIdToSessionId(os.getpid(), ctypes.byref(value)):
        raise ctypes.WinError(ctypes.get_last_error())
    return value.value


def _device_definitions(drive):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.QueryDosDeviceW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_ulong]
    kernel.QueryDosDeviceW.restype = ctypes.c_ulong
    buf = ctypes.create_unicode_buffer(32768)
    count = kernel.QueryDosDeviceW(drive, buf, len(buf))
    if not count:
        if ctypes.get_last_error() == 2:
            return []
        raise ctypes.WinError(ctypes.get_last_error())
    return [value for value in buf[:count].split("\0") if value]


def _define_device(drive, target, remove=False):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.DefineDosDeviceW.argtypes = [ctypes.c_ulong, ctypes.c_wchar_p, ctypes.c_wchar_p]
    kernel.DefineDosDeviceW.restype = ctypes.c_int
    # Raw target, no shell notification, exact target when removing.
    flags = 0x1 | 0x8 | (0x2 | 0x4 if remove else 0)
    if not kernel.DefineDosDeviceW(flags, drive, target):
        raise ctypes.WinError(ctypes.get_last_error())


def _mapping_target(root):
    return "\\??\\" + str(Path(root).resolve(strict=True))


def _release_mapping(mapping, *, strict):
    if mapping["session"] != _session_id():
        raise ValueError("Fixture drive belongs to a different Windows session")
    drive, target = mapping["drive"], mapping["target"]
    definitions = _device_definitions(drive)
    if target not in definitions:
        if strict:
            raise ValueError("Fixture drive identity changed")
        return
    _define_device(drive, target, remove=True)
    if target in _device_definitions(drive):
        raise RuntimeError("Fixture drive did not release")


def _plan_mapping(root):
    drive = next((letter + ":" for letter in "WVUTSRQP" if not _device_definitions(letter + ":")), None)
    if not drive:
        raise RuntimeError("No unused fixture drive is available")
    return {"drive": drive, "target": _mapping_target(root), "session": _session_id()}


@contextlib.contextmanager
def container(readonly, scratch, directory_metadata=(), fixture_root=None, boundary_dir=None):
    if os.name != "nt":
        raise RuntimeError("Candidate execution requires Windows AppContainer")
    from ctypes import wintypes as w
    user = ctypes.WinDLL("userenv", use_last_error=True)
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    user.CreateAppContainerProfile.argtypes = [w.LPCWSTR, w.LPCWSTR, w.LPCWSTR, w.LPVOID, w.DWORD,
                                               ctypes.POINTER(w.LPVOID)]
    user.CreateAppContainerProfile.restype = ctypes.c_long
    user.DeleteAppContainerProfile.argtypes = [w.LPCWSTR]
    user.DeleteAppContainerProfile.restype = ctypes.c_long
    adv.ConvertSidToStringSidW.argtypes = [w.LPVOID, ctypes.POINTER(w.LPWSTR)]
    adv.ConvertSidToStringSidW.restype = w.BOOL
    kernel.LocalFree.argtypes = [w.HLOCAL]
    adv.FreeSid.argtypes = [w.LPVOID]
    name = "SupervisorWorker." + uuid.uuid4().hex
    record_path = (Path(boundary_dir) if boundary_dir else scratch.parent / "worker-boundaries") / (name.split(".")[1] + ".json")
    record = {"version": 1, "name": name, "state": "creating", "sid": None, "pid": None,
              "scratch": str(scratch), "grants": [str(Path(p).resolve(strict=True)) for p in readonly] + [str(scratch)],
              "directory_grants": [str(Path(p).resolve(strict=True)) for p in directory_metadata]}
    gov.atomic(record_path, record)
    sid = w.LPVOID()
    hr = user.CreateAppContainerProfile(name, name, "Supervisor isolated worker", None, 0, ctypes.byref(sid))
    if hr < 0:
        raise RuntimeError(f"CreateAppContainerProfile failed 0x{hr & 0xffffffff:08x}")
    string = w.LPWSTR()
    granted = []
    metadata_granted = []
    mapping_created = False
    try:
        if not adv.ConvertSidToStringSidW(sid, ctypes.byref(string)):
            raise ctypes.WinError(ctypes.get_last_error())
        text = string.value
        record.update(state="granting", sid=text)
        gov.atomic(record_path, record)
        for path, permission in [(Path(p).resolve(strict=True), "(OI)(CI)RX") for p in readonly] + [(scratch, "(OI)(CI)M")]:
            granted.append(path)
            _acl(path, "/grant", "*" + text + ":" + permission)
        for path in directory_metadata:
            path = Path(path).resolve(strict=True)
            # Pytest stats the stage's parent while collecting. This grant does
            # not inherit to the parent directory's files or children.
            metadata_granted.append(path)
            _acl(path, "/grant", "*" + text + ":(RX)")
        # The supervisor's new scratch directory may inherit Modify without
        # WRITE_OWNER. Setting its integrity label requires that right.
        whoami = Path(os.environ["SystemRoot"]) / "System32/whoami.exe"
        identity = subprocess.check_output([str(whoami), "/user", "/fo", "csv", "/nh"], text=True,
                                           creationflags=subprocess.CREATE_NO_WINDOW)
        owner_sid = next(csv.reader(identity.splitlines()))[1]
        if not re.fullmatch(r"S-1-(?:\d+-)+\d+", owner_sid):
            raise ValueError("Cannot identify the scratch owner")
        _acl(scratch, "/grant", "*" + owner_sid + ":(F)")
        _acl(scratch, "/setintegritylevel", "(OI)(CI)L")
        # Windows redirects temporary paths into the package's private
        # directory. Create it with the scratch ACL before the child starts.
        (scratch / "Packages" / name.lower() / "AC" / "Temp").mkdir(parents=True, exist_ok=True)
        if fixture_root is not None:
            mapping = _plan_mapping(fixture_root)
            record["fixture_mapping"] = mapping
            gov.atomic(record_path, record)
            _define_device(mapping["drive"], mapping["target"])
            mapping_created = True
            if _device_definitions(mapping["drive"])[0] != mapping["target"]:
                raise RuntimeError("Fixture drive identity differs")
        record["state"] = "active"
        gov.atomic(record_path, record)
        yield sid, record_path, record
    finally:
        failures = []
        if mapping_created:
            try:
                _release_mapping(record["fixture_mapping"], strict=True)
            except Exception as exc:
                failures.append(str(exc))
        if not record.get("unsafe"):
            for path in reversed(granted):
                try:
                    _acl(path, "/remove:g", "*" + text, "/T", "/C")
                except Exception as exc:
                    failures.append(str(exc))
            for path in reversed(metadata_granted):
                try:
                    _acl(path, "/remove:g", "*" + text)
                except Exception as exc:
                    failures.append(str(exc))
        if string:
            kernel.LocalFree(ctypes.cast(string, w.HLOCAL))
        if sid:
            adv.FreeSid(sid)
        if record.get("unsafe"):
            record["state"] = "reconcile_required"
            gov.atomic(record_path, record)
            raise RuntimeError("Worker descendants require operator inspection")
        result = user.DeleteAppContainerProfile(name)
        if result < 0 or failures:
            record.update(state="reconcile_required", errors=failures, delete_result=result)
            gov.atomic(record_path, record)
            raise RuntimeError("AppContainer cleanup requires operator inspection")
        record["state"] = "released"
        gov.atomic(record_path, record)


def project_plan_for_scratch(scratch, cycle, config, *, reconciliation_runner_hashes=None):
    """Resolve the single plan named by the owned scratch allocation."""
    import project_runner
    import project_scratch
    evidence = cycle / "evidence"
    name = scratch.name.removeprefix("project-worker-")
    external_root = ((config or {}).get("project_qa") or {}).get("scratch_root")
    if external_root and scratch.parent == Path(external_root).resolve():
        token = name.rsplit("-", 1)[-1]
        owned, _ = project_scratch.owned(evidence / "scratch-ownership" / (token + ".json"), config, evidence)
        if owned != scratch:
            raise ValueError("External scratch ownership differs")
        name = name.removesuffix("-" + token)
    elif scratch.parent != evidence:
        raise ValueError("Invalid project scratch location")
    if not re.fullmatch(r"[a-z0-9_-]+", name):
        raise ValueError("Invalid project worker stem")
    name = re.sub(r"-call-[0-9]+$", "", name)
    if re.fullmatch(r"local-observation-[0-9]+", name):
        path = evidence / (name + "-plan.json")
    else:
        path = evidence / "project-qa-plan.json"
    if path.is_symlink() or not path.is_file():
        raise ValueError("Missing owning worker plan")
    plan = json.loads(path.read_text(encoding="utf-8"))
    if name != "readiness" and name not in plan.get("commands", {}):
        raise ValueError("Worker stem is absent from its owning plan")
    if plan.get("configuration_sha256") != project_runner.check_configuration(
            config, reconciliation_runner_hashes=reconciliation_runner_hashes):
        raise ValueError("Current configuration differs from the recorded worker plan")
    return path, plan


def approved_pytest_probe(scratch, cycle, plan):
    """Recognize only the exact trusted probe generated for this pytest worker."""
    import hashlib
    import stat
    from local_observation import pytest_args
    name = scratch.name.removeprefix("project-worker-")
    name = re.sub(r"-[a-f0-9]{32}$", "", name)
    name = re.sub(r"-call-[0-9]+$", "", name)
    if not re.fullmatch(r"local-observation-[0-9]+", name) or not plan.get("observation"):
        return None
    command = plan.get("commands", {}).get(name)
    if not command or pytest_args(command) is None:
        return None
    root = cycle / "evidence" / (name + ".pytest-probe")
    def ordinary(path):
        info = path.lstat()
        return not stat.S_ISLNK(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400
    try:
        if not ordinary(root) or not root.is_dir():
            raise ValueError("Invalid trusted pytest probe directory")
        files = list(root.iterdir())
        if (len(files) != 1 or not re.fullmatch(r"_supervisor_pytest_[a-f0-9]{32}\.py", files[0].name)
                or not ordinary(files[0]) or not files[0].is_file()):
            raise ValueError("Invalid trusted pytest probe contents")
        trusted = Path(__file__).with_name("pytest_case_probe.py")
        if hashlib.sha256(files[0].read_bytes()).digest() != hashlib.sha256(trusted.read_bytes()).digest():
            raise ValueError("Trusted pytest probe content differs")
    except FileNotFoundError:
        return None
    return root


def _load_worker_record(path, root):
    if (
        not path.is_relative_to(root / "runs")
        or path.parent.name != "worker-boundaries"
        or path.parent.parent.name != "evidence"
    ):
        raise ValueError("Invalid worker record location")
    cycle = path.parent.parent.parent
    record = json.loads(path.read_text(encoding="utf-8"))
    name = record.get("name", "")
    if (
        not re.fullmatch(r"SupervisorWorker\.[a-f0-9]{32}", name)
        or path.stem != name.split(".")[1]
        or record.get("version") != 1
        or record.get("state") == "released"
    ):
        raise ValueError("Invalid or already released worker record")
    return cycle, record, name


def _resolve_external_root(config, scratch, cycle, grants, project_scratch):
    external_root = ((config or {}).get("project_qa") or {}).get("scratch_root")
    external = bool(
        external_root
        and scratch.parent == Path(external_root).resolve()
        and re.fullmatch(r"project-worker-[a-z0-9_-]+-[a-f0-9]{32}", scratch.name)
    )
    # The owning project plan check below validates the external allocation
    # journal for the same scratch path before any ACL operation.
    project_scratch = project_scratch or external
    if (
        (
            scratch not in (cycle / "evidence" / "worker", cycle / "evidence" / "project-worker")
            and not project_scratch
        )
        or scratch not in grants
        or len(set(grants)) != len(grants)
    ):
        raise ValueError("Invalid worker scratch")
    return project_scratch


def _check_mapping(mapping, cycle):
    if mapping:
        if (
            not re.fullmatch(r"[P-W]:", mapping.get("drive", ""))
            or mapping.get("target") != _mapping_target(cycle)
            or mapping.get("session") != _session_id()
        ):
            raise ValueError("Invalid recorded fixture mapping")
        _release_mapping(mapping, strict=False)


def reconcile_record(path, state_root, toolchain_root=None, config=None):
    """Remove only a recorded package's grants after explicit operator acknowledgement."""
    if os.name != "nt":
        raise RuntimeError("Worker reconciliation requires Windows")
    from ctypes import wintypes as w
    root = Path(state_root).resolve(strict=True)
    path = Path(path).resolve(strict=True)
    cycle, record, name = _load_worker_record(path, root)
    scratch = Path(record["scratch"]).resolve(strict=True)
    grants = [Path(p).resolve(strict=True) for p in record["grants"]]
    directory_grants = [Path(p).resolve(strict=True) for p in record.get("directory_grants", [])]
    project_scratch = (scratch.parent == cycle / "evidence" and
                       re.fullmatch(r"project-worker-[a-z0-9_-]+", scratch.name))
    project_scratch = _resolve_external_root(config, scratch, cycle, grants, project_scratch)
    approved = set()
    if project_scratch and not config:
        raise ValueError("Project worker reconciliation requires its original configuration")
    if project_scratch:
        import project_runner
        from inventory import verify_inventory
        # The prior worker implementation is pinned only for reconciliation
        # of records created before probe-grant support. Other gate inputs
        # must still match the recorded plan exactly.
        previous_runner = {
            "isolated_worker.py": "fbd761c3fd3d0e567ea0f2d8bf8630954650ee2f516723ba835e542e8bc05951",
            "project_runner.py": "e5f2688668645e313e93076d6147bb838bf5f4b9aeef135a652f0fec4c6f7e7a",
            "local_observation.py": "bc4be4c4bf5d55b44cbcd17250f676290746e9e14c8be0d2fae67cbcefba5e84",
        }
        try:
            _, plan = project_plan_for_scratch(scratch, cycle, config)
        except ValueError as exc:
            if str(exc) != "Current configuration differs from the recorded worker plan":
                raise
            _, plan = project_plan_for_scratch(scratch, cycle, config,
                                               reconciliation_runner_hashes=previous_runner)
        approved.add(project_runner.runtime(config))
        approved.update(Path(t["root"]).resolve() for t in config["execution_worker"].get("toolchains", []))
        approved.update(project_runner.verified_read_roots(config, verifier=verify_inventory))
        probe = approved_pytest_probe(scratch, cycle, plan)
        if probe and probe in grants:
            approved.add(probe)
        if set(grants) != approved | {scratch}:
            raise ValueError("Recorded project grants differ from the approved configuration")

    def check_scratch_grant(grant, scratch, approved, cycle, root):
        if not (
            grant == scratch
            or grant in approved
            or grant in (cycle / "stage", cycle / "evidence" / "build", cycle / "worker-powershell")
            or grant.is_relative_to(Path(toolchain_root).resolve() if toolchain_root else root / "toolchains")
        ):
            raise ValueError("Worker grant is outside the approved locations")

    for grant in grants:
        check_scratch_grant(grant, scratch, approved, cycle, root)

    def validate_grants():
        if directory_grants not in ([], [cycle]) and not (
            project_scratch and directory_grants == [scratch.parent]
        ):
            raise ValueError("Worker directory grant is outside the approved location")
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
        k.OpenProcess.restype = w.HANDLE
        k.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
        k.WaitForSingleObject.restype = w.DWORD
        k.CloseHandle.argtypes = [w.HANDLE]
        pid = record.get("pid")
        if pid is not None:
            if type(pid) is not int or pid <= 0:
                raise ValueError("Invalid worker PID")
            handle = k.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
            if handle:
                try:
                    if k.WaitForSingleObject(handle, 0) != 0:
                        raise ValueError("Recorded worker PID is still present")
                finally:
                    k.CloseHandle(handle)
            elif ctypes.get_last_error() != 87:  # ERROR_INVALID_PARAMETER means absent
                raise ctypes.WinError(ctypes.get_last_error())
        return k

    k = validate_grants()
    mapping = record.get("fixture_mapping")
    _check_mapping(mapping, cycle)
    user = ctypes.WinDLL("userenv", use_last_error=True)
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    user.DeriveAppContainerSidFromAppContainerName.argtypes = [w.LPCWSTR, ctypes.POINTER(w.LPVOID)]
    user.DeriveAppContainerSidFromAppContainerName.restype = ctypes.c_long
    user.DeleteAppContainerProfile.argtypes = [w.LPCWSTR]
    user.DeleteAppContainerProfile.restype = ctypes.c_long
    adv.ConvertSidToStringSidW.argtypes = [w.LPVOID, ctypes.POINTER(w.LPWSTR)]
    adv.ConvertSidToStringSidW.restype = w.BOOL
    adv.FreeSid.argtypes = [w.LPVOID]
    k.LocalFree.argtypes = [w.HLOCAL]
    sid, string = w.LPVOID(), w.LPWSTR()
    hr = user.DeriveAppContainerSidFromAppContainerName(name, ctypes.byref(sid))
    if hr < 0:
        raise RuntimeError("Cannot derive recorded package SID")
    try:
        if not adv.ConvertSidToStringSidW(sid, ctypes.byref(string)):
            raise ctypes.WinError(ctypes.get_last_error())
        if record.get("sid") not in (None, string.value):
            raise ValueError("Worker SID mismatch")
        for grant in reversed(grants):
            _acl(grant, "/remove:g", "*" + string.value, "/T", "/C")
        for grant in directory_grants:
            _acl(grant, "/remove:g", "*" + string.value)
        hr = user.DeleteAppContainerProfile(name) & 0xffffffff
        if hr not in (0, 0x80070002, 0x80070003, 0x80070490):
            raise RuntimeError(f"Package cleanup failed 0x{hr:08x}")
    finally:
        if string:
            k.LocalFree(ctypes.cast(string, w.HLOCAL))
        adv.FreeSid(sid)
    record.update(state="released", reconciled_at=gov.utc())
    gov.atomic(path, record)


@contextmanager
def measured_container(readonly, scratch, directory_metadata, fixture_root, boundary_dir, metrics):
    started = time.monotonic()
    cleanup_started = None
    try:
        with container(readonly, scratch, directory_metadata, fixture_root, boundary_dir) as boundary:
            if metrics is not None:
                metrics["setup_seconds"] = metrics.get("setup_seconds", 0) + round(time.monotonic() - started, 3)
            try:
                yield boundary
            finally:
                cleanup_started = time.monotonic()
    finally:
        if metrics is not None and cleanup_started is not None:
            metrics["cleanup_seconds"] = metrics.get("cleanup_seconds", 0) + round(time.monotonic() - cleanup_started, 3)


def _validate_working_directory(writable_cwd, cwd, scratch, fixture_root):
    valid = (
        (cwd != scratch and cwd.is_relative_to(scratch))
        if writable_cwd
        else (scratch != cwd and not scratch.is_relative_to(cwd) and not cwd.is_relative_to(scratch))
    )
    if not scratch.is_dir() or not cwd.is_dir() or not valid or (writable_cwd and fixture_root is not None):
        raise ValueError("Invalid isolated worker workspace")


def _prepare_fixture(scratch, cwd, readonly, fixture_root):
    if fixture_root is not None:
        fixture_root = Path(fixture_root).resolve(strict=True)
        if (
            fixture_root != scratch.parent.parent
            or cwd != fixture_root / "stage"
            or fixture_root / "worker-powershell" not in [Path(p).resolve() for p in readonly]
        ):
            raise ValueError("Fixture mapping must be confined to its recorded run")
    if not readonly or any(Path(p).resolve() == scratch for p in readonly):
        raise ValueError("Invalid worker read grants")
    for path in [*readonly, scratch]:
        verify_plain_tree(path)
    return fixture_root


def run(argv, *, cwd, scratch, readonly, env, log, timeout=1800, directory_metadata=(), fixture_root=None,
        writable_cwd=False, metrics=None, boundary_dir=None, stderr_log=None):
    """Launch suspended, attach a non-breakaway job, and wait within a deadline."""
    started = time.monotonic()
    if os.name != "nt":
        raise RuntimeError("Candidate execution requires Windows AppContainer")
    from ctypes import wintypes as w
    import msvcrt
    from runner import k, checked, ExtendedLimits, StartupEx, ProcessInfo
    scratch = Path(scratch).resolve(strict=True)
    cwd = Path(cwd).resolve(strict=True)
    _validate_working_directory(writable_cwd, cwd, scratch, fixture_root)
    fixture_root = _prepare_fixture(scratch, cwd, readonly, fixture_root)

    class SecurityCapabilities(ctypes.Structure):
        _fields_ = [("AppContainerSid", w.LPVOID), ("Capabilities", w.LPVOID),
                    ("CapabilityCount", w.DWORD), ("Reserved", w.DWORD)]

    class Accounting(ctypes.Structure):
        _fields_ = [(name, ctypes.c_longlong) for name in ("UserTime", "KernelTime", "PeriodUserTime", "PeriodKernelTime")] + [
            (name, w.DWORD) for name in ("PageFaults", "TotalProcesses", "ActiveProcesses", "TerminatedProcesses")]

    for name, args, result in [
        ("InitializeProcThreadAttributeList", [w.LPVOID, w.DWORD, w.DWORD, ctypes.POINTER(ctypes.c_size_t)], w.BOOL),
        ("UpdateProcThreadAttribute", [w.LPVOID, w.DWORD, ctypes.c_size_t, w.LPVOID, ctypes.c_size_t,
                                       w.LPVOID, w.LPVOID], w.BOOL),
        ("DeleteProcThreadAttributeList", [w.LPVOID], None),
        ("CreateProcessW", [w.LPCWSTR, w.LPWSTR, w.LPVOID, w.LPVOID, w.BOOL, w.DWORD, w.LPVOID,
                            w.LPCWSTR, w.LPVOID, ctypes.POINTER(ProcessInfo)], w.BOOL),
        ("TerminateProcess", [w.HANDLE, w.UINT], w.BOOL),
        ("QueryInformationJobObject", [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD, w.LPVOID], w.BOOL),
        ("ResumeThread", [w.HANDLE], w.DWORD), ("WaitForSingleObject", [w.HANDLE, w.DWORD], w.DWORD),
        ("GetExitCodeProcess", [w.HANDLE, ctypes.POINTER(w.DWORD)], w.BOOL)]:
        fn = getattr(k, name)
        fn.argtypes, fn.restype = args, result

    def monitor_worker(Accounting, checked, k, job, deadline):
        while True:
            accounting = Accounting()
            checked(
                k.QueryInformationJobObject(job, 1, ctypes.byref(accounting), ctypes.sizeof(accounting), None)
            )
            if accounting.ActiveProcesses == 0:
                record["job_drained"] = True
                gov.atomic(record_path, record)
                break
            if time.monotonic() >= deadline:
                raise TimeoutError("Worker job did not drain")
            time.sleep(0.05)

    with (measured_container(readonly, scratch, directory_metadata, fixture_root, boundary_dir, metrics)
          as (sid, record_path, record), open(os.devnull, "rb") as stdin, Path(log).open("xb") as output,
          (Path(stderr_log).open("xb") if stderr_log is not None else contextlib.nullcontext()) as errors):
        command_started = time.monotonic()
        initial_bytes = os.fstat(output.fileno()).st_size
        deadline = started + timeout
        if command_started >= deadline:
            raise TimeoutError("Isolated worker setup exhausted its deadline")
        handles = [msvcrt.get_osfhandle(f.fileno()) for f in (stdin, output, errors) if f is not None]
        for handle in handles:
            os.set_handle_inheritable(handle, True)
        size = ctypes.c_size_t()
        k.InitializeProcThreadAttributeList(None, 3, 0, ctypes.byref(size))
        buf = ctypes.create_string_buffer(size.value)
        attrs = ctypes.cast(buf, w.LPVOID)
        initialized = False
        job = None
        assigned = False
        pi = ProcessInfo()
        try:
            checked(k.InitializeProcThreadAttributeList(attrs, 3, 0, ctypes.byref(size)))
            initialized = True
            caps = SecurityCapabilities(sid, None, 0, 0)
            inherited = (w.HANDLE * len(handles))(*handles)
            checked(k.UpdateProcThreadAttribute(attrs, 0, 0x00020009, ctypes.byref(caps), ctypes.sizeof(caps), None, None))
            checked(k.UpdateProcThreadAttribute(attrs, 0, 0x00020002, inherited, ctypes.sizeof(inherited), None, None))
            si = StartupEx()
            si.StartupInfo.cb = ctypes.sizeof(si)
            si.StartupInfo.dwFlags = 0x100
            si.StartupInfo.hStdInput, si.StartupInfo.hStdOutput, si.StartupInfo.hStdError = handles[0], handles[1], handles[-1]
            si.AttributeList = attrs
            job = checked(k.CreateJobObjectW(None, None))
            limits = ExtendedLimits()
            limits.Basic.Flags = 0x2000 | 0x8
            limits.Basic.ActiveLimit = 32
            checked(k.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)))
            jobs = (w.HANDLE * 1)(job)
            checked(k.UpdateProcThreadAttribute(attrs, 0, 0x0002000D, jobs, ctypes.sizeof(jobs), None, None))
            command = ctypes.create_unicode_buffer(subprocess.list2cmdline([str(a) for a in argv]))
            environment = clean_environment(env, scratch, readonly)
            # Child Python processes inherit the same scratch-only compatibility hook.
            if os.name == "nt":
                startup = scratch / "python-startup"
                startup.mkdir(exist_ok=True)
                (startup / "sitecustomize.py").write_text(_PYTHON_STARTUP, encoding="utf-8")
                existing = environment.get("PYTHONPATH")
                environment["PYTHONPATH"] = str(startup) + (os.pathsep + existing if existing else "")
            if fixture_root is not None:
                environment.update(SUPERVISOR_TEST_ROOT=str(fixture_root),
                                   SUPERVISOR_TEST_DRIVE=record["fixture_mapping"]["drive"])
            block = ctypes.create_unicode_buffer("\0".join(k + "=" + v for k, v in sorted(environment.items(), key=lambda kv: kv[0].upper())) + "\0\0")
            checked(k.CreateProcessW(str(Path(argv[0]).resolve(strict=True)), command, None, None, True,
                     0x00080000 | 0x00000400 | 0x00000004 | 0x08000000, block, str(cwd),
                     ctypes.byref(si), ctypes.byref(pi)))
            assigned = True
            record["pid"] = pi.dwProcessId
            gov.atomic(record_path, record)
            if k.ResumeThread(pi.hThread) == 0xffffffff:
                raise ctypes.WinError(ctypes.get_last_error())
            while k.WaitForSingleObject(pi.hProcess, 100) == 0x102:
                if time.monotonic() >= deadline:
                    output.flush()
                    record["timed_out"] = True
                    gov.atomic(record_path, record)
                    raise TimeoutError("Isolated worker timed out")
            code = w.DWORD()
            checked(k.GetExitCodeProcess(pi.hProcess, ctypes.byref(code)))
            if metrics is not None:
                metrics["command_seconds"] = metrics.get("command_seconds", 0) + round(time.monotonic() - command_started, 3)
            output.flush()
            # A command receipt survives interrupted teardown. It never grants
            # acceptance until the worker boundary and full proof are verified.
            import hashlib
            record["command_result"] = {"exit_code": code.value, "log": str(log),
                                        "appcontainer_capability_count": caps.CapabilityCount,
                                        "initial_bytes": initial_bytes, "final_bytes": os.fstat(output.fileno()).st_size,
                                        "log_sha256": hashlib.sha256(Path(log).read_bytes()).hexdigest(),
                                        "seconds": round(time.monotonic() - command_started, 3)}
            if errors is not None:
                record["command_result"]["stderr"] = {
                    "path": str(stderr_log), "sha256": hashlib.sha256(Path(stderr_log).read_bytes()).hexdigest()}
            gov.atomic(record_path, record)
            return code.value
        finally:
            if pi.hProcess and not assigned:
                k.TerminateProcess(pi.hProcess, 1)
            try:
                if job:
                    checked(k.TerminateJobObject(job, 1))
                    deadline = time.monotonic() + 10
                    monitor_worker(Accounting, checked, k, job, deadline)
            except Exception:
                record["unsafe"] = True
                gov.atomic(record_path, record)
                raise
            finally:
                if job:
                    k.CloseHandle(job)
                for handle in (pi.hThread, pi.hProcess):
                    if handle:
                        k.CloseHandle(handle)
                if initialized:
                    k.DeleteProcThreadAttributeList(attrs)
                for handle in handles:
                    os.set_handle_inheritable(handle, False)
