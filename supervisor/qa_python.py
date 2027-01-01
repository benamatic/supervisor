"""Offline Windows QA using Supervisor's CPython in a disposable AppContainer."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import zipfile

from supervisor import governance

# Runs only inside the worker. There is no expression language or verdict here.
DRIVER = b"""import importlib.util, json, pathlib, sys
name, cls, field, calls = sys.argv[1:]
sys.path.insert(0, str(pathlib.Path.cwd()))
spec = importlib.util.spec_from_file_location(name, pathlib.Path(name + '.py'))
module = importlib.util.module_from_spec(spec)
sys.modules[name] = module
spec.loader.exec_module(module)
instance = getattr(module, cls)()
for method, *args in json.loads(calls):
    getattr(instance, method)(*args)
print(getattr(instance, field))
"""
PREFIX = ["python", "-I", "-S", "-B", "-m", "supervisor_probe"]


def supported(cfg, contract):
    """Host eligibility before Engineering has produced a candidate."""
    return (os.name == "nt" and cfg.get("profile_version") == 2 and not cfg.get("execution_worker")
            and not cfg.get("toolchain_root") and not cfg.get("project_qa")
            and contract.get("authority", {}).get("local_execution") is True
            and contract["project"].get("qa_policy") in ("verification_required", "final_with_disclosed_gaps")
            and sys.implementation.name == "cpython" and sys.maxsize > 2**32
            and Path(sys.executable).resolve() == Path(sys.base_prefix) / "python.exe")


def available(runtime):
    return supported(runtime.config, getattr(runtime, "contract", {})) and any(
        name.lower().endswith(".py") for name in getattr(runtime, "files", {}))


def probe(argv):
    if argv[:len(PREFIX)] != PREFIX:
        return None
    if len(argv) != len(PREFIX) + 4:
        raise ValueError("Supply module, class, field and a JSON call list")
    module, cls, field, data = argv[-4:]
    calls = json.loads(data)
    if not isinstance(calls, list) or len(calls) > 128:
        raise ValueError("Use at most 128 public calls")
    names = [module, cls, field]
    for call in calls:
        if not isinstance(call, list) or not call or not all(isinstance(v, (str, float, int)) for v in call[1:]):
            raise ValueError("Use public methods with literal arguments")
        names.append(call[0])
    if not all(isinstance(name, str) and name.isidentifier() and not name.startswith("_") for name in names):
        raise ValueError("Probe only public Python names")
    if module.startswith("test_") or module.endswith("_test") or module in ("test", "tests"):
        raise ValueError("Use the product module")
    return module, cls, field, calls


def identity():
    from native_qa.windows_source import runtime_files
    return governance.digest([runtime_files(False), hashlib.sha256(DRIVER).hexdigest(), sys.version])


def _bundle(root, runtime):
    from native_qa.windows_source import runtime_files, checked
    from inventory import sha
    root.mkdir()
    base = Path(sys.base_prefix)
    version = f"python{sys.version_info.major}{sys.version_info.minor}.zip"
    with zipfile.ZipFile(root / version, "w") as archive:
        archive.writestr("supervisor_probe.py", DRIVER)
        for i, (name, digest) in enumerate(runtime_files(False).items()):
            if i % 32 == 0 and runtime.should_stop():
                raise TimeoutError("QA worker setup interrupted")
            raw = checked(base, name).read_bytes()
            if hashlib.sha256(raw).hexdigest() != digest:
                raise ValueError("Supervisor Python changed during staging")
            if name.startswith("Lib/"):
                archive.writestr(name[4:], raw)
            else:
                dest = root / name
                dest.parent.mkdir(exist_ok=True)
                dest.write_bytes(raw)
    return {p.relative_to(root).as_posix(): sha(p) for p in root.rglob("*") if p.is_file()}


def prepare(runtime):
    from project_scratch import ordinary
    from inventory import verify_inventory
    if not available(runtime):
        raise ValueError("No authorized local Python observer")
    if not hasattr(runtime, "_qa_python"):
        # Keep all grants on the isolated copy, never the installed interpreter.
        parent = ordinary(Path(runtime.config["state_dir"])) / "toolchains"
        parent.mkdir(exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="qa-", dir=ordinary(parent)))
        runtime._qa_python_work = work
        root, manifest = work / "python", work / "manifest.json"
        files = _bundle(root, runtime)
        raw = governance.canonical(files)
        manifest.write_bytes(raw)
        runtime._qa_python = root, manifest, hashlib.sha256(raw).hexdigest()
    return verify_inventory(*runtime._qa_python)


def release(runtime):
    """Dispose only this assignment's interpreter after all workers have released it."""
    work = getattr(runtime, "_qa_python_work", None)
    if work is None:
        return
    import shutil
    from isolated_worker import pending
    from project_scratch import ordinary
    from inventory import verify_plain_tree

    try:
        parent = ordinary(Path(runtime.config["state_dir"]) / "toolchains")
        if ordinary(work).parent != parent or not work.name.startswith("qa-") or pending(runtime.cycle):
            return
        verify_plain_tree(work)
        shutil.rmtree(work)
        del runtime._qa_python_work
        if hasattr(runtime, "_qa_python"):
            del runtime._qa_python
    except (OSError, ValueError):
        # Leave uncertain ownership or locked files for inspection.
        return
