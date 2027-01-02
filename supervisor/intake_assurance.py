"""Risk-directed intake coverage, bound to the exact proposed scope."""
from copy import deepcopy
import hashlib
import json
import re
from pathlib import Path

from supervisor import governance, project_contract as cc


def scope_digest(contract):
    scope = deepcopy(contract)
    scope["project"].pop("assurance", None)
    return cc.contract_sha256(scope)


def risk_factors(contract, objective):
    """Use supplied facts as well as the proposed scope to identify review needs."""
    rows = cc.required_criteria(contract)
    authority = contract.get("authority", {})
    risks = []
    if authority.get("external_actions") or authority.get("destructive_actions"):
        risks.append("explicit consequential authority")
    if any(r["target"]["platform"] != "any" or r["target"].get("capability") not in
           (None, "cli", "local", "local_command", "component") for r in rows):
        risks.append("specific platform acceptance")
    if len(contract.get("roadmap", contract.get("requirements", []))) > 1 or (
            "roadmap" in contract and any(r["checkpoint"] == "final" for r in rows)):
        risks.append("dependent or delayed acceptance")
    if len(rows) >= 5 or contract.get("prerequisites"):
        risks.append("multiple obligations or prerequisites")
    text = " ".join(map(str, (objective, contract["objective"], contract.get("constraints", []),
                              [r["expected"] for r in rows],
                              [o["outcome"] for o in cc.requirements(contract)])))
    for label, pattern in (
        ("data evolution or persistence", r"migration|databases?|durable|persist\w*|restore"),
        ("authority or sensitive behavior", r"permissions?|authorization|authentication|consent|security|destructive|privacy"),
        ("interacting components", r"apis?|services?|frontend|integration|microservices?|concurren\w*"),
        ("external effects", r"deploy\w*|publish\w*|external"),
        ("quality constraints", r"performance|latency|compatibility|reliability"),
    ):
        if re.search(r"\b(?:" + pattern + r")\b", text, re.I):
            risks.append(label)
    return risks


def source_text(row):
    raw = Path(row["path"]).read_bytes()
    if hashlib.sha256(raw).hexdigest() != row["sha256"]:
        raise ValueError("Intake source changed")
    return raw.decode("utf-8-sig", errors="replace")


def request_messages(contract):
    """Use the same hash-checked owner text and corrections in every department."""
    return [{"purpose": row["purpose"], "text": source_text(row)}
            for row in contract["context"] if row["kind"] == "request"]


def source_entries(state, fixed):
    entries = []
    for row in state["context"]:
        text = source_text(row)
        entries.append({"source_ref_or_request_excerpt": "source-" + str(len(entries) + 1), "path": row["path"],
                        "sha256": row["sha256"], "kind": row["kind"],
                        "description": row["purpose"], "text": text})
    if not any(row["kind"] == "request" for row in entries):
        entries.append({"source_ref_or_request_excerpt": "user-objective", "kind": "request",
                        "description": "Original request", "text": state.get("objective", "") + str(state["conversation"])})
    entries.extend({"source_ref_or_request_excerpt": "matrix:" + row["id"], "description": row["text"],
                    "kind": "matrix"} for row in fixed)
    return entries


def validate_coverage(record, contract, entries):
    if record.get("schema_version") != 1 or record.get("scope_digest") != scope_digest(contract):
        raise ValueError("Intake coverage scope mismatch")
    outcomes = {o["id"] for o in cc.requirements(contract)}
    criteria = {r["id"]: r["outcome_id"] for r in cc.required_criteria(contract)}
    expected = {r["source_ref_or_request_excerpt"] for r in entries}
    seen = set()
    for row in record["entries"]:
        ref = row["source_ref_or_request_excerpt"]
        if ref not in expected or ref in seen:
            raise ValueError("Unknown or duplicate intake coverage source")
        seen.add(ref)
        os, cs = set(row["outcome_ids"]), set(row["criterion_ids"])
        if not os <= outcomes or not cs <= criteria.keys() or any(criteria[c] not in os for c in cs):
            raise ValueError("Intake coverage references unknown or unrelated scope")
        if ref.startswith("matrix:") and not any(criteria[c] == ref[7:] for c in cs):
            raise ValueError("Matrix row must cover its own outcome: " + ref)
        if row["disposition"] != "covered" or not os or not cs or not row["justification"].strip():
            raise ValueError("Intake coverage needs resolved, justified outcome and criterion mapping")
    if seen != expected:
        raise ValueError("Intake coverage omitted source evidence")
    return record


