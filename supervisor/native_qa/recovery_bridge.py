"""Reviewed, candidate-built capture transport for an independent native check.

The independent observer must implement the product format's complete archive
verification. A transport seal alone never establishes product acceptance.
"""
import hashlib
import json
from pathlib import Path
import time

import approved_plan
import governance as gov
from . import contracts as c, guest_jobs, media
from .build import Builds, sha
from .recovery import RecoveryOperation


def contract(check):
    r = check.get("recovery")
    if not isinstance(r, dict) or set(r) != {"operation_id", "media_build", "nbd_sha256",
                                            "target_logical_bytes", "repository_bytes", "capture_job"}:
        raise ValueError("Invalid reviewed native capture contract")
    c.identifier(r["operation_id"])
    c.sha(r["nbd_sha256"])
    guest_jobs.validate(r["capture_job"])
    if not any("{app}" in arg for arg in r["capture_job"]["argv"] + r["capture_job"].get("probe", [])):
        raise ValueError("Capture must invoke the installed candidate")
    if not check.get("guest_job") or check["guest_job"].get("visual_actions") or not check["guest_job"].get("probe"):
        raise ValueError("Recovery requires an independent archive reader and candidate probe")
    guest_jobs.session_job(check["platform"], check["guest_job"])
    if not isinstance(r["media_build"], dict):
        raise ValueError("Reviewed recovery media build is required")
    c.recovery_contract({"version": 3, "operation_id": r["operation_id"], "plan_sha256": "0"*64,
        "media_sha256": "0"*64, "target_access": "read_only", "nbd_sha256": r["nbd_sha256"],
        "target_logical_bytes": r["target_logical_bytes"], "repository_bytes": r["repository_bytes"]})
    return r


def approved(cfg, check):
    binding = cfg["approved_plan"]
    approved_plan.verify(binding["path"], binding["sha256"], binding["compiled"])
    plan = json.loads(Path(binding["path"]).read_text(encoding="utf-8-sig"))
    if check not in plan.get("native_checks", []):
        raise ValueError("Recovery check is absent from the exact approved plan")
    return binding


def archive_observation(manager, evidence, seal):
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
    matches = [a for a in artifacts if a.get("path") == "manifest.json"]
    if len(matches) != 1:
        raise ValueError("Independent archive manifest is missing")
    a = matches[0]
    path = manager.root / a["name"]
    if path.parent != manager.root or sha(path) != a["sha256"]:
        raise ValueError("Independent archive manifest changed")
    manifest = json.loads(path.read_text(encoding="utf-8-sig"))
    data = seal["data"]
    if (observed.get("complete") is not True or observed.get("logical_bytes") != data["logical_bytes"]
            or observed.get("logical_sha256") != data["logical_sha256"]
            or observed.get("snapshot_sha256") != a["sha256"]
            or manifest.get("logical_bytes") != data["logical_bytes"]
            or manifest.get("logical_sha256") != data["logical_sha256"]):
        raise ValueError("Independent archive bytes differ from the stopped source")
    return {"manifest": a, "observation": observed}


