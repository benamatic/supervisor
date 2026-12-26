"""Versioned onboarding contract and conservative stage evidence projection."""
from datetime import datetime
import hashlib
import json
from pathlib import Path

import governance as gov

VERSION = 1
CATALOGUE = {
    "local.restricted": {"role": "independent-runner", "provider": "windows-appcontainer"},
    "web.observe": {"role": "independent-qa", "provider": "native-web"},
    "windows.build": {"role": "restricted-build", "provider": "managed-windows"},
    "linux.build": {"role": "restricted-build", "provider": "managed-linux"},
    "windows.observe": {"role": "independent-qa", "provider": "managed-windows"},
    "linux.observe": {"role": "independent-qa", "provider": "managed-linux"},
    "android.observe": {"role": "independent-qa", "provider": "external"},
    "ios.observe": {"role": "independent-qa", "provider": "external"},
}


def read(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}


def file_identity(path):
    path = Path(path)
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def contract(directory, plan, plan_hash, state, evidence=None):
    """Called only after normal reviewed compilation succeeds."""
    directory = Path(directory)
    existing = project(directory)
    if existing["contract_identity"]:
        prior = read(directory / "project-contracts" / (existing["contract_identity"] + ".json"))
        if prior.get("plan_sha256") == plan_hash and prior.get("source_id") == state.get("source_id"):
            return prior
    requirements = {row["id"]: row for row in plan["requirements"]}
    graph = {}
    for task in plan["tasks"]:
        capabilities = {"local.restricted"}
        for rid in task["requirement_ids"]:
            capabilities.update(p + ".observe" for p in requirements[rid].get("native_platforms", []))
            capabilities.update(check["platform"] + ".observe" for check in plan.get("native_checks", [])
                                if rid in check.get("requirements", []))
        capabilities.update(p + ".build" for p in ("windows", "linux") if p + ".observe" in capabilities)
        graph[task["id"]] = {"capabilities": sorted(capabilities),
                             "dependencies": task.get("dependencies", []),
                             "requirements": task["requirement_ids"]}
    used = {cap for task in graph.values() for cap in task["capabilities"]}
    value = {"version": VERSION, "plan_sha256": plan_hash,
             "source_id": state.get("source_id"), "source": state.get("source"),
             "objective": state.get("objective"), "mode": state.get("mode"),
             "approval": {"kind": "delegated" if state.get("delegated") else "manual",
                          "receipt_sha256": file_identity(directory / "delegation-approval.json")},
             "intake_sha256": state.get("intake_evidence_sha256"),
             "references": state.get("references", []),
             "intake_inputs": {key: state[key] for key in ("spec", "acceptance_matrix", "handoff") if state.get(key)},
             "constraints": {key: state.get(key) for key in ("scope", "decision_policy", "editable_scope", "desktop_scope", "source_excludes")},
             "acceptance_ids": (evidence or {}).get("required_ids", []),
             "requirements": plan["requirements"], "tasks": plan["tasks"],
             "checks": plan["checks"], "adoption": plan.get("adoption"),
             "command_intents": plan.get("project_commands"),
             "capabilities": {cap: CATALOGUE.get(cap, {"provider": "unavailable"}) for cap in sorted(used)},
             "graph": graph}
    identity = gov.digest(value)
    record = {"identity": identity, **value}
    path = directory / "project-contracts" / (identity + ".json")
    if path.exists() and read(path) != record:
        raise ValueError("Reviewed project contract differs")
    if not path.exists():
        gov.atomic(path, record)
    gov.atomic(directory / "project-contract.json", {"identity": identity, "plan_sha256": plan_hash})
    return record


def checkpoint(directory, stage, identity, status, **details):
    """Persist an operation transition and retain preceding attempts."""
    directory = Path(directory)
    path = directory / "onboarding-stages.json"
    ledger = read(path) or {"version": VERSION, "stages": {}, "history": []}
    previous = ledger["stages"].get(stage)
    current = {"identity": identity, "status": status, **details}
    if previous and all(previous.get(k) == v for k, v in current.items()):
        return
    if previous:
        ledger["history"].append({"stage": stage, **previous})
    current["recorded_at"] = gov.utc()
    ledger["stages"][stage] = current
    gov.atomic(path, ledger)