SPEC = """Define what the user must be able to do and observe. Respect the verified sources,
latest corrections, prescribed values, IDs, constraints, targets and failure controls.
Infer a useful first product for open requests. Record reversible assumptions. Leave design,
work organization and test selection to Engineering and QA. Avoid invented requirements.
Cite sources by purpose in prose. Use temporary references only in structured identity fields.
Supervisor alone enforces the one-time onboarding approval before dispatch. Omit that
process from the deliverable, constraints, prerequisites and tests. Preserve explicit
planning-only restrictions and any additional permissions or resources the work requires.
Never infer external or destructive permission. Ask only for essential unresolved decisions.
Use distinct requirement and criterion IDs. Scope prerequisites to IDs or [] for the project.
Keep connected journeys intact. Preserve the general rule over the full input domain,
all requested examples, boundaries and failure behavior. A range describes valid inputs.
Do not introduce exhaustive enumeration, test counts or test procedures. Leave the choice
of discriminating observations to QA. Preserve any explicit owner testing requirements.
One CLI criterion must fit one measured scenario. Sessions cannot be pooled. Allow at
most 32 stateless examples including controls. Split mandatory independent cases across
criteria if necessary. Report unavoidable gaps without dropping obligations.
Require observations that rule out a no-op.
"""

WINDOWS_BUDGET = """Each Windows desktop criterion starts clean with one free automatic launch.
Budget 24 steps including at most 19 inputs. Count setup, focus, keys and each visible reading
including verification of entered values. Each restart or account switch costs exit and launch
plus readings in the new session. Read each session. Switches count transitions, never extra cost.
The paired desktop guest observes process exit and its own launcher, not a shell prompt.
For direct closure require the live window, exit action, disappearance and process exit.
Do not add a console or intervening actions unless requested. Flag any unsupported explicit
requirement. Required final closure costs exit and a launcher reading. Avoid unrelated teardown. Separate
independent initial states and invalid input classes with their feedback and data invariants.
Keep each required continuous sequence together. Estimates are not acceptance requirements.
"""


class InvalidReview(ValueError):
    """The reviewer response cannot authorize publication or a scope change."""


class Revision(ValueError):
    def __init__(self, findings, contract, stalled):
        self.history = {"findings": findings, "previous_contract": contract,
                        "previous_scope_digest": scope_digest(contract)}
        self.stalled = stalled
        issues = [f"{f['id']} {f['criterion_id']}: {f['reason']}. Next: {f['action']}"
                  for f in findings if f["status"] in BLOCKING]
        super().__init__(("No review progress. " if stalled else "Contract correction required. ") + " | ".join(issues))


BLOCKING = {"defect", "reopened"}


