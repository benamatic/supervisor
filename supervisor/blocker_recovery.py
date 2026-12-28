"""Independent QA assistance only. Supervisor owns all product repair decisions."""
from copy import deepcopy
from contextlib import contextmanager
from pathlib import Path
import os
import re

from supervisor import department_prompts
from supervisor import governance, project_contract

READ_ONLY = {"inspect_diagnostics", "probe_runtime", "probe_provider", "diagnostic_observe"}
CORRECTIVE = {"prepare_runtime", "repair_test_fixture", "recover_owned_resource",
              "choose_observation_method"}
ALLOWED_ACTIONS = READ_ONLY | CORRECTIVE
MAX_ATTEMPTS = 2
MAX_RETRIES = 2
MAX_SECONDS = 900
MAX_CORRECTIONS = 3
_HEADER = ("schema_version", "assignment_id", "project_id", "contract_sha256",
           "sprint_id", "operation_id", "candidate_manifest_sha256")


def correction_count(actions):
    """Read-only diagnostics do not spend the corrective action allowance."""
    return sum(action["operation"] in CORRECTIVE for action in actions)


def user_request(blocker, contract_sha256, checkpoint_manifest_sha256, details, affected_outcome_ids):
    """Bind a nonsecret operator question to the exact stopped operation."""
    _object(details, ("requested_input", "expected_impact"), ("options",))
    for key in ("requested_input", "expected_impact"):
        _text(details[key])
    if (not isinstance(affected_outcome_ids, list) or not affected_outcome_ids
            or any(not isinstance(item, str) or not item.strip() for item in affected_outcome_ids)
            or len(set(affected_outcome_ids)) != len(affected_outcome_ids)):
        raise ValueError("Operator request requires affected original outcomes")
    if "options" in details:
        if not isinstance(details["options"], list) or not details["options"]:
            raise ValueError("Operator options must be a nonempty list")
        for option in details["options"]:
            _text(option)
    payload = {
        "blocker_id": blocker["id"], "contract_sha256": contract_sha256,
        "operation_id": blocker["blocked_operation"]["operation_id"],
        "checkpoint_manifest_sha256": checkpoint_manifest_sha256,
        "candidate_manifest_sha256": (blocker.get("candidate") or {}).get("manifest_sha256"),
        "affected_outcome_ids": deepcopy(affected_outcome_ids),
        "reason": blocker["reason"], **deepcopy(details),
    }
    return {"request_id": governance.digest(payload), **payload}


def validate_user_response(request, response):
    """Check identity only. The controller authenticates and journals the response."""
    keys = ("request_id", "blocker_id", "contract_sha256", "operation_id",
            "checkpoint_manifest_sha256", "candidate_manifest_sha256")
    _object(response, (*keys, "response_id", "answer_or_resource_ref"))
    if governance.digest({k: v for k, v in request.items() if k != "request_id"}) != request["request_id"]:
        raise ValueError("Operator request identity changed")
    if any(response[key] != request[key] for key in keys):
        raise ValueError("Operator response does not match the current blocked operation")
    _text(response["response_id"])
    _text(response["answer_or_resource_ref"])
    return governance.digest(response)


def assists_qa(blocker):
    """Reject non-QA work, including a historical redesign stop recorded against a QA attempt."""
    return bool(blocker and blocker.get("department") == "qa"
                and blocker.get("blocked_operation", {}).get("kind") == "qa"
                and blocker.get("category") == "runtime"
                and not blocker.get("reason", "").startswith("Redesign remains ineffective"))


def eligible(blocker, *, boundary_released, enabled=True, manual=False):
    """A disabled/exhausted/unresolved block stays stopped unless readiness changes."""
    if not assists_qa(blocker) or not boundary_released or not enabled or not blocker.get("recovery_enabled", True):
        return False
    attempts = blocker.get("attempts", [])
    if len(attempts) >= MAX_ATTEMPTS or blocker.get("retry_count", 0) >= MAX_RETRIES:
        return False
    if attempts and attempts[-1].get("status") in ("unresolved", "needs_user") and not manual:
        return False
    return True


