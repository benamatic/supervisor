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


def pinned_runtime_failure(a, cfg, root, cycle, rejection, task, saved):
    """Recover a host-observed pre-execution pinned-runtime inventory failure.

    Legacy runner failures have no typed resource receipt. Accept only the
    exact trusted runtime-validation traceback, the recorded host command and
    matching frozen candidate/contract. No worker or native action may have
    started. This restores engineering only; all QA runs normally.
    """
    import re
    import sys
    import project_runner

    evidence = cycle / "evidence"
    try:
        if (gov.attempt_state(root, cycle.name) != "failed"
                or a.load_json(cycle / "result.json") != rejection
                or not rejection.get("staged_candidate_sha256")
                or (cycle / "promotion.json").exists()
                or (evidence / "native-verification.json").exists()
                or any(evidence.glob("*.worker.json"))
                or any((evidence / "worker-boundaries").glob("*.json"))
                or any((evidence / "scratch-ownership").glob("*.json"))
                or any(evidence.glob("project-worker-*"))):
            return False
        plan = a.load_json(evidence / "project-qa-plan.json")
        contract = a.load_json(cycle / "task-contract.json")
        candidate = a.identity(saved["target"])
        if (plan["candidate"] != candidate or plan["files"] != saved["target"]["files"]
                or plan["task_id"] != task["id"] or contract["task_id"] != task["id"]
                or contract["attempt_id"] != cycle.name or contract["task_revision"] != a.task_signature(task)
                or contract["baseline"] != a.identity(saved["baseline"])
                or plan["contract_hash"] != contract["contract_hash"]
                or gov.digest({k: v for k, v in contract.items() if k != "contract_hash"}) != contract["contract_hash"]
                or plan["configuration_sha256"] != project_runner.check_configuration(cfg)):
            return False
        failures = []
        for group in ("validation_commands", "test_commands", "protected_commands"):
            document = a.load_json(evidence / (group + ".json"))
            if document["task_id"] != task["id"] or document["tree_id"] != candidate["tree_id"]:
                return False
            failures.extend((group, row) for row in document["results"])
        if len(failures) != 1:
            return False
        group, row = failures[0]
        if group == "protected_commands" or row.get("worker_error") is not True or row.get("exit_code") != 1:
            return False
        stem = group + "-0"
        argv = row["argv"]
        runner = Path(argv[3])
        current = Path(project_runner.__file__)
        if (row["check_index"] != 0 or row["host_stem"] != stem
                or plan["commands"][stem] != cfg[group][0] or len(argv) != 10
                or argv[:3] != [sys.executable, "-I", "-B"]
                or argv[4:9] != ["--config", cfg["_config_path"], "--stem", stem, "--timeout"]
                or runner.name != current.name or a.sha_file(runner) != a.sha_file(current)
                or a.sha_file(runner.with_name("inventory.py")) != a.sha_file(current.with_name("inventory.py"))):
            return False
        for stream in ("stdout", "stderr"):
            path = evidence / (stem + "." + stream + ".log")
            if row[stream] != str(path) or a.sha_file(path) != row[stream + "_sha256"]:
                return False
        if (evidence / (stem + ".stdout.log")).stat().st_size != 0:
            return False
        stderr = evidence / (stem + ".stderr.log")
        if stderr.stat().st_size > 32768:
            return False
        lines = stderr.read_text(encoding="utf-8", errors="strict").splitlines()
        frames = [re.fullmatch(r'  File "(.+)", line [0-9]+, in (.+)', line) for line in lines if line.startswith('  File "')]
        expected = [(runner, phase) for phase in ("<module>", "main", "run", "_run", "runtime", "verify_inventory")]
        expected.append((runner.with_name("inventory.py"), "verify_inventory"))
        if (lines[0] != "Traceback (most recent call last):"
                or lines[-1] != "ValueError: Tool inventory differs from the pinned manifest"
                or [(Path(match[1]), match[2]) for match in frames if match] != expected
                or "    root = runtime(config)" not in lines):
            return False
        # Verify the current approved contents, not a relaxed or rewritten
        # manifest. Runtime verifies its pinned toolchains as well.
        project_runner.runtime(cfg)
        return True
    except (OSError, ValueError, KeyError, IndexError, TypeError, a.AgencyError):
        return False


def find(a, cfg, root, state, base, task, gate):
    for rejection in reversed(state.get("rejections", [])):
        if rejection.get("task_id") != task["id"]:
            continue
        if rejection.get("classification") == "behavioral":
            break
        infrastructure = rejection.get("classification") == "infrastructure"
        resource_failure = infrastructure and rejection.get("reason") == "Isolated check infrastructure failed; inspect check evidence"
        if (rejection.get("classification") != "staged"
                and not (infrastructure and qa_recoverable(rejection.get("reason", "")))
                and not resource_failure):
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
        if resource_failure and not pinned_runtime_failure(a, cfg, root, cycle, rejection, task, saved):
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
