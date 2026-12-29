"""Single persisted v2 execution state and deterministic event admission."""
from copy import deepcopy
from pathlib import Path

from supervisor import governance, engineering_plan
from supervisor.project_contract import (
    contract_sha256, criterion_key, read_json, required_criteria,
    validate_result_binding, validate_message, validate_contract,
)


def initialize(contract, project_id, approval_ref, checkpoint, checkpoint_git_modes=None):
    contract = validate_contract(contract)
    criteria = required_criteria(contract)
    return {
        "version": 2, "project_id": project_id, "contract_sha256": contract_sha256(contract),
        "approval_ref": approval_ref, "generation": 0, "status": "idle",
        "checkpoint": checkpoint, "checkpoint_git_modes": checkpoint_git_modes or {},
        "active_sprint_id": None,
        "sprints": _work_ledger(contract.get("roadmap", []), criteria),
        "active": None, "pending_operation": None, "blocker": None,
        "criteria": {criterion_key(row): {
            "criterion_id": row["id"], "target_key": row["target_key"],
            "sprint_id": row["sprint_id"], "expected_sha256": governance.digest(row),
            "status": "deferred" if row["sprint_id"] and row["checkpoint"] == "final" else "pending",
            "records": [], "current_evidence": None,
            "candidate_manifest_sha256": None,
            "disposition_reason": row.get("defer_reason", "not observed"),
        } for row in criteria},
        "completion": None, "processed_results": {}, "last_transition": None,
        "reconciliation_required": False, "last_result": None, "cycle": 0,
    }


def _work_ledger(units, criteria=()):
    deferred = {}
    for row in criteria:
        if row["sprint_id"] and row["checkpoint"] == "final":
            deferred.setdefault(row["sprint_id"], []).append(criterion_key(row))
    return {unit["id"]: {
        "disposition": "ready", "outcome_dispositions": {},
        "retained_candidate": None, "assignments": [], "split_tasks": [],
        "strategy": "normal", "strategy_history": [], "progress": {},
        "deferred_criteria": deferred.get(unit["id"], []),
        "defects": [], "accepted_candidate": None,
    } for unit in units}


def adopt(contract, state, result):
    pending = state["pending_operation"]
    if (state["sprints"] or state.get("engineering_plan") or state["active"] or not pending
            or state["blocker"] or state["reconciliation_required"] or result["status"] != "planned"
            or pending["purpose"] != "planning" or result["operation_id"] != pending["operation_id"]
            or result["assignment_id"] != pending["attempts"][-1]):
        raise ValueError("Planning result does not match pending work")
    units = engineering_plan.materialize(contract, result["proposal"])
    state = deepcopy(state)
    state["engineering_plan"] = deepcopy(result)
    state["sprints"] = _work_ledger(units)
    owners = {cid: u["id"] for u in result["proposal"]["units"] for cid in u["criterion_ids"]}
    for row in state["criteria"].values():
        row["sprint_id"] = owners[row["criterion_id"]]
    state["pending_operation"] = None
    engineering_plan.roadmap(contract, state)
    return validate(state)


def _invalid_delivery(state):
    return state["status"] == "delivered" and (
        not state["completion"]
        or state["active"]
        or state["blocker"]
        or state["pending_operation"]
        or state["reconciliation_required"]
        or not any(row["status"] in ("blocked", "skipped") for row in state["criteria"].values())
        or any(row["status"] not in ("passed", "owner_checked", "blocked", "skipped") for row in state["criteria"].values())
    )


def _valid_owner(state, row):
    if row["sprint_id"] is None:
        return not state["sprints"] and not state.get("engineering_plan") and row["status"] == "pending"
    return row["sprint_id"] in state["sprints"]


def validate(state):
    validate_message("sprint_state.schema", state)
    if state.get("version") != 2 or type(state.get("generation")) is not int:
        raise ValueError("invalid v2 state")
    if state["active_sprint_id"] is not None and state["active_sprint_id"] not in state["sprints"]:
        raise ValueError("unknown active sprint")
    if state["active"]:
        if not state["pending_operation"] or (
            state["active"]["operation_id"] != state["pending_operation"]["operation_id"]
        ):
            raise ValueError("active claim has no matching operation")
    for key, row in state["criteria"].items():
        if not _valid_owner(state, row) or key != governance.canonical(
            [row["criterion_id"], row["target_key"]]).decode():
            raise ValueError("criterion ledger key or ancestry mismatch")
        if row["status"] in ("passed", "owner_checked") and (not row["current_evidence"] or not row["candidate_manifest_sha256"]):
            raise ValueError("accepted criterion lacks current evidence")
    if _invalid_delivery(state):
        raise ValueError("invalid delivery with testing gaps")
    if state["status"] == "completed" and (
        not state["completion"] or state["active"] or state["blocker"] or state["pending_operation"] or state["reconciliation_required"] or
        any(row["status"] not in ("passed", "owner_checked") for row in state["criteria"].values())
    ):
        raise ValueError("completion invariant violated")
    return state


