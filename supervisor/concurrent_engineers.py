"""Bounded parallel engineering proposals, with serialized acceptance."""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from pathlib import Path
import os
import time
import threading
import uuid

import governance as gov
import routed

_jobs = {}


def clear_claim(a, root, state, tid, reason):
    claim = state["engineering_claims"].pop(tid)
    active = claim["active"]
    cycle = Path(active["directory"]).resolve(strict=True)
    if cycle.parent != (root / "runs").resolve() or cycle.name != active["cycle_id"]:
        raise ValueError("Invalid engineering claim directory")
    for path in cycle.glob("*.events.jsonl"):
        a.register_observed(path, root, cycle.name, path.name.removesuffix(".events.jsonl"))
    current = gov.attempt_state(root, active["cycle_id"])
    if current and gov.TRANSITIONS[current]:
        gov.finish(root, active, "quarantined", reason)
    gov.atomic(cycle / "proposal-disposition.json", {"reason": reason, "status": "quarantined",
                  "metrics": claim.get("metrics") or a.sprint_metrics({}, root, active, cycle)})
    a.write_json(root / "state.json", state)


def recover(a, root, state, reason):
    job = _jobs.pop(Path(root).resolve(), None)
    if job:
        job["stop"].set()
        job["pool"].shutdown(wait=True, cancel_futures=True)
    for tid in list(state.get("engineering_claims", {})):
        clear_claim(a, root, state, tid, reason)


def select(state, tasks):
    """Dispatch ordinary assignments; complex repair lineage stays serial."""
    # A retry may have a retained candidate or proof checkpoint. Only the serial
    # path validates and restores that evidence before considering fresh engineering.
    retry_ids = {r.get("task_id") for r in state.get("rejections", [])}
    serial_flags = ("_agency_stage_only", "verification_only", "lineage", "origin", "investigate", "_agency_revalidate",
                    "_agency_redesign_investigation")
    eligible = [t for t in tasks if t["id"] not in retry_ids and not any(t.get(key) for key in serial_flags)
                and sum(row["outcome"] == "failed" for row in state["attempts"].get(t["id"], [])) < 2]
    if not tasks or len(eligible) < 2 or eligible[0]["id"] != tasks[0]["id"]:
        return []
    first = eligible[0]
    def normalized(scope):
        from project_scope import canonical_scope
        return [os.path.normcase(name).replace("\\", "/") for name in canonical_scope(scope)]
    def overlap(left, right):
        return any(a == "." or b == "." or a.rstrip("/") == b.rstrip("/") or
                   (a.endswith("/") and b.startswith(a)) or
                   (b.endswith("/") and a.startswith(b))
                   for a in left for b in right)
    first_scope = normalized(first["scope"])
    independent = [t for t in eligible[1:] if not overlap(first_scope, normalized(t["scope"]))]
    if not independent:
        return []
    second = next((t for t in independent if t.get("queue", "integration") !=
                   first.get("queue", "integration")), independent[0])
    return [first, second]


