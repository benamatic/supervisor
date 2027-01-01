"""Authoritative decision and dispatch loop for approved v2 projects."""
from __future__ import annotations

import sys
import os
import platform
import time
import uuid
from pathlib import Path

from supervisor import department_prompts, engineering_plan, engineering_flow
from supervisor import governance, sprint_state, qa_activity
from supervisor.project_contract import (
    contract_sha256, criterion_key, required_criteria, validate_contract, validate_message, read_json, model_value, model_schema
)
from supervisor.sprint_runtime import (
    Runtime, candidate_deliveries, config, file_ref, profile_inputs, seal_snapshot, snapshot_for,
    verified_ref, verify_deliverable_artifact, runtime_prerequisite
)


def agency_module():
    # Existing runtime is also used through the raw script entry point.
    path = str(Path(__file__).parent)
    if path not in sys.path:
        sys.path.insert(0, path)
    import agency
    return agency


def next_action(contract, state, facts, control_signal, now):
    def action(kind, reason, **details):
        return {"kind": kind, "reason": reason, "sprint_id": state["active_sprint_id"], **details}
    if not facts.get("integrity_verified") or state["reconciliation_required"]:
        return action("reconcile", "integrity or ownership requires reconciliation")
    if control_signal in ("pause", "stop"):
        return action(control_signal, "operator control")
    if state.get("workflow_decision"):
        return action("wait", "Operator decision required at the Engineering review limit")
    if state["active"]:
        return action("wait", "owned assignment in progress")
    if state["blocker"]:
        if facts.get("retry_ready"):
            return action("retry", "verified readiness", operation_id=state["blocker"]["blocked_operation"]["operation_id"])
        from supervisor.blocker_recovery import assists_qa
        if facts.get("recovery_eligible") and assists_qa(state["blocker"]):
            return action("recovery", "blocked operation")
        return action("blocked", "manual resolution required")
    if "requirements" in contract and not engineering_plan.roadmap(contract, state):
        pending = state["pending_operation"]
        if pending and (pending["purpose"] != "planning" or pending["kind"] != "engineering"):
            raise ValueError("Implementation requires an adopted Engineering roadmap")
        return action("planning", "Engineering must allocate approved criteria")
    if state["pending_operation"]:
        operation = state["pending_operation"]
        return action(operation["kind"], "pending operation", operation_id=operation["operation_id"])
    if state["status"] in ("completed", "delivered"):
        return action("completed", "completed")
    accepted = {sid for sid, sprint in state["sprints"].items() if sprint["disposition"] == "accepted"}
    order, dependencies = sprint_state.execution_order(validate_contract(contract), state)
    for sid in order:
        if sid not in accepted and dependencies[sid] <= accepted:
            return {**action("engineering", "next original sprint"), "sprint_id": sid}
    if len(accepted) == len(state["sprints"]):
        return action("final_evaluate", "all original sprints accepted")
    return action("blocked", "no eligible sprint")


def accept_project(contract, approval, profile):
    """Bind exact trusted receipt and initial source identity under ownership."""
    checked, receipt = profile_inputs(profile)
    if contract_sha256(checked) != contract_sha256(contract) or approval != receipt:
        raise ValueError("stale or mismatched approval")
    agency = agency_module()
    cfg = config(profile)
    source, root = Path(cfg["source_root"]), Path(cfg["state_dir"])
    root.mkdir(parents=True, exist_ok=True)
    with agency.ownership(cfg, root):
        state_file = root / "state.json"
        if state_file.exists():
            state = sprint_state.load(state_file)
            if state["approval_ref"] != profile["approval"]:
                raise ValueError("another approval owns this project")
            if not agency.same_tree(agency.snapshot(cfg), snapshot_for(state["checkpoint"])):
                raise ValueError("source changed since admitted checkpoint")
            return state
        if receipt["source_id"] is None:
            if checked["project"]["mode"] != "new":
                raise ValueError("existing source requires measured approval identity")
            if source.exists() and (not source.is_dir() or any(source.iterdir())):
                raise ValueError("new project destination is occupied")
            source.mkdir(parents=True, exist_ok=True)
        actual = agency.snapshot(cfg)
        if receipt["source_id"] is not None and actual["source_id"] != receipt["source_id"]:
            raise ValueError("source changed during review")
        checkpoint = seal_snapshot(actual, root / "initial-candidate.json")
        state = sprint_state.initialize(checked, profile["project_id"], profile["approval"],
                                        checkpoint, actual.get("git_modes"))
        return sprint_state.commit(state_file, state, -1)


def operation(kind, sprint_id, *, candidate=None, criteria=None, instruction=None, purpose="sprint"):
    return {"operation_id": str(uuid.uuid4()), "kind": kind, "sprint_id": sprint_id,
            "purpose": purpose, "requested_criteria": criteria or [], "instruction": instruction,
            "candidate": candidate, "attempts": [], "retry_of": None,
            "recovery_history": [], "recovery_retries": 0}


def _event(kind, **fields):
    return {"kind": kind, "id": str(uuid.uuid4()), "at": governance.utc(), **fields}


def _save(path, state):
    return sprint_state.commit(path, state, state["generation"])


def _stage_from(agency, cfg, cycle, baseline, retained, stop):
    stage = cycle / "stage"
    origin = dict(cfg, source_root=retained["stage"]) if retained else cfg
    snapshot = snapshot_for(retained["identity"]) if retained else baseline
    if not agency.same_tree(agency.snapshot(origin), snapshot):
        raise ValueError("retained stage identity changed")
    agency.make_stage(origin, snapshot, stage, cycle, stop)
    return stage


def _binding(state, contract, pending, stage):
    previous = pending["attempts"][-1] if pending["attempts"] else None
    return {
        "schema_version": 1, "assignment_id": str(uuid.uuid4()),
        "project_id": state["project_id"], "contract_sha256": state["contract_sha256"],
        "sprint_id": pending["sprint_id"], "operation_id": pending["operation_id"],
        "attempt_no": len(pending["attempts"]) + 1, "parent_assignment_id": previous,
        "department": pending["kind"], "purpose": pending["purpose"],
        "baseline": state["checkpoint"], "candidate": pending["candidate"],
        "criterion_keys": pending["requested_criteria"],
        "authority_sha256": governance.digest(contract["authority"]),
        "workspace_root": str(stage), "created_at": governance.utc(),
    }


def _blocked(state, pending, reason, ref=None):
    previous = state.get("blocker")
    state["status"] = "blocked"
    state["blocker"] = {
        "id": str(uuid.uuid4()), "signature": governance.digest([pending["kind"], reason]),
        "blocked_operation": pending, "assignment_id": (pending["attempts"] or [None])[-1],
        "original_sprint_id": pending["sprint_id"], "candidate": pending["candidate"],
        "checkpoint": state["checkpoint"], "criterion_keys": pending["requested_criteria"],
        "department": pending["kind"], "category": "runtime", "reason": reason,
        "prerequisite": reason, "observed_error": reason, "failed_action": pending["kind"],
        "evidence_refs": [ref] if ref else [], "attempts": list(pending.get("recovery_history", [])),
        "retry_count": pending.get("recovery_retries", max(0, len(pending["attempts"]) - 1)),
        "recovery_enabled": pending["kind"] == "qa", "first_seen_at": governance.utc(), "last_seen_at": governance.utc(),
    }
    if previous and previous["blocked_operation"]["operation_id"] == pending["operation_id"]:
        state["blocker"]["attempts"] = previous["attempts"]
        state["blocker"]["first_seen_at"] = previous["first_seen_at"]
    if pending["sprint_id"]:
        state["sprints"][pending["sprint_id"]]["disposition"] = "blocked"
    return state



def _repair_hold(state, pending, sid, reason, evidence):
    """An exhausted product strategy is a Supervisor stop, never a QA outage."""
    if pending["kind"] == "qa":
        pending = operation("engineering", sid, candidate=pending["candidate"],
                            criteria=pending["requested_criteria"])
        state["pending_operation"] = pending
    _blocked(state,pending,reason,evidence)
    state["blocker"].update(category="product_repair",recovery_enabled=False)
    return state


def _knowledge_fingerprint(cfg, contract, blocker):
    return {"signature": blocker["signature"], "capability": blocker["department"],
            "supervisor_version": "0.4.9", "platform": platform.system().lower(),
            "provider_fingerprint": governance.digest(cfg.get("native_qa", {})),
            "toolchain_fingerprint": governance.digest(cfg.get("recovery", {}).get("runtime_profile") or cfg.get("execution_worker", {})),
            "project_constraints_sha256": governance.digest({
                "constraints": contract["constraints"], "authority": contract["authority"],
                "criterion_keys": blocker["criterion_keys"]})}


def _knowledge_context(cfg, contract, blocker, cycle):
    from supervisor.blocker_recovery import compatible_knowledge, knowledge_path, load_knowledge
    store = knowledge_path(cfg.get("settings_root"))
    compatible = compatible_knowledge(load_knowledge(store), _knowledge_fingerprint(cfg, contract, blocker))
    refs = []
    for record in compatible:
        path = cycle / "evidence" / ("compatible-remedy-" + governance.digest(record) + ".json")
        governance.atomic(path, record)
        refs.append(file_ref(path))
    return refs


def _learn_verified_retry(cfg, contract, pending, state):
    """Only a subsequently admitted normal result verifies the prior remedy."""
    from supervisor.blocker_recovery import append_knowledge, knowledge_path
    retry = pending.get("retry_of")
    if not retry:
        return
    root = Path(cfg["state_dir"])
    result_path = verified_ref(retry, [root])
    result = read_json(result_path)
    if "runtime_readiness_ref" in result:
        return
    assignment_file = result_path.with_name("department-assignment.json")
    assignment = read_json(assignment_file)
    blocker = assignment["blocker"]
    if (result["status"] != "retry_ready" or
        result["retry"]["operation_id"] != pending["operation_id"] or
        result["retry"]["candidate_manifest_sha256"] != (pending["candidate"] or {}).get("manifest_sha256")):
        raise ValueError("Recovery knowledge retry binding mismatch")
    passed_actions = [action for action in result["actions"] if action["operation"] in ("probe_runtime", "prepare_runtime") and action["result"] == "passed"]
    if not passed_actions:
        return
    # Host-derived normalized remedy; no model diagnostic text or credentials.
    record = {**_knowledge_fingerprint(cfg, contract, blocker), "schema_version": 1,
              "id": governance.digest([state["project_id"], pending["operation_id"], result["assignment_id"]]),
              "cause": "Pinned execution readiness prerequisite",
              "remedy": [{"operation": action["operation"], "target_class": "pinned_runtime"} for action in passed_actions],
              "outcome": "verified", "evidence_refs": [retry, state["last_result"]],
              "verified_at": state["last_transition"]["at"], "origin_project_id": state["project_id"]}
    append_knowledge(knowledge_path(cfg.get("settings_root")), record,
                     verify_nonsecret=lambda item: item == record, verified_retry=True)