def make_assignment(contract, binding, binding_ref, context):
    contract = project_contract.validate_contract(contract)
    header = project_contract.assignment_header(binding, binding_ref)
    if header["department"] != "recovery" or header["purpose"] != "recovery":
        raise ValueError("Recovery needs a recovery department binding")
    if header["contract_sha256"] != project_contract.contract_sha256(contract):
        raise ValueError("Recovery contract mismatch")
    if binding["authority_sha256"] != governance.digest(contract["authority"]):
        raise ValueError("Recovery authority mismatch")
    blocker = deepcopy(context["blocker"])
    if not eligible(blocker, boundary_released=context.get("boundary_released", False),
                    enabled=context.get("recovery_enabled", True),
                    manual=context.get("verified_manual_condition", False)):
        raise ValueError("Blocked operation is not eligible for automatic recovery")
    if header["sprint_id"] != blocker["original_sprint_id"]:
        raise ValueError("Recovery sprint mismatch")
    blocked_candidate = blocker.get("candidate") or {}
    if header["candidate_manifest_sha256"] != blocked_candidate.get("manifest_sha256"):
        raise ValueError("Recovery candidate mismatch")
    scope = deepcopy(context["scope"])
    for grant in scope["allowed_actions"]:
        if grant.get("operation") not in ALLOWED_ACTIONS or not grant.get("target"):
            raise ValueError("Unsupported recovery capability")
    scope.setdefault("provider_refs", [])
    limits = context.get("limits", {})
    limits = {
        "seconds": min(limits.get("seconds", MAX_SECONDS), MAX_SECONDS),
        "action_limit": min(limits.get("action_limit", MAX_CORRECTIONS), MAX_CORRECTIONS),
        "attempts_remaining": MAX_ATTEMPTS - len(blocker.get("attempts", [])),
    }
    if any(type(value) is not int or value < 1 for value in limits.values()):
        raise ValueError("Invalid recovery limits")
    assignment = {
        **header, "blocker": blocker,
        "project": {"id": binding["project_id"], "contract_ref": context["contract_ref"],
                    "context_refs": deepcopy(contract["context"]) + deepcopy(context.get("context_refs", []))},
        "scope": scope, "history": deepcopy(context.get("history", [])),
        "knowledge_refs": deepcopy(context.get("knowledge_refs", [])), "limits": limits,
    }
    return project_contract.validate_message("blocker_recovery_assignment", assignment)


def _binding(assignment, result):
    for key in _HEADER:
        if result.get(key) != assignment[key]:
            raise ValueError(f"Recovery binding mismatch: {key}")


