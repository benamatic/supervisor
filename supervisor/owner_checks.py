"""Owner acceptance of disclosed final QA gaps on a verified local delivery."""
from pathlib import Path
from supervisor import governance, project_contract, sprint_state
from supervisor.sprint_runtime import approved_guest_job_ids, file_ref


def eligible(reader, row):
    from supervisor.functional_qa import _approved_catalogue, _approved_target
    cfg = getattr(reader, "config", {})
    if approved_guest_job_ids(cfg, row) is not None:
        return False
    return not any(row["id"] in check["requirements"] and _approved_target(row, check)
                   for check in _approved_catalogue(cfg).values())


def receipt(state, row, ledger, at):
    return dict(method="OWNER CHECKED", project_id=state["project_id"], approval=state["approval_ref"],
                contract_sha256=state["contract_sha256"], candidate=state["checkpoint"],
                criterion_id=row["id"], target_key=row["target_key"], expected_sha256=governance.digest(row),
                qa_report=ledger["records"][-1], checked_at=at)


def valid(state, ledger, row, candidate, reader):
    from supervisor.completion import _current_gap
    try:
        if not eligible(reader, row) or not _current_gap(state, ledger, row, candidate, reader):
            return False
        ref = ledger["current_evidence"]
        record = reader.read_ref(ref)
        return (record == receipt(state, row, ledger, record["checked_at"])
                and Path(ref["path"]).name == governance.digest(record) + ".json"
                and Path(ref["path"]).parent == Path(reader.profile["state_dir"]).resolve() / "owner-checks")
    except (KeyError, IndexError, TypeError, ValueError, OSError, AttributeError):
        return False


def _requested(data, progress):
    if set(data) != {"completion", "criterion_id", "target_key"}:
        raise ValueError("Choose one remaining criterion and target")
    if progress.get("status") != "delivered" or not progress.get("completion"):
        raise ValueError("A verified local delivery with remaining QA checks is required")
    if progress["historical_completion"]["sha256"] != data["completion"]:
        raise ValueError("Delivery changed. Refresh and test the current build.")
    for item in progress["completion"]["criteria"]:
        if (item["criterion_id"], item["target_key"]) == (data["criterion_id"], data["target_key"]):
            if item["status"] == "unverified":
                return
    raise ValueError("Only an unverified QA gap can be owner checked")


def record(profile, data):
    from supervisor import completion, sprint_loop
    root = Path(profile["state_dir"]).resolve()
    agency = sprint_loop.agency_module()
    try:
        with agency.ownership(profile, root):
            path = root / "state.json"
            state = sprint_state.load(path)
            _requested(data, completion.project_status(profile, state))
            contract, _ = sprint_loop.profile_inputs(profile)
            row = next(r for r in project_contract.required_criteria(contract)
                       if (r["id"], r["target_key"]) == (data["criterion_id"], data["target_key"]))
            ledger = state["criteria"][project_contract.criterion_key(row)]
            if not eligible(completion.ProfileEvidenceReader(profile, contract), row):
                raise ValueError("This check requires independent evidence")
            evidence = receipt(state, row, ledger, governance.utc())
            target = root / "owner-checks" / (governance.digest(evidence) + ".json")
            governance.atomic(target, evidence)
            ledger.update(status="owner_checked", current_evidence=file_ref(target))
            state.update(status="idle", completion=None)
            result = sprint_loop._final_evaluate(profile, contract, state, path, accepting_owner=True)
            return {"state":result["status"], "criterion":row["id"], "status":"OWNER CHECKED"}
    except agency.AgencyError as exc:
        raise ValueError("Wait for Supervisor to finish before recording acceptance") from exc
