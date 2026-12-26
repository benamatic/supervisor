"""Retain engineering work while its approved acceptance resources are unavailable."""
from pathlib import Path

import governance as gov


def engineering_binding(cfg):
    """Separate approved engineering inputs from native resource availability."""
    import routed
    return {"local_gate": routed.gate_identity(cfg, include_native=False),
            "native": cfg.get("native_qa")}


def compatible(saved, current):
    if saved.get("local_gate") != current.get("local_gate"):
        return False
    old, new = saved.get("native") or {}, current.get("native") or {}
    # The binding operation may add resources for already approved obligations.
    # Existing policy, checks and resource definitions must remain unchanged.
    additive = {"builds", "nodes", "guest_acceptance"}
    if {k: v for k, v in old.items() if k not in additive} != {
            k: v for k, v in new.items() if k not in additive}:
        # A first binding introduces the native policy itself. Its authority is
        # checked by the normal profile/approved-plan validation at dispatch.
        if old or not new or new.get("checks"):
            return False
    return all(all(new.get(key, {}).get(name) == value
                   for name, value in old.get(key, {}).items()) for key in additive)


def record(a, root, cycle, base, target, task, gate, cfg):
    result = cycle / (task.get("queue", "integration") + ".result.json")
    if not result.is_file():
        reuse = cycle / "staged-reuse.json"
        if not reuse.is_file():
            return
        original = a.load_json(reuse)
        result_sha = original["result_sha256"]
    else:
        result_sha = a.sha_file(result)
    gov.atomic(cycle / "staged-candidate.json", {
        "version": 2, "task_signature": a.task_signature(task), "gate": gate,
        "engineering_binding": engineering_binding(cfg),
        "baseline": base, "target": target, "result_sha256": result_sha})


QA_RECOVERY_PREFIXES = ("Independent QA omitted required local observations",
                        "Independent QA observation selection:", "Independent QA did not select the required guest observations",
                        "Independent local observation",
                        "Independent QA evidence insufficient:", "Independent QA sufficiency review differs",
                        "Independent QA evidence or coverage differs",
                        "Missing mapped native evidence:", "QA review interrupted",
                        "Independent QA review protocol unavailable:", "Independent QA reviewer unavailable:")


def qa_recoverable(reason):
    return reason.startswith(QA_RECOVERY_PREFIXES)


def find(a, cfg, root, state, base, task, gate):
    for rejection in reversed(state.get("rejections", [])):
        if rejection.get("task_id") != task["id"]:
            continue
        if rejection.get("classification") == "behavioral":
            break
        if (
                rejection.get("classification") != "staged" and not
                (rejection.get("classification") == "infrastructure" and
                 qa_recoverable(rejection.get("reason", "")))):
            continue
        name = rejection.get("cycle_id", "")
        cycle = root / "runs" / name
        if cycle.resolve().parent != (root / "runs").resolve():
            continue
        path = cycle / "staged-candidate.json"
        if not path.is_file():
            continue
        from isolated_worker import pending
        if pending(cycle):
            continue
        if rejection.get("staged_candidate_sha256") and a.sha_file(path) != rejection["staged_candidate_sha256"]:
            raise a.Rejected("Retained stage checkpoint changed", kind="infrastructure")
        saved = a.load_json(path)
        if saved["task_signature"] != a.task_signature(task):
            continue
        if saved["gate"] != gate and not (
                saved.get("version") == 2 and
                compatible(saved["engineering_binding"], engineering_binding(cfg))):
            continue
        old, target = saved["baseline"], saved["target"]
        if any(base["files"].get(n) not in (old["files"].get(n), target["files"].get(n))
               or base.get("executable_modes", {}).get(n, 0) not in (
                   old.get("executable_modes", {}).get(n, 0), target.get("executable_modes", {}).get(n, 0))
               for n in a.snapshot_changes(old, target)):
            continue
        return cycle, saved
    return None


def restore(a, cfg, root, state, base, task, stage, gate):
    import routed
    found = find(a, cfg, root, state, base, task, gate)
    if not found:
        return None
    cycle, saved = found
    original, target = saved["baseline"], saved["target"]
    old_stage = cycle / "stage"
    observed = a.snapshot(a.stage_config(cfg, old_stage, original))
    origin = cycle
    seen = set()
    while (origin / "staged-reuse.json").is_file():
        if origin in seen:
            raise a.Rejected("Cyclic retained candidate ancestry", kind="infrastructure")
        seen.add(origin)
        origin = root / "runs" / a.load_json(origin / "staged-reuse.json")["previous_cycle"]
        if origin.resolve().parent != (root / "runs").resolve():
            raise a.Rejected("Invalid retained candidate ancestry", kind="infrastructure")
    result_path = origin / (task.get("queue", "integration") + ".result.json")
    if (observed["files"] != target["files"] or a.identity(observed) != a.identity(target)
            or a.sha_file(result_path) != saved["result_sha256"]):
        raise a.Rejected("Retained staged candidate changed", kind="infrastructure")
    result = a.load_json(result_path)
    if result.get("binding", {}).get("attempt_id") != origin.name or not result.get("tests"):
        raise a.Rejected("Retained engineering result changed", kind="infrastructure")
    routed.reapply_inventory(a, cfg, stage, base, original, target, old_stage, task["scope"])
    gov.atomic(stage.parent / "staged-reuse.json", {"previous_cycle": cycle.name,
               "original_candidate": a.identity(target), "result_sha256": saved["result_sha256"]})
    return dict(result, discoveries=[])
