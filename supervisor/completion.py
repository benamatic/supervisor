"""Deterministic final acceptance and a read-only shared status projection."""
from copy import deepcopy
from pathlib import Path
import shlex

from supervisor import engineering_plan, governance, project_contract, sprint_state, owner_checks
from supervisor.observation_evidence import compatibility, verify_receipt
from supervisor.sprint_runtime import config, profile_inputs, snapshot_for, verified_ref


def _decision(status, reason, **details):
    return {"status": status, "reason": reason, **details}


def _validate_final_state(digest, state, approval, evidence_reader, live_candidate):
    if not (
        digest == state["contract_sha256"] == approval["contract_sha256"]
        and approval["project_id"] == state["project_id"]
    ):
        raise ValueError("Contract/approval/state binding mismatch")
    if evidence_reader.read_ref(state["approval_ref"]) != approval:
        raise ValueError("Approved receipt changed")
    if not live_candidate or live_candidate != state["checkpoint"]:
        raise ValueError("Live source is inconsistent with the accepted checkpoint")
    if state["active"] or state["reconciliation_required"]:
        raise ValueError("Active or unreconciled operation")


def _check_pending_operation(pending):
    if pending and pending["kind"] != "final_evaluate":
        raise ValueError("An ordinary operation is still pending")


def _ledger_changed(ledger, row):
    return (
        ledger["expected_sha256"] != governance.digest(row)
        or (row["sprint_id"] is not None and ledger["sprint_id"] != row["sprint_id"])
        or ledger["criterion_id"] != row["id"]
        or ledger["target_key"] != row["target_key"]
    )


def _failed_criteria(criteria, sid, state):
    return [
        _key(row)
        for row in criteria
        if state["criteria"][project_contract.criterion_key(row)]["sprint_id"] == sid
        and state["criteria"][project_contract.criterion_key(row)]["status"] == "failed"
    ]


def _missing_acceptance(ledger, sprint):
    return ledger["disposition"] != "accepted" or any(
        ledger["outcome_dispositions"].get(row["id"]) != "implemented" for row in sprint["outcomes"]
    )


