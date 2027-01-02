"""Single sprint Engineering department adapter.

The runtime owns the process, writable stage, measured receipts and candidate
identity. This adapter validates reports and never updates project acceptance.
"""
from copy import deepcopy
import re

from supervisor import department_prompts, engineering_plan, engineering_flow
from supervisor import governance, intake_assurance, project_contract, project_scope


_RESULT_FIELDS = (
    "schema_version", "assignment_id", "project_id", "contract_sha256",
    "sprint_id", "operation_id", "candidate_manifest_sha256",
)


def _public_outputs(contract, outcomes):
    """Project only the owner's reviewed exact output strings for this unit."""
    from supervisor import intake_assurance
    plan = intake_assurance.verify(contract)
    if not plan or plan.get("schema_version") != 3:
        return {}
    scoped = {c["id"]: c["expected"] for row in outcomes for c in row["acceptance"]}
    result = {}
    for item in plan["criteria"]:
        key = item["criterion_id"]
        if key in scoped and item["literals"]:
            if any(value not in scoped[key] for value in item["literals"]):
                raise ValueError("Output literal outside approved criterion")
            result[key] = list(item["literals"])
    return result


def make_assignment(contract, binding, binding_ref, context):
    """Select the original sprint within the approved, host-bound workspace."""
    contract = project_contract.validate_contract(contract)
    header = project_contract.assignment_header(binding, binding_ref)
    if header["department"] != "engineering" or header["purpose"] != "sprint":
        raise ValueError("Engineering requires an original sprint assignment")
    if header["contract_sha256"] != project_contract.contract_sha256(contract):
        raise ValueError("Engineering contract identity mismatch")
    if binding["authority_sha256"] != governance.digest(contract["authority"]):
        raise ValueError("Engineering authority identity mismatch")
    units = contract.get("roadmap", context.get("roadmap", []))
    sprint = next((item for item in units if item["id"] == binding["sprint_id"]), None)
    if sprint is None:
        raise ValueError("Unknown original sprint")
    completed = context.get("completed_dependencies", [])
    overlay = context.get("execution_overlay")
    dependencies = list(sprint["depends_on"])
    if overlay:
        for edge in overlay["added_dependencies"]:
            if edge["sprint_id"] == sprint["id"] and edge["requires_sprint_id"] not in dependencies:
                dependencies.append(edge["requires_sprint_id"])
    if not set(dependencies).issubset(completed):
        raise ValueError("Engineering sprint dependencies are not accepted")
    paths = project_scope.canonical_scope(
        context.get("editable_paths", contract["authority"]["editable_paths"])
    )
    if not project_scope.within(paths, contract["authority"]["editable_paths"]):
        raise ValueError("Engineering workspace scope exceeds authority")

    instruction = deepcopy(context.get("instruction"))
    if instruction is None:
        instruction = {"action": "implement", "message": "Implement the approved sprint."}
    if instruction.get("action") not in ("implement", "continue", "repair", "split", "rearchitect"):
        raise ValueError("Unknown Engineering instruction")
    _text(instruction.get("message"), "instruction.message")
    instruction.setdefault("defects", [])
    instruction.setdefault("prior_attempts", [])
    assignment = {
        **header,
        "project": {
            "id": binding["project_id"],
            "objective": contract["objective"],
            "contract_ref": context["contract_ref"],
            "context_refs": deepcopy(contract["context"]) + deepcopy(context.get("context_refs", [])),
            "progress_ref": context["progress_ref"],
        },
        "sprint": {
            "id": sprint["id"], "goal": sprint["goal"],
            "outcomes": deepcopy(sprint["outcomes"]),
            "completed_dependencies": dependencies,
        },
        "workspace": {
            "root": binding["workspace_root"],
            "workspace_ref": context.get("workspace_ref", binding_ref),
            "baseline_ref": context["baseline_ref"],
            "editable_paths": paths,
            "authority_ref": context["authority_ref"],
        },
        "instruction": instruction,
    }
    if "environment" in context:
        environment = assignment["environment"] = deepcopy(context["environment"])
        scope = {sprint["id"]} | {o["id"] for o in sprint["outcomes"]}
        scope.update(c["id"] for o in sprint["outcomes"] for c in o["acceptance"])
        environment["request"] = intake_assurance.request_messages(contract)
        environment["delivery"] = deepcopy(contract["project"].get("delivery", {}))
        if outputs := _public_outputs(contract, sprint["outcomes"]):
            environment["exact_outputs"] = outputs
        environment["assumptions"] = list(contract.get("assumptions", []))
        environment["review_prerequisites"] = [
            deepcopy(p) for p in contract.get("prerequisites", [])
            if not p.get("applies_to") or scope.intersection(p["applies_to"])]
    if overlay:
        assignment["execution_overlay"] = deepcopy(overlay)
    if context.get("latest_handoff_ref"):
        assignment["latest_handoff_ref"] = deepcopy(context["latest_handoff_ref"])
    return project_contract.validate_message("engineering_assignment", assignment)


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label}: nonempty text required")


