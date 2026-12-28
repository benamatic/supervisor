"""Pure, original-sprint corrective steering from admitted measured facts."""
from copy import deepcopy
from datetime import datetime

from supervisor import governance

SPLIT_INSTRUCTION = (
    "Break the remaining work in this sprint down into smaller tasks. Identify the specific "
    "functionality each task must accomplish, what depends on it, and how you can demonstrate "
    "that it works. Preserve the original sprint's requirements and any working implementation. "
    "Plan and execute these smaller tasks within Engineering, then report progress and the "
    "integrated candidate to Supervisor."
)
REARCHITECT_INSTRUCTION = (
    "Reverse-engineer the functionality that this sprint is required to deliver. Understand "
    "the intended behavior, interfaces, existing working behavior, observed failures and required "
    "constraints. Come up with the simplest architecture that satisfies that functionality. "
    "Implement the architecture in manageable steps, preserve the required functionality and "
    "compatibility, and demonstrate that the original acceptance criteria are satisfied."
)
DEFAULT_POLICY = {
    "repair_round_limit": 3, "engineering_active_allowance_s": 7200,
    "no_progress_window_s": 1800, "checkpoint_grace_s": 120,
    "split_trial_active_s": 1800, "redesign_trial_active_s": 3600,
    "max_no_progress_rearchitect_corrections": 1,
}


