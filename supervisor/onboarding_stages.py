"""Versioned onboarding contract and conservative stage evidence projection."""
from datetime import datetime
import hashlib
import json
from pathlib import Path

import governance as gov

VERSION = 1
EXTERNAL_CAPABILITIES = frozenset({"container.build", "service.database", "service.network", "mobile.device"})
CATALOGUE = {
    "local.restricted": {"role": "independent-runner", "provider": "windows-appcontainer"},
    "web.observe": {"role": "independent-qa", "provider": "native-web"},
    "windows.build": {"role": "restricted-build", "provider": "managed-windows"},
    "linux.build": {"role": "restricted-build", "provider": "managed-linux"},
    "windows.observe": {"role": "independent-qa", "provider": "managed-windows"},
    "linux.observe": {"role": "independent-qa", "provider": "managed-linux"},
    "android.observe": {"role": "independent-qa", "provider": "external"},
    "ios.observe": {"role": "independent-qa", "provider": "external"},
    "container.build": {"role": "restricted-build", "provider": "operator resource"},
    "service.database": {"role": "project-runtime", "provider": "operator resource"},
    "service.network": {"role": "project-runtime", "provider": "operator resource"},
    "mobile.device": {"role": "independent-qa", "provider": "operator resource"},
}


def read(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}


def file_identity(path):
    path = Path(path)
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def profile_directory(directory, profile):
    """Resolve the selected approved revision from the exact active profile."""
    directory = Path(directory)
    profile = Path(profile).resolve()
    binding = read(profile).get("approved_plan") or {}
    if binding.get("path"):
        plan = (profile.parent / binding["path"]).resolve()
        expected = binding.get("sha256")
        if not isinstance(expected, str) or plan.name != "plan.json" or file_identity(plan) != expected:
            raise ValueError("Profile approved plan changed")
        return plan.parent
    return directory