def evaluate(contract, approval, state_snapshot, live_candidate, evidence_reader):
    """Evaluate the exact approved checkpoint without modifying any project state.

    live_candidate is an identity already checked by trusted runtime against the
    current source. The reader separately verifies actual pinned evidence bytes,
    runtime configuration, delivery location and external effect receipts.
    """
    state = state_snapshot
    try:
        contract = project_contract.validate_contract(contract)
        project_contract.validate_message("approval_receipt", approval)
        sprint_state.validate(state)
        digest = project_contract.contract_sha256(contract)
        _validate_final_state(digest, state, approval, evidence_reader, live_candidate)
        pending = state["pending_operation"]
        _check_pending_operation(pending)
        units = engineering_plan.roadmap(contract, state)
        if not units:
            return _decision("planning_required", "Engineering roadmap awaits adoption")
    except (ValueError, OSError, KeyError, TypeError) as exc:
        return _decision("blocked", str(exc))
    if state["blocker"]:
        return _decision("blocked", state["blocker"]["reason"], blocker=deepcopy(state["blocker"]))

    criteria = project_contract.required_criteria(contract)
    expected = {project_contract.criterion_key(row): row for row in criteria}
    if set(expected) != set(state["criteria"]):
        return _decision("blocked", "Original criterion ledger is inconsistent with the contract")
    for key, row in expected.items():
        ledger = state["criteria"][key]
        if (_ledger_changed(ledger, row)):
            return _decision("blocked", "Original criterion definition binding changed", criterion_keys=[_key(row)])

    # Repair returns to its owning original sprint, including a late final defect.
    for sprint in units:
        sid = sprint["id"]
        ledger = state["sprints"].get(sid)
        if not ledger:
            return _decision("blocked", f"Missing original sprint {sid}")
        failed = _failed_criteria(criteria, sid, state)
        if failed:
            return _decision("engineering_required", "Observed product defect requires repair",
                             sprint_id=sid, criterion_keys=failed)
        if (_missing_acceptance(ledger, sprint)):
            return _decision("engineering_required", "Original implementation remains outstanding", sprint_id=sid)

    # Require real delivery metadata and verify the live location and byte lineage.
    last_id = units[-1]["id"]
    try:
        delivery = evidence_reader.verified_delivery(contract, state, live_candidate)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        return _decision("blocked", f"Delivery identity could not be verified: {exc}")
    if not delivery:
        return _decision("engineering_required", "Runnable delivery is missing or incompatible", sprint_id=last_id)

    # One outstanding batch. Whole-candidate compatibility is the conservative
    # default; a receipt from an earlier changed candidate is retained as history.
    skipped = contract["project"].get("qa_policy") == "disabled"
    outstanding, accepted = [], []
    for row in criteria:
        ledger = state["criteria"][project_contract.criterion_key(row)]
        ref = ledger["current_evidence"]
        if skipped:
            if ledger["status"] not in ("pending", "skipped") or ref or ledger["records"]:
                return _decision("blocked", "Independent QA history conflicts with the approved setting")
            accepted.append({**_key(row), "status": "skipped", "target": row["target"],
                             "expected": row["expected"], "reason": "Independent QA disabled at approval"})
            continue
        if ledger["status"] == "blocked":
            if contract["project"].get("qa_policy") and _current_gap(state, ledger, row, live_candidate, evidence_reader):
                outstanding.append(_key(row))
                continue
            return _decision("blocked", ledger["disposition_reason"], criterion_keys=[_key(row)])
        applicable = _applicable(state, ledger, row, live_candidate, evidence_reader)
        if not applicable:
            outstanding.append(_key(row))
        else:
            accepted.append({**_key(row), "sprint_id": ledger["sprint_id"], "outcome_id": row["outcome_id"],
                             "target": row["target"], "expected": row["expected"], "status": ledger["status"],
                             "evidence_ref": deepcopy(ref), "candidate_manifest_sha256": live_candidate["manifest_sha256"]})
    if outstanding:
        return _decision("qa_required", "Independent observations are missing or no longer applicable",
                         criterion_keys=outstanding, candidate=deepcopy(live_candidate))

    # Explicit protected and external acceptance obligations require trusted
    # receipts, never effect execution by the evaluator.
    try:
        gates = evidence_reader.verify_gates(contract, state, live_candidate)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        return _decision("blocked", f"Required acceptance gate could not be verified: {exc}")
    if not gates["verified"]:
        return _decision("blocked", gates["reason"])
    record = {
        "schema_version": 1, "project_id": state["project_id"], "contract_sha256": digest,
        "approval_sha256": state["approval_ref"]["sha256"],
        "state_generation": state["generation"], "candidate": deepcopy(live_candidate),
        "delivery": delivery, "sprints": [
            {"id": sprint["id"], "goal": sprint["goal"], "disposition": "accepted",
             "outcomes": deepcopy(state["sprints"][sprint["id"]]["outcome_dispositions"]),
             "accepted_candidate": deepcopy(state["sprints"][sprint["id"]]["accepted_candidate"])}
            for sprint in units
        ],
        "criteria": accepted, "integration": deepcopy(gates["integration"]),
        "release": deepcopy(gates["release"]), "blockers": [], "defects": [],
        "reconciliation_required": False,
        "completed_at": (state.get("last_transition") or {}).get("at", approval["approved_at"]),
    }
    project_contract.validate_message("completion", record)
    if skipped:
        return _decision("delivered", "Delivered locally without Independent QA. Unverified, release withheld.", record=record)
    return _decision("complete", _acceptance_reason(accepted), record=record)


def _acceptance_reason(accepted):
    count = sum(row["status"] == "owner_checked" for row in accepted)
    if count:
        return f"All approved obligations accepted, including {count} OWNER CHECKED."
    return "All approved obligations have current independent evidence"