def _instant(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _seconds(intervals, kinds):
    ranges = sorted((_instant(row["start"]), _instant(row["end"]))
                    for row in intervals if row["kind"] in kinds and row.get("end"))
    merged = []
    for start, end in ranges:
        if end < start:
            raise ValueError("Invalid elapsed interval")
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return sum((end - start).total_seconds() for start, end in merged)


def failure_key(sprint_id, criterion_keys, category, expected, observed, environment):
    """Hash already-normalized measured facts, excluding report or attempt identity."""
    return governance.digest({
        "sprint_id": sprint_id, "criterion_keys": sorted(criterion_keys, key=governance.canonical),
        "category": category, "expected": expected, "observed": observed,
        "environment": environment,
    })


def _require_verification(event, progress, now):
    if event.get("verified") and "verified_criterion_keys" in event:
        keys = event["verified_criterion_keys"]
        if not isinstance(keys, list) or any(not isinstance(key, str) or not key for key in keys):
            raise ValueError("Invalid verified criterion snapshot")
        current = sorted(set(keys))
        prior = set(progress.get("net_criterion_keys", []))
        peak = progress.get("net_peak_count", len(prior))
        progress["net_criterion_keys"] = current
        progress["net_regressions"] = progress.get("net_regressions", 0) + len(prior - set(current))
        progress["net_peak_count"] = max(peak, len(current))
        if len(current) > peak:
            progress["active_seconds_at_progress"] = progress["active_seconds"]
            progress["last_progress_at"] = now
            progress["internal_failure_keys"] = []


def _apply_verification(event, progress, now):
    if event.get("verified"):
        for marker in event.get("progress_markers", []):
            if marker["kind"] not in (
                "outcome_proof",
                "criterion_proof",
                "demonstrable_child",
                "measured_functionality",
                "prerequisite_removed",
            ):
                raise ValueError("Unknown measured progress marker")
            if not marker.get("evidence_ref") or not marker.get("identity"):
                raise ValueError("Measured progress marker lacks evidence")
            identity = (marker["kind"], marker["identity"])
            if any((old["kind"], old["identity"]) == identity for old in progress["progress_markers"]):
                continue
            progress["progress_markers"].append(deepcopy(marker))
            if marker["kind"] != "prerequisite_removed" and "net_peak_count" not in progress:
                progress["active_seconds_at_progress"] = progress["active_seconds"]
                progress["last_progress_at"] = now
                progress["internal_failure_keys"] = []


def _classify_failure(event, progress):
    new_failure = False
    repeated_cause = False
    if event.get("verified") and event["kind"] in ("qa_failed", "engineering_failed"):
        if not event.get("failure_keys"):
            raise ValueError("Measured failure requires normalized causal keys")
        candidate = event.get("candidate_manifest_sha256")
        if not candidate:
            raise ValueError("Measured failure requires bound candidate")
        causal = sorted(set(event["failure_keys"]))
        repeated_cause = bool(set(causal) & set(progress["causal_failures"]))
        for cause in causal:
            if cause not in progress["causal_failures"]:
                progress["causal_failures"].append(cause)
        fingerprint = governance.digest({"candidate": candidate, "causes": causal})
        target = "admitted_failure_keys" if event["kind"] == "qa_failed" else "internal_failure_keys"
        if fingerprint not in progress[target]:
            progress[target].append(fingerprint)
            new_failure = True
            if event["kind"] == "qa_failed":
                progress["break_fix_rounds"] += 1
    return new_failure, repeated_cause


def _normal_progress(strategy, progress, limits, elapsed, event):
    return strategy == "normal" and (
        progress["break_fix_rounds"] >= limits["repair_round_limit"]
        or len(progress["internal_failure_keys"]) >= limits["repair_round_limit"]
        or progress["active_seconds"] >= limits["engineering_active_allowance_s"]
        or elapsed >= limits["no_progress_window_s"]
        or event["kind"] == "split_proposed"
    )


def _redesign_stalled(strategy, no_progress, new_failure, trial, limits):
    return (
        strategy == "rearchitect"
        and no_progress
        and (new_failure or trial >= limits["redesign_trial_active_s"])
    )


def _verified_progress(event, progress, limits, trial):
    return (
        event.get("verified")
        and event.get("distinct_hypothesis")
        and progress["strategy_attempts"] < limits["max_no_progress_rearchitect_corrections"]
        and trial < limits["redesign_trial_active_s"]
    )


def advance_strategy(contract, sprint_state, admitted_event, timing, policy=None):
    """Return a strategy and progress update; the coordinator alone persists it.

    Timing intervals and progress markers must originate in runtime receipts. A
    failure key is a causal identity, not a model claim or assignment UUID.
    """
    limits = {**DEFAULT_POLICY, **(policy or {})}
    if any(type(limits[key]) is not int or limits[key] < 1 for key in DEFAULT_POLICY):
        raise ValueError("Steering limits must be positive integers")
    progress = deepcopy(sprint_state.get("progress", {}))
    strategy = sprint_state.get("strategy", "normal")
    history = deepcopy(sprint_state.get("strategy_history", []))
    if strategy not in ("normal", "split", "rearchitect"):
        raise ValueError("Unknown steering strategy")

    event = admitted_event
    now = timing.get("now", event.get("at"))
    if not now:
        raise ValueError("Trusted event timestamp required")
    for key, default in (
        ("active_seconds", 0), ("wait_seconds", 0), ("qa_seconds", 0),
        ("last_progress_at", None), ("active_seconds_at_progress", 0),
        ("break_fix_rounds", 0), ("admitted_failure_keys", []),
        ("internal_failure_keys", []), ("strategy_started_active_seconds", 0),
        ("strategy_started_progress_marker", 0), ("strategy_attempts", 0),
        ("last_heartbeat_at", None), ("intervals", []), ("progress_markers", []),
        ("causal_failures", []),
    ):
        progress.setdefault(key, default)
    for interval in timing.get("intervals", []):
        if interval not in progress["intervals"]:
            progress["intervals"].append(deepcopy(interval))
    if progress["intervals"]:
        progress["active_seconds"] = _seconds(progress["intervals"], {"engineering"})
        progress["wait_seconds"] = _seconds(progress["intervals"], {"waiting", "wait", "paused", "recovery"})
        progress["qa_seconds"] = _seconds(progress["intervals"], {"qa"})
    _require_verification(event, progress, now)
    _apply_verification(event, progress, now)
    if event["kind"] == "heartbeat":
        progress["last_heartbeat_at"] = now

    new_failure, repeated_cause = _classify_failure(event, progress)
    elapsed = progress["active_seconds"] - progress["active_seconds_at_progress"]
    trial = progress["active_seconds"] - progress["strategy_started_active_seconds"]
    functional_markers = progress.get("net_peak_count", sum(
        row["kind"] != "prerequisite_removed" for row in progress["progress_markers"]))
    no_progress = functional_markers == progress["strategy_started_progress_marker"]
    action = "repair" if event["kind"] == "qa_failed" else "continue"
    reason = "Continue original sprint with admitted facts."
    message = reason
    blocker = None

    def transition(next_strategy, trigger):
        nonlocal strategy, action, message, reason
        strategy = next_strategy
        action = next_strategy
        reason = trigger
        message = SPLIT_INSTRUCTION if action == "split" else REARCHITECT_INSTRUCTION
        history.append({"strategy": strategy, "trigger": trigger, "at": now,
                        "assignment_id": event.get("assignment_id"),
                        "failure_keys": deepcopy(event.get("failure_keys", []))})
        progress["strategy_started_active_seconds"] = progress["active_seconds"]
        progress["strategy_started_progress_marker"] = functional_markers
        progress["strategy_attempts"] = 0
        progress.pop("checkpoint_requested_at", None)

    def split_progress():
        return strategy == "split" and (
            (new_failure and repeated_cause and no_progress)
            or (no_progress and trial >= limits["split_trial_active_s"])
            or (event.get("verified") and event.get("split_ineffective"))
        )

    if event["kind"] in ("blocked", "interrupted"):
        action = "reconcile" if event["kind"] == "interrupted" else "blocked"
        blocker = deepcopy(event.get("blocker"))
        reason = message = "Preserve operation and resolve actual impediment."
    elif _normal_progress(strategy, progress, limits, elapsed, event):
        if timing.get("active_unreconciled"):
            requested = progress.setdefault("checkpoint_requested_at", now)
            action = ("reconcile" if (_instant(now) - _instant(requested)).total_seconds()
                      >= limits["checkpoint_grace_s"] else "checkpoint")
            reason = message = "Request safe checkpoint before changing strategy."
        else:
            transition("split", "Repeated admitted failure, bounded stall or valid decomposition.")
    elif split_progress():
        if timing.get("active_unreconciled"):
            requested = progress.setdefault("checkpoint_requested_at", now)
            action = ("reconcile" if (_instant(now) - _instant(requested)).total_seconds()
                      >= limits["checkpoint_grace_s"] else "checkpoint")
            reason = message = "Request safe checkpoint before redesign."
        else:
            transition("rearchitect", "Revised decomposition did not demonstrate required progress.")
    elif _redesign_stalled(strategy, no_progress, new_failure, trial, limits):
        if (_verified_progress(event, progress, limits, trial)):
            progress["strategy_attempts"] += 1
            action = "rearchitect"
            reason = "One evidence-supported distinct correction."
            message = REARCHITECT_INSTRUCTION
        else:
            action = "blocked"
            reason = message = "Redesign remains ineffective; retain exact blocked operation."
            blocker = deepcopy(event.get("blocker")) or {
                "reason": reason, "prerequisite": "Verified distinct corrective premise",
                "evidence_refs": deepcopy(event.get("evidence_refs", [])),
            }
    return {
        "instruction": {"action": action, "message": message,
                        "defects": deepcopy(event.get("defects", [])), "prior_attempts": history},
        "reason": reason, "strategy": strategy, "strategy_history": history,
        "progress": progress, "blocker": blocker,
    }