def _observe_usage(state, cycle, claim, started):
    usage = state.get("usage", {})
    identity = claim["assignment_id"]
    if identity in usage.get("events", {}):
        return
    invocations = [read_json(p) for p in cycle.glob("*.invocation.json")]
    tokens = [v.get("usage") for v in invocations]
    costs = [v.get("cost_usd") for v in invocations]
    measured_tokens = (sum(v["input_tokens"] + v["output_tokens"] for v in tokens)
                       if tokens and all(v and "input_tokens" in v and "output_tokens" in v for v in tokens) else None)
    measured_cost = sum(costs) if costs and all(type(v) in (int, float) for v in costs) else None
    sprint_state.record_usage(state, identity, {"model_tokens": measured_tokens, "cost_usd": measured_cost,
        "active_seconds": max(0, time.monotonic() - started), "wait_seconds": None,
        "provider_launches": None, "child_workers": None, "model_calls": len(invocations)}, governance.utc())


def _needs_candidate(pending, retained):
    return (
        pending["kind"] in ("qa", "recovery")
        and retained
        and pending["candidate"]
        and (retained["identity"]["manifest_sha256"] == pending["candidate"]["manifest_sha256"])
    )


def _engineering_context(cfg, progress, state, pending, contract, root):
    sprint = state["sprints"][pending["sprint_id"]]
    # The coordinator verified this approval before issuing the assignment.
    environment = dict(constraints=contract["constraints"], qa_policy=contract["project"]["qa_policy"],
                       local_approval=dict(status="approved", receipt_sha256=state["approval_ref"]["sha256"],
                                           contract_sha256=state["contract_sha256"],
                                           local_execution=contract["authority"]["local_execution"]))
    if cfg.get("execution_worker"):
        environment["tools"] = cfg["execution_worker"]
    if plan := state.get("engineering_plan"):
        environment["engineering_team"] = plan["team"]
        if sprint.get("review_followup"):
            environment["review_followup"] = True
        if len(plan["proposal"]["units"]) > 1:
            environment["roadmap"] = plan["proposal"]["units"]
    web = (cfg.get("native_qa") or {}).get("builds", {}).get("web", {})
    deployment = web.get("deployment", {})
    if deployment.get("kind") == "web":
        environment["web_deployment"] = dict(
            build_command=web["command"], build_output=web["output"], entrypoint=deployment["entrypoint"],
            target=deployment["target"], persistent_data_path="/data" if deployment.get("persistent_data") else None)
    handoff = sprint.get("latest_handoff_ref")
    if handoff:
        verified_ref(handoff, [root])
    return dict(contract_ref=cfg["contract"], authority_ref=cfg["contract"], progress_ref=file_ref(progress),
                baseline_ref=file_ref(state["checkpoint"]["identity_file"]), environment=environment,
                completed_dependencies=[k for k, s in state["sprints"].items() if s["disposition"] == "accepted"],
                roadmap=engineering_plan.roadmap(contract, state), execution_overlay=state.get("execution_overlay"),
                instruction=pending["instruction"], latest_handoff_ref=handoff)


def _requested_checkpoint(checkpoint_requested, stop, agency, root, cycle):
    return (
        checkpoint_requested is not None
        and not stop()
        and not agency.pending_worker_records(root)
        and not _engine_process_pending(cycle)
    )


def _claim_department(agency, cfg, root, path, state, contract, pending, stop):
    from supervisor import engineering
    from supervisor import functional_qa
    from supervisor import blocker_recovery

    sid = pending["sprint_id"]
    sprint = state["sprints"].get(sid, {})
    retained = sprint.get("retained_candidate")
    baseline = snapshot_for(state["checkpoint"])
    cycle = root / "runs" / f"cycle-{state['cycle']+1:06d}-{uuid.uuid4().hex[:8]}"
    cycle.mkdir(parents=True)
    (cycle / "evidence").mkdir()
    use_retained_stage = _needs_candidate(pending, retained)
    stage = Path(retained["stage"]) if use_retained_stage else cycle / "stage"
    binding = _binding(state, contract, pending, stage)
    validate_message("assignment_binding", binding)
    governance.atomic(cycle / "assignment.json", binding)
    binding_ref = file_ref(cycle / "assignment.json")
    pending["attempts"].append(binding["assignment_id"])
    claim = {"assignment_id": binding["assignment_id"], "operation_id": binding["operation_id"],
             "binding_ref": binding_ref, "kind": pending["kind"], "phase": "claimed",
             "directory": str(cycle), "stage": str(stage), "base": state["checkpoint"],
             "started_at": governance.utc(), "leases": [], "journal": None}
    state = sprint_state.apply_event(state, _event("claim", claim=claim, operation=pending))
    if "usage" not in state:
        state["usage"] = {"events": {}, "totals": {}, "observability": {}, "first_at": claim["started_at"]}
    state = _save(path, state)
    governance.append(root, {"id": governance.digest([binding["assignment_id"], "claimed"]),
        "event": "assignment_claimed", "attempt_id": cycle.name, "run_id": state["project_id"],
        "assignment_id": binding["assignment_id"], "operation_id": binding["operation_id"],
        "binding_ref": binding_ref, "state_generation": state["generation"]})

    def check_stop(exc, diagnostic):
        if stop() and not agency.pending_worker_records(root):
            state["active"] = None
            state["status"] = "paused" if agency.control(root) == "pause" else "stopped"
        elif agency.pending_worker_records(root):
            state["status"] = "interrupted"
            state["reconciliation_required"] = True
        else:
            state["active"] = None
            _blocked(state, pending, str(exc), file_ref(diagnostic))

    try:
        if not use_retained_stage:
            _stage_from(agency, cfg, cycle, baseline, retained if pending["kind"] == "engineering" else None, stop)
    except Exception as exc:
        diagnostic = cycle / "evidence" / "stage-error.json"
        governance.atomic(diagnostic, {"assignment_id": binding["assignment_id"], "error": str(exc)})
        check_stop(exc, diagnostic)
        return _save(path, state), None, cycle
    started = time.monotonic()
    request_path = cycle / "evidence" / "checkpoint-request.json"
    checkpoint_requested = None
    if pending["kind"] == "engineering":
        governance.atomic(request_path, {"assignment_id": binding["assignment_id"], "requested": False})
    def assignment_stop():
        nonlocal checkpoint_requested
        if stop():
            return True
        from datetime import datetime
        budget = contract["authority"].get("budget", {})
        if "wall_seconds" in budget and (datetime.now().astimezone() -
                datetime.fromisoformat(state["usage"]["first_at"])).total_seconds() >= budget["wall_seconds"]:
            return True
        if "active_seconds" in budget and ((state["usage"]["totals"].get("active_seconds") or 0) +
                time.monotonic() - started) >= budget["active_seconds"]:
            return True
        if pending["kind"] != "engineering" or pending["purpose"] == "planning":
            return False
        from supervisor.sprint_steering import DEFAULT_POLICY, trial_start
        policy = {**DEFAULT_POLICY, **cfg.get("steering", {})}
        progress = sprint["progress"]
        prior = progress.get("active_seconds", 0)
        # Intervals are the measured persisted active union; incomplete turns
        # are bounded by the live monotonic clock.
        from datetime import datetime
        prior = max(prior, sum((datetime.fromisoformat(row["end"]) - datetime.fromisoformat(row["start"])).total_seconds()
                       for row in progress.get("intervals", []) if row["kind"] == "engineering" and row.get("end")))
        elapsed = prior + time.monotonic() - started
        strategy = sprint["strategy"]
        if strategy == "normal":
            exceeded = (elapsed >= policy["engineering_active_allowance_s"] or
                        elapsed - progress.get("active_seconds_at_progress", 0) >= policy["no_progress_window_s"])
        else:
            exceeded = elapsed - trial_start(progress) >= policy[
                "split_trial_active_s" if strategy == "split" else "redesign_trial_active_s"]
        if exceeded and checkpoint_requested is None:
            checkpoint_requested = time.monotonic()
            governance.atomic(request_path, {"assignment_id": binding["assignment_id"], "strategy": strategy,
                "active_seconds": elapsed, "checkpoint_grace_s": policy["checkpoint_grace_s"], "requested": True, "requested_at": governance.utc()})
        return checkpoint_requested is not None and time.monotonic() - checkpoint_requested >= policy["checkpoint_grace_s"]
    runtime = Runtime(agency, cfg, cycle, stage, baseline, contract, binding, assignment_stop)
    progress = cycle / "evidence" / "progress.json"
    governance.atomic(progress, sprint)
    if pending["purpose"] == "planning":
        adapter, context = engineering_plan, {"config": cfg}
    elif pending["kind"] == "engineering":
        adapter = engineering
        context = _engineering_context(cfg, progress, state, pending, contract, root)
    elif pending["kind"] == "qa":
        qa_activity.note(runtime, "start")
        adapter = functional_qa
        candidate = pending["candidate"]
        delivery = next(candidate_deliveries(state, candidate), {})
        if not delivery and pending["purpose"] == "final":
            from supervisor.completion import ProfileEvidenceReader
            records = ProfileEvidenceReader(cfg, contract).verified_delivery(contract, state, candidate)
            if records:
                delivery = {k: v for k, v in records[0].items() if k not in ("location", "candidate_manifest_sha256")}
        scope = dict(authority_ref=cfg["contract"], candidate_read_only=True,
                     runtime=cfg.get("execution_worker", {}), scratch_root=str(cycle / "scratch"))
        if ref := contract["project"].get("assurance", {}).get("oracle_ref"):
            verified_ref(ref, [Path(ref["path"]).parent])
            scope["oracle_ref"] = ref
        context = dict(candidate=candidate, delivery=delivery, test_scope=scope,
                       project=dict(id=state["project_id"], objective=contract["objective"],
                                    contract_ref=cfg["contract"], context_refs=contract["context"]),
                       context_refs=[dict(path=r["path"], sha256=r["sha256"]) for r in contract["context"]])
    else:
        adapter = blocker_recovery
        grants = [{"operation": "inspect_diagnostics", "target": "blocked_operation"}]
        if runtime_prerequisite(state["blocker"]["reason"]):
            grants.append({"operation": "probe_runtime", "target": "pinned_runtime"})
            if cfg.get("recovery", {}).get("runtime_profile") and not cfg.get("execution_worker"):
                grants.append({"operation": "prepare_runtime", "target": "pinned_runtime"})
        context = dict(contract_ref=cfg["contract"], blocker=state["blocker"], boundary_released=True,
            verified_manual_condition=bool(pending.get("retry_of")),
            knowledge_refs=_knowledge_context(cfg, contract, state["blocker"], cycle),
            recovery_enabled=qa_activity.enabled(cfg),
            scope={"authority_ref": cfg["contract"],
                   "allowed_actions": grants,
                   "readonly_candidate_ref": pending["candidate"], "authorized_scratch_root": str(cycle / "scratch")})

    def check_workers(cycle, binding, exc, diagnostic):
        if agency.pending_worker_records(root) or _engine_process_pending(cycle):
            state["status"] = "interrupted"
            state["reconciliation_required"] = True
        else:
            state["active"] = None
            if stop():
                state["status"] = "paused" if agency.control(root) == "pause" else "stopped"
            elif pending["kind"] == "recovery":
                state["blocker"]["attempts"].append(
                    {
                        "assignment_id": binding["assignment_id"],
                        "status": "unresolved",
                        "reason": str(exc),
                        "evidence_refs": [file_ref(diagnostic)],
                        "finished_at": governance.utc(),
                    }
                )
                state["pending_operation"] = state["blocker"]["blocked_operation"]
                state["status"] = "blocked"
            else:
                _blocked(state, pending, str(exc), file_ref(diagnostic))

    try:
        assignment = adapter.make_assignment(contract, binding, binding_ref, context)
        governance.atomic(cycle / "department-assignment.json", assignment)
        state["active"]["phase"] = "running"
        state = _save(path, state)
        if pending["kind"] == "recovery":
            request = runtime.invoke("recovery", "recovery_action_request",
                department_prompts.for_call(runtime, "recovery_action_request"), assignment)
            adapter.dispatch_action(assignment, request, runtime)
        if pending["kind"] == "qa":
            from supervisor import final_qa, qa_feedback
            observer = adapter
            if contract["project"].get("qa_policy"):
                observer = final_qa if pending["purpose"] == "final" else qa_feedback
            outcome = {"result": observer.execute(assignment, runtime)}
            qa_activity.note(runtime, "submit")
        else:
            outcome = adapter.execute(assignment, runtime)
        _observe_usage(state, cycle, claim, started)
        result = outcome["result"]
        result_file = cycle / "department-result.json"
        governance.atomic(result_file, result)
        if agency.pending_worker_records(root):
            raise RuntimeError("worker boundary has not been released")
        state = sprint_state.apply_event(state, _event("result", binding=binding, result=result,
                                                       result_ref=file_ref(result_file)))
        if sid:
            sprint = state["sprints"][sid]
            sprint["assignments"].append(binding["assignment_id"])
            progress_state = sprint["progress"]
            progress_state.setdefault("intervals", []).append({
                "kind": pending["kind"], "start": claim["started_at"], "end": governance.utc(),
                "assignment_id": binding["assignment_id"]})
        governance.append(root, {"id": governance.digest([binding["assignment_id"], "result"]),
            "event": "assignment_admitted", "attempt_id": cycle.name, "run_id": state["project_id"],
            "assignment_id": binding["assignment_id"], "operation_id": binding["operation_id"],
            "receipt": file_ref(result_file), "disposition": result["status"]})
        return state, outcome, cycle
    except Exception as exc:
        _observe_usage(state, cycle, claim, started)
        diagnostic = cycle / "evidence" / "dispatch-error.json"
        governance.atomic(diagnostic, {"assignment_id": binding["assignment_id"], "error": str(exc)})
        if (_requested_checkpoint(checkpoint_requested, stop, agency, root, cycle)):
            from supervisor.sprint_steering import advance_strategy
            state["active"] = None
            candidate = runtime.capture_candidate(assignment, {})
            current_sprint = state["sprints"][sid]
            current_sprint["retained_candidate"] = {"identity": candidate, "stage": str(stage), "delivery": {}}
            current_sprint["assignments"].append(binding["assignment_id"])
            timing = {"now": governance.utc(), "intervals": [{"kind": "engineering",
                "start": claim["started_at"], "end": governance.utc(), "assignment_id": binding["assignment_id"]}]}
            steering = advance_strategy(contract, current_sprint, {"kind": "heartbeat", "verified": True,
                "assignment_id": binding["assignment_id"], "at": governance.utc(),
                "evidence_refs": [file_ref(request_path), file_ref(diagnostic)]}, timing, cfg.get("steering"))
            for key in ("strategy", "strategy_history", "progress"):
                current_sprint[key] = steering[key]
            if steering.get("blocker"):
                _repair_hold(state, pending, sid, steering["reason"], file_ref(diagnostic))
            else:
                state["pending_operation"] = operation("engineering", sid, instruction=steering["instruction"])
                state["status"] = "running"
                current_sprint["disposition"] = "engineering"
            state = _save(path, state)
            return state, {"checkpoint_steered": True}, cycle
        check_workers(cycle, binding, exc, diagnostic)
        return _save(path, state), None, cycle
    finally:
        from supervisor import qa_python
        qa_python.release(runtime)