def _ids(values, allowed, label, *, nonempty=True):
    if not isinstance(values, list) or (nonempty and not values):
        raise ValueError(f"{label}: expected outcome IDs")
    if any(not isinstance(value, str) for value in values):
        raise ValueError(f"{label}: invalid outcome ID")
    if len(set(values)) != len(values) or not set(values).issubset(allowed):
        raise ValueError(f"{label}: duplicate or unassigned outcome ID")


def _ref(ref, assignment, runtime):
    if (not isinstance(ref, dict) or set(ref) != {"path", "sha256"}
            or not isinstance(ref["path"], str) or not ref["path"].strip()
            or not isinstance(ref["sha256"], str)
            or not re.fullmatch(r"[0-9a-f]{64}", ref["sha256"])):
        raise ValueError("Invalid Engineering evidence reference")
    if not runtime.verify_evidence(ref, assignment):
        raise ValueError("Engineering evidence failed trusted verification")


def _refs(refs, assignment, runtime):
    if not isinstance(refs, list):
        raise ValueError("Engineering evidence references must be a list")
    for ref in refs:
        _ref(ref, assignment, runtime)


def _source_refs(refs, assignment, result, runtime):
    for ref in refs:
        if ("candidate" in result and hasattr(runtime, "verify_source")
                and runtime.verify_source(ref, assignment)):
            continue
        _ref(ref, assignment, runtime)


def _conditional(value, required, optional=()):
    if not isinstance(value, dict):
        raise ValueError("Invalid Engineering conditional result")
    if not set(required).issubset(value) or set(value) - set(required) - set(optional):
        raise ValueError("Missing or unknown Engineering conditional result fields")


def _validate_split(split, allowed, remaining):
    _conditional(split, ("tasks", "remaining_outcome_ids"))
    _ids(split["remaining_outcome_ids"], allowed, "split.remaining_outcome_ids", nonempty=bool(remaining))
    if set(split["remaining_outcome_ids"]) != remaining:
        raise ValueError("Split must retain every remaining original outcome")
    tasks = split["tasks"]
    if not isinstance(tasks, list) or not tasks:
        raise ValueError("Split requires demonstrable tasks")
    dependencies = {}
    covered = set()
    for task in tasks:
        _conditional(task, ("id", "goal", "outcome_ids", "depends_on", "demonstration"))
        for key in ("id", "goal", "demonstration"):
            _text(task[key], f"split.task.{key}")
        if task["id"] in dependencies:
            raise ValueError("Duplicate split task ID")
        _ids(task["outcome_ids"], allowed, "split.task.outcome_ids")
        covered.update(task["outcome_ids"])
        dependencies[task["id"]] = task["depends_on"]
    if not remaining.issubset(covered):
        raise ValueError("Split omits remaining original outcomes")
    for dep in dependencies.values():
        _ids(dep, set(dependencies), "split.task.depends_on", nonempty=False)
    complete = set()
    while len(complete) < len(tasks):
        eligible = {task for task, dep in dependencies.items()
                    if task not in complete and set(dep).issubset(complete)}
        if not eligible:
            raise ValueError("Cyclic split task dependencies")
        complete.update(eligible)


def _validate_result_fields(result, assignment, runtime):
    for field in _RESULT_FIELDS:
        if result[field] != assignment[field]:
            raise ValueError(f"Engineering result binding mismatch: {field}")
    allowed = {item["id"] for item in assignment["sprint"]["outcomes"]}
    reported = [item["id"] for item in result["outcomes"]]
    _ids(reported, allowed, "report.outcomes")
    if set(reported) != allowed:
        raise ValueError("Engineering report omits original outcomes")
    remaining = {item["id"] for item in result["outcomes"] if item["status"] != "implemented"}
    for outcome in result["outcomes"]:
        _source_refs(outcome["evidence_refs"], assignment, result, runtime)
    return allowed, remaining


