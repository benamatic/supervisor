"""Machine inventory for the local operator. Discovery never runs a provider."""
import json
import os
from pathlib import Path
import subprocess
import sys

from supervisor import governance
from supervisor.native_selection import machine_dir, machine_selection, selection_path


def read(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}


def revision(root):
    path = selection_path(root)
    return governance.digest([str(path), read(path), read(machine_selection(root))])


def scope(root):
    return governance.digest(os.path.normcase(str(Path(root).resolve())))


def can_switch(root):
    current = selection_path(root)
    if current == machine_selection(root):
        return True
    agency = root / "agency"
    return (current == agency / "native-qa-install.json" and
            not any((root / name).exists() for name in
                    ("profile-binding.json", "agency/onboarding.json", "agency/profile/project.json",
                     "agency/current-intake.json")))


def inspect_installation(path):
    """Check file presence only. Readiness still verifies identity and exercises controls."""
    from native_qa.setup import registered_capabilities
    if not (path / ".supervisor-native-qa").is_file():
        return None
    regs = registered_capabilities(path)
    items = []
    for platform in ("windows", "linux"):
        if platform not in regs:
            continue
        vm = regs[platform].get("vm") or {}
        disk = vm.get("disk")
        paths = [disk] + [row.get("path") for row in vm.get("backing_chain", [])]
        missing = [value or "Unknown disk" for value in paths if not value or
                   not Path(value).is_absolute() or str(value).startswith(("\\\\", "//")) or
                   not Path(value).is_file()]
        items.append(dict(platform=platform, disk=disk, missing=missing))
    from native_qa import sandbox_setup
    platforms = set(regs)
    if sandbox_setup.registration(path):
        platforms.add("sandbox")
    return dict(path=str(path), platforms=sorted(platforms), images=items)


def discover(source, root):
    base = machine_dir(root)
    paths = [base / "managed", root / "agency/managed-native", Path.home()/".supervisor/native-qa"]
    if root.parent.name == "projects":
        for known in root.parent.glob("*/agency/managed-native/.supervisor-native-qa"):
            paths.append(known.parent)
    for file in (machine_selection(root), selection_path(root)):
        value = read(file).get("root")
        if value:
            paths.append(Path(value))
    paths.extend(Path(p) for p in read(base / "locations.json").get("paths", []))
    # Older installations were commonly siblings of the control anchor.
    # Only inspect known marker locations, never recursively search products.
    if source:
        parent = Path(source).resolve().parent
        if parent != Path(parent.anchor):
            try:
                for p in sorted(parent.glob("supervisor-*"))[:400]:
                    if not p.is_symlink() and not getattr(p, "is_junction", lambda: False)():
                        paths.extend((p, p/"managed", p/"native", p/"provider-registration"))
            except OSError:
                pass
    results = []
    for path in dict.fromkeys(paths):
        try:
            if not path.is_absolute() or str(path).startswith(("\\\\", "//")):
                continue
            item = inspect_installation(path)
            if item and item["platforms"] and item not in results:
                results.append(item)
        except (ValueError, OSError, AttributeError, KeyError, TypeError):
            continue
    return results


def describe(source, root, *, scan=True):
    shared = machine_selection(root)
    return dict(default_root=str(machine_dir(root) / "managed"),
                shared_root=read(shared).get("root"), shared=selection_path(root) == shared,
                switchable=can_switch(root), selection_revision=revision(root),
                discovered=discover(source, root) if scan else [])


def auto_check(root, key=None, *, expected_path=None):
    """Remember consent for one exact shared template. Never boot a discovery result."""
    import uuid
    from native_qa import console, readiness, setup
    from native_qa.locking import try_lock
    shared = machine_selection(root)
    if selection_path(root) != shared or not shared.is_file():
        return
    lock = try_lock(machine_dir(root)/"selection.lock")
    if not lock:
        return
    with lock:
        location = read(shared).get("root")
        if not location:
            return
        path = Path(location)
        if expected_path is not None and path != expected_path:
            raise ValueError("The selected installation changed. Refresh before verifying.")
        consent = machine_dir(root)/"desktop-checks.json"
        allowed = read(consent)
        if not key and not allowed:
            return
        regs = setup.registered_capabilities(path)
        view = console.snapshot(path)
        if (any(j["state"] in ("queued", "running", "preparing") for j in view["jobs"])
                or any(m["state"] != "off" for m in view["instances"])):
            return
        for platform in ("linux", "windows"):
            if key and platform != key:
                continue
            reg = regs.get(platform, {})
            if not reg.get("managed_node") or not reg.get("vm", {}).get("qemu"):
                continue
            identity = governance.digest([str(path), platform, reg["template"]])
            if not key and identity not in allowed:
                continue
            version = setup.verification_identity(platform)
            status = readiness.inventory(path)[platform]
            if status["status"] == "ready":
                allowed[identity] = version
                governance.atomic(consent, allowed)
                continue
            if not key and allowed.get(identity) == version and status["status"] == "error":
                continue
            result = console.execute(path, "infra.check", {"platform":platform},
                                     uuid.uuid4().hex, view["revision"], owner=scope(root))
            allowed[identity] = version
            governance.atomic(consent, allowed)
            return result