def _qa_keys(contract, state, sid):
    return [{"criterion_id": row["id"], "target_key": row["target_key"]}
            for row in required_criteria(contract)
            if (row["sprint_id"] == sid and (
                row["checkpoint"] == "sprint" or state["criteria"][criterion_key(row)]["status"] == "failed"
            )) or row.get("defer_until") == sid]


def ready_operation(state, sid, candidate):
    keys = engineering_plan.feedback_keys(state, sid)
    return operation("qa" if keys else "promote", sid, candidate=candidate, criteria=keys)


def _engineering_result(contract, state, pending, outcome, cycle, cfg=None):
    result = outcome["result"]
    if pending.get("purpose") == "planning":
        return sprint_state.adopt(contract, state, result)
    sprint = state["sprints"][pending["sprint_id"]]
    if result.get("plan_revision"):
        try:
            sprint_state.revise_execution(contract, state, result["plan_revision"], state["last_result"])
        except ValueError as error:
            # A rejected ordering suggestion cannot undo the admitted candidate or replace the last valid plan.
            governance.atomic(Path(cycle) / "plan-revision-rejected.json",
                              {"reason": str(error), "result_ref": state["last_result"]})
    if result.get("continuation"):
        handoff = Path(cycle) / "coordinator-handoff.json"
        governance.atomic(handoff, {"project_id": state["project_id"], "contract_sha256": state["contract_sha256"],
            "sprint_id": pending["sprint_id"], "assignment_id": result["assignment_id"],
            "operation_id": pending["operation_id"], "candidate": outcome.get("candidate"),
            "checkpoint": state["checkpoint"], "result_ref": state["last_result"],
            "accepted_criteria": [k for k,v in state["criteria"].items() if v["status"] == "passed"],
            "pending_criteria": [k for k,v in state["criteria"].items() if v["status"] != "passed"],
            "continuation": result["continuation"]})
        sprint["latest_handoff_ref"] = file_ref(handoff)
    sprint["outcome_dispositions"] = {row["id"]: row["status"] for row in result["outcomes"]}
    if outcome.get("candidate"):
        sprint["retained_candidate"] = {
            "identity": outcome["candidate"], "stage": str(cycle / "stage"),
            "delivery": result.get("delivery", {}),
        }
        if focus := result.get("feedback_criterion"):
            retained = sprint["retained_candidate"]
            retained["feedback_criterion"] = focus
            if result["status"] == "in_progress":
                retained["feedback_next_step"] = result["next_step"]["description"]
    if result.get("split"):
        sprint["split_tasks"] = result["split"]["tasks"]
    if outcome.get("review"):
        engineering_flow.request_revision(state, pending, outcome, operation)
        return state
    if result["status"] == "candidate_ready" or result.get("feedback_criterion"):
        if result["status"] == "candidate_ready":
            sprint.pop("review_followup", None)
            sprint.pop("review_revisions", None)
        sprint["disposition"] = "awaiting_qa"
        if contract["project"].get("qa_policy"):
            state["pending_operation"] = ready_operation(state, pending["sprint_id"], outcome["candidate"])
        else:
            state["pending_operation"] = operation(
                "qa", pending["sprint_id"], candidate=outcome["candidate"],
                criteria=_qa_keys(contract, state, pending["sprint_id"]))
    elif result["status"] == "blocked":
        _blocked(state, pending, result["blocker"]["reason"], state["last_result"])
    else:
        from supervisor.sprint_steering import advance_strategy, failure_key
        event = {"kind": "progress", "verified": True, "assignment_id": result["assignment_id"],
                 "verified_criterion_keys": sorted(k for k,v in state["criteria"].items()
                    if v["sprint_id"] == pending["sprint_id"] and v["status"] == "passed"),
                 "at": governance.utc(), "evidence_refs": [state["last_result"]]}
        if result["status"] == "split_proposed":
            event["kind"] = "split_proposed"
        elif result["status"] == "failed":
            failure = result["failure"]
            if failure["category"] != "behavior":
                return _blocked(state, pending, failure["description"], state["last_result"])
            event.update(kind="engineering_failed",
                candidate_manifest_sha256=(outcome.get("candidate") or state["checkpoint"])["manifest_sha256"],
                failure_keys=[failure_key(pending["sprint_id"], failure["outcome_ids"], failure["category"],
                     "approved implementation behavior", failure["description"], {})])
        decision = advance_strategy(contract, sprint, event, {"now": governance.utc()}, (cfg or {}).get("steering"))
        for key in ("strategy", "strategy_history", "progress"):
            sprint[key] = decision[key]
        if decision["blocker"]:
            return _repair_hold(state, pending, pending["sprint_id"], decision["reason"], state["last_result"])
        sprint["disposition"] = "engineering"
        instruction = decision["instruction"]
        if (instruction["action"] == "continue" and result["status"] == "in_progress"
                and any(c["result"] == "failed" for c in result.get("checks", []))):
            failed = dict(result_ref=state["last_result"], next_step=result["next_step"])
            instruction = dict(instruction, prior_attempts=[*instruction["prior_attempts"], failed],
                message="Resolve the previous failed checks and recheck the retained candidate before readiness.")
        state["pending_operation"] = operation("engineering", pending["sprint_id"], instruction=instruction)
    return state