def _current_gap(state, ledger, row, candidate, reader):
    """Only an admitted, candidate-bound unavailable test can authorize a disclosed gap."""
    try:
        result = reader.read_ref(ledger["records"][-1])
        project_contract.validate_message("functional_qa_result", result)
        if (result["project_id"] != state["project_id"] or result["contract_sha256"] != state["contract_sha256"]
                or result["candidate_manifest_sha256"] != candidate["manifest_sha256"]
                or ledger["candidate_manifest_sha256"] != candidate["manifest_sha256"]
                or result["sprint_id"] is not None or result["status"] != "blocked"
                or state["processed_results"][result["assignment_id"]]["digest"] != governance.digest(result)):
            return False
        return any(item["id"] == row["id"] and item["target_key"] == row["target_key"]
                   and item["status"] == "blocked" and item["observed"] == ledger["disposition_reason"]
                   and item["blocker"]["prerequisite"] == "QA capability unavailable"
                   for item in result["results"])
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return False


def _applicable(state, ledger, row, candidate, reader):
    if ledger["status"] == "owner_checked":
        return bool(candidate and reader.contract["project"].get("qa_policy") == "final_with_disclosed_gaps"
                    and owner_checks.valid(state, ledger, row, candidate, reader))
    if not candidate or ledger["status"] != "passed" or not ledger["current_evidence"]:
        return False
    from supervisor.sprint_runtime import approved_guest_job_ids

    def applicable_receipt(receipt, configuration):
        return (
            receipt["project_id"] == state["project_id"]
            and receipt["contract_sha256"] == state["contract_sha256"]
            and compatibility(receipt, row, candidate, configuration_sha256=configuration)
            and _current_oracle(receipt, row, reader)
            and ledger["candidate_manifest_sha256"] == receipt["candidate_manifest_sha256"]
        )

    try:
        receipt = verify_receipt(ledger["current_evidence"], reader)
        configuration = reader.configuration_sha256()
        if not applicable_receipt(receipt, configuration):
            return False
        required = approved_guest_job_ids(getattr(reader, "config", {}), row)
        current = ledger["current_evidence"]
        final = reader.contract["project"].get("qa_policy")
        if final:
            refs = reader.final_observations(state, receipt, row, current)
        else:
            # Legacy typed guest checks can span separate sprint reports.
            refs = [current, *ledger.get("records", [])] if required else [current]
        matched = set()
        for ref in refs:
            try:
                observed = receipt if ref == current else verify_receipt(ref, reader)
                if ref != current:
                    if final:
                        project_contract.validate_result_binding(receipt, observed)
                    if not applicable_receipt(observed, configuration):
                        raise ValueError("Incompatible observation")
                if required and observed["method"] == "native" and observed["native_refs"]:
                    matched.add(observed["assertion_request"].get("approved_check_id"))
            except (ValueError, OSError, KeyError, TypeError):
                if final:
                    return False
        return required is None or bool(required) and required <= matched
    except (ValueError, OSError, KeyError, TypeError):
        return False


def _current_oracle(receipt, row, reader):
    """Require the approved oracle's exact expectations for this criterion."""
    oracle = reader.current_oracle()
    if oracle is None:
        return True
    ref = reader.contract["project"]["assurance"]["oracle_ref"]
    entries = [entry for entry in oracle["criteria"]
               if (entry["criterion_id"], entry["target_key"]) == (row["id"], row["target_key"])
               and entry["expected_sha256"] == governance.digest(row)]
    # Version 3 verifies methods and measured QA judgment in verify_receipt.
    return (len(entries) == 1 and (oracle.get("schema_version") == 3 or receipt["method"] in entries[0]["methods"])
            and compatibility(receipt, row, receipt["candidate"],
                              configuration_sha256=receipt["configuration_sha256"],
                              oracle_sha256=ref["sha256"],
                              oracle_observation_ids=[o["id"] for o in entries[0]["required_observations"]]))


def _key(row):
    return {"criterion_id": row["id"], "target_key": row["target_key"]}


def record_payload(decision):
    allowed = {"complete": {"passed", "owner_checked"}, "delivered": {"skipped"}}.get(decision["status"])
    if not allowed or not decision["record"]["criteria"] or any(
            row["status"] not in allowed for row in decision["record"]["criteria"]):
        raise ValueError("Only a complete decision has a completion record")
    return deepcopy(project_contract.validate_message("completion", decision["record"]))


