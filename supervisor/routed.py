"""Serial engineering routing, linked repair admission and requirement verification."""
from pathlib import Path
import json
import shutil
import time
import uuid
from contextlib import contextmanager

import governance as gov

GUEST_REGISTRATION_BLOCK = "Guest provider registration unavailable: "


def correction_coverage_matches(response, evidence_hash, batch, wanted):
    """A correction may cover the requested criteria or the entire reviewed batch."""
    ids = [c["id"] for c in response["criteria"]]
    return (response["evidence_sha256"] == evidence_hash and len(ids) == len(set(ids))
            and bool(wanted) and set(wanted) <= set(ids) <= set(batch))


def review_subset_matches(response, evidence_hash, wanted):
    """A partial review may only contain unique assigned criterion IDs."""
    ids = [c["id"] for c in response["criteria"]]
    return (response["evidence_sha256"] == evidence_hash and bool(ids)
            and len(ids) == len(set(ids)) and set(ids) <= set(wanted))


def empty_review_matches(response, evidence_hash):
    """An empty response can be retried without granting any review credit."""
    return (response["evidence_sha256"] == evidence_hash and response["criteria"] == []
            and response["status"] != "fail" and not response.get("findings")
            and not response.get("local_requests"))


def observation_selection_groups(ids):
    """Bound selection prompts without changing the original review cohort."""
    ids = sorted(ids)
    return [ids[i:i + 3] for i in range(0, len(ids), 3)]


def observation_correction_packet(a, cycle_dir, number, round_number, batch_prior, required, wanted, selected, missing, invalid):
    """Bind a correction to the outstanding criteria and their own index."""
    subset = {rid: required[rid] for rid in sorted(wanted)}
    path = cycle_dir / "evidence" / f"requirements-observation-{number}-{round_number}.json"
    a.write_json(path, subset)
    packet = dict(batch_prior, requirements_index=str(path), requirements_sha256=a.sha_file(path),
                  requirement_count=len(subset), retained_local_requests=list(selected.values()),
                  required_local_observations=sorted(wanted), correction_criterion_ids=sorted(wanted),
                  missing_local_observations=sorted(missing), invalid_local_observations=invalid)
    if "requirements" in packet:
        packet["requirements"] = subset
    for key in ("previous_insufficient_observations", "previous_accepted_regression_requests",
                "previous_measured_request_hints"):
        packet[key] = {rid: value for rid, value in packet.get(key, {}).items() if rid in wanted}
    return packet, path


def enabled(cfg):
    return cfg.get("workflow", "routed" if cfg["mode"] == "project" else "legacy") == "routed"


def offered(cfg, state, tasks, *, accepted_dependencies=None, blockers=None, sort=True, accepted_ids=None):
    """Only the supervisor admits proposals; dependencies refer to accepted task IDs."""
    accepted = (accepted_ids if accepted_ids is not None else
                {d["task_id"] for d in state["decisions"] if d["outcome"] == "accepted"})
    dependencies = accepted if accepted_dependencies is None else accepted_dependencies
    pending = {tid: task for tid, task in state.get("routed_tasks", {}).items()
               if state.get("routed_task_status", {}).get(tid, {}).get("status") not in ("superseded", "needs_reproduction")}
    parents = {t["id"]: t for t in tasks}
    suspended = set()
    for repair in pending.values():
        lineage = repair.get("lineage")
        if not lineage or repair["id"] in accepted:
            continue
        parent = lineage["parent_task"]
        if parent not in parents:
            state.setdefault("task_blocks", {})[repair["id"]] = {"reason": "Parent contract removed", "permanent": True}
        elif repair["id"] not in state.get("task_blocks", {}):
            suspended.add(parent)
    result = []
    seen = set()
    canonical = {task["id"] for task in tasks}
    for task in [*tasks, *pending.values()]:
        tid = task["id"]
        if tid in seen:
            raise ValueError("Duplicate routed task ID: " + tid)
        seen.add(tid)
        if task.get("queue", "integration") not in ("integration", "break-fix"):
            raise ValueError("Unknown task queue")
        missing = set(task.get("dependencies", [])) - dependencies
        if missing and blockers is not None and tid in canonical:
            blockers.append({"id": tid, "kind": "dependency", "reason": "Unmet dependencies: " + ", ".join(sorted(missing))})
        if missing or tid in suspended or (task.get("prerequisite") and not task.get("_agency_prerequisite_ready")):
            continue
        result.append(task)
    # Explicit priority wins, then canonical break-fix, then stable input order.
    return sorted(result, key=lambda t: (-int(t.get("priority", 0)), t.get("queue") != "break-fix")) if sort else result


def fair_order(state, tasks):
    """Bound consecutive dispatches while both queues have eligible work."""
    dispatch = state.get("queue_dispatch", {})
    if dispatch.get("count", 0) >= 3 and tasks:
        tasks.sort(key=lambda task: task.get("queue", "integration") == dispatch.get("queue"))


def record_dispatch(state, task):
    queue = task.get("queue", "integration")
    previous = state.get("queue_dispatch", {})
    state["queue_dispatch"] = {"queue": queue, "count": min(3, previous.get("count", 0) + 1)
                               if previous.get("queue") == queue else 1}


def synchronize_task_revisions(state, signatures):
    """Keep retry budgets attached to the operator's exact task revision."""
    revisions = state.setdefault("task_revisions", {})
    for tid, signature in signatures.items():
        revision = revisions.setdefault(tid, {"current": signature, "history": {}})
        previous = revision["current"]
        if previous == signature:
            continue
        history = revision["history"]
        history[previous] = {"attempts": state["attempts"].pop(tid, []),
                             "block": state["task_blocks"].pop(tid, None)}
        restored = history.pop(signature, {})
        if restored.get("attempts"):
            state["attempts"][tid] = restored["attempts"]
        if restored.get("block"):
            state["task_blocks"][tid] = restored["block"]
        revision["current"] = signature


from contextvars import ContextVar

_gate_snapshot = ContextVar("supervisor_gate_snapshot", default=None)


@contextmanager
def gate_snapshot(cfg):
    token = _gate_snapshot.set((cfg, gate_identity(cfg)))
    try:
        yield
    finally:
        _gate_snapshot.reset(token)


def gate_identity(cfg, *, include_native=True):
    cached = _gate_snapshot.get()
    if include_native and cached is not None and cached[0] is cfg:
        return cached[1]
    if cfg.get("mode") == "project":
        import project_runner
        if cfg.get("approved_plan"):
            import approved_plan
            approved_plan.verify_profile(cfg)
        base = project_runner.check_configuration(cfg)
        if include_native and cfg.get("native_qa"):
            from native_qa.integration import gate_identity
            base = gov.digest([base, gate_identity(cfg["native_qa"])])
        return gov.digest([base, cfg["task_prerequisites"]]) if cfg.get("task_prerequisites") else base
    if cfg.get("mode") == "fixture":
        return gov.digest({key: cfg.get(key) for key in ("validation_commands", "test_commands")})
    return None


def requirement_ids(task):
    return task.get("requirement_ids") or [task["id"] + ":C" + str(i + 1) for i in range(len(task["criteria"]))]


def requirements(cfg, root, task=None, *, current=None, persist=True, planned_tasks=None, retained_ids=()):
    """Synchronize definitions, preserving the delivered regression floor."""
    path = root / "requirements.json"
    ledger = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {
        "version": 2, "history": {}, "active": {}, "verification": {}, "lifecycle": {}}
    original_digest = gov.digest(ledger) if path.exists() else None
    if (ledger.get("version") not in (1, 2) or
            any(not isinstance(ledger.get(key), dict) for key in ("history", "active", "verification"))):
        raise ValueError("Invalid requirements ledger; preserve it for inspection")
    lifecycle = ledger.setdefault("lifecycle", {})
    if (not isinstance(lifecycle, dict) or
            any(value not in ("planned", "open", "delivered", "regressed", "superseded") for value in lifecycle.values())):
        raise ValueError("Invalid requirements lifecycle")
    definitions = ledger["active"]
    historical_ids = set()
    if ledger["version"] == 1 and (root / "state.json").is_file():
        state = json.loads((root / "state.json").read_text(encoding="utf-8"))
        for decision in state.get("decisions", []):
            if decision.get("outcome") != "accepted":
                continue
            tid = decision["task_id"]
            contract_path = root / "runs" / decision["cycle_id"] / "task-contract.json"
            if contract_path.is_file() and contract_path.resolve().is_relative_to((root / "runs").resolve()):
                contract = json.loads(contract_path.read_text(encoding="utf-8"))
                if contract.get("contract_hash") == gov.digest({k: v for k, v in contract.items() if k != "contract_hash"}):
                    historical_ids.update(contract.get("requirement_ids", []))
            historical_ids.update(rid for rid in definitions if rid.startswith(tid + ":C"))
    for rid, entry in definitions.items():
        lifecycle.setdefault(rid, "regressed" if rid in historical_ids else "planned")
    ledger["version"] = 2
    spec = cfg.get("requirements_file")
    if spec:
        entries = json.loads(Path(spec).read_text(encoding="utf-8-sig"))["requirements"]
        incoming = {}
        for entry in entries:
            if not all(isinstance(entry.get(k), str) and entry[k] for k in ("id", "text", "version")):
                raise ValueError("Invalid operator requirement")
            rid = entry["id"]
            if rid in incoming:
                raise ValueError("Duplicate requirement")
            incoming[rid] = dict(entry, origin="spec")
        for rid, entry in definitions.items():
            if entry.get("origin") == "spec" and rid not in incoming:
                lifecycle[rid] = "superseded"
        for rid, entry in incoming.items():
            old = definitions.get(rid)
            if old and old != entry and old["version"] == entry["version"]:
                raise ValueError("Requirement revision must change version: " + rid)
            if old != entry or lifecycle.get(rid) == "superseded":
                lifecycle[rid] = "regressed" if lifecycle.get(rid) in ("delivered", "regressed") else "planned"
            definitions[rid] = entry
    ids = []
    offered_ids = set(retained_ids)
    offered_text = {}
    for assignment in [*(planned_tasks or []), *([task] if task else [])]:
        assignment_ids = requirement_ids(assignment)
        if assignment is task:
            ids = assignment_ids
        if len(assignment_ids) != len(assignment["criteria"]) or len(set(assignment_ids)) != len(assignment_ids):
            raise ValueError("Requirement IDs must map one-to-one to criteria")
        for rid, text in zip(assignment_ids, assignment["criteria"]):
            offered_ids.add(rid)
            if offered_text.setdefault(rid, text) != text:
                raise ValueError("Assignments disagree on requirement text: " + rid)
            entry = definitions.get(rid)
            if spec and assignment.get("requirement_ids") and not (assignment.get("lineage") and rid.startswith(assignment["id"] + ":C")) and (not entry or entry["text"] != text or lifecycle.get(rid) == "superseded"):
                raise ValueError("Task requirement differs from operator specification: " + rid)
            if not entry:
                definitions[rid] = {"id": rid, "text": text, "version": "1", "origin": "task"}
            elif entry["text"] != text:
                # Only implicit, task-owned criteria can be revised here.
                # Shared and specification-owned IDs require explicit versioned definitions.
                if (planned_tasks is None or assignment.get("requirement_ids") or
                        entry.get("origin") != "task"):
                    raise ValueError("Requirement ID reused with different text: " + rid)
                definitions[rid] = dict(entry, text=text, version=str(int(entry["version"]) + 1))
                lifecycle[rid] = "regressed" if lifecycle[rid] in ("delivered", "regressed") else "planned"
            lifecycle.setdefault(rid, "planned")
            if lifecycle[rid] == "superseded" and definitions[rid].get("origin") == "task":
                lifecycle[rid] = "planned"
                ledger["verification"].pop(rid, None)
            if assignment is task and lifecycle[rid] == "planned":
                lifecycle[rid] = "open"
    if planned_tasks is not None:
        for rid, entry in definitions.items():
            if (entry.get("origin") == "task" and rid not in offered_ids and
                    lifecycle[rid] in ("planned", "open")):
                lifecycle[rid] = "superseded"
    gate = gate_identity(cfg)
    for rid, entry in definitions.items():
        fingerprint = gov.digest(entry)
        ledger["history"].setdefault(rid, {})[fingerprint] = entry
        old = ledger["verification"].get(rid, {})
        if old.get("definition") != fingerprint or (lifecycle[rid] == "delivered" and (
                (current and old.get("candidate") != current) or (gate and old.get("gate_sha256") != gate))):
            if lifecycle[rid] == "delivered":
                lifecycle[rid] = "regressed"
            ledger["verification"][rid] = {"status": "open", "definition": fingerprint}
    if persist and gov.digest(ledger) != original_digest:
        gov.atomic(path, ledger)
    return ledger, ids


def lifecycle_summary(ledger):
    counts = {status: sum(value == status for value in ledger["lifecycle"].values())
              for status in ("planned", "open", "delivered", "regressed", "superseded")}
    return {**counts, "verified_current": bool(counts["delivered"]) and
            not any(counts[status] for status in ("planned", "open", "regressed"))}


def applicable(ledger, ids):
    return {rid: entry for rid, entry in ledger["active"].items()
            if rid in ids or ledger["lifecycle"][rid] in ("delivered", "regressed") or
            (entry.get("invariant") is True and ledger["lifecycle"][rid] != "superseded")}


def engineering_requirements(cfg, ledger, ids):
    import qa_oversight
    if qa_oversight.separated(cfg):
        return {rid: ledger["active"][rid] for rid in ids}
    return applicable(ledger, ids)


def record_implementation(ledger, candidate, evidence, ids, gate):
    """Record engineering results without claiming independent user acceptance."""
    records = ledger.setdefault("implemented", {})
    for rid in ids:
        entry = ledger["active"][rid]
        records[rid] = {"definition": gov.digest(entry), "candidate": candidate,
                        "evidence_sha256": evidence, "gate_sha256": gate}
        if ledger["lifecycle"][rid] == "planned":
            ledger["lifecycle"][rid] = "open"


def record_promotion(cfg, root, ledger, candidate, evidence, ids, gate, *, persist=True):
    import qa_oversight
    if qa_oversight.separated(cfg):
        record_implementation(ledger, candidate, evidence, ids, gate)
        if persist:
            gov.atomic(root / "requirements.json", ledger)
    else:
        record_verification(root, ledger, candidate, evidence, True, ids, gate, persist=persist)


def record_verification(root, ledger, candidate, evidence, passed, ids, gate=None, *, persist=True):
    for rid, entry in applicable(ledger, ids).items():
        if passed:
            ledger["lifecycle"][rid] = "delivered"
            ledger["verification"][rid] = {"status": "verified", "definition": gov.digest(entry),
                                            "candidate": candidate, "evidence_sha256": evidence, "gate_sha256": gate}
        elif ledger["lifecycle"][rid] == "open":
            ledger["lifecycle"][rid] = "planned"
    if persist:
        gov.atomic(root / "requirements.json", ledger)


CHECK_GROUPS = ("validation_commands", "test_commands", "protected_commands")


def behavioral_failure(row):
    return bool(row.get("exit_code") and not row.get("worker_error") and not row.get("collection_error"))


def check_artifacts(row):
    """Result artifacts recorded by the trusted command runner."""
    yield from ((row[k], row[k + "_sha256"]) for k in ("worker_record", "worker_log", "stdout", "stderr") if k in row)
    yield from ((call["log"], call["log_sha256"]) for call in row.get("candidate_calls", []) if call.get("log_sha256"))


def check_summaries(a, cycle):
    for group in CHECK_GROUPS:
        path = cycle / "evidence" / (group + ".json")
        if path.is_file():
            yield group, path, a.load_json(path)


def failed_check(a, group, row):
    """An opaque command failure or a named failing protected assertion."""
    if not behavioral_failure(row):
        return None
    tests = (a.load_json(Path(row["worker_record"])).get("failed_test_identities") or []
             if group == "protected_commands" and row.get("worker_record") else [])
    command = row.get("project_command") or row.get("argv")
    if not command or (group == "protected_commands" and not tests):
        return None
    return {"group": group, "command": command, "tests": sorted(tests)}


def cited_failures(a, checks, citations):
    """Resolve reviewer citations against actual failed check results."""
    citations = set(citations)
    for group in CHECK_GROUPS:
        summary = checks.get(group)
        if not summary:
            continue
        for row in summary["results"]:
            if not behavioral_failure(row):
                continue
            paths = {str(summary["path"]), *(path for path, _ in check_artifacts(row))}
            if citations & paths:
                check = failed_check(a, group, row)
                if check:
                    yield check, row


def within_scope(a, scope, parent):
    from project_scope import canonical_scope, within
    return within(canonical_scope(scope), canonical_scope(parent))


def verified_discovery(a, task, finding, cycle_dir, base, target, *, fixture=False, cfg=None):
    """Check assignment scope and bind citations to recorded check evidence."""
    scope = finding.get("scope", [])
    if not scope or not finding.get("evidence") or not finding.get("criteria"):
        raise ValueError("Repair proposal lacks reproduction, scope or criteria")
    if not within_scope(a, scope, task["scope"]):
        raise ValueError("Repair proposal exceeds parent scope")
    if (a.load_json(cycle_dir / "base.json") != a.identity(base) or
            a.load_json(cycle_dir / "target.json") != a.identity(target)):
        raise ValueError("Repair evidence identities differ")
    receipt = cycle_dir / "evidence/candidate-failure-reproduction.json"
    if cfg and finding["evidence"] == [str(receipt)]:
        import failure_reproduction
        failure_reproduction.verify_receipt(a, receipt, cycle_dir, a.identity(target), target["files"],
            {r["id"]: r for r in json.loads(Path(cfg["requirements_file"]).read_text(encoding="utf-8-sig"))["requirements"]},
            task, finding, cfg)
        return {str(receipt): a.sha_file(receipt)}, []
    allowed = {}
    checks = {}
    for group, path, summary in check_summaries(a, cycle_dir):
        if (summary["source_id"] != target["source_id"] or summary["tree_id"] != target["tree_id"]
                or summary["task_id"] != task["id"]):
            raise ValueError("Repair evidence belongs to a different candidate")
        checks[group] = dict(summary, path=str(path))
        allowed[str(path)] = a.sha_file(path)
        for row in summary["results"]:
            for value, digest in check_artifacts(row):
                item = Path(value)
                if item.parent != path.parent or a.sha_file(item) != digest:
                    raise ValueError("Repair evidence changed")
                allowed[value] = digest
    if not set(finding["evidence"]) <= allowed.keys():
        raise ValueError("Repair evidence is not a supervisor-verified result")
    failed = [check for check, _ in cited_failures(a, checks, finding["evidence"])]
    if not fixture and not failed:
        raise ValueError("Repair lacks a reproducible failed check")
    return {path: allowed[path] for path in finding["evidence"]}, failed


def approved_repair_binding(cfg, task, finding):
    """Automatic repairs inherit approved criteria; findings are diagnostic evidence."""
    if not cfg.get("approved_plan"):
        return None
    definitions = {r["id"]: r for r in json.loads(Path(cfg["requirements_file"]).read_text(encoding="utf-8-sig"))["requirements"]}
    mapped = finding.get("requirement_ids", [])
    if not mapped or len(set(mapped)) != len(mapped) or not set(mapped) <= definitions.keys():
        raise ValueError("Repair requires independently mapped approved requirements")
    ids = list(dict.fromkeys([*requirement_ids(task), *mapped]))
    checks = cfg["protected_suite"]["checks"]
    covered = {rid for check in checks for rid in check.get("requirement_ids", [])
               if check.get("expected_tests")}
    if not set(ids) <= covered and not (cfg.get("approved_plan") and
            any("deferred" in check for check in json.loads(
                Path(cfg["approved_plan"]["path"]).read_text(encoding="utf-8-sig"))["checks"].values())):
        raise ValueError("Repair requires an independently approved protected assertion")
    return {"requirement_ids": ids, "criteria": [definitions[rid]["text"] for rid in ids]}


def admit_repair(a, root, state, task, finding, cycle_dir, base, target, *, fixture=False, cfg=None):
    evidence, failed = verified_discovery(a, task, finding, cycle_dir, base, target, fixture=fixture, cfg=cfg)
    scope = finding["scope"]
    key = gov.digest([task["id"], base["source_id"], target["tree_id"], finding])[:16]
    tid = "FIX-" + key
    inventory = cycle_dir / "evidence" / "lineage-inventory.json"
    gov.atomic(inventory, {"base": base["files"], "candidate": target["files"]})
    lineage = {"parent_task": task["id"], "parent_cycle": cycle_dir.name,
               "inventory_sha256": a.sha_file(inventory),
               "base": a.identity(base), "candidate": a.identity(target),
               "parent_signature": a.task_signature(task), "parent_scope": task["scope"],
               "evidence_sha256": evidence}
    lineage["failed_check"] = failed
    receipt = cycle_dir / "evidence/candidate-failure-reproduction.json"
    if finding["evidence"] == [str(receipt)]:
        lineage["failed_probe"] = {"path": str(receipt), "sha256": a.sha_file(receipt)}
    if finding.get("cause") == "structural" and (failed or "failed_probe" in lineage):
        lineage["cause"] = "structural"
    parent_ids = task.get("requirement_ids") or [task["id"] + ":C" + str(i + 1) for i in range(len(task["criteria"]))]
    binding = approved_repair_binding(cfg or {}, task, finding)
    extra = [] if binding else [criterion for criterion in finding["criteria"] if criterion not in task["criteria"]]
    repair_ids = [*parent_ids, *[tid + ":C" + str(i + 1) for i in range(len(extra))]]
    repair = {"id": tid, "queue": "break-fix", "summary": finding["summary"],
              "scope": scope, "criteria": list(dict.fromkeys([*task["criteria"], *finding["criteria"]])),
              "evidence": finding["evidence"], "priority": task.get("priority", 0),
              "requirement_ids": repair_ids, "lineage": lineage}
    if binding:
        repair.update(binding)
        repair["repair_observations"] = finding["criteria"]
    pending = state.setdefault("routed_tasks", {})
    if tid not in pending:
        pending[tid] = repair
        gov.append(root, {"id": gov.digest(["admission", tid]), "event": "repair_admitted",
                          "task_id": tid, "lineage": lineage, "finding": finding})
    gov.atomic(root / "state.json", state)
    return tid


def canonical_check_identity(a, cycle, finding):
    checks = {group: dict(summary, path=str(path)) for group, path, summary in check_summaries(a, cycle)}
    matches = [check for check, _ in cited_failures(a, checks, finding["evidence"])]
    if not matches:
        raise ValueError("Canonical evidence does not identify a failed check")
    return matches