def prepare(a, cfg, state, root, base, packet, run_id, tool_version, should_stop, remaining):
    claims = state.setdefault("engineering_claims", {})
    offered = {t["id"]: t for t in packet["ready_tasks"]}
    key = Path(root).resolve()
    if any(tid not in offered or a.task_signature(offered[tid]) != claims[tid]["task_signature"] for tid in claims):
        recover(a, root, state, "Claim contract is no longer offered")
        claims = state.setdefault("engineering_claims", {})
    if claims:
        job = _jobs.get(key)
        if job:
            finish_ready(a, cfg, state, root, job, should_stop,
                         block=all(claim["state"] == "assigned" for claim in claims.values()))
        packet["ready_tasks"].sort(key=lambda task: task["id"] not in claims or claims[task["id"]]["state"] == "assigned")
        return
    if cfg.get("max_concurrent_engineers", 1) != 2 or remaining == 1:
        return
    tasks = select(state, packet["ready_tasks"])
    if not tasks:
        return
    inputs = packet.get("_frozen_inputs", {})
    frozen_tasks = inputs.get("tasks_file") or a.sha_file(Path(cfg["tasks_file"]))
    frozen_spec = inputs.get("requirements_file") or (a.sha_file(Path(cfg["requirements_file"])) if cfg.get("requirements_file") else None)
    def inputs_unchanged():
        return (a.sha_file(Path(cfg["tasks_file"])) == frozen_tasks and
                (not frozen_spec or a.sha_file(Path(cfg["requirements_file"])) == frozen_spec))

    if not inputs_unchanged():
        raise a.AgencyError("Planning inputs changed before parallel assignment")
    import adapter
    if not all(adapter.assignment_authorized(cfg, state, task["id"]) for task in tasks):
        return
    frozen_gate = routed.gate_identity(cfg)
    def implement(task, claim, cycle, stage, prior):
        active = claim["active"]
        role = active["phase"]
        envelope = {"phase": role, "cycle_id": cycle.name, "stage_root": str(stage),
                    "identity": a.identity(base), "task": task, "prior": prior,
                    "project": {"objective": packet["objective"], "references": packet["references"]}}
        assignment_stop = lambda: (stop.is_set() or getattr(original_stop, "control_stop", original_stop)()
                                  or getattr(original_stop, "for_assignment", lambda *_: False)(task["id"], cycle.name))
        result = a.invoke(cfg, {"active": active}, root, cycle, role, envelope, stage, assignment_stop, track_phase=False)
        target = a.snapshot(a.stage_config(cfg, stage, base))
        a.change_manifest(cfg, cycle, base, target, stage, task)
        a.record_engineer_handoff(cycle, task, result, base, target, cfg)
        a.check_reference_revisions(cfg, cycle, assignment_stop, "after")
        if not result["tests"]:
            raise a.Rejected("Engineer supplied no diagnostic evidence")
        if task.get("verification_only") and base["files"] != target["files"]:
            raise a.Rejected("Verification-only assignment changed the candidate")
        if not inputs_unchanged():
            raise a.Rejected("Assignment specification changed during engineering")
        proposal = cycle / "proposal.json"
        gov.atomic(proposal, {"base": base, "target": target, "result": result,
                              "task_signature": claim["task_signature"], "gate_sha256": frozen_gate, "tasks_sha256": frozen_tasks, "specification_sha256": frozen_spec})
        return a.sha_file(proposal)
    pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="engineer")
    stop = threading.Event()
    original_stop = should_stop
    should_stop = lambda: stop.is_set() or original_stop()
    job = {"pool": pool, "stop": stop, "futures": {}}
    _jobs[key] = job
    for task in tasks:
        import qa_oversight
        state["cycle"] += 1
        cycle = root / "runs" / f"cycle-{state['cycle']:06d}-{uuid.uuid4().hex[:8]}"
        a.create_cycle(cycle)
        (cycle / "evidence").mkdir()
        stage = cycle / "stage"
        policy = a.current_policy(cfg, root)
        ledger, ids = routed.requirements(cfg, root, task, current=a.identity(base), persist=False)
        required = routed.applicable(ledger, ids)
        budget = routed.qa_budget(len(required), proposal=True, review=qa_oversight.reserve_review(cfg, task))
        signature = a.task_signature(task)
        bound = gov.contract(dict(task, requirement_ids=ids, task_revision=signature), a.identity(base), run_id, cycle.name,
                             policy=policy["version"], limits={"phase_seconds": policy["settings"]["phase_seconds"],
                                                              "repair_attempts": policy["settings"]["repair_limit"]})
        active = {"cycle_id": cycle.name, "directory": str(cycle), "stage": str(stage),
                  "phase": task.get("queue", "integration"), "base": a.identity(base), "leases": [],
                  "pid": os.getpid(), "started_at": a.now(), "started_epoch": time.time(),
                  "run_id": run_id, "policy": policy, "tool_version": tool_version,
                  "task_id": task["id"], "contract": bound,
                  "planned_model_calls": budget["reserved_calls"]}
        claim = {"active": active, "task_signature": signature, "state": "assigned"}
        claims[task["id"]] = claim
        a.write_json(root / "state.json", state)
        a.write_json(cycle / "task-contract.json", bound)
        a.write_json(cycle / "base.json", a.identity(base))
        gov.transition(root, bound, None, "assigned", "Parallel engineering assignment")
        gov.transition(root, bound, "assigned", "executing", active["phase"])
        index = cycle / "evidence" / "requirements-index.json"
        a.write_json(index, required)
        a.make_stage(cfg, base, stage, cycle, should_stop)
        a.check_reference_revisions(cfg, cycle, should_stop, "before")
        prior = {"contract": bound, "requirements_index": str(index),
                 "requirements_sha256": a.sha_file(index), "assigned_requirement_ids": ids,
                 "requirement_count": len(required)}
        row = (task, claim, cycle, stage, prior)
        job["futures"][pool.submit(implement, *row)] = row
    finish_ready(a, cfg, state, root, job, should_stop)
    packet["ready_tasks"].sort(key=lambda task: task["id"] not in claims or claims[task["id"]]["state"] == "assigned")


