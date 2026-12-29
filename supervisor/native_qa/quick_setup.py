"""Parallel, target-owned preparation followed by exclusive registration."""
import json
from pathlib import Path
import time
from types import SimpleNamespace

from . import locations, readiness, setup
from .locking import try_lock

ACTIVE = ("queued", "preparing", "running")
TARGETS = ("qemu", "windows", "linux", "static_web", "web", "sandbox")


def validate(payload):
    key = payload.get("platform")
    if key=="sandbox" and set(payload)=={"platform","prefer"} and payload["prefer"] in ("sandbox","qemu"):
        return key
    if key in TARGETS[1:] and set(payload) == {"platform", "check"} and payload["check"] is True:
        return key
    if key not in TARGETS or set(payload) - {"platform", "authorize", "licenses", "evaluation", "install_docker"}:
        raise ValueError("Unknown setup target or option")
    if payload.get("authorize") is not True or payload.get("licenses") is not True:
        raise ValueError("Authorize this installation first")
    if key == "windows" and payload.get("evaluation") is not True:
        raise ValueError("Confirm Microsoft evaluation eligibility or use your own media.")
    return key


def wait_lock(path, timeout=7500):
    deadline = time.monotonic() + timeout
    while True:
        lock = try_lock(path)
        if lock:
            return lock
        if time.monotonic() >= deadline:
            raise RuntimeError("Timed out waiting for " + path.name)
        time.sleep(0.5)


def ensure_qemu(root, notify):
    with wait_lock(root / "qemu-tools.lock", 1250):
        notify("Checking QEMU tools", 5)
        default = locations.defaults()["qemu"]
        folder = locations.resolve("qemu", default) or locations.find("qemu")
        if not folder:
            notify("Installing QEMU with WinGet", 8)
            readiness.install_qemu(dict(platform="qemu", authorize=True, licenses=True, directory=str(default)))
            folder = locations.find("qemu")
        if not locations.resolve("qemu", folder):
            raise ValueError("QEMU tools unavailable. Choose a folder in Advanced.")
        locations.remember("qemu", folder)
        return str(folder)


def windows_base(root, payload, notify):
    from . import windows_base as windows
    notify("Checking Windows drivers and runtime", 37)
    virtio, _ = windows.resources(root)
    from .onboard_image import WINDOWS_HASH
    args = SimpleNamespace(windows_install_iso=Path(payload["media"]), windows_install_sha256=WINDOWS_HASH,
                           qemu_root=Path(payload["qemu"]), windows_image_index=payload["index"],
                           image_install_timeout=1800)
    notify("Checking Windows installation media", 42)
    base = windows.install_base(root, args, virtio, notify)
    payload.update(media=base["disk"], expected_base=base["sha256"])


def prepare(root, payload, notify):
    key = validate(payload)
    if key in ("windows", "linux", "qemu"):
        payload["qemu"] = ensure_qemu(root, notify)
        if key == "qemu":
            return payload
        from . import onboard_image
        notify("Preparing installation media", 12)
        if key == "linux" and not readiness.resources()["accelerated"]:
            payload["accel"] = "tcg"
        payload = onboard_image.prepare(root, payload, notify)
        if key == "windows" and Path(payload["media"]).suffix.lower() == ".iso":
            windows_base(root, payload, notify)
    return payload


def claim(root, job, key):
    from .console import _db
    with _db(root) as db:
        changed = db.execute("UPDATE operations SET state='preparing' WHERE id=? AND state='queued' AND target=?",
                             (job, key)).rowcount
        if not changed:
            raise ValueError("Setup was already claimed")


def finish(root, job, result):
    from .console import _db
    with _db(root) as db:
        db.execute("UPDATE operations SET state='completed', updated=?, result=? WHERE id=?",
                   (time.time(), json.dumps(result), job))


def run(root, payload, job):
    key = validate(payload)
    def notify(label, percent=None, **detail):
        readiness.progress(root, job, label, percent=percent, **detail)

    def transfer(name, count, total, remaining):
        notify("Downloading " + name, received=count, total=total, remaining=remaining)

    notify.transfer = transfer
    with wait_lock(root / ("prepare-" + key + ".lock"), 0):
        claim(root, job, key)
        if key=="sandbox":
            from . import sandbox_setup
            finish(root, job, sandbox_setup.run(root, payload, notify))
            return
        if payload.get("check"):
            notify("Waiting to check readiness", 5)
            with wait_lock(root / "console.lock"):
                notify("Checking provider", 20)
                finish(root, job, readiness.run(root, "infra.check", payload, job))
            return
        notify("Starting setup", 2)
        if key in setup.registered_capabilities(root):
            raise ValueError("Already installed. Check readiness instead.")
        prepared = prepare(root, dict(payload), notify)
        if key == "qemu":
            notify("QEMU tools ready", 100)
            finish(root, job, {"state":"installed"})
            return
        # Other targets may have published since admission. Never replace this
        # target, and keep all writes to the shared registry under its owner.
        notify("Waiting for registration", 60 if key in ("windows", "linux") else 10)
        with wait_lock(root / "console.lock"):
            if key in setup.registered_capabilities(root):
                raise ValueError("Registration changed during preparation. Refresh and check readiness.")
            result = readiness.run(root, "infra.setup", prepared, job)
            finish(root, job, result)


def recover(root, db):
    rows = db.execute("SELECT id,target FROM operations WHERE state='preparing'").fetchall()
    for row in rows:
        if row["target"] not in TARGETS:
            continue
        lock = try_lock(root / ("prepare-" + row["target"] + ".lock"))
        if lock:
            with lock:
                db.execute("UPDATE operations SET state='interrupted', updated=? WHERE id=? AND state='preparing'",
                           (time.time(), row["id"]))


def admit(db, action, payload):
    quick = action == "infra.quick"
    key = validate(payload) if quick else None
    for row in db.execute("SELECT action,target FROM operations WHERE state IN (?,?,?)", ACTIVE):
        if key == "qemu" and row["target"] in ("windows", "linux"):
            raise ValueError("Desktop setup is active. Wait before changing QEMU.")
        other = row["action"] == "infra.quick"
        if quick and other and key != row["target"]:
            continue
        if (quick or other) and action not in ("infra.stop", "infra.force_stop"):
            raise ValueError("Setup already active. Wait for the current operation to finish.")