def trigger_observation(manager, evidence, lease_id, candidate, config, identity, job):
    """Authenticate the retained diagnostic trigger without treating it as QA."""
    description = manager.describe(evidence)
    if (description["lease"] != lease_id or description["candidate"] != candidate
            or description["purpose"] != "diagnostic" or description["status"] != "passed"):
        return False
    detail = json.loads(Path(description["artifact"]).read_text(encoding="utf-8"))
    if (detail["environment"] != c.digest(config) or detail["test"] != c.digest(["capture-trigger", identity])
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


def run(cfg, p, root, candidate, check, config, source, files, stop, identity, actions):
    r = contract(check)
    binding = approved(cfg, check)
    if p.get("max_active", 2) != 1 or check["platform"] not in ("windows", "linux"):
        raise ValueError("Recovery requires an exclusive desktop lease")
    from .integration import manager
    m = manager(root, p)
    built = Builds(root).resolve(candidate, r["media_build"], source, files, stop)
    artifact = built["artifact"]
    media_path = Path(artifact["path"])
    media_sha = c.sha(artifact["sha256"])
    if built["candidate"] != candidate or sha(media_path) != media_sha:
        raise ValueError("Recovery medium is not bound to this candidate build")
    staged = media.stage(m.root, media_path, media_sha)
    recovery = {"version": 3, "operation_id": r["operation_id"], "plan_sha256": binding["sha256"],
                "media_sha256": media_sha, "repository_bytes": r["repository_bytes"],
                "target_access": "read_only", "nbd_sha256": r["nbd_sha256"],
                "target_logical_bytes": r["target_logical_bytes"]}
    config = dict(config, recovery=recovery)
    if stop():
        raise RuntimeError("Recovery cancelled before lease")
    lease_id = m.acquire(p["project"], check["platform"], candidate, config,
                         check.get("memory_mb", 2048), 3600)
    armed = False
    marker = m.root / "recovery-requests" / (lease_id + ".json")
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
        trigger = m.execute(lease_id, c.digest(["capture-trigger", identity]), r["capture_job"],
                            keep=True, stop=stop, purpose="diagnostic", source=source, files=files)
        if m.describe(trigger)["status"] != "passed":
            raise ValueError("Product capture trigger was not observed")
        gov.atomic(marker, {"lease": lease_id, "phase": "triggered", "candidate": candidate,
                            "trigger": trigger, "approval_sha256": approval_sha})
        while True:
            if stop() or time.time() >= lease["expires"] - 180:
                raise RuntimeError("Recovery interrupted or budget exhausted; reconcile owned lease")
            result = m.continue_recovery(lease_id, approval_sha, candidate, binding["sha256"])
            if result["status"] == "finished":
                break
            if result["status"] != "waiting_for_guest_powerdown":
                raise ValueError("Recovery needs reconciliation")
            time.sleep(1)
        journal = op.journal
        current = json.loads(journal.read_text(encoding="utf-8"))
        if current.get("phase") != "finished":
            raise ValueError("Recovery transport did not finish")
        # The observer is the check's approved independent product-format reader.
        gov.atomic(marker, {"lease": lease_id, "phase": "observing", "candidate": candidate,
                            "journal_sha256": sha(journal), "trigger": trigger})
        budget = actions["timeout"] * (2 if actions.get("probe") else 1) + 120
        if m.lease(lease_id)["expires"] - time.time() < budget:
            raise ValueError("Recovery observer cannot renew the approved lease")
        evidence = m.execute(lease_id, identity, actions, keep=False, stop=stop,
                             purpose="verification", source=source, files=files)
        binding_args = dict(project=p["project"], platform=check["platform"], candidate=candidate,
                            config=config, test_id=identity, actions=actions)
        if not m.verify(evidence, **binding_args):
            raise ValueError("Independent recovery observer receipt did not verify")
        archive = archive_observation(m, evidence, current["capture_seal"])
        record = {"candidate": candidate, "check": check["id"], "plan": binding["sha256"],
                  "lease": lease_id, "approval_sha256": approval_sha, "journal": str(journal),
                  "journal_sha256": sha(journal), "observer": evidence, "archive": archive,
                  "config_sha256": c.digest(config), "trigger": trigger}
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


def verify(cfg, p, root, candidate, check, config, row, identity, actions):
    from .integration import manager
    try:
        r = contract(check)
        binding = approved(cfg, check)
        m = manager(root, p, readonly=True)
        ref = row["recovery"]
        path = Path(ref["path"]).resolve(strict=True)
        if path.parent != m.root / "recovery-receipts" or sha(path) != ref["sha256"]:
            return False
        record = json.loads(path.read_text(encoding="utf-8"))
        if (record["candidate"] != candidate or record["check"] != check["id"]
                or record["plan"] != binding["sha256"] or record["observer"] != row["evidence"]):
            return False
        journal = (m.root / "recovery-data" / c.identifier(record["lease"]) / "operation.json")
        if str(journal) != record["journal"] or sha(journal) != record["journal_sha256"]:
            return False
        data = json.loads(journal.read_text(encoding="utf-8"))
        lease = m.lease(record["lease"])
        approval_path = m.root / "recovery-approvals" / (record["lease"] + ".json")
        if sha(approval_path) != record["approval_sha256"] or data["approval_sha256"] != record["approval_sha256"]:
            return False
        approval = json.loads(approval_path.read_text(encoding="utf-8"))
        expected_binding = c.digest([lease["id"], lease["project"], lease["platform"], candidate,
                                     lease["memory"], lease["expires"], json.loads(lease["config"]),
                                     record["approval_sha256"]])
        if (data["binding"] != expected_binding or approval["lease"] != lease["id"]
                or approval["candidate"] != candidate or approval["contract"] != data["contract"]
                or approval["machine_sha256"] != c.digest(data["machine"])):
            return False
        seal = data["capture_seal"]
        if (data["phase"] != "finished" or data["candidate"] != candidate or data["lease"] != record["lease"]
                or seal["sha256"] != c.digest(seal["data"]) or seal["data"]["candidate"] != candidate
                or seal["data"]["plan_sha256"] != binding["sha256"]
                or seal["data"]["binding"] != expected_binding or seal["data"]["lease"] != lease["id"]
                or seal["data"]["machine_sha256"] != c.digest(data["machine"])
                or seal["data"]["media_sha256"] != data["contract"]["media_sha256"]
                or seal["data"]["logical_bytes"] != r["target_logical_bytes"]):
            return False
        actual = m.evidence_config(row["evidence"])
        if (not actual or c.digest(actual) != record["config_sha256"]
                or {k:v for k,v in actual.items() if k != "recovery"} != config
                or actual["recovery"] != data["contract"]
                or actual["recovery"]["nbd_sha256"] != r["nbd_sha256"]):
            return False
        built = Builds(root).resolve(candidate, r["media_build"])
        if built["candidate"] != candidate or built["artifact"]["sha256"] != actual["recovery"]["media_sha256"]:
            return False
        if not trigger_observation(m, record["trigger"], lease["id"], candidate, actual, identity, r["capture_job"]):
            return False
        if not m.verify(row["evidence"], project=p["project"], platform=check["platform"], candidate=candidate,
                        config=actual, test_id=identity, actions=actions):
            return False
        return archive_observation(m, row["evidence"], seal) == record["archive"]
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return False