def project(directory):
    """Read-only presentation. Historical profile state is never proof of readiness."""
    directory = Path(directory)
    state = read(directory / "onboarding.json")
    pointer = read(directory / "project-contract.json")
    plan_hash = file_identity(directory / "plan.json")
    identity = pointer.get("identity")
    reviewed = {}
    if (isinstance(identity, str) and len(identity) == 64 and all(c in "0123456789abcdef" for c in identity)
            and pointer.get("plan_sha256") == plan_hash):
        candidate = read(directory / "project-contracts" / (identity + ".json"))
        if (candidate.get("plan_sha256") == plan_hash and candidate.get("identity") == identity
                and gov.digest({k: v for k, v in candidate.items() if k != "identity"}) == identity
                and candidate["approval"].get("receipt_sha256") == file_identity(directory / "delegation-approval.json")):
            reviewed = candidate
    ledger = read(directory / "onboarding-stages.json")
    stages = ledger.get("stages", {})
    profile_path = Path(stages.get("provisioning", {}).get("profile_path") or directory / "profile/project.json")
    profile = read(profile_path)
    active_plan = (profile.get("approved_plan") or {}).get("sha256")
    if active_plan and plan_hash != active_plan:
        reviewed = {}
    result = []
    for name in ("discovery", "provisioning", "readiness"):
        row = dict(stages.get(name, {"status": "pending"}))
        profile_hash = file_identity(profile_path)
        if row.get("identity") and (not reviewed or row.get("contract") != identity
                                    or row.get("profile_sha256") and row["profile_sha256"] != profile_hash):
            row["status"] = "stale"
        if row.get("evidence_sha256"):
            path = row.get("local", {}).get("independent_runner", {}).get("evidence")
            if not path or file_identity(path) != row["evidence_sha256"]:
                row["status"] = "stale"
        result.append({"id": name, **row})
    if reviewed:
        result[0].update(status="approved", identity=identity)
    elif active_plan and plan_hash != active_plan:
        result[0]["status"] = "historical approval"
    elif state.get("stage") in ("approved", "prepared", "launched", "completed"):
        result[0]["status"] = "legacy approval"
    capabilities = {cap: dict(spec, status="required", tasks=[tid for tid, task in reviewed.get("graph", {}).items()
                                                               if cap in task["capabilities"]])
                    for cap, spec in reviewed.get("capabilities", {}).items()}
    provisioning, readiness = result[1:]
    for cap, spec in capabilities.items():
        if provisioning["status"] == "configured":
            if cap == "local.restricted" or cap.split(".")[0] in provisioning.get("resources", {}).get("native_platforms", []):
                spec["status"] = "configured"
        if readiness["status"] == "local verified" and cap == "local.restricted":
            spec["status"] = "observed restricted probe"
        role = readiness.get("native_roles", {}).get(cap.split(".")[0], {})
        if readiness["status"] == "local verified" and cap.endswith(".observe") and role.get("status") == "passed":
            spec["status"] = "observed role preflight"
    planning_calls = read(directory / "planning-progress.json").get("planning_accounting", [])
    measurements = []
    for row in result:
        transitions = [old for old in ledger.get("history", []) if old.get("stage") == row["id"]
                       and old.get("contract") == identity] + [row]
        timestamps = [datetime.fromisoformat(item["recorded_at"]) for item in transitions if item.get("recorded_at")]
        elapsed = (timestamps[-1] - timestamps[0]).total_seconds() if len(timestamps) > 1 else None
        measurements.append({"stage": row["id"], "elapsed_checkpoint_seconds": elapsed,
                             "recorded_transitions": len(timestamps)})
    return {"version": VERSION, "contract_identity": identity if reviewed else None, "active_plan_sha256": active_plan,
            "stages": result, "capabilities": capabilities, "measurements": measurements,
            "planning_calls": planning_calls, "clarifications": len(state.get("clarifications", [])),
            "graph": reviewed.get("graph", {}), "history": ledger.get("history", [])}
def task_references(cfg, task):
    """Select only approved requirement references from immutable intake evidence."""
    binding = cfg.get("approved_plan") or {}
    if not binding.get("path") or not task.get("requirement_ids"):
        return None
    plan = read(binding["path"])
    if file_identity(binding["path"]) != binding.get("sha256"):
        raise ValueError("Approved plan changed before reference selection")
    directory = Path(binding["path"]).parent
    state = read(directory / "onboarding.json")
    evidence_path = directory / "intake-evidence.json"
    if not state.get("intake_evidence_sha256") or not evidence_path.is_file():
        return None
    if file_identity(evidence_path) != state["intake_evidence_sha256"]:
        raise ValueError("Frozen intake reference evidence changed")
    evidence = read(evidence_path)
    mappings = plan.get("adoption", {}).get("requirements", {})
    selected = {}
    for rid in task["requirement_ids"]:
        for ref in mappings.get(rid, {}).get("refs", []):
            selected.setdefault(ref, []).append(rid)
    budget = 24000
    rows = []
    for ref, ids in sorted(selected.items()):
        value = evidence.get("excerpts", {}).get(ref)
        row = {"id": ref, "requirements": ids, "provenance": state["intake_evidence_sha256"]}
        if value is None:
            row["status"] = "unavailable_excerpt"
        elif budget <= 0:
            row["status"] = "budget_exhausted"
        else:
            limit = min(budget, 8000)
            row.update(status="excerpt" if len(value) > limit else "available", text=value[:limit])
            budget -= len(row["text"])
        rows.append(row)
    return {"version": VERSION, "plan_sha256": binding["sha256"], "references": rows}