def _update_evidence(row, ledger):
    refs = [ref for obs in row["observations"] for ref in obs["evidence_refs"]]
    ledger["records"].extend(ref for ref in refs if ref not in ledger["records"])
    ledger["status"] = row["status"]
    ledger["current_evidence"] = refs[0] if refs else None


def _failed_final_review(pending, contract, result):
    return (
        pending["purpose"] == "final"
        and contract["project"].get("qa_policy")
        and all(
            r["status"] != "blocked" or r["blocker"]["prerequisite"] == "QA capability unavailable"
            for r in result["results"]
        )
    )


def _qa_result(contract, state, pending, outcome, cfg, cycle):
    from supervisor.sprint_steering import advance_strategy, failure_key
    result = outcome["result"]
    sid = pending["sprint_id"]
    if pending["purpose"] == "sprint" and contract["project"].get("qa_policy"):
        sprint = state["sprints"][sid]
        if (result["status"] not in ("feedback_reviewed", "feedback_revise", "feedback_blocked")
                or result["criterion_keys"] != pending["requested_criteria"]
                or result["candidate_manifest_sha256"] != sprint["retained_candidate"]["identity"]["manifest_sha256"]):
            raise ValueError("Feedback outside its assigned unit or candidate")
        if result["status"] == "feedback_blocked":
            return _blocked(state, pending, result["summary"], state["last_result"])
        remaining = sprint["retained_candidate"].get("feedback_next_step")
        if remaining or result["status"] == "feedback_revise":
            # Feedback spends real Engineering time but earns neither proof nor a break/fix round.
            decision = advance_strategy(contract, sprint, {"kind": "heartbeat", "assignment_id": result.get("assignment_id")},
                                        {"now": governance.utc()}, cfg.get("steering"))
            for key in ("strategy", "strategy_history", "progress"):
                sprint[key] = decision[key]
            if decision["blocker"]:
                return _repair_hold(state, pending, sid, decision["reason"], state["last_result"])
            sprint["disposition"] = "engineering"
            instruction = decision["instruction"]
            instruction["message"] += "\nIndependent feedback only. Inspect and address any concerns. " + result["summary"]
            if remaining:
                instruction["message"] += "\nContinue the retained work. " + remaining
            state["pending_operation"] = operation("engineering", sid, instruction=instruction)
        else:
            state["pending_operation"] = operation("promote", sid, candidate=pending["candidate"],
                                                   criteria=pending["requested_criteria"])
        return state
    failures = []
    for row in result["results"]:
        key = criterion_key(row)
        ledger = state["criteria"][key]
        _update_evidence(row, ledger)
        ledger["candidate_manifest_sha256"] = result["candidate_manifest_sha256"]
        ledger["disposition_reason"] = row["observed"]
        if row["status"] == "failed":
            failures.append(row)
    if result["status"] == "blocked" and not failures:
        if _failed_final_review(pending, contract, result):
            missing = [r for r in result["results"] if r["status"] == "blocked"]
            for row in missing:
                state["criteria"][criterion_key(row)]["records"].append(state["last_result"])
            reason = f"Independent QA could not verify {len(missing)} criteria. " + missing[0]["observed"][:600]
            return _blocked(state, pending, reason, state["last_result"])
        details = next(row["blocker"] for row in result["results"] if row["status"] == "blocked")
        _blocked(state, pending, details["reason"], state["last_result"])
        return state

    if not failures and pending["purpose"] == "final":
        state["pending_operation"] = None
        state["active_sprint_id"] = None
        return state

    if sid is None:
        # Repair one original unit at a time. Keep all other findings in the ledger.
        affected = {state["criteria"][criterion_key(row)]["sprint_id"] for row in failures}
        sid = next(unit["id"] for unit in engineering_plan.roadmap(contract, state) if unit["id"] in affected)
        failures = [r for r in failures if state["criteria"][criterion_key(r)]["sprint_id"] == sid]

    sprint = state["sprints"][sid]
    now = governance.utc()
    manifest = result["candidate_manifest_sha256"]
    event = dict(verified=True, assignment_id=result["assignment_id"], at=now,
                 verified_criterion_keys=sorted(k for k, v in state["criteria"].items()
                                                if v["sprint_id"] == sid and v["status"] == "passed"))
    if failures:
        if pending["purpose"] == "final":
            candidate = pending["candidate"]
            sprint["retained_candidate"] = dict(identity=candidate, stage=str(cycle / "stage"),
                                                delivery=next(candidate_deliveries(state, candidate), {}))
        sprint["defects"].extend(failures)
        keys = [failure_key(sid, [{"criterion_id": row["id"], "target_key": row["target_key"]}],
                            "behavior", state["criteria"][criterion_key(row)]["expected_sha256"],
                            row["observed"], row["target"]) for row in failures]
        event.update(kind="qa_failed", candidate_manifest_sha256=manifest, failure_keys=keys, defects=failures)
    else:
        event.update(kind="progress", progress_markers=[
            dict(kind="criterion_proof", identity=governance.digest([row["id"], row["target_key"], manifest]),
                 evidence_ref=state["criteria"][criterion_key(row)]["current_evidence"], at=now)
            for row in result["results"] if row["status"] == "passed"])

    steering = advance_strategy(contract, sprint, event, {"now": now}, cfg.get("steering"))
    sprint["progress"] = steering["progress"]
    if not failures:
        state["pending_operation"] = operation("promote", sid, candidate=pending["candidate"],
                                               criteria=pending["requested_criteria"])
        return state
    sprint.update(strategy=steering["strategy"], strategy_history=steering["strategy_history"], disposition="repair")
    state["active_sprint_id"] = sid
    if steering.get("blocker"):
        _repair_hold(state, pending, sid, steering["reason"], state["last_result"])
    else:
        state["pending_operation"] = operation("engineering", sid, instruction=steering["instruction"])
    return state


def _promote_candidate(agency, cfg, root, path, state, contract, stop):
    pending = state["pending_operation"]
    sid = pending["sprint_id"]
    sprint = state["sprints"][sid]
    retained = sprint["retained_candidate"]
    target = snapshot_for(retained["identity"])
    stage = Path(retained["stage"])
    base = snapshot_for(state["checkpoint"])
    if not agency.same_tree(agency.snapshot(agency.stage_config(cfg, stage, base)), target):
        raise ValueError("staged candidate changed after QA")
    keys = {(row["criterion_id"], row["target_key"]) for row in pending["requested_criteria"]}
    feedback = {(row["criterion_id"], row["target_key"]) for row in engineering_plan.feedback_keys(state, sid)}
    if feedback and keys != feedback:
        raise ValueError("Independent feedback QA required before promotion")
    feedback_ref = None
    if feedback:
        last = read_json(verified_ref(state["last_result"], [root]))
        if last["status"] != "passed":  # Preserve an already admitted pre-upgrade checkpoint.
            admitted = state["processed_results"].get(last["assignment_id"])
            if (last["status"] != "feedback_reviewed" or retained.get("feedback_next_step")
                    or admitted != dict(digest=governance.digest(last), disposition=last["status"])
                    or last["assignment_id"] != sprint["assignments"][-1]
                    or last["sprint_id"] != sid or last["contract_sha256"] != state["contract_sha256"]
                    or last["project_id"] != state["project_id"] or last["criterion_keys"] != pending["requested_criteria"]
                    or last["candidate_manifest_sha256"] != retained["identity"]["manifest_sha256"]):
                raise ValueError("Independent feedback does not match this candidate")
            feedback_ref = state["last_result"]
            keys = set()  # Feedback never supplies criterion evidence.
    if not contract["project"].get("qa_policy") and not keys:
        raise ValueError("Sprint acceptance evidence required")
    from supervisor.observation_evidence import verify_receipt
    from types import SimpleNamespace
    def verify(ref):
        return verified_ref(ref, [root])
    reader = SimpleNamespace(config=cfg, verify_evidence=verify, contract=contract)
    for row in state["criteria"].values():
        if (row["criterion_id"], row["target_key"]) in keys:
            if row["status"] != "passed" or row["candidate_manifest_sha256"] != retained["identity"]["manifest_sha256"]:
                raise ValueError("candidate lacks independent QA acceptance")
            receipt = verify_receipt(row["current_evidence"], reader)
            if receipt["status"] != "passed" or receipt["candidate_manifest_sha256"] != retained["identity"]["manifest_sha256"]:
                raise ValueError("current observation does not prove candidate")
    artifacts = retained["delivery"].get("artifacts", [])
    if any(not verify_deliverable_artifact(item, retained["identity"], stage) for item in artifacts):
        raise ValueError("Staged deliverable artifact differs from candidate inventory")
    cycle = root / "runs" / f"cycle-{state['cycle']+1:06d}-{uuid.uuid4().hex[:8]}"
    cycle.mkdir(parents=True)
    proof = cycle / "promotion-proof.json"
    governance.atomic(proof, {"candidate": retained["identity"], "operation_id": pending["operation_id"],
                              "artifacts": artifacts, **({"feedback_ref": feedback_ref} if feedback_ref else {}),
                              "criterion_evidence": [row["current_evidence"] for row in state["criteria"].values()
                                if (row["criterion_id"], row["target_key"]) in keys]})
    identity = {**retained["identity"], "proof_path": str(proof)}
    state["active"] = {"assignment_id": str(uuid.uuid4()), "operation_id": pending["operation_id"],
                       "kind": "promote", "phase": "promoting", "directory": str(cycle),
                       "stage": str(stage), "base": state["checkpoint"], "started_at": governance.utc()}
    state["cycle"] += 1
    state = _save(path, state)
    agency.promote(cfg, state, root, cycle, base, target, stage,
                   {"id": sid, "scope": contract["authority"]["editable_paths"]}, identity, stop)
    if any(not verify_deliverable_artifact(item, identity, cfg["source_root"]) for item in artifacts):
        raise ValueError("Promoted artifact bytes differ from tested candidate")
    return _settle_promotion(path, state, sid, identity, target)


def _current_defects(state, sid):
    defects = {}
    for finding in state["sprints"][sid].get("defects", []):
        key = criterion_key(finding)
        row = state["criteria"].get(key)
        if (row and row["sprint_id"] == sid and row["status"] == "failed"
                and row["candidate_manifest_sha256"] == state["checkpoint"]["manifest_sha256"]
                and row["disposition_reason"] == finding["observed"]):
            defects[key] = finding
    return list(defects.values())