def connect(root, data, source=None):
    data = dict(data)
    key = data.pop("verify", None)
    if key is not None and key not in ("windows", "linux"):
        raise ValueError("Choose a desktop platform.")
    result = _connect(root, data, source)
    if key:
        result["verification"] = auto_check(root, key, expected_path=Path(data["root"].strip()).resolve())
    return result


def _write_connections(current, shared, path, console):
    for file in {current, shared}:
        previous = read(file).get("root")
        if previous and Path(previous).is_dir() and Path(previous) != path:
            view = console.snapshot(Path(previous))
            if any(m["state"] != "off" or m["retained"] for m in view["instances"]) or any(
                job["state"] in ("queued", "running", "preparing") for job in view["jobs"]
            ):
                raise ValueError("Finish active tasks and release manual VMs before switching locations.")


def _validate_connection(create, info, path, shared, current):
    if (
        not create
        and not info["platforms"]
        and str(path) != read(shared).get("root")
        and str(path) != read(current).get("root")
    ):
        raise ValueError("No compatible registered providers here. Choose the original managed installation.")
    if (
        info["images"]
        and all(i["missing"] for i in info["images"])
        and set(info["platforms"]) <= {"linux", "windows"}
    ):
        raise ValueError("Missing image or backing disk. Restore the original chain or use clean media.")


def _connect(root, data, source):
    from engine_settings import RevisionConflict
    from native_qa.locking import try_lock
    from native_qa import console
    if (set(data) not in ({"root", "revision"}, {"root", "revision", "create"})
            or not isinstance(data["root"], str) or not data["root"].strip()
            or type(data.get("create", False)) is not bool):
        raise ValueError("Choose an existing installation or an empty dedicated folder.")
    base = machine_dir(root)
    base.mkdir(parents=True, exist_ok=True)
    lock = try_lock(base / "selection.lock")
    if not lock:
        raise RevisionConflict("Infrastructure selection is busy. Refresh and retry.")
    with lock:
        if data["revision"] != revision(root):
            raise RevisionConflict("The shared location changed. Refresh before reconnecting.")
        if not can_switch(root):
            raise ValueError("This project has a pinned installation. Use a fresh workspace.")
        current = selection_path(root)
        shared = machine_selection(root)
        create = data["root"] == "@managed" or data.get("create")
        path = base/"managed" if data["root"] == "@managed" else Path(data["root"].strip())
        if not path.is_absolute() or str(path).startswith(("\\\\", "//")):
            raise ValueError("Choose an absolute local directory.")
        path = path.resolve()
        if path in (Path(path.anchor), Path.home(), base, root) or (source and path == Path(source).resolve()):
            raise ValueError("Choose a dedicated infrastructure directory.")
        _write_connections(current, shared, path, console)
        if path.is_relative_to(root) and path not in (root/"agency/managed-native", base/"managed"):
            raise ValueError("Choose a dedicated directory outside workspace state.")
        marker = path/".supervisor-native-qa"
        if create and not marker.exists():
            if path.exists() and (not path.is_dir() or any(path.iterdir())):
                raise ValueError("Choose an empty folder. Existing files will not be overwritten.")
            path.mkdir(parents=True, exist_ok=True)
            with marker.open("x", encoding="utf8") as stream:
                stream.write("Supervisor native QA v1\n")
        if not marker.is_file() or marker.read_text(encoding="utf8").strip() != "Supervisor native QA v1":
            raise ValueError("Choose the managed folder containing .supervisor-native-qa, or create a new installation.")
        info = inspect_installation(path)
        _validate_connection(create, info, path, shared, current)
        catalog = base/"locations.json"
        paths = read(catalog).get("paths", [])
        governance.atomic(catalog, {"paths":list(dict.fromkeys([str(path)] + paths))[:64]})
        governance.atomic(shared, {"root":str(path)})
        if current != shared:
            governance.atomic(current, dict(read(current), use_machine=True))
        return {"state":"connected"}


def browse(kind):
    """A native picker returns only the operator's selection, never a directory listing."""
    if kind not in ("folder", "media", "tools", "browser"):
        raise ValueError("Unknown picker type")
    result = subprocess.run([sys.executable, "-I", "-B", str(Path(__file__).with_name("location_picker.py")), kind],
                            capture_output=True, timeout=300,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise ValueError("The local file picker is unavailable. Paste the full path instead.")
    return {"path":json.loads(result.stdout)}