def render_delivery(record):
    record = project_contract.validate_message("completion", record)
    lines = ["# Delivery", "", f"Project {record['project_id']}", "",
             f"Candidate {record['candidate']['candidate_id']}", ""]
    gaps = [r for r in record["criteria"] if r["status"] in ("unverified", "skipped")]
    if gaps:
        lines.extend(["## Independent testing incomplete", "", "Local delivery only. Release approval withheld.", ""])
        lines.extend(f"- {r['criterion_id']} ({r['target']['platform']}) — {r['reason']}" for r in gaps)
        lines.append("")
    for delivery in record["delivery"]:
        lines.extend([f"## {delivery['target']}", "", f"Location: {delivery['location']}", "",
                      delivery["instructions"], ""])
        if delivery.get("entrypoint"):
            lines.extend(["Run:", "", delivery["entrypoint"], ""])
        if delivery.get("install"):
            lines.extend(["Installation:", "", delivery["install"], ""])
    owners = [r for r in record["criteria"] if r["status"] == "owner_checked"]
    if owners:
        lines.extend(["## OWNER CHECKED", ""])
        lines.extend(f"- {r['criterion_id']} ({r['target']['platform']}) — {r['expected']}" for r in owners)
        lines.append("")
    lines.extend(["## Independently accepted criteria", ""])
    for criterion in record["criteria"]:
        if criterion["status"] != "passed":
            continue
        lines.append(f"- {criterion['criterion_id']} ({criterion['target']['platform']}): "
                     f"{criterion['expected']} — passed")
    return "\n".join(lines) + "\n"