def _settle_promotion(path, state, sid, identity, target):
    sprint = state["sprints"][sid]
    state["checkpoint"] = identity
    state["checkpoint_git_modes"] = target.get("git_modes", {})
    sprint["accepted_candidate"] = identity
    sprint["disposition"] = "accepted"
    feedback = engineering_plan.feedback_keys(state, sid)
    for row in state["criteria"].values():
        if feedback and row["sprint_id"] == sid and row["status"] == "passed":
            row.update(status="pending", current_evidence=None,
                       disposition_reason="Feedback QA passed. Integrated final QA still required.")
        if row["status"] in ("passed", "owner_checked", "blocked", "failed") and row["candidate_manifest_sha256"] != identity["manifest_sha256"]:
            row["status"] = "pending"
            row["current_evidence"] = None
            row["disposition_reason"] = "candidate changed; revalidation required"
    # A byte-identical promotion does not resolve a measured failure.
    sprint["defects"] = _current_defects(state, sid)
    state["pending_operation"] = None
    state["active"] = None
    state["active_sprint_id"] = None
    state["reconciliation_required"] = False
    state["last_transition"] = _event("promotion_committed", sprint_id=sid,
                                      candidate_manifest_sha256=identity["manifest_sha256"])
    return _save(path, state)


def _engine_process_pending(cycle):
    return [path for path in Path(cycle).glob("*.process.json")
            if read_json(path).get("state") != "released"]


def _reconcile_owned(agency, cfg, root, path, state, *, acknowledge=False):
    import isolated_worker
    active = state["active"]
    if active and active.get("directory"):
        for process_ref in _engine_process_pending(active["directory"]):
            record = read_json(process_ref)
            if not acknowledge or os.name != "nt" or not record.get("pid"):
                raise ValueError("Engine process boundary requires explicit reconciliation")
            import ctypes
            kernel = ctypes.windll.kernel32
            kernel.OpenProcess.restype = ctypes.c_void_p
            handle = kernel.OpenProcess(0x00100000, False, record["pid"])
            if handle:
                try:
                    if kernel.WaitForSingleObject(handle, 0) != 0:
                        raise ValueError("Recorded engine process identity remains alive or uncertain")
                finally:
                    kernel.CloseHandle(handle)
            elif kernel.GetLastError() != 87:
                raise ValueError("Recorded engine process identity cannot be verified")
            record.update(state="released", reconciled_at=governance.utc(), reconciled_by="explicit owner acknowledgement")
            governance.atomic(process_ref, record)

    def resolve_active_record(active, isolated_worker):
        if active and active.get("leases"):
            raise ValueError("Recorded provider leases must reconcile before retry")
        if acknowledge:
            for record in agency.pending_worker_records(root):
                isolated_worker.reconcile_record(record, root, cfg.get("toolchain_root"), cfg)
        if agency.pending_worker_records(root):
            raise ValueError("Owned worker boundary remains active")
        if active and active.get("kind") in ("engineering", "qa", "recovery") and "usage" in state:
            identity = active["assignment_id"]
            if identity not in state["usage"]["events"]:
                sprint_state.record_usage(
                    state,
                    identity,
                    {"active_seconds": None, "model_tokens": None, "cost_usd": None, "model_calls": None},
                    governance.utc(),
                )

    resolve_active_record(active, isolated_worker)
    current = agency.snapshot(cfg)
    if active and active["kind"] == "promote":
        cycle = Path(active["directory"]).resolve()
        if cycle.parent != (root / "runs").resolve():
            raise ValueError("Promotion journal is outside owned run")
        journal_file = cycle / "promotion.json"
        if journal_file.is_file():
            journal = read_json(journal_file)
            if journal["operation_id"] != state["pending_operation"]["operation_id"]:
                raise ValueError("Promotion journal operation differs")
            if journal["status"] == "committed":
                pointer = read_json(root / "current-candidate.json")
                target = snapshot_for(pointer)
                if not agency.same_tree(current, target) or not agency.committed_journal_matches(journal, current):
                    raise ValueError("Committed promotion source identity differs")
                if (journal["candidate_manifest_sha256"] != pointer["manifest_sha256"] or
                    journal["proof_sha256"] != file_ref(pointer["proof_path"])["sha256"]):
                    raise ValueError("Committed promotion evidence changed")
                retained = state["sprints"][state["active_sprint_id"]]["retained_candidate"]
                if any(not verify_deliverable_artifact(item, pointer, cfg["source_root"])
                       for item in retained["delivery"].get("artifacts", [])):
                    raise ValueError("Committed artifact bytes differ")
                return _settle_promotion(path, state, state["active_sprint_id"], pointer, target)
            # An incomplete effect is only retried if the actual source is
            # exactly the verified preimage; otherwise manual journal resolution.
            if not agency.same_tree(current, snapshot_for(state["checkpoint"])):
                raise ValueError("Uncertain promotion effects: restore or reconcile exact journal preimage")
    if not agency.same_tree(current, snapshot_for(state["checkpoint"])):
        raise ValueError("Canonical source changed; explicit checkpoint reconciliation required")
    state = sprint_state.apply_event(state, _event("reconciled", boundary_released=True))
    state["status"] = "stopped"
    return _save(path, state)


def reconcile(profile, *, acknowledge=False):
    agency = agency_module()
    profile_inputs(profile)
    cfg = config(profile)
    root = Path(cfg["state_dir"])
    path = root / "state.json"
    with agency.ownership(cfg, root):
        from supervisor.migrate_v03 import verify_migration_ownership
        verify_migration_ownership(profile)
        return _reconcile_owned(agency, cfg, root, path, sprint_state.load(path), acknowledge=acknowledge)



def _final_evaluate(profile, contract, state, path, *, accepting_owner=False):
    from supervisor import completion
    contract, approval, state, candidate, reader = completion.inspect_profile(profile, state)
    decision = completion.evaluate(contract, approval, state, candidate, reader)
    if accepting_owner and decision["status"] != "complete":
        raise ValueError(decision["reason"])
    if decision["status"] in ("complete", "delivered"):
        result = completion.record_payload(decision)
        if decision["status"] == "delivered":
            if contract["project"].get("qa_policy") != "disabled":
                raise ValueError("Verification is required before delivery")
            for row in state["criteria"].values():
                row.update(status="skipped", disposition_reason="Independent QA disabled at approval")
        destination = path.parent / "completion" / (governance.digest(result) + ".json")
        governance.atomic(destination, result)
        destination.with_suffix(".md").write_text(completion.render_delivery(result), encoding="utf-8")
        state["completion"] = file_ref(destination)
        state["status"] = "completed" if decision["status"] == "complete" else "delivered"
        state["pending_operation"] = None
    elif decision["status"] == "qa_required":
        state["pending_operation"] = operation("qa", None, candidate=candidate,
                                                criteria=decision["criterion_keys"], purpose="final")
    elif decision["status"] == "engineering_required":
        sid = decision["sprint_id"]
        state["sprints"][sid]["disposition"] = "repair"
        state["active_sprint_id"] = sid
        state["pending_operation"] = operation("engineering", sid,
            instruction={"action": "repair", "message": decision["reason"],
                         "defects": _current_defects(state, sid)})
    else:
        _blocked(state, operation("final_evaluate", None, candidate=candidate, purpose="final"), decision["reason"])
    return _save(path, state)



def _retry_result_admission(agency, cfg, root, path, state, contract, stop):
    """Revalidate a retained terminal report after an admitted boundary fix."""
    from supervisor import engineering
    blocker = state.get("blocker")
    if not blocker or blocker["reason"] not in ("Engineering evidence failed trusted verification",
        "Engineering in_progress requires next_step",
        "Executed Engineering check must identify its measured command event",
        "Engineering check lacks actual matching command event",
        "check.outcome_ids: duplicate or unassigned outcome ID"):
        return None
    pending = blocker["blocked_operation"]
    if pending["kind"] != "engineering" or agency.pending_worker_records(root):
        return None
    for cycle in sorted((root / "runs").glob("cycle-*"), reverse=True):
        binding_path = cycle / "assignment.json"
        if not binding_path.is_file():
            continue
        binding = read_json(binding_path)
        if binding["assignment_id"] != blocker["assignment_id"]:
            continue
        validate_message("assignment_binding", binding)
        if binding["operation_id"] != pending["operation_id"] or binding["contract_sha256"] != state["contract_sha256"]:
            raise ValueError("retained assignment binding changed")
        assignment = read_json(cycle / "department-assignment.json")
        if assignment["binding_ref"] != file_ref(binding_path):
            raise ValueError("retained assignment bytes changed")
        invocation = read_json(cycle / "engineering-1.invocation.json")
        if invocation["assignment_id"] != binding["assignment_id"] or not invocation["terminal"] or invocation["exit_code"]:
            raise ValueError("retained invocation is not terminal")
        verified_ref(invocation["events"], [cycle])
        stage = Path(binding["workspace_root"])
        if stage != cycle / "stage":
            raise ValueError("retained stage path mismatch")
        runtime = Runtime(agency, cfg, cycle, stage, snapshot_for(state["checkpoint"]), contract, binding, stop)
        spec = read_json(Path(__file__).parent / "schemas" / "engineering_result.json")
        result = model_value(read_json(cycle / "engineering-1.result.json"), spec)
        try:
            runtime.replay_engineering(assignment, invocation, result)
            admitted = engineering.admit_report(assignment, result, runtime)
        except ValueError as exc:
            governance.atomic(cycle / "evidence" / "report-readmission-rejected.json",
                              {"assignment_id": binding["assignment_id"], "error": str(exc),
                               "original_report": file_ref(cycle / "engineering-1.result.json")})
            return None
        result, candidate = admitted["result"], admitted["candidate"]
        result_file = cycle / "department-result.json"
        governance.atomic(result_file, result)
        state["active"] = {"assignment_id": binding["assignment_id"], "operation_id": binding["operation_id"],
                           "binding_ref": file_ref(binding_path), "kind": "engineering", "phase": "result_ready",
                           "directory": str(cycle), "stage": str(stage)}
        state["pending_operation"] = pending
        state = sprint_state.apply_event(state, _event("result", binding=binding, result=result,
                                                       result_ref=file_ref(result_file)))
        progress = state["sprints"][pending["sprint_id"]]["progress"]
        from datetime import datetime, timedelta
        observed_start = datetime.fromisoformat(binding["created_at"])
        observed_end = observed_start + timedelta(seconds=invocation["seconds"])
        progress.setdefault("intervals", []).append({"kind": "engineering", "start": observed_start.isoformat(),
            "end": observed_end.isoformat(), "assignment_id": binding["assignment_id"]})
        state["sprints"][pending["sprint_id"]]["assignments"].append(binding["assignment_id"])
        state["blocker"] = None
        state["status"] = "running"
        state = _engineering_result(contract, state, pending, {"result": result, "candidate": candidate}, cycle, cfg)
        return _save(path, state)
    return None