def load(path):
    return validate(read_json(path))


def commit(path, state, expected_generation):
    path = Path(path)
    if path.exists() and load(path)["generation"] != expected_generation:
        raise ValueError("stale state generation")
    if not path.exists() and expected_generation != -1:
        raise ValueError("state does not exist")
    state = deepcopy(state)
    state["generation"] = expected_generation + 1
    governance.atomic(path, validate(state))
    return state


def apply_event(state, event):
    """Pure protocol transitions; receipt verification precedes admission."""
    state = deepcopy(state)
    kind = event["kind"]
    if kind == "control":
        if event["signal"] in ("pause", "stop"):
            state["status"] = "interrupted" if state["active"] else {
                "pause": "paused", "stop": "stopped"
            }[event["signal"]]
            state["reconciliation_required"] = bool(state["active"])
        else:
            if state["active"] or state["reconciliation_required"]:
                raise ValueError("reconciliation required")
            state["status"] = "blocked" if state["blocker"] else "running"
    elif kind == "claim":
        if state["active"] or state["reconciliation_required"]:
            raise ValueError("operation already owned")
        if event["claim"]["operation_id"] != event["operation"]["operation_id"]:
            raise ValueError("assignment claim and logical operation mismatch")
        state["active"] = deepcopy(event["claim"])
        state["pending_operation"] = deepcopy(event["operation"])
        state["active_sprint_id"] = event["operation"]["sprint_id"]
        state["cycle"] += 1
    elif kind == "result":
        binding, result = event["binding"], event["result"]
        validate_message("assignment_binding", binding)
        validate_result_binding(binding, result)
        if binding["project_id"] != state["project_id"] or binding["contract_sha256"] != state["contract_sha256"]:
            raise ValueError("result project and approval identity mismatch")
        identifier = binding["assignment_id"]
        digest = governance.digest(result)
        previous = state["processed_results"].get(identifier)
        if previous:
            if previous["digest"] != digest:
                raise ValueError("conflicting result")
            return state
        if (not state["active"] or state["active"]["assignment_id"] != identifier or
            state["active"]["operation_id"] != binding["operation_id"] or
            state["active_sprint_id"] != binding["sprint_id"]):
            raise ValueError("stale result")
        state["processed_results"][identifier] = {"digest": digest, "disposition": result["status"]}
        state["last_result"] = event["result_ref"]
        state["active"] = None
    elif kind == "reconciled":
        if not event["boundary_released"]:
            raise ValueError("owned effects unresolved")
        state["active"] = None
        state["reconciliation_required"] = False
    else:
        raise ValueError(f"unknown event kind {kind}")
    state["last_transition"] = {"kind": kind, "at": event["at"], "id": event["id"]}
    return validate(state)


def execution_order(contract, state):
    overlay = state.get("execution_overlay")
    units = engineering_plan.roadmap(contract, state)
    order = [s["id"] for s in units]
    deps = {s["id"]: set(s.get("depends_on", [])) for s in units}
    if overlay:
        if overlay["contract_sha256"] != contract_sha256(contract):
            raise ValueError("stale execution overlay")
        order = list(overlay["ordered_sprint_ids"])
        if len(order) != len(units) or set(order) != set(deps):
            raise ValueError("incomplete execution overlay")
        for edge in overlay["added_dependencies"]:
            if edge["sprint_id"] not in deps or edge["requires_sprint_id"] not in deps:
                raise ValueError("unknown execution dependency")
            deps[edge["sprint_id"]].add(edge["requires_sprint_id"])
        _check_dependencies(order, deps)
    return order, deps


def _check_dependencies(proposed, new_deps):
    positions = {sid: n for n, sid in enumerate(proposed)}
    if any(positions[dep] >= positions[sid] for sid, ds in new_deps.items() for dep in ds):
        raise ValueError("cyclic or out-of-order technical dependency")