class ProfileEvidenceReader:
    """Read-only revalidation using established runtime and candidate primitives."""
    def __init__(self, profile, contract):
        self.profile = profile
        self.config = config(profile)
        self.contract = contract
        self.roots = [Path(profile["state_dir"]), Path(profile["contract"]["path"]).parent,
                      Path(profile["approval"]["path"]).parent]
        self.roots.extend(Path(item["path"]).parent for item in contract["context"])
        self._oracle_loaded = False
        self._oracle = None
        self._reports = {}

    def final_observations(self, state, receipt, row, current):
        """Reopen the admitted final report, including every observation for this target."""
        from supervisor.observation_evidence import reference
        runs = Path(self.profile["state_dir"]) / "runs"
        relative = Path(current["path"]).relative_to(runs)
        if receipt["sprint_id"] is not None or len(relative.parts) < 3 or relative.parts[1] != "evidence":
            raise ValueError("Expected final QA evidence in its assignment directory")
        path = runs / relative.parts[0] / "department-result.json"
        if path not in self._reports:
            report = self.read_ref(reference(path))
            project_contract.validate_message("functional_qa_result", report)
            if state["processed_results"][report["assignment_id"]]["digest"] != governance.digest(report):
                raise ValueError("Final QA report differs from the admitted result")
            self._reports[path] = report
        report = self._reports[path]
        project_contract.validate_result_binding(receipt, report)
        result, = [item for item in report["results"] if item["id"] == row["id"]
                   and item["target_key"] == row["target_key"] and item["target"] == row["target"]]
        refs = [ref for obs in result["observations"] for ref in obs["evidence_refs"]]
        if result["status"] != "passed" or not refs or refs[0] != current:
            raise ValueError("Final QA report lacks the current passing observation")
        return refs

    def current_oracle(self):
        """Validate once for this evaluation's reader, never across evaluations."""
        from supervisor import intake_assurance
        import hashlib
        import json

        if not self._oracle_loaded:
            ref = self.contract["project"].get("assurance", {}).get("oracle_ref")
            if ref:
                intake_assurance.verify(self.contract)
                raw = Path(ref["path"]).read_bytes()
                if hashlib.sha256(raw).hexdigest() != ref["sha256"]:
                    raise ValueError("Intake assurance evidence changed")
                self._oracle = json.loads(raw, object_pairs_hook=project_contract.unique_object)
            self._oracle_loaded = True
        return self._oracle

    def verify_evidence(self, ref):
        try:
            verified_ref(ref, self.roots)
            return True
        except (ValueError, OSError, KeyError, TypeError):
            return False

    def read_ref(self, ref):
        return project_contract.read_json(verified_ref(ref, self.roots))

    def configuration_sha256(self):
        import project_runner
        project_runner.validate(self.config)
        return project_runner.check_configuration(self.config)

    def verified_delivery(self, contract, state, candidate):
        root = Path(self.profile["source_root"]).resolve(strict=True)
        snapshot = snapshot_for(candidate)
        files = snapshot["files"]
        retained = None
        for sprint in reversed(engineering_plan.roadmap(contract, state)):
            item = state["sprints"][sprint["id"]].get("retained_candidate") or {}
            identity = item.get("identity", {})
            if (identity.get("manifest_sha256") == candidate["manifest_sha256"]
                    and identity.get("tree_id") == candidate["tree_id"]):
                retained = item
                break
        if retained is None:
            return []
        delivery = deepcopy(retained.get("delivery", {}))

        def collect_observed_targets(verify_receipt, observed):
            for row in state["criteria"].values():
                if (
                    row["status"] != "passed"
                    or row["candidate_manifest_sha256"] != candidate["manifest_sha256"]
                ):
                    continue
                receipt = verify_receipt(row["current_evidence"], self)
                if (
                    receipt["status"] == "passed"
                    and receipt["method"] == "browser"
                    and receipt["candidate_manifest_sha256"] == candidate["manifest_sha256"]
                    and receipt.get("native_refs")
                ):
                    observed = True
            return observed

        if not delivery.get("instructions") or not delivery.get("target"):
            # Older static-web contracts may predate delivery metadata. Derive
            # the entry point only from a current, independently observed
            # browser receipt for these exact source bytes.
            native = self.config.get("native_qa") or {}
            recipe = native.get("builds", {}).get("web", {})
            if recipe.get("provider") != "static_web" or not files.get("index.html"):
                return []
            from supervisor.observation_evidence import verify_receipt
            observed = False
            observed = collect_observed_targets(verify_receipt, observed)
            if not observed:
                return []
            delivery = {"target": "local", "entrypoint": "index.html", "artifacts": [],
                        "instructions": "Open index.html in a browser. Serve this directory over local HTTP for same-origin requests."}
        recipe = delivery.get("build_recipe_ref")
        if recipe and not self.verify_evidence(recipe):
            if not verified_recipe(recipe, root, files):
                return []
        artifacts = delivery.get("artifacts", [])
        if artifacts:
            from supervisor.sprint_runtime import verify_deliverable_artifact
            for artifact in artifacts:
                try:
                    if not verify_deliverable_artifact(artifact, candidate, root):
                        return []
                except (ValueError, OSError, KeyError, TypeError):
                    return []
        entrypoint = delivery.get("entrypoint")
        if entrypoint and not _entrypoint_file(entrypoint, files):
            return []
        if not entrypoint and not delivery.get("artifacts"):
            return []
        delivery["location"] = str(root)
        delivery["candidate_manifest_sha256"] = candidate["manifest_sha256"]
        return [delivery]

    def verify_gates(self, contract, state, candidate):
        from supervisor.functional_qa import _approved_catalogue, _approved_target

        catalogue = _approved_catalogue(self.config)
        criteria = project_contract.required_criteria(contract)
        records = []
        for check in catalogue.values():
            required = [row for row in criteria if row["id"] in check["requirements"]
                        and _approved_target(row, check)]
            if not required or set(check["requirements"]) != {row["id"] for row in required}:
                return {"verified": False, "reason": "Required protected/native check lacks exact approved target mapping: " + check["id"]}
            for row in required:
                ledger = state["criteria"][project_contract.criterion_key(row)]
                matched = None
                refs = ledger["records"] + ([ledger["current_evidence"]] if ledger["current_evidence"] else [])
                for ref in reversed(refs):
                    try:
                        receipt = verify_receipt(ref, self)
                        if (receipt["project_id"] == state["project_id"]
                                and receipt["contract_sha256"] == state["contract_sha256"]
                                and receipt["assertion_request"].get("approved_check_id") == check["id"]
                                and compatibility(receipt, row, candidate,
                                                  configuration_sha256=self.configuration_sha256())
                                and _current_oracle(receipt, row, self)):
                            matched = ref
                            break
                    except (ValueError, OSError, KeyError, TypeError):
                        continue
                if matched is None:
                    return {"verified": False, "reason": "Required protected/native check lacks current independent evidence: " + check["id"]}
                records.append({"check_id": check["id"], **_key(row), "evidence_ref": matched})
        # A grant permits an effect. Only the approved delivery obligation
        # makes that effect necessary for completion.
        required = external_delivery_requirements(contract)
        if required:
            target = ", ".join(row["target"] for row in required)
            return {"verified": False, "reason":
                    "Required external delivery lacks a trusted independently observed "
                    "artifact/configuration/destination receipt: " + target}
        return {"verified": True, "integration": records, "release": []}