def _manual_engineering_report_readiness(agency, cfg, state, contract, root, stop):
    blocker = state["blocker"]
    if not blocker or blocker["department"] != "engineering":
        return None
    if blocker["reason"] not in ("Executed Engineering check lacks measured evidence",
                                 "Engineering evidence failed trusted verification",
                                 "Engineering check lacks actual matching command event",
                                 "Engineering in_progress requires next_step",
                                 "Engineering candidate workspace mismatch"):
        return None
    for cycle in sorted((root / "runs").glob("cycle-*"), reverse=True):
        binding_file = cycle / "assignment.json"
        if not binding_file.is_file():
            continue
        binding = read_json(binding_file)
        if binding["assignment_id"] != blocker["assignment_id"]:
            continue
        if binding["operation_id"] != blocker["blocked_operation"]["operation_id"]:
            raise ValueError("Blocked Engineering operation changed")
        assignment = read_json(cycle / "department-assignment.json")
        if assignment["binding_ref"] != file_ref(binding_file):
            raise ValueError("Blocked Engineering assignment changed")
        invocation = read_json(cycle / "engineering-1.invocation.json")
        if invocation["assignment_id"] != binding["assignment_id"] or not invocation["terminal"]:
            return None
        verified_ref(invocation["events"], [cycle])
        runtime = Runtime(agency, cfg, cycle, Path(binding["workspace_root"]),
                          snapshot_for(state["checkpoint"]), contract, binding, stop)
        candidate = runtime.capture_candidate(assignment, {})
        state["sprints"][binding["sprint_id"]]["retained_candidate"] = {
            "identity": candidate, "stage": binding["workspace_root"], "delivery": {}}
        receipt = root / "manual-recovery" / (uuid.uuid4().hex + ".json")
        governance.atomic(receipt, {"schema_version": 1, "operation_id": binding["operation_id"],
            "blocked_assignment_id": binding["assignment_id"], "candidate": candidate,
            "old_invocation": file_ref(cycle / "engineering-1.invocation.json"),
            "corrected_adapter": file_ref(Path(__file__).with_name("engineering.py")),
            "corrected_runtime": file_ref(Path(__file__).with_name("sprint_runtime.py")),
            "runtime_readiness_ref": invocation["events"], "at": governance.utc()})
        return file_ref(receipt)
    return None




def _manual_protected_readiness(cfg, state, root):
    blocker = state["blocker"]
    if not blocker or not blocker["reason"].startswith("Protected scenario inconclusive:") or (
            "Independent observation must reference actual candidate code or tests" not in blocker["reason"]):
        return None
    import project_runner
    try:
        project_runner.validate(cfg)
        project_runner.verified_read_roots(cfg)
        snapshot_for(blocker["candidate"])
        proof = root / "manual-recovery" / (uuid.uuid4().hex + ".json")
        governance.atomic(proof, {"schema_version": 1, "operation_id": blocker["blocked_operation"]["operation_id"],
            "blocked_assignment_id": blocker["assignment_id"], "candidate": blocker["candidate"],
            "runtime_readiness_ref": file_ref(cfg["protected_suite"]["manifest"]),
            "corrected_runner": file_ref(Path(__file__).with_name("functional_qa.py")), "at": governance.utc()})
        return file_ref(proof)
    except (ValueError, OSError, KeyError):
        return None


def _manual_qa_selection_readiness(cfg, state, root):
    blocker = state["blocker"]
    if not blocker or blocker["department"] != "qa" or not blocker["candidate"]:
        return None
    try:
        ref = blocker["evidence_refs"][0]
        diagnostic = verified_ref(ref, [root])
        cycle = diagnostic.parent if diagnostic.parent.parent == root / "runs" else diagnostic.parent.parent
        if cycle.parent != root / "runs":
            return None
        validation = cycle / "evidence" / "qa-selection-validation.json"
        if blocker["reason"].startswith("QA selection remains invalid after one correction:"):
            if not validation.is_file() or read_json(validation).get("scenario_dispatched") is not False:
                return None
        elif blocker["reason"] == "too many values to unpack (expected 2, got 3)":
            # Earlier request schema gained the browser branch before its model
            # adapter was updated. No model or scenario had been dispatched.
            if any(cycle.glob("qa-*.invocation.json")) or any(cycle.glob("qa-*.process.json")):
                return None
            from supervisor.sprint_runtime import bind_qa_request_schema
            from supervisor.functional_qa import _approved_catalogue
            assignment = read_json(cycle / "department-assignment.json")
            if assignment["assignment_id"] != blocker["assignment_id"] or assignment["operation_id"] != blocker["blocked_operation"]["operation_id"]:
                return None
            assignment["test_scope"]["approved_checks"] = list(_approved_catalogue(cfg).values())
            schema = read_json(Path(__file__).with_name("schemas") / "qa_observation_request.json")
            repaired = model_schema(bind_qa_request_schema(schema, assignment, cfg))
            validation = root / "manual-recovery" / (uuid.uuid4().hex + "-schema.json")
            governance.atomic(validation, {"assignment_id": blocker["assignment_id"], "scenario_dispatched": False,
                                           "corrected_model_schema_sha256": governance.digest(repaired), "diagnostic": ref})
        else:
            return None
        snapshot_for(blocker["candidate"])
        proof = root / "manual-recovery" / (uuid.uuid4().hex + ".json")
        governance.atomic(proof, {"schema_version": 1, "operation_id": blocker["blocked_operation"]["operation_id"],
            "blocked_assignment_id": blocker["assignment_id"], "candidate": blocker["candidate"],
            "runtime_readiness_ref": file_ref(validation), "corrected_runtime": file_ref(Path(__file__).with_name("sprint_runtime.py")),
            "at": governance.utc()})
        return file_ref(proof)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _manual_static_selector_readiness(cfg, state, root):
    """Verify the repaired bounded selector before retrying its exact operation."""
    blocker = state["blocker"]
    if (not blocker or blocker["department"] != "qa" or not blocker["candidate"] or
            blocker["reason"] not in ("Control requested", "Owned process timed out")):
        return None
    try:
        from types import SimpleNamespace
        from supervisor import functional_qa
        from native_qa import integration
        import project_runner
        cycle = verified_ref(blocker["evidence_refs"][0], [root]).parent.parent
        if cycle.parent != root / "runs" or _engine_process_pending(cycle):
            return None
        assignment = read_json(cycle / "department-assignment.json")
        if (assignment["assignment_id"] != blocker["assignment_id"] or
                assignment["operation_id"] != blocker["blocked_operation"]["operation_id"]):
            return None
        process = cycle / "qa-1.process.json"
        if not process.is_file() or read_json(process)["state"] != "released":
            return None
        native = integration.policy(cfg)
        if not native or native["builds"].get("web", {}).get("provider") != "static_web":
            return None
        integration.check_capability(native, {"platform": "web"})
        project_runner.validate(cfg)
        candidate = snapshot_for(blocker["candidate"])
        retained = state["sprints"][blocker["original_sprint_id"]]["retained_candidate"]
        if retained["identity"]["manifest_sha256"] != blocker["candidate"]["manifest_sha256"]:
            return None
        runtime = SimpleNamespace(config=cfg, stage=Path(retained["stage"]), files=candidate["files"])
        selection = functional_qa._explicit_static_request(assignment, runtime, functional_qa._approved_catalogue(cfg))
        if not selection:
            return None
        proof = root / "manual-recovery" / (uuid.uuid4().hex + ".json")
        governance.atomic(proof, {"schema_version": 1, "operation_id": blocker["blocked_operation"]["operation_id"],
            "blocked_assignment_id": blocker["assignment_id"], "candidate": blocker["candidate"],
            "released_process": file_ref(process), "selection_sha256": governance.digest(selection),
            "corrected_runtime": file_ref(Path(functional_qa.__file__)), "at": governance.utc()})
        return file_ref(proof)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _manual_delivery_binding_readiness(cfg, state, root, contract):
    blocker = state["blocker"]
    if (not blocker or blocker["department"] != "qa" or not blocker["candidate"] or
            not blocker["reason"].startswith("$/delivery: missing")):
        return None
    try:
        from supervisor.completion import ProfileEvidenceReader
        cycle = verified_ref(blocker["evidence_refs"][0], [root]).parent.parent
        binding = read_json(cycle / "assignment.json")
        if (cycle.parent != root / "runs" or _engine_process_pending(cycle) or
                binding["assignment_id"] != blocker["assignment_id"] or
                binding["operation_id"] != blocker["blocked_operation"]["operation_id"]):
            return None
        delivery = ProfileEvidenceReader(cfg, contract).verified_delivery(contract, state, blocker["candidate"])
        if not delivery:
            return None
        proof = root / "manual-recovery" / (uuid.uuid4().hex + ".json")
        governance.atomic(proof, {"operation_id": binding["operation_id"], "blocked_assignment_id": binding["assignment_id"],
            "candidate": blocker["candidate"], "delivery_sha256": governance.digest(delivery),
            "corrected_runtime": file_ref(Path(__file__)), "at": governance.utc()})
        return file_ref(proof)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _manual_model_timeout_readiness(cfg, state, root):
    blocker = state["blocker"]
    if not blocker or blocker["department"] != "qa" or blocker["reason"] != "Owned process timed out":
        return None
    try:
        cycle = verified_ref(blocker["evidence_refs"][0], [root]).parent.parent
        if cycle.parent != root / "runs" or _engine_process_pending(cycle):
            return None
        assignment = read_json(cycle / "department-assignment.json")
        if assignment["assignment_id"] != blocker["assignment_id"] or assignment["operation_id"] != blocker["blocked_operation"]["operation_id"]:
            return None
        if not all(row["target"]["platform"] == "web" or row["target"].get("capability") in ("browser", "api")
                   for row in assignment["criteria"]):
            return None
        from native_qa import integration
        native = integration.policy(cfg)
        if not native or native["builds"].get("web", {}).get("deployment", {}).get("kind") != "static_web":
            return None
        integration.check_capability(native, {"platform": "web"})
        import project_runner
        project_runner.validate(cfg)
        snapshot_for(blocker["candidate"])
        proof = root / "manual-recovery" / (uuid.uuid4().hex + ".json")
        governance.atomic(proof, {"schema_version": 1, "operation_id": blocker["blocked_operation"]["operation_id"],
                                  "blocked_assignment_id": blocker["assignment_id"], "candidate": blocker["candidate"],
                                  "released_process": file_ref(cycle / "qa-1.process.json"),
                                  "prior_invocation": file_ref(cycle / "qa-1.invocation.json"),
                                  "corrected_runtime": file_ref(Path(__file__).with_name("sprint_runtime.py")),
                                  "provider_kind": "static_web", "bounded_retry_seconds": cfg.get("department_budgets", {}).get("qa", 600),
                                  "at": governance.utc()})
        return file_ref(proof)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def resolve_blocker(profile, response):
    from supervisor.blocker_recovery import validate_user_response
    agency = agency_module()
    contract, _ = profile_inputs(profile)
    cfg = config(profile)
    root = Path(cfg["state_dir"])
    path = root / "state.json"
    with agency.ownership(cfg, root):
        state = sprint_state.load(path)
        blocker = state["blocker"]
        if (state["active"] or state["reconciliation_required"] or agency.pending_worker_records(root)
                or state["status"] != "blocked" or not blocker or not blocker.get("user_request")):
            raise ValueError("A quiescent current operator request is required")
        if state["approval_ref"] != profile["approval"] or not agency.same_tree(
                agency.snapshot(cfg), snapshot_for(state["checkpoint"])):
            raise ValueError("Operator response source or approval changed")
        digest = validate_user_response(blocker["user_request"], response)
        folder = root / "operator-responses"
        destination = folder / (governance.digest(response["response_id"]) + ".json")
        receipt = {"response": response, "response_sha256": digest, "approval_ref": state["approval_ref"],
                   "checkpoint": state["checkpoint"], "request": blocker["user_request"]}
        if destination.exists() and read_json(destination) != receipt:
            raise ValueError("Conflicting operator response identity")
        if blocker.get("user_response_ref") and verified_ref(blocker["user_response_ref"], [root]) != destination:
            raise ValueError("Another response already owns this request")
        if not destination.exists():
            governance.atomic(destination, receipt)
        blocker["user_response_ref"] = file_ref(destination)
        _save(path, state)
        return blocker["user_response_ref"]