def _validate_outcome_references(check, allowed, assignment, runtime):
    _ids(check["outcome_ids"], allowed, "check.outcome_ids")
    if check["result"] in ("passed", "failed", "blocked"):
        if "evidence_ref" not in check:
            raise ValueError("Executed Engineering check lacks measured evidence")
        _ref(check["evidence_ref"], assignment, runtime)
    elif not check.get("limitation"):
        raise ValueError("Unexecuted Engineering check requires its limitation")


def _validate_artifacts(result, assignment, runtime):
    if "candidate" in result:
        if result["candidate"]["workspace_ref"] != assignment["workspace"]["workspace_ref"]:
            raise ValueError("Engineering candidate workspace mismatch")
        _ref(result["candidate"]["workspace_ref"], assignment, runtime)
        if "checkpoint_ref" in result["candidate"]:
            _ref(result["candidate"]["checkpoint_ref"], assignment, runtime)
    if "delivery" in result:
        delivery = result["delivery"]
        if not (delivery.get("entrypoint") or delivery["artifacts"]):
            raise ValueError("Engineering delivery requires runnable entrypoint or artifact")
        if "build_recipe_ref" in delivery:
            _source_refs([delivery["build_recipe_ref"]], assignment, result, runtime)


def _check_unresolved_work(remaining, result):
    if remaining or not result["checks"]:
        raise ValueError(
            "Ready Engineering candidate requires relevant checks and every implementation outcome"
        )
    if any(check["result"] == "failed" for check in result["checks"]):
        raise ValueError("Failed implementation check prevents ready candidate")
    if any(check["result"] == "blocked" and not check.get("limitation") for check in result["checks"]):
        raise ValueError("Blocked independent or deferred check needs explanation")


def validate_result(assignment, result, runtime):
    """Reject stale, incomplete or unverifiable Engineering reports."""
    project_contract.validate_message("engineering_assignment", assignment)
    project_contract.validate_message("engineering_result", result)
    allowed, remaining = _validate_result_fields(result, assignment, runtime)
    for check in result["checks"]:
        _validate_outcome_references(check, allowed, assignment, runtime)
    status = result["status"]
    conditional = {
        "candidate_ready": ("candidate", "delivery"),
        "in_progress": ("next_step",),
        "failed": ("failure",),
        "blocked": ("blocker",),
        "split_proposed": ("split",),
    }
    for key in conditional[status]:
        if key not in result:
            raise ValueError(f"Engineering {status} requires {key}")
    for key in ("next_step", "failure", "blocker"):
        if key in result and key not in conditional[status]:
            raise ValueError(f"Engineering {status} cannot include {key}")
    _validate_artifacts(result, assignment, runtime)
    if focus := result.get("feedback_criterion"):
        ids = {c["id"] for o in assignment["sprint"]["outcomes"] for c in o["acceptance"]}
        if (focus not in ids or status not in ("candidate_ready", "in_progress") or "candidate" not in result
                or assignment.get("environment", {}).get("qa_policy") in (None, "disabled")):
            raise ValueError("Feedback requires enabled QA, an assigned criterion and a staged candidate")
    if status == "candidate_ready":
        _check_unresolved_work(remaining, result)
    if "next_step" in result:
        _source_refs(result["next_step"]["progress_evidence_refs"], assignment, result, runtime)
    if "failure" in result:
        failure = result["failure"]
        _conditional(failure, ("category", "description", "outcome_ids", "evidence_refs", "reproduction"),
                     ("hypothesis",))
        if failure["category"] not in ("behavior", "execution", "resource", "other"):
            raise ValueError("Unknown Engineering failure category")
        _text(failure["description"], "failure.description")
        _ids(failure["outcome_ids"], allowed, "failure.outcome_ids")
        _refs(failure["evidence_refs"], assignment, runtime)
        if not failure["evidence_refs"]:
            raise ValueError("Failure lacks measured evidence")
        if not isinstance(failure["reproduction"], list):
            raise ValueError("Failure reproduction must be a list")
    if "blocker" in result:
        blocker = result["blocker"]
        _conditional(blocker, ("reason", "prerequisite", "outcome_ids", "evidence_refs"),
                     ("operation_hint",))
        for key in ("reason", "prerequisite"):
            _text(blocker[key], f"blocker.{key}")
        _ids(blocker["outcome_ids"], allowed, "blocker.outcome_ids")
        _refs(blocker["evidence_refs"], assignment, runtime)
        if not blocker["evidence_refs"]:
            raise ValueError("Blocker lacks measured evidence")
    if "split" in result:
        _validate_split(result["split"], allowed, remaining)
    _source_refs(result.get("context_updates", []), assignment, result, runtime)
    if "continuation" in result:
        continuation = result["continuation"]
        _text(continuation["next_action"], "continuation.next_action")
        for decision in continuation["decisions"]:
            _text(decision["topic"], "continuation.decision.topic")
            _text(decision["text"], "continuation.decision.text")
            _source_refs(decision["evidence_refs"], assignment, result, runtime)
        for failure in continuation["known_failures"]:
            _text(failure["hypothesis"], "continuation.failure.hypothesis")
            _text(failure["observation"], "continuation.failure.observation")
            # A handoff note can point to the scope of a test file. It does
            # not confer an executed result or authorize a failure transition.
            _source_refs(failure["evidence_refs"], assignment, result, runtime)
        _source_refs(continuation["context_refs"], assignment, result, runtime)
        if "run_recipe_ref" in continuation:
            _source_refs([continuation["run_recipe_ref"]], assignment, result, runtime)
    if "plan_revision" in result:
        _refs(result["plan_revision"]["evidence_refs"], assignment, runtime)
        if not result["plan_revision"]["evidence_refs"]:
            raise ValueError("Technical plan revision needs measured evidence")
    return result