def admit_canonical(a, root, state, task, finding, base, cycle_dir=None, *, cfg=None):
    if cycle_dir is None:
        raise ValueError("Canonical repair requires a recorded baseline reproduction")
    evidence, check_identity = verified_discovery(a, task, finding, cycle_dir, base, base)
    scope = finding["scope"]
    binding = approved_repair_binding(cfg or {}, task, finding)
    gate = gate_identity(cfg) if cfg else None
    tid = "FIX-" + gov.digest(["canonical", a.identity(base), gate, task["id"], a.task_signature(task),
                               sorted(scope), sorted(finding["criteria"]), check_identity,
                               sorted(finding.get("requirement_ids", []))])[:16]
    pending = state.setdefault("routed_tasks", {})
    if tid not in pending:
        pending[tid] = {"id": tid, "queue": "break-fix", "summary": finding["summary"],
                        "scope": scope, "criteria": finding["criteria"], "evidence": finding["evidence"],
                        "priority": task.get("priority", 0), "origin": {"canonical": a.identity(base), "parent_task": task["id"],
                            "parent_signature": a.task_signature(task), "gate": gate, "failed_check": check_identity,
                            "evidence_sha256": evidence}}
        reproduction = cycle_dir / "reproduction.json"
        pending[tid]["origin"]["parent_cycle"] = (a.load_json(reproduction).get("parent_cycle", cycle_dir.name)
                                                  if reproduction.is_file() else cycle_dir.name)
        if finding.get("cause") == "structural" and check_identity:
            pending[tid]["origin"]["cause"] = "structural"
        if binding:
            pending[tid].update(binding, repair_observations=finding["criteria"])
        gov.append(root, {"id": gov.digest(["admission", tid]), "event": "repair_admitted",
                          "task_id": tid, "baseline": a.identity(base), "finding": finding})
        gov.atomic(root / "state.json", state)
    return tid


def same_failed_check(expected, observed):
    return (expected["group"] == observed["group"] and expected["command"] == observed["command"]
            and (not expected["tests"] or bool(set(expected["tests"]) & set(observed["tests"]))))


def repair_check_passed(a, expected, checks, cfg=None, root=None):
    for row in checks.get(expected["group"], {}).get("results", []):
        command = row.get("project_command") or row.get("argv")
        if row.get("exit_code") or row.get("worker_error") or row.get("collection_error"):
            continue
        if command != expected["command"]:
            import protected_rebind
            if not cfg or not root or not protected_rebind.equivalent(a, cfg, root, expected, command):
                continue
        if not expected["tests"]:
            return True
        if row.get("worker_record"):
            record = a.load_json(Path(row["worker_record"]))
            if set(expected["tests"]) <= set(record.get("executed_test_identities") or []):
                return True
    return False


def reproduce_checks(a, cfg, state, root, base, task, checks, required, stop, provenance):
    """Run named failed behaviors once on a clean copy of the current baseline."""
    gate = gate_identity(cfg)
    frozen = {Path(cfg[key]): a.sha_file(Path(cfg[key])) for key in ("tasks_file", "requirements_file") if cfg.get(key)}
    groups = {}
    for group in CHECK_GROUPS:
        wanted = [check for check in checks if check["group"] == group]
        if not wanted:
            continue
        commands, rules = cfg.get(group, []), None
        if group == "protected_commands":
            import project_runner
            pairs = project_runner.protected_commands(cfg, required)
            commands, rules = [p[0] for p in pairs], [p[1] for p in pairs]
        indices, selections = set(), {}
        for check in wanted:
            matching = {i for i, command in enumerate(commands) if command == check["command"]}
            if rules is not None:
                requested = set(check["tests"])
                selected_tests = set()
                for i in matching:
                    tests = requested & set(rules[i]["expected_tests"] or [])
                    if tests:
                        selections.setdefault(i, set()).update(tests)
                        selected_tests.update(tests)
                matching &= selections.keys()
                if not requested or selected_tests != requested:
                    matching.clear()
            if not matching:
                raise ValueError("Failed check changed; independent plan review is required")
            indices.update(matching)
        groups[group] = (commands, rules, indices, {i: sorted(tests) for i, tests in selections.items()})

    state["cycle"] += 1
    cycle = root / "runs" / f"cycle-{state['cycle']:06d}-{uuid.uuid4().hex[:8]}"
    a.create_cycle(cycle)
    a.write_json(root / "state.json", state)
    a.write_json(cycle / "base.json", a.identity(base))
    a.write_json(cycle / "target.json", a.identity(base))
    a.write_json(cycle / "reproduction.json", dict(provenance, baseline=a.identity(base), task_id=task["id"]))
    stage = cycle / "stage"
    a.make_stage(cfg, base, stage, cycle, stop)
    stage_cfg = a.stage_config(cfg, stage, base)
    failures = []
    # The protected plan must be created with its test selections before any
    # other isolated command freezes the plan.
    for group in sorted(groups, key=lambda group: group != "protected_commands"):
        commands, rules, indices, selections = groups[group]
        rows, _ = a.run_checks(cfg, state, root, cycle, stage_cfg, base, base, task, stop,
            group, isolated=cfg["mode"] == "project", commands=commands, count_rules=rules,
            protected_ids=required, only_indices=indices, continue_on_failure=True,
            protected_test_selections=selections or None)
        if len(rows) != len(indices) or any(r.get("worker_error") or r.get("collection_error") for r in rows):
            raise ValueError("Reproduction worker failed or did not execute the selected checks")
        for row in rows:
            check = failed_check(a, group, row)
            if check:
                failures.append((check, row.get("worker_record") or row.get("stdout") or
                                 str(cycle / "evidence" / (group + ".json"))))
            elif row.get("exit_code"):
                raise ValueError("Reproduction did not identify the failed assertion")
    if a.identity(a.snapshot(cfg)) != a.identity(base):
        raise a.Rejected("Canonical source changed during reproduction", block=True)
    if (gate_identity(a.config_from(cfg["_config_path"])) != gate or
            any(a.sha_file(path) != digest for path, digest in frozen.items())):
        raise a.Rejected("Canonical reproduction configuration changed", block=True)
    return cycle, failures


def reproduce_canonical(a, cfg, state, root, cycle_dir, base, target, task, findings, checks, required, should_stop):
    """Compare independently cited failures to the accepted baseline."""
    candidates = [(finding, [check for check, _ in cited_failures(a, checks, finding["evidence"])
                             if cfg["mode"] != "project" or check["group"] == "protected_commands"])
                  for finding in findings]
    candidates = [(finding, failed) for finding, failed in candidates if failed]
    if not candidates:
        return
    if a.identity(target) == a.identity(base):
        for finding, _ in candidates:
            try:
                admit_canonical(a, root, state, task, finding, base, cycle_dir, cfg=cfg)
            except ValueError:
                pass
        return

    try:
        reproduction, failures = reproduce_checks(a, cfg, state, root, base, task,
            [check for _, failed in candidates for check in failed], required, should_stop,
            {"parent_cycle": cycle_dir.name, "candidate": a.identity(target)})
    except ValueError as exc:
        raise a.Rejected(str(exc), kind="infrastructure") from exc
    for finding, expected in candidates:
        evidence = [path for observed, path in failures
                    if any(same_failed_check(check, observed) for check in expected)]
        if evidence:
            try:
                admit_canonical(a, root, state, task, dict(finding, evidence=evidence), base, reproduction, cfg=cfg)
            except ValueError:
                pass


def restore_lineage(a, cfg, root, stage, base, task):
    lineage = task.get("lineage")
    if not lineage:
        return
    stale = lineage["base"] != a.identity(base)
    if stale and not lineage.get("inventory_sha256"):
        raise a.Rejected("Linked candidate baseline is stale; supervisor must re-admit", block=True)
    cycle = root / "runs" / lineage["parent_cycle"]
    if cycle.parent != root / "runs" or not cycle.is_dir():
        raise ValueError("Invalid parent cycle")
    for value, digest in lineage.get("evidence_sha256", {}).items():
        path = Path(value)
        if path.parent != cycle / "evidence" or not path.is_file() or a.sha_file(path) != digest:
            raise a.Rejected("Linked repair evidence is stale", block=True)
    original = base
    if lineage.get("inventory_sha256"):
        inventory = cycle / "evidence" / "lineage-inventory.json"
        if a.sha_file(inventory) != lineage["inventory_sha256"]:
            raise a.Rejected("Linked candidate inventory changed", block=True)
        recorded = a.load_json(inventory)
        original = dict(lineage["base"], files=recorded["base"])
    parent_stage = cycle / "stage"
    parent = a.snapshot(a.stage_config(cfg, parent_stage, original))
    if a.identity(parent) != lineage["candidate"] or (
            lineage.get("inventory_sha256") and parent["files"] != recorded["candidate"]):
        raise a.Rejected("Linked candidate identity changed", block=True)
    restored = reapply_inventory(a, cfg, stage, base, original, parent, parent_stage, lineage["parent_scope"])
    if not stale and a.identity(restored) != lineage["candidate"]:
        raise a.Rejected("Restored candidate identity differs", block=True)
    if stale:
        gov.atomic(stage.parent / "reapplied-lineage.json", {
            "original_baseline": lineage["base"], "original_candidate": lineage["candidate"],
            "new_baseline": a.identity(base), "reapplied_candidate": a.identity(restored)})

def reapply_inventory(a, cfg, stage, base, original, parent, parent_stage, scope):
    """Recreate scoped content changes against the latest canonical inventory."""
    changed = a.snapshot_changes(original, parent)
    for name in changed:
        if not a.scoped(name, scope):
            raise a.Rejected("Linked candidate exceeds parent scope", block=True)
        if base["files"].get(name) not in (original["files"].get(name), parent["files"].get(name)):
            raise a.Rejected("Linked candidate conflicts with newer baseline: " + name, block=True, kind="scheduling")
        if base.get("executable_modes", {}).get(name, 0) not in (original.get("executable_modes", {}).get(name, 0),
                                                                parent.get("executable_modes", {}).get(name, 0)):
            raise a.Rejected("Linked candidate executable mode conflicts with newer baseline: " + name, block=True, kind="scheduling")
    expected = dict(base["files"])
    modes = dict(base.get("executable_modes", {}))
    for name in changed:
        dst = a.safe_path(stage, name)
        if parent["files"].get(name) is None:
            dst.unlink(missing_ok=True)
            if cfg["mode"] == "project":
                expected.pop(name, None)
            else:
                expected[name] = None
        else:
            src = a.safe_path(parent_stage, name)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            expected[name] = parent["files"][name]
        if mode := parent.get("executable_modes", {}).get(name, 0):
            modes[name] = mode
        else:
            modes.pop(name, None)
    restored = a.snapshot(a.stage_config(cfg, stage, base))
    if restored["files"] != expected or restored.get("executable_modes", {}) != modes:
        raise a.Rejected("Restored candidate inventory differs", block=True)
    return restored


