"""Lease-owned loopback write-filter service. Never accepts guest commands."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

from . import contracts as c, capacity
from .build import sha
from .locking import try_lock
from .manager import Manager
from .bounded_nbd import open_reviewed_filter


def write_new(path, data):
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump(data, stream, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def live_authority(spec):
    root = Path(spec["manager_root"]).resolve(strict=True)
    lease_id = c.identifier(spec["lease_id"])
    manager = Manager(root, {}, readonly=True)
    lease = manager.lease(lease_id)
    quota = spec.get("plan", {}).get("kind") == "system_quota"
    states = ("recovery", "ready", "running") if quota else ("recovery",)
    if (lease["state"] not in states or lease["cancelled"] or lease["expires"] <= time.time()
            or not capacity.exclusive(lease_id, root)
            or c.digest([lease["config"], lease["candidate"], lease["expires"]]) != spec["lease_binding"]):
        raise ValueError("Bounded recovery lease authority changed")
    approval = Path(spec["approval_path"]).resolve(strict=True)
    if not approval.is_relative_to(root / "recovery-approvals") or sha(approval) != c.sha(spec["approval_sha256"]):
        raise ValueError("Bounded recovery approval differs")
    record = json.loads(approval.read_text(encoding="utf-8-sig"))
    contract = record.get("contract") or {}
    if (record.get("lease") != lease_id or record.get("candidate") != json.loads(lease["candidate"])
            or (not quota and contract.get("bounded_plan_sha256") != spec["plan_sha256"])):
        raise ValueError("Bounded plan is not approved for this lease")
    if quota:
        plan = spec["plan"]
        if (c.digest(plan) != spec["plan_sha256"] or plan["quota_bytes"] != contract.get("system_write_quota_bytes")
                or plan["size"] != contract.get("target_logical_bytes")
                or record.get("target", {}).get("path") != plan["target"]
                or record["target"]["identity"] != plan["target_identity"][:2]
                or plan["target"] != str(root / "vms" / lease_id / "guest.qcow2")):
            raise ValueError("System write quota differs from reviewed approval")
    lock = try_lock(root / "locks" / (lease_id + ".lock"))
    if lock is not None:
        lock.close()
        raise ValueError("Bounded recovery coordinator no longer owns the lease")


def start(spec, authorize):
    """Start one independently revalidated service after trusted approval."""
    authorize()
    root = Path(spec["manager_root"]).resolve(strict=True)
    lease_id = c.identifier(spec["lease_id"])
    manager = Manager(root, {}, readonly=True)
    lease = manager.lease(lease_id)
    spec = dict(spec, manager_root=str(root),
                lease_binding=c.digest([lease["config"], lease["candidate"], lease["expires"]]))
    live_authority(spec)
    folder = root / "recovery-data" / lease_id / "filter-services"
    folder.mkdir(parents=True, exist_ok=True)
    if folder.resolve(strict=True) != folder:
        raise ValueError("Filter service directory is linked")
    identity = uuid.uuid4().hex
    config_path, receipt_path = folder / (identity + ".json"), folder / (identity + ".ready.json")
    spec["receipt_path"] = str(receipt_path)
    write_new(config_path, spec)
    digest = sha(config_path)
    flags = (subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else 0
    process = subprocess.Popen([sys.executable, "-B", "-m", "native_qa.filter_service", str(config_path), digest],
        cwd=str(Path(__file__).resolve().parents[1]), stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags,
        start_new_session=os.name != "nt")
    deadline = time.monotonic() + min(3400, max(30, spec["deadline_seconds"]))
    try:
        while time.monotonic() < deadline and process.poll() is None:
            authorize()
            if receipt_path.exists():
                receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
                if receipt.get("pid") != process.pid or receipt.get("config_sha256") != digest:
                    raise ValueError("Bounded service receipt differs")
                if receipt.get("error"):
                    raise ValueError(receipt["error"])
                return {"url": receipt["url"], "receipt_path": str(receipt_path),
                        "receipt_sha256": sha(receipt_path), "plan_sha256": spec["plan_sha256"]}
            time.sleep(0.2)
        raise RuntimeError("Bounded recovery service failed or timed out")
    except BaseException:
        process.terminate()
        process.wait(timeout=10)
        raise


def start_quota(spec, authorize):
    """Derive a bounded system-boot plan from the exact reviewed approval."""
    from .recovery import immutable_identity, image_info
    from .extent_budget import allocation_bound
    from .write_quota import CLUSTER, MAX_BYTES
    import shutil
    authorize()
    root = Path(spec["manager_root"]).resolve(strict=True)
    target = root / "vms" / c.identifier(spec["lease_id"]) / "guest.qcow2"
    approval = Path(spec["approval_path"]).resolve(strict=True)
    if sha(approval) != c.sha(spec["approval_sha256"]):
        raise ValueError("System quota approval differs")
    contract = json.loads(approval.read_text(encoding="utf-8-sig"))["contract"]
    size, quota = contract["target_logical_bytes"], contract["system_write_quota_bytes"]
    if (type(quota) is not int or not 64 * 1024**2 <= quota <= MAX_BYTES
            or quota % CLUSTER or size % CLUSTER):
        raise ValueError("Invalid reviewed system write quota")
    image = Path(spec["image_tool"])
    if sha(image) != c.sha(spec["image_sha256"]):
        raise ValueError("System quota image tool differs")
    bound = allocation_bound(image, target, image_info(image, target))
    if bound["virtual_bytes"] != size or shutil.disk_usage(target.parent).free < (
            quota + bound["format_metadata_bytes"] + bound["host_headroom_bytes"]):
        raise ValueError("Insufficient host capacity for reviewed system quota")
    plan = {"kind": "system_quota", "target": str(target), "target_identity": immutable_identity(target),
            "size": size, "quota_bytes": quota}
    return start(dict(spec, plan=plan, plan_sha256=c.digest(plan)), authorize)


def validate_receipt(descriptor, target):
    if not isinstance(descriptor, dict) or set(descriptor) != {
            "url", "receipt_path", "receipt_sha256", "plan_sha256"}:
        raise ValueError("Invalid bounded transport receipt")
    path = Path(descriptor["receipt_path"]).resolve(strict=True)
    if sha(path) != c.sha(descriptor["receipt_sha256"]):
        raise ValueError("Bounded transport receipt checksum differs")
    receipt = json.loads(path.read_text(encoding="utf-8"))
    target = Path(target).resolve(strict=True)
    info = target.stat()
    if (receipt.get("target") != str(target)
            or receipt.get("target_identity") != [info.st_dev, info.st_ino]
            or receipt.get("url") != descriptor["url"]
            or receipt.get("plan_sha256") != c.sha(descriptor["plan_sha256"])
            or not descriptor["url"].startswith("nbd://127.0.0.1:")):
        raise ValueError("Bounded transport target differs")
    from . import qemu
    if qemu.exited(receipt["pid"]):
        raise ValueError("Owned bounded transport is no longer running")
    return receipt

def stop(descriptor, authorize):
    """Stop only the recorded service after its owned guest has stopped."""
    authorize()
    path = Path(descriptor["receipt_path"]).resolve(strict=True)
    if not path.name.endswith(".ready.json") or sha(path) != c.sha(descriptor["receipt_sha256"]):
        raise ValueError("Bounded stop receipt differs")
    receipt = json.loads(path.read_text(encoding="utf-8"))
    config = path.with_name(path.name.removesuffix(".ready.json") + ".json")
    if sha(config) != receipt.get("config_sha256"):
        raise ValueError("Bounded stop configuration differs")
    spec = json.loads(config.read_text(encoding="utf-8"))
    root = Path(spec["manager_root"]).resolve(strict=True)
    expected = root / "recovery-data" / c.identifier(spec["lease_id"]) / "filter-services"
    if (path.parent != expected or spec["receipt_path"] != str(path)
            or receipt.get("plan_sha256") != descriptor["plan_sha256"]
            or receipt.get("url") != descriptor["url"]):
        raise ValueError("Bounded stop ownership differs")
    from . import qemu
    target = root / "vms" / spec["lease_id"] / "guest.qcow2"
    if receipt["target"] != str(target):
        raise ValueError("Bounded stop target differs")
    stop_path = config.with_name(config.stem + ".stop.json")
    done_path = config.with_name(config.stem + ".done.json")
    if not done_path.exists():
        state = json.loads((target.parent / "vm.json").read_text(encoding="utf-8"))
        qemu.confirm_stopped(state)
    request = {"config_sha256": receipt["config_sha256"], "receipt_sha256": descriptor["receipt_sha256"],
               "pid": receipt["pid"]}
    if not done_path.exists() and not stop_path.exists():
        write_new(stop_path, request)
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        if done_path.exists():
            done = json.loads(done_path.read_text(encoding="utf-8"))
            if (done.get("closed") is not True or done.get("config_sha256") != receipt["config_sha256"]
                    or done.get("pid") != receipt["pid"]):
                raise ValueError("Bounded stop completion differs")
            if done.get("quota_exceeded") or done.get("service_failed"):
                raise ValueError("Bounded transport failed or system write quota was exceeded")
            return done
        time.sleep(0.2)
    raise RuntimeError("Bounded service stop requires reconciliation")


def verify_quota(descriptor):
    """Reject a live system boot whose durable quota was exceeded."""
    path = Path(descriptor["receipt_path"]).resolve(strict=True)
    if sha(path) != c.sha(descriptor["receipt_sha256"]):
        raise ValueError("System quota receipt checksum differs")
    receipt = json.loads(path.read_text(encoding="utf-8"))
    config = path.with_name(path.name.removesuffix(".ready.json") + ".json")
    if (sha(config) != receipt["config_sha256"] or receipt.get("kind") != "system_quota"
            or receipt.get("url") != descriptor["url"]
            or receipt.get("plan_sha256") != descriptor["plan_sha256"]):
        raise ValueError("System quota receipt differs")
    done = config.with_name(config.stem + ".done.json")
    if done.exists():
        status = json.loads(done.read_text(encoding="utf-8"))
        if (status.get("closed") is not True or status.get("config_sha256") != receipt["config_sha256"]
                or status.get("pid") != receipt["pid"] or status.get("quota_exceeded")
                or status.get("service_failed")):
            raise ValueError("System quota completion differs")
    else:
        validate_receipt(descriptor, receipt["target"])
    ledger = config.with_name(config.stem + ".quota.bin")
    with ledger.open("rb") as stream:
        if stream.read(1) != b"\0":
            raise ValueError("System write quota was exceeded")
    return True


def serve(path, expected_sha):
    path = Path(path).resolve(strict=True)
    if sha(path) != c.sha(expected_sha):
        raise ValueError("Bounded service configuration differs")
    spec = json.loads(path.read_text(encoding="utf-8"))
    root = Path(spec["manager_root"]).resolve(strict=True)
    expected_folder = root / "recovery-data" / c.identifier(spec["lease_id"]) / "filter-services"
    receipt_path = Path(spec["receipt_path"]).resolve()
    if path.parent != expected_folder or receipt_path.parent != expected_folder:
        raise ValueError("Bounded service storage differs")
    target = Path(spec["plan"]["target"]).resolve(strict=True)
    if target != root / "vms" / spec["lease_id"] / "guest.qcow2":
        raise ValueError("Bounded service target differs from the owned lease")
    service = None
    healthy = False
    quota = spec["plan"].get("kind") == "system_quota"
    try:
        def authorize():
            live_authority(spec)
        if quota:
            from .bounded_nbd import open_system_quota
            service = open_system_quota(spec["plan"], spec["plan_sha256"], spec["nbd_tool"],
                spec["nbd_sha256"], spec["image_tool"], spec["image_sha256"], authorize,
                path.with_name(path.stem + ".quota.bin"))
        else:
            service = open_reviewed_filter(spec["plan"], spec["plan_sha256"], spec["binding"],
                spec["nbd_tool"], spec["nbd_sha256"], spec["image_tool"], spec["image_sha256"],
                authorize, time.monotonic() + min(3400, max(30, spec["deadline_seconds"])))
        write_new(receipt_path, {"pid": os.getpid(), "config_sha256": expected_sha,
                  "target": str(target), "target_identity": [target.stat().st_dev, target.stat().st_ino],
                  "plan_sha256": spec["plan_sha256"], "kind": "system_quota" if quota else "bounded_restore",
                  "url": f"nbd://127.0.0.1:{service.port}/{service.name}"})
        # A quiet guest is legitimate. Monitor authority and the initial
        # connection separately rather than timing out an idle disk socket.
        started = time.monotonic()
        from .lease_budget import MAX_SECONDS
        deadline = started + min(MAX_SECONDS, max(30, spec["deadline_seconds"]))
        connected = False
        stop_path = path.with_name(path.stem + ".stop.json")
        while service.thread.is_alive():
            if stop_path.exists():
                request = json.loads(stop_path.read_text(encoding="utf-8"))
                if (request.get("config_sha256") != expected_sha or request.get("pid") != os.getpid()
                        or request.get("receipt_sha256") != sha(receipt_path)):
                    raise ValueError("Bounded stop request differs")
                break
            connected = connected or service.client is not None
            now = time.monotonic()
            if now >= deadline or (not connected and now - started >= 90):
                raise TimeoutError("Bounded recovery transport expired")
            live_authority(spec)
            service.thread.join(timeout=2)
        if service.error is not None:
            raise RuntimeError("Bounded transport ended with an I/O error")
        healthy = True
    except Exception as exc:
        if not receipt_path.exists():
            write_new(receipt_path, {"pid": os.getpid(), "config_sha256": expected_sha,
                                    "error": str(exc)[:1000]})
        raise
    finally:
        if service:
            service.close()
            if receipt_path.exists():
                done_path = path.with_name(path.stem + ".done.json")
                write_new(done_path, {"pid": os.getpid(), "config_sha256": expected_sha,
                                      "closed": True, "service_failed": not healthy,
                                      "quota_exceeded": bool(quota and service.quota.exceeded)})


if __name__ == "__main__":
    serve(sys.argv[1], sys.argv[2])