def complete_handoff(report):
    """Reuse a supplied continuation without changing readiness or claiming new evidence."""
    if (report.get("status") != "in_progress" or "next_step" in report
            or not report.get("candidate")):
        return
    action = (report.get("continuation") or {}).get("next_action")
    refs = [ref for row in report.get("outcomes", []) for ref in row.get("evidence_refs", [])]
    if isinstance(action, str) and action.strip() and refs:
        report["next_step"] = {"description": action, "progress_evidence_refs": deepcopy(refs)}


def _capture_report(report, runtime, assignment, raw_report):
    candidate = runtime.capture_candidate(assignment, report) if "candidate" in report else None
    if candidate is None and report["status"] == "candidate_ready":
        raise ValueError("Runtime failed to capture ready candidate")
    if report.get("delivery", {}).get("artifacts"):
        if candidate is None:
            raise ValueError("Artifact delivery requires a measured candidate")
        for artifact in report["delivery"]["artifacts"]:
            proposed = artifact["candidate_manifest_sha256"]
            if proposed is not None and proposed != candidate["manifest_sha256"]:
                raise ValueError("Artifact report names a different candidate manifest")
            bound = {**artifact, "candidate_manifest_sha256": candidate["manifest_sha256"]}
            if not runtime.verify_artifact(bound, assignment, candidate):
                raise ValueError("Artifact bytes do not match the captured candidate")
            artifact["candidate_manifest_sha256"] = bound["candidate_manifest_sha256"]
    return {"result": report, "raw_result": raw_report, "candidate": candidate}


def _retain_failed_checks(report, assignment):
    """One continuation for conflicting readiness. Keep every failed receipt."""
    if (report["status"] != "candidate_ready" or not report.get("candidate")
            or not report.get("delivery") or assignment["instruction"]["action"] not in ("implement", "repair")
            or "next_step" in report or any(x["status"] != "implemented" for x in report["outcomes"])):
        return
    failed = [c for c in report["checks"] if c["result"] == "failed"]
    if not failed or not all(c.get("command_id") and c.get("evidence_ref") for c in failed):
        return
    labels = ", ".join(c["command_id"] for c in failed)
    report["status"] = "in_progress"
    report["next_step"] = dict(
        description=f"Readiness withheld for failed checks {labels}. Inspect the prior measured result, "
                    "resolve the cause and verify the affected behavior on the retained work. "
                    "Report fresh checks for this assignment. Preserve earlier failures in the history.",
        progress_evidence_refs=[deepcopy(c["evidence_ref"]) for c in failed])