def _validate_order(proposed, new_deps, units, edge_set, deps):
    _check_dependencies(proposed, new_deps)
    original = {s["id"]: set(s.get("depends_on", [])) for s in units}
    if any((sid, dep) not in edge_set and dep not in original[sid] for sid, ds in deps.items() for dep in ds):
        raise ValueError("cannot remove committed technical dependency")


def revise_execution(contract, state, proposal, proposal_ref):
    order, deps = execution_order(contract, state)
    revision = state.get("execution_overlay", {}).get("revision", 0)
    proposed = proposal["ordered_sprint_ids"]
    if proposal["base_revision"] != revision or len(proposed) != len(order) or set(proposed) != set(order):
        raise ValueError("stale or incomplete technical revision")
    locked = {sid for sid, row in state["sprints"].items() if row["disposition"] == "accepted"}
    if state["active_sprint_id"]:
        locked.add(state["active_sprint_id"])
    if any(order.index(sid) != proposed.index(sid) for sid in locked):
        raise ValueError("cannot move active or accepted sprint")
    edges = proposal["added_dependencies"]
    edge_set = {(e["sprint_id"], e["requires_sprint_id"]) for e in edges}
    if len(edge_set) != len(edges):
        raise ValueError("duplicate technical dependency")
    new_deps = {sid: set(ds) for sid, ds in deps.items()}
    for sid, dep in edge_set:
        if sid not in deps or dep not in deps or sid == dep:
            raise ValueError("unknown or self technical dependency")
        if sid in locked and dep not in deps[sid]:
            raise ValueError("cannot change active or accepted dependencies")
        new_deps[sid].add(dep)
    _validate_order(proposed, new_deps, engineering_plan.roadmap(contract, state), edge_set, deps)
    state["execution_overlay"] = {"revision": revision + 1, "contract_sha256": state["contract_sha256"],
        "ordered_sprint_ids": list(proposed), "added_dependencies": deepcopy(edges), "proposal_ref": proposal_ref}
    return state


USAGE_COUNTERS = ("model_tokens", "cost_usd", "active_seconds", "wait_seconds",
                  "wall_seconds", "provider_launches", "child_workers", "model_calls")


def record_usage(state, identity, counters, at):
    """Fold an immutable observation once, including unsuccessful attempts."""
    usage = state.setdefault("usage", {"events": {}, "totals": {}, "observability": {}, "first_at": at})
    event = {"counters": counters, "at": at}
    if identity in usage["events"]:
        if usage["events"][identity] != event:
            raise ValueError("conflicting usage observation")
        return
    usage["events"][identity] = event
    for name in USAGE_COUNTERS:
        values = [row["counters"].get(name) for row in usage["events"].values()]
        known = [v for v in values if v is not None]
        usage["totals"][name] = sum(known) if known else None
        usage["observability"][name] = ("unknown" if not known else
                                        "known" if len(known) == len(values) else "partial")
    from datetime import datetime
    usage["totals"]["wall_seconds"] = max(0, (datetime.fromisoformat(at) -
        datetime.fromisoformat(usage["first_at"])).total_seconds())
    usage["observability"]["wall_seconds"] = "known"


def budget_hold(contract, state, now):
    """Return an actionable prerequisite for limits that cannot be enforced."""
    from datetime import datetime
    budget = contract["authority"].get("budget", {})
    usage = state.get("usage", {})
    totals = usage.get("totals", {})
    # Current Codex and provider transports do not enforce token, cost or
    # launch reservations. A hard grant cannot be treated as a soft estimate.
    for name in ("model_tokens", "cost_usd", "provider_launches", "child_concurrency"):
        if name in budget:
            return f"Configured {name} ceiling requires an enforceable runtime reservation and measurement"
    if "active_seconds" in budget:
        if totals.get("active_seconds", 0) is None:
            return "Configured active_seconds ceiling requires complete active-time measurements"
        if (totals.get("active_seconds") or 0) >= budget["active_seconds"]:
            return "Configured active_seconds ceiling exhausted; approved resource revision required"
    if "wall_seconds" in budget and usage.get("first_at"):
        elapsed = (datetime.fromisoformat(now) - datetime.fromisoformat(usage["first_at"])).total_seconds()
        if elapsed >= budget["wall_seconds"]:
            return "Configured wall_seconds ceiling exhausted; approved resource revision required"
    elif budget.get("wall_seconds") == 0:
        return "Configured wall_seconds ceiling exhausted; approved resource revision required"
    return None
