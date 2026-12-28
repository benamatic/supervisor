"""Risk-directed intake coverage, bound to the exact proposed scope."""
from copy import deepcopy
import hashlib
from pathlib import Path

from supervisor import governance, project_contract as cc


def scope_digest(contract):
    scope = deepcopy(contract)
    scope["project"].pop("assurance", None)
    return cc.contract_sha256(scope)


def risk_factors(contract, objective):
    """Use supplied facts as well as the proposed scope to identify review needs."""
    text = (objective + " " + str(contract["objective"]) + " " +
            str(contract.get("constraints", []))).lower()
    risks = []
    groups = (
        ("data evolution or persistence", ("migration", "database", "durable", "persist", "restore")),
        ("permissions or security", ("permission", "authorization", "authentication", "multi-actor")),
        ("interacting components", ("api", "service", "frontend", "integration", "microservice")),
        ("delivery or external effects", ("deploy", "install", "publish", "external")),
        ("consequential quality constraints", ("security", "performance", "latency", "compatibility")),
    )
    for label, words in groups:
        if any(word in text for word in words):
            risks.append(label)
    if len(contract["roadmap"]) >= 3:
        risks.append("dependent multi-sprint work")
    if any(row["target"]["platform"] != "any" for row in cc.required_criteria(contract)):
        risks.append("specific platform acceptance")
    # A single ordinary CLI/install mention does not warrant another review.
    return risks if len(risks) >= 2 or "specific platform acceptance" in risks else []


def source_entries(state, fixed):
    entries = []
    for row in state["context"]:
        if row["kind"] == "discovery":
            continue
        raw = Path(row["path"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != row["sha256"]:
            raise ValueError("Intake source changed")
        text = raw.decode("utf-8-sig", errors="replace")
        entries.append({"source_ref_or_request_excerpt": "source-" + str(len(entries) + 1), "path": row["path"],
                        "sha256": row["sha256"], "kind": row["kind"],
                        "description": row["purpose"], "text": text})
    if not any(row["kind"] == "request" for row in entries):
        entries.append({"source_ref_or_request_excerpt": "user-objective", "kind": "request",
                        "description": state["objective"], "text": str(state["conversation"])})
    entries.extend({"source_ref_or_request_excerpt": row["id"], "description": row["text"],
                    "kind": "matrix"} for row in fixed)
    return entries


def validate_coverage(record, contract, entries):
    if record.get("schema_version") != 1 or record.get("scope_digest") != scope_digest(contract):
        raise ValueError("Intake coverage scope mismatch")
    outcomes = {o["id"] for s in contract["roadmap"] for o in s["outcomes"]}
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
        if row["disposition"] != "covered" or not os or not cs or not row["justification"].strip():
            raise ValueError("Intake coverage needs resolved, justified outcome and criterion mapping")
    if seen != expected:
        raise ValueError("Intake coverage omitted source evidence")
    return record


def prepare(directory, contract, state, fixed, settings_root, *, findings=None):
    """Prepare independent expectations before publishing the exact review."""
    from supervisor import functional_qa
    entries = source_entries(state, fixed)
    risks = risk_factors(contract, state["objective"] + " " + str(state["conversation"]) +
                         " " + " ".join(e.get("text", "") for e in entries))
    if not risks:
        return contract
    digest = scope_digest(contract)
    result = functional_qa.prepare_intake(contract, digest, entries, settings_root, findings=findings)
    raw_review = governance.canonical(result)
    review_path = directory / "assurance-reviews" / (hashlib.sha256(raw_review).hexdigest() + ".json")
    from supervisor.project_intake import immutable
    immutable(review_path, raw_review)
    if result.get("concerns"):
        concerns = [item if isinstance(item, str) else governance.canonical(item).decode("utf-8")
                    for item in result["concerns"]]
        raise ValueError("Independent intake review requires correction: " + "; ".join(concerns))
    coverage = validate_coverage(result["coverage"], contract, entries)
    oracle = result["oracle"]
    functional_qa.validate_intake_oracle(contract, digest, oracle)
    refs = {}
    for name, record in (("coverage", coverage), ("oracle", oracle)):
        raw = governance.canonical(record)
        path = directory / "assurance" / digest / (name + ".json")
        from supervisor.project_intake import immutable
        immutable(path, raw)
        refs[name + "_ref"] = {"path": str(path), "sha256": hashlib.sha256(raw).hexdigest()}
    contract["project"]["assurance"] = {"risk_factors": risks, **refs}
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
        functional_qa.validate_intake_oracle(contract, scope_digest(contract),
                                             cc.read_json(assurance["oracle_ref"]["path"]))