def admit_report(assignment, raw_report, runtime):
    """Revalidate a persisted terminal response against its original claimed stage."""
    project_contract.validate_message("engineering_assignment", assignment)
    project_contract.validate_message("engineering_result", raw_report)
    for field in _RESULT_FIELDS:
        if raw_report[field] != assignment[field]:
            raise ValueError(f"Engineering result binding mismatch: {field}")
    # Keep the model response separately immutable. Only the trusted host may
    # add receipt identities which were unavailable inside the worker.
    report = deepcopy(raw_report)
    complete_handoff(report)
    outcomes = assignment["sprint"]["outcomes"]
    allowed = {outcome["id"] for outcome in outcomes}
    criterion_owners = {}
    for outcome in outcomes:
        for criterion in outcome["acceptance"]:
            criterion_owners.setdefault(criterion["id"], set()).add(outcome["id"])
    from supervisor.sprint_runtime import UnmatchedEngineeringCheck
    command_ids = set()
    rejected = {}
    for check in report["checks"]:
        if "command_id" in check:
            if check["command_id"] in command_ids or check["result"] == "not_run":
                raise ValueError("Invalid Engineering command reference")
            command_ids.add(check["command_id"])
        # A terminal report may cite exact original criterion IDs where the
        # check's references require their owning outcomes. Normalize this
        # unambiguous assignment-local mapping only; raw IDs remain retained.
        ids = check["outcome_ids"]
        if any(identifier not in allowed for identifier in ids):
            if not ids or len(set(ids)) != len(ids) or any(
                len(criterion_owners.get(identifier, ())) != 1 for identifier in ids
            ):
                raise ValueError("Engineering check contains unassigned or ambiguous criterion references")
            check["outcome_ids"] = list(dict.fromkeys(
                next(iter(criterion_owners[identifier])) for identifier in ids
            ))
        if check["result"] in ("passed", "failed", "blocked"):
            if check.get("evidence_ref"):
                _ref(check["evidence_ref"], assignment, runtime)
            # The host can narrow a claim to the measured action on this copy.
            try:
                receipt = runtime.measure_engineering_check(check, assignment)
            except UnmatchedEngineeringCheck as exc:
                # Keep the original claim in the raw report, never in admitted checks.
                # Give retained work one ordinary continuation for fresh evidence.
                if (assignment["instruction"]["action"] not in ("implement", "repair")
                        or report["status"] not in ("candidate_ready", "in_progress")
                        or not report.get("candidate") or check.get("evidence_ref")):
                    raise
                _ids(check["outcome_ids"], allowed, "check.outcome_ids")
                rejected[check["command_id"]] = exc.invocation
                continue
            if not receipt:
                raise ValueError("Executed Engineering check lacks verified event evidence")
            _ref(receipt, assignment, runtime)
            check["evidence_ref"] = receipt
    _retain_failed_checks(report, assignment)
    if rejected:
        report["checks"] = [c for c in report["checks"] if c.get("command_id") not in rejected]
        report["status"] = "in_progress"
        report.pop("feedback_criterion", None)
        step = report.setdefault("next_step", dict(description="", progress_evidence_refs=[]))
        step["description"] = ("Unverified command claims " + ", ".join(rejected)
                               + ". Run fresh checks with matching tags and actual exit status. "
                               + step["description"]).strip()
        step["progress_evidence_refs"].append(next(iter(rejected.values())))
    validate_result(assignment, report, runtime)
    outcome = _capture_report(report, runtime, assignment, raw_report)
    if rejected:
        outcome["unverified_checks"] = list(rejected)
    return outcome


def execute(assignment, runtime):
    """Run one department assignment and admit its immutable response."""
    project_contract.validate_message("engineering_assignment", assignment)
    prompt = department_prompts.for_call(runtime, "engineering_result")
    team = assignment.get("environment", {}).get("engineering_team")
    if team:
        prompt += "\n" + _prepare_build(assignment, runtime, team)
    raw_report = runtime.invoke("engineering", "engineering_result", prompt, assignment)
    outcome = admit_report(assignment, raw_report, runtime)
    if team and outcome["result"]["status"] == "candidate_ready":
        findings = _review_build(assignment, runtime, team, raw_report)
        if findings:
            outcome.update(review=[n["note"] for n in findings], review_role=findings[-1]["role"])
    return outcome


def _prepare_build(assignment, runtime, team):
    engineering_plan.validate_team(team)
    notes, _ = engineering_flow.run_stage(runtime, team, "advise", assignment)
    step = next(s for s in team["workflow"] if s["phase"] == "build")
    prompt = engineering_plan.role_prompt(team, step)
    if notes:
        prompt += "\nAdvisory notes: " + governance.canonical(notes).decode()
    return prompt


def _review_build(assignment, runtime, team, report):
    if assignment["environment"].get("review_followup"):
        return []
    _, findings = engineering_flow.run_stage(runtime, team, "review",
                                            dict(assignment, implementation=report["outcomes"]))
    return findings