def contract(directory, plan, plan_hash, state, evidence=None, delegation=None):
    """Called only after normal reviewed compilation succeeds."""
    directory = Path(directory)
    requirements = {row["id"]: row for row in plan["requirements"]}
    graph = {}
    for task in plan["tasks"]:
        capabilities = {"local.restricted", *task.get("required_capabilities", [])}
        for rid in task["requirement_ids"]:
            capabilities.update(p + ".observe" for p in requirements[rid].get("native_platforms", []))
            capabilities.update(p + ".observe" for p in plan.get("live_requirements", {}).get(rid, []))
            if rid in plan.get("guest_acceptance", {}):
                capabilities.add(plan["guest_acceptance"][rid] + ".observe")
            capabilities.update(check["platform"] + ".observe" for check in plan.get("native_checks", [])
                                if rid in check.get("requirements", []))
        capabilities.update(p + ".build" for p in ("windows", "linux") if p + ".observe" in capabilities)
        graph[task["id"]] = {"capabilities": sorted(capabilities),
                             "dependencies": task.get("dependencies", []),
                             "requirements": task["requirement_ids"]}
    used = {cap for task in graph.values() for cap in task["capabilities"]}
    receipt = Path(delegation["path"]) if delegation else directory / "delegation-approval.json"
    receipt_hash = file_identity(receipt)
    if delegation and receipt_hash != delegation["sha256"]:
        raise ValueError("Delegated approval record changed")
    approval = {"kind": "delegated" if state.get("delegated") or delegation else "manual",
                "receipt_sha256": receipt_hash}
    if receipt_hash:
        approval["receipt_path"] = str(receipt.resolve())
    value = {"version": VERSION, "plan_sha256": plan_hash,
             "source_id": state.get("source_id"), "source": state.get("source"),
             "objective": state.get("objective"), "mode": state.get("mode"),
             "approval": approval,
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
    pointer = {"identity": identity, "plan_sha256": plan_hash}
    if read(directory / "project-contract.json") != pointer:
        gov.atomic(directory / "project-contract.json", pointer)
    return record


def resource_plan(directory, contract_id, runtime, commands, native_selection, blockers, *, prepared_profile=None):
    """Freeze the concrete local preparation inputs before applying the existing compiler."""
    directory = Path(directory)
    command_path = Path(commands).resolve() if commands else None
    runtime_path = Path(runtime).resolve() if runtime else None
    selection = Path(native_selection) if native_selection else None
    try:
        spec = read(command_path) if command_path and command_path.is_file() else {}
    except (ValueError, OSError):
        spec = {}
    if not isinstance(spec, dict):
        spec = {}
    if prepared_profile:
        spec = read(prepared_profile)
    inputs = {"contract": contract_id,
              "runtime": str(runtime_path) if runtime_path else None,
              "runtime_executable_sha256": file_identity(runtime_path / "python.exe") if runtime_path else None,
              "commands": str(command_path) if command_path else None,
              "commands_sha256": file_identity(command_path) if command_path else None,
              "native_selection": str(selection) if selection else None,
              "native_selection_sha256": file_identity(selection) if selection else None,
              "prepared_profile": str(prepared_profile) if prepared_profile else None,
              "prepared_profile_sha256": file_identity(prepared_profile) if prepared_profile else None}
    nodes = [
        {"id": "runtime", "capability": "local.restricted", "depends_on": [],
         "operation": "pin runtime inventory", "check": "runtime executable and inventory"},
        {"id": "commands", "capability": "local.restricted", "depends_on": ["runtime"],
         "operation": "pin approved commands and toolchains", "check": "restricted command probe"},
        {"id": "dependencies", "capability": "local.restricted", "depends_on": ["commands"],
         "operation": "bind reviewed offline dependency inputs", "check": "pinned dependency inventories"},
        {"id": "profile", "capability": "local.restricted", "depends_on": ["dependencies"],
         "operation": "compile and prepare approved profile", "check": "approved profile verification"}]
    contract = project(directory)
    platforms = set(spec.get("native_qa", {}).get("builds", {}))
    platforms.update(p for p in ("windows", "linux") if p + ".build" in contract["capabilities"])
    for platform in sorted(platforms):
        nodes.append({"id": platform + "-build", "capability": platform + ".build",
                      "depends_on": ["profile"], "operation": "bind reviewed build recipe",
                      "check": "registered matching build role and deployment"})
        nodes.append({"id": platform + "-observe", "capability": platform + ".observe",
                      "depends_on": [platform + "-build"], "operation": "select independent observation role",
                      "check": "candidate-bound role preflight"})
    for cap, details in contract.get("capabilities", {}).items():
        if cap in EXTERNAL_CAPABILITIES:
            nodes.append({"id": cap, "capability": cap, "depends_on": ["profile"],
                          "operation": "bind externally observed resource", "check": "current verified resource receipt",
                          "tasks": details["tasks"]})
    record = {"version": VERSION, "origin": "observed_prepared_profile" if prepared_profile else "preparation",
              "inputs": inputs, "operations": nodes,
              "command_intents": {key: spec.get(key, []) for key in ("test_commands", "validation_commands",
                                  "command_working_directories", "toolchain_roots", "dependency_prerequisites")},
              "blockers": [{"category": "resource", "owner": "operator", "reason": reason} for reason in blockers]}
    identity = gov.digest(record)
    path = directory / "resource-plans" / (identity + ".json")
    if path.exists() and read(path) != record:
        raise ValueError("Saved resource plan changed")
    if not path.exists():
        gov.atomic(path, record)
    gov.atomic(directory / "resource-plan.json", {"identity": identity, "contract": contract_id})
    return {"identity": identity, **record}


def verify_resource_plan(directory, record):
    inputs = record["inputs"]
    if project(directory)["contract_identity"] != inputs["contract"]:
        raise ValueError("Approved contract changed during resource preparation")
    for path, expected in ((inputs["commands"], inputs["commands_sha256"]),
                           (inputs["native_selection"], inputs["native_selection_sha256"]),
                           (inputs.get("prepared_profile"), inputs.get("prepared_profile_sha256")),
                           (str(Path(inputs["runtime"]) / "python.exe") if inputs["runtime"] else None,
                            inputs["runtime_executable_sha256"])):
        if path and file_identity(path) != expected:
            raise ValueError("Reviewed preparation input changed: " + path)
    path = Path(directory) / "resource-plans" / (record["identity"] + ".json")
    if (gov.digest(read(path)) != record["identity"]
            or gov.digest({key: value for key, value in record.items() if key != "identity"}) != record["identity"]):
        raise ValueError("Resource plan identity changed")


def operation_checkpoint(directory, operation, status, **observed):
    """Retain concrete resource operation observations against the selected plan."""
    directory = Path(directory)
    pointer = read(directory / "resource-plan.json")
    identity = pointer.get("identity")
    if not isinstance(identity, str) or len(identity) != 64 or any(c not in "0123456789abcdef" for c in identity):
        return
    plan = read(directory / "resource-plans" / (identity + ".json"))
    if gov.digest(plan) != identity or not any(row["id"] == operation for row in plan["operations"]):
        return
    path = directory / "resource-operations" / identity / (operation + ".json")
    old = read(path)
    record = {"plan": identity, "operation": operation, "status": status, **observed}
    if status == "configured" and old.get("status") in ("verified", "passed") and old.get("profile_sha256") == observed.get("profile_sha256"):
        return
    if old and all(old.get(k) == v for k, v in record.items()):
        return
    history = old.get("history", [])
    if old:
        history.append({k: v for k, v in old.items() if k != "history"})
    gov.atomic(path, {**record, "recorded_at": gov.utc(), "history": history})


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


def operator_measurements(directory, state_dir=None, service_root=None, cfg=None):
    """Project retained service jobs and accepted evidence without counting reads."""
    directory = Path(directory)
    control = Path(service_root) if service_root else directory.parent
    actions = {}
    jobs = {}
    folder = control / "local-jobs"
    if folder.is_dir():
        for child in folder.iterdir():
            if not child.is_dir():
                continue
            record = read(child / "state.json")
            request = read(child / "request.json")
            if record.get("id") != child.name or not request:
                continue
            operation = request.get("operation")
            data = request.get("data") or {}
            if operation in ("approve", "clarify"):
                kind = operation
            elif operation == "submit" and data.get("continue_onboarding"):
                kind = "readiness" if data.get("readiness_only") else "preparation"
            elif operation == "submit" and data.get("mode") in ("adopt", "brief", "guided"):
                kind = "discovery"
            elif operation == "release-check":
                kind = None
            else:
                kind = None
            jobs[child.name] = {"operation": operation, "state": record.get("state"),
                                "created": record.get("created"), "finished": record.get("finished")}
            if kind:
                actions[child.name] = kind
    requests = control / "control-requests"
    if requests.is_dir():
        for path in requests.glob("*.json"):
            receipt = read(path)
            if receipt.get("state") == "completed" and receipt.get("action") in (
                    "pause", "resume", "stop", "qa-request", "infrastructure-installation"):
                actions["control:" + path.stem] = receipt["action"]
    reused, fresh = set(), set()
    resources = {}
    if state_dir:
        root = Path(state_dir)
        for path in root.glob("execution-binding-*.json"):
            record = read(path)
            review = record.get("review") or {}
            if (record.get("status") == "bound" and review
                    and path.stem == "execution-binding-" + gov.digest(review)
                    and review.get("resources_sha256") == gov.digest(review.get("resources"))):
                actions["binding:" + path.stem] = "rebind"
        ledger = read(root / "state.json")
        for decision in ledger.get("decisions", []):
            if decision.get("outcome") != "accepted":
                continue
            if cfg and cfg.get("native_qa") and decision.get("checkpoint"):
                from native_qa import contracts
                from native_qa.build import Builds
                builds = Builds(root)
                for platform, recipe in cfg["native_qa"].get("builds", {}).items():
                    key = contracts.digest([decision["checkpoint"], recipe])
                    receipt = builds.root / key / "receipt.json"
                    if not receipt.is_file() or key in resources:
                        continue
                    try:
                        builds.resolve(decision["checkpoint"], recipe)
                        data = read(receipt)
                        resources[key] = {"platform": platform, "receipt_sha256": file_identity(receipt),
                                          "reused_from": data.get("reused_from")}
                    except (OSError, ValueError, KeyError, TypeError):
                        continue
            for group in (decision.get("validation") or {}).values():
                if not isinstance(group, dict) or not group.get("path") or not group.get("sha256"):
                    continue
                path = Path(group["path"])
                if file_identity(path) != group["sha256"]:
                    continue
                doc = read(path)
                if path.name in ("validation_commands.json", "test_commands.json", "protected_commands.json") and not doc.get("results"):
                    continue
                ref = doc.get("reused_from")
                if ref and file_identity(ref.get("path") or "") == ref.get("sha256"):
                    reused.add((str(path), group["sha256"]))
                elif path.name in ("validation_commands.json", "test_commands.json", "protected_commands.json"):
                    for row in doc.get("results", []):
                        key = (str(path), row.get("check_index"))
                        origin = row.get("reused_from")
                        if origin and file_identity(origin.get("path") or "") == origin.get("sha256"):
                            reused.add(key)
                        elif not origin:
                            fresh.add(key)
                if path.name == "local-verification.json":
                    for row in doc.get("rows", []):
                        ref = row.get("reused_from")
                        key = (str(path), row.get("requirement_id"))
                        if ref and file_identity(ref.get("path") or "") == ref.get("sha256"):
                            reused.add(key)
                        else:
                            fresh.add(key)
    return {"cohort": "retained service jobs and accepted decisions",
            "operator_actions": len(actions) if jobs or actions else None, "actions_by_id": actions,
            "jobs": jobs, "evidence_reused": len(reused) if state_dir else None,
            "evidence_fresh": len(fresh) if state_dir else None,
            "resource_reuse": sum(bool(r["reused_from"]) for r in resources.values()) if resources else None,
            "resource_builds": len(resources) if resources else None, "resource_receipts": resources}


def project(directory, *, service_root=None, profile_path=None):
    """Read-only presentation. Historical profile state is never proof of readiness."""
    directory = Path(directory)
    original = directory
    original_ledger = read(directory / "onboarding-stages.json")
    profile_path = Path(profile_path or original_ledger.get("stages", {}).get("provisioning", {}).get("profile_path")
                        or directory / "profile/project.json").resolve()
    profile = read(profile_path)
    valid_binding = True
    try:
        directory = profile_directory(directory, profile_path)
    except (ValueError, OSError, TypeError, KeyError):
        valid_binding = False
    state = read(directory / "onboarding.json")
    pointer = read(directory / "project-contract.json")
    plan_hash = file_identity(directory / "plan.json")
    identity = pointer.get("identity")
    reviewed = {}
    if (valid_binding and isinstance(identity, str) and len(identity) == 64 and all(c in "0123456789abcdef" for c in identity)
            and pointer.get("plan_sha256") == plan_hash):
        candidate = read(directory / "project-contracts" / (identity + ".json"))
        if (candidate.get("plan_sha256") == plan_hash and candidate.get("identity") == identity
                and gov.digest({k: v for k, v in candidate.items() if k != "identity"}) == identity):
            approval = candidate.get("approval", {})
            receipt = Path(approval.get("receipt_path") or directory / "delegation-approval.json").resolve()
            bound = (profile.get("approved_plan") or {}).get("delegation")
            if approval.get("kind") == "delegated":
                matches = approval.get("receipt_sha256") and approval["receipt_sha256"] == file_identity(receipt)
                record = read(receipt) if matches else {}
                if (matches
                        and record.get("mode") == "delegated" and record.get("plan_sha256") == plan_hash
                        and record.get("authority") == candidate.get("objective")
                        and record.get("source") == candidate.get("source")
                        and record.get("review", {}).get("accepted") is True
                        and (not profile or (bound and (profile_path.parent / bound["path"]).resolve() == receipt
                                             and bound["sha256"] == approval["receipt_sha256"]))):
                    reviewed = candidate
            elif not bound and approval.get("receipt_sha256") == file_identity(receipt):
                reviewed = candidate
    ledger = read(directory / "onboarding-stages.json")
    stages = ledger.get("stages", {})
    active_plan = (profile.get("approved_plan") or {}).get("sha256")
    if active_plan and plan_hash != active_plan:
        reviewed = {}
    configured_identity = None
    current_cfg = None
    if profile.get("mode") == "project" and stages.get("readiness"):
        try:
            import agency
            import project_runner
            current_cfg = agency.config_from(profile_path, validate=False)
            configured_identity = project_runner.check_configuration(current_cfg)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError):
            current_cfg = None
            configured_identity = None
    result = []
    for name in ("discovery", "provisioning", "readiness"):
        row = dict(stages.get(name, {"status": "pending"}))
        profile_hash = file_identity(profile_path)
        profile_changed = row.get("profile_sha256") and row["profile_sha256"] != profile_hash
        local_compatible = name == "readiness" and configured_identity is not None and row.get("identity") == configured_identity
        if row.get("identity") and (not reviewed or row.get("contract") != identity
                                    or profile_changed and not local_compatible
                                    or name == "readiness" and configured_identity and not local_compatible):
            row["status"] = "stale"
        if name == "readiness" and row.get("status") == "local verified" and configured_identity is None:
            row.update(status="unknown", reason="Current execution configuration identity could not be established")
        if local_compatible and current_cfg and row.get("native_roles") and row["status"] != "stale":
            from native_qa.integration import guest_role_key
            roles = {}
            for platform, record in row["native_roles"].items():
                try:
                    matches = record.get("key") == guest_role_key(current_cfg["native_qa"], platform)
                except (OSError, ValueError, KeyError, TypeError):
                    matches = False
                roles[platform] = record if matches else dict(record, status="stale")
            row["native_roles"] = roles
        if row.get("evidence_sha256"):
            path = row.get("local", {}).get("independent_runner", {}).get("evidence")
            if not path or file_identity(path) != row["evidence_sha256"]:
                row["status"] = "stale"
        result.append({"id": name, **row})
    planning_progress = read(directory / "planning-progress.json") or read(original / "planning-progress.json")
    if reviewed:
        result[0].update(status="approved", identity=identity)
    elif active_plan and plan_hash != active_plan:
        result[0]["status"] = "historical approval"
    elif pointer:
        result[0]["status"] = "stale"
    elif state.get("stage") in ("approved", "prepared", "launched", "completed"):
        result[0]["status"] = "legacy approval"
    elif planning_progress.get("questions"):
        result[0].update(status="awaiting clarification",
                         blockers=[{"category": "intent", "owner": "operator", "reason": question}
                                   for question in planning_progress["questions"]])
    elif state.get("stage") == "manual-approval":
        result[0]["status"] = "review required"
    elif state:
        result[0]["status"] = "discovery in progress"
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
    resource_pointer = read(directory / "resource-plan.json")
    resource_identity = resource_pointer.get("identity")
    resources = {}
    if (reviewed and resource_pointer.get("contract") == identity and isinstance(resource_identity, str)
            and len(resource_identity) == 64 and all(c in "0123456789abcdef" for c in resource_identity)):
        candidate = read(directory / "resource-plans" / (resource_identity + ".json"))
        if gov.digest(candidate) == resource_identity:
            operations = []
            for operation in candidate.get("operations", []):
                observed = read(directory / "resource-operations" / resource_identity / (operation["id"] + ".json"))
                local_match = observed.get("configuration_sha256") and observed["configuration_sha256"] == configured_identity
                if ((observed.get("profile_sha256") and observed["profile_sha256"] != file_identity(profile_path) and not local_match)
                        or (observed.get("evidence_sha256") and (not observed.get("evidence_path")
                            or file_identity(observed["evidence_path"]) != observed["evidence_sha256"]))):
                    observed = dict(observed, status="stale")
                operations.append({**operation, "status": observed.get("status", "pending"), "observation": observed})
            resources = {"identity": resource_identity, "origin": candidate.get("origin"), "operations": operations,
                         "blockers": candidate.get("blockers", [])}
    planning_calls = planning_progress.get("planning_accounting", [])
    measurements = []
    for row in result:
        transitions = [old for old in ledger.get("history", []) if old.get("stage") == row["id"]
                       and old.get("contract") == identity] + [row]
        timestamps = [datetime.fromisoformat(item["recorded_at"]) for item in transitions if item.get("recorded_at")]
        elapsed = (timestamps[-1] - timestamps[0]).total_seconds() if len(timestamps) > 1 else None
        active_seconds = 0.0
        active_start = None
        completed_intervals = 0
        waiting_seconds = 0.0
        wait_intervals = 0
        wait_start = None
        for item in transitions:
            at = datetime.fromisoformat(item["recorded_at"]) if item.get("recorded_at") else None
            if not at:
                continue
            if item.get("status") in ("blocked", "awaiting clarification", "review required"):
                wait_start = wait_start or at
            elif wait_start is not None:
                waiting_seconds += max(0, (at - wait_start).total_seconds())
                wait_intervals += 1
                wait_start = None
            if item.get("status") == "running":
                active_start = active_start or at
            elif active_start is not None:
                active_seconds += max(0, (at - active_start).total_seconds())
                completed_intervals += 1
                active_start = None
        measurements.append({"stage": row["id"], "elapsed_checkpoint_seconds": elapsed,
                             "active_operation_seconds": active_seconds if completed_intervals else None,
                             "active_interval_open": active_start is not None,
                             "wait_seconds": waiting_seconds if wait_intervals else None,
                             "wait_interval_open": wait_start is not None,
                             "unknown_seconds": max(0, elapsed - active_seconds - waiting_seconds)
                             if elapsed is not None and active_start is None and wait_start is None else None,
                             "recorded_transitions": len(timestamps)})
    state_dir = None
    if current_cfg:
        state_dir = current_cfg.get("state_dir")
    return {"version": VERSION, "contract_identity": identity if reviewed else None, "active_plan_sha256": active_plan,
            "stages": result, "capabilities": capabilities, "measurements": measurements, "resource_plan": resources,
            "operator_measurements": operator_measurements(directory, state_dir, service_root or original.parent, current_cfg),
            "planning_calls": planning_calls, "clarifications": len(state.get("clarifications", [])),
            "graph": reviewed.get("graph", {}), "history": ledger.get("history", []),
            "previous_plan_stages": original_ledger if directory != original else None}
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
        raise ValueError("Approved reference evidence is unavailable")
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
        external = next((r for r in state.get("references", []) if r["path"] == ref), None)
        if ref == "client-handoff":
            external = state.get("handoff")
        if ref == "client-spec":
            external = state.get("spec")
        row = {"id": ref, "requirements": ids, "provenance": state["intake_evidence_sha256"],
               "required": bool(external), "source_sha256": external.get("sha256") if external
               else evidence.get("file_hashes", {}).get(ref)}
        if external and file_identity(external["path"]) != external.get("sha256"):
            rows.append(dict(row, status="conflict"))
            continue
        if not external and ref not in evidence.get("file_hashes", {}) and value is None:
            rows.append(dict(row, status="unavailable"))
            continue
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
