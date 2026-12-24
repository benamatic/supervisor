"""Trusted policy registry. All proposals are data and have no execution authority."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone, timedelta
import hashlib
import hmac
import json
import math
import re
from pathlib import Path

import evaluation
import governance as gov

DEFAULT = {"history_limit": 3, "context_mode": "standard", "phase_seconds": 600, "repair_limit": 3}
BOUNDS = {"history_limit": (1, 3), "phase_seconds": (30, 600), "repair_limit": (1, 3)}
CANARY = 3
MAX_CHANGES = 2
INTERVAL = 5
MAX_REVIEWS = 2


def incumbent():
    return {"version": "incumbent-v1", "parent": None, "settings": dict(DEFAULT)}


def context_history(history, settings):
    rows = history[-settings["history_limit"]:]
    if settings["context_mode"] == "standard":
        return rows
    return [{k: row.get(k) for k in ("source_id", "outcome", "reason", "evidence_dir")}
            | {"hypothesis_digest": gov.digest(row.get("hypothesis", ""))}
            for row in rows]


def proposal(parent, changes, rationale, evidence, metric):
    if (not isinstance(changes, dict) or not 1 <= len(changes) <= MAX_CHANGES
            or set(changes) - set(DEFAULT) or not isinstance(rationale, str) or not 1 <= len(rationale) <= 500
            or not isinstance(evidence, list) or not 1 <= len(evidence) <= 8
            or any(not isinstance(e, str) or not 1 <= len(e) <= 128 for e in evidence)
            or metric != "packet_bytes"):
        raise ValueError("Invalid policy proposal or change surface")
    settings = dict(parent["settings"], **changes)
    for key, (low, high) in BOUNDS.items():
        if type(settings[key]) is not int or not low <= settings[key] <= high:
            raise ValueError("Policy exceeds fixed bounds: " + key)
    if settings["context_mode"] not in {"standard", "compact"}:
        raise ValueError("Unknown context strategy")
    if settings == parent["settings"]:
        raise ValueError("Policy has no change")
    body = {"parent": parent["version"], "settings": settings}
    return dict(body, version="p-" + gov.digest(body)[:20], rationale=rationale,
                evidence=evidence, metric=metric)


def validate_candidate(candidate, parent):
    if set(candidate) != {"parent", "settings", "version", "rationale", "evidence", "metric"}:
        raise ValueError("Unexpected policy fields")
    if candidate["parent"] != parent["version"] or set(candidate["settings"]) != set(DEFAULT):
        raise ValueError("Stale policy parent or settings")
    changes = {k: v for k, v in candidate["settings"].items() if v != parent["settings"][k]}
    if proposal(parent, changes, candidate["rationale"], candidate["evidence"], candidate["metric"]) != candidate:
        raise ValueError("Policy identity mismatch")
    return candidate


def critic_check(critic, proposer_id, critic_id):
    if (not proposer_id or not critic_id or proposer_id == critic_id
            or set(critic) != {"verdict", "alternative", "benefit", "risk"}
            or critic["verdict"] not in {"review", "reject"}
            or any(not isinstance(critic[k], str) or not 1 <= len(critic[k]) <= 500
                   for k in ("alternative", "benefit", "risk"))):
        raise ValueError("Invalid or non-independent critic")
    return critic["verdict"] == "review"


def initial():
    base = incumbent()
    return {"version": 1, "active": base["version"], "stable": base["version"],
            "policies": {base["version"]: base}, "canary": None, "reviews": [],
            "completed_tasks": 0, "last_review_task": 0, "history": [], "previous_stable": None}










def load(root):
    path = Path(root) / "policies" / "registry.json"
    if not path.exists():
        return initial()
    state = json.loads(path.read_text(encoding="utf-8"))
    if (state.get("version") != 1 or state.get("active") not in state.get("policies", {})
            or state.get("stable") not in state["policies"]
            or state["policies"].get("incumbent-v1") != incumbent()):
        raise ValueError("Invalid policy registry")
    for version, policy in state["policies"].items():
        if version == "incumbent-v1":
            continue
        parent = state["policies"].get(policy.get("parent"))
        if not parent or policy.get("version") != version:
            raise ValueError("Invalid policy ancestry")
        validate_candidate(policy, parent)
    canary = state.get("canary")
    if canary and (canary.get("version") != state["active"] or canary.get("previous") not in state["policies"]
                   or type(canary.get("remaining")) is not int or not 1 <= canary["remaining"] <= CANARY):
        raise ValueError("Invalid canary state")
    return state


def save(root, state, event):
    state["history"].append(dict(event, at=gov.utc()))
    gov.atomic(Path(root) / "policies" / "registry.json", state)


def active(root):
    state = load(root)
    return state["policies"][state["active"]]


def due(root):
    state = load(root)
    return (state["completed_tasks"] - state["last_review_task"] >= INTERVAL
            and state.get("review_attempts", 0) < MAX_REVIEWS)


def evidence(root):
    return [{"id": r["id"], "task_id": r["task_id"], "outcome": r["to"]}
            for r in gov.read_events(root) if r["event"] == "transition"
            and r["to"] in {"failed", "blocked", "quarantined", "interrupted"}][-20:]


def begin_review(root):
    if not due(root):
        raise ValueError("Policy review is not due")
    state = load(root)
    state["review_attempts"] = state.get("review_attempts", 0) + 1
    state["last_review_task"] = state["completed_tasks"]
    save(root, state, {"event": "review_started"})


def no_change(root, reason):
    state = load(root)
    save(root, state, {"event": "no_change", "reason": str(reason)[:500]})


def review(root, candidate, critic, proposer_id, critic_id, *, environment="live"):
    """Run the trusted evaluator. The caller holds the supervisor ownership lock."""
    state = load(root)
    if environment not in {"live", "fixture"}:
        raise ValueError("Invalid review environment")
    parent = state["policies"][state["active"]]
    validate_candidate(candidate, parent)
    known = {e["id"]: e for e in evidence(root)}
    refs = candidate["evidence"]
    if len(set(refs)) < 2 or any(r not in known for r in refs) or len({known[r]["outcome"] for r in refs}) != 1:
        raise ValueError("Policy requires recurring verified lifecycle evidence")
    favorable = critic_check(critic, proposer_id, critic_id)
    if len(state["reviews"]) >= MAX_REVIEWS:
        raise ValueError("Review budget exhausted")
    if any(r["candidate"] == candidate["version"] for r in state["reviews"]):
        raise ValueError("Candidate already reviewed")
    result = evaluation.compare(parent, candidate)
    record = {"candidate": candidate["version"], "policy": candidate, "critic": critic,
              "proposer_id": proposer_id, "critic_id": critic_id, "comparison": result,
              "would_promote": favorable and result["pass"], "environment": environment}
    state["reviews"].append(record)
    state["last_review_task"] = state["completed_tasks"]
    save(root, state, {"event": "shadow_review", "candidate": candidate["version"],
                       "would_promote": record["would_promote"]})
    return record


def activate(root, version, *, environment, quiescent, enabled=False):
    state = load(root)
    if environment != "fixture" or not enabled or not quiescent or state["canary"]:
        raise ValueError("Activation requires enabled fixture mode and a quiescent boundary")
    matches = [r for r in state["reviews"] if r["candidate"] == version]
    if (len(matches) != 1 or matches[0]["environment"] != "fixture" or not matches[0]["would_promote"]):
        raise ValueError("No passing trusted fixture comparison")
    row = matches[0]
    validate_candidate(row["policy"], state["policies"][state["active"]])
    # Re-run trusted gates at activation. Stored reports cannot grant authority.
    if not evaluation.compare(state["policies"][state["active"]], row["policy"])["pass"]:
        raise ValueError("Comparison no longer passes")
    state["policies"][version] = row["policy"]
    state["canary"] = {"version": version, "previous": state["active"], "remaining": CANARY}
    state["active"] = version
    save(root, state, {"event": "activated", "version": version})










def completed(root, attempt_id, *, accepted, safe, quiescent):
    if not quiescent:
        raise ValueError("Policy accounting requires a task boundary")
    state = load(root)
    if any(e.get("event") == "task_completed" and e.get("attempt_id") == attempt_id for e in state["history"]):
        return
    state["completed_tasks"] += 1
    canary = state["canary"]
    if canary:
        if not accepted or not safe:
            state["active"] = canary["previous"]
            state["stable"] = canary["previous"]
            state["canary"] = None
            state["history"].append({"event": "rollback", "attempt_id": attempt_id, "at": gov.utc()})
        else:
            canary["remaining"] -= 1
            if canary["remaining"] == 0:
                state["previous_stable"] = canary["previous"]
                state["stable"] = state["active"]
                state["canary"] = None
                state["history"].append({"event": "canary_passed", "at": gov.utc()})
    save(root, state, {"event": "task_completed", "attempt_id": attempt_id,
                       "accepted": accepted, "safe": safe})


def rollback(root, *, quiescent):
    if not quiescent:
        raise ValueError("Rollback requires a quiescent boundary")
    state = load(root)
    if state["canary"]:
        state["active"] = state["canary"]["previous"]
        state["stable"] = state["active"]
        state["canary"] = None
    else:
        previous = state.get("previous_stable")
        if previous:
            state["active"] = state["stable"] = previous
            state["previous_stable"] = state["policies"][previous].get("parent")
    save(root, state, {"event": "operator_rollback", "version": state["active"]})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("state", type=Path)
    args = parser.parse_args()
    print(json.dumps(load(args.state), indent=2))
