"""Operator-owned native console. Manual guests never produce QA evidence."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager

from . import capacity, qemu
from .vm import verify_backing_chain, file_hash
from .locking import try_lock


def _root(root):
    return Path(root).resolve()


@contextmanager
def _db(root):
    root = _root(root)
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root / "console.sqlite", timeout=10)
    db.row_factory = sqlite3.Row
    db.executescript("""
      CREATE TABLE IF NOT EXISTS instances(id TEXT PRIMARY KEY, platform TEXT, version TEXT,
        memory INTEGER, state TEXT, retained INTEGER, updated REAL);
      CREATE TABLE IF NOT EXISTS versions(platform TEXT, version TEXT, registration TEXT,
        PRIMARY KEY(platform,version));
      CREATE TABLE IF NOT EXISTS selected(platform TEXT PRIMARY KEY, version TEXT);
      CREATE TABLE IF NOT EXISTS operations(id TEXT PRIMARY KEY, action TEXT, target TEXT,
        state TEXT, updated REAL, result TEXT);
      CREATE TABLE IF NOT EXISTS operation_requests(id TEXT PRIMARY KEY, payload TEXT);
      CREATE TABLE IF NOT EXISTS recipes(platform TEXT PRIMARY KEY, config TEXT);
    """)
    try:
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def _registry(root):
    path = _root(root) / "capabilities.json"
    if not path.is_file():
        return {}
    from .setup import registered_capabilities
    return registered_capabilities(root)


def reconcile(root):
    """Mark abandoned console operations without replaying external effects."""
    root = _root(root)
    if not (root / "console.sqlite").is_file():
        return
    lock = try_lock(root / "console.lock")
    if lock is None:
        return
    try:
        with _db(root) as db:
            db.execute("""UPDATE operations SET state='interrupted',updated=?,result=?
                          WHERE state='running' OR (state='queued' AND updated < ?)""",
                       (time.time(), json.dumps({"error": "Worker exited. Inspect owned VM state before retrying"}),
                        time.time() - 120))
            rows = [dict(row) for row in db.execute(
                "SELECT * FROM instances WHERE state IN ('booting','stopping')")]
        # The console lock excludes a live lifecycle worker. Reconcile only
        # instances whose recorded QEMU name and overlay can be verified.
        for row in rows:
            identity = row["id"]
            directory = root / "manual" / _identity(identity)
            try:
                state = json.loads((directory / "vm.json").read_text(encoding="utf-8"))
                disk = (directory / "guest.qcow2").resolve()
                if state.get("name") != "sqa-" + identity or Path(state["disk"]).resolve() != disk:
                    continue
                try:
                    status = qemu.qmp(state["qmp_port"], state["name"], disk, query="query-status")
                except (OSError, RuntimeError):
                    # A missing QMP endpoint alone does not establish exit.
                    _wait_exited(state, timeout=0)
                    capacity.release(identity, root)
                    with _db(root) as db:
                        db.execute("UPDATE instances SET state='off',retained=1,updated=? WHERE id=?",
                                   (time.time(), identity))
                    continue
                if status.get("status") == "running":
                    from .remote import Node
                    Node(state["endpoint"], row["platform"]).request("health", {}, timeout=5)
                    with _db(root) as db:
                        db.execute("UPDATE instances SET state='ready',updated=? WHERE id=?",
                                   (time.time(), identity))
            except (OSError, ValueError, KeyError, RuntimeError):
                # Unknown ownership or readiness keeps the reservation charged.
                continue
    finally:
        lock.close()


def _revision(root):
    path = _root(root) / "capabilities.json"
    h = hashlib.sha256(path.read_bytes() if path.is_file() else b"")
    sources = _root(root) / "console-sources.json"
    h.update(sources.read_bytes() if sources.is_file() else b"")
    db = _root(root) / "console.sqlite"
    tables = {name: [] for name in ("instances", "versions", "selected", "recipes")}
    if db.is_file():
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
            for table in tables:
                if conn.execute("SELECT 1 FROM sqlite_master WHERE name=?", (table,)).fetchone():
                    tables[table] = conn.execute("SELECT * FROM " + table + " ORDER BY 1,2").fetchall()
    h.update(json.dumps(tables, sort_keys=True).encode())
    return h.hexdigest()


def snapshot(root):
    root = _root(root)
    regs = _registry(root)
    images = []
    for platform in ("windows", "linux"):
        r = regs.get(platform)
        if r:
            images.append({"platform": platform, "version": r.get("template"),
                           "verified": bool(r.get("verified")), "build_role": (r.get("build_role") or {}).get("status", "unknown"),
                           "qa_role": (r.get("guest_job") or {}).get("status", "unknown"),
                           "selected": True, "backend": (r.get("vm") or {}).get("backend")})
    instances, jobs, recipes = [], [], {}
    dbpath = root / "console.sqlite"
    if dbpath.is_file():
        with closing(sqlite3.connect(dbpath.as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            for row in db.execute("SELECT * FROM instances"):
                item = dict(row)
                # Passive reads never contact QMP. The lifecycle worker records
                # readiness and confirmed exit; intermediate power is unknown.
                item["power"] = "off" if item["state"] == "off" else "unknown"
                item["observed_at"] = item["updated"]
                instances.append(item)
            jobs = [dict(r) for r in db.execute("SELECT * FROM operations ORDER BY updated DESC LIMIT 100")]
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='recipes'").fetchone():
                recipes = {r["platform"]: json.loads(r["config"]) for r in db.execute("SELECT * FROM recipes")}
            known = {(i["platform"], i["version"]) for i in images}
            for row in db.execute("SELECT platform,version,registration FROM versions"):
                if (row["platform"], row["version"]) not in known:
                    r = json.loads(row["registration"])
                    images.append({"platform": row["platform"], "version": row["version"],
                                   "verified": r.get("verified") is True, "selected": False})
    charged = []
    caproot = Path(os.environ.get("SUPERVISOR_NATIVE_CAPACITY_DIR", str(Path.home() / ".supervisor" / "native-capacity")))
    if (caproot / "capacity.sqlite").is_file():
        with closing(sqlite3.connect((caproot / "capacity.sqlite").resolve().as_uri() + "?mode=ro", uri=True)) as db:
            charged = db.execute("SELECT memory FROM reservations").fetchall()
    return {"revision": _revision(root), "installations": [{"platform": p, "registered": p in regs} for p in ("windows", "linux")],
            "capacity": {"active": len(charged), "memory_mb": sum(r[0] for r in charged),
                         "max_active": int(os.environ.get("SUPERVISOR_NATIVE_MAX_ACTIVE", "2")),
                         "max_memory_mb": int(os.environ.get("SUPERVISOR_NATIVE_MAX_MEMORY_MB", "8192"))},
            "instances": instances, "images": images, "jobs": jobs, "recipes": recipes,
            "sources": [{"id": k, "platform": v["platform"]} for k, v in _sources(root).items()]}


def _sources(root):
    """Only operator-listed managed exports are selectable. Never accept browser paths."""
    path = _root(root) / "console-sources.json"
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Invalid operator image source catalog")
    return {k: v for k, v in data.items()
            if isinstance(k, str) and k.isidentifier() and isinstance(v, dict)
            and v.get("platform") == "windows" and all(v.get(n) for n in
                ("managed_image", "qemu_root", "guest_python_zip", "guest_python_sha256"))}


def _recipe(root, payload):
    platform = payload.get("platform")
    if platform not in ("windows", "linux"):
        raise ValueError("Unsupported platform")
    timeout = payload.get("provision_timeout", 240)
    if type(timeout) is not int or not 60 <= timeout <= 900:
        raise ValueError("Provision timeout must be between 60 and 900 seconds")
    source = payload.get("source")
    if source is not None and (source not in _sources(root) or _sources(root)[source]["platform"] != platform):
        raise ValueError("Select an operator-approved source for this platform")
    reg = _registry(root).get(platform)
    return {"platform": platform, "source": source, "provision_timeout": timeout,
            "source_sha256": hashlib.sha256(json.dumps(_sources(root)[source], sort_keys=True).encode()).hexdigest()
                if source else None,
            "current": reg.get("template") if reg else None,
            "operation": "managed import and role refresh" if source else "role refresh",
            "base_rebuild": False, "ready": bool(source or reg),
            "prerequisite": None if source or reg else "Register a compatible managed image"}


def _save_recipe(root, payload):
    recipe = _recipe(root, payload)
    config = {k: recipe[k] for k in ("platform", "source", "source_sha256", "provision_timeout")}
    with _db(root) as db:
        db.execute("INSERT OR REPLACE INTO recipes VALUES (?,?)", (config["platform"], json.dumps(config)))
    return recipe


def _check_desired(root, recipe):
    """A saved desired source cannot silently resolve to a different export."""
    with _db(root) as db:
        row = db.execute("SELECT config FROM recipes WHERE platform=?", (recipe["platform"],)).fetchone()
    if row:
        desired = json.loads(row[0])
        for key in ("source", "provision_timeout", "source_sha256"):
            if key in desired and desired[key] != recipe[key]:
                raise ValueError("Image operation differs from the saved desired recipe: " + key)


def _identity(value):
    if not isinstance(value, str) or len(value) != 32 or any(c not in "0123456789abcdef" for c in value):
        raise ValueError("Invalid owned instance ID")
    return value


def _ready_registration(root, platform, version=None):
    from .setup import select_registration
    if platform not in ("windows", "linux"):
        raise ValueError("Only Windows and Linux are supported")
    reg = select_registration(root, platform)
    if version and version != reg.get("template"):
        raise ValueError("Selected version is not the compatible active registration")
    if not reg.get("vm", {}).get("qemu"):
        raise ValueError("Manual console currently requires a registered pinned QEMU backend")
    return reg


def _start(root, payload, request_id):
    platform = payload.get("platform")
    reg = _ready_registration(root, platform, payload.get("version"))
    memory = payload.get("memory_mb", 2048)
    if type(memory) is not int or not 256 <= memory <= 16384:
        raise ValueError("Invalid memory allocation")
    # A durable operation ID also identifies its manual instance. Retrying
    # the same request cannot allocate a second VM.
    identity = _identity(request_id)
    with _db(root) as db:
        previous = db.execute("SELECT state FROM instances WHERE id=?", (identity,)).fetchone()
    if previous:
        raise ValueError("Manual instance already exists; inspect its current state")
    vm = reg["vm"]
    base = Path(vm["disk"]).resolve(strict=True)
    if file_hash(base) != vm["sha256"]:
        raise ValueError("Registered template checksum differs")
    verify_backing_chain(vm.get("backing_chain", []))
    directory = root / "manual" / identity
    capacity.reserve(identity, root, memory, time.time() + 3600)
    with _db(root) as db:
        db.execute("INSERT INTO instances VALUES (?,?,?,?,?,?,?)",
                   (identity, platform, reg["template"], memory, "booting", 0, time.time()))
    directory.mkdir(parents=True)
    state = {"name": "sqa-" + identity}
    proc = qemu.launch(directory, state, vm, memory, directory / "vm.json", platform)
    from .remote import Node
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError("Owned VM exited during boot; inspect console state")
        try:
            Node(state["endpoint"], platform).request("health", {}, timeout=5)
            with _db(root) as db:
                db.execute("UPDATE instances SET state='ready',updated=? WHERE id=?", (time.time(), identity))
            return {"instance": identity, "state": "ready"}
        except (OSError, RuntimeError, ValueError):
            time.sleep(2)
    raise RuntimeError("Owned VM readiness timed out; reservation retained for explicit stop")


def _stop(root, payload, force=False):
    identity = _identity(payload.get("instance"))
    retain = payload.get("retain", True)
    if type(retain) is not bool:
        raise ValueError("Overlay retention must be a boolean")
    if force and payload.get("confirm") != identity:
        raise ValueError("Force stop requires confirmation of the exact instance ID")
    with _db(root) as db:
        row = db.execute("SELECT * FROM instances WHERE id=?", (identity,)).fetchone()
        if not row:
            raise ValueError("Unknown manual instance")
        row = dict(row)
        db.execute("UPDATE instances SET state='stopping',updated=? WHERE id=?", (time.time(), identity))
    directory = root / "manual" / identity
    state = json.loads((directory / "vm.json").read_text(encoding="utf-8"))
    if state.get("name") != "sqa-" + identity:
        raise ValueError("Manual VM ownership mismatch")
    port, name, disk = state["qmp_port"], state["name"], Path(state["disk"])
    if disk.resolve() != (directory / "guest.qcow2").resolve():
        raise ValueError("Manual disk ownership mismatch")
    if not force:
        try:
            qemu.qmp(port, name, disk, query="system_powerdown")
        except (OSError, RuntimeError):
            _wait_exited(state)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            try:
                status = qemu.qmp(port, name, disk, query="query-status")
                if status.get("status") == "shutdown":
                    break
            except (OSError, RuntimeError):
                break
            time.sleep(1)
        else:
            raise RuntimeError("Guest did not shut down; use explicit force stop if required")
    # Quit only after ownership verification. The overlay remains available for inspection.
    try:
        qemu.stop(state)
    except (OSError, RuntimeError):
        # QEMU may exit immediately after ACPI shutdown and close QMP before
        # quit can be issued. Release only after confirming process exit.
        _wait_exited(state)
    capacity.release(identity, root)
    with _db(root) as db:
        db.execute("UPDATE instances SET state='off',retained=?,updated=? WHERE id=?", (int(retain), time.time(), identity))
    return {"instance": identity, "state": "off", "overlay": "retained" if retain else "archived"}


def _wait_exited(state, timeout=30):
    import subprocess
    pid = state.get("pid")
    if type(pid) is not int or pid <= 0:
        raise ValueError("Missing owned QEMU process identity")
    deadline = time.monotonic() + timeout
    while True:
        if os.name == "nt":
            p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                "if (Get-Process -Id " + str(pid) + " -ErrorAction SilentlyContinue) { exit 1 }"],
                capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
            if p.returncode == 0:
                return
        else:
            try:
                child, _ = os.waitpid(pid, os.WNOHANG)
                if child:
                    return
            except ChildProcessError:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    return
        if time.monotonic() >= deadline:
            break
        time.sleep(0.5)
    raise RuntimeError("Owned QEMU exit is unverified; capacity remains reserved")


def _select(root, payload):
    """Select a retained, independently verified registration for future leases."""
    platform = payload.get("platform")
    if platform not in ("windows", "linux"):
        raise ValueError("Unsupported platform")
    from .setup import select_registration, compatible_registration, setup_parser, restore_request
    from . import image_activation
    lock = try_lock(root.parent / ("." + root.name + ".native-qa.lock"))
    if lock is None:
        raise ValueError("Native installation is being modified")
    try:
        image_activation.recover(root)
        current = _registry(root).get(platform)
        version = payload.get("version")
        with _db(root) as db:
            row = db.execute("SELECT registration FROM versions WHERE platform=? AND version=?",
                             (platform, version)).fetchone()
            selected = current if current and version == current.get("template") else json.loads(row[0]) if row else None
            if not selected:
                raise ValueError("Retained version lacks current compatible verified role proof")
            args = setup_parser().parse_args(["repair", "--root", str(root)])
            restore_request(args, selected)
            if not compatible_registration(root, platform, selected, args):
                raise ValueError("Retained version lacks current compatible verified role proof")
            if current:
                db.execute("INSERT OR REPLACE INTO versions VALUES (?,?,?)",
                           (platform, current["template"], json.dumps(current, sort_keys=True)))
            db.execute("INSERT OR REPLACE INTO versions VALUES (?,?,?)",
                       (platform, version, json.dumps(selected, sort_keys=True)))
        path = root / "capabilities.json"
        registry = json.loads(path.read_text(encoding="utf-8"))
        registry["registered"][platform] = selected
        if "requests" in registry:
            registry["requests"][platform] = {"inputs": selected["setup_inputs"],
                                               "request": selected.get("setup_request", {})}

        def verify():
            active = select_registration(root, platform)
            if active.get("template") != version:
                raise ValueError("Activated registration differs from selected version")

        image_activation.activate(root, registry, verify)
        with _db(root) as db:
            db.execute("INSERT OR REPLACE INTO selected VALUES (?,?)", (platform, version))
        return {"platform": platform, "version": version, "state": "selected"}
    finally:
        lock.close()


def _restart(root, payload):
    identity = _identity(payload.get("instance"))
    with _db(root) as db:
        row = db.execute("SELECT * FROM instances WHERE id=?", (identity,)).fetchone()
        if not row or row["state"] != "off" or not row["retained"]:
            raise ValueError("Restart requires a stopped retained manual instance")
        row = dict(row)
    vm = _ready_registration(root, row["platform"], row["version"])["vm"]
    if file_hash(vm["disk"]) != vm["sha256"]:
        raise ValueError("Registered template checksum differs")
    verify_backing_chain(vm.get("backing_chain", []))
    directory = root / "manual" / identity
    state = json.loads((directory / "vm.json").read_text(encoding="utf-8"))
    if state.get("name") != "sqa-" + identity or Path(state["disk"]).resolve() != (directory / "guest.qcow2").resolve():
        raise ValueError("Retained overlay ownership mismatch")
    capacity.reserve(identity, root, row["memory"], time.time() + 3600)
    with _db(root) as db:
        db.execute("UPDATE instances SET state='booting',updated=? WHERE id=?", (time.time(), identity))
    state = {"name": "sqa-" + identity}
    from .qemu_manual import launch_retained
    proc = launch_retained(directory, state, vm, row["memory"], directory / "vm.json", row["platform"])
    from .remote import Node
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError("Retained VM exited during boot")
        try:
            Node(state["endpoint"], row["platform"]).request("health", {}, timeout=5)
            with _db(root) as db:
                db.execute("UPDATE instances SET state='ready',updated=? WHERE id=?", (time.time(), identity))
            return {"instance": identity, "state": "ready", "overlay": "retained"}
        except (OSError, RuntimeError, ValueError):
            time.sleep(2)
    raise RuntimeError("Retained VM readiness timed out; reservation retained")


def _cancel_lease(root, payload):
    """Request cancellation through the native owner; never destroy an active agency VM."""
    from .manager import Manager
    from .contracts import identifier
    identity = identifier(payload.get("lease"))
    path = payload.get("manager")
    raise ValueError("Agency leases must be drained through their owning coordinator; use its pause/stop control")


def _repair(root, payload, job_id):
    """Refresh roles on a new overlay of the registered sealed image."""
    import subprocess
    import sys
    platform = payload.get("platform")
    if payload.get("source") is not None:
        raise ValueError("Role repair uses the current registered image; use import for a different source")
    recipe = _recipe(root, dict(payload, source=None))
    _check_desired(root, recipe)
    reg = _registry(root).get(platform)
    if platform not in ("windows", "linux") or not reg:
        raise ValueError("A registered desktop image is required")
    vm = reg["vm"]
    # Retain the previously verified registration before the setup command
    # changes the active pointer. Existing leases retain their own VM config.
    with _db(root) as db:
        db.execute("INSERT OR REPLACE INTO versions VALUES (?,?,?)",
                   (platform, reg["template"], json.dumps(reg, sort_keys=True)))
    request = reg.get("setup_request", {})
    if not vm.get("qemu") or not vm.get("disk") or not vm.get("sha256"):
        raise ValueError("A pinned QEMU image is required")
    if file_hash(vm["disk"]) != vm["sha256"]:
        raise ValueError("Registered image checksum differs")
    verify_backing_chain(vm.get("backing_chain", []))
    args = [sys.executable, "-B", str(Path(__file__).resolve().parents[2] / "tools/native_setup.py"),
            "repair", "--root", str(root), "--components", platform, "--vm-disk", vm["disk"],
            "--vm-sha256", vm["sha256"], "--qemu-root", vm["qemu"]["root"], "--authorize", "--accept-licenses"]
    with _db(root) as db:
        row = db.execute("SELECT config FROM recipes WHERE platform=?", (platform,)).fetchone()
    if row:
        args.extend(["--provision-timeout", str(json.loads(row[0])["provision_timeout"])])
    names = ("guest_python_zip", "guest_python_sha256") if platform == "windows" else (
        "guest_linux_tools", "guest_linux_tools_sha256")
    for name in names:
        if not request.get(name):
            raise ValueError("Registration lacks the pinned role input " + name)
        args.extend(["--" + name.replace("_", "-"), str(request[name])])
    _identity(job_id)
    logs = root / "console-logs"
    logs.mkdir(exist_ok=True)
    with (logs / (job_id + ".log")).open("wb") as out:
        completed = subprocess.run(args, stdout=out, stderr=subprocess.STDOUT, timeout=1800)
    if completed.returncode:
        raise RuntimeError("Native role repair failed; inspect the operator-owned setup log")
    from .setup import select_registration
    new = select_registration(root, platform)
    with _db(root) as db:
        db.execute("INSERT OR REPLACE INTO versions VALUES (?,?,?)",
                   (platform, new["template"], json.dumps(new, sort_keys=True)))
    return {"platform": platform, "version": new["template"], "state": "verified"}


def _import(root, payload, job_id):
    import subprocess
    import sys
    recipe = _recipe(root, payload)
    _check_desired(root, recipe)
    source = _sources(root).get(recipe["source"])
    if not source or recipe["platform"] != "windows":
        raise ValueError("Select an operator-approved Windows managed export")
    if not (root / ".supervisor-native-qa").is_file():
        raise ValueError("Select an existing managed installation")
    image = Path(source["managed_image"]).resolve(strict=True)
    runtime = Path(source["guest_python_zip"]).resolve(strict=True)
    if file_hash(runtime) != source["guest_python_sha256"]:
        raise ValueError("Pinned guest runtime checksum differs")
    # Native setup enforces the export checksum, enrollment identity, immutable
    # backing chain and independent proof before publishing a registration.
    args = [sys.executable, "-B", str(Path(__file__).resolve().parents[2] / "tools/native_setup.py"),
            "repair", "--root", str(root), "--components", "windows", "--managed-image", str(image),
            "--refresh-managed-role", "--qemu-root", source["qemu_root"], "--guest-python-zip", str(runtime),
            "--guest-python-sha256", source["guest_python_sha256"], "--provision-timeout",
            str(recipe["provision_timeout"]), "--authorize", "--accept-licenses"]
    current = _registry(root).get("windows")
    if current:
        with _db(root) as db:
            db.execute("INSERT OR REPLACE INTO versions VALUES (?,?,?)",
                       ("windows", current["template"], json.dumps(current, sort_keys=True)))
    _identity(job_id)
    logs = root / "console-logs"
    logs.mkdir(exist_ok=True)
    with (logs / (job_id + ".log")).open("wb") as out:
        result = subprocess.run(args, stdout=out, stderr=subprocess.STDOUT, timeout=1800)
    if result.returncode:
        raise RuntimeError("Managed import failed; inspect the private setup log. Different enrollment requires a separate installation")
    from .setup import select_registration
    reg = select_registration(root, "windows")
    with _db(root) as db:
        db.execute("INSERT OR REPLACE INTO versions VALUES (?,?,?)",
                   ("windows", reg["template"], json.dumps(reg, sort_keys=True)))
    return {"platform": "windows", "version": reg["template"], "state": "verified"}


def _run(root, action, payload, job_id, expected_revision=None):
    """Run a queued operation under the process-held installation lock."""
    root = _root(root)
    if not isinstance(payload, dict):
        raise ValueError("Invalid infrastructure payload")
    if action == "infra.image_preview":
        return _recipe(root, payload)
    if not isinstance(job_id, str) or not job_id:
        raise ValueError("Operation identity required")
    root.mkdir(parents=True, exist_ok=True)
    lock = try_lock(root / "console.lock")
    if lock is None:
        raise ValueError("Another infrastructure operation owns the console")
    try:
        if expected_revision != _revision(root):
            raise ValueError("Infrastructure revision changed; refresh before retrying")
        with _db(root) as db:
            # Holding the OS lock proves no previous console worker still owns
            # the operation. Never infer success or release VM capacity here.
            db.execute("""UPDATE operations SET state='interrupted',updated=?,result=?
                          WHERE state='running' AND id != ?""",
                       (time.time(), json.dumps({"error": "Worker exited; inspect owned VM state before retry"}), job_id))
            db.execute("""UPDATE operations SET state='interrupted',updated=?,result=?
                          WHERE state='queued' AND updated < ? AND id != ?""",
                       (time.time(), json.dumps({"error": "Worker did not start"}), time.time() - 60, job_id))
            old = db.execute("SELECT state,result FROM operations WHERE id=?", (job_id,)).fetchone()
            if not old or old["state"] != "queued":
                raise ValueError("Operation is not queued")
            db.execute("UPDATE operations SET state='running',updated=? WHERE id=?", (time.time(), job_id))
        try:
            if action == "infra.start":
                result = _start(root, payload, job_id)
            elif action == "infra.image_select":
                result = _select(root, payload)
            elif action == "infra.image_repair":
                result = _repair(root, payload, job_id)
            elif action == "infra.image_recipe":
                result = _save_recipe(root, payload)
            elif action == "infra.image_import":
                result = _import(root, payload, job_id)
            elif action == "infra.cancel_lease":
                result = _cancel_lease(root, payload)
            elif action == "infra.restart":
                result = _restart(root, payload)
            elif action in ("infra.stop", "infra.force_stop"):
                result = _stop(root, payload, action == "infra.force_stop")
            else:
                raise ValueError("Operation unavailable until an owned compatible target is configured")
        except Exception as exc:
            with _db(root) as db:
                db.execute("UPDATE operations SET state='failed',updated=?,result=? WHERE id=?",
                           (time.time(), json.dumps({"error": str(exc)[:500]}), job_id))
            raise
        with _db(root) as db:
            db.execute("UPDATE operations SET state='completed',updated=?,result=? WHERE id=?",
                       (time.time(), json.dumps(result), job_id))
        return result
    finally:
        lock.close()


def execute(root, action, payload, job_id, expected_revision=None):
    """Persist a typed request before launching its independent owned worker."""
    import subprocess
    import sys
    root = _root(root)
    _identity(job_id)
    if action == "infra.image_preview":
        if not isinstance(expected_revision, str) or expected_revision != _revision(root):
            raise ValueError("Infrastructure revision changed; refresh before retrying")
        return _run(root, action, payload, job_id, expected_revision)
    if action not in ("infra.start", "infra.stop", "infra.force_stop", "infra.restart",
                      "infra.image_select", "infra.image_repair", "infra.image_recipe",
                      "infra.image_import", "infra.cancel_lease"):
        raise ValueError("Unknown infrastructure operation")
    if not isinstance(payload, dict) or len(json.dumps(payload)) > 4096:
        raise ValueError("Invalid infrastructure request")
    with _db(root) as db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("""SELECT action,state,payload FROM operations
                            JOIN operation_requests USING(id) WHERE id=?""", (job_id,)).fetchone()
        if old:
            request = json.loads(old["payload"])
            if old["action"] != action or request != {"payload": payload, "revision": expected_revision}:
                raise ValueError("Operation identity is already bound to a different request")
            return {"job": job_id, "state": old["state"]}
        if not isinstance(expected_revision, str) or expected_revision != _revision(root):
            raise ValueError("Infrastructure revision changed; refresh before retrying")
        db.execute("INSERT INTO operations VALUES (?,?,?,?,?,?)",
                   (job_id, action, str(payload.get("instance", payload.get("platform", "")))[:128],
                    "queued", time.time(), "{}"))
        db.execute("INSERT INTO operation_requests VALUES (?,?)",
                   (job_id, json.dumps({"payload": payload, "revision": expected_revision})))
    try:
        import os
        flags = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS if os.name == "nt" else 0
        subprocess.Popen([sys.executable, "-B", "-m", "supervisor.native_qa.console", str(root), job_id],
                         cwd=Path(__file__).resolve().parents[2], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=flags, start_new_session=os.name != "nt")
    except OSError:
        with _db(root) as db:
            db.execute("UPDATE operations SET state='failed',updated=? WHERE id=?", (time.time(), job_id))
        raise
    return {"job": job_id, "state": "queued"}


def _worker(root, job_id):
    _identity(job_id)
    with _db(root) as db:
        row = db.execute("""SELECT action,payload FROM operations JOIN operation_requests USING(id)
                            WHERE id=? AND state='queued'""", (job_id,)).fetchone()
    if not row:
        return
    try:
        request = json.loads(row["payload"])
        _run(root, row["action"], request["payload"], job_id, request["revision"])
    except Exception as exc:
        with _db(root) as db:
            db.execute("""UPDATE operations SET state='failed',updated=?,result=?
                          WHERE id=? AND state IN ('queued','running')""",
                       (time.time(), json.dumps({"error": str(exc)[:500]}), job_id))


if __name__ == "__main__":
    import sys
    _worker(Path(sys.argv[1]), sys.argv[2])