def _recheck_committed_delivery(profile, agency, cfg, root, state, contract, approval):
    """Reconcile an already committed promotion after a delivery-check correction."""
    blocker = state["blocker"]
    if not blocker or blocker["reason"] != "Engineering check lacks actual matching command event":
        return None
    sid = blocker["original_sprint_id"]
    sprint = state["sprints"].get(sid, {})
    identity = sprint.get("accepted_candidate")
    if (not identity or identity != state["checkpoint"] or state["active"] or
            state["reconciliation_required"] or agency.pending_worker_records(root)):
        return None
    try:
        proof_path = Path(identity["proof_path"]).resolve(strict=True)
        cycle = proof_path.parent
        if cycle.parent != (root / "runs").resolve():
            return None
        journal = read_json(cycle / "promotion.json")
        proof = read_json(proof_path)
        if (journal["status"] != "committed" or journal["proof_sha256"] != file_ref(proof_path)["sha256"]
                or journal["candidate_manifest_sha256"] != identity["manifest_sha256"]
                or proof["candidate"]["manifest_sha256"] != identity["manifest_sha256"]
                or not agency.same_tree(agency.snapshot(cfg), snapshot_for(identity))):
            return None
        from supervisor.completion import ProfileEvidenceReader, evaluate
        from supervisor.observation_evidence import verify_receipt
        reader = ProfileEvidenceReader(profile, contract)
        for row in state["criteria"].values():
            if row["status"] != "passed" or row["candidate_manifest_sha256"] != identity["manifest_sha256"]:
                return None
            receipt = verify_receipt(row["current_evidence"], reader)
            if receipt["status"] != "passed" or receipt["candidate_manifest_sha256"] != identity["manifest_sha256"]:
                return None
        from copy import deepcopy
        proposed = deepcopy(state)
        proposed["sprints"][sid]["disposition"] = "accepted"
        proposed["blocker"] = None
        proposed["pending_operation"] = None
        proposed["active_sprint_id"] = None
        proposed["status"] = "running"
        decision = evaluate(contract, approval, proposed, identity, reader)
        if decision["status"] not in ("complete", "qa_required"):
            return None
        proposed["last_transition"] = _event("committed_delivery_rechecked", proof=file_ref(proof_path))
        return proposed
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _manual_readiness(cfg, state, root):
    blocker = state["blocker"]
    if blocker and blocker.get("user_response_ref"):
        from supervisor.blocker_recovery import validate_user_response
        receipt = read_json(verified_ref(blocker["user_response_ref"], [root]))
        validate_user_response(blocker["user_request"], receipt["response"])
        if receipt["approval_ref"] != state["approval_ref"] or receipt["checkpoint"] != state["checkpoint"]:
            return None
        # The response alone never establishes readiness. Continue to the
        # measured prerequisite checks below.
    if not blocker or blocker["department"] != "qa":
        return None
    marker = "Project checks must use an executable in a pinned runtime or toolchain: "
    missing_pin = blocker["reason"].startswith("Provision a pinned runtime")
    if not blocker["reason"].startswith(marker) and not missing_pin:
        return None
    import execution_readiness, project_runner
    try:
        runtime = project_runner.runtime(cfg)
        executable = (runtime if missing_pin else project_runner.executable(runtime, blocker["reason"].removeprefix(marker),
            [Path(item["root"]) for item in cfg["execution_worker"].get("toolchains", [])],
            project_runner.system_tools(cfg)))
        observed = execution_readiness.observe(cfg, force=True)
        if observed.reason or not observed.evidence:
            return None
        proof = root / "manual-recovery" / (uuid.uuid4().hex + ".json")
        governance.atomic(proof, {"schema_version": 1, "operation_id": blocker["blocked_operation"]["operation_id"],
                                 "blocked_assignment_id": blocker["assignment_id"],
                                 "candidate": blocker["candidate"], "resolved_executable": str(executable),
                                 "runtime_readiness_ref": file_ref(observed.evidence), "at": governance.utc()})
        return file_ref(proof)
    except (ValueError, OSError, KeyError):
        return None


def _validate_approval(state, profile):
    if state["approval_ref"] != profile["approval"]:
        raise ValueError("approved receipt changed")
    if not profile["enabled"]:
        raise ValueError("project disabled")


def _require_idle_state(state):
    if state["active"] or state["reconciliation_required"] or state["blocker"]:
        raise ValueError(
            "Resolve the owned boundary through normal resume/reconciliation before requesting QA"
        )


def _check_qa_eligibility(pending, project_status, profile, state):
    if (pending or {}).get("kind") != "qa" and project_status(profile, state).get(
        "completion_decision"
    ) != "qa_required":
        raise ValueError("No outstanding independent QA operation is eligible")


def _needs_reconciliation(resume, state):
    return resume and (state["active"] or state["reconciliation_required"])


def _can_retry_blocker(resume, state):
    return resume and state["blocker"] and not state["active"] and not state["reconciliation_required"]


def _exact_scope_readiness(state, root, contract):
    from supervisor.sprint_runtime import exact_writes
    blocker = state["blocker"]
    if not blocker or blocker["department"] != "engineering" or blocker["retry_count"]:
        return None
    try:
        approved = contract["authority"]["editable_paths"]
        allowed = exact_writes(approved)
        if allowed == approved or not allowed:
            return None
        cycle = verified_ref(blocker["evidence_refs"][0], [root]).parent.parent
        if cycle.parent != root / "runs" or _engine_process_pending(cycle):
            return None
        invocation = cycle / "engineering-1.invocation.json"
        record = read_json(invocation)
        if record["assignment_id"] != blocker["assignment_id"] or record["exit_code"] != 1:
            return None
        if verified_ref(record["events"], [cycle]).stat().st_size:
            return None
        stderr = verified_ref(record["stderr"], [cycle])
        if "filesystem glob path" not in stderr.read_text(encoding="utf-8"):
            return None
        proof = root / "manual-recovery" / (uuid.uuid4().hex + ".json")
        governance.atomic(proof, dict(schema_version=1, blocked_assignment_id=blocker["assignment_id"],
            operation_id=blocker["blocked_operation"]["operation_id"],prior_invocation=file_ref(invocation),
            corrected_runtime=file_ref(Path(__file__).with_name("sprint_runtime.py")),
            exact_writes=allowed,at=governance.utc()))
        return file_ref(proof)
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return None


def _delivery_readiness(cfg, state, root, contract):
    return (
        _exact_scope_readiness(state, root, contract)
        or _manual_delivery_binding_readiness(cfg, state, root, contract)
        or _manual_static_selector_readiness(cfg, state, root)
        or _manual_qa_selection_readiness(cfg, state, root)
        or _manual_protected_readiness(cfg, state, root)
        or _manual_model_timeout_readiness(cfg, state, root)
    )


def _manual_action(manual_engineering, manual_selection, cfg, state, root):
    return manual_engineering or manual_selection or _manual_readiness(cfg, state, root)


def _requires_manual_action(manual, manual_engineering, manual_selection, cfg, state):
    return manual and (
        manual_engineering
        or manual_selection
        or not qa_activity.enabled(cfg)
        or len(state["blocker"]["attempts"]) >= 2
    )


def _dispatch_kind(action, state):
    if action["kind"] != "planning":
        return action["kind"]
    state["pending_operation"] = state["pending_operation"] or operation("engineering", None, purpose="planning")
    return "engineering"


def _check_qa_operation(qa_only, kind):
    if qa_only and kind not in ("qa", "recovery", "final_evaluate", "pause", "stop", "completed", "wait", "blocked"):
        raise ValueError("Outstanding QA changed; use normal continuation")


def _verify_live_profile(current_profile, profile):
    if (
        current_profile["contract"] != profile["contract"]
        or current_profile["approval"] != profile["approval"]
    ):
        raise ValueError("Approved project binding changed")