def qa_budget(required_count, *, investigation=False, engineering=True, proposal=False, review=True, guest=False, deferred=False):
    """Reserve bounded review, selection and retry calls within the hard task budget."""
    batches = (required_count + 49) // 50 if review else 0
    calls = ((3 if deferred else 1) * batches + (6 if investigation else 0) + int(engineering or proposal)
             + (2 if guest else 0) + 1 + int(deferred and review))
    # Each 50-criterion review batch can require up to seventeen 3-ID
    # selection groups. Reserve one call per group, then as many retries as fit.
    full, remainder = divmod(required_count, 50)
    groups = (full * 17 + (remainder + 2) // 3) if deferred and review else 0
    if calls > gov.LIMITS["model_calls"]:
        raise ValueError(f"Acceptance requires {calls} model calls; split the assignment before dispatch")
    available = gov.LIMITS["model_calls"] - calls
    # One refinement round selects narrow probes and rereviews each batch.
    refinement = min(groups + batches, max(0, available - groups)) if deferred and review else 0
    retries = min(groups, max(0, available - groups - refinement))
    selection_limit = min(available - refinement, groups + retries)
    return {"qa_batches": batches, "reserved_calls": calls + selection_limit + refinement,
            "selection_retries": retries, "selection_call_limit": selection_limit,
            "refinement_call_limit": refinement}


def restore_candidate(a, cfg, root, state, base, task, stage):
    """Preserve a successful restoration and seed only when neither reuse applies."""
    import staged_candidate
    gate = gate_identity(cfg)
    result = staged_candidate.restore(a, cfg, root, state, base, task, stage, gate)
    if result is None:
        result = restore_guest_retry(a, cfg, root, state, base, task, stage)
    if result is None:
        staged_candidate.restore(a, cfg, root, state, base, task, stage, gate, seed=True)
    return result


def restore_guest_retry(a, cfg, root, state, base, task, stage):
    """Reuse an intact engineering candidate when only guest infrastructure failed."""
    for rejection in reversed(state.get("rejections", [])):
        if rejection.get("task_id") != task["id"] or rejection.get("baseline") != base["tree_id"]:
            continue
        reason = rejection.get("reason", "")
        if (reason not in ("Required guest observations did not pass", "Required native verification did not pass")
                and not reason.startswith("Live guest readiness probe failed:")
                and not reason.startswith(GUEST_REGISTRATION_BLOCK)
                and not (reason.startswith("Acceptance prerequisites remain:") and
                         (root / "runs" / rejection["cycle_id"] / "evidence/native-verification.json").is_file())):
            return None
        cycle = root / "runs" / rejection["cycle_id"]
        contract = a.load_json(cycle / "task-contract.json")
        if contract.get("task_revision") != a.task_signature(task) or contract.get("baseline") != a.identity(base):
            return None
        parent_stage = cycle / "stage"
        candidate = a.snapshot(a.stage_config(cfg, parent_stage, base))
        if a.identity(candidate) != a.load_json(cycle / "target.json"):
            raise a.Rejected("Retained guest candidate changed", kind="infrastructure")
        origin = cycle
        seen = set()
        while (origin / "guest-retry.json").is_file() or (origin / "staged-reuse.json").is_file():
            if origin in seen:
                raise a.Rejected("Cyclic guest retry", kind="infrastructure")
            seen.add(origin)
            link = origin / "guest-retry.json"
            if not link.is_file():
                link = origin / "staged-reuse.json"
            origin = root / "runs" / a.load_json(link)["previous_cycle"]
            if origin.parent != root / "runs":
                raise a.Rejected("Invalid guest retry origin", kind="infrastructure")
        result_path = origin / (task.get("queue", "integration") + ".result.json")
        if task.get("verification_only") and not result_path.is_file():
            return None
        result = a.load_json(result_path)
        if result.get("binding", {}).get("attempt_id") != origin.name or not result.get("tests"):
            raise a.Rejected("Retained engineering result changed", kind="infrastructure")
        # The retained target includes the already-admitted parent changes.
        # Its exact identity and contract were checked above.
        scope = task["lineage"]["parent_scope"] if task.get("lineage") else task["scope"]
        reapply_inventory(a, cfg, stage, base, base, candidate, parent_stage, scope)
        gov.atomic(stage.parent / "guest-retry.json", {"candidate": a.identity(candidate),
                   "previous_cycle": cycle.name, "result_sha256": a.sha_file(result_path)})
        return dict(result, discoveries=[])
    return None


@contextmanager
def verified_guest_environment(a, *args):
    from native_qa.integration import guest_environments, GuestReadinessError
    entered = False
    try:
        with guest_environments(*args) as environment:
            entered = True
            yield environment
    except GuestReadinessError as exc:
        raise a.Rejected(str(exc), kind="infrastructure", block=exc.prerequisite) from exc
    except (OSError, RuntimeError, ValueError) as exc:
        if entered:
            raise
        reason = str(exc)
        persistent = any(term in reason for term in ("isolation is not configured", "toolchain differs",
            "build contract differs", "VM template checksum differs", "password_file"))
        raise a.Rejected("Live guest readiness probe failed: candidate build/deployment unavailable: " + reason,
                         kind="infrastructure", block=persistent) from exc


def reuse_verified_guest(a, cfg, root, cycle_dir, candidate, required, state):
    """Reuse a completed guest session only for the exact retained candidate."""
    from native_qa.integration import verify_guest_acceptance
    retry = cycle_dir / "guest-retry.json"
    prior = None
    if retry.is_file():
        prior = root / "runs" / a.load_json(retry)["previous_cycle"]
    else:
        for decision in reversed(state.get("decisions", [])):
            receipt = decision.get("validation", {}).get("native_verification", {})
            if (decision.get("outcome") == "accepted" and decision.get("checkpoint") == candidate
                    and receipt.get("path")):
                path = Path(receipt["path"])
                expected = root / "runs" / decision["cycle_id"] / "evidence/native-verification.json"
                if path != expected or not path.is_file() or a.sha_file(path) != receipt.get("sha256"):
                    continue
                prior = expected.parent.parent
                break
    if prior is None:
        return None
    path = prior / "evidence/native-verification.json"
    if prior.parent != root / "runs" or not path.is_file():
        return None
    data = a.load_json(path)
    rows = data.get("guest_acceptance", [])
    try:
        if data.get("candidate") != candidate or not verify_guest_acceptance(cfg, root, candidate, rows, required):
            return None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    for name, record in data.get("guest_session_records", {}).items():
        source = Path(record["path"]).resolve()
        if source != prior / "evidence" / name or a.sha_file(source) != record["sha256"]:
            raise a.Rejected("Retained guest session evidence changed", kind="infrastructure")
        shutil.copyfile(source, cycle_dir / "evidence" / name)
    a.write_json(cycle_dir / "evidence/guest-session-reuse.json",
                 {"candidate": candidate, "source": str(path), "sha256": a.sha_file(path)})
    return rows


def resolved_guest_prerequisite(cfg, root, state, task, baseline):
    """Check whether a retained live receipt resolves an obsolete plan blocker."""
    from native_qa.integration import verify_guest_acceptance
    from qa_coverage import provider_block
    from agency import task_signature
    binding = cfg.get("approved_plan") or {}
    if not binding or not cfg.get("native_qa"):
        return False
    plan = json.loads(Path(binding["path"]).read_text(encoding="utf-8-sig"))
    blocked = {rid for rid in requirement_ids(task)
               if "blocked" in plan.get("checks", {}).get(rid, {})}
    if not blocked or not all(provider_block(plan, rid) for rid in blocked):
        return False
    for rejection in reversed(state.get("rejections", [])):
        if (rejection.get("task_id") != task["id"] or rejection.get("baseline") != baseline
                or not rejection.get("reason", "").startswith("Acceptance prerequisites remain:")):
            continue
        cycle = root / "runs" / rejection["cycle_id"]
        path = cycle / "evidence/native-verification.json"
        if not path.is_file():
            return False
        contract = json.loads((cycle / "task-contract.json").read_text(encoding="utf-8"))
        if contract.get("task_revision") != task_signature(task):
            return False
        data = json.loads(path.read_text(encoding="utf-8"))
        candidate = json.loads((cycle / "target.json").read_text(encoding="utf-8"))
        rows = data.get("guest_acceptance", [])
        allowed = {row["request"]["requirement_id"]: {} for row in rows}
        try:
            return bool(blocked and blocked <= set(allowed) and data.get("candidate") == candidate
                        and verify_guest_acceptance(cfg, root, candidate, rows, allowed))
        except (OSError, ValueError, KeyError, TypeError):
            return False
    return False


def guest_prerequisite_reason(cfg, native, platform):
    from native_qa.integration import check_capability, desktop_recipe_ready, guest_role_reason
    if not native or platform not in native["builds"]:
        return "Approved " + platform + " project build and QA binding are missing"
    try:
        if cfg.get("state_dir"):
            desktop_recipe_ready(native, platform)
            return guest_role_reason(cfg, native, platform)
        check_capability(native, {"platform": platform})
    except (ValueError, OSError, KeyError, TypeError) as exc:
        return str(exc)
    return None


def available_guest_prerequisite(cfg, task, reason=""):
    """Availability schedules a live attempt; only a bound passing receipt proves acceptance."""
    from native_qa.integration import policy
    from qa_coverage import provider_block
    binding = cfg.get("approved_plan") or {}
    native = policy(cfg)
    if native and reason.startswith(GUEST_REGISTRATION_BLOCK):
        platforms = set(reason.removeprefix(GUEST_REGISTRATION_BLOCK).split(", "))
        return all(not guest_prerequisite_reason(cfg, native, platform) for platform in platforms)
    if not binding or not native:
        return False
    plan = json.loads(Path(binding["path"]).read_text(encoding="utf-8-sig"))
    blocked = {rid for rid in task.get("requirement_ids", []) if "blocked" in plan.get("checks", {}).get(rid, {})}
    if not blocked or not all(provider_block(plan, rid) for rid in blocked):
        return False
    platforms = {plan["guest_acceptance"][rid] for rid in blocked}
    return (all(native.get("guest_acceptance", {}).get(rid) == plan["guest_acceptance"][rid] for rid in blocked)
            and all(not guest_prerequisite_reason(cfg, native, platform) for platform in platforms))


def pending_prerequisites(cfg, task, applicable_ids=None):
    """Identify known acceptance blocks before dispatching any model phase."""
    import qa_oversight
    if qa_oversight.separated(cfg):
        # Explicit task prerequisites are handled by prerequisites.disposition.
        # Functional provider readiness belongs to the independent test service.
        return {}
    binding = cfg.get("approved_plan") or {}
    from native_qa.integration import policy, check_capability
    from qa_coverage import provider_block
    native = policy(cfg)
    if not binding and not native:
        return {}
    plan = (json.loads(Path(binding["path"]).read_text(encoding="utf-8-sig")) if binding else
            {"checks": {}, "guest_acceptance": native.get("guest_acceptance", {})})
    ids = requirement_ids(task) if applicable_ids is None else list(applicable_ids)
    blocked = {}
    reasons = {}
    for rid in ids:
        check = plan["checks"].get(rid, {})
        if "blocked" in check and not provider_block(plan, rid):
            blocked[rid] = check["blocked"]
            continue
        platform = plan.get("guest_acceptance", {}).get(rid)
        if not platform:
            continue
        if not native or native.get("guest_acceptance", {}).get(rid) != platform:
            blocked[rid] = check.get("blocked") or "Approved " + platform + " project build and QA binding are missing"
            continue
        if platform not in reasons:
            reasons[platform] = guest_prerequisite_reason(cfg, native, platform)
        if reasons[platform]:
            blocked[rid] = (check["blocked"] + "; " if "blocked" in check else "") + reasons[platform]
    for check in (native or {}).get("checks", []):
        applicable = set(check["requirements"]) & set(ids)
        if not applicable:
            continue
        platform = check["platform"]
        if check.get("guest_job"):
            if platform not in reasons:
                reasons[platform] = guest_prerequisite_reason(cfg, native, platform)
            reason = reasons[platform]
        else:
            try:
                check_capability(native, check)
            except (ValueError, OSError, KeyError, TypeError) as exc:
                reason = str(exc)
            else:
                reason = None
        if reason:
            for rid in applicable:
                blocked.setdefault(rid, reason)
    return blocked


def resource_prerequisites(cfg, ids):
    """Return acceptance IDs whose missing provider can become ready in place."""
    from qa_coverage import provider_block
    binding = cfg.get("approved_plan") or {}
    native = cfg.get("native_qa") or {}
    plan = json.loads(Path(binding["path"]).read_text(encoding="utf-8-sig")) if binding else {}
    waiting = {rid for rid in ids if rid in plan.get("guest_acceptance", {})
               and ("blocked" not in plan.get("checks", {}).get(rid, {}) or provider_block(plan, rid))}
    waiting.update(rid for check in native.get("checks", []) for rid in check["requirements"] if rid in ids)
    waiting.update(rid for rid in ids if rid in native.get("guest_acceptance", {})
                   and "blocked" not in plan.get("checks", {}).get(rid, {}))
    return waiting


def require_guest_registration(a, root, cycle_dir, native, guest_required, target, stage, stop):
    from native_qa.integration import capabilities
    from native_qa.build import Builds

    missing = sorted(set(guest_required.values()) - capabilities(native).keys())
    if not missing:
        return
    candidate = a.identity(target)
    builds = {}
    for platform in missing:
        recipe = native["builds"][platform]
        if recipe.get("guest_build"):
            # The approved build VM is isolated from the desktop QA registration.
            config = Builds(root).resolve(candidate, recipe, stage, target["files"], stop)
            receipt = Path(config["artifact"]["path"]).with_name("receipt.json")
            builds[platform] = {"path": str(receipt), "sha256": a.sha_file(receipt)}
    a.write_json(cycle_dir / "evidence/guest-provider-block.json", {
        "candidate": candidate, "platforms": missing, "requirements": guest_required, "builds": builds})
    raise a.Rejected(GUEST_REGISTRATION_BLOCK + ", ".join(missing), block=True, kind="infrastructure")


def measured_failure_feedback(a, root, state, task, base):
    """Read sealed failed observations for a fresh, scoped engineering retry."""
    rejection = next((r for r in reversed(state.get("rejections", []))
                      if r.get("task_id") == task["id"] and r.get("baseline") == base["tree_id"]), {})
    if rejection.get("reason") != "Independent local observation measured an application mismatch":
        return None
    cycle = (Path(root) / "runs" / rejection["cycle_id"]).resolve()
    if cycle.parent != (Path(root) / "runs").resolve():
        raise a.Rejected("Invalid observation feedback location", kind="infrastructure")
    evidence = cycle / "evidence"
    summary, checkpoint = evidence / "local-verification.json", cycle / "staged-candidate.json"
    if (not rejection.get("local_verification_sha256") or not rejection.get("staged_candidate_sha256")
            or a.sha_file(summary) != rejection["local_verification_sha256"]
            or a.sha_file(checkpoint) != rejection["staged_candidate_sha256"]):
        raise a.Rejected("Observation feedback checkpoint changed", kind="infrastructure")
    saved, document = a.load_json(checkpoint), a.load_json(summary)
    if saved["task_signature"] != a.task_signature(task) or document["candidate"] != a.identity(saved["target"]):
        return None
    failures = []
    for row in document["rows"]:
        if row.get("passed"):
            continue
        log = Path(row["log"]).resolve()
        if log.parent != evidence or not log.is_file() or a.sha_file(log) != row["log_sha256"]:
            raise a.Rejected("Observation feedback log changed", kind="infrastructure")
        failures.append({"requirement_id": row["requirement_id"], "status": row["status"],
                         "request": row["request"], "log": str(log),
                         "log_sha256": row["log_sha256"],
                         "excerpt": log.read_text(encoding="utf-8", errors="replace")[:4000]})
    return {"cycle": cycle.name, "candidate": document["candidate"], "failures": failures} if failures else None


def run(a, cfg, state, root, cycle_dir, base, packet, should_stop):
    import qa_oversight
    task = packet["ready_tasks"][0]
    if task.get("_agency_redesign_investigation"):
        return run_exhausted_investigation(a, cfg, state, root, cycle_dir, base, task, packet, should_stop)
    verify_existing = bool(task.get("verification_only") or task.get("_agency_verify_existing"))
    state["active"]["task_id"] = task["id"]
    a.write_json(root / "state.json", state)
    review_budget = qa_oversight.reserve_review(cfg, task)
    binding = cfg.get("approved_plan") or {}
    deferred = bool(binding and a.load_json(Path(binding["path"])).get("adoption", {}).get("version") == 3)
    preview, preview_ids = requirements(cfg, root, task, current=a.identity(base), persist=False)
    failures = a.failure_count(state, task)
    import behavior_redesign as redesign
    investigate = not verify_existing and redesign.needs_investigation(a, root, state, task, failures)
    claim = state.get("engineering_claims", {}).get(task["id"])
    started = (claim or {}).get("active", {}).get("started_epoch", state["active"].get("started_epoch", time.time()))
    preview_required = engineering_requirements(cfg, preview, preview_ids)
    guest = not qa_oversight.separated(cfg) and bool(set(preview_required) & set((cfg.get("native_qa") or {}).get("guest_acceptance", {})))
    reserved = qa_budget(len(preview_required),
                         investigation=investigate,
                         engineering=not verify_existing, review=review_budget, guest=guest, deferred=deferred)["reserved_calls"]
    if gov.LIMITS["task_seconds"] - (time.time() - started) < reserved * a.phase_reserve(cfg, state["active"]):
        if claim:
            import concurrent_engineers
            concurrent_engineers.clear_claim(a, root, state, task["id"], "Proposal acceptance budget exhausted")
        raise a.Rejected("Insufficient time for reserved acceptance phases", kind="scheduling")
    queue = task.get("queue", "integration")
    stage = cycle_dir / "stage"
    import concurrent_engineers
    if claim and getattr(should_stop, "for_assignment", lambda *_: False)(
            task["id"], claim["active"]["cycle_id"]):
        concurrent_engineers.clear_claim(a, root, state, task["id"], "Issue changed during proposal")
        raise a.Rejected("Issue changed during proposal", kind="cancelled")
    import staged_candidate
    feedback = measured_failure_feedback(a, root, state, task, base) if not verify_existing else None
    result = None if verify_existing else concurrent_engineers.consume(a, cfg, state, root, base, task, stage, should_stop)
    if result is None:
        a.make_stage(cfg, base, stage, cycle_dir, should_stop)
        if not verify_existing:
            # Restore the admitted parent before applying any retained repair.
            restore_lineage(a, cfg, root, stage, base, task)
            delivered = any(r.get("task_id") == task["id"] and r.get("reason") == "Delivered architecture review incomplete"
                            for r in state.get("rejections", []))
            permission = staged_candidate.reviewed_failure_feedback(a, root, state, task)
            if feedback or task.get("_agency_evidence_repair") or delivered or permission:
                staged_candidate.restore(a, cfg, root, state, base, task, stage, gate_identity(cfg), seed=True)
            else:
                result = restore_candidate(a, cfg, root, state, base, task, stage)
    stage_cfg = a.stage_config(cfg, stage, base)
    origin = task.get("origin")
    replay = (origin or {}).get("diagnostic_replay")
    if origin and origin.get("gate") and origin["gate"] != gate_identity(cfg):
        raise a.Rejected("Canonical discovery gate changed; reproduce again", kind="scheduling")
    if origin and origin.get("canonical") and not task.get("_agency_revalidate"):
        if origin["canonical"] != a.identity(base):
            raise a.Rejected("Canonical discovery baseline changed; reproduce again", block=True)
        if not origin.get("failed_check"):
            for value, digest in origin.get("evidence_sha256", {}).items():
                path = Path(value)
                if not path.is_file() or a.sha_file(path) != digest:
                    raise a.Rejected("Canonical reproduction evidence changed", block=True)
    if replay:
        import change_qa
        try:
            change_qa.verify_replay(a, cfg, root, replay)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise a.Rejected("Diagnostic replay requires renewed review", block=True) from exc
    frozen = packet.get("_frozen_inputs", {})
    tasks_hash = frozen.get("tasks_file") or (a.sha_file(Path(cfg["tasks_file"])) if cfg.get("tasks_file") else None)
    specification = frozen.get("requirements_file") or (a.sha_file(Path(cfg["requirements_file"])) if cfg.get("requirements_file") else None)
    ledger, ids = requirements(cfg, root, task, current=a.identity(base))
    required = engineering_requirements(cfg, ledger, ids)
    native_checks = (cfg.get("native_qa") or {}).get("checks", [])
    for rid, definition in required.items():
        for platform in ([] if qa_oversight.separated(cfg) else definition.get("native_platforms", [])):
            if (not any(rid in c["requirements"] and c["platform"] == platform for c in native_checks)
                    and (cfg.get("native_qa") or {}).get("guest_acceptance", {}).get(rid) != platform):
                raise a.Rejected("Required native acceptance has no approved check: " + rid, kind="infrastructure")
    a.check_reference_revisions(cfg, cycle_dir, should_stop, "before")
    policy = state["active"]["policy"]
    budget = qa_budget(len(required), investigation=investigate, engineering=not verify_existing,
                        review=review_budget, guest=guest, deferred=deferred)
    state["active"]["planned_model_calls"] = budget["reserved_calls"]
    state["active"]["selection_retries"] = budget["selection_retries"]
    state["active"]["selection_call_limit"] = budget["selection_call_limit"]
    state["active"]["refinement_call_limit"] = budget["refinement_call_limit"]
    if claim:
        proposal_active = claim["active"]
        proposal_id = proposal_active["cycle_id"]
        state["active"].update(started_epoch=proposal_active["started_epoch"], proposal_attempt=proposal_id)
        if gov.phase_count(root, proposal_id) + budget["qa_batches"] > gov.LIMITS["model_calls"]:
            raise a.Rejected("Proposal leaves insufficient acceptance budget", kind="scheduling")

    bound = gov.contract(dict(task, queue=queue, requirement_ids=ids, task_revision=a.task_signature(task)), a.identity(base),
                         state["active"]["run_id"], cycle_dir.name, policy=policy["version"],
                         limits={"phase_seconds": policy["settings"]["phase_seconds"],
                                 "repair_attempts": policy["settings"]["repair_limit"]})
    state["active"].update(task_id=task["id"], contract=bound, phase=queue)
    index = cycle_dir / "evidence" / "requirements-index.json"
    a.write_json(index, required)
    index_hash = a.sha_file(index)
    requirement_packet = {"requirements_index": str(index), "requirements_sha256": index_hash,
                          "assigned_requirement_ids": ids, "requirement_count": len(required)}
    a.write_json(cycle_dir / "task-contract.json", bound)
    gov.transition(root, bound, None, "assigned", "Supervisor assigned scoped task")
    gov.transition(root, bound, "assigned", "executing", queue)
    a.write_json(root / "state.json", state)
    def envelope(phase, target, prior):
        return {"phase": phase, "cycle_id": cycle_dir.name, "stage_root": str(stage),
                "identity": a.identity(target), "task": task, "prior": prior,
                "project": {"objective": packet["objective"], "references": packet["references"]}}
    plan_config = None
    if cfg["mode"] == "project":
        import project_runner
        plan_config = project_runner.check_configuration(cfg)
    # Bind read-only phases to the restored stage, independently of the canonical base.
    initial_identity = a.snapshot(stage_cfg)
    prior = {"contract": bound, **requirement_packet}
    if feedback:
        prior["independent_observation_failure"] = feedback
    if task.get("_agency_evidence_repair"):
        prior["independent_evidence_gap"] = task["_agency_evidence_repair"]
    if cfg.get("native_qa"):
        prior["native_build_contracts"] = {platform: recipe["guest_build"]["contract"]
            for platform, recipe in cfg["native_qa"]["builds"].items() if recipe.get("guest_build")}
    if cfg.get("observe_unittest_baseline"):
        import baseline_observation
        baseline_path = root / "unittest-baseline.json"
        record = a.load_json(baseline_path)
        baseline_observation.verify_evidence(a, record)
        prior["baseline_observation"] = {"path": str(baseline_path), "sha256": a.sha_file(baseline_path)}
        # Freeze the exception evidence for the independent reviewer.
        frozen_baseline = cycle_dir / "evidence" / "unittest-baseline.json"
        a.write_json(frozen_baseline, record)
        prior["baseline_observation"] = {"path": str(frozen_baseline), "sha256": a.sha_file(frozen_baseline)}
    failures = a.failure_count(state, task)
    result = engineer_candidate(a, cfg, state, root, cycle_dir, task, stage, stage_cfg, should_stop, base,
                                verify_existing, failures, initial_identity, prior, envelope, queue, result, packet)
    target = a.snapshot(stage_cfg)
    if prior.get("reviewed_redesign"):
        import behavior_redesign as redesign
        plan = prior["reviewed_redesign"]
        if not a.snapshot_changes(base, target):
            raise a.Rejected("Reviewed redesign made no scoped implementation changes", kind="infrastructure")
        metrics = {"baseline": a.identity(base), "candidate": a.identity(target),
                   "plan_sha256": gov.digest(plan), "scope": plan["scope"],
                   "before": prior["redesign_metrics_before"],
                   "after": redesign.measure_scope(a, stage, target["files"], plan["scope"]),
                   "structure": redesign.structure_delta(a, Path(cfg["source_root"]), base["files"],
                                                          stage, target["files"], plan["scope"])}
        metrics_path = cycle_dir / "evidence/redesign-metrics.json"
        a.write_json(metrics_path, metrics)
        prior["redesign_metrics"] = str(metrics_path)
    if verify_existing and a.identity(target) != a.identity(initial_identity):
        raise a.Rejected("Verification-only assignment changed the candidate", block=True)
    lineage = task.get("lineage")
    allowed_scope = lineage["parent_scope"] if lineage else task["scope"]
    if prior.get("reviewed_redesign"):
        allowed_scope = prior["reviewed_redesign"]["scope"]
    a.change_manifest(cfg, cycle_dir, base, target, stage, dict(task, scope=allowed_scope))
    a.record_engineer_handoff(cycle_dir, task, result, base, target, cfg)
    # Check this engineer's changes against its own scope as well as the parent's.
    initial = initial_identity
    if any(not a.scoped(n, task["scope"]) for n in a.snapshot_changes(initial, target)):
        raise a.Rejected("Engineer changed files outside assignment scope", block=True)
    if not result["tests"]:
        raise a.Rejected("Engineer supplied no diagnostic evidence", block=True)
    # An unchanged candidate is eligible only for the same deterministic and
    # independent acceptance gates as an edited candidate.
    for finding in result["discoveries"]:
        gov.discovery(root, bound, {"summary": finding["summary"], "evidence": finding["evidence"],
                                    "proposed_scope": finding["scope"]})
    a.write_json(cycle_dir / "target.json", a.identity(target))
    staged_candidate.record(a, root, cycle_dir, base, target, task, gate_identity(cfg), cfg)
    if task.get("_agency_stage_only"):
        raise a.Rejected("Engineering candidate retained until acceptance resources are ready", kind="staged")
    gov.transition(root, bound, "executing", "validating", "Candidate ready", candidate=a.identity(target))
    state["active"]["phase"] = "trusted_checks"
    a.write_json(root / "state.json", state)
    isolated, checks, impact, valid, baseline_rows = execute_checks(
        a, cfg, state, root, cycle_dir, stage_cfg, target, base, task, should_stop,
        required, ledger, ids, verify_existing, replay, plan_config)
    state["active"]["phase"] = "native_verification"
    a.write_json(root / "state.json", state)
    import qa_oversight
    guest_rows = ([] if qa_oversight.separated(cfg) else
                  verify_native(a, cfg, state, root, cycle_dir, stage, target, required, checks, valid, should_stop, result, task))
    passed, qa_path, qa_hash, impact_ref, qa_required, verification_hash = review_candidate(
        a, cfg, state, root, cycle_dir, stage, stage_cfg, target, base, task, should_stop,
        required, ledger, ids, verify_existing, replay, plan_config, isolated, checks, impact,
        valid, guest_rows, deferred, bound, prior, requirement_packet, envelope, result,
        origin, lineage, queue, index, index_hash)
    return promote_verified(a, cfg, state, root, cycle_dir, base, target, stage, stage_cfg, task,
                            should_stop, tasks_hash, specification, lineage, passed, qa_path, qa_hash,
                            guest_rows, checks, impact_ref, qa_required, verification_hash, ledger, ids,
                            baseline_rows, bound, verify_existing, initial_identity)






def build_citation_catalog(a, cfg, root, cycle_dir, checks, required, isolated, deferred,
                           impact, approved_checks, binding, valid, index, index_hash, prior):
    """Associate independently measured results with the criteria they can establish."""
    import project_runner
    allowed = {group["path"]: group["sha256"] for group in checks.values()}
    # The frozen requirement index is valid context, never behavioral proof.
    allowed[str(index)] = index_hash
    # The host-generated candidate diff is useful context for a criterion,
    # but never substitutes for its independently measured proof.
    for key in ("changes", "diff"):
        path = Path(prior[key])
        allowed[str(path)] = a.sha_file(path)
    proof_paths = {checks["protected_commands" if isolated else "test_commands"]["path"]}
    assertion_paths = set()
    criterion_proofs = {}
    for group in checks.values():
        for check in group["results"]:
            for key in ("stdout", "stderr", "worker_record", "worker_log", "pytest_report"):
                if key in check:
                    allowed[check[key]] = check[key + "_sha256"]
                    if isolated and group is checks["protected_commands"] and key in ("worker_record", "worker_log"):
                        proof_paths.add(check[key])
            for artifact in check.get("generated_outputs", []):
                allowed[artifact["artifact"]] = artifact["sha256"]
            for call in check.get("candidate_calls", []):
                if call.get("log_sha256"):
                    allowed[call["log"]] = call["log_sha256"]
                    proof_paths.add(call["log"])
    if isolated and deferred:
        tests = checks["test_commands"]
        for row in tests["results"]:
            paths = [row[k] for k in ("worker_record", "worker_log") if k in row]
            proof_paths.update(paths)
            for rid in required:
                criterion_proofs.setdefault(rid, []).append(
                    {"kind": "project", "assertions": [tests["path"]], "results": paths})
    if isolated:
        suite = cfg["protected_suite"]
        for i, check in enumerate(project_runner.selected_checks(cfg, required)):
            assertions = set()
            check_results = checks["protected_commands"]["results"]
            row = next((r for j, r in enumerate(check_results) if r.get("check_index", j) == i), {})
            if impact and impact["checks"][i]["status"] == "carried_forward":
                proof = impact["proofs"][gov.digest(check)]
                # prepare() already validated this original result. Keep its
                # recorded hashes for the post-review evidence check.
                allowed[proof["summary"]] = proof["sha256"]
                original = a.load_json(Path(proof["summary"]))["results"]
                row = next(r for r in original if r.get("check_index") == proof["index"])
            result_paths = {row[key] for key in ("worker_record", "worker_log") if key in row}
            result_paths.update(call["log"] for call in row.get("candidate_calls", []) if call.get("log_sha256"))
            if impact and impact["checks"][i]["status"] == "carried_forward":
                allowed.update(check_artifacts(row))
                proof_paths.update(result_paths)
            for test in check.get("expected_tests") or []:
                path = str(Path(suite["root"]) / test.split("::")[0])
                assertion_paths.add(path)
                assertions.add(path)
                allowed[path] = a.sha_file(Path(path))
            for rid in set(check.get("requirement_ids", required)) & set(required):
                criterion_proofs.setdefault(rid, []).append({"kind": "protected", "assertions": sorted(assertions), "results": sorted(result_paths)})
    if "native_verification" in checks:
        from native_qa.integration import policy as native_policy
        p = native_policy(cfg)
        native_summary = Path(checks["native_verification"]["path"])
        native_data = a.load_json(native_summary)
        native_rows = native_data["rows"]
        native_checks = {c["id"]: c for c in p["checks"]}
        for row in native_rows:
            check = native_checks[row["id"]]
            receipt_path = root / "native-qa" / (row["evidence"] + ".json")
            allowed[str(receipt_path)] = a.sha_file(receipt_path)
            proof_paths.add(str(receipt_path))
            for rid in set(check["requirements"]) & set(required):
                criterion_proofs.setdefault(rid, []).append(
                    {"kind": "native", "assertions": [str(native_summary)], "results": [str(receipt_path)]})
        for row in native_data.get("guest_acceptance", []):
            rid = row["request"]["requirement_id"]
            receipt_path = root / "native-qa" / (row["evidence"] + ".json")
            source_path = root / "native-qa" / (row["evidence"] + "-job.json")
            for path in (receipt_path, source_path):
                allowed[str(path)] = a.sha_file(path)
            proof_paths.add(str(receipt_path))
            criterion_proofs.setdefault(rid, []).append({"kind": "native", "assertions": [str(source_path)],
                                                       "results": [str(receipt_path)]})
    # Product-wide tests are context for a mapped protected/native obligation.
    # A deferred local requirement instead needs an independently cited project
    # observation. Keep the review's specific evidence association for release.
    native_required = {rid for rid, definition in required.items() if definition.get("native_platforms")}
    if binding:
        approved = a.load_json(Path(binding["path"]))
        native_required.update(set(required) & set(approved.get("guest_acceptance", {})))
    missing_native = {rid for rid in native_required
                      if not any(p["kind"] == "native" for p in criterion_proofs.get(rid, []))}
    if valid and missing_native:
        raise a.Rejected("Missing mapped native evidence: " + ", ".join(sorted(missing_native)), kind="infrastructure")
    for rid, proofs in criterion_proofs.items():
        if any(p["kind"] != "project" for p in proofs):
            criterion_proofs[rid] = [p for p in proofs if p["kind"] != "project"]
    catalog = cycle_dir / "evidence" / "citation-index.json"
    retained = [impact["proofs"][gov.digest(check)] for item, check in zip(impact["checks"], approved_checks)
                if item["status"] == "carried_forward"] if impact else []
    a.write_json(catalog, {"allowed": allowed, "protected_results": sorted(proof_paths),
                           "retained_proofs": retained,
                           "protected_assertions": sorted(assertion_paths), "criterion_proofs": criterion_proofs})
    catalog_hash = a.sha_file(catalog)
    return allowed, proof_paths, assertion_paths, criterion_proofs, catalog, catalog_hash, retained


def validate_probe_adjudication(a, cycle, target, row, entry):
    """Verify a finding against candidate source or its exact sealed harness log."""
    if (entry["classification"] not in ("probe_error", "insufficient_evidence")
            or not entry["excerpt"].strip() or len(entry["rationale"].strip()) < 20):
        raise a.Rejected("Independent probe adjudication remains unresolved", kind="infrastructure")
    name = entry["source"]
    is_log = (name == row["log"] and entry["classification"] == "probe_error" and row["status"] in (
        "harness_error", "insufficient_execution", "collection_unavailable"))
    if is_log:
        source, expected = Path(name), row["log_sha256"]
    elif name in target["files"]:
        source, expected = a.safe_path(cycle / "stage", name), target["files"][name]
    else:
        raise a.Rejected("Independent probe adjudication source differs", kind="infrastructure")
    # Match worker_output's replacement decoding for process output. Candidate
    # source remains strict UTF-8 and all bytes are authenticated before decoding.
    if a.sha_file(source) != expected:
        raise a.Rejected("Independent probe adjudication source differs", kind="infrastructure")
    text = source.read_text(encoding="utf-8" if is_log else "utf-8-sig",
                            errors="replace" if is_log else "strict")
    if entry["excerpt"] not in text:
        raise a.Rejected("Independent probe adjudication source differs", kind="infrastructure")


def refine_local_observations(a, cfg, state, root, cycle, base, target, task, required, observed,
                              bad, prior, invoke_review, stop, limit, hypothesis):
    """Select and execute one new probe per inconclusive criterion on this candidate."""
    import local_observation as local
    import shutil
    rows = {r["requirement_id"]: r for r in observed}
    groups = observation_selection_groups(bad)
    if not bad or len(groups) > limit or not set(bad) <= rows.keys():
        raise a.Rejected("Independent QA probe refinement budget exhausted", kind="infrastructure")
    requests, indexes, adjudications_all = [], {}, []
    for number, group in enumerate(groups):
        packet, index = observation_correction_packet(
            a, cycle, f"refinement-{number}", 0, prior, required, set(group), {}, set(group), {})
        packet.update(observation_selection_only=True, refinement_only=True,
                      selection_criteria={rid: bad[rid] for rid in group},
                      previous_insufficient_observations={rid: {
                          "reason": bad[rid], "request": rows[rid]["request"],
                          "plan": rows[rid]["plan"], "worker_record": rows[rid]["worker_record"],
                          "log": rows[rid]["log"]} for rid in group})
        adjudication_ids = {rid for rid in group if not rows[rid]["passed"]}
        packet["probe_adjudication_ids"] = sorted(adjudication_ids)
        indexes[index] = a.sha_file(index)
        response = invoke_review(packet, f"routed_qa.refinement{number}")
        if not correction_coverage_matches(response, prior["evidence_sha256"], set(group), set(group)):
            raise a.Rejected("Independent QA probe refinement binding differs", kind="infrastructure")
        if response.get("findings") or any(c["status"] == "fail" for c in response["criteria"]):
            raise a.Rejected("Independent QA probe refinement reported an unresolved finding", kind="infrastructure")
        adjudications = response.get("probe_adjudications", [])
        if (len(adjudications) != len(adjudication_ids)
                or {entry["id"] for entry in adjudications} != adjudication_ids):
            raise a.Rejected("Independent probe adjudication is incomplete", kind="infrastructure")
        for entry in adjudications:
            validate_probe_adjudication(a, cycle, target, rows[entry["id"]], entry)
        adjudications_all.extend(adjudications)
        chosen = {}
        for request in response.get("local_requests", []):
            try:
                request = local.pin_python(request, cfg)
                local.validate(request, set(group))
                local.validate_entrypoint(request, target["files"])
                rid = request["requirement_id"]
                if rid in chosen or repeats_insufficient_observation(request, {"request": rows[rid]["request"]}):
                    raise ValueError("Repeated insufficient probe")
                chosen[rid] = dict(request, fresh_execution=True)
            except (ValueError, KeyError, TypeError) as exc:
                raise a.Rejected("Independent QA probe refinement invalid: " + str(exc), kind="infrastructure") from exc
        if set(chosen) != set(group):
            raise a.Rejected("Independent QA probe refinement omitted criteria", kind="infrastructure")
        requests.extend(chosen[rid] for rid in group)
    evidence = cycle / "evidence"
    original = evidence / "local-verification.json"
    archive = evidence / "local-verification-before-refinement.json"
    shutil.copyfile(original, archive)
    original_hash = a.sha_file(archive)
    _, fresh = local.observe(a, cfg, state, root, cycle, base, target, task, requests,
                             required, stop, start_index=50, summary_name="local-verification-refinement.json")
    if any(not r["passed"] and r["status"] not in ("harness_error", "insufficient_execution", "collection_unavailable")
           for r in fresh):
        raise a.Rejected("Independent local observation measured an application mismatch", attempt={
            "hypothesis": hypothesis, "source_id": target["source_id"], "tree_id": target["tree_id"],
            "cycle_id": cycle.name})
    if len(fresh) != len(requests) or any(not r["passed"] for r in fresh):
        raise a.Rejected("Independent QA probe refinement did not establish the requested behavior: " +
                         repr({r["requirement_id"]: r["status"] for r in fresh if not r["passed"]}),
                         kind="infrastructure")
    replacements = {r["requirement_id"]: r for r in fresh}
    merged = [replacements.get(r["requirement_id"], r) for r in observed]
    a.write_json(original, {"candidate": a.identity(target), "rows": merged})
    receipt = evidence / "local-refinement.json"
    a.write_json(receipt, {"candidate": a.identity(target), "before": {
        "path": str(archive), "sha256": original_hash}, "reasons": bad,
        "probe_adjudications": adjudications_all,
        "selection_indexes": {str(p): h for p, h in indexes.items()},
        "after": {"path": str(original), "sha256": a.sha_file(original)},
        "fresh": {"path": str(evidence / "local-verification-refinement.json"),
                  "sha256": a.sha_file(evidence / "local-verification-refinement.json")}})
    return {"path": str(original), "sha256": a.sha_file(original), "results": []}, merged, receipt, indexes


def review_candidate(a, cfg, state, root, cycle_dir, stage, stage_cfg, target, base, task, should_stop,
                     required, ledger, ids, verify_existing, replay, plan_config, isolated, checks, impact,
                     valid, guest_rows, deferred, bound, prior, requirement_packet, envelope, result,
                     origin, lineage, queue, index, index_hash):
    import qa_oversight
    import project_runner
    binding = cfg.get("approved_plan") or {}
    approved_checks = project_runner.selected_checks(cfg, required) if impact else []
    # Every repair runs the ordinary acceptance floor. The original failing
    # behavior must also be present and pass, even under a baseline exception.
    if valid and (task.get("lineage") or {}).get("failed_probe"):
        import failure_reproduction
        try:
            checks["candidate_failure_replay"] = failure_reproduction.replay(
                a, cfg, state, root, cycle_dir, base, target, task, required, plan_config, should_stop)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise a.Rejected("Linked candidate reproduction did not pass: " + str(exc), attempt={
                "hypothesis": result["hypothesis"], "source_id": target["source_id"],
                "tree_id": target["tree_id"], "cycle_id": cycle_dir.name}) from exc
    repair_checks = (origin or lineage or {}).get("failed_check", [])
    if valid and any(not repair_check_passed(a, check, checks, cfg, root) for check in repair_checks):
        raise a.Rejected("Original failed check did not pass", attempt={
            "hypothesis": result["hypothesis"], "source_id": target["source_id"],
            "tree_id": target["tree_id"], "cycle_id": cycle_dir.name})
    if not valid:
        failures = [(group, row) for group, data in checks.items() for row in data["results"]
                    if row.get("exit_code") or row.get("worker_error") or row.get("collection_error")
                    or row.get("integrity_error")]
        if any(row.get("worker_error") or row.get("collection_error") or row.get("integrity_error")
               for _, row in failures):
            raise a.Rejected("Isolated check infrastructure failed; inspect check evidence", kind="infrastructure")
        # One bounded diagnostic review may classify the actual failed check.
        # A failing candidate can never enter the acceptance path.
        if not failures:
            raise a.Rejected("Required checks were not executed", kind="infrastructure")
    diagnostic_replay = (task.get("origin") or {}).get("native_diagnostic_replay")
    if diagnostic_replay and valid:
        from native_qa.integration import diagnostic_replay as run_diagnostic, policy as native_policy, diagnostic_plan, test_identity
        from native_qa import contracts as native_contracts
        from native_qa.manager import Manager
        p = native_policy(cfg)
        request = diagnostic_replay["request"]
        allowed = {r: {} for r in next(c for c in p["checks"] if c["id"] == request["check_id"])["requirements"]}
        check, actions = diagnostic_plan(p, request, allowed)
        identity = native_contracts.digest(["diagnostic", test_identity(p, check), actions])
        if identity != diagnostic_replay["identity"]:
            raise a.Rejected("Native diagnostic contract changed", kind="infrastructure")
        evidence, diagnostic_binding = run_diagnostic(cfg, root, a.identity(target), request, allowed, stage, target["files"],
                                           should_stop, purpose="repair")
        m = Manager(root / "native-qa", {}, readonly=True)
        if not m.verify(evidence, **diagnostic_binding):
            raise a.Rejected("Original native diagnostic did not pass", kind="infrastructure")
        path = cycle_dir / "evidence/native-diagnostic-replay.json"
        a.write_json(path, {"candidate": a.identity(target), "identity": identity, "evidence": evidence})
        checks["native_replay"] = {"results": [], "path": str(path), "sha256": a.sha_file(path)}
    native_replay = (task.get("origin") or {}).get("native_replay")
    if native_replay and valid:
        from native_qa.integration import policy as native_policy, run_review, test_identity
        p = native_policy(cfg)
        check = next((c for c in (p or {}).get("checks", []) if c["id"] == native_replay["id"]), None)
        if not check or test_identity(p, check) != native_replay["identity"]:
            raise a.Rejected("Native repair contract changed; renewed review required", kind="infrastructure")
        rows = run_review(cfg, root, a.identity(target), stop=should_stop, final=True, only=check["id"],
                          source=stage, files=target["files"], purpose="repair")
        if len(rows) != 1 or rows[0]["status"] != "passed":
            raise a.Rejected("Native repair replay did not pass", kind="infrastructure")
        path = cycle_dir / "evidence/native-replay.json"
        a.write_json(path, {"candidate": a.identity(target), "check": native_replay, "rows": rows})
        checks["native_replay"] = {"results": [], "path": str(path), "sha256": a.sha_file(path)}
    if isolated and deferred:
        inventory_path = cycle_dir / "evidence/candidate-inventory.json"
        a.write_json(inventory_path, {"baseline": a.identity(base), "candidate": a.identity(target),
                                      "baseline_files": base["files"], "candidate_files": target["files"]})
        checks["candidate_inventory"] = {"path": str(inventory_path), "sha256": a.sha_file(inventory_path),
                                         "results": []}
    impact_ref = None
    if impact:
        impact_path = cycle_dir / "evidence" / "change-qa.json"
        a.write_json(impact_path, impact)
        impact_ref = {"path": str(impact_path), "sha256": a.sha_file(impact_path)}
    if prior.get("redesign_metrics"):
        path = Path(prior["redesign_metrics"])
        measured = a.load_json(path)
        if measured.get("candidate") != a.identity(target) or measured.get("plan_sha256") != gov.digest(prior["reviewed_redesign"]):
            raise a.Rejected("Redesign measurement binding differs", kind="infrastructure")
        checks["redesign_metrics"] = {"path": str(path), "sha256": a.sha_file(path), "results": []}
    evidence_inputs = {"candidate": a.identity(target), "contract": bound["contract_hash"],
                       "requirements": required, "checks": checks,
                       "baseline_observation": prior.get("baseline_observation"),
                       "suite": (cfg.get("protected_suite") or {}).get("sha256"),
                       "runtime": (cfg.get("execution_worker") or {}).get("manifest_sha256")}
    if impact_ref:
        evidence_inputs["change_qa"] = impact_ref
    evidence_hash = gov.digest(evidence_inputs)
    prior = {**prior, **requirement_packet, "checks": {name: {"path": group["path"], "sha256": group["sha256"]}
                                                   for name, group in checks.items()}, "evidence_sha256": evidence_hash,
             "changes": str(cycle_dir / "changes.json"), "diff": str(cycle_dir / "changes.patch")}
    if isolated and valid and not replay:
        a.write_json(cycle_dir / "qa-checkpoint.json", {
            "candidate": a.identity(target), "baseline": a.identity(base), "gate": gate_identity(cfg),
            "task": a.task_signature(task), "configuration": plan_config,
            "local_gate": gate_identity(cfg, include_native=False),
            "checks": {name: group for name, group in checks.items() if name in CHECK_GROUPS}})
    if impact_ref:
        prior["change_qa"] = impact_ref["path"]
    (allowed, proof_paths, assertion_paths, criterion_proofs, catalog, catalog_hash, retained) = build_citation_catalog(
        a, cfg, root, cycle_dir, checks, required, isolated, deferred, impact, approved_checks,
        binding, valid, index, index_hash, prior)
    prior["citation_index"] = str(catalog)
    failed_requirements = []
    if isolated and "protected_commands" in checks:
        selected = project_runner.selected_checks(cfg, required)
        for position, row in enumerate(checks["protected_commands"]["results"]):
            i = row.get("check_index", position)
            if (row.get("exit_code") or row.get("worker_error")) and i < len(selected):
                failed_requirements.extend(selected[i].get("requirement_ids") or ids)
    import qa_oversight
    qa_mode = qa_oversight.policy(cfg)["mode"]
    qa_required = qa_oversight.requires_criterion_review(cfg, task) or qa_mode == "synchronous" or (qa_mode == "asynchronous" and
        (bool(task.get("qa_finding_id")) or
         qa_oversight.high_risk(cfg, a.snapshot_changes(base, target))))
    if not qa_required and not valid:
        record_verification(root, ledger, a.identity(target), evidence_hash, False, ids, gate_identity(cfg))
        raise a.Rejected("Deterministic validation failed", attempt={
            "hypothesis": result["hypothesis"], "source_id": target["source_id"],
            "tree_id": target["tree_id"], "cycle_id": cycle_dir.name})
    if qa_oversight.separated(cfg):
        if not valid:
            raise a.Rejected("Deterministic validation failed", attempt={
                "hypothesis": result["hypothesis"], "source_id": target["source_id"],
                "tree_id": target["tree_id"], "cycle_id": cycle_dir.name})
        if not task.get("qa_finding_id") and qa_oversight.blocked_paths(
                state.get("independent_qa", {}), a.snapshot_changes(base, target),
                base["files"], ledger.get("active", {})):
            raise a.Rejected("An independently verified critical finding blocks this scope", kind="scheduling")
        if isolated:
            import isolated_worker
            import codex_access
            if isolated_worker.pending(cycle_dir):
                raise a.Rejected("Unreleased worker boundary", block=True)
            fresh = a.config_from(cfg["_config_path"])
            if project_runner.check_configuration(fresh) != plan_config:
                raise a.Rejected("Protected worker configuration changed", block=True)
            project_runner.runtime(fresh)
            for name, group in checks.items():
                if a.sha_file(Path(group["path"])) != group["sha256"]:
                    raise a.Rejected("Engineering check summary changed", block=True)
                if name in CHECK_GROUPS and group.get("status") != "unexecuted":
                    codex_access.project_check_evidence(Path(group["path"]), cycle_dir)
        if prior.get("reviewed_redesign"):
            metrics_path = Path(prior["redesign_metrics"])
            measured = a.load_json(metrics_path)
            if (measured.get("candidate") != a.identity(target)
                    or measured.get("plan_sha256") != gov.digest(prior["reviewed_redesign"])):
                raise a.Rejected("Redesign measurement binding differs", kind="infrastructure")
            checks["redesign_metrics"] = {"path": str(metrics_path), "sha256": a.sha_file(metrics_path), "results": []}
            # Only reviewed architectural work needs a delivered-design judgment.
            # Ordinary engineering remains entirely on the deterministic path.
            import behavior_redesign as redesign
            review = a.invoke(cfg, state, root, cycle_dir, "routed_qa",
                              envelope("routed_qa", target, prior), stage, should_stop,
                              invocation_label="delivered_design_review")
            verdict = review.get("redesign_review")
            review_path = cycle_dir / "delivered_design_review.result.json"
            if not redesign.delivered_review([verdict], prior["reviewed_redesign"], str(metrics_path),
                                             prior["changes"], allowed, proof_paths):
                correction = dict(prior, previous_delivered_assessment=review)
                review = a.invoke(cfg, state, root, cycle_dir, "routed_qa",
                                  envelope("routed_qa", target, correction), stage, should_stop,
                                  invocation_label="delivered_design_review.correction")
                verdict = review.get("redesign_review")
                review_path = cycle_dir / "delivered_design_review.correction.result.json"
            if not redesign.delivered_review([verdict], prior["reviewed_redesign"], str(metrics_path),
                                             prior["changes"], allowed, proof_paths):
                raise a.Rejected("Delivered architecture review incomplete", kind="infrastructure")
            if any(a.sha_file(Path(path)) != digest for path, digest in allowed.items()):
                raise a.Rejected("Delivered architecture evidence changed", kind="infrastructure")
            a.check_unchanged(stage_cfg, target)
            checks["delivered_design_review"] = {"path": str(review_path), "sha256": a.sha_file(review_path),
                                                "results": [], "review": verdict}
        # Deterministic checks are already measured by the protected runner.
        # Bind the engineering receipt to the exact candidate and task contract.
        a.check_unchanged(stage_cfg, target)
        a.check_reference_revisions(cfg, cycle_dir, should_stop, "after")
        path = cycle_dir / "evidence/engineering-verification.json"
        a.write_json(path, {"candidate": a.identity(target), "contract_hash": bound["contract_hash"],
                            "checks": {name: {"path": row["path"], "sha256": row["sha256"]}
                                       for name, row in checks.items()}, "passed": True})
        digest = a.sha_file(path)
        return True, path, digest, impact_ref, False, digest
    if qa_required:
        def invoke_review(prior, label):
            try:
                return a.invoke(cfg, state, root, cycle_dir, "routed_qa",
                                envelope("routed_qa", target, prior), stage, should_stop,
                                invocation_label=label)
            except a.Rejected as exc:
                if exc.kind != "infrastructure":
                    raise
                raise a.Rejected("Independent QA reviewer unavailable: " + str(exc),
                                 kind="infrastructure", block=exc.block) from exc
            except TimeoutError:
                raise
            except (a.AgencyError, ValueError, OSError) as exc:
                raise a.Rejected("Independent QA review protocol unavailable: " + str(exc),
                                 kind="infrastructure", block=isinstance(exc, TimeoutError)) from exc

        assessments, batch_hashes, assessment_hashes, retained_observations = assess_criteria(
            a, cfg, state, root, cycle_dir, target, required, ids, valid, failed_requirements,
            isolated, deferred, plan_config, index, prior, checks, invoke_review,
            verify_existing, task, criterion_proofs, stage, evidence_hash, base, should_stop)
    else:
        assessments, batch_hashes, assessment_hashes, retained_observations = [], {}, {}, []
    for assessment in assessments:
        if assessment.get("reproduced_failure"):
            receipt = Path(assessment["reproduced_failure"])
            allowed[str(receipt)] = a.sha_file(receipt)
    local_requests = [request for assessment in assessments for request in assessment.get("local_requests", [])]
    if local_requests:
        if not isolated or not deferred or not valid:
            raise a.Rejected("Local observation requests require a valid deferred project candidate", kind="infrastructure")
        candidates = {c["id"]: c for assessment in assessments for c in assessment["criteria"]
                      if c["status"] in ("pass", "blocked") and not any(p["kind"] != "project"
                                                             for p in criterion_proofs.get(c["id"], []))}
        import local_observation
        try:
            ref, observed = observe_with_candidate_reuse(a, cfg, state, root, cycle_dir, base, target, task,
                                                         local_requests, candidates, should_stop, retained_observations)
        except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
            raise a.Rejected("Independent local observation unavailable: " + str(exc), kind="infrastructure") from exc
        refinement_limit = (state.get("active") or {}).get("refinement_call_limit", 0)
        probe_errors = {r["requirement_id"]: (r.get("actual") or r["status"]) for r in observed
                        if r.get("status") in ("harness_error", "insufficient_execution", "collection_unavailable")}
        if any(not r["passed"] and r["requirement_id"] not in probe_errors for r in observed):
            raise a.Rejected("Independent local observation measured an application mismatch", attempt={
                "hypothesis": result["hypothesis"], "source_id": target["source_id"],
                "tree_id": target["tree_id"], "cycle_id": cycle_dir.name})
        if probe_errors:
            try:
                ref, observed, receipt, indexes = refine_local_observations(
                    a, cfg, state, root, cycle_dir, base, target, task, required, observed, probe_errors,
                    prior, invoke_review, should_stop, refinement_limit, result["hypothesis"])
            except a.Rejected:
                raise
            except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
                raise a.Rejected("Independent QA probe refinement unavailable: " + str(exc), kind="infrastructure") from exc
            batch_hashes.update(indexes)
            checks["local_refinement"] = {"path": str(receipt), "sha256": a.sha_file(receipt), "results": []}
            allowed[str(receipt)] = a.sha_file(receipt)
            for name in ("before", "fresh"):
                reference = a.load_json(receipt)[name]
                allowed[reference["path"]] = reference["sha256"]
        if any(row.get("collection_error") or row.get("status") == "insufficient_execution" for row in observed):
            a.write_json(cycle_dir / "evidence/local-request-selection.json", {
                "candidate": a.identity(target), "configuration": plan_config,
                "requirements": gov.digest(required),
                "requests": [row["request"] for row in observed if row["passed"]]})
            raise a.Rejected("Independent local observation collection unavailable: " +
                             repr({row["requirement_id"]: row["status"] for row in observed if not row["passed"]}),
                             kind="infrastructure")
        checks["local_verification"] = ref
        allowed[ref["path"]] = ref["sha256"]
        measured_cases = []
        for row in observed:
            rid = row["requirement_id"]
            for key in ("plan", "worker_record", "log"):
                allowed[row[key]] = row[key + "_sha256"]
            if row.get("pytest_report"):
                allowed[row["pytest_report"]] = row["pytest_report_sha256"]
            if row.get("reused_from"):
                allowed[row["reused_from"]["path"]] = row["reused_from"]["sha256"]
            if row.get("shared_observation"):
                shared = row["shared_observation"]
                allowed[shared["plan"]] = shared["sha256"]
            case = (row.get("measured_command") or {}).get("case")
            if case:
                # Recheck the same bound evidence before projecting a case to QA.
                local_observation.verify_row(a, row, cycle_dir, a.identity(target), candidates, plan_config)
                filename = case.split("::", 1)[0]
                source = stage / filename
                if filename not in target["files"] or a.sha_file(source) != target["files"][filename]:
                    raise a.Rejected("Measured pytest case source changed", kind="infrastructure")
                allowed[str(source)] = target["files"][filename]
                measured_cases.append({"requirement_id": rid, "case": case, "outcome": "passed",
                                       "source": str(source), "source_sha256": target["files"][filename],
                                       "plan": row["plan"], "worker": row["worker_record"],
                                       "aggregate": row["measured_command"]["summary"]})
            proof_paths.add(row["worker_record"])
            criterion_proofs[rid] = [{"kind": "local", "assertions": [row["plan"]], "results": [row["worker_record"]]}]
        evidence_hash = gov.digest(evidence_inputs)
        def publish_citations():
            a.write_json(catalog, {"allowed": allowed, "protected_results": sorted(proof_paths),
                                   "retained_proofs": retained, "protected_assertions": sorted(assertion_paths),
                                   "criterion_proofs": criterion_proofs})
            return a.sha_file(catalog)

        catalog_hash = publish_citations()
        # Measurements establish only their selected assertions. Independent QA
        # must explicitly assess the complete approved criterion after execution.
        def review_measured(assessments, label_suffix):
            reviewed = []
            for number, assessment in enumerate(assessments):
                review_ids = [c["id"] for c in assessment["criteria"]]
                review_prior = dict(prior, evidence_sha256=evidence_hash,
                                checks={name: {"path": group["path"], "sha256": group["sha256"]} for name, group in checks.items()},
                                    required_local_observations=[], measured_local_observations=observed,
                                    measured_pytest_cases=[c for c in measured_cases if c["requirement_id"] in review_ids],
                                    criterion_proofs={rid: criterion_proofs.get(rid, []) for rid in review_ids},
                                    requirements_index=str(index if len(assessments) == 1 else cycle_dir / "evidence" / f"requirements-batch-{number}.json"),
                                    requirements={rid: required[rid] for rid in review_ids},
                                    initial_assessment=assessment["criteria"], observation_review=True)
                label = f"routed_qa.measured{number}{label_suffix}"
                review = invoke_review(review_prior, label)
                failed_ids = {c["id"] for c in review["criteria"] if c["status"] == "fail"}
                candidate_failures = [f for f in review.get("findings", []) if f.get("basis") == "candidate"
                                      and f.get("requirement_ids") and set(f["requirement_ids"]) <= failed_ids]
                terminal_failure = (review.get("status") in ("fail", "blocked") and len(candidate_failures) == 1
                    and len({c["id"] for c in review["criteria"]}) == len(review["criteria"])
                    and {c["id"] for c in review["criteria"]} <= set(review_ids))
                if (review["evidence_sha256"] != evidence_hash or (not terminal_failure and
                        (review.get("local_requests") or len(review["criteria"]) != len(review_ids)
                         or {c["id"] for c in review["criteria"]} != set(review_ids)))):
                    raise a.Rejected("Independent QA sufficiency review differs", kind="infrastructure")
                if terminal_failure:
                    # Partial failure can trigger rejection and reproduction only.
                    # It cannot establish any missing criterion or authorize promotion.
                    review = dict(review, status="fail", local_requests=[])
                confirmed_failures = {c["id"]: c for c in assessment["criteria"] if c["status"] == "fail"}
                if confirmed_failures:
                    review["criteria"] = [confirmed_failures.get(c["id"], c) for c in review["criteria"]]
                    review["status"] = "fail"
                    for finding in assessment["findings"]:
                        if finding not in review["findings"]:
                            review["findings"].append(finding)
                reviewed.append(review)
                output = cycle_dir / (label + ".result.json")
                if output.is_file():
                    assessment_hashes[output] = a.sha_file(output)
            return reviewed
        measured_suffix = ""
        assessments = review_measured(assessments, measured_suffix)
        reproduced = None
        if base is not None and isolated and deferred and valid:
            reproduced = reproduce_measured_failure(a, cfg, state, root, cycle_dir, base, target,
                task, required, prior, assessments, measured_suffix, invoke_review, should_stop,
                plan_config, evidence_hash)
        # Only blocked, measured local criteria can request one refinement.
        # A second independent sufficiency judgment is always required.
        if not probe_errors and not reproduced:
            by_id = {r["requirement_id"]: r for r in observed if r["passed"]}
            bad = {c["id"]: c["rationale"] for review in assessments for c in review["criteria"]
                   if c["status"] == "blocked" and c["id"] in by_id}
            groups = len(observation_selection_groups(bad))
            if bad and groups + len(assessments) <= refinement_limit:
                try:
                    ref, observed, receipt, indexes = refine_local_observations(
                        a, cfg, state, root, cycle_dir, base, target, task, required, observed, bad,
                        dict(prior, evidence_sha256=evidence_hash), invoke_review, should_stop,
                        refinement_limit - len(assessments), result["hypothesis"])
                except a.Rejected:
                    raise
                except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
                    raise a.Rejected("Independent QA probe refinement unavailable: " + str(exc), kind="infrastructure") from exc
                refinement_used = True
                batch_hashes.update(indexes)
                checks["local_verification"] = ref
                checks["local_refinement"] = {"path": str(receipt), "sha256": a.sha_file(receipt), "results": []}
                allowed[ref["path"]] = ref["sha256"]
                allowed[str(receipt)] = a.sha_file(receipt)
                for name in ("before", "fresh"):
                    reference = a.load_json(receipt)[name]
                    allowed[reference["path"]] = reference["sha256"]
                for row in observed:
                    for key in ("plan", "worker_record", "log"):
                        allowed[row[key]] = row[key + "_sha256"]
                    proof_paths.add(row["worker_record"])
                    criterion_proofs[row["requirement_id"]] = [{"kind": "local", "assertions": [row["plan"]],
                                                              "results": [row["worker_record"]]}]
                measured_cases = [c for c in measured_cases if c["requirement_id"] not in bad]
                evidence_hash = gov.digest(evidence_inputs)
                catalog_hash = publish_citations()
                # Keep the original semantic failure dispositions in the second review.
                measured_suffix = ".refined"
                assessments = review_measured(assessments, measured_suffix)
                if base is not None and isolated and deferred and valid:
                    reproduced = reproduce_measured_failure(a, cfg, state, root, cycle_dir, base, target,
                        task, required, prior, assessments, measured_suffix, invoke_review, should_stop,
                        plan_config, evidence_hash)
        if reproduced:
            assessment, receipt = reproduced
            if receipt:
                assessments = [dict(assessment, local_requests=[], reproduced_failure=str(receipt))]
                allowed[str(receipt)] = a.sha_file(receipt)
    a.check_unchanged(stage_cfg, target)
    if prior.get("baseline_observation"):
        baseline_ref = prior["baseline_observation"]
        if a.sha_file(Path(baseline_ref["path"])) != baseline_ref["sha256"]:
            raise a.Rejected("Baseline exception evidence changed", block=True)
    if a.sha_file(index) != index_hash or any(a.sha_file(path) != digest for path, digest in batch_hashes.items()):
        raise a.Rejected("Requirement index changed", block=True)
    criteria = [criterion for assessment in assessments for criterion in assessment["criteria"]]
    qa = {"status": "pass" if all(assessment["status"] == "pass" for assessment in assessments) else
          "blocked" if any(assessment["status"] == "blocked" for assessment in assessments) else "fail",
          "criteria": criteria, "findings": [finding for assessment in assessments for finding in assessment["findings"]],
          "evidence_sha256": evidence_hash}
    if prior.get("reviewed_redesign"):
        import behavior_redesign as redesign
        design_reviews = [assessment.get("redesign_review") for assessment in assessments]
        qa["redesign_reviews"] = design_reviews
        if not redesign.delivered_review(design_reviews, prior["reviewed_redesign"], prior["redesign_metrics"],
                                          prior["changes"], allowed, proof_paths):
            qa["status"] = "blocked"
    a.check_reference_revisions(cfg, cycle_dir, should_stop, "after")
    if isolated:
        import isolated_worker
        if isolated_worker.pending(cycle_dir):
            raise a.Rejected("Unreleased worker boundary", block=True)
        fresh = a.config_from(cfg["_config_path"])
        if project_runner.check_configuration(fresh) != plan_config:
            raise a.Rejected("Protected worker configuration changed", block=True)
        project_runner.runtime(fresh)
        plan = cycle_dir / "evidence" / "project-qa-plan.json"
        plan_hash = a.sha_file(plan)
        import codex_access
        for name, group in checks.items():
            if name in CHECK_GROUPS and group.get("status") != "unexecuted":
                codex_access.project_check_evidence(Path(group["path"]), cycle_dir)
            for check in group["results"]:
                if "worker_record" in check and Path(check["worker_record"]).parent == plan.parent and a.load_json(Path(check["worker_record"]))["plan_sha256"] != plan_hash:
                    raise a.Rejected("QA plan changed", block=True)
    # The citation catalog contains the current summaries, worker records,
    # logs and retained evidence. Check that inventory once after review.
    if any(a.sha_file(path) != digest for path, digest in assessment_hashes.items()):
        raise a.Rejected("Independent QA report changed", block=True)
    if a.sha_file(catalog) != catalog_hash or any(a.sha_file(Path(path)) != digest for path, digest in allowed.items()):
        raise a.Rejected("Citation evidence changed", block=True)
    def cited_criterion(criterion):
        cited = set(criterion["evidence"])
        proofs = criterion_proofs.get(criterion["id"], [])
        matched = [bool(cited & set(p["assertions"]) and cited & set(p["results"])) for p in proofs]
        if deferred and not any(p.get("kind") != "project" for p in proofs):
            return any(matched) and len(criterion.get("rationale", "").strip()) >= 20
        return bool(proofs) and all(matched)

    passed = valid and qa["status"] == "pass" and all(
        c["status"] == "pass" and c["evidence"] and all(
            e in allowed for e in c["evidence"])
        and bool(set(c["evidence"]) & proof_paths)
        and (not isolated or cited_criterion(c)) for c in criteria)
    if not qa_required:
        qa["status"] = "not_run"
        passed = valid
    qstate = state.get("independent_qa", {})
    definitions = ledger.get("active", {})
    if not task.get("qa_finding_id") and qa_oversight.blocked_paths(qstate, a.snapshot_changes(base, target),
                                  base["files"], definitions):
        raise a.Rejected("An independently verified critical finding blocks this scope", kind="scheduling")
    candidate_findings = [f for f in qa["findings"] if f["basis"] == "candidate"]
    for finding in qa["findings"]:
        if cfg.get("approved_plan") and (not finding.get("requirement_ids") or
                len(set(finding["requirement_ids"])) != len(finding["requirement_ids"]) or
                not set(finding["requirement_ids"]) <= set(required)):
            raise a.Rejected("Finding lacks an applicable approved requirement", block=True)
        gov.discovery(root, bound, {"summary": finding["summary"], "evidence": finding["evidence"],
                                    "proposed_scope": finding["scope"]})
    if qa["findings"]:
        passed = False
    canonical_findings = [finding for finding in qa["findings"] if finding["basis"] == "canonical"
                          and finding["evidence"] and set(finding["evidence"]) <= set(allowed)]
    if canonical_findings:
        reproduce_canonical(a, cfg, state, root, cycle_dir, base, target, task, canonical_findings,
                            checks, required, should_stop)
    qa_path = cycle_dir / "evidence" / ("qa-decision.json" if qa_required else "engineering-verification.json")
    a.write_json(qa_path, dict(qa, candidate=a.identity(target), contract_hash=bound["contract_hash"],
                              passed=bool(passed), assessment_hashes={str(path): digest for path, digest in assessment_hashes.items()}))
    qa_hash = a.sha_file(qa_path)
    verification_hash = gov.digest({"check_evidence_sha256": evidence_hash, "qa_sha256": qa_hash})
    if not passed:
        record_verification(root, ledger, a.identity(target), verification_hash, False, ids, gate_identity(cfg))
        if prior.get("reviewed_redesign") and qa["status"] == "blocked":
            raise a.Rejected("Independent delivered-redesign verification incomplete", kind="infrastructure")
        # Only independently corroborated candidate failures may create repair tasks.
        # Canonical discoveries require a separate baseline reproduction.
        verified = {group["path"] for name, group in checks.items() if name in CHECK_GROUPS}
        verified.update(path for name, group in checks.items() if name in CHECK_GROUPS
                        for row in group["results"] for path, _ in check_artifacts(row))
        confirmed = []
        receipt = next((assessment["reproduced_failure"] for assessment in assessments
                        if assessment.get("reproduced_failure")), None)
        for finding in candidate_findings:
            if receipt:
                import failure_reproduction
                failure_reproduction.verify_receipt(a, receipt, cycle_dir, a.identity(target), target["files"],
                                                    required, task, finding, cfg)
                if set(finding["evidence"]) <= set(allowed):
                    confirmed.append(dict(finding, evidence=[receipt]))
                continue
            paths = set(finding["evidence"])
            citations = paths & verified
            if citations and paths <= set(allowed) and (not isolated or any(cited_failures(a, checks, citations))):
                confirmed.append(dict(finding, evidence=sorted(citations)))
        if queue == "integration" and confirmed and len(confirmed) == len(candidate_findings):
            combined = {"summary": "; ".join(f["summary"] for f in confirmed),
                        "scope": list(dict.fromkeys(n for f in confirmed for n in f["scope"])),
                        "criteria": list(dict.fromkeys(c for f in confirmed for c in f["criteria"])),
                        "requirement_ids": list(dict.fromkeys(r for f in confirmed for r in f.get("requirement_ids", []))),
                        "evidence": list(dict.fromkeys(e for f in confirmed for e in f["evidence"]))}
            if any(f.get("cause") == "structural" for f in confirmed):
                combined["cause"] = "structural"
            tid = admit_repair(a, root, state, task, combined, cycle_dir, base, target, fixture=not isolated, cfg=cfg)
            raise a.Rejected("Integration routed to " + tid,
                             attempt={"hypothesis": result["hypothesis"], "source_id": target["source_id"],
                                      "tree_id": target["tree_id"], "cycle_id": cycle_dir.name})
        if valid and qa["status"] == "blocked":
            if local_requests:
                passing_ids = {c["id"] for c in criteria if c["status"] == "pass"}
                a.write_json(cycle_dir / "evidence/local-request-selection.json", {
                    "candidate": a.identity(target), "configuration": plan_config,
                    "requirements": gov.digest(required),
                    "requests": [request for request in local_requests if request["requirement_id"] in passing_ids]})
            raise a.Rejected("Independent QA evidence insufficient: " +
                             repr({c["id"]: c["rationale"] for c in criteria if c["status"] == "blocked"}),
                             kind="infrastructure")
        raise a.Rejected("Independent QA or required checks failed",
                         attempt={"hypothesis": result["hypothesis"], "source_id": target["source_id"],
                                  "tree_id": target["tree_id"], "cycle_id": cycle_dir.name})
    return passed, qa_path, qa_hash, impact_ref, qa_required, verification_hash



def previous_insufficient_observations(a, state, root, cycle, candidate, required, configuration):
    """Supply the exact blocked criterion and measured request from a retained candidate."""
    import ast
    import local_observation
    prefix = "Independent QA evidence insufficient: "
    cursor = cycle
    reason = ""
    while (cursor / "staged-reuse.json").is_file():
        previous = root / "runs" / a.load_json(cursor / "staged-reuse.json")["previous_cycle"]
        if previous.resolve().parent != (root / "runs").resolve() or previous.name >= cursor.name:
            return {}
        rejection = next((r for r in reversed(state.get("rejections", [])) if r["cycle_id"] == previous.name), {})
        reason = rejection.get("reason", "")
        if reason.startswith(prefix):
            break
        cursor = previous
    else:
        return {}
    retained = local_observation.retained_summary(a, state, root, cursor,
        "local-verification.json", "local_verification_sha256")
    if not retained:
        return {}
    path, document = retained
    if document.get("candidate") != candidate or len(reason) > 65536:
        return {}
    try:
        missing = ast.literal_eval(reason[len(prefix):])
    except (ValueError, SyntaxError, RecursionError):
        return {}
    if not isinstance(missing, dict):
        return {}
    result = {}
    for row in document["rows"]:
        rid = row.get("requirement_id")
        if rid not in required or not isinstance(missing.get(rid), str):
            continue
        try:
            local_observation.verify_row(a, row, previous, candidate, required, configuration)
        except (OSError, ValueError, KeyError, TypeError):
            continue
        result[rid] = {"reason": missing[rid], "request": row["request"], "cycle_id": previous.name}
    return result


def accepted_observation_history(a, state, root, cycle, select=lambda decision: True):
    """Yield only sealed, independently accepted historical observation documents."""
    runs = (Path(root) / "runs").resolve()
    for decision in reversed(state.get("decisions", [])):
        if decision.get("outcome") != "accepted" or not select(decision):
            continue
        previous = (runs / decision["cycle_id"]).resolve()
        if previous.parent != runs or previous.name >= cycle.name:
            continue
        try:
            validation = decision["validation"]
            documents = {}
            for name, relative in (("local_verification", "evidence/local-verification.json"),
                                   ("independent_qa", "evidence/qa-decision.json"),
                                   ("qa_checkpoint", "qa-checkpoint.json")):
                path = previous / relative
                ref = validation[name]
                if Path(ref["path"]).resolve() != path or a.sha_file(path) != ref["sha256"]:
                    raise ValueError("Historical observation receipt changed")
                documents[name] = a.load_json(path)
            measured, reviewed, checkpoint = (documents[name] for name in
                ("local_verification", "independent_qa", "qa_checkpoint"))
            receipt = validation["independent_qa"]
            if (any(doc.get("candidate") != decision["checkpoint"] for doc in documents.values())
                    or reviewed.get("passed") is not True
                    or gov.digest({"check_evidence_sha256": reviewed["evidence_sha256"],
                                   "qa_sha256": receipt["sha256"]}) != receipt["evidence_sha256"]):
                continue
        except (OSError, ValueError, KeyError, TypeError):
            continue
        yield decision, previous, measured, reviewed, checkpoint


def measured_request_hints(a, state, root, cycle, required):
    """Suggest sealed prior passing requests for fresh execution, never as proof."""
    import local_observation
    runs = (Path(root) / "runs").resolve()
    result = {}
    for decision, previous, measured, reviewed, checkpoint in accepted_observation_history(a, state, root, cycle):
        candidate = decision["checkpoint"]
        try:
            definitions = a.load_json(previous / "evidence/requirements-index.json")
            criteria = {item["id"]: item for item in reviewed["criteria"]}
            for row in measured["rows"]:
                rid, request = row["requirement_id"], row["request"]
                criterion = criteria.get(rid, {})
                if (rid in result or rid not in required or definitions.get(rid) != required[rid]
                        or not row.get("passed") or "-c" not in request["argv"]
                        or criterion.get("status") != "pass"
                        or not {row["plan"], row["worker_record"]} <= set(criterion.get("evidence", []))):
                    continue
                try:
                    local_observation.verify_row(a, row, previous, candidate, required, checkpoint.get("configuration"))
                except (OSError, ValueError, KeyError, TypeError):
                    continue
                result[rid] = {"request": request, "cycle_id": previous.name,
                               "note": "Previously accepted probe only. Execute against the current candidate."}
        except (OSError, ValueError, KeyError, TypeError):
            continue
    for rejection in reversed(state.get("rejections", [])):
        previous = (runs / rejection["cycle_id"]).resolve()
        if previous.parent != runs or previous.name >= cycle.name or not rejection.get("local_verification_sha256"):
            continue
        try:
            path = previous / "evidence/local-verification.json"
            checkpoint = previous / "staged-candidate.json"
            if (a.sha_file(path) != rejection["local_verification_sha256"]
                    or a.sha_file(checkpoint) != rejection.get("staged_candidate_sha256")):
                continue
            document, saved = a.load_json(path), a.load_json(checkpoint)
            candidate = a.identity(saved["target"])
            definitions = a.load_json(previous / "evidence/requirements-index.json")
            if document.get("candidate") != candidate:
                continue
            for row in document["rows"]:
                rid = row["requirement_id"]
                request = row["request"]
                # Direct behavioral probes are more informative than a bare
                # pytest selection. They remain hints until newly executed.
                if (rid in result or rid not in required or definitions.get(rid) != required[rid]
                        or not row.get("passed") or "-c" not in request["argv"]):
                    continue
                try:
                    local_observation.verify_row(a, row, previous, candidate, required)
                except (OSError, ValueError, KeyError, TypeError):
                    continue
                result[rid] = {"request": request, "cycle_id": previous.name,
                               "note": "Historical passing probe only. Execute against the current candidate."}
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return result


def exact_candidate_probe_requests(a, state, root, cycle, candidate, files, required, cfg, insufficient):
    """Replay sealed, independently accepted probes for the identical source.

    A resource binding may have changed the gate. Only requests cross that
    boundary. Every probe executes again under the current gate and is reviewed
    independently, so historical evidence never establishes current acceptance.
    """
    import local_observation
    result = {}
    history = accepted_observation_history(a, state, root, cycle,
        lambda decision: decision.get("checkpoint") == candidate)
    for decision, previous, measured, reviewed, checkpoint in history:
        try:
            definitions = a.load_json(previous / "evidence/requirements-index.json")
            criteria = {item["id"]: item for item in reviewed["criteria"]}
            for row in measured["rows"]:
                rid, request = row["requirement_id"], row["request"]
                criterion = criteria.get(rid, {})
                if (rid in result or rid not in required or definitions.get(rid) != required[rid]
                        or "-c" not in request["argv"] or criterion.get("status") != "pass"
                        or not {row["plan"], row["worker_record"]} <= set(criterion.get("evidence", []))
                        or rid in insufficient and repeats_insufficient_observation(request, insufficient[rid])):
                    continue
                try:
                    local_observation.verify_row(a, row, previous, candidate, required, checkpoint["configuration"])
                    current = local_observation.pin_python(request, cfg)
                    local_observation.validate(current, required)
                    local_observation.validate_entrypoint(current, files)
                except (OSError, ValueError, KeyError, TypeError):
                    continue
                result[rid] = dict(current, fresh_execution=True)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return result


def accepted_regression_requests(a, state, root, cycle, candidate, required, configuration):
    """Offer previously sufficient requests for fresh observation of a changed candidate."""
    import local_observation
    try:
        ledger = a.load_json(root / "requirements.json")
    except (OSError, ValueError):
        return {}
    prior_proofs = {rid: proof for rid, proof in ledger["verification"].items()
                    if rid in required and ledger["lifecycle"].get(rid) == "delivered"
                    and proof.get("status") == "verified" and proof.get("candidate") != candidate
                    and proof.get("definition") == gov.digest(required[rid])}
    result = {}
    def relevant(decision):
        old_candidate = decision.get("checkpoint")
        receipt = decision.get("validation", {}).get("independent_qa", {})
        return (old_candidate != candidate and
                any(proof.get("candidate") == old_candidate and proof.get("evidence_sha256") == receipt.get("evidence_sha256")
                    for proof in prior_proofs.values()))

    for decision, previous, measured, reviewed, checkpoint in accepted_observation_history(a, state, root, cycle, relevant):
        if not prior_proofs:
            break
        old_candidate = decision["checkpoint"]
        if checkpoint.get("configuration") != configuration:
            continue
        receipt = decision["validation"]["independent_qa"]
        related = {rid: proof for rid, proof in prior_proofs.items()
                   if proof.get("candidate") == old_candidate and proof.get("evidence_sha256") == receipt.get("evidence_sha256")}
        try:
            criteria = {item["id"]: item for item in reviewed["criteria"]}
            for row in measured["rows"]:
                rid = row["requirement_id"]
                if rid not in related or rid in result:
                    continue
                criterion = criteria.get(rid, {})
                if (related[rid].get("gate_sha256") != checkpoint.get("gate")
                        or criterion.get("status") != "pass"
                        or not {row["plan"], row["worker_record"]} <= set(criterion.get("evidence", []))):
                    continue
                try:
                    local_observation.verify_row(a, row, previous, old_candidate, required, configuration)
                except (OSError, ValueError, KeyError, TypeError):
                    continue
                result[rid] = {"request": row["request"], "reason": criterion["rationale"],
                               "candidate": old_candidate, "cycle_id": previous.name}
                prior_proofs.pop(rid, None)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return result


def repeats_insufficient_observation(request, previous):
    """Reject an identical invocation or the same/subset of insufficient pytest selections."""
    import local_observation
    prior = previous["request"]
    if request["cwd"] != prior["cwd"]:
        return False
    if request["argv"] == prior["argv"]:
        return True
    before = local_observation.pytest_selections(prior)
    after = local_observation.pytest_selections(request)
    return bool(before and after and set(after) <= set(before))


def reproduce_measured_failure(a, cfg, state, root, cycle, base, target, task, required, prior,
                               assessments, suffix, invoke_review, stop, config, evidence_hash):
    """Select one persisted, criterion-specific measured failure for bounded replay."""
    candidates = []
    for number, review in enumerate(assessments):
        label = f"routed_qa.measured{number}{suffix}"
        path = cycle / (label + ".result.json")
        if not path.is_file():
            continue
        saved = a.load_json(path)
        if saved.get("evidence_sha256") != evidence_hash:
            continue
        failed = {c["id"] for c in saved["criteria"] if c["status"] == "fail"}
        for finding in saved.get("findings", []):
            ids = set(finding.get("requirement_ids", []))
            if (finding.get("basis") == "candidate" and ids and ids <= failed
                    and any(finding == f for f in review.get("findings", []))):
                candidates.append((saved, label, finding))
    if len(candidates) != 1:
        return None
    saved, label, _ = candidates[0]
    receipt = reproduce_candidate_finding(a, cfg, state, root, cycle, base, target, task, required,
        dict(prior, evidence_sha256=evidence_hash), saved, label, invoke_review, stop, config, 90)
    return saved, receipt


def reproduce_candidate_finding(a, cfg, state, root, cycle, base, target, task, required, prior,
                                assessment, assessment_label, invoke_review, stop, config, number):
    """Spend one bounded selection on a candidate failure before unrelated QA work."""
    import failure_reproduction as reproduction
    import local_observation as local
    findings = [f for f in assessment.get("findings", []) if f.get("basis") == "candidate"]
    if len(findings) != 1:
        return None
    finding = findings[0]
    ids = set(finding.get("requirement_ids", []))
    criteria = {c["id"]: c for c in assessment["criteria"]}
    if (len(ids) != 1 or not ids <= set(task.get("requirement_ids", [])) or not ids <= required.keys()
            or not finding.get("scope") or not within_scope(a, finding["scope"], task["scope"])
            or not all(rid in criteria and criteria[rid]["status"] == "fail" for rid in ids)):
        return None
    rid = next(iter(ids))
    packet, _ = observation_correction_packet(a, cycle, f"reproduce-{number}", 0, prior, required,
                                               ids, {}, ids, {})
    packet.update(observation_selection_only=True, failure_reproduction_only=True,
                  candidate_failure_finding=finding, selection_criteria={rid: criteria[rid]},
                  criterion_proofs={rid: []})
    label = f"routed_qa.reproduction{number}"
    selected = invoke_review(packet, label)
    if not review_subset_matches(selected, assessment["evidence_sha256"], ids):
        return None
    requests = selected.get("local_requests", [])
    if len(requests) != 1 or requests[0].get("requirement_id") != rid:
        return None
    try:
        request = dict(local.pin_python(requests[0], cfg), fresh_execution=True, failure_reproduction=True)
        local.validate(request, {rid: required[rid]})
        local.validate_entrypoint(request, target["files"])
        import failure_probe
        failure_probe.validate_program(request["argv"], target["files"])
        if request["cwd"] != "." or request["exit_code"] != 0 or "-c" not in request["argv"]:
            return None
    except (ValueError, KeyError, TypeError):
        return None
    ref, rows = local.observe(a, cfg, state, root, cycle, base, target, task, [request], required, stop,
                              start_index=80, summary_name="local-verification-reproduction.json")
    if len(rows) != 1 or rows[0].get("passed"):
        return None
    try:
        source = reproduction.verify_probe(a, rows[0], cycle, a.identity(target), target["files"],
                                           required, config, finding["scope"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    assessment_path = cycle / ((assessment_label or "routed_qa") + ".result.json")
    selection_path = cycle / (label + ".result.json")
    if not assessment_path.is_file() or not selection_path.is_file():
        return None
    receipt = cycle / "evidence/candidate-failure-reproduction.json"
    reference = lambda path: {"path": str(path), "sha256": a.sha_file(path)}
    a.write_json(receipt, {"candidate": a.identity(target), "task_signature": a.task_signature(task),
        "configuration": config, "evidence_sha256": assessment["evidence_sha256"], "source": source,
        "finding": {k: finding[k] for k in ("summary", "scope", "criteria", "requirement_ids")},
        "assessment": reference(assessment_path), "selection": reference(selection_path),
        "summary": {"path": ref["path"], "sha256": ref["sha256"]}})
    reproduction.verify_receipt(a, receipt, cycle, a.identity(target), target["files"], required, task, finding, cfg)
    return receipt


def assess_criteria(a, cfg, state, root, cycle_dir, target, required, ids, valid, failed_requirements,
                    isolated, deferred, plan_config, index, prior, checks, invoke_review,
                    verify_existing, task, criterion_proofs, stage, evidence_hash, base=None, stop=lambda: False):
    """Collect bounded independent judgments and retain valid observation requests."""
    review_ids = list(required) if valid else [rid for rid in dict.fromkeys(
        [*failed_requirements, *ids, *required]) if rid in required][:50]
    batches = [review_ids[i:i + 50] for i in range(0, len(review_ids), 50)]
    assessments = []
    selection_calls = 0
    reproduction_attempted = False
    selection_limit = (state.get("active") or {}).get("selection_call_limit", float("inf"))
    batch_hashes = {}
    assessment_hashes = {}
    retained_requests = {}
    saved_requests = {}
    insufficient = {}
    regression_requests = {}
    measured_hints = {}
    if isolated and deferred and valid:
        import local_observation
        insufficient = previous_insufficient_observations(a, state, root, cycle_dir, a.identity(target), required, plan_config)
        regression_requests = accepted_regression_requests(a, state, root, cycle_dir, a.identity(target), required, plan_config)
        measured_hints = measured_request_hints(a, state, root, cycle_dir, required)
        retained_selection = local_observation.retained_summary(a, state, root, cycle_dir,
            "local-request-selection.json", "local_request_selection_sha256")
        if retained_selection:
            document = retained_selection[1]
            if (document.get("candidate") == a.identity(target) and document.get("configuration") == plan_config
                    and document.get("requirements") == gov.digest(required)):
                for request in document["requests"]:
                    if request["requirement_id"] in insufficient:
                        continue
                    try:
                        local_observation.validate(request, required)
                        local_observation.validate_entrypoint(request, target["files"])
                    except (ValueError, KeyError, TypeError):
                        continue
                    retained_requests[request["requirement_id"]] = request
        for rid, request in exact_candidate_probe_requests(a, state, root, cycle_dir, a.identity(target),
                target["files"], required, cfg, insufficient).items():
            retained_requests[rid] = request
    retained_observations = []
    if isolated and deferred and valid and verify_existing:
        import local_observation
        for previous, decision, _ in compatible_candidate_origins(a, cfg, root, state, a.identity(target), task):
            reference = (decision.get("validation") or {}).get("local_verification") or {}
            path = previous / "evidence/local-verification.json"
            try:
                if str(path) != reference.get("path") or a.sha_file(path) != reference.get("sha256"):
                    continue
                document = a.load_json(path)
                if document.get("candidate") != a.identity(target):
                    continue
                retained_observations.append((path, document))
                for row in document["rows"]:
                    rid = row["requirement_id"]
                    if rid in required and rid not in retained_requests and rid not in insufficient:
                        local_observation.verify_row(a, row, previous, a.identity(target), required, plan_config)
                        retained_requests[rid] = row["request"]
            except (OSError, ValueError, KeyError, TypeError):
                continue
    saved_requests.update(retained_requests)
    for number, batch in enumerate(batches):
        batch_requirements = {rid: required[rid] for rid in batch}
        batch_index = index if valid and len(batches) == 1 else cycle_dir / "evidence" / f"requirements-batch-{number}.json"
        if batch_index != index:
            a.write_json(batch_index, batch_requirements)
        batch_hashes[batch_index] = a.sha_file(batch_index)
        batch_prior = dict(prior, diagnostic_only=not valid,
                           check_status={name: (data.get("status") or
                               ("failed" if any(r.get("exit_code") or r.get("worker_error") for r in data["results"]) else "passed"))
                               for name, data in checks.items()}, requirements_index=str(batch_index),
                           requirements_sha256=batch_hashes[batch_index], requirement_count=len(batch))
        if isolated and deferred:
            import project_runner
            batch_prior["pinned_python"] = str(project_runner.executable(
                Path(cfg["execution_worker"]["root"]), "python.exe"))
        needs = {rid for rid in batch if not any(p["kind"] != "project"
                 for p in criterion_proofs.get(rid, []))} if isolated and deferred and valid else set()
        if "native_verification" in checks:
            native = a.load_json(Path(checks["native_verification"]["path"]))
            batch_prior["native_observation_count"] = len(native["rows"]) + len(native.get("guest_acceptance", []))
            if not batch_prior["native_observation_count"]:
                batch_prior["check_status"]["native_verification"] = "not_applicable"
        existing = {rid: request for rid, request in retained_requests.items() if rid in needs}
        wanted = needs - existing.keys()
        batch_prior["retained_local_requests"] = list(existing.values())
        batch_prior["required_local_observations"] = sorted(wanted)
        batch_prior["previous_insufficient_observations"] = {rid: item for rid, item in insufficient.items() if rid in wanted}
        batch_prior["previous_accepted_regression_requests"] = {
            rid: item for rid, item in regression_requests.items() if rid in wanted}
        batch_prior["previous_measured_request_hints"] = {
            rid: item for rid, item in measured_hints.items() if rid in wanted}
        if isolated and deferred and wanted:
            import local_observation
            batch_prior["candidate_pytest_inventory"] = local_observation.pytest_inventory(stage, target["files"])
            batch_prior["pytest_inventory_note"] = "Source-derived hints only; selected cases must execute and pass in structured reports."

        batch_prior["criterion_proofs"] = {rid: criterion_proofs.get(rid, []) for rid in batch}
        if cfg["mode"] == "fixture":
            batch_prior["requirements"] = batch_requirements
        label = None if len(batches) == 1 else f"routed_qa.batch{number}"
        assessment = invoke_review(batch_prior, label)
        if not (review_subset_matches(assessment, evidence_hash, batch)
                or empty_review_matches(assessment, evidence_hash)):
            raise a.Rejected("Independent QA evidence or coverage differs", kind="infrastructure")
        if (base is not None and isolated and deferred and valid and not reproduction_attempted
                and selection_calls < selection_limit and assessment.get("status") == "fail"
                and any(f.get("basis") == "candidate" for f in assessment.get("findings", []))):
            reproduction_attempted = True
            selection_calls += 1
            receipt = reproduce_candidate_finding(a, cfg, state, root, cycle_dir, base, target, task,
                required, batch_prior, assessment, label, invoke_review, stop, plan_config, number)
            if receipt:
                # A reproduced failure makes further acceptance work unnecessary.
                return [dict(assessment, local_requests=[], reproduced_failure=str(receipt))], batch_hashes, {
                    p: a.sha_file(p) for p in cycle_dir.glob("routed_qa*.result.json")}, retained_observations
        # Some reviewers return only the task-local criterion even though the
        # index also contains inherited requirements. Complete the missing
        # review against a narrowly bound index before any proof is credited.
        reviews = [assessment] if assessment["criteria"] else []
        covered = {c["id"] for c in assessment["criteria"]}
        for review_round in range(2):
            outstanding = set(batch) - covered
            if not outstanding:
                break
            correction, review_index = observation_correction_packet(
                a, cycle_dir, f"review-{number}", review_round, batch_prior, required, outstanding,
                {}, outstanding, {})
            correction.pop("correction_criterion_ids")
            correction["review_criterion_ids"] = sorted(outstanding)
            correction["required_local_observations"] = []
            correction["missing_local_observations"] = []
            correction["invalid_local_observations"] = {}
            correction["coverage_only"] = True
            correction["criterion_proofs"] = {rid: criterion_proofs.get(rid, []) for rid in outstanding}
            correction["retained_local_requests"] = [r for review in reviews for r in review.get("local_requests", [])]
            batch_hashes[review_index] = a.sha_file(review_index)
            partial_label = f"routed_qa.coverage{number}r{review_round}"
            partial = invoke_review(correction, partial_label)
            if empty_review_matches(partial, evidence_hash):
                continue
            if not review_subset_matches(partial, evidence_hash, outstanding):
                raise a.Rejected("Independent QA evidence or coverage differs", kind="infrastructure")
            reviews.append(partial)
            covered.update(c["id"] for c in partial["criteria"])
        if covered != set(batch):
            raise a.Rejected("Independent QA evidence or coverage differs", kind="infrastructure")
        assessment = reviews[0]
        if len(reviews) > 1:
            assessment = dict(assessment,
                criteria=[c for review in reviews for c in review["criteria"]],
                local_requests=[r for review in reviews for r in review.get("local_requests", [])],
                findings=[f for review in reviews for f in review["findings"]],
                status=("blocked" if any(r["status"] == "blocked" for r in reviews) else
                        "fail" if any(r["status"] == "fail" for r in reviews) else "pass"))
        if isolated and deferred and valid:
            import local_observation
            failed_review = {c["id"] for c in assessment["criteria"] if c["status"] == "fail"}
            needs -= failed_review
            wanted -= failed_review
            existing = {rid: request for rid, request in existing.items() if rid not in failed_review}
            for rid in failed_review:
                saved_requests.pop(rid, None)
            if failed_review:
                a.write_json(cycle_dir / "evidence" / f"local-request-dispositions-{number}.json",
                             {"review_failed": sorted(failed_review),
                              "requests_not_executed": [r for r in assessment.get("local_requests", [])
                                                        if r.get("requirement_id") in failed_review]})
            def selected_requests(response, wanted):
                valid_requests, invalid = {}, {}
                for request in response.get("local_requests", []):
                    rid = request.get("requirement_id", "?")
                    if rid in failed_review:
                        continue
                    try:
                        request = local_observation.pin_python(request, cfg)
                        local_observation.validate(request, wanted)
                        local_observation.validate_entrypoint(request, target["files"])
                        if rid in insufficient and repeats_insufficient_observation(request, insufficient[rid]):
                            raise ValueError("Previous invocation did not prove this criterion: " + insufficient[rid]["reason"])
                        if rid in valid_requests or rid in invalid:
                            raise ValueError("Duplicate local observation")
                        if rid in regression_requests:
                            request = dict(request, fresh_execution=True)
                        valid_requests[rid] = request
                    except (ValueError, KeyError, TypeError) as exc:
                        valid_requests.pop(rid, None)
                        invalid[rid] = str(exc)
                return valid_requests, invalid

            selected, invalid = selected_requests(assessment, wanted)
            selected.update(existing)
            missing = needs - selected.keys() - invalid.keys()
            selection_path = cycle_dir / "evidence/local-request-selection.json"
            def retain_selection():
                saved_requests.update(selected)
                a.write_json(selection_path, {"candidate": a.identity(target), "configuration": plan_config,
                                              "requirements": gov.digest(required),
                                              "requests": list(saved_requests.values())})
            retain_selection()
            if invalid or missing:
                diagnostics = cycle_dir / "evidence" / f"local-request-diagnostics-{number}.json"
                a.write_json(diagnostics, {"invalid": invalid, "omitted": sorted(missing)})
                # Select executable probes separately from the original semantic
                # review. Small indexes keep each request bound to its own criterion.
                errors = {}
                selection_failures, selection_findings = {}, []
                for group_number, group in enumerate(observation_selection_groups(needs - selected.keys())):
                    pending = set(group)
                    # Reserve retries by batch position so one early group
                    # cannot consume calls required by later review batches.
                    retries = (state.get("active") or {}).get("selection_retries", 17 * len(batches))
                    attempts = 2 if number * 17 + group_number < retries else 1
                    for round_number in range(attempts):
                        if not pending:
                            break
                        if selection_calls >= selection_limit:
                            raise a.Rejected("Independent QA observation selection budget exhausted; "
                                             "split the assignment or retain validated selections", kind="scheduling")
                        selection_calls += 1
                        correction, correction_index = observation_correction_packet(
                            a, cycle_dir, f"{number}-{group_number}", round_number, batch_prior, required,
                            pending, {}, pending, {rid: invalid[rid] for rid in pending if rid in invalid})
                        correction.update(
                            observation_selection_only=True,
                            selection_criteria={c["id"]: c for c in assessment["criteria"] if c["id"] in pending},
                            criterion_proofs={rid: criterion_proofs.get(rid, []) for rid in pending},
                            retained_local_request_ids=sorted(selected),
                        )
                        batch_hashes[correction_index] = a.sha_file(correction_index)
                        label = f"routed_qa.observations{number}g{group_number}r{round_number}"
                        corrected = invoke_review(correction, label)
                        if not (correction_coverage_matches(corrected, evidence_hash, batch, pending)
                                or empty_review_matches(corrected, evidence_hash)):
                            raise a.Rejected("Independent QA correction evidence or coverage differs", kind="infrastructure")
                        if (base is not None and not reproduction_attempted and selection_calls < selection_limit
                                and any(c["status"] == "fail" for c in corrected["criteria"])
                                and any(f.get("basis") == "candidate" for f in corrected.get("findings", []))):
                            reproduction_attempted = True
                            selection_calls += 1
                            receipt = reproduce_candidate_finding(a, cfg, state, root, cycle_dir, base, target, task,
                                required, batch_prior, corrected, label, invoke_review, stop, plan_config, number)
                            if receipt:
                                return [dict(corrected, local_requests=[], reproduced_failure=str(receipt))], batch_hashes, {
                                    p: a.sha_file(p) for p in cycle_dir.glob("routed_qa*.result.json")}, retained_observations
                        # Preserve substantive independent failures discovered
                        # during selection. A selection cannot upgrade a review.
                        for criterion in corrected["criteria"]:
                            rid = criterion["id"]
                            if rid in pending and criterion["status"] in ("fail", "blocked"):
                                previous = selection_failures.get(rid)
                                if not previous or previous["status"] != "fail":
                                    selection_failures[rid] = criterion
                                if criterion["status"] == "fail":
                                    failed_review.add(rid)
                                    needs.discard(rid)
                                    pending.discard(rid)
                                    selected.pop(rid, None)
                                    saved_requests.pop(rid, None)
                        for finding in corrected.get("findings", []):
                            if finding not in selection_findings:
                                selection_findings.append(finding)
                        requests = [r for r in corrected.get("local_requests", [])
                                    if r.get("requirement_id") in pending]
                        replacement, errors = selected_requests({"local_requests": requests}, pending)
                        selected.update(replacement)
                        retain_selection()
                        pending -= replacement.keys()
                        if pending:
                            a.write_json(diagnostics, {"initial_invalid": invalid, "invalid": errors,
                                                      "omitted": sorted(pending)})
                if selection_failures or selection_findings:
                    assessment = dict(assessment,
                        criteria=[selection_failures.get(c["id"], c) for c in assessment["criteria"]],
                        findings=[*assessment["findings"], *[f for f in selection_findings
                                                           if f not in assessment["findings"]]],
                        status=("fail" if assessment["status"] == "fail" or any(
                            c["status"] == "fail" for c in selection_failures.values()) else
                            "blocked" if selection_failures else assessment["status"]))
                missing = needs - selected.keys()
                if missing:
                    repeated = missing & insufficient.keys()
                    raise a.Rejected("Independent QA observation selection: omitted=" + repr(sorted(missing)),
                                     kind="infrastructure", block=bool(repeated))
            assessment["local_requests"] = list(selected.values())
        assessments.append(assessment)
        for output in cycle_dir.glob("routed_qa*.result.json"):
            if output.is_file() and output.stat().st_size:
                assessment_hashes[output] = a.sha_file(output)
    return assessments, batch_hashes, assessment_hashes, retained_observations


def verify_native(a, cfg, state, root, cycle_dir, stage, target, required, checks, valid, should_stop, result, task):
    guest_rows = []
    if valid and cfg.get("native_qa"):
        from native_qa.integration import (run_review, release_ready, diagnostic_catalog,
                                           diagnose, verify_guest_acceptance, manager, guest_application_executable)
        native_policy = cfg["native_qa"]
        guest_required = {rid: platform for rid, platform in native_policy.get("guest_acceptance", {}).items()
                          if rid in required}
        guest_rows = []
        if guest_required:
            retained_rows = reuse_verified_guest(a, cfg, root, cycle_dir, a.identity(target), required, state)
            if retained_rows is not None:
                guest_rows = retained_rows
                a.write_json(cycle_dir / "evidence/guest-acceptance-attempt.json", guest_rows)
            else:
                require_guest_registration(a, root, cycle_dir, native_policy, guest_required, target, stage, should_stop)
                with verified_guest_environment(a, cfg, root, a.identity(target), guest_required, stage,
                                        target["files"], should_stop) as (environment_reports, prepared_leases):
                    environment_ready_at = time.time()
                    context_path = cycle_dir / "evidence/guest-selection-context.json"
                    guest_guide = (Path(__file__).resolve().parent / "templates" / "guest-qa.md").read_text(encoding="utf-8")
                    provider_guides = {platform: (Path(__file__).resolve().parent / "templates" /
                                      (platform + "-guest-qa.md")).read_text(encoding="utf-8")
                                       for platform in environment_reports
                                       if (Path(__file__).resolve().parent / "templates" /
                                           (platform + "-guest-qa.md")).is_file()}
                    a.write_json(context_path, {"definitions": required, "guest_acceptance": guest_required,
                                               "native_catalog": diagnostic_catalog(native_policy, required, root),
                                               "guest_qa_guide": guest_guide,
                                               "provider_guides": provider_guides,
                                               "live_environment_reports": environment_reports,
                                               "environment_verified_at": environment_ready_at,
                                               "guest_applications": {platform: guest_application_executable(native_policy, platform)
                                                   for platform in guest_required.values()},
                                               "candidate": a.identity(target)})
                    retry_path = cycle_dir / "guest-retry.json"
                    if retry_path.is_file():
                        retry = a.load_json(retry_path)
                        previous = root / "runs" / retry["previous_cycle"]
                        if retry["candidate"] != a.identity(target) or previous.parent != root / "runs":
                            raise a.Rejected("Guest retry candidate differs", kind="infrastructure")
                        attempt_path = previous / "evidence/guest-acceptance-attempt.json"
                        attempts = a.load_json(attempt_path) if attempt_path.is_file() else []
                        context = a.load_json(context_path)
                        from native_qa.integration import manager
                        store = manager(root, native_policy, readonly=True)
                        context["previous_guest_attempts"] = []
                        for row in attempts:
                            detail = store.describe(row["evidence"]) if row.get("evidence") else {}
                            receipt = a.load_json(Path(detail["artifact"])) if detail.get("artifact") else {}
                            context["previous_guest_attempts"].append({"request": row["request"],
                                "observation": detail, "results": receipt.get("results"),
                                "classification": row.get("classification")})
                        a.write_json(context_path, context)
                    context_hash = a.sha_file(context_path)
                    selection = None
                    if retry_path.is_file():
                        previous = root / "runs" / a.load_json(retry_path)["previous_cycle"]
                        attempt_path = previous / "evidence/guest-acceptance-attempt.json"
                        binding_path = previous / "evidence/guest-selection-binding.json"
                        selection_path = previous / "oversight_qa.guest_selection.result.json"
                        previous_context = previous / "evidence/guest-selection-context.json"
                        if all(p.is_file() for p in (attempt_path, binding_path, selection_path, previous_context)):
                            old_binding = a.load_json(binding_path)
                            old_selection = a.load_json(selection_path)
                            old_rows = a.load_json(attempt_path)
                            if (old_binding.get("candidate") == a.identity(target)
                                    and old_binding.get("context_sha256") == a.sha_file(previous_context)
                                    and all(row.get("status") == "passed" for row in old_rows)
                                    and old_selection.get("binding", {}).get("tree_id") == target["tree_id"]
                                    and old_selection.get("guest_requests") == [row["request"] for row in old_rows]):
                                selection = old_selection
                                a.write_json(cycle_dir / "evidence/guest-selection-reuse.json",
                                             {"candidate": a.identity(target), "path": str(selection_path),
                                              "sha256": a.sha_file(selection_path)})
                    from native_qa.integration import diagnostic_plan
                    selection_file = cycle_dir / "oversight_qa.guest_selection.result.json"
                    reviewed = next((row for row in reversed(state.get("historical_task_blocks", []))
                                     if row.get("recovery") == "guest-selection-timeout"
                                     and row.get("reviewed_observations")
                                     and {r["requirement_id"]: r["check_id"] for r in row["reviewed_observations"]["requests"]}
                                         == {rid: "guest:" + platform for rid, platform in guest_required.items()}
                                     and row.get("tree_id") == target["tree_id"]
                                     and row.get("approved_plan_sha256") == (cfg.get("approved_plan") or {}).get("sha256")), {})
                    if selection is None and reviewed.get("reviewed_observations"):
                        review = reviewed["reviewed_observations"]
                        requests = review["requests"]
                        if gov.digest(requests) != review["requests_sha256"]:
                            raise a.Rejected("Reviewed observation contract changed", kind="infrastructure")
                        for request in requests:
                            platform = guest_required[request["requirement_id"]]
                            report = environment_reports[platform]
                            screen = report.get("inspection", {}).get("screen", "")
                            first = next((action for action in request["job"]["visual_actions"]
                                          if action["operation"] == "click"), None)
                            if (report.get("observer_isolation") != "host_qmp" or not first
                                    or first["selector"].casefold() not in screen.casefold()):
                                raise a.Rejected("Reviewed visual locator is absent from the fresh environment observation",
                                                 kind="infrastructure")
                        selection = {"origin": "reviewed_operator", "guest_requests": requests,
                                     "candidate": a.identity(target), "context_sha256": context_hash,
                                     "reviewed_rejection_sha256": reviewed["reviewed_rejection_sha256"],
                                     "reviewed_observations_sha256": review["sha256"]}
                        selection_file = cycle_dir / "evidence/reviewed-guest-selection.json"
                        a.write_json(selection_file, selection)
                    if selection is None:
                        from native_qa.integration import select_declared_guest
                        declared = select_declared_guest(native_policy, guest_required, environment_reports, a.identity(target), required)
                        if declared:
                            selection = {"origin": "host_declared", "guest_requests": declared,
                                         "candidate": a.identity(target), "context_sha256": context_hash}
                            selection_file = cycle_dir / "evidence/host-declared-guest-selection.json"
                            a.write_json(selection_file, selection)
                    selection_prior = {"citation_index": str(context_path), "context_sha256": context_hash,
                                       "guest_selection": True}
                    selection_label = "oversight_qa.guest_selection"
                    for selection_attempt in range(2):
                        try:
                            if selection is None:
                                selection = a.invoke(cfg, state, root, cycle_dir, "oversight_qa",
                                    {"phase": "oversight_qa", "cycle_id": cycle_dir.name, "stage_root": str(stage),
                                     "identity": a.identity(target), "task": {"id": task["id"]},
                                     "prior": selection_prior,
                                     "project": {"objective": cfg.get("objective", ""), "references": []}},
                                    stage, should_stop, invocation_label=selection_label)
                            if selection.get("origin") not in ("host_declared", "reviewed_operator") and selection.get("status") != "pass":
                                raise ValueError("Guest selector did not establish a valid observation")
                            requests = selection["guest_requests"]
                            if (len(requests) != len(guest_required) or
                                    {r["requirement_id"]: r["check_id"] for r in requests} !=
                                    {rid: "guest:" + platform for rid, platform in guest_required.items()}):
                                raise ValueError("Missing required guest request")
                            for request in requests:
                                diagnostic_plan(native_policy, request, required)
                                from native_qa.integration import validate_guest_selection, approved_guest_job
                                platform = guest_required[request["requirement_id"]]
                                validate_guest_selection(request, environment_reports[platform],
                                                         required[request["requirement_id"]], a.identity(target),
                                                         approved_guest_job(native_policy, request["requirement_id"], platform))
                            break
                        except (a.OutputSchemaError, ValueError) as exc:
                            if selection_attempt:
                                raise a.Rejected("Independent QA did not select the required guest observations: " +
                                                 str(exc), kind="infrastructure") from exc
                            original = cycle_dir / "oversight_qa.guest_selection.result.json"
                            if original.is_file():
                                saved = cycle_dir / "oversight_qa.guest_selection.invalid.json"
                                shutil.copyfile(original, saved)
                                selection_prior["previous_qa"] = str(saved)
                            selection_prior["guest_selection_correction"] = str(exc)
                            selection_label = "oversight_qa.guest_selection.corrected"
                            selection = None
                    if selection_label.endswith(".corrected"):
                        shutil.copyfile(cycle_dir / (selection_label + ".result.json"),
                                        cycle_dir / "oversight_qa.guest_selection.result.json")
                    # The supervisor owns the context digest. Model transcription of a
                    # hexadecimal digest is unreliable and provides no integrity check.
                    if a.sha_file(context_path) != context_hash:
                        raise a.Rejected("Guest selection context changed", kind="infrastructure")
                    a.write_json(cycle_dir / "evidence/guest-selection-binding.json",
                                 {"context_sha256": context_hash, "candidate": a.identity(target)})
                    a.write_json(cycle_dir / "evidence/guest-selection-order.json",
                                 {"environment_reports": {platform: {"evidence": report["evidence"],
                                   "observed_at": report["observed_at"], "lease": report["lease"]}
                                   for platform, report in environment_reports.items()},
                                  "selection_path": str(selection_file),
                                  "selection_recorded_at" : time.time(), "candidate": a.identity(target)})
                    prior_rows = []
                    if retry_path.is_file():
                        previous = root / "runs" / a.load_json(retry_path)["previous_cycle"]
                        attempt_path = previous / "evidence/guest-acceptance-attempt.json"
                        prior_rows = a.load_json(attempt_path) if attempt_path.is_file() else []
                    if (prior_rows and [r["request"] for r in prior_rows] == requests
                            and verify_guest_acceptance(cfg, root, a.identity(target), prior_rows, required)):
                        guest_rows = [dict(row, reused=True) for row in prior_rows]
                    else:
                        guest_rows = diagnose(cfg, root, a.identity(target), requests, required, stage,
                                              target["files"], should_stop, purpose="verification",
                                              prepared_leases=prepared_leases, retain_on_miss=True)
                    retained = [row for row in guest_rows if row.get("retained_lease")]
                    if retained:
                        # The first observer must leave the app and its session alive and
                        # include the fresh live state in its RECOVERABLE_MISS output.
                        recovery_path = cycle_dir / "evidence/guest-recovery-context.json"
                        a.write_json(recovery_path, {"candidate": a.identity(target),
                            "guest_qa_guide": guest_guide, "provider_guides": provider_guides,
                            "live_environment_reports": environment_reports,
                            "definitions": required, "initial_requests": requests,
                            "failed_observations": retained, "observed_at": time.time()})
                        recovery_hash = a.sha_file(recovery_path)
                        recovery = a.invoke(cfg, state, root, cycle_dir, "oversight_qa",
                            {"phase": "oversight_qa", "cycle_id": cycle_dir.name, "stage_root": str(stage),
                             "identity": a.identity(target), "task": {"id": task["id"]},
                             "prior": {"citation_index": str(recovery_path), "context_sha256": recovery_hash,
                                       "guest_recovery": True},
                             "project": {"objective": cfg.get("objective", ""), "references": []}},
                            stage, should_stop, invocation_label="oversight_qa.guest_recovery")
                        if a.sha_file(recovery_path) != recovery_hash:
                            raise a.Rejected("Guest recovery context changed", kind="infrastructure")
                        replacements = recovery["guest_requests"]
                        expected = {row["request"]["requirement_id"]: row["request"]["check_id"] for row in retained}
                        if (len(replacements) != len(expected) or
                                {r["requirement_id"]: r["check_id"] for r in replacements} != expected):
                            raise a.Rejected("QA did not select the required recovery", kind="infrastructure")
                        recovered = diagnose(cfg, root, a.identity(target), replacements, required, stage,
                            target["files"], should_stop, purpose="verification", prepared_leases=prepared_leases)
                        a.write_json(cycle_dir / "evidence/guest-recovery-result.json", {
                            "initial": retained, "replacement": recovered, "context_sha256": recovery_hash,
                            "selection_path": str(cycle_dir / "oversight_qa.guest_recovery.result.json"),
                            "recorded_at": time.time()})
                        guest_rows = [row for row in guest_rows if not row.get("retained_lease")] + recovered
                    a.write_json(cycle_dir / "evidence/guest-acceptance-attempt.json", guest_rows)
                    if not verify_guest_acceptance(cfg, root, a.identity(target), guest_rows, required):
                        store = manager(root, native_policy, readonly=True)
                        for row in guest_rows:
                            if row.get("status") == "failed" and row.get("evidence"):
                                detail = store.describe(row["evidence"])
                                receipt = a.load_json(Path(detail["artifact"]))
                                output = receipt["results"][0].get("receipt", {})
                                if output.get("exit_code") == 0 and "BEHAVIOR_MISMATCH" in output.get("stdout", ""):
                                    raise a.Rejected("Guest observer measured an application mismatch: " + row["evidence"],
                                        attempt={"hypothesis": result["hypothesis"], "source_id": target["source_id"],
                                                 "tree_id": target["tree_id"], "cycle_id": cycle_dir.name})
                        raise a.Rejected("Required guest observations did not pass", kind="infrastructure")
        native_rows = run_review(cfg, root, a.identity(target), stop=should_stop, final=True, guest_rows=guest_rows,
                                 source=stage, files=target["files"], definitions=required)
        if not release_ready(cfg, root, a.identity(target), native_rows, required):
            raise a.Rejected("Required native verification did not pass", kind="infrastructure")
        native_path = cycle_dir / "evidence/native-verification.json"
        session_records = {}
        if guest_required:
            for name in ("guest-selection-context.json", "guest-selection-order.json", "reviewed-guest-selection.json",
                         "guest-recovery-context.json", "guest-recovery-result.json"):
                path = cycle_dir / "evidence" / name
                if path.is_file():
                    session_records[name] = {"path": str(path), "sha256": a.sha_file(path)}
        a.write_json(native_path, {"candidate": a.identity(target), "rows": native_rows, "guest_acceptance": guest_rows,
                                   "guest_session_records": session_records,
                                   "plans": (cfg["native_qa"]["checks"])})
        checks["native_verification"] = {"results": [], "path": str(native_path), "sha256": a.sha_file(native_path)}
    return guest_rows


def run_exhausted_investigation(a, cfg, state, root, cycle, base, task, packet, stop):
    """Investigate without spending an unauthorized engineering attempt."""
    import behavior_redesign as redesign
    key = task["_agency_redesign_investigation"]
    gate = gate_identity(cfg)
    records = redesign.history(a, root, state, task)
    expected = redesign.investigation_key(a, task, base, gate, records)
    if key != expected or len(records) < 3:
        raise a.Rejected("Behavior investigation binding changed", kind="infrastructure")
    receipt = root / "behavior-investigations" / (key + ".json")
    if receipt.exists():
        raise a.Rejected("Behavior investigation already recorded", block=True)
    stage = cycle / "stage"
    a.make_stage(cfg, base, stage, cycle, stop)
    stage_cfg = a.stage_config(cfg, stage, base)
    initial = a.snapshot(stage_cfg)
    if a.identity(initial) != a.identity(base):
        raise a.Rejected("Behavior investigation source changed", kind="infrastructure")
    ledger, ids = requirements(cfg, root, task, current=a.identity(base))
    required = engineering_requirements(cfg, ledger, ids)
    active = state["active"]
    bound_contract = gov.contract(dict(task, task_revision=a.task_signature(task)), a.identity(base),
                                 active["run_id"], cycle.name, policy=active["policy"]["version"])
    active.update(task_id=task["id"], contract=bound_contract, phase="behavior_investigation")
    a.write_json(cycle / "task-contract.json", bound_contract)
    index = cycle / "evidence/requirements-index.json"
    a.write_json(index, required)
    a.write_json(root / "state.json", state)
    gov.transition(root, bound_contract, None, "assigned", "Read-only exhausted-budget investigation")
    gov.transition(root, bound_contract, "assigned", "executing", "Behavior investigation")
    prior = {"contract": bound_contract, "requirements_index": str(index), "requirements_sha256": a.sha_file(index)}
    def envelope(phase, target, context):
        return {"phase": phase, "cycle_id": cycle.name, "stage_root": str(stage), "identity": a.identity(target),
                "task": task, "prior": context,
                "project": {"objective": packet["objective"], "references": packet["references"]}}
    bound = redesign.binding(a, cfg, task, base, initial, required, records, gate)
    inventory = cycle / "evidence/authorized-checkpoint-inventory.json"
    a.write_json(inventory, {"checkpoint": a.identity(base), "files": initial["files"],
                             "task_signature": a.task_signature(task), "scope": task["scope"]})
    packet = dict(packet, references=[*packet["references"], str(inventory)])
    context = {"attempts": task.get("_agency_history", []), "requirements_index": str(index),
               "behavior_redesign": {"binding": bound, "behavioral_failures": records, "eligible": True,
                                     "exhausted": True, "criteria": task["criteria"],
                                     "checkpoint_inventory": str(inventory), "inventory_sha256": a.sha_file(inventory),
                                     "checkpoint_files": initial["files"],
                                     "inventory_authority": "Accepted checkpoint only. New build inputs require independent approval.",
                                     "previous_investigation": redesign.previous_investigation(a, root, state, task, bound),
                                     "previous_review": redesign.previous_review(a, root, state, task, bound)}}
    disposition = "investigated"
    try:
        investigate_and_synthesize(a, cfg, state, root, cycle, task, stage, stage_cfg, stop, initial, prior,
                                   envelope, packet, context, bound, records, required)
    except a.Rejected as exc:
        if not str(exc).startswith("Investigation deferred:"):
            raise
        disposition = "deferred"
    a.check_unchanged(stage_cfg, initial)
    if prior.get("reviewed_redesign"):
        disposition = "reviewed_design"
    proofs = {p.name: a.sha_file(p) for p in cycle.glob("*.result.json")}
    record = {"binding": bound, "cycle": cycle.name, "disposition": disposition, "proofs": proofs,
              "design_receipt": prior.get("reviewed_redesign_receipt"), "authority": "reviewed task revision required"}
    record["sha256"] = gov.digest(record)
    gov.atomic(receipt, record)
    raise a.Rejected("Behavior investigation recorded: " + disposition,
                     kind="blocked", block=True)


def engineer_candidate(a, cfg, state, root, cycle_dir, task, stage, stage_cfg, should_stop, base,
                       verify_existing, failures, initial_identity, prior, envelope, queue, result, packet):
    import behavior_redesign as redesign
    if not verify_existing and redesign.needs_investigation(a, root, state, task, failures):
        records = redesign.history(a, root, state, task)
        required = a.load_json(Path(prior["requirements_index"]))
        seeded = (cycle_dir / "staged-seed.json").is_file()
        design_source = base if seeded else initial_identity
        bound = redesign.binding(a, cfg, task, prior["contract"]["baseline"], design_source,
                                 required, records, gate_identity(cfg))
        try:
            cached = redesign.load(a, root, bound, task, required, records,
                                   lambda child, parent: within_scope(a, child, parent), design_source["files"])
        except (ValueError, OSError, KeyError, TypeError) as exc:
            raise a.Rejected("Reviewed redesign requires renewed review: " + str(exc), kind="infrastructure") from exc
        if cached:
            path, record = cached
            attach_reviewed_redesign(a, cycle_dir, prior, path, record["plan"])
        else:
            investigation = {"attempts": task.get("_agency_history", []), "requirements_index": prior["requirements_index"], "behavior_redesign": {
                "binding": bound, "behavioral_failures": records,
                "eligible": redesign.maintenance(task) or len(records) >= 3 or bool(records),
                "maintenance": task.get("maintenance"),
                "requirements_index": prior["requirements_index"], "criteria": task["criteria"]}}
            investigate_and_synthesize(a, cfg, state, root, cycle_dir, task, stage, stage_cfg, should_stop,
                                       initial_identity, prior, envelope, packet, investigation, bound, records, required)
        if prior.get("reviewed_redesign"):
            result = None
            prior["redesign_metrics_before"] = redesign.measure_scope(a, stage, initial_identity["files"],
                                                                      prior["reviewed_redesign"]["scope"])
            if seeded:
                prior["redesign_metrics_before"] = redesign.measure_scope(
                    a, Path(cfg["source_root"]), base["files"], prior["reviewed_redesign"]["scope"])
    if result is None and verify_existing:
        result = {"changes": [], "tests": ["Supervisor-owned deterministic verification and independent QA"],
                  "hypothesis": "Read-only verification of the current checkpoint", "discoveries": []}
    if result is None:
        seed = cycle_dir / "staged-seed.json"
        if seed.is_file():
            import staged_candidate
            previous = a.load_json(seed)["previous_cycle"]
            origin = root / "runs" / previous
            rejection = next((r for r in reversed(state.get("rejections", []))
                              if r.get("cycle_id") == previous), {})
            feedback = staged_candidate.delivered_feedback(a, origin, rejection)
            if feedback:
                prior["previous_delivered_review"] = feedback
            permission = staged_candidate.reviewed_failure_feedback(a, root, state, task)
            if permission:
                prior["previous_reviewed_failure"] = permission
        result = a.invoke(cfg, state, root, cycle_dir, queue,
                          envelope(queue, initial_identity, prior), stage, should_stop)
    return result


def investigate_and_synthesize(a, cfg, state, root, cycle_dir, task, stage, stage_cfg, should_stop,
                               initial_identity, prior, envelope, packet, investigation, bound, records, required):
    import behavior_redesign as redesign
    research = a.invoke(cfg, state, root, cycle_dir, "research",
                        envelope("research", initial_identity, investigation), stage, should_stop)
    review = a.invoke(cfg, state, root, cycle_dir, "review",
                      envelope("review", initial_identity, investigation), stage, should_stop)
    a.check_unchanged(stage_cfg, initial_identity)
    index = cycle_dir / "evidence" / "requirements-index.json"
    if (Path(prior["requirements_index"]).resolve() != index.resolve()
            or a.sha_file(index) != prior["requirements_sha256"]):
        raise a.Rejected("Research requirements index changed", kind="infrastructure")
    research_packet = cycle_dir / "evidence/research-packet.json"
    references = [*packet["references"], str(index)]
    if research_packet.is_file():
        references.append(str(research_packet))
    a.record_research(research, stage, task, references, cycle_dir, cfg)
    findings = review["findings"]
    finding_ids = a.unique_ids(findings, "id")
    context = dict(investigation, research=research, findings=findings)
    for attempt in range(2):
        suffix = ".correction" if attempt else ""
        synthesis = a.invoke(cfg, state, root, cycle_dir, "synthesize",
            envelope("synthesize", initial_identity, context), stage, should_stop,
            invocation_label="synthesize" + suffix)
        if synthesis["task_id"] != task["id"] or set(synthesis["finding_ids"]) != set(finding_ids):
            raise a.Rejected("Investigation synthesis differs from assigned findings", block=True)
        if synthesis["action"] == "defer":
            raise a.Rejected("Investigation deferred: " + synthesis["rationale"], block=True)
        a.check_unchanged(stage_cfg, initial_identity)
        prior.update(research=str(cycle_dir / "research-sources.json"),
                     investigation=str(cycle_dir / ("synthesize" + suffix + ".result.json")))
        if synthesis["action"] != "redesign":
            if investigation["behavior_redesign"].get("exhausted") or redesign.maintenance(task):
                if attempt:
                    raise a.Rejected("Architectural disposition requires a reviewed design or specific authority blocker",
                                     kind="infrastructure")
                context = dict(context, correction_reason="This assignment requires an executable architectural design",
                               previous_synthesis=synthesis)
                continue
            if synthesis.get("design") is not None:
                raise a.Rejected("Unexpected design for non-redesign decision", kind="infrastructure")
            return
        if (not findings and not redesign.maintenance(task)) or not research["sources"]:
            raise a.Rejected("Redesign requires supported source findings", kind="infrastructure")
        try:
            plan = dict(redesign.bind_trace(synthesis["design"], task), binding=bound,
                        structural_findings=redesign.structural_findings(findings, initial_identity["files"], task["scope"]))
            redesign.validate_plan(a, plan, bound, task, required, records,
                                   lambda child, parent: within_scope(a, child, parent))
            plan_hash = gov.digest(plan)
            design_review = a.invoke(cfg, state, root, cycle_dir, "design_review",
                envelope("design_review", initial_identity, {"design": plan, "plan_sha256": plan_hash,
                    "requirements_index": investigation["requirements_index"],
                    "behavior_redesign": investigation["behavior_redesign"], "findings": findings,
                    "research": research}), stage, should_stop, invocation_label="design_review" + suffix)
            design_review = redesign.bind_review(design_review, plan, task)
            a.check_unchanged(stage_cfg, initial_identity)
            redesign.validate_review(design_review, plan, bound, task)
        except (ValueError, KeyError, TypeError) as exc:
            if attempt:
                raise a.Rejected("Redesign review rejected: " + str(exc), kind="infrastructure") from exc
            context = dict(context, correction_reason=str(exc), previous_design=synthesis.get("design"),
                           previous_design_review=locals().get("design_review"))
            continue
        path = redesign.save(a, root, bound, plan, design_review, cycle_dir, suffix=suffix)
        attach_reviewed_redesign(a, cycle_dir, prior, path, plan)
        return


def attach_reviewed_redesign(a, cycle, prior, path, plan):
    """Expose the reviewed design through the normal cycle evidence boundary."""
    receipt = cycle / "evidence/reviewed-redesign.json"
    a.write_json(receipt, {"plan": plan, "origin": {"path": str(path), "sha256": a.sha_file(path)}})
    prior.update(reviewed_redesign=plan, reviewed_redesign_receipt=str(receipt))


def compatible_candidate_origins(a, cfg, root, state, candidate, task):
    """Find verified local evidence on the exact candidate after a reviewed native binding."""
    from execution_reuse import accepted_origin
    tasks = [task]
    if cfg.get("tasks_file"):
        tasks.extend(a.load_json(Path(cfg["tasks_file"])))
    seen = set()
    for contract in tasks:
        if contract["id"] in seen:
            continue
        seen.add(contract["id"])
        origin = accepted_origin(a, cfg, root, state, candidate, contract)
        if origin:
            yield origin


def observe_with_candidate_reuse(a, cfg, state, root, cycle, base, target, task,
                                 requests, allowed, stop, retained):
    import local_observation
    candidate = a.identity(target)
    configuration = __import__("project_runner").check_configuration(cfg)
    reused = {}
    for path, document in retained:
        for row in document.get("rows", []):
            request = row.get("request")
            if request not in requests or request.get("fresh_execution") or request["requirement_id"] in reused:
                continue
            try:
                local_observation.verify_row(a, row, path.parent.parent, candidate, allowed, configuration)
            except (OSError, ValueError, KeyError, TypeError):
                continue
            reused[request["requirement_id"]] = dict(row, reused_from={
                "path": str(path), "sha256": a.sha_file(path)})
    fresh = [r for r in requests if r["requirement_id"] not in reused]
    measured = []
    if fresh:
        _, measured = local_observation.observe(a, cfg, state, root, cycle, base, target, task,
                                                fresh, allowed, stop)
    rows = {r["requirement_id"]: r for r in measured}
    rows.update(reused)
    ordered = [rows[r["requirement_id"]] for r in requests]
    path = cycle / "evidence/local-verification.json"
    a.write_json(path, {"candidate": candidate, "rows": ordered})
    return {"path": str(path), "sha256": a.sha_file(path), "results": []}, ordered


def retained_check_group(a, previous, name, reference, candidate, configuration):
    """Admit the same complete, released check evidence at either reuse boundary."""
    import codex_access
    path = previous / "evidence" / (name + ".json")
    try:
        if str(path) != reference.get("path") or a.sha_file(path) != reference.get("sha256"):
            return None
        codex_access.project_check_evidence(path, previous)
        plan = a.load_json(previous / "evidence/project-qa-plan.json")
        rows = a.load_json(path)["results"]
        if (plan.get("configuration_sha256") != configuration or plan.get("candidate") != candidate
                or ("results" in reference and rows != reference["results"])):
            return None
        for row in rows:
            if row.get("exit_code") or row.get("worker_error") or row.get("collection_error"):
                return None
            if row.get("worker_record") and a.load_json(Path(row["worker_record"])).get("worker_released") is not True:
                return None
        return {"path": str(path), "sha256": reference["sha256"], "results": rows}, plan
    except (OSError, ValueError, KeyError, TypeError):
        return None


def execute_checks(a, cfg, state, root, cycle_dir, stage_cfg, target, base, task,
                   should_stop, required, ledger, ids, verify_existing, replay, plan_config):
    isolated = cfg["mode"] == "project"
    checks = {}
    groups = ["validation_commands", "test_commands"]
    if isolated:
        import project_runner
        groups.append("protected_commands")
    impact = None
    if isolated and (cfg.get("change_qa") or {}).get("mode") == "targeted":
        import change_qa
        import qa_oversight
        outstanding = {r for r, status in ledger["lifecycle"].items()
                       if status in ("planned", "open", "regressed")}
        force = None
        if not qa_oversight.separated(cfg) and (task.get("milestone") or task["id"] in qa_oversight.policy(cfg)["milestone_tasks"]
                or verify_existing or outstanding <= set(ids)
                or qa_oversight.policy(cfg)["mode"] == "synchronous"
                or task.get("origin") or task.get("lineage") or task.get("qa_finding_id")
                or qa_oversight.high_risk(cfg, a.snapshot_changes(base, target))):
            force = "milestone, independent review or completion gate"
        approved_checks = project_runner.selected_checks(cfg, required)
        dependents = change_qa.task_dependents(cfg, task, required) - set(ids)
        impact = change_qa.prepare(a, cfg, root, state, required, approved_checks, base, target, set(ids) | dependents,
                                   gate_identity(cfg), force)
        for rid in dependents:
            impact["reasons"][rid] = ["dependent task"] + [
                reason for reason in impact["reasons"].get(rid, []) if reason != "assigned requirement"]
        for check in impact["checks"]:
            if (set(check["requirements"]) & dependents and not set(check["requirements"]) & set(ids)):
                check["reasons"] = ["dependent task" if r == "assigned requirement" else r for r in check["reasons"]]
    reusable = {}
    if isolated and verify_existing and not replay and not cfg.get("check_artifacts"):
        for previous, decision, _ in compatible_candidate_origins(a, cfg, root, state, a.identity(target), task):
            for name in groups:
                if name in reusable:
                    continue
                ref = (decision.get("validation") or {}).get(name) or {}
                accepted = retained_check_group(a, previous, name, ref, a.identity(target), plan_config)
                if not accepted:
                    continue
                group, plan = accepted
                if name == "protected_commands" and (
                        project_runner.selected_checks(cfg, plan.get("protected_requirement_ids"))
                        != project_runner.selected_checks(cfg, required)):
                    continue
                if impact and name == "protected_commands":
                    selected = {c["index"] for c in impact["checks"] if c["selected"]}
                    measured = {r.get("check_index", i) for i, r in enumerate(group["results"])}
                    if not selected <= measured:
                        continue
                reusable[name] = group
    if (isolated and not impact and not replay and not cfg.get("check_artifacts")
            and (cycle_dir / "staged-reuse.json").is_file()):
        previous = root / "runs" / a.load_json(cycle_dir / "staged-reuse.json")["previous_cycle"]
        checkpoint_path = previous / "qa-checkpoint.json"
        if checkpoint_path.is_file():
            rejection = next((r for r in reversed(state["rejections"]) if r["cycle_id"] == previous.name), {})
            saved = a.load_json(checkpoint_path) if rejection.get("qa_checkpoint_sha256") == a.sha_file(checkpoint_path) else {}
            if (saved.get("candidate") == a.identity(target) and saved.get("baseline") == a.identity(base)
                    and (saved.get("gate") == gate_identity(cfg)
                         or saved.get("local_gate") == gate_identity(cfg, include_native=False))
                    and saved.get("task") == a.task_signature(task)
                    and saved.get("configuration") == plan_config):
                import isolated_worker
                if not isolated_worker.pending(previous):
                    for name, ref in saved["checks"].items():
                        accepted = retained_check_group(a, previous, name, ref, a.identity(target), plan_config)
                        if accepted:
                            reusable[name] = accepted[0]
    ordinary_reuse = {}
    if impact and not impact.get("fallback") and not replay and not reusable:
        import check_execution
        import change_qa
        selection = change_qa.ordinary_selection(cfg, required, base["files"], target["files"], assigned=set(ids) | dependents)
        ordinary_reuse = {key: value for key, value in
                          check_execution.reusable_commands(a, cfg, root, state, required, target).items()
                          if not selection.get(f"{key[0]}-{key[1]}", {"run": True})["run"]}
    stopped_group = None
    replay_ok = True
    for group in groups:
        if stopped_group:
            summary = cycle_dir / "evidence" / (group + ".json")
            a.write_json(summary, {"source_id": target["source_id"], "tree_id": target["tree_id"],
                                   "task_id": task["id"], "results": [], "status": "unexecuted",
                                   "reason": "Earlier deterministic check failed"})
            checks[group] = {"results": [], "path": str(summary), "sha256": a.sha_file(summary), "status": "unexecuted"}
            continue
        commands = rules = None
        indices = ({c["index"] for c in impact["checks"] if c["selected"]}
                   if impact and group == "protected_commands" and not all(c["selected"] for c in impact["checks"])
                   else None)
        if group == "protected_commands":
            pairs = project_runner.protected_commands(cfg, required)
            commands, rules = [p[0] for p in pairs], [p[1] for p in pairs]
            if replay:
                import change_qa
                compiled = change_qa.probe_rules(cfg, replay["proposals"],
                    set(required) | {p["requirement_id"] for p in replay["proposals"]})
                offset = len(commands)
                commands += [commands[0] for _ in compiled]
                rules += [{"runner": "blackbox-unittest", "minimum": 1, "expected_tests": [p["identity"]],
                           "pattern": None} for p in compiled]
                indices = set(range(offset)) | {offset + replay["index"]}
        if group in ("validation_commands", "test_commands") and ordinary_reuse:
            indices = set(range(len(cfg.get(group, [])))) - {i for g, i in ordinary_reuse if g == group}
        results, _ = a.run_checks(cfg, state, root, cycle_dir, stage_cfg, target, base, task, should_stop,
                                  group, isolated=isolated, commands=commands, count_rules=rules, protected_ids=required,
                                  only_indices=set() if group in reusable else indices,
                                  replay_probes=replay["proposals"] if replay else None,
                                  continue_on_failure=bool(cfg.get("observe_unittest_baseline") and group == "test_commands"))
        summary = cycle_dir / "evidence" / (group + ".json")
        if ordinary_reuse and group in ("validation_commands", "test_commands"):
            import check_execution
            results = check_execution.merge_rows(a, summary, ordinary_reuse, group)
        if group in reusable:
            original = reusable[group]
            document = a.load_json(Path(original["path"]))
            document["reused_from"] = {"path": original["path"], "sha256": original["sha256"]}
            a.write_json(summary, document)
            results = document["results"]
        checks[group] = {"results": results, "path": str(summary), "sha256": a.sha_file(summary)}
        if group == "protected_commands" and replay:
            import codex_access
            codex_access.project_check_evidence(summary, cycle_dir)
            row = next((r for r in results if r.get("check_index") == offset + replay["index"]), {})
            worker = a.load_json(Path(row["worker_record"])) if row.get("worker_record") else {}
            expected_calls = 2 if cfg["change_qa"]["probe_commands"][
                replay["proposals"][replay["index"]]["command_id"]].get("negative_control_argv") else 1
            replay_ok = (row.get("exit_code") == 0 and not row.get("worker_error") and not row.get("collection_error")
                and bool(row.get("worker_record")) and a.sha_file(Path(row["worker_record"])) == row.get("worker_record_sha256")
                and worker.get("candidate") == a.identity(target) and worker.get("worker_released") is True
                and worker.get("exit_code") == 0 and not worker.get("collection_error")
                and not worker.get("failed_test_identities")
                and worker.get("expected_tests") == [replay["identity"]]
                and worker.get("executed_test_identities") == [replay["identity"]]
                and worker.get("calls_by_test", {}).get(replay["identity"]) == expected_calls)
        if any(r.get("exit_code") or r.get("worker_error") or r.get("collection_error") for r in results):
            if not (group == "test_commands" and cfg.get("observe_unittest_baseline")):
                stopped_group = group
    if impact:
        change_qa.finish(a, impact, approved_checks, checks["protected_commands"]["path"], root, cfg)
    valid = replay_ok and bool(checks["test_commands"]["results"])
    baseline_rows = None
    if isolated:
        protected_required = bool(project_runner.selected_checks(cfg, required))
        valid = valid and (not protected_required or bool(checks["protected_commands"]["results"]) or bool(
            impact and impact["checks"] and all(c["status"] == "carried_forward" for c in impact["checks"])))
    if isolated and cfg.get("observe_unittest_baseline"):
        import baseline_observation
        outstanding = {rid for rid, status in ledger["lifecycle"].items()
                       if status in ("planned", "open", "regressed")}
        baseline_rows = baseline_observation.evaluate(a, cfg, root, base, target, checks["test_commands"]["results"],
                                                       complete=outstanding <= set(ids))
        # Baseline policy replaces only the unittest exit-code decision.
        # Replay and all other mandatory checks remain independent conditions.
        baseline_ok = baseline_rows is not None and not any(
            r.get("worker_error") or r.get("collection_error") for r in checks["test_commands"]["results"])
        valid = valid and baseline_ok
    valid = valid and len(checks["validation_commands"]["results"]) == len(cfg.get("validation_commands", []))
    if isolated and not impact:
        expected = len(project_runner.selected_checks(cfg, required))
        indices = {r.get("check_index", i) for i, r in enumerate(checks["protected_commands"]["results"])}
        valid = valid and set(range(expected)) <= indices
    for group, data in checks.items():
        if group == "test_commands" and isolated and cfg.get("observe_unittest_baseline"):
            continue
        valid = valid and data.get("status") != "unexecuted" and all(
            r.get("exit_code") == 0 and not r.get("worker_error") and not r.get("collection_error")
            for r in data["results"])
    if impact and impact["checks"]:
        covered = {r for c in impact["checks"] if c["status"] in ("executed", "carried_forward")
                   for r in c["requirements"]}
        native_ids = {rid for check in (cfg.get("native_qa") or {}).get("checks", [])
                      for rid in check["requirements"]}
        native_ids.update((cfg.get("native_qa") or {}).get("guest_acceptance", {}))
        deferred_ids = set()
        if cfg.get("approved_plan"):
            plan = json.loads(Path(cfg["approved_plan"]["path"]).read_text(encoding="utf-8-sig"))
            if plan.get("adoption", {}).get("version") == 3:
                deferred_ids = {rid for rid, check in plan["checks"].items() if check == {"deferred": True}}
        valid = (valid and set(required) <= covered | native_ids | deferred_ids and
                 all(c["status"] in ("executed", "carried_forward") for c in impact["checks"]))
    return isolated, checks, impact, valid, baseline_rows


def promote_verified(a, cfg, state, root, cycle_dir, base, target, stage, stage_cfg, task,
                     should_stop, tasks_hash, specification, lineage, passed, qa_path, qa_hash,
                     guest_rows, checks, impact_ref, qa_required, verification_hash, ledger, ids,
                     baseline_rows, bound, verify_existing, initial_identity):
    if tasks_hash and a.sha_file(Path(cfg["tasks_file"])) != tasks_hash:
        raise a.Rejected("Task contracts changed during verification", block=True)
    if specification and a.sha_file(Path(cfg["requirements_file"])) != specification:
        raise a.Rejected("Specification changed during verification", block=True)
    if should_stop():
        from runner import Interrupted
        raise Interrupted("Control or assignment cancellation requested")
    if task.get("prerequisite"):
        import prerequisites
        if not prerequisites.readiness(cfg, task["id"], task.get("required_capabilities", [])):
            raise a.Rejected("Approved task prerequisite is no longer ready", kind="infrastructure")
    gov.admission(expected=a.identity(target), observed=a.identity(a.snapshot(stage_cfg)),
                  scoped=True, reviewed=True, validated=passed, stopped=should_stop())
    promotion_task = dict(task, scope=lineage["parent_scope"]) if lineage else task
    if a.sha_file(qa_path) != qa_hash:
        raise a.Rejected("Final QA decision report changed", block=True)
    if cfg.get("adapter_module") == "github_issues" and not task.get("internal_verification"):
        import github_issues
        if not github_issues.eligible(cfg, task["id"], state):
            raise a.Rejected("Issue changed or became ineligible before promotion")
    import qa_oversight
    binding = cfg.get("approved_plan") or {}
    if binding and not qa_oversight.separated(cfg):
        import qa_coverage
        try:
            plan = json.loads(Path(binding["path"]).read_text(encoding="utf-8-sig"))
            resolved = {row["request"]["requirement_id"] for row in guest_rows
                        if row.get("status") == "passed"} if cfg.get("native_qa") else set()
            qa_coverage.require_available(plan, ids, resolved=resolved)
        except (ValueError, OSError, KeyError) as exc:
            raise a.Rejected(str(exc), kind="infrastructure") from exc
    validation = dict(checks)
    if cfg["mode"] == "project" and not (task.get("origin") or {}).get("diagnostic_replay"):
        checkpoint_path = cycle_dir / "qa-checkpoint.json"
        if checkpoint_path.is_file():
            validation["qa_checkpoint"] = {"path": str(checkpoint_path), "sha256": a.sha_file(checkpoint_path)}
    if impact_ref:
        validation["change_qa"] = impact_ref
    validation["independent_qa" if qa_required else "engineering_verification"] = {
        "path": str(qa_path), "sha256": qa_hash, "evidence_sha256": verification_hash}
    gate = gate_identity(cfg)
    if cfg["mode"] == "project":
        import copy
        predicted = copy.deepcopy(ledger)
        record_promotion(cfg, root, predicted, a.identity(target), verification_hash, ids, gate, persist=False)
        intent = {"task": task, "baseline": a.identity(base),
                 "checkpoint": a.identity(target), "task_signature": a.task_signature(task),
                 "contract_hash": bound["contract_hash"], "gate": gate, "ids": ids,
                 "verification_hash": verification_hash, "ledger_before": gov.digest(ledger),
                 "ledger_after": gov.digest(predicted), "validation": validation}
        if baseline_rows is not None:
            import baseline_observation
            previous = a.load_json(root / "unittest-baseline.json")
            following = baseline_observation.next_record(previous, a.identity(target), baseline_rows, target["files"])
            intent["baseline_update"] = {"before": gov.digest(previous), "after": gov.digest(following),
                                         "record": following}
        a.write_json(cycle_dir / "acceptance-intent.json", intent)
    checkpoint = a.promote(cfg, state, root, cycle_dir, base, target, stage, promotion_task, None, should_stop)
    if baseline_rows is not None:
        import baseline_observation
        baseline_observation.advance(root, checkpoint, baseline_rows, target["files"])
    record_promotion(cfg, root, ledger, checkpoint, verification_hash, ids, gate)
    state["queue"]["requirements"] = lifecycle_summary(ledger)
    if qa_required:
        import qa_oversight
        validation["completion_binding"] = qa_oversight.completion_binding(cfg, ledger, checkpoint)
    if lineage:
        parent_id = lineage["parent_task"]
        state["decisions"].append({"task_id": parent_id, "test_id": parent_id, "outcome": "accepted",
            "cycle_id": cycle_dir.name, "checkpoint": checkpoint, "proof_path": str(cycle_dir),
            "task_signature": lineage["parent_signature"], "validation": validation})
    return {"task_id": task["id"], "test_id": task.get("test_id") or task["id"], "outcome": "accepted",
            "engineering_outcome": ("verification_only" if verify_existing else
                                    "already_satisfied" if a.identity(target) == a.identity(initial_identity) else "changed"),
            "cycle_id": cycle_dir.name, "validation": validation, "checkpoint": checkpoint,
            "proof_path": str(cycle_dir), "attempt": None, "task_signature": a.task_signature(task)}
