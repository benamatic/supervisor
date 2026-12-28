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
                        "Independent probe adjudication remains unresolved",
                        "Independent QA observation selection:", "Independent QA did not select the required guest observations",
                        "Independent local observation",
                        "Independent QA evidence insufficient:", "Independent QA sufficiency review differs",
                        "Independent QA evidence or coverage differs",
                        "Missing mapped native evidence:", "QA review interrupted",
                        "Independent QA review protocol unavailable:", "Independent QA reviewer unavailable:")


def qa_recoverable(reason):
    return reason.startswith(QA_RECOVERY_PREFIXES)


def delivered_feedback(a, cycle, rejection):
    """Read a blocked delivered-design judgment for its exact retained candidate."""
    try:
        saved_path = cycle / "staged-candidate.json"
        if not (cycle / "delivered_design_review.result.json").is_file() or a.sha_file(saved_path) != rejection.get("staged_candidate_sha256"):
            return None
        saved = a.load_json(saved_path)
        review_path = cycle / "delivered_design_review.correction.result.json"
        if not review_path.is_file():
            review_path = cycle / "delivered_design_review.result.json"
        review = a.load_json(review_path)
        plan = a.load_json(cycle / "evidence/reviewed-redesign.json")["plan"]
        binding = review["binding"]
        if (binding.get("attempt_id") != cycle.name or
                any(binding.get(k) != v for k, v in a.identity(saved["target"]).items()) or
                review.get("redesign_review", {}).get("status") not in ("pass", "blocked") or
                review["redesign_review"].get("plan_sha256") != gov.digest(plan)):
            return None
        return review["redesign_review"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def delivered_retry(a, root, state, task):
    rows = [r for r in state.get("rejections", []) if r.get("task_id") == task["id"]]
    if rows and rows[-1].get("reason") == "QA review interrupted":
        seed = root / "runs" / rows[-1]["cycle_id"] / "staged-seed.json"
        if seed.is_file() and len(rows) > 1 and a.load_json(seed).get("previous_cycle") == rows[-2]["cycle_id"]:
            rows = rows[:-1]
    if not rows or rows[-1].get("reason") != "Delivered architecture review incomplete":
        return None
    cycle = root / "runs" / rows[-1]["cycle_id"]
    if cycle.resolve().parent != (root / "runs").resolve():
        return None
    feedback = delivered_feedback(a, cycle, rows[-1])
    if not feedback:
        return None
    saved = a.load_json(cycle / "staged-candidate.json")
    if saved["task_signature"] != a.task_signature(task):
        return None
    # Repeating the identical candidate cannot resolve an architectural judgment.
    for previous in reversed(rows[:-1]):
        if previous.get("reason") != "Delivered architecture review incomplete":
            continue
        path = root / "runs" / previous["cycle_id"] / "staged-candidate.json"
        if path.is_file() and a.sha_file(path) == previous.get("staged_candidate_sha256"):
            if a.identity(a.load_json(path)["target"]) == a.identity(saved["target"]):
                metrics = cycle / "evidence/redesign-metrics.json"
                if not metrics.is_file() or "structure" in a.load_json(metrics):
                    return None
            break
    return feedback


def _reviewed_rows(state, task, root, a):
    rows = [r for r in state.get("rejections", []) if r.get("task_id") == task["id"]]
    if (
        rows
        and rows[-1].get("reason", "").startswith("Cannot read JSON ")
        and "delivered_design_review.result.json" in rows[-1]["reason"]
    ):
        retry = root / "runs" / rows[-1]["cycle_id"] / "staged-seed.json"
        if (
            retry.is_file()
            and len(rows) > 1
            and a.load_json(retry).get("previous_cycle") == rows[-2]["cycle_id"]
        ):
            rows = rows[:-1]
    return rows


def _worker_mismatch(worker, a, saved, log):
    return (
        worker["candidate"] != a.identity(saved["target"])
        or a.sha_file(log) != worker["log_sha256"]
        or not any((worker.get("unittest_summary") or {}).get(k, 0) for k in ("failures", "errors"))
    )


def reviewed_failure_feedback(a, root, state, task):
    """Read a distinct measured check failure on a reviewed engineering stage."""
    from codex_access import project_check_evidence
    rows = _reviewed_rows(state, task, root, a)
    if not rows or rows[-1].get("reason") != "Deterministic validation failed":
        return None
    try:
        rejection = rows[-1]
        cycle = root / "runs" / rejection["cycle_id"]
        if cycle.resolve().parent != (root / "runs").resolve():
            return None
        saved_path = cycle / "staged-candidate.json"
        if a.sha_file(saved_path) != rejection.get("staged_candidate_sha256"):
            return None
        saved = a.load_json(saved_path)
        if saved["task_signature"] != a.task_signature(task) or not (cycle / "evidence/reviewed-redesign.json").is_file():
            return None
        project_check_evidence(cycle / "evidence/test_commands.json", cycle)
        worker = a.load_json(cycle / "evidence/test_commands-0.worker.json")
        log = Path(worker["log"])
        if (_worker_mismatch(worker, a, saved, log)):
            return None
        text = log.read_text(encoding="utf-8", errors="replace")
        failures = [line for line in text.splitlines() if line.startswith(("FAIL: ", "ERROR: "))]
        if not failures:
            return None
        # Repeat observations of the same failed test require a new design disposition.
        for previous in reversed(rows[:-1]):
            prior = root / "runs" / previous["cycle_id"] / "evidence/test_commands-0.worker.log"
            if previous.get("reason") == "Deterministic validation failed" and prior.is_file():
                prior_failures = [line for line in prior.read_text(encoding="utf-8", errors="replace").splitlines()
                                  if line.startswith(("FAIL: ", "ERROR: "))]
                if prior_failures == failures:
                    return None
            if previous.get("reason") == "Behavior investigation recorded: reviewed_design":
                break
        reviewed_failures = sum(1 for row in rows if row.get("reason") == "Deterministic validation failed"
            and (root / "runs" / row["cycle_id"] / "evidence/reviewed-redesign.json").is_file())
        if reviewed_failures >= 3:
                return None
        return {"cycle": cycle.name, "candidate": worker["candidate"],
                "failed_tests": failures,
                "excerpt": text[-5000:]}
    except (OSError, ValueError, KeyError, TypeError):
        return None


SELECTION_FAILURE = "Independent local observation unavailable: Invalid independently selected local observation"


def _matching_records(state, task_id, block):
    return [
        r
        for r in state.get("rejections", [])
        if r.get("task_id") == task_id
        and r.get("reason") == SELECTION_FAILURE
        and r.get("classification") == "infrastructure"
        and r.get("baseline") == block.get("tree_id")
    ]


def _checkpoint_mismatch(checkpoint, candidate, selection, rejection):
    return (
        checkpoint["candidate"] != candidate
        or selection["candidate"] != candidate
        or checkpoint["baseline"]["tree_id"] != rejection["baseline"]
        or selection["configuration"] != checkpoint["local_gate"]
    )


def _task_mismatch(task, task_id, saved):
    return (
        task["task_id"] != task_id
        or saved["task_signature"] != task["task_revision"]
        or gov.digest({k: v for k, v in task.items() if k != "contract_hash"}) != task["contract_hash"]
    )


def _binding_mismatch(binding, task_id, cycle, candidate, task):
    return (
        binding.get("task_id") != task_id
        or binding.get("attempt_id") != cycle.name
        or any(binding.get(k) != candidate[k] for k in ("candidate_id", "source_id", "tree_id"))
        or binding.get("contract_hash") != task["contract_hash"]
    )


def _check_events(events, json, messages):
    for line in events.read_text(encoding="utf-8").splitlines():
        item = json.loads(line).get("item", {})
        if item.get("type") == "agent_message":
            try:
                messages.append(json.loads(item["text"]))
            except (ValueError, KeyError, TypeError):
                continue


def selection_failure_recoverable(a, root, state, task_id, block):
    """Recognize the recorded failed-criterion selection bug without crediting its QA."""
    from isolated_worker import pending
    import json
    try:
        if block.get("reason") != SELECTION_FAILURE:
            return False
        matches = _matching_records(state, task_id, block)
        if not matches:
            return False
        rejection = matches[-1]
        cycle = root / "runs" / rejection["cycle_id"]
        if cycle.resolve().parent != (root / "runs").resolve() or pending(cycle):
            return False
        if a.load_json(cycle / "result.json") != rejection or (cycle / "promotion.json").exists():
            return False
        bindings = {"staged-candidate.json": "staged_candidate_sha256",
                    "qa-checkpoint.json": "qa_checkpoint_sha256",
                    "evidence/local-request-selection.json": "local_request_selection_sha256",
                    "evidence/local-verification.json": "local_verification_sha256"}
        if any(a.sha_file(cycle / name) != rejection[key] for name, key in bindings.items()):
            return False
        saved = a.load_json(cycle / "staged-candidate.json")
        checkpoint = a.load_json(cycle / "qa-checkpoint.json")
        selection = a.load_json(cycle / "evidence/local-request-selection.json")
        candidate = a.identity(saved["target"])
        if (_checkpoint_mismatch(checkpoint, candidate, selection, rejection)):
            return False
        task = a.load_json(cycle / "task-contract.json")
        if (_task_mismatch(task, task_id, saved)):
            return False
        selected = {r["requirement_id"] for r in selection["requests"]}
        for path in cycle.glob("routed_qa.observations*.result.json"):
            review = a.load_json(path)
            binding = review.get("binding", {})
            if (_binding_mismatch(binding, task_id, cycle, candidate, task)):
                continue
            events = path.with_name(path.name.replace(".result.json", ".events.jsonl"))
            if events.stat().st_size > 32 * 1024 * 1024:
                continue
            messages = []
            _check_events(events, json, messages)
            if review not in messages:
                continue
            failed = {c["id"] for c in review["criteria"] if c["status"] == "fail"}
            if failed & selected & set(task["requirement_ids"]) and any(
                    f.get("basis") == "candidate" and set(f.get("requirement_ids", [])) & failed & selected
                    for f in review["findings"]):
                return True
        return False
    except (OSError, ValueError, KeyError, TypeError, a.AgencyError):
        return False


def _attempt_status(root, cycle, a, rejection, evidence):
    return (
        gov.attempt_state(root, cycle.name) != "failed"
        or a.load_json(cycle / "result.json") != rejection
        or not rejection.get("staged_candidate_sha256")
        or any(cycle.glob("promotion.json"))
        or any(
            path
            for pattern in (
                "native-verification.json",
                "*.worker.json",
                "worker-boundaries/*.json",
                "scratch-ownership/*.json",
                "project-worker-*",
            )
            for path in evidence.glob(pattern)
        )
    )


def _contract_mismatch(contract, contract_binding, plan, plan_binding):
    return (
        any(contract.get(k) != v for k, v in contract_binding.items())
        or any(plan.get(k) != v for k, v in plan_binding.items())
        or gov.digest({k: v for k, v in contract.items() if k != "contract_hash"})
        != contract["contract_hash"]
    )


def _classify_frames(re, lines, runner, project_runner, cfg):
    frames = [
        re.fullmatch(r'  File "(.+)", line [0-9]+, in (.+)', line)
        for line in lines
        if line.startswith('  File "')
    ]
    expected = [
        (runner, phase) for phase in ("<module>", "main", "run", "_run", "runtime", "verify_inventory")
    ]
    expected.append((runner.with_name("inventory.py"), "verify_inventory"))
    if (
        lines[0] != "Traceback (most recent call last):"
        or lines[-1] != "ValueError: Tool inventory differs from the pinned manifest"
        or [(Path(match[1]), match[2]) for match in frames if match] != expected
        or "    root = runtime(config)" not in lines
    ):
        return False
    # Verify the current approved contents, not a relaxed or rewritten
    # manifest. Runtime verifies its pinned toolchains as well.
    project_runner.runtime(cfg)
    return True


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
    from codex_access import project_check_evidence

    evidence = cycle / "evidence"
    try:
        if (_attempt_status(root, cycle, a, rejection, evidence)):
            return False
        plan = a.load_json(evidence / "project-qa-plan.json")
        contract = a.load_json(cycle / "task-contract.json")
        candidate = a.identity(saved["target"])
        contract_binding = {"task_id": task["id"], "attempt_id": cycle.name,
                            "task_revision": a.task_signature(task), "baseline": a.identity(saved["baseline"])}
        plan_binding = {"task_id": task["id"], "candidate": candidate, "files": saved["target"]["files"],
                        "contract_hash": contract["contract_hash"],
                        "configuration_sha256": project_runner.check_configuration(cfg)}
        if (_contract_mismatch(contract, contract_binding, plan, plan_binding)):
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
        expected_command = [sys.executable, "-I", "-B", str(runner), "--config", cfg["_config_path"],
                            "--stem", stem, "--timeout"]
        same_runner = runner.name == current.name and all(a.sha_file(runner.with_name(name)) == a.sha_file(current.with_name(name))
                                                          for name in (current.name, "inventory.py"))
        if (row["check_index"] != 0 or row["host_stem"] != stem
                or plan["commands"][stem] != cfg[group][0] or argv[:-1] != expected_command or not same_runner):
            return False
        stdout, stderr = (evidence / (stem + "." + stream + ".log") for stream in ("stdout", "stderr"))
        if stdout.stat().st_size != 0 or stderr.stat().st_size > 32768:
            return False
        if set(project_check_evidence(evidence / (group + ".json"), cycle)) != {stdout, stderr}:
            return False
        lines = stderr.read_text(encoding="utf-8", errors="strict").splitlines()
        return _classify_frames(re, lines, runner, project_runner, cfg)
    except (OSError, ValueError, KeyError, IndexError, TypeError, a.AgencyError):
        return False


def _selection_rejected(rejection, seed, permission):
    return rejection.get("classification") == "behavioral" and not (
        seed
        and (
            rejection.get("reason") == "Independent local observation measured an application mismatch"
            or permission
            and rejection.get("cycle_id") == permission["cycle"]
        )
    )


def _infrastructure_seed(seed, infrastructure, rejection, a, root):
    return (
        seed
        and infrastructure
        and rejection.get("reason") == "Delivered architecture review incomplete"
        and delivered_feedback(a, root / "runs" / rejection.get("cycle_id", ""), rejection)
    )


def _invalid_seed(seed, selection_failure, delivered, permitted, rejection):
    return (
        seed
        and not selection_failure
        and not delivered
        and not permitted
        and (
            not rejection.get("staged_candidate_sha256")
            or not rejection.get("reason", "").startswith(
                (
                    "Independent QA evidence insufficient:",
                    "Independent QA observation selection:",
                    "Independent QA sufficiency review differs",
                    "Independent local observation measured an application mismatch",
                )
            )
        )
    )


def _stale_gate(seed, saved, gate, cfg):
    return (
        not seed
        and saved["gate"] != gate
        and not (
            saved.get("version") == 2 and compatible(saved["engineering_binding"], engineering_binding(cfg))
        )
    )


def find(a, cfg, root, state, base, task, gate, *, seed=False):
    permission = reviewed_failure_feedback(a, root, state, task) if seed else None

    def unsupported_rejection():
        return (
            rejection.get("classification") != "staged"
            and not permitted
            and not (infrastructure and qa_recoverable(rejection.get("reason", "")))
            and not resource_failure
            and not selection_failure
            and not delivered
        )

    for rejection in reversed(state.get("rejections", [])):
        if rejection.get("task_id") != task["id"]:
            continue
        if _selection_rejected(rejection, seed, permission):
            break
        infrastructure = rejection.get("classification") == "infrastructure"
        resource_failure = infrastructure and rejection.get("reason") == "Isolated check infrastructure failed; inspect check evidence"
        selection_failure = (infrastructure and rejection.get("reason") == SELECTION_FAILURE
            and selection_failure_recoverable(a, root, state, task["id"],
                {"reason": SELECTION_FAILURE, "tree_id": rejection.get("baseline")}))
        delivered = (_infrastructure_seed(seed, infrastructure, rejection, a, root))
        permitted = permission and rejection.get("cycle_id") == permission["cycle"]
        if (unsupported_rejection()):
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
        if _invalid_seed(seed, selection_failure, delivered, permitted, rejection):
            continue
        if _stale_gate(seed, saved, gate, cfg):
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


def restore(a, cfg, root, state, base, task, stage, gate, *, seed=False):
    import routed
    found = find(a, cfg, root, state, base, task, gate, seed=seed)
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
    # A linked repair's retained target includes its admitted parent inventory.
    scope = task["lineage"]["parent_scope"] if task.get("lineage") else task["scope"]
    routed.reapply_inventory(a, cfg, stage, base, original, target, old_stage, scope)
    if seed:
        gov.atomic(stage.parent / "staged-seed.json", {"previous_cycle": cycle.name,
                   "original_candidate": a.identity(target), "result_sha256": saved["result_sha256"],
                   "checkpoint_sha256": a.sha_file(cycle / "staged-candidate.json")})
        return None
    gov.atomic(stage.parent / "staged-reuse.json", {"previous_cycle": cycle.name,
               "original_candidate": a.identity(target), "result_sha256": saved["result_sha256"]})
    return dict(result, discoveries=[])
