"""Reviewed, candidate-built capture transport for an independent native check.

The independent observer must implement the product format's complete archive
verification. A transport seal alone never establishes product acceptance.
"""
import hashlib
import json
import os
import subprocess
import uuid
from pathlib import Path
import time

import approved_plan
import governance as gov
from . import contracts as c, guest_jobs, media, archive_reader, capacity
from .build import Builds, sha
from .pinned_media import resolve as resolve_media
from .recovery import RecoveryOperation, immutable_identity


def _validate_resources(r, fields, check):
    if isinstance(r, dict) and "secondary" in r:
        fields.add("secondary")
    if isinstance(r, dict) and "hibernate_broker" in r:
        fields.add("hibernate_broker")
        if r["hibernate_broker"] is not True:
            raise ValueError("Invalid native hibernation broker approval")
    if any(str(rid).split(":")[0] == "SNAP-12" for rid in check.get("requirements", [])) and (
        not isinstance(r, dict) or "secondary" not in r
    ):
        raise ValueError("Native A/B acceptance requires both retained captures and restores")


def _invalid_layout(layout, relative, PurePosixPath):
    return (
        not isinstance(layout, dict)
        or set(layout) != {"path", "offset", "length", "parent_job", "child_job"}
        or relative(layout["path"]) == "."
        or PurePosixPath(layout["path"]).as_posix() != layout["path"]
        or type(layout["offset"]) is not int
        or type(layout["length"]) is not int
        or layout["offset"] < 0
    )


def _invalid_alignment(layout, r):
    return (
        layout["offset"] % 512
        or layout["length"] < 4096
        or layout["length"] % 512
        or layout["offset"] + layout["length"] > r["repository_bytes"]
        or c.identifier(layout["parent_job"]) == c.identifier(layout["child_job"])
    )


def _require_application(b):
    if (
        not any("{app}" in arg for arg in b["capture_job"]["argv"] + b["capture_job"].get("probe", []))
        or not b["restore_job"].get("probe")
        or any(b[name]["mode"] != "background" for name in ("seed_job", "mutate_job"))
    ):
        raise ValueError("Secondary capture and restore require installed candidate and live observations")


def _validate_commands(r, check):
    if not any("{app}" in arg for arg in r["capture_job"]["argv"] + r["capture_job"].get("probe", [])):
        raise ValueError("Capture must invoke the installed candidate")
    if (
        not check.get("guest_job")
        or check["guest_job"].get("visual_actions")
        or not check["guest_job"].get("probe")
    ):
        raise ValueError("Recovery requires an independent archive reader and candidate probe")
    guest_jobs.session_job(check["platform"], check["guest_job"])
    if "restore" in r and check["guest_job"]["mode"] != "background":
        raise ValueError("Live resume observation must avoid guest result files")
    if not isinstance(r["media_build"], dict):
        raise ValueError("Reviewed recovery media build is required")


def contract(check):
    r = check.get("recovery")
    fields = {"operation_id", "media_build", "nbd_sha256", "target_logical_bytes",
              "repository_bytes", "capture_job", "archive_key_sha256", "system_write_quota_bytes"}
    if isinstance(r, dict) and "restore" in r:
        fields.add("restore")
    _validate_resources(r, fields, check)
    if not isinstance(r, dict) or set(r) != fields:
        raise ValueError("Invalid reviewed native capture contract")
    c.identifier(r["operation_id"])
    c.sha(r["nbd_sha256"])
    c.sha(r["archive_key_sha256"])
    if r["target_logical_bytes"] % 65536:
        raise ValueError("Native capture requires complete 64 KiB logical clusters")
    if "restore" in r:
        restore = r["restore"]
        if (not isinstance(restore, dict) or set(restore) !=
                {"operation_id", "seed_job", "archive_job", "mutate_job", "restore_job"}):
            raise ValueError("Invalid reviewed native restore contract")
        c.identifier(restore["operation_id"])
        if restore["operation_id"] == r["operation_id"]:
            raise ValueError("Capture and restore require distinct operation identities")
        for name in ("seed_job", "archive_job", "mutate_job"):
            guest_jobs.session_job(check["platform"], restore[name])
        if any(restore[name]["mode"] != "background" for name in ("seed_job", "mutate_job")):
            raise ValueError("Live session observations must avoid guest result files")
        guest_jobs.validate(restore["restore_job"])
        if not restore["restore_job"].get("probe"):
            raise ValueError("Restore must invoke the installed candidate")
    if "secondary" in r:
        b = r["secondary"]
        if (not r.get("restore") or not isinstance(b, dict) or set(b) !=
                {"operation_id", "restore_operation_id", "capture_job", "seed_job", "archive_job", "mutate_job", "restore_job", "store"}):
            raise ValueError("Secondary capture requires complete A/B restore contracts")
        ids = [r["operation_id"], r["restore"]["operation_id"], b["operation_id"], b["restore_operation_id"]]
        if len({c.identifier(x) for x in ids}) != 4:
            raise ValueError("A/B operations require distinct identities")
        for name in ("capture_job", "seed_job", "archive_job", "mutate_job", "restore_job"):
            guest_jobs.session_job(check["platform"], b[name])
        layout = b["store"]
        from .build import relative
        from pathlib import PurePosixPath
        if (_invalid_layout(layout, relative, PurePosixPath) or _invalid_alignment(layout, r)):
            raise ValueError("A bounded, distinct persistent repository layout is required")
        _require_application(b)
    guest_jobs.validate(r["capture_job"])
    _validate_commands(r, check)
    c.recovery_contract({"version": 3, "operation_id": r["operation_id"], "plan_sha256": "0"*64,
        "media_sha256": "0"*64, "target_access": "read_only", "nbd_sha256": r["nbd_sha256"],
        "target_logical_bytes": r["target_logical_bytes"], "repository_bytes": r["repository_bytes"],
        "system_write_quota_bytes": r["system_write_quota_bytes"],
        "archive_key_sha256": r["archive_key_sha256"], "archive_key_path": str(Path(__file__).resolve())})
    return r


def approved(cfg, check):
    binding = cfg["approved_plan"]
    approved_plan.verify(binding["path"], binding["sha256"], binding["compiled"])
    plan = json.loads(Path(binding["path"]).read_text(encoding="utf-8-sig"))
    if check not in plan.get("native_checks", []):
        raise ValueError("Recovery check is absent from the exact approved plan")
    return binding