def finish_ready(a, cfg, state, root, job, should_stop, *, block=True):
    futures = job["futures"]
    if not futures:
        return
    done, _ = wait(futures, timeout=.1 if block else 0, return_when=FIRST_COMPLETED)
    while block and not done and not getattr(should_stop, "control_stop", should_stop)():
        done, _ = wait(futures, timeout=.1, return_when=FIRST_COMPLETED)
    for future in done:
        task, claim, cycle, _, _ = futures.pop(future)
        try:
            claim["proposal_sha256"] = future.result()
            claim["state"] = "prepared"
            claim["finished_epoch"] = time.time()
            gov.finish(root, claim["active"], "prepared", "Engineering proposal ready for serialized verification")
        except Exception as exc:
            from runner import Interrupted
            claim.update(state="failed", reason=str(exc),
                         classification="cancelled" if isinstance(exc, Interrupted) else getattr(exc, "kind", "infrastructure"),
                         attempt=getattr(exc, "attempt", None))
            gov.finish(root, claim["active"], "interrupted" if getattr(should_stop, "control_stop", should_stop)() else "quarantined", str(exc))
        claim["metrics"] = a.sprint_metrics(cfg, root, claim["active"], cycle)
        a.write_json(root / "state.json", state)
    if not futures:
        job["pool"].shutdown(wait=True)
        _jobs.pop(Path(root).resolve(), None)


def consume(a, cfg, state, root, base, task, stage, should_stop):
    """Prepare the current verification workspace from a completed proposal."""
    claim = state.get("engineering_claims", {}).get(task["id"])
    if not claim:
        return None
    active = claim["active"]
    cycle = Path(active["directory"])
    provenance = {"proposal_cycle": cycle.name, "proposal_sha256": claim.get("proposal_sha256"),
                  "metrics": claim["metrics"], "started_epoch": active["started_epoch"]}
    provenance["proposal_wait_seconds"] = round(time.time() - claim.get("finished_epoch", time.time()), 3)
    gov.atomic(stage.parent / "engineering-proposal.json", provenance)
    try:
        if claim["state"] != "prepared":
            raise a.Rejected(claim.get("reason", "Parallel engineer did not complete"),
                             kind=claim.get("classification", "infrastructure"), attempt=claim.get("attempt"))
        proposal = cycle / "proposal.json"
        if (cycle.resolve().parent != (root / "runs").resolve() or
                a.sha_file(proposal) != claim["proposal_sha256"]):
            raise a.Rejected("Parallel proposal evidence changed", block=True)
        data = a.load_json(proposal)
        if (data["task_signature"] != a.task_signature(task) or data["gate_sha256"] != routed.gate_identity(cfg)
                or data["tasks_sha256"] != a.sha_file(Path(cfg["tasks_file"]))
                or (cfg.get("requirements_file") and data["specification_sha256"] != a.sha_file(Path(cfg["requirements_file"])))):
            raise a.Rejected("Parallel proposal contract or gate configuration changed")
        original, target = data["base"], data["target"]
        parent_stage = cycle / "stage"
        observed = a.snapshot(a.stage_config(cfg, parent_stage, original))
        if a.identity(observed) != a.identity(target) or observed["files"] != target["files"]:
            raise a.Rejected("Parallel proposal inventory changed", block=True)
        if a.identity(original) == a.identity(base):
            if any(not a.scoped(name, task["scope"]) for name in a.snapshot_changes(base, target)):
                raise a.Rejected("Proposal stage exceeds scope", block=True)
            gov.atomic(stage.parent / "stage-transfer.json", {
                "proposal_cycle": cycle.name, "proposal_sha256": claim["proposal_sha256"],
                "baseline": a.identity(base), "candidate": a.identity(target)})
            os.replace(parent_stage, stage)
            restored = observed
        else:
            a.make_stage(cfg, base, stage, stage.parent, should_stop)
            restored = routed.reapply_inventory(a, cfg, stage, base, original, target, parent_stage, task["scope"])
        gov.atomic(stage.parent / "engineering-proposal.json", {**provenance,
            "original_baseline": a.identity(original), "original_candidate": a.identity(target),
            "new_baseline": a.identity(base), "candidate": a.identity(restored)})
        gov.finish(root, active, "transferred", "Proposal re-created for fresh serial checks")
        return data["result"]
    except Exception as exc:
        status = gov.attempt_state(root, active["cycle_id"])
        if status and gov.TRANSITIONS[status]:
            gov.finish(root, active, "quarantined", str(exc))
        from runner import Interrupted
        if isinstance(exc, (a.Rejected, Interrupted)):
            raise
        raise a.Rejected(str(exc), kind="scheduling") from exc
    finally:
        state["engineering_claims"].pop(task["id"], None)
        a.write_json(root / "state.json", state)