def _can_enter_recovery(kind, state):
    return (
        kind != "recovery"
        and state["status"] == "blocked"
        and not state["active"]
        and not state["reconciliation_required"]
    )


def _qa_complete(qa_only, state):
    return qa_only and not state["pending_operation"] and not state["blocker"]


def _record_recovery_attempt(blocker, outcome):
    blocker["attempts"].append(
        {
            "assignment_id": outcome["result"]["assignment_id"],
            "status": outcome["result"]["status"],
            "actions_digest": governance.digest(outcome["result"]["actions"]),
            "readiness_refs": [ref for row in outcome["result"]["readiness"] for ref in row["evidence_refs"]],
            "finished_at": governance.utc(),
        }
    )


def _affected_outcomes(contract, blocker, state):
    return [
        o["id"]
        for s in engineering_plan.roadmap(contract, state)
        for o in s["outcomes"]
        if s["id"] == blocker["original_sprint_id"]
        or any(c["id"] == key["criterion_id"] for c in o["acceptance"] for key in blocker["criterion_keys"])
    ]


def _prepare_qa_retest(qa_only, profile, path, state, contract=None):
    if qa_only:
        if contract and contract["project"].get("qa_policy") == "disabled":
            raise ValueError("Independent QA was disabled in the approved contract")
        from supervisor.completion import project_status, retryable_final_qa

        blocker = state["blocker"]
        if retryable_final_qa(state):
            retry = dict(blocker["blocked_operation"])
            retry.update(recovery_history=blocker["attempts"], recovery_retries=blocker["retry_count"] + 1)
            state.update(blocker=None, pending_operation=retry, status="running")
            state = _save(path, state)
        _require_idle_state(state)
        if state["status"] == "delivered" and project_status(profile, state)["completion_decision"] == "qa_required":
            for row in state["criteria"].values():
                if row["status"] == "blocked":
                    row["status"] = "pending"
                    row["disposition_reason"] = "Owner requested retest"
            state["completion"] = None
            state["status"] = "running"
            state = _save(path, state)
        pending = state["pending_operation"]
        _check_qa_eligibility(pending, project_status, profile, state)
    return state


def _resume_complete_or_paused(profile, state, path, resume):
    from supervisor.completion import project_status
    if state.get("workflow_decision"):
        return None
    if not resume or state["status"] != "completed":
        return state
    if project_status(profile, state)["release_ready"]:
        return None
    state["status"] = "running"
    state["pending_operation"] = operation("final_evaluate", None, candidate=state["checkpoint"], purpose="final")
    return _save(path, state)


def _stop_after_assignment(state, qa_only, kind):
    return state["status"] == "paused" or (qa_only and kind == "qa" and not state["blocker"])


def run(profile, *, cycles=None, resume=False, qa_only=False):
    """Normal uncapped dispatch, with explicitly bounded diagnostic cycles."""
    agency = agency_module()
    contract, approval = profile_inputs(profile)
    cfg = config(profile)
    root = Path(cfg["state_dir"])
    path = root / "state.json"

    def resume_control(state):
        if resume and not state["active"] and not state["reconciliation_required"]:
            agency.signal_control(root, "run")
        stop = lambda: agency.STOPPED or agency.control(root) != "run"
        if resume and state["blocker"] and not state["active"] and not state["reconciliation_required"]:
            recovered = _retry_result_admission(agency, cfg, root, path, state, contract, stop)
            if recovered is not None:
                state = recovered
        return stop, state

    def prepare_recovery(kind, state, action, manual):
        if kind == "recovery":
            blocked = state["blocker"]
            pending = operation(
                "recovery",
                blocked["original_sprint_id"],
                purpose="recovery",
                candidate=blocked["candidate"],
                criteria=blocked["criterion_keys"],
            )
            pending["retry_of"] = manual
            manual = None
        else:
            pending = state["pending_operation"] or operation(kind, action["sprint_id"])
        return manual, pending

    def check_qa_outcome():
        if kind == "qa" and outcome["result"]["status"] == "passed":
            try:
                _learn_verified_retry(cfg, contract, pending, state)
            except (ValueError, OSError, KeyError) as exc:
                governance.atomic(cycle / "evidence" / "knowledge-update-pending.json", {"reason": str(exc)})


    def resume_blocked_work(state):
        manual = None
        if _can_retry_blocker(resume, state) and state["blocker"]["blocked_operation"]["purpose"] == "planning":
            state["pending_operation"] = state["blocker"]["blocked_operation"]
            state.update(blocker=None, status="running")
            return None, _save(path, state)
        if _can_retry_blocker(resume, state):
            repaired = _recheck_committed_delivery(profile, agency, cfg, root, state, contract, approval)
            if repaired is not None:
                state = _save(path, repaired)
                state = _final_evaluate(profile, contract, state, path)
        if _can_retry_blocker(resume, state):
            manual_engineering = _manual_engineering_report_readiness(
                agency, cfg, state, contract, root, stop
            )
            manual_selection = _delivery_readiness(cfg, state, root, contract)
            manual = _manual_action(manual_engineering, manual_selection, cfg, state, root)
            if _requires_manual_action(manual, manual_engineering, manual_selection, cfg, state):
                state["pending_operation"] = state["blocker"]["blocked_operation"]
                state["pending_operation"]["recovery_history"] = list(state["blocker"]["attempts"])
                state["pending_operation"]["recovery_retries"] = state["blocker"]["retry_count"] + 1
                state["pending_operation"]["retry_of"] = manual
                if manual_engineering:
                    state["pending_operation"]["instruction"] = {
                        "action": "continue",
                        "message": "Retain the staged implementation. Rerun relevant component tests using the available sandbox tools. Correct the report using measured source references and separate command evidence. Independent QA will test the original behavior.",
                    }
                state["blocker"] = None
                state["status"] = "running"
                state = _save(path, state)
        return manual, state

    with agency.ownership(cfg, root):
        from supervisor.migrate_v03 import verify_migration_ownership
        verify_migration_ownership(profile)
        state = sprint_state.load(path)
        _validate_approval(state, profile)
        state = _prepare_qa_retest(qa_only, profile, path, state, contract)
        ready = _resume_complete_or_paused(profile, state, path, resume)
        if ready is None:
            return state
        state = ready
        if _needs_reconciliation(resume, state):
            try:
                state = _reconcile_owned(agency, cfg, root, path, state)
            except (OSError, ValueError, RuntimeError):
                return state
        stop, state = resume_control(state)
        manual, state = resume_blocked_work(state)
        completed = 0
        while cycles is None or completed < cycles:
            from supervisor.blocker_recovery import eligible
            facts = {"integrity_verified": agency.same_tree(
                agency.snapshot(cfg), snapshot_for(state["checkpoint"])),
                "recovery_eligible": eligible(state["blocker"], boundary_released=not agency.pending_worker_records(root),
                                               enabled=qa_activity.enabled(cfg),
                                               manual=bool(manual))}
            action = next_action(contract, state, facts, agency.control(root), governance.utc())
            _check_qa_operation(qa_only, action["kind"])
            kind = _dispatch_kind(action, state)
            if kind in ("pause", "stop"):
                state = _save(path, sprint_state.apply_event(state, _event("control", signal=kind)))
                break
            if kind == "reconcile":
                state["status"] = "interrupted"
                state["reconciliation_required"] = True
                state["last_transition"] = _event("integrity_hold", reason=action["reason"])
                state = _save(path, state)
                break
            if kind in ("blocked", "wait", "completed"):
                break
            if kind == "promote":
                state = _promote_candidate(agency, cfg, root, path, state, contract, stop)
                completed += 1
                continue
            if kind == "final_evaluate":
                if profile.get("_config_path"):
                    current_profile = read_json(profile["_config_path"])
                    _verify_live_profile(current_profile, profile)
                    profile = dict(current_profile, _config_path=profile["_config_path"])
                    cfg = config(profile)
                state = _final_evaluate(profile, contract, state, path)
                if state["status"] in ("completed", "delivered", "blocked"):
                    break
                continue
            if kind not in ("engineering", "qa", "recovery"):
                break
            hold = sprint_state.budget_hold(contract, state, governance.utc())
            if hold:
                pending = state["pending_operation"] or operation(kind, action["sprint_id"])
                _blocked(state, pending, hold)
                state["blocker"]["recovery_enabled"] = False
                state = _save(path, state)
                break
            manual, pending = prepare_recovery(kind, state, action, manual)
            state["status"] = "running"
            if kind == "qa":
                cfg = config(profile, candidate=pending["candidate"])
            state, outcome, cycle = _claim_department(
                agency, cfg, root, path, state, contract, pending, stop)
            if outcome is None:
                if _can_enter_recovery(kind, state):
                    completed += 1
                    continue
                break
            if outcome.get("checkpoint_steered"):
                completed += 1
                continue
            if kind == "engineering":
                state = _engineering_result(contract, state, pending, outcome, cycle, cfg)
            elif kind == "qa":
                state = _qa_result(contract, state, pending, outcome, cfg, cycle)
                if _qa_complete(qa_only, state):
                    state = _save(path, state)
                    return _final_evaluate(profile, contract, state, path)
            else:
                blocker = state["blocker"]
                _record_recovery_attempt(blocker, outcome)
                state["pending_operation"] = blocker["blocked_operation"]
                if outcome.get("retry_ready"):
                    state["pending_operation"]["recovery_history"] = list(blocker["attempts"])
                    state["pending_operation"]["recovery_retries"] = blocker["retry_count"] + 1
                    state["pending_operation"]["retry_of"] = state["last_result"]
                    state["blocker"] = None
                    state["status"] = "running"
                else:
                    state["status"] = "blocked"
                    if outcome["result"]["status"] == "needs_user":
                        from supervisor.blocker_recovery import user_request
                        details = outcome["result"]["user_request"]
                        affected = _affected_outcomes(contract, blocker, state)
                        if not affected:
                            raise ValueError("Operator request lacks affected original outcomes")
                        blocker["user_request"] = user_request(blocker, state["contract_sha256"],
                            state["checkpoint"]["manifest_sha256"],
                            {"requested_input": details["description"], "expected_impact": details["reason"]},
                            affected)
            state = _save(path, state)
            check_qa_outcome()
            completed += 1
            if _stop_after_assignment(state, qa_only, kind):
                break
            if state["status"] == "blocked" and not eligible(state["blocker"],
                boundary_released=not agency.pending_worker_records(root),
                enabled=qa_activity.enabled(cfg)):
                break
        return state