def external_delivery_requirements(contract):
    """Identify commissioned external effects without treating grants as tasks."""
    delivery = contract["project"].get("delivery") or {}
    grants = [g for g in contract["authority"]["external_actions"]
              if g["operation"] in ("publish", "deploy", "release")]
    targets = delivery.get("targets", [])
    form = delivery.get("form", "").strip().lower()
    if form in ("publish", "deploy", "release", "deployment", "external"):
        # An explicit external form also blocks when no matching grant exists.
        return [{"operation": g["operation"], "target": g["target"]} for g in grants] or [
            {"operation": form, "target": ", ".join(targets) or "unspecified destination"}]
    return [deepcopy(g) for g in grants if g["target"] in targets]


def verified_recipe(ref, root, files):
    """A relative build recipe must still match both inventory and delivered bytes."""
    from supervisor.sprint_runtime import file_ref
    try:
        name = ref["path"]
        if not files.get(name) or files[name] != ref["sha256"]:
            return False
        path = root / name
        if not path.is_relative_to(root) or path.resolve(strict=True) != path:
            return False
        return path.is_file() and file_ref(path)["sha256"] == files[name]
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _entrypoint_file(command, files):
    """Require a source-backed executable/script or Python module launch."""
    try:
        parts = [part.strip('"\'').replace("\\", "/") for part in shlex.split(command, posix=False)]
    except ValueError:
        return False
    for index, part in enumerate(parts):
        if part.startswith("./"):
            part = part[2:]
        if part in files:
            return True
        if part == "-m" and index + 1 < len(parts):
            module = parts[index + 1].replace(".", "/")
            if any(path in files for path in (module + ".py", module + "/__main__.py",
                                               "src/" + module + ".py", "src/" + module + "/__main__.py")):
                return True
    return False


def inspect_profile(profile, state=None):
    from supervisor.sprint_loop import agency_module
    agency = agency_module()
    contract, approval = profile_inputs(profile)
    state = state if state is not None else sprint_state.load(Path(profile["state_dir"]) / "state.json")
    if state["approval_ref"] != profile["approval"]:
        raise ValueError("Current approval reference differs from authoritative state")
    engineering_plan.roadmap(contract, state)
    reader = ProfileEvidenceReader(profile, contract)
    live_candidate = None
    if not agency.pending_worker_records(Path(profile["state_dir"])):
        if agency.same_tree(agency.snapshot(config(profile)), snapshot_for(state["checkpoint"])):
            live_candidate = state["checkpoint"]
    return contract, approval, state, live_candidate, reader


def unverified_delivery(state):
    """Expose an inspectable staged handoff separately from accepted release artifacts."""
    blocked = [r for r in state["criteria"].values() if r["status"] == "blocked"]
    if not blocked or state.get("active") or state.get("reconciliation_required"):
        return None
    for sid, sprint in reversed(list(state["sprints"].items())):
        staged = sprint.get("retained_candidate")
        if not staged or not staged.get("delivery"):
            continue
        digest = staged["identity"]["manifest_sha256"]
        gaps = [r for r in blocked if r["candidate_manifest_sha256"] == digest]
        if gaps:
            return {"status": "unverified", "sprint_id": sid, "candidate_manifest_sha256": digest,
                    "warning": "Independent testing incomplete. This staged candidate has no release approval.",
                    "location": staged["stage"], "instructions": staged["delivery"].get("instructions"),
                    "missing": [{"criterion_id": r["criterion_id"], "target_key": r["target_key"],
                                 "reason": r["disposition_reason"]} for r in gaps]}
    return None


