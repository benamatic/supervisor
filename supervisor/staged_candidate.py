"""Retain engineering work while its approved acceptance resources are unavailable."""
from pathlib import Path

import governance as gov


def engineering_binding(cfg):
    """Separate approved engineering inputs from native resource availability."""
    import routed
    local = dict(cfg)
    native = local.pop("native_qa", None)
    return {"local_gate": routed.gate_identity(local), "native": native}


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
        return
    gov.atomic(cycle / "staged-candidate.json", {
        "version": 2, "task_signature": a.task_signature(task), "gate": gate,
        "engineering_binding": engineering_binding(cfg),
        "baseline": base, "target": target, "result_sha256": a.sha_file(result)})


def find(a, cfg, root, state, base, task, gate):
    for rejection in reversed(state.get("rejections", [])):
        if rejection.get("task_id") != task["id"] or rejection.get("classification") != "staged":
            continue
        name = rejection.get("cycle_id", "")
        cycle = root / "runs" / name
        if cycle.resolve().parent != (root / "runs").resolve():
            continue
        path = cycle / "staged-candidate.json"
        if not path.is_file():
            continue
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
    result_path = cycle / (task.get("queue", "integration") + ".result.json")
    if (observed["files"] != target["files"] or a.identity(observed) != a.identity(target)
            or a.sha_file(result_path) != saved["result_sha256"]):
        raise a.Rejected("Retained staged candidate changed", kind="infrastructure")
    result = a.load_json(result_path)
    if result.get("binding", {}).get("attempt_id") != cycle.name or not result.get("tests"):
        raise a.Rejected("Retained engineering result changed", kind="infrastructure")
    routed.reapply_inventory(a, cfg, stage, base, original, target, old_stage, task["scope"])
    gov.atomic(stage.parent / "staged-reuse.json", {"previous_cycle": cycle.name,
               "original_candidate": a.identity(target), "result_sha256": saved["result_sha256"]})
    return dict(result, discoveries=[])
