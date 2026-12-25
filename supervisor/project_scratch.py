"""Owned project QA scratch allocation and conservative disposal."""
import json
from functools import lru_cache
import os
from pathlib import Path
import re
import shutil
import uuid

import governance as gov
from inventory import verify_plain_tree

NAME = re.compile(r"project-worker-[a-z0-9_-]+-[a-f0-9]{32}\Z")


def ordinary(path):
    path = Path(path)
    if not path.is_absolute() or path.resolve(strict=True) != path:
        raise ValueError("Scratch paths must be canonical existing absolute paths")
    for part in (path, *path.parents):
        st = part.lstat()
        if part.is_symlink() or getattr(st, "st_file_attributes", 0) & 0x400:
            raise ValueError("Scratch path traverses a reparse point")
    if not path.is_dir():
        raise ValueError("Scratch root must be a directory")
    return path


@lru_cache(maxsize=1)
def _user_sid():
    import csv
    import subprocess
    whoami = Path(os.environ["SystemRoot"]) / "System32" / "whoami.exe"
    output = subprocess.check_output([str(whoami), "/user", "/fo", "csv", "/nh"], text=True,
                                     creationflags=subprocess.CREATE_NO_WINDOW)
    return next(csv.reader(output.splitlines()))[1]


def _owner_sid(path):
    import ctypes
    from ctypes import wintypes as w
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    adv.GetNamedSecurityInfoW.argtypes = [w.LPWSTR, w.DWORD, w.DWORD, ctypes.POINTER(w.LPVOID),
        w.LPVOID, w.LPVOID, w.LPVOID, ctypes.POINTER(w.LPVOID)]
    adv.GetNamedSecurityInfoW.restype = w.DWORD
    adv.ConvertSidToStringSidW.argtypes = [w.LPVOID, ctypes.POINTER(w.LPWSTR)]
    adv.ConvertSidToStringSidW.restype = w.BOOL
    kernel.LocalFree.argtypes = [w.HLOCAL]
    owner, descriptor, text = w.LPVOID(), w.LPVOID(), w.LPWSTR()
    result = adv.GetNamedSecurityInfoW(str(path), 1, 1, ctypes.byref(owner), None, None, None, ctypes.byref(descriptor))
    if result:
        raise ctypes.WinError(result)
    try:
        if not adv.ConvertSidToStringSidW(owner, ctypes.byref(text)):
            raise ctypes.WinError(ctypes.get_last_error())
        return text.value
    finally:
        if text:
            kernel.LocalFree(ctypes.cast(text, w.HLOCAL))
        kernel.LocalFree(descriptor)


def root_for(config):
    value = (config.get("project_qa") or {}).get("scratch_root")
    if not value:
        return None
    root = ordinary(Path(value))
    if os.name == "nt":
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(str(root.anchor)) != 3:
            raise ValueError("Scratch root must be on a local fixed drive")
        if root == Path(root.anchor) or root.is_relative_to(Path(os.environ["SystemRoot"]).resolve()):
            raise ValueError("Scratch root must be a dedicated non-system directory")
        if _owner_sid(root) != _user_sid():
            raise ValueError("Scratch root must be owned by the current operator")
    bounds = [config.get(k) for k in ("source_root", "state_dir", "ownership_lock_root")]
    bounds += (config.get("execution_worker") or {}).get("root"),
    bounds += [x.get("root") for x in (config.get("execution_worker") or {}).get("toolchains", [])]
    bounds += [x.get("path") for x in (config.get("project_qa") or {}).get("read_roots", [])]
    bounds += [x.get("path") for x in (config.get("project_qa") or {}).get("system_tools", [])]
    bounds += config.get("codex_read_roots", []) + config.get("reference_roots", [])
    bounds += [config.get("_config_path"), config.get("engine_settings_root")]
    bounds += [Path.home() / name for name in (".codex", ".ssh", ".aws", ".azure")]
    native = config.get("native_qa") or {}
    endpoints = list((native.get("nodes") or {}).values())
    for recipe in (native.get("builds") or {}).values():
        endpoints.append((recipe.get("remote") or {}).get("endpoint") or {})
        for vm in ((recipe.get("guest_build") or {}).get("vm") or {},
                   (recipe.get("deployment") or {}).get("config", {}).get("vm") or {}):
            endpoints.append(vm.get("guest") or {})
    for endpoint in endpoints:
        bounds.extend(Path(endpoint[key]).parent for key in ("ca", "cert", "key") if endpoint.get(key))
    suite = config.get("protected_suite") or {}
    bounds += [suite.get("root"), config.get("tasks_file"), config.get("requirements_file")]
    bounds += [x.get("cache") for x in config.get("locked_dependencies", [])]
    for item in bounds:
        if item:
            p = Path(item).resolve()
            if root.is_relative_to(p) or p.is_relative_to(root):
                raise ValueError("Scratch root overlaps protected resource: " + str(p))
    if shutil.disk_usage(root).free < 64 * 1024**2:
        raise ValueError("Scratch root needs at least 64 MiB free")
    return root


def allocate(config, evidence, stem):
    if not re.fullmatch(r"[a-z0-9_-]+", stem):
        raise ValueError("Invalid scratch stem")
    root = root_for(config)
    if root is None:
        path = evidence / ("project-worker-" + stem)
        path.mkdir(exist_ok=False)
        return path
    token = uuid.uuid4().hex
    path = root / ("project-worker-" + stem + "-" + token)
    journal = evidence / "scratch-ownership" / (token + ".json")
    record = dict(version=1, root=str(root), path=str(path), cycle=str(evidence.parent),
                  token=token, state="allocating")
    gov.atomic(journal, record)
    path.mkdir(exist_ok=False)
    st = path.stat()
    gov.atomic(journal, dict(record, state="owned", device=st.st_dev, inode=st.st_ino))
    return path


def owned(journal, config, evidence):
    record = json.loads(journal.read_text(encoding="utf-8"))
    root = root_for(config)
    path = Path(record["path"])
    token = record.get("token", "")
    if (record.get("version") != 1 or not root or record.get("root") != str(root)
            or record.get("cycle") != str(evidence.parent) or not re.fullmatch("[a-f0-9]{32}", token)
            or journal.name != token + ".json" or path.parent != root
            or not NAME.fullmatch(path.name) or not path.name.endswith("-" + token)
            or record.get("state") not in ("owned", "deleting", "removed")):
        raise ValueError("Invalid scratch ownership")
    if path.exists():
        ordinary(path)
        st = path.stat()
        if (st.st_dev, st.st_ino) != (record.get("device"), record.get("inode")):
            raise ValueError("Scratch identity changed")
    elif record["state"] == "owned":
        raise ValueError("Owned scratch is missing")
    return path, record


def dispose(journal, config, evidence):
    path, record = owned(journal, config, evidence)
    if record["state"] == "removed":
        return 0
    size = 0
    if path.exists():
        verify_plain_tree(path)
        # Artifact transfers remain available for evidence review.
        if any(p.is_file() for folder in ("artifact-input", "artifact-output")
               if (path / folder).is_dir() for p in (path / folder).rglob("*")):
            return 0
        size = sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
        gov.atomic(journal, dict(record, state="deleting"))
        shutil.rmtree(path)
    gov.atomic(journal, dict(record, state="removed", bytes=size))
    return size
