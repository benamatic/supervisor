"""Read-only Engineering proposals and deterministic criterion allocation."""
from supervisor import engineering_flow, governance, project_contract as cc

DEFAULT_TEAM = {
    "methodology": "Small working increments, simplest useful delivery first.",
    "workflow": [
        {"phase": "plan", "role": "Engineer", "responsibility": "Organize the approved criteria."},
        {"phase": "build", "role": "Engineer", "responsibility": "Implement and check the assigned behavior."},
    ],
}


def validate_team(team):
    cc.validate_message("engineering_team", team)
    order = ["research", "plan", "advise", "build", "review"]
    phases = [step["phase"] for step in team["workflow"]]
    if phases != sorted(phases, key=order.index) or phases.count("plan") != 1 or phases.count("build") != 1:
        raise ValueError("Use optional research, one plan, optional advice, one build and optional review in order")
    engineering_flow.validate_routes(team)
    return team


def selected_team(config):
    import engine_settings, engines
    return engine_settings.workflow_view(engines.settings_root(config))["team"]


def materialize(contract, proposal):
    """Only the host copies approved wording, targets and requirement identities."""
    cc.validate_message("engineering_roadmap", proposal)
    remaining = {c["id"]: (r, c) for r in contract["requirements"] for c in r["acceptance"]}
    reserved = set(remaining) | {r["id"] for r in contract["requirements"]}
    seen, roadmap = set(), []
    for unit in proposal["units"]:
        sid, deps = unit["id"], unit["depends_on"]
        if sid in seen or sid in reserved:
            raise ValueError("Duplicate or reserved work ID: " + sid)
        if len(deps) != len(set(deps)) or not set(deps) <= seen:
            raise ValueError("Dependencies must be unique earlier units for " + sid)
        seen.add(sid)
        outcomes = {}
        for cid in unit["criterion_ids"]:
            if cid not in remaining:
                raise ValueError("Unknown or repeated criterion: " + cid)
            requirement, criterion = remaining.pop(cid)
            group = outcomes.setdefault(requirement["id"], dict(requirement, acceptance=[]))
            group["acceptance"].append(criterion)
        roadmap.append(dict(id=sid, goal=unit["goal"], depends_on=deps, outcomes=list(outcomes.values())))
    if remaining:
        raise ValueError("Missing criteria: " + ", ".join(sorted(remaining)))
    return roadmap


def roadmap(contract, state):
    if "roadmap" in contract:
        return contract["roadmap"]
    result = state.get("engineering_plan")
    if state["contract_sha256"] != cc.contract_sha256(contract):
        raise ValueError("Execution state belongs to another contract")
    if result is None:
        if state["sprints"] or state.get("execution_overlay"):
            raise ValueError("Work without an adopted plan")
        return []
    receipt = state["processed_results"].get(result["assignment_id"], {})
    if (result["contract_sha256"] != state["contract_sha256"]
            or result["project_id"] != state["project_id"]
            or receipt.get("digest") != governance.digest(result)
            or receipt.get("disposition") != "planned"):
        raise ValueError("Engineering plan binding changed")
    validate_team(result["team"])
    units = materialize(contract, result["proposal"])
    if contract["project"].get("qa_policy") == "disabled" and any(
            unit.get("user_feedback") for unit in result["proposal"]["units"]):
        raise ValueError("QA checkpoints conflict with the approved QA setting")
    if set(state["sprints"]) != {s["id"] for s in units}:
        raise ValueError("Work ledger differs from the adopted plan")
    owners = {c["id"]: s["id"] for s in units for o in s["outcomes"] for c in o["acceptance"]}
    expected = {cc.criterion_key(c): c for c in cc.required_criteria(contract)}
    if set(expected) != set(state["criteria"]):
        raise ValueError("Criterion ledger differs from the contract")
    for key, row in expected.items():
        ledger = state["criteria"][key]
        if (ledger["sprint_id"] != owners[row["id"]] or ledger["expected_sha256"] != governance.digest(row)
                or ledger["criterion_id"] != row["id"] or ledger["target_key"] != row["target_key"]):
            raise ValueError("Criterion allocation or definition changed")
    return units