def _refs(refs, assignment, runtime):
    if not isinstance(refs, list):
        raise ValueError("Recovery evidence references must be a list")
    for ref in refs:
        if (not isinstance(ref, dict) or set(ref) != {"path", "sha256"}
                or not isinstance(ref["path"], str) or not ref["path"]
                or not isinstance(ref["sha256"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", ref["sha256"])
                or not runtime.verify_evidence(ref, assignment)):
            raise ValueError("Unverified recovery evidence")


def _object(value, required, optional=()):
    if not isinstance(value, dict) or not set(required) <= value.keys() or value.keys() - set(required) - set(optional):
        raise ValueError("Invalid recovery report fields")


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Recovery report requires concrete text")


def _grant(assignment, operation, target):
    if operation not in ALLOWED_ACTIONS or {"operation": operation, "target": target} not in assignment["scope"]["allowed_actions"]:
        raise ValueError("Recovery action outside approved scope")


def dispatch_action(assignment, request, runtime):
    """Validate a capability request before trusted runtime claims and executes it.

    Runtime must atomically reserve the action ID, correction budget and normalized
    remedy identity on the actual operation. Its receipt is immutable; the adapter
    never executes shell commands or edits provider/product state directly.
    """
    project_contract.validate_message("recovery_action_request", request)
    _binding(assignment, request)
    _grant(assignment, request["operation"], request["target"])
    _refs(request["evidence_refs"], assignment, runtime)
    return runtime.execute_recovery_action(deepcopy(request), assignment)


def validate_readiness(assignment, result, runtime):
    """Validate report and ask trusted runtime to verify the actual prerequisite."""
    project_contract.validate_message("blocker_recovery_assignment", assignment)
    project_contract.validate_message("blocker_recovery_result", result)
    _binding(assignment, result)
    diagnosis = result["diagnosis"]
    _object(diagnosis, ("category", "cause", "evidence_refs"), ("hypothesis",))
    _text(diagnosis["category"])
    _text(diagnosis["cause"])
    _refs(diagnosis["evidence_refs"], assignment, runtime)
    actions = result["actions"]
    for action in actions:
        _object(action, ("operation", "target", "observed", "result", "evidence_refs"))
        _grant(assignment, action["operation"], action["target"])
        _text(action["observed"])
        if action["result"] not in ("passed", "failed", "blocked") or not action["evidence_refs"]:
            raise ValueError("Action lacks measured disposition")
        _refs(action["evidence_refs"], assignment, runtime)
    if correction_count(actions) > assignment["limits"]["action_limit"]:
        raise ValueError("Recovery correction budget exceeded")
    if not runtime.verify_recovery_actions(assignment, actions):
        raise ValueError("Recovery action reports do not match trusted receipts")
    for row in result["readiness"]:
        _object(row, ("prerequisite", "check", "expected", "observed", "evidence_refs"))
        for key in ("prerequisite", "check", "expected", "observed"):
            _text(row[key])
        _refs(row["evidence_refs"], assignment, runtime)
    required = {"retry_ready": "retry", "unresolved": "remaining", "needs_user": "user_request"}
    field = required[result["status"]]
    if field not in result or any(key in result for key in required.values() if key != field):
        raise ValueError("Recovery status and conditional details conflict")
    if "underlying_defect" in result:
        defect = result["underlying_defect"]
        _object(defect, ("component", "reproduction", "evidence_refs"), ("proposed_fix",))
        _refs(defect["evidence_refs"], assignment, runtime)
    if field == "retry":
        retry = result[field]
        _object(retry, ("operation_id", "blocked_assignment_id", "candidate_manifest_sha256", "criterion_keys"),
                ("method_override",))
        blocker = assignment["blocker"]
        expected = {
            "operation_id": blocker["blocked_operation"]["operation_id"],
            "blocked_assignment_id": blocker["assignment_id"],
            "candidate_manifest_sha256": assignment["candidate_manifest_sha256"],
            "criterion_keys": blocker["criterion_keys"],
        }
        if any(retry[key] != value for key, value in expected.items()):
            raise ValueError("Recovery retry changed frozen original operation")
        if not result["readiness"] or not all(row["evidence_refs"] for row in result["readiness"]):
            raise ValueError("Recovery retry lacks measured readiness")
        if not runtime.verify_readiness(assignment, result):
            raise ValueError("Actual prerequisite or ownership is not ready for retry")
        return True
    if field == "remaining":
        remaining = result[field]
        _object(remaining, ("reason", "prerequisite", "evidence_refs"))
        _text(remaining["reason"])
        _text(remaining["prerequisite"])
        _refs(remaining["evidence_refs"], assignment, runtime)
    else:
        request = result[field]
        _object(request, ("kind", "description", "reason"))
        if request["kind"] not in ("permission", "credential_ref", "resource", "decision", "input"):
            raise ValueError("Unknown manual resolution type")
        _text(request["description"])
        _text(request["reason"])
    return False


def execute(assignment, runtime):
    """Invoke one bounded recovery department, returning its unchanged result."""
    prompt = department_prompts.for_call(runtime, "blocker_recovery_result")
    project_contract.validate_message("blocker_recovery_assignment", assignment)
    result = runtime.invoke("recovery", "blocker_recovery_result", prompt, assignment)
    ready = validate_readiness(assignment, result, runtime)
    return {"result": result, "retry_ready": ready}


def knowledge_path(installation_root=None):
    root = Path(installation_root) if installation_root else (
        Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share")) / "Supervisor"
    )
    return root / "recovery" / "recovery-knowledge.jsonl"


def compatible_knowledge(records, fingerprint):
    fields = ("signature", "capability", "supervisor_version", "platform",
              "provider_fingerprint", "toolchain_fingerprint", "project_constraints_sha256")
    return [record for record in records
            if record["outcome"] == "verified"
            and all(record[field] == fingerprint.get(field) for field in fields)]


def _read_records(path, *, quarantine):
    import json
    from supervisor.project_contract import unique_object
    if not path.exists():
        return []
    data = path.read_bytes()
    records = []
    lines = data.splitlines(keepends=True)
    for index, line in enumerate(lines):
        if not line.endswith(b"\n"):
            if index != len(lines) - 1 or not quarantine:
                raise ValueError("Torn recovery knowledge record")
            quarantine_path = path.with_name(path.name + "." + governance.digest(line.hex())[:16] + ".torn")
            if not quarantine_path.exists():
                with quarantine_path.open("xb") as output:
                    output.write(line)
                    output.flush()
                    os.fsync(output.fileno())
            with path.open("r+b") as output:
                output.truncate(len(data) - len(line))
                output.flush()
                os.fsync(output.fileno())
            break
        record = json.loads(line, object_pairs_hook=unique_object)
        project_contract.validate_message("recovery_knowledge", record)
        if any(old["id"] == record["id"] for old in records):
            raise ValueError("Duplicate recovery knowledge record")
        records.append(record)
    return records


@contextmanager
def _knowledge_lock(path):
    """Independent installation-level advisory lock, released by the OS on exit."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if path.stat().st_size == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def load_knowledge(path):
    path = Path(path)
    if not path.exists():
        return []
    with _knowledge_lock(path.with_suffix(".lock")):
        return _read_records(path, quarantine=True)


def append_knowledge(path, record, *, verify_nonsecret, verified_retry=False):
    """Only core-admitted normal-operation success can promote a remedy."""
    path = Path(path)
    project_contract.validate_message("recovery_knowledge", record)
    if record["outcome"] == "verified" and (not verified_retry or not record.get("verified_at")):
        raise ValueError("Recovery knowledge requires admitted normal retry success")
    if not verify_nonsecret(record):
        raise ValueError("Recovery knowledge contains unreviewed sensitive content")
    path.parent.mkdir(parents=True, exist_ok=True)
    with _knowledge_lock(path.with_suffix(".lock")):
        records = _read_records(path, quarantine=True)
        prior = next((old for old in records if old["id"] == record["id"]), None)
        if prior is not None:
            if prior != record:
                raise ValueError("Conflicting immutable knowledge ID")
            return False
        with path.open("ab") as output:
            output.write(governance.canonical(record) + b"\n")
            output.flush()
            os.fsync(output.fileno())
    return True