def operation_binding(lease, approval, contract=None, *, secondary=False):
    parts = [lease["id"], lease["project"], lease["platform"], json.loads(lease["candidate"]),
             lease["memory"], lease["expires"], json.loads(lease["config"]), approval]
    if contract is not None:
        parts.append(contract)
    if secondary:
        parts.append("secondary")
    return c.digest(parts)


def secondary_contract(r):
    b = r["secondary"]
    return dict(r, operation_id=b["operation_id"], capture_job=b["capture_job"],
                restore={"operation_id": b["restore_operation_id"],
                         **{name: b[name] for name in ("seed_job", "archive_job", "mutate_job", "restore_job")}})


def archive_observation(manager, evidence, seal, host):
    """Require an independently executed reader and its actual manifest artifact."""
    detail = json.loads(Path(manager.describe(evidence)["artifact"]).read_text(encoding="utf-8"))
    if detail.get("status") != "passed" or len(detail.get("results", [])) != 1:
        raise ValueError("Independent recovery observer did not pass")
    receipt = detail["results"][0]["receipt"]
    if receipt.get("observer_isolation") != "separate_principal":
        raise ValueError("Recovery archive requires an independent reader")
    # The approved observer streams and hashes every decoded chunk. Its output
    # is authenticated by the native runner, and the manifest is retained.
    observed = json.loads(receipt["stdout"].splitlines()[-1])
    artifacts = receipt.get("artifacts", [])
    matches = [a for a in artifacts if a.get("path") == "manifest.enc"]
    if len(matches) > 1:
        raise ValueError("Duplicate independent archive manifest")
    manifest = matches[0] if matches else None
    if manifest:
        path = manager.root / manifest["name"]
        if path.parent != manager.root or sha(path) != manifest["sha256"]:
            raise ValueError("Independent archive manifest changed")
    data = seal["data"]
    digest = host.get("snapshot_sha256")
    if (not isinstance(digest, str) or len(digest) != 64
            or (manifest and manifest["sha256"] != digest)
            or host.get("format") != "SQA-SNAPSHOT-1" or host.get("logical_bytes") != data["logical_bytes"]
            or host.get("logical_sha256") != data["logical_sha256"]):
        raise ValueError("Independent host archive verification differs")
    if (observed.get("complete") is not True or observed.get("logical_bytes") != data["logical_bytes"]
            or observed.get("logical_sha256") != data["logical_sha256"]
            or observed.get("snapshot_sha256") != digest):
        raise ValueError("Independent archive bytes differ from the stopped source")
    return {"manifest": manifest, "observation": observed}