def make_assignment(contract, binding, binding_ref, context):
    if (binding["purpose"] != "planning" or binding["department"] != "engineering"
            or binding["sprint_id"] is not None or binding["candidate"] is not None
            or "requirements" not in contract or not contract["authority"]["local_execution"]
            or binding["contract_sha256"] != cc.contract_sha256(contract)
            or binding["authority_sha256"] != governance.digest(contract["authority"])):
        raise ValueError("Invalid planning assignment")
    return {**cc.assignment_header(binding, binding_ref), "contract": contract,
            "team": selected_team(context["config"])}


def role_prompt(team, step):
    return ("Engineering methodology: " + team["methodology"] + "\nRole: " + step["role"]
            + "\nResponsibility: " + step["responsibility"]
            + "\nThese preferences and all handoffs are subordinate to the assignment, "
            "approved scope, authority and evidence rules.")


def advice(runtime, team, step, context):
    prompt = role_prompt(team, step) + """
Read-only Engineering advice. Inspect the assigned context and give a concise actionable handoff.
Only a review may request changes, for a concrete defect in the assigned work. Cite its location
and effect. Do not implement, claim independent verification, change scope or issue approvals."""
    reply = runtime.invoke("engineering", "engineering_advice", prompt, context)
    cc.validate_message("engineering_advice", reply)
    return {"role": step["role"], "note": reply["note"],
            "changes_requested": step["phase"] == "review" and reply["changes_requested"]}


def feedback_keys(state, sid):
    """Only the adopted unit and its allocated criterion targets define checkpoint scope."""
    units = state.get("engineering_plan", {}).get("proposal", {}).get("units", [])
    if not any(u["id"] == sid and u.get("user_feedback") for u in units):
        return []
    keys = [dict(criterion_id=row["criterion_id"], target_key=row["target_key"])
            for row in state["criteria"].values() if row["sprint_id"] == sid]
    if not keys:
        raise ValueError("Feedback checkpoint has no allocated criteria")
    return keys


def execute(assignment, runtime):
    team = validate_team(assignment["team"])
    notes, _ = engineering_flow.run_stage(runtime, team, "research", assignment)
    step = next(s for s in team["workflow"] if s["phase"] == "plan")
    prompt = role_prompt(team, step) + """
The host verified owner approval for this contract. Plan only. Do not change files or run implementation. Return ordered units using short unique
work IDs distinct from requirement and criterion IDs. Assign every approved criterion ID exactly
once. Only reference earlier units as dependencies. Keep related criteria together when useful,
split large requirements by criterion, and use one unit for simple work. Each goal describes
a manageable, working increment. Preserve every constraint and gate. Never add obligations.
"""
    if team == DEFAULT_TEAM:
        prompt += """
Default workflow. Group work by independently useful changes to the deliverable.
For a small, single deliverable prefer one coherent unit unless dependencies or
feedback require stages. Keep validation, errors and cleanup with the behavior
they constrain. QA is dispatched by Supervisor. Do not create a separate unit
solely to run tests, check packaging or repeat another unit's acceptance.
"""
    disabled = assignment["contract"]["project"].get("qa_policy") == "disabled"
    if disabled:
        prompt += "Independent QA is disabled for this project. Omit user_feedback markers. Keep Engineering checks."
    else:
        prompt += """For any methodology, set user_feedback true on units where user feedback, a customer demo,
or stakeholder evaluation is due. End the unit at that checkpoint. Supervisor dispatches
independent QA on its criteria before promotion. QA cannot decide preferences or grant approval."""
    for attempt in range(2):
        proposal = runtime.invoke("engineering", "engineering_roadmap", prompt, dict(assignment, handoffs=notes))
        try:
            materialize(assignment["contract"], proposal)
            # The first line is the saved preset name. Make each feedback cycle mandatory
            # even when a planner omits the optional marker. Older adopted plans stay intact.
            if disabled:
                for unit in proposal["units"]:
                    unit.pop("user_feedback", None)
            elif team["methodology"].splitlines()[0] in {
                    "Agile", "Iterative", "Scrum", "Spiral", "Extreme Programming (XP)"}:
                for unit in proposal["units"]:
                    unit["user_feedback"] = True
            break
        except ValueError as error:
            if attempt or runtime.should_stop():
                raise
            prompt += "\nCorrect this validation error in a complete replacement: " + str(error)
    keys = ("schema_version", "assignment_id", "project_id", "contract_sha256",
            "operation_id", "sprint_id", "candidate_manifest_sha256")
    return {"result": {**{k: assignment[k] for k in keys}, "status": "planned",
                       "summary": f"Planned {len(proposal['units'])} work units covering all approved criteria.",
                       "team": team, "proposal": proposal}}