def record(**properties):
    return {"type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False}


def array(item):
    return {"type": "array", "items": item}


TEXT = {"type": "string", "minLength": 1}
FINDING = record(id=TEXT, criterion_id=TEXT, target_key=TEXT, invariant=TEXT, reason=TEXT, action=TEXT,
                 status={"enum": ["defect", "decision", "deferred", "advice", "onboarding", "resolved", "reopened"]})
# Behavioral constraints only. QA chooses methods and assertions on the built candidate.
BEHAVIOR = record(criterion_id=TEXT, requires_change={"type": "boolean"},
                  independent_trace={"type": "boolean"}, literals=array(TEXT))
# Optional on protected plans so earlier reviews retain their original obligations.
BEHAVIOR["properties"]["direct_exit"] = {"type": "boolean"}
COVERAGE = record(source_ref_or_request_excerpt=TEXT, outcome_ids=array(TEXT),
                  criterion_ids=array(TEXT), disposition={"enum": ["covered"]}, justification=TEXT)
REVIEW = record(scope_digest=TEXT, findings=array(FINDING), coverage=array(COVERAGE), criteria=array(BEHAVIOR))


def allowed_statuses(previous=None):
    """Use the same transitions in the reviewer response schema and admission check."""
    if previous is None:
        return ["defect", "decision", "deferred", "advice", "onboarding"]
    if previous in BLOCKING:
        return ["resolved", "defect", "decision"]
    if previous == "deferred":
        return ["deferred"]
    return [previous, "reopened"]


def assumption_finding(finding):
    return bool(re.search(r"\bassumptions?\b", finding["reason"] + " " + finding["action"], re.I))
def _summarize_defects(findings, questions, contract, previous, unchanged):
    defects = [f for f in findings if f["status"] in BLOCKING]
    if questions and not defects:
        for f in questions:
            contract["unknowns"].append(
                {
                    "owner": "operator",
                    "description": f["action"],
                    "consequential": True,
                    "applies_to": [f["criterion_id"]],
                }
            )
        return False
    if defects:
        stalled = all(
            f["id"] in previous and previous[f["id"]]["status"] in BLOCKING and unchanged(f["criterion_id"])
            for f in defects
        )
        raise Revision(findings, contract, stalled)
    return True


def assess(result, contract, history):
    cc._validate(result, REVIEW)
    if result["scope_digest"] != scope_digest(contract):
        raise InvalidReview("Independent review scope mismatch")
    rows = {r["id"]: r for r in cc.required_criteria(contract)}
    if history and (history["previous_scope_digest"] != scope_digest(history["previous_contract"])
                    or history["revised_scope_digest"] != result["scope_digest"]):
        raise InvalidReview("Stale revision history")
    previous = {f["id"]: f for f in history["findings"]} if history else {}
    def outcomes(scope):
        return {o["id"]: o for o in cc.requirements(scope)}
    before = outcomes(history["previous_contract"]) if history else {}
    current = outcomes(contract)
    def unchanged(cid, finding=None):
        oid = rows[cid]["outcome_id"]
        if finding and assumption_finding(finding):
            old = history["previous_contract"].get("assumptions", [])
            new = contract.get("assumptions", [])
            for change in history.get("assumption_changes", []):
                index = change["index"]
                if (change["finding"] == finding["id"] and 0 <= index < len(old) == len(new)
                        and old[index] != new[index]):
                    return False
        if finding and not re.search(r"prerequisite|applies_to", finding["action"] + " " + finding["reason"], re.I):
            return before.get(oid) == current[oid]
        def relevant(scope):
            return [p for p in scope.get("prerequisites", [])
                    if not p["applies_to"] or {cid,oid}.intersection(p["applies_to"])]
        return before.get(oid) == current[oid] and relevant(history["previous_contract"]) == relevant(contract)
    seen, identities = set(), set()
    findings = result["findings"]

    def validate_status():
        if key in seen or (status in BLOCKING and identity in identities):
            raise InvalidReview("Duplicate finding " + key)
        seen.add(key)
        if status in BLOCKING:
            identities.add(identity)
        if not row or row["target_key"] != f["target_key"]:
            raise InvalidReview("Unknown criterion or target for " + key)
        if status == "decision" and (not f["action"].strip().endswith("?") or not f["action"].strip(" ?")):
            raise InvalidReview("Missing specific owner question: " + key)

    def check_blocking_transition():
        if old["status"] in BLOCKING:
            if status == "resolved" and (unchanged(cid, old) or f["reason"] == old["reason"]):
                raise InvalidReview("Explain the changed obligation resolving " + key)
        elif status == "reopened":
            if f["reason"].strip().casefold() == old["reason"].strip().casefold():
                raise InvalidReview("Reopening requires new evidence and a counterexample: " + key)

    for f in findings:
        key, cid, status = f["id"], f["criterion_id"], f["status"]
        row = rows.get(cid)
        identity = (cid, f["target_key"], " ".join(f["invariant"].casefold().split()))
        validate_status()
        old = previous.get(key)
        if not old:
            if status not in allowed_statuses():
                raise InvalidReview("Unknown prior finding: " + key)
            continue
        if old["criterion_id"] != cid or old["target_key"] != f["target_key"]:
            raise InvalidReview("Changed finding identity: " + key)
        if status not in allowed_statuses(old["status"]):
            if old["status"] in BLOCKING:
                raise InvalidReview("A defect needs independent resolution: " + key)
            raise InvalidReview("Retain prior disposition or reopen with evidence: " + key)
        check_blocking_transition()
        # Keep the original obligation even if the reviewer paraphrased it.
        f["invariant"] = old["invariant"]
    missing = previous.keys() - seen
    if missing:
        raise InvalidReview("Missing independent disposition for " + ", ".join(sorted(missing)))
    questions = [f for f in findings if f["status"] == "decision"]
    return _summarize_defects(findings, questions, contract, previous, unchanged)


def prepare(directory, contract, state, fixed, settings_root, *, findings=None, package=None):
    """Only a validated contract defect goes back to the drafter."""
    from supervisor import functional_qa
    from supervisor.project_intake import immutable
    entries = package["entries"] if package else source_entries(state, fixed)
    risks = risk_factors(contract, state["objective"] + " " + str(state["conversation"]) +
                         " " + " ".join(e.get("text", "") for e in entries if e["kind"] != "discovery"))
    if state.get("mode") == "existing":
        risks.append("existing source and behavior")
    if fixed:
        risks.append("authoritative acceptance matrix")
    if package and package["payload"].get("previously_assessed"):
        risks.append("previously reviewed scope")
    if package and contract["project"].get("qa_policy") == "verification_required":
        from supervisor import acceptance_planning
        checks = acceptance_planning.assess(Path(directory).parents[2], contract, bool(state.get("runtime_profile")))
        package["payload"]["observation_preflight"] = checks
        if any("gap" in c or "check_overlap_with" in c for c in checks.values()):
            risks.append("observer limits or overlapping scenarios")
    if contract["project"].get("qa_policy") == "verification_required":
        # Independent coverage and measured review apply even to a single CLI outcome.
        if not risks:
            risks.append("independent verification required")
    elif not risks and not findings:
        return contract
    digest = scope_digest(contract)
    immutable(directory / "assurance-drafts" / digest / "contract.json", governance.canonical(contract))
    try:
        result = functional_qa.prepare_intake(contract, digest, entries, settings_root, findings=findings, package=package)
        raw_review = governance.canonical(result)
    except (TypeError, ValueError) as exc:
        raise InvalidReview("Independent review response unavailable: " + str(exc)) from exc
    review_id = hashlib.sha256(raw_review).hexdigest()
    immutable(directory / "assurance-reviews" / (review_id + ".json"), raw_review)
    try:
        result = deepcopy(result)
        if not assess(result, contract, findings):
            return cc.validate_contract(contract)
        coverage = validate_coverage({"schema_version": 1, "scope_digest": digest,
            "entries": result["coverage"], "review_sha256": review_id,
            "findings": result["findings"]}, contract, entries)
        oracle = behavior_plan(contract, digest, result, entries)
        if package and package["payload"].get("observation_preflight"):
            oracle["observation_preflight"] = package["payload"]["observation_preflight"]
            rows = {r["id"]: r for r in cc.required_criteria(contract)}
            for plan in oracle["criteria"]:
                cid = plan["criterion_id"]
                if absent := acceptance_planning.initial_absences(rows[cid], plan["literals"]):
                    plan["initially_absent"] = absent
                if plan["independent_trace"] and not functional_qa._browser_request_trace(plan):
                    oracle["observation_preflight"][cid]["trace"] = "Requires independent instrumentation"
    except Revision as revision:
        revision.history["review_sha256"] = review_id
        raise
    except InvalidReview:
        raise
    except (KeyError, TypeError, ValueError) as exc:
        raise InvalidReview("Invalid independent review. Correct the review response: " + str(exc)) from exc
    refs = {}
    for name, record_data in (("coverage", coverage), ("oracle", oracle)):
        raw = governance.canonical(record_data)
        path = directory / "assurance" / digest / review_id / (name + ".json")
        immutable(path, raw)
        refs[name + "_ref"] = {"path": str(path), "sha256": hashlib.sha256(raw).hexdigest()}
    contract["project"]["assurance"] = {"risk_factors": risks or ["prior independent findings"], **refs}
    return cc.validate_contract(contract)


def verify(contract):
    assurance = contract["project"].get("assurance")
    if not assurance:
        return
    for key in ("coverage_ref", "oracle_ref"):
        if key in assurance:
            ref = assurance[key]
            if hashlib.sha256(Path(ref["path"]).read_bytes()).hexdigest() != ref["sha256"]:
                raise ValueError("Intake assurance evidence changed")
    if assurance.get("oracle_ref"):
        from supervisor import functional_qa
        return functional_qa.validate_intake_oracle(
            contract, scope_digest(contract), cc.read_json(assurance["oracle_ref"]["path"]))


def validate_transition(item, target):
    if item.get("direct_exit") and (item["requires_change"] or target["platform"] != "windows"
                                    or target.get("capability") != "native"):
        raise InvalidReview("Direct closure needs a dedicated Windows desktop criterion")


def behavior_plan(contract, digest, result, entries):
    """Bind every criterion and deferred product invariant. Onboarding stays in the review."""
    rows = {r["id"]: r for r in cc.required_criteria(contract)}
    criteria = []
    instructions = [e.get("text", e["description"]) for e in entries if e["kind"] != "discovery"]
    for item in result["criteria"]:
        cid = item["criterion_id"]
        row = rows.pop(cid, None)
        if not row:
            raise InvalidReview("Duplicate or unknown behavior: " + cid)
        validate_transition(item, row["target"])
        # An example calculated for a scenario is still part of the full observation.
        # Only verbatim owner text can impose an additional exact-output constraint.
        literals = [text for text in dict.fromkeys(item["literals"])
                    if any(text in source for source in instructions)]
        for text in literals:
            if text not in row["expected"]:
                raise InvalidReview("Prescribed output missing from this criterion " + cid
                                    + ": " + json.dumps(text[:160]))
        observations = [{"id": "criterion:" + cid, "description": row["expected"]}]
        observations.extend({"id": "finding:" + f["id"], "description": f["invariant"]}
                            for f in result["findings"] if f["status"] == "deferred" and f["criterion_id"] == cid)
        criteria.append(dict(item, literals=literals, target_key=row["target_key"], expected_sha256=governance.digest(row),
                             sprint_id=row["sprint_id"], checkpoint=row["checkpoint"], owner="qa",
                             defer_until=row.get("defer_until"), required_observations=observations))
    if rows:
        raise InvalidReview("Missing QA coverage for " + ", ".join(rows))
    return {"schema_version": 3, "scope_digest": digest, "criteria": criteria}