def host_archive(manager, operation, current, cfg, p, r, stop):
    """Run the pinned Supervisor decoder with the verified worker runtime."""
    import project_runner
    runtime = project_runner.runtime(cfg)
    python = runtime / ("python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file() or not python.resolve().is_relative_to(runtime):
        raise ValueError("Pinned archive runtime is unavailable")
    lease = manager.lease(operation.lease["id"])
    seal = current["capture_seal"]["data"]
    size = seal["logical_bytes"]
    budget = int(size / (32 * 1024**2) + 120)
    if budget > 3400 or lease["expires"] - time.time() < budget + 120:
        raise ValueError("Archive verification exceeds remaining lease budget")
    key_path = p["archive_keys"][r["archive_key_sha256"]]
    tool = Path(operation.vm["qemu"]["root"]) / ("qemu-nbd.exe" if os.name == "nt" else "qemu-nbd")
    spec = {"manager_root": str(manager.root), "lease": lease["id"],
            "lease_binding": c.digest([lease["config"], lease["candidate"], lease["expires"]]),
            "journal_sha256": sha(operation.journal), "tool": str(tool),
            "tool_sha256": operation.contract["nbd_sha256"],
            "repository_bytes": operation.contract["repository_bytes"], "logical_bytes": size,
            "logical_sha256": seal["logical_sha256"], "key_path": str(key_path),
            "key_sha256": r["archive_key_sha256"], "budget_seconds": budget,
            "secondary": operation.secondary, "index_chunks": "secondary" in r}
    if operation.secondary:
        spec["parent_repository_identity"] = immutable_identity(operation.workspace.parent / "repository.qcow2")
    path = operation.workspace / "archive-verifications" / (uuid.uuid4().hex + ".json")
    write_once(path, json.dumps(spec, sort_keys=True).encode())
    bootstrap = ("import sys;sys.path.insert(0,sys.argv.pop(1));"
                 "from native_qa.archive_worker import run;import json;"
                 "print(json.dumps(run(sys.argv[1],sys.argv[2]),sort_keys=True))")
    process = subprocess.Popen([str(python), "-I", "-B", "-c", bootstrap,
                               str(Path(__file__).resolve().parents[1]), str(path), sha(path)],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    while True:
        try:
            out, _ = process.communicate(timeout=1)
            break
        except subprocess.TimeoutExpired:
            if stop():
                path.with_suffix(".cancel").touch(exist_ok=True)
    if process.returncode:
        raise ValueError("Pinned native archive verification failed")
    result = json.loads(out)
    if (result.get("key_sha256") != r["archive_key_sha256"]
            or result.get("logical_sha256") != seal["logical_sha256"]
            or result.get("logical_bytes") != size):
        raise ValueError("Pinned native archive verification differs")
    return result


def trigger_observation(manager, evidence, lease_id, candidate, config, identity, job, role="capture-trigger"):
    """Authenticate the retained diagnostic trigger without treating it as QA."""
    description = manager.describe(evidence)
    if (description["lease"] != lease_id or description["candidate"] != candidate
            or description["purpose"] != "diagnostic" or description["status"] != "passed"):
        return False
    detail = json.loads(Path(description["artifact"]).read_text(encoding="utf-8"))
    if (detail["environment"] != c.digest(config) or detail["test"] != c.digest([role, identity])
            or detail["plan"] != c.digest(job) or len(detail["results"]) != 1
            or detail["results"][0]["operation"] != "guest_test"):
        return False
    source = detail["job_source"]
    if source["name"] != evidence + "-job.json":
        return False
    raw = (manager.root / source["name"]).read_bytes()
    receipt = detail["results"][0]["receipt"]
    return (hashlib.sha256(raw).hexdigest() == source["sha256"] and json.loads(raw) == job
            and receipt.get("lease") == lease_id and receipt.get("candidate") == candidate
            and guest_jobs.measured(job, receipt, purpose="diagnostic") is True)


def observation(manager, lease_id, candidate, config, identity, job, stop, source, files, *, keep=True):
    budget = job["timeout"] * (2 if job.get("probe") else 1) + 120
    if manager.lease(lease_id)["expires"] - time.time() < budget:
        raise ValueError("Native observation cannot renew the approved lease")
    evidence = manager.execute(lease_id, identity, job, keep=keep, stop=stop,
                               purpose="verification", source=source, files=files)
    detail = manager.describe(evidence)
    raw = json.loads(Path(detail["artifact"]).read_text(encoding="utf-8"))
    if (detail["status"] != "passed" or detail["lease"] != lease_id or detail["candidate"] != candidate
            or detail["purpose"] != "verification" or raw["environment"] != c.digest(config)
            or raw["test"] != identity or raw["plan"] != c.digest(job)
            or len(raw["results"]) != 1 or raw["results"][0]["operation"] != "guest_test"
            or guest_jobs.measured(job, raw["results"][0]["receipt"]) is not True):
        raise ValueError("Independent native observation differs")
    return evidence


def session_token(manager, evidence):
    detail = json.loads(Path(manager.describe(evidence)["artifact"]).read_text(encoding="utf-8"))
    receipt = detail["results"][0]["receipt"]
    if receipt.get("observer_isolation") != "separate_principal":
        raise ValueError("Session observation requires an independent principal")
    observed = json.loads(receipt["stdout"].splitlines()[-1])
    token = observed.get("session_token")
    if not isinstance(token, str) or not 16 <= len(token) <= 256 or observed.get("observed_live") is not True:
        raise ValueError("Native session token was not independently observed")
    return token


def advance(manager, lease_id, approval_sha, candidate, plan_sha, expires, stop, *, restore=False, secondary=False):
    while True:
        if stop() or time.time() >= expires - 180:
            raise RuntimeError("Recovery interrupted or budget exhausted; reconcile owned lease")
        result = manager.continue_recovery(lease_id, approval_sha, candidate, plan_sha,
                                           **({"restore": True} if restore else {}), **({"secondary": True} if secondary else {}))
        if result["status"] == "finished":
            return
        if result["status"] != "waiting_for_guest_powerdown":
            raise ValueError("Recovery needs reconciliation")
        time.sleep(1)


def capture_proof(operation, host, archive, observations):
    proof = {"lease": operation.lease["id"], "journal_sha256": sha(operation.journal),
             "snapshot_sha256": host["snapshot_sha256"], "repository_identity": host["repository_identity"],
             "archive_evidence": observations["archive"], "archive": archive, "host_archive": host}
    write_once(operation.capture_proof, json.dumps(proof, sort_keys=True).encode())


def secondary_capture(manager, lease_id, candidate, cfg, p, r, plan_sha, identity, stop, source, files):
    from .recovery import RecoveryOperation
    lease = manager.lease(lease_id)
    def authorize():
        live = manager.lease(lease_id)
        if (lease_id not in manager._locks or live["state"] != "ready" or live["cancelled"]
                or live["config"] != lease["config"] or live["expires"] != lease["expires"]
                or time.time() >= lease["expires"] - 180 or not capacity.exclusive(lease_id, manager.root)):
            raise ValueError("Secondary capture authority changed")
    provider = manager.providers[lease["platform"]]
    operation = RecoveryOperation(manager.root, provider, lease, "0"*64, authorize, secondary=True)
    raw = json.dumps(operation.approval_record(), sort_keys=True, separators=(",", ":")).encode()
    write_once(operation.approval, raw)
    approval = hashlib.sha256(raw).hexdigest()
    operation = RecoveryOperation(manager.root, provider, lease, approval, authorize, secondary=True)
    operation.verify_approval()
    if r.get("hibernate_broker"):
        provider.arm_hibernate(lease, r["operation_id"])
    trigger = manager.execute(lease_id, c.digest(["capture-trigger", identity]), r["capture_job"],
                              keep=True, stop=stop, purpose="diagnostic", source=source, files=files)
    if manager.describe(trigger)["status"] != "passed":
        raise ValueError("Secondary product capture trigger was not observed")
    if r.get("hibernate_broker"):
        provider.commit_hibernate(lease, r["operation_id"])
    advance(manager, lease_id, approval, candidate, plan_sha, lease["expires"], stop, secondary=True)
    current = json.loads(operation.journal.read_text(encoding="utf-8"))
    host = host_archive(manager, operation, current, cfg, p, r, stop)
    return operation, current, host, approval, trigger


def store_reader(cfg, p):
    reader = p.get("store_reader")
    if not isinstance(reader, dict) or set(reader) != {"root", "manifest", "manifest_sha256"}:
        raise ValueError("A pinned independent filesystem reader is required")
    if reader not in (cfg.get("execution_worker") or {}).get("toolchains", []):
        raise ValueError("Repository reader must be an owned pinned toolchain")
    from inventory import verify_inventory
    verify_inventory(reader["root"], reader["manifest"], reader["manifest_sha256"])
    return reader


def host_store(manager, cfg, p, operation, host_a, host_b, layout, stop):
    """Read actual encrypted catalogs and object files without exposing keys to guests."""
    import project_runner
    runtime = project_runner.runtime(cfg)
    python = runtime / ("python.exe" if os.name == "nt" else "bin/python")
    reader = store_reader(cfg, p)
    lease = manager.lease(operation.lease["id"])
    if not 0 < max(host_a["archive_bytes"], host_b["archive_bytes"]) <= layout["offset"]:
        raise ValueError("Archive export overlaps the repository filesystem")
    size = host_b["logical_bytes"]
    budget = int(size / (32 * 1024**2) + 120)
    if budget > 3400 or lease["expires"] - time.time() < budget + 120:
        raise ValueError("Physical repository verification exceeds the lease budget")
    folders = (operation.workspace.parent, operation.workspace)
    tool = Path(operation.vm["qemu"]["root"]) / ("qemu-nbd.exe" if os.name == "nt" else "qemu-nbd")
    hosts = (host_a, host_b)
    spec = {"manager_root": str(manager.root), "lease": lease["id"],
        "lease_binding": c.digest([lease["config"], lease["candidate"], lease["expires"]]),
        "journal_sha256": [sha(folder / "operation.json") for folder in folders],
        "repository_identity": [immutable_identity(folder / "repository.qcow2") for folder in folders],
        "tool": str(tool), "tool_sha256": operation.contract["nbd_sha256"],
        "size": operation.contract["repository_bytes"], "reader": reader, "layout": layout,
        "key_path": operation.contract["archive_key_path"], "key_sha256": operation.contract["archive_key_sha256"],
        "budget_seconds": budget, "expected": [{"logical_bytes": h["logical_bytes"],
        "logical_sha256": h["logical_sha256"]} for h in hosts],
        "indexes": [{"path": str(folder / "archive-chunks.bin"), "sha256": h["chunk_index_sha256"],
                     "logical_bytes": h["logical_bytes"]} for folder, h in zip(folders, hosts)]}
    path = operation.workspace / "store-verifications" / (uuid.uuid4().hex + ".json")
    write_once(path, json.dumps(spec, sort_keys=True).encode())
    bootstrap = ("import sys;sys.path.insert(0,sys.argv.pop(1));"
                 "from native_qa.store_worker import run;import json;"
                 "print(json.dumps(run(sys.argv[1],sys.argv[2]),sort_keys=True))")
    process = subprocess.Popen([str(python), "-I", "-B", "-c", bootstrap,
                               str(Path(__file__).resolve().parents[1]), str(path), sha(path)],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    deadline = time.monotonic() + budget + 30
    while True:
        try:
            out, _ = process.communicate(timeout=1)
            break
        except subprocess.TimeoutExpired:
            if stop():
                path.with_suffix(".cancel").touch(exist_ok=True)
            if time.monotonic() >= deadline:
                path.with_suffix(".cancel").touch(exist_ok=True)
                process.kill()
                process.communicate(timeout=10)
                raise ValueError("Independent physical repository verification timed out")
    if process.returncode:
        raise ValueError("Independent physical repository verification failed")
    result = json.loads(out)
    if (result["request_sha256"] != sha(path) or result["layout"] != layout
            or result["key_sha256"] != operation.contract["archive_key_sha256"]):
        raise ValueError("Independent physical repository proof differs")
    proof = operation.workspace / "store-proof.json"
    write_once(proof, json.dumps({"request": str(path), "result": result}, sort_keys=True).encode())
    return {"path": str(proof), "sha256": sha(proof)}


def verify_store(cfg, p, record, folder, layout, host_a, host_b, lease):
    from .recovery import plain_file
    proof = folder / "store-proof.json"
    ref = record["store_proof"]
    plain_file(proof)
    if str(proof) != ref["path"] or sha(proof) != ref["sha256"]:
        return False
    data = json.loads(proof.read_text(encoding="utf-8"))
    request = Path(data["request"]).resolve(strict=True)
    if request.parent != folder / "store-verifications":
        return False
    plain_file(request)
    spec = json.loads(request.read_text(encoding="utf-8"))
    result = data["result"]
    roots = (folder.parent, folder)
    if (not 0 < max(host_a["archive_bytes"], host_b["archive_bytes"]) <= layout["offset"]
            or result["request_sha256"] != sha(request) or spec["layout"] != layout or result["layout"] != layout
            or spec["reader"] != store_reader(cfg, p) or len(spec["indexes"]) != 2 or len(spec["expected"]) != 2
            or result["lease_binding"] != c.digest([lease["config"], lease["candidate"], lease["expires"]])
            or result["repository_identity"] != [immutable_identity(x / "repository.qcow2") for x in roots]
            or result["journal_sha256"] != [sha(x / "operation.json") for x in roots]
            or result["key_sha256"] != host_b["key_sha256"] or spec["size"] != json.loads(lease["config"])["recovery"]["repository_bytes"]):
        return False

    def verify_store_entries(spec, roots, plain_file, result):
        for item, expected, root, host in zip(spec["indexes"], spec["expected"], roots, (host_a, host_b)):
            path = root / "archive-chunks.bin"
            plain_file(path)
            if (
                str(path) != item["path"]
                or sha(path) != item["sha256"]
                or item["sha256"] != host["chunk_index_sha256"]
                or item["logical_bytes"] != host["logical_bytes"]
                or expected != {k: host[k] for k in ("logical_bytes", "logical_sha256")}
            ):
                return False
        return result["reused_objects"] > 0 and result["new_objects"] > 0 and result["new_stored_bytes"] > 0

    return verify_store_entries(spec, roots, plain_file, result)


def restore_operation(manager, operation, current, host, archive, observations, r, candidate,
                      plan_sha, identity, config, stop, source, files, *, secondary=False):
    """Prepare an independently bounded restore after the product stops state B."""
    from . import bounded_nbd, qemu
    lease_id = operation.lease["id"]
    lease = manager.lease(lease_id)
    state = operation.state()
    while not qemu.exited(state["pid"]):
        if stop() or time.time() >= lease["expires"] - 180:
            raise RuntimeError("Restore shutdown requires reviewed reconciliation")
        time.sleep(1)
    qemu.confirm_stopped(state)
    qemu.verify_host_slot()
    def authorize():
        live = manager.lease(lease_id)
        if (lease_id not in manager._locks or live["state"] != "ready" or live["cancelled"]
                or live["config"] != lease["config"] or live["expires"] != lease["expires"]
                or time.time() >= live["expires"] - 180 or not capacity.exclusive(lease_id, manager.root)):
            raise ValueError("Restore planning authority changed")
    from . import filter_service
    system_transport = state.get("bounded_transport")
    if not system_transport:
        raise ValueError("Restored state B has no owned system quota transport")
    filter_service.stop(system_transport, authorize)
    capture_proof(operation, host, archive, observations)
    seal = current["capture_seal"]
    index = operation.source_index.read_bytes()
    if sha(operation.source_index) != seal["data"]["index_sha256"]:
        raise ValueError("Capture source index changed")
    binding = c.digest([lease_id, candidate, plan_sha, seal["sha256"], r["restore"]["operation_id"]])
    root = Path(operation.vm["qemu"]["root"])
    suffix = ".exe" if os.name == "nt" else ""
    budget = int(r["target_logical_bytes"] / (32 * 1024**2) + 120)
    plan = bounded_nbd.make_plan(operation.target, root / ("qemu-nbd" + suffix), r["nbd_sha256"],
        r["target_logical_bytes"], index, seal["data"]["index_sha256"], seal["data"]["logical_sha256"],
        binding, time.monotonic() + budget, authorize)
    if not plan["changed_clusters"] or plan["target_logical_sha256"] == seal["data"]["logical_sha256"]:
        raise ValueError("Restore requires independently observed changed disk state")
    write_once(operation.bounded_plan, json.dumps(plan, sort_keys=True).encode())
    contract = {"version": 2, "operation_id": r["restore"]["operation_id"], "plan_sha256": plan_sha,
        "media_sha256": operation.contract["media_sha256"], "repository_bytes": r["repository_bytes"],
        "target_access": "restore_write", "nbd_sha256": r["nbd_sha256"],
        "snapshot_sha256": host["snapshot_sha256"], "target_logical_sha256": seal["data"]["logical_sha256"],
        "target_logical_bytes": r["target_logical_bytes"], "bounded_plan_sha256": c.digest(plan),
        "system_write_quota_bytes": r["system_write_quota_bytes"],
        "archive_key_sha256": operation.contract["archive_key_sha256"],
        "archive_key_path": operation.contract["archive_key_path"]}
    provider = manager.providers[lease["platform"]]
    prepared = RecoveryOperation(manager.root, provider, lease, "0"*64, authorize,
                                 restore=True, restore_contract=contract, secondary=secondary)
    raw = json.dumps(prepared.approval_record(), sort_keys=True, separators=(",", ":")).encode()
    write_once(prepared.approval, raw)
    approval = hashlib.sha256(raw).hexdigest()
    prepared = RecoveryOperation(manager.root, provider, lease, approval, authorize, restore=True, secondary=secondary)
    prepared.verify_approval()
    advance(manager, lease_id, approval, candidate, plan_sha, lease["expires"], stop, restore=True, secondary=secondary)
    return {"approval_sha256": approval, "journal": str(prepared.journal),
            "journal_sha256": sha(prepared.journal), "capture_proof_sha256": sha(operation.capture_proof),
            "plan_sha256": c.digest(plan)}


def write_once(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.parent.resolve() != path.parent or path.is_symlink():
        raise ValueError("Recovery approval path is not owned")
    try:
        with path.open("xb") as stream:
            stream.write(raw)
    except FileExistsError:
        if path.read_bytes() != raw:
            raise ValueError("Recovery approval already differs")


def verify_restore_observations(manager, observations, restore, candidate, config, identity, p, check, lease_id):
    for role in ("seed", "archive", "mutate"):
        if manager.describe(observations[role])["lease"] != lease_id:
            raise ValueError("Restore observation belongs to another lease")
        if not manager.verify(observations[role], project=p["project"], platform=check["platform"],
                candidate=candidate, config=config, test_id=c.digest([role, identity]), actions=restore[role + "_job"]):
            raise ValueError("Independent restore observation did not verify")
    if not trigger_observation(manager, observations["restore_trigger"], lease_id,
                               candidate, config, identity, restore["restore_job"], "restore-trigger"):
        raise ValueError("Independent restore trigger did not verify")
    seed = session_token(manager, observations["seed"])
    if session_token(manager, observations["mutate"]) == seed:
        raise ValueError("Native state B equals captured state A")
    return seed


def preflight_identity(identity):
    return c.digest(["recovery-preflight", identity])


def recovery_config(config, r, binding, media_sha, p):
    return dict(config, recovery={**({"secondary_operation_id": r["secondary"]["operation_id"]} if "secondary" in r else {}),
        **({"hibernate_broker": True} if r.get("hibernate_broker") else {}),
        "version": 3, "operation_id": r["operation_id"],
        "plan_sha256": binding["sha256"], "media_sha256": media_sha, "repository_bytes": r["repository_bytes"],
        "target_access": "read_only", "nbd_sha256": r["nbd_sha256"],
        "target_logical_bytes": r["target_logical_bytes"],
        "system_write_quota_bytes": r["system_write_quota_bytes"],
        "archive_key_sha256": r["archive_key_sha256"],
        "archive_key_path": str(archive_reader.key_path(p["archive_keys"], r["archive_key_sha256"]))})


def reusable(cfg, p, root, candidate, check, config, identity, actions, exclude):
    """Reuse only the latest exact candidate, runtime and authenticated full proof."""
    from .integration import manager
    m = manager(root, p)
    if not m.has_candidate_test(p["project"], check["platform"], candidate, identity, actions):
        return None
    r = contract(check)
    binding = approved(cfg, check)
    try:
        built = resolve_media(Builds(root), candidate, r["media_build"])
    except (OSError, ValueError, RuntimeError):
        return None
    if built["candidate"] != candidate:
        return None
    actual = recovery_config(config, r, binding, built["artifact"]["sha256"], p)
    scope = dict(project=p["project"], platform=check["platform"], candidate=candidate,
                 config=actual, test_id=identity, actions=actions)
    evidence = m.find_verified(**scope)
    if not evidence:
        return None
    last = m.latest_attempt(**scope)
    preflight = m.latest_attempt(**dict(scope, test_id=preflight_identity(identity)), exclude=exclude)
    if preflight and (preflight["finished"] is None or preflight["finished"] >= last["finished"]):
        return None
    path = m.root / "recovery-receipts" / (c.digest([candidate, check["id"], evidence]) + ".json")
    if not path.is_file():
        return None
    row = {"evidence": evidence, "recovery": {"path": str(path), "sha256": sha(path)}}
    return row if verify(cfg, p, root, candidate, check, config, row, identity, actions) else None


def _check_concurrency(p, check):
    if p.get("max_active", 2) != 1 or check["platform"] not in ("windows", "linux"):
        raise ValueError("Recovery requires an exclusive desktop lease")


def _verify_candidate(built, candidate, media_path, media_sha):
    if built["candidate"] != candidate or sha(media_path) != media_sha:
        raise ValueError("Recovery medium is not bound to this candidate build")


def run(cfg, p, root, candidate, check, config, source, files, stop, identity, actions):
    r = contract(check)
    binding = approved(cfg, check)
    _check_concurrency(p, check)
    from .integration import manager
    m = manager(root, p)
    built = resolve_media(Builds(root), candidate, r["media_build"], source, files, stop)
    artifact = built["artifact"]
    media_path = Path(artifact["path"])
    media_sha = c.sha(artifact["sha256"])
    _verify_candidate(built, candidate, media_path, media_sha)
    staged = media.stage(m.root, media_path, media_sha)
    config = recovery_config(config, r, binding, media_sha, p)
    if stop():
        raise RuntimeError("Recovery cancelled before lease")
    from .lease_budget import recovery_seconds
    lease_id = m.acquire(p["project"], check["platform"], candidate, config,
                         check.get("memory_mb", 2048), recovery_seconds(r["target_logical_bytes"]))
    armed = False
    marker = m.root / "recovery-requests" / (lease_id + ".json")

    def require_restore(restore, r, m, evidence):
        if not (restore and "secondary" in r) and not m.verify(
            evidence,
            project=p["project"],
            platform=check["platform"],
            candidate=candidate,
            config=config,
            test_id=identity,
            actions=actions,
        ):
            raise ValueError("Independent recovery observer receipt did not verify")

    def verify_sessions(m, bevidence, bobs, bid):
        if session_token(m, bevidence) != session_token(m, bobs["seed"]):
            raise ValueError("Restored live session differs from retained B")
        if not m.verify(
            bevidence,
            project=p["project"],
            platform=check["platform"],
            candidate=candidate,
            config=config,
            test_id=bid,
            actions=actions,
        ):
            raise ValueError("Secondary independent recovery observer did not verify")

    try:
        lease = m.lease(lease_id)
        op = RecoveryOperation(m.root, m.providers[check["platform"]], lease, "0"*64, lambda: None)
        if Path(staged["path"]) != op.media:
            raise ValueError("Staged recovery medium differs")
        plan_path = op.plan
        write_once(plan_path, Path(binding["path"]).read_bytes())
        if sha(plan_path) != binding["sha256"]:
            raise ValueError("Staged plan differs")
        approval = op.approval_record()
        raw = json.dumps(approval, sort_keys=True, separators=(",", ":")).encode()
        write_once(op.approval, raw)
        approval_sha = hashlib.sha256(raw).hexdigest()
        RecoveryOperation(m.root, m.providers[check["platform"]], lease, approval_sha, lambda: None).verify_approval()
        # An interrupted trigger must never be silently repeated or cleaned.
        gov.atomic(marker, {"lease": lease_id, "phase": "triggering", "candidate": candidate})
        armed = True
        observations = {}
        restore = r.get("restore")
        if restore:
            observations["seed"] = observation(m, lease_id, candidate, config, c.digest(["seed", identity]),
                restore["seed_job"], stop, source, files)
            seed_token = session_token(m, observations["seed"])
        if r.get("hibernate_broker"):
            m.providers[check["platform"]].arm_hibernate(lease, r["operation_id"])
        trigger = m.execute(lease_id, c.digest(["capture-trigger", identity]), r["capture_job"],
                            keep=True, stop=stop, purpose="diagnostic", source=source, files=files)
        if m.describe(trigger)["status"] != "passed":
            raise ValueError("Product capture trigger was not observed")
        if r.get("hibernate_broker"):
            m.providers[check["platform"]].commit_hibernate(lease, r["operation_id"])
        gov.atomic(marker, {"lease": lease_id, "phase": "triggered", "candidate": candidate,
                            "trigger": trigger, "approval_sha256": approval_sha})
        advance(m, lease_id, approval_sha, candidate, binding["sha256"], lease["expires"], stop)
        journal = op.journal
        current = json.loads(journal.read_text(encoding="utf-8"))
        if current.get("phase") != "finished":
            raise ValueError("Recovery transport did not finish")
        host = host_archive(m, op, current, cfg, p, r, stop)
        if restore:
            observations["archive"] = observation(m, lease_id, candidate, config, c.digest(["archive", identity]),
                restore["archive_job"], stop, source, files)
            archive = archive_observation(m, observations["archive"], current["capture_seal"], host)
            observations["mutate"] = observation(m, lease_id, candidate, config, c.digest(["mutate", identity]),
                restore["mutate_job"], stop, source, files)
            if session_token(m, observations["mutate"]) == seed_token:
                raise ValueError("Native state B did not differ from captured state A")
            secondary_state = None
            if "secondary" in r:
                capture_proof(op, host, archive, observations)
                br = secondary_contract(r)
                bid = c.digest([identity, "secondary"])
                bobs = {}
                bobs["seed"] = observation(m, lease_id, candidate, config, c.digest(["seed", bid]),
                    br["restore"]["seed_job"], stop, source, files)
                if session_token(m, bobs["seed"]) != session_token(m, observations["mutate"]):
                    raise ValueError("Secondary seed differs from observed state B")
                bop, bcurrent, bhost, bapproval, btrigger = secondary_capture(
                    m, lease_id, candidate, cfg, p, br, binding["sha256"], bid, stop, source, files)
                bobs["archive"] = observation(m, lease_id, candidate, config, c.digest(["archive", bid]),
                    br["restore"]["archive_job"], stop, source, files)
                barchive = archive_observation(m, bobs["archive"], bcurrent["capture_seal"], bhost)
                store_proof = host_store(m, cfg, p, bop, host, bhost, r["secondary"]["store"], stop)
                capture_proof(bop, bhost, barchive, bobs)
                secondary_state = (br, bid, bobs, bop, bcurrent, bhost, barchive, bapproval, btrigger, store_proof)
            gov.atomic(marker, {"lease": lease_id, "phase": "restoring", "candidate": candidate,
                                "trigger": trigger, "observations": observations})
            restore_trigger = m.execute(lease_id, c.digest(["restore-trigger", identity]), restore["restore_job"],
                keep=True, stop=stop, purpose="diagnostic", source=source, files=files)
            observations["restore_trigger"] = restore_trigger
            if m.describe(restore_trigger)["status"] != "passed":
                raise ValueError("Product restore trigger was not observed")
            restored = restore_operation(m, op, current, host, archive, observations, r, candidate,
                binding["sha256"], identity, config, stop, source, files)
        else:
            restored = None
        gov.atomic(marker, {"lease": lease_id, "phase": "observing", "candidate": candidate,
                            "journal_sha256": sha(journal), "trigger": trigger})
        evidence = observation(m, lease_id, candidate, config, identity, actions, stop, source, files,
                               keep=bool(restore and "secondary" in r))
        require_restore(restore, r, m, evidence)
        if restore:
            if session_token(m, evidence) != seed_token:
                raise ValueError("Restored live session did not match captured state A")
            verify_restore_observations(m, observations, restore, candidate, config, identity, p, check, lease_id)
        else:
            archive = archive_observation(m, evidence, current["capture_seal"], host)
        secondary_row = None
        if restore and "secondary" in r:
            br, bid, bobs, bop, bcurrent, bhost, barchive, bapproval, btrigger, store_proof = secondary_state
            bobs["mutate"] = observation(m, lease_id, candidate, config, c.digest(["mutate", bid]),
                br["restore"]["mutate_job"], stop, source, files)
            if session_token(m, bobs["mutate"]) != seed_token:
                raise ValueError("Secondary restore requires independently observed restored A")
            bobs["restore_trigger"] = m.execute(lease_id, c.digest(["restore-trigger", bid]),
                br["restore"]["restore_job"], keep=True, stop=stop, purpose="diagnostic", source=source, files=files)
            if m.describe(bobs["restore_trigger"])["status"] != "passed":
                raise ValueError("Secondary product restore trigger was not observed")
            brestore = restore_operation(m, bop, bcurrent, bhost, barchive, bobs, br, candidate,
                binding["sha256"], bid, config, stop, source, files, secondary=True)
            bevidence = observation(m, lease_id, candidate, config, bid, actions, stop, source, files, keep=False)
            verify_sessions(m, bevidence, bobs, bid)
            brecord = {"candidate": candidate, "check": check["id"], "plan": binding["sha256"],
                "lease": lease_id, "approval_sha256": bapproval, "journal": str(bop.journal),
                "journal_sha256": sha(bop.journal), "observer": bevidence, "archive": barchive,
                "host_archive": bhost, "parent_host_archive": host, "store_proof": store_proof, "trigger": btrigger, "observations": bobs, "restore": brestore,
                "config_sha256": c.digest(config)}
            if not m.verify(evidence, project=p["project"], platform=check["platform"], candidate=candidate,
                            config=config, test_id=identity, actions=actions):
                raise ValueError("Primary independent recovery observer did not verify")
            bpath = m.root / "recovery-receipts" / (c.digest([candidate, check["id"], bevidence]) + ".json")
            write_once(bpath, json.dumps(brecord, sort_keys=True).encode())
            secondary_row = {"evidence": bevidence, "recovery": {"path": str(bpath), "sha256": sha(bpath)}}
        record = {"candidate": candidate, "check": check["id"], "plan": binding["sha256"],
                  "lease": lease_id, "approval_sha256": approval_sha, "journal": str(journal),
                  "journal_sha256": sha(journal), "observer": evidence, "archive": archive, "host_archive": host,
                  "config_sha256": c.digest(config), "trigger": trigger,
                  "observations": observations, "restore": restored}
        if secondary_row:
            record["secondary"] = secondary_row
        target = m.root / "recovery-receipts" / (c.digest([candidate, check["id"], evidence]) + ".json")
        write_once(target, json.dumps(record, sort_keys=True).encode())
        gov.atomic(marker, {"lease": lease_id, "phase": "completed", "candidate": candidate,
                            "receipt_sha256": sha(target)})
        return {"evidence": evidence, "recovery": {"path": str(target), "sha256": sha(target)}}
    finally:
        if not armed:
            m.close(lease_id)
        else:
            m.unlock(lease_id)


def verify_restore_record(manager, record, journal, seal, r, candidate, config, identity, p, check, *, secondary=False):
    restored = record["restore"]
    folder = journal.parent
    path = folder / "restore-operation.json"
    if str(path) != restored["journal"] or sha(path) != restored["journal_sha256"]:
        return False
    data = json.loads(path.read_text(encoding="utf-8"))
    approval_path = manager.root / "recovery-approvals" / (record["lease"] + ("-restore-b.json" if secondary else "-restore.json"))
    proof_path = manager.root / "recovery-approvals" / (record["lease"] + ("-capture-proof-b.json" if secondary else "-capture.json"))
    if sha(approval_path) != restored["approval_sha256"] or sha(proof_path) != restored["capture_proof_sha256"]:
        return False
    approval = json.loads(approval_path.read_text(encoding="utf-8"))
    proof = json.loads(proof_path.read_text(encoding="utf-8"))
    plan = json.loads((folder / "restore-plan.json").read_text(encoding="utf-8"))
    contract = data["contract"]
    lease = manager.lease(record["lease"])
    expected_binding = operation_binding(lease, restored["approval_sha256"], contract, secondary=secondary)

    def restore_mismatch(data, expected_binding, lease, restored, contract):
        return (
            data["phase"] != "finished"
            or data["binding"] != expected_binding
            or data["lease"] != lease["id"]
            or data["candidate"] != candidate
            or data["approval_sha256"] != restored["approval_sha256"]
            or contract["version"] != 2
            or contract["operation_id"] != r["restore"]["operation_id"]
        )

    def contract_mismatch(contract, plan):
        return (
            contract["plan_sha256"] != record["plan"]
            or contract["snapshot_sha256"] != record["host_archive"]["snapshot_sha256"]
            or contract["target_logical_sha256"] != seal["data"]["logical_sha256"]
            or contract["target_logical_bytes"] != seal["data"]["logical_bytes"]
            or contract["archive_key_sha256"] != r["archive_key_sha256"]
            or contract["archive_key_path"] != config["recovery"]["archive_key_path"]
            or contract["bounded_plan_sha256"] != c.digest(plan)
        )

    def plan_mismatch():
        return (
            restored["plan_sha256"] != c.digest(plan)
            or plan["binding"]
            != c.digest(
                [lease["id"], candidate, record["plan"], seal["sha256"], r["restore"]["operation_id"]]
            )
            or sha(folder / "source-index.bin") != seal["data"]["index_sha256"]
            or approval["contract"] != contract
            or approval["capture_proof_sha256"] != sha(proof_path)
            or approval["capture_journal_sha256"] != sha(journal)
            or proof["journal_sha256"] != sha(journal)
        )

    if (restore_mismatch(data, expected_binding, lease, restored, contract)
            or contract_mismatch(contract, plan) or plan_mismatch() or proof["lease"] != lease["id"]
            or proof["host_archive"] != record["host_archive"] or proof["archive"] != record["archive"]
            or proof["archive_evidence"] != record["observations"]["archive"]):
        return False
    from .filter_service import verify_quota
    verify_quota(data["system_transport"])
    measured = [h.get("observation") for h in data["history"]
                if h["phase"] == "recovery_stopped" and (h.get("observation") or {}).get("independently_read") is True]
    if (len(measured) != 1 or measured[0]["logical_sha256"] != seal["data"]["logical_sha256"]
            or measured[0]["logical_bytes"] != seal["data"]["logical_bytes"]
            or measured[0]["snapshot_sha256"] != record["host_archive"]["snapshot_sha256"]):
        return False
    verify_restore_observations(manager, record["observations"], r["restore"], candidate, config, identity, p, check, lease["id"])
    return True


def _candidate_mismatch(record, candidate, check, binding, row):
    return (
        record["candidate"] != candidate
        or record["check"] != check["id"]
        or record["plan"] != binding["sha256"]
        or record["observer"] != row["evidence"]
    )


def _binding_mismatch(data, expected_binding, approval, lease, candidate):
    return (
        data["binding"] != expected_binding
        or approval["lease"] != lease["id"]
        or approval["candidate"] != candidate
        or approval["contract"] != data["contract"]
        or approval["machine_sha256"] != c.digest(data["machine"])
    )


def _seal_mismatch(seal, lease, data, r):
    return (
        seal["data"]["lease"] != lease["id"]
        or seal["data"]["machine_sha256"] != c.digest(data["machine"])
        or seal["data"]["media_sha256"] != data["contract"]["media_sha256"]
        or seal["data"]["logical_bytes"] != r["target_logical_bytes"]
    )


def _finish_observations(data):
    return [item["observation"] for item in data["history"] if item["phase"] == "finished"]


def _recovery_identity(actual, secondary):
    expected_recovery = dict(actual["recovery"]) if actual else {}
    if secondary:
        expected_recovery["operation_id"] = expected_recovery.pop("secondary_operation_id")
    return expected_recovery


def verify(cfg, p, root, candidate, check, config, row, identity, actions, *, secondary=False):
    from .integration import manager

    def capture_mismatch(data, record, seal, binding, expected_binding):
        return (
            data["phase"] != "finished"
            or data["candidate"] != candidate
            or data["lease"] != record["lease"]
            or seal["sha256"] != c.digest(seal["data"])
            or seal["data"]["candidate"] != candidate
            or seal["data"]["plan_sha256"] != binding["sha256"]
            or seal["data"]["binding"] != expected_binding
        )

    def observation_mismatch(actual, record, expected_recovery, data, r):
        return (
            not actual
            or c.digest(actual) != record["config_sha256"]
            or {k: v for k, v in actual.items() if k != "recovery"} != config
            or expected_recovery != data["contract"]
            or actual["recovery"]["nbd_sha256"] != r["nbd_sha256"]
            or actual["recovery"]["archive_key_sha256"] != r["archive_key_sha256"]
            or actual["recovery"]["archive_key_path"]
            != str(archive_reader.key_path(p["archive_keys"], r["archive_key_sha256"]))
        )

    def archive_mismatch(brecord, host, record, m, brow):
        return (
            brecord["parent_host_archive"] != host
            or brecord["lease"] != record["lease"]
            or brecord["observations"]["seed"] != record["observations"]["mutate"]
            and session_token(m, brecord["observations"]["seed"])
            != session_token(m, record["observations"]["mutate"])
            or session_token(m, brecord["observations"]["mutate"]) != session_token(m, row["evidence"])
            or session_token(m, brow["evidence"]) != session_token(m, brecord["observations"]["seed"])
            or brecord["host_archive"]["logical_sha256"] == host["logical_sha256"]
        )


    def media_matches(built, actual):
        if (
            built["candidate"] != candidate
            or built["artifact"]["sha256"] != actual["recovery"]["media_sha256"]
        ):
            return False
        return True


    def verify_secondary_archive():
        if "secondary" in original and not secondary:
            brow = record.get("secondary")
            bid = c.digest([identity, "secondary"])
            if not brow or not verify(
                cfg, p, root, candidate, check, config, brow, bid, actions, secondary=True
            ):
                return False
            bpath = Path(brow["recovery"]["path"])
            brecord = json.loads(bpath.read_text(encoding="utf-8"))
            if archive_mismatch(brecord, host, record, m, brow):
                return False
        elif record.get("secondary"):
            return False
        return True


    def verify_host_archive(host, repository, r):
        if (
            host["repository_identity"] != immutable_identity(repository)
            or host["key_sha256"] != r["archive_key_sha256"]
        ):
            return False
        return True

    try:
        original = contract(check)
        r = secondary_contract(original) if secondary else original
        binding = approved(cfg, check)
        m = manager(root, p, readonly=True)
        ref = row["recovery"]
        path = Path(ref["path"]).resolve(strict=True)
        if path.parent != m.root / "recovery-receipts" or sha(path) != ref["sha256"]:
            return False
        record = json.loads(path.read_text(encoding="utf-8"))
        if (_candidate_mismatch(record, candidate, check, binding, row)):
            return False
        folder = m.root / "recovery-data" / c.identifier(record["lease"])
        if secondary:
            folder = folder / "secondary"
        journal = folder / "operation.json"
        if str(journal) != record["journal"] or sha(journal) != record["journal_sha256"]:
            return False
        data = json.loads(journal.read_text(encoding="utf-8"))
        lease = m.lease(record["lease"])
        approval_path = m.root / "recovery-approvals" / (record["lease"] + ("-capture-b.json" if secondary else ".json"))
        if sha(approval_path) != record["approval_sha256"] or data["approval_sha256"] != record["approval_sha256"]:
            return False
        approval = json.loads(approval_path.read_text(encoding="utf-8"))
        expected_binding = operation_binding(lease, record["approval_sha256"], secondary=secondary)
        if (_binding_mismatch(data, expected_binding, approval, lease, candidate)):
            return False
        seal = data["capture_seal"]
        from .filter_service import verify_quota
        verify_quota(data["system_transport"])
        if (capture_mismatch(data, record, seal, binding, expected_binding) or _seal_mismatch(seal, lease, data, r)):
            return False
        if r.get("hibernate_broker"):
            from .hibernate_broker import binding as broker_binding, verify_receipt
            from .lease_budget import recovery_binding
            finishes = _finish_observations(data)
            if len(finishes) != 1:
                return False
            expected = broker_binding(lease["id"], candidate, recovery_binding(
                json.loads(lease["config"])["recovery"], json.loads(lease["config"])["vm"]["sha256"]))
            verify_receipt(finishes[0]["hibernate_receipt"], expected, r["operation_id"])
        actual = m.evidence_config(row["evidence"])
        expected_recovery = _recovery_identity(actual, secondary)
        if (observation_mismatch(actual, record, expected_recovery, data, r)):
            return False
        built = resolve_media(Builds(root), candidate, r["media_build"])
        if not media_matches(built, actual):
            return False
        if not trigger_observation(m, record["trigger"], lease["id"], candidate, actual, identity, r["capture_job"]):
            return False
        if not m.verify(row["evidence"], project=p["project"], platform=check["platform"], candidate=candidate,
                        config=actual, test_id=identity, actions=actions):
            return False
        repository = journal.parent / "repository.qcow2"
        host = record["host_archive"]
        if not verify_host_archive(host, repository, r):
            return False
        if "restore" in r:
            if not record.get("restore") or not verify_restore_record(m, record, journal, seal, r, candidate,
                                                                       actual, identity, p, check, secondary=secondary):
                return False
            if session_token(m, row["evidence"]) != session_token(m, record["observations"]["seed"]):
                return False
            archive_evidence = record["observations"]["archive"]
            if secondary and not verify_store(cfg, p, record, folder, original["secondary"]["store"],
                                              record["parent_host_archive"], host, lease):
                return False
            if not verify_secondary_archive():
                return False
        else:
            if record.get("restore"):
                return False
            archive_evidence = row["evidence"]
        return archive_observation(m, archive_evidence, seal, host) == record["archive"]
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return False