def retryable_final_qa(state):
    blocker = state["blocker"]
    return bool(not state["active"] and not state["reconciliation_required"] and blocker
                and blocker["department"] == "qa" and blocker.get("recovery_enabled")
                and not blocker.get("user_request") and blocker["blocked_operation"]["purpose"] == "final"
                and blocker["candidate"] == state["checkpoint"])


def project_status(profile, state=None):
    """Read-only v2 status for both CLI and dashboard, with current readiness."""
    try:
        contract, approval, state, candidate, reader = inspect_profile(profile, state)
        decision = evaluate(contract, approval, state, candidate, reader)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        return {"available": True, "status": "blocked", "release_ready": False, "reason": str(exc)}
    status = state["status"]
    current_completion = None
    reason = "Engineering review limit reached. Choose a next step." if state.get("workflow_decision") else decision["reason"]
    if decision["status"] in ("complete", "delivered"):
        if state["completion"] and status == ("completed" if decision["status"] == "complete" else "delivered"):
            try:
                recorded = project_contract.validate_message("completion", reader.read_ref(state["completion"]))
                expected = record_payload(decision)
                comparable_fields = set(expected) - {"state_generation", "completed_at"}
                if (recorded["state_generation"] <= state["generation"]
                        and all(recorded[key] == expected[key] for key in comparable_fields)):
                    current_completion = recorded
            except (ValueError, OSError, KeyError, TypeError):
                pass
            if current_completion is None:
                status, reason = "blocked", "Completion record no longer matches current evidence"
        else:
            status = "ready_to_record"
    elif status in ("completed", "delivered"):
        status = "blocked"
    rows = []
    for row in project_contract.required_criteria(contract):
        key = project_contract.criterion_key(row)
        ledger = deepcopy(state["criteria"].get(key, {"status": "pending"}))
        if ledger["status"] in ("passed", "owner_checked") and not _applicable(state, ledger, row, candidate, reader):
            ledger["status"] = "pending"
            ledger["disposition_reason"] = "Independent evidence is not currently applicable"
        if ledger["status"] == "owner_checked":
            ledger["disposition_reason"] = "OWNER CHECKED"
        rows.append({**row, "sprint_id": ledger.get("sprint_id"), "ledger": ledger, "owner_eligible": bool(
            current_completion and ledger["status"] == "blocked" and owner_checks.eligible(reader, row))})
    return {
        "available": True, "status": status, "release_ready": current_completion is not None and status == "completed",
        "reason": reason, "completion_decision": decision["status"],
        "retryable_final_qa": retryable_final_qa(state),
        "independent_qa": contract["project"].get("qa_policy") != "disabled",
        "completion": current_completion, "historical_completion": deepcopy(state["completion"]),
        "project": contract["project"]["name"], "objective": contract["objective"],
        "active_sprint_id": state["active_sprint_id"], "checkpoint": deepcopy(state["checkpoint"]),
        "sprints": deepcopy(state["sprints"]), "criteria": deepcopy(state["criteria"]),
        "workflow_decision": deepcopy(state.get("workflow_decision")),
        "blocker": deepcopy(state["blocker"]), "reconciliation_required": state["reconciliation_required"],
        "generation": state["generation"], "contract_sha256": state["contract_sha256"],
        "cycle": state["cycle"], "active": deepcopy(state["active"]), "criterion_projection": rows,
        "roadmap": deepcopy(engineering_plan.roadmap(contract, state)),
        **({"engineering_team": deepcopy(state.get("engineering_plan", {}).get("team")),
            "feedback_units": [unit["id"] for unit in state.get("engineering_plan", {})
                               .get("proposal", {}).get("units", []) if unit.get("user_feedback")]}
           if "requirements" in contract else {}),
        "usage": deepcopy(state.get("usage")),
        "execution_overlay": deepcopy(state.get("execution_overlay")),
        "required_external_delivery": external_delivery_requirements(contract),
        "unverified_delivery": unverified_delivery(state) if not current_completion else None,
        "delivery": deepcopy(current_completion["delivery"]) if current_completion else None,
    }
